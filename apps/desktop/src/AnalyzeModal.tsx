import {
  EquationOptions,
  FitSettings,
  readConstraints,
  modelId,
  equationFor,
  type ConstraintDraft,
} from "./EquationPicker";
import { useEffect, useState, type FormEvent } from "react";
import { Calculator, Check, X } from "lucide-react";
import { ParameterFields } from "./ParameterFields";
import { rpc } from "./bridge";
import {
  ANALYSIS_CATALOG,
  type AnalysisDefinition,
  type Cell,
  type DataNode,
} from "./model";

type Props = {
  source: DataNode;
  preset?: string;
  editing?: {
    analysisId: string;
    title: string;
    definition: AnalysisDefinition;
  };
  onClose: () => void;
  onSubmit: (cmd: Record<string, unknown>) => Promise<boolean>;
};

export function AnalyzeModal({
  source,
  preset,
  editing,
  onClose,
  onSubmit,
}: Props) {
  const schema = source.payload.table.schema;
  const available = ANALYSIS_CATALOG.filter((a) => a.schema === schema.kind);
  const initialOp =
    editing?.definition.operation ??
    available.find((a) => a.operation === preset)?.operation ??
    available[0]?.operation ??
    "";
  const [search, filter] = useState("");
  const matches = available.filter((a) =>
    (a.title + " " + a.summary + " " + a.operation)
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  const [operation, setOperation] = useState(initialOp);
  const spec = available.find((a) => a.operation === operation) ?? available[0];
  const initOpts =
    editing && editing.definition.operation === operation
      ? editing.definition.options
      : (spec?.defaultOptions ?? {});

  const [title, setTitle] = useState(
    editing?.title ?? `${spec?.title ?? "Analysis"} of ${source.title}`,
  );
  const [parameters, setParameters] =
    useState<Record<string, unknown>>(initOpts);
  const isFactorial = operation === "variables.factorial";
  const matrixOp = [
    "variables.parallel",
    "variables.hierarchical",
    "variables.kmeans",
  ].includes(operation);
  const pairOp = [
    "column.agreement",
    "column.ks",
    "column.ratio",
    "column.goodness",
  ].includes(operation);
  useEffect(() => {
    document
      .querySelector(".opItem[aria-pressed=true]")
      ?.scrollIntoView({ block: "nearest" });
  }, [operation]);
  const [confidence, setConfidence] = useState(
    String(initOpts.confidenceLevel ?? 0.95),
  );
  const [alpha, setAlpha] = useState(String(initOpts.alpha ?? 0.05));

  const variables = schema.kind === "multipleVariables" ? schema.columns : [];
  const numeric = variables.filter((v) => v.role === "continuous");
  const [response, setResponse] = useState(
    String(initOpts.response ?? numeric[0]?.id ?? ""),
  );
  const [coxTime, setCoxTime] = useState(
    String(initOpts.time ?? numeric[0]?.id ?? ""),
  );
  const [coxEvent, setCoxEvent] = useState(
    String(initOpts.event ?? numeric[1]?.id ?? numeric[0]?.id ?? ""),
  );
  const [cutoff, setCutoff] = useState(String(initOpts.cutoff ?? 0.5));
  const [references, setReferences] = useState<Record<string, string>>(() => {
    const raw = initOpts.references;
    if (raw && typeof raw === "object" && !Array.isArray(raw)) {
      const out: Record<string, string> = {};
      for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
        if (typeof v === "string" && v) out[k] = v;
      }
      return out;
    }
    return {};
  });
  const [catLevels, setCatLevels] = useState<Record<string, string[]>>({});
  const [method, setMethod] = useState(String(initOpts.method ?? "pearson"));
  const [standardize, setStandardize] = useState(
    initOpts.standardize !== false,
  );
  const [selection, setSelection] = useState<string[]>(() =>
    Array.isArray(initOpts.columns)
      ? initOpts.columns.map(String)
      : variables
          .filter(
            (v) => v.role === (isFactorial ? "categorical" : "continuous"),
          )
          .map((v) => v.id),
  );

  // Discover distinct levels for categorical variables so users can pick explicit reference levels.
  useEffect(() => {
    if (schema.kind !== "multipleVariables") return;
    const catEntries = schema.columns
      .map((v, idx) => ({ v, idx }))
      .filter(({ v }) => v.role === "categorical");
    if (!catEntries.length) return;
    let live = true;
    const h = Math.min(source.payload.table.rowCount, 512);
    if (h <= 0) return;
    rpc<Cell[][]>({
      op: "tile",
      id: source.id,
      rect: { r: 0, c: 0, h, w: schema.columns.length },
    })
      .then((rows) => {
        if (!live) return;
        const found: Record<string, string[]> = {};
        for (const { v, idx } of catEntries) {
          const vals = new Set<string>();
          for (const row of rows) {
            const cell = row[idx];
            if (cell && !cell[1] && cell[0]?.trim()) {
              vals.add(cell[0].trim());
            }
          }
          found[v.id] = Array.from(vals).sort();
        }
        setCatLevels(found);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [source.id, schema]);

  const isLinear = operation === "variables.linear";
  const isLogistic = operation === "variables.logistic";
  const isPoisson = operation === "variables.poisson";
  const isCox = operation === "variables.cox";
  const isSingleResponseReg = isLinear || isLogistic || isPoisson;
  const isRegression = isSingleResponseReg || isCox;

  const choices = isFactorial
    ? variables.filter((v) => v.role === "categorical")
    : isCox
      ? variables.filter(
          (v) => v.role !== "label" && v.id !== coxTime && v.id !== coxEvent,
        )
      : isSingleResponseReg
        ? variables.filter((v) => v.role !== "label" && v.id !== response)
        : numeric;
  const chosen = choices
    .filter((v) => selection.includes(v.id))
    .map((v) => v.id);
  const chosenCategorical = choices.filter(
    (v) => v.role === "categorical" && chosen.includes(v.id),
  );
  const invalidVariables =
    schema.kind === "multipleVariables" &&
    (isFactorial
      ? !response || chosen.length < 2 || chosen.length > 6
      : isCox
        ? !coxTime ||
          !coxEvent ||
          coxTime === coxEvent ||
          chosen.length < 1 ||
          chosen.length > 126
        : isSingleResponseReg
          ? !response || chosen.length < 1 || chosen.length > 127
          : chosen.length < 2 || chosen.length > 128);

  // Column t-test & ROC options
  const colList = schema.kind === "column" ? schema.columns : [];
  const initCols = Array.isArray(initOpts.columns)
    ? (initOpts.columns as string[])
    : [];
  const [testType, setTestType] = useState(
    String(initOpts.testType ?? "unpaired"),
  );
  const [tail, setTail] = useState(String(initOpts.tail ?? "twoSided"));
  const [colA, setColA] = useState(initCols[0] ?? colList[0]?.id ?? "");
  const [colB, setColB] = useState(
    initCols[1] ?? colList[1]?.id ?? colList[0]?.id ?? "",
  );
  const [mu0, setMu0] = useState(String(initOpts.hypotheticalMean ?? 0));
  const [rocCtrlIdx, setRocCtrlIdx] = useState(
    Number(initOpts.controlColumn ?? 0),
  );
  const [rocPatIdx, setRocPatIdx] = useState(
    Number(
      initOpts.patientColumn ?? Math.min(1, Math.max(0, colList.length - 1)),
    ),
  );
  const [rocDirection, setRocDirection] = useState(
    String(initOpts.direction ?? "higher"),
  );

  // One-way / two-way / nested ANOVA options
  const [anovaModel, setAnovaModel] = useState(
    String(initOpts.model ?? "ordinary"),
  );
  const [mcMethod, setMcMethod] = useState(
    String(initOpts.multipleComparisons ?? "tukey"),
  );
  const [controlCol, setControlCol] = useState(
    String(initOpts.controlColumn ?? colList[0]?.id ?? ""),
  );
  const [repeatedFactor, setRepeatedFactor] = useState(
    String(initOpts.repeatedFactor ?? "rows"),
  );
  const [compareFamily, setCompareFamily] = useState(
    String(initOpts.compareFamily ?? "withinRows"),
  );

  // Normality / ROUT options
  const [testLognormal, setTestLognormal] = useState(
    Boolean(initOpts.testLognormal ?? true),
  );
  const [routMethod, setRoutMethod] = useState(
    String(initOpts.method ?? "rout"),
  );
  const [qPercent, setQPercent] = useState(String(initOpts.qPercent ?? 1.0));

  // XY linear / nonlinear / compare / AUC options
  const [replicatesMode, setReplicatesMode] = useState(
    String(initOpts.replicatesMode ?? "individual"),
  );
  const [forceOrigin, setForceOrigin] = useState(
    Boolean(initOpts.forceOrigin ?? false),
  );
  const base = (initOpts.modelOptions ?? initOpts) as Record<string, unknown>;
  const [nlModel, setNlModel] = useState<string>(
    modelId(String(base.model ?? "fourPL")),
  );
  const [xScale, setXScale] = useState(String(base.xScale ?? "linear"));
  const [draft, setDraft] = useState<ConstraintDraft>(
    (initOpts.constraints ?? {}) as ConstraintDraft,
  );
  const equation = equationFor(nlModel, xScale);
  const fit = readConstraints(equation, draft);
  const [shared, setShared] = useState<string[]>(
    initialOp === "xy.nonlinear_regression" &&
      Array.isArray(initOpts.sharedParameters)
      ? initOpts.sharedParameters
      : [],
  );
  function updateDraft(next: ConstraintDraft) {
    setDraft(next);
    setShared((prev) =>
      prev.filter(
        (name) => next[name]?.fixed == null || next[name]?.fixed === "",
      ),
    );
  }
  function changeEquation(id: string) {
    setNlModel(id);
    setDraft({});
    if (!equationFor(id, xScale)?.logFormula) setXScale("linear");
    setShared([]);
    setSharedParam("");
  }
  function changeScale(scale: string) {
    setXScale(scale);
    setDraft({});
    setShared([]);
    setSharedParam("");
  }
  const [weighting, setWeighting] = useState(
    String(initOpts.weighting ?? "none"),
  );
  const [objective, setObjective] = useState(
    initOpts.objective === "robust" ? "robust" : "leastSquares",
  );
  const [customEq, setCustomEq] = useState(
    String(initOpts.equation ?? "b1 * (1 - exp(-b2 * X))"),
  );
  const [customParams, setCustomParams] = useState(
    Array.isArray(initOpts.parameters)
      ? (initOpts.parameters as { name?: string }[])
          .map((p) => (typeof p === "string" ? p : (p.name ?? "")))
          .filter(Boolean)
          .join(", ")
      : "b1, b2",
  );
  const [compareMode, setCompareMode] = useState(
    String(initOpts.mode ?? "twoModels"),
  );
  const [compareModelA, setCompareModelA] = useState("fourPL_hill1");
  const [compareModelB, setCompareModelB] = useState("fourPL");
  const [sharedParam, setSharedParam] = useState<string>(
    Array.isArray(initOpts.sharedParameters)
      ? initOpts.sharedParameters[0]
      : "",
  );
  const sharedName = equation?.names.includes(sharedParam)
    ? sharedParam
    : (equation?.names.find((n) =>
        ["K", "EC50", "LogEC50", "Km", "Kd", "Sigma", "HWHM"].includes(n),
      ) ?? equation?.names[0]);
  const [aucBaseline, setAucBaseline] = useState(
    String(initOpts.baseline ?? 0),
  );
  const [aucIgnorePct, setAucIgnorePct] = useState(
    String(Number(initOpts.ignorePeaksBelow ?? 0) * 100),
  );

  function pickOperation(op: string) {
    setOperation(op);
    const next = available.find((a) => a.operation === op);
    if (next && !editing) {
      setParameters(next.defaultOptions);
      if ((op === "variables.factorial") !== isFactorial)
        setSelection(
          variables
            .filter(
              (v) =>
                v.role ===
                (op === "variables.factorial" ? "categorical" : "continuous"),
            )
            .map((v) => v.id),
        );
      setTitle(`${next.title} of ${source.title}`);
    }
    if (
      op === "column.one_way_anova" ||
      op === "grouped.two_way_anova" ||
      op === "nested.analyze"
    ) {
      setAnovaModel("ordinary");
      setMcMethod("tukey");
    }
    if (
      op !== operation &&
      (op === "xy.nonlinear_regression" || op === "xy.compare_models")
    ) {
      changeEquation("fourPL");
      changeScale("linear");
    }
  }

  function activeReferences(): Record<string, string> | undefined {
    const filtered: Record<string, string> = {};
    for (const v of chosenCategorical) {
      const ref = references[v.id]?.trim();
      if (ref) filtered[v.id] = ref;
    }
    return Object.keys(filtered).length > 0 ? filtered : undefined;
  }

  function buildOptions(): Record<string, unknown> {
    const conf = Number(confidence) || 0.95;
    const alp = Number(alpha) || 0.05;
    const refs = activeReferences();
    if (isFactorial) return { columns: chosen, response };
    if (matrixOp) return { ...parameters, columns: chosen, standardize };
    if (pairOp) return { columns: [colA, colB] };
    switch (operation) {
      case "variables.correlation":
        return { columns: chosen, method };
      case "variables.pca":
        return { columns: chosen, standardize };
      case "variables.linear":
        return {
          columns: chosen,
          response,
          ...(refs ? { references: refs } : {}),
        };
      case "variables.logistic":
        return {
          columns: chosen,
          response,
          cutoff: Number(cutoff) || 0.5,
          confidenceLevel: conf,
          ...(refs ? { references: refs } : {}),
        };
      case "variables.poisson":
        return {
          columns: chosen,
          response,
          confidenceLevel: conf,
          ...(refs ? { references: refs } : {}),
        };
      case "variables.cox":
        return {
          time: coxTime,
          event: coxEvent,
          columns: chosen,
          confidenceLevel: conf,
          ...(refs ? { references: refs } : {}),
        };
      case "nested.analyze":
        return {
          multipleComparisons: mcMethod,
          confidenceLevel: conf,
        };
      case "column.describe":
        return { confidenceLevel: conf, quartileMethod: "weibull" };
      case "column.ttest":
        return {
          testType,
          tail,
          confidenceLevel: conf,
          ...(testType === "oneSample"
            ? { hypotheticalMean: Number(mu0) || 0 }
            : { columns: [colA, colB] }),
        };
      case "column.one_way_anova":
        return {
          model: anovaModel,
          multipleComparisons: mcMethod,
          confidenceLevel: conf,
          ...(mcMethod === "dunnett" ? { controlColumn: controlCol } : {}),
        };
      case "column.normality":
        return { alpha: alp, testLognormal };
      case "column.rout":
        return {
          method: routMethod,
          qPercent: Number(qPercent) || 1.0,
          alpha: alp,
        };
      case "column.roc":
        return {
          controlColumn: rocCtrlIdx,
          patientColumn: rocPatIdx,
          direction: rocDirection,
          confidenceLevel: conf,
        };
      case "grouped.two_way_anova":
        return {
          model: anovaModel,
          repeatedFactor,
          multipleComparisons: mcMethod,
          compareFamily,
          confidenceLevel: conf,
        };
      case "xy.linear_regression":
        return { replicatesMode, forceOrigin, confidenceLevel: conf };
      case "xy.nonlinear_regression":
        if (nlModel === "custom") {
          const params = customParams
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
            .map((name) => ({ name, initial: 1.0 }));
          return {
            model: "custom",
            equation: customEq,
            parameters: params,
            replicatesMode,
            weighting,
            objective,
            confidenceLevel: conf,
          };
        }
        return {
          ...(editing && initOpts.model === nlModel ? initOpts : {}),
          model: nlModel,
          constraints: fit.constraints,
          sharedParameters: shared,
          xScale: equation?.logFormula ? xScale : "linear",
          replicatesMode,
          weighting,
          objective,
          confidenceLevel: conf,
        };
      case "xy.compare_models": {
        if (compareMode === "sharedVsIndividual") {
          return {
            mode: "sharedVsIndividual",
            alpha: alp,
            replicatesMode,
            modelOptions: { model: nlModel, xScale },
            sharedParameters: [sharedName],
          };
        }
        const preset = (key: string): Record<string, unknown> => {
          if (key === "fourPL_hill1") {
            return {
              model: "fourPL",
              xScale,
              constraints: { HillSlope: { fixed: 1.0 } },
            };
          }
          if (key === "fivePL") return { model: "fivePL", xScale };
          if (key === "michaelisMenten") return { model: "michaelisMenten" };
          return { model: "fourPL", xScale };
        };
        return {
          mode: "twoModels",
          alpha: alp,
          replicatesMode,
          modelA: preset(compareModelA),
          modelB: preset(compareModelB),
        };
      }
      case "xy.area_under_curve":
        return {
          baseline: Number(aucBaseline) || 0,
          ignorePeaksBelow: Math.max(
            0,
            Math.min(0.99, (Number(aucIgnorePct) || 0) / 100),
          ),
        };
      default:
        return parameters;
    }
  }

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const options = buildOptions();
    const cmd = editing
      ? { op: "updateAnalysis", id: editing.analysisId, title, options }
      : {
          op: "createAnalysis",
          source: source.id,
          operation,
          operationVersion: spec?.version ?? 1,
          title,
          options,
        };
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
        aria-label={editing ? "Configure analysis" : "Analyze data table"}
        onSubmit={handleSubmit}
      >
        <div className="flex items-center">
          <h2 className="flex items-center gap-2">
            <Calculator />
            {editing ? "Configure analysis" : `Analyze “${source.title}”`}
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

        {!editing && (
          <>
            {available.length > 4 && (
              <input
                type="search"
                aria-label="Find an analysis"
                placeholder="Find an analysis…"
                value={search}
                onChange={(e) => filter(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    if (matches.length === 1)
                      pickOperation(matches[0].operation);
                  }
                }}
              />
            )}
            <div className="opList">
              {!matches.length && (
                <p>No compatible methods match your search.</p>
              )}
              {matches.map((item) => (
                <button
                  key={item.operation}
                  type="button"
                  className="opItem"
                  aria-pressed={operation === item.operation}
                  onClick={() => pickOperation(item.operation)}
                >
                  <div className="opHead">
                    <strong>{item.title}</strong>
                    {operation === item.operation && <Check />}
                  </div>
                  <span>{item.summary}</span>
                </button>
              ))}
            </div>
            {search && <p role="status">Selected method · {spec?.title}</p>}
          </>
        )}

        <label>
          Result name
          <input
            required
            maxLength={120}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>

        {pairOp && (
          <div className="parameterGrid">
            {[
              [colA, setColA],
              [colB, setColB],
            ].map(([v, change], i) => (
              <label key={i}>
                {operation === "column.goodness"
                  ? i
                    ? "Expected counts"
                    : "Observed counts"
                  : i
                    ? "Column B"
                    : "Column A"}
                <select
                  value={String(v)}
                  onChange={(e) =>
                    (change as (v: string) => void)(e.target.value)
                  }
                >
                  {colList.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.title}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            {colA === colB && <p>Choose two distinct columns.</p>}
          </div>
        )}
        {spec && (
          <ParameterFields
            operation={operation}
            values={parameters}
            defaults={spec.defaultOptions}
            change={setParameters}
          />
        )}
        {schema.kind === "multipleVariables" && (
          <>
            {operation === "variables.correlation" && (
              <label>
                Correlation method
                <select
                  value={method}
                  onChange={(e) => setMethod(e.target.value)}
                >
                  <option value="pearson">Pearson</option>
                  <option value="spearman">Spearman rank</option>
                </select>
              </label>
            )}
            {(operation === "variables.pca" || matrixOp) && (
              <label className="checkRow">
                <input
                  type="checkbox"
                  checked={standardize}
                  onChange={(e) => setStandardize(e.target.checked)}
                />
                Standardize variables to unit variance
              </label>
            )}
            {(isSingleResponseReg || isFactorial) && (
              <label>
                {isLogistic
                  ? "Response variable (0/1)"
                  : isPoisson
                    ? "Count response variable"
                    : "Response variable"}
                <select
                  value={response}
                  onChange={(e) => {
                    const next = e.target.value;
                    setSelection((old) =>
                      Array.from(new Set([...old, response])).filter(
                        (x) => x !== next,
                      ),
                    );
                    setResponse(next);
                  }}
                >
                  {numeric.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.title}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {isCox && (
              <div className="flex gap-3">
                <label>
                  Time variable
                  <select
                    value={coxTime}
                    onChange={(e) => setCoxTime(e.target.value)}
                  >
                    {numeric.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.title}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Event variable (1 = event, 0 = censored)
                  <select
                    value={coxEvent}
                    onChange={(e) => setCoxEvent(e.target.value)}
                  >
                    {numeric.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.title}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}
            {isLogistic && (
              <div className="flex gap-3">
                <label>
                  Classification cutoff
                  <input
                    type="number"
                    min="0.01"
                    max="0.99"
                    step="any"
                    value={cutoff}
                    onChange={(e) => setCutoff(e.target.value)}
                  />
                </label>
                <label>
                  Confidence level
                  <select
                    value={confidence}
                    onChange={(e) => setConfidence(e.target.value)}
                  >
                    <option value="0.9">90%</option>
                    <option value="0.95">95%</option>
                    <option value="0.99">99%</option>
                  </select>
                </label>
              </div>
            )}
            {(isPoisson || isCox) && (
              <label>
                Confidence level
                <select
                  value={confidence}
                  onChange={(e) => setConfidence(e.target.value)}
                >
                  <option value="0.9">90%</option>
                  <option value="0.95">95%</option>
                  <option value="0.99">99%</option>
                </select>
              </label>
            )}
            <fieldset>
              <legend>
                {isFactorial
                  ? "Categorical factors"
                  : isRegression
                    ? "Predictors"
                    : "Continuous variables"}{" "}
                · {chosen.length} selected
              </legend>
              <div className="variableChoice">
                {choices.map((v) => (
                  <label key={v.id} className="checkRow">
                    <input
                      type="checkbox"
                      checked={selection.includes(v.id)}
                      onChange={(e) =>
                        setSelection(
                          e.target.checked
                            ? [...selection, v.id]
                            : selection.filter((id) => id !== v.id),
                        )
                      }
                    />
                    {v.title}
                    {v.role === "categorical" && " (category)"}
                  </label>
                ))}
              </div>
            </fieldset>
            {isRegression && chosenCategorical.length > 0 && (
              <fieldset>
                <legend>Categorical reference levels</legend>
                <div className="flex flex-col gap-2">
                  {chosenCategorical.map((v) => {
                    const levels = catLevels[v.id] ?? [];
                    return (
                      <label key={v.id}>
                        Reference level for {v.title}
                        <select
                          aria-label={`Reference level for ${v.title}`}
                          value={references[v.id] ?? ""}
                          onChange={(e) =>
                            setReferences((prev) => ({
                              ...prev,
                              [v.id]: e.target.value,
                            }))
                          }
                        >
                          <option value="">
                            Auto ({levels[0] ?? "first alphabetically"})
                          </option>
                          {levels.map((lv) => (
                            <option key={lv} value={lv}>
                              {lv}
                            </option>
                          ))}
                        </select>
                      </label>
                    );
                  })}
                </div>
              </fieldset>
            )}
            <p>
              {invalidVariables
                ? isFactorial
                  ? "Choose a continuous response and 2–6 categorical factors."
                  : isCox
                    ? "Choose distinct Time and Event (0/1) variables and 1–126 predictors."
                    : isSingleResponseReg
                      ? "Choose a numeric response and 1–127 predictors."
                      : "Choose 2–128 continuous variables."
                : "Only rows with complete, included values for the selected variables will be analyzed."}
            </p>
          </>
        )}

        {operation === "nested.analyze" && (
          <div className="flex gap-3">
            <label>
              Multiple comparisons
              <select
                value={mcMethod}
                onChange={(e) => setMcMethod(e.target.value)}
              >
                <option value="tukey">Tukey (all pairs)</option>
                <option value="sidak">Šídák</option>
                <option value="none">None</option>
              </select>
            </label>
            <label>
              Confidence level
              <select
                value={confidence}
                onChange={(e) => setConfidence(e.target.value)}
              >
                <option value="0.9">90%</option>
                <option value="0.95">95%</option>
                <option value="0.99">99%</option>
              </select>
            </label>
          </div>
        )}

        {operation === "column.roc" && (
          <>
            <div className="flex gap-3">
              <label>
                Control column
                <select
                  value={rocCtrlIdx}
                  onChange={(e) => setRocCtrlIdx(Number(e.target.value))}
                >
                  {colList.map((c, idx) => (
                    <option key={c.id} value={idx}>
                      {c.title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Patient column
                <select
                  value={rocPatIdx}
                  onChange={(e) => setRocPatIdx(Number(e.target.value))}
                >
                  {colList.map((c, idx) => (
                    <option key={c.id} value={idx}>
                      {c.title}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="flex gap-3">
              <label>
                Signal direction
                <select
                  value={rocDirection}
                  onChange={(e) => setRocDirection(e.target.value)}
                >
                  <option value="higher">Higher values indicate patient</option>
                  <option value="lower">Lower values indicate patient</option>
                </select>
              </label>
              <label>
                Confidence level
                <select
                  value={confidence}
                  onChange={(e) => setConfidence(e.target.value)}
                >
                  <option value="0.9">90%</option>
                  <option value="0.95">95%</option>
                  <option value="0.99">99%</option>
                </select>
              </label>
            </div>
          </>
        )}

        {operation === "xy.area_under_curve" && (
          <div className="flex gap-3">
            <label>
              Baseline Y
              <input
                type="number"
                step="any"
                value={aucBaseline}
                onChange={(e) => setAucBaseline(e.target.value)}
              />
            </label>
            <label>
              Ignore peaks below (% of max)
              <input
                type="number"
                min="0"
                max="99"
                step="1"
                value={aucIgnorePct}
                onChange={(e) => setAucIgnorePct(e.target.value)}
              />
            </label>
          </div>
        )}

        {operation === "column.describe" && (
          <label>
            Confidence level
            <select
              value={confidence}
              onChange={(e) => setConfidence(e.target.value)}
            >
              <option value="0.9">90%</option>
              <option value="0.95">95%</option>
              <option value="0.99">99%</option>
            </select>
          </label>
        )}

        {operation === "column.ttest" && (
          <>
            <div className="flex gap-3">
              <label>
                Test
                <select
                  value={testType}
                  onChange={(e) => setTestType(e.target.value)}
                >
                  <option value="unpaired">Unpaired Student's t test</option>
                  <option value="welch">Unpaired Welch's t test</option>
                  <option value="paired">Paired t test (by Row ID)</option>
                  <option value="oneSample">One-sample t test</option>
                  <option value="mannWhitney">Mann–Whitney U test</option>
                  <option value="wilcoxon">Wilcoxon matched-pairs</option>
                </select>
              </label>
              <label>
                Tail
                <select value={tail} onChange={(e) => setTail(e.target.value)}>
                  <option value="twoSided">Two-tailed</option>
                  <option value="greater">One-tailed (B &gt; A)</option>
                  <option value="less">One-tailed (B &lt; A)</option>
                </select>
              </label>
            </div>
            {testType === "oneSample" ? (
              <label>
                Hypothetical mean (μ₀)
                <input
                  type="number"
                  step="any"
                  value={mu0}
                  onChange={(e) => setMu0(e.target.value)}
                />
              </label>
            ) : (
              <div className="flex gap-3">
                <label>
                  Column A
                  <select
                    value={colA}
                    onChange={(e) => setColA(e.target.value)}
                  >
                    {colList.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.title}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Column B
                  <select
                    value={colB}
                    onChange={(e) => setColB(e.target.value)}
                  >
                    {colList.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.title}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}
          </>
        )}

        {operation === "column.one_way_anova" && (
          <>
            <div className="flex gap-3">
              <label>
                Model
                <select
                  value={anovaModel}
                  onChange={(e) => setAnovaModel(e.target.value)}
                >
                  <option value="ordinary">Ordinary one-way ANOVA</option>
                  <option value="welch">Welch's ANOVA</option>
                  <option value="brownForsythe">Brown–Forsythe ANOVA</option>
                  <option value="repeatedMeasures">
                    Repeated measures (Geisser–Greenhouse)
                  </option>
                  <option value="kruskalWallis">
                    Kruskal–Wallis (nonparametric)
                  </option>
                </select>
              </label>
              <label>
                Multiple comparisons
                <select
                  value={mcMethod}
                  onChange={(e) => setMcMethod(e.target.value)}
                >
                  <option value="tukey">Tukey HSD</option>
                  <option value="dunnett">Dunnett (vs. control)</option>
                  <option value="sidak">Šídák</option>
                  <option value="bonferroni">Bonferroni</option>
                  <option value="holmSidak">Holm–Šídák</option>
                  <option value="bh">Benjamini–Hochberg FDR</option>
                  <option value="gamesHowell">Games–Howell</option>
                  <option value="dunn">Dunn's test</option>
                  <option value="none">None</option>
                </select>
              </label>
            </div>
            {mcMethod === "dunnett" && (
              <label>
                Control column
                <select
                  value={controlCol}
                  onChange={(e) => setControlCol(e.target.value)}
                >
                  {colList.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.title}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </>
        )}

        {operation === "column.normality" && (
          <div className="flex items-center gap-4">
            <label>
              Significance α
              <input
                type="number"
                step="0.01"
                min="0.001"
                max="0.2"
                value={alpha}
                onChange={(e) => setAlpha(e.target.value)}
              />
            </label>
            <label className="checkRow">
              <input
                type="checkbox"
                checked={testLognormal}
                onChange={(e) => setTestLognormal(e.target.checked)}
              />
              Also test lognormality &amp; AICc
            </label>
          </div>
        )}

        {operation === "column.rout" && (
          <div className="flex gap-3">
            <label>
              Method
              <select
                value={routMethod}
                onChange={(e) => setRoutMethod(e.target.value)}
              >
                <option value="rout">ROUT (Motulsky &amp; Brown)</option>
                <option value="grubbs">Grubbs' test (single outlier)</option>
              </select>
            </label>
            {routMethod === "rout" ? (
              <label>
                Q (FDR %)
                <input
                  type="number"
                  step="0.1"
                  min="0.01"
                  max="10"
                  value={qPercent}
                  onChange={(e) => setQPercent(e.target.value)}
                />
              </label>
            ) : (
              <label>
                Alpha
                <input
                  type="number"
                  step="0.01"
                  min="0.001"
                  max="0.2"
                  value={alpha}
                  onChange={(e) => setAlpha(e.target.value)}
                />
              </label>
            )}
          </div>
        )}

        {operation === "grouped.two_way_anova" && (
          <>
            <div className="flex gap-3">
              <label>
                Model
                <select
                  value={anovaModel}
                  onChange={(e) => setAnovaModel(e.target.value)}
                >
                  <option value="ordinary">
                    Ordinary two-way ANOVA (Type III)
                  </option>
                  <option value="reml">Mixed-effects model (REML)</option>
                </select>
              </label>
              {anovaModel === "reml" && (
                <label>
                  Repeated factor
                  <select
                    value={repeatedFactor}
                    onChange={(e) => setRepeatedFactor(e.target.value)}
                  >
                    <option value="rows">Rows (time / dose)</option>
                    <option value="columns">Columns (groups)</option>
                    <option value="both">Both factors</option>
                  </select>
                </label>
              )}
            </div>
            <div className="flex gap-3">
              <label>
                Multiple comparisons
                <select
                  value={mcMethod}
                  onChange={(e) => setMcMethod(e.target.value)}
                >
                  <option value="tukey">Tukey</option>
                  <option value="sidak">Šídák</option>
                  <option value="bonferroni">Bonferroni</option>
                  <option value="holmSidak">Holm–Šídák</option>
                  <option value="bh">Benjamini–Hochberg FDR</option>
                  <option value="none">None</option>
                </select>
              </label>
              <label>
                Comparison family
                <select
                  value={compareFamily}
                  onChange={(e) => setCompareFamily(e.target.value)}
                >
                  <option value="withinRows">Columns within each row</option>
                  <option value="withinColumns">Rows within each column</option>
                  <option value="allCells">All cell means</option>
                </select>
              </label>
            </div>
          </>
        )}

        {operation === "xy.linear_regression" && (
          <div className="flex items-center gap-4">
            <label>
              Replicates
              <select
                value={replicatesMode}
                onChange={(e) => setReplicatesMode(e.target.value)}
              >
                <option value="individual">Fit each replicate point</option>
                <option value="means">Fit replicate means</option>
              </select>
            </label>
            <label className="checkRow">
              <input
                type="checkbox"
                checked={forceOrigin}
                onChange={(e) => setForceOrigin(e.target.checked)}
              />
              Force through origin (0, 0)
            </label>
          </div>
        )}

        {operation === "xy.nonlinear_regression" && (
          <>
            <label>
              Equation
              <select
                value={nlModel}
                onChange={(e) => changeEquation(e.target.value)}
              >
                <EquationOptions custom />
              </select>
            </label>
            {equation && (
              <FitSettings
                item={equation}
                draft={draft}
                setDraft={updateDraft}
                error={fit.error}
              />
            )}
            {equation && schema.kind === "xy" && schema.y.length > 1 && (
              <fieldset className="globalFit">
                <legend>Global fit</legend>
                <p>
                  Share selected parameters across Y series. Leave all unchecked
                  to fit each curve independently.
                </p>
                <div>
                  {equation.names.map((name) => {
                    const fixed = draft[name]?.fixed;
                    const locked = fixed != null && fixed !== "";
                    return (
                      <label key={name}>
                        <input
                          type="checkbox"
                          aria-label={"Share " + name}
                          disabled={locked}
                          checked={shared.includes(name)}
                          onChange={(e) =>
                            setShared(
                              e.target.checked
                                ? [...shared, name]
                                : shared.filter((p) => p !== name),
                            )
                          }
                        />
                        {name}
                        {locked ? " (fixed)" : ""}
                      </label>
                    );
                  })}
                </div>
              </fieldset>
            )}
            <div className="flex gap-3">
              {equation?.logFormula && (
                <label>
                  X axis scale
                  <select
                    value={xScale}
                    onChange={(e) => changeScale(e.target.value)}
                  >
                    <option value="linear">Linear X (concentration)</option>
                    <option value="log">Log10 X</option>
                  </select>
                </label>
              )}
              <label>
                Replicates
                <select
                  value={replicatesMode}
                  onChange={(e) => setReplicatesMode(e.target.value)}
                >
                  <option value="individual">Fit each replicate point</option>
                  <option value="means">Fit replicate means</option>
                </select>
              </label>
              <label>
                Weighting
                <select
                  value={weighting}
                  onChange={(e) => setWeighting(e.target.value)}
                >
                  <option value="none">No weighting</option>
                  <option value="1/Y">1 / Y</option>
                  <option value="1/Y^2">1 / Y²</option>
                </select>
              </label>
              <label>
                Fitting method
                <select
                  value={objective}
                  onChange={(e) => setObjective(e.target.value)}
                >
                  <option value="leastSquares">Least squares</option>
                  <option value="robust">Robust (Lorentzian)</option>
                </select>
              </label>
            </div>
            {objective === "robust" && (
              <p className="fitNote">
                Outliers have little influence on a robust fit. It reports no
                standard errors, confidence intervals, R² or AICc.
              </p>
            )}
            {nlModel === "custom" && (
              <>
                <label>
                  Formula Y(X)
                  <input
                    required
                    value={customEq}
                    onChange={(e) => setCustomEq(e.target.value)}
                    placeholder="e.g. b1 * (1 - exp(-b2 * X))"
                  />
                </label>
                <label>
                  Parameters (comma-separated)
                  <input
                    required
                    value={customParams}
                    onChange={(e) => setCustomParams(e.target.value)}
                    placeholder="b1, b2"
                  />
                </label>
              </>
            )}
          </>
        )}

        {operation === "xy.compare_models" && (
          <>
            <div className="flex gap-3">
              <label>
                Comparison mode
                <select
                  value={compareMode}
                  onChange={(e) => setCompareMode(e.target.value)}
                >
                  <option value="twoModels">Compare two equations</option>
                  <option value="sharedVsIndividual">
                    Shared parameter vs. individual curves
                  </option>
                </select>
              </label>
              {(compareMode === "twoModels" || equation?.logFormula) && (
                <label>
                  X scale
                  <select
                    value={xScale}
                    onChange={(e) => changeScale(e.target.value)}
                  >
                    <option value="linear">Linear X</option>
                    <option value="log">Log10 X</option>
                  </select>
                </label>
              )}{" "}
            </div>
            {compareMode === "twoModels" ? (
              <div className="flex gap-3">
                <label>
                  Model A (Null / Simpler)
                  <select
                    value={compareModelA}
                    onChange={(e) => setCompareModelA(e.target.value)}
                  >
                    <option value="fourPL_hill1">4PL (HillSlope = 1)</option>
                    <option value="fourPL">4PL (free HillSlope)</option>
                    <option value="michaelisMenten">Michaelis–Menten</option>
                  </select>
                </label>
                <label>
                  Model B (Alternative)
                  <select
                    value={compareModelB}
                    onChange={(e) => setCompareModelB(e.target.value)}
                  >
                    <option value="fourPL">4PL (free HillSlope)</option>
                    <option value="fivePL">5PL asymmetric</option>
                  </select>
                </label>
              </div>
            ) : (
              <div className="flex gap-3">
                <label>
                  Base equation
                  <select
                    value={nlModel}
                    onChange={(e) => changeEquation(e.target.value)}
                  >
                    <EquationOptions />
                  </select>
                </label>
                <label>
                  Shared parameter
                  <select
                    value={sharedName}
                    onChange={(e) => setSharedParam(e.target.value)}
                  >
                    {equation?.names.map((n) => (
                      <option key={n}>{n}</option>
                    ))}
                  </select>
                </label>
              </div>
            )}
          </>
        )}

        <div className="actions flex justify-end gap-2">
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button
            type="submit"
            disabled={
              (operation === "xy.nonlinear_regression" && !!fit.error) ||
              invalidVariables ||
              (pairOp && colA === colB) ||
              !matches.some((a) => a.operation === operation)
            }
            className="primary"
          >
            {editing ? "Save & recompute" : "Run analysis"}
          </button>
        </div>
      </form>
    </div>
  );
}
