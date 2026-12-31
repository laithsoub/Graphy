"""Case table creation, selection, interactive graph axes and optional live worker demo."""

from pathlib import Path
import json
import os
import xml.etree.ElementTree as ET

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(
        viewport={"width": 1340, "height": 812},
        permissions=["clipboard-read", "clipboard-write"],
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(5000)
    page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def paste(text):
        page.evaluate("tsv=>navigator.clipboard.writeText(tsv)", text)
        page.keyboard.press("Control+v")

    cell = page.get_by_label("Cell value", exact=True)
    expect(cell).to_have_value("0")
    click("New table")
    click("Multiple Variables")
    page.get_by_label("Name", exact=True).fill("Trials")
    page.get_by_label("Variable 1 name").click()
    paste("Case ID\tGroup\tTime\tSpeed\tDistance")
    expect(page.get_by_label("Variable 5 name")).to_have_value("Distance")
    click("Add variable")
    click("Remove variable 6")
    click("Create table")
    expect(page.get_by_role("heading", name="Trials")).to_be_visible()
    paste("X\tA\t3\tbad")
    expect(page.get_by_text("Expected a finite number", exact=False)).to_be_visible()
    expect(cell).to_have_value("")
    paste("R1\tA\t3\t2\t6\nR2\tB\t4\t3\t12\nR3\tA\t2\t5\t10\nR4\tB\t1\t6\t6")
    expect(cell).to_have_value("R1")
    click("Analyze")
    page.locator(".analyzeForm .quiet").click()
    expect(page.locator(".opItem")).to_have_count(10)
    page.get_by_role("combobox", name="Method", exact=True).select_option("spearman")
    expect(page.locator(".variableChoice label")).to_have_count(3)
    page.locator(".opItem").filter(has_text="Multiple linear regression").click()
    page.get_by_label("Outcome (Y)").select_option("v4")
    page.locator(".variableChoice label").filter(has_text="Group").click()
    click("Run analysis")
    expect(
        page.get_by_role("heading", name="Multiple linear regression of Trials")
    ).to_be_visible()
    click("Trials")
    click("New graph")
    svg = page.locator("svg.graphSvg")
    expect(svg.locator('[data-object-kind="point"]')).to_have_count(4)
    page.get_by_label("Y variable").select_option("v4")
    expect(svg).to_contain_text("Distance")
    expect(svg.locator('[data-col="4"]')).to_have_count(4)
    with page.expect_download() as save:
        click("Save project")
    doc = json.loads(save.value.path().read_text())
    opts = list(doc["definitions"].values())[-1]["options"]
    assert opts == dict(response="v4", columns=["v1", "v2", "v3"]), opts
    assert list(doc["graphDefinitions"].values())[-1]["variableAxes"] == ["v2", "v4"]
    svg.locator('[data-col="4"]').first.evaluate(
        "(el)=>el.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}))"
    )
    expect(cell).to_have_value("6")
    if os.getenv("GRAPHY_VARIABLE_DEMO"):
        page.locator("input[type=file]").set_input_files(
            os.environ["GRAPHY_VARIABLE_DEMO"]
        )
        expect(page.get_by_role("heading", name="Endurance tests")).to_be_visible()
        for title, plot in [
            ("Explained variance", "Scree plot"),
            ("Loadings", "Loading plot"),
            ("Scores", "Score and loading biplot"),
        ]:
            page.locator(".sheets button").filter(
                has_text="Components · " + title
            ).click()
            expect(page.get_by_role("img", name=plot)).to_be_visible()
            with page.expect_download() as export:
                click("SVG")
            root = ET.parse(export.value.path()).getroot()
            assert root.tag == "{http://www.w3.org/2000/svg}svg"
        page.locator(".sheets button").filter(
            has_text="Relationships · Correlations"
        ).click()
        expect(page.locator(".resTable td[style]")).to_have_count(9)
        page.locator(".sheets button").filter(
            has_text="Runtime model · Coefficients"
        ).click()
        expect(page.locator(".resTable")).to_contain_text("Design [B]")
    assert not errors, errors
    browser.close()
    print("Multiple Variables UI checks passed")
