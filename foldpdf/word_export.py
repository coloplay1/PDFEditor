"""Offline DOCX export from a read-only snapshot of a FoldPDF tab."""
from __future__ import annotations

import io
import logging
import math
import re
import threading
import unicodedata
from bisect import bisect_right
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from .editor_ops import _text_turn, _visual_lines, apply_annotations, upright_text_blocks
from .page_turn import turned_box
from .pdf_engine import _PDFIUM_LOCK, PDFEngineError

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class Cancelled(Exception):
    pass


class ExportProgress:
    """A single conversion per desktop, with cancellation between pages."""

    def __init__(self):
        self.lock = threading.Lock()
        self.job = None
        self.status = {}

    def start(self, job, total):
        with self.lock:
            if self.job:
                raise PDFEngineError("已有 Word 匯出作業進行中。")
            if not job:
                raise PDFEngineError("缺少匯出作業編號。")
            self.job = job
            self.status = dict(total=total, done=0, cancelled=False)

    def poll(self, job, cancel=False):
        with self.lock:
            if not self.job or self.job != job:
                return {}
            if cancel:
                self.status["cancelled"] = True
            return self.status.copy()

    def update(self, done):
        with self.lock:
            if self.status["cancelled"]:
                raise Cancelled
            self.status["done"] = done

    def finish(self):
        with self.lock:
            self.job = None
            self.status = {}


def _read_page(pdf, index, editable):
    """The last values: how far the page was turned so that its text is upright, as Word has no lines on their side, and
    whether that text was recognized on a scan before."""
    with _PDFIUM_LOCK, closing(pdf[index]) as page:
        turn, recognized = 0, False
        if editable:
            with closing(page.get_textpage()) as text:
                turn = -_text_turn(text, page) % 360
                recognized = _was_recognized(text)
            if turn:
                page.set_rotation((page.get_rotation() + turn) % 360)
        w, h = page.get_size()
        if min(w, h) <= 0:
            raise PDFEngineError(f"第 {index+1} 頁的尺寸無效。")
        blocks, images = [], []
        if editable:
            with closing(page.get_textpage()) as text:
                blocks = _visual_lines(text, page)
            left, bottom, right, top = page.get_bbox()
            for obj in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE], max_depth=1):
                bounds = getattr(obj, "get_bounds", None) or obj.get_pos
                x, y, r, t = bounds()
                rect = {0: (x-left, top-t, r-left, top-y), 90: (y-bottom, x-left, t-bottom, r-left),
                        180: (right-r, y-bottom, right-x, t-bottom),
                        270: (top-t, right-r, top-y, right-x)}[page.get_rotation()]
                a, b, c, d = rect
                if c-a > 12 and d-b > 12:
                    images.append((max(0, a/w), max(0, b/h), min(1, c/w), min(1, d/h)))
        # Bound memory for architectural drawings and unusually large page sizes.
        scale = min(2.5 if not blocks else 1.7, 3000 / max(w, h))
        with closing(page.render(scale=scale)) as bitmap:
            image = bitmap.to_pil().convert("RGB")
    return w, h, blocks, images, image, turn, recognized


