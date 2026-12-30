"""Descriptive statistics for Column tables (column.describe v1)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import stats as sp_stats

from ..errors import InvalidInputError
from ..protocol import sanitize_float
from .common import AnalysisContext, clean_scalars, extract_column_table, make_table


def run_column_describe(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    _, columns = extract_column_table(descriptor, table)

    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError(
            "confidenceLevel must be between 0.5 and 0.9999.",
            {"option": "confidenceLevel"},
        )
    quartile_method = str(options.get("quartileMethod", "weibull"))
    if quartile_method not in ("weibull", "linear", "midpoint", "lower", "higher"):
        raise InvalidInputError(
            f"Unsupported quartileMethod '{quartile_method}'.",
            {"option": "quartileMethod"},
        )
    require_all_non_empty = bool(options.get("requireAllNonEmpty", False))
    requested_stats = options.get("statistics")
    if requested_stats is not None:
        if not isinstance(requested_stats, list) or not all(isinstance(s, str) for s in requested_stats):
            raise InvalidInputError("options.statistics must be a list of statistic keys.")
        selected_keys = set(requested_stats)
    else:
        selected_keys = None

    non_empty_count = sum(1 for col in columns if len(col.values) > 0)
    if non_empty_count == 0:
        first = columns[0]
        raise InvalidInputError(
            f"No included observations remain in {first.title}.",
            {"slot": "sample", "column": first.id, "reason": "emptySample"},
        )

    scalars: dict[str, dict[str, Any]] = {}
    summary_rows: list[list[Any]] = []
    alpha = 1.0 - confidence

    total = len(columns)
    for idx, col in enumerate(columns):
        ctx.check_cancelled()
        vals = col.values
        n = int(vals.size)

        if n == 0:
            if require_all_non_empty:
                raise InvalidInputError(
                    f"No included observations remain in {col.title}.",
                    {"slot": "sample", "column": col.id, "reason": "emptySample"},
                )
            ctx.warn(
                "emptySample",
                f"No included observations remain in {col.title}.",
                column=col.id,
            )
            full_stats: dict[str, Any] = {
                "n": 0,
                "excluded": col.n_excluded,
                "missing": col.n_missing,
                "min": None,
                "q25": None,
                "median": None,
                "q75": None,
                "max": None,
                "range": None,
                "iqr": None,
                "sum": None,
                "mean": None,
                "sd": None,
                "sem": None,
                "ciLower": None,
                "ciUpper": None,
                "cv": None,
                "geometricMean": None,
                "geometricSdFactor": None,
                "skewness": None,
                "kurtosis": None,
            }
        else:
            sorted_v = np.sort(vals)
            v_min = float(sorted_v[0])
            v_max = float(sorted_v[-1])
            q25, med, q75 = (
                float(x)
                for x in np.percentile(sorted_v, [25.0, 50.0, 75.0], method=quartile_method)
            )
            v_sum = float(np.sum(vals))
            mean = float(np.mean(vals))

            if n >= 2:
                sd = float(np.std(vals, ddof=1))
                sem = sd / math.sqrt(n)
                t_crit = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df=n - 1))
                ci_low = mean - t_crit * sem
                ci_high = mean + t_crit * sem
                if mean != 0.0:
                    cv = 100.0 * sd / abs(mean)
                else:
                    cv = None
                    ctx.warn(
                        "undefinedCv",
                        f"Coefficient of variation is undefined for {col.title} because mean is 0.",
                        column=col.id,
                        field_name="cv",
                    )
            else:
                sd = sem = ci_low = ci_high = cv = None
                ctx.warn(
                    "insufficientN",
                    f"Standard deviation and confidence interval require at least 2 observations in {col.title}.",
                    column=col.id,
                    field_name="sd",
                )

            if np.all(vals > 0.0):
                log_v = np.log(vals)
                geom_mean = float(math.exp(float(np.mean(log_v))))
                geom_sd = float(math.exp(float(np.std(log_v, ddof=1)))) if n >= 2 else None
            else:
                geom_mean = None
                geom_sd = None
                ctx.warn(
                    "nonPositiveGeometric",
                    f"Geometric mean is undefined for {col.title} because it contains zero or negative values.",
                    column=col.id,
                    field_name="geometricMean",
                )

            if n >= 3 and sd is not None and sd > 0.0:
                skew = sanitize_float(float(sp_stats.skew(vals, bias=False)))
            else:
                skew = None
            if n >= 4 and sd is not None and sd > 0.0:
                kurt = sanitize_float(float(sp_stats.kurtosis(vals, fisher=True, bias=False)))
            else:
                kurt = None

            full_stats = {
                "n": n,
                "excluded": col.n_excluded,
                "missing": col.n_missing,
                "min": sanitize_float(v_min),
                "q25": sanitize_float(q25),
                "median": sanitize_float(med),
                "q75": sanitize_float(q75),
                "max": sanitize_float(v_max),
                "range": sanitize_float(v_max - v_min),
                "iqr": sanitize_float(q75 - q25),
                "sum": sanitize_float(v_sum),
                "mean": sanitize_float(mean),
                "sd": sanitize_float(sd),
                "sem": sanitize_float(sem),
                "ciLower": sanitize_float(ci_low),
                "ciUpper": sanitize_float(ci_high),
                "cv": sanitize_float(cv),
                "geometricMean": sanitize_float(geom_mean),
                "geometricSdFactor": sanitize_float(geom_sd),
                "skewness": skew,
                "kurtosis": kurt,
            }

        if selected_keys is not None:
            col_scalars = {k: full_stats[k] for k in full_stats if k in selected_keys}
        else:
            col_scalars = full_stats

        scalars[col.id] = clean_scalars(col_scalars)
        summary_rows.append(
            [
                col.title,
                full_stats["n"],
                full_stats["excluded"],
                full_stats["missing"],
                full_stats["mean"],
                full_stats["sd"],
                full_stats["sem"],
                full_stats["ciLower"],
                full_stats["ciUpper"],
                full_stats["median"],
                full_stats["q25"],
                full_stats["q75"],
                full_stats["min"],
                full_stats["max"],
                full_stats["cv"],
                full_stats["geometricMean"],
            ]
        )
        ctx.report_progress((idx + 1) / max(1, total))

    ci_pct = int(round(confidence * 100))
    summary_table = make_table(
        "descriptive_summary",
        "Descriptive statistics",
        [
            ("column", "Group", "string"),
            ("n", "N", "int64"),
            ("excluded", "Excluded", "int64"),
            ("missing", "Missing", "int64"),
            ("mean", "Mean", "float64"),
            ("sd", "SD", "float64"),
            ("sem", "SEM", "float64"),
            ("ciLower", f"{ci_pct}% CI lower", "float64"),
            ("ciUpper", f"{ci_pct}% CI upper", "float64"),
            ("median", "Median", "float64"),
            ("q25", "25% percentile", "float64"),
            ("q75", "75% percentile", "float64"),
            ("min", "Minimum", "float64"),
            ("max", "Maximum", "float64"),
            ("cv", "CV (%)", "float64"),
            ("geometricMean", "Geometric mean", "float64"),
        ],
        summary_rows,
    )

    return [
        {
            "id": "summary",
            "title": "Summary",
            "scalars": scalars,
            "tables": [summary_table],
        }
    ]
