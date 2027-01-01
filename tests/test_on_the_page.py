"""What is written or pasted must be seen: lines and pictures are looked for in the finished pages, not in the content of the PDF.

A line below the edge of the page, or a picture under another one, is still in the file. Its text can be extracted and its
picture counted, so these tests look at the pixels of the saved, printed and exported pages.
"""
import re

import numpy as np
import pypdf
import pytest

from tests.drawing_steps import PASTE, printed_page, shot
from tests.pdfium_guard import picture
from tests.test_drawn_pages import blank, count, document, drag, text
from tests.test_picture_pages import DROP, items, leave
from tests.test_speech import App, browser_test
from tests.until import at_rest, until

LINES = "\n".join(f"第{n:02}項列印測試" for n in range(1, 61))
ORANGE, BLUE, PINK, GREEN, YELLOW = "#ffb060", "#60b0ff", "#ff80c0", "#70e070", "#f0f040"
WIDE = (1920, 1080)


def pages_of(path, scale=2):
    """The pages as another program shows them"""
    return [np.asarray(picture(path, n, scale)).astype(int) for n in range(len(pypdf.PdfReader(path).pages))]


def lines_seen(page, left=0.0, right=1.0):
    """Lines of text that are whole on the page, as (top, foot) in shares of its height. One that is cut reaches the edge."""
    width = page.shape[1]
    dark = (page[:, int(left * width):int(right * width)].max(axis=2) < 140).any(axis=1)
    edges = np.flatnonzero(np.diff(np.r_[False, dark, False].astype(int)))
    rows = [[a, b] for a, b in zip(edges[::2], edges[1::2])]
    joined = []
    for a, b in rows:  # Parts of one character may lie apart by a pixel or two.
        if joined and a - joined[-1][1] <= 3:
            joined[-1][1] = b
        else:
            joined.append([a, b])
    return [(a / len(page), b / len(page)) for a, b in joined if a > 0 and b < len(page) - 1]


def picture_seen(page, color):
    """Where a color is on the page, in its shares (left, top, right, foot), and how much of that place it fills"""
    wanted = [int(color[n:n + 2], 16) for n in (1, 3, 5)]
    here = np.abs(page - wanted).max(axis=2) < 12
    if not here.any():
        return None
    rows, columns = np.flatnonzero(here.any(axis=1)), np.flatnonzero(here.any(axis=0))
    (top, foot), (left, right) = rows[[0, -1]], columns[[0, -1]]
    share = here[top:foot + 1, left:right + 1].mean()
    return (left / page.shape[1], top / page.shape[0], (right + 1) / page.shape[1], (foot + 1) / page.shape[0]), share


def all_seen(pages, drawn, colors):
    """Every picture is where it was put and nothing covers it."""
    assert len(drawn) == len(colors)
    for item, color in zip(drawn, colors):
        found = [picture_seen(page, color) for page in pages]
        assert [n for n, place in enumerate(found) if place] == [item["page_index"]], color
        place, share = found[item["page_index"]]
        assert place == pytest.approx((item["nx"], item["ny"], item["nx"] + item["nw"], item["ny"] + item["nh"]), abs=0.006), color
        assert min(place) > 0 and max(place) < 1
        assert share > 0.93, (color, share)


def apart(drawn):
    for i, a in enumerate(drawn):
        for b in drawn[i + 1:]:
            if a["page_index"] == b["page_index"]:
                assert (a["ny"] + a["nh"] <= b["ny"] or b["ny"] + b["nh"] <= a["ny"]
                        or a["nx"] + a["nw"] <= b["nx"] or b["nx"] + b["nw"] <= a["nx"]), (a["ny"], b["ny"])


def save(page, out, button=None):
    with page.expect_download() as download:
        page.click(button) if button else page.keyboard.press("Control+s")
    download.value.save_as(out)
    return pages_of(out)


def long_box(page, words=LINES, width=200):
    sheet = blank(page)
    drag(page, "textbox", (sheet["x"] + 60, sheet["y"] + 60), (sheet["x"] + 60 + width, sheet["y"] + 90))
    page.keyboard.insert_text(words)
    page.keyboard.press("Control+Enter")
    leave(page)
    return items(page)[0]


# --- Text boxes with more lines than a page ----------------------------------------

