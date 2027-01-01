"""Two versions of a PDF: only what differs is framed, and the result has a tab of its own"""
from __future__ import annotations

import io
import os
import re

from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from foldpdf import compare_ops
from foldpdf.compare_ops import build_compare_report_html, compare_pdfs
from foldpdf.win_dialogs import save_folder
from tests.test_speech import App, browser_test
from tests.until import at_rest, compare_tabs, pull, pull_tab, until


def picture(value, quality):
    im = Image.new("RGB", (600, 400), "white")
    draw = ImageDraw.Draw(im)
    for i in range(12):
        draw.text((20, 20 + 30 * i), f"row {i} value " + (value if i == 6 else "same"), fill="black")
    data = io.BytesIO()
    im.save(data, "JPEG", quality=quality)
    return ImageReader(io.BytesIO(data.getvalue()))


def page(path, move=(0, 0), grow=1.0, value="100", quality=90, stamp=0.0, size=(595, 842), words=False, paper=(1, 1, 1), pages=1):
    c = Canvas(str(path), pagesize=size)
    for number in range(pages):
        c.translate(*move)
        c.scale(grow, grow)
        c.setFillColorRGB(*paper)
        c.rect(55, 560, 200, 30, fill=1, stroke=0)
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 11)
        for i in range(30):
            c.drawString(60, 780 - 14 * i, "These words were changed" if words and i == 5 else f"Line {i} of page {number} stays as it is")
        c.drawImage(picture(value, quality), 40, 20, 520, 330)
        c.setFillColorRGB(stamp, 0, 0)
        c.rect(400, 360, 60, 60, fill=1)
        c.showPage()
    c.save()
    return path


def changes(tmp_path, **new):
    found = compare_pdfs(page(tmp_path / "old.pdf"), page(tmp_path / "new.pdf", **new))
    return found["pages"][0]["changes"]


def test_letters_that_go_below_what_their_font_says_are_letters(tmp_path, monkeypatch):
    # On Windows other fonts stand in, and tails of g and p stick out below the line.
    read = compare_ops._visual_lines
    monkeypatch.setattr(compare_ops, "_visual_lines", lambda *args, **more: [{**line, "nh": line["nh"] * 0.9} for line in read(*args, **more)])
    for same in (dict(size=(596.2, 843)), dict(move=(0.7, 0.7)), dict(move=(0, 2.5))):
        assert changes(tmp_path, **same) == [], same


def test_what_nobody_changed_is_not_a_difference(tmp_path):
    for same in ({}, dict(quality=40), dict(move=(0.7, 0.7)), dict(move=(0, 2.5)), dict(grow=1.001), dict(size=(596.2, 843))):
        assert changes(tmp_path, **same) == [], same
    moved, = changes(tmp_path, move=(0, 5))
    assert "整頁移動約" in moved["new_text"] and not moved["new_boxes"]


def test_only_the_place_that_differs_is_framed(tmp_path):
    for new, (x, y, w, h) in ((dict(stamp=0.9), (400, 422, 60, 60)), (dict(value="999"), (103, 659, 16, 8)),
                              (dict(paper=(1, 1, 0.7)), (55, 252, 200, 30)), (dict(paper=(1, 0.93, 0.93)), (55, 252, 200, 30))):
        box, = (b for change in changes(tmp_path, **new) for b in change["new_boxes"])
        near = [abs(got - want) for got, want in zip((box["nx"] * 595, box["ny"] * 842, box["nw"] * 595, box["nh"] * 842), (x, y, w, h))]
        assert max(near) < 14, (new, box)
    # Beside changed words, what looks different is told as well.
    assert [c["kind"] for c in changes(tmp_path, stamp=0.9, words=True)] == ["replace", "visual"]


def below_a_picture(path, tall, value="100", stamp=False, title=0.0):
    """A page whose words follow a picture: when that gets smaller, all of them stand higher."""
    c = Canvas(str(path), pagesize=(595, 842))
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, 780, "Templates and how to use them")
    c.drawImage(picture(value, 90), 50, 760 - tall, 260, tall)
    y = 740 - tall
    for i in range(12):
        c.setFillColorRGB(0.1, 0.35, 0.4)
        c.circle(58, y - 24 * i + 4, 8, fill=1, stroke=0)
        c.setFillColorRGB(title if i == 4 else 0, 0, 0)
        c.setFont("Helvetica-Bold" if i % 3 == 0 else "Helvetica", 11)
        c.drawString(75, y - 24 * i, f"Step {i} says in both versions the same thing")
    c.drawImage(picture("100", 90), 350, y - 200, 200, 210)
    c.setFillColorRGB(0.98, 0.9, 0.87)
    c.rect(50, y - 340, 300, 40, fill=1, stroke=0)
    if stamp:
        c.setFillColorRGB(0.8, 0.1, 0.1)
        c.circle(480, y - 320, 25, fill=1, stroke=0)
    c.save()
    return path


