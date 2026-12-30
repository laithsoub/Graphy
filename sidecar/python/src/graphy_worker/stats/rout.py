"""Outlier identification via Motulsky & Brown (2006) ROUT method and Grubbs' test (column.rout v1)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import optimize, stats as sp_stats

from ..errors import InvalidInputError
from ..protocol import encode_result_table_arrow, sanitize_float
from .common import AnalysisContext, clean_scalars, extract_column_table, make_table

# 68.2689492137% = erf(1/sqrt(2)), the 1-sigma quantile of |Z| for standard normal.
_P6827 = 100.0 * math.erf(1.0 / math.sqrt(2.0))


def _rout_column(vals: np.ndarray, q_percent: float) -> dict[str, Any]:
    """Motulsky & Brown (2006) ROUT outlier detection for a 1-parameter constant column model.

    Reference: Motulsky HJ & Brown RE (2006), BMC Bioinformatics 7:123.
    """
    n = int(vals.size)
    k = 1
    df = n - k
    median = float(np.median(vals))
    init_scale = float(np.percentile(np.abs(vals - median), _P6827))

    if init_scale == 0.0:
        # More than 68.27% of observations are identical -> robust scale is 0; any non-median value
        # could be checked via MAD/IQR fallback, or flag zero scale cleanly.
        m_hat = median
        rsdr = 0.0
        residuals = vals - m_hat
        outlier_mask = np.zeros(n, dtype=bool)
        if np.any(residuals != 0.0):
            # When >68.27% values are identical, exact RSDR is 0; any deviation has infinite t.
            max_check = int(math.floor(0.30 * n))
            order_desc = np.argsort(-np.abs(residuals))
            for rank_idx in range(min(max_check, n)):
                if residuals[order_desc[rank_idx]] != 0.0:
                    outlier_mask[order_desc[rank_idx]] = True
        return {
            "robustMean": m_hat,
            "rsdr": rsdr,
            "outlierMask": outlier_mask,
            "details": [
                {
                    "index": int(i),
                    "residual": float(residuals[i]),
                    "tRatio": None,
                    "pValue": 0.0,
                    "threshold": (q_percent / 100.0) / n,
                }
                for i in np.where(outlier_mask)[0]
            ],
        }

    # Iteratively refine robust Lorentzian/Cauchy center M and scale s (Motulsky & Brown 2006).
    m_hat = median
    scale = init_scale
    for _ in range(5):
        def _lorentzian(m: float) -> float:
            r = (vals - m) / scale
            return float(np.sum(np.log1p(r * r)))

        res = optimize.minimize_scalar(
            _lorentzian,
            bracket=(m_hat - 2.0 * scale, m_hat, m_hat + 2.0 * scale),
            method="brent",
            tol=1e-12,
        )
        m_new = float(res.x)
        new_scale = float(np.percentile(np.abs(vals - m_new), _P6827))
        if new_scale <= 0.0:
            break
        converged = abs(m_new - m_hat) <= 1e-12 * max(1.0, abs(m_hat)) and abs(new_scale - scale) <= 1e-12 * scale
        m_hat = m_new
        scale = new_scale
        if converged:
            break

    residuals = vals - m_hat
    abs_res = np.abs(residuals)
    p68 = float(np.percentile(abs_res, _P6827))
    # Degrees-of-freedom correction per Motulsky & Brown (2006): RSDR = P68.27 * N / (N - K)
    rsdr = p68 * (n / float(df))

    # Inspect at most the top 30% largest residuals via Benjamini-Hochberg FDR step-up.
    max_candidates = int(math.floor(0.30 * n))
    outlier_mask = np.zeros(n, dtype=bool)
    details: list[dict[str, Any]] = []

    if max_candidates >= 1 and rsdr > 0.0:
        # Sort indices by descending |residual| (rank 1 = largest |residual|)
        order_desc = np.argsort(-abs_res, kind="mergesort")
        q_frac = q_percent / 100.0

        # Compute two-tailed p-values for top 30% candidates and find largest rank passing BH.
        cand_info: list[tuple[int, int, float, float, float]] = []
        last_passing_rank = 0
        for rank in range(1, max_candidates + 1):
            idx = int(order_desc[rank - 1])
            t_ratio = float(abs_res[idx] / rsdr)
            p_val = float(2.0 * sp_stats.t.sf(t_ratio, df))
            threshold = q_frac * (rank / float(n))
            cand_info.append((rank, idx, t_ratio, p_val, threshold))
            if p_val <= threshold:
                last_passing_rank = rank

        for rank, idx, t_ratio, p_val, threshold in cand_info[:last_passing_rank]:
            outlier_mask[idx] = True
            details.append(
                {
                    "index": idx,
                    "residual": float(residuals[idx]),
                    "tRatio": t_ratio,
                    "pValue": p_val,
                    "threshold": threshold,
                }
            )

    return {
        "robustMean": m_hat,
        "rsdr": rsdr,
        "outlierMask": outlier_mask,
        "details": details,
    }


def _grubbs_column(vals: np.ndarray, alpha: float) -> dict[str, Any]:
    """Two-sided Grubbs' test (ESD) for a single most extreme outlier."""
    n = int(vals.size)
    mean = float(np.mean(vals))
    sd = float(np.std(vals, ddof=1))
    outlier_mask = np.zeros(n, dtype=bool)
    details: list[dict[str, Any]] = []
    if n >= 3 and sd > 0.0:
        abs_dev = np.abs(vals - mean)
        idx = int(np.argmax(abs_dev))
        z = float(abs_dev[idx] / sd)
        t_crit = float(sp_stats.t.ppf(1.0 - alpha / (2.0 * n), df=n - 2))
        g_crit = ((n - 1.0) / math.sqrt(n)) * math.sqrt((t_crit * t_crit) / (n - 2.0 + t_crit * t_crit))
        # Exact two-sided p-value inversion
        denom = (n - 1.0) ** 2 / n - z * z
        if denom <= 0.0:
            p_val = 0.0
        else:
            t_obs = math.sqrt((n - 2.0) * (z * z) / denom)
            p_val = min(1.0, float(2.0 * n * sp_stats.t.sf(t_obs, df=n - 2)))
        if z > g_crit:
            outlier_mask[idx] = True
            details.append(
                {
                    "index": idx,
                    "residual": float(vals[idx] - mean),
                    "tRatio": z,
                    "pValue": p_val,
                    "threshold": alpha,
                }
            )
    return {
        "robustMean": mean,
        "rsdr": sd,
        "outlierMask": outlier_mask,
        "details": details,
    }


