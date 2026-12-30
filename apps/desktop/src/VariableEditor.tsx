import { Plus, X } from "lucide-react";
import type { Variable } from "../../../contracts/types";

type Draft = Omit<Variable, "id">;

export function initialVariables(): Draft[] {
  return [
    { title: "Case", role: "label" },
    { title: "Group", role: "categorical" },
    { title: "Measure A", role: "continuous" },
    { title: "Measure B", role: "continuous" },
    { title: "Measure C", role: "continuous" },
  ];
}

export function VariableEditor({
  columns,
  onChange,
}: {
  columns: Draft[];
  onChange: (columns: Draft[]) => void;
}) {
  const patch = (i: number, values: Partial<Draft>) =>
    onChange(
      columns.map((c, index) => (index === i ? { ...c, ...values } : c)),
    );
  return (
    <section aria-label="Variable setup">
      <div className="flex items-center justify-between mb-2">
        <strong>Variables · {columns.length}</strong>
        <button
          type="button"
          disabled={columns.length >= 2048}
          onClick={() => {
            onChange([
              ...columns,
              { role: "continuous", title: "Variable " + (columns.length + 1) },
            ]);
            requestAnimationFrame(() =>
              document.getElementById("var-" + columns.length)?.focus(),
            );
          }}
        >
          <Plus />
          Add variable
        </button>
      </div>
      <div className="variableRows">
        {columns.map((col, i) => (
          <div className="variableRow" key={i}>
            <input
              id={"var-" + i}
              aria-label={"Variable " + (i + 1) + " name"}
              value={col.title}
              required
              maxLength={64}
              pattern=".*\S.*"
              onFocus={(e) => e.target.select()}
              onPaste={(e) => {
                const names = e.clipboardData
                  .getData("text/plain")
                  .split(/\r?\n/)[0]
                  .split("\t");
                if (names.length <= 1) return;
                e.preventDefault();
                if (names.some((name) => name.trim().length > 64)) {
                  e.currentTarget.setCustomValidity(
                    "Use column names of at most 64 characters.",
                  );
                  e.currentTarget.reportValidity();
                  return;
                }
                if (names.length > 2048 - i) {
                  e.currentTarget.setCustomValidity(
                    "Paste at most " + (2048 - i) + " headers here.",
                  );
                  e.currentTarget.reportValidity();
                  return;
                }
                e.currentTarget.setCustomValidity("");
                const next = [...columns];
                names.forEach((value, j) => {
                  next[i + j] = {
                    title: value.trim(),
                    role: next[i + j]?.role ?? "continuous",
                  };
                });
                onChange(next);
              }}
              onChange={(e) => {
                e.target.setCustomValidity("");
                patch(i, { title: e.target.value });
              }}
            />
            <select
              aria-label={"Variable " + (i + 1) + " type"}
              value={col.role}
              onChange={(e) =>
                patch(i, { role: e.target.value as Variable["role"] })
              }
            >
              <option value="continuous">Continuous</option>
              <option value="categorical">Categorical</option>
              <option value="label">Label</option>
            </select>
            <button
              type="button"
              aria-label={"Remove variable " + (i + 1)}
              disabled={columns.length === 1}
              onClick={() =>
                onChange(columns.filter((_, index) => index !== i))
              }
            >
              <X />
            </button>
          </div>
        ))}
      </div>
      <p className="mt-2">
        Paste tab-separated column names into a name field. Check the type of
        each column before creating the table.
      </p>
    </section>
  );
}
