"""Changing words inside a line leaves the other letters of the line as they are."""
import base64
import ctypes
import io
import os
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Dictionary, Name
from PIL import Image, ImageChops
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from foldpdf import fonts
from foldpdf.editor_ops import apply_annotations, change_lines, extract_page_text_blocks, search_pdf_text, show_changed_lines

FONTS = Path("foldpdf/assets/fonts")
SANS, SERIF, KAI = "LineSansTC", "LineSerifTC", "LineKaiTC"


def setup_module():
    for name, file in ((SANS, "NotoSansTC"), (SERIF, "NotoSerifTC"), (KAI, "LXGWWenKaiTC")):
        pdfmetrics.registerFont(TTFont(name, str(FONTS / f"{file}-Regular.ttf")))


def edits(path, old, new, **more):
    return [dict(type="text_edit", in_place=hit["text"], text=hit["text"].replace(old, new), bg_color="#FF0000",
                 **{k: hit[k] for k in ("page_index", "nx", "ny", "nw", "nh", "baseline", "font_size", "font_id", "bold")},
                 **more) for hit in search_pdf_text(path, old, editable_lines=True)]


def picture(path, number=0):
    doc = pdfium.PdfDocument(str(path))
    try:
        return doc[number].render(scale=2).to_pil().convert("RGB")
    finally:
        doc.close()


def letters(path, number=0):
    """Every letter with its font, size and place."""
    doc = pdfium.PdfDocument(str(path))
    try:
        text = doc[number].get_textpage()
        out = []
        for i in range(text.count_chars()):
            name, flags = ctypes.create_string_buffer(200), ctypes.c_int()
            pdfium.raw.FPDFText_GetFontInfo(text, i, name, 200, flags)
            x, y = ctypes.c_double(), ctypes.c_double()
            pdfium.raw.FPDFText_GetCharOrigin(text, i, x, y)
            ch = chr(pdfium.raw.FPDFText_GetUnicode(text, i))
            if not ch.isspace():
                out.append((ch, name.value.decode().split("+")[-1], round(x.value, 1), round(y.value, 1)))
        return out
    finally:
        doc.close()


def mixed_line(path, extra=""):
    """One line in three fonts and colors on a colored card, with a neighbor and lines above and below."""
    c = Canvas(str(path), pagesize=(500, 300))
    c.setFillColor(HexColor("#FFF7E6"))
    c.rect(30, 120, 440, 80, fill=1, stroke=0)
    text = c.beginText(50, 150)
    for font, color, part in ((SERIF, "#202124", "第一次"), (KAI, "#C2410C", "使用說明"), (SANS, "#0F766E", "請先閱讀")):
        text.setFont(font, 16)
        text.setFillColor(HexColor(color))
        text.textOut(part)
    c.drawText(text)
    c.setFillColor(HexColor("#202124"))
    c.setFont(SANS, 16)
    c.drawString(50, 250, "上一行文字不變" + extra)
    c.drawString(50, 60, "下一行文字不變")
    c.save()


def test_only_the_replaced_letters_change(tmp_path):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    mixed_line(source)
    before = letters(source)
    apply_annotations(source, out, edits(source, "使用", "操作"))
    after = letters(out)
    assert "".join(a[0] for a in after).count("第一次操作說明請先閱讀") == 1
    kept = [a for a in after if a[0] not in "操作"]
    assert kept == [a for a in before if a[0] not in "使用"]
    # In the style of the letters they replace, although this font does not come with the document
    assert {a[1] for a in after if a[0] in "操作"} == {next(a[1] for a in before if a[0] == "使")}
    # The page around them is not covered with anything.
    found = ImageChops.difference(picture(source), picture(out)).getbbox()
    assert found and found[0] >= 2 * 96 and found[2] <= 2 * 134 and found[1] >= 2 * 130 and found[3] <= 2 * 156
    # What was there is gone, not covered.
    assert "使" not in "".join(a[0] for a in after)


