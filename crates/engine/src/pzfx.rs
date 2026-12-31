//! Pure-Rust, zero-dependency importer for GraphPad Prism XML (`.pzfx`) project files.
//! Supports OneWay (Column), XY (numeric/date/elapsed + replicates), and TwoWay (Grouped +
//! row titles + replicates) tables, preserving `<d Excluded="1">` and `*` exclusion flags,
//! `<TableSequence>` ordering, and formatted `<Title>` text (e.g. `<TextAlign>` / `<Font>`).
use crate::Snapshot;
use document::*;
use std::collections::{BTreeMap, BTreeSet};
use store::{Cell, Patch, RowIndex, Store, Value};

#[derive(Debug, Default)]
struct XmlElem {
    name: String,
    attrs: BTreeMap<String, String>,
    children: Vec<XmlNode>,
}

#[derive(Debug)]
enum XmlNode {
    Elem(XmlElem),
    Text(String),
}

impl XmlElem {
    fn child_elems<'a, 'b>(&'a self, name: &'b str) -> impl Iterator<Item = &'a XmlElem> + use<'a, 'b> {
        self.children.iter().filter_map(move |n| match n {
            XmlNode::Elem(e) if e.name == name => Some(e),
            _ => None,
        })
    }

    fn first_child(&self, name: &str) -> Option<&XmlElem> {
        self.child_elems(name).next()
    }

    fn attr(&self, key: &str) -> Option<&str> {
        self.attrs.get(key).map(String::as_str)
    }

    fn collect_text(&self, out: &mut String) {
        for c in &self.children {
            match c {
                XmlNode::Text(t) => out.push_str(t),
                XmlNode::Elem(e) => e.collect_text(out),
            }
        }
    }

    fn text_content(&self) -> String {
        let mut s = String::new();
        self.collect_text(&mut s);
        s
    }
}

fn local_name(raw: &str) -> &str {
    raw.rsplit(':').next().unwrap_or(raw)
}

fn decode_entities(raw: &str) -> String {
    if !raw.contains('&') {
        return raw.to_owned();
    }
    let mut out = String::with_capacity(raw.len());
    let mut rest = raw;
    while let Some(amp) = rest.find('&') {
        out.push_str(&rest[..amp]);
        rest = &rest[amp + 1..];
        let Some(semi) = rest.find(';') else {
            out.push('&');
            continue;
        };
        let ent = &rest[..semi];
        rest = &rest[semi + 1..];
        match ent {
            "amp" => out.push('&'),
            "lt" => out.push('<'),
            "gt" => out.push('>'),
            "quot" => out.push('"'),
            "apos" => out.push('\''),
            _ if ent.starts_with("#x") || ent.starts_with("#X") => {
                if let Ok(code) = u32::from_str_radix(&ent[2..], 16) {
                    if let Some(ch) = char::from_u32(code) {
                        out.push(ch);
                    }
                }
            }
            _ if ent.starts_with('#') => {
                if let Ok(code) = ent[1..].parse::<u32>() {
                    if let Some(ch) = char::from_u32(code) {
                        out.push(ch);
                    }
                }
            }
            _ => {
                out.push('&');
                out.push_str(ent);
                out.push(';');
            }
        }
    }
    out.push_str(rest);
    out
}

struct Parser<'a> {
    src: &'a str,
    pos: usize,
}

impl<'a> Parser<'a> {
    fn new(src: &'a str) -> Self {
        let trimmed = src.strip_prefix('\u{feff}').unwrap_or(src);
        Self {
            src: trimmed,
            pos: 0,
        }
    }

