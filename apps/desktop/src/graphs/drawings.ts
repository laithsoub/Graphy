// What can be drawn on top of a graph, the color schemes, and which graphs suit which table.
import type {
  AvailableResultEntry,
  Drawing,
  DrawingKind,
  GraphDataPayload,
  GraphDefinition,
  Input,
  GraphKind,
  PlotType,
  SignificanceBracketSpec,
} from "../model";
import type { BBox, SelectableObject, VectorPrimitive, VectorScene } from "./scene";

export const PLOTS: Record<PlotType, { title: string; hint: string }> = {
  scatter: { title: "Points", hint: "Every value, with the mean" },
  bar: { title: "Bars", hint: "Mean of each group" },
  box: { title: "Box and whiskers", hint: "Median, quartiles and range" },
  violin: { title: "Violin", hint: "Shape of the distribution" },
  beforeAfter: { title: "Before and after", hint: "Lines join values in the same row" },
  bubble: { title: "Bubbles", hint: "Size shows the value" },
  area: { title: "Area", hint: "Filled below the means" },
  stackedBar: { title: "Stacked bars", hint: "Parts on top of each other" },
  heatMap: { title: "Heat map", hint: "Color shows the value" },
  pie: { title: "Pie", hint: "Share of the total" },
  donut: { title: "Donut", hint: "Share of the total" },
  forest: { title: "Forest", hint: "Estimates with their intervals, one row each" },
};
const suited: Record<GraphKind, PlotType[]> = {
  xy: ["scatter", "area", "bar", "bubble"],
  column: ["scatter", "bar", "box", "violin", "beforeAfter", "bubble", "heatMap", "forest"],
  nested: ["scatter", "bar", "box", "violin", "bubble", "heatMap"],
  grouped: ["bar", "stackedBar", "scatter", "box", "violin", "beforeAfter", "bubble", "heatMap", "forest"],
  contingency: ["stackedBar", "bar", "heatMap"],
  partsOfWhole: ["pie", "donut", "bar"],
  survival: ["scatter"],
  multipleVariables: ["scatter"],
  // A result knows its own shape.
  result: [],
};
/** A graph made with an earlier version keeps its type in the list. */
export function plotsFor(kind: GraphKind, current?: PlotType): PlotType[] {
  const list = suited[kind];
  return !current || list.includes(current) ? list : [current, ...list];
}

// Okabe–Ito and the Tol sets stay apart for readers with color blindness.
export const SCHEMES: Record<string, string[]> = {
  Graphy: ["#0f766e", "#2563eb", "#7c3aed", "#d97706", "#dc2626", "#059669", "#db2777", "#4f46e5"],
  "Color-blind safe": ["#0072b2", "#e69f00", "#009e73", "#d55e00", "#cc79a7", "#56b4e9", "#000000", "#f0e442"],
  Vivid: ["#0077bb", "#ee7733", "#009988", "#cc3311", "#33bbee", "#ee3377", "#bbbbbb", "#000000"],
  Muted: ["#332288", "#88ccee", "#44aa99", "#117733", "#999933", "#cc6677", "#882255", "#aa4499"],
  Warm: ["#7f1d1d", "#b91c1c", "#ea580c", "#f59e0b", "#a16207", "#be185d", "#9f1239", "#78350f"],
  Cool: ["#0c4a6e", "#0369a1", "#0891b2", "#0d9488", "#4338ca", "#6d28d9", "#1e3a8a", "#155e75"],
  Grayscale: ["#111827", "#6b7280", "#374151", "#9ca3af", "#1f2937", "#d1d5db", "#4b5563", "#e5e7eb"],
  "Black only": ["#000000"],
};

/** Colors belong to data sets, or to the slices of a pie. */
export function colored(data: GraphDataPayload): { id: string; title: string }[] {
  const round = data.definition.plotType === "pie" || data.definition.plotType === "donut";
  if (!round) return data.series;
  return (data.series[0]?.points ?? [])
    .filter((p) => !p.excluded && p.y > 0)
    .map((p, i) => ({ id: "slice:" + i, title: p.label }));
}

/** Position of a compared group on the X axis. Results name groups by ID or by title. */
export function placeOf(data: GraphDataPayload, name?: string | null) {
  if (!name) return -1;
  const own = data.schemaKind === "column" || data.schemaKind === "nested";
  const byId = own ? data.series.findIndex((s) => s.id === name) : -1;
  return byId >= 0 ? byId : data.categories.indexOf(name);
}

