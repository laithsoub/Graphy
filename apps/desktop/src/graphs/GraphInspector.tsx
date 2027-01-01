import { useEffect, useState } from "react";
import {
  Link2,
  Palette,
  Plus,
  Ruler,
  SlidersHorizontal,
  Sparkles,
  Trash2,
} from "lucide-react";
import type {
  AxisScale,
  AxisSpec,
  ErrorBarMode,
  Guide,
  GraphDataPayload,
  GraphDefinition,
  Input,
  MarkerShape,
  PlotType,
  ScalarHookSpec,
  SeriesStyle,
  SignificanceBracketSpec,
} from "../model";
import { canSplitAxes, guideAxes, rightSeries, type SelectableObject } from "./scene";
import { rpc } from "../bridge";
import { NumberField, SlideField, TextField } from "../Fields";
import { GuideForm } from "./GuideForm";
import { placeOf, PLOTS, plotsFor } from "./drawings";

export type InspectorTab = "plot" | "axes" | "series" | "annotations";

type Props = {
  data: GraphDataPayload;
  selected: SelectableObject | null;
  onUpdate: (
    nextDef: GraphDefinition,
    nextInputs?: Input[],
  ) => Promise<boolean>;
};

const PALETTE = [
  "#0f766e",
  "#2563eb",
  "#7c3aed",
  "#d97706",
  "#dc2626",
  "#059669",
  "#db2777",
  "#4f46e5",
];

export function seriesStyle(
  def: GraphDefinition,
  seriesId: string,
  idx: number,
): SeriesStyle {
  return (
    def.seriesStyles[seriesId] ?? {
      color: PALETTE[idx % PALETTE.length],
      shape: "circle",
      sizePt: 4.5,
      lineWidthPt: 1.75,
      fillOpacity: 0.78,
      showLine: false,
    }
  );
}

/** Moves a data set to the other Y axis. The right axis takes its title from the first one. */
export function onRightAxis(data: GraphDataPayload, def: GraphDefinition, id: string, on: boolean): Partial<GraphDefinition> {
  const index = data.series.findIndex((s) => s.id === id);
  const style = { ...seriesStyle(def, id, index), rightAxis: on || undefined };
  return {
    seriesStyles: { ...def.seriesStyles, [id]: style },
    rightAxis: on ? (def.rightAxis ?? { ...emptyAxis, title: data.series[index].title }) : def.rightAxis,
  };
}

const emptyAxis: AxisSpec = { title: "", scale: "linear", min: null, max: null, breaks: [], showGrid: false };

/** Title, scale, range and breaks of one axis. */
function AxisFields({
  name,
  axis,
  scaled,
  change,
}: {
  name: string;
  axis: AxisSpec;
  scaled: boolean;
  change: (patch: Partial<AxisSpec>) => void;
}) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [start, end] = [Number(from), Number(to)];
  const ready =
    !!from.trim() &&
    !!to.trim() &&
    start < end &&
    (axis.scale === "linear" || start > 0) &&
    axis.breaks.every((b) => end <= b.start || start >= b.end);
  return (
    <>
      <div className="inspDivider">{name} axis</div>
      <label>
        {name} axis title
        <TextField value={axis.title} settle={(title) => change({ title })} />
      </label>
      {scaled && (
        <>
          <label>
            {name} scale
            <select
              aria-label={`${name} Scale`}
              value={axis.scale}
              onChange={(e) => change({ scale: e.target.value as AxisScale })}
            >
              <option value="linear">Linear</option>
              <option value="log10">Log 10</option>
              <option value="log2">Log 2</option>
            </select>
          </label>
          <div className="inspRow2">
            <label>
              Min
              <NumberField optional placeholder="Auto" value={axis.min ?? null} settle={(min) => change({ min })} />
            </label>
            <label>
              Max
              <NumberField optional placeholder="Auto" value={axis.max ?? null} settle={(max) => change({ max })} />
            </label>
          </div>
          {name !== "Right Y" && (
            <label className="checkRow">
              <input type="checkbox" checked={axis.showGrid} onChange={(e) => change({ showGrid: e.target.checked })} />
              Show {name} gridlines
            </label>
          )}
          <div className="breakBox">
            <span className="subLabel">{name} axis breaks</span>
            {axis.breaks.map((b, idx) => (
              <div key={idx} className="breakChip">
                <span>
                  {b.start} ∥ {b.end}
                </span>
                <button
                  type="button"
                  aria-label={`Remove ${name} break`}
                  onClick={() => change({ breaks: axis.breaks.filter((_, i) => i !== idx) })}
                >
                  <Trash2 />
                </button>
              </div>
            ))}
            <div className="breakAdd">
              <input
                type="number"
                step="any"
                placeholder="Start"
                aria-label={`${name} break start`}
                value={from}
                onChange={(e) => setFrom(e.target.value)}
              />
              <input
                type="number"
                step="any"
                placeholder="End"
                aria-label={`${name} break end`}
                value={to}
                onChange={(e) => setTo(e.target.value)}
              />
              <button
                type="button"
                aria-label={`Add ${name} break`}
                title={ready ? "Hide this range" : "Enter the start and end of the range to hide"}
                disabled={!ready}
                onClick={() => {
                  change({ breaks: [...axis.breaks, { start, end, gapPt: 10 }] });
                  setFrom("");
                  setTo("");
                }}
              >
                <Plus />
              </button>
            </div>
          </div>
        </>
      )}
    </>
  );
}

