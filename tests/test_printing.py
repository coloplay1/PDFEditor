"""The print window: what is chosen there is what goes to the printer

There is no printer here, so one is made up. tests on Windows print into a file through the real driver.
"""
import sys
import threading

import numpy as np
import pypdf
import pytest

from foldpdf import win_print
from foldpdf.pdf_engine import OperationCancelled, PDFEngineError
from foldpdf.win_print import Sheet, carried, placement, sequence
from tests.drawing_steps import PASTE, of_file, same, shot
from tests.test_drawn_pages import blank, count, document, drag
from tests.test_picture_pages import leave
from tests.test_speech import App, browser_test
from tests.until import at_rest, until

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


def test_what_was_chosen_comes_back_with_a_printer_that_can_do_it():
    office = {"gray": [(False, ""), (True, "")], "paper": [(9, ""), (8, "")], "duplex": [("off", ""), ("long", ""), ("short", "")], "layout": [("auto", "")]}
    label = {"gray": [(True, "")], "paper": [(9, "")], "duplex": [("off", "")], "layout": [("auto", "")]}
    own = {"gray": False, "paper": 9, "duplex": "off", "layout": "auto", "copies": 1}
    wanted = {"gray": False, "paper": 8, "duplex": "short"}
    assert carried(wanted, {**own, "gray": True}, label) == {"gray": True, "paper": 9, "duplex": "off", "layout": "auto"}
    assert carried(wanted, own, office) == {"gray": False, "paper": 8, "duplex": "short", "layout": "auto"}
    assert carried({}, {**own, "duplex": "long"}, office)["duplex"] == "long"  # Nothing was chosen: as the printer is set


def test_every_copy_begins_on_a_new_sheet():
    assert sequence(3, 2, True) == [0, 1, 2, None, 0, 1, 2]  # The fourth side stays empty, and nothing follows the last copy.
    assert sequence(1, 3, True) == [0, None, 0, None, 0]
    assert sequence(4, 2, True) == [0, 1, 2, 3] * 2 and sequence(3, 2, False) == [0, 1, 2] * 2
    assert sequence(3, 1, True) == [0, 1, 2]  # Also when the printer makes the copies itself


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
        monkeypatch.setattr(win_print, "system", self.system)
        self.windows, self.answer, self.open = [], None, None

    def about(self, name, before=None):
        told = self.known[name]
        return told

    def setup(self, name, options, owner):
        """The person chooses the second tray, both sides and a sheet that stands."""
        self.setups.append((name, options))
        now = {what: options[what] for what in ("paper", "copies", "gray", "landscape")}
        return {"driver": b"tray 2", "now": {**now, "duplex": "long", "landscape": False}, "changed": ["duplex", *(["landscape"] if options["landscape"] else [])]}

    def system(self, name, options, owner, span, last):
        """The print window of Windows. answer: what is changed there before it is closed with OK, None for closing it"""
        self.windows.append({"printer": name, "span": span, "last": last, **options})
        if self.open:
            self.open.wait(8)
        if self.answer is None:
            return None
        now = {what: options[what] for what in ("paper", "copies", "gray", "layout", "duplex")}
        if self.answer.get("printer", name) != name:  # It begins with its own settings there, apart from what was chosen and it can do.
            told = self.known[self.answer["printer"]]
            entries = {"gray": [(value, "") for value in ((False, True) if told["color"] else (True,))], "paper": [(one["id"], "") for one in told["papers"]],
                       "duplex": [(value, "") for value in (("off", "long", "short") if told["duplex"] else ("off",))]}
            now = {**carried(options["wish"], told["now"], entries), "copies": options["copies"], "layout": options["layout"]}
        changed = {what: value for what, value in self.answer.items() if what in now}
        return {"printer": self.answer.get("printer", name), "driver": b"once", "now": {**now, **changed}, "changed": ["copies", *changed],
                "span": self.answer.get("span", span)}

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


