"""Opens a Prism project built here, runs from its settings, and exports it back to Prism XML."""

import io
import json
import os
import zipfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]


def prism_project():
    data = {
        "document.json": {"@class": "Document", "sheets": {"data": ["s"], "analyses": ["a"], "graphs": ["g"]}},
        "data/sheets/s/sheet.json": {
            "title": "Weights",
            "table": {"uid": "t", "format": "column", "dataFormat": "y_single", "replicatesCount": 1, "dataSets": ["d1", "d2"]},
        },
        "data/sets/d1.json": {"title": "Control", "format": "y_single"},
        "data/sets/d2.json": {"title": "Treated", "format": "y_single"},
        "analyses/a/sheet.json": {
            "title": "Welch test of Weights",
            "analysisClass": "T_TESTS_AND_NONPARAMETRIC",
            "inputSheets": [{"uid": "s"}],
            "inputDataSets": [{"uid": "d1"}, {"uid": "d2"}],
        },
        "analyses/a/parameters.json": {
            "content": {"experimentalDesign": "WELCH_T_TEST", "options": {"confidenceLevel": 95, "pValueTailType": "P_VALUE_TWO_TAILED"}}
        },
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, value in data.items():
            z.writestr(name, json.dumps(value))
        z.writestr("data/tables/t/data.csv", "4.1,6.3\n5.2,7.1\n4.8,6.6\n5.0,\n")
    return out.getvalue()


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROME_BIN"))
    page = browser.new_page(viewport=dict(width=1280, height=850))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("localStorage.setItem('graphy-guide-v1','seen')")
    page.goto((ROOT / "apps/desktop/web-dist/index.html").as_uri())
    page.keyboard.press("Escape")
    chooser = page.locator('input[type="file"]')
    chooser.set_input_files(files=[dict(name="Mice.prism", mimeType="application/zip", buffer=prism_project())])
    expect(page.get_by_text("See Import notes")).to_be_visible()
    nav = page.locator("aside nav")
    expect(nav.get_by_text("Weights", exact=True)).to_be_visible()
    expect(nav.get_by_text("Welch test of Weights").first).to_be_visible()

    # Files that cannot be opened say why and leave the project alone.
    for name, body, reason in (
        ("old.pzf", b"PCFF\x01", "old binary Prism file"),
        ("cut.prism", prism_project()[:200], "damaged"),
        ("none.prism", b"", "empty"),
    ):
        chooser.set_input_files(files=[dict(name=name, mimeType="application/octet-stream", buffer=body)])
        expect(page.get_by_text(reason)).to_be_visible()
        expect(nav.get_by_text("Weights", exact=True)).to_be_visible()

    page.locator('.ribbon button[aria-label="Export to a file…"]').click()
    dialog = page.get_by_role("dialog", name="Export data")
    dialog.get_by_label("What to export").select_option("all")
    with page.expect_download() as saved:
        dialog.get_by_role("button", name="Export", exact=True).click()
    path = Path(saved.value.path())
    assert saved.value.suggested_filename.endswith(".pzfx")
    assert "<Title>Control</Title>" in path.read_text("utf-8")
    chooser.set_input_files(files=[dict(name="Back.pzfx", mimeType="application/xml", buffer=path.read_bytes())])
    expect(nav.get_by_text("Welch test of Weights")).to_have_count(0)
    expect(nav.get_by_text("Weights", exact=True)).to_be_visible()
    assert not errors, errors
    browser.close()
    print("Prism file exchange UI passed")