def test_letters_behind_move_along(tmp_path):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    mixed_line(source)
    before = {a[0]: a for a in letters(source) if a[3] == 150}
    for new, step in (("不再使用", 32), ("用", -16), ("", -32)):
        apply_annotations(source, out, edits(source, "使用", new))
        after = {a[0]: a for a in letters(out) if a[3] == 150}
        for ch in "第一次":
            assert after[ch] == before[ch]
        for ch in "說明請先閱讀":
            assert after[ch][1] == before[ch][1] and abs(after[ch][2] - before[ch][2] - step) < 0.2
        line = next(b for b in extract_page_text_blocks(out, 0)["blocks"] if "第一次" in b["text"])
        assert line["text"] == f"第一次{new}說明請先閱讀"


def test_letters_of_the_document_font_are_used_again(tmp_path):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    mixed_line(source, "操作")
    edit = edits(source, "請先", "不變")
    apply_annotations(source, out, edit)
    with pikepdf.open(source) as a, pikepdf.open(out) as b:
        assert len(a.pages[0].Resources.Font) == len(b.pages[0].Resources.Font)
    assert "第一次使用說明不變閱讀" in [b["text"] for b in extract_page_text_blocks(out, 0)["blocks"]]


def test_the_result_can_be_changed_again(tmp_path):
    source = tmp_path / "in.pdf"
    mixed_line(source)
    for i, (old, new) in enumerate((("使用", "不再使用"), ("說明", "手冊"), ("不再", ""), ("第一次", "每一次"))):
        target = tmp_path / f"{i}.pdf"
        wanted = edits(source, old, new)
        assert change_lines(source, tmp_path / "x.pdf", wanted) == {0}
        apply_annotations(source, target, wanted)
        source = target
    assert "每一次使用手冊請先閱讀" in [b["text"] for b in extract_page_text_blocks(source, 0)["blocks"]]


def test_a_long_line_stays_on_the_page(tmp_path):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    c = Canvas(str(source), pagesize=(400, 200))
    c.setFont(SANS, 14)
    c.drawString(40, 150, "這一行文字從左邊寫到右邊差不多已經滿了")
    c.drawString(40, 100, "欄位甲")
    c.drawString(100, 100, "欄位乙")
    c.save()
    apply_annotations(source, out, edits(source, "差不多", "無論如何看起來都") + edits(source, "欄位甲", "很長的欄位甲"))
    blocks = extract_page_text_blocks(out, 0)["blocks"]
    line = next(b for b in blocks if "無論" in b["text"])
    assert line["text"] == "這一行文字從左邊寫到右邊無論如何看起來都已經滿了" and line["nx"] + line["nw"] < 0.97
    first = max(a[2] for a in letters(out) if a[3] == 100 and a[0] == "甲")
    second = min(a[2] for a in letters(out) if a[3] == 100 and a[0] == "欄" and a[2] >= 99)
    assert first < second and second == 100  # The next column stays where it is and is not written over.


def test_numbers_stay_at_the_right_of_their_cell(tmp_path):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    c = Canvas(str(source), pagesize=(400, 200))
    c.setFont("Helvetica", 12)
    for x in (40, 160, 280):
        c.line(x, 60, x, 160)
    c.drawRightString(276, 140, "1,200")
    c.drawRightString(276, 100, "88.50")
    c.drawString(44, 140, "Item")
    c.drawString(44, 100, "Something")
    c.save()
    apply_annotations(source, out, edits(source, "1,200", "1,234,500") + edits(source, "Something", "Something rather long for it"))
    blocks = {b["text"]: b for b in extract_page_text_blocks(out, 0)["blocks"]}
    number, text = blocks["1,234,500"], blocks["Something rather long for it"]
    assert abs((number["nx"] + number["nw"]) * 400 - 276) < 0.3 and abs(number["nw"] * 400 - 53.4) < 1
    assert text["nx"] * 400 < 45 and (text["nx"] + text["nw"]) * 400 < 160  # Squeezed instead of written over the border


def raw_page(path, content, fonts_=None, resources=None):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(300, 200))
    page = pdf.pages[0]
    page.Contents = pdf.make_stream(content)
    page.Resources = resources(pdf) if resources else Dictionary(Font=Dictionary(F1=Dictionary(
        Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=Name.WinAnsiEncoding)))
    pdf.save(path)


