import test from "node:test";
import assert from "node:assert/strict";
import { schema, bands, letters, sample } from "../src/model.ts";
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
