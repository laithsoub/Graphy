//! Reads GraphPad Prism XML projects (`.pzfx`, and `.xml` data exports): every table type,
//! subcolumn format and X format in the published schema, plus Info sheets.
use crate::interchange::{Data, InfoSheet, Kind, Layout, Raw, Sheet, XFormat};
use document::{Fallible, VariableRole};
use std::collections::{BTreeMap, BTreeSet};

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

        // The Template blob holds graphs in a private format. Skip it without allocating text.
        if name == "Template" {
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

fn is_table(name: &str) -> bool {
    // Prism uses HugeTable and Table1024 when a table is too wide for older versions.
    matches!(name, "Table" | "HugeTable" | "Table1024")
}

fn cell(elem: &XmlElem, asterisk: bool) -> Raw {
    let mut excluded = elem
        .attr("Excluded")
        .is_some_and(|v| v == "1" || v.eq_ignore_ascii_case("true"));
    let mut text = elem.text_content().trim().to_owned();
    if asterisk && text.ends_with('*') {
        text.pop();
        text.truncate(text.trim_end().len());
        excluded = true;
    }
    (text, excluded)
}

fn data(elem: &XmlElem, asterisk: bool) -> Data {
    let mut subs: Vec<Vec<Raw>> = elem
        .child_elems("Subcolumn")
        .map(|s| s.child_elems("d").map(|d| cell(d, asterisk)).collect())
        .collect();
    if subs.is_empty() {
        let direct: Vec<Raw> = elem.child_elems("d").map(|d| cell(d, asterisk)).collect();
        if !direct.is_empty() {
            subs.push(direct);
        }
    }
    Data {
        title: elem
            .first_child("Title")
            .map(XmlElem::text_content)
            .unwrap_or_default(),
        subs,
        role: match elem.attr("MVType") {
            Some(t) if t.to_ascii_lowercase().ends_with("categorical") => Some(VariableRole::Categorical),
            _ => None,
        },
        uid: String::new(),
    }
}

fn info_sheet(elem: &XmlElem) -> InfoSheet {
    let text = |e: &XmlElem, name: &str| {
        e.first_child(name)
            .map(XmlElem::text_content)
            .unwrap_or_default()
    };
    InfoSheet {
        title: text(elem, "Title"),
        constants: elem
            .child_elems("Constant")
            .map(|c| (text(c, "Name"), text(c, "Value")))
            .collect(),
        notes: text(elem, "Notes"),
    }
}

fn sheet(elem: &XmlElem, index: usize) -> Sheet {
    let asterisk = elem.attr("EVFormat") == Some("AsteriskAfterNumber");
    let table_type = elem.attr("TableType").unwrap_or("");
    let is = |name: &str| table_type.eq_ignore_ascii_case(name);
    let extended = elem.attr("ExtTableType").unwrap_or(table_type);
    let ys: Vec<Data> = elem.child_elems("YColumn").map(|y| data(y, asterisk)).collect();
    let layout = match elem.attr("YFormat").unwrap_or("").to_ascii_lowercase().as_str() {
        "sd" => Layout::Sd,
        "se" => Layout::Se,
        "cv" => Layout::Cv,
        "sdn" => Layout::SdN,
        "sen" => Layout::SeN,
        "cvn" => Layout::CvN,
        "low-high" => Layout::Errors,
        "upper-lower-limits" => Layout::Limits,
        _ => Layout::Values,
    };
    let x_name = elem.attr("XFormat").unwrap_or("none").to_ascii_lowercase();
    let attr = |k: &str, default: f64| {
        elem.attr(k)
            .and_then(|v| v.trim().parse::<f64>().ok())
            .unwrap_or(default)
    };
    // XColumn always holds numbers. XAdvancedColumn holds dates and times as typed.
    let plain = elem.first_child("XColumn").map(|x| data(x, asterisk));
    let typed = elem.first_child("XAdvancedColumn").map(|x| data(x, asterisk));
    let x = match x_name.as_str() {
        "none" | "text" => None,
        "series" => Some((
            plain.or(typed).unwrap_or_default(),
            XFormat::Series {
                start: attr("StartAt", 0.0),
                step: attr("Interval", 1.0),
            },
        )),
        "date" => typed.or(plain).map(|x| (x, XFormat::Date)),
        // The plain column already holds the elapsed value in the table's own unit.
        "time" | "elapsed" => plain.or(typed).map(|x| (x, XFormat::Elapsed)),
        "startenddate" => typed.or(plain).map(|x| {
            let format = if x.subs.len() > 1 {
                XFormat::StartEnd
            } else {
                XFormat::Elapsed
            };
            (x, format)
        }),
        _ => plain.or(typed).map(|x| (x, XFormat::Number)),
    };
    let rows = elem.first_child("RowTitlesColumn").map(|r| data(r, false));
    let wide = ys.iter().any(|y| y.subs.len() > 1);
    let kind = if extended.eq_ignore_ascii_case("MultipleVariables") {
        Kind::Variables
    } else if extended.eq_ignore_ascii_case("Nested") {
        Kind::Nested
    } else if is("Survival") {
        Kind::Survival
    } else if is("Contingency") {
        Kind::Contingency
    } else if is("PartsOfWhole") {
        Kind::Parts
    } else if is("XY") || (x.is_some() && !is("OneWay") && !is("TwoWay")) {
        Kind::Xy
    } else if is("TwoWay") || (table_type.is_empty() && (rows.is_some() || wide)) {
        Kind::Grouped
    } else {
        Kind::Column
    };
    Sheet {
        title: elem
            .first_child("Title")
            .map(XmlElem::text_content)
            .filter(|t| !t.trim().is_empty())
            .unwrap_or_else(|| format!("Data {}", index + 1)),
        kind,
        layout,
        x,
        rows,
        ys,
        sub_titles: elem
            .first_child("SubColumnTitles")
            .map(|t| data(t, false))
            .into_iter()
            .flat_map(|d| d.subs)
            .enumerate()
            .filter_map(|(i, cells)| {
                let names: Vec<String> = cells
                    .into_iter()
                    .map(|c| c.0)
                    .filter(|n| !n.is_empty())
                    .collect();
                (!names.is_empty()).then(|| format!("{}: {}", i + 1, names.join(", ")))
            })
            .take(512)
            .collect(),
    }
}

/// Orders elements by a `*Sequence` list, then appends any it leaves out.
fn in_sequence<'a>(
    root: &'a XmlElem,
    sequence: &str,
    wanted: impl Fn(&str) -> bool,
) -> Vec<&'a XmlElem> {
    let all: Vec<&XmlElem> = root
        .children
        .iter()
        .filter_map(|n| match n {
            XmlNode::Elem(e) if wanted(&e.name) => Some(e),
            _ => None,
        })
        .collect();
    let mut used = BTreeSet::new();
    let mut ordered = Vec::new();
    for id in root
        .child_elems(sequence)
        .flat_map(|s| s.child_elems("Ref"))
        .filter_map(|r| r.attr("ID"))
    {
        if let Some(i) = all.iter().position(|e| e.attr("ID") == Some(id)) {
            if used.insert(i) {
                ordered.push(all[i]);
            }
        }
    }
    ordered.extend(
        all.iter()
            .enumerate()
            .filter(|(i, _)| !used.contains(i))
            .map(|(_, e)| *e),
    );
    ordered
}