def unfold(page):
    """The settings that are not needed every time"""
    if not page.evaluate("document.querySelector('#print-more').open"):
        page.click("#print-more summary")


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
        # In the middle, the page on the left and what can be chosen on the right
        box, sheet, side = dialog.bounding_box(), loc("#print-paper").bounding_box(), loc("#print-printer").bounding_box()
        assert 900 < box["width"] < 1000 and box["height"] < 800 and box["x"] > 200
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
        # What is needed every time is in sight. The rest is folded, and told in short.
        for name in ("printer", "range", "copies", "layout", "color"):
            expect(loc(f"#print-{name}")).to_be_in_viewport(ratio=1)
        for name in ("sheet", "fit", "duplex", "filter", "marks", "setup", "system"):
            expect(loc(f"#print-{name}")).to_be_hidden()
        expect(loc("#print-more-now")).to_have_text("A4、單面")
        unfold(page)
        loc("#print-copies").fill("2")
        loc("#print-color").select_option("gray")
        loc("#print-duplex").select_option("long")
        loc("#print-sheet").select_option("8")
        loc("#print-fit").select_option("actual")
        loc("#print-range").fill("1, 3")
        expect(loc("#print-count")).to_have_text("共 2 頁 × 2 份")
        expect(loc("#print-picture")).to_have_class("is-gray")
        paper, shown = loc("#print-paper").bounding_box(), loc("#print-picture").bounding_box()
        assert shown["width"] / paper["width"] == pytest.approx(210 / 297, rel=0.02)  # A4 in the middle of A3
        page.click("#print-more summary")
        expect(loc("#print-more-now")).to_have_text("A3、實際大小、雙面")
        page.click("#print-go")
        expect(dialog).to_be_hidden()
        assert until(lambda: len(office.jobs) == 2)
        job = office.jobs[1]
        assert (job["copies"], job["gray"], job["duplex"], job["paper"], job["fit"], len(job["pages"])) == (2, True, "long", 8, "actual", 4)
        # A printer that cannot do something does not offer it, and is remembered.
        page.keyboard.press("Control+p")
        loc("#print-printer").select_option("Label")
        expect(loc("#print-color option")).to_have_text(["黑白"])
        unfold(page)
        expect(loc("#print-sheet")).to_be_visible()
        expect(loc("#print-duplex-row")).to_be_hidden()
        page.click("#print-more summary")
        page.click("#print-close")
        page.keyboard.press("Control+p")
        expect(loc("#print-printer")).to_have_value("Label")
        # The settings of the driver go along with the pages. Whoever unfolds them finds them unfolded the next time.
        unfold(page)
        page.click("#print-close")
        page.keyboard.press("Control+p")
        expect(loc("#print-setup")).to_be_visible()
        loc("#print-printer").select_option("Office Color")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-setup")
        expect(loc("#print-duplex")).to_have_value("long")
        assert office.setups[-1][1]["driver"] is None and office.setups[-1][1]["landscape"] is False
        # It opens with what was chosen here, and what is not changed there stays.
        loc("#print-layout").select_option("landscape")
        loc("#print-color").select_option("gray")
        loc("#print-copies").fill("3")
        loc("#print-sheet").select_option("8")
        page.click("#print-setup")
        expect(loc("#print-layout")).to_have_value("portrait")  # That was changed there.
        expect(loc("#print-go")).to_be_enabled()
        given = office.setups[-1][1]
        assert (given["landscape"], given["gray"], given["copies"], given["paper"], given["driver"]) == (True, True, 3, 8, b"tray 2")
        assert [loc(f"#print-{what}").input_value() for what in ("color", "copies", "sheet", "duplex")] == ["gray", "3", "8", "long"]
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
        expect(loc("#print-copies")).to_be_hidden()  # There is one file.
        page.click("#print-go")
        assert until(lambda: len(asked) == 1)
        expect(loc("#print-go")).to_be_enabled()  # Closed without a name: nothing happens.
        page.click("#print-go")
        expect(dialog).to_be_hidden()
        assert asked == ["未命名文件_列印.pdf"] * 2 and office.jobs[-1]["output"] == str(tmp_path / "p.pdf")
        # The window of the system is still there for those who want it.
        page.keyboard.press("Control+p")
        loc("#print-printer").select_option("Office Color")
        expect(loc("#print-go")).to_be_enabled()
        unfold(page)
        page.click("#print-system")
        assert until(lambda: len(office.windows) == 1)
        expect(loc("#print-go")).to_be_enabled()  # Closed there: nothing is printed, and this window stays.
        assert dialog.is_visible() and not app.errors


def test_only_a_known_printer_and_real_pages(tmp_path, monkeypatch):
    from foldpdf.server import FoldPDFServer

    office, server = Printer(monkeypatch), FoldPDFServer()
    try:
        app = server.app_state
        app.open_in_new_tab(document(tmp_path / "a.pdf", 2))
        job = app.prints.prepare(app.session, {"revision": app.session.revision})["id"]
        for copies in (0, 1000, 1.6, "2", "", None, True):
            with pytest.raises(PDFEngineError, match="份數"):
                app.prints.send(job, {"printer": "Label", "pages": [1], "copies": copies})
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


@browser_test
def test_the_pages_to_print_are_chosen_where_they_can_be_seen(tmp_path, monkeypatch):
    """Page numbers could only be written after a choice in a list, where nobody found them."""
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 9)) as app:
        page, loc = app.page, app.page.locator
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        expect(loc("#print-range")).to_be_in_viewport(ratio=1)
        expect(loc("#print-scope input[value=all]")).to_be_checked()
        expect(loc("#print-scope input[value=selected]")).to_be_hidden()
        # The Tab key passes the field by. A click or a number chooses it.
        loc("#print-scope input[value=all]").focus()
        page.keyboard.press("Tab")
        expect(loc("#print-range")).to_be_focused()
        expect(loc("#print-count")).to_have_text("共 9 頁")
        page.keyboard.type("2-4, 7")
        expect(loc("#print-scope input[value=custom]")).to_be_checked()
        expect(loc("#print-count")).to_have_text("共 4 頁")
        unfold(page)
        loc("#print-filter").select_option("even")
        expect(loc("#print-count")).to_have_text("共 2 頁")
        loc("#print-filter").select_option("all")
        loc("#print-scope").get_by_text("目前頁面").click()
        expect(loc("#print-count")).to_have_text("共 1 頁")
        loc("#print-range").click()  # What was written there is still there.
        expect(loc("#print-count")).to_have_text("共 4 頁")
        loc("#print-range").fill("")
        expect(loc("#print-message")).to_contain_text("請輸入頁碼")
        expect(loc("#print-go")).to_be_disabled()
        loc("#print-range").fill("12")
        expect(loc("#print-message")).to_contain_text("沒有符合的頁面")
        page.keyboard.press("Enter")
        expect(loc("#print-dialog")).to_be_visible()
        loc("#print-range").fill("8-6")
        expect(loc("#print-go")).to_be_enabled()
        page.keyboard.press("Enter")  # Prints, as everywhere in this window
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 1) and len(office.jobs[0]["pages"]) == 3
        for size in ((1000, 620), (700, 600), (1766, 1202)):  # Also in a small window everything can be reached.
            page.set_viewport_size({"width": size[0], "height": size[1]})
            page.keyboard.press("Control+p")
            expect(loc("#print-go")).to_be_enabled()
            expect(loc("#print-go")).to_be_in_viewport(ratio=1) if size[0] > 700 else None
            unfold(page)
            loc("#print-marks").scroll_into_view_if_needed()
            expect(loc("#print-marks")).to_be_in_viewport()
            page.click("#print-close")
        assert app.errors == []


