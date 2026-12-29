"""Marks on selected words, the icons beside a selection, and the menu of a page."""
import io

import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from foldpdf import editor_ops
from tests.test_speech import App, browser_test, make

LINES = [[(60, 100 + 30 * i, 14, f"第{p}頁的第{i + 1}個句子在這裡。") for i in range(5)] for p in (1, 2)]


def drag(page, start, end):
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=8)
    page.mouse.up()


def spot(page, text, share, side=0.5):
    box = page.locator(".reader-text span", has_text=text).bounding_box()
    return box["x"] + box["width"] * share, box["y"] + box["height"] * side


def drafts(page):
    return page.evaluate("FoldPDFEditor.annotationPayload()")


def test_a_mark_is_as_dark_where_its_lines_meet(tmp_path):
    source, target = make(tmp_path / "a.pdf", [[]]), tmp_path / "b.pdf"
    mark = {"type": "textmark", "style": "highlight", "page_index": 0, "color": "#0000FF", "opacity": 0.5,
            "nx": 0.1, "ny": 0.1, "nw": 0.5, "nh": 0.2, "parts": [[0, 0, 1, 0.6], [0, 0.4, 0.5, 0.6]]}
    editor_ops.apply_annotations(source, target, [mark])
    doc = pdfium.PdfDocument(str(target))
    image = doc[0].render(scale=1).to_pil().convert("RGB")
    doc.close()
    at = lambda x, y: image.getpixel((int(x * image.width), int(y * image.height)))
    assert at(0.2, 0.15) == at(0.2, 0.2) == at(0.2, 0.28) != (255, 255, 255)
    assert at(0.5, 0.28) == at(0.7, 0.15) == (255, 255, 255)


