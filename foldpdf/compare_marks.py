"""Watermarks, which lie over a page and are not part of what it says

Read together with the text, every letter of a slanted watermark is a line of its own, on every page. So they are taken
out first. The pages are compared as if there were none, and the watermark itself is told once.
"""
from __future__ import annotations

import ctypes
import math
from collections import Counter
from typing import Any, Iterable, Sequence

import pypdfium2 as pdfium


def _slant(a: float, b: float) -> float:
    """How far from level or upright something is, in degrees"""
    angle = math.degrees(math.atan2(b, a)) % 90
    return min(angle, 90 - angle)


def text_runs(textpage: pdfium.PdfTextPage, page: pdfium.PdfPage) -> list[dict[str, Any]]:
    """Text that is slanted, pale or very large, each in one piece whatever its direction"""
    raw = pdfium.raw
    w, h = page.get_size()
    x0, y0, x1, y1 = page.get_bbox()
    turn = page.get_rotation()

    def shown(x, y):
        return {0: (x - x0, y1 - y), 90: (y - y0, x - x0), 180: (x1 - x, y - y0), 270: (y1 - y, x1 - x)}[turn]

    runs: list[dict[str, Any]] = []
    last = None
    for i in range(textpage.count_chars()):
        ch = chr(raw.FPDFText_GetUnicode(textpage, i) or 32)
        if ch.isspace() or ch < " ":
            if last:
                last["gap"] = True
            continue
        matrix = raw.FS_MATRIX()
        raw.FPDFText_GetMatrix(textpage, i, matrix)
        size = raw.FPDFText_GetFontSize(textpage, i) * math.hypot(matrix.c, matrix.d)
        parts = [ctypes.c_uint() for _ in range(4)]
        alpha = parts[3].value / 255 if raw.FPDFText_GetFillColor(textpage, i, *parts) else 1.0
        slant = _slant(matrix.a, matrix.b)
        if slant < 4 and alpha > 0.75 and size < 36:
            last = None
            continue
        way = math.hypot(matrix.a, matrix.b) or 1.0
        along, up = (matrix.a / way, matrix.b / way), (-matrix.b / way, matrix.a / way)
        ox, oy = ctypes.c_double(), ctypes.c_double()
        raw.FPDFText_GetCharOrigin(textpage, i, ox, oy)
        left, bottom, right, top = textpage.get_charbox(i)
        sides = [shown(x, y) for x in (left, right) for y in (bottom, top)]
        box = [min(x for x, _ in sides), min(y for _, y in sides), max(x for x, _ in sides), max(y for _, y in sides)]
        if last:
            dx, dy = ox.value - last["at"][0], oy.value - last["at"][1]
            on, off = dx * along[0] + dy * along[1], abs(dx * up[0] + dy * up[1])
            if abs(last["slant"] - slant) > 1.5 or abs(last["size"] - size) > 0.1 * size or off > 0.6 * size or not 0 < on < 3 * size:
                last = None
        if last is None:
            last = {"text": "", "chars": [], "box": box, "slant": slant, "size": size, "alpha": alpha, "gap": False}
            runs.append(last)
        last["text"] += (" " if last["gap"] and last["text"] else "") + ch
        last["chars"].append(i)
        last["box"] = [min(last["box"][0], box[0]), min(last["box"][1], box[1]), max(last["box"][2], box[2]), max(last["box"][3], box[3])]
        last.update(at=(ox.value, oy.value), gap=False)
    for run in runs:
        left, top, right, bottom = run.pop("box")
        run["box"] = {"nx": max(0.0, left / w), "ny": max(0.0, top / h), "nw": min(w, right) / w - max(0.0, left / w), "nh": min(h, bottom) / h - max(0.0, top / h)}
        del run["at"], run["gap"]
    return runs


def _key(run: dict[str, Any]) -> str:
    return "".join(run["text"].split())


def _place(key: Any, box: dict[str, float]) -> tuple:
    return key, round((box["nx"] + box["nw"] / 2) * 25), round((box["ny"] + box["nh"] / 2) * 25)


def _around(box: dict[str, float]) -> dict[str, float]:
    return {side: round(value, 5) for side, value in box.items()}