@browser_test
def test_without_unsaved_marks_the_page_is_printed_as_it_was_saved(tmp_path, monkeypatch):
    """What had been saved and could still be changed was left out together with what had not. The sheet was empty."""
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, loc = app.page, app.page.locator

        def prints(marks):
            page.keyboard.press("Control+p")
            expect(loc("#print-go")).to_be_enabled()
            unfold(page)
            if marks is None:
                expect(loc("#print-marks")).to_be_disabled()  # There is nothing to leave out.
            elif not marks:
                with page.expect_response(lambda r: "/api/doc/print_preview" in r.url):
                    loc("#print-marks").uncheck()
                expect(loc("#print-go")).to_be_enabled()
            jobs = len(office.jobs)
            page.click("#print-go")
            expect(loc("#print-dialog")).to_be_hidden()
            assert until(lambda: len(office.jobs) == jobs + 1)
            return [image for _size, image in office.jobs[-1]["pages"]]

        def save(name):
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            download.value.save_as(tmp_path / name)
            expect(loc("#status-save")).to_have_text("已儲存")
            return of_file(tmp_path / name, 1)

        sheet = blank(page)
        page.mouse.dblclick(sheet["x"] + 60, sheet["y"] + 90)
        expect(loc(".inline-textbox-input")).to_be_focused()
        page.keyboard.insert_text("步驟一　確認設備連線")
        page.keyboard.press("Control+Enter")
        leave(page)
        page.evaluate(PASTE, shot(330, 145, "#81cbd6"))
        assert until(lambda: count(page) == 2)
        leave(page)
        never = prints(False)  # Nothing was saved yet.
        assert (never[0] > 248).all()
        kept = save("one.pdf")
        assert (kept[0] < 248).any(axis=2).sum() > 5000
        assert same(prints(None), kept)
        # A new arrow is left out, and nothing else.
        sheet = at_rest(loc(".page-overlay-layer").first)
        drag(page, "arrow", (sheet["x"] + 60, sheet["y"] + 350), (sheet["x"] + 155, sheet["y"] + 395))
        leave(page)
        assert not same(prints(True), kept, 0.0001) and same(prints(False), kept, 0.0001)
        # So is what became of the picture: moved, then deleted, and brought back
        box = loc(".kind-image").bounding_box()
        drag(page, None, (box["x"] + 20, box["y"] + 20), (box["x"] + 60, box["y"] + 160))
        leave(page)
        assert not same(prints(True), kept) and same(prints(False), kept, 0.0001)
        loc(".kind-image").click()
        page.keyboard.press("Delete")
        assert until(lambda: count(page) == 2) and same(prints(False), kept, 0.0001)
        for _ in range(3):
            page.click("#btn-undo")
        assert until(lambda: count(page) == 2) and same(prints(None), kept, 0.0001)
        # The page is turned: that is no mark. What was saved lies on it as it did.
        page.click("#btn-rotate-right")
        assert until(lambda: app.server.app_state.session.pages[0]["rotation"] == 90)
        at_rest(loc(".page-overlay-layer").first)
        turned = [np.rot90(kept[0], -1)]
        assert same(prints(None), turned, 0.02)
        sheet = at_rest(loc(".page-overlay-layer").first)
        drag(page, "rect", (sheet["x"] + 260, sheet["y"] + 200), (sheet["x"] + 330, sheet["y"] + 260))
        leave(page)
        assert same(prints(False), turned, 0.02)
        two = save("two.pdf")
        assert same(prints(None), two, 0.0001)
        assert len(pypdf.PdfReader(tmp_path / "two.pdf").pages) == 1
        # All of it becomes part of the document, as before a watermark. It is there once, as it was then, and does not come back as saved.
        box = loc(".kind-image").bounding_box()
        drag(page, None, (box["x"] + 20, box["y"] + 20), (box["x"] + 150, box["y"] + 90))
        leave(page)
        assert page.evaluate("FoldPDFEditor.commitAnnotations()") and count(page) == 0
        at_rest(loc(".page-overlay-layer").first)
        inside = prints(None)
        assert not same(inside, two)
        sheet = at_rest(loc(".page-overlay-layer").first)
        drag(page, "rect", (sheet["x"] + 360, sheet["y"] + 300), (sheet["x"] + 430, sheet["y"] + 360))
        leave(page)
        assert not same(prints(True), inside, 0.0001) and same(prints(False), inside, 0.0001)
        page.click("#btn-undo")
        page.click("#btn-undo")
        assert until(lambda: count(page) == 3)  # The objects are back,
        at_rest(loc(".page-overlay-layer").first)
        assert not same(prints(True), two) and same(prints(False), two, 0.0001)  # and what was saved is known again.
        assert app.errors == []


