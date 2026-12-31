"""Exact rank tests, multiple comparisons and repeated measures against independent references."""

from __future__ import annotations

import threading
from itertools import combinations, permutations

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from statsmodels.stats.anova import AnovaRM

from graphy_worker.errors import InvalidInputError
from graphy_worker.stats import exact, multiple, repeated
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.correlation import spearman
from graphy_worker.stats.frequencies import baptista_pike, koopman, newcombe
from graphy_worker.stats.one_way_anova import run_column_one_way_anova
from graphy_worker.stats.two_way_anova import run_grouped_two_way_anova
from test_one_way_anova import _col_table
from test_two_way_anova import _grouped_table


def ctx():
    return AnalysisContext("t", threading.Event(), lambda _: None)


def test_mann_whitney_exact_matches_full_enumeration_with_ties():
    a, b = np.array([1.0, 2, 2, 5]), np.array([2.0, 3, 5, 5, 6])
    ranks = stats.rankdata(np.r_[a, b])
    sums = np.array([ranks[list(c)].sum() for c in combinations(range(9), 5)])
    seen, centre = ranks[4:].sum(), 5 * 10 / 2
    assert exact.mann_whitney_exact(a, b) == pytest.approx(np.mean(abs(sums - centre) >= abs(seen - centre) - 1e-9))
    assert exact.mann_whitney_exact(a, b, "greater") == pytest.approx(np.mean(sums >= seen))
    assert exact.mann_whitney_exact(b, a, "less") == pytest.approx(np.mean(sums >= seen))
    x, y = np.arange(12.0), np.arange(12.0) + 3.5
    assert exact.mann_whitney_exact(x, y) == pytest.approx(stats.mannwhitneyu(x, y, method="exact").pvalue)


def test_signed_rank_exact():
    d = np.array([1.2, -0.4, 2.5, 3.1, 0.9, -1.7, 4.0, 2.2])
    w, p = exact.signed_rank_exact(d)
    assert p == pytest.approx(stats.wilcoxon(d, method="exact").pvalue)
    assert w == 36 - 2 * (1 + 4)


def test_kruskal_and_friedman_exact():
    # Kruskal & Wallis (1952): sizes 3, 3, 3 with H = 7.2 has P = 0.0036.
    groups = [np.array([1.0, 2, 3]), np.array([4.0, 5, 6]), np.array([7.0, 8, 9])]
    assert exact.kruskal_exact(groups) == pytest.approx(6 / 1680)
    tied = [np.array([1.0, 1, 2]), np.array([2.0, 3]), np.array([3.0, 4])]
    ranks = stats.rankdata(np.concatenate(tied))
    score = lambda r: r[:3].sum() ** 2 / 3 + r[3:5].sum() ** 2 / 2 + r[5:].sum() ** 2 / 2
    every = np.array([score(np.array(q)) for q in permutations(ranks)])
    assert exact.kruskal_exact(tied) == pytest.approx(np.mean(every >= score(ranks) - 1e-9))
    # Friedman (1937) table: k = 3, n = 4, statistic 6.5 has P = 0.042.
    assert exact.friedman_exact(np.array([[1.0, 2, 3]] * 3 + [[2.0, 1, 3]])) == pytest.approx(1 / 24)


def test_dunnett_is_deterministic_and_matches_published_table():
    # Dunnett (1964), two-sided 5% points with equal group sizes.
    assert exact.dunnett_critical(0.05, (5, 5, 5), 5, 16.0) == pytest.approx(2.59, abs=0.006)
    assert exact.dunnett_critical(0.05, (4,), 4, 6.0) == pytest.approx(stats.t.isf(0.025, 6), rel=1e-8)
    rng = np.random.default_rng(0)
    a, b, c = (rng.normal(i / 2, 1, n) for i, n in enumerate((6, 8, 5)))
    s2 = (a.var() * 6 + b.var() * 8 + c.var() * 5) / 16
    ours = [
        exact.dunnett_sf((g.mean() - a.mean()) / np.sqrt(s2 * (1 / len(g) + 1 / 6)), (8, 5), 6, 16.0) for g in (b, c)
    ]
    assert ours == pytest.approx(stats.dunnett(b, c, control=a, random_state=1).pvalue, abs=2e-3)


