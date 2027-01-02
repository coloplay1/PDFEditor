"""The tools that work on one document: it is dragged onto the box of the tool, from wherever it is seen"""
import base64
import io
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


def steps(app):
    found = app.server.app_state.session.get_state()
    return found["history_index"], [entry["label"] for entry in found["history"]], found["pages"][0]["turned"]


@browser_test
def test_looking_at_the_pages_before_compression_changes_nothing(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    # Color before, gray after: the two can be told apart on the screen.
    Image.effect_noise((900, 1200), 60).convert("RGB").point(lambda v: v).save(tmp_path / "noise.png")
    picture = Image.merge("RGB", (Image.new("L", (900, 1200), 230), *[Image.open(tmp_path / "noise.png").convert("L").point(lambda v: v // 4)] * 2))
    sheets = Canvas(str(tmp_path / "scan.pdf"), pagesize=(595, 842))
    for _ in range(3):
        sheets.drawImage(ImageReader(picture), 60, 60, 475, 700)
        sheets.showPage()
    sheets.save()
    other = boxes(tmp_path / "other.pdf", (20, 20, 20, 20))
    with sync_playwright() as pw, App(pw, other, tmp_path / "scan.pdf") as app:
        ui, loc = app.page, app.page.locator
        toggle, cover, note = loc("#btn-cmp-toggle-orig"), loc("#reader-scroll .before-view"), loc("#cmp-toggle-note")

        def color():
            box = at_rest(loc("#reader-scroll .preview-canvas-wrap").first)
            image = Image.open(io.BytesIO(ui.screenshot())).convert("RGB")
            red, green, _ = image.getpixel((round(box["x"] + box["width"] / 2), round(box["y"] + box["height"] * 0.15)))
            return red - green > 60

        ui.click('#tool-rail-list [data-open-drawer="compress"]')
        ui.evaluate("() => { const el = document.querySelector('#cmp-color'); el.value = 'grayscale'; el.dispatchEvent(new Event('change', { bubbles: true })); }")
        ui.click("#btn-run-compress")
        expect(toggle).to_be_visible(timeout=30000)
        assert until(lambda: not color())
        asked = []
        ui.on("request", lambda r: asked.append(r.url) if r.method == "POST" and "/api/doc/" in r.url else None)
        before = steps(app)
        ui.click("#btn-cmp-toggle-orig")
        expect(cover).to_have_count(3)
        expect(cover.first).to_contain_text("壓縮前")
        expect(toggle).to_contain_text("回到壓縮後畫面")
        expect(loc("#preview-banner")).to_contain_text("儲存與列印仍使用壓縮後的內容")
        assert until(color)
        assert steps(app) == before and not asked  # Only looked at
        ui.click("#btn-zoom-in")
        expect(cover).to_have_count(3)
        assert until(color)
        # What is saved now is the compressed document.
        with ui.expect_response("**/api/doc/save") as saved:
            ui.keyboard.press("Control+s")
        target = app.server.app_state.downloads[saved.value.json()["download_id"]][0]
        with pikepdf.open(target) as pdf:
            kinds = {str(image.get("/ColorSpace")) for page in pdf.pages for image in page.images.values()}
        assert kinds == {"/DeviceGray"}
        expect(cover).to_have_count(3)
        toggle.click()
        expect(cover).to_have_count(0)
        expect(loc("#preview-banner")).to_be_hidden()
        assert until(lambda: not color())

        # A page is turned while the other look is on: it ends, and the turn stays.
        toggle.click()
        expect(cover).to_have_count(3)
        ui.click("#btn-rotate-right")
        expect(cover).to_have_count(0)
        expect(toggle).to_be_disabled()
        expect(note).to_be_visible()
        assert steps(app)[0] == before[0] + 1 and steps(app)[2] == 90
        ui.click("#btn-undo")  # Without that step it can be used again.
        expect(toggle).to_be_enabled()
        expect(note).to_be_hidden()

        # Another document in between, and the panel closed
        toggle.click()
        expect(cover).to_have_count(3)
        loc(".doc-tab", has_text="other.pdf").click()
        expect(loc(".doc-tab.active")).to_contain_text("other.pdf")
        expect(cover).to_have_count(0)
        expect(loc("#preview-banner")).to_be_hidden()
        loc(".doc-tab", has_text="scan.pdf").click()
        expect(loc(".doc-tab.active")).to_contain_text("scan.pdf")
        expect(cover).to_have_count(0)
        assert steps(app) == before or steps(app)[0] == before[0]
        ui.evaluate("""document.querySelector('#tool-rail-list [data-open-drawer="compress"]').click()""")
        ui.click("#btn-run-compress")
        expect(loc("#loading-overlay")).to_be_hidden(timeout=30000)
        expect(toggle).to_be_enabled(timeout=30000)
        toggle.click()
        expect(cover).to_have_count(3)
        ui.click("#btn-drawer-back")
        expect(cover).to_have_count(0)
        expect(loc("#preview-banner")).to_be_hidden()
        assert not app.errors


@browser_test
def test_every_document_keeps_its_own_file_to_save(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    # Two of them have the same name.
    (tmp_path / "sub").mkdir()
    paths = [boxes(path, (20, 35, 50, 65)) for path in (tmp_path / "A.pdf", tmp_path / "sub" / "A.pdf", tmp_path / "B.pdf")]
    with sync_playwright() as pw, App(pw, *paths) as app:
        ui, loc = app.page, app.page.locator
        downloads, tabs = app.server.app_state.downloads, loc(".doc-tab[data-tab-id]")
        open_tool = lambda name: ui.evaluate("(name) => document.querySelector(`#tool-rail-list [data-open-drawer=\"${name}\"]`).click()", name)
        for name, run, save in (("to-images", "#btn-run-to-images", "#btn-save-img-zip"), ("security", "#btn-run-protect", "#btn-save-sec-pdf")):
            made = {}

            def show(n):
                tabs.nth(n).click()
                expect(tabs.nth(n)).to_have_class(re.compile("active"))
                open_tool(name)
                expect(loc(f"#drawer-{name}")).to_be_visible()

            def saved():
                """What the button saves"""
                with ui.expect_download() as file:
                    ui.click(save)
                return re.search(r"download/(\w+)", file.value.url).group(1)

            for n in range(3):
                show(n)
                expect(loc(save)).to_have_count(0)
                if name == "security":
                    ui.fill("#sec-user-pw", "ExampleOnly1234")
                known = set(downloads)
                ui.click(run)
                expect(loc(save)).to_be_visible(timeout=30000)
                made[n], = set(downloads) - known
            for n in (0, 2, 1):
                show(n)
                expect(loc(save)).to_contain_text("B_" if n == 2 else "A_")
                assert saved() == made[n]
            # Made once more: only the new one is offered.
            known = set(downloads)
            ui.click(run)
            assert until(lambda: set(downloads) - known)
            made[1], = set(downloads) - known
            expect(loc("#loading-overlay")).to_be_hidden()
            assert saved() == made[1]
            expect(loc(save)).to_have_count(1)
        assert "ExampleOnly" not in ui.evaluate("document.documentElement.outerHTML")

        # Closing one leaves the others. The one on the right of a split knows its file as well.
        tabs.nth(2).locator(".tab-close").click()
        expect(tabs).to_have_count(2)
        tabs.nth(0).click()
        expect(tabs.nth(0)).to_have_class(re.compile("active"))
        open_tool("to-images")
        expect(loc("#btn-save-img-zip")).to_be_visible()
        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        expect(right.locator(".reader-page-item img").first).to_have_attribute("data-loaded", "1")
        loc(".split-half-right").click()
        open_tool("to-images")
        expect(right.locator("#btn-save-img-zip")).to_be_visible()


@browser_test
def test_a_file_that_is_gone_is_not_offered_again(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, boxes(tmp_path / "A.pdf", (20, 35, 50, 65))) as app:
        ui, loc = app.page, app.page.locator
        ui.evaluate("window.__FOLDPDF_BOOTSTRAP__.hasNativeDialogs = true")
        ui.click('#tool-rail-list [data-open-drawer="to-images"]')
        ui.click("#btn-run-to-images")
        expect(loc("#btn-save-img-zip")).to_be_visible(timeout=30000)
        app.server.app_state.downloads.clear()
        app.server.app_state._download_used.clear()
        ui.click("#btn-save-img-zip")
        expect(loc(".toast", has_text="請重新產生")).to_be_visible()
        expect(loc("#btn-save-img-zip")).to_have_count(0)


@browser_test
def test_taking_back_a_crop_or_watermark_leaves_later_work_alone(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_on_the_page import count

    with sync_playwright() as pw, App(pw, boxes(tmp_path / "A.pdf", (20, 35, 50, 65))) as app:
        ui, loc = app.page, app.page.locator
        back = loc("#btn-cr-undo")
        ui.click('#tool-rail-list [data-open-drawer="crop-resize"]')
        expect(back).to_be_disabled()
        ui.click('label:has(input[name="cr-mode"][value="crop"])')
        loc("#cr-top-mm").fill("20")
        ui.click("#btn-run-crop")
        expect(back).to_be_enabled()
        ui.click("#btn-rotate-right")
        expect(back).to_be_disabled()
        ui.click("#btn-undo")
        expect(back).to_be_enabled()
        back.click()
        assert until(lambda: steps(app)[0] == 0)
        expect(back).to_be_disabled()

        # Something is drawn after the watermark.
        ui.click("#btn-drawer-back")
        ui.click('#tool-rail-list [data-open-drawer="watermark"]')
        loc("#wm-text").fill("DRAFT")
        ui.click("#btn-run-watermark")
        expect(loc("#btn-wm-undo")).to_be_enabled()
        ui.click('[data-canvas-tool="rect"]')
        box = at_rest(loc(".page-overlay-layer").first)
        ui.mouse.move(box["x"] + 80, box["y"] + 80)
        ui.mouse.down()
        ui.mouse.move(box["x"] + 220, box["y"] + 200, steps=4)
        ui.mouse.up()
        assert until(lambda: count(ui) == 1)
        expect(loc("#btn-wm-undo")).to_be_disabled()
        ui.evaluate("document.querySelector('#btn-wm-cancel').click()")
        expect(loc(".toast", has_text="沒有變更")).to_be_visible()
        assert until(lambda: count(ui) == 1)
        assert steps(app)[1][steps(app)[0]] == "套用浮水印"


@browser_test
@pytest.mark.parametrize("width", [1280, 1500, 2100])
def test_tools_do_not_cover_the_headings_of_the_pages_before_and_after(tmp_path, width):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, boxes(tmp_path / "scan.pdf", *[(20, 35, 50, 65)] * 2)) as app:
        ui, loc = app.page, app.page.locator
        ui.set_viewport_size({"width": width, "height": 820})
        ui.evaluate("document.querySelector('#tool-rail-list [data-open-drawer=\"compress\"]').click()")
        ui.click("#btn-run-compress")
        loc("#btn-cmp-beside").click(timeout=30000)
        # Everything with words or to press in the rows above the page, as far as it can be seen
        look = """() => {
            const found = [], rows = document.querySelectorAll("#beside-bar, #editor-floating-bar, #word-format-bar");
            for (const row of rows) for (const e of row.querySelectorAll("strong, span, button, input, select, label")) {
                if (!e.offsetParent || e.querySelector("button, input, select, label") || e.parentElement.closest("button, label")) continue;
                const b = e.getBoundingClientRect(), r = row.getBoundingClientRect();
                const box = [Math.max(b.x, r.x), b.y, Math.min(b.right, r.right), b.bottom];
                if (box[2] - box[0] > 1 && box[3] - box[1] > 1) found.push({ name: e.id || e.textContent.trim(), box });
            }
            const top = (q) => document.querySelector(q).getBoundingClientRect().y;
            return { found, tops: [top(".before-sheet"), top("#reader-scroll .preview-canvas-wrap")] };
        }"""
        for tool in ("note", "text_edit", "highlight", "line", "textbox", "text_cover", ""):
            ui.evaluate("(tool) => document.querySelector(`[data-canvas-tool=\"${tool}\"]`).click()", tool)
            ui.wait_for_timeout(250)
            seen = ui.evaluate(look)
            names = [e["name"] for e in seen["found"]]
            assert "beside-name" in names and "btn-beside-end" in names, (tool, names)
            for n, one in enumerate(seen["found"]):
                for two in seen["found"][n + 1:]:
                    a, b = one["box"], two["box"]
                    assert min(a[2], b[2]) - max(a[0], b[0]) <= 1 or min(a[3], b[3]) - max(a[1], b[1]) <= 1, (tool, one, two)
            assert abs(seen["tops"][0] - seen["tops"][1]) <= 1, (tool, seen["tops"])
        expect(loc("#beside-bar .muted")).to_be_visible()
        loc("#btn-beside-end").click()
        expect(loc("#beside-bar")).to_be_hidden()
        assert not app.errors


@browser_test
@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("width", [1100, 2000])
def test_the_message_of_a_tool_stays_in_its_half_of_a_split(tmp_path, side, width):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    with sync_playwright() as pw, App(pw, boxes(tmp_path / "right.pdf", (20, 20, 20, 20)), boxes(tmp_path / "left.pdf", (20, 35, 50, 65))) as app:
        ui = app.page
        ui.set_viewport_size({"width": width, "height": 820})
        ui.click("#btn-split-view")
        _fill_right(ui)
        frame = ui.frame_locator("#split-pane-frame")
        expect(frame.locator(".reader-page-item img").first).to_have_attribute("data-loaded", "1")
        # The tools, the page number and the button that closes this half, and the row of the other half
        rows = {"left": ui.locator("#split-left-bar"), "right": ui.locator("#split-right-bar")}
        home = {"left": ui.locator("#reader-main-col"), "right": ui.locator("#split-pane-host")}
        part = {"left": ui, "right": frame}[side]
        over = lambda a, b: min(a["x"] + a["width"], b["x"] + b["width"]) - max(a["x"], b["x"]) > 1 and \
            min(a["y"] + a["height"], b["y"] + b["height"]) - max(a["y"], b["y"]) > 1
        ui.click(f".split-half-{side} .doc-tab-title")
        ui.evaluate("document.querySelector('#tool-rail-list [data-open-drawer=\"mono\"]').click()")
        expect(part.locator("#btn-run-mono")).to_be_visible()
        before = {name: at_rest(row) for name, row in rows.items()}
        for button in ("#btn-run-mono", "#btn-mono-toggle-orig"):
            part.locator(button).click(timeout=30000)
            banner = part.locator("#preview-banner")
            expect(banner).to_be_visible(timeout=30000)
            at, half = at_rest(banner), home[side].bounding_box()
            assert half["x"] - 1 <= at["x"] and at["x"] + at["width"] <= half["x"] + half["width"] + 1, (at, half)
            assert {name: row.bounding_box() for name, row in rows.items()} == before
            assert not any(over(at, row.bounding_box()) for row in rows.values())
            assert not over(at, part.locator("#reader-scroll").bounding_box())
            # Also with a tool whose settings are in the row, or below it in a narrow half
            part.locator("body").evaluate("document.querySelector('[data-canvas-tool=\"highlight\"]').click()")
            bar = part.locator("#editor-floating-bar")
            expect(bar).to_be_visible()
            assert not over(at_rest(banner), bar.bounding_box())
            ui.keyboard.press("Escape")
        part.locator("#banner-btn-close").click()
        expect(banner).to_be_hidden()
        # Without the split it is above the document again.
        if side == "left":
            ui.evaluate("document.querySelector('#btn-split-close').click()")
            expect(ui.locator("#split-pane-host")).to_be_hidden()
            ui.click("#btn-rotate-right")
            expect(banner).to_be_visible()
            assert ui.locator("#center-stage > #preview-banner").count() == 1
        assert not app.errors


@browser_test
@pytest.mark.parametrize("tool,box,run", [("mono", "mono", "#btn-run-mono"), ("compress", "cmp", "#btn-run-compress")])
def test_the_pages_before_and_after_are_beside_each_other(tmp_path, tool, box, run):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_on_the_page import count

    sheets = [(20 + n, 35, 50, 65) for n in range(6)]
    other = boxes(tmp_path / "other.pdf", (20, 20, 20, 20))
    with sync_playwright() as pw, App(pw, other, boxes(tmp_path / "scan.pdf", *sheets)) as app:
        ui, loc = app.page, app.page.locator
        beside, cover, pane, old = loc(f"#btn-{box}-beside"), loc(f"#btn-{box}-toggle-orig"), loc("#before-pane"), loc(".before-sheet")
        open_tool = lambda name: ui.evaluate("(name) => document.querySelector(`#tool-rail-list [data-open-drawer=\"${name}\"]`).click()", name)
        places = lambda: ui.evaluate("() => ['before-scroll', 'reader-scroll'].map((id) => { const e = document.getElementById(id); return [Math.round(e.scrollTop), Math.round(e.scrollLeft)]; })")
        # The two sheets of a page have the same size, at the same height.
        pairs = lambda: ui.evaluate("""() => {
            const all = (q) => [...document.querySelectorAll(q)].map((e) => { const b = e.getBoundingClientRect(); return [b.y, b.width, b.height].map(Math.round).join(); });
            return [all(".before-sheet"), all("#reader-scroll .preview-canvas-wrap")]; }""")
        same = lambda: (lambda found: len(found[0]) == 6 and found[0] == found[1])(pairs())

        open_tool(tool)
        ui.click(run)
        expect(beside).to_be_visible(timeout=30000)
        asked = []
        ui.on("request", lambda r: asked.append(r.url) if r.method == "POST" and "/api/doc/" in r.url else None)
        before = steps(app)
        beside.click()
        expect(pane).to_be_visible()
        expect(beside).to_contain_text("結束左右對照")
        assert until(same), pairs()
        assert until(lambda: old.first.locator("img").evaluate("e => e.complete && e.naturalWidth > 0"))
        assert "before=" in old.first.locator("img").get_attribute("src")
        # Both follow: from the document, a jump to a page, and the other list under the mouse
        loc("#reader-scroll").evaluate("e => { e.scrollTop = 500; }")
        assert until(lambda: places()[0] == places()[1] == [500, 0]), places()
        loc("#input-page-jump").fill("4")
        ui.keyboard.press("Enter")
        at_rest(loc("#reader-scroll .preview-canvas-wrap").nth(3))
        assert until(same), pairs()
        box_at = pane.bounding_box()
        ui.mouse.move(box_at["x"] + 200, box_at["y"] + 300)
        top = places()[0][0]
        ui.mouse.wheel(0, -400)
        assert until(lambda: places()[0][0] < top - 200 and places()[0] == places()[1]), places()
        # Large enough to go to the side as well
        at_rest(loc("#reader-scroll .preview-canvas-wrap").nth(2))
        ui.wait_for_timeout(500)
        loc("#zoom-select").select_option("200")
        loc("#reader-scroll").evaluate("e => { e.scrollTop = 2000; e.scrollLeft = 300; }")
        assert until(lambda: places()[0] == places()[1] == [2000, 300]), places()
        assert until(same), pairs()
        loc("#zoom-select").select_option("fit-width")
        ui.click("#btn-two-page")
        assert until(same), pairs()
        ui.click("#btn-two-page")
        assert steps(app) == before and not asked

        # More room without the panel, and drawing goes on. The view ends with its own button.
        ui.click("#btn-drawer-back")
        expect(pane).to_be_visible()
        ui.click('#edit-rail [data-canvas-tool="rect"]')
        sheet = at_rest(loc("#reader-scroll .page-overlay-layer").first)
        ui.evaluate("document.querySelector('#reader-scroll').scrollTop = 0")
        sheet = at_rest(loc("#reader-scroll .page-overlay-layer").first)
        ui.mouse.move(sheet["x"] + 60, sheet["y"] + 60)
        ui.mouse.down()
        ui.mouse.move(sheet["x"] + 160, sheet["y"] + 160, steps=4)
        ui.mouse.up()
        assert until(lambda: count(ui) == 1)
        expect(pane).to_be_visible()
        ui.click("#btn-undo")
        assert until(lambda: count(ui) == 0)
        width = loc("#reader-scroll .preview-canvas-wrap").first.bounding_box()["width"]
        ui.click("#btn-beside-end")
        expect(pane).to_be_hidden()
        expect(old).to_have_count(0)
        assert until(lambda: loc("#reader-scroll .preview-canvas-wrap").first.bounding_box()["width"] > width * 1.5)

        # Every change of the document or the view ends it.
        open_tool(tool)
        for change, back in (("#btn-rotate-right", "#btn-undo"), ("#btn-toggle-organize", "#btn-toggle-organize")):
            beside.click()
            expect(pane).to_be_visible()
            ui.click(change)
            expect(pane).to_be_hidden()
            if back == "#btn-undo":
                expect(beside).to_be_disabled()
            ui.click(back)
            expect(beside).to_be_enabled()
        # In place of each other, then beside each other
        cover.click()
        expect(loc(".before-view")).to_have_count(6)
        beside.click()
        expect(loc(".before-view")).to_have_count(0)
        expect(pane).to_be_visible()
        expect(loc("#preview-banner")).to_be_hidden()
        loc(".doc-tab[data-tab-id]").nth(0).click()
        expect(pane).to_be_hidden()
        loc(".doc-tab[data-tab-id]").nth(1).click()
        expect(loc(".doc-tab[data-tab-id]").nth(1)).to_have_class(re.compile("active"))
        expect(pane).to_be_hidden()
        assert steps(app)[0] == before[0]

        # In a split there is no room for it.
        ui.click(run)
        expect(loc("#loading-overlay")).to_be_hidden(timeout=30000)
        expect(beside).to_be_enabled(timeout=30000)
        beside.click()
        expect(pane).to_be_visible()
        ui.click("#btn-split-view")
        expect(pane).to_be_hidden()
        assert not app.errors