@browser_test
def test_changed_words_of_the_document_are_printed_as_they_are_seen(tmp_path, monkeypatch):
    """Leaving out marks that are not saved does not bring back an old amount, and the window says so."""
    from playwright.sync_api import expect, sync_playwright
    from reportlab.pdfgen.canvas import Canvas

    def invoice(amount):
        path = tmp_path / f"{amount}.pdf"
        pdf = Canvas(str(path), pagesize=(500, 600))
        pdf.setFont("Helvetica", 15)
        pdf.drawString(42, 510, f"Amount {amount}")
        pdf.save()
        return path

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, invoice("1234")) as app:
        page, loc = app.page, app.page.locator

        def prints(marks):
            page.keyboard.press("Control+p")
            expect(loc("#print-go")).to_be_enabled()
            unfold(page)
            expect(loc("#print-marks-note")).to_be_visible()
            expect(loc("#print-marks-note")).to_contain_text("改字與頁面調整一律照目前畫面列印")
            if marks is None:
                expect(loc("#print-marks")).to_be_disabled()
            elif not marks:
                with page.expect_response(lambda r: "/api/doc/print_preview" in r.url):
                    loc("#print-marks").uncheck()
                expect(loc("#print-go")).to_be_enabled()
                expect(loc("#print-more-now")).to_contain_text("不含未儲存的圖片與批註")
            jobs = len(office.jobs)
            page.click("#print-go")
            expect(loc("#print-dialog")).to_be_hidden()
            assert until(lambda: len(office.jobs) == jobs + 1)
            return [image for _size, image in office.jobs[-1]["pages"]]

        def change(was, now):
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".overlay-text-block").first.dblclick()
            field = loc(".inline-pdf-text")
            expect(field).to_have_value(f"Amount {was}")
            field.fill(f"Amount {now}")
            page.keyboard.press("Enter")
            expect(field).to_have_count(0)
            leave(page)

        looks = {amount: of_file(invoice(amount), 1) for amount in ("1234", "9999", "5678")}
        assert not same(looks["1234"], looks["9999"], 0.0001)
        assert same(prints(None), looks["1234"], 0.0001)
        change("1234", "9999")
        assert same(prints(None), looks["9999"], 0.0001)  # Only words have changed: there is nothing to leave out.
        sheet = at_rest(loc(".page-overlay-layer").first)
        drag(page, "arrow", (sheet["x"] + 60, sheet["y"] + 350), (sheet["x"] + 155, sheet["y"] + 395))
        leave(page)
        both = prints(True)
        assert not same(both, looks["9999"], 0.0001)
        assert same(prints(False), looks["9999"], 0.0001)  # The new amount, without the arrow
        with page.expect_download():
            page.keyboard.press("Control+s")
        expect(loc("#status-save")).to_have_text("已儲存")
        assert same(prints(None), both, 0.0001)
        change("9999", "5678")
        assert not same(prints(None), both, 0.0001)
        page.click("#btn-undo")
        assert until(lambda: page.evaluate("FoldPDFEditor.savedPayload()") is None) and same(prints(None), both, 0.0001)
        assert app.errors == []


