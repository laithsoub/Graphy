"""One-way ANOVA (ordinary, Welch, Brown-Forsythe, RM, Kruskal-Wallis) and multiple comparisons."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import stats as sp_stats

from ..errors import InvalidInputError, NumericalFailureError
from ..protocol import sanitize_float
from . import exact, multiple as mc, repeated
from .common import (
    AnalysisContext,
    ColumnSeries,
    clean_scalars,
    extract_column_table,
    make_table,
    significance_stars,
)


MODELS = ("ordinary", "welch", "brownForsythe", "repeatedMeasures", "kruskalWallis", "friedman")
POOLED = ("tukey", "dunnett", "sidak", "bonferroni", "holmSidak", "bh", "by", "bky", "lsd")
UNEQUAL = ("gamesHowell", "dunnettT3", "tamhaneT2", "bh", "by", "bky", "lsd")


def _comparisons(
    active: list[ColumnSeries], method: str, options: dict[str, Any], alpha: float, error, means=None, sizes=None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compare group means. `error(i, j)` gives the SE and df, optionally preceded by the difference."""
    if method == "none":
        return [], mc.comparison_table([], method, alpha)
    means = [float(np.mean(c.values)) for c in active] if means is None else means
    sizes = [int(c.values.size) for c in active] if sizes is None else sizes
    chosen, _ = mc.choose_pairs([c.id for c in active], method, options)
    pairs = []
    for i, j in chosen:
        *diff, se, df = error(i, j)
        pairs.append(
            mc.Pair(
                active[i].id, active[j].id, f"{active[i].title} vs. {active[j].title}",
                diff[0] if diff else means[i] - means[j], se, df, n_a=sizes[i], n_b=sizes[j],
            )
        )
    records = mc.evaluate(pairs, method, alpha, len(active))
    return records, mc.comparison_table(records, method, alpha)


