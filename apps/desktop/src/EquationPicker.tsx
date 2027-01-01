import catalog from "../../../sidecar/python/src/graphy_worker/stats/equations.json" with { type: "json" };

type Model = keyof typeof catalog;
type Constant = { name: string; label: string; above?: boolean };
type Equation = (typeof catalog)[Model] & {
  /** A value that differs between data sets, such as an inhibitor concentration. */
  perSet?: Constant;
  /** Values typed in for the whole experiment. */
  needs?: Constant[];
};
const entries = Object.entries(catalog) as [Model, Equation][];
const groups = [...new Set(entries.map(([, item]) => item.group))];

export function modelId(key: string): Model | "custom" {
  if (key === "custom") return key;
  return (
    entries.find(
      ([id, item]) => id === key || item.aliases.some((a) => a === key),
    )?.[0] ?? "fourPL"
  );
}

const LOGGED = ["EC50", "IC50", "Ki"];
export function equationFor(key: string, scale: string) {
  const id = modelId(key);
  if (id === "custom") return null;
  const item: Equation = catalog[id];
  const log = scale === "log" && !!item.logFormula;
  const adjust = (p: string) => (log && LOGGED.includes(p) ? "Log" + p : p);
  return {
    ...item,
    formula: log ? item.logFormula : item.formula,
    names: item.parameters.map(adjust),
    positive: item.positive.filter((p) => !log || !LOGGED.includes(p)),
    nonnegative: item.nonnegative && !log,
  };
}

/** `constants` adds the equations that need values besides the table. */
export function EquationOptions({ custom = false, constants = false }: { custom?: boolean; constants?: boolean }) {
  return (
    <>
      {groups.map((group) => (
        <optgroup key={group} label={group}>
          {entries
            .filter(([, item]) => item.group === group && (constants || !(item.perSet || item.needs)))
            .map(([id, item]) => (
              <option key={id} value={id}>
                {item.label}
              </option>
            ))}
        </optgroup>
      ))}
      {custom && <option value="custom">My own equation</option>}
    </>
  );
}

export type ConstantDraft = Record<string, string | number>;
type Named = { id: string; title: string };

/** Values written in the titles, as in “5 µM”, when every data set has exactly one. */
export function valuesFromTitles(sets: Named[]): ConstantDraft {
  const found = sets.map((s) => {
    if (/^\s*(control|vehicle|none|no\b|untreated|without|buffer)/i.test(s.title)) return 0;
    const numbers = s.title.replace(/−/g, "-").match(/\d+(?:\.\d+)?(?:e[+-]?\d+)?/gi) ?? [];
    return numbers.length === 1 ? Number(numbers[0]) : null;
  });
  return found.every((v) => v !== null) ? Object.fromEntries(sets.map((s, i) => [s.id, found[i]!])) : {};
}

const blank = (v: unknown) => v == null || v === "";
export function constantsProblem(item: Selected | null, sets: Named[], each: ConstantDraft, all: ConstantDraft) {
  for (const need of item?.needs ?? []) {
    const v = all[need.name];
    if (blank(v) || !Number.isFinite(Number(v))) return `Enter “${need.label}”`;
    if (Number(v) < 0 || (need.above && Number(v) === 0))
      return `“${need.label}” must be ${need.above ? "above zero" : "zero or more"}`;
  }
  if (!item?.perSet) return;
  if (sets.length < 2) return "This equation needs at least two data sets";
  const open = sets.find((s) => blank(each[s.id]) || !(Number(each[s.id]) >= 0));
  if (open) return `Enter the ${item.perSet.label.toLowerCase()} of “${open.title}”`;
  if (new Set(sets.map((s) => Number(each[s.id]))).size < 2)
    return `The data sets need different values of “${item.perSet.label}”`;
}

export function ConstantFields({
  item,
  sets,
  each,
  all,
  change,
}: {
  item: Selected;
  sets: Named[];
  each: ConstantDraft;
  all: ConstantDraft;
  change: (patch: { setValues?: ConstantDraft; constants?: ConstantDraft }) => void;
}) {
  const field = (key: string, label: string, value: unknown, store: (v: string) => void) => (
    <label key={key}>
      {label}
      <input
        type="number"
        step="any"
        min={0}
        value={blank(value) ? "" : String(value)}
        onChange={(e) => store(e.target.value)}
      />
    </label>
  );
  return (
    <>
      {item.needs && (
        <fieldset>
          <legend>Known values</legend>
          <p>These are not fitted. Use one unit for all concentrations.</p>
          <div className="parameterGrid">
            {item.needs.map((n) => field(n.name, n.label, all[n.name], (v) => change({ constants: { ...all, [n.name]: v } })))}
          </div>
        </fieldset>
      )}
      {item.perSet && (
        <fieldset>
          <legend>{item.perSet.label}</legend>
          <p>One value for each data set. Enter 0 where there was none.{item.logFormula ? " Use molar units if X is the log of molar concentrations." : ""}</p>
          <div className="parameterGrid">
            {sets.map((s) => field(s.id, s.title, each[s.id], (v) => change({ setValues: { ...each, [s.id]: v } })))}
          </div>
        </fieldset>
      )}
    </>
  );
}

const fields = ["initial", "lower", "upper", "fixed"] as const;
type Field = (typeof fields)[number];
export type ConstraintDraft = Record<
  string,
  Partial<Record<Field, string | number>>
