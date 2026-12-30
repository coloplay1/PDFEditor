"""The tools that work on one document: it is dragged onto the box of the tool, from wherever it is seen"""
import base64
import re

import pytest
from PIL import Image

from tests.test_crop import boxes
from tests.test_speech import App, browser_test
from tests.until import pull, pull_tab


@browser_test
@pytest.mark.parametrize("tool, box, word", [("crop-resize", "crop", "裁切"), ("scan", "scan", "修正"), ("ocr", "ocr", "辨識"), ("split", "split", "拆分")])
def test_a_document_is_pulled_onto_the_tool(tmp_path, tool, box, word):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [boxes(tmp_path / f"{name}.pdf", (57, 80, 40, 30)) for name in ("one", "two", "three")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        zone = f"#{box}-dropzone"
        active = loc(".doc-tab.active:not(.split-half)")
        ui.click('#tool-rail-list [data-open-drawer="' + tool + '"]')
        pull_tab(ui, "one", zone)
        expect(active).to_contain_text("one.pdf")
        expect(loc(zone)).to_be_visible()
        # The page that is shown is the one that is cropped already.
        pull(ui, loc("#reader-scroll .preview-canvas-wrap").first, zone)
        expect(loc(".toast", has_text=f"目前就是在{word}「one.pdf」")).to_be_visible()
        # From the home page, where the document need not be open
        loc(".doc-tab", has_text="two.pdf").locator(".tab-close").click()
        ui.click("#tab-home")
        pull(ui, loc(".home-recent-row", has_text="two.pdf").locator(".work-file"), zone)
        expect(active).to_contain_text("two.pdf")
        expect(loc(f"#drawer-{tool}")).to_be_visible()
        assert len(app.server.app_state.tabs) == 3
        # Files of the computer, one or several, and pictures. Each opens, and the tool stays.
        Image.new("RGB", (600, 400), (200, 40, 40)).save(tmp_path / "photo.jpg")
        drop = """([zone, files]) => {
            const data = new DataTransfer(), to = document.querySelector(zone);
            for (const [name, type, text] of files) data.items.add(new File([Uint8Array.from(atob(text), (c) => c.charCodeAt(0))], name, {type}));
            for (const kind of ["dragover", "drop"]) to.dispatchEvent(new DragEvent(kind, {dataTransfer: data, bubbles: true, cancelable: true}));
        }"""
        part = lambda path, kind="application/pdf": [path.name, kind, base64.b64encode(path.read_bytes()).decode()]
        ui.evaluate(drop, [zone, [part(boxes(tmp_path / "four.pdf", (20, 20, 20, 20)))]])
        expect(active).to_contain_text("four.pdf")
        expect(loc(f"#drawer-{tool}")).to_be_visible()
        expect(loc(".is-over")).to_have_count(0)
        ui.evaluate(drop, [zone, [part(tmp_path / "photo.jpg", "image/jpeg")]])
        expect(active).to_contain_text("photo.pdf")
        expect(loc(f"#drawer-{tool}")).to_be_visible()
        expect(loc("#preview-banner")).to_be_hidden()
        ui.evaluate(drop, [zone, [part(boxes(tmp_path / f"{name}.pdf", (20, 20, 20, 20))) for name in ("five", "six")]])
        expect(active).to_contain_text("five.pdf")
        expect(loc(".doc-tab", has_text="six.pdf")).to_be_visible()
        expect(loc(f"#drawer-{tool}")).to_be_visible()
        assert not app.server.app_state.merge_queue.items

        # In a split either side can be taken.
        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
        pull(ui, loc(".split-half-right"), zone, at=(0.3, 0.5))
        expect(right.locator(f"#drawer-{tool}")).to_be_visible()
        expect(loc(".split-half-right")).to_have_class(re.compile("is-focused"))
        # The panel of the right side takes a file as well. It opens beside the split, with the tool.
        right.locator(zone).evaluate("""(to, [name, type, text]) => {
            const view = to.ownerDocument.defaultView, data = new view.DataTransfer();
            data.items.add(new view.File([view.Uint8Array.from(atob(text), (c) => c.charCodeAt(0))], name, {type}));
            for (const kind of ["dragover", "drop"]) to.dispatchEvent(new view.DragEvent(kind, {dataTransfer: data, bubbles: true, cancelable: true}));
        }""", part(boxes(tmp_path / "seven.pdf", (20, 20, 20, 20))))
        expect(active).to_contain_text("seven.pdf")
        expect(loc(f"#drawer-{tool}")).to_be_visible()
