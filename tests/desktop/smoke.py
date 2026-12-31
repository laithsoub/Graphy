from playwright.sync_api import sync_playwright, expect
from pathlib import Path
import os
import json

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    p = b.new_page(
        viewport={"width": 1360, "height": 820},
        permissions=["clipboard-read", "clipboard-write"],
    )
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.set_default_timeout(3500)
    p.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())
    g = p.get_by_role("grid")
    v = p.get_by_label("Cell value", exact=True)
    expect(v).to_have_value("0")

    def button(s):
        return p.get_by_role("button", name=s, exact=True)

    def key(s):
        p.keyboard.press(s)

    key("ArrowRight")
    expect(v).to_have_value("3.2")
    key("Control+e")
    expect(p.get_by_text("Excluded", exact=True)).to_be_visible()
    key("Control+z")
    expect(p.get_by_text("Excluded", exact=True)).to_have_count(0)
    key("Control+y")
    expect(p.get_by_text("Excluded", exact=True)).to_be_visible()
    key("Control+e")
    p.keyboard.type("65.49", delay=40)
    key("Enter")
    expect(v).to_have_value("4.6")
    key("ArrowUp")
    expect(v).to_have_value("65.49")
    key("Shift+ArrowRight")
    key("Control+c")
    p.wait_for_timeout(200)
    print("copied", p.evaluate("navigator.clipboard.readText()"))
    assert p.evaluate("navigator.clipboard.readText()") == "65.49\t4.1"
    p.evaluate("navigator.clipboard.writeText('7\\t8\\r\\n9\\t10')")
    key("Control+v")
    expect(v).to_have_value("7")
    key("ArrowDown")
    expect(v).to_have_value("10")
    p.evaluate("navigator.clipboard.writeText('3\\tgarbage')")
    key("Control+v")
    expect(p.get_by_text("Expected a finite number", exact=False)).to_be_visible()
    expect(v).to_have_value("10")
    button("New table").click()
    button("Grouped").click()
    p.get_by_label("Name", exact=True).fill("My group")
    button("Create table").click()
    expect(p.get_by_role("heading", name="My group")).to_be_visible()
    p.keyboard.type("Dose 1", delay=40)
    key("Tab")
    p.keyboard.type("21.1", delay=40)
    key("ArrowLeft")
    key("Enter")
    key("Control+Home")
    expect(v).to_have_value("Dose 1")
    key("ArrowRight")
    expect(v).to_have_value("21.1")
    p.get_by_role("menuitem", name="Insert", exact=True).click()
    p.get_by_role("menuitem", name="Add 20 rows at the end").click()
    expect(p.get_by_text("52 rows")).to_be_visible()
    key("Control+End")
    expect(p.get_by_text("J52")).to_be_visible()
    p.keyboard.type("123", delay=35)
    key("Enter")
    expect(v).to_have_value("123")
    with p.expect_download() as save:
        button("Save project").click()
    saved = save.value
    fname = saved.path()
    doc = json.loads(fname.read_text())
    assert len(doc["document"]["nodes"]) == 4
    print(doc["cells"]["t1"])
    expect(p.get_by_text("Saved locally")).to_be_visible()
    p.reload()
    button("My group").click()
    expect(v).to_have_value("Dose 1")
    button("New project").click()
    button("Create project").click()
    expect(p.get_by_text("No data tables")).to_be_visible()
    p.locator("input[type=file]").set_input_files(str(fname))
    button("My group").click()
    expect(v).to_have_value("Dose 1")
    p.set_viewport_size({"width": 960, "height": 605})
    button("New table").click()
    print(errors)
    assert not errors
    print("all UI checks passed")
