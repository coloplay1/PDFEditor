"""Things drawn on pages: their order, their text, and that they can still be changed after pages change or are saved"""
import base64
import io
import json
import re
import urllib.request

import numpy as np
import pypdf
import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from foldpdf.editor_ops import apply_annotations
from foldpdf.server import FoldPDFServer
from tests.drawing_steps import PASTE, Work, of_file, same, shot
from tests.test_speech import App, browser_test
from tests.test_windows import post
from tests.until import at_rest, until

LONG = "操作步驟說明：請先開啟設定視窗，再選擇網路與網際網路，確認 IP address 是否為自動取得。" * 3
BOX = dict(type="textbox", page_index=0, nx=0.1, ny=0.1, nw=0.4, nh=0.05, font_size=13, color="#000000", bg_color="#FFFFFF")


def document(path, pages=1, size=(595, 842)):
    c = canvas.Canvas(str(path), pagesize=size)
    for i in range(pages):
        c.drawString(72, size[1] - 60, f"Page {i + 1}")
        c.showPage()
    c.save()
    return path


def text(path, page=0):
    return "".join(pypdf.PdfReader(path).pages[page].extract_text().split())


# --- In the file -----------------------------------------------------------

def test_all_of_the_text_of_a_box_is_saved(tmp_path):
    """What did not fit into the frame was left out without a word."""
    apply_annotations(document(tmp_path / "a.pdf"), tmp_path / "b.pdf", [{**BOX, "text": LONG}])
    assert "".join(LONG.split()) in text(tmp_path / "b.pdf")
    # The lines are those of the screen, also the empty ones. Lines that do not belong to the text are not used.
    lines = ["  first", "", "second line"]
    apply_annotations(tmp_path / "a.pdf", tmp_path / "c.pdf", [{**BOX, "text": "  first\n\nsecond line", "lines": lines}])
    rows = {}
    pypdf.PdfReader(tmp_path / "c.pdf").pages[0].extract_text(visitor_text=lambda t, cm, tm, f, s: rows.setdefault(t.strip(), tm[5]))
    assert rows["first"] - rows["second line"] == pytest.approx(2 * 13 * 1.28, abs=0.1)
    apply_annotations(tmp_path / "a.pdf", tmp_path / "d.pdf", [{**BOX, "text": "right", "lines": ["wrong"]}])
    assert "right" in text(tmp_path / "d.pdf") and "wrong" not in text(tmp_path / "d.pdf")


def test_what_was_drawn_last_is_on_top_and_changed_words_are_below(tmp_path):
    area = dict(page_index=0, nx=0.2, ny=0.2, nw=0.4, nh=0.2)
    plain = io.BytesIO()
    Image.new("RGB", (20, 20), "#ffff00").save(plain, "PNG")
    picture = {**area, "type": "image", "image_base64": base64.b64encode(plain.getvalue()).decode()}
    line = {**area, "type": "rect", "color": "#ff0000", "stroke_width": 8}
    words = {**area, "type": "text_edit", "text": "X", "bg_color": "#0000ff", "color": "#0000ff", "font_size": 10}

    def left_edge(*items):
        apply_annotations(document(tmp_path / "a.pdf"), tmp_path / "b.pdf", items)
        image = of_file(tmp_path / "b.pdf", 1)[0]
        return tuple((image[int(0.3 * image.shape[0]), int(0.2 * image.shape[1]) + 2] > 128).tolist())

    red, yellow = (True, False, False), (True, True, False)
    assert left_edge(picture, line) == red and left_edge(line, picture) == yellow
    assert left_edge(line, picture, words) == yellow and left_edge(line, words) == red