@browser_test
def test_lines_below_the_page_are_not_saved_or_printed_unnoticed(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask = app.page, app.page.locator("#app-confirm-dialog")
        box = long_box(page)
        assert box["font_size"] == 13 and box["nh"] > 1
        asked, files = [], []
        page.on("request", lambda r: asked.append(r.url) if "/api/doc/save" in r.url or "print_preview" in r.url else None)
        page.on("download", lambda d: files.append(d))
        # It says so on the page as long as it is so, not only for a moment.
        flag = page.locator(".too-long-flag")
        expect(flag).to_have_text("超出頁面，有 10 行看不到")
        sheet, mark = at_rest(page.locator(".page-overlay-layer").first), at_rest(flag)
        assert mark["y"] + mark["height"] == pytest.approx(sheet["y"] + sheet["height"], abs=2)
        # Saving, saving under another name and printing ask first. Nothing is written until it is settled.
        for keys in ("Control+s", "Control+Shift+S", "Control+p"):
            page.mouse.click(sheet["x"] + sheet["width"] - 12, sheet["y"] + 200)
            page.keyboard.press(keys)
            expect(ask).to_be_visible()
            expect(ask).to_contain_text("第 1 頁")
            expect(ask).to_contain_text("10 行")
            expect(page.locator("#app-confirm-ok")).to_have_text("回去調整")
            expect(page.locator("#app-confirm-ok")).to_be_focused()
            page.keyboard.press("Enter")
            expect(ask).to_be_hidden()
            expect(page.locator(".kind-textbox.selected")).to_have_count(1)  # Here it is.
        page.wait_for_timeout(300)
        assert not asked and not files and items(page)[0] == box
        # Smaller letters, chosen in the question: all sixty lines are on the page.
        with page.expect_download() as download:
            page.keyboard.press("Control+s")
            page.click("#app-confirm-alt")
        download.value.save_as(tmp_path / "small.pdf")
        [paper] = pages_of(tmp_path / "small.pdf")
        small, seen = items(page)[0], lines_seen(paper)
        assert small["font_size"] < 13 and small["nh"] < 1 and small["ny"] > 0
        assert len(seen) == 60 and seen[0][0] > 0.02 and seen[-1][1] < 0.98  # Also within what printers can reach
        expect(flag).to_have_count(0)
        # The same on the pages for the printer
        on_paper = printed_page(page)
        assert len(lines_seen(on_paper)) == 60
        assert [a for a, _ in lines_seen(on_paper)] == pytest.approx([a for a, _ in seen], abs=0.004)
        # One step back it is as large as before. Made wider and shorter by hand it is saved without a question.
        page.click("#btn-undo")
        assert items(page)[0]["font_size"] == 13
        expect(flag).to_have_count(1)
        page.locator(".kind-textbox").dblclick()
        page.keyboard.press("Control+a")
        page.keyboard.insert_text("\n".join(LINES.split("\n")[:40]))
        page.keyboard.press("Control+Enter")
        leave(page)
        expect(flag).to_have_count(0)
        [paper] = save(page, tmp_path / "short.pdf")
        assert len(lines_seen(paper)) == 40
        assert not app.errors


@browser_test
def test_text_for_several_pages_cannot_be_made_small_enough(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask = app.page, app.page.locator("#app-confirm-dialog")
        long_box(page, "\n".join(f"第 {n} 行" for n in range(300)))
        page.keyboard.press("Control+s")
        expect(ask).to_contain_text("分成幾個文字框")
        expect(page.locator("#app-confirm-alt")).to_be_hidden()
        page.click("#app-confirm-ok")
        expect(page.locator("#status-save")).to_have_text("尚未儲存")
        # The next question has its own answers.
        page.evaluate("() => { window.foldpdfConfirm('?'); }")
        expect(page.locator("#app-confirm-cancel")).to_be_visible()
        expect(page.locator("#app-confirm-alt")).to_be_hidden()
        page.click("#app-confirm-cancel")


@browser_test
@pytest.mark.parametrize("way", ["tool", "merge", "picture", "word", "print settings", "copy"])
def test_every_way_out_asks(tmp_path, way):
    """Tools, merging, pictures of pages, Word and the print settings take what is drawn along, too."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask, state = app.page, app.page.locator("#app-confirm-dialog"), app.server.app_state
        long_box(page)
        before = state.session.revision
        if way in ("word", "print settings"):
            page.click("#file-button")
            if way == "word":
                page.locator("#file-menu").get_by_text("匯出為").click()
                page.locator("button:visible", has_text="Word 文件").first.click()
            else:
                page.locator("#file-menu").get_by_text("列印…").click()
        else:
            page.evaluate("""(way) => { const page = document.querySelector(".reader-page-item").dataset.uid;
                window.done = null; const said = (value) => { window.done = value; };
                if (way === "tool") FoldPDFEditor.commitAnnotations().then(said);
                else FoldPDFEditor.fitsPages(way === "copy" ? [page] : null).then(said); }""", way)
        expect(ask).to_be_visible()
        page.click("#app-confirm-ok")
        expect(ask).to_be_hidden()
        if way not in ("word", "print settings"):
            assert until(lambda: page.evaluate("window.done") is False)
        expect(page.locator("#word-dialog, #print-dialog").first).to_be_hidden()
        assert state.session.revision == before and count(page) == 1
        assert not app.errors


@browser_test
def test_a_box_pasted_on_a_smaller_page_keeps_its_lines_on_it(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf", 1, (842, 1191)), document(tmp_path / "b.pdf", 1, (300, 500))) as app:
        page, tabs = app.page, app.page.locator(".doc-tab[data-tab-id]")
        tabs.nth(0).click()
        expect(tabs.nth(0)).to_have_class(re.compile("active"))
        page.locator("#zoom-select").select_option("fit-page")
        sheet = at_rest(page.locator(".page-overlay-layer").first)
        drag(page, "textbox", (sheet["x"] + 20, sheet["y"] + 100), (sheet["x"] + sheet["width"] - 20, sheet["y"] + 130))
        words = "先開啟設定視窗，再選擇網路與網際網路。" * 12
        page.keyboard.insert_text(words)
        page.keyboard.press("Control+Enter")
        leave(page)
        page.locator(".kind-textbox").click()
        page.keyboard.press("Control+c")
        tabs.nth(1).click()
        expect(tabs.nth(1)).to_have_class(re.compile("active"))
        at_rest(page.locator(".page-overlay-layer").first)
        page.keyboard.press("Control+v")
        assert until(lambda: count(page) == 1)
        [box] = items(page)
        assert box["ny"] + box["nh"] <= 1.0005 and "".join(box["lines"]) == words
        [paper] = save(page, tmp_path / "out.pdf")
        inside = lines_seen(paper[int(box["ny"] * len(paper)):], 0, 1)
        assert len(inside) >= len(box["lines"]) and "".join(text(tmp_path / "out.pdf").split()).endswith(words)


# --- Screenshots when the page is full ----------------------------------------------

@browser_test
def test_pasted_screenshots_never_cover_each_other(tmp_path):
    """Three screenshots of a whole screen and a tall one of a phone, each pasted when the one before is there"""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask, sheets = app.page, app.page.locator("#app-confirm-dialog"), app.page.locator(".reader-page-item")
        blank(page)
        for n, color in enumerate((ORANGE, BLUE), 1):
            page.evaluate(PASTE, shot(*WIDE, color))
            assert until(lambda: count(page) == n)
        two = items(page)
        page.evaluate(PASTE, shot(*WIDE, PINK))
        expect(ask).to_contain_text("第 1 頁剩下的空間放不下")
        assert count(page) == 2  # Nothing is put anywhere before the answer.
        page.click("#app-confirm-cancel")
        page.wait_for_timeout(200)
        assert items(page) == two and sheets.count() == 1
        # On a page of its own. The others do not move.
        page.evaluate(PASTE, shot(*WIDE, PINK))
        expect(page.locator("#app-confirm-ok")).to_have_text("新增下一頁並貼上")
        page.click("#app-confirm-ok")
        assert until(lambda: count(page) == 3)
        expect(sheets).to_have_count(2)
        three = items(page)
        assert three[:2] == two and three[2]["page_index"] == 1 and three[2]["nw"] == pytest.approx(two[0]["nw"])
        # The page and the picture go and come back in one step.
        page.click("#btn-undo")
        expect(sheets).to_have_count(1)
        assert until(lambda: items(page) == two)
        page.click("#btn-redo")
        expect(sheets).to_have_count(2)
        assert until(lambda: items(page) == three)
        # A tall one has no room below it and goes on to the third page.
        page.evaluate(PASTE, shot(1080, 2400, GREEN))
        expect(ask).to_contain_text("第 2 頁")
        page.click("#app-confirm-ok")
        assert until(lambda: count(page) == 4)
        four = items(page)
        assert four[:3] == three and four[3]["page_index"] == 2
        assert four[3]["nw"] * 595.28 / (four[3]["nh"] * 841.89) == pytest.approx(1080 / 2400, rel=0.01)
        apart(four)
        colors = (ORANGE, BLUE, PINK, GREEN)
        first = save(page, tmp_path / "one.pdf")
        assert len(first) == 3
        all_seen(first, four, colors)
        # Saved again, nothing moves and nothing is there twice.
        again = save(page, tmp_path / "two.pdf")
        assert all(np.array_equal(a, b) for a, b in zip(first, again))
        assert not app.errors


@browser_test
def test_a_screenshot_is_made_smaller_for_the_room_that_is_left(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask = app.page, app.page.locator("#app-confirm-dialog")
        blank(page)
        for n, color in enumerate((ORANGE, BLUE), 1):
            page.evaluate(PASTE, shot(*WIDE, color))
            assert until(lambda: count(page) == n)
        two = items(page)
        page.evaluate(PASTE, shot(*WIDE, PINK))
        expect(page.locator("#app-confirm-alt")).to_have_text("縮小放入剩餘空間")
        page.click("#app-confirm-alt")
        assert until(lambda: count(page) == 3)
        three = items(page)
        assert three[:2] == two and three[2]["nw"] < two[0]["nw"]
        assert three[2]["nw"] * 595.28 / (three[2]["nh"] * 841.89) == pytest.approx(16 / 9, rel=0.01)
        apart(three)
        all_seen(save(page, tmp_path / "out.pdf"), three, (ORANGE, BLUE, PINK))
        # Now there is no room at all, so making it smaller is not offered.
        page.evaluate(PASTE, shot(*WIDE, GREEN))
        expect(ask).to_be_visible()
        expect(page.locator("#app-confirm-alt")).to_be_hidden()
        page.keyboard.press("Escape")
        expect(ask).to_be_hidden()
        assert items(page) == three


@browser_test
def test_pasting_quickly_keeps_the_order_and_the_places(tmp_path):
    """Five times Ctrl+V without waiting. Pictures wait for each other, also while there is a question."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask = app.page, app.page.locator("#app-confirm-dialog")
        blank(page)
        colors = (ORANGE, BLUE, PINK, GREEN, YELLOW)
        page.evaluate(f"(all) => all.forEach({PASTE})", [shot(*WIDE, color) for color in colors])
        for n in (2, 4):
            expect(ask).to_be_visible()
            assert count(page) == n
            page.click("#app-confirm-ok")
            assert until(lambda: count(page) > n)
        assert until(lambda: count(page) == 5)
        five = items(page)
        assert [item["page_index"] for item in five] == [0, 0, 1, 1, 2]
        apart(five)
        all_seen(save(page, tmp_path / "out.pdf"), five, colors)
        # The same page is used again when the one in front of it is full.
        page.locator(".page-overlay-layer").first.evaluate("e => e.scrollIntoView({ block: 'start' })")
        # A busy computer takes its time to get there, and a late answer to the scrolling above can lead back.
        for _ in range(5):
            page.locator("#input-page-jump").fill("2")
            page.keyboard.press("Enter")
            at_rest(page.locator(".page-overlay-layer").nth(1))
            page.wait_for_timeout(300)
            if "第 2 / 3 頁" in page.locator("#status-page").inner_text():
                break
        expect(page.locator("#status-page")).to_have_text("第 2 / 3 頁")
        page.evaluate(PASTE, shot(*WIDE, "#b080ff"))
        expect(ask).to_be_visible()
        expect(page.locator("#app-confirm-ok")).to_have_text("貼上到下一頁")
        page.click("#app-confirm-ok")
        assert until(lambda: count(page) == 6)
        assert app.page.locator(".reader-page-item").count() == 3
        apart(items(page))
        assert not app.errors


@browser_test
def test_several_files_ask_once_and_are_one_step(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page, ask, sheets = app.page, app.page.locator("#app-confirm-dialog"), app.page.locator(".reader-page-item")
        sheet, colors = blank(page), (ORANGE, BLUE, PINK, GREEN, YELLOW)
        files = [[f"{n}.png", "image/png", shot(*WIDE, color)] for n, color in enumerate(colors)]
        page.evaluate(DROP, [files, sheet["x"] + sheet["width"] / 2, sheet["y"] + 130, False])
        expect(ask).to_be_visible()
        expect(page.locator("#app-confirm-ok")).to_have_text("新增下一頁並插入")
        page.click("#app-confirm-ok")
        assert until(lambda: count(page) == 5)
        expect(ask).to_be_hidden()
        five = items(page)
        assert [item["page_index"] for item in five] == [0, 0, 1, 1, 2]
        apart(five)
        all_seen(save(page, tmp_path / "out.pdf"), five, colors)
        page.click("#btn-undo")
        expect(sheets).to_have_count(1)
        assert until(lambda: count(page) == 0)
        page.click("#btn-redo")
        expect(sheets).to_have_count(3)
        assert until(lambda: items(page) == five)
        assert not app.errors


@browser_test
def test_pictures_leave_text_boxes_free_but_go_where_they_are_let_go(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, document(tmp_path / "a.pdf")) as app:
        page = app.page
        sheet = blank(page)
        page.evaluate(PASTE, shot(900, 300, ORANGE))
        assert until(lambda: count(page) == 1)
        page.click('#edit-rail [data-canvas-tool="textbox"]')  # Its settings take some room.
        sheet = at_rest(page.locator(".page-overlay-layer").first)
        below = sheet["y"] + (items(page)[0]["ny"] + items(page)[0]["nh"]) * sheet["height"]
        drag(page, None, (sheet["x"] + 40, below + 14), (sheet["x"] + 300, below + 40))
        page.keyboard.insert_text("第一步的說明")
        page.keyboard.press("Control+Enter")
        leave(page)
        page.evaluate(PASTE, shot(900, 300, BLUE))
        assert until(lambda: count(page) == 3)
        apart(items(page))
        one, words, two = items(page)
        assert two["ny"] >= words["ny"] + words["nh"]
        seen = save(page, tmp_path / "out.pdf")
        all_seen(seen, [one, two], (ORANGE, BLUE))
        # Put there on purpose, a picture may lie on another one. There is no question then.
        sheet = at_rest(page.locator(".page-overlay-layer").first)
        at = (one["nx"] + one["nw"] / 2) * sheet["width"], (one["ny"] + one["nh"] / 2) * sheet["height"]
        page.evaluate(DROP, [[["small.png", "image/png", shot(200, 100, PINK)]], sheet["x"] + at[0], sheet["y"] + at[1], False])
        assert until(lambda: count(page) == 4)
        expect(page.locator("#app-confirm-dialog")).to_be_hidden()
        top = items(page)[3]
        assert top["ny"] + top["nh"] / 2 == pytest.approx(one["ny"] + one["nh"] / 2, abs=0.01)
        assert not app.errors


@browser_test
def test_the_right_side_of_a_split_asks_and_grows_by_itself(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer
    from tests.test_editor_browser import _open_split

    server = FoldPDFServer()
    try:
        with sync_playwright() as playwright:
            browser, page, right = _open_split(playwright, server, tmp_path, [("alpha", 1), ("beta", 1)])
            box = at_rest(right.locator(".page-overlay-layer").first)
            files = [[f"{n}.png", "image/png", shot(*WIDE, color)] for n, color in enumerate((ORANGE, BLUE, PINK, GREEN))]
            page.evaluate("""([files, x, y]) => {
                const data = new DataTransfer();
                for (const [name, type, content] of files) data.items.add(new File([Uint8Array.from(atob(content), (c) => c.charCodeAt(0))], name, { type }));
                const fire = (kind) => document.elementFromPoint(x, y).dispatchEvent(
                    new DragEvent(kind, { dataTransfer: data, bubbles: true, cancelable: true, clientX: x, clientY: y }));
                fire("dragover");
                fire("dragover");
                fire("drop");
            }""", [files, box["x"] + box["width"] / 2, box["y"] + 120])
            expect(right.locator("#app-confirm-dialog")).to_be_visible()
            expect(page.locator("#app-confirm-dialog")).to_be_hidden()
            right.locator("#app-confirm-ok").click()
            drawn = lambda: right.locator("body").evaluate("() => [...FoldPDFEditor.drawnByPage().values()].flat()")  # noqa: E731
            assert until(lambda: len(drawn()) == 4)
            apart(drawn())
            assert {item["page_index"] for item in drawn()} == {0, 1} and count(page) == 0
            assert sorted(len(tab.pages) for tab in server.app_state.tabs.values()) == [1, 2]
            right.locator(".page-overlay-layer").first.click(position={"x": 5, "y": 5}, force=True)
            page.click("#btn-undo")
            expect(right.locator(".reader-page-item")).to_have_count(1)
            assert until(lambda: len(drawn()) == 0)
            page.click("#btn-redo")
            assert until(lambda: len(drawn()) == 4)
            browser.close()
    finally:
        server.stop()
