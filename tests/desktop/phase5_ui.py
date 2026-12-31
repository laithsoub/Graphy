"""First-run tours, linked Info sheets and multipage layouts."""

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

    click("Start tour")
    expect(page.get_by_text("Choose a table", exact=True)).to_be_visible()
    page.keyboard.press("ArrowRight")
    expect(page.get_by_text("Follow the steps")).to_be_visible()
    click("Back")
    for _ in range(5):
        click("Next")
    click("Finish")
    page.reload()
    expect(page.get_by_role("button", name="Guided tours")).to_be_visible()
    expect(page.get_by_text("Welcome to Graphy")).to_have_count(0)
    page.keyboard.press("F1")
    page.set_viewport_size({"width": 910, "height": 590})
    click("Enter and analyze data")
    for _ in range(3):
        expect(page.locator("#tourFocus")).to_be_visible()
        click("Next")
    expect(page.locator("#tourFocus")).to_be_visible()
    click("Open Analyze")
    expect(page.locator(".analyzeForm")).to_be_visible()
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 1340, "height": 812})
    click("Cell viability")
    click("Guided tours")
    click("Make your first graph")
    click("Next")
    click("Create graph")
    expect(page.locator(".graphSvg")).to_be_visible()
    click("Guided tours")
    click("Format and share a graph")
    for _ in range(4):
        click("Next")
    click("Finish")
    page.get_by_role("button", name="New Info sheet", exact=True).click()
    click("Guided tours")
    click("Record experiment details")
    for _ in range(2):
        expect(page.locator("#tourFocus")).to_be_visible()
        click("Next")
    click("Finish")
    page.get_by_label("Experiment notes").fill("Day 4")
    page.get_by_label("Key", exact=True).fill("Batch")
    page.get_by_label("Value", exact=True).fill("42 & 43")
    click("Add constant")
    expect(page.get_by_label("Batch", exact=True)).to_have_value("42 & 43")
    click("New Layout")
    click("Guided tours")
    click("Arrange a figure")
    page.keyboard.press("Escape")
    page.locator(".layoutControls").get_by_text("Graph of Cell viability").click()
    expect(page.get_by_label("Panel A", exact=True)).to_be_visible()
    page.get_by_label("Linked Info sheet").select_option(label="Info sheet 1")
    page.get_by_label("Caption").fill("Batch {{Batch}}")
    page.get_by_label("Caption").blur()
    expect(page.get_by_role("button", name="SVG", exact=True)).to_be_enabled()
    with page.expect_download() as save:
        click("SVG")
    svg = save.value.path().read_text()
    assert "Batch 42 &amp; 43" in svg and "clip0" in svg
    ET.fromstring(svg)
    click("+ Page")
    page.locator(".layoutControls").get_by_text("Graph of Cell viability").click()
    expect(page.get_by_label("Panel B", exact=True)).to_be_visible()
    click("Previous page")
    with page.expect_download() as save:
        click("Save project")
    raw = save.value.path().read_bytes()
    doc = json.loads(raw)
    assert doc["fileVersion"] == 4
    page.locator("input[type=file]").set_input_files(
        dict(name="copy.graphy", mimeType="application/json", buffer=raw)
    )
    click("Layout 1")
    expect(page.get_by_label("Caption")).to_have_value("Batch {{Batch}}")
    click("Next page")
    expect(page.get_by_label("Panel B", exact=True)).to_be_visible()
    click("Info sheet 1")
    expect(page.get_by_label("Experiment notes")).to_have_value("Day 4")
    assert not errors, errors
    print("Graphy onboarding, connected layout, XML export and reopen passed")
    browser.close()
