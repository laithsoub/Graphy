"""One-way ANOVA (ordinary, Welch, Brown-Forsythe, RM, Kruskal-Wallis) and multiple comparisons."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import stats as sp_stats

from ..errors import InvalidInputError, NumericalFailureError
from ..protocol import sanitize_float
from .common import (
    AnalysisContext,
    ColumnSeries,
    clean_scalars,
    extract_column_table,
    make_table,
    significance_stars,
)


def _holm_sidak_adjust(raw_p: list[float]) -> list[float]:
    """Prism exact Holm-Sidak step-down multiplicity-adjusted p-values."""
    m = len(raw_p)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda idx: raw_p[idx])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, idx in enumerate(order):
        remaining = m - rank
        p = min(1.0, max(0.0, raw_p[idx]))
        # 1 - (1 - p)^remaining computed accurately near p=0 via -expm1(remaining * log1p(-p))
        adj = 1.0 if p >= 1.0 else -math.expm1(remaining * math.log1p(-p))
        running_max = max(running_max, min(1.0, adj))
        adjusted[idx] = running_max
    return adjusted


def _bh_fdr_adjust(raw_p: list[float]) -> list[float]:
    """Benjamini-Hochberg FDR q-values."""
    m = len(raw_p)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda idx: raw_p[idx], reverse=True)
    q_vals = [1.0] * m
    running_min = 1.0
    for pos, idx in enumerate(order):
        rank = m - pos  # 1-based rank in ascending order
        val = min(1.0, raw_p[idx] * m / rank)
        running_min = min(running_min, val)
        q_vals[idx] = running_min
    return q_vals


def _build_pairs(
    active: list[ColumnSeries],
    mc_method: str,
    control_id: str | None,
) -> list[tuple[int, int]]:
    k = len(active)
    if mc_method == "dunnett":
        ctrl_idx = 0
        if control_id is not None:
            matches = [i for i, c in enumerate(active) if c.id == control_id]
            if not matches:
                raise InvalidInputError(f"Unknown controlColumn '{control_id}'.")
            ctrl_idx = matches[0]
        return [(ctrl_idx, j) for j in range(k) if j != ctrl_idx]
    return [(i, j) for i in range(k) for j in range(i + 1, k)]


def _ordinary_multiple_comparisons(
    active: list[ColumnSeries],
    ms_res: float,
    df_res: float,
    mc_method: str,
    alpha: float,
    control_id: str | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    k = len(active)
    pairs = _build_pairs(active, mc_method, control_id)
    m = len(pairs)
    if mc_method == "none" or m == 0:
        return [], make_table("multiple_comparisons", "Multiple comparisons", [("pair", "Comparison", "string")], [])

    means = [float(np.mean(c.values)) for c in active]
    ns = [int(c.values.size) for c in active]

    if mc_method == "dunnett":
        ctrl_idx = pairs[0][0]
        sample_indices = [j for _, j in pairs]
        samples = [active[j].values for j in sample_indices]
        control = active[ctrl_idx].values
        res = sp_stats.dunnett(*samples, control=control, alternative="two-sided")
        ci = res.confidence_interval(confidence_level=1.0 - alpha)
        rows_out = []
        records = []
        for idx, j in enumerate(sample_indices):
            diff = means[j] - means[ctrl_idx]
            se = math.sqrt(ms_res * (1.0 / ns[j] + 1.0 / ns[ctrl_idx]))
            q_stat = float(res.statistic[idx])
            adj_p = float(res.pvalue[idx])
            ci_lo = float(ci.low[idx])
            ci_hi = float(ci.high[idx])
            stars = significance_stars(adj_p)
            label = f"{active[j].title} vs. {active[ctrl_idx].title}"
            records.append(
                {
                    "groupA": active[j].id,
                    "groupB": active[ctrl_idx].id,
                    "label": label,
                    "meanDiff": diff,
                    "seDiff": se,
                    "statistic": q_stat,
                    "df": df_res,
                    "adjustedP": adj_p,
                    "ciLower": ci_lo,
                    "ciUpper": ci_hi,
                    "significant": bool(adj_p < alpha),
                    "stars": stars,
                }
            )
            rows_out.append([label, diff, se, q_stat, df_res, ci_lo, ci_hi, adj_p, stars])
        ci_pct = int(round((1.0 - alpha) * 100))
        tbl = make_table(
            "multiple_comparisons",
            "Dunnett's multiple comparisons test",
            [
                ("comparison", "Comparison", "string"),
                ("meanDiff", "Mean diff.", "float64"),
                ("seDiff", "SE of diff.", "float64"),
                ("stat", "q / t", "float64"),
                ("df", "df", "float64"),
                ("ciLower", f"{ci_pct}% CI lower", "float64"),
                ("ciUpper", f"{ci_pct}% CI upper", "float64"),
                ("adjustedP", "Adjusted P", "float64"),
                ("stars", "Summary", "string"),
            ],
            rows_out,
        )
        return records, tbl

    raw_stats: list[tuple[int, int, float, float, float, float]] = []
    for i, j in pairs:
        diff = means[i] - means[j]
        se_t = math.sqrt(ms_res * (1.0 / ns[i] + 1.0 / ns[j]))
        t_val = abs(diff) / se_t if se_t > 0 else 0.0
        raw_p = float(2.0 * sp_stats.t.sf(t_val, df_res)) if se_t > 0 else (1.0 if diff == 0 else 0.0)
        raw_stats.append((i, j, diff, se_t, t_val, raw_p))

    records = []
    rows_out = []
    if mc_method == "tukey":
        q_crit = float(sp_stats.studentized_range.ppf(1.0 - alpha, k, df_res))
        title = "Tukey's multiple comparisons test"
        for i, j, diff, se_t, _, _ in raw_stats:
            se_q = se_t / math.sqrt(2.0)  # sqrt((MS_res/2)*(1/ni + 1/nj))
            q_val = abs(diff) / se_q if se_q > 0 else 0.0
            adj_p = float(sp_stats.studentized_range.sf(q_val, k, df_res)) if se_q > 0 else (1.0 if diff == 0 else 0.0)
            ci_lo = diff - q_crit * se_q
            ci_hi = diff + q_crit * se_q
            stars = significance_stars(adj_p)
            label = f"{active[i].title} vs. {active[j].title}"
            records.append(
                {
                    "groupA": active[i].id,
                    "groupB": active[j].id,
                    "label": label,
                    "meanDiff": diff,
                    "seDiff": se_t,
                    "q": q_val,
                    "df": df_res,
                    "adjustedP": adj_p,
                    "ciLower": ci_lo,
                    "ciUpper": ci_hi,
                    "significant": bool(adj_p < alpha),
                    "stars": stars,
                }
            )
            rows_out.append([label, diff, se_t, q_val, df_res, ci_lo, ci_hi, adj_p, stars])
    elif mc_method in ("sidak", "bonferroni", "holmSidak", "bh"):
        raw_ps = [x[5] for x in raw_stats]
        if mc_method == "bonferroni":
            adj_ps = [min(1.0, p * m) for p in raw_ps]
            t_crit = float(sp_stats.t.ppf(1.0 - alpha / (2.0 * m), df_res))
            title = "Bonferroni's multiple comparisons test"
        elif mc_method == "sidak":
            adj_ps = [1.0 if p >= 1.0 else -math.expm1(m * math.log1p(-p)) for p in raw_ps]
            alpha_s = 1.0 - (1.0 - alpha) ** (1.0 / m)
            t_crit = float(sp_stats.t.ppf(1.0 - alpha_s / 2.0, df_res))
            title = "Šídák's multiple comparisons test"
        elif mc_method == "holmSidak":
            adj_ps = _holm_sidak_adjust(raw_ps)
            t_crit = None
            title = "Holm–Šídák's multiple comparisons test"
        else:
            adj_ps = _bh_fdr_adjust(raw_ps)
            t_crit = None
            title = "Benjamini–Hochberg FDR multiple comparisons"

        for (i, j, diff, se_t, t_val, _), adj_p in zip(raw_stats, adj_ps):
            ci_lo = diff - t_crit * se_t if t_crit is not None else None
            ci_hi = diff + t_crit * se_t if t_crit is not None else None
            stars = significance_stars(adj_p)
            label = f"{active[i].title} vs. {active[j].title}"
            records.append(
                {
                    "groupA": active[i].id,
                    "groupB": active[j].id,
                    "label": label,
                    "meanDiff": diff,
                    "seDiff": se_t,
                    "t": t_val,
                    "df": df_res,
                    "adjustedP": adj_p,
                    "ciLower": ci_lo,
                    "ciUpper": ci_hi,
                    "significant": bool(adj_p < alpha),
                    "stars": stars,
                }
            )
            rows_out.append([label, diff, se_t, t_val, df_res, ci_lo, ci_hi, adj_p, stars])
    else:
        raise InvalidInputError(f"Unsupported multipleComparisons method '{mc_method}'.")

    ci_pct = int(round((1.0 - alpha) * 100))
    tbl = make_table(
        "multiple_comparisons",
        title,
        [
            ("comparison", "Comparison", "string"),
            ("meanDiff", "Mean diff.", "float64"),
            ("seDiff", "SE of diff.", "float64"),
            ("stat", "q / t", "float64"),
            ("df", "df", "float64"),
            ("ciLower", f"{ci_pct}% CI lower", "float64"),
            ("ciUpper", f"{ci_pct}% CI upper", "float64"),
            ("adjustedP", "Adjusted P / q", "float64"),
            ("stars", "Summary", "string"),
        ],
        rows_out,
    )
    return records, tbl


def _games_howell(active: list[ColumnSeries], alpha: float) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    k = len(active)
    means = [float(np.mean(c.values)) for c in active]
    vars_ = [float(np.var(c.values, ddof=1)) for c in active]
    ns = [int(c.values.size) for c in active]
    records = []
    rows_out = []
    for i in range(k):
        for j in range(i + 1, k):
            diff = means[i] - means[j]
            vi_ni = vars_[i] / ns[i]
            vj_nj = vars_[j] / ns[j]
            se_t = math.sqrt(vi_ni + vj_nj)
            se_q = se_t / math.sqrt(2.0)
            denom = (vi_ni * vi_ni) / (ns[i] - 1) + (vj_nj * vj_nj) / (ns[j] - 1)
            df = ((vi_ni + vj_nj) ** 2) / denom if denom > 0 else float(ns[i] + ns[j] - 2)
            q_val = abs(diff) / se_q if se_q > 0 else 0.0
            adj_p = float(sp_stats.studentized_range.sf(q_val, k, df)) if se_q > 0 else (1.0 if diff == 0 else 0.0)
            q_crit = float(sp_stats.studentized_range.ppf(1.0 - alpha, k, df))
            ci_lo = diff - q_crit * se_q
            ci_hi = diff + q_crit * se_q
            stars = significance_stars(adj_p)
            label = f"{active[i].title} vs. {active[j].title}"
            records.append(
                {
                    "groupA": active[i].id,
                    "groupB": active[j].id,
                    "label": label,
                    "meanDiff": diff,
                    "seDiff": se_t,
                    "q": q_val,
                    "df": df,
                    "adjustedP": adj_p,
                    "ciLower": ci_lo,
                    "ciUpper": ci_hi,
                    "significant": bool(adj_p < alpha),
                    "stars": stars,
                }
            )
            rows_out.append([label, diff, se_t, q_val, df, ci_lo, ci_hi, adj_p, stars])
    ci_pct = int(round((1.0 - alpha) * 100))
    tbl = make_table(
        "multiple_comparisons",
        "Games–Howell's multiple comparisons test",
        [
            ("comparison", "Comparison", "string"),
            ("meanDiff", "Mean diff.", "float64"),
            ("seDiff", "SE of diff.", "float64"),
            ("stat", "q", "float64"),
            ("df", "df", "float64"),
            ("ciLower", f"{ci_pct}% CI lower", "float64"),
            ("ciUpper", f"{ci_pct}% CI upper", "float64"),
            ("adjustedP", "Adjusted P", "float64"),
            ("stars", "Summary", "string"),
        ],
        rows_out,
    )
    return records, tbl


def run_column_one_way_anova(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    _, columns = extract_column_table(descriptor, table)

    model = str(options.get("model", "ordinary"))
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha = 1.0 - confidence
    mc_method = str(
        options.get(
            "multipleComparisons",
            "gamesHowell" if model in ("welch", "brownForsythe") else ("dunn" if model == "kruskalWallis" else "tukey"),
        )
    )
    control_id = options.get("controlColumn")

    active = [c for c in columns if c.values.size > 0]
    if len(active) < 2:
        raise InvalidInputError("One-way ANOVA requires at least 2 non-empty columns.")
    if len(active) < len(columns):
        ctx.warn("emptyColumnsSkipped", "Skipped columns with no included observations.")

    k = len(active)
    ctx.check_cancelled()

    if model == "ordinary":
        ns = [int(c.values.size) for c in active]
        total_n = sum(ns)
        if total_n <= k:
            raise InvalidInputError("Ordinary one-way ANOVA requires total N greater than the number of groups.")
        all_vals = np.concatenate([c.values for c in active])
        grand_mean = float(np.mean(all_vals))
        ss_treat = sum(n * (float(np.mean(c.values)) - grand_mean) ** 2 for n, c in zip(ns, active))
        ss_res = sum(float(np.sum((c.values - float(np.mean(c.values))) ** 2)) for c in active)
        ss_total = ss_treat + ss_res
        df_treat = k - 1
        df_res = total_n - k
        df_total = total_n - 1
        ms_treat = ss_treat / df_treat
        ms_res = ss_res / df_res
        if ms_res == 0.0:
            if ms_treat == 0.0:
                f_val, p_val = 0.0, 1.0
            else:
                raise NumericalFailureError("Zero within-group residual variance.", {"reason": "zeroResidualVariance"})
        else:
            f_val = ms_treat / ms_res
            p_val = float(sp_stats.f.sf(f_val, df_treat, df_res))
        r2 = ss_treat / ss_total if ss_total > 0 else 0.0
        stars = significance_stars(p_val)

        # Variance homogeneity tests: Brown-Forsythe & Bartlett
        bf_stat, bf_p = sp_stats.levene(*[c.values for c in active], center="median")
        bf_stat, bf_p = sanitize_float(float(bf_stat)), sanitize_float(float(bf_p))
        if all(n >= 2 and float(np.var(c.values, ddof=1)) > 0.0 for n, c in zip(ns, active)):
            bart_stat, bart_p = sp_stats.bartlett(*[c.values for c in active])
            bart_stat, bart_p = sanitize_float(float(bart_stat)), sanitize_float(float(bart_p))
        else:
            bart_stat = bart_p = None
            ctx.warn("bartlettUndefined", "Bartlett's test requires >= 2 values and non-zero variance in each group.")

        ctx.report_progress(0.5)
        mc_records, mc_table = _ordinary_multiple_comparisons(
            active, ms_res, float(df_res), mc_method, alpha, control_id
        )
        ctx.report_progress(1.0)

        anova_table = make_table(
            "anova_table",
            "Ordinary one-way ANOVA",
            [
                ("source", "Source of variation", "string"),
                ("ss", "SS", "float64"),
                ("df", "DF", "int64"),
                ("ms", "MS", "float64"),
                ("f", "F", "float64"),
                ("pValue", "P value", "float64"),
                ("stars", "Summary", "string"),
            ],
            [
                ["Treatment (between columns)", ss_treat, df_treat, ms_treat, f_val, p_val, stars],
                ["Residual (within columns)", ss_res, df_res, ms_res, None, None, None],
                ["Total", ss_total, df_total, None, None, None, None],
            ],
        )
        var_table = make_table(
            "variance_tests",
            "Tests for homogeneity of variance",
            [
                ("test", "Test", "string"),
                ("stat", "Statistic", "float64"),
                ("dfn", "DFn", "int64"),
                ("dfd", "DFd", "int64"),
                ("pValue", "P value", "float64"),
                ("stars", "Summary", "string"),
            ],
            [
                ["Brown–Forsythe test", bf_stat, df_treat, df_res, bf_p, significance_stars(bf_p)],
                ["Bartlett's test", bart_stat, df_treat, None, bart_p, significance_stars(bart_p)],
            ],
        )
        scalars = clean_scalars(
            {
                "anova": {
                    "model": "ordinary",
                    "ssTreatment": ss_treat,
                    "ssResidual": ss_res,
                    "ssTotal": ss_total,
                    "dfTreatment": df_treat,
                    "dfResidual": df_res,
                    "dfTotal": df_total,
                    "msTreatment": ms_treat,
                    "msResidual": ms_res,
                    "f": f_val,
                    "pValue": p_val,
                    "significant": bool(p_val < alpha),
                    "stars": stars,
                    "rSquared": r2,
                    "brownForsytheF": bf_stat,
                    "brownForsytheP": bf_p,
                    "bartlettStat": bart_stat,
                    "bartlettP": bart_p,
                }
            }
        )
        mc_scalars = clean_scalars(
            {"method": mc_method, "comparisons": {f"{r['groupA']}_vs_{r['groupB']}": r for r in mc_records}}
        )
        return [
            {"id": "anova", "title": "ANOVA table", "scalars": scalars, "tables": [anova_table]},
            {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": mc_scalars, "tables": [mc_table]},
            {"id": "variances", "title": "Variance & diagnostics", "scalars": {}, "tables": [var_table]},
        ]

    if model in ("welch", "brownForsythe"):
        for c in active:
            if c.values.size < 2 or float(np.var(c.values, ddof=1)) == 0.0:
                raise InvalidInputError(
                    f"{model} ANOVA requires at least 2 observations and non-zero variance in {c.title}.",
                    {"column": c.id},
                )
        ns = np.array([c.values.size for c in active], dtype=np.float64)
        means = np.array([np.mean(c.values) for c in active], dtype=np.float64)
        vars_ = np.array([np.var(c.values, ddof=1) for c in active], dtype=np.float64)
        df1 = float(k - 1)

        if model == "welch":
            w = ns / vars_
            w_sum = float(np.sum(w))
            y_bar_w = float(np.sum(w * means) / w_sum)
            num = float(np.sum(w * (means - y_bar_w) ** 2)) / (k - 1)
            lam = float(np.sum(((1.0 - w / w_sum) ** 2) / (ns - 1.0)))
            f_val = num / (1.0 + (2.0 * (k - 2.0) / (k * k - 1.0)) * lam)
            df2 = (k * k - 1.0) / (3.0 * lam)
            p_val = float(sp_stats.f.sf(f_val, df1, df2))
            title = "Welch's ANOVA test"
        else:
            total_n = float(np.sum(ns))
            grand_mean = float(np.sum(ns * means) / total_n)
            num = float(np.sum(ns * (means - grand_mean) ** 2))
            ci_w = (1.0 - ns / total_n) * vars_
            denom = float(np.sum(ci_w))
            f_val = num / denom
            c_prop = ci_w / denom
            df2 = 1.0 / float(np.sum((c_prop ** 2) / (ns - 1.0)))
            p_val = float(sp_stats.f.sf(f_val, df1, df2))
            title = "Brown–Forsythe ANOVA test"

        stars = significance_stars(p_val)
        mc_records, mc_table = _games_howell(active, alpha) if mc_method != "none" else ([], make_table("multiple_comparisons", "Multiple comparisons", [("pair", "Comparison", "string")], []))
        ctx.report_progress(1.0)
        anova_table = make_table(
            "welch_bf_anova",
            title,
            [
                ("metric", "Parameter", "string"),
                ("value", "Value", "float64"),
                ("note", "Notes", "string"),
            ],
            [
                ["F* / W statistic", f_val, None],
                ["DFn", df1, None],
                ["DFd", df2, None],
                ["P value", p_val, stars],
            ],
        )
        scalars = clean_scalars(
            {
                "anova": {
                    "model": model,
                    "f": f_val,
                    "df1": df1,
                    "df2": df2,
                    "pValue": p_val,
                    "significant": bool(p_val < alpha),
                    "stars": stars,
                }
            }
        )
        mc_scalars = clean_scalars(
            {"method": mc_method, "comparisons": {f"{r['groupA']}_vs_{r['groupB']}": r for r in mc_records}}
        )
        return [
            {"id": "anova", "title": "ANOVA table", "scalars": scalars, "tables": [anova_table]},
            {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": mc_scalars, "tables": [mc_table]},
            {"id": "variances", "title": "Variance & diagnostics", "scalars": {}, "tables": []},
        ]

    if model == "repeatedMeasures":
        # Complete-case matrix across all columns aligned by rowId
        n_rows_total = len(active[0].raw_values)
        matrix_rows = []
        for r in range(n_rows_total):
            vals = []
            valid = True
            for c in active:
                v = c.raw_values[r]
                if v is None or c.excluded_flags[r]:
                    valid = False
                    break
                vals.append(v)
            if valid:
                matrix_rows.append(vals)
        n_subj = len(matrix_rows)
        if n_subj < 2:
            raise InvalidInputError("Repeated-measures one-way ANOVA requires at least 2 complete rows across all columns.")
        mat = np.asarray(matrix_rows, dtype=np.float64)  # shape (n_subj, k)
        grand = float(np.mean(mat))
        treat_means = np.mean(mat, axis=0)
        subj_means = np.mean(mat, axis=1)
        ss_treat = float(n_subj * np.sum((treat_means - grand) ** 2))
        ss_subj = float(k * np.sum((subj_means - grand) ** 2))
        ss_total = float(np.sum((mat - grand) ** 2))
        ss_res = max(0.0, ss_total - ss_treat - ss_subj)
        df_treat = k - 1
        df_subj = n_subj - 1
        df_res = (k - 1) * (n_subj - 1)
        ms_treat = ss_treat / df_treat
        ms_subj = ss_subj / df_subj
        ms_res = ss_res / df_res
        f_treat = ms_treat / ms_res if ms_res > 0 else 0.0
        f_subj = ms_subj / ms_res if ms_res > 0 else 0.0

        # Geisser-Greenhouse epsilon from double-centered covariance matrix
        cov = np.cov(mat, rowvar=False, ddof=1)
        row_m = np.mean(cov, axis=1, keepdims=True)
        col_m = np.mean(cov, axis=0, keepdims=True)
        dc = cov - row_m - col_m + np.mean(cov)
        trace_dc = float(np.trace(dc))
        sum_sq_dc = float(np.sum(dc * dc))
        if k > 2 and sum_sq_dc > 0.0:
            gg_eps = (trace_dc * trace_dc) / ((k - 1) * sum_sq_dc)
            gg_eps = max(1.0 / (k - 1), min(1.0, gg_eps))
        else:
            gg_eps = 1.0

        p_treat_sph = float(sp_stats.f.sf(f_treat, df_treat, df_res))
        p_treat_gg = float(sp_stats.f.sf(f_treat, df_treat * gg_eps, df_res * gg_eps))
        p_subj = float(sp_stats.f.sf(f_subj, df_subj, df_res))
        stars = significance_stars(p_treat_gg)
        ctx.report_progress(1.0)

        anova_table = make_table(
            "rm_anova_table",
            "Repeated-measures one-way ANOVA (Geisser–Greenhouse)",
            [
                ("source", "Source of variation", "string"),
                ("ss", "SS", "float64"),
                ("df", "DF", "float64"),
                ("ms", "MS", "float64"),
                ("f", "F", "float64"),
                ("pValue", "P value", "float64"),
                ("stars", "Summary", "string"),
            ],
            [
                ["Treatment (between columns)", ss_treat, float(df_treat) * gg_eps, ms_treat, f_treat, p_treat_gg, stars],
                ["Individual (subject)", ss_subj, float(df_subj), ms_subj, f_subj, p_subj, significance_stars(p_subj)],
                ["Residual", ss_res, float(df_res) * gg_eps, ms_res, None, None, None],
                ["Total", ss_total, float(n_subj * k - 1), None, None, None, None],
            ],
        )
        scalars = clean_scalars(
            {
                "anova": {
                    "model": "repeatedMeasures",
                    "nSubjects": n_subj,
                    "geisserGreenhouseEpsilon": gg_eps,
                    "f": f_treat,
                    "dfTreatment": df_treat,
                    "dfResidual": df_res,
                    "pValue": p_treat_gg,
                    "pValueSphericity": p_treat_sph,
                    "fSubject": f_subj,
                    "pSubject": p_subj,
                    "significant": bool(p_treat_gg < alpha),
                    "stars": stars,
                }
            }
        )
        return [
            {"id": "anova", "title": "ANOVA table", "scalars": scalars, "tables": [anova_table]},
            {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": {}, "tables": []},
            {"id": "variances", "title": "Variance & diagnostics", "scalars": {}, "tables": []},
        ]

    if model == "kruskalWallis":
        stat, p_val = sp_stats.kruskal(*[c.values for c in active])
        stat, p_val = float(stat), float(p_val)
        df = k - 1
        stars = significance_stars(p_val)

        # Dunn's post-hoc test on mean ranks with tie correction + Bonferroni adjustment
        all_vals = np.concatenate([c.values for c in active])
        total_n = int(all_vals.size)
        ranks = sp_stats.rankdata(all_vals)
        _, counts = np.unique(all_vals, return_counts=True)
        tie_term = float(np.sum(counts ** 3 - counts)) / (12.0 * (total_n - 1)) if total_n > 1 else 0.0
        base_var = total_n * (total_n + 1.0) / 12.0 - tie_term
        mean_ranks = []
        offset = 0
        for c in active:
            n_i = int(c.values.size)
            mean_ranks.append(float(np.mean(ranks[offset : offset + n_i])))
            offset += n_i

        pairs = [(i, j) for i in range(k) for j in range(i + 1, k)]
        m = len(pairs)
        mc_records = []
        mc_rows = []
        if mc_method != "none":
            for i, j in pairs:
                diff = mean_ranks[i] - mean_ranks[j]
                se = math.sqrt(base_var * (1.0 / active[i].values.size + 1.0 / active[j].values.size))
                z = abs(diff) / se if se > 0 else 0.0
                raw_p = float(2.0 * sp_stats.norm.sf(z))
                adj_p = min(1.0, raw_p * m)
                st = significance_stars(adj_p)
                label = f"{active[i].title} vs. {active[j].title}"
                mc_records.append(
                    {
                        "groupA": active[i].id,
                        "groupB": active[j].id,
                        "label": label,
                        "meanRankDiff": diff,
                        "z": z,
                        "adjustedP": adj_p,
                        "significant": bool(adj_p < alpha),
                        "stars": st,
                    }
                )
                mc_rows.append([label, diff, z, adj_p, st])
        ctx.report_progress(1.0)
        kw_table = make_table(
            "kruskal_wallis",
            "Kruskal–Wallis test",
            [("metric", "Parameter", "string"), ("value", "Value", "float64"), ("note", "Notes", "string")],
            [
                ["Kruskal–Wallis statistic (H)", stat, None],
                ["df", float(df), f"Groups = {k}, Total N = {total_n}"],
                ["P value", p_val, stars],
            ],
        )
        mc_table = make_table(
            "multiple_comparisons",
            "Dunn's multiple comparisons test",
            [
                ("comparison", "Comparison", "string"),
                ("rankDiff", "Mean rank diff.", "float64"),
                ("z", "Z", "float64"),
                ("adjustedP", "Adjusted P", "float64"),
                ("stars", "Summary", "string"),
            ],
            mc_rows,
        )
        scalars = clean_scalars(
            {"anova": {"model": "kruskalWallis", "h": stat, "df": df, "pValue": p_val, "significant": bool(p_val < alpha), "stars": stars}}
        )
        mc_scalars = clean_scalars(
            {"method": "dunn", "comparisons": {f"{r['groupA']}_vs_{r['groupB']}": r for r in mc_records}}
        )
        return [
            {"id": "anova", "title": "ANOVA table", "scalars": scalars, "tables": [kw_table]},
            {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": mc_scalars, "tables": [mc_table]},
            {"id": "variances", "title": "Variance & diagnostics", "scalars": {}, "tables": []},
        ]

    raise InvalidInputError(
        f"Unsupported model '{model}'. Expected ordinary, welch, brownForsythe, repeatedMeasures, or kruskalWallis."
    )
