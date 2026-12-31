"""The tools that work on one document: it is dragged onto the box of the tool, from wherever it is seen"""
import base64
import re

import pikepdf
import pytest
from PIL import Image

from tests.test_crop import boxes
from tests.test_speech import App, browser_test
from tests.until import at_rest, pull, pull_tab, until


@browser_test
@pytest.mark.parametrize("tool", ["crop-resize", "scan", "redact", "header-footer"])
def test_a_document_is_pulled_onto_the_tool(tmp_path, tool):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [boxes(tmp_path / f"{name}.pdf", (57, 80, 40, 30)) for name in ("one", "two", "three")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        zone = "#doc-dropzone"
        active = loc(".doc-tab.active:not(.split-half)")
        ui.click('#tool-rail-list [data-open-drawer="' + tool + '"]')
        pull_tab(ui, "one", zone)
        expect(active).to_contain_text("one.pdf")
        expect(loc(zone)).to_be_visible()
        # The page that is shown is the one that is cropped already.
        shown = "#thumb-list .thumb-item" if tool == "redact" else "#reader-scroll .preview-canvas-wrap"  # On the page an area is marked.
        if tool == "redact":
            ui.click("#btn-toggle-left")
        pull(ui, loc(shown).first, zone)
        expect(loc(".toast", has_text="已經在處理「one.pdf」")).to_be_visible()
        # From the home page, where the document need not be open
        ui.route("**/api/tabs/close", lambda route: (ui.wait_for_timeout(400), route.continue_()))
        loc(".doc-tab", has_text="two.pdf").locator(".tab-close").click()
        ui.click("#tab-home")  # Before the tab is closed. The home page stays.
        expect(loc(".doc-tab", has_text="two.pdf")).to_have_count(0)
        ui.unroute("**/api/tabs/close")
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


@browser_test
def test_every_tool_for_one_document_has_the_box(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    files = [boxes(tmp_path / f"{name}.pdf", (57, 80, 40, 30)) for name in ("one", "two")]
    words = {"annotate": "蓋章", "forms": "填寫", "redact": "塗黑", "ocr": "辨識", "split": "拆分", "crop-resize": "裁切", "watermark": "套用",
             "header-footer": "加頁碼", "compress": "壓縮", "mono": "轉灰階", "scan": "修正", "to-images": "轉成圖片", "security": "處理"}
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        box, active = loc("#doc-dropzone"), loc(".doc-tab.active")
        open_tool = lambda name: ui.evaluate("(name) => document.querySelector(`#tool-rail-list [data-open-drawer=\"${name}\"]`).click()", name)
        documents = ui.evaluate("[...document.querySelectorAll('.drawer-section')].map((e) => e.id.slice(7))")
        for name in documents:
            if name in ("create", "text-edit", "organize", "history", "settings"):
                continue
            open_tool(name)
            expect(loc(f"#drawer-{name}")).to_have_class(re.compile("active"))
            if name not in words:  # Merge, compare and batch have boxes of their own.
                assert name in ("merge", "compare", "batch")
                expect(box).to_be_hidden()
                continue
            expect(box).to_have_text(f"拖曳檔案、分頁或{'縮圖' if name == 'redact' else '頁面'}到此{words[name]}")
            other = "one" if "two.pdf" in active.inner_text() else "two"
            pull_tab(ui, other, "#doc-dropzone")
            expect(active).to_contain_text(f"{other}.pdf")
            expect(loc(f"#drawer-{name}")).to_be_visible()
            ui.click("#btn-drawer-back")


@browser_test
def test_areas_can_be_marked_right_after_another_document_is_taken(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [boxes(tmp_path / f"{name}.pdf", (57, 80, 40, 30)) for name in ("one", "two", "three")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        active = loc(".doc-tab.active:not(.split-half)")

        def mark(view, page):
            expect(page.locator("img")).to_have_attribute("data-loaded", "1")
            before = int(view.locator("#redact-draft-count").inner_text())
            box = at_rest(page)
            ui.mouse.move(box["x"] + 60, box["y"] + 90)
            ui.mouse.down()
            ui.mouse.move(box["x"] + 160, box["y"] + 150, steps=5)
            ui.mouse.up()
            expect(view.locator("#redact-draft-count")).to_have_text(str(before + 1))

        ui.click('#tool-rail-list [data-open-drawer="redact"]')
        pull_tab(ui, "one", "#doc-dropzone")
        expect(active).to_contain_text("one.pdf")
        mark(ui, loc("#reader-scroll .preview-canvas-wrap").first)
        loc(".doc-tab", has_text="two.pdf").click()  # The same when the tab is only clicked
        expect(active).to_contain_text("two.pdf")
        mark(ui, loc("#reader-scroll .preview-canvas-wrap").first)
        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        page = right.locator(".reader-page-item").first.locator(".preview-canvas-wrap")
        expect(page.locator("img")).to_have_attribute("data-loaded", "1")
        pull(ui, loc(".split-half-right"), "#doc-dropzone", at=(0.3, 0.5))
        expect(right.locator("#drawer-redact")).to_be_visible()
        mark(right, page)


@browser_test
@pytest.mark.parametrize("tool", ["highlight", "ink", "rect", "textbox", "redact"])
def test_what_is_being_drawn_stays_while_the_pages_are_set_anew(tmp_path, tool):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, boxes(tmp_path / "a.pdf", (57, 80, 40, 30))) as app:
        ui, loc = app.page, app.page.locator
        page = loc("#reader-scroll .preview-canvas-wrap").first
        if tool == "redact":
            ui.evaluate("""document.querySelector('#tool-rail-list [data-open-drawer="redact"]').click()""")
        else:
            ui.click(f'#edit-rail [data-canvas-tool="{tool}"]')
        at = at_rest(page)
        wide = lambda: ui.evaluate("document.querySelector('#reader-scroll .preview-canvas-wrap').offsetWidth")
        before = wide()
        ui.mouse.move(at["x"] + 60, at["y"] + 90)
        ui.mouse.down()
        ui.mouse.move(at["x"] + 100, at["y"] + 110, steps=3)
        ui.evaluate("document.querySelector('#btn-toggle-left').click()")  # The page gets less room a moment later.
        ui.wait_for_timeout(400)
        assert wide() == before
        ui.mouse.move(at["x"] + 190, at["y"] + 150, steps=3)
        ui.mouse.up()
        if tool == "textbox":
            expect(loc("#reader-scroll textarea")).to_be_focused()
            ui.wait_for_timeout(500)
            ui.keyboard.type("written")
            ui.keyboard.press("Control+Enter")
            ui.mouse.click(at["x"] + 200, at["y"] + 400)
        assert until(lambda: ui.evaluate("FoldPDFEditor.pending().total")) == 1
        # Then the page takes the size it should have.
        assert until(wide, lambda width: width < before) < before
        assert ui.evaluate("FoldPDFEditor.pending().total") == 1


@browser_test
def test_the_document_that_is_meant_is_saved_while_the_tabs_change(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    files = [boxes(tmp_path / f"{name}.pdf", (57, 80, 40, 30)) for name in ("one", "two", "three")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        tabs = {session.doc_name[:-4]: session for session in app.server.app_state.tabs.values()}
        tab = lambda name: loc(".doc-tab", has_text=f"{name}.pdf")
        ui.click("#btn-rotate-right")
        assert until(lambda: tabs["three"].dirty)
        ui.route("**/api/tabs/switch", lambda route: (ui.wait_for_timeout(700), route.continue_()))
        # Another tab is clicked, and before it comes up the changed one is closed with "save".
        tab("one").click()
        tab("three").locator(".tab-close").click()
        with ui.expect_download() as saved:
            ui.click("#btn-close-tab-save-and-close")
        assert saved.value.suggested_filename == "three.pdf"
        with pikepdf.open(saved.value.path()) as pdf:
            assert int(pdf.pages[0].obj.get("/Rotate", 0)) == 90
        expect(tab("three")).to_have_count(0)
        # Saved right after the click on a tab: the one that was clicked.
        ui.unroute("**/api/tabs/switch")
        tab("two").click()
        expect(loc(".doc-tab.active")).to_contain_text("two.pdf")
        ui.route("**/api/tabs/switch", lambda route: (ui.wait_for_timeout(700), route.continue_()))
        tab("one").click()
        with ui.expect_download() as saved:
            ui.keyboard.press("Control+s")
        assert saved.value.suggested_filename == "one.pdf"
