"""Which lines of a page belong together, and how much room there is for more.

A PDF knows nothing about paragraphs. Lines of the same one are told by their size, look, distance and left end. What
is found here is used on the screen, where a paragraph is edited as a whole and its words are spread over its lines
again (see foldpdf/web/paragraph.js).
"""
from __future__ import annotations

import logging
import re
import statistics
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


def _follows(line: dict[str, Any], below: dict[str, Any], pitch: Optional[float], page: tuple[float, float], first: bool,
             centered: bool, right: float) -> bool:
    width, height = page
    size = line["font_size"]
    em = size / width
    step = (_base(below) - _base(line)) * height
    if abs(below["font_size"] - size) > 0.06 * size or not 0.9 * size < step < 2.6 * size or ITEM.match(below["text"]):
        return False
    if pitch is None and first and below["nw"] > line["nw"] + 1.7 * em and below["nx"] > line["nx"] - 0.6 * em:
        return False  # The first word of a longer line would have fit above.
    if any(line.get(key) != below.get(key) for key in ("bold", "font_id", "ink_color")):
        return False
    if pitch and abs(step - pitch) > 0.15 * pitch:
        return False
    # A line that stops early ends its paragraph. Beside a picture the edge of the text is not known exactly, so there a
    # line may stop somewhat earlier, unless it ends a sentence.
    full = _right(line) >= right - 1.7 * em
    if not full and (line["nw"] < 14 * em or line["text"][-1] in ENDS or _right(line) < right - 0.16 * (right - line["nx"])):
        return False
    # Lines of a list or a table can be equally long by chance.
    if line["nw"] < (22 if line["text"][-1] in ENDS else 10) * em:
        return False
    if centered:
        return abs(below["nx"] + below["nw"] / 2 - line["nx"] - line["nw"] / 2) < 0.5 * em
    shift = (below["nx"] - line["nx"]) / em
    marked = first and ITEM.match(line["text"])
    return abs(shift) < 0.6 or (first and -4.6 < shift < 0) or bool(marked and 0 < shift < 5)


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


def _describe(lines, start: int, taken: set[int], sheet, width: float, height: float, left: float) -> Optional[dict[str, Any]]:
    line = lines[start]
    size, em = line["font_size"], line["font_size"] / width
    end = _right(line)
    column, free, before = ((v - left) / width for v in _line_limits(lines, line, width, left, sheet))
    others = [o for o in lines if o is not line and o["nx"] < end and _right(o) > line["nx"]]
    edges = [_right(o) for o in others]
    if sum(abs(edge - column) < 0.6 * em for edge in edges) >= 2 or (edges and abs(column - end) < 0.6 * em and column in edges):
        right = column
    elif free < 1 - 18 / width - 0.002:  # By the border of a table, or by the next column
        right = free
    else:
        right = min(free, max([column] + [1 - min(o["nx"] for o in lines)]))
    right = max(right, end)
    align = _line_align(lines, line, before, free)
    if align == 1.0:  # Numbers in a table and the like
        return None
    centered = align == 0.5

    family, pitch = [line], None
    for below in sorted((o for o in others if o["ny"] > line["ny"]), key=lambda o: o["ny"]):
        if lines.index(below) in taken or not _follows(family[-1], below, pitch, (width, height), len(family) == 1, centered, right):
            break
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
    return dict(lines=[lines.index(o) for o in family], right=round(right, 5), ends=[round(e, 5) for e in ends], x=round(x, 5), foot=round(_base(last), 5),
                step=round(step, 3), pitch=round(pitch or 0, 3), rows=max(0, rows), centered=centered, size=size, wide=wide, known=known)


def add_paragraphs(path, number: int, page: dict[str, Any], *, password: Optional[str] = None) -> None:
    """Add the paragraphs to the lines of a page. Takes the places of the letters away again."""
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
        finally:
            with _PDFIUM_LOCK:
                doc.close()
        taken: set[int] = set()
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
