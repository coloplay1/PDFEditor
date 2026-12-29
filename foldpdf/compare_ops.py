"""100% offline PDF comparison engine (text line diff + visual pixel diff + HTML report)."""

from __future__ import annotations

import difflib
import html
import io
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pypdfium2 as pdfium
from PIL import Image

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


def _extract_doc_pages(path: str | Path, password: str = "") -> list[dict[str, Any]]:
    """Extract per-page visual dimensions, and text lines."""
    pages: list[dict[str, Any]] = []
    with _PDFIUM_LOCK:
        doc = _open_pdfium(path, password=password)
        try:
            for idx in range(len(doc)):
                page = doc[idx]
                try:
                    w, h = page.get_size()
                    textpage = page.get_textpage()
                    try:
                        lines = _visual_lines(textpage, page, reader=False)
                    finally:
                        textpage.close()
                    pages.append(
                        {
                            "index": idx,
                            "width": round(float(w), 2),
                            "height": round(float(h), 2),
                            "lines": lines,
                        }
                    )
                finally:
                    page.close()
        finally:
            doc.close()
    return pages


def _norm_key(text: str, ignore_whitespace: bool) -> str:
    if ignore_whitespace:
        return " ".join(text.split())
    return text.rstrip("\r\n")


def _box_of(line: dict[str, Any]) -> dict[str, float]:
    return {
        "nx": round(float(line.get("nx", 0.0)), 5),
        "ny": round(float(line.get("ny", 0.0)), 5),
        "nw": round(float(line.get("nw", 0.0)), 5),
        "nh": round(float(line.get("nh", 0.0)), 5),
    }


SCALE = 1.5  # Pixels per point
SHIFT = 5  # Points by which a page without words may have moved as a whole, about 1.8 mm
IGNORED_SHIFT = 3  # As much is left by another printer driver or export, and nobody means it
CELL, BLOCK, NEAR = 8, 24, 4  # Marks are looked for in cells, places in blocks, and marks within some cells share a frame
MOST_PLACES = 14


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


class _Look:
    """One of the pages as a picture, with what is asked of it again and again"""

    def __init__(self, picture: Image.Image, words: list[dict[str, float]], known: list[dict[str, float]]):
        self.colors = np.asarray(picture, dtype=np.int16)
        self.gray = np.asarray(picture.convert("L"), dtype=np.int16)
        self.high, self.low = _around(self.gray, np.maximum), _around(self.gray, np.minimum)
        self.words = self._area(words, 2)    # They say the same in both files, so only another color or weight counts.
        self.known = self._area(known, CELL)  # Changed words are in the list already.

    def _area(self, boxes: list[dict[str, float]], margin: int) -> np.ndarray:
        area = np.zeros(self.gray.shape, dtype=bool)
        h, w = area.shape
        for box in boxes:
            x0, y0, x1, y1 = (round(v) for v in (box["nx"] * w, box["ny"] * h, (box["nx"] + box["nw"]) * w, (box["ny"] + box["nh"]) * h))
            area[max(0, y0 - margin):y1 + margin, max(0, x0 - margin):x1 + margin] = True
        return area


def _differs(one: _Look, other: _Look, dx: int, dy: int) -> np.ndarray:
    """Where a page differs from the other one when that is moved"""
    gray, high, low = (_moved(part, dx, dy) for part in (other.gray, other.high, other.low))
    edges = (one.gray > high + 55) | (one.gray < low - 55) | (gray > one.high + 55) | (gray < one.low - 55)
    edges &= ~(one.words | _moved(other.words, dx, dy, 0))
    # Pale marks, other colors and bold letters: areas, not edges, so the mean of some neighbouring letters is what counts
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


