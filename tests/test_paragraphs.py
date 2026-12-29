"""A paragraph is edited as a whole: its words move on to the next lines, and other lines stay as they are."""
import re
import shutil
import subprocess
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from foldpdf.editor_ops import apply_annotations, extract_page_text_blocks
from foldpdf.paragraphs import add_paragraphs
from tests.test_speech import App, browser_test

BODY = ["本辦法所稱申報文件係指依規定應於期限內送達之各項表單", "及其附件並以電子檔案形式保存於指定位置供後續查核使用", "相關人員應依照程序辦理。"]
NEXT = "下一段從這裡開始而且和上面沒有關係"
TITLE = "範例文件管理措施及紀錄申報辦法修正說明"


def setup_module():
    pdfmetrics.registerFont(TTFont("WrapKai", "foldpdf/assets/fonts/LXGWWenKaiTC-Regular.ttf"))


def write(path, rows, size=(500, 700), lines=()):
    c = Canvas(str(path), pagesize=size)
    for x, y, font, text in rows:
        c.setFont("WrapKai", font)
        c.drawString(x, size[1] - y, text)
    for box in lines:
        c.rect(box[0], size[1] - box[1] - box[3], box[2], box[3])
    c.save()
    return path


def told(path, number=0):
    """The paragraphs of a page as lists of texts, and all that is known about them by their first line"""
    page = extract_page_text_blocks(path, number, spots=True)
    add_paragraphs(path, number, page)
    texts = [b["text"] for b in page["blocks"]]
    assert not any("spots" in b for b in page["blocks"])
    return [[texts[i] for i in p["lines"]] for p in page["paragraphs"]], {texts[p["lines"][0]]: p for p in page["paragraphs"]}


def paragraph(path, after=220):
    return write(path, [(60, 60, 20, TITLE)] + [(60, 120 + 24 * i, 14, row) for i, row in enumerate(BODY)] + [(60, after, 14, NEXT)])


def test_words_are_spread_over_the_lines():
    node = shutil.which("node")
    if not node:
        pytest.skip("Requires Node.js")
    subprocess.run([node, str(Path(__file__).with_name("paragraph_flow.js"))], check=True, timeout=30)


def test_lines_of_one_paragraph_belong_together(tmp_path):
    groups, about = told(paragraph(tmp_path / "a.pdf"))
    assert groups == [[TITLE], BODY, [NEXT]]
    assert about[BODY[0]]["rows"] == 1 and abs(about[BODY[0]]["wide"] - 1) < 0.01  # The gap before the next one
    # An indented first line, items of a list, and lines that are equally long by chance
    rows = [(88, 100, 14, "　" + BODY[0][:-2]), (60, 124, 14, BODY[1]), (60, 148, 14, BODY[2]),
            (60, 220, 14, "一、" + BODY[0][:-2]), (60, 244, 14, "二、" + BODY[0][:-2]), (88, 268, 14, BODY[1][:-2]),
            (60, 340, 14, "甲欄位的內容文字"), (60, 364, 14, "乙欄位的內容文字")]
    groups, _ = told(write(tmp_path / "b.pdf", rows))
    assert [len(g) for g in groups] == [3, 1, 2, 1, 1]


def test_room_is_only_where_the_page_is_empty(tmp_path):
    _, about = told(write(tmp_path / "a.pdf", [(60, 100, 20, TITLE), (60, 124, 14, BODY[0])]))
    assert about[TITLE]["rows"] == 0
    cells = [(64, 100, 14, "欄位名稱"), (184, 100, 14, "內容")]
    _, about = told(write(tmp_path / "b.pdf", cells, lines=[(60, 82, 120, 26), (180, 82, 120, 26), (60, 108, 120, 26)]))
    assert about["欄位名稱"]["rows"] == 0
    _, about = told(write(tmp_path / "c.pdf", cells, lines=[(60, 82, 120, 60), (180, 82, 120, 60)]))
    assert about["欄位名稱"]["rows"] >= 1 and about["欄位名稱"]["right"] * 500 < 184
    first = "一、申請人應備妥各項表單並於期限內送達指定之單位辦理"
    _, about = told(write(tmp_path / "d.pdf", [(60, 100, 14, first), (60, 160, 14, "二、逾期者不予受理")]))
    assert abs(about[first]["x"] * 500 - 60 - 28) < 1  # A second line starts below the words of the item.


