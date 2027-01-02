"""Whole pieces of work on turned pages in the window: edit, turn, undo, save, open again. What counts is the file.

Every mark has its own color. Where it is on the screen is measured when it is put there, and from then on it has to go
along with the page, in the window, in the saved file and on paper.
"""
import base64
import io
import math
import re
import time

import numpy as np
import pypdf
import pytest
from PIL import Image

from tests.drawing_steps import PASTE, printed_page
from tests.test_speech import App, browser_test
from tests.turning import CORNERS, check_corners, check_quarters, differs, found, picture, quarters, sheet, turned
from tests.until import at_rest, until

SHAPE, YELLOW = (0, 105, 95), (250, 230, 0)  # A rectangle, and one quarter of a pasted picture
LINE, NEW = "Delivery within thirty days", "Delivery within sixty days"


def png(image):
    out = io.BytesIO()
    image.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


class Window:
    def __init__(self, app, turn=0):
        self.app, self.page, self.loc, self.turn = app, app.page, app.page.locator, turn
        self.marks = {}  # Name -> where it was on the screen, and how the page lay then

    @property
    def session(self):
        return self.app.server.app_state.session

    def rotate(self, way="right", wait=True):
        wrap = self.loc("#reader-scroll .preview-canvas-wrap").first
        lying = "(e) => e.offsetWidth > e.offsetHeight"
        before = wait and wrap.evaluate(lying)
        self.page.click(f"#btn-rotate-{way}")
        self.turn = (self.turn + (90 if way == "right" else 270)) % 360
        if wait:
            assert until(lambda: wrap.evaluate(lying) != before)  # On the screen, which is later than on the server
            self.settled()

    def settled(self):
        self.page.locator("#loading-overlay").wait_for(state="hidden")
        return at_rest(self.loc("#reader-scroll .preview-canvas-wrap").first, 0.5)

    def seen(self):
        """The first page as it is on the screen, one pixel for each point. The whole page is in view."""
        self.page.click("#btn-fit-page")  # Bars come and go above the page. All of it has to be in view.
        self.page.mouse.move(3, 400)
        self.page.evaluate("() => { document.activeElement?.blur?.(); document.querySelectorAll('.toast').forEach((e) => e.remove()); }")
        self.settled()
        self.page.wait_for_function("""() => { const e = document.querySelector('#reader-scroll .preview-canvas-wrap > img');
            return e?.complete && e.naturalWidth > 0; }""")
        self.page.wait_for_timeout(150)
        box = self.loc("#reader-scroll .preview-canvas-wrap").first.bounding_box()
        shot = Image.open(io.BytesIO(self.page.screenshot(clip=box))).convert("RGB")
        page = self.session.get_state()["pages"][0]
        return np.asarray(shot.resize((round(page["width"]), round(page["height"])), Image.Resampling.LANCZOS)).astype(int)

    def note(self, name, color, near=26):
        """Called when a mark has been put onto the page"""
        last = []

        def still():
            last.append(found(self.seen(), color, near))
            return last[-1] and last[-1] == (last[-2] if len(last) > 1 else None)
        assert until(still), f"{name} is not on the screen"
        place = last[-1]
        self.marks[name] = place, self.turn, color, near
        return place

    def check(self, image, gone=()):
        """The page and every mark on it are where they belong by now."""
        check_corners(image, self.turn, within=0.02)
        for name, (place, turn, color, near) in self.marks.items():
            at, wanted = found(image, color, near), turned(*place, self.turn - turn)
            if name in gone:
                assert at is None, f"{name} is still there"
            else:
                assert at and math.dist(at, wanted) < 0.02, f"{name} is at {at} and not at {wanted}"

    def draw(self):
        """A rectangle with the mouse, where it was free"""
        self.page.click('#edit-rail [data-canvas-tool="rect"]')
        box = self.settled()
        cx, cy = turned(0.25, 0.68, self.turn)  # Left of the picture of the page, where nothing is
        x, y = box["x"] + box["width"] * (cx - 0.04), box["y"] + box["height"] * (cy - 0.03)
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + box["width"] * 0.08, y + box["height"] * 0.06, steps=5)
        self.page.mouse.up()
        self.page.click('#edit-rail [data-canvas-tool=""]')
        self.page.keyboard.press("Escape")
        return self.note("rectangle", SHAPE, 30)

    def paste(self):
        self.page.evaluate(PASTE, png(quarters(90)))
        self.page.wait_for_timeout(500)
        self.page.keyboard.press("Escape")
        self.note("picture", YELLOW, 18)
        self.pasted = self.turn
        self.check_picture(self.seen())

    def check_picture(self, image):
        from tests.turning import ADDED
        places = [found(image, color, 18) for color in ADDED]
        assert all(places), places
        check_quarters(image, tuple(sum(p[i] for p in places) / 4 for i in (0, 1)), self.turn - self.pasted)

    def change_line(self, old=LINE, new=NEW):
        """Change a line of the page itself"""
        from playwright.sync_api import expect

        self.page.click('#edit-rail [data-canvas-tool="text_edit"]')
        expect(self.loc(".overlay-text-block")).to_have_count(7)
        box = self.settled()
        x, y = turned(0.3, 0.345, self.turn)  # The second of the three lines
        self.page.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * y)
        field = self.loc(".inline-pdf-text")
        expect(field).to_have_value(old)
        field.fill(new)
        self.page.keyboard.press("Enter")
        expect(self.loc(".source-edit")).to_have_count(1)
        self.page.click('#edit-rail [data-canvas-tool=""]')

    def save(self, path):
        with self.page.expect_download() as download:
            self.page.keyboard.press("Control+s")
        download.value.save_as(path)
        return path


