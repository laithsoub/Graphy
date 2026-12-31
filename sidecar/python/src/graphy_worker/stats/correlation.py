"""Correlation matrix with pairwise N, confidence intervals and exact Spearman P values."""

import math

import numpy as np
from scipy import stats

from ..errors import InvalidInputError
from .common import detail_tab, significance_stars
from .variables import _cases


def spearman(a, b):
    """Spearman's r with an exact P up to 12 pairs, ties included."""
    ra, rb = stats.rankdata(a), stats.rankdata(b)
    r = max(-1.0, min(1.0, float(np.corrcoef(ra, rb)[0, 1])))
    n = len(a)
    if n > 12:
        if abs(r) >= 1:
            return r, 0.0, "approximate"
        t = r * math.sqrt((n - 2) / (1 - r * r))
        return r, float(2 * stats.t.sf(abs(t), n - 2)), "approximate"
    # Count all n! pairings through subsets of the second ranking.
    da, db = np.rint(2 * ra).astype(int), np.rint(2 * rb).astype(int)
    top = int(np.sort(da) @ np.sort(db)) + 1
    table = {0: np.zeros(top)}
    table[0][0] = 1.0
    for step in range(n):
        grown = {}
        for mask, counts in table.items():
            for k in range(n):
                if mask >> k & 1:
                    continue
                shift = int(da[step] * db[k])
                key = mask | 1 << k
                if key not in grown:
                    grown[key] = np.zeros(top)
                grown[key][shift:] += counts[: top - shift]
        table = grown
    counts = table[(1 << n) - 1]
    centre = da.sum() * db.sum() / n
    distance = np.abs(np.arange(top) - centre)
    return r, float(counts[distance >= abs(int(da @ db) - centre) - 1e-6].sum() / counts.sum()), "exact"


def correlation(inputs, options, ctx):
    method = options.get("method", "pearson")
    if method not in ("pearson", "spearman"):
        raise InvalidInputError("Select Pearson or Spearman correlation.", {"field": "method"})
    confidence = float(options.get("confidenceLevel", 0.95))
    if not 0.5 <= confidence < 1.0:
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    tail = options.get("tail", "twoSided")
    if tail not in ("twoSided", "oneSided"):
        raise InvalidInputError("Choose a two-sided or one-sided P value.", {"field": "tail"})
    complete = bool(options.get("excludeIncompleteRows", False))
    cases = _cases(inputs, options, ctx, pairwise=not complete)
    m = len(cases.info)
    names = [v["title"] for v in cases.info]
    columns = [("name", "Variable", "string")] + [(f"v{i}", name, "float64") for i, name in enumerate(names)]
    coefficient = np.eye(m)
    probabilities = np.full((m, m), np.nan)
    pairs, kinds, sizes = [], set(), set()
    z = stats.norm.isf((1 - confidence) / 2)
    for i, x in enumerate(cases.values):
        ctx.check_cancelled()
        for j in range(i):
            y = cases.values[j]
            both = ~(np.isnan(x) | np.isnan(y))
            a, b = y[both], x[both]
            n = len(a)
            r = p = low = high = None
            if n >= 3 and np.ptp(a) > 0 and np.ptp(b) > 0:
                spread = None
                if method == "pearson":
                    result = stats.pearsonr(a, b)
                    r, p = float(result.statistic), float(result.pvalue)
                    if n > 3:
                        spread = 1 / math.sqrt(n - 3)
                else:
                    r, p, kind = spearman(a, b)
                    kinds.add(kind)
                    if n > 3:
                        # Bonett & Wright (2000) variance for ranks.
                        spread = math.sqrt((1 + r * r / 2) / (n - 3))
                if not math.isfinite(r):
                    raise InvalidInputError("Correlation could not be estimated. Check variable scales.")
                if tail == "oneSided":
                    p /= 2
                if abs(r) >= 1 - 1e-15:
                    low = high = r
                elif spread is not None:
                    centre = math.atanh(r)
                    low, high = math.tanh(centre - z * spread), math.tanh(centre + z * spread)
                coefficient[i, j] = coefficient[j, i] = r
                probabilities[i, j] = probabilities[j, i] = p
            else:
                coefficient[i, j] = coefficient[j, i] = np.nan
                ctx.warn("pairSkipped", f"{names[j]} and {names[i]} share too few varying values to correlate.")
            sizes.add(n)
            pairs.append(
                [
                    f"{names[j]} vs. {names[i]}", n, r, low, high,
                    None if r is None else r * r, p, None if p is None else significance_stars(p),
                ]
            )
        if i % 4 == 0:
            ctx.report_progress(0.2 + 0.75 * (i + 1) / m)
    if "approximate" in kinds:
        ctx.warn("asymptotic", "Spearman P values are approximate for more than 12 pairs of values.")
    if len(sizes) > 1:
        ctx.warn("pairwise", "Values are missing, so each pair uses its own number of rows. The Pairs tab shows N.")
    label = f"N = {next(iter(sizes))}" if len(sizes) == 1 else "N varies by pair"
    sided = "Two-sided" if tail == "twoSided" else "One-sided"
    tabs = []
    for key, title, matrix in [
        ("matrix", f"{method.title()} correlation · {label}", coefficient),
        ("pValues", f"{sided} P values · unadjusted · {label}", probabilities),
    ]:
        cell = lambda v: None if np.isnan(v) else float(v)
        rows = [[name, *map(cell, matrix[i])] for i, name in enumerate(names)]
        scalars = dict(cases.counts)
        scalars["pairs"] = {
            v["id"]: {cases.info[j]["id"]: cell(matrix[i, j]) for j in range(i)} for i, v in enumerate(cases.info)
        }
        tabs.append(detail_tab(ctx, key, title, columns, rows, scalars))
    level = f"{100 * confidence:g}%"
    tabs.append(
        detail_tab(
            ctx, "pairs", "Pairs",
            [
                ("pair", "Pair", "string"), ("n", "N", "int64"), ("r", "r", "float64"),
                ("low", f"{level} CI lower", "float64"), ("high", f"{level} CI upper", "float64"),
                ("r2", "R squared", "float64"), ("p", f"{sided} P", "float64"), ("stars", "Summary", "string"),
            ],
            pairs,
        )
    )
    return tabs
