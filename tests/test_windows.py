"""Several windows of one FoldPDF: tabs move with their work, and closing one window leaves the others alone."""
import json
import os
import re
import threading
import urllib.error
import urllib.request

import pytest
from reportlab.pdfgen.canvas import Canvas

from foldpdf.server import FoldPDFServer
from foldpdf.windows import fit_window


def pdf(path, count=1):
    c = Canvas(str(path), pagesize=(400, 600))
    for n in range(count):
        c.drawString(54, 512, f"{path.stem} {n + 1}")
        c.showPage()
    c.save()
    return path


def post(server, route, tab="", /, **body):
    request = urllib.request.Request(server.url + "api/" + route, json.dumps(body).encode(), {
        "Content-Type": "application/json", "X-FoldPDF-Token": server.app_state.token, "X-FoldPDF-Tab": tab})
    try:
        return json.loads(urllib.request.urlopen(request).read())
    except urllib.error.HTTPError as error:
        return json.loads(error.read())


def poll(server):
    url = server.url + f"api/state?since=0&token={server.app_state.token}"
    return json.loads(urllib.request.urlopen(url).read())


@pytest.fixture
def app(tmp_path):
    """The first window, with a stand-in for the desktop program that opens the others."""
    server = FoldPDFServer()
    group = server.app_state.group
    server.opened = []
    server.shown = []

    def open_native(window, url, source, follow):
        new = group.servers[id(window)]
        new.follows, new.source = follow, source
        window.on_activate_window = lambda: server.shown.append(window)
        server.opened.append(new)

    group.open_native = open_native
    server.app_state.on_activate_window = lambda: server.shown.append(server.app_state)
    server.start()
    yield server
    server.stop()


def open_files(server, tmp_path, *names):
    for name in names:
        post(server, "doc/open", path=str(pdf(tmp_path / f"{name}.pdf", 2)), new_tab=True)
    return {s.doc_name[0]: tab for tab, s in server.app_state.tabs.items()}


def names(server):
    return [tab["doc_name"][0] for tab in server.app_state.get_tabs_state()]