def test_lilliefors_formula():
    # Corrected table points for N = 20 (Dallal & Wilkinson, 1986): 0.192 at 5% and 0.223 at 1%.
    assert exact.lilliefors_p(0.192, 20) == pytest.approx(0.05, abs=0.004)
    assert exact.lilliefors_p(0.223, 20) == pytest.approx(0.01, abs=0.001)


def test_fdr_methods():
    p = [0.001, 0.02, 0.03, 0.8]
    assert multiple.fdr(p, "bh", 0.05) == pytest.approx(stats.false_discovery_control(p, method="bh"))
    assert multiple.fdr(p, "by", 0.05) == pytest.approx(stats.false_discovery_control(p, method="by"))
    # Stage one rejects 3 of 4 at 0.05 / 1.05, leaving one likely true null.
    assert multiple.fdr(p, "bky", 0.05) == pytest.approx([0.00105, 0.0105, 0.0105, 0.21])
    assert multiple.fdr([0.001, 0.002], "bky", 0.05) == pytest.approx([0.0021, 0.0021])


def test_spearman_exact():
    assert spearman(np.arange(5.0), np.arange(5.0))[1] == pytest.approx(2 / 120)
    a, b = np.array([1.0, 1, 2, 3, 5]), np.array([1.0, 2, 2, 4, 3])
    ra, rb = stats.rankdata(a), stats.rankdata(b)
    every = np.array([np.corrcoef(ra, q)[0, 1] for q in permutations(rb)])
    r, p, kind = spearman(a, b)
    assert kind == "exact" and p == pytest.approx(np.mean(abs(every) >= abs(r) - 1e-9))


def test_two_by_two_intervals():
    # Newcombe (1998), example (a): 56/70 vs 48/80, method 11.
    assert newcombe(56, 70, 48, 80, 0.05) == pytest.approx((0.0428, 0.3422), abs=5e-5)
    # Koopman (1984): 36/40 vs 16/80.
    assert koopman(36, 40, 16, 80, 0.05) == pytest.approx((2.94, 7.15), abs=0.005)
    low, high = baptista_pike(7, 19, 9, 37, 0.05)
    assert low < 7 * 16 / (12 * 2) < high
    assert baptista_pike(0, 10, 5, 20, 0.05)[0] == 0 and koopman(5, 10, 0, 10, 0.05)[1] is None


def balanced(seed=1, subjects=6, rows=4, cols=3):
    rng = np.random.default_rng(seed)
    y = rng.normal(size=(subjects, rows, cols)) + rng.normal(0, 1.5, (subjects, 1, 1))
    y += np.arange(rows)[None, :, None] * 0.7 + np.arange(cols) * 0.3
    return y


@pytest.mark.parametrize("scale", [1.0, 1e-9, 1e9])
def test_both_factors_matched_agrees_with_statsmodels(scale):
    y = balanced() * scale
    n, r, c = y.shape
    frame = pd.DataFrame([(s, i, j, y[s, i, j]) for s in range(n) for i in range(r) for j in range(c)], columns=list("srcy"))
    want = AnovaRM(frame, "y", "s", within=["r", "c"]).fit().anova_table
    fit = repeated.fit(y, np.zeros(n, int), "both", True)
    for key, name in (("row", "r"), ("column", "c"), ("interaction", "r:c")):
        assert fit.effects[key].f == pytest.approx(want.loc[name, "F Value"], rel=1e-8)
        assert fit.effects[key].p == pytest.approx(want.loc[name, "Pr > F"], rel=1e-6)


@pytest.mark.parametrize("repeated_factor", ["rows", "columns"])
def test_mixed_model_equals_classic_when_nothing_is_missing(repeated_factor):
    y = balanced(3, 9, 3, 3)
    group = np.repeat([0, 1, 2], 3)
    cube = np.full_like(y, np.nan)
    for s, g in enumerate(group):
        at = (s, slice(None), g) if repeated_factor == "rows" else (s, g, slice(None))
        cube[at] = y[at]
    classic = repeated.fit(cube, group, repeated_factor, True)
    mixed = repeated.fit(cube, group, repeated_factor, True, mixed=True)
    assert mixed.variances["subject"] > 0
    for key in classic.effects:
        assert mixed.effects[key].f == pytest.approx(classic.effects[key].f, rel=1e-6)
        assert mixed.effects[key].dfd == classic.effects[key].dfd


