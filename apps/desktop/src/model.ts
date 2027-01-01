import type {
  AnalysisCache,
  AnalysisDefinition,
  AnalysisError,
  AnalysisWarning,
  AxisBreak,
  AxisScale,
  AxisSpec,
  DAGNode,
  DataTable,
  ErrorBarMode,
  FilterRuleSpec,
  GraphDefinition,
  Input,
  MarkerShape,
  NamedColumn,
  NodeRuntimeState,
  NodeStatus,
  Payload,
  PlotType,
  ProjectDocument,
  Provenance,
  ResultTabData,
  ResultTabSpec,
  ResultTable,
  ResultTableColumn,
  ScalarHookSpec,
  Series,
  SeriesStyle,
  SignificanceBracketSpec,
  Drawing,
  Guide,
  DrawingKind,
  TableDerivation,
  TableSchema,
  ValueLayout,
  XScale,
} from "../../../contracts/types";

export type {
  AnalysisCache,
  AnalysisDefinition,
  AnalysisError,
  AnalysisWarning,
  AxisBreak,
  AxisScale,
  AxisSpec,
  DAGNode,
  DataTable,
  ErrorBarMode,
  FilterRuleSpec,
  GraphDefinition,
  Input,
  MarkerShape,
  NamedColumn as Named,
  NodeRuntimeState,
  NodeStatus,
  Payload,
  PlotType,
  ProjectDocument,
  Provenance,
  ResultTabData,
  ResultTabSpec,
  ResultTable,
  ResultTableColumn,
  ScalarHookSpec,
  Series,
  SeriesStyle,
  SignificanceBracketSpec,
  Drawing,
  Guide,
  DrawingKind,
  TableDerivation,
  TableSchema as Schema,
  ValueLayout,
  XScale as Scale,
};

export type DataNode = DAGNode & {
  payload: { kind: "data"; table: DataTable };
};
export type AnalysisNode = DAGNode & {
  payload: { kind: "analysis"; definition: string };
};
export type ResultNode = DAGNode & {
  payload: { kind: "result"; tab: string };
};
export type GraphNode = DAGNode & {
  payload: { kind: "graph"; definition: string };
};

export function isDataNode(n: DAGNode): n is DataNode {
  return n.payload.kind === "data";
}
export function isDerivedDataNode(n: DAGNode): boolean {
  return n.payload.kind === "data" && Boolean(n.payload.table.derivation);
}
export function isAnalysisNode(n: DAGNode): n is AnalysisNode {
  return n.payload.kind === "analysis";
}
export function isResultNode(n: DAGNode): n is ResultNode {
  return n.payload.kind === "result";
}
export function isGraphNode(n: DAGNode): n is GraphNode {
  return n.payload.kind === "graph";
}

export type Session = {
  session?: string;
  document: ProjectDocument;
  definitions?: Record<string, AnalysisDefinition>;
  graphDefinitions?: Record<string, GraphDefinition>;
  nodeStates?: Record<string, NodeRuntimeState>;
  canUndo: boolean;
  canRedo: boolean;
  affected: string[];
};

export type GraphPoint = {
  row: number;
  col: number;
  rowId: string;
  x: number;
  y: number;
  excluded: boolean;
  categoryIndex: number;
  replicateIndex: number;
  label: string;
};

export type GroupSummary = {
  n: number;
  mean: number;
  sd: number;
  sem: number;
  ci95: number;
  errorLow?: number | null;
  errorHigh?: number | null;
  min: number;
  q25: number;
  median: number;
  q75: number;
  max: number;
  whiskerLow: number;
  whiskerHigh: number;
  kde: [number, number][];
};

export type GraphGroupEntry = {
  categoryIndex: number;
  x: number;
  label: string;
  summary: GroupSummary | null;
};

export type GraphSeriesData = {
  id: string;
  title: string;
  points: GraphPoint[];
  groups: GraphGroupEntry[];
};

export type GraphCurvePoint = {
  x: number;
  y: number;
  ciLower?: number | null;
  ciUpper?: number | null;
};

export type GraphCurveData = {
  resultNodeId: string;
  seriesTitle: string;
  status: NodeStatus;
  stale: boolean;
  dashed?: boolean;
  points: GraphCurvePoint[];
};

export type ResolvedScalarHook = {
  id: string;
  slot: string;
  labelPrefix: string;
  xFrac: number;
  yFrac: number;
  status: string;
  stale: boolean;
  formattedValue: string;
  rawValue: unknown;
  sourceTitle: string;
  sourceId?: string;
  path: string[];
};

