"""Reference verification tests for column.describe v1 (exclusions, missingness, Prism definitions)."""

from __future__ import annotations

import math
import threading

import pyarrow as pa
import pytest

from graphy_worker.errors import ERR_INVALID_INPUTS, InvalidInputError
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.describe import run_column_describe


def _make_column_input(
    col_ids: list[str],
    titles: list[str],
    rows: list[tuple[str, list[tuple[float | None, bool]]]],
) -> tuple[dict, pa.Table]:
    row_ids = [r[0] for r in rows]
    fields = [pa.field("rowId", pa.string(), nullable=False)]
    arrays: list[pa.Array] = [pa.array(row_ids, type=pa.string())]
    for i in range(len(col_ids)):
        vals = [r[1][i][0] for r in rows]
        excls = [r[1][i][1] for r in rows]
        fields.append(pa.field(f"v{i}", pa.float64(), nullable=True))
        fields.append(pa.field(f"excluded{i}", pa.bool_(), nullable=False))
        arrays.append(pa.array(vals, type=pa.float64()))
        arrays.append(pa.array(excls, type=pa.bool_()))
    schema = pa.schema(fields)
    table = pa.Table.from_arrays(arrays, schema=schema)
    desc = {
        "id": "a1",
        "role": "column.v1",
        "rows": len(rows),
        "columns": col_ids,
        "titles": titles,
    }
    return desc, table


def test_worked_example_from_review_md():
    """Verify exact review.md worked example: Control [10, 30(excl), 14], Treated [15, 17, null]."""
    desc, tbl = _make_column_input(
        ["control", "treated"],
        ["Control", "Treated"],
        [
            ("r1", [(10.0, False), (15.0, False)]),
            ("r2", [(30.0, True), (17.0, False)]),
            ("r3", [(14.0, False), (None, False)]),
        ],
    )
    ctx = AnalysisContext(job_id="job-31", cancel_event=threading.Event(), report_progress=lambda _: None)
    tabs = run_column_describe({"sample": (desc, tbl)}, {"confidenceLevel": 0.95}, ctx)
    assert len(tabs) == 1
    s = tabs[0]["scalars"]
    assert s["control"]["n"] == 2
    assert s["control"]["excluded"] == 1
    assert s["control"]["missing"] == 0
    assert s["control"]["mean"] == pytest.approx(12.0, rel=1e-12)
    assert s["control"]["sd"] == pytest.approx(math.sqrt(8.0), rel=1e-12)
    assert s["treated"]["n"] == 2
    assert s["treated"]["excluded"] == 0
    assert s["treated"]["missing"] == 1
    assert s["treated"]["mean"] == pytest.approx(16.0, rel=1e-12)
    assert s["treated"]["sd"] == pytest.approx(math.sqrt(2.0), rel=1e-12)


def test_nist_strd_and_analytical_descriptive_stats():
    """References:
    1. NIST StRD NumAcc1 certified values: mean = 10000002.0, sd = 1.0 (exact).
    2. 50-digit Decimal analytical benchmark on [12.1, 13.4, 15.2, 14.8, 16.0, 11.9, 13.8, 14.5]:
       n=8, sum=111.7, mean=13.9625, sd=1.4510464204448162, sem=0.5130223714141796,
       95% CI=[12.7493948169, 15.1756051831], Weibull quartiles=(12.425, 14.15, 15.1),
       geometricMean=13.895164355501137, G1=-0.2693566153942512, G2=-1.0033960014049289.
    """
    # Part 1: NIST StRD NumAcc1 (tests cancellation resistance on large-offset data)
    nist_desc, nist_tbl = _make_column_input(
        ["numacc1"],
        ["NumAcc1"],
        [
            ("r1", [(10000001.0, False)]),
            ("r2", [(10000002.0, False)]),
            ("r3", [(10000003.0, False)]),
        ],
    )
    ctx_nist = AnalysisContext(job_id="nist", cancel_event=threading.Event(), report_progress=lambda _: None)
    nist_tabs = run_column_describe({"sample": (nist_desc, nist_tbl)}, {}, ctx_nist)
    ns = nist_tabs[0]["scalars"]["numacc1"]
    assert ns["n"] == 3
    assert ns["mean"] == pytest.approx(10000002.0, rel=1e-12)
    assert ns["sd"] == pytest.approx(1.0, rel=1e-12)

    # Part 2: Full descriptive statistics benchmark
    vals = [12.1, 13.4, 15.2, 14.8, 16.0, 11.9, 13.8, 14.5]
    desc, tbl = _make_column_input(
        ["g1"],
        ["Sample A"],
        [(f"r{i+1}", [(v, False)]) for i, v in enumerate(vals)],
    )
    ctx = AnalysisContext(job_id="j1", cancel_event=threading.Event(), report_progress=lambda _: None)
    tabs = run_column_describe({"sample": (desc, tbl)}, {}, ctx)
    g = tabs[0]["scalars"]["g1"]

    assert g["n"] == 8
    assert g["sum"] == pytest.approx(111.7, rel=1e-10)
    assert g["mean"] == pytest.approx(13.9625, rel=1e-10)
    assert g["sd"] == pytest.approx(1.4510464204, rel=1e-6)
    assert g["sem"] == pytest.approx(0.5130223714, rel=1e-6)
    assert g["ciLower"] == pytest.approx(12.7493948169, rel=1e-6)
    assert g["ciUpper"] == pytest.approx(15.1756051831, rel=1e-6)
    assert g["min"] == pytest.approx(11.9, rel=1e-12)
    assert g["q25"] == pytest.approx(12.425, rel=1e-10)
    assert g["median"] == pytest.approx(14.15, rel=1e-10)
    assert g["q75"] == pytest.approx(15.1, rel=1e-10)
    assert g["max"] == pytest.approx(16.0, rel=1e-12)
    assert g["iqr"] == pytest.approx(2.675, rel=1e-10)
    assert g["geometricMean"] == pytest.approx(13.8951643555, rel=1e-6)
    assert g["skewness"] == pytest.approx(-0.2693566154, abs=1e-5)
    assert g["kurtosis"] == pytest.approx(-1.0033960014, abs=1e-5)


def test_empty_sample_raises_32011_and_non_positive_warns_not_fails():
    # All excluded -> must raise -32011
    desc, tbl = _make_column_input(
        ["control"],
        ["Control"],
        [("r1", [(10.0, True)]), ("r2", [(None, False)])],
    )
    ctx = AnalysisContext(job_id="j2", cancel_event=threading.Event(), report_progress=lambda _: None)
    with pytest.raises(InvalidInputError) as exc:
        run_column_describe({"sample": (desc, tbl)}, {}, ctx)
    assert exc.value.code == ERR_INVALID_INPUTS
    assert exc.value.data["reason"] == "emptySample"

    # Zero value -> geometricMean is None with explicit warning, not NaN or failure
    desc2, tbl2 = _make_column_input(
        ["g1"],
        ["ZeroGroup"],
        [("r1", [(0.0, False)]), ("r2", [(0.0, False)])],
    )
    ctx2 = AnalysisContext(job_id="j3", cancel_event=threading.Event(), report_progress=lambda _: None)
    tabs = run_column_describe({"sample": (desc2, tbl2)}, {}, ctx2)
    g = tabs[0]["scalars"]["g1"]
    assert g["mean"] == 0.0
    assert g["sd"] == 0.0
    assert g["cv"] is None
    assert g["geometricMean"] is None
    warn_codes = {w["code"] for w in ctx2.warnings}
    assert "undefinedCv" in warn_codes
    assert "nonPositiveGeometric" in warn_codes
