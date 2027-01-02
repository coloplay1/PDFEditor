"""Scanned letters as they are common in Taiwan, turned into Word: sizes, bold, paragraphs that are set in, one page."""
from pathlib import Path

import docx
import pytest
from PIL import Image, ImageDraw, ImageFont

from foldpdf.editor_ops import ocr_pdf_to_searchable
from foldpdf.word_export import _ems, _even_sizes, _paragraphs, _room, export_docx

FONT = str(Path(__file__).parent.parent / "foldpdf" / "assets" / "fonts" / "NotoSansTC-Regular.ttf")
SCALE = 200 / 72  # Pixels for a point
LONG = "清查範圍包含筆記型電腦、投影機、無線滑鼠及各式轉接線材，請逐項核對財產編號與保管人員，如有遺失或損壞，應於備註欄敘明原因。"
ITEMS = [("主旨：", 3), ("一、", 2), ("二、", 2), ("三、", 2)]
HEAD = ["發文日期：中華民國116年1月2日", "發文字號：資測字第1160000001號", "速別：普通件", "附件：如說明三"]
COPIES = ["正本：教育訓練中心、行政管理中心、資料處理中心、設備採購中心、第一服務中心、第二服務中心", "副本：本處設備管理組"]


def letter(path, turn=0, items=ITEMS, pitch=23.0):
    """Body of 16 points whose next lines are set in, small print of 10 and 11, a title of 24 and a signature of 72"""
    image = Image.new("RGB", (1654, 2339), "white")
    draw, y = ImageDraw.Draw(image), 130.0

    def put(x, y, text, size):
        draw.text((round(x * SCALE), round(y * SCALE)), text, font=ImageFont.truetype(FONT, round(size * SCALE)), fill="black")
    put(190, 50, "資訊服務處　函", 24)
    put(62, y - 30, "受文者：教育訓練中心", 16)
    for line in HEAD:
        put(62, y, line, 11)
        y += 15
    y += 12
    for label, inner in items:
        text, first = label + LONG, 29
        rows = [text[:first], *(text[i:i + first - inner] for i in range(first, len(text), first - inner))]
        for n, row in enumerate(rows):
            put(62 + (16 * inner if n else 0), y, row, 16)
            y += pitch
    for line in COPIES:
        put(62, y + 6, line, 10)
        y += 14
    put(70, max(y + 10, 640), "處長　測試人", 72)
    image.rotate(-turn, expand=True).save(path, resolution=200)
    return path


def convert(path, out):
    export_docx(path, out, [0], mode="editable", ocr=True, annotations=[], progress=type("P", (), {"update": lambda self, n: None})())
    return docx.Document(out)


def look(paragraph):
    return {(run.font.size.pt, bool(run.bold)) for run in paragraph.runs if run.text.strip() and run.font.size}


