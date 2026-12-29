"""Go on in the next line when a changed line no longer fits.

A PDF knows nothing about paragraphs. The lines below that belong to the same one are told by their size, distance
and left end. Words that do not fit move to the start of the next line, and so on to the end of the paragraph. What
is left there gets a line of its own, but only where the page is empty.
"""
from __future__ import annotations

import re
import statistics
from typing import Any, Optional, Sequence

import numpy as np
import pypdfium2 as pdfium

from .editor_ops import _PDFIUM_LOCK, _gray_page, _line_align, _line_limits, _name_fonts, _same_line, _visual_lines, _wrap_text_lines
from .fonts import MissingGlyphError, default_font, resolve_font_name, text_width

# Marks that never start a line, and those that never end one
NOT_FIRST = set("，。、；：？！）」』】》〉〕］｝”’…‥・,.;:?!)]}%％")
NOT_LAST = set("（「『【《〈〔［｛“‘([{")
ITEM = re.compile(r"^\s*(?:[（(]?[一二三四五六七八九十百]{1,4}[)）、.．]|第[一二三四五六七八九十百零\d]{1,4}[條章節項款]|[（(]?\d{1,3}[)）、.．](?!\d)"
                  r"|\d{1,3}(?:\.\d{1,3})+(?=[\s\u2e80-\uffff])|[（(][a-zA-Z][)）]|[•●○■□◆◇▪※*\-–]\s|[壹貳參肆伍陸柒捌玖拾]{1,3}[、.．])\s*")
# A little is made up for by narrower letters, which nobody sees.
SQUEEZE = 0.97


def _is_wide(ch: str) -> bool:
    return ord(ch) >= 0x2E80


def pieces(text: str) -> list[str]:
    """The parts between which a line may be broken. Spaces stay with the word before them."""
    parts: list[str] = []
    for ch in text:
        if parts and (ch in NOT_FIRST or ch == " " or parts[-1][-1] in NOT_LAST or (
                not _is_wide(ch) and not _is_wide(parts[-1][-1]) and parts[-1][-1] not in " -/")):
            parts[-1] += ch
        else:
            parts.append(ch)
    return parts


def split_text(text: str, room: float, width) -> tuple[str, str]:
    """As much as fits, and the rest"""
    used, taken = 0.0, 0
    parts = pieces(text)
    for i, part in enumerate(parts):
        if i and used + width(part.rstrip()) > room:
            return text[:taken].rstrip(), text[taken:].lstrip()
        used += width(part)
        taken += len(part)
    return text, ""


def _joined(first: str, second: str) -> str:
    if first and second and not _is_wide(first[-1]) and not _is_wide(second[0]) and first[-1] not in "-/":
        return first + " " + second
    return first + second


class _Widths:
    """How far each letter takes a line, measured in the paragraph itself, so that its spacing is included."""

    def __init__(self, lines: Sequence[dict[str, Any]], font: str, size: float):
        self.font, self.size = font, size
        seen: dict[str, list[float]] = {}
        for line in lines:
            spots = line["spots"]
            for one, after in zip(spots, spots[1:]):
                step = after["x"] - one["x"]
                if one["text"] != " " and after["text"] != " " and 0 < step < 2 * size:
                    seen.setdefault(one["text"], []).append(step)
        self.known = {ch: statistics.median(steps) for ch, steps in seen.items()}
        wide = [step for ch, step in self.known.items() if _is_wide(ch) and ch not in NOT_FIRST and ch not in NOT_LAST]
        self.wide = statistics.median(wide) if wide else size

    def __call__(self, text: str) -> float:
        return sum(self.known.get(ch) or self._new(ch) for ch in text)

    def _new(self, ch: str) -> float:
        if _is_wide(ch):
            return self.wide
        try:
            step = text_width(ch, self.font, self.size)
        except MissingGlyphError:
            step = self.size
        self.known[ch] = step
        return step


