"""Pages that are only a picture, like scans: laid on each other first, then compared word by word of ink

Nothing here can read. Two scans of one sheet never have the same pixels, and one digit in small print is a few of them.
So the new page is turned, moved and scaled onto the old one, and each piece of ink is then looked for close to its place.
What counts is a stroke that is on one page and has none near it on the other. Pages with text are never compared here.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

import numpy as np
import pypdfium2 as pdfium

SCALE = 3.0  # Pixels per point. At half of it an 8 and a 3 in small print are the same.
STROKE, INK = 0.7, 0.5  # The least length (points) and area (square points) of a stroke that is missing
THUMB = (56, 80)  # A page small enough that only the arrangement of its lines is left


def gray(page: pdfium.PdfPage, scale: float) -> np.ndarray:
    bitmap = page.render(scale=scale, grayscale=True)
    try:
        return bitmap.to_numpy().reshape(bitmap.height, bitmap.width, -1)[:, :, 0].copy()
    finally:
        bitmap.close()


def thumb(page: pdfium.PdfPage) -> np.ndarray:
    """The page in small, as one row of numbers whose product with that of another page tells how alike they are"""
    import cv2  # Part of the OCR engine that ships with the program; loaded only when needed.

    dark = _ink(gray(page, 1.0))
    small = cv2.GaussianBlur(cv2.resize(dark, THUMB, interpolation=cv2.INTER_AREA).astype(np.float32), (0, 0), 1.1).ravel()
    small -= small.mean()
    size = float(np.linalg.norm(small))
    return small / size if size > 1 else np.zeros_like(small)


def _ink(page: np.ndarray) -> np.ndarray:
    """How much darker than the paper around it everything is"""
    import cv2

    h, w = page.shape
    small = cv2.resize(page, (max(8, w // 8), max(8, h // 8)), interpolation=cv2.INTER_AREA)
    paper = cv2.resize(cv2.medianBlur(small, 21), (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.subtract(paper, page)


def _onto(old: np.ndarray, new: np.ndarray) -> Optional[np.ndarray]:
    """How the new page is moved, scaled and turned to lie on the old one. None where that cannot be told."""
    import cv2

    k = min(1.0, 1100 / max(old.shape))
    small = [cv2.resize(page, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) for page in (old, new)]
    finder = cv2.ORB_create(3000, scaleFactor=1.15, nlevels=6, fastThreshold=12)
    (points, marks), (others, theirs) = (finder.detectAndCompute(page, None) for page in small)
    if marks is None or theirs is None or min(len(points), len(others)) < 20:
        return None
    pairs = [pair[0] for pair in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(theirs, marks, k=2) if len(pair) == 2 and pair[0].distance < 0.8 * pair[1].distance]
    if len(pairs) < 12:
        return None
    there, here = np.float32([others[p.queryIdx].pt for p in pairs]), np.float32([points[p.trainIdx].pt for p in pairs])
    found, used = cv2.estimateAffinePartial2D(there, here, method=cv2.RANSAC, ransacReprojThreshold=2.0, maxIters=4000, confidence=0.995)
    if found is None or used.sum() < 12:
        return None
    size, turn = float(np.hypot(found[0, 0], found[1, 0])), abs(float(np.degrees(np.arctan2(found[1, 0], found[0, 0]))))
    if not 0.75 < size < 1.34 or turn > 8:
        return None
    found[:, 2] /= k
    return found


def _pieces(dark: np.ndarray) -> tuple[list[tuple[int, int, int, int]], np.ndarray]:
    """Words, stamps and drawings as boxes, and the long rules for themselves, or a table would be one piece"""
    import cv2

    ink = (dark > 60).astype(np.uint8)
    long = round(40 * SCALE)
    rules = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, long), np.uint8)) | cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((long, 1), np.uint8))
    letters = cv2.dilate(ink & (1 - cv2.dilate(rules, np.ones((3, 3), np.uint8))), np.ones((round(1.2 * SCALE), round(4 * SCALE)), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(letters)
    return [tuple(int(v) for v in row[:4]) for row in stats[1:] if row[3] > 4 * SCALE and row[4] > 12 * SCALE * SCALE], rules


def _missing_rules(rules: np.ndarray, other: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Long rules with nothing dark near them on the other page"""
    import cv2

    room = round(5 * SCALE) | 1
    lost = rules & (1 - cv2.dilate((other > 30).astype(np.uint8), np.ones((room, room), np.uint8)))
    _, _, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(lost, np.ones((5, 5), np.uint8)))
    return [tuple(int(v) for v in row[:4]) for row in stats[1:] if max(row[2], row[3]) > 25 * SCALE]


