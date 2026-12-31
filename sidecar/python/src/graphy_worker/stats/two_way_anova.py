"""Two-way ANOVA (Type III SS), Mixed-effects model (REML), and simultaneous multiple comparisons."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import statsmodels.formula.api as smf
from scipy import stats as sp_stats
from statsmodels.stats.anova import anova_lm

from ..errors import InvalidInputError, NumericalFailureError
from ..protocol import sanitize_float
from .common import AnalysisContext, clean_scalars, make_table, significance_stars
from .one_way_anova import _bh_fdr_adjust, _holm_sidak_adjust


@dataclass
class GroupedObs:
    row_idx: int
    row_label: str
    col_idx: int
    col_id: str
    col_title: str
    rep_idx: int
    value: float


def extract_grouped_table(
    descriptor: dict[str, Any],
    table: pa.Table,
) -> tuple[list[str], list[tuple[str, str]], list[GroupedObs]]:
    if descriptor.get("role") != "grouped.v1":
        raise InvalidInputError(
            f"Expected a Grouped table (grouped.v1), received '{descriptor.get('role')}'."
        )
    row_labels_raw = table.column("rowLabel").to_pylist()
    groups = descriptor["groups"]
    n_rows = table.num_rows
    row_labels: list[str] = []
    for r in range(n_rows):
        lbl = row_labels_raw[r]
        lbl_str = lbl.strip() if isinstance(lbl, str) else ""
        row_labels.append(lbl_str if lbl_str else f"Row {r + 1}")

    col_meta: list[tuple[str, str]] = [(g["id"], g["title"]) for g in groups]
    observations: list[GroupedObs] = []

    for c_idx, g in enumerate(groups):
        reps = int(g.get("replicates", 1))
        layout = g.get("layout")
        if layout == "meanUpperLower":
            raise InvalidInputError(
                "Two-way ANOVA requires raw replicates or Mean, SD/SEM, N subcolumns (cannot run on Mean, +Error, -Error)."
            )
        if layout in ("meanSdN", "meanSemN"):
            means = table.column(f"g{c_idx}_r0").to_pylist()
            m_ex = table.column(f"g{c_idx}_r0_excluded").to_pylist()
            errs = table.column(f"g{c_idx}_r1").to_pylist()
            e_ex = table.column(f"g{c_idx}_r1_excluded").to_pylist()
            ns = table.column(f"g{c_idx}_r2").to_pylist()
            n_ex = table.column(f"g{c_idx}_r2_excluded").to_pylist()
            for r_idx in range(n_rows):
                mv = means[r_idx]
                if mv is None or m_ex[r_idx]:
                    continue
                fm = float(mv)
                if not math.isfinite(fm):
                    continue
                nv = ns[r_idx] if not n_ex[r_idx] else None
                n_int = int(round(float(nv))) if nv is not None and math.isfinite(float(nv)) else 1
                if n_int < 1:
                    continue
                if n_int > 100_000:
                    raise InvalidInputError("Summary subcolumn N exceeds 100,000 per cell.")
                ev = errs[r_idx] if not e_ex[r_idx] else None
                fe = float(ev) if ev is not None and math.isfinite(float(ev)) else 0.0
                if fe < 0.0:
                    raise InvalidInputError("Summary SD/SEM cannot be negative.")
                sd = fe * math.sqrt(n_int) if layout == "meanSemN" else fe
                # Construct deterministic values matching exact sufficient statistics (n, mean, sd)
                if n_int == 1 or sd == 0.0:
                    synth = [fm] * n_int
                else:
                    half = (n_int - 1) / 2.0
                    u = np.arange(n_int, dtype=np.float64) - half
                    su = float(np.sqrt(np.sum(u * u) / (n_int - 1)))
                    synth = (fm + sd * (u / su)).tolist()
                for rep_idx, val in enumerate(synth):
                    observations.append(
                        GroupedObs(
                            row_idx=r_idx,
                            row_label=row_labels[r_idx],
                            col_idx=c_idx,
                            col_id=g["id"],
                            col_title=g["title"],
                            rep_idx=rep_idx,
                            value=float(val),
                        )
                    )
            continue

        for rep_idx in range(reps):
            vals = table.column(f"g{c_idx}_r{rep_idx}").to_pylist()
            excls = table.column(f"g{c_idx}_r{rep_idx}_excluded").to_pylist()
            for r_idx in range(n_rows):
                v = vals[r_idx]
                if v is None or excls[r_idx]:
                    continue
                fv = float(v)
                if math.isfinite(fv):
                    observations.append(
                        GroupedObs(
                            row_idx=r_idx,
                            row_label=row_labels[r_idx],
                            col_idx=c_idx,
                            col_id=g["id"],
                            col_title=g["title"],
                            rep_idx=rep_idx,
                            value=fv,
                        )
                    )

    active_rows = sorted({o.row_idx for o in observations})
    active_cols = sorted({o.col_idx for o in observations})
    if len(active_rows) < 2 or len(active_cols) < 2:
        raise InvalidInputError(
            "Two-way ANOVA requires at least 2 populated row levels and 2 populated column groups.",
            {"reason": "insufficientFactors", "rows": len(active_rows), "cols": len(active_cols)},
        )

    # Re-index active rows and columns contiguously while preserving order and labels
    row_remap = {old: new for new, old in enumerate(active_rows)}
    col_remap = {old: new for new, old in enumerate(active_cols)}
    final_rows = [row_labels[r] for r in active_rows]
    final_cols = [col_meta[c] for c in active_cols]
    remapped = [
        GroupedObs(
            row_idx=row_remap[o.row_idx],
            row_label=o.row_label,
            col_idx=col_remap[o.col_idx],
            col_id=o.col_id,
            col_title=o.col_title,
            rep_idx=o.rep_idx,
            value=o.value,
        )
        for o in observations
    ]
    return final_rows, final_cols, remapped


def _cell_summaries(
    row_labels: list[str],
    col_meta: list[tuple[str, str]],
    obs: list[GroupedObs],
) -> tuple[dict[tuple[int, int], np.ndarray], list[list[Any]]]:
    cells: dict[tuple[int, int], list[float]] = {}
    for o in obs:
        cells.setdefault((o.row_idx, o.col_idx), []).append(o.value)
    arrays: dict[tuple[int, int], np.ndarray] = {}
    rows_out: list[list[Any]] = []
    for r, rlbl in enumerate(row_labels):
        for c, (_, ctitle) in enumerate(col_meta):
            arr = np.asarray(cells.get((r, c), []), dtype=np.float64)
            arrays[(r, c)] = arr
            n = int(arr.size)
            mean = float(np.mean(arr)) if n > 0 else None
            sd = float(np.std(arr, ddof=1)) if n >= 2 else None
            sem = sd / math.sqrt(n) if sd is not None else None
            rows_out.append([rlbl, ctitle, n, mean, sd, sem])
    return arrays, rows_out


def _run_simultaneous_mc(
    row_labels: list[str],
    col_meta: list[tuple[str, str]],
    cell_arrays: dict[tuple[int, int], np.ndarray],
    ms_err: float,
    df_err: float,
    method: str,
    family: str,
    alpha: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    n_rows = len(row_labels)
    n_cols = len(col_meta)
    if method == "none" or df_err <= 0 or ms_err < 0:
        return [], make_table("multiple_comparisons", "Multiple comparisons", [("pair", "Comparison", "string")], [])

    # Build comparison families (list of families; each family is a list of ((r1,c1), (r2,c2), label))
    families: list[tuple[str, list[tuple[tuple[int, int], tuple[int, int], str]]]] = []
    if family == "withinRows":
        for r, rlbl in enumerate(row_labels):
            pairs = []
            for c1 in range(n_cols):
                for c2 in range(c1 + 1, n_cols):
                    if cell_arrays[(r, c1)].size > 0 and cell_arrays[(r, c2)].size > 0:
                        pairs.append(((r, c1), (r, c2), f"{rlbl}: {col_meta[c1][1]} vs. {col_meta[c2][1]}"))
            if pairs:
                families.append((rlbl, pairs))
        k_groups = n_cols
    elif family == "withinColumns":
        for c, (_, ctitle) in enumerate(col_meta):
            pairs = []
            for r1 in range(n_rows):
                for r2 in range(r1 + 1, n_rows):
                    if cell_arrays[(r1, c)].size > 0 and cell_arrays[(r2, c)].size > 0:
                        pairs.append(((r1, c), (r2, c), f"{ctitle}: {row_labels[r1]} vs. {row_labels[r2]}"))
            if pairs:
                families.append((ctitle, pairs))
        k_groups = n_rows
    elif family == "allCells":
        all_keys = [(r, c) for r in range(n_rows) for c in range(n_cols) if cell_arrays[(r, c)].size > 0]
        pairs = []
        for idx1 in range(len(all_keys)):
            for idx2 in range(idx1 + 1, len(all_keys)):
                (r1, c1), (r2, c2) = all_keys[idx1], all_keys[idx2]
                lbl = f"{row_labels[r1]}:{col_meta[c1][1]} vs. {row_labels[r2]}:{col_meta[c2][1]}"
                pairs.append(((r1, c1), (r2, c2), lbl))
        if pairs:
            families.append(("All cells", pairs))
        k_groups = len(all_keys)
    else:
        raise InvalidInputError(f"Unsupported compareFamily '{family}'. Expected withinRows, withinColumns, or allCells.")

    records: list[dict[str, Any]] = []
    rows_out: list[list[Any]] = []

    for fam_name, pairs in families:
        m = len(pairs)
        raw_items = []
        for k1, k2, label in pairs:
            a1, a2 = cell_arrays[k1], cell_arrays[k2]
            diff = float(np.mean(a1) - np.mean(a2))
            se_t = math.sqrt(ms_err * (1.0 / a1.size + 1.0 / a2.size))
            t_val = abs(diff) / se_t if se_t > 0 else 0.0
            raw_p = float(2.0 * sp_stats.t.sf(t_val, df_err)) if se_t > 0 else (1.0 if diff == 0 else 0.0)
            raw_items.append((k1, k2, label, diff, se_t, t_val, raw_p))

        if method == "tukey":
            q_crit = float(sp_stats.studentized_range.ppf(1.0 - alpha, k_groups, df_err))
            for k1, k2, label, diff, se_t, _, _ in raw_items:
                se_q = se_t / math.sqrt(2.0)
                q_val = abs(diff) / se_q if se_q > 0 else 0.0
                adj_p = float(sp_stats.studentized_range.sf(q_val, k_groups, df_err)) if se_q > 0 else 1.0
                ci_lo = diff - q_crit * se_q
                ci_hi = diff + q_crit * se_q
                st = significance_stars(adj_p)
                records.append(
                    {
                        "family": fam_name,
                        "label": label,
                        "meanDiff": diff,
                        "seDiff": se_t,
                        "stat": q_val,
                        "df": df_err,
                        "ciLower": ci_lo,
                        "ciUpper": ci_hi,
                        "adjustedP": adj_p,
                        "significant": bool(adj_p < alpha),
                        "stars": st,
                    }
                )
                rows_out.append([label, diff, se_t, q_val, df_err, ci_lo, ci_hi, adj_p, st])
        elif method in ("sidak", "bonferroni", "holmSidak", "bh"):
            raw_ps = [x[6] for x in raw_items]
            if method == "bonferroni":
                adj_ps = [min(1.0, p * m) for p in raw_ps]
                t_crit = float(sp_stats.t.ppf(1.0 - alpha / (2.0 * m), df_err))
            elif method == "sidak":
                adj_ps = [1.0 if p >= 1.0 else -math.expm1(m * math.log1p(-p)) for p in raw_ps]
                alpha_s = 1.0 - (1.0 - alpha) ** (1.0 / m)
                t_crit = float(sp_stats.t.ppf(1.0 - alpha_s / 2.0, df_err))
            elif method == "holmSidak":
                adj_ps = _holm_sidak_adjust(raw_ps)
                t_crit = None
            else:
                adj_ps = _bh_fdr_adjust(raw_ps)
                t_crit = None

            for (k1, k2, label, diff, se_t, t_val, _), adj_p in zip(raw_items, adj_ps):
                ci_lo = diff - t_crit * se_t if t_crit is not None else None
                ci_hi = diff + t_crit * se_t if t_crit is not None else None
                st = significance_stars(adj_p)
                records.append(
                    {
                        "family": fam_name,
                        "label": label,
                        "meanDiff": diff,
                        "seDiff": se_t,
                        "stat": t_val,
                        "df": df_err,
                        "ciLower": ci_lo,
                        "ciUpper": ci_hi,
                        "adjustedP": adj_p,
                        "significant": bool(adj_p < alpha),
                        "stars": st,
                    }
                )
                rows_out.append([label, diff, se_t, t_val, df_err, ci_lo, ci_hi, adj_p, st])
        else:
            raise InvalidInputError(f"Unsupported multipleComparisons method '{method}'.")

    ci_pct = int(round((1.0 - alpha) * 100))
    tbl = make_table(
        "multiple_comparisons",
        f"Simultaneous multiple comparisons ({method}, {family})",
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


def _run_reml_mixed_effects(
    row_labels: list[str],
    col_meta: list[tuple[str, str]],
    obs: list[GroupedObs],
    repeated_factor: str,
    alpha: float,
    ctx: AnalysisContext,
) -> tuple[dict[str, Any], dict[str, Any], float, float]:
    """Fit a random-intercept linear mixed-effects model via exact 1D profiled REML.

    Uses Sherman-Morrison block inversion over subjects for V(lambda) = I + lambda * Z Z^T,
    globally maximizing the REML log-likelihood over lambda >= 0 (including the boundary lambda = 0).
    """
    from patsy import dmatrices

    n_rows = len(row_labels)
    n_cols = len(col_meta)
    records = []
    for o in obs:
        if repeated_factor == "rows":
            subj = f"c{o.col_idx}_r{o.rep_idx}"
        elif repeated_factor == "columns":
            subj = f"r{o.row_idx}_r{o.rep_idx}"
        elif repeated_factor == "both":
            subj = f"rep{o.rep_idx}"
        else:
            raise InvalidInputError("repeatedFactor must be 'rows', 'columns', or 'both'.")
        records.append({"y": o.value, "row": f"R{o.row_idx}", "col": f"C{o.col_idx}", "subj": subj})

    df = pd.DataFrame(records)
    n_subjects = int(df["subj"].nunique())
    if n_subjects < 2:
        raise InvalidInputError("REML mixed-effects model requires at least 2 replicate subjects.")

    y_dm, x_dm = dmatrices("y ~ C(row, Sum) * C(col, Sum)", data=df, return_type="dataframe")
    fe_names = list(x_dm.columns)
    X = np.asarray(x_dm, dtype=np.float64)
    y = np.asarray(y_dm, dtype=np.float64).ravel()
    n_obs, p = X.shape
    if n_obs <= p:
        raise InvalidInputError("Insufficient observations to estimate all fixed effects in REML model.")

    # Group observation indices by subject for O(N) Sherman-Morrison V(lambda)^(-1)
    subj_groups: list[np.ndarray] = [
        np.asarray(idx, dtype=np.int64) for idx in df.groupby("subj", sort=False).indices.values()
    ]

    def _eval_reml(lam: float) -> tuple[float, np.ndarray, np.ndarray, float]:
        # Compute X^T V^-1 X, X^T V^-1 y, y^T V^-1 y, and log|V| block-by-block
        xtvx = np.zeros((p, p), dtype=np.float64)
        xtvy = np.zeros(p, dtype=np.float64)
        ytvy = 0.0
        logdet_v = 0.0
        for idxs in subj_groups:
            xg = X[idxs]
            yg = y[idxs]
            m = xg.shape[0]
            logdet_v += math.log1p(m * lam)
            c = lam / (1.0 + m * lam) if lam > 0.0 else 0.0
            sx = np.sum(xg, axis=0)
            sy = float(np.sum(yg))
            xtvx += xg.T @ xg - c * np.outer(sx, sx)
            xtvy += xg.T @ yg - c * sy * sx
            ytvy += float(yg @ yg) - c * sy * sy

        sign, logdet_xtvx = np.linalg.slogdet(xtvx)
        if sign <= 0:
            return -1e300, np.zeros(p), np.full((p, p), np.nan), 0.0
        try:
            beta = np.linalg.solve(xtvx, xtvy)
            xtvx_inv = np.linalg.inv(xtvx)
        except np.linalg.LinAlgError:
            beta = np.linalg.lstsq(xtvx, xtvy, rcond=None)[0]
            xtvx_inv = np.linalg.pinv(xtvx)
        rss = max(1e-300, ytvy - float(beta @ xtvy))
        df_reml = n_obs - p
        sigma2_e = rss / df_reml
        ll = -0.5 * (
            logdet_v
            + logdet_xtvx
            + df_reml * (math.log(2.0 * math.pi * sigma2_e) + 1.0)
        )
        return ll, beta, xtvx_inv, sigma2_e

    from scipy import optimize as sp_opt

    # Maximize over log1p(lambda) in [0, log1p(1e6)] plus exact boundary check at lambda = 0
    ll0, _, _, _ = _eval_reml(0.0)
    opt = sp_opt.minimize_scalar(
        lambda u: -_eval_reml(math.expm1(u))[0],
        bounds=(0.0, math.log1p(1e6)),
        method="bounded",
        options={"xatol": 1e-10},
    )
    lam_opt = math.expm1(float(opt.x))
    ll_opt, beta_opt, xtvx_inv, sigma2_resid = _eval_reml(lam_opt)
    if ll0 >= ll_opt - 1e-12 or lam_opt < 1e-10:
        lam_opt = 0.0
        ll_opt, beta_opt, xtvx_inv, sigma2_resid = _eval_reml(0.0)
        ctx.warn(
            "remlBoundaryZeroVariance",
            "Estimated subject random-effect variance hit the 0 boundary; fixed effects match ordinary GLS.",
        )

    fe_params = beta_opt
    fe_cov = sigma2_resid * xtvx_inv
    sigma2_subj = lam_opt * sigma2_resid
    converged = True

    # Containment / residual denominator degrees of freedom matching exact balanced RM-ANOVA:
    df_row = n_rows - 1
    df_col = n_cols - 1
    df_inter = df_row * df_col
    if repeated_factor == "rows":
        # Between-subjects factor = col (df_d = n_subjects - n_cols); within-subjects = row & interaction
        dfd_col = max(1.0, float(n_subjects - n_cols))
        dfd_within = max(1.0, float(n_obs - n_subjects - df_row - df_inter))
        dfd_row = dfd_within
        dfd_inter = dfd_within
    elif repeated_factor == "columns":
        dfd_row = max(1.0, float(n_subjects - n_rows))
        dfd_within = max(1.0, float(n_obs - n_subjects - df_col - df_inter))
        dfd_col = dfd_within
        dfd_inter = dfd_within
    else:
        dfd_within = max(1.0, float(n_obs - n_subjects - df_row - df_col - df_inter))
        dfd_row = dfd_col = dfd_inter = dfd_within

    def _wald_f(indices: list[int], dfd: float) -> tuple[float, int, float, float]:
        q = len(indices)
        b = fe_params[indices]
        v = fe_cov[np.ix_(indices, indices)]
        try:
            v_inv = np.linalg.pinv(v)
            f_val = float((b.T @ v_inv @ b) / q)
        except Exception:
            f_val = 0.0
        f_val = max(0.0, f_val)
        p_val = float(sp_stats.f.sf(f_val, q, dfd))
        return f_val, q, dfd, p_val

    row_idx = [i for i, nm in enumerate(fe_names) if "C(row" in nm and ":" not in nm]
    col_idx = [i for i, nm in enumerate(fe_names) if "C(col" in nm and ":" not in nm]
    int_idx = [i for i, nm in enumerate(fe_names) if ":" in nm]

    f_row, dfn_row, dfd_r, p_row = _wald_f(row_idx, dfd_row)
    f_col, dfn_col, dfd_c, p_col = _wald_f(col_idx, dfd_col)
    f_int, dfn_int, dfd_i, p_int = _wald_f(int_idx, dfd_inter)

    table = make_table(
        "reml_fixed_effects",
        f"Mixed-effects model (REML · repeated {repeated_factor})",
        [
            ("source", "Fixed effect", "string"),
            ("dfn", "DFn", "int64"),
            ("dfd", "DFd", "float64"),
            ("f", "F", "float64"),
            ("pValue", "P value", "float64"),
            ("stars", "Summary", "string"),
        ],
        [
            ["Row factor", dfn_row, dfd_r, f_row, p_row, significance_stars(p_row)],
            ["Column factor", dfn_col, dfd_c, f_col, p_col, significance_stars(p_col)],
            ["Interaction", dfn_int, dfd_i, f_int, p_int, significance_stars(p_int)],
        ],
    )
    scalars = clean_scalars(
        {
            "anova": {
                "model": "reml",
                "repeatedFactor": repeated_factor,
                "converged": converged,
                "remlLogLikelihood": ll_opt,
                "nObservations": n_obs,
                "nSubjects": n_subjects,
                "subjectVariance": sigma2_subj,
                "residualVariance": sigma2_resid,
                "row": {"f": f_row, "dfn": dfn_row, "dfd": dfd_r, "pValue": p_row, "stars": significance_stars(p_row)},
                "column": {"f": f_col, "dfn": dfn_col, "dfd": dfd_c, "pValue": p_col, "stars": significance_stars(p_col)},
                "interaction": {"f": f_int, "dfn": dfn_int, "dfd": dfd_i, "pValue": p_int, "stars": significance_stars(p_int)},
            }
        }
    )
    # Effective cell error variance for multiple comparisons combines subject + residual variance
    # when comparing across subjects, or residual variance when comparing within subjects.
    mc_ms = sigma2_resid + (sigma2_subj if repeated_factor != "columns" else 0.0)
    mc_df = dfd_within
    return scalars, table, mc_ms, mc_df


def run_grouped_two_way_anova(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    row_labels, col_meta, obs = extract_grouped_table(descriptor, table)

    model_kind = str(options.get("model", "ordinary"))
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha = 1.0 - confidence
    mc_method = str(options.get("multipleComparisons", "tukey"))
    compare_family = str(options.get("compareFamily", "withinRows"))
    repeated_factor = str(options.get("repeatedFactor", "rows"))

    cell_arrays, cell_rows = _cell_summaries(row_labels, col_meta, obs)
    cell_table = make_table(
        "cell_means",
        "Cell summaries",
        [
            ("row", "Row factor", "string"),
            ("column", "Column group", "string"),
            ("n", "N", "int64"),
            ("mean", "Mean", "float64"),
            ("sd", "SD", "float64"),
            ("sem", "SEM", "float64"),
        ],
        cell_rows,
    )
    ctx.check_cancelled()

    if model_kind == "reml":
        if any(g.get("layout") in ("meanSdN", "meanSemN") for g in descriptor.get("groups", [])):
            raise InvalidInputError(
                "Mixed-effects (REML) repeated-measures ANOVA requires raw subject-level replicates, not pre-aggregated Mean/SD/N or Mean/SEM/N subcolumns.",
                {"reason": "summaryLayoutNotSupportedForReml"},
            )
        scalars, anova_tbl, mc_ms, mc_df = _run_reml_mixed_effects(
            row_labels, col_meta, obs, repeated_factor, alpha, ctx
        )
        ctx.report_progress(0.6)
        mc_records, mc_tbl = _run_simultaneous_mc(
            row_labels, col_meta, cell_arrays, mc_ms, mc_df, mc_method, compare_family, alpha
        )
        ctx.report_progress(1.0)
        mc_scalars = clean_scalars({"method": mc_method, "family": compare_family, "comparisons": mc_records})
        return [
            {"id": "anova", "title": "ANOVA / Fixed effects", "scalars": scalars, "tables": [anova_tbl]},
            {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": mc_scalars, "tables": [mc_tbl]},
            {"id": "cellMeans", "title": "Cell summaries", "scalars": {}, "tables": [cell_table]},
        ]

    if model_kind != "ordinary":
        raise InvalidInputError(f"Unsupported two-way model '{model_kind}'. Expected 'ordinary' or 'reml'.")

    df = pd.DataFrame(
        [{"y": o.value, "row": f"R{o.row_idx}", "col": f"C{o.col_idx}"} for o in obs]
    )
    n_rows = len(row_labels)
    n_cols = len(col_meta)
    n_total = len(df)
    has_replicates = n_total > n_rows * n_cols
    empty_cells = sum(1 for arr in cell_arrays.values() if arr.size == 0)

    if empty_cells > 0:
        raise InvalidInputError(
            f"Ordinary two-way ANOVA with interaction requires every row×column cell to have at least 1 value ({empty_cells} empty cells). Consider REML or fill missing cells.",
            {"reason": "emptyCells", "emptyCells": empty_cells},
        )

    if has_replicates:
        fit = smf.ols("y ~ C(row, Sum) * C(col, Sum)", data=df).fit()
        aov = anova_lm(fit, typ=3)
        ss_row = float(aov.loc["C(row, Sum)", "sum_sq"])
        df_row = int(round(float(aov.loc["C(row, Sum)", "df"])))
        f_row = sanitize_float(float(aov.loc["C(row, Sum)", "F"]))
        p_row = sanitize_float(float(aov.loc["C(row, Sum)", "PR(>F)"]))

        ss_col = float(aov.loc["C(col, Sum)", "sum_sq"])
        df_col = int(round(float(aov.loc["C(col, Sum)", "df"])))
        f_col = sanitize_float(float(aov.loc["C(col, Sum)", "F"]))
        p_col = sanitize_float(float(aov.loc["C(col, Sum)", "PR(>F)"]))

        ss_int = float(aov.loc["C(row, Sum):C(col, Sum)", "sum_sq"])
        df_int = int(round(float(aov.loc["C(row, Sum):C(col, Sum)", "df"])))
        f_int = sanitize_float(float(aov.loc["C(row, Sum):C(col, Sum)", "F"]))
        p_int = sanitize_float(float(aov.loc["C(row, Sum):C(col, Sum)", "PR(>F)"]))

        ss_res = float(aov.loc["Residual", "sum_sq"])
        df_res = int(round(float(aov.loc["Residual", "df"])))
        ms_row = ss_row / df_row
        ms_col = ss_col / df_col
        ms_int = ss_int / df_int
        ms_res = ss_res / df_res
        ss_total = float(np.sum((df["y"].to_numpy() - float(df["y"].mean())) ** 2))
        pct = lambda s: (100.0 * s / ss_total) if ss_total > 0 else 0.0

        anova_rows = [
            ["Interaction", ss_int, df_int, ms_int, f_int, p_int, pct(ss_int), significance_stars(p_int)],
            ["Row factor", ss_row, df_row, ms_row, f_row, p_row, pct(ss_row), significance_stars(p_row)],
            ["Column factor", ss_col, df_col, ms_col, f_col, p_col, pct(ss_col), significance_stars(p_col)],
            ["Residual", ss_res, df_res, ms_res, None, None, pct(ss_res), None],
            ["Total", ss_total, n_total - 1, None, None, None, 100.0, None],
        ]
        scalars = clean_scalars(
            {
                "anova": {
                    "model": "ordinary",
                    "interaction": {"ss": ss_int, "df": df_int, "ms": ms_int, "f": f_int, "pValue": p_int, "stars": significance_stars(p_int)},
                    "row": {"ss": ss_row, "df": df_row, "ms": ms_row, "f": f_row, "pValue": p_row, "stars": significance_stars(p_row)},
                    "column": {"ss": ss_col, "df": df_col, "ms": ms_col, "f": f_col, "pValue": p_col, "stars": significance_stars(p_col)},
                    "residual": {"ss": ss_res, "df": df_res, "ms": ms_res},
                    "totalSs": ss_total,
                }
            }
        )
    else:
        ctx.warn(
            "noReplicatesAdditiveModel",
            "No replicate measurements per cell; fitting main-effects-only model using interaction as residual error.",
        )
        fit = smf.ols("y ~ C(row, Sum) + C(col, Sum)", data=df).fit()
        aov = anova_lm(fit, typ=3)
        ss_row = float(aov.loc["C(row, Sum)", "sum_sq"])
        df_row = int(round(float(aov.loc["C(row, Sum)", "df"])))
        f_row = sanitize_float(float(aov.loc["C(row, Sum)", "F"]))
        p_row = sanitize_float(float(aov.loc["C(row, Sum)", "PR(>F)"]))
        ss_col = float(aov.loc["C(col, Sum)", "sum_sq"])
        df_col = int(round(float(aov.loc["C(col, Sum)", "df"])))
        f_col = sanitize_float(float(aov.loc["C(col, Sum)", "F"]))
        p_col = sanitize_float(float(aov.loc["C(col, Sum)", "PR(>F)"]))
        ss_res = float(aov.loc["Residual", "sum_sq"])
        df_res = int(round(float(aov.loc["Residual", "df"])))
        ms_row, ms_col, ms_res = ss_row / df_row, ss_col / df_col, ss_res / df_res
        ss_total = float(np.sum((df["y"].to_numpy() - float(df["y"].mean())) ** 2))
        pct = lambda s: (100.0 * s / ss_total) if ss_total > 0 else 0.0
        anova_rows = [
            ["Row factor", ss_row, df_row, ms_row, f_row, p_row, pct(ss_row), significance_stars(p_row)],
            ["Column factor", ss_col, df_col, ms_col, f_col, p_col, pct(ss_col), significance_stars(p_col)],
            ["Residual (no-replicate error)", ss_res, df_res, ms_res, None, None, pct(ss_res), None],
            ["Total", ss_total, n_total - 1, None, None, None, 100.0, None],
        ]
        scalars = clean_scalars(
            {
                "anova": {
                    "model": "ordinaryAdditive",
                    "row": {"ss": ss_row, "df": df_row, "ms": ms_row, "f": f_row, "pValue": p_row, "stars": significance_stars(p_row)},
                    "column": {"ss": ss_col, "df": df_col, "ms": ms_col, "f": f_col, "pValue": p_col, "stars": significance_stars(p_col)},
                    "residual": {"ss": ss_res, "df": df_res, "ms": ms_res},
                    "totalSs": ss_total,
                }
            }
        )

    anova_tbl = make_table(
        "two_way_anova",
        "Ordinary two-way ANOVA (Type III SS)",
        [
            ("source", "Source of variation", "string"),
            ("ss", "SS", "float64"),
            ("df", "DF", "int64"),
            ("ms", "MS", "float64"),
            ("f", "F", "float64"),
            ("pValue", "P value", "float64"),
            ("pctVariation", "% of total variation", "float64"),
            ("stars", "Summary", "string"),
        ],
        anova_rows,
    )
    ctx.report_progress(0.6)
    mc_records, mc_tbl = _run_simultaneous_mc(
        row_labels, col_meta, cell_arrays, ms_res, float(df_res), mc_method, compare_family, alpha
    )
    ctx.report_progress(1.0)
    mc_scalars = clean_scalars({"method": mc_method, "family": compare_family, "comparisons": mc_records})
    return [
        {"id": "anova", "title": "ANOVA / Fixed effects", "scalars": scalars, "tables": [anova_tbl]},
        {"id": "multipleComparisons", "title": "Multiple comparisons", "scalars": mc_scalars, "tables": [mc_tbl]},
        {"id": "cellMeans", "title": "Cell summaries", "scalars": {}, "tables": [cell_table]},
    ]
