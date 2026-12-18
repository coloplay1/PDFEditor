"""Exercise the shipped HTML, JS and server together on the Linux CI runner."""
import os
from pathlib import Path

import pytest
from reportlab.pdfgen.canvas import Canvas

from foldpdf.server import FoldPDFServer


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
            page = browser.new_page(viewport={"width": 1720, "height": 960})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(12000)
            page.goto(url)
            loc = page.locator
            page.click('.rail-item[data-open-drawer="text-edit"]')
            page.click("#font-preview-trigger")
            expect(loc(".font-preview-row").first).to_be_visible()
            page.keyboard.press("Escape")
            loc(".overlay-text-block").first.dblclick()
            expect(loc("#te-modal-text")).to_have_value("Invoice 1234 page 1")
            page.fill("#te-modal-text", "Invoice 9999 page 1")
            page.click("#btn-te-modal-ok")
            drafts = loc(".kind-text_edit")
            expect(drafts).to_have_count(1)
            page.click("#btn-te-select-page")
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
            page.click("#btn-te-apply-style")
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
            loc(".doc-tab.active .tab-close").click()
            page.click("#btn-close-tab-save-and-close")
            page.click("#pending-cancel")
            expect(loc("#doc-tabs-strip .doc-tab-title")).to_have_text(["A.pdf", "B.pdf"])
            expect(drafts).to_have_count(2)
            page.keyboard.press("Control+s")
            with page.expect_download() as download:
                page.click("#pending-apply")
            assert download.value.path().read_bytes().startswith(b"%PDF")
            expect(drafts).to_have_count(0)
            expect(loc("#btn-undo")).to_be_enabled()
            page.click("#btn-undo")
            expect(loc("#btn-redo")).to_be_enabled()
            page.click("#btn-redo")
            expect(loc("#btn-undo")).to_be_enabled()
            assert not errors
            browser.close()
    finally:
        server.stop()
