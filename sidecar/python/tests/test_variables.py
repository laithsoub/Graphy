"""Numerical references for the variables.v1 case table and all three operations."""

from threading import Event

import numpy as np
import pyarrow as pa
import pytest

from graphy_worker.errors import InvalidInputError
from graphy_worker.protocol import validate_attachment_table
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.correlation import correlation
from graphy_worker.stats.variables import pca, linear


def data(*columns, roles=None, exclude=None):
    n = len(columns[0])
    fields = {"rowId": [f"r{i+1}" for i in range(n)]}
    variables = []
    for i, values in enumerate(columns):
        role = roles[i] if roles else "continuous"
        variables.append(dict(id=f"c{i}", title=f"Field {i}", role=role))
        fields[f"v{i}"] = pa.array(
            values, type=pa.float64() if role == "continuous" else pa.string()
        )
        fields[f"excluded{i}"] = [exclude == (i, row) for row in range(n)]
    desc = dict(role="variables.v1", rows=n, variables=variables)
    t = pa.table(fields)
    validate_attachment_table(desc, t)
    return {"sample": (desc, t)}


def ctx():
    return AnalysisContext("vars", Event(), lambda _: None)


def test_pearson_complete_cases():
    # https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.pearsonr.html
    source = data(
        [1, 2, 3, 4, 5, 6, 7, 8, 9],
        [10, 9, 2.5, 6, 4, 3, 2, None, 20],
        [None] * 9,
        exclude=(0, 8),
    )
    context = ctx()
    matrix, p, pairs = correlation(source, {"columns": ["c0", "c1"]}, context)
    s = matrix["scalars"]
    assert s["n"] == 7 and s["missing"] == s["excluded"] == 1
    assert s["pairs"]["c1"]["c0"] == pytest.approx(-0.828503883588428, abs=1e-12)
    assert p["tables"][0]["rows"][0][2] == pytest.approx(
        0.021280260007523286, abs=1e-12
    )
    assert p["tables"][0]["rows"][0][1] is None
    assert pairs["tables"][0]["rows"][0][1] == 7
    context = ctx()
    correlation(source, {"columns": ["c0", "c1"], "excludeIncompleteRows": True}, context)
    assert context.warnings[0]["code"] == "completeCases"


def test_spearman_reference():
    # https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html
    source = data([1, 2, 3, 4, 5], [5, 6, 7, 8, 7])
    matrix, p, pairs = correlation(source, {"method": "spearman"}, ctx())
    assert matrix["scalars"]["pairs"]["c1"]["c0"] == pytest.approx(
        0.8207826816681233, abs=1e-12
    )
    assert p["scalars"]["pairs"]["c1"]["c0"] == pytest.approx(
        16 / 120, abs=1e-12  # Exact: 16 of the 120 orderings are at least this extreme.
    )


def test_spearman_uses_average_ranks():
    # Ranks (1, 2.5, 2.5, 4), (4, 3, 2, 1), dot product after centering = -4.5.
    context = ctx()
    matrix, *_ = correlation(
        data([2, 4, 4, 9], [12, 11, 7, 1]), {"method": "spearman"}, context
    )
    assert matrix["scalars"]["pairs"]["c1"]["c0"] == pytest.approx(
        -4.5 / np.sqrt(4.5 * 5)
    )
    assert not context.warnings  # Small samples are exact, so nothing to caution about.


def test_pca_smith():
    # Lindsay Smith, A tutorial on Principal Components Analysis, section 3.1.
    # Eigenvalues also at https://indico.ifj.edu.pl/event/271/attachments/1139/1724/lecture_6.pdf p.34.
    x = [2.5, 0.5, 2.2, 1.9, 3.1, 2.3, 2, 1, 1.5, 1.1]
    y = [2.4, 0.7, 2.9, 2.2, 3, 2.7, 1.6, 1.1, 1.6, 0.9]
    variance, weights, scores = pca(data(x, y), {"standardize": False}, ctx())
    assert [r[1] for r in variance["tables"][0]["rows"]] == pytest.approx(
        [1.28402771, 0.0490833989], abs=1e-8
    )
    w = np.array([r[1:] for r in weights["tables"][0]["rows"]])
    assert w[:, 0] == pytest.approx([0.677873399, 0.735178656], abs=1e-8)
    z = np.array([r[2:] for r in scores["tables"][0]["rows"]])
    raw = np.column_stack([x, y])
    np.testing.assert_allclose(z @ w.T, raw - raw.mean(axis=0), atol=1e-12)
    standard, _, _ = pca(data(x, np.array(y) * 1000), {}, ctx())
    assert sum(r[1] for r in standard["tables"][0]["rows"]) == pytest.approx(2)


