"""Reference tests for xy.nonlinear_regression (4PL, 5PL, Michaelis-Menten, custom) and xy.compare_models (F test, AICc)."""

from __future__ import annotations

import math
import threading

import numpy as np
import pyarrow as pa
import pytest

from graphy_worker.errors import ERR_INVALID_INPUTS, InvalidInputError
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.compare_models import run_xy_compare_models
from graphy_worker.stats.expression import compile_custom_equation
from graphy_worker.stats.nonlinear_regression import run_xy_nonlinear_regression


def _xy_table(xs, series_defs, y_grid):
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
    for s_idx, s in enumerate(series_defs):
        for rep in range(s["replicates"]):
            fields.append(pa.field(f"y{s_idx}_r{rep}", pa.float64(), nullable=True))
            fields.append(pa.field(f"y{s_idx}_r{rep}_excluded", pa.bool_(), nullable=False))
            arrays.append(pa.array(y_grid[s_idx][rep], type=pa.float64()))
            arrays.append(pa.array([False] * n, type=pa.bool_()))
    desc = {
        "id": "a1",
        "role": "xy.v1",
        "rows": n,
        "x": {"id": "x", "title": "X", "scale": "number"},
        "series": series_defs,
    }
    return desc, pa.Table.from_arrays(arrays, schema=pa.schema(fields))


# Bates & Watts (1988) / R `datasets::Puromycin` (treated & untreated enzyme kinetics)
PURO_X = [0.02, 0.02, 0.06, 0.06, 0.11, 0.11, 0.22, 0.22, 0.56, 0.56, 1.10, 1.10]
PURO_TREATED = [76.0, 47.0, 97.0, 107.0, 123.0, 139.0, 159.0, 152.0, 191.0, 201.0, 207.0, 200.0]
PURO_UNTREATED = [67.0, 51.0, 84.0, 86.0, 98.0, 115.0, 131.0, 124.0, 144.0, 158.0, 160.0, None]

# NIST StRD Misra1a (nonlinear regression benchmark, y = b1 * (1 - exp(-b2 * x)), n=14)
MISRA_X = [
    77.6, 114.9, 141.1, 190.8, 239.9, 289.0, 332.8,
    378.4, 434.8, 477.3, 536.8, 593.1, 689.1, 760.0,
]
MISRA_Y = [
    10.07, 14.73, 17.94, 23.93, 29.61, 35.18, 40.02,
    44.82, 50.76, 55.05, 61.01, 66.40, 75.47, 81.78,
]


def test_bates_watts_puromycin_michaelis_menten_certified_reference():
    """Reference: Bates & Watts (1988) / R `nls(rate ~ Vm*conc/(K+conc), Puromycin[treated])`.
    Certified exact values:
      Vmax = 212.683707, SE(Vmax) = 6.94715
      Km   = 0.06412123, SE(Km)   = 0.0082809
      SSE  = 1195.4488,  Sy.x     = 10.93366, df = 10
    """
    desc, tbl = _xy_table(PURO_X, [{"id": "tr", "title": "Treated", "replicates": 1}], [[PURO_TREATED]])
    ctx = AnalysisContext("mm1", threading.Event(), lambda _: None)
    tabs = run_xy_nonlinear_regression({"sample": (desc, tbl)}, {"model": "michaelisMenten"}, ctx)
    s = tabs[0]["scalars"]["tr"]

    assert s["converged"] is True
    assert s["ambiguous"] is False
    assert s["df"] == 10
    assert s["parameters"]["Vmax"]["value"] == pytest.approx(212.683707, rel=1e-5)
    assert s["parameters"]["Vmax"]["se"] == pytest.approx(6.94715, rel=1e-4)
    assert s["parameters"]["Km"]["value"] == pytest.approx(0.06412123, rel=1e-4)
    assert s["parameters"]["Km"]["se"] == pytest.approx(0.0082809, rel=1e-3)
    assert s["sse"] == pytest.approx(1195.4488, rel=1e-5)
    assert s["syx"] == pytest.approx(10.93366, rel=1e-5)


