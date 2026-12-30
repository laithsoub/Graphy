# ProjectDocument, DAGNode and DataTable

[Graphy](../../README.md) / [Runtime](workspace.md) / Proposed data contract v1

The following declarations describe the wire format for review. In Phase 1, use Rust as the source of truth, generate the TypeScript declarations and check both against the same serialized examples. The document describes the project. Its data blocks travel separately.

## Ownership

| State | Owner | Saved with the project |
| --- | --- | --- |
| Sheet names and order, schema, dependencies, analysis configuration, graph styles and layouts | Rust document and referenced definitions | Yes |
| Measurements, row identity, row order and exclusions | Rust table store | Yes, as separate data and metadata |
| Cached results and provenance | Rust result store | Optional, validate before reuse |
| Dirty flags, generations, reverse edges, session token, history and running jobs | Rust session | No |
| Active sheet, focus, selection, scroll, zoom and open dialogs | React window | No |

## Rust representation

Use Serde with camelCase field names on each struct, internally tagged enums with the displayed tag keys, and camelCase variant names and variant fields. The numeric format version is exactly 1. Reject unknown versions before decoding payloads. Types here describe data only.

```rust
type Id = String;

struct ProjectDocument {
    format_version: u32,
    project_id: Id,
    title: String,
    revision: String,
    nodes: Vec<DAGNode>,
}

struct DAGNode {
    id: Id,
    title: String,
    inputs: Vec<Input>,
    payload: Payload,
}

struct Input {
    slot: String,
    source: Id,
    output: Vec<String>,
}

// Tag key "kind"
enum Payload {
    Data { table: DataTable },
    Info { definition: Id },
    Analysis { definition: Id },
    Result { tab: Id },
    Graph { definition: Id },
    Layout { definition: Id },
}

struct DataTable {
    storage_id: Id,
    row_count: u32,
    schema: TableSchema,
}

// Tag key "kind"
enum TableSchema {
    MultipleVariables { columns: Vec<Variable> },
    Xy { x: XColumn, y: Vec<Series> },
    Column { columns: Vec<NamedColumn> },
    Grouped { row_factor: NamedColumn, groups: Vec<Series> },
    Contingency { row_factor: NamedColumn, groups: Vec<Series> },
    Survival { x: XColumn, y: Vec<Series> },
    PartsOfWhole { row_factor: NamedColumn, groups: Vec<Series> },
}

struct Variable { id: Id, title: String, role: VariableRole }
enum VariableRole { Continuous, Categorical, Label }
struct NamedColumn { id: Id, title: String }
struct XColumn { id: Id, title: String, scale: XScale }
enum XScale { Number, Date, Elapsed }
struct Series { id: Id, title: String, values: ValueLayout }

// Tag key "mode"
enum ValueLayout {
    Single,
    Replicates { count: u16 },
    MeanSdN,
    MeanSemN,
    MeanUpperLower,
}
```

## TypeScript representation

```ts
type Id = string

interface ProjectDocument {
  formatVersion: 1
  projectId: Id
  title: string
  revision: string
  nodes: readonly DAGNode[]
}

interface DAGNode {
  id: Id
  title: string
  inputs: readonly Input[]
  payload: Payload
}

interface Input {
  slot: string
  source: Id
  output: readonly string[]
}

type Payload =
  | { kind: "data"; table: DataTable }
  | { kind: "info"; definition: Id }
  | { kind: "analysis"; definition: Id }
  | { kind: "result"; tab: Id }
  | { kind: "graph"; definition: Id }
  | { kind: "layout"; definition: Id }

interface DataTable {
  storageId: Id
  rowCount: number
  schema: TableSchema
}

type TableSchema =
  | { kind: "multipleVariables"; columns: readonly Variable[] }
  | { kind: "xy"; x: XColumn; y: readonly Series[] }
  | { kind: "column"; columns: readonly NamedColumn[] }
  | { kind: "grouped"; rowFactor: NamedColumn; groups: readonly Series[] }
  | { kind: "contingency" | "partsOfWhole"; rowFactor: NamedColumn; groups: readonly Series[] }
  | { kind: "survival"; x: XColumn & { scale: "elapsed" }; y: readonly Series[] }

interface Variable extends NamedColumn { role: "continuous" | "categorical" | "label" }
interface NamedColumn { id: Id; title: string }
interface XColumn extends NamedColumn { scale: XScale }
type XScale = "number" | "date" | "elapsed"
interface Series extends NamedColumn { values: ValueLayout }

type ValueLayout =
  | { mode: "single" }
  | { mode: "replicates"; count: number }
  | { mode: "meanSdN" }
  | { mode: "meanSemN" }
  | { mode: "meanUpperLower" }
```

## Graph rules

- IDs are immutable, nonempty opaque strings. Use unique node IDs within a project, column and row IDs within a table and tab IDs within an analysis. Titles may repeat. Never derive references from a display title, row position or file path.
- `revision` is an unsigned 64-bit counter encoded as a canonical decimal string to preserve precision across the bridge. Compare numerically. `nodes` gives display order within each family. Hide analysis nodes from the five Navigator families and show their read-only result tabs under Results.
- Each input declares one directed edge from `source` to the owning node. Slots are unique per consumer. An empty output path means the whole source. A path such as `["scalars","control","mean"]` selects a typed value from a result. Resolve path segments exactly. Never interpret them as expressions.
- A definition ID selects a versioned record in the project's definition registry. Records hold notes, analysis options, graph styles or layout geometry and refer to external inputs by slot. All dependencies, including constants, must appear in `inputs`. Never infer hidden edges by parsing text.
- A raw table has no inputs. An analysis accepts compatible table or result inputs and typed scalar parameters. A result has exactly one analysis parent in slot `analysis` and names one of its tabs. A graph may consume tables, result tabs and constants. A layout consumes graphs and annotations. Info constants can feed typed slots. Validate compatibility against the versioned operation or renderer registry.
- Validate references, output types and acyclicity before committing an edit or accepting a loaded document. For a proposed edge A → B, reject A = B or any path B → A. Test the complete staged set for batch edits. Return the offending path. Reject removal of a referenced source until its dependents are explicitly rewired or removed in the same transaction.