>;
type Selected = NonNullable<ReturnType<typeof equationFor>>;

export function readConstraints(item: Selected | null, draft: ConstraintDraft) {
  const constraints: Record<string, Partial<Record<Field, number>>> = {};
  if (!item) return { constraints };
  let free = 0;
  for (const name of item.names) {
    const row = draft[name] ?? {};
    const values: Partial<Record<Field, number>> = {};
    for (const field of fields) {
      const raw = row[field];
      if (raw == null || raw === "") continue;
      if (field !== "fixed" && row.fixed != null && row.fixed !== "") continue;
      const n = Number(raw);
      if (!Number.isFinite(n))
        return { error: "Enter a finite value for " + name };
      if (item.positive.some((p) => p === name) && n < 1e-15)
        return { error: name + " must be at least 1e−15." };
      if (name === "S" && (n < 0.0001 || n > 10000))
        return { error: "S must be between 0.0001 and 10000." };
      if (
        name === "HillSlope" &&
        field === "fixed" &&
        n === 0 &&
        item.parameters.includes("S")
      )
        return { error: "A 5PL fit requires a nonzero HillSlope." };
      values[field] = n;
    }
    const { lower, upper, initial, fixed } = values;
    if (fixed === undefined) free++;
    if (lower !== undefined && upper !== undefined && lower >= upper)
      return { error: name + " needs a lower limit below its upper limit." };
    if (
      initial !== undefined &&
      (initial < (lower ?? -Infinity) || initial > (upper ?? Infinity))
    )
      return { error: name + " must start within its limits." };
    if (Object.keys(values).length) constraints[name] = values;
  }
  return free
    ? { constraints }
    : { error: "Leave at least one parameter free to fit." };
}

export function FitSettings({
  item,
  draft,
  setDraft,
  error,
}: {
  item: Selected;
  draft: ConstraintDraft;
  setDraft: (next: ConstraintDraft) => void;
  error?: string;
}) {
  return (
    <section className="fitSettings">
      <div className="fitEquation">Y = {item.formula}</div>
      <small>
        {[item.nonnegative && "X ≥ 0", ...item.positive.map((p) => p + " > 0")]
          .filter(Boolean)
          .join("   ·   ")}
      </small>
      <details>
        <summary>Starting values and limits</summary>
        <p>
          Leave blank to let Graphy choose. A fixed value is not fitted.
        </p>
        <div className="fitGrid">
          <b>Parameter</b>
          <b>Start</b>
          <b>Lower</b>
          <b>Upper</b>
          <b>Fixed</b>
          {item.names.map((name) => {
            const row = draft[name] ?? {};
            return (
              <div key={name} style={{ display: "contents" }}>
                <span>{name}</span>
                {fields.map((field) => (
                  <input
                    type="number"
                    step="any"
                    key={field}
                    aria-label={name + " " + field}
                    disabled={
                      field !== "fixed" && row.fixed != null && row.fixed !== ""
                    }
                    value={row[field] ?? ""}
                    placeholder={field === "initial" ? "Auto" : ""}
                    onChange={(e) =>
                      setDraft({
                        ...draft,
                        [name]: { ...row, [field]: e.target.value },
                      })
                    }
                  />
                ))}
              </div>
            );
          })}
        </div>
      </details>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

const FUNCTIONS =
  "exp log ln log10 log2 sqrt abs sin cos tan sinh cosh tanh pow min max pi e X x".split(" ");

export type CustomParameter = { name: string; initial: number | string };

/** Every name in a formula that is not X, a function or a constant is a parameter to fit. */
export function parametersIn(formula: string, known: CustomParameter[]): CustomParameter[] {
  // The leading number group swallows 1e5 whole, so its "e5" is never taken for a name.
  const tokens = formula.match(/\d+(\.\d*)?([eE][+-]?\d+)?|[A-Za-z_]\w*/g) ?? [];
  const wanted = [...new Set(tokens)].filter(
    (t) => /^[A-Za-z_]/.test(t) && !FUNCTIONS.includes(t),
  );
  return wanted.map((name) => known.find((p) => p.name === name) ?? { name, initial: 1 });
}

export function customProblem(formula: string, parameters: CustomParameter[]) {
  if (!formula.trim()) return "Enter “Formula Y(X)”";
  if (!/(^|[^\w])[xX]($|[^\w])/.test(formula)) return "The formula must use X";
  if (!parameters.length) return "The formula needs at least one parameter to fit";
  const blank = parameters.find((p) => p.initial === "" || !Number.isFinite(Number(p.initial)));
  if (blank) return `Enter a starting value for ${blank.name}`;
}

export function CustomSettings({
  parameters,
  change,
}: {
  parameters: CustomParameter[];
  change: (next: CustomParameter[]) => void;
}) {
  if (!parameters.length)
    return <p>Example: Top * exp(-K * X). Names other than X become parameters.</p>;
  return (
    <fieldset>
      <legend>Starting values</legend>
      <p>Rough guesses near the answer help the fit succeed.</p>
      <div className="parameterGrid">
        {parameters.map((p, i) => (
          <label key={p.name}>
            {p.name}
            <input
              type="number"
              step="any"
              value={p.initial}
              onChange={(e) =>
                change(
                  parameters.map((q, k) =>
                    k === i ? { ...q, initial: e.target.value } : q,
                  ),
                )
              }
            />
          </label>
        ))}
      </div>
    </fieldset>
  );
}