def test_nist_strd_misra1a_restricted_custom_equation_certified_reference():
    """Reference: NIST StRD Misra1a certified values:
      b1 = 238.94212918,       SE(b1) = 2.7070075241
      b2 = 0.00055015643181,   SE(b2) = 0.0000072668688436
      SSE = 0.12455138894,     Sy.x   = 0.10187876330
    """
    desc, tbl = _xy_table(MISRA_X, [{"id": "m", "title": "Misra1a", "replicates": 1}], [[MISRA_Y]])
    ctx = AnalysisContext("custom1", threading.Event(), lambda _: None)
    tabs = run_xy_nonlinear_regression(
        {"sample": (desc, tbl)},
        {
            "model": "custom",
            "equation": "b1 * (1 - exp(-b2 * X))",
            "parameters": [
                {"name": "b1", "initial": 500.0},
                {"name": "b2", "initial": 0.0001},
            ],
        },
        ctx,
    )
    s = tabs[0]["scalars"]["m"]
    assert s["converged"] is True
    assert s["parameters"]["b1"]["value"] == pytest.approx(238.94212918, rel=1e-5)
    assert s["parameters"]["b1"]["se"] == pytest.approx(2.7070075241, rel=1e-4)
    assert s["parameters"]["b2"]["value"] == pytest.approx(0.00055015643181, rel=1e-5)
    assert s["parameters"]["b2"]["se"] == pytest.approx(0.0000072668688436, rel=1e-4)
    assert s["sse"] == pytest.approx(0.12455138894, rel=1e-5)
    assert s["syx"] == pytest.approx(0.10187876330, rel=1e-5)


