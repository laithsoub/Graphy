"""Profile-likelihood confidence limits, checked against R and against their own definition."""

import threading

import numpy as np
import pytest
from scipy import stats

from graphy_worker.errors import InvalidInputError
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.nonlinear_regression import run_xy_nonlinear_regression
from test_nonlinear_and_compare import _xy_table

# Bates & Watts (1988), Puromycin with treated cells.
CONC = [0.02, 0.02, 0.06, 0.06, 0.11, 0.11, 0.22, 0.22, 0.56, 0.56, 1.1, 1.1]
RATE = [76, 47, 97, 107, 123, 139, 159, 152, 191, 201, 207, 200]
LOG_DOSE = np.array([-9, -8.5, -8, -7.5, -7, -6.5, -6] * 2)
FULL = np.array([2, 3, 9, 20, 42, 61, 72, 1, 5, 8, 22, 38, 63, 75.0])


def fit(x, ys, **options):
    x = np.asarray(x, float)
    series = [dict(id=f"s{i}", title=f"S{i}", replicates=1) for i in range(len(ys))]
    desc, table = _xy_table(x, series, [[np.asarray(y, float)] for y in ys])
    ctx = AnalysisContext("profile", threading.Event(), lambda _: None)
    tabs = run_xy_nonlinear_regression({"sample": (desc, table)}, {"intervals": "profile", **options}, ctx)
    return tabs, {w["code"]: w["message"] for w in ctx.warnings}


def params(tabs, series="s0"):
    return tabs[0]["scalars"][series]["parameters"]


def limits(tabs, name, series="s0"):
    p = params(tabs, series)[name]
    return p["ciLower"], p["ciUpper"]


def test_puromycin_matches_r():
    # confint(nls(rate ~ Vm * conc / (K + conc))) interpolates, so it is good to about four digits.
    tabs, warnings = fit(CONC, [RATE], model="michaelisMenten")
    assert limits(tabs, "Vmax") == pytest.approx((197.302, 229.290), abs=2e-3)
    assert limits(tabs, "Km") == pytest.approx((0.046925, 0.086160), abs=1e-5)
    assert not warnings


def test_dnase_logistic_matches_r():
    conc = np.repeat([0.048828125, 0.1953125, 0.390625, 0.78125, 1.5625, 3.125, 6.25, 12.5], 2)
    density = [0.017, 0.018, 0.121, 0.124, 0.206, 0.215, 0.377, 0.374, 0.614, 0.609, 1.019, 1.001, 1.334, 1.364, 1.730, 1.710]
    tabs, _ = fit(
        np.log(conc), [density], model="custom", equation="Asym/(1+exp((xmid-X)/scal))",
        parameters=[dict(name="Asym", initial=3), dict(name="xmid", initial=0), dict(name="scal", initial=1)],
    )
    assert limits(tabs, "Asym") == pytest.approx((2.193544, 2.538804), rel=1e-4)
    assert limits(tabs, "xmid") == pytest.approx((1.321454, 1.678751), rel=1e-4)
    assert limits(tabs, "scal") == pytest.approx((0.974307, 1.114939), rel=1e-4)


@pytest.mark.parametrize("weighting", ["none", "1/Y^2"])
@pytest.mark.parametrize("level", [0.8, 0.95])
def test_each_limit_is_where_fixing_the_parameter_becomes_significant(weighting, level):
    options = dict(model="fourPL", xScale="log", weighting=weighting, confidenceLevel=level)
    tabs, _ = fit(LOG_DOSE, [FULL], **options)
    whole = tabs[0]["scalars"]["s0"]
    t = stats.t.ppf(0.5 + level / 2, whole["df"])
    for name in ("Bottom", "Top", "LogEC50", "HillSlope"):
        for value in limits(tabs, name):
            held, _ = fit(LOG_DOSE, [FULL], **options, constraints={name: {"fixed": value}})
            rise = held[0]["scalars"]["s0"]["sse"] / whole["sse"] - 1
            assert rise == pytest.approx(t * t / whole["df"], rel=1e-3)


def test_limits_do_not_depend_on_how_the_equation_is_written():
    logged, _ = fit(LOG_DOSE, [FULL], model="fourPL", xScale="log")
    linear, _ = fit(10.0**LOG_DOSE, [FULL], model="fourPL")
    assert np.log10(limits(linear, "EC50")) == pytest.approx(limits(logged, "LogEC50"), abs=1e-5)
    for name in ("Bottom", "Top", "HillSlope"):
        assert limits(linear, name) == pytest.approx(limits(logged, name), rel=1e-4)
    # The usual symmetric interval gives two different answers.
    a = limits(fit(LOG_DOSE, [FULL], model="fourPL", xScale="log", intervals="symmetric")[0], "LogEC50")
    b = limits(fit(10.0**LOG_DOSE, [FULL], model="fourPL", intervals="symmetric")[0], "EC50")
    assert abs(np.log10(b[0]) - a[0]) > 1e-3


