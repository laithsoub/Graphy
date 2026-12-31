"""Calculated columns, live edits, chained rules, graph axes and project reload."""

from pathlib import Path
import json
import os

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
    click("Calculated column")
    page.get_by_label("Column name").fill("Rate")
    page.get_by_label("Numerator").select_option("v4")
    page.get_by_label("Denominator").select_option("v2")
    expect(page.locator(".formulaPreview")).to_contain_text("Distance ÷ Time")
    click("Add column")
    expect(cell).to_have_value("2")
    assert cell.evaluate("el=>el.readOnly")
    click("Calculated column")
    page.get_by_label("Column name").fill("Fast")
    page.get_by_label("Operation").select_option("threshold")
    page.get_by_label("Cutoff").fill("3")
    click("Add column")
    expect(cell).to_have_value("0")
    page.keyboard.press("ArrowDown")
    expect(cell).to_have_value("1")
    page.keyboard.press("ArrowLeft")
    expect(cell).to_have_value("3")
    click("Edit formula")
    click("Remove column")
    expect(page.locator(".toast")).to_contain_text("Another formula uses")
    page.get_by_label("Numerator").select_option("calc7")
    click("Apply formula")
    expect(page.locator(".toast")).to_contain_text("Circular reference")
    page.get_by_label("Numerator").select_option("v3")
    click("Apply formula")
    expect(cell).to_have_value("0.75")
    page.keyboard.press("Control+z")
    expect(cell).to_have_value("3")
    page.keyboard.press("Control+Home")
    for _ in range(2):
        page.keyboard.press("ArrowRight")
    expect(cell).to_have_value("3")
    paste("0")
    expect(cell).to_have_value("0")
    for _ in range(3):
        page.keyboard.press("ArrowRight")
    expect(cell).to_have_value("#DIV/0!")
    click("New graph")
    svg = page.locator("svg.graphSvg")
    page.get_by_label("Y variable").select_option("calc6")
    expect(svg.locator('[data-col="5"]')).to_have_count(3)
    with page.expect_download() as save:
        click("Save project")
    doc = json.loads(save.value.path().read_text())
    assert doc["fileVersion"] == 3
    table = next(n for n in doc["document"]["nodes"] if n["title"] == "Trials")
    assert all(c < 5 for r, c, value, ex in doc["cells"][table["id"]])
    page.locator("input[type=file]").set_input_files(
        dict(
            name="Trials.graphy",
            mimeType="application/json",
            buffer=save.value.path().read_bytes(),
        )
    )
    click("Trials")
    expect(page.get_by_role("heading", name="Trials")).to_be_visible()
    click("Analyze")
    expect(page.locator(".variableChoice label")).to_have_count(5)
    page.keyboard.press("Escape")
    assert not errors, errors
    browser.close()
    print("Calculated columns UI checks passed")
