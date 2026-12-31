"""Published SciPy examples and independent checks of Phase 4 edge cases."""

import threading

import pyarrow as pa
import pytest

from graphy_worker.errors import InvalidInputError
from graphy_worker.protocol import validate_attachment_table
from graphy_worker.stats import OPERATIONS
from graphy_worker.stats.common import AnalysisContext


def run(op, x, *columns, omit=None):
    kind = op.split(".")[0]
    survival = kind == "survival"
    n = len(x)
    desc = {"role": kind + ".v1", "rows": n}
    fields = {"rowId": [f"r{i+1}" for i in range(n)]}
    if survival:
        fields.update(x=pa.array(x, type=pa.float64()), xExcluded=[False] * n)
        desc["x"] = {"scale": "elapsed"}
    else:
        fields["rowLabel"] = x
        desc["rowFactor"] = {}
    groups = []
    for i, values in enumerate(columns):
        groups.append(dict(id=f"c{i}", title=f"G{i}", replicates=1))
        key = ("y" if survival else "g") + str(i) + "_r0"
        fields[key] = pa.array(values, type=pa.float64())
        fields[key + "_excluded"] = [omit == (i, r) for r in range(n)]
    desc["series" if survival else "groups"] = groups
    table = pa.table(fields)
    validate_attachment_table(desc, table)
    ctx = AnalysisContext("test", threading.Event(), lambda _: None)
    return OPERATIONS[op][1]({"sample": (desc, table)}, {}, ctx), ctx


counts = "contingency.independence"
survival = "survival.kaplan_meier"
shares = "partsOfWhole.shares"


def test_pearson():
    # https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.contingency.chi2_contingency.html
    (summary, cells), _ = run(counts, ["A", "B"], [10, 20], [10, 20], [20, 20])
    assert summary["scalars"] == pytest.approx(
        dict(total=100, df=2, chiSquare=2.7777777777777777, pValue=0.24935220877729619)
    )
    assert [r[-1] for r in cells["tables"][0]["rows"]] == [12, 12, 16, 18, 18, 24]


def test_fisher_and_diagnostic_orientation():
    # https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.fisher_exact.html
    (summary, _), ctx = run(counts, ["Positive", "Negative"], [6, 1], [2, 4])
    s = summary["scalars"]
    assert s["fisherP"] == pytest.approx(0.10256410256410256)
    assert ctx.warnings[0]["code"] == "smallExpected"
    assert [
        s[k]
        for k in (
            "relativeRisk",
            "oddsRatio",
            "sensitivity",
            "specificity",
            "ppv",
            "npv",
        )
    ] == pytest.approx([3.75, 12, 6 / 7, 4 / 6, 6 / 8, 4 / 5])
    assert summary["tables"][1]["rows"][3][2:] == pytest.approx(
        [0.48687217, 0.97432038]
    )


def test_counts_preserve_zeros_reject_gaps():
    (summary, _), _ = run(counts, ["A", "B"], [1, 0], [0, 2])
    assert summary["scalars"]["oddsRatio"] is None
    for bad in (None, 1.5, -1):
        with pytest.raises(InvalidInputError):
            run(counts, ["A", "B"], [bad, 1], [1, 1])
    with pytest.raises(InvalidInputError):
        run(counts, ["A", "B"], [0, 1], [1, 1], omit=(0, 0))


def test_fanbelt():
    # https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ecdf.html
    (summary, curve), _ = run(
        survival, [77, 47, 81, 56, 80, 62, 60, 43, 71, 37], [1] * 5 + [0] * 5
    )
    assert [r[-1] for r in curve["tables"][0]["rows"]] == pytest.approx(
        [1, 1, 0.875, 0.75, 0.75, 0.75, 0.75, 0.5, 0.25, 0]
    )
    assert summary["scalars"]["c0"]["median"] == 78.5  # Exactly 50% from 77 until the next event at 80


def test_logrank():
    # https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.logrank.html
    a = [
        6,
        13,
        21,
        30,
        37,
        38,
        49,
        50,
        63,
        79,
        86,
        98,
        202,
        219,
        31,
        47,
        80,
        82,
        82,
        149,
    ]
    b = [
        10,
        10,
        12,
        13,
        14,
        15,
        16,
        17,
        18,
        20,
        24,
        24,
        25,
        28,
        30,
        33,
        35,
        37,
        40,
        40,
        46,
        48,
        76,
        81,
        82,
        91,
        112,
        181,
        34,
        40,
        70,
    ]
    (summary, _), _ = run(
        survival,
        a + b,
        [1] * 14 + [0] * 6 + [None] * len(b),
        [None] * len(a) + [1] * 28 + [0] * 3,
    )
    assert summary["scalars"]["logRank"]["pValue"] == pytest.approx(0.00618, abs=1e-5)


def test_weighted_risk_sets_and_ties():
    # Gehan-Breslow weights = pooled risk count. At times 1,2,3 weights are 4,3,2.
    # A has both first events, B has both last events. O-E = 2+2, variance = 4+2.
    (summary, _), _ = run(
        survival, [1, 2, 3, 4], [1, 1, None, None], [None, None, 1, 1]
    )
    assert summary["scalars"]["breslow"]["chiSquare"] == pytest.approx(16 / 6)
    (summary, curve), _ = run(survival, [3, 1, 1, 2], [0, 0, 1, 1], omit=(0, 3))
    assert curve["tables"][0]["rows"][0][1:] == pytest.approx([1, 3, 1, 1, 2 / 3])
    assert summary["scalars"]["c0"]["median"] is None
    (summary, _), ctx = run(survival, [1, 2], [0, 0], [0, 0])
    assert summary["scalars"]["logRank"]["pValue"] == 1 and ctx.warnings
    with pytest.raises(InvalidInputError):
        run(survival, [None], [1])


def test_shares_and_arrow_output():
    (summary,), _ = run(shares, ["A", "B", "C", "D"], [0.5, 1.5, None, 2], omit=(0, 3))
    assert summary["scalars"] == dict(total=2, parts=2, omitted=2)
    assert [r[-1] for r in summary["tables"][0]["rows"]] == [25, 75]
    with pytest.raises(InvalidInputError):
        run(shares, ["A"], [0])
    (summary,), ctx = run(shares, ["A"] * 300, [1] * 300)
    assert summary["attachment"] == ctx.attachments[0][0]["id"]
    assert pa.ipc.open_stream(ctx.attachments[0][1]).read_all().num_rows == 300
