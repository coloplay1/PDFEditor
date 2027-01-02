"""Cropping: how much can be cut off without losing anything, and the frame, the grid and the distances on the page"""
import re

import numpy as np
import pikepdf
import pytest
from PIL import Image, ImageDraw
from reportlab.pdfgen.canvas import Canvas

from foldpdf.crop_ops import SIDES, find_margins
from foldpdf.pdf_engine import OperationCancelled, PDFEngineError, crop_pdf_pages
from tests.test_speech import App, browser_test
from tests.until import at_rest, until

MM = 72 / 25.4


def boxes(path, *pages, size=(210, 297), form=None):
    """Pages with one outline each, given by its distance from the top, right, bottom and left side. None is an empty page."""
    c = Canvas(str(path), pagesize=(size[0] * MM, size[1] * MM))
    for page in pages:
        if page:
            top, right, bottom, left = page
            c.setLineWidth(0.3)
            c.rect(left * MM, bottom * MM, (size[0] - left - right) * MM, (size[1] - top - bottom) * MM)
        c.showPage()
    c.save()
    return path


def margins(path, *args, **more):
    found = find_margins(path, *args, **more)
    return [found[side] for side in SIDES]


def test_nothing_of_any_page_is_cut_off(tmp_path):
    path = boxes(tmp_path / "a.pdf", (57, 80, 40, 30), None, (70, 20, 90, 60))
    assert margins(path, [0], keep_mm=0) == pytest.approx([57, 80, 40, 30], abs=0.8)
    assert margins(path, keep_mm=0) == pytest.approx([57, 20, 40, 30], abs=0.8)  # The nearest of all pages, side by side
    assert all(a <= b for a, b in zip(margins(path, keep_mm=0), (57, 20, 40, 30)))
    assert margins(path, keep_mm=5) == pytest.approx([52, 15, 35, 25], abs=0.8)
    assert margins(path, keep_mm=30) == pytest.approx([27, 0, 10, 0], abs=0.8)
    assert find_margins(path)["blank"] == 1 and find_margins(path)["pages"] == 3
    with pytest.raises(PDFEngineError, match="空白"):
        find_margins(path, [1])
    with pytest.raises(PDFEngineError, match="頁碼"):
        find_margins(path, [5])


