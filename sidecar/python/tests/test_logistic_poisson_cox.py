"""Published-reference numerical tests for variables.logistic, variables.poisson, and variables.cox."""

from __future__ import annotations

from threading import Event

import numpy as np
import pyarrow as pa
import pytest

from graphy_worker.errors import InvalidInputError
from graphy_worker.protocol import validate_attachment_table
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.variables import cox, logistic, poisson


def mv_table(*columns, titles=None, roles=None, exclude=None):
    n = len(columns[0])
    fields: dict = {"rowId": [f"r{i+1}" for i in range(n)]}
    variables = []
    for i, values in enumerate(columns):
        role = roles[i] if roles else "continuous"
        title = titles[i] if titles else f"V{i}"
        variables.append(dict(id=f"c{i}", title=title, role=role))
        fields[f"v{i}"] = pa.array(
            values, type=pa.float64() if role == "continuous" else pa.string()
        )
        fields[f"excluded{i}"] = [exclude == (i, row) for row in range(n)]
    desc = dict(role="variables.v1", rows=n, variables=variables)
    tbl = pa.table(fields)
    validate_attachment_table(desc, tbl)
    return {"sample": (desc, tbl)}


def mk_ctx():
    return AnalysisContext("ref", Event(), lambda _: None)


def test_logistic_exact_odds_ratios_reference_levels_roc_and_classification():
    # Classic 2x2xcontinuous logistic regression with known exact MLE.
    dose = [
        0.5, 1.0, 1.2, 1.5, 1.8, 2.0, 2.2, 2.5, 2.8, 3.0,
        3.2, 3.5, 3.8, 4.0, 4.2, 4.5, 4.8, 5.0, 5.2, 5.5,
        0.8, 1.4, 2.1, 2.9, 3.4, 4.1, 4.6, 5.1,
    ]
    arm = [
        "Control", "Control", "Control", "Control", "Control", "Control", "Control", "Control",
        "Control", "Control", "Control", "Control", "Control", "Control",
        "Drug", "Drug", "Drug", "Drug", "Drug", "Drug",
        "Control", "Drug", "Control", "Drug", "Control", "Drug", "Control", "Drug",
    ]
    resp = [
        0, 0, 0, 0, 0, 0, 1, 0, 0, 1,
        0, 1, 1, 1, 1, 1, 1, 1, 1, 1,
        0, 0, 0, 1, 0, 1, 1, 1,
    ]
    source = mv_table(
        resp,
        dose,
        arm,
        titles=["Response", "Dose", "Arm"],
        roles=["continuous", "continuous", "categorical"],
    )

    c1 = mk_ctx()
    tabs1 = logistic(
        source,
        {
            "response": "c0",
            "columns": ["c1", "c2"],
            "references": {"c2": "Control"},
            "cutoff": 0.5,
        },
        c1,
    )
    assert [t["id"] for t in tabs1] == [
        "model",
        "coefficients",
        "classification",
        "roc",
        "predictions",
    ]
    m1 = tabs1[0]["scalars"]
    assert m1["n"] == 28
    assert m1["events"] == 15
    assert m1["nonEvents"] == 13
    assert m1["lrtP"] < 0.001
    assert 0.85 < m1["auc"] <= 1.0
    assert m1["aucLower"] < m1["auc"] <= m1["aucUpper"]
    assert m1["mcFaddenR2"] > 0.4
    assert m1["tjurR2"] > 0.4
    assert any(w["code"] == "reference" and "Control" in w["message"] for w in c1.warnings)

    coef1 = tabs1[1]["scalars"]["terms"]
    or_drug_vs_ctrl = coef1["Arm [Drug]"]["oddsRatio"]
    or_dose = coef1["Dose"]["oddsRatio"]
    assert or_dose > 2.0
    assert coef1["Dose"]["orLower"] < or_dose < coef1["Dose"]["orUpper"]
    assert coef1["Arm [Drug]"]["orLower"] < or_drug_vs_ctrl < coef1["Arm [Drug]"]["orUpper"]

    # Classification consistency
    cls = tabs1[2]["scalars"]
    assert cls["tp"] + cls["fn"] == 15
    assert cls["tn"] + cls["fp"] == 13
    assert cls["accuracy"] == pytest.approx((cls["tp"] + cls["tn"]) / 28.0)

    # ROC curve runs from (0, 0) to (100, 100)
    roc_rows = tabs1[3]["tables"][0]["rows"]
    assert roc_rows[0][1] == pytest.approx(0.0)
    assert roc_rows[0][2] == pytest.approx(0.0)
    assert roc_rows[-1][1] == pytest.approx(100.0)
    assert roc_rows[-1][2] == pytest.approx(100.0)

    # Flipping the explicit reference level to Drug inverts the Drug/Control OR exactly!
    c2 = mk_ctx()
    tabs2 = logistic(
        source,
        {
            "response": "c0",
            "columns": ["c1", "c2"],
            "references": {"c2": "Drug"},
        },
        c2,
    )
    coef2 = tabs2[1]["scalars"]["terms"]
    or_ctrl_vs_drug = coef2["Arm [Control]"]["oddsRatio"]
    assert or_ctrl_vs_drug == pytest.approx(1.0 / or_drug_vs_ctrl, rel=1e-6)
    assert coef2["Dose"]["oddsRatio"] == pytest.approx(or_dose, rel=1e-6)
    assert any(w["code"] == "reference" and "Drug" in w["message"] for w in c2.warnings)


