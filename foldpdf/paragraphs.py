"""Which lines of a page belong together, and how much room there is for more.

A PDF knows nothing about paragraphs. Lines of the same one are told by their size, look, distance and left end. What
is found here is used on the screen, where a paragraph is edited as a whole and its words are spread over its lines
again (see foldpdf/web/paragraph.js).
"""
from __future__ import annotations

import logging
import re
import statistics
import unicodedata
from typing import Any, Optional, Sequence

import numpy as np
import pypdfium2 as pdfium

from .editor_ops import _PDFIUM_LOCK, _gray_page, _line_align, _line_limits

# Marks that never stand alone at the usual width of a letter
NARROW = set("，。、；：？！（）「」『』【】《》〈〉〔〕［］｛｝・…‥—")
ENDS = set("。！？：；!?:;")
ITEM = re.compile(r"^\s*(?:[（(]?[一二三四五六七八九十百]{1,4}[)）、.．]|第[一二三四五六七八九十百零\d]{1,4}[條章節項款]|[（(]?\d{1,3}[)）、.．](?!\d)"
                  r"|\d{1,3}(?:\.\d{1,3})+(?=[\s\u2e80-\uffff])|[（(][a-zA-Z][)）]|[•●○■□◆◇▪※*\-–]\s|[壹貳參肆伍陸柒捌玖拾]{1,3}[、.．])\s*")


def _base(line: dict[str, Any]) -> float:
    return line["ny"] + line["baseline"]


def _right(line: dict[str, Any]) -> float:
    return line["nx"] + line["nw"]


def _symbols(line: dict[str, Any]) -> bool:
    """Icons and the like, which often come from another font and stand between the words as lines of their own"""
    return not any(ch.isalnum() or unicodedata.category(ch)[0] == "P" for ch in line["text"])


def _reach(line: dict[str, Any], lines: Sequence[dict[str, Any]], em: float) -> tuple[float, float, bool]:
    """Both ends of the row a line is part of, and whether other words stand before it: a bold word, then an icon,
    then the text. Icons count on both sides. Words behind the line do not, since its text would go on behind them."""
    row = [o for o in lines if o is not line and min(o["ny"] + o["nh"], line["ny"] + line["nh"]) - max(o["ny"], line["ny"])
           > 0.5 * min(o["nh"], line["nh"])]
    start, end, words = line["nx"], _right(line), False
    for o in sorted(row, key=lambda o: -_right(o)):
        if o["nx"] < start and start - _right(o) < 2.5 * em:
            start, words = o["nx"], words or not _symbols(o)
    for o in sorted(row, key=lambda o: o["nx"]):
        if _symbols(o) and _right(o) > end and o["nx"] - end < 2.5 * em:
            end = _right(o)
    return start, end, words


