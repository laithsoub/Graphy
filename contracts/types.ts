// Shared TypeScript contract declarations aligned with crates/document and docs/architecture/{model,worker}.md.

export type Id = string;

export type NamedColumn = { id: Id; title: string };
export type XScale = "number" | "date" | "elapsed";
export type XColumn = NamedColumn & { scale: XScale };
export type ValueLayout =
  | { mode: "single" }
  | { mode: "replicates"; count: number };

export type Series = NamedColumn & { values: ValueLayout };

export type TableSchema =
  | { kind: "xy"; x: XColumn; y: Series[] }
  | { kind: "column"; columns: NamedColumn[] }
  | { kind: "grouped"; rowFactor: NamedColumn; groups: Series[] };

export type DataTable = {
  storageId: Id;
  rowCount: number;
  schema: TableSchema;
};

export type Input = {
  slot: string;
  source: Id;
  output: string[];
};

export type Payload =
  | { kind: "data"; table: DataTable }
  | { kind: "info"; definition: Id }
  | { kind: "analysis"; definition: Id }
  | { kind: "result"; tab: Id }
  | { kind: "graph"; definition: Id }
  | { kind: "layout"; definition: Id };

export type DAGNode = {
  id: Id;
  title: string;
  inputs: Input[];
  payload: Payload;
};

export type ProjectDocument = {
  formatVersion: 1;
  projectId: Id;
  title: string;
  revision: string;
  nodes: DAGNode[];
};

export type ResultTabSpec = {
  id: Id;
  title: string;
};

export type AnalysisDefinition = {
  id: Id;
  operation: string;
  operationVersion: number;
  configVersion: number;
  options: Record<string, unknown>;
  tabs: ResultTabSpec[];
};

export type AnalysisWarning = {
  code: string;
  message: string;
  column?: string;
  field?: string;
};

export type AnalysisError = {
  code: number;
  message: string;
  data?: unknown;
};

export type TableColumnType = "string" | "float64" | "int64" | "boolean";

export type ResultTableColumn = {
  key: string;
  title: string;
  type: TableColumnType;
};

export type ResultTable = {
  id: Id;
  title: string;
  columns: ResultTableColumn[];
  rows: (string | number | boolean | null)[][];
};

export type ResultTabData = {
  id: Id;
  title: string;
  scalars: Record<string, unknown>;
  tables: ResultTable[];
  attachment?: string;
};

export type Provenance = {
  operation: string;
  operationVersion: number;
  options: Record<string, unknown>;
  inputFingerprint: string;
  workerBuildId: string;
  pythonVersion: string;
  packages: Record<string, string>;
  seed?: number;
};

export type AnalysisCache = {
  tabs: ResultTabData[];
  warnings: AnalysisWarning[];
  provenance: Provenance;
  inputVersions: Record<string, string>;
  configVersion: number;
};

export type NodeStatus = "clean" | "dirty" | "running" | "failed" | "blocked";

export type NodeRuntimeState = {
  status: NodeStatus;
  generation: number;
  stale: boolean;
  progress?: number;
  error?: AnalysisError;
};
