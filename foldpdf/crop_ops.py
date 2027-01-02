"""How much of the paper around the content of pages can be cut off"""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pypdfium2 as pdfium
from PIL import Image

from .compare_ops import _picture_share
from .page_turn import seen_from
from .pdf_engine import _PDFIUM_LOCK, PDFEngineError
from .scan_ops import _without_edges

DPI = 100
MM = DPI / 25.4
SIDES = ("top", "right", "bottom", "left")
STEP = 0.5  # Millimetres
LEAST = 13.0  # As much of a page has to remain, see crop_pdf_pages()


def _picture_of(page: pdfium.PdfPage) -> np.ndarray:
    # A drawing of several metres is looked at less closely.
    scale = min(DPI / 72, 3000 / max(page.get_size()))
    with closing(page.render(scale=scale)) as bitmap:
        return np.asarray(bitmap.to_pil().convert("RGB")).copy()


Placed = tuple[int, int, int, int, int]


def _placed(page: pdfium.PdfPage, shape: tuple[int, ...]) -> list[Placed]:
    """Left, top, right and bottom of the pictures on a page, and the size of a JPEG block, in dots of the page as drawn"""
    bounds = page.get_bbox()
    seen, (wide, tall) = seen_from(bounds, page.get_rotation()), page.get_size()
    found = []
    for item in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE], max_depth=2):
        if item.level:
            continue
        left, bottom, right, top = item.get_bounds()
        (ax, ay), (bx, by) = seen(left, bottom), seen(right, top)
        xs, ys = (sorted((ax / wide, bx / wide)), sorted((ay / tall, by / tall)))
        box = [round(min(1, max(0, at)) * size) for at, size in zip((xs[0], ys[0], xs[1], ys[1]), (shape[1], shape[0]) * 2)]
        if min(box[2] - box[0], box[3] - box[1]) > 10 * MM:
            found.append((*box, math.ceil(8 * max(box[2] - box[0], box[3] - box[1]) / max(1, *item.get_px_size()))))
    return found


RIM = 3  # Dots. Where a picture ends, its last line lies between two dots and is wider than it was.


