"""Count matrices and one-column compositions, with explicit missing-data rules."""

import math

import numpy as np
from scipy import stats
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
    if not matrix.sum(0).all() or not matrix.sum(1).all():
        raise InvalidInputError("Every row and column must have a positive total.")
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
        for key, title, num, den in [
            ("relativeRisk", "Relative risk", a * (c + d), c * (a + b)),
            ("oddsRatio", "Sample odds ratio", a * d, b * c),
        ]:
            ratio = num / den if den else None
            if ratio is None:
                ctx.warn(
                    "zeroDenominator",
                    f"{title} has a zero denominator. No correction applied.",
                )
            scalars[key] = ratio
            estimates.append([title, ratio, None, None])
        for key, title, num, den in [
            ("sensitivity", "Sensitivity", a, a + c),
            ("specificity", "Specificity", d, b + d),
            ("ppv", "Positive predictive value", a, a + b),
            ("npv", "Negative predictive value", d, c + d),
        ]:
            low, high = proportion_confint(num, den, method="wilson")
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
                    ("lower", "Wilson 95% low", "float64"),
                    ("upper", "Wilson 95% high", "float64"),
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
