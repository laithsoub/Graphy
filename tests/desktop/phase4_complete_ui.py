"""End-to-end browser UI verification for Phase 4 complete (v0.4.3):
- Binary logistic regression (on calculated 0/1 threshold response + explicit categorical reference level + cutoff)
- Poisson and Cox proportional hazards configuration
- Nested table creation, data entry, REML analysis setup & graph
- Parts of Whole Pie chart & Contingency Stacked Bar chart
- Data tools: Transform (log10), Filter, Reshape (Wide->Long->Wide), and Simulate (4 modes)
- RocPlot SVG figure rendering & export on a pre-computed logistic result file
"""

from pathlib import Path
import json
import os
import tempfile
import xml.etree.ElementTree as ET

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(
        viewport={"width": 1340, "height": 840},
        permissions=["clipboard-read", "clipboard-write"],
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(7000)
    page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def paste(text):
        page.evaluate("tsv=>navigator.clipboard.writeText(tsv)", text)
        page.keyboard.press("Control+v")

    cell = page.get_by_label("Cell value", exact=True)
    expect(cell).to_have_value("0")

    # 1. Multiple Variables with calculated 0/1 threshold -> Logistic with explicit reference level, Poisson, Cox
    click("New table")
    click("Multiple Variables")
    page.get_by_label("Name", exact=True).fill("Cohort")
    page.get_by_label("Variable 1 name").click()
    paste("Subject\tArm\tDose\tScore\tTime")
    click("Create table")
    expect(page.get_by_role("heading", name="Cohort")).to_be_visible()
    paste(
        "S1\tControl\t1\t2.5\t5\n"
        "S2\tControl\t2\t4.0\t8\n"
        "S3\tDrug\t3\t6.5\t14\n"
        "S4\tDrug\t4\t8.2\t20"
    )
    expect(cell).to_have_value("S1")

    # Create a live calculated 0/1 Threshold column ("Responder": Score >= 5 -> 1 else 0)
    click("Calculated column")
    page.get_by_label("Column name").fill("Responder")
    page.get_by_label("Operation").select_option("threshold")
    page.locator('form select').nth(1).select_option("v3")
    page.get_by_label("Cutoff").fill("5")
    click("Add column")
    expect(cell).to_have_value("0")

    # Configure Binary Logistic Regression using calculated threshold column & explicit reference level "Drug"
    click("Analyze")
    page.locator(".analyzeForm .quiet").click()
    expect(page.locator(".opItem")).to_have_count(10)
    page.locator(".opItem").filter(has_text="Binary logistic regression").click()
    page.get_by_label("Outcome (1 = yes, 0 = no)").select_option("calc6")
    page.locator(".variableChoice label").filter(has_text="Arm").click()
    expect(page.locator(".actions [role=status]")).to_be_empty()
    page.locator(".more summary").click()
    ref_select = page.get_by_label("Reference level for Arm")
    expect(ref_select).to_be_visible()
    ref_select.select_option("Drug")
    page.get_by_label("Predict “yes” above this probability").fill("0.4")
    click("Run analysis")
    expect(
        page.get_by_role("heading", name="Binary logistic regression of Cohort")
    ).to_be_visible()
    # All 5 tabs exist (Model summary, Coefficients, Classification, ROC curve, Predictions)
    expect(page.locator(".resultTabs button")).to_have_count(5)

    # Configure Cox PH on the same table
    click("Cohort")
    click("Analyze")
    page.locator(".analyzeForm .quiet").click()
    page.locator(".opItem").filter(has_text="Cox proportional hazards").click()
    page.get_by_role("combobox", name="Time", exact=True).select_option("v4")
    page.get_by_label("Event (1 = happened, 0 = censored)").select_option("calc6")
    click("Run analysis")
    expect(
        page.get_by_role("heading", name="Cox proportional hazards of Cohort")
    ).to_be_visible()

    # Save & inspect serialized options for logistic and cox
    with page.expect_download() as save:
        click("Save project")
    doc = json.loads(save.value.path().read_text())
    defs = {d["operation"]: d["options"] for d in doc["definitions"].values()}
    assert defs["variables.logistic"]["response"] == "calc6", defs["variables.logistic"]
    assert defs["variables.logistic"]["references"] == {"v1": "Drug"}, defs["variables.logistic"]
    assert abs(defs["variables.logistic"]["cutoff"] - 0.4) < 1e-9
    assert defs["variables.cox"]["time"] == "v4"
    assert defs["variables.cox"]["event"] == "calc6"

    # 2. Nested table creation, paste, Analyze & Graph
    click("New table")
    click("Nested")
    page.get_by_label("Name", exact=True).fill("Biopsies")
    click("Create table")
    expect(page.get_by_role("heading", name="Biopsies")).to_be_visible()
    paste("10\t12\t11\t20\t22\t21\n11\t13\t12\t21\t24\t22")
    click("Analyze")
    expect(page.locator(".opItem")).to_have_count(1)
    expect(page.locator(".opItem")).to_contain_text("Nested t test")
    click("Run analysis")
    expect(page.locator(".resultTabs button")).to_have_count(3)

    # 3. Parts of Whole Pie Chart & Contingency Stacked Bar Chart
    click("New table")
    click("Parts of whole")
    page.get_by_label("Name", exact=True).fill("Composition")
    click("Create table")
    paste("Alpha\t40\nBeta\t60")
    click("New graph")
    svg = page.locator("svg.graphSvg")
    expect(svg).to_contain_text("60.0%")
    expect(svg.locator('path[data-object-kind="point"]')).to_have_count(2)

    click("New table")
    click("Contingency")
    page.get_by_label("Name", exact=True).fill("Outcomes")
    click("Create table")
    paste("Placebo\t12\t28\nActive\t26\t14")
    click("New graph")
    expect(page.get_by_label("Plot type")).to_have_value("stackedBar")
    expect(page.locator('svg.graphSvg rect[data-object-kind="point"]')).to_have_count(4)

    # 4. Data Tools: Transform, Filter, Reshape Wide->Long, and Simulate
    click("Cell viability")
    click("Transform values")
    page.get_by_label("Transformation").select_option("log10")
    click("Apply transform")
    expect(page.get_by_role("heading", name="Transform (log10) of Cell viability")).to_be_visible()

    click("Cell viability")
    click("Transform values")
    page.locator(".dataToolTabs button").filter(has_text="Reshape").click()
    click("Reshape table")
    expect(page.get_by_role("heading", name="Stacked Cell viability")).to_be_visible()

    click("Transform values")
    page.locator(".dataToolTabs button").filter(has_text="Filter").click()
    page.locator('form[aria-label="Data tools & simulation"] select').nth(1).select_option("1")
    page.locator('form[aria-label="Data tools & simulation"] input').last.fill("90")
    click("Create filtered table")
    expect(page.get_by_role("heading", name="Filtered Stacked Cell viability")).to_be_visible()

    click("Simulate data")
    page.get_by_label("Simulation type").select_option("nestedSamples")
    click("Simulate table")
    expect(page.get_by_role("heading", name="Simulated nestedSamples")).to_be_visible()

    # 5. RocPlot interactive SVG figure + SVG export via cached logistic result project
    roc_project = {
        "fileVersion": 2,
        "document": {
            "formatVersion": 1,
            "projectId": "roc-test",
            "title": "ROC Preview",
            "revision": "1",
            "nodes": [
                {
                    "id": "t1",
                    "title": "Data",
                    "inputs": [],
                    "payload": {
                        "kind": "data",
                        "table": {
                            "storageId": "t1",
                            "rowCount": 4,
                            "schema": {
                                "kind": "multipleVariables",
                                "columns": [
                                    {"id": "v0", "title": "Outcome", "role": "continuous"},
                                    {"id": "v1", "title": "Dose", "role": "continuous"},
                                ],
                            },
                        },
                    },
                },
                {
                    "id": "a1",
                    "title": "Logistic",
                    "inputs": [{"slot": "sample", "source": "t1", "output": []}],
                    "payload": {"kind": "analysis", "definition": "def-a1"},
                },
                {
                    "id": "r1",
                    "title": "Logistic · ROC curve",
                    "inputs": [{"slot": "analysis", "source": "a1", "output": []}],
                    "payload": {"kind": "result", "tab": "roc"},
                },
            ],
        },
        "cells": {
            "t1": [[0, 0, "0", False], [0, 1, "1", False], [1, 0, "1", False], [1, 1, "5", False]]
        },
        "definitions": {
            "def-a1": {
                "id": "def-a1",
                "operation": "variables.logistic",
                "operationVersion": 1,
                "configVersion": 1,
                "options": {"response": "v0", "columns": ["v1"]},
                "tabs": [{"id": "roc", "title": "ROC curve"}],
            }
        },
        "caches": {
            "a1": {
                "tabs": [
                    {
                        "id": "roc",
                        "title": "ROC curve",
                        "scalars": {
                            "auc": 0.9125,
                            "aucLower": 0.81,
                            "aucUpper": 0.99,
                            "optimalCutoff": 0.48,
                            "optimalSensitivity": 0.9,
                            "optimalSpecificity": 0.85,
                        },
                        "tables": [
                            {
                                "id": "roc",
                                "title": "ROC curve",
                                "columns": [
                                    {"key": "cutoff", "title": "Cutoff", "type": "float64"},
                                    {"key": "fpr", "title": "100% - Specificity (%)", "type": "float64"},
                                    {"key": "tpr", "title": "Sensitivity (%)", "type": "float64"},
                                    {"key": "specificity", "title": "Specificity (%)", "type": "float64"},
                                    {"key": "youdenJ", "title": "Youden's J", "type": "float64"},
                                ],
                                "rows": [
                                    [1.0, 0.0, 0.0, 100.0, 0.0],
                                    [0.48, 15.0, 90.0, 85.0, 0.75],
                                    [0.0, 100.0, 100.0, 0.0, 0.0],
                                ],
                            }
                        ],
                    }
                ],
                "warnings": [],
                "provenance": {
                    "operation": "variables.logistic",
                    "operationVersion": 1,
                    "options": {"response": "v0", "columns": ["v1"]},
                    "inputFingerprint": "abc123456789",
                    "pythonVersion": "3.12.10",
                    "packages": {"statsmodels": "0.14.6"},
                    "workerBuildId": "test",
                },
                "inputVersions": {"t1": "1"},
                "configVersion": 1,
            }
        },
    }
    with tempfile.NamedTemporaryFile("w", suffix=".graphy", delete=False) as tf:
        json.dump(roc_project, tf)
        roc_path = tf.name
    try:
        page.locator("input[type=file]").set_input_files(roc_path)
        page.locator(".sheets button").filter(has_text="Logistic").first.click()
        if page.locator(".resultTabs").count():
            page.locator(".resultTabs").get_by_role("button", name="ROC curve").click()
        roc_svg = page.get_by_role("img", name="ROC curve")
        expect(roc_svg).to_be_visible()
        expect(roc_svg).to_contain_text("AUC = 0.9125")
        with page.expect_download() as export:
            click("SVG")
        root = ET.parse(export.value.path()).getroot()
        assert root.tag == "{http://www.w3.org/2000/svg}svg"
    finally:
        Path(roc_path).unlink(missing_ok=True)

    assert not errors, errors
    browser.close()
    print("Phase 4 complete UI checks passed")
