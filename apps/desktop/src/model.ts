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
};

export type AvailableResultEntry = {
  id: string;
  title: string;
  tab: string;
  operation: string;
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
  schemaKind: Kind;
  variables?: NamedColumn[];
  xScaleKind?: XScale | null;
  categories: string[];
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
  summary: string;
  defaultOptions: Record<string, unknown>;
};

export const ANALYSIS_CATALOG: readonly AnalysisCatalogItem[] = [
  {
    operation: "variables.correlation",
    version: 1,
    schema: "multipleVariables",
    title: "Correlation matrix",
    summary:
      "Compare continuous variables using Pearson or Spearman correlation and two-sided P values.",
    defaultOptions: {},
  },
  {
    operation: "variables.pca",
    version: 1,
    schema: "multipleVariables",
    title: "Principal component analysis",
    summary:
      "Explore variation with a scree plot, component weights and case scores.",
    defaultOptions: {},
  },
  {
    operation: "variables.linear",
    version: 1,
    schema: "multipleVariables",
    title: "Multiple linear regression",
    summary:
      "Fit a continuous response using numeric and categorical predictors. Includes 95% confidence intervals and residuals.",
    defaultOptions: {},
  },
  {
    operation: "variables.logistic",
    version: 1,
    schema: "multipleVariables",
    title: "Binary logistic regression",
    summary:
      "Model a 0/1 outcome (including calculated thresholds) with explicit reference levels, odds ratios, ROC curve, classification table and separation diagnostics.",
    defaultOptions: { cutoff: 0.5, confidenceLevel: 0.95 },
  },
  {
    operation: "variables.poisson",
    version: 1,
    schema: "multipleVariables",
    title: "Poisson regression",
    summary:
      "Model nonnegative count outcomes with log-link incidence rate ratios, deviance and overdispersion check.",
    defaultOptions: { confidenceLevel: 0.95 },
  },
  {
    operation: "variables.cox",
    version: 1,
    schema: "multipleVariables",
    title: "Cox proportional hazards",
    summary:
      "Time-to-event regression (Breslow partial likelihood) with hazard ratios, CIs, LRT/Wald/Score tests and Harrell's C-index.",
    defaultOptions: { confidenceLevel: 0.95 },
  },
  {
    operation: "nested.analyze",
    version: 1,
    schema: "nested",
    title: "Nested t test / one-way ANOVA",
    summary:
      "Hierarchical mixed-effects (REML) model accounting for subcolumn clustering, ICC, Satterthwaite df and multiple comparisons.",
    defaultOptions: { multipleComparisons: "tukey", confidenceLevel: 0.95 },
  },
  {
    operation: "contingency.independence",
    version: 1,
    schema: "contingency",
    title: "Contingency analysis",
    summary:
      "Pearson χ² and expected counts. For 2 × 2 tables, also compute two-sided Fisher, relative risk, odds ratio and diagnostic proportions. First row = positive test or exposure, first column = positive outcome.",
    defaultOptions: {},
  },
  {
    operation: "survival.kaplan_meier",
    version: 1,
    schema: "survival",
    title: "Kaplan–Meier survival",
    summary:
      "Estimate survival and median time by group. Compare groups with log-rank and Gehan–Breslow tests. Enter 1 for an event and 0 for censoring.",
    defaultOptions: {},
  },
  {
    operation: "partsOfWhole.shares",
    version: 1,
    schema: "partsOfWhole",
    title: "Parts of whole",
    summary:
      "Normalize the included values to fractions and percentages. Blank or excluded parts are omitted.",
    defaultOptions: {},
  },
  {
    operation: "column.describe",
    version: 1,
    schema: "column",
    title: "Descriptive statistics",
    summary:
      "N, exclusions, mean, SD, SEM, CI, quartiles, CV and geometric mean.",
    defaultOptions: { confidenceLevel: 0.95, quartileMethod: "weibull" },
  },
  {
    operation: "column.ttest",
    version: 1,
    schema: "column",
    title: "t tests & nonparametric",
    summary:
      "Unpaired, Welch, paired, one-sample t test, Mann–Whitney and Wilcoxon.",
    defaultOptions: {
      testType: "unpaired",
      tail: "twoSided",
      confidenceLevel: 0.95,
    },
  },
  {
    operation: "column.one_way_anova",
    version: 1,
    schema: "column",
    title: "One-way ANOVA",
    summary:
      "Ordinary, Welch, Brown–Forsythe, repeated-measures or Kruskal–Wallis with multiple comparisons.",
    defaultOptions: {
      model: "ordinary",
      multipleComparisons: "tukey",
      confidenceLevel: 0.95,
    },
  },
  {
    operation: "column.normality",
    version: 1,
    schema: "column",
    title: "Normality & lognormality",
    summary:
      "Shapiro–Wilk, D'Agostino–Pearson, Anderson–Darling, Lilliefors and normal vs lognormal AICc.",
    defaultOptions: { alpha: 0.05, testLognormal: true },
  },
  {
    operation: "column.rout",
    version: 1,
    schema: "column",
    title: "Identify outliers (ROUT)",
    summary:
      "Motulsky & Brown robust FDR outlier detection or Grubbs' test with cleaned output.",
    defaultOptions: { method: "rout", qPercent: 1.0, alpha: 0.05 },
  },
  {
    operation: "column.roc",
    version: 1,
    schema: "column",
    title: "ROC curve",
    summary:
      "Empirical ROC curve, AUC with Hanley–McNeil & DeLong SE, Wilson CIs and Youden optimal cutoff.",
    defaultOptions: {
      controlColumn: 0,
      patientColumn: 1,
      direction: "higher",
      confidenceLevel: 0.95,
    },
  },
  {
    operation: "grouped.two_way_anova",
    version: 1,
    schema: "grouped",
    title: "Two-way ANOVA / REML",
    summary:
      "Type III two-way ANOVA or REML mixed-effects model with simultaneous multiple comparisons.",
    defaultOptions: {
      model: "ordinary",
      repeatedFactor: "rows",
      multipleComparisons: "tukey",
      compareFamily: "withinRows",
      confidenceLevel: 0.95,
    },
  },
  {
    operation: "xy.linear_regression",
    version: 1,
    schema: "xy",
    title: "Simple linear regression",
    summary:
      "OLS or forced-origin line fit, 95% bands, runs test, lack-of-fit and slope comparison.",
    defaultOptions: {
      replicatesMode: "individual",
      forceOrigin: false,
      confidenceLevel: 0.95,
    },
  },
  {
    operation: "xy.nonlinear_regression",
    version: 1,
    schema: "xy",
    title: "Nonlinear regression",
    summary:
      "Fit 4PL, 5PL, Michaelis–Menten, association, decay, binding, Gaussian or Lorentzian peaks, quadratic and custom equations.",
    defaultOptions: {
      model: "fourPL",
      xScale: "linear",
      weighting: "none",
      objective: "leastSquares",
      confidenceLevel: 0.95,
    },
  },
  {
    operation: "xy.compare_models",
    version: 1,
    schema: "xy",
    title: "Compare models (F test & AICc)",
    summary:
      "Extra sum-of-squares F test and AICc comparing two equations or shared vs individual curves.",
    defaultOptions: {
      mode: "twoModels",
      alpha: 0.05,
      modelA: {
        model: "fourPL",
        xScale: "linear",
        constraints: { HillSlope: { fixed: 1.0 } },
      },
      modelB: { model: "fourPL", xScale: "linear" },
    },
  },
  {
    operation: "xy.area_under_curve",
    version: 1,
    schema: "xy",
    title: "Area under curve (AUC)",
    summary:
      "Exact baseline-crossing trapezoidal positive/negative/net AUC, replicate SE and peak table.",
    defaultOptions: { baseline: 0, ignorePeaksBelow: 0 },
  },
  {
    operation: "column.frequency",
    version: 1,
    schema: "column",
    title: "Frequency distribution",
    summary:
      "Pool the range across samples. Bins include their left edge and the last bin includes the maximum.",
    defaultOptions: { bins: 10 },
  },
  {
    operation: "column.qq",
    version: 1,
    schema: "column",
    title: "Normal Q–Q plot",
    summary:
      "Compare ordered observations with normal quantiles using sample mean and SD.",
    defaultOptions: {},
  },
  {
    operation: "column.goodness",
    version: 1,
    schema: "column",
    title: "Observed vs. expected",
    summary:
      "Pearson goodness of fit. Match counts by row, omitting incomplete pairs. Expected totals must equal observed totals.",
    defaultOptions: {},
  },
  {
    operation: "column.stack",
    version: 1,
    schema: "column",
    title: "Stack of P values",
    summary: "Adjust all included P values together as one family.",
    defaultOptions: { alpha: 0.05, correction: "bh" },
  },
  {
    operation: "xy.calculus",
    version: 1,
    schema: "xy",
    title: "Smooth, differentiate and integrate",
    summary:
      "Sort included row means by X. Smooth with a centered, edge-truncated mean. Differentiate and integrate the unsmoothed means across gaps. Dates use days.",
    defaultOptions: { window: 3 },
  },
  {
    operation: "variables.parallel",
    version: 1,
    schema: "multipleVariables",
    title: "PCA parallel analysis",
    summary:
      "Retain consecutive components exceeding the 95th percentile of independently permuted columns.",
    defaultOptions: { iterations: 100, seed: 42 },
  },
  {
    operation: "variables.hierarchical",
    version: 1,
    schema: "multipleVariables",
    title: "Hierarchical clustering",
    summary:
      "Cluster complete cases by Euclidean distance. Return leaf order and all merges.",
    defaultOptions: { clusters: 2, linkage: "ward" },
  },
  {
    operation: "variables.kmeans",
    version: 1,
    schema: "multipleVariables",
    title: "K-means clustering",
    summary:
      "Seeded K-means++ starts with Euclidean distance. Return membership and centers in original units.",
    defaultOptions: { clusters: 2, seed: 42, starts: 10 },
  },
  {
    operation: "column.ratio",
    version: 1,
    schema: "column",
    title: "Ratio paired t test",
    summary:
      "Two-sided t test on log A/B for complete positive pairs with a 95% confidence interval.",
    defaultOptions: {},
  },
  {
    operation: "column.agreement",
    version: 1,
    schema: "column",
    title: "Bland–Altman plot",
    summary:
      "Compare paired methods using mean difference and limits of agreement at ±1.96 SD.",
    defaultOptions: {},
  },
  {
    operation: "column.ks",
    version: 1,
    schema: "column",
    title: "Two-sample Kolmogorov–Smirnov",
    summary:
      "Two-sided comparison of two independent continuous distributions.",
    defaultOptions: {},
  },
  {
    operation: "column.friedman",
    version: 1,
    schema: "column",
    title: "Friedman test",
    summary:
      "Match all populated columns by row. Use complete blocks and correct for ties. Report Kendall’s W.",
    defaultOptions: {},
  },
  {
    operation: "column.pairwise",
    version: 1,
    schema: "column",
    title: "Pairwise comparisons",
    summary:
      "Compare all independent samples using unequal-variance methods or rank-based Dunn tests.",
    defaultOptions: { postHoc: "gamesHowell" },
  },
  {
    operation: "grouped.screen",
    version: 1,
    schema: "grouped",
    title: "Multiple tests by row",
    summary:
      "Compare two groups of raw replicates, adjust across rows and plot log₂ fold change against adjusted P. Paired methods match subcolumns.",
    defaultOptions: { correction: "bh", alpha: 0.05, screenMethod: "welch" },
  },
  {
    operation: "contingency.trend",
    version: 1,
    schema: "contingency",
    title: "Chi-square for trend",
    summary:
      "Cochran–Armitage test of the first outcome across equally spaced, ordered rows. Use two outcome columns.",
    defaultOptions: {},
  },
  {
    operation: "survival.comparison",
    version: 1,
    schema: "survival",
    title: "Survival trend and risk sets",
    summary:
      "Log-rank trend in column order and numbers at risk. Two groups also yield hazard ratios assuming proportional hazards.",
    defaultOptions: {},
  },
  {
    operation: "variables.factorial",
    version: 1,
    schema: "multipleVariables",
    title: "Three-way and multifactor ANOVA",
    summary:
      "Full factorial Type III model with all interactions. Use independent cases, replicated data and every combination of factor levels.",
    defaultOptions: {},
  },
  {
    operation: "column.power",
    version: 1,
    schema: "column",
    title: "Sample size and power",
    summary:
      "Two-sided t test planning. N is per independent group or the number of pairs. Uses design parameters only.",
    defaultOptions: {
      n: 30,
      power: 0.8,
      alpha: 0.05,
      effect: 0.5,
      design: "independent",
    },
  },
  {
    operation: "column.monte_carlo",
    version: 1,
    schema: "column",
    title: "Monte Carlo simulation",
    summary:
      "Simulate pooled t tests for two independent normal groups with unit SD. The table values are ignored.",
    defaultOptions: {
      iterations: 1000,
      seed: 42,
      n: 30,
      alpha: 0.05,
      effect: 0.5,
    },
  },
  {
    operation: "contingency.simulate",
    version: 1,
    schema: "contingency",
    title: "Simulate 2 × 2 table",
    summary:
      "Generate independent binomial event counts for two groups using the parameters below. The source counts are ignored.",
    defaultOptions: { nA: 50, nB: 50, probA: 0.3, probB: 0.5, seed: 42 },
  },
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
