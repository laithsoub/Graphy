"""Reference tests for column.rout v1 (Motulsky & Brown 2006 ROUT method & Grubbs' test)."""

from __future__ import annotations

import threading

import numpy as np
import pyarrow as pa
import pytest

from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.rout import run_column_rout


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


def test_rout_detects_multiple_outliers_immune_to_masking():
    """Reference: Motulsky & Brown (2006) BMC Bioinformatics 7:123 masking resistance.
    Two gross outliers (105.0, 112.0) embedded in a tight N=15 sample around 10.0.
    Grubbs' test suffers from masking on two outliers, whereas ROUT Q=1% cleanly flags both!
    """
    sample = [
        9.8, 10.1, 10.3, 9.7, 10.0, 10.2, 9.9, 10.1, 9.8, 10.4,
        9.6, 10.0, 10.2, 105.0, 112.0,
    ]
    desc, tbl = _col_table(["s1"], ["Assay"], [sample])
    ctx = AnalysisContext("r1", threading.Event(), lambda _: None)
    tabs = run_column_rout({"sample": (desc, tbl)}, {"method": "rout", "qPercent": 1.0}, ctx)
    s = tabs[0]["scalars"]["s1"]

    assert s["n"] == 15
    assert s["outliersFound"] == 2
    assert s["cleanedN"] == 13
    assert set(s["outlierRowIds"]) == {"r14", "r15"}
    assert s["robustMean"] == pytest.approx(10.0, abs=0.15)
    assert s["cleanedMean"] == pytest.approx(10.0076923, rel=1e-5)


def test_rout_no_false_positives_on_clean_data_and_respects_exclusions():
    clean = [20.1, 19.8, 20.4, 19.9, 20.2, 20.0, 19.7, 20.3, 20.1, 19.9]
    # Add an already-excluded extreme value -> ROUT must ignore excluded rows
    with_excl = clean + [500.0]
    desc, tbl = _col_table(["c1"], ["Clean"], [with_excl], exclusions=[[False] * 10 + [True]])
    ctx = AnalysisContext("r2", threading.Event(), lambda _: None)
    s = run_column_rout({"sample": (desc, tbl)}, {"method": "rout", "qPercent": 1.0}, ctx)[0]["scalars"]["c1"]
    assert s["n"] == 10
    assert s["outliersFound"] == 0
    assert s["cleanedN"] == 10


def test_grubbs_published_tietjen_moore_single_outlier_and_arrow_attachment():
    """Reference: Grubbs (1969) Technometrics 11(1):1-21 single outlier test + >200-row Arrow attachment."""
    # Classic Grubbs single outlier: 8 values near 20 plus 35.0
    sample = [19.9, 20.1, 20.0, 19.8, 20.2, 20.0, 19.9, 20.1, 35.0]
    desc, tbl = _col_table(["g1"], ["Grubbs"], [sample])
    ctx = AnalysisContext("r3", threading.Event(), lambda _: None)
    s = run_column_rout({"sample": (desc, tbl)}, {"method": "grubbs", "alpha": 0.05}, ctx)[0]["scalars"]["g1"]
    assert s["outliersFound"] == 1
    assert s["outlierRowIds"] == ["r9"]

    # Large dataset (>200 rows) emits cleaned tab via result_table.v1 Arrow IPC attachment
    rng = np.random.default_rng(42)
    big = list(rng.normal(50.0, 1.0, size=248)) + [200.0, -100.0]
    desc_big, tbl_big = _col_table(["big"], ["Large"], [big])
    ctx_big = AnalysisContext("r4", threading.Event(), lambda _: None)
    tabs_big = run_column_rout({"sample": (desc_big, tbl_big)}, {"method": "rout", "qPercent": 1.0}, ctx_big)
    assert tabs_big[0]["scalars"]["big"]["outliersFound"] == 2
    assert tabs_big[2]["attachment"] == "cleaned_att"
    assert len(ctx_big.attachments) == 1
    assert ctx_big.attachments[0][0]["role"] == "result_table.v1"
    assert ctx_big.attachments[0][0]["rows"] == 248