def _follows(line: dict[str, Any], below: dict[str, Any], pitch: Optional[float], page: tuple[float, float], first: bool,
             centered: bool, right: float) -> bool:
    width, height = page
    em, size = line["font_size"] / width, line["font_size"]
    step = (below["ny"] + below["baseline"] - line["ny"] - line["baseline"]) * height
    if abs(below["font_size"] - size) > 0.06 * size or not 0.9 * size < step < 2.6 * size or ITEM.match(below["text"]):
        return False
    if pitch and abs(step - pitch) > 0.15 * pitch:
        return False
    if line["nx"] + line["nw"] < right - 1.7 * em:  # The paragraph ended here.
        return False
    if centered:
        return abs(below["nx"] + below["nw"] / 2 - line["nx"] - line["nw"] / 2) < 0.5 * em
    shift = (below["nx"] - line["nx"]) / em
    marked = first and ITEM.match(line["text"])
    return abs(shift) < 0.6 or (first and -4.6 < shift < 0) or bool(marked and 0 < shift < 5)


def _empty_below(sheet: np.ndarray, x0: float, x1: float, y0: float, y1: float) -> bool:
    height, width = sheet.shape
    if y1 > 1 - 0.02:
        return False
    part = sheet[round(y0 * height):round(y1 * height), max(0, round(x0 * width)):round(min(1, x1) * width)]
    return bool(part.size) and int(part.max()) - int(part.min()) < 24


