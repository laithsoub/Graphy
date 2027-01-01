// Pure TypeScript vector scene generator for Phase 3 graphs.
// Zero off-the-shelf chart libraries; emits explicit Office-point primitives
// ready for both interactive SVG rendering and Phase 5 EMF/OLE export.

import type {
  AxisBreak,
  AxisScale,
  AxisSpec,
  ErrorBarMode,
  GraphDataPayload,
  GraphDefinition,
  GraphPoint,
  GroupSummary,
  MarkerShape,
  ResolvedSignificanceBracket,
  SeriesStyle,
} from "../model";
import { draw, heatMap, SCHEMES } from "./drawings.ts";
import { forest } from "./forest.ts";

export type RowRef = {
  tableId: string;
  row: number;
  col: number;
  rowId: string;
  seriesTitle: string;
  xLabel: string;
  yValue: number;
  excluded: boolean;
};

export type ObjectKind =
  | "title"
  | "xAxis"
  | "yAxis"
  | "rightAxis"
  | "legend"
  | "series"
  | "point"
  | "curve"
  | "hook"
  | "bracket"
  | "guide"
  | "drawing";

export type BBox = {
  x: number;
  y: number;
  w: number;
  h: number;
};

export type VectorPrimitive =
  | {
      kind: "rect";
      x: number;
      y: number;
      w: number;
      h: number;
      rx?: number;
      fill?: string;
      fillOpacity?: number;
      stroke?: string;
      strokeWidth?: number;
      strokeDasharray?: string;
      objectId?: string;
      objectKind?: ObjectKind;
      rowRef?: RowRef;
      clip?: boolean;
    }
  | {
      kind: "line";
      x1: number;
      y1: number;
      x2: number;
      y2: number;
      stroke: string;
      strokeWidth: number;
      strokeOpacity?: number;
      strokeDasharray?: string;
      objectId?: string;
      objectKind?: ObjectKind;
      rowRef?: RowRef;
      clip?: boolean;
    }
  | {
      kind: "circle";
      cx: number;
      cy: number;
      r: number;
      fill?: string;
      fillOpacity?: number;
      stroke?: string;
      strokeWidth?: number;
      objectId?: string;
      objectKind?: ObjectKind;
      rowRef?: RowRef;
      clip?: boolean;
    }
  | {
      kind: "polygon";
      points: [number, number][];
      fill?: string;
      fillOpacity?: number;
      stroke?: string;
      strokeWidth?: number;
      objectId?: string;
      objectKind?: ObjectKind;
      rowRef?: RowRef;
      clip?: boolean;
    }
  | {
      kind: "path";
      d: string;
      fill?: string;
      fillOpacity?: number;
      stroke?: string;
      strokeWidth?: number;
      strokeOpacity?: number;
      strokeDasharray?: string;
      objectId?: string;
      objectKind?: ObjectKind;
      rowRef?: RowRef;
      clip?: boolean;
    }
  | {
      kind: "text";
      x: number;
      y: number;
      text: string;
      fontFamily: string;
      fontSize: number;
      fontWeight?: number;
      fill: string;
      anchor?: "start" | "middle" | "end";
      baseline?: "alphabetic" | "middle" | "hanging";
      rotateDeg?: number;
      italic?: boolean;
      objectId?: string;
      objectKind?: ObjectKind;
      clip?: boolean;
    };

export type SelectableObject = {
  id: string;
  kind: ObjectKind;
  label: string;
  bbox: BBox;
  seriesId?: string;
  hookId?: string;
  bracketId?: string;
  drawingId?: string;
  guideId?: string;
  rowRef?: RowRef;
};

export type AxisSegment = {
  domainStart: number;
  domainEnd: number;
  pixelStart: number;
  pixelEnd: number;
};

export type VectorScene = {
  widthPt: number;
  heightPt: number;
  plotRect: BBox;
  primitives: VectorPrimitive[];
  objects: SelectableObject[];
  xAxisSegments: AxisSegment[];
  yAxisSegments: AxisSegment[];
  warnings: string[];
};

const FALLBACK_PALETTE = SCHEMES.Graphy;

const FALLBACK_SHAPES: MarkerShape[] = [
  "circle",
  "square",
  "triangle",
  "diamond",
];

function scaleTransform(val: number, scale: AxisScale): number | null {
  if (!Number.isFinite(val)) return null;
  if (scale === "linear") return val;
  if (val <= 0) return null;
  return scale === "log10" ? Math.log10(val) : Math.log2(val);
}

function niceStep(span: number, targetTicks: number): number {
  if (!Number.isFinite(span) || span <= 0) return 1;
  const raw = span / Math.max(2, targetTicks);
  const exp = Math.floor(Math.log10(raw));
  const frac = raw / Math.pow(10, exp);
  let nice = 1;
  if (frac <= 1.2) nice = 1;
  else if (frac <= 2.5) nice = 2;
  else if (frac <= 5.5) nice = 5;
  else nice = 10;
  return nice * Math.pow(10, exp);
}

const raised = (power: number) =>
  String(power).replace(/./g, (c) => "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"["-0123456789".indexOf(c)]);
export function formatTickValue(
  v: number,
  scale: AxisScale,
  isDate = false,
): string {
  if (isDate && scale === "linear") {
    const ms = Math.round(v) * 86_400_000;
    const d = new Date(ms);
    if (!Number.isNaN(d.getTime())) {
      return d.toISOString().slice(0, 10);
    }
  }
  if (!Number.isFinite(v)) return "";
  if (Math.abs(v) < 1e-12) return "0";
  const abs = Math.abs(v);
  if (scale === "log10") {
    const p = Math.log10(v);
    if (Math.abs(p - Math.round(p)) < 1e-6) {
      const rp = Math.round(p);
      if (rp >= -3 && rp <= 4) return String(Number(Math.pow(10, rp).toPrecision(6)));
      return "10" + raised(rp);
    }
  }
  if (abs >= 1e7 || abs < 1e-4) {
    const [digits, power] = Number(v.toPrecision(5)).toExponential().split("e");
    return `${digits}×10${raised(Number(power))}`;
  }
  return Number(v.toPrecision(5)).toString();
}

export type AxisMapper = {
  scale: AxisScale;
  domainMin: number;
  domainMax: number;
  segments: AxisSegment[];
  breakGaps: { posA: number; posB: number }[];
  map: (val: number) => number | null;
  segmentIndexOf: (val: number) => number;
  ticks: { value: number; pos: number; label: string; minor?: boolean }[];
};

export function createAxisMapper(
  domainMin: number,
  domainMax: number,
  pixelStart: number,
  pixelEnd: number,
  spec: AxisSpec,
  isDate = false,
): AxisMapper {
  const scale = spec.scale;
  let lo = domainMin;
  let hi = domainMax;
  if (scale !== "linear") {
    lo = lo > 0 ? lo : 0.1;
    hi = hi > lo ? hi : lo * 10;
  } else if (hi <= lo) {
    hi = lo + 1;
  }

  // Keep only non-overlapping breaks strictly inside (lo, hi)
  const validBreaks: AxisBreak[] = [...(spec.breaks ?? [])]
    .filter(
      (b) =>
        Number.isFinite(b.start) &&
        Number.isFinite(b.end) &&
        b.start > lo &&
        b.end < hi &&
        b.start < b.end &&
        (scale === "linear" || b.start > 0),
    )
    .sort((a, b) => a.start - b.start);

  const nonOverlapping: AxisBreak[] = [];
  for (const b of validBreaks) {
    const prev = nonOverlapping[nonOverlapping.length - 1];
    if (!prev || b.start > prev.end) {
      nonOverlapping.push(b);
    }
  }

  const rawSegments: { start: number; end: number; gapAfter: number }[] = [];
  let cursor = lo;
  for (const b of nonOverlapping) {
    rawSegments.push({ start: cursor, end: b.start, gapAfter: b.gapPt || 10 });
    cursor = b.end;
  }
  rawSegments.push({ start: cursor, end: hi, gapAfter: 0 });

  const totalSpanPx = Math.abs(pixelEnd - pixelStart);
  const dir = pixelEnd >= pixelStart ? 1 : -1;
  const maxGapSum = totalSpanPx * 0.35;
  const requestedGapSum = rawSegments.reduce((s, seg) => s + seg.gapAfter, 0);
  const gapScale =
    requestedGapSum > maxGapSum && requestedGapSum > 0
      ? maxGapSum / requestedGapSum
      : 1;
  const actualGapSum = requestedGapSum * gapScale;
  const usablePx = Math.max(10, totalSpanPx - actualGapSum);

  const tSpans = rawSegments.map((seg) => {
    const t0 = scaleTransform(seg.start, scale) ?? 0;
    const t1 = scaleTransform(seg.end, scale) ?? t0 + 1;
    return Math.max(1e-9, t1 - t0);
  });
  const totalT = tSpans.reduce((a, b) => a + b, 0);

  const segments: AxisSegment[] = [];
  const breakGaps: { posA: number; posB: number }[] = [];
  let pxCursor = pixelStart;

  for (let i = 0; i < rawSegments.length; i++) {
    const segLen = usablePx * (tSpans[i] / totalT);
    const pStart = pxCursor;
    const pEnd = pxCursor + dir * segLen;
    segments.push({
      domainStart: rawSegments[i].start,
      domainEnd: rawSegments[i].end,
      pixelStart: pStart,
      pixelEnd: pEnd,
    });
    pxCursor = pEnd;
    if (i < rawSegments.length - 1) {
      const gap = rawSegments[i].gapAfter * gapScale;
      const gapStart = pxCursor;
      const gapEnd = pxCursor + dir * gap;
      breakGaps.push({ posA: gapStart, posB: gapEnd });
      pxCursor = gapEnd;
    }
  }

  function segmentIndexOf(val: number): number {
    const tv = scaleTransform(val, scale);
    if (tv === null) return -1;
    for (let i = 0; i < segments.length; i++) {
      const s = segments[i];
      const eps = (s.domainEnd - s.domainStart) * 1e-9;
      if (val >= s.domainStart - eps && val <= s.domainEnd + eps) {
        return i;
      }
    }
    return -1;
  }

  function map(val: number): number | null {
    const idx = segmentIndexOf(val);
    if (idx < 0) return null;
    const s = segments[idx];
    const t0 = scaleTransform(s.domainStart, scale)!;
    const t1 = scaleTransform(s.domainEnd, scale)!;
    const tv = scaleTransform(val, scale)!;
    const frac = t1 > t0 ? (tv - t0) / (t1 - t0) : 0;
    return s.pixelStart + frac * (s.pixelEnd - s.pixelStart);
  }

  // Generate ticks per segment
  const ticks: { value: number; pos: number; label: string; minor?: boolean }[] = [];
  for (const seg of segments) {
    const segPx = Math.abs(seg.pixelEnd - seg.pixelStart);
    const target = Math.max(2, Math.min(7, Math.round(segPx / 52)));
    if (scale === "linear") {
      const step = niceStep(seg.domainEnd - seg.domainStart, target);
      const first = Math.ceil(seg.domainStart / step - 1e-9) * step;
      for (let v = first; v <= seg.domainEnd + step * 1e-6; v += step) {
        if (v < seg.domainStart - step * 1e-6) continue;
        const pos = map(v);
        if (pos !== null) {
          ticks.push({
            value: v,
            pos,
            label: formatTickValue(v, scale, isDate),
          });
        }
      }
    } else if (scale === "log10") {
      const p0 = Math.floor(Math.log10(seg.domainStart));
      const p1 = Math.ceil(Math.log10(seg.domainEnd));
      for (let p = p0; p <= p1; p++) {
        const base = Math.pow(10, p);
        const pos = map(base);
        if (pos !== null) {
          ticks.push({
            value: base,
            pos,
            label: formatTickValue(base, scale, false),
          });
        }
        // Minor ticks 2..9 inside decade
        if (p1 - p0 <= 6) {
          for (let m = 2; m <= 9; m++) {
            const mv = m * base;
            const mpos = map(mv);
            if (mpos !== null) {
              ticks.push({ value: mv, pos: mpos, label: "", minor: true });
            }
          }
        }
      }
      if (ticks.filter((t) => !t.minor).length < 2) {
        for (const edge of [seg.domainStart, seg.domainEnd]) {
          const pos = map(edge);
          if (pos !== null) {
            ticks.push({
              value: edge,
              pos,
              label: formatTickValue(edge, scale, false),
            });
          }
        }
      }
    } else {
      // log2
      const p0 = Math.floor(Math.log2(seg.domainStart));
      const p1 = Math.ceil(Math.log2(seg.domainEnd));
      const stride = Math.max(1, Math.ceil((p1 - p0) / Math.max(2, target)));
      for (let p = p0; p <= p1; p += stride) {
        const base = Math.pow(2, p);
        const pos = map(base);
        if (pos !== null) {
          ticks.push({
            value: base,
            pos,
            label: formatTickValue(base, scale, false),
          });
        }
      }
    }
  }

  return {
    scale,
    domainMin: lo,
    domainMax: hi,
    segments,
    breakGaps,
    map,
    segmentIndexOf,
    ticks,
  };
}

