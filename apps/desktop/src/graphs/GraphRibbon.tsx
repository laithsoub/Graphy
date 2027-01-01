import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  Axis3D,
  BoxSelect,
  Brush,
  ChartColumn,
  ChartLine,
  ChartScatter,
  ChartSpline,
  Circle,
  Grid2X2,
  Hash,
  Link2,
  List,
  Maximize,
  Minus,
  Palette,
  PanelRight,
  Pencil,
  Ruler,
  SeparatorHorizontal,
  Sparkles,
  Square,
  Type,
} from "lucide-react";
import type {
  DrawingKind,
  ErrorBarMode,
  GraphDataPayload,
  GraphDefinition,
  MarkerShape,
  SeriesStyle,
} from "../model";
import { sendCommand as emit } from "../commands";
import { Big, Group, Pop, Small, Stack, stacks, tool } from "../Ribbon";
import { colored, KINDS, PLOTS, plotsFor, SCHEMES } from "./drawings";
import { onRightAxis, seriesStyle } from "./GraphInspector";
import { canSplitAxes, guideAxes, rightSeries } from "./scene";
import { GuideForm } from "./GuideForm";
import { SlideField } from "../Fields";
import { PlotPicker } from "./PlotPicker";

type Props = {
  data: GraphDataPayload;
  ready: boolean;
  selected?: string | null;
  pen?: DrawingKind;
  fit: () => void;
  change: (definition: GraphDefinition) => Promise<boolean>;
};
const ERRORS: [ErrorBarMode, string][] = [
  ["none", "No error bars"],
  ["sd", "Mean ± SD"],
  ["sem", "Mean ± SEM"],
  ["ci95", "Mean ± 95% CI"],
  ["range", "Min to max"],
];
/** Width and height in points. 1 mm is 2.835 pt. */
const SIZES: [string, number, number][] = [
  ["Standard", 540, 350],
  ["Square", 380, 380],
  ["Wide", 680, 340],
  ["Slide, full", 860, 460],
  ["Slide, half", 430, 380],
  ["Journal, one column (85 mm)", 241, 190],
  ["Journal, two columns (180 mm)", 510, 300],
];
const penIcons = { text: Type, line: Minus, arrow: ArrowUpRight, rectangle: Square, ellipse: Circle, bracket: BoxSelect };
const range = (from: number, to: number, step: number, also: number) =>
  [...new Set([also, ...Array.from({ length: Math.round((to - from) / step) + 1 }, (_, i) => from + i * step)])].sort((a, b) => a - b);

