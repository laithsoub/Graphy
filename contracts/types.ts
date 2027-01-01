// Shared TypeScript contract declarations aligned with crates/document and docs/architecture/{model,worker}.md.

export type Id = string;

export type NamedColumn = { id: Id; title: string };
export type XScale = "number" | "date" | "elapsed";
export type XColumn = NamedColumn & { scale: XScale };
export type ValueLayout =
  | { mode: "single" }
  | { mode: "replicates"; count: number }
  | { mode: "meanSdN" }
  | { mode: "meanSemN" }
  | { mode: "meanUpperLower" };

export type Series = NamedColumn & { values: ValueLayout };

export type FilterRuleSpec = { column: number; op: string; value: string };

export type TableDerivation =
  | {
      kind: "transform";
      transformKind: string;
      target: string;
      customFormula?: string;
      baselineValue?: number;
      infoId?: Id;
    }
  | { kind: "transformConcentrations"; fromUnit: string; toUnit: string }
  | {
      kind: "normalize";
      scale: string;
      zeroMode: string;
      hundredMode: string;
      zeroValue?: number;
      hundredValue?: number;
      zeroConstant?: string;
      hundredConstant?: string;
      infoId?: Id;
    }
  | { kind: "pruneRows"; step: number; mode: string }
  | { kind: "transpose" }
  | { kind: "fractionOfTotal"; basis: string; percent: boolean }
  | { kind: "rowStatistics"; metric: string }
  | { kind: "filter"; matchAll: boolean; rules: FilterRuleSpec[] };

export type Formula =
  | { kind: "sum" | "difference" | "ratio" | "product"; source: Id; other: Id }
  | { kind: "log10" | "ln" | "normalize" | "standardize"; source: Id }
  | { kind: "threshold"; source: Id; cutoff: number; below: number; otherwise: number };

export type Variable = NamedColumn & {
  formula?: Formula;
  role: "continuous" | "categorical" | "label";
};

export type TableSchema =
  | { kind: "multipleVariables"; columns: Variable[] }
  | { kind: "survival"; x: XColumn & { scale: "elapsed" }; y: Series[] }
  | {
      kind: "contingency" | "partsOfWhole";
      rowFactor: NamedColumn;
      groups: Series[];
    }
  | { kind: "xy"; x: XColumn; y: Series[] }
  | { kind: "column"; columns: NamedColumn[] }
  | { kind: "grouped"; rowFactor: NamedColumn; groups: Series[] }
  | { kind: "nested"; groups: Series[] };

export type DataTable = {
  storageId: Id;
  rowCount: number;
  schema: TableSchema;
  derivation?: TableDerivation;
};

export type Input = {
  slot: string;
  source: Id;
  output: string[];
};

export type Panel = {graph:Id; page:number; x:number; y:number; width:number; height:number; label:string};
export type Layout = {kind:"layout";width:number;height:number;pages:number;panels:Panel[];caption:string;info?:Id|null};
export type Info = {kind:"info";notes:string;constants:Record<string,string>};
export type Payload =
  | { kind: "data"; table: DataTable }
  | Info
  | { kind: "analysis"; definition: Id }
  | { kind: "result"; tab: Id }
  | { kind: "graph"; definition: Id }
  | Layout;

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

export type DrawingKind = "text" | "line" | "arrow" | "rectangle" | "ellipse" | "bracket";
export type Drawing = {
  id: string;
  kind: DrawingKind;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  text: string;
  color: string;
  fill?: string;
  widthPt: number;
  sizePt: number;
  bold: boolean;
  italic: boolean;
  dashed: boolean;
};
export type PlotType = "scatter" | "bar" | "box" | "violin" | "bubble" | "pie" | "stackedBar" | "donut" | "area" | "beforeAfter" | "heatMap" | "forest";
export type ErrorBarMode = "none" | "sd" | "sem" | "ci95" | "range";
export type AxisScale = "linear" | "log10" | "log2";
export type MarkerShape = "circle" | "square" | "triangle" | "diamond";

export type AxisBreak = {
  start: number;
  end: number;
  gapPt: number;
};

export type AxisSpec = {
  title: string;
  scale: AxisScale;
  min?: number | null;
  max?: number | null;
  breaks: AxisBreak[];
  showGrid: boolean;
};

export type SeriesStyle = {
  color: string;
  shape: MarkerShape;
  sizePt: number;
  lineWidthPt: number;
  fillOpacity: number;
  showLine: boolean;
  rightAxis?: boolean;
};

export type ScalarHookSpec = {
  id: Id;
  slot: string;
  labelPrefix: string;
  precision: number;
  xFrac: number;
  yFrac: number;
};

export type SignificanceBracketSpec = {
  id: Id;
  groupA: number;
  groupB: number;
  label: string;
  yOffsetPt: number;
  resultSlot?: string | null;
  seriesA?: string | null;
  seriesB?: string | null;
  comparisonKey?: string | null;
};

/** A straight line across the plot at one value of an axis. */
export type Guide = {
  id: string;
  axis: "x" | "y";
  value: number;
  label: string;
  color: string;
  dashed: boolean;
};

export type GraphDefinition = {
  id: Id;
  configVersion: number;
  plotType: PlotType;
  variableAxes?: [string, string];
  errorBars: ErrorBarMode;
  showPoints: boolean;
  showCurve: boolean;
  widthPt: number;
  heightPt: number;
  title: string;
  showLegend: boolean;
  fontFamily: string;
  fontSizePt: number;
  xAxis: AxisSpec;
  yAxis: AxisSpec;
  rightAxis?: AxisSpec | null;
  seriesStyles: Record<string, SeriesStyle>;
  scalarHooks: ScalarHookSpec[];
  brackets: SignificanceBracketSpec[];
  pValueLabels?: boolean;
  drawings?: Drawing[];
  /** Reference lines added by hand. */
  guides?: Guide[];
  /** False hides the reference lines that come with a graph of a result. */
  showGuides?: boolean;
  /** How many points carry their name, the most extreme first. */
  pointLabels?: number;
  /** Which view of a result is drawn. Absent for the first one. */
  resultView?: string;
};
