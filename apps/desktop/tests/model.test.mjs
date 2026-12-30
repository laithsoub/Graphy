import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  ANALYSIS_CATALOG,
  bands,
  isAnalysisNode,
  isDataNode,
  isResultNode,
  letters,
  sample,
  schema,
} from "../src/model.ts";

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