## Table rules

| Schema | Logical columns | Allowed physical values |
| --- | --- | --- |
| XY | Exactly one X, then one or more Y series | X uses finite Float64, Date32 calendar days or elapsed seconds as Float64. Y supports single, replicates and the three summary modes. |
| Column | One or more independent numeric groups | One nullable Float64 per group. Unequal lengths use missing cells. No replicate subcolumns. |
| Grouped | One UTF-8 row factor and one or more numeric groups | Single, replicates or mean/SD/N. The row label is separate from row identity. |
| Multiple Variables | One row per case. Columns have stable IDs, distinct titles and explicit roles. | Continuous values use finite Float64. Labels and categories use UTF-8. Categories support exclusion. Labels identify cases and cannot be excluded. |
| Contingency | One UTF-8 row factor and two or more outcome columns | Single whole counts from 0 to 2,147,483,647. Every active row must be complete and included for testing. |
| Survival | One elapsed X and at least one group | Finite nonnegative time and a single status per group. 1 means event, 0 means right censoring. Use the same time unit throughout the table and specify it in the X header. |
| Parts of whole | One UTF-8 row factor and one value column | Single nonnegative amounts in consistent units. Zero contributes a part with zero share. |

**Phase 1 editing scope** covers raw values, single and replicate layouts. Reserve summary layouts for later support. Reject unsupported modes at creation and load with a clear version or capability error. Never reinterpret summaries as observations. Version 0.4.0 adds three validated variants. Version 0.4.1 adds Multiple Variables with selectable scatter axes stored by ID in `variableAxes`. Nested remains open for Phase 4.

- Proposed capacity is 2,048 logical data columns per table with a separate X or row factor, and 1–512 replicates per series. Treat the two limits and the 16M+ populated-cell workload as separate benchmark dimensions. Validate integers and range-check dimensions before allocation. The row count fits a Rust `u32`.
- A cell address is the table node ID, stable row ID, logical column ID and subcolumn key. Use `value` for single fields, `r0` through `r511` for replicate slots and named summary fields in the declared order. Reordering headers preserves the mapping. Changing replicate counts requires explicit handling of any populated slots that would be lost.
- An empty field is null. A zero is data. Exclusion is a separate Boolean flag on a present measurement. Toggling it preserves the value. Clearing a cell clears the flag. Changing a present value preserves the flag. Undo restores both. Statistical adapters must define their missingness, exclusion and pairing rules before dispatch.
- Use ISO calendar dates and decimal elapsed seconds at the clipboard boundary. Reject invalid dates and non-finite numeric input. Summary fields must be complete or entirely missing, with positive integer N, nonnegative SD/SEM and ordered bounds enclosing the mean.
- `storageId` selects the current table storage within the project. It is never a user-supplied path. The row index length must equal `rowCount`. A snapshot pins the current storage version. Saving later materializes the index, field mapping and exclusion flags alongside raw data.

## Phase 5 archive mapping

The proposed Graphy ZIP stores the manifest and edge lists in `document.json`, data and metadata in `data/*.csv` and `data/*.meta.json`, and definitions under `info/`, `analyses/`, `graphs/` and `layouts/`. Result tabs reference the analysis cache by tab ID. A reader must validate archive paths, size limits, IDs, schema versions and references before opening a session. Treat compatibility with third-party `.prism` projects as unverified until demonstrated with interchange fixtures.

See the [example project](review.md) for a concrete graph and the [worker protocol](worker.md) for snapshot transfer.

## Live calculated columns

A Multiple Variables column may carry a tagged `formula` object. All referenced columns and outputs must be continuous and belong to this table. References use stable column IDs. A topological sort rejects cycles before publication. Sheet-level dependencies keep using the existing project DAG.

- `setFormula` takes the table ID, a title for a new column or a calculated column ID for replacement, and the formula object. Rename through the existing header command. `removeFormula` refuses to remove any column used by a formula, analysis or scatter axis.
- Each operation has a `source`. Binary operations also use `other` and preserve operand order. The threshold returns `below` if the input is strictly less than `cutoff`, and `otherwise` at or above the cutoff.
- Normalize maps the included minimum and maximum to 0 and 100. Standardize uses the included mean and sample SD. Excluded values are evaluated against that same scale, retain their exclusion and can fall outside 0–100. The engine revisits affected rows for arithmetic and the populated table for a changed aggregate or its descendants.
- Missing operands produce blanks. Division by zero, nonpositive logs, unusable scales and arithmetic overflow display `#DIV/0!`, `#DOMAIN!`, `#SCALE!` and `#NUM!` respectively. These annotations never enter storage, TSV or statistics. Downstream formulas see missing values. A valid output inherits exclusions from either operand.
- In memory, derived cells use immutable numeric Arrow blocks alongside the measurements. The v3 project envelope stores definitions and raw cells only, rejects supplied values for calculated columns and rebuilds the derived blocks during open. Projects without calculations still save as v2. The inner document format stays at 1. Save excludes pending or stale analysis caches so reopen schedules fresh work.