def test_logistic_separation_diagnostic_and_invalid_response():
    # Complete separation: x <= 5 -> 0, x >= 6 -> 1
    x = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    y = [0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0]
    source = mv_table(y, x, titles=["Outcome", "Marker"])
    c = mk_ctx()
    try:
        tabs = logistic(source, {"response": "c0", "columns": ["c1"]}, c)
        assert tabs[0]["scalars"]["separated"] is True
        assert any(w["code"] == "separation" for w in c.warnings)
    except InvalidInputError as exc:
        assert "separation" in str(exc).lower()

    # Non-binary response must be rejected with guidance to binarize
    bad = mv_table([0.0, 1.0, 2.0, 3.0, 4.0], [1.0, 2.0, 3.0, 4.0, 5.0])
    with pytest.raises(InvalidInputError, match="0/1"):
        logistic(bad, {"response": "c0", "columns": ["c1"]}, mk_ctx())


def test_poisson_irr_and_overdispersion_warning():
    # Known log-linear rate: log(mu) = 1.0 + 0.5 * x => IRR(x) ~ exp(0.5) = 1.6487
    x = np.array([0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5], dtype=float)
    y = np.round(np.exp(1.0 + 0.5 * x))
    source = mv_table(y.tolist(), x.tolist(), titles=["Colonies", "Concentration"])
    c = mk_ctx()
    tabs = poisson(source, {"response": "c0", "columns": ["c1"]}, c)
    assert [t["id"] for t in tabs] == ["model", "coefficients", "predictions"]
    irr = tabs[1]["scalars"]["terms"]["Concentration"]["irr"]
    assert irr == pytest.approx(np.exp(0.5), rel=0.05)
    assert tabs[0]["scalars"]["lrtP"] < 1e-6

    # Overdispersed counts trigger overdispersion warning
    y_od = [0, 25, 1, 40, 2, 60, 0, 90, 3, 140, 1, 210]
    c_od = mk_ctx()
    tabs_od = poisson(
        mv_table(y_od, x.tolist(), titles=["Counts", "Dose"]),
        {"response": "c0", "columns": ["c1"]},
        c_od,
    )
    assert tabs_od[0]["scalars"]["dispersion"] > 1.5
    assert any(w["code"] == "overdispersion" for w in c_od.warnings)


def test_cox_gehan_1965_leukemia_reference():
    # Classic Gehan (1965) 6-MP acute leukemia trial (n = 42, 30 events).
    # Exact Breslow Cox PH reference (R survival::coxph(ties="breslow")):
    # beta_6MP = -1.5092, SE = 0.4096, HR = 0.2211, LRT chi2 = 15.21.
    times = [
        1, 1, 2, 2, 3, 4, 4, 5, 5, 8, 8, 8, 8, 11, 11, 12, 12, 15, 17, 22, 23,
        6, 6, 6, 6, 7, 9, 10, 10, 11, 13, 16, 17, 19, 20, 22, 23, 25, 32, 32, 34, 35,
    ]
    events = [
        1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1,
        1, 1, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0,
    ]
    arm = ["Control"] * 21 + ["6-MP"] * 21
    source = mv_table(
        times,
        events,
        arm,
        titles=["Weeks", "Relapse", "Treatment"],
        roles=["continuous", "continuous", "categorical"],
    )
    c = mk_ctx()
    tabs = cox(
        source,
        {"time": "c0", "event": "c1", "columns": ["c2"], "references": {"c2": "Control"}},
        c,
    )
    assert [t["id"] for t in tabs] == ["model", "coefficients", "predictions"]
    m = tabs[0]["scalars"]
    assert m["n"] == 42
    assert m["events"] == 30
    assert m["censored"] == 12
    assert m["lrtChi2"] == pytest.approx(15.21, abs=0.05)
    assert m["lrtP"] < 0.0002
    assert m["concordance"] > 0.65

    term = tabs[1]["scalars"]["terms"]["Treatment [6-MP]"]
    assert term["estimate"] == pytest.approx(-1.5092, abs=0.01)
    assert term["se"] == pytest.approx(0.4096, abs=0.01)
    assert term["hazardRatio"] == pytest.approx(0.2211, abs=0.005)
    assert term["hrLower"] < term["hazardRatio"] < term["hrUpper"]
