"""Equations with a constant for each data set, checked against independent fits."""

from __future__ import annotations

import threading

import numpy as np
import pytest
from scipy import optimize

from graphy_worker.errors import InvalidInputError
from graphy_worker.stats import OPERATIONS
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.equations import CATALOG
from graphy_worker.stats.validate import defaults, prepare

from test_settings import sample

OP = "xy.nonlinear_regression"


def fit(x, columns, **options):
    context = AnalysisContext("t", threading.Event(), lambda *_: None)
    chosen, inputs = prepare(OP, defaults(OP) | options, {"sample": sample("xy", np.column_stack([x, *columns]))})
    return OPERATIONS[OP][1](inputs, chosen, context)


def estimates(tabs, name="c0"):
    return tabs[0]["scalars"][name]["parameters"]


S = np.array([1, 2, 4, 8, 16, 32, 64.0])
DOSE = np.logspace(-9, -4, 11)
TIME = np.linspace(0, 60, 16)
CASES = {
    "competitiveInhibition": (S, [0, 5, 20], dict(Vmax=100, Km=6, Ki=4), lambda x, c, V, K, Ki: V * x / (K * (1 + c / Ki) + x)),
    "noncompetitiveInhibition": (S, [0, 5, 20], dict(Vmax=100, Km=6, Ki=4), lambda x, c, V, K, Ki: V / (1 + c / Ki) * x / (K + x)),
    "uncompetitiveInhibition": (S, [0, 5, 20], dict(Vmax=100, Km=6, AlphaKi=4), lambda x, c, V, K, Ki: V * x / (K + x * (1 + c / Ki))),
    "mixedInhibition": (
        S, [0, 5, 20], dict(Vmax=100, Km=6, Ki=4, Alpha=3),
        lambda x, c, V, K, Ki, a: V * x / (K * (1 + c / Ki) + x * (1 + c / (a * Ki))),
    ),
    "associationKinetics": (
        TIME, [1e-9, 5e-9, 2e-8], dict(Kon=5e6, Koff=0.02, Bmax=900),
        lambda x, c, on, off, B: B * c / (c + off / on) * (1 - np.exp(-(on * c + off) * x)),
    ),
    "schild": (
        np.log10(DOSE), [0, 1e-8, 1e-7, 1e-6], dict(Bottom=5, Top=100, LogEC50=-7.5, HillSlope=1.1, pA2=8.2, SchildSlope=0.95),
        lambda x, c, lo, hi, e, h, pa, s: lo + (hi - lo) / (1 + 10 ** ((e + np.log10(1 + (c * 10**pa) ** s) - x) * h)),
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_recovers_the_truth_and_agrees_with_another_fit(key):
    x, constants, truth, curve = CASES[key]
    options = dict(model=key, xScale="log" if key == "schild" else "linear", intervals="symmetric",
                   setValues={f"c{i}": c for i, c in enumerate(constants)})
    clean = [curve(x, c, *truth.values()) for c in constants]
    for name, info in estimates(fit(x, clean, **options)).items():
        assert info["value"] == pytest.approx(truth[name], rel=1e-5, abs=1e-5)

    noisy = [y + np.random.default_rng(7 + i).normal(0, 0.01 * np.max(clean), x.size) for i, y in enumerate(clean)]
    found = estimates(fit(x, noisy, **options))
    c = np.repeat(constants, x.size)
    unit = np.abs(np.array(list(truth.values())))
    theta, cov = optimize.curve_fit(
        lambda xx, *p: curve(xx, c, *(np.array(p) * unit)), np.tile(x, len(constants)), np.concatenate(noisy),
        p0=np.sign(list(truth.values())), method="lm", ftol=1e-14, xtol=1e-14,
    )
    for name, value, error in zip(truth, theta * unit, np.sqrt(np.diag(cov)) * unit):
        assert found[name]["value"] == pytest.approx(value, rel=2e-5)
        assert found[name]["se"] == pytest.approx(error, rel=2e-3)


def test_schild_gives_the_same_answer_on_both_x_scales():
    x, constants, truth, curve = CASES["schild"]
    columns = [curve(x, c, *truth.values()) + np.random.default_rng(i).normal(0, 1, x.size) for i, c in enumerate(constants)]
    sets = {f"c{i}": c for i, c in enumerate(constants)}
    log = estimates(fit(x, columns, model="schild", xScale="log", setValues=sets))
    plain = estimates(fit(DOSE, columns, model="schild", setValues=sets))
    assert np.log10(plain["EC50"]["value"]) == pytest.approx(log["LogEC50"]["value"], rel=1e-6)
    for name in ("pA2", "SchildSlope", "Top"):
        assert plain[name]["value"] == pytest.approx(log[name]["value"], rel=1e-5)
        assert plain[name]["ciLower"] == pytest.approx(log[name]["ciLower"], rel=1e-3)


def test_typed_constants_shift_ki():
    x = np.linspace(-10, -4, 13)
    hot, kd, log_ki = 2.0, 1.0, -7.2
    y = 200 + 1800 / (1 + 10 ** (x - log_ki) / (1 + hot / kd))
    found = estimates(fit(x, [y], model="oneSiteKi", xScale="log", constants=dict(Hot=hot, Kd=kd)))
    assert found["LogKi"]["value"] == pytest.approx(log_ki, abs=1e-6)
    et, s, km, ki = 1.0, 10.0, 5.0, 0.3
    inhibitor = np.linspace(0, 8, 12)
    q = ki * (1 + s / km)
    b = et + inhibitor + q
    y = 50 * (1 - (b - np.sqrt(b * b - 4 * et * inhibitor)) / (2 * et))
    found = estimates(fit(inhibitor, [y], model="morrison", constants=dict(Et=et, S=s, Km=km)))
    assert found["Ki"]["value"] == pytest.approx(ki, rel=1e-5)


def test_refuses_to_guess_a_missing_constant():
    x, constants, truth, curve = CASES["competitiveInhibition"]
    columns = [curve(x, c, *truth.values()) for c in constants]
    for sets in (None, {"c0": 0, "c1": 5}, {"c0": 0, "c1": 5, "c2": -1}, {"c0": 5, "c1": 5, "c2": 5}):
        with pytest.raises(InvalidInputError) as caught:
            fit(x, columns, model="competitiveInhibition", **({"setValues": sets} if sets else {}))
        assert "Inhibitor concentration" in str(caught.value)
    with pytest.raises(InvalidInputError, match="two data sets"):
        fit(x, columns[:1], model="competitiveInhibition", setValues={"c0": 1})
    with pytest.raises(InvalidInputError, match="Substrate concentration"):
        fit(S, columns[:1], model="morrison", constants={"Et": 1, "Km": 2})


def test_every_named_constant_is_described():
    for spec in CATALOG.values():
        for item in [*spec.needs, *([spec.perSet] if spec.perSet else [])]:
            assert item["name"] in spec.formula and item["label"]
