"""Exercise the equation catalog, persisted constraints, linked fit and residual export."""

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
    click("Nonlinear regression")
    picker = page.get_by_role("combobox", name="Equation", exact=True)
    expect(picker.locator("optgroup option")).to_have_count(48)
    picker.select_option("fivePL")
    page.get_by_label("X values are").select_option("log")
    expect(page.locator(".fitEquation")).to_contain_text("LogEC50")
    picker.select_option("associationZero")
    expect(page.locator(".fitEquation")).to_contain_text("Plateau")
    page.locator(".fitSettings summary").click()
    page.get_by_label("K initial").fill("0.12")
    page.get_by_label("K lower").fill("-1")
    expect(page.get_by_role("button", name="Run analysis")).to_be_disabled()
    page.get_by_label("K lower").fill("0.01")
    rate = page.get_by_role("checkbox", name="Share K", exact=True)
    plateau = page.get_by_role("checkbox", name="Share Plateau", exact=True)
    rate.check()
    plateau.check()
    page.get_by_label("Plateau fixed").fill("100")
    expect(plateau).not_to_be_checked()
    expect(plateau).to_be_disabled()
    expect(page.get_by_label("Plateau initial")).to_be_disabled()
    page.locator(".more summary").click()
    page.get_by_role("combobox", name="Replicates", exact=True).select_option("means")
    method = page.get_by_role("combobox", name="Fitting method", exact=True)
    expect(method).to_have_value("leastSquares")
    expect(page.locator(".fitNote")).to_have_count(0)
    method.select_option("robust")
    expect(page.locator(".fitNote")).to_contain_text("no standard errors")
    assert page.locator(".analyzeForm").evaluate("r=>r.scrollWidth<=r.clientWidth")
    click("Run analysis")
    click("Change settings")
    page.locator(".more summary").click()
    expect(picker).to_have_value("associationZero")
    expect(rate).to_be_checked()
    expect(plateau).to_be_disabled()
    expect(method).to_have_value("robust")
    page.locator(".fitSettings summary").click()
    expect(page.get_by_label("Plateau fixed")).to_have_value("100")
    expect(page.get_by_label("K initial")).to_have_value("0.12")
    expect(page.get_by_role("combobox", name="Replicates", exact=True)).to_have_value(
        "means"
    )
    picker.select_option("onePhaseDecay")
    expect(rate).not_to_be_checked()
    expect(page.get_by_label("K initial")).to_have_value("")
    click("Cancel")
    click("Dose response")
    click("Analyze")
    page.locator(".opItem").filter(has_text="Compare models").click()
    page.get_by_label("What to compare").select_option("sharedVsIndividual")
    page.get_by_role("combobox", name="Equation", exact=True).select_option("oneSiteTotal")
    shared = page.get_by_role("combobox", name="Shared parameter", exact=True)
    expect(shared).to_have_value("Kd")
    expect(shared.locator("option")).to_have_text(["Bmax", "Kd", "NS"])
    click("Cancel")
    page.set_viewport_size({"width": 1340, "height": 820})
    directory = os.getenv("GRAPHY_TEST_EXPORT_DIR")
    project = (
        Path(directory) / "phase8.graphy"
        if directory
        else Path("examples/Misra1a.graphy")
    )
    page.locator("input[type=file]").set_input_files(project)
    page.locator("aside nav").get_by_text("Association curve", exact=True).click()
    curve = page.locator('path[data-object-kind="curve"]').first
    expect(curve).to_be_visible()
    assert curve.get_attribute("d").count("L") == 149
    page.locator("aside nav").get_by_text("Association", exact=True).click()
    page.locator(".resultTabs").get_by_role("button", name="Residuals").click()
    plot = page.get_by_role("img", name="Residual plot")
    expect(plot.locator("circle")).to_have_count(14)
    page.get_by_label("Residual horizontal axis").select_option("4")
    expect(plot).to_contain_text("Fitted Y")
    with page.expect_download() as downloaded:
        click("SVG")
    svg = downloaded.value.path().read_text()
    assert (
        ET.fromstring(svg).tag.endswith("svg")
        and "Fitted Y" in svg
        and "NaN" not in svg
    )
    assert not errors, errors
    browser.close()
    print("Phase 8 UI passed")