    fn rest(&self) -> &'a str {
        &self.src[self.pos..]
    }

    fn skip_ws(&mut self) {
        let bytes = self.src.as_bytes();
        while self.pos < bytes.len() && bytes[self.pos].is_ascii_whitespace() {
            self.pos += 1;
        }
    }

    fn skip_ignorable(&mut self) {
        loop {
            self.skip_ws();
            let r = self.rest();
            if r.starts_with("<?") {
                if let Some(end) = r.find("?>") {
                    self.pos += end + 2;
                    continue;
                }
            } else if r.starts_with("<!--") {
                if let Some(end) = r.find("-->") {
                    self.pos += end + 3;
                    continue;
                }
            } else if r.starts_with("<!DOCTYPE") || r.starts_with("<!doctype") {
                if let Some(end) = r.find('>') {
                    self.pos += end + 1;
                    continue;
                }
            }
            break;
        }
    }

    fn parse_name(&mut self) -> Fallible<&'a str> {
        let start = self.pos;
        let bytes = self.src.as_bytes();
        while self.pos < bytes.len() {
            let b = bytes[self.pos];
            if b.is_ascii_whitespace() || matches!(b, b'=' | b'/' | b'>' | b'<') {
                break;
            }
            self.pos += 1;
        }
        if self.pos == start {
            return Err("Malformed XML tag name in .pzfx file.".into());
        }
        Ok(&self.src[start..self.pos])
    }

    fn parse_attr_value(&mut self) -> Fallible<String> {
        self.skip_ws();
        let quote = self
            .rest()
            .as_bytes()
            .first()
            .copied()
            .filter(|&b| b == b'"' || b == b'\'')
            .ok_or("Expected quoted XML attribute value.")?;
        self.pos += 1;
        let start = self.pos;
        let qch = quote as char;
        let rel_end = self
            .rest()
            .find(qch)
            .ok_or("Unterminated XML attribute value.")?;
        let raw = &self.src[start..start + rel_end];
        self.pos = start + rel_end + 1;
        Ok(decode_entities(raw))
    }

    fn parse_element(&mut self, depth: usize) -> Fallible<XmlElem> {
        if depth > 64 {
            return Err("XML nesting depth limit exceeded in .pzfx file.".into());
        }
        self.skip_ignorable();
        if !self.rest().starts_with('<') {
            return Err("Expected XML element in .pzfx file.".into());
        }
        self.pos += 1;
        let raw_name = self.parse_name()?;
        let name = local_name(raw_name).to_owned();
        let mut attrs = BTreeMap::new();

        loop {
            self.skip_ws();
            let r = self.rest();
            if r.starts_with("/>") {
                self.pos += 2;
                return Ok(XmlElem {
                    name,
                    attrs,
                    children: Vec::new(),
                });
            }
            if r.starts_with('>') {
                self.pos += 1;
                break;
            }
            if r.is_empty() {
                return Err("Unexpected end of XML opening tag.".into());
            }
            let attr_raw = self.parse_name()?;
            let attr_key = local_name(attr_raw).to_owned();
            self.skip_ws();
            if !self.rest().starts_with('=') {
                return Err("Expected '=' in XML attribute.".into());
            }
            self.pos += 1;
            let val = self.parse_attr_value()?;
            attrs.insert(attr_key, val);
        }

        // Skip huge binary base64 <Template> blobs directly without allocating text
        if name == "Template" || name == "HugeTable" {
            let close_pat = format!("</{raw_name}>");
            if let Some(end) = self.rest().find(&close_pat) {
                self.pos += end + close_pat.len();
                return Ok(XmlElem {
                    name,
                    attrs,
                    children: Vec::new(),
                });
            }
        }

        let mut children = Vec::new();
        loop {
            let r = self.rest();
            if r.is_empty() {
                return Err(format!("Unterminated <{name}> tag in .pzfx file."));
            }
            if r.starts_with("</") {
                self.pos += 2;
                let close_raw = self.parse_name()?;
                self.skip_ws();
                if !self.rest().starts_with('>') {
                    return Err("Malformed XML closing tag.".into());
                }
                self.pos += 1;
                if local_name(close_raw) != name {
                    return Err(format!(
                        "Mismatched closing tag </{}> for <{name}>.",
                        local_name(close_raw)
                    ));
                }
                break;
            } else if r.starts_with("<!--") {
                let end = r.find("-->").ok_or("Unterminated XML comment.")?;
                self.pos += end + 3;
            } else if r.starts_with("<![CDATA[") {
                let end = r.find("]]>").ok_or("Unterminated CDATA section.")?;
                children.push(XmlNode::Text(r[9..end].to_owned()));
                self.pos += end + 3;
            } else if r.starts_with("<?") {
                let end = r.find("?>").ok_or("Unterminated processing instruction.")?;
                self.pos += end + 2;
            } else if r.starts_with('<') {
                children.push(XmlNode::Elem(self.parse_element(depth + 1)?));
            } else {
                let next_lt = r.find('<').unwrap_or(r.len());
                let chunk = &r[..next_lt];
                self.pos += next_lt;
                if !chunk.is_empty() {
                    children.push(XmlNode::Text(decode_entities(chunk)));
                }
            }
        }

        Ok(XmlElem {
            name,
            attrs,
            children,
        })
    }
}