def test_what_only_moved_is_not_framed(tmp_path):
    old = below_a_picture(tmp_path / "old.pdf", 180)

    def frames(**new):
        found = compare_pdfs(old, below_a_picture(tmp_path / "new.pdf", 173, **new))["pages"][0]["changes"]
        assert {chg["kind"] for chg in found} <= {"visual"}
        return [[round(box[key] * size) for key, size in (("nx", 595), ("ny", 842), ("nw", 595), ("nh", 842))]
                for chg in found for box in chg["new_boxes"]]

    # The picture itself is another one now. That is one place, not twenty.
    plain = frames()
    assert len(plain) <= 1 and all(x >= 45 and y > 75 and x + w < 320 and y + h < 265 for x, y, w, h in plain)
    added = [box for box in frames(stamp=True) if box not in plain]
    assert len(added) == 1 and abs(added[0][0] - 455) < 9 and abs(added[0][1] - 570) < 12
    red = [box for box in frames(title=0.9) if box not in plain]
    assert len(red) == 1 and red[0][0] > 60 and red[0][3] < 26


OLD = ["Please check who is responsible for every asset.", "The check lists risks that no control covers.",
       "This reason is filled in by itself.", "The library offers 32 templates in five layers.", "Kept.", "The last line is as before."]
NEW = ["Please check who is the owner of every asset.", "The check lists all risks that no control covers.",
       "The library offers 28 templates in four layers.", "Something only the new version says.", "Kept.", "The last line is as before.",
       "This reason is filled in by itself."]


def rows(path, lines, pages=1):
    c = Canvas(str(path), pagesize=(595, 842))
    for _ in range(pages):
        c.setFont("Helvetica", 12)
        for i, line in enumerate(lines):
            c.drawString(50, 760 - 30 * i, line)
        c.showPage()
    c.save()
    return path


def test_every_changed_line_is_told_and_moved_ones_are_moved(tmp_path):
    found = compare_pdfs(rows(tmp_path / "old.pdf", OLD), rows(tmp_path / "new.pdf", NEW), visual_diff=False)
    told = [(c["kind"], c["old_text"], c["new_text"]) for c in found["pages"][0]["changes"]]
    assert sorted(told) == sorted([("replace", OLD[0], NEW[0]), ("replace", OLD[1], NEW[1]), ("replace", OLD[3], NEW[2]),
                                   ("insert", "", NEW[3]), ("move", OLD[2], OLD[2])])
    total = found["summary"]
    assert (total["total_changes"], total["replaced"], total["inserted"], total["deleted"], total["moved"]) == (5, 3, 1, 0, 1)
    assert "移動" in build_compare_report_html(found)
    # Lines without anything in common stay one change.
    found = compare_pdfs(rows(tmp_path / "old.pdf", ["abc def", "end"]), rows(tmp_path / "new.pdf", ["12345 67890", "end"]), visual_diff=False)
    assert [c["kind"] for c in found["pages"][0]["changes"]] == ["replace"]


def test_a_save_window_opens_in_a_real_folder(tmp_path):
    assert save_folder(str(tmp_path / "gone"), str(tmp_path)) == str(tmp_path)
    for none in ("", "\\Users\\somebody", str(tmp_path / "gone")):
        assert os.path.isabs(save_folder(none)) and os.path.isdir(save_folder(none))


