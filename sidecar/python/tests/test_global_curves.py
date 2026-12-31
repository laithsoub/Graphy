"""Global fits use a single weighted Jacobian across all selected Y series."""

import threading

import numpy as np
import pyarrow as pa
import pytest

from graphy_worker.errors import InvalidInputError
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.nonlinear_regression import run_xy_nonlinear_regression
from test_nonlinear_and_compare import _xy_table


def run(shared, *, noise=0, **options):
    x = np.arange(10.0)
    series = [dict(id=k, title=k, replicates=1) for k in ("a", "b")]
    ys = [
        2 + amp * np.exp(-0.25 * x) + noise * np.sin(x + i)
        for i, amp in enumerate([8, 18])
    ]
    ys[0][0] = 2000
    desc, table = _xy_table(x, series, [[y] for y in ys])
    table = table.set_column(4, table.schema.field(4), pa.array([True] + [False] * 9))
    ctx = AnalysisContext("joint", threading.Event(), lambda _: None)
    tabs = run_xy_nonlinear_regression(
        {"sample": (desc, table)},
        dict(model="onePhaseDecay", sharedParameters=shared, **options),
        ctx,
    )
    curve = pa.ipc.open_stream(ctx.attachments[0][1]).read_all()
    return tabs, curve


def test_common_rate_separate_amplitudes_and_exclusions():
    tabs, curve = run(
        ["K"], constraints={"Plateau": {"fixed": 2}, "K": {"lower": 0.1, "upper": 0.4}}
    )
    summary, diag, _, resid = tabs
    assert diag["scalars"]["n"] == 19
    assert diag["scalars"]["k"] == 3
    assert diag["scalars"]["df"] == 16
    assert diag["scalars"]["sharedEstimates"] == pytest.approx({"K": 0.25})
    assert diag["tables"][0]["rows"][0][:3] == ["Global fit", 19, 16]
    assert len(resid["tables"][0]["rows"]) == 19
    assert max(abs(r[5]) for r in resid["tables"][0]["rows"]) < 1e-8
    for name, y0, first in [("a", 10, 1), ("b", 20, 0)]:
        fit = summary["scalars"][name]
        assert fit["bestFit"] == pytest.approx(dict(Y0=y0, K=0.25, Plateau=2))
        assert fit["parameters"]["Plateau"]["fixed"]
        assert fit["parameters"]["K"]["shared"]
        assert not fit["parameters"]["Y0"]["shared"]
        rows = [r for r in curve.to_pylist() if r["series"] == name]
        assert len(rows) == 150 and rows[0]["x"] == first
        for row in rows:
            assert row["yFit"] == pytest.approx(2 + (y0 - 2) * np.exp(-0.25 * row["x"]))


def test_joint_covariance_matches_analytic_jacobian():
    tabs, _ = run(["K", "Plateau"], noise=0.05, weighting="1/Y^2")
    fit = tabs[0]["scalars"]
    d = tabs[1]["scalars"]
    assert d["df"] == 15
    jac = []
    for name, _, x, y, _, _ in tabs[3]["tables"][0]["rows"]:
        p = fit[name]["bestFit"]
        decay = np.exp(-p["K"] * x)
        jac.append(
            np.array(
                [
                    1 - decay,
                    -x * (p["Y0"] - p["Plateau"]) * decay,
                    decay if name == "a" else 0,
                    decay if name == "b" else 0,
                ]
            )
            / y
        )
    j = np.asarray(jac)
    se = np.sqrt(np.diag(np.linalg.inv(j.T @ j)) * d["sse"] / 15)
    for i, name in enumerate(["a", "b"]):
        params = fit[name]["parameters"]
        for param, index in [("Plateau", 0), ("K", 1), ("Y0", 2 + i)]:
            assert params[param]["se"] == pytest.approx(se[index], rel=1e-5)
            assert (
                params[param]["ciLower"]
                < params[param]["value"]
                < params[param]["ciUpper"]
            )


@pytest.mark.parametrize(
    "shared,options",
    [
        (["unknown"], {}),
        (["K"], dict(series=["a"])),
        (["K"], dict(constraints={"K": {"fixed": 0.25}})),
        (["K"], dict(constraints={"K": {"lower": 0.5, "upper": 0.1}})),
        (["K"], dict(constraints={"K": {"fixed": -1}})),
        ("K", {}),
    ],
)
def test_invalid_global_fit(shared, options):
    with pytest.raises(InvalidInputError):
        run(shared, **options)


def test_empty_selection_restores_independent_fits():
    tabs, _ = run([])
    assert tabs[1]["scalars"] == {}
    assert tabs[0]["scalars"]["a"]["df"] == 6
