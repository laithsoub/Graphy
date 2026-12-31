//! Shared landing point for GraphPad Prism projects. `pzfx` (XML) and `prism` (ZIP of JSON
//! and CSV) both describe their sheets as `Sheet`, and `build` turns those into Graphy tables.
//!
//! Nothing is dropped silently. Every conversion or unreadable value is written to an
//! "Import notes" Info sheet that travels with the project.
use crate::prism_analyses::{convert, Ready, Stored, Target};
use super::*;

const MAX_REPS: usize = 512;

/// Raw cell text and whether Prism excluded the value.
pub(crate) type Raw = (String, bool);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Kind {
    Column,
    Xy,
    Grouped,
    Contingency,
    Survival,
    Parts,
    Nested,
    Variables,
}

/// What the subcolumns of each data set mean.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Layout {
    Values,
    Sd,
    Se,
    Cv,
    SdN,
    SeN,
    CvN,
    /// Mean, distance up, distance down.
    Errors,
    /// Mean, upper limit, lower limit.
    Limits,
}
impl Layout {
    pub(crate) fn width(self) -> Option<usize> {
        match self {
            Self::Values => None,
            Self::Sd | Self::Se | Self::Cv => Some(2),
            _ => Some(3),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) enum XFormat {
    Number,
    Date,
    Elapsed,
    Series { start: f64, step: f64 },
    /// Start and end dates in two subcolumns, used by survival tables.
    StartEnd,
}

#[derive(Clone, Debug, Default)]
pub(crate) struct Data {
    pub title: String,
    pub subs: Vec<Vec<Raw>>,
    pub role: Option<VariableRole>,
    /// Prism's identifier, used to reconnect analyses.
    pub uid: String,
}

#[derive(Clone, Debug)]
pub(crate) struct Sheet {
    pub title: String,
    pub kind: Kind,
    pub layout: Layout,
    pub x: Option<(Data, XFormat)>,
    pub rows: Option<Data>,
    pub ys: Vec<Data>,
    /// Names the user gave to replicates, such as animal IDs.
    pub sub_titles: Vec<String>,
}

#[derive(Clone, Debug, Default)]
pub(crate) struct InfoSheet {
    pub title: String,
    pub constants: Vec<(String, String)>,
    pub notes: String,
}

/// Limits text to what sheet and column names accept (256 bytes, one line).
pub(crate) fn clean_title(raw: &str, fallback: impl Into<String>) -> String {
    let clean: String = raw
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    let mut text = clean.split_whitespace().collect::<Vec<_>>().join(" ");
    if text.len() > 256 {
        text = shorten(&text, 256).trim_end().to_owned();
    }
    if text.is_empty() {
        fallback.into()
    } else {
        text
    }
}

/// Cuts text to a byte limit without splitting a character.
fn shorten(text: &str, limit: usize) -> String {
    let mut end = text.len().min(limit);
    while !text.is_char_boundary(end) {
        end -= 1;
    }
    text[..end].to_owned()
}

pub(crate) fn col_letters(mut idx: usize) -> String {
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

fn number(text: &str) -> Option<f64> {
    text.trim().parse::<f64>().ok().filter(|v| v.is_finite())
}

/// Accepts the date spellings Prism writes: 2024-09-06 00:00:00 and 16-Jan-2004.
fn date(text: &str) -> Option<NaiveDate> {
    let text = text.trim();
    let day = text.split([' ', 'T']).next().unwrap_or("");
    ["%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y"]
        .iter()
        .find_map(|f| NaiveDate::parse_from_str(day, f).ok())
}

/// Turns `h:mm:ss.fff` into seconds. Plain numbers pass through.
fn elapsed(text: &str) -> Option<f64> {
    if !text.contains(':') {
        return number(text);
    }
    let (negative, body) = match text.trim().strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, text.trim()),
    };
    let mut total = 0.0;
    for part in body.split(':') {
        total = total * 60.0 + number(part).filter(|v| *v >= 0.0)?;
    }
    Some(if negative { -total } else { total })
}

struct Writer<'a> {
    patch: Patch,
    rows: usize,
    /// Cells that hold text where a number belongs, by column title.
    unreadable: BTreeMap<String, (usize, String)>,
    schema: &'a TableSchema,
}
impl Writer<'_> {
    fn put(&mut self, r: usize, c: usize, value: Value, excluded: bool) {
        if r >= MAX_ROWS {
            return;
        }
        let field = self.schema.field(c);
        self.patch.put(
            r,
            c,
            field,
            Cell {
                value: Some(value),
                excluded,
            },
        );
        self.rows = self.rows.max(r + 1);
    }
    fn reject(&mut self, column: &str, text: &str) {
        let entry = self
            .unreadable
            .entry(column.to_owned())
            .or_insert_with(|| (0, text.chars().take(40).collect()));
        entry.0 += 1;
    }
    /// Stores text that must satisfy the column's own rule (count, status, nonnegative...).
    fn number(&mut self, r: usize, c: usize, column: &str, raw: &Raw) {
        let text = raw.0.trim();
        if text.is_empty() {
            return;
        }
        match read_value(text, self.schema.field(c)) {
            Ok(Some(value)) => self.put(r, c, value, raw.1),
            _ => self.reject(column, text),
        }
    }
    fn label(&mut self, r: usize, c: usize, raw: &Raw) {
        let text: String = raw
            .0
            .chars()
            .map(|c| if c.is_control() { ' ' } else { c })
            .collect();
        let text = shorten(text.trim(), 4096);
        if !text.is_empty() {
            self.put(r, c, Value::Text(text), raw.1);
        }
    }
}