type Bracketed = { definition: GraphDefinition; inputs: Input[]; count: number };
/** Brackets for the newest comparison of this graph's groups, or why there are none. */
export function pValues(data: GraphDataPayload): Bracketed | string {
  const def = data.definition;
  if (data.categories.length < 2 || ["pie", "donut", "heatMap", "stackedBar"].includes(def.plotType))
    return "P values need a graph with two or more groups side by side.";
  const width = Math.max(1, data.series.length);
  const rows = data.categoryRows ?? [];
  type Placed = AvailableResultEntry["comparisons"][number] & {
    a: number;
    b: number;
    catA: number;
    catB: number;
    seriesA?: string;
    seriesB?: string;
  };
  const usable = (r: AvailableResultEntry) =>
    r.comparisons.flatMap((c): Placed[] => {
      if (data.schemaKind !== "grouped") {
        const [a, b] = [placeOf(data, c.groupA), placeOf(data, c.groupB)];
        return a >= 0 && b >= 0 && a !== b ? [{ ...c, a, b, catA: a, catB: b }] : [];
      }
      // Each row holds its data sets side by side. Comparisons of overall means have no place.
      const [catA, catB] = [rows.indexOf(c.rowA ?? -1), rows.indexOf(c.rowB ?? -1)];
      const [setA, setB] = [c.dataSetA, c.dataSetB].map((id) => data.series.findIndex((s) => s.id === id));
      const [a, b] = [catA * width + setA, catB * width + setB];
      return Math.min(catA, catB, setA, setB) >= 0 && a !== b
        ? [{ ...c, a, b, catA, catB, seriesA: c.dataSetA!, seriesB: c.dataSetB! }]
        : [];
    });
  const result = [...data.availableResults]
    .reverse()
    .find((r) => r.sourceId === data.sourceId && !r.stale && usable(r).length);
  if (!result)
    return data.schemaKind === "grouped"
      ? "Run Multiple t tests, or a two-way ANOVA that compares columns within each row. Its P values can then be added here."
      : "Run a t test or an ANOVA with multiple comparisons on this table first. Its P values can then be added here.";
  const all = usable(result);
  const significant = all.filter((c) => c.stars !== "ns");
  const chosen = (significant.length ? significant : all)
    .sort((x, y) => Math.abs(x.a - x.b) - Math.abs(y.a - y.b) || Math.min(x.a, x.b) - Math.min(y.a, y.b))
    .slice(0, data.schemaKind === "grouped" ? 30 : 12);
  const kept = def.brackets.filter((b) => !b.resultSlot);
  const slots = new Set(def.brackets.map((b) => b.resultSlot));
  const inputs = data.inputs.filter((i) => !slots.has(i.slot));
  const brackets: SignificanceBracketSpec[] = chosen.map((c, i) => {
    const id = "p" + Date.now().toString(36) + i;
    inputs.push({ slot: "bracket_" + id, source: result.id, output: ["scalars"] });
    return { id, groupA: c.catA, groupB: c.catB, seriesA: c.seriesA, seriesB: c.seriesB, label: c.stars, yOffsetPt: 14, resultSlot: "bracket_" + id, comparisonKey: c.key };
  });
  return { definition: { ...def, brackets: [...kept, ...brackets] }, inputs, count: brackets.length };
}

export const KINDS: Record<DrawingKind, string> = {
  text: "Text",
  line: "Line",
  arrow: "Arrow",
  rectangle: "Rectangle",
  ellipse: "Ellipse",
  bracket: "Bracket",
};
let made = 0;
export function newDrawing(
  kind: DrawingKind,
  [x1, y1]: [number, number],
  [x2, y2]: [number, number],
): Drawing {
  const id = "d" + Date.now().toString(36) + (made++).toString(36);
  const clamp = (v: number) => Math.min(1, Math.max(0, v));
  const drawing: Drawing = {
    id,
    kind,
    x1: clamp(x1),
    y1: clamp(y1),
    x2: clamp(x2),
    y2: clamp(y2),
    text: kind === "text" ? "Text" : kind === "bracket" ? "*" : "",
    color: "#1e293b",
    widthPt: 1.25,
    sizePt: 12,
    bold: false,
    italic: false,
    dashed: false,
  };
  // A click without a drag still draws something you can see.
  if (Math.hypot(drawing.x2 - drawing.x1, drawing.y2 - drawing.y1) < 0.015) {
    drawing.x2 = clamp(drawing.x1 + 0.2);
    drawing.y2 = kind === "rectangle" || kind === "ellipse" ? clamp(drawing.y1 + 0.18) : drawing.y1;
  }
  return drawing;
}
/** Keeps the drawing whole while it is moved to an edge. */
export function moved(d: Drawing, dx: number, dy: number): Drawing {
  const within = (delta: number, a: number, b: number) =>
    Math.min(1 - Math.max(a, b), Math.max(-Math.min(a, b), delta));
  const [x, y] =
    d.kind === "text"
      ? [within(dx, d.x1, d.x1), within(dy, d.y1, d.y1)]
      : [within(dx, d.x1, d.x2), within(dy, d.y1, d.y2)];
  const keep = (v: number) => Math.min(1, Math.max(0, v));
  return { ...d, x1: d.x1 + x, y1: d.y1 + y, x2: keep(d.x2 + x), y2: keep(d.y2 + y) };
}

