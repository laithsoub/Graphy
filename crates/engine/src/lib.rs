//! Commands stage on cheap snapshots. Only a fully validated edit becomes visible.
mod derived;
mod edit_table;
mod expr;
mod formulas;
mod graph_data;
mod interchange;
mod prism;
mod prism_analyses;
mod pzfx;
mod pzfx_write;
mod result_plots;
pub mod scheduler;
mod sheets;
mod wrangle;
use chrono::NaiveDate;
use document::*;
use scheduler::{Scheduler, Status, Ticket};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value as Json};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::atomic::{AtomicU64, Ordering};
use store::{Cell, Patch, RowIndex, Store, Value};
#[cfg(test)]
mod exchange_tests;
#[cfg(test)]
mod tests;
#[cfg(target_arch = "wasm32")]
mod wasm;

const MAX_CELLS: usize = 1_048_576;
const HISTORY: usize = 80;
const HISTORY_MAX_BYTES: usize = 64 * 1024 * 1024;
const CURRENT_FILE_VERSION: u32 = 4;

static SESSION_COUNTER: AtomicU64 = AtomicU64::new(0);
static JOB_COUNTER: AtomicU64 = AtomicU64::new(0);

fn next_session_token() -> String {
    let n = SESSION_COUNTER.fetch_add(1, Ordering::Relaxed) + 1;
    format!("sess-{n}")
}

fn next_job_id() -> String {
    let n = JOB_COUNTER.fetch_add(1, Ordering::Relaxed) + 1;
    format!("job-{n}")
}

fn default_file_version() -> u32 {
    1
}

#[derive(Clone)]
struct Snapshot {
    doc: ProjectDocument,
    stores: BTreeMap<String, Store>,
    row_indices: BTreeMap<String, RowIndex>,
    definitions: BTreeMap<String, AnalysisDefinition>,
    graph_definitions: BTreeMap<String, GraphDefinition>,
    caches: BTreeMap<String, AnalysisCache>,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct File {
    #[serde(default = "default_file_version")]
    file_version: u32,
    document: ProjectDocument,
    cells: BTreeMap<String, Vec<(usize, usize, String, bool)>>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    row_indices: BTreeMap<String, RowIndex>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    definitions: BTreeMap<String, AnalysisDefinition>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    graph_definitions: BTreeMap<String, GraphDefinition>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    caches: BTreeMap<String, AnalysisCache>,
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
    TableValues {
        id: String,
    },
    PutSheet {
        id: Option<String>,
        title: String,
        payload: Payload,
    },
    CopyStyle {
        source: String,
        targets: Vec<String>,
    },
    CopyPipeline {
        source: String,
        target: String,
    },
    New {
        title: String,
    },
    Create {
        title: String,
        schema: TableSchema,
        rows: usize,
        text: Option<String>,
    },
    #[serde(rename_all = "camelCase")]
    CreateAnalysis {
        title: Option<String>,
        source: String,
        operation: String,
        #[serde(default = "default_op_version")]
        operation_version: u32,
        #[serde(default)]
        options: Json,
    },
    #[serde(rename_all = "camelCase")]
    UpdateAnalysis {
        id: String,
        title: Option<String>,
        options: Option<Json>,
    },
    RerunAnalysis {
        id: String,
    },
    GetResult {
        id: String,
    },
    #[serde(rename_all = "camelCase")]
    CreateGraph {
        title: Option<String>,
        source: String,
        #[serde(default)]
        plot_type: Option<PlotType>,
        #[serde(default)]
        result_id: Option<String>,
        /// Which view of a result to draw.
        #[serde(default)]
        view: Option<String>,
    },
    #[serde(rename_all = "camelCase")]
    UpdateGraph {
        id: String,
        #[serde(default)]
        title: Option<String>,
        #[serde(default)]
        definition: Option<GraphDefinition>,
        #[serde(default)]
        inputs: Option<Vec<Input>>,
    },
    GetGraphData {
        id: String,
    },
    /// The graph that suits a result, drawn on the results page.
    GetFigure {
        id: String,
        #[serde(default)]
        view: Option<String>,
    },
    RemoveFormula {
        id: String,
        column: String,
    },
    SetFormula {
        id: String,
        column: Option<String>,
        title: Option<String>,
        formula: Formula,
    },
    #[serde(rename_all = "camelCase")]
    TransformTable {
        source: String,
        #[serde(default)]
        title: Option<String>,
        #[serde(default = "default_true")]
        live: bool,
        #[serde(default)]
        info_id: Option<String>,
        #[serde(flatten)]
        options: wrangle::TransformOptions,
    },
    #[serde(rename_all = "camelCase")]
    FilterTable {
        source: String,
        #[serde(default)]
        title: Option<String>,
        #[serde(default = "default_true")]
        live: bool,
        #[serde(default = "default_match_all")]
        match_all: bool,
        rules: Vec<wrangle::FilterRule>,
    },
    #[serde(rename_all = "camelCase")]
    ProcessTable {
        source: String,
        #[serde(default)]
        title: Option<String>,
        derivation: TableDerivation,
    },
    #[serde(rename_all = "camelCase")]
    SortTable {
        id: String,
        column: usize,
        #[serde(default)]
        descending: bool,
    },
    #[serde(rename_all = "camelCase")]
    InsertRows {
        id: String,
        at: usize,
        count: usize,
    },
    DeleteRows {
        id: String,
        at: usize,
        count: usize,
    },
    InsertSeries {
        id: String,
        at: usize,
        #[serde(default)]
        title: Option<String>,
    },
    DeleteSeries {
        id: String,
        series: Vec<String>,
    },
    /// Positions of matching cells. Changes nothing.
    Find {
        id: String,
        text: String,
        #[serde(default)]
        whole: bool,
    },
    Replace {
        id: String,
        text: String,
        with: String,
        #[serde(default)]
        whole: bool,
    },
    DuplicateFamily {
        source: String,
        #[serde(default = "default_true")]
        clear_data: bool,
        #[serde(default)]
        title: Option<String>,
    },
    #[serde(rename_all = "camelCase")]
    ReshapeTable {
        source: String,
        #[serde(default)]
        title: Option<String>,
        #[serde(flatten)]
        options: wrangle::ReshapeOptions,
    },
    #[serde(rename_all = "camelCase")]
    SimulateData {
        #[serde(default)]
        title: Option<String>,
        #[serde(flatten)]
        spec: wrangle::SimulateSpec,
    },
    /// Draws y = formula(x): one table with its graph.
    #[serde(rename_all = "camelCase")]
    PlotFunction {
        formula: String,
        x_min: f64,
        x_max: f64,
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
        #[serde(default)]
        cascade: bool,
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
    /// A project holding one sheet and only what it depends on, for sharing a single graph.
    SaveFamily {
        id: String,
    },
    /// Prism XML for the listed sheets, or for every data and Info sheet.
    ExportPrism {
        #[serde(default)]
        ids: Vec<String>,
    },
    #[serde(rename_all = "camelCase")]
    Open {
        #[serde(default)]
        text: String,
        /// Base64 bytes, for formats that are not text.
        #[serde(default)]
        data: Option<String>,
        #[serde(default)]
        title: Option<String>,
        #[serde(default)]
        as_template: bool,
    },
}

fn default_op_version() -> u32 {
    1
}

fn default_match_all() -> bool {
    true
}

fn default_true() -> bool {
    true
}

/// Immutable identity receipt recorded before releasing the session lock for compute.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct JobReceipt {
    pub session_token: String,
    pub job_id: String,
    pub node_id: String,
    pub generation: u64,
    pub input_versions: BTreeMap<String, String>,
    pub config_version: u64,
}

/// Cheaply cloned immutable snapshot of a DataTable input passed to the background worker.
#[derive(Clone)]
pub struct PreparedTableInput {
    pub slot: String,
    pub source_id: String,
    pub source_version: String,
    pub table: DataTable,
    pub store: Store,
    pub row_index: RowIndex,
}

/// Self-contained background compute job snapshot; requires no session lock while running.
#[derive(Clone)]
pub struct DispatchedJob {
    pub receipt: JobReceipt,
    pub definition: AnalysisDefinition,
    pub inputs: Vec<PreparedTableInput>,
}

pub struct Session {
    session_token: String,
    active: Snapshot,
    undo: Vec<Snapshot>,
    redo: Vec<Snapshot>,
    revision: u64,
    sequence: u64,
    scheduler: Scheduler,
    affected: Vec<String>,
    node_revisions: BTreeMap<String, u64>,
    node_errors: BTreeMap<String, AnalysisError>,
    node_progress: BTreeMap<String, f64>,
    active_jobs: BTreeMap<String, JobReceipt>,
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
        Field::Label | Field::Category if s.len() <= 4096 && !s.chars().any(char::is_control) => {
            Value::Text(s.to_owned())
        }
        Field::Label | Field::Category => {
            return Err("Use a single-line text value of up to 4096 bytes".into())
        }
        Field::Date => {
            let d = NaiveDate::parse_from_str(s, "%Y-%m-%d").map_err(|_| "Expected YYYY-MM-DD")?;
            if d.to_string() != s {
                return Err("Expected YYYY-MM-DD".into());
            }
            Value::Date((d - epoch()).num_days() as i32)
        }
        Field::Number | Field::Count | Field::Nonnegative | Field::Status => {
            let v = s
                .parse::<f64>()
                .ok()
                .filter(|v| v.is_finite())
                .ok_or("Expected a finite number")?;
            match field {
                Field::Count if !(0.0..=2147483647.0).contains(&v) || v.fract() != 0.0 => {
                    return Err("Enter a whole count from 0 to 2,147,483,647".into())
                }
                Field::Nonnegative if v < 0.0 => return Err("Enter a nonnegative value".into()),
                Field::Status if v != 0.0 && v != 1.0 => {
                    return Err("Enter 1 for an event or 0 for censoring".into())
                }
                _ => Value::Number(v),
            }
        }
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
        row_indices: BTreeMap::new(),
        definitions: BTreeMap::new(),
        graph_definitions: BTreeMap::new(),
        caches: BTreeMap::new(),
    }
}

