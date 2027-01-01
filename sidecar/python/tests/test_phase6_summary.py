"""Phase 6 tests for pre-aggregated summary subcolumns (Mean/SD/N, Mean/SEM/N, Mean/+Err/-Err)."""

from __future__ import annotations

import math
import threading

import numpy as np
import pyarrow as pa
import pytest

from graphy_worker.errors import InvalidInputError
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.linear_regression import run_xy_linear_regression
from graphy_worker.stats.nonlinear_regression import run_xy_nonlinear_regression
from graphy_worker.stats.roc_and_auc import run_xy_area_under_curve
from graphy_worker.stats.two_way_anova import run_grouped_two_way_anova

TOOTH_VC_05 = [4.2, 11.5, 7.3, 5.8, 6.4, 10.0, 11.2, 11.2, 5.2, 7.0]
TOOTH_VC_10 = [16.5, 16.5, 15.2, 17.3, 22.5, 17.3, 13.6, 14.5, 18.8, 15.5]
TOOTH_VC_20 = [23.6, 18.5, 33.9, 25.5, 26.4, 32.5, 26.7, 21.5, 23.3, 29.5]
TOOTH_OJ_05 = [15.2, 21.5, 17.6, 9.7, 14.5, 10.0, 8.2, 9.4, 16.5, 9.7]
TOOTH_OJ_10 = [19.7, 23.3, 23.6, 26.4, 20.0, 25.2, 25.8, 21.2, 14.5, 27.3]
TOOTH_OJ_20 = [25.5, 26.4, 22.4, 24.5, 24.8, 30.9, 26.4, 27.3, 29.4, 23.0]


def _grouped_table(row_labels, group_defs, data_grid):
    n_rows = len(row_labels)
    fields = [
        pa.field("rowId", pa.string(), nullable=False),
        pa.field("rowLabel", pa.string(), nullable=True),
    ]
    arrays: list[pa.Array] = [
        pa.array([f"r{i+1}" for i in range(n_rows)], type=pa.string()),
        pa.array(row_labels, type=pa.string()),
    ]
    for g_idx, g in enumerate(group_defs):
        reps = g["replicates"]
        for rep in range(reps):
            vals = [data_grid[r][g_idx][rep] for r in range(n_rows)]
            fields.append(pa.field(f"g{g_idx}_r{rep}", pa.float64(), nullable=True))
            fields.append(pa.field(f"g{g_idx}_r{rep}_excluded", pa.bool_(), nullable=False))
            arrays.append(pa.array(vals, type=pa.float64()))
            arrays.append(pa.array([False] * n_rows, type=pa.bool_()))
    desc = {
        "id": "a1",
        "role": "grouped.v1",
        "rows": n_rows,
        "rowFactor": {"id": "row", "title": "Dose"},
        "groups": group_defs,
    }
    return desc, pa.Table.from_arrays(arrays, schema=pa.schema(fields))


def _summary_cells(raw_grid: list[list[list[float]]], mode: str):
    out = []
    for row in raw_grid:
        row_out = []
        for vals in row:
            arr = np.asarray(vals, dtype=np.float64)
            n = int(arr.size)
            mean = float(np.mean(arr))
            sd = float(np.std(arr, ddof=1)) if n >= 2 else 0.0
            err = sd / math.sqrt(n) if mode == "meanSemN" else sd
            row_out.append([mean, err, float(n)])
        out.append(row_out)
    return out


def _xy_summary_table(xs: list[float], triples: list[list[float]], layout: str):
    n = len(xs)
    fields = [
        pa.field("rowId", pa.string(), nullable=False),
        pa.field("x", pa.float64(), nullable=True),
        pa.field("xExcluded", pa.bool_(), nullable=False),
    ]
    arrays: list[pa.Array] = [
        pa.array([f"r{i+1}" for i in range(n)], type=pa.string()),
        pa.array(xs, type=pa.float64()),
        pa.array([False] * n, type=pa.bool_()),
    ]
    for sub in range(3):
        fields.append(pa.field(f"y0_r{sub}", pa.float64(), nullable=True))
        fields.append(pa.field(f"y0_r{sub}_excluded", pa.bool_(), nullable=False))
        arrays.append(pa.array([triples[r][sub] for r in range(n)], type=pa.float64()))
        arrays.append(pa.array([False] * n, type=pa.bool_()))
    desc = {
        "id": "a1",
        "role": "xy.v1",
        "rows": n,
        "x": {"id": "x", "title": "X"},
        "series": [{"id": "s0", "title": "Dose", "replicates": 3, "layout": layout}],
    }
    return desc, pa.Table.from_arrays(arrays, schema=pa.schema(fields))