def test_a_straight_model_gives_the_symmetric_interval():
    x = np.arange(10.0)
    y = 2 + 3 * x - 0.4 * x**2 + np.random.default_rng(1).normal(0, 0.5, 10)
    a, b = (fit(x, [y], model="quadratic", intervals=i)[0] for i in ("profile", "symmetric"))
    for name in "ABC":
        assert limits(a, name) == pytest.approx(limits(b, name), rel=1e-5)


def test_a_curve_that_never_levels_off_has_no_upper_limit():
    keep = LOG_DOSE <= -7
    tabs, warnings = fit(LOG_DOSE[keep], [FULL[keep]], model="fourPL", xScale="log")
    low, high = limits(tabs, "Top")
    assert high is None and 40 < low < 50
    assert limits(tabs, "LogEC50")[1] is None
    assert None not in limits(tabs, "HillSlope")
    status = {r[1]: r[-1] for r in tabs[0]["tables"][0]["rows"]}
    assert status["Top"] == "Fitted, no upper limit" and status["HillSlope"] == "Fitted"
    assert "Top (no upper limit)" in warnings["openInterval"]


def test_unidentifiable_parameters_are_open_and_the_rest_are_not():
    x = np.arange(8.0)
    y = 1 + 2 * x + np.array([0.1, -0.2, 0.1, 0, 0.2, -0.1, -0.2, 0.1])
    tabs, warnings = fit(x, [y], model="custom", equation="A+B+C*X", parameters=["A", "B", "C"])
    assert limits(tabs, "A") == (None, None) == limits(tabs, "B")
    low, high = limits(tabs, "C")
    assert low < 2 < high and high - low < 0.2
    assert "ambiguousFit" in warnings


def test_global_fit_limits_follow_the_same_rule():
    x = np.arange(10.0)
    rng = np.random.default_rng(3)
    ys = [2 + a * np.exp(-0.5 * x) + rng.normal(0, 0.4, 10) for a in (8, 15, 11)]
    options = dict(model="onePhaseDecay", sharedParameters=["K", "Plateau"])
    tabs, _ = fit(x, ys, **options)
    pooled = tabs[1]["scalars"]
    assert limits(tabs, "K", "s0") == limits(tabs, "K", "s2")
    t = stats.t.ppf(0.975, pooled["df"])
    for value in limits(tabs, "K"):
        held, _ = fit(x, ys, model="onePhaseDecay", sharedParameters=["Plateau"], constraints={"K": {"fixed": value}})
        rise = held[1]["scalars"]["sse"] / pooled["sse"] - 1
        assert rise == pytest.approx(t * t / pooled["df"], rel=1e-3)
    low, high = limits(tabs, "Y0", "s1")
    assert low < params(tabs, "s1")["Y0"]["value"] < high
    # Units change the limits by the same factor and nothing else.
    scaled, _ = fit(x * 1e-9, [y * 1e-6 for y in ys], **options)
    assert np.array(limits(scaled, "K")) * 1e-9 == pytest.approx(np.array(limits(tabs, "K")), rel=1e-4)


def test_exact_data_fixed_values_and_robust_fits():
    x = np.arange(8.0)
    exact = 2 + 8 * np.exp(-0.5 * x)
    tabs, _ = fit(x, [exact], model="onePhaseDecay", constraints={"Plateau": {"fixed": 2}})
    assert limits(tabs, "K") == pytest.approx((0.5, 0.5), abs=1e-6)
    assert limits(tabs, "Plateau") == (None, None)
    noisy = exact + np.random.default_rng(2).normal(0, 0.3, 8)
    tabs, _ = fit(x, [noisy], model="onePhaseDecay", objective="robust")
    assert limits(tabs, "K") == (None, None)
    with pytest.raises(InvalidInputError):
        fit(x, [noisy], model="onePhaseDecay", intervals="other")


def test_a_better_curve_found_on_the_way_replaces_the_fit():
    x = np.linspace(0, 10, 40)
    y = 5 * np.sin(1.7 * x) + np.random.default_rng(5).normal(0, 0.3, 40)
    start = [dict(name="A", initial=1), dict(name="W", initial=1.25)]
    options = dict(model="custom", equation="A*sin(W*X)", parameters=start)
    plain = fit(x, [y], intervals="symmetric", **options)[0][0]["scalars"]["s0"]["sse"]
    tabs, _ = fit(x, [y], **options)
    assert plain > 400  # Stuck at the wrong frequency.
    assert tabs[0]["scalars"]["s0"]["sse"] < 5
    assert limits(tabs, "W") == pytest.approx((1.7, 1.7), abs=0.02)
