from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import os, time

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    p = b.new_page(
        viewport={"width": 1360, "height": 820},
        permissions=["clipboard-read", "clipboard-write"],
    )
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.set_default_timeout(10000)
    p.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())
    g = p.get_by_role("grid")
    v = p.get_by_label("Cell value", exact=True)
    expect(v).to_have_value("0")

    def button(s):
        return p.get_by_role("button", name=s, exact=True)

    def key(s):
        p.keyboard.press(s)

    button("New table").click()
    button("Grouped").click()
    p.get_by_label("Rows", exact=True).fill("16777216")
    p.get_by_label("Groups", exact=True).fill("2048")
    p.get_by_label("Replicates", exact=True).fill("512")
    button("Create table").click()
    expect(p.get_by_role("heading", name="Table 4")).to_be_visible()
    key("Control+End")
    p.wait_for_timeout(200)
    print(g.get_attribute("aria-label"))
    assert p.locator(".entry span").evaluate("(el) => el.scrollWidth <= el.clientWidth")
    p.keyboard.type("77.07", delay=35)
    key("Enter")
    expect(v).to_have_value("77.07")
    key("Control+Home")
    expect(v).to_have_value("")
    key("Control+End")
    expect(v).to_have_value("77.07")
    key("Control+e")
    expect(p.get_by_text("Excluded", exact=True)).to_be_visible()
    key("Control+z")
    expect(p.get_by_text("Excluded", exact=True)).to_have_count(0)
    print("Large sparse navigation, end cell, exclusion and undo passed")
    button("Cell viability").click()
    expect(v).to_have_value("98")
    p.evaluate(
        """navigator.clipboard.writeText(Array.from({length:25000},(_,i)=>[i+10,0,i+12,i+13].join('\\t')).join('\\r\\n'))"""
    )
    a = time.monotonic()
    key("Control+v")
    expect(v).to_have_value("10")
    print("100k cells paste until grid response", time.monotonic() - a)
    key("Control+End")
    expect(v).to_have_value("25012")
    print("100k cells last cell verified")
    expect(p.get_by_text("Saved locally")).to_be_visible()
    p.reload()
    button("Cell viability").click()
    key("Control+End")
    expect(v).to_have_value("25012")
    print("100k recovery last cell verified")
    print("errors", errors)
