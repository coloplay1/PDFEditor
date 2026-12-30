"""Straighten scanned pages, whiten their paper and remove the black edges and specks of the scanner.

Straightening does not redraw a page. The lines of text and the rules of tables show how far it is turned,
and the page content gets a matrix that turns it back, so pictures keep every pixel and text stays text.
When the vertical rules lean differently from the horizontal ones, the same matrix also makes them
perpendicular again. Curved paper and perspective (a photo taken at an angle) are beyond a matrix.

Specks can only be removed from the picture itself. A dot counts as dirt when it is small and stands alone:
full stops, decimal points and the dots of letters are close to a letter, leader dots stand in a row and the
dots of a printed photo are packed together, so all of those stay.
"""

from __future__ import annotations

import io
import math
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional, Sequence

import numpy as np
import pikepdf
import pypdfium2 as pdfium
from PIL import Image, ImageOps

from .mono_ops import _image_stream, _png_stream, _Renderer, _visible_box
from .pdf_engine import _PDFIUM_LOCK, IMAGE_EXTS, PDFEngineError, _open_pikepdf

Name = pikepdf.Name

MAX_ANGLE = 15.0
AUTO_RANGE = 12.0
MIN_ANGLE = 0.08  # Less than this cannot be seen, so the page is left alone.
MAX_LEAN = 3.0
MEASURE_SIDE = 1900
STRAIGHT = "/FoldPDFStraight"  # Left on a page that was measured and turned, so it is not turned a second time


class _Clean(NamedTuple):
    size: float  # The largest speck, in millimetres
    point: float  # Next to letters: smaller than this share of a full stop in that type size is dirt
    reach: float  # How far from a letter, in letter heights, a dot of full size can still be punctuation
    lone: float  # Up to this size when no letter is within LONELY millimetres
    dense: float  # More dots per square millimetre than this are a pattern, not dirt


CLEAN_LEVELS = {
    "light": _Clean(0.35, 0.0, 2.5, 0.35, 0.5),
    "normal": _Clean(0.6, 0.62, 2.2, 0.9, 1.0),
    "strong": _Clean(0.9, 0.85, 0.7, 1.4, 2.5),
}
LONELY = 6.0


class Tilt(NamedTuple):
    angle: float = 0.0  # Clockwise on the screen, in degrees
    lean: float = 0.0  # How much further the vertical rules are turned than the horizontal ones

    @property
    def needed(self) -> bool:
        return abs(self.angle) >= MIN_ANGLE or abs(self.lean) >= 0.15


def check_scan_options(straighten: Any, angle: Any, clean: Any, edges: Any = False, white: Any = False) -> None:
    if clean and clean not in CLEAN_LEVELS:
        raise PDFEngineError("不支援的雜訊清除強度。")
    if angle is not None and (isinstance(angle, bool) or not isinstance(angle, (int, float))
                              or not math.isfinite(angle) or abs(angle) > MAX_ANGLE):
        raise PDFEngineError(f"角度請填 -{MAX_ANGLE:g} 到 {MAX_ANGLE:g} 度。")
    if not straighten and not clean and not edges and not white:
        raise PDFEngineError("請至少勾選一項：校正傾斜、清除黑邊、紙張變白或去除黑點。")


# --- How far a page is turned ----------------------------------------------

