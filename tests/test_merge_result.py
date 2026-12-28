"""After merging: the list stays beside the result, says when it is out of date and is never lost."""
import sys

import pytest

from foldpdf.session import MergeQueue
from tests.test_speech import App, browser_test, make


def names(state):
    return [item["name"] for item in state["items"]]


def test_a_merged_list_is_told_apart_from_the_next_files(tmp_path):
    a, b, c, d = (make(tmp_path / f"{n}.pdf", [[(60, 100, 14, n)]]) for n in "abcd")
    queue = MergeQueue(tmp_path / "queue")
    queue.add_paths([a, b])
    queue.mark_merged(queue.get_file_entries())

    # Looked at and left as it was: still merged, so Explorer starts a new list.
    queue.reorder([item["id"] for item in queue.items])
    assert queue.keep()["merged"]
    state = queue.add_paths([c], from_external=True)
    assert names(state) == ["c.pdf"] and not state["items"][0]["kept"]

    # Changed since: nothing is thrown away, and the earlier files are marked.
    queue.add_paths([a])
    queue.mark_merged(queue.get_file_entries())
    assert not queue.sort_items()["merged"]
    for path in (b, d):
        state = queue.add_paths([path], from_external=True)
    assert names(state) == ["a.pdf", "c.pdf", "b.pdf", "d.pdf"]
    assert [item["kept"] for item in state["items"]] == [True, True, False, False]
    queue.mark_merged(queue.get_file_entries())
    assert not queue.remove(queue.items[0]["id"])["merged"]
    assert not any(item["kept"] for item in queue.items)