export type ResolvedSignificanceBracket = {
  id: string;
  groupA: number;
  groupB: number;
  seriesA?: string | null;
  seriesB?: string | null;
  label: string;
  pValue?: number | null;
  yOffsetPt: number;
  resultSlot?: string | null;
  comparisonKey?: string | null;
  stale: boolean;
  status: string;
};

export type AvailableResultComparison = {
  key: string;
  label: string;
  stars: string;
  pValue?: number | null;
  groupA?: string | null;
  groupB?: string | null;
  /** Table row and data set of each side, for tables with several data sets in a row. */
  rowA?: number | null;
  rowB?: number | null;
  dataSetA?: string | null;
  dataSetB?: string | null;
};

export type AvailableResultEntry = {
  id: string;
  title: string;
  tab: string;
  operation: string;
  sourceId?: string | null;
  status: NodeStatus;
  stale: boolean;
  scalarPaths: { path: string[]; preview: string }[];
  comparisons: AvailableResultComparison[];
};

export type GraphDataPayload = {
  graphId: string;
  title: string;
  status: NodeStatus;
  definition: GraphDefinition;
  inputs: Input[];
  sourceId: string;
  sourceTitle: string;
  /** "result" where the graph draws the numbers of an analysis. */
  schemaKind: GraphKind;
  /** The figure a result makes, such as "Volcano plot", and other ways to look at it. */
  figure?: string;
  views?: { id: string; title: string }[];
  guides?: Omit<Guide, "id">[];
  binWidth?: number | null;
  /** Why there is nothing to draw yet. */
  notice?: string;
  variables?: NamedColumn[];
  xScaleKind?: XScale | null;
  categories: string[];
  /** Table row behind each category. Empty where data sets are the categories. */
  categoryRows?: number[];
  series: GraphSeriesData[];
  curves: GraphCurveData[];
  resolvedHooks: ResolvedScalarHook[];
  resolvedBrackets: ResolvedSignificanceBracket[];
  availableResults: AvailableResultEntry[];
};

export type ResultQuery = {
  analysisId: string;
  analysisTitle: string;
  sourceId: string | null;
  tab: string | null;
  definition: AnalysisDefinition;
  status: NodeStatus;
  stale: boolean;
  progress: number | null;
  error: AnalysisError | null;
  cache: AnalysisCache | null;
};

export type Point = { r: number; c: number };
export type Rect = Point & { h: number; w: number };
export type Cell = [string, boolean];
export type Band = NamedColumn & {
  start: number;
  count: number;
  index: number;
  layout?: ValueLayout;
};
export type Kind = TableSchema["kind"];
export type GraphKind = Kind | "result";
export const kinds = {
  xy: "XY",
  column: "Column",
  grouped: "Grouped",
  nested: "Nested",
  contingency: "Contingency",
  survival: "Survival",
  partsOfWhole: "Parts of whole",
  multipleVariables: "Multiple Variables",
};

export type AnalysisCatalogItem = {
  operation: string;
  version: number;
  schema: Kind;
  title: string;
  /** When to use it, in one plain sentence. */
  summary: string;
  /** Shown first. The rest sit behind “Show all”. */
  common: boolean;
};

const item = (
  operation: string,
  schema: Kind,
  title: string,
  summary: string,
  common = false,
): AnalysisCatalogItem => ({ operation, version: 1, schema, title, summary, common });

