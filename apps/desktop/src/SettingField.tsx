import { useEffect, useState } from "react";
import { Plus, X } from "lucide-react";
import { rpc } from "./bridge";
import type { Cell, DataNode } from "./model";
import {
  activeGroups,
  choicesFor,
  factorOf,
  groupsOf,
  variablesFor,
  type Field,
  type Options,
} from "./settings";

/** Distinct texts in one table column, read once from the first rows. */
function useTexts(source: DataNode, column: number, unique: boolean) {
  const [found, setFound] = useState<string[]>([]);
  useEffect(() => {
    let live = true;
    const h = Math.min(source.payload.table.rowCount, 512);
    if (h <= 0 || column < 0) return;
    rpc<Cell[][]>({ op: "tile", id: source.id, rect: { r: 0, c: column, h, w: 1 } })
      .then((rows) => {
        if (!live) return;
        const texts = rows.map((row) => row[0]?.[0]?.trim() ?? "");
        setFound(unique ? [...new Set(texts.filter(Boolean))].sort() : texts);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [source.id, column, unique]);
  return found;
}

function Select({
  value,
  items,
  label,
  change,
}: {
  value: string;
  items: { id: string; title: string }[];
  label?: string;
  change: (id: string) => void;
}) {
  const known = items.some((i) => i.id === value);
  return (
    <select aria-label={label} value={known ? value : ""} onChange={(e) => change(e.target.value)}>
      {!known && <option value="">Choose…</option>}
      {items.map((i) => (
        <option key={i.id} value={i.id}>
          {i.title}
        </option>
      ))}
    </select>
  );
}

function RowSelect({ value, source, change }: { value: unknown; source: DataNode; change: (v: number) => void }) {
  const labels = useTexts(source, 0, false);
  const count = Math.max(labels.length, Math.min(source.payload.table.rowCount, 512));
  return (
    <Select
      value={String(value ?? "")}
      items={Array.from({ length: count }, (_, i) => ({
        id: String(i + 1),
        title: labels[i] || `Row ${i + 1}`,
      }))}
      change={(id) => change(Number(id))}
    />
  );
}

function Reference({
  variable,
  source,
  value,
  change,
}: {
  variable: { id: string; title: string };
  source: DataNode;
  value: string;
  change: (level: string) => void;
}) {
  const schema = source.payload.table.schema;
  const index = "columns" in schema ? schema.columns.findIndex((c) => c.id === variable.id) : -1;
  const levels = useTexts(source, index, true);
  return (
    <label>
      Compare {variable.title} with
      <select
        aria-label={`Reference level for ${variable.title}`}
        value={value}
        onChange={(e) => change(e.target.value)}
      >
        <option value="">{levels[0] ? `${levels[0]} (first)` : "First level"}</option>
        {levels.map((level) => (
          <option key={level}>{level}</option>
        ))}
      </select>
    </label>
  );
}

export function SettingField({
  field,
  options,
  source,
  change,
}: {
  field: Field;
  options: Options;
  source: DataNode;
  change: (value: unknown) => void;
}) {
  const schema = source.payload.table.schema;
  const value = options[field.key];
  const groups = activeGroups(schema, options);

  switch (field.type) {
    case "choice": {
      const choices = choicesFor(field, options);
      const hint = choices.find((c) => c.value === value)?.hint;
      return (
        <div>
          <label>
            {field.label}
            <Select
              value={String(value ?? "")}
              items={choices.map((c) => ({ id: c.value, title: c.label }))}
              change={change}
            />
          </label>
          {(hint || field.help) && <small>{hint ?? field.help}</small>}
        </div>
      );
    }
    case "bool":
      return (
        <div>
          <label className="checkRow">
            <input type="checkbox" checked={value === true} onChange={(e) => change(e.target.checked)} />
            {field.label}
          </label>
          {field.help && <small>{field.help}</small>}
        </div>
      );
    case "number":
    case "integer": {
      const k = factorOf(field);
      const show = (n: number) => Number((n * k).toPrecision(12));
      return (
        <div>
          <label>
            {field.label}
            {field.percent ? " (%)" : ""}
            <input
              type="number"
              step={field.type === "integer" ? (field.step ?? 1) : "any"}
              min={field.min == null ? undefined : show(field.min)}
              max={field.max == null ? undefined : show(field.max)}
              value={typeof value === "number" ? show(value) : ""}
              onChange={(e) =>
                change(e.target.value === "" ? "" : Number((e.target.valueAsNumber / k).toPrecision(12)))
              }
            />
          </label>
          {field.help && <small>{field.help}</small>}
        </div>
      );
    }
    case "text":
      return (
        <label>
          {field.label}
          <input value={String(value ?? "")} spellCheck={false} onChange={(e) => change(e.target.value)} />
        </label>
      );
    case "columns": {
      const ids = (value ?? []) as string[];
      return (
        <div className="parameterGrid">
          {field.labels!.map((label, i) => (
            <label key={label}>
              {label}
              <Select
                value={ids[i] ?? ""}
                items={groups}
                change={(id) => change(field.labels!.map((_, k) => (k === i ? id : (ids[k] ?? ""))))}
              />
            </label>
          ))}
        </div>
      );
    }
    case "column":
      return (
        <label>
          {field.label}
          <Select value={String(value ?? "")} items={groups} change={change} />
        </label>
      );
    case "columnIndex":
      return (
        <label>
          {field.label}
          <Select
            value={groups[value as number]?.id ?? ""}
            items={groups}
            change={(id) => change(groups.findIndex((g) => g.id === id))}
          />
        </label>
      );
    case "row":
      return (
        <label>
          {field.label}
          <RowSelect value={value} source={source} change={change} />
        </label>
      );
    case "pairs": {
      const pairs = (value ?? []) as string[][];
      return (
        <fieldset className="globalFit">
          <legend>{field.label}</legend>
          {pairs.map((pair, i) => (
            <div className="pairRow" key={i}>
              {[0, 1].map((side) => (
                <Select
                  key={side}
                  label={`Pair ${i + 1}, group ${side + 1}`}
                  value={pair[side] ?? ""}
                  items={groups}
                  change={(id) =>
                    change(pairs.map((p, k) => (k === i ? (side ? [p[0], id] : [id, p[1]]) : p)))
                  }
                />
              ))}
              <button type="button" aria-label={`Remove pair ${i + 1}`} onClick={() => change(pairs.filter((_, k) => k !== i))}>
                <X />
              </button>
            </div>
          ))}
          <button type="button" className="quiet" onClick={() => change([...pairs, ["", ""]])}>
            <Plus /> Add a pair
          </button>
        </fieldset>
      );
    }
    case "dataSets": {
      const every = groupsOf(schema);
      const ids = value ? (value as string[]) : every.map((g) => g.id);
      if (every.length <= field.minCount!) return null;
      return (
        <fieldset>
          <legend>{field.label}</legend>
          <div className="variableChoice">
            {every.map((g) => (
              <label key={g.id} className="checkRow">
                <input
                  type="checkbox"
                  checked={ids.includes(g.id)}
                  onChange={(e) => {
                    const next = every.map((a) => a.id).filter((id) => (id === g.id ? e.target.checked : ids.includes(id)));
                    change(next.length === every.length ? undefined : next);
                  }}
                />
                {g.title}
              </label>
            ))}
          </div>
        </fieldset>
      );
    }
    case "variable":
      return (
        <label>
          {field.label}
          <Select value={String(value ?? "")} items={variablesFor(field, options, schema)} change={change} />
        </label>
      );
    case "variables": {
      const ids = (value ?? []) as string[];
      const all = variablesFor(field, options, schema);
      return (
        <fieldset>
          <legend>
            {field.label} · {ids.length} selected
          </legend>
          {all.length ? (
            <div className="variableChoice">
              {all.map((v) => (
                <label key={v.id} className="checkRow">
                  <input
                    type="checkbox"
                    checked={ids.includes(v.id)}
                    onChange={(e) =>
                      change(all.map((a) => a.id).filter((id) => (id === v.id ? e.target.checked : ids.includes(id))))
                    }
                  />
                  {v.title}
                  {v.role === "categorical" && field.role === "predictor" && " (category)"}
                </label>
              ))}
            </div>
          ) : (
            <p>
              {field.role === "categorical"
                ? "This table has no category columns. Set a column's type to Category first."
                : "This table has no number columns to use."}
            </p>
          )}
        </fieldset>
      );
    }
    case "references": {
      const chosen = (options.columns ?? []) as string[];
      const categories =
        schema.kind === "multipleVariables"
          ? schema.columns.filter((v) => v.role === "categorical" && chosen.includes(v.id))
          : [];
      const levels = (value ?? {}) as Record<string, string>;
      return categories.length ? (
        <div className="parameterGrid">
          {categories.map((v) => (
            <Reference
              key={v.id}
              variable={v}
              source={source}
              value={levels[v.id] ?? ""}
              change={(level) => {
                const { [v.id]: _, ...rest } = levels;
                change(level ? { ...rest, [v.id]: level } : rest);
              }}
            />
          ))}
        </div>
      ) : null;
    }
  }
  return null;
}