@pytest.mark.parametrize("content", [
    b"BT /F1 12 Tf 20 100 Td (Total cost today) Tj 0 -20 Td (Next line) Tj ET",
    b"BT /F1 12 Tf 14 TL 20 114 Td (Total cost today) ' (Next line) ' ET",
    b"BT /F1 12 Tf 14 TL 20 114 Td 2 0.5 (Total cost today) \" T* (Next line) Tj ET",
    b"BT /F1 12 Tf 1 0 0 1 20 100 Tm [(To) 40 (tal c) -30 (ost) 0 ( today)] TJ 0 -20 Td (Next line) Tj ET",
    b"q 2 0 0 2 0 0 cm BT /F1 6 Tf 90 Tz 10 50 Td (Total ) Tj (cost) Tj ( today) Tj 0 -10 Td (Next line) Tj ET Q",
    b"BT /F1 12 Tf 20 100 Td (Total ) Tj /Span <</ActualText (c)>> BDC (c) Tj EMC (ost today) Tj 0 -20 Td (Next line) Tj ET",
    b"BT /F1 1 Tf 12 0 0 12 20 100 Tm 0.02 Tc (Total cost today) Tj 0 -1.5 TD (Next line) Tj ET",
])
@pytest.mark.parametrize("new", ["price", "price of it", "pr", "費用"])
def test_every_way_of_writing_text(tmp_path, content, new):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    raw_page(source, content)
    before = letters(source)
    wanted = edits(source, "cost", new)
    assert change_lines(source, tmp_path / "x.pdf", wanted) == {0}
    apply_annotations(source, out, wanted)
    after = letters(out)
    lines = [b["text"] for b in extract_page_text_blocks(out, 0)["blocks"]]
    assert lines == [f"Total {new} today", "Next line"]
    assert [a for a in after if a[3] < 95] == [b for b in before if b[3] < 95]  # What follows stays in place.
    assert after[:5] == before[:5]
    assert {a[1] for a in after[-8 - 5:]} == {"Helvetica"}


def test_text_inside_a_shared_form(tmp_path):
    """The other page that shows the same form keeps its text."""
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"

    def resources(pdf):
        form = pdf.make_stream(b"BT /F1 12 Tf 20 100 Td (Total cost today) Tj ET", Type=Name.XObject, Subtype=Name.Form,
                               BBox=[0, 0, 300, 200], Resources=Dictionary(Font=Dictionary(F1=Dictionary(
                                   Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                   Encoding=Name.WinAnsiEncoding))))
        return Dictionary(XObject=Dictionary(X1=form))

    raw_page(source, b"q 1 0 0 1 10 0 cm /X1 Do Q", resources=resources)
    with pikepdf.open(source, allow_overwriting_input=True) as pdf:
        pdf.pages.append(pdf.pages[0])
        pdf.save(source)
    apply_annotations(source, out, edits(source, "cost", "price")[:1])
    assert [extract_page_text_blocks(out, i)["blocks"][0]["text"] for i in (0, 1)] == ["Total price today", "Total cost today"]


def test_what_cannot_be_changed_is_covered_as_before(tmp_path):
    """Text without a readable font, and the unseen text of a scan."""
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    raw_page(source, b"BT /F1 12 Tf 3 Tr 20 100 Td (Total cost today) Tj ET")
    hit = extract_page_text_blocks(source, 0)["blocks"][0]
    edit = dict(hit, type="text_edit", in_place=hit["text"], text="Total price today", page_index=0)
    assert change_lines(source, tmp_path / "x.pdf", [edit]) == set()
    apply_annotations(source, out, [edit])
    assert "Total price today" in [b["text"] for b in extract_page_text_blocks(out, 0)["blocks"]]
    assert show_changed_lines(source, tmp_path, [edit], 2) == [None]
    assert not list(tmp_path.glob("*lines*"))


def test_drawn_fonts_are_known_by_name(tmp_path):
    """Browsers write some fonts as drawings (Type 3). PDFium does not name those."""
    source = Path("docs/FoldPDF-使用手冊.pdf")
    title = next(b for b in extract_page_text_blocks(source, 0)["blocks"] if b["text"] == "第一次使用")
    assert title["bold"] and title["font_id"] == "builtin_noto_sans_tc"
    out = tmp_path / "out.pdf"
    wanted = [e for e in edits(source, "第一次使用", "第一次不使用") if e["page_index"] == 0]
    apply_annotations(source, out, wanted)
    line = next(b for b in extract_page_text_blocks(out, 0)["blocks"] if b["text"] == "第一次不使用")
    assert line["bold"] and line["ink_color"] == title["ink_color"]