export const ANALYSIS_CATALOG: readonly AnalysisCatalogItem[] = [
  item(
    "variables.correlation",
    "multipleVariables",
    "Correlation matrix",
    "See which variables rise and fall together.",
    true,
  ),
  item(
    "variables.pca",
    "multipleVariables",
    "Principal component analysis",
    "Summarise many variables with a few components.",
    true,
  ),
  item(
    "variables.linear",
    "multipleVariables",
    "Multiple linear regression",
    "Predict a measurement from several variables.",
    true,
  ),
  item(
    "variables.logistic",
    "multipleVariables",
    "Binary logistic regression",
    "Predict a yes/no outcome from several variables.",
    true,
  ),
  item(
    "variables.poisson",
    "multipleVariables",
    "Poisson regression",
    "Predict a count from several variables.",
  ),
  item(
    "variables.cox",
    "multipleVariables",
    "Cox proportional hazards",
    "Relate survival time to several variables.",
  ),
  item(
    "variables.parallel",
    "multipleVariables",
    "PCA parallel analysis",
    "Find how many principal components to keep.",
  ),
  item(
    "variables.hierarchical",
    "multipleVariables",
    "Hierarchical clustering",
    "Group similar rows into a tree.",
  ),
  item(
    "variables.kmeans",
    "multipleVariables",
    "K-means clustering",
    "Split rows into a set number of groups.",
  ),
  item(
    "variables.factorial",
    "multipleVariables",
    "Three-way and multifactor ANOVA",
    "Test 2 to 6 factors and their interactions.",
  ),
  item(
    "nested.analyze",
    "nested",
    "Nested t test / one-way ANOVA",
    "Compare groups when each has several subgroups of repeats.",
    true,
  ),
  item(
    "contingency.independence",
    "contingency",
    "Contingency analysis",
    "Chi-square and Fisher's tests, relative risk and odds ratio. Put the exposed or test-positive group in the first row and the outcome in the first column.",
    true,
  ),
  item(
    "survival.kaplan_meier",
    "survival",
    "Kaplan–Meier survival",
    "Survival curves, median survival and log-rank test. Enter 1 for an event and 0 for censored.",
    true,
  ),
  item(
    "partsOfWhole.shares",
    "partsOfWhole",
    "Parts of whole",
    "Turn values into fractions and percentages.",
    true,
  ),
  item(
    "column.describe",
    "column",
    "Descriptive statistics",
    "Mean, SD, SEM, median, quartiles and more for each column.",
    true,
  ),
  item(
    "column.ttest",
    "column",
    "t tests & nonparametric",
    "Compare two groups, or one group with a known value.",
    true,
  ),
  item(
    "column.one_way_anova",
    "column",
    "One-way ANOVA",
    "Compare three or more groups, matched or not, with multiple comparisons.",
    true,
  ),
  item(
    "column.normality",
    "column",
    "Normality & lognormality",
    "Check whether values follow a bell-shaped distribution.",
    true,
  ),
  item(
    "column.rout",
    "column",
    "Identify outliers",
    "Find values too far from the rest to be chance.",
    true,
  ),
  item(
    "column.roc",
    "column",
    "ROC curve",
    "See how well a measurement separates patients from controls.",
  ),
  item(
    "grouped.two_way_anova",
    "grouped",
    "Two-way ANOVA / mixed model",
    "Test two factors and their interaction, matched or not.",
    true,
  ),
  item(
    "xy.linear_regression",
    "xy",
    "Simple linear regression",
    "Fit a straight line and test whether its slope is zero.",
    true,
  ),
  item(
    "xy.nonlinear_regression",
    "xy",
    "Nonlinear regression",
    "Fit a curve such as dose-response, enzyme kinetics, decay or your own equation.",
    true,
  ),
  item(
    "xy.interpolate",
    "xy",
    "Interpolate unknowns",
    "Read X from a standard curve. Enter the standards, then rows with Y and a blank X.",
    true,
  ),
  item(
    "xy.correlation",
    "xy",
    "Correlation",
    "Test whether X and Y rise and fall together.",
    true,
  ),
  item(
    "xy.compare_models",
    "xy",
    "Compare models (F test & AICc)",
    "Find which equation fits better, or whether curves differ.",
    true,
  ),
  item(
    "xy.area_under_curve",
    "xy",
    "Area under curve (AUC)",
    "Measure the area above a baseline and list the peaks.",
    true,
  ),
  item(
    "column.frequency",
    "column",
    "Frequency distribution",
    "Count how many values fall in each range.",
  ),
  item(
    "column.qq",
    "column",
    "Normal Q–Q plot",
    "Compare values with a normal distribution by eye.",
  ),
  item(
    "column.goodness",
    "column",
    "Observed vs. expected",
    "Test whether counts match what you expected.",
  ),
  item(
    "column.stack",
    "column",
    "Stack of P values",
    "Correct a list of P values for multiple testing.",
  ),
  item(
    "xy.calculus",
    "xy",
    "Smooth, differentiate and integrate",
    "Smooth a curve and find its slope and running area.",
  ),
  item(
    "xy.smoother",
    "xy",
    "LOWESS and spline curves",
    "Draw a smooth trend through the points without choosing an equation.",
  ),
  item(
    "xy.deming",
    "xy",
    "Deming regression",
    "Fit a line when X is measured with error too, as when comparing two methods.",
  ),
  item(
    "xy.logistic",
    "xy",
    "Simple logistic regression",
    "Predict a yes/no outcome from X. Enter Y as 1 or 0.",
  ),
  item(
    "column.ratio",
    "column",
    "Ratio paired t test",
    "Compare matched pairs by their ratio.",
  ),
  item(
    "column.agreement",
    "column",
    "Bland–Altman plot",
    "Check how well two methods agree.",
  ),
  item(
    "column.ks",
    "column",
    "Two-sample Kolmogorov–Smirnov",
    "Compare the shape of two distributions.",
  ),
  item(
    "column.friedman",
    "column",
    "Friedman test",
    "Compare matched columns by rank. Also under One-way ANOVA, with comparisons.",
  ),
  item(
    "column.pairwise",
    "column",
    "Pairwise comparisons",
    "Compare every pair of groups with unequal spread. Also under One-way ANOVA.",
  ),
  item(
    "grouped.screen",
    "grouped",
    "Multiple t tests (one per row)",
    "Compare two groups in every row and correct for testing many rows.",
    true,
  ),
  item(
    "contingency.trend",
    "contingency",
    "Chi-square for trend",
    "Test for a steady trend across ordered rows. Needs two outcome columns.",
  ),
  item(
    "contingency.mcnemar",
    "contingency",
    "McNemar's test",
    "Compare paired yes/no results in a 2 × 2 table.",
  ),
  item(
    "survival.comparison",
    "survival",
    "Survival trend and risk sets",
    "Test for a trend across ordered groups and list numbers at risk.",
  ),
  item(
    "column.power",
    "column",
    "Sample size and power",
    "Plan how many subjects a t test needs. Ignores the table's values.",
  ),
  item(
    "column.monte_carlo",
    "column",
    "Monte Carlo simulation",
    "Simulate many t tests to see how often they succeed. Ignores the table's values.",
  ),
  item(
    "contingency.simulate",
    "contingency",
    "Simulate 2 × 2 table",
    "Generate random counts for two groups. Ignores the table's values.",
  ),
];

