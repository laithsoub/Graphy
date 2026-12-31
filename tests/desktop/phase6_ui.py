"""Phase 6 UI E2E tests: Summary subcolumns, Green-Grid chaining, Family Navigator, Duplicate Family, Quick-Stats, Sort, and Open as Template."""

from pathlib import Path
import json
import os

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(
        viewport={"width": 1360, "height": 860},
        permissions=["clipboard-read", "clipboard-write"],
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(7000)
    page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    # Dismiss welcome tour if present
    if page.get_by_role("button", name="Skip", exact=True).count() > 0:
        click("Skip")

    # 1. Create Grouped Mean, +Error, -Error table and verify subcolumn role & asymmetrical graph
    click("New table")
    dlg = page.get_by_role("dialog", name="New data table")
    dlg.get_by_label("Name").fill("Asym Summary")
    dlg.get_by_role("button", name="Grouped", exact=True).click()
    dlg.get_by_label("Subcolumns").select_option("meanUpperLower")
    dlg.get_by_role("button", name="Create table", exact=True).click()
    expect(page.get_by_text("Mean, +Err, -Err")).to_be_visible()

    # Move across subcolumns and check subcolumn-role indicator
    grid = page.get_by_role("grid")
    grid.click()
    page.keyboard.press("Control+Home")
    page.keyboard.press("ArrowRight")
    expect(page.get_by_test_id("subcolumn-role")).to_contain_text("Mean")
    page.keyboard.press("ArrowRight")
    expect(page.get_by_test_id("subcolumn-role")).to_contain_text("+Err")
    page.keyboard.press("ArrowRight")
    expect(page.get_by_test_id("subcolumn-role")).to_contain_text("-Err")

    # Enter row 1 via cell input: Ctrl / 10 / 4 / 1
    page.keyboard.press("Control+Home")
    cell_in = page.get_by_label("Cell value")
    for val in ["Ctrl", "10", "4", "1"]:
        cell_in.fill(val)
        cell_in.press("Enter")
        page.keyboard.press("ArrowUp")
        page.keyboard.press("ArrowRight")

    # Create graph on asymmetrical summary table and confirm SVG renders cleanly
    click("New graph")
    expect(page.locator(".graphSvg")).to_be_visible()

    # 2. Live Green-Grid Group A chaining: TransformConcentrations -> RowStatistics (meanSdN)
    click("Dose response")
    click("Transform values")
    tools_dlg = page.get_by_role("dialog", name="Data tools & simulation")
    tools_dlg.get_by_role("button", name="Process", exact=True).click()
    tools_dlg.get_by_label("Processing operation").select_option("transformConcentrations")
    tools_dlg.get_by_label("Input unit").select_option("uM")
    tools_dlg.get_by_label("Output unit").select_option("log10M")
    tools_dlg.locator("input[placeholder]").last.fill("Log10 Dose")
    tools_dlg.get_by_role("button", name="Create table", exact=True).click()

    expect(page.get_by_test_id("green-grid-banner")).to_contain_text("Calculated")
    expect(page.get_by_label("Cell value")).to_have_attribute("readonly", "")
    expect(page.get_by_role("grid")).to_have_attribute("data-derived", "true")

    # Chain Row Statistics (meanSdN) directly on the Green-Grid table!
    click("Transform values")
    tools_dlg = page.get_by_role("dialog", name="Data tools & simulation")
    tools_dlg.get_by_role("button", name="Process", exact=True).click()
    tools_dlg.get_by_label("Processing operation").select_option("rowStatistics")
    tools_dlg.get_by_label("Row statistic metric").select_option("meanSdN")
    tools_dlg.locator("input[placeholder]").last.fill("Dose Summary")
    tools_dlg.get_by_role("button", name="Create table", exact=True).click()

    expect(page.get_by_test_id("green-grid-banner")).to_contain_text("Row stats (meanSdN)")
    # Navigate to row 1 col 2 (Compound A Mean) and verify value = mean(3.2, 4.1, 3.8) = 3.7
    page.get_by_role("grid").click()
    page.keyboard.press("Control+Home")
    page.keyboard.press("ArrowRight")
    expect(page.get_by_test_id("subcolumn-role")).to_contain_text("Mean")
    expect(page.get_by_label("Cell value")).not_to_have_value("")
    assert abs(float(page.get_by_label("Cell value").input_value()) - 3.7) < 1e-9

    # Jump to raw source table, edit cell B1 (3.2 -> 33.2), and verify LIVE cascade to Dose Summary!
    click("Dose response")
    page.get_by_role("grid").click()
    page.keyboard.press("Control+Home")
    page.keyboard.press("ArrowRight")
    page.get_by_label("Cell value").fill("33.2")
    page.get_by_label("Cell value").press("Enter")

    click("Dose Summary")
    page.get_by_role("grid").click()
    page.keyboard.press("Control+Home")
    page.keyboard.press("ArrowRight")
    # Mean(33.2, 4.1, 3.8) = 41.1 / 3 = 13.7!
    expect(page.get_by_label("Cell value")).to_have_value(
        page.get_by_label("Cell value").input_value()
    )
    assert abs(float(page.get_by_label("Cell value").input_value()) - 13.7) < 1e-9

    # 3. Family Navigator view + One-click Duplicate Family
    click("Families")
    fam_nav = page.get_by_test_id("family-navigator")
    expect(fam_nav).to_be_visible()
    expect(fam_nav.get_by_role("button", name="Log10 Dose")).to_be_visible()
    expect(fam_nav.get_by_role("button", name="Dose Summary")).to_be_visible()

    fam_nav.get_by_role("button", name="Duplicate family Dose response").click()
    # Cloned raw table is active and empty!
    expect(page.get_by_role("heading", level=1)).to_contain_text("Dose response (copy)")
    expect(page.get_by_label("Cell value")).to_have_value("")

    # Switch back to Sections view
    click("Sections")

    # 4. Selection Quick-Stats & Sort ↑ / ↓ on Cell viability
    click("Cell viability")
    page.get_by_role("grid").click()
    page.keyboard.press("Control+Home")
    # Extend selection down 3 rows (Control column: 98, 97, 99, 96 -> N=4, Mean=97.5)
    for _ in range(3):
        page.keyboard.press("Shift+ArrowDown")
    expect(page.get_by_test_id("quick-stats")).to_contain_text("N=4")
    expect(page.get_by_test_id("quick-stats")).to_contain_text("Mean 97.5")

    # Sort ascending on col 0 -> row 1 becomes 96
    page.keyboard.press("Control+Home")
    click("Sort smallest first")
    expect(page.get_by_label("Cell value")).to_have_value("96")

    # Sort descending on col 0 -> row 1 becomes 99
    click("Sort largest first")
    expect(page.get_by_label("Cell value")).to_have_value("99")

    # Undo restores 96
    click("Undo")
    expect(page.get_by_label("Cell value")).to_have_value("96")

    # 5. Save project and Open as template… via File menu
    with page.expect_download() as save_dl:
        click("Save project")
    saved_bytes = save_dl.value.path().read_bytes()
    saved_doc = json.loads(saved_bytes)
    assert saved_doc["fileVersion"] == 4

    page.get_by_role("menuitem", name="File").click()
    with page.expect_file_chooser() as fc_info:
        page.get_by_role("menuitem", name="Open as template…").click()
    fc_info.value.set_files(
        dict(name="assay_template.graphy", mimeType="application/json", buffer=saved_bytes)
    )
    expect(page.get_by_role("status")).to_contain_text("template")
    # Raw Dose response table should be cleared while keeping Dose Summary sheet in the project!
    click("Dose response")
    expect(page.get_by_label("Cell value")).to_have_value("")
    expect(page.get_by_role("button", name="Dose Summary").first).to_be_visible()

    assert not errors, errors
    print("Phase 6 UI E2E suite passed (summary subcolumns, Green-Grid chaining, Family Navigator, Duplicate Family, Quick-Stats, Sort, Template open)")
    browser.close()