export function GraphInspector({ data, selected, onUpdate }: Props) {
  const def = data.definition;
  const [tab, setTab] = useState<InspectorTab>("plot");

  // Local draft inputs for adding scalar hooks
  const [hookResultId, setHookResultId] = useState(
    data.availableResults[0]?.id ?? "",
  );
  const [hookPathIdx, setHookPathIdx] = useState(0);
  const [hookPrefix, setHookPrefix] = useState("");

  // Local draft inputs for adding manual brackets
  const [brGroupA, setBrGroupA] = useState(0);
  const [brGroupB, setBrGroupB] = useState(
    Math.min(1, Math.max(0, data.categories.length - 1)),
  );
  const [brLabel, setBrLabel] = useState("***");

  useEffect(() => {
    if (!selected) return;
    if (["xAxis", "yAxis", "rightAxis"].includes(selected.kind)) setTab("axes");
    else if (
      selected.kind === "series" ||
      selected.kind === "point" ||
      selected.kind === "legend"
    )
      setTab("series");
    else if (selected.kind === "guide") setTab("axes");
    else if (selected.kind === "hook" || selected.kind === "bracket")
      setTab("annotations");
    else if (selected.kind === "title") setTab("plot");
  }, [selected?.id]);

  useEffect(() => {
    if (
      data.availableResults.length > 0 &&
      !data.availableResults.some((r) => r.id === hookResultId)
    ) {
      setHookResultId(data.availableResults[0].id);
      setHookPathIdx(0);
    }
  }, [data.availableResults, hookResultId]);

  const commitDef = (patch: Partial<GraphDefinition>, nextInputs?: Input[]) => {
    void onUpdate({ ...def, ...patch }, nextInputs);
  };

  const updateAxis = (which: "xAxis" | "yAxis" | "rightAxis", patch: Partial<AxisSpec>) => {
    const nextAxis: AxisSpec = { ...emptyAxis, ...def[which], ...patch };
    // Clear invalid <=0 manual bounds/breaks automatically when switching to log scale
    if (nextAxis.scale !== "linear") {
      if (nextAxis.min != null && nextAxis.min <= 0) nextAxis.min = null;
      if (nextAxis.max != null && nextAxis.max <= 0) nextAxis.max = null;
      nextAxis.breaks = nextAxis.breaks.filter(
        (b) => b.start > 0 && b.end > b.start,
      );
    }
    commitDef({ [which]: nextAxis });
  };

  const updateSeriesStyle = (
    seriesId: string,
    idx: number,
    patch: Partial<SeriesStyle>,
  ) => {
    const cur = seriesStyle(def, seriesId, idx);
    commitDef({
      seriesStyles: {
        ...def.seriesStyles,
        [seriesId]: { ...cur, ...patch },
      },
    });
  };

  const activeResultEntry = data.availableResults.find(
    (r) => r.id === hookResultId,
  );
  const chosenScalarPath = activeResultEntry?.scalarPaths[hookPathIdx];

  const addScalarHook = () => {
    if (!activeResultEntry || !chosenScalarPath) return;
    const id = "h" + Date.now().toString(36).slice(-5);
    const slot = "hook_" + id;
    const leaf =
      chosenScalarPath.path[chosenScalarPath.path.length - 1] ?? "value";
    const prefix = hookPrefix.trim() ? hookPrefix : `${leaf} = `;
    const nextHook: ScalarHookSpec = {
      id,
      slot,
      labelPrefix: prefix,
      precision: 4,
      xFrac: 0.74,
      yFrac: Math.min(0.85, 0.12 + def.scalarHooks.length * 0.12),
    };
    const nextInputs: Input[] = [
      ...data.inputs.filter((i) => i.slot !== slot),
      {
        slot,
        source: activeResultEntry.id,
        output: chosenScalarPath.path,
      },
    ];
    commitDef({ scalarHooks: [...def.scalarHooks, nextHook] }, nextInputs);
    setHookPrefix("");
  };

  const removeScalarHook = (hook: ScalarHookSpec) => {
    const nextHooks = def.scalarHooks.filter((h) => h.id !== hook.id);
    const nextInputs = data.inputs.filter((i) => i.slot !== hook.slot);
    commitDef({ scalarHooks: nextHooks }, nextInputs);
  };

  const updateScalarHook = (id: string, patch: Partial<ScalarHookSpec>) => {
    const nextHooks = def.scalarHooks.map((h) =>
      h.id === id ? { ...h, ...patch } : h,
    );
    commitDef({ scalarHooks: nextHooks });
  };

  const addManualBracket = () => {
    if (brGroupA === brGroupB) return;
    const id = "br" + Date.now().toString(36).slice(-5);
    const nextBr: SignificanceBracketSpec = {
      id,
      groupA: brGroupA,
      groupB: brGroupB,
      label: brLabel.trim() || "*",
      yOffsetPt: 18 + def.brackets.length * 22,
    };
    commitDef({ brackets: [...def.brackets, nextBr] });
  };

  const addBoundBracket = (
    resId: string,
    compKey: string,
    stars: string,
    nameA?: string | null,
    nameB?: string | null,
  ) => {
    const [a, b] = [placeOf(data, nameA), placeOf(data, nameB)];
    if (a < 0 || b < 0 || a === b) return;
    const id = "br" + Date.now().toString(36).slice(-5);
    const slot = "bracket_" + id;
    const nextBr: SignificanceBracketSpec = {
      id,
      groupA: a,
      groupB: b,
      label: stars || "ns",
      yOffsetPt: 18 + def.brackets.length * 22,
      resultSlot: slot,
      comparisonKey: compKey,
    };
    const nextInputs: Input[] = [
      ...data.inputs.filter((i) => i.slot !== slot),
      { slot, source: resId, output: ["scalars"] },
    ];
    commitDef({ brackets: [...def.brackets, nextBr] }, nextInputs);
  };

  const removeBracket = (br: SignificanceBracketSpec) => {
    const nextBrackets = def.brackets.filter((b) => b.id !== br.id);
    const nextInputs = br.resultSlot
      ? data.inputs.filter((i) => i.slot !== br.resultSlot)
      : undefined;
    commitDef({ brackets: nextBrackets }, nextInputs);
  };

  const updateBracket = (
    id: string,
    patch: Partial<SignificanceBracketSpec>,
  ) => {
    commitDef({
      brackets: def.brackets.map((b) => (b.id === id ? { ...b, ...patch } : b)),
    });
  };

  const result = data.schemaKind === "result";
  const sideways = def.plotType === "forest";
  const lineAxes = guideAxes(data, def);
  const named = result || data.schemaKind === "multipleVariables";

  return (
    <aside className="graphInspector" aria-label="Graph inspector">
      <div className="inspTabs">
        <button
          type="button"
          className={tab === "plot" ? "active" : ""}
          onClick={() => setTab("plot")}
        >
          <SlidersHorizontal />
          Graph
        </button>
        <button
          type="button"
          className={tab === "axes" ? "active" : ""}
          onClick={() => setTab("axes")}
        >
          <Ruler />
          Axes
        </button>
        <button
          type="button"
          className={tab === "series" ? "active" : ""}
          onClick={() => setTab("series")}
        >
          <Palette />
          Data sets
        </button>
        <button
          type="button"
          className={tab === "annotations" ? "active" : ""}
          onClick={() => setTab("annotations")}
        >
          <Sparkles />
          Results
        </button>
      </div>

      <div className="inspBody">
        {tab === "plot" && (
          <div className="inspSection">
            {data.schemaKind === "multipleVariables" && def.variableAxes ? (
              <>
                <div className="inspDivider">Scatter plot</div>
                {(["X", "Y"] as const).map((axis, i) => (
                  <label key={axis}>
                    {axis} variable
                    <select
                      value={def.variableAxes![i]}
                      onChange={(e) => {
                        const axes: [string, string] = [...def.variableAxes!];
                        const id = e.target.value;
                        if (axes[1 - i] === id) axes[1 - i] = axes[i];
                        axes[i] = id;
                        const axisSpec = (idx: number) => ({
                          title:
                            data.variables?.find((v) => v.id === axes[idx])
                              ?.title ?? "",
                          scale: "linear" as const,
                          min: null,
                          max: null,
                          breaks: [],
                          showGrid: true,
                        });
                        commitDef({
                          variableAxes: axes,
                          xAxis: axisSpec(0),
                          yAxis: axisSpec(1),
                        });
                      }}
                    >
                      {data.variables?.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.title}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
                <p>
                  Each point represents one case with both measurements.
                  Double-click to open the Y cell.
                </p>
              </>
            ) : data.schemaKind === "survival" ? (
              <p>
                Kaplan–Meier curve. Each vertical tick marks a censored
                observation.
              </p>
            ) : result ? (
              <>
                <div className="inspDivider">{data.figure || "Graph of results"}</div>
                {(data.views?.length ?? 0) > 1 && (
                  <label>
                    Show
                    <select
                      aria-label="What to draw"
                      value={def.resultView ?? data.views![0].id}
                      onChange={async (e) => {
                        const resultView = e.target.value;
                        // Another view has its own axis titles and ranges.
                        const { figure } = await rpc<{ figure: GraphDataPayload | null }>({
                          op: "getFigure",
                          id: data.sourceId,
                          view: resultView,
                        }).catch(() => ({ figure: null }));
                        const fresh = figure?.definition;
                        if (fresh) commitDef({ resultView, xAxis: fresh.xAxis, yAxis: fresh.yAxis, showPoints: fresh.showPoints });
                      }}
                    >
                      {data.views!.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.title}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <p>It follows the results. Calculate them again and the graph changes too.</p>
              </>
            ) : (
              <>
                <label>
                  Plot type
                  <select
                    aria-label="Plot type"
                    value={def.plotType}
                    onChange={(e) =>
                      commitDef({ plotType: e.target.value as PlotType })
                    }
                  >
                    {plotsFor(data.schemaKind, def.plotType).map((t) => (
                      <option key={t} value={t}>
                        {PLOTS[t].title}
                      </option>
                    ))}
                  </select>
                </label>

                <label>
                  Error bars
                  <select
                    aria-label="Error bars"
                    value={def.errorBars}
                    onChange={(e) =>
                      commitDef({ errorBars: e.target.value as ErrorBarMode })
                    }
                  >
                    <option value="none">None</option>
                    <option value="sd">Mean ± SD</option>
                    <option value="sem">Mean ± SEM</option>
                    <option value="ci95">Mean ± 95% CI</option>
                    <option value="range">Min–Max range</option>
                  </select>
                </label>
              </>
            )}
            <label>
              Graph title
              <TextField
                value={def.title}
                settle={(title) => commitDef({ title })}
                placeholder="Optional figure title"
              />
            </label>

            {data.schemaKind !== "multipleVariables" && !sideways && !data.binWidth && (
              <label className="checkRow">
                <input
                  type="checkbox"
                  checked={def.showPoints}
                  onChange={(e) => commitDef({ showPoints: e.target.checked })}
                />
                {data.schemaKind === "survival"
                  ? "Show censor ticks"
                  : "Show every value as a point"}
              </label>
            )}

            {named && !sideways && !data.binWidth && (
              <label>
                Names on points
                <select
                  aria-label="Names on points"
                  value={def.pointLabels ?? 0}
                  onChange={(e) => commitDef({ pointLabels: Number(e.target.value) })}
                >
                  {[...new Set([0, 5, 10, 20, 50, 200, def.pointLabels ?? 0])]
                    .sort((a, b) => a - b)
                    .map((n) => (
                      <option key={n} value={n}>
                        {n ? `The ${n} that stand out most` : "None"}
                      </option>
                    ))}
                </select>
              </label>
            )}

            {data.schemaKind === "xy" && (
              <label className="checkRow">
                <input
                  type="checkbox"
                  checked={def.showCurve}
                  onChange={(e) => commitDef({ showCurve: e.target.checked })}
                />
                Show the fitted curve
              </label>
            )}

            <label className="checkRow">
              <input
                type="checkbox"
                checked={def.showLegend}
                onChange={(e) => commitDef({ showLegend: e.target.checked })}
              />
              Show legend
            </label>

            <div className="inspDivider">Size on the page</div>
            <div className="inspRow2">
              <label>
                Width (pt)
                <NumberField
                  min={200}
                  max={2400}
                  step={10}
                  value={def.widthPt}
                  settle={(v) => v && commitDef({ widthPt: v })}
                />
              </label>
              <label>
                Height (pt)
                <NumberField
                  min={140}
                  max={2400}
                  step={10}
                  value={def.heightPt}
                  settle={(v) => v && commitDef({ heightPt: v })}
                />
              </label>
            </div>
            <label>
              Font size (pt)
              <NumberField
                min={7}
                max={24}
                step={0.5}
                value={def.fontSizePt}
                settle={(v) => v && commitDef({ fontSizePt: v })}
              />
            </label>
          </div>
        )}

        {tab === "axes" && (
          <div className="inspSection">
            <AxisFields
              name="Y"
              axis={def.yAxis}
              scaled={data.schemaKind !== "survival" && !(result && sideways)}
              change={(patch) => updateAxis("yAxis", patch)}
            />
            {rightSeries(data, def).length > 0 && (
              <AxisFields
                name="Right Y"
                axis={{ ...emptyAxis, ...def.rightAxis }}
                scaled
                change={(patch) => updateAxis("rightAxis", patch)}
              />
            )}
            <AxisFields
              name="X"
              axis={def.xAxis}
              scaled={["xy", "multipleVariables", "result"].includes(data.schemaKind)}
              change={(patch) => updateAxis("xAxis", patch)}
            />
            {lineAxes.length > 0 && (
              <>
                <div className="inspDivider">Reference lines</div>
                {!!data.guides?.length && (
                  <label className="checkRow">
                    <input
                      type="checkbox"
                      checked={def.showGuides !== false}
                      onChange={(e) => commitDef({ showGuides: e.target.checked })}
                    />
                    Show the lines of this result
                  </label>
                )}
                {(def.guides ?? []).map((g) => {
                  const patch = (p: Partial<Guide>) =>
                    commitDef({ guides: def.guides!.map((x) => (x.id === g.id ? { ...x, ...p } : x)) });
                  return (
                    <div key={g.id} className={`seriesCard${selected?.guideId === g.id ? " selected" : ""}`}>
                      <div className="seriesCardHead">
                        <SlideField type="color" aria-label="Line color" value={g.color} settle={(color) => patch({ color })} />
                        <strong>
                          {g.axis.toUpperCase()} = {g.value}
                        </strong>
                        <button
                          type="button"
                          className="ml-auto"
                          aria-label="Remove line"
                          onClick={() => commitDef({ guides: def.guides!.filter((x) => x.id !== g.id) })}
                        >
                          <Trash2 />
                        </button>
                      </div>
                      <div className="inspRow2">
                        <label>
                          Value
                          <NumberField value={g.value} settle={(value) => value !== null && patch({ value })} />
                        </label>
                        <label>
                          Label
                          <TextField maxLength={100} value={g.label} settle={(label) => patch({ label })} />
                        </label>
                      </div>
                      <label className="checkRow">
                        <input type="checkbox" checked={g.dashed} onChange={(e) => patch({ dashed: e.target.checked })} />
                        Dashed
                      </label>
                    </div>
                  );
                })}
                <GuideForm axes={lineAxes} add={(g) => commitDef({ guides: [...(def.guides ?? []), g] })} />
              </>
            )}
          </div>
        )}

        {tab === "series" && (
          <div className="inspSection">
            {data.series.map((s, idx) => {
              const st = seriesStyle(def, s.id, idx);
              const isSelected = selected?.seriesId === s.id;
              return (
                <div
                  key={s.id}
                  className={`seriesCard${isSelected ? " selected" : ""}`}
                >
                  <div className="seriesCardHead">
                    <SlideField
                      type="color"
                      aria-label={`Color for ${s.title}`}
                      value={st.color}
                      settle={(color) => updateSeriesStyle(s.id, idx, { color })}
                    />
                    <strong className="truncate">{s.title}</strong>
                    <span className="dimCount">{s.points.length} pts</span>
                  </div>
                  <div className="inspRow2">
                    <label>
                      Shape
                      <select
                        value={st.shape}
                        onChange={(e) =>
                          updateSeriesStyle(s.id, idx, {
                            shape: e.target.value as MarkerShape,
                          })
                        }
                      >
                        <option value="circle">Circle</option>
                        <option value="square">Square</option>
                        <option value="triangle">Triangle</option>
                        <option value="diamond">Diamond</option>
                      </select>
                    </label>
                    <label>
                      Size (pt)
                      <NumberField
                        min={2}
                        max={12}
                        step={0.5}
                        value={st.sizePt}
                        settle={(v) => v && updateSeriesStyle(s.id, idx, { sizePt: v })}
                      />
                    </label>
                  </div>
                  <label>
                    Opacity ({Math.round(st.fillOpacity * 100)}%)
                    <SlideField
                      type="range"
                      min={0.2}
                      max={1}
                      step={0.05}
                      value={String(st.fillOpacity)}
                      settle={(v) => updateSeriesStyle(s.id, idx, { fillOpacity: Number(v) })}
                    />
                  </label>
                  {data.schemaKind === "xy" && (
                    <label className="checkRow">
                      <input
                        type="checkbox"
                        checked={st.showLine}
                        onChange={(e) =>
                          updateSeriesStyle(s.id, idx, {
                            showLine: e.target.checked,
                          })
                        }
                      />
                      Connect the means
                    </label>
                  )}
                  {canSplitAxes(data, def) && (
                    <label className="checkRow">
                      <input
                        type="checkbox"
                        checked={!!st.rightAxis}
                        disabled={!st.rightAxis && rightSeries(data, def).length + 1 >= data.series.length}
                        onChange={(e) => commitDef(onRightAxis(data, def, s.id, e.target.checked))}
                      />
                      Use the right Y axis
                    </label>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {tab === "annotations" && (
          <div className="inspSection">
            <div className="inspDivider">
              <Link2 />
              Values from results
            </div>
            {def.scalarHooks.map((hook) => {
              const resolved = data.resolvedHooks.find((h) => h.id === hook.id);
              return (
                <div
                  key={hook.id}
                  className={`seriesCard${selected?.hookId === hook.id ? " selected" : ""}`}
                >
                  <div className="seriesCardHead">
                    <strong className="truncate">
                      {hook.labelPrefix}
                      {resolved?.formattedValue ?? "—"}
                    </strong>
                    {resolved?.stale && (
                      <span className="badge stale">updating</span>
                    )}
                    <button
                      type="button"
                      className="ml-auto"
                      aria-label="Remove value"
                      onClick={() => removeScalarHook(hook)}
                    >
                      <Trash2 />
                    </button>
                  </div>
                  <label>
                    Prefix
                    <TextField
                      value={hook.labelPrefix}
                      settle={(labelPrefix) => updateScalarHook(hook.id, { labelPrefix })}
                    />
                  </label>
                  <div className="inspRow2">
                    <label>
                      X ({Math.round(hook.xFrac * 100)}%)
                      <SlideField
                        type="range"
                        min={0.05}
                        max={0.95}
                        step={0.02}
                        value={String(hook.xFrac)}
                        settle={(v) => updateScalarHook(hook.id, { xFrac: Number(v) })}
                      />
                    </label>
                    <label>
                      Y ({Math.round(hook.yFrac * 100)}%)
                      <SlideField
                        type="range"
                        min={0.05}
                        max={0.95}
                        step={0.02}
                        value={String(hook.yFrac)}
                        settle={(v) => updateScalarHook(hook.id, { yFrac: Number(v) })}
                      />
                    </label>
                  </div>
                </div>
              );
            })}

            {data.availableResults.length > 0 ? (
              <div className="breakBox">
                <span className="subLabel">Show a value that follows its result</span>
                <select
                  aria-label="Hook source result"
                  value={hookResultId}
                  onChange={(e) => {
                    setHookResultId(e.target.value);
                    setHookPathIdx(0);
                  }}
                >
                  {data.availableResults.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.title}
                    </option>
                  ))}
                </select>
                {activeResultEntry &&
                activeResultEntry.scalarPaths.length > 0 ? (
                  <>
                    <select
                      aria-label="Hook scalar path"
                      value={hookPathIdx}
                      onChange={(e) => setHookPathIdx(Number(e.target.value))}
                    >
                      {activeResultEntry.scalarPaths.map((sp, i) => (
                        <option key={sp.path.join(".")} value={i}>
                          {sp.path.slice(1).join(".")} ({sp.preview})
                        </option>
                      ))}
                    </select>
                    <input
                      placeholder="Text before it, such as P = "
                      value={hookPrefix}
                      onChange={(e) => setHookPrefix(e.target.value)}
                    />
                    <button
                      type="button"
                      className="primary"
                      onClick={addScalarHook}
                    >
                      <Plus />
                      Add value
                    </button>
                  </>
                ) : (
                  <p className="mutedHint">
                    This result has no values yet.
                  </p>
                )}
              </div>
            ) : (
              <p className="mutedHint">
                Run an analysis first. Then its P value, R² or any other number
                can stand on the graph and follow every change.
              </p>
            )}

            {!result && <div className="inspDivider">Comparison brackets</div>}
            {def.brackets.map((br) => {
              const resolved = data.resolvedBrackets.find(
                (b) => b.id === br.id,
              );
              return (
                <div
                  key={br.id}
                  className={`seriesCard${selected?.bracketId === br.id ? " selected" : ""}`}
                >
                  <div className="seriesCardHead">
                    <strong className="truncate">
                      {data.categories[br.groupA] ?? `Group ${br.groupA + 1}`}{" "}
                      vs{" "}
                      {data.categories[br.groupB] ?? `Group ${br.groupB + 1}`} ·{" "}
                      {resolved?.label ?? br.label}
                    </strong>
                    <button
                      type="button"
                      className="ml-auto"
                      aria-label="Remove bracket"
                      onClick={() => removeBracket(br)}
                    >
                      <Trash2 />
                    </button>
                  </div>
                  {!br.resultSlot && (
                    <label>
                      Label
                      <TextField
                        value={br.label}
                        settle={(label) => updateBracket(br.id, { label })}
                      />
                    </label>
                  )}
                  <label>
                    Height offset ({Math.round(br.yOffsetPt)} pt)
                    <SlideField
                      type="range"
                      min={10}
                      max={140}
                      step={2}
                      value={String(br.yOffsetPt)}
                      settle={(v) => updateBracket(br.id, { yOffsetPt: Number(v) })}
                    />
                  </label>
                </div>
              );
            })}

            {!result && data.availableResults.some((r) => r.comparisons.length > 0) && (
              <div className="breakBox">
                <span className="subLabel">
                  From your results
                </span>
                {data.availableResults.flatMap((r) =>
                  r.comparisons
                    .filter((c) => placeOf(data, c.groupA) >= 0 && placeOf(data, c.groupB) >= 0)
                    .slice(0, 12)
                    .map((c) => (
                    <button
                      key={`${r.id}:${c.key}`}
                      type="button"
                      className="quickCompareBtn"
                      onClick={() =>
                        addBoundBracket(
                          r.id,
                          c.key,
                          c.stars,
                          c.groupA,
                          c.groupB,
                        )
                      }
                    >
                      <Plus />
                      <span className="truncate">{c.label}</span>
                      <span className="sigPill ml-auto">{c.stars}</span>
                    </button>
                  )),
                )}
              </div>
            )}

            {!result && data.categories.length >= 2 && (
              <div className="breakBox">
                <span className="subLabel">Your own bracket</span>
                <div className="inspRow2">
                  <select
                    aria-label="Bracket group A"
                    value={brGroupA}
                    onChange={(e) => setBrGroupA(Number(e.target.value))}
                  >
                    {data.categories.map((c, i) => (
                      <option key={i} value={i}>
                        {c}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Bracket group B"
                    value={brGroupB}
                    onChange={(e) => setBrGroupB(Number(e.target.value))}
                  >
                    {data.categories.map((c, i) => (
                      <option key={i} value={i}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="breakAdd">
                  <input
                    aria-label="Bracket label"
                    value={brLabel}
                    onChange={(e) => setBrLabel(e.target.value)}
                    placeholder="*** or p < 0.001"
                  />
                  <button
                    type="button"
                    aria-label="Add significance bracket"
                    onClick={addManualBracket}
                  >
                    <Plus />
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