@browser_test
def test_the_list_of_differences_is_easy_to_read(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, rows(tmp_path / "old.pdf", OLD, 4)) as app:
        ui, loc = app.page, app.page.locator
        app.server.app_state.open_in_new_tab(rows(tmp_path / "new.pdf", NEW, 4))
        ui.reload()
        ui.click('#tool-rail-list [data-open-drawer="compare"]')
        compare_tabs(ui)
        ui.click("#btn-run-compare")
        items = loc(".cmp-diff-item")
        expect(items).to_have_count(20)
        # What was chosen makes room, and the list goes down to the end of the panel.
        expect(loc("#cmp-source-card")).to_be_hidden()
        expect(loc("#cmp-chosen-old")).to_have_text("old.pdf")
        lists, panel = loc("#cmp-diff-list").bounding_box(), loc("#right-pane").bounding_box()
        assert lists["height"] > 380 and lists["y"] + lists["height"] > panel["y"] + panel["height"] - 90
        expect(loc(".cmp-diff-page")).to_have_count(4)
        assert items.first.locator(".cmp-diff-line > span").first.evaluate("e => parseFloat(getComputedStyle(e).fontSize)") >= 13
        # Only what differs is marked.
        lines = items.first.locator(".cmp-diff-line")
        assert "asset" not in "".join(lines.nth(0).locator("mark").all_inner_texts()) and "owner" in "".join(lines.nth(1).locator("mark").all_inner_texts())
        assert [line.locator("span").first.evaluate("e => e.textContent") for line in lines.all()] == [OLD[0], NEW[0]]
        # One kind at a time, in the list, on the pages and for the next difference
        expect(loc(".cmp-filter")).to_have_text(["全部 20", "修改 12", "新增 4", "移動 4"])
        loc('.cmp-filter[data-kind="move"]').click()
        expect(items).to_have_count(4)
        shown = lambda: ui.evaluate("[...document.querySelectorAll('#cmp-scroll-old .diff-box')].filter((e) => e.offsetParent).length")
        assert shown() == 4
        expect(loc("#cmp-page-indicator")).to_have_text("第 1 / 4 頁")
        ui.click("#btn-cmp-next-diff")
        expect(loc(".cmp-diff-item.active .cmp-tag")).to_have_text("移動")
        expect(loc("#cmp-page-indicator")).to_have_text("第 2 / 4 頁")
        loc('.cmp-filter[data-kind=""]').click()
        expect(items).to_have_count(20)
        # Other files can be chosen without leaving.
        ui.click("#btn-cmp-choose")
        expect(loc("#btn-run-compare")).to_be_visible()
        ui.click("#btn-run-compare")
        expect(loc("#cmp-source-card")).to_be_hidden()
        expect(items).to_have_count(20)