export function GraphRibbon({ data, ready, selected, pen, fit, change }: Props) {
  const def = data.definition;
  const [target, pick] = useState(selected);
  useEffect(() => {
    if (selected) pick(selected);
  }, [selected]);
  const index = Math.max(0, data.series.findIndex((s) => s.id === target));
  const series = data.series[index];
  const style = series && seriesStyle(def, series.id, index);
  const update = (patch: Partial<GraphDefinition>) => void change({ ...def, ...patch });
  const updateSeries = (patch: Partial<SeriesStyle>) =>
    update({ seriesStyles: { ...def.seriesStyles, [series.id]: { ...style, ...patch } } });
  const kind = data.schemaKind;
  const xy = kind === "xy",
    survival = kind === "survival",
    variables = kind === "multipleVariables",
    result = kind === "result";
  const forest = def.plotType === "forest";
  const round = def.plotType === "pie" || def.plotType === "donut";
  const map = def.plotType === "heatMap";
  const plain = round || map;
  const types = plotsFor(kind, def.plotType);
  const act = (run: () => unknown) => (ready ? run : undefined);
  const toggle = (patch: Partial<GraphDefinition>) => act(() => update(patch));
  const errors = !survival && !variables && !result && !plain && !["stackedBar", "beforeAfter"].includes(def.plotType);

  const lines = guideAxes(data, def);
  const show = [
    tool(map ? "Color scale" : "Legend", List, toggle({ showLegend: !def.showLegend }), { on: def.showLegend }),
    ...(!variables && !round && !forest && !data.binWidth
      ? [
          tool(survival ? "Censor ticks" : map ? "Values" : "Data points", ChartScatter, toggle({ showPoints: !def.showPoints }), {
            on: def.showPoints,
          }),
        ]
      : []),
    ...(xy
      ? [
          tool("Fitted curve", ChartSpline, toggle({ showCurve: !def.showCurve }), {
            on: def.showCurve,
            hint: data.curves.length ? undefined : "Run a regression on this table first.",
          }),
        ]
      : []),
    ...(!plain
      ? [
          tool(
            "Grid lines",
            Grid2X2,
            result && forest
              ? toggle({ xAxis: { ...def.xAxis, showGrid: !def.xAxis.showGrid } })
              : toggle({ yAxis: { ...def.yAxis, showGrid: !def.yAxis.showGrid } }),
            { on: result && forest ? def.xAxis.showGrid : def.yAxis.showGrid },
          ),
          ...(canSplitAxes(data, def) && style
            ? [
                tool(
                  "Right Y axis",
                  PanelRight,
                  style.rightAxis || rightSeries(data, def).length + 1 < data.series.length
                    ? act(() => update(onRightAxis(data, def, series.id, !style.rightAxis)))
                    : undefined,
                  { on: !!style.rightAxis, short: "Right axis", hint: `Gives “${series.title}” its own axis on the right.` },
                ),
              ]
            : []),
          tool("Axes…", Ruler, () => emit("axes"), { hint: "Titles, range, logarithmic scale and breaks" }),
        ]
      : []),
    ...(lines.length
      ? [
          tool("Reference line", SeparatorHorizontal, act(() => {}), {
            short: "Line at…",
            hint: "A straight line at a value, such as a limit or zero.",
            panel: (close) => (
              <GuideForm
                axes={lines}
                add={(g) => {
                  close();
                  update({ guides: [...(def.guides ?? []), g] });
                }}
              />
            ),
          }),
        ]
      : [tool("Titles…", Pencil, () => emit("plot"), { hint: "Graph title and size" })]),
  ];
  return (
    <>
      <Group title="Graph">
        {types.length > 1 && (
          <Pop big t={tool("Graph type", ChartColumn, act(() => {}), { short: PLOTS[def.plotType].title, cls: "graphBtn" })}>
            {(close) => (
              <PlotPicker
                kind={kind}
                current={def.plotType}
                pick={(plotType) => {
                  close();
                  update({ plotType });
                }}
              />
            )}
          </Pop>
        )}
        <Stack>
          {errors && (
            <select
              aria-label="Error bar style"
              title="Error bars"
              disabled={!ready}
              value={def.errorBars}
              onChange={(e) => update({ errorBars: e.target.value as ErrorBarMode })}
            >
              {ERRORS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
          <Pop t={tool("Color scheme", Palette, act(() => {}), { short: "Colors" })}>
            {(close) => (
              <div className="schemes" role="group" aria-label="Color schemes">
                {Object.entries(SCHEMES).map(([name, colors]) => (
                  <button
                    key={name}
                    type="button"
                    onClick={() => {
                      close();
                      const styles = { ...def.seriesStyles };
                      colored(data).forEach((s, i) => {
                        styles[s.id] = { ...seriesStyle(def, s.id, i), color: colors[i % colors.length] };
                      });
                      update({ seriesStyles: styles });
                    }}
                  >
                    <span>{name}</span>
                    {colors.slice(0, 8).map((c, i) => (
                      <i key={i} style={{ background: c }} />
                    ))}
                  </button>
                ))}
              </div>
            )}
          </Pop>
          <Pop t={tool("Graph size", Maximize, act(() => {}), { short: "Size" })}>
            {(close) => (
              <div className="listPanel">
                {SIZES.map(([name, widthPt, heightPt]) => (
                  <button
                    key={name}
                    type="button"
                    aria-pressed={def.widthPt === widthPt && def.heightPt === heightPt}
                    onClick={() => {
                      close();
                      fit();
                      update({ widthPt, heightPt });
                    }}
                  >
                    {name}
                    <small>
                      {widthPt} × {heightPt} pt
                    </small>
                  </button>
                ))}
              </div>
            )}
          </Pop>
        </Stack>
      </Group>
      {style && !plain && (
        <Group title="Symbols and lines">
          <div className="stack seriesTools">
            <select disabled={!ready} aria-label="Format data set" value={series.id} onChange={(e) => pick(e.target.value)}>
              {data.series.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.title}
                </option>
              ))}
            </select>
            <div>
              <SlideField
                type="color"
                aria-label="Symbol color"
                title="Color"
                disabled={!ready}
                value={style.color}
                settle={(color) => updateSeries({ color })}
              />
              <select
                aria-label="Symbol shape"
                title="Symbol shape"
                disabled={!ready}
                value={style.shape}
                onChange={(e) => updateSeries({ shape: e.target.value as MarkerShape })}
              >
                <option value="circle">●</option>
                <option value="square">■</option>
                <option value="triangle">▲</option>
                <option value="diamond">◆</option>
              </select>
              <select
                aria-label="Symbol size"
                title="Symbol size (pt)"
                disabled={!ready}
                value={style.sizePt}
                onChange={(e) => updateSeries({ sizePt: Number(e.target.value) })}
              >
                {range(2, 12, 0.5, style.sizePt).map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </div>
            <div>
              {xy && (
                <Small
                  t={tool("Connect means", ChartLine, act(() => updateSeries({ showLine: !style.showLine })), {
                    short: "Line",
                    on: style.showLine,
                  })}
                />
              )}
              <select
                aria-label="Data line width"
                title="Line width (pt)"
                disabled={!ready || !(xy || survival || result || forest)}
                value={style.lineWidthPt}
                onChange={(e) => updateSeries({ lineWidthPt: Number(e.target.value) })}
              >
                {range(0.5, 6, 0.25, style.lineWidthPt).map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </div>
          </div>
        </Group>
      )}
      <Group title="Text">
        <Stack>
          <select
            title="Font"
            aria-label="Graph font"
            disabled={!ready}
            value={def.fontFamily}
            onChange={(e) => update({ fontFamily: e.target.value })}
          >
            {[...new Set(["Inter", "Arial", "Calibri", "Cambria", "Georgia", "Times New Roman", "Verdana", def.fontFamily])].map((font) => (
              <option key={font}>{font}</option>
            ))}
          </select>
          <select
            title="Font size"
            disabled={!ready}
            aria-label="Graph font size"
            value={def.fontSizePt}
            onChange={(e) => update({ fontSizePt: Number(e.target.value) })}
          >
            {range(7, 24, 0.5, def.fontSizePt).map((n) => (
              <option key={n} value={n}>
                {n} pt
              </option>
            ))}
          </select>
          <Small t={tool("Copy style to other graphs", Brush, () => emit("style"), { short: "Copy style…" })} />
        </Stack>
      </Group>
      <Group title="Show">{stacks(show)}</Group>
      <Group title="Draw">
        {stacks(
          (Object.keys(KINDS) as DrawingKind[]).map((k) =>
            tool(KINDS[k], penIcons[k], act(() => emit("draw", k)), {
              on: pen === k,
              hint: k === "text" ? "Click where the text should go." : "Drag on the graph.",
            }),
          ),
        )}
      </Group>
      <Group title="Statistics">
        {!result && !forest && (
          <Big
            t={tool("Add P values", Sparkles, act(() => emit("pValues")), {
              short: "P values",
              hint: "Adds brackets from the comparisons run on this table.",
            })}
          />
        )}
        <Stack>
          {!result && !forest && (
            <Small
              t={tool("Show P values as numbers", Hash, def.brackets.some((b) => b.resultSlot) ? toggle({ pValueLabels: !def.pValueLabels }) : undefined, {
                short: "As numbers",
                on: !!def.pValueLabels,
              })}
            />
          )}
          <Small t={tool("Show a result on the graph", Link2, () => emit("annotations"), { short: "Result…" })} />
          <Small t={tool("Format data sets", Axis3D, () => emit("series"), { short: "Data sets…" })} />
        </Stack>
      </Group>
    </>
  );
}