def test_pictures_are_saved_as_they_are(tmp_path):
    """Photos were packed again and grew to five times their size, and saving many screenshots took long."""
    noise = np.random.RandomState(1).randint(0, 255, (300, 400, 3)).astype("uint8")

    def saved(image, kind, **options):
        packed = io.BytesIO()
        image.save(packed, kind, **options)
        item = dict(type="image", page_index=0, nx=0.1, ny=0.1, nw=0.5, nh=0.3, image_base64=base64.b64encode(packed.getvalue()).decode())
        apply_annotations(document(tmp_path / "a.pdf"), tmp_path / "b.pdf", [item, {**item, "ny": 0.5}])
        size = (tmp_path / "b.pdf").stat().st_size - (tmp_path / "a.pdf").stat().st_size
        return pypdf.PdfReader(tmp_path / "b.pdf").pages[0].images[0].image.convert("RGB"), size / len(packed.getvalue())

    for kind in ("PNG", "JPEG"):
        image, share = saved(Image.fromarray(noise), kind)
        assert image.size == (400, 300) and share < 1.1
    assert np.array_equal(np.asarray(saved(Image.fromarray(noise), "PNG")[0]), noise)
    way = Image.Exif()
    way[0x0112] = 6  # Held upright: the browser shows it turned, and so does the file.
    assert saved(Image.fromarray(noise), "JPEG", exif=way)[0].size == (300, 400)


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_everything_turns_with_its_page(tmp_path, turn):
    """Drawn on the upright page and then turned, it looks like the turned page of a file with the same things."""
    items = [
        {**BOX, "text": LONG}, dict(type="image", page_index=0, nx=0.5, ny=0.5, nw=0.4, nh=0.2, image_base64=shot(300, 120, "#ffe0c0", "A")),
        dict(type="ink", page_index=0, points=[[0.55, 0.55], [0.8, 0.65]], color="#e11d48", stroke_width=3),
        dict(type="rect", page_index=0, nx=0.6, ny=0.6, nw=0.2, nh=0.05, color="#00695f", stroke_width=2),
        dict(type="ellipse", page_index=0, nx=0.1, ny=0.7, nw=0.2, nh=0.1, color="#00695f", stroke_width=2),
        dict(type="highlight", page_index=0, nx=0.1, ny=0.05, nw=0.3, nh=0.03, color="#fde047"),
        dict(type="note", page_index=0, nx=0.6, ny=0.1, nw=0.2, nh=0.1, text="便利貼"),
    ]
    import pikepdf

    apply_annotations(document(tmp_path / "a.pdf"), tmp_path / "upright.pdf", items)
    with pikepdf.open(tmp_path / "a.pdf") as pdf:
        pdf.pages[0].Rotate = turn
        pdf.save(tmp_path / "t.pdf")
    apply_annotations(tmp_path / "t.pdf", tmp_path / "turned.pdf", [{**item, "turn": turn} for item in items])
    [upright], [turned] = of_file(tmp_path / "upright.pdf", 1), of_file(tmp_path / "turned.pdf", 1)
    back = np.rot90(turned, turn // 90)
    assert back.shape == upright.shape and (np.abs(back - upright).max(axis=2) > 120).mean() < 0.006


# --- On the server ---------------------------------------------------------

@pytest.fixture
def server(tmp_path):
    server = FoldPDFServer()
    server.start()
    server.app_state.open_in_new_tab(document(tmp_path / "a.pdf", 3))
    yield server
    server.stop()


def test_saving_leaves_the_open_document_alone(server, tmp_path):
    session, items = server.app_state.session, [{**BOX, "text": "DRAWN"}]
    before = session.get_state()
    for name in ("one", "two"):
        state = post(server, "doc/save", annotations=items, target_path=str(tmp_path / f"{name}.pdf"))["document"]
        assert not state["dirty"] and state["pages"] == before["pages"] and state["history"] == before["history"]
        assert text(tmp_path / f"{name}.pdf").count("DRAWN") == 1
    assert "DRAWN" not in text(session.materialize_temp_pdf())


def test_drawings_find_the_page_they_belong_to(server, tmp_path):
    session = server.app_state.session
    places = [page["place"] for page in session.get_state()["pages"]]
    item = {**BOX, "text": "DRAWN", "page_index": 1, "place": places[1]}
    uids = [page["uid"] for page in session.pages]
    post(server, "doc/reorder", ordered_uids=[uids[1], uids[2], uids[0]])
    post(server, "doc/save", annotations=[item], target_path=str(tmp_path / "moved.pdf"))
    assert ["DRAWN" in text(tmp_path / "moved.pdf", i) for i in range(3)] == [True, False, False]
    post(server, "doc/delete", uids=[uids[1]])
    post(server, "doc/save", annotations=[item], target_path=str(tmp_path / "gone.pdf"))
    assert not any("DRAWN" in text(tmp_path / "gone.pdf", i) for i in range(2))
    # New content on the same pages leaves the places as they are, also after undoing it.
    post(server, "doc/undo")
    post(server, "tools/watermark", text="W", preview_only=True)
    state = session.get_state()
    assert [page["place"] for page in state["pages"]] == [places[1], places[2], places[0]]
    assert len({page["uid"] for page in state["pages"]} | set(uids)) == 6


def test_steps_are_numbered_for_good(server):
    session = server.app_state.session
    first = session.get_state()["step"]
    post(server, "doc/insert_blank")
    second = session.get_state()["step"]
    post(server, "doc/undo")
    assert session.get_state()["step"] == first < second
    post(server, "doc/insert_blank")
    assert session.get_state()["step"] > second


def test_a_thumbnail_shows_what_is_drawn(server):
    uid = server.app_state.session.pages[0]["uid"]
    request = urllib.request.Request(server.url + "api/doc/page/drawn", json.dumps({"uid": uid, "scale": 0.4, "annotations": [
        dict(type="highlight", page_index=0, nx=0, ny=0, nw=1, nh=1, color="#ff0000", opacity=0.8)]}).encode(),
        {"Content-Type": "application/json", "X-FoldPDF-Token": server.app_state.token})
    from tests.drawing_steps import looks

    [image] = looks([urllib.request.urlopen(request).read()])
    assert image[..., 0].mean() > image[..., 1].mean() + 100


def test_the_copy_for_a_crash_takes_each_picture_once(server):
    state = server.app_state
    ident, folder = state.session.recovery_id, state.workspace.backups / state.session.recovery_id

    def copy(drafts, **pictures):
        return post(server, "workspace/checkpoint", tab_id=state.active_tab_id, revision=state.session.revision, drafts=drafts,
                    redactions=[], pictures=pictures)["status"]

    one, two = {"id": "1", "type": "image", "picture": "p_00000001"}, {"id": "2", "type": "image", "picture": "p_00000002"}
    assert copy([one], p_00000001="data:one") == "saved"
    assert copy([one, two], p_00000002="data:two") == "saved" and "data:" not in (folder / "state.json").read_text()
    assert copy([two]) == "saved" and [f.name for f in folder.glob("p_*")] == ["p_00000002.txt"]
    assert copy([one]) == "missing" and copy([{**one, "picture": "../../x"}], **{"../../x": "bad"}) == "missing"
    state.workspace.active.clear()
    assert state.workspace.restore(ident, state.new_session())["drafts"] == [{"id": "2", "type": "image", "image_base64": "data:two"}]


# --- In the window -----------------------------------------------------------

def blank(page):
    # The tab has its own zoom when it opens. What is chosen before that is not for it.
    before = page.locator("#doc-tabs-strip .doc-tab").count()
    page.click("#btn-new-tab")
    page.wait_for_function("""n => { const all = document.querySelectorAll("#doc-tabs-strip .doc-tab");
        return all.length > n && all[all.length - 1].classList.contains("active"); }""", arg=before)
    at_rest(page.locator(".page-overlay-layer").first)
    page.locator("#zoom-select").select_option("fit-page")
    return at_rest(page.locator(".page-overlay-layer").first)


def drag(page, tool, start, end):
    if tool:
        page.click(f'#edit-rail [data-canvas-tool="{tool}"]')
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=5)
    page.mouse.up()


