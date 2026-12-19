"""Offline DOCX export from a read-only snapshot of a FoldPDF tab."""
from __future__ import annotations

import io
import logging
import re
import threading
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

from .editor_ops import _get_ocr_engine, _OCR_LOCK, _visual_lines, apply_annotations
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
    with _PDFIUM_LOCK, closing(pdf[index]) as page:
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
    return w, h, blocks, images, image


def _ocr(image, height):
    engine = _get_ocr_engine()
    with _OCR_LOCK:
        lines, _ = engine(np.array(image))
    blocks = []
    for points, text, *_ in lines or []:
        if not text.strip():
            continue
        xs, ys = zip(*points)
        nh = (max(ys)-min(ys)) / image.height
        blocks.append(dict(nx=min(xs)/image.width, ny=min(ys)/image.height,
                           nw=(max(xs)-min(xs))/image.width, nh=nh,
                           font_size=nh * height * .85, text=text.strip()))
    return blocks


def _center(block):
    return block["nx"] + block["nw"]/2, block["ny"] + block["nh"]/2


def _apply_text(blocks, edits):
    # Replace even an empty edit. Re-extracting text from a painted overlay
    # could otherwise resurrect the covered original in Word.
    for edit in edits:
        if edit["type"] == "text_edit":
            x, y = edit["nx"], edit["ny"]
            blocks[:] = [b for b in blocks if not (
                x <= _center(b)[0] <= x + edit["nw"] and y <= _center(b)[1] <= y + edit["nh"])]
        if edit.get("text"):
            blocks.append(edit.copy())


def _runs(row):
    edges = np.flatnonzero(np.diff(row.astype(np.int8), prepend=0, append=0))
    return zip(edges[::2], edges[1::2])


