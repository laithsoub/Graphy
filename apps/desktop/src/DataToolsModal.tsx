import { useState, type FormEvent } from "react";
import {
  Filter,
  GitBranch,
  Plus,
  Shuffle,
  Sliders,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { bands, letters, type DAGNode, type DataNode } from "./model";

export type DataToolTab =
  | "transform"
  | "process"
  | "filter"
  | "reshape"
  | "simulate";

type Props = {
  source?: DataNode;
  infoNodes?: DAGNode[];
  initialTab?: DataToolTab;
  onClose: () => void;
  onSubmit: (cmd: Record<string, unknown>) => Promise<boolean>;
};

type FilterRuleDraft = { column: number; op: string; value: string };

type ProcessOp =
  | "normalize"
  | "transformConcentrations"
  | "pruneRows"
  | "transpose"
  | "fractionOfTotal"
  | "rowStatistics";

export function DataToolsModal({
  source,
  infoNodes = [],
  initialTab = "transform",
  onClose,
  onSubmit,
}: Props) {
  const schema = source?.payload.table.schema;
  const colBands = schema ? bands(schema) : [];
  const flatCols: { index: number; label: string; role?: string }[] = [];
  if (schema) {
    let idx = 0;
    for (const b of colBands) {
      for (let rep = 0; rep < b.count; rep++) {
        const role =
          schema.kind === "multipleVariables"
            ? schema.columns[idx]?.role
            : undefined;
        flatCols.push({
          index: idx,
          label:
            b.count === 1
              ? `${letters(idx)} · ${b.title}`
              : `${letters(idx)} · ${b.title}:${rep + 1}`,
          role,
        });
        idx++;
      }
    }
  }

  const canLongToWide = schema?.kind === "multipleVariables";
  const canWideToLong =
    schema?.kind === "column" ||
    schema?.kind === "grouped" ||
    schema?.kind === "xy" ||
    schema?.kind === "nested" ||
    schema?.kind === "contingency" ||
    schema?.kind === "partsOfWhole";
  const isXy = schema?.kind === "xy";
  const canRowStats = schema?.kind === "xy" || schema?.kind === "grouped";
  const sourceIsDerived = Boolean(source?.payload.table.derivation);

  const [tab, setTab] = useState<DataToolTab>(!source ? "simulate" : initialTab);

  // Transform
  const [tfKind, setTfKind] = useState("log10");
  const [tfTarget, setTfTarget] = useState("y");
  const [tfBaseline, setTfBaseline] = useState("0");
  const [tfCustom, setTfCustom] = useState("log10(y + 1)");
  const [tfInPlace, setTfInPlace] = useState(false);
  const [tfLive, setTfLive] = useState(true);
  const [tfInfoId, setTfInfoId] = useState(infoNodes[0]?.id ?? "");
  const [tfTitle, setTfTitle] = useState("");

  // Process (Group A live Green-Grid)
  const [procOp, setProcOp] = useState<ProcessOp>(
    isXy ? "transformConcentrations" : "normalize",
  );
  const [procTitle, setProcTitle] = useState("");
  const [concFrom, setConcFrom] = useState("uM");
  const [concTo, setConcTo] = useState("log10M");
  const [normScale, setNormScale] = useState("percent");
  const [normZeroMode, setNormZeroMode] = useState("min");
  const [normHundredMode, setNormHundredMode] = useState("max");
  const [normZeroVal, setNormZeroVal] = useState("0");
  const [normHundredVal, setNormHundredVal] = useState("100");
  const [normInfoId, setNormInfoId] = useState(infoNodes[0]?.id ?? "");
  const [normZeroConst, setNormZeroConst] = useState("");
  const [normHundredConst, setNormHundredConst] = useState("");
  const [pruneStep, setPruneStep] = useState("2");
  const [pruneMode, setPruneMode] = useState("everyNth");
  const [fracBasis, setFracBasis] = useState("column");
  const [fracPercent, setFracPercent] = useState(true);
  const [rowStatMetric, setRowStatMetric] = useState("meanSdN");

  // Filter
  const [matchAll, setMatchAll] = useState(true);
  const [filterTitle, setFilterTitle] = useState("");
  const [rules, setRules] = useState<FilterRuleDraft[]>([
    { column: 0, op: "gt", value: "0" },
  ]);

  // Reshape
  const [reshapeMode, setReshapeMode] = useState<"wideToLong" | "longToWide">(
    canLongToWide ? "longToWide" : "wideToLong",
  );
  const [reshapeTitle, setReshapeTitle] = useState("");
  const firstCatIdx = flatCols.find((c) => c.role === "categorical")?.index ?? 0;
  const firstNumIdx =
    flatCols.find((c) => c.role === "continuous")?.index ??
    Math.min(1, Math.max(0, flatCols.length - 1));
  const [groupCol, setGroupCol] = useState(firstCatIdx);
  const [valueCol, setValueCol] = useState(firstNumIdx);

  // Simulate
  const [simKind, setSimKind] = useState("xyCurve");
  const [simTitle, setSimTitle] = useState("");
  const [simSeed, setSimSeed] = useState("42");
  const [simN, setSimN] = useState("15");
  const [simGroups, setSimGroups] = useState("2");
  const [simReps, setSimReps] = useState("3");
  const [simNoise, setSimNoise] = useState("2.5");
  const [simModel, setSimModel] = useState("fourPL");
  const [simFormula, setSimFormula] = useState("100 / (1 + exp(-x))");
  const [simEffect, setSimEffect] = useState("5");
  const [simClusterSd, setSimClusterSd] = useState("3");
  const [simHr, setSimHr] = useState("0.45");
  const [simCensor, setSimCensor] = useState("0.2");

  const activeInfoConstants = (infoId: string): string[] => {
    const node = infoNodes.find((n) => n.id === infoId);
    if (!node || node.payload.kind !== "info") return [];
    return Object.keys(node.payload.constants ?? {});
  };

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    let cmd: Record<string, unknown>;
    if (tab === "transform") {
      if (!source) return;
      const inPlace = !sourceIsDerived && tfInPlace;
      cmd = {
        op: "transformTable",
        source: source.id,
        title: tfTitle.trim() || undefined,
        kind: tfKind,
        target: tfTarget,
        baselineValue: Number(tfBaseline) || 0,
        customFormula: tfKind === "custom" ? tfCustom : undefined,
        inPlace,
        live: !inPlace && tfLive,
        infoId:
          tfKind === "custom" && tfInfoId ? tfInfoId : undefined,
      };
    } else if (tab === "process") {
      if (!source) return;
      let derivation: Record<string, unknown>;
      if (procOp === "transformConcentrations") {
        derivation = {
          kind: "transformConcentrations",
          fromUnit: concFrom,
          toUnit: concTo,
        };
      } else if (procOp === "normalize") {
        derivation = {
          kind: "normalize",
          scale: normScale,
          zeroMode: normZeroMode,
          hundredMode: normHundredMode,
          zeroValue: Number(normZeroVal) || 0,
          hundredValue: Number(normHundredVal) || 100,
          ...(normZeroConst ? { zeroConstant: normZeroConst } : {}),
          ...(normHundredConst ? { hundredConstant: normHundredConst } : {}),
          ...(normInfoId && (normZeroConst || normHundredConst)
            ? { infoId: normInfoId }
            : {}),
        };
      } else if (procOp === "pruneRows") {
        derivation = {
          kind: "pruneRows",
          step: Math.max(2, Math.floor(Number(pruneStep) || 2)),
          mode: pruneMode,
        };
      } else if (procOp === "transpose") {
        derivation = { kind: "transpose" };
      } else if (procOp === "fractionOfTotal") {
        derivation = {
          kind: "fractionOfTotal",
          basis: fracBasis,
          percent: fracPercent,
        };
      } else {
        derivation = {
          kind: "rowStatistics",
          metric: rowStatMetric,
        };
      }
      cmd = {
        op: "processTable",
        source: source.id,
        title: procTitle.trim() || undefined,
        derivation,
      };
    } else if (tab === "filter") {
      if (!source) return;
      cmd = {
        op: "filterTable",
        source: source.id,
        title: filterTitle.trim() || undefined,
        matchAll,
        live: true,
        rules: rules.map((r) => ({
          column: r.column,
          op: r.op,
          value: r.value,
        })),
      };
    } else if (tab === "reshape") {
      if (!source) return;
      cmd = {
        op: "reshapeTable",
        source: source.id,
        title: reshapeTitle.trim() || undefined,
        mode: reshapeMode,
        ...(reshapeMode === "longToWide" ? { groupCol, valueCol } : {}),
      };
    } else {
      cmd = {
        op: "simulateData",
        title: simTitle.trim() || undefined,
        kind: simKind,
        seed: Math.max(0, Math.floor(Number(simSeed) || 42)),
        nPoints: Math.max(3, Math.floor(Number(simN) || 12)),
        groups: Math.max(1, Math.floor(Number(simGroups) || 2)),
        replicates: Math.max(1, Math.floor(Number(simReps) || 3)),
        noiseSd: Math.max(0, Number(simNoise) || 0),
        model: simKind === "xyCurve" ? simModel : undefined,
        customFormula:
          simKind === "xyCurve" && simModel === "custom"
            ? simFormula
            : undefined,
        effectSize: Number(simEffect) || 0,
        clusterSd: Number(simClusterSd) || 0,
        hazardRatio: Number(simHr) || 0.45,
        censorRate: Number(simCensor) || 0.2,
      };
    }
    if (await onSubmit(cmd)) onClose();
  }

  return (
    <div
      className="shade"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <form
        className="analyzeForm"
        role="dialog"
        aria-modal="true"
        aria-label="Data tools & simulation"
        onSubmit={handleSubmit}
      >
        <div className="flex items-center">
          <h2 className="flex items-center gap-2">
            <Sliders />
            {source ? `Data tools · ${source.title}` : "Simulate data table"}
          </h2>
          <button
            className="ml-auto"
            type="button"
            aria-label="Close"
            onClick={onClose}
          >
            <X />
          </button>
        </div>

        <div className="dataToolTabs">
          {source && (
            <>
              <button
                type="button"
                className={tab === "transform" ? "active" : ""}
                onClick={() => setTab("transform")}
              >
                <Sliders />
                Transform
              </button>
              <button
                type="button"
                className={tab === "process" ? "active" : ""}
                onClick={() => setTab("process")}
              >
                <GitBranch />
                Process
              </button>
              <button
                type="button"
                className={tab === "filter" ? "active" : ""}
                onClick={() => setTab("filter")}
              >
                <Filter />
                Filter
              </button>
              {(canWideToLong || canLongToWide) && (
                <button
                  type="button"
                  className={tab === "reshape" ? "active" : ""}
                  onClick={() => setTab("reshape")}
                >
                  <Shuffle />
                  Reshape
                </button>
              )}
            </>
          )}
          <button
            type="button"
            className={tab === "simulate" ? "active" : ""}
            onClick={() => setTab("simulate")}
          >
            <Sparkles />
            Simulate
          </button>
        </div>

        {tab === "transform" && source && (
          <>
            <div className="flex gap-3">
              <label>
                Transformation
                <select
                  aria-label="Transformation"
                  value={tfKind}
                  onChange={(e) => setTfKind(e.target.value)}
                >
                  <option value="log10">Log₁₀(Y)</option>
                  <option value="ln">Natural log ln(Y)</option>
                  <option value="log2">Log₂(Y)</option>
                  <option value="pow10">Antilog 10^Y</option>
                  <option value="exp">Exponential exp(Y)</option>
                  <option value="sqrt">Square root √Y</option>
                  <option value="reciprocal">Reciprocal 1/Y</option>
                  <option value="logit">Logit ln(Y / (1 − Y))</option>
                  <option value="probit">Probit Φ⁻¹(Y)</option>
                  <option value="normalize0_100">Normalize 0–100%</option>
                  <option value="zScore">Standardize (Z-score)</option>
                  <option value="baselineSubtract">Baseline subtract (Y − B)</option>
                  <option value="percentOfBaseline">% of baseline (100 × Y / B)</option>
                  <option value="custom">Custom formula</option>
                </select>
              </label>
              {(schema?.kind === "xy" || schema?.kind === "survival") && (
                <label>
                  Apply to
                  <select
                    aria-label="Apply to"
                    value={tfTarget}
                    onChange={(e) => setTfTarget(e.target.value)}
                  >
                    <option value="y">Y columns</option>
                    <option value="x">X column</option>
                    <option value="all">Both X &amp; Y</option>
                  </select>
                </label>
              )}
            </div>
            {(tfKind === "baselineSubtract" || tfKind === "percentOfBaseline") && (
              <label>
                Baseline value (B)
                <input
                  type="number"
                  step="any"
                  value={tfBaseline}
                  onChange={(e) => setTfBaseline(e.target.value)}
                />
              </label>
            )}
            {tfKind === "custom" && (
              <>
                <label>
                  Custom transform expression (uses y, x, row, or {"{{Constant}}"})
                  <input
                    value={tfCustom}
                    onChange={(e) => setTfCustom(e.target.value)}
                    placeholder="log10(y + 1)"
                  />
                </label>
                {infoNodes.length > 0 && (
                  <label>
                    Info sheet for {"{{Constant}}"} hooks (optional)
                    <select
                      aria-label="Info sheet constants"
                      value={tfInfoId}
                      onChange={(e) => setTfInfoId(e.target.value)}
                    >
                      <option value="">None</option>
                      {infoNodes.map((n) => (
                        <option key={n.id} value={n.id}>
                          {n.title}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </>
            )}
            {!sourceIsDerived && (
              <label className="checkRow">
                <input
                  type="checkbox"
                  checked={tfInPlace}
                  onChange={(e) => setTfInPlace(e.target.checked)}
                />
                Transform in place (otherwise creates a derived table; supports Undo)
              </label>
            )}
            {(sourceIsDerived || !tfInPlace) && (
              <>
                <label className="checkRow">
                  <input
                    type="checkbox"
                    checked={tfLive}
                    onChange={(e) => setTfLive(e.target.checked)}
                  />
                  Keep live (Green-Grid · updates automatically when source changes)
                </label>
                <label>
                  New table name (optional)
                  <input
                    value={tfTitle}
                    onChange={(e) => setTfTitle(e.target.value)}
                    placeholder={`Transform (${tfKind}) of ${source.title}`}
                  />
                </label>
              </>
            )}
          </>
        )}

        {tab === "process" && source && (
          <>
            <label>
              Live Green-Grid processing operation
              <select
                aria-label="Processing operation"
                value={procOp}
                onChange={(e) => setProcOp(e.target.value as ProcessOp)}
              >
                {isXy && (
                  <option value="transformConcentrations">
                    Transform concentrations (X units → log₁₀ M or molar units)
                  </option>
                )}
                <option value="normalize">
                  Normalize (0–100% or 0–1 with anchors &amp; Info constants)
                </option>
                <option value="pruneRows">
                  Prune rows (keep every Nth or average blocks of N)
                </option>
                <option value="transpose">Transpose X &amp; Y (swap rows and columns)</option>
                <option value="fractionOfTotal">
                  Fraction of total (row, column, or grand total)
                </option>
                {canRowStats && (
                  <option value="rowStatistics">
                    Row statistics (collapse replicates to Mean/SD/SEM/N)
                  </option>
                )}
              </select>
            </label>

            {procOp === "transformConcentrations" && (
              <div className="flex gap-3">
                <label>
                  Input X unit
                  <select
                    aria-label="Input unit"
                    value={concFrom}
                    onChange={(e) => setConcFrom(e.target.value)}
                  >
                    <option value="M">M (molar)</option>
                    <option value="mM">mM (millimolar)</option>
                    <option value="uM">µM (micromolar)</option>
                    <option value="nM">nM (nanomolar)</option>
                    <option value="pM">pM (picomolar)</option>
                  </select>
                </label>
                <label>
                  Output X unit
                  <select
                    aria-label="Output unit"
                    value={concTo}
                    onChange={(e) => setConcTo(e.target.value)}
                  >
                    <option value="log10M">log₁₀(M)</option>
                    <option value="M">M (molar)</option>
                    <option value="mM">mM</option>
                    <option value="uM">µM</option>
                    <option value="nM">nM</option>
                    <option value="pM">pM</option>
                  </select>
                </label>
              </div>
            )}

            {procOp === "normalize" && (
              <>
                <div className="flex gap-3">
                  <label>
                    Output scale
                    <select
                      aria-label="Normalize scale"
                      value={normScale}
                      onChange={(e) => setNormScale(e.target.value)}
                    >
                      <option value="percent">Percentages (0–100%)</option>
                      <option value="fraction">Fractions (0–1)</option>
                    </select>
                  </label>
                  {infoNodes.length > 0 && (
                    <label>
                      Info sheet constants (optional)
                      <select
                        aria-label="Normalize Info sheet"
                        value={normInfoId}
                        onChange={(e) => {
                          setNormInfoId(e.target.value);
                          setNormZeroConst("");
                          setNormHundredConst("");
                        }}
                      >
                        <option value="">None</option>
                        {infoNodes.map((n) => (
                          <option key={n.id} value={n.id}>
                            {n.title}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </div>
                <div className="flex gap-3">
                  <label>
                    0% anchor
                    <select
                      aria-label="Zero anchor"
                      value={normZeroMode}
                      onChange={(e) => setNormZeroMode(e.target.value)}
                    >
                      <option value="min">Smallest value in column</option>
                      <option value="firstRow">First populated row</option>
                      <option value="value">Fixed value / Info constant</option>
                    </select>
                  </label>
                  {normZeroMode === "value" && (
                    <label>
                      0% value
                      <input
                        type="number"
                        step="any"
                        value={normZeroVal}
                        onChange={(e) => setNormZeroVal(e.target.value)}
                      />
                    </label>
                  )}
                  {normZeroMode === "value" &&
                    activeInfoConstants(normInfoId).length > 0 && (
                      <label>
                        Or {"{{Constant}}"}
                        <select
                          value={normZeroConst}
                          onChange={(e) => setNormZeroConst(e.target.value)}
                        >
                          <option value="">Numeric value</option>
                          {activeInfoConstants(normInfoId).map((k) => (
                            <option key={k} value={k}>
                              {`{{${k}}}`}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                </div>
                <div className="flex gap-3">
                  <label>
                    100% anchor
                    <select
                      aria-label="Hundred anchor"
                      value={normHundredMode}
                      onChange={(e) => setNormHundredMode(e.target.value)}
                    >
                      <option value="max">Largest value in column</option>
                      <option value="lastRow">Last populated row</option>
                      <option value="value">Fixed value / Info constant</option>
                    </select>
                  </label>
                  {normHundredMode === "value" && (
                    <label>
                      100% value
                      <input
                        type="number"
                        step="any"
                        value={normHundredVal}
                        onChange={(e) => setNormHundredVal(e.target.value)}
                      />
                    </label>
                  )}
                  {normHundredMode === "value" &&
                    activeInfoConstants(normInfoId).length > 0 && (
                      <label>
                        Or {"{{Constant}}"}
                        <select
                          value={normHundredConst}
                          onChange={(e) => setNormHundredConst(e.target.value)}
                        >
                          <option value="">Numeric value</option>
                          {activeInfoConstants(normInfoId).map((k) => (
                            <option key={k} value={k}>
                              {`{{${k}}}`}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                </div>
              </>
            )}

            {procOp === "pruneRows" && (
              <div className="flex gap-3">
                <label>
                  Pruning mode
                  <select
                    aria-label="Pruning mode"
                    value={pruneMode}
                    onChange={(e) => setPruneMode(e.target.value)}
                  >
                    <option value="everyNth">Keep every Nth row</option>
                    <option value="averageBlocks">Average consecutive blocks of N rows</option>
                  </select>
                </label>
                <label>
                  N (block / stride size)
                  <input
                    type="number"
                    min="2"
                    max="10000"
                    value={pruneStep}
                    onChange={(e) => setPruneStep(e.target.value)}
                  />
                </label>
              </div>
            )}

            {procOp === "fractionOfTotal" && (
              <div className="flex gap-3 items-center">
                <label>
                  Divide each value by
                  <select
                    aria-label="Fraction basis"
                    value={fracBasis}
                    onChange={(e) => setFracBasis(e.target.value)}
                  >
                    <option value="column">Column total</option>
                    <option value="row">Row total</option>
                    <option value="grand">Grand total (entire table)</option>
                  </select>
                </label>
                <label className="checkRow">
                  <input
                    type="checkbox"
                    checked={fracPercent}
                    onChange={(e) => setFracPercent(e.target.checked)}
                  />
                  Express as percentages (× 100)
                </label>
              </div>
            )}

            {procOp === "rowStatistics" && (
              <label>
                Row summary output
                <select
                  aria-label="Row statistic metric"
                  value={rowStatMetric}
                  onChange={(e) => setRowStatMetric(e.target.value)}
                >
                  <option value="meanSdN">Mean, SD, N (summary subcolumns)</option>
                  <option value="meanSemN">Mean, SEM, N (summary subcolumns)</option>
                  <option value="mean">Row mean</option>
                  <option value="sd">Row SD</option>
                  <option value="sem">Row SEM</option>
                  <option value="median">Row median</option>
                  <option value="total">Row sum / total</option>
                </select>
              </label>
            )}

            <label>
              Derived Green-Grid table name (optional)
              <input
                value={procTitle}
                onChange={(e) => setProcTitle(e.target.value)}
                placeholder={`${procOp} of ${source.title}`}
              />
            </label>
          </>
        )}

        {tab === "filter" && source && (
          <>
            <div className="flex gap-3 items-center">
              <label>
                Combine rules
                <select
                  value={matchAll ? "all" : "any"}
                  onChange={(e) => setMatchAll(e.target.value === "all")}
                >
                  <option value="all">Match ALL conditions (AND)</option>
                  <option value="any">Match ANY condition (OR)</option>
                </select>
              </label>
              <label>
                New table name (optional)
                <input
                  value={filterTitle}
                  onChange={(e) => setFilterTitle(e.target.value)}
                  placeholder={`Filtered ${source.title}`}
                />
              </label>
            </div>
            <div className="flex flex-col gap-2">
              {rules.map((rule, idx) => (
                <div key={idx} className="flex gap-2 items-end">
                  <label className="flex-1">
                    Column
                    <select
                      value={rule.column}
                      onChange={(e) =>
                        setRules((rs) =>
                          rs.map((item, i) =>
                            i === idx
                              ? { ...item, column: Number(e.target.value) }
                              : item,
                          ),
                        )
                      }
                    >
                      {flatCols.map((c) => (
                        <option key={c.index} value={c.index}>
                          {c.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Condition
                    <select
                      value={rule.op}
                      onChange={(e) =>
                        setRules((rs) =>
                          rs.map((item, i) =>
                            i === idx ? { ...item, op: e.target.value } : item,
                          ),
                        )
                      }
                    >
                      <option value="gt">&gt;</option>
                      <option value="gte">&ge;</option>
                      <option value="lt">&lt;</option>
                      <option value="lte">&le;</option>
                      <option value="eq">=</option>
                      <option value="neq">&ne;</option>
                      <option value="contains">contains</option>
                      <option value="notEmpty">is not empty</option>
                      <option value="notExcluded">is included</option>
                    </select>
                  </label>
                  {rule.op !== "notEmpty" && rule.op !== "notExcluded" && (
                    <label>
                      Value
                      <input
                        value={rule.value}
                        onChange={(e) =>
                          setRules((rs) =>
                            rs.map((item, i) =>
                              i === idx
                                ? { ...item, value: e.target.value }
                                : item,
                            ),
                          )
                        }
                      />
                    </label>
                  )}
                  {rules.length > 1 && (
                    <button
                      type="button"
                      aria-label="Remove rule"
                      onClick={() =>
                        setRules((rs) => rs.filter((_, i) => i !== idx))
                      }
                    >
                      <Trash2 />
                    </button>
                  )}
                </div>
              ))}
              <button
                type="button"
                onClick={() =>
                  setRules((rs) => [...rs, { column: 0, op: "gt", value: "0" }])
                }
              >
                <Plus />
                Add condition
              </button>
            </div>
          </>
        )}

        {tab === "reshape" && source && (
          <>
            <label>
              Reshape direction
              <select
                aria-label="Reshape direction"
                value={reshapeMode}
                onChange={(e) =>
                  setReshapeMode(e.target.value as "wideToLong" | "longToWide")
                }
              >
                {canWideToLong && (
                  <option value="wideToLong">
                    Wide → Long (stack into tidy Multiple Variables table)
                  </option>
                )}
                {canLongToWide && (
                  <option value="longToWide">
                    Long → Wide (unstack by group into Column table)
                  </option>
                )}
              </select>
            </label>
            {reshapeMode === "longToWide" && (
              <div className="flex gap-3">
                <label>
                  Grouping variable
                  <select
                    value={groupCol}
                    onChange={(e) => setGroupCol(Number(e.target.value))}
                  >
                    {flatCols.map((c) => (
                      <option key={c.index} value={c.index}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Continuous value variable
                  <select
                    value={valueCol}
                    onChange={(e) => setValueCol(Number(e.target.value))}
                  >
                    {flatCols
                      .filter((c) => c.role === "continuous")
                      .map((c) => (
                        <option key={c.index} value={c.index}>
                          {c.label}
                        </option>
                      ))}
                  </select>
                </label>
              </div>
            )}
            <label>
              New table name (optional)
              <input
                value={reshapeTitle}
                onChange={(e) => setReshapeTitle(e.target.value)}
                placeholder={
                  reshapeMode === "longToWide"
                    ? `Unstacked ${source.title}`
                    : `Stacked ${source.title}`
                }
              />
            </label>
          </>
        )}

        {tab === "simulate" && (
          <>
            <div className="flex gap-3">
              <label>
                Simulation type
                <select
                  aria-label="Simulation type"
                  value={simKind}
                  onChange={(e) => setSimKind(e.target.value)}
                >
                  <option value="xyCurve">XY curve (4PL, MM, linear, custom)</option>
                  <option value="columnSamples">Column groups (Gaussian)</option>
                  <option value="nestedSamples">Nested hierarchical clusters</option>
                  <option value="survivalCohort">Survival cohort (Weibull + censoring)</option>
                </select>
              </label>
              <label>
                Random seed
                <input
                  type="number"
                  min="0"
                  value={simSeed}
                  onChange={(e) => setSimSeed(e.target.value)}
                />
              </label>
            </div>
            <label>
              Table name (optional)
              <input
                value={simTitle}
                onChange={(e) => setSimTitle(e.target.value)}
                placeholder={`Simulated ${simKind}`}
              />
            </label>
            <div className="flex gap-3">
              <label>
                Points / N per group
                <input
                  type="number"
                  min="3"
                  max="5000"
                  value={simN}
                  onChange={(e) => setSimN(e.target.value)}
                />
              </label>
              <label>
                Groups / curves
                <input
                  type="number"
                  min="1"
                  max="32"
                  value={simGroups}
                  onChange={(e) => setSimGroups(e.target.value)}
                />
              </label>
              {(simKind === "xyCurve" || simKind === "nestedSamples") && (
                <label>
                  {simKind === "nestedSamples" ? "Subcolumns" : "Replicates"}
                  <input
                    type="number"
                    min={simKind === "nestedSamples" ? "2" : "1"}
                    max="64"
                    value={simReps}
                    onChange={(e) => setSimReps(e.target.value)}
                  />
                </label>
              )}
            </div>
            {simKind === "xyCurve" && (
              <>
                <div className="flex gap-3">
                  <label>
                    Curve model
                    <select
                      value={simModel}
                      onChange={(e) => setSimModel(e.target.value)}
                    >
                      <option value="fourPL">4PL dose–response</option>
                      <option value="michaelisMenten">Michaelis–Menten</option>
                      <option value="expDecay">One-phase exponential decay</option>
                      <option value="linear">Linear</option>
                      <option value="custom">Custom formula f(x)</option>
                    </select>
                  </label>
                  <label>
                    Gaussian noise SD
                    <input
                      type="number"
                      min="0"
                      step="any"
                      value={simNoise}
                      onChange={(e) => setSimNoise(e.target.value)}
                    />
                  </label>
                </div>
                {simModel === "custom" && (
                  <label>
                    Custom formula (uses x, group)
                    <input
                      value={simFormula}
                      onChange={(e) => setSimFormula(e.target.value)}
                    />
                  </label>
                )}
              </>
            )}
            {(simKind === "columnSamples" || simKind === "nestedSamples") && (
              <div className="flex gap-3">
                <label>
                  Group step effect size
                  <input
                    type="number"
                    step="any"
                    value={simEffect}
                    onChange={(e) => setSimEffect(e.target.value)}
                  />
                </label>
                <label>
                  Within-group noise SD
                  <input
                    type="number"
                    min="0"
                    step="any"
                    value={simNoise}
                    onChange={(e) => setSimNoise(e.target.value)}
                  />
                </label>
                {simKind === "nestedSamples" && (
                  <label>
                    Subcolumn cluster SD
                    <input
                      type="number"
                      min="0"
                      step="any"
                      value={simClusterSd}
                      onChange={(e) => setSimClusterSd(e.target.value)}
                    />
                  </label>
                )}
              </div>
            )}
            {simKind === "survivalCohort" && (
              <div className="flex gap-3">
                <label>
                  Hazard ratio per arm
                  <input
                    type="number"
                    min="0.05"
                    max="20"
                    step="any"
                    value={simHr}
                    onChange={(e) => setSimHr(e.target.value)}
                  />
                </label>
                <label>
                  Censoring rate (0–0.8)
                  <input
                    type="number"
                    min="0"
                    max="0.8"
                    step="any"
                    value={simCensor}
                    onChange={(e) => setSimCensor(e.target.value)}
                  />
                </label>
              </div>
            )}
          </>
        )}

        <div className="actions flex justify-end gap-2">
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="primary">
            {tab === "transform"
              ? "Apply transform"
              : tab === "process"
                ? "Create live Green-Grid"
                : tab === "filter"
                  ? "Create filtered table"
                  : tab === "reshape"
                    ? "Reshape table"
                    : "Simulate table"}
          </button>
        </div>
      </form>
    </div>
  );
}
