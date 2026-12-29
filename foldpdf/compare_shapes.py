"""Frames, rules and shaded boxes that only follow the text they belong to

More room between the lines makes a card taller and the rules of a table further apart. Seen as pictures those pages
differ everywhere. So what is drawn is matched piece by piece, and what is the same on both is left out of the pictures.
"""
from __future__ import annotations

import ctypes
from collections import defaultdict
from typing import Any, Sequence

import numpy as np
import pypdfium2 as pdfium

MOST_SHAPES = 2000  # Maps and plans. They are looked at as pictures.
ROOM = 8 / 842  # How much further than the words around it something may have moved, as a share of the page


def _color(get, item) -> tuple[int, ...]:
    parts = [ctypes.c_uint() for _ in range(4)]
    return tuple(part.value // 4 for part in parts) if get(item, *parts) else ()


def drawn_shapes(page: pdfium.PdfPage) -> list[dict[str, Any]]:
    """What is drawn with lines and areas on a page: where, in which color and of which form"""
    raw = pdfium.raw
    if page.get_rotation():
        return []
    x0, y0, x1, y1 = page.get_bbox()
    found: list[dict[str, Any]] = []
    for item in page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=1):
        if len(found) >= MOST_SHAPES:
            return []
        matrix = raw.FS_MATRIX()
        raw.FPDFPageObj_GetMatrix(item, matrix)
        points, kinds = [], []
        for number in range(min(400, max(0, raw.FPDFPath_CountSegments(item)))):
            part = raw.FPDFPath_GetPathSegment(item, number)
            x, y = ctypes.c_float(), ctypes.c_float()
            if raw.FPDFPathSegment_GetPoint(part, x, y):
                points.append((matrix.a * x.value + matrix.c * y.value + matrix.e, matrix.b * x.value + matrix.d * y.value + matrix.f))
                kinds.append(raw.FPDFPathSegment_GetType(part))
        mode, stroke = ctypes.c_int(), ctypes.c_int()
        raw.FPDFPath_GetDrawMode(item, mode, stroke)
        if not points or not (mode.value or stroke.value):
            continue
        at = np.array(points)
        low, high = at.min(axis=0), at.max(axis=0)
        size = high - low
        width = ctypes.c_float()
        raw.FPDFPageObj_GetStrokeWidth(item, width)
        # A box, also with round corners or as the outline of a border: every point lies at an edge.
        near = max(4.0, 0.04 * float(size.max()))
        box = bool((np.minimum(at - low, high - at).min(axis=1) <= near).all())
        form = ("box", len(kinds)) if box else tuple(kinds) + tuple(((at - low) / np.maximum(size, 1)).round(1).ravel().tolist())
        found.append({
            "item": item, "box": box,
            "like": (form, mode.value, stroke.value, round(width.value * abs(matrix.a or matrix.b), 1) if stroke.value else 0,
                     _color(raw.FPDFPageObj_GetFillColor, item) if mode.value else (), _color(raw.FPDFPageObj_GetStrokeColor, item) if stroke.value else ()),
            "place": ((float(low[0]) - x0) / (x1 - x0), (y1 - float(high[1])) / (y1 - y0), (float(high[0]) - x0) / (x1 - x0), (y1 - float(low[1])) / (y1 - y0)),
            "size": (float(size[0]), float(size[1])),
        })
    return found


class Shifts:
    """How far the words around a place moved"""

    def __init__(self, pairs: Sequence[tuple[dict[str, float], dict[str, float]]]):
        middle = lambda box: (box["nx"] + box["nw"] / 2, box["ny"] + box["nh"] / 2)
        self.old = np.array([middle(a) for a, _ in pairs]).reshape(-1, 2)
        self.new = np.array([middle(b) for _, b in pairs]).reshape(-1, 2)
        self.left = np.array([b["nx"] - a["nx"] for a, b in pairs])

    def around(self, at: Sequence[float]) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
        """The least and the most that words near a place moved, across and down, and how far the nearest one did"""
        if not len(self.old):
            return (0.0, 0.0), (0.0, 0.0), (0.0, 0.0)
        away = np.abs(self.old[:, 1] - at[1]) + 0.3 * np.abs(self.old[:, 0] - at[0])
        near = np.argsort(away)[:8]
        down, left = self.new[near, 1] - self.old[near, 1], self.left[near]
        return ((min(0.0, float(left.min())), max(0.0, float(left.max()))), (float(down.min()), float(down.max())), (float(left[0]), float(down[0])))

    def fits(self, a: Sequence[float], b: Sequence[float]) -> bool:
        """Whether something that was at one place and is at the other went along with the words there"""
        across, down, _ = self.around(a)
        return across[0] - ROOM < b[0] - a[0] < across[1] + ROOM and down[0] - ROOM < b[1] - a[1] < down[1] + ROOM

    def same_words(self, a: Sequence[float], b: Sequence[float]) -> bool:
        """Whether two boxes hold the same words"""
        if not len(self.old):
            return False
        inside = [(at[:, 0] > box[0]) & (at[:, 0] < box[2]) & (at[:, 1] > box[1]) & (at[:, 1] < box[3]) for at, box in ((self.old, a), (self.new, b))]
        return bool(inside[0].any()) and int((inside[0] & inside[1]).sum()) >= 0.8 * max(inside[0].sum(), inside[1].sum())