def test_pictures_of_changed_lines_match_the_saved_file(tmp_path):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    mixed_line(source)
    wanted = edits(source, "使用", "不再使用")
    shown = show_changed_lines(source, tmp_path, wanted, 2)[0]
    apply_annotations(source, out, wanted)
    page = picture(out)
    box = [round(v) for v in (shown["nx"] * page.width, shown["ny"] * page.height,
                              (shown["nx"] + shown["nw"]) * page.width, (shown["ny"] + shown["nh"]) * page.height)]
    image = Image.open(io.BytesIO(base64.b64decode(shown["image"].split(",")[1])))
    assert ImageChops.difference(image, page.crop(box)).getbbox() is None
    assert len(shown["edges"]) == len(wanted[0]["text"])
    assert shown["nx"] + shown["nw"] > wanted[0]["nx"] + wanted[0]["nw"] + 30 / 500


def test_installed_fonts_are_found_by_the_names_documents_use(monkeypatch):
    entry = dict(id="sys_jhenghei", label="微軟正黑體", css_family="Microsoft JhengHei", bold=False,
                 keys={fonts._font_key(n) for n in ("微軟正黑體", "Microsoft JhengHei", "MicrosoftJhengHeiRegular")})
    bold = dict(entry, id="sys_jhenghei_bold", label="微軟正黑體 Bold", bold=True)
    monkeypatch.setattr(fonts, "_CATALOG_CACHE", [entry, bold])
    assert fonts.match_font("MicrosoftJhengHeiRegular") == ("sys_jhenghei", False)
    assert fonts.match_font("MicrosoftJhengHeiBold") == ("sys_jhenghei", False)
    assert fonts.match_font("MicrosoftJhengHeiBold", bold=True) == ("sys_jhenghei_bold", True)
    for name, best in (("PMingLiU", "builtin_noto_serif_tc"), ("DFKaiShu-SB-Estd-BF", "builtin_lxgw_wenkai_tc"),
                       ("TimesNewRomanPS-BoldMT", "builtin_noto_serif_tc"), ("ArialMT", "builtin_noto_sans_tc"),
                       ("NotoSansCJKtc-Bold", "builtin_noto_sans_tc"), ("SourceHanSerifTC-Regular", "builtin_noto_serif_tc")):
        assert fonts.match_font(name)[0] == best, name


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_replacing_shows_and_saves_the_same_line(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    source = tmp_path / "in.pdf"
    mixed_line(source)
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1200, "height": 820})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.keyboard.press("Control+h")
            loc("#find-query").fill("使用")
            loc("#find-query").press("Enter")
            expect(loc("#find-count")).to_have_text("1 / 1")
            loc("#replace-value").fill("操作")
            loc("#replace-one").click()
            line = loc(".source-edit.as-saved")
            expect(line).to_have_count(1)
            expect(line.locator(".line-preview")).to_be_hidden()
            assert line.evaluate("e => e.style.backgroundImage").startswith('url("data:image/png')
            draft = page.evaluate("() => FoldPDFEditor.annotationPayload()[0]")
            assert draft["in_place"] == "第一次使用說明請先閱讀" and draft["text"] == "第一次操作說明請先閱讀"
            with page.expect_download() as saved:
                page.keyboard.press("Control+s")
            texts = [b["text"] for b in extract_page_text_blocks(saved.value.path(), 0)["blocks"]]
            assert "第一次操作說明請先閱讀" in texts
            fonts_ = {a[1] for a in letters(saved.value.path()) if a[0] in "第說請"}
            assert len(fonts_) == 3

            # Typing into a line works the same way. (Saving has put the first edit into the document.)
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            other = loc(".overlay-text-block").first
            other.click()
            field = loc(".inline-pdf-text")
            expect(field).to_have_value("上一行文字不變")
            field.fill("上一行文字改變")
            field.press("Enter")
            expect(line).to_have_count(1)
            assert page.evaluate("() => FoldPDFEditor.annotationPayload()[0].in_place") == "上一行文字不變"

            # Another look is a matter of the whole line.
            page.keyboard.press("Control+a")
            page.click("#btn-fmt-bold")
            expect(line).to_have_count(0)
            draft = page.evaluate("() => FoldPDFEditor.annotationPayload()[0]")
            assert draft["bold"] and "in_place" not in draft
            assert not errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_the_replaced_word_is_shown_before_going_on(tmp_path):
    """The view used to jump to the next match, perhaps on another page, before the result could be seen."""
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    source = tmp_path / "in.pdf"
    c = Canvas(str(source), pagesize=(500, 700))
    for i in range(3):
        c.setFont(SERIF, 16)
        c.drawString(50, 600, f"第{i + 1}份報價單內容")
        c.showPage()
    c.save()
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(source)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1200, "height": 700})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.keyboard.press("Control+h")
            loc("#find-query").fill("報價")
            loc("#find-query").press("Enter")
            count, one = loc("#find-count"), loc("#replace-one")
            expect(count).to_have_text("1 / 3")
            loc("#find-next").click()
            expect(count).to_have_text("2 / 3")
            page.wait_for_timeout(400)
            place = lambda: loc("#reader-scroll").evaluate("e => e.scrollTop")
            top = place()
            loc("#replace-value").fill("新的估價")
            field_x = loc("#find-query").bounding_box()["x"]
            one.click()
            shown = loc(".find-hit.replace-done")
            expect(shown).to_be_in_viewport()
            expect(count).to_have_text("已取代，剩 2 筆")
            expect(one).to_have_text("下一筆")
            expect(loc("#replace-preview")).to_have_text("第 2 頁　第2份新的估價單內容")
            expect(loc(".find-hit.current")).to_have_count(0)
            expect(loc(".source-edit.as-saved")).to_have_count(1)
            page.wait_for_timeout(300)
            assert place() == top
            draft = page.evaluate("() => FoldPDFEditor.annotationPayload()[0]")
            width, sheet = shown.bounding_box()["width"], loc(".preview-canvas-wrap").first.bounding_box()["width"]
            assert abs(width / sheet * 500 - 64) < 1.5 and draft["text"] == "第2份新的估價單內容"

            # The message stays on one line, next to the arrows, in any window. It used to be squeezed into two.
            window, box = page.viewport_size, lambda selector: loc(selector).bounding_box()
            for size in (1500, 1060, 900, 700, 560):
                page.set_viewport_size({"width": size, "height": window["height"]})
                words, arrow = box("#find-count"), box("#find-prev")
                assert words["height"] < 22 and words["x"] + words["width"] <= arrow["x"], (size, words, arrow)
                assert box("#find-replace")["height"] < 32 and box("#find-query")["width"] >= 90
            page.set_viewport_size(window)
            assert box("#find-query")["x"] == field_x
            page.wait_for_timeout(400)
            top = place()

            # Undoing comes back to the same match.
            page.click("#btn-undo")
            expect(count).to_have_text("2 / 3")
            expect(one).to_have_text("取代這筆")
            expect(shown).to_have_count(0)
            assert abs(place() - top) <= 2  # Changing the window rounds the position.

            # The same button then goes on, and replaces only what has been seen.
            one.click()
            one.click()
            expect(count).to_have_text("2 / 2")
            expect(shown).to_have_count(0)
            expect(loc(".find-hit.current")).to_be_in_viewport()
            assert place() > top and page.evaluate("() => FoldPDFEditor.pending().edits") == 1
            loc("#replace-value").press("Enter")
            expect(count).to_have_text("已取代，剩 1 筆")
            loc("#find-prev").click()
            expect(count).to_have_text("1 / 1")
            one.click()
            expect(count).to_have_text("已取代 1 筆")
            expect(shown).to_be_in_viewport()
            expect(one).to_be_disabled()
            assert page.evaluate("() => FoldPDFEditor.pending().edits") == 3
            assert not errors
            browser.close()
    finally:
        server.stop()
