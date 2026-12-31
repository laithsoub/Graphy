"""Reference tests for column.ttest v1 against Student (1908) Cushny & Peebles sleep data."""

from __future__ import annotations

import threading

import pyarrow as pa
import pytest

from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.ttest import run_column_ttest


def _col_table(col_ids, titles, col_data, exclusions=None):
    n = max(len(v) for v in col_data)
    row_ids = [f"r{i+1}" for i in range(n)]
    fields = [pa.field("rowId", pa.string(), nullable=False)]
    arrays: list[pa.Array] = [pa.array(row_ids, type=pa.string())]
    for i, vals in enumerate(col_data):
        padded = list(vals) + [None] * (n - len(vals))
        ex = (
            list(exclusions[i]) + [False] * (n - len(exclusions[i]))
            if exclusions is not None
            else [False] * n
        )
        fields.append(pa.field(f"v{i}", pa.float64(), nullable=True))
        fields.append(pa.field(f"excluded{i}", pa.bool_(), nullable=False))
        arrays.append(pa.array(padded, type=pa.float64()))
        arrays.append(pa.array(ex, type=pa.bool_()))
    desc = {"id": "a1", "role": "column.v1", "rows": n, "columns": col_ids, "titles": titles}
    return desc, pa.Table.from_arrays(arrays, schema=pa.schema(fields))


# Classic Cushny & Peebles (1905) / Student (1908) sleep dataset (R `datasets::sleep`)
SLEEP_G1 = [0.7, -1.6, -0.2, -1.2, -0.1, 3.4, 3.7, 0.8, 0.0, 2.0]
SLEEP_G2 = [1.9, 0.8, 1.1, 0.1, -0.1, 4.4, 5.5, 1.6, 4.6, 3.4]


def test_student_1908_paired_ttest_exact_reference():
    """Reference: Student (1908) / R `t.test(extra2, extra1, paired=TRUE)`.
    Exact published values:
      t = 4.062127683382037, df = 9, p = 0.00283289019738427,
      mean diff = 1.58, SD of diff = 1.229995483279873,
      95% CI = [0.7001142367, 2.4598857633].
    """
    desc, tbl = _col_table(["g1", "g2"], ["Drug 1", "Drug 2"], [SLEEP_G1, SLEEP_G2])
    ctx = AnalysisContext("t1", threading.Event(), lambda _: None)
    tabs = run_column_ttest({"sample": (desc, tbl)}, {"testType": "paired"}, ctx)
    res = tabs[0]["scalars"]["test"]

    assert res["nPairs"] == 10
    assert res["df"] == pytest.approx(9.0, abs=1e-12)
    assert res["difference"] == pytest.approx(1.58, rel=1e-10)
    assert res["sdDifference"] == pytest.approx(1.229995483, rel=1e-6)
    assert res["t"] == pytest.approx(4.062127683, rel=1e-6)
    assert res["pValue"] == pytest.approx(0.002832890, rel=1e-5)
    assert res["ciLower"] == pytest.approx(0.700114237, rel=1e-5)
    assert res["ciUpper"] == pytest.approx(2.459885763, rel=1e-5)
    assert res["stars"] == "**"


