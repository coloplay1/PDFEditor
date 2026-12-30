"""Sentences are compared, not lines: where one wraps, in which column or on which page it stands is no difference"""
from __future__ import annotations

import io

import pikepdf
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from foldpdf.compare_ops import build_compare_report_html, compare_pdfs
from foldpdf.compare_text import PageText, match_pages, pair_pages, set_running_apart


def told(old, new, **more):
    found = match_pages([(PageText(old), PageText(new))])[0].changes(**more)
    return [(chg["kind"], chg["old_text"], chg["new_text"]) for chg in found]


def block(text, wrap, x=0.1, y=0.1, high=0.014):
    """A paragraph that wraps after so many letters"""
    return [dict(text=text[i:i + wrap], nx=x, ny=y + 0.02 * n, nw=0.02 * len(text[i:i + wrap]), nh=high,
                 edges=[(x + 0.02 * k, x + 0.02 * (k + 1)) for k in range(len(text[i:i + wrap]))])
            for n, i in enumerate(range(0, len(text), wrap))]


NOTE = "右側檢查列出用到但還沒判定的項目；按下全部設為適用，會一次設定並補上理由，可以復原。"
SIDE = "左側選單的數字：紅色是逾期的項目數，淺色是還沒判定的項目數。"
STEPS = "點任一個圓點，下方會依原因分組列出這一步還沒完成的項目。按鈕會帶著篩選前往對應分頁。"


def test_a_line_that_ends_elsewhere_is_no_difference():
    for a, b in ((18, 19), (30, 12), (41, 20)):
        assert told(block(NOTE, a), block(NOTE, b)) == []
    # Two columns whose lines share a height in one version and not in the other
    old = block(STEPS, 20) + block(SIDE, 12, x=0.6)
    for y in (0.107, 0.13, 0.3):
        assert told(old, block(STEPS, 18) + block(SIDE, 14, x=0.62, y=y)) == []
    assert told(old, block(SIDE, 14) + block(STEPS, 20, y=0.2)) in ([], [("move", STEPS, STEPS)], [("move", SIDE, SIDE)])


def test_a_changed_sentence_is_shown_whole_with_only_its_new_words_framed():
    newer = NOTE.replace("補上理由", "補上預設的理由")
    change, = match_pages([(PageText(block(STEPS + NOTE, 20)), PageText(block(STEPS + newer, 23)))])[0].changes()
    # A semicolon ends a sentence for the reader of a list as well.
    assert (change["kind"], change["new_text"]) == ("replace", "按下全部設為適用，會一次設定並補上預設的理由，可以復原。")
    assert not change["old_boxes"] and sum(box["nw"] for box in change["new_boxes"]) == 0.06
    assert told(block(STEPS, 20), block(STEPS + SIDE, 20)) == [("insert", "", SIDE)]
    assert told(block(STEPS + SIDE, 20), block(STEPS, 17)) == [("delete", SIDE, "")]


def test_text_that_flows_on_to_the_next_page_stays_the_same():
    lines = [f"第{'一二三四五六七八九十'[i // 10]}章第{'一二三四五六七八九十'[i % 10]}條說明承辦單位{chr(0x5000 + 7 * i)}{chr(0x6000 + 11 * i)}的工作內容與期限。" for i in range(60)]
    new = "這是新版才加入的規定，請各單位配合辦理。"

    def pages(rows):
        return [PageText([dict(text=text, nx=0.1, ny=0.05 + 0.04 * n, nw=0.7, nh=0.014) for n, text in enumerate(rows[k:k + 20])])
                for k in range(0, len(rows), 20)]

    old, there = pages(lines), pages(lines[:5] + [new] + lines[5:])
    assert [len(old), len(there)] == [3, 4]
    rows = pair_pages(old, there)
    assert rows == [(0, 0), (1, 1), (2, 2), (None, 3)]
    matches = match_pages([(old[i] if i is not None else None, there[j]) for i, j in rows])
    assert [(chg["kind"], chg["new_text"]) for match in matches for chg in match.changes()] == [("insert", new)]
    # A page put in between or taken out leaves all others with their own.
    assert pair_pages(old, [old[0], pages([new + str(n) for n in range(9)])[0], *old[1:]]) == [(0, 0), (None, 1), (1, 2), (2, 3)]
    assert pair_pages(old, [old[0], old[2]]) == [(0, 0), (1, None), (2, 1)]


