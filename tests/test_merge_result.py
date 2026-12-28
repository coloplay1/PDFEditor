"""After merging: the tools for the document, one place to save, and a way back to the order."""
import sys

import pytest

from tests.test_speech import App, browser_test, make


@pytest.mark.skipif(sys.platform == "win32", reason="Opens a window")
@browser_test
def test_merge_result_shows_the_tools_and_one_save_button(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    names = ["年度設備採購規格說明書_虛構範例公司_2026年第一版.pdf", "b.pdf"]
    paths = [make(tmp_path / name, [[(60, 100, 14, name[0])]]) for name in names]
    with sync_playwright() as pw, App(pw, make(tmp_path / "open.pdf", [[(60, 100, 14, "開著的文件")]])) as app:
        page, loc, state = app.page, app.page.locator, app.server.app_state
        state.merge_queue.add_paths(paths)
        page.reload()
        expect(loc("#splash-overlay")).to_be_hidden()
        page.click('#tool-rail-list [data-open-drawer="merge"]')

        # The name has the width of the panel, not what the buttons leave of it.
        row, name = loc("#merge-list .merge-row").first, loc("#merge-list .merge-name").first
        assert name.bounding_box()["width"] > row.bounding_box()["width"] * .85
        assert name.evaluate("e => e.scrollHeight <= e.clientHeight + 1")
        buttons = [b.bounding_box()["y"] for b in row.locator("button").all()]
        assert len(set(buttons)) == 1 and buttons[0] >= name.bounding_box()["y"] + name.bounding_box()["height"]

        page.click("#btn-merge-run")
        expect(loc("#merge-confirm-modal")).to_be_visible()
        page.click("#btn-merge-modal-preview")
        expect(loc("#drawer-merge")).to_be_hidden()
        expect(loc('#tool-rail-list [data-open-drawer="stamp"], #tool-rail-list [data-open-drawer="annotate"]').first).to_be_visible()
        expect(loc("#preview-banner")).to_be_visible()
        expect(loc("#preview-banner-text")).to_contain_text("合併完成，共 2 頁")
        assert loc("button:visible", has_text="儲存 PDF").count() == 1
        assert loc("#preview-banner button:visible").all_inner_texts() == ["調整順序重合併", "✕"]

        # Back to the order; the result that nobody changed is replaced.
        tabs = len(state.tabs)
        page.click("#banner-btn-reorder")
        expect(loc("#merge-prep-modal")).to_be_visible()
        expect(loc("#merge-prep-list .merge-card")).to_have_count(2)
        page.click("#btn-prep-run")
        expect(loc("#merge-confirm-modal")).to_be_visible()
        page.click("#btn-merge-modal-preview")
        assert len(state.tabs) == tabs

        # A changed result stays, and other messages have undo instead.
        page.click("#btn-rotate-right")
        expect(loc("#banner-btn-undo")).to_be_visible()
        expect(loc("#banner-btn-reorder")).to_be_hidden()

        # Without the files there is no order to change.
        page.click('#tool-rail-list [data-open-drawer="merge"]')
        page.click("#btn-merge-run")
        page.click("#btn-merge-modal-preview")
        expect(loc("#banner-btn-reorder")).to_be_visible()
        assert len(state.tabs) == tabs + 1
        page.click('#tool-rail-list [data-open-drawer="merge"]')
        page.click("#btn-merge-clear")
        page.click("#btn-merge-clear-keep")
        expect(loc("#banner-btn-reorder")).to_be_hidden()