def _mc_scalars(method: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    return clean_scalars({"method": method, "comparisons": {f"{r['groupA']}_vs_{r['groupB']}": r for r in records}})


def _matched_rows(active: list[ColumnSeries]) -> np.ndarray:
    """Rows x columns, NaN where a value is missing or excluded. Rows without values are dropped."""
    grid = np.array(
        [
            [np.nan if v is None or x else float(v) for v, x in zip(c.raw_values, c.excluded_flags)]
            for c in active
        ],
        dtype=np.float64,
    ).T
    return grid[~np.isnan(grid).all(axis=1)]


def _shapiro_residuals(residuals: np.ndarray) -> list[Any]:
    if residuals.size < 3 or residuals.size > 5000 or float(np.ptp(residuals)) == 0.0:
        return []
    w, p = sp_stats.shapiro(residuals)
    return ["Shapiro–Wilk test of residuals", float(w), None, None, float(p), significance_stars(float(p))]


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
    if model not in MODELS:
        raise InvalidInputError("Choose a valid one-way ANOVA test.", {"field": "model"})
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha = 1.0 - confidence
    ranks = model in ("kruskalWallis", "friedman")
    unequal = model in ("welch", "brownForsythe")
    method = str(options.get("multipleComparisons", "gamesHowell" if unequal else "dunn" if ranks else "tukey"))
    allowed = ("dunn",) if ranks else UNEQUAL if unequal else POOLED
    if method != "none" and method not in allowed:
        raise InvalidInputError(
            f"{mc.TITLES.get(method, method)} comparisons do not fit this test. "
            f"Choose one of: {', '.join(mc.TITLES[m] for m in allowed)}.",
            {"field": "multipleComparisons"},
        )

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
        mc_records, mc_table = _comparisons(
            active, method, options, alpha,
            lambda i, j: (math.sqrt(ms_res * (1.0 / ns[i] + 1.0 / ns[j])), float(df_res)),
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
        normal = _shapiro_residuals(np.concatenate([c.values - np.mean(c.values) for c in active]))
        var_table = make_table(
            "variance_tests",
            "Equal variances and normality",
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
                *([normal] if normal else []),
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
        mc_scalars = _mc_scalars(method, mc_records)
        return [
            {"id": "anova", "title": "ANOVA table", "scalars": scalars, "tables": [anova_table]},
            {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": mc_scalars, "tables": [mc_table]},
            {"id": "variances", "title": "Variance & diagnostics", "scalars": {}, "tables": [var_table]},
        ]

    if model in ("welch", "brownForsythe"):
        for c in active:
            if c.values.size < 2 or float(np.var(c.values, ddof=1)) == 0.0:
                raise InvalidInputError(
                    f"This test needs at least 2 values that are not all equal in {c.title}.",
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
        mc_records, mc_table = _comparisons(
            active, method, options, alpha, lambda i, j: repeated.welch(active[i].values, active[j].values)
        )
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
        mc_scalars = _mc_scalars(method, mc_records)
        return [
            {"id": "anova", "title": "ANOVA table", "scalars": scalars, "tables": [anova_table]},
            {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": mc_scalars, "tables": [mc_table]},
            {"id": "variances", "title": "Variance & diagnostics", "scalars": {}, "tables": []},
        ]

    if model == "repeatedMeasures":
        grid = _matched_rows(active)
        n_subj = len(grid)
        if n_subj < 2:
            raise InvalidInputError("Repeated-measures ANOVA needs at least 2 rows, one row per subject.")
        if (np.sum(~np.isnan(grid), axis=0) < 2).any():
            raise InvalidInputError("Repeated-measures ANOVA needs at least 2 values in every column.")
        if (np.sum(~np.isnan(grid), axis=1) >= 2).sum() < 2:
            raise InvalidInputError("Values are not matched: at least 2 rows need values in two or more columns.")
        sphericity = bool(options.get("assumeSphericity", False))
        gaps = bool(np.isnan(grid).any())
        fit = repeated.fit(grid[:, :, None], np.zeros(n_subj, dtype=int), "rows", sphericity, gaps)
        if gaps:
            ctx.warn("mixedModel", "Some values are missing, so a mixed-effects model was used. Every subject is still included.")
        effect = fit.effects["row"]
        stars = significance_stars(effect.p)
        note = "sphericity assumed" if sphericity else "Geisser–Greenhouse correction"
        rows_out: list[list[Any]] = []
        subject = fit.subject_terms[0] if fit.subject_terms else None
        if subject is not None:
            rows_out = [
                ["Treatment (between columns)", effect.ss, effect.dfn, effect.ss / effect.dfn, effect.f, effect.p, stars],
                ["Individual (between rows)", subject.ss, subject.df, subject.ms, subject.f, subject.p, significance_stars(subject.p)],
                ["Residual", fit.residual_ss, effect.dfd, fit.residual_ss / effect.dfd, None, None, None],
                ["Total", fit.total_ss, float(fit.total_df), None, None, None, None],
            ]
            columns_out = [
                ("source", "Source of variation", "string"), ("ss", "SS", "float64"), ("df", "DF", "float64"),
                ("ms", "MS", "float64"), ("f", "F", "float64"), ("pValue", "P value", "float64"), ("stars", "Summary", "string"),
            ]
        else:
            rows_out = [["Treatment (between columns)", effect.dfn, effect.dfd, effect.f, effect.p, stars]]
            columns_out = [
                ("source", "Fixed effect", "string"), ("dfn", "DFn", "float64"), ("dfd", "DFd", "float64"),
                ("f", "F", "float64"), ("pValue", "P value", "float64"), ("stars", "Summary", "string"),
            ]
        title = "Mixed-effects analysis" if gaps else "Repeated-measures one-way ANOVA"
        tables = [make_table("rm_anova_table", f"{title} ({note})", columns_out, rows_out)]
        if fit.variances:
            tables.append(_variance_table(fit))
        ctx.report_progress(0.6)

        def error(i: int, j: int) -> tuple[float, float]:
            if sphericity:
                weights = np.zeros((k, 1))
                weights[i], weights[j] = 1.0, -1.0
                return repeated.weights_error(fit, weights)
            found = repeated.individual_error(grid[:, i], grid[:, j], True)
            if found is None:
                raise InvalidInputError(
                    f"{active[i].title} and {active[j].title} share fewer than 2 rows, so they cannot be compared."
                )
            return found

        means = [float(v) for v in (fit.cells[:, 0] if fit.cells is not None else np.nanmean(grid, axis=0))]
        mc_records, mc_table = _comparisons(active, method, options, alpha, error, means, [n_subj] * k)
        ctx.report_progress(1.0)
        subject_scalars = {"fSubject": subject.f, "pSubject": subject.p} if subject is not None else {"variances": fit.variances}
        plain = float(sp_stats.f.sf(effect.f, effect.df, effect.dfd / (effect.epsilon or 1.0)))
        scalars = clean_scalars(
            {
                "anova": {
                    "model": "mixed" if gaps else "repeatedMeasures",
                    "nSubjects": n_subj,
                    "assumeSphericity": sphericity,
                    "geisserGreenhouseEpsilon": 1.0 if effect.epsilon is None else effect.epsilon,
                    "f": effect.f,
                    "dfTreatment": effect.df,
                    "dfResidual": fit.residual_df,
                    "pValue": effect.p,
                    "pValueSphericity": plain,
                    **subject_scalars,
                    "significant": bool(effect.p < alpha),
                    "stars": stars,
                }
            }
        )
        return [
            {"id": "anova", "title": "ANOVA table", "scalars": scalars, "tables": tables},
            {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": _mc_scalars(method, mc_records), "tables": [mc_table]},
            {"id": "variances", "title": "Variance & diagnostics", "scalars": {}, "tables": []},
        ]

    if model == "kruskalWallis":
        values = [c.values for c in active]
        sizes = [int(v.size) for v in values]
        everything = np.concatenate(values)
        if float(np.ptp(everything)) == 0.0:
            raise InvalidInputError("Every value is the same, so the groups cannot be ranked.")
        stat, approx = (float(v) for v in sp_stats.kruskal(*values))
        p_exact = exact.kruskal_exact(values) if everything.size <= 40 and exact.kruskal_partitions(sizes) < 1e9 else None
        p_val = approx if p_exact is None else p_exact
        ranked = sp_stats.rankdata(everything)
        offsets = np.cumsum([0, *sizes])
        mean_ranks = [float(ranked[offsets[i] : offsets[i + 1]].mean()) for i in range(k)]
        return _rank_result(
            ctx, active, method, options, alpha, model, "Kruskal–Wallis test", "Kruskal–Wallis statistic (H)", "h", stat,
            p_val, p_exact is not None, f"Groups = {k}, total N = {everything.size}", mean_ranks, sizes,
            mc.tie_corrected_variance(everything),
        )

    grid = _matched_rows(active)
    complete = grid[~np.isnan(grid).any(axis=1)]
    if len(complete) < 2 or k < 3:
        raise InvalidInputError("Friedman's test needs at least 3 columns and 2 complete rows.")
    if len(complete) < len(grid):
        ctx.warn("incompleteRows", f"Friedman's test uses complete rows only. {len(grid) - len(complete)} row(s) were left out.")
    ranked = np.apply_along_axis(sp_stats.rankdata, 1, complete)
    spread = float(((ranked - (k + 1) / 2.0) ** 2).sum())
    if spread == 0.0:
        raise InvalidInputError("All columns are tied within every row, so they cannot be ranked.")
    n = len(complete)
    sums = ranked.sum(0)
    stat = float((k - 1) * ((sums - n * (k + 1) / 2.0) ** 2).sum() / spread)
    p_exact = exact.friedman_exact(ranked)
    p_val = float(sp_stats.chi2.sf(stat, k - 1)) if p_exact is None else p_exact
    # Mean ranks differ with variance k(k+1)/(6n) for a pair; Pair weighting halves it per group.
    return _rank_result(
        ctx, active, method, options, alpha, model, "Friedman test", "Friedman statistic", "chi2", stat, p_val,
        p_exact is not None, f"Columns = {k}, complete rows = {n}", [float(v) / n for v in sums], [n] * k, k * (k + 1) / 12.0,
    )


def _variance_table(fit: repeated.Fit) -> dict[str, Any]:
    names = {
        "subject": "Subject", "rowBySubject": "Row factor × subject", "columnBySubject": "Column factor × subject",
    }
    rows = [[names[key], math.sqrt(value), value] for key, value in fit.variances.items()]
    rows.append(["Residual", math.sqrt(fit.residual_ms), fit.residual_ms])
    return make_table(
        "random_effects", "Random effects",
        [("source", "Random effect", "string"), ("sd", "SD", "float64"), ("variance", "Variance", "float64")], rows,
    )


def _rank_result(
    ctx, active, method, options, alpha, model, title, stat_name, key, stat, p_val, is_exact, note, mean_ranks, sizes, variance
) -> list[dict[str, Any]]:
    k = len(active)
    stars = significance_stars(p_val)
    records, table = [], mc.comparison_table([], method, alpha)
    if method != "none":
        pairs, _ = mc.choose_pairs([c.id for c in active], method, options)
        records, table = mc.dunn(
            [c.id for c in active], [c.title for c in active], mean_ranks, sizes, variance, pairs, alpha
        )
    ctx.report_progress(1.0)
    kind = "exact" if is_exact else "approximate"
    main = make_table(
        model, title,
        [("metric", "Parameter", "string"), ("value", "Value", "float64"), ("note", "Notes", "string")],
        [
            [stat_name, stat, None],
            ["df", float(k - 1), note],
            [f"P value ({kind})", p_val, stars],
        ],
    )
    ranks = make_table(
        "mean_ranks", "Mean ranks",
        [("group", "Group", "string"), ("n", "N", "int64"), ("meanRank", "Mean rank", "float64")],
        [[c.title, n, r] for c, n, r in zip(active, sizes, mean_ranks)],
    )
    scalars = clean_scalars(
        {
            "anova": {
                "model": model, key: stat, "df": k - 1, "pValue": p_val, "pValueMethod": kind,
                "significant": bool(p_val < alpha), "stars": stars,
            }
        }
    )
    return [
        {"id": "anova", "title": "ANOVA table", "scalars": scalars, "tables": [main, ranks]},
        {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": _mc_scalars(method, records), "tables": [table]},
        {"id": "variances", "title": "Variance & diagnostics", "scalars": {}, "tables": []},
    ]