def text_of(path):
    return " ".join(pypdf.PdfReader(path).pages[0].extract_text().split())


def fit(ui):
    ui.click("#btn-fit-page")


@browser_test
@pytest.mark.parametrize("rotate", [0, 90, 180])
def test_edit_turn_save_and_open_again(tmp_path, rotate):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf", rotate=rotate)) as app:
        window = Window(app)
        fit(app.page)
        window.draw()
        window.paste()
        window.change_line()
        for way in ("right", "right", "right"):
            window.rotate(way)
            image = window.seen()
            window.check(image)
            window.check_picture(image)
        out = window.save(tmp_path / "out.pdf")
        saved = picture(out)
        window.check(saved)
        window.check_picture(saved)
        assert differs(saved, window.seen(), 110) < 0.01
        assert NEW in text_of(out)  # The old words may lie under it. They are not seen, and blacking out is another tool.
        # Again in a new window of the program
        app.server.app_state.open_in_new_tab(out)
        app.page.reload()
        fit(app.page)
        again = window.seen()
        window.check(again)
        window.check_picture(again)
        assert not app.errors


@browser_test
@pytest.mark.parametrize("rotate,ways", [(0, ["right"]), (90, ["right", "right"]), (270, ["left"])])
def test_turn_edit_save_and_open_again(tmp_path, rotate, ways):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf", rotate=rotate, origin=(30, -20))) as app:
        window = Window(app)
        fit(app.page)
        for way in ways:
            window.rotate(way)
        window.draw()
        window.paste()
        window.change_line()
        out = window.save(tmp_path / "out.pdf")
        saved = picture(out)
        window.check(saved)
        window.check_picture(saved)
        assert differs(saved, window.seen(), 110) < 0.01
        assert NEW in text_of(out)  # The old words may lie under it. They are not seen, and blacking out is another tool.
        assert differs(saved, picture(sheet(tmp_path / "b.pdf", look=window.turn)), 110) < 0.08  # Nothing else has changed.
        assert not app.errors