@browser_test
@pytest.mark.parametrize("turned", [False, True])
def test_marking_selected_words(tmp_path, turned):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", LINES)) as app:
        page, bar = app.page, app.page.locator("#selection-bar")
        if turned:
            page.locator(".preview-canvas-wrap").first.click(button="right", position={"x": 300, "y": 400})
            page.locator(".ctx-item", has_text="旋轉").hover()
            page.locator(".ctx-item", has_text="向右旋轉").click()
            page.wait_for_timeout(700)
        expect(page.locator(".reader-text span").first).to_be_visible()

        def pick(line, start=0.02, end=0.98, until=None):
            a, b = f"第1頁的第{line}個", f"第1頁的第{until or line}個"
            if turned:  # The text runs down the page
                boxes = [page.locator(".reader-text span", has_text=t).bounding_box() for t in (a, b)]
                points = [(q["x"] + q["width"] / 2, q["y"] + q["height"] * s) for q, s in zip(boxes, (start, end))]
            else:
                points = [spot(page, a, start), spot(page, b, end)]
            drag(page, *points)

        pick(1, until=2, end=0.5)
        expect(bar).to_be_visible()
        page.click("#selection-bar [data-mark=highlight]")
        expect(bar).to_be_hidden()
        assert page.evaluate("getSelection().isCollapsed")
        marks = drafts(page)
        assert [(m["type"], m["style"], len(m["parts"])) for m in marks] == [("textmark", "highlight", 2)]
        long, short = marks[0]["parts"]
        axis = 3 if turned else 2
        assert 0.35 < short[axis] / long[axis] < 0.65
        # Its color can be changed at once, and the next one gets it as well.
        expect(page.locator("#editor-mode-pill")).to_have_text("螢光筆")
        expect(page.locator("#brush-settings")).to_be_hidden()
        page.locator("#ann-color").evaluate("e => { e.value = '#22c55e'; e.dispatchEvent(new Event('input', { bubbles: true })); }")
        pick(3)
        page.click("#selection-bar [data-mark=highlight]")
        # The tools at the left mark what is selected too, and stay out of the hand.
        pick(4)
        page.click('#edit-rail [data-canvas-tool="underline"]')
        pick(5)
        page.click("#selection-bar [data-mark=strike]")
        marks = drafts(page)
        assert [(m["style"], m["color"].lower()) for m in marks] == [
            ("highlight", "#22c55e"), ("highlight", "#22c55e"), ("underline", "#e11d48"), ("strike", "#e11d48")]
        assert not page.evaluate("FoldPDFEditor.getMode()")

        # The words below can be selected again. A click takes the mark, Delete removes it, and it can be undone.
        pick(3)
        expect(bar).to_be_visible()
        page.keyboard.press("Escape")
        expect(bar).to_be_hidden()
        box = page.locator(".reader-text span", has_text="第1頁的第3個").bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        expect(page.locator(".shape-frame")).to_be_visible()
        expect(page.locator(".shape-grip")).to_have_count(0)
        page.keyboard.press("ArrowDown")  # It stays with its words.
        assert drafts(page) == marks
        page.wait_for_timeout(400)
        page.locator("#reader-scroll").evaluate("e => e.scrollTop = 0")
        page.wait_for_timeout(400)
        page.keyboard.press("Delete")
        assert len(drafts(page)) == 3
        page.keyboard.press("Control+z")
        assert drafts(page) == marks
        # So does the menu, and the eraser
        box = page.locator(".reader-text span", has_text="第1頁的第3個").bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button="right")
        page.locator(".ctx-item", has_text="移除螢光筆").click()
        assert len(drafts(page)) == 3
        page.click('#edit-rail [data-canvas-tool="eraser"]')
        box = page.locator(".reader-page-item").first.locator(".page-overlay-svg path").last.bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_function("FoldPDFEditor.annotationPayload().length === 2")
        page.click('#edit-rail [data-canvas-tool=""]')

        # Saved, the marks are where they were on the screen.
        shown = drafts(page)[0]
        page.evaluate("FoldPDFEditor.commitAnnotations()")
        page.wait_for_function("FoldPDFEditor.pending().total === 0")
        page.wait_for_timeout(500)
        x, y, w, h = shown["parts"][0]
        px, py = shown["nx"] + (x + w * 0.5) * shown["nw"], shown["ny"] + (y + h * 0.5) * shown["nh"]
        color = page.evaluate("""([x, y]) => {
          const img = document.querySelector(".preview-canvas-wrap > img"), c = document.createElement("canvas");
          c.width = img.naturalWidth; c.height = img.naturalHeight;
          const g = c.getContext("2d"); g.drawImage(img, 0, 0);
          const d = g.getImageData(x * c.width - 12, y * c.height - 12, 24, 24).data, seen = [255, 255, 255];
          for (let i = 0; i < d.length; i += 4) if (d[i + 1] - d[i] > seen[1] - seen[0]) seen.splice(0, 3, d[i], d[i + 1], d[i + 2]);
          return seen;
        }""", [px, py])
        assert color[1] - color[0] > 50 and color[1] - color[2] > 30, color


