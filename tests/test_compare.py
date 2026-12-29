"""Two versions of a PDF: only what differs is framed, and the result has a tab of its own"""
from __future__ import annotations

import io
import os

from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from foldpdf.compare_ops import compare_pdfs
from foldpdf.win_dialogs import save_folder
from tests.test_speech import App, browser_test


def picture(value, quality):
    im = Image.new("RGB", (600, 400), "white")
    draw = ImageDraw.Draw(im)
    for i in range(12):
        draw.text((20, 20 + 30 * i), f"row {i} value " + (value if i == 6 else "same"), fill="black")
    data = io.BytesIO()
    im.save(data, "JPEG", quality=quality)
    return ImageReader(io.BytesIO(data.getvalue()))


def page(path, move=(0, 0), grow=1.0, value="100", quality=90, stamp=0.0, size=(595, 842), words=False, paper=(1, 1, 1), pages=1):
    c = Canvas(str(path), pagesize=size)
    for number in range(pages):
        c.translate(*move)
        c.scale(grow, grow)
        c.setFillColorRGB(*paper)
        c.rect(55, 560, 200, 30, fill=1, stroke=0)
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 11)
        for i in range(30):
            c.drawString(60, 780 - 14 * i, "These words were changed" if words and i == 5 else f"Line {i} of page {number} stays as it is")
        c.drawImage(picture(value, quality), 40, 20, 520, 330)
        c.setFillColorRGB(stamp, 0, 0)
        c.rect(400, 360, 60, 60, fill=1)
        c.showPage()
    c.save()
    return path


def changes(tmp_path, **new):
    found = compare_pdfs(page(tmp_path / "old.pdf"), page(tmp_path / "new.pdf", **new))
    return found["pages"][0]["changes"]


def test_what_nobody_changed_is_not_a_difference(tmp_path):
    for same in ({}, dict(quality=40), dict(move=(0.7, 0.7)), dict(move=(0, 2.5)), dict(grow=1.001), dict(size=(596.2, 843))):
        assert changes(tmp_path, **same) == [], same
    moved, = changes(tmp_path, move=(0, 5))
    assert "整頁移動約" in moved["new_text"] and not moved["new_boxes"]


def test_only_the_place_that_differs_is_framed(tmp_path):
    for new, (x, y, w, h) in ((dict(stamp=0.9), (400, 422, 60, 60)), (dict(value="999"), (103, 659, 16, 8)),
                              (dict(paper=(1, 1, 0.7)), (55, 252, 200, 30)), (dict(paper=(1, 0.93, 0.93)), (55, 252, 200, 30))):
        box, = (b for change in changes(tmp_path, **new) for b in change["new_boxes"])
        near = [abs(got - want) for got, want in zip((box["nx"] * 595, box["ny"] * 842, box["nw"] * 595, box["nh"] * 842), (x, y, w, h))]
        assert max(near) < 14, (new, box)
    # Beside changed words, what looks different is told as well.
    assert [c["kind"] for c in changes(tmp_path, stamp=0.9, words=True)] == ["replace", "visual"]


def test_a_save_window_opens_in_a_real_folder(tmp_path):
    assert save_folder(str(tmp_path / "gone"), str(tmp_path)) == str(tmp_path)
    for none in ("", "\\Users\\somebody", str(tmp_path / "gone")):
        assert os.path.isabs(save_folder(none)) and os.path.isdir(save_folder(none))