def test_text_beside_a_picture_is_a_paragraph_too(tmp_path):
    """The lines end at some distance from the picture, and other text of the page is wider."""
    beside = ["常見的是補不適用理由、確認風險準則、寫可能性與衝擊定義、指", "定負責人。"]
    rows = [(60, 60, 12, "整頁寬度的說明文字，一直寫到右邊界，比下面圖片旁邊的文字還要寬上許多，用來判斷欄寬。"),
            (60, 120, 13, beside[0]), (60, 142, 13, beside[1]), (60, 190, 13, "再匯出")]
    groups, about = told(write(tmp_path / "a.pdf", rows, size=(620, 700), lines=[(470, 90, 120, 200)]))
    assert beside in groups
    assert abs(about[beside[0]]["right"] * 620 - 60 - 13 * len(beside[0])) < 1


BESIDE = ["不需註冊、不會上傳。換電腦或清除瀏覽資料前，請到", "「專案管理」匯出專案檔。修改累積到比較多的時候，畫", "面上方會提醒備份。"]


def watermarked(path):
    """A narrow column with little else on the page, and the letters of a watermark between its lines"""
    c = Canvas(str(path), pagesize=(500, 400))
    c.setFont("WrapKai", 11)
    for i, row in enumerate(BESIDE):
        c.drawString(60, 300 - 18 * i, row)
    c.drawString(60, 220, "下一段的文字在這裡")
    c.setFillColorRGB(0.6, 0.6, 0.6)
    c.setFillAlpha(0.35)
    c.translate(230, 260)
    c.rotate(40)
    c.setFont("WrapKai", 48)
    c.drawCentredString(0, 0, "內部文件")
    c.save()
    return path


def with_icons(path):
    """Bold words, icons from another font that lie on top of each other, then the text"""
    pdfmetrics.registerFont(TTFont("WrapSerif", "foldpdf/assets/fonts/NotoSerifTC-Regular.ttf"))
    rows = ["此類軟體通常面向個人用戶或中小型企業，價格相對親民。", "例如，範例公司的防毒版三年一台標準盒裝的建議售價為新臺", "幣九百九十元。"]
    c = Canvas(str(path), pagesize=(500, 400))
    c.setFont("WrapSerif", 12)
    c.drawString(40, 300, "傳統防毒軟體：")
    for x, y in ((124, 303), (120, 303), (128, 303), (44, 285), (40, 285)):
        c.setFont("WrapSerif", 12)
        c.drawString(x, y, "\u25a0")
    for i, (x, row) in enumerate(zip((144, 58, 40), rows)):
        c.setFont("WrapKai", 12)
        c.drawString(x, 300 - 18 * i, row)
    c.save()
    return path, rows


def test_icons_between_words_are_part_of_the_line(tmp_path):
    path, rows = with_icons(tmp_path / "a.pdf")
    groups, _ = told(path)
    lines = next(g for g in groups if rows[2] in g)
    assert lines[0].startswith("傳統防毒軟體：") and lines[0].endswith(rows[0]) and "\u25a0" in lines[0]
    assert lines[1].endswith(rows[1]) and lines[1].startswith("\u25a0") and len(lines) == 3
    # New words push them aside. The letters keep their fonts, and new ones look like the text, not like the icon.
    old = next(b for b in extract_page_text_blocks(path, 0)["blocks"] if b["text"] == lines[0])
    new = lines[0].replace("此類軟體通常", "全新軟體")
    apply_annotations(path, tmp_path / "b.pdf", [dict(type="text_edit", in_place=lines[0], text=new, page_index=0,
                                                      **{k: old[k] for k in ("nx", "ny", "nw", "nh", "baseline")})])
    blocks = extract_page_text_blocks(tmp_path / "b.pdf", 0)["blocks"]
    assert blocks[0]["text"] == new
    from tests.test_line_edit import letters

    seen = {ch: font for ch, font, _, y in letters(tmp_path / "b.pdf") if y > 299}
    assert "WenKai" in seen["全"] and "WenKai" in seen["新"]
    assert "Serif" in seen["傳"]


def test_a_watermark_does_not_come_between_lines(tmp_path):
    groups, about = told(watermarked(tmp_path / "a.pdf"))
    assert BESIDE in groups and about[BESIDE[0]]["rows"] >= 1


