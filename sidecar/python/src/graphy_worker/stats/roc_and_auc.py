"""ROC curve analysis (column.roc) and trapezoidal Area Under Curve (xy.area_under_curve)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import stats as sp_stats

from ..errors import InvalidInputError
from ..protocol import encode_result_table_arrow
from .common import (
    AnalysisContext,
    clean_scalars,
    extract_column_table,
    make_table,
    significance_stars,
)
from .linear_regression import extract_xy_table


def _wilson_ci(k: int, n: int, z: float) -> tuple[float | None, float | None]:
    if n <= 0:
        return None, None
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def _delong_se(neg: np.ndarray, pos: np.ndarray, auc: float) -> float:
    """Exact DeLong (1988) standard error of empirical ROC AUC."""
    m = len(pos)
    n = len(neg)
    if m < 2 or n < 2:
        return 0.0
    # Placement values V10 (for positives) and V01 (for negatives)
    # Using broadcasting for moderate sizes or sorted search for large sizes
    neg_sorted = np.sort(neg)
    pos_sorted = np.sort(pos)
    # For each pos[i], fraction of neg < pos[i] + 0.5 * fraction of neg == pos[i]
    lt = np.searchsorted(neg_sorted, pos, side="left")
    le = np.searchsorted(neg_sorted, pos, side="right")
    v10 = (lt + 0.5 * (le - lt)) / n

    # For each neg[j], fraction of pos > neg[j] + 0.5 * fraction of pos == neg[j]
    gt = m - np.searchsorted(pos_sorted, neg, side="right")
    ge = m - np.searchsorted(pos_sorted, neg, side="left")
    v01 = (gt + 0.5 * (ge - gt)) / m

    s10 = float(np.var(v10, ddof=1))
    s01 = float(np.var(v01, ddof=1))
    var = s10 / m + s01 / n
    return math.sqrt(max(0.0, var))


def _hanley_mcneil_se(auc: float, n_neg: int, n_pos: int) -> float:
    if n_neg <= 0 or n_pos <= 0:
        return 0.0
    q1 = auc / (2.0 - auc)
    q2 = (2.0 * auc * auc) / (1.0 + auc)
    num = auc * (1.0 - auc) + (n_pos - 1) * (q1 - auc * auc) + (n_neg - 1) * (q2 - auc * auc)
    return math.sqrt(max(0.0, num / (n_pos * n_neg)))


def run_column_roc(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    _, series_list = extract_column_table(descriptor, table)
    if len(series_list) < 2:
        raise InvalidInputError("ROC curve analysis requires at least 2 columns (control and patient).")

    ctrl_idx = int(options.get("controlColumn", 0))
    pat_idx = int(options.get("patientColumn", 1))
    if not (0 <= ctrl_idx < len(series_list)) or not (0 <= pat_idx < len(series_list)) or ctrl_idx == pat_idx:
        raise InvalidInputError("Choose two distinct valid columns for Control and Patient.")

    direction = str(options.get("direction", "higher"))
    if direction not in ("higher", "lower"):
        raise InvalidInputError("direction must be 'higher' or 'lower'.")

    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    z = float(sp_stats.norm.ppf(1.0 - (1.0 - confidence) / 2.0))

    ctrl_s = series_list[ctrl_idx]
    pat_s = series_list[pat_idx]
    neg = ctrl_s.values
    pos = pat_s.values
    if neg.size < 2 or pos.size < 2:
        raise InvalidInputError("Both Control and Patient columns need at least 2 valid observations.")

    sign = 1.0 if direction == "higher" else -1.0
    neg_s = sign * neg
    pos_s = sign * pos

    # Mann-Whitney U statistic gives exact empirical trapezoidal AUC
    mw = sp_stats.mannwhitneyu(pos_s, neg_s, alternative="two-sided", method="auto")
    u_stat = float(mw.statistic)
    auc = u_stat / (pos.size * neg.size)
    p_val = float(mw.pvalue)
    se_hm = _hanley_mcneil_se(auc, int(neg.size), int(pos.size))
    se_dl = _delong_se(neg_s, pos_s, auc)
    se = se_hm if se_hm > 0.0 else se_dl
    ci_lo = max(0.0, auc - z * se)
    ci_hi = min(1.0, auc + z * se)
    stars = significance_stars(p_val)

    # Unique sorted cutoffs (midpoints between adjacent distinct combined scores + extreme endpoints)
    combined = np.sort(np.unique(np.concatenate([neg, pos])))
    if direction == "higher":
        midpoints = [combined[0] - 1.0] + [
            0.5 * (float(combined[i]) + float(combined[i + 1])) for i in range(len(combined) - 1)
        ] + [combined[-1] + 1.0]
        cutoffs = list(reversed(midpoints))  # high cutoff -> low sensitivity, high specificity
    else:
        midpoints = [combined[0] - 1.0] + [
            0.5 * (float(combined[i]) + float(combined[i + 1])) for i in range(len(combined) - 1)
        ] + [combined[-1] + 1.0]
        cutoffs = midpoints  # low cutoff -> low sensitivity, high specificity

    threshold_rows: list[list[Any]] = []
    curve_rows: list[list[Any]] = []
    best_j = -1.0
    best_cutoff = float(cutoffs[0])
    best_sens = 0.0
    best_spec = 1.0
    series_label = f"{pat_s.title} vs {ctrl_s.title}"
    op_sym = ">" if direction == "higher" else "<"

    for cut in cutoffs:
        if direction == "higher":
            tp = int(np.sum(pos > cut))
            tn = int(np.sum(neg <= cut))
        else:
            tp = int(np.sum(pos < cut))
            tn = int(np.sum(neg >= cut))
        sens = tp / pos.size
        spec = tn / neg.size
        sens_lo, sens_hi = _wilson_ci(tp, int(pos.size), z)
        spec_lo, spec_hi = _wilson_ci(tn, int(neg.size), z)
        lr_pos = (sens / (1.0 - spec)) if spec < 1.0 else None
        youden = sens + spec - 1.0
        if youden > best_j:
            best_j = youden
            best_cutoff = float(cut)
            best_sens = sens
            best_spec = spec

        threshold_rows.append(
            [
                f"{op_sym} {cut:.6g}",
                float(cut),
                sens * 100.0,
                None if sens_lo is None else sens_lo * 100.0,
                None if sens_hi is None else sens_hi * 100.0,
                spec * 100.0,
                None if spec_lo is None else spec_lo * 100.0,
                None if spec_hi is None else spec_hi * 100.0,
                lr_pos,
                youden,
            ]
        )
        curve_rows.append([series_label, (1.0 - spec) * 100.0, sens * 100.0, None, None])

    ci_pct = int(round(confidence * 100))
    summary_tbl = make_table(
        "roc_summary",
        "ROC curve summary",
        [
            ("metric", "Metric", "string"),
            ("value", "Value", "float64"),
            ("note", "Details", "string"),
        ],
        [
            ["Area under the ROC curve (AUC)", auc, f"{pat_s.title} ({direction}) vs {ctrl_s.title}"],
            ["Standard Error (Hanley–McNeil)", se_hm, "Analytical binomial approximation"],
            ["Standard Error (DeLong)", se_dl, "Nonparametric placement-value variance"],
            [f"{ci_pct}% Confidence Interval (lower)", ci_lo, f"Wald interval using SE = {se:.4f}"],
            [f"{ci_pct}% Confidence Interval (upper)", ci_hi, ""],
            ["P value (H₀: AUC = 0.5)", p_val, f"Mann–Whitney U = {u_stat:.1f} ({stars})"],
            ["Controls (N)", float(neg.size), ctrl_s.title],
            ["Patients (N)", float(pos.size), pat_s.title],
            ["Optimal cutoff (Youden J)", best_cutoff, f"J = {best_j:.4f} (Sens {best_sens*100:.1f}%, Spec {best_spec*100:.1f}%)"],
        ],
    )

    thresh_tbl = make_table(
        "roc_thresholds",
        "Sensitivity and specificity across cutoffs",
        [
            ("rule", "Cutoff", "string"),
            ("cutoff", "Threshold", "float64"),
            ("sensitivity", "Sensitivity (%)", "float64"),
            ("sensLo", f"Sens {ci_pct}% CI lo", "float64"),
            ("sensHi", f"Sens {ci_pct}% CI hi", "float64"),
            ("specificity", "Specificity (%)", "float64"),
            ("specLo", f"Spec {ci_pct}% CI lo", "float64"),
            ("specHi", f"Spec {ci_pct}% CI hi", "float64"),
            ("lrPos", "Likelihood ratio (+)", "float64"),
            ("youdenJ", "Youden's J", "float64"),
        ],
        threshold_rows,
    )

    curve_cols = [
        {"key": "series", "title": "Series", "type": "string"},
        {"key": "x", "title": "100% - Specificity (%)", "type": "float64"},
        {"key": "y", "title": "Sensitivity (%)", "type": "float64"},
        {"key": "ciLower", "title": "CI lower", "type": "float64"},
        {"key": "ciUpper", "title": "CI upper", "type": "float64"},
    ]
    curve_desc, curve_ipc = encode_result_table_arrow(
        "roc_curve_att", "curve", "roc_curve", "ROC curve coordinates", curve_cols, curve_rows
    )
    ctx.attachments.append((curve_desc, curve_ipc))

    scalars = clean_scalars(
        {
            "auc": auc,
            "se": se,
            "seHanleyMcNeil": se_hm,
            "seDeLong": se_dl,
            "ciLower": ci_lo,
            "ciUpper": ci_hi,
            "pValue": p_val,
            "stars": stars,
            "optimalCutoff": best_cutoff,
            "youdenJ": best_j,
            "optimalSensitivity": best_sens,
            "optimalSpecificity": best_spec,
            "nControl": int(neg.size),
            "nPatient": int(pos.size),
            "test": {
                "columnA": ctrl_s.title,
                "columnB": pat_s.title,
                "pValue": p_val,
                "stars": stars,
            },
        }
    )

    return [
        {"id": "summary", "title": "AUC & test", "scalars": scalars, "tables": [summary_tbl]},
        {"id": "thresholds", "title": "Sensitivity & specificity", "scalars": {}, "tables": [thresh_tbl]},
        {"id": "curve", "title": "ROC curve", "scalars": {}, "tables": [], "attachment": "roc_curve_att"},
    ]


def _segment_areas(x0: float, y0: float, x1: float, y1: float) -> tuple[float, float]:
    """Exact (positive_area, negative_area) of trapezoid relative to y=0, splitting zero-crossings."""
    dx = x1 - x0
    if dx <= 0.0:
        return 0.0, 0.0
    if y0 >= 0.0 and y1 >= 0.0:
        return 0.5 * (y0 + y1) * dx, 0.0
    if y0 <= 0.0 and y1 <= 0.0:
        return 0.0, 0.5 * (-y0 - y1) * dx
    # Crosses baseline at x_cross
    frac = abs(y0) / (abs(y0) + abs(y1))
    dx0 = dx * frac
    dx1 = dx - dx0
    a0 = 0.5 * abs(y0) * dx0
    a1 = 0.5 * abs(y1) * dx1
    if y0 > 0.0:
        return a0, a1
    return a1, a0


def run_xy_area_under_curve(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    baseline = float(options.get("baseline", 0.0))
    if not math.isfinite(baseline):
        raise InvalidInputError("baseline must be a finite number.")
    ignore_frac = float(options.get("ignorePeaksBelow", 0.0))
    if not (0.0 <= ignore_frac < 1.0):
        raise InvalidInputError("ignorePeaksBelow must be in [0, 1).")

    series_means = extract_xy_table(descriptor, table, replicates_mode="means")
    series_indiv = extract_xy_table(descriptor, table, replicates_mode="individual")
    active = [(sm, si) for sm, si in zip(series_means, series_indiv) if sm.x.size >= 2]
    if not active:
        raise InvalidInputError("Area under curve requires at least 2 distinct (X, Y) points per series.")

    summary_rows: list[list[Any]] = []
    peak_rows: list[list[Any]] = []
    scalars: dict[str, Any] = {}

    for sm, si in active:
        ctx.check_cancelled()
        order = np.argsort(sm.x, kind="mergesort")
        x = sm.x[order]
        y = sm.y[order]
        dy = y - baseline

        # Aggregate any duplicate X values
        ux, inv = np.unique(x, return_inverse=True)
        if ux.size < 2:
            ctx.warn("insufficientX", f"Series '{sm.title}' has fewer than 2 distinct X values.", column=sm.id)
            continue
        uy = np.array([float(np.mean(dy[inv == k])) for k in range(ux.size)], dtype=np.float64)

        # Compute SE per X from replicates if present
        se_by_x = np.zeros(ux.size, dtype=np.float64)
        has_reps = False
        for k, xv in enumerate(ux):
            vals = si.y[np.isclose(si.x, xv, rtol=0.0, atol=1e-12)]
            if vals.size >= 2:
                has_reps = True
                se_by_x[k] = float(np.std(vals, ddof=1) / math.sqrt(vals.size))

        pos_area = 0.0
        neg_area = 0.0
        for i in range(ux.size - 1):
            pa_seg, na_seg = _segment_areas(float(ux[i]), float(uy[i]), float(ux[i + 1]), float(uy[i + 1]))
            pos_area += pa_seg
            neg_area += na_seg
        total_area = pos_area + neg_area
        net_area = pos_area - neg_area

        # Trapezoidal weights variance propagation: AUC = sum w_i y_i
        se_auc: float | None = None
        if has_reps:
            weights = np.zeros(ux.size, dtype=np.float64)
            weights[0] = 0.5 * (ux[1] - ux[0])
            weights[-1] = 0.5 * (ux[-1] - ux[-2])
            for i in range(1, ux.size - 1):
                weights[i] = 0.5 * (ux[i + 1] - ux[i - 1])
            se_auc = float(math.sqrt(np.sum((weights * se_by_x) ** 2)))

        # Identify contiguous positive peaks above baseline
        max_height = float(np.max(uy))
        min_peak_h = max_height * ignore_frac if max_height > 0 else 0.0
        peak_idx = int(np.argmax(uy))
        peak_x = float(ux[peak_idx])
        peak_y = float(uy[peak_idx] + baseline)

        # Segment-wise positive excursions for peaks table
        n_peaks = 0
        in_peak = False
        pk_start = 0
        for i in range(ux.size):
            if uy[i] > 0.0 and not in_peak:
                in_peak = True
                pk_start = max(0, i - 1)
            if in_peak and (uy[i] <= 0.0 or i == ux.size - 1):
                pk_end = i
                seg_x = ux[pk_start : pk_end + 1]
                seg_y = uy[pk_start : pk_end + 1]
                pk_h = float(np.max(seg_y))
                if pk_h > min_peak_h and pk_h > 0.0:
                    pk_area = 0.0
                    for j in range(seg_x.size - 1):
                        pa_s, _ = _segment_areas(float(seg_x[j]), float(seg_y[j]), float(seg_x[j + 1]), float(seg_y[j + 1]))
                        pk_area += pa_s
                    j_max = int(np.argmax(seg_y))
                    n_peaks += 1
                    peak_rows.append(
                        [
                            sm.title,
                            n_peaks,
                            float(seg_x[0]),
                            float(seg_x[-1]),
                            float(seg_x[j_max]),
                            float(seg_y[j_max] + baseline),
                            pk_h,
                            pk_area,
                            (pk_area / pos_area * 100.0) if pos_area > 0 else 0.0,
                        ]
                    )
                in_peak = False

        summary_rows.append(
            [
                sm.title,
                int(ux.size),
                baseline,
                pos_area,
                neg_area,
                total_area,
                net_area,
                se_auc,
                peak_y,
                peak_x,
                n_peaks,
            ]
        )
        scalars[sm.id] = {
            "title": sm.title,
            "nPoints": int(ux.size),
            "baseline": baseline,
            "positiveArea": pos_area,
            "negativeArea": neg_area,
            "totalArea": total_area,
            "netArea": net_area,
            "se": se_auc,
            "peakY": peak_y,
            "peakX": peak_x,
            "peakCount": n_peaks,
        }

    if not summary_rows:
        raise InvalidInputError("No series had enough distinct X values to compute AUC.")

    summary_tbl = make_table(
        "auc_summary",
        "Area under curve (trapezoidal rule)",
        [
            ("series", "Series", "string"),
            ("n", "Distinct X", "int64"),
            ("baseline", "Baseline", "float64"),
            ("positiveArea", "Positive area", "float64"),
            ("negativeArea", "Negative area", "float64"),
            ("totalArea", "Total area", "float64"),
            ("netArea", "Net area", "float64"),
            ("se", "SE of area", "float64"),
            ("peakY", "Max Y", "float64"),
            ("peakX", "X at max Y", "float64"),
            ("peaks", "Peaks", "int64"),
        ],
        summary_rows,
    )
    peaks_tbl = make_table(
        "auc_peaks",
        "Detected positive peaks above baseline",
        [
            ("series", "Series", "string"),
            ("peakIndex", "Peak #", "int64"),
            ("startX", "First X", "float64"),
            ("endX", "Last X", "float64"),
            ("peakX", "Peak X", "float64"),
            ("peakY", "Peak Y", "float64"),
            ("height", "Height above baseline", "float64"),
            ("area", "Peak area", "float64"),
            ("percentArea", "% of positive area", "float64"),
        ],
        peak_rows,
    )

    return [
        {"id": "summary", "title": "Total & net area", "scalars": clean_scalars(scalars), "tables": [summary_tbl]},
        {"id": "peaks", "title": "Peak summary", "scalars": {}, "tables": [peaks_tbl]},
    ]