@browser_test
@pytest.mark.parametrize("rotate", [0, 90])
def test_edit_turn_undo_and_redo_do_not_add_up(tmp_path, rotate):
    """Four turns, left and right, back and forward: everything is exactly where it was."""
    from playwright.sync_api import sync_playwright
    from tests.test_picture_pages import items

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf", rotate=rotate)) as app:
        window, ui = Window(app), app.page
        fit(ui)
        window.draw()
        window.paste()
        places = lambda: [[round(item[key], 9) for key in ("nx", "ny", "nw", "nh")] + [item.get("turn") or 0] for item in items(ui)]
        start = places()
        window.rotate()
        window.rotate("left")
        first = window.seen()  # With the message of a turn above the page, as later on
        for _ in range(4):
            window.rotate()
        assert until(lambda: places() == start), places()
        assert differs(first, window.seen(), 60) < 0.001
        for way in ("left", "right", "left", "left", "right", "right"):
            window.rotate(way)
        assert until(lambda: places() == start) and window.turn == 0
        window.rotate()
        for button, turn in (("undo", 0), ("redo", 90), ("undo", 0), ("redo", 90)):
            ui.click(f"#btn-{button}")
            window.turn = turn
            assert until(lambda: window.session.pages[0].get("turned") == turn)
            image = window.seen()
            window.check(image)
            window.check_picture(image)
            if not turn:
                assert until(lambda: places() == start)
        out = window.save(tmp_path / "out.pdf")
        window.check(picture(out))
        window.check_picture(picture(out))
        assert not app.errors


@browser_test
def test_turn_go_to_another_tab_and_back(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "b.pdf", rotate=180), sheet(tmp_path / "a.pdf", rotate=270)) as app:
        window, other, ui = Window(app), Window(app), app.page
        tabs = ui.locator(".doc-tab[data-tab-id]")
        fit(ui)
        window.paste()
        window.rotate()
        tabs.nth(0).click()
        expect(tabs.nth(0)).to_have_class(re.compile("active"))
        fit(ui)
        check_corners(other.seen(), 0)
        other.rotate("left")
        other.draw()
        tabs.nth(1).click()
        expect(tabs.nth(1)).to_have_class(re.compile("active"))
        image = window.seen()
        window.check(image)
        window.check_picture(image)
        window.rotate()
        window.check(picture(window.save(tmp_path / "a_out.pdf")))
        tabs.nth(0).click()
        expect(tabs.nth(0)).to_have_class(re.compile("active"))
        other.check(other.seen())
        other.check(picture(other.save(tmp_path / "b_out.pdf")))
        assert not app.errors


@browser_test
@pytest.mark.parametrize("rotate", [0, 270])
def test_turn_compress_look_at_both_and_save(tmp_path, rotate):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf", rotate=rotate)) as app:
        window, ui = Window(app), app.page
        fit(ui)
        window.rotate()
        ui.click('#tool-rail-list [data-open-drawer="compress"]')
        ui.click("#btn-run-compress")
        expect(ui.locator("#btn-cmp-beside")).to_be_enabled(timeout=30000)
        ui.click("#btn-cmp-toggle-orig")
        expect(ui.locator(".before-view")).to_have_count(1)
        assert until(lambda: ui.locator(".before-view img").evaluate("e => e.complete && e.naturalWidth > 0"))
        ui.evaluate("document.querySelector('.before-view > span').remove()")
        check_corners(window.seen(), 90)
        ui.click("#btn-cmp-beside")
        old = ui.locator(".before-sheet")
        expect(old).to_have_count(1)
        assert until(lambda: old.locator("img").evaluate("e => e.complete && e.naturalWidth > 0"))
        at_rest(old)
        check_corners(np.asarray(Image.open(io.BytesIO(old.screenshot())).convert("RGB")).astype(int), 90, within=0.02)
        check_corners(window.seen(), 90)
        check_corners(picture(window.save(tmp_path / "out.pdf")), 90)
        assert not app.errors