@browser_test
def test_the_result_has_its_own_tab_zoom_and_toolbar(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from tests.test_editor_browser import _fill_right

    with sync_playwright() as pw, App(pw, page(tmp_path / "old.pdf", pages=3)) as app:
        ui, loc = app.page, app.page.locator
        app.server.app_state.open_in_new_tab(page(tmp_path / "new.pdf", pages=3, stamp=0.9))
        app.server.app_state.native_dialogs["save_file"] = lambda name: str(tmp_path / name)
        ui.reload()
        ui.click("#btn-split-view")
        _fill_right(ui)
        lit = lambda: loc("#btn-split-view").evaluate("e => getComputedStyle(e).backgroundColor")
        ui.click("#tab-tools")
        shown, tab = lit(), loc(".compare-tab")
        ui.click('#tools-hub-grid [data-open-drawer="compare"]')
        ui.click("#btn-run-compare")
        expect(loc("#stage-compare")).to_be_visible()
        expect(tab).to_have_class("doc-tab compare-tab active")
        # The split belongs to the documents, and so do the tools that change them.
        ui.mouse.move(700, 600)
        ui.wait_for_timeout(400)
        assert lit() != shown
        assert loc("#btn-rotate-right").evaluate("e => e.inert") and not loc("#btn-fit-page").evaluate("e => e.inert")
        expect(loc("#page-total-label")).to_have_text("3")

        sheets = lambda: ui.evaluate("""() => ['old', 'new'].map((side) => {
          const pane = document.getElementById('cmp-scroll-' + side), sheet = pane.querySelector('.compare-canvas-wrap').getBoundingClientRect();
          return [sheet.width, sheet.height, pane.clientWidth, pane.clientHeight, pane.scrollWidth]; })""")
        for width, _, pane, _, _ in sheets():
            assert pane - 60 < width < pane
        ui.click("#btn-fit-page")
        for width, height, pane, tall, _ in sheets():
            assert tall - 70 < height < tall and width < pane
        ui.click("#btn-next-page")
        expect(loc("#cmp-page-indicator")).to_have_text("第 2 / 3 頁")
        ui.wait_for_timeout(300)
        loc("#zoom-select").select_option("200")
        for width, _, pane, _, inside in sheets():
            assert abs(width - 1190) < 3 and inside >= width  # Both edges can be reached.
        # The same page stays on screen, on both sides alike.
        expect(loc("#cmp-page-indicator")).to_have_text("第 2 / 3 頁")
        expect(loc("#input-page-jump")).to_have_value("2")
        ui.click("#btn-zoom-out")
        expect(loc("#zoom-select")).to_have_value("190")
        box = loc("#cmp-scroll-new").bounding_box()
        ui.mouse.move(box["x"] + 100, box["y"] + 200)
        ui.keyboard.down("Control")
        ui.mouse.wheel(0, 100)
        ui.keyboard.up("Control")
        expect(loc("#zoom-select")).to_have_value("180")
        ui.wait_for_function("""() => { const img = document.querySelectorAll('#cmp-scroll-old img')[1];
          return img.complete && img.naturalWidth > 595 * 1.7; }""")  # Drawn sharper for this size
        # The next difference is brought on screen, also sideways.
        ui.click("#btn-cmp-next-diff")
        ui.wait_for_timeout(200)
        spot, pane = loc("#cmp-scroll-new .diff-box.is-focused").bounding_box(), loc("#cmp-scroll-new").bounding_box()
        assert pane["x"] <= spot["x"] and spot["x"] + spot["width"] <= pane["x"] + pane["width"]

        # Saving the report stays here. Another tab can be used in between.
        ui.click("#btn-cmp-stage-export")
        expect(loc("#saved-notice-title")).to_have_text("已儲存比對報告")
        assert (tmp_path / "比對報告_old_vs_new.html").is_file()
        expect(loc("#stage-compare")).to_be_visible()
        ui.click(".split-half-right .doc-tab-title")
        expect(loc("#stage-reader")).to_be_visible()
        expect(loc("#btn-split-view")).to_have_attribute("aria-pressed", "true")
        assert not loc("#btn-rotate-right").evaluate("e => e.inert")
        tab.click()
        expect(loc("#stage-compare")).to_be_visible()
        expect(loc("#zoom-select")).to_have_value("180")
        # Closed from a document, that document stays.
        ui.click(".split-half-left .doc-tab-title")
        tab.locator(".tab-close").click()
        expect(tab).to_have_count(0)
        expect(loc("#stage-reader")).to_be_visible()
        expect(loc(".split-half")).to_have_count(2)
