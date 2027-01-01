import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  ANALYSIS_CATALOG,
  bands,
  isAnalysisNode,
  isDataNode,
  isGraphNode,
  isResultNode,
  letters,
  sample,
  schema,
  subcolumnLabel,
} from "../src/model.ts";
import { buildVectorScene, sceneToSvgString, survivalSteps } from "../src/graphs/scene.ts";

test("headers stay compact when a group has 512 replicates", () => {
  const groups = bands(schema("grouped", 2048, 512, "number"));
  assert.equal(groups.length, 2049);
  assert.equal(groups.at(-1).start + groups.at(-1).count, 1048577);
  assert.deepEqual([0, 25, 26, 701, 702].map(letters), [
    "A",
    "Z",
    "AA",
    "ZZ",
    "AAA",
  ]);
});

test("bundled examples cover all three editable table types", () => {
  const { document, cells } = JSON.parse(sample());
  assert.deepEqual(
    document.nodes.map((n) => n.payload.table.schema.kind),
    ["xy", "column", "grouped"],
  );
  for (const n of document.nodes) {
    const table = n.payload.table;
    const width = bands(table.schema).reduce((sum, g) => sum + g.count, 0);
    assert.ok(cells[n.id].every(([r, c]) => r < table.rowCount && c < width));
  }
});

test("shared contracts fixtures match TypeScript model guards and analysis catalog", () => {
  const worked = JSON.parse(
    readFileSync("../../contracts/fixtures/worked_example_project.json", "utf8"),
  );
  assert.equal(worked.formatVersion, 1);
  assert.equal(worked.nodes.filter(isDataNode).length, 1);
  assert.equal(worked.nodes.filter(isAnalysisNode).length, 1);
  assert.equal(worked.nodes.filter(isResultNode).length, 1);
  assert.equal(worked.nodes.filter(isGraphNode).length, 1);

  const rawTables = JSON.parse(
    readFileSync("../../contracts/fixtures/raw_tables.json", "utf8"),
  );
  assert.equal(bands(rawTables.xy.schema).length, 2);
  assert.equal(bands(rawTables.grouped.schema).length, 3);

  const ops = new Set(ANALYSIS_CATALOG.map((a) => a.operation));
  for (const required of [
    "column.describe",
    "column.ttest",
    "column.one_way_anova",
    "column.normality",
    "column.rout",
    "grouped.two_way_anova",
    "xy.linear_regression",
    "xy.nonlinear_regression",
    "xy.compare_models",
  ]) {
    assert.ok(ops.has(required), `missing catalog entry for ${required}`);
  }
});

