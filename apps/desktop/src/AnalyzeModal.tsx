import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Calculator, Check, X } from "lucide-react";
import {
  ConstantFields,
  CustomSettings,
  constantsProblem,
  EquationOptions,
  FitSettings,
  customProblem,
  equationFor,
  modelId,
  parametersIn,
  readConstraints,
  valuesFromTitles,
  type ConstantDraft,
  type ConstraintDraft,
  type CustomParameter,
} from "./EquationPicker";
import { SettingField } from "./SettingField";
import { analysesFor, type AnalysisDefinition, type DataNode } from "./model";
import {
  choicesFor,
  groupsOf,
  problemsIn,
  settle,
  visibleFields,
  type Field,
  type Options,
} from "./settings";

type Props = {
  source: DataNode;
  preset?: string;
  editing?: { analysisId: string; title: string; definition: AnalysisDefinition };
  onClose: () => void;
  onSubmit: (cmd: Record<string, unknown>) => Promise<boolean>;
};

type ModelOptions = { model?: string; xScale?: string; constraints?: ConstraintDraft };
const HILL_ONE = "fourPL_hill1";
const isHillOne = (m?: ModelOptions) =>
  m?.model === "fourPL" && m.constraints?.HillSlope?.fixed != null;
const modelKey = (m?: ModelOptions) =>
  !m?.model ? "" : isHillOne(m) ? HILL_ONE : modelId(m.model);

/** A parameter worth sharing by default when comparing curves. */
const mainParameter = (names: readonly string[] = []) =>
  names.find((n) => ["K", "EC50", "LogEC50", "Km", "Kd", "Sigma", "HWHM"].includes(n)) ?? names[0];

function start(operation: string, saved: Options | undefined, source: DataNode): Options {
  const options = settle(operation, saved ?? {}, source.payload.table.schema);
  if (operation === "xy.compare_models") {
    options.modelA ??= { model: "fourPL", xScale: "linear", constraints: { HillSlope: { fixed: 1 } } };
    options.modelB ??= { model: "fourPL", xScale: "linear" };
  }
  return options;
}

