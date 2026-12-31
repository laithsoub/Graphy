// One description of every analysis setting, shared with the worker that enforces it.
import SPEC from "../../../sidecar/python/src/graphy_worker/stats/options.json" with { type: "json" };
import type { Schema } from "./model";

export type Options = Record<string, unknown>;
type When = Record<string, unknown[] | Record<string, unknown[]>>;
export type Choice = { value: string; label: string; hint?: string; when?: When };
export type Field = {
  key: string;
  label: string;
  type: string;
  default?: unknown;
  help?: string;
  when?: When;
  advanced?: boolean;
  optional?: boolean;
  hidden?: boolean;
  choices?: Choice[];
  min?: number;
  max?: number;
  step?: number;
  percent?: boolean;
  scale?: number;
  count?: number;
  labels?: string[];
  role?: string;
  minCount?: number;
  maxCount?: number;
};
export type Named = { id: string; title: string; role?: string };

export const fieldsOf = (operation: string) =>
  ((SPEC as unknown as Record<string, Field[]>)[operation] ?? []);

export function applies(when: When | undefined, options: Options): boolean {
  const listed = (key: string, values: unknown) =>
    (values as unknown[]).includes(options[key]);
  return Object.entries(when ?? {}).every(([key, values]) =>
    key === "not"
      ? !Object.entries(values).some(([k, v]) => listed(k, v))
      : listed(key, values),
  );
}

export const choicesFor = (field: Field, options: Options) =>
  (field.choices ?? []).filter((c) => applies(c.when, options));

export const factorOf = (field: Field) =>
  field.percent ? 100 : (field.scale ?? 1);

/** Columns or groups a comparison can use. */
export function groupsOf(schema: Schema): Named[] {
  if ("columns" in schema) return schema.columns;
  return "groups" in schema ? schema.groups : "y" in schema ? schema.y : [];
}

/** Groups still in play once some data sets are left out. */
export function activeGroups(schema: Schema, options: Options): Named[] {
  const chosen = options.dataSets as string[] | undefined;
  return groupsOf(schema).filter((g) => !chosen?.length || chosen.includes(g.id));
}

/** Variables a field can use, leaving out those already given another job. */
export function variablesFor(field: Field, options: Options, schema: Schema) {
  const all: Named[] = schema.kind === "multipleVariables" ? schema.columns : [];
  if (field.role !== "predictor")
    return all.filter((v) => v.role === (field.role ?? "continuous"));
  const taken = [options.response, options.time, options.event];
  return all.filter((v) => v.role !== "label" && !taken.includes(v.id));
}

/** Starting value read from the table, or undefined when only the user can know. */
function fromTable(field: Field, options: Options, schema: Schema): unknown {
  const groups = activeGroups(schema, options);
  switch (field.type) {
    case "columns":
      return groups.length === field.count ? groups.map((g) => g.id) : Array(field.count).fill("");
    case "column":
      return groups[0]?.id;
    case "columnIndex":
      return groups.length === 2 ? (field.key === "patientColumn" ? 1 : 0) : undefined;
    case "row":
      return 1;
    case "pairs":
      return [];
    case "variables":
      return variablesFor(field, options, schema)
        .filter((v) => field.role === "categorical" || v.role === "continuous")
        .map((v) => v.id);
  }
}

/** Keeps every setting that applies, starts newly shown ones and drops choices that no longer fit. */
export function settle(operation: string, options: Options, schema: Schema): Options {
  const live = { ...options };
  const out: Options = {};
  for (const field of fieldsOf(operation)) {
    const { key } = field;
    if (!applies(field.when, live)) {
      delete live[key];
      continue;
    }
    let value = live[key];
    if (value === undefined && !field.optional)
      value = field.default ?? fromTable(field, live, schema);
    if (field.choices) {
      const open = choicesFor(field, live);
      if (!open.some((c) => c.value === value)) value = open[0]?.value;
    }
    if (field.type === "variables" && Array.isArray(value)) {
      const ids = variablesFor(field, live, schema).map((v) => v.id);
      value = value.filter((id) => ids.includes(id as string));
    }
    if (value !== undefined) out[key] = live[key] = value;
  }
  return out;
}

