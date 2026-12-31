"""Phase 7 toolbar, parameter validation and results from Rust/Python projects."""

import os
import xml.etree.ElementTree as ET
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(viewport={"width": 910, "height": 590})
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    expect(page.get_by_role("grid")).to_be_visible()
    if page.get_by_role("button", name="Skip", exact=True).count():
        click("Skip")
    click("Cell viability")
    assert page.locator(".ribbon").evaluate("r=>r.scrollWidth<=r.clientWidth")
    click("Analyze")
    page.get_by_label("Find an analysis").fill("Frequency distribution")
    page.keyboard.press("Enter")
    page.get_by_label("Number of bins").fill("0")
    expect(page.get_by_role("button", name="Run analysis")).to_be_disabled()
    expect(page.locator(".actions [role=status]")).to_contain_text("from 1 to 500")
    page.get_by_label("Number of bins").fill("12")
    click("Run analysis")
    expect(
        page.get_by_role("heading", name="Frequency distribution of Cell viability")
    ).to_be_visible()
    click("Change settings")
    expect(page.get_by_label("Number of bins")).to_have_value("12")
    click("Cancel")
    click("Cell viability")
    click("Analyze")
    page.get_by_label("Find an analysis").fill("monte carlo")
    expect(page.locator(".opItem")).to_have_count(1)
    page.locator(".opItem").click()
    page.locator(".more summary").click()
    expect(page.get_by_label("Simulation runs")).to_have_value("1000")
    click("Cancel")
    click("Time course")
    click("Multiple t tests (one per row)")
    page.get_by_label("Test for each row").select_option("paired")
    page.get_by_label("Correct for testing many rows").select_option("holm")
    click("Run analysis")
    expect(
        page.get_by_role("heading", name="Multiple t tests (one per row) of Time course")
    ).to_be_visible()
    if directory := os.getenv("GRAPHY_TEST_EXPORT_DIR"):
        page.set_viewport_size({"width": 1340, "height": 815})
        for operation, title in [
            ("xy.calculus", "Moving mean"),
            ("column.frequency", "Frequency distribution"),
            ("column.qq", "Normal Q–Q plot"),
            ("column.agreement", "Bland–Altman plot"),
            ("variables.parallel", "Parallel analysis"),
            ("grouped.screen", "Volcano plot"),
        ]:
            page.locator("input[type=file]").set_input_files(
                Path(directory) / (operation + ".graphy")
            )
            page.locator("nav").get_by_text(operation, exact=True).click()
            image = page.get_by_role("img", name=title, exact=True)
            expect(image).to_be_visible()
            if operation == "xy.calculus":
                page.get_by_label("XY result").select_option("6")
                expect(image).to_contain_text("dY/dX")
                page.get_by_label("Plot sample").select_option("b")
            with page.expect_download() as downloaded:
                click("SVG")
            svg = downloaded.value.path().read_text()
            assert (
                ET.fromstring(svg).tag.endswith("svg")
                and "NaN" not in svg
                and "Infinity" not in svg
            )
    assert not errors, errors
    browser.close()
    print("Phase 7 UI passed")