fn has_text(data: &Option<Data>) -> bool {
    data.as_ref()
        .is_some_and(|d| d.subs.iter().flatten().any(|c| !c.0.trim().is_empty()))
}

/// Values that would break the table's own rule, so the sheet needs a more general type.
fn all_values(ys: &[Data], ok: impl Fn(f64) -> bool) -> bool {
    ys.iter()
        .flat_map(|y| y.subs.iter().flatten())
        .filter_map(|c| number(&c.0))
        .all(ok)
}

struct Built {
    title: String,
    schema: TableSchema,
    patch: Patch,
    rows: usize,
}

fn build_sheet(mut sheet: Sheet, notes: &mut Vec<String>) -> Fallible<Built> {
    let title = sheet.title.clone();
    let mut note = |text: String| notes.push(format!("{title}: {text}"));

    if sheet.ys.len() > MAX_GROUPS {
        return Err(format!(
            "\"{title}\" has {} data sets. Graphy tables hold up to 2,048.",
            sheet.ys.len()
        ));
    }
    let widest = sheet.ys.iter().map(|y| y.subs.len()).max().unwrap_or(1);
    if sheet.layout == Layout::Values && widest > MAX_REPS {
        return Err(format!(
            "\"{title}\" has {widest} replicates. Graphy tables hold up to 512."
        ));
    }

    // Choose the closest table that can hold every value.
    if sheet.kind == Kind::Column && (widest > 1 || sheet.layout != Layout::Values) {
        sheet.kind = Kind::Grouped;
    }
    if sheet.kind == Kind::Contingency
        && (sheet.ys.len() < 2
            || widest > 1
            || !all_values(&sheet.ys, |v| {
                (0.0..=2147483647.0).contains(&v) && v.fract() == 0.0
            }))
    {
        note("has values that are not whole counts, so it was opened as a Grouped table.".into());
        sheet.kind = Kind::Grouped;
    }
    if sheet.kind == Kind::Parts
        && (sheet.ys.len() != 1 || widest > 1 || !all_values(&sheet.ys, |v| v >= 0.0))
    {
        note("has several value columns or negative values, so it was opened as a Grouped table.".into());
        sheet.kind = Kind::Grouped;
    }
    if sheet.kind == Kind::Survival
        && (sheet.x.is_none() || widest > 1 || !all_values(&sheet.ys, |v| v == 0.0 || v == 1.0))
    {
        note("uses event codes other than 0 and 1, so it was opened as an XY table.".into());
        sheet.kind = if sheet.x.is_some() { Kind::Xy } else { Kind::Grouped };
    }
    if sheet.kind == Kind::Nested && sheet.layout != Layout::Values {
        sheet.kind = Kind::Grouped;
    }

    let name = |d: &Data, i: usize, what: &str| {
        clean_title(&d.title, format!("{what} {}", col_letters(i)))
    };
    let summary = match sheet.layout {
        Layout::Values => None,
        Layout::SdN | Layout::CvN => Some(ValueLayout::MeanSdN),
        Layout::SeN => Some(ValueLayout::MeanSemN),
        _ => Some(ValueLayout::MeanUpperLower),
    };
    match sheet.layout {
        Layout::Sd => note("stores mean and SD without N. The SD is kept as the error bar above and below each mean.".into()),
        Layout::Se => note("stores mean and SEM without N. The SEM is kept as the error bar above and below each mean.".into()),
        Layout::Cv => note("stores mean and %CV without N. The CV was converted to an SD and kept as the error bar.".into()),
        Layout::CvN => note("stores mean, %CV and N. The CV was converted to an SD.".into()),
        Layout::Limits => note("stores upper and lower limits. They were converted to distances from the mean.".into()),
        _ => {}
    }
    let series = |what: &str, single: bool| -> Vec<Series> {
        sheet
            .ys
            .iter()
            .enumerate()
            .map(|(i, y)| Series {
                id: format!("c{i}"),
                title: name(y, i, what),
                values: match &summary {
                    Some(layout) => layout.clone(),
                    None if single || y.subs.len() < 2 => ValueLayout::Single,
                    None => ValueLayout::Replicates { count: y.subs.len() },
                },
            })
            .collect()
    };
    let row_factor = |fallback: &str| NamedColumn {
        id: "row".into(),
        title: clean_title(
            sheet.rows.as_ref().map_or("", |r| r.title.as_str()),
            fallback,
        ),
    };
    let x_title = |fallback: &str| {
        clean_title(sheet.x.as_ref().map_or("", |x| x.0.title.as_str()), fallback)
    };

    let mut x_format = sheet.x.as_ref().map(|x| x.1);
    if x_format == Some(XFormat::Date) && sheet.kind == Kind::Xy {
        // Keep calendar dates only if every one can be read.
        let ok = sheet.x.as_ref().unwrap().0.subs.first().is_some_and(|s| {
            s.iter().all(|c| c.0.trim().is_empty() || date(&c.0).is_some())
        });
        if !ok {
            x_format = Some(XFormat::Number);
        }
    }
    let schema = match sheet.kind {
        Kind::Column => TableSchema::Column {
            columns: sheet
                .ys
                .iter()
                .enumerate()
                .map(|(i, y)| NamedColumn {
                    id: format!("c{i}"),
                    title: name(y, i, "Column"),
                })
                .collect(),
        },
        Kind::Variables => {
            let mut used = BTreeSet::new();
            let columns = sheet
                .ys
                .iter()
                .enumerate()
                .map(|(i, y)| {
                    let base = name(y, i, "Variable");
                    let mut title = base.clone();
                    let mut n = 2;
                    while !used.insert(title.clone()) {
                        let suffix = format!(" ({n})");
                        title = format!("{}{suffix}", shorten(&base, 256 - suffix.len()));
                        n += 1;
                    }
                    let numeric = y
                        .subs
                        .iter()
                        .flatten()
                        .all(|c| c.0.trim().is_empty() || number(&c.0).is_some());
                    Variable {
                        id: format!("c{i}"),
                        title,
                        role: match y.role {
                            Some(VariableRole::Continuous) | None if numeric => {
                                VariableRole::Continuous
                            }
                            Some(VariableRole::Label) => VariableRole::Label,
                            _ => VariableRole::Categorical,
                        },
                        formula: None,
                    }
                })
                .collect();
            TableSchema::MultipleVariables { columns }
        }
        Kind::Nested => TableSchema::Nested {
            groups: series("Group", false),
        },
        Kind::Grouped => TableSchema::Grouped {
            row_factor: row_factor("Row title"),
            groups: series("Group", false),
        },
        Kind::Contingency => TableSchema::Contingency {
            row_factor: row_factor("Row"),
            groups: series("Outcome", true),
        },
        Kind::Parts => TableSchema::PartsOfWhole {
            row_factor: row_factor("Category"),
            groups: series("Value", true),
        },
        Kind::Survival => TableSchema::Survival {
            x: XColumn {
                id: "x".into(),
                title: x_title("Elapsed time"),
                scale: XScale::Elapsed,
            },
            y: series("Group", true),
        },
        Kind::Xy => TableSchema::Xy {
            x: XColumn {
                id: "x".into(),
                title: x_title("X"),
                scale: match x_format {
                    Some(XFormat::Date) => XScale::Date,
                    Some(XFormat::Elapsed) => XScale::Elapsed,
                    _ => XScale::Number,
                },
            },
            y: series("Group", false),
        },
    };
    schema.validate().map_err(|e| format!("\"{title}\": {e}"))?;

    let mut w = Writer {
        patch: Patch::default(),
        rows: 0,
        unreadable: BTreeMap::new(),
        schema: &schema,
    };
    let mut offset = 0;
    match sheet.kind {
        Kind::Xy | Kind::Survival => {
            offset = 1;
            let deepest = sheet
                .ys
                .iter()
                .flat_map(|y| &y.subs)
                .map(|s| s.iter().rposition(|c| !c.0.trim().is_empty()).map_or(0, |r| r + 1))
                .max()
                .unwrap_or(0);
            if let Some((x, _)) = &sheet.x {
                let first = x.subs.first().map(Vec::as_slice).unwrap_or(&[]);
                match x_format {
                    Some(XFormat::Series { start, step }) => {
                        for r in 0..deepest {
                            w.put(r, 0, Value::Number(start + step * r as f64), false);
                        }
                    }
                    Some(XFormat::StartEnd) => {
                        let ends = x.subs.get(1).map(Vec::as_slice).unwrap_or(&[]);
                        for (r, start) in first.iter().enumerate() {
                            let end = ends.get(r).map_or("", |c| c.0.as_str());
                            if start.0.trim().is_empty() && end.trim().is_empty() {
                                continue;
                            }
                            match (date(&start.0), date(end)) {
                                (Some(a), Some(b)) if b >= a => {
                                    let days = (b - a).num_days() as f64;
                                    w.put(r, 0, Value::Number(days), start.1);
                                }
                                _ => w.reject("X", &format!("{} – {end}", start.0)),
                            }
                        }
                    }
                    Some(XFormat::Date) if sheet.kind == Kind::Xy => {
                        for (r, c) in first.iter().enumerate() {
                            if let Some(d) = date(&c.0) {
                                let days = (d - epoch()).num_days() as i32;
                                w.put(r, 0, Value::Date(days), c.1);
                            }
                        }
                    }
                    Some(XFormat::Elapsed) => {
                        for (r, c) in first.iter().enumerate() {
                            match elapsed(&c.0) {
                                Some(v) if sheet.kind == Kind::Xy || v >= 0.0 => {
                                    w.put(r, 0, Value::Number(v), c.1)
                                }
                                _ if c.0.trim().is_empty() => {}
                                _ => w.reject("X", &c.0),
                            }
                        }
                    }
                    _ => {
                        for (r, c) in first.iter().enumerate() {
                            w.number(r, 0, "X", c);
                        }
                    }
                }
            }
        }
        Kind::Grouped | Kind::Contingency | Kind::Parts => {
            offset = 1;
            if let Some(cells) = sheet.rows.as_ref().and_then(|d| d.subs.first()) {
                for (r, c) in cells.iter().enumerate() {
                    w.label(r, 0, c);
                }
            }
        }
        _ => {}
    }

    for (i, y) in sheet.ys.iter().enumerate() {
        let column = name(y, i, "Column");
        if summary.is_none() {
            for (s, cells) in y.subs.iter().enumerate() {
                for (r, c) in cells.iter().enumerate() {
                    let at = offset + s;
                    if matches!(schema.field(at), Field::Label | Field::Category) {
                        w.label(r, at, c);
                    } else {
                        w.number(r, at, &column, c);
                    }
                }
            }
            offset += y.subs.len().max(1);
            continue;
        }
        let blank: Raw = (String::new(), false);
        let depth = y.subs.iter().map(Vec::len).max().unwrap_or(0);
        for r in 0..depth {
            let at = |s: usize| y.subs.get(s).and_then(|c| c.get(r)).unwrap_or(&blank);
            let (mean, a, b) = (at(0), at(1), at(2));
            w.number(r, offset, &column, mean);
            let value = number(&mean.0);
            // Rewrites the spread in the units Graphy stores, keeping the exclusion flag.
            let mut put = |slot: usize, v: Option<f64>, source: &Raw| {
                if source.0.trim().is_empty() {
                    return;
                }
                match v.filter(|v| v.is_finite() && *v >= 0.0) {
                    Some(v) => w.put(r, offset + slot, Value::Number(v), source.1),
                    None => w.reject(&column, &source.0),
                }
            };
            let spread = number(&a.0);
            let cv = spread.zip(value).map(|(c, m)| m.abs() * c / 100.0);
            match sheet.layout {
                Layout::Sd | Layout::Se => {
                    put(1, spread, a);
                    put(2, spread, a);
                }
                Layout::Cv => {
                    put(1, cv, a);
                    put(2, cv, a);
                }
                Layout::CvN => {
                    put(1, cv, a);
                    w.number(r, offset + 2, &column, b);
                }
                Layout::Limits => {
                    put(1, spread.zip(value).map(|(u, m)| u - m), a);
                    put(2, number(&b.0).zip(value).map(|(l, m)| m - l), b);
                }
                _ => {
                    w.number(r, offset + 1, &column, a);
                    w.number(r, offset + 2, &column, b);
                }
            }
        }
        offset += 3;
    }

    if matches!(sheet.kind, Kind::Column | Kind::Xy | Kind::Survival | Kind::Nested | Kind::Variables)
        && has_text(&sheet.rows)
    {
        let titles: Vec<String> = sheet.rows.as_ref().unwrap().subs[0]
            .iter()
            .enumerate()
            .filter(|(_, c)| !c.0.trim().is_empty())
            .take(200)
            .map(|(r, c)| format!("{} {}", r + 1, clean_title(&c.0, "")))
            .collect();
        note(format!("row titles are listed here because this table type has none. {}", titles.join("; ")));
    }
    if !sheet.sub_titles.is_empty() {
        note(format!(
            "replicate names are listed here because Graphy numbers replicates. {}",
            sheet.sub_titles.join("; ")
        ));
    }
    if matches!(sheet.kind, Kind::Xy)
        && x_format != Some(XFormat::StartEnd)
        && sheet.x.as_ref().is_some_and(|x| {
            x.0.subs.iter().skip(1).flatten().any(|c| !c.0.trim().is_empty())
        })
    {
        note("X error values were not kept. Graphy uses the X values without error.".into());
    }
    for (column, (count, sample)) in &w.unreadable {
        note(format!(
            "{count} cell{} in {column} could not be read as a valid number (for example \"{sample}\") and {} left empty.",
            if *count == 1 { "" } else { "s" },
            if *count == 1 { "was" } else { "were" },
        ));
    }
    let rows = w.rows.clamp(32, MAX_ROWS);
    let patch = w.patch;
    Ok(Built {
        title: clean_title(&sheet.title, "Data"),
        schema,
        patch,
        rows,
    })
}

