import { useState } from "react";
import { X } from "lucide-react";

const EXAMPLES = ["sin(x)", "x^2 - 3*x", "100 / (1 + exp(-x))", "exp(-x^2 / 2)"];

/** Draws y = f(x) as a new table with its graph. */
export function FunctionDialog({
  change,
  close,
}: {
  change: (input: Record<string, unknown>, fail?: (msg: string) => void) => Promise<boolean>;
  close: () => void;
}) {
  const [formula, setFormula] = useState("");
  const [from, setFrom] = useState("-10");
  const [to, setTo] = useState("10");
  const [error, setError] = useState("");
  const bad = !formula.trim()
    ? "Enter a formula"
    : !from.trim() || !to.trim() || !Number.isFinite(Number(from)) || !Number.isFinite(Number(to))
      ? "Enter the first and last X"
      : Number(from) >= Number(to)
        ? "The first X must be below the last X"
        : "";
  return (
    <div className="shade" onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <form
        className="fileForm"
        role="dialog"
        aria-modal="true"
        aria-label="Plot a function"
        onSubmit={async (e) => {
          e.preventDefault();
          if (bad) return;
          setError("");
          const input = { op: "plotFunction", formula, xMin: Number(from), xMax: Number(to) };
          if (await change(input, (m) => setError(m.replace(/^Error: /, "")))) close();
        }}
      >
        <div className="flex items-center">
          <h2>Plot a function</h2>
          <button type="button" className="ml-auto" aria-label="Close" onClick={close}>
            <X />
          </button>
        </div>
        <label>
          y =
          <input autoFocus maxLength={400} value={formula} placeholder="sin(x)" onChange={(e) => setFormula(e.target.value)} />
        </label>
        <p>
          Try{" "}
          {EXAMPLES.map((x) => (
            <button key={x} type="button" className="quiet" onClick={() => setFormula(x)}>
              {x}
            </button>
          ))}
        </p>
        <div className="fileGrid">
          <label>
            First X
            <input type="number" step="any" value={from} onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label>
            Last X
            <input type="number" step="any" value={to} onChange={(e) => setTo(e.target.value)} />
          </label>
        </div>
        {error && (
          <p className="fileError" role="alert">
            {error}
          </p>
        )}
        <div className="actions flex items-center gap-2">
          <p role="status">{formula && bad ? bad + "." : ""}</p>
          <button type="button" onClick={close}>
            Cancel
          </button>
          <button className="primary" disabled={!!bad}>
            Draw
          </button>
        </div>
      </form>
    </div>
  );
}
