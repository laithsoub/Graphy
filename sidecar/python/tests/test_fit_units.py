"""Fits must not depend on concentration units, rounding noise or a mirrored start."""

import threading

import numpy as np
import pytest

from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.nonlinear_regression import run_xy_nonlinear_regression
from test_nonlinear_and_compare import _xy_table

DOSE = np.repeat([0.1, 0.3, 1, 3, 10, 30, 100, 300, 1000.0], 3)


def fit(x, ys, **options):
    series = [dict(id=f"s{i}", title=f"S{i}", replicates=1) for i in range(len(ys))]
    desc, table = _xy_table(x, series, [[y] for y in ys])
    ctx = AnalysisContext("units", threading.Event(), lambda _: None)
    tabs = run_xy_nonlinear_regression({"sample": (desc, table)}, options, ctx)
    return tabs[0]["scalars"], {w["code"] for w in ctx.warnings}


@pytest.mark.parametrize("model,name", [("fourPL", "EC50"), ("michaelisMenten", "Km"), ("oneSiteBinding", "Kd")])
@pytest.mark.parametrize("unit", [1e-3, 1e-9, 1e-12])
def test_same_fit_in_any_concentration_unit(model, name, unit):
    y = 95 * DOSE / (12 + DOSE) + np.random.default_rng(3).normal(0, 2, DOSE.size)
    reference, _ = fit(DOSE, [y], model=model)
    scaled, warnings = fit(DOSE * unit, [y], model=model)
    expected, actual = reference["s0"]["parameters"][name], scaled["s0"]["parameters"][name]
    assert not warnings and not scaled["s0"]["ambiguous"]
    for key in ("value", "se", "ciLower", "ciUpper"):
        assert actual[key] / unit == pytest.approx(expected[key], rel=1e-5)
    assert scaled["s0"]["sse"] == pytest.approx(reference["s0"]["sse"], rel=1e-9)


@pytest.mark.parametrize("unit", [1e-9, 1e-12])
def test_global_fit_in_molar(unit):
    rng = np.random.default_rng(0)
    ys = [v * DOSE / (12 + DOSE) + rng.normal(0, v / 50, DOSE.size) for v in (50, 100)]
    options = dict(model="michaelisMenten", sharedParameters=["Km"])
    expected = fit(DOSE, ys, **options)[0]["s0"]["parameters"]["Km"]
    actual = fit(DOSE * unit, ys, **options)[0]["s0"]["parameters"]["Km"]
    assert actual["value"] / unit == pytest.approx(expected["value"], rel=1e-5)
    assert actual["se"] / unit == pytest.approx(expected["se"], rel=1e-5)


@pytest.mark.parametrize("objective", ["leastSquares", "robust"])
@pytest.mark.parametrize("hill", [1, -1])
def test_dose_response_keeps_bottom_below_top(hill, objective):
    x = np.repeat(np.arange(-9, -3.5, 0.5), 3)
    for seed in range(40):
        noise = np.random.default_rng(seed).normal(0, 4, x.size)
        y = 5 + 95 / (1 + 10 ** ((-6.5 - x) * hill)) + noise
        best = fit(x, [y], model="fourPL", xScale="log", objective=objective)[0]["s0"]["bestFit"]
        assert best["Bottom"] < best["Top"], seed
        assert best["HillSlope"] * hill > 0, seed


def test_start_at_rounding_noise_still_moves():
    x = np.linspace(-5, 5, 41)
    y = 3 + 10 * np.exp(-0.5 * (x / 1.2) ** 2)
    best = fit(x, [y], model="gaussianPeak", constraints={
        "Baseline": {"initial": 1e-17}, "Center": {"initial": 1e-20}})[0]["s0"]["bestFit"]
    assert best["Baseline"] == pytest.approx(3, abs=1e-6)
    assert abs(best["Center"]) < 1e-6


def test_custom_start_far_from_a_tiny_parameter():
    best = fit(DOSE * 1e-9, [95 * DOSE / (12 + DOSE)], model="custom", equation="V*X/(K+X)",
               parameters=[dict(name="V", initial=80), dict(name="K", initial=1e-6, lower=0)])[0]["s0"]["bestFit"]
    assert best["K"] == pytest.approx(12e-9, rel=1e-5)


def test_individual_fit_at_a_limit_omits_intervals():
    y = 5 + 95 * DOSE / (12 + DOSE) + np.random.default_rng(1).normal(0, 3, DOSE.size)
    result, warnings = fit(DOSE, [y], model="fourPL",
                           constraints={"Top": {"upper": 80}, "HillSlope": {"lower": 0.1}})
    assert "activeBound" in warnings
    assert result["s0"]["bestFit"]["Top"] == pytest.approx(80, abs=1e-4)
    assert all(p["se"] is None and p["ciLower"] is None for p in result["s0"]["parameters"].values())


@pytest.mark.parametrize("unit", [1e-9, 1e-6, 1e6])
def test_same_fit_in_any_response_unit(unit):
    y = 5 + 95 * DOSE / (12 + DOSE) + np.random.default_rng(5).normal(0, 3, DOSE.size)
    expected = fit(DOSE, [y], model="fourPL")[0]["s0"]["parameters"]
    actual = fit(DOSE, [y * unit], model="fourPL")[0]["s0"]["parameters"]
    for name, factor in [("EC50", 1), ("HillSlope", 1), ("Top", unit), ("Bottom", unit)]:
        assert actual[name]["value"] / factor == pytest.approx(expected[name]["value"], rel=1e-5)
        assert actual[name]["se"] / factor == pytest.approx(expected[name]["se"], rel=1e-5)
