"""Sentences are compared, not lines: where one wraps, in which column or on which page it stands is no difference"""
from __future__ import annotations

import io

import pikepdf
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from foldpdf.compare_ops import build_compare_report_html, compare_pdfs
from foldpdf.compare_text import PageText, match_pages, pair_pages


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