/// Opens a Graphy project or any Prism project, judged by content and never by extension.
fn open_any(
    text: String,
    data: Option<String>,
    title: Option<&str>,
) -> Fallible<(Snapshot, Vec<prism_analyses::Ready>)> {
    use base64::Engine as _;
    let bytes = match data {
        Some(data) => base64::engine::general_purpose::STANDARD
            .decode(data)
            .map_err(|_| "The file could not be read. Try opening it again.")?,
        None => text.into_bytes(),
    };
    if bytes.is_empty() {
        return Err("This file is empty.".into());
    }
    if bytes.starts_with(b"PCFF") {
        return Err("This is an old binary Prism file (.pzf). GraphPad has not published that format, so Graphy cannot read it safely. Open it in Prism, choose File > Save As, pick .pzfx or .prism, then open that copy here.".into());
    }
    if bytes.starts_with(b"PK") {
        if let Some(text) = prism::graphy_archive(&bytes)? {
            return Ok((Snapshot::open(&text)?, vec![]));
        }
        let (sheets, infos, notes, stored) = prism::read(bytes)?;
        return interchange::build(title, sheets, infos, notes, stored);
    }
    let text = decode_text(bytes);
    if pzfx::looks_like_pzfx(&text) {
        let (sheets, infos) = pzfx::read(&text)?;
        return interchange::build(title, sheets, infos, vec![], vec![]);
    }
    Ok((Snapshot::open(&text)?, vec![]))
}

/// UTF-8 or UTF-16 with a byte-order mark. Anything else is read as Latin-1.
fn decode_text(bytes: Vec<u8>) -> String {
    let wide = |le: bool| {
        let units: Vec<u16> = bytes[2..]
            .chunks_exact(2)
            .map(|b| {
                if le {
                    u16::from_le_bytes([b[0], b[1]])
                } else {
                    u16::from_be_bytes([b[0], b[1]])
                }
            })
            .collect();
        String::from_utf16_lossy(&units)
    };
    match bytes.get(..2) {
        Some([0xff, 0xfe]) => return wide(true),
        Some([0xfe, 0xff]) => return wide(false),
        _ => {}
    }
    String::from_utf8(bytes)
        .unwrap_or_else(|e| e.into_bytes().into_iter().map(char::from).collect())
}

fn status_str(status: Status) -> &'static str {
    match status {
        Status::Clean => "clean",
        Status::Dirty => "dirty",
        Status::Running => "running",
        Status::Failed => "failed",
        Status::Blocked => "blocked",
    }
}

/// Checks that a graph can draw its source.
fn graph_source_fits(source: &DagNode, def: &GraphDefinition) -> Fallible<()> {
    match &source.payload {
        Payload::Data { table } => def.validate_axes_for(&table.schema),
        Payload::Result { .. } if def.variable_axes.is_none() => Ok(()),
        _ => Err(format!("A graph cannot draw “{}”. It needs a data table or a result.", source.title)),
    }
}

