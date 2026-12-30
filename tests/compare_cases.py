"""Pairs of made-up documents with what truly differs between them

Used by the regression tests and by scripts/measure_compare.py, which counts what is told in vain and what is missed.
"""
from __future__ import annotations

import io
import random
import re
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional, Sequence

import reportlab
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

pdfmetrics.registerFont(UnicodeCIDFont("MSung-Light"))
VERA = str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf")
W, H = 595, 842


class Truth(NamedTuple):
    """One true difference: its kind, words it must hold, and where it is on the new page as shares of it"""
    kind: str
    says: str = ""
    page: Optional[int] = None
    at: Optional[tuple[float, float]] = None


class Case(NamedTuple):
    name: str
    build: Callable[[Path], tuple[Path, Path]]
    truth: Sequence[Truth]


def text(path: Path, pages: Sequence[Sequence[tuple]], pictures: Sequence[tuple] = ()) -> Path:
    """Pages of (x, y from the top, text, size). A picture is (page, source, x, y from the top, width, height)."""
    c = Canvas(str(path), pagesize=(W, H))
    for number, lines in enumerate(pages):
        for x, y, words, size in lines:
            c.setFont("MSung-Light", size)
            c.drawString(x, H - y, words)
        for page, source, x, y, w, h in pictures:
            if page == number:
                c.drawImage(source, x, H - y - h, w, h)
        c.showPage()
    c.save()
    return path


def wrapped(words: str, width: int, y: int = 120, x: int = 60, size: int = 12, pitch: int = 19) -> list[tuple]:
    """A paragraph that wraps after so many letters. Numbers stay in one piece, as programs keep them."""
    lines = [""]
    for piece in re.findall(r"[A-Za-z0-9$.,]+|.", words):
        if len(lines[-1]) + len(piece) > width:
            lines.append("")
        lines[-1] += piece
    return [(x, y + pitch * n, line.strip(), size) for n, line in enumerate(lines)]


def printed(lines: Sequence[str], dpi: int = 200, grow: float = 1.0, seed: int = 0) -> Image.Image:
    """A page as a scanner gives it: a picture without any words. grow: how large it was printed, about its middle."""
    im = Image.new("L", (round(W * dpi / 72), round(H * dpi / 72)), 255)
    draw, k = ImageDraw.Draw(im), dpi / 72
    font = ImageFont.truetype(VERA, round(11 * k))
    for i, line in enumerate(lines):
        draw.text((60 * k, (70 + 22 * i) * k), line, font=font, fill=20)
    draw.rectangle((50 * k, 50 * k, 545 * k, (90 + 22 * len(lines)) * k), outline=60, width=max(1, round(k)))
    if grow != 1:
        # The whole sheet as a picture. Set in smaller type, its letters would stand at other distances.
        ox, oy = im.width * (1 - grow) / 2, im.height * (1 - grow) / 2
        im = im.transform(im.size, Image.Transform.AFFINE, (1 / grow, 0, -ox / grow, 0, 1 / grow, -oy / grow), Image.Resampling.BICUBIC, fillcolor=255)
    if seed:
        # Another pass of the scanner: some grain
        noise = Image.effect_noise(im.size, 9).point(lambda v: v - 128 + 118)
        im = Image.blend(im, noise, 0.04)
    return im


def scan(path: Path, pages: Sequence[Image.Image], quality: int = 80) -> Path:
    c = Canvas(str(path), pagesize=(W, H))
    for im in pages:
        data = io.BytesIO()
        im.save(data, "JPEG", quality=quality)
        c.drawImage(ImageReader(io.BytesIO(data.getvalue())), 0, 0, W, H)
        c.showPage()
    c.save()
    return path


