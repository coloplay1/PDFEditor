"""The print window: what is chosen there is what goes to the printer

There is no printer here, so one is made up. tests on Windows print into a file through the real driver.
"""
import sys
import threading

import numpy as np
import pytest

from foldpdf import win_print
from foldpdf.pdf_engine import OperationCancelled, PDFEngineError
from foldpdf.win_print import Sheet, placement
from tests.drawing_steps import PASTE, shot
from tests.test_drawn_pages import blank, count, document
from tests.test_speech import App, browser_test
from tests.until import until

A4 = {"id": 9, "name": "A4", "width": 210, "height": 297}
A3 = {"id": 8, "name": "A3", "width": 297, "height": 420}


def test_a_page_lies_where_it_should_on_its_sheet():
    sheet = Sheet(4961, 7016, 100, 120, 600, 600)  # A4 at 600 dots, of which the first 4 mm cannot be printed on
    assert placement((595.28, 841.89), sheet) == (-100, -120, 4961, 7016)  # Exactly as large as it is
    left, top, width, height = placement((419.53, 595.28), sheet)  # A5 becomes A4,
    assert (width, height) == (pytest.approx(4961, abs=20), pytest.approx(7016, abs=20)) and left == pytest.approx(-100, abs=10)
    left, top, width, height = placement((419.53, 595.28), sheet, actual=True)  # or stays as it is, in the middle.
    assert width == pytest.approx(3496, abs=2) and left + 100 == pytest.approx((4961 - 3496) / 2, abs=2)
    left, top, width, height = placement((600, 600), sheet)
    assert width == height == pytest.approx(4961, abs=1) and top + 120 == pytest.approx((7016 - 4961) / 2, abs=2)


@pytest.mark.skipif(sys.platform != "win32", reason="needs the printers of Windows")
def test_a_real_driver_prints(tmp_path):
    assert win_print.check(tmp_path)


class Printer:
    """Two printers and what was sent to them"""

    def __init__(self, monkeypatch):
        self.jobs, self.setups, self.wait, self.fails = [], [], None, ""
        self.known = {
            "Office Color": {"color": True, "duplex": True, "papers": [A4, A3], "now": {"paper": 9, "copies": 1, "gray": False, "duplex": "off"}},
            "Label": {"color": False, "duplex": False, "papers": [A4], "now": {"paper": 9, "copies": 1, "gray": True, "duplex": "off"}},
            "Microsoft Print to PDF": {"color": True, "duplex": False, "papers": [A4], "now": {"paper": 9, "copies": 1, "gray": False, "duplex": "off"}},
        }
        monkeypatch.setattr(win_print, "available", lambda: True)
        monkeypatch.setattr(win_print, "printers", lambda: {"printers": list(self.known), "default": "Office Color"})
        monkeypatch.setattr(win_print, "about", self.about)
        monkeypatch.setattr(win_print, "setup", self.setup)
        monkeypatch.setattr(win_print, "send", self.send)

    def about(self, name, before=None):
        told = self.known[name]
        return {**told, "now": {**told["now"], "duplex": "long"}} if before else told

    def setup(self, name, before, owner):
        self.setups.append((name, before))
        return b"tray 2"

    def send(self, name, title, pages, options, output="", report=None):
        if self.fails:
            raise PDFEngineError(self.fails)
        seen = []
        for n in range(options["copies"]):
            for done, (size, draw) in enumerate(pages):
                report(n * len(pages) + done)
                if self.wait and done:
                    self.wait.wait(8)
                    report(n * len(pages) + done)
                seen.append((size, np.asarray(draw(1).convert("RGB")).astype(int)))
        self.jobs.append({"printer": name, "title": title, "pages": seen, "output": output, **options})