/** Column analyses that also accept the data sets of XY and Grouped tables. */
const BY_DATA_SET = new Set(
  "agreement describe frequency friedman ks normality one_way_anova pairwise qq ratio rout ttest"
    .split(" ")
    .map((name) => "column." + name),
);
export const analysesFor = (kind: Kind) => [
  ...ANALYSIS_CATALOG.filter((a) => a.schema === kind),
  ...(kind === "xy" || kind === "column"
    ? ANALYSIS_CATALOG.filter((a) => a.operation === "grouped.two_way_anova").map((a) => ({ ...a, common: false }))
    : []),
  ...(kind === "xy" || kind === "grouped"
    ? ANALYSIS_CATALOG.filter((a) => BY_DATA_SET.has(a.operation)).map((a) => ({ ...a, common: false }))
    : []),
];

export type ValueModeOption =
  "replicates" | "meanSdN" | "meanSemN" | "meanUpperLower";

export function subcolumnLabel(
  band: Band,
  subIndex: number,
  schemaKind?: Kind,
): string {
  const mode = band.layout?.mode;
  if (mode === "meanSdN")
    return ["Mean", "SD", "N"][subIndex] ?? `${subIndex + 1}`;
  if (mode === "meanSemN")
    return ["Mean", "SEM", "N"][subIndex] ?? `${subIndex + 1}`;
  if (mode === "meanUpperLower")
    return ["Mean", "+Err", "-Err"][subIndex] ?? `${subIndex + 1}`;
  return `${schemaKind === "nested" ? "Sub" : "R"}${subIndex + 1}`;
}

export function bands(s: TableSchema): Band[] {
  const noLeadingCol = "columns" in s || s.kind === "nested";
  const series =
    "columns" in s
      ? s.columns
      : s.kind === "nested"
        ? s.groups
        : "x" in s
          ? [s.x, ...s.y]
          : [s.rowFactor, ...s.groups];
  let offset = 0;
  return series.map((item, i) => {
    const values = (item as Series).values;
    const count =
      values?.mode === "replicates"
        ? values.count
        : values?.mode === "meanSdN" ||
            values?.mode === "meanSemN" ||
            values?.mode === "meanUpperLower"
          ? 3
          : 1;
    const b: Band = {
      id: item.id,
      title: item.title,
      start: offset,
      count,
      index: i - (noLeadingCol ? 0 : 1),
      ...(values ? { layout: values } : {}),
    };
    offset += count;
    return b;
  });
}

export function letters(c: number): string {
  return (
    (c >= 26 ? letters(Math.floor(c / 26) - 1) : "") +
    String.fromCharCode(65 + (c % 26))
  );
}

