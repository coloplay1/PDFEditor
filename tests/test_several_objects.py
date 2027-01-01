"""Several objects at once: selecting, moving, lining up, what lies on top, and locks

What can be seen in the finished pages is looked at, not only the numbers of the window.
"""
import base64
import io
import re

import numpy as np
import pypdf
import pytest
from PIL import Image

from tests.drawing_steps import PASTE, printed_page, shot
from tests.pdfium_guard import picture
from tests.test_drawn_pages import blank, count, document, drag
from tests.test_picture_pages import as_shown, items, leave
from tests.test_speech import App, browser_test
from tests.until import at_rest, until

RED, GREEN, BLUE = "#ff8080", "#80e080", "#80a0ff"


def plain_dragging(page):
    page.evaluate("document.querySelector('#chk-snap-objects').click()")


def undo_steps(page):
    return page.evaluate("document.querySelectorAll('#edit-history button').length")


def chosen(page):
    return page.locator(".chosen-frame").count() or page.locator(".overlay-draft-item.selected, .shape-frame, .lock-mark.selected").count()


def paste(page, *pictures):
    for size, color in pictures:
        n = count(page)
        page.evaluate(PASTE, shot(*size, color))
        assert until(lambda: count(page) == n + 1)


def put(page, moves):
    """Objects at places of the page, in its shares, as if they had been dragged there one by one"""
    boxes = page.locator(".overlay-draft-item, .shape-hit")
    for n, (nx, ny) in enumerate(moves):
        if nx is None:
            continue
        sheet, box = page.locator(".page-overlay-layer").first.bounding_box(), boxes.nth(n).bounding_box()
        drag(page, None, (box["x"] + 12, box["y"] + box["height"] - 12), (sheet["x"] + nx * sheet["width"] + 12, sheet["y"] + ny * sheet["height"] + box["height"] - 12))
    leave(page)


def frame_all(page, sheet, start=(0.004, 0.004), end=(0.99, 0.985), keys=()):
    for key in keys:
        page.keyboard.down(key)
    drag(page, None, (sheet["x"] + start[0] * sheet["width"], sheet["y"] + start[1] * sheet["height"]),
         (sheet["x"] + end[0] * sheet["width"], sheet["y"] + end[1] * sheet["height"]))
    for key in keys:
        page.keyboard.up(key)


def places(page):
    return [(round(i["nx"], 4), round(i["ny"], 4)) if "nx" in i else tuple(round(v, 4) for v in i["points"][0]) for i in items(page)]


# --- Selecting ---------------------------------------------------------------

@browser_test
def test_selecting_changes_nothing(tmp_path):
    """Neither a step to undo nor something to save, whatever is selected and let go"""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        sheet = blank(page)
        paste(page, ((200, 80), RED), ((200, 80), GREEN), ((200, 80), BLUE))
        page.keyboard.press("Escape")
        with page.expect_download():
            page.keyboard.press("Control+s")
        saved, steps, before = page.locator("#status-save"), undo_steps(page), items(page)
        expect(saved).to_have_text("已儲存")

        def still(number):
            assert chosen(page) == number
            assert undo_steps(page) == steps and items(page) == before and page.evaluate("FoldPDFEditor.unsaved()") == 0
            expect(saved).to_have_text("已儲存")

        boxes = page.locator(".kind-image")
        boxes.nth(0).click()
        still(1)
        boxes.nth(1).click(modifiers=["Shift"])
        still(2)
        expect(page.locator("#object-count")).to_have_text("已選取 2 個")
        boxes.nth(2).click(modifiers=["Shift"])
        still(3)
        boxes.nth(0).click(modifiers=["Shift"])
        still(2)
        page.keyboard.press("Escape")
        still(0)
        expect(page.locator("#object-bar")).to_be_hidden()
        frame_all(page, sheet)
        still(3)
        page.mouse.click(sheet["x"] + 20, sheet["y"] + 600)  # On the free page
        still(0)
        boxes.nth(1).click()
        page.keyboard.press("Control+a")
        still(3)
        boxes.nth(1).click()  # One of several, without moving it: only this one
        still(1)
        # Only what is wholly inside the frame, and with Shift in addition to the others
        one = boxes.nth(0).bounding_box()
        page.keyboard.press("Escape")
        page.keyboard.down("Shift")
        drag(page, None, (one["x"] - 20, one["y"] - 10), (one["x"] + one["width"] + 20, one["y"] + one["height"] + 40))
        page.keyboard.up("Shift")
        still(1)
        assert not app.errors