def _without_rims(ink: np.ndarray, away: np.ndarray, placed: Sequence[Placed]) -> None:
    """Pictures often end in a thin line that came with making them smaller. It is no content, unless it runs all around."""
    for left, top, right, bottom, block in placed:
        area = slice(max(0, top - 2), bottom + 2), slice(max(0, left - 2), right + 2)  # Drawn a dot aside at times
        marked, pale = ink[area], away[area] <= 40
        wide = min(int(2.6 * MM), max(RIM + 2, math.ceil(2.5 * block / 8) + 3))  # Up to two dots of the picture itself
        inner = marked.copy()
        # A line that was saved as JPEG leaves pale traces in the blocks that it is in.
        deep = min(wide + block, *(length // 4 for length in marked.shape))
        for side in range(4):
            np.rot90(inner, side)[:, :wide] = 0
            near = np.rot90(inner, side)[:, :deep]
            near[np.rot90(pale, side)[:, :deep]] = 0
        cleared, lines = [], 0
        for side in range(4):
            # Turned so that the side in question is on the left. Views, so clearing reaches the page.
            part = np.rot90(marked, side)
            edge = part[:, :wide]
            # Whatever goes on inside is a part of the picture.
            alone = ~np.rot90(inner, side)[:, wide:deep + RIM].any(axis=1)
            if alone.mean() > 0.3 and edge[alone].any(axis=1).mean() > 0.8:
                lines += 1
                cleared.append((part[:, :deep], alone))
        if lines < 4:
            for traces, alone in cleared:
                traces[alone] = 0


def _without_dust(ink: np.ndarray, away: np.ndarray) -> np.ndarray:
    """Without pale dots that stand alone. A single one that JPEG left in a corner would keep the whole side.

    What is dark stays however small it is, and so do pale dots that make up a line or an area.
    """
    import cv2

    near = 5  # Dots. Closer ones belong together.
    _, labels, stats, _ = cv2.connectedComponentsWithStats(
        cv2.dilate(ink.astype(np.uint8), np.ones((2 * near + 1,) * 2, np.uint8)), connectivity=8)
    small = stats[:, [cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT]].max(axis=1) - 2 * near < 1.2 * MM
    small[np.unique(labels[away > 40])] = False
    return ink & ~small[labels]


def _grounds(picture: np.ndarray, paper: np.ndarray, placed: Sequence[Placed]) -> np.ndarray:
    """How far every dot is from what it lies on: the paper, or the plain and nearly white ground of a picture"""
    away = np.abs(picture.astype(np.int16) - paper).max(axis=2)
    for left, top, right, bottom, _ in placed:
        part = picture[top:bottom, left:right].astype(np.int16)
        wide = max(RIM + 2, int(2 * MM))
        band = np.concatenate([side.reshape(-1, 3) for side in (
            part[RIM:wide, RIM:-RIM], part[-wide:-RIM, RIM:-RIM], part[RIM:-RIM, RIM:wide], part[RIM:-RIM, -wide:-RIM])])
        ground = np.median(band, axis=0)
        # On a dark page a pale picture is content, and not a part of the paper.
        if ground.min() >= 225 and np.abs(ground - paper).max() <= 30 and (np.abs(band - ground).max(axis=1) <= 8).mean() > 0.6:
            own = np.abs(part - ground).max(axis=2)
            away[top:bottom, left:right] = np.minimum(own, away[top:bottom, left:right])
    return away


def _blank(picture: np.ndarray, scanned: bool, placed: Sequence[Placed] = ()) -> Optional[tuple[dict[str, float], dict[str, float]]]:
    """How many dots at each side are without content, and how many of them are the black bar of a scanner. None for an empty page"""
    import cv2

    bars = dict.fromkeys(SIDES, 0.0)
    height, width = picture.shape[:2]
    gone = None
    if scanned:
        cleaned, _ = _without_edges(Image.fromarray(picture), DPI)
        if cleaned is not None:
            whitened = np.asarray(cleaned)
            gone = np.abs(whitened.astype(np.int16) - picture).max(axis=2) > 60
            # Each bar runs along one side. What is gone near a corner belongs to both.
            near = {"left": gone[:, :width // 4].mean(axis=0), "right": gone[:, -(width // 4):][:, ::-1].mean(axis=0),
                    "top": gone[:height // 4].mean(axis=1), "bottom": gone[-(height // 4):][::-1].mean(axis=1)}
            for side, share in near.items():
                deep = np.flatnonzero(share > 0.05)
                bars[side] = float(deep[-1] + 1) if deep.size else 0.0
            picture = whitened
    light = picture.reshape(-1, 3)[::7]
    # The color that covers most of the page is the paper, also when it is not white.
    paper = np.array([np.bincount(light[:, band] >> 2).argmax() * 4 + 2 for band in range(3)])
    away = _grounds(picture, paper, placed)
    if scanned:
        # Paper is uneven there and has specks. Only what is darker and larger counts.
        ink = cv2.morphologyEx((away > 70).astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        if gone is not None:
            ink[cv2.dilate(gone.astype(np.uint8), np.ones((11, 11), np.uint8)) > 0] = 0  # The soft rim of a bar
            top, right, bottom, left = (int(bars[side]) + 5 if bars[side] else 0 for side in SIDES)
            for rows in (slice(0, top), slice(height - bottom, height)):  # Where two bars meet
                ink[rows, :left] = ink[rows, width - right:] = 0
        _without_rims(ink, away, placed)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(ink, np.ones((5, 5), np.uint8)), connectivity=8)
        small = stats[:, [cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT]].max(axis=1) - 4 < 1.2 * MM
        ink[small[labels]] = 0
        ink = ink.astype(bool)
    else:
        ink = away > 10  # A thin or pale line of a drawing is content too.
        _without_rims(ink, away, placed)
        ink = _without_dust(ink, away)
    rows, columns = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not rows.size:
        return None
    return {"top": float(rows[0]), "bottom": float(height - 1 - rows[-1]), "left": float(columns[0]), "right": float(width - 1 - columns[-1])}, bars


def find_margins(path: str | Path, page_indices: Optional[Sequence[int]] = None, *, keep_mm: float = 5.0,
                 progress: Optional[Callable[[float, int], None]] = None) -> dict[str, Any]:
    """The largest margins that take nothing away from any of the pages, in millimetres as the pages are seen

    keep_mm of paper stay around the content. A black bar of the scanner is cut off even where less than that remains.
    "each" has the margins of every single page that has content, for pages that are cropped one by one.
    """
    keep = min(50.0, max(0.0, float(keep_mm)))
    found: dict[str, float] = {}
    looked = blank = 0
    bars = False
    each: list[dict[str, float]] = []
    with _PDFIUM_LOCK:
        with closing(pdfium.PdfDocument(str(path))) as doc:
            total = len(doc)
    wanted = list(range(total)) if page_indices is None else sorted(set(page_indices))
    if not wanted or wanted[0] < 0 or wanted[-1] >= total:
        raise PDFEngineError(f"頁碼超出範圍（1–{total}）。")
    for number, index in enumerate(wanted):
        if progress:
            progress(number / len(wanted), len(wanted))
        # Other pages can be drawn on the screen in between.
        with _PDFIUM_LOCK, closing(pdfium.PdfDocument(str(path))) as doc, closing(doc[index]) as page:
            picture = _picture_of(page)
            size = [max(1.0, length) / 72 * 25.4 for length in page.get_size()]
            per_mm = picture.shape[1] / size[0]
            scanned = _picture_share(page) > 0.6
            placed = _placed(page, picture.shape)
        seen = _blank(picture, scanned, placed)
        looked += 1
        if seen is None:
            blank += 1
            continue
        empty, bar = seen
        own: dict[str, float] = {}
        for side in SIDES:
            free, black = empty[side] / per_mm, bar[side] / per_mm
            margin = max(0.0, free - keep)
            if black:
                bars = True
                margin = max(margin, min(black + STEP, free))
            own[side] = margin
        # A page with a single word on it stays large enough to be a page.
        for first, second, length in (("left", "right", size[0]), ("top", "bottom", size[1])):
            over = own[first] + own[second] - max(0.0, length - LEAST)
            if over > 0:
                less = min(own[first], max(over / 2, over - own[second]))
                own[first] -= less
                own[second] = max(0.0, own[second] - (over - less))
        for side in SIDES:
            own[side] = math.floor(own[side] / STEP) * STEP
            found[side] = min(own[side], found.get(side, own[side]))
        each.append({"page": index + 1, **own})
    if not found:
        raise PDFEngineError("這些頁面是空白的，沒有內容可以判斷邊界。")
    return {**found, "each": each, "pages": looked, "blank": blank, "bars": bars}
