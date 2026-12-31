//! Serializable project metadata. Viewport, history and scheduling stay outside this tree.
mod formulas;
pub use formulas::{Formula, FormulaStep};
pub mod graphs;
pub mod operations;
mod options;
pub mod results;

pub use graphs::{
    AxisBreak, AxisScale, AxisSpec, ErrorBarMode, GraphDefinition, MarkerShape, PlotType,
    ScalarHookSpec, SeriesStyle, SignificanceBracketSpec,
};
pub use operations::{lookup_operation, OperationSpec, ResultTabSpec, SchemaKind, OPERATIONS};
pub use options::complete_options;
pub use results::{
    validate_json_finite, AnalysisCache, AnalysisDefinition, AnalysisError, AnalysisWarning,
    Provenance, ResultTabData, ResultTable, ResultTableColumn, TableColumnType,
};

use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
pub type Fallible<T> = Result<T, String>;
pub const MAX_ROWS: usize = 16_777_216;
pub const MAX_GROUPS: usize = 2048;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct ProjectDocument {
    pub format_version: u32,
    pub project_id: String,
    pub title: String,
    pub revision: String,
    pub nodes: Vec<DagNode>,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct DagNode {
    pub id: String,
    pub title: String,
    pub inputs: Vec<Input>,
    pub payload: Payload,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Input {
    pub slot: String,
    pub source: String,
    pub output: Vec<String>,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum Payload {
    Data {
        table: DataTable,
    },
    Info {
        notes: String,
        constants: BTreeMap<String, String>,
    },
    Analysis {
        definition: String,
    },
    Result {
        tab: String,
    },
    Graph {
        definition: String,
    },
    Layout {
        width: f64,
        height: f64,
        pages: usize,
        panels: Vec<Panel>,
        caption: String,
        info: Option<String>,
    },
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Panel {
    pub graph: String,
    pub page: usize,
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
    pub label: String,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct FilterRuleSpec {
    pub column: usize,
    pub op: String,
    pub value: String,
}

fn default_hundred() -> f64 {
    100.0
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum TableDerivation {
    #[serde(rename_all = "camelCase")]
    Transform {
        transform_kind: String,
        target: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        custom_formula: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        baseline_value: Option<f64>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        info_id: Option<String>,
    },
    #[serde(rename_all = "camelCase")]
    TransformConcentrations {
        from_unit: String,
        to_unit: String,
    },
    #[serde(rename_all = "camelCase")]
    Normalize {
        scale: String,
        zero_mode: String,
        hundred_mode: String,
        #[serde(default)]
        zero_value: f64,
        #[serde(default = "default_hundred")]
        hundred_value: f64,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        zero_constant: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        hundred_constant: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        info_id: Option<String>,
    },
    #[serde(rename_all = "camelCase")]
    PruneRows {
        step: usize,
        mode: String,
    },
    Transpose,
    #[serde(rename_all = "camelCase")]
    FractionOfTotal {
        basis: String,
        percent: bool,
    },
    #[serde(rename_all = "camelCase")]
    RowStatistics {
        metric: String,
    },
    #[serde(rename_all = "camelCase")]
    Filter {
        match_all: bool,
        rules: Vec<FilterRuleSpec>,
    },
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct DataTable {
    pub storage_id: String,
    pub row_count: usize,
    pub schema: TableSchema,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub derivation: Option<TableDerivation>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(
    tag = "kind",
    rename_all = "camelCase",
    rename_all_fields = "camelCase"
)]
pub enum TableSchema {
    MultipleVariables {
        columns: Vec<Variable>,
    },
    Xy {
        x: XColumn,
        y: Vec<Series>,
    },
    Column {
        columns: Vec<NamedColumn>,
    },
    Survival {
        x: XColumn,
        y: Vec<Series>,
    },
    Contingency {
        row_factor: NamedColumn,
        groups: Vec<Series>,
    },
    PartsOfWhole {
        row_factor: NamedColumn,
        groups: Vec<Series>,
    },
    Grouped {
        row_factor: NamedColumn,
        groups: Vec<Series>,
    },
    Nested {
        groups: Vec<Series>,
    },
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Variable {
    pub id: String,
    pub title: String,
    pub role: VariableRole,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub formula: Option<Formula>,
}
#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub enum VariableRole {
    Continuous,
    Categorical,
    Label,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct NamedColumn {
    pub id: String,
    pub title: String,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct XColumn {
    pub id: String,
    pub title: String,
    pub scale: XScale,
}
#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub enum XScale {
    Number,
    Date,
    Elapsed,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Series {
    pub id: String,
    pub title: String,
    pub values: ValueLayout,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(tag = "mode", rename_all = "camelCase")]
pub enum ValueLayout {
    Single,
    Replicates { count: usize },
    MeanSdN,
    MeanSemN,
    MeanUpperLower,
}
impl ValueLayout {
    pub fn is_summary(&self) -> bool {
        matches!(
            self,
            Self::MeanSdN | Self::MeanSemN | Self::MeanUpperLower
        )
    }

    pub fn layout_code(&self) -> Option<&'static str> {
        match self {
            Self::MeanSdN => Some("meanSdN"),
            Self::MeanSemN => Some("meanSemN"),
            Self::MeanUpperLower => Some("meanUpperLower"),
            Self::Single | Self::Replicates { .. } => None,
        }
    }
}
impl Series {
    pub fn width(&self) -> usize {
        match self.values {
            ValueLayout::Single => 1,
            ValueLayout::Replicates { count } => count,
            ValueLayout::MeanSdN | ValueLayout::MeanSemN | ValueLayout::MeanUpperLower => 3,
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Field {
    Number,
    Count,
    Nonnegative,
    Status,
    Category,
    Date,
    Label,
}
impl TableSchema {
    pub fn width(&self) -> usize {
        match self {
            Self::Column { columns } => columns.len(),
            Self::MultipleVariables { columns } => columns.len(),
            Self::Nested { groups } => groups.iter().map(Series::width).sum::<usize>(),
            Self::Xy { y, .. }
            | Self::Survival { y, .. }
            | Self::Contingency { groups: y, .. }
            | Self::PartsOfWhole { groups: y, .. }
            | Self::Grouped { groups: y, .. } => 1 + y.iter().map(Series::width).sum::<usize>(),
        }
    }
    pub fn has_summary_subcolumns(&self) -> bool {
        match self {
            Self::Xy { y, .. } | Self::Grouped { groups: y, .. } => {
                y.iter().any(|s| s.values.is_summary())
            }
            _ => false,
        }
    }
    pub fn field(&self, c: usize) -> Field {
        let series_field = |series: &[Series], mut offset: usize| -> Field {
            for s in series {
                let w = s.width();
                if offset < w {
                    return match (&s.values, offset) {
                        (ValueLayout::MeanSdN | ValueLayout::MeanSemN, 1) => Field::Nonnegative,
                        (ValueLayout::MeanSdN | ValueLayout::MeanSemN, 2) => Field::Count,
                        (ValueLayout::MeanUpperLower, 1 | 2) => Field::Nonnegative,
                        _ => Field::Number,
                    };
                }
                offset -= w;
            }
            Field::Number
        };
        match (self, c) {
            (Self::MultipleVariables { columns }, _) => match columns[c].role {
                VariableRole::Continuous => Field::Number,
                VariableRole::Categorical => Field::Category,
                VariableRole::Label => Field::Label,
            },
            (Self::Grouped { .. } | Self::Contingency { .. } | Self::PartsOfWhole { .. }, 0) => {
                Field::Label
            }
            (Self::Grouped { groups, .. }, c) if c >= 1 => series_field(groups, c - 1),
            (Self::Contingency { .. }, _) => Field::Count,
            (Self::PartsOfWhole { .. }, _) | (Self::Survival { .. }, 0) => Field::Nonnegative,
            (Self::Survival { .. }, _) => Field::Status,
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
            (Self::Xy { y, .. }, c) if c >= 1 => series_field(y, c - 1),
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
        match self {
            Self::Survival { x, .. } if x.scale != XScale::Elapsed => {
                return Err("Survival requires elapsed time.".into())
            }
            Self::Contingency { groups, .. } if groups.len() < 2 => {
                return Err("Contingency requires at least two outcomes.".into())
            }
            Self::PartsOfWhole { groups, .. } if groups.len() != 1 => {
                return Err("Parts of whole requires exactly one value column.".into())
            }
            Self::Survival { y: groups, .. }
            | Self::Contingency { groups, .. }
            | Self::PartsOfWhole { groups, .. }
                if groups.iter().any(|g| g.values != ValueLayout::Single) =>
            {
                return Err("This table does not accept replicate subcolumns.".into())
            }
            Self::Nested { groups } if groups.iter().any(|g| g.values.is_summary()) => {
                return Err("Nested tables require raw replicate subcolumns, not summary subcolumns.".into())
            }
            _ => {}
        }
        let count = match self {
            Self::MultipleVariables { columns } => {
                self.formula_plan()?;
                let mut titles = BTreeSet::new();
                for column in columns {
                    check(&column.id, &column.title, 1)?;
                    if column.id.len() > 128 || !titles.insert(column.title.trim()) {
                        return Err("Use distinct variable names and IDs up to 128 bytes.".into());
                    }
                }
                columns.len()
            }
            Self::Column { columns } => {
                for c in columns {
                    check(&c.id, &c.title, 1)?
                }
                columns.len()
            }
            Self::Xy { x, y } | Self::Survival { x, y } => {
                check(&x.id, &x.title, 1)?;
                for s in y {
                    check(&s.id, &s.title, s.width())?
                }
                y.len()
            }
            Self::Grouped { row_factor, groups }
            | Self::Contingency { row_factor, groups }
            | Self::PartsOfWhole { row_factor, groups } => {
                check(&row_factor.id, &row_factor.title, 1)?;
                for s in groups {
                    check(&s.id, &s.title, s.width())?
                }
                groups.len()
            }
            Self::Nested { groups } => {
                for s in groups {
                    check(&s.id, &s.title, s.width())?;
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
            Self::MultipleVariables { columns } => {
                if let Some(column) = columns.iter_mut().find(|c| c.id == id) {
                    column.title = name;
                    return Ok(());
                }
            }
            Self::Column { columns } => {
                for c in columns {
                    if c.id == id {
                        c.title = name;
                        return Ok(());
                    }
                }
            }
            Self::Xy { x, .. } | Self::Survival { x, .. } if x.id == id => {
                x.title = name;
                return Ok(());
            }
            Self::Grouped { row_factor, .. }
            | Self::Contingency { row_factor, .. }
            | Self::PartsOfWhole { row_factor, .. }
                if row_factor.id == id =>
            {
                row_factor.title = name;
                return Ok(());
            }
            Self::Xy { y, .. }
            | Self::Survival { y, .. }
            | Self::Contingency { groups: y, .. }
            | Self::PartsOfWhole { groups: y, .. }
            | Self::Grouped { groups: y, .. }
            | Self::Nested { groups: y } => {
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
        let mut by_id = BTreeMap::new();
        let mut graph = Self::default();
        let mut queue = VecDeque::new();
        for n in nodes {
            if n.id.is_empty() || degree.insert(n.id.clone(), n.inputs.len()).is_some() {
                return Err("Duplicate or missing node ID".into());
            }
            by_id.insert(n.id.as_str(), n);
            if let Payload::Data { table } = &n.payload {
                if table.derivation.is_none() && !n.inputs.is_empty() {
                    return Err("Raw data tables cannot declare inputs.".into());
                }
            }
            if n.inputs.is_empty() {
                queue.push_back(n.id.clone())
            }
            let mut slots = BTreeSet::new();
            for input in &n.inputs {
                if input.slot.is_empty() || !slots.insert(&input.slot) {
                    return Err("Invalid input slot".into());
                }
                if input.source == n.id {
                    return Err("Circular sheet dependency".into());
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
        for n in nodes {
            if let Payload::Data { table } = &n.payload {
                if table.derivation.is_some() {
                    let Some(src_input) = n.inputs.iter().find(|i| i.slot == "source") else {
                        return Err(
                            "Derived Green-Grid tables must declare a 'source' data table input."
                                .into(),
                        );
                    };
                    let parent = by_id
                        .get(src_input.source.as_str())
                        .ok_or_else(|| format!("Missing dependency {}", src_input.source))?;
                    if !matches!(parent.payload, Payload::Data { .. }) {
                        return Err(
                            "Derived Green-Grid table 'source' must reference a data table.".into(),
                        );
                    }
                    for inp in &n.inputs {
                        if inp.slot == "info" {
                            let info_parent = by_id
                                .get(inp.source.as_str())
                                .ok_or_else(|| format!("Missing dependency {}", inp.source))?;
                            if !matches!(info_parent.payload, Payload::Info { .. }) {
                                return Err(
                                    "Derived table 'info' input must reference an Info sheet."
                                        .into(),
                                );
                            }
                        } else if inp.slot != "source" {
                            return Err("Derived tables only accept 'source' and 'info' inputs.".into());
                        }
                    }
                }
            }
            if let Payload::Result { tab } = &n.payload {
                if tab.trim().is_empty() {
                    return Err("Result tab ID cannot be empty.".into());
                }
                if n.inputs.len() != 1 || n.inputs[0].slot != "analysis" {
                    return Err(
                        "Result nodes must declare exactly one 'analysis' input slot.".into(),
                    );
                }
                let parent = by_id
                    .get(n.inputs[0].source.as_str())
                    .ok_or_else(|| format!("Missing dependency {}", n.inputs[0].source))?;
                if !matches!(parent.payload, Payload::Analysis { .. }) {
                    return Err("Result nodes must reference an analysis parent.".into());
                }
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
    pub fn order(&self) -> &[String] {
        &self.order
    }
    pub fn dependents(&self, root: &str) -> Vec<String> {
        self.next.get(root).cloned().unwrap_or_default()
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn worked_example_fixture_round_trips_and_compiles() {
        let raw = include_str!("../../../contracts/fixtures/worked_example_project.json");
        let doc: ProjectDocument = serde_json::from_str(raw).expect("parse worked example");
        assert_eq!(doc.format_version, 1);
        assert_eq!(doc.nodes.len(), 5);
        let dag = Dag::compile(&doc.nodes).expect("valid DAG");
        assert_eq!(
            dag.affected("measurements"),
            vec!["measurements", "stats", "summary-result", "plot", "page"]
        );
        let encoded = serde_json::to_string(&doc).expect("serialize");
        let decoded: ProjectDocument = serde_json::from_str(&encoded).expect("re-parse");
        assert_eq!(doc, decoded);
    }

    #[test]
    fn raw_table_fixtures_round_trip_and_validate() {
        let raw = include_str!("../../../contracts/fixtures/raw_tables.json");
        let value: serde_json::Value = serde_json::from_str(raw).expect("parse raw tables");
        let xy: DataTable = serde_json::from_value(value["xy"].clone()).expect("xy table");
        let grouped: DataTable =
            serde_json::from_value(value["grouped"].clone()).expect("grouped table");
        xy.schema.validate().expect("valid xy");
        grouped.schema.validate().expect("valid grouped");
        assert_eq!(xy.schema.kind(), SchemaKind::Xy);
        assert_eq!(grouped.schema.kind(), SchemaKind::Grouped);
    }

    #[test]
    fn result_node_requires_analysis_parent() {
        let bad = vec![
            DagNode {
                id: "d1".into(),
                title: "Data".into(),
                inputs: vec![],
                payload: Payload::Data {
                    table: DataTable {
                        storage_id: "d1".into(),
                        row_count: 3,
                        schema: TableSchema::Column {
                            columns: vec![NamedColumn {
                                id: "a".into(),
                                title: "A".into(),
                            }],
                        },
                        derivation: None,
                    },
                },
            },
            DagNode {
                id: "r1".into(),
                title: "Bad result".into(),
                inputs: vec![Input {
                    slot: "analysis".into(),
                    source: "d1".into(),
                    output: vec![],
                }],
                payload: Payload::Result {
                    tab: "summary".into(),
                },
            },
        ];
        assert!(Dag::compile(&bad).is_err());
    }

    #[test]
    fn result_tab_output_resolution_and_validation() {
        let tab = ResultTabData {
            id: "summary".into(),
            title: "Summary".into(),
            scalars: BTreeMap::from([(
                "control".into(),
                serde_json::json!({ "n": 2, "mean": 12.0 }),
            )]),
            tables: vec![],
            attachment: None,
        };
        tab.validate().expect("valid tab");
        assert_eq!(
            tab.resolve_output(&["scalars".into(), "control".into(), "mean".into()]),
            Some(&serde_json::json!(12.0))
        );
        assert_eq!(
            tab.resolve_output(&["scalars".into(), "missing".into()]),
            None
        );
    }
}
