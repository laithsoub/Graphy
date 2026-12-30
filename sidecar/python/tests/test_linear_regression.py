"""Reference tests for xy.linear_regression v1 against NIST StRD Norris, Anscombe (1973), and ANCOVA."""

from __future__ import annotations

import threading

import pyarrow as pa
import pytest

from graphy_worker.protocol import decode_arrow_stream
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.linear_regression import run_xy_linear_regression


def _xy_table(xs, series_defs, y_grid, x_excl=None, y_excl=None):
    """y_grid[s][rep][r] -> float | None."""
    n = len(xs)
    fields = [
        pa.field("rowId", pa.string(), nullable=False),
        pa.field("x", pa.float64(), nullable=True),
        pa.field("xExcluded", pa.bool_(), nullable=False),
    ]
    arrays: list[pa.Array] = [
        pa.array([f"r{i+1}" for i in range(n)], type=pa.string()),
        pa.array(xs, type=pa.float64()),
        pa.array(x_excl if x_excl is not None else [False] * n, type=pa.bool_()),
    ]
    for s_idx, s in enumerate(series_defs):
        for rep in range(s["replicates"]):
            fields.append(pa.field(f"y{s_idx}_r{rep}", pa.float64(), nullable=True))
            fields.append(pa.field(f"y{s_idx}_r{rep}_excluded", pa.bool_(), nullable=False))
            arrays.append(pa.array(y_grid[s_idx][rep], type=pa.float64()))
            ex = y_excl[s_idx][rep] if y_excl is not None else [False] * n
            arrays.append(pa.array(ex, type=pa.bool_()))
    desc = {
        "id": "a1",
        "role": "xy.v1",
        "rows": n,
        "x": {"id": "x", "title": "X", "scale": "number"},
        "series": series_defs,
    }
    return desc, pa.Table.from_arrays(arrays, schema=pa.schema(fields))


# NIST StRD Norris (lower-level linear regression benchmark, 36 observations)
NORRIS_X = [
    0.2, 337.4, 118.2, 884.6, 10.1, 226.5, 666.3, 996.3, 448.6, 777.0, 558.2, 0.4,
    0.6, 775.5, 666.9, 338.0, 447.5, 11.6, 556.0, 228.1, 995.8, 887.6, 120.2, 0.3,
    0.3, 556.8, 339.1, 887.2, 999.0, 779.0, 11.1, 118.3, 229.2, 669.1, 448.9, 0.5,
]
NORRIS_Y = [
    0.1, 338.8, 118.1, 888.0, 9.2, 228.1, 668.5, 998.5, 449.1, 778.9, 559.2, 0.3,
    0.1, 778.1, 668.8, 339.3, 448.9, 10.8, 557.7, 228.3, 998.0, 888.8, 119.6, 0.3,
    0.6, 557.6, 339.3, 888.0, 998.5, 778.9, 10.2, 117.6, 228.9, 668.4, 449.2, 0.2,
]


def test_nist_strd_norris_certified_linear_regression():
    """Reference: NIST StRD Norris certified values (15 significant digits published):
      B0 (intercept) = -0.262323073774029, SE(B0) = 0.232818234301152
      B1 (slope)     =  1.00211681802045,  SE(B1) = 0.000429796848199937
      Residual SD    =  0.884796396144373
      R^2            =  0.999993745883712
    """
    desc, tbl = _xy_table(NORRIS_X, [{"id": "y", "title": "Norris", "replicates": 1}], [[NORRIS_Y]])
    ctx = AnalysisContext("lr1", threading.Event(), lambda _: None)
    tabs = run_xy_linear_regression({"sample": (desc, tbl)}, {"confidenceLevel": 0.95}, ctx)
    r = tabs[0]["scalars"]["y"]

    assert r["n"] == 36
    assert r["df"] == 34
    assert r["slope"] == pytest.approx(1.00211681802045, rel=1e-10)
    assert r["seSlope"] == pytest.approx(0.0004297968482, rel=1e-8)
    assert r["yIntercept"] == pytest.approx(-0.262323073774, rel=1e-8)
    assert r["seIntercept"] == pytest.approx(0.232818234301, rel=1e-8)
    assert r["syx"] == pytest.approx(0.884796396144, rel=1e-8)
    assert r["rSquared"] == pytest.approx(0.999993745884, rel=1e-10)

    # Curve tab is delivered via result_table.v1 Arrow IPC attachment
    assert tabs[2]["attachment"] == "curve_att"
    assert len(ctx.attachments) == 1
    curve_tbl = decode_arrow_stream(ctx.attachments[0][1])
    assert curve_tbl.num_rows == 100


def test_anscombe_quartet_replicates_lof_and_ancova_slope_comparison():
    """Reference: Anscombe (1973) Dataset I + parallel vs diverging lines ANCOVA comparison."""
    x1 = [10.0, 8.0, 13.0, 9.0, 11.0, 14.0, 6.0, 4.0, 12.0, 7.0, 5.0]
    y1 = [8.04, 6.95, 7.58, 8.81, 8.33, 9.96, 7.24, 4.26, 10.84, 4.82, 5.68]
    # Second series shifted upward by +5.0 (same slope, different intercept!)
    y2 = [v + 5.0 for v in y1]
    desc, tbl = _xy_table(
        x1,
        [{"id": "s1", "title": "Line 1", "replicates": 1}, {"id": "s2", "title": "Line 2", "replicates": 1}],
        [[y1], [y2]],
    )
    ctx = AnalysisContext("lr2", threading.Event(), lambda _: None)
    tabs = run_xy_linear_regression({"sample": (desc, tbl)}, {}, ctx)

    r1 = tabs[0]["scalars"]["s1"]
    assert r1["slope"] == pytest.approx(0.5000909, rel=1e-5)
    assert r1["yIntercept"] == pytest.approx(3.0000909, rel=1e-5)
    assert r1["rSquared"] == pytest.approx(0.6665425, rel=1e-5)

    comp = tabs[1]["scalars"]
    # Identical slopes -> equalSlopes F == 0, p == 1.0; shifted intercept -> equalIntercepts p < 1e-5
    assert comp["equalSlopes"]["f"] == pytest.approx(0.0, abs=1e-10)
    assert comp["equalSlopes"]["pValue"] == pytest.approx(1.0, abs=1e-10)
    assert comp["equalIntercepts"]["pValue"] < 1e-5

    # Replicates lack-of-fit test on curved quadratic data with replicates should detect lack of fit
    xr = [1.0, 2.0, 3.0, 4.0, 5.0]
    yr1 = [1.05, 3.95, 9.02, 16.1, 24.9]
    yr2 = [0.95, 4.05, 8.98, 15.9, 25.1]
    desc_r, tbl_r = _xy_table(xr, [{"id": "q", "title": "Quad", "replicates": 2}], [[yr1, yr2]])
    ctx_r = AnalysisContext("lr3", threading.Event(), lambda _: None)
    rq = run_xy_linear_regression({"sample": (desc_r, tbl_r)}, {}, ctx_r)[0]["scalars"]["q"]
    assert rq["lackOfFitP"] is not None
    assert rq["lackOfFitP"] < 1e-4