def _closer(old: np.ndarray, new: np.ndarray, laid: np.ndarray, pieces: Sequence[tuple[int, int, int, int]]) -> np.ndarray:
    """The same placement, corrected by where the words of the old page truly are on the new one"""
    import cv2

    room, here, there = round(4 * SCALE), [], []
    for x, y, wide, high in pieces[:: max(1, len(pieces) // 150)]:
        if x < room or y < room or x + wide + room > old.shape[1] or y + high + room > old.shape[0] or wide > 200 * SCALE:
            continue
        _, best, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(new[y - room:y + high + room, x - room:x + wide + room], old[y:y + high, x:x + wide], cv2.TM_CCOEFF_NORMED))
        if best > 0.75:
            for corner in ((x, y), (x + wide, y + high)):
                here.append(corner)
                there.append((corner[0] + left - room, corner[1] + top - room))
    if len(here) < 12:
        return laid
    step, _ = cv2.estimateAffinePartial2D(np.float32(there), np.float32(here), method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if step is None or abs(np.hypot(step[0, 0], step[1, 0]) - 1) > 0.03:
        return laid
    return (np.vstack([step, [0, 0, 1]]) @ np.vstack([laid, [0, 0, 1]]))[:2]


def _missing(one: np.ndarray, other: np.ndarray, pieces: Sequence[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Those pieces of a page that look different on the other one, at the best place near their own"""
    import cv2

    room, near = round(2.5 * SCALE), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    h, w = one.shape
    found = []
    for x, y, wide, high in pieces:
        x0, y0, x1, y1 = max(0, x - 2), max(0, y - 2), min(w, x + wide + 2), min(h, y + high + 2)
        mine = one[y0:y1, x0:x1]
        around = cv2.copyMakeBorder(other[max(0, y0 - room):y1 + room, max(0, x0 - room):x1 + room], max(0, room - y0), max(0, y1 + room - h),
                                    max(0, room - x0), max(0, x1 + room - w), cv2.BORDER_CONSTANT, value=0)
        _, _, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(around, mine, cv2.TM_CCOEFF_NORMED))
        theirs = around[top:top + mine.shape[0], left:left + mine.shape[1]]
        lost = np.zeros_like(mine)
        for a, b in ((mine, theirs), (theirs, mine)):
            dark, pale = max(40.0, a.max() * 0.45), max(40.0, b.max() * 0.45) * 0.55
            lost |= (a > dark).astype(np.uint8) & (1 - cv2.dilate((b > pale).astype(np.uint8), near))
        _, _, stats, _ = cv2.connectedComponentsWithStats(lost)
        longest = max((max(row[2], row[3]) for row in stats[1:] if row[4] >= 3), default=0)
        if longest >= STROKE * SCALE and lost.sum() >= INK * SCALE * SCALE:
            found.append((x, y, wide, high))
    return found


def _together(boxes: Sequence[tuple[int, int, int, int]]) -> list[list[int]]:
    """Boxes that touch or stand side by side in a line, as one"""
    out = [[x, y, x + w, y + h] for x, y, w, h in boxes]
    room = 6 * SCALE
    merged = True
    while merged:
        merged = False
        for i, a in enumerate(out):
            for b in out[i + 1:]:
                if a[0] < b[2] + room and b[0] < a[2] + room and a[1] < b[3] + room / 2 and b[1] < a[3] + room / 2:
                    a[:] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    out.remove(b)
                    merged = True
                    break
            if merged:
                break
    return out


def _tinted(old: np.ndarray, new: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Areas in another color, like a marker over some words. Both pages at one pixel per point, laid on each other."""
    import cv2

    flat = [cv2.GaussianBlur(page, (0, 0), 3).astype(np.float32) for page in (old, new)]
    # The lamp of a scanner makes one sheet darker than another.
    flat = [page - np.median(page.reshape(-1, 3), axis=0) for page in flat]
    apart = flat[0] - flat[1]
    # Color, not darkness, which is ink and looked at already
    marks = (np.ptp(apart, axis=2) > 28).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(marks)
    return [tuple(int(v) for v in row[:4]) for row in stats[1:] if row[4] > 120 and min(row[2], row[3]) > 6]


def scan_changes(old_page: pdfium.PdfPage, new_page: pdfium.PdfPage) -> list[tuple[str, list[dict[str, float]], list[dict[str, float]]]]:
    """What is different on two pages that are pictures: a text with boxes on both"""
    import cv2

    old, new = gray(old_page, SCALE), gray(new_page, SCALE)
    if old.shape == new.shape and np.array_equal(old, new):
        return []
    h, w = old.shape
    fit = _onto(old, new)
    laid = fit if fit is not None else np.float64([[w / new.shape[1], 0, 0], [0, h / new.shape[0], 0]])
    grown = np.hypot(laid[0, 0], laid[1, 0]) >= 1
    size = new.shape
    lay = lambda: _ink(cv2.warpAffine(new, laid, (w, h), flags=cv2.INTER_CUBIC if grown else cv2.INTER_AREA, borderValue=255))
    first = _ink(old)
    pieces = [_pieces(first)]
    if fit is not None:
        laid = _closer(first, lay(), laid, pieces[0][0])
    dark = first, lay()
    del old, new, first, lay
    pieces.append(_pieces(dark[1]))
    lost = tuple(_missing(dark[i], dark[1 - i], pieces[i][0]) for i in (0, 1))
    lines = [box for i in (0, 1) for box in _missing_rules(pieces[i][1], dark[1 - i])]
    del dark
    back = cv2.invertAffineTransform(laid)

    def framed(box):
        x0, y0, x1, y1 = box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3
        corners = np.float64([[x, y, 1] for x in (x0, x1) for y in (y0, y1)]) @ back.T
        there = (*corners.min(axis=0), *corners.max(axis=0))
        out = []
        for (a, b, c, d), (tall, wide) in (((x0, y0, x1, y1), (h, w)), (there, size)):
            a, b, c, d = max(0.0, a / wide), max(0.0, b / tall), min(1.0, c / wide), min(1.0, d / tall)
            out.append({"nx": round(float(a), 5), "ny": round(float(b), 5), "nw": round(float(max(0.004, c - a)), 5), "nh": round(float(max(0.004, d - b)), 5)})
        return out

    count = len(pieces[0][0]) + len(pieces[1][0])
    if len(lost[0]) + len(lost[1]) > max(12, 0.4 * count):
        whole = {"nx": 0.02, "ny": 0.02, "nw": 0.96, "nh": 0.96}
        return [("頁面影像大部分不同", [whole], [whole])]
    marks = _together([*lost[0], *lost[1]])
    told = [("影像中的文字或圖案不同", *([side] for side in framed(box))) for box in marks]
    # A stroke of a stamp is long as well, and told with it.
    lines = [box for box in _together(lines) if not any(box[0] < m[2] and m[0] < box[2] and box[1] < m[3] and m[1] < box[3] for m in marks)]
    told += [("影像中的線條不同", *([side] for side in framed(box))) for box in lines[:20]]

    colors = []
    for page in (old_page, new_page):
        bitmap = page.render(scale=1.0)
        try:
            colors.append(np.asarray(bitmap.to_pil().convert("RGB")).copy())
        finally:
            bitmap.close()
    if max(int(np.ptp(page.reshape(-1, 3).astype(np.int16), axis=1).max()) for page in colors) > 40:
        small = laid.copy()
        small[:, 2] /= SCALE
        there = cv2.warpAffine(colors[1], small, (colors[0].shape[1], colors[0].shape[0]), flags=cv2.INTER_AREA, borderValue=(255, 255, 255))
        for x, y, wide, high in _tinted(colors[0], there):
            box = [round(v * SCALE) for v in (x, y, x + wide, y + high)]
            if not any(box[0] < b[0] + b[2] and b[0] < box[2] and box[1] < b[1] + b[3] and b[1] < box[3] for b in (*lost[0], *lost[1])):
                told.append(("影像的顏色不同", *([side] for side in framed(box))))
    return sorted(told, key=lambda item: (item[2][0]["ny"], item[2][0]["nx"]))


def alike(old: Sequence[Optional[np.ndarray]], new: Sequence[Optional[np.ndarray]]) -> np.ndarray:
    """How much the pages of two documents resemble each other in small, from 0 to 1. Only tells which belong together."""
    empty = np.zeros(THUMB[0] * THUMB[1], dtype=np.float32)
    sides = [np.stack([page if page is not None else empty for page in side]) for side in (old, new)]
    return np.clip(sides[0] @ sides[1].T, 0, 1)