@browser_test
def test_what_is_chosen_is_printed(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 3)) as app:
        page, dialog, loc = app.page, app.page.locator("#print-dialog"), app.page.locator
        page.keyboard.press("Control+p")
        expect(dialog).to_be_visible()
        expect(loc("#print-printer")).to_have_value("Office Color")
        expect(loc("#print-go")).to_be_focused()
        # Small, in the middle, the page on the left and what can be chosen on the right
        box, sheet, side = dialog.bounding_box(), loc("#print-paper").bounding_box(), loc("#print-printer").bounding_box()
        assert box["width"] < 800 and box["height"] < 720 and box["x"] > 200
        assert sheet["x"] + sheet["width"] < side["x"]
        assert sheet["width"] / sheet["height"] == pytest.approx(210 / 297, rel=0.01)
        # Its cross closes the print window and nothing else.
        cross = loc("#print-close").bounding_box()
        assert cross["x"] + cross["width"] > box["x"] + box["width"] - 24 and cross["y"] < box["y"] + 24
        for close in (lambda: page.click("#print-close"), lambda: page.click("#print-cancel"), lambda: page.keyboard.press("Escape")):
            close()
            expect(dialog).to_be_hidden()
            assert loc(".doc-tab[data-tab-id]").count() == 1 and not office.jobs
            page.click("#btn-top-print")
            expect(loc("#print-go")).to_be_enabled()
        # Enter prints at once, everything and once.
        page.keyboard.press("Enter")
        expect(dialog).to_be_hidden()
        assert until(lambda: len(office.jobs) == 1)
        job = office.jobs[0]
        assert (job["printer"], job["title"], job["copies"], job["gray"], job["duplex"], job["paper"], job["fit"]) == ("Office Color", "a.pdf", 1, False, "off", 9, "fit")
        assert len(job["pages"]) == 3
        # Two copies of two pages on both sides of A3, without colors
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        loc("#print-copies").fill("2")
        loc("#print-color").select_option("gray")
        loc("#print-duplex").select_option("long")
        loc("#print-sheet").select_option("8")
        loc("#print-fit").select_option("actual")
        loc("#print-scope").select_option("custom")
        loc("#print-range").fill("1, 3")
        expect(loc("#print-count")).to_have_text("共 2 頁")
        expect(loc("#print-picture")).to_have_class("is-gray")
        paper, shown = loc("#print-paper").bounding_box(), loc("#print-picture").bounding_box()
        assert shown["width"] / paper["width"] == pytest.approx(210 / 297, rel=0.02)  # A4 in the middle of A3
        page.click("#print-go")
        expect(dialog).to_be_hidden()
        assert until(lambda: len(office.jobs) == 2)
        job = office.jobs[1]
        assert (job["copies"], job["gray"], job["duplex"], job["paper"], job["fit"], len(job["pages"])) == (2, True, "long", 8, "actual", 4)
        # A printer that cannot do something does not offer it, and is remembered.
        page.keyboard.press("Control+p")
        loc("#print-printer").select_option("Label")
        expect(loc("#print-duplex-row")).to_be_hidden()
        assert loc("#print-color option").all_inner_texts() == ["黑白"]
        page.click("#print-close")
        page.keyboard.press("Control+p")
        expect(loc("#print-printer")).to_have_value("Label")
        # The settings of the driver go along with the pages.
        loc("#print-printer").select_option("Office Color")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-setup")
        expect(loc("#print-duplex")).to_have_value("long")
        page.click("#print-go")
        expect(dialog).to_be_hidden()
        assert office.jobs[2]["driver"] == b"tray 2"
        # A printer that does not take it says why, and the window stays.
        office.fails = "印表機「Office Color」無法開始列印（1801）。"
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-go")
        expect(loc("#print-message")).to_contain_text("無法開始列印")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-close")
        assert until(lambda: not app.server.app_state.prints.jobs) == True and not app.server.app_state.printing_active.is_set()  # noqa: E712
        assert not app.errors


