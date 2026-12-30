import { useState } from "react";
import { X } from "lucide-react";
import type { Formula, Variable } from "../../../contracts/types";

const names = {
  ratio: "Ratio (÷)",
  sum: "Sum (+)",
  difference: "Difference (−)",
  product: "Product (×)",
  log10: "Log base 10",
  ln: "Natural log",
  normalize: "Normalize to 0–100",
  standardize: "Z-score",
  threshold: "If below a threshold",
};
const signs = { ratio: "÷", sum: "+", difference: "−", product: "×" };

export function expression(f: Formula, columns: Variable[]) {
  const title = (id: string) => columns.find((v) => v.id === id)?.title ?? "…";
  const x = title(f.source);
  if ("other" in f) return x + " " + signs[f.kind] + " " + title(f.other);
  switch (f.kind) {
    case "threshold":
      return `If ${x} < ${f.cutoff}, return ${f.below}, else ${f.otherwise}`;
    case "normalize":
      return `100 × (${x} − min) / (max − min)`;
    case "standardize":
      return `(${x} − mean) / SD`;
    default:
      return f.kind + "(" + x + ")";
  }
}

export function FormulaEditor({
  columns,
  index,
  editing,
  close,
  save,
}: {
  columns: Variable[];
  index: number;
  editing: boolean;
  close: () => void;
  save: (formula: Formula | null, title: string) => Promise<boolean>;
}) {
  const target = editing ? columns[index] : undefined;
  const initial = target?.formula;
  const options = columns.filter(
    (v) => v.role === "continuous" && v !== target,
  );
  const [title, setTitle] = useState(target?.title ?? "");
  const [kind, setKind] = useState<Formula["kind"]>(initial?.kind ?? "ratio");
  const [source, setSource] = useState(
    initial?.source ??
      options.find((v) => v === columns[index])?.id ??
      options[0].id,
  );
  const [other, setOther] = useState(
    initial && "other" in initial
      ? initial.other
      : (options.find((v) => v.id !== source)?.id ?? source),
  );
  const [params, setParams] = useState(
    initial?.kind === "threshold"
      ? [initial.cutoff, initial.below, initial.otherwise].map(String)
      : ["0", "0", "1"],
  );
  const [saving, setSaving] = useState(false);
  const [cutoff, below, otherwise] = params.map(Number);
  function build(): Formula {
    switch (kind) {
      case "sum":
      case "difference":
      case "product":
      case "ratio":
        return { kind, source, other };
      case "threshold":
        return { kind, source, cutoff, below, otherwise };
      default:
        return { kind, source };
    }
  }
  const formula = build();
  const choices = options.map((v) => (
    <option key={v.id} value={v.id}>
      {v.title}
    </option>
  ));
  const hint =
    kind === "normalize" || kind === "standardize"
      ? "Uses all included values. At least two distinct values are required." +
        (kind === "standardize" ? " SD is the sample standard deviation." : "")
      : kind === "ln" || kind === "log10"
        ? "Only positive values have a logarithm."
        : kind === "ratio"
          ? "A zero denominator displays #DIV/0!."
          : "Source cells stay editable.";
  return (
    <div className="shade">
      <form
        role="dialog"
        aria-modal="true"
        aria-label="Calculated column"
        className="formulaForm"
        onSubmit={async (e) => {
          e.preventDefault();
          if (saving) return;
          setSaving(true);
          if (!(await save(formula, title.trim()))) setSaving(false);
        }}
      >
        <div className="flex items-center">
          <h2>{editing ? "Edit formula" : "Calculated column"}</h2>
          <button
            className="ml-auto"
            type="button"
            aria-label="Close"
            onClick={close}
          >
            <X />
          </button>
        </div>
        {editing ? (
          <strong>{title}</strong>
        ) : (
          <label>
            Column name
            <input
              autoFocus
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Speed (m/s)"
            />
          </label>
        )}
        <label>
          Operation
          <select
            autoFocus={editing}
            value={kind}
            onChange={(e) => setKind(e.target.value as Formula["kind"])}
          >
            {Object.entries(names).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div className="flex gap-3">
          <label>
            {kind === "ratio" ? "Numerator" : "Variable"}
            <select value={source} onChange={(e) => setSource(e.target.value)}>
              {choices}
            </select>
          </label>
          {"other" in formula && (
            <label>
              {kind === "ratio" ? "Denominator" : "Second variable"}
              <select value={other} onChange={(e) => setOther(e.target.value)}>
                {choices}
              </select>
            </label>
          )}
        </div>
        {kind === "threshold" && (
          <div className="flex gap-3">
            {["Cutoff", "If below", "Otherwise"].map((label, i) => (
              <label key={label}>
                {label}
                <input
                  type="number"
                  step="any"
                  required
                  value={params[i]}
                  onChange={(e) =>
                    setParams(
                      params.map((v, j) => (i === j ? e.target.value : v)),
                    )
                  }
                />
              </label>
            ))}
          </div>
        )}
        <div className="formulaPreview">
          <strong>ƒx　{expression(formula, columns)}</strong>
          <p>
            {hint} Missing or invalid results are omitted from analyses.
            Exclusions follow the inputs.
          </p>
        </div>
        <div className="flex justify-end gap-2">
          {editing && (
            <button
              className="mr-auto text-red-700"
              type="button"
              disabled={saving}
              onClick={async () => {
                setSaving(true);
                if (!(await save(null, title))) setSaving(false);
              }}
            >
              Remove column
            </button>
          )}
          <button type="button" onClick={close}>
            Cancel
          </button>
          <button className="primary" disabled={!title.trim() || saving}>
            {editing ? "Apply formula" : "Add column"}
          </button>
        </div>
      </form>
    </div>
  );
}