def shot(value: str = "same", size: tuple[int, int] = (900, 600)) -> ImageReader:
    """A screenshot with some small words in it"""
    im = Image.new("RGB", size, "white")
    draw, font = ImageDraw.Draw(im), ImageFont.truetype(VERA, 24)
    draw.rectangle((0, 0, size[0] - 1, size[1] - 1), outline="black", width=4)
    for i in range(12):
        draw.text((40, 30 + 45 * i), f"row {i} of the table has the value " + (value if i == 6 else "same"), fill="black", font=font)
    data = io.BytesIO()
    im.save(data, "PNG")
    return ImageReader(io.BytesIO(data.getvalue()))


NOTE = "本公司為提升服務品質，針對既有客戶提供年度維護方案。維護範圍包含設備檢查、軟體更新與問題排除。"
FIRST = "甲方應於驗收完成後 30 日內支付尾款 NT$ 128,000，逾期每日加計千分之一。設備由乙方負責運送與安裝，安裝當天須有甲方人員在場。保固期間自驗收日起算。"
AGAIN = "乙方完成交貨並經書面確認後，買受人須在 90 日內匯付餘額 NT$ 123,000。若有瑕疵，得先行扣留部分款項直到改善為止。運費及保險費由出賣人自行負擔。"
END = "其他未盡事宜，依相關法令辦理。雙方同意以書面方式通知對方。"
QUOTE = ["QUOTATION No. 2026-118", "", "Customer: Example Trading Co.", "Contact: Alex Chen", "", "Item                Qty      Price", "Notebook computer    4       96,000",
         "Docking station      4       18,000", "Installation         1       14,000", "", "Total: NT$ 128,000", "", "Valid for thirty days after the date above.", "Delivery within two weeks after the order.",
         "Payment by bank transfer.", "", "Please sign and return one copy."]


def letter(number: int) -> list[str]:
    pick = random.Random(number)
    words = "order delivery invoice contract meeting report storage printer network budget training service customer window market garden river bridge letter".split()
    return [f"Document {number}"] + [" ".join(pick.choice(words) for _ in range(pick.randint(3, 8))) for _ in range(pick.randint(9, 26))]


def _paragraphs(path, middle, note=NOTE, width=36):
    return text(path, [wrapped(note, width) + wrapped(middle, width, 240) + wrapped(END, width, 400)])


def _terms(path, date, share, days):
    rows = [f"本合約自 {date} 起生效，為期一年。", "雙方得於期滿前協商續約事宜。", f"提前付清者給予 {share} 的折扣。", "折扣不得與其他優惠合併使用。", f"貨款應於收到發票後 {days} 日內支付。", "逾期未付者，乙方得暫停供貨。"]
    return text(path, [[(60, 120 + 40 * i, row, 12) for i, row in enumerate(rows)]])


def _table(path, changed=""):
    lines = [(x, 100, name, 11) for x, name in ((60, "品項"), (260, "數量"), (400, "金額"))]
    for i in range(14):
        lines += [(60, 126 + 24 * i, f"第 {i + 1} 項設備", 11), (260, 126 + 24 * i, str(3 + i % 5), 11), (400, 126 + 24 * i, changed if changed and i == 8 else f"{12 + 7 * i},{500 + i}", 11)]
    return text(path, [lines])


def _marked(folder, word, mark):
    from foldpdf.pdf_engine import apply_watermark

    plain = _paragraphs(folder / f"plain-{mark}.pdf", FIRST.replace("甲方人員在場", word))
    apply_watermark(plain, folder / f"{mark}.pdf", text=mark, font_size=54)
    return folder / f"{mark}.pdf"


def _pictured(path, picture, wide=440.0):
    return text(path, [wrapped(NOTE, 36) + wrapped(END, 36, 180 + round(wide * 2 / 3) + 40)], [(0, picture, 60, 180, wide, wide * 2 / 3)])


NEW_TOTAL = [line.replace("128,000", "123,000") for line in QUOTE]
TOTAL_AT = (0.235, (70 + 22 * 10 + 6) / H)

