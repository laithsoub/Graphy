"""New XY analyses and curve bands, checked against other software and against simulation."""

import threading

import numpy as np
import pytest
import statsmodels.api as sm
from statsmodels.nonparametric.smoothers_lowess import lowess as reference_lowess
from statsmodels.stats.contingency_tables import mcnemar as reference_mcnemar

from graphy_worker.errors import InvalidInputError
from graphy_worker.protocol import decode_arrow_stream
from graphy_worker.stats import OPERATIONS
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.curves import lowess
from graphy_worker.stats.equations import CATALOG
from graphy_worker.stats.nonlinear_regression import build_model_definition
from graphy_worker.stats.validate import defaults, prepare
from test_settings import sample

rng = np.random.default_rng(12)


def run(operation, table, **options):
    ctx = AnalysisContext("curves", threading.Event(), lambda _: None)
    ready, inputs = prepare(operation, defaults(operation) | options, {"sample": table})
    tabs = OPERATIONS[operation][1](inputs, ready, ctx)
    curves = {}
    for info, data in ctx.attachments:
        table = decode_arrow_stream(data)
        curves[info["tabId"]] = {"rows": [list(row) for row in zip(*(c.to_pylist() for c in table.columns))]}
    return {t["id"]: t for t in tabs}, curves, {w["code"] for w in ctx.warnings}


TRUTH = dict(
    threePL=dict(Bottom=5, Top=95, EC50=2), threePLInhibition=dict(Bottom=5, Top=95, IC50=2),
    normalizedResponse=dict(EC50=2, HillSlope=1.5),
    biphasic=dict(Bottom=2, Top=100, Fraction=0.4, EC50_1=0.05, EC50_2=20),
    bellShaped=dict(Base=5, Rise=90, Fall=80, EC50_1=0.1, EC50_2=20),
    oneSiteHill=dict(Bmax=80, Kd=3, h=1.8), twoSiteBinding=dict(BmaxHi=30, KdHi=0.2, BmaxLo=80, KdLo=20),
    nonspecificBinding=dict(NS=3, Background=10), allosteric=dict(Vmax=80, Khalf=3, h=2.2),
    substrateInhibition=dict(Vmax=100, Km=1, Ki=8), onePhaseAssociation=dict(Y0=10, Plateau=90, K=0.4),
    plateauDecay=dict(X0=3, Y0=90, Plateau=10, K=0.6), plateauAssociation=dict(X0=3, Y0=10, Plateau=90, K=0.6),
    twoPhaseDecay=dict(Plateau=5, SpanFast=60, KFast=3, SpanSlow=40, KSlow=0.2),
    twoPhaseAssociation=dict(Y0=5, SpanFast=60, KFast=3, SpanSlow=40, KSlow=0.2),
    exponentialGrowth=dict(Y0=4, K=0.3), exponentialPlateau=dict(YM=90, Y0=10, K=0.4),
    logisticGrowth=dict(YM=100, Y0=2, K=0.8), gompertzGrowth=dict(YM=100, Y0=2, K=0.4),
    betaGrowth=dict(Ym=100, Te=9, Tm=6), logGaussian=dict(Amplitude=80, Center=3, Width=0.5),
    twoGaussians=dict(Amplitude1=80, Center1=3, Sigma1=0.8, Amplitude2=50, Center2=8, Sigma2=1),
    cumulativeGaussian=dict(Mean=5, SD=1.5), straightLine=dict(YIntercept=3, Slope=2), lineOrigin=dict(Slope=4),
    horizontalLine=dict(Mean=7), segmental=dict(Intercept1=5, Slope1=8, X0=5, Slope2=-3),
    semilogX=dict(YIntercept=5, Slope=20), semilogY=dict(YIntercept=0.5, Slope=0.12), powerLaw=dict(A=5, B=1.4),
    cubic=dict(A=5, B=-3, C=1, D=0.2), quartic=dict(A=5, B=-3, C=1, D=0.2, E=-0.03),
    quintic=dict(A=5, B=-3, C=1, D=0.2, E=-0.03, F=0.002),
    sextic=dict(A=5, B=-3, C=1, D=0.2, E=-0.03, F=0.002, G=-1e-4),
    sineWave=dict(Amplitude=20, Wavelength=4, PhaseShift=0.7),
    sineBaseline=dict(Baseline=50, Amplitude=20, Wavelength=4, PhaseShift=0.7),
    dampedSine=dict(Amplitude=60, Wavelength=2.5, PhaseShift=0.5, K=0.15),
)