def same_shapes(old: list[dict[str, Any]], new: list[dict[str, Any]], shifts: Shifts) -> list[tuple[int, int]]:
    """Which shapes of one page are which of the other"""
    alike: dict[tuple, list[int]] = defaultdict(list)
    for j, shape in enumerate(new):
        alike[shape["like"]].append(j)
    places = {like: np.array([new[j]["place"] for j in numbers]) for like, numbers in alike.items()}
    sizes = {like: np.array([new[j]["size"] for j in numbers]) for like, numbers in alike.items()}
    choices = []
    for i, one in enumerate(old):
        numbers = alike.get(one["like"])
        if not numbers:
            continue
        a, (w, h) = one["place"], one["size"]
        there, wide, high = places[one["like"]], *sizes[one["like"]].T
        across, down, nearest = shifts.around(a)
        right, below = there[:, 0] - a[0], there[:, 1] - a[1]
        rule = (min(w, h) < 2) & (np.minimum(wide, high) < 2) & ((w > h) == (wide > high)) & (max(w, h) > 12)
        same = (np.abs(w - wide) <= max(1.0, 0.02 * w)) & (np.abs(h - high) <= max(1.0, 0.02 * h))
        # A rule is as long as its column is wide.
        long = np.maximum(wide, high) / max(w, h, 0.1)
        same |= rule & (long > 0.6) & (long < 1.6)
        along = (below > down[0] - ROOM) & (below < down[1] + ROOM)
        along &= rule | ((right > across[0] - ROOM) & (right < across[1] + ROOM))
        off = np.abs(right - nearest[0]) + np.abs(below - nearest[1])
        fits = same & along
        for k, j in enumerate(numbers):
            if fits[k] or one["box"] and min(w, h) >= 2 and shifts.same_words(a, new[j]["place"]):
                choices.append((float(off[k]), i, j))
    pairs, gone, there = [], set(), set()
    for _, i, j in sorted(choices):
        if i not in gone and j not in there:
            gone.add(i)
            there.add(j)
            pairs.append((i, j))
    return pairs


def resized(old: list[dict[str, Any]], new: list[dict[str, Any]], same: Sequence[tuple[int, int]], shifts: Shifts,
            pictures: tuple[list[dict], list[dict]]) -> list[tuple[int, int]]:
    """Areas that grew or shrank and hold nothing that would explain it, like the bars of a chart"""
    taken = {i for i, _ in same}, {j for _, j in same}

    def bare(at, page):
        return not any(pic["nx"] < at[2] and pic["nx"] + pic["nw"] > at[0] and pic["ny"] < at[3] and pic["ny"] + pic["nh"] > at[1] for pic in pictures[page])

    pairs = []
    for i, one in enumerate(old):
        a, (w, h) = one["place"], one["size"]
        if i in taken[0] or not one["box"] or not one["like"][1] or min(w, h) < 3 or w * h > 60000 or not bare(a, 0):
            continue
        across, down, _ = shifts.around(a)
        for j, two in enumerate(new):
            b = two["place"]
            if j in taken[1] or two["like"] != one["like"] or not bare(b, 1):
                continue
            along = across[0] - ROOM < b[0] - a[0] < across[1] + ROOM and any(down[0] - ROOM < b[k] - a[k] < down[1] + ROOM for k in (1, 3))
            beside = shifts.same_words((0, a[1], 1, a[3]), (0, b[1], 1, b[3]))  # The stripe of a note is as high as its text.
            if along and not beside and not shifts.same_words(a, b):
                pairs.append((i, j))
                taken[1].add(j)
                break
    rates = [np.array(new[j]["size"]) / np.maximum(old[i]["size"], 0.1) for i, j in pairs]
    if len(rates) > 1 and all(np.abs(rate - rates[0]).max() < 0.03 for rate in rates):
        return []  # The whole chart is drawn at another size.
    return pairs


def hide(shapes: Sequence[dict[str, Any]]) -> None:
    for shape in shapes:
        pdfium.raw.FPDFPageObj_SetIsActive(shape["item"], False)
