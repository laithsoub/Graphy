"""Two-way ANOVA: ordinary, repeated measures and mixed-effects, with multiple comparisons."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa
from scipy import stats as sp_stats

from ..errors import InvalidInputError, NumericalFailureError
from . import multiple as mc, repeated
from .common import AnalysisContext, clean_scalars, make_table, significance_stars
from .one_way_anova import POOLED, _variance_table


@dataclass
class GroupedObs:
    row_idx: int
    row_label: str
    col_idx: int
    col_id: str
    col_title: str
    rep_idx: int
    value: float
    table_row: int = 0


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
            table_row=o.row_idx + 1,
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


MODELS = ("ordinary", "repeatedMeasures", "reml")
FAMILIES = {
    "withinRows": "within each row",
    "withinRowsSingle": "within each row, one family",
    "withinColumns": "within each column",
    "withinColumnsSingle": "within each column, one family",
    "columnMeans": "column means",
    "rowMeans": "row means",
    "allCells": "all cells",
    "oneFactor": "cells differing in one factor",
    "oneFactorTwoFamilies": "cells differing in one factor, two families",
    "oneFactorSingle": "cells differing in one factor, one family",
}
Cell = tuple[int, int]


def _weights(shape: tuple[int, int], a: Cell, b: Cell) -> np.ndarray:
    """Contrast a - b over cells. An index of -1 averages over that factor."""
    w = np.zeros(shape)
    for (r, c), sign in ((a, 1.0), (b, -1.0)):
        at = (slice(None) if r < 0 else r, slice(None) if c < 0 else c)
        w[at] += sign / (shape[0] if r < 0 else shape[1] if c < 0 else 1)
    return w


def _families(
    rows: list[str], cols: list[tuple[str, str]], n: np.ndarray, family: str, method: str, options: dict[str, Any]
) -> list[tuple[str, int, list[tuple[Cell, Cell, str]]]]:
    """Comparison families as (name, number of means, pairs)."""
    R, C = n.shape
    row_ids, col_ids = [str(r) for r in range(R)], [c for c, _ in cols]
    titles = [t for _, t in cols]
    control_row = options.get("controlRow")
    design = options.get("comparisons") or ("control" if method == "dunnett" else "all")
    if design == "selected":
        raise InvalidInputError("Two-way ANOVA compares every pair, or each against a control.", {"field": "comparisons"})
    if control_row is not None and (not isinstance(control_row, int) or isinstance(control_row, bool) or not 1 <= control_row <= R):
        raise InvalidInputError("The control row has no data. Choose another control row.", {"field": "controlRow"})
    col_opts = {"comparisons": design, "controlColumn": options.get("controlColumn")}
    row_opts = {"comparisons": design, "controlColumn": None if control_row is None else str(control_row - 1)}

    def across_columns(r: int) -> tuple[str, int, list[tuple[Cell, Cell, str]]]:
        have = [c for c in range(C) if r < 0 or n[r, c] > 0]
        prefix = "" if r < 0 else f"{rows[r]}: "
        if len(have) < 2:
            return prefix, len(have), []
        pairs, _ = mc.choose_pairs([col_ids[c] for c in have], method, col_opts)
        return prefix, len(have), [((r, have[i]), (r, have[j]), f"{prefix}{titles[have[i]]} vs. {titles[have[j]]}") for i, j in pairs]

    def across_rows(c: int) -> tuple[str, int, list[tuple[Cell, Cell, str]]]:
        have = [r for r in range(R) if c < 0 or n[r, c] > 0]
        prefix = "" if c < 0 else f"{titles[c]}: "
        if len(have) < 2:
            return prefix, len(have), []
        pairs, _ = mc.choose_pairs([row_ids[r] for r in have], method, row_opts)
        return prefix, len(have), [((have[i], c), (have[j], c), f"{prefix}{rows[have[i]]} vs. {rows[have[j]]}") for i, j in pairs]

    by_row = lambda: [across_columns(r) for r in range(R)]
    by_col = lambda: [across_rows(c) for c in range(C)]
    merge = lambda parts, name: [(name, 0, [p for _, _, ps in parts for p in ps])]
    if family == "withinRows":
        out = by_row()
    elif family == "withinColumns":
        out = by_col()
    elif family == "columnMeans":
        out = [across_columns(-1)]
    elif family == "rowMeans":
        out = [across_rows(-1)]
    elif family == "oneFactor":
        out = by_row() + by_col()
    elif family == "allCells":
        cells = [(r, c) for r in range(R) for c in range(C) if n[r, c] > 0]
        control = None
        if design == "control":
            at_col = col_ids.index(options["controlColumn"]) if options.get("controlColumn") in col_ids else 0
            control = f"{(control_row or 1) - 1}/{at_col}"
        pairs, _ = mc.choose_pairs(
            [f"{r}/{c}" for r, c in cells], method, {"comparisons": design, "controlColumn": control}
        )
        name = lambda k: f"{rows[k[0]]}:{titles[k[1]]}"
        out = [("All cells", len(cells), [(cells[i], cells[j], f"{name(cells[i])} vs. {name(cells[j])}") for i, j in pairs])]
    else:
        if method in ("tukey", "dunnett"):
            raise InvalidInputError(
                f"{mc.TITLES[method]} test needs a separate family for each row or column. "
                "Choose separate families, or Šídák's or Bonferroni's test.",
                {"field": "compareFamily"},
            )
        if family == "withinRowsSingle":
            out = merge(by_row(), "Within rows")
        elif family == "withinColumnsSingle":
            out = merge(by_col(), "Within columns")
        elif family == "oneFactorSingle":
            out = merge(by_row() + by_col(), "One factor")
        else:
            out = merge(by_row(), "Within rows") + merge(by_col(), "Within columns")
    return [f for f in out if f[2]]


def _compare(families, method: str, family: str, alpha: float, estimate) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """`estimate(a, b)` returns difference, SE, df and the two effective sample sizes."""
    records: list[dict[str, Any]] = []
    skipped = 0
    for name, groups, members in families:
        pairs = []
        for a, b, label in members:
            found = estimate(a, b)
            if found is None:
                skipped += 1
                continue
            diff, se, df, na, nb = found
            pairs.append(mc.Pair(f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}", label, diff, se, df, name.rstrip(": "), na, nb))
        if pairs:
            records += mc.evaluate(pairs, method, alpha, groups)
    table = mc.comparison_table(records, method, alpha)
    if records:
        table["title"] += f" ({FAMILIES[family]})"
    return records, table, skipped


def _ordinary(cells: dict[Cell, np.ndarray], R: int, C: int, interaction: bool) -> dict[str, Any]:
    """Type III two-way ANOVA computed from cell means."""
    n = np.array([[cells[(r, c)].size for c in range(C)] for r in range(R)], dtype=float)
    values = np.concatenate([cells[(r, c)] for r in range(R) for c in range(C)])
    means = np.array([[cells[(r, c)].mean() if cells[(r, c)].size else 0.0 for c in range(C)] for r in range(R)])
    within = sum(float(((v - v.mean()) ** 2).sum()) for v in cells.values() if v.size)
    total = float(((values - values.mean()) ** 2).sum())
    N = values.size
    a, b = R - 1, C - 1
    out: dict[str, Any] = {"total": total, "N": N, "n": n}
    cov = None
    if interaction:
        ss: dict[str, tuple[float, int]] = {}
        spread = np.divide(1.0, n)
        row_means, col_means = means.mean(1), means.mean(0)
        for key, est, var in (
            ("row", row_means, np.diag(spread.sum(1) / C**2)),
            ("column", col_means, np.diag(spread.sum(0) / R**2)),
        ):
            K = repeated._contrasts(est.size).T
            d = K @ est
            ss[key] = (float(d @ np.linalg.solve(K @ var @ K.T, d)), est.size - 1)
        # Interaction: what additive effects cannot explain, weighted by cell size.
        ss["interaction"] = (_additive_gap(means, n)[0], a * b)
        ss_res, df_res = within, N - R * C
        fitted = means
    else:
        gap, fitted, cov = _additive_gap(means, n)
        ss_res, df_res = within + gap, N - R - C + 1
        only = lambda axis: float((n * (means - (n * means).sum(axis, keepdims=True) / n.sum(axis, keepdims=True)) ** 2).sum())
        ss = {"row": (max(0.0, only(0) - gap), a), "column": (max(0.0, only(1) - gap), b)}
    out.update(ss=ss, ss_res=ss_res, df_res=df_res, fitted=fitted, cov=cov)
    return out


def _additive_gap(means: np.ndarray, n: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    R, C = means.shape
    X = np.hstack([np.repeat(np.eye(R), C, axis=0), np.tile(np.eye(C)[:, 1:], (R, 1))])
    w = n.ravel()
    XtX = X.T @ (w[:, None] * X)
    if np.linalg.matrix_rank(XtX) < X.shape[1]:
        raise InvalidInputError("The rows and columns are not connected by enough values to separate their effects.")
    inv = np.linalg.inv(XtX)
    fitted = X @ (inv @ (X.T @ (w * means.ravel())))
    return float((w * (means.ravel() - fitted) ** 2).sum()), fitted.reshape(R, C), X @ inv @ X.T


SOURCES = {"interaction": "Interaction", "row": "Row factor", "column": "Column factor"}
SUBJECTS = {"subject": "Subject", "rowBySubject": "Row factor × subject", "columnBySubject": "Column factor × subject"}
ANOVA_COLUMNS = [
    ("source", "Source of variation", "string"),
    ("ss", "SS", "float64"),
    ("df", "DF", "float64"),
    ("ms", "MS", "float64"),
    ("f", "F", "float64"),
    ("pValue", "P value", "float64"),
    ("pctVariation", "% of total variation", "float64"),
    ("stars", "Summary", "string"),
]


def _cube(obs: list[GroupedObs], repeated_factor: str, R: int, C: int) -> tuple[np.ndarray, np.ndarray]:
    index: dict[tuple[int, ...], int] = {}
    for o in obs:
        key = (o.rep_idx,) if repeated_factor == "both" else (o.col_idx if repeated_factor == "rows" else o.row_idx, o.rep_idx)
        index.setdefault(key, len(index))
    cube = np.full((len(index), R, C), np.nan)
    group = np.array([0 if repeated_factor == "both" else key[0] for key in index])
    for o in obs:
        key = (o.rep_idx,) if repeated_factor == "both" else (o.col_idx if repeated_factor == "rows" else o.row_idx, o.rep_idx)
        cube[index[key], o.row_idx, o.col_idx] = o.value
    return cube, group


def run_grouped_two_way_anova(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    row_labels, col_meta, obs = extract_grouped_table(descriptor, table)
    R, C = len(row_labels), len(col_meta)

    model_kind = str(options.get("model", "ordinary"))
    if model_kind not in MODELS:
        raise InvalidInputError("Choose ordinary, repeated-measures or mixed-effects analysis.", {"field": "model"})
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha = 1.0 - confidence
    method = str(options.get("multipleComparisons", "tukey"))
    if method != "none" and method not in POOLED:
        raise InvalidInputError(f"Unsupported multiple comparisons test '{method}'.", {"field": "multipleComparisons"})
    family = str(options.get("compareFamily", "withinRows"))
    if family not in FAMILIES:
        raise InvalidInputError("Choose which means to compare.", {"field": "compareFamily"})
    interaction = bool(options.get("includeInteraction", True))

    if options.get("controlRow") is not None:
        # Settings name a row of the table. Rows without data are not part of the analysis.
        places = {o.table_row: o.row_idx + 1 for o in obs}
        options = {**options, "controlRow": places.get(options["controlRow"], 0)}

    cells, cell_rows = _cell_summaries(row_labels, col_meta, obs)
    counts = np.array([[cells[(r, c)].size for c in range(C)] for r in range(R)])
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
    families = [] if method == "none" else _families(row_labels, col_meta, counts, family, method, options)

    if model_kind == "ordinary":
        scalars, tables, estimate = _run_ordinary(cells, R, C, interaction, ctx)
    else:
        if any(g.get("layout") in ("meanSdN", "meanSemN") for g in descriptor.get("groups", [])):
            raise InvalidInputError(
                "Repeated measures needs each subject's values. This table only holds means with SD or SEM.",
                {"reason": "summaryLayoutNotSupportedForReml"},
            )
        scalars, tables, estimate = _run_repeated(obs, R, C, options, model_kind == "reml", interaction, ctx)
    ctx.report_progress(0.6)
    records, mc_table, skipped = _compare(families, method, family, alpha, estimate)
    table_rows = {o.row_idx: o.table_row - 1 for o in obs}
    for record in records:
        for side in "AB":
            # Where the compared mean stands in the table. A mean over rows or data sets has no single place.
            r, c = map(int, record[f"group{side}"].split("/"))
            record[f"row{side}"] = table_rows.get(r)
            record[f"dataSet{side}"] = col_meta[c][0] if c >= 0 else None
    if skipped:
        ctx.warn("comparisonsSkipped", f"{skipped} comparison(s) were left out because they have too few values.")
    ctx.report_progress(1.0)
    return [
        {"id": "anova", "title": "ANOVA / Fixed effects", "scalars": clean_scalars({"anova": scalars}), "tables": tables},
        {
            "id": "multipleComparisons",
            "title": "Multiple comparisons",
            "scalars": clean_scalars({"method": method, "family": family, "comparisons": {f"{r['groupA']}_vs_{r['groupB']}": r for r in records}}),
            "tables": [mc_table],
        },
        {"id": "cellMeans", "title": "Cell summaries", "scalars": {}, "tables": [cell_table]},
    ]


def _run_ordinary(cells, R: int, C: int, interaction: bool, ctx: AnalysisContext):
    n = np.array([[cells[(r, c)].size for c in range(C)] for r in range(R)])
    if interaction and n.max() == 1:
        interaction = False
        ctx.warn(
            "noReplicatesAdditiveModel",
            "There are no replicates, so the interaction cannot be tested. The model assumes there is none.",
        )
    if interaction and (n == 0).any():
        empty = int((n == 0).sum())
        raise InvalidInputError(
            f"{empty} combination(s) of row and column have no value, so the interaction cannot be tested. "
            "Fill them in, or turn off the interaction term.",
            {"reason": "emptyCells", "emptyCells": empty},
        )
    fit = _ordinary(cells, R, C, interaction)
    df_res, ss_res, total = fit["df_res"], fit["ss_res"], fit["total"]
    if df_res < 1:
        raise InvalidInputError("There are too few values to estimate the residual variation.")
    if ss_res <= 1e-24 * max(total, 1e-300):
        raise NumericalFailureError(
            "The values within each group do not vary, so there is nothing to test against.",
            {"reason": "zeroResidualVariance"},
        )
    ms_res = ss_res / df_res
    scalars: dict[str, Any] = {
        "model": "ordinary" if interaction else "ordinaryAdditive",
        "residual": {"ss": ss_res, "df": df_res, "ms": ms_res},
        "totalSs": total,
    }
    rows = []
    for key in ("interaction", "row", "column"):
        if key not in fit["ss"]:
            continue
        ss, df = fit["ss"][key]
        f = ss / df / ms_res
        p = float(sp_stats.f.sf(f, df, df_res))
        scalars[key] = {"ss": ss, "df": df, "ms": ss / df, "f": f, "pValue": p, "stars": significance_stars(p)}
        rows.append([SOURCES[key], ss, df, ss / df, f, p, 100.0 * ss / total, significance_stars(p)])
    rows.append(["Residual", ss_res, df_res, ms_res, None, None, 100.0 * ss_res / total, None])
    rows.append(["Total", total, fit["N"] - 1, None, None, None, None, None])
    title = "Ordinary two-way ANOVA" + ("" if interaction else " without interaction")
    fitted, cov = fit["fitted"], fit["cov"]

    def estimate(a: Cell, b: Cell):
        w = _weights((R, C), a, b)
        if cov is None:
            spread = np.where(w != 0, w**2 / np.maximum(n, 1), 0.0)
            variance = float(spread.sum())
        else:
            variance = float(w.ravel() @ cov @ w.ravel())
        size = lambda k: float(1.0 / _spread(n, k))
        return float((w * fitted).sum()), math.sqrt(ms_res * variance), float(df_res), size(a), size(b)

    return scalars, [make_table("two_way_anova", title, ANOVA_COLUMNS, rows)], estimate


def _spread(n: np.ndarray, k: Cell) -> float:
    r, c = k
    if r < 0:
        return float((1.0 / np.maximum(n[:, c], 1)).sum()) / n.shape[0] ** 2
    if c < 0:
        return float((1.0 / np.maximum(n[r], 1)).sum()) / n.shape[1] ** 2
    return 1.0 / max(1, n[r, c])


def _run_repeated(obs, R: int, C: int, options: dict[str, Any], force_mixed: bool, interaction: bool, ctx: AnalysisContext):
    factor = str(options.get("repeatedFactor", "rows"))
    if factor not in ("rows", "columns", "both"):
        raise InvalidInputError("Choose which factor is matched: rows, columns or both.", {"field": "repeatedFactor"})
    sphericity = bool(options.get("assumeSphericity", False))
    cube, group = _cube(obs, factor, R, C)
    fit = repeated.fit(cube, group, factor, sphericity, force_mixed, interaction)
    if fit.method == "mixed" and not force_mixed:
        ctx.warn("mixedModel", "Some values are missing, so a mixed-effects model was used. Every subject is still included.")
    if fit.method == "mixed" and fit.on_boundary:
        ctx.warn(
            "remlBoundaryZeroVariance",
            "Matching explains none of the variation for at least one term, so its variance is estimated as zero.",
        )
    scalars: dict[str, Any] = {
        "model": "reml" if fit.method == "mixed" else "repeatedMeasures",
        "repeatedFactor": factor,
        "assumeSphericity": sphericity,
        "nObservations": fit.n_values,
        "nSubjects": fit.n_subjects,
        "residualVariance": fit.residual_ms,
    }
    order = [k for k in ("interaction", "row", "column") if k in fit.effects]
    for key in order:
        e = fit.effects[key]
        scalars[key] = {
            "ss": e.ss, "df": e.df, "ms": e.ms, "f": e.f, "dfn": e.dfn, "dfd": e.dfd, "pValue": e.p,
            "epsilon": e.epsilon, "stars": significance_stars(e.p),
        }
    note = "sphericity assumed" if sphericity else "Geisser–Greenhouse correction"
    tests = make_table(
        "reml_fixed_effects" if fit.method == "mixed" else "rm_tests",
        ("Mixed-effects analysis" if fit.method == "mixed" else "Repeated-measures two-way ANOVA") + f" ({note})",
        [
            ("source", "Source of variation", "string"),
            ("f", "F", "float64"),
            ("dfn", "DFn", "float64"),
            ("dfd", "DFd", "float64"),
            ("epsilon", "Epsilon", "float64"),
            ("pValue", "P value", "float64"),
            ("stars", "Summary", "string"),
        ],
        [[SOURCES[k], e.f, e.dfn, e.dfd, e.epsilon, e.p, significance_stars(e.p)] for k in order for e in [fit.effects[k]]],
    )
    tables = [tests]
    if fit.method == "mixed":
        scalars["subjectVariance"] = fit.variances["subject"]
        scalars["variances"] = fit.variances
        tables.append(_variance_table(fit))
    else:
        pct = lambda ss: 100.0 * ss / fit.total_ss
        rows = [[SOURCES[k], e.ss, e.df, e.ms, e.f, e.p, pct(e.ss), significance_stars(e.p)] for k in order for e in [fit.effects[k]]]
        for e in fit.subject_terms:
            rows.append([SUBJECTS[e.key], e.ss, e.df, e.ms, e.f, e.p, pct(e.ss), None if e.p is None else significance_stars(e.p)])
        rows.append(["Residual", fit.residual_ss, fit.residual_df, fit.residual_ms, None, None, pct(fit.residual_ss), None])
        tables.append(make_table("two_way_anova", "Sums of squares", ANOVA_COLUMNS, rows))
        scalars["residual"] = {"ss": fit.residual_ss, "df": fit.residual_df, "ms": fit.residual_ms}
        scalars["totalSs"] = fit.total_ss

    seen = ~np.isnan(cube)
    n = seen.sum(0)

    def pick(k: Cell) -> np.ndarray:
        r, c = k
        if r >= 0 and c >= 0:
            return cube[:, r, c]
        return repeated._nan_mean(cube[:, :, c] if r < 0 else cube[:, r, :], 1)

    def estimate(a: Cell, b: Cell):
        w = _weights((R, C), a, b)
        diff = float((w * fit.cells).sum())
        sizes = 1.0 / _spread(n, a), 1.0 / _spread(n, b)
        if sphericity:
            se, df = repeated.weights_error(fit, w)
            return diff, se, df, *sizes
        matched = factor == "both" or (a[1] == b[1] if factor == "rows" else a[0] == b[0])
        found = repeated.individual_error(pick(a), pick(b), matched)
        return None if found is None else (*found, *sizes)

    return scalars, tables, estimate