export function schema(
  kind: Kind,
  count: number,
  reps: number,
  scale: XScale,
  names?: string[],
  valueMode: ValueModeOption = "replicates",
): TableSchema {
  if (kind === "partsOfWhole") count = 1;
  if (kind === "contingency" || kind === "survival" || kind === "partsOfWhole")
    reps = 1;
  if (kind === "nested" && reps < 2) reps = 3;
  const cols = Array.from({ length: count }, (_, i) => ({
    id: "c" + i,
    title:
      names?.[i] ??
      (kind === "partsOfWhole"
        ? "Value"
        : kind === "contingency"
          ? "Outcome " + letters(i)
          : "Group " + letters(i)),
  }));
  if (kind === "multipleVariables")
    return {
      kind,
      columns: cols.map((c, i) => ({
        ...c,
        title: names?.[i] ?? "Variable " + letters(i),
        role: "continuous" as const,
      })),
    };
  if (kind === "column") return { kind, columns: cols };
  const useSummary =
    (kind === "xy" || kind === "grouped") && valueMode !== "replicates";
  const valuesLayout: ValueLayout = useSummary
    ? { mode: valueMode }
    : reps === 1
      ? { mode: "single" }
      : { mode: "replicates", count: reps };
  const groups: Series[] = cols.map((s) => ({
    ...s,
    values: valuesLayout,
  }));
  if (kind === "nested") return { kind, groups };
  if (kind === "survival")
    return {
      kind,
      x: { id: "x", title: "Elapsed time", scale: "elapsed" },
      y: groups,
    };
  if (kind === "partsOfWhole" || kind === "contingency")
    return {
      kind,
      rowFactor: {
        id: "row",
        title: kind === "partsOfWhole" ? "Part" : "Group",
      },
      groups,
    };
  return kind === "grouped"
    ? { kind, rowFactor: { id: "row", title: "Row title" }, groups }
    : {
        kind,
        x: {
          id: "x",
          scale,
          title:
            scale === "date" ? "Date" : scale === "elapsed" ? "Time (s)" : "X",
        },
        y: groups,
      };
}

export function sample() {
  const xy = schema("xy", 3, 3, "number", [
    "Compound A",
    "Compound B",
    "Vehicle",
  ]);
  if (xy.kind === "xy") xy.x.title = "Dose (µM)";
  const grouped = schema("grouped", 2, 3, "number", ["Untreated", "Treated"]);
  if (grouped.kind === "grouped") grouped.rowFactor.title = "Time point";
  const spec: [string, TableSchema, string][] = [
    [
      "Dose response",
      xy,
      `0 3.2 4.1 3.8 2.8 3.1 4.2 3.1 3.9 3.6
0.01 4.6 5.2 4.8 3.8 4.5 4.1 3.9 3.2 4
0.03 7.3 8.1 7.9 6.4 5.9 6.8 3.2 4.4 3.8
0.1 14.5 16.2 15.1 8.3 9.5 8.9 4.2 3.9 4.5
0.3 28.1 26.4 29.3 14.6 15.3 16.1 4.6 4.1 4.8
1 48.6 51.2 49.7 25.8 27.1 26.4 5.1 4.7 4.3
3 69.2 72.4 70.8 39.5 41.3 40.2 4.6 5.3 4.9
10 86.4 84.2 87.6 54.3 57.1 56.4 4.2 4.9 5.6
30 93.8 92.1 94.2 66.8 64.5 65.9 4.7 5.1 4.3
100 97.4 95.8 96.2 72.4 73.1 71.8 5.2 4.9 5.6`,
    ],
    [
      "Cell viability",
      schema("column", 4, 1, "number", [
        "Control",
        "Low dose",
        "Mid dose",
        "High dose",
      ]),
      `98 92 75 54
97 90 77 51
99 88 74 53
96 93 73 49
98 91 79 52
97 92 76 50`,
    ],
    [
      "Time course",
      grouped,
      `Baseline 12 13 11 12 11 14
2h 15 13 14 29 30 27
6h 18 19 16 47 45 42
12h 22 17 20 69 70 68
24h 21 24 22 80 82 78`,
    ],
  ];
  const cells: Record<string, [number, number, string, boolean][]> = {};
  const nodes = spec.map(([title, schema, tsv], i) => {
    const id = "demo" + i;
    cells[id] = tsv
      .split("\n")
      .flatMap((line, r) =>
        line
          .split(" ")
          .map((v, c): [number, number, string, boolean] => [r, c, v, false]),
      );
    return {
      id,
      title,
      inputs: [],
      payload: { kind: "data", table: { schema, storageId: id, rowCount: 32 } },
    };
  });
  return JSON.stringify({
    document: {
      projectId: "demo",
      revision: "0",
      formatVersion: 1,
      title: "Inhibition study",
      nodes,
    },
    cells,
  });
}