def test_every_page_has_margins_of_its_own(tmp_path):
    path = boxes(tmp_path / "a.pdf", (57, 80, 40, 30), None, (70, 20, 90, 60), (150, 100, 143, 105))
    each = find_margins(path, keep_mm=0)["each"]
    assert [row["page"] for row in each] == [1, 3, 4]
    assert [each[1][side] for side in SIDES] == pytest.approx([70, 20, 90, 60], abs=0.8)
    # Next to nothing on a page: it stays large enough, with what is on it inside.
    small = each[2]
    assert 297 - small["top"] - small["bottom"] >= 13 and 210 - small["left"] - small["right"] >= 13
    assert small["top"] <= 150 and small["bottom"] <= 143 and small["left"] <= 105 and small["right"] <= 100
    rows = {row["page"] - 1: tuple(row[side] for side in ("top", "bottom", "left", "right")) for row in each}
    assert crop_pdf_pages(path, tmp_path / "b.pdf", each=rows)["affected_pages"] == 3
    with pikepdf.open(tmp_path / "b.pdf") as pdf:
        sizes = [[float(page.mediabox[2] - page.mediabox[0]) / MM, float(page.mediabox[3] - page.mediabox[1]) / MM] for page in pdf.pages]
    assert sizes[0] == pytest.approx([100, 200], abs=1.6) and sizes[2] == pytest.approx([130, 137], abs=1.6)
    assert sizes[1] == pytest.approx([210, 297], abs=0.1)
    with pytest.raises(PDFEngineError):
        crop_pdf_pages(path, tmp_path / "b.pdf", each={0: (0, 0, 0, 0)})


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_sides_are_those_seen_on_the_screen(tmp_path, turn):
    path = boxes(tmp_path / "a.pdf", (57, 80, 40, 30))
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Rotate = turn
        pdf.save(path)
    seen = [57, 80, 40, 30]
    for _ in range(turn // 90):
        seen = [seen[3], *seen[:3]]
    assert margins(path, keep_mm=0) == pytest.approx(seen, abs=0.8)


def test_pale_lines_and_tinted_paper(tmp_path):
    c = Canvas(str(tmp_path / "a.pdf"), pagesize=(210 * MM, 297 * MM))
    c.setLineWidth(0.2)
    c.setStrokeGray(0.75)
    c.line(20 * MM, 100 * MM, 150 * MM, 100 * MM)
    c.showPage()
    c.setFillColorRGB(0.95, 0.97, 1)
    c.rect(0, 0, 210 * MM, 297 * MM, fill=1, stroke=0)
    c.setFillGray(0)
    c.rect(50 * MM, 60 * MM, 100 * MM, 150 * MM, fill=1)
    c.save()
    assert margins(tmp_path / "a.pdf", [0], keep_mm=0)[3] == pytest.approx(20, abs=0.8)
    assert margins(tmp_path / "a.pdf", [1], keep_mm=0) == pytest.approx([87, 60, 60, 50], abs=0.8)


@pytest.mark.parametrize("bars", [(), ("left",), ("left", "bottom"), ("top", "right")])
def test_a_scan_with_black_bars_and_specks(tmp_path, bars):
    rng, dot = np.random.default_rng(1), 200 / 25.4
    picture = Image.fromarray(np.clip(rng.normal(238, 5, (2339, 1654)), 0, 255).astype(np.uint8)).convert("RGB")
    draw = ImageDraw.Draw(picture)
    for line in range(30):
        draw.rectangle((25 * dot, 40 * dot + line * 50, (180 - line % 7 * 8) * dot, 40 * dot + line * 50 + 16), fill=(30, 30, 30))
    deep = 7 * dot
    for side, box in (("left", (0, 0, deep, 2339)), ("right", (1654 - deep, 0, 1654, 2339)), ("top", (0, 0, 1654, deep)), ("bottom", (0, 2339 - deep, 1654, 2339))):
        if side in bars:
            draw.rectangle(box, fill=(12, 12, 12))
    for x, y in rng.integers(0, 1600, (40, 2)):
        draw.ellipse((x, y, x + 4, y + 4), fill=(60, 60, 60))
    picture.save(tmp_path / "a.jpg", quality=80)
    c = Canvas(str(tmp_path / "a.pdf"), pagesize=(210 * MM, 297 * MM))
    c.drawImage(str(tmp_path / "a.jpg"), 0, 0, 210 * MM, 297 * MM)
    c.save()
    found = find_margins(tmp_path / "a.pdf", keep_mm=5)
    assert found["bars"] == bool(bars)
    assert [found[side] for side in ("top", "right", "left")] == pytest.approx([35, 25, 20], abs=1.6)
    # With a lot of paper to keep, a bar still goes.
    kept = find_margins(tmp_path / "a.pdf", keep_mm=40)
    for side in bars:
        assert 6.5 <= kept[side] < 60, side


def test_the_detection_can_be_cancelled(tmp_path):
    calls = []

    def stop(share, pages):
        calls.append(pages)
        if len(calls) == 2:
            raise OperationCancelled()

    with pytest.raises(OperationCancelled):
        find_margins(boxes(tmp_path / "a.pdf", *[(20, 20, 20, 20)] * 5), progress=stop)
    assert calls == [5, 5]


@browser_test
def test_the_frame_on_the_page(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    first = boxes(tmp_path / "one.pdf", (57, 80, 40, 30), None, (70, 20, 90, 60))
    second = boxes(tmp_path / "two.pdf", (30, 30, 30, 30))
    with sync_playwright() as pw, App(pw, second, first) as app:
        ui, loc = app.page, app.page.locator
        values = lambda: [float(ui.input_value(f"#cr-{side}-mm")) for side in SIDES]
        page = lambda number=0: loc("#reader-scroll .preview-canvas-wrap").nth(number)
        frames = loc("#reader-scroll .crop-frame:visible")
        ui.click('#tool-rail-list [data-open-drawer="crop-resize"]')
        expect(loc(".crop-layer")).to_have_count(0)  # Only for the margins
        ui.click('label:has(input[name="cr-mode"][value="crop"])')
        ui.click("#btn-fit-page")
        expect(page().locator(".crop-frame")).to_be_visible()
        assert until(lambda: page().locator(".crop-lines").evaluate("e => getComputedStyle(e).visibility")) == "visible"
        ui.click("#cr-lines")
        assert page().locator(".crop-lines").evaluate("e => getComputedStyle(e).visibility") == "hidden"
        ui.click("#cr-lines")

        # Where the pointer is, in millimetres from every side
        box = at_rest(page())
        ui.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 4)
        expect(loc("#status-pointer")).to_have_text(re.compile(r"上 7[34]\.\d　下 22[23]\.\d　左 10[45]\.\d　右 10[45]\.\d mm"))
        ui.mouse.move(5, 5)
        expect(loc("#status-pointer")).to_be_empty()

        ui.click('#cr-fit label:has([value="same"])')
        ui.click("#btn-cr-detect")
        expect(loc("#cr-crop-note")).to_contain_text("已檢查 3 頁（1 頁空白，不裁切）")
        # The page that is nearest at a side is named, as it leaves paper on the others.
        expect(loc("#cr-crop-note")).to_contain_text("上、下、左以第 1 頁，右以第 3 頁的內容為準")
        assert values() == pytest.approx([57, 20, 40, 30], abs=0.8)  # Close to the content, unless paper is asked for
        loc("#cr-keep-mm").fill("5")
        ui.click("#btn-cr-detect")
        assert until(values, lambda now: now[0] < 55) == pytest.approx([52, 15, 35, 25], abs=0.8)
        # The frame lies where the numbers say.
        frame = page().locator(".crop-frame").bounding_box()
        assert (frame["x"] - box["x"]) / box["width"] * 210 == pytest.approx(values()[3], abs=0.6)
        assert (frame["y"] - box["y"]) / box["height"] * 297 == pytest.approx(values()[0], abs=0.6)

        def pull(grip, dx, dy):
            handle = page().locator(f'.crop-grip[data-grip="{grip}"]').bounding_box()
            x, y = handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2
            ui.mouse.move(x, y)
            ui.mouse.down()
            ui.mouse.move(x + dx * box["width"] / 210, y + dy * box["height"] / 297, steps=6)
            ui.mouse.up()

        before = values()
        pull("e", -20, 7)
        assert values() == pytest.approx([before[0], before[1] + 20, *before[2:]], abs=0.8)
        pull("nw", 10, -12)
        assert values() == pytest.approx([before[0] - 12, before[1] + 20, before[2], before[3] + 10], abs=0.8)
        pull("s", 0, 400)  # Never past the side of the page, and never nothing left
        assert values()[2] == 0
        pull("w", 400, 0)
        assert values()[3] == pytest.approx(210 - 13 - values()[1], abs=0.6)
        assert ui.evaluate("getSelection().toString()") == ""

        # The numbers move the frame, and the pages meant are the ones framed.
        loc("#cr-left-mm").fill("50")
        moved = page().locator(".crop-frame").bounding_box()
        assert (moved["x"] - box["x"]) / box["width"] * 210 == pytest.approx(50, abs=0.6)
        loc("#cr-crop-scope").select_option("custom")
        loc("#cr-crop-ranges").fill("2-3")
        expect(page().locator(".crop-frame")).to_be_hidden()
        loc("#cr-crop-scope").select_option("current")
        expect(page().locator(".crop-frame")).to_be_visible()
        loc("#cr-crop-scope").select_option("all")

        # Every document keeps its own margins.
        mine = values()
        loc(".doc-tab", has_text="two.pdf").click()
        assert until(values, lambda now: now == [0, 0, 0, 0]) == [0, 0, 0, 0]
        loc(".doc-tab", has_text="one.pdf").click()
        assert until(values, lambda now: now == mine) == mine

        ui.click("#btn-cr-detect")
        assert until(values, lambda now: now[0] > 51) == pytest.approx([52, 15, 35, 25], abs=0.8)
        with ui.expect_response("**/api/tools/crop_resize") as answer:
            ui.click("#btn-run-crop")
        assert answer.value.ok
        expect(loc("#status-size")).to_have_text(re.compile(r"1(69|70|71) × 2(09|10|11) mm"))
        assert until(values, lambda now: now == [0, 0, 0, 0]) == [0, 0, 0, 0]  # The next cut starts at the new edge.
        ui.click("#btn-cr-undo")
        expect(loc("#status-size")).to_have_text("210 × 297 mm")
        ui.click('label:has(input[name="cr-mode"][value="resize"])')
        expect(loc(".crop-layer")).to_have_count(0)


@browser_test
def test_the_frame_in_a_split_and_what_is_drawn(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [boxes(tmp_path / "right.pdf", (57, 80, 40, 30)), boxes(tmp_path / "left.pdf", (100, 60, 60, 60))]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        ui.click('#tool-rail-list [data-open-drawer="crop-resize"]')
        ui.click('label:has(input[name="cr-mode"][value="crop"])')
        expect(loc("#reader-scroll .crop-frame").first).to_be_visible()
        expect(right.locator(".crop-layer")).to_have_count(0)
        # Something drawn outside of the content and not saved yet counts as well.
        box = until(lambda: loc("#reader-scroll .preview-canvas-wrap").first.bounding_box())
        ui.click('#edit-rail [data-canvas-tool="rect"]')
        expect(loc("#reader-scroll .brushing").first).to_be_attached()
        box = at_rest(loc("#reader-scroll .preview-canvas-wrap").first)
        ui.mouse.move(box["x"] + box["width"] * 0.2, box["y"] + box["height"] * 0.2)
        ui.mouse.down()
        ui.mouse.move(box["x"] + box["width"] * 0.4, box["y"] + box["height"] * 0.3, steps=5)
        ui.mouse.up()
        ui.click('#edit-rail [data-canvas-tool=""]')
        ui.click("#btn-cr-detect")
        left = lambda: float(ui.input_value("#cr-left-mm"))
        assert until(left) == pytest.approx(210 * 0.2, abs=1.5)
        assert ui.evaluate("FoldPDFEditor.pending().total") == 1

        loc(".split-half-right").click()
        expect(right.locator(".crop-frame").first).to_be_visible()
        expect(loc("#reader-scroll .crop-layer")).to_have_count(0)
        right.locator("#btn-cr-detect").click()
        assert until(lambda: float(right.locator("#cr-top-mm").input_value())) == pytest.approx(57, abs=0.8)


@browser_test
def test_each_page_close_to_its_own_content(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    path = boxes(tmp_path / "one.pdf", (57, 80, 40, 30), None, (70, 20, 90, 60))
    with sync_playwright() as pw, App(pw, path) as app:
        ui, loc = app.page, app.page.locator
        values = lambda: [float(ui.input_value(f"#cr-{side}-mm")) for side in SIDES]
        frame = lambda number: loc("#reader-scroll .preview-canvas-wrap").nth(number).locator(".crop-frame")
        ui.click('#tool-rail-list [data-open-drawer="crop-resize"]')
        ui.click('label:has(input[name="cr-mode"][value="crop"])')
        ui.click("#btn-fit-page")
        ui.click("#btn-cr-detect")
        expect(loc("#cr-crop-note")).to_contain_text("只會調整那一頁")
        expect(loc("#cr-whose")).to_have_text("第 1 頁的邊距")
        assert values() == pytest.approx([57, 80, 40, 30], abs=0.8)
        loc("#input-page-jump").fill("3")
        ui.keyboard.press("Enter")
        expect(loc("#cr-whose")).to_have_text("第 3 頁的邊距")
        assert until(values, lambda now: now[0] > 60) == pytest.approx([70, 20, 90, 60], abs=0.8)

        # Pulling and typing change that page alone.
        box = at_rest(loc("#reader-scroll .preview-canvas-wrap").nth(2))
        handle = loc("#reader-scroll .preview-canvas-wrap").nth(2).locator('.crop-grip[data-grip="w"]').bounding_box()
        x, y = handle["x"] + 8, handle["y"] + handle["height"] / 2
        ui.mouse.move(x, y)
        ui.mouse.down()
        ui.mouse.move(x - 20 * box["width"] / 210, y, steps=5)
        ui.mouse.up()
        assert values() == pytest.approx([70, 20, 90, 40], abs=0.8)
        loc("#cr-top-mm").fill("60")
        loc("#input-page-jump").fill("1")
        ui.keyboard.press("Enter")
        expect(loc("#cr-whose")).to_have_text("第 1 頁的邊距")
        assert until(values, lambda now: now[0] < 59) == pytest.approx([57, 80, 40, 30], abs=0.8)

        # The other way of looking at it, and back
        ui.click('#cr-fit label:has([value="same"])')
        expect(loc("#cr-own")).to_be_hidden()
        assert values() == pytest.approx([57, 20, 40, 30], abs=0.8)
        ui.click('#cr-fit label:has([value="each"])')
        expect(loc("#cr-own")).to_be_visible()

        # Something drawn is written into the PDF first, which gives the pages new names. Each keeps its margins.
        ui.click('#edit-rail [data-canvas-tool="rect"]')
        box = at_rest(loc("#reader-scroll .preview-canvas-wrap").first)
        ui.mouse.move(box["x"] + box["width"] * 0.3, box["y"] + box["height"] * 0.4)
        ui.mouse.down()
        ui.mouse.move(box["x"] + box["width"] * 0.4, box["y"] + box["height"] * 0.5, steps=5)
        ui.mouse.up()
        ui.click('#edit-rail [data-canvas-tool=""]')
        with ui.expect_response("**/api/tools/crop_resize") as answer:
            ui.click("#btn-run-crop")
        pages = [[p["width"] / MM, p["height"] / MM] for p in answer.value.json()["document"]["pages"]]
        assert pages[0] == pytest.approx([100, 200], abs=1.6) and pages[1] == pytest.approx([210, 297], abs=0.2)
        assert pages[2] == pytest.approx([130, 137], abs=1.6)
        assert until(values, lambda now: now == [0, 0, 0, 0]) == [0, 0, 0, 0]
        expect(loc("#cr-own")).to_be_hidden()

        with ui.expect_response("**/api/doc/undo"):
            ui.click("#btn-cr-undo")
        ui.wait_for_timeout(200)  # Shown before it is looked at again
        ui.click("#btn-cr-detect")
        expect(loc("#cr-own")).to_be_visible()
        ui.click("#btn-cr-for-all")
        expect(loc("#cr-own")).to_be_hidden()
        assert values() == pytest.approx([57, 80, 40, 30], abs=0.8)


@browser_test
def test_the_frame_turns_with_the_page(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    one = boxes(tmp_path / "one.pdf", (57, 80, 40, 30))
    many = boxes(tmp_path / "many.pdf", (57, 80, 40, 30), (70, 20, 90, 60), None)
    right = lambda sides: [sides[3], *sides[:3]]
    with sync_playwright() as pw, App(pw, many, one) as app:
        ui, loc = app.page, app.page.locator
        values = lambda: [float(ui.input_value(f"#cr-{side}-mm")) for side in SIDES]
        sheet = lambda number=0: loc("#reader-scroll .preview-canvas-wrap").nth(number)

        def framed(number, size):
            """The margins the frame has on the screen"""
            box, frame = at_rest(sheet(number)), sheet(number).locator(".crop-frame").bounding_box()
            x, y = size[0] / box["width"], size[1] / box["height"]
            return [(frame["y"] - box["y"]) * y, (box["x"] + box["width"] - frame["x"] - frame["width"]) * x,
                    (box["y"] + box["height"] - frame["y"] - frame["height"]) * y, (frame["x"] - box["x"]) * x]

        def turn(button="#btn-rotate-right"):
            with ui.expect_response("**/api/doc/rotate") as answer:
                ui.click(button)
            assert answer.value.ok

        def type_in(sides):
            for side, value in zip(SIDES, sides):
                loc(f"#cr-{side}-mm").fill(str(value))

        ui.click('#tool-rail-list [data-open-drawer="crop-resize"]')
        ui.click('label:has(input[name="cr-mode"][value="crop"])')
        ui.click("#btn-fit-page")
        # As it was reported: pulled around a picture, then the page is turned.
        sides = [61.5, 42, 72, 41]
        type_in(sides)
        assert framed(0, (210, 297)) == pytest.approx(sides, abs=0.8)
        for size in ((297, 210), (210, 297), (297, 210)):
            turn()
            sides = right(sides)
            assert until(values, lambda now: now == sides) == sides
            assert framed(0, size) == pytest.approx(sides, abs=0.8)
        expect(loc("#cr-crop-note")).to_have_text("裁切範圍已跟著頁面一起旋轉。")
        expect(loc("#cr-own")).to_be_hidden()
        turn("#btn-rotate-left")
        sides = [*sides[1:], sides[0]]
        assert until(values, lambda now: now == sides) == sides
        ui.click("#btn-undo")
        sides = right(sides)
        assert until(values, lambda now: now == sides) == sides

        # What was found turns as well, and what is cut off is what the frame showed, also right after the click.
        ui.click("#btn-cr-detect")
        expect(loc("#cr-crop-note")).to_contain_text("已檢查 1 頁")
        found = values()
        assert found == pytest.approx([80, 40, 30, 57], abs=0.8)
        ui.evaluate("() => { document.querySelector('#btn-rotate-right').click(); document.querySelector('#btn-run-crop').click(); }")
        expect(loc("#status-size")).to_have_text(re.compile(r"(99|100|101) × (199|200|201) mm"))

        # One of several pages: the others stay as they are.
        loc(".doc-tab", has_text="many.pdf").click()
        expect(loc("#reader-scroll .preview-canvas-wrap")).to_have_count(3)
        ui.click('#cr-fit label:has([value="same"])')
        ui.click("#btn-cr-detect")
        expect(loc("#cr-crop-note")).to_contain_text("已檢查 3 頁")
        same = values()
        assert same == pytest.approx([57, 20, 40, 30], abs=0.8)
        turn()
        assert until(values, lambda now: now == right(same)) == right(same)
        expect(loc("#cr-whose")).to_have_text("第 1 頁的邊距")
        assert framed(0, (297, 210)) == pytest.approx(right(same), abs=0.8)
        assert framed(1, (210, 297)) == pytest.approx(same, abs=0.8)
        # Another document in between, and the way back
        loc(".doc-tab", has_text="one.pdf").click()
        assert until(values, lambda now: now == [0, 0, 0, 0]) == [0, 0, 0, 0]
        loc(".doc-tab", has_text="many.pdf").click()
        assert until(values, lambda now: now == right(same)) == right(same)
        ui.click("#btn-undo")
        assert until(values, lambda now: now == same) == same
        expect(loc("#cr-own")).to_be_hidden()

        # Each close to its own content, from what was found before the page was turned
        turn()
        expect(loc("#cr-own")).to_be_visible()
        ui.click('#cr-fit label:has([value="each"])')
        assert values() == pytest.approx([30, 57, 80, 40], abs=0.8)
        assert framed(0, (297, 210)) == pytest.approx([30, 57, 80, 40], abs=1)
        assert framed(1, (210, 297)) == pytest.approx([70, 20, 90, 60], abs=1)
        ui.click('#cr-fit label:has([value="same"])')
        assert values() == pytest.approx([30, 20, 80, 40], abs=0.8)
        expect(loc("#cr-crop-note")).to_contain_text("上、下、左以第 1 頁，右以第 2 頁的內容為準")


def drawn(path, size=(736, 736), ground=253, line=None, sides="right bottom", thick=1, pale=False, turn=0, quality=92):
    """A drawing on a nearly white ground, as pictures from the web are, opened as a PDF"""
    from foldpdf.pdf_engine import image_to_pdf_bytes

    w, h = size
    image = Image.new("RGB", size, (ground,) * 3)
    draw = ImageDraw.Draw(image)
    draw.ellipse((w * 0.15, h * 0.1, w * 0.8, h * 0.85), fill=(210, 155, 85), outline="black", width=12)
    if pale:
        draw.rectangle((w * 0.85, h * 0.4, w * 0.95, h * 0.6), fill=(ground - 16,) * 3)
    for side, box in {"left": (0, 0, thick - 1, h), "top": (0, 0, w, thick - 1), "right": (w - thick, 0, w, h), "bottom": (0, h - thick, w, h)}.items():
        if line is not None and side in sides:
            draw.rectangle(box, fill=(line,) * 3)
    image.save(path.with_suffix(".jpg"), quality=quality)
    path.write_bytes(image_to_pdf_bytes(path.with_suffix(".jpg")))
    if turn:
        with pikepdf.open(path, allow_overwriting_input=True) as pdf:
            pdf.pages[0].Rotate = turn
            pdf.save(path)
    return path


@pytest.mark.parametrize("size", [(736, 736), (300, 300), (700, 1000)])
@pytest.mark.parametrize("look", [dict(line=235), dict(line=0), dict(line=0, thick=2), dict(ground=244), dict(ground=235), dict(line=0, sides="left top bottom")])
def test_the_edge_and_the_ground_of_a_picture_are_no_content(tmp_path, size, look):
    """The frame stayed 8 and 51.5 mm from the page, at the edge of the picture, since its last line was a little darker."""
    plain = margins(drawn(tmp_path / "a.pdf", size), keep_mm=0)
    assert margins(drawn(tmp_path / "b.pdf", size, **look), keep_mm=0) == pytest.approx(plain, abs=1)


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_the_edge_of_a_picture_on_a_turned_page(tmp_path, turn):
    top, right, bottom, left = margins(drawn(tmp_path / "a.pdf"), keep_mm=0)
    seen = {90: [left, top, right, bottom], 180: [bottom, left, top, right], 270: [right, bottom, left, top]}[turn]
    assert margins(drawn(tmp_path / "b.pdf", line=0, turn=turn), keep_mm=0) == pytest.approx(seen, abs=1)


def test_what_belongs_to_a_picture_is_kept(tmp_path):
    edge = [51.5, 8, 51.5, 8]
    assert margins(drawn(tmp_path / "a.pdf", line=0, sides="left top right bottom", thick=3), keep_mm=0) == pytest.approx(edge, abs=1)  # A border
    assert margins(drawn(tmp_path / "b.pdf", ground=200), keep_mm=0) == pytest.approx(edge, abs=1)  # A gray card
    assert margins(drawn(tmp_path / "c.pdf", line=0, thick=20), keep_mm=0)[1:3] == pytest.approx([8, 51.5], abs=1)  # A bar
    assert margins(drawn(tmp_path / "d.pdf", pale=True, line=0), keep_mm=0)[1] == pytest.approx(17.5, abs=1)  # A pale part
    # Pale pictures on a dark cover
    cover = Canvas(str(tmp_path / "e.pdf"), pagesize=(210 * MM, 297 * MM))
    cover.setFillColorRGB(0.1, 0.27, 0.32)
    cover.rect(0, 0, 210 * MM, 297 * MM, stroke=0, fill=1)
    cover.drawImage(str(tmp_path / "d.jpg"), 30 * MM, 100 * MM, 150 * MM, 150 * MM)
    cover.save()
    assert margins(tmp_path / "e.pdf", keep_mm=0) == pytest.approx([47, 30, 100, 30], abs=1)


def dotted(path, *dots, size=0.25):
    """A page with an outline 60 mm from every side, and dots: millimetres from the left and from the top, and how light"""
    c = Canvas(str(path), pagesize=(210 * MM, 297 * MM))
    c.setLineWidth(0.3)
    c.rect(60 * MM, 60 * MM, 90 * MM, 177 * MM)
    for x, y, light in dots:
        c.setFillGray(light)
        c.rect(x * MM, (297 - y) * MM, size * MM, size * MM, stroke=0, fill=1)
    c.save()
    return path


def test_a_single_pale_dot_does_not_hold_the_frame(tmp_path):
    """In the picture of the user one dot in the corner was 11 steps darker than the paper, with a limit of 10."""
    alone = [(202, 245, 0.94), (20, 30, 0.9), (190, 280, 0.88)]
    assert margins(dotted(tmp_path / "a.pdf", *alone), keep_mm=0) == pytest.approx([60] * 4, abs=0.8)
    # A dark one may be a point that matters, and pale ones in a row are a line.
    assert margins(dotted(tmp_path / "b.pdf", (202, 150, 0)), keep_mm=0) == pytest.approx([60, 7.5, 60, 60], abs=1)
    row = [(190, 100 + n, 0.88) for n in range(20)]
    assert margins(dotted(tmp_path / "c.pdf", *row), keep_mm=0) == pytest.approx([60, 19.5, 60, 60], abs=1)
    assert margins(dotted(tmp_path / "d.pdf", (185, 100, 0.94), size=5), keep_mm=0) == pytest.approx([60, 20, 60, 60], abs=1)