test("Phase 3 vector scene builds all 5 plot types, log axes, breaks, hooks, brackets, and row refs", () => {
  const payload = {
    graphId: "g1",
    title: "Viability study",
    status: "clean",
    sourceId: "t1",
    sourceTitle: "Cell viability",
    schemaKind: "column",
    xScaleKind: null,
    inputs: [{ slot: "points", source: "t1", output: [] }],
    categories: ["Control", "Treated"],
    series: [
      {
        id: "c0",
        title: "Control",
        points: [
          { row: 0, col: 0, rowId: "r1", x: 0, y: 95, excluded: false, categoryIndex: 0, replicateIndex: 0, label: "Control" },
          { row: 1, col: 0, rowId: "r2", x: 0, y: 98, excluded: false, categoryIndex: 0, replicateIndex: 0, label: "Control" },
          { row: 2, col: 0, rowId: "r3", x: 0, y: 102, excluded: true, categoryIndex: 0, replicateIndex: 0, label: "Control" },
        ],
        groups: [
          {
            categoryIndex: 0,
            x: 0,
            label: "Control",
            summary: {
              n: 2,
              mean: 96.5,
              sd: 2.12,
              sem: 1.5,
              ci95: 19.05,
              min: 95,
              q25: 95,
              median: 96.5,
              q75: 98,
              max: 98,
              whiskerLow: 95,
              whiskerHigh: 98,
              kde: [
                [92, 0.2],
                [96.5, 1.0],
                [101, 0.2],
              ],
            },
          },
        ],
      },
      {
        id: "c1",
        title: "Treated",
        points: [
          { row: 0, col: 1, rowId: "r1", x: 1, y: 20, excluded: false, categoryIndex: 1, replicateIndex: 0, label: "Treated" },
          { row: 1, col: 1, rowId: "r2", x: 1, y: 24, excluded: false, categoryIndex: 1, replicateIndex: 0, label: "Treated" },
        ],
        groups: [
          {
            categoryIndex: 1,
            x: 1,
            label: "Treated",
            summary: {
              n: 2,
              mean: 22,
              sd: 2.83,
              sem: 2.0,
              ci95: 25.4,
              min: 20,
              q25: 20,
              median: 22,
              q75: 24,
              max: 24,
              whiskerLow: 20,
              whiskerHigh: 24,
              kde: [
                [18, 0.2],
                [22, 1.0],
                [26, 0.2],
              ],
            },
          },
        ],
      },
    ],
    curves: [],
    resolvedHooks: [
      {
        id: "h1",
        slot: "hook_1",
        labelPrefix: "p = ",
        xFrac: 0.72,
        yFrac: 0.14,
        status: "clean",
        stale: false,
        formattedValue: "0.0012",
        rawValue: 0.0012,
        sourceTitle: "t test",
        path: ["scalars", "test", "pValue"],
      },
    ],
    resolvedBrackets: [
      {
        id: "b1",
        groupA: 0,
        groupB: 1,
        label: "**",
        pValue: 0.0012,
        yOffsetPt: 20,
        stale: false,
        status: "clean",
      },
    ],
    availableResults: [],
    definition: {
      id: "gdef-g1",
      configVersion: 1,
      plotType: "bar",
      errorBars: "sd",
      showPoints: true,
      showCurve: true,
      widthPt: 540,
      heightPt: 350,
      title: "Viability study",
      showLegend: true,
      fontFamily: "Inter",
      fontSizePt: 11,
      xAxis: { title: "Group", scale: "linear", breaks: [], showGrid: false },
      yAxis: {
        title: "Viability (%)",
        scale: "log10",
        breaks: [{ start: 40, end: 70, gapPt: 10 }],
        showGrid: true,
      },
      seriesStyles: {},
      scalarHooks: [],
      brackets: [],
    },
  };

  for (const plotType of ["bar", "box", "violin", "scatter", "bubble"]) {
    const scene = buildVectorScene(payload, { ...payload.definition, plotType });
    assert.equal(scene.widthPt, 540);
    assert.equal(scene.heightPt, 350);
    assert.equal(scene.yAxisSegments.length, 2, `expected 2 Y segments across break for ${plotType}`);
    const pointObjs = scene.objects.filter((o) => o.kind === "point");
    assert.ok(pointObjs.length >= 2, `expected clickable point rowRefs for ${plotType}`);
    assert.equal(pointObjs[0].rowRef.tableId, "t1");
    assert.ok(scene.objects.some((o) => o.kind === "hook"), "missing DAG scalar hook object");
    assert.ok(scene.objects.some((o) => o.kind === "bracket"), "missing significance bracket object");
    const svg = sceneToSvgString(scene);
    assert.ok(svg.includes('width="540pt" height="350pt"'));
    assert.ok(svg.includes("p = 0.0012"));
    assert.ok(svg.includes("**"));
  }
});


test("Phase 4 layouts reject replicates and bind the right operation", () => {
  for (const [kind, operation, width] of [
    ["contingency", "contingency.independence", 3],
    ["partsOfWhole", "partsOfWhole.shares", 2],
    ["survival", "survival.kaplan_meier", 3],
  ]) {
    const table = schema(kind, 2, 4, "date");
    assert.equal(bands(table).length, width);
    assert.ok(bands(table).every((b) => b.count === 1));
    if (kind === "survival") assert.equal(table.x.scale, "elapsed");
    assert.ok(ANALYSIS_CATALOG.some(a => a.schema === kind && a.operation === operation));
  }
});