@browser_test
def test_words_are_still_selected_by_dragging(tmp_path):
    """On a page with words a drag selects words, also when it begins beside them. The frame takes Shift there."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        page.locator("#zoom-select").select_option("fit-page")
        page.wait_for_selector(".reader-text span")
        sheet = at_rest(page.locator(".page-overlay-layer").first)
        paste(page, ((160, 60), RED), ((160, 60), GREEN))
        page.keyboard.press("Escape")
        words = page.locator(".reader-text span").first.bounding_box()
        for x in (words["x"] + 1, words["x"] - 30):  # On the words, and beside them
            drag(page, None, (x, words["y"] + words["height"] / 2), (words["x"] + words["width"] + 10, words["y"] + words["height"] / 2 + 1))
            assert page.evaluate("getSelection().toString().trim()"), x
            assert chosen(page) == 0
            page.keyboard.press("Escape")
            page.mouse.click(sheet["x"] + 15, sheet["y"] + 640)
        page.evaluate("getSelection().removeAllRanges()")
        frame_all(page, sheet, keys=["Shift"], start=(0.01, 0.01))
        assert chosen(page) == 2 and not page.evaluate("getSelection().toString()")
        assert not app.errors


# --- One action is one step ---------------------------------------------------

@browser_test
def test_whatever_is_done_with_several_is_one_step(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        plain_dragging(page)
        sheet = blank(page)
        paste(page, ((180, 60), RED), ((140, 60), GREEN), ((100, 60), BLUE))
        drag(page, "arrow", (sheet["x"] + 80, sheet["y"] + 400), (sheet["x"] + 180, sheet["y"] + 440))
        leave(page)
        put(page, [(0.1, 0.05), (0.2, 0.2), (0.3, 0.35)])
        start, steps = items(page), undo_steps(page)

        def once(act, check, number=4):
            nonlocal start
            frame_all(page, sheet)
            assert chosen(page) == number
            act()
            assert until(lambda: items(page) != start), act
            after = items(page)
            check(after)
            assert undo_steps(page) == steps + 1
            page.click("#btn-undo")
            assert until(lambda: items(page) == start), act
            page.click("#btn-redo")
            assert until(lambda: items(page) == after), act
            page.click("#btn-undo")
            until(lambda: items(page) == start)
            page.keyboard.press("Escape")
            page.keyboard.press("Escape")

        def moved_alike(after):
            assert len(after) == 4
            ways = {(round(a[0] - b[0], 3), round(a[1] - b[1], 3)) for a, b in zip(places(page), [(i["nx"], i["ny"]) if "nx" in i else i["points"][0] for i in start])}
            assert len(ways) == 1 and ways != {(0, 0)}, ways

        def pull(*keys):
            box = page.locator(".kind-image").nth(1).bounding_box()
            for key in keys:
                page.keyboard.down(key)
            drag(page, None, (box["x"] + 20, box["y"] + 20), (box["x"] + 70, box["y"] + 60))
            for key in keys:
                page.keyboard.up(key)

        once(pull, moved_alike)
        once(lambda: [page.keyboard.press("Shift+ArrowDown") for _ in range(3)], moved_alike)
        once(lambda: pull("Control"), lambda after: (len(after) == 8) or pytest.fail(str(len(after))))
        once(lambda: page.keyboard.press("Control+d"), lambda after: (len(after) == 8) or pytest.fail(str(len(after))))
        once(lambda: page.keyboard.press("Delete"), lambda after: after == [] or pytest.fail(str(after)))
        lefts = lambda after: [min(i["nx"], 1) if "nx" in i else min(p[0] for p in i["points"]) for i in after]  # noqa: E731
        once(lambda: page.click("[data-align=left]"), lambda after: max(lefts(after)) - min(lefts(after)) < 1e-6 or pytest.fail(str(lefts(after))))

        def bottoms(after):
            feet = [i["ny"] + i["nh"] if "nh" in i else max(p[1] for p in i["points"]) for i in after]
            assert max(feet) - min(feet) < 1e-6
        once(lambda: page.click("[data-align=bottom]"), bottoms)
        # Nothing leaves the page, however far they are pulled. They keep their places to each other.
        frame_all(page, sheet)
        box = page.locator(".kind-image").first.bounding_box()
        drag(page, None, (box["x"] + 20, box["y"] + 20), (sheet["x"] - 40, sheet["y"] - 60))
        after = items(page)
        assert min(lefts(after)) == pytest.approx(0, abs=1e-6)
        assert after[1]["nx"] - after[0]["nx"] == pytest.approx(start[1]["nx"] - start[0]["nx"], abs=1e-6)
        assert not app.errors


@browser_test
def test_several_are_copied_to_a_page_of_another_size(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf"), document(tmp_path / "b.pdf", 1, (1191, 842))) as app:
        page, tabs = app.page, app.page.locator(".doc-tab[data-tab-id]")
        tabs.nth(0).click()
        page.locator("#zoom-select").select_option("fit-page")
        at_rest(page.locator(".page-overlay-layer").first)
        paste(page, ((180, 90), RED), ((120, 60), GREEN))
        plain_dragging(page)
        page.keyboard.press("Control+a")
        assert chosen(page) == 2
        one, two = items(page)
        page.keyboard.press("Control+x")
        assert count(page) == 0
        tabs.nth(1).click()
        page.wait_for_function("document.querySelectorAll('.doc-tab')[document.querySelectorAll('.doc-tab').length - 1].classList.contains('active')")
        at_rest(page.locator(".page-overlay-layer").first)
        page.keyboard.press("Control+v")
        assert until(lambda: count(page) == 2) and chosen(page) == 2
        a, b = items(page)
        for old, new in ((one, a), (two, b)):  # The same size on paper, and as far from each other
            assert new["nw"] * 1191 == pytest.approx(old["nw"] * 595, abs=0.5) and new["nh"] * 842 == pytest.approx(old["nh"] * 842, abs=0.5)
        assert (b["ny"] - a["ny"]) * 842 == pytest.approx((two["ny"] - one["ny"]) * 842, abs=0.5)
        page.click("#btn-undo")
        assert until(lambda: count(page) == 0)
        assert not app.errors


def to_tab(page, n):
    page.locator(".doc-tab[data-tab-id]").nth(n).click()
    page.wait_for_function("n => document.querySelectorAll('.doc-tab[data-tab-id]')[n].classList.contains('active')", arg=n)
    page.locator("#zoom-select").select_option("fit-page")
    return at_rest(page.locator(".page-overlay-layer").first)


def saved(page, path):
    with page.expect_download() as download:
        page.keyboard.press("Control+s")
    download.value.save_as(path)
    return np.asarray(picture(path)).astype(int)


def seen_box(image, color):
    """Where a color is on the page, in its shares: left, top, right, bottom"""
    rgb = np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)])
    rows, columns = np.nonzero(np.abs(image - rgb).max(axis=2) < 10)
    assert len(rows), color
    high, wide = image.shape[:2]
    return columns.min() / wide, rows.min() / high, (columns.max() + 1) / wide, (rows.max() + 1) / high


@browser_test
@pytest.mark.parametrize("several,turns", [(True, 0), (False, 0), (True, 1)])
def test_what_is_larger_than_the_page_is_pasted_smaller_or_not_at_all(tmp_path, several, turns):
    """Two large pictures from A4 reached over the edges of A5. A single one was pressed together to its width."""
    from playwright.sync_api import expect, sync_playwright

    wide, high = (419.53, 595.28)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a5.pdf", 1, (wide, high))) as app:
        page, ask = app.page, app.page.locator("#app-confirm-dialog")
        for n in range(turns):
            page.click("#btn-rotate-right")
            assert until(lambda: app.server.app_state.session.pages[0]["rotation"] == 90 * (n + 1))
            wide, high = high, wide
        blank(page)
        paste(page, ((1920, 1080), RED), *([((1920, 1080), BLUE)] if several else []))
        page.keyboard.press("Control+a")
        number = 2 if several else 1
        page.keyboard.press("Control+c")
        to_tab(page, 0)
        before = undo_steps(page)
        page.keyboard.press("Control+v")
        expect(ask).to_be_visible()
        expect(ask).to_contain_text("超出頁面")
        page.keyboard.press("Escape")
        expect(ask).to_be_hidden()
        assert count(page) == 0 and undo_steps(page) == before  # Nothing was done.
        page.keyboard.press("Control+v")
        page.click("#app-confirm-ok")
        assert until(lambda: count(page) == number) and undo_steps(page) == before + 1
        image = saved(page, tmp_path / "small.pdf")
        boxes = [seen_box(image, color) for color in ([RED, BLUE] if several else [RED])]
        for left, top, right, bottom in boxes:
            assert left > 0.02 and top > 0.02 and right < 0.98 and bottom < 0.98, boxes  # Whole, and where it can be printed
            assert (right - left) * wide / ((bottom - top) * high) == pytest.approx(16 / 9, rel=0.02), boxes
        if several:
            (_, _, _, end), (_, start, _, _) = boxes
            assert start > end and boxes[0][2] - boxes[0][0] == pytest.approx(boxes[1][2] - boxes[1][0], abs=0.005)
        page.click("#btn-undo")
        assert until(lambda: count(page) == 0)
        # There is room for it on the sheet it came from: nothing is asked, and it keeps its size.
        to_tab(page, 1)
        page.keyboard.press("Control+v")
        assert until(lambda: count(page) == 2 * number)
        assert not ask.is_visible() and items(page)[-1]["nw"] == pytest.approx(items(page)[0]["nw"], abs=1e-6)


@browser_test
def test_words_and_lines_get_smaller_together_with_pictures(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a5.pdf", 1, (419.53, 595.28))) as app:
        page = app.page
        sheet = blank(page)
        paste(page, ((1920, 1080), RED))
        leave(page)
        at = lambda x, y: (sheet["x"] + x * sheet["width"], sheet["y"] + y * sheet["height"])  # noqa: E731
        page.mouse.dblclick(*at(0.12, 0.6))
        expect(page.locator(".inline-textbox-input")).to_be_focused()
        page.keyboard.insert_text("步驟一　確認設備連線，再按下設定。\n第二行")
        page.keyboard.press("Control+Enter")
        leave(page)
        drag(page, "arrow", at(0.2, 0.9), at(0.8, 0.75))
        leave(page)
        page.locator(".kind-image").click()
        page.keyboard.press("Control+a")
        assert chosen(page) == 3
        old = items(page)
        page.keyboard.press("Control+c")
        to_tab(page, 0)
        page.keyboard.press("Control+v")
        page.click("#app-confirm-ok")
        assert until(lambda: count(page) == 3)
        new = items(page)
        share = new[0]["nw"] * 419.53 / (old[0]["nw"] * 595.28)
        assert 0.6 < share < 0.8
        words, arrow = [next(i for i in new if t in i) for t in ("lines", "points")]
        words_were, arrow_was = [next(i for i in old if t in i) for t in ("lines", "points")]
        assert words["font_size"] == pytest.approx(words_were["font_size"] * share, rel=0.02)
        assert words["lines"] == words_were["lines"]  # They break where they did.
        assert arrow["stroke_width"] == pytest.approx(max(0.8, arrow_was["stroke_width"] * share), rel=0.02)
        # As far from each other as before, in the same share
        far = lambda a, b, w, h: ((b["points"][0][0] - a["nx"]) * w, (b["points"][0][1] - a["ny"]) * h)  # noqa: E731
        for now, then in zip(far(words, arrow, 419.53, 595.28), far(words_were, arrow_was, 595.28, 841.89)):
            assert now == pytest.approx(then * share, abs=2.5)
        saved(page, tmp_path / "small.pdf")
        assert "確認設備連線" in pypdf.PdfReader(tmp_path / "small.pdf").pages[0].extract_text()
        assert not app.errors


# --- Lines to snap to -----------------------------------------------------------

@browser_test
@pytest.mark.parametrize("zoom,dpr", [("50%", 1), ("100%", 1.25), ("200%", 1), ("100%", 1.5)])
def test_objects_snap_as_near_as_so_many_pixels_at_every_zoom(tmp_path, zoom, dpr):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        if dpr != 1:
            app.context.close()
            app.context = app.browser.new_context(viewport={"width": 1400, "height": 820}, device_scale_factor=dpr)
            app.page = app.context.new_page()
            app.page.goto(app.server.start())
            app.page.wait_for_selector(".reader-page-item img[data-loaded='1']")
        page = app.page
        blank(page)
        page.locator("#zoom-select").select_option(label=zoom)
        layer = page.locator(".page-overlay-layer").first
        at_rest(layer)
        paste(page, ((320, 60), RED), ((90, 50), GREEN))
        page.keyboard.press("Escape")
        first, second = page.locator(".kind-image").nth(0), page.locator(".kind-image").nth(1)

        def left_after(away, *keys):
            """How far its left side is from the other one after letting it go so many pixels beside it"""
            a, b = first.bounding_box(), second.bounding_box()
            x, y = b["x"] + 20, b["y"] + 20
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 37, y + 3)
            for key in keys:
                page.keyboard.down(key)
            page.mouse.move(x + a["x"] - b["x"] + away, y + 14, steps=3)
            seen = page.locator(".snap-line.is-upright").count()
            page.mouse.up()
            for key in keys:
                page.keyboard.up(key)
            assert page.locator(".snap-line").count() == 0
            return second.bounding_box()["x"] - first.bounding_box()["x"], seen

        way, seen = left_after(5)
        assert way == pytest.approx(0, abs=0.6) and seen
        assert left_after(-5)[0] == pytest.approx(0, abs=0.6)
        way, seen = left_after(8.5)
        assert way == pytest.approx(8.5, abs=1)
        assert left_after(5, "Alt") == (pytest.approx(5, abs=0.8), 0)
        page.evaluate("document.querySelector('#chk-snap-objects').click()")  # In the settings
        assert left_after(5) == (pytest.approx(5, abs=0.8), 0)
        assert until(lambda: app.server.app_state.workspace.prefs.get("snapObjects") is False)
        page.evaluate("document.querySelector('#chk-snap-objects').click()")
        # A corner that is pulled snaps as well, and the picture keeps its shape.
        left_after(0)
        second.click()
        grip = at_rest(second.locator(".draft-resize-handle"))
        a, b = first.bounding_box(), second.bounding_box()
        middle = (grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
        far = a["x"] + a["width"] - b["x"] - b["width"] - 4
        drag(page, None, middle, (middle[0] + far, middle[1] + far * 50 / 90))
        a, b = first.bounding_box(), second.bounding_box()
        assert b["x"] + b["width"] == pytest.approx(a["x"] + a["width"], abs=0.7)
        assert b["width"] / b["height"] == pytest.approx(90 / 50, rel=0.02)
        assert not app.errors


# --- What lies on top -------------------------------------------------------------

def color_at(image, nx, ny):
    pixel = np.asarray(image)[int(ny * len(image)), int(nx * image.shape[1])]
    names = {name: [int(value[n:n + 2], 16) for n in (1, 3, 5)] for name, value in (("red", RED), ("green", GREEN), ("blue", BLUE), ("black", "#000000"))}
    return min(names, key=lambda name: np.abs(np.array(names[name]) - pixel).max())


@browser_test
def test_the_order_is_the_same_everywhere(tmp_path):
    """On the page, in the small picture of it, saved, printed and exported"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, session = app.page, app.server.app_state.session
        blank(page)
        plain_dragging(page)
        paste(page, ((170, 170), RED), ((170, 170), GREEN), ((170, 170), BLUE))
        put(page, [(0.1, 0.1), (0.2, 0.15), (0.3, 0.2)])
        session = app.server.app_state.session
        a, b, c = items(page)
        spot = ((c["nx"] + a["nx"] + a["nw"]) / 2, (c["ny"] + a["ny"] + a["nh"]) / 2)  # Where all three are
        boxes = {name: page.locator(".kind-image").nth(n).get_attribute("data-id") for n, name in enumerate(("red", "green", "blue"))}

        def look():
            page.locator("body").evaluate("() => window.focus()")
            page.keyboard.press("Escape")
            sheet = page.locator(".page-overlay-layer").first.bounding_box()
            clip = {"x": sheet["x"] + spot[0] * sheet["width"] - 2, "y": sheet["y"] + spot[1] * sheet["height"] - 2, "width": 4, "height": 4}
            seen = {color_at(np.asarray(Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")).astype(int), 0.5, 0.5)}
            with page.expect_download() as download:
                page.click("#btn-top-save")  # The print view has the keyboard after printing.
            download.value.save_as(tmp_path / "o.pdf")
            seen.add(color_at(np.asarray(picture(tmp_path / "o.pdf")).astype(int), *spot))
            seen.add(color_at(printed_page(page), *spot))
            seen.add(color_at(as_shown(app, page.evaluate("FoldPDFEditor.annotationPayload()"))[0], *spot))
            assert len(seen) == 1, seen
            return seen.pop()

        def choose(*names):
            page.locator("body").evaluate("() => window.focus()")
            page.keyboard.press("Escape")
            for n, name in enumerate(names):
                box = page.locator(f'.overlay-draft-item[data-id="{boxes[name]}"]').bounding_box()
                corner = {"red": (4, 4), "green": (box["width"] - 6, 24), "blue": (box["width"] - 6, box["height"] - 6)}[name]
                page.keyboard.down("Shift") if n else None
                page.mouse.click(box["x"] + corner[0], box["y"] + corner[1])
                page.keyboard.up("Shift") if n else None

        assert look() == "blue"
        choose("blue")
        page.keyboard.press("Control+[")
        assert look() == "green"
        choose("blue")
        page.keyboard.press("Control+Shift+[")
        assert look() == "green"
        choose("red")
        page.keyboard.press("Control+]")
        assert look() == "red"
        steps = undo_steps(page)
        page.keyboard.press("Control+]")  # It is on top already.
        choose("red")
        page.keyboard.press("Control+Shift+]")
        assert undo_steps(page) == steps
        choose("red", "green")
        page.locator("[data-object=layers]").click()
        page.get_by_role("menuitem", name="移到最下層").click()
        assert undo_steps(page) == steps + 1 and look() == "blue"
        page.click("#btn-undo")
        assert look() == "red"
        assert not app.errors


@browser_test
def test_changed_words_stay_below_and_what_is_blacked_out_on_top(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        page.locator("#zoom-select").select_option("fit-page")
        page.wait_for_selector(".reader-text span")
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        page.locator(".overlay-text-block").first.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("Changed")
        page.keyboard.press("Enter")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        assert until(lambda: count(page) == 1)
        paste(page, ((200, 120), RED), ((200, 120), GREEN))
        for keys in ("Control+Shift+[", "Control+["):
            page.keyboard.press(keys)
        kinds = page.evaluate("FoldPDFEditor.recoverySnapshot(document.querySelector('.doc-tab.active').dataset.tabId).drafts.map((d) => d.type)")
        assert kinds[0] == "text_edit"  # Still the first, and drawn before the others
        assert page.evaluate("[...document.querySelectorAll('.page-overlay-layer .overlay-draft-item')].map((e) => e.classList.contains('kind-text_edit'))") == [True, False, False]
        # What is marked to be blacked out covers everything, also a picture that is brought to the front.
        drawn = page.evaluate("""() => { const layer = document.querySelector('.page-overlay-layer'); return layer.lastElementChild.className; }""")
        assert "kind-text_edit" not in drawn
        assert not app.errors


# --- Locks -----------------------------------------------------------------------

@browser_test
def test_a_locked_object_stays_until_it_is_unlocked(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        sheet = blank(page)
        paste(page, ((300, 200), RED), ((120, 60), GREEN))
        drag(page, "rect", (sheet["x"] + 60, sheet["y"] + 420), (sheet["x"] + 160, sheet["y"] + 480))
        leave(page)
        with page.expect_download():
            page.keyboard.press("Control+s")
        big = page.locator(".kind-image").first
        big.click(button="right", position={"x": 150, "y": 100})
        page.get_by_role("menuitem", name="鎖定").click()
        mark = page.locator(".lock-mark button")
        expect(mark).to_be_visible()
        expect(page.locator("#status-save")).to_have_text("已儲存")  # The file would be the same.
        before = items(page)

        def same():
            page.wait_for_timeout(60)
            assert items(page) == before

        box = big.bounding_box()
        big.click(position={"x": 150, "y": 100})
        for key in ("Delete", "ArrowDown", "Control+x", "Control+]"):
            page.keyboard.press(key)
            same()
        expect(page.locator(".overlay-draft-item.is-locked .draft-resize-handle")).to_have_count(0)
        # Dragging on it draws a frame, as on the page. It is not selected with the others.
        page.keyboard.press("Escape")
        drag(page, None, (box["x"] + 6, box["y"] + 40), (sheet["x"] + sheet["width"] - 10, sheet["y"] + 520))
        same()
        drag(page, None, (sheet["x"] + 5, sheet["y"] + 5), (sheet["x"] + sheet["width"] - 10, sheet["y"] + 520))
        assert chosen(page) == 2
        page.keyboard.press("Delete")
        assert until(lambda: count(page) == 1)
        page.click("#btn-undo")
        same()
        page.click('#edit-rail [data-canvas-tool="eraser"]')
        page.mouse.click(box["x"] + 100, box["y"] + 100)
        same()
        leave(page)
        # A text box or an arrow can be put on it.
        drag(page, "arrow", (box["x"] + 40, box["y"] + 60), (box["x"] + 140, box["y"] + 120))
        leave(page)
        assert count(page) == 4
        page.click("#btn-undo")
        # Its lock opens it.
        mark.click()
        expect(mark).to_have_count(0)
        drag(page, None, (box["x"] + 150, box["y"] + 100), (box["x"] + 150, box["y"] + 160))
        assert items(page)[0]["ny"] > before[0]["ny"]
        # Locking is a step like any other, and a copy is free.
        page.click("#btn-undo")
        page.click("#btn-undo")
        expect(mark).to_have_count(1)
        big.click(position={"x": 150, "y": 100})
        page.keyboard.press("Control+d")
        assert until(lambda: count(page) == 4)
        expect(mark).to_have_count(1)
        assert not app.errors


# --- Ctrl+D, two clicks, and pictures that are there more than once --------------------

@browser_test
def test_ctrl_d_copies_objects_and_otherwise_tells_about_the_document(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, info = app.page, app.page.locator("#doc-info")
        sheet = blank(page)
        page.keyboard.press("Control+d")
        expect(info).to_be_visible()
        page.keyboard.press("Escape")
        expect(info).to_be_hidden()
        paste(page, ((900, 500), RED))
        for n in range(2, 12):
            page.keyboard.press("Control+d")
            assert until(lambda: count(page) == n)
        all_of_them = items(page)
        ways = {(round((b["nx"] - a["nx"]) * 595.28), round((b["ny"] - a["ny"]) * 841.89)) for a, b in zip(all_of_them, all_of_them[1:])}
        assert (14, 14) in ways and all(0 <= x <= 14 and 0 < y <= 14 for x, y in ways), ways  # Along the edge once they are there
        # One picture in the window and in the file, however often it is there and however many steps can be undone
        assert page.evaluate("""() => { const { drafts } = FoldPDFEditor.recoverySnapshot(document.querySelector('.doc-tab.active').dataset.tabId);
            return new Set(drafts.map((d) => FoldPDFEditor.pictureId(d.image_base64))).size; }""") == 1
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
        download.value.save_as(tmp_path / "many.pdf")
        page.keyboard.press("Escape")
        found = {id(obj.get_object()): obj.get_object() for obj in pypdf.PdfReader(tmp_path / "many.pdf").pages[0]["/Resources"]["/XObject"].values()}

        def pictures(objects, seen):
            for obj in objects:
                if obj.get("/Subtype") == "/Image":
                    seen.add(obj.indirect_reference.idnum if obj.indirect_reference else id(obj))
                inner = (obj.get("/Resources") or {}).get("/XObject") or {}
                pictures([value.get_object() for value in inner.values()], seen)
            return seen
        assert len(pictures(found.values(), set())) == 1
        # Nothing is selected: about the document again. While writing, the text box keeps its keys.
        page.keyboard.press("Control+d")
        expect(info).to_be_visible()
        page.keyboard.press("Escape")
        page.keyboard.press("Control+z")
        number = count(page)
        drag(page, "textbox", (sheet["x"] + 40, sheet["y"] + 560), (sheet["x"] + 300, sheet["y"] + 600))
        page.keyboard.type("文字")
        page.keyboard.press("Control+a")
        page.keyboard.press("Control+d")
        page.keyboard.press("Escape")
        page.keyboard.press("Control+Enter") if page.locator(".inline-textbox-input").count() else None
        assert count(page) == number + 1
        assert not app.errors


@browser_test
def test_copies_of_a_picture_are_sent_once(tmp_path):
    """With a few large pictures copied some times the window ran out of memory while it saved, because every copy went along
    with the whole picture. More than 250 MB in one go are refused, so nothing could have been saved then."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, sizes = app.page, []
        page.on("request", lambda r: sizes.append((r.url.split("/api/")[-1], len(r.post_data or ""))) if r.method == "POST" else None)
        blank(page)
        noise = Image.fromarray(np.random.default_rng(1).integers(0, 255, (500, 700, 3), dtype=np.uint8))
        packed = io.BytesIO()
        noise.save(packed, "PNG")
        page.evaluate(PASTE, base64.b64encode(packed.getvalue()).decode())
        assert until(lambda: count(page) == 1)
        for n in range(2, 13):
            page.keyboard.press("Control+d")
            assert until(lambda: count(page) == n)
        page.wait_for_timeout(1500)  # The small pages are drawn anew.
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
        download.value.save_as(tmp_path / "many.pdf")
        one = len(packed.getvalue()) * 4 / 3
        largest = {name: max(size for n, size in sizes if n == name) for name, _size in sizes}
        assert max(largest.values()) > one and all(size < 1.1 * one for size in largest.values()), (one, largest)
        assert (tmp_path / "many.pdf").stat().st_size < 1.5 * len(packed.getvalue())
        assert app.errors == []


def test_a_picture_that_was_not_sent_is_refused():
    from foldpdf.pdf_engine import PDFEngineError
    from foldpdf.server import _with_pictures

    body = {"annotations": [{"image_base64": {"shared": 0}}, {"image_base64": {"shared": 0}, "nx": 1}], "wanted": {"annotations": [{"image_base64": {"shared": 1}}]}}
    whole = _with_pictures({"shared_pictures": ["first", "second"], "body": body})
    assert [a["image_base64"] for a in whole["annotations"]] == ["first", "first"] and whole["wanted"]["annotations"][0]["image_base64"] == "second"
    assert _with_pictures({"annotations": [{"image_base64": "data"}]}) == {"annotations": [{"image_base64": "data"}]}
    for number in (1, -1, "0", None):
        with pytest.raises(PDFEngineError):
            _with_pictures({"shared_pictures": ["first"], "body": {"annotations": [{"image_base64": {"shared": number}}]}})


@browser_test
def test_two_clicks_on_an_empty_sheet_begin_a_text_box(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, field = app.page, app.page.locator(".inline-textbox-input")
        page.locator("#zoom-select").select_option("fit-page")
        sheet = at_rest(page.locator(".page-overlay-layer").first)
        page.mouse.dblclick(sheet["x"] + 200, sheet["y"] + 500)  # Not on a page that has something
        page.wait_for_timeout(200)
        expect(field).to_have_count(0)
        sheet = blank(page)
        steps = undo_steps(page)
        page.mouse.dblclick(sheet["x"] + 120, sheet["y"] + 200)
        expect(field).to_be_focused()
        page.keyboard.press("Escape")
        assert count(page) == 0 and undo_steps(page) == steps
        page.mouse.dblclick(sheet["x"] + 120, sheet["y"] + 200)
        expect(field).to_be_focused()
        page.mouse.click(sheet["x"] + 300, sheet["y"] + 500)  # Beside it, without having written anything
        expect(field).to_have_count(0)
        assert count(page) == 0 and undo_steps(page) == steps
        page.mouse.dblclick(sheet["x"] + 120, sheet["y"] + 200)
        page.keyboard.type("步驟一")
        page.keyboard.press("Control+Enter")
        [box] = items(page)
        assert box["text"] == "步驟一" and undo_steps(page) == steps + 1
        assert box["nx"] * sheet["width"] == pytest.approx(120, abs=8) and box["ny"] * sheet["height"] == pytest.approx(190, abs=14)
        page.locator(".kind-textbox").dblclick()  # On the box itself it goes on with this one.
        expect(field).to_have_value("步驟一")
        page.keyboard.press("Control+Enter")
        assert count(page) == 1
        paste(page, ((200, 80), RED))
        page.locator(".kind-image").dblclick()
        page.wait_for_timeout(150)
        assert count(page) == 2
        assert not app.errors


@browser_test
def test_a_note_that_is_too_long_tells(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from tests.test_on_the_page import LINES, lines_seen, pages_of

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask = app.page, app.page.locator("#app-confirm-dialog")
        sheet = blank(page)

        def note(words):
            page.click('#edit-rail [data-canvas-tool="note"]')
            place = at_rest(page.locator(".page-overlay-layer").first)
            page.mouse.click(place["x"] + 100, place["y"] + 300)
            page.locator("#te-modal-text").fill(words)
            page.click("#btn-te-confirm") if page.locator("#btn-te-confirm").count() else page.get_by_role("button", name=re.compile("確定加入|套用|確定")).last.click()
            leave(page)

        note("\n".join(LINES.split("\n")[:30]))
        [short] = items(page)
        assert short["ny"] < 0.7  # It is moved up, so that all of it is on the page.
        expect(page.locator(".too-long-flag")).to_have_count(0)
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
        download.value.save_as(tmp_path / "short.pdf")
        assert len(lines_seen(pages_of(tmp_path / "short.pdf")[0], short["nx"] + 0.015, short["nx"] + short["nw"] - 0.02)) == 30
        page.locator(".kind-note").click()
        page.keyboard.press("Delete")
        note(LINES)
        flag = page.locator(".too-long-flag")
        expect(flag).to_contain_text("行看不到")
        page.keyboard.press("Control+s")
        expect(ask).to_contain_text("便利貼超過一頁")
        page.click("#app-confirm-ok")
        expect(page.locator(".kind-note.selected")).to_have_count(1)
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
            page.click("#app-confirm-alt")
        download.value.save_as(tmp_path / "long.pdf")
        [long] = items(page)
        assert long["font_size"] >= 8
        expect(flag).to_have_count(0)
        assert len(lines_seen(pages_of(tmp_path / "long.pdf")[0], long["nx"] + 0.015, long["nx"] + long["nw"] - 0.02)) == 60
        assert sheet and not app.errors


# --- Pages that lie another way, other paper, and the right side of a split --------------

@browser_test
@pytest.mark.parametrize("turns", [1, 2, 3])
def test_several_on_a_turned_page(tmp_path, turns):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        blank(page)
        plain_dragging(page)
        paste(page, ((200, 80), RED), ((120, 90), GREEN))
        for n in range(turns):
            page.click("#btn-rotate-right")
            until(lambda: app.server.app_state.session.pages[0]["rotation"] == 90 * (n + 1))
        page.locator("#zoom-select").select_option(label="75%")
        layer = page.locator(".page-overlay-layer").first
        sheet = at_rest(layer)
        # One that is pasted now lies the other way. All of them do what is seen.
        paste(page, ((150, 60), BLUE))
        page.keyboard.press("Control+a")
        assert chosen(page) == 3
        boxes = page.locator(".kind-image")
        shown = lambda: [boxes.nth(n).bounding_box() for n in range(3)]  # noqa: E731
        before = shown()
        drag(page, None, (before[2]["x"] + 15, before[2]["y"] + 15), (before[2]["x"] + 45, before[2]["y"] + 35))
        after, now = shown(), layer.bounding_box()
        ways = {(round(b["x"] - now["x"] - a["x"] + sheet["x"]), round(b["y"] - now["y"] - a["y"] + sheet["y"])) for a, b in zip(before, after)}
        assert max(abs(x - 30) + abs(y - 20) for x, y in ways) <= 3, ways
        page.click("[data-align=top]")
        tops = [box["y"] for box in shown()]
        assert max(tops) - min(tops) < 1.5, tops
        page.click("[data-align=right]")
        rights = [box["x"] + box["width"] for box in shown()]
        assert max(rights) - min(rights) < 1.5, rights
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
        download.value.save_as(tmp_path / "t.pdf")
        image, sheet = np.asarray(picture(tmp_path / "t.pdf")).astype(int), layer.bounding_box()
        box = shown()[2]  # On top of the others
        middle = ((box["x"] + box["width"] / 2 - sheet["x"]) / sheet["width"], (box["y"] + box["height"] / 2 - sheet["y"]) / sheet["height"])
        assert color_at(image, *middle) == "blue"
        assert not app.errors


@browser_test
def test_a_menu_and_the_bar_reach_everything(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        blank(page)
        paste(page, ((200, 80), RED), ((200, 80), GREEN))
        first, menu = page.locator(".kind-image").first, page.locator("#pdf-context-menu")
        first.click(button="right")
        expect(menu).to_contain_text("快速複製一份")
        page.get_by_role("menuitem", name="對齊頁面").click()
        page.get_by_role("menuitem", name="靠右對齊").click()
        assert items(page)[0]["nx"] + items(page)[0]["nw"] == pytest.approx(1, abs=1e-6)
        page.locator(".kind-image.selected .draft-more-btn").click()
        page.get_by_role("menuitem", name="快速複製一份").click()
        assert until(lambda: count(page) == 3)
        page.locator(".kind-image").nth(1).click(modifiers=["Shift"])
        expect(page.locator("#object-count")).to_have_text("已選取 2 個")
        page.locator(".kind-image").nth(1).click(button="right")  # One of the selected: about all of them
        expect(menu).to_contain_text("已選取 2 個物件")
        page.get_by_role("menuitem", name="刪除").click()
        assert until(lambda: count(page) == 1)
        page.locator(".page-overlay-layer").first.evaluate("e => e.closest('.preview-canvas-wrap').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 600, clientY: 600 }))")
        expect(menu).to_contain_text("插入")  # The page has its own menu, as before.
        assert not app.errors


@browser_test
def test_several_on_the_right_side_of_a_split(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer
    from tests.test_editor_browser import _open_split

    server = FoldPDFServer()
    try:
        with sync_playwright() as playwright:
            browser, page, right = _open_split(playwright, server, tmp_path, [("alpha", 1), ("beta", 1)])
            for color in (RED, GREEN):
                right.locator("body").evaluate("(e, data) => (" + PASTE + ")(data)", shot(150, 60, color))
                page.wait_for_timeout(400)
            drawn = lambda: right.locator("body").evaluate("() => [...FoldPDFEditor.drawnByPage().values()].flat()")  # noqa: E731
            assert len(drawn()) == 2
            right.locator(".kind-image").first.click()
            right.locator(".kind-image").nth(1).click(modifiers=["Shift"])
            expect(right.locator("#object-count")).to_have_text("已選取 2 個")
            page.keyboard.press("Control+d")
            assert until(lambda: len(drawn()) == 4)
            expect(page.locator("#doc-info")).to_be_hidden()
            expect(right.locator("#doc-info")).to_be_hidden()
            page.click("#btn-undo")
            assert until(lambda: len(drawn()) == 2)
            # With the keyboard still in the main window, after a click on its bar above
            right.locator(".kind-image").first.click()
            page.locator("body").evaluate("() => { document.activeElement?.blur(); window.focus(); }")
            page.keyboard.press("Control+d")
            assert until(lambda: len(drawn()) == 3)
            assert count(page) == 0
            browser.close()
    finally:
        server.stop()