def _was_recognized(text):
    """Whether the text of a page was read from the picture of it. The caller holds the lock.

    Such text is not seen, and each line was made narrower or wider to fit what is. Text that is only no longer seen,
    since its page became a picture, keeps the shape and the sizes it was set in.
    """
    raw = pdfium.raw
    if not hasattr(raw, "FPDFText_GetTextObject"):
        return False
    count, fitted, seen = text.count_chars(), 0, 0
    for i in range(0, count, max(1, count // 200)):
        obj = raw.FPDFText_GetTextObject(text, i)
        if not obj:
            continue
        if raw.FPDFTextObj_GetTextRenderMode(obj) != 3:
            return False
        shape = raw.FS_MATRIX()
        raw.FPDFText_GetMatrix(text, i, shape)
        seen += 1
        fitted += abs(math.hypot(shape.a, shape.b) - math.hypot(shape.c, shape.d)) > .01 * math.hypot(shape.c, shape.d)
    return fitted > .25 * seen


def _ems(text):
    """About how wide a text is, in the size of its letters"""
    return sum(1 if unicodedata.east_asian_width(ch) in "WFA" else stringWidth(ch, "Helvetica", 1) for ch in text)


def _letter_body(blocks):
    """The part of an official letter that says what it is about, without the address above and the copies below"""
    top = min((b["ny"] for b in blocks if re.match(r"(?:主旨|說明|公告事項|擬辦)\s*[：:]", b["text"])), default=None)
    if top is None:
        return []
    end = min((b["ny"] for b in blocks if b["ny"] > top and re.match(r"(?:正本|副本|抄本)\s*[：:]", b["text"])), default=2)
    return [b for b in blocks if top - .005 <= b["ny"] < end - .005]


_MARKS = tuple("，。、；：？！）」』】》（「『【《")


def _even_sizes(blocks, width):
    """Sizes for recognized lines. width is that of the page in points.

    How tall a line was found depends on its letters: "summer" comes out at two thirds of "Delivery" in the same size.
    How wide it is tells more. What is nearly the same size then becomes the same, and bold is only what stands out
    from the text that most of the page is set in.
    """
    for block in blocks:
        tall, text = block.get("font_size", 11), block["text"]
        # Marks such as ，or 。fill only a part of their square, which counts at the ends of a line.
        ems = _ems(text) - .5 * (text[-1:] in _MARKS) - .2 * (text[:1] in _MARKS)
        wide = (block["nw"] * width - .35 * tall) / max(.5, ems)
        # Much wider than tall: the letters are set apart, and the spaces between them were not recognized.
        block["font_size"] = tall if wide > 1.35 * tall else max(4, wide)
    long = {id(b): _ems(b["text"]) for b in blocks}
    sizes, rest = [], list(blocks)
    while rest:
        # Short lines tell less. They take the size of longer ones that is nearest.
        some = [b for b in rest if long[id(b)] >= 8] or rest
        near = max(([b for b in some if abs(b["font_size"] - a["font_size"]) <= .09 * a["font_size"]] for a in some),
                   key=lambda found: sum(long[id(b)] for b in found))
        ordered = sorted(b["font_size"] for b in near for _ in range(1 + int(long[id(b)])))
        sizes.append(ordered[len(ordered) // 2])
        taken = {id(b) for b in near}
        rest = [b for b in rest if id(b) not in taken]
        for block in near:
            block["even"] = sizes[-1]
        if not any(long[id(b)] >= 8 for b in rest):
            for block in rest:
                best = min(sizes, key=lambda size: abs(size - block["font_size"]))
                if abs(best - block["font_size"]) <= .16 * best:
                    block["even"] = best
            rest = [b for b in rest if "even" not in b]
    def weigh(some):
        weight = defaultdict(float)
        for block in some:
            weight[block["even"]] += long[id(block)]
        return weight
    weight = weigh(blocks)
    body_weight = weigh(_letter_body(blocks)) or weight
    body = max(body_weight, key=body_weight.get, default=0)
    total = sum(weight.values())
    for block in blocks:
        size = block.pop("even")
        # Anything larger still is a signature or a stamp, which is large and not bold. What a good part of the page is
        # set in is no heading either, even where small print takes up more.
        block.update(font_size=size, bold=1.25 * body <= size < 3 * body and weight[size] < .2 * total, recognized=True)


def _center(block):
    return block["nx"] + block["nw"]/2, block["ny"] + block["nh"]/2


def _apply_text(blocks, edits, turn=0):
    # Replace even an empty edit. Re-extracting text from a painted overlay
    # could otherwise resurrect the covered original in Word.
    for edit in edits:
        if way := (turn + int(edit.get("turn") or 0)) % 360:  # An edit may lie turned on the page itself.
            a, b, c, d = turned_box((edit["nx"], edit["ny"], edit["nx"] + edit["nw"], edit["ny"] + edit["nh"]), way)
            edit = {**edit, "nx": a, "ny": b, "nw": c - a, "nh": d - b}
        if edit["type"] == "text_edit":
            x, y = edit["nx"], edit["ny"]
            blocks[:] = [b for b in blocks if not (
                x <= _center(b)[0] <= x + edit["nw"] and y <= _center(b)[1] <= y + edit["nh"])]
        if edit.get("text"):
            blocks.append(edit.copy())


def _runs(row):
    edges = np.flatnonzero(np.diff(row.astype(np.int8), prepend=0, append=0))
    return zip(edges[::2], edges[1::2])


def _centers(positions, tolerance=3):
    """Collapse adjacent pixels of one stroke into a single coordinate."""
    group = []
    for pos in sorted(positions):
        if group and pos > group[-1] + tolerance:
            yield (group[0] + group[-1]) // 2
            group = []
        group.append(int(pos))
    if group:
        yield (group[0] + group[-1]) // 2


def _separators(mask):
    """Thin strokes crossing at least 92% of a row or column interval."""
    return [(l+r-1)//2 for l, r in _runs(mask.mean(axis=0) >= .92) if r-l <= 8]


def _spans(vertical, horizontal):
    """Join adjacent cells only when all missing edges form a rectangle."""
    rows, cols = len(vertical), len(horizontal[0])
    visited = set()
    spans = []
    for i in range(rows):
        for j in range(cols):
            if (i, j) in visited:
                continue
            pending = [(i, j)]
            group = set()
            while pending:
                r, c = pending.pop()
                if (r, c) in group:
                    continue
                group.add((r, c))
                if c and not vertical[r][c-1]:
                    pending.append((r, c-1))
                if c+1 < cols and not vertical[r][c]:
                    pending.append((r, c+1))
                if r and not horizontal[r-1][c]:
                    pending.append((r-1, c))
                if r+1 < rows and not horizontal[r][c]:
                    pending.append((r+1, c))
            visited.update(group)
            if len(group) < 2:
                continue
            bottom = max(r for r, _ in group)
            right = max(c for _, c in group)
            if min(c for _, c in group) < j or len(group) != (bottom-i+1)*(right-j+1):
                continue
            if any(any(vertical[r][j:right]) for r in range(i, bottom+1)):
                continue
            if any(any(horizontal[r][j:right+1]) for r in range(i, bottom)):
                continue
            spans.append((i, j, bottom, right))
    return spans


def _grid_region(ink, left, right, top, bottom):
    """Reconstruct missing separators from the other rows and columns."""
    height, width = ink.shape
    crop = ink[top:bottom+1, left:right]
    minimum = max(16, crop.shape[1] // 12)
    partial = []
    for y in np.flatnonzero(crop.sum(axis=1) >= minimum):
        if any(r-l >= minimum for l, r in _runs(crop[y])):
            partial.append(y)
    ys = list(_centers(partial))
    if len(ys) < 3 or len(ys) > 400 or min(np.diff(ys)) < 8:
        return
    bars = [_separators(crop[a:b+1]) for a, b in zip(ys, ys[1:])]
    if any(len(line) < 2 or line[0] > 5 or line[-1] < crop.shape[1]-5 for line in bars):
        return
    xs = list(_centers(x for line in bars for x in line))
    if not 3 <= len(xs) <= 64 or min(np.diff(xs)) < 8:
        return
    vertical = [[any(abs(x-v) <= 3 for v in line) for x in xs[1:-1]] for line in bars]
    horizontal = [[crop[max(0, y-2):y+3, a:b].any(axis=0).mean() >= .92
                   for a, b in zip(xs, xs[1:])] for y in ys[1:-1]]
    if not all(any(edges) for edges in horizontal):
        return
    spans = _spans(vertical, horizontal)
    yield [(left+x)/width for x in xs], [(top+y)/height for y in ys], spans


def _grids(image):
    """Use both dark and faint rules so a shaded header does not swallow the first row."""
    gray = np.asarray(image.convert("L"))
    candidates = [grid for threshold in (128, 211) for grid in _find_grids(gray < threshold)]
    accepted = []
    for grid in sorted(candidates, key=lambda g: (g[0][-1]-g[0][0])*(g[1][-1]-g[1][0]), reverse=True):
        xs, ys, _ = grid
        if any(min(r, xs[-1]) - max(l, xs[0]) > .005 and min(d, ys[-1]) - max(t, ys[0]) > .005
               for l, t, r, d in accepted):
            continue
        accepted.append((xs[0], ys[0], xs[-1], ys[-1]))
        yield grid


def _find_grids(ink):
    """Find independent ruled tables, even when several share the same width."""
    minimum = max(40, ink.shape[1] // 9)
    groups = {}
    for y in np.flatnonzero(ink.sum(axis=1) >= minimum):
        for x0, x1 in _runs(ink[y]):
            if x1 - x0 < minimum:
                continue
            key = next(((a, b) for a, b in groups if abs(a-x0) < 4 and abs(b-x1) < 4), (x0, x1))
            groups.setdefault(key, []).append(y)
    for (a, b), positions in groups.items():
        rows = list(_centers(positions))
        start = 0
        for i, y in enumerate(rows):
            if i+1 < len(rows):
                band = ink[y:rows[i+1]+1, a:b]
                if (band[:, :5].any(axis=1).mean() >= .92 and
                        band[:, -5:].any(axis=1).mean() >= .92):
                    continue
            top = rows[start]
            start = i+1
            if y-top >= 16:
                yield from _grid_region(ink, a, b, top, y)


def _rows(blocks):
    rows = []
    for block in sorted(blocks, key=lambda b: _center(b)[1]):
        if rows:
            first = rows[-1][0]
            if abs(_center(block)[1]-_center(first)[1]) < max(block["nh"], first["nh"]) * .44:
                rows[-1].append(block)
                continue
        rows.append([block])
    return [sorted(row, key=lambda b: b["nx"]) for row in rows]


# Keep lists and headings separate, even when they share the body font.
_LIST = re.compile(r"^(?:[•●‧▪◆■‣✓★–—]|[-*]\s|[（(]?[0-9一二三四五六七八九十]+[.)）、．]|第.{1,5}[章節條])")


# What an item starts with when its next lines are set in, such as 主旨：, 一、 or (2)
_LABEL = re.compile(r"^(?:[\u3400-\u9fff]{1,4}：|[（(]?[0-9一二三四五六七八九十]+[.)）、．]\s*)(?=\S)")


def _set_in(group, b):
    """Whether a line goes on with an item whose first line starts further left or, as the start of a paragraph often
    does, further right. Every line before the last one reaches the edge of the text."""
    first, a = group[0], group[-1]
    em = a["nw"] / max(1, _ems(a["text"]))
    if b["nx"] + b["nw"] > a["nx"] + a["nw"] + 2.2 * em:
        return False
    if len(group) > 1:
        return abs(a["nx"] - b["nx"]) < .8 * em and abs(first["nx"] - b["nx"]) > .8 * em
    label = _LABEL.match(a["text"])
    if label and .8 * em < b["nx"] - a["nx"] < (_ems(label[0]) + .9) * em:
        return True
    return not label and 1.5 * em < a["nx"] - b["nx"] < 2.7 * em


def _wraps(group, b, line_width):
    a = group[-1]
    inside = _set_in(group, b)
    if b["ny"] - a["ny"] > 1.75 * max(a["nh"], inside * b["nh"]) or not (inside or abs(a["nx"]-b["nx"]) <= .018):
        return False
    if abs(a.get("font_size", 11)-b.get("font_size", 11)) > .1 * a.get("font_size", 11):
        return False
    # Recognized lines come out up to 1% of the page wider or narrower than they are, and not alike on every computer.
    if a["nw"] < line_width * .72 or any(x.get("type") == "textbox" for x in (a, b)):
        return False
    if a.get("align", "left") != "left" or b.get("align", "left") != "left":
        return False
    # A sentence may end at the edge of the text. Where the next line is set in, it still belongs to the same item.
    ends = a["text"].rstrip().endswith(tuple("。！？；：.!?;:")) and not (inside and b["nx"] > group[0]["nx"])
    return not (_LIST.match(b["text"]) or ends or (not inside and re.match(r"[\u3400-\u9fff]{1,4}：.", b["text"])))


def _as_line(row):
    """A row as one line. A recognized one may have come in pieces, such as at a wide comma."""
    if len(row) == 1:
        return row[0]
    first, last = row[0], row[-1]
    em = first["nw"] / max(1, _ems(first["text"]))
    if not all(b.get("recognized") for b in row) or any(b["nx"] - a["nx"] - a["nw"] > 1.3 * em for a, b in zip(row, row[1:])):
        return None
    return {**first, "nw": last["nx"] + last["nw"] - first["nx"], "nh": max(b["nh"] for b in row), "text": "".join(b["text"] for b in row)}


def _paragraphs(rows, line_width):
    """Group wrapped lines without adding spaces between Chinese characters."""
    group, lines = [], []
    for row in rows:
        line = _as_line(row)
        if group and not (line and lines[-1] and _wraps(lines, line, line_width)):
            yield group
            group, lines = [], []
        group.append(row)
        lines.append(line)
    if group:
        yield group


def _write_paragraph(p, lines, scale):
    for i, row in enumerate(lines):
        if i:
            before, after = lines[i-1][-1]["text"][-1:], row[0]["text"][:1]
            if before.isascii() and after.isascii() and before not in ("-", "/", " "):
                p.add_run(" ")
        _write_row(p, row, scale)


def _column_split(rows):
    """Find a persistent gutter with substantial, vertically overlapping text on both sides."""
    if len(rows) < 3:
        return None
    blocks = [b for row in rows for b in row]
    for cut in (.5, .46, .54):
        left = [b for b in blocks if b["nx"]+b["nw"] <= cut-.01]
        right = [b for b in blocks if b["nx"] >= cut+.01]
        if len(left)+len(right) != len(blocks) or min(len(left), len(right)) < 3:
            continue
        columns = (_rows(left), _rows(right))
        if any(len(col) < 3 or max(row[-1]["nx"]+row[-1]["nw"]-row[0]["nx"] for row in col) < .18
               for col in columns):
            continue
        top = max(col[0][0]["ny"] for col in columns)
        bottom = min(col[-1][0]["ny"] for col in columns)
        if bottom - top >= max(col[0][0]["nh"] for col in columns):
            return columns
    return None


def _text_elements(rows):
    if not rows:
        return
    columns = _column_split(rows)
    if columns:
        yield rows[0][0]["ny"], "columns", columns
    else:
        for lines in _paragraphs(rows, .82):
            yield lines[0][0]["ny"], "text", lines


def _reading_order(items):
    rows = []
    for top, kind, item in items:
        if kind != "text":
            yield from _text_elements(rows)
            rows = []
            yield top, kind, item
            continue
        # A heading, footer or full-width line bounds each two-column region.
        if rows:
            prev = rows[-1][0]
            old_size = prev.get("font_size", 11)
            changed = abs(item[0].get("font_size", 11) - old_size) > old_size * .25
            across = any(b["nx"] < .45 and b["nx"]+b["nw"] > .55 for b in item)
            was_across = any(b["nx"] < .45 and b["nx"]+b["nw"] > .55 for b in rows[-1])
            if (top - prev["ny"] > .058 or changed or
                    (across and not was_across and _column_split(rows)) or
                    (was_across and not across and len(item) >= 2)):
                yield from _text_elements(rows)
                rows = []
        rows.append(item)
    yield from _text_elements(rows)


def _write_columns(doc, columns, width, scale):
    # One borderless row keeps both streams independent and editable. Word
    # reads the whole first cell before the second, even for staggered lines.
    table = doc.add_table(rows=1, cols=2)
    table.autofit = False
    for cell, rows in zip(table.rows[0].cells, columns):
        cell.width = Pt(width/2)
        for i, lines in enumerate(_paragraphs(rows, .4)):
            p = cell.add_paragraph() if i else cell.paragraphs[0]
            _write_paragraph(p, lines, scale)


def _elements(blocks, images, image):
    """Produce a top-to-bottom stream of tables, illustrations and text rows."""
    items = []
    for xs, ys, spans in _grids(image):
        cells, other = defaultdict(list), []
        for b in blocks:
            x, y = _center(b)
            if xs[0] <= x < xs[-1] and ys[0] <= y < ys[-1]:
                cells[bisect_right(ys, y)-1, bisect_right(xs, x)-1].append(b)
            else:
                other.append(b)
        if len(cells) >= 2:
            for i, j, bottom, right in spans:
                for r in range(i, bottom+1):
                    for c in range(j, right+1):
                        if (r, c) != (i, j):
                            cells[i, j].extend(cells.pop((r, c), []))
            items.append((ys[0], "table", (xs, ys, cells, spans)))
            blocks = other
    for rect in dict.fromkeys(images):
        x, y, r, d = rect
        if x >= r or y >= d or (r-x)*(d-y) > .8:
            continue
        if not any(x < _center(b)[0] < r and y < _center(b)[1] < d for b in blocks):
            items.append((y, "image", rect))
    items.extend((row[0]["ny"], "text", row) for row in _rows(blocks))
    return _reading_order(sorted(items, key=lambda item: item[0]))


def _run(paragraph, block, scale):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", block["text"])
    run = paragraph.add_run(text)
    size = min(72, max(6, block.get("font_size", 11) * scale))
    run.font.name = "Calibri"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "微軟正黑體")
    run.font.size = Pt(size)
    run.bold = block.get("bold", size >= 16)
    run.italic = block.get("italic", False)
    run.underline = block.get("underline", False)
    if re.fullmatch("#[a-fA-F0-9]{6}", block.get("color") or ""):
        run.font.color.rgb = RGBColor.from_string(block["color"][1:])


def _write_row(p, row, scale):
    for i, block in enumerate(row):
        if i:
            gap = block["nx"] - row[i-1]["nx"] - row[i-1]["nw"]
            if gap > .004:
                p.add_run("\t" if gap > .06 else " ")
        _run(p, block, scale)


def _table(doc, grid, width, height, scale):
    xs, ys, cells, spans = grid
    table = doc.add_table(rows=len(ys)-1, cols=len(xs)-1)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    widths = [Pt(width * (r-l)) for l, r in zip(xs, xs[1:])]
    for column, size in zip(table.columns, widths):
        column.width = size
    matrix = [row.cells for row in table.rows]
    for i, row in enumerate(table.rows):
        row.height = Pt((ys[i+1]-ys[i]) * height)
        for j, cell in enumerate(matrix[i]):
            cell.width = widths[j]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    for i, j, bottom, right in spans:
        matrix[i][j].merge(matrix[bottom][right])
    for (i, j), blocks in cells.items():
        p = matrix[i][j].paragraphs[0]
        for k, line in enumerate(_rows(blocks)):
            if k:
                p.add_run().add_break()
            _write_row(p, line, scale)


def _picture(doc, image, width, height):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    # A fixed line height clips inline images in Writer. Let the graphic set
    # its own line box and leave a little room for the section break.
    p.paragraph_format.line_spacing = 1.0
    run = p.add_run()
    run.font.size = Pt(1)
    factor = min(width/image.width, height/image.height)
    run.add_picture(buf, width=Pt(image.width*factor), height=Pt(image.height*factor))


def _section(doc, w, h, first, picture):
    section = doc.sections[0] if first else doc.add_section()
    if not first:
        doc.paragraphs[-1].paragraph_format.line_spacing = Pt(1)
    factor = min(1, 1580/max(w, h))
    w, h = max(72, w*factor), max(72, h*factor)
    section.orientation = WD_ORIENT.LANDSCAPE if w > h else WD_ORIENT.PORTRAIT
    section.page_width, section.page_height = Pt(w), Pt(h)
    margin = 0 if picture else min(30, min(w,h)*.05)
    section.left_margin = section.right_margin = Pt(margin)
    section.top_margin = section.bottom_margin = Pt(margin)
    section.header_distance = section.footer_distance = Pt(0)
    return w-2*margin, h-2*margin


def _line_height(lines, height, scale):
    """In points, for recognized lines: as far apart as they are on the page, with room for their letters"""
    size = min(72, max(6, max(b.get("font_size", 11) for row in lines for b in row) * scale))
    apart = (lines[-1][0]["ny"] - lines[0][0]["ny"]) * height / (len(lines) - 1) if len(lines) > 1 else 0
    return min(2.2 * size, max(1.2 * size, apart))


def _room(elements, height, scale):
    """How much of the space between the parts of a recognized page can stay so that it remains one page"""
    bottom, between = .05, 0
    for top, kind, item in elements:
        start = max(bottom, top)
        between += start - bottom
        if kind == "text":
            bottom = start + len(item) * _line_height(item, height, scale) / height
        elif kind == "table":
            bottom = start + item[1][-1] - item[1][0]
        elif kind == "image":
            bottom = start + item[3] - item[1]
        else:
            bottom = start + max(b["ny"] + b["nh"] for col in item for row in col for b in row) - top
    return max(0, min(1, 1 - (bottom - .97) / between)) if between else 1


def _editable(doc, blocks, images, image, width, height, scale, stats, recognized=False):
    bottom = .05
    elements = list(_elements(blocks, images, image))
    share = _room(elements, height, scale) if recognized else 1
    for top, kind, item in elements:
        was = bottom
        space = max(0, (top-bottom)*height*share - (0 if recognized else 3))
        if kind == "table":
            if space > 4:
                doc.add_paragraph().paragraph_format.line_spacing = Pt(space)
            _table(doc, item, width, height, scale)
            bottom = item[1][-1]
            stats["tables"] += 1
            stats["merged_cells"] += len(item[3])
        elif kind == "columns":
            if space > 4:
                doc.add_paragraph().paragraph_format.line_spacing = Pt(space)
            _write_columns(doc, item, width, scale)
            bottom = max(b["ny"]+b["nh"] for col in item for row in col for b in row)
            stats["columns"] += 1
        elif kind == "image":
            x, y, r, d = item
            bottom = d
            box = tuple(round(n*m) for n, m in zip(item, image.size * 2))
            if min(box[2]-box[0], box[3]-box[1]) > 3:
                _picture(doc, image.crop(box), width*(r-x), max(5, height*(d-y)))
        else:
            p = doc.add_paragraph()
            lines = item
            item = lines[0]
            bottom = max(b["ny"]+b["nh"] for b in lines[-1])
            p.paragraph_format.space_before = Pt(space)
            if recognized:
                # Fonts ask for more room than the page gave its lines, and that adds up to another page.
                line = _line_height(lines, height, scale)
                p.paragraph_format.line_spacing = Pt(round(line, 1))
                bottom = max(top, was) + len(lines) * line / height
            left = item[0]["nx"]
            right = item[-1]["nx"] + item[-1]["nw"]
            if item[0].get("align") == "center" or (left > .18 and abs(left+right-1) < .06):
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif item[0].get("align") == "right" or left > .68:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            else:
                inner = lines[1][0]["nx"] if len(lines) > 1 and abs(lines[1][0]["nx"] - left) > .012 else left
                p.paragraph_format.left_indent = Pt(max(0, inner-.07)*width)
                if inner != left:
                    p.paragraph_format.first_line_indent = Pt((max(.07, left) - max(.07, inner))*width)
            _write_paragraph(p, lines, scale)


def export_docx(source: Path, target: Path, indices, *, mode, ocr, annotations, progress):
    if mode not in ("editable", "layout"):
        raise PDFEngineError("無效的 Word 匯出模式。")
    if not indices:
        raise PDFEngineError("請至少選擇一頁。")
    doc = Document()
    normal = doc.styles["Normal"]
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0
    normal.font.size = Pt(10)
    doc.core_properties.author = "FoldPDF"
    doc.core_properties.comments = ""
    stats = dict(pages=len(indices), tables=0, merged_cells=0, columns=0, ocr_pages=[], image_pages=[], ocr_failed=[])
    edits = defaultdict(list)
    selected = set(indices)
    for item in annotations:
        idx = int(item.get("page_index", 0))
        if idx in selected:
            edits[idx].append(item)
    # For freehand marks and signatures preserve the whole visual page. Never
    # silently omit a signature or expose text underneath a pending cover.
    raster = {idx for idx, marks in edits.items()
              if mode == "layout" or any(m["type"] not in ("text_edit", "textbox") for m in marks)}
    if raster:
        overlay = source.with_suffix(".annotated.pdf")
        apply_annotations(source, overlay, [m for idx in raster for m in edits[idx]])
        source = overlay
    with _PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(str(source))
    try:
        for n, idx in enumerate(indices):
            progress.update(n)
            editable = mode == "editable" and idx not in raster
            w, h, blocks, images, image, turn, recognized = _read_page(pdf, idx, editable)
            is_blank = editable and not blocks and image.convert("L").getextrema()[0] == 255
            if editable and not blocks and ocr and not is_blank:
                try:
                    seen, blocks = upright_text_blocks(image, w, h)
                    if blocks:
                        if seen:  # The picture, the tables found in it and the edits are turned back with the text.
                            turn = -seen % 360
                            image = image.rotate(seen, expand=True)
                            if turn % 180:
                                w, h = h, w
                        stats["ocr_pages"].append(idx+1)
                        images, recognized = [], True
                except Exception:
                    logging.warning("Word OCR failed on page %d", idx+1)
                    stats["ocr_failed"].append(idx+1)
            if recognized:
                _even_sizes(blocks, w)
            if editable and (blocks or (is_blank and edits[idx])):
                _apply_text(blocks, edits[idx], turn)
                width, height = _section(doc, w, h, n == 0, False)
                _editable(doc, blocks, images, image, width, height, width/w, stats, recognized)
                if not blocks:
                    doc.add_paragraph()
            else:
                if editable and edits[idx]:
                    # A text box on an otherwise blank/image page still matters.
                    overlay = source.with_suffix(".boxes.pdf")
                    apply_annotations(source, overlay, edits[idx])
                    with _PDFIUM_LOCK, closing(pdfium.PdfDocument(str(overlay))) as temp:
                        image = _read_page(temp, idx, False)[4]
                width, height = _section(doc, w, h, n == 0, True)
                _picture(doc, image, width, height-8)
                stats["image_pages"].append(idx+1)
    finally:
        with _PDFIUM_LOCK:
            pdf.close()
    progress.update(len(indices))
    doc.save(target)
    return stats