def shot(color):
    im = Image.new("RGB", (600, 400), "white")
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 0, 599, 399), outline="black", width=6)
    for i in range(12):
        draw.rectangle((20 + 40 * i, 30 + 20 * i, 150 + 30 * i, 45 + 20 * i), fill=color if i % 3 else "gray")
    data = io.BytesIO()
    im.save(data, "PNG")
    return ImageReader(io.BytesIO(data.getvalue()))


def manual(path, pages=(1, 2, 3, 4), version="1.0", tall=200, clip=0, color="navy", rule=0.0):
    c = Canvas(str(path), pagesize=(595, 842))
    for number, what in enumerate(pages, 1):
        c.setFont("Helvetica", 9)
        c.drawString(40, 815, f"Guide for version {version}")
        c.drawString(290, 20, str(number))
        c.setFont("Helvetica", 12)
        for i in range(8):
            c.drawString(50, 760 - 20 * i, f"Topic {what * 100 + i} explains matter {what * 1000 + 7 * i} in detail.")
        if what == 2:
            c.saveState()
            if clip:
                area = c.beginPath()
                area.rect(50, 580 - tall + clip, tall * 1.5, tall)
                c.clipPath(area, stroke=0)
            c.drawImage(shot(color), 50, 580 - tall, tall * 1.5, tall)
            c.restoreState()
            for n in range(4):  # A table whose rules do not keep step with its words
                c.drawString(60, 540 - tall - 30 * n, f"Row {n} of the table")
                c.line(50, 530 - tall - 30 * n - rule, 500, 530 - tall - 30 * n - rule)
        c.showPage()
    c.save()
    return path


def test_pictures_are_compared_whole_and_a_header_is_told_once(tmp_path):
    old = manual(tmp_path / "old.pdf")

    def found(**new):
        return compare_pdfs(old, manual(tmp_path / "new.pdf", **new))

    texts = lambda result: [chg["new_text"] for page in result["pages"] for chg in page["changes"] if not chg.get("repeat_of")]
    # Smaller, with everything below it higher: the same picture
    assert texts(found(tall=180)) == []
    assert texts(found(tall=180, rule=3.4)) == []
    for new, text in ((dict(clip=60), "圖片的大小或顯示範圍不同"), (dict(tall=150, color="red"), "換成不同的圖片")):
        result = found(**new)
        assert texts(result) == [text], new
        box, = result["pages"][1]["changes"][0]["new_boxes"]
        assert abs(box["nh"] * 842 - (140 if "clip" in new else 150)) < 4
    # The table went up with the picture above it, and so did what is new there.
    stamped = manual(tmp_path / "new.pdf", tall=180)
    with pikepdf.open(stamped, allow_overwriting_input=True) as pdf:
        pdf.pages[1].contents_add(b"q 1 0 0 rg 300 300 40 40 re f Q")
        pdf.save(stamped)
    change, = compare_pdfs(old, stamped)["pages"][1]["changes"]
    assert [round(842 * change[side][0]["ny"], -1) for side in ("old_boxes", "new_boxes")] == [520, 500]
    result = found(version="1.1")
    assert texts(result) == ["Guide for version 1.1"] and result["summary"]["total_changes"] == 1 and result["summary"]["pages_changed"] == 4
    assert result["pages"][0]["changes"][0]["on_pages"] == 4 and len(result["pages"][3]["changes"]) == 1
    assert build_compare_report_html(result).count("Guide for version 1.1") == 1 and "等 4 頁" in build_compare_report_html(result)


def test_a_page_in_between_is_one_difference(tmp_path):
    result = compare_pdfs(manual(tmp_path / "old.pdf"), manual(tmp_path / "new.pdf", pages=(1, 9, 2, 3, 4)))
    assert result["summary"]["total_changes"] == result["summary"]["added_pages"] == 1
    assert [page["label"] for page in result["pages"]][:3] == ["第 1 頁", "新版第 2 頁", "舊版第 2 頁、新版第 3 頁"]
    assert (result["pages"][2]["old_page_index"], result["pages"][2]["new_page_index"], result["pages"][2]["page_number"]) == (1, 2, 3)