def count(page):
    return page.evaluate("FoldPDFEditor.pending().edits")


@browser_test
def test_an_arrow_on_a_screenshot_is_seen_while_editing(tmp_path):
    """It lay below the picture on the screen and above it in the file."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        blank(page)
        page.evaluate(PASTE, shot(500, 300, "#ffffc0"))
        box = at_rest(page.locator(".kind-image"))
        drag(page, "rect", (box["x"] + 40, box["y"] + 40), (box["x"] + 200, box["y"] + 110))
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        frame = at_rest(page.locator(".shape-hit"))  # The bar of the tool has moved the page.
        at = {"x": frame["x"] + frame["width"] / 2, "y": frame["y"] + frame["height"] - 6}
        on_top = "({ x, y }) => document.elementFromPoint(x, y).getAttribute('class')"
        assert until(lambda: page.evaluate(on_top, at), lambda name: name == "shape-hit") == "shape-hit"
        # And what comes afterwards covers the rectangle.
        from tests.test_picture_pages import DROP

        page.evaluate(DROP, [[["b.png", "image/png", shot(500, 300, "#c0ffff")]], at["x"], at["y"], False])
        until(lambda: count(page) == 3)
        assert "kind-image" in page.evaluate(on_top, at)
        assert not app.errors


@browser_test
def test_the_lines_of_a_text_box_are_the_same_at_every_zoom_and_in_the_file(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        sheet = blank(page)
        drag(page, "textbox", (sheet["x"] + 60, sheet["y"] + 60), (sheet["x"] + 330, sheet["y"] + 100))
        page.keyboard.type(LONG)
        page.keyboard.press("Control+Enter")
        rows = page.locator(".textbox-content > div")
        until(lambda: rows.count() > 5)
        first = rows.all_inner_texts()
        for zoom in ("50%", "75%", "100%", "150%", "200%"):
            page.locator("#zoom-select").select_option(label=zoom)
            page.wait_for_timeout(300)
            assert rows.all_inner_texts() == first, zoom
            frame = page.locator(".kind-textbox").bounding_box()
            last = rows.last.bounding_box()
            assert last["y"] + last["height"] <= frame["y"] + frame["height"] + 2  # Nothing hangs out of it.
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
        saved = [line for line in pypdf.PdfReader(download.value.path()).pages[0].extract_text().split("\n") if line]
        assert ["".join(line.split()) for line in saved] == ["".join(line.split()) for line in first]
        expect(page.locator("#status-save")).to_have_text("已儲存")


@browser_test
def test_the_first_page_can_be_changed_after_a_second_one_was_added(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        blank(page)
        page.evaluate(PASTE, shot(300, 200, "#ffe0c0"))
        until(lambda: count(page) == 1)
        undo, redo, pages = page.locator("#btn-undo"), page.locator("#btn-redo"), page.locator(".reader-page-item")
        page.click("#btn-insert-blank")
        expect(pages).to_have_count(2)
        assert count(page) == 1
        page.evaluate(PASTE, shot(300, 200, "#c0e0ff"))  # On the second page
        until(lambda: count(page) == 2)
        # Back in the order in which it was done: the second picture, the page, the first picture.
        for edits, sheets in ((1, 2), (1, 1), (0, 1)):
            undo.click()
            expect(pages).to_have_count(sheets)
            assert until(lambda: count(page) == edits, seconds=2)
        expect(undo).to_be_disabled()
        for edits, sheets in ((1, 1), (1, 2), (2, 2)):
            redo.click()
            expect(pages).to_have_count(sheets)
            assert until(lambda: count(page) == edits, seconds=2)
        expect(redo).to_be_disabled()
        # After something new nothing that was undone comes back.
        undo.click()
        undo.click()
        expect(pages).to_have_count(1)
        page.evaluate(PASTE, shot(100, 80, "#00ff00"))
        until(lambda: count(page) == 2)
        expect(redo).to_be_disabled()
        assert not app.errors


@browser_test
def test_saved_objects_can_be_changed_and_saved_again(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        blank(page)
        status, dot = page.locator("#status-save"), page.locator(".doc-tab.active .dirty-dot")
        page.evaluate(PASTE, shot(300, 200, "#ffe0c0"))
        until(lambda: count(page) == 1)

        def save():
            with page.expect_download() as download:
                page.keyboard.press("Control+s")
            expect(status).to_have_text("已儲存")
            return pypdf.PdfReader(download.value.path()).pages[0]

        assert len(save().images) == len(save().images) == 1
        expect(dot).to_be_hidden()
        page.locator(".kind-image").click()
        page.keyboard.press("Shift+ArrowRight")
        expect(status).to_have_text("尚未儲存")
        page.click("#btn-undo")
        expect(status).to_have_text("已儲存")
        page.click("#btn-redo")
        expect(status).to_have_text("尚未儲存")
        save()
        page.click("#btn-undo")  # Also what was saved can be undone.
        page.click("#btn-undo")
        assert count(page) == 0
        expect(status).to_have_text("尚未儲存")
        assert not save().images
        # A tab with everything saved closes without a question about lost changes.
        page.click("#btn-redo")
        save()
        page.locator(".doc-tab.active .tab-close, .doc-tab.active [title*=關閉]").first.click()
        expect(page.locator("#close-tab-dirty-warn")).to_be_hidden()
        assert not app.errors


@browser_test
def test_a_tool_can_be_undone_back_to_objects(tmp_path):
    """Tools work on the document with everything in it. Undone, the pictures can be moved again."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 2)) as app:
        page = app.page
        page.evaluate(PASTE, shot(300, 200, "#ffe0c0"))
        until(lambda: count(page) == 1)
        assert page.evaluate("FoldPDFEditor.commitAnnotations()")
        assert count(page) == 0
        page.click("#btn-undo")
        expect(page.locator(".kind-image")).to_have_count(1)
        page.click("#btn-undo")
        assert until(lambda: count(page) == 0) is True
        page.click("#btn-redo")
        expect(page.locator(".kind-image")).to_have_count(1)
        page.click("#btn-redo")
        expect(page.locator(".kind-image")).to_have_count(0)
        assert len(pypdf.PdfReader(app.server.app_state.session.materialize_temp_pdf()).pages[0].images) == 1


