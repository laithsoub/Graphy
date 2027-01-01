"""Equation catalog, reference fits, domains and constraints."""

import threading

import numpy as np
import pyarrow as pa
import pytest

from graphy_worker.errors import InvalidInputError
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.equations import CATALOG
from graphy_worker.stats.nonlinear_regression import (
    build_model_definition,
    run_xy_nonlinear_regression,
)
from test_nonlinear_and_compare import _xy_table, MISRA_X, MISRA_Y


def fit(model, x, y, exclude_first=False, **options):
    desc, table = _xy_table(x, [dict(id="a", title="Trial", replicates=1)], [[y]])
    if exclude_first:
        table = table.set_column(
            4, table.schema.field(4), pa.array([True] + [False] * (len(x) - 1))
        )
    tabs = run_xy_nonlinear_regression(
        {"sample": (desc, table)},
        {"model": model, **options},
        AnalysisContext("models", threading.Event(), lambda _: None),
    )
    assert [t["id"] for t in tabs] == ["summary", "diagnostics", "curve", "residuals"]
    return tabs[0]["scalars"]["a"]


@pytest.mark.parametrize("key", CATALOG)
def test_catalog_dispatch(key):
    spec = CATALOG[key]
    assert set(spec.positive).issubset(spec.parameters)
    for name in (key, *spec.aliases):
        for scale in ("log", "linear") if spec.logFormula else ("linear",):
            model = build_model_definition(dict(model=name, xScale=scale, constants={n["name"]: 1 for n in spec.needs}))
            assert model.param_names == spec.names(scale)
            assert set(model.default_bounds) == set(spec.positive).intersection(
                model.param_names
            )


def test_association_misra1a_excluding_outlier():
    result = fit("associationZero", [-1, *MISRA_X], [1e9, *MISRA_Y], exclude_first=True)
    assert result["n"] == 14
    assert result["bestFit"] == pytest.approx(
        dict(Plateau=238.94212918, K=0.00055015643181), rel=1e-6
    )
    assert result["parameters"]["K"]["se"] == pytest.approx(
        0.0000072668688436, rel=1e-4
    )
    assert result["sse"] == pytest.approx(0.12455138894, rel=1e-6)


@pytest.mark.parametrize(
    "key,func,expected",
    [
        (
            "onePhaseDecay",
            lambda x: 2 + 10 * np.exp(-0.4 * x),
            dict(Y0=12, Plateau=2, K=0.4),
        ),
        ("decayZero", lambda x: 8 * np.exp(-0.35 * x), dict(Y0=8, K=0.35)),
        ("oneSiteBinding", lambda x: 25 * x / (x + 3), dict(Bmax=25, Kd=3)),
        (
            "oneSiteTotal",
            lambda x: 25 * x / (x + 3) + 0.4 * x,
            dict(Bmax=25, Kd=3, NS=0.4),
        ),
        (
            "gaussianPeak",
            lambda x: 1 - 3 * np.exp(-((x - 5) ** 2) / 8),
            dict(Baseline=1, Amplitude=-3, Center=5, Sigma=2),
        ),
        (
            "lorentzianPeak",
            lambda x: 5 + 7 / (1 + ((x - 3) / 1.5) ** 2),
            dict(Baseline=5, Amplitude=7, Center=3, HWHM=1.5),
        ),
        ("quadratic", lambda x: (x - 1) * (x + 2), dict(A=-2, B=1, C=1)),
    ],
)
def test_known_parameters(key, func, expected):
    x = np.linspace(12, 0, 49)
    result = fit(key, x, func(x))
    assert result["converged"]
    assert result["bestFit"] == pytest.approx(expected, rel=1e-6)


def test_fit_constraints_and_domain():
    result = fit(
        "associationZero",
        MISRA_X,
        MISRA_Y,
        constraints={
            "Plateau": {"fixed": 239},
            "K": {"lower": 0.0001, "upper": 0.01, "initial": 0.002},
        },
    )
    assert result["parameters"]["Plateau"]["fixed"] and result["df"] == 13
    with pytest.raises(InvalidInputError, match="range"):
        fit("associationZero", MISRA_X, MISRA_Y, constraints={"K": {"fixed": -1}})
    with pytest.raises(InvalidInputError, match="X ≥ 0"):
        fit("oneSiteTotal", [-1, *MISRA_X], [0, *MISRA_Y])
    with pytest.raises(InvalidInputError, match="distinct"):
        fit("gaussianPeak", [1] * 14, MISRA_Y)


@pytest.mark.parametrize("s", [0.0001, 0.2, 1, 10000])
def test_asymmetric_midpoint_across_allowed_range(s):
    for scale, center, x in [("linear", "EC50", 10), ("log", "LogEC50", 1)]:
        model = build_model_definition(dict(model="5pl", xScale=scale))
        parameters = dict(Bottom=2, Top=12, S=s, HillSlope=-2)
        parameters[center] = x
        assert model.evaluate(np.array([float(x)]), parameters)[0] == pytest.approx(
            7, abs=1e-9
        )


def test_shared_rate_comparison_for_two_decays():
    from graphy_worker.stats.compare_models import run_xy_compare_models

    x = np.arange(15)
    noise = np.sin(x) * 0.01
    sample = _xy_table(
        x,
        [dict(id=k, title=k, replicates=1) for k in ("a", "b")],
        [[8 * np.exp(-0.2 * x) + noise], [10 * np.exp(-0.7 * x) + noise]],
    )
    result = run_xy_compare_models(
        {"sample": sample},
        dict(
            mode="sharedVsIndividual",
            modelOptions=dict(model="decayZero"),
            sharedParameters=["K"],
        ),
        AnalysisContext("global", threading.Event(), lambda _: None),
    )
    f_test = result[0]["scalars"]["comparison"]["fTest"]
    assert f_test["dfn"] == 1 and f_test["dfd"] == 26 and f_test["pValue"] < 1e-6