CASES = [
    Case("完全相同", lambda d: (_paragraphs(d / "a.pdf", FIRST), _paragraphs(d / "b.pdf", FIRST)), []),
    Case("換行位置不同", lambda d: (_paragraphs(d / "a.pdf", FIRST), _paragraphs(d / "b.pdf", FIRST, width=31)), []),
    Case("整段重寫含金額", lambda d: (_paragraphs(d / "a.pdf", FIRST), _paragraphs(d / "b.pdf", AGAIN)), [Truth("replace", "123,000")]),
    Case("日期、百分比、期限", lambda d: (_terms(d / "a.pdf", "2026/01/01", "5%", "30"), _terms(d / "b.pdf", "2026/03/01", "8%", "60")),
         [Truth("replace", "2026/03/01"), Truth("replace", "8%"), Truth("replace", "60")]),
    Case("表格一個數字", lambda d: (_table(d / "a.pdf"), _table(d / "b.pdf", "68,580")), [Truth("replace", "68,580")]),
    Case("文字與浮水印", lambda d: (_marked(d, "甲方人員在場", "草稿"), _marked(d, "雙方人員在場", "定稿")), [Truth("replace", "浮水印"), Truth("replace", "雙方人員")]),
    Case("掃描檔一個數字", lambda d: (scan(d / "a.pdf", [printed(QUOTE)]), scan(d / "b.pdf", [printed(NEW_TOTAL)])), [Truth("visual", at=TOTAL_AT)]),
    Case("重新掃描，內容相同", lambda d: (scan(d / "a.pdf", [printed(QUOTE, seed=1)]), scan(d / "b.pdf", [printed(QUOTE, seed=2)], 60)), []),
    Case("重新掃描，一個數字", lambda d: (scan(d / "a.pdf", [printed(QUOTE, seed=1)]), scan(d / "b.pdf", [printed(NEW_TOTAL, seed=2)], 60)), [Truth("visual", at=TOTAL_AT)]),
    Case("掃描檔插入一頁", lambda d: (scan(d / "a.pdf", [printed(letter(n)) for n in range(1, 7)]), scan(d / "b.pdf", [printed(letter(n)) for n in (1, 2, 40, 3, 4, 5, 6)])), [Truth("insert", page=3)]),
    Case("掃描檔縮小 5%", lambda d: (scan(d / "a.pdf", [printed(QUOTE)]), scan(d / "b.pdf", [printed(QUOTE, grow=0.95)])), []),
    Case("掃描檔縮小 5%，一個數字", lambda d: (scan(d / "a.pdf", [printed(QUOTE)]), scan(d / "b.pdf", [printed(NEW_TOTAL, grow=0.95)])),
         [Truth("visual", at=(0.5 + (TOTAL_AT[0] - 0.5) * 0.95, 0.5 + (TOTAL_AT[1] - 0.5) * 0.95))]),
    Case("圖片縮放，內容相同", lambda d: (_pictured(d / "a.pdf", shot()), _pictured(d / "b.pdf", shot(), 380)), []),
    Case("圖片縮放，內容修改", lambda d: (_pictured(d / "a.pdf", shot()), _pictured(d / "b.pdf", shot("wrong"), 380)), [Truth("visual")]),
]


def judge(result: dict[str, Any], truth: Sequence[Truth]) -> tuple[list[dict], list[Truth]]:
    """What was told in vain, and what was missed"""
    told = [chg for page in result["pages"] for chg in page["changes"] if not chg.get("repeat_of")]

    def fits(chg, true):
        near = not true.at or any(b["nx"] - 0.02 <= true.at[0] <= b["nx"] + b["nw"] + 0.02 and b["ny"] - 0.02 <= true.at[1] <= b["ny"] + b["nh"] + 0.02 and b["nw"] < 0.6 and b["nh"] < 0.15
                                  for b in chg["new_boxes"])
        return chg["kind"] == true.kind and true.says in chg["new_text"] and (true.page is None or chg["page_number"] == true.page) and near

    missed = []
    for true in truth:
        chg = next((chg for chg in told if fits(chg, true)), None)
        if chg:
            told.remove(chg)
        else:
            missed.append(true)
    return told, missed