@browser_test
def test_undo_pressed_again_while_a_page_step_is_under_way_is_not_lost(tmp_path):
    """The pages answer after a moment. Edits and pages are one row of steps, so the next press may be for an edit."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        page.evaluate(PASTE, shot(300, 200, "#ffe0c0"))
        assert until(lambda: count(page) == 1)
        page.click("#btn-insert-blank")
        expect(page.locator(".reader-page-item")).to_have_count(2)
        page.evaluate(PASTE, shot(200, 100, "#c0e0ff"))
        assert until(lambda: count(page) == 2)
        slow = lambda route: (page.wait_for_timeout(300), route.continue_())  # noqa: E731
        page.route("**/api/doc/undo", slow)
        page.route("**/api/doc/redo", slow)
        page.evaluate("for (let n = 0; n < 3; n++) document.querySelector('#btn-undo').click()")
        expect(page.locator(".reader-page-item")).to_have_count(1)
        assert until(lambda: count(page) == 0)
        page.evaluate("for (let n = 0; n < 3; n++) document.querySelector('#btn-redo').click()")
        expect(page.locator(".reader-page-item")).to_have_count(2)
        assert until(lambda: count(page) == 2)
        assert not app.errors


@browser_test
@pytest.mark.parametrize("turns", [1, 2, 3])
def test_objects_on_a_turned_page_are_moved_and_resized_where_they_are(tmp_path, turns):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        page.evaluate("document.querySelector('#chk-snap-objects').click()")  # Exactly as far as the pointer goes
        sheet = blank(page)
        drag(page, "rect", (sheet["x"] + 150, sheet["y"] + 200), (sheet["x"] + 260, sheet["y"] + 250))
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.evaluate(PASTE, shot(200, 120, "#ffe0c0"))
        until(lambda: count(page) == 2)
        for n in range(turns):
            page.click("#btn-rotate-right")
            until(lambda: app.server.app_state.session.pages[0]["rotation"] == 90 * (n + 1))
        assert count(page) == 2
        page.locator("#zoom-select").select_option(label="75%")  # Fitted to the window it changes with the bars above.
        for what in (page.locator(".kind-image"), page.locator(".shape-hit")):
            before, sheet = at_rest(what), page.locator(".page-overlay-layer").first.bounding_box()
            x, y = before["x"] + (before["width"] / 2 if "image" in str(what) else 6), before["y"] + before["height"] / 2
            drag(page, None, (x, y), (x + 40, y + 25))
            after, now = what.bounding_box(), page.locator(".page-overlay-layer").first.bounding_box()
            assert after["x"] - now["x"] - before["x"] + sheet["x"] == pytest.approx(40, abs=3)
            assert after["y"] - now["y"] - before["y"] + sheet["y"] == pytest.approx(25, abs=3)
        last = page.locator(".shape-grip").last
        grip = at_rest(last)
        before, sheet = page.locator(".shape-hit").bounding_box(), page.locator(".page-overlay-layer").first.bounding_box()
        middle = (grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
        drag(page, None, middle, (middle[0] + 15, middle[1] + 15))
        now, moved = at_rest(last), page.locator(".page-overlay-layer").first.bounding_box()
        way = [now[axis] - moved[axis] - grip[axis] + sheet[axis] for axis in "xy"]
        assert all(step == pytest.approx(15, abs=3) or abs(step) < 3 for step in way) and max(way) > 10, way
        assert page.locator(".shape-hit").bounding_box() != before
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
        # The picture in the file is where it is on the screen.
        sheet, box = page.locator(".page-overlay-layer").first.bounding_box(), page.locator(".kind-image").bounding_box()
        [image] = of_file(download.value.path(), 1)
        ys, xs = np.where((np.abs(image - (255, 224, 192)).max(axis=2) < 12))
        assert xs.min() / image.shape[1] == pytest.approx((box["x"] - sheet["x"]) / sheet["width"], abs=0.01)
        assert ys.max() / image.shape[0] == pytest.approx((box["y"] + box["height"] - sheet["y"]) / sheet["height"], abs=0.01)
        assert not app.errors


@browser_test
def test_objects_come_back_after_a_crash_with_their_pages(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    server = FoldPDFServer()
    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 2)) as app:
        page, state = app.page, app.server.app_state
        page.evaluate(PASTE, shot(300, 200, "#ffe0c0"))
        until(lambda: count(page) == 1)
        page.click("#btn-insert-blank")
        page.click("#btn-rotate-right")
        until(lambda: state.session.pages[0]["rotation"] or state.session.pages[1]["rotation"])
        look = Work(app, tmp_path).states[0]
        assert until(lambda: any(len(json.loads(f.read_text())["pages"]) == 3 and json.loads(f.read_text())["drafts"]
                                 and any(p["rotation"] for p in json.loads(f.read_text())["pages"])
                                 for f in state.workspace.backups.glob("*/state.json")), seconds=8)
    # The next start finds the copy. Nothing was saved.
    server = FoldPDFServer()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1400, "height": 820})
            page.goto(server.start())
            page.locator("#recover-list button", has_text="復原").click()
            expect(page.locator(".kind-image")).to_have_count(1)
            app.page, app.server = page, server
            assert same(Work(app, tmp_path).states[0], look, 0.0005)
            expect(page.locator("#status-save")).to_have_text("尚未儲存")
            page.click("#btn-insert-blank")
            page.click("#btn-undo")
            expect(page.locator(".reader-page-item")).to_have_count(3)
            assert count(page) == 1
            browser.close()
    finally:
        server.stop()


@browser_test
@pytest.mark.parametrize("seed", [1, 2])
def test_random_work_can_be_undone_repeated_and_saved_at_any_time(tmp_path, seed):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 2, (500, 700))) as app:
        app.page.locator("#zoom-select").select_option("fit-page")
        Work(app, tmp_path, seed).at_random(24)


@browser_test
@pytest.mark.parametrize("split", [False, True])
def test_the_tab_that_closes_is_the_one_that_is_saved(tmp_path, monkeypatch, split):
    """Clicks on tabs wait for each other. One that came before its turn led to another document, which was saved in place
    of the one that was then closed, and what was drawn on that one was lost."""
    import time

    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import _FoldPDFRequestHandler as Handler

    plain, slow = Handler.do_POST, []

    def late(self):
        if slow and self.path.startswith("/api/tabs/switch"):
            time.sleep(0.4)
        plain(self)

    monkeypatch.setattr(Handler, "do_POST", late)
    with sync_playwright() as playwright, App(playwright, *(document(tmp_path / f"{n}.pdf") for n in "abc")) as app:
        page = app.page
        tab = lambda name: page.locator("#doc-tabs-strip .doc-tab", has_text=f"{name}.pdf")  # noqa: E731
        tab("b").click()
        expect(tab("b")).to_have_class(re.compile("active"))
        box = at_rest(page.locator(".page-overlay-layer").first)
        drag(page, "rect", (box["x"] + 60, box["y"] + 160), (box["x"] + 260, box["y"] + 260))
        assert until(lambda: count(page) == 1)
        if split:  # a and b side by side, b on the right
            tab("a").click()
            expect(tab("a")).to_have_class(re.compile("active"))
            tab("b").click(button="right")
            page.locator(".ctx-item", has_text="加入分割").first.click()
            expect(page.frame_locator("#split-pane-frame").locator(".reader-page-item img").first).to_be_visible()
        slow.append(True)
        for name in "cacac":
            tab(name).click()
        tab("b").locator(".tab-close").click()
        with page.expect_download() as saved:
            page.click("#btn-close-tab-save-and-close")
        assert saved.value.suggested_filename == "b.pdf"
        saved.value.save_as(tmp_path / "saved.pdf")
        expect(tab("b")).to_have_count(0)
        assert (of_file(tmp_path / "saved.pdf", 1)[0] < 250).any(axis=2)[90:].sum() > 200  # What was drawn is in it.
        expect(tab("a")).to_have_count(1)
        expect(tab("c")).to_have_count(1)


@browser_test
def test_the_page_lists_are_looked_through_once_for_all_pages(tmp_path):
    """One look for each page took seconds after every click in a document of 1500 pages."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 40)) as app:
        page = app.page
        thumbs = page.locator(".thumb-item[data-uid] .thumb-img-wrap img")
        page.evaluate(PASTE, shot(300, 200, "#ffe0c0"))
        expect(thumbs.first).to_have_attribute("src", re.compile("^blob:"))
        looks = page.evaluate("""async () => {
            const all = document.querySelectorAll, looks = [];
            document.querySelectorAll = function (q) { if (q.includes(".thumb-item[data-uid")) looks.push(q); return all.call(this, q); };
            try {
                window.dispatchEvent(new PointerEvent("pointerup"));
                await new Promise((done) => setTimeout(done, 900));
            } finally { delete document.querySelectorAll; }
            return looks.length; }""")
        assert 1 <= looks <= 2
        # Only the page with the picture is drawn anew, in the list of large pages as well, and it is plain again without it.
        assert thumbs.evaluate_all("(all) => all.filter((e) => e.getAttribute('src')?.startsWith('blob:')).length") == 1
        page.click("#btn-toggle-organize")
        cards = page.locator(".org-card[data-uid] .org-thumb img")
        expect(cards.first).to_have_attribute("src", re.compile("^blob:"))
        page.keyboard.press("Control+z")
        expect(cards.first).not_to_have_attribute("src", re.compile("^blob:"))
        assert not app.errors
