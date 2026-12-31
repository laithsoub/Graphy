"""Count matrices and one-column compositions, with explicit missing-data rules."""

import math

import numpy as np
from scipy import optimize, special, stats
from statsmodels.stats.proportion import proportion_confint

from ..errors import InvalidInputError
from .common import clean_scalars, make_table, sample, detail_tab


def run_shares(inputs, options, ctx):
    _, table = sample(inputs, "partsOfWhole.v1")
    rows = []
    for i, (rid, label, value, excluded) in enumerate(
        zip(
            *(
                table[c].to_pylist()
                for c in ("rowId", "rowLabel", "g0_r0", "g0_r0_excluded")
            )
        )
    ):
        if i % 1024 == 0:
            ctx.check_cancelled()
        if excluded or value is None:
            continue
        if not math.isfinite(value) or value < 0:
            raise InvalidInputError("Parts must be nonnegative and finite.")
        rows.append([label or rid, value])
    try:
        total = math.fsum(r[1] for r in rows)
    except OverflowError as exc:
        raise InvalidInputError("The sum of parts is too large.") from exc
    if not total:
        raise InvalidInputError("Include at least one positive value.")
    for row in rows:
        fraction = row[1] / total
        row.extend([fraction, fraction * 100])
    return [
        detail_tab(
            ctx,
            "summary",
            "Shares",
            [
                ("part", "Part", "string"),
                ("value", "Value", "float64"),
                ("fraction", "Fraction", "float64"),
                ("percent", "Share (%)", "float64"),
            ],
            rows,
            {"total": total, "parts": len(rows), "omitted": table.num_rows - len(rows)},
        )
    ]


def koopman(x1, n1, x2, n2, alpha):
    """Koopman's score interval for a relative risk (x1/n1) / (x2/n2). None means unbounded."""
    if not x1 and not x2:
        return None, None
    crit = stats.chi2.isf(alpha, 1)

    def score(log_ratio):
        r = math.exp(log_ratio)
        # Restricted maximum likelihood estimates under p1 = r * p2.
        A, B, C = r * (n1 + n2), -(r * (n1 + x2) + x1 + n2), x1 + x2
        p2 = (-B - math.sqrt(max(0.0, B * B - 4 * A * C))) / (2 * A)
        p1 = min(1.0, r * p2)
        value = 0.0
        for x, n, p in ((x1, n1, p1), (x2, n2, p2)):
            if 0 < p < 1:
                value += (x - n * p) ** 2 / (n * p * (1 - p))
            elif abs(x - n * p) > 1e-9:
                return math.inf
        return value - crit

    centre = math.log((x1 or 0.5) / n1) - math.log((x2 or 0.5) / n2)
    limit = lambda end: math.exp(optimize.brentq(score, centre, end, xtol=1e-12)) if score(end) > 0 else None
    low = limit(centre - 40) if x1 else 0.0
    return low, (limit(centre + 40) if x2 else None)


def baptista_pike(a, n1, m1, total, alpha):
    """Baptista-Pike interval for an odds ratio: values whose exact test keeps the table."""
    low_k, high_k = max(0, m1 - (total - n1)), min(n1, m1)
    k = np.arange(low_k, high_k + 1)
    base = -(
        special.gammaln(k + 1) + special.gammaln(n1 - k + 1)
        + special.gammaln(m1 - k + 1) + special.gammaln(total - n1 - m1 + k + 1)
    )

    def p_value(log_odds):
        w = base + k * log_odds
        w = np.exp(w - w.max())
        w /= w.sum()
        return float(w[w <= w[a - low_k] * (1 + 1e-9)].sum())

    centre = 0.0
    if low_k < a < high_k:
        centre = optimize.brentq(
            lambda t: float((special.softmax(base + k * t) * k).sum()) - a, -60, 60, xtol=1e-12
        )

    def edge(sign):
        # P is not monotone, so step outward to find the last accepted value, then refine.
        steps = np.arange(0.0, 40.0, 0.02)
        kept = [s for s in steps if p_value(centre + sign * s) > alpha]
        inside = max(kept) if kept else 0.0
        lo, hi = inside, inside + 0.02
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if p_value(centre + sign * mid) > alpha else (lo, mid)
        return math.exp(centre + sign * lo)

    return (0.0 if a == low_k else edge(-1)), (None if a == high_k else edge(1))


def newcombe(x1, n1, x2, n2, alpha):
    """Newcombe's interval for p1 - p2 from Wilson limits with continuity correction."""
    z = stats.norm.isf(alpha / 2)

    def wilson(x, n):
        p, q = x / n, 1 - x / n
        low = (2 * x + z * z - 1 - z * math.sqrt(max(0.0, z * z - 2 - 1 / n + 4 * p * (n * q + 1)))) / (2 * (n + z * z))
        high = (2 * x + z * z + 1 + z * math.sqrt(max(0.0, z * z + 2 - 1 / n + 4 * p * (n * q - 1)))) / (2 * (n + z * z))
        return (0.0 if x == 0 else max(0.0, low)), (1.0 if x == n else min(1.0, high))

    p1, p2 = x1 / n1, x2 / n2
    (l1, u1), (l2, u2) = wilson(x1, n1), wilson(x2, n2)
    return p1 - p2 - math.hypot(p1 - l1, u2 - p2), p1 - p2 + math.hypot(u1 - p1, p2 - l2)