def _grids(image):
    """Locate complete ruled grids in rendered coordinates, including rotated PDFs.

    Require matching horizontal spans and continuous vertical separators. A
    shaded block or a couple of underlines must not become a table.
    """
    ink = np.asarray(image.convert("L")) < 211
    h, w = ink.shape
    groups = {}
    minimum = max(40, w // 9)
    for y in np.flatnonzero(ink.sum(axis=1) >= minimum):
        for x0, x1 in _runs(ink[y]):
            if x1 - x0 < minimum:
                continue
            key = next(((a, b) for a, b in groups if abs(a-x0) < 4 and abs(b-x1) < 4), (x0, x1))
            rows = groups.setdefault(key, [])
            if not rows or y > rows[-1][-1] + 2:
                rows.append([y])
            else:
                rows[-1].append(y)

    for (a, b), rows in groups.items():
        ys = [int(np.mean(row)) for row in rows if len(row) <= 8]
        if len(ys) < 3:
            continue
        # A second table may have the same width but a different column layout.
        last, start = [], 0
        for i in range(len(ys)):
            xs = []
            if i+1 < len(ys) and ys[i+1]-ys[i] >= 8:
                bars = ink[ys[i]:ys[i+1]+1, a:b].mean(axis=0) >= .92
                xs = [a + (l+r-1)//2 for l, r in _runs(bars) if r-l <= 8]
                if not 3 <= len(xs) <= 64 or xs[0]-a > 5 or b-xs[-1] > 5:
                    xs = []
            if len(xs) == len(last) and all(abs(x-z) <= 3 for x, z in zip(xs, last)):
                continue
            if last and i-start >= 2:
                yield [x/w for x in last], [y/h for y in ys[start:i+1]]
            last, start = xs, i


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


def _elements(blocks, images, image):
    """Produce a top-to-bottom stream of tables, illustrations and text rows."""
    items = []
    for xs, ys in _grids(image):
        cells, other = defaultdict(list), []
        for b in blocks:
            x, y = _center(b)
            if xs[0] <= x < xs[-1] and ys[0] <= y < ys[-1]:
                cells[bisect_right(ys, y)-1, bisect_right(xs, x)-1].append(b)
            else:
                other.append(b)
        if len(cells) >= 2:
            items.append((ys[0], "table", (xs, ys, cells)))
            blocks = other
    for rect in dict.fromkeys(images):
        x, y, r, d = rect
        if x >= r or y >= d or (r-x)*(d-y) > .8:
            continue
        if not any(x < _center(b)[0] < r and y < _center(b)[1] < d for b in blocks):
            items.append((y, "image", rect))
    items.extend((row[0]["ny"], "text", row) for row in _rows(blocks))
    return sorted(items, key=lambda item: item[0])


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
    xs, ys, cells = grid
    table = doc.add_table(rows=len(ys)-1, cols=len(xs)-1)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    widths = [Pt(width * (r-l)) for l, r in zip(xs, xs[1:])]
    for column, size in zip(table.columns, widths):
        column.width = size
    for i, row in enumerate(table.rows):
        row.height = Pt((ys[i+1]-ys[i]) * height)
        for j, cell in enumerate(row.cells):
            cell.width = widths[j]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            p = cell.paragraphs[0]
            for k, line in enumerate(_rows(cells[i, j])):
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


def _editable(doc, blocks, images, image, width, height, scale):
    tables = 0
    bottom = .05
    for top, kind, item in _elements(blocks, images, image):
        space = max(0, (top-bottom)*height - 3)
        if kind == "table":
            if space > 4:
                doc.add_paragraph().paragraph_format.line_spacing = Pt(space)
            _table(doc, item, width, height, scale)
            bottom = item[1][-1]
            tables += 1
        elif kind == "image":
            x, y, r, d = item
            bottom = d
            box = tuple(round(n*m) for n, m in zip(item, image.size * 2))
            if min(box[2]-box[0], box[3]-box[1]) > 3:
                _picture(doc, image.crop(box), width*(r-x), max(5, height*(d-y)))
        else:
            p = doc.add_paragraph()
            bottom = max(b["ny"]+b["nh"] for b in item)
            p.paragraph_format.space_before = Pt(space)
            left = item[0]["nx"]
            right = item[-1]["nx"] + item[-1]["nw"]
            if item[0].get("align") == "center" or (left > .18 and abs(left+right-1) < .06):
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif item[0].get("align") == "right" or left > .68:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            else:
                p.paragraph_format.left_indent = Pt(max(0, left-.07)*width)
            _write_row(p, item, scale)
    return tables


def export_docx(source: Path, target: Path, indices, *, mode, ocr, annotations, progress):
    if mode not in ("editable", "layout"):
        raise PDFEngineError("無效的 Word 匯出模式。")
    if not indices:
        raise PDFEngineError("請至少選擇一頁。")
    doc = Document()
    normal = doc.styles["Normal"]
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.08
    normal.font.size = Pt(10)
    doc.core_properties.author = "FoldPDF"
    doc.core_properties.comments = ""
    stats = dict(pages=len(indices), tables=0, ocr_pages=[], image_pages=[], ocr_failed=[])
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
            w, h, blocks, images, image = _read_page(pdf, idx, editable)
            is_blank = editable and not blocks and image.convert("L").getextrema()[0] == 255
            if editable and not blocks and ocr and not is_blank:
                try:
                    blocks = _ocr(image, h)
                    if blocks:
                        stats["ocr_pages"].append(idx+1)
                        images = []
                except Exception:
                    logging.warning("Word OCR failed on page %d", idx+1)
                    stats["ocr_failed"].append(idx+1)
            if editable and (blocks or (is_blank and edits[idx])):
                _apply_text(blocks, edits[idx])
                width, height = _section(doc, w, h, n == 0, False)
                stats["tables"] += _editable(doc, blocks, images, image, width, height, width/w)
                if not blocks:
                    doc.add_paragraph()
            else:
                if editable and edits[idx]:
                    # A text box on an otherwise blank/image page still matters.
                    overlay = source.with_suffix(".boxes.pdf")
                    apply_annotations(source, overlay, edits[idx])
                    with _PDFIUM_LOCK, closing(pdfium.PdfDocument(str(overlay))) as temp:
                        _, _, _, _, image = _read_page(temp, idx, False)
                width, height = _section(doc, w, h, n == 0, True)
                _picture(doc, image, width, height-8)
                stats["image_pages"].append(idx+1)
    finally:
        with _PDFIUM_LOCK:
            pdf.close()
    progress.update(len(indices))
    doc.save(target)
    return stats