@pytest.mark.parametrize("key", TRUTH)
@pytest.mark.parametrize("scale", ["linear", "log"])
def test_every_equation_recovers_a_known_curve(key, scale):
    spec = CATALOG[key]
    if scale == "log" and not spec.logFormula:
        pytest.skip("one X scale only")
    x = np.geomspace(0.01, 200, 40) if spec.group in ("Dose response", "Receptor binding", "Enzyme kinetics") else np.linspace(0.1, 12, 48)
    if key.startswith("twoPhase"):
        x = np.geomspace(0.05, 20, 48)
    names = {n: ("Log" + n if scale == "log" and n in ("EC50", "IC50") else n) for n in TRUTH[key]}
    truth = {names[n]: (np.log10(v) if names[n] != n else v) for n, v in TRUTH[key].items()}
    x = np.log10(x) if scale == "log" else x
    y = build_model_definition(dict(model=key, xScale=scale)).evaluate(x, truth)
    tabs, _, _ = run("xy.nonlinear_regression", sample("xy", np.column_stack([x, y])), model=key, xScale=scale, intervals="symmetric")
    fitted = tabs["summary"]["scalars"]["c0"]
    assert fitted["sse"] <= 1e-10 * float(y @ y)
    noisy = y + rng.normal(0, 0.01 * (np.ptp(y) or 1), y.size)
    tabs, _, _ = run("xy.nonlinear_regression", sample("xy", np.column_stack([x, noisy])), model=key, xScale=scale, intervals="symmetric")
    assert tabs["summary"]["scalars"]["c0"]["sse"] <= float(np.sum((noisy - y) ** 2)) * (1 + 1e-6)


def test_the_catalog_and_these_checks_cover_the_same_equations():
    older = {"fourPL", "fivePL", "michaelisMenten", "associationZero", "onePhaseDecay", "decayZero", "oneSiteBinding",
             "oneSiteTotal", "gaussianPeak", "lorentzianPeak", "quadratic"}
    # test_set_constants.py covers the equations that need values besides the table.
    with_constants = {key for key, spec in CATALOG.items() if spec.perSet or spec.needs}
    assert set(CATALOG) == older | set(TRUTH) | with_constants


def test_bands_equal_the_textbook_line_bands():
    x = np.linspace(0, 10, 14)
    table = sample("xy", np.column_stack([x, 2 + 3 * x + rng.normal(0, 1, 14)]))
    line = run("xy.linear_regression", table)[1]["curve"]
    for band, low in (("confidence", 3), ("prediction", 5)):
        curve = run("xy.nonlinear_regression", table, model="straightLine", band=band)[1]["curve"]["rows"]
        for x_at in (0, 10):
            ours = next(r for r in curve if r[1] == x_at)
            theirs = next(r for r in line["rows"] if r[1] == x_at)
            assert ours[3:5] == pytest.approx(theirs[low : low + 2], rel=1e-6)
    with pytest.raises(InvalidInputError):
        run("xy.nonlinear_regression", table, model="straightLine", band="prediction", weighting="1/Y^2")


def test_unknowns_are_read_off_the_curve():
    dose = np.repeat(np.geomspace(0.1, 100, 8), 2)
    curve = lambda d: 5 + 90 * d / (4 + d)
    y = curve(dose) + rng.normal(0, 0.5, 16)
    grid = np.column_stack([dose, y])
    unknown = [[np.nan, curve(2.0)], [np.nan, curve(30.0)], [np.nan, 500], [np.nan, -50]]
    tabs, curves, warnings = run("xy.interpolate", sample("xy", np.vstack([grid, unknown])), model="fourPL")
    rows = tabs["summary"]["tables"][0]["rows"]
    assert [r[1] for r in rows] == [17, 18, 19, 20]
    assert rows[0][4] == pytest.approx(2, rel=0.05) and rows[1][4] == pytest.approx(30, rel=0.1)
    assert rows[0][5] < rows[0][4] < rows[0][6]
    assert rows[2][4] is None and rows[2][-1] == "Above the curve" and rows[3][-1] == "Below the curve"
    assert "outsideCurve" in warnings and curves["curve"]["rows"]
    with pytest.raises(InvalidInputError, match="leave their X blank"):
        run("xy.interpolate", sample("xy", grid), model="fourPL")


def test_interpolated_intervals_hold_the_true_x_about_95_percent_of_the_time():
    x = np.repeat(np.linspace(0, 10, 7), 2)
    hits = 0
    for _ in range(300):
        y = 1 + 2 * x + rng.normal(0, 0.5, x.size)
        reading = 1 + 2 * 5.0 + rng.normal(0, 0.5)
        tabs, _, _ = run("xy.interpolate", sample("xy", np.vstack([np.column_stack([x, y]), [np.nan, reading]])), model="straightLine")
        _, _, _, _, _, low, high, _ = tabs["summary"]["tables"][0]["rows"][0]
        hits += low <= 5 <= high
    assert 0.91 <= hits / 300 <= 0.985


