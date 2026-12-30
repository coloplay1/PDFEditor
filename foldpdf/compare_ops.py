"""100% offline PDF comparison engine (text line diff + visual pixel diff + HTML report)."""

from __future__ import annotations

import ctypes
import hashlib
import logging
import re
import html
import io
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import numpy as np
import pypdfium2 as pdfium
from PIL import Image

from .compare_marks import _slant, changed_mark, hide_marks, take_out_marks, text_runs
from .compare_scans import alike, scan_changes, thumb
from .compare_shapes import Shifts, drawn_shapes, hide, resized, same_shapes
from .compare_text import Match, PageText, match_pages, pair_pages, set_running_apart
from .compare_values import changed_values, note, of_parts
from .editor_ops import _visual_lines
from .pdf_engine import _PDFIUM_LOCK, PDFEngineError, PasswordRequiredError, _open_pikepdf


def _open_pdfium(path: str | Path, password: str = "") -> pdfium.PdfDocument:
    p = Path(path)
    if not p.is_file():
        raise PDFEngineError(f"找不到要比較的 PDF 檔案：{p.name}")
    try:
        return pdfium.PdfDocument(str(p), password=password or None)
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise PasswordRequiredError(f"檔案「{p.name}」受密碼保護，請輸入正確密碼。") from exc
        # Fallback: if pikepdf can repair a partially damaged PDF, render from repaired bytes.
        try:
            buf = io.BytesIO()
            with _open_pikepdf(p, password=password) as repaired:
                repaired.save(buf)
            return pdfium.PdfDocument(buf.getvalue())
        except PasswordRequiredError:
            raise
        except Exception as repair_exc:
            raise PDFEngineError(f"無法讀取 PDF「{p.name}」：檔案不是有效的 PDF 或內容已損壞。") from repair_exc


def _extract_doc_pages(path: str | Path, password: str = "", before_page: Callable[[], None] = lambda: None) -> list[dict[str, Any]]:
    """Extract per-page visual dimensions, and text lines. before_page is called for every page, and may end it all."""
    pages: list[dict[str, Any]] = []
    with _PDFIUM_LOCK:
        doc = _open_pdfium(path, password=password)
        try:
            for idx in range(len(doc)):
                before_page()
                pages.append({"index": idx, "width": 595.0, "height": 842.0, "lines": [], "runs": [], "rotation": 0, "letters": Counter(), "pictures": [],
                              "scan": False, "thumb": None, "unread": False, "failed": True})
                try:
                    page = doc[idx]
                except pdfium.PdfiumError:
                    logging.warning("比對時無法讀取第 %d 頁。", idx + 1, exc_info=True)
                    continue
                try:
                    w, h = page.get_size()
                    textpage = page.get_textpage()
                    try:
                        # Slanted text would be read letter by letter. It is one line, or a watermark.
                        runs = text_runs(textpage, page)
                        apart = {i for run in runs for i in run["chars"]}
                        lines = _visual_lines(textpage, page, reader=False, edges=True, leave=apart)
                        letters = Counter("".join(textpage.get_text_range().split()))
                    finally:
                        textpage.close()
                    scan = letters.total() < 8 and _picture_share(page) > 0.6
                    pages[-1].update(
                        {
                            "width": round(float(w), 2),
                            "height": round(float(h), 2),
                            "lines": lines,
                            "runs": runs,
                            "rotation": page.get_rotation(),
                            "letters": letters,
                            "pictures": _pictures(page),
                            "scan": scan,
                            "thumb": thumb(page) if scan else None,
                            "unread": _cannot_be_read(page, letters),
                            "failed": False,
                        }
                    )
                except Exception:
                    # One damaged page must not hide what is on the others, nor pass for one without differences.
                    logging.warning("比對時無法讀取第 %d 頁。", idx + 1, exc_info=True)
                finally:
                    page.close()
            take_out_marks(pages)
            for pg in pages:
                # What only looked like a watermark is text like any other.
                back = {i for run in pg["runs"] if run["slant"] < 4 for i in run["chars"]} - pg["mark_chars"]
                if back:
                    page = doc[pg["index"]]
                    textpage = page.get_textpage()
                    try:
                        pg["lines"] = _visual_lines(textpage, page, reader=False, edges=True, leave={i for run in pg["runs"] for i in run["chars"]} - back)
                    finally:
                        textpage.close()
                        page.close()
                for run in pg["runs"]:
                    if run["slant"] >= 4 and not pg["mark_chars"].issuperset(run["chars"]):
                        pg["lines"].append(_slanted_line(run))
                pg["letters"] -= Counter("".join("".join(run["text"].split()) for run in pg["runs"] if pg["mark_chars"].issuperset(run["chars"])))
        finally:
            doc.close()
    return pages


def _picture_share(page: pdfium.PdfPage) -> float:
    """How much of a page pictures cover"""
    x0, y0, x1, y1 = page.get_bbox()
    share = 0.0
    for item in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE], max_depth=2):
        if item.level:
            continue
        left, bottom, right, top = item.get_bounds()
        share += max(0.0, min(right, x1) - max(left, x0)) * max(0.0, min(top, y1) - max(bottom, y0))
    return share / max(1.0, (x1 - x0) * (y1 - y0))


def _cannot_be_read(page: pdfium.PdfPage, letters: Counter) -> bool:
    """Whether there is something on a page and no text that says what: a scan, outlines, or letters without a meaning"""
    if letters.total() < 8:
        return next(iter(page.get_objects(max_depth=1)), None) is not None
    nothing = sum(times for letter, times in letters.items() if letter == "\ufffd" or 0xE000 <= ord(letter) < 0xF900 or letter < " ")
    return nothing > 0.3 * letters.total()