def filled(made):
    """How much of the height of the page is taken, by the sizes and distances that Word is told"""
    page = made.sections[0]
    wide, high = page.page_width.pt - 2 * page.left_margin.pt, page.page_height.pt - 2 * page.top_margin.pt
    used = 0
    for paragraph in made.paragraphs:
        shape = paragraph.paragraph_format
        size = max((size for size, _ in look(paragraph)), default=10)
        rows = -(-_ems(paragraph.text) * size // (wide - (shape.left_indent or docx.shared.Pt(0)).pt))
        used += (shape.space_before or docx.shared.Pt(0)).pt + max(1, rows) * shape.line_spacing.pt
    return used / high


@pytest.mark.parametrize("turn", [0, 90, 180, 270, "recognized"])
def test_a_scanned_letter(tmp_path, turn):
    path = letter(tmp_path / "a.pdf", 0 if turn == "recognized" else turn)
    if turn == "recognized":  # The text lies unseen below the picture.
        ocr_pdf_to_searchable(path, path := tmp_path / "b.pdf")
    made = convert(path, tmp_path / "a.docx")
    said = {p.text: p for p in made.paragraphs if p.text.strip()}
    body = [label + LONG for label, _ in ITEMS]
    assert [text for text in said if text in body] == body, list(said)
    assert all(text in said for text in (*HEAD, *COPIES)), list(said)
    # One size for the body and none of it bold, whatever letters a line has. The title stands out.
    [(size, bold)] = {style for text in (*body, "受文者：教育訓練中心") for style in look(said[text])}
    assert not bold and 12 <= size <= 16
    assert all(0.55 * size < small < 0.8 * size and not b for text in (*HEAD, *COPIES) for small, b in look(said[text]))
    title = next(p for text, p in said.items() if text.startswith("資訊服務處"))
    assert all(1.3 * size < large < 1.8 * size and b for large, b in look(title))
    signature = next(p for text, p in said.items() if text.startswith("處長"))
    assert all(3 * size < large <= 72 and not b for large, b in look(signature))
    # The next lines of an item start below its text and not below its label.
    for text, (_, inner) in zip(body, ITEMS):
        shape = said[text].paragraph_format
        assert shape.first_line_indent.pt == pytest.approx(-inner * size, abs=0.6 * size)
        assert shape.left_indent.pt + shape.first_line_indent.pt < 1.5 * size
    assert filled(made) < 1


def _styles_of_the_body(tmp_path):
    made = convert(letter(tmp_path / "a.pdf"), tmp_path / "a.docx")
    body = [p for p in made.paragraphs if p.text in {label + LONG for label, _ in ITEMS}]
    assert len(body) == len(ITEMS)
    title = next(p for p in made.paragraphs if p.text.startswith("資訊服務處"))
    assert all(bold for _, bold in look(title))
    return {style for p in body for style in look(p)}


def test_a_long_list_of_copies_does_not_make_the_letter_bold(tmp_path, monkeypatch):
    """Found by GPT on 35bf17b: most of the page was small print then, which was taken for the body."""
    short = _styles_of_the_body(tmp_path)
    groups = ["研發中心", "資訊中心", "服務中心", "管理中心", "訓練中心"]
    copies = [("　　　" if n else "正本：") + "、".join(f"第{number}區{group}" for group in groups) for n, number in enumerate("一二三四五六七八")]
    monkeypatch.setitem(globals(), "COPIES", [*copies, "副本：設備管理組"])
    assert _styles_of_the_body(tmp_path) == short and not any(bold for _, bold in short)


def test_what_a_good_part_of_a_page_is_set_in_is_not_bold():
    def line(n, text, size):
        return dict(nx=0.1, ny=0.03 * n, nh=0.02, nw=(_ems(text) * size + 0.35 * size) / 595, font_size=size, text=text)
    small = [line(n, "第一區研發中心、第二區資訊中心、第三區服務中心、第四區管理中心", 10) for n in range(10, 24)]
    blocks = [line(0, "設備清查通知單", 24), *(line(n, LONG[:30], 16) for n in range(1, 7)), *small]
    _even_sizes(blocks, 595)
    assert [b["bold"] for b in blocks[:7]] == [True] + [False] * 6 and not any(b["bold"] for b in blocks[7:])
    # With a clear subject it does not matter how much small print there is.
    blocks = [line(0, "設備清查通知單", 24), line(1, "主旨：" + LONG[:27], 16), line(2, LONG[27:50], 16), line(9, "正本：第一區研發中心", 10), *small]
    _even_sizes(blocks, 595)
    assert [b["bold"] for b in blocks[:4]] == [True, False, False, False]


def test_text_below_a_picture_keeps_the_sizes_it_was_set_in(tmp_path):
    """A page that was turned into black and white has its own text below the picture. That was never recognized."""
    from reportlab.pdfgen.canvas import Canvas

    drawn = Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    for n, (text, size) in enumerate((("Agreement of both parties", 18), ("Delivery within thirty days", 14), ("summer seasons are warm", 14))):
        words = drawn.beginText(60, 760 - 40 * n)
        words.setTextRenderMode(3)
        words.setFont("Helvetica", size)
        words.textOut(text)
        drawn.drawText(words)
    drawn.save()
    made = convert(tmp_path / "a.pdf", tmp_path / "a.docx")
    sizes = [max(size for size, _ in look(p)) for p in made.paragraphs if p.text.strip()]
    assert sizes == [pytest.approx(size * 0.9, abs=0.6) for size in (18, 14, 14)]


@pytest.mark.parametrize("turn", [0, 270])
def test_a_letter_that_fills_its_page_stays_one_page(tmp_path, turn):
    """It went to a second page: fonts ask for more room than the lines had, and the signature came last."""
    items = [*ITEMS, ("四、", 2), ("五、", 2), ("六、", 2)]
    made = convert(letter(tmp_path / "a.pdf", turn, items, pitch=20.5), tmp_path / "a.docx")
    body = [label + LONG for label, _ in items]
    assert [p.text for p in made.paragraphs if p.text in body] == body
    sizes = {size for p in made.paragraphs if p.text in body for size, _ in look(p)}
    assert len(sizes) == 1 and min(sizes) >= 12  # Nothing was made smaller to fit.
    assert 0.5 < filled(made) < 1


def test_only_the_space_between_parts_gives_way_when_a_page_is_too_full():
    def part(top, size):
        return top, "text", [[dict(nx=0.1, ny=top, nw=0.5, nh=0.02, font_size=size, text="text")]]
    assert _room([part(0.1, 16), part(0.5, 16)], 780, 1) == 1
    full = [part(0.1, 16), part(0.3, 16), part(0.91, 72)]
    share = _room(full, 780, 1)
    assert 0.9 < share < 1
    assert 0.05 * 780 + share * (0.05 * 780 + 0.2 * 780 - 19.2 + 0.61 * 780 - 19.2) + 2 * 19.2 + 86.4 == pytest.approx(0.97 * 780, abs=1)
    assert _room([part(0.05, 72)] * 12, 780, 1) >= 0


@pytest.mark.parametrize("turn", [90, 270])
def test_single_figures_of_a_table_on_its_side_are_found(tmp_path, turn):
    image = Image.new("RGB", (1654, 2339), "white")
    draw, font, top = ImageDraw.Draw(image), ImageFont.truetype(FONT, 33), 882
    draw.text((827, 230), "設備借用申請單", font=ImageFont.truetype(FONT, 67), fill="black", anchor="mm")
    for y, text in ((380, "申請單位：資訊服務處　申請日期：2027 年 1 月 2 日"), (475, "一、借用筆記型電腦兩部，供教育訓練使用，期間自一月四日起至一月八日止，共計五"),
                    (537, "日，歸還時須附原廠變壓器與滑鼠，並確認外觀沒有損壞。"), (632, "二、設備如有故障或遺失，請立即通知管理人員，並於三日內填寫說明。"),
                    (727, "三、逾期未歸還者，暫停借用資格三個月。"), (1362, "承辦人：　　　　　　　　主管核章：")):
        draw.text((170, y), text, font=font, fill="black")
    columns = [170, 700, 1000, 1480]
    rows = [("項目", "數量", "備註"), ("筆記型電腦", "2", "含變壓器"), ("無線滑鼠", "2", "附電池"), ("投影機", "1", "會議室自取")]
    for n in range(5):
        draw.line((170, top + 90 * n, 1480, top + 90 * n), fill="black", width=3)
    for x in columns:
        draw.line((x, top, x, top + 360), fill="black", width=3)
    for n, row in enumerate(rows):
        for x, text in zip(columns, row):
            draw.text((x + 25, top + 45 + 90 * n), text, font=font, fill="black", anchor="lm")
    image.rotate(-turn, expand=True).save(tmp_path / "a.pdf", resolution=200)
    [table] = convert(tmp_path / "a.pdf", tmp_path / "a.docx").tables
    assert [tuple(cell.text for cell in row.cells) for row in table.rows] == rows


def test_lines_of_one_size_get_one_size():
    """The same 16 points, as tall and as wide as the lines were found"""
    found = [("Delivery within thirty days", 1.17, 0.30), ("summer seasons are warm", 0.77, 0.27), ("Contract number TEST-2027-001", 0.95, 0.37)]
    blocks = [dict(nx=0.1, ny=0.1 * n, nh=0.02, nw=(_ems(text) * 16 + 5) / 595, font_size=16 * tall, text=text) for n, (text, tall, _) in enumerate(found)]
    blocks.append(dict(nx=0.1, ny=0.5, nh=0.04, nw=(_ems("Agreement") * 26 + 8) / 595, font_size=28, text="Agreement"))
    _even_sizes(blocks, 595)
    assert len({b["font_size"] for b in blocks[:3]}) == 1 and blocks[0]["font_size"] == pytest.approx(16, rel=0.08)
    assert [b["bold"] for b in blocks] == [False, False, False, True]


def _rows(*lines, size=0.027):
    return [[dict(nx=x, ny=0.1 + 0.03 * n, nw=_ems(text) * size, nh=0.024, font_size=16, text=text)] for n, (x, text) in enumerate(lines)]


@pytest.mark.parametrize("lines,groups", [
    # A sentence that ends at the edge of the text, in the middle of an item
    ([(0.1, "一、請各單位於期限內完成筆記型電腦及周邊設備之清查作業。"), (0.154, "逾期者將列入年度考核參考，請配合辦理並回覆結果，特此"), (0.154, "通知。")], [3]),
    # Items below items, and an item right after a full line
    ([(0.1, "一、請各單位於期限內完成筆記型電腦及周邊設備之清查作業"), (0.154, "（一）筆記型電腦"), (0.1, "二、投影機")], [1, 1, 1]),
    # The first line of a paragraph is set in
    ([(0.154, "為推動辦公環境設備更新，請各單位於期限內完成設備清查並"), (0.1, "將結果送交本處彙整。")], [2]),
    # Short lines one below the other are no paragraph.
    ([(0.1, "受文者：教育訓練中心"), (0.154, "資料處理中心")], [1, 1]),
    ([(0.1, "正本：教育訓練中心、行政管理中心、資料處理中心、設備採購中"), (0.1, "副本：本處設備管理組")], [1, 1]),
])
def test_which_lines_make_a_paragraph(lines, groups):
    assert [len(group) for group in _paragraphs(_rows(*lines), 0.82)] == groups