def test_chosen_lines_belong_together(tmp_path):
    rows = [(60, 100, 14, "甲欄位的內容"), (60, 124, 14, "乙欄位的內容"), (60, 148, 11, "丙欄位的內容"), (300, 100, 14, "別欄的文字")]
    path = write(tmp_path / "a.pdf", rows)

    def groups(*chosen):
        page = extract_page_text_blocks(path, 0, spots=True)
        texts = [b["text"][0] for b in page["blocks"]]
        add_paragraphs(path, 0, page, chosen=[[texts.index(ch) for ch in group] for group in chosen])
        return ["".join(texts[i] for i in p["lines"]) for p in page["paragraphs"]]

    assert sorted(groups()) == sorted("甲乙丙別")
    assert groups("乙甲丙")[0] == "甲乙丙"
    assert "甲別" not in groups("甲別") and len(groups("甲別")) == 4  # Side by side is not a paragraph.
    # Lines can be taken out of a paragraph as well.
    path = paragraph(tmp_path / "b.pdf")
    page = extract_page_text_blocks(path, 0, spots=True)
    add_paragraphs(path, 0, page, chosen=[[2, 3]])
    assert sorted(p["lines"] for p in page["paragraphs"]) == [[0], [1], [2, 3], [4]]


def test_a_line_can_become_empty(tmp_path):
    path, out = paragraph(tmp_path / "a.pdf"), tmp_path / "b.pdf"
    line = next(b for b in extract_page_text_blocks(path, 0)["blocks"] if b["text"] == BODY[2])
    apply_annotations(path, out, [dict(type="text_edit", in_place=BODY[2], text="", page_index=0,
                                       **{k: line[k] for k in ("nx", "ny", "nw", "nh", "baseline")})])
    assert [b["text"] for b in extract_page_text_blocks(out, 0)["blocks"]] == [TITLE, *BODY[:2], NEXT]


def drafts(page):
    return page.evaluate("FoldPDFEditor.annotationPayload()")


def result(app):
    assert app.page.evaluate("FoldPDFEditor.commitAnnotations()")
    path = app.server.app_state.session.materialize_temp_pdf()
    try:
        return [b for b in extract_page_text_blocks(path, 0)["blocks"] if b["text"].strip()]
    finally:
        path.unlink()


def open_line(page, number):
    page.locator(".overlay-text-block").nth(number).click()
    field = page.locator(".inline-pdf-text")
    return field


