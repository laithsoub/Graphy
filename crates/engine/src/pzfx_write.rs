//! Writes Prism XML projects that Prism 5 and later open directly: every table type, summary
//! subcolumns, exclusions and Info sheets. Layout follows files saved by Prism itself.
use super::*;

fn escape(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for c in text.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\n' | '\t' => out.push(c),
            c if c.is_control() => {}
            c => out.push(c),
        }
    }
    out
}

struct Table<'a> {
    store: &'a Store,
    rows: usize,
}
impl Table<'_> {
    fn text(&self, r: usize, c: usize) -> String {
        let cell = self.store.get(r, c);
        let mut text = escape(&display(&cell));
        if cell.excluded && !text.is_empty() {
            text.push('*');
        }
        text
    }
    fn subcolumn(&self, out: &mut String, cell: impl Fn(usize) -> String) {
        out.push_str("<Subcolumn>\n");
        for r in 0..self.rows {
            out.push_str("<d>");
            out.push_str(&cell(r));
            out.push_str("</d>\n");
        }
        out.push_str("</Subcolumn>\n");
    }
    fn y(&self, out: &mut String, title: &str, at: usize, width: usize, total: usize, extra: &str) {
        out.push_str(&format!(
            "<YColumn Width=\"{}\" Decimals=\"6\" Subcolumns=\"{total}\"{extra}>\n<Title>{}</Title>\n",
            81 * total,
            escape(title)
        ));
        for s in 0..total {
            // Prism needs the same number of replicates in every data set.
            self.subcolumn(out, |r| if s < width { self.text(r, at + s) } else { String::new() });
        }
        out.push_str("</YColumn>\n");
    }
    fn x(&self, out: &mut String, x: &XColumn) {
        let title = escape(&x.title);
        let dates = x.scale == XScale::Date;
        let day = |r: usize| match self.store.get(r, 0).value {
            Some(Value::Date(d)) => Some(d),
            _ => None,
        };
        let first = (0..self.rows).filter_map(day).min().unwrap_or(0);
        let star = |r: usize| if self.store.get(r, 0).excluded { "*" } else { "" };
        for (tag, version) in [("XColumn", ""), ("XAdvancedColumn", " Version=\"1\"")] {
            out.push_str(&format!(
                "<{tag}{version} Width=\"81\" Decimals=\"6\" Subcolumns=\"1\">\n<Title>{title}</Title>\n"
            ));
            self.subcolumn(out, |r| match day(r) {
                Some(d) if dates && tag == "XColumn" => format!("{}{}", d - first, star(r)),
                Some(d) if dates => {
                    let date = epoch() + chrono::Duration::days(d as i64);
                    format!("{}{}", date.format("%-d-%b-%Y"), star(r))
                }
                _ => self.text(r, 0),
            });
            out.push_str(&format!("</{tag}>\n"));
        }
    }
    fn row_titles(&self, out: &mut String) {
        out.push_str("<RowTitlesColumn Width=\"81\">\n");
        self.subcolumn(out, |r| escape(&display(&self.store.get(r, 0))));
        out.push_str("</RowTitlesColumn>\n");
    }
}

