"""Toolbar, table editing, drawing on graphs, P values and the steps from data to layout."""

from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

SHOTS = os.getenv("SHOTS")

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(viewport={"width": 1366, "height": 800})
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(8000)
    page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())

    def shot(name: str) -> None:
        if SHOTS:
            page.wait_for_timeout(250)
            page.screenshot(path=f"{SHOTS}/{name}.png")

    ribbon = page.get_by_role("toolbar")
    flow = page.get_by_role("navigation", name="Steps from data to slide")
    toast = page.locator(".toast")

    def press(label: str) -> None:
        ribbon.get_by_role("button", name=label, exact=True).click()

    def cell(row: int, col: int) -> str:
        """Moves to a cell and reads it."""
        grid = page.get_by_role("grid")
        grid.focus()
        page.keyboard.press("Control+Home")
        for _ in range(row):
            page.keyboard.press("ArrowDown")
        for _ in range(col):
            page.keyboard.press("ArrowRight")
        page.wait_for_timeout(60)
        return page.get_by_label("Cell value").input_value()

    if page.get_by_role("button", name="Skip").count():
        page.get_by_role("button", name="Skip").click()
    page.get_by_role("button", name="Cell viability", exact=True).first.click()
    shot("table")

    def fits() -> None:
        """Every tool stays reachable without scrolling, down to the smallest window."""
        for width in (1920, 1440, 1366, 1280, 1200, 1100, 1000, 910):
            page.set_viewport_size({"width": width, "height": 800})
            page.wait_for_timeout(60)
            over = ribbon.evaluate("r => r.scrollWidth - r.clientWidth")
            assert over <= 0, f"{page.locator('.currentSheet').inner_text()}: {over} px over at {width}"
        page.set_viewport_size({"width": 1366, "height": 800})

    fits()
    # Rows, data sets and undo.
    assert cell(1, 0) == "97"
    press("Insert row above")
    assert cell(1, 0) == "" and cell(2, 0) == "97"
    cell(1, 0)
    press("Delete selected rows")
    assert cell(1, 0) == "97"
    cell(0, 1)
    press("Insert data set")
    assert cell(0, 1) == "" and cell(0, 2) == "92"
    cell(0, 1)
    press("Delete selected data sets")
    assert cell(0, 1) == "92"

    # Find and replace.
    page.get_by_role("grid").focus()
    page.keyboard.press("Control+f")
    page.get_by_label("Find in table").fill("98")
    expect(page.locator(".findBar output")).to_have_text("1 of 2")
    page.get_by_label("Replace with").fill("99.5")
    page.get_by_role("button", name="Replace all").click()
    expect(toast).to_have_text("Replaced 2 values.")
    page.get_by_role("button", name="Close find").click()
    assert cell(0, 0) == "99.5"
    page.keyboard.press("Control+z")

    # Right-click offers the same tools.
    page.get_by_role("grid").click(button="right", position={"x": 200, "y": 150})
    menu = page.get_by_role("menu")
    expect(menu.get_by_role("menuitem", name="Insert row above")).to_be_enabled()
    shot("cell-menu")
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()

    # The strip leads from data to results.
    flow.get_by_role("button", name="Next step: Analyze").click()
    form = page.get_by_role("dialog", name="Analyze data table")
    form.get_by_role("button", name="One-way ANOVA").click()
    shot("analyze")
    form.get_by_role("button", name="Run analysis").click()
    expect(page.locator(".badge")).to_contain_text("Up to date", timeout=30000)
    shot("result")
    fits()

    # Then to a graph with its P values.
    flow.get_by_role("button", name="Next step: Make a graph").click()
    svg = page.locator("svg.graphSvg")
    expect(svg).to_be_visible()
    press("Add P values")
    expect(page.locator('text[data-object-kind="bracket"]')).to_have_count(6)
    press("Show P values as numbers")
    expect(svg).to_contain_text("P < 0.0001")
    shot("graph")

    # Every graph type of this table draws something.
    for name in ["Bars", "Box and whiskers", "Violin", "Before and after", "Bubbles", "Heat map", "Points"]:
        press("Graph type")
        if name == "Bars":
            shot("types")
        page.get_by_role("group", name="Graph types").get_by_role("button", name=name, exact=True).click()
        expect(ribbon.get_by_role("button", name="Graph type")).to_contain_text(name)
        assert svg.locator("rect,path,circle,line").count() > 8, name
        shot("type-" + name.replace(" ", "-").lower())
    press("Color scheme")
    shot("colors")
    page.get_by_role("button", name="Color-blind safe").click()
    expect(page.get_by_label("Symbol color")).to_have_value("#0072b2")

    # Drawing: drag an arrow, write text, move it, delete it.
    box = svg.bounding_box()
    assert box
    at = lambda x, y: (box["x"] + x * box["width"], box["y"] + y * box["height"])
    press("Arrow")
    page.mouse.move(*at(0.3, 0.3))
    page.mouse.down()
    page.mouse.move(*at(0.45, 0.5), steps=5)
    page.mouse.up()
    bar = page.get_by_role("group", name="Arrow format")
    expect(bar).to_be_visible()
    press("Text")
    page.mouse.click(*at(0.55, 0.3))
    field = page.get_by_label("Drawing text")
    expect(field).to_be_focused()
    field.fill("Toxic dose")
    field.press("Enter")
    expect(svg).to_contain_text("Toxic dose")
    label = svg.locator("text", has_text="Toxic dose")
    before = label.bounding_box()
    page.mouse.move(before["x"] + 8, before["y"] + 8)
    page.mouse.down()
    page.mouse.move(before["x"] + 68, before["y"] + 38, steps=4)
    page.mouse.up()
    page.wait_for_timeout(300)
    after = svg.locator("text", has_text="Toxic dose").bounding_box()
    assert abs(after["x"] - before["x"] - 60) < 3 and abs(after["y"] - before["y"] - 30) < 3, (before, after)
    shot("drawing")
    page.keyboard.press("Delete")
    expect(svg).not_to_contain_text("Toxic dose")
    for kind in ["Line", "Rectangle", "Ellipse", "Bracket"]:
        press(kind)
        page.mouse.move(*at(0.6, 0.4))
        page.mouse.down()
        page.mouse.move(*at(0.8, 0.6), steps=3)
        page.mouse.up()
        expect(page.get_by_role("group", name=kind + " format")).to_be_visible()
        page.wait_for_timeout(150)
    shot("shapes")
    fits()

    # On to a page.
    flow.get_by_role("button", name="Next step: Arrange a page").click()
    expect(page.get_by_role("button", name="Panel A")).to_be_visible()
    shot("layout")
    flow.get_by_role("button", name="Data", exact=True).click()
    expect(page.get_by_role("grid")).to_be_visible()

    # Functions.
    press("Plot a function")
    dialog = page.get_by_role("dialog", name="Plot a function")
    dialog.get_by_label("y =").fill("a*x")
    dialog.get_by_role("button", name="Draw").click()
    expect(dialog.get_by_role("alert")).to_be_visible()
    dialog.get_by_label("y =").fill("sin(x)")
    dialog.get_by_role("button", name="Draw").click()
    expect(dialog).to_be_hidden()
    expect(svg).to_contain_text("sin(x)")
    shot("function")
    fits()

    # Interpolation reads X from a standard curve.
    page.get_by_role("button", name="Dose response", exact=True).first.click()
    cell(10, 1)
    page.keyboard.type("50")
    page.keyboard.press("Enter")
    press("Interpolate unknowns")
    form = page.get_by_role("dialog", name="Analyze data table")
    form.get_by_label("Equation").select_option(label="Four-parameter logistic (4PL)") if form.get_by_label("Equation").locator(
        "option", has_text="Four-parameter logistic (4PL)"
    ).count() else form.get_by_label("Equation").select_option("fourPL")
    shot("interpolate")
    form.get_by_role("button", name="Run analysis").click()
    expect(page.locator(".badge")).to_contain_text("Up to date", timeout=30000)
    expect(page.locator(".resultBody")).to_contain_text("Read from the curve")
    shot("interpolated")

    # Sheets have their own menu.
    page.locator('aside [data-sheet]', has_text="Time course").first.click(button="right")
    expect(page.get_by_role("menuitem", name="Rename…")).to_be_visible()
    shot("sheet-menu")
    page.get_by_role("menuitem", name="Delete…").click()
    expect(page.get_by_role("dialog", name="Delete table?")).to_be_visible()
    page.get_by_role("button", name="Cancel").click()

    assert not errors, errors
    browser.close()
print("toolbar and tools ok")