def test_pages_that_are_not_alike_are_one_difference(tmp_path):
    def paper(name, words, turn=0):
        c = Canvas(str(tmp_path / name), pagesize=(595, 842))
        c.setPageRotation(turn)
        for i in range(14):
            c.drawString(60, 760 - 30 * i, " ".join(f"{words}{i * 7 + k}" for k in range(6)))
        c.save()
        return tmp_path / name

    old = paper("old.pdf", "word")
    for other, kind, text in ((paper("new.pdf", "other"), "replace", "整頁內容不同"), (paper("turned.pdf", "word", 90), "visual", "頁面的方向不同")):
        change, = compare_pdfs(old, other)["pages"][0]["changes"]
        assert change["kind"] == kind and change["new_text"].startswith(text) and change["new_boxes"][0]["nw"] > 0.9


def test_spaces_count_when_they_should(tmp_path):
    for path, text in (("old.pdf", "A word  apart and one more"), ("new.pdf", "A word apart and one more")):
        c = Canvas(str(tmp_path / path))
        c.drawString(60, 700, text)
        c.save()
    kinds = [len(compare_pdfs(tmp_path / "old.pdf", tmp_path / "new.pdf", ignore_whitespace=ignore, visual_diff=False)["pages"][0]["changes"])
             for ignore in (True, False)]
    assert kinds[0] == 0 and kinds[1] <= 1


def test_a_footer_that_the_text_ran_into_is_still_the_footer():
    def pages(step, high):
        found = []
        for number in range(1, 4):
            lines = [dict(text=f"第{'一二三四五六七八九十'[i]}列的說明第{number}份", nx=0.1, ny=0.5 + step * i, nw=0.3, nh=high) for i in range(10)]
            lines += [dict(text="開始前", nx=0.1, ny=0.955, nw=0.06, nh=0.012), dict(text=str(number), nx=0.88, ny=0.955, nw=0.01, nh=0.012)]
            found.append(lines)
        set_running_apart(found)
        return [PageText(lines) for lines in found]

    old, new = pages(0.03, 0.014), pages(0.05, 0.016)
    assert [match.changes() for match in match_pages(list(zip(old, new)))] == [[], [], []]


def test_numbers_that_went_along_are_the_same_and_a_changed_answer_is_not():
    rows = [dict(text=f"第{c}題的內容是什麼呢", nx=0.1, ny=0.2 + 0.05 * i, nw=0.3, nh=0.014) for i, c in enumerate("甲乙丙丁")]
    cell = lambda text, x, y: dict(text=text, nx=x, ny=y, nw=0.02, nh=0.014)
    marks = lambda scale, order: [cell(str(n), 0.5 + 0.3 * scale * x, 0.2 + 0.2 * scale * y) for n, (x, y) in enumerate(order, 1)]
    shape = [(0.9, 0.1), (0.1, 0.4), (0.7, 0.6), (0.3, 0.95)]
    # The picture became smaller, and the numbers on it are read in between other lines.
    assert told(rows + marks(1, shape), rows + marks(0.6, shape)) == []
    # The numbers of steps in their circles, a little higher beside their text in one version and a little lower in the other
    steps = lambda room, up: [line for n, line in enumerate(rows, 1) for line in (
        {**line, "ny": 0.2 + room * n}, {**line, "text": f"這是第{n}步要做的事情與說明", "ny": 0.218 + room * n}, cell(str(n), 0.07, 0.2 + room * n + up))]
    for up in (-0.004, 0.002, 0.006, 0.011):
        assert told(steps(0.045, 0.005), steps(0.055, up)) == [], up
    # Yes and no changed places: that is what the answers say.
    old = rows + [cell("是", 0.6, 0.2), cell("否", 0.6, 0.25), cell("是", 0.6, 0.3), cell("是", 0.6, 0.35)]
    new = rows + [cell("是", 0.6, 0.2), cell("是", 0.6, 0.25), cell("否", 0.6, 0.3), cell("是", 0.6, 0.35)]
    assert told(old, new) != []


