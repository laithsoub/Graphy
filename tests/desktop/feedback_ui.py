"""Exercise the visible toolbar and the offline feedback workflow."""

import base64
import json
import os
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(
        viewport={"width": 1340, "height": 812},
        permissions=["clipboard-read", "clipboard-write"],
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    page.set_default_timeout(6000)
    page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())
    ribbon = page.get_by_role("toolbar")

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def capture():
        click("Capture")
        expect(image).to_be_visible(timeout=12000)
        assert image.evaluate("""img=>{
          const c=document.createElement('canvas')
          c.width=img.naturalWidth;c.height=img.naturalHeight
          const ctx=c.getContext('2d')
          ctx.drawImage(img,0,0)
          const data=ctx.getImageData(0,0,c.width,c.height).data
          let dark=0
          for(let i=0;i<data.length;i+=4) if(data[i]<120 && data[i+3])dark++
          return dark>100
        }""")

    image = page.get_by_alt_text("Feedback screenshot")
    expect(ribbon).to_be_visible()
    if page.get_by_role("button", name="Skip", exact=True).count():
        click("Skip")
    page.get_by_role("menubar").get_by_text("Edit", exact=True).click()
    page.get_by_role("menuitem", name="Select row", exact=True).click()
    expect(page.locator(".foot")).to_contain_text("10 selected")
    click("Nonlinear regression")
    expect(page.locator(".opItem[aria-pressed=true]")).to_contain_text(
        "Nonlinear regression"
    )
    click("Feedback")
    expect(page.get_by_label("Window or sheet")).to_have_value("Analyze data table")
    capture()
    click("Close feedback")
    expect(page.get_by_role("dialog", name="Analyze data table")).to_be_visible()
    click("Cancel")
    click("Feedback")
    click_area = page.get_by_label("Capture area")
    expect(click_area).to_have_value("0")
    message = "The first column looks clipped — μM"
    page.get_by_label("Feedback text").fill(message)
    capture()
    original = image.get_attribute("src")
    rect = image.bounding_box()
    page.mouse.move(rect["x"] + 6, rect["y"] + 6)
    page.mouse.down()
    page.mouse.move(rect["x"] + 80, rect["y"] + 45)
    page.mouse.up()
    expect(page.get_by_role("button", name="Undo redaction")).to_be_visible()
    masked = image.get_attribute("src")
    assert masked != original
    assert image.evaluate("""img=>{
        const c=document.createElement('canvas'),ctx=c.getContext('2d')
        ctx.drawImage(img,0,0,img.width,img.height)
        return ctx.getImageData(20,20,1,1).data.join(',')==='16,24,32,255'
    }""")
    click("Save feedback")
    expect(page.locator(".feedbackWindow [role=status]")).to_contain_text(
        "Saved on this computer."
    )
    click("Close feedback")
    page.reload()
    click("Feedback")
    page.get_by_label("Saved feedback").select_option(index=1)
    expect(page.get_by_label("Feedback text")).to_have_value(message)
    with page.expect_download() as download:
        click("Export ZIP")
    with ZipFile(download.value.path()) as f:
        assert sorted(f.namelist()) == ["feedback.txt", "report.json", "screenshot.png"]
        meta = json.loads(f.read("report.json"))
        assert (
            meta["area"] == "Data table"
            and meta["message"] == message
            and "image" not in meta
        )
        assert message in f.read("feedback.txt").decode()
        assert f.read("screenshot.png") == base64.b64decode(masked.split(",")[1])
    click("Delete")
    click("New graph")
    page.set_viewport_size({"width": 910, "height": 590})
    expect(page.locator(".graphSvg")).to_be_visible()
    page.wait_for_function(
        "() => {const a=document.querySelector('.graphStage');return a.scrollWidth<=a.clientWidth+1&&a.scrollHeight<=a.clientHeight+1}"
    )
    assert ribbon.evaluate("r=>r.scrollWidth<=r.clientWidth")
    click("Format axes")
    expect(page.locator(".inspTabs button.active")).to_have_text("Axes")
    page.get_by_label("Graph font size", exact=True).select_option("14")
    expect(page.get_by_label("Graph font size", exact=True)).to_have_value("14")
    click("Undo")
    expect(page.get_by_label("Graph font size", exact=True)).to_have_value("11")
    click("Feedback")
    expect(page.get_by_label("Saved feedback").locator("option")).to_have_count(1)
    for area in ["Figure", "Graph inspector", "Graphy window"]:
        click_area.select_option(label=area)
        capture()
        expect(page.get_by_label("Window or sheet")).to_have_value(area)
        click("Remove")
    click("Close feedback")
    assert not errors, errors
    browser.close()
    print(
        "Toolbar, graph fit, dialog capture, redaction, ZIP and feedback history passed"
    )