pub(crate) fn looks_like_pzfx(text: &str) -> bool {
    let trimmed = text.strip_prefix('\u{feff}').unwrap_or(text).trim_start();
    trimmed.starts_with('<') && trimmed.contains("GraphPadPrismFile")
}

/// How the cells of a file or table write fractions.
#[derive(Default)]
struct Decimals {
    dots: usize,
    /// Can only be a decimal comma: `0,5`, `12,34`, `9,47e-15`.
    commas: usize,
}
impl Decimals {
    fn count<'a>(&mut self, cells: impl Iterator<Item = &'a Raw>) {
        for (text, _) in cells {
            if text.contains('.') && text.parse::<f64>().is_ok() {
                self.dots += 1;
            } else if let Some((whole, fraction)) = text.split_once(',') {
                // `1,234` alone could be a thousand, so it never decides.
                let grouped = fraction.len() == 3
                    && !matches!(whole.trim_start_matches('-'), "" | "0")
                    && whole.trim_start_matches('-').len() <= 3;
                if !grouped && comma_number(text).is_some() {
                    self.commas += 1;
                }
            }
        }
    }
    fn is_comma(&self) -> bool {
        self.commas > 0 && self.dots == 0
    }
}

fn comma_number(text: &str) -> Option<String> {
    if text.matches(',').count() != 1 || text.contains('.') {
        return None;
    }
    let fixed = text.replace(',', ".");
    fixed.parse::<f64>().is_ok().then_some(fixed)
}

fn numeric_columns(sheet: &mut Sheet) -> impl Iterator<Item = &mut Data> {
    sheet.x.iter_mut().map(|x| &mut x.0).chain(sheet.ys.iter_mut())
}

/// Prism writes numbers the way the author's computer does, so `1,5` is common in files
/// from most of Europe. Decide per file, or per data set when a file mixes styles.
fn normalize_decimals(sheets: &mut [Sheet]) {
    let mut file = Decimals::default();
    for data in sheets.iter_mut().flat_map(numeric_columns) {
        file.count(data.subs.iter().flatten());
    }
    for data in sheets.iter_mut().flat_map(numeric_columns) {
        let mut own = Decimals::default();
        own.count(data.subs.iter().flatten());
        if file.is_comma() || own.is_comma() {
            for cell in data.subs.iter_mut().flatten() {
                if let Some(fixed) = comma_number(&cell.0) {
                    cell.0 = fixed;
                }
            }
        }
    }
}

/// A column of words (grades, genotypes) is a variable, not a failed measurement.
fn mostly_text(sheet: &Sheet) -> bool {
    sheet.ys.iter().any(|y| {
        let filled = || y.subs.iter().flatten().filter(|c| !c.0.is_empty());
        let total = filled().count();
        total > 0 && filled().filter(|c| c.0.parse::<f64>().is_err()).count() * 2 > total
    })
}

fn find_project(root: XmlElem) -> Option<XmlElem> {
    if root.name == "GraphPadPrismFile" {
        return Some(root);
    }
    // Data exported from Prism as XML sits inside a stylesheet.
    root.children.into_iter().find_map(|n| match n {
        XmlNode::Elem(e) if e.name == "GraphPadPrismFile" => Some(e),
        _ => None,
    })
}

pub(crate) fn read(text: &str) -> Fallible<(Vec<Sheet>, Vec<InfoSheet>)> {
    let root = find_project(Parser::new(text).parse_element(0)?)
        .ok_or("This file is not a GraphPad Prism XML project.")?;
    let mut tables: Vec<Sheet> = in_sequence(&root, "TableSequence", is_table)
        .into_iter()
        .enumerate()
        .map(|(i, t)| sheet(t, i))
        .collect();
    normalize_decimals(&mut tables);
    for sheet in &mut tables {
        if sheet.kind == Kind::Column
            && sheet.ys.iter().all(|y| y.subs.len() < 2)
            && mostly_text(sheet)
        {
            sheet.kind = Kind::Variables;
        }
    }
    let infos = in_sequence(&root, "InfoSequence", |n| n == "Info")
        .into_iter()
        .map(info_sheet)
        .collect();
    Ok((tables, infos))
}
