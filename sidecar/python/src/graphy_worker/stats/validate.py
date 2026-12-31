"""Checks an analysis's settings against options.json before anything is computed.

Every setting that applies must be present and valid. Nothing falls back to a hidden default.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa

from ..errors import InvalidInputError

SPEC: dict[str, list[dict[str, Any]]] = json.loads(Path(__file__).with_name("options.json").read_text("utf-8"))


def applies(when: dict[str, Any] | None, options: dict[str, Any]) -> bool:
    """`{"key": [allowed]}` must all hold; `{"not": {"key": [values]}}` must not."""
    for key, allowed in (when or {}).items():
        if key == "not":
            if any(options.get(k) in values for k, values in allowed.items()):
                return False
        elif options.get(key) not in allowed:
            return False
    return True


def defaults(operation: str) -> dict[str, Any]:
    """Explicit starting values for every setting that has one and applies."""
    out: dict[str, Any] = {}
    for field in SPEC[operation]:
        if "default" not in field or field.get("optional") or not applies(field.get("when"), out):
            continue
        value = field["default"]
        if field["type"] == "choice":
            open_ = [c["value"] for c in field["choices"] if applies(c.get("when"), out)]
            value = value if value in open_ else open_[0]
        out[field["key"]] = value
    return out


def _fail(field: dict[str, Any], problem: str) -> None:
    raise InvalidInputError(f"{field['label']}: {problem}", {"field": field["key"]})


def _check(field: dict[str, Any], value: Any, options: dict[str, Any]) -> None:
    kind = field["type"]
    if kind == "choice":
        choice = next((c for c in field["choices"] if c["value"] == value), None) if isinstance(value, str) else None
        if choice is None:
            _fail(field, "choose one of the listed options.")
        if not applies(choice.get("when"), options):
            _fail(field, f"“{choice['label']}” does not work with the other settings.")
    elif kind == "bool":
        if not isinstance(value, bool):
            _fail(field, "turn it on or off.")
    elif kind in ("number", "integer"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            _fail(field, "enter a number.")
        if kind == "integer" and value != int(value):
            _fail(field, "enter a whole number.")
        low, high = field.get("min"), field.get("max")
        if (low is not None and value < low) or (high is not None and value > high):
            scale = 100 if field.get("percent") else field.get("scale", 1)
            _fail(field, f"enter a value from {low * scale:g} to {high * scale:g}.")
        if "step" in field and (value - (low or 0)) % field["step"]:
            _fail(field, "enter an odd number.")
    elif kind in ("column", "variable", "equation", "text"):
        if not isinstance(value, str) or not value.strip():
            _fail(field, "enter or choose a value.")
    elif kind in ("columnIndex", "row"):
        if isinstance(value, bool) or not isinstance(value, int) or value < (1 if kind == "row" else 0):
            _fail(field, "choose one.")
    elif kind == "columns":
        if not isinstance(value, list) or len(value) != field["count"] or not all(isinstance(v, str) and v for v in value):
            _fail(field, f"choose {field['count']} columns.")
        if len(set(value)) != len(value):
            _fail(field, "choose different columns.")
    elif kind in ("variables", "dataSets"):
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            _fail(field, "choose at least one.")
        if len(set(value)) != len(value) or not field["minCount"] <= len(value) <= field["maxCount"]:
            _fail(field, f"choose {field['minCount']} to {field['maxCount']}, each once.")
    elif kind == "pairs":
        if not isinstance(value, list) or not value:
            _fail(field, "choose at least one pair.")
        for pair in value:
            if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) for v in pair) or pair[0] == pair[1]:
                _fail(field, "each pair needs two different groups.")
    elif kind == "list":
        if not isinstance(value, list) or not value:
            _fail(field, "add at least one entry.")
    elif kind in ("object", "references"):
        if not isinstance(value, dict):
            _fail(field, "these settings are not valid.")


def validate(operation: str, options: dict[str, Any]) -> dict[str, Any]:
    """Return only the settings that apply, or raise naming the first one that is missing or invalid."""
    fields = SPEC[operation]
    known = {f["key"] for f in fields}
    unknown = sorted(set(options) - known)
    if unknown:
        raise InvalidInputError(f"Unknown setting “{unknown[0]}”.", {"field": unknown[0]})
    # `live` loses each setting that does not apply, so leftovers cannot switch others on.
    live = dict(options)
    clean: dict[str, Any] = {}
    for field in fields:
        key = field["key"]
        if not applies(field.get("when"), live):
            live.pop(key, None)
            continue
        value = live.get(key)
        if value is None or value == "" or (field.get("optional") and value in ([], {})):
            if field.get("optional"):
                live.pop(key, None)
                continue
            raise InvalidInputError(
                f"“{field['label']}” is not set. Open the analysis settings and choose it.",
                {"field": key, "reason": "missingSetting"},
            )
        _check(field, value, live)
        clean[key] = int(value) if field["type"] == "integer" else value
    return clean


def choose_data_sets(inputs: dict[str, tuple[dict[str, Any], Any]], ids: list[str]) -> dict[str, tuple[dict[str, Any], Any]]:
    """Keep only the named columns, groups or Y data sets, in the order given."""
    out = {}
    for slot, (descriptor, table) in inputs.items():
        kind = descriptor["role"].split(".")[0]
        key = "columns" if kind == "column" else "series" if kind in ("xy", "survival") else "groups"
        entries = descriptor[key]
        names = [e if isinstance(e, str) else e["id"] for e in entries]
        missing = [i for i in ids if i not in names]
        if missing:
            raise InvalidInputError(
                "A chosen data set is no longer in this table. Open the settings and choose again.", {"field": "dataSets"}
            )
        picked = [names.index(i) for i in ids]
        descriptor = {**descriptor, key: [entries[i] for i in picked]}
        if descriptor.get("titles"):
            descriptor["titles"] = [descriptor["titles"][i] for i in picked]
        letters = {"column": ("v", "excluded"), "xy": ("y",), "survival": ("y",)}.get(kind, ("g",))
        fields, names_out = [], []
        for name in table.column_names:
            if not any(re.fullmatch(rf"{letter}\d+(_.*)?", name) for letter in letters):
                fields.append(table[name])
                names_out.append(name)
        for new, old in enumerate(picked):
            for name in table.column_names:
                match = next((m for letter in letters if (m := re.fullmatch(rf"({letter}){old}(_.*)?", name))), None)
                if match:
                    fields.append(table[name])
                    names_out.append(f"{match[1]}{new}{match[2] or ''}")
        out[slot] = (descriptor, type(table).from_arrays(fields, names=names_out))
    return out


def as_columns(descriptor: dict[str, Any], table: Any, operation: str, options: dict[str, Any]) -> tuple[dict[str, Any], Any]:
    """One column for each data set of an XY or Grouped table, the way Prism does it.

    A single row supplies its replicates as the values. Several rows supply the average of
    each row's replicates. A single row of mean, SD or SEM, and N supplies those statistics.
    """
    letter, key = ("y", "series") if descriptor["role"] == "xy.v1" else ("g", "groups")
    entries = descriptor[key]
    layouts = {e.get("layout") or "replicates" for e in entries}
    if "meanUpperLower" in layouts:
        raise InvalidInputError("This table has error values but no N, so this test cannot use it.")

    def cells(i: int, width: int) -> np.ndarray:
        return np.column_stack(
            [
                np.where(
                    table[f"{letter}{i}_r{j}_excluded"].to_numpy(zero_copy_only=False),
                    np.nan,
                    table[f"{letter}{i}_r{j}"].to_numpy(zero_copy_only=False).astype(float),
                )
                for j in range(width)
            ]
        )

    summary = bool(layouts & {"meanSdN", "meanSemN"})
    grids = [cells(i, 3 if summary else int(e.get("replicates", 1))) for i, e in enumerate(entries)]
    if letter == "y":
        off = table["xExcluded"].to_numpy(zero_copy_only=False)
        for g in grids:
            g[off] = np.nan
    used = np.any([~np.isnan(g).all(axis=1) for g in grids], axis=0)
    if summary:
        separate = (operation == "column.ttest" and options["testType"] in ("unpaired", "welch")) or (
            operation == "column.one_way_anova" and options["model"] in ("ordinary", "welch", "brownForsythe")
        )
        if not separate or used.sum() != 1:
            raise InvalidInputError(
                "This table holds means with SD or SEM. Only unpaired tests can use them, and only from a single row."
            )
        columns = []
        for e, g in zip(entries, grids):
            mean, spread, n = g[used][0]
            if not np.isfinite([mean, spread, n]).all() or n < 1 or n > 100_000 or n != round(n) or spread < 0:
                raise InvalidInputError(f"{e['title']} needs a mean, an SD or SEM of zero or more, and a whole N.")
            n = int(n)
            sd = spread * math.sqrt(n) if e["layout"] == "meanSemN" else spread
            steps = np.arange(n) - (n - 1) / 2
            columns.append(mean + (sd * steps / steps.std(ddof=1) if n > 1 else steps))
    elif used.sum() <= 1:
        columns = [g[used].ravel() for g in grids]
    else:
        seen = [~np.isnan(g) for g in grids]
        columns = [
            np.divide(np.where(s, g, 0.0).sum(1), s.sum(1), out=np.full(len(g), np.nan), where=s.any(1))
            for g, s in zip(grids, seen)
        ]
    rows = max((len(c) for c in columns), default=0)
    names = table["rowId"].to_pylist() if rows == table.num_rows and used.sum() > 1 else [f"r{i + 1}" for i in range(rows)]
    fields: dict[str, Any] = {"rowId": names}
    for i, column in enumerate(columns):
        padded = [None if np.isnan(v) else float(v) for v in column] + [None] * (rows - len(column))
        fields[f"v{i}"] = pa.array(padded, pa.float64())
        fields[f"excluded{i}"] = [False] * rows
    return (
        {
            "id": descriptor.get("id", "a1"),
            "role": "column.v1",
            "rows": rows,
            "columns": [e["id"] for e in entries],
            "titles": [e["title"] for e in entries],
        },
        pa.table(fields),
    )


def as_grouped(descriptor: dict[str, Any], table: Any) -> tuple[dict[str, Any], Any]:
    """An XY or Column table read as rows by data sets, for two-way ANOVA."""
    n = table.num_rows
    fields: dict[str, Any] = {"rowId": table["rowId"]}
    if descriptor["role"] == "xy.v1":
        x = table["x"].to_pylist()
        fields["rowLabel"] = ["" if v is None else f"{v:g}" if isinstance(v, (int, float)) else str(v) for v in x]
        off = table["xExcluded"].to_pylist()
        entries = descriptor["series"]
        for name in table.column_names:
            if re.fullmatch(r"y\d+_r\d+", name):
                fields["g" + name[1:]] = table[name]
                gone = table[name + "_excluded"].to_pylist()
                fields[f"g{name[1:]}_excluded"] = [a or b for a, b in zip(gone, off)]
    else:
        fields["rowLabel"] = [""] * n
        entries = [
            dict(id=i, title=t, replicates=1) for i, t in zip(descriptor["columns"], descriptor["titles"])
        ]
        for i in range(len(entries)):
            fields[f"g{i}_r0"], fields[f"g{i}_r0_excluded"] = table[f"v{i}"], table[f"excluded{i}"]
    return (
        {**descriptor, "role": "grouped.v1", "rowFactor": dict(id="row", title="Row"), "groups": entries},
        pa.table(fields),
    )


def prepare(operation: str, options: dict[str, Any], inputs: dict[str, tuple[dict[str, Any], Any]]):
    """Checked settings and inputs, ready to compute."""
    options = validate(operation, options)
    chosen = options.pop("dataSets", None)
    if chosen is None and operation == "grouped.screen":
        chosen = options.pop("columns")
    if operation.startswith("column."):
        inputs = {
            slot: as_columns(d, t, operation, options) if d["role"] in ("xy.v1", "grouped.v1") else (d, t)
            for slot, (d, t) in inputs.items()
        }
    if operation == "grouped.two_way_anova":
        inputs = {
            slot: as_grouped(d, t) if d["role"] in ("xy.v1", "column.v1") else (d, t) for slot, (d, t) in inputs.items()
        }
    if chosen is not None:
        inputs = choose_data_sets(inputs, chosen)
    check_values(inputs)
    return options, inputs


LIMIT = 1e60


def check_values(inputs: dict[str, tuple[dict[str, Any], Any]]) -> None:
    """Refuse magnitudes whose squares overflow or vanish, where every result would be wrong."""
    for descriptor, table in inputs.values():
        for name in table.column_names:
            column = table[name]
            if str(column.type) != "double":
                continue
            values = np.abs(column.drop_null().to_numpy())
            values = values[np.isfinite(values) & (values > 0)]
            if values.size and (values.max() > LIMIT or values.max() < 1 / LIMIT):
                raise InvalidInputError(
                    f"Some values are too {'large' if values.max() > LIMIT else 'small'} to analyse reliably. "
                    "Change the units so they lie between 1e-60 and 1e60.",
                    {"reason": "magnitude"},
                )
