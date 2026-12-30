//! Serializable project metadata. Viewport, history and scheduling stay outside this tree.
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
pub type Fallible<T> = Result<T, String>;
pub const MAX_ROWS: usize = 16_777_216;
pub const MAX_GROUPS: usize = 2048;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectDocument {
    pub format_version: u32,
    pub project_id: String,
    pub title: String,
    pub revision: String,
    pub nodes: Vec<DagNode>,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct DagNode {
    pub id: String,
    pub title: String,
    pub inputs: Vec<Input>,
    pub payload: Payload,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Input {
    pub slot: String,
    pub source: String,
    pub output: Vec<String>,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum Payload {
    Data { table: DataTable },
    Info { definition: String },
    Analysis { definition: String },
    Result { tab: String },
    Graph { definition: String },
    Layout { definition: String },
}
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DataTable {
    pub storage_id: String,
    pub row_count: usize,
    pub schema: TableSchema,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(
    tag = "kind",
    rename_all = "camelCase",
    rename_all_fields = "camelCase"
)]
pub enum TableSchema {
    Xy {
        x: XColumn,
        y: Vec<Series>,
    },
    Column {
        columns: Vec<NamedColumn>,
    },
    Grouped {
        row_factor: NamedColumn,
        groups: Vec<Series>,
    },
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct NamedColumn {
    pub id: String,
    pub title: String,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct XColumn {
    pub id: String,
    pub title: String,
    pub scale: XScale,
}
#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum XScale {
    Number,
    Date,
    Elapsed,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Series {
    pub id: String,
    pub title: String,
    pub values: ValueLayout,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "mode", rename_all = "camelCase")]
pub enum ValueLayout {
    Single,
    Replicates { count: usize },
}
impl Series {
    pub fn width(&self) -> usize {
        match self.values {
            ValueLayout::Single => 1,
            ValueLayout::Replicates { count } => count,
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Field {
    Number,
    Date,
    Label,
}
impl TableSchema {
    pub fn width(&self) -> usize {
        match self {
            Self::Column { columns } => columns.len(),
            Self::Xy { y, .. } | Self::Grouped { groups: y, .. } => {
                1 + y.iter().map(Series::width).sum::<usize>()
            }
        }
    }
    pub fn field(&self, c: usize) -> Field {
        match (self, c) {
            (Self::Grouped { .. }, 0) => Field::Label,
            (
                Self::Xy {
                    x:
                        XColumn {
                            scale: XScale::Date,
                            ..
                        },
                    ..
                },
                0,
            ) => Field::Date,
            _ => Field::Number,
        }
    }
    pub fn validate(&self) -> Fallible<()> {
        let mut ids = BTreeSet::new();
        let mut check = |id: &str, title: &str, width: usize| -> Fallible<()> {
            if id.is_empty()
                || !ids.insert(id.to_owned())
                || title.trim().is_empty()
                || title.len() > 256
                || !(1..=512).contains(&width)
            {
                return Err("Use unique column IDs, named headers and 1–512 replicates.".into());
            }
            Ok(())
        };
        let count = match self {
            Self::Column { columns } => {
                for c in columns {
                    check(&c.id, &c.title, 1)?
                }
                columns.len()
            }
            Self::Xy { x, y } => {
                check(&x.id, &x.title, 1)?;
                for s in y {
                    check(&s.id, &s.title, s.width())?
                }
                y.len()
            }
            Self::Grouped { row_factor, groups } => {
                check(&row_factor.id, &row_factor.title, 1)?;
                for s in groups {
                    check(&s.id, &s.title, s.width())?
                }
                groups.len()
            }
        };
        if !(1..=MAX_GROUPS).contains(&count) {
            return Err("Choose 1–2,048 data columns.".into());
        }
        Ok(())
    }
    pub fn rename(&mut self, id: &str, name: String) -> Fallible<()> {
        match self {
            Self::Column { columns } => {
                for c in columns {
                    if c.id == id {
                        c.title = name;
                        return Ok(());
                    }
                }
            }
            Self::Xy { x, .. } if x.id == id => {
                x.title = name;
                return Ok(());
            }
            Self::Grouped { row_factor, .. } if row_factor.id == id => {
                row_factor.title = name;
                return Ok(());
            }
            Self::Xy { y, .. } | Self::Grouped { groups: y, .. } => {
                for c in y {
                    if c.id == id {
                        c.title = name;
                        return Ok(());
                    }
                }
            }
        }
        Err("Unknown header".into())
    }
}
impl DagNode {
    pub fn table(&self) -> Fallible<&DataTable> {
        if let Payload::Data { table } = &self.payload {
            Ok(table)
        } else {
            Err("Select a data table.".into())
        }
    }
}
#[derive(Default, Debug)]
pub struct Dag {
    order: Vec<String>,
    next: BTreeMap<String, Vec<String>>,
}
impl Dag {
    pub fn compile(nodes: &[DagNode]) -> Fallible<Self> {
        let mut degree = BTreeMap::new();
        let mut graph = Self::default();
        let mut queue = VecDeque::new();
        for n in nodes {
            if n.id.is_empty() || degree.insert(n.id.clone(), n.inputs.len()).is_some() {
                return Err("Duplicate or missing node ID".into());
            }
            if n.inputs.is_empty() {
                queue.push_back(n.id.clone())
            }
            let mut slots = BTreeSet::new();
            for input in &n.inputs {
                if input.slot.is_empty() || !slots.insert(&input.slot) {
                    return Err("Invalid input slot".into());
                }
                graph
                    .next
                    .entry(input.source.clone())
                    .or_default()
                    .push(n.id.clone());
            }
        }
        for key in graph.next.keys() {
            if !degree.contains_key(key) {
                return Err(format!("Missing dependency {key}"));
            }
        }
        while let Some(id) = queue.pop_front() {
            for child in graph.next.get(&id).into_iter().flatten() {
                let d = degree.get_mut(child).unwrap();
                *d -= 1;
                if *d == 0 {
                    queue.push_back(child.clone())
                }
            }
            graph.order.push(id)
        }
        if graph.order.len() != nodes.len() {
            return Err("Circular sheet dependency".into());
        }
        Ok(graph)
    }
    pub fn affected(&self, root: &str) -> Vec<String> {
        let mut dirty = BTreeSet::from([root.to_owned()]);
        let mut out = Vec::new();
        for id in &self.order {
            if dirty.contains(id) {
                out.push(id.clone());
                if let Some(children) = self.next.get(id) {
                    dirty.extend(children.iter().cloned())
                }
            }
        }
        out
    }
}