def test_longley_certified_least_squares():
    # NIST StRD Longley, response followed by six regressors and fitted intercept.
    # https://www.itl.nist.gov/div898/strd/lls/data/LINKS/DATA/Longley.dat
    x = np.array(
        [
            [60323, 83, 234289, 2356, 1590, 107608, 1947],
            [61122, 88.5, 259426, 2325, 1456, 108632, 1948],
            [60171, 88.2, 258054, 3682, 1616, 109773, 1949],
            [61187, 89.5, 284599, 3351, 1650, 110929, 1950],
            [63221, 96.2, 328975, 2099, 3099, 112075, 1951],
            [63639, 98.1, 346999, 1932, 3594, 113270, 1952],
            [64989, 99, 365385, 1870, 3547, 115094, 1953],
            [63761, 100, 363112, 3578, 3350, 116219, 1954],
            [66019, 101.2, 397469, 2904, 3048, 117388, 1955],
            [67857, 104.6, 419180, 2822, 2857, 118734, 1956],
            [68169, 108.4, 442769, 2936, 2798, 120445, 1957],
            [66513, 110.8, 444546, 4681, 2637, 121950, 1958],
            [68655, 112.6, 482704, 3813, 2552, 123366, 1959],
            [69564, 114.2, 502601, 3931, 2514, 125368, 1960],
            [69331, 115.7, 518173, 4806, 2572, 127852, 1961],
            [70551, 116.9, 554894, 4007, 2827, 130081, 1962],
        ]
    )
    model, coefficients, residuals = linear(data(*x.T), {"response": "c0"}, ctx())
    assert model["scalars"]["rSquared"] == pytest.approx(0.995479004577296, abs=1e-10)
    assert model["scalars"]["residualSD"] == pytest.approx(304.854073561965, abs=1e-6)
    beta = [r[1] for r in coefficients["tables"][0]["rows"]]
    np.testing.assert_allclose(
        beta,
        [
            -3482258.63459582,
            15.0618722713733,
            -0.035819179292591,
            -2.02022980381683,
            -1.03322686717359,
            -0.05110410565358,
            1829.15146461355,
        ],
        rtol=1e-7,
    )
    assert len(residuals["tables"][0]["rows"]) == 16


def test_categorical_reference_and_case_labels():
    source = data(
        ["R1", "R2", "R3", "R4", "R5", "R6"],
        ["B", "A", "A", "B", "A", "B"],
        [3, 1, 3, 7, 2, 5],
        roles=["label", "categorical", "continuous"],
        exclude=(1, 3),
    )
    context = ctx()
    model, coef, resid = linear(source, {"response": "c2", "columns": ["c1"]}, context)
    assert model["scalars"]["n"] == 5
    assert [r[1] for r in coef["tables"][0]["rows"]] == pytest.approx([2, 2])
    assert resid["tables"][0]["rows"][3][:2] == ["r5", "R5"]
    assert "uses A" in context.warnings[-1]["message"]
    with pytest.raises(InvalidInputError):
        correlation(source, {"columns": ["c1", "c2"]}, ctx())


def test_casts_and_singular_selections():
    source = data([1, 2, 3, 4, 5], [2, 4, 6, 8, 10], [4, 2, 1, 2, 3])
    with pytest.raises(InvalidInputError, match="linearly dependent"):
        linear(source, {"response": "c2"}, ctx())
    with pytest.raises(InvalidInputError, match="constant"):
        pca(data([1, 1, 1], [1, 2, 3]), {}, ctx())
    with pytest.raises(InvalidInputError, match="distinct"):
        correlation(source, {"columns": ["c1", "c1"]}, ctx())
    desc, t = source["sample"]
    desc["variables"][0]["role"] = "categorical"
    with pytest.raises(InvalidInputError):
        validate_attachment_table(desc, t)
    desc["variables"][1]["id"] = "c0"
    with pytest.raises(InvalidInputError):
        validate_attachment_table(desc, t)
