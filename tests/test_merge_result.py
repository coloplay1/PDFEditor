"""After merging: the list stays beside the result, says when it is out of date and is never lost."""
import sys

import pytest

from foldpdf.session import MergeQueue
from tests.pdfium_guard import picture
from tests.test_speech import App, browser_test, make
from tests.until import at_rest, pull, pull_tab, until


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
            a = b = None
            while not (a and b):  # The list may just be drawn again.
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
        page.wait_for_timeout(500)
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
        assert until(lambda: all(item["kept"] for item in state.merge_queue.items))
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


def test_an_emptied_list_comes_back_whole(tmp_path):
    a, b, c, d = (make(tmp_path / f"{n}.pdf", [[(60, 100, 14, n)]]) for n in "abcd")
    queue = MergeQueue(tmp_path / "queue")
    queue.add_paths([b, a])
    upload = queue.add_uploaded_file("c.pdf", c.read_bytes())["items"][-1]["path"]
    queue.mark_merged(queue.get_file_entries())
    for item in list(queue.items):
        state = queue.remove(item["id"])
        assert state["can_restore"] == (not queue.items)
    state = queue.restore()
    assert names(state) == ["b.pdf", "a.pdf", "c.pdf"] and state["merged"] and not state["can_restore"]
    assert queue.clear(restorable=True)["can_restore"]
    assert names(queue.restore()) == ["b.pdf", "a.pdf", "c.pdf"]
    assert queue.items[-1]["path"] == upload and queue.preview(queue.items[-1]["id"])

    # Files from Explorer after that are a new list; undo does not bring the other one back over them.
    queue.clear(restorable=True)
    state = queue.add_paths([d], from_external=True)
    assert names(state) == ["d.pdf"] and not state["can_undo"] and not state["can_restore"]
    assert not queue.clear()["can_restore"]


@pytest.mark.skipif(sys.platform == "win32", reason="Opens a window")
@browser_test
def test_an_empty_list_offers_only_what_works(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    a, b, c = (make(tmp_path / f"{n}.pdf", [[(60, 100, 14, n)]]) for n in "abc")
    needs_files = ["#btn-merge-open-page", "#btn-merge-sort-name", "#btn-merge-sort-time", "#btn-merge-clear", "#btn-merge-run"]
    with sync_playwright() as pw, App(pw, make(tmp_path / "open.pdf", [[(60, 100, 14, "x")]])) as app:
        page, loc, state = app.page, app.page.locator, app.server.app_state
        rows, note = loc("#merge-list .merge-row"), loc("#merge-result-box")
        page.click('#tool-rail-list [data-open-drawer="merge"]')
        for button in needs_files:
            expect(loc(button)).to_be_disabled()
        expect(loc("#btn-merge-add-files")).to_be_enabled()
        expect(loc("#btn-merge-restore")).to_have_count(0)

        page.set_input_files("#input-merge-files", [str(b), str(a)])
        expect(rows).to_have_count(2)
        for button in needs_files:
            expect(loc(button)).to_be_enabled()
        loc("#merge-filename").fill("我的合併")
        page.click("#btn-merge-run")
        page.click("#btn-merge-modal-preview")
        tab, tabs = state.active_tab_id, len(state.tabs)

        # Emptied at once; the document stays and the list comes back to it.
        page.click("#btn-merge-clear")
        expect(loc("#btn-merge-open-page")).to_be_disabled()
        expect(loc(".toast", has_text="合併好的文件會保留")).to_be_visible()
        assert loc(".modal-backdrop:not(.hidden)").count() == 0
        expect(loc("#btn-primary-cta")).to_be_enabled()
        assert state.active_tab_id == tab and state.session.dirty
        page.click("#btn-merge-restore")
        expect(rows).to_have_count(2)
        expect(note).to_have_text("預覽與清單一致（共 2 頁）")
        assert state.active_tab_id == tab and state.merge_queue.merged

        # Emptied file by file, and then used for something else: that is not an update of the old result.
        loc("#merge-list .btn-del").first.click()
        expect(rows).to_have_count(1)
        loc("#merge-list .btn-del").first.click()
        expect(loc("#btn-merge-restore")).to_be_visible()
        expect(note).to_be_hidden()
        page.set_input_files("#input-merge-files", str(c))
        expect(rows).to_have_count(1)
        expect(loc("#btn-merge-run")).to_have_text("合併並開啟預覽")
        page.click("#btn-merge-run")
        expect(loc("#merge-confirm-modal")).to_be_visible()
        assert len(state.tabs) == tabs + 1


@browser_test
def test_open_documents_are_put_into_the_list_as_they_look(tmp_path):
    """The document in use, whichever tab that is, and both sides of a split. What is drawn and not saved goes with it."""
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [make(tmp_path / f"{name}.pdf", [[(80, 100, 14, f"{name} {n}")] for n in range(pages)]) for name, pages in (("one", 1), ("two", 2), ("three", 3))]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        state = app.server.app_state
        names = lambda: [item["name"] for item in state.merge_queue.items]
        tab = lambda name: loc(".doc-tab", has_text=f"{name}.pdf")
        page = loc("#reader-scroll .preview-canvas-wrap").first
        ui.click('#tool-rail-list [data-open-drawer="merge"]')
        tab("one").click()
        expect(loc(".doc-tab.active")).to_contain_text("one.pdf")
        expect(page.locator("img")).to_have_attribute("data-loaded", "1")
        # Something drawn on it that is not saved
        ui.click('#edit-rail [data-canvas-tool="rect"]')
        expect(loc("#reader-scroll .preview-canvas-wrap .brushing").first).to_be_visible()
        box = at_rest(page)
        ui.mouse.move(box["x"] + 100, box["y"] + 200)
        ui.mouse.down()
        ui.mouse.move(box["x"] + 300, box["y"] + 320, steps=5)
        ui.mouse.up()
        assert until(lambda: ui.evaluate("FoldPDFEditor.pending().total")) == 1
        ui.click('#edit-rail [data-canvas-tool=""]')
        pull(ui, page, "#merge-dropzone", at=(0.8, 0.3))
        expect(loc("#merge-list .merge-row")).to_have_count(1)
        tab("three").click()

        ui.click("#btn-split-view")
        _fill_right(ui)
        pull_tab(ui, "three", "#merge-dropzone")  # The split as a whole
        expect(loc("#merge-list .merge-row")).to_have_count(3)
        assert names() == ["one.pdf", "three.pdf", "one.pdf"]
        plain, drawn = picture(files[0]), picture(state.merge_queue.items[0]["path"])
        assert drawn.size == plain.size and drawn.tobytes() != plain.tobytes()
        assert picture(state.merge_queue.items[2]["path"]).tobytes() == drawn.tobytes()  # Also from the right side
        assert not any(session.dirty for session in state.tabs.values())

        ui.click("#btn-merge-run")
        ui.click("#btn-merge-modal-preview")
        expect(loc("#merge-result-box")).to_have_text("預覽與清單一致（共 5 頁）")
        # The result itself does not go into its own list.
        pull(ui, page, "#merge-dropzone", at=(0.8, 0.3))
        expect(loc(".toast", has_text="就是合併結果")).to_be_visible()
        assert len(names()) == 3
        assert state.merge_queue.items[0]["mtime"] == pytest.approx(files[0].stat().st_mtime)
