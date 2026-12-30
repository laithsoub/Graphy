"""Nested t test and nested one-way ANOVA via exact 1D profiled REML hierarchical mixed-effects model."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import optimize, stats as sp_stats

from ..errors import InvalidInputError
from .common import AnalysisContext, clean_scalars, make_table, significance_stars


def _eval_nested_reml(
    gamma: float,
    clusters: list[tuple[int, np.ndarray]],
    k_groups: int,
) -> tuple[float, float, float, np.ndarray, np.ndarray]:
    """
    Exact profiled REML objective for y_{ijk} = mu_i + b_{ij} + e_{ijk}, where
    b_{ij} ~ N(0, sigma_sub^2), e_{ijk} ~ N(0, sigma_res^2), gamma = sigma_sub^2 / sigma_res^2 >= 0.
    Returns (neg_2_reml_ll, sigma_res2, sigma_sub2, group_means_gls, group_var_gls).
    """
    n_tot = sum(int(vals.size) for _, vals in clusters)
    df_reml = n_tot - k_groups
    if df_reml <= 0:
        raise InvalidInputError("Not enough nested observations for REML estimation.")

    # Within each cluster (g, y_c) with size n_c:
    # V_c = sigma_res^2 * (I + gamma * 11^T), det(V_c / sigma_res^2) = 1 + n_c * gamma
    # 1^T V_c^-1 1 = n_c / (1 + n_c * gamma) = w_c
    sum_w = np.zeros(k_groups, dtype=np.float64)
    sum_wy = np.zeros(k_groups, dtype=np.float64)
    log_det_v = 0.0
    ss_within_clusters = 0.0
    cluster_info: list[tuple[int, float, float]] = []

    for g, vals in clusters:
        nc = float(vals.size)
        ybar = float(np.mean(vals))
        ss_within_clusters += float(np.sum((vals - ybar) ** 2))
        denom = 1.0 + nc * gamma
        log_det_v += math.log(denom)
        w = nc / denom
        sum_w[g] += w
        sum_wy[g] += w * ybar
        cluster_info.append((g, w, ybar))

    mu = sum_wy / sum_w  # GLS group means
    quad = ss_within_clusters
    for g, w, ybar in cluster_info:
        quad += w * (ybar - mu[g]) ** 2

    sigma_res2 = max(1e-18, quad / df_reml)
    sigma_sub2 = gamma * sigma_res2
    log_det_xvx = float(np.sum(np.log(sum_w)))

    # -2 * REML log-likelihood (up to additive constant)
    neg2ll = df_reml * math.log(sigma_res2) + log_det_v + log_det_xvx + df_reml
    var_mu = sigma_res2 / sum_w
    return neg2ll, sigma_res2, sigma_sub2, mu, var_mu


def _satterthwaite_df(
    clusters: list[tuple[int, np.ndarray]],
    k_groups: int,
    sigma_sub2: float,
    sigma_res2: float,
) -> float:
    """
    Effective denominator DF for the fixed group effect using Satterthwaite approximation
    for the cluster-level mean squares (exact M - K when balanced, and smoothly adapts when
    subcolumn sizes differ or sigma_sub^2 approaches the boundary).
    """
    m_clusters = len(clusters)
    n_tot = sum(int(v.size) for _, v in clusters)
    df_cluster = max(1.0, float(m_clusters - k_groups))
    df_resid = max(1.0, float(n_tot - m_clusters))

    # Effective per-cluster sample size n0 (Sokal & Rohlf / Snedecor-Cochran)
    n_by_group = [0] * k_groups
    sum_n2_by_group = [0.0] * k_groups
    for g, v in clusters:
        n_by_group[g] += int(v.size)
        sum_n2_by_group[g] += float(v.size) ** 2
    denom = float(m_clusters - k_groups)
    if denom > 0 and all(ng > 0 for ng in n_by_group):
        n0 = (n_tot - sum(s2 / ng for s2, ng in zip(sum_n2_by_group, n_by_group))) / denom
    else:
        n0 = n_tot / max(1, m_clusters)
    n0 = max(1.0, n0)

    # Satterthwaite combination of MS_sub (= sigma_res^2 + n0 * sigma_sub^2) and MS_res
    ms_sub = sigma_res2 + n0 * sigma_sub2
    if sigma_sub2 <= 1e-12 * max(1.0, sigma_res2):
        # Boundary singular fit: subcolumn random effect is zero; pool residual DF
        return float(n_tot - k_groups)

    # Check if design is perfectly balanced
    sizes = {int(v.size) for _, v in clusters}
    if len(sizes) == 1:
        return df_cluster

    # General Satterthwaite approximation for variance of group-mean contrast
    gamma = sigma_sub2 / max(1e-18, sigma_res2)
    weights = np.array([v.size / (1.0 + v.size * gamma) for _, v in clusters], dtype=np.float64)
    # Effective degrees of freedom bounded between df_cluster and n_tot - k_groups
    w_var_num = (ms_sub ** 2)
    w_var_den = (ms_sub ** 2) / df_cluster + ((n0 - 1.0) * sigma_res2 / n0) ** 2 / df_resid
    eff_df = w_var_num / max(1e-18, w_var_den)
    return float(min(float(n_tot - k_groups), max(1.0, eff_df)))


def run_nested_analyze(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    if descriptor.get("role") != "nested.v1":
        raise InvalidInputError(f"Expected nested.v1 table, got '{descriptor.get('role')}'.")

    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha = 1.0 - confidence
    ci_pct = int(round(confidence * 100))
    mc_method = str(options.get("multipleComparisons", "tukey"))
    if mc_method not in ("tukey", "sidak", "none"):
        raise InvalidInputError("multipleComparisons must be 'tukey', 'sidak', or 'none'.")

    group_descs: list[dict[str, Any]] = list(descriptor["groups"])
    active_groups: list[tuple[int, str, str, list[tuple[int, np.ndarray]]]] = []
    for g_idx, g in enumerate(group_descs):
        subs = int(g.get("replicates", 1))
        group_clusters: list[tuple[int, np.ndarray]] = []
        for s_idx in range(subs):
            vals_raw = table.column(f"g{g_idx}_s{s_idx}").to_pylist()
            excl_raw = table.column(f"g{g_idx}_s{s_idx}_excluded").to_pylist()
            clean = [
                float(v)
                for v, ex in zip(vals_raw, excl_raw)
                if v is not None and not ex and math.isfinite(float(v))
            ]
            if clean:
                group_clusters.append((s_idx, np.asarray(clean, dtype=np.float64)))
        if group_clusters:
            active_groups.append((g_idx, g["id"], g["title"], group_clusters))

    k_groups = len(active_groups)
    if k_groups < 2:
        raise InvalidInputError("Nested analysis requires at least 2 populated groups.")

    clusters_flat: list[tuple[int, np.ndarray]] = []
    for idx, (_, _, _, g_clusters) in enumerate(active_groups):
        for _, arr in g_clusters:
            clusters_flat.append((idx, arr))

    m_clusters = len(clusters_flat)
    n_tot = sum(int(arr.size) for _, arr in clusters_flat)
    if m_clusters <= k_groups:
        raise InvalidInputError(
            "Nested analysis requires more populated subcolumns (clusters) than groups."
        )

    # 1D profiled REML optimization over log(gamma) + exact boundary check at gamma = 0
    neg2_0, sres2_0, ssub2_0, mu_0, vmu_0 = _eval_nested_reml(0.0, clusters_flat, k_groups)

    def obj_log_gamma(lg: float) -> float:
        return _eval_nested_reml(math.exp(lg), clusters_flat, k_groups)[0]

    # Coarse grid + bounded Brent search on log(gamma) in [-16, 16]
    grid = np.linspace(-12.0, 12.0, 49)
    grid_vals = [obj_log_gamma(float(g)) for g in grid]
    best_i = int(np.argmin(grid_vals))
    lo_b = float(grid[max(0, best_i - 2)])
    hi_b = float(grid[min(len(grid) - 1, best_i + 2)])
    opt = optimize.minimize_scalar(obj_log_gamma, bounds=(lo_b, hi_b), method="bounded")
    gamma_opt = math.exp(float(opt.x))
    neg2_opt, sres2_opt, ssub2_opt, mu_opt, vmu_opt = _eval_nested_reml(gamma_opt, clusters_flat, k_groups)

    singular_fit = False
    if neg2_0 <= neg2_opt + 1e-10 or ssub2_opt <= 1e-12 * max(1.0, sres2_opt):
        singular_fit = True
        gamma_hat = 0.0
        sigma_res2, sigma_sub2, mu_hat, var_mu = sres2_0, 0.0, mu_0, vmu_0
        ctx.warn(
            "singularFit",
            "Estimated subcolumn variance component is 0 (singular boundary fit); subcolumn variance was clamped to 0.",
        )
    else:
        gamma_hat = gamma_opt
        sigma_res2, sigma_sub2, mu_hat, var_mu = sres2_opt, ssub2_opt, mu_opt, vmu_opt

    icc = sigma_sub2 / (sigma_sub2 + sigma_res2) if (sigma_sub2 + sigma_res2) > 0 else 0.0
    df_den = _satterthwaite_df(clusters_flat, k_groups, sigma_sub2, sigma_res2)
    df_num = k_groups - 1

    # Wald F statistic for H0: mu_0 = mu_1 = ... = mu_{K-1}
    inv_var = 1.0 / np.maximum(1e-18, var_mu)
    grand_mu = float(np.sum(inv_var * mu_hat) / np.sum(inv_var))
    chi2_wald = float(np.sum(inv_var * (mu_hat - grand_mu) ** 2))
    f_stat = chi2_wald / df_num
    p_omnibus = float(sp_stats.f.sf(max(0.0, f_stat), df_num, df_den))
    stars_omnibus = significance_stars(p_omnibus)

    summary_rows: list[list[Any]] = []
    summary_scalars: dict[str, Any] = {
        "nObservations": n_tot,
        "nClusters": m_clusters,
        "nGroups": k_groups,
        "fStatistic": f_stat,
        "dfNum": df_num,
        "dfDen": df_den,
        "pValue": p_omnibus,
        "stars": stars_omnibus,
        "varianceSubcolumn": sigma_sub2,
        "varianceResidual": sigma_res2,
        "sdSubcolumn": math.sqrt(sigma_sub2),
        "sdResidual": math.sqrt(sigma_res2),
        "icc": icc,
        "singularFit": singular_fit,
        "gamma": gamma_hat,
    }

    if k_groups == 2:
        diff = float(mu_hat[1] - mu_hat[0])
        se_diff = math.sqrt(float(var_mu[0] + var_mu[1]))
        t_stat = diff / se_diff if se_diff > 0 else 0.0
        p_t = float(2.0 * sp_stats.t.sf(abs(t_stat), df_den))
        t_crit = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df_den))
        ci_lo = diff - t_crit * se_diff
        ci_hi = diff + t_crit * se_diff
        summary_rows.extend(
            [
                ["Nested t test (REML)", t_stat, df_den, p_t, significance_stars(p_t)],
                [f"Difference ({active_groups[1][2]} − {active_groups[0][2]})", diff, None, None, f"SE = {se_diff:.4g}, {ci_pct}% CI [{ci_lo:.4g}, {ci_hi:.4g}]"],
            ]
        )
        summary_scalars.update(
            {
                "tStatistic": t_stat,
                "difference": diff,
                "seDifference": se_diff,
                "ciLower": ci_lo,
                "ciUpper": ci_hi,
                "test": {
                    "columnA": active_groups[0][2],
                    "columnB": active_groups[1][2],
                    "pValue": p_t,
                    "stars": significance_stars(p_t),
                },
            }
        )
    else:
        summary_rows.append(
            ["Nested one-way ANOVA (REML fixed effect)", f_stat, df_den, p_omnibus, stars_omnibus]
        )
        summary_scalars["test"] = {"pValue": p_omnibus, "stars": stars_omnibus}

    for idx, (_, gid, gtitle, g_clusters) in enumerate(active_groups):
        n_g = sum(int(a.size) for _, a in g_clusters)
        se_g = math.sqrt(float(var_mu[idx]))
        summary_rows.append(
            [f"Group mean: {gtitle}", float(mu_hat[idx]), float(len(g_clusters)), None, f"N = {n_g}, SE = {se_g:.4g}"]
        )

    # Pairwise multiple comparisons
    comp_rows: list[list[Any]] = []
    comp_scalars: dict[str, Any] = {}
    pairs = [(i, j) for i in range(k_groups) for j in range(i + 1, k_groups)]
    m_pairs = len(pairs)

    if mc_method != "none" and m_pairs > 0:
        for i, j in pairs:
            orig_i, _, title_i, _ = active_groups[i]
            orig_j, _, title_j, _ = active_groups[j]
            diff = float(mu_hat[i] - mu_hat[j])
            se_d = math.sqrt(float(var_mu[i] + var_mu[j]))
            t_abs = abs(diff) / se_d if se_d > 0 else 0.0
            raw_p = float(2.0 * sp_stats.t.sf(t_abs, df_den))

            if mc_method == "tukey" and k_groups >= 3:
                q_stat = t_abs * math.sqrt(2.0)
                adj_p = float(sp_stats.studentized_range.sf(q_stat, k_groups, df_den))
                q_crit = float(sp_stats.studentized_range.ppf(1.0 - alpha, k_groups, df_den))
                half = (q_crit / math.sqrt(2.0)) * se_d
            elif mc_method == "sidak":
                adj_p = min(1.0, 1.0 - (1.0 - raw_p) ** m_pairs)
                alpha_sid = 1.0 - (1.0 - alpha) ** (1.0 / m_pairs)
                t_crit = float(sp_stats.t.ppf(1.0 - alpha_sid / 2.0, df_den))
                half = t_crit * se_d
            else:
                adj_p = raw_p
                t_crit = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df_den))
                half = t_crit * se_d

            stars = significance_stars(adj_p)
            lbl = f"{title_i} vs. {title_j}"
            key = f"{orig_i}_vs_{orig_j}"
            comp_rows.append([lbl, diff, se_d, diff - half, diff + half, raw_p, adj_p, stars])
            comp_scalars[key] = {
                "label": lbl,
                "groupA": orig_i,
                "groupB": orig_j,
                "meanDiff": diff,
                "se": se_d,
                "pValue": raw_p,
                "adjustedP": adj_p,
                "stars": stars,
            }

    # Variance components & per-cluster summaries
    total_v = sigma_sub2 + sigma_res2
    var_rows = [
        ["Subcolumn (random intercept)", sigma_sub2, math.sqrt(sigma_sub2), (sigma_sub2 / total_v * 100.0) if total_v > 0 else 0.0],
        ["Residual (within subcolumn)", sigma_res2, math.sqrt(sigma_res2), (sigma_res2 / total_v * 100.0) if total_v > 0 else 0.0],
        ["Total variance (ICC = % subcolumn)", total_v, math.sqrt(total_v), 100.0],
    ]
    cluster_rows = []
    for _, _, gtitle, g_clusters in active_groups:
        for s_idx, arr in g_clusters:
            sd_v = float(np.std(arr, ddof=1)) if arr.size >= 2 else 0.0
            cluster_rows.append([gtitle, f"{gtitle}:{s_idx + 1}", int(arr.size), float(np.mean(arr)), sd_v])

    summary_tbl = make_table(
        "nested_summary",
        "Hierarchical mixed-effects (REML) summary",
        [
            ("item", "Test / Group", "string"),
            ("value", "Statistic / Mean", "float64"),
            ("dfOrClusters", "DF / Subcolumns", "float64"),
            ("pValue", "P value", "float64"),
            ("summary", "Summary / Details", "string"),
        ],
        summary_rows,
    )
    comp_tbl = make_table(
        "nested_comparisons",
        f"Multiple comparisons ({mc_method})",
        [
            ("comparison", "Comparison", "string"),
            ("diff", "Mean diff", "float64"),
            ("se", "SE of diff", "float64"),
            ("ciLo", f"{ci_pct}% CI lo", "float64"),
            ("ciHi", f"{ci_pct}% CI hi", "float64"),
            ("pValue", "Unadjusted P", "float64"),
            ("adjustedP", "Adjusted P", "float64"),
            ("stars", "Summary", "string"),
        ],
        comp_rows,
    )
    var_tbl = make_table(
        "nested_variance_components",
        "Variance components (REML)",
        [
            ("component", "Component", "string"),
            ("variance", "Variance", "float64"),
            ("sd", "SD", "float64"),
            ("pctTotal", "% of total", "float64"),
        ],
        var_rows,
    )
    cluster_tbl = make_table(
        "nested_clusters",
        "Subcolumn (cluster) summaries",
        [
            ("group", "Group", "string"),
            ("subcolumn", "Subcolumn", "string"),
            ("n", "N", "int64"),
            ("mean", "Mean", "float64"),
            ("sd", "SD", "float64"),
        ],
        cluster_rows,
    )

    return [
        {"id": "summary", "title": "Hierarchical REML summary", "scalars": clean_scalars(summary_scalars), "tables": [summary_tbl]},
        {
            "id": "comparisons",
            "title": "Multiple comparisons",
            "scalars": clean_scalars({"comparisons": comp_scalars}),
            "tables": [comp_tbl],
        },
        {
            "id": "varianceComponents",
            "title": "Variance components & clusters",
            "scalars": clean_scalars({"varianceSubcolumn": sigma_sub2, "varianceResidual": sigma_res2, "icc": icc}),
            "tables": [var_tbl, cluster_tbl],
        },
    ]