def form(path, room=0, tick=1, bar=60, rule=True, tint=(0.86, 0.92, 0.94)):
    """Cards, a table and a small chart, with more or less room between them"""
    c = Canvas(str(path), pagesize=(595, 842))
    c.setFont("Helvetica", 10)
    y = 780
    for name in ("first", "second"):
        c.setFillColorRGB(*(tint if name == "second" else (0.9, 0.9, 0.9)))
        c.roundRect(50, y - 50 - room, 300, 60 + room, 6, stroke=0, fill=1)
        c.setFillColorRGB(0, 0, 0)
        c.setStrokeColorRGB(0.3, 0.5, 0.5)
        c.roundRect(370, y - 50 - room, 170, 60 + room, 6)
        c.drawString(60, y - 12 - room / 2, f"What the {name} card has to say")
        c.drawString(380, y - 12 - room / 2, f"A frame for the {name} one")
        y -= 90 + 2 * room
    for i in range(6):
        c.drawString(60, y, f"Choice number {i} of the list")
        c.rect(300, y - 1, 8, 8)
        if i == tick:
            c.rect(302, y + 1, 4, 4, fill=1)
        if rule or i != 3:
            c.line(50, y - 8 - room / 2, 540, y - 8 - room / 2)
        y -= 24 + room
    c.setFillColorRGB(0.1, 0.4, 0.6)
    for i, high in enumerate((40, bar, 25)):
        c.rect(80 + 50 * i, y - 100, 30, high, stroke=0, fill=1)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(60, y - 116, "What the bars above are about")
    c.save()
    return path


def test_frames_follow_their_text_and_what_changed_among_them_is_found(tmp_path):
    old = form(tmp_path / "old.pdf")

    def found(**new):
        return [chg for page in compare_pdfs(old, form(tmp_path / "new.pdf", **new))["pages"] for chg in page["changes"]]

    for room in (3, 6, 10):
        assert found(room=room) == [], room
        for new in (dict(tick=3), dict(bar=90), dict(rule=False), dict(tint=(0.99, 0.85, 0.8))):
            changes = found(room=room, **new)
            assert 1 <= len(changes) <= 2 and all(chg["kind"] == "visual" for chg in changes), (room, new, changes)


OTHER = "申請人應於活動開始前兩週提出計畫書。內容包含預算表與工作分配。主辦單位審查後以書面通知結果。"
AGAIN = "欲借用場地者請先完成線上預約。使用當天憑證件領取鑰匙。結束後須恢復原狀並拍照回報。"


def test_a_rewritten_paragraph_is_one_change_and_a_word_is_a_word():
    change = lambda old, new: match_pages([(PageText(old), PageText(new))])[0].changes()
    top, end = block(STEPS, 20), lambda y: block(SIDE, 20, y=y)
    # Most of it is another text: one entry with one frame, and what it consists of for those who want to know.
    entry, = change(top + block(OTHER, 20, y=0.3) + end(0.6), top + block(AGAIN, 20, y=0.3) + end(0.6))
    assert (entry["kind"], entry["block"], entry["old_text"], entry["new_text"]) == ("replace", True, OTHER.replace("。", "。 ").strip(), AGAIN.replace("。", "。 ").strip())
    assert len(entry["old_boxes"]) == len(entry["new_boxes"]) == 1 and entry["parts"] and not any(part.get("block") for part in entry["parts"])
    assert abs(entry["new_boxes"][0]["ny"] - 0.3) < 1e-4 and all(0.29 < box["ny"] < 0.42 for part in entry["parts"] for box in part["new_boxes"])
    # One word in it: the sentence with that word
    entry, = change(top + block(OTHER, 20, y=0.3), top + block(OTHER.replace("兩週", "三週"), 20, y=0.3))
    assert not entry.get("block") and entry["new_text"] == "申請人應於活動開始前三週提出計畫書。"
    # Paragraphs one below the other that are all new are one addition, as far as nothing that stayed is in between.
    new = block(OTHER, 20, y=0.3) + block(AGAIN, 20, y=0.38)
    entry, = change(top + end(0.6), top + new + end(0.6))
    assert (entry["kind"], entry["block"], len(entry["new_boxes"]), len(entry["parts"])) == ("insert", True, 1, 2)
    assert len(change(top + end(0.4), top + block(OTHER, 20, y=0.3) + end(0.4) + block(AGAIN, 20, y=0.5))) == 2


def test_every_changed_cell_of_a_table_is_told():
    def table(prices):
        cell = lambda text, x, y: dict(text=text, nx=x, ny=y, nw=0.012 * len(text), nh=0.014)
        return [part for i, price in enumerate(prices) for part in (cell(f"品項{'甲乙丙丁戊己'[i]}的名稱", 0.1, 0.2 + 0.03 * i), cell(price, 0.6, 0.2 + 0.03 * i))]

    old, new = ["1,200", "350", "4,800", "90", "760", "15"], ["1,300", "360", "4,900", "95", "780", "18"]
    assert told(table(old), table(new)) == [("replace", a, b) for a, b in zip(old, new)]