def _whole_page_shift(old: np.ndarray, new: np.ndarray) -> tuple[int, int]:
    """How far a page without words moved, in pixels"""
    def best(a, b, ys, xs):
        return min((float(np.abs(a - _moved(b, dx, dy)).mean()), dy, dx) for dy in ys for dx in xs)

    edge = round(SHIFT * SCALE) + 1
    half = range(-(edge // 2), edge // 2 + 1)
    _, dy, dx = best(old[::2, ::2], new[::2, ::2], half, half)
    rest, dy, dx = best(old, new, range(2 * dy - 1, 2 * dy + 2), range(2 * dx - 1, 2 * dx + 2))
    return (dx, dy) if rest < np.abs(old - new).mean() * 0.6 else (0, 0)


def _visual_changes(
    old_look: Image.Image, new_look: Image.Image, pairs: list[tuple[dict, dict]], old_known: list[dict], new_known: list[dict]
) -> tuple[list[tuple[dict[str, float], dict[str, float], float]], float]:
    """The areas that look different, as boxes on both pages with their share of the page, and how far everything moved in mm.

    pairs: lines that say the same in both files. They tell where things moved to: below a picture that became smaller
    everything stands higher, and nobody would call that a change. known: changed words, which are in the list already.
    """
    w, h = old_look.size
    if max(abs(w - new_look.width), abs(h - new_look.height)) <= 2:
        w, h = min(w, new_look.width), min(h, new_look.height)
        old_look, new_look = old_look.crop((0, 0, w, h)), new_look.crop((0, 0, w, h))  # Rounded sizes. Scaling would blur every letter.
    else:
        new_look = new_look.resize((w, h), Image.Resampling.BILINEAR)
    if old_look.tobytes() == new_look.tobytes():
        return [], 0.0
    old = _Look(old_look, [a for a, _ in pairs], old_known)
    new = _Look(new_look, [b for _, b in pairs], new_known)
    # From the new page to the old one, the most usual first
    steps = Counter((round((a["nx"] - b["nx"]) * w), round((a["ny"] - b["ny"]) * h)) for a, b in pairs)
    if len(pairs) < 3:
        steps[_whole_page_shift(old.gray, new.gray)] += 1
    places = [(0, 0)]
    for place, _ in steps.most_common():
        if len(places) < MOST_PLACES and place not in places:
            places.append(place)
    apart = [max(abs(dx), abs(dy)) / SCALE for dx, dy in steps]
    alike = max(steps) and all(max(abs(a - b) for a, b in zip(one, next(iter(steps)))) <= 2 for one in steps)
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

    found, there = [], []
    for box in _regions(marks):
        dx, dy = step(used, box)
        there.append((box[0] - dx, box[1] - dy, box[2] - dx, box[3] - dy))
        found.append((framed(*box), framed(*there[-1]), (box[2] - box[0]) * (box[3] - box[1]) / (w * h)))
    for box in _regions(back_marks):  # What is only on the new page and stands where nothing of the old one went
        if any(box[0] < b[2] + CELL and b[0] < box[2] + CELL and box[1] < b[3] + CELL and b[1] < box[3] + CELL for b in there):
            continue
        dx, dy = step(back_used, box)
        found.append((framed(box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy), framed(*box), (box[2] - box[0]) * (box[3] - box[1]) / (w * h)))
    return found, moved


def _line_by_line(old: list[str], new: list[str]) -> list[tuple[str, int, int, int, int]]:
    """Splits lines that changed together into one change for every line that still resembles its old self.

    Returns steps like those of difflib, counted from the start of both lists.
    """
    whole = [("replace", 0, len(old), 0, len(new))]
    if len(old) * len(new) < 2 or len(old) * len(new) > 1600:
        return whole
    alike = [[0.0] * len(new) for _ in old]
    for j, after in enumerate(new):
        matcher = difflib.SequenceMatcher(None, b=after, autojunk=False)
        for i, before in enumerate(old):
            matcher.set_seq1(before)
            if matcher.real_quick_ratio() > 0.5 and matcher.quick_ratio() > 0.5:
                share = matcher.ratio()
                alike[i][j] = share if share > 0.5 else 0.0
    best = [[0.0] * (len(new) + 1) for _ in range(len(old) + 1)]
    for i in range(len(old) - 1, -1, -1):
        for j in range(len(new) - 1, -1, -1):
            pair = best[i + 1][j + 1] + alike[i][j] if alike[i][j] else 0.0
            best[i][j] = max(best[i + 1][j], best[i][j + 1], pair)
    steps, i, j, from_i, from_j = [], 0, 0, 0, 0

    def between(to_i, to_j):
        if to_i > from_i or to_j > from_j:
            steps.append(("insert" if to_i == from_i else "delete" if to_j == from_j else "replace", from_i, to_i, from_j, to_j))

    while i < len(old) and j < len(new):
        if alike[i][j] and best[i][j] == best[i + 1][j + 1] + alike[i][j]:
            between(i, j)
            steps.append(("replace", i, i + 1, j, j + 1))
            i, j = i + 1, j + 1
            from_i, from_j = i, j
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    between(len(old), len(new))
    return steps


def _join_moved(changes: list[dict[str, Any]]) -> int:
    """The same words taken out here and put in there were moved. Joins such pairs of a page and returns how many."""
    plain = lambda text: "".join(text.split())
    moved = 0
    for gone in [chg for chg in changes if chg["kind"] == "delete"]:
        words = plain(gone["old_text"])
        there = next((chg for chg in changes if chg["kind"] == "insert" and len(words) > 1 and plain(chg["new_text"]) == words), None)
        if there:
            gone.update(kind="move", new_text=there["new_text"], new_boxes=there["new_boxes"])
            changes.remove(there)
            moved += 1
    return moved


def compare_pdfs(
    old_path: str | Path,
    new_path: str | Path,
    *,
    old_name: str = "",
    new_name: str = "",
    old_password: str = "",
    new_password: str = "",
    ignore_whitespace: bool = True,
    visual_diff: bool = True,
) -> dict[str, Any]:
    """Compare two PDFs page-by-page using text line diff + optional visual pixel diff."""
    old_p = Path(old_path)
    new_p = Path(new_path)
    old_pages = _extract_doc_pages(old_p, password=old_password)
    new_pages = _extract_doc_pages(new_p, password=new_password)

    old_count = len(old_pages)
    new_count = len(new_pages)
    total_pages = max(old_count, new_count)

    # Pages are drawn one pair at a time, so that long documents do not fill the memory.
    def looks(index: int) -> tuple[Image.Image, Image.Image]:
        with _PDFIUM_LOCK:
            pair = []
            for doc in drawn:
                page = doc[index]
                try:
                    pair.append(_picture(page))
                finally:
                    page.close()
        return pair[0], pair[1]

    drawn: list[pdfium.PdfDocument] = []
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

    for idx in range(total_pages):
        old_pg = old_pages[idx] if idx < old_count else None
        new_pg = new_pages[idx] if idx < new_count else None
        page_num = idx + 1

        if old_pg is None and new_pg is not None:
            added_pages += 1
            pages_changed += 1
            change_seq += 1
            pages_out.append(
                {
                    "page_number": page_num,
                    "status": "added",
                    "old_page_index": None,
                    "new_page_index": idx,
                    "old_width": 0,
                    "old_height": 0,
                    "new_width": new_pg["width"],
                    "new_height": new_pg["height"],
                    "visual_changed": True,
                    "changes": [
                        {
                            "id": f"chg_{change_seq}",
                            "kind": "insert",
                            "page_number": page_num,
                            "old_text": "",
                            "new_text": f"新版新增第 {page_num} 頁",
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
                    "status": "removed",
                    "old_page_index": idx,
                    "new_page_index": None,
                    "old_width": old_pg["width"],
                    "old_height": old_pg["height"],
                    "new_width": 0,
                    "new_height": 0,
                    "visual_changed": True,
                    "changes": [
                        {
                            "id": f"chg_{change_seq}",
                            "kind": "delete",
                            "page_number": page_num,
                            "old_text": f"舊版第 {page_num} 頁已於新版刪除",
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
        old_lines = old_pg["lines"]
        new_lines = new_pg["lines"]
        old_keys = [_norm_key(ln["text"], ignore_whitespace) for ln in old_lines]
        new_keys = [_norm_key(ln["text"], ignore_whitespace) for ln in new_lines]

        matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
        changes: list[dict[str, Any]] = []
        steps = []
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "replace":
                steps += [(kind, i1 + a, i1 + b, j1 + c, j1 + d) for kind, a, b, c, d in _line_by_line(old_keys[i1:i2], new_keys[j1:j2])]
            elif tag != "equal":
                steps.append((tag, i1, i2, j1, j2))
        for tag, i1, i2, j1, j2 in steps:
            old_slice = old_lines[i1:i2]
            new_slice = new_lines[j1:j2]
            old_txt = " ".join(ln["text"].strip() for ln in old_slice if ln["text"].strip())
            new_txt = " ".join(ln["text"].strip() for ln in new_slice if ln["text"].strip())
            if not old_txt and not new_txt:
                continue
            change_seq += 1
            if tag == "replace":
                replaced += 1
            elif tag == "insert":
                inserted += 1
            elif tag == "delete":
                deleted += 1
            changes.append(
                {
                    "id": f"chg_{change_seq}",
                    "kind": tag,
                    "page_number": page_num,
                    "old_text": old_txt[:400],
                    "new_text": new_txt[:400],
                    "old_boxes": [_box_of(ln) for ln in old_slice],
                    "new_boxes": [_box_of(ln) for ln in new_slice],
                }
            )

        joined = _join_moved(changes)
        moved_text, inserted, deleted = moved_text + joined, inserted - joined, deleted - joined

        visual_changed = False
        if visual_diff:
            pairs = [(old_lines[i1 + k], new_lines[j1 + k]) for tag, i1, i2, j1, _ in matcher.get_opcodes() if tag == "equal" for k in range(i2 - i1)]
            pairs += [(a, b) for chg in changes if chg["kind"] == "move" for a, b in zip(chg["old_boxes"], chg["new_boxes"])]
            areas, moved = _visual_changes(*looks(idx), [(a, b) for a, b in pairs if a["nw"] and b["nw"]],
                                           [box for chg in changes for box in chg["old_boxes"]], [box for chg in changes for box in chg["new_boxes"]])
            visual_changed = bool(areas or moved)
            if moved:
                areas.insert(0, (None, None, 0.0))
            for box, there, share in areas:
                visual_only += 1
                change_seq += 1
                changes.append(
                    {
                        "id": f"chg_{change_seq}",
                        "kind": "visual",
                        "page_number": page_num,
                        "old_text": f"影像或版面差異（約占頁面 {max(0.1, round(share * 100.0, 1))}%）" if box else "整頁內容的位置不同",
                        "new_text": "圖片、印章、簽名、顏色或文字樣式有變動" if box else f"整頁移動約 {moved:.1f} mm",
                        "old_boxes": [box] if box else [],
                        "new_boxes": [there] if box else [],
                    }
                )

        size_diff = (
            abs(old_pg["width"] - new_pg["width"]) > 2.0
            or abs(old_pg["height"] - new_pg["height"]) > 2.0
        )
        if size_diff and not changes:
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

        status = "changed" if changes else "same"
        if status != "same":
            pages_changed += 1

        pages_out.append(
            {
                "page_number": page_num,
                "status": status,
                "old_page_index": idx,
                "new_page_index": idx,
                "old_width": old_pg["width"],
                "old_height": old_pg["height"],
                "new_width": new_pg["width"],
                "new_height": new_pg["height"],
                "visual_changed": visual_changed,
                "changes": changes,
            }
        )

    with _PDFIUM_LOCK:
        for doc in drawn:
            doc.close()
    total_changes = replaced + inserted + deleted + moved_text + visual_only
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
            "identical": total_changes == 0,
        },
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
            label, fg, bg = kind_labels.get(chg.get("kind", "replace"), ("變更", "#374151", "#f3f4f6"))
            rows.append(
                f"<tr>"
                f"<td class='num'>第 {int(pg['page_number'])} 頁</td>"
                f"<td><span class='badge' style='color:{fg};background:{bg}'>{esc(label)}</span></td>"
                f"<td class='old'>{esc(chg.get('old_text') or '—')}</td>"
                f"<td class='new'>{esc(chg.get('new_text') or '—')}</td>"
                f"</tr>"
            )

    body_rows = (
        "\n".join(rows)
        if rows
        else "<tr><td colspan='4' class='empty'>兩份 PDF 內容完全一致，未偵測到任何差異。</td></tr>"
    )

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