/// Builds a project. `sheets` keep their order and get IDs `t1`, `t2`, ...
/// Returns the table ID for each source sheet that was opened.
pub(crate) fn build(
    title: Option<&str>,
    sheets: Vec<Sheet>,
    infos: Vec<InfoSheet>,
    mut notes: Vec<String>,
    stored: Vec<Stored>,
) -> Fallible<(Snapshot, Vec<Ready>)> {
    let mut snapshot = empty(clean_title(title.unwrap_or(""), "Imported Prism project"));
    snapshot.doc.project_id = "imported-prism".into();
    let mut ids = Vec::new();
    let mut failures = Vec::new();
    let mut uids = Vec::new();
    for sheet in sheets {
        uids.push(sheet.ys.iter().map(|y| y.uid.clone()).collect::<Vec<_>>());
        if sheet.ys.is_empty() {
            notes.push(format!("Not opened: \"{}\" has no data columns.", sheet.title));
            ids.push(None);
            continue;
        }
        match build_sheet(sheet, &mut notes) {
            Ok(built) => {
                let id = format!("t{}", snapshot.doc.nodes.len() + 1);
                let mut store = Store::default();
                store.patch(built.patch);
                snapshot.doc.nodes.push(DagNode {
                    id: id.clone(),
                    title: built.title,
                    inputs: vec![],
                    payload: Payload::Data {
                        table: DataTable {
                            storage_id: id.clone(),
                            row_count: built.rows,
                            schema: built.schema,
                            derivation: None,
                        },
                    },
                });
                snapshot.stores.insert(id.clone(), store);
                snapshot
                    .row_indices
                    .insert(id.clone(), RowIndex::new(built.rows));
                ids.push(Some(id));
            }
            Err(e) => {
                failures.push(e.clone());
                notes.push(format!("Not opened: {e}"));
                ids.push(None);
            }
        }
    }
    if snapshot.stores.is_empty() {
        return Err(failures
            .into_iter()
            .next()
            .unwrap_or_else(|| "This Prism file has no data tables to open.".into()));
    }
    for info in infos {
        let mut constants = BTreeMap::new();
        for (key, value) in info.constants {
            // Info sheet names feed {{placeholders}}, so they are short and free of braces.
            let key = shorten(&clean_title(&key.replace(['{', '}'], " "), ""), 90);
            if key.is_empty() || constants.len() >= 256 {
                continue;
            }
            let mut unique = key.clone();
            let mut n = 2;
            while constants.contains_key(&unique) {
                unique = format!("{key} {n}");
                n += 1;
            }
            constants.insert(unique, shorten(value.trim(), 4096));
        }
        if constants.values().all(String::is_empty) && info.notes.trim().is_empty() {
            continue;
        }
        push_info(
            &mut snapshot,
            clean_title(&info.title, "Project info"),
            shorten(&info.notes, 1_000_000),
            constants,
        );
    }
    let ready = recreate(&snapshot, stored, &ids, &uids, &mut notes);
    if !notes.is_empty() {
        push_info(&mut snapshot, "Import notes".into(), shorten(&notes.join("\n"), 1_000_000), BTreeMap::new());
    }
    Dag::compile(&snapshot.doc.nodes)?;
    Ok((snapshot, ready))
}

