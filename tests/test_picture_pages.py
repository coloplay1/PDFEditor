"""A blank sheet, screenshots, text and arrows: making a short manual, from an empty page to the printed one"""
import base64
import io
import json

import numpy as np
import pypdf
import pytest
from PIL import Image, ImageFilter

from foldpdf.server import _with_pictures
from tests.drawing_steps import PASTE, of_file, same, shot
from tests.test_drawn_pages import blank, count, document, drag, server, text  # noqa: F401
from tests.test_speech import App, browser_test
from tests.test_windows import post
from tests.until import at_rest, until

LONG = "先開啟設定視窗，再選擇網路與網際網路，確認 IP address 是否為自動取得，最後按下確定。" * 4

# Files let go over a place of the window, as from the file manager
DROP = """([files, x, y, shift]) => {
    const data = new DataTransfer();
    for (const [name, type, content] of files) {
        data.items.add(new File([Uint8Array.from(atob(content), (c) => c.charCodeAt(0))], name, { type }));
    }
    const under = document.elementFromPoint(x, y), hints = [];
    for (const kind of ["dragover", "drop"]) {
        under.dispatchEvent(new DragEvent(kind, { dataTransfer: data, bubbles: true, cancelable: true, clientX: x, clientY: y, shiftKey: shift }));
        hints.push(document.querySelector("#center-stage").dataset.hint || "");
    }
    return hints[0];
}"""


def items(page):
    """What is drawn, also while something is being typed"""
    return page.evaluate("[...FoldPDFEditor.drawnByPage().values()].flat()")


def leave(page):
    for _ in range(2):
        page.keyboard.press("Escape")


# --- Sheets ---------------------------------------------------------------

@pytest.mark.parametrize("wanted,size", [
    ({}, (595.28, 841.89)), ({"size": "a3", "orientation": "landscape"}, (1190.55, 841.89)), ({"size": "a5"}, (419.53, 595.28)),
    ({"size": "b5"}, (498.9, 708.66)), ({"size": "letter", "orientation": "portrait"}, (612, 792)),
    ({"width_mm": 100, "height_mm": 50}, (283.46, 141.73))])
def test_new_sheets_in_other_sizes(server, tmp_path, wanted, size):  # noqa: F811
    doc = post(server, "doc/new", **wanted)["document"]
    assert (doc["pages"][0]["width"], doc["pages"][0]["height"]) == pytest.approx(size, abs=0.02)
    assert doc["untitled"] and not doc["dirty"]
    post(server, "doc/insert_blank")  # The next page has the same size.
    out = tmp_path / "out.pdf"
    server.app_state.session.export_assembled_pdf(out)
    assert [tuple(map(float, page.mediabox[2:])) for page in pypdf.PdfReader(out).pages] == [pytest.approx(size, abs=0.02)] * 2


@pytest.mark.parametrize("wanted", [{"size": "a9"}, {"width_mm": 5, "height_mm": 100}, {"width_mm": "x", "height_mm": 100}, {"width_mm": 100}])
def test_sizes_that_cannot_be(server, wanted):  # noqa: F811
    tabs = len(server.app_state.tabs)
    assert "error" in post(server, "doc/new", **wanted)
    assert "error" not in post(server, "doc/new") and len(server.app_state.tabs) <= tabs + 1