test("Kaplan–Meier graph matches SciPy ecdf fanbelt example and handles tied censoring", () => {
  const times = [77, 47, 81, 56, 80, 62, 60, 43, 71, 37];
  const points = times.map((x, i) => ({ x, y: i < 5 ? 1 : 0 }));
  assert.deepEqual(survivalSteps(points).map(s => s.probability),
    [1, 1, 0.875, 0.75, 0.75, 0.75, 0.75, 0.5, 0.25, 0]);
  const censor = {x: 1, y: 0, row: 3};
  assert.deepEqual(survivalSteps([censor, {x:1,y:1}, {x:0,y:1,excluded:true}]),
    [{time:1,probability:0.5,censored:[censor]}]);
});

test("Multiple Variables headers use physical order and stable roles", () => {
  const cases = schema("multipleVariables", 3, 5, "number", ["Case", "Arm", "Y"]);
  cases.columns[0].role = "label";
  cases.columns[1].role = "categorical";
  assert.deepEqual(bands(cases).map(b => [b.start, b.index, b.count]), [
    [0, 0, 1], [1, 1, 1], [2, 2, 1],
  ]);
  assert.deepEqual(
    ANALYSIS_CATALOG.filter(op => op.schema === cases.kind).map(op => op.operation),
    [
      "variables.correlation",
      "variables.pca",
      "variables.linear",
      "variables.logistic",
      "variables.poisson",
      "variables.cox",
      "variables.parallel", "variables.hierarchical", "variables.kmeans", "variables.factorial",
    ],
  );
});

test("Nested schema, Pie, StackedBar, ROC, and AUC are wired cleanly", () => {
  const nested = schema("nested", 3, 4, "number", ["Ctrl", "Low", "High"]);
  assert.equal(nested.kind, "nested");
  assert.deepEqual(
    bands(nested).map((b) => [b.start, b.index, b.count]),
    [
      [0, 0, 4],
      [4, 1, 4],
      [8, 2, 4],
    ],
  );
  const ops = new Set(ANALYSIS_CATALOG.map((a) => a.operation));
  for (const op of ["nested.analyze", "column.roc", "xy.area_under_curve"]) {
    assert.ok(ops.has(op), `missing catalog entry for ${op}`);
  }
  const piePayload = {
    graphId: "gp1",
    title: "Shares",
    status: "clean",
    sourceId: "t1",
    sourceTitle: "Parts",
    schemaKind: "partsOfWhole",
    xScaleKind: null,
    inputs: [{ slot: "points", source: "t1", output: [] }],
    categories: ["A", "B"],
    series: [
      {
        id: "c0",
        title: "Value",
        points: [
          { row: 0, col: 1, rowId: "r1", x: 0, y: 40, excluded: false, categoryIndex: 0, replicateIndex: 0, label: "A" },
          { row: 1, col: 1, rowId: "r2", x: 1, y: 60, excluded: false, categoryIndex: 1, replicateIndex: 0, label: "B" },
        ],
        groups: [],
      },
    ],
    curves: [],
    resolvedHooks: [],
    resolvedBrackets: [],
    availableResults: [],
    definition: {
      id: "gdef-gp1",
      title: "Shares",
      plotType: "pie",
      errorBars: "none",
      showPoints: false,
      showCurve: false,
      showLegend: true,
      widthPt: 540,
      heightPt: 350,
      fontFamily: "Arial",
      fontSizePt: 11,
      xAxis: { title: "", scale: "linear", min: null, max: null, breaks: [], showGrid: false },
      yAxis: { title: "", scale: "linear", min: null, max: null, breaks: [], showGrid: false },
      seriesStyles: {},
      scalarHooks: [],
      brackets: [],
    },
  };
  const pieScene = buildVectorScene(piePayload);
  assert.ok(pieScene.primitives.some((p) => p.kind === "path" && p.objectKind === "point"));
  assert.ok(sceneToSvgString(pieScene).includes("60.0%"));
});