def run_column_rout(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    _, columns = extract_column_table(descriptor, table)

    method = str(options.get("method", "rout"))
    if method not in ("rout", "grubbs"):
        raise InvalidInputError("options.method must be 'rout' or 'grubbs'.")
    q_percent = float(options.get("qPercent", 1.0))
    if not (0.001 <= q_percent <= 20.0):
        raise InvalidInputError("qPercent must be between 0.001 and 20.")
    alpha = float(options.get("alpha", 0.05))
    if not (0.0001 <= alpha <= 0.5):
        raise InvalidInputError("alpha must be between 0.0001 and 0.5.")

    if all(c.values.size == 0 for c in columns):
        raise InvalidInputError("No included observations remain in any column.", {"reason": "emptySample"})

    scalars: dict[str, Any] = {}
    summary_rows: list[list[Any]] = []
    outlier_rows: list[list[Any]] = []
    cleaned_rows: list[list[Any]] = []

    for idx, col in enumerate(columns):
        ctx.check_cancelled()
        vals = col.values
        n = int(vals.size)
        if n < 3:
            ctx.warn(
                "insufficientN",
                f"Outlier identification requires at least 3 included observations in {col.title}.",
                column=col.id,
            )
            scalars[col.id] = clean_scalars(
                {
                    "method": method,
                    "n": n,
                    "outliersFound": 0,
                    "cleanedN": n,
                    "robustMean": sanitize_float(float(np.mean(vals))) if n > 0 else None,
                    "rsdr": None,
                    "outlierRowIds": [],
                }
            )
            summary_rows.append([col.title, n, 0, n, sanitize_float(float(np.mean(vals))) if n > 0 else None, None])
            for rid, val in zip(col.included_row_ids, vals):
                cleaned_rows.append([col.title, rid, float(val)])
            continue

        res = _rout_column(vals, q_percent) if method == "rout" else _grubbs_column(vals, alpha)
        mask: np.ndarray = res["outlierMask"]
        outlier_rids = [col.included_row_ids[d["index"]] for d in res["details"]]
        cleaned_vals = vals[~mask]

        scalars[col.id] = clean_scalars(
            {
                "method": method,
                "qPercent": q_percent if method == "rout" else None,
                "alpha": alpha if method == "grubbs" else None,
                "n": n,
                "outliersFound": int(np.sum(mask)),
                "cleanedN": int(cleaned_vals.size),
                "robustMean": res["robustMean"],
                "rsdr": res["rsdr"],
                "cleanedMean": float(np.mean(cleaned_vals)) if cleaned_vals.size > 0 else None,
                "cleanedSd": float(np.std(cleaned_vals, ddof=1)) if cleaned_vals.size >= 2 else None,
                "outlierRowIds": outlier_rids,
            }
        )
        summary_rows.append(
            [
                col.title,
                n,
                int(np.sum(mask)),
                int(cleaned_vals.size),
                res["robustMean"],
                res["rsdr"],
            ]
        )
        for d in res["details"]:
            i = d["index"]
            outlier_rows.append(
                [
                    col.title,
                    col.included_row_ids[i],
                    float(vals[i]),
                    d["residual"],
                    d["tRatio"],
                    d["pValue"],
                    d["threshold"],
                ]
            )
        for i, (rid, val) in enumerate(zip(col.included_row_ids, vals)):
            if not mask[i]:
                cleaned_rows.append([col.title, rid, float(val)])
        ctx.report_progress((idx + 1) / len(columns))

    summary_table = make_table(
        "rout_summary",
        f"Outlier identification ({'ROUT Q=' + str(q_percent) + '%' if method == 'rout' else 'Grubbs α=' + str(alpha)})",
        [
            ("column", "Group", "string"),
            ("n", "Included N", "int64"),
            ("outliersFound", "Outliers found", "int64"),
            ("cleanedN", "Cleaned N", "int64"),
            ("robustMean", "Robust center", "float64"),
            ("rsdr", "RSDR / SD", "float64"),
        ],
        summary_rows,
    )
    outliers_table = make_table(
        "detected_outliers",
        "Detected outliers",
        [
            ("column", "Group", "string"),
            ("rowId", "Row ID", "string"),
            ("value", "Value", "float64"),
            ("residual", "Residual", "float64"),
            ("tRatio", "t / Z ratio", "float64"),
            ("pValue", "P value", "float64"),
            ("threshold", "Threshold", "float64"),
        ],
        outlier_rows,
    )

    cleaned_cols = [
        {"key": "column", "title": "Group", "type": "string"},
        {"key": "rowId", "title": "Row ID", "type": "string"},
        {"key": "value", "title": "Cleaned value", "type": "float64"},
    ]
    # Transfer large cleaned datasets via Arrow IPC attachment (`result_table.v1`).
    if len(cleaned_rows) > 200:
        att_desc, ipc_bytes = encode_result_table_arrow(
            "cleaned_att",
            "cleaned",
            "cleaned_data",
            "Cleaned observations",
            cleaned_cols,
            cleaned_rows,
        )
        ctx.attachments.append((att_desc, ipc_bytes))
        cleaned_tab: dict[str, Any] = {
            "id": "cleaned",
            "title": "Cleaned data",
            "scalars": {},
            "tables": [],
            "attachment": "cleaned_att",
        }
    else:
        cleaned_tab = {
            "id": "cleaned",
            "title": "Cleaned data",
            "scalars": {},
            "tables": [
                make_table(
                    "cleaned_data",
                    "Cleaned observations",
                    [(c["key"], c["title"], c["type"]) for c in cleaned_cols],
                    cleaned_rows,
                )
            ],
        }

    return [
        {"id": "summary", "title": "Outlier summary", "scalars": scalars, "tables": [summary_table]},
        {"id": "outliers", "title": "Detected outliers", "scalars": {}, "tables": [outliers_table]},
        cleaned_tab,
    ]