const list = (n: number, m: number) => (m >= 120 ? `at least ${n}` : `${n} to ${m}`);

/** What is wrong with one setting, in words the user can act on. */
export function problemWith(field: Field, options: Options, schema: Schema): string | undefined {
  const value = options[field.key];
  const name = field.label.replace(/\?$/, "");
  const choose = `Choose “${name}”`;
  const empty = value == null || (typeof value === "object" && !Object.keys(value).length);
  if (field.optional && empty) return;
  switch (field.type) {
    case "number":
    case "integer": {
      if (value == null || value === "") return `Enter “${name}”`;
      if (typeof value !== "number" || !Number.isFinite(value)) return `Enter a number for “${name}”`;
      const k = factorOf(field);
      const show = (n: number) => String(Number((n * k).toPrecision(12)));
      if ((field.min != null && value < field.min) || (field.max != null && value > field.max))
        return field.max == null
          ? `“${name}” must be at least ${show(field.min!)}`
          : `“${name}” must be from ${show(field.min!)} to ${show(field.max)}`;
      if (field.type === "integer" && !Number.isInteger(value)) return `“${name}” must be a whole number`;
      if (field.step && (value - (field.min ?? 0)) % field.step) return `“${name}” must be an odd number`;
      return;
    }
    case "columns": {
      const ids = (value ?? []) as string[];
      const known = groupsOf(schema).map((g) => g.id);
      const gap = Array.from({ length: field.count! }, (_, i) => i).find((i) => !known.includes(ids[i]));
      if (gap != null) return `Choose “${field.labels?.[gap] ?? name}”`;
      if (new Set(ids).size !== ids.length) return "Choose two different columns";
      return;
    }
    case "column":
      return activeGroups(schema, options).some((g) => g.id === value) ? undefined : choose;
    case "columnIndex": {
      if (typeof value !== "number" || !groupsOf(schema)[value]) return choose;
      if (field.key === "patientColumn" && value === options.controlColumn)
        return "Choose different columns for controls and patients";
      return;
    }
    case "row":
      return typeof value === "number" && value >= 1 ? undefined : choose;
    case "variable": {
      if (!variablesFor(field, options, schema).some((v) => v.id === value)) return choose;
      if (field.key === "event" && value === options.time) return "Time and event must be different variables";
      return;
    }
    case "variables": {
      const n = ((value ?? []) as string[]).length;
      if (n < field.minCount! || n > field.maxCount!)
        return `Choose ${list(field.minCount!, field.maxCount!)} under “${name}”`;
      return;
    }
    case "dataSets": {
      const ids = (value ?? []) as string[];
      const known = groupsOf(schema).map((g) => g.id);
      if (ids.some((id) => !known.includes(id))) return "Choose the data sets again, because the table changed";
      return ids.length < field.minCount! ? `Tick at least ${field.minCount} under “${name}”` : undefined;
    }
    case "pairs": {
      const pairs = (value ?? []) as string[][];
      if (!pairs.length) return "Add at least one pair to compare";
      const known = activeGroups(schema, options).map((g) => g.id);
      if (pairs.some((p) => p.length !== 2 || p[0] === p[1] || p.some((id) => !known.includes(id))))
        return "Each pair needs two different groups";
      if (new Set(pairs.map((p) => [...p].sort().join())).size !== pairs.length)
        return "The same pair is listed twice";
      return;
    }
    case "text":
      return typeof value === "string" && value.trim() ? undefined : `Enter “${name}”`;
    case "list":
      return Array.isArray(value) && value.length ? undefined : choose;
    case "bool":
      return typeof value === "boolean" ? undefined : choose;
    default:
      return value == null || value === "" ? choose : undefined;
  }
}

export const visibleFields = (operation: string, options: Options) =>
  fieldsOf(operation).filter((f) => applies(f.when, options));

export function problemsIn(operation: string, options: Options, schema: Schema) {
  const out: Record<string, string> = {};
  for (const field of visibleFields(operation, options)) {
    const problem = problemWith(field, options, schema);
    if (problem) out[field.key] = problem;
  }
  return out;
}
