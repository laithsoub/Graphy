// Estimates with their intervals, one row each, on a shared horizontal axis.
import type { AxisScale, GraphDataPayload, GraphDefinition } from "../model";
import { addMarker, createAxisMapper, errorDelta, guidesOf, seriesStyleFor } from "./scene.ts";
import type { BBox, SelectableObject, VectorPrimitive, VectorScene } from "./scene";

export function forest(data: GraphDataPayload, def: GraphDefinition): VectorScene {
  const [w, h] = [Math.max(200, def.widthPt), Math.max(140, def.heightPt)];
  const size = def.fontSizePt;
  const font = { fontFamily: def.fontFamily };
  // A table keeps its value axis in Y. Turned on its side, that axis runs along the bottom.
  const axis = data.schemaKind === "result" ? def.xAxis : def.yAxis;
  const side = data.schemaKind === "result" ? def.yAxis.title : def.xAxis.title;
  const primitives: VectorPrimitive[] = [{ kind: "rect", x: 0, y: 0, w, h, fill: "#ffffff" }];
  const objects: SelectableObject[] = [];
  const warnings: string[] = [];
  const title = def.title.trim();
  const rows = Math.max(1, data.categories.length);
  const legend = def.showLegend && data.series.length > 1 && data.schemaKind !== "column" && data.schemaKind !== "nested";

  const wide = Math.min(w * 0.42, Math.max(0, ...data.categories.map((c) => c.length)) * size * 0.54 + 12);
  const left = wide + (side.trim() ? size + 12 : 6);
  const top = title ? 40 : 16;
  const plot: BBox = {
    x: left,
    y: top,
    w: Math.max(60, w - left - (legend ? 116 : 20)),
    h: Math.max(40, h - top - (axis.title.trim() ? 48 : 30)),
  };
  if (title) {
    primitives.push({ kind: "text", x: w / 2, y: 20, text: title, ...font, fontSize: size + 3, fontWeight: 680, fill: "#0f172a", anchor: "middle", baseline: "middle", objectId: "title", objectKind: "title" });
    objects.push({ id: "title", kind: "title", label: `Title: ${title}`, bbox: { x: w * 0.15, y: 6, w: w * 0.7, h: 26 } });
  }

  // Lines at a value of the data stand upright here, whichever axis that is on a table.
  const upright = guidesOf(data, def).filter((g) => g.axis === (data.schemaKind === "result" ? "x" : "y"));
  const linear = axis.scale === "linear";
  const values: number[] = upright.map((g) => g.value);
  for (const s of data.series)
    for (const g of s.groups)
      if (g.summary) values.push(g.summary.mean, ...(errorDelta(g.summary, def.errorBars) ?? []));
  const usable = values.filter((v) => Number.isFinite(v) && (linear || v > 0));
  if (usable.length < values.length) warnings.push(`Values of 0 or less cannot be shown on a ${axis.scale} axis.`);
  let lo = usable.length ? Math.min(...usable) : linear ? 0 : 0.1;
  let hi = usable.length ? Math.max(...usable) : linear ? 1 : 10;
  if (linear) {
    const pad = (hi - lo || Math.abs(hi) || 1) * 0.06;
    [lo, hi] = [lo - pad, hi + pad];
  } else [lo, hi] = [lo * 0.85, Math.max(hi * 1.15, lo * 1.5)];
  const [from, to] = [axis.min ?? lo, axis.max ?? hi];
  const x = createAxisMapper(from, to > from ? to : linear ? from + 1 : from * 10, plot.x, plot.x + plot.w, axis);
  const inside = (v: number) => x.map(Math.min(x.domainMax, Math.max(x.domainMin, v)));

  const bottom = plot.y + plot.h;
  const ink = "#1e293b";
  const below = { objectId: "axis:x", objectKind: "xAxis" as const };
  const beside = { objectId: "axis:y", objectKind: "yAxis" as const };
  const ticks = ticksOf(x.ticks, axis.scale, x.domainMin, x.domainMax, x.map);
  if (axis.showGrid)
    for (const t of ticks)
      primitives.push({ kind: "line", x1: t.pos, y1: plot.y, x2: t.pos, y2: bottom, stroke: "#e8edf3", strokeWidth: 0.75, strokeDasharray: "2,3" });
  upright.forEach((g, i) => {
    const at = x.map(g.value);
    if (at === null) return;
    const own = "id" in g ? (g as { id: string }).id : undefined;
    const tag = { objectId: `guide:${own ?? i}`, objectKind: "guide" as const };
    primitives.push({ kind: "line", x1: at, y1: plot.y, x2: at, y2: bottom, stroke: g.color, strokeWidth: 1.1, strokeDasharray: g.dashed ? "4,3" : undefined, ...tag });
    if (g.label.trim())
      primitives.push({ kind: "text", x: at + 4, y: plot.y + 5, text: g.label, ...font, fontSize: Math.max(7, size - 2), fill: g.color, anchor: "start", baseline: "middle", ...tag });
    objects.push({ id: tag.objectId, kind: "guide", guideId: own, label: `Reference line at ${g.value}`, bbox: { x: at - 4, y: plot.y, w: 8, h: plot.h } });
  });

  const step = plot.h / rows;
  // Data sets of a grouped table share the height of their row.
  const shared = data.schemaKind === "grouped" ? data.series.length : 1;
  data.series.forEach((s, index) => {
    const style = seriesStyleFor(def, s.id, index);
    const tag = { objectId: `series:${s.id}`, objectKind: "series" as const };
    for (const g of s.groups) {
      const summary = g.summary;
      if (!summary) continue;
      const y = plot.y + (g.categoryIndex + 0.5) * step + (shared > 1 ? ((index + 0.5) / shared - 0.5) * step * 0.7 : 0);
      const limits = errorDelta(summary, def.errorBars);
      if (limits && (linear || limits[1] > 0)) {
        const [a, b] = [inside(limits[0]), inside(limits[1])];
        if (a !== null && b !== null) {
          const line = { kind: "line" as const, stroke: style.color, strokeWidth: style.lineWidthPt, ...tag };
          primitives.push({ ...line, x1: a, y1: y, x2: b, y2: y });
          // No cap where the interval runs past the axis.
          if (limits[0] >= x.domainMin) primitives.push({ ...line, x1: a, y1: y - 3.5, x2: a, y2: y + 3.5 });
          if (limits[1] <= x.domainMax) primitives.push({ ...line, x1: b, y1: y - 3.5, x2: b, y2: y + 3.5 });
        }
      }
      const at = x.map(summary.mean);
      if (at === null) continue;
      const point = s.points.find((p) => p.categoryIndex === g.categoryIndex) ?? s.points[0];
      const name = data.categories[g.categoryIndex] ?? g.label;
      const id = `pt:${data.sourceId}:${point?.row ?? g.categoryIndex}:${point?.col ?? index}`;
      const rowRef = {
        tableId: data.sourceId,
        row: point?.row ?? 0,
        col: point?.col ?? 0,
        rowId: point?.rowId ?? "",
        seriesTitle: s.title,
        xLabel: name,
        yValue: summary.mean,
        excluded: false,
      };
      addMarker(primitives, at, y, style.sizePt, style.shape, style.color, 1, false, id, rowRef);
      const shown = (v: number) => String(Number(v.toPrecision(4)));
      objects.push({
        id,
        kind: "point",
        seriesId: s.id,
        rowRef,
        label: `${name}${shared > 1 ? ` · ${s.title}` : ""}: ${shown(summary.mean)}${limits ? ` (${shown(limits[0])} to ${shown(limits[1])})` : ""}`,
        bbox: { x: at - style.sizePt - 2, y: y - style.sizePt - 2, w: style.sizePt * 2 + 4, h: style.sizePt * 2 + 4 },
      });
    }
  });
  if (!data.series.some((s) => s.groups.some((g) => g.summary)) && !data.notice) warnings.push("Enter numbers in the table to draw the estimates.");

  primitives.push({ kind: "line", x1: plot.x, y1: bottom, x2: plot.x + plot.w, y2: bottom, stroke: ink, strokeWidth: 1.35, ...below });
  for (const t of ticks) {
    primitives.push({ kind: "line", x1: t.pos, y1: bottom, x2: t.pos, y2: bottom + 5, stroke: ink, strokeWidth: 1.15, ...below });
    primitives.push({ kind: "text", x: t.pos, y: bottom + 15, text: t.label, ...font, fontSize: Math.max(7, size - 1), fill: "#334155", anchor: "middle", baseline: "alphabetic", ...below });
  }
  if (axis.title.trim())
    primitives.push({ kind: "text", x: plot.x + plot.w / 2, y: h - 10, text: axis.title, ...font, fontSize: size, fontWeight: 600, fill: "#0f172a", anchor: "middle", baseline: "alphabetic", ...below });
  objects.push({ id: "axis:x", kind: "xAxis", label: `Value axis (${axis.scale})`, bbox: { x: plot.x, y: bottom - 2, w: plot.w, h: h - bottom } });

  const every = Math.ceil((size + 1) / step);
  const room = Math.max(3, Math.floor((wide - 6) / (size * 0.54)));
  data.categories.forEach((c, i) => {
    if (i % every) return;
    primitives.push({ kind: "text", x: plot.x - 8, y: plot.y + (i + 0.5) * step, text: c.length > room ? c.slice(0, room - 1) + "…" : c, ...font, fontSize: size, fill: "#334155", anchor: "end", baseline: "middle", ...beside });
  });
  if (every > 1) warnings.push("Make the graph taller to name every row.");
  if (side.trim())
    primitives.push({ kind: "text", x: size, y: plot.y + plot.h / 2, text: side, ...font, fontSize: size, fontWeight: 600, fill: "#0f172a", anchor: "middle", baseline: "middle", rotateDeg: -90, ...beside });
  objects.push({ id: "axis:y", kind: "yAxis", label: "Names", bbox: { x: 2, y: plot.y, w: plot.x - 4, h: plot.h } });

  if (legend) {
    const at = plot.x + plot.w + 14;
    data.series.forEach((s, i) => {
      const y = plot.y + 14 + i * 18;
      const { color } = seriesStyleFor(def, s.id, i);
      const tag = { objectId: `series:${s.id}`, objectKind: "legend" as const };
      primitives.push({ kind: "rect", x: at, y: y - 5, w: 10, h: 10, rx: 2, fill: color, ...tag });
      primitives.push({ kind: "text", x: at + 15, y, text: s.title.length > 14 ? s.title.slice(0, 13) + "…" : s.title, ...font, fontSize: Math.max(7, size - 1), fill: ink, anchor: "start", baseline: "middle", ...tag });
    });
    objects.push({ id: "legend", kind: "legend", label: "Legend", bbox: { x: at - 4, y: plot.y, w: 100, h: data.series.length * 18 + 8 } });
  }
  return { widthPt: w, heightPt: h, plotRect: plot, primitives, objects, xAxisSegments: x.segments, yAxisSegments: [], warnings };
}

type Tick = { value: number; pos: number; label: string; minor?: boolean };
/** Ratios span little more than a decade, so a logarithmic axis also gets marks such as 0.5 and 2. */
function ticksOf(own: Tick[], scale: AxisScale, lo: number, hi: number, map: (v: number) => number | null): Tick[] {
  const main = own.filter((t) => !t.minor && t.label);
  if (scale !== "log10" || hi / lo > 300) return main;
  const ticks: Tick[] = [];
  for (let p = Math.floor(Math.log10(lo)); p <= Math.ceil(Math.log10(hi)); p++)
    for (const m of hi / lo > 30 ? [1, 3] : hi / lo > 4 ? [1, 2, 5] : [1, 1.2, 1.5, 2, 3, 4, 5, 6, 8]) {
      const value = Number((m * 10 ** p).toPrecision(6));
      const pos = value >= lo && value <= hi ? map(value) : null;
      if (pos !== null) ticks.push({ value, pos, label: String(value) });
    }
  return ticks.length > 1 ? ticks : main;
}
