"""Numerical fixtures for the 20 versioned Phase 7 operations."""

from itertools import product
import json
import numpy as np
from scipy import stats
import pytest
from graphy_worker.errors import InvalidInputError
from graphy_worker.stats import OPERATIONS
from test_describe import _make_column_input
from test_variables import data, ctx
from test_phase4 import run as counts
from test_phase6_summary import _xy_summary_table, _grouped_table


def col(*arrays, exclude=None):
    keys = [f"c{i}" for i in range(len(arrays))]
    return {
        "sample": _make_column_input(
            keys,
            keys,
            [
                (f"r{i}", [(v, exclude == (i, j)) for j, v in enumerate(row)])
                for i, row in enumerate(zip(*arrays))
            ],
        )
    }


def call(op, inputs, **kwargs):
    context = ctx()
    tabs = OPERATIONS[op][1](inputs, kwargs, context)
    json.dumps(tabs, allow_nan=False)
    return tabs


def rows(tabs, i=0):
    return tabs[i]["tables"][0]["rows"]


def test_frequency_and_qq_plot_with_excluded_outlier():
    x = col([1, 2, None, 3, 200], exclude=(4, 0))
    dist = rows(call("column.frequency", x, bins=2))
    assert [r[4] for r in dist] == [1, 2]
    assert dist[-1][6] == 100
    qq = rows(call("column.qq", x))
    # Normal quantiles at 1/6, 1/2, 5/6. Mean 2 and sample SD 1.
    assert qq[0][2:] == pytest.approx([-0.9674215661, 1, 1.0325784339], abs=1e-8)
    with pytest.raises(InvalidInputError):
        call("column.frequency", x, bins=0)


def test_chi_squared_and_multiplicity():
    # Pearson contributions are 5, 0 and 5, chi-square with 2 df.
    fit = call("column.goodness", col([10, 20, 30], [20, 20, 20]))
    assert rows(fit)[0] == pytest.approx([10, 2, np.exp(-5)])
    with pytest.raises(InvalidInputError):
        call("column.goodness", col([10, 20], [10, 10]))
    # Independently calculated step-up and step-down examples.
    for correction, expected in [
        ("bh", [0.03, 0.04, 0.04]),
        ("holm", [0.03, 0.06, 0.06]),
        ("by", [0.055, 0.0733333333, 0.0733333333]),
        ("bonferroni", [0.03, 0.12, 0.09]),
    ]:
        result = call("column.stack", col([0.01, 0.04, 0.03]), correction=correction)
        assert [r[3] for r in rows(result)] == pytest.approx(expected)
    with pytest.raises(InvalidInputError):
        call("column.stack", col([1.01]))


def test_xy_uneven_grid_summary_mean():
    x = {
        "sample": _xy_summary_table(
            [3, 0, 1], [[9, 1, 3], [0, 2, 4], [1, 1, 2]], "meanSdN"
        )
    }
    r = rows(call("xy.calculus", x))
    # f=x², finite difference quadratic stencil and trapezoid area.
    assert np.array([a[3:] for a in r]) == pytest.approx(
        np.array([[0, 0, 0.5, 0, 0], [1, 1, 10 / 3, 2, 0.5], [3, 9, 5, 6, 10.5]]),
        abs=1e-9,
    )
    with pytest.raises(InvalidInputError):
        call("xy.calculus", x, window=2)


@pytest.mark.parametrize("op", ["variables.hierarchical", "variables.kmeans"])
def test_well_separated_clusters_with_exclusion(op):
    x = data([0, 1, 9, 10, 5, 5], [0, 0, 10, 10, 3, None], exclude=(0, 4))
    a = call(op, x, standardize=False)
    assert a == call(op, x, standardize=False)
    assignment = {r[1]: r[-1] for r in rows(a)}
    assert assignment["r1"] == assignment["r2"] != assignment["r3"] == assignment["r4"]
    assert a[0]["scalars"] == dict(n=4, missing=1, excluded=1, clusters=2)
    if op.endswith("kmeans"):
        assert a[1]["scalars"]["inertia"] == pytest.approx(1)
    else:
        assert rows(a, 1)[-1][-1] == 4
        assert rows(a, 1)[-1][-2] == pytest.approx(np.sqrt(362))
    with pytest.raises(InvalidInputError):
        call(op, x, clusters=4)


def test_parallel_analysis_permutation_threshold():
    x = data(list(range(15)), list(range(15)))
    a = call("variables.parallel", x, iterations=100, seed=12)
    assert rows(a)[0][1] == pytest.approx(2)
    assert a[0]["scalars"]["retained"] == 1
    assert a == call("variables.parallel", x, iterations=100, seed=12)
    assert (
        rows(a)[0][3]
        != rows(call("variables.parallel", x, iterations=100, seed=13))[0][3]
    )


def test_paired_agreement_ratio_and_ks():
    sample = col([1, 2, 4, 50], [1, 1, 1, 60], exclude=(3, 1))
    # logs are 0, ln2, 2ln2 so t=sqrt(3), df=2
    r = rows(call("column.ratio", sample))[0]
    assert [r[0], r[1], *r[4:]] == pytest.approx(
        [3, 2, np.sqrt(3), 2, 1 - np.sqrt(0.6)]
    )
    diff = call("column.agreement", sample)[0]["scalars"]
    assert diff["bias"] == pytest.approx(4 / 3)
    assert diff["upper"] == pytest.approx(4 / 3 + 1.96 * np.sqrt(7 / 3))
    assert rows(call("column.ks", col([1, 2, 3], [4, 5, 6])))[0] == pytest.approx(
        [3, 3, 1, 3, 0.1]
    )
    with pytest.raises(InvalidInputError):
        call("column.ratio", col([0, 1], [1, 1]))


