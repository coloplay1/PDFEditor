"""What people see after saving: the name of the file and the way to its folder."""
import json
import sys
import urllib.error
import urllib.request

import pytest

from foldpdf import shell_integration
from foldpdf.pdf_engine import PDFEngineError
from tests.test_speech import App, browser_test, make


def test_explorer_opens_with_the_file_selected(tmp_path, monkeypatch):
    calls = []
    file = tmp_path / "報價單, 第 2 版.pdf"
    file.write_bytes(b"x")
    monkeypatch.setattr(shell_integration.sys, "platform", "win32")
    monkeypatch.setattr(shell_integration.subprocess, "Popen", calls.append)
    monkeypatch.setattr(shell_integration.os, "startfile", calls.append, raising=False)
    shell_integration.show_in_folder(str(file))
    shell_integration.show_in_folder(str(tmp_path))
    file.unlink()
    shell_integration.show_in_folder(str(file))  # Moved or deleted since then
    assert calls == [f'explorer.exe /select,"{file}"', str(tmp_path), str(tmp_path)]
    with pytest.raises(PDFEngineError, match="找不到"):
        shell_integration.show_in_folder(str(tmp_path / "gone" / "a.pdf"))


@pytest.mark.skipif(sys.platform == "win32", reason="Opens a window")
@browser_test
def test_saving_shows_the_name_and_the_folder(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    import foldpdf.server as server_module

    shown = []
    monkeypatch.setattr(server_module, "show_in_folder", shown.append)
    target = tmp_path / "輸出" / "報價單 第 2 版.pdf"
    target.parent.mkdir()
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", [[(60, 100, 14, "第一頁")]])) as app:
        page, notice = app.page, app.page.locator("#saved-notice")
        app.server.app_state.native_dialogs["save_file"] = lambda name: str(target)
        page.reload()
        expect(page.locator("#splash-overlay")).to_be_hidden()
        expect(page.locator(".reader-text span").first).to_be_visible()
        expect(notice).to_be_hidden()
        page.keyboard.press("Control+Shift+S")
        expect(notice).to_be_visible()
        assert target.is_file()
        expect(page.locator("#saved-notice-name")).to_have_text("報價單 第 2 版.pdf")
        expect(page.locator("#saved-notice-folder")).to_have_text(str(target.parent))
        # In the middle at the bottom, and nothing else says the same.
        box, size = notice.bounding_box(), page.viewport_size
        assert abs(box["x"] + box["width"] / 2 - size["width"] / 2) < 2 and box["y"] + box["height"] < size["height"]
        expect(page.locator("#action-feedback")).to_be_hidden()
        expect(page.locator(".toast")).to_have_count(0)
        # It waits while the pointer is on it.
        page.mouse.move(box["x"] + 60, box["y"] + 20)
        page.wait_for_timeout(8600)
        expect(notice).to_be_visible()
        page.click("#saved-notice-open")
        expect(notice).to_be_hidden()
        assert shown == [str(target)]

        # Goes away by itself, or with the button.
        page.mouse.move(10, 300)
        page.keyboard.press("Control+Shift+S")
        expect(notice).to_be_visible()
        page.click("#saved-notice-close")
        expect(notice).to_be_hidden()
        page.mouse.move(10, 300)
        page.keyboard.press("Control+Shift+S")
        expect(notice).to_be_visible()
        page.wait_for_timeout(8600)
        expect(notice).to_be_hidden()

        # Cancelling says so, and other places cannot be opened.
        app.server.app_state.native_dialogs["save_file"] = lambda name: ""
        page.keyboard.press("Control+Shift+S")
        expect(page.locator(".toast", has_text="已取消儲存")).to_be_visible()
        expect(notice).to_be_hidden()
        request = urllib.request.Request(app.server.start().split("?")[0].rstrip("/") + "/api/saved/reveal",
                                         json.dumps({"path": str(tmp_path)}).encode(),
                                         {"Content-Type": "application/json", "X-FoldPDF-Token": app.server.app_state.token})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request)
        assert "找不到這次儲存的檔案" in refused.value.read().decode() and shown == [str(target)]


@browser_test
def test_messages_can_be_read_in_peace(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from reportlab.pdfgen.canvas import Canvas

    from tests.test_speech import App as Reader

    c = Canvas(str(tmp_path / "a.pdf"))
    c.drawString(50, 700, "One line")
    c.save()
    with sync_playwright() as pw, Reader(pw, tmp_path / "a.pdf") as app:
        page, note = app.page, app.page.locator(".toast")
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        expect(page.locator(".overlay-text-block").first).to_be_visible()
        page.click("#btn-te-select-page")
        expect(note).to_contain_text("要改內容請點該段文字。")
        # It does not cover the tools on the right.
        panel, box = page.locator("#right-pane").bounding_box(), note.bounding_box()
        assert box["x"] + box["width"] <= panel["x"]
        assert note.evaluate("e => parseFloat(getComputedStyle(e).fontSize)") >= 14
        # The same message does not pile up.
        page.click("#btn-te-select-page")
        page.wait_for_timeout(200)
        expect(note).to_have_count(1)
        # Longer than a short message, and as long as the pointer is on it
        page.wait_for_timeout(4500)
        expect(note).to_have_count(1)
        note.hover()
        page.wait_for_timeout(6000)
        expect(note).to_have_count(1)
        note.locator(".toast-close").click()
        expect(note).to_have_count(0)
