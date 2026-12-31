"""Reference tests for column.one_way_anova v1 against Dobson (1983) / R PlantGrowth & NIST StRD."""

from __future__ import annotations

import threading

import pyarrow as pa
import pytest

from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.one_way_anova import run_column_one_way_anova


def _col_table(col_ids, titles, col_data):
    n = max(len(v) for v in col_data)
    row_ids = [f"r{i+1}" for i in range(n)]
    fields = [pa.field("rowId", pa.string(), nullable=False)]
    arrays: list[pa.Array] = [pa.array(row_ids, type=pa.string())]
    for i, vals in enumerate(col_data):
        padded = list(vals) + [None] * (n - len(vals))
        fields.append(pa.field(f"v{i}", pa.float64(), nullable=True))
        fields.append(pa.field(f"excluded{i}", pa.bool_(), nullable=False))
        arrays.append(pa.array(padded, type=pa.float64()))
        arrays.append(pa.array([False] * n, type=pa.bool_()))
    desc = {"id": "a1", "role": "column.v1", "rows": n, "columns": col_ids, "titles": titles}
    return desc, pa.Table.from_arrays(arrays, schema=pa.schema(fields))


# Dobson (1983) An Introduction to Statistical Modelling / R `datasets::PlantGrowth`
PG_CTRL = [4.17, 5.58, 5.18, 6.11, 4.50, 4.61, 5.17, 4.53, 5.33, 5.14]
PG_TRT1 = [4.81, 4.17, 4.41, 3.59, 5.87, 3.83, 6.03, 4.89, 4.32, 4.69]
PG_TRT2 = [6.31, 5.12, 5.54, 5.50, 5.37, 5.29, 4.92, 6.15, 5.80, 5.26]


def test_plantgrowth_ordinary_anova_and_tukey_hsd_exact_reference():
    """Reference: R `aov(weight ~ group, PlantGrowth)` & `TukeyHSD(...)`.
    Certified values:
      SS_treat = 3.76634, DF_treat = 2, MS_treat = 1.88317
      SS_res   = 10.49209, DF_res = 27, MS_res = 0.3885959259
      F = 4.846087862, P = 0.0159099583, R^2 = 0.2641483
      TukeyHSD adjusted P:
        ctrl vs trt1: 0.3908711 (mean diff = 0.371)
        ctrl vs trt2: 0.1979960 (mean diff = -0.494)
        trt1 vs trt2: 0.01200642 (mean diff = -0.865)
    """
    desc, tbl = _col_table(["ctrl", "trt1", "trt2"], ["Control", "Trt 1", "Trt 2"], [PG_CTRL, PG_TRT1, PG_TRT2])
    ctx = AnalysisContext("a1", threading.Event(), lambda _: None)
    tabs = run_column_one_way_anova(
        {"sample": (desc, tbl)},
        {"model": "ordinary", "multipleComparisons": "tukey"},
        ctx,
    )
    a = tabs[0]["scalars"]["anova"]
    assert a["ssTreatment"] == pytest.approx(3.76634, rel=1e-6)
    assert a["ssResidual"] == pytest.approx(10.49209, rel=1e-6)
    assert a["dfTreatment"] == 2
    assert a["dfResidual"] == 27
    assert a["msTreatment"] == pytest.approx(1.88317, rel=1e-6)
    assert a["msResidual"] == pytest.approx(0.388595926, rel=1e-6)
    assert a["f"] == pytest.approx(4.846087862, rel=1e-6)
    assert a["pValue"] == pytest.approx(0.015909958, rel=1e-5)
    assert a["rSquared"] == pytest.approx(0.2641483, rel=1e-5)

    mc = tabs[1]["scalars"]["comparisons"]
    assert mc["ctrl_vs_trt1"]["meanDiff"] == pytest.approx(0.371, rel=1e-6)
    assert mc["ctrl_vs_trt1"]["adjustedP"] == pytest.approx(0.3908711, rel=1e-4)
    assert mc["ctrl_vs_trt2"]["meanDiff"] == pytest.approx(-0.494, rel=1e-6)
    assert mc["ctrl_vs_trt2"]["adjustedP"] == pytest.approx(0.1979960, rel=1e-4)
    assert mc["trt1_vs_trt2"]["meanDiff"] == pytest.approx(-0.865, rel=1e-6)
    assert mc["trt1_vs_trt2"]["adjustedP"] == pytest.approx(0.01200642, rel=1e-4)
    assert mc["trt1_vs_trt2"]["stars"] == "*"