@browser_test
def test_the_plus_button_has_a_menu_with_sizes(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, session = app.page, lambda: app.server.app_state.session
        size = lambda: (round(session().pages[0]["width"]), round(session().pages[0]["height"]))
        plus = page.locator("#btn-new-tab")
        plus.click()  # At once and without a question, as before
        expect(page.locator(".doc-tab[data-tab-id]")).to_have_count(2)
        assert until(size, lambda found: found == (595, 842)) == (595, 842)
        plus.click(button="right")
        page.locator("#pdf-context-menu .ctx-item", has_text="A3").click()
        page.locator("#pdf-context-submenu .ctx-item", has_text="橫式").click()
        expect(page.locator(".doc-tab[data-tab-id]")).to_have_count(3)
        assert until(size, lambda found: found == (1191, 842)) == (1191, 842)
        plus.click(button="right")
        page.locator("#pdf-context-menu .ctx-item", has_text="自訂尺寸").click()
        page.fill("#paper-width", "100")
        page.fill("#paper-height", "200")
        page.click("#paper-swap")
        page.click("#paper-form button[type=submit]")
        expect(page.locator(".doc-tab[data-tab-id]")).to_have_count(4)
        assert until(size, lambda found: found == (567, 283)) == (567, 283)
        assert not app.errors


# --- Pictures ---------------------------------------------------------------

@browser_test
def test_large_pictures_fit_between_the_margins_and_follow_each_other(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        blank(page)
        for n, size in enumerate(((3000, 1000), (2400, 800), (300, 150)), 1):
            page.evaluate(PASTE, shot(*size, "#ffe0c0"))
            assert until(lambda: count(page) == n)
        one, two, three = items(page)
        assert one["nw"] * 595.28 == pytest.approx(595.28 - 2 * 35.72, abs=1) and two["nw"] == pytest.approx(one["nw"])
        for item, ratio in ((one, 3), (two, 3), (three, 2)):
            assert item["nw"] * 595.28 / (item["nh"] * 841.89) == pytest.approx(ratio, rel=0.01)
        gap = 12 / 841.89
        assert two["ny"] == pytest.approx(one["ny"] + one["nh"] + gap, abs=0.001) and three["ny"] == pytest.approx(two["ny"] + two["nh"] + gap, abs=0.001)
        assert three["nx"] == two["nx"] == one["nx"]


@browser_test
def test_pictures_keep_their_shape_at_the_corners(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        blank(page)
        page.locator("#zoom-select").select_option(label="75%")
        page.evaluate(PASTE, shot(240, 160, "#ffe0c0"))
        picture = page.locator(".kind-image")
        at_rest(picture)
        for _ in range(16):
            page.keyboard.press("Shift+ArrowDown")  # So that there is room on every side
        for name, move in (("se", (60, 5)), ("nw", (-30, -80)), ("ne", (40, 10)), ("sw", (-20, 30))):
            grip = at_rest(picture.locator(".draft-resize-handle" if name == "se" else f".draft-corner.at-{name}"))
            before = items(page)[0]
            middle = (grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
            drag(page, None, middle, (middle[0] + move[0], middle[1] + move[1]))
            after = items(page)[0]
            assert after["nw"] > before["nw"], name
            assert after["nw"] / after["nh"] == pytest.approx(before["nw"] / before["nh"], rel=0.005), name
            # The corner on the other side stays.
            right, bottom = before["nx"] + before["nw"], before["ny"] + before["nh"]
            assert (after["nx"] + after["nw"] == pytest.approx(right, abs=0.001)) if "w" in name else after["nx"] == pytest.approx(before["nx"], abs=0.001)
            assert (after["ny"] + after["nh"] == pytest.approx(bottom, abs=0.001)) if "n" in name else after["ny"] == pytest.approx(before["ny"], abs=0.001)
        # With Shift, and at a side, the shape changes: on the screen as in the file.
        grip = at_rest(picture.locator(".draft-edge-handle.for-width").first)
        before = items(page)[0]
        middle = (grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
        drag(page, None, middle, (middle[0] - 40, middle[1]))
        after = items(page)[0]
        assert after["nw"] < before["nw"] and after["nh"] == before["nh"]
        shown, frame = picture.locator("img").bounding_box(), picture.bounding_box()
        assert shown["width"] == pytest.approx(frame["width"], abs=1)
        assert picture.locator("img").evaluate("e => getComputedStyle(e).objectFit") == "fill"
        for _ in range(5):
            page.click("#btn-undo")
        assert items(page)[0]["nw"] / items(page)[0]["nh"] == pytest.approx(1.5 * 841.89 / 595.28, rel=0.01)


@browser_test
def test_picture_files_are_dropped_onto_the_page_or_opened_with_shift(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, tabs = app.page, app.page.locator(".doc-tab[data-tab-id]")
        sheet = blank(page)
        expect(tabs).to_have_count(2)
        files = [["one.png", "image/png", shot(200, 100, "#ffe0c0")], ["two.png", "image/png", shot(200, 100, "#c0e0ff")]]
        x, y = sheet["x"] + 200, sheet["y"] + 200
        assert "插入圖片" in page.evaluate(DROP, [files, x, y, False])
        assert until(lambda: count(page) == 2)
        one, two = items(page)
        assert one["nx"] + one["nw"] / 2 == pytest.approx(200 / sheet["width"], abs=0.01)
        assert one["ny"] + one["nh"] / 2 == pytest.approx(200 / sheet["height"], abs=0.01)
        assert two["ny"] > one["ny"] + one["nh"]
        expect(tabs).to_have_count(2)
        page.click("#btn-undo")  # All of them are one step.
        assert count(page) == 0
        # With Shift, or beside the page, or when it is no picture, the file is opened as before.
        assert "新分頁" in page.evaluate(DROP, [files[:1], x, y, True])
        expect(tabs).to_have_count(3)
        expect(page.locator(".doc-tab.active")).to_contain_text("one")
        page.locator(".doc-tab[data-tab-id]").nth(1).click()
        rail = page.locator("#edit-rail").bounding_box()
        page.evaluate(DROP, [files[1:], rail["x"] + 10, rail["y"] + 300, False])
        expect(tabs).to_have_count(4)
        page.locator(".doc-tab[data-tab-id]").nth(1).click()
        sheet = at_rest(page.locator(".page-overlay-layer").first)
        pdf = base64.b64encode(document(tmp_path / "b.pdf").read_bytes()).decode()
        assert page.evaluate(DROP, [[["b.pdf", "application/pdf", pdf]], sheet["x"] + 200, sheet["y"] + 200, False]) == ""
        expect(tabs).to_have_count(5)
        assert not app.errors


@browser_test
def test_a_file_dropped_right_after_a_click_on_a_tab_is_shown(tmp_path):
    """The answer to the click may come later than the opened file. It must not take its tab away."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, tabs = app.page, app.page.locator(".doc-tab[data-tab-id]")
        blank(page)
        app.page.evaluate("""() => { const plain = window.fetch;
            window.fetch = async (...args) => { const answer = await plain(...args);
                if (String(args[0]).includes("/api/tabs/switch")) await new Promise((done) => setTimeout(done, 900));
                return answer; }; }""")
        pdf = base64.b64encode(document(tmp_path / "b.pdf").read_bytes()).decode()
        tabs.first.click()
        page.evaluate(DROP, [[["b.pdf", "application/pdf", pdf]], 700, 400, False])
        page.wait_for_timeout(2500)
        expect(tabs).to_have_count(3)
        expect(page.locator(".doc-tab.active")).to_contain_text("b.pdf")
        assert not app.errors


@browser_test
def test_pictures_go_to_the_side_of_a_split_they_are_dropped_on(tmp_path):
    from playwright.sync_api import sync_playwright

    from tests.test_editor_browser import _open_split
    from foldpdf.server import FoldPDFServer

    server = FoldPDFServer()  # noqa: F811
    try:
        with sync_playwright() as playwright:
            browser, page, right = _open_split(playwright, server, tmp_path, [("alpha", 1), ("beta", 1)])
            files = [["one.png", "image/png", shot(120, 80, "#ffe0c0")]]
            sides = (lambda: count(page), lambda: right.locator("body").evaluate("() => FoldPDFEditor.pending().edits"))
            for n, sheet in enumerate((page.locator(".page-overlay-layer").first, right.locator(".page-overlay-layer").first)):
                box = at_rest(sheet)
                page.evaluate("""([files, x, y]) => {
                    const data = new DataTransfer();
                    for (const [name, type, content] of files) data.items.add(new File([Uint8Array.from(atob(content), (c) => c.charCodeAt(0))], name, { type }));
                    const fire = (kind) => document.elementFromPoint(x, y).dispatchEvent(
                        new DragEvent(kind, { dataTransfer: data, bubbles: true, cancelable: true, clientX: x, clientY: y }));
                    fire("dragover");  // Shows the two halves, which then take the file.
                    fire("dragover");
                    fire("drop");
                }""", [files, box["x"] + 80, box["y"] + 120])
                assert until(lambda: [side() for side in sides] == [1, n]), n
            assert len(server.app_state.tabs) == 2
            browser.close()
    finally:
        server.stop()


# --- Text boxes ---------------------------------------------------------------

@browser_test
def test_a_text_box_grows_and_shrinks_with_its_text(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        sheet = blank(page)
        drag(page, "textbox", (sheet["x"] + 40, sheet["y"] + 100), (sheet["x"] + 240, sheet["y"] + 130))
        low = items(page)[0]["nh"]
        page.keyboard.type(LONG)
        high = items(page)[0]
        assert high["nh"] > 4 * low
        frame, area = page.locator(".kind-textbox").bounding_box(), page.locator(".inline-textbox-input")
        assert area.evaluate("e => e.scrollHeight <= e.clientHeight + 2")  # All of it is seen while typing.
        page.locator("#fmt-line-spacing").select_option("2")
        assert items(page)[0]["nh"] == pytest.approx(high["nh"] * 2 / 1.28, rel=0.03)
        page.locator("#fmt-line-spacing").select_option("1.28")
        page.keyboard.press("Control+a")
        page.keyboard.type("短")
        assert items(page)[0]["nh"] == pytest.approx(low, abs=0.001)  # Not lower than it was drawn
        page.keyboard.press("Control+Enter")
        leave(page)
        # Made narrower, it gets higher. Made higher by hand, it stays that way.
        box = page.locator(".kind-textbox")
        box.dblclick()
        page.keyboard.press("Control+a")
        page.keyboard.type(LONG[:80])
        page.keyboard.press("Control+Enter")
        leave(page)
        box.click()
        before = items(page)[0]
        grip = at_rest(box.locator(".draft-edge-handle.for-width").first)
        middle = (grip["x"] + 4, grip["y"] + grip["height"] / 2)
        drag(page, None, middle, (middle[0] - 80, middle[1]))
        narrow = items(page)[0]
        assert narrow["nw"] < before["nw"] and narrow["nh"] > before["nh"] and "".join("".join(narrow["lines"]).split()) == "".join(LONG[:80].split())
        grip = at_rest(box.locator(".draft-edge-handle.for-height").first)
        middle = (grip["x"] + grip["width"] / 2, grip["y"] + 4)
        drag(page, None, middle, (middle[0], middle[1] + 60))
        assert items(page)[0]["nh"] == pytest.approx(narrow["nh"] + 60 / page.locator(".page-overlay-layer").first.bounding_box()["height"], abs=0.004)
        assert frame and not app.errors


@browser_test
def test_a_box_at_the_foot_of_the_page_moves_up_instead_of_losing_text(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        blank(page)
        page.locator("#zoom-select").select_option(label="50%")
        sheet = at_rest(page.locator(".page-overlay-layer").first)
        drag(page, "textbox", (sheet["x"] + 40, sheet["y"] + sheet["height"] - 60), (sheet["x"] + 200, sheet["y"] + sheet["height"] - 40))
        page.keyboard.type(LONG)
        page.keyboard.press("Control+Enter")
        box = items(page)[0]
        assert box["ny"] + box["nh"] <= 1.0001
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
        assert "".join(LONG.split()) in text(download.value.path())


@browser_test
def test_words_are_put_together_by_the_input_method(tmp_path):
    """While a word is being composed, the box grows, and Escape and Enter belong to the input method."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        sheet = blank(page)
        drag(page, "textbox", (sheet["x"] + 40, sheet["y"] + 100), (sheet["x"] + 140, sheet["y"] + 120))
        keys = app.context.new_cdp_session(page)
        area = page.locator(".inline-textbox-input")
        for part in ("ㄕ", "ㄕㄜ", "設", "設定視窗的說明文字很長很長"):
            keys.send("Input.imeSetComposition", {"text": part, "selectionStart": len(part), "selectionEnd": len(part)})
            expect(area).to_have_value(part)
        assert items(page)[0]["nh"] * 841.89 > 40
        area.evaluate("e => e.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', isComposing: true, bubbles: true }))")
        expect(area).to_be_visible()
        keys.send("Input.insertText", {"text": "設定視窗的說明文字很長很長"})
        # Text that is pasted while typing goes into the box, and no picture onto the page.
        page.evaluate("navigator.clipboard?.writeText?.('')").__class__
        area.evaluate("""e => { const data = new DataTransfer(); data.setData("text/plain", "貼上");
            window.pasted = e.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true })); }""")
        assert page.evaluate("window.pasted")  # Nobody took it away from the box.
        page.keyboard.press("Control+Enter")
        assert items(page)[0]["text"] == "設定視窗的說明文字很長很長" and count(page) == 1
        assert not app.errors


# --- From an empty page to the printed one -----------------------------------------

@browser_test
def test_a_short_manual_from_screenshots(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, state = app.page, app.server.app_state
        page.set_viewport_size({"width": 1400, "height": 1100})
        # 1. A blank A4 sheet
        sheet = blank(page)
        assert [round(state.session.pages[0][side]) for side in ("width", "height")] == [595, 842]
        # 2. Three screenshots of different sizes
        colors = ("#ffe0c0", "#c0e0ff", "#d0ffd0")
        shots = [shot(700, 300, colors[0], "A"), shot(500, 200, colors[1], "B"), shot(1920, 500, colors[2], "C")]
        for n, data in enumerate(shots, 1):
            page.evaluate(PASTE, data)
            assert until(lambda: count(page) == n)
        # 3. Smaller, and one beside the other
        pictures = page.locator(".kind-image")
        for n in range(3):
            pictures.nth(n).dispatch_event("mousedown", {"button": 0, "bubbles": True})
            page.mouse.up()
            grip = at_rest(pictures.nth(n).locator(".draft-resize-handle"))
            middle = (grip["x"] + 5, grip["y"] + 5)
            drag(page, None, middle, (middle[0] - 90, middle[1] - 10))
            for _ in range(2 * n):
                page.keyboard.press("Shift+ArrowUp")
        # 4. A title and steps
        drag(page, "textbox", (sheet["x"] + 40, sheet["y"] + 60), (sheet["x"] + 340, sheet["y"] + 90))
        page.keyboard.type("操作手冊：網路設定")
        page.locator("#fmt-font-size").select_option("24")
        page.keyboard.press("Control+Enter")
        bottom = page.locator("#reader-scroll").bounding_box()
        foot = min(sheet["y"] + sheet["height"], bottom["y"] + bottom["height"]) - 170
        drag(page, None, (sheet["x"] + 40, foot), (sheet["x"] + 300, foot + 30))
        page.keyboard.type(LONG[:90])
        page.keyboard.press("Control+Enter")
        # 5. An arrow, a frame and a mark on the first screenshot
        first = pictures.first.bounding_box()
        for tool, start, end in (("arrow", (20, 20), (90, 60)), ("rect", (100, 30), (180, 80)), ("highlight", (20, 70), (90, 90))):
            drag(page, tool, (first["x"] + start[0], first["y"] + start[1]), (first["x"] + end[0], first["y"] + end[1]))
        leave(page)
        assert [item["type"] for item in items(page)] == ["image"] * 3 + ["textbox"] * 2 + ["ink", "rect", "highlight"]
        # 6. A second page
        page.click("#btn-insert-blank")
        expect(page.locator(".reader-page-item")).to_have_count(2)
        page.evaluate(PASTE, shot(400, 200, "#ffc0ff", "D"))
        assert until(lambda: count(page) == 9)
        # 7. Copy, undo, redo. The first page can still be changed.
        page.keyboard.press("Control+c")
        page.keyboard.press("Control+v")
        assert until(lambda: count(page) == 10)
        whole = items(page)
        for _ in range(4):
            page.click("#btn-undo")
        expect(page.locator(".reader-page-item")).to_have_count(1)
        for _ in range(4):
            page.click("#btn-redo")
            page.wait_for_timeout(150)
        expect(page.locator(".reader-page-item")).to_have_count(2)
        assert items(page) == whole
        # 8. Save, open again
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
        out = tmp_path / "manual.pdf"
        download.value.save_as(out)
        # 9. Pictures as sharp as they were, text where it was
        reader = pypdf.PdfReader(out)
        saved = [image.image.convert("RGB") for sheet in reader.pages for image in sheet.images]
        for data in shots:
            before = np.asarray(Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB"))
            assert any(image.size == before.shape[1::-1] and np.array_equal(np.asarray(image), before) for image in saved)
        assert "操作手冊：網路設定" in text(out) and "".join(LONG[:90].split()) in text(out)
        # What is on the screen is what is in the file: without the window around it, both pages at the same size
        page.locator("#zoom-select").select_option(label="100%")
        page.add_style_tag(content=".draft-del-btn, .draft-corner, .draft-resize-handle, .preview-banner, .toast, #anim-feedback, .save-feedback { display: none !important } .overlay-draft-item { outline: none !important }")
        page.set_viewport_size({"width": 1400, "height": 1500})
        for n in range(2):
            layer = page.locator(".page-overlay-layer").nth(n)
            layer.evaluate("e => e.scrollIntoView({ block: 'start' })")
            box = at_rest(layer)
            screen = Image.open(io.BytesIO(page.screenshot(clip={k: round(v) for k, v in box.items()}))).convert("RGB")
            [paper] = [of_file(out, screen.width / 595.28)[n]]
            # Letters are smoothed in another way, so both are looked at a little out of focus.
            soft = lambda image: np.asarray(image.resize((595, 842)).filter(ImageFilter.GaussianBlur(1.6))).astype(int)
            apart = np.abs(soft(screen) - soft(Image.fromarray(paper.astype("uint8")))).max(axis=2) > 70
            assert apart[4:-4, 4:-4].mean() < 0.004, (n, float(apart.mean()))
        # 10. And on paper: the print window gets the same edits, and its pages look like the saved ones.
        page.evaluate("""() => { window.asked = []; const plain = window.fetch;
            window.fetch = (url, options) => { if (String(url).includes("print")) window.asked.push(options?.body); return plain(url, options); }; }""")
        page.click("#btn-top-print")
        sent = until(lambda: page.evaluate("window.asked").copy())
        edits = _with_pictures(json.loads(next(body for body in sent if body and "annotations" in body)))["annotations"]
        assert [{k: v for k, v in item.items() if k != "id"} for item in edits] == items(page)
        assert same(as_shown(app, edits), of_file(out, 1), 0.001)
        assert not app.errors


def as_shown(app, edits):
    from foldpdf.server import _export_as_shown

    session, out = app.server.app_state.session, app.server.app_state.export_dir / "print_check.pdf"
    _export_as_shown(session, out, session.on_pages(edits))
    found = of_file(out, 1)
    out.unlink()
    return found


@browser_test
def test_one_question_after_another_waits_for_its_own_answer(tmp_path):
    """The window of a question tells later that it was closed. By then the next question was open, and was taken for answered with no."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask = app.page, app.page.locator("#app-confirm-dialog")
        page.evaluate("""() => { window.answers = [];
            (async () => { for (const n of [1, 2, 3]) answers.push(await foldpdfConfirm("Question " + n, { altText: "Other" })); })(); }""")
        for n, button in enumerate(("#app-confirm-ok", "#app-confirm-alt", None), 1):
            expect(ask).to_contain_text(f"Question {n}")
            page.wait_for_timeout(80)
            expect(ask).to_be_visible()
            page.click(button) if button else page.keyboard.press("Escape")
        expect(ask).to_be_hidden()
        assert until(lambda: page.evaluate("answers.length") == 3) and page.evaluate("answers") == [True, "alt", False]
        # One that takes the place of another answers that with no.
        page.evaluate("() => { answers = []; for (const n of [1, 2]) foldpdfConfirm('Again ' + n).then((yes) => answers.push([n, yes])); }")
        page.wait_for_timeout(80)
        expect(ask).to_contain_text("Again 2")
        page.click("#app-confirm-ok")
        assert until(lambda: page.evaluate("answers.length") == 2) and page.evaluate("answers") == [[1, False], [2, True]]