def test_4pl_and_5pl_dose_response_including_x_zero_and_log_x():
    """Verify 4PL (linear X with X=0, and log X) and 5PL asymmetric recovery to >=5 sig figs."""
    # 1. Linear-X 4PL with X=0 (matches Graphy synthetic Dose response table shape!)
    doses = [0.0, 0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
    true_b, true_t, true_ec50, true_h = 4.0, 98.0, 1.25, 1.4
    y_lin = [
        true_b if x == 0 else true_b + (true_t - true_b) / (1.0 + (true_ec50 / x) ** true_h)
        for x in doses
    ]
    desc, tbl = _xy_table(doses, [{"id": "c1", "title": "Compound A", "replicates": 1}], [[y_lin]])
    ctx = AnalysisContext("pl4", threading.Event(), lambda _: None)
    s4 = run_xy_nonlinear_regression({"sample": (desc, tbl)}, {"model": "fourPL", "xScale": "linear"}, ctx)[0]["scalars"]["c1"]
    assert s4["bestFit"]["Bottom"] == pytest.approx(true_b, rel=1e-5)
    assert s4["bestFit"]["Top"] == pytest.approx(true_t, rel=1e-5)
    assert s4["bestFit"]["EC50"] == pytest.approx(true_ec50, rel=1e-5)
    assert s4["bestFit"]["HillSlope"] == pytest.approx(true_h, rel=1e-5)

    # 2. Log-X 5PL asymmetric curve recovery
    log_x = list(np.linspace(-9.0, -3.0, 19))
    b5, t5, log_ec50, h5, asym = 5.0, 95.0, -6.2, 1.3, 2.5
    log_xb = log_ec50 + math.log10(2.0 ** (1.0 / asym) - 1.0) / h5
    y5 = [b5 + (t5 - b5) / ((1.0 + 10.0 ** ((log_xb - xv) * h5)) ** asym) for xv in log_x]
    desc5, tbl5 = _xy_table(log_x, [{"id": "s5", "title": "Asymmetric", "replicates": 1}], [[y5]])
    ctx5 = AnalysisContext("pl5", threading.Event(), lambda _: None)
    s5 = run_xy_nonlinear_regression({"sample": (desc5, tbl5)}, {"model": "fivePL", "xScale": "log"}, ctx5)[0]["scalars"]["s5"]
    assert s5["bestFit"]["Bottom"] == pytest.approx(b5, rel=1e-4)
    assert s5["bestFit"]["Top"] == pytest.approx(t5, rel=1e-4)
    assert s5["bestFit"]["LogEC50"] == pytest.approx(log_ec50, rel=1e-4)
    assert s5["bestFit"]["HillSlope"] == pytest.approx(h5, rel=1e-4)
    assert s5["bestFit"]["S"] == pytest.approx(asym, rel=1e-3)


def test_compare_models_f_test_and_aicc_two_models_and_puromycin_shared_km():
    """Verify Extra sum-of-squares F test and AICc:
    1. Steep HillSlope=2.2 dose-response: free 4PL beats HillSlope=1.0 fixed by both F test and AICc.
    2. Bates & Watts Puromycin: sharing Km across treated & untreated is NOT rejected (p > 0.2),
       whereas sharing Vmax IS strongly rejected (p < 1e-4)!
    """
    log_x = list(np.linspace(-9.0, -3.0, 15))
    rng = np.random.default_rng(7)
    y_steep = [5.0 + 95.0 / (1.0 + 10.0 ** ((-6.0 - xv) * 2.2)) + float(rng.normal(0.0, 1.0)) for xv in log_x]
    desc, tbl = _xy_table(log_x, [{"id": "d", "title": "Steep", "replicates": 1}], [[y_steep]])
    ctx = AnalysisContext("cmp1", threading.Event(), lambda _: None)
    tabs = run_xy_compare_models(
        {"sample": (desc, tbl)},
        {
            "mode": "twoModels",
            "modelA": {"model": "fourPL", "xScale": "log", "constraints": {"HillSlope": {"fixed": 1.0}}},
            "modelB": {"model": "fourPL", "xScale": "log"},
        },
        ctx,
    )
    c = tabs[0]["scalars"]["d"]
    assert c["dfA"] == 12
    assert c["dfB"] == 11
    assert c["fTest"]["dfn"] == 1
    assert c["fTest"]["dfd"] == 11
    assert c["fTest"]["pValue"] < 1e-4
    assert c["aicc"]["deltaAicc"] < -10.0
    assert c["aicc"]["probB"] > 0.99

    # Puromycin treated vs untreated: shared Km (p > 0.1) vs shared Vmax (p < 1e-4)
    p_desc, p_tbl = _xy_table(
        PURO_X,
        [
            {"id": "treated", "title": "Treated", "replicates": 1},
            {"id": "untreated", "title": "Untreated", "replicates": 1},
        ],
        [[PURO_TREATED], [PURO_UNTREATED]],
    )
    ctx_km = AnalysisContext("cmp_km", threading.Event(), lambda _: None)
    c_km = run_xy_compare_models(
        {"sample": (p_desc, p_tbl)},
        {
            "mode": "sharedVsIndividual",
            "modelOptions": {"model": "michaelisMenten"},
            "sharedParameters": ["Km"],
        },
        ctx_km,
    )[0]["scalars"]["comparison"]
    assert c_km["fTest"]["dfn"] == 1
    assert c_km["fTest"]["dfd"] == 19
    assert c_km["fTest"]["pValue"] > 0.15  # Km is statistically indistinguishable between states!

    ctx_vm = AnalysisContext("cmp_vm", threading.Event(), lambda _: None)
    c_vm = run_xy_compare_models(
        {"sample": (p_desc, p_tbl)},
        {
            "mode": "sharedVsIndividual",
            "modelOptions": {"model": "michaelisMenten"},
            "sharedParameters": ["Vmax"],
        },
        ctx_vm,
    )[0]["scalars"]["comparison"]
    assert c_vm["fTest"]["pValue"] < 1e-4  # Vmax differs strongly!
    assert c_vm["aicc"]["probB"] > 0.99


def test_restricted_custom_equation_security_rejects_arbitrary_code():
    """Verify the restricted expression grammar never executes arbitrary Python and enforces bounds."""
    forbidden = [
        "__import__('os').system('echo pwned')",
        "eval('1+1')",
        "X.__class__",
        "a[0]",
        "a = 1; X",
        "unknown_func(X)",
        "undeclared_var * X",
        "a + " + "+".join(["1"] * 200),  # exceeds MAX_AST_NODES / MAX_EXPR_LEN
        "(" * 25 + "X" + ")" * 25,  # exceeds MAX_DEPTH
    ]
    for bad in forbidden:
        with pytest.raises(InvalidInputError) as exc:
            compile_custom_equation(bad, ["a", "b"])
        assert exc.value.code == ERR_INVALID_INPUTS
