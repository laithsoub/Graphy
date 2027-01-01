import { useState } from "react";
import { Plus } from "lucide-react";
import type { Guide } from "../model";

/** Asks for the place of a new reference line. */
export function GuideForm({ axes, add }: { axes: ("x" | "y")[]; add: (guide: Guide) => void }) {
  const [axis, setAxis] = useState(axes[0]);
  const [value, setValue] = useState("");
  const [label, setLabel] = useState("");
  const ready = !!value.trim() && Number.isFinite(Number(value));
  return (
    <form
      className="guideForm"
      onSubmit={(e) => {
        e.preventDefault();
        if (!ready) return;
        add({ id: "gl" + Date.now().toString(36).slice(-6), axis, value: Number(value), label: label.trim(), color: "#64748b", dashed: true });
        setValue("");
        setLabel("");
      }}
    >
      <label>
        Line at
        <span>
          {axes.length > 1 && (
            <select aria-label="Axis of the line" value={axis} onChange={(e) => setAxis(e.target.value as "x" | "y")}>
              {axes.map((a) => (
                <option key={a} value={a}>
                  {a.toUpperCase()} =
                </option>
              ))}
            </select>
          )}
          <input aria-label="Value of the line" type="number" step="any" placeholder="Value" value={value} onChange={(e) => setValue(e.target.value)} />
        </span>
      </label>
      <label>
        Label
        <input aria-label="Label of the line" placeholder="Optional" maxLength={100} value={label} onChange={(e) => setLabel(e.target.value)} />
      </label>
      <button type="submit" disabled={!ready} title={ready ? undefined : "Enter a value first"}>
        <Plus />
        Add line
      </button>
    </form>
  );
}