@browser_test
@pytest.mark.parametrize("rotate", [0, 90])
def test_turn_crop_and_print(tmp_path, rotate):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf", rotate=rotate)) as app:
        window, ui = Window(app), app.page
        fit(ui)
        ui.click('#tool-rail-list [data-open-drawer="crop-resize"]')
        ui.click('label:has(input[name="cr-mode"][value="crop"])')
        for side, value in (("top", 5), ("right", 2), ("bottom", 4), ("left", 3)):
            ui.fill(f"#cr-{side}-mm", str(value))
        window.rotate()
        window.rotate()
        window.rotate()
        ui.click("#btn-run-crop")
        expect(ui.locator("#btn-cr-undo")).to_be_enabled()
        mm = 72 / 25.4
        w, h = 600, 420  # Turned to the left: right is at the top now.
        top, right, bottom, left = (v * mm for v in (2, 4, 3, 5))
        printed = printed_page(ui)
        assert abs(printed.shape[1] / printed.shape[0] - (w - left - right) / (h - top - bottom)) < 0.01
        for image in (printed, picture(window.save(tmp_path / "out.pdf"))):
            for name, (x, y, color) in CORNERS.items():
                x, y = turned(x, y, 270)
                wanted = (x * w - left) / (w - left - right), (y * h - top) / (h - top - bottom)
                assert math.dist(found(image, color), wanted) < 0.02, name
        assert not app.errors


@browser_test
def test_both_sides_of_a_split_turn_on_their_own(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "right.pdf", rotate=90), sheet(tmp_path / "left.pdf", rotate=180)) as app:
        ui = app.page
        state = {session.doc_name: session for session in app.server.app_state.tabs.values()}
        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        expect(right.locator(".reader-page-item img").first).to_have_attribute("data-loaded", "1")
        turns = {"left.pdf": 0, "right.pdf": 0}
        for side, way in (("left", "right"), ("right", "left"), ("right", "left"), ("left", "right"), ("left", "right"), ("right", "left")):
            name = side + ".pdf"
            ui.click(f".split-half-{side} .doc-tab-title")
            ui.click(f"#btn-rotate-{way}")
            turns[name] = (turns[name] + (90 if way == "right" else 270)) % 360
            assert until(lambda: {name: session.pages[0].get("turned", 0) for name, session in state.items()} == turns), (side, turns)
        for name, session in state.items():
            out = tmp_path / f"out_{name}"
            session.export_assembled_pdf(out)
            check_corners(picture(out), turns[name])
        assert not app.errors


@browser_test
@pytest.mark.parametrize("rotate", [0, 180])
def test_quick_turns_and_tools_in_between(tmp_path, rotate):
    """Buttons pressed faster than the answers come, and a tool opened and used in the middle of it"""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf", rotate=rotate)) as app:
        window, ui = Window(app), app.page
        fit(ui)
        window.paste()
        click = "(ids) => ids.forEach((id) => document.querySelector(id).click())"
        tool = '#tool-rail-list [data-open-drawer="{}"]'.format
        ui.evaluate(click, ["#btn-rotate-right"] * 3 + [tool("crop-resize"), "#btn-rotate-right", "#btn-rotate-right", tool("watermark"), "#btn-rotate-left"])
        window.turn = (4 * 90) % 360
        assert until(lambda: window.session.get_state()["history_index"] == 6)
        image = window.seen()
        window.check(image)
        window.check_picture(image)
        # The watermark is put on right after another turn: it stands upright on the turned page.
        ui.fill("#wm-text", "DRAFT")
        ui.evaluate("""() => { for (const [id, value] of [["wm-angle", "0"], ["wm-opacity", "1"], ["wm-color", "#ff1493"], ["wm-fontsize", "40"]]) {
            const e = document.getElementById(id); e.value = value; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); } }""")
        ui.click('[data-wm-pos="0.50,0.84"]:visible')  # Beside the picture, which stays on top
        ui.evaluate(click, ["#btn-rotate-right", "#btn-run-watermark"])
        window.turn = 90
        expect(ui.locator("#btn-wm-undo")).to_be_enabled(timeout=20000)
        saved = picture(window.save(tmp_path / "out.pdf"))
        check_corners(saved, 90)
        y, x = np.nonzero(np.abs(saved - np.array((255, 20, 147))).max(axis=2) <= 30)
        assert len(x) > 50 and x.max() - x.min() > 2 * (y.max() - y.min()), "The watermark was made for the page as it was before"
        assert not app.errors


@pytest.fixture
def slow_turns(monkeypatch):
    """The page is turned at once. The window only hears of it later."""
    from foldpdf.server import _FoldPDFRequestHandler as Handler
    send = Handler._send_json

    def late(self, *args, **kw):
        if self.path.startswith("/api/doc/rotate"):
            time.sleep(0.6)
        return send(self, *args, **kw)
    monkeypatch.setattr(Handler, "_send_json", late)