def test_a_watermark_is_one_difference_and_the_text_is_compared_without_it(tmp_path):
    from foldpdf.pdf_engine import apply_watermark

    picture = tmp_path / "seal.png"
    seal = Image.new("RGBA", (400, 160), (0, 0, 0, 0))
    ImageDraw.Draw(seal).ellipse((6, 6, 394, 154), outline=(200, 30, 30, 255), width=16)
    seal.save(picture)

    def paper(name, word="matter"):
        c = Canvas(str(tmp_path / name), pagesize=(595, 842))
        for page in range(3):
            for i in range(26):
                c.drawString(50, 780 - 26 * i, f"Topic {page * 100 + i} explains {word if (page, i) == (1, 12) else 'matter'} {i * 37} at length, in detail and with care.")
            c.showPage()
        c.save()
        return tmp_path / name

    def told(old, new):
        result = compare_pdfs(old, new)
        return [(chg["kind"], chg.get("on_pages"), chg["old_text"], chg["new_text"]) for page in result["pages"] for chg in page["changes"] if not chg.get("repeat_of")], result

    old, changed = paper("old.pdf"), paper("changed.pdf", "nothing")
    marked, other = tmp_path / "marked.pdf", tmp_path / "other.pdf"
    for look, says in ((dict(text="CONFIDENTIAL COPY", font_size=48), "浮水印：CONFIDENTIAL COPY"), (dict(text="INTERNAL", font_size=60, angle=0, opacity=0.15), "浮水印：INTERNAL"),
                       (dict(text="INTERNAL", font_size=16, tiled=True), "浮水印：INTERNAL"), (dict(image_path=picture, image_scale=0.6), "浮水印：（圖片）")):
        apply_watermark(changed, marked, **look)
        found, result = told(old, marked)
        # The word that changed lies under it, and is found all the same.
        assert found[0] == ("insert", 3, "", says) and len(found) == 2 and found[1][0] == "replace" and "nothing" in found[1][3], (look, found)
        assert len(result["pages"][2]["changes"][0]["new_boxes"]) == 1 and result["summary"]["total_changes"] == 2
        assert [chg[:2] for chg in told(marked, changed)[0]] == [("delete", 3)]
        # Moved or turned, it says the same.
        apply_watermark(changed, other, **{**look, "pos_y": 0.4})
        assert told(marked, other)[0] == [], look
    apply_watermark(changed, other, text="APPROVED", font_size=48)
    apply_watermark(changed, marked, text="DRAFT", font_size=48)
    assert told(marked, other)[0] == [("replace", 3, "浮水印：DRAFT", "浮水印：APPROVED")]


def test_a_watermark_in_a_form_and_slanted_labels(tmp_path):
    def paper(name, mark=False, label="Quarter"):
        c = Canvas(str(tmp_path / name), pagesize=(595, 842))
        if mark:
            c.beginForm("mark")
            c.saveState()
            c.translate(300, 420)
            c.rotate(50)
            c.setFillAlpha(0.2)
            c.setFont("Helvetica", 70)
            c.drawCentredString(0, 0, "DO NOT COPY")
            c.restoreState()
            c.endForm()
        for i in range(12):
            c.drawString(50, 760 - 26 * i, f"Matter {i} is explained here in detail and with some care.")
        for i in range(4):
            c.saveState()
            c.translate(80 + 60 * i, 200)
            c.rotate(45)
            c.drawString(0, 0, f"{label if i == 2 else 'Quarter'} {i + 1}")
            c.restoreState()
        if mark:
            c.doForm("mark")
        c.save()
        return tmp_path / name

    plain = paper("plain.pdf")
    texts = lambda new: [(chg["old_text"], chg["new_text"]) for chg in compare_pdfs(plain, new)["pages"][0]["changes"]]
    assert texts(paper("marked.pdf", mark=True)) == [("", "浮水印：DO NOT COPY")]
    # Labels at an angle beside a chart are text, each in one piece.
    assert texts(paper("label.pdf", label="Season")) == [("Quarter 3", "Season 3")]
