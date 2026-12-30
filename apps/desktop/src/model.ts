export type Named = { id: string; title: string };
export type Scale = "number" | "date" | "elapsed";
export type Series = Named & {
  values: { mode: "single" } | { mode: "replicates"; count: number };
};
export type Schema =
  | { kind: "xy"; x: Named & { scale: Scale }; y: Series[] }
  | { kind: "column"; columns: Named[] }
  | { kind: "grouped"; rowFactor: Named; groups: Series[] };
export type DataTable = { storageId: string; rowCount: number; schema: Schema };
export type DAGNode = Named & {
  inputs: { slot: string; source: string; output: string[] }[];
  payload: { kind: "data"; table: DataTable };
};
export type ProjectDocument = {
  formatVersion: 1;
  projectId: string;
  title: string;
  revision: string;
  nodes: DAGNode[];
};
export type Session = {
  document: ProjectDocument;
  canUndo: boolean;
  canRedo: boolean;
  affected: string[];
};
export type Point = { r: number; c: number };
export type Rect = Point & { h: number; w: number };
export type Cell = [string, boolean];
export type Band = Named & { start: number; count: number; index: number };
export type Kind = Schema["kind"];
export const kinds = { xy: "XY", column: "Column", grouped: "Grouped" };
export function bands(s: Schema): Band[] {
  const series =
    s.kind === "column"
      ? s.columns
      : s.kind === "xy"
        ? [s.x, ...s.y]
        : [s.rowFactor, ...s.groups];
  let offset = 0;
  return series.map((item, i) => {
    const values = (item as Series).values;
    const count = values?.mode === "replicates" ? values.count : 1;
    const b = {
      id: item.id,
      title: item.title,
      start: offset,
      count,
      index: i - (s.kind === "column" ? 0 : 1),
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
  scale: Scale,
  names?: string[],
): Schema {
  const cols = Array.from({ length: count }, (_, i) => ({
    id: "c" + i,
    title: names?.[i] ?? "Group " + letters(i),
  }));
  if (kind === "column") return { kind, columns: cols };
  const groups: Series[] = cols.map((s) => ({
    ...s,
    values:
      reps === 1 ? { mode: "single" } : { mode: "replicates", count: reps },
  }));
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
  const spec: [string, Schema, string][] = [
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
