"""Multiple comparisons shared by one-way, two-way and rank-based tests."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import stats as sp_stats

from ..errors import InvalidInputError
from . import exact
from .common import make_table, significance_stars

TITLES = {
    "tukey": "Tukey's",
    "dunnett": "Dunnett's",
    "sidak": "Šídák's",
    "bonferroni": "Bonferroni's",
    "holmSidak": "Holm–Šídák's",
    "bh": "Benjamini–Hochberg FDR",
    "by": "Benjamini–Yekutieli FDR",
    "bky": "Benjamini, Krieger & Yekutieli FDR",
    "lsd": "Uncorrected Fisher's LSD",
    "gamesHowell": "Games–Howell's",
    "dunnettT3": "Dunnett's T3",
    "tamhaneT2": "Tamhane's T2",
    "dunn": "Dunn's",
}
# These rely on comparing every pair, or on comparing with one control.
ALL_PAIRS = {"tukey", "gamesHowell"}
WITH_CONTROL = {"dunnett"}
NEEDS_DESIGN = "Choose which groups to compare."


@dataclass
class Pair:
    a: str
    b: str
    label: str
    diff: float
    se: float
    df: float
    family: str = ""
    n_a: int = 0
    n_b: int = 0


def step_down_sidak(raw: list[float]) -> list[float]:
    """Holm-Šídák step-down adjusted P values."""
    m = len(raw)
    adjusted = [0.0] * m
    running = 0.0
    for rank, i in enumerate(sorted(range(m), key=raw.__getitem__)):
        p = min(1.0, max(0.0, raw[i]))
        value = 1.0 if p >= 1.0 else -math.expm1((m - rank) * math.log1p(-p))
        running = max(running, min(1.0, value))
        adjusted[i] = running
    return adjusted


def fdr(raw: list[float], method: str, rate: float) -> list[float]:
    """False discovery rate q values. `rate` matters only for the two-stage method."""
    m = len(raw)
    if not m:
        return []
    order = sorted(range(m), key=raw.__getitem__)
    scale = float(m)
    if method == "by":
        scale *= sum(1.0 / i for i in range(1, m + 1))
    elif method == "bky":
        # Stage one estimates how many null hypotheses are true.
        stage = rate / (1.0 + rate)
        rejected = max((r for r, i in enumerate(order, 1) if raw[i] <= stage * r / m), default=0)
        # If everything is rejected the estimate would be zero true nulls; keep the full count, as Prism does.
        scale = (m - rejected if rejected < m else m) * (1.0 + rate)
    q = [1.0] * m
    running = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, raw[i] * scale / rank)
        q[i] = min(1.0, running)
    return q


def choose_pairs(
    ids: list[str], method: str, options: dict[str, Any]
) -> tuple[list[tuple[int, int]], str]:
    """Which groups to compare: every pair, each against a control, or a chosen list."""
    design = options.get("comparisons") or ("control" if method in WITH_CONTROL else "all")
    position = {cid: i for i, cid in enumerate(ids)}
    if design not in ("all", "control", "selected"):
        raise InvalidInputError("comparisons must be 'all', 'control' or 'selected'.")
    if method in ALL_PAIRS and design != "all":
        raise InvalidInputError(
            f"{TITLES[method]} test compares every pair. Choose Šídák's or Bonferroni's test for a control or selected pairs."
        )
    if method in WITH_CONTROL and design != "control":
        raise InvalidInputError("Dunnett's test compares each group with one control group.")
    if design == "control":
        control = options.get("controlColumn")
        if control is None:
            control = ids[0]
        if control not in position:
            raise InvalidInputError("The control group has no data. Choose another control group.", {"field": "controlColumn"})
        c = position[control]
        return [(c, j) for j in range(len(ids)) if j != c], design
    if design == "selected":
        pairs = []
        for item in options.get("pairs") or []:
            if not isinstance(item, (list, tuple)) or len(item) != 2 or item[0] == item[1]:
                raise InvalidInputError("Each selected pair needs two different groups.", {"field": "pairs"})
            if item[0] not in position or item[1] not in position:
                raise InvalidInputError("A selected pair uses a group without data.", {"field": "pairs"})
            pairs.append((position[item[0]], position[item[1]]))
        if not pairs:
            raise InvalidInputError("Select at least one pair of groups to compare.", {"field": "pairs"})
        return pairs, design
    return [(i, j) for i in range(len(ids)) for j in range(i + 1, len(ids))], design


def evaluate(pairs: list[Pair], method: str, alpha: float, groups: int, sizes=None) -> list[dict[str, Any]]:
    """Test statistics, adjusted P values and simultaneous intervals for one family.

    `groups` is the number of means Tukey's range covers. For Dunnett, every pair is
    (control, other) and `sizes` overrides the group sizes that set the correlation.
    """
    m = len(pairs)
    stats = [abs(p.diff) / p.se if p.se > 0 else (0.0 if p.diff == 0 else math.inf) for p in pairs]
    raw = [float(2.0 * sp_stats.t.sf(t, p.df)) for t, p in zip(stats, pairs)]
    critical: list[float | None]
    root2 = math.sqrt(2.0)
    if method in ("tukey", "gamesHowell"):
        adjusted = [
            float(sp_stats.studentized_range.sf(t * root2, groups, p.df)) if math.isfinite(t) else 0.0
            for t, p in zip(stats, pairs)
        ]
        cache = {df: float(sp_stats.studentized_range.ppf(1.0 - alpha, groups, df)) / root2 for df in {p.df for p in pairs}}
        critical = [cache[p.df] for p in pairs]
        shown = [t * root2 for t in stats]
    else:
        shown = stats
        if method == "dunnett":
            others = tuple(sizes[1]) if sizes else tuple(p.n_b for p in pairs)
            control = sizes[0] if sizes else pairs[0].n_a
            adjusted = [exact.dunnett_sf(t, others, control, p.df) if math.isfinite(t) else 0.0 for t, p in zip(stats, pairs)]
            critical = [exact.dunnett_critical(alpha, others, control, p.df) for p in pairs]
        elif method == "dunnettT3":
            adjusted = [exact.max_modulus_sf(t, m, p.df) if math.isfinite(t) else 0.0 for t, p in zip(stats, pairs)]
            critical = [exact.max_modulus_critical(alpha, m, p.df) for p in pairs]
        elif method in ("sidak", "tamhaneT2"):
            adjusted = [1.0 if p >= 1.0 else -math.expm1(m * math.log1p(-p)) for p in raw]
            level = -math.expm1(math.log1p(-alpha) / m) if m else alpha
            critical = [float(sp_stats.t.isf(level / 2.0, p.df)) for p in pairs]
        elif method == "bonferroni":
            adjusted = [min(1.0, p * m) for p in raw]
            critical = [float(sp_stats.t.isf(alpha / (2.0 * m), p.df)) for p in pairs]
        elif method == "lsd":
            adjusted = raw
            critical = [float(sp_stats.t.isf(alpha / 2.0, p.df)) for p in pairs]
        elif method == "holmSidak":
            adjusted, critical = step_down_sidak(raw), [None] * m
        elif method in ("bh", "by", "bky"):
            adjusted, critical = fdr(raw, method, alpha), [None] * m
        else:
            raise InvalidInputError(f"Unsupported multiple comparisons test '{method}'.", {"field": "multipleComparisons"})
    # Adjusting can only raise a P value. This also catches rounding far out in the tail.
    if method not in ("bh", "by", "bky"):
        adjusted = [max(q, p) for q, p in zip(adjusted, raw)]
    records = []
    for p, t, q, c in zip(pairs, shown, adjusted, critical):
        records.append(
            {
                "groupA": p.a,
                "groupB": p.b,
                "family": p.family,
                "label": p.label,
                "meanDiff": p.diff,
                "seDiff": p.se,
                "stat": t if math.isfinite(t) else None,
                "df": p.df,
                "ciLower": p.diff - c * p.se if c is not None else None,
                "ciUpper": p.diff + c * p.se if c is not None else None,
                "adjustedP": q,
                "significant": bool(q < alpha),
                "stars": significance_stars(q),
            }
        )
    return records


def comparison_table(records: list[dict[str, Any]], method: str, alpha: float) -> dict[str, Any]:
    if not records:
        return make_table("multiple_comparisons", "Multiple comparisons", [("pair", "Comparison", "string")], [])
    level = f"{100.0 * (1.0 - alpha):g}% CI"
    q = {"tukey": "q", "gamesHowell": "q", "dunnett": "q"}.get(method, "t")
    p_title = {"lsd": "Individual P", "bh": "q value", "by": "q value", "bky": "q value"}.get(method, "Adjusted P")
    return make_table(
        "multiple_comparisons",
        f"{TITLES[method]} multiple comparisons" + ("" if method in ("lsd", "bh", "by", "bky") else " test"),
        [
            ("comparison", "Comparison", "string"),
            ("meanDiff", "Mean diff.", "float64"),
            ("seDiff", "SE of diff.", "float64"),
            ("stat", q, "float64"),
            ("df", "df", "float64"),
            ("ciLower", f"{level} lower", "float64"),
            ("ciUpper", f"{level} upper", "float64"),
            ("adjustedP", p_title, "float64"),
            ("stars", "Summary", "string"),
        ],
        [
            [r[k] for k in ("label", "meanDiff", "seDiff", "stat", "df", "ciLower", "ciUpper", "adjustedP", "stars")]
            for r in records
        ],
    )


def dunn(
    ids: list[str], titles: list[str], mean_ranks: list[float], sizes: list[int], variance: float,
    pairs: list[tuple[int, int]], alpha: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Dunn's test. The Bonferroni factor counts only the comparisons made."""
    records = []
    for i, j in pairs:
        diff = mean_ranks[i] - mean_ranks[j]
        se = math.sqrt(variance * (1.0 / sizes[i] + 1.0 / sizes[j]))
        z = abs(diff) / se if se > 0 else 0.0
        p = min(1.0, float(2.0 * sp_stats.norm.sf(z)) * len(pairs))
        records.append(
            {
                "groupA": ids[i], "groupB": ids[j], "label": f"{titles[i]} vs. {titles[j]}",
                "meanRankDiff": diff, "z": z, "adjustedP": p,
                "significant": bool(p < alpha), "stars": significance_stars(p),
            }
        )
    table = make_table(
        "multiple_comparisons",
        "Dunn's multiple comparisons test",
        [
            ("comparison", "Comparison", "string"),
            ("rankDiff", "Mean rank diff.", "float64"),
            ("z", "Z", "float64"),
            ("adjustedP", "Adjusted P", "float64"),
            ("stars", "Summary", "string"),
        ],
        [[r["label"], r["meanRankDiff"], r["z"], r["adjustedP"], r["stars"]] for r in records],
    )
    return records, table


def tie_corrected_variance(values: np.ndarray) -> float:
    n = values.size
    _, counts = np.unique(values, return_counts=True)
    ties = float(np.sum(counts.astype(float) ** 3 - counts)) / (12.0 * (n - 1)) if n > 1 else 0.0
    return n * (n + 1.0) / 12.0 - ties