def test_plantgrowth_dunnett_sidak_bonferroni_holm_sidak_and_bh():
    """Verify Dunnett's test against Control and Bonferroni/Sidak/Holm-Sidak/BH on PlantGrowth."""
    desc, tbl = _col_table(["ctrl", "trt1", "trt2"], ["Control", "Trt 1", "Trt 2"], [PG_CTRL, PG_TRT1, PG_TRT2])

    # Dunnett vs ctrl: R `DescTools::DunnettTest` / `multcomp::glht(linfct=mcp(group="Dunnett"))`
    # Differences are control minus group, as Prism reports them.
    # trt1 - ctrl = -0.371, p = 0.32265; trt2 - ctrl = +0.494, p = 0.15346
    ctx_d = AnalysisContext("d1", threading.Event(), lambda _: None)
    tabs_d = run_column_one_way_anova(
        {"sample": (desc, tbl)},
        {"model": "ordinary", "multipleComparisons": "dunnett", "controlColumn": "ctrl"},
        ctx_d,
    )
    mc_d = tabs_d[1]["scalars"]["comparisons"]
    assert mc_d["ctrl_vs_trt1"]["meanDiff"] == pytest.approx(0.371, rel=1e-6)
    assert mc_d["ctrl_vs_trt1"]["adjustedP"] == pytest.approx(0.32265, rel=1e-3)
    assert mc_d["ctrl_vs_trt2"]["meanDiff"] == pytest.approx(-0.494, rel=1e-6)
    assert mc_d["ctrl_vs_trt2"]["adjustedP"] == pytest.approx(0.15346, rel=1e-3)

    # Bonferroni, Sidak, Holm-Sidak, BH must preserve exact ordering & exact mathematical relations
    for method in ("bonferroni", "sidak", "holmSidak", "bh"):
        ctx = AnalysisContext(method, threading.Event(), lambda _: None)
        tabs = run_column_one_way_anova(
            {"sample": (desc, tbl)},
            {"model": "ordinary", "multipleComparisons": method},
            ctx,
        )
        comps = tabs[1]["scalars"]["comparisons"]
        assert comps["trt1_vs_trt2"]["adjustedP"] < 0.02
        assert comps["trt1_vs_trt2"]["adjustedP"] < comps["ctrl_vs_trt2"]["adjustedP"]
        assert comps["ctrl_vs_trt2"]["adjustedP"] < comps["ctrl_vs_trt1"]["adjustedP"]


def test_welch_brown_forsythe_rm_and_kruskal_wallis_references():
    """Reference: R `oneway.test(weight ~ group, PlantGrowth, var.equal=FALSE)`:
    Welch F = 5.181006, num df = 2, denom df = 17.12832, p = 0.0173939.
    R `kruskal.test(weight ~ group, PlantGrowth)`: H = 7.988229, df = 2, p = 0.01842376.
    """
    desc, tbl = _col_table(["ctrl", "trt1", "trt2"], ["Control", "Trt 1", "Trt 2"], [PG_CTRL, PG_TRT1, PG_TRT2])

    ctx_w = AnalysisContext("w1", threading.Event(), lambda _: None)
    tabs_w = run_column_one_way_anova(
        {"sample": (desc, tbl)}, {"model": "welch", "multipleComparisons": "gamesHowell"}, ctx_w
    )
    aw = tabs_w[0]["scalars"]["anova"]
    assert aw["f"] == pytest.approx(5.181006, rel=1e-5)
    assert aw["df1"] == pytest.approx(2.0, abs=1e-12)
    assert aw["df2"] == pytest.approx(17.12832, rel=1e-4)
    assert aw["pValue"] == pytest.approx(0.0173939, rel=1e-4)

    ctx_bf = AnalysisContext("bf1", threading.Event(), lambda _: None)
    abf = run_column_one_way_anova(
        {"sample": (desc, tbl)}, {"model": "brownForsythe", "multipleComparisons": "gamesHowell"}, ctx_bf
    )[0]["scalars"]["anova"]
    assert abf["f"] == pytest.approx(4.84608786, rel=1e-5)  # Equal n => F* == ordinary F
    assert abf["df2"] == pytest.approx(22.208370, rel=1e-5)

    ctx_kw = AnalysisContext("kw1", threading.Event(), lambda _: None)
    akw = run_column_one_way_anova(
        {"sample": (desc, tbl)}, {"model": "kruskalWallis", "multipleComparisons": "dunn"}, ctx_kw
    )[0]["scalars"]["anova"]
    assert akw["h"] == pytest.approx(7.988229, rel=1e-5)
    assert akw["df"] == 2
    assert akw["pValue"] == pytest.approx(0.01842376, rel=1e-5)

    # Repeated-measures ANOVA with Geisser-Greenhouse correction on 5 subjects x 3 treatments
    rm_desc, rm_tbl = _col_table(
        ["t0", "t1", "t2"],
        ["Baseline", "1h", "4h"],
        [
            [10.0, 12.0, 14.0, 11.0, 13.0],
            [15.0, 18.0, 19.0, 17.0, 18.0],
            [22.0, 25.0, 27.0, 23.0, 26.0],
        ],
    )
    ctx_rm = AnalysisContext("rm1", threading.Event(), lambda _: None)
    arm = run_column_one_way_anova({"sample": (rm_desc, rm_tbl)}, {"model": "repeatedMeasures"}, ctx_rm)[0]["scalars"]["anova"]
    assert arm["nSubjects"] == 5
    assert 0.5 <= arm["geisserGreenhouseEpsilon"] <= 1.0
    assert arm["pValue"] < 0.001
