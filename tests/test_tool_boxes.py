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
            expect(box).to_have_text("拖曳圖片到此當作浮水印，或拖曳文件到此套用" if name == "watermark" else f"拖曳檔案、分頁或{'縮圖' if name == 'redact' else '頁面'}到此{words[name]}")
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


DROP = """([zone, files, kinds]) => {
    const data = new DataTransfer(), to = document.querySelector(zone), at = to.getBoundingClientRect();
    for (const [name, type, text] of files) data.items.add(new File([Uint8Array.from(atob(text), (c) => c.charCodeAt(0))], name, {type}));
    for (const kind of kinds || ["dragover", "drop"]) to.dispatchEvent(new DragEvent(kind, {dataTransfer: data, bubbles: true, cancelable: true,
        clientX: at.left + at.width / 2, clientY: at.top + at.height / 2}));
}"""


def part(path, kind="application/pdf"):
    return [path.name, kind, base64.b64encode(path.read_bytes()).decode()]


@browser_test
def test_a_picture_dropped_on_the_watermark_panel_is_the_watermark(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    for name in ("logo.png", "other.jpg"):
        Image.new("RGB", (300, 200), (200, 40, 40)).save(tmp_path / name)
    logo, other = part(tmp_path / "logo.png", "image/png"), part(tmp_path / "other.jpg", "image/jpeg")
    files = [boxes(tmp_path / f"{name}.pdf", (57, 80, 40, 30)) for name in ("one", "two")]
    zone, mark = "#doc-dropzone", "#reader-scroll .wm-live-item img"
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        tabs = app.server.app_state.tabs
        label = loc("#wm-image-label")
        ui.click('#tool-rail-list [data-open-drawer="watermark"]')
        loc("#wm-text").fill("DRAFT")
        # Before it is let go, the box says that it is meant, and the page does not.
        ui.evaluate(DROP, [zone, [logo], ["dragover"]])
        expect(loc(zone)).to_have_class(re.compile("is-over"))
        expect(loc("#center-stage")).not_to_have_class(re.compile("drag-active"))
        ui.evaluate(DROP, [zone, [logo], ["drop"]])
        expect(label).to_have_text("logo.png")
        expect(loc('input[name="wm-type"][value="image"]')).to_be_checked()
        expect(loc("#wm-image-fields")).to_be_visible()
        expect(loc(mark).first).to_be_visible()
        expect(loc(".is-over")).to_have_count(0)
        # Anywhere on the panel, in place of the one before. Not several, and not every kind.
        ui.evaluate(DROP, ["#btn-pick-wm-image", [other]])
        expect(label).to_have_text("other.jpg")
        ui.evaluate(DROP, [zone, [logo, other]])
        expect(loc(".toast", has_text="一次只能使用一張圖片")).to_be_visible()
        ui.evaluate(DROP, [zone, [["moving.gif", "image/gif", logo[2]]]])
        expect(loc(".toast", has_text="只支援 PNG、JPG 與 WebP")).to_be_visible()
        expect(label).to_have_text("other.jpg")
        assert len(tabs) == 2 and not any(session.dirty for session in tabs.values())
        ui.click("#btn-run-watermark")
        assert until(lambda: [session.dirty for session in tabs.values()] == [False, True])

        # With words on the page already, both stay.
        ui.click("#btn-wm-cancel")
        ui.click('#tool-rail-list [data-open-drawer="watermark"]')
        loc("#wm-text").fill("DRAFT")
        ui.click("#btn-run-watermark")
        expect(loc("#btn-wm-undo")).to_be_enabled()
        ui.evaluate(DROP, [zone, [logo]])
        expect(loc("#wm-combine")).to_be_checked()
        expect(loc(mark).first).to_be_visible()

        # A document is still what the tool works on, and another tool still opens a picture.
        three = part(boxes(tmp_path / "three.pdf", (20, 20, 20, 20)))
        ui.evaluate(DROP, [zone, [three]])
        expect(loc(".doc-tab.active")).to_contain_text("three.pdf")
        expect(loc("#drawer-watermark")).to_be_visible()
        ui.click("#btn-drawer-back")
        ui.click('#tool-rail-list [data-open-drawer="scan"]')
        ui.evaluate(DROP, [zone, [other]])
        expect(loc(".doc-tab.active")).to_contain_text("other.pdf")

        # The panel of the document on the right
        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        expect(right.locator(".reader-page-item img").first).to_have_attribute("data-loaded", "1")  # It is open now.
        loc(".split-half-right").click()
        ui.evaluate("""document.querySelector('#tool-rail-list [data-open-drawer="watermark"]').click()""")
        expect(right.locator(zone)).to_be_visible()
        count = len(tabs)
        frame = loc("#split-pane-frame").bounding_box()
        box = at_rest(right.locator(zone))
        at = [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2]
        assert frame["x"] < at[0] < frame["x"] + frame["width"]
        ui.evaluate("""([[name, type, text], x, y]) => {
            const data = new DataTransfer();
            data.items.add(new File([Uint8Array.from(atob(text), (c) => c.charCodeAt(0))], name, {type}));
            const send = (to, kind, at) => to.dispatchEvent(new DragEvent(kind, {dataTransfer: data, bubbles: true, cancelable: true, clientX: at[0], clientY: at[1]}));
            send(document.querySelector("#reader-scroll"), "dragover", [200, 300]);  // Both halves are ready to take a file.
            if (!document.body.classList.contains("is-split-dragging")) throw new Error("not ready");
            const cover = document.querySelector("#split-drop-right");
            send(cover, "dragover", [x, y]);
            if (document.body.classList.contains("is-split-dragging")) throw new Error("the panel is covered");
            send(cover, "drop", [x, y]);
        }""", [logo, *at])
        expect(right.locator("#wm-image-label")).to_have_text("logo.png")
        expect(right.locator(".wm-live-item img").first).to_be_visible()
        assert len(tabs) == count


@browser_test
def test_the_watermark_picture_waits_for_the_first_document(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    Image.new("RGB", (300, 200), (200, 40, 40)).save(tmp_path / "logo.png")
    one, two = (part(boxes(tmp_path / f"{name}.pdf", (57, 80, 40, 30))) for name in ("one", "two"))
    with sync_playwright() as pw, App(pw) as app:
        ui, loc = app.page, app.page.locator
        ui.click('#tool-rail-list [data-open-drawer="watermark"]')
        ui.evaluate(DROP, ["#doc-dropzone", [part(tmp_path / "logo.png", "image/png")]])
        expect(loc("#wm-image-label")).to_have_text("logo.png")
        ui.evaluate(DROP, ["#doc-dropzone", [one]])
        expect(loc(".doc-tab.active")).to_contain_text("one.pdf")
        expect(loc("#wm-image-label")).to_have_text("logo.png")
        expect(loc("#reader-scroll .wm-live-item img").first).to_be_visible()
        ui.evaluate(DROP, ["#doc-dropzone", [two]])
        expect(loc(".doc-tab.active")).to_contain_text("two.pdf")
        expect(loc("#wm-image-label")).to_have_text("尚未選擇圖片")  # Every document begins anew, as before.


@browser_test
def test_what_a_tool_says_belongs_to_its_document(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [boxes(tmp_path / f"{name}.pdf", (57, 80, 40, 30)) for name in ("one", "two")]
    three, four = (part(boxes(tmp_path / f"{name}.pdf", (20, 20, 20, 20))) for name in ("three", "four"))
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        active, told = loc(".doc-tab.active"), loc("#mono-result-box")
        tab = lambda name: loc(".doc-tab", has_text=f"{name}.pdf")
        open_tool = lambda name: ui.evaluate("(name) => document.querySelector(`#tool-rail-list [data-open-drawer=\"${name}\"]`).click()", name)

        def convert(button="#btn-run-mono", box=told):
            ui.click(button)
            expect(box).to_be_visible(timeout=30000)

        open_tool("mono")
        convert()
        expect(told).to_contain_text("目前預覽：灰階")
        # Another document is opened while the tool stays: nothing is said about that one.
        ui.evaluate(DROP, ["#doc-dropzone", [three]])
        expect(active).to_contain_text("three.pdf")
        expect(loc("#drawer-mono")).to_be_visible()
        expect(told).to_be_hidden()
        convert()
        ui.click("#btn-undo")  # Nor after the step is undone.
        expect(told).to_be_hidden()
        convert()
        # Closed, and then the last one
        tab("three").locator(".tab-close").click()
        ui.click("#btn-close-tab-confirm")
        expect(tab("three")).to_have_count(0)
        expect(told).to_be_hidden()

        # The same for compression and the correction of scans.
        for tool, button, box in (("compress", "#btn-run-compress", "#cmp-result-box"), ("scan", "#btn-run-scan", "#scan-result-box")):
            tab("one").click()
            expect(active).to_contain_text("one.pdf")
            open_tool(tool)
            convert(button, loc(box))
            ui.evaluate(DROP, ["#doc-dropzone", [four]])
            expect(active).to_contain_text("four.pdf")
            expect(loc(box)).to_be_hidden()
            tab("four").locator(".tab-close").click()
            expect(tab("four")).to_have_count(0)

        # A file that waits to be saved is there again with its document, and never offered for another one.
        tab("one").click()
        expect(active).to_contain_text("one.pdf")
        open_tool("to-images")
        convert("#btn-run-to-images", loc("#img-result-box"))
        ui.evaluate(DROP, ["#doc-dropzone", [four]])
        expect(active).to_contain_text("four.pdf")
        expect(loc("#drawer-to-images")).to_be_visible()
        expect(loc("#img-result-box")).to_be_hidden()
        tab("one").click()
        expect(active).to_contain_text("one.pdf")
        open_tool("to-images")
        expect(loc("#btn-save-img-zip")).to_be_visible()

        # On the right side of a split
        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        expect(right.locator(".reader-page-item img").first).to_have_attribute("data-loaded", "1")  # It is open now.
        loc(".split-half-right").click()
        open_tool("mono")
        right.locator("#btn-run-mono").click()
        expect(right.locator("#mono-result-box")).to_be_visible(timeout=30000)