@browser_test
def test_the_result_has_its_own_tab_zoom_and_toolbar(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from tests.test_editor_browser import _fill_right

    with sync_playwright() as pw, App(pw, page(tmp_path / "old.pdf", pages=3)) as app:
        ui, loc = app.page, app.page.locator
        app.server.app_state.open_in_new_tab(page(tmp_path / "new.pdf", pages=3, stamp=0.9))
        app.server.app_state.native_dialogs["save_file"] = lambda name: str(tmp_path / name)
        ui.reload()
        ui.click("#btn-split-view")
        _fill_right(ui)
        lit = lambda: loc("#btn-split-view").evaluate("e => getComputedStyle(e).backgroundColor")
        ui.click("#tab-tools")
        shown, tab = lit(), loc(".compare-tab")
        ui.click('#tools-hub-grid [data-open-drawer="compare"]')
        compare_tabs(ui)
        ui.click("#btn-run-compare")
        expect(loc("#stage-compare")).to_be_visible()
        expect(tab).to_have_class("doc-tab compare-tab active")
        # The split belongs to the documents, and so do the tools that change them.
        ui.mouse.move(700, 600)
        ui.wait_for_timeout(400)
        assert lit() != shown
        assert loc("#btn-rotate-right").evaluate("e => e.inert") and not loc("#btn-fit-page").evaluate("e => e.inert")
        expect(loc("#page-total-label")).to_have_text("3")

        sheets = lambda: ui.evaluate("""() => ['old', 'new'].map((side) => {
          const pane = document.getElementById('cmp-scroll-' + side), sheet = pane.querySelector('.compare-canvas-wrap').getBoundingClientRect();
          return [sheet.width, sheet.height, pane.clientWidth, pane.clientHeight, pane.scrollWidth]; })""")
        for width, _, pane, _, _ in sheets():
            assert pane - 60 < width < pane
        ui.click("#btn-fit-page")
        for width, height, pane, tall, _ in sheets():
            assert tall - 70 < height < tall and width < pane
        ui.click("#btn-next-page")
        expect(loc("#cmp-page-indicator")).to_have_text("第 2 / 3 頁")
        ui.wait_for_timeout(300)
        loc("#zoom-select").select_option("200")
        for width, _, pane, _, inside in sheets():
            assert abs(width - 1190) < 3 and inside >= width  # Both edges can be reached.
        # The same page stays on screen, on both sides alike.
        expect(loc("#cmp-page-indicator")).to_have_text("第 2 / 3 頁")
        expect(loc("#input-page-jump")).to_have_value("2")
        ui.click("#btn-zoom-out")
        expect(loc("#zoom-select")).to_have_value("190")
        box = loc("#cmp-scroll-new").bounding_box()
        ui.mouse.move(box["x"] + 100, box["y"] + 200)
        ui.keyboard.down("Control")
        ui.mouse.wheel(0, 100)
        ui.keyboard.up("Control")
        expect(loc("#zoom-select")).to_have_value("180")
        ui.wait_for_function("""() => { const img = document.querySelectorAll('#cmp-scroll-old img')[1];
          return img.complete && img.naturalWidth > 595 * 1.7; }""")  # Drawn sharper for this size
        # The next difference is brought on screen, also sideways.
        ui.click("#btn-cmp-next-diff")
        ui.wait_for_timeout(200)
        spot, pane = loc("#cmp-scroll-new .diff-box.is-focused").bounding_box(), loc("#cmp-scroll-new").bounding_box()
        assert pane["x"] <= spot["x"] and spot["x"] + spot["width"] <= pane["x"] + pane["width"]

        # Saving the report stays here. Another tab can be used in between.
        ui.click("#btn-cmp-stage-export")
        expect(loc("#saved-notice-title")).to_have_text("已儲存比對報告")
        assert (tmp_path / "比對報告_old_vs_new.html").is_file()
        expect(loc("#stage-compare")).to_be_visible()
        ui.click(".split-half-right .doc-tab-title")
        expect(loc("#stage-reader")).to_be_visible()
        expect(loc("#btn-split-view")).to_have_attribute("aria-pressed", "true")
        assert not loc("#btn-rotate-right").evaluate("e => e.inert")
        tab.click()
        expect(loc("#stage-compare")).to_be_visible()
        expect(loc("#zoom-select")).to_have_value("180")
        # Closed from a document, that document stays.
        ui.click(".split-half-left .doc-tab-title")
        tab.locator(".tab-close").click()
        expect(tab).to_have_count(0)
        expect(loc("#stage-reader")).to_be_visible()
        expect(loc(".split-half")).to_have_count(2)


@browser_test
def test_a_rewritten_paragraph_can_be_seen_as_a_whole_or_word_by_word(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    def paper(name, middle):
        c = Canvas(str(tmp_path / name), pagesize=(595, 842))
        for y, lines in ((760, ["The first paragraph stays as it has always been.", "Nobody changed a word of it at any time."]), (640, middle),
                         (480, ["At the end there is a paragraph that stays too.", "It closes the page with the same words as before."])):
            for i, line in enumerate(lines):
                c.drawString(60, y - 15 * i, line)
        c.save()
        return tmp_path / name

    old = paper("old.pdf", ["Visitors must register at the gate two days earlier.", "A badge will then be sent to them by mail.", "Parking is available behind the main hall."])
    new = paper("new.pdf", ["Guests simply scan their invitation when arriving.", "Our staff accompanies everyone upstairs afterwards.", "Please use public transport if possible."])
    with sync_playwright() as pw, App(pw, old) as app:
        ui, loc = app.page, app.page.locator
        app.server.app_state.open_in_new_tab(new)
        ui.reload()
        ui.click('#tool-rail-list [data-open-drawer="compare"]')
        compare_tabs(ui)
        ui.click("#btn-run-compare")
        items, frames = loc(".cmp-diff-item"), loc("#cmp-scroll-new .diff-box")
        expect(items).to_have_count(1)
        expect(items.first.locator(".cmp-tag")).to_have_text("整段修改")
        expect(items.locator("mark")).to_have_count(0)
        expect(frames).to_have_count(1)
        assert frames.first.bounding_box()["height"] > 30
        loc("#cmp-detail label", has_text="逐字比較").click()
        expect(frames.first).not_to_have_class("is-block")
        assert items.count() > 1 or frames.count() > 1
        assert loc(".cmp-diff-item mark, .cmp-diff-item .cmp-diff-snippet").count() > 1
        ui.click("#btn-cmp-next-diff")
        # It is remembered.
        ui.click("#btn-cmp-choose")
        ui.click("#btn-run-compare")
        expect(loc('#cmp-detail input[value="words"]')).to_be_checked()
        loc("#cmp-detail label", has_text="合併大區塊").click()
        expect(items).to_have_count(1)
        expect(loc(".cmp-diff-item.active")).to_have_count(1)


@browser_test
def test_files_are_dropped_on_a_side_and_their_names_are_whole(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    long = "範例專案與帳號權限管理整合實例_員工版教學文件_"
    old, new = rows(tmp_path / f"{long}初稿.pdf", OLD), rows(tmp_path / f"{long}定稿.pdf", NEW)
    drop = """([target, names, kind]) => {
        const data = new DataTransfer();
        for (const [name, time, text] of names) data.items.add(new File([Uint8Array.from(atob(text), (c) => c.charCodeAt(0))], name, {type: "application/pdf", lastModified: time}));
        const to = document.querySelector(target);
        to.dispatchEvent(new DragEvent("dragover", {dataTransfer: data, bubbles: true, cancelable: true}));
        const lit = [...document.querySelectorAll(".cmp-side.is-over")].map((el) => el.dataset.side).join();
        if (kind !== "hover") to.dispatchEvent(new DragEvent("drop", {dataTransfer: data, bubbles: true, cancelable: true}));
        return [lit, document.querySelectorAll(".cmp-side.is-over").length];
    }"""
    import base64
    part = lambda path, time, name="": [name or path.name, time, base64.b64encode(path.read_bytes()).decode()]
    blank = Canvas(str(tmp_path / "open.pdf"))
    blank.drawString(60, 700, "Some other document")
    blank.save()
    with sync_playwright() as pw, App(pw, tmp_path / "open.pdf") as app:
        ui, loc = app.page, app.page.locator
        ui.click('#tool-rail-list [data-open-drawer="compare"]')
        names = loc("#cmp-old-file-name"), loc("#cmp-new-file-name")
        expect(names[0]).to_have_text("拖入檔案、上方分頁或頁面，也可以按「瀏覽」")  # The open document is offered, not filled in.
        # Two at once: the one that was changed earlier is the old one, however they were chosen.
        assert ui.evaluate(drop, ["#cmp-source-card h4", [part(new, 2000), part(old, 1000)], ""]) == ["old,new", 0]
        expect(names[0]).to_have_text(old.name)
        expect(names[1]).to_have_text(new.name)
        expect(loc("#cmp-old-source")).to_have_value("file")
        # Nothing is cut off, also in the narrow panel.
        for el in names:
            assert el.evaluate("(e) => e.scrollWidth <= e.clientWidth + 1 && e.scrollHeight <= e.clientHeight + 1 && getComputedStyle(e).textOverflow") == "clip"
        # One goes to the side it is dropped on.
        assert ui.evaluate(drop, ['.cmp-side[data-side="old"] select', [part(new, 5, "third.pdf")], ""]) == ["old", 0]
        expect(names[0]).to_have_text("third.pdf")
        expect(names[1]).to_have_text(new.name)
        ui.evaluate(drop, ['.cmp-side[data-side="old"]', [part(old, 5)], ""])
        ui.evaluate(drop, ['.cmp-side[data-side="new"]', [part(old, 5, "notes.docx")], ""])
        expect(loc(".toast", has_text="只能比對 PDF 檔案")).to_be_visible()
        expect(names[1]).to_have_text(new.name)
        ui.click("#btn-cmp-swap")
        expect(names[0]).to_have_text(new.name)
        ui.click("#btn-cmp-swap")
        ui.click("#btn-run-compare")
        expect(loc(".cmp-diff-item").first).to_be_visible()
        expect(loc("#cmp-chosen-new")).to_have_text(new.name)
        assert loc("#cmp-chosen-new").evaluate("(e) => e.scrollWidth <= e.clientWidth + 1")
        # No document was opened by all this, and with a result other files can be dropped as well.
        assert loc("#doc-tabs-strip .doc-tab:not(.compare-tab)").count() == 1
        ui.evaluate(drop, ["#cmp-diff-list", [part(new, 1), part(old, 2)], ""])
        expect(loc("#cmp-source-card")).to_be_visible()
        expect(names[0]).to_have_text(new.name)


@browser_test
def test_the_documents_to_compare_are_only_put_in_by_the_user(tmp_path):
    """Two were filled in unasked, by the order of the tabs. With a split one of them was not even on the screen."""
    from playwright.sync_api import expect, sync_playwright

    files = [rows(tmp_path / f"{name}.pdf", OLD, 1) for name in ("one", "two", "three")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        names = loc("#cmp-old-file-name"), loc("#cmp-new-file-name")
        ui.click('#tool-rail-list [data-open-drawer="compare"]')
        for name in names:
            expect(name).to_have_class(re.compile("is-empty"))
        pull_tab(ui, "three", '.cmp-side[data-side="new"]')
        expect(names[1]).to_have_text("three.pdf")
        # The panel stays open while another document is brought up. What was chosen stays.
        loc(".doc-tab", has_text="one.pdf").click()
        pull(ui, loc("#reader-scroll .preview-canvas-wrap").first, '.cmp-side[data-side="old"]')
        expect(names[0]).to_have_text("one.pdf")
        expect(names[1]).to_have_text("three.pdf")
        # One side is emptied without the other.
        ui.click("#btn-cmp-remove-old")
        expect(names[0]).to_have_class(re.compile("is-empty"))
        expect(loc("#btn-cmp-remove-old")).to_be_hidden()
        expect(names[1]).to_have_text("three.pdf")
        ui.set_input_files("#input-cmp-old", str(files[1]))
        expect(names[0]).to_have_text("two.pdf")
        ui.click("#btn-cmp-remove-old")
        expect(names[0]).to_have_class(re.compile("is-empty"))
        ui.set_input_files("#input-cmp-old", str(files[1]))  # The same file can be chosen again.
        expect(names[0]).to_have_text("two.pdf")
        ui.click("#btn-cmp-remove-new")
        ui.click("#btn-run-compare")
        expect(loc(".toast", has_text="請先選擇「新版 PDF」")).to_be_visible()
        # A document is on one side only.
        pull_tab(ui, "one", '.cmp-side[data-side="old"]')
        pull_tab(ui, "one", '.cmp-side[data-side="new"]')
        expect(names[1]).to_have_text("one.pdf")
        expect(names[0]).to_have_class(re.compile("is-empty"))
        # A document opened meanwhile is in the list, and a closed one is gone.
        ui.click("#btn-new-tab")
        expect(loc("#cmp-old-source option")).to_have_count(5)
        expect(names[1]).to_have_text("one.pdf")
        loc(".doc-tab", has_text="one.pdf").locator(".tab-close").click()
        expect(loc("#cmp-old-source option")).to_have_count(4)
        expect(names[1]).to_have_class(re.compile("is-empty"))


@browser_test
def test_both_sides_of_the_split_are_compared_as_they_look(tmp_path):
    """What is drawn and not saved yet was missing in the comparison"""
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [rows(tmp_path / f"{name}.pdf", OLD, 1) for name in ("right", "other", "left")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        state = app.server.app_state
        ui.click("#btn-split-view")
        _fill_right(ui)  # The first one goes to the right side, "other" stays outside.
        right = ui.frame_locator("#split-pane-frame")
        expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")

        def draw(pane):
            box = at_rest(pane.locator(".preview-canvas-wrap").first)
            ui.mouse.move(box["x"] + box["width"] * 0.3, box["y"] + box["height"] * 0.45)  # Clear of the notices
            ui.mouse.down()
            ui.mouse.move(box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.5, steps=5)
            ui.mouse.up()

        def found():
            with ui.expect_response("**/api/compare/run") as answer:
                ui.click("#btn-run-compare")
            result = answer.value.json()
            return [chg["kind"] for page in result["pages"] for chg in page["changes"]], result["old_name"], result["new_name"]

        ui.click('#tool-rail-list [data-open-drawer="compare"]')
        pull_tab(ui, "left", '.cmp-side[data-side="old"]')  # A split is pulled as a whole: left is old, right is new.
        expect(loc("#cmp-old-file-name")).to_have_text("left.pdf")
        expect(loc("#cmp-new-file-name")).to_have_text("right.pdf")
        assert found() == ([], "left.pdf", "right.pdf")
        ui.click("#btn-cmp-exit")

        ui.click('#edit-rail [data-canvas-tool="arrow"]')
        expect(right.locator(".page-overlay-layer.brushing").first).to_be_attached()  # The tool has reached the right side.
        draw(right)
        assert until(lambda: right.locator("body").evaluate("FoldPDFEditor.pending().total")) == 1
        ui.click('#edit-rail [data-canvas-tool=""]')
        kinds, *who = found()
        assert kinds and set(kinds) == {"visual"} and who == ["left.pdf", "right.pdf"]
        # Comparing leaves the document as it is, with the drawing still open to changes.
        assert not any(doc.dirty for doc in state.tabs.values())
        ui.click("#btn-cmp-exit")
        assert right.locator("body").evaluate("FoldPDFEditor.pending().total") == 1

        # The same after the split has been left, when neither of the two is on the screen.
        loc(".doc-tab:not(.split-half)", has_text="other.pdf").click()
        expect(loc("#split-pane-host")).to_be_hidden()
        kinds, *_ = found()
        assert kinds and set(kinds) == {"visual"}


@browser_test
def test_what_is_on_the_screen_can_be_pulled_onto_the_boxes(tmp_path):
    """New users pulled the page itself to the box, and nothing happened: the movement only selected its text."""
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [rows(tmp_path / f"{name}.pdf", OLD, 2) for name in ("one", "two", "three")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        queue = app.server.app_state.merge_queue
        old, new = loc("#cmp-old-file-name"), loc("#cmp-new-file-name")

        page = loc("#reader-scroll .preview-canvas-wrap").first
        ui.click("#btn-toggle-left")
        ui.click('#tool-rail-list [data-open-drawer="compare"]')
        expect(loc("#thumb-list .thumb-item")).to_have_count(2)
        ui.wait_for_timeout(500)
        pull(ui, page, '.cmp-side[data-side="new"]')
        expect(new).to_have_text("three.pdf")
        assert ui.evaluate("getSelection().toString()") == ""
        pull(ui, loc(".doc-tab", has_text="one.pdf"), '.cmp-side[data-side="old"]', at=(0.3, 0.5))
        expect(old).to_have_text("one.pdf")
        pull(ui, loc("#thumb-list .thumb-item").first, '.cmp-side[data-side="old"]')
        expect(old).to_have_text("three.pdf")
        # Words that were selected before are dragged by the browser itself. They stand for their page as well.
        word = loc("#reader-scroll .reader-text span").first
        word.dblclick()
        assert ui.evaluate("getSelection().toString()")
        at = word.bounding_box()
        ui.mouse.move(at["x"] + 6, at["y"] + at["height"] / 2)
        ui.mouse.down()
        ui.mouse.move(at["x"] + 80, at["y"] + 40, steps=4)
        target = loc('.cmp-side[data-side="new"]').bounding_box()
        ui.mouse.move(target["x"] + 40, target["y"] + 15, steps=5)
        ui.mouse.up()
        expect(new).to_have_text("three.pdf")
        # Text is selected as before when the pointer stays on the page.
        ui.mouse.click(at["x"] + 200, at["y"] + 300)
        ui.mouse.move(at["x"] + 1, at["y"] + at["height"] / 2)
        ui.mouse.down()
        ui.mouse.move(at["x"] + 90, at["y"] + at["height"] / 2, steps=5)
        ui.mouse.up()
        assert ui.evaluate("getSelection().toString()").strip()

        ui.click("#btn-drawer-back")
        ui.click('#tool-rail-list [data-open-drawer="merge"]')
        ui.mouse.click(at["x"] + 200, at["y"] + 300)
        ui.wait_for_timeout(400)
        pull(ui, page, "#merge-dropzone")
        expect(loc("#merge-list .merge-row")).to_have_count(1)
        pull(ui, loc("#thumb-list .thumb-item").nth(1), "#merge-dropzone")
        expect(loc("#merge-list .merge-row")).to_have_count(2)
        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
        ui.wait_for_timeout(400)
        pull(ui, right.locator(".preview-canvas-wrap").first, "#merge-dropzone")
        expect(loc("#merge-list .merge-row")).to_have_count(3)
        pull(ui, loc(".split-half-left"), "#merge-dropzone", at=(0.3, 0.5))  # The split as a whole
        expect(loc("#merge-list .merge-row")).to_have_count(5)
        assert [item["name"] for item in queue.items] == ["three.pdf", "three.pdf", "one.pdf", "three.pdf", "one.pdf"]
        assert all(item["pages"] == 2 for item in queue.items)
        # While drawing, a movement that leaves the page draws and nothing else.
        ui.click('#edit-rail [data-canvas-tool="arrow"]')
        box, target = page.bounding_box(), loc("#merge-dropzone").bounding_box()
        ui.mouse.move(box["x"] + 100, box["y"] + 200)
        ui.mouse.down()
        ui.mouse.move(target["x"] + 60, target["y"] + 15, steps=6)
        ui.mouse.up()
        assert len(queue.items) == 5


@browser_test
def test_an_old_list_of_recent_files_does_not_cover_a_newer_one(tmp_path, monkeypatch):
    """The list that was asked for first can come last. Then a file that had just been starred looked as if it was not."""
    import time

    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import _FoldPDFRequestHandler as Handler

    plain, slow = Handler._send_json, []

    def late(self, *args, **kw):
        if slow and self.path.startswith("/api/workspace/recent"):
            time.sleep(slow.pop())
        return plain(self, *args, **kw)

    monkeypatch.setattr(Handler, "_send_json", late)
    files = [rows(tmp_path / f"{name}.pdf", OLD, 1) for name in ("shown", "other")]
    with sync_playwright() as pw, App(pw, files[0]) as app:
        ui = app.page
        app.server.app_state.workspace.remember(str(files[1]))
        ui.click("#tab-home")
        star = ui.locator(".home-recent-row", has_text="other.pdf").locator(".home-pin-btn")
        expect(star).to_contain_text("釘選")
        ui.wait_for_timeout(300)
        slow.append(1.2)
        with ui.expect_response(lambda r: "/api/workspace/recent" in r.url and r.request.post_data == "{}") as old:
            ui.click("#tab-tools") if ui.locator("#tab-tools").count() else ui.locator(".doc-tab[data-tab-id]").first.click()
            ui.click("#tab-home")
            ui.wait_for_timeout(200)
            star.click()
            expect(star).to_contain_text("已釘選")
        old.value.body()
        ui.wait_for_timeout(200)
        expect(star).to_contain_text("已釘選")


@browser_test
def test_files_listed_on_the_home_page_can_be_pulled_onto_the_boxes(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    files = [rows(tmp_path / f"{name}.pdf", OLD, 2) for name in ("shown", "first", "second", "gone")]
    with sync_playwright() as pw, App(pw, files[0]) as app:
        ui, loc = app.page, app.page.locator
        state = app.server.app_state
        for path in files[1:]:
            state.workspace.remember(str(path))
        files[3].unlink()
        ui.click("#tab-home")
        ui.reload()
        ui.click("#tab-home")
        row = lambda name: loc(".home-recent-row", has_text=f"{name}.pdf")
        name = lambda what: row(what).locator(".work-file")
        row("second").locator(".home-pin-btn").click()  # A starred one is listed in the same way.
        expect(row("second").locator(".home-pin-btn")).to_contain_text("已釘選")
        ui.click('#tool-rail-list [data-open-drawer="compare"]')
        pull(ui, name("first"), '.cmp-side[data-side="old"]')
        expect(loc("#cmp-old-file-name")).to_have_text("first.pdf")
        pull(ui, name("second"), '.cmp-side[data-side="new"]')
        expect(loc("#cmp-new-file-name")).to_have_text("second.pdf")
        assert len(state.tabs) == 1  # Nothing was opened for it.
        with ui.expect_response("**/api/compare/run") as answer:
            ui.click("#btn-run-compare")
        assert answer.value.ok and answer.value.json()["old_name"] == "first.pdf"

        ui.click("#tab-home")
        ui.click("#btn-drawer-back")
        ui.click('#tool-rail-list [data-open-drawer="merge"]')
        pull(ui, name("second"), "#merge-dropzone")
        expect(loc("#merge-list .merge-row")).to_have_count(1)
        pull(ui, name("gone"), "#merge-dropzone")
        expect(loc(".toast.error")).to_contain_text("找不到「gone.pdf」")
        assert [item["name"] for item in state.merge_queue.items] == ["second.pdf"]
        # Pulled a little and let go on the same name: not opened. A click still opens it.
        box = name("first").bounding_box()
        ui.mouse.move(box["x"] + 10, box["y"] + 6)
        ui.mouse.down()
        ui.mouse.move(box["x"] + 25, box["y"] + 8, steps=4)
        ui.mouse.up()
        ui.wait_for_timeout(500)
        assert len(state.tabs) == 1
        name("first").click()
        expect(loc(".doc-tab.active")).to_contain_text("first.pdf")