@browser_test
def test_what_was_blacked_out_for_good_does_not_come_back_in_print(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, loc = app.page, app.page.locator
        sheet = blank(page)
        page.evaluate(PASTE, shot(330, 145, "#81cbd6"))
        assert until(lambda: count(page) == 1)
        leave(page)
        with page.expect_download():
            page.keyboard.press("Control+s")
        expect(loc("#status-save")).to_have_text("已儲存")
        page.click('[data-open-drawer="redact"].rail-item')
        page.click("#btn-start-redact-draw")
        at_rest(loc(".page-overlay-layer").first)
        box = loc(".kind-image").bounding_box()
        drag(page, None, (box["x"] - 10, box["y"] - 10), (box["x"] + box["width"] + 10, box["y"] + box["height"] + 10))
        assert until(lambda: page.evaluate("FoldPDFEditor.pending().redactions") == 1)
        page.click("#btn-apply-redactions")
        if loc("#app-confirm-ok").is_visible():
            page.click("#app-confirm-ok")
        assert until(lambda: page.evaluate("FoldPDFEditor.pending().total") == 0)
        sheet = at_rest(loc(".page-overlay-layer").first)
        drag(page, "rect", (sheet["x"] + 60, sheet["y"] + 350), (sheet["x"] + 155, sheet["y"] + 395))
        leave(page)
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        unfold(page)
        with page.expect_response(lambda r: "/api/doc/print_preview" in r.url):
            loc("#print-marks").uncheck()
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-go")
        assert until(lambda: len(office.jobs) == 1)
        image = office.jobs[0]["pages"][0][1]
        assert (np.abs(image - [0x81, 0xCB, 0xD6]).max(axis=2) < 12).sum() == 0 and (image.max(axis=2) < 30).sum() > 5000


@browser_test
def test_pages_that_are_still_being_turned_are_printed_turned(tmp_path, monkeypatch):
    """The window took the pages as they were before, was refused, and said for ever that it was getting ready."""
    import time

    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import _FoldPDFRequestHandler as Handler

    office, plain, slow = Printer(monkeypatch), Handler._send_json, []

    def late(self, *args, **kw):
        if slow and self.path.startswith(slow[0]):
            time.sleep(0.7)
        return plain(self, *args, **kw)

    monkeypatch.setattr(Handler, "_send_json", late)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, loc = app.page, app.page.locator
        slow.append("/api/doc/rotate")
        page.click("#btn-rotate-right")
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-go")
        assert until(lambda: len(office.jobs) == 1)
        (width, height), _image = office.jobs[0]["pages"][0]
        assert width > height
        expect(loc("#print-dialog")).to_be_hidden()
        # A refusal is told, also after the printer has answered.
        monkeypatch.setattr(app.server.app_state.prints, "prepare", lambda *a: (_ for _ in ()).throw(PDFEngineError("無法準備這份文件。")))
        page.keyboard.press("Control+p")
        expect(loc("#print-sheet")).to_have_value("9")
        page.wait_for_timeout(300)
        expect(loc("#print-message")).to_have_text("無法準備這份文件。")
        expect(loc("#print-go")).to_be_disabled()


@browser_test
def test_all_sheets_can_lie_the_same_way(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    for n, size in enumerate(((595, 842), (842, 595))):
        document(tmp_path / f"{n}.pdf", 1, size)
    both = pypdf.PdfWriter()
    for n in range(2):
        both.append(tmp_path / f"{n}.pdf")
    both.write(tmp_path / "both.pdf")
    with sync_playwright() as playwright, App(playwright, tmp_path / "both.pdf") as app:
        page, loc = app.page, app.page.locator
        shape = lambda what: (lambda b: b["width"] / b["height"])(loc(what).bounding_box())  # noqa: E731
        wide, high = 297 / 210, 210 / 297
        for layout, sheets in (("auto", (high, wide)), ("landscape", (wide, wide)), ("portrait", (high, high))):
            page.keyboard.press("Control+p")
            expect(loc("#print-go")).to_be_enabled()
            expect(loc("#print-layout")).to_have_value("auto")  # It is chosen anew for every print.
            loc("#print-layout").select_option(layout)
            for n, (sheet, own) in enumerate(zip(sheets, (high, wide))):
                expect(loc("#print-go")).to_be_enabled()
                assert shape("#print-paper") == pytest.approx(sheet, rel=0.02), (layout, n)
                assert shape("#print-picture") == pytest.approx(own, rel=0.02)  # The page itself stays upright and whole.
                outer, inner = loc("#print-paper").bounding_box(), loc("#print-picture").bounding_box()
                assert inner["width"] <= outer["width"] * 1.005 and inner["height"] <= outer["height"] * 1.005
                if not n:
                    page.click("#print-next")
            page.click("#print-go")
            expect(loc("#print-dialog")).to_be_hidden()
            assert until(lambda: office.jobs and office.jobs[-1]["layout"] == layout)
            assert [win_print.lies(size, layout) for size, _image in office.jobs[-1]["pages"]] == [sheet > 1 for sheet in sheets]


@browser_test
def test_the_print_window_of_windows_begins_with_what_was_chosen_and_tells_it_back(tmp_path, monkeypatch):
    """It was the preview of the browser, which knew nothing of colors, copies, paper and printer."""
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 6)) as app:
        page, dialog, loc = app.page, app.page.locator("#print-dialog"), app.page.locator

        def begin():
            page.keyboard.press("Control+p")
            expect(loc("#print-go")).to_be_enabled()
            unfold(page)
            assert [loc(f"#print-{what}").input_value() for what in ("color", "copies", "layout")] == ["color", "1", "auto"]  # As always

        def printed(jobs):
            expect(dialog).to_be_hidden()
            assert until(lambda: len(office.jobs) == jobs)
            return office.jobs[-1]

        begin()
        loc("#print-layout").select_option("landscape")
        loc("#print-color").select_option("gray")
        loc("#print-copies").fill("2")
        loc("#print-duplex").select_option("short")
        loc("#print-sheet").select_option("8")
        loc("#print-range").fill("2-4")
        # Closed without printing, everything stays as it was.
        page.click("#print-system")
        assert until(lambda: len(office.windows) == 1)
        given = office.windows[0]
        assert {what: given[what] for what in ("printer", "layout", "lying", "gray", "copies", "duplex", "paper", "span", "last")} == {
            "printer": "Office Color", "layout": "landscape", "lying": False, "gray": True, "copies": 2, "duplex": "short", "paper": 8, "span": (2, 4), "last": 6}
        expect(loc("#print-go")).to_be_enabled()
        assert given["wish"] == {"duplex": "short", "gray": True, "paper": 8}  # These go along to another printer.
        assert not office.jobs and loc("#print-layout").input_value() == "landscape" and loc("#print-range").input_value() == "2-4"
        # Nothing is changed there: it is printed as chosen here.
        office.answer = {}
        page.click("#print-system")
        job = printed(1)
        assert (job["layout"], job["gray"], job["copies"], job["duplex"], job["paper"], len(job["pages"])) == ("landscape", True, 2, "short", 8, 6)
        # What is changed there is printed, and the rest as chosen here.
        begin()
        loc("#print-layout").select_option("landscape")
        office.answer = {"gray": True, "copies": 3, "span": (5, 5)}
        page.click("#print-system")
        job = printed(2)
        assert (job["layout"], job["gray"], job["copies"], job["paper"], len(job["pages"])) == ("landscape", True, 3, 9, 3)
        begin()
        loc("#print-range").fill("2-4")
        office.answer = {"layout": "landscape", "span": (1, 6)}
        page.click("#print-system")
        job = printed(3)
        assert (job["layout"], job["gray"], len(job["pages"])) == ("landscape", False, 6)
        # Pages that lie as they do stay so when nothing else is said.
        begin()
        office.answer = {}
        page.click("#print-system")
        assert printed(4)["layout"] == "auto" and office.windows[-1]["layout"] == "auto" and office.windows[-1]["wish"] == {}
        # Pages that do not follow each other are not for that window to change.
        begin()
        loc("#print-range").fill("1, 3, 6")
        page.click("#print-system")
        job = printed(5)
        assert office.windows[-1]["span"] is None and len(job["pages"]) == 3
        # Another printer: what it cannot do is left out, what was chosen here goes along.
        begin()
        loc("#print-layout").select_option("landscape")
        office.answer = {"printer": "Label"}
        page.click("#print-system")
        job = printed(6)
        assert (job["printer"], job["layout"], job["gray"], job["duplex"], job["paper"]) == ("Label", "landscape", True, "off", 9)
        # While it is open, the window of FoldPDF waits. Closing that one drops what comes back.
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        unfold(page)
        loc("#print-layout").select_option("landscape")
        loc("#print-copies").fill("2")
        office.open = threading.Event()
        page.click("#print-system")
        expect(loc("#print-message")).to_have_text("系統列印視窗已開啟，已帶入：橫向、黑白、A4、2 份。")
        expect(loc("#print-go")).to_be_disabled()
        page.click("#print-close")
        expect(dialog).to_be_hidden()
        office.open.set()
        page.wait_for_timeout(400)
        assert len(office.jobs) == 6 and app.errors == []


def test_the_system_window_gets_the_same_sheets(tmp_path):
    from foldpdf.printing import PrintQueue, print_html

    queue = PrintQueue(tmp_path)
    queue.jobs["j"] = (document(tmp_path / "a.pdf"), "a.pdf", [{"width": 595, "height": 842}, {"width": 842, "height": 595}])
    for layout, first, second in (("auto", "595.28pt 841.89pt", "841.89pt 595.28pt"), ("landscape", "841.89pt 595.28pt", "841.89pt 595.28pt"),
                                  ("portrait", "595.28pt 841.89pt", "595.28pt 841.89pt")):
        page = print_html(queue, "t", {"job": "j", "paper": "a4", "layout": layout})
        assert f"@page p0 {{size:{first};" in page and f"@page p1 {{size:{second};" in page
    with pytest.raises(PDFEngineError):
        print_html(queue, "t", {"job": "j", "layout": "x; }"})


