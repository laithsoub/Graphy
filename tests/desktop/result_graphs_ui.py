"""Graphs of results, reference lines, a second Y axis and P values on grouped graphs."""

from __future__ import annotations

import os
import re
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
    ribbon = page.get_by_role("toolbar")
    svg = page.locator("svg.graphSvg")

    def shot(name: str) -> None:
        if SHOTS:
            page.wait_for_timeout(250)
            page.screenshot(path=f"{SHOTS}/{name}.png")

    def press(label: str) -> None:
        ribbon.get_by_role("button", name=label, exact=True).click()

    def table(name: str) -> None:
        page.locator("aside [data-sheet]", has_text=re.compile(f"^{name}$")).first.click()
        expect(page.get_by_role("grid")).to_be_visible()

    def analyze(source: str, method: str, tab: str | None = None, equation: str = "", picks: dict[str, str] | None = None) -> None:
        table(source)
        press("Analyze") if ribbon.get_by_role("button", name="Analyze", exact=True).count() else page.keyboard.press("Control+t")
        form = page.get_by_role("dialog", name="Analyze data table")
        form.get_by_label("Find an analysis").fill(method)
        form.locator(".opItem", has_text=method).first.click()
        if equation:
            form.get_by_label("Equation").select_option(equation)
        for label, choice in (picks or {}).items():
            form.locator("label", has_text=re.compile(f"^{label}(?! have)")).locator("select").select_option(label=choice)
        form.get_by_role("button", name="Run analysis").click()
        expect(form).to_be_hidden()
        expect(page.locator(".badge").first).to_contain_text("Up to date", timeout=30000)
        if tab:
            page.locator(".resultTabs").get_by_role("button", name=tab, exact=True).click()

    def figure(name: str) -> None:
        """The picture on the results page, then the same as a graph sheet."""
        picture = page.get_by_role("img", name=name, exact=True)
        expect(picture).to_be_visible()
        text = picture.inner_html()
        assert "NaN" not in text and "Infinity" not in text, name
        marks = picture.locator("circle,rect[fill-opacity],polygon").count()
        assert marks > 1, (name, marks)
        slug = name.lower().replace(" ", "-")
        shot("fig-" + slug)
        page.get_by_role("button", name="Make this a graph").click()
        expect(svg).to_be_visible()
        expect(svg).to_contain_text(name)
        assert svg.locator("circle,rect[fill-opacity],polygon").count() >= marks - 1, name
        shot("graph-" + slug)

    if page.get_by_role("button", name="Skip").count():
        page.get_by_role("button", name="Skip").click()

    analyze("Time course", "Multiple t tests")
    figure("Volcano plot")
    analyze("Cell viability", "One-way ANOVA", "Multiple comparisons")
    figure("Forest plot")
    analyze("Cell viability", "Frequency distribution")
    page.get_by_label("What to draw").select_option("percent")
    expect(page.get_by_role("img", name="Histogram")).to_contain_text("Percent of values")
    figure("Histogram")
    page.get_by_label("What to draw").select_option("cumulative")
    expect(svg).to_contain_text("Cumulative percent")
    analyze("Cell viability", "Normal Q")
    figure("Normal Q–Q plot")
    analyze("Dose response", "Nonlinear regression", "Residuals", "fourPL")
    figure("Residual plot")

    # A line of one's own, by button and by panel. Delete takes it away.
    press("Reference line")
    page.get_by_label("Value of the line").fill("5")
    page.get_by_label("Label of the line").fill("Upper limit")
    page.get_by_role("button", name="Add line").click()
    line = svg.locator("text", has_text="Upper limit")
    expect(line).to_be_visible()
    shot("guide")
    line.click()
    page.keyboard.press("Delete")
    expect(line).to_have_count(0)

    analyze("Cell viability", "ROC", "ROC curve", picks={"Controls": "Mid dose", "Patients": "High dose", "Patients have": "Lower values"})
    expect(page.get_by_role("img", name="ROC curve")).to_contain_text("AUC = ")
    figure("ROC curve")
    expect(svg).to_contain_text("AUC = ")

    # The same kind of graph from a table: groups on their side with 95% intervals.
    def graph_of(name: str) -> None:
        table(name)
        press("New graph")
        expect(svg).to_be_visible()

    def fits() -> None:
        for width in (1920, 1560, 1440, 1366, 1280, 1200, 1100, 1000, 910):
            page.set_viewport_size({"width": width, "height": 800})
            page.wait_for_timeout(60)
            over = ribbon.evaluate("r => r.scrollWidth - r.clientWidth")
            assert over <= 0, f"{page.locator('.currentSheet').inner_text()}: {over} px over at {width}"
        page.set_viewport_size({"width": 1366, "height": 800})

    fits()
    graph_of("Cell viability")
    press("Graph type")
    page.get_by_role("group", name="Graph types").get_by_role("button", name="Forest", exact=True).click()
    page.get_by_label("Error bar style").select_option("ci95")
    expect(svg.locator('text[data-object-kind="yAxis"]', has_text="Mid dose")).to_be_visible()
    shot("forest-table")
    fits()

    # Two data sets, two Y axes. The last one always stays on the left.
    graph_of("Time course")
    fits()
    press("Right Y axis")
    expect(svg.locator('text[data-object-kind="rightAxis"]').first).to_be_visible()
    page.get_by_label("Format data set", exact=True).select_option(index=1)
    expect(ribbon.get_by_role("button", name="Right Y axis")).to_be_disabled()
    shot("right-axis")
    page.get_by_label("Format data set", exact=True).select_option(index=0)
    press("Right Y axis")
    expect(svg.locator('[data-object-kind="rightAxis"]')).to_have_count(0)

    # Each row compares its own bars.
    press("Add P values")
    brackets = svg.locator('text[data-object-kind="bracket"]')
    expect(brackets.first).to_be_visible()
    shot("grouped-p")
    page.get_by_role("button", name="Undo", exact=True).first.click()
    expect(brackets).to_have_count(0)

    # Inhibitor concentrations come from the names of the data sets.
    page.locator("input[type=file]").first.set_input_files("examples/Graphy-Enzyme-Inhibition.graphy")
    table("Substrate and inhibitor")
    press("Analyze") if ribbon.get_by_role("button", name="Analyze", exact=True).count() else page.keyboard.press("Control+t")
    form = page.get_by_role("dialog", name="Analyze data table")
    form.get_by_label("Find an analysis").fill("Nonlinear regression")
    form.locator(".opItem", has_text="Nonlinear regression").first.click()
    form.get_by_label("Equation").select_option("competitiveInhibition")
    constants = [x for x in form.locator("input[type=number]").evaluate_all("e => e.map(i => i.value)") if x in ("0", "5", "10", "20")]
    assert constants == ["0", "5", "10", "20"], constants
    shot("inhibition")
    form.get_by_role("button", name="Run analysis").click()
    expect(page.locator(".badge").first).to_contain_text("Up to date", timeout=30000)
    expect(page.locator(".resTable").first).to_contain_text("Ki")
    page.locator("aside [data-sheet]", has_text="Inhibition curves").first.click()
    expect(svg.locator('path[data-object-kind="curve"]')).to_have_count(4)
    fits()
    shot("inhibition-graph")

    # A regression on named variables gives a forest plot of its coefficients.
    page.locator("input[type=file]").first.set_input_files("examples/Graphy-Calculated-Columns.graphy")
    analyze("Test rides", "Principal component")
    figure("Scree plot")
    page.locator("aside [data-sheet]", has_text="Principal component").first.click()
    page.locator(".resultTabs").get_by_role("button", name="Scores").click()
    figure("Score plot")
    expect(svg).to_contain_text("Speed (km/h)")

    assert not errors, errors
    browser.close()
print("result graphs ok")