@pytest.mark.parametrize("layout", ["meanSdN", "meanSemN"])
def test_two_way_anova_summary_matches_raw_toothgrowth_exact(layout: str):
    raw_groups = [
        {"id": "oj", "title": "OJ", "replicates": 10},
        {"id": "vc", "title": "VC", "replicates": 10},
    ]
    raw_grid = [
        [TOOTH_OJ_05, TOOTH_VC_05],
        [TOOTH_OJ_10, TOOTH_VC_10],
        [TOOTH_OJ_20, TOOTH_VC_20],
    ]
    raw_desc, raw_tbl = _grouped_table(["0.5 mg", "1.0 mg", "2.0 mg"], raw_groups, raw_grid)
    ctx_raw = AnalysisContext("raw", threading.Event(), lambda _: None)
    raw_tabs = run_grouped_two_way_anova(
        {"sample": (raw_desc, raw_tbl)},
        {"model": "ordinary", "multipleComparisons": "sidak", "compareFamily": "withinRows"},
        ctx_raw,
    )

    sum_groups = [
        {"id": "oj", "title": "OJ", "replicates": 3, "layout": layout},
        {"id": "vc", "title": "VC", "replicates": 3, "layout": layout},
    ]
    sum_grid = _summary_cells(raw_grid, layout)
    sum_desc, sum_tbl = _grouped_table(["0.5 mg", "1.0 mg", "2.0 mg"], sum_groups, sum_grid)
    ctx_sum = AnalysisContext("sum", threading.Event(), lambda _: None)
    sum_tabs = run_grouped_two_way_anova(
        {"sample": (sum_desc, sum_tbl)},
        {"model": "ordinary", "multipleComparisons": "sidak", "compareFamily": "withinRows"},
        ctx_sum,
    )

    a_raw = raw_tabs[0]["scalars"]["anova"]
    a_sum = sum_tabs[0]["scalars"]["anova"]
    for key in ("interaction", "row", "column"):
        for field in ("ss", "ms", "f", "pValue"):
            assert a_sum[key][field] == pytest.approx(a_raw[key][field], rel=1e-10, abs=1e-12)
        assert a_sum[key]["df"] == a_raw[key]["df"]
    assert a_sum["residual"]["ss"] == pytest.approx(a_raw["residual"]["ss"], rel=1e-10, abs=1e-12)
    assert a_sum["residual"]["df"] == a_raw["residual"]["df"]

    mc_raw = list(raw_tabs[1]["scalars"]["comparisons"].values())
    mc_sum = list(sum_tabs[1]["scalars"]["comparisons"].values())
    assert len(mc_sum) == len(mc_raw)
    for r_rec, s_rec in zip(mc_raw, mc_sum):
        assert s_rec["meanDiff"] == pytest.approx(r_rec["meanDiff"], rel=1e-10, abs=1e-12)
        assert s_rec["adjustedP"] == pytest.approx(r_rec["adjustedP"], rel=1e-10, abs=1e-12)


def test_two_way_anova_rejects_upper_lower_and_reml_on_summary():
    raw_grid = [
        [TOOTH_OJ_05, TOOTH_VC_05],
        [TOOTH_OJ_10, TOOTH_VC_10],
    ]
    ul_groups = [
        {"id": "oj", "title": "OJ", "replicates": 3, "layout": "meanUpperLower"},
        {"id": "vc", "title": "VC", "replicates": 3, "layout": "meanUpperLower"},
    ]
    desc, tbl = _grouped_table(["0.5", "1.0"], ul_groups, _summary_cells(raw_grid, "meanSdN"))
    ctx = AnalysisContext("ul", threading.Event(), lambda _: None)
    with pytest.raises(InvalidInputError, match="Mean, \\+Error, -Error"):
        run_grouped_two_way_anova({"sample": (desc, tbl)}, {"model": "ordinary"}, ctx)

    sd_groups = [
        {"id": "oj", "title": "OJ", "replicates": 3, "layout": "meanSdN"},
        {"id": "vc", "title": "VC", "replicates": 3, "layout": "meanSdN"},
    ]
    desc2, tbl2 = _grouped_table(["0.5", "1.0"], sd_groups, _summary_cells(raw_grid, "meanSdN"))
    with pytest.raises(InvalidInputError, match="each subject"):
        run_grouped_two_way_anova({"sample": (desc2, tbl2)}, {"model": "reml"}, ctx)


@pytest.mark.parametrize("layout", ["meanSdN", "meanUpperLower"])
def test_xy_analyses_use_mean_only_on_summary_subcolumns(layout: str):
    # Exact line y = 2*x + 5, with unrelated SD/N or +Err/-Err values in subcolumns 1 and 2
    xs = [0.0, 1.0, 2.0, 3.0, 4.0]
    triples = [[2.0 * x + 5.0, 99.0, 12.0] for x in xs]
    desc, tbl = _xy_summary_table(xs, triples, layout)

    ctx = AnalysisContext("lin", threading.Event(), lambda _: None)
    lin_tabs = run_xy_linear_regression({"sample": (desc, tbl)}, {}, ctx)
    s0 = lin_tabs[0]["scalars"]["s0"]
    assert s0["n"] == 5
    assert s0["slope"] == pytest.approx(2.0, abs=1e-10)
    assert s0["yIntercept"] == pytest.approx(5.0, abs=1e-10)
    assert s0["rSquared"] == pytest.approx(1.0, abs=1e-10)

    auc_tabs = run_xy_area_under_curve({"sample": (desc, tbl)}, {"baseline": 0.0}, ctx)
    # Integral of (2x + 5) from 0 to 4 = [x^2 + 5x]_0^4 = 16 + 20 = 36
    assert auc_tabs[0]["scalars"]["s0"]["totalArea"] == pytest.approx(36.0, abs=1e-10)

    # Nonlinear 4PL on clean Hill means with bogus SD/N values
    xs_nl = [-9.0, -8.0, -7.0, -6.0, -5.0, -4.0]
    triples_nl = [
        [10.0 + 90.0 / (1.0 + 10.0 ** ((-6.5 - x) * 1.0)), 50.0, 6.0]
        for x in xs_nl
    ]
    desc_nl, tbl_nl = _xy_summary_table(xs_nl, triples_nl, layout)
    nl_tabs = run_xy_nonlinear_regression(
        {"sample": (desc_nl, tbl_nl)}, {"model": "fourPL", "xScale": "log"}, ctx
    )
    fit0 = nl_tabs[0]["scalars"]["s0"]
    assert fit0["bestFit"]["LogEC50"] == pytest.approx(-6.5, abs=1e-4)
    assert fit0["bestFit"]["Top"] == pytest.approx(100.0, abs=1e-3)
