"""Published-reference numerical tests for nested.analyze, column.roc, and xy.area_under_curve."""

from __future__ import annotations

from threading import Event

import numpy as np
import pyarrow as pa
import pytest
from scipy import stats as sp_stats

from graphy_worker.protocol import validate_attachment_table
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.nested import run_nested_analyze
from graphy_worker.stats.roc_and_auc import run_column_roc, run_xy_area_under_curve


def mk_ctx():
    return AnalysisContext("p4", Event(), lambda _: None)


def nested_input(groups_data: list[tuple[str, list[list[float | None]]]]):
    max_r = max(len(sub) for _, subs in groups_data for sub in subs)
    fields: dict = {"rowId": [f"r{i+1}" for i in range(max_r)]}
    g_descs = []
    for gi, (title, subs) in enumerate(groups_data):
        g_descs.append({"id": f"g{gi}", "title": title, "replicates": len(subs)})
        for si, vals in enumerate(subs):
            padded = list(vals) + [None] * (max_r - len(vals))
            fields[f"g{gi}_s{si}"] = pa.array(padded, type=pa.float64())
            fields[f"g{gi}_s{si}_excluded"] = pa.array([False] * max_r, type=pa.bool_())
    desc = {"role": "nested.v1", "rows": max_r, "groups": g_descs}
    tbl = pa.table(fields)
    validate_attachment_table(desc, tbl)
    return {"sample": (desc, tbl)}


def test_nested_balanced_reml_matches_cluster_mean_anova():
    # Balanced hierarchical design: 3 groups x 3 subcolumns x 4 obs.
    # For balanced nested designs, REML F-test matches one-way ANOVA on cluster means exactly!
    g0 = [[10.0, 10.5, 9.8, 10.1], [12.0, 12.2, 11.9, 12.3], [8.5, 8.9, 8.6, 8.8]]
    g1 = [[16.0, 16.4, 15.8, 16.2], [18.2, 18.0, 18.5, 17.9], [14.6, 14.9, 14.5, 14.8]]
    g2 = [[22.0, 22.3, 21.8, 22.1], [24.0, 24.4, 23.9, 24.1], [20.5, 20.8, 20.4, 20.7]]

    tabs = run_nested_analyze(
        nested_input([("Control", g0), ("Low", g1), ("High", g2)]),
        {"multipleComparisons": "tukey", "confidenceLevel": 0.95},
        mk_ctx(),
    )
    assert [t["id"] for t in tabs] == ["summary", "comparisons", "varianceComponents"]
    s = tabs[0]["scalars"]
    assert s["nObservations"] == 36
    assert s["nClusters"] == 9
    assert s["dfNum"] == 2
    assert s["dfDen"] == pytest.approx(6.0, abs=1e-6)
    assert s["icc"] > 0.95
    assert s["singularFit"] is False

    # Compare against exact scipy one-way ANOVA on cluster means
    m0 = [np.mean(x) for x in g0]
    m1 = [np.mean(x) for x in g1]
    m2 = [np.mean(x) for x in g2]
    f_ref, p_ref = sp_stats.f_oneway(m0, m1, m2)
    assert s["fStatistic"] == pytest.approx(f_ref, rel=1e-4)
    assert s["pValue"] == pytest.approx(p_ref, rel=1e-3)


def test_nested_singular_boundary_fit_warns():
    # Identical cluster means with large within-cluster spread => sigma_sub^2 hits 0 boundary.
    g0 = [[1.0, 19.0, 10.0], [2.0, 18.0, 10.0], [3.0, 17.0, 10.0]]
    g1 = [[5.0, 25.0, 15.0], [6.0, 24.0, 15.0], [7.0, 23.0, 15.0]]
    c = mk_ctx()
    tabs = run_nested_analyze(nested_input([("Ctrl", g0), ("Drug", g1)]), {}, c)
    assert tabs[0]["scalars"]["singularFit"] is True
    assert tabs[0]["scalars"]["varianceSubcolumn"] == pytest.approx(0.0)
    assert any(w["code"] == "singularFit" for w in c.warnings)


def test_column_roc_exact_auc_and_youden():
    ctrl = [1.0, 2.0, 3.0, 4.0]
    pat = [3.5, 5.0, 6.0, 7.0]
    # Pairs where pat > ctrl: 3.5 > {1,2,3} (3), 5>{1..4} (4), 6>{1..4} (4), 7>{1..4} (4) => 15/16 = 0.9375
    tbl = pa.table(
        {
            "rowId": ["r1", "r2", "r3", "r4"],
            "v0": pa.array(ctrl, type=pa.float64()),
            "excluded0": [False] * 4,
            "v1": pa.array(pat, type=pa.float64()),
            "excluded1": [False] * 4,
        }
    )
    desc = {"role": "column.v1", "rows": 4, "columns": ["c0", "c1"], "titles": ["Control", "Patient"]}
    validate_attachment_table(desc, tbl)
    c = mk_ctx()
    tabs = run_column_roc(
        {"sample": (desc, tbl)},
        {"controlColumn": 0, "patientColumn": 1, "direction": "higher"},
        c,
    )
    s = tabs[0]["scalars"]
    assert s["auc"] == pytest.approx(15.0 / 16.0, abs=1e-12)
    assert s["seDeLong"] > 0.0
    assert s["seHanleyMcNeil"] > 0.0
    assert s["youdenJ"] == pytest.approx(0.75, abs=1e-12)
    assert len(c.attachments) == 1


def test_xy_area_under_curve_baseline_crossing():
    # Line y(x) = x - 1 on x in [0, 3] with baseline = 0:
    # Negative triangle on [0, 1] has area 0.5; positive triangle on [1, 3] has area 2.0.
    tbl = pa.table(
        {
            "rowId": ["r1", "r2", "r3"],
            "x": pa.array([0.0, 2.0, 3.0], type=pa.float64()),
            "xExcluded": [False, False, False],
            "y0_r0": pa.array([-1.0, 1.0, 2.0], type=pa.float64()),
            "y0_r0_excluded": [False, False, False],
        }
    )
    desc = {
        "role": "xy.v1",
        "rows": 3,
        "x": {"id": "x", "title": "X", "scale": "number"},
        "series": [{"id": "s0", "title": "Signal", "replicates": 1}],
    }
    validate_attachment_table(desc, tbl)
    tabs = run_xy_area_under_curve({"sample": (desc, tbl)}, {"baseline": 0.0}, mk_ctx())
    s = tabs[0]["scalars"]["s0"]
    assert s["positiveArea"] == pytest.approx(2.0, abs=1e-12)
    assert s["negativeArea"] == pytest.approx(0.5, abs=1e-12)
    assert s["totalArea"] == pytest.approx(2.5, abs=1e-12)
    assert s["netArea"] == pytest.approx(1.5, abs=1e-12)