def _follows(line: dict[str, Any], below: dict[str, Any], pitch: Optional[float], page: tuple[float, float], first: bool,
             centered: bool, right: float, lines: Sequence[dict[str, Any]]) -> bool:
    width, height = page
    size = line["font_size"]
    em = size / width
    start, end, _ = _reach(line, lines, em)
    line, whole = {**line, "nx": start, "nw": end - start}, line
    start, end, words = _reach(below, lines, em)
    if words:
        return False
    below = {**below, "nx": start, "nw": end - start}
    step = (_base(below) - _base(line)) * height
    if abs(below["font_size"] - size) > 0.06 * size or not 0.9 * size < step < 2.6 * size or ITEM.match(below["text"]):
        return False
    if pitch is None and first and below["nw"] > line["nw"] + 1.7 * em and below["nx"] > line["nx"] - 0.6 * em:
        return False  # The first word of a longer line would have fit above.
    if line["text"][0] == below["text"][0] and unicodedata.category(line["text"][0])[0] in "SC":  # The same mark before each
        return False
    if any(line.get(key) != below.get(key) for key in ("bold", "font_id", "ink_color")):
        return False
    if pitch and abs(step - pitch) > 0.15 * pitch:
        return False
    # A line that stops early ends its paragraph. Beside a picture or on a page with little text the edge of the text is not
    # known, so a long line that does not end a sentence goes on as well.
    word = re.match(r"[!-~]+", below["text"])  # A long word leaves more room behind when it goes to the next line.
    if _right(line) < right - (0.7 + max(1.0, 0.55 * len(word[0]) if word else 1.0)) * em:
        near = abs(_right(below) - _right(line)) < 1.7 * em or _right(line) >= right - 0.16 * (right - line["nx"])
        if line["text"][-1] in ENDS or line["nw"] < (14 if near else 18) * em:
            return False
    # Lines of a list or a table can be equally long by chance.
    if line["nw"] < (22 if line["text"][-1] in ENDS else 10) * em:
        return False
    if centered:
        return abs(below["nx"] + below["nw"] / 2 - line["nx"] - line["nw"] / 2) < 0.5 * em
    shift = (below["nx"] - line["nx"]) / em
    marked = first and whole["nx"] == line["nx"] and ITEM.match(line["text"])
    return abs(shift) < 0.6 or (first and -4.6 < shift < 0) or bool(marked and 0 < shift < 5)


def _parted(sheet: np.ndarray, line: dict[str, Any], below: dict[str, Any], lines: Sequence[dict[str, Any]], em: float) -> bool:
    """Whether two lines are rows of a table, with a rule between them, or items of a list, each with its own mark"""
    height, width = sheet.shape
    x0, x1 = round(min(line["nx"], below["nx"]) * width), round(max(_right(line), _right(below)) * width)
    band = sheet[round((_base(line) + 0.05 * line["nh"]) * height):round((_base(below) - 0.5 * below["nh"]) * height), max(0, x0):x1]
    if band.size:
        paper = np.median(band)
        if ((np.abs(band - paper) > 8).mean(axis=1) > 0.9).any():
            return True

    def marked(o):
        start, _, words = _reach(o, lines, em)
        if start < o["nx"]:
            return not words
        room = sheet[round(o["ny"] * height):round((o["ny"] + o["nh"]) * height),
                     max(0, round((o["nx"] - 2.2 * em) * width)):max(0, round((o["nx"] - 0.25 * em) * width))]
        return bool(room.size) and int(room.max()) - int(room.min()) > 50

    return marked(line) and marked(below)


def _empty_rows(sheet: np.ndarray, x0: float, x1: float, top: float) -> float:
    """How far down the page stays empty below a place, as a share of the page"""
    height, width = sheet.shape
    start = round(top * height)
    part = sheet[start:round(0.98 * height), max(0, round(x0 * width)):round(min(1, x1) * width)]
    if not part.size:
        return top
    low = np.minimum.accumulate(part.min(axis=1))
    high = np.maximum.accumulate(part.max(axis=1))
    used = np.flatnonzero(high - low >= 24)
    return (start + (int(used[0]) if len(used) else part.shape[0])) / height


def _widths(lines: Sequence[dict[str, Any]], size: float) -> tuple[float, dict[str, float]]:
    """How far each letter takes a line, measured in the lines themselves so that their spacing is included, in em"""
    seen: dict[str, list[float]] = {}
    for line in lines:
        for one, after in zip(line["spots"], line["spots"][1:]):
            step = (after["x"] - one["x"]) / size
            if one["text"] != " " and after["text"] != " " and 0 < step < 2:
                seen.setdefault(one["text"], []).append(step)
    known = {ch: statistics.median(steps) for ch, steps in seen.items()}
    usual = [step for ch, step in known.items() if ord(ch) >= 0x2E80 and ch not in NARROW]
    wide = statistics.median(usual) if usual else 1.0
    return round(wide, 4), {ch: round(step, 4) for ch, step in known.items() if ord(ch) < 0x2E80 or abs(step - wide) > 0.03}