test("Phase 6 summary subcolumns (Mean/SD/N, Mean/SEM/N, Mean/+Err/-Err) and asymmetrical error bars", () => {
  const xySd = schema("xy", 2, 1, "number", ["Drug A", "Drug B"], "meanSdN");
  const xyBands = bands(xySd);
  assert.deepEqual(
    xyBands.map((b) => [b.start, b.count]),
    [
      [0, 1],
      [1, 3],
      [4, 3],
    ],
  );
  assert.deepEqual(
    [0, 1, 2].map((i) => subcolumnLabel(xyBands[1], i, "xy")),
    ["Mean", "SD", "N"],
  );

  const grpSem = schema("grouped", 1, 1, "number", ["Arm"], "meanSemN");
  const semBands = bands(grpSem);
  assert.deepEqual(
    [0, 1, 2].map((i) => subcolumnLabel(semBands[1], i, "grouped")),
    ["Mean", "SEM", "N"],
  );

  const grpUl = schema("grouped", 1, 1, "number", ["Arm"], "meanUpperLower");
  const ulBands = bands(grpUl);
  assert.deepEqual(
    [0, 1, 2].map((i) => subcolumnLabel(ulBands[1], i, "grouped")),
    ["Mean", "+Err", "-Err"],
  );

  const asymPayload = {
    graphId: "ga1",
    title: "Asymmetrical",
    status: "clean",
    sourceId: "t1",
    sourceTitle: "Summary UL",
    schemaKind: "grouped",
    xScaleKind: null,
    inputs: [{ slot: "points", source: "t1", output: [] }],
    categories: ["Ctrl"],
    series: [
      {
        id: "c0",
        title: "Arm",
        points: [],
        groups: [
          {
            categoryIndex: 0,
            x: 0,
            label: "Ctrl",
            summary: {
              n: 1,
              mean: 10,
              sd: 0,
              sem: 0,
              ci95: 0,
              errorLow: 1.0,
              errorHigh: 6.0,
              min: 9,
              q25: 10,
              median: 10,
              q75: 10,
              max: 16,
              whiskerLow: 9,
              whiskerHigh: 16,
              kde: [],
            },
          },
        ],
      },
    ],
    curves: [],
    resolvedHooks: [],
    resolvedBrackets: [],
    availableResults: [],
    definition: {
      id: "gdef-ga1",
      title: "Asymmetrical",
      plotType: "bar",
      errorBars: "sd",
      showPoints: false,
      showCurve: false,
      showLegend: false,
      widthPt: 540,
      heightPt: 350,
      fontFamily: "Arial",
      fontSizePt: 11,
      xAxis: { title: "", scale: "linear", min: null, max: null, breaks: [], showGrid: false },
      yAxis: { title: "Y", scale: "linear", min: 0, max: 20, breaks: [], showGrid: true },
      seriesStyles: {},
      scalarHooks: [],
      brackets: [],
    },
  };
  const scene = buildVectorScene(asymPayload);
  // Find vertical error bar stem line (x1 == x2 inside plotRect with y1 != y2)
  const stems = scene.primitives.filter(
    (p) =>
      p.kind === "line" &&
      p.objectId === "series:c0" &&
      Math.abs(p.x1 - p.x2) < 1e-6 &&
      Math.abs(p.y1 - p.y2) > 5,
  );
  assert.equal(stems.length, 1, "expected 1 vertical error bar stem for n=1 asymmetrical summary");
  const stem = stems[0];
  // Bar rect top corresponds to mean=10; stem extends 6 units up and 1 unit down
  const bar = scene.primitives.find((p) => p.kind === "rect" && p.objectId === "series:c0");
  assert.ok(bar, "expected bar rect");
  const meanY = bar.y;
  const upPx = Math.abs(meanY - Math.min(stem.y1, stem.y2));
  const downPx = Math.abs(Math.max(stem.y1, stem.y2) - meanY);
  assert.ok(upPx > downPx * 4, `expected upper whisker (${upPx}) to be ~6x lower whisker (${downPx})`);
});




const { default: SPEC } = await import(
  "../../../sidecar/python/src/graphy_worker/stats/options.json", { with: { type: "json" } }
);
const settings = await import("../src/settings.ts");
const columnTable = (n) => schema("column", n, 1, "number");