def _slanted_line(run: dict[str, Any]) -> dict[str, Any]:
    """Text at an angle, like that beside a chart, as one line"""
    text, box = run["text"], run["box"]
    count = max(1, len(text.encode("utf-16-le")) // 2)
    return {"text": text, **box, "slanted": True, "edges": [(box["nx"] + box["nw"] * k / count, box["nx"] + box["nw"] * (k + 1) / count) for k in range(count)]}


def _pictures(page: pdfium.PdfPage) -> list[dict[str, Any]]:
    """Where pictures are on a page, as far as they can be seen, and which ones they are"""
    raw = pdfium.raw
    if page.get_rotation():
        return []
    x0, y0, x1, y1 = page.get_bbox()
    found = []
    for at, item in enumerate(page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=2)):
        if item.level:
            continue  # In a form. Its place is told in the terms of that.
        matrix = item.get_matrix()
        left, bottom, right, top = whole = item.get_bounds()
        clip = raw.FPDFPageObj_GetClipPath(item)
        for number in range(max(0, raw.FPDFClipPath_CountPaths(clip))):
            points = []
            for part in range(max(0, raw.FPDFClipPath_CountPathSegments(clip, number))):
                x, y = ctypes.c_float(), ctypes.c_float()
                if raw.FPDFPathSegment_GetPoint(raw.FPDFClipPath_GetPathSegment(clip, number, part), x, y):
                    points.append((x.value, y.value))
            if points:
                left, right = max(left, min(x for x, _ in points)), min(right, max(x for x, _ in points))
                bottom, top = max(bottom, min(y for _, y in points)), min(top, max(y for _, y in points))
        left, right, bottom, top = max(left, x0), min(right, x1), max(bottom, y0), min(top, y1)
        # Small ones are icons, and one that fills the page is a scan. Both are looked at with the rest of the page.
        if right - left < 40 or top - bottom < 24 or (right - left) * (top - bottom) > 0.7 * (x1 - x0) * (y1 - y0):
            continue
        size = raw.FPDFImageObj_GetImageDataRaw(item, None, 0)
        data = (ctypes.c_ubyte * size)()
        raw.FPDFImageObj_GetImageDataRaw(item, data, size)
        found.append({"at": at, "slant": _slant(matrix.a, matrix.b), "nx": (left - x0) / (x1 - x0), "ny": (y1 - top) / (y1 - y0), "nw": (right - left) / (x1 - x0),
                      "nh": (top - bottom) / (y1 - y0), "same": hashlib.sha1(data).hexdigest(),
                      "part": tuple((side - whole[k]) / max(1.0, whole[k + 2] - whole[k]) for k, side in ((0, left), (0, right), (1, bottom), (1, top)))})
    return found


SCALE = 1.5  # Pixels per point
SHIFT = 5  # Points by which a page without words may have moved as a whole, about 1.8 mm
IGNORED_SHIFT = 3  # As much is left by another printer driver or export, and nobody means it
CELL, BLOCK, NEAR = 8, 24, 4  # Marks are looked for in cells, places in blocks, and marks within some cells share a frame
MOST_PLACES = 14
READING = 0.35  # The share of the time that reading the words takes, before any pages are compared
MOST_TEXT, MOST_BLOCK = 600, 2000
STYLED = "文字相同，但顏色、粗細或大小不同"


def _picture(page: pdfium.PdfPage) -> Image.Image:
    bitmap = page.render(scale=SCALE)
    try:
        return bitmap.to_pil().convert("RGB")
    finally:
        bitmap.close()


def _around(image: np.ndarray, pick) -> np.ndarray:
    """The darkest or brightest of a pixel and those next to it, since edges of letters fall differently on the pixels"""
    padded = np.pad(image, 1, mode="edge")
    rows = pick(pick(padded[:-2], padded[1:-1]), padded[2:])
    return pick(pick(rows[:, :-2], rows[:, 1:-1]), rows[:, 2:])


def _moved(image: np.ndarray, dx: int, dy: int, empty: int = 255) -> np.ndarray:
    if not (dx or dy):
        return image
    out = np.full_like(image, empty)
    h, w = image.shape[:2]
    if abs(dx) < w and abs(dy) < h:
        out[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)] = image[max(0, -dy):h - max(0, dy), max(0, -dx):w - max(0, dx)]
    return out