/// Converts stored analyses, and explains in the notes which ones were left out and why.
fn recreate(
    snapshot: &Snapshot,
    stored: Vec<Stored>,
    ids: &[Option<String>],
    uids: &[Vec<String>],
    notes: &mut Vec<String>,
) -> Vec<Ready> {
    let mut ready = Vec::new();
    let mut skipped: Vec<String> = Vec::new();
    for one in stored {
        let title = shorten(&clean_title(&one.title, "Analysis"), 200);
        let made = (|| {
            let at = one.sheet.ok_or("it uses several tables or the results of another analysis")?;
            let source = ids[at].clone().ok_or("its data table was not opened")?;
            let node = snapshot.doc.nodes.iter().find(|n| n.id == source);
            let table = node.and_then(|n| n.table().ok()).ok_or("its data table was not opened")?;
            if ready.len() >= 500 {
                return Err("only the first 500 are recreated".to_owned());
            }
            let target = Target { schema: &table.schema, uids: &uids[at] };
            let (operation, options) = convert(&one, &target)?;
            Ok(Ready { source, title: title.clone(), operation, options })
        })();
        match made {
            Ok(r) => ready.push(r),
            Err(why) => skipped.push(format!("\u{2022} {title}: {why}.")),
        }
    }
    if !ready.is_empty() {
        notes.push(format!(
            "Recreated {} from Prism with the same settings. Graphy computed the results itself.",
            if ready.len() == 1 { "1 analysis".into() } else { format!("{} analyses", ready.len()) }
        ));
    }
    if !skipped.is_empty() {
        notes.push(format!("Analyses to run again in Graphy:\n{}", skipped.join("\n")));
    }
    ready
}

fn push_info(
    snapshot: &mut Snapshot,
    title: String,
    notes: String,
    constants: BTreeMap<String, String>,
) {
    let n = snapshot.doc.nodes.len() + 1;
    snapshot.doc.nodes.push(DagNode {
        id: format!("i{n}"),
        title,
        inputs: vec![],
        payload: Payload::Info { notes, constants },
    });
}