def run_contingency(inputs, options, ctx):
    desc, t = sample(inputs, "contingency.v1")
    groups = desc["groups"]
    if min(t.num_rows, len(groups)) < 2:
        raise InvalidInputError("Supply at least two rows and two outcomes.")
    columns = []
    for j in range(len(groups)):
        ctx.check_cancelled()
        v = t[f"g{j}_r0"].to_numpy()
        if t[f"g{j}_r0_excluded"].to_numpy().any() or np.isnan(v).any():
            raise InvalidInputError(
                "Fill every count and reinclude excluded cells. Enter 0 only for an observed zero."
            )
        if not np.all((v >= 0) & (v <= 2147483647) & (v == np.floor(v))):
            raise InvalidInputError("Use whole counts between 0 and 2,147,483,647.")
        columns.append(v)
    matrix = np.column_stack(columns).astype(np.int64)
    if not matrix.any():
        raise InvalidInputError("Enter at least one count above zero.")
    if not matrix.sum(0).all() or not matrix.sum(1).all():
        raise InvalidInputError("One row or column adds up to zero. Remove it, or enter its counts.")
    confidence = float(options.get("confidenceLevel", 0.95))
    if not 0.5 <= confidence < 1.0:
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha, level = 1.0 - confidence, f"{100 * confidence:g}%"
    result = stats.chi2_contingency(matrix, correction=False)
    scalars = dict(
        chiSquare=result.statistic,
        df=result.dof,
        pValue=result.pvalue,
        total=matrix.sum(),
    )
    if (result.expected_freq < 5).any():
        ctx.warn(
            "smallExpected",
            "Some expected counts are below 5. The χ² approximation may be inaccurate.",
        )
    tests = [["Pearson χ² (uncorrected)", result.statistic, result.dof, result.pvalue]]
    estimates = []
    if matrix.shape == (2, 2):
        a, b, c, d = map(int, matrix.flat)
        fisher = stats.fisher_exact(matrix, alternative="two-sided")
        scalars["fisherP"] = fisher.pvalue
        tests.append(["Fisher (two-sided)", None, None, fisher.pvalue])
        yates = stats.chi2_contingency(matrix, correction=True)
        scalars["yatesChiSquare"], scalars["yatesP"] = yates.statistic, yates.pvalue
        tests.insert(1, ["χ² with Yates' correction", yates.statistic, yates.dof, yates.pvalue])
        n1, n2 = a + b, c + d
        for key, title, num, den, limits in [
            ("relativeRisk", "Relative risk (Koopman)", a * n2, c * n1, lambda: koopman(a, n1, c, n2, alpha)),
            ("oddsRatio", "Odds ratio (Baptista–Pike)", a * d, b * c, lambda: baptista_pike(a, n1, a + c, n1 + n2, alpha)),
        ]:
            ratio = num / den if den else None
            low, high = limits()
            if ratio is None:
                ctx.warn("zeroDenominator", f"{title} has a zero denominator, so it is infinite. No correction was applied.")
            scalars[key], scalars[f"{key}Lower"], scalars[f"{key}Upper"] = ratio, low, high
            estimates.append([title, ratio, low, high])
        low, high = newcombe(a, n1, c, n2, alpha)
        scalars["riskDifference"] = a / n1 - c / n2
        estimates.append(["Difference between proportions (Newcombe)", a / n1 - c / n2, low, high])
        for key, title, num, den in [
            ("sensitivity", "Sensitivity", a, a + c),
            ("specificity", "Specificity", d, b + d),
            ("ppv", "Positive predictive value", a, a + b),
            ("npv", "Negative predictive value", d, c + d),
        ]:
            low, high = proportion_confint(num, den, alpha=alpha, method="wilson")
            scalars[key] = num / den
            estimates.append([title, num / den, low, high])
    tables = [
        make_table(
            "tests",
            "Independence tests",
            [
                ("test", "Test", "string"),
                ("statistic", "χ²", "float64"),
                ("df", "df", "int64"),
                ("pValue", "P value", "float64"),
            ],
            tests,
        )
    ]
    if estimates:
        tables.append(
            make_table(
                "estimates",
                "First row = exposed / test positive · First column = outcome positive",
                [
                    ("metric", "Measure", "string"),
                    ("estimate", "Estimate", "float64"),
                    ("lower", f"{level} CI lower", "float64"),
                    ("upper", f"{level} CI upper", "float64"),
                ],
                estimates,
            )
        )
    rows = []
    for i, (label, rid) in enumerate(
        zip(t["rowLabel"].to_pylist(), t["rowId"].to_pylist())
    ):
        ctx.check_cancelled()
        for j, g in enumerate(groups):
            rows.append(
                [
                    label or rid,
                    g["title"],
                    int(matrix[i, j]),
                    result.expected_freq[i, j],
                ]
            )
    return [
        {
            "id": "summary",
            "title": "Tests & estimates",
            "scalars": clean_scalars(scalars),
            "tables": tables,
        },
        detail_tab(
            ctx,
            "cells",
            "Observed & expected",
            [
                ("row", "Group", "string"),
                ("outcome", "Outcome", "string"),
                ("count", "Observed", "int64"),
                ("expected", "Expected", "float64"),
            ],
            rows,
        ),
    ]