def _per_block(mask: np.ndarray, size: int) -> np.ndarray:
    h, w = mask.shape
    rows, cols = -(-h // size), -(-w // size)
    padded = np.zeros((rows * size, cols * size), dtype=np.int32)
    padded[:h, :w] = mask
    return padded.reshape(rows, size, cols, size).sum(axis=(1, 3))


def _spread(cells: np.ndarray, size: int, shape: tuple[int, int]) -> np.ndarray:
    return np.repeat(np.repeat(cells, size, axis=0), size, axis=1)[:shape[0], :shape[1]]


def _pixels(box: dict[str, float], shape: Sequence[int], margin: int = 0) -> tuple[slice, slice]:
    h, w = shape[:2]
    x0, y0, x1, y1 = (round(v) for v in (box["nx"] * w, box["ny"] * h, (box["nx"] + box["nw"]) * w, (box["ny"] + box["nh"]) * h))
    return (slice(min(h, max(0, y0 - margin)), max(0, min(h, y1 + margin))), slice(min(w, max(0, x0 - margin)), max(0, min(w, x1 + margin))))


class _Look:
    """A page as a picture of all but its words. They are compared by what they say, wherever they stand."""

    def __init__(self, picture: Image.Image, words: list[dict[str, float]], known: list[dict[str, float]], rest: Image.Image):
        self.whole = np.array(picture, dtype=np.int16)
        self.bare = np.array(rest, dtype=np.int16)
        self.colors = self.bare.copy()
        for box in words:
            self.wipe(box, 1)
        self.known = np.zeros(self.colors.shape[:2], dtype=bool)  # Changed words are in the list already.
        for box in known:
            self.known[_pixels(box, self.known.shape, 3)] = True

    def wipe(self, box: dict[str, float], margin: int) -> None:
        """Puts the paper around something in its place"""
        rows, cols = _pixels(box, self.colors.shape, margin)
        around = self.colors[max(0, rows.start - 1):rows.stop + 1, max(0, cols.start - 2):cols.stop + 2]
        if around.shape[0] < 3 or around.shape[1] < 5:
            return
        paper = np.median(np.concatenate([around[0], around[-1], around[:, 0], around[:, -1]]), axis=0)
        # Row by row what is on both sides, as the paper may end within. Where the sides differ, what is most common decides.
        there = self.colors[rows]
        sides = [there[:, max(0, cols.start - 2)], there[:, max(0, cols.start - 1)],
                 there[:, min(there.shape[1] - 1, cols.stop)], there[:, min(there.shape[1] - 1, cols.stop + 1)]]
        self.colors[rows, cols] = np.median(np.stack([*sides, np.broadcast_to(paper, sides[0].shape)]), axis=0)[:, None]

    def ready(self) -> None:
        self.gray = (self.colors @ np.array([299, 587, 114]) // 1000).astype(np.int16)
        self.high, self.low = _around(self.gray, np.maximum), _around(self.gray, np.minimum)


def _differs(one: _Look, other: _Look, dx: int, dy: int) -> np.ndarray:
    """Where a page differs from the other one when that is moved"""
    gray, high, low = (_moved(part, dx, dy) for part in (other.gray, other.high, other.low))
    edges = (one.gray > high + 55) | (one.gray < low - 55) | (gray > one.high + 55) | (gray < one.low - 55)
    # Pale marks and other colors: areas, not edges, so the mean of a small neighbourhood is what counts
    h, w = (side // CELL * CELL for side in one.gray.shape)
    colors = _moved(other.colors, dx, dy)
    means = [image[:h, :w].reshape(h // CELL, CELL, w // CELL, CELL, 3).mean(axis=(1, 3)) for image in (one.colors, colors)]
    apart = means[0] - means[1]
    wide = np.pad(apart, ((1, 1), (1, 1), (0, 0)), mode="edge")
    around = sum(wide[y:y + apart.shape[0], x:x + apart.shape[1]] for y in range(3) for x in range(3)) / 9
    tinted = _spread((np.abs(around).max(axis=2) > 12) & (np.abs(apart).max(axis=2) > 12), CELL, one.gray.shape)
    edges[:h, :w] |= tinted[:h, :w]
    return edges & ~(one.known | _moved(other.known, dx, dy, 0))


def _unexplained(one: _Look, other: _Look, places: list[tuple[int, int]]) -> tuple[np.ndarray, np.ndarray]:
    """What of a page is not on the other one, wherever it moved to. Returns the marks and the place used for every block."""
    best = marks = used = None
    for number, (dx, dy) in enumerate(places):
        found = _differs(one, other, dx, dy)
        count = _per_block(found, BLOCK)
        if best is None:
            best, marks, used = count, found, np.zeros_like(count)
            if not count.any():
                break
            continue
        better = count < best
        if better.any():
            marks = np.where(_spread(better, BLOCK, marks.shape), found, marks)
            best, used = np.minimum(best, count), np.where(better, number, used)
    return marks, used


def _regions(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Boxes (left, top, right, bottom) around what differs. Marks close to each other share one."""
    cells = _per_block(mask, CELL) > 0
    left = {(int(r), int(c)) for r, c in np.argwhere(cells)}
    boxes = []
    while left:
        todo, found = [left.pop()], []
        while todo:
            r, c = todo.pop()
            found.append((r, c))
            for y in range(r - NEAR, r + NEAR + 1):
                for x in range(c - NEAR, c + NEAR + 1):
                    if (y, x) in left:
                        left.remove((y, x))
                        todo.append((y, x))
        top, start = min(r for r, _ in found) * CELL, min(c for _, c in found) * CELL
        ys, xs = np.nonzero(mask[top:(max(r for r, _ in found) + 1) * CELL, start:(max(c for _, c in found) + 1) * CELL])
        if len(ys) >= 12:  # Less is a speck.
            boxes.append([start + int(xs.min()), top + int(ys.min()), start + int(xs.max()) + 1, top + int(ys.max()) + 1])
    # Frames that touch or lie in each other are one for the eye.
    gap, joined = NEAR * CELL, True
    while joined:
        joined = False
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                if a[0] - gap < b[2] and b[0] - gap < a[2] and a[1] - gap < b[3] and b[1] - gap < a[3]:
                    a[:] = min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])
                    boxes.remove(b)
                    joined = True
                    break
            if joined:
                break
    return sorted((tuple(box) for box in boxes), key=lambda box: (box[1], box[0]))


def _moved_a_little(one: _Look, other: _Look, box: tuple[int, int, int, int], dx: int, dy: int) -> bool:
    """Whether an area is all there, only not exactly as far away as the words around it. Lines of a table and frames are."""
    x0, y0 = max(0, box[0] - 12), max(0, box[1] - 12)
    x1, y1 = box[2] + 12, box[3] + 12
    for by in sorted(range(-9, 10), key=abs):
        for bx in ((0, -1, 1, -2, 2) if by == 0 else (0,)):
            parts = [_Part(look, x0 - left, y0 - top, x1 - left, y1 - top) for look, left, top in ((one, 0, 0), (other, dx + bx, dy + by))]
            if parts[0].gray.shape != parts[1].gray.shape or min(parts[0].gray.shape) < CELL:
                continue
            if _differs(*parts, 0, 0)[box[1] - y0:box[3] - y0, box[0] - x0:box[2] - x0].sum() < 12:
                return True
    return False


class _Part:
    """A piece of a page, in the same terms"""

    def __init__(self, look: _Look, x0: int, y0: int, x1: int, y1: int):
        rows, cols = slice(max(0, y0), max(0, y1)), slice(max(0, x0), max(0, x1))
        self.gray, self.high, self.low, self.known, self.colors = (part[rows, cols] for part in (look.gray, look.high, look.low, look.known, look.colors))


def _without_moved_rules(old: _Look, new: _Look, areas: list[tuple[tuple, tuple]]) -> list[tuple[tuple, tuple]]:
    """Rules of a table go down with its rows, and not as far as the words in them. One gone and one like it come is the same."""
    gone, come = [], []
    for area in areas:
        parts = [look.colors[max(0, box[1] - 3):max(0, box[3] + 3), max(0, box[0] - 3):max(0, box[2] + 3)] for look, box in ((old, area[0]), (new, area[1]))]
        if min(part.size for part in parts) and min(area[1][2] - area[1][0], area[1][3] - area[1][1]) <= 10:
            empty = [int(np.ptp(part, axis=(0, 1)).max()) < 30 for part in parts]
            if empty == [False, True]:
                gone.append((area, area[0], parts[0]))
            elif empty == [True, False]:
                come.append((area, area[1], parts[1]))
    same = []
    for area, a, one in gone:
        for item in come:
            other, b, two = item
            near = all(abs(a[k] - b[k]) <= 3 for k in (0, 2)) or all(abs(a[k] - b[k]) <= 3 for k in (1, 3))
            sizes = max(abs((a[2] - a[0]) - (b[2] - b[0])), abs((a[3] - a[1]) - (b[3] - b[1])))
            if near and sizes <= 3 and np.abs(one.min(axis=(0, 1)) - two.min(axis=(0, 1))).max() < 60:
                same += [area, other]
                come.remove(item)
                break
    return [area for area in areas if area not in same]


def _whole_page_shift(old: np.ndarray, new: np.ndarray) -> tuple[int, int]:
    """How far a page without words moved, in pixels"""
    def best(a, b, ys, xs):
        return min((float(np.abs(a - _moved(b, dx, dy)).mean()), dy, dx) for dy in ys for dx in xs)

    edge = round(SHIFT * SCALE) + 1
    half = range(-(edge // 2), edge // 2 + 1)
    _, dy, dx = best(old[::2, ::2], new[::2, ::2], half, half)
    rest, dy, dx = best(old, new, range(2 * dy - 1, 2 * dy + 2), range(2 * dx - 1, 2 * dx + 2))
    return (dx, dy) if rest < np.abs(old - new).mean() * 0.6 else (0, 0)


def _styles(old: _Look, new: _Look, pairs: list[tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    """Words that say the same in another color or weight, or struck out"""
    found = []
    for a, b in pairs:
        # Once as it is and once without rules and frames: a rule of a table may run through the words on one page.
        views = [[look[_pixels(box, look.shape)].reshape(-1, 3) for look, box in pair] for pair in (((old.whole, a), (new.whole, b)), ((old.bare, a), (new.bare, b)))]
        if min(len(part) for part in views[0]) < 60:
            continue
        paper = [np.median(look.colors[_pixels(box, look.whole.shape)].reshape(-1, 3), axis=0) for look, box in ((old, a), (new, b))]
        if np.abs(paper[0] - paper[1]).max() > 12:
            continue  # Another paper is found without the words, as one area.
        apart = min(float(np.abs((paper[0] - one.mean(axis=0)) - (paper[1] - two.mean(axis=0))).max()) for one, two in views)
        sizes = b["nh"] / a["nh"], b["nw"] / a["nw"]
        if apart > 14 or abs(sizes[0] - 1) > 0.25 and abs(sizes[1] - 1) > 0.25:
            found.append((a, b))
    return found


def _same_picture(old: _Look, new: _Look, a: dict[str, float], b: dict[str, float]) -> bool:
    """Whether two pictures show the same, at any size"""
    parts = [look.whole[_pixels(box, look.whole.shape, -2)] for look, box in ((old, a), (new, b))]
    (h, w), (tall, wide) = (part.shape[:2] for part in parts)
    if min(h, w, tall, wide) < 8 or abs((h / w) / (tall / wide) - 1) > 0.04:
        return False
    size = (min(w, wide, 400), max(8, round(min(w, wide, 400) * h / w)))
    small = [np.asarray(Image.fromarray(part.astype(np.uint8)).resize(size, Image.Resampling.BOX), dtype=np.int16) for part in parts]
    # At another size edges fall between other pixels, so what counts is what a pixel's neighbours do not have either.
    apart = np.zeros(small[0].shape[:2], dtype=bool)
    for color in range(3):
        one, other = small[0][:, :, color], small[1][:, :, color]
        for a, b in ((one, other), (other, one)):
            apart |= (a > _around(b, np.maximum) + 45) | (a < _around(b, np.minimum) - 45)
    return bool(_per_block(apart, 12).max() < 12) and float(np.abs(small[0] - small[1]).mean()) < 14


def _compare_pictures(old: _Look, new: _Look, olds: list[dict], news: list[dict]) -> tuple[list[tuple[str, Any, Any]], list[tuple[dict, dict]]]:
    """What became of the pictures. Those that need a closer look at the same size are returned for it."""
    pairs, left_old, left_new = [], list(olds), list(news)
    for test in (lambda a, b: a["same"] == b["same"], lambda a, b: _same_picture(old, new, a, b), lambda a, b: True):
        for a in list(left_old):
            # Of several, the one that stands closest
            fits = [b for b in left_new if test(a, b)]
            if fits:
                b = min(fits, key=lambda other: abs(other["ny"] - a["ny"]) + abs(other["nx"] - a["nx"]))
                pairs.append((a, b))
                left_old.remove(a)
                left_new.remove(b)
    told, close = [], []
    h, w = old.whole.shape[:2]
    for a, b in pairs:
        if abs(a["nw"] - b["nw"]) * w < 2 and abs(a["nh"] - b["nh"]) * h < 2:
            close.append((a, b))
            continue
        # The same part of the same picture, whatever is drawn over it
        same = a["same"] == b["same"] and max(abs(x - y) for x, y in zip(a["part"], b["part"])) < 0.02 and abs(a["nw"] / a["nh"] * b["nh"] / b["nw"] - 1) < 0.04
        if not same and not _same_picture(old, new, a, b):
            told.append(("圖片的大小或顯示範圍不同" if a["same"] == b["same"] else "換成不同的圖片", a, b))
        old.wipe(a, 3)
        new.wipe(b, 3)
    for boxes, look, text in ((left_old, old, "圖片已移除"), (left_new, new, "新增的圖片")):
        for box in boxes:
            look.wipe(box, 3)
            told.append((text, box if look is old else None, box if look is new else None))
    return told, close


def _visual_changes(
    old_looks: tuple[Image.Image, Image.Image], new_looks: tuple[Image.Image, Image.Image], grown: list[tuple[dict, dict]], match: Match, old_known: list[dict], new_known: list[dict], pictures: tuple[list, list]
) -> tuple[list[tuple[str, list[dict], list[dict]]], float]:
    """What looks different beside the words: a text with boxes on both pages. And how far everything moved in mm."""
    (old_look, old_rest), (new_look, new_rest) = old_looks, new_looks
    w, h = old_look.size
    if max(abs(w - new_look.width), abs(h - new_look.height)) <= 2:
        w, h = min(w, new_look.width), min(h, new_look.height)
        # Rounded sizes. Scaling would blur every letter.
        old_look, old_rest, new_look, new_rest = (look.crop((0, 0, w, h)) for look in (old_look, old_rest, new_look, new_rest))
    else:
        new_look, new_rest = (look.resize((w, h), Image.Resampling.BILINEAR) for look in (new_look, new_rest))
    if old_look.tobytes() == new_look.tobytes():
        return [], 0.0
    pairs = match.same_places()
    old = _Look(old_look, match.old.boxes(range(len(match.old.words))) + match.old.tails(), old_known, old_rest)
    new = _Look(new_look, match.new.boxes(range(len(match.new.words))) + match.new.tails(), new_known, new_rest)
    clean = lambda box: {key: round(box[key], 5) for key in ("nx", "ny", "nw", "nh")}
    told: list[tuple[str, list[dict], list[dict]]] = []
    for a, b in _styles(old, new, [(a, b) for a, b in pairs if not match.old.crossed(a) and not match.new.crossed(b)]):
        # The rest of the same sentence, in the next line
        if told and a["ny"] - told[-1][1][-1]["ny"] < 2.2 * a["nh"]:
            told[-1][1].append(clean(a))
            told[-1][2].append(clean(b))
        else:
            told.append((STYLED, [clean(a)], [clean(b)]))
    told += [("圖形的大小不同", [clean(a)], [clean(b)]) for a, b in grown]
    seen, close = _compare_pictures(old, new, *pictures)
    told += [(text, [clean(a)] if a else [], [clean(b)] if b else []) for text, a, b in seen]
    old.ready()
    new.ready()

    # Below a picture that became smaller everything stands higher, and nobody would call that a change.
    # So the pages are laid on each other in every way that words and pictures moved, the most usual first.
    steps = Counter((round((a["nx"] - b["nx"]) * w), round((a["ny"] - b["ny"]) * h)) for a, b in pairs)
    for a, b in close:
        steps[round((a["nx"] - b["nx"]) * w), round((a["ny"] - b["ny"]) * h)] += 50
    if len(pairs) < 3 and not close:
        steps[_whole_page_shift(old.gray, new.gray)] += 1
    places = [(0, 0)]
    for place, _ in steps.most_common():
        if len(places) < MOST_PLACES and place not in places:
            places.append(place)
    apart = [max(abs(dx), abs(dy)) / SCALE for dx, dy in steps]
    first = next(iter(steps))
    alike = all(max(abs(a - b) for a, b in zip(step, first)) <= 2 for step in steps)
    moved = min(apart) * 25.4 / 72 if alike and min(apart) > IGNORED_SHIFT else 0.0

    marks, used = _unexplained(old, new, places)
    back_marks, back_used = _unexplained(new, old, [(-dx, -dy) for dx, dy in places])

    def framed(x0, y0, x1, y1):
        x0, y0, x1, y1 = max(0, x0 - 2), max(0, y0 - 2), min(w, x1 + 2), min(h, y1 + 2)
        return {"nx": round(x0 / w, 5), "ny": round(y0 / h, 5), "nw": round(max(1, x1 - x0) / w, 5), "nh": round(max(1, y1 - y0) / h, 5)}

    def step(numbers, box):
        """How the surroundings of a box moved: by the place that explains most of its blocks"""
        x0, y0, x1, y1 = (side // BLOCK for side in box)
        return places[int(np.bincount(numbers[y0:y1 + 1, x0:x1 + 1].ravel()).argmax())]

    # Where nothing of an area is on the other page, its place there is where the nearest words went.
    shifts = Shifts(pairs), Shifts([(b, a) for a, b in pairs])

    def across(box, back, dx, dy):
        if pairs:
            _, _, (right, down) = shifts[back].around(((box[0] + box[2]) / 2 / w, (box[1] + box[3]) / 2 / h))
            dx, dy = round(right * w), round(down * h)
        return box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy

    areas: list[tuple[tuple, tuple]] = []  # On the old and on the new page
    for box in _regions(marks):
        dx, dy = step(used, box)
        if not _moved_a_little(old, new, box, dx, dy):
            areas.append((box, across(box, False, -dx, -dy)))
    for box in _regions(back_marks):  # What is only on the new page and stands where nothing of the old one went
        if any(box[0] < b[2] + CELL and b[0] < box[2] + CELL and box[1] < b[3] + CELL and b[1] < box[3] + CELL for _, b in areas):
            continue
        dx, dy = step(back_used, box)
        if not _moved_a_little(new, old, box, -dx, -dy):
            areas.append((across(box, True, dx, dy), box))
    areas = _without_moved_rules(old, new, areas)
    # Words on another color are inside such an area. That is told once.
    inside = lambda box, area: area[1] <= (box["ny"] + box["nh"] / 2) * h <= area[3] and area[0] < (box["nx"] + box["nw"]) * w and box["nx"] * w < area[2]
    told = [item for item in told if item[0] != STYLED or not all(any(inside(box, area) for _, area in areas) for box in item[2])]
    told += [("線條、圖案或底色有變動", [framed(*there)], [framed(*here)]) for there, here in areas]
    return told, moved


def _same_letters(old: Counter, new: Counter) -> bool:
    """Whether two pages have the same letters. Lines are not found on a page that lies on its side."""
    return bool(old) and (old & new).total() >= 0.95 * max(old.total(), new.total())


NOTHING_FOUND = "在目前比對設定下，未偵測到差異。"
NOT_READ = "部分頁面缺少可辨識文字，細微圖像及文字變更可能無法完整辨識，建議使用 OCR 或人工複核。"


def _named(pages: Sequence[str]) -> str:
    """Pages for a sentence, those in a row as one"""
    out: list[list[Any]] = []
    for label in pages:
        number = int(label.split()[1]) if re.fullmatch(r"第 \d+ 頁", label) else None
        if number is not None and out and out[-1][1] == number - 1:
            out[-1][1] = number
        else:
            out.append([number, number] if number is not None else [label.replace("、", "／"), None])
    names = [first if last is None else f"第 {first} 頁" if first == last else f"第 {first}–{last} 頁" for first, last in out]
    return "、".join(names[:8]) + (f"等 {len(pages)} 頁" if len(names) > 8 else "")


def _notes(changes: int, failed: list[str], unread: list[str]) -> dict[str, Any]:
    """What to say about the result as a whole: in the message, above the list and in the report, everywhere the same"""
    notes = {"result": NOTHING_FOUND if not changes and not failed else "", "failed": "", "unread": "", "unread_where": ""}
    if failed:
        notes["failed"] = f"比對未完成：有 {len(failed)} 頁無法比對（{_named(failed)}），這些頁面不能視為沒有差異。"
    if unread:
        notes.update(unread=NOT_READ, unread_where=f"缺少可辨識文字的頁面：{_named(unread)}")
    return notes


def _entry(chg: dict[str, Any], number: str, page: int) -> dict[str, Any]:
    most = MOST_BLOCK if chg.get("block") else MOST_TEXT
    entry = {"id": number, "page_number": page, **chg, "old_text": chg["old_text"][:most], "new_text": chg["new_text"][:most]}
    if chg.get("parts"):
        entry["parts"] = [_entry(part, f"{number}_{n}", page) for n, part in enumerate(chg["parts"], 1)]
    if chg.get("block") and chg["kind"] == "replace":
        entry["values"] = of_parts(chg["parts"])
    entry["alert"] = note(entry.pop("values", None))
    return entry


def _told_once(pages: list[dict[str, Any]]) -> Counter:
    """A header, footer or watermark that changed is one difference, not one for every page. Returns how many of a kind are repeats."""
    seen: dict[tuple, list[dict[str, Any]]] = {}
    for page in pages:
        for chg in page["changes"]:
            boxes = chg["new_boxes"] or chg["old_boxes"]
            if chg.get("watermark") or chg["kind"] in ("replace", "insert", "delete") and boxes and all(box["ny"] < 0.075 or box["ny"] + box["nh"] > 0.925 for box in boxes):
                seen.setdefault((chg["kind"], chg["old_text"], chg["new_text"]), []).append(chg)
    repeats: Counter = Counter()
    for (kind, _, _), (first, *others) in seen.items():
        if len(others) >= (1 if first.get("watermark") else 2):
            first["on_pages"] = 1 + len(others)
            repeats[kind] += len(others)
            for chg in others:
                chg["repeat_of"] = first["id"]
    return repeats


def compare_pdfs(old_path: str | Path, new_path: str | Path, **options: Any) -> dict[str, Any]:
    """Compare what two PDFs say, sentence by sentence, and what else can be seen on their pages.

    progress(share, pages) is called before each page. What it raises ends the comparison with nothing left open.
    """
    drawn: list[pdfium.PdfDocument] = []
    try:
        return _compare(old_path, new_path, drawn, **options)
    finally:
        with _PDFIUM_LOCK:
            for doc in drawn:
                doc.close()


def _compare(
    old_path: str | Path,
    new_path: str | Path,
    drawn: list[pdfium.PdfDocument],
    *,
    old_name: str = "",
    new_name: str = "",
    old_password: str = "",
    new_password: str = "",
    ignore_whitespace: bool = True,
    visual_diff: bool = True,
    progress: Optional[Callable[[float, int], None]] = None,
) -> dict[str, Any]:
    old_p = Path(old_path)
    new_p = Path(new_path)
    sizes = []
    for path, password in ((old_p, old_password), (new_p, new_password)):
        with _PDFIUM_LOCK:
            doc = _open_pdfium(path, password=password)
            try:
                sizes.append(len(doc))
            finally:
                doc.close()
    read = 0

    def reading() -> None:
        nonlocal read
        if progress:
            progress(READING * read / max(1, sum(sizes)), max(sizes))
        read += 1

    old_pages = _extract_doc_pages(old_p, password=old_password, before_page=reading)
    new_pages = _extract_doc_pages(new_p, password=new_password, before_page=reading)

    old_count = len(old_pages)
    new_count = len(new_pages)
    for pages in (old_pages, new_pages):
        set_running_apart([pg["lines"] for pg in pages])
    texts = [[PageText(pg["lines"], ignore_whitespace, pg["width"] / max(1.0, pg["height"])) for pg in pages] for pages in (old_pages, new_pages)]
    # A page put in between moves all that follow it. Those are still compared with their own older version.
    small = [[pg["thumb"] for pg in pages] for pages in (old_pages, new_pages)]
    pictures = None
    if all(any(page is not None for page in side) for side in small):
        pictures = alike(*small)
        pictures[[page is None for page in small[0]]] = -1
        pictures[:, [page is None for page in small[1]]] = -1
    rows = pair_pages(*texts, pictures)
    total_pages = len(rows)
    matches = match_pages([(texts[0][i] if i is not None else None, texts[1][j] if j is not None else None) for i, j in rows])

    # Pages are drawn one pair at a time, so that long documents do not fill the memory.
    def looks(old_index: int, new_index: int, match: Match) -> tuple[tuple, tuple, list]:
        """Both pages, both again without the frames and rules that are the same, and the areas of another size"""
        with _PDFIUM_LOCK:
            both = [doc[index] for doc, index in zip(drawn, (old_index, new_index))]
            try:
                for page, found in zip(both, (old_pages[old_index], new_pages[new_index])):
                    hide_marks(page, found)
                whole = [_picture(page) for page in both]
                plain = (whole[0], whole[0]), (whole[1], whole[1]), []
                if whole[0].tobytes() == whole[1].tobytes():
                    return plain
                shapes = [drawn_shapes(page) for page in both]
                if not all(shapes):
                    return plain
                shifts = Shifts(match.same_places())
                pairs = same_shapes(*shapes, shifts)
                other = resized(*shapes, pairs, shifts, (old_pages[old_index]["pictures"], new_pages[new_index]["pictures"]))
                pairs += other
                for side, page in enumerate(both):
                    hide([shapes[side][pair[side]] for pair in pairs])
                boxes = lambda shape: {"nx": shape["place"][0], "ny": shape["place"][1], "nw": shape["place"][2] - shape["place"][0], "nh": shape["place"][3] - shape["place"][1]}
                return (whole[0], _picture(both[0])), (whole[1], _picture(both[1])), [(boxes(shapes[0][i]), boxes(shapes[1][j])) for i, j in other]
            finally:
                for page in both:
                    page.close()

    def scans(old_index: int, new_index: int):
        with _PDFIUM_LOCK:
            both = [doc[index] for doc, index in zip(drawn, (old_index, new_index))]
            try:
                return scan_changes(*both)
            finally:
                for page in both:
                    page.close()

    if visual_diff:
        with _PDFIUM_LOCK:
            drawn.append(_open_pdfium(old_p, password=old_password))
            drawn.append(_open_pdfium(new_p, password=new_password))

    pages_out: list[dict[str, Any]] = []
    replaced = 0
    inserted = 0
    deleted = 0
    visual_only = 0
    moved_text = 0
    added_pages = 0
    removed_pages = 0
    pages_changed = 0
    change_seq = 0

    for page_num, ((old_idx, new_idx), match) in enumerate(zip(rows, matches), 1):
        if progress:
            progress(READING + (1 - READING) * (page_num - 1) / total_pages, total_pages)
        old_pg = old_pages[old_idx] if old_idx is not None else None
        new_pg = new_pages[new_idx] if new_idx is not None else None
        flowed = lambda side, match=match: len(match.gone_on[side]) > 8 and len(match.free()[side]) < 0.1 * len(match.gone_on[side])
        # page_number counts the rows shown side by side. The label says which pages those are.
        if old_idx is None or new_idx is None:
            label = f"新版第 {new_idx + 1} 頁" if new_idx is not None else f"舊版第 {(old_idx or 0) + 1} 頁"
        else:
            label = f"第 {old_idx + 1} 頁" if old_idx == new_idx else f"舊版第 {old_idx + 1} 頁、新版第 {new_idx + 1} 頁"

        if old_pg is None and new_pg is not None:
            added_pages += 1
            pages_changed += 1
            change_seq += 1
            pages_out.append(
                {
                    "page_number": page_num,
                    "label": label,
                    "status": "added",
                    "old_page_index": None,
                    "new_page_index": new_idx,
                    "old_width": 0,
                    "old_height": 0,
                    "new_width": new_pg["width"],
                    "new_height": new_pg["height"],
                    "visual_changed": True,
                    "failed": new_pg["failed"],
                    "changes": [
                        {
                            "id": f"chg_{change_seq}",
                            "kind": "insert",
                            "page_number": page_num,
                            "old_text": "",
                            "new_text": f"新版多了第 {(new_idx or 0) + 1} 頁" + ("（內容從前後頁移過來）" if flowed(1) else ""),
                            "old_boxes": [],
                            "new_boxes": [{"nx": 0.02, "ny": 0.02, "nw": 0.96, "nh": 0.96}],
                        }
                    ],
                }
            )
            inserted += 1
            continue

        if new_pg is None and old_pg is not None:
            removed_pages += 1
            pages_changed += 1
            change_seq += 1
            pages_out.append(
                {
                    "page_number": page_num,
                    "label": label,
                    "status": "removed",
                    "old_page_index": old_idx,
                    "new_page_index": None,
                    "old_width": old_pg["width"],
                    "old_height": old_pg["height"],
                    "new_width": 0,
                    "new_height": 0,
                    "visual_changed": True,
                    "failed": old_pg["failed"],
                    "changes": [
                        {
                            "id": f"chg_{change_seq}",
                            "kind": "delete",
                            "page_number": page_num,
                            "old_text": f"新版沒有舊版的第 {(old_idx or 0) + 1} 頁" + ("（內容移到前後頁）" if flowed(0) else ""),
                            "new_text": "",
                            "old_boxes": [{"nx": 0.02, "ny": 0.02, "nw": 0.96, "nh": 0.96}],
                            "new_boxes": [],
                        }
                    ],
                }
            )
            deleted += 1
            continue

        assert old_pg is not None and new_pg is not None
        changes: list[dict[str, Any]] = []
        failed = old_pg["failed"] or new_pg["failed"]
        whole = {"nx": 0.02, "ny": 0.02, "nw": 0.96, "nh": 0.96}
        turned = old_pg["rotation"] != new_pg["rotation"] and _same_letters(old_pg["letters"], new_pg["letters"])
        if failed:
            found, seen = [], False
        elif turned:
            found, seen = [{"kind": "visual", "old_text": "", "new_text": "頁面的方向不同", "old_boxes": [whole], "new_boxes": [whole]}], False
        elif match.unlike():
            says = ["整頁內容不同：" + " ".join(page.sentences)[:80] + "…" for page in (match.old, match.new)]
            found, seen = [{"kind": "replace", "old_text": says[0], "new_text": says[1], "old_boxes": [whole], "new_boxes": [whole],
                            "values": changed_values("。".join(match.old.sentences), "。".join(match.new.sentences))}], False
            if found[0]["values"]:
                found[0]["values"].update(pairs=[], more=True)  # Between two different pages nothing became anything.
        else:
            found, seen = match.changes(new_idx - old_idx), visual_diff
        visual_only += turned
        for chg in found:
            change_seq += 1
            replaced += chg["kind"] == "replace"
            inserted += chg["kind"] == "insert"
            deleted += chg["kind"] == "delete"
            moved_text += chg["kind"] == "move"
            changes.append(_entry(chg, f"chg_{change_seq}", page_num))

        visual_changed = turned
        if seen:
            try:
                if old_pg["scan"] and new_pg["scan"]:
                    areas, moved = scans(old_idx, new_idx), 0.0
                else:
                    areas, moved = _visual_changes(*looks(old_idx, new_idx, match), match, [box for chg in changes for box in chg["old_boxes"]],
                                                   [box for chg in changes for box in chg["new_boxes"]], (old_pg["pictures"], new_pg["pictures"]))
            except Exception:
                logging.warning("比對%s的影像時失敗。", label, exc_info=True)
                areas, moved, failed = [], 0.0, True
            visual_changed = bool(areas or moved)
            if moved:
                areas.insert(0, (f"整頁移動約 {moved:.1f} mm", [], []))
            for text, there, here in areas:
                visual_only += 1
                change_seq += 1
                changes.append({"id": f"chg_{change_seq}", "kind": "visual", "page_number": page_num,
                                "old_text": "", "new_text": text, "old_boxes": there, "new_boxes": here})

        for chg in changed_mark(old_pg["marks"], new_pg["marks"]) if not turned and not failed else ():
            change_seq += 1
            replaced += chg["kind"] == "replace"
            inserted += chg["kind"] == "insert"
            deleted += chg["kind"] == "delete"
            changes.insert(0, _entry(chg, f"chg_{change_seq}", page_num))

        size_diff = (
            abs(old_pg["width"] - new_pg["width"]) > 2.0
            or abs(old_pg["height"] - new_pg["height"]) > 2.0
        )
        if size_diff and not changes and not failed:
            visual_only += 1
            change_seq += 1
            changes.append(
                {
                    "id": f"chg_{change_seq}",
                    "kind": "visual",
                    "page_number": page_num,
                    "old_text": f"舊版尺寸 {round(old_pg['width'] * 25.4 / 72)} × {round(old_pg['height'] * 25.4 / 72)} mm",
                    "new_text": f"新版尺寸 {round(new_pg['width'] * 25.4 / 72)} × {round(new_pg['height'] * 25.4 / 72)} mm",
                    "old_boxes": [],
                    "new_boxes": [],
                }
            )

        status = "changed" if changes else "failed" if failed else "same"
        if changes:
            pages_changed += 1

        pages_out.append(
            {
                "page_number": page_num,
                "label": label,
                "status": status,
                "old_page_index": old_idx,
                "new_page_index": new_idx,
                "old_width": old_pg["width"],
                "old_height": old_pg["height"],
                "new_width": new_pg["width"],
                "new_height": new_pg["height"],
                "visual_changed": visual_changed,
                "failed": failed,
                "changes": changes,
            }
        )

    for kind, more in _told_once(pages_out).items():
        replaced -= more if kind == "replace" else 0
        inserted -= more if kind == "insert" else 0
        deleted -= more if kind == "delete" else 0
    total_changes = replaced + inserted + deleted + moved_text + visual_only
    failed_pages = [pg["label"] for pg in pages_out if pg.get("failed")]
    unread = [pg["label"] for pg, (i, j) in zip(pages_out, rows) if not pg.get("failed")
              and (i is not None and old_pages[i]["unread"] or j is not None and new_pages[j]["unread"])]
    return {
        "old_name": old_name or old_p.name,
        "new_name": new_name or new_p.name,
        "old_pages": old_count,
        "new_pages": new_count,
        "total_pages": total_pages,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "total_changes": total_changes,
            "replaced": replaced,
            "inserted": inserted,
            "deleted": deleted,
            "moved": moved_text,
            "visual_only": visual_only,
            "pages_changed": pages_changed,
            "added_pages": added_pages,
            "removed_pages": removed_pages,
            "nothing_found": total_changes == 0 and not failed_pages,
            "failed_pages": failed_pages,
            "unread_pages": unread,
        },
        "notes": _notes(total_changes, failed_pages, unread),
        "pages": pages_out,
    }


def build_compare_report_html(result: dict[str, Any]) -> str:
    """Render a self-contained Traditional Chinese HTML comparison report."""
    summary = result.get("summary") or {}
    esc = html.escape
    kind_labels = {
        "replace": ("修改", "#b45309", "#fef3c7"),
        "insert": ("新增", "#047857", "#d1fae5"),
        "delete": ("刪除", "#b91c1c", "#fee2e2"),
        "move": ("移動", "#6d28d9", "#ede9fe"),
        "visual": ("視覺差異", "#1d4ed8", "#dbeafe"),
    }

    rows: list[str] = []
    for pg in result.get("pages") or []:
        for chg in pg.get("changes") or []:
            if chg.get("repeat_of"):
                continue
            label, fg, bg = kind_labels.get(chg.get("kind", "replace"), ("變更", "#374151", "#f3f4f6"))
            label = f"整段{label}" if chg.get("block") else label
            rows.append(
                f"<tr>"
                f"<td class='num'>{esc(pg.get('label') or f"第 {int(pg['page_number'])} 頁").replace("、", "<br />")}{f"<br />等 {int(chg['on_pages'])} 頁" if chg.get("on_pages") else ""}</td>"
                f"<td><span class='badge' style='color:{fg};background:{bg}'>{esc(label)}</span></td>"
                f"<td class='old'>{esc(chg.get('old_text') or '—')}</td>"
                f"<td class='new'>{esc(chg.get('new_text') or '—')}</td>"
                f"</tr>"
            )
            if chg.get("alert"):
                first, *others = chg["alert"]
                rows.append(f"<tr class='alert'><td></td><td colspan='3'><strong>⚠ {esc(first)}</strong>{''.join(f'<br />{esc(line)}' for line in others)}</td></tr>")
        if pg.get("failed"):
            rows.append(f"<tr class='failed'><td class='num'>{esc(pg.get('label') or '')}</td><td colspan='3'>這一頁未完成比對，不能視為沒有差異。</td></tr>")

    notes = result.get("notes") or {}
    body_rows = "\n".join(rows) if rows else f"<tr><td colspan='4' class='empty'>{esc(notes.get('result') or NOTHING_FOUND)}</td></tr>"
    remarks = "".join(f"<div class='remark {kind}'>{esc(notes[kind])}{f'<br />{esc(more)}' if more else ''}</div>"
                      for kind, more in (("failed", ""), ("unread", notes.get("unread_where", ""))) if notes.get(kind))

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<title>FoldPDF 檔案比對差異報告</title>
<style>
  body {{ font-family: "Microsoft JhengHei", "Noto Sans TC", sans-serif; color: #202124; background: #f5f7fa; margin: 0; padding: 24px; }}
  .card {{ max-width: 980px; margin: 0 auto; background: #fff; border: 1px solid #dce3ec; border-radius: 10px; padding: 24px; }}
  h1 {{ margin: 0 0 6px; font-size: 20px; color: #0b2239; }}
  .meta {{ color: #5f6b7a; font-size: 13px; margin-bottom: 16px; }}
  .stats {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 18px; }}
  .stat {{ background: #f5f7fa; border: 1px solid #dce3ec; border-radius: 8px; padding: 10px 12px; }}
  .stat span {{ display: block; font-size: 12px; color: #5f6b7a; }}
  .stat strong {{ font-size: 18px; color: #00695f; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ border: 1px solid #dce3ec; padding: 8px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f0f4f8; color: #0b2239; }}
  td.num {{ white-space: nowrap; width: 78px; }}
  td.old {{ background: #fff7f7; }}
  td.new {{ background: #f3fcf8; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-weight: 600; font-size: 12px; white-space: nowrap; }}
  .remark {{ margin: 0 0 12px; padding: 10px 12px; border: 1px solid #f59e0b; border-radius: 8px; background: #fffbeb; color: #78350f; font-size: 13px; line-height: 1.6; }}
  .remark.failed {{ border-color: #dc2626; background: #fef2f2; color: #7f1d1d; font-weight: 600; }}
  tr.alert td {{ background: #fffbeb; color: #78350f; }}
  tr.failed td {{ background: #fef2f2; color: #7f1d1d; font-weight: 600; }}
  .empty {{ text-align: center; color: #047857; font-weight: 600; padding: 20px; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .card {{ border: 0; padding: 0; }} }}
</style>
</head>
<body>
  <div class="card">
    <h1>FoldPDF 檔案比對差異報告</h1>
    <div class="meta">
      舊版：{esc(str(result.get('old_name', '')))}（{int(result.get('old_pages', 0))} 頁） ／
      新版：{esc(str(result.get('new_name', '')))}（{int(result.get('new_pages', 0))} 頁）<br />
      產生時間：{esc(str(result.get('generated_at', '')))}（100% 本機離線比對）
    </div>
    <div class="stats">
      <div class="stat"><span>差異總數</span><strong>{int(summary.get('total_changes', 0))} 處</strong></div>
      <div class="stat"><span>變更頁數</span><strong>{int(summary.get('pages_changed', 0))} / {int(result.get('total_pages', 0))} 頁</strong></div>
      <div class="stat"><span>修改 / 新增 / 刪除 / 移動</span><strong>{int(summary.get('replaced', 0))} / {int(summary.get('inserted', 0))} / {int(summary.get('deleted', 0))} / {int(summary.get('moved', 0))}</strong></div>
      <div class="stat"><span>純視覺差異</span><strong>{int(summary.get('visual_only', 0))} 處</strong></div>
    </div>
    {remarks}
    <table>
      <thead>
        <tr><th>頁碼</th><th>類型</th><th>舊版內容</th><th>新版內容</th></tr>
      </thead>
      <tbody>
        {body_rows}
      </tbody>
    </table>
  </div>
</body>
</html>
"""
