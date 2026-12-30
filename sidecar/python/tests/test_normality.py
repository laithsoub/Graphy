"""Reference tests for column.normality v1 (Shapiro-Wilk, D'Agostino-Pearson, Anderson-Darling, Lilliefors)."""

from __future__ import annotations

import threading

import pyarrow as pa
import pytest

from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.normality import run_column_normality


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


# Shapiro & Wilk (1965) Biometrika 52(3/4):591-611 Table 2 (n=11, published W = 0.7886; Royston AS R94 W = 0.788815, p = 0.006704)
SHAPIRO_WILK_1965 = [148.0, 154.0, 158.0, 160.0, 161.0, 162.0, 166.0, 170.0, 182.0, 195.0, 236.0]

# R `datasets::iris` Sepal.Length for Setosa (first 20 observations)
SETOSA_SL_20 = [
    5.1, 4.9, 4.7, 4.6, 5.0, 5.4, 4.6, 5.0, 4.4, 4.9,
    5.4, 4.8, 4.8, 4.3, 5.8, 5.7, 5.4, 5.1, 5.7, 5.1,
]
# Strongly right-skewed lognormal sample
LOGNORMAL_SAMPLE = [
    1.2, 1.5, 1.8, 2.1, 2.4, 2.9, 3.5, 4.2, 5.8, 8.1,
    12.4, 19.5, 31.2, 54.0, 95.0, 180.0,
]


def test_normality_battery_against_published_shapiro_wilk_1965_and_iris():
    """References:
    1. Shapiro & Wilk (1965) Biometrika 52:591-611 Table 2 (n=11):
       W = 0.788815 (Royston AS R94), p = 0.006704; AD A^2* = 0.94677, p = 0.01045; Lilliefors D = 0.25922.
    2. First 20 iris setosa Sepal.Length (Gaussian-passing benchmark):
       W = 0.963768, p = 0.62153; AD A^2* = 0.27809, p = 0.61221; Lilliefors D = 0.13952.
    """
    desc, tbl = _col_table(["sw65", "setosa"], ["Shapiro 1965", "Setosa SL"], [SHAPIRO_WILK_1965, SETOSA_SL_20])
    ctx = AnalysisContext("n1", threading.Event(), lambda _: None)
    tabs = run_column_normality({"sample": (desc, tbl)}, {"alpha": 0.05}, ctx)

    sw = tabs[0]["scalars"]["sw65"]["normal"]
    assert sw["n"] == 11
    assert sw["shapiroW"] == pytest.approx(0.788815, rel=1e-4)
    assert sw["shapiroP"] == pytest.approx(0.006704, rel=1e-3)
    assert sw["shapiroPassed"] is False
    assert sw["andersonDarlingA2Star"] == pytest.approx(0.94677, rel=1e-4)
    assert sw["andersonDarlingP"] == pytest.approx(0.01045, rel=1e-3)
    assert sw["lillieforsD"] == pytest.approx(0.25922, rel=1e-4)
    assert sw["lillieforsPassed"] is False

    r = tabs[0]["scalars"]["setosa"]["normal"]
    assert r["n"] == 20
    assert r["shapiroW"] == pytest.approx(0.963768, rel=1e-4)
    assert r["shapiroP"] == pytest.approx(0.62153, rel=1e-3)
    assert r["shapiroPassed"] is True
    assert r["dagostinoK2"] is not None
    assert r["dagostinoPassed"] is True
    assert r["andersonDarlingA2Star"] == pytest.approx(0.27809, rel=1e-4)
    assert r["andersonDarlingPassed"] is True
    assert r["lillieforsD"] == pytest.approx(0.13952, rel=1e-4)
    assert r["lillieforsPassed"] is True


def test_lognormal_detection_and_aicc_comparison():
    """Strongly right-skewed sample fails normality, passes lognormality, and AICc prefers lognormal."""
    desc, tbl = _col_table(["skewed"], ["Skewed"], [LOGNORMAL_SAMPLE])
    ctx = AnalysisContext("n2", threading.Event(), lambda _: None)
    tabs = run_column_normality({"sample": (desc, tbl)}, {"alpha": 0.05, "testLognormal": True}, ctx)
    entry = tabs[0]["scalars"]["skewed"]

    assert entry["normal"]["shapiroPassed"] is False
    assert entry["normal"]["shapiroP"] < 1e-3
    assert entry["lognormal"]["shapiroPassed"] is True
    assert entry["comparison"]["preferred"] == "lognormal"
    assert entry["comparison"]["probLognormal"] > 0.99
