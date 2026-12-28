"""The start page while there are no recent files."""
from tests.test_speech import App, browser_test, make


@browser_test
def test_common_tools_fill_the_empty_start_page(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", [[(60, 100, 14, "a")]])) as app:
        page, common = app.page, app.page.locator("#home-common")
        workspace = app.server.app_state.workspace

        def home():
            page.reload()
            expect(page.locator("#splash-overlay")).to_be_hidden()
            page.locator('[data-center="home"]').first.click()
            page.wait_for_timeout(300)

        workspace.update_recent("clear")
        home()
        expect(common.locator(".quick-card")).to_have_count(8)
        expect(common).to_be_visible()
        # They are extra: the page of all tools keeps its cards, and each one opens the same tool.
        expect(page.locator("#tools-hub-grid .quick-card")).to_have_count(19)
        for key, title in (("merge", "合併檔案"), ("compress", "壓縮最佳化"), ("scan", "掃描檔修正")):
            page.click(f"[data-common={key}]")
            expect(page.locator("#drawer-title")).to_have_text(title)
        page.locator("#home-recent-search").fill("abc")
        expect(common).to_be_hidden()
        page.locator("#home-recent-search").fill("")
        page.click("[data-home-filter=pinned]")
        expect(common).to_be_hidden()
        page.click("[data-home-filter=recent]")
        page.click("#btn-home-all-tools")
        expect(page.locator("#tools-hub-grid")).to_be_visible()

        # Once there are recent files the list has the room.
        workspace.update_recent("pin_path", path=str(tmp_path / "a.pdf"))
        home()
        expect(page.locator(".home-recent-row")).to_have_count(1)
        expect(common).to_be_hidden()