def test_friedman_complete_cases_and_ties():
    x = col([1, 2, 3, None], [2, 3, 4, 0], [3, 4, 5, 1])
    assert rows(call("column.friedman", x))[0] == pytest.approx(
        [3, 3, 6, 2, 1 / 36, 1]
    )
    with pytest.raises(InvalidInputError):
        call("column.friedman", col([1, 2, 3], [1, 2, 3], [1, 2, 3]))


@pytest.mark.parametrize("method", ["gamesHowell", "tamhane", "dunnettT3", "dunn"])
def test_pairwise_two_sample_limit(method):
    # For just one comparison, all three parametric procedures reduce to Welch.
    a, b = [0.0, 2.0, 4.0, 5.0], [3.0, 5.0, 8.0, 9.0]
    r = rows(call("column.pairwise", col(a, b), postHoc=method))[0]
    if method == "dunn":
        # average ranks A = (1+2+4+5.5)/4, B = 9 - A
        assert r[2] == pytest.approx(-2.75)
        assert r[3] == pytest.approx(
            2 * stats.norm.sf(2.75 / np.sqrt(3 * (1 - 6 / 504)))
        )
    else:
        assert r[3] == pytest.approx(
            stats.ttest_ind(a, b, equal_var=False).pvalue, abs=1e-8
        )


@pytest.mark.parametrize("method", ["unpaired", "welch", "paired", "mannWhitney", "wilcoxon"])
def test_row_screening(method):
    groups = [dict(id=k, title=k, replicates=3) for k in ["A", "B"]]
    x = {
        "sample": _grouped_table(
            ["X", "Y"], groups, [[[1, 2, 3], [2, 4, 6]], [[2, 4, 6], [1, 2, 3]]]
        )
    }
    a = rows(call("grouped.screen", x, screenMethod=method))
    assert a[0][6] == pytest.approx(1) and a[1][6] == pytest.approx(-1)
    raw, adjusted, d = 9, 10, 12
    assert a[0][adjusted] == pytest.approx(a[1][raw])
    if method == "paired":
        assert a[0][raw] == pytest.approx(0.07417990023)
        assert a[0][d:] == pytest.approx([2, 2 / np.sqrt(np.pi)])
    if method == "welch":
        assert a[0][d] == pytest.approx(2 / np.sqrt(2.5))
    if method == "welch":
        assert a[0][raw] == pytest.approx(0.2208808405, abs=1e-6)


def test_balanced_three_way_anova():
    # Eight cells with two observations each and errors ±1.
    design = list(product([0, 1], repeat=4))
    y = [2 * a + 4 * b + 8 * c + (-1) ** e for a, b, c, e in design]
    sample = data(
        y,
        *[[str(v[j]) for v in design] for j in range(3)],
        roles=["continuous"] + ["categorical"] * 3,
    )
    result = rows(
        call("variables.factorial", sample, response="c0", columns=["c1", "c2", "c3"])
    )
    assert [r[1] for r in result] == pytest.approx(
        [16, 64, 256, 0, 0, 0, 0, 16], abs=1e-8
    )
    assert [r[4] for r in result[:3]] == pytest.approx([8, 32, 128])
    assert result[0][-1] == pytest.approx(0.5)
    assert result[-1][2] == 8


def test_count_trend_and_survival_risk_sets():
    tr, _ = counts("contingency.trend", ["A", "B", "C"], [2, 5, 8], [8, 5, 2])
    assert rows(tr)[0][1] == pytest.approx(7.2)
    # First two deaths have risk counts (3,3), (2,3); final time only censors.
    surv, _ = counts(
        "survival.comparison",
        [1, 2, 3, 3, 3],
        [1, None, 0, 0, None],
        [None, 1, 0, 0, None],
    )
    assert rows(surv, 1)[2] == [2, "G0", 2, 0]
    assert rows(surv)[1][2] == pytest.approx(np.exp(0.1 / 0.49))
    assert rows(surv)[2][2] == pytest.approx(1.1 / 0.9)
    assert rows(surv)[0][1] == pytest.approx(0.01 / 0.49)


def test_design_reference_and_seeded_simulation():
    # Standard two-sided t power benchmark: d = .5, alpha .05, power .8.
    x = col([0])
    assert call("column.power", x)[0]["scalars"]["required"] == 64
    assert call("column.power", x, design="paired")[0]["scalars"]["required"] == 34
    experiment = call("column.monte_carlo", x, n=64, iterations=20000, seed=7)
    assert experiment[0]["scalars"]["rate"] == pytest.approx(0.80146, abs=0.012)
    assert experiment == call("column.monte_carlo", x, n=64, iterations=20000, seed=7)
    simulated, _ = counts("contingency.simulate", ["A", "B"], [0, 0], [0, 0])
    assert all(r[1] + r[2] == 50 for r in rows(simulated))