fn sanitize_title(raw: &str, fallback: String) -> String {
    let clean: String = raw
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    let trimmed = clean.split_whitespace().collect::<Vec<_>>().join(" ");
    if trimmed.is_empty() {
        fallback
    } else if trimmed.len() > 256 {
        trimmed.chars().take(256).collect()
    } else {
        trimmed
    }
}

fn col_letters(mut idx: usize) -> String {
    let mut s = String::new();
    loop {
        s.push((b'A' + (idx % 26) as u8) as char);
        if idx < 26 {
            break;
        }
        idx = idx / 26 - 1;
    }
    s.chars().rev().collect()
}

fn parse_d_cell(elem: &XmlElem, asterisk_excl: bool) -> (String, bool) {
    let mut excluded = elem.attr("Excluded") == Some("1")
        || elem
            .attr("Excluded")
            .is_some_and(|v| v.eq_ignore_ascii_case("true"));
    let raw = elem.text_content();
    let mut txt = raw.trim().to_owned();
    if asterisk_excl && txt.ends_with('*') {
        txt.pop();
        txt = txt.trim().to_owned();
        excluded = true;
    }
    (txt, excluded)
}

fn parse_numeric_cell(elem: &XmlElem, asterisk_excl: bool) -> Option<Cell> {
    let (txt, excluded) = parse_d_cell(elem, asterisk_excl);
    if txt.is_empty() {
        return None;
    }
    let val = txt.parse::<f64>().ok().filter(|v| v.is_finite())?;
    Some(Cell {
        value: Some(Value::Number(val)),
        excluded,
    })
}

fn parse_label_cell(elem: &XmlElem) -> Option<Cell> {
    let raw = elem.text_content();
    let clean: String = raw
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    let txt = clean.trim();
    if txt.is_empty() {
        return None;
    }
    let truncated: String = txt.chars().take(4096).collect();
    Some(Cell {
        value: Some(Value::Text(truncated)),
        excluded: false,
    })
}

fn extract_subcolumns<'a>(col_elem: &'a XmlElem) -> Vec<Vec<&'a XmlElem>> {
    let subs: Vec<Vec<&XmlElem>> = col_elem
        .child_elems("Subcolumn")
        .map(|sc| sc.child_elems("d").collect())
        .collect();
    if subs.is_empty() {
        let direct: Vec<&XmlElem> = col_elem.child_elems("d").collect();
        if !direct.is_empty() {
            return vec![direct];
        }
    }
    subs
}

pub fn looks_like_pzfx(text: &str) -> bool {
    let trimmed = text.strip_prefix('\u{feff}').unwrap_or(text).trim_start();
    trimmed.starts_with('<') && trimmed.contains("GraphPadPrismFile")
}

