import { useState, type FormEvent } from "react";
import {
  Filter,
  Plus,
  Shuffle,
  Sliders,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { bands, letters, type DataNode } from "./model";

export type DataToolTab = "transform" | "filter" | "reshape" | "simulate";

type Props = {
  source?: DataNode;
  initialTab?: DataToolTab;
  onClose: () => void;
  onSubmit: (cmd: Record<string, unknown>) => Promise<boolean>;
};

type FilterRuleDraft = { column: number; op: string; value: string };

export function DataToolsModal({
  source,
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

  const [tab, setTab] = useState<DataToolTab>(!source ? "simulate" : initialTab);

  // Transform
  const [tfKind, setTfKind] = useState("log10");
  const [tfTarget, setTfTarget] = useState("y");
  const [tfBaseline, setTfBaseline] = useState("0");
  const [tfCustom, setTfCustom] = useState("log10(y + 1)");
  const [tfInPlace, setTfInPlace] = useState(false);
  const [tfTitle, setTfTitle] = useState("");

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

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    let cmd: Record<string, unknown>;
    if (tab === "transform") {
      if (!source) return;
      cmd = {
        op: "transformTable",
        source: source.id,
        title: tfTitle.trim() || undefined,
        kind: tfKind,
        target: tfTarget,
        baselineValue: Number(tfBaseline) || 0,
        customFormula: tfKind === "custom" ? tfCustom : undefined,
        inPlace: tfInPlace,
      };
    } else if (tab === "filter") {
      if (!source) return;
      cmd = {
        op: "filterTable",
        source: source.id,
        title: filterTitle.trim() || undefined,
        matchAll,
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
              <label>
                Custom transform expression (uses y, x, row)
                <input
                  value={tfCustom}
                  onChange={(e) => setTfCustom(e.target.value)}
                  placeholder="log10(y + 1)"
                />
              </label>
            )}
            <label className="checkRow">
              <input
                type="checkbox"
                checked={tfInPlace}
                onChange={(e) => setTfInPlace(e.target.checked)}
              />
              Transform in place (otherwise creates a derived table; supports Undo)
            </label>
            {!tfInPlace && (
              <label>
                New table name (optional)
                <input
                  value={tfTitle}
                  onChange={(e) => setTfTitle(e.target.value)}
                  placeholder={`Transform (${tfKind}) of ${source.title}`}
                />
              </label>
            )}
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