def _joined(boxes: Iterable[dict[str, float]]) -> dict[str, float]:
    boxes = list(boxes)
    x, y = min(b["nx"] for b in boxes), min(b["ny"] for b in boxes)
    return _around({"nx": x, "ny": y, "nw": max(b["nx"] + b["nw"] for b in boxes) - x, "nh": max(b["ny"] + b["nh"] for b in boxes) - y})


def take_out_marks(pages: Sequence[dict[str, Any]]) -> None:
    """Finds the watermarks of a document. Each page gets them as `marks`, and loses them from its lines and pictures."""
    many = max(2, math.ceil(len(pages) / 2))
    texts = Counter(place for page in pages for place in {_place(_key(run), run["box"]) for run in page["runs"]})
    pictures = Counter(place for page in pages for place in {_place(pic["same"], pic) for pic in page["pictures"]})
    # A picture over the text, on most pages or put there at an angle. One beside the text is a logo.
    over = {_place(pic["same"], pic) for page in pages for pic in page["pictures"] if _covers(page, pic) >= 3
            and (pictures[_place(pic["same"], pic)] >= many or pic["slant"] >= 4)}
    for page in pages:
        marks: dict[Any, list[dict[str, Any]]] = {}
        here = Counter(map(_key, page["runs"]))
        chars: set[int] = set()
        for run in page["runs"]:
            slanted, pale = run["slant"] >= 4, run["alpha"] < 0.75
            often, tiled = texts[_place(_key(run), run["box"])] >= many, here[_key(run)] >= 4
            large = run["size"] >= 20 or max(run["box"]["nw"], run["box"]["nh"]) > 0.25
            if (slanted or pale) and (large or often or tiled) or often and len(pages) > 2 and run["size"] >= 36 and _covers(page, run["box"]) >= 1:
                marks.setdefault(_key(run), []).append(run)
                chars.update(run["chars"])
        images = [pic for pic in page["pictures"] if _place(pic["same"], pic) in over]
        page["pictures"] = [pic for pic in page["pictures"] if pic not in images]
        page["marks"] = [{"key": key, "text": runs[0]["text"], "box": _joined(run["box"] for run in runs)} for key, runs in marks.items()]
        page["marks"] += [{"key": pic["same"], "text": "（圖片）", "box": _around({side: pic[side] for side in ("nx", "ny", "nw", "nh")})} for pic in images]
        page["mark_chars"], page["mark_pictures"] = chars, [pic["at"] for pic in images]


def _covers(page: dict[str, Any], box: dict[str, float]) -> int:
    """How many lines of the text go through a place"""
    count = 0
    for line in page["lines"]:
        y = line["ny"] + line["nh"] / 2
        shared = min(line["nx"] + line["nw"], box["nx"] + box["nw"]) - max(line["nx"], box["nx"])
        count += box["ny"] < y < box["ny"] + box["nh"] and shared > 0.02 and not line.get("slanted")
    return count


def hide_marks(page: pdfium.PdfPage, found: dict[str, Any]) -> None:
    """Leaves the watermarks out of what is drawn of an open page"""
    raw = pdfium.raw
    if found["mark_chars"]:
        textpage = page.get_textpage()
        try:
            for i in found["mark_chars"]:
                item = raw.FPDFText_GetTextObject(textpage, i)
                if item:
                    raw.FPDFPageObj_SetIsActive(item, False)
        finally:
            textpage.close()
    if found["mark_pictures"]:
        for at, item in enumerate(page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=2)):
            if at in found["mark_pictures"]:
                raw.FPDFPageObj_SetIsActive(item, False)


def changed_mark(old: Sequence[dict[str, Any]], new: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """What became of the watermarks of a page, as one difference"""
    gone = [mark for mark in old if mark["key"] not in {other["key"] for other in new}]
    come = [mark for mark in new if mark["key"] not in {other["key"] for other in old}]
    if not gone and not come:
        return []
    says = ["浮水印：" + "、".join(mark["text"] for mark in marks) if marks else "" for marks in (gone, come)]
    return [{"kind": "replace" if gone and come else "delete" if gone else "insert", "watermark": True, "old_text": says[0], "new_text": says[1],
             "old_boxes": [mark["box"] for mark in gone], "new_boxes": [mark["box"] for mark in come]}]
