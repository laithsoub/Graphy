"""New table kinds, clipboard validation, Analyze and selectable censor ticks."""

from pathlib import Path
import os

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(
        viewport={"width": 1360, "height": 820},
        permissions=["clipboard-read", "clipboard-write"],
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(5000)
    page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def paste(tsv):
        page.evaluate("tsv => navigator.clipboard.writeText(tsv)", tsv)
        page.keyboard.press("Control+v")

    cell = page.get_by_label("Cell value", exact=True)
    expect(cell).to_have_value("0")
    for kind, operation, bad, message, valid in [
        (
            "Contingency",
            "Contingency analysis",
            "B\t1\t1.5",
            "whole count",
            "X\t6\t2\nY\t1\t4",
        ),
        ("Parts of whole", "Parts of whole", "B\t-1", "nonnegative", "A\t3\nB\t1"),
        (
            "Survival",
            "Kaplan–Meier survival",
            "1\t0\t2",
            "1 for an event",
            "1\t1\t0\n2\t0\t1\n3\t1\t1",
        ),
    ]:
        click("New table")
        click(kind)
        expect(page.locator("input[name=reps]")).to_have_count(0)
        page.get_by_label("Name", exact=True).fill(kind + " demo")
        click("Create table")
        expect(page.get_by_role("heading", name=kind + " demo")).to_be_visible()
        paste(bad)
        expect(page.get_by_text(message, exact=False)).to_be_visible()
        expect(cell).to_have_value("")
        paste(valid)
        expect(cell).to_have_value(valid.split("\t")[0])
        click("Analyze")
        if kind != "Parts of whole":
            page.locator(".analyzeForm .quiet").click()
        expect(page.locator(".opItem")).to_have_count({"Contingency":3,"Survival":2,"Parts of whole":1}[kind])
        expect(page.locator(".opItem[aria-pressed=true]")).to_contain_text(operation)
        click("Run analysis")
        expect(
            page.get_by_role("heading", name=operation + " of " + kind + " demo")
        ).to_be_visible()
    click("Survival demo")
    click("New graph")
    svg = page.locator("svg.graphSvg")
    expect(svg.locator('path[data-object-kind="series"]')).to_have_count(2)
    ticks = svg.locator('line[data-object-kind="point"]')
    expect(ticks).to_have_count(2)
    page.get_by_label("Show censor ticks").click()
    expect(ticks).to_have_count(0)
    page.get_by_label("Show censor ticks").click()
    expect(ticks).to_have_count(2)
    ticks.first.evaluate(
        "(el) => el.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}))"
    )
    expect(page.get_by_role("heading", name="Survival demo")).to_be_visible()
    expect(cell).to_have_value("0")
    assert not errors, errors
    browser.close()
    print("Phase 4 table, analysis and survival graph UI checks passed")