test("every analysis in the catalogue has shared settings", () => {
  assert.deepEqual(
    ANALYSIS_CATALOG.map((a) => a.operation).sort(),
    Object.keys(SPEC).sort(),
  );
});

test("the dialog asks for what only the user can know", () => {
  const two = settings.settle("column.ttest", {}, columnTable(2));
  assert.deepEqual(two.columns, ["c0", "c1"]);
  assert.deepEqual(settings.problemsIn("column.ttest", two, columnTable(2)), {});
  const three = settings.settle("column.ttest", {}, columnTable(3));
  assert.equal(settings.problemsIn("column.ttest", three, columnTable(3)).columns, "Choose “Group A”");
  const one = settings.settle("column.ttest", { testType: "oneSample" }, columnTable(2));
  assert.equal(one.columns, undefined);
  assert.equal(settings.problemsIn("column.ttest", one, columnTable(2)).hypotheticalMean, "Enter “Known value to compare with”");
  for (const [bad, message] of [[95, "from 50 to 99.99"], ["", "Enter"], [NaN, "number"]])
    assert.match(settings.problemsIn("column.ttest", { ...two, confidenceLevel: bad }, columnTable(2)).confidenceLevel, new RegExp(message));
});

test("changing one setting keeps the rest consistent", () => {
  const table = columnTable(4);
  let o = settings.settle("column.one_way_anova", {}, table);
  assert.equal(o.comparisons, "all");
  o = settings.settle("column.one_way_anova", { ...o, multipleComparisons: "dunnett" }, table);
  assert.equal(o.comparisons, "control");
  assert.equal(o.controlColumn, "c0");
  o = settings.settle("column.one_way_anova", { ...o, model: "kruskalWallis" }, table);
  assert.equal(o.multipleComparisons, "dunn");
  o = settings.settle("column.one_way_anova", { ...o, comparisons: "selected" }, table);
  assert.ok(settings.problemsIn("column.one_way_anova", o, table).pairs);
  o = settings.settle("column.one_way_anova", { ...o, multipleComparisons: "none" }, table);
  assert.equal(o.comparisons, undefined);
  assert.deepEqual(settings.problemsIn("column.one_way_anova", o, table), {});
});

test("a data set on the right axis is scaled by its own values", () => {
  const point = (x, y, row) => ({ row, col: 1, rowId: "r" + row, x, y, excluded: false, categoryIndex: 0, replicateIndex: 0, label: "" });
  const set = (id, ys) => ({ id, title: id, points: ys.map((y, i) => point(i, y, i)), groups: [] });
  const axis = { title: "", scale: "linear", min: null, max: null, breaks: [], showGrid: false };
  const style = { color: "#112233", shape: "circle", sizePt: 4, lineWidthPt: 1, fillOpacity: 1, showLine: false };
  const definition = { plotType: "scatter", errorBars: "none", showPoints: true, showCurve: false, widthPt: 500, heightPt: 300, title: "", showLegend: true, fontFamily: "Arial", fontSizePt: 11, xAxis: axis, yAxis: axis, seriesStyles: { a: style, b: style }, scalarHooks: [], brackets: [] };
  const data = { sourceId: "t", schemaKind: "xy", categories: [], series: [set("a", [0, 1]), set("b", [0, 1000])], curves: [], resolvedHooks: [], resolvedBrackets: [], availableResults: [], definition };
  const dots = (def) => buildVectorScene(data, def).primitives.filter((p) => p.kind === "circle").map((p) => p.cy);
  const shared = dots(definition);
  assert.ok(shared[0] - shared[1] < 1, "one axis flattens the small data set");
  const split = { ...definition, seriesStyles: { a: style, b: { ...style, rightAxis: true } } };
  const own = dots(split);
  assert.ok(Math.abs(own[1] - own[3]) < 0.01 && own[0] - own[1] > 100);
  const axes = buildVectorScene(data, split).objects.map((o) => o.id);
  assert.ok(axes.includes("axis:right"));
  const both = { ...split, seriesStyles: { a: { ...style, rightAxis: true }, b: { ...style, rightAxis: true } } };
  assert.ok(!buildVectorScene(data, both).objects.some((o) => o.id === "axis:right"), "one data set stays on the left");
});