export function draw(def: GraphDefinition, w: number, h: number) {
  const primitives: VectorPrimitive[] = [];
  const objects: SelectableObject[] = [];
  for (const d of def.drawings ?? []) {
    const [x1, y1, x2, y2] = [d.x1 * w, d.y1 * h, d.x2 * w, d.y2 * h];
    const tag = { objectId: "drawing:" + d.id, objectKind: "drawing" as const };
    const dash = d.dashed ? `${d.widthPt * 3},${d.widthPt * 2}` : undefined;
    const ink = { stroke: d.color, strokeWidth: d.widthPt, strokeDasharray: dash };
    const text = (x: number, y: number, anchor: "start" | "middle") => {
      const lines = d.text.split("\n");
      const step = d.sizePt * 1.2;
      lines.forEach((line, i) =>
        primitives.push({
          kind: "text",
          x,
          y: y + i * step,
          text: line,
          fontFamily: def.fontFamily,
          fontSize: d.sizePt,
          fontWeight: d.bold ? 700 : 400,
          italic: d.italic,
          fill: d.color,
          anchor,
          baseline: "alphabetic",
          ...tag,
        }),
      );
      const longest = Math.max(1, ...lines.map((l) => l.length));
      return { w: longest * d.sizePt * 0.56, h: lines.length * step };
    };
    let box: BBox = {
      x: Math.min(x1, x2),
      y: Math.min(y1, y2),
      w: Math.abs(x2 - x1),
      h: Math.abs(y2 - y1),
    };
    if (d.kind === "text") {
      const size = text(x1, y1 + d.sizePt, "start");
      box = { x: x1, y: y1, ...size };
    } else if (d.kind === "rectangle") {
      primitives.push({ kind: "rect", ...box, fill: d.fill ?? "none", ...ink, ...tag });
    } else if (d.kind === "ellipse") {
      const [rx, ry] = [Math.max(0.5, box.w / 2), Math.max(0.5, box.h / 2)];
      const [cx, cy] = [box.x + box.w / 2, box.y + box.h / 2];
      const n = (v: number) => v.toFixed(2);
      const half = (x: number) => `A${n(rx)},${n(ry)} 0 1,1 ${n(x)},${n(cy)}`;
      primitives.push({
        kind: "path",
        d: `M${n(cx - rx)},${n(cy)} ${half(cx + rx)} ${half(cx - rx)} Z`,
        fill: d.fill ?? "none",
        ...ink,
        ...tag,
      });
    } else if (d.kind === "bracket") {
      // Flat bar at the height where the drag began, with legs pointing down.
      const [left, right] = [Math.min(x1, x2), Math.max(x1, x2)];
      const leg = Math.max(6, Math.abs(y2 - y1));
      primitives.push({
        kind: "path",
        d: `M${left.toFixed(2)},${(y1 + leg).toFixed(2)} V${y1.toFixed(2)} H${right.toFixed(2)} V${(y1 + leg).toFixed(2)}`,
        fill: "none",
        ...ink,
        ...tag,
      });
      box = { x: left, y: y1, w: right - left, h: leg };
      if (d.text.trim()) {
        const size = text((left + right) / 2, y1 - 4 - (d.text.split("\n").length - 1) * d.sizePt * 1.2, "middle");
        box = { ...box, y: y1 - size.h - 2, h: box.h + size.h + 2 };
      }
    } else {
      const length = Math.hypot(x2 - x1, y2 - y1) || 1;
      const [ux, uy] = [(x2 - x1) / length, (y2 - y1) / length];
      const head = d.kind === "arrow" ? Math.min(length, 5 + d.widthPt * 3) : 0;
      primitives.push({
        kind: "line",
        x1,
        y1,
        x2: x2 - ux * head * 0.8,
        y2: y2 - uy * head * 0.8,
        ...ink,
        ...tag,
      });
      if (head) {
        const [bx, by] = [x2 - ux * head, y2 - uy * head];
        const half = head * 0.42;
        primitives.push({
          kind: "polygon",
          points: [
            [x2, y2],
            [bx - uy * half, by + ux * half],
            [bx + uy * half, by - ux * half],
          ],
          fill: d.color,
          ...tag,
        });
      }
    }
    objects.push({
      id: tag.objectId,
      kind: "drawing",
      drawingId: d.id,
      label: d.text.trim() ? `${KINDS[d.kind]}: ${d.text.split("\n")[0]}` : KINDS[d.kind],
      bbox: box,
    });
  }
  return { primitives, objects };
}

