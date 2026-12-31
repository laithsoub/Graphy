"""Robust Lorentzian objective (Motulsky & Brown 2006): same equation, less influence for outliers."""

import threading

import numpy as np
import pytest
from scipy import optimize

from graphy_worker.errors import InvalidInputError
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.compare_models import run_xy_compare_models
from graphy_worker.stats.nonlinear_regression import run_xy_nonlinear_regression
from test_nonlinear_and_compare import _xy_table

X = np.arange(0, 12, 0.5)
CLEAN = 5 + 90 * np.exp(-0.4 * X) + np.random.default_rng(7).normal(0, 1.5, X.size)
CONTAMINATED = CLEAN.copy()
CONTAMINATED[[8, 17]] += [70, 55]


def fit(ys, x=X, runner=run_xy_nonlinear_regression, **options):
    series = [dict(id=f"s{i}", title=f"S{i}", replicates=1) for i in range(len(ys))]
    desc, table = _xy_table(x, series, [[y] for y in ys])
    ctx = AnalysisContext("robust", threading.Event(), lambda _: None)
    options = {"model": "onePhaseDecay", **options}
    return runner({"sample": (desc, table)}, options, ctx), {w["code"] for w in ctx.warnings}


def best(ys, **options):
    return fit(ys, **options)[0][0]["scalars"]["s0"]["bestFit"]


def test_clean_control_agrees_with_least_squares():
    robust, squares = best([CLEAN], objective="robust"), best([CLEAN])
    for name, tolerance in [("Y0", 2), ("Plateau", 1), ("K", 0.03)]:
        assert robust[name] == pytest.approx(squares[name], abs=tolerance)


def test_outliers_move_least_squares_but_not_the_robust_curve():
    reference = best([CLEAN], objective="robust")
    robust, squares = best([CONTAMINATED], objective="robust"), best([CONTAMINATED])
    assert robust["K"] == pytest.approx(reference["K"], rel=0.05)
    assert robust["Plateau"] == pytest.approx(reference["Plateau"], abs=1)
    assert abs(squares["K"] - reference["K"]) > 5 * abs(robust["K"] - reference["K"])


def test_solution_is_stationary_and_rsdr_consistent():
    tabs, _ = fit([CONTAMINATED], objective="robust")
    scalars = tabs[0]["scalars"]["s0"]
    p, rsdr = scalars["bestFit"], scalars["rsdr"]
    names = ("Y0", "Plateau", "K")

    def merit(v):
        r = CONTAMINATED - (v[1] + (v[0] - v[1]) * np.exp(-v[2] * X))
        return np.sum(np.log1p((r / rsdr) ** 2)), r

    found = np.array([p[n] for n in names])
    value, resid = merit(found)
    n, k = X.size, 3
    assert rsdr == pytest.approx(np.percentile(abs(resid), 68.26894921) * n / (n - k), rel=1e-6)
    independent = optimize.minimize(lambda v: merit(v)[0], found * 1.05, method="Nelder-Mead",
                                    options=dict(xatol=1e-10, fatol=1e-13, maxiter=20000))
    assert value <= independent.fun + 1e-9
    assert found == pytest.approx(independent.x, rel=1e-5)
    rows = np.array([[r[5], r[6]] for r in tabs[3]["tables"][0]["rows"]])
    assert rows[:, 1] == pytest.approx(1 / (1 + (rows[:, 0] / rsdr) ** 2))
    assert rows[[8, 17], 1].max() < 0.01 < 0.05 < np.median(rows[:, 1])


def test_unavailable_statistics_are_blank_and_explained():
    tabs, warnings = fit([CONTAMINATED], objective="robust")
    scalars = tabs[0]["scalars"]["s0"]
    assert "robustFit" in warnings
    assert all(scalars[key] is None for key in ("sse", "syx", "rSquared", "adjustedRSquared", "aicc", "lackOfFitP"))
    assert all(v["se"] is None and v["ciLower"] is None for v in scalars["parameters"].values())
    assert tabs[1]["tables"][0]["columns"][-1]["key"] == "rsdr"


def test_default_output_is_unchanged():
    implicit, _ = fit([CONTAMINATED])
    explicit, warnings = fit([CONTAMINATED], objective="leastSquares")
    assert implicit == explicit and not warnings
    assert "rsdr" not in implicit[0]["scalars"]["s0"]
    assert len(implicit[3]["tables"][0]["columns"]) == 6


def test_exact_curve_with_one_outlier():
    y = 5 + 90 * np.exp(-0.4 * X)
    y[4] += 300
    assert best([y], objective="robust") == pytest.approx(dict(Y0=95, Plateau=5, K=0.4), rel=1e-6)


@pytest.mark.parametrize("unit", [1e-9, 1e6])
def test_robust_fit_does_not_depend_on_units(unit):
    dose = np.repeat([0.1, 0.3, 1, 3, 10, 30, 100, 300, 1000.0], 3)
    y = 5 + 95 * dose / (12 + dose) + np.random.default_rng(2).normal(0, 3, dose.size)
    y[13] = 400
    a = best([y], x=dose, model="fourPL", objective="robust")
    b = best([y * 1e-6], x=dose * unit, model="fourPL", objective="robust")
    assert b["EC50"] / unit == pytest.approx(a["EC50"], rel=1e-4)
    assert b["Top"] * 1e6 == pytest.approx(a["Top"], rel=1e-4)
    assert a["Bottom"] < a["Top"]


def test_global_robust_fit_shares_rate():
    second = 5 + 40 * np.exp(-0.4 * X) + np.random.default_rng(9).normal(0, 1.5, X.size)
    tabs, _ = fit([CONTAMINATED, second], sharedParameters=["K", "Plateau"], objective="robust")
    diag = tabs[1]["scalars"]
    assert diag["objective"] == "robust" and diag["df"] == 2 * X.size - 4
    assert diag["sharedEstimates"]["K"] == pytest.approx(0.4, abs=0.03)
    assert diag["sse"] is None and diag["aicc"] is None
    assert diag["rsdr"] == pytest.approx(1.5, rel=0.4)


def test_weighted_robust_fit_uses_relative_residuals():
    y = (5 + 90 * np.exp(-0.4 * X)) * (1 + 0.05 * np.sin(5 * X))
    y[6] *= 4
    tabs, _ = fit([y], weighting="1/Y^2", objective="robust")
    assert tabs[0]["scalars"]["s0"]["rsdr"] < 0.1
    assert tabs[0]["scalars"]["s0"]["bestFit"]["K"] == pytest.approx(0.4, abs=0.03)


def test_rejects_unsupported_requests():
    with pytest.raises(InvalidInputError, match="objective"):
        fit([CLEAN], objective="huber")
    with pytest.raises(InvalidInputError, match="more observations"):
        fit([CLEAN[:5]], x=X[:5], objective="robust", model="fourPL")
    for options in (
        dict(mode="sharedVsIndividual", modelOptions=dict(model="onePhaseDecay", objective="robust")),
        dict(modelA=dict(model="fourPL", objective="robust"), modelB=dict(model="fivePL")),
    ):
        with pytest.raises(InvalidInputError, match="cannot be compared"):
            fit([CLEAN, CLEAN], runner=run_xy_compare_models, **options)