/** Prism's GP style: more digits only where they matter. */
export function pText(p: number) {
  return p < 0.0001 ? "P < 0.0001" : `P = ${p.toFixed(4)}`;
}
const BRACKET_ROW = 20;
/** Height a stack of brackets needs when overlapping ones sit on separate levels. */
function bracketLift(data: GraphDataPayload) {
  const width = Math.max(1, data.series.length);
  const at = (group: number, id?: string | null) =>
    group * width + Math.max(0, data.series.findIndex((s) => s.id === id));
  const levels: [number, number][][] = [];
  let most = 0;
  for (const b of data.resolvedBrackets ?? []) {
    const ends = [at(b.groupA, b.seriesA), at(b.groupB, b.seriesB)];
    const [from, to] = [Math.min(...ends), Math.max(...ends)];
    let level = levels.findIndex((taken) => taken.every(([x, y]) => to <= x || from >= y));
    if (level < 0) level = levels.push([]) - 1;
    levels[level].push([from, to]);
    most = Math.max(most, b.yOffsetPt + level * BRACKET_ROW);
  }
  return most;
}
const plainAxis: AxisSpec = { title: "", scale: "linear", min: null, max: null, breaks: [], showGrid: false };
/** Data sets drawn against the right axis. One must stay on the left. */
export function rightSeries(data: GraphDataPayload, def: GraphDefinition) {
  if (!canSplitAxes(data, def)) return [];
  const right = data.series.filter((s) => def.seriesStyles[s.id]?.rightAxis);
  return right.length < data.series.length ? right : [];
}
export function canSplitAxes(data: GraphDataPayload, def: GraphDefinition) {
  return (
    data.series.length > 1 &&
    ["xy", "column", "grouped"].includes(data.schemaKind) &&
    !["pie", "donut", "heatMap", "stackedBar"].includes(def.plotType)
  );
}
const bracketLabel = (br: ResolvedSignificanceBracket, def: GraphDefinition) =>
  def.pValueLabels && br.resultSlot && br.pValue != null ? pText(br.pValue) : br.label;

export function errorDelta(summary: GroupSummary, mode: ErrorBarMode): [number, number] | null {
  if (mode === "none") return null;
  if (
    typeof summary.errorLow === "number" &&
    typeof summary.errorHigh === "number" &&
    Number.isFinite(summary.errorLow) &&
    Number.isFinite(summary.errorHigh)
  ) {
    return [summary.mean - summary.errorLow, summary.mean + summary.errorHigh];
  }
  if (summary.n < 2) return null;
  if (mode === "sd") return [summary.mean - summary.sd, summary.mean + summary.sd];
  if (mode === "sem") return [summary.mean - summary.sem, summary.mean + summary.sem];
  if (mode === "ci95") return [summary.mean - summary.ci95, summary.mean + summary.ci95];
  if (mode === "range") return [summary.min, summary.max];
  return null;
}

export function seriesStyleFor(
  def: GraphDefinition,
  seriesId: string,
  index: number,
): SeriesStyle {
  const existing = def.seriesStyles?.[seriesId];
  if (existing) return existing;
  return {
    color: FALLBACK_PALETTE[index % FALLBACK_PALETTE.length],
    shape: FALLBACK_SHAPES[index % FALLBACK_SHAPES.length],
    sizePt: 4.5,
    lineWidthPt: 1.75,
    fillOpacity: 0.78,
    showLine: false,
  };
}

export function addMarker(
  primitives: VectorPrimitive[],
  cx: number,
  cy: number,
  r: number,
  shape: MarkerShape,
  color: string,
  fillOpacity: number,
  excluded: boolean,
  objectId: string,
  rowRef: RowRef,
) {
  const fill = excluded ? "#ffffff" : color;
  const stroke = excluded ? "#b74043" : "#ffffff";
  const strokeWidth = excluded ? 1.2 : 0.8;
  const opacity = excluded ? 0.95 : fillOpacity;

  if (shape === "circle") {
    primitives.push({
      kind: "circle",
      cx,
      cy,
      r,
      fill,
      fillOpacity: opacity,
      stroke,
      strokeWidth,
      objectId,
      objectKind: "point",
      rowRef,
      clip: true,
    });
  } else if (shape === "square") {
    primitives.push({
      kind: "rect",
      x: cx - r,
      y: cy - r,
      w: r * 2,
      h: r * 2,
      fill,
      fillOpacity: opacity,
      stroke,
      strokeWidth,
      objectId,
      objectKind: "point",
      rowRef,
      clip: true,
    });
  } else if (shape === "triangle") {
    const h = r * 1.2;
    primitives.push({
      kind: "polygon",
      points: [
        [cx, cy - h],
        [cx + h, cy + r],
        [cx - h, cy + r],
      ],
      fill,
      fillOpacity: opacity,
      stroke,
      strokeWidth,
      objectId,
      objectKind: "point",
      rowRef,
      clip: true,
    });
  } else {
    const d = r * 1.25;
    primitives.push({
      kind: "polygon",
      points: [
        [cx, cy - d],
        [cx + d, cy],
        [cx, cy + d],
        [cx - d, cy],
      ],
      fill,
      fillOpacity: opacity,
      stroke,
      strokeWidth,
      objectId,
      objectKind: "point",
      rowRef,
      clip: true,
    });
  }

  if (excluded) {
    const k = r * 0.7;
    primitives.push(
      {
        kind: "line",
        x1: cx - k,
        y1: cy - k,
        x2: cx + k,
        y2: cy + k,
        stroke: "#b74043",
        strokeWidth: 1.1,
        objectId,
        objectKind: "point",
        clip: true,
      },
      {
        kind: "line",
        x1: cx - k,
        y1: cy + k,
        x2: cx + k,
        y2: cy - k,
        stroke: "#b74043",
        strokeWidth: 1.1,
        objectId,
        objectKind: "point",
        clip: true,
      },
    );
  }
}

// Events at a time share the risk set with observations censored at that time.
export function survivalSteps(points: GraphPoint[]) {
  const sorted = points.filter((p) => !p.excluded).sort((a, b) => a.x - b.x);
  const steps: { time: number; probability: number; censored: GraphPoint[] }[] =
    [];
  let probability = 1;
  for (let i = 0; i < sorted.length;) {
    const time = sorted[i].x;
    const atRisk = sorted.length - i;
    const censored: GraphPoint[] = [];
    let events = 0;
    while (i < sorted.length && sorted[i].x === time) {
      const pt = sorted[i++];
      if (pt.y === 1) events++;
      else censored.push(pt);
    }
    probability *= (atRisk - events) / atRisk;
    steps.push({ time, probability, censored });
  }
  return steps;
}

export function buildVectorScene(
  data: GraphDataPayload,
  def: GraphDefinition = data.definition,
): VectorScene {
  const scene =
    def.plotType === "heatMap" ? heatMap(data, def) : def.plotType === "forest" ? forest(data, def) : plotScene(data, def);
  if (data.notice)
    scene.primitives.push({
      kind: "text",
      x: scene.widthPt / 2,
      y: scene.heightPt / 2,
      text: data.notice,
      fontFamily: def.fontFamily,
      fontSize: def.fontSizePt,
      fill: "#64748b",
      anchor: "middle",
      baseline: "middle",
    });
  const drawn = draw(def, scene.widthPt, scene.heightPt);
  scene.primitives.push(...drawn.primitives);
  scene.objects.push(...drawn.objects);
  return scene;
}

/** Reference lines of a graph: those of its result, then those added by hand. */
export const guidesOf = (data: GraphDataPayload, def: GraphDefinition) => [
  ...(def.showGuides === false ? [] : (data.guides ?? [])),
  ...(def.guides ?? []),
];

/** Axes that can carry a reference line. None on graphs without a value axis. */
export function guideAxes(data: GraphDataPayload, def: GraphDefinition): ("x" | "y")[] {
  const numeric = ["xy", "multipleVariables", "result"].includes(data.schemaKind);
  if (["pie", "donut", "heatMap"].includes(def.plotType) || data.schemaKind === "survival") return [];
  if (def.plotType === "forest") return [data.schemaKind === "result" ? "x" : "y"];
  return numeric ? ["y", "x"] : ["y"];
}