@browser_test
def test_a_printer_that_does_not_answer_leaves_the_window_of_the_system(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    Printer(monkeypatch)

    def gone(*a):
        raise PDFEngineError("印表機暫時無法使用。")
    monkeypatch.setattr(win_print, "about", gone)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, loc = app.page, app.page.locator
        page.keyboard.press("Control+p")
        expect(loc("#print-message")).to_contain_text("印表機暫時無法使用。")
        expect(loc("#print-system")).to_be_enabled()  # It is unfolded for that.
        expect(loc("#print-system")).to_be_in_viewport()
        expect(loc("#print-go")).to_be_disabled()


@browser_test
def test_a_wrong_number_of_copies_is_not_printed(tmp_path, monkeypatch):
    """Nothing, 0, 1.6 and 1000 were turned into 1, 1, 2 and 999, and printed."""
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 3)) as app:
        page, loc, field = app.page, app.page.locator, app.page.locator("#print-copies")
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        unfold(page)
        for wrong in ("", "0", "1.6", "1000", "-2"):
            field.fill(wrong)
            expect(loc("#print-message")).to_have_text("份數請輸入 1 到 999 的整數。")
            expect(loc("#print-count")).to_have_text("共 3 頁")
            expect(field).to_have_attribute("aria-invalid", "true")
            for button in ("go", "system", "setup"):
                expect(loc(f"#print-{button}")).to_be_disabled()
            # Neither Enter nor Ctrl+P gets past it. Both lead back to the field.
            page.keyboard.press("Enter")
            loc("#print-layout").focus()
            page.keyboard.press("Control+p")
            expect(field).to_be_focused()
        loc("#print-layout").select_option("landscape")  # Another choice does not make it right,
        expect(loc("#print-go")).to_be_disabled()
        loc("#print-printer").select_option("Label")  # nor does another printer.
        expect(loc("#print-color option")).to_have_text(["黑白"])
        expect(loc("#print-go")).to_be_disabled()
        loc("#print-printer").select_option("Microsoft Print to PDF")  # It makes one file, whatever stands there.
        expect(loc("#print-go")).to_be_enabled()
        loc("#print-printer").select_option("Office Color")
        expect(loc("#print-go")).to_be_disabled()
        assert not office.jobs and not office.windows
        field.fill("2")
        expect(loc("#print-message")).to_have_text("")
        expect(loc("#print-count")).to_have_text("共 3 頁 × 2 份")
        field.press("Enter")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 1) and office.jobs[0]["copies"] == 2 and app.errors == []


@browser_test
def test_after_a_printer_that_does_not_answer_another_way_is_open(tmp_path, monkeypatch):
    """The window advised the print window of the system, and its button could not be pressed."""
    import time

    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    plain = win_print.about

    def about(name, before=None):
        if name == "Label":
            time.sleep(0.6)
            raise PDFEngineError("印表機暫時無法使用。")
        return plain(name, before)
    monkeypatch.setattr(win_print, "about", about)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 3)) as app:
        page, loc = app.page, app.page.locator
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        loc("#print-color").select_option("gray")
        loc("#print-printer").select_option("Label")
        expect(loc("#print-message")).to_have_text("正在詢問印表機…")
        for button in ("go", "system", "setup"):
            expect(loc(f"#print-{button}")).to_be_disabled()
        expect(loc("#print-message")).to_contain_text("印表機暫時無法使用。")
        expect(loc("#print-system")).to_be_enabled()
        expect(loc("#print-go")).to_be_disabled()
        expect(loc("#print-setup")).to_be_disabled()
        # Looking through the pages changes nothing of that. Without pages there is nothing to print in any way.
        page.click("#print-next")
        expect(loc("#print-position")).to_contain_text("2 / 3")
        expect(loc("#print-system")).to_be_enabled()
        expect(loc("#print-message")).to_contain_text("印表機暫時無法使用。")
        loc("#print-range").fill("9")
        expect(loc("#print-system")).to_be_disabled()
        expect(loc("#print-message")).to_contain_text("沒有符合的頁面")
        loc("#print-range").fill("2")
        expect(loc("#print-system")).to_be_enabled()
        loc("#print-printer").select_option("Office Color")
        expect(loc("#print-go")).to_be_enabled()
        expect(loc("#print-message")).to_have_text("")
        expect(loc("#print-color")).to_have_value("gray")
        loc("#print-printer").select_option("Label")
        expect(loc("#print-system")).to_be_enabled()
        with page.expect_response(lambda r: "/api/doc/print_view" in r.url) as answer:
            page.click("#print-system")
        assert "grayscale(1)" in answer.value.text() and not office.jobs and app.errors == []