function mix(color: string, amount: number) {
  const part = (i: number) => {
    const v = parseInt(color.slice(i, i + 2), 16);
    return Math.round(255 + (v - 255) * amount).toString(16).padStart(2, "0");
  };
  return "#" + part(1) + part(3) + part(5);
}
const short = (v: number) => {
  const text = Number(v.toPrecision(4));
  return Math.abs(text) >= 1e5 || (text !== 0 && Math.abs(text) < 1e-3)
    ? text.toExponential(1)
    : String(text);
};

/** Rows of the table down the side, data sets across the top. Color runs from low to high. */
export function heatMap(data: GraphDataPayload, def: GraphDefinition): VectorScene {
  const [w, h] = [Math.max(200, def.widthPt), Math.max(140, def.heightPt)];
  const size = def.fontSizePt;
  const font = { fontFamily: def.fontFamily };
  const primitives: VectorPrimitive[] = [{ kind: "rect", x: 0, y: 0, w, h, fill: "#ffffff" }];
  const objects: SelectableObject[] = [];
  const warnings: string[] = [];
  const byRow = data.schemaKind === "column" || data.schemaKind === "nested";
  type Tile = { row: number; col: number; value: number; point?: (typeof data.series)[0]["points"][0] };
  let rows: string[];
  let tiles: Tile[] = [];
  let columns = data.series.map((s) => s.title);
  if (byRow) {
    const used = [...new Set(data.series.flatMap((s) => s.points.map((p) => p.row)))].sort((a, b) => a - b);
    const place = new Map(used.map((r, i) => [r, i]));
    rows = used.map((r) => String(r + 1));
    const cols = [...new Set(data.series.flatMap((s) => s.points.map((p) => p.col)))].sort((a, b) => a - b);
    const at = new Map(cols.map((c, i) => [c, i]));
    if (data.schemaKind === "nested")
      columns = cols.map((c) => data.series.flatMap((s) => s.points).find((p) => p.col === c)!.label);
    else columns = cols.map((c) => data.series.find((s) => s.points.some((p) => p.col === c))!.title);
    tiles = data.series.flatMap((s) =>
      s.points
        .filter((p) => !p.excluded)
        .map((p) => ({ row: place.get(p.row)!, col: at.get(p.col)!, value: p.y, point: p })),
    );
  } else {
    rows = data.categories;
    tiles = data.series.flatMap((s, col) =>
      s.groups
        .filter((g) => g.summary)
        .map((g) => ({
          row: g.categoryIndex,
          col,
          value: g.summary!.mean,
          point: s.points.find((p) => p.categoryIndex === g.categoryIndex),
        })),
    );
  }
  const title = def.title.trim();
  const longest = Math.max(1, ...rows.map((r) => Math.min(18, r.length)));
  const left = Math.min(w * 0.35, longest * size * 0.55 + 14) + (def.xAxis.title.trim() && !byRow ? size + 6 : 0);
  const top = (title ? 40 : 16) + size + 8;
  const right = def.showLegend ? 74 : 16;
  const plot = { x: left, y: top, w: Math.max(60, w - left - right), h: Math.max(40, h - top - 16) };
  const base =
    def.seriesStyles[data.series[0]?.id ?? ""]?.color ?? SCHEMES.Graphy[0];
  if (title) {
    primitives.push({ kind: "text", x: w / 2, y: 20, text: title, ...font, fontSize: size + 3, fontWeight: 680, fill: "#0f172a", anchor: "middle", baseline: "middle", objectId: "title", objectKind: "title" });
    objects.push({ id: "title", kind: "title", label: `Title: ${title}`, bbox: { x: w * 0.15, y: 6, w: w * 0.7, h: 26 } });
  }
  if (!tiles.length) warnings.push("Enter numbers in the table to draw a heat map.");
  const low = tiles.reduce((a, t) => Math.min(a, t.value), Infinity);
  const high = tiles.reduce((a, t) => Math.max(a, t.value), -Infinity);
  const [lo, hi] = [def.yAxis.min ?? low, def.yAxis.max ?? high];
  // Values on both sides of zero get two colors with white at zero.
  const both = lo < 0 && hi > 0;
  const shade = (v: number) => {
    if (both) {
      const t = Math.min(1, Math.abs(v) / Math.max(-lo, hi));
      return v < 0 ? mix("#2563eb", t) : mix("#dc2626", t);
    }
    return mix(base, hi > lo ? 0.08 + 0.92 * Math.min(1, Math.max(0, (v - lo) / (hi - lo))) : 0.6);
  };
  const dark = (color: string) =>
    0.299 * parseInt(color.slice(1, 3), 16) + 0.587 * parseInt(color.slice(3, 5), 16) + 0.114 * parseInt(color.slice(5, 7), 16) < 140;
  const cw = plot.w / Math.max(1, columns.length);
  const ch = plot.h / Math.max(1, rows.length);
  const written = def.showPoints && cw >= size * 2.4 && ch >= size + 2;
  for (const t of tiles) {
    const color = shade(t.value);
    const box = { x: plot.x + t.col * cw, y: plot.y + t.row * ch, w: cw, h: ch };
    const p = t.point;
    const objectId = p ? `pt:${data.sourceId}:${p.row}:${p.col}` : `tile:${t.row}:${t.col}`;
    const rowRef = p && {
      tableId: data.sourceId,
      row: p.row,
      col: p.col,
      rowId: p.rowId,
      seriesTitle: columns[t.col],
      xLabel: rows[t.row],
      yValue: t.value,
      excluded: false,
    };
    const tag = { objectId, objectKind: "point" as const };
    primitives.push({ kind: "rect", ...box, fill: color, stroke: "#ffffff", strokeWidth: Math.min(cw, ch) > 8 ? 1 : 0, ...tag, rowRef });
    if (written)
      primitives.push({ kind: "text", x: box.x + cw / 2, y: box.y + ch / 2, text: short(t.value), ...font, fontSize: Math.max(7, size - 1), fill: dark(color) ? "#ffffff" : "#0f172a", anchor: "middle", baseline: "middle", ...tag });
    objects.push({ id: objectId, kind: "point", label: `${columns[t.col]} · ${rows[t.row]} = ${short(t.value)}`, bbox: box, rowRef });
  }
  const clip = (s: string, n: number) => (s.length > n ? s.slice(0, Math.max(1, n - 1)) + "…" : s);
  const stepX = Math.ceil(14 / cw);
  columns.forEach((c, i) => {
    if (i % stepX) return;
    primitives.push({ kind: "text", x: plot.x + (i + 0.5) * cw, y: plot.y - 6, text: clip(c, Math.max(2, Math.floor((cw * stepX) / (size * 0.56)))), ...font, fontSize: size, fill: "#334155", anchor: "middle", baseline: "alphabetic", objectId: "axis:x", objectKind: "xAxis" });
  });
  const stepY = Math.ceil((size + 1) / ch);
  rows.forEach((r, i) => {
    if (i % stepY) return;
    primitives.push({ kind: "text", x: plot.x - 6, y: plot.y + (i + 0.5) * ch, text: clip(r, 18), ...font, fontSize: size, fill: "#334155", anchor: "end", baseline: "middle", objectId: "axis:y", objectKind: "yAxis" });
  });
  if (def.xAxis.title.trim() && !byRow)
    primitives.push({ kind: "text", x: size, y: plot.y + plot.h / 2, text: def.xAxis.title, ...font, fontSize: size, fontWeight: 600, fill: "#0f172a", anchor: "middle", baseline: "middle", rotateDeg: -90, objectId: "axis:y", objectKind: "yAxis" });
  if (def.showLegend && tiles.length) {
    const bar = { x: plot.x + plot.w + 14, y: plot.y, w: 12, h: Math.min(plot.h, 130) };
    const steps = 32;
    for (let i = 0; i < steps; i++) {
      const v = hi - ((hi - lo) * (i + 0.5)) / steps;
      primitives.push({ kind: "rect", x: bar.x, y: bar.y + (bar.h * i) / steps, w: bar.w, h: bar.h / steps + 0.4, fill: shade(v) });
    }
    for (const [v, y] of [[hi, bar.y + 4], ...(both ? [[0, bar.y + (bar.h * hi) / (hi - lo)]] : []), [lo, bar.y + bar.h - 3]])
      primitives.push({ kind: "text", x: bar.x + bar.w + 5, y, text: short(v), ...font, fontSize: Math.max(7, size - 1), fill: "#334155", anchor: "start", baseline: "middle" });
    objects.push({ id: "legend", kind: "legend", label: "Color scale", bbox: { ...bar, w: 56 } });
  }
  return { widthPt: w, heightPt: h, plotRect: plot, primitives, objects, xAxisSegments: [], yAxisSegments: [], warnings };
}