def test_student_1908_unpaired_and_welch_exact_references():
    """Reference: R `t.test(extra2, extra1, var.equal=TRUE/FALSE)` on Cushny & Peebles sleep data.
    Unpaired equal-var: t = 1.860813467, df = 18, p = 0.079186714, 95% CI = [-0.2038740, 3.3638740]
    Welch unequal-var:  t = 1.860813467, df = 17.776474, p = 0.07939414, 95% CI = [-0.2054832, 3.3654832]
    """
    desc, tbl = _col_table(["g1", "g2"], ["Drug 1", "Drug 2"], [SLEEP_G1, SLEEP_G2])

    ctx1 = AnalysisContext("t2", threading.Event(), lambda _: None)
    r_eq = run_column_ttest({"sample": (desc, tbl)}, {"testType": "unpaired"}, ctx1)[0]["scalars"]["test"]
    assert r_eq["t"] == pytest.approx(1.860813467, rel=1e-6)
    assert r_eq["df"] == pytest.approx(18.0, abs=1e-12)
    assert r_eq["pValue"] == pytest.approx(0.079186714, rel=1e-5)
    assert r_eq["ciLower"] == pytest.approx(-0.2038740, abs=1e-5)
    assert r_eq["ciUpper"] == pytest.approx(3.3638740, rel=1e-5)

    ctx2 = AnalysisContext("t3", threading.Event(), lambda _: None)
    r_w = run_column_ttest({"sample": (desc, tbl)}, {"testType": "welch"}, ctx2)[0]["scalars"]["test"]
    assert r_w["t"] == pytest.approx(1.860813467, rel=1e-6)
    assert r_w["df"] == pytest.approx(17.776474, rel=1e-5)
    assert r_w["pValue"] == pytest.approx(0.07939414, rel=1e-5)
    assert r_w["ciLower"] == pytest.approx(-0.2054832, abs=1e-5)
    assert r_w["ciUpper"] == pytest.approx(3.3654832, rel=1e-5)


def test_paired_exclusion_drops_entire_pair_and_one_sample_and_nonparametric():
    # Add an 11th pair where Drug 2 is excluded -> paired test MUST match the exact 10-pair reference!
    g1 = SLEEP_G1 + [999.0]
    g2 = SLEEP_G2 + [-999.0]
    excl = [[False] * 10 + [False], [False] * 10 + [True]]
    desc, tbl = _col_table(["g1", "g2"], ["Drug 1", "Drug 2"], [g1, g2], exclusions=excl)
    ctx = AnalysisContext("t4", threading.Event(), lambda _: None)
    res = run_column_ttest({"sample": (desc, tbl)}, {"testType": "paired"}, ctx)[0]["scalars"]["test"]
    assert res["nPairs"] == 10
    assert res["t"] == pytest.approx(4.062127683, rel=1e-6)
    assert any(w["code"] == "droppedIncompletePairs" for w in ctx.warnings)

    # One-sample t-test on SLEEP_G2 against mu0 = 0 (mean = 2.33, sd = 2.0022487, t = 3.6799, df = 9, p = 0.005076)
    desc0, tbl0 = _col_table(["g2"], ["Drug 2"], [SLEEP_G2])
    ctx_os = AnalysisContext("t5", threading.Event(), lambda _: None)
    r_os = run_column_ttest(
        {"sample": (desc0, tbl0)}, {"testType": "oneSample", "hypotheticalMean": 0.0}, ctx_os
    )[0]["scalars"]["g2"]
    assert r_os["t"] == pytest.approx(3.6799158, rel=1e-5)
    assert r_os["pValue"] == pytest.approx(0.00507613, rel=1e-5)

    # Mann-Whitney U and Wilcoxon on Cushny & Peebles sleep data (with ties)
    desc_s, tbl_s = _col_table(["g1", "g2"], ["Drug 1", "Drug 2"], [SLEEP_G1, SLEEP_G2])
    ctx_mw = AnalysisContext("t6", threading.Event(), lambda _: None)
    r_mw = run_column_ttest({"sample": (desc_s, tbl_s)}, {"testType": "mannWhitney"}, ctx_mw)[0]["scalars"]["test"]
    assert r_mw["u"] == pytest.approx(25.5, abs=1e-12)
    assert r_mw["pValue"] == pytest.approx(0.0658165, rel=1e-3)

    ctx_wx = AnalysisContext("t7", threading.Event(), lambda _: None)
    r_wx = run_column_ttest({"sample": (desc_s, tbl_s)}, {"testType": "wilcoxon"}, ctx_wx)[0]["scalars"]["test"]
    assert r_wx["nNonZeroPairs"] == 9  # pair 5 has diff = 0.0
    assert r_wx["statistic"] == 45  # Every non-zero difference is positive: 1 + 2 + ... + 9
    assert r_wx["pValue"] < 0.01