def wrap_line(path, number: int, edit: dict[str, Any], current: Sequence[dict[str, Any]] = (), *, extra: Sequence[dict[str, Any]] = (),
              password: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Spread the new text of a line over its paragraph. None when it fits, or nothing can be said about the page.

    current: the other changed lines of the page as they are now. extra: the lines that were added below paragraphs
    before, as dict(nx, ny, before, text), told by the last line above them.
    Returns lines as dict(nx, ny, before, text), and what is left over as box, or full=True without room for it.
    """
    text = str(edit.get("text") or "")
    if not text.strip() or "\n" in text:
        return None
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(path), password=password or None)
        try:
            page = doc[number]
            width, height = page.get_size()
            if page.get_rotation():
                return None
            left = page.get_bbox()[0]
            textpage = page.get_textpage()
            try:
                lines = _visual_lines(textpage, page, spots=True)
                line = _same_line(lines, edit)
            finally:
                textpage.close()
                page.close()
        except Exception:
            doc.close()
            raise
    try:
        if line is None:
            return None
        sheet = _gray_page(doc, number)
    finally:
        with _PDFIUM_LOCK:
            doc.close()

    size, em = line["font_size"], line["font_size"] / width
    start, end = line["nx"], line["nx"] + line["nw"]
    column, free, before = ((v - left) / width for v in _line_limits(lines, line, width, left, sheet))
    others = [o for o in lines if o is not line and o["nx"] < end and o["nx"] + o["nw"] > start]
    edges = [o["nx"] + o["nw"] for o in others]
    bounded = free < 1 - 18 / width - 0.002  # By the border of a table, or by the next column
    if sum(abs(edge - column) < 0.6 * em for edge in edges) >= 2 or (edges and abs(column - end) < 0.6 * em and column in edges):
        right = column
    elif bounded:
        right = free
    else:
        right = min(free, max([column] + [1 - min(o["nx"] for o in lines)]))
    right = max(right, end)
    align = _line_align(lines, line, before, free)
    if align == 1.0:  # Numbers in a table and the like
        return None
    centered = align == 0.5

    family = [line]
    pitch = None
    for below in sorted((o for o in others if o["ny"] > line["ny"]), key=lambda o: o["ny"]):
        if not _follows(family[-1], below, pitch, (width, height), len(family) == 1, centered, right):
            break
        pitch = (below["ny"] + below["baseline"] - family[-1]["ny"] - family[-1]["baseline"]) * height
        family.append(below)

    # The same font as when the line is changed. Web pages often draw their letters, and then PDFium does not know it.
    look = {**line, "spots": list(line["spots"])}
    _name_fonts(path, number, [look], password)
    font_id = look.get("font_id") or default_font()[0]
    measure = _Widths(family, resolve_font_name(font_id), size)
    edits = {(round(c["nx"], 4), round(c["ny"], 4), c["in_place"]): str(c.get("text") or "") for c in current
             if isinstance(c.get("in_place"), str)}
    texts = [text] + [edits.get((round(o["nx"], 4), round(o["ny"], 4), o["text"]), o["text"]) for o in family[1:]]

    def room(o):
        if centered:
            middle = o["nx"] + o["nw"] / 2
            return 2 * min(right - middle, middle - (1 - right)) * width
        return (right - o["nx"]) * width

    if measure(text) * SQUEEZE <= max(room(line), line["nw"] * width):
        return None

    def flow(squeeze):
        out, rest = [], ""
        for o, now in zip(family, texts):
            now = _joined(rest, now)
            fits, rest = (now, "") if measure(now) * squeeze <= max(room(o), o["nw"] * width) else (
                split_text(now, room(o) / squeeze, measure))
            out.append(fits)
        return out, rest

    done, rest = flow(SQUEEZE)
    result: dict[str, Any] = {}
    if rest:
        last = family[-1]
        added = next((str(e.get("text") or "") for e in extra if e.get("before") == last["text"] and
                      abs(e["nx"] - last["nx"]) < 0.002 and abs(e["ny"] - last["ny"]) < 0.002), "")
        rest = _joined(rest, added)
        # Where a second line of this paragraph starts
        if len(family) > 1:
            x = family[-1]["nx"]
        elif mark := ITEM.match(line["text"]):
            x = (line["spots"][min(mark.end(), len(line["spots"]) - 1)]["x"] - left) / width
        else:
            near = [o["nx"] for o in others if abs(o["font_size"] - size) < 0.06 * size and abs(
                o["nx"] + o["nw"] - right) < 1.7 * em and 1.5 * em < start - o["nx"] < 4.6 * em]
            x = min(near, default=start)
        span = (right - x) * width
        try:
            rows = _wrap_text_lines(rest, resolve_font_name(font_id), size, span)
        except MissingGlyphError:
            return {"full": True}
        foot = last["ny"] + last["baseline"]
        for step in dict.fromkeys((pitch or 1.5 * size, 1.5 * size, 1.28 * size)):
            base = foot + step / height  # The base line of the first new row
            bottom = base + ((len(rows) - 1) * 1.28 + 0.25) * size / height
            top = last["ny"] + last["nh"] + 0.8 / height  # Nothing may lie between, like the border of a cell.
            if added or _empty_below(sheet, x - 0.1 * em, right, top, bottom):
                # Where the letters of a text box stand: 4 pt from its edges, the first base line 0.88 em further down
                result["box"] = dict(text=rest, nx=max(0.0, x - 4 / width), ny=base - (4 + 0.88 * size) / height,
                                     nw=min(1 - x + 4 / width, (span + 8.5) / width),
                                     nh=(8 + (len(rows) * 1.28) * size) / height, font_id=font_id, font_size=round(size, 2),
                                     bold=bool(look.get("bold")), italic=bool(look.get("italic")),
                                     color=look.get("ink_color") or "#202124", align="center" if centered else "left",
                                     below=dict(nx=last["nx"], ny=last["ny"], before=last["text"]))
                break
        else:
            # No empty line below. Narrower letters may do.
            done, rest = flow(0.92)
            if rest:
                return {"full": True}
    result["lines"] = [dict(nx=o["nx"], ny=o["ny"], before=o["text"], text=now)
                       for o, was, now in zip(family, texts, done) if now != was]
    return result if result["lines"] else None  # A single word that cannot be broken
