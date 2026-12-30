//! Commands stage on cheap snapshots. Only a fully validated edit becomes visible.
use chrono::NaiveDate;
use document::*;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value as Json};
use std::collections::{BTreeMap, BTreeSet};
use store::{Cell, Patch, Store, Value};
#[cfg(test)]
mod tests;
#[cfg(target_arch = "wasm32")]
mod wasm;

const MAX_CELLS: usize = 1_048_576;
const HISTORY: usize = 80;
#[derive(Clone)]
struct Snapshot {
    doc: ProjectDocument,
    stores: BTreeMap<String, Store>,
}
#[derive(Serialize, Deserialize)]
struct File {
    document: ProjectDocument,
    cells: BTreeMap<String, Vec<(usize, usize, String, bool)>>,
}
#[derive(Deserialize)]
struct Rect {
    r: usize,
    c: usize,
    h: usize,
    w: usize,
}
impl Rect {
    fn check(&self, t: &DataTable) -> Fallible<()> {
        if self.h == 0
            || self.w == 0
            || self.h.saturating_mul(self.w) > MAX_CELLS
            || self.r.saturating_add(self.h) > t.row_count
            || self.c.saturating_add(self.w) > t.schema.width()
        {
            Err("Selection is outside the table or exceeds 1,048,576 cells.".into())
        } else {
            Ok(())
        }
    }
}
#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "camelCase")]
enum Command {
    State,
    New {
        title: String,
    },
    Create {
        title: String,
        schema: TableSchema,
        rows: usize,
    },
    Rename {
        id: String,
        title: String,
        column: Option<String>,
    },
    Project {
        title: String,
    },
    Delete {
        id: String,
    },
    Extend {
        id: String,
        rows: usize,
    },
    Paste {
        id: String,
        r: usize,
        c: usize,
        text: String,
    },
    Edit {
        id: String,
        r: usize,
        c: usize,
        text: String,
    },
    Clear {
        id: String,
        rect: Rect,
    },
    Exclude {
        id: String,
        rect: Rect,
    },
    Tile {
        id: String,
        rect: Rect,
    },
    Copy {
        id: String,
        rect: Rect,
    },
    Undo,
    Redo,
    Save,
    Open {
        text: String,
    },
}
pub struct Session {
    active: Snapshot,
    undo: Vec<Snapshot>,
    redo: Vec<Snapshot>,
    revision: u64,
    sequence: u64,
    generations: BTreeMap<String, u64>,
    affected: Vec<String>,
}
fn name(s: String) -> Fallible<String> {
    let s = s.trim();
    if s.is_empty() || s.len() > 256 || s.chars().any(char::is_control) {
        return Err("Enter a name between 1 and 256 bytes without line breaks.".into());
    }
    Ok(s.to_owned())
}
fn epoch() -> NaiveDate {
    NaiveDate::from_ymd_opt(1970, 1, 1).unwrap()
}
fn read_value(s: &str, field: Field) -> Fallible<Option<Value>> {
    let s = s.trim();
    if s.is_empty() {
        return Ok(None);
    }
    Ok(Some(match field {
        Field::Label if s.len() <= 4096 && !s.chars().any(char::is_control) => {
            Value::Text(s.to_owned())
        }
        Field::Label => return Err("Use a single-line row title of up to 4096 bytes".into()),
        Field::Date => {
            let d = NaiveDate::parse_from_str(s, "%Y-%m-%d").map_err(|_| "Expected YYYY-MM-DD")?;
            if d.to_string() != s {
                return Err("Expected YYYY-MM-DD".into());
            }
            Value::Date((d - epoch()).num_days() as i32)
        }
        Field::Number => Value::Number(
            s.parse::<f64>()
                .ok()
                .filter(|v| v.is_finite())
                .ok_or("Expected a finite number")?,
        ),
    }))
}
fn display(cell: &Cell) -> String {
    match &cell.value {
        Some(Value::Number(n)) => n.to_string(),
        Some(Value::Text(s)) => s.clone(),
        Some(Value::Date(days)) => (epoch() + chrono::Duration::days(*days as i64)).to_string(),
        None => String::new(),
    }
}
fn empty(title: String) -> Snapshot {
    Snapshot {
        doc: ProjectDocument {
            format_version: 1,
            project_id: "local".into(),
            title,
            revision: "0".into(),
            nodes: vec![],
        },
        stores: BTreeMap::new(),
    }
}
impl Snapshot {
    fn table(&self, id: &str) -> Fallible<&DataTable> {
        self.doc
            .nodes
            .iter()
            .find(|n| n.id == id)
            .ok_or("Unknown table")?
            .table()
    }
    fn rows(&mut self, id: &str, rows: usize) -> Fallible<()> {
        if !(1..=MAX_ROWS).contains(&rows) {
            return Err("Row limit is 16,777,216.".into());
        }
        if let Some(DagNode {
            payload: Payload::Data { table },
            ..
        }) = self.doc.nodes.iter_mut().find(|n| n.id == id)
        {
            table.row_count = rows;
            Ok(())
        } else {
            Err("Unknown table".into())
        }
    }
    fn paste(&mut self, id: &str, r: usize, c: usize, text: &str, single: bool) -> Fallible<()> {
        let t = self.table(id)?;
        let store = &self.stores[id];
        let mut patch = Patch::default();
        let mut height = 0;
        let mut width = 0;
        let mut append = |record: Vec<&str>| -> Fallible<()> {
            if height == 0 {
                width = record.len()
            }
            if record.len() != width {
                return Err(format!(
                    "Clipboard row {} has a different width.",
                    height + 1
                ));
            }
            if r.saturating_add(height) >= MAX_ROWS || c.saturating_add(width) > t.schema.width() {
                return Err(format!(
                    "Clipboard row {} exceeds the table. Check the starting cell and column count.",
                    height + 1
                ));
            }
            if (height + 1).saturating_mul(width) > MAX_CELLS {
                return Err("Paste at most 1,048,576 cells at a time.".into());
            }
            for (j, s) in record.into_iter().enumerate() {
                let field = t.schema.field(c + j);
                let value = read_value(s, field)
                    .map_err(|e| format!("Row {}, column {} · {e}", height + 1, j + 1))?;
                let excluded = value.is_some() && store.get(r + height, c + j).excluded;
                patch.put(r + height, c + j, field, Cell { value, excluded });
            }
            height += 1;
            Ok(())
        };
        if single || text.is_empty() {
            append(vec![text])?
        } else {
            // Preserve empty rows and trailing fields from the spreadsheet clipboard.
            let normalized = text.replace("\r\n", "\n").replace('\r', "\n");
            for line in normalized
                .strip_suffix('\n')
                .unwrap_or(&normalized)
                .split('\n')
            {
                append(line.split('\t').collect())?
            }
        }
        let count = t.row_count.max(r + height);
        self.rows(id, count)?;
        self.stores.get_mut(id).unwrap().patch(patch);
        Ok(())
    }
    fn file(&self) -> Fallible<String> {
        serde_json::to_string(&File {
            document: self.doc.clone(),
            cells: self
                .stores
                .iter()
                .map(|(id, s)| {
                    (
                        id.clone(),
                        s.populated()
                            .map(|(r, c, cell)| (r, c, display(&cell), cell.excluded))
                            .collect(),
                    )
                })
                .collect(),
        })
        .map_err(|e| e.to_string())
    }
    fn open(text: &str) -> Fallible<Self> {
        let File {
            document: doc,
            mut cells,
        } = serde_json::from_str(text).map_err(|_| "Invalid Graphy project file.")?;
        if doc.format_version != 1 {
            return Err("Unsupported project version.".into());
        }
        Dag::compile(&doc.nodes)?;
        let mut stores = BTreeMap::new();
        for n in &doc.nodes {
            let t = n.table()?;
            t.schema.validate()?;
            if t.storage_id != n.id
                || !n.inputs.is_empty()
                || !(1..=MAX_ROWS).contains(&t.row_count)
            {
                return Err("Invalid raw table.".into());
            }
            let mut store = Store::default();
            let mut patch = Patch::default();
            let mut seen = BTreeSet::new();
            for (r, c, s, excluded) in cells.remove(&n.id).ok_or("Missing table data")? {
                if r >= t.row_count || c >= t.schema.width() || !seen.insert((r, c)) {
                    return Err("Invalid stored coordinate.".into());
                }
                let field = t.schema.field(c);
                let value = read_value(&s, field)?;
                if value.is_none() || (field == Field::Label && excluded) {
                    return Err("Invalid stored value.".into());
                }
                patch.put(r, c, field, Cell { value, excluded })
            }
            store.patch(patch);
            stores.insert(n.id.clone(), store);
        }
        if !cells.is_empty() {
            return Err("Unreferenced table data.".into());
        }
        Ok(Self { doc, stores })
    }
}
impl Default for Session {
    fn default() -> Self {
        Self {
            active: empty("Untitled project".into()),
            undo: vec![],
            redo: vec![],
            revision: 0,
            sequence: 0,
            generations: BTreeMap::new(),
            affected: vec![],
        }
    }
}
impl Session {
    fn state(&self) -> Json {
        json!({"document":self.active.doc,"canUndo":!self.undo.is_empty(),"canRedo":!self.redo.is_empty(),"affected":self.affected})
    }
    pub fn dispatch(&mut self, input: Json) -> Fallible<Json> {
        let cmd: Command = serde_json::from_value(input).map_err(|e| e.to_string())?;
        let mut next;
        let mut changed = None;
        match cmd {
            Command::State => return Ok(self.state()),
            Command::Save => return Ok(Json::String(self.active.file()?)),
            Command::Tile { ref id, ref rect } | Command::Copy { ref id, ref rect } => {
                rect.check(self.active.table(id)?)?;
                let store = &self.active.stores[id];
                let copy = matches!(cmd, Command::Copy { .. });
                let mut lines = Vec::new();
                let mut rows = Vec::new();
                for r in rect.r..rect.r + rect.h {
                    let mut row = Vec::new();
                    let mut fields = Vec::new();
                    for c in rect.c..rect.c + rect.w {
                        let cell = store.get(r, c);
                        if copy {
                            fields.push(display(&cell))
                        } else {
                            row.push((display(&cell), cell.excluded))
                        }
                    }
                    if copy {
                        lines.push(fields.join("\t"))
                    } else {
                        rows.push(row)
                    }
                }
                return Ok(if copy {
                    Json::String(lines.join("\r\n"))
                } else {
                    json!(rows)
                });
            }
            Command::Undo => {
                next = self.undo.pop().ok_or("Nothing to undo.")?;
                self.redo.push(self.active.clone());
            }
            Command::Redo => {
                next = self.redo.pop().ok_or("Nothing to redo.")?;
                self.undo.push(self.active.clone());
            }
            edit => {
                next = self.active.clone();
                match edit {
                    Command::New { title } => {
                        next = empty(name(title)?);
                    }
                    Command::Open { text } => {
                        next = Snapshot::open(&text)?;
                    }
                    Command::Project { title } => next.doc.title = name(title)?,
                    Command::Create {
                        title,
                        schema,
                        rows,
                    } => {
                        schema.validate()?;
                        if !(1..=MAX_ROWS).contains(&rows) {
                            return Err("Choose 1–16,777,216 rows.".into());
                        }
                        let id = loop {
                            self.sequence += 1;
                            let id = format!("t{}", self.sequence);
                            if !next.stores.contains_key(&id) {
                                break id;
                            }
                        };
                        let table = DataTable {
                            schema,
                            storage_id: id.clone(),
                            row_count: rows,
                        };
                        next.doc.nodes.push(DagNode {
                            id: id.clone(),
                            title: name(title)?,
                            inputs: vec![],
                            payload: Payload::Data { table },
                        });
                        next.stores.insert(id.clone(), Store::default());
                        changed = Some(id)
                    }
                    Command::Rename { id, title, column } => {
                        let n = next
                            .doc
                            .nodes
                            .iter_mut()
                            .find(|n| n.id == id)
                            .ok_or("Unknown table")?;
                        if let Some(key) = column {
                            if let Payload::Data { table } = &mut n.payload {
                                table.schema.rename(&key, name(title)?)?
                            }
                        } else {
                            n.title = name(title)?
                        }
                        changed = Some(id)
                    }
                    Command::Delete { id } => {
                        next.stores.remove(&id).ok_or("Unknown table")?;
                        next.doc.nodes.retain(|n| n.id != id);
                    }
                    Command::Extend { id, rows } => {
                        let count = next.table(&id)?.row_count.saturating_add(rows);
                        next.rows(&id, count)?;
                        changed = Some(id)
                    }
                    Command::Edit { id, r, c, text } => {
                        next.paste(&id, r, c, &text, true)?;
                        changed = Some(id)
                    }
                    Command::Paste { id, r, c, text } => {
                        next.paste(&id, r, c, &text, false)?;
                        changed = Some(id)
                    }
                    Command::Exclude { ref id, ref rect } | Command::Clear { ref id, ref rect } => {
                        let exclude = matches!(edit, Command::Exclude { .. });
                        let t = next.table(id)?;
                        rect.check(t)?;
                        let mut patch = Patch::default();
                        for r in rect.r..rect.r + rect.h {
                            for c in rect.c..rect.c + rect.w {
                                let field = t.schema.field(c);
                                let mut cell = next.stores[id].get(r, c);
                                if cell.value.is_none() {
                                    continue;
                                }
                                if exclude {
                                    if field == Field::Label {
                                        continue;
                                    }
                                    cell.excluded = !cell.excluded
                                } else {
                                    cell = Cell::default()
                                }
                                patch.put(r, c, field, cell)
                            }
                        }
                        next.stores.get_mut(id).unwrap().patch(patch);
                        changed = Some(id.clone())
                    }
                    _ => unreachable!(),
                }
                Dag::compile(&next.doc.nodes)?;
                self.undo.push(self.active.clone());
                if self.revision == 0
                    && self.active.doc.nodes.is_empty()
                    && !next.doc.nodes.is_empty()
                    && changed.is_none()
                {
                    self.undo.clear();
                }
                if self.undo.len() > HISTORY {
                    self.undo.remove(0);
                }
                self.redo.clear();
            }
        }
        let graph = Dag::compile(&next.doc.nodes)?;
        self.affected = match changed {
            Some(id) => graph.affected(&id),
            None => next.doc.nodes.iter().map(|n| n.id.clone()).collect(),
        };
        self.revision += 1;
        for id in &self.affected {
            self.generations.insert(id.clone(), self.revision);
        }
        next.doc.revision = self.revision.to_string();
        self.active = next;
        Ok(self.state())
    }
    pub fn current(&self, id: &str, version: u64) -> bool {
        self.generations.get(id) == Some(&version)
            && self.active.doc.nodes.iter().any(|n| n.id == id)
    }
}