impl Snapshot {
    /// The operation, results and tab behind a results sheet.
    fn result_tab<'a>(&'a self, id: &'a str) -> Option<(&'a str, &'a AnalysisCache, &'a str)> {
        let node = self.doc.nodes.iter().find(|n| n.id == id)?;
        let Payload::Result { tab } = &node.payload else {
            return None;
        };
        let analysis = self.analysis_id_for_node(id)?;
        let Payload::Analysis { definition } = &self.doc.nodes.iter().find(|n| n.id == analysis)?.payload else {
            return None;
        };
        Some((
            self.definitions.get(definition)?.operation.as_str(),
            self.caches.get(analysis)?,
            tab,
        ))
    }
    fn result_figure(&self, id: &str, view: Option<&str>) -> Option<result_plots::Figure> {
        let (operation, cache, tab) = self.result_tab(id)?;
        result_plots::figure(operation, cache, tab, view)
    }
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
            self.row_indices
                .entry(id.to_owned())
                .or_insert_with(|| RowIndex::new(rows))
                .extend_to(rows);
            Ok(())
        } else {
            Err("Unknown table".into())
        }
    }
    fn paste(&mut self, id: &str, r: usize, c: usize, text: &str, single: bool) -> Fallible<()> {
        let t = self.table(id)?;
        if t.derivation.is_some() {
            return Err(
                "Derived Green-Grid tables update automatically from their source sheet and cannot be edited directly."
                    .into(),
            );
        }
        let store = &self.stores[id];
        let mut patch = Patch::default();
        let mut height = 0;
        let mut width = 0;
        let mut append = |record: Vec<&str>| -> Fallible<()> {
            if height == 0 {
                width = record.len();
                formulas::check_raw(&t.schema, c..c.saturating_add(width).min(t.schema.width()))?;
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
        self.recalculate(id, r..r + height, c..c + width)
    }
    fn recalculate(
        &mut self,
        id: &str,
        rows: std::ops::Range<usize>,
        cols: std::ops::Range<usize>,
    ) -> Fallible<()> {
        let schema = &self.table(id)?.schema;
        if !schema.has_formulas() {
            return Ok(());
        }
        let schema = schema.clone();
        formulas::refresh(
            &schema,
            self.stores.get_mut(id).unwrap(),
            Some((rows, cols)),
        )
    }
    #[cfg(test)]
    fn file(&self) -> Fallible<String> {
        self.file_with_caches(|_| true)
    }
    fn file_with_caches(&self, clean: impl Fn(&str) -> bool) -> Fallible<String> {
        let non_default_rows: BTreeMap<String, RowIndex> = self
            .row_indices
            .iter()
            .filter(|(_, idx)| !idx.is_default_contiguous())
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect();
        serde_json::to_string(&File {
            file_version: if self.doc.nodes.iter().any(|n| {
                matches!(n.payload, Payload::Info { .. } | Payload::Layout { .. })
                    || matches!(&n.payload, Payload::Data { table } if table.derivation.is_some() || table.schema.has_summary_subcolumns())
            }) {
                CURRENT_FILE_VERSION
            } else if self
                .doc
                .nodes
                .iter()
                .any(|n| matches!(&n.payload,Payload::Data{table} if table.schema.has_formulas()))
            {
                3
            } else {
                2
            },
            document: self.doc.clone(),
            cells: self
                .stores
                .iter()
                .map(|(id, s)| {
                    let schema = &self.table(id).unwrap().schema;
                    (
                        id.clone(),
                        s.populated()
                            .filter(|(_, c, _)| !schema.calculated(*c))
                            .map(|(r, c, cell)| (r, c, display(&cell), cell.excluded))
                            .collect(),
                    )
                })
                .collect(),
            row_indices: non_default_rows,
            definitions: self.definitions.clone(),
            graph_definitions: self.graph_definitions.clone(),
            caches: self
                .caches
                .iter()
                .filter(|(id, _)| clean(id))
                .map(|(id, cache)| (id.clone(), cache.clone()))
                .collect(),
        })
        .map_err(|e| e.to_string())
    }
    /// The sheet `id`, everything it depends on, and all result tabs of the analyses involved.
    /// Nothing else from the project is included.
    fn family(&self, id: &str) -> Fallible<Snapshot> {
        let nodes = &self.doc.nodes;
        let title = &nodes.iter().find(|n| n.id == id).ok_or("Unknown sheet")?.title;
        let mut keep = BTreeSet::from([id.to_owned()]);
        loop {
            let before = keep.len();
            for n in nodes {
                if keep.contains(&n.id) {
                    keep.extend(n.inputs.iter().map(|i| i.source.clone()));
                } else if matches!(n.payload, Payload::Result { .. })
                    && n.inputs.iter().any(|i| i.slot == "analysis" && keep.contains(&i.source))
                {
                    keep.insert(n.id.clone());
                }
            }
            if keep.len() == before {
                break;
            }
        }
        let mut out = self.clone();
        out.doc.title = title.clone();
        out.doc.nodes.retain(|n| keep.contains(&n.id));
        out.stores.retain(|k, _| keep.contains(k));
        out.row_indices.retain(|k, _| keep.contains(k));
        out.caches.retain(|k, _| keep.contains(k));
        let mut used = BTreeSet::new();
        for n in &out.doc.nodes {
            if let Payload::Analysis { definition } | Payload::Graph { definition } = &n.payload {
                used.insert(definition.clone());
            }
        }
        out.definitions.retain(|k, _| used.contains(k));
        out.graph_definitions.retain(|k, _| used.contains(k));
        Ok(out)
    }
    /// Adds an analysis of `source` and one node for each of its result tabs.
    fn add_analysis(
        &mut self,
        sequence: &mut u64,
        spec: &OperationSpec,
        source: &str,
        title: String,
        options: Json,
    ) -> String {
        let mut free_id = |prefix: &str, nodes: &[DagNode]| loop {
            *sequence += 1;
            let id = format!("{prefix}{sequence}");
            if !nodes.iter().any(|n| n.id == id) {
                break id;
            }
        };
        let analysis_id = free_id("a", &self.doc.nodes);
        let definition = format!("def-{analysis_id}");
        let tabs = spec.tab_specs();
        self.definitions.insert(
            definition.clone(),
            AnalysisDefinition {
                id: definition.clone(),
                operation: spec.id.to_owned(),
                operation_version: spec.version,
                config_version: 1,
                options,
                tabs: tabs.clone(),
            },
        );
        self.doc.nodes.push(DagNode {
            id: analysis_id.clone(),
            title: title.clone(),
            inputs: vec![Input {
                slot: spec.input_slot.to_owned(),
                source: source.to_owned(),
                output: vec![],
            }],
            payload: Payload::Analysis { definition },
        });
        for tab in &tabs {
            let id = free_id("r", &self.doc.nodes);
            self.doc.nodes.push(DagNode {
                id,
                title: if tabs.len() == 1 {
                    title.clone()
                } else {
                    format!("{title} · {}", tab.title)
                },
                inputs: vec![Input {
                    slot: "analysis".into(),
                    source: analysis_id.clone(),
                    output: vec![],
                }],
                payload: Payload::Result {
                    tab: tab.id.clone(),
                },
            });
        }
        analysis_id
    }
    fn open(text: &str) -> Fallible<Self> {
        let File {
            file_version,
            document: doc,
            mut cells,
            mut row_indices,
            mut definitions,
            graph_definitions,
            mut caches,
        } = serde_json::from_str(text).map_err(|_| "Invalid Graphy project file.")?;
        if !(1..=CURRENT_FILE_VERSION).contains(&file_version) || doc.format_version != 1 {
            return Err("Unsupported project version.".into());
        }
        Dag::compile(&doc.nodes)?;
        let mut stores = BTreeMap::new();
        let mut resolved_row_indices = BTreeMap::new();
        let mut data_schemas: BTreeMap<String, SchemaKind> = BTreeMap::new();
        // Settings added since the project was saved are written out with the value it implied.
        for n in &doc.nodes {
            let Payload::Analysis { definition } = &n.payload else {
                continue;
            };
            let table = n.inputs.first().and_then(|i| {
                let source = doc.nodes.iter().find(|s| s.id == i.source)?;
                source.table().ok()
            });
            let (Some(def), Some(table)) = (definitions.get_mut(definition), table) else {
                continue;
            };
            let before = def.options.clone();
            complete_options(&def.operation, &mut def.options, Some(&table.schema));
            if let Some(cache) = caches.get_mut(&n.id) {
                if cache.provenance.options == before {
                    cache.provenance.options = def.options.clone();
                }
            }
        }

        let mut analysis_defs_by_node: BTreeMap<String, &AnalysisDefinition> = BTreeMap::new();
        for n in &doc.nodes {
            match &n.payload {
                Payload::Data { table: t } => {
                    t.schema.validate()?;
                    if file_version < 3 && t.schema.has_formulas() {
                        return Err("Calculated columns require project format 3.".into());
                    }
                    if t.storage_id != n.id
                        || (t.derivation.is_none() && !n.inputs.is_empty())
                        || !(1..=MAX_ROWS).contains(&t.row_count)
                    {
                        return Err("Invalid raw table.".into());
                    }
                    let row_idx = match row_indices.remove(&n.id) {
                        Some(idx) => {
                            idx.validate(t.row_count)?;
                            idx
                        }
                        None => RowIndex::new(t.row_count),
                    };
                    let mut store = Store::default();
                    let mut patch = Patch::default();
                    let mut seen = BTreeSet::new();
                    for (r, c, s, excluded) in cells.remove(&n.id).ok_or("Missing table data")? {
                        if r >= t.row_count
                            || c >= t.schema.width()
                            || t.schema.calculated(c)
                            || !seen.insert((r, c))
                        {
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
                    formulas::refresh(&t.schema, &mut store, None)?;
                    stores.insert(n.id.clone(), store);
                    resolved_row_indices.insert(n.id.clone(), row_idx);
                    data_schemas.insert(n.id.clone(), t.schema.kind());
                }
                Payload::Analysis { definition } => {
                    if file_version < 2 {
                        return Err("Legacy project v1 files support raw data tables only.".into());
                    }
                    let def = definitions
                        .get(definition)
                        .ok_or_else(|| format!("Missing analysis definition '{definition}'."))?;
                    if def.id != *definition {
                        return Err("Mismatched analysis definition ID.".into());
                    }
                    validate_json_finite(&def.options)?;
                    let spec = lookup_operation(&def.operation, def.operation_version)?;
                    let input = n
                        .inputs
                        .iter()
                        .find(|i| i.slot == spec.input_slot)
                        .ok_or_else(|| {
                            format!(
                                "Analysis '{}' missing required input slot '{}'.",
                                n.id, spec.input_slot
                            )
                        })?;
                    let src_kind = data_schemas
                        .get(&input.source)
                        .copied()
                        .or_else(|| {
                            doc.nodes.iter().find_map(|cand| {
                                if cand.id == input.source {
                                    if let Payload::Data { table } = &cand.payload {
                                        return Some(table.schema.kind());
                                    }
                                }
                                None
                            })
                        })
                        .ok_or_else(|| {
                            format!("Analysis '{}' input '{}' is not a Data table.", n.id, input.source)
                        })?;
                    if !spec.accepts(src_kind) {
                        return Err(format!(
                            "Analysis '{}' requires a {:?} table.",
                            def.operation, spec.schema
                        ));
                    }
                    analysis_defs_by_node.insert(n.id.clone(), def);
                }
                Payload::Result { .. } => {
                    if file_version < 2 {
                        return Err("Legacy project v1 files support raw data tables only.".into());
                    }
                }
                Payload::Graph { definition } => {
                    if file_version < 2 {
                        return Err("Legacy project v1 files support raw data tables only.".into());
                    }
                    let def = graph_definitions
                        .get(definition)
                        .ok_or_else(|| format!("Missing graph definition '{definition}'."))?;
                    if def.id != *definition {
                        return Err("Mismatched graph definition ID.".into());
                    }
                    def.validate()?;
                    let pts_input =
                        n.inputs
                            .iter()
                            .find(|i| i.slot == "points")
                            .ok_or_else(|| {
                                format!("Graph '{}' missing required 'points' input slot.", n.id)
                            })?;
                    let source = doc
                        .nodes
                        .iter()
                        .find(|cand| cand.id == pts_input.source)
                        .ok_or_else(|| format!("Graph '{}' has lost its data.", n.id))?;
                    graph_source_fits(source, def)?;
                }
                Payload::Info { .. } | Payload::Layout { .. } => {
                    if file_version < 4 || sheets::links(&doc.nodes, &n.payload)? != n.inputs {
                        return Err("Invalid Info or Layout sheet dependencies.".into());
                    }
                    name(n.title.clone())?;
                }
            }
        }

        // Validate every Result node points to an Analysis parent whose definition contains that tab.
        for n in &doc.nodes {
            if let Payload::Result { tab } = &n.payload {
                let parent_id = &n.inputs[0].source;
                let def = analysis_defs_by_node.get(parent_id).ok_or_else(|| {
                    format!("Result node '{}' references unknown analysis '{parent_id}'.", n.id)
                })?;
                if !def.tabs.is_empty() && !def.tabs.iter().any(|t| t.id == *tab) {
                    return Err(format!(
                        "Result node '{}' references unknown tab '{tab}'.",
                        n.id
                    ));
                }
            }
        }

        if !cells.is_empty() {
            return Err("Unreferenced table data.".into());
        }
        if !row_indices.is_empty() {
            return Err("Unreferenced row index data.".into());
        }

        // Validate persisted caches and retain only those matching their analysis definitions.
        let mut valid_caches = BTreeMap::new();
        for (aid, cache) in caches {
            let Some(def) = analysis_defs_by_node.get(&aid) else {
                continue;
            };
            let matches_def = cache.provenance.operation == def.operation
                && cache.provenance.operation_version == def.operation_version
                && cache.provenance.options == def.options
                && cache.config_version == def.config_version;
            if !matches_def {
                continue;
            }
            for tab in &cache.tabs {
                tab.validate()?;
            }
            valid_caches.insert(aid, cache);
        }

        Ok(Self {
            doc,
            stores,
            row_indices: resolved_row_indices,
            definitions,
            graph_definitions,
            caches: valid_caches,
        })
    }

    fn analysis_id_for_node<'a>(&'a self, id: &'a str) -> Option<&'a str> {
        let node = self.doc.nodes.iter().find(|n| n.id == id)?;
        match &node.payload {
            Payload::Analysis { .. } => Some(node.id.as_str()),
            Payload::Result { .. } => node
                .inputs
                .iter()
                .find(|i| i.slot == "analysis")
                .map(|i| i.source.as_str()),
            _ => None,
        }
    }
}

impl Default for Session {
    fn default() -> Self {
        Self {
            session_token: next_session_token(),
            active: empty("Untitled project".into()),
            undo: vec![],
            redo: vec![],
            revision: 0,
            sequence: 0,
            scheduler: Scheduler::default(),
            affected: vec![],
            node_revisions: BTreeMap::new(),
            node_errors: BTreeMap::new(),
            node_progress: BTreeMap::new(),
            active_jobs: BTreeMap::new(),
        }
    }
}

impl Session {
    pub fn session_token(&self) -> &str {
        &self.session_token
    }

    pub fn revision(&self) -> u64 {
        self.revision
    }

    fn prune_history(&mut self) {
        while self.undo.len() > HISTORY {
            self.undo.remove(0);
        }
        while self.undo.len() > 1 && self.history_bytes() > HISTORY_MAX_BYTES {
            self.undo.remove(0);
        }
    }

    fn history_bytes(&self) -> usize {
        let mut seen = BTreeSet::new();
        let mut total = 0usize;
        for snap in &self.undo {
            for store in snap.stores.values() {
                for (ptr, bytes) in store.block_usage() {
                    if seen.insert(ptr) {
                        total = total.saturating_add(bytes);
                    }
                }
            }
        }
        total
    }

    fn node_states_json(&self) -> Json {
        let mut map = serde_json::Map::new();
        for n in &self.active.doc.nodes {
            let status = self.scheduler.status(&n.id).unwrap_or(Status::Clean);
            let generation = self.scheduler.generation(&n.id).unwrap_or(self.revision);
            let analysis_id = self.active.analysis_id_for_node(&n.id);
            let has_cache = analysis_id.is_some_and(|aid| self.active.caches.contains_key(aid));
            let stale = has_cache && status != Status::Clean;
            let error = analysis_id
                .and_then(|aid| self.node_errors.get(aid))
                .or_else(|| self.node_errors.get(&n.id));
            let progress = analysis_id
                .and_then(|aid| self.node_progress.get(aid))
                .or_else(|| self.node_progress.get(&n.id));
            let mut obj = serde_json::Map::new();
            obj.insert("status".into(), json!(status_str(status)));
            obj.insert("generation".into(), json!(generation));
            obj.insert("stale".into(), json!(stale));
            if let Some(&p) = progress {
                obj.insert("progress".into(), json!(p));
            }
            if let Some(err) = error {
                obj.insert("error".into(), json!(err));
            }
            map.insert(n.id.clone(), Json::Object(obj));
        }
        Json::Object(map)
    }

    pub fn state(&self) -> Json {
        json!({
            "session": self.session_token,
            "document": self.active.doc,
            "definitions": self.active.definitions,
            "graphDefinitions": self.active.graph_definitions,
            "nodeStates": self.node_states_json(),
            "canUndo": !self.undo.is_empty(),
            "canRedo": !self.redo.is_empty(),
            "affected": self.affected,
        })
    }

    fn graph_payload(&self, id: &str) -> Fallible<Json> {
        let node = self
            .active
            .doc
            .nodes
            .iter()
            .find(|n| n.id == id)
            .ok_or("Unknown graph sheet.")?;
        let Payload::Graph { definition: def_id } = &node.payload else {
            return Err("Select a graph sheet.".into());
        };
        let def = self
            .active
            .graph_definitions
            .get(def_id)
            .ok_or("Missing graph definition.")?;
        graph_data::resolve_graph_payload(
            node,
            def,
            &self.active.doc.nodes,
            &self.active.stores,
            &self.active.row_indices,
            &self.active.definitions,
            &self.active.caches,
            &self.scheduler,
        )
    }

    fn result_payload(&self, id: &str) -> Fallible<Json> {
        let node = self
            .active
            .doc
            .nodes
            .iter()
            .find(|n| n.id == id)
            .ok_or("Unknown result or analysis sheet.")?;
        let (analysis_id, requested_tab) = match &node.payload {
            Payload::Analysis { .. } => (node.id.as_str(), None),
            Payload::Result { tab } => (
                node.inputs
                    .iter()
                    .find(|i| i.slot == "analysis")
                    .map(|i| i.source.as_str())
                    .ok_or("Result missing analysis parent.")?,
                Some(tab.as_str()),
            ),
            _ => return Err("Select an analysis or result sheet.".into()),
        };
        let analysis_node = self
            .active
            .doc
            .nodes
            .iter()
            .find(|n| n.id == analysis_id)
            .ok_or("Missing analysis node.")?;
        let Payload::Analysis { definition: def_id } = &analysis_node.payload else {
            return Err("Parent node is not an analysis.".into());
        };
        let definition = self
            .active
            .definitions
            .get(def_id)
            .ok_or("Missing analysis definition.")?;
        let source_id = analysis_node.inputs.first().map(|i| i.source.as_str());
        let status = self
            .scheduler
            .status(analysis_id)
            .unwrap_or(Status::Dirty);
        let cache = self.active.caches.get(analysis_id);
        let stale = cache.is_some() && status != Status::Clean;
        let error = self.node_errors.get(analysis_id);
        let progress = self.node_progress.get(analysis_id).copied();

        Ok(json!({
            "analysisId": analysis_id,
            "analysisTitle": analysis_node.title,
            "sourceId": source_id,
            "tab": requested_tab,
            "definition": definition,
            "status": status_str(status),
            "stale": stale,
            "progress": progress,
            "error": error,
            "cache": cache,
        }))
    }

    pub fn dispatch(&mut self, input: Json) -> Fallible<Json> {
        let cmd: Command = serde_json::from_value(input).map_err(|e| e.to_string())?;
        let mut next;
        let mut changed: Option<Vec<String>> = None;
        let mut reset_session = false;
        let mut opened_project = false;

        match cmd {
            Command::State => return Ok(self.state()),
            Command::TableValues { id } => {
                let t = self.active.table(&id)?;
                let width = t.schema.width();
                let store = &self.active.stores[&id];
                let rows = store.populated_rows().last().map_or(0, |r| r + 1);
                if rows.saturating_mul(width) > MAX_CELLS {
                    return Err("Table tools support at most 1,048,576 cells per operation.".into());
                }
                let mut values = Vec::with_capacity(rows);
                let mut excluded = Vec::new();
                for r in 0..rows {
                    let mut row = Vec::with_capacity(width);
                    for c in 0..width {
                        let cell = store.get(r, c);
                        if cell.excluded {
                            excluded.push((r, c))
                        }
                        row.push(match cell.value {
                            Some(Value::Number(x)) => json!(x),
                            None => Json::Null,
                            _ => Json::String(display(&cell)),
                        });
                    }
                    values.push(row);
                }
                return Ok(
                    json!({"schema":t.schema,"values":values,"excluded":excluded,"title":self.active.doc.nodes.iter().find(|n|n.id==id).unwrap().title}),
                );
            }
            Command::ExportPrism { ids } => {
                return Ok(Json::String(pzfx_write::write(&self.active, &ids)?));
            }
            Command::Save => {
                return Ok(Json::String(self.active.file_with_caches(|id| {
                    self.scheduler.status(id) == Some(Status::Clean)
                })?));
            }
            Command::Find { id, text, whole } => {
                return Ok(json!(edit_table::find(&self.active, &id, &text, whole)?));
            }
            Command::SaveFamily { id } => {
                return Ok(Json::String(self.active.family(&id)?.file_with_caches(|id| {
                    self.scheduler.status(id) == Some(Status::Clean)
                })?));
            }
            Command::GetResult { ref id } => return self.result_payload(id),
            Command::GetGraphData { ref id } => return self.graph_payload(id),
            Command::GetFigure { ref id, ref view } => {
                let snap = &self.active;
                let cache = snap.analysis_id_for_node(id).and_then(|a| snap.caches.get(a));
                let figure = snap.result_figure(id, view.as_deref());
                return Ok(json!({
                    "figure": figure.zip(cache).map(|(f, c)| result_plots::preview(&f, id, c, view.as_deref())),
                }));
            }
            Command::RerunAnalysis { ref id } => {
                let analysis_id = self
                    .active
                    .analysis_id_for_node(id)
                    .ok_or("Unknown analysis.")?
                    .to_owned();
                let graph = Dag::compile(&self.active.doc.nodes)?;
                let affected = graph.affected(&analysis_id);
                self.revision += 1;
                self.affected = affected.clone();
                self.scheduler
                    .invalidate(&self.active.doc.nodes, &affected, self.revision);
                self.node_errors.remove(&analysis_id);
                self.node_progress.remove(&analysis_id);
                self.active.doc.revision = self.revision.to_string();
                return Ok(self.state());
            }
            Command::Tile { ref id, ref rect } | Command::Copy { ref id, ref rect } => {
                rect.check(self.active.table(id)?)?;
                let store = &self.active.stores[id];
                let copy = matches!(cmd, Command::Copy { .. });
                let plan: BTreeMap<_, _> = self
                    .active
                    .table(id)?
                    .schema
                    .formula_plan()?
                    .into_iter()
                    .map(|s| (s.output, s))
                    .collect();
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
                            let label = if cell.value.is_none() {
                                plan.get(&c)
                                    .and_then(|step| formulas::warning(step, store, r))
                            } else {
                                None
                            };
                            row.push((
                                label.map(str::to_owned).unwrap_or_else(|| display(&cell)),
                                cell.excluded,
                            ))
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
                    Command::PutSheet { id, title, payload } => {
                        let key = next.put_sheet(id, title, payload, &mut self.sequence)?;
                        changed = Some(vec![key]);
                    }
                    Command::CopyStyle { source, targets } => {
                        next.copy_style(&source, &targets)?;
                        changed = Some(targets);
                    }
                    Command::CopyPipeline { source, target } => {
                        changed = Some(next.copy_pipeline(&source, &target, &mut self.sequence)?);
                    }
                    Command::New { title } => {
                        next = empty(name(title)?);
                        reset_session = true;
                    }
                    Command::Open {
                        text,
                        data,
                        title,
                        as_template,
                    } => {
                        let ready;
                        (next, ready) = open_any(text, data, title.as_deref())?;
                        for a in ready {
                            let spec = lookup_operation(a.operation, 1)?;
                            next.add_analysis(&mut self.sequence, spec, &a.source, name(a.title)?, a.options);
                        }
                        if as_template {
                            next.doc.project_id = format!("tpl-{}", next_session_token());
                            if let Some(t) = title.filter(|s| !s.trim().is_empty()) {
                                next.doc.title = name(t)?;
                            } else {
                                next.doc.title = format!("{} (Template)", next.doc.title);
                            }
                            for n in &next.doc.nodes {
                                if matches!(n.payload, Payload::Data { .. }) {
                                    next.stores.insert(n.id.clone(), Store::default());
                                }
                            }
                            next.caches.clear();
                            if let Ok(dag) = Dag::compile(&next.doc.nodes) {
                                derived::recompute_derived_nodes(&mut next, &dag, None);
                            }
                        }
                        reset_session = true;
                        opened_project = !as_template;
                    }
                    Command::Project { title } => next.doc.title = name(title)?,
                    Command::Create {
                        text,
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
                            if !next.doc.nodes.iter().any(|n| n.id == id) {
                                break id;
                            }
                        };
                        let table = DataTable {
                            schema,
                            storage_id: id.clone(),
                            row_count: rows,
                            derivation: None,
                        };
                        next.doc.nodes.push(DagNode {
                            id: id.clone(),
                            title: name(title)?,
                            inputs: vec![],
                            payload: Payload::Data { table },
                        });
                        next.stores.insert(id.clone(), Store::default());
                        next.row_indices.insert(id.clone(), RowIndex::new(rows));
                        if let Some(text) = text {
                            next.paste(&id, 0, 0, &text, false)?;
                        }
                        changed = Some(vec![id]);
                    }
                    Command::CreateAnalysis {
                        title,
                        source,
                        operation,
                        operation_version,
                        options,
                    } => {
                        let spec = lookup_operation(&operation, operation_version)?;
                        let src_node = next
                            .doc
                            .nodes
                            .iter()
                            .find(|n| n.id == source)
                            .ok_or("Unknown source data table.")?;
                        let src_table = src_node.table()?;
                        if !spec.accepts(src_table.schema.kind()) {
                            return Err(format!(
                                "'{}' requires a {:?} table (selected table is {:?}).",
                                spec.title,
                                spec.schema,
                                src_table.schema.kind()
                            ));
                        }
                        let opts = if options.is_null() {
                            json!({})
                        } else {
                            if !options.is_object() {
                                return Err("Analysis options must be a JSON object.".into());
                            }
                            validate_json_finite(&options)?;
                            options
                        };
                        let analysis_title = match title {
                            Some(t) if !t.trim().is_empty() => name(t)?,
                            _ => format!("{} of {}", spec.title, src_node.title),
                        };
                        let analysis_id =
                            next.add_analysis(&mut self.sequence, spec, &source, analysis_title, opts);
                        changed = Some(vec![analysis_id]);
                    }
                    Command::UpdateAnalysis { id, title, options } => {
                        let analysis_id = next
                            .analysis_id_for_node(&id)
                            .ok_or("Unknown analysis.")?
                            .to_owned();
                        let def_id = match &next
                            .doc
                            .nodes
                            .iter()
                            .find(|n| n.id == analysis_id)
                            .ok_or("Unknown analysis.")?
                            .payload
                        {
                            Payload::Analysis { definition } => definition.clone(),
                            _ => return Err("Node is not an analysis.".into()),
                        };
                        if let Some(new_title) = title {
                            let clean = name(new_title)?;
                            let tab_count = next
                                .definitions
                                .get(&def_id)
                                .map(|d| d.tabs.len())
                                .unwrap_or(1);
                            let tab_titles: BTreeMap<String, String> = next
                                .definitions
                                .get(&def_id)
                                .map(|d| {
                                    d.tabs
                                        .iter()
                                        .map(|t| (t.id.clone(), t.title.clone()))
                                        .collect()
                                })
                                .unwrap_or_default();
                            for n in &mut next.doc.nodes {
                                if n.id == analysis_id {
                                    n.title = clean.clone();
                                } else if let Payload::Result { tab } = &n.payload {
                                    if n.inputs
                                        .iter()
                                        .any(|i| i.slot == "analysis" && i.source == analysis_id)
                                    {
                                        n.title = if tab_count == 1 {
                                            clean.clone()
                                        } else {
                                            let tt = tab_titles
                                                .get(tab)
                                                .map(String::as_str)
                                                .unwrap_or(tab.as_str());
                                            format!("{clean} · {tt}")
                                        };
                                    }
                                }
                            }
                        }
                        if let Some(opts) = options {
                            if !opts.is_object() {
                                return Err("Analysis options must be a JSON object.".into());
                            }
                            validate_json_finite(&opts)?;
                            let def = next
                                .definitions
                                .get_mut(&def_id)
                                .ok_or("Missing analysis definition.")?;
                            def.options = opts;
                            def.config_version = def.config_version.saturating_add(1);
                        }
                        changed = Some(vec![analysis_id]);
                    }
                    Command::CreateGraph {
                        title,
                        source,
                        plot_type,
                        result_id,
                        view,
                    } => {
                        let src_node = next
                            .doc
                            .nodes
                            .iter()
                            .find(|n| n.id == source)
                            .ok_or("Unknown source data table.")?;
                        let figure = match &src_node.payload {
                            Payload::Result { .. } => Some(
                                next.result_figure(&source, view.as_deref())
                                    .ok_or("These results have no graph of their own.")?,
                            ),
                            _ => None,
                        };
                        let src_title = src_node.title.clone();
                        let graph_title = match title {
                            Some(t) if !t.trim().is_empty() => name(t)?,
                            _ => match &figure {
                                // Results can carry the name of their figure already.
                                Some(f) if src_title.starts_with(f.name) => src_title.clone(),
                                Some(f) => format!("{} of {src_title}", f.name).chars().take(100).collect(),
                                None => format!("Graph of {src_title}"),
                            },
                        };
                        let mut inputs = vec![Input {
                            slot: "points".into(),
                            source: source.clone(),
                            output: vec![],
                        }];
                        // The number on a figure can sit on another tab of the same analysis.
                        if let Some((_, tab, key)) = figure.as_ref().and_then(|f| f.value) {
                            let sheet = next.analysis_id_for_node(&source).and_then(|a| {
                                next.doc.nodes.iter().find(|n| {
                                    matches!(&n.payload, Payload::Result { tab: t } if t == tab)
                                        && n.inputs.iter().any(|i| i.source == a)
                                })
                            });
                            if let Some(sheet) = sheet {
                                inputs.push(Input {
                                    slot: "hook_value".into(),
                                    source: sheet.id.clone(),
                                    output: vec!["scalars".into(), key.into()],
                                });
                            }
                        }
                        if let Some(rid) = result_id {
                            let rnode = next
                                .doc
                                .nodes
                                .iter()
                                .find(|n| n.id == rid)
                                .ok_or("Unknown linked result sheet.")?;
                            let Payload::Result { tab } = &rnode.payload else {
                                return Err("Linked node must be a result sheet.".into());
                            };
                            let slot = if tab == "curve" { "curve" } else { "result" };
                            inputs.push(Input {
                                slot: slot.into(),
                                source: rid,
                                output: vec![],
                            });
                        }
                        let graph_id = loop {
                            self.sequence += 1;
                            let id = format!("g{}", self.sequence);
                            if !next.doc.nodes.iter().any(|n| n.id == id) {
                                break id;
                            }
                        };
                        let def_id = format!("gdef-{graph_id}");
                        let def = match &figure {
                            Some(f) => f.definition(def_id.clone(), f.name.into(), view.as_deref()),
                            None => GraphDefinition::default_for_schema(
                                def_id.clone(),
                                graph_title.clone(),
                                &src_node.table()?.schema,
                                plot_type,
                            ),
                        };
                        def.validate()?;
                        graph_source_fits(src_node, &def)?;
                        next.graph_definitions.insert(def_id.clone(), def);
                        next.doc.nodes.push(DagNode {
                            id: graph_id.clone(),
                            title: graph_title,
                            inputs,
                            payload: Payload::Graph { definition: def_id },
                        });
                        changed = Some(vec![graph_id]);
                    }
                    Command::PlotFunction { formula, x_min, x_max } => {
                        let mut fresh = |prefix: &str, doc: &ProjectDocument| loop {
                            self.sequence += 1;
                            let id = format!("{prefix}{}", self.sequence);
                            if !doc.nodes.iter().any(|n| n.id == id) {
                                break id;
                            }
                        };
                        let (table, graph) = (fresh("t", &next.doc), fresh("g", &next.doc));
                        let short: String = format!("y = {}", formula.trim()).chars().take(90).collect();
                        wrangle::function_table(&mut next, table.clone(), short.clone(), &formula, x_min, x_max)?;
                        let schema = next.table(&table)?.schema.clone();
                        let def_id = format!("gdef-{graph}");
                        let mut def =
                            GraphDefinition::default_for_schema(def_id.clone(), short.clone(), &schema, None);
                        def.show_points = false;
                        def.show_legend = false;
                        def.error_bars = ErrorBarMode::None;
                        def.y_axis.title = "Y".into();
                        for style in def.series_styles.values_mut() {
                            style.show_line = true;
                        }
                        def.validate()?;
                        next.graph_definitions.insert(def_id.clone(), def);
                        next.doc.nodes.push(DagNode {
                            id: graph.clone(),
                            title: format!("Graph of {short}").chars().take(100).collect(),
                            inputs: vec![Input { slot: "points".into(), source: table.clone(), output: vec![] }],
                            payload: Payload::Graph { definition: def_id },
                        });
                        changed = Some(vec![table, graph]);
                    }
                    Command::UpdateGraph {
                        id,
                        title,
                        definition,
                        inputs,
                    } => {
                        let node_idx = next
                            .doc
                            .nodes
                            .iter()
                            .position(|n| n.id == id)
                            .ok_or("Unknown graph sheet.")?;
                        let Payload::Graph { definition: def_id } =
                            next.doc.nodes[node_idx].payload.clone()
                        else {
                            return Err("Node is not a graph sheet.".into());
                        };
                        if let Some(new_title) = title {
                            next.doc.nodes[node_idx].title = name(new_title)?;
                        }
                        if let Some(new_inputs) = inputs {
                            let pts = new_inputs
                                .iter()
                                .find(|i| i.slot == "points")
                                .ok_or("Graph must retain its 'points' data table input.")?;
                            if !next.doc.nodes.iter().any(|n| {
                                n.id == pts.source
                                    && matches!(n.payload, Payload::Data { .. } | Payload::Result { .. })
                            }) {
                                return Err("A graph needs a data table or a result.".into());
                            }
                            for inp in &new_inputs {
                                if inp.slot != "points"
                                    && !next.doc.nodes.iter().any(|n| {
                                        n.id == inp.source
                                            && matches!(
                                                n.payload,
                                                Payload::Result { .. } | Payload::Data { .. }
                                            )
                                    })
                                {
                                    return Err(format!(
                                        "Graph input slot '{}' must reference a valid result or data node.",
                                        inp.slot
                                    ));
                                }
                            }
                            next.doc.nodes[node_idx].inputs = new_inputs;
                        }
                        if let Some(mut new_def) = definition {
                            new_def.id = def_id.clone();
                            new_def.validate()?;
                            let prev_ver = next
                                .graph_definitions
                                .get(&def_id)
                                .map(|d| d.config_version)
                                .unwrap_or(0);
                            new_def.config_version = prev_ver.saturating_add(1);
                            next.graph_definitions.insert(def_id.clone(), new_def);
                        }
                        let source = &next.doc.nodes[node_idx]
                            .inputs
                            .iter()
                            .find(|i| i.slot == "points")
                            .ok_or("Missing graph source.")?
                            .source;
                        let source = next
                            .doc
                            .nodes
                            .iter()
                            .find(|n| n.id == *source)
                            .ok_or("Missing graph source.")?;
                        graph_source_fits(source, &next.graph_definitions[&def_id])?;
                        changed = Some(vec![id]);
                    }
                    Command::RemoveFormula { id, column } => {
                        next.remove_formula(&id, &column)?;
                        changed = Some(vec![id]);
                    }
                    Command::SetFormula {
                        id,
                        column,
                        title,
                        formula,
                    } => {
                        let node = next
                            .doc
                            .nodes
                            .iter_mut()
                            .find(|n| n.id == id)
                            .ok_or("Unknown table")?;
                        let Payload::Data { table } = &mut node.payload else {
                            return Err("Select a data table.".into());
                        };
                        let TableSchema::MultipleVariables { columns } = &mut table.schema else {
                            return Err("Select a Multiple Variables table.".into());
                        };
                        if let Some(key) = column {
                            let target = columns.iter_mut()
                                .find(|v| v.id == key && v.formula.is_some())
                                .ok_or("Choose a calculated column. Source columns cannot be replaced.")?;
                            target.formula = Some(formula);
                        } else {
                            let mut i = columns.len() + 1;
                            while columns.iter().any(|v| v.id == format!("calc{i}")) {
                                i += 1;
                            }
                            columns.push(Variable {
                                id: format!("calc{i}"),
                                title: name(title.ok_or("Enter a variable name.")?)?,
                                role: VariableRole::Continuous,
                                formula: Some(formula),
                            });
                        }
                        table.schema.validate()?;
                        formulas::refresh(&table.schema, next.stores.get_mut(&id).unwrap(), None)?;
                        changed = Some(vec![id]);
                    }
                    Command::Rename { id, title, column } => {
                        let n = next
                            .doc
                            .nodes
                            .iter_mut()
                            .find(|n| n.id == id)
                            .ok_or("Unknown sheet")?;
                        if let Some(key) = column {
                            if let Payload::Data { table } = &mut n.payload {
                                let title = name(title)?;
                                let old = match &table.schema {
                                    TableSchema::MultipleVariables { columns } => columns
                                        .iter()
                                        .find(|v| v.id == key)
                                        .map(|v| v.title.clone()),
                                    _ => None,
                                };
                                table.schema.rename(&key, title.clone())?;
                                table.schema.validate()?;
                                if let Some(old) = old {
                                    for graph in &next.doc.nodes {
                                        if !graph
                                            .inputs
                                            .iter()
                                            .any(|i| i.slot == "points" && i.source == id)
                                        {
                                            continue;
                                        }
                                        let Payload::Graph { definition } = &graph.payload else {
                                            continue;
                                        };
                                        let Some(def) = next.graph_definitions.get_mut(definition)
                                        else {
                                            continue;
                                        };
                                        if let Some(axes) = &def.variable_axes {
                                            if axes[0] == key && def.x_axis.title == old {
                                                def.x_axis.title = title.clone();
                                            }
                                            if axes[1] == key && def.y_axis.title == old {
                                                def.y_axis.title = title.clone();
                                            }
                                        }
                                    }
                                }
                            }
                        } else {
                            n.title = name(title)?
                        }
                        changed = Some(vec![id]);
                    }
                    Command::Delete { id, cascade } => {
                        let node_idx = next
                            .doc
                            .nodes
                            .iter()
                            .position(|n| n.id == id)
                            .ok_or("Unknown sheet")?;
                        let kind = next.doc.nodes[node_idx].payload.clone();
                        let graph = Dag::compile(&next.doc.nodes)?;
                        match kind {
                            Payload::Data { .. } => {
                                let affected = graph.affected(&id);
                                if affected.len() > 1 && !cascade {
                                    return Err(
                                        "This table is referenced by downstream analyses, graphs, or sheets. Delete them first or confirm cascading removal."
                                            .into(),
                                    );
                                }
                                let remove_set: BTreeSet<String> = affected.into_iter().collect();
                                for rid in &remove_set {
                                    next.stores.remove(rid);
                                    next.row_indices.remove(rid);
                                    next.caches.remove(rid);
                                }
                                let mut removed_defs = Vec::new();
                                let mut removed_gdefs = Vec::new();
                                for n in &next.doc.nodes {
                                    if remove_set.contains(&n.id) {
                                        match &n.payload {
                                            Payload::Analysis { definition } => {
                                                removed_defs.push(definition.clone());
                                            }
                                            Payload::Graph { definition } => {
                                                removed_gdefs.push(definition.clone());
                                            }
                                            _ => {}
                                        }
                                    }
                                }
                                for def_id in removed_defs {
                                    next.definitions.remove(&def_id);
                                }
                                for gdef_id in removed_gdefs {
                                    next.graph_definitions.remove(&gdef_id);
                                }
                                next.doc.nodes.retain(|n| !remove_set.contains(&n.id));
                            }
                            Payload::Analysis { .. } | Payload::Result { .. } => {
                                let aid = next
                                    .analysis_id_for_node(&id)
                                    .ok_or("Unknown analysis")?
                                    .to_owned();
                                let mut remove_set: BTreeSet<String> = BTreeSet::new();
                                remove_set.insert(aid.clone());
                                for n in &next.doc.nodes {
                                    if matches!(n.payload, Payload::Result { .. })
                                        && n.inputs
                                            .iter()
                                            .any(|i| i.slot == "analysis" && i.source == aid)
                                    {
                                        remove_set.insert(n.id.clone());
                                    }
                                }
                                if cascade {
                                    for dep in graph.affected(&aid) {
                                        remove_set.insert(dep);
                                    }
                                }
                                // Check nothing outside remove_set references removed nodes.
                                for n in &next.doc.nodes {
                                    if !remove_set.contains(&n.id)
                                        && n.inputs.iter().any(|i| remove_set.contains(&i.source))
                                    {
                                        return Err(
                                            "This analysis result is referenced by a downstream sheet."
                                                .into(),
                                        );
                                    }
                                }
                                let mut removed_gdefs = Vec::new();
                                for n in &next.doc.nodes {
                                    if remove_set.contains(&n.id) {
                                        if let Payload::Graph { definition } = &n.payload {
                                            removed_gdefs.push(definition.clone());
                                        }
                                    }
                                }
                                for gdef_id in removed_gdefs {
                                    next.graph_definitions.remove(&gdef_id);
                                }
                                if let Some(DagNode {
                                    payload: Payload::Analysis { definition },
                                    ..
                                }) = next.doc.nodes.iter().find(|n| n.id == aid)
                                {
                                    let def_id = definition.clone();
                                    next.definitions.remove(&def_id);
                                }
                                next.caches.remove(&aid);
                                next.doc.nodes.retain(|n| !remove_set.contains(&n.id));
                            }
                            Payload::Graph { definition } => {
                                let affected = graph.affected(&id);
                                if affected.len() > 1 && !cascade {
                                    return Err(
                                        "This graph is referenced by a downstream layout or sheet."
                                            .into(),
                                    );
                                }
                                let remove_set: BTreeSet<String> = affected.into_iter().collect();
                                next.graph_definitions.remove(&definition);
                                next.doc.nodes.retain(|n| !remove_set.contains(&n.id));
                            }
                            _ => {
                                next.doc.nodes.retain(|n| n.id != id);
                            }
                        }
                    }
                    Command::Extend { id, rows } => {
                        let t = next.table(&id)?;
                        if t.derivation.is_some() {
                            return Err(
                                "Derived Green-Grid tables size automatically from their source sheet."
                                    .into(),
                            );
                        }
                        let count = t.row_count.saturating_add(rows);
                        next.rows(&id, count)?;
                        changed = Some(vec![id]);
                    }
                    Command::Edit { id, r, c, text } => {
                        next.paste(&id, r, c, &text, true)?;
                        changed = Some(vec![id]);
                    }
                    Command::Paste { id, r, c, text } => {
                        next.paste(&id, r, c, &text, false)?;
                        changed = Some(vec![id]);
                    }
                    Command::Exclude { ref id, ref rect } | Command::Clear { ref id, ref rect } => {
                        let exclude = matches!(edit, Command::Exclude { .. });
                        let t = next.table(id)?;
                        if t.derivation.is_some() {
                            return Err(
                                "Derived Green-Grid tables update automatically from their source sheet and cannot be edited directly."
                                    .into(),
                            );
                        }
                        rect.check(t)?;
                        formulas::check_raw(&t.schema, rect.c..rect.c + rect.w)?;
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
                        next.recalculate(id, rect.r..rect.r + rect.h, rect.c..rect.c + rect.w)?;
                        changed = Some(vec![id.clone()]);
                    }
                    Command::TransformTable {
                        source,
                        title,
                        live,
                        info_id,
                        options,
                    } => {
                        let src_title = next
                            .doc
                            .nodes
                            .iter()
                            .find(|n| n.id == source)
                            .ok_or("Unknown source data table.")?
                            .title
                            .clone();
                        let new_title = match title {
                            Some(t) if !t.trim().is_empty() => name(t)?,
                            _ => format!("Transform ({}) of {src_title}", options.kind),
                        };
                        if !options.in_place && live {
                            let new_id = loop {
                                self.sequence += 1;
                                let id = format!("t{}", self.sequence);
                                if !next.doc.nodes.iter().any(|n| n.id == id) {
                                    break id;
                                }
                            };
                            let deriv = TableDerivation::Transform {
                                transform_kind: options.kind.clone(),
                                target: options.target.clone(),
                                custom_formula: options.custom_formula.clone(),
                                baseline_value: options.baseline_value,
                                info_id,
                            };
                            let affected_id = derived::create_derived_table(
                                &mut next, &source, new_id, new_title, deriv,
                            )?;
                            changed = Some(vec![affected_id]);
                        } else {
                            if options.in_place && next.table(&source)?.derivation.is_some() {
                                return Err(
                                    "Cannot transform a live Green-Grid table in place. Uncheck 'Apply in place' to chain a new Green-Grid table."
                                        .into(),
                                );
                            }
                            let new_id = if options.in_place {
                                None
                            } else {
                                Some(loop {
                                    self.sequence += 1;
                                    let id = format!("t{}", self.sequence);
                                    if !next.doc.nodes.iter().any(|n| n.id == id) {
                                        break id;
                                    }
                                })
                            };
                            let affected_id = wrangle::transform_table(
                                &mut next, &source, new_id, new_title, &options,
                            )?;
                            changed = Some(vec![affected_id]);
                        }
                    }
                    Command::FilterTable {
                        source,
                        title,
                        live,
                        match_all,
                        rules,
                    } => {
                        let src_title = next
                            .doc
                            .nodes
                            .iter()
                            .find(|n| n.id == source)
                            .ok_or("Unknown source data table.")?
                            .title
                            .clone();
                        let new_title = match title {
                            Some(t) if !t.trim().is_empty() => name(t)?,
                            _ => format!("Filtered {src_title}"),
                        };
                        let new_id = loop {
                            self.sequence += 1;
                            let id = format!("t{}", self.sequence);
                            if !next.doc.nodes.iter().any(|n| n.id == id) {
                                break id;
                            }
                        };
                        let affected_id = if live {
                            let specs: Vec<FilterRuleSpec> = rules
                                .into_iter()
                                .map(|r| FilterRuleSpec {
                                    column: r.column,
                                    op: r.op,
                                    value: r.value,
                                })
                                .collect();
                            derived::create_derived_table(
                                &mut next,
                                &source,
                                new_id,
                                new_title,
                                TableDerivation::Filter {
                                    match_all,
                                    rules: specs,
                                },
                            )?
                        } else {
                            wrangle::filter_table(
                                &mut next, &source, new_id, new_title, match_all, &rules,
                            )?
                        };
                        changed = Some(vec![affected_id]);
                    }
                    Command::ProcessTable {
                        source,
                        title,
                        derivation,
                    } => {
                        let src_title = next
                            .doc
                            .nodes
                            .iter()
                            .find(|n| n.id == source)
                            .ok_or("Unknown source data table.")?
                            .title
                            .clone();
                        let default_prefix = match &derivation {
                            TableDerivation::TransformConcentrations { to_unit, .. } => {
                                format!("Concentrations ({to_unit}) of")
                            }
                            TableDerivation::Normalize { .. } => "Normalized".into(),
                            TableDerivation::PruneRows { step, .. } => format!("Pruned (÷{step})"),
                            TableDerivation::Transpose => "Transposed".into(),
                            TableDerivation::FractionOfTotal { .. } => "Fraction of total ·".into(),
                            TableDerivation::RowStatistics { metric } => {
                                format!("Row stats ({metric}) of")
                            }
                            TableDerivation::Transform { transform_kind, .. } => {
                                format!("Transform ({transform_kind}) of")
                            }
                            TableDerivation::Filter { .. } => "Filtered".into(),
                        };
                        let new_title = match title {
                            Some(t) if !t.trim().is_empty() => name(t)?,
                            _ => format!("{default_prefix} {src_title}"),
                        };
                        let new_id = loop {
                            self.sequence += 1;
                            let id = format!("t{}", self.sequence);
                            if !next.doc.nodes.iter().any(|n| n.id == id) {
                                break id;
                            }
                        };
                        let affected_id = derived::create_derived_table(
                            &mut next, &source, new_id, new_title, derivation,
                        )?;
                        changed = Some(vec![affected_id]);
                    }
                    Command::SortTable {
                        id,
                        column,
                        descending,
                    } => {
                        wrangle::sort_table(&mut next, &id, column, descending)?;
                        changed = Some(vec![id]);
                    }
                    Command::InsertRows { id, at, count } => {
                        edit_table::insert_rows(&mut next, &id, at, count)?;
                        changed = Some(vec![id]);
                    }
                    Command::DeleteRows { id, at, count } => {
                        edit_table::delete_rows(&mut next, &id, at, count)?;
                        changed = Some(vec![id]);
                    }
                    Command::InsertSeries { id, at, title } => {
                        edit_table::insert_series(&mut next, &id, at, title)?;
                        changed = Some(vec![id]);
                    }
                    Command::DeleteSeries { id, series } => {
                        edit_table::delete_series(&mut next, &id, &series)?;
                        changed = Some(vec![id]);
                    }
                    Command::Replace { id, text, with, whole } => {
                        if edit_table::replace(&mut next, &id, &text, &with, whole)? == 0 {
                            return Err("Nothing in this table matches.".into());
                        }
                        changed = Some(vec![id]);
                    }
                    Command::DuplicateFamily {
                        source,
                        clear_data,
                        title,
                    } => {
                        let (_, created) = next.duplicate_family(
                            &source,
                            clear_data,
                            title,
                            &mut self.sequence,
                        )?;
                        changed = Some(created);
                    }
                    Command::ReshapeTable {
                        source,
                        title,
                        options,
                    } => {
                        let src_title = next
                            .doc
                            .nodes
                            .iter()
                            .find(|n| n.id == source)
                            .ok_or("Unknown source data table.")?
                            .title
                            .clone();
                        let new_title = match title {
                            Some(t) if !t.trim().is_empty() => name(t)?,
                            _ => format!(
                                "{} {src_title}",
                                if options.mode == "longToWide" {
                                    "Unstacked"
                                } else {
                                    "Stacked"
                                }
                            ),
                        };
                        let new_id = loop {
                            self.sequence += 1;
                            let id = format!("t{}", self.sequence);
                            if !next.doc.nodes.iter().any(|n| n.id == id) {
                                break id;
                            }
                        };
                        let affected_id = wrangle::reshape_table(
                            &mut next, &source, new_id, new_title, &options,
                        )?;
                        changed = Some(vec![affected_id]);
                    }
                    Command::SimulateData { title, spec } => {
                        let new_title = match title {
                            Some(t) if !t.trim().is_empty() => name(t)?,
                            _ => format!("Simulated {}", spec.kind),
                        };
                        let new_id = loop {
                            self.sequence += 1;
                            let id = format!("t{}", self.sequence);
                            if !next.doc.nodes.iter().any(|n| n.id == id) {
                                break id;
                            }
                        };
                        let affected_id =
                            wrangle::simulate_data(&mut next, new_id, new_title, &spec)?;
                        changed = Some(vec![affected_id]);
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
                self.prune_history();
                self.redo.clear();
            }
        }

        let graph = Dag::compile(&next.doc.nodes)?;
        let affected_nodes: Vec<String> = match changed {
            Some(roots) => {
                let mut seen = BTreeSet::new();
                let mut out = Vec::new();
                for root in roots {
                    for id in graph.affected(&root) {
                        if seen.insert(id.clone()) {
                            out.push(id);
                        }
                    }
                }
                out
            }
            None => next.doc.nodes.iter().map(|n| n.id.clone()).collect(),
        };
        if !opened_project {
            derived::recompute_derived_nodes(&mut next, &graph, Some(&affected_nodes));
        }

        self.revision += 1;
        if reset_session {
            // Fresh session token ensures late replies from a closed project can never publish.
            self.session_token = next_session_token();
            self.node_errors.clear();
            self.node_progress.clear();
            self.node_revisions.clear();
        }
        self.affected = affected_nodes;
        self.scheduler
            .invalidate(&next.doc.nodes, &self.affected, self.revision);

        // On Open, if an analysis has a validated cache matching its definition, keep it Clean
        // only when its inputs weren't modified; otherwise leave it Dirty so it recomputes.
        // Note: input_fingerprint check happens on live worker verification when needed, and
        // any cache with mismatched definition was already stripped in Snapshot::open.
        if opened_project {
            for n in &next.doc.nodes {
                if matches!(n.payload, Payload::Analysis { .. }) && next.caches.contains_key(&n.id)
                {
                    self.scheduler
                        .set_status(&n.id, self.revision, Status::Clean);
                    self.scheduler
                        .settle_analysis_results(&next.doc.nodes, &n.id, true);
                }
            }
        }
        settle_graphs(&mut self.scheduler, &next, self.revision);

        let valid_ids: BTreeSet<&str> = next.doc.nodes.iter().map(|n| n.id.as_str()).collect();
        self.node_errors
            .retain(|k, _| valid_ids.contains(k.as_str()));
        self.node_progress
            .retain(|k, _| valid_ids.contains(k.as_str()));
        self.node_revisions
            .retain(|k, _| valid_ids.contains(k.as_str()));
        for id in &self.affected {
            self.node_revisions.insert(id.clone(), self.revision);
            self.node_errors.remove(id);
            self.node_progress.remove(id);
        }

        next.doc.revision = self.revision.to_string();
        self.active = next;
        Ok(self.state())
    }

    pub fn current(&self, id: &str, version: u64) -> bool {
        self.scheduler.current(id, version)
    }

    pub fn has_dirty_analyses(&self) -> bool {
        self.active.doc.nodes.iter().any(|n| {
            matches!(n.payload, Payload::Analysis { .. })
                && self.scheduler.status(&n.id) == Some(Status::Dirty)
        })
    }

    /// Claims up to `capacity` ready Analysis jobs, capturing immutable snapshots so the caller
    /// can release the session mutex before serializing Arrow IPC and invoking Python.
    pub fn claim_analysis_jobs(&mut self, capacity: usize) -> Vec<DispatchedJob> {
        let tickets = self
            .scheduler
            .claim_analyses(&self.active.doc.nodes, capacity);
        let mut jobs = Vec::with_capacity(tickets.len());

        for ticket in tickets {
            let Some(node) = self.active.doc.nodes.iter().find(|n| n.id == ticket.id) else {
                continue;
            };
            let Payload::Analysis { definition: def_id } = &node.payload else {
                continue;
            };
            let Some(definition) = self.active.definitions.get(def_id).cloned() else {
                continue;
            };

            let mut inputs = Vec::with_capacity(node.inputs.len());
            let mut input_versions = BTreeMap::new();
            let mut ok = true;
            for inp in &node.inputs {
                let Some(src_node) = self.active.doc.nodes.iter().find(|n| n.id == inp.source)
                else {
                    ok = false;
                    break;
                };
                let Ok(table) = src_node.table() else {
                    ok = false;
                    break;
                };
                let Some(store) = self.active.stores.get(&inp.source) else {
                    ok = false;
                    break;
                };
                let row_index = self
                    .active
                    .row_indices
                    .get(&inp.source)
                    .cloned()
                    .unwrap_or_else(|| RowIndex::new(table.row_count));
                let ver = self
                    .node_revisions
                    .get(&inp.source)
                    .copied()
                    .unwrap_or(self.revision)
                    .to_string();
                input_versions.insert(inp.source.clone(), ver.clone());
                inputs.push(PreparedTableInput {
                    slot: inp.slot.clone(),
                    source_id: inp.source.clone(),
                    source_version: ver,
                    table: table.clone(),
                    store: store.clone(),
                    row_index,
                });
            }
            if !ok {
                self.scheduler.finish(&ticket, false);
                continue;
            }

            let receipt = JobReceipt {
                session_token: self.session_token.clone(),
                job_id: next_job_id(),
                node_id: ticket.id.clone(),
                generation: ticket.generation,
                input_versions,
                config_version: definition.config_version,
            };
            self.node_errors.remove(&ticket.id);
            self.node_progress.insert(ticket.id.clone(), 0.0);
            self.active_jobs
                .insert(receipt.job_id.clone(), receipt.clone());

            jobs.push(DispatchedJob {
                receipt,
                definition,
                inputs,
            });
        }
        jobs
    }

    /// Returns true if `receipt` still matches the active session, node, generation, input
    /// versions, configuration version and tracked job ID.
    pub fn is_job_current(&self, receipt: &JobReceipt) -> bool {
        if receipt.session_token != self.session_token {
            return false;
        }
        if !self.active_jobs.contains_key(&receipt.job_id) {
            return false;
        }
        if !self.scheduler.current(&receipt.node_id, receipt.generation)
            || self.scheduler.status(&receipt.node_id) != Some(Status::Running)
        {
            return false;
        }
        let Some(node) = self
            .active
            .doc
            .nodes
            .iter()
            .find(|n| n.id == receipt.node_id)
        else {
            return false;
        };
        let Payload::Analysis { definition: def_id } = &node.payload else {
            return false;
        };
        let Some(def) = self.active.definitions.get(def_id) else {
            return false;
        };
        if def.config_version != receipt.config_version {
            return false;
        }
        for (src_id, expected_ver) in &receipt.input_versions {
            let current_ver = self
                .node_revisions
                .get(src_id)
                .copied()
                .unwrap_or(self.revision)
                .to_string();
            if current_ver != *expected_ver {
                return false;
            }
        }
        true
    }

    /// Returns job IDs that were dispatched earlier but have been superseded by an edit, undo,
    /// delete, or project reload so the host can cancel them immediately.
    pub fn take_obsolete_jobs(&mut self) -> Vec<String> {
        let obsolete: Vec<String> = self
            .active_jobs
            .iter()
            .filter(|(_, receipt)| !self.is_job_current(receipt))
            .map(|(jid, _)| jid.clone())
            .collect();
        for jid in &obsolete {
            self.active_jobs.remove(jid);
        }
        obsolete
    }

    pub fn update_job_progress(&mut self, receipt: &JobReceipt, fraction: f64) -> bool {
        if !self.is_job_current(receipt) || !fraction.is_finite() {
            return false;
        }
        self.node_progress
            .insert(receipt.node_id.clone(), fraction.clamp(0.0, 1.0));
        true
    }

    /// Publishes all result tabs atomically ONLY if session, node, generation, inputs, config and
    /// job ID are all still current. Returns `false` if the job was superseded.
    pub fn publish_job_success(
        &mut self,
        receipt: &JobReceipt,
        tabs: Vec<ResultTabData>,
        warnings: Vec<AnalysisWarning>,
        provenance: Provenance,
    ) -> bool {
        if !self.is_job_current(receipt) {
            self.active_jobs.remove(&receipt.job_id);
            return false;
        }
        for tab in &tabs {
            if tab.validate().is_err() {
                return self.publish_job_failure(
                    receipt,
                    AnalysisError {
                        code: -32603,
                        message: format!("Worker produced invalid output for tab '{}'.", tab.id),
                        data: None,
                    },
                );
            }
        }
        let ticket = Ticket {
            id: receipt.node_id.clone(),
            generation: receipt.generation,
        };
        if !self.scheduler.finish(&ticket, true) {
            self.active_jobs.remove(&receipt.job_id);
            return false;
        }
        self.active_jobs.remove(&receipt.job_id);
        self.node_errors.remove(&receipt.node_id);
        self.node_progress.remove(&receipt.node_id);
        self.active.caches.insert(
            receipt.node_id.clone(),
            AnalysisCache {
                tabs,
                warnings,
                provenance,
                input_versions: receipt.input_versions.clone(),
                config_version: receipt.config_version,
            },
        );
        self.scheduler
            .settle_analysis_results(&self.active.doc.nodes, &receipt.node_id, true);
        settle_graphs(&mut self.scheduler, &self.active, self.revision);
        true
    }

    /// Records an actionable analysis failure ONLY if the receipt is still current, keeping any
    /// earlier cached result visibly marked stale and blocking downstream dependents.
    pub fn publish_job_failure(&mut self, receipt: &JobReceipt, error: AnalysisError) -> bool {
        if !self.is_job_current(receipt) {
            self.active_jobs.remove(&receipt.job_id);
            return false;
        }
        let ticket = Ticket {
            id: receipt.node_id.clone(),
            generation: receipt.generation,
        };
        if !self.scheduler.finish(&ticket, false) {
            self.active_jobs.remove(&receipt.job_id);
            return false;
        }
        self.active_jobs.remove(&receipt.job_id);
        self.node_progress.remove(&receipt.node_id);
        self.node_errors.insert(receipt.node_id.clone(), error);
        self.scheduler
            .settle_analysis_results(&self.active.doc.nodes, &receipt.node_id, false);
        settle_graphs(&mut self.scheduler, &self.active, self.revision);
        true
    }
}

fn settle_graphs(scheduler: &mut Scheduler, snap: &Snapshot, default_rev: u64) {
    // A layout may precede its graph in a loaded document.
    for n in snap
        .doc
        .nodes
        .iter()
        .filter(|n| matches!(n.payload, Payload::Graph { .. }))
        .chain(
            snap.doc
                .nodes
                .iter()
                .filter(|n| matches!(n.payload, Payload::Layout { .. })),
        )
    {
        if matches!(&n.payload, Payload::Graph{definition} if !snap.graph_definitions.contains_key(definition))
        {
            continue;
        }
        let mut any_failed = false;
        let mut all_clean = true;
        for inp in &n.inputs {
            match scheduler.status(&inp.source).unwrap_or(Status::Clean) {
                Status::Failed | Status::Blocked => {
                    any_failed = true;
                    all_clean = false;
                }
                Status::Clean => {}
                Status::Dirty | Status::Running => {
                    all_clean = false;
                }
            }
        }
        let target = if any_failed {
            Status::Blocked
        } else if all_clean {
            Status::Clean
        } else {
            Status::Dirty
        };
        let gen = scheduler.generation(&n.id).unwrap_or(default_rev);
        scheduler.set_status(&n.id, gen, target);
    }
}
