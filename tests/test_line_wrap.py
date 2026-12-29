"""A changed line that gets too long goes on in the next one."""
import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from foldpdf.editor_ops import extract_page_text_blocks
from foldpdf.line_wrap import pieces, split_text, wrap_line
from tests.test_speech import App, browser_test

BODY = ["本辦法所稱申報文件係指依規定應於期限內送達之各項表單", "及其附件並以電子檔案形式保存於指定位置供後續查核使用", "相關人員應依照程序辦理。"]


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


def edit(path, old, text):
    block = next(b for b in extract_page_text_blocks(path, 0)["blocks"] if b["text"] == old)
    return dict(type="text_edit", in_place=old, text=text, page_index=0,
                **{k: block[k] for k in ("nx", "ny", "nw", "nh", "baseline")})


def paragraph(path):
    return write(path, [(60, 100 + 24 * i, 14, row) for i, row in enumerate(BODY)] + [(60, 220, 14, "下一段從這裡開始而且和上面沒有關係")])


def test_where_a_line_may_be_broken():
    assert pieces("他說（好）。OK then") == ["他", "說", "（好）。", "OK ", "then"]
    assert split_text("甲乙丙，丁", 3, len) == ("甲乙", "丙，丁")
    assert split_text("one two three", 8, len) == ("one two", "three")


def test_words_move_on_to_the_end_of_the_paragraph(tmp_path):
    path = paragraph(tmp_path / "a.pdf")
    assert wrap_line(path, 0, edit(path, BODY[0], BODY[0].replace("各項", "所有"))) is None
    new = BODY[0].replace("各項表單", "各項表單與說明文字")
    found = wrap_line(path, 0, edit(path, BODY[0], new))
    assert "box" not in found and "full" not in found
    texts = [line["text"] for line in found["lines"]]
    assert len(texts) == 3 and "".join(texts) == new + BODY[1] + BODY[2]
    assert all(len(text) <= len(BODY[0]) + 1 for text in texts)
    # Lines that were changed before are taken as they are now.
    other = edit(path, BODY[1], BODY[1].replace("指定", "約定"))
    texts = [line["text"] for line in wrap_line(path, 0, edit(path, BODY[0], new), [other])["lines"]]
    assert "約定位置" in "".join(texts)


def test_a_line_of_its_own_only_where_the_page_is_empty(tmp_path):
    title = "範例文件管理措施及紀錄申報辦法修正說明"
    path = write(tmp_path / "a.pdf", [(60, 100, 20, title), (60, 200, 14, BODY[0]), (60, 224, 14, BODY[1])])
    found = wrap_line(path, 0, edit(path, title, title + "以及其他補充資料一覽表"))
    assert found["lines"][0]["text"] + found["box"]["text"] == title + "以及其他補充資料一覽表"
    assert found["box"]["ny"] * 700 > 100 and (found["box"]["ny"] + found["box"]["nh"]) * 700 < 190
    # Another paragraph right below, or the border of a table
    path = write(tmp_path / "b.pdf", [(60, 100, 20, title), (60, 124, 14, BODY[0]), (60, 148, 14, BODY[1])])
    assert wrap_line(path, 0, edit(path, title, title + "以及其他補充資料一覽表"))["full"]
    path = write(tmp_path / "c.pdf", [(64, 100, 14, "欄位名稱"), (184, 100, 14, "內容")], lines=[(60, 82, 120, 26), (180, 82, 120, 26), (60, 108, 120, 26)])
    assert wrap_line(path, 0, edit(path, "欄位名稱", "欄位名稱改成比較長的說明"))["full"]
    # A higher cell has room for a second line, which stays inside.
    path = write(tmp_path / "d.pdf", [(64, 100, 14, "欄位名稱"), (184, 100, 14, "內容")], lines=[(60, 82, 120, 60), (180, 82, 120, 60)])
    box = wrap_line(path, 0, edit(path, "欄位名稱", "欄位名稱改成比較長的說明"))["box"]
    assert box["nx"] * 500 >= 59 and (box["nx"] + box["nw"]) * 500 < 184