@browser_test
def test_marks_over_two_pages_and_the_place_of_the_icons(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    pages = [[(60, 780, 14, "第1頁的最後一句。")], [(60, 40, 14, "第2頁的第一句。")]]
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", pages)) as app:
        page, bar = app.page, app.page.locator("#selection-bar")
        last = page.locator(".reader-text span", has_text="第1頁")
        last.evaluate("e => e.scrollIntoView({ block: 'center' })")
        expect(page.locator(".reader-text span", has_text="第2頁")).to_be_visible()
        page.wait_for_timeout(500)
        start, end = spot(page, "第1頁", 0.05), spot(page, "第2頁", 0.95)
        drag(page, start, end)
        expect(bar).to_be_visible()
        place = bar.bounding_box()
        assert place["y"] > end[1] and abs(place["x"] + place["width"] / 2 - end[0]) < 4
        page.click("#selection-bar [data-mark=underline]")
        assert [m["page_index"] for m in drafts(page)] == [0, 1]
        page.keyboard.press("Control+z")  # One step
        assert drafts(page) == []
        # Upward the icons are above, and a plain click brings none.
        drag(page, end, start)
        expect(bar).to_be_visible()
        place = bar.bounding_box()
        assert place["y"] + place["height"] < start[1]
        page.mouse.click(end[0] + 200, end[1] + 150)
        expect(bar).to_be_hidden()
        page.wait_for_timeout(200)
        expect(bar).to_be_hidden()


@browser_test
def test_the_menu_of_a_page_is_short(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    path, picture = tmp_path / "a.pdf", io.BytesIO()
    Image.new("RGB", (60, 40), "navy").save(picture, "PNG")
    c = Canvas(str(path), pagesize=(595, 842))
    for number in (1, 2, 3):
        c.beginForm(f"nested{number}")
        c.drawImage(ImageReader(picture), 0, 0, 100, 100)
        c.endForm()
        c.translate(200, 500)
        c.doForm(f"nested{number}")
        c.showPage()
    c.save()
    with sync_playwright() as pw, App(pw, path) as app:
        page = app.page
        menu, submenu = page.locator("#pdf-context-menu"), page.locator("#pdf-context-submenu")
        names = lambda where: [t.strip() for t in where.locator(".ctx-item > span:nth-child(2)").all_inner_texts()]
        wrap = page.locator(".preview-canvas-wrap").first
        expect(wrap.locator(".reader-text")).to_be_attached()
        page.wait_for_timeout(300)
        box = wrap.bounding_box()
        at = lambda x, y: (box["x"] + box["width"] * x / 595, box["y"] + box["height"] * y / 842)
        page.mouse.click(*at(60, 60), button="right")
        assert names(menu) == ["貼上", "複製整頁文字", "朗讀", "旋轉", "插入", "擷取", "列印…", "刪除這一頁"]
        page.keyboard.press("Escape")
        page.mouse.click(*at(250, 290), button="right")
        assert "圖片" in names(menu)
        # One submenu at a time, by pointing or by a click
        menu.locator(".ctx-item", has_text="圖片").hover()
        expect(submenu).to_be_visible()
        assert names(submenu) == ["複製圖片", "另存成 PNG…", "另存成 JPG…"]
        menu.locator(".ctx-item", has_text="插入").click()
        assert names(submenu) == ["前面插入空白頁", "後面插入空白頁", "後面插入檔案…"]
        a, b = menu.bounding_box(), submenu.bounding_box()
        assert b["x"] >= a["x"] + a["width"] - 6 and b["y"] + b["height"] <= 820
        menu.locator(".ctx-item", has_text="刪除").hover()
        expect(submenu).to_be_hidden()
        menu.locator(".ctx-item", has_text="插入").click()
        page.mouse.click(5, 400)
        expect(menu).to_be_hidden()
        expect(submenu).to_be_hidden()
        # At the right edge it opens to the left.
        page.set_viewport_size({"width": 900, "height": 700})
        page.wait_for_timeout(300)
        far = wrap.bounding_box()
        page.mouse.click(min(far["x"] + far["width"], 890) - 6, 300, button="right")
        menu.locator(".ctx-item", has_text="旋轉").click()
        a, b = menu.bounding_box(), submenu.bounding_box()
        assert b["x"] >= 0 and b["x"] + b["width"] <= 900
        submenu.locator(".ctx-item", has_text="向左旋轉").click()
        page.wait_for_timeout(500)
        assert page.evaluate("document.querySelector('.preview-canvas-wrap .reader-text').source.rotation") == 270

        # On thumbnails all entries are about the page. With several chosen, what is about one names it.
        page.set_viewport_size({"width": 1400, "height": 820})
        page.click("#btn-toggle-left")
        page.wait_for_timeout(400)
        thumbs = page.locator(".thumb-item")
        thumbs.nth(0).click(button="right")
        assert names(menu)[:3] == ["向右旋轉", "向左旋轉", "前面插入空白頁"] and "貼上" not in names(menu)
        page.keyboard.press("Escape")
        for i in (0, 1):
            thumbs.nth(i).locator("input[type=checkbox]").check()
        thumbs.nth(1).click(button="right")
        expect(menu.locator(".ctx-menu-head")).to_contain_text("已選取 2 頁")
        assert "第 2 頁前面插入空白頁" in names(menu) and "刪除這些頁面" in names(menu)


@browser_test
def test_moving_slantwise_into_a_submenu(tmp_path):
    """The other entries that are crossed on the way must not take its place."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", LINES)) as app:
        page = app.page
        menu, submenu = page.locator("#pdf-context-menu"), page.locator("#pdf-context-submenu")
        expect(page.locator(".reader-text span").first).to_be_visible()
        middle = lambda box: (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        for name in ("旋轉", "插入", "擷取"):
            page.mouse.click(700, 500, button="right")
            start = middle(menu.locator(".ctx-item", has_text=name).bounding_box())
            page.mouse.move(*start, steps=5)
            expect(submenu).to_be_visible()
            end = middle(submenu.locator(".ctx-item").last.bounding_box())
            for i in range(1, 31):
                page.mouse.move(*(a + (b - a) * i / 30 for a, b in zip(start, end)))
                page.wait_for_timeout(12)
            page.wait_for_timeout(300)
            expect(submenu).to_have_attribute("aria-label", name)
            expect(submenu).to_be_visible()
            # Going down to another entry still changes it.
            page.mouse.move(*start, steps=5)
            page.mouse.move(*middle(menu.locator(".ctx-item", has_text="刪除").bounding_box()), steps=8)
            expect(submenu).to_be_hidden()
            page.keyboard.press("Escape")


@browser_test
def test_the_icons_only_on_the_words_and_when_wanted(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", LINES)) as app:
        page, bar, menu = app.page, app.page.locator("#selection-bar"), app.page.locator("#pdf-context-menu")
        expect(page.locator(".reader-text span").first).to_be_visible()
        # With everything selected the rest of the page still has its menu.
        page.keyboard.press("Control+a")
        page.wait_for_timeout(200)
        icons = menu.locator(".selection-icons")
        page.mouse.click(700, 600, button="right")
        expect(menu).to_be_visible()
        expect(icons).to_have_count(0)
        page.keyboard.press("Escape")
        # A right click always opens the menu. On the selected words it has the icons too.
        words = spot(page, "第1頁的第2個", 0.5)
        page.mouse.click(*words, button="right")
        expect(menu.locator(".ctx-item")).to_have_count(8)
        expect(icons.locator("button")).to_have_count(5)
        expect(bar).to_be_hidden()
        page.keyboard.press("Escape")
        page.evaluate("getSelection().removeAllRanges()")
        page.mouse.click(*words, button="right")
        expect(menu).to_be_visible()
        expect(icons).to_have_count(0)
        page.keyboard.press("Escape")

        def choose(on):
            page.click("#file-button")
            page.click("#file-advanced")
            box = page.locator("#adv-selection-bar")
            expect(box).to_be_checked(checked=not on)
            box.set_checked(on)
            page.click("#adv-save")
            expect(page.locator("#advanced-dialog")).to_be_hidden()

        def pick():
            drag(page, spot(page, "第1頁的第3個", 0.05), spot(page, "第1頁的第3個", 0.95))
            page.wait_for_timeout(250)

        choose(False)
        assert app.server.app_state.workspace.prefs["selectionBar"] is False
        pick()
        assert page.evaluate("getSelection().toString().length") > 5
        expect(bar).to_be_hidden()
        # They are still in the menu.
        page.mouse.click(*spot(page, "第1頁的第3個", 0.5), button="right")
        icons.locator("[data-mark=underline]").click()
        expect(menu).to_be_hidden()
        assert [m["style"] for m in drafts(page)] == ["underline"]
        page.keyboard.press("Control+z")
        assert drafts(page) == []
        page.reload()
        expect(page.locator("#splash-overlay")).to_be_hidden()
        expect(page.locator(".reader-text span").first).to_be_visible()
        pick()
        expect(bar).to_be_hidden()
        page.evaluate("getSelection().removeAllRanges()")
        choose(True)
        pick()
        expect(bar).to_be_visible()


@browser_test
def test_the_icons_can_be_put_somewhere_else(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", LINES)) as app:
        page, bar = app.page, app.page.locator("#selection-bar")
        saved = lambda: app.server.app_state.workspace.prefs.get("selectionBarPlace")

        def pick(line):
            drag(page, spot(page, f"第1頁的第{line}個", 0.05), spot(page, f"第1頁的第{line}個", 0.95))
            expect(bar).to_be_visible()
            return bar.bounding_box()

        def grip():
            box = bar.locator(".grip").bounding_box()
            return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

        def near(a, b):
            return abs(a["x"] - b["x"]) < 2 and abs(a["y"] - b["y"]) < 2

        expect(page.locator(".reader-text span").first).to_be_visible()
        first = pick(1)
        assert not near(first, pick(3))  # Beside the words
        page.mouse.click(*grip())  # A click alone does not fix the place.
        assert not saved()
        start = pick(1)
        x, y = grip()
        drag(page, (x, y), (x + 150, y + 260))
        moved = bar.bounding_box()
        assert abs(moved["x"] - start["x"] - 150) < 2 and abs(moved["y"] - start["y"] - 260) < 2
        assert page.evaluate("getSelection().toString().length") > 5  # Still selected
        page.wait_for_timeout(300)
        assert len(saved()) == 2
        # It is there for the next words too, and scrolling does not take it away.
        assert near(pick(3), moved)
        page.locator("#reader-scroll").evaluate("e => e.scrollTop += 60")
        page.wait_for_timeout(200)
        expect(bar).to_be_visible()
        page.click("#selection-bar [data-mark=underline]")
        assert [m["style"] for m in drafts(page)] == ["underline"]
        # The menu has the icons without the handle.
        pick(2)
        page.mouse.click(*spot(page, "第1頁的第2個", 0.5), button="right")
        expect(page.locator("#pdf-context-menu .selection-icons button")).to_have_count(5)
        expect(page.locator("#pdf-context-menu .grip")).to_have_count(0)
        page.keyboard.press("Escape")

        # A move that arrives only with the release counts as well.
        pick(4)
        page.evaluate("""() => {
          const grip = document.querySelector("#selection-bar .grip"), box = grip.getBoundingClientRect();
          const send = (type, dx) => grip.dispatchEvent(new PointerEvent(type, { bubbles: true, pointerId: 1, button: 0,
            clientX: box.left + 4 + dx, clientY: box.top + 4 }));
          grip.setPointerCapture = () => {};
          window.gripBefore = box.left;
          send("pointerdown", 0); send("pointermove", -20); send("pointerup", -40);
          window.gripMoved = grip.getBoundingClientRect().left - window.gripBefore;
          delete grip.setPointerCapture;
        }""")
        assert abs(page.evaluate("gripMoved") + 40) < 1

        # Out of the window it stops at the edge, also when the window gets smaller.
        pick(1)
        drag(page, grip(), (5000, 5000))
        size = page.viewport_size
        box = bar.bounding_box()
        assert box["x"] + box["width"] <= size["width"] and box["y"] + box["height"] <= size["height"]
        page.set_viewport_size({"width": 1000, "height": 640})
        page.wait_for_timeout(300)
        box = bar.bounding_box()
        assert box["x"] + box["width"] <= 1000 and box["y"] + box["height"] <= 640
        page.set_viewport_size(size)
        page.wait_for_timeout(300)

        # Kept for the next start. Two clicks on the handle bring it back to the words.
        page.wait_for_timeout(300)
        page.evaluate("FoldPDFEditor.commitAnnotations()")
        page.wait_for_function("FoldPDFEditor.pending().total === 0")
        page.reload()
        expect(page.locator("#splash-overlay")).to_be_hidden()
        expect(page.locator(".reader-text span").first).to_be_visible()
        there = pick(3)
        assert there["x"] + there["width"] > size["width"] - 12
        page.mouse.dblclick(*grip())
        back = bar.bounding_box()
        line = page.locator(".reader-text span", has_text="第1頁的第3個").bounding_box()
        assert 0 < back["y"] - line["y"] - line["height"] < 30
        page.wait_for_timeout(300)
        assert saved() == []


def test_the_saved_place_of_the_icons_is_checked():
    from foldpdf.workspace import _preferences

    keep = lambda value: _preferences({"selectionBarPlace": value}).get("selectionBarPlace")
    assert keep([0.25, 1]) == [0.25, 1] and keep([]) == []
    assert [keep(v) for v in ([0.5], [2, 0], [0, -1], ["a", 0], [True, 0], None, "x")] == [None] * 7


@browser_test
@pytest.mark.parametrize("style", ["highlight", "underline", "strike"])
def test_marks_on_words_are_copied_with_ctrl_like_drawn_objects(tmp_path, style):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", LINES)) as app:
        page = app.page
        expect(page.locator(".reader-text span").first).to_be_visible()
        drag(page, spot(page, "第1頁的第1個", 0.02), spot(page, "第1頁的第1個", 0.6))
        page.click(f"#selection-bar [data-mark={style}]")
        page.wait_for_timeout(200)
        first = drafts(page)[0]

        def middle(mark):
            box = page.locator(".page-overlay-layer").first.bounding_box()
            return (box["x"] + (mark["nx"] + mark["nw"] / 2) * box["width"], box["y"] + (mark["ny"] + mark["nh"] / 2) * box["height"])

        def pull(mark, dx, dy, ctrl=True):
            x, y = middle(mark)
            if ctrl:
                page.keyboard.down("Control")
            drag(page, (x, y), (x + dx, y + dy))
            if ctrl:
                page.keyboard.up("Control")

        # Selected or not, Ctrl pulls out a copy. The first one stays on its words.
        pull(first, 60, 120)
        marks = drafts(page)
        assert len(marks) == 2 and {k: v for k, v in marks[0].items() if k != "id"} == {k: v for k, v in first.items() if k != "id"}
        assert marks[1]["nx"] > first["nx"] + 0.02 and marks[1]["ny"] > first["ny"] + 0.05 and marks[1]["parts"] == first["parts"]
        page.keyboard.press("Escape")
        expect(page.locator(".shape-frame")).to_have_count(0)
        pull(marks[0], 0, 200)
        assert len(drafts(page)) == 3
        # A copy can be moved with the mouse and the arrow keys, and copied again.
        copy = drafts(page)[2]
        pull(copy, 40, 0, ctrl=False)
        moved = drafts(page)
        assert len(moved) == 3 and moved[2]["nx"] > copy["nx"] + 0.02
        page.keyboard.press("ArrowDown")
        assert drafts(page)[2]["ny"] > moved[2]["ny"]
        page.keyboard.press("Control+c")
        page.keyboard.press("Control+v")
        assert len(drafts(page)) == 4 and drafts(page)[3]["style"] == style
        for _ in range(5):
            page.keyboard.press("Control+z")
        assert len(drafts(page)) == 1
        # Without Ctrl the words below can still be selected.
        page.keyboard.press("Escape")
        drag(page, spot(page, "第1頁的第1個", 0.02), spot(page, "第1頁的第1個", 0.6))
        assert "第1頁的第1個" in page.evaluate("getSelection().toString()") and len(drafts(page)) == 1
