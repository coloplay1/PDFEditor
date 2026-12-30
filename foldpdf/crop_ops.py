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
from .pdf_engine import _PDFIUM_LOCK, PDFEngineError
from .scan_ops import _without_edges

DPI = 100
MM = DPI / 25.4
SIDES = ("top", "right", "bottom", "left")
STEP = 0.5  # Millimetres


def _picture_of(page: pdfium.PdfPage) -> np.ndarray:
    # A drawing of several metres is looked at less closely.
    scale = min(DPI / 72, 3000 / max(page.get_size()))
    with closing(page.render(scale=scale)) as bitmap:
        return np.asarray(bitmap.to_pil().convert("RGB")).copy()


def _blank(picture: np.ndarray, scanned: bool) -> Optional[tuple[dict[str, float], dict[str, float]]]:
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
    away = np.abs(picture.astype(np.int16) - paper).max(axis=2)
    if scanned:
        # Paper is uneven there and has specks. Only what is darker and larger counts.
        ink = cv2.morphologyEx((away > 70).astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        if gone is not None:
            ink[cv2.dilate(gone.astype(np.uint8), np.ones((11, 11), np.uint8)) > 0] = 0  # The soft rim of a bar
            top, right, bottom, left = (int(bars[side]) + 5 if bars[side] else 0 for side in SIDES)
            for rows in (slice(0, top), slice(height - bottom, height)):  # Where two bars meet
                ink[rows, :left] = ink[rows, width - right:] = 0
        _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(ink, np.ones((5, 5), np.uint8)), connectivity=8)
        small = stats[:, [cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT]].max(axis=1) - 4 < 1.2 * MM
        ink[small[labels]] = 0
        ink = ink.astype(bool)
    else:
        ink = away > 10  # A thin or pale line of a drawing is content too.
    rows, columns = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not rows.size:
        return None
    return {"top": float(rows[0]), "bottom": float(height - 1 - rows[-1]), "left": float(columns[0]), "right": float(width - 1 - columns[-1])}, bars


def find_margins(path: str | Path, page_indices: Optional[Sequence[int]] = None, *, keep_mm: float = 5.0,
                 progress: Optional[Callable[[float, int], None]] = None) -> dict[str, Any]:
    """The largest margins that take nothing away from any of the pages, in millimetres as the pages are seen

    keep_mm of paper stay around the content. A black bar of the scanner is cut off even where less than that remains.
    """
    keep = min(50.0, max(0.0, float(keep_mm)))
    found: dict[str, tuple[float, int]] = {}
    looked = blank = 0
    bars = False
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
            picture, per_mm = _picture_of(page), 0.0
            per_mm = picture.shape[1] / (max(1.0, page.get_size()[0]) / 72 * 25.4)
            scanned = _picture_share(page) > 0.6
        seen = _blank(picture, scanned)
        looked += 1
        if seen is None:
            blank += 1
            continue
        empty, bar = seen
        for side in SIDES:
            free, black = empty[side] / per_mm, bar[side] / per_mm
            margin = max(0.0, free - keep)
            if black:
                bars = True
                margin = max(margin, min(black + STEP, free))
            if side not in found or margin < found[side][0]:
                found[side] = (margin, index + 1)
    if not found:
        raise PDFEngineError("這些頁面是空白的，沒有內容可以判斷邊界。")
    return {**{side: math.floor(found[side][0] / STEP) * STEP for side in SIDES}, "pages": looked, "blank": blank, "bars": bars,
            "nearest": {side: found[side][1] for side in SIDES}}