def _press(ui, *buttons):
    """One after the other, faster than any answer"""
    ui.evaluate("(ids) => ids.forEach((id) => document.querySelector(id).click())", list(buttons))


TURN = "#btn-rotate-right"


@browser_test
@pytest.mark.parametrize("drawer,button,turns", [
    ("", "#btn-primary-cta", 1), ("", "#btn-primary-cta", 3), ("watermark", "#btn-run-watermark", 1), ("watermark", "#btn-run-watermark", 3),
    ("header-footer", "#btn-run-hf", 1), ("compress", "#btn-run-compress", 1), ("crop-resize", "#btn-run-resize", 1)])
def test_a_button_right_after_a_turn_waits_for_it(tmp_path, slow_turns, drawer, button, turns):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf")) as app:
        window, ui = Window(app), app.page
        fit(ui)
        window.paste()
        if drawer:
            ui.click(f'#tool-rail-list [data-open-drawer="{drawer}"]')
            if drawer == "watermark":
                ui.fill("#wm-text", "X")
            _press(ui, *[TURN] * turns, button)
            expect(ui.locator("#loading-overlay")).to_be_hidden(timeout=30000)
            assert len(window.session.get_state()["history"]) > 1 + turns
            window.save(tmp_path / "out.pdf")
        else:
            with ui.expect_download() as download:
                _press(ui, *[TURN] * turns, button)
            download.value.save_as(tmp_path / "out.pdf")
        window.turn = 90 * turns
        window.check(picture(tmp_path / "out.pdf"))
        assert not app.errors


@browser_test
@pytest.mark.parametrize("arrived", [False, True])
def test_nothing_is_saved_or_done_after_a_turn_that_failed(tmp_path, arrived):
    """The server may have turned the page although the window was told otherwise. Then the page is shown as it is."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf")) as app:
        window, ui = Window(app), app.page
        fit(ui)
        window.paste()
        ui.click('#tool-rail-list [data-open-drawer="watermark"]')
        ui.fill("#wm-text", "X")
        asked = []
        ui.on("request", lambda r: asked.append(r.url) if r.url.endswith(("/save", "/watermark")) else None)

        def refuse(route):
            if arrived:
                route.fetch()
            route.fulfill(status=500, json={"error": "頁面無法旋轉"})
        for button in ("#btn-primary-cta", "#btn-run-watermark"):
            ui.route("**/api/doc/rotate", refuse, times=1)
            _press(ui, TURN, button)
            expect(ui.locator(".toast", has_text="頁面旋轉沒有完成").last).to_be_visible()
            expect(ui.locator("#loading-overlay")).to_be_hidden()
            assert not asked
            window.turn += 90 * arrived
            ui.evaluate("document.querySelectorAll('.toast').forEach((e) => e.remove())")
            window.check(window.seen())
        window.check(picture(window.save(tmp_path / "out.pdf")))
        assert len(asked) == 1


@browser_test
def test_turns_are_not_lost_when_the_document_is_left_or_a_step_is_taken_back(tmp_path, slow_turns):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "b.pdf"), sheet(tmp_path / "a.pdf")) as app:
        window, ui = Window(app), app.page
        first = window.session
        tab = '.doc-tab[data-tab-id="{}"] .doc-tab-title'.format
        ids = {session.doc_name: key for key, session in app.server.app_state.tabs.items()}
        fit(ui)
        window.paste()
        # Three turns, then another document at once
        _press(ui, TURN, TURN, TURN, tab(ids["b.pdf"]))
        assert until(lambda: window.session is not first)
        assert first.pages[0]["rotation"] == 270 and window.session.pages[0]["rotation"] == 0
        expect(ui.locator("#status-save")).not_to_contain_text("尚未儲存")
        ui.click(tab(ids["a.pdf"]))
        expect(ui.locator("#status-save")).to_contain_text("尚未儲存")  # Only this document has been changed.
        window.turn = 270
        window.check(window.seen())
        # The turn is the last step, also before its answer is there. The picture stays.
        _press(ui, TURN, "#btn-undo")
        assert until(lambda: len(first.get_state()["history"]) == 5 and first.get_state()["history_index"] == 3)
        expect(ui.locator(".thumb-item").first).to_contain_text("270°")
        window.check(window.seen())
        # Closing right after a turn asks for the document that has just been changed.
        ui.click(tab(ids["b.pdf"]))
        expect(ui.locator("#status-save")).not_to_contain_text("尚未儲存")
        _press(ui, TURN, f'.doc-tab[data-tab-id="{ids["b.pdf"]}"] .tab-close')
        expect(ui.locator("#close-tab-dirty-warn")).to_be_visible()
        assert window.session.pages[0]["rotation"] == 90
        assert not app.errors


@browser_test
def test_turns_after_text_was_changed_reach_the_new_pages(tmp_path, slow_turns):
    """The first turn writes the changed line into the PDF, which gives the pages new ids."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw, App(pw, sheet(tmp_path / "a.pdf")) as app:
        window, ui = Window(app), app.page
        fit(ui)
        window.change_line()
        window.paste()
        with ui.expect_download() as download:
            _press(ui, TURN, TURN, "#btn-primary-cta")
        download.value.save_as(tmp_path / "out.pdf")
        window.turn = 180
        window.check(picture(tmp_path / "out.pdf"))
        assert NEW in text_of(tmp_path / "out.pdf")
        assert not app.errors


