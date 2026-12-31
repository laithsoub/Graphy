"""Browser UI verification for Phase 3 vector graphs, Inspector, log/breaks, hooks, brackets, point-to-row navigation, and Settings modal."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

# Reuse live Python result builder from analysis_ui to verify DAG scalar hooks end-to-end
from analysis_ui import build_v2_project_with_live_python_result


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(
        viewport={"width": 1440, "height": 860},
        permissions=["clipboard-read", "clipboard-write"],
    )
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(6000)
    page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())

    # 1. Open Settings & Updates modal from sidebar and verify fields
    page.get_by_role("button", name="Settings & updates").click()
    dlg = page.get_by_role("dialog", name="Settings and updates")
    expect(dlg).to_be_visible()
    expect(dlg).to_contain_text("GitHub repository")
    expect(dlg.locator('input[type="password"]')).to_be_visible()
    expect(dlg.get_by_label("GitHub repository")).to_have_value("laithsoub/Graphy")
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()

    # 2. Switch to Column table "Cell viability" and create a Graph
    page.get_by_role("button", name="Cell viability", exact=True).click()
    page.get_by_role("button", name="New graph", exact=True).click()
    expect(page.get_by_role("heading", name="Graph of Cell viability")).to_be_visible()
    svg = page.locator("svg.graphSvg")
    expect(svg).to_be_visible()
    box = svg.bounding_box()
    assert box is not None and box["width"] > 400 and box["height"] > 250, f"Unexpected SVG box: {box}"

    # 3. Switch across all 5 plot types in Inspector
    plot_select = page.get_by_label("Plot type")
    for ptype in ["box", "violin", "scatter", "bubble", "bar"]:
        plot_select.select_option(ptype)
        expect(svg).to_be_visible()

    # Verify violin renders KDE polygons
    plot_select.select_option("violin")
    assert svg.locator("polygon").count() >= 4, "Expected KDE violin polygons for 4 groups"

    # 4. Axes tab: switch Y scale to log10 and add a Y-axis break (60..70)
    page.get_by_role("button", name="Axes", exact=True).click()
    page.get_by_label("Y Scale").select_option("log10")
    page.get_by_label("Y break start").fill("60")
    page.get_by_label("Y break end").fill("70")
    page.get_by_label("Add Y break").click()
    expect(page.locator(".breakChip")).to_contain_text("60")
    expect(page.locator(".breakChip")).to_contain_text("70")

    # 5. Stats tab: add a significance bracket and verify it renders in the SVG
    page.locator(".inspTabs").get_by_role("button", name="Results", exact=True).click()
    page.get_by_label("Bracket group A").select_option("0")
    page.get_by_label("Bracket group B").select_option("3")
    page.get_by_label("Bracket label").fill("****")
    page.get_by_label("Add significance bracket").click()
    expect(svg).to_contain_text("****")

    # 6. Point-to-row navigation: select a point, verify Jump button, and jump to exact cell!
    target_pt = svg.locator('[data-object-kind="point"][data-row="2"][data-col="1"]').first
    target_pt.click()
    jump_btn = page.locator("button.jumpBtn")
    expect(jump_btn).to_be_visible()
    expect(jump_btn).to_contain_text("Row 3, Col 2")
    jump_btn.click()
    expect(page.get_by_role("heading", name="Cell viability")).to_be_visible()
    expect(page.locator(".entry span")).to_have_text("B3")

    # 7. Also verify double-clicking a point navigates directly to the cell
    page.get_by_role("button", name="Graph of Cell viability").click()
    expect(svg).to_be_visible()
    target_pt2 = svg.locator('[data-object-kind="point"][data-row="1"][data-col="2"]').first
    target_pt2.dblclick()
    expect(page.get_by_role("heading", name="Cell viability")).to_be_visible()
    expect(page.locator(".entry span")).to_have_text("C2")

    # 8. XY table scatter + log10 X-axis warning test
    page.get_by_role("button", name="Dose response", exact=True).click()
    page.get_by_role("button", name="New graph", exact=True).click()
    expect(page.get_by_role("heading", name="Graph of Dose response")).to_be_visible()
    page.get_by_role("button", name="Axes", exact=True).click()
    page.get_by_label("X Scale").select_option("log10")
    expect(page.locator(".warnNote")).to_contain_text("omitted on log10 X axis")

    # 9. DAG scalar hook binding against a cached v2 Python result + stale invalidation
    v2_proj = build_v2_project_with_live_python_result()
    with tempfile.NamedTemporaryFile("w", suffix=".graphy", delete=False, encoding="utf-8") as tmp:
        json.dump(v2_proj, tmp)
        tmp_path = tmp.name

    try:
        page.locator("input[type=file]").set_input_files(tmp_path)
        expect(page.get_by_role("heading", name="Response")).to_be_visible()
        page.get_by_role("button", name="New graph", exact=True).click()
        expect(page.get_by_role("heading", name="Graph of Response")).to_be_visible()

        page.locator(".inspTabs").get_by_role("button", name="Results", exact=True).click()
        page.get_by_role("button", name="Add value").click()
        expect(page.locator('svg.graphSvg [data-object-kind="hook"]').first).to_be_visible()

        # Edit source table -> graph hook becomes stale visibly!
        page.get_by_role("button", name="Source: Response").click()
        page.keyboard.type("25", delay=25)
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Graph of Response").click()
        expect(page.locator("svg.graphSvg")).to_contain_text("updating")
    finally:
        os.unlink(tmp_path)

    assert not errors, f"Page errors: {errors}"
    print("Phase 3 GraphView, Inspector, Point-to-Row, DAG Hooks & Settings UI checks passed")
    browser.close()