@browser_test
def test_what_was_chosen_goes_along_to_another_printer(tmp_path, monkeypatch):
    """It was lost when the printer was changed in FoldPDF, and kept when it was changed in the window of Windows."""
    from copy import deepcopy

    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    office.known["Copy Room"] = deepcopy(office.known["Office Color"])
    office.known["Copy Room"]["now"] = {"paper": 8, "copies": 1, "gray": False, "duplex": "long", "landscape": False}
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 3)) as app:
        page, loc = app.page, app.page.locator
        values = lambda: [loc(f"#print-{what}").input_value() for what in ("copies", "color", "sheet", "duplex", "layout")]  # noqa: E731

        def begin():
            page.keyboard.press("Control+p")
            loc("#print-printer").select_option("Office Color")
            expect(loc("#print-go")).to_be_enabled()
            unfold(page)
            assert values() == ["1", "color", "9", "off", "auto"]  # Every print begins with what the printer says.

        begin()
        # Nothing was chosen: the other one prints as it is set.
        loc("#print-printer").select_option("Copy Room")
        expect(loc("#print-go")).to_be_enabled()
        assert values() == ["1", "color", "8", "long", "auto"]
        page.click("#print-close")
        begin()
        loc("#print-copies").fill("3")
        loc("#print-color").select_option("gray")
        loc("#print-duplex").select_option("short")
        loc("#print-layout").select_option("landscape")
        loc("#print-printer").select_option("Copy Room")
        expect(loc("#print-go")).to_be_enabled()
        assert values() == ["3", "gray", "8", "short", "landscape"]  # Chosen, except the paper
        # What a printer cannot do is told, and comes back with one that can.
        loc("#print-sheet").select_option("8")
        loc("#print-printer").select_option("Label")
        expect(loc("#print-message")).to_have_text("「Label」不支援雙面、A3，已改用它的設定。")
        expect(loc("#print-go")).to_be_enabled()
        assert loc("#print-copies").input_value() == "3" and loc("#print-sheet").input_value() == "9"
        loc("#print-printer").select_option("Office Color")
        expect(loc("#print-go")).to_be_enabled()
        expect(loc("#print-message")).to_have_text("")
        assert values() == ["3", "gray", "8", "short", "landscape"]
        # The same when it is changed in the window of Windows. Something else than what was chosen is not printed unseen.
        office.answer = {"printer": "Label"}
        page.click("#print-system")
        expect(loc("#print-message")).to_have_text("「Label」不支援雙面、A3，已改用它的設定。請確認後再按「列印」。")
        expect(loc("#print-go")).to_be_enabled()
        assert not office.jobs
        page.click("#print-go")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 1)
        job = office.jobs[0]
        assert (job["printer"], job["copies"], job["duplex"], job["paper"], job["layout"]) == ("Label", 3, "off", 9, "landscape")
        begin()
        loc("#print-copies").fill("2")
        office.answer = {"printer": "Copy Room"}
        page.click("#print-system")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 2)
        job = office.jobs[1]
        assert (job["printer"], job["copies"], job["duplex"], job["paper"]) == ("Copy Room", 2, "long", 8) and app.errors == []


@browser_test
def test_the_window_of_a_driver_answers_only_the_print_window_that_opened_it(tmp_path, monkeypatch):
    """A slow answer changed the next print, and while it was awaited pages could be sent without it."""
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    plain, opened, close = office.setup, [], []

    def setup(name, options, owner):
        event = threading.Event()
        close.append(event)
        opened.append(name)
        event.wait(10)
        return plain(name, options, owner)
    monkeypatch.setattr(win_print, "setup", setup)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 3)) as app:
        page, loc = app.page, app.page.locator
        prints = app.server.app_state.prints

        def begin():
            page.keyboard.press("Control+p")
            expect(loc("#print-go")).to_be_enabled()
            unfold(page)

        def waiting(n):
            page.click("#print-setup")
            assert until(lambda: len(opened) == n)
            for button in ("go", "system", "setup"):
                expect(loc(f"#print-{button}")).to_be_disabled()

        begin()
        waiting(1)
        for key in ("Control+p", "Enter"):
            page.keyboard.press(key)
        loc("#print-copies").press("Enter")
        page.click("#print-close")  # It can be left at any time.
        begin()
        loc("#print-duplex").select_option("short")
        waiting(2)
        with page.expect_response(lambda r: "/api/print/setup" in r.url):
            close[0].set()
        page.wait_for_timeout(200)
        # The first one is over: it changes nothing, and does not end the waiting for the second.
        expect(loc("#print-go")).to_be_disabled()
        assert loc("#print-duplex").input_value() == "short" and prints.setups == {}
        with page.expect_response(lambda r: "/api/print/setup" in r.url):
            close[1].set()
        expect(loc("#print-go")).to_be_enabled()
        expect(loc("#print-duplex")).to_have_value("long")
        assert prints.setups == {"Office Color": b"tray 2"}
        # Another printer in the meantime ends it as well.
        waiting(3)
        loc("#print-printer").select_option("Label")
        expect(loc("#print-go")).to_be_enabled()
        with page.expect_response(lambda r: "/api/print/setup" in r.url):
            close[2].set()
        page.wait_for_timeout(200)
        assert loc("#print-printer").input_value() == "Label" and loc("#print-message").inner_text().startswith("「Label」不支援雙面")
        assert not office.jobs and app.errors == []


@browser_test
def test_real_size_is_for_one_print_and_tells_what_is_cut(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a3.pdf", 1, (842, 1191)), document(tmp_path / "a4.pdf", 2)) as app:
        page, loc = app.page, app.page.locator
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        unfold(page)
        loc("#print-fit").select_option("actual")
        expect(loc("#print-go")).to_be_enabled()
        expect(loc("#print-message")).to_have_text("")  # A4 on A4
        page.click("#print-cancel")
        page.locator(".doc-tab[data-tab-id]").first.click()
        expect(page.locator(".doc-tab.active")).to_contain_text("a3.pdf")
        page.keyboard.press("Control+p")
        expect(loc("#print-go")).to_be_enabled()
        expect(loc("#print-fit")).to_have_value("fit")
        loc("#print-fit").select_option("actual")
        expect(loc("#print-message")).to_contain_text("超出紙張的部分不會印出")
        loc("#print-sheet").select_option("8")
        expect(loc("#print-message")).to_have_text("")
        expect(loc("#print-go")).to_be_enabled()
        assert app.errors == []


@browser_test
def test_very_many_copies_are_asked_for_once_more(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    monkeypatch.setattr(win_print, "send", lambda name, title, pages, options, output="", report=None: office.jobs.append((options["copies"], len(pages))))
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 5)) as app:
        page, loc, ask = app.page, app.page.locator, app.page.locator("#app-confirm-dialog")

        def begin(copies):
            page.keyboard.press("Control+p")
            expect(loc("#print-go")).to_be_enabled()
            loc("#print-copies").fill(copies)
        begin("59")
        page.click("#print-go")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: office.jobs == [(59, 5)]) and not ask.is_visible()
        begin("60")
        page.keyboard.press("Enter")
        expect(ask).to_contain_text("「Office Color」列印 5 頁 × 60 份，共 300 頁（彩色、單面）")
        page.keyboard.press("Escape")
        expect(ask).to_be_hidden()
        expect(loc("#print-dialog")).to_be_visible()
        assert len(office.jobs) == 1 and loc("#print-copies").input_value() == "60"
        page.click("#print-go")
        page.click("#app-confirm-ok")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 2)
        # Also when the number comes from the window of Windows
        begin("1")
        unfold(page)
        office.answer = {"copies": 200}
        page.click("#print-system")
        expect(ask).to_contain_text("5 頁 × 200 份，共 1000 頁")
        page.keyboard.press("Escape")
        expect(loc("#print-go")).to_be_enabled()
        assert len(office.jobs) == 2 and app.errors == []


