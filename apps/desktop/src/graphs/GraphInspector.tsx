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
  AxisBreak,
  AxisScale,
  AxisSpec,
  ErrorBarMode,
  GraphDataPayload,
  GraphDefinition,
  Input,
  MarkerShape,
  PlotType,
  ScalarHookSpec,
  SeriesStyle,
  SignificanceBracketSpec,
} from "../model";
import type { SelectableObject } from "./scene";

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

function parseOptionalNumber(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const v = Number(trimmed);
  return Number.isFinite(v) ? v : null;
}

export function GraphInspector({ data, selected, onUpdate }: Props) {
  const def = data.definition;
  const [tab, setTab] = useState<InspectorTab>("plot");

  // Local draft inputs for adding axis breaks
  const [yBreakStart, setYBreakStart] = useState("");
  const [yBreakEnd, setYBreakEnd] = useState("");
  const [xBreakStart, setXBreakStart] = useState("");
  const [xBreakEnd, setXBreakEnd] = useState("");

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
    if (selected.kind === "xAxis" || selected.kind === "yAxis") setTab("axes");
    else if (
      selected.kind === "series" ||
      selected.kind === "point" ||
      selected.kind === "legend"
    )
      setTab("series");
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

  const updateAxis = (which: "xAxis" | "yAxis", patch: Partial<AxisSpec>) => {
    const nextAxis: AxisSpec = { ...def[which], ...patch };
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

  const addBreak = (
    which: "xAxis" | "yAxis",
    startRaw: string,
    endRaw: string,
  ) => {
    const s = Number(startRaw);
    const e = Number(endRaw);
    if (!Number.isFinite(s) || !Number.isFinite(e) || s >= e) return;
    const axis = def[which];
    if (axis.scale !== "linear" && s <= 0) return;
    const nextBreaks: AxisBreak[] = [
      ...axis.breaks,
      { start: s, end: e, gapPt: 10 },
    ];
    updateAxis(which, { breaks: nextBreaks });
    if (which === "yAxis") {
      setYBreakStart("");
      setYBreakEnd("");
    } else {
      setXBreakStart("");
      setXBreakEnd("");
    }
  };

  const removeBreak = (which: "xAxis" | "yAxis", idx: number) => {
    const nextBreaks = def[which].breaks.filter((_, i) => i !== idx);
    updateAxis(which, { breaks: nextBreaks });
  };

  const updateSeriesStyle = (
    seriesId: string,
    idx: number,
    patch: Partial<SeriesStyle>,
  ) => {
    const cur: SeriesStyle = def.seriesStyles[seriesId] ?? {
      color: PALETTE[idx % PALETTE.length],
      shape: "circle",
      sizePt: 4.5,
      lineWidthPt: 1.75,
      fillOpacity: 0.78,
      showLine: false,
    };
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
    const idxA = nameA ? data.categories.findIndex((c) => c === nameA) : 0;
    const idxB = nameB
      ? data.categories.findIndex((c) => c === nameB)
      : Math.min(1, data.categories.length - 1);
    const a = idxA >= 0 ? idxA : 0;
    const b = idxB >= 0 && idxB !== a ? idxB : a === 0 ? 1 : 0;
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

  return (
    <aside className="graphInspector" aria-label="Graph inspector">
      <div className="inspTabs">
        <button
          type="button"
          className={tab === "plot" ? "active" : ""}
          onClick={() => setTab("plot")}
        >
          <SlidersHorizontal />
          Plot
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
          Series
        </button>
        <button
          type="button"
          className={tab === "annotations" ? "active" : ""}
          onClick={() => setTab("annotations")}
        >
          <Sparkles />
          Stats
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
                    <option value="bar">Bar plot</option>
                    <option value="stackedBar">Stacked bar plot</option>
                    <option value="pie">Pie chart</option>
                    <option value="box">Box &amp; whisker plot</option>
                    <option value="violin">Violin plot (KDE)</option>
                    <option value="scatter">Scatter / XY plot</option>
                    <option value="bubble">Bubble plot</option>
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
              <input
                value={def.title}
                onChange={(e) => commitDef({ title: e.target.value })}
                placeholder="Optional figure title"
              />
            </label>

            {data.schemaKind !== "multipleVariables" && (
              <label className="checkRow">
                <input
                  type="checkbox"
                  checked={def.showPoints}
                  onChange={(e) => commitDef({ showPoints: e.target.checked })}
                />
                {data.schemaKind === "survival"
                  ? "Show censor ticks"
                  : "Overlay individual data points"}
              </label>
            )}

            {data.schemaKind === "xy" && (
              <label className="checkRow">
                <input
                  type="checkbox"
                  checked={def.showCurve}
                  onChange={(e) => commitDef({ showCurve: e.target.checked })}
                />
                Show linked regression curve &amp; 95% band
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

            <div className="inspDivider">Physical geometry (Office points)</div>
            <div className="inspRow2">
              <label>
                Width (pt)
                <input
                  type="number"
                  min={200}
                  max={2400}
                  step={10}
                  value={def.widthPt}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    if (v >= 200 && v <= 2400) commitDef({ widthPt: v });
                  }}
                />
              </label>
              <label>
                Height (pt)
                <input
                  type="number"
                  min={140}
                  max={2400}
                  step={10}
                  value={def.heightPt}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    if (v >= 140 && v <= 2400) commitDef({ heightPt: v });
                  }}
                />
              </label>
            </div>
            <label>
              Font size (pt)
              <input
                type="number"
                min={7}
                max={24}
                step={0.5}
                value={def.fontSizePt}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  if (v >= 7 && v <= 24) commitDef({ fontSizePt: v });
                }}
              />
            </label>
          </div>
        )}

        {tab === "axes" && (
          <div className="inspSection">
            <div className="inspDivider">Y Axis</div>
            <label>
              Y Axis title
              <input
                value={def.yAxis.title}
                onChange={(e) => updateAxis("yAxis", { title: e.target.value })}
              />
            </label>
            {data.schemaKind !== "survival" && (
              <>
                <label>
                  Y Scale
                  <select
                    aria-label="Y Scale"
                    value={def.yAxis.scale}
                    onChange={(e) =>
                      updateAxis("yAxis", {
                        scale: e.target.value as AxisScale,
                      })
                    }
                  >
                    <option value="linear">Linear</option>
                    <option value="log10">Log 10</option>
                    <option value="log2">Log 2</option>
                  </select>
                </label>
                <div className="inspRow2">
                  <label>
                    Min
                    <input
                      type="number"
                      step="any"
                      placeholder="Auto"
                      value={def.yAxis.min ?? ""}
                      onChange={(e) =>
                        updateAxis("yAxis", {
                          min: parseOptionalNumber(e.target.value),
                        })
                      }
                    />
                  </label>
                  <label>
                    Max
                    <input
                      type="number"
                      step="any"
                      placeholder="Auto"
                      value={def.yAxis.max ?? ""}
                      onChange={(e) =>
                        updateAxis("yAxis", {
                          max: parseOptionalNumber(e.target.value),
                        })
                      }
                    />
                  </label>
                </div>
                <label className="checkRow">
                  <input
                    type="checkbox"
                    checked={def.yAxis.showGrid}
                    onChange={(e) =>
                      updateAxis("yAxis", { showGrid: e.target.checked })
                    }
                  />
                  Show Y gridlines
                </label>

                <div className="breakBox">
                  <span className="subLabel">Y Axis breaks</span>
                  {def.yAxis.breaks.map((b, idx) => (
                    <div key={idx} className="breakChip">
                      <span>
                        {b.start} ∥ {b.end}
                      </span>
                      <button
                        type="button"
                        aria-label="Remove Y break"
                        onClick={() => removeBreak("yAxis", idx)}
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
                      aria-label="Y break start"
                      value={yBreakStart}
                      onChange={(e) => setYBreakStart(e.target.value)}
                    />
                    <input
                      type="number"
                      step="any"
                      placeholder="End"
                      aria-label="Y break end"
                      value={yBreakEnd}
                      onChange={(e) => setYBreakEnd(e.target.value)}
                    />
                    <button
                      type="button"
                      aria-label="Add Y break"
                      onClick={() => addBreak("yAxis", yBreakStart, yBreakEnd)}
                    >
                      <Plus />
                    </button>
                  </div>
                </div>
              </>
            )}
            <div className="inspDivider">X Axis</div>
            <label>
              X Axis title
              <input
                value={def.xAxis.title}
                onChange={(e) => updateAxis("xAxis", { title: e.target.value })}
              />
            </label>
            {(data.schemaKind === "xy" ||
              data.schemaKind === "multipleVariables") && (
              <>
                <label>
                  X Scale
                  <select
                    aria-label="X Scale"
                    value={def.xAxis.scale}
                    onChange={(e) =>
                      updateAxis("xAxis", {
                        scale: e.target.value as AxisScale,
                      })
                    }
                  >
                    <option value="linear">Linear</option>
                    <option value="log10">Log 10</option>
                    <option value="log2">Log 2</option>
                  </select>
                </label>
                <div className="inspRow2">
                  <label>
                    Min
                    <input
                      type="number"
                      step="any"
                      placeholder="Auto"
                      value={def.xAxis.min ?? ""}
                      onChange={(e) =>
                        updateAxis("xAxis", {
                          min: parseOptionalNumber(e.target.value),
                        })
                      }
                    />
                  </label>
                  <label>
                    Max
                    <input
                      type="number"
                      step="any"
                      placeholder="Auto"
                      value={def.xAxis.max ?? ""}
                      onChange={(e) =>
                        updateAxis("xAxis", {
                          max: parseOptionalNumber(e.target.value),
                        })
                      }
                    />
                  </label>
                </div>
                <label className="checkRow">
                  <input
                    type="checkbox"
                    checked={def.xAxis.showGrid}
                    onChange={(e) =>
                      updateAxis("xAxis", { showGrid: e.target.checked })
                    }
                  />
                  Show X gridlines
                </label>
                <div className="breakBox">
                  <span className="subLabel">X Axis breaks</span>
                  {def.xAxis.breaks.map((b, idx) => (
                    <div key={idx} className="breakChip">
                      <span>
                        {b.start} ∥ {b.end}
                      </span>
                      <button
                        type="button"
                        aria-label="Remove X break"
                        onClick={() => removeBreak("xAxis", idx)}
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
                      aria-label="X break start"
                      value={xBreakStart}
                      onChange={(e) => setXBreakStart(e.target.value)}
                    />
                    <input
                      type="number"
                      step="any"
                      placeholder="End"
                      aria-label="X break end"
                      value={xBreakEnd}
                      onChange={(e) => setXBreakEnd(e.target.value)}
                    />
                    <button
                      type="button"
                      aria-label="Add X break"
                      onClick={() => addBreak("xAxis", xBreakStart, xBreakEnd)}
                    >
                      <Plus />
                    </button>
                  </div>
                </div>
              </>
            )}
          </div>
        )}

        {tab === "series" && (
          <div className="inspSection">
            {data.series.map((s, idx) => {
              const st: SeriesStyle = def.seriesStyles[s.id] ?? {
                color: PALETTE[idx % PALETTE.length],
                shape: "circle",
                sizePt: 4.5,
                lineWidthPt: 1.75,
                fillOpacity: 0.78,
                showLine: false,
              };
              const isSelected = selected?.seriesId === s.id;
              return (
                <div
                  key={s.id}
                  className={`seriesCard${isSelected ? " selected" : ""}`}
                >
                  <div className="seriesCardHead">
                    <input
                      type="color"
                      aria-label={`Color for ${s.title}`}
                      value={st.color}
                      onChange={(e) =>
                        updateSeriesStyle(s.id, idx, { color: e.target.value })
                      }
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
                      <input
                        type="number"
                        min={2}
                        max={12}
                        step={0.5}
                        value={st.sizePt}
                        onChange={(e) => {
                          const v = Number(e.target.value);
                          if (v >= 2 && v <= 12)
                            updateSeriesStyle(s.id, idx, { sizePt: v });
                        }}
                      />
                    </label>
                  </div>
                  <label>
                    Opacity ({Math.round(st.fillOpacity * 100)}%)
                    <input
                      type="range"
                      min={0.2}
                      max={1}
                      step={0.05}
                      value={st.fillOpacity}
                      onChange={(e) =>
                        updateSeriesStyle(s.id, idx, {
                          fillOpacity: Number(e.target.value),
                        })
                      }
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
                      Connect series means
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
              DAG Scalar Hooks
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
                      <span className="badge stale">stale</span>
                    )}
                    <button
                      type="button"
                      className="ml-auto"
                      aria-label="Remove scalar hook"
                      onClick={() => removeScalarHook(hook)}
                    >
                      <Trash2 />
                    </button>
                  </div>
                  <label>
                    Prefix
                    <input
                      value={hook.labelPrefix}
                      onChange={(e) =>
                        updateScalarHook(hook.id, {
                          labelPrefix: e.target.value,
                        })
                      }
                    />
                  </label>
                  <div className="inspRow2">
                    <label>
                      X ({Math.round(hook.xFrac * 100)}%)
                      <input
                        type="range"
                        min={0.05}
                        max={0.95}
                        step={0.02}
                        value={hook.xFrac}
                        onChange={(e) =>
                          updateScalarHook(hook.id, {
                            xFrac: Number(e.target.value),
                          })
                        }
                      />
                    </label>
                    <label>
                      Y ({Math.round(hook.yFrac * 100)}%)
                      <input
                        type="range"
                        min={0.05}
                        max={0.95}
                        step={0.02}
                        value={hook.yFrac}
                        onChange={(e) =>
                          updateScalarHook(hook.id, {
                            yFrac: Number(e.target.value),
                          })
                        }
                      />
                    </label>
                  </div>
                </div>
              );
            })}

            {data.availableResults.length > 0 ? (
              <div className="breakBox">
                <span className="subLabel">Bind live result scalar</span>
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
                      placeholder="Label prefix (e.g. p = )"
                      value={hookPrefix}
                      onChange={(e) => setHookPrefix(e.target.value)}
                    />
                    <button
                      type="button"
                      className="primary"
                      onClick={addScalarHook}
                    >
                      <Plus />
                      Add scalar hook
                    </button>
                  </>
                ) : (
                  <p className="mutedHint">
                    Run the linked analysis first to populate live scalars.
                  </p>
                )}
              </div>
            ) : (
              <p className="mutedHint">
                Run an analysis on this project to bind live DAG scalar
                callouts.
              </p>
            )}

            <div className="inspDivider">Significance Brackets</div>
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
                      <input
                        value={br.label}
                        onChange={(e) =>
                          updateBracket(br.id, { label: e.target.value })
                        }
                      />
                    </label>
                  )}
                  <label>
                    Height offset ({Math.round(br.yOffsetPt)} pt)
                    <input
                      type="range"
                      min={10}
                      max={140}
                      step={2}
                      value={br.yOffsetPt}
                      onChange={(e) =>
                        updateBracket(br.id, {
                          yOffsetPt: Number(e.target.value),
                        })
                      }
                    />
                  </label>
                </div>
              );
            })}

            {data.availableResults.some((r) => r.comparisons.length > 0) && (
              <div className="breakBox">
                <span className="subLabel">
                  Quick-link from statistical results
                </span>
                {data.availableResults.flatMap((r) =>
                  r.comparisons.slice(0, 6).map((c) => (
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

            {data.categories.length >= 2 && (
              <div className="breakBox">
                <span className="subLabel">Add manual bracket</span>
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