def _laid_over(lines: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Letters of a watermark: much larger than the text they cross. PDFium lists them between the lines."""
    usual = statistics.median(line["font_size"] for line in lines for _ in line["text"])
    small = [line for line in lines if line["font_size"] < 1.3 * usual]
    return [big for big in lines if big["font_size"] > 1.6 * usual and len(big["text"]) < 30 and any(
        min(_right(big), _right(o)) - max(big["nx"], o["nx"]) > 0 and
        min(big["ny"] + big["nh"], o["ny"] + o["nh"]) - max(big["ny"], o["ny"]) > 0.6 * o["nh"] for o in small)]


def _together(lines: Sequence[dict[str, Any]], chosen: Sequence[int], width: float, height: float) -> list[dict[str, Any]]:
    """The lines someone has chosen, one for each row. Empty when they do not stand below each other."""
    rows: list[dict[str, Any]] = []
    for line in sorted((lines[i] for i in chosen), key=_base):
        if rows and (_base(line) - _base(rows[-1])) * height < 0.5 * min(line["font_size"], rows[-1]["font_size"]):
            rows[-1] = max(rows[-1], line, key=lambda o: o["nw"])
        else:
            rows.append(line)
    for one, below in zip(rows, rows[1:]):
        if min(_right(one), _right(below)) <= max(one["nx"], below["nx"]) or (
                _base(below) - _base(one)) * height > 4 * max(one["font_size"], below["font_size"]):
            return []
    return rows


def _describe(lines, start: int, taken: set[int], sheet, width: float, height: float, left: float,
              family: Optional[list[dict[str, Any]]] = None) -> Optional[dict[str, Any]]:
    everything, over = lines, _laid_over(lines)
    line = lines[start]
    lines = [o for o in lines if o is line or not any(o is big for big in over)]
    if _symbols(line) and not family:
        return None
    size, em = line["font_size"], line["font_size"] / width
    end = _right(line)
    left_end, right_end, _ = _reach(line, lines, em)
    column, free, before = ((v - left) / width for v in _line_limits(lines, line, width, left, sheet))
    others = [o for o in lines if o is not line and o["nx"] < end and _right(o) > left_end]
    edges = [_right(o) for o in others]
    column = max(column, right_end)
    if sum(abs(edge - column) < 0.6 * em for edge in edges) >= 2 or (edges and abs(column - end) < 0.6 * em and column in edges):
        right = column
    elif free < 1 - 18 / width - 0.002:  # By the border of a table, or by the next column
        right = free
    else:
        right = min(free, max([column] + [1 - min(o["nx"] for o in lines)]))
    right = max(right, end)
    align = _line_align(lines, line, before, free)
    if align == 1.0 and not family:  # Numbers in a table and the like
        return None
    centered = align == 0.5

    given, family, pitch, edge = family, family or [line], None, right
    if given and len(given) > 1:
        pitch = statistics.median((_base(b) - _base(a)) * height for a, b in zip(given, given[1:]))
    for below in sorted((o for o in others if _base(o) - _base(line) > 0.3 * size / height and not given and not _symbols(o)), key=_base):
        if everything.index(below) in taken or not _follows(family[-1], below, pitch, (width, height), len(family) == 1, centered, edge, lines) or (
                _parted(sheet, family[-1], below, lines, em)):
            break
        # Two lines of a paragraph show better than the rest of the page where its lines end.
        edge = min(edge, max(_reach(o, lines, em)[1] for o in (*family, below)))
        pitch = (_base(below) - _base(family[-1])) * height
        family.append(below)

    last = family[-1]
    if len(family) > 1:
        right = max(_right(o) for o in family)

    def reach(o):
        """Where something else starts in the same row, such as the picture of a key"""
        beside = [n["nx"] for n in lines if n is not o and n["nx"] >= _right(o) - 0.002 and
                  min(n["ny"] + n["nh"], o["ny"] + o["nh"]) - max(n["ny"], o["ny"]) > 0.3 * min(n["nh"], o["nh"])]
        return max(_right(o), min([right] + [at - 0.3 * em for at in beside]))

    ends = [reach(o) for o in family]
    # Where another line of this paragraph starts
    if len(family) > 1:
        x = last["nx"]
    elif mark := ITEM.match(line["text"]):
        x = (line["spots"][min(mark.end(), len(line["spots"]) - 1)]["x"] - left) / width
    else:
        x = min((o["nx"] for o in others if abs(o["font_size"] - size) < 0.06 * size and abs(_right(o) - right) < 1.7 * em
                 and 1.5 * em < line["nx"] - o["nx"] < 4.6 * em), default=line["nx"])
    # Nothing may lie between, like the border of a cell.
    bottom = _empty_rows(sheet, x - 0.1 * em, right, last["ny"] + last["nh"] + 0.8 / height)
    step, rows = pitch or 1.5 * size, 0
    for step in dict.fromkeys((step, 1.5 * size, 1.28 * size)):
        rows = int(((bottom - _base(last)) * height - step - 0.25 * size) / (1.28 * size) + 1.0001)
        if rows > 0:
            break
    if ends[-1] < right - 0.001:  # The text goes on behind it.
        rows = 0
    wide, known = _widths(family, size)
    return dict(lines=[everything.index(o) for o in family], right=round(right, 5), ends=[round(e, 5) for e in ends], x=round(x, 5), foot=round(_base(last), 5),
                step=round(step, 3), pitch=round(pitch or 0, 3), rows=max(0, rows), centered=centered, size=size, wide=wide, known=known)


def add_paragraphs(path, number: int, page: dict[str, Any], *, password: Optional[str] = None,
                   chosen: Sequence[Sequence[int]] = ()) -> None:
    """Add the paragraphs to the lines of a page. Takes the places of the letters away again.

    chosen: lines that someone has put together, whatever they look like.
    """
    lines = page["blocks"]
    page["paragraphs"] = found = []
    try:
        if not lines or any(not line.get("spots") for line in lines):  # A scan, or a page that lies on its side
            return
        with _PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(path), password=password or None)
        try:
            with _PDFIUM_LOCK:
                sheet_page = doc[number]
                turned, left = sheet_page.get_rotation(), sheet_page.get_bbox()[0]
                sheet_page.close()
            if turned:
                return
            sheet = _gray_page(doc, number)
            tall, wide = sheet.shape
            for big in _laid_over(lines):
                # A watermark does not take room away. It is lighter than text and lines.
                area = sheet[max(0, round(big["ny"] * tall)):round((big["ny"] + big["nh"]) * tall),
                             max(0, round(big["nx"] * wide)):round(_right(big) * wide)]
                if area.size:
                    paper = int(np.percentile(area, 90))
                    area[area > max(110, paper - 130)] = paper
        finally:
            with _PDFIUM_LOCK:
                doc.close()
        taken: set[int] = set()
        for group in chosen:
            rows = _together(lines, [i for i in group if 0 <= i < len(lines) and i not in taken], page["width"], page["height"])
            if not rows:
                continue
            first = next(i for i, line in enumerate(lines) if line is rows[0])
            if about := _describe(lines, first, taken, sheet, page["width"], page["height"], left, rows):
                taken.update(about["lines"])
                found.append(about)
        for i in sorted(range(len(lines)), key=lambda i: lines[i]["ny"]):
            if i in taken:
                continue
            about = _describe(lines, i, taken, sheet, page["width"], page["height"], left)
            taken.update(about["lines"] if about else [i])
            if about:
                found.append(about)
    except Exception:
        logging.debug("The paragraphs of page %d could not be told", number + 1, exc_info=True)
        found.clear()
    finally:
        for line in lines:
            line.pop("spots", None)