def test_the_second_line_of_an_item_starts_below_its_words(tmp_path):
    first = "一、申請人應備妥各項表單並於期限內送達指定之單位辦理"
    path = write(tmp_path / "a.pdf", [(60, 100, 14, first), (60, 160, 14, "二、逾期者不予受理")])
    found = wrap_line(path, 0, edit(path, first, first + "後續審查與通知作業事宜"))
    assert abs(found["box"]["nx"] * 500 + 4 - 60 - 28) < 1


def test_the_rest_of_a_drawn_line_has_the_font_of_the_line(monkeypatch):
    """Web pages often draw their letters (Type 3). PDFium does not name such fonts."""
    from foldpdf import fonts

    monkeypatch.setattr(fonts, "default_font", lambda: ("builtin_huninn", False))
    path = "docs/FoldPDF-使用手冊.pdf"
    title = next(b for b in extract_page_text_blocks(path, 0)["blocks"] if b["text"] == "第一次使用")
    long = dict(type="text_edit", in_place=title["text"], text=title["text"] + "說明" * 60, page_index=0,
                **{k: title[k] for k in ("nx", "ny", "nw", "nh", "baseline")})
    # Wherever it stands: with room for another line
    monkeypatch.setattr("foldpdf.line_wrap._empty_below", lambda *_: True)
    box = wrap_line(path, 0, long)["box"]
    assert (box["font_id"], box["bold"], box["color"]) == (title["font_id"], True, title["ink_color"])


@browser_test
def test_going_on_in_the_next_line_is_offered(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    title = "範例文件管理措施及紀錄申報辦法修正說明"
    path = write(tmp_path / "a.pdf", [(60, 60, 20, title)] + [(60, 140 + 24 * i, 14, row) for i, row in enumerate(BODY)])
    with sync_playwright() as pw, App(pw, path) as app:
        page = app.page
        page.click('#edit-rail [data-canvas-tool="text_edit"]')

        def change(old, new):
            page.locator(".overlay-text-block").nth([title, *BODY].index(old)).click()
            field = page.locator(".inline-pdf-text")
            expect(field).to_have_value(old)
            field.fill(new)
            field.press("Enter")

        texts = lambda: [d["text"] for d in page.evaluate("FoldPDFEditor.annotationPayload()")]
        new = BODY[0].replace("各項表單", "各項表單與說明文字")
        offer = page.locator(".wrap-offer")
        change(BODY[0], new)
        # Only this line has changed, until one asks for more.
        expect(offer).to_contain_text("後面的 2 行")
        assert texts() == [new]
        offer.get_by_role("button", name="維持一行").click()
        expect(offer).to_have_count(0)
        assert texts() == [new]
        page.keyboard.press("Control+z")
        change(BODY[0], new)
        offer.get_by_role("button", name="換到下一行").click()
        expect(offer).to_have_count(0)
        assert "".join(texts()) == new + BODY[1] + BODY[2]
        page.wait_for_function("document.querySelectorAll('.source-edit.as-saved').length === 3")
        for box in page.locator(".source-edit.as-saved").all():
            shown = box.bounding_box()
            sheet = page.locator(".preview-canvas-wrap").first.bounding_box()
            assert shown["x"] + shown["width"] < sheet["x"] + sheet["width"] * 0.9
        # One step to undo
        page.keyboard.press("Control+z")
        assert texts() == [new]
        page.keyboard.press("Control+y")
        assert len(texts()) == 3

        # The rest of the title stands in a line of its own.
        longer = title + "以及其他補充資料一覽表"
        change(title, longer)
        expect(offer).to_contain_text("在下方多出一行")
        offer.get_by_role("button", name="換到下一行").click()
        assert page.evaluate("FoldPDFEditor.commitAnnotations()")
        result = app.server.app_state.session.materialize_temp_pdf()
        rows = [b for b in extract_page_text_blocks(result, 0)["blocks"] if b["text"].strip()]
        result.unlink()
    assert rows[0]["text"] + rows[1]["text"] == longer and rows[1]["ny"] > rows[0]["ny"]
    assert abs(rows[0]["nx"] - rows[1]["nx"]) < 0.004 and abs(rows[0]["font_size"] - rows[1]["font_size"]) < 0.2
    assert all(b["nx"] + b["nw"] < 0.9 for b in rows)
    assert "".join(b["text"] for b in rows[2:]) == new + BODY[1] + BODY[2]
