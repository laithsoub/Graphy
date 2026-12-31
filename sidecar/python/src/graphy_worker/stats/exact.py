"""Exact rank distributions and deterministic multiple-comparison probabilities.

Rank tests here stay exact when values are tied, by enumerating the permutation
distribution of the observed midranks. Dunnett probabilities come from quadrature,
so repeated runs always give the same digits.
"""

from __future__ import annotations

import math
from functools import lru_cache
from itertools import permutations

import numpy as np
from scipy import optimize, special, stats as sp_stats


def _doubled_ranks(values: np.ndarray) -> np.ndarray:
    return np.rint(2.0 * sp_stats.rankdata(values)).astype(np.int64)


def _subset_sum_probabilities(items: np.ndarray, size: int) -> np.ndarray:
    """P(sum = s) over all equally likely subsets of `size` items."""
    total = int(np.sort(items)[::-1][:size].sum())
    table = np.zeros((size + 1, total + 1))
    table[0, 0] = 1.0
    n = items.size
    # Hypergeometric recursion keeps every entry a probability, so nothing overflows.
    for seen, item in enumerate(int(v) for v in items):
        left = n - seen
        for k in range(min(size, seen + 1), 0, -1):
            pick = (size - (k - 1)) / left
            moved = np.zeros(total + 1)
            if item <= total:
                moved[item:] = table[k - 1, : total + 1 - item] * pick
            table[k] = table[k] * (1.0 - (size - k) / left) + moved
        table[0] *= 1.0 - size / left
    return table[size]


def mann_whitney_exact(a: np.ndarray, b: np.ndarray, tail: str = "two-sided") -> float:
    """Exact P for the rank sum of `b`. 'greater' means b tends to exceed a."""
    ranks = _doubled_ranks(np.concatenate([a, b]))
    small_b = b.size <= a.size
    group = ranks[a.size :] if small_b else ranks[: a.size]
    observed = int(group.sum())
    probs = _subset_sum_probabilities(ranks, group.size)
    lower = float(probs[: observed + 1].sum())
    upper = float(probs[observed:].sum())
    if tail != "two-sided":
        up = (tail == "greater") == small_b
        return min(1.0, upper if up else lower)
    # Count every outcome at least as far from the expected rank sum, on either side.
    # With ties the distribution is skewed, so doubling one tail would not be exact.
    expected = group.size * (ranks.size + 1)
    distance = np.abs(np.arange(probs.size) - expected)
    return float(min(1.0, probs[distance >= abs(observed - expected)].sum()))


def signed_rank_exact(differences: np.ndarray, tail: str = "two-sided") -> tuple[float, float]:
    """Exact Wilcoxon signed-rank P for nonzero differences, ties allowed. Returns (W, P)."""
    ranks = _doubled_ranks(np.abs(differences))
    positive = int(ranks[differences > 0].sum())
    total = int(ranks.sum())
    probs = np.zeros(total + 1)
    probs[0] = 1.0
    for item in (int(v) for v in ranks):
        shifted = np.zeros_like(probs)
        shifted[item:] = probs[: total + 1 - item]
        probs = 0.5 * (probs + shifted)
    lower = float(probs[: positive + 1].sum())
    upper = float(probs[positive:].sum())
    w = (2 * positive - total) / 2.0
    if tail == "greater":
        return w, min(1.0, upper)
    if tail == "less":
        return w, min(1.0, lower)
    return w, min(1.0, 2.0 * min(lower, upper))


def kruskal_partitions(sizes: list[int]) -> float:
    """Number of ways to deal the ranks into groups of these sizes."""
    return math.exp(special.gammaln(sum(sizes) + 1) - sum(special.gammaln(n + 1) for n in sizes))


