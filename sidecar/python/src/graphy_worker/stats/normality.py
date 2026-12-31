"""Normality and lognormality test battery (column.normality v1)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import stats as sp_stats
from statsmodels.stats.diagnostic import normal_ad

from ..errors import InvalidInputError
from ..protocol import sanitize_float
from .exact import lilliefors_p
from .common import AnalysisContext, clean_scalars, extract_column_table, make_table


def _run_normality_battery(
    vals: np.ndarray,
    alpha: float,
    col_id: str,
    col_title: str,
    ctx: AnalysisContext,
    prefix: str = "",
) -> dict[str, Any]:
    n = int(vals.size)
    sd = float(np.std(vals, ddof=1)) if n >= 2 else 0.0

    # Shapiro-Wilk (requires n >= 3 and non-zero variance)
    if n >= 3 and sd > 0.0:
        if n > 5000:
            ctx.warn(
                "shapiroLargeN",
                f"Shapiro–Wilk p-value may be approximate for N > 5000 in {col_title}.",
                column=col_id,
            )
        sw_w, sw_p = sp_stats.shapiro(vals)
        sw_w, sw_p = sanitize_float(float(sw_w)), sanitize_float(float(sw_p))
        sw_pass = bool(sw_p >= alpha) if sw_p is not None else None
    else:
        sw_w = sw_p = sw_pass = None

    # D'Agostino-Pearson omnibus K^2 (requires n >= 8)
    if n >= 8 and sd > 0.0:
        k2, k2_p = sp_stats.normaltest(vals)
        k2, k2_p = sanitize_float(float(k2)), sanitize_float(float(k2_p))
        k2_pass = bool(k2_p >= alpha) if k2_p is not None else None
    else:
        k2 = k2_p = k2_pass = None
        if n < 8:
            ctx.warn(
                "dagostinoMinN",
                f"D'Agostino–Pearson test requires at least 8 values in {col_title} ({prefix or 'normal'}).",
                column=col_id,
            )

    # Anderson-Darling with Stephens adjustment (requires n >= 8)
    if n >= 8 and sd > 0.0:
        ad_star, ad_p = normal_ad(vals)
        ad_star, ad_p = sanitize_float(float(ad_star)), sanitize_float(float(ad_p))
        ad_pass = bool(ad_p >= alpha) if ad_p is not None else None
    else:
        ad_star = ad_p = ad_pass = None

    # Kolmogorov-Smirnov with Lilliefors correction (requires n >= 5)
    if n >= 5 and sd > 0.0:
        z = sp_stats.norm.cdf((np.sort(vals) - np.mean(vals)) / sd)
        steps = np.arange(n + 1) / n
        ks_d = float(max(np.max(steps[1:] - z), np.max(z - steps[:-1])))
        # The Dallal-Wilkinson formula holds only up to 0.10; larger values are reported as ">0.1".
        ks_p = min(0.1, lilliefors_p(ks_d, n))
        ks_pass = ks_p >= min(alpha, 0.1)
    else:
        ks_d = ks_p = ks_pass = None

    return {
        "n": n,
        "shapiroW": sw_w,
        "shapiroP": sw_p,
        "shapiroPassed": sw_pass,
        "dagostinoK2": k2,
        "dagostinoP": k2_p,
        "dagostinoPassed": k2_pass,
        "andersonDarlingA2Star": ad_star,
        "andersonDarlingP": ad_p,
        "andersonDarlingPassed": ad_pass,
        "lillieforsD": ks_d,
        "lillieforsP": ks_p,
        "lillieforsPassed": ks_pass,
    }


def _normal_vs_lognormal_aicc(vals: np.ndarray) -> dict[str, Any] | None:
    """Compare Gaussian vs lognormal fit using exact log-likelihood and AICc (Prism method)."""
    n = int(vals.size)
    if n < 5 or not np.all(vals > 0.0):
        return None
    mu_n = float(np.mean(vals))
    sigma_n = float(np.std(vals, ddof=0))
    log_v = np.log(vals)
    mu_l = float(np.mean(log_v))
    sigma_l = float(np.std(log_v, ddof=0))
    if sigma_n <= 0.0 or sigma_l <= 0.0:
        return None

    ll_normal = float(np.sum(sp_stats.norm.logpdf(vals, loc=mu_n, scale=sigma_n)))
    # Jacobian of y = exp(z) adds -sum(ln(y)) to log-density on original scale
    ll_lognormal = float(np.sum(sp_stats.norm.logpdf(log_v, loc=mu_l, scale=sigma_l)) - np.sum(log_v))
    k = 2
    corr = (2.0 * k * (k + 1.0)) / (n - k - 1.0)
    aicc_norm = -2.0 * ll_normal + 2.0 * k + corr
    aicc_log = -2.0 * ll_lognormal + 2.0 * k + corr
    delta = aicc_log - aicc_norm  # positive favors normal, negative favors lognormal
    # Akaike weight for normal: 1 / (1 + exp(-delta/2))
    prob_normal = 1.0 / (1.0 + math.exp(-max(-500.0, min(500.0, delta / 2.0))))
    return {
        "aiccNormal": sanitize_float(aicc_norm),
        "aiccLognormal": sanitize_float(aicc_log),
        "deltaAicc": sanitize_float(delta),
        "probNormal": sanitize_float(prob_normal),
        "probLognormal": sanitize_float(1.0 - prob_normal),
        "preferred": "normal" if delta >= 0.0 else "lognormal",
    }


def run_column_normality(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    _, columns = extract_column_table(descriptor, table)

    alpha = float(options.get("alpha", 0.05))
    if not (0.0001 <= alpha <= 0.5):
        raise InvalidInputError("alpha must be between 0.0001 and 0.5.")
    test_lognormal = bool(options.get("testLognormal", False))

    if all(c.values.size == 0 for c in columns):
        raise InvalidInputError("No included observations remain in any column.", {"reason": "emptySample"})

    scalars: dict[str, Any] = {}
    rows: list[list[Any]] = []
    log_rows: list[list[Any]] = []

    for idx, col in enumerate(columns):
        ctx.check_cancelled()
        vals = col.values
        if vals.size == 0:
            ctx.warn("emptySample", f"No included observations remain in {col.title}.", column=col.id)
            continue

        norm_res = _run_normality_battery(vals, alpha, col.id, col.title, ctx)
        entry: dict[str, Any] = {"normal": norm_res}
        ks = norm_res["lillieforsP"]

        rows.append(
            [
                col.title,
                norm_res["n"],
                norm_res["shapiroW"],
                norm_res["shapiroP"],
                norm_res["dagostinoK2"],
                norm_res["dagostinoP"],
                norm_res["andersonDarlingA2Star"],
                norm_res["andersonDarlingP"],
                norm_res["lillieforsD"],
                None if ks is None else ">0.1000" if ks >= 0.1 else f"{ks:.4g}",
            ]
        )

        if test_lognormal:
            if np.all(vals > 0.0):
                log_res = _run_normality_battery(np.log(vals), alpha, col.id, col.title, ctx, prefix="lognormal")
                comp = _normal_vs_lognormal_aicc(vals)
                entry["lognormal"] = log_res
                entry["comparison"] = comp
                log_rows.append(
                    [
                        col.title,
                        log_res["shapiroW"],
                        log_res["shapiroP"],
                        log_res["andersonDarlingA2Star"],
                        log_res["andersonDarlingP"],
                        comp["probNormal"] if comp else None,
                        comp["probLognormal"] if comp else None,
                        comp["preferred"] if comp else None,
                    ]
                )
            else:
                entry["lognormal"] = None
                entry["comparison"] = None
                ctx.warn(
                    "nonPositiveLognormal",
                    f"Lognormality test skipped for {col.title} because it contains zero or negative values.",
                    column=col.id,
                )

        scalars[col.id] = clean_scalars(entry)
        ctx.report_progress((idx + 1) / len(columns))

    tables = [
        make_table(
            "normality_tests",
            "Normality tests",
            [
                ("column", "Group", "string"),
                ("n", "N", "int64"),
                ("shapiroW", "Shapiro–Wilk W", "float64"),
                ("shapiroP", "Shapiro–Wilk P", "float64"),
                ("k2", "D'Agostino–Pearson K²", "float64"),
                ("k2P", "D'Agostino–Pearson P", "float64"),
                ("ad", "Anderson–Darling A²*", "float64"),
                ("adP", "Anderson–Darling P", "float64"),
                ("ks", "Kolmogorov–Smirnov D", "float64"),
                ("ksP", "Kolmogorov–Smirnov P", "string"),
            ],
            rows,
        )
    ]
    if test_lognormal and log_rows:
        tables.append(
            make_table(
                "lognormality_tests",
                "Lognormality & model comparison",
                [
                    ("column", "Group", "string"),
                    ("shapiroW", "Log Shapiro–Wilk W", "float64"),
                    ("shapiroP", "Log Shapiro–Wilk P", "float64"),
                    ("ad", "Log Anderson–Darling A²*", "float64"),
                    ("adP", "Log Anderson–Darling P", "float64"),
                    ("probNormal", "Prob. Normal (AICc)", "float64"),
                    ("probLognormal", "Prob. Lognormal (AICc)", "float64"),
                    ("preferred", "Preferred", "string"),
                ],
                log_rows,
            )
        )

    return [
        {
            "id": "summary",
            "title": "Normality tests",
            "scalars": scalars,
            "tables": tables,
        }
    ]