fn table(out: &mut String, index: usize, title: &str, t: &DataTable, store: &Store) -> Fallible<()> {
    let sheet = Table {
        store,
        rows: store.populated_rows().last().map_or(0, |r| r + 1),
    };
    let none: &[Series] = &[];
    let (kind, extended, x, ys) = match &t.schema {
        TableSchema::Column { .. } => ("OneWay", "", None, none),
        TableSchema::MultipleVariables { .. } => ("OneWay", "MultipleVariables", None, none),
        TableSchema::Xy { x, y } => ("XY", "", Some(x), y.as_slice()),
        TableSchema::Survival { x, y } => ("Survival", "", Some(x), y.as_slice()),
        TableSchema::Grouped { groups, .. } => ("TwoWay", "", None, groups.as_slice()),
        TableSchema::Contingency { groups, .. } => ("Contingency", "", None, groups.as_slice()),
        TableSchema::PartsOfWhole { groups, .. } => ("PartsOfWhole", "", None, groups.as_slice()),
        TableSchema::Nested { groups } => ("TwoWay", "Nested", None, groups.as_slice()),
    };
    let summary: BTreeSet<&str> = ys.iter().filter_map(|y| y.values.layout_code()).collect();
    if summary.len() > 1 || (!summary.is_empty() && ys.iter().any(|y| !y.values.is_summary())) {
        return Err(format!(
            "\"{title}\" mixes subcolumn formats. Prism needs one format per table."
        ));
    }
    let total = ys.iter().map(Series::width).max().unwrap_or(1);
    let format = match summary.iter().next() {
        Some(&"meanSdN") => " YFormat=\"SDN\"".to_owned(),
        Some(&"meanSemN") => " YFormat=\"SEN\"".to_owned(),
        Some(_) => " YFormat=\"low-high\"".to_owned(),
        None if matches!(kind, "XY" | "TwoWay" | "PartsOfWhole") => {
            format!(" YFormat=\"replicates\" Replicates=\"{total}\"")
        }
        None => String::new(),
    };
    let x_format = match x.map(|x| x.scale) {
        None => "none",
        Some(XScale::Date) => "date",
        Some(_) => "numbers",
    };
    let extended = if extended.is_empty() {
        String::new()
    } else {
        format!(" ExtTableType=\"{extended}\"")
    };
    out.push_str(&format!(
        "<Table ID=\"Table{index}\" XFormat=\"{x_format}\"{format} TableType=\"{kind}\"{extended} EVFormat=\"AsteriskAfterNumber\">\n<Title>{}</Title>\n",
        escape(title)
    ));
    let mut at = 0;
    if let Some(x) = x {
        sheet.x(out, x);
        at = 1;
    } else if matches!(
        t.schema,
        TableSchema::Grouped { .. } | TableSchema::Contingency { .. } | TableSchema::PartsOfWhole { .. }
    ) {
        sheet.row_titles(out);
        at = 1;
    } else if matches!(t.schema, TableSchema::Nested { .. }) {
        out.push_str("<RowTitlesColumn Width=\"81\">\n<Subcolumn></Subcolumn>\n</RowTitlesColumn>\n");
    }
    match &t.schema {
        TableSchema::Column { columns } => {
            for (c, column) in columns.iter().enumerate() {
                sheet.y(out, &column.title, c, 1, 1, "");
            }
        }
        TableSchema::MultipleVariables { columns } => {
            for (c, column) in columns.iter().enumerate() {
                let kind = if column.role == VariableRole::Continuous {
                    " MVType=\"Manual|Continues\""
                } else {
                    " MVType=\"Manual|Categorical\""
                };
                sheet.y(out, &column.title, c, 1, 1, kind);
            }
        }
        _ => {
            for y in ys {
                sheet.y(out, &y.title, at, y.width(), total, "");
                at += y.width();
            }
        }
    }
    out.push_str("</Table>\n");
    Ok(())
}

/// Writes the listed data and Info sheets, or the whole project when `ids` is empty.
pub(crate) fn write(s: &Snapshot, ids: &[String]) -> Fallible<String> {
    let chosen: Vec<&DagNode> = s
        .doc
        .nodes
        .iter()
        .filter(|n| ids.is_empty() || ids.contains(&n.id))
        .collect();
    let infos: Vec<_> = chosen
        .iter()
        .filter_map(|n| match &n.payload {
            Payload::Info { notes, constants } => Some((&n.title, notes, constants)),
            _ => None,
        })
        .collect();
    let tables: Vec<_> = chosen
        .iter()
        .filter_map(|n| n.table().ok().map(|t| (n, t)))
        .collect();
    if tables.is_empty() {
        return Err("Add a data table before exporting to Prism.".into());
    }
    let mut out = String::from("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<GraphPadPrismFile xmlns=\"http://graphpad.com/prism/Prism.htm\" PrismXMLVersion=\"5.00\">\n");
    out.push_str("<Created>\n<OriginalVersion CreatedByProgram=\"Graphy\" CreatedByVersion=\"1\"></OriginalVersion>\n</Created>\n");
    let mut sequence = |tag: &str, prefix: &str, n: usize| {
        if n > 0 {
            out.push_str(&format!("<{tag} Selected=\"{}\">\n", usize::from(prefix == "Table")));
            for i in 0..n {
                let selected = if i == 0 { " Selected=\"1\"" } else { "" };
                out.push_str(&format!("<Ref ID=\"{prefix}{i}\"{selected}></Ref>\n"));
            }
            out.push_str(&format!("</{tag}>\n"));
        }
    };
    sequence("InfoSequence", "Info", infos.len());
    sequence("TableSequence", "Table", tables.len());
    for (i, (title, notes, constants)) in infos.iter().enumerate() {
        out.push_str(&format!(
            "<Info ID=\"Info{i}\">\n<Title>{}</Title>\n<Notes>{}</Notes>\n",
            escape(title),
            escape(notes)
        ));
        for (k, v) in constants.iter() {
            out.push_str(&format!(
                "<Constant><Name>{}</Name><Value>{}</Value></Constant>\n",
                escape(k),
                escape(v)
            ));
        }
        out.push_str("</Info>\n");
    }
    for (i, (node, t)) in tables.iter().enumerate() {
        table(&mut out, i, &node.title, t, &s.stores[&node.id])?;
    }
    out.push_str("</GraphPadPrismFile>\n");
    Ok(out)
}