pub fn import_pzfx(text: &str, project_title: Option<&str>) -> Fallible<Snapshot> {
    let mut parser = Parser::new(text);
    let root = parser.parse_element(0)?;
    if root.name != "GraphPadPrismFile" {
        return Err("File is not a valid GraphPad Prism (.pzfx) XML project.".into());
    }

    // Collect tables by their Prism ID
    let mut tables_by_id: BTreeMap<String, &XmlElem> = BTreeMap::new();
    let mut doc_order: Vec<String> = Vec::new();
    for (idx, tbl) in root.child_elems("Table").enumerate() {
        let id = tbl
            .attr("ID")
            .map(str::to_owned)
            .unwrap_or_else(|| format!("Table{idx}"));
        if !tables_by_id.contains_key(&id) {
            doc_order.push(id.clone());
            tables_by_id.insert(id, tbl);
        }
    }

    // Follow <TableSequence> ordering when present, then append any remaining tables
    let mut ordered_ids: Vec<String> = Vec::new();
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();
    if let Some(seq) = root.first_child("TableSequence") {
        for r in seq.child_elems("Ref") {
            if let Some(id) = r.attr("ID") {
                if tables_by_id.contains_key(id) && seen_ids.insert(id.to_owned()) {
                    ordered_ids.push(id.to_owned());
                }
            }
        }
    }
    for id in doc_order {
        if seen_ids.insert(id.clone()) {
            ordered_ids.push(id);
        }
    }

    if ordered_ids.is_empty() {
        return Err("No data tables were found in this .pzfx file.".into());
    }

    let proj_title = sanitize_title(
        project_title.unwrap_or(""),
        "Imported Prism project".into(),
    );

    let mut nodes: Vec<DagNode> = Vec::new();
    let mut stores: BTreeMap<String, Store> = BTreeMap::new();
    let mut row_indices: BTreeMap<String, RowIndex> = BTreeMap::new();

    for (t_idx, prism_id) in ordered_ids.iter().enumerate() {
        let tbl = tables_by_id[prism_id];
        let table_type = tbl.attr("TableType").unwrap_or("OneWay");
        let x_format = tbl.attr("XFormat").unwrap_or("none");
        let asterisk_excl = tbl.attr("EVFormat") == Some("AsteriskAfterNumber");
        let raw_title = tbl
            .first_child("Title")
            .map(XmlElem::text_content)
            .unwrap_or_default();
        let table_title = sanitize_title(&raw_title, format!("Table {}", t_idx + 1));

        let x_col = tbl.first_child("XColumn");
        let row_titles_col = tbl.first_child("RowTitlesColumn");
        let y_cols: Vec<&XmlElem> = tbl.child_elems("YColumn").collect();
        if y_cols.is_empty() {
            continue;
        }

        let node_id = format!("t{}", nodes.len() + 1);
        let mut patch = Patch::default();
        let mut max_row: usize = 0;

        let is_survival = table_type.eq_ignore_ascii_case("Survival");
        let is_contingency = table_type.eq_ignore_ascii_case("Contingency");
        let is_parts = table_type.eq_ignore_ascii_case("PartsOfWhole");
        let is_nested = table_type.eq_ignore_ascii_case("Nested");
        let is_xy = !is_survival
            && (table_type.eq_ignore_ascii_case("XY")
                || (x_col.is_some() && !x_format.eq_ignore_ascii_case("none")));
        let has_multi_subcols = y_cols
            .iter()
            .any(|yc| extract_subcolumns(yc).len() > 1);
        let is_grouped = !is_xy
            && !is_survival
            && !is_contingency
            && !is_parts
            && !is_nested
            && (table_type.eq_ignore_ascii_case("TwoWay")
                || row_titles_col.is_some()
                || has_multi_subcols);

        let schema = if is_survival {
            let x_title = x_col
                .and_then(|xc| xc.first_child("Title"))
                .map(XmlElem::text_content)
                .unwrap_or_default();
            if let Some(xc) = x_col {
                if let Some(first_sc) = extract_subcolumns(xc).first() {
                    for (r, d_el) in first_sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                            if let Some(Value::Number(v)) = cell.value {
                                if v >= 0.0 {
                                    patch.put(r, 0, Field::Nonnegative, cell);
                                    max_row = max_row.max(r + 1);
                                }
                            }
                        }
                    }
                }
            }
            let mut series = Vec::new();
            for (yi, yc) in y_cols.iter().take(MAX_GROUPS).enumerate() {
                let stitle = sanitize_title(
                    &yc.first_child("Title")
                        .map(XmlElem::text_content)
                        .unwrap_or_default(),
                    format!("Group {}", col_letters(yi)),
                );
                if let Some(first_sc) = extract_subcolumns(yc).first() {
                    for (r, d_el) in first_sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                            if let Some(Value::Number(v)) = cell.value {
                                if v == 0.0 || v == 1.0 {
                                    patch.put(r, 1 + yi, Field::Status, cell);
                                    max_row = max_row.max(r + 1);
                                }
                            }
                        }
                    }
                }
                series.push(Series {
                    id: format!("c{yi}"),
                    title: stitle,
                    values: ValueLayout::Single,
                });
            }
            TableSchema::Survival {
                x: XColumn {
                    id: "x".into(),
                    title: sanitize_title(&x_title, "Elapsed time".into()),
                    scale: XScale::Elapsed,
                },
                y: series,
            }
        } else if is_contingency && y_cols.len() >= 2 {
            let rf_title = row_titles_col
                .and_then(|rc| rc.first_child("Title"))
                .map(XmlElem::text_content)
                .unwrap_or_default();
            if let Some(rc) = row_titles_col {
                if let Some(first_sc) = extract_subcolumns(rc).first() {
                    for (r, d_el) in first_sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_label_cell(d_el) {
                            patch.put(r, 0, Field::Label, cell);
                            max_row = max_row.max(r + 1);
                        }
                    }
                }
            }
            let mut groups = Vec::new();
            for (yi, yc) in y_cols.iter().take(MAX_GROUPS).enumerate() {
                let gtitle = sanitize_title(
                    &yc.first_child("Title")
                        .map(XmlElem::text_content)
                        .unwrap_or_default(),
                    format!("Outcome {}", col_letters(yi)),
                );
                if let Some(first_sc) = extract_subcolumns(yc).first() {
                    for (r, d_el) in first_sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                            if let Some(Value::Number(v)) = cell.value {
                                if (0.0..=2147483647.0).contains(&v) && v.fract() == 0.0 {
                                    patch.put(r, 1 + yi, Field::Count, cell);
                                    max_row = max_row.max(r + 1);
                                }
                            }
                        }
                    }
                }
                groups.push(Series {
                    id: format!("c{yi}"),
                    title: gtitle,
                    values: ValueLayout::Single,
                });
            }
            TableSchema::Contingency {
                row_factor: NamedColumn {
                    id: "row".into(),
                    title: sanitize_title(&rf_title, "Row".into()),
                },
                groups,
            }
        } else if is_parts {
            let rf_title = row_titles_col
                .and_then(|rc| rc.first_child("Title"))
                .map(XmlElem::text_content)
                .unwrap_or_default();
            if let Some(rc) = row_titles_col {
                if let Some(first_sc) = extract_subcolumns(rc).first() {
                    for (r, d_el) in first_sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_label_cell(d_el) {
                            patch.put(r, 0, Field::Label, cell);
                            max_row = max_row.max(r + 1);
                        }
                    }
                }
            }
            let yc = y_cols[0];
            let gtitle = sanitize_title(
                &yc.first_child("Title")
                    .map(XmlElem::text_content)
                    .unwrap_or_default(),
                "Value".into(),
            );
            if let Some(first_sc) = extract_subcolumns(yc).first() {
                for (r, d_el) in first_sc.iter().enumerate() {
                    if r >= MAX_ROWS {
                        break;
                    }
                    if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                        if let Some(Value::Number(v)) = cell.value {
                            if v >= 0.0 {
                                patch.put(r, 1, Field::Nonnegative, cell);
                                max_row = max_row.max(r + 1);
                            }
                        }
                    }
                }
            }
            TableSchema::PartsOfWhole {
                row_factor: NamedColumn {
                    id: "row".into(),
                    title: sanitize_title(&rf_title, "Category".into()),
                },
                groups: vec![Series {
                    id: "c0".into(),
                    title: gtitle,
                    values: ValueLayout::Single,
                }],
            }
        } else if is_nested {
            let mut groups = Vec::new();
            let mut phys_c = 0usize;
            for (yi, yc) in y_cols.iter().take(MAX_GROUPS).enumerate() {
                let gtitle = sanitize_title(
                    &yc.first_child("Title")
                        .map(XmlElem::text_content)
                        .unwrap_or_default(),
                    format!("Group {}", col_letters(yi)),
                );
                let subs = extract_subcolumns(yc);
                let rep_count = subs.len().clamp(1, 512);
                for (si, sc) in subs.iter().take(rep_count).enumerate() {
                    for (r, d_el) in sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                            patch.put(r, phys_c + si, Field::Number, cell);
                            max_row = max_row.max(r + 1);
                        }
                    }
                }
                phys_c += rep_count;
                groups.push(Series {
                    id: format!("c{yi}"),
                    title: gtitle,
                    values: if rep_count == 1 {
                        ValueLayout::Single
                    } else {
                        ValueLayout::Replicates { count: rep_count }
                    },
                });
            }
            TableSchema::Nested { groups }
        } else if is_xy {
            let x_title = x_col
                .and_then(|xc| xc.first_child("Title"))
                .map(XmlElem::text_content)
                .unwrap_or_default();
            let x_scale = if x_format.eq_ignore_ascii_case("date") {
                XScale::Date
            } else if x_format.eq_ignore_ascii_case("elapsed") {
                XScale::Elapsed
            } else {
                XScale::Number
            };
            let x_field = if x_scale == XScale::Date {
                Field::Date
            } else {
                Field::Number
            };
            if let Some(xc) = x_col {
                if let Some(first_sc) = extract_subcolumns(xc).first() {
                    for (r, d_el) in first_sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if x_field == Field::Date {
                            let (txt, excl) = parse_d_cell(d_el, asterisk_excl);
                            if let Ok(Some(val)) = crate::read_value(&txt, Field::Date) {
                                patch.put(r, 0, Field::Date, Cell { value: Some(val), excluded: excl });
                                max_row = max_row.max(r + 1);
                            }
                        } else if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                            patch.put(r, 0, Field::Number, cell);
                            max_row = max_row.max(r + 1);
                        }
                    }
                }
            }

            let mut series = Vec::new();
            let mut phys_c = 1usize;
            for (yi, yc) in y_cols.iter().take(MAX_GROUPS).enumerate() {
                let stitle = sanitize_title(
                    &yc.first_child("Title")
                        .map(XmlElem::text_content)
                        .unwrap_or_default(),
                    format!("Group {}", col_letters(yi)),
                );
                let subs = extract_subcolumns(yc);
                let rep_count = subs.len().clamp(1, 512);
                for (si, sc) in subs.iter().take(rep_count).enumerate() {
                    for (r, d_el) in sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                            patch.put(r, phys_c + si, Field::Number, cell);
                            max_row = max_row.max(r + 1);
                        }
                    }
                }
                phys_c += rep_count;
                series.push(Series {
                    id: format!("c{yi}"),
                    title: stitle,
                    values: if rep_count == 1 {
                        ValueLayout::Single
                    } else {
                        ValueLayout::Replicates { count: rep_count }
                    },
                });
            }

            TableSchema::Xy {
                x: XColumn {
                    id: "x".into(),
                    title: sanitize_title(&x_title, "X".into()),
                    scale: x_scale,
                },
                y: series,
            }
        } else if is_grouped {
            let rf_title = row_titles_col
                .and_then(|rc| rc.first_child("Title"))
                .map(XmlElem::text_content)
                .unwrap_or_default();
            if let Some(rc) = row_titles_col {
                if let Some(first_sc) = extract_subcolumns(rc).first() {
                    for (r, d_el) in first_sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_label_cell(d_el) {
                            patch.put(r, 0, Field::Label, cell);
                            max_row = max_row.max(r + 1);
                        }
                    }
                }
            }

            let mut groups = Vec::new();
            let mut phys_c = 1usize;
            for (yi, yc) in y_cols.iter().take(MAX_GROUPS).enumerate() {
                let gtitle = sanitize_title(
                    &yc.first_child("Title")
                        .map(XmlElem::text_content)
                        .unwrap_or_default(),
                    format!("Group {}", col_letters(yi)),
                );
                let subs = extract_subcolumns(yc);
                let rep_count = subs.len().clamp(1, 512);
                for (si, sc) in subs.iter().take(rep_count).enumerate() {
                    for (r, d_el) in sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                            patch.put(r, phys_c + si, Field::Number, cell);
                            max_row = max_row.max(r + 1);
                        }
                    }
                }
                phys_c += rep_count;
                groups.push(Series {
                    id: format!("c{yi}"),
                    title: gtitle,
                    values: if rep_count == 1 {
                        ValueLayout::Single
                    } else {
                        ValueLayout::Replicates { count: rep_count }
                    },
                });
            }

            TableSchema::Grouped {
                row_factor: NamedColumn {
                    id: "row".into(),
                    title: sanitize_title(&rf_title, "Row title".into()),
                },
                groups,
            }
        } else {
            // OneWay -> Column table
            let mut columns = Vec::new();
            for (yi, yc) in y_cols.iter().take(MAX_GROUPS).enumerate() {
                let ctitle = sanitize_title(
                    &yc.first_child("Title")
                        .map(XmlElem::text_content)
                        .unwrap_or_default(),
                    format!("Column {}", col_letters(yi)),
                );
                if let Some(first_sc) = extract_subcolumns(yc).first() {
                    for (r, d_el) in first_sc.iter().enumerate() {
                        if r >= MAX_ROWS {
                            break;
                        }
                        if let Some(cell) = parse_numeric_cell(d_el, asterisk_excl) {
                            patch.put(r, yi, Field::Number, cell);
                            max_row = max_row.max(r + 1);
                        }
                    }
                }
                columns.push(NamedColumn {
                    id: format!("c{yi}"),
                    title: ctitle,
                });
            }
            TableSchema::Column { columns }
        };

        schema.validate()?;
        let row_count = max_row.max(32).min(MAX_ROWS);
        let mut store = Store::default();
        store.patch(patch);

        nodes.push(DagNode {
            id: node_id.clone(),
            title: table_title,
            inputs: vec![],
            payload: Payload::Data {
                table: DataTable {
                    storage_id: node_id.clone(),
                    row_count,
                    schema,
                    derivation: None,
                },
            },
        });
        stores.insert(node_id.clone(), store);
        row_indices.insert(node_id, RowIndex::new(row_count));
    }

    if nodes.is_empty() {
        return Err("No importable data tables were found in this .pzfx file.".into());
    }

    let doc = ProjectDocument {
        format_version: 1,
        project_id: "imported-pzfx".into(),
        title: proj_title,
        revision: "0".into(),
        nodes,
    };
    Dag::compile(&doc.nodes)?;

    Ok(Snapshot {
        doc,
        stores,
        row_indices,
        definitions: BTreeMap::new(),
        graph_definitions: BTreeMap::new(),
        caches: BTreeMap::new(),
    })
}