@pytest.mark.skipif(sys.platform == "win32", reason="Opens a window")
@browser_test
def test_list_stays_and_updates_the_result(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    files = ["年度設備採購規格說明書_虛構範例公司.pdf", "b.pdf", "c.pdf"]
    paths = [make(tmp_path / name, [[(60, 100, 14, name[0])]]) for name in files]
    with sync_playwright() as pw, App(pw, make(tmp_path / "open.pdf", [[(60, 100, 14, "開著的文件")]])) as app:
        page, loc, state = app.page, app.page.locator, app.server.app_state
        rows, run, note = loc("#merge-list .merge-row"), loc("#btn-merge-run"), loc("#merge-result-box")
        order = lambda: [item["name"] for item in state.merge_queue.items]

        def first_page():
            return state.session.get_state()["page_count"], state.active_tab_id

        def drag(start, end, share):
            a, b = rows.nth(start).bounding_box(), rows.nth(end).bounding_box()
            page.mouse.move(a["x"] + 60, a["y"] + 10)
            page.mouse.down()
            page.mouse.move(a["x"] + 62, a["y"] + 16, steps=3)
            page.mouse.move(b["x"] + 60, b["y"] + b["height"] * share, steps=6)
            page.mouse.up()

        state.merge_queue.add_paths(paths[:2])
        page.reload()
        expect(loc("#splash-overlay")).to_be_hidden()
        page.click('#tool-rail-list [data-open-drawer="merge"]')
        expect(rows).to_have_count(2)
        # The whole name, once the panel has slid out to its width
        page.wait_for_function("(() => { const e = document.querySelector('#merge-list .merge-name'); return e.scrollHeight <= e.clientHeight + 1; })()")
        assert loc("#merge-list button").count() == 2  # Only removing; the order is changed by dragging

        run.click()
        expect(loc("#merge-confirm-modal")).to_be_visible()
        page.click("#btn-merge-modal-preview")
        expect(loc("#drawer-merge")).to_be_visible()
        expect(rows).to_have_count(2)
        expect(note).to_have_text("預覽與清單一致（共 2 頁）")
        expect(run).to_have_text("重新合併")
        assert loc("button:visible", has_text="儲存 PDF").count() == 1
        count, tab = first_page()
        tabs = len(state.tabs)

        # Another order: the panel says so, and one press brings the preview up to date without questions.
        drag(1, 0, .2)
        expect(rows.first).to_contain_text("b.pdf")
        assert order() == ["b.pdf", files[0]]
        expect(note).to_contain_text("已變更，按下方按鈕更新預覽")
        expect(run).to_have_text("重新合併並更新預覽")
        run.click()
        expect(note).to_have_text("預覽與清單一致（共 2 頁）")
        expect(loc("#merge-confirm-modal")).to_be_hidden()
        assert first_page() == (2, tab) and len(state.tabs) == tabs
        drag(0, 1, .9)
        expect(rows.first).to_contain_text(files[0])
        # Back where it was, by the keyboard
        rows.first.focus()
        page.keyboard.press("Alt+ArrowDown")
        expect(rows.first).to_contain_text("b.pdf")
        expect(note).to_have_text("預覽與清單一致（共 2 頁）")

        # Another file
        page.set_input_files("#input-merge-files", str(paths[2]))
        expect(rows).to_have_count(3)
        expect(note).to_contain_text("已變更")
        expect(loc(".toast")).to_have_count(0)

        # The page with thumbnails: going back loses neither the list nor the preview.
        page.click("#btn-merge-open-page")
        expect(loc("#btn-prep-cancel")).to_have_text("返回")
        loc("#merge-prep-list .merge-card").first.click()
        page.keyboard.press("Alt+ArrowRight")
        page.wait_for_timeout(300)
        expected = order()
        page.click("#btn-prep-cancel")
        expect(loc("#merge-prep-modal")).to_be_hidden()
        expect(loc("#drawer-merge")).to_be_visible()
        expect(rows).to_have_count(3)
        assert order() == expected and expected[0] == files[0]
        assert state.active_tab_id == tab
        run.click()
        expect(note).to_have_text("預覽與清單一致（共 3 頁）")
        page.click("#btn-merge-open-page")
        page.click("#btn-prep-cancel")
        expect(rows).to_have_count(3)
        expect(note).to_have_text("預覽與清單一致（共 3 頁）")
        assert state.merge_queue.merged

        # A result that was changed is not replaced, and the panel says that beforehand.
        page.click("#btn-rotate-right")
        drag(0, 2, .9)
        expect(note).to_contain_text("會開在新分頁")
        run.click()
        expect(loc("#merge-confirm-modal")).to_be_visible()
        page.click("#btn-merge-modal-preview")
        assert len(state.tabs) == tabs + 1

        # Beside another document the panel is about the list alone.
        loc(".doc-tab", has_text="open.pdf").first.click()
        expect(note).to_be_hidden()
        expect(run).to_have_text("合併並開啟預覽")


@pytest.mark.skipif(sys.platform == "win32", reason="Opens a window")
@browser_test
def test_closing_files_from_explorer_keeps_the_earlier_list(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    a, b, c = (make(tmp_path / f"{n}.pdf", [[(60, 100, 14, n)]]) for n in "abc")
    with sync_playwright() as pw, App(pw, make(tmp_path / "open.pdf", [[(60, 100, 14, "x")]])) as app:
        page, loc, state = app.page, app.page.locator, app.server.app_state

        def send(*paths):
            for path in paths:
                queue = state.merge_queue.add_paths([path], from_external=True)
                state.emit_event("merge", {"count": queue["count"], "incoming_seq": queue["incoming_seq"]})
            expect(loc("#merge-prep-modal")).to_be_visible()
            page.wait_for_timeout(500)

        send(a, b)
        page.click("#btn-prep-later")
        send(c)
        expect(loc("#btn-prep-cancel")).to_have_text("關閉")
        page.click("#btn-prep-cancel")
        expect(loc("#merge-list .merge-row")).to_have_count(2)
        assert [item["name"] for item in state.merge_queue.items] == ["a.pdf", "b.pdf"]

        # Nothing was there before: closing leaves nothing behind.
        state.merge_queue.clear()
        page.reload()
        expect(loc("#splash-overlay")).to_be_hidden()
        send(a, b)
        page.click("#btn-prep-cancel")
        expect(loc("#merge-prep-modal")).to_be_hidden()
        page.wait_for_timeout(300)
        assert not state.merge_queue.items