export function AnalyzeModal({ source, preset, editing, onClose, onSubmit }: Props) {
  const schema = source.payload.table.schema;
  const available = useMemo(
    () => analysesFor(schema.kind),
    [schema.kind],
  );
  const first =
    editing?.definition.operation ??
    available.find((a) => a.operation === preset)?.operation ??
    available.find((a) => a.common)?.operation ??
    available[0]?.operation ??
    "";
  const [operation, setOperation] = useState(first);
  const spec = available.find((a) => a.operation === operation);
  const [options, setOptions] = useState<Options>(() =>
    start(first, editing?.definition.options as Options | undefined, source),
  );
  const [title, setTitle] = useState(editing?.title ?? "");
  const [search, setSearch] = useState("");
  const [all, setAll] = useState(() => !available.find((a) => a.operation === first)?.common);
  const [busy, setBusy] = useState(false);
  const list = useRef<HTMLDivElement>(null);

  const query = search.trim().toLowerCase();
  const matches = available.filter((a) =>
    query ? `${a.title} ${a.summary} ${a.operation}`.toLowerCase().includes(query) : all || a.common,
  );
  const hidden = available.filter((a) => !a.common).length;

  useEffect(() => {
    list.current?.querySelector("[aria-pressed=true]")?.scrollIntoView({ block: "nearest" });
  }, [operation, all]);

  function pick(op: string) {
    if (op === operation) return;
    setOperation(op);
    setOptions(start(op, undefined, source));
  }
  const set = (patch: Options) =>
    setOptions((old) => ({ ...old, ...settle(operation, { ...old, ...patch }, schema) }));

  // Equations need more than one plain field each, so they are drawn and checked here.
  const reading = operation === "xy.interpolate";
  const nonlinear = reading || operation === "xy.nonlinear_regression";
  const comparing = operation === "xy.compare_models";
  const model = nonlinear ? String(options.model ?? "") : "";
  const equation = nonlinear && model && model !== "custom" ? equationFor(model, String(options.xScale)) : null;
  const fit = readConstraints(equation, (options.constraints ?? {}) as ConstraintDraft);
  const shared = (options.sharedParameters ?? []) as string[];
  const kept = options.dataSets as string[] | undefined;
  const sets = schema.kind === "xy" ? schema.y.filter((s) => !kept?.length || kept.includes(s.id)) : [];
  const setValues = (options.setValues ?? {}) as ConstantDraft;
  const constants = (options.constants ?? {}) as ConstantDraft;
  const curve = (options.modelOptions ?? {}) as ModelOptions;
  const curveEquation = comparing && curve.model ? equationFor(curve.model, curve.xScale ?? "linear") : null;
  const logX =
    ((options.modelA as ModelOptions)?.xScale ?? curve.xScale ?? "linear") === "log" ? "log" : "linear";

  const problems = problemsIn(operation, options, schema);
  if (nonlinear && model === "custom") {
    delete problems.parameters;
    const problem = customProblem(String(options.equation ?? ""), (options.parameters ?? []) as CustomParameter[]);
    if (problem) problems.equation = problem;
  }
  const missing = constantsProblem(equation, sets, setValues, constants);
  if (missing) problems.setValues = missing;
  if (nonlinear && fit.error) problems.constraints = fit.error;
  if (comparing && options.mode === "twoModels") {
    const [a, b] = [options.modelA, options.modelB] as ModelOptions[];
    if (a?.model && modelKey(a) === modelKey(b)) problems.modelB = "Choose two different equations";
  }
  if (comparing && options.mode === "sharedVsIndividual" && schema.kind === "xy" && schema.y.length < 2)
    problems.mode = "Comparing curves needs at least two Y data sets";
  const blocked = Object.values(problems)[0];

  function chooseEquation(id: string) {
    const next = equationFor(id, "linear");
    const log = next?.logFormula;
    set({
      model: id,
      constraints: {},
      constants: {},
      // With a constant per data set, one answer for all curves is the point of the fit.
      sharedParameters: next?.perSet ? [...next.names] : [],
      setValues: next?.perSet ? valuesFromTitles(sets) : {},
      ...(log ? {} : { xScale: "linear" }),
      ...(id === "custom" ? { parameters: parametersIn(String(options.equation ?? ""), []) } : {}),
    });
  }
  function chooseModel(key: string, id: string): Options {
    const log = equationFor(id === HILL_ONE ? "fourPL" : id, "log")?.logFormula;
    return {
      [key]: {
        model: id === HILL_ONE ? "fourPL" : id,
        ...(log ? { xScale: logX } : {}),
        ...(id === HILL_ONE ? { constraints: { HillSlope: { fixed: 1 } } } : {}),
      },
    };
  }

  function control(field: Field) {
    if (field.hidden) return null;
    if (field.type === "equation")
      return (
        <label>
          Equation
          <select value={model} onChange={(e) => chooseEquation(e.target.value)}>
            {!model && <option value="">Choose…</option>}
            <EquationOptions custom constants={!reading} />
          </select>
        </label>
      );
    if (nonlinear && field.key === "xScale" && !equation?.logFormula) return null;
    if (nonlinear && field.key === "xScale")
      return (
        <SettingField
          field={field}
          options={options}
          source={source}
          change={(xScale) =>
            set({
              xScale,
              constraints: {},
              sharedParameters: equation?.perSet ? [...equationFor(model, String(xScale))!.names] : [],
            })
          }
        />
      );
    if (nonlinear && field.key === "equation")
      return (
        <SettingField
          field={field}
          options={options}
          source={source}
          change={(text) =>
            set({
              equation: text,
              parameters: parametersIn(String(text), (options.parameters ?? []) as CustomParameter[]),
            })
          }
        />
      );
    if (nonlinear && field.key === "parameters")
      return (
        <CustomSettings
          parameters={(options.parameters ?? []) as CustomParameter[]}
          change={(parameters) => set({ parameters })}
        />
      );
    if (field.key === "modelA" || field.key === "modelB")
      return (
        <label>
          {field.label}
          <select
            value={modelKey(options[field.key] as ModelOptions)}
            onChange={(e) => set(chooseModel(field.key, e.target.value))}
          >
            <option value={HILL_ONE}>4PL with HillSlope = 1</option>
            <EquationOptions />
          </select>
        </label>
      );
    if (field.key === "modelOptions")
      return (
        <label>
          Equation
          <select
            value={modelKey(curve)}
            onChange={(e) => {
              const next = chooseModel("modelOptions", e.target.value);
              const names = equationFor(e.target.value, logX)?.names;
              set({ ...next, sharedParameters: names ? [mainParameter(names)] : [] });
            }}
          >
            {!curve.model && <option value="">Choose…</option>}
            <EquationOptions />
          </select>
        </label>
      );
    if (comparing && field.key === "sharedParameters")
      return curveEquation ? (
        <label>
          Shared parameter
          <select value={shared[0] ?? ""} onChange={(e) => set({ sharedParameters: [e.target.value] })}>
            {curveEquation.names.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
      ) : null;
    return (
      <SettingField
        field={field}
        options={options}
        source={source}
        change={(value) => set({ [field.key]: value })}
      />
    );
  }

  const fields = visibleFields(operation, options).filter(
    (f) => !f.choices || choicesFor(f, options).length > 1,
  );
  const basic = fields.filter((f) => !f.advanced);
  const advanced = fields.filter((f) => f.advanced && !f.hidden);
  const groups = groupsOf(schema).length;
  const compareLog =
    comparing &&
    (options.mode === "twoModels" ? [options.modelA, options.modelB] : [curve]).some(
      (m) => (m as ModelOptions)?.model && equationFor((m as ModelOptions).model!, "log")?.logFormula,
    );
  const setLogX = (scale: string) => {
    const patch: Options = {};
    for (const key of ["modelA", "modelB", "modelOptions"]) {
      const m = options[key] as ModelOptions | undefined;
      if (m?.model && equationFor(m.model, "log")?.logFormula) patch[key] = { ...m, xScale: scale };
    }
    const names = curve.model ? equationFor(curve.model, scale)?.names : undefined;
    set(names ? { ...patch, sharedParameters: [mainParameter(names)] } : patch);
  };

  const twoGroupTest = operation === "column.ttest" && Array.isArray(options.columns);
  const tip =
    twoGroupTest && groups > 2
      ? { text: `This table has ${groups} groups. To compare them all at once, use`, op: "column.one_way_anova" }
      : operation === "column.one_way_anova" && groups === 2
        ? { text: "With only two groups, the usual choice is", op: "column.ttest" }
        : undefined;

  function finished(): Options {
    const out = settle(operation, options, schema);
    if (nonlinear) {
      if (model === "custom") {
        out.parameters = (options.parameters as CustomParameter[]).map((p) => ({ ...p, initial: Number(p.initial) }));
        delete out.constraints;
        delete out.sharedParameters;
      } else {
        out.constraints = fit.constraints;
        const numbers = (draft: ConstantDraft, keys: string[]) =>
          Object.fromEntries(keys.map((k) => [k, Number(draft[k])]));
        if (equation?.perSet) out.setValues = numbers(setValues, sets.map((s) => s.id));
        else delete out.setValues;
        if (equation?.needs) out.constants = numbers(constants, equation.needs.map((n) => n.name));
        else delete out.constants;
        if (!reading) out.sharedParameters = shared;
      }
    }
    return out;
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (blocked || busy || !spec) return;
    setBusy(true);
    const name = title.trim() || `${spec.title} of ${source.title}`;
    const cmd = editing
      ? { op: "updateAnalysis", id: editing.analysisId, title: name, options: finished() }
      : {
          op: "createAnalysis",
          source: source.id,
          operation,
          operationVersion: spec.version,
          title: name.slice(0, 120),
          options: finished(),
        };
    try {
      if (await onSubmit(cmd)) onClose();
    } finally {
      setBusy(false);
    }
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
        onSubmit={submit}
        noValidate
      >
        <div className="flex items-center">
          <h2 className="flex items-center gap-2">
            <Calculator />
            {editing ? spec?.title : `Analyze “${source.title}”`}
          </h2>
          <button className="ml-auto" type="button" aria-label="Close" onClick={onClose}>
            <X />
          </button>
        </div>

        {!editing && (
          <section>
            {hidden > 0 && (
              <input
                type="search"
                aria-label="Find an analysis"
                placeholder="Find an analysis…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key !== "Enter") return;
                  e.preventDefault();
                  if (matches[0]) pick(matches[0].operation);
                }}
              />
            )}
            <div className="opList" ref={list}>
              {!matches.length && <p>Nothing matches. Try another word, or change the table type.</p>}
              {matches.map((a) => (
                <button
                  key={a.operation}
                  type="button"
                  className="opItem"
                  aria-pressed={operation === a.operation}
                  onClick={() => pick(a.operation)}
                >
                  <div className="opHead">
                    <strong>{a.title}</strong>
                    {operation === a.operation && <Check />}
                  </div>
                  <span>{a.summary}</span>
                </button>
              ))}
            </div>
            {!query && hidden > 0 && (
              <button type="button" className="quiet" onClick={() => setAll(!all)}>
                {all ? "Show common only" : `Show all ${available.length}`}
              </button>
            )}
          </section>
        )}

        <section className="settings" aria-label="Settings">
          {!editing && !matches.some((a) => a.operation === operation) && <strong>{spec?.title}</strong>}
          {tip && !editing && (
            <p className="tip">
              {tip.text}{" "}
              <button type="button" onClick={() => pick(tip.op)}>
                {available.find((a) => a.operation === tip.op)?.title}
              </button>
            </p>
          )}
          {operation.startsWith("column.") && schema.kind !== "column" && (
            <p className="fitNote">
              Each data set is one group. Replicates in a row are averaged first. With a single row, each replicate counts.
            </p>
          )}
          {basic.map((f) => {
            const drawn = control(f);
            return drawn && <div key={operation + f.key}>{drawn}</div>;
          })}
          {equation && (
            <ConstantFields item={equation} sets={sets} each={setValues} all={constants} change={set} />
          )}
          {equation && (
            <FitSettings
              item={equation}
              draft={(options.constraints ?? {}) as ConstraintDraft}
              setDraft={(constraints) =>
                set({
                  constraints,
                  sharedParameters: shared.filter((n) => constraints[n]?.fixed == null || constraints[n]?.fixed === ""),
                })
              }
              error={fit.error}
            />
          )}
          {equation && !reading && schema.kind === "xy" && schema.y.length > 1 && (
            <fieldset className="globalFit">
              <legend>Share between curves</legend>
              <p>Ticked parameters get one value for all curves. Leave blank to fit each curve alone.</p>
              <div>
                {equation.names.map((name) => {
                  const fixed = (options.constraints as ConstraintDraft)?.[name]?.fixed;
                  const locked = fixed != null && fixed !== "";
                  return (
                    <label key={name}>
                      <input
                        type="checkbox"
                        aria-label={"Share " + name}
                        disabled={locked || (!!equation.perSet && shared.length === 1 && shared.includes(name))}
                        checked={shared.includes(name)}
                        onChange={(e) =>
                          set({
                            sharedParameters: e.target.checked ? [...shared, name] : shared.filter((p) => p !== name),
                          })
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
          {compareLog && (
            <label>
              X values are
              <select value={logX} onChange={(e) => setLogX(e.target.value)}>
                <option value="linear">Concentrations or plain numbers</option>
                <option value="log">Already log10</option>
              </select>
            </label>
          )}
          {nonlinear && options.objective === "robust" && (
            <p className="fitNote">
              A robust fit reports no standard errors, confidence intervals, R² or AICc.
            </p>
          )}
          <details className="more" open={Object.keys(problems).some((k) => advanced.some((f) => f.key === k))}>
            <summary>More options</summary>
            <div>
              {advanced.map((f) => {
                const drawn = control(f);
                return drawn && <div key={operation + f.key}>{drawn}</div>;
              })}
              <label>
                Result name
                <input
                  maxLength={120}
                  value={title}
                  placeholder={`${spec?.title} of ${source.title}`}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </label>
            </div>
          </details>
        </section>

        <div className="actions flex items-center gap-2">
          <p role="status">{blocked ? `${blocked}.` : ""}</p>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" disabled={!!blocked || busy || !spec} className="primary">
            {editing ? "Save & recompute" : "Run analysis"}
          </button>
        </div>
      </form>
    </div>
  );
}