@browser_test
def test_what_is_drawn_is_printed_and_printing_can_be_stopped(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, dialog, loc = app.page, app.page.locator("#print-dialog"), app.page.locator
        blank(page)
        page.evaluate(PASTE, shot(300, 150, "#ffb060"))
        assert until(lambda: count(page) == 1)
        page.click("#btn-insert-blank")
        expect(loc(".reader-page-item")).to_have_count(2)
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-go")
        expect(dialog).to_be_hidden()
        orange = lambda image: (np.abs(image - (255, 176, 96)).max(axis=2) < 12).sum()  # noqa: E731
        assert orange(office.jobs[0]["pages"][0][1]) > 5000 and orange(office.jobs[0]["pages"][1][1]) == 0
        # Stopped while the second page waits
        office.wait = threading.Event()
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-go")
        expect(loc("#print-message")).to_contain_text("第 2 / 2 頁")
        expect(loc("#print-cancel")).to_have_text("停止列印")
        assert app.server.app_state.printing_active.is_set()
        page.click("#print-close")
        expect(loc("#print-message")).to_contain_text("正在停止")
        assert until(lambda: app.server.app_state.tool_stops or not app.server.app_state.printing_active.is_set())  # The printer was told.
        office.wait.set()
        expect(loc("#print-message")).to_have_text("已停止列印。")
        assert len(office.jobs) == 1
        office.wait = None
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        # A PDF as the printer: where to is asked in the way of saving.
        asked = []
        app.server.app_state.native_dialogs["save_file"] = lambda name: asked.append(name) or (str(tmp_path / "p.pdf") if len(asked) > 1 else None)
        page.keyboard.press("Control+p")
        loc("#print-printer").select_option("Microsoft Print to PDF")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-go")
        assert until(lambda: len(asked) == 1)
        expect(loc("#print-go")).to_be_enabled()  # Closed without a name: nothing happens.
        page.click("#print-go")
        expect(dialog).to_be_hidden()
        assert asked == ["未命名文件_列印.pdf"] * 2 and office.jobs[-1]["output"] == str(tmp_path / "p.pdf")
        # The window of the system is still there for those who want it.
        page.keyboard.press("Control+p")
        expect(loc("#print-system")).to_be_enabled()
        page.click("#print-system")
        expect(page.frame_locator("#print-frame").locator("img")).to_have_count(2)
        assert not app.errors


def test_only_a_known_printer_and_real_pages(tmp_path, monkeypatch):
    from foldpdf.server import FoldPDFServer

    office, server = Printer(monkeypatch), FoldPDFServer()
    try:
        app = server.app_state
        app.open_in_new_tab(document(tmp_path / "a.pdf", 2))
        job = app.prints.prepare(app.session, {"revision": app.session.revision})["id"]
        for body in ({"printer": "Nobody", "pages": [1]}, {"printer": "Label", "pages": []}, {"printer": "Label", "pages": [3]}):
            with pytest.raises(PDFEngineError):
                app.prints.send(job, body)
        assert not office.jobs

        def stop(done, pages):
            raise OperationCancelled()
        with pytest.raises(OperationCancelled):
            app.prints.send(job, {"printer": "Label", "pages": [1]}, progress=stop)
        app.prints.send(job, {"printer": "Label", "pages": [2, 1], "copies": 1}, progress=lambda done, pages: None)
        assert [size for size, _ in office.jobs[0]["pages"]] == [(595, 842)] * 2
    finally:
        server.stop()


@browser_test
def test_the_side_of_a_split_that_is_in_use_is_printed(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    files = []
    for name, color in (("left", (1, 0.5, 0.5)), ("right", (0.5, 0.88, 0.5))):
        from reportlab.pdfgen import canvas

        drawn = canvas.Canvas(str(tmp_path / f"{name}.pdf"), pagesize=(595, 842))
        for _ in range(1 if name == "left" else 3):
            drawn.setFillColorRGB(*color)
            drawn.rect(100, 300, 300, 300, stroke=0, fill=1)
            drawn.showPage()
        drawn.save()
        files.append(tmp_path / f"{name}.pdf")
    with sync_playwright() as playwright, App(playwright, *files) as app:
        from tests.test_editor_browser import _fill_right

        page = app.page
        page.click("#btn-split-view")
        _fill_right(page)
        right = page.frame_locator("#split-pane-frame")
        expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
        found = []
        for side in (right.locator(".reader-page-item").first, page.locator("#reader-scroll .reader-page-item").first):
            side.click(position={"x": 20, "y": 20})
            page.keyboard.press("Control+p")
            dialogs = [d for d in (page.locator("#print-dialog"), right.locator("#print-dialog"))]
            assert until(lambda: any(d.is_visible() for d in dialogs))
            shown = next(d for d in dialogs if d.is_visible())
            expect(shown.locator("#print-go")).to_be_enabled()
            jobs = len(office.jobs)
            shown.locator("#print-go").click()
            assert until(lambda: len(office.jobs) == jobs + 1)
            expect(shown).to_be_hidden()
            pages = office.jobs[-1]["pages"]
            found.append((len(pages), tuple(int(v) for v in pages[0][1][pages[0][1].shape[0] // 2, pages[0][1].shape[1] // 2])))
        counts = sorted(n for n, _color in found)
        assert counts == [1, 3], found
        for n, color in found:
            wanted = (255, 128, 128) if n == 1 else (128, 224, 128)
            assert max(abs(a - b) for a, b in zip(color, wanted)) < 12, found
        assert app.errors == []
