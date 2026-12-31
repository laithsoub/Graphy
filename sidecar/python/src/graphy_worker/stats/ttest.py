"""t tests and nonparametric two-sample companions (column.ttest v1)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import stats as sp_stats

from ..errors import InvalidInputError, NumericalFailureError
from ..protocol import sanitize_float
from . import exact
from .common import (
    AnalysisContext,
    ColumnSeries,
    clean_scalars,
    extract_column_table,
    make_table,
    significance_stars,
)


def _select_columns(columns: list[ColumnSeries], requested: list[str] | None, count: int | None) -> list[ColumnSeries]:
    by_id = {c.id: c for c in columns}
    if requested is not None:
        if not isinstance(requested, list) or not all(isinstance(x, str) for x in requested):
            raise InvalidInputError("options.columns must be a list of column IDs.")
        chosen = []
        for cid in requested:
            if cid not in by_id:
                raise InvalidInputError(f"Unknown column '{cid}'.", {"column": cid})
            chosen.append(by_id[cid])
    else:
        if count is not None and len(columns) > count:
            raise InvalidInputError(f"This table has {len(columns)} columns. Choose the {count} to compare.", {"field": "columns"})
        chosen = list(columns)
    if count is not None and len(chosen) != count:
        raise InvalidInputError(f"This test requires exactly {count} columns (received {len(chosen)}).")
    return chosen


def _tail_to_scipy(tail: str) -> str:
    mapping = {"twoSided": "two-sided", "greater": "greater", "less": "less"}
    if tail not in mapping:
        raise InvalidInputError(f"Unsupported tail '{tail}'. Expected twoSided, greater, or less.")
    return mapping[tail]


def _t_pvalue(t_stat: float, df: float, tail: str) -> float:
    if tail == "twoSided":
        return float(2.0 * sp_stats.t.sf(abs(t_stat), df))
    if tail == "greater":
        return float(sp_stats.t.sf(t_stat, df))
    return float(sp_stats.t.cdf(t_stat, df))


def _signed_rank(nonzero: np.ndarray, alternative: str) -> tuple[float, float, str, float, float]:
    """Signed-rank sum W, P, how P was found, and the positive and negative rank sums."""
    ranks = sp_stats.rankdata(np.abs(nonzero))
    up, down = float(ranks[nonzero > 0].sum()), float(ranks[nonzero < 0].sum())
    if nonzero.size <= 500:
        _, p = exact.signed_rank_exact(nonzero, alternative)
        return up - down, p, "exact", up, down
    res = sp_stats.wilcoxon(nonzero, alternative=alternative, zero_method="wilcox", method="asymptotic", correction=True)
    return up - down, float(res.pvalue), "approximate", up, down


def _one_sample_wilcoxon(
    selected: list[ColumnSeries], options: dict[str, Any], tail: str, alpha: float, ctx: AnalysisContext
) -> list[dict[str, Any]]:
    target = float(options.get("hypotheticalMean", 0.0))
    if not math.isfinite(target):
        raise InvalidInputError("Enter the hypothetical median.", {"field": "hypotheticalMean"})
    scalars: dict[str, Any] = {}
    rows: list[list[Any]] = []
    for col in selected:
        ctx.check_cancelled()
        nonzero = col.values[col.values != target] - target
        if col.values.size < 2 or not nonzero.size:
            raise InvalidInputError(
                f"{col.title} needs at least 2 values, and some must differ from {target:g}.", {"column": col.id}
            )
        if nonzero.size < col.values.size:
            ctx.warn("zeroDifferences", f"{col.values.size - nonzero.size} value(s) equal to {target:g} were ignored in {col.title}.")
        w, p, method, up, down = _signed_rank(nonzero, _tail_to_scipy(tail))
        median = float(np.median(col.values))
        stars = significance_stars(p)
        scalars[col.id] = clean_scalars(
            {
                "testType": "oneSampleWilcoxon", "hypotheticalMedian": target, "n": int(col.values.size), "median": median,
                "difference": median - target, "statistic": w, "positiveRanks": up, "negativeRanks": down,
                "pValue": p, "method": method, "significant": bool(p < alpha), "stars": stars,
            }
        )
        rows.append([col.title, int(col.values.size), median, target, median - target, w, up, down, p, stars, method])
    ctx.report_progress(1.0)
    table = make_table(
        "one_sample_wilcoxon", "Wilcoxon signed-rank test",
        [
            ("column", "Group", "string"), ("n", "N", "int64"), ("median", "Actual median", "float64"),
            ("target", "Theoretical median", "float64"), ("diff", "Discrepancy", "float64"),
            ("w", "Sum of signed ranks (W)", "float64"), ("up", "Positive ranks", "float64"), ("down", "Negative ranks", "float64"),
            ("pValue", "P value", "float64"), ("stars", "Summary", "string"), ("method", "P value type", "string"),
        ],
        rows,
    )
    return [{"id": "summary", "title": "Test summary", "scalars": scalars, "tables": [table]}]


def run_column_ttest(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    row_ids, columns = extract_column_table(descriptor, table)

    test_type = str(options.get("testType", "unpaired"))
    tail = str(options.get("tail", "twoSided"))
    scipy_alt = _tail_to_scipy(tail)
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha = 1.0 - confidence
    req_cols = options.get("columns")

    if test_type == "oneSampleWilcoxon":
        return _one_sample_wilcoxon(_select_columns(columns, req_cols, None), options, tail, alpha, ctx)

    if test_type == "oneSample":
        mu0 = float(options.get("hypotheticalMean", 0.0))
        if not math.isfinite(mu0):
            raise InvalidInputError("hypotheticalMean must be finite.")
        selected = _select_columns(columns, req_cols, None)
        if not selected:
            raise InvalidInputError("Select at least one column for a one-sample t test.")

        scalars: dict[str, Any] = {}
        summary_rows: list[list[Any]] = []
        detail_rows: list[list[Any]] = []
        for idx, col in enumerate(selected):
            ctx.check_cancelled()
            v = col.values
            n = int(v.size)
            if n < 2:
                raise InvalidInputError(
                    f"One-sample t test requires at least 2 included values in {col.title}.",
                    {"column": col.id, "reason": "insufficientN"},
                )
            mean = float(np.mean(v))
            sd = float(np.std(v, ddof=1))
            sem = sd / math.sqrt(n)
            diff = mean - mu0
            df = float(n - 1)
            if sd == 0.0:
                if diff == 0.0:
                    t_stat = 0.0
                    p_val = 1.0
                else:
                    raise NumericalFailureError(
                        f"Zero variance in {col.title} with non-zero discrepancy from {mu0}.",
                        {"column": col.id, "reason": "zeroVariance"},
                    )
            else:
                t_stat = diff / sem
                p_val = _t_pvalue(t_stat, df, tail)
            t_crit = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df))
            ci_lo = diff - t_crit * sem
            ci_hi = diff + t_crit * sem
            r2 = (t_stat * t_stat) / (t_stat * t_stat + df) if math.isfinite(t_stat) else None
            stars = significance_stars(p_val)
            scalars[col.id] = clean_scalars(
                {
                    "testType": "oneSample",
                    "hypotheticalMean": mu0,
                    "n": n,
                    "mean": mean,
                    "sd": sd,
                    "sem": sem,
                    "difference": diff,
                    "t": t_stat,
                    "df": df,
                    "pValue": p_val,
                    "significant": bool(p_val < alpha),
                    "stars": stars,
                    "ciLower": ci_lo,
                    "ciUpper": ci_hi,
                    "rSquared": r2,
                }
            )
            summary_rows.append([col.title, n, mean, mu0, diff, t_stat, df, p_val, stars, ci_lo, ci_hi])
            detail_rows.append([col.title, n, col.n_excluded, col.n_missing, mean, sd, sem])
            ctx.report_progress((idx + 1) / len(selected))

        ci_pct = int(round(confidence * 100))
        return [
            {
                "id": "summary",
                "title": "Test summary",
                "scalars": scalars,
                "tables": [
                    make_table(
                        "one_sample_ttest",
                        "One-sample t test",
                        [
                            ("column", "Group", "string"),
                            ("n", "N", "int64"),
                            ("mean", "Actual mean", "float64"),
                            ("mu0", "Theoretical mean", "float64"),
                            ("diff", "Discrepancy", "float64"),
                            ("t", "t", "float64"),
                            ("df", "df", "float64"),
                            ("pValue", "P value", "float64"),
                            ("stars", "Summary", "string"),
                            ("ciLower", f"{ci_pct}% CI lower", "float64"),
                            ("ciUpper", f"{ci_pct}% CI upper", "float64"),
                        ],
                        summary_rows,
                    )
                ],
            },
            {
                "id": "details",
                "title": "Group statistics",
                "scalars": {},
                "tables": [
                    make_table(
                        "group_stats",
                        "Group statistics",
                        [
                            ("column", "Group", "string"),
                            ("n", "N", "int64"),
                            ("excluded", "Excluded", "int64"),
                            ("missing", "Missing", "int64"),
                            ("mean", "Mean", "float64"),
                            ("sd", "SD", "float64"),
                            ("sem", "SEM", "float64"),
                        ],
                        detail_rows,
                    )
                ],
            },
        ]

    # Two-sample tests require exactly 2 columns
    if len(columns) < 2 and req_cols is None:
        raise InvalidInputError("Two-sample t test requires at least 2 columns.")
    col_a, col_b = _select_columns(columns, req_cols, 2)
    ctx.check_cancelled()

    if test_type in ("unpaired", "welch"):
        a = col_a.values
        b = col_b.values
        # A pooled SD needs only one group to have replicates. Welch needs both.
        need = 2 if test_type == "welch" else 1
        if min(a.size, b.size) < need or a.size + b.size < 3:
            bad = col_a if a.size < b.size else col_b
            raise InvalidInputError(
                f"Need at least 2 included values in {bad.title}.",
                {"column": bad.id, "reason": "insufficientN"},
            )
        if min(a.size, b.size) == 1:
            ctx.warn("singleValue", "One group has a single value, so its spread is unknown and assumed equal to the other group's.")
        na, nb = int(a.size), int(b.size)
        mean_a, mean_b = float(np.mean(a)), float(np.mean(b))
        var_a, var_b = (float(np.var(v, ddof=1)) if v.size > 1 else 0.0 for v in (a, b))
        sd_a, sd_b = math.sqrt(var_a), math.sqrt(var_b)
        sem_a, sem_b = sd_a / math.sqrt(na), sd_b / math.sqrt(nb)
        # Difference matches Prism convention: Column B - Column A
        diff = mean_b - mean_a

        if test_type == "unpaired":
            df = float(na + nb - 2)
            sp2 = ((na - 1) * var_a + (nb - 1) * var_b) / df
            se_diff = math.sqrt(sp2 * (1.0 / na + 1.0 / nb))
            label = "Unpaired Student's t test"
        else:
            se2_a = var_a / na
            se2_b = var_b / nb
            se2 = se2_a + se2_b
            se_diff = math.sqrt(se2)
            denom = (se2_a * se2_a) / (na - 1) + (se2_b * se2_b) / (nb - 1)
            df = (se2 * se2) / denom if denom > 0 else float(na + nb - 2)
            label = "Unpaired t test with Welch's correction"

        if se_diff == 0.0:
            if diff == 0.0:
                t_stat = 0.0
                p_val = 1.0
            else:
                raise NumericalFailureError(
                    "Both groups have zero variance with different means.",
                    {"reason": "zeroVariance"},
                )
        else:
            t_stat = diff / se_diff
            p_val = _t_pvalue(t_stat, df, tail)

        t_crit = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df))
        ci_lo = diff - t_crit * se_diff
        ci_hi = diff + t_crit * se_diff
        r2 = (t_stat * t_stat) / (t_stat * t_stat + df)

        # F test to compare variances (larger variance / smaller variance, two-tailed)
        if var_a > 0.0 and var_b > 0.0:
            if var_a >= var_b:
                f_var = var_a / var_b
                dfn_var, dfd_var = na - 1, nb - 1
            else:
                f_var = var_b / var_a
                dfn_var, dfd_var = nb - 1, na - 1
            p_var = float(min(1.0, 2.0 * sp_stats.f.sf(f_var, dfn_var, dfd_var)))
        else:
            f_var = p_var = None
            dfn_var, dfd_var = na - 1, nb - 1
            ctx.warn("zeroVarianceFTest", "F test to compare variances is undefined when a group has zero variance.")

        stars = significance_stars(p_val)
        ci_pct = int(round(confidence * 100))
        ctx.report_progress(1.0)

        scalars = clean_scalars(
            {
                "test": {
                    "testType": test_type,
                    "tail": tail,
                    "columnA": col_a.id,
                    "columnB": col_b.id,
                    "t": t_stat,
                    "df": df,
                    "pValue": p_val,
                    "significant": bool(p_val < alpha),
                    "stars": stars,
                    "meanA": mean_a,
                    "meanB": mean_b,
                    "difference": diff,
                    "seDifference": se_diff,
                    "ciLower": ci_lo,
                    "ciUpper": ci_hi,
                    "rSquared": r2,
                    "fVariance": f_var,
                    "dfnVariance": dfn_var,
                    "dfdVariance": dfd_var,
                    "pVariance": p_var,
                }
            }
        )
        summary_table = make_table(
            "ttest_summary",
            label,
            [
                ("metric", "Parameter", "string"),
                ("value", "Value", "float64"),
                ("note", "Notes", "string"),
            ],
            [
                ["P value", p_val, stars],
                ["t ratio", t_stat, None],
                ["df", df, None],
                [f"Difference ({col_b.title} − {col_a.title})", diff, None],
                ["SE of difference", se_diff, None],
                [f"{ci_pct}% CI lower", ci_lo, None],
                [f"{ci_pct}% CI upper", ci_hi, None],
                ["R squared (eta squared)", r2, None],
                ["F test to compare variances (F)", f_var, f"DFn={dfn_var}, DFd={dfd_var}"],
                ["F test to compare variances (P)", p_var, significance_stars(p_var) if p_var is not None else None],
            ],
        )
        group_table = make_table(
            "group_stats",
            "Group statistics",
            [
                ("column", "Group", "string"),
                ("n", "N", "int64"),
                ("excluded", "Excluded", "int64"),
                ("missing", "Missing", "int64"),
                ("mean", "Mean", "float64"),
                ("sd", "SD", "float64"),
                ("sem", "SEM", "float64"),
            ],
            [
                [col_a.title, na, col_a.n_excluded, col_a.n_missing, mean_a, sd_a, sem_a],
                [col_b.title, nb, col_b.n_excluded, col_b.n_missing, mean_b, sd_b, sem_b],
            ],
        )
        return [
            {"id": "summary", "title": "Test summary", "scalars": scalars, "tables": [summary_table]},
            {"id": "details", "title": "Group statistics", "scalars": {}, "tables": [group_table]},
        ]

    if test_type == "paired":
        # Pair strictly by rowId; exclude any pair where either side is missing or excluded.
        pairs_a: list[float] = []
        pairs_b: list[float] = []
        dropped = 0
        for va, ea, vb, eb in zip(
            col_a.raw_values, col_a.excluded_flags, col_b.raw_values, col_b.excluded_flags
        ):
            if va is None or vb is None or ea or eb:
                dropped += 1
                continue
            pairs_a.append(va)
            pairs_b.append(vb)
        n = len(pairs_a)
        if n < 2:
            raise InvalidInputError(
                "Paired t test requires at least 2 complete, non-excluded pairs.",
                {"reason": "insufficientPairs", "nPairs": n},
            )
        if dropped > 0:
            ctx.warn(
                "droppedIncompletePairs",
                f"Excluded {dropped} row(s) with missing or excluded values in either column.",
            )
        arr_a = np.asarray(pairs_a, dtype=np.float64)
        arr_b = np.asarray(pairs_b, dtype=np.float64)
        diffs = arr_b - arr_a
        mean_diff = float(np.mean(diffs))
        sd_diff = float(np.std(diffs, ddof=1))
        se_diff = sd_diff / math.sqrt(n)
        df = float(n - 1)
        if sd_diff == 0.0:
            if mean_diff == 0.0:
                t_stat = 0.0
                p_val = 1.0
            else:
                raise NumericalFailureError(
                    "All paired differences are identical and non-zero (zero variance).",
                    {"reason": "zeroVariance"},
                )
        else:
            t_stat = mean_diff / se_diff
            p_val = _t_pvalue(t_stat, df, tail)
        t_crit = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df))
        ci_lo = mean_diff - t_crit * se_diff
        ci_hi = mean_diff + t_crit * se_diff
        r2 = (t_stat * t_stat) / (t_stat * t_stat + df)

        if np.std(arr_a, ddof=1) > 0 and np.std(arr_b, ddof=1) > 0 and n >= 3:
            r_pair, p_pair_two = sp_stats.pearsonr(arr_a, arr_b)
            # Prism reports one-tailed pairing effectiveness p-value (positive correlation expected)
            p_pair = float(sp_stats.pearsonr(arr_a, arr_b, alternative="greater").pvalue)
            r_pair = float(r_pair)
        else:
            r_pair = p_pair = None

        stars = significance_stars(p_val)
        ci_pct = int(round(confidence * 100))
        ctx.report_progress(1.0)
        scalars = clean_scalars(
            {
                "test": {
                    "testType": "paired",
                    "tail": tail,
                    "columnA": col_a.id,
                    "columnB": col_b.id,
                    "nPairs": n,
                    "t": t_stat,
                    "df": df,
                    "pValue": p_val,
                    "significant": bool(p_val < alpha),
                    "stars": stars,
                    "meanA": float(np.mean(arr_a)),
                    "meanB": float(np.mean(arr_b)),
                    "difference": mean_diff,
                    "sdDifference": sd_diff,
                    "seDifference": se_diff,
                    "ciLower": ci_lo,
                    "ciUpper": ci_hi,
                    "rSquared": r2,
                    "rPairing": r_pair,
                    "pPairing": p_pair,
                }
            }
        )
        summary_table = make_table(
            "paired_ttest_summary",
            "Paired t test",
            [
                ("metric", "Parameter", "string"),
                ("value", "Value", "float64"),
                ("note", "Notes", "string"),
            ],
            [
                ["P value", p_val, stars],
                ["t ratio", t_stat, None],
                ["df", df, f"Number of pairs = {n}"],
                [f"Mean of differences ({col_b.title} − {col_a.title})", mean_diff, None],
                ["SD of differences", sd_diff, None],
                ["SEM of differences", se_diff, None],
                [f"{ci_pct}% CI lower", ci_lo, None],
                [f"{ci_pct}% CI upper", ci_hi, None],
                ["R squared (partial eta squared)", r2, None],
                ["Correlation coefficient (r)", r_pair, "Pairing effectiveness"],
                ["Pairing P value (one-tailed)", p_pair, None],
            ],
        )
        group_table = make_table(
            "paired_group_stats",
            "Paired column statistics",
            [
                ("column", "Group", "string"),
                ("n", "Paired N", "int64"),
                ("mean", "Mean", "float64"),
                ("sd", "SD", "float64"),
                ("sem", "SEM", "float64"),
            ],
            [
                [col_a.title, n, float(np.mean(arr_a)), float(np.std(arr_a, ddof=1)), float(np.std(arr_a, ddof=1)) / math.sqrt(n)],
                [col_b.title, n, float(np.mean(arr_b)), float(np.std(arr_b, ddof=1)), float(np.std(arr_b, ddof=1)) / math.sqrt(n)],
            ],
        )
        return [
            {"id": "summary", "title": "Test summary", "scalars": scalars, "tables": [summary_table]},
            {"id": "details", "title": "Group statistics", "scalars": {}, "tables": [group_table]},
        ]

    if test_type == "mannWhitney":
        a, b = col_a.values, col_b.values
        if a.size < 1 or b.size < 1:
            raise InvalidInputError("Mann–Whitney test requires at least 1 included observation per group.")
        # Note: pass (b, a) so 'greater' tests B > A consistently with difference = B - A.
        if float(np.ptp(np.concatenate([a, b]))) == 0.0:
            raise InvalidInputError("Every value is the same, so the groups cannot be ranked.")
        method = "exact" if a.size * b.size <= 20_000 else "approximate"
        res = sp_stats.mannwhitneyu(b, a, alternative=scipy_alt, method="asymptotic")
        u_b = float(res.statistic)
        u_a = float(a.size * b.size - u_b)
        u_min = min(u_a, u_b)
        p_val = exact.mann_whitney_exact(a, b, scipy_alt) if method == "exact" else float(res.pvalue)
        ranked = sp_stats.rankdata(np.concatenate([a, b]))
        # Hodges-Lehmann median of all pairwise differences (B - A)
        hl_diff = float(np.median(b[:, None] - a[None, :]))
        stars = significance_stars(p_val)
        ctx.report_progress(1.0)
        scalars = clean_scalars(
            {
                "test": {
                    "testType": "mannWhitney",
                    "method": method,
                    "u": u_min,
                    "uA": u_a,
                    "uB": u_b,
                    "rankSumA": float(ranked[: a.size].sum()),
                    "rankSumB": float(ranked[a.size :].sum()),
                    "pValue": p_val,
                    "significant": bool(p_val < alpha),
                    "stars": stars,
                    "medianA": float(np.median(a)),
                    "medianB": float(np.median(b)),
                    "hodgesLehmann": hl_diff,
                }
            }
        )
        tbl = make_table(
            "mann_whitney_summary",
            "Mann–Whitney U test",
            [("metric", "Parameter", "string"), ("value", "Value", "float64"), ("note", "Notes", "string")],
            [
                ["P value", p_val, f"{stars} ({method})"],
                ["Mann–Whitney U", u_min, None],
                [f"Sum of ranks ({col_a.title})", float(ranked[: a.size].sum()), None],
                [f"Sum of ranks ({col_b.title})", float(ranked[a.size :].sum()), None],
                [f"Median ({col_a.title})", float(np.median(a)), f"N = {a.size}"],
                [f"Median ({col_b.title})", float(np.median(b)), f"N = {b.size}"],
                ["Hodges–Lehmann difference (B − A)", hl_diff, None],
            ],
        )
        return [
            {"id": "summary", "title": "Test summary", "scalars": scalars, "tables": [tbl]},
            {"id": "details", "title": "Group statistics", "scalars": {}, "tables": []},
        ]

    if test_type == "wilcoxon":
        pairs_a, pairs_b = [], []
        for va, ea, vb, eb in zip(
            col_a.raw_values, col_a.excluded_flags, col_b.raw_values, col_b.excluded_flags
        ):
            if va is None or vb is None or ea or eb:
                continue
            pairs_a.append(va)
            pairs_b.append(vb)
        dropped = sum(
            (va is not None and not ea) != (vb is not None and not eb)
            for va, ea, vb, eb in zip(col_a.raw_values, col_a.excluded_flags, col_b.raw_values, col_b.excluded_flags)
        )
        if dropped:
            ctx.warn("droppedIncompletePairs", f"{dropped} row(s) have only one value of the pair and were left out.")
        if len(pairs_a) < 2:
            raise InvalidInputError("Wilcoxon matched-pairs test requires at least 2 complete pairs.")
        diffs = np.asarray(pairs_b, dtype=np.float64) - np.asarray(pairs_a, dtype=np.float64)
        nonzero = diffs[diffs != 0.0]
        if nonzero.size == 0:
            raise InvalidInputError("All paired differences are zero; Wilcoxon test is undefined.")
        stat, p_val, method, up, down = _signed_rank(nonzero, scipy_alt)
        if nonzero.size < diffs.size:
            ctx.warn("zeroDifferences", f"{diffs.size - nonzero.size} pair(s) with no difference were ignored.")
        stars = significance_stars(p_val)
        ctx.report_progress(1.0)
        scalars = clean_scalars(
            {
                "test": {
                    "testType": "wilcoxon",
                    "nPairs": len(pairs_a),
                    "nNonZeroPairs": int(nonzero.size),
                    "statistic": stat,
                    "positiveRanks": up,
                    "negativeRanks": down,
                    "method": method,
                    "pValue": p_val,
                    "significant": bool(p_val < alpha),
                    "stars": stars,
                    "medianDifference": float(np.median(diffs)),
                }
            }
        )
        tbl = make_table(
            "wilcoxon_summary",
            "Wilcoxon matched-pairs signed-rank test",
            [("metric", "Parameter", "string"), ("value", "Value", "float64"), ("note", "Notes", "string")],
            [
                ["P value", p_val, f"{stars} ({method})"],
                ["Sum of signed ranks (W)", stat, f"Non-zero pairs = {nonzero.size}"],
                ["Sum of positive ranks", up, None],
                ["Sum of negative ranks", down, None],
                ["Median of differences (B − A)", float(np.median(diffs)), f"Total pairs = {len(pairs_a)}"],
            ],
        )
        return [
            {"id": "summary", "title": "Test summary", "scalars": scalars, "tables": [tbl]},
            {"id": "details", "title": "Group statistics", "scalars": {}, "tables": []},
        ]

    raise InvalidInputError(
        f"Unsupported testType '{test_type}'. Expected unpaired, welch, paired, oneSample, oneSampleWilcoxon, mannWhitney, or wilcoxon."
    )
