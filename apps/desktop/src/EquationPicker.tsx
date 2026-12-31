import catalog from "../../../sidecar/python/src/graphy_worker/stats/equations.json" with { type: "json" };

type Model = keyof typeof catalog;
type Equation = (typeof catalog)[Model];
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

export function equationFor(key: string, scale: string) {
  const id = modelId(key);
  if (id === "custom") return null;
  const item = catalog[id];
  const log = scale === "log" && !!item.logFormula;
  const adjust = (p: string) => (log && ["EC50", "IC50"].includes(p) ? "Log" + p : p);
  return {
    ...item,
    formula: log ? item.logFormula : item.formula,
    names: item.parameters.map(adjust),
    positive: item.positive.filter((p) => !log || !["EC50", "IC50"].includes(p)),
    nonnegative: item.nonnegative && !log,
  };
}

export function EquationOptions({ custom = false }: { custom?: boolean }) {
  return (
    <>
      {groups.map((group) => (
        <optgroup key={group} label={group}>
          {entries
            .filter(([, item]) => item.group === group)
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