def kruskal_exact(groups: list[np.ndarray], limit: int = 2_000_000) -> float | None:
    """Exact Kruskal-Wallis P, or None when the state table would exceed `limit`."""
    sizes = [int(g.size) for g in groups]
    ranks = _doubled_ranks(np.concatenate(groups))
    offsets = np.cumsum([0, *sizes])
    observed = sum(float(ranks[offsets[i] : offsets[i + 1]].sum()) ** 2 / n for i, n in enumerate(sizes))
    k = len(sizes)
    # State: how many ranks each of the first k-1 groups holds, and their sums.
    width = int(ranks.sum()) + 1
    base_n = max(sizes) + 1
    if (base_n**k) * float(width) ** (k - 1) > 9e18:
        return None
    count_unit = [base_n**i for i in range(k)]
    sum_unit = [base_n**k * width**i for i in range(k - 1)]
    keys = np.zeros(1, dtype=np.int64)
    weights = np.ones(1)
    for seen, rank in enumerate(int(v) for v in ranks):
        parts_k, parts_w = [], []
        for g in range(k):
            held = (keys // count_unit[g]) % base_n
            open_ = held < sizes[g]
            step = count_unit[g] + (sum_unit[g] * rank if g < k - 1 else 0)
            parts_k.append(keys[open_] + step)
            parts_w.append(weights[open_] * (sizes[g] - held[open_]) / (ranks.size - seen))
        merged = np.concatenate(parts_k)
        keys, index = np.unique(merged, return_inverse=True)
        weights = np.bincount(index, weights=np.concatenate(parts_w))
        if keys.size > limit:
            return None
    sums = [(keys // unit) % width for unit in sum_unit]
    last = int(ranks.sum()) - sum(sums)
    score = sum(s.astype(float) ** 2 / n for s, n in zip([*sums, last], sizes))
    return float(min(1.0, weights[score >= observed * (1.0 - 1e-12)].sum()))


def friedman_exact(ranks: np.ndarray, limit: int = 60_000) -> float | None:
    """Exact Friedman P for the observed within-row ranks, or None when there are too many states."""
    n, k = ranks.shape
    if k > 5 or n > 60:
        return None
    doubled = np.rint(2.0 * ranks).astype(np.int64)
    centre = k + 1
    observed = int(((doubled.sum(0) - n * centre) ** 2).sum())
    states: dict[tuple[int, ...], float] = {(0,) * k: 1.0}
    for row in doubled:
        orders = np.array(list(permutations([int(v) - centre for v in row])))
        orders, counts = np.unique(orders, axis=0, return_counts=True)
        share = counts / counts.sum()
        if len(states) * len(orders) > 30 * limit:
            return None
        base = np.array(list(states))
        weight = np.array(list(states.values()))
        # Column order does not matter for the statistic, so sort the sums to merge states.
        sums = np.sort((base[:, None, :] + orders[None, :, :]).reshape(-1, k), axis=1)
        merged, index = np.unique(sums, axis=0, return_inverse=True)
        total = np.bincount(index.ravel(), weights=(weight[:, None] * share[None, :]).ravel())
        if len(merged) > limit:
            return None
        states = dict(zip(map(tuple, merged.tolist()), total.tolist()))
    return float(min(1.0, sum(w for t, w in states.items() if sum(v * v for v in t) >= observed)))


_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(96)


def _max_t_cdf_normal(q: np.ndarray, load: np.ndarray) -> np.ndarray:
    """P(max |Z_j| <= q) for normals with correlation load_i * load_j."""
    z = 8.5 * _NODES
    w = 8.5 * _WEIGHTS * np.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)
    spread = np.sqrt(1.0 - load * load)
    out = np.ones((q.size, z.size))
    for l, s in zip(load, spread):
        shift = l * z[None, :]
        out *= special.ndtr((q[:, None] - shift) / s) - special.ndtr((-q[:, None] - shift) / s)
    return out @ w


def dunnett_cdf(q: float, sizes: tuple[int, ...], control: int, df: float) -> float:
    """P(max |T_j| <= q) for comparisons with one control group (two-sided Dunnett)."""
    n = np.asarray(sizes, dtype=float)
    load = np.sqrt(n / (n + control))
    if not math.isfinite(df) or df > 1e6:
        return float(_max_t_cdf_normal(np.array([q]), load)[0])
    # Integrate over s = sqrt(chi2_df / df) between extreme quantiles.
    low, high = np.sqrt(sp_stats.chi2.ppf([1e-14, 1.0 - 1e-14], df) / df)
    high = min(high, 40.0)
    s = 0.5 * (high - low) * _NODES + 0.5 * (high + low)
    log_pdf = (
        math.log(2.0) + 0.5 * df * math.log(0.5 * df) - special.gammaln(0.5 * df)
        + (df - 1.0) * np.log(s) - 0.5 * df * s * s
    )
    weight = 0.5 * (high - low) * _WEIGHTS * np.exp(log_pdf)
    return float(min(1.0, weight @ _max_t_cdf_normal(q * s, load)))


def dunnett_sf(q: float, sizes: tuple[int, ...], control: int, df: float) -> float:
    return max(0.0, 1.0 - dunnett_cdf(abs(q), sizes, control, df))


@lru_cache(maxsize=256)
def dunnett_critical(alpha: float, sizes: tuple[int, ...], control: int, df: float) -> float:
    high = float(sp_stats.t.isf(alpha / (2.0 * len(sizes)), df)) + 1.0
    return float(optimize.brentq(lambda q: dunnett_sf(q, sizes, control, df) - alpha, 1e-6, high, xtol=1e-10))


def max_modulus_sf(q: float, count: int, df: float) -> float:
    """P(max |T_j| > q) for independent normals over a shared variance (Dunnett T3)."""
    if df > 1e6 or not math.isfinite(df):
        return float(-math.expm1(count * math.log(max(1e-300, 2.0 * special.ndtr(abs(q)) - 1.0))))
    low, high = np.sqrt(sp_stats.chi2.ppf([1e-14, 1.0 - 1e-14], df) / df)
    s = 0.5 * (high - low) * _NODES + 0.5 * (high + low)
    log_pdf = (
        math.log(2.0) + 0.5 * df * math.log(0.5 * df) - special.gammaln(0.5 * df)
        + (df - 1.0) * np.log(s) - 0.5 * df * s * s
    )
    weight = 0.5 * (high - low) * _WEIGHTS * np.exp(log_pdf)
    return float(np.clip(1.0 - weight @ (2.0 * special.ndtr(abs(q) * s) - 1.0) ** count, 0.0, 1.0))


@lru_cache(maxsize=256)
def max_modulus_critical(alpha: float, count: int, df: float) -> float:
    high = float(sp_stats.t.isf(alpha / (2.0 * count), df)) + 1.0
    return float(optimize.brentq(lambda q: max_modulus_sf(q, count, df) - alpha, 1e-6, high, xtol=1e-10))


def lilliefors_p(distance: float, n: int) -> float:
    """Dallal & Wilkinson (1986) approximation. Accurate up to P = 0.10."""
    d = distance
    if n > 100:
        d *= (n / 100.0) ** 0.49
        n = 100
    root = math.sqrt(n + 2.78019)
    return math.exp(
        -7.01256 * d * d * (n + 2.78019) + 2.99587 * d * root - 0.122119 + 0.974598 / math.sqrt(n) + 1.67997 / n
    )