@browser_test
@pytest.mark.parametrize("rotate,look,scan", [(90, 0, False), (180, 0, False), (0, 270, False), (180, 90, False), (0, 90, True)])
def test_text_is_selected_and_marked_where_it_is_seen(tmp_path, rotate, look, scan):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import ocr_pdf_to_searchable

    path = sheet(tmp_path / "a.pdf", rotate=rotate, look=look, scan=scan)
    if scan:
        ocr_pdf_to_searchable(path, path := tmp_path / "b.pdf")
    with sync_playwright() as pw, App(pw, path) as app:
        window, ui = Window(app, look), app.page
        fit(ui)
        for turn in (0, 90):
            if turn:
                window.rotate()
            line = ui.locator(".reader-text .reader-line", has_text=LINE)
            expect(line).to_have_count(1)
            box, sheet_at = at_rest(line), window.settled()
            at = [(box[a] + box[b] / 2 - sheet_at[a]) / sheet_at[b] for a, b in (("x", "width"), ("y", "height"))]
            assert math.dist(at, turned(0.3695, 0.345, look + turn)) < 0.02, at
            # From the first letter to the last one, in the direction of the text
            long, across = ("height", "width") if (look + turn) % 180 else ("width", "height")
            assert box[long] > 6 * box[across]
            x0, y0, x1, y1 = box["x"] + 2, box["y"] + 2, box["x"] + box["width"] - 2, box["y"] + box["height"] - 2
            ends = {0: ((x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)), 90: (((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)),
                    180: ((x1, (y0 + y1) / 2), (x0, (y0 + y1) / 2)), 270: (((x0 + x1) / 2, y1), ((x0 + x1) / 2, y0))}[(look + turn) % 360]
            ui.mouse.move(*ends[0])
            ui.mouse.down()
            ui.mouse.move(*ends[1], steps=8)
            ui.mouse.up()
            assert until(lambda: ui.evaluate("getSelection().toString()").strip() == LINE), ui.evaluate("getSelection().toString()")
        ui.click("#selection-bar [data-mark=highlight]")
        expect(ui.locator("#selection-bar")).to_be_hidden()
        ui.keyboard.press("Escape")
        plain, marked = picture(path), picture(window.save(tmp_path / "out.pdf"))
        y, x = np.nonzero((np.rot90(plain, -1).min(axis=2) > 250) & (marked.min(axis=2) < 190) & (marked.max(axis=2) > 220))
        at = (x.min() + x.max()) / 2 / marked.shape[1], (y.min() + y.max()) / 2 / marked.shape[0]
        assert len(x) > 200 and math.dist(at, turned(0.3695, 0.345, look + 90)) < 0.025, at
        assert not app.errors