def test_a_tab_moves_with_its_changes_and_undo(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b", "c")
    session = app.app_state.tabs[ids["b"]]
    post(app, "doc/rotate", ids["b"], uids=[session.pages[0]["uid"]], delta=90)
    post(app, "workspace/checkpoint", tab_id=ids["b"], revision=session.revision, drafts=[], redactions=[])
    post(app, "tabs/switch", tab_id=ids["b"])

    left = post(app, "window/detach", tabs=[ids["b"]], handoff={"data": "x"}, follow=True)
    assert [t["doc_name"] for t in left["tabs"]] == ["a.pdf", "c.pdf"] and left["active_tab_id"] == ids["a"]
    (new,) = app.opened
    assert new.follows and new.source is app.app_state
    assert new.app_state.tabs[ids["b"]] is session and new.app_state.active_tab_id == ids["b"]
    assert post(new, "window/handoff") == {"handoff": {"data": "x"}} and post(new, "window/handoff") == {"handoff": None}

    assert session.dirty and session.pages[0]["rotation"] == 90
    assert post(new, "doc/undo", ids["b"])["document"]["pages"][0]["rotation"] == 0
    assert "已關閉" in post(app, "doc/undo", ids["b"])["error"]
    # The draft belongs to an open document in either window, so neither offers it for recovery.
    assert post(new, "workspace/recoveries") == post(app, "workspace/recoveries") == {"recoveries": []}


def test_a_window_keeps_at_least_one_document(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b")
    assert "error" in post(app, "window/detach", tabs=list(ids.values()), handoff={})
    assert "error" in post(app, "window/detach", tabs=["gone"], handoff={})
    assert "error" in post(app, "window/detach", tabs=[ids["a"], ids["a"]], handoff={})
    assert names(app) == ["a", "b"] and not app.opened


def test_a_window_that_does_not_open_gives_its_tab_back(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b", "c")
    post(app, "tabs/switch", tab_id=ids["b"])

    def fail(*_args):
        raise RuntimeError("no window")

    app.app_state.group.open_native = fail
    assert "仍留在原本的視窗" in post(app, "window/detach", tabs=[ids["b"]], handoff={})["error"]
    assert names(app) == ["a", "b", "c"] and app.app_state.active_tab_id == ids["b"]
    assert app.app_state.group.windows == [app.app_state] and len(app.app_state.group.servers) == 1
    assert app.app_state.tabs[ids["b"]].work_dir.is_dir()


def test_closing_a_window_asks_only_about_its_own_documents(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b")
    for tab in ids.values():
        post(app, "doc/insert_blank", tab)
    post(app, "window/detach", tabs=[ids["b"]], handoff={})
    (new,) = app.opened
    closed = threading.Event()
    app.app_state.destroy_window = new.app_state.destroy_window = closed.set
    kept, gone = app.app_state.tabs[ids["a"]], new.app_state.tabs[ids["b"]]

    assert post(new, "workspace/exit", cancel=True)["windows"] == 2
    assert "尚未儲存" in post(new, "workspace/exit", tabs=new.app_state.get_tabs_state())["error"]
    new.app_state.group.used(new.app_state)
    assert post(new, "workspace/exit", tabs=new.app_state.get_tabs_state(), discard=True) == {"ok": True}
    assert closed.wait(5) and not app.app_state.exit_allowed.is_set()
    new.window_closed()
    assert not gone.work_dir.exists() and kept.work_dir.is_dir() and kept.dirty
    assert app.app_state.export_dir.is_dir() and app.app_state.merge_queue.staging_dir.is_dir()
    assert app.app_state.group.current() is app.app_state


def test_explorer_still_reaches_the_window_that_is_left(app, tmp_path):
    """The first window receives files from Explorer, also after it has closed."""
    ids = open_files(app, tmp_path, "a", "b")
    post(app, "window/detach", tabs=[ids["b"]], handoff={})
    (new,) = app.opened
    first = app.app_state.tabs[ids["a"]]
    app.window_closed()
    assert not first.work_dir.exists() and app.app_state.group.windows == [new.app_state]

    extra = pdf(tmp_path / "x.pdf")
    post(app, "ipc/enqueue", mode="open", paths=[str(extra)])
    assert names(new) == ["b", "x"] and app.shown == [new.app_state]
    assert poll(new)["event"]["kind"] == "open"
    post(app, "ipc/enqueue", mode="merge", paths=[str(extra), str(tmp_path / "a.pdf")])
    assert poll(new)["event"]["kind"] == "merge" and poll(new)["merge_queue"]["count"] == 2
    post(app, "ipc/enqueue", mode="activate")
    assert app.shown == [new.app_state] * 3


def test_a_file_from_explorer_goes_to_the_window_used_last_or_the_one_that_has_it(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b")
    post(app, "window/detach", tabs=[ids["b"]], handoff={})
    (new,) = app.opened
    post(new, "window/shared", focused=True)
    post(app, "ipc/enqueue", mode="open", paths=[str(pdf(tmp_path / "x.pdf"))])
    assert (names(app), names(new)) == (["a"], ["b", "x"])
    post(app, "ipc/enqueue", mode="open", paths=[str(tmp_path / "a.pdf")])
    assert (names(app), names(new)) == (["a"], ["b", "x"]) and app.shown[-1] is app.app_state
    post(app, "window/shared", focused=True)
    post(app, "ipc/enqueue", mode="open", paths=[str(pdf(tmp_path / "y.pdf"))])
    assert (names(app), names(new)) == (["a", "y"], ["b", "x"])


def test_one_file_is_not_open_in_two_windows(app, tmp_path):
    """Both copies would be saved to the same place, and the later one would win without a word."""
    ids = open_files(app, tmp_path, "a", "b", "c")
    post(app, "window/detach", tabs=[ids["b"], ids["c"]], handoff={})
    (new,) = app.opened
    answer = post(app, "doc/open", path=str(tmp_path / "c.pdf"), new_tab=True)
    assert answer["code"] == "OTHER_WINDOW" and names(app) == ["a"]
    assert app.shown == [new.app_state] and new.app_state.active_tab_id == ids["c"]
    assert poll(new)["event"]["payload"] == {"already_open": True}


def test_windows_share_settings_merge_list_and_downloads(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b")
    post(app, "window/detach", tabs=[ids["b"]], handoff={})
    (new,) = app.opened
    assert "settings" not in poll(new)
    post(app, "workspace/settings", favorites=["ocr"])
    post(app, "preferences/theme", mode="dark")
    assert poll(new)["settings"] == 2 and "settings" not in poll(app)
    shared = post(new, "window/shared")
    assert shared["preferences"]["favorites"] == ["ocr"] and shared["theme"] == "dark"

    post(new, "merge/add", paths=[str(tmp_path / "a.pdf")])
    assert post(app, "window/shared")["merge_queue"]["count"] == 1

    made = post(new, "tools/split", ids["b"], every_n=1)
    new.window_closed()
    with urllib.request.urlopen(app.url.rstrip("/") + made["download_url"]) as answer:
        assert answer.read(2) == b"PK"


def test_cleaning_up_spares_the_documents_of_every_window(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b")
    post(app, "window/detach", tabs=[ids["b"]], handoff={})
    (new,) = app.opened
    own = {s.work_dir for s in (app.app_state.tabs[ids["a"]], new.app_state.tabs[ids["b"]])}
    for window in (app.app_state, new.app_state):
        assert own <= {type(next(iter(own)))(p) for p in window._active_temp_dirs()}


def test_an_update_waits_for_the_other_windows(app, tmp_path, monkeypatch):
    ids = open_files(app, tmp_path, "a", "b")
    post(app, "window/detach", tabs=[ids["b"]], handoff={})
    app.app_state.destroy_window = lambda: None
    monkeypatch.setattr(app.app_state.updates, "request", lambda *a: pytest.fail("updated"))
    answer = post(app, "workspace/exit", tabs=app.app_state.get_tabs_state(), update="x")
    assert "先關閉其他" in answer["error"] and not app.app_state.exit_allowed.is_set()


def test_a_new_window_stays_on_the_screen_where_the_tab_was_dropped():
    screen, second = (0, 0, 1920, 1040), (1920, 0, 3840, 1040)
    assert fit_window((800, 200), (1000, 700), screen) == (650, 184, 1000, 700)
    assert fit_window((1900, 1030), (1000, 700), screen) == (920, 340, 1000, 700)
    assert fit_window((1930, 5), (1000, 700), second) == (1920, 0, 1000, 700)
    assert fit_window((100, 100), (4000, 3000), screen) == (0, 0, 1920, 1040)


browser_test = pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")


class Pages:
    """The windows as pages of one browser."""

    def __init__(self, app, playwright):
        self.app = app
        self.browser = playwright.chromium.launch(channel="chrome")
        self.context = self.browser.new_context(viewport={"width": 1400, "height": 820})
        self.errors = []
        self.first = self.open(app)

    def open(self, server):
        from playwright.sync_api import expect

        page = self.context.new_page()
        page.set_default_timeout(12000)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.goto(server.url)
        expect(page.locator("#splash-overlay")).to_be_hidden()
        return page

    def new(self, follows=True):
        page = self.first
        for _ in range(100):
            if self.app.opened:
                server = self.app.opened.pop()
                assert server.follows is follows
                return self.open(server)
            page.wait_for_timeout(50)
        raise AssertionError("no new window")


def tab_of(page, name):
    return page.locator("#doc-tabs-strip .doc-tab", has_text=f"{name}.pdf")


def shows(page, *names):
    from playwright.sync_api import expect

    expect(page.locator("#doc-tabs-strip .doc-tab-title")).to_have_text([f"{name}.pdf" for name in names])


def titles(page):
    return [t.strip() for t in page.locator("#doc-tabs-strip .doc-tab-title").all_inner_texts()]


def draw(page, canvas, x=60):
    page.click('#edit-rail [data-canvas-tool="rect"]')
    box = canvas.bounding_box()
    page.mouse.move(box["x"] + x, box["y"] + 60)
    page.mouse.down()
    page.mouse.move(box["x"] + x + 80, box["y"] + 120, steps=4)
    page.mouse.up()
    page.click('#edit-rail [data-canvas-tool=""]')


def pull(page, tab, dx=10, dy=70):
    """Press on a tab and move it. The button stays down."""
    box = tab.bounding_box()
    x, y = box["x"] + 30, box["y"] + 10
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=6)


@browser_test
def test_a_tab_pulled_down_a_little_is_a_window_with_its_edits(app, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a", "b", "c")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        expect(page.locator("#page-total-label")).to_have_text("2")
        canvas = page.locator(".preview-canvas-wrap").first
        draw(page, canvas)
        draw(page, canvas, 200)
        page.keyboard.press("Control+z")
        assert page.evaluate("FoldPDFEditor.pending().edits") == 1

        # Still at the tab bar, and called off with Esc: nothing happens.
        pull(page, tab_of(page, "c"), dy=25)
        expect(page.locator(".tab-ghost")).to_have_text("c.pdf")
        page.keyboard.press("Escape")
        expect(page.locator(".tab-ghost")).to_have_count(0)
        page.mouse.move(700, 500, steps=4)
        page.mouse.up()
        page.wait_for_timeout(300)
        assert titles(page) == ["a.pdf", "b.pdf", "c.pdf"] and not app.opened

        # The window is there while the button is still down. This used to make a split of the document.
        pull(page, tab_of(page, "c"))
        new = pages.new()
        expect(page.locator("#doc-tabs-strip .doc-tab")).to_have_count(2)
        page.mouse.up()
        expect(page.locator(".doc-tab.active")).to_contain_text("b.pdf")
        expect(page.locator(".doc-tab-split-group")).to_have_count(0)
        expect(page.locator("#loading-overlay")).to_be_hidden()
        expect(page.locator(".tab-ghost")).to_have_count(0)
        assert page.evaluate("FoldPDFEditor.pending().edits") == 0

        shows(new, "c")
        expect(new.locator(".doc-tab .dirty-dot")).to_be_visible()
        assert new.evaluate("FoldPDFEditor.pending().edits") == 1
        new.keyboard.press("Control+y")
        assert new.evaluate("FoldPDFEditor.pending().edits") == 2
        new.keyboard.press("Control+z")
        new.keyboard.press("Control+z")
        assert new.evaluate("FoldPDFEditor.pending().edits") == 0

        # The only document takes its window along instead of leaving an empty one.
        moved = []
        app.app_state.group.windows[-1].move_window = app.app_state.group.windows[0].move_window = lambda: moved.append(1)
        pull(new, tab_of(new, "c"))
        new.wait_for_timeout(400)
        new.mouse.up()
        assert moved == [1] and titles(new) == ["c.pdf"] and len(app.app_state.group.windows) == 2
        tab_of(new, "c").click(button="right")
        expect(new.locator(".ctx-item", has_text="移到新視窗")).to_be_disabled()
        assert not pages.errors, pages.errors
        pages.browser.close()


@browser_test
def test_a_split_pulled_out_stays_a_split(app, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a", "b", "c")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        tab_of(page, "a").click()
        expect(page.locator(".doc-tab.active")).to_contain_text("a.pdf")
        tab_of(page, "b").click(button="right")
        page.locator(".ctx-item", has_text="加入分割：a").click()
        right = page.frame_locator("#split-pane-frame")
        expect(right.locator(".preview-canvas-wrap").first).to_be_visible()
        draw(page, page.locator("#reader-main-col .preview-canvas-wrap").first)
        draw(page, right.locator(".preview-canvas-wrap").first)
        child = "document.getElementById('split-pane-frame').contentWindow.FoldPDFEditor.pending().edits"
        assert page.evaluate("FoldPDFEditor.pending().edits") == page.evaluate(child) == 1

        pull(page, tab_of(page, "b"))
        new = pages.new()
        page.mouse.up()
        expect(page.locator("#doc-tabs-strip .doc-tab")).to_have_count(1)
        expect(page.locator(".doc-tab.active")).to_contain_text("c.pdf")
        expect(page.locator("#split-pane-host")).to_be_hidden()

        expect(new.locator(".doc-tab-split-group.active .doc-tab-title")).to_have_text(["a.pdf", "b.pdf"])
        expect(new.frame_locator("#split-pane-frame").locator(".preview-canvas-wrap").first).to_be_visible()
        new.wait_for_function(child + " === 1")
        assert new.evaluate("FoldPDFEditor.pending().edits") == 1
        # Undo reaches the drawing on either side.
        expect(new.locator(".split-half-right")).to_have_class("doc-tab split-half split-half-right is-focused")
        new.click("#btn-undo")
        new.wait_for_function(child + " === 0")
        assert new.evaluate("FoldPDFEditor.pending().edits") == 1
        assert not pages.errors, pages.errors
        pages.browser.close()


@browser_test
@pytest.mark.parametrize("side", ["left", "right", "none"])
@pytest.mark.parametrize("handle", ["document", "empty side"])
def test_a_split_with_an_empty_side_is_pulled_out_as_it_is(app, tmp_path, side, handle):
    """Only the document went along before, and a split without documents could not be pulled out at all."""
    from playwright.sync_api import expect, sync_playwright

    if side == "none" and handle == "document":
        pytest.skip("There is none")
    open_files(app, tmp_path, "a", "b")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        expect(page.locator(".doc-tab.active")).to_contain_text("b.pdf")
        page.click("#tab-home")
        page.locator("text=雙文件並排編輯").first.click()
        shown = page.locator(".doc-tab-split-group.active .doc-tab-title")
        expect(shown).to_have_text(["＋ 選擇左側…", "＋ 選擇右側…"])
        names = ["＋ 選擇左側…", "＋ 選擇右側…"]
        if side != "none":
            page.locator(f"#split-{side}-tabs button", has_text="b.pdf").click()
            names[side == "right"] = "b.pdf"
            expect(shown).to_have_text(names)
        if side == "right":
            expect(page.frame_locator("#split-pane-frame").locator(".preview-canvas-wrap").first).to_be_visible()
        pull(page, tab_of(page, "b") if handle == "document" else page.locator(".doc-tab.is-placeholder").first)
        new = pages.new()
        page.mouse.up()
        expect(page.locator(".doc-tab-split-group")).to_have_count(0)
        left = ["a.pdf"] if side != "none" else ["a.pdf", "b.pdf"]
        expect(page.locator("#doc-tabs-strip .doc-tab-title")).to_have_text(left)
        expect(page.locator(".doc-tab.active")).to_contain_text(left[-1])
        expect(page.locator("#page-total-label")).to_have_text("2")

        expect(new.locator(".doc-tab-split-group.active .doc-tab-title")).to_have_text(names)
        for part, box in (("left", "#split-left-empty"), ("right", "#split-empty-state")):
            expect(new.locator(box)).to_be_hidden() if part == side else expect(new.locator(box)).to_be_visible()
        if side == "right":
            expect(new.frame_locator("#split-pane-frame").locator(".preview-canvas-wrap").first).to_be_visible()
        assert not pages.errors, pages.errors
        pages.browser.close()


@browser_test
def test_the_last_document_can_leave_an_empty_split_behind(app, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        page.click("#tab-home")
        page.locator("text=雙文件並排編輯").first.click()
        expect(page.locator(".doc-tab-split-group.active")).to_have_count(1)
        tab_of(page, "a").click()
        expect(page.locator(".doc-tab.active")).to_contain_text("a.pdf")
        pull(page, tab_of(page, "a"))
        new = pages.new()
        page.mouse.up()
        shows(new, "a")
        expect(page.locator(".doc-tab-split-group.active .doc-tab-title")).to_have_text(["＋ 選擇左側…", "＋ 選擇右側…"])
        assert not pages.errors, pages.errors
        pages.browser.close()


@browser_test
def test_a_tab_goes_into_the_split_on_the_screen_or_out_of_the_window(app, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a", "b", "c", "d")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        shown = page.locator(".doc-tab-split-group.active .doc-tab-title")
        tab_of(page, "a").click()
        expect(page.locator(".doc-tab.active")).to_contain_text("a.pdf")
        tab_of(page, "b").click(button="right")
        page.locator(".ctx-item", has_text="加入分割").first.click()
        expect(shown).to_have_text(["a.pdf", "b.pdf"])

        pull(page, tab_of(page, "c"))
        page.mouse.move(1100, 500, steps=5)
        expect(page.locator("#split-drop-right")).to_have_class("split-drop-shield is-over")
        assert not app.opened
        page.mouse.up()
        expect(shown).to_have_text(["a.pdf", "c.pdf"])

        pull(page, tab_of(page, "d"))
        page.mouse.move(700, 500, steps=5)
        assert not app.opened
        page.mouse.move(1500, 500, steps=5)
        new = pages.new()
        page.mouse.up()
        shows(new, "d")
        expect(shown).to_have_text(["a.pdf", "c.pdf"])
        expect(page.locator("body")).not_to_have_class("is-split-dragging")
        assert not pages.errors, pages.errors
        pages.browser.close()


@browser_test
def test_the_tab_menu_puts_a_document_into_any_split(app, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a", "b", "c", "d")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        shown = page.locator(".doc-tab-split-group.active .doc-tab-title")

        def menu(name):
            page.keyboard.press("Escape")
            tab_of(page, name).click(button="right")
            return [t.split("\n")[-1] for t in page.locator(".ctx-item").all_inner_texts()]

        # The tab on the screen can start one as well. This entry used to be greyed out there.
        assert menu("d")[0] == "加入分割畫面"
        page.locator(".ctx-item").first.click()
        expect(shown).to_have_text(["d.pdf", "＋ 選擇右側…"])
        # A split with room is offered, on the screen or waiting in the tab bar.
        tab_of(page, "a").click()
        expect(page.locator(".doc-tab.active")).to_contain_text("a.pdf")
        assert menu("b")[:2] == ["加入分割：d", "加入分割：a"]
        page.locator(".ctx-item").first.click()
        expect(shown).to_have_text(["d.pdf", "b.pdf"])
        assert menu("c")[:2] == ["加入分割左側", "加入分割右側"]
        page.locator(".ctx-item").first.click()
        expect(shown).to_have_text(["c.pdf", "b.pdf"])
        assert "整組移到新視窗" in menu("b")
        page.locator(".ctx-item", has_text="移到新視窗").click()
        new = pages.new(follows=False)
        expect(new.locator(".doc-tab-split-group.active .doc-tab-title")).to_have_text(["c.pdf", "b.pdf"])
        expect(page.locator("#doc-tabs-strip .doc-tab")).to_have_count(2)

        # A theme chosen in one window shows in the other, and so does the merge list once it is used.
        new.click("#btn-theme-toggle")
        theme = new.evaluate("document.documentElement.dataset.theme")
        expect(page.locator("html")).to_have_attribute("data-theme", theme)
        assert not pages.errors, pages.errors
        pages.browser.close()


def test_a_tab_put_back_before_its_window_has_loaded(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b")
    session = app.app_state.tabs[ids["b"]]
    post(app, "window/detach", tabs=[ids["b"]], handoff={"data": "x"}, follow=True)
    (new,) = app.opened
    closed = threading.Event()
    new.app_state.destroy_window = closed.set
    assert not new.app_state.let_go(app.app_state, 300)  # Its page has nothing to add.
    assert closed.wait(5) and new.app_state.exit_allowed.is_set()
    assert app.app_state.tabs[ids["b"]] is session and app.shown == [app.app_state]
    assert poll(app)["arrivals"] is True
    answer = post(app, "window/arrivals")
    assert answer["arrivals"] == [{"tabs": [ids["b"]], "handoff": {"data": "x"}, "x": 300}] and len(answer["tabs"]) == 2
    new.window_closed()
    assert "arrivals" not in poll(app) and session.work_dir.is_dir()


def test_a_window_that_has_gone_takes_no_tabs(app, tmp_path):
    ids = open_files(app, tmp_path, "a", "b", "c")
    for name in "bc":
        post(app, "window/detach", tabs=[ids[name]], handoff={})
    second, third = app.opened
    post(third, "window/handoff")
    assert third.app_state.let_go(second.app_state, 0) and poll(third)["dock"] is True
    second.window_closed()
    assert "已關閉" in post(third, "window/dock", tabs=[ids["c"]], handoff={})["error"]
    assert names(third) == ["c"] and "dock" not in poll(third) and not third.app_state.exit_allowed.is_set()
    assert not third.app_state.let_go(second.app_state, 0) and not third.app_state.let_go(third.app_state, 0)


def let_go_over(new_server, target, x):
    """What Windows would say: the window was let go over the tab bar of `target`."""
    new_server.app_state.move_window = lambda *_args: (target.app_state, x)
    closed = threading.Event()
    new_server.app_state.destroy_window = closed.set
    return closed


@browser_test
def test_a_window_dragged_onto_a_tab_bar_becomes_a_tab_with_its_edits(app, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a", "b", "c")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        expect(page.locator(".doc-tab.active")).to_contain_text("c.pdf")
        pull(page, tab_of(page, "c"))
        new = pages.new()
        page.mouse.up()
        server = next(s for s in app.app_state.group.servers.values() if s is not app)
        shows(new, "c")
        draw(new, new.locator(".preview-canvas-wrap").first)
        draw(new, new.locator(".preview-canvas-wrap").first, 200)
        new.keyboard.press("Control+z")

        box = tab_of(page, "b").bounding_box()
        closed = let_go_over(server, app, box["x"] + 5)
        pull(new, tab_of(new, "c"))
        new.mouse.up()
        assert closed.wait(10)
        shows(page, "a", "c", "b")
        expect(page.locator(".doc-tab.active")).to_contain_text("c.pdf")
        page.wait_for_function("FoldPDFEditor.pending().edits === 1")
        expect(page.locator(".doc-tab.active .dirty-dot")).to_be_visible()
        page.keyboard.press("Control+y")
        page.wait_for_function("FoldPDFEditor.pending().edits === 2")
        server.window_closed()
        page.wait_for_timeout(300)
        assert page.evaluate("FoldPDFEditor.pending().edits") == 2
        assert not pages.errors, pages.errors
        pages.browser.close()


@browser_test
@pytest.mark.parametrize("kept", ["both", "right", "none"])
def test_a_split_goes_back_as_a_split(app, tmp_path, kept):
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a", "b", "c")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        page.click("#tab-home")
        page.locator("text=雙文件並排編輯").first.click()
        wanted = ["＋ 選擇左側…", "＋ 選擇右側…"]
        shown = page.locator(".doc-tab-split-group.active .doc-tab-title")
        for index, side, name in ((1, "right", "b"), (0, "left", "a")):
            if kept == "both" or kept == side:
                page.locator(f"#split-{side}-tabs button", has_text=f"{name}.pdf").click()
                wanted[index] = f"{name}.pdf"
                expect(shown).to_have_text(wanted)
        page.locator(".split-half-left").click(button="right")
        page.locator(".ctx-item", has_text="移到新視窗").click()
        new = pages.new(follows=False)
        server = next(s for s in app.app_state.group.servers.values() if s is not app)
        other = new.locator(".doc-tab-split-group.active .doc-tab-title")
        expect(other).to_have_text(wanted)
        expect(page.locator(".doc-tab-split-group")).to_have_count(0)
        if kept != "none":
            expect(new.frame_locator("#split-pane-frame").locator(".preview-canvas-wrap").first).to_be_visible()

        # The page can also be told by the server, when the window was pulled out and put back in one go.
        closed = let_go_over(server, app, 5000)
        assert server.app_state.let_go(app.app_state, 5000)
        assert closed.wait(10)
        expect(shown).to_have_text(wanted)
        assert sorted(titles(page)) == sorted({"a.pdf", "b.pdf", "c.pdf"} | set(wanted))
        assert not pages.errors, pages.errors
        pages.browser.close()


@browser_test
def test_documents_of_a_former_split_stay_together(app, tmp_path):
    """The right one went back to its old place, maybe out of sight, and only the left one seemed to be left."""
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, *"abcdefgh")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        page.set_viewport_size({"width": 1000, "height": 700})

        def split():
            tab_of(page, "a").click()
            expect(page.locator(".doc-tab.active")).to_contain_text("a.pdf")
            tab_of(page, "h").scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            tab_of(page, "h").click(button="right")
            page.locator(".ctx-item", has_text="加入分割").first.click()
            expect(page.locator(".doc-tab-split-group.active .doc-tab-title")).to_have_text(["a.pdf", "h.pdf"])

        def apart(shown):
            shows(page, "a", "h", *"bcdefg")
            expect(page.locator(".doc-tab-split-group")).to_have_count(0)
            expect(page.locator(".doc-tab.active")).to_contain_text(f"{shown}.pdf")
            strip = page.locator("#doc-tabs-strip").bounding_box()
            for name in "ah":
                box = tab_of(page, name).bounding_box()
                assert strip["x"] - 2 <= box["x"] and box["x"] + box["width"] <= strip["x"] + strip["width"] + 2, name

        for half in ("a", "h"):
            split()
            tab_of(page, half).scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            tab_of(page, half).click(button="right")
            page.locator(".ctx-item", has_text="解除分割").click()
            apart(half)
        # With the button in the menu of the toolbar the side in use stays.
        split()
        page.locator(".split-half-right").click()
        page.click("#btn-split-view")
        page.click("#btn-split-close")
        apart("h")

        # A split with an empty side leaves its document and not the home page.
        page.click("#tab-home")
        page.locator("text=雙文件並排編輯").first.click()
        page.locator("#split-right-tabs button", has_text="d.pdf").click()
        expect(page.frame_locator("#split-pane-frame").locator(".preview-canvas-wrap").first).to_be_visible()
        # Scrolling closes the menu, also when the test scrolls to reach the tab.
        tab_of(page, "d").scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        tab_of(page, "d").click(button="right")
        page.locator(".ctx-item", has_text="解除分割").click()
        expect(page.locator(".doc-tab.active")).to_contain_text("d.pdf")
        expect(page.locator("#reader-scroll .preview-canvas-wrap").first).to_be_visible()
        assert not pages.errors, pages.errors
        pages.browser.close()


def test_an_empty_window_receives_the_next_file(app, tmp_path):
    open_files(app, tmp_path, "a")
    assert post(app, "window/new") == {"ok": True}
    (new,) = app.opened
    assert names(app) == ["a"] and names(new) == [] and not new.follows
    post(app, "ipc/enqueue", mode="open", paths=[str(pdf(tmp_path / "x.pdf"))])
    assert names(app) == ["a"] and names(new) == ["x"]

    def fail(*_args):
        raise RuntimeError("no window")

    app.app_state.group.open_native = fail
    assert "無法開啟新視窗" in post(app, "window/new")["error"]
    assert len(app.app_state.group.windows) == len(app.app_state.group.servers) == 2


@browser_test
def test_a_new_window_from_the_file_menu_and_the_keyboard(app, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a", "b")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        page.click("#file-button")
        expect(page.locator("#file-window")).to_have_text("開新視窗Ctrl+Shift+N")
        page.click("#file-window")
        new = pages.new(follows=False)
        expect(new.locator("#stage-home")).to_be_visible()
        assert titles(new) == [] and titles(page) == ["a.pdf", "b.pdf"]
        # Also from the right side of a split, which is a page of its own
        tab_of(page, "a").click(button="right")
        page.locator(".ctx-item", has_text="加入分割").first.click()
        right = page.frame_locator("#split-pane-frame").locator(".preview-canvas-wrap").first
        expect(right).to_be_visible()
        right.click()
        page.keyboard.press("Control+Shift+N")
        shows(pages.new(follows=False))
        assert len(app.app_state.group.windows) == 3 and not app.opened
        assert not pages.errors, pages.errors
        pages.browser.close()


@browser_test
def test_a_tab_is_pulled_onto_the_box_of_a_tool_or_still_out_of_the_window(app, tmp_path):
    """A tab on its way to the box of the merge or the comparison became a window of its own before it got there."""
    from playwright.sync_api import expect, sync_playwright

    open_files(app, tmp_path, "a", "b", "c")
    with sync_playwright() as pw:
        pages = Pages(app, pw)
        page = pages.first
        page.click('#tool-rail-list [data-open-drawer="merge"]')
        zone = page.locator("#merge-dropzone")
        page.wait_for_timeout(400)
        box = zone.bounding_box()
        pull(page, tab_of(page, "a"))
        page.mouse.move(box["x"] + 60, box["y"] + 20, steps=8)
        expect(zone).to_have_class(re.compile("is-over"))
        page.mouse.up()
        expect(page.locator("#merge-list .merge-row")).to_have_count(1)
        expect(zone).not_to_have_class(re.compile("is-over"))
        shows(page, "a", "b", "c")
        # Let go anywhere else it is a window, as ever.
        pull(page, tab_of(page, "a"))
        page.mouse.move(600, 400, steps=4)
        page.mouse.up()
        assert pages.new()
        shows(page, "b", "c")
        assert not pages.errors, pages.errors
        pages.browser.close()