def _ink(gray: np.ndarray, contrast: int = 45) -> np.ndarray:
    """Everything clearly darker than the paper around it."""
    import cv2  # Part of the OCR engine that ships with the program; loaded only when needed.

    small = cv2.resize(gray, None, fx=0.125, fy=0.125, interpolation=cv2.INTER_AREA)
    paper = cv2.medianBlur(cv2.dilate(small, np.ones((5, 5), np.uint8)), 9)
    paper = cv2.resize(paper, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
    return cv2.subtract(paper, gray) > contrast


def _direction(along: np.ndarray, across: np.ndarray) -> tuple[float, float, int]:
    """The slope at which the points fall into the sharpest rows, how clearly they do, and how many rows are long."""
    if along.size < 400:
        return 0.0, 0.0, 0
    # Whole pixels line up perfectly at 0 degrees, which would hide a small tilt. Spread them over their square.
    spread = np.random.default_rng(1)
    along = along + spread.random(along.size) - 0.5
    across = across + spread.random(across.size) - 0.5
    if along.size > 250000:
        pick = slice(None, None, along.size // 250000 + 1)
        along, across = along[pick], across[pick]
    thin = max(1, along.size // 60000)

    def rows_at(degrees: float, blur: float = 1.0, every: int = 1) -> np.ndarray:
        rows = (across[::every] - along[::every] * math.tan(math.radians(degrees))) / blur + MEASURE_SIDE
        low = np.floor(rows)
        part = rows - low
        low = low.astype(np.int64)
        size = MEASURE_SIDE * 3
        return np.bincount(low, 1 - part, minlength=size) + np.bincount(low + 1, part, minlength=size)

    def score(*args: Any) -> float:
        return float((np.diff(rows_at(*args)) ** 2).sum())

    # Wide steps look at blurred rows, or the narrow peak could fall between two of them.
    best = 0.0
    for angles, blur, every in ((np.arange(-AUTO_RANGE, AUTO_RANGE + 0.01, 0.4), 4, thin),
                                (np.arange(-6, 7) * 0.1, 2, 1), (np.arange(-8, 9) * 0.02, 1, 1)):
        values = [score(best + a, blur, every) for a in angles]
        best += float(angles[int(np.argmax(values))])
    fine = max(values)
    base = np.median([score(a) for a in (best - 3, best - 2.2, best + 2.2, best + 3)])
    if abs(best) > AUTO_RANGE - 0.3:
        return 0.0, 0.0, 0
    strong = rows_at(best)
    at = np.flatnonzero(strong + np.roll(strong, 1) > 0.5 * max(strong.max(), 1))
    long_rows = int((np.diff(at) > MEASURE_SIDE // 60).sum()) + 1
    return best, float(fine / max(base, 1.0)), long_rows


TINY = 64  # Pixels. A smaller picture is a dot or an icon, with neither lines nor paper to go by.


def measure_tilt(gray: Image.Image) -> Tilt:
    """Read the tilt from text lines and table rules. An uncertain page counts as straight."""
    import cv2

    if min(gray.size) < TINY:
        return Tilt(0.0, 0.0)
    if max(gray.size) > MEASURE_SIDE:
        gray = gray.copy()
        gray.thumbnail((MEASURE_SIDE, MEASURE_SIDE), Image.Resampling.LANCZOS)
    data = np.asarray(gray.convert("L"))
    ink = _ink(data)
    edge = max(8, min(data.shape) // 60)
    # The black edge around the paper runs along the glass, not along the text.
    _total, labels = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
    rim = np.zeros(ink.shape, bool)
    rim[:edge] = rim[-edge:] = rim[:, :edge] = rim[:, -edge:] = True
    at_rim = np.zeros(_total, bool)
    at_rim[np.unique(labels[rim])] = True
    at_rim[0] = False
    ink &= ~at_rim[labels] & ~rim
    # Pictures and solid bars say little and have ragged edges.
    solid = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((25, 25), np.uint8))
    ink &= ~cv2.dilate(solid, np.ones((31, 31), np.uint8)).astype(bool)

    height, width = data.shape
    y, x = np.nonzero(ink[:-1] & ~ink[1:])  # Lower edges: baselines and horizontal rules
    flat, flat_sure, _rows = _direction(x - width / 2, y.astype(float))
    y, x = np.nonzero(ink[:, :-1] & ~ink[:, 1:])  # Right edges: vertical rules, or lines of turned text
    upright, upright_sure, rules = _direction(y - height / 2, x.astype(float))
    upright = -upright  # Turning a page clockwise moves the lower end of a vertical rule to the left.
    if flat_sure < 1.5 and upright_sure < 1.5:
        return Tilt()
    # One long line, such as a fold, does not make a table.
    if min(flat_sure, upright_sure) >= 2.2 and rules >= 3 and abs(upright - flat) <= MAX_LEAN:
        return Tilt(round(flat, 2), round(upright - flat, 2))
    return Tilt(round(flat if flat_sure >= upright_sure else upright, 2))


# --- Specks ---------------------------------------------------------------

def _specks(gray: np.ndarray, dpi: float, level: str, whole: bool = True) -> tuple[np.ndarray, int]:
    """Mark the dots that are dirt, and count them."""
    import cv2

    rule = CLEAN_LEVELS[level]
    mm = dpi / 25.4
    ink = _ink(gray, 32).astype(np.uint8)
    total, labels, stats, centers = cv2.connectedComponentsWithStats(ink, connectivity=8)
    if total < 2:
        return np.zeros(gray.shape, bool), 0
    width, height = (stats[:, i].astype(float) for i in (cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
    reach, thin = np.maximum(width, height), np.minimum(width, height)
    # One dot of the scan is always allowed, or a coarse scan could not be cleaned at all.
    small = reach <= max(rule.size * mm, 1.0)
    # Table rules are no letters. A dot next to one is not punctuation.
    lines = (reach > 15 * mm) | ((reach > 4 * mm) & (reach > 12 * thin) & (thin < 0.6 * mm))
    small[0] = lines[0] = False
    x, y = centers[:, 0], centers[:, 1]
    text = ink.copy()
    text[(small | lines)[labels]] = 0
    lone = _lonely(text, labels, x, y, reach, rule, mm)
    if not small.any() and not lone.any():
        return np.zeros(gray.shape, bool), 0
    row = np.clip(y.astype(int), 0, gray.shape[0] - 1)
    column = np.clip(x.astype(int), 0, gray.shape[1] - 1)

    index = np.flatnonzero(small)
    # Dots packed together are a printed photo or a tint.
    cell = 5 * mm
    spots = np.zeros((int(gray.shape[0] / cell) + 1, int(gray.shape[1] / cell) + 1), np.float32)
    np.add.at(spots, ((y[index] / cell).astype(int), (x[index] / cell).astype(int)), 1)
    crowd = cv2.blur(spots, (3, 3), borderType=cv2.BORDER_REFLECT) / 25
    dense = np.zeros(total, bool)
    dense[index] = crowd[(y[index] / cell).astype(int), (x[index] / cell).astype(int)] > rule.dense

    # The type size around a dot: the tallest letter within a few millimetres.
    tall = np.where(small | lines, 0, np.minimum(height, 12 * mm)).astype(np.float32)
    tall[0] = 0
    quarter = cv2.resize(tall[labels], None, fx=0.25, fy=0.25, interpolation=cv2.INTER_NEAREST) if min(gray.shape) > 64 else tall[labels]
    step = gray.shape[0] / quarter.shape[0]
    near = cv2.dilate(quarter, np.ones((max(1, int(4 * mm / step)) | 1, max(1, int(8 * mm / step)) | 1), np.uint8))
    letter = near[np.minimum((row / step).astype(int), near.shape[0] - 1), np.minimum((column / step).astype(int), near.shape[1] - 1)]
    letter = np.maximum(letter, 1.5 * mm)

    beside, above, apart = _around(text, row, column, letter, reach, index, rule.reach)
    if not whole:
        # Some scanners cut a page into strips. The letter next to a dot may be in the next one.
        rim = np.minimum.reduce([row, column, gray.shape[0] - row, gray.shape[1] - column]) < 1.2 * mm
        beside |= rim
    # A full stop is about a seventh as wide as the letters are high. The scan adds a soft rim to it.
    stop = 0.15 * letter
    tiny = (reach + thin) / 2 <= np.maximum(rule.point * stop, 1.0 if rule.point else 0.0)
    dirt = small & ~dense & np.where(tiny, (apart > 0.12 * mm) & (~above | (level == "strong")), ~beside & ~above)
    dirt |= lone
    dirt &= ~_in_a_row(x, y, reach, small | lone, mm)
    # One or two pale dots are only what JPEG leaves around letters. Nobody sees it.
    visible = np.zeros(total, bool)
    visible[np.unique(labels[_ink(gray, 70)])] = True
    dirt &= visible | (stats[:, cv2.CC_STAT_AREA] > 2)
    count = int(dirt.sum())
    return (dirt[labels] if count else np.zeros(gray.shape, bool)), count


def _around(text: np.ndarray, row: np.ndarray, column: np.ndarray, letter: np.ndarray, reach: np.ndarray,
            index: np.ndarray, far: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For each dot: is a letter beside it on the same line, is one right below it, and how far is the nearest."""
    import cv2

    beside, above = np.zeros(row.size, bool), np.zeros(row.size, bool)
    apart = np.full(row.size, 1e6)
    if not text.any():
        return beside, above, apart
    distance = cv2.distanceTransform(1 - (text > 0).astype(np.uint8), cv2.DIST_L2, 3)
    apart[index] = distance[row[index], column[index]] - reach[index] / 2
    # Sums along rows and columns answer "is there any ink in this strip" at once.
    solid = (text > 0).astype(np.uint8)
    table = cv2.integral(solid)
    rows, columns = text.shape

    def ink_in(top: np.ndarray, bottom: np.ndarray, left: np.ndarray, right: np.ndarray) -> np.ndarray:
        t, b = np.clip(top, 0, rows).astype(int), np.clip(bottom, 0, rows).astype(int)
        l, r = np.clip(left, 0, columns).astype(int), np.clip(right, 0, columns).astype(int)
        return table[b, r] - table[t, r] - table[b, l] + table[t, l] > 0

    y, x, size, half = row[index], column[index], letter[index], reach[index] / 2
    slack = np.maximum(half, 1) + 1
    beside[index] = ink_in(y - slack, y + slack + 1, x - far * size, x + far * size)
    # The dots of i and of accents stand over a letter with a small gap.
    above[index] = ink_in(y, y + half + 0.45 * size + 2, x - 0.2 * size, x + 0.2 * size + 1)
    return beside, above, apart


def _lonely(text: np.ndarray, labels: np.ndarray, x: np.ndarray, y: np.ndarray, reach: np.ndarray, rule: _Clean,
            mm: float) -> np.ndarray:
    """Slightly larger spots in an empty part of the page. Nothing that belongs to the text is that far from it."""
    import cv2

    spot = (reach > max(rule.size * mm, 1.0)) & (reach <= rule.lone * mm)
    spot[0] = False
    index = np.flatnonzero(spot)
    if not index.size:
        return spot
    larger = text.copy()
    larger[(reach <= rule.lone * mm)[labels] & (labels > 0)] = 0
    larger[[0, -1]] = larger[:, [0, -1]] = 1
    distance = cv2.distanceTransform(1 - (larger > 0).astype(np.uint8), cv2.DIST_L2, 3)
    far = distance[y[index].astype(int), x[index].astype(int)] >= LONELY * mm
    # Very small print consists of nothing but such spots, close together.
    order = index[np.argsort(x[index])]
    for i, dot in enumerate(order):
        near = order[max(0, i - 60):i + 61]
        together = np.hypot(x[near] - x[dot], y[near] - y[dot]) < LONELY * mm
        if together.sum() > 1:
            spot[dot] = False
    spot[index[~far]] = False
    return spot


def _in_a_row(x: np.ndarray, y: np.ndarray, reach: np.ndarray, small: np.ndarray, mm: float) -> np.ndarray:
    """Dots of an ellipsis, leader dots and dotted rules: three or more alike, evenly spaced, in a row or column."""
    found = np.zeros(small.size, bool)
    index = np.flatnonzero(small & (reach >= 0.12 * mm))
    for along, across in ((x, y), (y, x)):
        # Overlapping bands, so a row on the border of two is still seen whole.
        for shift in (0.0, 0.5):
            if index.size < 3:
                break
            band = np.floor(across[index] / (0.4 * mm) + shift).astype(int)
            order = np.lexsort((along[index], band))
            dots, bands = index[order], band[order]
            gap = np.where(np.diff(bands) == 0, np.diff(along[dots]), 1e9)
            wider, closer = np.maximum(gap[1:], gap[:-1]), np.minimum(gap[1:], gap[:-1])
            even = (wider < 3 * mm) & (wider - closer < 0.25 * np.maximum(wider, 0.4 * mm))
            sizes = reach[dots]
            even &= np.maximum(np.maximum(sizes[2:], sizes[1:-1]), sizes[:-2]) < 1.8 * np.minimum(
                np.minimum(sizes[2:], sizes[1:-1]), sizes[:-2]) + 1
            at = np.flatnonzero(even)
            found[dots[np.concatenate((at, at + 1, at + 2))]] = True
    return found


def _paint_out(picture: Image.Image, dpi: float, level: str, whole: bool = True) -> tuple[Optional[Image.Image], int]:
    """The picture without its specks, or None when there are none."""
    import cv2

    if min(picture.size) < TINY:
        return None, 0
    gray = np.asarray(picture.convert("L"))
    dirt, count = _specks(gray, dpi, level, whole)
    if not count:
        return None, 0
    if picture.mode == "1":
        return Image.fromarray(np.where(dirt, 255, gray).astype(np.uint8)).convert("1", dither=Image.Dither.NONE), count
    # The soft rim of a speck goes with it, but never a dot of what stays.
    rim = cv2.dilate(dirt.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))).astype(bool)
    rim &= ~(_ink(gray, 32) & ~dirt)
    data = np.asarray(picture).copy()
    layers = data[..., None] if data.ndim == 2 else data
    for channel in range(layers.shape[2]):
        plane = layers[..., channel]
        small = cv2.resize(plane, None, fx=0.125, fy=0.125, interpolation=cv2.INTER_AREA)
        paper = cv2.medianBlur(cv2.dilate(small, np.ones((3, 3), np.uint8)), 5)
        paper = cv2.resize(paper, (plane.shape[1], plane.shape[0]), interpolation=cv2.INTER_LINEAR)
        plane[rim] = paper[rim]
    return Image.fromarray(data, picture.mode), count


# --- Black edges ----------------------------------------------------------

def _without_edges(picture: Image.Image, dpi: float, whole: bool = True) -> tuple[Optional[Image.Image], int]:
    """The picture without the black bars of the scanner lid, or None when there are none. Also counts the sides."""
    import cv2

    if min(picture.size) < TINY:
        return None, 0
    mm = dpi / 25.4
    data = np.asarray(picture.convert("L") if picture.mode == "1" else picture).copy()
    layers = data[..., None] if data.ndim == 2 else data
    brightest = layers.max(axis=2)
    light = brightest[::4, ::4]
    paper = float(np.median(light[light >= np.percentile(light, 40)]))
    if paper < 120:
        return None, 0  # A dark page has no black edge that could be told from it.
    # Black or dark gray, never a colored band of the design.
    dark = (brightest < 0.45 * paper) & (np.ptp(layers.astype(np.int16), axis=2) < 40)
    dark = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(bool)
    found = 0
    result = layers.copy()
    for side in range(4):
        if not whole and side % 2:
            continue  # Between the strips of a page a table rule would look the same.
        # Turned so that the side in question is on the left. Views, so writing reaches the picture.
        black, tone, target = (np.rot90(a, side) for a in (dark, brightest, result))
        cut = _edge_depth(black, tone, paper, mm)
        if cut is None:
            continue
        found += 1
        columns = np.arange(int(cut.max()) + 1)
        for start in range(0, cut.size, max(8, int(10 * mm))):
            rows = slice(start, start + max(8, int(10 * mm)))
            if not cut[rows].any():
                continue
            # The paper right beside the bar, which may be tinted or shaded.
            inner = int(cut[rows].max())
            strip = target[rows, inner:inner + max(8, int(5 * mm))].reshape(-1, layers.shape[2])
            bright = strip.max(axis=1) if len(strip) else np.array([])
            keep = strip[bright > 0.75 * paper] if len(strip) else strip
            color = np.median(keep, axis=0) if len(keep) > 20 else np.full(layers.shape[2], paper)
            area = target[rows, :columns.size]
            area[columns[None, :area.shape[1]] < cut[rows][:, None]] = color.astype(np.uint8)
    if not found:
        return None, 0
    image = Image.fromarray(result[..., 0] if data.ndim == 2 else result)
    return (image.point(lambda v: 255 if v > 127 else 0).convert("1") if picture.mode == "1" else image), found


def _edge_depth(black: np.ndarray, tone: np.ndarray, paper: float, mm: float) -> Optional[np.ndarray]:
    """How far the bar on the left reaches into each row, or None when there is no bar."""
    import cv2

    rows, columns = black.shape
    deepest = int(0.15 * columns)
    offset = max(3, int(3 * mm))  # Some scanners leave a white line outside the bar.
    if deepest <= offset:
        return None
    near = black[:, :deepest + 1]
    has = near[:, :offset].any(axis=1)
    first = np.where(has, near[:, :offset].argmax(axis=1), 0)
    inside = near | (np.arange(deepest + 1)[None] < first[:, None])
    end = np.where(inside.all(axis=1), deepest + 1, inside.argmin(axis=1))
    if (end[has] > deepest).sum() > 0.2 * rows:
        return None  # A dark picture that fills the side
    depth = np.where(has & (end <= deepest), end, 0).astype(np.float32)
    # Rules and letters that touch the bar are only narrow gaps in it or peaks on it.
    gaps, peaks = (np.ones((max(3, int(size * mm)) | 1, 1), np.uint8) for size in (1.5, 3.5))
    depth = cv2.morphologyEx(depth[:, None], cv2.MORPH_CLOSE, gaps)
    depth = cv2.morphologyEx(depth, cv2.MORPH_OPEN, peaks)[:, 0].astype(int)
    depth = np.minimum(depth, deepest)
    cut = np.zeros(rows, int)
    shade = cv2.blur(tone[:, :deepest + int(6 * mm)], (3, max(3, int(3 * mm)) | 1))
    edges = np.flatnonzero(np.diff(np.concatenate(([0], (depth > 0).astype(int), [0]))))
    for start, stop in zip(edges[::2], edges[1::2]):
        if stop - start < max(0.2 * rows, 25 * mm):
            continue
        thick = float(np.median(depth[start:stop] - first[start:stop]))
        # The outer rule of a table can lie close to the edge. A bar touches it or is much thicker.
        if np.median(first[start:stop]) > 2 and thick < 1.5 * mm:
            continue
        # The soft shadow beside the bar goes too.
        steps = shade[start:stop] < paper - 16
        steps[np.arange(steps.shape[1])[None] < depth[start:stop, None]] = True
        limit = np.where(steps.all(axis=1), steps.shape[1], steps.argmin(axis=1))
        cut[start:stop] = np.minimum(limit, depth[start:stop] + int(4 * mm)) + max(1, int(0.4 * mm))
    return cut if cut.any() else None


# --- White paper ----------------------------------------------------------

def _whitened(picture: Image.Image, dpi: float) -> Optional[Image.Image]:
    """Yellowed, gray or unevenly lit paper turned white, or None when it is white or no paper can be told.

    Every color is divided by that of the paper around it, so ink, stamps and signatures keep theirs."""
    import cv2

    if picture.mode == "1" or min(picture.size) < TINY:
        return None
    data = np.asarray(picture)
    layers = data[..., None] if data.ndim == 2 else data
    mm = dpi / 25.4
    shrink = max(1, min(round(0.5 * mm), min(data.shape[:2]) // 8))
    small = cv2.resize(data, None, fx=1 / shrink, fy=1 / shrink, interpolation=cv2.INTER_AREA).astype(np.float32)
    small = small.reshape(*small.shape[:2], -1)
    tone = small.min(axis=2)
    # The paper is the most common light color.
    counts = np.bincount(tone[tone > 110].astype(int).ravel(), minlength=257)
    if not counts.any():
        return None
    level = int(np.convolve(counts, np.ones(9), "same").argmax())
    paper = np.median(small[np.abs(tone - level) <= 6], axis=0)
    part = small / paper
    like = (part.min(axis=2) > 0.72) & (np.ptp(part, axis=2) < 0.12)
    if like.mean() < 0.35:
        return None  # A photo or a page in color
    noise = float(np.median(np.abs(layers[::3, ::3].min(axis=2).astype(np.float32)[
        np.abs(layers[::3, ::3].min(axis=2).astype(np.float32) - level) <= 25] - level))) * 1.5
    # Letters are thinner than this window, so only paper and larger areas remain.
    size = max(3, int(3.5 * mm / shrink)) | 1
    light = np.dstack([cv2.dilate(small[..., i], np.ones((size, size), np.uint8)) for i in range(small.shape[2])])
    steps = light / paper
    like = (steps.min(axis=2) > 0.6) & (np.ptp(steps, axis=2) < 0.12)
    # A light gray looks white alone, and gray beside a page that was turned white.
    if paper.min() >= 250 and float((steps.min(axis=2)[like] < 0.96).mean()) < 0.05:
        return None  # White already, without shadows

    def around(mask: np.ndarray, reach: float) -> np.ndarray:
        """The paper color near each place, read only from where paper is visible."""
        sigma = reach * mm / shrink
        weight = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), sigma)
        result = np.empty_like(light)
        for i in range(light.shape[2]):
            total = cv2.GaussianBlur(light[..., i] * mask, (0, 0), sigma)
            # A little of the overall color fills places without any paper.
            result[..., i] = (total + 0.02 * paper[i]) / (weight + 0.02)
        return result

    wide = around(like, 20)
    # A tinted table cell is darker than the paper around it. It is no shadow and stays tinted.
    shadow = like & ((light / wide).min(axis=2) > 0.94)
    local = around(shadow, 7)
    white = float(np.clip(1 - 3.2 * noise / max(level, 1), 0.92, 0.985))
    result = np.empty_like(layers)
    for i in range(layers.shape[2]):
        base = cv2.resize(np.clip(local[..., i], 40, 255), (data.shape[1], data.shape[0]), interpolation=cv2.INTER_LINEAR)
        result[..., i] = cv2.divide(layers[..., i], base.astype(np.uint8), scale=255 / white)
    return Image.fromarray(result[..., 0] if data.ndim == 2 else result)


# --- PDF ------------------------------------------------------------------

def _placed_images(page: pikepdf.Page) -> list[tuple[Any, float, float]]:
    """Pictures of a page with the size at which they are drawn, in points."""
    found: list[tuple[Any, float, float]] = []

    def walk(owner: Any, resources: Any, matrix: pikepdf.Matrix, depth: int) -> None:
        objects = resources.get("/XObject", {}) if resources is not None else {}
        stack = []
        for item in pikepdf.parse_content_stream(owner, "q Q cm Do"):
            operator = str(item.operator)
            if operator == "q":
                stack.append(matrix)
            elif operator == "Q":
                matrix = stack.pop() if stack else matrix
            elif operator == "cm":
                matrix = pikepdf.Matrix(*(float(v) for v in item.operands)) @ matrix
            elif str(item.operands[0]) in objects:
                target = objects[str(item.operands[0])]
                if target.get("/Subtype") == "/Image":
                    found.append((target, math.hypot(matrix.a, matrix.b), math.hypot(matrix.c, matrix.d)))
                elif target.get("/Subtype") == "/Form" and depth < 5:
                    inner = pikepdf.Matrix(*(float(v) for v in target.Matrix)) if "/Matrix" in target else pikepdf.Matrix()
                    walk(target, target.get("/Resources", resources), inner @ matrix, depth + 1)

    walk(page, page.resources, pikepdf.Matrix(), 0)
    return found


def _drawn(obj: Any) -> Image.Image:
    """The picture dot for dot as it appears on white paper, whatever its compression."""
    width, height = int(obj.Width), int(obj.Height)
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(width, height))
        page = pdf.pages[0]
        page.obj["/Resources"] = pikepdf.Dictionary(XObject=pikepdf.Dictionary(P=pdf.copy_foreign(obj)))
        page.obj["/Contents"] = pdf.make_stream(f"0 g {width} 0 0 {height} 0 0 cm /P Do".encode())
        buf = io.BytesIO()
        pdf.save(buf)
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(buf.getvalue())
        try:
            page = doc[0]
            try:
                bitmap = page.render(scale=1)
                try:
                    return bitmap.to_pil().convert("RGB")
                finally:
                    bitmap.close()
            finally:
                page.close()
        finally:
            doc.close()


def _clean_picture(pdf: pikepdf.Pdf, obj: Any, dpi: float, level: str, whole: bool, edges: bool,
                   white: bool) -> tuple[int, int, int]:
    """Clean one picture in place. Returns the number of specks and black edges, and whether its paper became white."""
    if isinstance(obj.get("/Mask"), pikepdf.Array):
        return 0, 0, 0
    stencil = bool(obj.get("/ImageMask", False))
    bits = 1 if stencil else int(obj.get("/BitsPerComponent", 8))
    picture = None
    if not stencil:
        try:
            picture = pikepdf.PdfImage(obj).as_pil_image()
            if picture.mode not in ("1", "L", "RGB") or "/Decode" in obj:
                picture = None
        except Exception:
            picture = None
    if picture is None:
        picture = _drawn(obj)
        channels = np.asarray(picture)
        if bits == 1:
            picture = picture.convert("L").point(lambda v: 255 if v > 127 else 0).convert("1")
        elif not (np.ptp(channels, axis=2) > 6).any():
            picture = picture.convert("L")
    cleaned, count, sides = None, 0, 0
    if edges:
        cleaned, sides = _without_edges(picture, dpi, whole)
    bleached = _whitened(cleaned or picture, dpi) if white and not stencil else None
    cleaned = bleached or cleaned
    if level:
        spotless, count = _paint_out(cleaned or picture, dpi, level, whole)
        cleaned = spotless or cleaned
    if cleaned is None:
        return 0, 0, 0
    names = str(obj.get("/Filter"))
    lossy = "DCT" in names or "JPX" in names
    stream = _color_stream(pdf, cleaned, lossy) if cleaned.mode == "RGB" else _image_stream(pdf, cleaned, jpeg=lossy)
    obj.write(stream.read_raw_bytes(), filter=stream["/Filter"], decode_parms=stream.get("/DecodeParms"))
    for key in ("/Width", "/Height", "/BitsPerComponent") + (() if stencil else ("/ColorSpace",)):
        obj[key] = stream[key]
    for key in ("/Decode", "/SMaskInData", "/Intent"):
        if key in obj:
            del obj[key]
    return count, sides, int(bleached is not None)


def _color_stream(pdf: pikepdf.Pdf, image: Image.Image, lossy: bool) -> pikepdf.Stream:
    stream = pdf.make_stream(b"")
    if lossy:
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=93, subsampling=0, optimize=True)
        stream.write(buf.getvalue(), filter=Name.DCTDecode)
    else:
        stream = _png_stream(pdf, image)
        stream["/DecodeParms"]["/Colors"] = 3
    stream["/Width"], stream["/Height"] = image.width, image.height
    stream["/ColorSpace"], stream["/BitsPerComponent"] = Name.DeviceRGB, 8
    return stream


def _turn_matrix(tilt: Tilt, center: tuple[float, float]) -> pikepdf.Matrix:
    """Takes tilted page content (y upwards) back to straight, around the middle of the page."""
    a, v = math.radians(tilt.angle), math.radians(tilt.angle + tilt.lean)
    # Where straight unit steps ended up in the scan. Clockwise on the screen is negative with y upwards.
    h, u = (math.cos(a), -math.sin(a)), (math.sin(v), math.cos(v))
    det = h[0] * u[1] - h[1] * u[0]
    m = (u[1] / det, -h[1] / det, -u[0] / det, h[0] / det)
    x, y = center
    return pikepdf.Matrix(*m, x - m[0] * x - m[2] * y, y - m[1] * x - m[3] * y)


def _straighten_page(pdf: pikepdf.Pdf, page: pikepdf.Page, tilt: Tilt, box: tuple[float, float, float, float],
                     paper: Optional[tuple[int, ...]]) -> None:
    x0, y0, x1, y1 = box
    matrix = _turn_matrix(tilt, ((x0 + x1) / 2, (y0 + y1) / 2))
    numbers = " ".join(f"{v:.7f}" for v in matrix.shorthand)
    start = b"q\n"
    if paper and min(paper) < 252:
        # The corners that turn into view get the color of the paper.
        start += (" ".join(f"{v / 255:.4f}" for v in paper) + f" rg {x0:.3f} {y0:.3f} {x1 - x0:.3f} {y1 - y0:.3f} re f 0 g\n").encode()
    start += f"{numbers} cm\nq\n".encode()
    # Unbalanced q and Q of the original must not reach outside.
    depth = lowest = 0
    for item in pikepdf.parse_content_stream(page, "q Q"):
        depth += 1 if str(item.operator) == "q" else -1
        lowest = min(lowest, depth)
    page.contents_add(pdf.make_stream(b"q\n" * -lowest + start) if lowest else pdf.make_stream(start), prepend=True)
    page.contents_add(pdf.make_stream(b"\n" + b"Q\n" * (max(0, depth - lowest) + 2)), prepend=False)
    for annot in page.obj.get("/Annots", []):
        try:
            for key in ("/QuadPoints", "/Rect"):
                if key not in annot:
                    continue
                values = [float(v) for v in annot[key]]
                points = [matrix.transform((values[i], values[i + 1])) for i in range(0, len(values), 2)]
                if key == "/Rect":  # Keep its size and move it along with what it belongs to.
                    middle = matrix.transform(((values[0] + values[2]) / 2, (values[1] + values[3]) / 2))
                    half = abs(values[2] - values[0]) / 2, abs(values[3] - values[1]) / 2
                    points = [(middle[0] - half[0], middle[1] - half[1]), (middle[0] + half[0], middle[1] + half[1])]
                annot[key] = pikepdf.Array([round(v, 3) for point in points for v in point])
        except Exception:
            continue


def _paper_color(picture: Image.Image) -> tuple[int, ...]:
    data = np.asarray(picture.convert("RGB").reduce(4)).reshape(-1, 3)
    light = data[data.min(axis=1) >= np.percentile(data.min(axis=1), 40)]
    return tuple(int(v) for v in np.median(light, axis=0))


def measure_page(path: str | Path, index: int = 0) -> Tilt:
    with _open_pikepdf(path) as pdf:
        if STRAIGHT in pdf.pages[index].obj:
            return Tilt()
    renderer = _Renderer(Path(path).read_bytes(), forms=False)
    try:
        return measure_tilt(renderer.draw(index, longest=MEASURE_SIDE, gray=True))
    finally:
        renderer.close()


def fix_scan_pdf(
    input_path: str | Path,
    output_path: str | Path,
    *,
    straighten: bool = True,
    angle: Optional[float] = None,
    clean: str = "",
    edges: bool = False,
    white: bool = False,
    pages: Optional[Sequence[int]] = None,
    tilts: Optional[dict[int, Tilt]] = None,
    password: Optional[str] = None,
    progress: Optional[Callable[[float, int], None]] = None,
) -> dict[str, Any]:
    """Straighten and clean the chosen pages (0-based, all by default) and report what was found on each.

    `angle` replaces the measured tilt, and `tilts` holds what is already known by page index. `progress` receives the finished share and the number of pages."""
    check_scan_options(straighten, angle, clean, edges, white)
    with _open_pikepdf(input_path, password) as pdf:
        wanted = range(len(pdf.pages)) if pages is None else sorted(set(pages))
        if not wanted or wanted[0] < 0 or wanted[-1] >= len(pdf.pages):
            raise PDFEngineError("請選擇要修正的頁面。")
        plain = io.BytesIO()
        pdf.save(plain)
        renderer = _Renderer(plain.getvalue(), forms=False)
        found: list[dict[str, Any]] = []
        done: dict[tuple[int, int], tuple[int, int, int]] = {}  # A picture used on several pages is cleaned once.
        try:
            for number, index in enumerate(wanted):
                if progress:
                    progress(number / len(wanted), len(wanted))
                page = pdf.pages[index]
                box = _visible_box(page)
                result: dict[str, Any] = {"page": index + 1, "angle": 0.0, "lean": 0.0, "specks": 0, "edges": 0, "white": 0, "scan": False}
                placed = []
                try:
                    placed = _placed_images(page)
                except Exception:
                    pass  # Content that cannot be read is still straightened as a whole.
                size = (box[2] - box[0]) * (box[3] - box[1])
                result["scan"] = sum(w * h for _obj, w, h in placed) >= 0.5 * size
                if (clean or edges or white) and result["scan"]:
                    for obj, width, height in placed:
                        key = obj.objgen
                        if key not in done:
                            done[key] = 0, 0, 0
                            if width * height >= 0.02 * size and width > 1:
                                whole = width >= 0.8 * (box[2] - box[0]) and height >= 0.8 * (box[3] - box[1])
                                turned = height >= 0.8 * (box[2] - box[0]) and width >= 0.8 * (box[3] - box[1])
                                done[key] = _clean_picture(pdf, obj, int(obj.Width) / width * 72, clean, whole or turned, edges, white)
                        result["specks"] += done[key][0]
                        result["edges"] += done[key][1]
                        result["white"] += done[key][2]
                if straighten:
                    result["done_before"] = angle is None and STRAIGHT in page.obj
                    if result["done_before"]:
                        tilt = Tilt()  # Measuring again would only find what the screen rounds.
                    elif angle is None:
                        tilt = (tilts or {}).get(index) or measure_tilt(renderer.draw(index, longest=MEASURE_SIDE, gray=True))
                    else:
                        tilt = Tilt(float(angle))
                    if tilt.needed:
                        paper = _paper_color(renderer.draw(index, longest=600)) if result["scan"] and not result["white"] else None
                        _straighten_page(pdf, page, tilt, box, paper)
                        result["angle"], result["lean"] = tilt.angle, tilt.lean
                        if angle is None:
                            page.obj[STRAIGHT] = True
                        elif STRAIGHT in page.obj:
                            del page.obj[STRAIGHT]
                found.append(result)
        finally:
            renderer.close()
        if progress:
            progress(1.0, len(wanted))
        pdf.save(str(output_path), compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return {
        "pages": len(found),
        "found": found,
        "straightened": sum(bool(r["angle"] or r["lean"]) for r in found),
        "cleaned": sum(bool(r["specks"]) for r in found),
        "specks": sum(r["specks"] for r in found),
        "edged": sum(bool(r["edges"]) for r in found),
        "whitened": sum(bool(r["white"]) for r in found),
        "not_scans": sum(not r["scan"] for r in found),
        "size_bytes": Path(output_path).stat().st_size,
    }


def fix_scan_image(
    input_path: str | Path,
    output_base: str | Path,
    *,
    straighten: bool = True,
    angle: Optional[float] = None,
    clean: str = "",
    edges: bool = False,
    white: bool = False,
    tilt: Optional[Tilt] = None,
) -> tuple[Path, dict[str, Any]]:
    """The same for a picture file, at its full size. The returned path carries the fitting extension.

    `tilt` is what a single picture was already measured to have."""
    check_scan_options(straighten, angle, clean, edges, white)
    source = Path(input_path)
    if source.suffix.lower() not in IMAGE_EXTS:
        raise PDFEngineError(f"不支援的圖片格式：{source.name}")
    frames: list[Image.Image] = []
    summary: dict[str, Any] = {"angle": 0.0, "lean": 0.0, "specks": 0, "edges": 0, "white": 0}
    try:
        with Image.open(source) as image:
            multi = image.format == "TIFF" and getattr(image, "n_frames", 1) > 1
            jpeg = image.format in ("JPEG", "MPO")
            info = image.info.get("dpi")
            for index in range(image.n_frames if multi else 1):
                image.seek(index)
                frame = ImageOps.exif_transpose(image.copy())
                if frame.mode in ("RGBA", "LA", "PA") or "transparency" in frame.info:
                    rgba = frame.convert("RGBA")
                    flat = Image.new("RGB", rgba.size, (255, 255, 255))
                    flat.paste(rgba, mask=rgba.getchannel("A"))
                    frame = flat
                elif frame.mode not in ("1", "L", "RGB"):
                    frame = frame.convert("L" if frame.mode.startswith("I") else "RGB")
                # Files often claim 72 or 96 dpi. A page is about 29 cm long, which is a better guess.
                dpi = float(info[1]) if info and float(info[1]) >= 120 else max(frame.size) / 11.7
                if edges:
                    cleaned, sides = _without_edges(frame, dpi)
                    frame = cleaned or frame
                    summary["edges"] += sides
                if white:
                    bleached = _whitened(frame, dpi)
                    frame = bleached or frame
                    summary["white"] += bleached is not None
                if clean:
                    cleaned, count = _paint_out(frame, dpi, clean)
                    frame = cleaned or frame
                    summary["specks"] += count
                if straighten:
                    own = Tilt(float(angle)) if angle is not None else tilt or measure_tilt(frame.convert("L"))
                    if own.needed:
                        frame = _turn_picture(frame, own)
                        if abs(own.angle) + abs(own.lean) > abs(summary["angle"]) + abs(summary["lean"]):
                            summary["angle"], summary["lean"] = own.angle, own.lean
                frames.append(frame)
    except PDFEngineError:
        raise
    except Exception as exc:
        raise PDFEngineError(f"無法讀取圖片「{source.name}」：格式不支援或檔案已損壞。") from exc
    options: dict[str, Any] = {}
    if info and all(math.isfinite(float(v)) and float(v) > 1 for v in info):
        options["dpi"] = (float(info[0]), float(info[1]))
    base = Path(output_base)
    if multi:
        target = base.with_name(base.name + ".tif")
        frames[0].save(target, save_all=True, append_images=frames[1:],
                       compression="group4" if all(f.mode == "1" for f in frames) else "tiff_deflate", **options)
    elif jpeg:
        target = base.with_name(base.name + ".jpg")
        frames[0].save(target, quality=95, subsampling=0, **options)
    else:
        target = base.with_name(base.name + ".png")
        frames[0].save(target, optimize=True, **options)
    return target, summary


# --- One page for a preview -------------------------------------------------

class Recent:
    """The latest results of a slow step, oldest out first."""

    def __init__(self, count: int, size: int):
        self._items: OrderedDict[Any, Any] = OrderedDict()
        self._lock = threading.Lock()
        self._count, self._size = count, size

    def get(self, key: Any) -> Any:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
            return self._items.get(key)

    def keep(self, key: Any, value: Any) -> Any:
        with self._lock:
            self._items[key] = value
            weight = lambda: sum(len(v[0]) for v in self._items.values() if isinstance(v[0], bytes))
            while len(self._items) > self._count or (len(self._items) > 1 and weight() > self._size):
                self._items.popitem(last=False)
        return value


def scan_page(known: Recent, key: Any, page: Path, folder: Path, options: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    """The first page of a PDF, or a picture file, as the tool would leave it, and what was found on it.

    Turning and cleaning are each worked out once per page, so changing one does not repeat the other."""
    straighten, angle = options.get("straighten"), options.get("angle")
    cleaning = {name: options.get(name) or ("" if name == "clean" else False) for name in ("clean", "edges", "white")}
    picture = page.suffix.lower() in IMAGE_EXTS
    found: dict[str, Any] = {}

    def fix(source: Path, name: str, **chosen: Any) -> tuple[Path, dict[str, Any]]:
        if picture:
            made, summary = fix_scan_image(source, folder / name, **chosen)
            return made, {**summary, "scan": True, "done_before": False}
        made = folder / f"{name}.pdf"
        tilt = chosen.pop("tilt", None)
        return made, fix_scan_pdf(source, made, tilts={0: tilt} if tilt else None, **chosen)["found"][0]

    tilt = None
    if straighten and angle is None:
        tilt = known.get(("tilt", key))
        if tilt is None:
            if not picture:
                tilt = known.keep(("tilt", key), measure_page(page))
            elif page.suffix.lower() not in (".tif", ".tiff"):  # These can hold several pages, each with its own tilt.
                with Image.open(page) as image:
                    tilt = known.keep(("tilt", key), measure_tilt(ImageOps.exif_transpose(image).convert("L")))
    if any(cleaning.values()):
        name = ("clean", *cleaning.values(), key)
        ready = known.get(name)
        if not ready:
            made, summary = fix(page, "clean", straighten=False, **cleaning)
            ready = known.keep(name, (made.read_bytes(), summary, made.suffix))
        page = folder / f"ready{ready[2]}"
        page.write_bytes(ready[0])
        found.update(ready[1])
    if straighten:
        page, turned = fix(page, "turned", angle=angle, tilt=tilt)
        found = {**turned, **{name: found.get(name, 0) for name in ("specks", "edges", "white")}}
    return page, found


def _turn_picture(picture: Image.Image, tilt: Tilt) -> Image.Image:
    # Every dot of the straight picture looks up its place in the tilted one.
    a, v = math.radians(tilt.angle), math.radians(tilt.angle + tilt.lean)
    m = (math.cos(a), -math.sin(v), math.sin(a), math.cos(v))
    x, y = picture.width / 2, picture.height / 2
    data = (m[0], m[1], x - m[0] * x - m[1] * y, m[2], m[3], y - m[2] * x - m[3] * y)
    single = picture.mode == "1"
    paper = _paper_color(picture)
    source = picture.convert("L") if single else picture
    turned = source.transform(picture.size, Image.Transform.AFFINE, data, Image.Resampling.BICUBIC,
                              fillcolor=paper if picture.mode == "RGB" else 255 if single else round(sum(paper) / 3))
    return turned.point(lambda value: 255 if value > 127 else 0).convert("1") if single else turned