def test_mixed_model_with_gaps_is_invariant_to_units():
    y = balanced(5, 8, 4, 1)
    y[2, 1, 0] = y[5, 3, 0] = np.nan
    a, b = (repeated.fit(y * k, np.zeros(8, int), "rows", False) for k in (1.0, 1e-10))
    assert a.method == "mixed" and a.n_values == 30
    assert a.effects["row"].p == pytest.approx(b.effects["row"].p, rel=1e-6)
    assert b.residual_ms == pytest.approx(a.residual_ms * 1e-20, rel=1e-6)


def test_repeated_one_way_sphericity_choice_and_paired_comparisons():
    rng = np.random.default_rng(2)
    base = rng.normal(10, 3, 8)
    cols = [base + rng.normal(3 * i, 0.5 + i, 8) for i in range(3)]
    desc, table = _col_table(["a", "b", "c"], ["A", "B", "C"], [list(c) for c in cols])
    run = lambda **o: run_column_one_way_anova({"sample": (desc, table)}, {"model": "repeatedMeasures", **o}, ctx())
    corrected, assumed = run(assumeSphericity=False), run(assumeSphericity=True)
    a, b = (t[0]["scalars"]["anova"] for t in (corrected, assumed))
    assert a["f"] == pytest.approx(b["f"]) and a["pValue"] > b["pValue"] == pytest.approx(a["pValueSphericity"])
    pair = corrected[1]["scalars"]["comparisons"]["a_vs_c"]
    t, _ = stats.ttest_rel(cols[0], cols[2])
    assert pair["df"] == 7 and pair["stat"] == pytest.approx(abs(t) * np.sqrt(2))


def test_control_and_selected_designs_count_only_their_comparisons():
    data = [[1, 2, 3, 4], [2, 3, 4, 6], [5, 6, 7, 9], [1, 3, 3, 5]]
    desc, table = _col_table(list("abcd"), list("ABCD"), data)
    run = lambda **o: run_column_one_way_anova({"sample": (desc, table)}, {"model": "ordinary", **o}, ctx())[1]["scalars"]["comparisons"]
    raw = run(multipleComparisons="lsd")
    control = run(multipleComparisons="bonferroni", comparisons="control", controlColumn="d")
    assert set(control) == {"d_vs_a", "d_vs_b", "d_vs_c"}
    assert control["d_vs_c"]["adjustedP"] == pytest.approx(min(1, 3 * raw["c_vs_d"]["adjustedP"]))
    chosen = run(multipleComparisons="sidak", comparisons="selected", pairs=[["a", "c"], ["b", "c"]])
    assert chosen["a_vs_c"]["adjustedP"] == pytest.approx(1 - (1 - raw["a_vs_c"]["adjustedP"]) ** 2)
    for bad in (
        dict(multipleComparisons="tukey", comparisons="control"),
        dict(multipleComparisons="sidak", comparisons="selected", pairs=[]),
        dict(multipleComparisons="sidak", comparisons="selected", pairs=[["a", "a"]]),
        dict(multipleComparisons="dunnett", controlColumn="zz"),
        dict(multipleComparisons="dunn"),
    ):
        with pytest.raises(InvalidInputError):
            run(**bad)


def test_two_way_options():
    grid = [[[1, 2, 4], [3, 5, 6]], [[2, 4, 5], [8, 9, 11]], [[1, 1, 3], [4, 4, 7]]]
    groups = [dict(id=k, title=k, replicates=3) for k in "AB"]
    desc, table = _grouped_table(["x", "y", "z"], groups, grid)
    run = lambda **o: run_grouped_two_way_anova({"sample": (desc, table)}, o, ctx())
    full, additive = run()[0]["scalars"]["anova"], run(includeInteraction=False)[0]["scalars"]["anova"]
    assert additive["residual"]["ss"] == pytest.approx(full["residual"]["ss"] + full["interaction"]["ss"])
    assert additive["residual"]["df"] == full["residual"]["df"] + 2 and "interaction" not in additive
    count = lambda family, method="sidak", **o: len(run(compareFamily=family, multipleComparisons=method, **o)[1]["scalars"]["comparisons"])
    assert [count(f) for f in ("withinRows", "withinColumns", "columnMeans", "rowMeans", "allCells", "oneFactor")] == [3, 6, 1, 3, 15, 9]
    assert count("withinColumns", "dunnett", controlRow=2) == 4
    with pytest.raises(InvalidInputError):
        count("withinRowsSingle", "tukey")
    with pytest.raises(InvalidInputError):
        count("withinColumns", "dunnett", controlRow=9)
