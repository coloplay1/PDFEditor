"""Exercise the shipped HTML, JS and server together on the Linux CI runner."""
import os
import re
import time
from pathlib import Path

import pytest
from reportlab.pdfgen.canvas import Canvas

from foldpdf.server import FoldPDFAppState, FoldPDFServer, _export_as_shown
from tests.until import compare_tabs, until


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_drafts_across_tabs_and_batch_save(tmp_path: Path):
    from playwright.sync_api import expect, sync_playwright

    def sample(name):
        path = tmp_path / name
        c = Canvas(str(path), pagesize=(500, 600))
        for index in (1, 2):
            c.setFont("Helvetica", 15)
            c.drawString(42, 510, f"Invoice 1234 page {index}")
            c.drawString(42, 440, "Quantity 55")
            c.showPage()
        c.save()
        return path

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(sample("A.pdf"))
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1285, "height": 845})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(12000)
            page.goto(url)
            loc = page.locator
            expect(loc("#right-pane")).to_have_css("width", "54px")
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            expect(loc("#right-pane")).to_have_css("width", "54px")
            expect(loc("#editor-floating-bar")).to_be_hidden()
            assert loc("#word-format-bar").evaluate("e => e.offsetHeight < 50 && e.scrollWidth <= e.clientWidth")
            page.click("#font-preview-trigger")
            expect(loc(".font-preview-row").first).to_be_visible()
            page.keyboard.press("Escape")
            loc(".overlay-text-block").first.dblclick()
            inline = loc(".inline-pdf-text")
            expect(inline).to_have_value("Invoice 1234 page 1")
            inline.fill("cancelled")
            page.keyboard.press("Escape")
            expect(loc(".source-edit")).to_have_count(0)
            loc(".overlay-text-block").first.dblclick()
            inline.fill("Invoice 9999 page 1")
            page.keyboard.press("Enter")
            drafts = loc(".kind-text_edit")
            expect(drafts).to_have_count(1)
            page.click("#btn-te-select-page")
            expect(loc(".toast").last).to_contain_text("已選取本頁 2 行")
            expect(loc(".overlay-text-block.selected")).to_have_count(2)
            page.click("#btn-next-page")
            expect(loc("#input-page-jump")).to_have_value("2")
            page.keyboard.press("Control+a")
            expect(loc(".reader-page-item.is-current .overlay-text-block.selected")).to_have_count(2)
            expect(loc(".overlay-text-block.selected")).to_have_count(2)
            page.click("#btn-prev-page")
            expect(loc("#input-page-jump")).to_have_value("1")
            page.click("#btn-te-select-page")
            expect(loc(".reader-page-item.is-current .overlay-text-block.selected")).to_have_count(2)
            expect(loc(".overlay-text-block.selected")).to_have_count(2)
            page.click("#font-preview-trigger")
            loc(".font-preview-row").last.hover()
            expect(drafts).to_have_count(2)
            page.keyboard.press("Escape")
            expect(drafts).to_have_count(1)
            page.click("#font-preview-trigger")
            loc(".font-preview-row").first.click()
            expect(loc("#edit-history button")).to_have_count(3)
            expect(loc("#status-save")).to_have_text("尚未儲存")
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.screenshot(path="test-results/editor.png")
            page.click("#btn-fmt-bold")
            expect(drafts.first).to_have_css("font-weight", "700")
            page.click("#btn-history")
            expect(loc("#edit-history")).to_be_visible()
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.wait_for_timeout(350)
                page.screenshot(path="test-results/history.png")
            loc("#edit-history button").nth(1).click()
            expect(drafts).to_have_count(1)
            loc("#edit-history button").nth(2).click()
            expect(drafts.first).to_have_css("font-weight", "400")
            page.click("#btn-history")
            expect(loc("#right-pane")).to_have_css("width", "54px")
            page.select_option("#fmt-font-size", "14")
            page.keyboard.press("Control+z")
            expect(loc("#fmt-font-size")).to_have_value("")
            expect(drafts).to_have_count(2)
            expect(drafts.first).to_contain_text("9999")
            page.keyboard.press("Control+z")
            expect(drafts).to_have_count(1)
            page.set_input_files("#input-open-pdf", sample("B.pdf"))
            expect(loc(".doc-tab.active")).to_contain_text("B.pdf")
            expect(drafts).to_have_count(0)
            expect(loc("#btn-redo")).to_be_disabled()
            loc(".doc-tab", has_text="A.pdf").click()
            expect(drafts).to_have_count(1)
            page.keyboard.press("Control+y")
            expect(drafts).to_have_count(2)
            expect(drafts.first).to_contain_text("9999")
            # Simulate cancelling the native Save As picker, not an apply prompt.
            page.route("**/api/doc/save", lambda r: r.fulfill(json={"cancelled": True}), times=1)
            loc(".doc-tab.active .tab-close").click()
            with page.expect_response("**/api/doc/save"):
                page.click("#btn-close-tab-save-and-close")
            expect(loc("#loading-overlay")).to_be_hidden()
            expect(loc("#doc-tabs-strip .doc-tab-title")).to_have_text(["A.pdf", "B.pdf"])
            expect(drafts).to_have_count(2)
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            expect(loc("#pending-save")).to_be_hidden()
            expect(loc("#status-save")).to_have_text("已儲存")
            assert download.value.path().read_bytes().startswith(b"%PDF")
            expect(drafts).to_have_count(2)  # What was saved can still be changed.
            expect(loc("#btn-undo")).to_be_enabled()
            page.click("#btn-undo")
            expect(loc("#btn-redo")).to_be_enabled()
            page.click("#btn-redo")
            expect(loc("#btn-undo")).to_be_enabled()
            loc(".overlay-text-block").first.dblclick()
            expect(inline).to_have_value("Invoice 9999 page 1")
            page.keyboard.press("Escape")
            page.click('#edit-rail [data-canvas-tool="arrow"]')
            expect(loc("#brush-settings")).to_be_visible()
            expect(loc("#word-format-bar")).to_be_hidden()
            layer = loc(".page-overlay-layer").first
            box = layer.bounding_box()
            x, y = box["x"] + 100, box["y"] + 180
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 135, y + 50)
            page.mouse.up()
            line = layer.locator("polyline")
            expect(line).to_have_count(1)
            assert len(line.get_attribute("points").split()) == 5
            page.click('#edit-rail [data-canvas-tool="eraser"]')
            box = layer.bounding_box()
            page.mouse.click(box["x"] + 167, box["y"] + 205)
            expect(line).to_have_count(0)
            page.keyboard.press("Control+z")
            expect(line).to_have_count(1)
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_chinese_batch_and_layout(tmp_path: Path):
    from playwright.sync_api import expect, sync_playwright
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    font = Path("foldpdf/assets/fonts/NotoSansTC-Regular.ttf")
    if not font.exists():
        pytest.skip("Requires the bundled Traditional Chinese fonts")
    pdfmetrics.registerFont(TTFont("DemoTC", str(font)))
    sample = tmp_path / "編輯指南.pdf"
    c = Canvas(str(sample), pagesize=(600, 1700))
    c.setFillColorRGB(.01, .43, .40)
    c.setFont("DemoTC", 10)
    c.drawString(46, 1662, "FoldPDF 使用指南")
    c.setFillColorRGB(.08, .16, .23)
    c.setFont("DemoTC", 20)
    c.drawString(46, 1623, "編輯 PDF 的常用操作")
    c.setFont("DemoTC", 11)
    tips = ["單擊文字，在原來的位置輸入新的內容。", "按住 Ctrl 點選多段，或拖曳框選。", "把滑鼠移到字型名稱上，預覽選取段落的外觀。",
            "按 Ctrl + Z 復原，或開啟歷史紀錄。", "按 Ctrl + S 儲存目前文件。"]
    for i in range(68):
        y = 1580 - i * 22
        c.drawString(46, y, f"{i + 1:02}. {tips[i % len(tips)]}")
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(sample)
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1285, "height": 845}, color_scheme="dark")
            page.goto(url)
            loc = page.locator
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            blocks = loc(".overlay-text-block")
            expect(blocks).to_have_count(70)
            expect(blocks.nth(1)).to_have_css("border-top-color", "rgba(0, 0, 0, 0)")
            page.click("#toggle-bounds")
            expect(blocks.nth(1)).not_to_have_css("border-top-color", "rgba(0, 0, 0, 0)")
            page.click("#toggle-bounds")
            blocks.nth(1).click()
            page.fill(".inline-pdf-text", "編輯 PDF 的五個小技巧")
            blocks.nth(2).click()
            expect(loc(".source-edit")).to_contain_text("五個小技巧")
            expect(blocks.nth(2)).to_have_class("overlay-text-block selected")
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.evaluate("document.fonts.ready")
                page.mouse.move(20, 30)
                page.screenshot(path="test-results/chinese.png")
            expect(loc(".inline-pdf-text")).to_be_focused()
            page.keyboard.press("Control+a")
            assert loc(".inline-pdf-text").evaluate("e => e.selectionStart === 0 && e.selectionEnd === e.value.length")
            page.keyboard.press("Escape")
            page.keyboard.press("Control+a")
            page.click("#font-preview-trigger")
            loc(".font-preview-row").filter(has_text="霞鶩文楷").click()
            expect(loc(".source-edit")).to_have_count(70)
            expect(loc("#edit-history button")).to_have_count(3)
            expect(loc(".source-edit").first).to_contain_text("五個小技巧")
            page.keyboard.press("Control+z")
            expect(loc(".source-edit")).to_have_count(1)
            page.keyboard.press("Control+y")
            expect(loc(".source-edit")).to_have_count(70)
            page.click("#btn-te-clear-sel")
            page.click("#btn-history")
            expect(loc("#edit-history button").last).to_contain_text("70 段")
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.wait_for_timeout(450)
                page.evaluate("document.fonts.ready")
                page.screenshot(path="test-results/batch.png")
            assert loc("#word-format-bar").evaluate("e => e.scrollWidth <= e.clientWidth")
            assert loc("#edit-rail button").evaluate_all("buttons => buttons.every(e => e.scrollWidth <= e.clientWidth)")
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            from foldpdf.editor_ops import extract_page_text_blocks
            output = extract_page_text_blocks(download.value.path(), 0)["blocks"]
            assert len(output) == 70
            assert output[1]["text"] == "編輯 PDF 的五個小技巧"
            assert all(tips[i % len(tips)] in b["text"] for i, b in enumerate(output[2:]))
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_theme_restart_and_about(tmp_path: Path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf import APP_VERSION

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        first = FoldPDFServer()
        try:
            page = browser.new_page(color_scheme="light")
            page.goto(first.start())
            with page.expect_response("**/api/preferences/theme") as saved:
                page.click("#btn-theme-toggle")
            assert saved.value.ok
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")
            page.close()
            second = FoldPDFServer()
        finally:
            first.stop()
        try:
            page = browser.new_page(color_scheme="light", viewport={"width": 1285, "height": 845})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(second.start())
            loc = page.locator
            expect(loc("html")).to_have_attribute("data-theme", "dark")
            expect(loc("#select-theme-mode")).to_have_value("dark")
            # The help button opens a menu, and each entry its own window.
            menu, dialog, contact = loc("#help-menu"), loc("#about-dialog"), loc("#contact-dialog")
            page.click("#btn-help")
            expect(menu.locator("button")).to_have_count(6)
            box = menu.bounding_box()
            assert box["x"] + box["width"] <= 1285 and box["y"] + box["height"] <= 845
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "help.png")
            page.keyboard.press("ArrowUp")
            expect(loc("#help-contact")).to_be_focused()
            page.keyboard.press("Escape")
            expect(menu).to_be_hidden()
            expect(loc("#btn-help")).to_be_focused()
            page.click("#btn-help")
            page.click("#help-about")
            expect(menu).to_be_hidden()
            expect(dialog).to_be_visible()
            expect(dialog).to_contain_text("委託 AI 開發")
            expect(dialog).to_contain_text("Colo")
            card = loc("#about-dialog #environment-card")
            expect(card).to_be_visible()
            for text in ["環境與授權合規", APP_VERSION, "繁中字型", "離線 OCR", "MS Office", "LibreOffice", "SIL OFL"]:
                expect(card).to_contain_text(text)
            page.click("#about-close")
            page.click("#btn-help")
            page.click("#help-update")
            expect(loc("#whats-new")).to_be_visible()
            assert loc("#whats-new").get_attribute("data-version") == APP_VERSION
            expect(loc("#whats-new")).to_contain_text("v" + APP_VERSION)
            page.keyboard.press("Escape")
            page.click("#btn-help")
            page.click("#help-contact")
            expect(contact).to_be_visible()
            assert loc("#compose-email").get_attribute("href").startswith("mailto:lookcolo@gmail.com?subject=FoldPDF")
            assert APP_VERSION in loc("#compose-email").get_attribute("href")
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            page.click("#copy-email")
            expect(loc("#copy-feedback")).to_have_text("已複製信箱")
            assert page.evaluate("navigator.clipboard.readText()") == "lookcolo@gmail.com"
            page.keyboard.press("Escape")
            expect(contact).to_be_hidden()
            page.click("#btn-open-settings")
            expect(loc("#select-theme-mode")).to_be_visible()
            expect(loc("#drawer-settings #environment-card")).to_have_count(0)  # In the help only
            with page.expect_response("**/api/preferences/theme"):
                page.select_option("#select-theme-mode", "light")
            page.reload()
            expect(loc("#select-theme-mode")).to_have_value("light")
            page.keyboard.press("F1")
            expect(loc("#manual-dialog")).to_be_visible()
            page.click("#btn-manual-close")
            page.click("#btn-help")
            page.click("#help-about")
            expect(dialog).to_be_visible()
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.screenshot(path="test-results/about-light.png")
            page.click("#about-close")
            page.click("#btn-open-settings")
            with page.expect_response("**/api/preferences/theme"):
                page.select_option("#select-theme-mode", "system")
            page.emulate_media(color_scheme="dark")
            expect(loc("html")).to_have_attribute("data-theme", "dark")
            expect(loc("#ico-theme-sun")).to_be_visible()
            expect(loc("#select-theme-mode")).to_have_value("system")
            assert not errors
        finally:
            second.stop()
            browser.close()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_default_tool_rail_and_search():
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1309, "height": 853}, color_scheme="dark")
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url)
            loc = page.locator
            pane = loc("#right-pane")
            cards = loc("#tool-rail-list .rail-item:visible")
            search = loc("#tool-search-input")
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(pane).to_have_css("width", "54px")
            expect(cards).to_have_count(17)
            expect(search).to_be_hidden()
            assert cards.evaluate_all("items => items.every(b => b.title && b.getAttribute('aria-label') === b.title)")
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.screenshot(path="test-results/home-compact.png")
            page.click("#btn-right-compact")
            search.fill("OCR")
            expect(cards).to_have_count(1)
            page.click("#btn-right-compact")
            expect(search).to_be_hidden()
            expect(cards).to_have_count(17)
            page.click('#tool-rail-list [data-open-drawer="merge"]')
            expect(loc("#drawer-merge")).to_be_visible()
            page.click("#btn-drawer-back")
            expect(pane).to_have_css("width", "54px")
            page.click("#btn-toggle-right")
            expect(pane).to_have_css("width", "0px")
            expect(pane).to_have_attribute("inert", "")
            page.click("#btn-toggle-right")
            expect(pane).to_have_css("width", "54px")
            page.set_viewport_size({"width": 1366, "height": 720})
            expect(cards.last).to_be_in_viewport(ratio=1)
            page.set_viewport_size({"width": 960, "height": 540})
            cards.last.click()
            expect(loc("#drawer-security")).to_be_visible()
            gear = loc("#btn-open-settings")
            gear.click()
            expect(loc("#drawer-settings")).to_be_visible()
            expect(gear).to_have_attribute("aria-expanded", "true")
            gear.click()
            expect(loc("#drawer-security")).to_be_visible()
            expect(gear).to_have_attribute("aria-expanded", "false")
            page.click("#btn-drawer-back")
            page.click("#btn-toggle-right")
            gear.click()
            expect(loc("#drawer-settings")).to_be_visible()
            page.keyboard.press("Escape")
            expect(pane).to_have_css("width", "0px")
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_organize_long_document(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright
    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    source = tmp_path / "meeting.pdf"
    c = Canvas(str(source), pagesize=(400, 600))
    for n in range(174):
        c.drawString(30, 450, f"Meeting notes {n+1}")
        c.showPage()
    c.save()
    extra = tmp_path / "extra.pdf"
    c = Canvas(str(extra))
    c.drawString(40, 600, "Added file")
    c.showPage()
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1298, "height": 848})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            loc = page.locator
            expect(loc("#status-size")).to_have_text("141 × 212 mm")
            expect(loc("#status-bytes")).to_contain_text("KB")
            images = loc("#reader-pages-stack .preview-canvas-wrap > img")
            for index in (0, 40, 100, 170, 0):
                images.nth(index).evaluate("e => e.scrollIntoView({block:'center',behavior:'instant'})")
                page.wait_for_function("""i => {
                    const pages = document.querySelectorAll('#reader-pages-stack .preview-canvas-wrap > img');
                    return pages[i].naturalWidth > 0 && !pages[i ? 0 : 170].hasAttribute("src") &&
                        [...pages].filter(img => img.hasAttribute('src')).length < 12;
                }""", arg=index)
            page.click("#btn-toggle-organize")
            expect(loc("#org-rot-r")).to_be_disabled()
            cards = loc(".org-card")
            target = cards.nth(146)
            target.locator(".org-thumb").click()
            expect(loc("#input-page-jump")).to_have_value("147")
            top = loc("#organize-grid").evaluate("e => e.scrollTop")
            assert top > 0
            target.evaluate("e => e.setAttribute('data-stable','yes')")
            for rotation in (90, 180, 270, 0):
                page.click("#org-rot-r")
                expect(target.locator("img")).to_have_attribute("src", re.compile(f"rot={rotation}&"))
                expect(target).to_have_attribute("data-stable", "yes")
                assert abs(loc("#organize-grid").evaluate("e => e.scrollTop") - top) < 2
            cards.nth(147).locator(".org-check").check()
            page.click("#org-rot-l")
            expect(target).to_contain_text("270°")
            expect(cards.nth(147)).to_contain_text("270°")
            page.click("#btn-undo")
            expect(target).not_to_contain_text("270°")
            assert loc("#toast-stack .toast").count() <= 1
            page.click("#org-insert-blank")
            expect(loc("#insert-page")).to_have_value("148")
            expect(loc("#organize-feedback")).to_have_count(0)
            page.fill("#insert-page", "175")
            page.click("#insert-ok")
            expect(loc("#insert-dialog")).to_be_visible()
            page.fill("#insert-page", "147")
            page.select_option("#insert-side", "before")
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                Path("test-results").mkdir(exist_ok=True)
                page.screenshot(path="test-results/organize.png")
            page.click("#insert-ok")
            expect(cards).to_have_count(175)
            expect(target).to_be_in_viewport()
            assert server.app_state.session.pages[146]["is_blank"]
            page.click("#org-insert-file")
            expect(loc("#insert-page")).to_have_value("147")
            with page.expect_file_chooser() as chooser:
                page.click("#insert-ok")
            chooser.value.set_files(extra)
            expect(cards).to_have_count(176)
            expect(loc("#input-page-jump")).to_have_value("148")
            expect(cards.nth(147)).to_be_in_viewport()
            page.fill("#input-page-jump", "3")
            loc("#input-page-jump").press("Enter")
            expect(cards.nth(2)).to_be_in_viewport()
            expect(loc("#stage-organize")).to_be_visible()
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_workspace_restart_and_close(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright
    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    source = tmp_path / "test.pdf"
    c = Canvas(str(source))
    c.drawString(30, 550, "Invoice 123")
    c.showPage()
    c.save()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        server = FoldPDFServer()
        server.app_state.open_in_new_tab(source)
        try:
            page = browser.new_page()
            page.set_default_timeout(12000)
            page.goto(server.start())
            page.click("#btn-open-settings")
            page.click("#customize-tools")
            rows = page.locator("#custom-tools-list .work-row")
            rows.filter(has_text="表單填寫").locator("[aria-pressed]").click()
            rows.filter(has_text="塗黑").locator("input").uncheck()
            with page.expect_response("**/api/workspace/settings"):
                page.click("#tools-save")
            page.click("#btn-drawer-back")
            with page.expect_response("**/api/workspace/checkpoint") as result:
                page.click("#btn-rotate-right")
            assert result.value.json()["status"] == "saved"
            page.close()
        finally:
            server.stop()
        second = FoldPDFServer()
        closed = []
        second.app_state.destroy_window = lambda: closed.append(True)
        try:
            page = browser.new_page()
            page.set_default_timeout(12000)
            page.goto(second.start())
            loc = page.locator
            expect(loc("#tool-rail-list .rail-item").first).to_have_attribute("data-open-drawer", "forms")
            expect(loc("#tool-rail-list .rail-item:visible")).to_have_count(16)
            expect(loc("#recent-list")).to_contain_text("test.pdf")
            page.click('#recover-list [aria-label="復原草稿"]')
            expect(loc("#status-save")).to_have_text("尚未儲存")
            assert second.app_state.session.pages[0]["rotation"] == 90
            second.app_state.close_requested.set()
            expect(loc("#exit-list")).to_contain_text("test.pdf")
            page.click("#exit-cancel")
            assert not closed
            second.app_state.close_requested.set()
            page.route("**/api/doc/save", lambda r: r.fulfill(json={"cancelled": True}), times=1)
            with page.expect_response("**/api/doc/save"):
                page.click("#exit-save")
            expect(loc("#loading-overlay")).to_be_hidden()
            assert not closed and second.app_state.session.dirty
            second.app_state.close_requested.set()
            page.click("#exit-discard")
            page.wait_for_function("() => !document.querySelector('#exit-dialog').open")
            page.wait_for_timeout(500)
            assert closed and not list((tmp_path / "recovery").iterdir())
            browser.close()
        finally:
            second.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_file_menu_and_print_preview(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright
    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    source = tmp_path / "report.pdf"
    canvas = Canvas(str(source), pagesize=(400, 600))
    for n in range(4):
        canvas.drawString(60, 510, f"Report - page {n+1}")
        canvas.showPage()
    canvas.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 960, "height": 540})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("window.print = () => { document.body.dataset.printed = 'yes'; }")
            page.goto(url)
            loc = page.locator
            key = page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc("#btn-top-save")).to_be_enabled()
            key("Alt+f")
            expect(loc("#file-new")).to_be_focused()
            page.click("#file-export")
            loc("#file-print").hover()
            loc("#file-split").hover()
            expect(loc("#file-to-images")).to_be_visible()
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.screenshot(path="test-results/file-menu.png")
            key("Escape")
            expect(loc("#file-menu")).to_be_visible()
            key("Escape")
            expect(loc("#file-menu")).to_be_hidden()
            key("Control+d")
            expect(loc("#info-fields")).to_contain_text("report.pdf")
            key("Escape")
            # Ctrl+P opens the print window. Without a printer that can be reached it hands on to the system.
            key("Control+p")
            expect(loc("#print-dialog")).to_be_visible()
            expect(loc("#print-direct")).to_be_hidden()
            expect(loc("#print-go")).to_be_focused()
            loc("#print-size").evaluate("e => { e.add(new Option('auto', 'auto')); e.value = 'auto'; }")
            key("Enter")
            frame = page.frame_locator("#print-frame")
            expect(frame.locator("body")).to_have_attribute("data-printed", "yes")
            assert frame.locator("img").evaluate_all("a => a.map(i => i.alt)") == ["第 1 頁", "第 2 頁", "第 3 頁", "第 4 頁"]
            assert server.app_state.printing_active.is_set()
            # Verify direct print HTML adapts cleanly to BOTH Portrait and Landscape orientation
            # without locking @page size or producing extra blank pages.
            from foldpdf.pdf_engine import inspect_pdf
            direct_src = loc("#print-frame").evaluate("f => f.src")
            orient_page = browser.new_page()
            orient_page.add_init_script("window.print = () => {}")
            orient_page.goto(direct_src)
            out_land = tmp_path / "direct_landscape.pdf"
            out_port = tmp_path / "direct_portrait.pdf"
            orient_page.pdf(path=out_land, format="A4", landscape=True, prefer_css_page_size=True)
            orient_page.pdf(path=out_port, format="A4", landscape=False, prefer_css_page_size=True)
            orient_page.close()
            land_info = inspect_pdf(out_land)
            port_info = inspect_pdf(out_port)
            assert land_info["page_count"] == 4
            assert port_info["page_count"] == 4
            assert all(pg["width"] > pg["height"] for pg in land_info["pages"])
            assert all(pg["height"] > pg["width"] for pg in port_info["pages"])

            server.app_state.close_requested.set()
            # Simulate system print closing (onafterprint -> done): clears printing_active & stray close_requested.
            with page.expect_response("**/api/doc/print_release"):
                frame.locator("body").evaluate("() => window.onafterprint && window.onafterprint()")
            page.wait_for_timeout(600)
            expect(loc("#exit-dialog")).to_be_hidden()
            expect(loc("#print-dialog")).to_be_hidden()
            assert not server.app_state.printing_active.is_set()
            assert not server.app_state.close_requested.is_set()

            # Pages that are chosen while they are arranged
            page.click("#btn-toggle-organize")
            thumbs = loc(".org-thumb")
            thumbs.nth(1).click()
            thumbs.nth(3).click(modifiers=["Control"])
            page.click("#file-button")
            page.click("#file-print")
            expect(loc("#print-dialog")).to_be_visible()
            expect(loc("#print-scope input[value=selected]")).to_be_checked()
            expect(loc("#print-count")).to_have_text("共 2 頁")
            expect(loc("#print-go")).to_be_enabled()
            page.click("#print-next")
            expect(loc("#print-position")).to_contain_text("第 4 頁")
            loc("#print-range").fill("1-5")
            expect(loc("#print-go")).to_be_disabled()
            loc("#print-range").fill("3, 1-4")
            loc("#print-more summary").click()
            loc("#print-filter").select_option("odd")
            expect(loc("#print-count")).to_have_text("共 2 頁")
            expect(loc("#print-go")).to_be_enabled()
            expect(loc("#print-go")).to_be_in_viewport(ratio=1)
            loc("#print-size").select_option("a4")
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.screenshot(path="test-results/print.png")
            page.click("#print-go")
            expect(frame.locator("body")).to_have_attribute("data-printed", "yes")
            assert frame.locator("img").evaluate_all("a => a.map(i => i.alt)") == ["第 3 頁", "第 1 頁"]
            # Use the browser's print pipeline to check for spurious blank sheets
            # and incorrect paper dimensions, in addition to the print handoff.
            from foldpdf.pdf_engine import inspect_pdf
            sheets = browser.new_page()
            sheets.add_init_script("window.print = () => {}")
            sheets.goto(loc("#print-frame").evaluate("f => f.src"))
            output = tmp_path / "printed.pdf"
            sheets.pdf(path=output, prefer_css_page_size=True)
            sheets.close()
            printed = inspect_pdf(output)
            assert printed["page_count"] == 2
            for sheet in printed["pages"]:
                assert abs(sheet["width"] - 595.28) < 2 and abs(sheet["height"] - 841.89) < 2
            page.click("#print-cancel")
            expect(loc("#print-dialog")).to_be_hidden()
            assert not server.app_state.session.dirty
            page.click("#file-button")
            page.click("#file-new")
            expect(loc("#page-total-label")).to_have_text("1")
            page.click("#btn-rotate-right")
            expect(loc("#status-save")).to_have_text("尚未儲存")
            page.click("#file-button")
            page.click("#file-close-all")
            expect(loc("#exit-list")).to_contain_text("未命名")
            page.click("#exit-cancel")
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(2)
            page.click("#file-button")
            page.click("#file-close-all")
            page.click("#exit-discard")
            expect(loc("#btn-top-save")).to_be_disabled()
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_word_dialog_and_download(tmp_path):
    from docx import Document
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "工作報告.pdf"
    c = Canvas(str(source))
    for page_no in range(1, 5):
        c.drawString(44, 720, f"Report {page_no}")
        c.showPage()
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1100, "height": 720})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            def open_word():
                page.click("#file-button")
                page.click("#file-export")
                page.click("#file-word")
                expect(loc("#word-dialog")).to_be_visible()

            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".overlay-text-block").first.dblclick()
            loc(".inline-pdf-text").fill("新版 Report")
            page.keyboard.press("Enter")
            open_word()
            expect(loc("#word-filename")).to_have_text(source.name)
            loc("#word-scope").select_option("selected")
            expect(loc("#word-go")).to_be_disabled()
            expect(loc("#word-status")).to_contain_text("至少選取一頁")
            buttons = loc("#word-pages button")
            buttons.nth(3).click()
            buttons.nth(1).click()
            buttons.first.click()
            buttons.first.click()
            expect(loc("#word-count")).to_have_text("共 2 頁")
            with page.expect_download() as selected:
                page.click("#word-go")
            doc = Document(selected.value.path())
            assert [p.text for p in doc.paragraphs if p.text] == ["Report 2", "Report 4"]
            page.click("#word-cancel")
            open_word()
            expect(loc("#word-scope")).to_have_value("all")
            loc("#word-scope").select_option("custom")
            loc("#word-range").fill("1-5")
            expect(loc("#word-go")).to_be_disabled()
            loc("#word-range").fill("3，1,3")
            expect(loc("#word-count")).to_have_text("共 2 頁")
            expect(loc("#word-go")).to_be_in_viewport(ratio=1)
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.screenshot(path="test-results/word.png")
            with page.expect_download() as exported:
                page.click("#word-go")
            assert exported.value.suggested_filename == "工作報告_匯出.docx"
            doc = Document(exported.value.path())
            assert [p.text for p in doc.paragraphs if p.text] == ["Report 3", "新版 Report"]
            expect(loc("#word-status")).to_contain_text("已轉換 2 頁")
            page.click("#word-cancel")
            expect(loc(".kind-text_edit")).to_have_count(1)
            expect(loc("#status-save")).to_have_text("尚未儲存")
            page.click("#btn-toggle-organize")
            loc(".org-thumb").nth(1).click()
            open_word()
            expect(loc("#word-scope")).to_have_value("selected")
            expect(buttons.nth(1)).to_have_attribute("aria-pressed", "true")
            page.click("#word-layout")
            expect(loc("#word-scan")).to_be_hidden()
            with page.expect_download() as exported:
                page.click("#word-go")
            assert len(Document(exported.value.path()).inline_shapes) == 1
            expect(loc("#word-status")).to_contain_text("圖片頁 1 頁")
            page.click("#word-cancel")
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_drop_recent_and_close_layout(tmp_path):
    from unittest.mock import Mock
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.main import _bind_desktop_drop

    source = tmp_path / ("工作報告-" + "a" * 70 + ".pdf")
    c = Canvas(str(source))
    c.drawString(44, 720, "Original")
    c.save()
    server = FoldPDFServer()
    # Users can still explicitly opt into confirmation even for clean tabs.
    server.app_state.workspace.preferences({"skipClose": False})
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 960, "height": 620})
            page.goto(url)
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            # Supply the path normally attached by WebView2 to the Python callback.
            win = Mock()
            win.get_current_url.return_value = url
            win.run_js.side_effect = lambda script: page.evaluate("() => { " + script + " }")
            _bind_desktop_drop(win, url)
            on_drop = (win.dom.body.on.call_args or win.dom.get_element.return_value.on.call_args).args[1]

            def drop(path):
                data = page.evaluate("""async name => {
                    const dt = new DataTransfer();
                    const file = new File([new Uint8Array(await fetch('/sample.pdf').then(r => r.arrayBuffer()))], name);
                    dt.items.add(file);
                    const ev = new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true});
                    document.getElementById('center-stage').dispatchEvent(ev);
                    return {foldpdfDropId: ev.foldpdfDropId, dataTransfer: {files: [{name, size: file.size}]}};
                }""", source.name)
                assert data["foldpdfDropId"]
                data["dataTransfer"]["files"][0]["pywebviewFullPath"] = path
                with page.expect_response("**/api/doc/open") as opened:
                    on_drop(data)
                return opened.value.json()["document"]

            page.route("**/sample.pdf", lambda route: route.fulfill(path=source))
            assert drop(str(source))["origin_path"] == str(source)
            loc(".doc-tab.active .tab-close").click()
            card = loc("#close-tab-confirm-modal .modal-card")
            expect(card).to_be_visible()
            assert card.evaluate("e => e.scrollWidth <= e.clientWidth")
            assert loc("#chk-close-dont-ask").bounding_box()["width"] <= 20
            assert loc("#close-tab-confirm-modal .check-row").bounding_box()["height"] < 50
            page.click("#btn-close-tab-confirm")
            recent = loc("#recent-list .work-file")
            expect(recent).to_have_text(source.name)
            recent.click()
            expect(loc(".doc-tab.active")).to_contain_text(source.name)
            assert len(server.app_state.workspace.recent) == 1
            server.app_state.workspace.update_recent("clear")
            assert not drop(None)["origin_path"]
            assert not server.app_state.workspace.recent
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_single_click_edit_and_explicit_cover(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "slides.pdf"
    c = Canvas(str(source), pagesize=(720, 420))
    c.setFillColorRGB(.1, .2, .3)
    c.rect(0, 345, 720, 75, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica", 25)
    c.drawString(40, 373, "Header")
    c.setFillColorRGB(0, 0, 0)
    c.drawString(40, 280, "Row two")
    c.showPage()
    c.showPage()
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1230, "height": 845})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(server.start())
            loc = page.locator
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            layer = loc(".page-overlay-layer").first
            blocks = layer.locator(".overlay-text-block")
            expect(blocks).to_have_count(2)
            page.wait_for_function("document.querySelector('.preview-canvas-wrap img').naturalWidth > 0")
            line = blocks.first.bounding_box()
            blocks.first.click()
            field = loc(".inline-pdf-text")
            expect(field).to_have_value("Header")
            expect(field).to_be_focused()
            assert abs(field.bounding_box()["width"] - line["width"]) < 1
            expect(field).not_to_have_css("background-color", "rgb(255, 255, 255)")
            caret = field.evaluate("e => e.selectionStart")
            assert 0 < caret < len("Header") and caret == field.evaluate("e => e.selectionEnd")
            page.keyboard.press("ArrowLeft")
            assert field.evaluate("e => e.selectionStart") == caret - 1
            page.keyboard.insert_text("123")
            page.keyboard.press("Escape")
            expect(layer.locator(".source-edit")).to_have_count(0)
            page.click("#btn-te-clear-sel")
            blocks.first.click(modifiers=["Control"])
            blocks.nth(1).click(modifiers=["Control"])
            expect(field).to_have_count(0)
            expect(layer.locator(".overlay-text-block.selected")).to_have_count(2)
            page.click("#btn-te-clear-sel")

            def drag(x, y, end_x, end_y):
                box = layer.bounding_box()
                page.mouse.move(box["x"] + x * box["width"], box["y"] + y * box["height"])
                page.mouse.down()
                page.mouse.move(box["x"] + end_x * box["width"], box["y"] + end_y * box["height"], steps=4)
                page.mouse.up()

            drag(.02, .02, .35, .40)
            expect(layer.locator(".overlay-text-block.selected")).to_have_count(2)
            drag(.03, .45, .84, .81)
            expect(loc("#text-edit-modal")).to_be_hidden()
            expect(layer.locator(".source-edit")).to_have_count(0)
            expect(layer.locator(".overlay-text-block.selected")).to_have_count(0)
            page.click("#btn-te-cover")
            page.keyboard.press("Escape")
            expect(blocks).to_have_count(2)
            page.click("#btn-te-cover")
            drag(.03, .45, .84, .81)
            expect(loc("#text-edit-modal")).to_be_visible()
            page.click("#btn-te-modal-cancel")
            blocks.nth(1).click()
            expect(field).to_have_value("Row two")
            field.fill("123")
            page.keyboard.press("Enter")
            expect(layer.locator(".source-edit")).to_have_text("123")
            assert layer.locator(".source-edit").bounding_box()["height"] < layer.bounding_box()["height"] * .1
            page.click("#btn-next-page")
            expect(loc("#text-ocr-hint")).to_be_visible()
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_scanned_line_editor(tmp_path):
    from PIL import Image, ImageDraw
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    source = tmp_path / "image.pdf"
    image = Image.new("RGB", (300, 100), "white")
    ImageDraw.Draw(image).text((24, 34), "FoldPDF OCR 2026", fill="black")
    c = Canvas(str(source), pagesize=(600, 400))
    c.drawInlineImage(image.resize((900, 300), Image.Resampling.NEAREST), 40, 140, 510, 170)
    c.save()
    assert not extract_page_text_blocks(source, 0)["blocks"]
    original = source.read_bytes()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.goto(server.start())
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc = page.locator
            expect(loc("#btn-te-ocr")).to_be_visible()
            expect(loc(".overlay-text-block")).to_have_count(0)
            with page.expect_response("**/text_blocks?ocr=1", timeout=90000) as reply:
                page.click("#btn-te-ocr")
            result = reply.value.json()["blocks"]
            index = next(i for i, b in enumerate(result) if "2026" in b["text"])
            expect(loc("#text-ocr-hint")).to_be_hidden()
            expect(loc("#status-save")).to_have_text("已儲存")
            loc(".overlay-text-block").nth(index).click()
            field = loc(".inline-pdf-text")
            expect(field).to_have_value(result[index]["text"])
            field.fill("FoldPDF OCR 2027")
            page.keyboard.press("Enter")
            expect(loc(".source-edit")).to_have_text("FoldPDF OCR 2027")
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            saved = extract_page_text_blocks(download.value.path(), 0)["blocks"]
            assert any("2027" in b["text"] for b in saved)
            assert source.read_bytes() == original
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_resize_scanned_chinese_line(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    source = tmp_path / "narrow-scan.pdf"
    image = Image.new("RGB", (840, 240), "white")
    font = ImageFont.truetype("foldpdf/assets/fonts/NotoSansTC-Regular.ttf", 48)
    draw = ImageDraw.Draw(image)
    for x, y, text in [(50, 75, "系統帳號"), (525, 75, "權限管理"), (48, 185, "聯絡資料與帳戶編號")]:
        draw.text((x, y), text, anchor="ls", font=font, fill="#1a344b")
    c = Canvas(str(source), pagesize=(490, 340))
    # The scan is narrower than the replacement font at the OCR point size.
    c.drawInlineImage(image, 35, 155, 335, 120)
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1110, "height": 750})
            page.goto(server.start())
            loc = page.locator
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            with page.expect_response("**/text_blocks?ocr=1", timeout=90000) as reply:
                page.click("#btn-te-ocr")
            blocks = reply.value.json()["blocks"]
            index = next(i for i, b in enumerate(blocks) if b["text"] == "系統帳號")
            expect(loc(".reader-text span").nth(index)).to_have_text("系統帳號")
            page.keyboard.press("Control+f")
            loc("#find-query").fill("系統帳號")
            page.keyboard.press("Enter")
            expect(loc("#find-count")).to_have_text("1 / 1")
            loc("#find-replace").click()
            loc("#replace-value").fill("系統用戶")
            loc("#replace-one").click()
            expect(loc(".source-edit")).to_have_text("系統用戶")
            page.click("#btn-undo")
            expect(loc(".source-edit")).to_have_count(0)
            page.keyboard.press("Escape")
            line = loc(".overlay-text-block").nth(index)
            field = loc(".inline-pdf-text")
            preview = loc(".source-edit")
            original = line.bounding_box()

            def drag(dx, dy):
                before = float(field.evaluate("e => parseFloat(e.style.fontSize)"))
                initial = loc(".inline-line-frame").bounding_box()["height"]
                grip = loc(".inline-line-grip").bounding_box()
                x, y = grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + dx, y + dy, steps=4)
                hint = loc(".inline-size-hint")
                expect(hint).to_be_visible()
                height = loc(".inline-line-frame").bounding_box()["height"]
                scale = loc(".page-overlay-layer").first.bounding_box()["height"] / 340
                expected = min(72, max(6.5, before * height / initial / scale), height * .9 / scale)
                assert float(hint.inner_text().split()[1]) == pytest.approx(expected, abs=.07)
                page.mouse.up()
                expect(hint).to_have_count(0)
                expect(field).to_be_focused()

            def check_fit(width):
                page.keyboard.press("End")
                assert abs(field.bounding_box()["width"] - width) < 1
                assert field.evaluate("e => e.scrollLeft === 0 && e.scrollWidth <= e.clientWidth")

            line.click()
            page.evaluate("document.fonts.ready")
            check_fit(original["width"])
            drag(80, 8)
            grown = field.evaluate("e => parseFloat(e.style.fontSize)") * 340 / loc(".page-overlay-layer").first.bounding_box()["height"]
            assert grown > blocks[index]["font_size"]
            wide = original["width"] + 80
            check_fit(wide)
            page.keyboard.press("Enter")
            expect(preview).to_have_text("系統帳號")
            assert abs(preview.bounding_box()["height"] - original["height"] - 8) < 1
            page.keyboard.press("Control+z")
            expect(preview).to_have_count(0)
            page.keyboard.press("Control+y")
            expect(preview).to_have_count(1)
            assert abs(line.bounding_box()["width"] - wide) < 1
            line.click()
            drag(-100, -20)
            check_fit(wide - 100)
            page.keyboard.press("Escape")
            expect(preview).to_be_visible()
            line.click()
            check_fit(wide)
            page.keyboard.insert_text("管理")
            check_fit(wide)
            page.keyboard.press("Enter")
            expect(preview).to_have_text("系統帳號管理")
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            saved = extract_page_text_blocks(download.value.path(), 0)["blocks"]
            updated = next(b for b in saved if b["text"] == "系統帳號管理")
            assert updated["font_size"] == pytest.approx(grown, abs=.1)
            assert updated["nw"] > blocks[index]["nw"] * 1.3
            neighbor = next(b for b in blocks if "權限" in b["text"])
            assert updated["nx"] + updated["nw"] < neighbor["nx"]
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_new_tab_button_and_shortcuts():
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1000, "height": 720})
            page.goto(server.start())
            loc = page.locator
            plus = loc("#btn-new-tab")
            assert plus.evaluate("""e => {
                const bar = getComputedStyle(e, '::before');
                return bar.width === '1px' && bar.height === '16px' &&
                    bar.backgroundColor !== 'rgba(0, 0, 0, 0)' && bar.pointerEvents === 'none';
            }""")
            tabs = loc("#doc-tabs-strip .doc-tab")
            plus.click()
            expect(tabs).to_have_count(1)
            expect(loc("#stage-reader")).to_have_class(re.compile("active"))
            assert 0 < plus.bounding_box()["x"] - tabs.first.bounding_box()["x"] - tabs.first.bounding_box()["width"] < 10
            first = server.app_state.session
            assert len(first.pages) == 1 and first.pages[0]["is_blank"]
            for i, key in enumerate(["Control+t", "Control+n", None, None, None], start=2):
                if key:
                    page.keyboard.press(key)
                else:
                    plus.click()
                expect(tabs).to_have_count(i)
                expect(loc("#doc-tabs-strip .active .doc-tab-title")).to_have_text(f"未命名文件 ({i}).pdf")
                expect(tabs.last).to_be_in_viewport(ratio=0.99)
                expect(plus).to_be_in_viewport(ratio=1)
            assert len(first.pages) == 1 and first is not server.app_state.session
            tabs.last.hover()
            page.mouse.wheel(0, -1200)
            expect(tabs.first).to_be_in_viewport(ratio=0.99)
            tabs.first.click()
            expect(loc("#doc-tabs-strip .active .doc-tab-title")).to_have_text("未命名文件.pdf")
            assert first is server.app_state.session
            left, right = loc("#tab-scroll-left"), loc("#tab-scroll-right")
            expect(left).to_be_disabled()
            expect(right).to_be_enabled()
            right.click()
            expect(left).to_be_enabled()
            expect(tabs.first).not_to_be_in_viewport(ratio=0.99)
            left.click()
            expect(tabs.first).to_be_in_viewport(ratio=0.99)
            loc("#tab-search-button").click()
            query = loc("#tab-query")
            expect(query).to_be_focused()
            page.mouse.click(15, 150)
            expect(loc("#tab-search")).to_be_hidden()
            loc("#tab-search-button").click()
            query.fill("nothing")
            expect(loc("#tab-results")).to_contain_text("找不到相符")
            query.fill("(6)")
            expect(loc("#tab-results button")).to_have_count(1)
            query.press("Enter")
            expect(loc("#tab-search")).to_be_hidden()
            expect(tabs.last).to_have_class(re.compile("active"))
            expect(tabs.last).to_be_in_viewport(ratio=0.99)
            page.keyboard.press("Control+Shift+a")
            expect(query).to_have_value("")
            query.press("ArrowDown")
            page.keyboard.press("Enter")
            expect(tabs.first).to_have_class(re.compile("active"))
            expect(tabs.first).to_be_in_viewport(ratio=0.99)
            page.set_viewport_size({"width": 1600, "height": 720})
            expect(left).to_be_hidden()
            expect(right).to_be_hidden()
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_stamp_date_options_and_tab_isolation(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    import pikepdf

    source = tmp_path / "review.pdf"
    c = Canvas(str(source), pagesize=(500, 550))
    c.drawString(60, 510, "Review")
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(timezone_id="Asia/Taipei", viewport={"width": 1200, "height": 840})
            page.clock.set_fixed_time("2026-12-18T17:00:00Z")
            # Inspect what is drawn into the actual stamp bitmap, not just the form.
            page.add_init_script("""
              window.drawn = [];
              const fillText = CanvasRenderingContext2D.prototype.fillText;
              CanvasRenderingContext2D.prototype.fillText = function (...args) {
                if ([320,480].includes(this.canvas.width)) window.drawn.push(args[0]);
                return fillText.apply(this, args);
              };
            """)
            page.goto(server.start())
            loc = page.locator
            page.click('#tool-rail-list [data-open-drawer="annotate"]')
            mode, field = loc("#stamp-date-mode"), loc("#stamp-date")
            expect(mode).to_have_value("today")
            expect(field).to_be_hidden()
            page.click('[data-quick-stamp^="核准"]')
            layer = loc(".page-overlay-layer").first
            stamps = loc(".kind-stamp img")
            layer.click(position={"x": 110, "y": 120})
            expect(stamps).to_have_count(1)
            assert page.evaluate("drawn.splice(0)") == ["核准", "2026/12/19"]
            original = stamps.first.get_attribute("src")
            mode.select_option("custom")
            field.fill("")
            layer.click(position={"x": 110, "y": 250})
            expect(stamps).to_have_count(1)
            field.fill("2024-02-29")
            expect(loc("#editor-mode-hint")).to_contain_text("2024/02/29")
            layer.click(position={"x": 110, "y": 250})
            expect(stamps).to_have_count(2)
            assert page.evaluate("drawn.splice(0)") == ["核准", "2024/02/29"]
            expect(stamps.first).to_have_attribute("src", original)
            assert stamps.nth(1).get_attribute("src") != original

            page.click("#btn-new-tab")
            expect(mode).to_have_value("today")
            expect(field).to_be_hidden()
            expect(stamps).to_have_count(0)
            loc("#doc-tabs-strip .doc-tab").first.click()
            expect(mode).to_have_value("custom")
            expect(field).to_have_value("2024-02-29")
            expect(stamps).to_have_count(2)
            page.fill("#stamp-custom-text", "財務部")
            page.select_option("#stamp-shape", "round")
            page.click("#btn-place-custom-stamp")
            layer.click(position={"x": 340, "y": 120})
            assert page.evaluate("drawn.splice(0)") == ["財務部", "2024/02/29"]
            mode.select_option("none")
            layer.click(position={"x": 340, "y": 320})
            assert page.evaluate("drawn.splice(0)") == ["財務部"]
            expect(stamps).to_have_count(4)
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            with pikepdf.open(download.value.path()) as pdf:
                assert len(pdf.pages) == 1
                images = pdf.pages[0].Resources.XObject
                assert sum(obj.Subtype == pikepdf.Name.Image for _, obj in images.items()) == 4
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_recheck_traditional_chinese_against_visible_line(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    from playwright.sync_api import expect, sync_playwright
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from foldpdf.editor_ops import extract_page_text_blocks

    fonts = Path("foldpdf/assets/fonts")
    pdfmetrics.registerFont(TTFont("HiddenTC", str(fonts / "LXGWWenKaiTC-Regular.ttf")))
    font = ImageFont.truetype(str(fonts / "NotoSansTC-Regular.ttf"), 48)
    shown, hidden = "帳號與聯絡資料", "帐號與絡資料"
    image = Image.new("RGB", (460, 110), "white")
    ImageDraw.Draw(image).text((32, 76), shown, anchor="ls", fill="#18324a", font=font)
    source = tmp_path / "legacy.pdf"
    c = Canvas(str(source), pagesize=(490, 340))
    c.drawInlineImage(image, 30, 175, 230, 55)
    text = c.beginText(46, 192)
    text.setTextRenderMode(3)
    text.setFont("HiddenTC", 24)
    text.setHorizScale(100 * len(shown) / len(hidden))
    text.textOut(hidden)
    c.drawText(text)
    c.save()
    original = source.read_bytes()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1180, "height": 760})
            page.goto(server.start())
            loc = page.locator
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".overlay-text-block").click()
            field = loc(".inline-pdf-text")
            expect(field).to_have_value(hidden)
            page.click("#btn-line-ocr")
            expect(loc("#line-ocr-text")).to_have_text(shown, timeout=60000)
            expect(loc("#line-ocr-source")).to_be_visible()
            expect(field).to_have_value(hidden)
            page.click("#line-ocr-dismiss")
            expect(field).to_be_focused()
            expect(field).to_have_value(hidden)
            page.click("#btn-line-ocr")
            page.click("#line-ocr-apply")
            expect(field).to_have_value(shown)
            assert field.evaluate("e => e.scrollLeft === 0 && e.scrollWidth <= e.clientWidth")
            page.keyboard.press("Escape")
            expect(loc(".source-edit")).to_have_count(0)
            loc(".overlay-text-block").click()
            expect(field).to_have_value(hidden)
            page.click("#btn-line-ocr")
            page.click("#line-ocr-apply")
            page.keyboard.press("Enter")
            expect(loc(".source-edit")).to_have_text(shown)
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            saved = extract_page_text_blocks(download.value.path(), 0)["blocks"]
            assert any(b["text"] == shown for b in saved)
            assert source.read_bytes() == original
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_reader_find_copy_style_and_tabs(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    pdfmetrics.registerFont(TTFont("ReaderSerif", "foldpdf/assets/fonts/NotoSerifTC-Regular.ttf"))
    source = tmp_path / "reader.pdf"
    c = Canvas(str(source), pagesize=(430, 590))
    for n in range(1, 4):
        c.setFont("ReaderSerif", 21)
        c.setFillColorRGB(0, .2, .6)
        c.drawString(45, 490, f"帳號聯絡資料 {n}")
        c.showPage()
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1180, "height": 820})
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            first = loc(".reader-text span").first
            first.hover()
            expect(first).to_have_text("帳號聯絡資料 1")
            box = first.bounding_box()
            y = box["y"] + box["height"] / 2
            page.mouse.move(box["x"] + 1, y)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] - 1, y, steps=8)
            page.mouse.up()
            assert page.evaluate("getSelection().toString()").strip() == "帳號聯絡資料 1"
            page.keyboard.press("Control+c")
            assert page.evaluate("navigator.clipboard.readText()").strip() == "帳號聯絡資料 1"
            page.keyboard.press("Control+f")
            expect(loc("#find-query")).to_be_focused()
            loc("#find-query").fill("聯絡")
            page.keyboard.press("Enter")
            expect(loc("#find-count")).to_have_text("1 / 3")
            page.keyboard.press("Enter")
            expect(loc("#input-page-jump")).to_have_value("2")
            page.keyboard.press("Shift+Enter")
            expect(loc("#input-page-jump")).to_have_value("1")
            loc("#find-prev").click()
            expect(loc("#input-page-jump")).to_have_value("3")
            expect(loc("#btn-zoom-in")).to_be_disabled()  # The small page already fills the width at 220%.
            loc("#btn-zoom-out").click()
            expect(loc("#zoom-select")).to_have_value("210")
            expect(loc(".reader-page-item.is-current .find-hit.current")).to_be_visible()
            page.keyboard.press("Escape")
            expect(loc(".find-hit")).to_have_count(0)
            expect(loc(".doc-tab .dirty-dot")).to_be_hidden()
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".reader-page-item.is-current .overlay-text-block").first.click()
            expect(loc(".inline-pdf-text")).to_have_css("color", "rgb(0, 51, 153)")
            expect(loc("#fmt-font-select")).to_have_value("builtin_noto_serif_tc")
            page.keyboard.press("Escape")
            page.click("#btn-new-tab")
            tabs = loc("#doc-tabs-strip .doc-tab")
            expect(tabs).to_have_count(2)
            tabs.first.drag_to(tabs.last)
            expect(tabs.last).to_contain_text("reader.pdf")
            assert server.app_state.get_tabs_state()[-1]["doc_name"] == "reader.pdf"
            tabs.last.click()
            expect(loc("#input-page-jump")).to_have_value("3")
            tabs.last.click(button="middle")
            expect(tabs).to_have_count(1)
            page.keyboard.press("Control+Shift+t")
            expect(tabs).to_have_count(2)
            expect(loc("#input-page-jump")).to_have_value("3")
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_recent_restores_collapsed_tool_rail(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    source = tmp_path / "recent.pdf"
    c = Canvas(str(source))
    for i in range(3):
        c.drawString(44, 720, "Report " + str(i))
        c.showPage()
    c.save()
    other = tmp_path / "other.pdf"
    c2 = Canvas(str(other))
    c2.drawString(44, 720, "Second Report")
    c2.save()
    server = FoldPDFServer()
    ws = server.app_state.workspace
    ws.remember(other)
    ws.remember(source)
    ws.reading_page(source, 2)
    ws.preferences({"rightOpen": False, "compact": True})
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.goto(server.start())
            loc = page.locator
            pane = loc("#right-pane")
            expect(pane).to_have_css("width", "0px")
            loc("#recent-list .work-file", has_text="recent.pdf").click()
            expect(loc("#input-page-jump")).to_have_value("2")
            expect(pane).to_have_css("width", "54px")
            expect(loc("#btn-toggle-right")).to_have_attribute("aria-expanded", "true")
            loc('#tool-rail-list [data-open-drawer="merge"]').click()
            expect(loc("#drawer-merge")).to_be_visible()
            page.click("#btn-drawer-back")
            page.click("#btn-right-compact")
            page.fill("#tool-search-input", "missing tool")
            page.click("#btn-toggle-right")
            expect(pane).to_have_css("width", "0px")
            # Re-opening the same already-open file switches to existing tab (still 1 tab) and restores right rail.
            page.click("#file-button")
            loc("#file-recent").click()
            loc("#file-sub button", has_text="recent.pdf").click()
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(1)
            expect(pane).to_have_css("width", "230px")
            expect(loc("#tool-search-input")).to_have_value("")
            expect(loc('#tool-rail-list [data-open-drawer="merge"]')).to_be_visible()
            # Opening a distinct recent file creates tab 2.
            page.click("#file-button")
            loc("#file-recent").click()
            loc("#file-sub button", has_text="other.pdf").click()
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(2)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
@pytest.mark.parametrize("entry,compact", [("plus", True), ("Control+t", False), ("Control+n", True), ("menu", False)])
def test_first_blank_document_restores_tool_rail(tmp_path, monkeypatch, entry, compact):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    server = FoldPDFServer()
    ws = server.app_state.workspace
    ws.preferences({"rightOpen": False, "compact": compact, "railWidth": 234})
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1320, "height": 870})
            page.goto(server.start())
            loc = page.locator
            pane = loc("#right-pane")
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(pane).to_have_css("width", "0px")
            if entry == "plus":
                page.click("#btn-new-tab")
            elif entry == "menu":
                page.click("#file-button")
                page.click("#file-new")
            else:
                page.keyboard.press(entry)
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(1)
            expect(pane).to_have_css("width", "54px" if compact else "234px")
            expect(loc("#btn-toggle-right")).to_have_attribute("aria-expanded", "true")
            loc('#tool-rail-list [data-open-drawer="merge"]').click()
            expect(loc("#drawer-merge")).to_be_visible()
            assert ws.prefs["rightOpen"] is False
            page.click("#btn-drawer-back")
            page.click("#btn-toggle-right")
            expect(pane).to_have_css("width", "0px")
            page.click("#btn-new-tab")
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(2)
            expect(loc("#btn-toggle-right")).to_have_attribute("aria-expanded", "false")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_live_line_size_during_drag(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    source = tmp_path / "point-size.pdf"
    c = Canvas(str(source), pagesize=(500, 420))
    c.setFont("Helvetica", 24)
    c.drawString(42, 315, "Sample invoice")
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1180, "height": 820})
            page.goto(server.start())
            loc = page.locator
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            field = loc(".inline-pdf-text")
            hint = loc(".inline-size-hint")
            for zoom in (100, 150):
                loc("#zoom-select").select_option(str(zoom))
                loc(".overlay-text-block").first.click()
                expect(field).to_be_focused()
                page.evaluate("document.fonts.ready")
                grip = loc(".inline-line-grip").bounding_box()
                x, y = grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                expect(hint).to_contain_text("字級 24 pt")
                page.mouse.move(x - 70, y, steps=3)
                expect(hint).to_have_text(re.compile(r"字級 24 pt · 字寬 [0-9]{1,2}%"))
                page.mouse.move(x + 100, y - 12 * zoom / 100, steps=3)
                expect(hint).to_be_in_viewport(ratio=1)
                points = float(hint.inner_text().split()[1])
                assert 0 < points < 24
                assert points == pytest.approx(field.evaluate("e => parseFloat(e.style.fontSize)") * 100 / zoom, abs=.06)
                if zoom == 100:
                    page.keyboard.press("Escape")
                    expect(hint).to_have_count(0)
                    page.mouse.up()
                    expect(loc(".source-edit")).to_have_count(0)
                else:
                    page.mouse.up()
                    expect(hint).to_have_count(0)
                    expect(field).to_be_focused()
                    field.fill("Revised")
                    page.keyboard.press("Enter")
                    preview = loc(".source-edit")
                    expect(preview).to_have_text("Revised")
                    assert points == pytest.approx(preview.evaluate("e => parseFloat(e.style.fontSize)") / 1.5, abs=.06)
                    with page.expect_download() as download:
                        page.keyboard.press("Control+s")
                    saved = extract_page_text_blocks(download.value.path(), 0)["blocks"]
                    revised = next(b for b in saved if b["text"] == "Revised")
                    assert points == pytest.approx(revised["font_size"], abs=.06)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_copy_pages_switch_and_keep_tab(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    server = FoldPDFServer()
    for name, count in [("dest", 1), ("source", 3)]:
        path = tmp_path / (name + ".pdf")
        c = Canvas(str(path), pagesize=(360, 460))
        for i in range(count):
            c.drawString(50, 402, f"{name} {i+1}")
            c.showPage()
        c.save()
        server.app_state.open_in_new_tab(path)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1320, "height": 820})
            page.set_default_timeout(7000)
            page.goto(server.start())
            loc = page.locator
            tabs = loc("#doc-tabs-strip .doc-tab")
            active = loc("#doc-tabs-strip .active .doc-tab-title")
            expect(active).to_have_text("source.pdf")
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".overlay-text-block").first.click()
            loc(".inline-pdf-text").fill("copied draft")
            page.keyboard.press("Enter")
            page.click("#btn-toggle-organize")
            cards = loc(".org-card")
            cards.nth(2).click()
            cards.first.click(modifiers=["Control"])
            cards.first.drag_to(tabs.first)
            expect(active).to_have_text("dest.pdf")
            expect(loc("#page-total-label")).to_have_text("3")
            expect(loc("#input-page-jump")).to_have_value("2")
            out = tmp_path / "result.pdf"
            server.app_state.session.export_assembled_pdf(out)
            assert any(b["text"] == "copied draft" for b in extract_page_text_blocks(out, 1)["blocks"])
            assert extract_page_text_blocks(out, 2)["blocks"][0]["text"] == "source 3"
            page.keyboard.press("Control+z")
            expect(loc("#page-total-label")).to_have_text("1")
            page.keyboard.press("Control+y")
            expect(loc("#page-total-label")).to_have_text("3")
            page.keyboard.press("Control+Tab")
            expect(active).to_have_text("source.pdf")
            expect(loc(".source-edit")).to_have_text("copied draft")
            page.keyboard.press("Control+Shift+Tab")
            expect(active).to_have_text("dest.pdf")
            tabs.last.click(button="right")
            loc("#pdf-context-menu").get_by_text("關閉其他分頁").click()
            expect(loc("#exit-list li")).to_have_text("dest.pdf")
            page.click("#exit-cancel")
            expect(tabs).to_have_count(2)
            tabs.last.click(button="right")
            loc("#pdf-context-menu").get_by_text("關閉其他分頁").click()
            page.click("#exit-discard")
            expect(tabs).to_have_count(1)
            expect(active).to_have_text("source.pdf")
            expect(loc(".source-edit")).to_have_text("copied draft")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_literal_replace_across_pages_and_undo(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from foldpdf.editor_ops import extract_page_text_blocks

    pdfmetrics.registerFont(TTFont("ReplaceTC", "foldpdf/assets/fonts/NotoSansTC-Regular.ttf"))
    source = tmp_path / "replace.pdf"
    c = Canvas(str(source), pagesize=(490, 480))
    for text in ["聯絡帳號和帳號", "帳號 A+B", "保留原文"]:
        c.setFont("ReplaceTC", 18)
        c.drawString(42, 360, text)
        c.showPage()
    c.save()
    original = source.read_bytes()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1200, "height": 820})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.keyboard.press("Control+h")
            expect(loc("#replace-panel")).to_be_visible()
            search = loc("#find-query")
            search.fill("帳號")
            search.press("Enter")
            expect(loc("#find-count")).to_have_text("1 / 3")
            value = loc("#replace-value")
            value.fill("使用者")
            expect(loc("#replace-preview mark")).to_have_text("帳號")
            expect(loc("#replace-preview strong")).to_have_text("使用者")
            loc("#replace-one").click()
            drafts = loc(".source-edit")
            expect(drafts).to_have_text("聯絡使用者和帳號")
            expect(loc("#find-count")).to_have_text("已取代，剩 2 筆")
            value.fill("帳戶")
            loc("#replace-all").click()
            expect(loc("#app-confirm-dialog")).to_be_visible()
            loc("#app-confirm-cancel").click()
            expect(loc("#app-confirm-dialog")).to_be_hidden()
            expect(drafts).to_have_text("聯絡使用者和帳號")
            loc("#replace-all").click()
            expect(loc("#app-confirm-dialog")).to_be_visible()
            loc("#app-confirm-ok").click()
            expect(drafts).to_have_text(["聯絡使用者和帳戶", "帳戶 A+B"])
            expect(loc("#find-count")).to_have_text("已取代 2 筆")
            loc("#btn-undo").click()
            expect(drafts).to_have_text("聯絡使用者和帳號")
            expect(loc("#find-count")).to_have_text("1 / 2")
            loc("#btn-redo").click()
            expect(drafts).to_have_count(2)
            search.fill("a+b")
            search.press("Enter")
            expect(loc("#find-count")).to_have_text("1 / 1")
            value.fill("$1")
            value.press("Enter")
            expect(drafts).to_have_text(["聯絡使用者和帳戶", "帳戶 $1"])
            page.keyboard.press("Escape")
            expect(loc("#find-bar")).to_be_hidden()
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            for i, text in enumerate(["聯絡使用者和帳戶", "帳戶 $1", "保留原文"]):
                blocks = extract_page_text_blocks(download.value.path(), i)["blocks"]
                assert any(b["text"] == text for b in blocks)
            assert source.read_bytes() == original
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_painter_images_and_favorite_stamp(tmp_path):
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "styles.pdf"
    c = Canvas(str(source), pagesize=(600, 650))
    c.setFont("Helvetica-Bold", 20)
    c.setFillColorRGB(.2, .4, .6)
    c.drawString(45, 580, "Source")
    c.setFont("Helvetica", 12)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(45, 490, "Target")
    c.drawImage(ImageReader(Image.new("RGB", (80, 56), "red")), 45, 300, 160, 100)
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1240, "height": 870},
                                    permissions=["clipboard-read", "clipboard-write"])
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            loc("#zoom-select").select_option("100")
            wrap = loc(".preview-canvas-wrap").first
            for fmt in ("PNG", "JPG"):
                wrap.click(button="right", position={"x": 110, "y": 300})
                with page.expect_download() as download:
                    loc("#pdf-context-menu .ctx-item").filter(has_text="圖片").click()
                    loc(".ctx-item").filter(has_text="另存成 " + fmt).click()
                with Image.open(download.value.path()) as image:
                    assert image.format == ("PNG" if fmt == "PNG" else "JPEG")
                    assert image.size == (80, 56)
                    assert image.getpixel((10, 10))[0] > 248
            wrap.click(button="right", position={"x": 110, "y": 300})
            loc("#pdf-context-menu .ctx-item").filter(has_text="圖片").click()
            loc(".ctx-item").filter(has_text="複製圖片").click()
            expect(loc(".toast").filter(has_text="已複製原始圖片")).to_be_visible()
            assert page.evaluate("""async () => {
                const [item] = await navigator.clipboard.read();
                const img = await createImageBitmap(await item.getType("image/png"));
                return [img.width, img.height];
            }""") == [80, 56]
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            lines = loc(".overlay-text-block")
            lines.first.click()
            field = loc(".inline-pdf-text")
            field.dispatch_event("wheel", {"ctrlKey": True, "deltaY": -100, "bubbles": True})
            expect(loc(".inline-size-hint")).to_contain_text("20.5 pt")
            expect(loc("#zoom-select")).to_have_value("100")
            page.keyboard.press("Escape")
            expect(loc(".source-edit")).to_have_count(0)
            lines.first.click()
            loc("#btn-fmt-underline").click()
            brush = loc("#btn-format-painter")
            brush.click()
            expect(brush).to_have_attribute("aria-pressed", "true")
            lines.nth(1).click()
            expect(brush).to_have_attribute("aria-pressed", "false")
            target = loc(".source-edit").filter(has_text="Target")
            expect(target).to_have_css("color", "rgb(51, 102, 153)")
            expect(target).to_have_css("font-size", "20px")
            expect(target).to_have_css("text-decoration-line", "underline")
            page.keyboard.press("Control+z")
            expect(target).to_have_count(0)
            page.keyboard.press("Control+y")
            expect(target).to_have_count(1)
            brush.click()
            page.keyboard.press("Escape")
            expect(brush).to_have_attribute("aria-pressed", "false")
            page.click('#tool-rail-list [data-open-drawer="annotate"]')
            loc("#stamp-date-format").select_option("roc")
            loc("#stamp-date-mode").select_option("custom")
            loc("#stamp-date").fill("2024-02-29")
            loc("#stamp-custom-text").fill("已複核")
            loc("#stamp-save").click()
            expect(loc("#stamp-presets")).to_contain_text("已複核")
            loc("#stamp-custom-text").fill("其他")
            loc("#stamp-use").click()
            expect(loc("#stamp-custom-text")).to_have_value("已複核")
            expect(loc("#editor-mode-hint")).to_contain_text("民國113年02月29日")
            loc("#stamp-delete").click()
            expect(loc("#app-confirm-dialog")).to_be_visible()
            expect(loc("#app-confirm-message")).to_have_text("從本機刪除這個常用章？")
            loc("#app-confirm-ok").click()
            expect(loc("#app-confirm-dialog")).to_be_hidden()
            expect(loc("#stamp-use")).to_be_disabled()
            expect(loc("#stamp-presets")).to_contain_text("尚無常用章")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_restore_zoom_and_offsets(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "resume.pdf"
    c = Canvas(str(source), pagesize=(880, 950))
    for n in range(3):
        c.drawString(60, 810, "Page " + str(n))
        c.showPage()
    c.save()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        for first in (True, False):
            server = FoldPDFServer()
            server.app_state.open_in_new_tab(source)
            try:
                page = browser.new_page(viewport={"width": 1050, "height": 750})
                page.goto(server.start())
                loc = page.locator
                expect(loc("#splash-overlay")).to_be_hidden()
                if first:
                    loc("#zoom-select").select_option("200")
                    page.wait_for_timeout(300)
                    with page.expect_response("**/api/workspace/position", timeout=6000):
                        loc("#reader-scroll").evaluate("e => e.scrollTo(345, 2410)")
                        expect(loc("#input-page-jump")).to_have_value("2")
                    loc("#btn-new-tab").click()
                    expect(loc("#zoom-select")).to_have_value("fit-width")
                    expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(2)
                    loc("#doc-tabs-strip .doc-tab").filter(has_text="resume.pdf").click()
                expect(loc("#zoom-select")).to_have_value("200")
                expect(loc("#input-page-jump")).to_have_value("2")
                page.wait_for_timeout(450)
                offsets = loc("#reader-scroll").evaluate("e => [e.scrollLeft, e.scrollTop]")
                assert offsets == pytest.approx([345, 2410], abs=2)
                page.close()
            finally:
                server.stop()
        browser.close()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_clean_tab_close_and_unsaved_guard(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    app = server.app_state
    target = tmp_path / "first.pdf"
    app.native_dialogs["save_file"] = lambda _: str(target)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            tabs = loc("#doc-tabs-strip .doc-tab")
            modal = loc("#close-tab-confirm-modal")
            page.click("#btn-new-tab")
            expect(tabs).to_have_count(1)
            expect(loc(".doc-tab.active .dirty-dot")).to_be_hidden()
            expect(loc("#status-save")).to_have_text("空白文件")
            page.keyboard.press("Control+w")
            expect(tabs).to_have_count(0)
            expect(modal).to_be_hidden()
            page.click("#btn-new-tab")
            expect(tabs).to_have_count(1)
            with page.expect_response("**/api/doc/rotate"):
                page.click("#btn-rotate-right")
            expect(loc("#status-save")).to_have_text("尚未儲存")
            tabs.first.click(button="middle")
            expect(modal).to_be_visible()
            loc("#btn-close-tab-cancel").click()
            page.keyboard.press("Control+s")
            expect(loc("#status-save")).to_have_text("已儲存")
            assert target.exists()
            loc("#btn-new-tab").click()
            expect(tabs).to_have_count(2)
            tabs.first.locator(".tab-close").click()
            expect(tabs).to_have_count(1)
            expect(modal).to_be_hidden()
            page.click("#file-button")
            page.click("#file-close-all")
            expect(tabs).to_have_count(0)
            expect(loc("#exit-dialog")).to_be_hidden()
            # Ctrl+W must finish the inline field before checking for unsaved work.
            sample = tmp_path / "typed.pdf"
            c = Canvas(str(sample))
            c.drawString(40, 740, "Original")
            c.save()
            page.set_input_files("#input-open-pdf", sample)
            expect(tabs).to_have_count(1)
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".overlay-text-block").first.click()
            loc(".inline-pdf-text").fill("Changed")
            page.keyboard.press("Control+w")
            expect(modal).to_be_visible()
            page.click("#btn-close-tab-cancel")
            expect(loc(".source-edit")).to_have_text("Changed")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_ocr_preview_save_separate_from_original(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from PIL import Image, ImageDraw, ImageFont
    from foldpdf.editor_ops import extract_page_text_blocks

    source, target = tmp_path / "scan.pdf", tmp_path / "searchable.pdf"
    image = Image.new("RGB", (600, 240), "white")
    font = ImageFont.truetype("foldpdf/assets/fonts/NotoSansTC-Regular.ttf", 48)
    ImageDraw.Draw(image).text((30, 55), "系統帳號管理", font=font, fill="#18324a")
    c = Canvas(str(source), pagesize=(480, 360))
    c.drawInlineImage(image, 30, 100, 420, 168)
    c.save()
    before = source.read_bytes()
    server = FoldPDFServer()
    app = server.app_state
    app.open_in_new_tab(source)
    original_state = app.session.get_state()
    first = app.session
    paths = iter(["", str(source), str(target)])
    suggested = []
    def choose(name):
        suggested.append(name)
        return next(paths)
    app.native_dialogs["save_file"] = choose
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            titles = loc("#doc-tabs-strip .doc-tab-title")
            page.click('#tool-rail-list [data-open-drawer="ocr"]')
            with page.expect_response("**/api/tools/ocr", timeout=90000) as reply:
                page.click("#btn-run-ocr")
            assert reply.value.ok
            expect(titles).to_have_text(["scan.pdf", "scan_OCR可搜尋.pdf"])
            expect(loc("#status-save")).to_have_text("尚未儲存")
            assert first.get_state() == original_state
            assert app.session is not first and not app.session.origin_path
            assert not app.session.saved_destination()
            for cancelled in (True, False):
                with page.expect_response("**/api/doc/save") as res:
                    loc("#btn-primary-cta").click()
                if cancelled:
                    assert res.value.json()["cancelled"]
                else:
                    assert res.value.status == 400
                expect(loc("#loading-overlay")).to_be_hidden()
                assert first.get_state() == original_state and app.session.dirty
                assert source.read_bytes() == before and not target.exists()
            page.keyboard.press("Control+s")
            expect(titles).to_have_text(["scan.pdf", "searchable.pdf"])
            expect(loc("#status-save")).to_have_text("已儲存")
            assert suggested == ["scan_OCR可搜尋.pdf"] * 3
            assert app.session.saved_destination() == str(target.resolve())
            assert source.read_bytes() == before and first.get_state() == original_state
            recognized = loc("#ocr-text-output")
            assert "系統帳號管理" in recognized.input_value()
            titles.first.click()
            expect(recognized).to_have_value("")
            expect(loc("#ocr-result-box")).to_be_hidden()
            titles.last.click()
            expect(recognized).to_have_value(re.compile("系統帳號管理"))
            assert not extract_page_text_blocks(source, 0)["blocks"]
            assert any("系統帳號管理" in b["text"] for b in extract_page_text_blocks(target, 0)["blocks"])
            page.keyboard.press("Control+w")
            expect(titles).to_have_text(["scan.pdf"])
            page.keyboard.press("Control+w")
            expect(titles).to_have_count(0)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_ocr_preserves_source_drafts(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    path = tmp_path / "invoice.pdf"
    c = Canvas(str(path), pagesize=(400, 500))
    c.drawString(50, 430, "Invoice")
    c.save()
    server = FoldPDFServer()
    app = server.app_state
    app.open_in_new_tab(path)
    original = app.session
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".overlay-text-block").first.click()
            loc(".inline-pdf-text").fill("Revised")
            page.keyboard.press("Enter")
            page.click('#tool-rail-list [data-open-drawer="ocr"]')
            page.check("#ocr-skip-existing")
            with page.expect_response("**/api/tools/ocr", timeout=90000) as reply:
                page.click("#btn-run-ocr")
            assert reply.value.ok
            tabs = loc("#doc-tabs-strip .doc-tab")
            expect(tabs).to_have_count(2)
            assert not original.dirty and not original.get_state()["can_undo"]
            output = tmp_path / "preview.pdf"
            app.session.export_assembled_pdf(output)
            assert any(b["text"] == "Revised" for b in extract_page_text_blocks(output, 0)["blocks"])
            page.keyboard.press("Control+w")
            expect(loc("#close-tab-confirm-modal")).to_be_visible()
            loc("#btn-close-tab-confirm").click()
            expect(tabs).to_have_count(1)
            expect(loc(".source-edit")).to_have_text("Revised")
            expect(loc("#status-save")).to_have_text("尚未儲存")
            page.keyboard.press("Control+z")
            expect(loc(".source-edit")).to_have_count(0)
            expect(loc("#status-save")).to_have_text("已儲存")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
@pytest.mark.parametrize("running,compact", [(False, True), (True, False)])
def test_default_pdf_open_restores_right_tools(tmp_path, running, compact):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.main import _parse_args, _resolve_initial_intent
    from foldpdf.ipc import send_to_running_instance, write_instance_info

    path = tmp_path / "開啟 測試.pdf"
    c = Canvas(str(path))
    for i in range(3):
        c.drawString(50, 700, str(i + 1))
        c.showPage()
    c.save()
    mode, paths = _resolve_initial_intent(_parse_args([str(path)]))
    assert mode == "open"
    server = FoldPDFServer()
    app = server.app_state
    ws = app.workspace
    ws.preferences({"rightOpen": False, "compact": compact, "railWidth": 234})
    ws.remember(path)
    ws.reading_page(path, 2)
    if not running:
        app.open_in_new_tab(paths[0])
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1320, "height": 830})
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            pane = loc("#right-pane")
            if running:
                expect(pane).to_have_css("width", "0px")
                page.click("#btn-new-tab")
                expect(loc("#status-save")).to_have_text("空白文件")
                page.click("#btn-rotate-right")
                expect(loc("#status-save")).to_have_text("尚未儲存")
                page.fill("#tool-search-input", "no-such-tool")
                page.click("#btn-toggle-right")
                expect(pane).to_have_css("width", "0px")
                write_instance_info(server.port, app.token, runtime_dir=tmp_path)
                assert send_to_running_instance(mode, paths, runtime_dir=tmp_path)
            expect(loc("#doc-tabs-strip .active .doc-tab-title")).to_have_text(path.name)
            expect(loc("#input-page-jump")).to_have_value("2")
            expect(pane).to_have_css("width", "54px" if compact else "234px")
            expect(loc("#btn-toggle-right")).to_have_attribute("aria-expanded", "true")
            expect(loc("#tool-search-input")).to_have_value("")
            loc('#tool-rail-list [data-open-drawer="ocr"]').click()
            expect(loc("#drawer-ocr")).to_be_visible()
            assert ws.prefs["rightOpen"] is False
            if running:
                loc("#doc-tabs-strip .doc-tab").first.click()
                expect(loc("#status-save")).to_have_text("尚未儲存")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_edit_rail_picture_signature_and_stamp_drawer(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "office.pdf"
    c = Canvas(str(source), pagesize=(500, 650))
    c.drawString(40, 520, "Approval")
    c.save()
    server = FoldPDFServer()
    app = server.app_state
    app.workspace.preferences({"order": ["text-edit", "forms", "annotate"], "favorites": ["annotate"]})
    app.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 800})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc('#edit-rail [title="更多"], #ann-tool-grid, #tool-rail-list [data-open-drawer="text-edit"]')).to_have_count(0)
            stamp = loc("#tool-rail-list .rail-item").first
            expect(stamp).to_have_accessible_name("印章與簽核")
            expect(stamp).to_have_class(re.compile("favorite"))
            with page.expect_file_chooser() as picker:
                loc("#edit-rail #btn-ann-insert-img").click()
            picker.value.set_files("brand/AppIcon.png")
            expect(loc("#btn-ann-insert-img")).to_have_attribute("aria-pressed", "true")
            expect(loc("#right-pane")).to_have_css("width", "54px")
            loc(".page-overlay-layer").first.click(position={"x": 180, "y": 180})
            expect(loc(".kind-image img")).to_have_count(1)
            page.click("#quick-sign")
            expect(loc("#signature-modal")).to_be_visible()
            page.click("#btn-sig-cancel")
            stamp.click()
            expect(loc("#drawer-title")).to_have_text("印章與簽核")
            expect(loc("#drawer-annotate h4").first).to_have_text("公司章／職章")
            expect(loc("#drawer-annotate [data-canvas-tool]")).to_have_count(0)
            expect(loc("#stamp-presets")).to_be_visible()
            expect(loc("#btn-open-sig-modal")).to_be_visible()
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                page.screenshot(path="test-results/office-rail.png")
            page.click("#btn-drawer-back")
            page.click('#tool-rail-list [data-open-drawer="forms"]')
            page.click("#btn-forms-fallback-ann")
            expect(loc('#edit-rail [data-canvas-tool="textbox"]')).to_have_attribute("aria-pressed", "true")
            expect(loc("#drawer-annotate")).to_be_hidden()
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_format_painter_preserves_text_aspect_ratio_and_width(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks
    from foldpdf.fonts import resolve_font_name

    source = tmp_path / "painter-width.pdf"
    font_name = resolve_font_name("builtin_noto_sans_tc")
    c = Canvas(str(source), pagesize=(540, 620))
    c.setFont(font_name, 24)
    c.setFillColorRGB(0.06, 0.43, 0.38)
    c.drawString(50, 520, "系統主旨")
    c.setFont(font_name, 12)
    c.setFillColorRGB(0.12, 0.13, 0.14)
    c.drawString(50, 420, "補充說明")
    c.drawString(50, 340, "備註欄位")
    c.save()

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 860})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            loc("#zoom-select").select_option("100")
            page.click('#edit-rail [data-canvas-tool="text_edit"]')

            lines = loc(".overlay-text-block")
            expect(lines).to_have_count(3)
            src_box = lines.nth(0).bounding_box()
            orig_target_box = lines.nth(1).bounding_box()
            assert src_box["width"] > orig_target_box["width"] * 1.5

            # Select large top line, switch to bundled Huninn font, and paint onto smaller line below.
            lines.nth(0).click()
            loc("#font-preview-trigger").click()
            loc(".font-preview-row").filter(has_text="粉圓體").click()
            page.evaluate("document.fonts.ready")
            loc("#btn-format-painter").click()
            expect(loc("#btn-format-painter")).to_have_attribute("aria-pressed", "true")
            lines.nth(1).click()
            expect(loc("#btn-format-painter")).to_have_attribute("aria-pressed", "false")
            page.evaluate("document.fonts.ready")

            painted = loc(".source-edit").filter(has_text="補充說明")
            expect(painted).to_have_count(1)
            expect(painted).to_have_css("color", "rgb(15, 110, 97)")
            expect(painted).to_have_css("font-size", "24px")
            # Wait for rAF scaleX fit and verify no horizontal compression occurs.
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            scale_x = painted.locator(".line-preview").evaluate(
                "el => new DOMMatrixReadOnly(getComputedStyle(el).transform).a"
            )
            assert scale_x == pytest.approx(1.0, abs=0.02)
            painted_box = painted.bounding_box()
            assert painted_box["width"] > orig_target_box["width"] * 1.6
            # Cover mask must remain confined to the original narrow target block width.
            mask_width_px = painted.evaluate(
                "el => parseFloat(el.style.getPropertyValue('--mask-width')) / 100 * el.getBoundingClientRect().width"
            )
            assert mask_width_px == pytest.approx(orig_target_box["width"], abs=2.5)

            # Enlarging a small line via the toolbar font-size selector must also avoid horizontal squishing.
            lines.nth(2).click()
            loc("#fmt-font-size").select_option("24")
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            enlarged = loc(".source-edit").filter(has_text="備註欄位")
            expect(enlarged).to_have_css("font-size", "24px")
            enlarged_scale_x = until(lambda: enlarged.locator(".line-preview").evaluate(
                "el => new DOMMatrixReadOnly(getComputedStyle(el).transform).a"
            ), lambda now: abs(now - 1) <= 0.02)
            assert enlarged_scale_x == pytest.approx(1.0, abs=0.02)

            # Painting a smaller 12pt style back onto the enlarged line should shrink its box height cleanly.
            lines.nth(2).click()
            loc("#fmt-font-size").select_option("12")
            loc("#btn-format-painter").click()
            lines.nth(1).click()
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            shrunk_box = loc(".source-edit").filter(has_text="補充說明").bounding_box()
            assert shrunk_box["height"] == pytest.approx(orig_target_box["height"], abs=2.5)
            # Undo the shrink-back and the 12pt change so both lines return to 24pt for saved PDF verification.
            page.keyboard.press("Control+z")
            page.keyboard.press("Control+z")

            # Verify saved PDF preserves proportional width (no ReportLab horizontal compression).
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            saved_blocks = extract_page_text_blocks(download.value.path(), 0)["blocks"]
            top_saved = next(b for b in saved_blocks if b["text"] == "系統主旨")
            painted_saved = next(b for b in saved_blocks if b["text"] == "補充說明")
            enlarged_saved = next(b for b in saved_blocks if b["text"] == "備註欄位")
            assert painted_saved["font_size"] == pytest.approx(24.0, abs=0.5)
            assert painted_saved["nw"] == pytest.approx(top_saved["nw"], rel=0.12)
            assert enlarged_saved["font_size"] == pytest.approx(24.0, abs=0.5)
            assert enlarged_saved["nw"] == pytest.approx(top_saved["nw"], rel=0.15)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_context_menu_dedup_and_right_rail_long_press_reorder(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "rail-ctx.pdf"
    c = Canvas(str(source), pagesize=(500, 620))
    c.drawString(48, 520, "Page One")
    c.showPage()
    c.drawString(48, 520, "Page Two")
    c.save()

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840},
                                    permissions=["clipboard-read", "clipboard-write"])
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            # 1. Page right-click menu removes right/left-rail duplicates, keeps Print/page actions, and adds Copy Text.
            loc(".preview-canvas-wrap").first.click(button="right", position={"x": 100, "y": 100})
            menu = loc("#pdf-context-menu")
            expect(menu).to_be_visible()
            for removed in ("印章與簽核…", "改字…", "敏感資料永久塗黑…", "加入浮水印…", "加入頁碼與頁首頁尾…", "壓縮最佳化…"):
                expect(menu.locator(".ctx-item").filter(has_text=removed)).to_have_count(0)
            for kept in ("貼上", "複製整頁文字", "朗讀", "旋轉", "插入", "擷取", "列印…", "刪除這一頁"):
                expect(menu.locator(".ctx-item").filter(has_text=kept)).to_have_count(1)
            assert menu.locator(".ctx-item").count() == 8  # Nothing about pictures where there is none
            page.keyboard.press("Escape")
            expect(menu).to_be_hidden()

            # On selected text the menu starts with a row of icons. It is copied cleanly.
            expect(loc(".reader-text span").first).to_have_text("Page One")
            page.evaluate("""() => {
                const span = document.querySelector('.reader-text span');
                const range = document.createRange();
                range.selectNodeContents(span);
                const sel = window.getSelection();
                sel.removeAllRanges();
                sel.addRange(range);
            }""")
            loc(".reader-text span").first.click(button="right")
            assert menu.locator(".ctx-item").count() == 9
            menu.locator("[data-do=copy]").click()
            expect(menu).to_be_hidden()
            expect(loc(".toast").filter(has_text="已複製選取文字")).to_be_visible()
            assert page.evaluate("() => navigator.clipboard.readText()") == "Page One"

            # 2. Long-press directly on right tool rail to drag an item up and persist order across reload.
            def rail_keys():
                return loc("#tool-rail-list .rail-item").evaluate_all(
                    "els => els.map(el => el.dataset.openDrawer || el.dataset.action)"
                )

            initial_order = rail_keys()
            assert initial_order[0] == "annotate"
            src = loc('#tool-rail-list .rail-item[data-open-drawer="compress"]')
            dst = loc('#tool-rail-list .rail-item[data-open-drawer="annotate"]')
            src_box = src.bounding_box()
            dst_box = dst.bounding_box()
            page.mouse.move(src_box["x"] + src_box["width"] / 2, src_box["y"] + src_box["height"] / 2)
            page.mouse.down()
            page.wait_for_timeout(300)
            expect(src).to_have_class(re.compile("rail-dragging"))
            page.mouse.move(dst_box["x"] + dst_box["width"] / 2, dst_box["y"] + 4, steps=6)
            expect(dst).to_have_class(re.compile("rail-drop-before"))
            with page.expect_response("**/api/workspace/settings") as reply:
                page.mouse.up()
            assert reply.value.ok
            # Releasing a long-press drag must not open the tool drawer.
            expect(loc("#drawer-compress")).to_be_hidden()
            assert rail_keys()[0] == "compress"

            # Reload and verify the new order persisted.
            page.reload()
            expect(loc("#splash-overlay")).to_be_hidden()
            assert rail_keys()[0] == "compress"

            # Short click still opens the tool drawer normally.
            loc('#tool-rail-list .rail-item[data-open-drawer="compress"]').click()
            expect(loc("#drawer-compress")).to_be_visible()
            expect(loc("#drawer-title")).to_have_text("壓縮最佳化")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_unified_document_and_draft_history_timeline(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "timeline-demo.pdf"
    c = Canvas(str(source), pagesize=(500, 620))
    c.drawString(48, 520, "Timeline Page One")
    c.showPage()
    c.drawString(48, 520, "Timeline Page Two")
    c.save()

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            # Perform two document-level operations: rotate right, then insert a blank page.
            page.click("#btn-rotate-right")
            expect(loc("#status-save")).to_have_text("尚未儲存")
            with page.expect_response("**/api/doc/insert_blank"):
                page.click("#btn-insert-blank")
            expect(loc("#page-total-label")).to_have_text("3")

            # Open the unified history drawer and inspect document history entries.
            page.click("#btn-history")
            expect(loc("#drawer-history")).to_be_visible()
            doc_rows = loc("#doc-history button")
            expect(doc_rows).to_have_count(3)
            expect(loc("#doc-history-count")).to_have_text("共 2 步變更")
            expect(doc_rows.nth(0)).to_contain_text("開啟文件")
            expect(doc_rows.nth(1)).to_contain_text("向右旋轉 90°")
            expect(doc_rows.nth(2)).to_contain_text("插入空白頁")
            expect(doc_rows.nth(2)).to_have_attribute("aria-current", "true")
            expect(doc_rows.nth(2).locator("time")).to_have_text(re.compile(r"^\d{2}:\d{2}:\d{2}$"))

            # Click step 1 ("向右旋轉 90°") -> restores 2 pages and marks step 2 as future.
            with page.expect_response("**/api/doc/history/jump"):
                doc_rows.nth(1).click()
            expect(loc("#page-total-label")).to_have_text("2")
            expect(doc_rows.nth(1)).to_have_attribute("aria-current", "true")
            expect(doc_rows.nth(2)).to_have_class(re.compile("future"))

            # Click step 0 ("開啟文件") -> returns to clean saved state.
            with page.expect_response("**/api/doc/history/jump"):
                doc_rows.nth(0).click()
            expect(loc("#status-save")).to_have_text("已儲存")
            assert server.app_state.session.pages[0]["rotation"] == 0

            # Jump forward to step 2 ("插入空白頁") -> restores 3 pages.
            with page.expect_response("**/api/doc/history/jump"):
                doc_rows.nth(2).click()
            expect(loc("#page-total-label")).to_have_text("3")

            # Add an in-progress draft text edit so both document and draft history appear together.
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".overlay-text-block").first.dblclick()
            inline = loc(".inline-pdf-text")
            expect(inline).to_be_visible()
            inline.fill("Timeline Edited")
            page.keyboard.press("Enter")
            expect(loc(".kind-text_edit")).to_have_count(1)

            expect(loc("#drawer-history")).to_be_visible()
            expect(loc("#doc-history button")).to_have_count(3)
            expect(loc("#edit-history button")).to_have_count(2)
            expect(loc("#edit-history-count")).to_have_text("共 1 步")
            expect(loc("#edit-history button").nth(1).locator("time")).to_have_text(
                re.compile(r"^\d{2}:\d{2}:\d{2}$")
            )

            # Going back to step 0 takes the edit back too, since it was made later. Nothing is lost, so nothing is asked.
            with page.expect_response("**/api/doc/history/jump"):
                loc("#doc-history button").nth(0).click()
            expect(loc("#page-total-label")).to_have_text("2")
            expect(loc(".kind-text_edit")).to_have_count(0)
            expect(loc("#status-save")).to_have_text("已儲存")
            for _ in range(3):
                page.click("#btn-redo")
                expect(loc("#loading-overlay")).to_be_hidden()
                page.wait_for_timeout(150)
            expect(loc("#page-total-label")).to_have_text("3")
            expect(loc(".kind-text_edit")).to_have_count(1)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_file_advanced_options_dialog_and_resource_controls(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    source = tmp_path / "advanced-demo.pdf"
    c = Canvas(str(source), pagesize=(500, 620))
    c.drawString(48, 520, "Advanced Options Page One")
    c.showPage()
    c.drawString(48, 520, "Advanced Options Page Two")
    c.save()

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-text").first).to_be_attached()

            # Open Office-style File -> Advanced dialog.
            page.click("#file-button")
            page.click("#file-advanced")
            expect(loc("#advanced-dialog")).to_be_visible()
            expect(loc("#adv-stat-cache")).to_contain_text("上限 64 MB")
            expect(loc("#adv-stat-ocr")).not_to_have_text("檢查中…")

            # Disable resource-heavy features and switch to low-memory / 1-step history.
            loc("#adv-ocr-enabled").uncheck()
            loc("#adv-low-mem").check()
            loc("#adv-disable-thumbs").check()
            loc("#adv-reader-text").uncheck()
            loc("#adv-history-limit").select_option("1")
            loc("#adv-reduced-motion").check()
            loc("#adv-skip-splash").check()
            with page.expect_response("**/api/workspace/settings"):
                page.click("#adv-save")
            expect(loc("#advanced-dialog")).to_be_hidden()

            # Reader text layer is removed immediately.
            expect(loc(".reader-text")).to_have_count(0)

            # Left thumbnail pane uses lightweight text list with zero thumbnail <img> elements.
            page.click("#btn-toggle-left")
            expect(loc(".thumb-disabled-banner")).to_be_visible()
            expect(loc("#thumb-list img")).to_have_count(0)
            expect(loc("#thumb-list .thumb-item")).to_have_count(2)

            # OCR drawer reflects disabled state.
            page.click('#tool-rail-list [data-open-drawer="ocr"]')
            expect(loc("#btn-run-ocr")).to_be_disabled()
            expect(loc("#btn-run-ocr")).to_contain_text("停用")

            # Settings drawer syncs reduced motion and exposes shortcut button.
            page.click("#btn-open-settings")
            expect(loc("#chk-reduced-motion")).to_be_checked()
            expect(loc("#info-ocr")).to_contain_text("停用")

            # Reload preserves all Advanced settings and skips splash immediately.
            page.reload()
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-text")).to_have_count(0)
            page.click("#file-button")
            page.click("#file-advanced")
            expect(loc("#advanced-dialog")).to_be_visible()
            expect(loc("#adv-ocr-enabled")).not_to_be_checked()
            expect(loc("#adv-low-mem")).to_be_checked()
            expect(loc("#adv-disable-thumbs")).to_be_checked()
            expect(loc("#adv-reader-text")).not_to_be_checked()
            expect(loc("#adv-history-limit")).to_have_value("1")
            expect(loc("#adv-skip-splash")).to_be_checked()
            expect(loc("#adv-stat-cache")).to_contain_text("上限 16 MB")
            expect(loc("#adv-stat-ocr")).to_have_text("已停用（未載入）")

            # Release memory button clears preview cache and updates status text.
            with page.expect_response("**/api/workspace/release_memory"):
                page.click("#adv-release-mem")
            expect(loc("#adv-release-status")).to_contain_text("已清空預覽快取")
            expect(loc("#adv-stat-cache")).to_contain_text("0 張")

            # Reset defaults and save restores OCR, text layer, and thumbnails.
            page.click("#adv-reset")
            with page.expect_response("**/api/workspace/settings"):
                page.click("#adv-save")
            expect(loc("#advanced-dialog")).to_be_hidden()
            expect(loc(".reader-text").first).to_be_attached()
            page.click('#tool-rail-list [data-open-drawer="ocr"]')
            expect(loc("#btn-run-ocr")).to_be_enabled()
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_bookmark_editor_and_crop_resize_drawer(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    source = tmp_path / "mixed-sizes.pdf"
    c = Canvas(str(source), pagesize=(400, 500))
    c.drawString(40, 440, "Custom Portrait Page 1")
    c.showPage()
    c.setPageSize((700, 420))
    c.drawString(40, 360, "Custom Landscape Page 2")
    c.save()

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            # 1. Left minimal bookmark panel: collapsible add (with page number), double-click rename,
            #    context menu set_page/indent/delete, and undo — zero permanent action clutter.
            page.click("#btn-toggle-left")
            page.click('[data-left-tab="bookmarks"]')
            expect(loc("#bookmark-toolbar")).to_be_visible()
            expect(loc("#bm-add-panel")).to_be_hidden()
            page.click("#btn-bm-toggle-add")
            expect(loc("#bm-add-panel")).to_be_visible()
            loc("#bm-new-title").fill("封面")
            with page.expect_response("**/api/doc/bookmarks"):
                page.click("#btn-bm-add")
            expect(loc("#bm-add-panel")).to_be_hidden()
            expect(loc("#bookmark-summary")).to_have_text("1")
            expect(loc("#bookmark-list .bookmark-item")).to_have_count(1)
            expect(loc("#bookmark-list .bookmark-item").first).to_contain_text("封面")
            expect(loc("#bookmark-list .bm-actions")).to_have_count(0)

            # Add second bookmark pointing to page 2 directly via target page input.
            page.click("#btn-bm-toggle-add")
            loc("#bm-new-title").fill("附錄")
            loc("#bm-new-page").fill("2")
            with page.expect_response("**/api/doc/bookmarks"):
                loc("#bm-new-title").press("Enter")
            expect(loc("#bookmark-summary")).to_have_text("2")

            # Double-click second bookmark for inline rename to 附錄A.
            second_row = loc("#bookmark-list .bm-row").nth(1)
            second_row.locator(".bookmark-item").dblclick()
            rename_inp = second_row.locator(".bm-rename-input")
            expect(rename_inp).to_be_visible()
            rename_inp.fill("附錄A")
            with page.expect_response("**/api/doc/bookmarks"):
                rename_inp.press("Enter")
            expect(loc("#bookmark-list .bookmark-item").nth(1)).to_contain_text("附錄A")

            # Use context menu to change target page of 附錄A to page 1, then back to page 2.
            loc("#bookmark-list .bm-row").nth(1).click(button="right")
            expect(loc("#pdf-context-menu")).to_be_visible()
            loc("#pdf-context-menu .ctx-item", has_text="更改頁碼").click()
            page_inp = loc("#bookmark-list .bm-row").nth(1).locator(".bm-page-input")
            expect(page_inp).to_be_visible()
            page_inp.fill("1")
            with page.expect_response("**/api/doc/bookmarks"):
                page_inp.press("Enter")
            expect(loc("#bookmark-list .bookmark-item").nth(1)).to_contain_text("P.1")
            # Navigate to P.1; even with 2 bookmarks on P.1, only 1 bookmark row is highlighted active.
            loc("#bookmark-list .bookmark-item").first.click()
            expect(loc("#input-page-jump")).to_have_value("1")
            expect(loc("#bookmark-list .bm-row.is-active")).to_have_count(1)
            # Undo restores 附錄A back to P.2.
            with page.expect_response("**/api/doc/undo"):
                page.click("#btn-undo")
            expect(loc("#bookmark-list .bookmark-item").nth(1)).to_contain_text("P.2")

            # Use context menu to indent second bookmark as child.
            loc("#bookmark-list .bm-row").nth(1).click(button="right")
            with page.expect_response("**/api/doc/bookmarks"):
                loc("#pdf-context-menu .ctx-item", has_text="設為子書籤").click()
            assert server.app_state.session.bookmarks[1]["level"] == 1

            # Use context menu to delete second bookmark and verify Undo restores it.
            loc("#bookmark-list .bm-row").nth(1).click(button="right")
            with page.expect_response("**/api/doc/bookmarks"):
                loc("#pdf-context-menu .ctx-item", has_text="刪除").click()
            expect(loc("#bookmark-summary")).to_have_text("1")
            with page.expect_response("**/api/doc/undo"):
                page.click("#btn-undo")
            expect(loc("#bookmark-summary")).to_have_text("2")

            # 2. Right drawer: Normalize mixed pages to A4 (auto orientation).
            page.click('#tool-rail-list [data-open-drawer="crop-resize"]')
            expect(loc("#drawer-crop-resize")).to_be_visible()
            with page.expect_response("**/api/tools/crop_resize"):
                page.click("#btn-run-resize")
            expect(loc("#cr-result-box")).to_contain_text("A4")
            # Jump to page 1 -> 210 x 297 mm; page 2 -> 297 x 210 mm.
            loc("#bookmark-list .bookmark-item").first.click()
            expect(loc("#status-size")).to_have_text("210 × 297 mm")
            loc("#bookmark-list .bookmark-item").nth(1).click()
            expect(loc("#status-size")).to_have_text("297 × 210 mm")

            # 3. Switch to Crop mode, apply 10 mm preset to all pages, check shrunk dimensions & Undo.
            page.click('input[name="cr-mode"][value="crop"]')
            expect(loc("#cr-crop-panel")).to_be_visible()
            page.click('[data-crop-preset="10"]')
            with page.expect_response("**/api/tools/crop_resize"):
                page.click("#btn-run-crop")
            loc("#bookmark-list .bookmark-item").first.click()
            expect(loc("#status-size")).to_have_text("190 × 277 mm")

            # Inline restore button inside the Crop & Resize drawer reverts crop cleanly back to A4
            # and hides the stale result box.
            expect(loc("#btn-cr-undo")).to_be_enabled()
            with page.expect_response("**/api/doc/undo"):
                page.click("#btn-cr-undo")
            expect(loc("#cr-result-box")).to_be_hidden()
            loc("#bookmark-list .bookmark-item").first.click()
            expect(loc("#status-size")).to_have_text("210 × 297 mm")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_side_by_side_compare_pdf_browser_workflow(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    # Use full A4 pages (595 x 842) in a 720px-tall viewport so any flexbox vertical
    # shrinkage of .compare-canvas-wrap would immediately break alignment and scrolling.
    old_pdf = tmp_path / "報價單_v1.pdf"
    c1 = Canvas(str(old_pdf), pagesize=(595, 842))
    c1.drawString(50, 760, "Header Keep Line")
    c1.drawString(50, 110, "Footer Amount: 1000")
    c1.save()

    new_pdf = tmp_path / "報價單_v2.pdf"
    c2 = Canvas(str(new_pdf), pagesize=(595, 842))
    c2.drawString(50, 760, "Header Keep Line")
    c2.drawString(50, 110, "Footer Amount: 2500")
    c2.showPage()
    c2.drawString(50, 740, "Extra Terms Page")
    c2.save()

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(old_pdf)
    server.app_state.open_in_new_tab(new_pdf)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            # Launch Compare via File -> 比對兩份 PDF…
            page.click("#file-button")
            page.click("#file-compare")
            expect(loc("#drawer-compare")).to_be_visible()
            # Nothing is chosen in advance, however many documents are open. They are offered in the list.
            for side in ("old", "new"):
                expect(loc(f"#cmp-{side}-source")).to_have_value("file")
                expect(loc(f"#cmp-{side}-file-name")).to_have_text("拖入檔案、上方分頁或頁面，也可以按「瀏覽」")
            page.click("#btn-run-compare")
            expect(loc(".toast", has_text="請先選擇「舊版 PDF」")).to_be_visible()
            for side, name in (("old", "報價單_v1.pdf"), ("new", "報價單_v2.pdf")):
                loc(f"#cmp-{side}-source").select_option(label=f"分頁：{name}（{1 if side == 'old' else 2} 頁）")
                expect(loc(f"#cmp-{side}-file-name")).to_have_text(name)
            # What was chosen stays while another tool is used.
            for tool in ("compress", "compare"):
                loc(f'#tool-rail-list [data-open-drawer="{tool}"]').evaluate("e => e.click()")
                expect(loc(f"#drawer-{tool}")).to_be_visible()
            expect(loc("#cmp-old-file-name")).to_have_text("報價單_v1.pdf")
            expect(loc("#cmp-new-file-name")).to_have_text("報價單_v2.pdf")

            with page.expect_response("**/api/compare/run"):
                page.click("#btn-run-compare")
            expect(loc("#stage-compare")).to_be_visible()
            expect(loc("#cmp-summary-card")).to_be_visible()
            expect(loc("#cmp-diff-list .cmp-diff-item")).to_have_count(2)
            expect(loc("#cmp-scroll-old .compare-page-slot")).to_have_count(2)
            expect(loc("#cmp-scroll-new .compare-page-slot")).to_have_count(2)
            expect(loc('#cmp-scroll-old .compare-page-slot[data-page-index="0"] .diff-box')).to_have_count(1)
            expect(loc('#cmp-scroll-new .compare-page-slot[data-page-index="0"] .diff-box')).to_have_count(1)

            # Wait for page 1 image to finish loading and verify overlay & diff-box alignment.
            page.wait_for_function(
                """() => {
                    const img = document.querySelector('#cmp-scroll-old .compare-page-slot[data-page-index="0"] img');
                    return !!(img && img.complete && img.naturalWidth > 0);
                }"""
            )
            geom = page.evaluate(
                """() => {
                    const slot = document.querySelector('#cmp-scroll-old .compare-page-slot[data-page-index="0"]');
                    const wrap = slot.querySelector('.compare-canvas-wrap').getBoundingClientRect();
                    const img = slot.querySelector('img').getBoundingClientRect();
                    const ov = slot.querySelector('.compare-overlay').getBoundingClientRect();
                    const box = slot.querySelector('.diff-box').getBoundingClientRect();
                    return {
                        wrapH: wrap.height,
                        imgH: img.height,
                        ovH: ov.height,
                        ovTopDiff: Math.abs(ov.top - img.top),
                        boxRelY: (box.top - img.top) / img.height,
                    };
                }"""
            )
            assert geom["wrapH"] > 560, f"Compare page wrap was squashed: {geom}"
            assert abs(geom["wrapH"] - geom["imgH"]) <= 2.0, geom
            assert abs(geom["ovH"] - geom["imgH"]) <= 2.0, geom
            assert geom["ovTopDiff"] <= 1.5, geom
            # ReportLab y=110 on height=842 is ~86% down from top; verify zero vertical drift.
            assert 0.80 <= geom["boxRelY"] <= 0.90, f"Diff box vertically misaligned: {geom}"

            # Real mouse wheel over left compare pane scrolls vertically to page 2 and syncs right pane.
            scroll_box = loc("#cmp-scroll-old").bounding_box()
            assert scroll_box is not None
            page.mouse.move(scroll_box["x"] + scroll_box["width"] / 2, scroll_box["y"] + scroll_box["height"] / 2)
            page.mouse.wheel(0, 1200)
            expect(loc("#cmp-page-indicator")).to_have_text("第 2 / 2 頁")
            scroll_tops = page.evaluate(
                """() => [
                    document.getElementById('cmp-scroll-old').scrollTop,
                    document.getElementById('cmp-scroll-new').scrollTop,
                ]"""
            )
            assert scroll_tops[0] > 400, scroll_tops
            assert abs(scroll_tops[0] - scroll_tops[1]) <= 4, scroll_tops
            expect(loc("#cmp-scroll-old .compare-empty-page")).to_be_visible()

            # Export HTML report succeeds cleanly.
            with page.expect_response("**/api/compare/report") as rep:
                page.click("#btn-cmp-export-report")
            assert rep.value.ok

            # One-click clear both compare files resets selections, file badges, and comparison stage.
            page.click("#btn-cmp-choose")
            loc("#cmp-old-source").select_option("file")
            loc("#cmp-new-source").select_option("file")
            loc("#input-cmp-old").set_input_files(str(old_pdf))
            loc("#input-cmp-new").set_input_files(str(new_pdf))
            expect(loc("#cmp-old-file-name")).to_have_text("報價單_v1.pdf")
            expect(loc("#cmp-new-file-name")).to_have_text("報價單_v2.pdf")

            with page.expect_response("**/api/compare/clear"):
                page.click("#btn-cmp-clear-files")
            expect(loc("#cmp-old-source")).to_have_value("file")
            expect(loc("#cmp-new-source")).to_have_value("file")
            expect(loc("#cmp-old-file-name")).to_have_text("拖入檔案、上方分頁或頁面，也可以按「瀏覽」")
            expect(loc("#cmp-new-file-name")).to_have_text("拖入檔案、上方分頁或頁面，也可以按「瀏覽」")
            expect(loc("#cmp-summary-card")).to_be_hidden()
            expect(loc("#stage-reader")).to_be_visible()
            assert server.app_state.compare_state is None
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_tools_hub_long_press_reorder_and_persistence(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 820})
            page.set_default_timeout(9000)
            url = server.start()
            page.goto(url)
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            page.click("#tab-tools")
            expect(loc("#stage-tools")).to_be_visible()
            expect(loc("#tools-hub-grid .quick-card")).to_have_count(19)
            expect(loc("#btn-reset-tools-hub")).to_be_hidden()

            first_card = loc("#tools-hub-grid .quick-card").first
            compare_card = loc('#tools-hub-grid .quick-card[data-open-drawer="compare"]')
            first_box = first_card.bounding_box()
            cmp_box = compare_card.bounding_box()
            assert first_box and cmp_box

            # Long-press (>220ms) compare card, verify floating ghost card follows cursor, drag onto first card, and release.
            page.mouse.move(cmp_box["x"] + cmp_box["width"] / 2, cmp_box["y"] + cmp_box["height"] / 2)
            page.mouse.down()
            page.wait_for_timeout(300)
            ghost = loc(".hub-drag-ghost")
            expect(ghost).to_be_visible()
            ghost_start = ghost.bounding_box()
            page.mouse.move(first_box["x"] + 16, first_box["y"] + first_box["height"] / 2, steps=8)
            ghost_moved = ghost.bounding_box()
            assert ghost_start and ghost_moved
            assert abs(ghost_moved["x"] - ghost_start["x"]) > 40 or abs(ghost_moved["y"] - ghost_start["y"]) > 40
            with page.expect_response("**/api/workspace/settings"):
                page.mouse.up()
            expect(ghost).to_have_count(0)

            # Compare card is now first, right drawer did NOT accidentally open, and reset button appears.
            expect(loc("#tools-hub-grid .quick-card").first).to_have_attribute("data-open-drawer", "compare")
            expect(loc("#drawer-compare")).to_be_hidden()
            expect(loc("#btn-reset-tools-hub")).to_be_visible()
            assert server.app_state.workspace.prefs.get("hubOrder", [])[0] == "compare"

            # Reloading the app preserves the custom Tools Hub order from workspace.json.
            page.reload()
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click("#tab-tools")
            expect(loc("#tools-hub-grid .quick-card").first).to_have_attribute("data-open-drawer", "compare")
            expect(loc("#btn-reset-tools-hub")).to_be_visible()

            # Reset restores default order and persists.
            with page.expect_response("**/api/workspace/settings"):
                page.click("#btn-reset-tools-hub")
            expect(loc("#tools-hub-grid .quick-card").first).to_have_attribute("data-open-drawer", "annotate")
            expect(loc("#btn-reset-tools-hub")).to_be_hidden()
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_window_wide_drop_on_bookmarks_and_top_edit_bar(tmp_path, monkeypatch):
    import base64
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    sample = tmp_path / "dropped-bookmarks.pdf"
    c = Canvas(str(sample), pagesize=(595, 842))
    c.bookmarkPage("ch1")
    c.addOutlineEntry("第一章", "ch1", level=0)
    c.drawString(50, 760, "Chapter One Content")
    c.save()
    pdf_b64 = base64.b64encode(sample.read_bytes()).decode("ascii")

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 760})
            page.set_default_timeout(9000)
            url = server.start()
            page.goto(url)
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            # Home shows no document, so neither the edit bar nor the page panel is there.
            expect(loc("#edit-rail")).to_be_hidden()
            expect(loc("#btn-toggle-left")).to_be_hidden()

            # Open left sidebar -> Bookmarks tab on a new blank sheet.
            page.click("#btn-home-new-blank")
            page.click("#btn-toggle-left")
            # Its tabs move until the panel is open.
            loc("#left-pane").evaluate("e => Promise.all(e.getAnimations({ subtree: true }).map((a) => a.finished.catch(() => 0)))")
            page.click('[data-left-tab="bookmarks"]')
            expect(loc("#bookmark-list")).to_be_visible()

            # Drop PDF directly onto #bookmark-list: dragover must be prevented (no Chrome launch)
            # and FoldPDF must open the PDF and display its bookmarks.
            with page.expect_response("**/api/doc/open"):
                prevented = page.evaluate(
                    """(b64) => {
                        const bin = atob(b64);
                        const bytes = new Uint8Array(bin.length);
                        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                        const file = new File([bytes], 'dropped-bookmarks.pdf', { type: 'application/pdf' });
                        const dt = new DataTransfer();
                        dt.items.add(file);
                        const target = document.getElementById('bookmark-list');
                        const over = new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt });
                        target.dispatchEvent(over);
                        const drop = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt });
                        target.dispatchEvent(drop);
                        return { overPrevented: over.defaultPrevented, dropPrevented: drop.defaultPrevented };
                    }""",
                    pdf_b64,
                )
            assert prevented["overPrevented"] and prevented["dropPrevented"], prevented
            expect(loc("#stage-reader")).to_be_visible()
            expect(loc("#bookmark-summary")).to_have_text("1")
            expect(loc("#bookmark-list .bookmark-item").first).to_contain_text("第一章")

            # Verify default left vertical edit rail geometry and zero clipped buttons.
            expect(loc("#edit-rail")).to_be_visible()
            left_geom = page.evaluate(
                """() => {
                    const rail = document.getElementById('edit-rail');
                    const r = rail.getBoundingClientRect();
                    const btns = Array.from(rail.querySelectorAll('button'));
                    return {
                        isHoriz: rail.classList.contains('edit-rail-horizontal'),
                        w: r.width,
                        h: r.height,
                        noClip: btns.every(b => b.scrollWidth <= b.clientWidth),
                    };
                }"""
            )
            assert not left_geom["isHoriz"] and left_geom["h"] > left_geom["w"] * 3 and left_geom["noClip"], left_geom

            # Long-press on #edit-rail and drag to Bottom edge -> docks horizontally at bottom & persists.
            rail_box = loc("#edit-rail").bounding_box()
            assert rail_box
            page.mouse.move(rail_box["x"] + rail_box["width"] / 2, rail_box["y"] + 80)
            page.mouse.down()
            page.wait_for_timeout(320)
            expect(loc("#edit-dock-overlay")).to_be_visible()
            page.mouse.move(640, 740, steps=8)
            expect(loc('.edit-dock-zone[data-dock="bottom"]')).to_have_class(re.compile(r"is-target"))
            with page.expect_response("**/api/workspace/settings"):
                page.mouse.up()
            expect(loc("#edit-dock-overlay")).to_be_hidden()
            assert server.app_state.workspace.prefs.get("editRailPosition") == "bottom"
            bot_geom = page.evaluate(
                """() => {
                    const rail = document.getElementById('edit-rail');
                    const ws = document.querySelector('.workspace');
                    const rr = rail.getBoundingClientRect();
                    const wr = ws.getBoundingClientRect();
                    return {
                        isBot: rail.classList.contains('edit-rail-bottom'),
                        belowWs: rr.top >= wr.bottom - 2,
                        w: rr.width,
                        h: rr.height,
                    };
                }"""
            )
            assert bot_geom["isBot"] and bot_geom["belowWs"] and bot_geom["w"] > bot_geom["h"] * 5, bot_geom

            # Drag grip handle to Right edge -> docks vertically on the right side of the document.
            grip_box = loc("#edit-rail-grip").bounding_box()
            assert grip_box
            page.mouse.move(grip_box["x"] + grip_box["width"] / 2, grip_box["y"] + grip_box["height"] / 2)
            page.mouse.down()
            page.mouse.move(1180, 380, steps=10)
            expect(loc('.edit-dock-zone[data-dock="right"]')).to_have_class(re.compile(r"is-target"))
            with page.expect_response("**/api/workspace/settings"):
                page.mouse.up()
            assert server.app_state.workspace.prefs.get("editRailPosition") == "right"
            assert loc("#edit-rail").evaluate("el => el.classList.contains('edit-rail-right')")

            # Reload confirms persisted right dock position and settings dropdown sync.
            page.reload()
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc("#edit-rail")).to_be_visible()
            assert loc("#edit-rail").evaluate("el => el.classList.contains('edit-rail-right')")
            page.click("#btn-open-settings")
            expect(loc("#select-edit-rail-pos")).to_have_value("right")

            # Verify in-document star toggle + Home recent tab reuse (no duplicate tabs).
            local_pdf = tmp_path / "starred-local.pdf"
            c2 = Canvas(str(local_pdf), pagesize=(595, 842))
            c2.drawString(50, 760, "Starred Document")
            c2.save()
            server.app_state.open_in_new_tab(local_pdf)
            page.reload()
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(2)
            expect(loc("#btn-doc-star")).to_be_enabled()
            expect(loc("#btn-doc-star")).to_have_attribute("aria-pressed", "false")
            with page.expect_response("**/api/workspace/recent"):
                page.click("#btn-doc-star")
            expect(loc("#btn-doc-star")).to_have_attribute("aria-pressed", "true")

            # Go to Home -> Starred tab shows starred-local.pdf; clicking it reuses existing tab (count stays 2).
            page.click("#tab-home")
            expect(loc("#home-pinned-count")).to_have_text("1")
            page.click('[data-home-filter="pinned"]')
            expect(loc("#recent-list .work-file")).to_have_text("starred-local.pdf")
            with page.expect_response("**/api/doc/open"):
                loc("#recent-list .work-file").click()
            expect(loc("#stage-reader")).to_be_visible()
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(2)
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("starred-local.pdf")
            # Unstar directly from the open document.
            with page.expect_response("**/api/workspace/recent"):
                page.click("#btn-doc-star")
            expect(loc("#btn-doc-star")).to_have_attribute("aria-pressed", "false")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_live_watermark_sliders_position_replace_and_undo(tmp_path, monkeypatch):
    import io
    from PIL import Image
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    source = tmp_path / "blank-wm.pdf"
    c = Canvas(str(source), pagesize=(595, 842))
    c.drawString(40, 800, "Clean Header")
    c.save()

    wm_png = tmp_path / "mark.png"
    Image.new("RGBA", (120, 120), (220, 20, 20, 255)).save(wm_png)

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            # Opening the tool never marks a document or reuses a discarded draft.
            tool = loc('#tool-rail-list [data-open-drawer="watermark"]')
            tool.click()
            expect(loc("#drawer-watermark")).to_be_visible()
            expect(loc("#wm-text")).to_have_value("")
            expect(loc(".wm-live-overlay")).to_have_count(0)
            loc("#wm-text").fill("Discard this draft")
            live_item = loc(".wm-live-overlay .wm-live-item").first
            expect(live_item).to_have_text("Discard this draft")
            page.click("#btn-drawer-back")
            tool.click()
            expect(loc("#wm-text")).to_have_value("")
            expect(loc(".wm-live-overlay")).to_have_count(0)
            loc("#wm-text").fill("Test watermark")
            expect(live_item).to_be_visible()

            # 2. Sliders update opacity readout & live CSS opacity immediately.
            loc("#wm-opacity").fill("0.85")
            expect(loc("#wm-opacity-val")).to_have_text("85%")
            expect(live_item).to_have_css("opacity", "0.85")
            loc("#wm-opacity").fill("0.2")
            expect(loc("#wm-opacity-val")).to_have_text("20%")
            expect(live_item).to_have_css("opacity", "0.2")

            # 3. 9-grid button and direct page click reposition watermark cleanly.
            page.click('#wm-pos-grid [data-wm-pos="0.82,0.84"]')
            expect(loc("#wm-pos-x-val")).to_have_text("82%")
            expect(loc("#wm-pos-y-val")).to_have_text("84%")
            overlay = loc(".wm-live-overlay").first
            ov_box = overlay.bounding_box()
            assert ov_box
            page.mouse.click(ov_box["x"] + ov_box["width"] * 0.25, ov_box["y"] + ov_box["height"] * 0.30)
            px_val = int(loc("#wm-pos-x").input_value())
            py_val = int(loc("#wm-pos-y").input_value())
            assert 20 <= px_val <= 30 and 25 <= py_val <= 35

            # 4. Switch to image watermark, apply at 90% opacity at (25%, 30%), then lower to 15% and re-apply.
            page.click('input[name="wm-type"][value="image"]')
            loc("#input-wm-image").set_input_files(str(wm_png))
            expect(loc("#wm-image-label")).to_have_text("mark.png")
            loc("#wm-img-scale").fill("0.4")
            loc("#wm-opacity").fill("0.9")
            with page.expect_response("**/api/tools/watermark"):
                page.click("#btn-run-watermark")
            expect(loc(".wm-live-overlay")).to_have_count(0)

            # Sample pixel green channel at the watermark center (25%, 30%) -> dark red means low green (~40).
            uid_high = server.app_state.session.pages[0]["uid"]
            img_high = Image.open(io.BytesIO(server.app_state.session.render_page(uid_high, 1.0))).convert("RGB")
            sx, sy = int(img_high.width * (px_val / 100.0)), int(img_high.height * (py_val / 100.0))
            g_high = img_high.getpixel((sx, sy))[1]
            assert g_high < 110, f"Expected dark red watermark at 90%, got pixel={img_high.getpixel((sx, sy))}"

            # Lower opacity slider to 15%: auto-undoes the 90% baked watermark and restores live overlay.
            with page.expect_response("**/api/doc/undo"):
                loc("#wm-opacity").fill("0.15")
            expect(loc(".wm-live-overlay .wm-live-item")).to_be_visible()
            with page.expect_response("**/api/tools/watermark"):
                page.click("#btn-run-watermark")

            uid_low = server.app_state.session.pages[0]["uid"]
            img_low = Image.open(io.BytesIO(server.app_state.session.render_page(uid_low, 1.0))).convert("RGB")
            g_low = img_low.getpixel((sx, sy))[1]
            # At 15% opacity over white, green channel should be much lighter (> 195), proving zero stacking!
            assert g_low > 195 and g_low > g_high + 100, f"Expected light 15% watermark (g_low={g_low} vs g_high={g_high})"

            # Clicking Apply again back-to-back uses server-side replace_previous=True without stacking.
            with page.expect_response("**/api/tools/watermark") as wm_res2:
                page.click("#btn-run-watermark")
            assert wm_res2.value.ok
            uid_low2 = server.app_state.session.pages[0]["uid"]
            img_low2 = Image.open(io.BytesIO(server.app_state.session.render_page(uid_low2, 1.0))).convert("RGB")
            assert abs(img_low2.getpixel((sx, sy))[1] - g_low) <= 4

            # 5. Inline undo button restores clean white background without resurrecting live overlay.
            expect(loc("#btn-wm-undo")).to_be_enabled()
            with page.expect_response("**/api/doc/undo"):
                page.click("#btn-wm-undo")
            uid_clean = server.app_state.session.pages[0]["uid"]
            img_clean = Image.open(io.BytesIO(server.app_state.session.render_page(uid_clean, 1.0))).convert("RGB")
            assert img_clean.getpixel((sx, sy))[1] >= 250
            expect(loc(".wm-live-overlay")).to_have_count(0)

            # 6. Re-apply image watermark, then click Cancel: must undo baked watermark, clear BOTH
            #    image and text inputs, reset sliders, and remain completely empty upon reopening!
            with page.expect_response("**/api/tools/watermark"):
                page.click("#btn-run-watermark")
            with page.expect_response("**/api/doc/undo"):
                page.click("#btn-wm-cancel")
            expect(loc("#drawer-watermark")).to_be_hidden()
            expect(loc(".wm-live-overlay")).to_have_count(0)
            uid_after_cancel = server.app_state.session.pages[0]["uid"]
            img_after_cancel = Image.open(io.BytesIO(server.app_state.session.render_page(uid_after_cancel, 1.0))).convert("RGB")
            assert img_after_cancel.getpixel((sx, sy))[1] >= 250

            # Reopen watermark drawer -> image, text, and live preview must ALL be cleared!
            page.click('#tool-rail-list [data-open-drawer="watermark"]')
            expect(loc("#drawer-watermark")).to_be_visible()
            expect(loc("#wm-image-label")).to_have_text("尚未選擇圖片")
            expect(loc("#wm-text")).to_have_value("")
            expect(loc("#wm-opacity-val")).to_have_text("25%")
            expect(loc(".wm-live-overlay")).to_have_count(0)
            page.click('input[name="wm-type"][value="text"]')
            expect(loc("#wm-text")).to_have_value("")
            expect(loc(".wm-live-overlay")).to_have_count(0)

            # 7. Stacking Text + Image watermark: apply text first, switch to image and apply -> BOTH coexist!
            loc("#wm-text").fill("機密共存")
            with page.expect_response("**/api/tools/watermark"):
                page.click("#btn-run-watermark")
            page.click('input[name="wm-type"][value="image"]')
            loc("#input-wm-image").set_input_files(str(wm_png))
            loc("#wm-opacity").fill("0.85")
            page.click('#wm-pos-grid [data-wm-pos="0.18,0.16"]')
            with page.expect_response("**/api/tools/watermark"):
                page.click("#btn-run-watermark")
            stacked_pdf = tmp_path / "stacked_wm.pdf"
            server.app_state.session.export_assembled_pdf(stacked_pdf, mark_clean=False)
            import pypdf
            stacked_text = pypdf.PdfReader(str(stacked_pdf)).pages[0].extract_text() or ""
            assert "機密共存" in stacked_text
            uid_stacked = server.app_state.session.pages[0]["uid"]
            img_stacked = Image.open(io.BytesIO(server.app_state.session.render_page(uid_stacked, 1.0))).convert("RGB")
            assert img_stacked.getpixel((int(img_stacked.width * 0.18), int(img_stacked.height * 0.16)))[1] < 120

            # Adjust text again after adding the logo. The first pair should
            # be replaced, without an old label or a second copy of the logo.
            expect(loc("#wm-combine")).to_be_checked()
            page.click('input[name="wm-type"][value="text"]')
            expect(loc("#wm-opacity-val")).to_have_text("25%")
            with page.expect_response("**/api/doc/undo"):
                loc("#wm-text").fill("第二版")
            expect(loc(".wm-live-item")).to_have_count(2)
            with page.expect_response("**/api/tools/watermark"):
                page.click("#btn-run-watermark")
            server.app_state.session.export_assembled_pdf(stacked_pdf, mark_clean=False)
            result = pypdf.PdfReader(str(stacked_pdf)).pages[0]
            assert "機密共存" not in result.extract_text()
            assert result.extract_text().count("第二版") == 1
            assert len(result.images) == 1
            with page.expect_response("**/api/doc/undo"):
                page.click("#btn-wm-cancel")
            expect(loc("#drawer-watermark")).to_be_hidden()

            # Also support preparing both layers before the very first Apply.
            page.click('#tool-rail-list [data-open-drawer="watermark"]')
            expect(loc("#wm-combine")).not_to_be_checked()
            loc("#wm-text").fill("同時套用")
            loc("#wm-opacity").fill("0.35")
            loc("#wm-combine").check()
            loc("#input-wm-image").set_input_files(str(wm_png))
            expect(loc("#wm-image-label")).to_have_text("mark.png")
            loc("#wm-opacity").fill("0.8")
            page.click('#wm-pos-grid [data-wm-pos="0.82,0.16"]')
            expect(loc('[data-layer="image"] .wm-live-item')).to_have_css("opacity", "0.8")
            page.click('input[name="wm-type"][value="text"]')
            expect(loc("#wm-opacity")).to_have_value("0.35")
            expect(loc("#wm-pos-x-val")).to_have_text("50%")
            page.click('#wm-pos-grid [data-wm-pos="0.18,0.84"]')
            expect(loc('[data-layer="text"] .wm-live-item')).to_have_text("同時套用")
            with page.expect_response("**/api/tools/watermark") as combined:
                page.click("#btn-run-watermark")
            assert combined.value.ok
            server.app_state.session.export_assembled_pdf(stacked_pdf, mark_clean=False)
            result = pypdf.PdfReader(str(stacked_pdf)).pages[0]
            assert result.extract_text().count("同時套用") == 1
            assert len(result.images) == 1
            uid = server.app_state.session.pages[0]["uid"]
            rendered = Image.open(io.BytesIO(server.app_state.session.render_page(uid, 1.0))).convert("RGB")
            assert rendered.getpixel((int(rendered.width * 0.82), int(rendered.height * 0.16)))[1] < 110
            assert rendered.getpixel((int(rendered.width * 0.18), int(rendered.height * 0.16)))[1] >= 250

            # Leaving and reopening starts a new draft, never auto-undo the applied pair.
            revision = server.app_state.session.revision
            page.click("#btn-drawer-back")
            tool.click()
            expect(loc("#wm-text")).to_have_value("")
            expect(loc("#wm-image-label")).to_have_text("尚未選擇圖片")
            expect(loc("#wm-combine")).not_to_be_checked()
            expect(loc("#btn-wm-undo")).to_be_disabled()
            expect(loc(".wm-live-overlay")).to_have_count(0)
            page.click('input[name="wm-type"][value="image"]')
            loc("#input-wm-image").set_input_files(str(wm_png))
            expect(loc(".wm-live-item img")).to_have_count(1)
            expect(loc('[data-layer="text"]')).to_have_count(0)
            page.click("#btn-wm-cancel")
            expect(loc("#drawer-watermark")).to_be_hidden()
            assert server.app_state.session.revision == revision
            server.app_state.session.export_assembled_pdf(stacked_pdf, mark_clean=False)
            result = pypdf.PdfReader(str(stacked_pdf)).pages[0]
            assert result.extract_text().count("同時套用") == 1
            assert len(result.images) == 1

            # Keep the drawer open while switching documents.
            page.click("#btn-new-tab")
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(2)
            tool.click()
            loc("#wm-text").fill("Only on this tab")
            expect(live_item).to_have_text("Only on this tab")
            loc("#doc-tabs-strip .doc-tab").filter(has_text=source.name).click()
            expect(loc("#wm-text")).to_have_value("")
            expect(loc(".wm-live-overlay")).to_have_count(0)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_drag_draw_inline_textbox_and_mixed_selection_alignment(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    font_name = "MixedSelSerifTC"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, "foldpdf/assets/fonts/NotoSerifTC-Regular.ttf"))

    source = tmp_path / "textbox-and-mixed-selection.pdf"
    c = Canvas(str(source), pagesize=(595, 842))
    c.setFont(font_name, 13)
    c.drawString(72, 740, "從 Excel 匯入，找出缺少項目")
    c.save()

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            # 1. Mixed CJK + Serif Latin reader text renders per-segment .rseg runs whose
            #    visual bounds match exact PDF glyph edges (no mid-character drift on 匯).
            line = loc(".reader-text span.reader-line").first
            expect(line).to_be_visible()
            expect(line).to_have_text("從 Excel 匯入，找出缺少項目")
            segs = line.locator(".rseg")
            assert segs.count() >= 3
            seg_boxes = segs.evaluate_all(
                "els => els.map(el => ({ text: el.textContent, x: el.getBoundingClientRect().left, r: el.getBoundingClientRect().right }))"
            )
            # Segments must be monotonically non-overlapping from left to right.
            for prev, nxt in zip(seg_boxes, seg_boxes[1:]):
                assert nxt["x"] >= prev["r"] - 3.0, f"Overlapping reader segments: {seg_boxes}"

            # Select from start through the first char of the third segment ('匯') and verify selected string.
            selected = page.evaluate("""() => {
                const segs = Array.from(document.querySelectorAll('.reader-text .rseg'));
                const targetSeg = segs.find(el => el.textContent.includes('匯'));
                const r = document.createRange();
                r.setStart(segs[0].firstChild, 0);
                r.setEnd(targetSeg.firstChild, targetSeg.textContent.indexOf('匯') + 1);
                const sel = window.getSelection();
                sel.removeAllRanges();
                sel.addRange(r);
                return sel.toString();
            }""")
            assert selected == "從 Excel 匯"

            # 2. Clicking the Text Box tool does NOT open #word-format-bar until a box is drawn;
            #    instead #editor-floating-bar displays the drag-to-draw instruction.
            page.click('#edit-rail [data-canvas-tool="textbox"]')
            expect(loc("#word-format-bar")).to_be_hidden()
            expect(loc("#editor-floating-bar")).to_be_visible()
            expect(loc("#editor-mode-hint")).to_contain_text("拖曳拉出文字框")

            # 3. Dragging out a rectangle on the page creates the textbox at that region,
            #    focuses the inline textarea directly on the page, and reveals #word-format-bar.
            layer = loc(".page-overlay-layer").first
            box = layer.bounding_box()
            assert box
            x0, y0 = box["x"] + box["width"] * 0.16, box["y"] + 160
            x1, y1 = box["x"] + box["width"] * 0.56, box["y"] + 270
            page.mouse.move(x0, y0)
            page.mouse.down()
            page.mouse.move(x1, y1, steps=6)
            page.mouse.up()

            ta = loc(".overlay-draft-item.kind-textbox .inline-textbox-input")
            expect(ta).to_be_visible()
            expect(ta).to_be_focused()
            expect(loc("#word-format-bar")).to_be_visible()
            expect(loc("#editor-floating-bar")).to_be_hidden()

            # 4. Typing and toggling Bold / color updates the inline textarea LIVE without closing it.
            ta.type("審核通過")
            page.click("#btn-fmt-bold")
            expect(ta).to_be_visible()
            expect(ta).to_be_focused()
            assert ta.evaluate("el => getComputedStyle(el).fontWeight") in ("700", "bold")
            loc("#fmt-fg-color").fill("#b91c1c")
            loc("#fmt-fg-color").dispatch_event("input")
            assert ta.evaluate("el => el.style.color") in ("rgb(185, 28, 28)", "#b91c1c")

            # 5. Clicking empty page space commits & deselects without spawning a 2nd textbox,
            #    hides #word-format-bar, and restores the floating drag hint.
            page.mouse.click(box["x"] + box["width"] * 0.78, box["y"] + 240)
            expect(ta).to_have_count(0)
            expect(loc(".overlay-draft-item.kind-textbox")).to_have_count(1)
            expect(loc(".overlay-draft-item.kind-textbox .textbox-content")).to_have_text("審核通過")
            expect(loc("#word-format-bar")).to_be_hidden()
            expect(loc("#editor-floating-bar")).to_be_visible()

            # 6. Double-clicking the existing textbox re-opens inline editing right inside the box
            #    (never the popup modal), and Ctrl+Enter commits.
            loc(".overlay-draft-item.kind-textbox").first.dblclick()
            expect(loc("#text-edit-modal")).to_be_hidden()
            expect(ta).to_be_visible()
            expect(loc("#word-format-bar")).to_be_visible()
            ta.type(" 2026")
            ta.press("Control+Enter")
            expect(ta).to_have_count(0)
            expect(loc(".overlay-draft-item.kind-textbox .textbox-content")).to_have_text("審核通過 2026")

            # 7. Clicking empty page space deselects without spawning a box; dragging a second box
            #    and pressing Escape removes the empty draft cleanly.
            page.mouse.click(box["x"] + box["width"] * 0.78, box["y"] + 260)
            expect(loc(".overlay-draft-item.kind-textbox")).to_have_count(1)
            expect(loc("#word-format-bar")).to_be_hidden()
            page.mouse.move(box["x"] + box["width"] * 0.16, box["y"] + 360)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 0.46, box["y"] + 450, steps=5)
            page.mouse.up()
            expect(ta).to_be_visible()
            ta.press("Escape")
            expect(ta).to_have_count(0)
            expect(loc(".overlay-draft-item.kind-textbox")).to_have_count(1)

            # 8. Saving embeds the committed textbox into the saved PDF.
            with page.expect_download() as download:
                page.get_by_role("button", name="儲存 PDF (Ctrl+S)").click()
            exported = tmp_path / "saved-textbox.pdf"
            download.value.save_as(exported)
            from foldpdf.editor_ops import extract_page_text_blocks
            saved_texts = " ".join(b["text"] for b in extract_page_text_blocks(exported, 0)["blocks"])
            assert "審核通過 2026" in saved_texts
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_batch_processing_center_browser_workflow(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    pdf_a = tmp_path / "合約A.pdf"
    c1 = Canvas(str(pdf_a), pagesize=(420, 560))
    c1.drawString(50, 500, "Contract A")
    c1.save()

    pdf_b = tmp_path / "報價B.pdf"
    c2 = Canvas(str(pdf_b), pagesize=(700, 440))
    c2.drawString(50, 380, "Quote B")
    c2.showPage()
    c2.drawString(50, 380, "Quote B Page 2")
    c2.save()

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            # 1. Launch Batch Processing Center directly from Home left nav (no PDF open required).
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            expect(loc("#stage-batch")).to_be_visible()
            expect(loc("#drawer-batch")).to_be_visible()
            expect(loc("#btn-batch-run")).to_be_disabled()
            # All 6 steps start unchecked and collapsed cleanly.
            expect(loc('#batch-pipeline-list input[data-batch-pipe]:checked')).to_have_count(0)
            page.click('[data-batch-toggle="watermark"]')
            expect(loc("#batch-wm-text")).to_have_value("")
            loc("#batch-wm-text").fill("Previous batch")
            page.click("#btn-batch-exit")
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            expect(loc('#batch-pipeline-list input[data-batch-pipe]:checked')).to_have_count(0)
            page.click('[data-batch-toggle="watermark"]')
            expect(loc("#batch-wm-text")).to_have_value("")
            expect(loc("#batch-wm-font-id option").first).to_be_attached()
            assert loc("#batch-wm-font-id").input_value()  # The list names the font in use

            # 2. Upload two PDFs via hidden file input and verify queue table + counters.
            with page.expect_response("**/api/batch/queue/upload"):
                loc("#input-batch-files").set_input_files([str(pdf_a), str(pdf_b)])
            expect(loc("#batch-file-tbody tr")).to_have_count(2)
            expect(loc("#batch-stage-meta")).to_contain_text("共 2 份檔案")
            expect(loc("#btn-batch-run")).to_be_enabled()
            expect(loc("#btn-batch-run")).to_contain_text("共 2 份")

            page.click('input[name="batch-wm-type"][value="both"]')
            expect(loc("#batch-wm-text")).to_be_visible()
            expect(loc("#btn-batch-pick-wm-img")).to_be_visible()
            expect(loc("#batch-wm-image-position")).to_be_visible()
            loc("#batch-wm-text").fill("Do not reuse")
            # Clearing & cancelling watermark resets its fields and collapses it cleanly.
            page.click('[data-batch-reset="watermark"]')
            expect(loc('input[data-batch-pipe="watermark"]')).not_to_be_checked()
            expect(loc('.batch-op-panel[data-batch-op="watermark"]')).to_be_hidden()
            page.click('[data-batch-toggle="watermark"]')
            expect(loc("#batch-wm-text")).to_have_value("")
            expect(loc("#btn-batch-pick-wm-img")).to_be_hidden()
            page.click('[data-batch-reset="watermark"]')

            # 3. Check Uniform Page Size (A4) -> suffix auto-updates & resize card expands.
            page.click('[data-batch-toggle="resize"]')
            expect(loc("#batch-suffix")).to_have_value("_統一尺寸")
            expect(loc('.batch-op-panel[data-batch-op="resize"]')).to_be_visible()
            expect(loc('.batch-op-panel[data-batch-op="watermark"]')).to_be_hidden()

            # 4. Run batch job -> progress card completes, both rows show 已完成 & ZIP button appears.
            with page.expect_response("**/api/batch/start"):
                page.click("#btn-batch-run")
            expect(loc("#batch-progress-card")).to_be_visible()
            expect(loc("#batch-progress-title")).to_contain_text("完成", timeout=15000)
            expect(loc("#batch-file-tbody .batch-status-pill.is-done")).to_have_count(2)
            expect(loc("#btn-batch-download-zip")).to_be_visible()

            # 5. Clear queue resets table back to empty state; exit returns cleanly to Home.
            with page.expect_response("**/api/batch/queue/clear"):
                page.click("#btn-batch-clear-queue")
            expect(loc("#batch-empty-state")).to_be_visible()
            expect(loc("#batch-progress-card")).to_be_hidden()
            page.click("#btn-batch-exit")
            expect(loc("#stage-home")).to_be_visible()
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_explorer_encrypted_startup_and_ipc(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.pdf_engine import protect_pdf

    source = tmp_path / "original.pdf"
    c = Canvas(str(source))
    c.drawString(20, 300, "FoldPDF")
    c.save()
    first, second, third = [tmp_path / f"加密 測試 {i}.pdf" for i in range(3)]
    for path in (first, second, third):
        protect_pdf(source, path, user_password="test-open")

    server = FoldPDFServer()
    app = server.app_state
    activated = []
    app.on_activate_window = lambda: activated.append(True)
    base = server.start()
    try:
        # Startup tries the file before a webview is available.
        assert app.open_external_file(str(first)) is None
        assert not app.session.pages
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.goto(base)
            expect(page.locator("#splash-overlay")).to_be_hidden()
            name = page.locator("#password-file")
            password = page.locator("#modal-password-input")
            expect(name).to_contain_text(first.name)
            password.fill("wrong")
            password.press("Enter")
            expect(password).to_be_visible()
            expect(password).to_have_value("")
            assert not app.session.pages
            password.fill("test-open")
            password.press("Enter")
            expect(page.locator("#stage-reader")).to_be_visible()
            assert app.session.doc_name == first.name
            original = app.active_tab_id

            # A second Explorer request must not overwrite the first prompt.
            for path in (second, third):
                response = page.request.post(
                    base + "api/ipc/enqueue", headers={"X-FoldPDF-Token": app.token},
                    data={"mode": "open", "paths": [str(path)]},
                )
                assert response.ok and response.json()["password_required"]
            assert len(activated) == 2
            expect(name).to_contain_text(second.name)
            password.fill("discard")
            page.click("#btn-pw-cancel")
            expect(name).to_contain_text(third.name)
            expect(password).to_have_value("")
            assert app.active_tab_id == original and len(app.tabs) == 1
            password.fill("test-open")
            with page.expect_response("**/api/doc/open") as opened:
                page.click("#btn-pw-submit")
            assert opened.value.ok
            expect(page.locator("#password-modal")).to_be_hidden()
            assert app.session.doc_name == third.name and len(app.tabs) == 2
            assert app.tabs[original].doc_name == first.name and not app.pending_unlocks
            response = page.request.post(
                base + "api/ipc/enqueue", headers={"X-FoldPDF-Token": app.token},
                data={"mode": "open", "paths": [str(first)]},
            )
            assert response.ok and response.json()["document"]["already_open"]
            expect(page.locator("#doc-tabs-strip .active")).to_contain_text(first.name)
            expect(page.locator("#doc-tabs-strip .doc-tab")).to_have_count(2)
            expect(page.locator("#password-modal")).to_be_hidden()
            assert app.active_tab_id == original and not app.pending_unlocks
            page.click("#doc-tabs-strip .active .tab-close")
            if page.locator("#btn-close-tab-confirm").is_visible():
                page.click("#btn-close-tab-confirm")
            expect(page.locator("#doc-tabs-strip .doc-tab")).to_have_count(1)
            response = page.request.post(
                base + "api/ipc/enqueue", headers={"X-FoldPDF-Token": app.token},
                data={"mode": "open", "paths": [str(first)]},
            )
            assert response.ok and response.json()["password_required"]
            expect(password).to_be_visible()
            expect(password).to_have_value("")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_batch_preview_controls_and_password_focus(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from PIL import Image

    docs = []
    for title, size in [("portrait", (420, 560)), ("landscape", (700, 440))]:
        doc = tmp_path / (title + ".pdf")
        c = Canvas(str(doc), pagesize=size)
        for n in range(2):
            c.drawString(30, 320, f"{title} {n}")
            c.showPage()
        c.save()
        docs.append(doc)
    mark = tmp_path / "logo.png"
    Image.new("RGB", (150, 100), "red").save(mark)
    server = FoldPDFServer()
    focus_events = []
    server.app_state.native_dialogs["password_focus"] = focus_events.append
    server.app_state.open_in_new_tab(docs[0])
    server.app_state.batch_manager.add_paths(docs)
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            page.set_default_timeout(9000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(url)
            loc = page.locator
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            sheet = loc("#batch-sheet")
            expect(sheet).to_be_visible()
            expect(loc("#batch-current")).to_have_text("portrait.pdf")
            expect(loc("#batch-layers .wm-live-item")).to_have_count(0)
            assert sheet.bounding_box()["height"] > sheet.bounding_box()["width"]
            loc(".batch-file-select").nth(1).click()
            page.click("#batch-next")
            expect(sheet).to_be_visible()
            assert sheet.bounding_box()["height"] < sheet.bounding_box()["width"]
            page.click('[data-batch-toggle="header_footer"]')
            loc("#batch-hf-start").fill("10")
            expect(loc("#batch-layers text")).to_have_text("第 11 頁 / 共 2 頁")
            page.click('[data-batch-mode="original"]')
            expect(loc("#batch-layers text")).to_have_count(0)
            page.click('[data-batch-mode="preview"]')
            expect(loc("#batch-layers text")).to_have_count(1)
            page.click("#batch-plus")
            expect(loc("#batch-fit")).to_have_text("125%")
            page.click("#batch-fit")
            loc('input[data-batch-pipe="header_footer"]').uncheck()
            page.click('[data-batch-toggle="watermark"]')
            page.click('input[name="batch-wm-type"][value="both"]')
            loc("#batch-wm-text").fill("DRAFT")
            loc("#input-batch-wm-image").set_input_files(str(mark))
            loc("#batch-wm-opacity").fill("0.9")
            loc("#batch-wm-angle").fill("0")
            expect(loc("#batch-layers .wm-live-item")).to_have_count(2)
            expect(loc("#batch-layers img")).to_be_visible()
            box = sheet.bounding_box()
            for layer, x, y in [("image", 0.7, 0.25), ("text", 0.3, 0.8)]:
                node = loc(f'#batch-layers [data-layer="{layer}"] .wm-live-item')
                node.hover()  # Wait for the next animation frame's overlay to settle.
                page.mouse.down()
                page.mouse.move(box["x"] + box["width"]*x, box["y"] + box["height"]*y, steps=4)
                page.mouse.up()
            with page.expect_request("**/api/batch/start") as start:
                page.click("#btn-batch-run")
            options = start.value.post_data_json["options"]
            assert (options["image_pos_x"], options["image_pos_y"]) == pytest.approx((0.7, 0.25), abs=0.02)
            assert (options["pos_x"], options["pos_y"]) == pytest.approx((0.3, 0.8), abs=0.02)
            page.click('[data-batch-mode="result"]')
            expect(sheet).to_be_visible()
            expect(loc("#batch-hint")).to_have_text("已輸出的檔案")
            assert loc("#batch-page-image").evaluate("""img => {
                const ctx = document.createElement('canvas').getContext('2d');
                ctx.drawImage(img, 0, 0, 200, 100);
                return ctx.getImageData(140, 25, 1, 1).data[1] < 80;
            }""")
            page.set_viewport_size({"width": 960, "height": 620})
            loc('input[data-batch-pipe="watermark"]').uncheck()
            page.click('[data-batch-toggle="protect"]')
            expect(loc("#batch-hint")).to_contain_text("原稿")
            expect(loc(".secret-input[lang=en]")).to_have_count(7)
            with page.expect_response("**/api/password-focus"):
                loc("#batch-sec-user-pw").fill("Abc123!測試")
            expect(loc("#batch-sec-user-pw")).to_have_value("Abc123!測試")
            with page.expect_response("**/api/password-focus"):
                loc("#batch-sec-user-pw").blur()
            assert focus_events == [True, False]
            assert sheet.bounding_box()["width"] > 200
            page.click("#btn-batch-exit")
            expect(loc("#stage-reader")).to_be_visible()
            assert not loc("#batch-page-image").get_attribute("src")
            assert len(server.app_state.tabs) == 1
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_batch_pipeline_short_edge_preview_and_per_item_cancel(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from PIL import Image

    portrait_doc = tmp_path / "a4_portrait.pdf"
    landscape_doc = tmp_path / "a4_landscape.pdf"
    for path, size, label in [
        (portrait_doc, (595.28, 841.89), "Portrait A4"),
        (landscape_doc, (841.89, 595.28), "Landscape A4"),
    ]:
        c = Canvas(str(path), pagesize=size)
        c.drawString(48, size[1] - 72, label)
        c.showPage()
        c.save()

    logo = tmp_path / "logo_short_edge.png"
    Image.new("RGBA", (160, 80), (0, 184, 165, 255)).save(logo)

    server = FoldPDFServer()
    server.app_state.batch_manager.add_paths([portrait_doc, landscape_doc])
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1360, "height": 860})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(url)
            loc = page.locator

            page.click('#tool-rail-list [data-open-drawer="batch"]')
            sheet = loc("#batch-sheet")
            expect(sheet).to_be_visible()
            expect(loc('#batch-pipeline-list input[data-batch-pipe]:checked')).to_have_count(0)

            # 1. Expand watermark card: default rotation angle is 0°
            page.click('[data-batch-toggle="watermark"]')
            expect(loc('input[data-batch-pipe="watermark"]')).to_be_checked()
            expect(loc("#batch-wm-angle")).to_have_value("0")
            expect(loc("#batch-wm-angle-val")).to_have_text("0°")

            # 2. Image watermark scales identically against page short edge on portrait vs landscape A4
            page.click('input[name="batch-wm-type"][value="image"]')
            loc("#input-batch-wm-image").set_input_files(str(logo))
            wm_item = loc('#batch-layers [data-layer="image"] .wm-live-item')
            expect(wm_item).to_be_visible()
            p_sheet = sheet.bounding_box()
            p_logo = wm_item.bounding_box()
            p_ratio = p_logo["width"] / min(p_sheet["width"], p_sheet["height"])

            loc(".batch-file-select").nth(1).click()
            expect(loc("#batch-current")).to_have_text("a4_landscape.pdf")
            expect(wm_item).to_be_visible()
            l_sheet = sheet.bounding_box()
            l_logo = wm_item.bounding_box()
            l_ratio = l_logo["width"] / min(l_sheet["width"], l_sheet["height"])
            assert p_ratio == pytest.approx(0.35, abs=0.02)
            assert l_ratio == pytest.approx(0.35, abs=0.02)
            assert abs(p_ratio - l_ratio) < 0.02

            # 3. Enable multi-step pipeline without overwriting earlier steps; previous cards auto-collapse with 1-line summary
            page.click('input[name="batch-wm-type"][value="text"]')
            loc("#batch-wm-text").fill("STACK-WM")
            loc('input[data-batch-pipe="resize"]').check()
            # Checking resize keeps watermark checked and auto-collapses watermark into a 1-line summary!
            expect(loc('input[data-batch-pipe="watermark"]')).to_be_checked()
            expect(loc('.batch-op-panel[data-batch-op="watermark"]')).to_be_hidden()
            expect(loc('[data-batch-summary="watermark"]')).to_contain_text("STACK-")
            expect(loc('.batch-op-panel[data-batch-op="resize"]')).to_be_visible()
            loc("#batch-rs-orient").select_option("portrait")
            expect(loc('[data-batch-summary="resize"]')).to_contain_text("A4 · 直向")

            loc('input[data-batch-pipe="header_footer"]').check()
            expect(loc('.batch-op-panel[data-batch-op="resize"]')).to_be_hidden()
            expect(loc('.batch-op-panel[data-batch-op="header_footer"]')).to_be_visible()
            loc('input[data-batch-pipe="compress"]').check()
            expect(loc('[data-batch-summary="compress"]')).to_have_text("辦公均衡")

            expect(loc("#batch-pipeline-summary")).to_contain_text("統一尺寸 → 浮水印 → 頁碼頁首尾 → 壓縮")
            expect(loc("#batch-suffix")).to_have_value("_批次處理")
            expect(loc("#batch-layers .wm-live-item")).to_have_count(1)
            expect(loc("#batch-layers text")).to_have_count(1)
            # Resized landscape doc previews as portrait A4 sheet
            resized_box = sheet.bounding_box()
            assert resized_box["height"] > resized_box["width"]

            # 4. Mutual exclusion between protect and to_images
            loc('input[data-batch-pipe="protect"]').check()
            expect(loc('input[data-batch-pipe="protect"]')).to_be_checked()
            loc('input[data-batch-pipe="to_images"]').check()
            expect(loc('input[data-batch-pipe="to_images"]')).to_be_checked()
            expect(loc('input[data-batch-pipe="protect"]')).not_to_be_checked()
            loc('input[data-batch-pipe="to_images"]').uncheck()

            # 5. Per-operation cancel & clear keeps file queue and other enabled steps intact
            page.click('[data-batch-toggle="header_footer"]')
            expect(loc('.batch-op-panel[data-batch-op="header_footer"]')).to_be_visible()
            page.click('[data-batch-reset="header_footer"]')
            expect(loc('input[data-batch-pipe="header_footer"]')).not_to_be_checked()
            expect(loc('.batch-op-panel[data-batch-op="header_footer"]')).to_be_hidden()
            expect(loc("#batch-layers text")).to_have_count(0)
            expect(loc("#batch-layers .wm-live-item")).to_have_count(1)
            expect(loc("#batch-file-tbody tr")).to_have_count(2)

            # Re-enable header_footer by clicking its collapsed row, then click quick preset
            page.click('[data-batch-toggle="header_footer"]')
            expect(loc("#batch-hf-fc")).to_have_value("")
            loc('[data-batch-hf-preset="P.{n}"]').click()
            expect(loc('input[data-batch-pipe="header_footer"]')).to_be_checked()
            expect(loc("#batch-layers text")).to_have_text("P.1")

            # 6. Run pipeline job & verify payload + result inspection
            with page.expect_request("**/api/batch/start") as start_req:
                page.click("#btn-batch-run")
            payload = start_req.value.post_data_json
            assert payload["operation"] == "pipeline"
            assert [s["operation"] for s in payload["steps"]] == ["resize", "watermark", "header_footer", "compress"]

            expect(loc("#batch-progress-title")).to_contain_text("完成", timeout=15000)
            result_btn = loc('[data-batch-mode="result"]')
            expect(result_btn).to_be_visible()
            result_btn.click()
            expect(loc("#batch-hint")).to_have_text("已輸出的檔案")
            out_box = sheet.bounding_box()
            assert out_box["height"] > out_box["width"]

            # 7. Clear-all ops button unchecks all steps while preserving the file queue
            page.click("#btn-batch-clear-ops")
            expect(loc('#batch-pipeline-list input[data-batch-pipe]:checked')).to_have_count(0)
            expect(loc("#batch-file-tbody tr")).to_have_count(2)
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_metadata_sanitizer_batch_unlock_presets_shortcuts_and_temp_stats(tmp_path):
    import pikepdf
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.pdf_engine import protect_pdf

    # Create a PDF with DocInfo + XMP metadata
    meta_pdf = tmp_path / "company_quote.pdf"
    c = Canvas(str(meta_pdf), pagesize=(595.28, 841.89))
    c.drawString(48, 760, "Company Quote Draft")
    c.showPage()
    c.save()
    with pikepdf.open(str(meta_pdf), allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Title"] = "內部報價"
        pdf.docinfo["/Author"] = "業務部王大明"
        pdf.Root["/Metadata"] = pdf.make_stream(b"<x:xmpmeta>HiddenAuthor</x:xmpmeta>")
        pdf.save(str(meta_pdf))

    # Create an encrypted PDF for Batch Unlock
    locked_pdf = tmp_path / "locked_for_batch.pdf"
    protect_pdf(meta_pdf, locked_pdf, user_password="pass99")

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(meta_pdf)
    server.app_state.batch_manager.add_paths([locked_pdf])
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1360, "height": 860})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(url)
            loc = page.locator
            expect(loc('#stage-reader img[alt="第 1 頁預覽"]')).to_be_visible()

            # 1. Ctrl+D Document Metadata Editor & One-Click PII Sanitizer
            page.keyboard.press("Control+d")
            expect(loc("#doc-info")).to_be_visible()
            expect(loc("#meta-title")).to_have_value("內部報價")
            expect(loc("#meta-author")).to_have_value("業務部王大明")
            expect(loc("#meta-xmp-badge")).to_contain_text("XMP")

            loc("#meta-title").fill("對外公開版")
            page.click("#btn-meta-save")
            expect(loc("#meta-title")).to_have_value("對外公開版")
            expect(loc("#meta-xmp-badge")).to_have_text("含文件屬性欄位")

            page.click("#btn-meta-strip")
            expect(loc("#meta-title")).to_have_value("")
            expect(loc("#meta-author")).to_have_value("")
            expect(loc("#meta-xmp-badge")).to_have_text("已清空個資與中繼資料")
            page.click('#doc-info form[method="dialog"] button')
            expect(loc("#doc-info")).to_be_hidden()

            # 2. Shift+F1 lists the shortcuts, F1 opens the offline manual, which can become a PDF tab
            page.keyboard.press("Shift+F1")
            expect(loc("#shortcuts-dialog")).to_be_visible()
            expect(loc("#shortcuts-dialog .about-shortcut-group")).to_have_count(8)
            expect(loc("#shortcuts-dialog")).to_contain_text("Ctrl+D")
            page.click("#shortcuts-close")
            page.keyboard.press("F1")
            expect(loc("#manual-dialog")).to_be_visible()
            expect(loc("#manual-dialog-frame")).to_have_attribute("src", "/manual.html")
            page.click("#btn-manual-open-pdf")
            expect(loc("#manual-dialog")).to_be_hidden()
            expect(loc(".doc-tab.active")).to_contain_text("FoldPDF-使用手冊.pdf")
            source = (Path(__file__).resolve().parent.parent / "docs" / "manual.src.html").read_text(encoding="utf-8")
            sections = len(re.findall(r'class="(?:chapter|topic)"', source))
            expect(loc("#bookmark-summary")).to_have_text(str(sections + 1))

            # 3. Advanced dialog displays 4th card (#adv-stat-temp)
            page.click("#file-button")
            page.click("#file-advanced")
            expect(loc("#advanced-dialog")).to_be_visible()
            expect(loc("#adv-stat-temp")).to_be_visible()
            expect(loc("#adv-stat-temp")).to_have_text(re.compile(r"乾淨（0 個）|\d+\s*個"))
            page.click("#adv-cancel")
            expect(loc("#advanced-dialog")).to_be_hidden()

            # 4. Batch Center: Step 1 Unlock + Saved Batch Presets (save -> clear -> apply -> delete)
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            expect(loc("#batch-message")).to_contain_text("1 解除密碼")
            page.click('[data-batch-toggle="unlock"]')
            expect(loc('input[data-batch-pipe="unlock"]')).to_be_checked()
            loc("#batch-unlock-pw").fill("pass99")
            page.click('[data-batch-toggle="watermark"]')
            loc("#batch-wm-text").fill("公司機密")

            # Save preset
            page.click("#btn-batch-preset-save-toggle")
            expect(loc("#batch-preset-save-row")).to_be_visible()
            loc("#batch-preset-name").fill("解密加浮水印")
            page.click("#btn-batch-preset-save")
            expect(loc("#batch-preset-save-row")).to_be_hidden()
            expect(loc("#btn-batch-preset-apply")).to_be_enabled()
            expect(loc("#btn-batch-preset-del")).to_be_visible()

            # Clear all ops, then re-apply saved preset (password must remain empty!)
            page.click("#btn-batch-clear-ops")
            expect(loc('#batch-pipeline-list input[data-batch-pipe]:checked')).to_have_count(0)
            page.click("#btn-batch-preset-apply")
            expect(loc('input[data-batch-pipe="unlock"]')).to_be_checked()
            expect(loc('input[data-batch-pipe="watermark"]')).to_be_checked()
            expect(loc("#batch-wm-text")).to_have_value("公司機密")
            expect(loc("#batch-unlock-pw")).to_have_value("")

            # Fill password & run unlock + watermark pipeline on encrypted PDF
            loc("#batch-unlock-pw").fill("pass99")
            page.click("#btn-batch-run")
            expect(loc("#batch-progress-title")).to_contain_text("完成", timeout=15000)

            # Inspect decrypted result in Result mode
            result_btn = loc('[data-batch-mode="result"]')
            expect(result_btn).to_be_visible()
            result_btn.click()
            expect(loc("#batch-sheet")).to_be_visible()
            expect(loc("#batch-hint")).to_have_text("已輸出的檔案")

            # Delete preset
            page.click("#btn-batch-preset-del")
            expect(loc("#btn-batch-preset-apply")).to_be_disabled()
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_dark_banner_text_edit_two_page_org_zoom_and_compare_jump(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    # Build a 6-page PDF where Page 1 has a dark teal-green gradient header with white text
    old_pdf = tmp_path / "manual_old.pdf"
    new_pdf = tmp_path / "manual_new.pdf"
    for target, variant in ((old_pdf, "OLD"), (new_pdf, "NEW")):
        c = Canvas(str(target), pagesize=(595, 842))
        for pno in range(1, 7):
            if pno == 1:
                # Multi-stop dark green-teal gradient strip (no single RGB reaches 45%)
                steps = 40
                strip_w = 595.0 / steps
                for i in range(steps):
                    t = i / max(1, steps - 1)
                    r = (11 + (0 - 11) * t) / 255.0
                    g = (34 + (105 - 34) * t) / 255.0
                    b = (57 + (95 - 57) * t) / 255.0
                    c.setFillColorRGB(r, g, b)
                    c.rect(i * strip_w, 680, strip_w + 1, 162, stroke=0, fill=1)
                c.setFillColorRGB(1, 1, 1)
                c.setFont("Helvetica-Bold", 24)
                c.drawString(52, 760, "FoldPDF Dark Banner")
                c.setFillColorRGB(0.1, 0.1, 0.1)
                c.setFont("Helvetica", 14)
                c.drawString(52, 580, f"Normal body line page 1 ({variant})")
            else:
                c.setFillColorRGB(0.1, 0.1, 0.1)
                c.setFont("Helvetica", 16)
                extra = " UPDATED" if (pno == 5 and variant == "NEW") else ""
                c.drawString(52, 740, f"Compare Page {pno}{extra}")
            c.showPage()
        c.save()

    def hex_lum(hex_str: str) -> float:
        s = hex_str.lstrip("#")
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0

    server = FoldPDFServer()
    server.app_state.open_in_new_tab(old_pdf)
    server.app_state.open_in_new_tab(new_pdf)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1380, "height": 860})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator

            # Wait for Page 1 preview image to finish decoding
            expect(loc(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
            page.wait_for_function(
                "() => { const i = document.querySelector('.reader-page-item img'); return i && i.complete && i.naturalWidth > 0; }"
            )

            # 1. Dark gradient banner text edit must sample dark background (never white-on-white!)
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            banner_block = loc(".overlay-text-block").nth(0)
            expect(banner_block).to_be_visible()
            banner_block.click()
            expect(loc(".inline-pdf-text")).to_be_focused()
            expect(loc(".inline-pdf-text")).to_have_value("FoldPDF Dark Banner")
            bg_hex = loc("#fmt-bg-color").input_value()
            fg_hex = loc("#fmt-fg-color").input_value()
            assert hex_lum(bg_hex) < 0.45, f"Expected dark bg for white text on dark gradient, got {bg_hex}"
            assert hex_lum(fg_hex) > 0.70, f"Expected light fg for white text on dark gradient, got {fg_hex}"
            inline_bg = loc(".inline-pdf-text").evaluate("el => getComputedStyle(el).backgroundColor")
            assert inline_bg != "rgb(255, 255, 255)", f"Inline editor should not be white-on-white: {inline_bg}"
            page.keyboard.press("Escape")

            # Normal body text on white paper should still sample white background
            body_block = loc(".overlay-text-block").nth(1)
            body_block.click()
            expect(loc(".inline-pdf-text")).to_be_focused()
            expect(loc(".inline-pdf-text")).to_have_value(re.compile(r"Normal body line"))
            assert loc("#fmt-bg-color").input_value().lower() == "#ffffff"
            page.keyboard.press("Escape")
            # Exit text edit mode back to pan/read
            page.click('#edit-rail [data-canvas-tool=""]')

            # 2. Reader Two-Page Spread reading mode & Cover-alone toggle
            expect(loc("#btn-two-page")).to_be_visible()
            expect(loc("#btn-cover-page")).to_be_hidden()
            page.click("#btn-two-page")
            expect(loc("#btn-two-page")).to_have_attribute("aria-pressed", "true")
            expect(loc("#btn-cover-page")).to_be_visible()
            expect(loc("#reader-pages-stack")).to_have_class(re.compile(r"\btwo-page\b"))

            p1 = loc(".reader-page-item").nth(0).bounding_box()
            p2 = loc(".reader-page-item").nth(1).bounding_box()
            assert abs(p1["y"] - p2["y"]) < 12 and p2["x"] > p1["x"] + 100, f"Expected side-by-side spread: {p1} vs {p2}"

            # Enable cover-alone: Page 1 stands alone, Page 2 & Page 3 sit side-by-side below
            page.click("#btn-cover-page")
            expect(loc("#btn-cover-page")).to_have_attribute("aria-pressed", "true")
            expect(loc("#reader-pages-stack")).to_have_class(re.compile(r"\bcover-alone\b"))
            p1c = loc(".reader-page-item").nth(0).bounding_box()
            p2c = loc(".reader-page-item").nth(1).bounding_box()
            p3c = loc(".reader-page-item").nth(2).bounding_box()
            assert p2c["y"] > p1c["y"] + p1c["height"] - 5
            assert abs(p2c["y"] - p3c["y"]) < 12 and p3c["x"] > p2c["x"] + 100

            # Toggle back to single-page mode
            page.click("#btn-two-page")
            expect(loc("#btn-two-page")).to_have_attribute("aria-pressed", "false")
            expect(loc("#btn-cover-page")).to_be_hidden()

            # 3. Organize Pages thumbnail zoom slider / +/- / reset
            page.click("#btn-toggle-organize")
            expect(loc("#stage-organize")).to_have_class(re.compile(r"\bactive\b"))
            expect(loc("#org-zoom-val")).to_have_text("100%")
            base_h = loc(".org-thumb").first.bounding_box()["height"]

            page.click("#org-zoom-in")
            page.click("#org-zoom-in")
            expect(loc("#org-zoom-val")).to_have_text("120%")
            loc("#org-zoom-slider").fill("160")
            loc("#org-zoom-slider").dispatch_event("input")
            expect(loc("#org-zoom-val")).to_have_text("160%")
            big_h = loc(".org-thumb").first.bounding_box()["height"]
            assert big_h > base_h * 1.4, f"Expected scaled thumbnail height > 1.4x ({base_h} -> {big_h})"
            page.wait_for_function(
                "() => document.querySelector('#organize-grid .org-thumb img')?.src.includes('scale=1')"
            )

            page.click("#org-zoom-out")
            expect(loc("#org-zoom-val")).to_have_text("150%")
            loc("#org-zoom-slider").fill("60")
            loc("#org-zoom-slider").dispatch_event("input")
            expect(loc("#org-zoom-val")).to_have_text("60%")
            expect(loc("#organize-grid")).to_have_class(re.compile(r"\bis-compact\b"))
            vbtn = loc(".org-view-btn").first.bounding_box()
            assert vbtn["width"] <= 26 and vbtn["height"] <= 26, f"Compact eye icon should stay square: {vbtn}"
            page.click("#org-zoom-val")
            expect(loc("#org-zoom-val")).to_have_text("100%")
            loc(".org-thumb").nth(1).dblclick()
            expect(loc("#stage-reader")).to_have_class(re.compile(r"\bactive\b"))

            # 4. Compare PDF page navigation scrolls both panes cleanly without errors
            page.click('#tool-rail-list [data-open-drawer="compare"]')
            expect(loc("#drawer-compare")).to_be_visible()
            compare_tabs(page)
            page.click("#btn-run-compare")
            expect(loc("#stage-compare")).to_have_class(re.compile(r"\bactive\b"), timeout=15000)
            expect(loc("#cmp-page-indicator")).to_have_text("第 1 / 6 頁")

            # Click Next Page 3 times rapidly -> Page 4 & both panes must scroll down
            for _ in range(3):
                page.click("#btn-cmp-next-page")
            expect(loc("#cmp-page-indicator")).to_have_text("第 4 / 6 頁")
            page.wait_for_function(
                "() => document.getElementById('cmp-scroll-old').scrollTop > 400 && document.getElementById('cmp-scroll-new').scrollTop > 400"
            )
            old_top_p4 = page.evaluate("() => document.getElementById('cmp-scroll-old').scrollTop")
            new_top_p4 = page.evaluate("() => document.getElementById('cmp-scroll-new').scrollTop")
            assert old_top_p4 > 400 and new_top_p4 > 400

            # Click Prev Page -> Page 3 & scrolls up
            page.click("#btn-cmp-prev-page")
            expect(loc("#cmp-page-indicator")).to_have_text("第 3 / 6 頁")
            page.wait_for_function(
                "(prevTop) => document.getElementById('cmp-scroll-old').scrollTop < prevTop - 100",
                arg=old_top_p4,
            )

            # Top toolbar next-page button also navigates Compare view cleanly
            page.click("#btn-next-page")
            expect(loc("#cmp-page-indicator")).to_have_text("第 4 / 6 頁")
            page.wait_for_function(
                "() => document.getElementById('cmp-scroll-old').scrollTop > 400"
            )

            assert not errors, f"Unexpected page errors: {errors}"
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_dual_pane_split_live_editing(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    doc_a = tmp_path / "alpha_contract.pdf"
    doc_b = tmp_path / "beta_quote.pdf"
    doc_c = tmp_path / "gamma_spec.pdf"
    doc_d = tmp_path / "delta_invoice.pdf"
    for target, label in (
        (doc_a, "Alpha Contract"),
        (doc_b, "Beta Quote"),
        (doc_c, "Gamma Spec"),
        (doc_d, "Delta Invoice"),
    ):
        c = Canvas(str(target), pagesize=(500, 680))
        for pno in range(1, 4):
            c.setFont("Helvetica-Bold", 20)
            c.drawString(48, 600, f"{label} Page {pno}")
            c.setFont("Helvetica", 14)
            c.drawString(48, 520, f"Details line for {label}")
            c.showPage()
        c.save()

    # Part A: Blank Split View directly from Home + opening PDF straight into Right pane
    blank_server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1440, "height": 880})
            page.set_default_timeout(12000)
            page.goto(blank_server.start())
            loc = page.locator
            expect(loc("#btn-home-split")).to_be_visible()
            page.click("#btn-home-split")
            expect(loc("#stage-reader")).to_have_class(re.compile(r"\bactive\b"))
            expect(loc("#reader-split-body")).to_have_class(re.compile(r"\bis-split\b"))
            expect(loc("#split-left-empty")).to_be_visible()
            expect(loc("#split-empty-state")).to_be_visible()
            expect(loc(".doc-tab-split-group.active")).to_be_visible()

            # Importing a PDF via Right pane's file input MUST load it into Right pane while Left stays empty!
            loc("#input-split-open").set_input_files(str(doc_a))
            expect(loc("#split-empty-state")).to_be_hidden()
            expect(loc("#split-left-empty")).to_be_visible()
            expect(loc(".doc-tab-split-group.active .split-half-right .doc-tab-title")).to_have_text("alpha_contract.pdf")
            expect(loc("#split-pane-host")).to_have_class(re.compile(r"\bis-split-focused\b"))
            expect(loc("#split-right-total")).to_have_text("3")

            # Close Split View via Chrome-style split popover menu
            page.click("#btn-split-view")
            expect(loc("#split-view-menu")).to_be_visible()
            page.click("#btn-split-close")
            # The document that was on the right stays on the screen.
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("alpha_contract.pdf")
            expect(loc("#stage-reader")).to_have_class(re.compile(r"\bactive\b"))
            browser.close()
    finally:
        blank_server.stop()

    # Part B: Chrome-Style Split View (paired tab pill, symmetrical aligned panes, focus-follows-click shared actionbar)
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(doc_a)
    server.app_state.open_in_new_tab(doc_c)
    server.app_state.open_in_new_tab(doc_b)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1440, "height": 880})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator

            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("beta_quote.pdf")
            expect(loc("#btn-split-view")).to_be_enabled()

            # Open Split View: paired pill [ beta_quote.pdf | alpha_contract.pdf ]
            page.click("#btn-split-view")
            _fill_right(page)
            expect(loc("#reader-split-body")).to_have_class(re.compile(r"\bis-split\b"))
            expect(loc("#split-pane-host")).to_be_visible()
            expect(loc(".doc-tab-split-group.active .split-half-left .doc-tab-title")).to_have_text("beta_quote.pdf")
            expect(loc(".doc-tab-split-group.active .split-half-right .doc-tab-title")).to_have_text("alpha_contract.pdf")

            # Symmetrical top alignment: zero secondary right header bar!
            left_box = loc("#reader-main-col").bounding_box()
            right_box = loc("#split-pane-host").bounding_box()
            assert abs(left_box["y"] - right_box["y"]) <= 1.5, f"Panes not level: {left_box} vs {right_box}"

            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
            expect(right.locator("header.tabstrip")).to_be_hidden()
            expect(right.locator(".actionbar")).to_be_hidden()
            expect(right.locator("#edit-rail")).to_be_hidden()

            # Focus-follows-click: click Right half of paired tab -> shared top actionbar controls Right PDF!
            loc(".doc-tab-split-group.active .split-half-right").click()
            expect(loc("#split-pane-host")).to_have_class(re.compile(r"\bis-split-focused\b"))
            # Each pane shows its own page position; the shared one is hidden so it is not repeated.
            expect(loc("#input-page-jump")).to_be_hidden()
            expect(loc("#split-right-total")).to_have_text("3")
            expect(loc("#input-split-right-page")).to_have_value("1")
            page.click("#btn-split-right-next")
            expect(loc("#input-split-right-page")).to_have_value("2")
            expect(loc("#input-split-left-page")).to_have_value("1")

            # Click Left pane -> shared top actionbar immediately mirrors Left PDF (still on page 1)!
            loc(".doc-tab-split-group.active .split-half-left").click()
            expect(loc("#reader-main-col")).to_have_class(re.compile(r"\bis-split-focused\b"))
            expect(loc("#input-split-left-page")).to_have_value("1")
            expect(loc("#input-split-right-page")).to_have_value("2")

            # Switch back to Right and return Right to page 1 for editing test
            loc(".doc-tab-split-group.active .split-half-right").click()
            page.click("#btn-split-right-prev")
            expect(loc("#input-split-right-page")).to_have_value("1")

            # 1. Click '改字' ONCE on shared main Left edit rail -> edit BOTH Left and Right PDFs!
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            # Text loads page by page; name page 1 so a faster page 2 cannot scroll the view away.
            loc(".reader-page-item").first.locator(".overlay-text-block").first.click()
            expect(loc("#reader-main-col")).to_have_class(re.compile(r"\bis-split-focused\b"))
            expect(loc(".inline-pdf-text")).to_be_focused()
            loc(".inline-pdf-text").fill("BETA EDITED LEFT")
            page.keyboard.press("Enter")
            expect(loc(".source-edit")).to_have_text("BETA EDITED LEFT")

            # Clicking inside Right iframe automatically focuses Right pane too!
            right.locator(".reader-page-item").first.locator(".overlay-text-block").first.click()
            expect(loc("#split-pane-host")).to_have_class(re.compile(r"\bis-split-focused\b"))
            expect(right.locator(".inline-pdf-text")).to_be_focused()
            right.locator(".inline-pdf-text").fill("ALPHA EDITED RIGHT")
            right.locator(".inline-pdf-text").press("Enter")
            expect(right.locator(".source-edit")).to_have_text("ALPHA EDITED RIGHT")
            expect(loc("#btn-undo")).to_be_enabled()

            # 2. Click '螢光筆' ONCE on shared Left edit rail -> draw highlights on BOTH panes!
            page.click('#edit-rail [data-canvas-tool="highlight"]')
            lbox = loc(".preview-canvas-wrap").first.bounding_box()
            page.mouse.move(lbox["x"] + 50, lbox["y"] + 150)
            page.mouse.down()
            page.mouse.move(lbox["x"] + 210, lbox["y"] + 185, steps=4)
            page.mouse.up()
            assert page.evaluate("() => window.FoldPDFEditor.pending().edits") == 2

            rbox = right.locator(".preview-canvas-wrap").first.bounding_box()
            page.mouse.move(rbox["x"] + 50, rbox["y"] + 150)
            page.mouse.down()
            page.mouse.move(rbox["x"] + 210, rbox["y"] + 185, steps=4)
            page.mouse.up()
            assert page.evaluate(
                "() => document.getElementById('split-pane-frame').contentWindow.FoldPDFEditor.pending().edits"
            ) == 2
            expect(loc("#split-pane-host")).to_have_class(re.compile(r"\bis-split-focused\b"))

            # 3. Save Right PDF using the ONE shared #btn-top-save while Right pane is focused!
            with page.expect_download() as dl_info:
                page.click("#btn-top-save")
            saved_blocks = extract_page_text_blocks(dl_info.value.path(), 0)["blocks"]
            saved_texts = " ".join(b["text"] for b in saved_blocks)
            assert "ALPHA EDITED RIGHT" in saved_texts, f"Expected Right edit in saved PDF: {saved_texts}"
            assert "BETA EDITED LEFT" not in saved_texts
            expect(loc(".source-edit")).to_have_text("BETA EDITED LEFT")

            # 4. Chrome-style tab switching: clicking a 3rd tab hides split canvas while KEEPING the paired pill!
            loc(".doc-tab", has_text="gamma_spec.pdf").click()
            expect(loc("#split-pane-host")).to_be_hidden()
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("gamma_spec.pdf")
            expect(loc(".doc-tab-split-group")).to_be_visible()
            # Click paired pill to jump straight back into [ beta_quote.pdf | alpha_contract.pdf ] Split View!
            loc(".doc-tab-split-group .split-half-left").click()
            expect(loc("#split-pane-host")).to_be_visible()
            expect(loc(".doc-tab-split-group.active .split-half-left .doc-tab-title")).to_have_text("beta_quote.pdf")
            expect(loc(".source-edit")).to_have_text("BETA EDITED LEFT")

            # 4b. Clicking '+' (#btn-new-tab) during Split View opens independent blank tabs AFTER the pill WITHOUT overwriting Left pane or shifting the split pill rightward!
            split_idx_before = page.evaluate(
                "() => [...document.getElementById('doc-tabs-strip').children].findIndex(el => el.classList.contains('doc-tab-split-group'))"
            )
            page.click("#btn-new-tab")
            expect(loc("#split-pane-host")).to_be_hidden()
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("未命名文件.pdf")
            expect(loc(".doc-tab-split-group .split-half-left .doc-tab-title")).to_have_text("beta_quote.pdf")
            expect(loc(".doc-tab-split-group .split-half-right .doc-tab-title")).to_have_text("alpha_contract.pdf")
            split_idx_after_1 = page.evaluate(
                "() => [...document.getElementById('doc-tabs-strip').children].findIndex(el => el.classList.contains('doc-tab-split-group'))"
            )
            assert split_idx_after_1 == split_idx_before, f"Split pill drifted: {split_idx_before} -> {split_idx_after_1}"
            page.click("#btn-new-tab")
            split_idx_after_2 = page.evaluate(
                "() => [...document.getElementById('doc-tabs-strip').children].findIndex(el => el.classList.contains('doc-tab-split-group'))"
            )
            assert split_idx_after_2 == split_idx_before, f"Split pill drifted on 2nd +: {split_idx_before} -> {split_idx_after_2}"
            # Close the two temporary blank tabs and jump right back into the intact split pair!
            loc(".doc-tab.active .tab-close").click()
            loc(".doc-tab.active .tab-close").click()
            loc(".doc-tab-split-group .split-half-left").click()
            expect(loc("#split-pane-host")).to_be_visible()
            expect(loc(".doc-tab-split-group.active .split-half-left .doc-tab-title")).to_have_text("beta_quote.pdf")
            expect(loc(".source-edit")).to_have_text("BETA EDITED LEFT")

            # 5. Import brand-new PDF via Right pane (#input-split-open): Left stays beta_quote.pdf, Right loads delta_invoice.pdf!
            loc("#input-split-open").set_input_files(str(doc_d))
            expect(loc(".doc-tab-split-group.active .split-half-left .doc-tab-title")).to_have_text("beta_quote.pdf")
            expect(loc(".doc-tab-split-group.active .split-half-right .doc-tab-title")).to_have_text("delta_invoice.pdf")

            # 6. Drag top tab 'gamma_spec.pdf' directly into Right split pane!
            gamma_tab = loc(".doc-tab", has_text="gamma_spec.pdf")
            gamma_tab.drag_to(loc("#split-pane-host"))
            expect(loc(".doc-tab-split-group.active .split-half-right .doc-tab-title")).to_have_text("gamma_spec.pdf")
            expect(loc(".doc-tab-split-group.active .split-half-left .doc-tab-title")).to_have_text("beta_quote.pdf")

            # 7. Swap Left <-> Right via Split View popover: Left's unapplied draft transfers cleanly to Right pane!
            page.click("#btn-split-view")
            expect(loc("#split-view-menu")).to_be_visible()
            page.click("#btn-split-swap")
            expect(loc(".doc-tab-split-group.active .split-half-left .doc-tab-title")).to_have_text("gamma_spec.pdf")
            expect(loc(".doc-tab-split-group.active .split-half-right .doc-tab-title")).to_have_text("beta_quote.pdf")
            expect(right.locator(".source-edit")).to_have_text("BETA EDITED LEFT")

            # 8. Unsplit via popover and switch to beta_quote.pdf -> draft STILL preserved!
            page.click("#btn-split-view")
            page.click("#btn-split-close")
            expect(loc("#split-pane-host")).to_be_hidden()
            expect(loc(".doc-tab-split-group")).to_have_count(0)
            loc(".doc-tab", has_text="beta_quote.pdf").click()
            expect(loc(".source-edit")).to_have_text("BETA EDITED LEFT")

            assert not errors, f"Unexpected page errors: {errors}"
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_panes_have_own_pages_and_close_without_unsplitting(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    docs = {}
    for name, pages in (("alpha", 3), ("gamma", 5), ("beta", 4)):
        docs[name] = tmp_path / f"{name}.pdf"
        c = Canvas(str(docs[name]), pagesize=(500, 680))
        for pno in range(1, pages + 1):
            c.setFont("Helvetica-Bold", 20)
            c.drawString(48, 600, f"{name} page {pno}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    for name in docs:
        server.app_state.open_in_new_tab(docs[name])
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1320, "height": 860})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            right = page.frame_locator("#split-pane-frame")
            left_name = loc(".doc-tab-split-group.active .split-half-left .doc-tab-title")
            right_name = loc(".doc-tab-split-group.active .split-half-right .doc-tab-title")

            def pages(left, right_side):
                expect(loc("#input-split-left-page")).to_have_value(str(left[0]))
                expect(loc("#split-left-total")).to_have_text(str(left[1]))
                expect(loc("#input-split-right-page")).to_have_value(str(right_side[0]))
                expect(loc("#split-right-total")).to_have_text(str(right_side[1]))

            # Outside split view the original toolbar page control is still the only one.
            expect(loc("#input-page-jump")).to_be_visible()
            expect(loc("#split-left-bar")).to_be_hidden()

            page.click("#btn-split-view")
            _fill_right(page)
            expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
            pages((1, 4), (1, 3))

            # Controls act on their own side even when the other pane was focused.
            page.click("#btn-split-right-next")
            pages((1, 4), (2, 3))
            page.click("#btn-split-left-next")
            pages((2, 4), (2, 3))
            loc("#input-split-right-page").fill("3")
            page.keyboard.press("Enter")
            pages((2, 4), (3, 3))
            expect(loc("#btn-split-right-next")).to_be_disabled()
            loc("#input-split-left-page").fill("4")
            page.keyboard.press("Enter")
            pages((4, 4), (3, 3))
            loc("#input-split-left-page").fill("99")
            page.keyboard.press("Enter")
            pages((4, 4), (3, 3))

            # After using the right page control, the keyboard belongs to the right document.
            page.click("#btn-split-right-prev")
            with page.expect_download() as info:
                page.keyboard.press("Control+s")
            assert info.value.suggested_filename == "alpha.pdf"

            # Right edit + pane ✕ -> cancel keeps it, "save and close" saves it, then only that side empties.
            page.click("#btn-split-right-prev")
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            right.locator(".preview-canvas-wrap").first.locator(".overlay-text-block").first.click()
            right.locator(".inline-pdf-text").fill("RIGHT SAVED")
            right.locator(".inline-pdf-text").press("Enter")
            expect(right.locator(".source-edit")).to_have_text("RIGHT SAVED")
            page.click("#btn-split-right-close")
            page.click("#btn-close-tab-cancel")
            expect(right.locator(".source-edit")).to_have_text("RIGHT SAVED")
            page.click("#btn-split-right-close")
            with page.expect_download() as info:
                page.click("#btn-close-tab-save-and-close")
            # Text overlays load per visible page, so the first editable line may be on any page.
            texts = [b["text"] for n in range(3) for b in extract_page_text_blocks(info.value.path(), n)["blocks"]]
            assert "RIGHT SAVED" in texts, texts
            expect(loc("#split-empty-state")).to_be_visible()
            expect(loc("#split-pane-frame")).to_be_hidden()
            expect(loc("#reader-split-body")).to_have_class(re.compile(r"\bis-split\b"))
            expect(loc("#btn-split-right-close")).to_be_hidden()
            expect(left_name).to_have_text("beta.pdf")
            expect(right_name).to_have_text("＋ 選擇右側…")
            expect(loc("#input-split-left-page")).to_have_value("4")
            expect(loc(".doc-tab", has_text="alpha.pdf")).to_have_count(0)
            # The remaining gamma tab must not be pulled in on its own, including after later state updates.
            page.wait_for_timeout(1000)
            page.click("#btn-rotate-right")
            page.wait_for_timeout(700)
            expect(loc("#split-empty-state")).to_be_visible()

            # Refill the vacant side from the menu, then close the left side.
            page.click("#btn-split-view")
            loc("#split-tab-select").select_option(label="gamma.pdf（5 頁）")
            expect(right_name).to_have_text("gamma.pdf")
            expect(loc("#split-right-total")).to_have_text("5")
            page.click("#btn-split-right-next")
            page.click("#btn-split-left-close")
            page.click("#btn-close-tab-confirm")
            expect(loc("#split-left-empty")).to_be_visible()
            expect(loc("#split-pane-host")).to_be_visible()
            expect(left_name).to_have_text("＋ 選擇左側…")
            expect(right_name).to_have_text("gamma.pdf")
            expect(loc("#input-split-right-page")).to_have_value("2")
            expect(loc("#split-pane-host")).to_have_class(re.compile(r"\bis-split-focused\b"))

            # A file chosen for the empty left side starts on its own first page.
            with page.expect_file_chooser() as chooser:
                page.click("#btn-split-left-open")
            chooser.value.set_files(str(docs["alpha"]))
            expect(left_name).to_have_text("alpha.pdf")
            expect(right_name).to_have_text("gamma.pdf")
            pages((1, 3), (2, 5))

            # Closing both sides still leaves an empty split, not the home page.
            for side in ("left", "right"):
                page.click(f"#btn-split-{side}-close")
                if loc("#btn-close-tab-confirm").is_visible():
                    page.click("#btn-close-tab-confirm")
            expect(loc("#split-left-empty")).to_be_visible()
            expect(loc("#split-empty-state")).to_be_visible()
            assert server.app_state.get_tabs_state() == []
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_commands_follow_the_document_in_use(tmp_path):
    """Shortcuts, File menu and dropped files must never act on the pane that is not highlighted."""
    import base64

    from playwright.sync_api import expect, sync_playwright

    docs = {}
    for name, pages in (("alpha", 3), ("gamma", 5), ("beta", 4), ("delta", 2)):
        docs[name] = tmp_path / f"{name}.pdf"
        c = Canvas(str(docs[name]), pagesize=(500, 680))
        for pno in range(1, pages + 1):
            c.drawString(48, 600, f"{name} page {pno}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    for name in ("alpha", "gamma", "beta"):
        server.app_state.open_in_new_tab(docs[name])

    def turned():
        return {s.doc_name: s.get_state()["pages"][0]["rotation"] for s in server.app_state.tabs.values() if s.doc_name}

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1320, "height": 860})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            right = page.frame_locator("#split-pane-frame")
            pill = ".doc-tab-split-group.active .split-half-"
            left_name, right_name = loc(f"{pill}left .doc-tab-title"), loc(f"{pill}right .doc-tab-title")

            def focus(side):
                # The tab pill leaves the keyboard in the main window, which is what used to misroute commands.
                loc(f"{pill}{side}").click()
                pane = "#split-pane-host" if side == "right" else "#reader-main-col"
                expect(loc(pane)).to_have_class(re.compile(r"\bis-split-focused\b"))

            def saved(action):
                with page.expect_download() as info:
                    action()
                expect(loc("#loading-overlay")).to_be_hidden()
                expect(right.locator("#loading-overlay")).to_be_hidden()
                return info.value.suggested_filename

            def from_menu(entry):
                page.click("#file-button")
                page.click(entry)

            page.click("#btn-split-view")
            _fill_right(page)
            expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")

            for side, name in (("right", "alpha.pdf"), ("left", "beta.pdf")):
                focus(side)
                assert saved(lambda: page.keyboard.press("Control+s")) == name
                focus(side)
                assert saved(lambda: from_menu("#file-save")) == name
                focus(side)
                assert saved(lambda: page.click("#btn-top-save")) == name

            # Undo/redo and page keys.
            focus("left")
            page.click("#btn-rotate-right")
            expect(loc("#btn-undo")).to_be_enabled()
            focus("right")
            page.click("#btn-rotate-right")
            expect(loc("#btn-undo")).to_be_enabled()
            assert turned() == {"alpha.pdf": 90, "gamma.pdf": 0, "beta.pdf": 90}
            page.keyboard.press("Control+z")
            expect(loc("#btn-redo")).to_be_enabled()
            assert turned() == {"alpha.pdf": 0, "gamma.pdf": 0, "beta.pdf": 90}
            focus("right")
            page.keyboard.press("PageDown")
            expect(loc("#input-split-right-page")).to_have_value("2")
            expect(loc("#input-split-left-page")).to_have_value("1")
            focus("right")
            page.keyboard.press("Control+f")
            expect(right.locator("#find-query")).to_be_focused()
            expect(loc("#find-query")).to_be_hidden()
            page.keyboard.press("Escape")

            # Export commands stay available for the right document.
            focus("right")
            page.click("#file-button")
            page.click("#file-export")
            expect(loc("#file-word")).to_be_enabled()
            expect(loc("#file-compress")).to_be_enabled()
            page.keyboard.press("Escape")
            page.keyboard.press("Escape")

            # Organize shows both documents, so the toolbar keeps following the highlighted one.
            focus("right")
            page.click("#btn-toggle-organize")
            expect(loc("#stage-organize")).to_have_class(re.compile(r"\bactive\b"))
            expect(loc("#btn-primary-cta")).to_have_text("儲存右側 PDF")
            assert saved(lambda: page.click("#btn-top-save")) == "alpha.pdf"
            loc("#stage-organize .organize-header strong").click()
            expect(loc("#btn-primary-cta")).to_have_text("儲存左側 PDF")
            page.click("#btn-undo")
            expect(loc("#btn-redo")).to_be_enabled()
            assert turned() == {"alpha.pdf": 0, "gamma.pdf": 0, "beta.pdf": 0}
            assert saved(lambda: page.click("#btn-top-save")) == "beta.pdf"
            page.click("#btn-toggle-organize")

            # A file dropped on the left stays in the split; the previous left document becomes a normal tab.
            def drop(name, target):
                page.evaluate(
                    """([data, name, sel]) => {
                        const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
                        const dt = new DataTransfer();
                        dt.items.add(new File([bytes], name, {type: "application/pdf"}));
                        const el = document.querySelector(sel);
                        for (const type of ["dragover", "drop"])
                            el.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: dt}));
                    }""",
                    [base64.b64encode(docs[name].read_bytes()).decode(), f"{name}.pdf", target],
                )

            drop("delta", "#split-drop-left")
            expect(left_name).to_have_text("delta.pdf")
            expect(right_name).to_have_text("alpha.pdf")
            expect(loc("#split-left-total")).to_have_text("2")
            expect(loc("#split-pane-host")).to_be_visible()
            expect(loc(".doc-tab:not(.split-half)", has_text="beta.pdf")).to_have_count(1)
            expect(loc("#loading-overlay")).to_be_hidden()

            # Ctrl+W closes the highlighted document, from the main window or from inside the right pane.
            # An unsaved change makes the confirmation appear and name its target.
            focus("right")
            page.click("#btn-rotate-right")
            expect(loc("#btn-undo")).to_be_enabled()
            focus("right")
            page.keyboard.press("Control+w")
            expect(loc("#close-tab-message")).to_contain_text("alpha.pdf")
            page.click("#btn-close-tab-cancel")
            right.locator(".preview-canvas-wrap").first.click()
            page.keyboard.press("Control+w")
            expect(loc("#close-tab-message")).to_contain_text("alpha.pdf")
            page.click("#btn-close-tab-confirm")
            expect(loc(".doc-tab", has_text="alpha.pdf")).to_have_count(0)
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("delta.pdf")
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_tools_share_page_row_of_the_pane_in_use(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    for name in ("alpha", "beta"):
        path = tmp_path / f"{name}.pdf"
        c = Canvas(str(path), pagesize=(500, 680))
        c.setFont("Helvetica", 20)
        c.drawString(48, 600, f"{name} text")
        c.save()
        server.app_state.open_in_new_tab(path)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1650, "height": 860})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            right = page.frame_locator("#split-pane-frame")

            # A single document keeps every format option in the row.
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            expect(loc("#btn-te-select-page")).to_be_visible()
            expect(loc("#wf-more-btn")).to_be_hidden()
            page.click('#edit-rail [data-canvas-tool=""]')

            page.click("#btn-split-view")
            _fill_right(page)
            expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
            expect(loc("#reader-main-col")).to_have_class(re.compile(r"\bpane-tools\b"))

            def tops():
                return [round(p.locator(".preview-canvas-wrap").first.bounding_box()["y"]) for p in (page, right)]

            def shown(bar, side):
                panes = {"left": page, "right": right}
                for name, pane in panes.items():
                    check = expect(pane.locator(bar))
                    check.to_be_visible() if name == side else check.to_be_hidden()

            before = tops()
            for tool, bar in (("text_edit", "#word-format-bar"), ("highlight", "#editor-floating-bar")):
                page.click(f'#edit-rail [data-canvas-tool="{tool}"]')
                for side in ("right", "left"):
                    loc(f".doc-tab-split-group.active .split-half-{side}").click()
                    shown(bar, side)
                    # Pages must not move when tools appear or the side changes, or the next click would miss.
                    assert tops() == before, (tool, side)

            # Folded options work on their own side, and the menu closes when the other side is used.
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            loc(".doc-tab-split-group.active .split-half-right").click()
            right.locator("#wf-more-btn").click()
            right.locator('[data-fmt-align="center"]').click()
            expect(right.locator('[data-fmt-align="center"]')).to_have_class(re.compile(r"\bactive\b"))
            expect(loc('[data-fmt-align="left"]')).to_have_class(re.compile(r"\bactive\b"))
            loc(".doc-tab-split-group.active .split-half-left").click()
            expect(right.locator("#wf-more")).not_to_have_class(re.compile(r"\bopen\b"))
            loc("#wf-more-btn").click()
            loc("#btn-te-select-page").click()
            expect(loc("#btn-te-clear-sel")).to_be_enabled()
            page.keyboard.press("Escape")
            expect(loc("#wf-more")).to_be_hidden()
            loc("#font-preview-trigger").click()
            expect(loc("#font-preview-menu")).to_be_visible()
            right.locator(".reader-scroll").click(position={"x": 5, "y": 300})
            expect(loc("#font-preview-menu")).to_be_hidden()

            # Unsplitting restores the full row.
            page.click("#btn-split-view")
            page.click("#btn-split-close")
            expect(loc("#reader-main-col")).not_to_have_class(re.compile(r"\bpane-tools\b"))
            expect(loc("#btn-te-select-page")).to_be_visible()
            expect(loc("#wf-more-btn")).to_be_hidden()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


def _fill_right(page):
    """Put the first open document on the empty right side and go back to the left one."""
    page.locator("#split-right-tabs button").first.click()
    page.click(".doc-tab-split-group .split-half-left .doc-tab-title")


def _open_split(pw, server, tmp_path, docs, viewport=None):
    """Open documents and enter split view. The last one is on the left, the first one on the right."""
    from playwright.sync_api import expect

    for name, pages in docs:
        path = tmp_path / f"{name}.pdf"
        c = Canvas(str(path), pagesize=(500, 680))
        for pno in range(1, pages + 1):
            c.setFont("Helvetica", 20)
            c.drawString(48, 600, f"{name} SECRET {pno}")
            if pno == 1:
                c.acroForm.textfield(name="field", x=50, y=400, width=200, height=24, value=name)
            c.showPage()
        c.save()
        server.app_state.open_in_new_tab(path)
    browser = pw.chromium.launch(channel="chrome")
    page = browser.new_page(viewport=viewport or {"width": 1650, "height": 900})
    page.set_default_timeout(12000)
    page.goto(server.start())
    page.click("#btn-split-view")
    _fill_right(page)
    right = page.frame_locator("#split-pane-frame")
    expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
    return browser, page, right


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_organize_stacks_both_documents(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 4), ("beta", 3)])
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc = page.locator
            sessions = {s.doc_name: s for s in server.app_state.tabs.values()}

            def rotations(name):
                return [p["rotation"] for p in sessions[name].get_state()["pages"]]

            page.click("#btn-toggle-organize")
            top, bottom = loc("#organize-grid .org-card"), right.locator("#organize-grid .org-card")
            expect(top).to_have_count(3)
            expect(bottom).to_have_count(4)
            expect(loc("#org-doc-name")).to_have_text("beta.pdf")
            expect(right.locator("#org-doc-name")).to_have_text("alpha.pdf")
            upper, lower = loc("#stage-organize").bounding_box(), loc("#split-pane-host").bounding_box()
            assert upper["y"] + upper["height"] <= lower["y"], (upper, lower)
            assert abs(upper["height"] - lower["height"]) < 24, (upper, lower)

            # The line between them can be dragged, stops before hiding either half, and resets on double click.
            line = loc("#split-org-divider").bounding_box()
            x, y = line["x"] + 300, line["y"] + line["height"] / 2
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x, y + 150, steps=5)
            page.mouse.up()
            taller = loc("#stage-organize").bounding_box()["height"]
            assert abs(taller - upper["height"] - 150) < 14, (upper, taller)
            line = loc("#split-org-divider").bounding_box()
            page.mouse.move(x, line["y"] + 6)
            page.mouse.down()
            page.mouse.move(x, 890, steps=5)
            page.mouse.up()
            assert loc("#split-pane-host").bounding_box()["height"] > 100
            loc("#split-org-divider").dblclick()
            assert abs(loc("#stage-organize").bounding_box()["height"] - upper["height"]) <= 1

            # Each half works on its own document.
            bottom.nth(1).click()
            right.locator("#org-rot-r").click()
            expect(loc("#btn-undo")).to_be_enabled()
            assert (rotations("alpha.pdf"), rotations("beta.pdf")) == ([0, 90, 0, 0], [0, 0, 0])
            top.nth(2).click()
            loc("#org-rot-r").click()
            expect(loc("#btn-undo")).to_be_enabled()
            assert (rotations("alpha.pdf"), rotations("beta.pdf")) == ([0, 90, 0, 0], [0, 0, 90])
            bottom.nth(3).click()
            right.locator("#org-delete").click()
            expect(bottom).to_have_count(3)
            expect(top).to_have_count(3)
            before = [p["uid"] for p in sessions["alpha.pdf"].get_state()["pages"]]
            bottom.nth(0).drag_to(bottom.nth(2))
            page.wait_for_timeout(700)
            after = [p["uid"] for p in sessions["alpha.pdf"].get_state()["pages"]]
            assert sorted(after) == sorted(before) and after != before

            # Viewing a page from either half returns both documents to reading, at that page.
            bottom.nth(2).locator(".org-view-btn").click()
            expect(loc("#split-pane-host")).to_be_visible()
            expect(loc("#reader-main-col")).to_be_visible()
            expect(loc("#input-split-right-page")).to_have_value("3")
            expect(loc("#input-split-left-page")).to_have_value("3")

            # Extracting from the lower half opens a separate tab; the source pane keeps its document.
            page.click("#btn-toggle-organize")
            bottom.nth(0).click()
            right.locator("#org-extract").click()
            expect(loc(".doc-tab.active:not(.split-half)")).to_contain_text("alpha")
            expect(loc("#page-total-label")).to_have_text("1")
            loc(".doc-tab-split-group .split-half-right").click()
            expect(loc("#split-right-total")).to_have_text("3")

            # An empty right side leaves the full height to the left document.
            expect(loc("#stage-reader")).to_have_class(re.compile(r"\bactive\b"))
            page.click("#btn-split-right-close")
            page.click("#btn-close-tab-confirm")
            expect(loc("#split-empty-state")).to_be_visible()
            page.click("#btn-toggle-organize")
            expect(loc("#stage-organize")).to_have_class(re.compile(r"\bactive\b"))
            expect(loc("#split-pane-host")).to_be_hidden()
            expect(top).to_have_count(3)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_document_tools_follow_the_pane_in_use(tmp_path):
    """Every document tool used to change the left file, whichever pane was highlighted."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 3), ("beta", 4)])
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc = page.locator
            sessions = {s.doc_name: s for s in server.app_state.tabs.values()}
            focus = lambda side: loc(f".doc-tab-split-group.active .split-half-{side}").click()

            def spot(pane):
                box = pane.locator(".preview-canvas-wrap").first.bounding_box()
                return [round(box[k]) for k in ("x", "y", "width")]

            def fill(pane, selector, text):
                pane.locator(selector).first.fill(text)

            tools = [
                ("watermark", "#btn-run-watermark", lambda p: fill(p, "#drawer-watermark input[type=text]", "WM")),
                ("header-footer", "#btn-run-hf", lambda p: fill(p, "#drawer-header-footer input[type=text]", "HF")),
                ("compress", "#btn-run-compress", None),
                ("crop-resize", "#btn-run-resize", None),
                ("forms", "#btn-apply-forms", None),
            ]
            for side, pane, name in (("right", right, "alpha.pdf"), ("left", page, "beta.pdf")):
                other = sessions["beta.pdf" if side == "right" else "alpha.pdf"]
                focus(side)
                for tool, run, prepare in tools:
                    page.click(f'#tool-rail-list [data-open-drawer="{tool}"]')
                    expect(pane.locator(f"#drawer-{tool}")).to_be_visible()
                    expect(pane.locator("#drawer-doc-name")).to_have_text(name)
                    if prepare:
                        prepare(pane)
                    mine, theirs = sessions[name].revision, other.revision
                    pane.locator(run).click()
                    for _ in range(60):
                        if sessions[name].revision != mine:
                            break
                        page.wait_for_timeout(100)
                    assert sessions[name].revision != mine, (side, tool)
                    assert other.revision == theirs, (side, tool)
                    expect(pane.locator("#loading-overlay")).to_be_hidden()
                    pane.locator("#btn-drawer-back").click()
                    expect(loc("#right-rail-view")).to_be_visible()

            # The open tool follows the pane in use, and nothing under the pointer moves.
            focus("left")
            page.click('#tool-rail-list [data-open-drawer="annotate"]')
            page.wait_for_timeout(600)
            before = spot(page), spot(right)
            focus("right")
            expect(right.locator("#drawer-annotate")).to_be_visible()
            expect(loc("#right-pane")).to_be_hidden()
            page.wait_for_timeout(400)
            after = spot(page), spot(right)
            assert all(abs(a - b) <= 1 for x, y in zip(before, after) for a, b in zip(x, y)), (before, after)

            # A stamp or picture prepared on one side can be placed on either side.
            counts = """() => [FoldPDFEditor.pending().edits,
                document.getElementById('split-pane-frame').contentWindow.FoldPDFEditor.pending().edits]"""

            def place(pane, dx, dy):
                box = pane.locator(".preview-canvas-wrap").first.bounding_box()
                page.mouse.click(box["x"] + dx, box["y"] + dy)

            right.locator("#stamp-custom-text").fill("RIGHT")
            right.locator("#btn-place-custom-stamp").click()
            place(right, 300, 300)
            assert page.evaluate(counts) == [0, 1]
            right.locator("#btn-place-custom-stamp").click()
            place(page, 300, 300)
            assert page.evaluate(counts) == [1, 1]
            expect(loc("#drawer-annotate")).to_be_visible()
            loc("#input-overlay-image").evaluate("el => { el.dataset.kind = 'image'; }")
            loc("#input-overlay-image").set_input_files("brand/AppIcon.png")
            expect(loc("#quick-sign")).to_be_visible()
            page.wait_for_function("() => FoldPDFEditor.getMode() === 'image'")
            place(right, 300, 450)
            assert page.evaluate(counts) == [1, 2]

            # The tool list and an open tool have the same width, on either side.
            focus("left")
            loc("#btn-drawer-back").click()
            page.click("#btn-right-compact")
            page.wait_for_timeout(400)
            width = loc("#right-pane").bounding_box()["width"]
            page.click('#tool-rail-list [data-open-drawer="annotate"]')
            page.wait_for_timeout(400)
            assert abs(loc("#right-pane").bounding_box()["width"] - width) <= 1
            focus("right")
            assert abs(right.locator("#right-pane").bounding_box()["width"] - width) <= 1

            # Long explanations open on request.
            hint = right.locator("#drawer-annotate .drawer-help")
            expect(hint).to_be_hidden()
            right.locator("#drawer-annotate .help-toggle").click()
            expect(hint).to_be_visible()

            # The highlight frames the page area only, not the tool panel beside it.
            focus("right")
            frame = page.evaluate("""() => {
                const host = document.getElementById('split-pane-host');
                return host.getBoundingClientRect().right - parseFloat(getComputedStyle(host, '::after').right);
            }""")
            assert frame < right.locator("#right-pane").bounding_box()["x"]

            # Tools stay armed when switching sides, and end when leaving the tool on either side.
            modes = """() => [FoldPDFEditor.getMode(),
                document.getElementById('split-pane-frame').contentWindow.FoldPDFEditor.getMode()]"""
            right.locator("#btn-place-custom-stamp").click()
            focus("left")
            assert page.evaluate(modes) == ["stamp", "stamp"]
            loc("#btn-drawer-back").click()
            assert page.evaluate(modes) == ["", ""]
            expect(loc('#edit-rail [data-canvas-tool=""]')).to_have_class(re.compile(r"\bactive\b"))
            page.wait_for_timeout(500)
            place(page, 200, 500)
            assert page.evaluate(counts) == [1, 2]
            focus("right")
            page.click('#tool-rail-list [data-open-drawer="redact"]')
            assert page.evaluate(modes) == ["redact", "redact"]
            right.locator("#btn-drawer-back").click()
            assert page.evaluate(modes) == ["", ""]

            # Merge belongs to the main window whichever pane is highlighted.
            page.click('#tool-rail-list [data-open-drawer="merge"]')
            focus("right")
            expect(loc("#drawer-merge")).to_be_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_dropped_file_replaces_untouched_blank_and_close_button_is_right_aligned(tmp_path):
    import base64

    from playwright.sync_api import expect, sync_playwright

    docs = {}
    for name, pages in (("a", 1), ("b", 3), ("c", 2), ("d", 4), ("e", 5)):
        docs[name] = tmp_path / f"{name}.pdf"
        c = Canvas(str(docs[name]), pagesize=(500, 680))
        for pno in range(1, pages + 1):
            c.drawString(48, 600, f"{name} page {pno}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(docs["a"])
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1440, "height": 880})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            titles = loc("#doc-tabs-strip .doc-tab-title")

            def drop(name, target):
                page.evaluate(
                    """([data, name, sel]) => {
                        const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
                        const dt = new DataTransfer();
                        dt.items.add(new File([bytes], name, {type: "application/pdf"}));
                        const el = document.querySelector(sel);
                        for (const type of ["dragover", "drop"])
                            el.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: dt}));
                    }""",
                    [base64.b64encode(docs[name].read_bytes()).decode(), f"{name}.pdf", target],
                )

            # ✕ sits at the right edge even when a short title leaves room.
            tab = loc(".doc-tab.active").bounding_box()
            cross = loc(".doc-tab.active .tab-close").bounding_box()
            assert tab["x"] + tab["width"] - cross["x"] - cross["width"] < 14, (tab, cross)

            page.click("#btn-new-tab")
            expect(titles).to_have_text(["a.pdf", "未命名文件.pdf"])
            drop("b", "#reader-scroll")
            expect(titles).to_have_text(["a.pdf", "b.pdf"])
            expect(loc("#page-total-label")).to_have_text("3")
            expect(loc("#btn-undo")).to_be_disabled()

            # Work that only exists on screen also protects the sheet.
            page.click("#btn-new-tab")
            expect(titles).to_have_text(["a.pdf", "b.pdf", "未命名文件.pdf"])
            page.click('#edit-rail [data-canvas-tool="rect"]')
            box = loc(".preview-canvas-wrap").first.bounding_box()
            page.mouse.move(box["x"] + 60, box["y"] + 60)
            page.mouse.down()
            page.mouse.move(box["x"] + 200, box["y"] + 160, steps=4)
            page.mouse.up()
            assert page.evaluate("() => FoldPDFEditor.pending().edits") == 1
            page.click('#edit-rail [data-canvas-tool=""]')
            drop("c", "#reader-scroll")
            expect(titles).to_have_text(["a.pdf", "b.pdf", "未命名文件.pdf", "c.pdf"])

            # Split view: a blank sheet on either side is replaced in place and the split stays.
            page.click("#btn-new-tab")
            expect(titles).to_have_count(5)
            page.click("#btn-split-view")
            page.click("#btn-split-view")
            loc("#split-tab-select").select_option(label="b.pdf（3 頁）")
            left, right = (loc(f".doc-tab-split-group .split-half-{side} .doc-tab-title") for side in ("left", "right"))
            expect(left).to_contain_text("未命名文件 (2)")
            expect(right).to_have_text("b.pdf")
            drop("d", "#split-drop-left")
            expect(left).to_have_text("d.pdf")
            expect(right).to_have_text("b.pdf")
            expect(loc("#split-left-total")).to_have_text("4")
            expect(titles).to_have_count(5)
            page.click("#btn-split-view")
            page.click("#btn-split-close")
            page.click("#btn-new-tab")
            expect(titles).to_have_count(6)
            loc(".doc-tab", has_text="d.pdf").click()
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("d.pdf")
            expect(loc("#page-total-label")).to_have_text("4")
            page.click("#btn-split-view")
            page.click("#btn-split-view")
            loc("#split-tab-select").select_option(label="未命名文件 (2).pdf（1 頁）")
            # Without waiting: the right side has not reported yet that it shows a blank sheet.
            drop("e", "#split-drop-right")
            expect(right).to_have_text("e.pdf")
            expect(left).to_have_text("d.pdf")
            expect(loc("#split-right-total")).to_have_text("5")
            expect(titles).to_have_count(6)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_pair_stays_together_when_reached_from_elsewhere(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            # Strip order: [ delta | alpha ] beta gamma
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 2), ("beta", 3), ("gamma", 1), ("delta", 4)])
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc = page.locator
            left_name = loc(".doc-tab-split-group.active .split-half-left .doc-tab-title")
            right_name = loc(".doc-tab-split-group.active .split-half-right .doc-tab-title")
            single = loc(".doc-tab.active:not(.split-half)")

            def paired(side):
                expect(left_name).to_have_text("delta.pdf")
                expect(right_name).to_have_text("alpha.pdf")
                pane = "#split-pane-host" if side == "right" else "#reader-main-col"
                expect(loc(pane)).to_have_class(re.compile(r"\bis-split-focused\b"))

            def leave():
                loc(".doc-tab:not(.split-half)", has_text="beta.pdf").click()
                expect(single).to_contain_text("beta.pdf")
                expect(loc("#split-pane-host")).to_be_hidden()

            paired("left")
            leave()

            # The list follows the tab strip and frames the pair.
            page.click("#tab-search-button")
            expect(loc("#tab-results button span")).to_have_text(["delta.pdf", "alpha.pdf", "beta.pdf", "gamma.pdf"])
            expect(loc(".tab-result-pair button")).to_have_count(2)
            expect(loc('#tab-results [aria-current="true"]')).to_contain_text("beta.pdf")
            loc(".tab-result-pair button", has_text="alpha.pdf").click()
            paired("right")
            page.click("#tab-search-button")
            expect(loc('#tab-results [aria-current="true"]')).to_contain_text("alpha.pdf")
            loc(".tab-result-pair button", has_text="delta.pdf").click()
            paired("left")

            # Searching for one half shows both, and Enter opens the one that was typed.
            leave()
            page.click("#tab-search-button")
            loc("#tab-query").fill("alpha")
            expect(loc("#tab-results button")).to_have_count(2)
            loc("#tab-query").press("Enter")
            paired("right")

            # Ctrl+Tab treats the pair as one stop.
            page.click("#btn-new-tab")
            page.click('.doc-tab.active .tab-close')
            loc(".doc-tab:not(.split-half)", has_text="gamma.pdf").click()
            expect(single).to_contain_text("gamma.pdf")
            page.keyboard.press("Control+Tab")
            paired("left")
            page.keyboard.press("Control+Tab")
            expect(single).to_contain_text("beta.pdf")
            page.keyboard.press("Control+Shift+Tab")
            paired("left")

            # Opening a file that is already half of the pair returns to the split as well.
            leave()
            page.click("#tab-home")
            loc("#recent-list").get_by_text("alpha.pdf", exact=True).click()
            paired("right")

            # Save all includes unsaved work on the right side and on other tabs, then returns to the split.
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            for pane, text in ((page, "DELTA NEW"), (right, "ALPHA NEW")):
                pane.locator(".reader-page-item").first.locator(".overlay-text-block").first.click()
                pane.locator(".inline-pdf-text").fill(text)
                pane.locator(".inline-pdf-text").press("Enter")
                expect(pane.locator(".source-edit")).to_have_text(text)
            page.click('#edit-rail [data-canvas-tool=""]')
            downloads = []
            page.on("download", downloads.append)
            page.click("#file-button")
            page.click("#file-save-all")
            expect(loc(".toast", has_text="已儲存 2 份文件")).to_be_visible()
            page.wait_for_timeout(500)
            files = {item.suggested_filename: item.path() for item in downloads}
            assert set(files) == {"alpha.pdf", "delta.pdf"}, files
            for name, text in (("alpha.pdf", "ALPHA NEW"), ("delta.pdf", "DELTA NEW")):
                blocks = extract_page_text_blocks(files[name], 0)["blocks"]
                assert text in " ".join(b["text"] for b in blocks), name
            paired("right")
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_the_tab_clicked_last_is_shown_however_late_an_answer_comes(tmp_path, monkeypatch):
    """The answer about an earlier click brought back its document, and could put it into the split"""
    from playwright.sync_api import expect, sync_playwright

    late = {}
    switch = FoldPDFAppState.switch_tab

    def answer(self, tab_id):
        result = switch(self, tab_id)
        time.sleep(late.pop(tab_id, 0))
        return result

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            # Strip order: [ delta | alpha ] beta gamma
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 2), ("beta", 3), ("gamma", 1), ("delta", 4)])
            monkeypatch.setattr(FoldPDFAppState, "switch_tab", answer)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc, app = page.locator, server.app_state
            ids = {s.doc_name.split(".")[0]: tid for tid, s in app.tabs.items()}
            tab = lambda name: loc(".doc-tab", has_text=f"{name}.pdf")
            shown = loc(".doc-tab.active:not(.split-half) .doc-tab-title")

            def split_is_whole(active):
                expect(loc(".doc-tab-split-group .doc-tab-title")).to_have_text(["delta.pdf", "alpha.pdf"])
                expect(loc(".doc-tab-split-group.active")).to_have_count(int(active))

            late[ids["beta"]] = 0.8
            tab("beta").click()
            tab("gamma").click()
            page.wait_for_timeout(1300)
            expect(shown).to_have_text("gamma.pdf")
            assert app.active_tab_id == ids["gamma"]
            split_is_whole(False)

            late[ids["beta"]] = 0.8
            tab("beta").click()
            tab("alpha").click()
            page.wait_for_timeout(1300)
            split_is_whole(True)
            expect(loc("#split-left-total")).to_have_text("4")
            assert app.active_tab_id == ids["delta"]

            # The next tab is counted from the one that was clicked.
            late[ids["beta"]] = 0.8
            tab("beta").click()
            page.keyboard.press("Control+Tab")
            page.wait_for_timeout(1300)
            expect(shown).to_have_text("gamma.pdf")
            split_is_whole(False)

            # A document is closed, and another one clicked at once
            late[ids["delta"]] = 0.5
            tab("delta").click()
            tab("gamma").locator(".tab-close").click()
            tab("beta").click()
            page.wait_for_timeout(1300)
            expect(shown).to_have_text("beta.pdf")
            split_is_whole(False)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_right_document_stays_loaded_between_tabs(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 6), ("beta", 2), ("gamma", 3)])
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc = page.locator
            ids = {s.doc_name: tid for tid, s in server.app_state.tabs.items()}
            alpha = server.app_state.tabs[ids["alpha.pdf"]]
            marked = lambda: right.locator("body").evaluate("() => window.loadedOnce === true")
            position = lambda: right.locator("#reader-scroll").evaluate("e => Math.round(e.scrollTop)")

            def leave():
                loc("#doc-tabs-strip > .doc-tab", has_text="beta.pdf").click()
                expect(loc("#split-pane-host")).to_be_hidden()

            def back():
                loc(".doc-tab-split-group .split-half-right").click()
                expect(loc("#split-pane-host")).to_be_visible()

            # Page, scroll position, unsaved edits and undo survive, because nothing is loaded again.
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            right.locator(".reader-page-item").first.locator(".overlay-text-block").first.click()
            right.locator(".inline-pdf-text").fill("KEPT")
            right.locator(".inline-pdf-text").press("Enter")
            page.click('#edit-rail [data-canvas-tool=""]')
            loc("#input-split-right-page").fill("4")
            page.keyboard.press("Enter")
            expect(loc("#input-split-right-page")).to_have_value("4")
            page.wait_for_timeout(600)
            right.locator("body").evaluate("() => { window.loadedOnce = true; }")
            place = position()
            requests = []
            page.on("request", lambda r: requests.append(r.url))
            for away in (leave, lambda: page.click("#tab-home")):
                away()
                page.wait_for_timeout(300)
                back()
                assert marked()
                expect(loc("#input-split-right-page")).to_have_value("4")
                assert abs(position() - place) <= 2
                expect(right.locator(".source-edit")).to_have_text("KEPT")
                expect(loc("#btn-undo")).to_be_enabled()
            assert not [u for u in requests if "split=1" in u]

            # Tabs opened meanwhile are not lost when the right window reports its own state.
            page.click("#btn-new-tab")
            expect(loc(".doc-tab.active .doc-tab-title")).to_contain_text("未命名")
            back()
            page.click("#btn-split-right-prev")
            expect(loc("#input-split-right-page")).to_have_value("3")
            expect(loc("#doc-tabs-strip > .doc-tab")).to_have_count(2)

            # A change made to the document in the meantime is shown, not the old pages.
            leave()
            alpha.insert_blank_page(at_index=0)
            page.click("#btn-new-tab")
            expect(loc(".doc-tab.active .doc-tab-title")).to_contain_text("未命名")
            back()
            expect(loc("#split-right-total")).to_have_text("7")
            expect(right.locator(".source-edit")).to_have_count(1)

            # Once the pair is gone, its hidden document is released.
            leave()
            assert "split=1" in loc("#split-pane-frame").get_attribute("src")
            loc(".doc-tab-split-group .split-half-left .tab-close").click()
            if loc("#btn-close-tab-confirm").is_visible():
                page.click("#btn-close-tab-confirm")
            expect(loc(".doc-tab-split-group")).to_have_count(0)
            expect(loc("#split-pane-frame")).to_have_attribute("src", "about:blank")
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_thumbnails_and_bookmarks_follow_the_pane_in_use(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 5), ("beta", 3)])
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc = page.locator
            sessions = {s.doc_name: s for s in server.app_state.tabs.values()}
            alpha, beta = sessions["alpha.pdf"], sessions["beta.pdf"]
            uids = lambda s: [p["uid"] for p in s.get_state()["pages"]]
            titles = lambda s: [b["title"] for b in s.get_state()["bookmarks"]]
            focus = lambda side: loc(f".doc-tab-split-group.active .split-half-{side}").click()
            panel = {"left": "#left-pane:not(.hosted) ", "right": "#left-pane.hosted "}

            page.click("#btn-toggle-left")
            page.wait_for_timeout(500)
            before = loc("#reader-main-col").bounding_box()
            for side, other, count in (("right", "left", 5), ("left", "right", 3)):
                focus(side)
                expect(loc(panel[side] + ".thumb-item")).to_have_count(count)
                expect(loc(panel[side])).to_be_visible()
                expect(loc(panel[other])).to_be_hidden()
                expect(loc(panel[side] + "#thumb-summary")).to_have_text(str(count))
                assert loc("#reader-main-col").bounding_box() == before

            # Clicking a page moves only that document, and scrolling marks the current thumbnail.
            focus("right")
            thumbs = loc(panel["right"] + ".thumb-item")
            expect(thumbs.first.locator("img")).to_be_visible()
            assert thumbs.first.locator("img").evaluate("async e => { await e.decode(); return e.naturalWidth > 0; }")
            thumbs.nth(3).click()
            expect(loc("#input-split-right-page")).to_have_value("4")
            expect(loc("#input-split-left-page")).to_have_value("1")
            expect(loc("#split-pane-host")).to_have_class(re.compile(r"\bis-split-focused\b"))
            page.click("#btn-split-right-prev")
            expect(thumbs.nth(2)).to_have_class(re.compile(r"\bactive\b"))

            # Reordering and the page menu change the right file; the menu opens at the pointer.
            a, b = uids(alpha), uids(beta)
            thumbs.nth(0).drag_to(thumbs.nth(1))
            expect(loc("#btn-undo")).to_be_enabled()
            assert uids(alpha)[:2] == [a[1], a[0]] and uids(beta) == b
            thumbs.nth(1).click(button="right")
            menu = loc("#pdf-context-menu")
            expect(menu).to_be_visible()
            spot, target = menu.bounding_box(), thumbs.nth(1).bounding_box()
            assert abs(spot["x"] - target["x"] - target["width"] / 2) < 20, (spot, target)
            menu.get_by_text("向右旋轉").click()
            page.wait_for_timeout(700)
            assert [p["rotation"] for p in alpha.get_state()["pages"]] == [0, 90, 0, 0, 0]
            assert not any(p["rotation"] for p in beta.get_state()["pages"])

            # Arrow keys used in the panel move the document it belongs to.
            thumbs.nth(1).click()
            expect(loc("#input-split-right-page")).to_have_value("2")
            page.keyboard.press("ArrowRight")
            expect(loc("#input-split-right-page")).to_have_value("3")
            expect(loc("#input-split-left-page")).to_have_value("1")

            # A thumbnail dropped on another tab is copied there and the source keeps its page.
            thumbs.nth(0).drag_to(loc(".doc-tab-split-group.active .split-half-left"))
            expect(loc("#split-left-total")).to_have_text("4")
            expect(loc("#input-split-left-page")).to_have_value("4")
            assert len(uids(alpha)) == 5 and len(uids(beta)) == 4
            focus("right")
            expect(thumbs).to_have_count(5)

            # Bookmarks: the chosen tab is shared, the bookmarks are not.
            loc(panel["right"] + '[data-left-tab="bookmarks"]').click()
            for title in ("one", "two"):
                loc(panel["right"] + "#btn-bm-toggle-add").click()
                loc(panel["right"] + "#bm-new-title").fill(title)
                page.keyboard.press("Enter")
                expect(loc(panel["right"] + ".bookmark-title", has_text=title)).to_be_visible()
            assert titles(alpha) == ["one", "two"] and titles(beta) == []
            rows = loc(panel["right"] + ".bookmark-item")
            start, end = rows.nth(1).bounding_box(), rows.nth(0).bounding_box()
            page.mouse.move(start["x"] + 40, start["y"] + 10)
            page.mouse.down()
            page.mouse.move(end["x"] + 40, end["y"] + 2, steps=8)
            page.mouse.up()
            page.wait_for_timeout(600)
            assert titles(alpha) == ["two", "one"]
            rows.nth(0).dblclick()
            loc(panel["right"] + ".bm-rename-input").fill("renamed")
            page.keyboard.press("Enter")
            expect(rows.nth(0)).to_contain_text("renamed")
            loc(panel["right"] + ".bm-more-btn").first.click()
            menu.get_by_text("刪除").click()
            expect(rows).to_have_count(1)
            focus("left")
            expect(loc(panel["left"] + "#bookmark-list")).to_contain_text("尚無書籤")

            # The panel is still right after another tab was shown, and goes away with the split.
            page.click("#btn-new-tab")
            expect(loc(".doc-tab.active .doc-tab-title")).to_contain_text("未命名")
            expect(loc(panel["right"])).to_be_hidden()
            loc(".doc-tab-split-group .split-half-right").click()
            expect(loc(panel["right"] + ".bookmark-item")).to_have_count(1)
            expect(loc(panel["right"])).to_be_visible()
            page.click("#btn-split-view")
            page.click("#btn-split-close")
            expect(loc("#left-pane")).to_have_count(1)
            expect(loc("#left-pane")).to_be_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_home_and_tools_pages_offer_each_command_once(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        server.app_state.workspace.preferences({"rightOpen": True})
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1320, "height": 870})
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click("#btn-home-new-blank")
            expect(loc("#stage-reader")).to_be_visible()
            expect(loc(".actionbar")).to_be_visible()

            # Home opens and finds files. Tools are only in the tool list on the right.
            page.click("#tab-home")
            expect(loc("#stage-home [data-open-drawer]")).to_have_count(0)
            for hidden in (".actionbar", "#btn-toggle-left", "#edit-rail"):
                expect(loc(hidden)).to_be_hidden()
            expect(loc("#right-pane")).to_be_visible()

            # The tools page is the list itself; the panel appears once a tool is chosen.
            page.click("#tab-tools")
            expect(loc("#right-pane")).to_be_hidden()
            expect(loc("#btn-toggle-right")).to_be_hidden()
            page.click('#tools-hub-grid [data-open-drawer="merge"]')
            expect(loc("#drawer-merge")).to_be_visible()
            page.click("#btn-drawer-back")
            expect(loc("#right-pane")).to_be_hidden()

            # Everything is back with the document.
            page.click("#doc-tabs-strip .doc-tab")
            expect(loc(".actionbar")).to_be_visible()
            expect(loc("#right-pane")).to_be_visible()
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_unsaved_dot_follows_edits_on_both_split_sides(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 2), ("beta", 2)])
            loc = page.locator
            dots = {side: loc(f".doc-tab-split-group .split-half-{side} .dirty-dot") for side in ("left", "right")}
            for side, other, scope in (("left", "right", page), ("right", "left", right)):
                loc(f".doc-tab-split-group .split-half-{side}").click()
                expect(dots[side]).to_be_hidden()
                page.click('#edit-rail [data-canvas-tool="rect"]')
                box = scope.locator(".preview-canvas-wrap").first.bounding_box()
                page.mouse.move(box["x"] + 60, box["y"] + 60)
                page.mouse.down()
                page.mouse.move(box["x"] + 160, box["y"] + 120, steps=4)
                page.mouse.up()
                page.click('#edit-rail [data-canvas-tool=""]')
                expect(dots[side]).to_be_visible()
                expect(dots[other]).to_be_hidden()
                page.keyboard.press("Control+z")
                expect(dots[side]).to_be_hidden()

            # The dot reports unsaved work, so it must not look like the mark of the current tab.
            page.keyboard.press("Control+y")
            expect(dots["right"]).to_be_visible()
            dot = dots["right"].evaluate("e => getComputedStyle(e).backgroundColor")
            mark = loc(".split-half.is-focused").evaluate("e => getComputedStyle(e, '::after').backgroundColor")
            assert dot != mark
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_zoom_shows_exact_percentage_of_the_pane_in_use(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 2), ("beta", 2)])
            loc = page.locator
            focus = lambda side: loc(f".doc-tab-split-group .split-half-{side}").click()
            select, slider = loc("#zoom-select"), loc("#zoom-slider")
            text = lambda: select.evaluate("e => e.selectedOptions[0].text")
            left_zoom, right_zoom = loc("#status-zoom"), right.locator("#status-zoom")

            focus("left")
            select.select_option("150")
            expect(left_zoom).to_have_text("150%")

            # Buttons leave the listed steps, and the list shows where they really are.
            focus("right")
            select.select_option("150")
            page.click("#btn-zoom-in")
            expect(right_zoom).to_have_text("160%")
            expect(select).to_have_value("160")
            assert text() == "160%"
            assert select.evaluate("e => [...e.options].map(o => o.text)")[-3:] == ["150%", "160%", "200%"]
            expect(left_zoom).to_have_text("150%")

            # Dragging the handle changes only the pane in use, and the control follows the focus.
            slider.fill("85")
            expect(right_zoom).to_have_text("85%")
            assert text() == "85%"
            expect(left_zoom).to_have_text("150%")
            focus("left")
            expect(select).to_have_value("150")
            expect(slider).to_have_value("150")
            focus("right")
            expect(select).to_have_value("85")
            slider.fill("220")
            expect(loc("#btn-zoom-in")).to_be_disabled()
            select.select_option("fit-width")
            assert text() == "適合頁寬"

            # Ctrl + wheel uses the same steps.
            focus("left")
            box = loc("#reader-scroll").bounding_box()
            page.mouse.move(box["x"] + 150, box["y"] + 200)
            page.keyboard.down("Control")
            page.mouse.wheel(0, 100)
            page.keyboard.up("Control")
            expect(select).to_have_value("140")

            # The full font name fits beside the page controls when there is room.
            page.set_viewport_size({"width": 1700, "height": 850})
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            font = loc("#font-preview-trigger")
            expect(font).to_be_visible()
            assert until(lambda: font.bounding_box()["width"], lambda wide: wide >= 200) >= 200
            assert font.evaluate("e => e.scrollWidth <= e.clientWidth")
            bar, pager = loc("#word-format-bar").bounding_box(), loc("#split-left-bar").bounding_box()
            assert bar["x"] + bar["width"] <= pager["x"] + 1
            page.click('#edit-rail [data-canvas-tool=""]')

            # Arrow keys on the handle change the zoom and do not turn pages.
            page.click("#btn-split-view")
            page.click("#btn-split-close")
            expect(select).to_have_value("140")
            slider.focus()
            page.keyboard.press("ArrowRight")
            expect(select).to_have_value("145")
            expect(loc("#input-page-jump")).to_have_value("1")

            # Short file names fit, so the tab strip does not scroll.
            expect(loc("#tab-scroll-left")).to_be_hidden()
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_home_split_starts_blank_and_sides_can_be_made_even(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    docs = {}
    for name, pages in (("single", 2), ("other", 3)):
        docs[name] = tmp_path / f"{name}.pdf"
        c = Canvas(str(docs[name]), pagesize=(500, 680))
        for n in range(pages):
            c.drawString(60, 600, f"{name} {n + 1}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(docs["single"])
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1440, "height": 850})
            page.set_default_timeout(9000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#stage-reader")).to_be_visible()
            single = loc(".doc-tab:not(.split-half)", has_text="single.pdf")

            # Unsaved work on the open document has to survive as well.
            page.click('#edit-rail [data-canvas-tool="rect"]')
            box = loc(".preview-canvas-wrap").first.bounding_box()
            page.mouse.move(box["x"] + 60, box["y"] + 60)
            page.mouse.down()
            page.mouse.move(box["x"] + 160, box["y"] + 120, steps=4)
            page.mouse.up()
            page.click('#edit-rail [data-canvas-tool=""]')

            # Both sides start empty and the open document keeps its own tab.
            page.click("#tab-home")
            page.click("#btn-home-split")
            expect(loc("#split-left-empty")).to_be_visible()
            expect(loc("#split-empty-state")).to_be_visible()
            expect(single).to_have_count(1)
            single.click()
            expect(loc("#page-total-label")).to_have_text("2")
            assert page.evaluate("() => FoldPDFEditor.pending().edits") == 1

            # The empty split can be filled from both sides.
            page.click("#tab-home")
            page.click("#btn-home-split")
            expect(loc("#split-left-empty")).to_be_visible()
            expect(loc("#edit-status")).to_be_hidden()
            loc("#input-split-open").set_input_files(str(docs["other"]))
            expect(loc("#split-right-total")).to_have_text("3")
            expect(loc("#split-left-empty")).to_be_visible()
            single.drag_to(loc("#split-left-empty"))
            expect(loc("#split-left-total")).to_have_text("2")
            assert page.evaluate("() => FoldPDFEditor.pending().edits") == 1

            # With a full pair in place, Home starts another split and leaves that pair as it is.
            page.click("#tab-home")
            page.click("#btn-home-split")
            expect(loc("#split-left-empty")).to_be_visible()
            expect(loc(".doc-tab-split-group")).to_have_count(2)
            loc(".doc-tab-split-group .split-half-left", has_text="single.pdf").click()
            expect(loc("#split-left-total")).to_have_text("2")
            expect(loc("#split-right-total")).to_have_text("3")

            # Every way back to equal sides.
            width = lambda sel: loc(sel).bounding_box()["width"]
            even = loc("#btn-split-even")

            def drag():
                grip = loc("#split-divider").bounding_box()
                page.mouse.move(grip["x"] + 4, grip["y"] + 60)
                page.mouse.down()
                page.mouse.move(grip["x"] - 180, grip["y"] + 60, steps=5)
                page.mouse.up()
                expect(even).to_be_visible()
                assert width("#split-pane-host") - width("#reader-main-col") > 200

            def by_menu():
                page.click("#btn-split-view")
                page.click("#btn-split-even-menu")

            expect(even).to_be_hidden()
            for reset in (even.click, by_menu, lambda: loc("#split-divider").dblclick(position={"x": 4, "y": 60})):
                drag()
                reset()
                expect(even).to_be_hidden()
                assert abs(width("#split-pane-host") - width("#reader-main-col")) <= 4
            page.click("#btn-split-view")
            expect(loc("#btn-split-even-menu")).to_be_disabled()
            page.keyboard.press("Escape")
            assert page.evaluate("() => localStorage.getItem('foldpdf.splitRatio')") == "50"
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_large_landscape_pages_fit_in_split_and_single_view(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    for name in ("slides", "poster"):
        source = tmp_path / f"{name}.pdf"
        c = Canvas(str(source), pagesize=(1920, 1080))
        for n in range(2):
            c.rect(20, 20, 1880, 1040)
            c.drawString(100, 900, f"{name} {n + 1}")
            c.showPage()
        c.save()
        server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#stage-reader")).to_be_visible()

            def fits(scope):
                area = scope.locator("#reader-scroll")
                expect(scope.locator(".preview-canvas-wrap").first).to_be_visible()
                page.wait_for_timeout(500)
                inside, sheet = area.bounding_box(), scope.locator(".preview-canvas-wrap").first.bounding_box()
                assert area.evaluate("e => e.scrollWidth <= e.clientWidth"), (inside, sheet)
                assert sheet["x"] >= inside["x"] and sheet["x"] + sheet["width"] <= inside["x"] + inside["width"]
                assert sheet["width"] / sheet["height"] == pytest.approx(1920 / 1080, rel=.01)

            page.click("#btn-split-view")
            _fill_right(page)
            right = page.frame_locator("#split-pane-frame")
            for scope in (page, right):
                fits(scope)
            for side, scope in (("left", page), ("right", right)):
                loc(f".doc-tab-split-group .split-half-{side}").click()
                page.click("#btn-fit-page")
                fits(scope)
                page.click("#btn-fit-width")
                fits(scope)
                percent = int(scope.locator("#status-zoom").inner_text().rstrip("%"))
                assert percent < 40
                expect(loc("#zoom-slider")).to_have_value(str(round(percent / 5) * 5))
                page.click("#btn-zoom-in")
                expect(scope.locator("#status-zoom")).to_have_text(f"{percent // 10 * 10 + 10}%")
                page.click("#btn-fit-width")

            loc(".doc-tab-split-group .split-half-left").click()
            page.click("#btn-split-view")
            page.click("#btn-split-close")
            page.set_viewport_size({"width": 900, "height": 700})
            fits(page)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_files_opened_from_explorer_leave_the_split_alone(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    docs = {}
    for pages, name in enumerate("abcde", start=1):
        docs[name] = tmp_path / f"{name}.pdf"
        c = Canvas(str(docs[name]), pagesize=(500, 680))
        for n in range(pages):
            c.drawString(60, 600, f"{name} {n + 1}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    app = server.app_state

    def explorer(name):
        opened = app.open_external_file(str(docs[name]))
        app.emit_event("open", {"already_open": bool(opened.get("already_open")),
                                "replaced_blank": bool(opened.get("replaced_blank"))})

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1440, "height": 850})
            page.set_default_timeout(9000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            left = loc(".doc-tab-split-group .split-half-left .doc-tab-title")
            right = loc(".doc-tab-split-group .split-half-right .doc-tab-title")
            active = loc(".doc-tab-split-group.active")

            # An empty split can be left and reached again from the tab strip without choosing a file.
            page.click("#btn-home-split")
            choosers = []
            page.on("filechooser", choosers.append)
            for away in ("#tab-home", "#tab-tools"):
                for half in (left, right):
                    expect(loc("#split-left-empty")).to_be_visible()
                    page.click(away)
                    expect(loc("#stage-reader")).to_be_hidden()
                    half.click()
                    expect(loc("#split-left-empty")).to_be_visible()
                    expect(active).to_be_visible()
            page.wait_for_timeout(300)
            assert not choosers
            with page.expect_file_chooser():
                right.click()

            # Files from Explorer get their own tabs, whether the split is on screen or not.
            single = loc(".doc-tab.active:not(.split-half) .doc-tab-title")
            for away, name, count in ((None, "a", "1"), ("#tab-home", "b", "2"), ("#tab-tools", "c", "3")):
                right.click()
                expect(active).to_be_visible()
                if away:
                    page.click(away)
                explorer(name)
                expect(single).to_have_text(f"{name}.pdf", timeout=8000)
                expect(loc("#page-total-label")).to_have_text(count)
                expect(left).to_contain_text("選擇左側")
                expect(right).to_contain_text("選擇右側")

            # The same with one side in use, and a file that is already in the split brings it back.
            left.click()
            loc("#split-left-tabs button", has_text="a.pdf").click()
            expect(left).to_have_text("a.pdf")
            explorer("d")
            expect(single).to_have_text("d.pdf", timeout=8000)
            expect(left).to_have_text("a.pdf")
            expect(right).to_contain_text("選擇右側")
            explorer("a")
            expect(active).to_be_visible(timeout=8000)
            expect(loc("#split-left-total")).to_have_text("1")
            expect(loc("#split-empty-state")).to_be_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_grayscale_tool_and_choosing_batch_files(tmp_path):
    from PIL import Image
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "color.pdf"
    c = Canvas(str(source), pagesize=(500, 680))
    c.setFillColorRGB(0.8, 0.1, 0.1)
    c.setFont("Helvetica-Bold", 40)
    c.drawString(60, 560, "Colored")
    c.rect(60, 300, 300, 200, fill=1, stroke=0)
    c.showPage()
    c.save()
    for name in ("one.png", "two.jpg"):
        Image.new("RGB", (300, 200), (30, 90, 200)).save(tmp_path / name)
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1440, "height": 880})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()

            def colored():
                image = loc(".reader-page-item img").first
                expect(image).to_have_attribute("data-loaded", "1")
                return image.evaluate("""e => {
                    const k = document.createElement("canvas"); k.width = 100; k.height = 136;
                    const x = k.getContext("2d"); x.drawImage(e, 0, 0, 100, 136);
                    const d = x.getImageData(0, 0, 100, 136).data; let top = 0;
                    for (let i = 0; i < d.length; i += 4) top = Math.max(top, Math.max(d[i], d[i+1], d[i+2]) - Math.min(d[i], d[i+1], d[i+2]));
                    return top;
                }""")

            # The open document is converted in place and can be undone.
            assert colored() > 100
            page.click('#tool-rail-list [data-open-drawer="mono"]')
            expect(loc("#mono-gray-options")).to_be_visible()
            for mode in ("gray", "bw"):
                loc(f'input[name="mono-mode"][value="{mode}"]').check()
                expect(loc(f"#mono-{mode}-options")).to_be_visible()
                page.click("#btn-run-mono")
                expect(loc("#btn-undo")).to_be_enabled()
                expect(loc("#loading-overlay")).to_be_hidden()
                page.wait_for_timeout(400)
                assert colored() < 6
                page.click("#btn-undo")
                expect(loc("#btn-undo")).to_be_disabled()
                page.wait_for_timeout(400)
                assert colored() > 100

            # The batch center opens ready for the same job and takes pictures as well.
            page.click("#btn-mono-batch")
            expect(loc('input[data-batch-pipe="mono"]')).to_be_checked()
            expect(loc("#batch-suffix")).to_have_value("_灰階")
            loc('input[name="batch-mono-mode"][value="bw"]').check()
            expect(loc("#batch-suffix")).to_have_value("_黑白")
            loc("#input-batch-files").set_input_files([str(tmp_path / n) for n in ("color.pdf", "one.png", "two.jpg")])
            boxes, every, run = loc(".batch-col-check input"), loc("#batch-check-all"), loc("#btn-batch-run")
            expect(boxes).to_have_count(3)
            expect(every).to_be_checked()
            expect(run).to_contain_text("共 3 份")

            # Choosing files: all, none, some.
            every.click()
            expect(run).to_be_disabled()
            expect(loc("#batch-check-count")).to_have_text("已勾選 0 / 3")
            boxes.nth(0).check()
            boxes.nth(2).check()
            assert every.evaluate("e => e.indeterminate")
            expect(run).to_contain_text("共 2 份")
            run.click()
            expect(loc("#btn-batch-download-zip")).to_be_visible(timeout=30000)
            states = loc(".batch-status-pill")
            expect(states).to_have_text(["已完成", "待處理", "已完成"])
            job = server.app_state.batch_manager.get_active_job()
            assert [i["output_name"] for i in job["items"]] == ["color_黑白.pdf", "two_黑白.png"]
            every.click()
            expect(boxes.nth(1)).to_be_checked()

            # A file added later joins in without changing the other choices.
            boxes.nth(1).uncheck()
            loc("#input-batch-files").set_input_files(str(tmp_path / "one.png"))
            expect(boxes).to_have_count(4)
            expect(boxes.nth(1)).not_to_be_checked()
            expect(boxes.nth(3)).to_be_checked()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_dropped_folder_adds_its_files(tmp_path):
    from PIL import Image
    from playwright.sync_api import expect, sync_playwright

    folder, inner, empty = tmp_path / "contracts", tmp_path / "contracts" / "older", tmp_path / "nothing"
    inner.mkdir(parents=True)
    empty.mkdir()
    for path in (folder / "file10.pdf", folder / "file2.pdf", inner / "deep.pdf"):
        c = Canvas(str(path), pagesize=(200, 200))
        c.drawString(20, 100, path.stem)
        c.showPage()
        c.save()
    Image.new("RGB", (40, 40)).save(folder / "logo.png")
    (folder / "notes.txt").write_text("x")
    (empty / "notes.txt").write_text("x")
    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1440, "height": 880})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            cdp = page.context.new_cdp_session(page)

            def drop(target, path):
                box = loc(target).bounding_box()
                spot = {"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] / 2}
                for kind in ("dragEnter", "dragOver", "drop"):
                    cdp.send("Input.dispatchDragEvent", {
                        "type": kind, **spot, "data": {"items": [], "files": [str(path)], "dragOperationsMask": 1}})
                    page.wait_for_timeout(80)  # Nobody drags and lets go in the same instant.

            page.click('#tool-rail-list [data-open-drawer="batch"]')
            names = loc(".batch-file-title")
            drop("#batch-dropzone", folder)
            expect(names).to_have_text(["file2.pdf", "file10.pdf"])
            drop("#batch-dropzone", empty)
            expect(loc(".toast").last).to_contain_text("沒有 PDF 或圖片")
            page.click("#btn-batch-clear-queue")
            expect(names).to_have_count(0)
            loc("#chk-batch-recursive").check()
            loc("#chk-batch-images").check()
            drop("#batch-dropzone", folder)
            expect(names).to_have_count(4)
            assert {"logo.png", "deep.pdf"} <= set(names.all_inner_texts())
            places = {i["name"]: i["subfolder"] for i in server.app_state.batch_manager.get_queue()}
            assert places == {"file2.pdf": "", "file10.pdf": "", "logo.png": "", "deep.pdf": "older"}
            page.click("#btn-batch-clear-queue")
            expect(names).to_have_count(0)
            loc("#input-batch-folder").set_input_files(str(folder))
            expect(names).to_have_count(4)
            assert places == {i["name"]: i["subfolder"] for i in server.app_state.batch_manager.get_queue()}

            # Anywhere else a folder means several files, which go to the merge list.
            page.click("#btn-batch-exit")
            page.click("#tab-home")
            drop("#recent-section", folder)
            expect(loc("#drawer-merge")).to_be_visible()
            expect(loc("#drawer-merge .merge-row")).to_have_count(3)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_batch_preview_is_steady_at_every_zoom_and_shows_real_black_white(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "steady.pdf"
    c = Canvas(str(source), pagesize=(595, 842))
    c.setFillColorRGB(0.2, 0.3, 0.6)
    for i in range(40):
        c.drawString(50, 780 - i * 18, f"Line {i} with small colored text")
    c.showPage()
    c.save()
    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            # Real scroll bars take space, as they do on Windows.
            browser = pw.chromium.launch(channel="chrome", ignore_default_args=["--hide-scrollbars"])
            page = browser.new_page(viewport={"width": 1440, "height": 880})
            page.set_default_timeout(9000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            loc("#input-batch-files").set_input_files(str(source))
            expect(loc("#batch-sheet")).to_be_visible()
            watch = """async () => {
                const sheet = document.querySelector("#batch-sheet"), seen = new Set();
                for (let i = 0; i < 20; i++) {
                    await new Promise(requestAnimationFrame);
                    seen.add(sheet.offsetWidth + "x" + sheet.offsetHeight);
                }
                return seen.size;
            }"""
            page.click("#batch-plus")
            page.click("#batch-plus")
            page.click("#batch-plus")
            # The sideways bar takes height, which made the page smaller, which removed the bar again.
            resize = "(e, w) => { e.style.flex = 'none'; e.style.height = '620px'; e.style.width = w + 'px'; }"
            loc("#batch-viewport").evaluate(resize, 700)
            page.wait_for_timeout(100)
            width = round(loc("#batch-sheet").bounding_box()["width"])
            for size in range(width - 6, width + 72, 4):
                loc("#batch-viewport").evaluate(resize, size)
                page.wait_for_timeout(60)
                assert page.evaluate(watch) == 1, size
            loc("#batch-viewport").evaluate("e => e.removeAttribute('style')")
            page.click("#batch-fit")
            before = loc("#batch-page-image").get_attribute("src")
            loc('input[data-batch-pipe="mono"]').check()
            with page.expect_response(lambda r: "mono=bw" in r.url and r.ok):
                loc('input[name="batch-mono-mode"][value="bw"]').check()
            expect(loc("#batch-message")).to_be_hidden()
            assert loc("#batch-page-image").get_attribute("src") != before
            assert loc("#batch-page-image").evaluate("e => getComputedStyle(e).filter") == "none"
            with page.expect_response(lambda r: "/api/batch/preview" in r.url and "mono" not in r.url):
                page.click('[data-batch-mode="original"]')
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_long_conversion_shows_pages_and_results_go_to_a_folder(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    (tmp_path / "in" / "2025").mkdir(parents=True)
    (tmp_path / "out").mkdir()
    source = tmp_path / "in" / "2025" / "long.pdf"
    c = Canvas(str(source), pagesize=(595, 842))
    for number in range(16):
        c.drawString(60, 700, f"Synthetic page {number + 1}")
        c.showPage()
    c.save()
    server = FoldPDFServer()
    server.app_state.native_dialogs["open_output_folder"] = lambda: str(tmp_path / "out")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1320, "height": 860})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator

            # One open document.
            expect(loc("#splash-overlay")).to_be_hidden()
            page.set_input_files("#input-open-pdf", str(source))
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(1)
            page.click('#tool-rail-list [data-open-drawer="mono"]')
            loc('input[name="mono-mode"][value="bw"]').check()
            page.click("#btn-run-mono")
            expect(loc("#loading-progress-text")).to_have_text(re.compile(r"^第 ([2-9]|1\d) / 16 頁$"), timeout=20000)
            expect(loc("#loading-progress")).to_be_visible()
            page.screenshot(path=os.environ.get("FOLDPDF_SHOT", str(tmp_path / "s")) + "1.png")
            expect(loc("#loading-overlay")).to_be_hidden(timeout=60000)
            expect(loc("#loading-progress")).to_be_hidden()
            assert server.app_state.tool_progress == {}

            # The batch.
            server.app_state.batch_manager.add_paths(folder=tmp_path / "in", recursive=True)
            page.click("#btn-mono-batch")
            loc('input[name="batch-mono-mode"][value="bw"]').check()
            page.click("#btn-batch-run")
            expect(loc("#batch-progress-meta")).to_have_text(re.compile(r"long\.pdf（第 ([2-9]|1\d) / 16 頁）"), timeout=20000)
            expect(loc(".batch-detail")).to_have_text(re.compile(r"第 \d+ / 16 頁"))
            assert 0 < float(loc("#batch-progress-fill").evaluate("e => parseFloat(e.style.width)")) < 100
            page.screenshot(path=os.environ.get("FOLDPDF_SHOT", str(tmp_path / "s")) + "2.png")
            expect(loc("#btn-batch-save-folder")).to_be_visible(timeout=60000)
            expect(loc("#btn-batch-open-out")).to_be_hidden()
            page.click("#btn-batch-save-folder")
            expect(loc("#btn-batch-open-out")).to_be_visible()
            page.screenshot(path=os.environ.get("FOLDPDF_SHOT", str(tmp_path / "s")) + "3.png")
            made = [f.relative_to(tmp_path / "out").parts for f in (tmp_path / "out").rglob("*") if f.is_file()]
            assert len(made) == 1 and made[0][1:] == ("2025", "long_黑白.pdf")
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_two_page_reading_stays_with_its_document(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    docs = []
    for name in ("one", "two", "three"):
        docs.append(tmp_path / f"{name}.pdf")
        c = Canvas(str(docs[-1]), pagesize=(300, 400))
        for number in range(4):
            c.drawString(40, 300, f"{name} {number + 1}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    for path in docs[:2]:
        server.app_state.open_in_new_tab(path)
    spread = re.compile(r"\btwo-page\b")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 880})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            stack, button = loc("#reader-pages-stack"), loc("#btn-two-page")
            title = loc(".doc-tab.active .doc-tab-title")

            def show(name):
                loc(".doc-tab", has_text=f"{name}.pdf").click()
                expect(title).to_have_text(f"{name}.pdf")

            def expect_spread(on):
                expect(button).to_have_attribute("aria-pressed", str(on).lower())
                (expect(stack).to_have_class if on else expect(stack).not_to_have_class)(spread)

            expect(title).to_have_text("two.pdf")
            expect_spread(False)
            button.click()
            page.click("#btn-cover-page")
            expect_spread(True)

            # Other tabs, a new sheet and a newly opened file start with single pages.
            show("one")
            expect_spread(False)
            page.click("#btn-new-tab")
            expect(title).to_contain_text("未命名文件")
            expect_spread(False)
            page.set_input_files("#input-open-pdf", str(docs[2]))
            expect(title).to_have_text("three.pdf")
            expect_spread(False)

            # Switching it on and off again here leaves the other document alone.
            button.click()
            expect_spread(True)
            show("one")
            expect_spread(False)
            show("three")
            expect_spread(True)
            button.click()
            expect_spread(False)

            # The document it was chosen for keeps it, on either side of a split view too.
            show("two")
            expect_spread(True)
            expect(stack).to_have_class(re.compile(r"\bcover-alone\b"))
            page.click("#btn-split-view")
            page.click("#btn-split-view")
            loc("#split-tab-select").select_option(label="one.pdf（4 頁）")
            right = page.frame_locator("#split-pane-frame").locator("#reader-pages-stack")
            expect(right).to_contain_text("4 頁")
            expect(right).not_to_have_class(spread)
            expect(stack).to_have_class(spread)
            if loc("#split-view-menu").is_hidden():
                page.click("#btn-split-view")
            page.click("#btn-split-swap")
            expect(right).to_have_class(spread)
            expect(stack).not_to_have_class(spread)

            # A restart does not bring it back for everything.
            page.reload()
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(stack).not_to_have_class(spread)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_tool_panel_names_its_document_when_none_is_shown(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    for name, pages in (("alpha", 1), ("beta", 2), ("gamma", 3)):
        c = Canvas(str(tmp_path / f"{name}.pdf"), pagesize=(300, 400))
        for number in range(pages):
            c.drawString(40, 300, f"{name} {number + 1}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 880})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            row, select, action = loc("#drawer-target"), loc("#drawer-target-select"), loc("#btn-drawer-target")

            def tool(name):
                page.click("#tab-tools")
                page.click(f'#stage-tools [data-open-drawer="{name}"]')

            # Without a document the panel offers to open one, and the tool stays open for it.
            tool("mono")
            expect(select).to_be_disabled()
            expect(action).to_have_text("開啟檔案…")
            tool("text-edit")
            expect(select).to_be_disabled()
            expect(loc('[data-start-tool="text-edit"]')).to_be_disabled()
            tool("mono")
            with page.expect_file_chooser() as chooser:
                action.click()
            chooser.value.set_files(str(tmp_path / "alpha.pdf"))
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("alpha.pdf")
            expect(loc("#drawer-mono")).to_be_visible()
            expect(row).to_be_hidden()

            for name in ("beta", "gamma"):
                page.set_input_files("#input-open-pdf", str(tmp_path / f"{name}.pdf"))
                expect(loc(".doc-tab.active .doc-tab-title")).to_have_text(f"{name}.pdf")
            tool("mono")
            expect(select.locator("option:checked")).to_have_text("gamma.pdf（3 頁）")
            expect(select.locator("option")).to_have_count(3)
            select.select_option(label="alpha.pdf（1 頁）")
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("alpha.pdf")
            expect(loc("#stage-reader")).to_be_visible()
            expect(loc("#drawer-mono")).to_be_visible()
            expect(row).to_be_hidden()

            # Only the chosen document changes.
            tool("mono")
            expect(select.locator("option:checked")).to_have_text("alpha.pdf（1 頁）")
            page.click("#btn-run-mono")
            expect(loc("#mono-result-box")).to_be_visible(timeout=30000)
            assert {tab["doc_name"]: tab["dirty"] for tab in server.app_state.get_tabs_state()} == {
                "alpha.pdf": True, "beta.pdf": False, "gamma.pdf": False}

            # Changing text and organizing work on the page itself. They start once the document is chosen.
            rail_mode = loc('#edit-rail [data-canvas-tool="text_edit"]')
            tool("text-edit")
            expect(select.locator("option:checked")).to_have_text("alpha.pdf（1 頁）")
            page.click('[data-start-tool="text-edit"]')
            expect(rail_mode).to_have_class(re.compile(r"\bactive\b"))
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("alpha.pdf")
            page.click('#edit-rail [data-canvas-tool=""]')
            tool("text-edit")
            select.select_option(label="gamma.pdf（3 頁）")
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("gamma.pdf")
            expect(rail_mode).to_have_class(re.compile(r"\bactive\b"))
            page.click('#edit-rail [data-canvas-tool=""]')
            page.click("#tab-tools")
            page.click('#stage-tools [data-action="organize"]')
            select.select_option(label="beta.pdf（2 頁）")
            expect(loc("#stage-organize")).to_be_visible()
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("beta.pdf")

            # Tools that work on other files have no such choice.
            tool("merge")
            expect(row).to_be_hidden()

            # A document from a split pair comes back together with its partner, and the tool works on that side.
            loc(".doc-tab", has_text="gamma.pdf").click()
            page.click("#btn-split-view")
            page.click("#btn-split-view")
            loc("#split-tab-select").select_option(label="beta.pdf（2 頁）")
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item")).to_have_count(2)
            tool("compress")
            select.select_option(label="beta.pdf（2 頁）")
            expect(loc("#split-pane-host.is-split-focused")).to_be_visible()
            expect(right.locator("#drawer-compress")).to_be_visible()
            expect(right.locator("#drawer-doc-name")).to_have_text("beta.pdf")
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_long_work_can_be_stopped(tmp_path, monkeypatch):
    import time
    from playwright.sync_api import expect, sync_playwright

    for name in ("one", "two"):
        c = Canvas(str(tmp_path / f"{name}.pdf"), pagesize=(595, 842))
        for number in range(12):
            c.drawString(60, 700, f"{name} {number + 1}")
            c.showPage()
        c.save()

    def slow(_image):
        time.sleep(0.25)
        return [([[10, 10], [90, 10], [90, 30], [10, 30]], "text", 0.9)]

    monkeypatch.setattr("foldpdf.editor_ops._ocr_lines", slow)
    shot = os.environ.get("FOLDPDF_SHOT", str(tmp_path / "s"))
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(tmp_path / "one.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1320, "height": 860})
            page.set_default_timeout(15000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            overlay, stop = loc("#loading-overlay"), loc("#btn-loading-stop")
            page.click('#tool-rail-list [data-open-drawer="ocr"]')
            page.click("#btn-run-ocr")
            expect(loc("#loading-progress-text")).to_have_text(re.compile(r"^第 [2-9] / 12 頁$"))
            page.screenshot(path=shot + "4.png")
            stop.click()
            expect(overlay).to_be_hidden()
            expect(loc(".toast").last).to_have_text("已中止，文件沒有變更。")
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(1)
            assert not server.app_state.session.dirty

            # The same tool works again, and a finished run offers nothing to stop.
            loc("#ocr-ranges").fill("1-2")
            page.click("#btn-run-ocr")
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(2)
            expect(overlay).to_be_hidden()
            expect(stop).to_be_hidden()

            # A batch stops inside a file.
            from foldpdf import batch_ops
            real = batch_ops.convert_pdf_to_mono

            def slow_mono(*args, progress, **kwargs):
                def report(done, pages):
                    time.sleep(0.1)
                    progress(done, pages)
                return real(*args, progress=report, **kwargs)

            monkeypatch.setattr(batch_ops, "convert_pdf_to_mono", slow_mono)
            server.app_state.batch_manager.add_paths([tmp_path / "one.pdf", tmp_path / "two.pdf"])
            if not loc("#tool-rail-list").is_visible():
                page.click("#btn-drawer-back")
            page.click('#tool-rail-list [data-open-drawer="mono"]')
            page.click("#btn-mono-batch")
            page.click("#btn-batch-run")
            expect(loc("#batch-progress-meta")).to_have_text(re.compile(r"第 [2-9] / 12 頁"))
            page.click("#btn-batch-cancel-job")
            expect(loc("#batch-progress-title")).to_contain_text("已中止", timeout=4000)
            expect(loc("#batch-progress-meta")).to_have_text("已完成 0 份、失敗 0 份、未完成 2 份。")
            expect(loc("#btn-batch-cancel-job")).to_be_hidden()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_only_takes_what_is_put_into_it(tmp_path):
    import time
    from playwright.sync_api import expect, sync_playwright

    paths = {}
    for name in ("alpha", "beta", "gamma", "delta", "echo"):
        paths[name] = tmp_path / f"{name}.pdf"
        c = Canvas(str(paths[name]), pagesize=(300, 400))
        for number in range(3):
            c.drawString(40, 300, f"{name} {number + 1}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    app = server.app_state
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 860})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            group, active = loc(".doc-tab-split-group .doc-tab-title"), loc(".doc-tab.active .doc-tab-title")
            singles = loc("#doc-tabs-strip > .doc-tab .doc-tab-title")
            LEFT, RIGHT = "＋ 選擇左側…", "＋ 選擇右側…"

            def open_file(name):
                page.set_input_files("#input-open-pdf", str(paths[name]))
                expect(active).to_have_text(f"{name}.pdf")

            # An empty split stays empty, whatever is opened: a blank sheet, a file or one from Explorer.
            page.click("#btn-home-split")
            expect(group).to_have_text([LEFT, RIGHT])
            page.click("#btn-new-tab")
            expect(active).to_have_text("未命名文件.pdf")
            expect(group).to_have_text([LEFT, RIGHT])
            open_file("alpha")
            page.click("#btn-two-page")
            app.open_external_file(str(paths["beta"]))
            app.emit_event("open", {})
            expect(active).to_have_text("beta.pdf")
            expect(group).to_have_text([LEFT, RIGHT])
            expect(singles).to_have_text(["alpha.pdf", "beta.pdf"])

            # Back in the split, its own controls fill it. The tab returns first and asks for nothing.
            group.nth(1).click()
            expect(loc("#split-left-empty")).to_be_visible()
            with page.expect_file_chooser() as chooser:
                page.click("#btn-split-left-open")
            chooser.value.set_files(str(paths["gamma"]))
            expect(group).to_have_text(["gamma.pdf", RIGHT])
            open_file("delta")
            expect(group).to_have_text(["gamma.pdf", RIGHT])
            expect(singles).to_have_text(["alpha.pdf", "beta.pdf", "delta.pdf"])
            group.nth(0).click()
            expect(loc("#split-empty-state")).to_be_visible()
            loc("#split-right-tabs button", has_text="delta.pdf").click()
            expect(group).to_have_text(["gamma.pdf", "delta.pdf"])
            open_file("echo")
            expect(group).to_have_text(["gamma.pdf", "delta.pdf"])
            expect(singles).to_have_text(["alpha.pdf", "beta.pdf", "echo.pdf"])

            # The split button takes the current document only, also when it is pressed right after changing tabs.
            switch = app.switch_tab
            app.switch_tab = lambda tab_id: (time.sleep(0.5), switch(tab_id))[1]
            group.nth(0).click()
            page.click("#btn-split-view")
            page.click("#btn-split-close")
            expect(singles).to_have_count(5)
            singles.filter(has_text="alpha.pdf").click()
            page.click("#btn-split-view")
            expect(group).to_have_text(["alpha.pdf", RIGHT])
            expect(singles).to_have_count(4)

            # Closing a waiting split from elsewhere closes nothing but the split.
            singles.filter(has_text="beta.pdf").click()
            expect(group).to_have_text(["alpha.pdf", RIGHT])
            loc(".doc-tab-split-group .split-half-right .tab-close").click()
            expect(group).to_have_count(0)
            expect(singles).to_have_count(5)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_opened_pictures_are_quiet_and_stay_pictures_in_the_batch(tmp_path):
    from PIL import Image
    from playwright.sync_api import expect, sync_playwright

    for name, color in (("photo.jpg", (200, 40, 40)), ("scan.png", (40, 90, 200))):
        Image.new("RGB", (600, 400), color).save(tmp_path / name)
    c = Canvas(str(tmp_path / "plain.pdf"), pagesize=(300, 400))
    c.drawString(40, 300, "plain")
    c.save()
    originals = {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1400, "height": 860})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            banner, text = loc("#preview-banner"), loc("#preview-banner-text")
            expect(loc("#splash-overlay")).to_be_hidden()
            page.set_input_files("#input-open-pdf", str(tmp_path / "photo.jpg"))
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("photo.pdf")
            expect(loc("#page-total-label")).to_have_text("1")
            expect(banner).to_be_hidden()  # Pictures open without a remark.
            page.screenshot(path=os.environ.get("FOLDPDF_SHOT", str(tmp_path / "s")) + "5.png")

            # Results have a banner with their own buttons.
            page.set_input_files("#input-open-pdf", str(tmp_path / "plain.pdf"))
            expect(loc(".doc-tab.active .doc-tab-title")).to_have_text("plain.pdf")
            expect(banner).to_be_hidden()
            page.click('#tool-rail-list [data-open-drawer="mono"]')
            page.click("#btn-run-mono")
            expect(text).to_contain_text("已轉為灰階")
            expect(loc("#banner-btn-undo")).to_be_visible()

            # In the batch a picture stays a picture.
            page.click('#tool-rail-list [data-open-drawer="batch"]') if loc('#tool-rail-list [data-open-drawer="batch"]').is_visible() else page.evaluate(
                "document.querySelector('#tool-rail-list [data-open-drawer=\"batch\"]').click()")
            page.set_input_files("#input-batch-files", str(tmp_path / "scan.png"))
            loc('input[data-batch-pipe="mono"]').check()
            note = loc("#batch-picture-note")
            expect(loc("#batch-file-tbody tr")).to_have_count(1)
            expect(loc("#batch-file-tbody")).to_contain_text("scan.png")
            expect(note).to_have_text("1 張圖片處理後仍是圖片。")
            loc('input[data-batch-pipe="compress"]').check()
            expect(note).to_contain_text("1 張圖片會輸出成 PDF。")
            page.screenshot(path=os.environ.get("FOLDPDF_SHOT", str(tmp_path / "s")) + "6.png")
            loc('input[data-batch-pipe="compress"]').uncheck()
            loc("#batch-check-all").uncheck()
            expect(note).to_be_hidden()

            assert {p: p.read_bytes() for p in originals} == originals
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_pages_are_dragged_to_a_place_in_the_other_document(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 4), ("beta", 3)])
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc = page.locator
            sessions = {s.doc_name: s for s in server.app_state.tabs.values()}
            start = {name: [p["uid"] for p in s.pages] for name, s in sessions.items()}

            def uids(name):
                return [p["uid"] for p in sessions[name].pages]

            def texts(name):
                out = tmp_path / "check.pdf"
                sessions[name].export_assembled_pdf(out)
                return [" ".join(b["text"] for b in extract_page_text_blocks(out, i)["blocks"])
                        for i in range(len(sessions[name].pages))]

            def drag(card, target, at, shot=""):
                a, b = card.bounding_box(), target.bounding_box()
                page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
                page.mouse.down()
                x, y = b["x"] + b["width"] * at[0], b["y"] + b["height"] * at[1]
                page.mouse.move(x - 9, y - 9, steps=4)
                page.mouse.move(x, y, steps=3)
                if shot:
                    page.wait_for_timeout(200)
                    page.screenshot(path=os.environ.get("FOLDPDF_SHOT", str(tmp_path / "s")) + shot)
                marks = [f.locator(".drop-before, .drop-after").count() for f in (page, right)]
                page.mouse.up()
                return marks

            page.click("#btn-toggle-organize")
            top, bottom = loc("#organize-grid .org-card"), right.locator("#organize-grid .org-card")
            expect(top).to_have_count(3)
            expect(bottom).to_have_count(4)
            beta, alpha = texts("beta.pdf"), texts("alpha.pdf")

            # Two chosen pages go between pages 2 and 3 below, in their own order. The line shows only there.
            top.nth(2).click()
            top.nth(0).click(modifiers=["Control"])
            assert drag(top.nth(2), bottom.nth(1), (0.8, 0.5), "7.png") == [0, 1]
            expect(bottom).to_have_count(6)
            assert texts("alpha.pdf") == [*alpha[:2], beta[0], beta[2], *alpha[2:]]
            assert uids("beta.pdf") == start["beta.pdf"] and not sessions["beta.pdf"].dirty
            expect(loc("#stage-organize")).to_be_visible()
            expect(right.locator(".org-card.selected")).to_have_count(2)
            expect(loc("#split-pane-host.is-split-focused")).to_be_visible()
            expect(loc(".drop-before, .drop-after")).to_have_count(0)
            expect(right.locator(".drop-before, .drop-after")).to_have_count(0)

            # One undo takes them out again. The other document has nothing to undo.
            page.keyboard.press("Control+z")
            expect(bottom).to_have_count(4)
            assert uids("alpha.pdf") == start["alpha.pdf"] and uids("beta.pdf") == start["beta.pdf"]

            # From below to the very front above, and to the empty space after the last page.
            bottom.nth(3).click()
            assert drag(bottom.nth(3), top.nth(0), (0.2, 0.5)) == [1, 0]
            expect(top).to_have_count(4)
            assert texts("beta.pdf") == [alpha[3], *beta]
            bottom.nth(0).click()
            assert drag(bottom.nth(0), top.nth(3), (1.25, 0.5)) == [1, 0]
            expect(top).to_have_count(5)
            assert texts("beta.pdf") == [alpha[3], *beta, alpha[0]]
            page.keyboard.press("Control+z")
            expect(top).to_have_count(4)

            # Sorting in one document follows the same line, for several pages too.
            order = uids("beta.pdf")
            top.nth(0).click()
            top.nth(1).click(modifiers=["Control"])
            drag(top.nth(0), top.nth(3), (0.8, 0.5))
            expect(top.nth(3)).to_have_attribute("data-uid", order[1])
            assert uids("beta.pdf") == [order[2], order[3], order[0], order[1]]
            top.nth(3).click()
            drag(top.nth(3), top.nth(1), (0.2, 0.5))
            expect(top.nth(1)).to_have_attribute("data-uid", order[1])
            assert uids("beta.pdf") == [order[2], order[1], order[3], order[0]]

            # A neighbour is passed wherever it is hit, and dropping a page on itself changes nothing.
            top.nth(0).click()
            drag(top.nth(0), top.nth(1), (0.3, 0.5))
            expect(top.nth(1)).to_have_attribute("data-uid", order[2])
            revision = sessions["beta.pdf"].revision
            drag(top.nth(1), top.nth(1), (0.8, 0.5))
            page.wait_for_timeout(300)
            assert sessions["beta.pdf"].revision == revision
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_dragged_pages_keep_unsaved_edits_of_both_documents(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 2), ("beta", 2)])
            loc = page.locator
            sessions = {s.doc_name: s for s in server.app_state.tabs.values()}
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            for frame, text in ((page, "LEFT-EDIT"), (right, "RIGHT-EDIT")):
                # The pages load in any order. The first line on screen may belong to page 2.
                frame.locator(".preview-canvas-wrap").first.locator(".overlay-text-block").first.click()
                frame.locator(".inline-pdf-text").fill(text)
                frame.locator(".inline-pdf-text").press("Enter")
                expect(frame.locator(".source-edit").first).to_have_text(text)
            page.click("#btn-toggle-organize")
            top, bottom = loc("#organize-grid .org-card"), right.locator("#organize-grid .org-card")
            expect(top).to_have_count(2)
            expect(bottom).to_have_count(2)
            top.nth(0).click()
            top.nth(0).drag_to(bottom.nth(0), target_position={"x": 12, "y": 80})
            expect(bottom).to_have_count(3)
            out = tmp_path / "out.pdf"
            _export_as_shown(sessions["alpha.pdf"], out, sessions["alpha.pdf"].on_pages(right.locator("body").evaluate("() => FoldPDFEditor.annotationPayload()")))
            found = [" ".join(b["text"] for b in extract_page_text_blocks(out, i)["blocks"]) for i in range(3)]
            assert "LEFT-EDIT" in found[0] and "RIGHT-EDIT" in found[1] and "EDIT" not in found[2], found
            page.click("#btn-toggle-organize")
            expect(loc(".source-edit").first).to_have_text("LEFT-EDIT")  # Still an open edit in its own document
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_tool_panel_keeps_its_height_for_the_lower_document(tmp_path):
    """The panel of the lower document used to be squeezed into the lower half."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 4), ("beta", 3)])
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc = page.locator
            sessions = {s.doc_name: s for s in server.app_state.tabs.values()}
            page.click("#btn-toggle-organize")
            top, bottom = loc("#organize-grid .org-card"), right.locator("#organize-grid .org-card")
            expect(bottom).to_have_count(4)

            def places(panel):
                boxes = [loc("#stage-organize").bounding_box(), right.locator(".organize-header").bounding_box(),
                         right.locator("#organize-grid").bounding_box(), panel.bounding_box()]
                return [[box[k] for k in ("x", "y", "width", "height")] for box in boxes]

            def same(a, b):
                return all(abs(m - n) <= 2 for x, y in zip(a, b) for m, n in zip(x, y))

            # History and an ordinary tool: whichever document is used, nothing moves and nothing shrinks.
            for button in ("#btn-history", '#tool-rail-list [data-open-drawer="watermark"]'):
                top.nth(0).click()
                page.click(button)
                expect(loc("#drawer-doc-name")).to_have_text("beta.pdf")
                page.wait_for_timeout(500)
                upper = places(loc("#right-pane"))
                assert upper[3][3] > 700
                bottom.nth(1).click()
                expect(right.locator("#drawer-doc-name")).to_have_text("alpha.pdf")
                page.wait_for_timeout(300)
                lower = places(right.locator("#right-pane"))
                assert same(upper, lower), (upper, lower)
                if button == "#btn-history":
                    right.locator("#btn-drawer-back").click()

            # The line can still be moved, and both halves follow it.
            line = loc("#split-org-divider").bounding_box()
            page.mouse.move(line["x"] + 500, line["y"] + 6)
            page.mouse.down()
            page.mouse.move(line["x"] + 500, line["y"] + 106, steps=5)
            page.mouse.up()
            moved = places(right.locator("#right-pane"))
            assert abs(moved[1][1] - lower[1][1] - 100) <= 8 and moved[3] == lower[3], (lower, moved)
            bar = loc("#split-org-divider").bounding_box()
            assert moved[0][1] + moved[0][3] <= bar["y"] + 1 and bar["y"] + bar["height"] <= moved[1][1] + 1
            loc("#split-org-divider").dblclick()
            assert same(places(right.locator("#right-pane")), lower)

            # Pages can be dragged both ways while the panel is open.
            bottom.nth(1).drag_to(top.nth(0), target_position={"x": 12, "y": 80})
            expect(top).to_have_count(4)
            expect(loc("#drawer-watermark")).to_be_visible()
            bottom.nth(0).click()
            expect(right.locator("#drawer-watermark")).to_be_visible()
            top.nth(3).drag_to(bottom.nth(0), target_position={"x": 12, "y": 80})
            expect(bottom).to_have_count(5)

            # The page menu and questions of the lower window appear where they can be seen.
            bottom.nth(0).click(button="right")
            menu, half = right.locator("#pdf-context-menu").bounding_box(), right.locator("#stage-organize").bounding_box()
            assert menu["y"] >= half["y"] and menu["y"] + menu["height"] <= 900, (menu, half)
            page.keyboard.press("Escape")
            right.locator("body").evaluate("() => { document.getElementById('insert-dialog').showModal(); }")
            box, half = right.locator("#insert-dialog").bounding_box(), right.locator("#organize-grid").bounding_box()
            assert box["y"] >= half["y"] - 80 and box["y"] + box["height"] <= 880, (box, half)
            right.locator("body").evaluate("() => { document.getElementById('insert-dialog').close(); }")

            # The panel still works on its own document, also after going back to reading.
            right.locator("#drawer-watermark input[type=text]").first.fill("LOWER")
            revision = sessions["alpha.pdf"].revision, sessions["beta.pdf"].revision
            right.locator("#btn-run-watermark").click()
            for _ in range(60):
                if sessions["alpha.pdf"].revision != revision[0]:
                    break
                page.wait_for_timeout(100)
            assert sessions["alpha.pdf"].revision != revision[0] and sessions["beta.pdf"].revision == revision[1]
            expect(right.locator("#loading-overlay")).to_be_hidden()
            page.click("#btn-toggle-organize")
            expect(loc("#reader-main-col")).to_be_visible()
            assert right.locator("#right-pane").bounding_box()["height"] > 700
            assert right.locator("#reader-scroll").bounding_box()["height"] > 600
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_pages_are_copied_or_moved_between_split_documents(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from foldpdf.editor_ops import extract_page_text_blocks

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 3), ("beta", 3)])
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            loc = page.locator
            sessions = {s.doc_name: s for s in server.app_state.tabs.values()}

            def texts(name):
                out = tmp_path / "check.pdf"
                frame = right if name == "alpha.pdf" else page
                _export_as_shown(sessions[name], out, sessions[name].on_pages(frame.locator("body").evaluate("() => FoldPDFEditor.annotationPayload()")))
                return [" ".join(b["text"] for b in extract_page_text_blocks(out, i)["blocks"])
                        for i in range(len(sessions[name].pages))]

            def drag(card, target, key=""):
                a, b = card.bounding_box(), target.bounding_box()
                page.mouse.move(a["x"] + 60, a["y"] + 60)
                page.mouse.down()
                if key:
                    page.keyboard.down(key)
                page.mouse.move(b["x"] + 20, b["y"] + 70, steps=5)
                page.mouse.move(b["x"] + 12, b["y"] + 80, steps=3)
                shown = [f.locator("#organize-grid").get_attribute("data-drop") for f in (page, right)]
                page.mouse.up()
                if key:
                    page.keyboard.up(key)
                return shown

            # An unsaved edit in the document that will lose pages stays on its page.
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            right.locator(".preview-canvas-wrap").first.locator(".overlay-text-block").first.click()
            right.locator(".inline-pdf-text").fill("ALPHA-EDIT")
            right.locator(".inline-pdf-text").press("Enter")
            expect(right.locator(".source-edit").first).to_have_text("ALPHA-EDIT")
            page.click("#btn-toggle-organize")
            top, bottom = loc("#organize-grid .org-card"), right.locator("#organize-grid .org-card")
            expect(bottom).to_have_count(3)
            alpha, beta = texts("alpha.pdf"), texts("beta.pdf")
            expect(loc("#btn-drag-copy")).to_have_attribute("aria-pressed", "true")

            # Move from below: the page is gone there. One undo brings both back, one redo repeats both.
            page.click("#btn-drag-move")
            expect(loc("#btn-drag-move")).to_have_attribute("aria-pressed", "true")
            bottom.nth(1).click()
            assert drag(bottom.nth(1), top.nth(0))[0] == "move"
            expect(top).to_have_count(4)
            expect(bottom).to_have_count(2)
            moved = texts("alpha.pdf"), texts("beta.pdf")
            assert "ALPHA-EDIT" in moved[0][0] and moved[0][1] == alpha[2] and moved[1] == [alpha[1], *beta], moved
            page.keyboard.press("Control+z")
            expect(top).to_have_count(3)
            expect(bottom).to_have_count(3)
            page.keyboard.press("Control+y")
            expect(top).to_have_count(4)
            expect(bottom).to_have_count(2)
            assert (texts("alpha.pdf"), texts("beta.pdf")) == moved

            # The other way, undone from the source.
            top.nth(3).click()
            assert drag(top.nth(3), bottom.nth(0))[1] == "move"
            expect(bottom).to_have_count(3)
            expect(top).to_have_count(3)
            top.nth(0).click()
            page.keyboard.press("Control+z")
            expect(bottom).to_have_count(2)
            expect(top).to_have_count(4)

            # Ctrl copies this once. The last page of a document cannot be moved away.
            assert drag(bottom.nth(0), top.nth(0), "Control")[0] == "copy"
            expect(top).to_have_count(5)
            expect(bottom).to_have_count(2)
            bottom.nth(0).click()
            bottom.nth(1).click(modifiers=["Control"])
            drag(bottom.nth(0), top.nth(0))
            expect(loc(".toast.error")).to_contain_text("至少要保留一頁")
            expect(top).to_have_count(5)
            expect(bottom).to_have_count(2)

            # The choice is remembered, and Shift moves once while copying is chosen.
            assert page.evaluate("localStorage.getItem('foldpdf.pageDrag')") == "move"
            page.click("#btn-drag-copy")
            top.nth(4).click()
            assert drag(top.nth(4), bottom.nth(0), "Shift")[1] == "move"
            expect(bottom).to_have_count(3)
            expect(top).to_have_count(4)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_dropped_pages_do_not_reach_the_desktop_bridge(tmp_path):
    """The desktop window writes the whole page into text for each drop it sees, which froze it for over a second."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        with sync_playwright() as pw:
            browser, page, right = _open_split(pw, server, tmp_path, [("alpha", 3), ("beta", 3)])
            # The bridge listens on the body after the page has loaded.
            page.evaluate("""() => {
                window.seen = [];
                document.body.addEventListener('drop', (ev) => {
                    let nodes = 0;
                    for (const key in ev) if (ev[key] instanceof Node) nodes += 1;
                    seen.push({ id: Boolean(ev.foldpdfDropId), files: ev.dataTransfer.files.length, nodes });
                });
            }""")
            page.click("#btn-toggle-organize")
            top, bottom = page.locator("#organize-grid .org-card"), right.locator("#organize-grid .org-card")
            expect(bottom).to_have_count(3)
            bottom.nth(0).click()
            bottom.nth(0).drag_to(top.nth(0), target_position={"x": 12, "y": 80})  # From the other document
            expect(top).to_have_count(4)
            first = top.nth(0).get_attribute("data-uid")
            top.nth(0).drag_to(top.nth(2), target_position={"x": 150, "y": 80})  # Sorting
            expect(top.nth(2)).to_have_attribute("data-uid", first)
            assert page.evaluate("seen") == []

            # A file still gets there to learn its path, but without the page around it.
            page.evaluate("""() => {
                document.body.dataset.nativeDrop = '1';
                const data = new DataTransfer();
                data.items.add(new File(['x'], 'note.pdf', { type: 'application/pdf' }));
                document.getElementById('stage-organize').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: data }));
            }""")
            assert page.evaluate("seen") == [{"id": True, "files": 1, "nodes": 0}]
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_long_names_in_an_empty_split_start_at_the_left(tmp_path):
    """Long names were centred in their button, so both ends were cut off."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        for name in ("範例_年度設備檢查與維護作業紀錄彙整表_第一版", "短"):
            c = Canvas(str(tmp_path / f"{name}.pdf"))
            c.drawString(50, 700, "sample")
            c.save()
            server.app_state.open_in_new_tab(tmp_path / f"{name}.pdf")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(server.start())
            page.click("#tab-home")
            page.click("#btn-home-split") if page.locator("#btn-home-split").count() else page.click("#btn-split-view")
            button = page.locator("#split-right-tabs button, #split-left-tabs button").filter(has_text="範例").first
            expect(button).to_be_visible()
            text, box, cut = button.evaluate("""(el) => {
                const range = document.createRange();
                range.selectNodeContents(el);
                return [range.getBoundingClientRect().left, el.getBoundingClientRect().left, el.scrollWidth > el.clientWidth];
            }""")
            assert cut and 0 < text - box < 20, (text, box, cut)
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "names.png")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_replace_marks_cover_the_whole_word(tmp_path):
    """Marks were placed as if all letters had the same width, so opening 取代 moved them off the word."""
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.editor_ops import apply_annotations, search_pdf_text

    c = Canvas(str(tmp_path / "a.pdf"))
    c.setFont("Helvetica", 24)
    c.drawString(60, 760, "Search target: ORANGE")
    c.drawString(60, 720, "ill ORANGE will ORANGE MMM")
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(tmp_path / "a.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 860})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator

            def marks():
                return sorted([round(b["y"]), b["x"], b["width"]] for b in (m.bounding_box() for m in loc(".find-hit:not(.replace-done)").all()))

            expect(loc("#splash-overlay")).to_be_hidden()
            page.keyboard.press("Control+f")
            loc("#find-query").fill("ORANGE")
            expect(loc(".find-hit")).to_have_count(3)
            found = marks()
            page.click("#find-replace")
            expect(loc(".find-hit.replace-hit")).to_have_count(3)
            for (_, x, width), (_, x2, width2) in zip(found, marks()):
                assert abs(x - x2) <= 4 and abs(width - width2) <= 8, (found, marks())

            # With room for it everything is on one row, so the page is not pushed down.
            box = lambda selector: loc(selector).bounding_box()
            assert box("#find-query")["y"] == box("#replace-value")["y"] and box("#find-bar")["height"] < 75
            assert box("#find-close")["x"] > box("#replace-all")["x"]
            page.set_viewport_size({"width": 900, "height": 860})

            # Otherwise both rows start at the same place, and nothing below them is wider.
            boxes = [loc(s).bounding_box() for s in ("#find-query", "#replace-value", "#replace-preview", "#replace-panel small")]
            assert max(b["x"] for b in boxes) - min(b["x"] for b in boxes) <= 1
            assert abs(boxes[0]["width"] - boxes[1]["width"]) <= 1
            right = [loc(s).bounding_box() for s in ("#find-close", "#replace-all")]
            assert abs(right[0]["x"] + right[0]["width"] - right[1]["x"] - right[1]["width"]) <= 1
            page.set_viewport_size({"width": 1300, "height": 860})

            # After one replacement the other mark on that line follows the new text, also when it is squeezed.
            for value in ("I", "A MUCH LONGER REPLACEMENT TEXT THAN BEFORE"):
                loc("#replace-value").fill(value)
                if value == "I":
                    page.click("#find-next")  # Undoing stays at this match.
                page.click("#replace-one")
                expect(loc(".source-edit")).to_have_text(f"ill {value} will ORANGE MMM")
                page.wait_for_timeout(500)
                # Where the word is in the file that would be saved now
                apply_annotations(tmp_path / "a.pdf", tmp_path / "out.pdf", page.evaluate("() => FoldPDFEditor.annotationPayload()"))
                hit = next(b for b in search_pdf_text(tmp_path / "out.pdf", "ORANGE", editable_lines=True) if value in b["text"])
                at = hit["text"].index("ORANGE")
                sheet = loc(".preview-canvas-wrap").first.bounding_box()
                left, right = (hit["edges"][at][0], hit["edges"][at + 5][1])
                word = [sheet["x"] + left * sheet["width"], (right - left) * sheet["width"]]
                mark = marks()[1]
                assert abs(mark[1] - word[0]) <= 2 and abs(mark[2] - word[1]) <= 2, (value, mark, word)
                page.click("#btn-undo")
                expect(loc(".source-edit")).to_have_count(0)
                expect(loc(".find-hit")).to_have_count(3)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_several_splits_stay_side_by_side_in_the_tab_bar(tmp_path):
    """A second split used to take the first one apart without a word."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    try:
        for name, count in (("e", 6), ("d", 5), ("c", 4), ("b", 3), ("a", 2)):
            c = Canvas(str(tmp_path / f"{name}.pdf"))
            for i in range(count):
                c.drawString(50, 700, f"{name} {i}")
                c.showPage()
            c.save()
            server.app_state.open_in_new_tab(tmp_path / f"{name}.pdf")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 860})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            expect(page.locator("#splash-overlay")).to_be_hidden()
            loc = page.locator
            groups = lambda: [[t.strip() for t in g.locator(".doc-tab-title").all_inner_texts()]
                              for g in loc(".doc-tab-split-group").all()]
            tab = lambda name: loc("#doc-tabs-strip .doc-tab", has_text=f"{name}.pdf")

            def shows(left, right, *names):
                expect(loc(".doc-tab-split-group.active .doc-tab-title")).to_have_text(list(names))
                expect(loc("#split-left-total")).to_have_text(left)
                expect(loc("#split-right-total")).to_have_text(right)

            def menu(name, entry):
                tab(name).click(button="right")
                loc(".context-menu .ctx-item", has_text=entry).click()

            menu("b", "加入分割：a")
            shows("2", "3", "a.pdf", "b.pdf")

            # An unsaved edit in the right document has to survive while other splits are used.
            right = page.frame_locator("#split-pane-frame")
            page.click('#edit-rail [data-canvas-tool="rect"]')
            box = right.locator(".preview-canvas-wrap").first.bounding_box()
            page.mouse.move(box["x"] + 60, box["y"] + 60)
            page.mouse.down()
            page.mouse.move(box["x"] + 160, box["y"] + 120, steps=4)
            page.mouse.up()
            page.click('#edit-rail [data-canvas-tool=""]')
            edits = lambda: page.evaluate("document.getElementById('split-pane-frame').contentWindow.FoldPDFEditor.pending().edits")
            assert edits() == 1

            # A second one from a single tab, filled from the list on its empty side.
            menu("c", "開新的分割")
            expect(loc("#split-empty-state")).to_be_visible()
            loc("#split-right-tabs button", has_text="d.pdf").click()
            shows("4", "5", "c.pdf", "d.pdf")
            assert sorted(groups()) == [["a.pdf", "b.pdf"], ["c.pdf", "d.pdf"]]

            # Either half brings its own split back, with the edit.
            tab("b").click()
            shows("2", "3", "a.pdf", "b.pdf")
            expect(loc(".split-half-right.is-focused")).to_have_text("b.pdf\n✕", use_inner_text=True)
            page.wait_for_function("document.getElementById('split-pane-frame').contentWindow.FoldPDFEditor?.pending().edits === 1")
            tab("c").click()
            shows("4", "5", "c.pdf", "d.pdf")
            tab("e").click()
            expect(loc(".doc-tab-split-group.active")).to_have_count(0)
            expect(loc("#page-total-label")).to_have_text("6")
            assert len(groups()) == 2
            page.keyboard.press("Control+Tab")
            expect(loc(".doc-tab-split-group.active")).to_have_count(1)

            # A document belongs to one split. Taken into another one, it leaves an empty side behind.
            tab("c").click()
            tab("b").drag_to(loc("#reader-main-col"))
            shows("3", "5", "b.pdf", "d.pdf")
            assert ["a.pdf", "＋ 選擇右側…"] in groups() and len(groups()) == 2
            assert page.evaluate("FoldPDFEditor.pending().edits") == 1

            # Closing and undoing one split leaves the other alone.
            loc(".doc-tab-split-group:not(.active) .is-placeholder .tab-close").click()
            assert groups() == [["b.pdf", "d.pdf"]]
            menu("a", "開新的分割")
            loc("#split-right-tabs button", has_text="e.pdf").click()
            shows("2", "6", "a.pdf", "e.pdf")
            menu("d", "解除分割")
            expect(loc(".doc-tab-split-group")).to_have_count(1)
            assert groups() == [["a.pdf", "e.pdf"]]
            shows("2", "6", "a.pdf", "e.pdf")

            # Closing a document of a waiting split ends only that one.
            menu("c", "開新的分割")
            loc("#split-right-tabs button", has_text="d.pdf").click()
            shows("4", "5", "c.pdf", "d.pdf")
            tab("e").locator(".tab-close").click()
            if loc("#close-tab-confirm-modal").is_visible():
                page.click("#btn-close-tab-confirm")
            expect(tab("e")).to_have_count(0)
            shows("4", "5", "c.pdf", "d.pdf")
            assert groups() == [["c.pdf", "d.pdf"]]

            # The split menu starts an empty one as well.
            page.click("#btn-split-view")
            page.click("#btn-split-new")
            expect(loc("#split-left-empty")).to_be_visible()
            expect(loc("#split-empty-state")).to_be_visible()
            assert len(groups()) == 2 and ["c.pdf", "d.pdf"] in groups()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_wheel_turns_pages_in_the_batch_preview(tmp_path):
    """Only the arrow buttons used to change the page."""
    from playwright.sync_api import expect, sync_playwright

    c = Canvas(str(tmp_path / "pages.pdf"))
    for i in range(5):
        c.drawString(60, 700, f"page {i + 1}")
        c.showPage()
    c.save()
    server = FoldPDFServer()
    server.app_state.batch_manager.add_paths([tmp_path / "pages.pdf"])
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            sheet, number = loc("#batch-sheet"), loc("#batch-page")
            expect(sheet).to_be_visible()
            view = loc("#batch-viewport").bounding_box()
            page.mouse.move(view["x"] + view["width"] / 2, view["y"] + view["height"] / 2)

            def wheel(dy, expected):
                page.wait_for_timeout(280)
                page.mouse.wheel(0, dy)
                expect(number).to_have_value(str(expected))
                expect(sheet).to_be_visible()

            wheel(100, 2)
            wheel(100, 3)
            wheel(-100, 2)
            wheel(-100, 1)
            wheel(-100, 1)  # Nothing before the first page
            for _ in range(4):  # The small steps of a touchpad count together.
                page.mouse.wheel(0, 20)
                page.wait_for_timeout(20)
            expect(number).to_have_value("2")
            expect(sheet).to_be_visible()

            # An enlarged page is scrolled to its edge first, and going back arrives at the lower edge.
            page.keyboard.down("Control")
            for _ in range(3):
                page.mouse.wheel(0, -100)
            page.keyboard.up("Control")
            expect(loc("#batch-fit")).to_have_text("195%")
            # The browser scrolls a moment after the wheel has turned.
            top = lambda test: page.wait_for_function("(test) => eval(document.getElementById('batch-viewport').scrollTop + test)", arg=test)
            wheel(200, 2)
            top(' > 100')
            wheel(5000, 2)
            page.wait_for_function("""() => {
                const v = document.getElementById('batch-viewport');
                return v.scrollHeight - v.clientHeight - v.scrollTop <= 1;
            }""")
            wheel(100, 3)
            top(' === 0')
            wheel(-100, 2)
            top(' > 100')
            page.click("#batch-fit")
            page.mouse.move(view["x"] + view["width"] / 2, view["y"] + view["height"] / 2)
            for n in (3, 4, 5, 5):
                wheel(100, n)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_a_page_number_being_typed_stays_when_a_preview_arrives(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    c = Canvas(str(tmp_path / "long.pdf"))
    for i in range(40):
        c.drawString(60, 700, f"page {i + 1}")
        c.showPage()
    c.save()
    server = FoldPDFServer()
    server.app_state.batch_manager.add_paths([tmp_path / "long.pdf"])
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            held = []
            page.route("**/api/batch/preview?*page=2", lambda route: held.append(route))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            number, sheet = loc("#batch-page"), loc("#batch-sheet")
            expect(sheet).to_be_visible()
            page.click("#batch-next")
            expect(number).to_have_value("2")
            expect(sheet).to_be_hidden()
            number.fill("40")
            held[0].continue_()
            expect(sheet).to_be_visible()  # Page 2 arrives while the number is being typed.
            expect(number).to_have_value("40")
            number.press("Enter")
            expect(loc("#batch-next")).to_be_disabled()
            expect(number).to_have_value("40")
            # Buttons show their page again.
            page.click("#batch-prev")
            expect(number).to_have_value("39")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_batch_preview_has_a_scroll_bar_for_all_pages(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    for name, count in (("long", 40), ("single", 1)):
        c = Canvas(str(tmp_path / f"{name}.pdf"))
        for i in range(count):
            c.drawString(60, 700, f"page {i + 1}")
            c.showPage()
        c.save()
    server = FoldPDFServer()
    server.app_state.batch_manager.add_paths([tmp_path / "long.pdf", tmp_path / "single.pdf"])
    try:
        with sync_playwright() as pw:
            # Headless Chrome hides scroll bars unless told otherwise.
            browser = pw.chromium.launch(channel="chrome", ignore_default_args=["--hide-scrollbars"])
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            errors, drawn = [], []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("request", lambda r: drawn.append(r.url) if "/api/batch/preview" in r.url and "thumb" not in r.url else None)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            number, sheet = loc("#batch-page"), loc("#batch-sheet")
            row = lambda name: loc(".batch-file-select", has_text=name)
            row("long.pdf").click()
            expect(loc("#batch-total")).to_have_text("/ 40")
            expect(sheet).to_be_visible()
            bar = loc("#batch-scroll").bounding_box()
            assert bar["width"] >= 8
            share = lambda low, high: page.wait_for_function("""([low, high]) => {
                const b = document.getElementById('batch-scroll'), at = b.scrollTop / (b.scrollHeight - b.clientHeight);
                return at >= low && at <= high;
            }""", arg=[low, high])
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "bar.png")

            # The bar follows buttons and the page number.
            page.click("#batch-next")
            share(0.02, 0.03)
            expect(number).to_have_value("2")
            number.fill("40")
            number.press("Enter")
            share(0.999, 1)

            # Dragging it to the middle and back up shows those pages, without drawing every one on the way.
            expect(sheet).to_be_visible()
            page.wait_for_timeout(500)
            drawn.clear()
            x, end = bar["x"] + bar["width"] / 2, bar["y"] + bar["height"]
            page.mouse.move(x, end - 22)
            page.mouse.down()
            page.mouse.move(x, bar["y"] + bar["height"] / 2, steps=12)
            page.wait_for_function("Math.abs(document.getElementById('batch-page').value - 20) <= 2")
            page.mouse.move(x, bar["y"] + 2, steps=12)
            expect(number).to_have_value("1")
            page.mouse.up()
            expect(sheet).to_be_visible()
            assert len(drawn) < 15, len(drawn)
            page.wait_for_timeout(700)
            share(0, 0.001)

            # An enlarged page has one bar as well, and it moves within the page.
            page.click("#batch-plus")
            page.click("#batch-plus")
            loc("#batch-scroll").evaluate("e => { e.scrollTop += 120; }")
            page.wait_for_function("document.getElementById('batch-viewport').scrollTop > 100")
            expect(number).to_have_value("1")
            assert loc("#batch-viewport").evaluate("e => e.offsetWidth - e.clientWidth") <= 1

            # Keys: sideways and down within the page, on to the next one at its lower edge, and back.
            place = lambda axis: loc("#batch-viewport").evaluate(f"e => e.scroll{axis}")
            for _ in range(4):
                page.click("#batch-plus")
            loc("#batch-viewport").evaluate("e => { e.scrollTop = e.scrollLeft = 0; }")
            page.keyboard.press("ArrowRight")
            page.keyboard.press("ArrowRight")
            assert place("Left") == 160
            page.keyboard.press("ArrowLeft")
            assert place("Left") == 80
            page.keyboard.press("ArrowDown")
            assert place("Top") == 80
            expect(number).to_have_value("1")
            loc("#batch-viewport").evaluate("e => { e.scrollTop = e.scrollHeight; }")
            page.keyboard.press("ArrowDown")
            expect(number).to_have_value("2")
            expect(sheet).to_be_visible()
            assert place("Top") == 0
            page.keyboard.press("ArrowUp")
            expect(number).to_have_value("1")
            page.wait_for_function("document.getElementById('batch-viewport').scrollTop > 100")
            page.click("#batch-fit")
            for key, expected in (("PageDown", 2), ("ArrowDown", 3), ("ArrowUp", 2), ("End", 40), ("PageUp", 39), ("Home", 1), ("ArrowUp", 1)):
                page.keyboard.press(key)
                expect(number).to_have_value(str(expected))
                expect(sheet).to_be_visible()
            # Also right after a step was ticked. In a field the same keys belong to the field.
            loc('input[data-batch-pipe="mono"]').check()
            page.keyboard.press("PageDown")
            expect(number).to_have_value("2")
            page.keyboard.press("Home")
            loc("#batch-suffix").click()
            page.keyboard.press("ArrowDown")
            page.keyboard.press("End")
            expect(number).to_have_value("1")

            # A single page needs none.
            row("single.pdf").click()
            expect(loc("#batch-total")).to_have_text("/ 1")
            expect(sheet).to_be_visible()
            page.wait_for_function("(e => e.scrollHeight <= e.clientHeight)(document.getElementById('batch-scroll'))")
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_merging_from_explorer_twice_with_a_split_open(tmp_path):
    """The second merge listed the files of the first, and a strip stayed empty below the status bar."""
    from playwright.sync_api import expect, sync_playwright

    paths = []
    for name in ("left", "right", "a", "b", "c", "d"):
        paths.append(tmp_path / f"{name}.pdf")
        canvas = Canvas(str(paths[-1]), pagesize=(595, 842))
        canvas.drawString(60, 700, name)
        canvas.showPage()
        canvas.save()
    server = FoldPDFServer()
    for path in paths[:2]:
        server.app_state.open_in_new_tab(path)

    def send(files):
        for path in files:  # One call per file, like Explorer
            queue = server.app_state.merge_queue.add_paths([path], from_external=True)
            server.app_state.emit_event("merge", {"count": queue["count"], "incoming_seq": queue["incoming_seq"]})

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 760})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            loc(".doc-tab", has_text="left.pdf").first.click()
            expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
            page.wait_for_timeout(500)
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            expect(page.frame_locator("#split-pane-frame").locator(".reader-page-item img").first).to_be_visible()

            names = lambda: loc("#merge-prep-list").inner_text()
            send(paths[2:4])
            expect(loc("#merge-prep-modal")).to_be_visible()
            assert "a.pdf" in names() and "b.pdf" in names()
            page.click("#btn-prep-run")
            expect(loc("#merge-confirm-modal")).to_be_visible()
            page.click("#btn-merge-modal-preview")

            # The split waits behind the page with its size. Going to a page must not push the stage up.
            expect(loc("#split-pane-host.is-parked")).to_have_count(1)
            gap = "innerHeight - document.getElementById('edit-status').getBoundingClientRect().bottom"
            assert loc("#center-stage").evaluate("e => e.scrollHeight - e.clientHeight") == 0
            loc("#thumb-list > *").nth(1).click()
            page.wait_for_timeout(700)
            assert page.evaluate(gap) == 0
            expect(loc("#merge-count-badge")).to_be_hidden()

            # The next merge has its own files and its own tab.
            tabs = len(server.app_state.tabs)
            send(paths[4:])
            expect(loc("#merge-prep-modal")).to_be_visible()
            expect(loc("#merge-prep-list")).to_contain_text("d.pdf")
            assert "a.pdf" not in names() and "b.pdf" not in names()
            page.click("#btn-prep-run")
            expect(loc("#merge-confirm-modal")).to_be_visible()
            assert len(server.app_state.tabs) == tabs + 1

            # Changing the order replaces this result, and what arrives meanwhile joins the list.
            page.click("#btn-merge-modal-reorder")
            expect(loc("#merge-prep-modal")).to_be_visible()
            send(paths[2:3])
            expect(loc("#merge-prep-list")).to_contain_text("a.pdf")
            assert "c.pdf" in names() and "d.pdf" in names()
            page.click("#btn-prep-run")
            expect(loc("#preview-banner-text")).to_contain_text("已重新合併")
            expect(loc("#merge-confirm-modal")).to_be_hidden()  # An update asks nothing
            assert len(server.app_state.tabs) == tabs + 1

            # A result that was edited since is a document of its own.
            page.click("#btn-rotate-right")
            expect(loc("#btn-undo")).to_be_enabled()
            page.click("#btn-merge-run")
            expect(loc("#merge-confirm-modal")).to_be_visible()
            assert len(server.app_state.tabs) == tabs + 2
            # Going on is the main choice, at the end of the row and on Enter. Printing is in the toolbar.
            assert loc("#merge-confirm-modal button").all_inner_texts() == ["取消此次合併", "調整順序重合併", "另存合併 PDF", "繼續編輯"]
            expect(loc("#merge-confirm-modal .btn-primary")).to_have_text("繼續編輯")
            if os.environ.get("FOLDPDF_SHOT"):
                page.wait_for_timeout(2500)
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "done.png", clip={"x": 420, "y": 230, "width": 660, "height": 330})
            page.keyboard.press("Enter")
            expect(loc("#merge-confirm-modal")).to_be_hidden()

            # A list that was set aside says so when files are added to it, and can be left out.
            send(paths[2:3])
            expect(loc("#merge-prep-modal")).to_be_visible()
            expect(loc("#merge-kept-note")).to_be_hidden()
            page.click("#btn-prep-later")
            expect(loc("#merge-prep-modal")).to_be_hidden()
            assert until(lambda: all(item["kept"] for item in server.app_state.merge_queue.items))
            send(paths[4:])
            expect(loc("#merge-prep-modal")).to_be_visible()
            expect(loc("#merge-kept-text")).to_contain_text("其中 1 個是上次")
            expect(loc("#merge-prep-list .merge-card", has_text="a.pdf")).to_contain_text("上次保留")
            expect(loc("#merge-prep-list .merge-card", has_text="c.pdf")).not_to_contain_text("上次保留")
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "kept.png")
            page.click("#btn-merge-drop-kept")
            expect(loc("#merge-prep-list .merge-card")).to_have_count(2)
            expect(loc("#merge-kept-note")).to_be_hidden()
            assert "a.pdf" not in names()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
@pytest.mark.parametrize("shown", ["result", "other"])
def test_a_new_merge_never_replaces_a_document_in_a_split(tmp_path, shown):
    """Merging the same files again wrote the result over the document on the left of the split."""
    from playwright.sync_api import expect, sync_playwright

    paths = []
    for name in ("left", "right", "a", "b"):
        paths.append(tmp_path / f"{name}.pdf")
        canvas = Canvas(str(paths[-1]), pagesize=(595, 842))
        canvas.drawString(60, 700, name)
        canvas.showPage()
        canvas.save()
    server = FoldPDFServer()
    for path in paths[:2]:
        server.app_state.open_in_new_tab(path)

    def merge(page):
        for path in paths[2:]:
            queue = server.app_state.merge_queue.add_paths([path], from_external=True)
            server.app_state.emit_event("merge", {"count": queue["count"], "incoming_seq": queue["incoming_seq"]})
        expect(page.locator("#merge-prep-modal")).to_be_visible()
        page.wait_for_timeout(300)
        page.click("#btn-prep-run")
        expect(page.locator("#merge-confirm-modal")).to_be_visible()
        page.click("#btn-merge-modal-preview")
        page.wait_for_timeout(500)

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 760})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            merge(page)
            first = server.app_state.active_tab_id
            if shown == "other":
                loc(".doc-tab", has_text="left.pdf").first.click()
                expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
                page.wait_for_timeout(500)
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            expect(page.frame_locator("#split-pane-frame").locator(".reader-page-item img").first).to_be_visible()
            page.wait_for_timeout(500)

            before = {tab: (item.doc_name, item.revision) for tab, item in server.app_state.tabs.items()}
            merge(page)
            now = {tab: (item.doc_name, item.revision) for tab, item in server.app_state.tabs.items()}
            assert len(now) == len(before) + 1 and {tab: now.get(tab) for tab in before} == before
            assert server.app_state.active_tab_id not in before and first in now
            # The two documents are still a pair, and the new one is beside them.
            expect(loc(".doc-tab-split-group")).to_have_count(1)
            expect(loc("#split-pane-frame")).not_to_be_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_opening_several_files_at_once_loads_every_page_from_its_own_tab(tmp_path):
    """The window still showed one document while the next was active already, so its pages were "not found"."""
    from playwright.sync_api import expect, sync_playwright

    paths = []
    for index in range(6):
        paths.append(tmp_path / f"file{index}.pdf")
        canvas = Canvas(str(paths[-1]), pagesize=(595, 842))
        for number in range(5):
            canvas.drawString(60, 700, f"File {index} page {number}")
            for line in range(200):
                canvas.line(50, 50 + line * 3, 500, 60 + line * 3)
            canvas.showPage()
        canvas.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(paths[0])
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1400, "height": 800})
            failed = []
            page.on("response", lambda r: failed.append(r.url) if r.status >= 400 and "/api/doc/page/" in r.url else None)
            page.goto(server.start())
            expect(page.locator("#splash-overlay")).to_be_hidden()
            expect(page.locator(".reader-page-item img").first).to_be_visible()

            # The next file is open, and the window has not heard of it yet.
            server.app_state.open_external_file(str(paths[1]))
            page.locator("#input-page-jump").fill("5")
            page.locator("#input-page-jump").press("Enter")
            page.wait_for_timeout(1200)
            assert not failed, failed
            expect(page.locator(".doc-tab.active")).to_contain_text("file0.pdf")

            for path in paths[1:]:
                state = server.app_state.open_external_file(str(path))
                server.app_state.emit_event("open", {"path": str(path), "already_open": bool(state.get("already_open"))})
                page.wait_for_timeout(230)
            expect(page.locator("#doc-tabs-strip .doc-tab-title")).to_have_count(6)
            expect(page.locator(".doc-tab.active")).to_contain_text("file5.pdf")
            page.wait_for_timeout(1500)
            assert not failed, failed
            expect(page.locator(".toast.error")).to_have_count(0)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_organize_view_works_from_the_keyboard(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    for name, count in (("left", 12), ("right", 4)):
        canvas = Canvas(str(tmp_path / f"{name}.pdf"), pagesize=(300, 400))
        for number in range(count):
            canvas.drawString(60, 300, f"{name} {number + 1}")
            canvas.showPage()
        canvas.save()
        server.app_state.open_in_new_tab(tmp_path / f"{name}.pdf")
    docs = {item.doc_name: item for item in server.app_state.tabs.values()}
    left, other = docs["left.pdf"], docs["right.pdf"]
    order = lambda doc: [page["page_index"] + 1 for page in doc.pages]
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 800})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            loc(".doc-tab", has_text="left.pdf").first.click()
            expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
            page.wait_for_timeout(500)
            page.click("#btn-toggle-organize")
            cards = loc("#organize-grid .org-card")
            expect(cards).to_have_count(12)

            def picked(where=loc):
                return where("#organize-grid .org-card").evaluate_all(
                    "cards => cards.flatMap((c, i) => c.classList.contains('selected') ? [i + 1] : [])")

            # Selecting: everything, nothing, one page, and a run of pages by key and by mouse.
            key("Control+a")
            assert picked() == list(range(1, 13))
            key("Delete")  # A document keeps at least one page, as with the button.
            page.wait_for_timeout(300)
            assert len(left.pages) == 12
            key("Escape")
            assert picked() == []
            key("ArrowRight")
            assert picked() == [1]
            key("ArrowRight")
            assert picked() == [2]
            key("Shift+ArrowRight")
            key("Shift+ArrowRight")
            assert picked() == [2, 3, 4]
            key("Shift+ArrowLeft")
            assert picked() == [2, 3]
            key("Home")
            columns = cards.evaluate_all("c => c.filter(x => x.offsetTop === c[0].offsetTop).length")
            key("ArrowDown")
            assert picked() == [columns + 1]
            key("ArrowUp")
            key("Space")
            assert picked() == []
            key("Space")
            assert picked() == [1]
            cards.nth(1).locator(".org-thumb").click()
            cards.nth(4).locator(".org-thumb").click(modifiers=["Shift"])
            assert picked() == [2, 3, 4, 5]
            # The keys still work with a check box in focus.
            cards.nth(6).locator(".org-check").click()
            assert picked() == [2, 3, 4, 5, 7]
            key("Control+a")
            assert len(picked()) == 12

            # Moving, turning and deleting, each of which can be undone.
            cards.nth(1).locator(".org-thumb").click()
            key("Shift+ArrowRight")
            key("Alt+ArrowLeft")
            key("Alt+ArrowLeft")  # Already first
            page.wait_for_timeout(700)
            assert order(left)[:4] == [2, 3, 1, 4] and picked() == [1, 2]
            key("Alt+ArrowRight")
            key("Alt+ArrowRight")
            page.wait_for_timeout(900)
            assert order(left)[:5] == [1, 4, 2, 3, 5] and picked() == [3, 4]
            key("Control+ArrowRight")
            page.wait_for_timeout(500)
            assert [p["rotation"] for p in left.pages[:5]] == [0, 0, 90, 90, 0]
            key("Control+ArrowLeft")
            page.wait_for_timeout(500)
            assert not any(p["rotation"] for p in left.pages)
            key("Delete")
            expect(cards).to_have_count(10)
            assert order(left)[:3] == [1, 4, 5]
            key("Control+z")
            expect(cards).to_have_count(12)

            # Typing in a field is not a command.
            cards.nth(0).locator(".org-thumb").click()
            loc("#input-page-jump").focus()
            key("Delete")
            page.wait_for_timeout(300)
            assert len(left.pages) == 12

            # In a split the keys belong to the side in use.
            page.click("#org-done")
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            page.click("#btn-toggle-organize")
            expect(right.locator("#organize-grid .org-card")).to_have_count(4)
            loc(".doc-tab-split-group.active .split-half-right").click()
            key("Control+a")
            page.wait_for_timeout(200)
            assert picked(right.locator) == [1, 2, 3, 4] and len(picked()) < 12
            right.locator("#organize-grid .org-thumb").nth(0).click()
            key("Alt+ArrowRight")
            page.wait_for_timeout(700)
            assert order(other) == [2, 1, 3, 4]
            loc(".doc-tab-split-group.active .split-half-right").click()
            key("Alt+ArrowRight")
            page.wait_for_timeout(700)
            assert order(other) == [2, 3, 1, 4]
            page.click("#btn-toggle-organize")
            loc(".doc-tab-split-group.active .split-half-left").click()

            # Enter opens the page, and the shortcuts are listed in the help.
            page.click("#btn-toggle-organize")
            cards.nth(2).locator(".org-thumb").click()
            key("Enter")
            expect(loc("#stage-reader")).to_be_visible()
            expect(loc("#input-page-jump")).to_have_value("3")
            key("Shift+F1")
            expect(loc("#shortcuts-dialog")).to_contain_text("往前／往後移一頁")
            if os.environ.get("FOLDPDF_SHOT"):
                page.wait_for_timeout(300)
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "keys.png")
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_drawn_objects_are_copied_moved_and_deleted_like_in_a_drawing_program(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    for name, size in (("left", (500, 700)), ("right", (1000, 1400))):
        canvas = Canvas(str(tmp_path / f"{name}.pdf"), pagesize=size)
        for number in range(2):
            canvas.drawString(60, 60, f"{name} {number + 1}")
            canvas.showPage()
        canvas.save()
        server.app_state.open_in_new_tab(tmp_path / f"{name}.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            loc(".doc-tab", has_text="left.pdf").first.click()
            expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
            page.wait_for_timeout(500)
            items = lambda: page.evaluate("FoldPDFEditor.annotationPayload()")
            layer = loc(".page-overlay-layer").first

            def at(x, y):  # The page moves down while a drawing tool shows its settings
                box = layer.bounding_box()
                return box["x"] + x * box["width"], box["y"] + y * box["width"]

            def drag(start, end, ctrl=False):
                page.mouse.move(*at(*start))
                if ctrl:
                    page.keyboard.down("Control")
                page.mouse.down()
                page.mouse.move(*at((start[0] + end[0]) / 2, (start[1] + end[1]) / 2))
                page.mouse.move(*at(*end))
                page.mouse.up()
                if ctrl:
                    page.keyboard.up("Control")

            left_of = lambda item: min(p[0] for p in item["points"]) if item.get("points") else item["nx"]
            tool = lambda name: loc(f'#edit-rail [data-canvas-tool="{name}"]').click()

            # With the tool still in hand: Ctrl pulls a copy out of the line, otherwise a new line is drawn.
            tool("line")
            drag((0.1, 0.1), (0.4, 0.1))
            assert len(items()) == 1
            drag((0.25, 0.1), (0.25, 0.2), ctrl=True)
            first, second = items()
            ys = sorted(item["points"][0][1] for item in (first, second))
            assert abs(ys[1] - ys[0] - 0.1 * 500 / 700) < 0.01
            assert all(abs(item["points"][1][0] - item["points"][0][0] - 0.3) < 0.01 for item in (first, second))
            assert first["color"] == second["color"] and first["stroke_width"] == second["stroke_width"]
            drag((0.6, 0.1), (0.9, 0.1))
            assert len(items()) == 3
            key("Control+z")
            key("Control+z")
            assert len(items()) == 1
            key("Control+y")
            assert len(items()) == 2

            # Right after drawing, copy and paste. The copy lies beside its original and can be moved at once.
            tool("highlight")
            drag((0.1, 0.4), (0.3, 0.45))
            key("Control+c")
            expect(loc(".toast", has_text="已複製「螢光筆」").first).to_be_visible()
            key("Control+v")
            key("Control+v")
            marks = [item for item in items() if item["type"] == "highlight"]
            assert len(marks) == 3 and marks[0]["nx"] < marks[1]["nx"] < marks[2]["nx"]
            assert page.evaluate("FoldPDFEditor.getMode()") == ""
            expect(loc(".shape-frame")).to_have_count(1)
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "objects.png")
            before = marks[2]["nx"]
            for _ in range(3):
                key("ArrowRight")
            assert abs([i for i in items() if i["type"] == "highlight"][2]["nx"] - before - 3 / 500) < 1e-6
            key("Control+z")
            assert abs([i for i in items() if i["type"] == "highlight"][2]["nx"] - before) < 1e-6

            # In selection mode a click takes a thin line, a drag moves it, and Ctrl pulls out a copy.
            count = len(items())
            drag((0.2, 0.1), (0.3, 0.13))
            assert len(items()) == count
            assert any(abs(left_of(item) - 0.2) < 0.01 for item in items() if item["type"] == "ink")
            drag((0.25, 0.13), (0.25, 0.3), ctrl=True)
            assert len(items()) == count + 1
            key("Delete")
            assert len(items()) == count
            page.mouse.click(*at(0.7, 0.7))
            expect(loc(".shape-frame")).to_have_count(0)
            key("Delete")
            assert len(items()) == count

            # Cut, and paste on the next page.
            page.mouse.click(*at(0.3, 0.13))
            expect(loc(".shape-frame")).to_have_count(1)
            key("Control+x")
            assert len(items()) == count - 1
            loc("#input-page-jump").fill("2")
            loc("#input-page-jump").press("Enter")
            page.wait_for_timeout(900)
            page.evaluate("document.activeElement.blur()")
            key("Control+v")
            assert [item["page_index"] for item in items()].count(1) == 1

            # In a split it goes to the other document, at the same size on paper.
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            page.wait_for_timeout(500)
            loc(".doc-tab-split-group.active .split-half-right").click()
            key("Control+v")
            page.wait_for_timeout(400)
            pasted = page.frame(url=re.compile("split=1")).evaluate("FoldPDFEditor.annotationPayload()")
            assert len(pasted) == 1 and pasted[0]["type"] == "ink"
            assert abs(pasted[0]["points"][1][0] - pasted[0]["points"][0][0] - 0.15) < 0.01
            key("Delete")
            page.wait_for_timeout(200)
            assert not page.frame(url=re.compile("split=1")).evaluate("FoldPDFEditor.annotationPayload()")
            assert len(items()) == count
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_drawn_lines_and_shapes_can_be_resized(tmp_path):
    import math

    from playwright.sync_api import expect, sync_playwright

    source = tmp_path / "page.pdf"
    canvas = Canvas(str(source), pagesize=(500, 700))
    canvas.drawString(60, 60, "page")
    canvas.showPage()
    canvas.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 1500})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-page-item img").first).to_be_visible()
            layer = loc(".page-overlay-layer").first
            last = lambda: page.evaluate("FoldPDFEditor.annotationPayload()")[-1]
            count = lambda: len(page.evaluate("FoldPDFEditor.annotationPayload()"))

            def at(x, y):  # In points on the page
                box = layer.bounding_box()
                return box["x"] + x / 500 * box["width"], box["y"] + y / 700 * box["height"]

            def drag(start, end, keys=()):
                page.mouse.move(*start)
                page.mouse.down()
                for name in keys:
                    page.keyboard.down(name)
                page.mouse.move((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
                page.mouse.move(*end)
                page.mouse.up()
                for name in keys:
                    page.keyboard.up(name)

            def grip(name, end, keys=()):
                box = loc(f'.shape-grip[data-grip="{name}"]').bounding_box()
                x, y = at(*end)
                if name not in ("start", "end"):  # The frame lies a little outside the shape
                    x += 5.75 * (("e" in name) - ("w" in name))
                    y += 5.75 * (("s" in name) - ("n" in name))
                drag((box["x"] + box["width"] / 2, box["y"] + box["height"] / 2), (x, y), keys)

            def draw(tool, start, end):
                loc(f'#edit-rail [data-canvas-tool="{tool}"]').click()
                drag(at(*start), at(*end))
                expect(loc(".shape-grip:not([data-grip=\"bend\"])")).to_have_count(0)  # The next line may start at the end of this one
                key("Escape")

            near = lambda got, want, by=1.5: all(abs(a - b) <= by for a, b in zip(got, want))
            box_of = lambda item: (item["nx"] * 500, item["ny"] * 700, (item["nx"] + item["nw"]) * 500, (item["ny"] + item["nh"]) * 700)
            ends = lambda item: [c * size for p in item["points"][:2] for c, size in zip(p, (500, 700))]

            # A rectangle: a corner, a side, in proportion, across the opposite side and off the page.
            draw("rect", (100, 100), (200, 150))
            expect(loc(".shape-grip")).to_have_count(8)
            grip("se", (260, 210))
            assert near(box_of(last()), (100, 100, 260, 210))
            grip("w", (60, 400))
            assert near(box_of(last()), (60, 100, 260, 210))
            grip("se", (360, 215), ["Shift"])
            x0, y0, x1, y1 = box_of(last())
            assert near((x0, y0, x1), (60, 100, 360)) and abs((x1 - x0) / (y1 - y0) - 200 / 110) < 0.02
            grip("se", (30, 40))
            x0, y0, x1, y1 = box_of(last())
            assert near((x0, y0), (60, 100)) and 3 < x1 - x0 < 6 and 3 < y1 - y0 < 6
            key("Control+z")
            grip("ne", (490, -80))
            assert near(box_of(last()), (60, 0, 490, y0 + 165), 2)
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "size1.png")
            # At the top of the page the button to delete is below.
            assert loc(".shape-frame .draft-del-btn").bounding_box()["y"] > loc(".shape-frame").bounding_box()["y"] + 100
            key("Control+z")
            assert count() == 1

            # A line and an arrow: each end goes where it is dragged, and Shift keeps a clean direction.
            draw("line", (100, 300), (200, 300))
            expect(loc(".shape-grip")).to_have_count(3)  # Both ends, and the node to bend it
            grip("end", (300, 380))
            assert near(ends(last()), (100, 300, 300, 380))
            grip("start", (80, 370), ["Shift"])
            x0, y0, x1, y1 = ends(last())
            assert near((x1, y1), (300, 380)) and abs(y0 - y1) < 0.01 and x0 < 90
            draw("arrow", (100, 450), (200, 450))
            grip("end", (200, 550))
            points = [(x * 500, y * 700) for x, y in last()["points"]]
            assert near(points[0] + points[1], (100, 450, 200, 550)) and points[1] == points[3]
            # The head was drawn anew: both wings lie behind the tip, at the same distance.
            wings = [math.dist(points[1], points[i]) for i in (2, 4)]
            assert abs(wings[0] - wings[1]) < 0.01 and 5 < wings[0] < 40
            assert all(points[i][0] < 200 and points[i][1] < 550 for i in (2, 4))
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "size2.png")
            key("Control+z")
            assert near(ends(last()), (100, 450, 200, 450))

            # A stroke of the pen keeps its form, and a flat highlight has room for its side grips.
            draw("ink", (300, 450), (400, 500))
            stroke = last()["points"]
            grip("se", (450, 550))
            grown = last()["points"]
            assert len(grown) == len(stroke) and near((grown[-1][0] * 500, grown[-1][1] * 700), (450, 550))
            assert near((grown[0][0] * 500, grown[0][1] * 700), (300, 450))
            draw("highlight", (100, 600), (200, 609))
            expect(loc('.shape-grip[data-grip="se"]')).to_have_count(0)
            grip("e", (320, 604.5))
            assert near(box_of(last()), (100, 600, 320, 609))

            # The settings of the tool list are within reach below the list.
            page.click("#btn-customize-rail")
            expect(loc("#tools-dialog")).to_be_visible()
            rows = loc("#custom-tools-list .work-row")
            assert rows.count() == loc("#tool-rail-list .rail-item").count() == loc("#custom-tools-list .rail-ico svg").count()
            shape = "node => node.querySelector('.rail-ico').innerHTML"
            assert rows.filter(has_text="浮水印").evaluate(shape) == loc('#tool-rail-list [data-open-drawer="watermark"]').evaluate(shape)
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "tools.png")
            loc("#tools-dialog").get_by_text("浮水印", exact=True).click()
            page.click("#tools-save")
            expect(loc('#tool-rail-list [data-open-drawer="watermark"]')).to_be_hidden()
            expect(loc('#tool-rail-list [data-open-drawer="scan"]')).to_be_visible()

            # What was resized is what gets saved. It stays selected, so the work goes on.
            with page.expect_download() as saved:
                key("Control+s")
            assert saved.value.suggested_filename.endswith(".pdf")
            expect(loc(".shape-frame")).to_have_count(1)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_selected_objects_change_their_style_and_pictures_are_pasted(tmp_path):
    import math

    import numpy as np
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.mono_ops import _Renderer

    server = FoldPDFServer()
    for name in ("left", "right"):
        canvas = Canvas(str(tmp_path / f"{name}.pdf"), pagesize=(500, 700))
        canvas.drawString(60, 60, name)
        canvas.showPage()
        canvas.save()
        server.app_state.open_in_new_tab(tmp_path / f"{name}.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            context = browser.new_context(viewport={"width": 1400, "height": 1300})
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            address = server.start()
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page.goto(address)
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            loc(".doc-tab", has_text="left.pdf").first.click()
            expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
            page.wait_for_timeout(500)
            items = lambda: page.evaluate("FoldPDFEditor.annotationPayload()")
            layer, bar = loc(".page-overlay-layer").first, loc("#editor-floating-bar")

            def at(x, y):
                box = layer.bounding_box()
                return box["x"] + x / 500 * box["width"], box["y"] + y / 700 * box["height"]

            def draw(tool, start, end):
                loc(f'#edit-rail [data-canvas-tool="{tool}"]').click()
                page.mouse.move(*at(*start))
                page.mouse.down()
                page.mouse.move(*at(*end))
                page.mouse.up()
                key("Escape")

            def click(x, y):
                page.mouse.click(*at(x, y))

            draw("arrow", (100, 200), (250, 200))
            draw("rect", (100, 300), (250, 400))
            click(400, 470)
            expect(bar).to_be_hidden()

            # The settings show what the object has, and lie over the page so that nothing moves.
            still = layer.bounding_box()
            click(170, 200)
            expect(bar).to_be_visible()
            assert layer.bounding_box() == still
            expect(loc("#editor-mode-pill")).to_have_text("箭頭")
            head = lambda item: math.dist([item["points"][3][0] * 500, item["points"][3][1] * 700],
                                          [item["points"][2][0] * 500, item["points"][2][1] * 700])
            before = items()[0]
            loc("#brush-width").fill("6")
            loc("#brush-width").press("Tab")
            loc("#ann-color").fill("#1255aa")
            loc("#brush-pattern").select_option("dash")
            loc("#brush-opacity").fill("50")
            arrow, other = items()
            assert (arrow["stroke_width"], arrow["color"], arrow["dashed"], arrow["opacity"]) == (6, "#1255aa", True, 0.5)
            assert head(arrow) > head(before) * 1.5 and arrow["points"][:2] == before["points"][:2]
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "style.png")

            # Another object keeps its own, and is shown with its own.
            click(100, 350)
            expect(loc("#editor-mode-pill")).to_have_text("矩形")
            assert items()[1] == other and loc("#ann-color").input_value() == other["color"].lower()
            assert not other["dashed"] and loc("#brush-pattern").input_value() == "solid"
            click(400, 470)

            # Dragging through colors is one step to undo.
            click(170, 200)
            loc("#ann-color").evaluate("""el => { for (const c of ["#110000", "#220000", "#330000"]) {
                el.value = c; el.dispatchEvent(new Event("input", { bubbles: true })); }
                el.dispatchEvent(new Event("change", { bubbles: true })); }""")
            assert items()[0]["color"] == "#330000"
            key("Control+z")
            assert items()[0]["color"] == "#1255aa"
            expect(loc("#ann-color")).to_have_value("#1255aa")

            # The next line is drawn with the settings of the tool, not with those of this object.
            draw("line", (300, 200), (400, 200))
            line = items()[-1]
            assert (line["stroke_width"], line["dashed"], line["opacity"]) == (2, False, 1) and line["color"] != "#1255aa"
            key("Delete")

            # An object near the top is not covered by its settings.
            draw("highlight", (100, 10), (300, 25))
            expect(bar).to_have_class(re.compile("at-bottom"))
            expect(loc("#brush-settings")).to_be_hidden()
            click(400, 470)

            # A picture copied elsewhere comes in at a fitting size, in view, and can be moved.
            picture = """async ([w, h]) => {
                const c = Object.assign(document.createElement("canvas"), { width: w, height: h });
                const g = c.getContext("2d"); g.fillStyle = "#c03030"; g.fillRect(0, 0, w, h);
                const blob = await new Promise(done => c.toBlob(done, "image/png"));
                await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]); }"""
            images = loc(".overlay-draft-item img")
            page.evaluate(picture, [200, 100])
            key("Control+v")
            expect(images).to_have_count(1)
            shot = items()[-1]
            size = images.first.bounding_box()
            assert shot["type"] == "image" and abs(size["width"] - 200) < 2.5 and abs(size["height"] - 100) < 2.5
            area = shot["nw"] * shot["nh"] * 1000 * 1400
            assert 0.2 < shot["nx"] < 0.6 and 0.1 < shot["ny"] < 0.8
            key("Control+v")
            expect(images).to_have_count(2)
            assert items()[-1]["ny"] >= shot["ny"] + shot["nh"]  # Below the first one
            page.evaluate(picture, [3000, 1000])
            key("Control+v")
            expect(images).to_have_count(3)
            assert abs(items()[-1]["nw"] - 0.88) < 0.01  # Between the margins
            key("Delete")
            expect(images).to_have_count(2)

            # What was copied last is what is pasted: an object here, or a picture from elsewhere.
            click(100, 350)
            key("Control+c")
            click(400, 470)
            key("Control+v")
            assert items()[-1]["type"] == "rect"
            page.evaluate(picture, [80, 80])
            key("Control+v")
            expect(images).to_have_count(3)
            assert items()[-1]["type"] == "image"
            count = len(items())
            page.evaluate("navigator.clipboard.writeText('text')")
            key("Control+v")
            loc("#input-page-jump").focus()
            page.evaluate(picture, [80, 80])
            key("Control+v")
            page.wait_for_timeout(300)
            assert len(items()) == count

            # The menu of the page pastes where it was opened, whichever was copied last.
            page.evaluate("document.activeElement.blur()")

            def paste_from_menu(x, y):
                page.mouse.click(*at(x, y), button="right")
                loc("#pdf-context-menu .ctx-item", has_text="貼上").click()

            page.evaluate(picture, [80, 40])
            paste_from_menu(300, 150)
            expect(images).to_have_count(4)
            put = items()[-1]
            assert put["type"] == "image" and abs((put["nx"] + put["nw"] / 2) * 500 - 300) < 2 and abs((put["ny"] + put["nh"] / 2) * 700 - 150) < 2
            key("Delete")
            click(100, 350)
            key("Control+c")
            paste_from_menu(350, 250)
            page.wait_for_timeout(300)
            put = items()[-1]
            assert put["type"] == "rect" and abs((put["nx"] + put["nw"] / 2) * 500 - 350) < 2 and abs((put["ny"] + put["nh"] / 2) * 700 - 250) < 2
            key("Delete")
            assert len(items()) == count
            page.evaluate(picture, [80, 80])

            # In a split it goes to the side in use, also when the keys are pressed in the main window.
            page.evaluate("document.activeElement.blur()")
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            page.wait_for_timeout(500)
            loc(".doc-tab-split-group.active .split-half-right").click()
            key("Control+v")
            expect(right.locator(".overlay-draft-item img")).to_have_count(1)
            assert len(items()) == count

            # And it is in the file.
            loc(".doc-tab-split-group.active .split-half-left").click()
            with page.expect_download() as saved:
                key("Control+s")
            saved.value.save_as(tmp_path / "saved.pdf")
            renderer = _Renderer((tmp_path / "saved.pdf").read_bytes())
            pixels = np.asarray(renderer.draw(0, longest=1400).convert("RGB")).astype(int)
            renderer.close()
            red = (abs(pixels - [192, 48, 48]).max(axis=2) < 12).sum()
            assert red > area * 0.9
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
@pytest.mark.parametrize("scale", [1, 1.25, 1.5])
def test_a_pasted_screenshot_is_as_large_as_on_the_screen(tmp_path, scale):
    import base64

    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    canvas = Canvas(str(tmp_path / "page.pdf"), pagesize=(500, 700))
    canvas.setFont("Helvetica-Bold", 30)
    canvas.drawString(60, 600, "Screenshot")
    canvas.showPage()
    canvas.save()
    server.app_state.open_in_new_tab(tmp_path / "page.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            context = browser.new_context(viewport={"width": 1400, "height": 900}, device_scale_factor=scale)
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page = context.new_page()
            page.goto(server.start())
            expect(page.locator("#splash-overlay")).to_be_hidden()
            page.locator(".doc-tab", has_text="page.pdf").first.click()
            layer = page.locator(".page-overlay-layer").first
            images = page.locator(".overlay-draft-item img")
            for count, zoom in enumerate(("fit-page", "fit-width"), 1):
                page.locator("#zoom-select").select_option(zoom)
                page.wait_for_timeout(600)
                box = layer.bounding_box()
                clip = {"x": round(box["x"] + 20), "y": round(box["y"] + 60), "width": 240, "height": 120}
                shot = base64.b64encode(page.screenshot(clip=clip, scale="device")).decode()
                page.evaluate("""async (data) => {
                    const blob = await (await fetch("data:image/png;base64," + data)).blob();
                    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]); }""", shot)
                page.keyboard.press("Control+v")
                expect(images).to_have_count(count)
                pasted = images.last.bounding_box()
                assert abs(pasted["width"] - 240) < 2.5 and abs(pasted["height"] - 120) < 2.5, (zoom, pasted)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_part_of_a_page_is_captured_as_picture_and_as_text(tmp_path):
    import base64
    import io

    from PIL import Image
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    for name in ("left", "right"):
        canvas = Canvas(str(tmp_path / f"{name}.pdf"), pagesize=(500, 700))
        canvas.setFont("Helvetica-Bold", 24)
        canvas.drawString(110, 560, f"Capture {name} 2026")
        canvas.setFillColorRGB(.1, .6, .2)
        canvas.rect(100, 400, 100, 60, stroke=0, fill=1)
        canvas.showPage()
        canvas.save()
        server.app_state.open_in_new_tab(tmp_path / f"{name}.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            context = browser.new_context(viewport={"width": 1400, "height": 1000}, accept_downloads=True)
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            loc(".doc-tab", has_text="left.pdf").first.click()
            expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
            page.wait_for_timeout(500)
            assert [name.strip() for name in loc("#edit-rail button").all_inner_texts()][-3:] == ["圖片", "截圖", "簽名"]
            tool, bar, frame = loc('#edit-rail [data-canvas-tool="capture"]'), loc("#capture-bar"), loc(".capture-frame")

            def at(x, y, layer):
                box = layer.bounding_box()
                return box["x"] + x / 500 * box["width"], box["y"] + y / 700 * box["height"]

            def drag(start, end, layer=None):
                layer = layer or loc(".page-overlay-layer").first
                page.mouse.move(*at(*start, layer))
                page.mouse.down()
                page.mouse.move(*at(*end, layer), steps=3)
                page.mouse.up()

            def copied():
                data = page.evaluate("""async () => {
                    const [item] = await navigator.clipboard.read();
                    const blob = await item.getType("image/png");
                    return new Promise(done => { const r = new FileReader(); r.onload = () => done(r.result.split(",")[1]); r.readAsDataURL(blob); }); }""")
                return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")

            near = lambda pixel, color: all(abs(a - b) < 14 for a, b in zip(pixel, color))
            green = (26, 153, 51)

            # The frame can be drawn over anything, moved, and pulled larger.
            loc('#edit-rail [data-canvas-tool="rect"]').click()
            drag((120, 250), (180, 290))
            tool.click()
            expect(tool).to_have_attribute("aria-pressed", "true")
            drag((130, 255), (180, 280))
            expect(bar).to_be_visible()
            under, box = bar.bounding_box(), frame.bounding_box()
            assert under["y"] >= box["y"] + box["height"]
            drag((150, 265), (120, 250))
            grip = loc('.capture-grip[data-grip="se"]').bounding_box()
            page.mouse.move(grip["x"] + 7, grip["y"] + 7)
            page.mouse.down()
            page.mouse.move(*at(200, 300, loc(".page-overlay-layer").first))
            page.mouse.up()
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "capture.png")
            assert page.evaluate("FoldPDFEditor.annotationPayload().length") == 1

            # The picture has the area alone, without frame or shade, and with what was drawn and not saved.
            key("Enter")
            expect(loc(".toast", has_text="已複製截圖").first).to_be_visible()
            expect(bar).to_be_hidden()
            expect(frame).to_have_count(0)
            shot = copied()
            assert abs(shot.width / shot.height - 100 / 60) < 0.03 and shot.width >= 100 * 200 / 72 - 3
            assert near(shot.getpixel((shot.width - 4, shot.height // 2)), green)
            assert near(shot.getpixel((shot.width // 2, 6)), green)
            assert near(shot.getpixel((round(shot.width * .2), shot.height // 2)), (0, 105, 95))

            # Pasted back it has its own size, although it has more pixels than the screen.
            key("Control+v")
            image = loc(".overlay-draft-item img")
            expect(image).to_have_count(1)
            assert abs(page.evaluate("FoldPDFEditor.annotationPayload().at(-1).nw") * 500 - 100) < 2
            key("Delete")

            # Esc and a click without a drag leave nothing behind.
            tool.click()
            drag((100, 100), (200, 200))
            key("Escape")
            expect(bar).to_be_hidden()
            expect(frame).to_have_count(0)
            expect(tool).to_have_attribute("aria-pressed", "false")
            tool.click()
            drag((100, 100), (100, 100))
            expect(frame).to_have_count(0)

            # The buttons stay in view for a frame down to the lower edge.
            drag((50, 100), (450, 420))
            view, shown = loc("#reader-scroll").bounding_box(), bar.bounding_box()
            assert view["y"] < shown["y"] and shown["y"] + shown["height"] < view["y"] + view["height"]
            with page.expect_download() as saved:
                bar.get_by_role("button", name="存成圖片").click()
            assert saved.value.suggested_filename == "left_第1頁_截圖.png"
            saved.value.save_as(tmp_path / "saved.png")
            with Image.open(tmp_path / "saved.png") as picture:
                assert abs(picture.width / picture.height - 400 / 320) < 0.02

            tool.click()
            drag((100, 100), (440, 160))
            bar.get_by_role("button", name="辨識文字").click()
            expect(loc("#capture-text-dialog")).to_be_visible(timeout=60000)
            assert re.fullmatch(r"Capture.*left.*2026", loc("#capture-text").input_value())
            loc("#capture-text-copy").click()
            assert "2026" in page.evaluate("navigator.clipboard.readText()")

            # The other side of a split has it as well, from the same button.
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            page.wait_for_timeout(500)
            loc(".doc-tab-split-group.active .split-half-right").click()
            tool.click()
            drag((100, 240), (200, 300), right.locator(".page-overlay-layer").first)
            expect(right.locator("#capture-bar")).to_be_visible()
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "capture2.png")
            key("Control+c")
            expect(right.locator(".capture-frame")).to_have_count(0)
            page.wait_for_timeout(300)
            shot = page.frames[-1].evaluate("""async () => { window.focus();
                const [item] = await navigator.clipboard.read(); const map = await createImageBitmap(await item.getType("image/png"));
                return map.width / map.height; }""")
            assert abs(shot - 100 / 60) < 0.03
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_eraser_takes_what_its_circle_touches(tmp_path):
    """A thin line had to be hit exactly."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    canvas = Canvas(str(tmp_path / "page.pdf"), pagesize=(500, 700))
    canvas.showPage()
    canvas.save()
    server.app_state.open_in_new_tab(tmp_path / "page.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            context = browser.new_context(viewport={"width": 1300, "height": 1000})
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-page-item img").first).to_be_visible()
            layer = loc(".page-overlay-layer").first
            tool = lambda name: (loc(f'#edit-rail [data-canvas-tool="{name}"]').click(), page.wait_for_timeout(250))
            count = lambda: page.evaluate("FoldPDFEditor.annotationPayload().length")

            def drag(start, end, steps=3):
                box = layer.bounding_box()
                page.mouse.move(box["x"] + start[0], box["y"] + start[1])
                page.mouse.down()
                page.mouse.move(box["x"] + end[0], box["y"] + end[1], steps=steps)
                page.mouse.up()

            def click(x, y):
                box = layer.bounding_box()
                page.mouse.move(box["x"] + x, box["y"] + y)
                page.mouse.click(box["x"] + x, box["y"] + y)

            tool("line")
            for y in (100, 150, 200):
                drag((100, y), (400, y))
            tool("rect")
            drag((100, 300), (400, 460))
            tool("ellipse")
            drag((500, 300), (700, 460))
            tool("eraser")
            assert count() == 5
            assert "r='14'" in layer.evaluate("el => decodeURIComponent(getComputedStyle(el).cursor)")

            # Near is enough, and shows what would go. Further away nothing happens.
            box = layer.bounding_box()
            page.mouse.move(box["x"] + 250, box["y"] + 111)
            expect(loc(".to-erase")).to_have_count(1)
            click(250, 125)
            click(250, 380)
            click(600, 380)
            assert count() == 5
            expect(loc(".to-erase")).to_have_count(0)
            click(250, 111)
            assert count() == 4
            key("Control+z")
            assert count() == 5

            # A quick sweep takes all it passes, and is one step to undo.
            drag((250, 80), (250, 230), steps=1)
            assert count() == 2
            key("Control+z")
            assert count() == 5
            click(250, 311)
            click(510, 380)
            assert count() == 3

            # A pasted picture goes with a click, but not when a line on it is erased or the eraser is swept across.
            page.evaluate("""async () => {
                const c = Object.assign(document.createElement("canvas"), { width: 300, height: 200 });
                c.getContext("2d").fillRect(0, 0, 300, 200);
                const blob = await new Promise(done => c.toBlob(done, "image/png"));
                await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]); }""")
            key("Control+v")
            image = loc(".overlay-draft-item.kind-image")
            expect(image).to_have_count(1)
            key("Escape")
            box, put = layer.bounding_box(), image.bounding_box()
            x, y = put["x"] - box["x"], put["y"] - box["y"]
            tool("line")
            drag((x + 50, y + 60), (x + 250, y + 60))
            tool("eraser")
            assert count() == 5
            drag((x + 60, y + 120), (x + 240, y + 120))
            assert count() == 5
            click(x + 150, y + 68)
            assert count() == 4
            expect(image).to_have_count(1)
            box = layer.bounding_box()
            page.mouse.move(box["x"] + x + 150, box["y"] + y + 120)
            expect(loc(".overlay-draft-item.to-erase")).to_have_count(1)
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "eraser.png")
            click(x + 150, y + 120)
            expect(image).to_have_count(0)
            assert count() == 3
            key("Control+z")
            expect(image).to_have_count(1)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_and_extract_save_without_a_zip(tmp_path):
    import pikepdf
    from playwright.sync_api import expect, sync_playwright

    canvas = Canvas(str(tmp_path / "report.pdf"), pagesize=(500, 700))
    for number in range(3):
        canvas.drawString(60, 600, f"Page {number + 1}")
        canvas.showPage()
    canvas.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(tmp_path / "report.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_context(viewport={"width": 1300, "height": 900}, accept_downloads=True).new_page()
            errors, saved = [], []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("download", saved.append)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click("#tab-tools")
            page.click('#tools-hub-grid [data-open-drawer="split"]')

            # Without the dialogs of Windows: one download for each file.
            loc("#split-task").get_by_text("抽取成一份").click()
            expect(loc("#btn-save-extract")).to_be_disabled()
            loc("#split-ranges").fill("1, 3")
            with page.expect_download() as extracted:
                page.click("#btn-save-extract")
            assert extracted.value.suggested_filename == "report_抽取頁面.pdf"
            assert len(pikepdf.open(extracted.value.path()).pages) == 2
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(1)
            loc("#split-task").get_by_text("拆成多份").click()
            loc("#btn-split-all").click()
            expect(loc("#split-ranges")).to_have_value("1-3")
            expect(loc("#split-folder-options")).to_be_hidden()
            saved.clear()
            page.click("#btn-run-split-files")
            expect(loc("#split-result-box")).to_have_text("已拆分為 3 份 PDF，已開始下載。")
            page.wait_for_timeout(1500)
            assert [d.suggested_filename for d in saved] == [f"report_第{n}頁.pdf" for n in (1, 2, 3)]

            # In the program: into a folder, which can be opened from here.
            (tmp_path / "out").mkdir()
            server.app_state.native_dialogs["open_folder"] = lambda: str(tmp_path / "out")
            page.reload()
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click("#tab-tools")
            page.click('#tools-hub-grid [data-open-drawer="split"]')
            loc("#split-every-n").fill("2")
            page.click("#btn-run-split-files")
            expect(loc("#split-result-box")).to_contain_text("已拆分為 2 份 PDF，存到：")
            assert len(list((tmp_path / "out" / "report_拆分結果").iterdir())) == 2
            with page.expect_response("**/api/batch/open_output_dir") as opened:
                page.click("#btn-open-split-folder")
            assert opened.value.ok
            loc("#split-ranges").fill("2-3")
            loc("#split-folder-name").fill("給客戶")
            page.click("#btn-run-split-files")
            expect(loc("#split-result-box")).to_contain_text("給客戶")
            assert [p.name for p in (tmp_path / "out" / "給客戶").iterdir()] == ["report_第2-3頁.pdf"]
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "split.png")
            loc("#split-new-folder").uncheck()
            expect(loc("#split-folder-field")).to_be_hidden()
            page.click("#btn-run-split-files")
            expect(loc("#split-result-box")).not_to_contain_text("給客戶")
            assert (tmp_path / "out" / "report_第2-3頁.pdf").is_file()
            page.click("#btn-run-split-n")
            expect(loc("#btn-save-split-zip")).to_be_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_a_long_recent_list_scrolls(tmp_path):
    """The end of the list was cut off, without a scroll bar."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    workspace = server.app_state.workspace
    for number in range(20):
        path = tmp_path / f"file{number:02d}.pdf"
        path.write_bytes(b"%PDF-1.4")
        workspace.remember(str(path))
        workspace.update_recent("pin", workspace.recent[0]["id"]) if number < 10 else None
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1100, "height": 600})
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            rows = loc("#recent-list .home-recent-row")
            assert rows.count() >= 12
            heading, box = loc("#home-recent-cols"), loc("#recent-section").bounding_box()
            top = heading.bounding_box()
            assert rows.last.bounding_box()["y"] > box["y"] + box["height"]
            page.mouse.move(500, 400)
            page.mouse.wheel(0, 5000)
            page.wait_for_timeout(400)
            last = rows.last.bounding_box()
            assert last["y"] + last["height"] <= box["y"] + box["height"] + 1
            assert heading.bounding_box() == top
            ends = "(el) => el.lastElementChild.getBoundingClientRect().right"
            assert abs(heading.evaluate(ends) - rows.last.evaluate(ends)) < 1
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "home.png")

            # A short list takes no more room than it needs.
            loc("#home-recent-search").fill("file19")
            expect(loc("#recent-list .home-recent-row:visible")).to_have_count(1)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="set FOLDPDF_BROWSER_TEST=1 to run browser workflow")
def test_a_mark_over_one_word_stays_readable(tmp_path):
    """The label of a mark ran out of a short word and over the lines around it."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    canvas = Canvas(str(tmp_path / "page.pdf"), pagesize=(500, 700))
    canvas.setFont("Helvetica", 14)
    canvas.drawString(60, 600, "USD 1200")
    canvas.showPage()
    canvas.save()
    server.app_state.open_in_new_tab(tmp_path / "page.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-page-item img").first).to_be_visible()
            page.click('#tool-rail-list [data-open-drawer="redact"]')
            page.fill("#redact-search-input", "USD")
            page.click("#btn-redact-search")
            mark = loc(".kind-redact")
            expect(mark).to_have_count(1)
            expect(mark).to_have_attribute("title", "待永久塗黑")
            expect(mark).not_to_contain_text("待永久塗黑")

            page.click("#btn-start-redact-draw")
            box = loc(".page-overlay-layer").first.bounding_box()
            page.mouse.move(box["x"] + 60, box["y"] + 300)
            page.mouse.down()
            page.mouse.move(box["x"] + 300, box["y"] + 360, steps=3)
            page.mouse.up()
            expect(mark).to_have_count(2)
            expect(mark.last).to_contain_text("待永久塗黑")
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="set FOLDPDF_BROWSER_TEST=1 to run browser workflow")
def test_what_was_just_drawn_follows_the_settings_of_its_tool(tmp_path):
    """With the frame still around it, a change of the line pattern did nothing until the tool was put down."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    canvas = Canvas(str(tmp_path / "page.pdf"), pagesize=(500, 700))
    canvas.showPage()
    canvas.save()
    server.app_state.open_in_new_tab(tmp_path / "page.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 1000})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-page-item img").first).to_be_visible()
            items = lambda: page.evaluate("FoldPDFEditor.annotationPayload()")

            def draw(y):
                box = loc(".page-overlay-layer").first.bounding_box()
                page.mouse.move(box["x"] + 60, box["y"] + y)
                page.mouse.down()
                page.mouse.move(box["x"] + 300, box["y"] + y + 30, steps=4)
                page.mouse.up()

            for i, tool in enumerate(("ink", "underline", "line", "arrow", "rect", "ellipse")):
                button = loc(f'#edit-rail [data-canvas-tool="{tool}"]')
                button.click()
                loc("#brush-pattern").select_option("solid")
                draw(60 + i * 70)
                assert len(items()) == i + 1 and not items()[-1]["dashed"]
                before = items()
                loc("#brush-pattern").select_option("dash")
                assert items()[-1]["dashed"], tool
                loc("#brush-width").fill("5")
                loc("#ann-color").fill("#1255aa")
                assert (items()[-1]["stroke_width"], items()[-1]["color"]) == (5, "#1255aa")
                loc("#brush-pattern").select_option("solid")
                assert not items()[-1]["dashed"] and items()[:-1] == before[:-1]
                loc("#brush-width").fill("2")
                expect(button).to_have_class(re.compile("active"))

            # Picking a tool up leaves what is there alone, and the next line has the chosen pattern.
            before = items()
            loc('#edit-rail [data-canvas-tool="line"]').click()
            loc("#brush-pattern").select_option("dash")
            assert items() == before
            draw(520)
            assert items()[-1]["dashed"]

            # One change is one step back.
            loc("#brush-pattern").select_option("solid")
            assert not items()[-1]["dashed"]
            page.keyboard.press("Control+z")
            assert len(items()) == 7 and items()[-1]["dashed"]
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="set FOLDPDF_BROWSER_TEST=1 to run browser workflow")
def test_lines_and_arrows_bend_at_the_node_in_their_middle(tmp_path):
    import math

    import numpy as np
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.mono_ops import _Renderer

    server = FoldPDFServer()
    canvas = Canvas(str(tmp_path / "page.pdf"), pagesize=(500, 700))
    canvas.showPage()
    canvas.save()
    server.app_state.open_in_new_tab(tmp_path / "page.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            context = browser.new_context(viewport={"width": 1400, "height": 1300})
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-page-item img").first).to_be_visible()
            layer = loc(".page-overlay-layer").first
            grip = lambda name: loc(f'.shape-grip[data-grip="{name}"]')

            def items():
                return [{**item, "points": [(x * 500, y * 700) for x, y in item["points"]],
                         "bend": item.get("bend") and (item["bend"][0] * 500, item["bend"][1] * 700)}
                        for item in page.evaluate("FoldPDFEditor.annotationPayload()")]

            def at(x, y):
                box = layer.bounding_box()
                return box["x"] + x / 500 * box["width"], box["y"] + y / 700 * box["height"]

            def drag(start, end):
                page.mouse.move(*start)
                page.mouse.down()
                page.mouse.move((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
                page.mouse.move(*end)
                page.mouse.up()

            def pull(name, x, y):
                box = grip(name).bounding_box()
                drag((box["x"] + box["width"] / 2, box["y"] + box["height"] / 2), at(x, y))

            near = lambda a, b, by=2: math.dist(a, b) <= by

            # Right after drawing, with the tool still in hand, only the node is offered.
            loc('#edit-rail [data-canvas-tool="arrow"]').click()
            drag(at(100, 300), at(400, 300))
            expect(grip("bend")).to_be_visible()
            expect(grip("end")).to_have_count(0)
            straight = items()[0]["points"]
            pull("bend", 250, 200)
            assert len(items()) == 1
            arrow = items()[0]
            middle = arrow["points"][16]
            assert near(arrow["bend"], (250, 200)) and near(middle, (250, 200))
            assert near(arrow["points"][0], (100, 300)) and near(arrow["points"][-2], (400, 300))
            # The head follows the curve: it now comes from above.
            wings = [arrow["points"][-3], arrow["points"][-1]]
            assert max(y for _, y in wings) < 299 and max(y for _, y in straight[2:]) > 302

            # Color, width and pattern keep the curve.
            loc("#brush-pattern").select_option("dash")
            loc("#brush-width").fill("4")
            assert items()[0]["dashed"] and near(items()[0]["points"][16], middle, .1)
            loc("#brush-pattern").select_option("solid")
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "bend.png")

            # The next one can start at the end of the first.
            drag(at(400, 300), at(400, 450))
            assert len(items()) == 2 and items()[1]["bend"] is None
            key("Control+z")
            assert len(items()) == 1

            # An end that moves takes the curve along, and moving everything keeps it.
            key("Escape")
            expect(loc('#edit-rail [data-canvas-tool="arrow"]')).not_to_have_class(re.compile("active"))
            page.mouse.click(*at(250, 200))
            expect(grip("end")).to_be_visible()
            pull("end", 250, 300)
            half = items()[0]
            assert near(half["points"][-2], (250, 300)) and near(half["bend"], (175, 250))
            key("Shift+ArrowDown")
            moved = items()[0]
            assert near(moved["bend"], (half["bend"][0], half["bend"][1] + 10), .5)
            assert near(moved["points"][16], moved["bend"], .5)
            key("Control+c")
            key("Control+v")
            expect(loc(".shape-hit")).to_have_count(2)
            copy = items()[1]
            assert near(copy["points"][16], copy["bend"], .5)
            key("Delete")

            # Out of the page it goes no further than its edge.
            page.mouse.click(*at(*moved["points"][16]))
            pull("bend", 170, -200)
            assert min(y for _, y in items()[0]["points"][:-3]) >= -.01
            assert min(y for _, y in items()[0]["points"][:-3]) < 20

            # Two clicks make it straight again, so does pulling it back to the line.
            grip("bend").dblclick()
            assert items()[0]["bend"] is None and len(items()[0]["points"]) == 5
            key("Control+z")
            assert items()[0]["bend"]
            page.mouse.click(*at(*items()[0]["points"][8]))
            start, end = items()[0]["points"][0], items()[0]["points"][-2]
            pull("bend", (start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 1)
            assert items()[0]["bend"] is None

            # A line bends the same way, an underline stays level. What is saved is what was shown.
            loc('#edit-rail [data-canvas-tool="underline"]').click()
            drag(at(100, 400), at(300, 400))
            expect(grip("bend")).to_have_count(0)
            key("Escape")
            expect(grip("end")).to_be_visible()
            expect(grip("bend")).to_have_count(0)
            loc('#edit-rail [data-canvas-tool="line"]').click()
            drag(at(100, 450), at(400, 450))
            pull("bend", 250, 500)
            line = items()[-1]
            assert len(line["points"]) == 33 and near(line["points"][16], (250, 500))
            with page.expect_download() as saved:
                key("Control+s")
            expect(loc(".doc-tab.is-dirty")).to_have_count(0)
            renderer = _Renderer(saved.value.path().read_bytes())
            try:
                gray = np.asarray(renderer.draw(0, dpi=144).convert("RGB")).min(axis=2)
            finally:
                renderer.close()
            assert gray[990:1010, 490:510].min() < 200 and gray[890:910, 490:510].min() > 240
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="set FOLDPDF_BROWSER_TEST=1 to run browser workflow")
def test_files_from_explorer_are_seen_and_put_in_order_before_merging(tmp_path):
    from PIL import Image
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    paths = []
    for name, pages in (("a", 1), ("b", 3), ("c", 1), ("d", 2)):
        canvas = Canvas(str(tmp_path / f"{name}.pdf"), pagesize=(300, 400))
        for number in range(pages):
            canvas.drawString(60, 200, f"{name}{number + 1}")
            canvas.showPage()
        canvas.save()
        paths.append(tmp_path / f"{name}.pdf")
    Image.new("RGB", (600, 300), "red").save(tmp_path / "e.png")
    (tmp_path / "f.docx").write_bytes(b"PK")  # Shown by its kind, since it is only converted when merging
    paths += [tmp_path / "e.png", tmp_path / "f.docx"]
    server.app_state.open_in_new_tab(paths[1])
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 800})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            sheet, cards = loc("#merge-prep-modal"), loc("#merge-prep-list .merge-card")
            order = lambda: "".join(name[0] for name in cards.locator(".merge-name").all_inner_texts())
            card = lambda name: cards.filter(has_text=name + ".")

            def settled(want):
                expect(cards.locator(".merge-name")).to_have_text([re.compile("^" + letter) for letter in want])

            queue = server.app_state.merge_queue.add_paths(paths, from_external=True)
            server.app_state.emit_event("merge", {"count": queue["count"], "incoming_seq": queue["incoming_seq"]})
            expect(sheet).to_be_visible()
            settled("abcdef")
            expect(loc("#merge-prep-subtitle")).to_contain_text("6 個檔案")
            expect(cards.locator("img")).to_have_count(5)
            page.wait_for_function("[...document.querySelectorAll('.merge-card img')].every((i) => i.naturalWidth > 0)")
            expect(card("f")).to_contain_text("DOCX")
            # The tabs stay in reach above it.
            assert sheet.bounding_box()["y"] >= loc(".tabstrip").bounding_box()["height"] - 1

            # By mouse: one, then several together to the end.
            card("d").drag_to(card("a"), target_position={"x": 10, "y": 100})
            settled("dabcef")
            card("a").click()
            card("c").click(modifiers=["Control"])
            expect(loc(".merge-card.selected")).to_have_count(2)
            card("a").drag_to(card("f"), target_position={"x": card("f").bounding_box()["width"] - 8, "y": 100})
            settled("dbefac")

            # Undone step by step, by key and by button.
            key("Control+z")
            settled("dabcef")
            page.click("#btn-prep-undo")
            settled("abcdef")
            expect(loc("#btn-prep-undo")).to_be_disabled()

            # By key: choose, move, remove.
            card("a").click()
            key("ArrowRight")
            expect(card("b")).to_have_class(re.compile("selected"))
            key("Alt+ArrowRight")
            settled("acbdef")
            key("Alt+ArrowLeft")
            settled("abcdef")
            key("Shift+ArrowRight")
            expect(loc(".merge-card.selected")).to_have_count(2)
            key("Delete")
            settled("adef")
            key("Control+z")
            settled("abcdef")

            # A closer look turns the pages of a file. The page behind does not move.
            card("b").dblclick()
            expect(loc("#merge-preview")).to_be_visible()
            expect(loc("#merge-preview-page")).to_have_text("1 / 3")
            key("ArrowRight")
            expect(loc("#merge-preview-page")).to_have_text("2 / 3")
            page.wait_for_function("document.getElementById('merge-preview-image').naturalWidth > 900")
            key("Escape")
            expect(loc("#merge-preview")).to_be_hidden()
            expect(sheet).to_be_visible()
            expect(loc("#input-page-jump")).to_have_value("1")
            assert not server.app_state.session.dirty

            # The menu, sorting, a list instead of thumbnails, and their size.
            card("c").click(button="right")
            loc("#pdf-context-menu").get_by_text("移到最前面").click()
            settled("cabdef")
            loc("#merge-sort").select_option("name:down")
            settled("fedcba")
            loc("#merge-sort").select_option("turn")
            settled("abcdef")
            wide = card("a").locator("img").bounding_box()["width"]
            # The size of the pictures is set at the top, and nothing there is cut off in a small window.
            box = lambda selector: loc(selector).bounding_box()
            window = page.viewport_size
            for width in (1300, 1000, 860):
                page.set_viewport_size({"width": width, "height": window["height"]})
                bar, size, title = box(".merge-page-bar"), box("#merge-size"), box("#merge-prep-title")
                assert bar["y"] < size["y"] < bar["y"] + bar["height"] and size["width"] >= 60
                if size["y"] < title["y"] + title["height"]:
                    assert title["x"] + title["width"] <= box("#btn-prep-add-files")["x"]
            page.set_viewport_size(window)
            page.click("#btn-merge-larger")
            assert card("a").locator("img").bounding_box()["width"] > wide + 20
            page.click("#btn-merge-as-list")
            card("a").drag_to(card("c"), target_position={"x": 300, "y": 50})
            settled("bcadef")
            page.click("#btn-merge-as-grid")

            # Leaving for a tab keeps the list. Merging follows the order shown.
            loc(".doc-tab", has_text="b.pdf").first.click()
            expect(sheet).to_be_hidden()
            page.click("#btn-merge-open-page")
            expect(sheet).to_be_visible()
            settled("bcadef")
            card("f").hover()
            card("f").locator(".btn-del").click()
            settled("bcade")
            loc("#prep-merge-filename").fill("成果")
            key("Delete")  # In a text field it belongs to the text
            settled("bcade")
            page.click("#btn-prep-run")
            expect(loc("#merge-confirm-modal")).to_be_visible()
            document = server.app_state.session.get_state()
            assert document["doc_name"] == "成果.pdf" and document["page_count"] == 8
            assert [mark["title"] for mark in document["bookmarks"]] == ["b", "c", "a", "d", "e"]
            page.click("#btn-merge-modal-preview")

            # Closing empties the list, so the next merge starts anew. A file that cannot be read says so.
            (tmp_path / "b.png").write_bytes(b"no picture")
            queue = server.app_state.merge_queue.add_paths([paths[0], tmp_path / "b.png"], from_external=True)
            server.app_state.emit_event("merge", {"count": queue["count"], "incoming_seq": queue["incoming_seq"]})
            expect(sheet).to_be_visible()
            settled("ab")
            expect(card("b")).to_contain_text("無法讀取")
            page.click("#btn-prep-cancel")
            expect(sheet).to_be_hidden()
            assert until(lambda: server.app_state.merge_queue.get_state()["count"], lambda count: count == 0) == 0
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
@pytest.mark.parametrize("native", [False, True])
def test_several_files_dropped_on_home_get_a_tab_each(tmp_path, native):
    """With their paths, they are opened from where they are."""
    import base64
    from unittest.mock import Mock

    import pikepdf
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.main import _bind_desktop_drop

    paths = []
    for name in ("one", "two", "locked"):
        path = tmp_path / f"{name}.pdf"
        c = Canvas(str(path), pagesize=(300, 400))
        c.drawString(40, 300, name)
        c.showPage()
        c.save()
        paths.append(path)
    with pikepdf.open(paths[2], allow_overwriting_input=True) as pdf:
        pdf.save(paths[2], encryption=pikepdf.Encryption(user="open", owner="own"))
    server = FoldPDFServer()
    url = server.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1200, "height": 760})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(url)
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            if native:
                win = Mock()
                win.get_current_url.return_value = url
                win.run_js.side_effect = lambda script: page.evaluate("() => { " + script + " }")
                _bind_desktop_drop(win, url)
                on_drop = win.dom.body.on.call_args.args[1]

            def drop(files, target):
                ident = page.evaluate("""([files, target]) => {
                    const dt = new DataTransfer();
                    for (const [name, data] of files)
                        dt.items.add(new File([Uint8Array.from(atob(data), c => c.charCodeAt(0))], name));
                    const ev = new DragEvent("drop", { dataTransfer: dt, bubbles: true, cancelable: true });
                    document.querySelector(target).dispatchEvent(ev);
                    return ev.foldpdfDropId || null;
                }""", [[[p.name, base64.b64encode(p.read_bytes()).decode()] for p in files], target])
                assert bool(ident) == (native and target == "#stage-home")
                if ident:
                    on_drop({"foldpdfDropId": ident, "dataTransfer": {"files": [
                        {"name": p.name, "size": p.stat().st_size, "pywebviewFullPath": str(p)} for p in files]}})

            page.click("#tab-home")
            drop([paths[0], paths[2], paths[1]], "#stage-home")
            titles = loc("#doc-tabs-strip .doc-tab-title")
            expect(loc("#password-file")).to_contain_text("locked.pdf")
            expect(titles).to_have_text(["one.pdf", "two.pdf"])
            expect(loc(".doc-tab.active")).to_contain_text("one.pdf")
            page.fill("#modal-password-input", "wrong")
            page.click("#btn-pw-submit")
            expect(loc("#modal-password-input")).to_have_value("")
            page.fill("#modal-password-input", "open")
            page.click("#btn-pw-submit")
            expect(titles).to_have_count(3)
            assert sorted(titles.all_inner_texts()) == ["locked.pdf", "one.pdf", "two.pdf"]
            expect(loc("#merge-prep-modal")).to_be_hidden()
            assert server.app_state.merge_queue.items == []
            expect(loc("#password-modal")).to_be_hidden()
            origins = {t.get_state()["origin_path"] for t in server.app_state.tabs.values()}
            assert origins == ({str(p) for p in paths} if native else {None} if None in origins else {""})

            # Next to a document the list still opens at its side.
            drop(paths[:2], "#reader-scroll")
            expect(loc("#drawer-merge .merge-row")).to_have_count(2)
            expect(loc("#merge-prep-modal")).to_be_hidden()
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_dragging_a_tool_never_changes_the_favorites(tmp_path):
    """A favorite that was pulled below the others lost its star."""
    from playwright.sync_api import expect, sync_playwright

    c = Canvas(str(tmp_path / "a.pdf"))
    c.drawString(60, 700, "a")
    c.save()
    server = FoldPDFServer()
    prefs = server.app_state.workspace
    stars = ["ocr", "split", "compress"]
    prefs.preferences({"favorites": stars})
    server.app_state.open_in_new_tab(tmp_path / "a.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 1000})
            page.set_default_timeout(8000)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            tool = lambda key: loc(f'#tool-rail-list .rail-item[data-open-drawer="{key}"]')
            keys = lambda: loc("#tool-rail-list .rail-item").evaluate_all(
                "els => els.map(e => e.dataset.openDrawer || e.dataset.action)")
            favorites = lambda: loc("#tool-rail-list .rail-item.favorite").evaluate_all("els => els.map(e => e.dataset.openDrawer)")

            def drag(key, y):
                box = tool(key).bounding_box()
                page.mouse.move(box["x"] + 20, box["y"] + box["height"] / 2)
                page.mouse.down()
                expect(tool(key)).to_have_class(re.compile("rail-dragging"))
                page.mouse.move(box["x"] + 20, y, steps=5)
                page.mouse.up()
                expect(tool(key)).not_to_have_class(re.compile("rail-dragging"))

            first = favorites()
            assert sorted(first) == sorted(stars) and keys()[:3] == first
            others = keys()[3:]

            # Only the mark sets them apart.
            look = lambda key, part=None: tool(key).evaluate(
                "(e, part) => { const s = getComputedStyle(e, part); return part ? s.content : s.backgroundColor }", part)
            assert look(first[0]) == look(others[0])
            assert look(first[0], "::after") == '"✦"' and look(others[0], "::after") == "none"

            # Far below the favorites it becomes the last of them.
            drag(first[0], 800)
            assert keys()[:3] == favorites() == [first[1], first[2], first[0]]
            # Among them it goes where it is put.
            drag(first[0], tool(first[1]).bounding_box()["y"] + 3)
            assert keys()[:3] == favorites() == first

            # One of the others stops below the favorites.
            drag(others[2], tool(first[0]).bounding_box()["y"] + 3)
            assert favorites() == first
            assert keys()[3:] == [others[2], others[0], others[1], *others[3:]]

            saved = lambda: [key for key in prefs.prefs.get("order") or [] if key in others][:1]
            assert until(saved, lambda order: order == [others[2]]) == [others[2]]
            page.reload()
            expect(loc("#splash-overlay")).to_be_hidden()
            assert favorites() == first and keys()[3] == others[2]
            assert sorted(prefs.prefs["favorites"]) == sorted(stars)
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_tools_can_be_dragged_past_the_edge_of_their_window(tmp_path):
    """The list did not scroll while a tool was dragged, so those below could not be reached."""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    server.app_state.workspace.preferences({"favorites": ["split"]})
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1200, "height": 640})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click("#btn-open-settings")
            page.click("#customize-tools")
            box = loc("#custom-tools-list")
            keys = lambda: box.locator(".work-row").evaluate_all("els => els.map(e => e.dataset.key)")
            grip = lambda key: box.locator(f'.work-row[data-key="{key}"] .tool-grip')
            expect(box.get_by_text("↑")).to_have_count(0)
            before = keys()
            assert before[0] == "split"  # Favorites come first, as in the tool list.
            assert box.evaluate("e => e.scrollHeight - e.clientHeight") > 200

            def hold(key, y):
                spot = grip(key).bounding_box()
                page.mouse.move(spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2)
                page.mouse.down()
                page.mouse.move(spot["x"] + spot["width"] / 2, y, steps=6)

            frame = box.bounding_box()
            moved = before[1]
            hold(moved, frame["y"] + frame["height"] - 5)
            page.wait_for_function("() => { const e = document.getElementById('custom-tools-list'); return e.scrollTop + e.clientHeight >= e.scrollHeight - 1; }")
            page.mouse.up()
            assert keys() == ["split", *before[2:], moved]
            expect(grip(moved)).to_be_in_viewport()
            assert box.locator(f'.work-row[data-key="{moved}"] input').is_checked()

            # And all the way up again, where it stops below the favorites.
            hold(moved, frame["y"] - 60)
            page.wait_for_function("() => document.getElementById('custom-tools-list').scrollTop === 0")
            page.mouse.up()
            assert keys() == before

            # Esc puts it back and leaves the window open. The keys work too.
            hold(moved, frame["y"] + frame["height"] / 2)
            page.keyboard.press("Escape")
            page.mouse.up()
            expect(loc("#tools-dialog")).to_be_visible()
            assert keys() == before
            grip(moved).press("ArrowDown")
            assert keys() == ["split", before[2], moved, *before[3:]]
            expect(grip(moved)).to_be_focused()
            page.keyboard.press("ArrowUp")
            page.keyboard.press("ArrowUp")
            assert keys() == before
            page.keyboard.press("ArrowDown")
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "drag-tools.png")
            page.click("#tools-save")
            shown = loc("#tool-rail-list .rail-item").evaluate_all("els => els.map(e => e.dataset.openDrawer || e.dataset.action)")
            assert shown == ["split", before[2], moved, *before[3:]]
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_form_fields_belong_to_the_document_on_the_screen(tmp_path):
    """The fields of the tab before stayed in the panel"""
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    for name in "ab":
        c = Canvas(str(tmp_path / f"{name}.pdf"))
        c.drawString(60, 700, name)
        c.acroForm.textfield(name=f"field_{name}", x=60, y=600, width=200, height=24, value=f"value {name}")
        c.save()
        server.app_state.open_in_new_tab(tmp_path / f"{name}.pdf")
    c = Canvas(str(tmp_path / "plain.pdf"))
    c.drawString(60, 700, "no fields")
    c.save()
    server.app_state.open_in_new_tab(tmp_path / "plain.pdf")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 1000})
            page.set_default_timeout(8000)
            page.goto(server.start())
            loc = page.locator
            field = lambda name: loc(f'#forms-fields-list [data-form-name="field_{name}"]')
            tab = lambda name: loc(".doc-tab", has_text=f"{name}.pdf")
            tab("a").click()
            loc('#tool-rail-list [data-open-drawer="forms"]').click()
            expect(field("a")).to_have_value("value a")
            field("a").fill("typed in a")
            tab("b").click()
            expect(field("b")).to_have_value("value b")
            expect(field("a")).to_have_count(0)
            tab("plain").click()
            expect(loc("#forms-fields-list")).to_contain_text("未偵測到")
            expect(loc("#forms-apply-card")).to_be_hidden()
            tab("a").click()
            expect(field("a")).to_have_value("typed in a")  # Not applied yet, and not lost
            page.click("#btn-reload-forms")
            expect(field("a")).to_have_value("value a")
            browser.close()
    finally:
        server.stop()
