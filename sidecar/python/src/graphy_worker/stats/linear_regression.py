"""Simple linear regression, replicates lack-of-fit, runs test, bands, and ANCOVA slope comparison."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import stats as sp_stats

from ..errors import InvalidInputError, NumericalFailureError
from ..protocol import encode_result_table_arrow, sanitize_float
from .common import AnalysisContext, clean_scalars, make_table, significance_stars


@dataclass
class XySeriesData:
    id: str
    title: str
    x: np.ndarray
    y: np.ndarray
    row_ids: list[str]
    n_excluded: int


def extract_xy_table(
    descriptor: dict[str, Any],
    table: pa.Table,
    *,
    replicates_mode: str = "individual",
) -> list[XySeriesData]:
    if descriptor.get("role") != "xy.v1":
        raise InvalidInputError(
            f"Expected an XY table (xy.v1), received '{descriptor.get('role')}'."
        )
    if replicates_mode not in ("individual", "means"):
        raise InvalidInputError("replicatesMode must be 'individual' or 'means'.")

    row_ids = table.column("rowId").to_pylist()
    x_col = table.column("x")
    # Convert Date32 to numeric days since epoch if needed
    if pa.types.is_date32(x_col.type):
        x_raw = [None if v is None else float(v) for v in x_col.cast(pa.int32()).to_pylist()]
    else:
        x_raw = x_col.to_pylist()
    x_excl = table.column("xExcluded").to_pylist()

    out: list[XySeriesData] = []
    for s_idx, s in enumerate(descriptor["series"]):
        reps = int(s.get("replicates", 1))
        layout = s.get("layout")
        is_summary = layout in ("meanSdN", "meanSemN", "meanUpperLower")
        y_cols = [table.column(f"y{s_idx}_r{j}").to_pylist() for j in range(reps)]
        y_excls = [table.column(f"y{s_idx}_r{j}_excluded").to_pylist() for j in range(reps)]

        xs: list[float] = []
        ys: list[float] = []
        rids: list[str] = []
        n_excl = 0

        for r in range(table.num_rows):
            xv = x_raw[r]
            if xv is None or x_excl[r]:
                if x_excl[r]:
                    n_excl += 1 if is_summary else sum(1 for j in range(reps) if y_cols[j][r] is not None)
                continue
            fx = float(xv)
            if not math.isfinite(fx):
                continue

            if is_summary:
                yv = y_cols[0][r] if reps >= 1 else None
                if yv is None:
                    continue
                if y_excls[0][r]:
                    n_excl += 1
                    continue
                fy = float(yv)
                if math.isfinite(fy):
                    xs.append(fx)
                    ys.append(fy)
                    rids.append(row_ids[r])
                continue

            row_vals: list[float] = []
            for j in range(reps):
                yv = y_cols[j][r]
                if yv is None:
                    continue
                if y_excls[j][r]:
                    n_excl += 1
                    continue
                fy = float(yv)
                if math.isfinite(fy):
                    row_vals.append(fy)

            if not row_vals:
                continue
            if replicates_mode == "means":
                xs.append(fx)
                ys.append(float(np.mean(row_vals)))
                rids.append(row_ids[r])
            else:
                for fy in row_vals:
                    xs.append(fx)
                    ys.append(fy)
                    rids.append(row_ids[r])

        out.append(
            XySeriesData(
                id=s["id"],
                title=s["title"],
                x=np.asarray(xs, dtype=np.float64),
                y=np.asarray(ys, dtype=np.float64),
                row_ids=rids,
                n_excluded=n_excl,
            )
        )
    return out


def runs_test_residuals(x: np.ndarray, residuals: np.ndarray) -> tuple[int | None, float | None]:
    """Wald-Wolfowitz runs test on signs of residuals ordered by X (Prism departure from model)."""
    order = np.argsort(x, kind="mergesort")
    r_ord = residuals[order]
    signs = [1 if v > 0 else (-1 if v < 0 else 0) for v in r_ord]
    nonzero = [s for s in signs if s != 0]
    n_pos = sum(1 for s in nonzero if s > 0)
    n_neg = sum(1 for s in nonzero if s < 0)
    if n_pos < 2 or n_neg < 2:
        return None, None
    runs = 1 + sum(1 for a, b in zip(nonzero, nonzero[1:]) if a != b)
    n = n_pos + n_neg
    mean_r = 1.0 + (2.0 * n_pos * n_neg) / n
    var_r = (2.0 * n_pos * n_neg * (2.0 * n_pos * n_neg - n)) / (n * n * (n - 1.0))
    if var_r <= 0.0:
        return runs, None
    # One-tailed p-value for too few runs (systematic curvature), matching Prism
    z = (runs - mean_r + 0.5) / math.sqrt(var_r)
    p = float(sp_stats.norm.cdf(z))
    return runs, min(1.0, max(0.0, p))


def replicates_lack_of_fit(
    x: np.ndarray, y: np.ndarray, y_pred: np.ndarray, k_params: int
) -> tuple[float | None, float | None]:
    """Exact Prism replicates test for lack of fit when replicate Ys exist at identical X."""
    unique_x, inv, counts = np.unique(x, return_inverse=True, return_counts=True)
    n = int(x.size)
    m = int(unique_x.size)
    df_pure = n - m
    df_lof = m - k_params
    if df_pure <= 0 or df_lof <= 0:
        return None, None
    ss_pure = 0.0
    for idx in range(m):
        ys = y[inv == idx]
        if ys.size > 1:
            ss_pure += float(np.sum((ys - float(np.mean(ys))) ** 2))
    ss_res = float(np.sum((y - y_pred) ** 2))
    ss_lof = max(0.0, ss_res - ss_pure)
    if ss_pure == 0.0:
        return None, None
    f_val = (ss_lof / df_lof) / (ss_pure / df_pure)
    p_val = float(sp_stats.f.sf(f_val, df_lof, df_pure))
    return sanitize_float(f_val), sanitize_float(p_val)


def run_xy_linear_regression(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    replicates_mode = str(options.get("replicatesMode", "individual"))
    force_origin = bool(options.get("forceOrigin", False))
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha = 1.0 - confidence
    curve_points = int(options.get("curvePoints", 100))
    curve_points = max(10, min(500, curve_points))

    series_list = extract_xy_table(descriptor, table, replicates_mode=replicates_mode)
    active = [s for s in series_list if s.x.size > 0]
    if not active:
        raise InvalidInputError("No valid (X, Y) pairs remain in any series.", {"reason": "emptySample"})

    scalars: dict[str, Any] = {}
    summary_rows: list[list[Any]] = []
    curve_rows: list[list[Any]] = []
    residual_rows: list[list[Any]] = []

    ancova_data: list[tuple[XySeriesData, float, int]] = []  # (series, sse, df)

    for idx, s in enumerate(active):
        ctx.check_cancelled()
        x, y = s.x, s.y
        n = int(x.size)
        min_n = 2 if force_origin else 3
        if n < 2:
            raise InvalidInputError(
                f"Linear regression requires at least 2 points in {s.title}.",
                {"column": s.id, "reason": "insufficientN"},
            )
        x_mean = float(np.mean(x))
        y_mean = float(np.mean(y))
        sxx = float(np.sum((x - x_mean) ** 2))
        syy = float(np.sum((y - y_mean) ** 2))
        sxy = float(np.sum((x - x_mean) * (y - y_mean)))

        if force_origin:
            denom = float(np.sum(x * x))
            if denom == 0.0:
                raise NumericalFailureError(f"All X values are 0 in {s.title}.", {"column": s.id})
            slope = float(np.sum(x * y) / denom)
            intercept = 0.0
            k_params = 1
            df = n - 1
            y_pred = slope * x
            resid = y - y_pred
            sse = float(np.sum(resid ** 2))
            syx = math.sqrt(sse / df) if df > 0 else None
            se_slope = (syx / math.sqrt(denom)) if syx is not None else None
            se_intercept = None
            r2 = (1.0 - sse / syy) if syy > 0 else None
            f_slope = ((slope / se_slope) ** 2) if (se_slope is not None and se_slope > 0) else None
            p_slope = float(sp_stats.f.sf(f_slope, 1, df)) if f_slope is not None and df > 0 else None
        else:
            if sxx == 0.0:
                raise NumericalFailureError(
                    f"All X values are identical in {s.title}; slope is undefined.",
                    {"column": s.id, "reason": "constantX"},
                )
            slope = sxy / sxx
            intercept = y_mean - slope * x_mean
            k_params = 2
            df = n - 2
            y_pred = slope * x + intercept
            resid = y - y_pred
            sse = float(np.sum(resid ** 2))
            syx = math.sqrt(sse / df) if df > 0 else None
            se_slope = (syx / math.sqrt(sxx)) if syx is not None else None
            se_intercept = (
                syx * math.sqrt(1.0 / n + (x_mean * x_mean) / sxx) if syx is not None else None
            )
            r2 = (1.0 - sse / syy) if syy > 0 else (1.0 if sse == 0 else 0.0)
            if df > 0 and sse > 0:
                ss_reg = max(0.0, syy - sse)
                f_slope = ss_reg / (sse / df)
                p_slope = float(sp_stats.f.sf(f_slope, 1, df))
            elif df > 0 and sse == 0:
                f_slope = None
                p_slope = 0.0 if slope != 0 else 1.0
            else:
                f_slope = p_slope = None

        t_crit = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df)) if df > 0 else None
        ci_slope_lo = slope - t_crit * se_slope if (t_crit is not None and se_slope is not None) else None
        ci_slope_hi = slope + t_crit * se_slope if (t_crit is not None and se_slope is not None) else None
        ci_int_lo = (
            intercept - t_crit * se_intercept if (t_crit is not None and se_intercept is not None) else None
        )
        ci_int_hi = (
            intercept + t_crit * se_intercept if (t_crit is not None and se_intercept is not None) else None
        )
        x_intercept = (-intercept / slope) if slope != 0.0 else None
        recip_slope = (1.0 / slope) if slope != 0.0 else None
        runs_n, runs_p = runs_test_residuals(x, resid)
        lof_f, lof_p = replicates_lack_of_fit(x, y, y_pred, k_params)

        scalars[s.id] = clean_scalars(
            {
                "n": n,
                "df": df,
                "slope": slope,
                "yIntercept": intercept,
                "xIntercept": x_intercept,
                "reciprocalSlope": recip_slope,
                "seSlope": se_slope,
                "seIntercept": se_intercept,
                "ciSlopeLower": ci_slope_lo,
                "ciSlopeUpper": ci_slope_hi,
                "ciInterceptLower": ci_int_lo,
                "ciInterceptUpper": ci_int_hi,
                "rSquared": r2,
                "syx": syx,
                "sse": sse,
                "fSlope": f_slope,
                "pSlope": p_slope,
                "stars": significance_stars(p_slope),
                "runsCount": runs_n,
                "runsTestP": runs_p,
                "lackOfFitF": lof_f,
                "lackOfFitP": lof_p,
            }
        )
        summary_rows.append(
            [
                s.title,
                n,
                slope,
                se_slope,
                ci_slope_lo,
                ci_slope_hi,
                intercept,
                se_intercept,
                r2,
                syx,
                f_slope,
                p_slope,
                significance_stars(p_slope),
                runs_p,
                lof_p,
            ]
        )

        # Fitted curve with 95% confidence & prediction bands
        x_grid = np.linspace(float(np.min(x)), float(np.max(x)), curve_points)
        for xg in x_grid:
            yg = slope * float(xg) + intercept
            if t_crit is not None and syx is not None:
                lev = (float(xg) ** 2 / float(np.sum(x * x))) if force_origin else (1.0 / n + ((float(xg) - x_mean) ** 2) / sxx)
                se_fit = syx * math.sqrt(max(0.0, lev))
                se_pred = syx * math.sqrt(max(0.0, 1.0 + lev))
                cb_lo, cb_hi = yg - t_crit * se_fit, yg + t_crit * se_fit
                pb_lo, pb_hi = yg - t_crit * se_pred, yg + t_crit * se_pred
            else:
                cb_lo = cb_hi = pb_lo = pb_hi = None
            curve_rows.append([s.title, float(xg), yg, cb_lo, cb_hi, pb_lo, pb_hi])

        for rid, xv, yv, yp, rv in zip(s.row_ids, x, y, y_pred, resid):
            residual_rows.append([s.title, rid, float(xv), float(yv), float(yp), float(rv)])

        if not force_origin and n >= 3:
            ancova_data.append((s, sse, df))
        ctx.report_progress((idx + 1) / len(active))

    # ANCOVA test comparing slopes & intercepts across multiple Y series (Prism Zar/ANCOVA method)
    comp_scalars: dict[str, Any] = {}
    comp_rows: list[list[Any]] = []
    if len(ancova_data) >= 2:
        k_groups = len(ancova_data)
        ss_sep = sum(sse for _, sse, _ in ancova_data)
        df_sep = sum(df for _, _, df in ancova_data)
        # Common slope fit: pool centered Sxx, Sxy, Syy across series
        sum_sxx = sum(float(np.sum((s.x - np.mean(s.x)) ** 2)) for s, _, _ in ancova_data)
        sum_sxy = sum(float(np.sum((s.x - np.mean(s.x)) * (s.y - np.mean(s.y)))) for s, _, _ in ancova_data)
        sum_syy = sum(float(np.sum((s.y - np.mean(s.y)) ** 2)) for s, _, _ in ancova_data)
        common_slope = sum_sxy / sum_sxx
        ss_common = max(0.0, sum_syy - (sum_sxy * sum_sxy) / sum_sxx)
        df_common = df_sep + (k_groups - 1)
        f_slopes = ((ss_common - ss_sep) / (k_groups - 1)) / (ss_sep / df_sep) if ss_sep > 0 and df_sep > 0 else 0.0
        p_slopes = float(sp_stats.f.sf(max(0.0, f_slopes), k_groups - 1, df_sep))

        # Single pooled line (shared slope AND shared intercept)
        all_x = np.concatenate([s.x for s, _, _ in ancova_data])
        all_y = np.concatenate([s.y for s, _, _ in ancova_data])
        t_sxx = float(np.sum((all_x - np.mean(all_x)) ** 2))
        t_sxy = float(np.sum((all_x - np.mean(all_x)) * (all_y - np.mean(all_y))))
        t_syy = float(np.sum((all_y - np.mean(all_y)) ** 2))
        ss_pooled = max(0.0, t_syy - (t_sxy * t_sxy) / t_sxx)
        f_elev = ((ss_pooled - ss_common) / (k_groups - 1)) / (ss_common / df_common) if ss_common > 0 and df_common > 0 else 0.0
        p_elev = float(sp_stats.f.sf(max(0.0, f_elev), k_groups - 1, df_common))

        comp_scalars = clean_scalars(
            {
                "equalSlopes": {
                    "f": f_slopes,
                    "dfn": k_groups - 1,
                    "dfd": df_sep,
                    "pValue": p_slopes,
                    "commonSlope": common_slope,
                    "stars": significance_stars(p_slopes),
                },
                "equalIntercepts": {
                    "f": f_elev,
                    "dfn": k_groups - 1,
                    "dfd": df_common,
                    "pValue": p_elev,
                    "stars": significance_stars(p_elev),
                },
            }
        )
        comp_rows = [
            ["Are slopes equal?", f_slopes, k_groups - 1, df_sep, p_slopes, significance_stars(p_slopes)],
            ["Are intercepts (elevations) equal?", f_elev, k_groups - 1, df_common, p_elev, significance_stars(p_elev)],
        ]

    ci_pct = int(round(confidence * 100))
    summary_tbl = make_table(
        "linear_regression_summary",
        "Simple linear regression",
        [
            ("series", "Series", "string"),
            ("n", "N", "int64"),
            ("slope", "Slope", "float64"),
            ("seSlope", "SE slope", "float64"),
            ("ciSlopeLower", f"Slope {ci_pct}% CI lo", "float64"),
            ("ciSlopeUpper", f"Slope {ci_pct}% CI hi", "float64"),
            ("intercept", "Y-intercept", "float64"),
            ("seIntercept", "SE intercept", "float64"),
            ("rSquared", "R²", "float64"),
            ("syx", "Sy.x", "float64"),
            ("fSlope", "F (slope ≠ 0)", "float64"),
            ("pSlope", "P value", "float64"),
            ("stars", "Summary", "string"),
            ("runsP", "Runs test P", "float64"),
            ("lofP", "Lack-of-fit P", "float64"),
        ],
        summary_rows,
    )
    comp_tbl = make_table(
        "slope_comparison",
        "Comparison of slopes and intercepts (ANCOVA)",
        [
            ("test", "Hypothesis", "string"),
            ("f", "F", "float64"),
            ("dfn", "DFn", "int64"),
            ("dfd", "DFd", "int64"),
            ("pValue", "P value", "float64"),
            ("stars", "Summary", "string"),
        ],
        comp_rows,
    )

    curve_cols = [
        {"key": "series", "title": "Series", "type": "string"},
        {"key": "x", "title": "X", "type": "float64"},
        {"key": "yFit", "title": "Fitted Y", "type": "float64"},
        {"key": "ciLower", "title": f"{ci_pct}% CI lower", "type": "float64"},
        {"key": "ciUpper", "title": f"{ci_pct}% CI upper", "type": "float64"},
        {"key": "piLower", "title": f"{ci_pct}% PI lower", "type": "float64"},
        {"key": "piUpper", "title": f"{ci_pct}% PI upper", "type": "float64"},
    ]
    curve_desc, curve_ipc = encode_result_table_arrow(
        "curve_att", "curve", "fitted_curve", "Fitted regression curve", curve_cols, curve_rows
    )
    ctx.attachments.append((curve_desc, curve_ipc))

    resid_tbl = make_table(
        "residuals_table",
        "Residuals",
        [
            ("series", "Series", "string"),
            ("rowId", "Row ID", "string"),
            ("x", "X", "float64"),
            ("y", "Observed Y", "float64"),
            ("yPred", "Predicted Y", "float64"),
            ("residual", "Residual", "float64"),
        ],
        residual_rows,
    )

    return [
        {"id": "summary", "title": "Best-fit & tests", "scalars": scalars, "tables": [summary_tbl]},
        {"id": "comparison", "title": "Slope & intercept comparison", "scalars": comp_scalars, "tables": [comp_tbl]},
        {"id": "curve", "title": "Fitted curve", "scalars": {}, "tables": [], "attachment": "curve_att"},
        {"id": "residuals", "title": "Residuals", "scalars": {}, "tables": [resid_tbl]},
    ]