test("a forest plot puts each interval where its numbers are, on linear and ratio scales", () => {
  const rows = [["A", 2, 1, 4], ["B", 0.5, 0.25, 1]];
  const axis = { title: "", scale: "log10", min: 0.1, max: 10, breaks: [], showGrid: false };
  const definition = { plotType: "forest", errorBars: "ci95", showPoints: true, showCurve: false, widthPt: 500, heightPt: 300, title: "", showLegend: false, fontFamily: "Arial", fontSizePt: 11, xAxis: axis, yAxis: { ...axis, scale: "linear", min: null, max: null }, seriesStyles: {}, scalarHooks: [], brackets: [], guides: [{ id: "mine", axis: "x", value: 3, label: "limit", color: "#123456", dashed: false }] };
  const groups = rows.map(([label, mean, low, high], i) => ({ categoryIndex: i, x: mean, label, summary: { n: 1, mean, sd: 0, sem: 0, ci95: 0, errorLow: mean - low, errorHigh: high - mean } }));
  const data = { sourceId: "r", schemaKind: "result", figure: "Forest plot", categories: ["A", "B"], guides: [{ axis: "x", value: 1, label: "", color: "#64748b", dashed: true }], series: [{ id: "estimate", title: "Estimate", points: [], groups }], curves: [], resolvedHooks: [], resolvedBrackets: [], availableResults: [], definition };
  const scene = buildVectorScene(data);
  const at = (v) => scene.plotRect.x + (scene.plotRect.w * (Math.log10(v) + 1)) / 2;
  const near = (a, b) => assert.ok(Math.abs(a - b) < 0.01, `${a} is not ${b}`);
  const dots = scene.primitives.filter((p) => p.kind === "circle");
  rows.forEach(([, mean], i) => near(dots[i].cx, at(mean)));
  const spans = scene.primitives.filter((p) => p.kind === "line" && p.objectId === "series:estimate" && p.y1 === p.y2);
  rows.forEach(([, , low, high], i) => (near(spans[i].x1, at(low)), near(spans[i].x2, at(high))));
  const lines = scene.primitives.filter((p) => p.kind === "line" && p.objectKind === "guide").map((p) => p.x1);
  near(lines[0], at(1));
  near(lines[1], at(3));
  const hidden = buildVectorScene(data, { ...definition, showGuides: false });
  assert.equal(hidden.primitives.filter((p) => p.kind === "line" && p.objectKind === "guide").length, 1, "own lines stay");
});

test("bars of a histogram cover their bins", () => {
  const axis = { title: "", scale: "linear", min: 0, max: 10, breaks: [], showGrid: false };
  const definition = { plotType: "bar", errorBars: "none", showPoints: false, showCurve: false, widthPt: 500, heightPt: 300, title: "", showLegend: false, fontFamily: "Arial", fontSizePt: 11, xAxis: axis, yAxis: { ...axis, max: null }, seriesStyles: {}, scalarHooks: [], brackets: [] };
  const groups = [1, 3, 5].map((x, i) => ({ categoryIndex: i, x, label: "", summary: { n: 1, mean: i + 1, sd: 0, sem: 0, ci95: 0, min: i, max: i + 1 } }));
  const data = { sourceId: "r", schemaKind: "result", binWidth: 2, categories: [], series: [{ id: "a", title: "A", points: [], groups }], curves: [], resolvedHooks: [], resolvedBrackets: [], availableResults: [], definition };
  const scene = buildVectorScene(data);
  const bars = scene.primitives.filter((p) => p.kind === "rect" && p.objectId === "series:a");
  assert.equal(bars.length, 3);
  const unit = scene.plotRect.w / 10;
  bars.forEach((b, i) => {
    assert.ok(Math.abs(b.x - (scene.plotRect.x + 2 * i * unit)) < 0.01);
    assert.ok(Math.abs(b.w - 2 * unit) < 0.01);
  });
});
