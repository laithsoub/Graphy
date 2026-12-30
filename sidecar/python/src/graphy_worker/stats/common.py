"""Shared helpers for extracting validated NumPy series from Arrow tables and formatting results."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from threading import Event
from typing import Any, Callable

import numpy as np
import pyarrow as pa

from ..errors import CancelledError, InvalidInputError
from ..protocol import encode_result_table_arrow, sanitize_float


@dataclass
class AnalysisContext:
    job_id: str
    cancel_event: Event
    report_progress: Callable[[float], None]
    warnings: list[dict[str, Any]] = field(default_factory=list)
    attachments: list[tuple[dict[str, Any], bytes]] = field(default_factory=list)
    seed: int | None = None

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise CancelledError()

    def warn(
        self,
        code: str,
        message: str,
        *,
        column: str | None = None,
        field_name: str | None = None,
    ) -> None:
        w: dict[str, Any] = {"code": code, "message": message}
        if column is not None:
            w["column"] = column
        if field_name is not None:
            w["field"] = field_name
        self.warnings.append(w)


@dataclass
class ColumnSeries:
    id: str
    title: str
    row_ids: list[str]
    values: np.ndarray  # float64 included observations
    included_row_ids: list[str]
    raw_values: list[float | None]
    excluded_flags: list[bool]
    n_missing: int
    n_excluded: int


def extract_column_table(
    descriptor: dict[str, Any],
    table: pa.Table,
) -> tuple[list[str], list[ColumnSeries]]:
    """Extract per-column included observations while keeping nulls and exclusions distinct."""
    if descriptor.get("role") != "column.v1":
        raise InvalidInputError(
            f"Expected a Column table (column.v1), received '{descriptor.get('role')}'."
        )
    row_ids: list[str] = table.column("rowId").to_pylist()
    col_ids: list[str] = list(descriptor["columns"])
    titles: list[str] = list(descriptor.get("titles") or col_ids)
    if len(titles) != len(col_ids):
        titles = col_ids

    result: list[ColumnSeries] = []
    for i, (cid, title) in enumerate(zip(col_ids, titles)):
        raw_vals = table.column(f"v{i}").to_pylist()
        ex_flags = table.column(f"excluded{i}").to_pylist()
        included: list[float] = []
        included_rids: list[str] = []
        n_missing = 0
        n_excluded = 0
        for rid, val, ex in zip(row_ids, raw_vals, ex_flags):
            if val is None or (isinstance(val, float) and not math.isfinite(val)):
                n_missing += 1
            elif ex:
                n_excluded += 1
            else:
                included.append(float(val))
                included_rids.append(rid)
        result.append(
            ColumnSeries(
                id=cid,
                title=title,
                row_ids=row_ids,
                values=np.asarray(included, dtype=np.float64),
                included_row_ids=included_rids,
                raw_values=[None if v is None else float(v) for v in raw_vals],
                excluded_flags=[bool(e) for e in ex_flags],
                n_missing=n_missing,
                n_excluded=n_excluded,
            )
        )
    return row_ids, result


def significance_stars(p: float | None) -> str:
    if p is None or not math.isfinite(p):
        return "ns"
    if p < 0.0001:
        return "****"
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return "ns"


def clean_scalars(obj: Any) -> Any:
    """Recursively replace non-finite floats with None so strict JSON serialization never fails."""
    if isinstance(obj, dict):
        return {str(k): clean_scalars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [clean_scalars(v) for v in obj]
    if isinstance(obj, bool) or obj is None or isinstance(obj, str):
        return obj
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        return sanitize_float(float(obj))
    return obj


def make_table(
    table_id: str,
    title: str,
    columns: list[tuple[str, str, str]],
    rows: list[list[Any]],
) -> dict[str, Any]:
    """Build a JSON ResultTable object matching crates/document::ResultTable."""
    col_defs = [{"key": k, "title": t, "type": tp} for k, t, tp in columns]
    cleaned_rows = []
    for row in rows:
        out_row = []
        for val, (_, _, tp) in zip(row, columns):
            if val is None:
                out_row.append(None)
            elif tp == "float64":
                out_row.append(sanitize_float(val))
            elif tp == "int64":
                out_row.append(int(val))
            elif tp == "boolean":
                out_row.append(bool(val))
            else:
                out_row.append(str(val))
        cleaned_rows.append(out_row)
    return {
        "id": table_id,
        "title": title,
        "columns": col_defs,
        "rows": cleaned_rows,
    }


def sample(inputs, role):
    if "sample" not in inputs or inputs["sample"][0].get("role") != role:
        raise InvalidInputError(f"Expected a {role} table.")
    return inputs["sample"]


def detail_tab(ctx, key, title, columns, rows, scalars=None):
    """Send long or text-heavy results outside the JSON control frame."""
    tab = {"id": key, "title": title, "scalars": scalars or {}, "tables": []}
    if (
        len(rows) > 256
        or sum(len(s) for row in rows for s in row if isinstance(s, str)) > 100000
    ):
        fields = [{"key": k, "title": t, "type": kind} for k, t, kind in columns]
        tab["attachment"] = key + "_att"
        ctx.attachments.append(
            encode_result_table_arrow(tab["attachment"], key, key, title, fields, rows)
        )
    else:
        tab["tables"].append(make_table(key, title, columns, rows))
    return tab