@browser_test
def test_what_the_window_of_windows_shows_last_is_what_is_printed(tmp_path, monkeypatch):
    """After a look at another printer there, its list said A4 on one side without colors, and A3 on both sides in colors was printed."""
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    shown = {}

    def system(name, options, owner, span, last):
        office.windows.append(options)
        return {"printer": shown.get("printer", name), "driver": b"once", "changed": ["copies"], "span": span,
                "now": {"copies": options["copies"], "layout": options["layout"], **{what: shown[what] for what in ("gray", "paper", "duplex")}}}
    monkeypatch.setattr(win_print, "system", system)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 1, (842, 1191))) as app:
        page, loc, ask = app.page, app.page.locator, app.page.locator("#app-confirm-dialog")

        def begin(printer="Office Color"):
            page.keyboard.press("Control+p")
            loc("#print-printer").select_option(printer)
            expect(loc("#print-go")).to_be_enabled()
            unfold(page)

        def chosen():
            begin()
            loc("#print-sheet").select_option("8")
            loc("#print-duplex").select_option("short")
            loc("#print-color").select_option("gray")
            loc("#print-color").select_option("color")
        # As chosen: printed at once
        chosen()
        shown.update(gray=False, paper=8, duplex="short")
        page.click("#print-system")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 1)
        # Something else, although nobody changed it: both windows say the same, and it waits for a look.
        chosen()
        shown.update(gray=True, paper=9, duplex="off")
        page.click("#print-system")
        expect(loc("#print-message")).to_contain_text("請確認後再按「列印」")
        assert [loc(f"#print-{what}").input_value() for what in ("color", "sheet", "duplex")] == ["gray", "9", "off"] and len(office.jobs) == 1
        page.click("#print-go")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 2)
        assert [office.jobs[1][what] for what in ("gray", "paper", "duplex")] == [True, 9, "off"]
        # On a printer that cannot do it, that was told already. Its settings are printed without asking again.
        chosen()
        loc("#print-printer").select_option("Label")
        expect(loc("#print-message")).to_contain_text("不支援彩色、雙面、A3")
        expect(loc("#print-go")).to_be_enabled()
        page.click("#print-system")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 3) and office.jobs[2]["printer"] == "Label"
        assert office.windows[-1]["wish"] == {"gray": False, "paper": 8, "duplex": "short"}  # For the way back in there
        # And from there back to the one that can: as it was chosen first.
        chosen()
        loc("#print-printer").select_option("Label")
        expect(loc("#print-go")).to_be_enabled()
        shown.update(printer="Office Color", gray=False, paper=8, duplex="short")
        page.click("#print-system")
        expect(loc("#print-dialog")).to_be_hidden()
        assert until(lambda: len(office.jobs) == 4)
        assert [office.jobs[3][what] for what in ("printer", "gray", "paper", "duplex")] == ["Office Color", False, 8, "short"]
        assert not ask.is_visible() and app.errors == []


@browser_test
def test_smaller_paper_and_wrong_copies_from_the_window_of_windows_are_noticed(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    office = Printer(monkeypatch)
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a3.pdf", 1, (842, 1191))) as app:
        page, loc, ask = app.page, app.page.locator, app.page.locator("#app-confirm-dialog")

        def begin():
            page.keyboard.press("Control+p")
            expect(loc("#print-go")).to_be_enabled()
            unfold(page)
            loc("#print-sheet").select_option("8")
            loc("#print-fit").select_option("actual")
            expect(loc("#print-go")).to_be_enabled()
        office.answer = {"paper": 9}
        for n, (button, fit) in enumerate((("#app-confirm-ok", "fit"), ("#app-confirm-alt", "actual")), 1):
            begin()
            page.click("#print-system")
            expect(ask).to_be_visible()
            expect(ask).to_contain_text("超出紙張的部分不會印出")
            page.keyboard.press("Escape")  # Back in the print window, with the paper that was chosen there
            expect(ask).to_be_hidden()
            expect(loc("#print-dialog")).to_be_visible()
            assert len(office.jobs) == n - 1 and loc("#print-sheet").input_value() == "9"
            page.click("#print-close")
            begin()
            page.click("#print-system")
            page.click(button)
            expect(loc("#print-dialog")).to_be_hidden()
            assert until(lambda: len(office.jobs) == n)
            assert (office.jobs[-1]["paper"], office.jobs[-1]["fit"]) == (9, fit)
        begin()
        office.answer = {"copies": 1000}
        page.click("#print-system")
        expect(loc("#print-message")).to_have_text("份數請輸入 1 到 999 的整數。")
        expect(loc("#print-copies")).to_be_focused()
        assert loc("#print-copies").input_value() == "1000" and len(office.jobs) == 2 and app.errors == []