@browser_test
def test_editing_a_whole_paragraph(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    whole = "".join(BODY)
    with sync_playwright() as pw, App(pw, paragraph(tmp_path / "a.pdf")) as app:
        page = app.page
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        texts = lambda: [d["text"] for d in drafts(page)]
        away = lambda: page.locator(".page-overlay-layer").first.click(position={"x": 30, "y": 600})

        # Any line opens the paragraph, with the caret at the letter that was clicked.
        line = page.locator(".overlay-text-block").nth(2).bounding_box()
        page.mouse.click(line["x"] + line["width"] * 5 / 26 + 1, line["y"] + line["height"] / 2)
        field = page.locator("textarea.inline-pdf-text")
        expect(field).to_have_value(whole)
        assert field.evaluate("e => e.selectionStart") == 26 + 5
        # It covers its lines, letter on letter.
        area = field.bounding_box()
        top = page.locator(".overlay-text-block").nth(1).bounding_box()
        assert abs(area["x"] + 2 - top["x"]) < 2 and abs(area["y"] - top["y"]) < top["height"] * 0.7

        # A corrected letter changes one line.
        page.keyboard.type("新")
        page.keyboard.press("Delete")
        away()
        expect(field).to_have_count(0)
        assert texts() == [BODY[1][:5] + "新" + BODY[1][6:]]
        page.keyboard.press("Control+z")
        assert texts() == []

        # More words push the others on. Lines before them stay, and it is one step to undo.
        open_line(page, 1).evaluate("e => e.setSelectionRange(30, 30)")
        page.keyboard.type("新增加的說明文字")
        expect(page.locator(".paragraph-hint")).to_contain_text("Esc 取消")
        page.keyboard.press("Control+Enter")
        assert len(texts()) == 2 and "".join([BODY[0], *texts()]) == whole[:30] + "新增加的說明文字" + whole[30:]
        page.wait_for_function("document.querySelectorAll('.source-edit.as-saved').length === 2")
        page.keyboard.press("Control+z")
        assert texts() == []
        page.keyboard.press("Control+y")
        # Opened again it is still one text. Taking the words out again leaves no change behind.
        field = open_line(page, 3)
        expect(field).to_have_value(whole[:30] + "新增加的說明文字" + whole[30:])
        field.fill(whole)
        away()
        assert texts() == []
        # Esc keeps everything as it was.
        open_line(page, 1).fill("不要了")
        page.keyboard.press("Escape")
        assert texts() == []

        # Another line below, as long as the page is empty there
        long = whole[:-1] + "，並應於完成後通知承辦單位留存紀錄以備查考。"
        field = open_line(page, 1)
        field.fill(long)
        expect(page.locator(".paragraph-hint")).to_contain_text("多出 1 行")
        away()
        assert "".join(BODY[:2] + texts()) == long
        # With still more there is no room, and nothing gets lost.
        field = open_line(page, 1)
        expect(field).to_have_value(long)
        field.fill(long + "再加上很多很多放不下的文字" * 4)
        expect(page.locator(".inline-paragraph.is-full")).to_be_visible()
        page.keyboard.press("Escape")
        rows = result(app)
        assert "".join(b["text"] for b in rows[1:-1]) == long and rows[-1]["text"] == NEXT
        assert len(rows) == 6 and all(b["nx"] + b["nw"] < 0.89 for b in rows)
        places = [round((b["ny"] + b["baseline"]) * 700) for b in rows]
        assert places == [60, 120, 144, 168, 192, 220] or places[4] in range(184, 200), places


@browser_test
def test_shorter_paragraphs_lines_ended_by_hand_and_work_that_is_kept(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, paragraph(tmp_path / "a.pdf", after=300)) as app:
        page = app.page
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        open_line(page, 1).fill(BODY[0] + "到此為止。")
        # What is being typed is part of what is recovered after a crash.
        kept = page.evaluate("FoldPDFEditor.recoverySnapshot([...document.querySelectorAll('.doc-tab.active')][0]?.dataset.tabId || '')")
        if kept["drafts"]:
            assert [d["text"] for d in kept["drafts"]] == ["到此為止。", ""]
        page.keyboard.press("Control+Enter")
        assert [d["text"] for d in drafts(page)] == ["到此為止。", ""]
        field = open_line(page, 2)
        expect(field).to_have_value(BODY[0] + "到此為止。")
        field.fill("第一點說明\n第二點說明\n第三點說明\n第四點說明")
        page.keyboard.press("Control+Enter")
        field = open_line(page, 1)
        expect(field).to_have_value("第一點說明\n第二點說明\n第三點說明\n第四點說明")
        page.keyboard.press("Escape")
        assert [b["text"] for b in result(app)] == [TITLE, "第一點說明", "第二點說明", "第三點說明", "第四點說明", NEXT]


@browser_test
def test_a_single_line_asks_before_it_goes_on_below(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, paragraph(tmp_path / "a.pdf")) as app:
        page, offer = app.page, app.page.locator(".wrap-offer")
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        texts = lambda: [d["text"] for d in drafts(page)]
        longer = TITLE + "以及其他補充資料一覽表"

        def change():
            field = open_line(page, 0)
            expect(field).to_have_value(TITLE)
            field.fill(longer)
            field.press("Enter")

        change()
        expect(offer).to_be_visible()
        assert texts() == [longer]
        offer.get_by_role("button", name="維持一行").click()
        expect(offer).to_have_count(0)
        assert texts() == [longer]
        page.keyboard.press("Control+z")
        change()
        offer.get_by_role("button", name="換到下一行").click()
        expect(offer).to_have_count(0)
        page.keyboard.press("Control+z")
        assert texts() == [longer]
        page.keyboard.press("Control+y")
        rows = result(app)
        assert rows[0]["text"] + rows[1]["text"] == longer and rows[1]["ny"] > rows[0]["ny"]
        assert abs(rows[0]["nx"] - rows[1]["nx"]) < 0.004 and abs(rows[0]["font_size"] - rows[1]["font_size"]) < 0.2


@browser_test
def test_more_text_has_the_look_of_its_paragraph(tmp_path):
    """Web pages often draw their letters (Type 3), and PDFium does not name such fonts."""
    from playwright.sync_api import sync_playwright

    pdfmetrics.registerFont(TTFont("WrapSerif", "foldpdf/assets/fonts/NotoSerifTC-Regular.ttf"))
    path = tmp_path / "a.pdf"
    c = Canvas(str(path), pagesize=(500, 700))
    c.setFillColorRGB(0.4, 0.4, 0.4)
    c.setFont("WrapSerif", 14)
    for i, row in enumerate(BODY):
        c.drawString(60, 580 - 24 * i, row)
    c.save()
    with sync_playwright() as pw, App(pw, path) as app:
        app.page.click('#edit-rail [data-canvas-tool="text_edit"]')
        open_line(app.page, 0).fill("".join(BODY) * 2)
        app.page.keyboard.press("Control+Enter")
        box = next(d for d in drafts(app.page) if d["type"] == "textbox")
        assert (box["font_id"], box["color"], box["font_size"]) == ("builtin_noto_serif_tc", "#666666", 14)
        assert re.sub(r"\s", "", "".join(b["text"] for b in result(app))) == "".join(BODY) * 2


@browser_test
def test_selected_lines_are_edited_together_from_the_menu(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    rows = [(60, 100, 14, "第一點沒有寫完"), (60, 124, 14, "第二點也是一樣"), (60, 148, 14, "第三點自己一行"), (60, 172, 14, "第四點自己一行")]
    with sync_playwright() as pw, App(pw, write(tmp_path / "a.pdf", rows)) as app:
        page, field = app.page, app.page.locator(".inline-pdf-text")
        expect(page.locator(".reader-text .reader-line").first).to_be_visible()

        def menu(first, last, button=False):
            a, b = (page.locator(".reader-text .reader-line", has_text=text).bounding_box() for text in (first, last))
            page.mouse.move(a["x"] + 2, a["y"] + a["height"] / 2)
            page.mouse.down()
            page.mouse.move(b["x"] + b["width"] * 0.7, b["y"] + b["height"] / 2, steps=8)
            page.mouse.up()
            if button:
                return page.click('#edit-rail [data-canvas-tool="text_edit"]')
            page.mouse.click(b["x"] + 20, b["y"] + b["height"] / 2, button="right")
            page.locator(".ctx-item", has_text="改字").click()

        menu("第一點", "第二點")
        expect(field).to_have_value("第一點沒有寫完第二點也是一樣")
        assert page.evaluate("FoldPDFEditor.getMode()") == "text_edit"
        assert field.evaluate("e => e.selectionStart") in (12, 13)
        page.keyboard.press("Control+a")
        page.keyboard.type("改成比較短")
        page.keyboard.press("Control+Enter")
        assert [d["text"] for d in drafts(page)] == ["改成比較短", ""]
        # A click finds the same lines again. The others are still on their own.
        open_line(page, 1)
        expect(field).to_have_value("改成比較短")
        page.keyboard.press("Escape")
        open_line(page, 2)
        expect(field).to_have_value("第三點自己一行")
        page.keyboard.press("Escape")
        # The button on the left does the same with the selected words. Without any it only starts the tool.
        page.click('#edit-rail [data-canvas-tool=""]')
        menu("第三點", "第四點", button=True)
        expect(field).to_have_value("第三點自己一行第四點自己一行")
        page.keyboard.press("Escape")
        page.click('#edit-rail [data-canvas-tool=""]')
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        expect(page.locator(".overlay-text-block").first).to_be_visible()
        expect(field).to_have_count(0)
        # Lines framed with the tool in hand have it in their menu too, wherever the page is clicked.
        a, b = (page.locator(".overlay-text-block").nth(i).bounding_box() for i in (2, 3))
        page.mouse.move(a["x"] - 25, a["y"] - 3)
        page.mouse.down()
        page.mouse.move(b["x"] + b["width"] * 0.6, b["y"] + b["height"] - 2, steps=8)
        page.mouse.up()
        expect(page.locator(".overlay-text-block.selected")).to_have_count(2)
        page.mouse.click(b["x"] + 30, b["y"] + b["height"] / 2, button="right")
        page.locator(".ctx-item", has_text="改字").click()
        expect(field).to_have_value("第三點自己一行第四點自己一行")
        page.keyboard.press("Escape")
        page.click("#btn-te-clear-sel")
        page.mouse.click(b["x"] + 30, b["y"] + b["height"] / 2, button="right")
        expect(page.locator(".ctx-item").first).to_be_visible()
        expect(page.locator(".ctx-item", has_text="改字")).to_have_count(0)
        page.keyboard.press("Escape")
        # A single line
        page.click('#edit-rail [data-canvas-tool=""]')
        menu("第一點", "第一點")
        expect(field).to_have_value("改成比較短")
        page.keyboard.press("Escape")
        assert [b["text"] for b in result(app)] == ["改成比較短", "第三點自己一行", "第四點自己一行"]


@browser_test
def test_color_and_size_leave_the_letters_as_they_are(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from tests.test_line_edit import letters

    pdfmetrics.registerFont(TTFont("WrapSerif", "foldpdf/assets/fonts/NotoSerifTC-Regular.ttf"))
    path = tmp_path / "a.pdf"
    c = Canvas(str(path), pagesize=(500, 400))
    text = c.beginText(60, 300)
    text.setFont("WrapSerif", 14)
    text.setTextRenderMode(2)  # Bold as Word writes it
    text.textOut("傳統防毒軟體：")
    text.setTextRenderMode(0)
    text.setFont("WrapKai", 14)
    text.textOut("適合一般用戶。")
    c.drawText(text)
    c.setFont("WrapKai", 14)
    for i, row in enumerate(BODY):
        c.drawString(60, 220 - 24 * i, row)
    c.save()
    before = letters(path)
    with sync_playwright() as pw, App(pw, path) as app:
        page = app.page
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        sizes, color = page.locator("#fmt-font-size"), page.locator("#fmt-fg-color")
        shown = lambda: sizes.evaluate("e => e.selectedOptions[0].textContent")
        expect(open_line(page, 0)).to_have_value("傳統防毒軟體：適合一般用戶。")
        assert shown() == "原 14 pt"
        page.keyboard.press("Escape")
        color.fill("#22c55e")
        page.wait_for_function("document.querySelectorAll('.source-edit.as-saved').length === 1")
        # A word is added to the green line, then the paragraph below gets larger as a whole.
        open_line(page, 0).fill("傳統防毒軟體：適合每個一般用戶。")
        page.keyboard.press("Enter")
        open_line(page, 1)
        page.keyboard.press("Escape")
        sizes.select_option("16")
        assert shown() == "16 pt"
        rows = [d for d in drafts(page) if d["type"] == "text_edit"]
        assert len(rows) == 4 and all(isinstance(d["in_place"], str) for d in rows)
        # A line with larger letters can still be edited letter by letter.
        page.keyboard.press("Escape")
        open_line(page, 0)
        page.keyboard.press("Escape")
        sizes.select_option("20")
        open_line(page, 0).fill("傳統防毒軟體：適合每個用戶。")
        page.keyboard.press("Enter")
        rows = [d for d in drafts(page) if d["type"] == "text_edit"]
        assert rows[0]["in_place"] and rows[0]["new_size"] == 20 and rows[0]["new_color"] == "#22c55e"
        assert "".join(d["text"] for d in drafts(page)[1:]) == "".join(BODY) and len(rows[1]["text"]) < len(BODY[0])
        app.page.wait_for_timeout(300)
        assert page.evaluate("FoldPDFEditor.commitAnnotations()")
        saved = app.server.app_state.session.materialize_temp_pdf()
        after, blocks = letters(saved), extract_page_text_blocks(saved, 0)["blocks"]
        doc = pdfium.PdfDocument(str(saved))
        image = doc[0].render(scale=2).to_pil().convert("RGB").crop((100, 160, 1000, 215))
        doc.close()
        saved.unlink()
    fonts = {ch: font for ch, font, *_ in after}
    assert all(fonts[ch] == font for ch, font, *_ in before if ch in fonts) and len(fonts) > 30
    assert blocks[0]["ink_color"] == "#22c55e" and [round(b["font_size"]) for b in blocks[:3]] == [20, 16, 16]
    # Everything in that line is green, the outline of the bold letters too.
    assert not any(max(pixel) < 90 for pixel in image.getdata())