def test_deming_with_equal_errors_is_orthogonal_regression():
    x = rng.normal(10, 3, 30)
    y = 1 + 1.2 * x + rng.normal(0, 0.5, 30)
    x = x + rng.normal(0, 0.5, 30)
    tabs, _, _ = run("xy.deming", sample("xy", np.column_stack([x, y])))
    found = tabs["summary"]["scalars"]["c0"]
    centred = np.column_stack([x - x.mean(), y - y.mean()])
    direction = np.linalg.svd(centred)[2][0]
    assert found["slope"] == pytest.approx(direction[1] / direction[0])
    # With a perfect X it becomes ordinary regression.
    tabs, _, _ = run("xy.deming", sample("xy", np.column_stack([x, y])), errorModel="known", sdX=1e-9, sdY=1.0)
    assert tabs["summary"]["scalars"]["c0"]["slope"] == pytest.approx(np.polyfit(x, y, 1)[0], rel=1e-6)
    with pytest.raises(InvalidInputError):
        run("xy.deming", sample("xy", np.column_stack([x, y])), errorModel="known", sdX=1.0)


def test_lowess_matches_statsmodels():
    x = np.sort(rng.uniform(0, 10, 60))
    y = np.sin(x) + rng.normal(0, 0.2, 60)
    y[20] += 5
    theirs = reference_lowess(y, x, frac=0.4, it=2, return_sorted=False)
    assert lowess(x, y, 0.4, x) == pytest.approx(theirs, abs=1e-3)


@pytest.mark.parametrize("method", ["lowess", "smoothing", "spline"])
def test_smooth_curves_follow_the_data(method):
    x = np.linspace(0, 6, 40)
    _, curves, _ = run("xy.smoother", sample("xy", np.column_stack([x, np.sin(x)])), method=method, span=0.2)
    rows = np.array([r[1:3] for r in curves["curve"]["rows"]], float)
    assert np.abs(rows[:, 1] - np.sin(rows[:, 0])).max() < 0.1


def test_simple_logistic_matches_statsmodels():
    x = rng.normal(5, 2, 80)
    y = (rng.uniform(size=80) < 1 / (1 + np.exp(4 - 0.9 * x))).astype(float)
    tabs, _, _ = run("xy.logistic", sample("xy", np.column_stack([x, y])))
    found = tabs["summary"]["scalars"]["c0"]
    reference = sm.Logit(y, sm.add_constant(x)).fit(disp=0)
    assert [found["intercept"], found["slope"]] == pytest.approx(reference.params, rel=1e-6)
    assert [found["seIntercept"], found["seSlope"]] == pytest.approx(reference.bse, rel=1e-6)
    assert found["pValue"] == pytest.approx(reference.llr_pvalue, rel=1e-6)
    assert found["x50Lower"] < found["x50"] < found["x50Upper"]
    with pytest.raises(InvalidInputError, match="0 or 1"):
        run("xy.logistic", sample("xy", np.column_stack([x, y * 2])))
    with pytest.raises(InvalidInputError, match="infinitely steep"):
        run("xy.logistic", sample("xy", np.column_stack([x, x > 5])))


@pytest.mark.parametrize("cells", [[[30, 12], [5, 40]], [[3, 9], [0, 8]], [[5, 4], [4, 5]]])
def test_mcnemar_matches_statsmodels(cells):
    found = run("contingency.mcnemar", sample("contingency", cells))[0]["summary"]["scalars"]
    assert found["exactP"] == pytest.approx(reference_mcnemar(cells, exact=True).pvalue)
    if cells[0][1] != cells[1][0]:
        assert found["pValue"] == pytest.approx(reference_mcnemar(cells, exact=False, correction=True).pvalue)


def test_xy_correlation_agrees_with_the_matrix():
    x, y = rng.normal(size=(2, 15))
    for method in ("pearson", "spearman"):
        ours = run("xy.correlation", sample("xy", np.column_stack([x, y])), method=method)[0]["summary"]["scalars"]["c0"]
        matrix = run("variables.correlation", sample("variables", np.column_stack([x, y])), method=method, columns=["c0", "c1"])[0]
        pair = matrix["pairs"]["tables"][0]["rows"][0]
        assert [ours["r"], ours["ciLower"], ours["ciUpper"], ours["pValue"]] == pytest.approx([pair[2], pair[3], pair[4], pair[6]])
