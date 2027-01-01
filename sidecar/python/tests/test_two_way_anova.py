"""Reference tests for grouped.two_way_anova v1 against Crampton (1947)/ToothGrowth & REML."""

from __future__ import annotations

import threading

import pyarrow as pa
import pytest

from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.two_way_anova import run_grouped_two_way_anova


def _grouped_table(row_labels, group_defs, data_grid, excl_grid=None):
    """data_grid[r][g][rep] -> float | None."""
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
            excls = [
                excl_grid[r][g_idx][rep] if excl_grid is not None else False
                for r in range(n_rows)
            ]
            fields.append(pa.field(f"g{g_idx}_r{rep}", pa.float64(), nullable=True))
            fields.append(pa.field(f"g{g_idx}_r{rep}_excluded", pa.bool_(), nullable=False))
            arrays.append(pa.array(vals, type=pa.float64()))
            arrays.append(pa.array(excls, type=pa.bool_()))
    desc = {
        "id": "a1",
        "role": "grouped.v1",
        "rows": n_rows,
        "rowFactor": {"id": "row", "title": "Dose"},
        "groups": group_defs,
    }
    return desc, pa.Table.from_arrays(arrays, schema=pa.schema(fields))


# Crampton (1947) / R `datasets::ToothGrowth` (3 doses x 2 supplements x 10 replicates)
TOOTH_VC_05 = [4.2, 11.5, 7.3, 5.8, 6.4, 10.0, 11.2, 11.2, 5.2, 7.0]
TOOTH_VC_10 = [16.5, 16.5, 15.2, 17.3, 22.5, 17.3, 13.6, 14.5, 18.8, 15.5]
TOOTH_VC_20 = [23.6, 18.5, 33.9, 25.5, 26.4, 32.5, 26.7, 21.5, 23.3, 29.5]
TOOTH_OJ_05 = [15.2, 21.5, 17.6, 9.7, 14.5, 10.0, 8.2, 9.4, 16.5, 9.7]
TOOTH_OJ_10 = [19.7, 23.3, 23.6, 26.4, 20.0, 25.2, 25.8, 21.2, 14.5, 27.3]
TOOTH_OJ_20 = [25.5, 26.4, 22.4, 24.5, 24.8, 30.9, 26.4, 27.3, 29.4, 23.0]


def test_toothgrowth_two_way_anova_and_simultaneous_mc_exact_reference():
    """Reference: R `aov(len ~ factor(dose) * supp, ToothGrowth)` (Crampton 1947).
    Certified exact values:
      Row (dose):    DF=2, SS=2426.434333, MS=1213.217167, F=91.999965, P=4.04629e-18
      Column (supp): DF=1, SS=205.350000,  MS=205.350000,  F=15.571979, P=0.000231183
      Interaction:   DF=2, SS=108.319000,  MS=54.159500,   F=4.106991,  P=0.02186027
      Residual:      DF=54, SS=712.106000, MS=13.18714815
    """
    groups = [
        {"id": "oj", "title": "OJ", "replicates": 10},
        {"id": "vc", "title": "VC", "replicates": 10},
    ]
    grid = [
        [TOOTH_OJ_05, TOOTH_VC_05],
        [TOOTH_OJ_10, TOOTH_VC_10],
        [TOOTH_OJ_20, TOOTH_VC_20],
    ]
    desc, tbl = _grouped_table(["0.5 mg", "1.0 mg", "2.0 mg"], groups, grid)
    ctx = AnalysisContext("g1", threading.Event(), lambda _: None)
    tabs = run_grouped_two_way_anova(
        {"sample": (desc, tbl)},
        {"model": "ordinary", "multipleComparisons": "sidak", "compareFamily": "withinRows"},
        ctx,
    )
    a = tabs[0]["scalars"]["anova"]
    assert a["row"]["df"] == 2
    assert a["row"]["ss"] == pytest.approx(2426.434333, rel=1e-6)
    assert a["row"]["f"] == pytest.approx(91.999965, rel=1e-5)
    assert a["row"]["pValue"] == pytest.approx(4.04629e-18, rel=1e-4)

    assert a["column"]["df"] == 1
    assert a["column"]["ss"] == pytest.approx(205.350000, rel=1e-6)
    assert a["column"]["f"] == pytest.approx(15.571979, rel=1e-5)
    assert a["column"]["pValue"] == pytest.approx(0.000231183, rel=1e-4)

    assert a["interaction"]["df"] == 2
    assert a["interaction"]["ss"] == pytest.approx(108.319000, rel=1e-6)
    assert a["interaction"]["f"] == pytest.approx(4.106991, rel=1e-5)
    assert a["interaction"]["pValue"] == pytest.approx(0.02186027, rel=1e-4)

    assert a["residual"]["df"] == 54
    assert a["residual"]["ss"] == pytest.approx(712.106000, rel=1e-6)

    # Within-rows comparison: OJ vs VC is significant at 0.5 & 1.0 mg, not at 2.0 mg (diff = -0.08)
    comps = list(tabs[1]["scalars"]["comparisons"].values())
    assert len(comps) == 3
    assert comps[0]["meanDiff"] == pytest.approx(5.25, rel=1e-5)
    assert comps[0]["adjustedP"] < 0.01
    assert comps[1]["meanDiff"] == pytest.approx(5.93, rel=1e-5)
    assert comps[1]["adjustedP"] < 0.01
    assert comps[2]["meanDiff"] == pytest.approx(-0.08, abs=1e-5)
    assert comps[2]["adjustedP"] > 0.90


def test_reml_mixed_effects_time_course_with_missing_values():
    """Verify REML mixed-effects fits longitudinal grouped data cleanly even with missing values."""
    groups = [
        {"id": "untreated", "title": "Untreated", "replicates": 4},
        {"id": "treated", "title": "Treated", "replicates": 4},
    ]
    # 4 time points x 2 treatments x 4 subjects/group (with subject offset + strong interaction)
    # Deliberately omit one measurement (None) and exclude another to verify REML handles missingness!
    grid = [
        [[10.0, 12.0, 11.0, 13.0], [10.2, 11.8, 11.1, 12.9]],
        [[12.0, 14.0, 13.2, 15.1], [20.1, 22.0, None, 23.2]],
        [[14.2, 16.0, 15.1, 17.0], [34.0, 36.1, 35.0, 37.2]],
        [[15.0, 17.1, 16.0, 18.2], [48.2, 50.0, 49.1, 51.0]],
    ]
    excl = [
        [[False, False, False, False], [False, False, False, False]],
        [[False, False, False, False], [False, False, False, False]],
        [[False, True, False, False], [False, False, False, False]],
        [[False, False, False, False], [False, False, False, False]],
    ]
    desc, tbl = _grouped_table(["0h", "2h", "6h", "12h"], groups, grid, excl)
    ctx = AnalysisContext("reml1", threading.Event(), lambda _: None)
    tabs = run_grouped_two_way_anova(
        {"sample": (desc, tbl)},
        {"model": "reml", "repeatedFactor": "rows", "multipleComparisons": "tukey", "compareFamily": "withinRows"},
        ctx,
    )
    a = tabs[0]["scalars"]["anova"]
    assert a["model"] == "reml"
    assert a["nObservations"] == 30  # 32 - 1 missing - 1 excluded
    assert a["nSubjects"] == 8
    assert a["subjectVariance"] > 0.5
    assert a["row"]["pValue"] < 1e-6
    assert a["column"]["pValue"] < 1e-4
    assert a["interaction"]["pValue"] < 1e-6
    assert len(tabs[1]["scalars"]["comparisons"]) == 4