function plotScene(data: GraphDataPayload, def: GraphDefinition): VectorScene {
  const widthPt = Math.max(200, def.widthPt || 540);
  const heightPt = Math.max(140, def.heightPt || 350);
  const fontFamily = def.fontFamily || "Inter Variable, Inter, sans-serif";
  const fontSize = def.fontSizePt || 11;
  const warnings: string[] = [];

  const survival = data.schemaKind === "survival";
  if (survival) {
    // The Kaplan–Meier view has fixed probability bounds and a continuous time axis.
    def = {
      ...def,
      xAxis: { ...def.xAxis, scale: "linear", min: 0, max: null, breaks: [] },
      yAxis: { ...def.yAxis, scale: "linear", min: 0, max: 1, breaks: [] },
    };
  }
  const isXyNumeric = data.schemaKind === "xy" || data.schemaKind === "multipleVariables" || data.schemaKind === "result" || survival;
  const isDateX = isXyNumeric && data.xScaleKind === "date";
  const hasLegend =
    def.showLegend &&
    (data.series.length > 1 || def.plotType === "pie" || def.plotType === "donut");
  const hasBrackets = (data.resolvedBrackets?.length ?? 0) > 0;

  // Long names widen the legend, up to a third of the figure.
  const letter = Math.max(8.5, fontSize - 1) * 0.56;
  const longest = Math.max(0, ...data.series.map((s) => s.title.length));
  const legendRoom = Math.max(116, Math.min(widthPt / 3, longest * letter + 42));
  const legendLetters = Math.max(14, Math.floor((legendRoom - 34) / letter));
  const marginTop = (def.title.trim() ? 36 : 18) + (hasBrackets ? 36 : 0);
  const marginBottom = def.xAxis.title.trim() ? 54 : 38;
  const marginLeft = def.yAxis.title.trim() ? 66 : 52;
  const onRight = new Set(rightSeries(data, def).map((s) => s.id));
  const rightSpec: AxisSpec = { ...plainAxis, ...def.rightAxis };
  const rightRoom = onRight.size ? (rightSpec.title.trim() ? 56 : 44) : 0;
  const marginRight = (hasLegend ? legendRoom : 22) + (rightRoom && (hasLegend ? rightRoom : rightRoom - 8));

  const plotRect: BBox = {
    x: marginLeft,
    y: marginTop,
    w: Math.max(80, widthPt - marginLeft - marginRight),
    h: Math.max(60, heightPt - marginTop - marginBottom),
  };

  const primitives: VectorPrimitive[] = [];
  const objects: SelectableObject[] = [];

  // Crisp paper background
  primitives.push({
    kind: "rect",
    x: 0,
    y: 0,
    w: widthPt,
    h: heightPt,
    fill: "#ffffff",
  });

  // Dedicated Pie chart renderer (Parts of whole or any categorical table switched to pie)
  if (def.plotType === "pie" || def.plotType === "donut") {
    const hole = def.plotType === "donut" ? 0.56 : 0;
    const sliceColor = (i: number) =>
      def.seriesStyles["slice:" + i]?.color ??
      FALLBACK_PALETTE[i % FALLBACK_PALETTE.length];
    const sliceSource = data.series[0];
    const slices = (sliceSource?.points ?? []).filter(
      (p) => !p.excluded && Number.isFinite(p.y) && p.y > 0,
    );
    const total = slices.reduce((acc, p) => acc + p.y, 0);
    const pieMarginTop = def.title.trim() ? 42 : 20;
    const piePlot: BBox = {
      x: 20,
      y: pieMarginTop,
      w: Math.max(80, widthPt - (hasLegend ? 136 : 40)),
      h: Math.max(80, heightPt - pieMarginTop - 22),
    };
    const cx = piePlot.x + piePlot.w / 2;
    const cy = piePlot.y + piePlot.h / 2;
    const radius = Math.max(28, Math.min(piePlot.w, piePlot.h) * 0.42);

    if (def.title.trim()) {
      primitives.push({
        kind: "text",
        x: widthPt / 2,
        y: 20,
        text: def.title,
        fontFamily,
        fontSize: fontSize + 3,
        fontWeight: 680,
        fill: "#0f172a",
        anchor: "middle",
        baseline: "middle",
        objectId: "title",
        objectKind: "title",
      });
      objects.push({
        id: "title",
        kind: "title",
        label: `Title: ${def.title}`,
        bbox: { x: widthPt * 0.15, y: 6, w: widthPt * 0.7, h: 26 },
      });
    }

    if (total > 0) {
      let angle = -Math.PI / 2;
      for (let i = 0; i < slices.length; i++) {
        const pt = slices[i];
        const frac = pt.y / total;
        const sweep = frac * Math.PI * 2;
        const endAngle = angle + sweep;
        const color = sliceColor(i);
        const ptId = `pt:${data.sourceId}:${pt.row}:${pt.col}`;
        const rowRef: RowRef = {
          tableId: data.sourceId,
          row: pt.row,
          col: pt.col,
          rowId: pt.rowId,
          seriesTitle: pt.label,
          xLabel: pt.label,
          yValue: pt.y,
          excluded: pt.excluded,
        };
        if (slices.length === 1 || frac >= 0.9999) {
          primitives.push({
            kind: "circle",
            cx,
            cy,
            r: radius,
            fill: color,
            fillOpacity: 0.88,
            stroke: "#ffffff",
            strokeWidth: 1.5,
            objectId: ptId,
            objectKind: "point",
            rowRef,
          });
          if (hole)
            primitives.push({ kind: "circle", cx, cy, r: radius * hole, fill: "#ffffff" });
        } else {
          const x1 = cx + radius * Math.cos(angle);
          const y1 = cy + radius * Math.sin(angle);
          const x2 = cx + radius * Math.cos(endAngle);
          const y2 = cy + radius * Math.sin(endAngle);
          const largeArc = sweep > Math.PI ? 1 : 0;
          const inner = radius * hole;
          const [ix1, iy1] = [cx + inner * Math.cos(endAngle), cy + inner * Math.sin(endAngle)];
          const [ix2, iy2] = [cx + inner * Math.cos(angle), cy + inner * Math.sin(angle)];
          const d = hole
            ? `M${x1.toFixed(2)},${y1.toFixed(2)} A${radius.toFixed(2)},${radius.toFixed(2)} 0 ${largeArc},1 ${x2.toFixed(2)},${y2.toFixed(2)} L${ix1.toFixed(2)},${iy1.toFixed(2)} A${inner.toFixed(2)},${inner.toFixed(2)} 0 ${largeArc},0 ${ix2.toFixed(2)},${iy2.toFixed(2)} Z`
            : `M${cx.toFixed(2)},${cy.toFixed(2)} L${x1.toFixed(2)},${y1.toFixed(2)} A${radius.toFixed(2)},${radius.toFixed(2)} 0 ${largeArc},1 ${x2.toFixed(2)},${y2.toFixed(2)} Z`;
          primitives.push({
            kind: "path",
            d,
            fill: color,
            fillOpacity: 0.88,
            stroke: "#ffffff",
            strokeWidth: 1.5,
            objectId: ptId,
            objectKind: "point",
            rowRef,
          });
        }
        const mid = angle + sweep / 2;
        const lx = cx + radius * (hole ? (1 + hole) / 2 : 0.65) * Math.cos(mid);
        const ly = cy + radius * (hole ? (1 + hole) / 2 : 0.65) * Math.sin(mid);
        if (frac >= 0.05) {
          primitives.push({
            kind: "text",
            x: lx,
            y: ly,
            text: `${(frac * 100).toFixed(1)}%`,
            fontFamily,
            fontSize: Math.max(8.5, fontSize - 1),
            fontWeight: 650,
            fill: "#ffffff",
            anchor: "middle",
            baseline: "middle",
            objectId: ptId,
            objectKind: "point",
          });
        }
        objects.push({
          id: ptId,
          kind: "point",
          label: `${pt.label} · ${pt.y} (${(frac * 100).toFixed(1)}%)`,
          bbox: { x: lx - 14, y: ly - 10, w: 28, h: 20 },
          rowRef,
        });
        angle = endAngle;
      }

      if (hasLegend) {
        const legX = widthPt - 116;
        const legY = piePlot.y + 6;
        const rowH = 18;
        for (let i = 0; i < slices.length; i++) {
          const pt = slices[i];
          const color = sliceColor(i);
          const y = legY + 10 + i * rowH;
          primitives.push(
            {
              kind: "rect",
              x: legX,
              y: y - 5,
              w: 10,
              h: 10,
              rx: 2,
              fill: color,
              fillOpacity: 0.88,
            },
            {
              kind: "text",
              x: legX + 15,
              y,
              text: `${pt.label.slice(0, 11)} (${((pt.y / total) * 100).toFixed(0)}%)`,
              fontFamily,
              fontSize: Math.max(8.5, fontSize - 1),
              fill: "#1e293b",
              anchor: "start",
              baseline: "middle",
            },
          );
        }
      }
    } else {
      warnings.push("Enter values above zero to draw the slices.");
    }

    for (const hook of data.resolvedHooks ?? []) {
      const hx = piePlot.x + hook.xFrac * piePlot.w;
      const hy = piePlot.y + hook.yFrac * piePlot.h;
      const textStr = `${hook.labelPrefix}${hook.formattedValue}`;
      const estW = Math.max(54, textStr.length * (fontSize * 0.56) + 16);
      const boxH = fontSize + 10;
      const hookObjId = `hook:${hook.id}`;
      primitives.push(
        {
          kind: "rect",
          x: hx - estW / 2,
          y: hy - boxH / 2,
          w: estW,
          h: boxH,
          rx: 4,
          fill: "#f0fdfa",
          stroke: "#0f766e",
          strokeWidth: 1,
          objectId: hookObjId,
          objectKind: "hook",
        },
        {
          kind: "text",
          x: hx,
          y: hy,
          text: textStr,
          fontFamily,
          fontSize: Math.max(8.5, fontSize - 1),
          fontWeight: 600,
          fill: "#115e59",
          anchor: "middle",
          baseline: "middle",
          objectId: hookObjId,
          objectKind: "hook",
        },
      );
      objects.push({
        id: hookObjId,
        kind: "hook",
        hookId: hook.id,
        label: `Linked value: ${textStr}`,
        bbox: { x: hx - estW / 2, y: hy - boxH / 2, w: estW, h: boxH },
      });
    }

    return {
      widthPt,
      heightPt,
      plotRect: piePlot,
      primitives,
      objects,
      xAxisSegments: [],
      yAxisSegments: [],
      warnings,
    };
  }

  // Compute data domains
  let xVals: number[] = [];
  let nonPositiveXSkipped = 0;
  let nonPositiveYSkipped = 0;
  for (const s of data.series)
    for (const pt of s.points) {
      if (!isXyNumeric || (survival && pt.excluded)) continue;
      if (def.xAxis.scale !== "linear" && pt.x <= 0) nonPositiveXSkipped++;
      else xVals.push(pt.x);
    }
  if (data.schemaKind === "result")
    for (const s of data.series)
      for (const g of s.groups) {
        const half = (data.binWidth ?? 0) / 2;
        xVals.push(g.x - half, g.x + half);
      }
  const guides = survival ? [] : guidesOf(data, def);
  for (const g of guides)
    if (g.axis === "x" && isXyNumeric && (def.xAxis.scale === "linear" || g.value > 0)) xVals.push(g.value);
  if (def.showCurve && isXyNumeric)
    for (const c of data.curves)
      for (const pt of c.points) if (def.xAxis.scale === "linear" || pt.x > 0) xVals.push(pt.x);
  if (nonPositiveXSkipped > 0) {
    warnings.push(
      `${nonPositiveXSkipped} point(s) with X ≤ 0 omitted on ${def.xAxis.scale} X axis.`,
    );
  }

  /** Range and pixels of one Y axis, from the data sets that use it. */
  const yMapper = (spec: AxisSpec, right: boolean): AxisMapper => {
    const linear = spec.scale === "linear";
    const shown = data.series.filter((s) => onRight.has(s.id) === right);
    const vals: number[] = [];
    const add = (v: number) => {
      if (Number.isFinite(v) && (linear || v > 0)) vals.push(v);
    };
    const stackedTotals: Record<number, number> = {};
    let skipped = 0;
    for (const s of shown) {
      for (const pt of s.points) {
        if (survival && pt.excluded) continue;
        if (!linear && pt.y <= 0) skipped++;
        else vals.push(pt.y);
      }
      for (const g of s.groups) {
        if (!g.summary) continue;
        if (def.plotType === "stackedBar")
          stackedTotals[g.categoryIndex] =
            (stackedTotals[g.categoryIndex] ?? 0) + Math.max(0, g.summary.mean);
        [g.summary.mean, g.summary.min, g.summary.max, ...(errorDelta(g.summary, def.errorBars) ?? [])].forEach(add);
        if (def.plotType === "violin") g.summary.kde.forEach(([ky]) => add(ky));
      }
    }
    Object.values(stackedTotals).forEach(add);
    if (!right) for (const g of guides) if (g.axis === "y") add(g.value);
    if (def.showCurve && isXyNumeric) {
      const titles = new Set(data.series.filter((s) => onRight.has(s.id)).map((s) => s.title));
      for (const c of data.curves) if (titles.has(c.seriesTitle) === right) c.points.forEach((pt) => add(pt.y));
    }
    if (skipped > 0) warnings.push(`${skipped} point(s) with Y ≤ 0 omitted on ${spec.scale} Y axis.`);

    const zeroBased = ["bar", "stackedBar", "area"].includes(def.plotType);
    let yMin = vals.length > 0 ? vals.reduce((a, b) => Math.min(a, b)) : linear ? 0 : 1;
    let yMax = vals.length > 0 ? vals.reduce((a, b) => Math.max(a, b)) : linear ? 10 : 100;
    if (linear) {
      if (zeroBased) {
        yMin = Math.min(0, yMin);
        yMax = Math.max(0, yMax);
      }
      const pad = (yMax - yMin || Math.abs(yMax) || 1) * 0.1;
      if (!(zeroBased && yMin === 0)) yMin -= pad;
      yMax += pad;
    } else {
      yMin = Math.max(1e-9, yMin * 0.75);
      yMax = Math.max(yMin * 2, yMax * 1.35);
    }
    // Leave room above the data for a stack of brackets.
    const lift = bracketLift(data) - 26;
    if (lift > 0 && linear) yMax = yMin + (yMax - yMin) / (1 - Math.min(0.6, lift / plotRect.h));
    if (spec.min != null && Number.isFinite(spec.min)) yMin = spec.min;
    if (spec.max != null && Number.isFinite(spec.max)) yMax = spec.max;
    if (yMax <= yMin) yMax = linear ? yMin + 1 : yMin * 10;
    return createAxisMapper(yMin, yMax, plotRect.y + plotRect.h, plotRect.y, spec, false);
  };
  const leftAxis = yMapper(def.yAxis, false);
  const rightAxis = onRight.size ? yMapper(rightSpec, true) : null;
  // The axis of the data set being drawn.
  let yAxis = leftAxis;
  let ySpec = def.yAxis;
  const useAxisOf = (seriesId?: string) => {
    const right = rightAxis && seriesId !== undefined && onRight.has(seriesId);
    yAxis = right ? rightAxis : leftAxis;
    ySpec = right ? rightSpec : def.yAxis;
    const base =
      ySpec.scale === "linear"
        ? Math.max(yAxis.domainMin, Math.min(yAxis.domainMax, 0))
        : yAxis.domainMin;
    baselinePy = yAxis.map(base) ?? plotRect.y + plotRect.h;
  };
  let baselinePy = plotRect.y + plotRect.h;
  useAxisOf();

  // X Domain
  const catCount = Math.max(1, data.categories.length);
  let xAxis: AxisMapper | null = null;
  if (isXyNumeric) {
    let xMin =
      xVals.length > 0
        ? xVals.reduce((a, b) => Math.min(a, b))
        : def.xAxis.scale === "linear"
          ? 0
          : 1;
    let xMax =
      xVals.length > 0
        ? xVals.reduce((a, b) => Math.max(a, b))
        : def.xAxis.scale === "linear"
          ? 10
          : 100;
    if (def.xAxis.scale === "linear") {
      const pad = (xMax - xMin || Math.abs(xMax) || 1) * 0.06;
      xMin -= pad;
      xMax += pad;
    } else {
      xMin = Math.max(1e-9, xMin * 0.75);
      xMax = Math.max(xMin * 2, xMax * 1.35);
    }
    if (def.xAxis.min != null && Number.isFinite(def.xAxis.min)) xMin = def.xAxis.min;
    if (def.xAxis.max != null && Number.isFinite(def.xAxis.max)) xMax = def.xAxis.max;
    if (xMax <= xMin) xMax = def.xAxis.scale === "linear" ? xMin + 1 : xMin * 10;

    xAxis = createAxisMapper(
      xMin,
      xMax,
      plotRect.x,
      plotRect.x + plotRect.w,
      def.xAxis,
      isDateX,
    );
  }

  const categoryCenter = (catIdx: number) =>
    plotRect.x + ((catIdx + 0.5) / catCount) * plotRect.w;
  const categorySlotWidth = plotRect.w / catCount;

  // Grid lines
  if (def.yAxis.showGrid) {
    for (const tick of yAxis.ticks) {
      if (tick.minor) continue;
      primitives.push({
        kind: "line",
        x1: plotRect.x,
        y1: tick.pos,
        x2: plotRect.x + plotRect.w,
        y2: tick.pos,
        stroke: "#e8edf3",
        strokeWidth: 0.75,
        strokeDasharray: "2,3",
      });
    }
  }
  if (def.xAxis.showGrid && xAxis) {
    for (const tick of xAxis.ticks) {
      if (tick.minor) continue;
      primitives.push({
        kind: "line",
        x1: tick.pos,
        y1: plotRect.y,
        x2: tick.pos,
        y2: plotRect.y + plotRect.h,
        stroke: "#e8edf3",
        strokeWidth: 0.75,
        strokeDasharray: "2,3",
      });
    }
  }

  // Subtle break bands in plot interior so breaks are unmistakable
  for (const gap of yAxis.breakGaps) {
    const top = Math.min(gap.posA, gap.posB);
    const h = Math.abs(gap.posB - gap.posA);
    primitives.push({
      kind: "rect",
      x: plotRect.x,
      y: top,
      w: plotRect.w,
      h,
      fill: "#f8fafc",
      stroke: "#cbd5e1",
      strokeWidth: 0.6,
      strokeDasharray: "3,3",
    });
  }
  if (xAxis) {
    for (const gap of xAxis.breakGaps) {
      const left = Math.min(gap.posA, gap.posB);
      const w = Math.abs(gap.posB - gap.posA);
      primitives.push({
        kind: "rect",
        x: left,
        y: plotRect.y,
        w,
        h: plotRect.h,
        fill: "#f8fafc",
        stroke: "#cbd5e1",
        strokeWidth: 0.6,
        strokeDasharray: "3,3",
      });
    }
  }

  // Tops of everything drawn, so brackets can stand above what they span
  const peaks: { x: number; y: number }[] = [];
  const bumpPeak = (x: number, y: number) => void peaks.push({ x, y });

  // Compute max bubble metric for bubble scaling
  let maxBubbleMetric = 1;
  if (def.plotType === "bubble") {
    for (const s of data.series) {
      for (const g of s.groups) {
        if (g.summary) {
          maxBubbleMetric = Math.max(
            maxBubbleMetric,
            g.summary.n,
            Math.abs(g.summary.mean),
          );
        }
      }
      for (const pt of s.points) {
        maxBubbleMetric = Math.max(maxBubbleMetric, Math.abs(pt.y));
      }
    }
  }

  // Helper to draw vector error bars clipped to valid scale domain
  const drawErrorBar = (
    cx: number,
    summary: GroupSummary,
    color: string,
    objectId: string,
  ) => {
    const bounds = errorDelta(summary, def.errorBars);
    if (!bounds) return;
    let [loVal, hiVal] = bounds;
    if (ySpec.scale !== "linear") {
      if (hiVal <= 0) return;
      loVal = Math.max(yAxis.domainMin, loVal);
    }
    const yLo = yAxis.map(loVal);
    const yHi = yAxis.map(hiVal);
    const yMean = yAxis.map(summary.mean);
    const cap = 4.5;
    if (yLo !== null && yHi !== null) {
      const segLo = yAxis.segmentIndexOf(loVal);
      const segHi = yAxis.segmentIndexOf(hiVal);
      if (segLo === segHi) {
        primitives.push(
          {
            kind: "line",
            x1: cx,
            y1: yLo,
            x2: cx,
            y2: yHi,
            stroke: color,
            strokeWidth: 1.3,
            objectId,
            objectKind: "series",
            clip: true,
          },
          {
            kind: "line",
            x1: cx - cap,
            y1: yHi,
            x2: cx + cap,
            y2: yHi,
            stroke: color,
            strokeWidth: 1.3,
            objectId,
            objectKind: "series",
            clip: true,
          },
          {
            kind: "line",
            x1: cx - cap,
            y1: yLo,
            x2: cx + cap,
            y2: yLo,
            stroke: color,
            strokeWidth: 1.3,
            objectId,
            objectKind: "series",
            clip: true,
          },
        );
      } else {
        // Draw visible top cap and stem if split across an axis break
        primitives.push({
          kind: "line",
          x1: cx - cap,
          y1: yHi,
          x2: cx + cap,
          y2: yHi,
          stroke: color,
          strokeWidth: 1.3,
          objectId,
          objectKind: "series",
          clip: true,
        });
      }
      bumpPeak(cx, Math.min(yLo, yHi));
    } else if (yHi !== null && yMean !== null) {
      primitives.push(
        {
          kind: "line",
          x1: cx,
          y1: yMean,
          x2: cx,
          y2: yHi,
          stroke: color,
          strokeWidth: 1.3,
          objectId,
          objectKind: "series",
          clip: true,
        },
        {
          kind: "line",
          x1: cx - cap,
          y1: yHi,
          x2: cx + cap,
          y2: yHi,
          stroke: color,
          strokeWidth: 1.3,
          objectId,
          objectKind: "series",
          clip: true,
        },
      );
      bumpPeak(cx, yHi);
    }
  };

  // Render data series
  const seriesCount = Math.max(1, data.series.length);
  const groupedOffset = (
    catIdx: number,
    sIdx: number,
  ): { cx: number; slotW: number } => {
    if (
      (data.schemaKind === "grouped" || data.schemaKind === "contingency") &&
      def.plotType !== "stackedBar"
    ) {
      const clusterW = Math.min(categorySlotWidth * 0.78, 120);
      const subW = clusterW / seriesCount;
      const left = categoryCenter(catIdx) - clusterW / 2;
      return { cx: left + (sIdx + 0.5) * subW, slotW: subW * 0.84 };
    }
    return {
      cx: categoryCenter(catIdx),
      slotW: Math.min(categorySlotWidth * 0.58, 72),
    };
  };

  const stackedAccum: Record<number, number> = {};

  if (def.plotType === "beforeAfter" && !isXyNumeric) {
    // One line for each subject: a row of a column table, or a replicate of a grouped one.
    const subjects = new Map<string, [number, number][]>();
    data.series.forEach((s, sIdx) => {
      for (const p of s.points) {
        useAxisOf(s.id);
        const y = p.excluded ? null : yAxis.map(p.y);
        const key =
          data.schemaKind === "column" ? `${p.row}` : `${p.categoryIndex}:${p.replicateIndex}`;
        const path = subjects.get(key) ?? [];
        if (y !== null) path.push([groupedOffset(p.categoryIndex, sIdx).cx, y]);
        subjects.set(key, path);
      }
    });
    let pairs = 0;
    for (const path of subjects.values()) {
      if (path.length < 2) continue;
      pairs++;
      primitives.push({
        kind: "path",
        d: path.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(2)},${y.toFixed(2)}`).join(" "),
        fill: "none",
        stroke: "#64748b",
        strokeWidth: 1,
        clip: true,
      });
    }
    if (!pairs) warnings.push("Put the values of one subject in the same row to join them.");
  }

  for (let sIdx = 0; sIdx < data.series.length; sIdx++) {
    const s = data.series[sIdx];
    useAxisOf(s.id);
    const style = seriesStyleFor(def, s.id, sIdx);
    const seriesObjId = `series:${s.id}`;
    let minBx = Infinity,
      minBy = Infinity,
      maxBx = -Infinity,
      maxBy = -Infinity;
    const trackSeriesBox = (x: number, y: number, pad = 6) => {
      minBx = Math.min(minBx, x - pad);
      minBy = Math.min(minBy, y - pad);
      maxBx = Math.max(maxBx, x + pad);
      maxBy = Math.max(maxBy, y + pad);
    };

    if (survival && xAxis) {
      const steps = survivalSteps(s.points);
      if (!steps.length) {
        warnings.push(`${s.title} has no included observations.`);
        continue;
      }
      const startX = xAxis.map(0)!;
      const startY = yAxis.map(1)!;
      trackSeriesBox(startX, startY);
      let d = `M${startX},${startY}`;
      for (const step of steps) {
        const x = xAxis.map(step.time)!;
        const y = yAxis.map(step.probability)!;
        d += ` H${x.toFixed(3)} V${y.toFixed(3)}`;
        trackSeriesBox(x, y);
        if (!def.showPoints) continue;
        for (const pt of step.censored) {
          const id = `pt:${data.sourceId}:${pt.row}:${pt.col}`;
          const rowRef: RowRef = {
            tableId: data.sourceId,
            row: pt.row,
            col: pt.col,
            rowId: pt.rowId,
            seriesTitle: s.title,
            xLabel: String(pt.x),
            yValue: pt.y,
            excluded: false,
          };
          primitives.push({
            kind: "line",
            x1: x,
            x2: x,
            y1: y - style.sizePt,
            y2: y + style.sizePt,
            stroke: style.color,
            strokeWidth: 1.6,
            objectId: id,
            objectKind: "point",
            rowRef,
          });
          objects.push({
            id,
            kind: "point",
            seriesId: s.id,
            rowRef,
            label: `${s.title} · Censored at ${pt.x} · Row ${pt.row + 1}`,
            bbox: { x: x - 4, y: y - 6, w: 8, h: 12 },
          });
        }
      }
      primitives.push({
        kind: "path",
        d,
        fill: "none",
        stroke: style.color,
        strokeWidth: style.lineWidthPt,
        objectId: seriesObjId,
        objectKind: "series",
        clip: true,
      });
    } else if (isXyNumeric && xAxis) {
      // XY plots: Scatter, Bubble, Bar (binned/sticks), Box/Violin fallback on replicate X
      if (def.plotType === "bar") {
        // Bars of a histogram touch. Others leave room between X values.
        const bin = data.binWidth && def.xAxis.scale === "linear" ? data.binWidth : null;
        const gap = bin ? 0 : 1.5;
        const barW = bin
          ? Math.max(0.5, (bin / (xAxis.domainMax - xAxis.domainMin)) * plotRect.w / seriesCount)
          : Math.max(4, Math.min(18, plotRect.w / Math.max(6, s.groups.length * seriesCount * 1.8)));
        for (const g of s.groups) {
          if (!g.summary) continue;
          const cx = xAxis.map(g.x);
          const py = yAxis.map(g.summary.mean);
          if (cx === null || py === null) continue;
          const offset = (sIdx - (seriesCount - 1) / 2) * (barW + gap);
          const bx = cx + offset - barW / 2;
          const top = Math.min(py, baselinePy);
          const h = Math.max(1, Math.abs(baselinePy - py));
          primitives.push({
            kind: "rect",
            x: bx,
            y: top,
            w: barW,
            h,
            fill: style.color,
            fillOpacity: style.fillOpacity,
            stroke: bin ? "#ffffff" : style.color,
            strokeWidth: bin ? 0.7 : 1,
            objectId: seriesObjId,
            objectKind: "series",
            clip: true,
          });
          drawErrorBar(cx + offset, g.summary, "#1e293b", seriesObjId);
          trackSeriesBox(cx + offset, py, barW);
        }
      } else if (def.plotType === "bubble") {
        // Group-level bubbles for XY (size encodes replicate count / spread or |y|)
        const ptsByX = new Map<number, GraphPoint[]>();
        for (const pt of s.points) {
          if (!ptsByX.has(pt.x)) ptsByX.set(pt.x, []);
          ptsByX.get(pt.x)!.push(pt);
        }
        for (const g of s.groups) {
          if (!g.summary) continue;
          const cx = xAxis.map(g.x);
          const cy = yAxis.map(g.summary.mean);
          if (cx === null || cy === null) continue;
          const metric = g.summary.n > 1 ? Math.max(g.summary.sd, 1) : Math.abs(g.summary.mean);
          const r = 4.5 + 13.5 * Math.sqrt(Math.max(0, metric) / maxBubbleMetric);
          const repPt = ptsByX.get(g.x)?.[0];
          const ptId = repPt ? `pt:${data.sourceId}:${repPt.row}:${repPt.col}` : seriesObjId;
          const rowRef: RowRef | undefined = repPt
            ? {
                tableId: data.sourceId,
                row: repPt.row,
                col: repPt.col,
                rowId: repPt.rowId,
                seriesTitle: s.title,
                xLabel: formatTickValue(repPt.x, def.xAxis.scale, isDateX),
                yValue: g.summary.mean,
                excluded: repPt.excluded,
              }
            : undefined;
          primitives.push({
            kind: "circle",
            cx,
            cy,
            r,
            fill: style.color,
            fillOpacity: Math.min(0.65, style.fillOpacity),
            stroke: style.color,
            strokeWidth: 1.25,
            objectId: ptId,
            objectKind: rowRef ? "point" : "series",
            rowRef,
            clip: true,
          });
          if (rowRef) {
            objects.push({
              id: ptId,
              kind: "point",
              label: `${s.title} · Row ${rowRef.row + 1} (${rowRef.xLabel}, ${g.summary.mean.toPrecision(4)})`,
              bbox: { x: cx - r, y: cy - r, w: r * 2, h: r * 2 },
              seriesId: s.id,
              rowRef,
            });
          }
          drawErrorBar(cx, g.summary, "#1e293b", seriesObjId);
          trackSeriesBox(cx, cy, r);
        }
      } else {
        // Scatter (or Box/Violin on XY falls back cleanly to XY error-bar summary + points)
        const area = def.plotType === "area";
        if ((style.showLine || area) && s.groups.length >= 2) {
          const sorted = [...s.groups]
            .filter((g) => g.summary !== null)
            .sort((a, b) => a.x - b.x);
          let d = "";
          const edge: [number, number][] = [];
          let prevSegX = -1;
          let prevSegY = -1;
          for (const g of sorted) {
            const sx = xAxis.segmentIndexOf(g.x);
            const sy = yAxis.segmentIndexOf(g.summary!.mean);
            const px = xAxis.map(g.x);
            const py = yAxis.map(g.summary!.mean);
            if (px === null || py === null) {
              prevSegX = -1;
              continue;
            }
            const cmd = sx === prevSegX && sy === prevSegY ? "L" : "M";
            d += `${cmd}${px.toFixed(2)},${py.toFixed(2)} `;
            prevSegX = sx;
            prevSegY = sy;
            trackSeriesBox(px, py);
            if (area) edge.push([px, py]);
          }
          if (edge.length >= 2)
            primitives.push({
              kind: "polygon",
              points: [
                [edge[0][0], baselinePy],
                ...edge,
                [edge[edge.length - 1][0], baselinePy],
              ],
              fill: style.color,
              fillOpacity: style.fillOpacity * 0.45,
              objectId: seriesObjId,
              objectKind: "series",
              clip: true,
            });
          if (d) {
            primitives.push({
              kind: "path",
              d: d.trim(),
              fill: "none",
              stroke: style.color,
              strokeWidth: style.lineWidthPt,
              objectId: seriesObjId,
              objectKind: "series",
              clip: true,
            });
          }
        }
        // Group summary error bars
        for (const g of s.groups) {
          if (!g.summary) continue;
          const cx = xAxis.map(g.x);
          if (cx === null) continue;
          drawErrorBar(cx, g.summary, style.color, seriesObjId);
        }
      }

      // Individual clickable points (for Scatter or when showPoints enabled)
      // Never leave a data set without any mark.
      const always =
        data.schemaKind === "multipleVariables" ||
        (def.plotType === "scatter" && !style.showLine && !(def.showCurve && data.curves.length));
      if (def.showPoints || always) {
        for (const pt of s.points) {
          const cx = xAxis.map(pt.x);
          const cy = yAxis.map(pt.y);
          if (cx === null || cy === null) continue;
          const ptId = `pt:${data.sourceId}:${pt.row}:${pt.col}`;
          const rowRef: RowRef = {
            tableId: data.sourceId,
            row: pt.row,
            col: pt.col,
            rowId: pt.rowId,
            seriesTitle: s.title,
            xLabel: formatTickValue(pt.x, def.xAxis.scale, isDateX),
            yValue: pt.y,
            excluded: pt.excluded,
          };
          addMarker(
            primitives,
            cx,
            cy,
            style.sizePt,
            style.shape,
            style.color,
            style.fillOpacity,
            pt.excluded,
            ptId,
            rowRef,
          );
          objects.push({
            id: ptId,
            kind: "point",
            label: `${data.schemaKind === "multipleVariables" || data.schemaKind === "result" ? pt.label : s.title} · Row ${pt.row + 1} (${rowRef.xLabel}, ${Number(pt.y.toPrecision(5))})${pt.excluded ? " [Excluded]" : ""}`,
            bbox: {
              x: cx - style.sizePt - 2,
              y: cy - style.sizePt - 2,
              w: (style.sizePt + 2) * 2,
              h: (style.sizePt + 2) * 2,
            },
            seriesId: s.id,
            rowRef,
          });
          trackSeriesBox(cx, cy, style.sizePt);
        }
      }
    } else {
      // Categorical plots (Column / Grouped): Bar, Box, Violin, Scatter, Bubble
      for (const g of s.groups) {
        const { cx, slotW } = groupedOffset(g.categoryIndex, sIdx);
        const summary = g.summary;

        if (summary && def.plotType !== "beforeAfter") {
          if (def.plotType === "stackedBar") {
            const val = Math.max(0, summary.mean);
            const prevAcc = stackedAccum[g.categoryIndex] ?? 0;
            const nextAcc = prevAcc + val;
            stackedAccum[g.categoryIndex] = nextAcc;
            const py0 = yAxis.map(prevAcc);
            const py1 = yAxis.map(nextAcc);
            if (py0 !== null && py1 !== null && val > 0) {
              const top = Math.min(py0, py1);
              const h = Math.max(1, Math.abs(py0 - py1));
              const pt = s.points.find((p) => p.categoryIndex === g.categoryIndex);
              const rowRef: RowRef | undefined = pt
                ? {
                    tableId: data.sourceId,
                    row: pt.row,
                    col: pt.col,
                    rowId: pt.rowId,
                    seriesTitle: s.title,
                    xLabel: g.label,
                    yValue: pt.y,
                    excluded: pt.excluded,
                  }
                : undefined;
              primitives.push({
                kind: "rect",
                x: cx - slotW / 2,
                y: top,
                w: slotW,
                h,
                fill: style.color,
                fillOpacity: style.fillOpacity,
                stroke: "#ffffff",
                strokeWidth: 1,
                objectId: pt ? `pt:${data.sourceId}:${pt.row}:${pt.col}` : seriesObjId,
                objectKind: rowRef ? "point" : "series",
                rowRef,
                clip: true,
              });
              bumpPeak(cx, top);
              trackSeriesBox(cx, top, slotW / 2);
            }
          } else if (def.plotType === "bar") {
            const py = yAxis.map(summary.mean);
            if (py !== null) {
              const top = Math.min(py, baselinePy);
              const h = Math.max(1, Math.abs(baselinePy - py));
              primitives.push({
                kind: "rect",
                x: cx - slotW / 2,
                y: top,
                w: slotW,
                h,
                rx: 2,
                fill: style.color,
                fillOpacity: style.fillOpacity,
                stroke: style.color,
                strokeWidth: 1,
                objectId: seriesObjId,
                objectKind: "series",
                clip: true,
              });
              bumpPeak(cx, top);
              trackSeriesBox(cx, top, slotW / 2);
            }
            drawErrorBar(cx, summary, "#1e293b", seriesObjId);
          } else if (def.plotType === "box") {
            const yQ25 = yAxis.map(summary.q25);
            const yQ75 = yAxis.map(summary.q75);
            const yMed = yAxis.map(summary.median);
            const yMean = yAxis.map(summary.mean);
            const yWLo = yAxis.map(summary.whiskerLow);
            const yWHi = yAxis.map(summary.whiskerHigh);
            const boxW = slotW * 0.78;
            const capW = boxW * 0.48;

            if (yWLo !== null && yQ25 !== null && yAxis.segmentIndexOf(summary.whiskerLow) === yAxis.segmentIndexOf(summary.q25)) {
              primitives.push(
                {
                  kind: "line",
                  x1: cx,
                  y1: yQ25,
                  x2: cx,
                  y2: yWLo,
                  stroke: "#334155",
                  strokeWidth: 1.25,
                  objectId: seriesObjId,
                  objectKind: "series",
                  clip: true,
                },
                {
                  kind: "line",
                  x1: cx - capW / 2,
                  y1: yWLo,
                  x2: cx + capW / 2,
                  y2: yWLo,
                  stroke: "#334155",
                  strokeWidth: 1.25,
                  objectId: seriesObjId,
                  objectKind: "series",
                  clip: true,
                },
              );
            }
            if (yWHi !== null && yQ75 !== null && yAxis.segmentIndexOf(summary.whiskerHigh) === yAxis.segmentIndexOf(summary.q75)) {
              primitives.push(
                {
                  kind: "line",
                  x1: cx,
                  y1: yQ75,
                  x2: cx,
                  y2: yWHi,
                  stroke: "#334155",
                  strokeWidth: 1.25,
                  objectId: seriesObjId,
                  objectKind: "series",
                  clip: true,
                },
                {
                  kind: "line",
                  x1: cx - capW / 2,
                  y1: yWHi,
                  x2: cx + capW / 2,
                  y2: yWHi,
                  stroke: "#334155",
                  strokeWidth: 1.25,
                  objectId: seriesObjId,
                  objectKind: "series",
                  clip: true,
                },
              );
              bumpPeak(cx, yWHi);
            }
            if (yQ25 !== null && yQ75 !== null) {
              const top = Math.min(yQ25, yQ75);
              const h = Math.max(2, Math.abs(yQ25 - yQ75));
              primitives.push({
                kind: "rect",
                x: cx - boxW / 2,
                y: top,
                w: boxW,
                h,
                rx: 2,
                fill: style.color,
                fillOpacity: Math.min(0.68, style.fillOpacity),
                stroke: style.color,
                strokeWidth: 1.4,
                objectId: seriesObjId,
                objectKind: "series",
                clip: true,
              });
              bumpPeak(cx, top);
              trackSeriesBox(cx, top, boxW / 2);
            }
            if (yMed !== null) {
              primitives.push({
                kind: "line",
                x1: cx - boxW / 2,
                y1: yMed,
                x2: cx + boxW / 2,
                y2: yMed,
                stroke: "#0f172a",
                strokeWidth: 2,
                objectId: seriesObjId,
                objectKind: "series",
                clip: true,
              });
            }
            // Mean '+' crosshair
            if (yMean !== null) {
              primitives.push(
                {
                  kind: "line",
                  x1: cx - 3.2,
                  y1: yMean,
                  x2: cx + 3.2,
                  y2: yMean,
                  stroke: "#0f172a",
                  strokeWidth: 1.2,
                  objectId: seriesObjId,
                  objectKind: "series",
                  clip: true,
                },
                {
                  kind: "line",
                  x1: cx,
                  y1: yMean - 3.2,
                  x2: cx,
                  y2: yMean + 3.2,
                  stroke: "#0f172a",
                  strokeWidth: 1.2,
                  objectId: seriesObjId,
                  objectKind: "series",
                  clip: true,
                },
              );
            }
          } else if (def.plotType === "violin") {
            const halfW = slotW * 0.48;
            // Group KDE samples by Y-axis segment so violin splits cleanly across breaks
            const segBuckets = new Map<number, [number, number][]>();
            for (const [ky, dens] of summary.kde) {
              const segIdx = yAxis.segmentIndexOf(ky);
              const py = yAxis.map(ky);
              if (segIdx < 0 || py === null) continue;
              if (!segBuckets.has(segIdx)) segBuckets.set(segIdx, []);
              segBuckets.get(segIdx)!.push([py, dens]);
              bumpPeak(cx, py);
            }
            for (const bucket of segBuckets.values()) {
              if (bucket.length < 2) continue;
              const poly: [number, number][] = [];
              for (const [py, d] of bucket) {
                poly.push([cx - d * halfW, py]);
              }
              for (let i = bucket.length - 1; i >= 0; i--) {
                const [py, d] = bucket[i];
                poly.push([cx + d * halfW, py]);
              }
              primitives.push({
                kind: "polygon",
                points: poly,
                fill: style.color,
                fillOpacity: Math.min(0.55, style.fillOpacity),
                stroke: style.color,
                strokeWidth: 1.35,
                objectId: seriesObjId,
                objectKind: "series",
                clip: true,
              });
              trackSeriesBox(cx, bucket[0][0], halfW);
            }
            // Inner IQR bar + median dot
            const yQ25 = yAxis.map(summary.q25);
            const yQ75 = yAxis.map(summary.q75);
            const yMed = yAxis.map(summary.median);
            if (yQ25 !== null && yQ75 !== null && yAxis.segmentIndexOf(summary.q25) === yAxis.segmentIndexOf(summary.q75)) {
              primitives.push({
                kind: "line",
                x1: cx,
                y1: yQ25,
                x2: cx,
                y2: yQ75,
                stroke: "#1e293b",
                strokeWidth: 3.4,
                objectId: seriesObjId,
                objectKind: "series",
                clip: true,
              });
            }
            if (yMed !== null) {
              primitives.push({
                kind: "circle",
                cx,
                cy: yMed,
                r: 2.8,
                fill: "#ffffff",
                stroke: "#0f172a",
                strokeWidth: 1.2,
                objectId: seriesObjId,
                objectKind: "series",
                clip: true,
              });
            }
          } else if (def.plotType === "bubble") {
            const cy = yAxis.map(summary.mean);
            if (cy !== null) {
              const r =
                6 +
                16 *
                  Math.sqrt(
                    Math.max(0.05, Math.abs(summary.mean)) / maxBubbleMetric,
                  );
              primitives.push({
                kind: "circle",
                cx,
                cy,
                r,
                fill: style.color,
                fillOpacity: Math.min(0.62, style.fillOpacity),
                stroke: style.color,
                strokeWidth: 1.4,
                objectId: seriesObjId,
                objectKind: "series",
                clip: true,
              });
              bumpPeak(cx, cy - r);
              trackSeriesBox(cx, cy, r);
            }
            drawErrorBar(cx, summary, "#1e293b", seriesObjId);
          } else {
            // Categorical Scatter: summary crossbar + error bar
            const py = yAxis.map(summary.mean);
            if (py !== null) {
              primitives.push({
                kind: "line",
                x1: cx - slotW * 0.32,
                y1: py,
                x2: cx + slotW * 0.32,
                y2: py,
                stroke: "#0f172a",
                strokeWidth: 2,
                objectId: seriesObjId,
                objectKind: "series",
                clip: true,
              });
              bumpPeak(cx, py);
              trackSeriesBox(cx, py, slotW * 0.32);
            }
            drawErrorBar(cx, summary, "#1e293b", seriesObjId);
          }
        }

        // Individual beeswarm-staggered data points in this category (sorted by Y so close points don't overlap)
        const catPoints = s.points
          .filter((p) => p.categoryIndex === g.categoryIndex)
          .sort((a, b) => a.y - b.y || a.row - b.row);
        const showOverlayPoints =
          def.plotType !== "stackedBar" &&
          (def.showPoints ||
            def.plotType === "scatter" ||
            def.plotType === "beforeAfter");
        const jitterW =
          def.plotType === "beforeAfter" ? 0 : Math.min(slotW * 0.42, 24);
        for (let pIdx = 0; pIdx < catPoints.length; pIdx++) {
          const pt = catPoints[pIdx];
          const isOutlier =
            def.plotType === "box" &&
            summary !== null &&
            (pt.y < summary.whiskerLow || pt.y > summary.whiskerHigh);
          if (!showOverlayPoints && !isOutlier) continue;
          const cy = yAxis.map(pt.y);
          if (cy === null) continue;
          const lane = pIdx % 5;
          const laneOffset = [0, -0.58, 0.58, -1.0, 1.0][lane];
          const px = cx + (catPoints.length <= 1 ? 0 : laneOffset * jitterW);
          const ptId = `pt:${data.sourceId}:${pt.row}:${pt.col}`;
          const rowRef: RowRef = {
            tableId: data.sourceId,
            row: pt.row,
            col: pt.col,
            rowId: pt.rowId,
            seriesTitle: s.title,
            xLabel: g.label,
            yValue: pt.y,
            excluded: pt.excluded,
          };
          const ptColor =
            data.schemaKind === "nested"
              ? FALLBACK_PALETTE[pt.replicateIndex % FALLBACK_PALETTE.length]
              : def.plotType === "bar"
                ? "#1e293b"
                : style.color;
          addMarker(
            primitives,
            px,
            cy,
            def.plotType === "bar" ? Math.min(style.sizePt, 3.6) : style.sizePt,
            style.shape,
            ptColor,
            def.plotType === "bar" ? 0.85 : style.fillOpacity,
            pt.excluded,
            ptId,
            rowRef,
          );
          bumpPeak(cx, cy - style.sizePt);
          objects.push({
            id: ptId,
            kind: "point",
            label: `${s.title} (${g.label}) · Row ${pt.row + 1} = ${pt.y}${pt.excluded ? " [Excluded]" : ""}`,
            bbox: {
              x: px - style.sizePt - 2,
              y: cy - style.sizePt - 2,
              w: (style.sizePt + 2) * 2,
              h: (style.sizePt + 2) * 2,
            },
            seriesId: s.id,
            rowRef,
          });
        }
      }
    }

    if (Number.isFinite(minBx)) {
      objects.push({
        id: seriesObjId,
        kind: "series",
        label: `Series: ${s.title}`,
        seriesId: s.id,
        bbox: {
          x: Math.max(plotRect.x, minBx),
          y: Math.max(plotRect.y, minBy),
          w: Math.max(12, Math.min(plotRect.x + plotRect.w, maxBx) - Math.max(plotRect.x, minBx)),
          h: Math.max(12, Math.min(plotRect.y + plotRect.h, maxBy) - Math.max(plotRect.y, minBy)),
        },
      });
    }
  }

  // Render linked fitted curves + 95% confidence bands
  if (def.showCurve && isXyNumeric && xAxis) {
    for (let cIdx = 0; cIdx < data.curves.length; cIdx++) {
      const curve = data.curves[cIdx];
      const matchedIdx = data.series.findIndex(
        (s) => s.title === curve.seriesTitle,
      );
      const styleIdx = matchedIdx >= 0 ? matchedIdx : cIdx;
      const matchedSeries = matchedIdx >= 0 ? data.series[matchedIdx] : null;
      const color = matchedSeries
        ? seriesStyleFor(def, matchedSeries.id, styleIdx).color
        : FALLBACK_PALETTE[styleIdx % FALLBACK_PALETTE.length];
      const thick = matchedSeries ? seriesStyleFor(def, matchedSeries.id, styleIdx).lineWidthPt : 1.75;
      useAxisOf(matchedSeries?.id);
      const curveObjId = `curve:${curve.resultNodeId}:${curve.seriesTitle}`;

      // 95% CI band polygon (segmented across breaks)
      const ciUpperPts: [number, number][] = [];
      const ciLowerPts: [number, number][] = [];
      let d = "";
      let prevSegX = -1;
      let prevSegY = -1;
      let cMinX = Infinity,
        cMinY = Infinity,
        cMaxX = -Infinity,
        cMaxY = -Infinity;

      for (const pt of curve.points) {
        const sx = xAxis.segmentIndexOf(pt.x);
        const sy = yAxis.segmentIndexOf(pt.y);
        const px = xAxis.map(pt.x);
        const py = yAxis.map(pt.y);
        if (px === null || py === null) {
          prevSegX = -1;
          continue;
        }
        const cmd = sx === prevSegX && sy === prevSegY ? "L" : "M";
        d += `${cmd}${px.toFixed(2)},${py.toFixed(2)} `;
        prevSegX = sx;
        prevSegY = sy;
        cMinX = Math.min(cMinX, px);
        cMinY = Math.min(cMinY, py);
        cMaxX = Math.max(cMaxX, px);
        cMaxY = Math.max(cMaxY, py);

        if (pt.ciLower != null && pt.ciUpper != null) {
          const yLo = yAxis.map(pt.ciLower);
          const yHi = yAxis.map(pt.ciUpper);
          if (yLo !== null && yHi !== null) {
            ciUpperPts.push([px, yHi]);
            ciLowerPts.push([px, yLo]);
          }
        }
      }

      if (ciUpperPts.length >= 2) {
        primitives.push({
          kind: "polygon",
          points: [...ciUpperPts, ...ciLowerPts.reverse()],
          fill: color,
          fillOpacity: curve.stale ? 0.08 : 0.14,
          stroke: "none",
          objectId: curveObjId,
          objectKind: "curve",
          clip: true,
        });
      }
      if (d) {
        primitives.push({
          kind: "path",
          d: d.trim(),
          fill: "none",
          stroke: color,
          strokeWidth: thick,
          strokeDasharray: curve.stale || curve.dashed ? "5,4" : undefined,
          objectId: curveObjId,
          objectKind: "curve",
          clip: true,
        });
        objects.push({
          id: curveObjId,
          kind: "curve",
          label: `Fitted curve: ${curve.seriesTitle}${curve.stale ? " (updating)" : ""}`,
          bbox: {
            x: cMinX - 4,
            y: cMinY - 4,
            w: Math.max(12, cMaxX - cMinX + 8),
            h: Math.max(12, cMaxY - cMinY + 8),
          },
        });
      }
    }
  }

  useAxisOf();

  // Names of the points that stand out most
  if (def.pointLabels && isXyNumeric && !survival) nameSome(data, def, objects, primitives, plotRect);

  // Reference lines
  guides.forEach((g, i) => {
    const across = g.axis === "y";
    const at = across ? yAxis.map(g.value) : (xAxis?.map(g.value) ?? null);
    if (at === null) return;
    const own = "id" in g ? (g as { id: string }).id : null;
    const tag = { objectId: `guide:${own ?? i}`, objectKind: "guide" as const };
    const ends = across
      ? { x1: plotRect.x, x2: plotRect.x + plotRect.w, y1: at, y2: at }
      : { x1: at, x2: at, y1: plotRect.y, y2: plotRect.y + plotRect.h };
    primitives.push({ kind: "line", ...ends, stroke: g.color, strokeWidth: 1.1, strokeDasharray: g.dashed ? "4,3" : undefined, ...tag });
    if (g.label.trim())
      primitives.push({
        kind: "text",
        x: across ? plotRect.x + plotRect.w - 4 : at + 4,
        y: across ? at - 4 : plotRect.y + 9,
        text: g.label,
        fontFamily,
        fontSize: Math.max(7, fontSize - 2),
        fill: g.color,
        anchor: across ? "end" : "start",
        baseline: "alphabetic",
        ...tag,
      });
    objects.push({
      id: tag.objectId,
      kind: "guide",
      guideId: own ?? undefined,
      label: `Reference line${g.label ? " " + g.label : ""} at ${Number(g.value.toPrecision(5))}`,
      bbox: across ? { x: ends.x1, y: at - 4, w: plotRect.w, h: 8 } : { x: at - 4, y: ends.y1, w: 8, h: plotRect.h },
    });
  });

  // Significance brackets
  const placedBrackets: { from: number; to: number; y: number }[] = [];
  for (const br of data.resolvedBrackets ?? []) {
    const end = (group: number, seriesId?: string | null) => {
      if (isXyNumeric) return plotRect.x + plotRect.w * (group === br.groupA ? 0.25 : 0.75);
      const cat = Math.min(catCount - 1, Math.max(0, group));
      const at = data.series.findIndex((s) => s.id === seriesId);
      return at >= 0 ? groupedOffset(cat, at).cx : categoryCenter(cat);
    };
    const [xA, xB] = [end(br.groupA, br.seriesA), end(br.groupB, br.seriesB)];
    const leftX = Math.min(xA, xB);
    const rightX = Math.max(xA, xB);
    // A bracket between whole rows covers every data set in them.
    const reach = br.seriesA || isXyNumeric ? 1 : categorySlotWidth * 0.45;
    const under = peaks.filter((p) => p.x >= leftX - reach && p.x <= rightX + reach).map((p) => p.y);
    const topPeak = under.length ? Math.min(...under) : plotRect.y + plotRect.h * 0.35;
    // Overlapping brackets never cross: each goes above the ones already placed.
    let above = topPeak - br.yOffsetPt;
    const rivals = placedBrackets
      .filter((p) => leftX < p.to - 1 && rightX > p.from + 1)
      .sort((p, q) => q.y - p.y);
    for (const p of rivals) if (above > p.y - BRACKET_ROW && above < p.y + BRACKET_ROW) above = p.y - BRACKET_ROW;
    const yBar = Math.max(18, above);
    placedBrackets.push({ from: leftX, to: rightX, y: yBar });
    const legH = 7;
    const stroke =
      br.status === "failed" || br.status === "blocked"
        ? "#b74043"
        : br.stale
          ? "#b45309"
          : "#1e293b";
    const brObjId = `bracket:${br.id}`;

    primitives.push(
      {
        kind: "line",
        x1: leftX,
        y1: yBar + legH,
        x2: leftX,
        y2: yBar,
        stroke,
        strokeWidth: 1.25,
        strokeDasharray: br.stale ? "3,2" : undefined,
        objectId: brObjId,
        objectKind: "bracket",
      },
      {
        kind: "line",
        x1: leftX,
        y1: yBar,
        x2: rightX,
        y2: yBar,
        stroke,
        strokeWidth: 1.25,
        strokeDasharray: br.stale ? "3,2" : undefined,
        objectId: brObjId,
        objectKind: "bracket",
      },
      {
        kind: "line",
        x1: rightX,
        y1: yBar,
        x2: rightX,
        y2: yBar + legH,
        stroke,
        strokeWidth: 1.25,
        strokeDasharray: br.stale ? "3,2" : undefined,
        objectId: brObjId,
        objectKind: "bracket",
      },
      {
        kind: "text",
        x: (leftX + rightX) / 2,
        y: yBar - 4,
        text: bracketLabel(br, def) + (br.stale ? " (updating)" : ""),
        fontFamily,
        fontSize: Math.max(9, fontSize - 0.5),
        fontWeight: 650,
        fill: stroke,
        anchor: "middle",
        baseline: "alphabetic",
        objectId: brObjId,
        objectKind: "bracket",
      },
    );
    objects.push({
      id: brObjId,
      kind: "bracket",
      bracketId: br.id,
      label: `Significance bracket: ${br.label}${br.pValue != null ? ` (p = ${br.pValue.toPrecision(3)})` : ""}`,
      bbox: {
        x: leftX - 4,
        y: yBar - 16,
        w: Math.max(20, rightX - leftX + 8),
        h: legH + 20,
      },
    });
  }

  // DAG Scalar Hooks
  for (const hook of data.resolvedHooks ?? []) {
    const hx = plotRect.x + hook.xFrac * plotRect.w;
    const hy = plotRect.y + hook.yFrac * plotRect.h;
    const textStr = `${hook.labelPrefix}${hook.formattedValue}${hook.stale ? " · updating" : ""}`;
    const estW = Math.max(54, textStr.length * (fontSize * 0.56) + 16);
    const boxH = fontSize + 10;
    const bx = Math.min(plotRect.x + plotRect.w - estW - 2, Math.max(plotRect.x + 2, hx - estW / 2));
    const by = Math.min(plotRect.y + plotRect.h - boxH - 2, Math.max(plotRect.y + 2, hy - boxH / 2));
    const isErr = hook.status === "failed" || hook.status === "blocked" || hook.status === "missing";
    const stroke = isErr ? "#dc2626" : hook.stale ? "#d97706" : "#0f766e";
    const bg = isErr ? "#fef2f2" : hook.stale ? "#fffbeb" : "#f0fdfa";
    const hookObjId = `hook:${hook.id}`;

    primitives.push(
      {
        kind: "rect",
        x: bx,
        y: by,
        w: estW,
        h: boxH,
        rx: 4,
        fill: bg,
        fillOpacity: 0.94,
        stroke,
        strokeWidth: 1,
        strokeDasharray: hook.stale ? "3,2" : undefined,
        objectId: hookObjId,
        objectKind: "hook",
      },
      {
        kind: "text",
        x: bx + estW / 2,
        y: by + boxH / 2,
        text: textStr,
        fontFamily,
        fontSize: Math.max(8.5, fontSize - 1),
        fontWeight: 600,
        fill: isErr ? "#991b1b" : hook.stale ? "#92400e" : "#115e59",
        anchor: "middle",
        baseline: "middle",
        objectId: hookObjId,
        objectKind: "hook",
      },
    );
    objects.push({
      id: hookObjId,
      kind: "hook",
      hookId: hook.id,
      label: `Linked value: ${textStr} (${hook.sourceTitle || hook.slot})`,
      bbox: { x: bx, y: by, w: estW, h: boxH },
    });
  }

  // Y axes: spine with breaks, ticks and title
  const drawYAxis = (axis: AxisMapper, spec: AxisSpec, right: boolean) => {
    const tag = right
      ? { objectId: "axis:right", objectKind: "rightAxis" as const }
      : { objectId: "axis:y", objectKind: "yAxis" as const };
    const x = right ? plotRect.x + plotRect.w : plotRect.x;
    const out = right ? 1 : -1;
    // One data set on this side lends the axis its color.
    const only = right && onRight.size === 1 ? [...onRight][0] : null;
    const ink = only ? seriesStyleFor(def, only, data.series.findIndex((s) => s.id === only)).color : null;
    for (const seg of axis.segments)
      primitives.push({ kind: "line", x1: x, y1: seg.pixelStart, x2: x, y2: seg.pixelEnd, stroke: ink ?? "#1e293b", strokeWidth: 1.35, ...tag });
    for (const gap of axis.breakGaps)
      for (const py of [gap.posA, gap.posB])
        primitives.push({ kind: "line", x1: x - 5, y1: py + 3, x2: x + 5, y2: py - 3, stroke: "#0f766e", strokeWidth: 1.4, ...tag });
    for (const tick of axis.ticks) {
      primitives.push({
        kind: "line",
        x1: x + out * (tick.minor ? 3 : 5.5),
        y1: tick.pos,
        x2: x,
        y2: tick.pos,
        stroke: ink ?? "#1e293b",
        strokeWidth: tick.minor ? 0.8 : 1.15,
        ...tag,
      });
      if (!tick.minor && tick.label)
        primitives.push({
          kind: "text",
          x: x + out * 8,
          y: tick.pos,
          text: tick.label,
          fontFamily,
          fontSize: Math.max(8, fontSize - 1),
          fill: ink ?? "#334155",
          anchor: right ? "start" : "end",
          baseline: "middle",
          ...tag,
        });
    }
    if (spec.title.trim())
      primitives.push({
        kind: "text",
        x: right ? x + rightRoom - 8 : 16,
        y: plotRect.y + plotRect.h / 2,
        text: spec.title,
        fontFamily,
        fontSize,
        fontWeight: 600,
        fill: ink ?? "#0f172a",
        anchor: "middle",
        baseline: "middle",
        rotateDeg: right ? 90 : -90,
        ...tag,
      });
    objects.push({
      id: tag.objectId,
      kind: tag.objectKind,
      label: `${right ? "Right Y" : "Y"} axis (${spec.scale}${axis.breakGaps.length ? `, ${axis.breakGaps.length} break` : ""})`,
      bbox: right
        ? { x, y: plotRect.y, w: rightRoom, h: plotRect.h }
        : { x: 4, y: plotRect.y, w: plotRect.x - 2, h: plotRect.h },
    });
  };
  drawYAxis(leftAxis, def.yAxis, false);
  if (rightAxis) drawYAxis(rightAxis, rightSpec, true);

  // X Axis Spine + breaks + ticks + title
  const xAxisObjId = "axis:x";
  const axisY = plotRect.y + plotRect.h;
  if (xAxis) {
    for (const seg of xAxis.segments) {
      primitives.push({
        kind: "line",
        x1: seg.pixelStart,
        y1: axisY,
        x2: seg.pixelEnd,
        y2: axisY,
        stroke: "#1e293b",
        strokeWidth: 1.35,
        objectId: xAxisObjId,
        objectKind: "xAxis",
      });
    }
    for (const gap of xAxis.breakGaps) {
      for (const px of [gap.posA, gap.posB]) {
        primitives.push({
          kind: "line",
          x1: px - 3,
          y1: axisY + 5,
          x2: px + 3,
          y2: axisY - 5,
          stroke: "#0f766e",
          strokeWidth: 1.4,
          objectId: xAxisObjId,
          objectKind: "xAxis",
        });
      }
    }
    for (const tick of xAxis.ticks) {
      const tickLen = tick.minor ? 3 : 5.5;
      primitives.push({
        kind: "line",
        x1: tick.pos,
        y1: axisY,
        x2: tick.pos,
        y2: axisY + tickLen,
        stroke: "#1e293b",
        strokeWidth: tick.minor ? 0.8 : 1.15,
        objectId: xAxisObjId,
        objectKind: "xAxis",
      });
      if (!tick.minor && tick.label) {
        primitives.push({
          kind: "text",
          x: tick.pos,
          y: axisY + 15,
          text: tick.label,
          fontFamily,
          fontSize: Math.max(8, fontSize - 1),
          fill: "#334155",
          anchor: "middle",
          baseline: "alphabetic",
          objectId: xAxisObjId,
          objectKind: "xAxis",
        });
      }
    }
  } else {
    primitives.push({
      kind: "line",
      x1: plotRect.x,
      y1: axisY,
      x2: plotRect.x + plotRect.w,
      y2: axisY,
      stroke: "#1e293b",
      strokeWidth: 1.35,
      objectId: xAxisObjId,
      objectKind: "xAxis",
    });
    for (let i = 0; i < data.categories.length; i++) {
      const cx = categoryCenter(i);
      primitives.push(
        {
          kind: "line",
          x1: cx,
          y1: axisY,
          x2: cx,
          y2: axisY + 5.5,
          stroke: "#1e293b",
          strokeWidth: 1.15,
          objectId: xAxisObjId,
          objectKind: "xAxis",
        },
        {
          kind: "text",
          x: cx,
          y: axisY + 16,
          text: data.categories[i],
          fontFamily,
          fontSize: Math.max(8, fontSize - 0.8),
          fill: "#334155",
          anchor: "middle",
          baseline: "alphabetic",
          objectId: xAxisObjId,
          objectKind: "xAxis",
        },
      );
    }
  }
  if (def.xAxis.title.trim()) {
    primitives.push({
      kind: "text",
      x: plotRect.x + plotRect.w / 2,
      y: heightPt - 10,
      text: def.xAxis.title,
      fontFamily,
      fontSize,
      fontWeight: 600,
      fill: "#0f172a",
      anchor: "middle",
      baseline: "alphabetic",
      objectId: xAxisObjId,
      objectKind: "xAxis",
    });
  }
  objects.push({
    id: xAxisObjId,
    kind: "xAxis",
    label: `X Axis (${isXyNumeric ? def.xAxis.scale : "categorical"})`,
    bbox: {
      x: plotRect.x,
      y: axisY - 4,
      w: plotRect.w,
      h: heightPt - axisY + 2,
    },
  });

  // Title
  if (def.title.trim()) {
    const titleY = 20;
    primitives.push({
      kind: "text",
      x: plotRect.x + plotRect.w / 2,
      y: titleY,
      text: def.title,
      fontFamily,
      fontSize: fontSize + 3,
      fontWeight: 680,
      fill: "#0f172a",
      anchor: "middle",
      baseline: "middle",
      objectId: "title",
      objectKind: "title",
    });
    objects.push({
      id: "title",
      kind: "title",
      label: `Title: ${def.title}`,
      bbox: {
        x: plotRect.x + plotRect.w * 0.15,
        y: 6,
        w: plotRect.w * 0.7,
        h: 26,
      },
    });
  }

  // Legend
  if (hasLegend) {
    const legX = plotRect.x + plotRect.w + rightRoom + 14;
    const legY = plotRect.y + 4;
    const rowH = 18;
    const legH = data.series.length * rowH + 8;
    for (let i = 0; i < data.series.length; i++) {
      const s = data.series[i];
      const st = seriesStyleFor(def, s.id, i);
      const y = legY + 10 + i * rowH;
      primitives.push(
        {
          kind: "rect",
          x: legX,
          y: y - 5,
          w: 10,
          h: 10,
          rx: 2,
          fill: st.color,
          fillOpacity: st.fillOpacity,
          stroke: st.color,
          strokeWidth: 0.8,
          objectId: `series:${s.id}`,
          objectKind: "legend",
        },
        {
          kind: "text",
          x: legX + 15,
          y,
          text: s.title.length > legendLetters ? s.title.slice(0, legendLetters - 1) + "…" : s.title,
          fontFamily,
          fontSize: Math.max(8.5, fontSize - 1),
          fill: "#1e293b",
          anchor: "start",
          baseline: "middle",
          objectId: `series:${s.id}`,
          objectKind: "legend",
        },
      );
    }
    objects.push({
      id: "legend",
      kind: "legend",
      label: "Legend",
      bbox: { x: legX - 4, y: legY, w: marginRight - rightRoom - 16, h: legH },
    });
  }

  return {
    widthPt,
    heightPt,
    plotRect,
    primitives,
    objects,
    xAxisSegments: xAxis?.segments ?? [],
    yAxisSegments: yAxis.segments,
    warnings,
  };
}

/** Names the points farthest from the middle, each where it covers nothing. */
function nameSome(
  data: GraphDataPayload,
  def: GraphDefinition,
  objects: SelectableObject[],
  primitives: VectorPrimitive[],
  plot: BBox,
) {
  const size = Math.max(7, def.fontSizePt - 2);
  const volcano = data.figure === "Volcano plot";
  const names = new Map(data.series.flatMap((s) => s.points.map((p) => [`${s.id}:${p.row}`, p.label] as const)));
  const marks = objects.filter((o) => o.kind === "point" && o.rowRef && !(volcano && o.seriesId === "none"));
  const center = (o: SelectableObject) => [o.bbox.x + o.bbox.w / 2, o.bbox.y + o.bbox.h / 2];
  const mean = [0, 1].map((i) => marks.reduce((sum, o) => sum + center(o)[i], 0) / Math.max(1, marks.length));
  // The top of a volcano holds the smallest P values.
  const rank = (o: SelectableObject) =>
    volcano ? -center(o)[1] : Math.hypot((center(o)[0] - mean[0]) / plot.w, (center(o)[1] - mean[1]) / plot.h);
  const taken: BBox[] = [];
  const clashes = (b: BBox, t: BBox, slack = 0) =>
    b.x < t.x + t.w - slack && t.x + slack < b.x + b.w && b.y < t.y + t.h - slack && t.y + slack < b.y + b.h;
  const clash = (b: BBox) => taken.some((t) => clashes(b, t));
  const few = marks.length <= 300;
  // The variables of a principal component plot come before its cases.
  const first = (o: SelectableObject) => (o.seriesId === "variables" ? 1 : 0);
  for (const o of [...marks].sort((a, b) => first(b) - first(a) || rank(b) - rank(a)).slice(0, def.pointLabels)) {
    const full = names.get(`${o.seriesId}:${o.rowRef!.row}`) ?? "";
    const text = full.length > 24 ? full.slice(0, 23) + "…" : full;
    if (!text) continue;
    const [cx, cy] = center(o);
    const [w, h, off] = [text.length * size * 0.56, size + 1, o.bbox.w / 2 + 1];
    const spots: { x: number; y: number; anchor: "start" | "middle" | "end" }[] = [
      { x: cx + off, y: cy, anchor: "start" },
      { x: cx - off, y: cy, anchor: "end" },
      { x: cx, y: cy - off - h / 2, anchor: "middle" },
      { x: cx, y: cy + off + h / 2, anchor: "middle" },
    ];
    // First where no point lies below the name, then anywhere that is free.
    for (const s of few ? [...spots, ...spots.map((x) => ({ ...x, loose: true }))] : spots) {
      const box = { x: s.x - (s.anchor === "end" ? w : s.anchor === "middle" ? w / 2 : 0), y: s.y - h / 2, w, h };
      if (box.x < plot.x || box.x + w > plot.x + plot.w || box.y < plot.y || box.y + h > plot.y + plot.h || clash(box)) continue;
      if (few && !("loose" in s) && marks.some((m) => m !== o && clashes(box, m.bbox, 2))) continue;
      taken.push(box);
      primitives.push({ kind: "text", x: s.x, y: s.y, anchor: s.anchor, text, fontFamily: def.fontFamily, fontSize: size, fill: "#1e293b", baseline: "middle", objectId: o.id, objectKind: "point" });
      break;
    }
  }
}

function escXml(s: string): string {
  return s
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export function sceneToSvgString(scene: VectorScene): string {
  const { widthPt, heightPt, plotRect, primitives } = scene;
  const lines: string[] = [
    `<?xml version="1.0" encoding="UTF-8"?>`,
    `<svg xmlns="http://www.w3.org/2000/svg" width="${widthPt}pt" height="${heightPt}pt" viewBox="0 0 ${widthPt} ${heightPt}">`,
    `  <defs><clipPath id="plot-clip"><rect x="${plotRect.x}" y="${plotRect.y}" width="${plotRect.w}" height="${plotRect.h}" /></clipPath></defs>`,
  ];

  for (const p of primitives) {
    const clipAttr = p.clip ? ` clip-path="url(#plot-clip)"` : "";
    if (p.kind === "rect") {
      lines.push(
        `  <rect x="${p.x.toFixed(2)}" y="${p.y.toFixed(2)}" width="${p.w.toFixed(2)}" height="${p.h.toFixed(2)}"${p.rx ? ` rx="${p.rx}"` : ""} fill="${p.fill ?? "none"}"${p.fillOpacity != null ? ` fill-opacity="${p.fillOpacity}"` : ""} stroke="${p.stroke ?? "none"}"${p.strokeWidth ? ` stroke-width="${p.strokeWidth}"` : ""}${p.strokeDasharray ? ` stroke-dasharray="${p.strokeDasharray}"` : ""}${clipAttr} />`,
      );
    } else if (p.kind === "line") {
      lines.push(
        `  <line x1="${p.x1.toFixed(2)}" y1="${p.y1.toFixed(2)}" x2="${p.x2.toFixed(2)}" y2="${p.y2.toFixed(2)}" stroke="${p.stroke}" stroke-width="${p.strokeWidth}"${p.strokeOpacity != null ? ` stroke-opacity="${p.strokeOpacity}"` : ""}${p.strokeDasharray ? ` stroke-dasharray="${p.strokeDasharray}"` : ""}${clipAttr} />`,
      );
    } else if (p.kind === "circle") {
      lines.push(
        `  <circle cx="${p.cx.toFixed(2)}" cy="${p.cy.toFixed(2)}" r="${p.r.toFixed(2)}" fill="${p.fill ?? "none"}"${p.fillOpacity != null ? ` fill-opacity="${p.fillOpacity}"` : ""} stroke="${p.stroke ?? "none"}"${p.strokeWidth ? ` stroke-width="${p.strokeWidth}"` : ""}${clipAttr} />`,
      );
    } else if (p.kind === "polygon") {
      const pts = p.points.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
      lines.push(
        `  <polygon points="${pts}" fill="${p.fill ?? "none"}"${p.fillOpacity != null ? ` fill-opacity="${p.fillOpacity}"` : ""} stroke="${p.stroke ?? "none"}"${p.strokeWidth ? ` stroke-width="${p.strokeWidth}"` : ""}${clipAttr} />`,
      );
    } else if (p.kind === "path") {
      lines.push(
        `  <path d="${p.d}" fill="${p.fill ?? "none"}"${p.fillOpacity != null ? ` fill-opacity="${p.fillOpacity}"` : ""} stroke="${p.stroke ?? "none"}"${p.strokeWidth ? ` stroke-width="${p.strokeWidth}"` : ""}${p.strokeDasharray ? ` stroke-dasharray="${p.strokeDasharray}"` : ""}${clipAttr} />`,
      );
    } else if (p.kind === "text") {
      const tf = p.rotateDeg ? ` transform="rotate(${p.rotateDeg} ${p.x.toFixed(2)} ${p.y.toFixed(2)})"` : "";
      lines.push(
        `  <text x="${p.x.toFixed(2)}" y="${p.y.toFixed(2)}" font-family="${escXml(p.fontFamily)}" font-size="${p.fontSize}"${p.fontWeight ? ` font-weight="${p.fontWeight}"` : ""}${p.italic ? ` font-style="italic"` : ""} fill="${p.fill}" text-anchor="${p.anchor ?? "start"}" dominant-baseline="${p.baseline ?? "alphabetic"}"${tf}${clipAttr}>${escXml(p.text)}</text>`,
      );
    }
  }
  lines.push(`</svg>`);
  return lines.join("\n");
}
