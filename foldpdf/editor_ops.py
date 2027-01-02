"""Phase 2 & 3 PDF editing operations for FoldPDF (100% offline & commercial-safe).

Provides:
- Interactive vector & image annotations burn-in (highlight, underline, rect, ink,
  Traditional Chinese text box, sticky note, stamps, signatures, images, light text edits)
- PDFium text block extraction & keyword search (for light text edit & keyword redaction)
- True permanent Redaction (destroys underlying pixels & text content streams on redacted pages)
- Interactive PDF AcroForm inspection & filling (editable or flattened with CJK visual rendering)
- 100% offline Traditional Chinese / English OCR via RapidOCR (ONNX Runtime, Apache-2.0)
  producing searchable/copyable PDFs while preserving original page appearance
"""

from __future__ import annotations

import base64
import ctypes
import gc
import importlib.util
import io
import logging
import math
import re
import statistics
import threading
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional, Sequence

import numpy as np
import pikepdf
import pypdf
import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageOps
from reportlab import rl_config
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as rl_canvas

from .fonts import document_font_name, draw_font_runs, font_runs, get_cjk_font_name, has_font, match_font, resolve_font_name, text_width
from .form_fields import field_of, full_name, inherited, repair
from .line_edit import Fonts, Ink, PageText, Unsupported, can_change, change_line, lend, new_letters
from .page_turn import seen_from, sheet_matrix, turned_box
from .pdf_engine import (
    _PDFIUM_LOCK,
    PDFEngineError,
    _merge_overlay_onto_pdf,
    _open_pikepdf,
    render_page_png,
)

_OCR_LOCK = threading.Lock()
_OCR_ENGINE: Any = None
_OCR_AVAILABLE_CACHE: Optional[bool] = None


def _ocr_models() -> dict[str, str]:
    # Explicit local paths avoid RapidOCR's automatic model downloader.
    root = Path(importlib.util.find_spec("rapidocr").origin).parent / "models"
    models = {
        "Det.model_path": root / "PP-OCRv6_det_small.onnx",
        "Rec.model_path": root / "PP-OCRv6_rec_small.onnx",
        "Cls.model_path": root / "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
    }
    if not all(path.is_file() for path in models.values()):
        raise PDFEngineError("缺少離線 OCR 模型，請重新安裝完整版本。")
    return {key: str(path) for key, path in models.items()}


def _offline_ocr_class():
    import onnxruntime

    onnxruntime.disable_telemetry_events()
    from rapidocr import RapidOCR

    return RapidOCR


def is_ocr_available() -> bool:
    global _OCR_AVAILABLE_CACHE
    if _OCR_AVAILABLE_CACHE is None:
        # Only looked for. Loading them takes seconds after Windows was started, and every start asks this.
        try:
            _OCR_AVAILABLE_CACHE = importlib.util.find_spec("onnxruntime") is not None and bool(_ocr_models())
        except Exception:
            _OCR_AVAILABLE_CACHE = False
    return _OCR_AVAILABLE_CACHE


def _get_ocr_engine() -> Any:
    global _OCR_ENGINE
    with _OCR_LOCK:
        if _OCR_ENGINE is None:
            engine_class = _offline_ocr_class()
            _OCR_ENGINE = engine_class(params={**_ocr_models(), "Global.log_level": "error"})
        return _OCR_ENGINE


def is_ocr_loaded() -> bool:
    with _OCR_LOCK:
        return _OCR_ENGINE is not None


def unload_ocr_engine() -> bool:
    global _OCR_ENGINE
    with _OCR_LOCK:
        was_loaded = _OCR_ENGINE is not None
        _OCR_ENGINE = None
    if was_loaded:
        gc.collect()
    return was_loaded


def _ocr_lines(image: Image.Image):
    """The corners, the text, the score and the turn of every line"""
    engine = _get_ocr_engine()
    # RapidOCR retains these choices between calls, including line retries.
    with _OCR_LOCK:
        result = engine(image, use_det=True, use_cls=True, return_word_box=True, return_single_char_box=True)
    if not getattr(result, "txts", None) or result.boxes is None:
        return []
    letters = getattr(result, "word_results", None) or ()
    return list(zip(result.boxes.tolist(), result.txts, result.scores,
                    _line_turns(result.txts, list(letters) if len(letters) == len(result.txts) else [()] * len(result.txts))))


def _line_turns(texts: Sequence[str], letters: Sequence[Sequence[Any]]) -> list[int]:
    """How far each line is turned clockwise. The engine reads lines in any direction. Where their letters are tells which."""
    def way(line) -> Optional[int]:
        boxes = [part[2] for part in line or () if part and len(part) > 2 and part[2] is not None]
        if len(boxes) < 2:
            return None
        (x0, y0), (x1, y1) = ([sum(float(p[axis]) for p in box) / len(box) for axis in (0, 1)] for box in (boxes[0], boxes[-1]))
        if abs(x1 - x0) >= abs(y1 - y0):
            return 0 if x1 >= x0 else 180
        return 90 if y1 > y0 else 270

    ways, counted = [way(line) for line in letters], dict.fromkeys((0, 90, 180, 270), 0)
    for text, turn in zip(texts, ways):
        if turn is not None:
            counted[turn] += len(text)
    most = max(counted, key=counted.get)
    # Short lines are sometimes taken for upside down. One line against all others is such a mistake.
    return [most if turn is None or (turn - most) % 360 == 180 else turn for turn in ways]


def recognized_lines(image: Image.Image) -> tuple[int, list[tuple[list[float], str, int]]]:
    """Read a picture of a page once: how far its text is turned, and the lines in the order they are read.

    Of every line: left, top, right and bottom as shares of the picture, the text, and its own turn. A few lines that
    run another way, as beside a table, do not turn the page. A page on its side is read once more upright, since
    single figures, as in a table, are only found that way.
    """
    turn, lines = _read_lines(image)
    if turn % 180:
        with image.rotate(turn, expand=True) as upright:
            left, again = _read_lines(upright)
        if again and not left:
            return turn, [(turned_box(box, turn), text, (own + turn) % 360) for box, text, own in again]
    return turn, lines


def _read_lines(image: Image.Image) -> tuple[int, list[tuple[list[float], str, int]]]:
    lines: list[tuple[list[float], str, int]] = []
    for points, text, *more in _ocr_lines(image):
        text = str(text or "").strip()
        if not text:
            continue
        xs, ys = ([float(p[axis]) / size for p in points] for axis, size in ((0, image.width), (1, image.height)))
        lines.append(([min(xs), min(ys), max(xs), max(ys)], text, more[1] if len(more) > 1 else 0))
    turns = [turn for _, text, turn in lines for _ in text]
    turn = max(sorted(set(turns)), key=turns.count, default=0)
    if turn:
        # The engine lists them from the top of the picture. They are read from the top of the text.
        upright = [turned_box(box, -turn) for box, _, _ in lines]
        row = statistics.median(box[3] - box[1] for box in upright) or 1
        order = sorted(range(len(lines)), key=lambda i: (round((upright[i][1] + upright[i][3]) / 2 / row), upright[i][0]))
        lines = [lines[i] for i in order]
    return turn, lines


def upright_text_blocks(image: Image.Image, width: float, height: float) -> tuple[int, list[dict[str, Any]]]:
    """Recognized lines for everything that needs text from left to right, such as Word.

    width and height are those of the page, in points, as the picture shows it. The places belong to the page after it
    has been turned back by the first value, and so does the font size.
    """
    turn, lines = recognized_lines(image)
    wide, tall = (height, width) if turn % 180 else (width, height)
    blocks = []
    for box, text, own in lines:
        left, top, right, bottom = (min(1.0, max(0.0, v)) for v in turned_box(box, -turn))
        if right <= left or bottom <= top:
            continue
        # A line on its side is as tall as its letters, and not as its words are long.
        nh = (right - left) * wide / tall if (own - turn) % 180 else bottom - top
        blocks.append(dict(nx=left, ny=top, nw=right - left, nh=nh, font_size=nh * tall * .85, text=text))
    return turn, blocks


def _safe_hex_color(value: Optional[str], fallback: str = "#202124") -> HexColor:
    raw = (value or "").strip()
    if raw.startswith("#") and len(raw) in (4, 7):
        try:
            return HexColor(raw)
        except Exception:
            pass
    return HexColor(fallback)


def _hex_to_rgb_tuple(value: Optional[str], fallback: tuple[int, int, int] = (0, 0, 0)) -> tuple[int, int, int]:
    raw = (value or "").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) == 6:
        try:
            return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
        except ValueError:
            pass
    return fallback


def _decode_data_url_or_b64(raw: str) -> bytes:
    cleaned = (raw or "").strip()
    if "," in cleaned and cleaned.lower().startswith("data:"):
        cleaned = cleaned.split(",", 1)[1]
    return base64.b64decode(cleaned)


# Marks that never start a line, and those that never end one, as on the screen (see foldpdf/web/paragraph.js)
_NOT_FIRST = set("，。、；：？！）」』】》〉〕］｝”’…‥・,.;:?!)]}%％")
_NOT_LAST = set("（「『【《〈〔［｛“‘([{")


def _unbroken(text: str) -> list[str]:
    """The parts between which a line may be broken. Spaces stay with the word before them."""
    parts: list[str] = []
    for ch in text:
        last = parts[-1][-1] if parts else ""
        if last and (ch in _NOT_FIRST or ch == " " or last in _NOT_LAST or (
                ord(ch) < 0x2E80 and ord(last) < 0x2E80 and last not in " -")):
            parts[-1] += ch
        else:
            parts.append(ch)
    return parts


def _wrap_text_lines(text: str, font_name: str, font_size: float, max_width: float) -> list[str]:
    """Wrap CJK/Latin text cleanly to fit within max_width points."""
    out: list[str] = []
    max_w = max(24.0, float(max_width))
    for para in (text or "").replace("\r\n", "\n").split("\n"):
        cur, width = "", 0.0
        for part in _unbroken(para):
            advance = text_width(part, font_name, font_size)
            if cur and width + text_width(part.rstrip(), font_name, font_size) > max_w:
                out.append(cur.rstrip())
                cur, width = "", 0.0
            if advance > max_w and text_width(part.rstrip(), font_name, font_size) > max_w:
                # A word that is longer than the line is broken where the line ends.
                for ch in part:
                    step = text_width(ch, font_name, font_size)
                    if cur and width + step > max_w:
                        out.append(cur)
                        cur, width = "", 0.0
                    cur += ch
                    width += step
                continue
            cur += part
            width += advance
        out.append(cur.rstrip() if cur else "")
    return out or [""]


# ---------------------------------------------------------------------------
# 1. Text Block Extraction & Keyword Search (via PDFium, Apache-2.0)
# ---------------------------------------------------------------------------


class _Glyph(NamedTuple):
    text: str
    left: float
    top: float
    right: float
    bottom: float
    size: float
    baseline: float
    origin: float
    index: int


def _source_style(textpage, index):
    raw = pdfium.raw
    if hasattr(raw, "FPDFText_GetTextObject"):
        obj = raw.FPDFText_GetTextObject(textpage, index)
        if obj and raw.FPDFTextObj_GetTextRenderMode(obj) in (3, 7):
            return {}  # An invisible OCR layer does not describe the visible ink.
    name, flags = ctypes.create_string_buffer(512), ctypes.c_int()
    raw.FPDFText_GetFontInfo(textpage, index, name, len(name), flags)
    family = document_font_name(name.value)
    style = dict(font_name=family,
                 bold=raw.FPDFText_GetFontWeight(textpage, index) >= 600 or
                 bool(re.search("bold|black|heavy", family, re.I)),
                 italic=bool(flags.value & 64 or re.search("italic|oblique", family, re.I)))
    rgba = [ctypes.c_uint() for _ in range(4)]
    if raw.FPDFText_GetFillColor(textpage, index, *rgba) and rgba[3].value:
        style["ink_color"] = "#" + "".join(f"{c.value:02x}" for c in rgba[:3])
    return style


def _leading_letter(textpage, glyphs: Sequence[_Glyph]) -> int:
    """The letter whose font stands for the line. Numbers and marks at its start are often in another one."""
    wide = [g.index for g in glyphs if "\u3400" <= g.text[-1] <= "\u9fff"]
    some = [wide[0], wide[len(wide) // 2], wide[-1]] if wide else [glyphs[0].index]
    if len(set(some)) < 3:
        return some[0]
    names = []
    for index in some:
        name = ctypes.create_string_buffer(512)
        pdfium.raw.FPDFText_GetFontInfo(textpage, index, name, len(name), ctypes.c_int())
        names.append(name.value)
    return some[1] if names[1] == names[2] else some[0]


def _visual_lines(textpage, page, *, reader=False, edges=False, spots=False, leave=(), turn=None) -> list[dict[str, Any]]:
    """Join adjacent horizontal glyphs even when each has its own PDF text object.

    With spots, every line also lists where its letters stand on the unrotated page. Letters whose numbers are in
    leave are not read. The page is read as it is shown, or as it would be seen with another turn.
    """
    left, bottom, right, top = page.get_bbox()
    rotation = page.get_rotation() if turn is None else turn
    pw, ph = (top - bottom, right - left) if rotation % 180 else (right - left, top - bottom)
    screen = seen_from((left, bottom, right, top), rotation)

    lines = []
    run: list[_Glyph] = []
    space = False
    count = textpage.count_chars()
    leaders = ".．·…⋯"

    def _char_script(ch: str) -> str:
        code = ord(ch)
        if code < 128:
            return "ascii"
        if 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF or 0xF900 <= code <= 0xFAFF:
            return "cjk"
        return "other"

    def _build_reader_segments(glyphs: list[_Glyph], line_size: float) -> list[list[Any]]:
        segs: list[list[Any]] = []
        cur_txt = ""
        cur_l = 0.0
        cur_r = 0.0
        cur_script = ""
        prev_r = 0.0
        for idx_g, g in enumerate(glyphs):
            has_sp = g.text.startswith(" ") and idx_g > 0
            core = g.text[1:] if has_sp else g.text
            sc = _char_script(core[-1]) if core else "other"
            if has_sp:
                gap = g.left - cur_r
                # A usual space between two words is measured together with the first one. A wider or narrower one, as in
                # justified text, gets a place of its own: browsers would push the letters before it aside.
                if cur_txt and cur_script == sc == "ascii" and 0.2 * line_size < gap < 0.34 * line_size:
                    segs.append([cur_txt + " ", round(cur_l / pw, 6), round(max(0.0, g.left - cur_l) / pw, 6)])
                    cur_txt = ""
                else:
                    if cur_txt:
                        segs.append([cur_txt, round(cur_l / pw, 6), round(max(0.0, cur_r - cur_l) / pw, 6)])
                        cur_txt = ""
                    sp_l = min(prev_r, g.left)
                    sp_r = max(prev_r, g.left)
                    segs.append([" ", round(sp_l / pw, 6), round(max(0.0, sp_r - sp_l) / pw, 6)])
                cur_txt = core
                cur_l, cur_r, cur_script = g.left, g.right, sc
            elif not cur_txt:
                cur_txt = core
                cur_l, cur_r, cur_script = g.left, g.right, sc
            elif sc != cur_script or (g.left - prev_r) > line_size * 0.16:
                segs.append([cur_txt, round(cur_l / pw, 6), round(max(0.0, cur_r - cur_l) / pw, 6)])
                cur_txt = core
                cur_l, cur_r, cur_script = g.left, g.right, sc
            else:
                cur_txt += core
                cur_l = min(cur_l, g.left)
                cur_r = max(cur_r, g.right)
            prev_r = g.right
        if cur_txt:
            segs.append([cur_txt, round(cur_l / pw, 6), round(max(0.0, cur_r - cur_l) / pw, 6)])
        return segs

    def _letter_edges(glyphs: list[_Glyph]) -> list[list[float]]:
        """Left and right of every letter, counted as JavaScript counts them (UTF-16)."""
        spots: list[list[float]] = []
        for i, g in enumerate(glyphs):
            for ch in g.text:
                a, b = (glyphs[i - 1].right, g.left) if ch == " " else (g.left, g.right)
                spots += [[round(a / pw, 5), round(b / pw, 5)]] * (2 if ord(ch) > 0xFFFF else 1)
        return spots

    def _letter_spots(glyphs: list[_Glyph]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for g in glyphs:
            for ch in g.text:
                found.append(dict(text=ch, x=g.origin + left, y=top - g.baseline, right=g.right + left,
                                  size=g.size, index=g.index))
        return found

    def flush():
        if not run:
            return
        text = "".join(g.text for g in run).strip()
        x0 = max(0, min(g.left for g in run))
        y0 = max(0, min(g.top for g in run))
        x1 = min(pw, max(g.right for g in run))
        y1 = min(ph, max(g.bottom for g in run))
        size = statistics.median(g.size for g in run)
        baseline = statistics.median(g.baseline for g in run)
        index = run[0].index if reader else _leading_letter(textpage, run)
        segs = _build_reader_segments(run, size) if reader else _letter_edges(run) if edges else None
        letters = _letter_spots(run) if spots and not rotation else []
        run.clear()
        if not text or x1 <= x0 or y1 <= y0 or re.fullmatch(r"[.．·…⋯ ]{3,}", text):
            return
        # FoldPDF overlays are drawn after the source. Expose the top run only
        # when their positions coincide. Never concatenate text across layers.
        for i in range(len(lines) - 1, -1, -1):
            a, b, c, d = lines[i][:4]
            overlap = min(y1, d) - max(y0, b)
            if abs(a - x0) > 0.12 * size and not re.search(r"\w", text + lines[i][6]):
                continue  # Icons next to each other that are closer than usual
            if (abs(a - x0) < size * 0.4 and overlap > 0.65 * min(y1 - y0, d - b)
                    and min(x1, c) - max(x0, a) > 0.65 * min(x1 - x0, c - a)):
                del lines[i]
                break
        lines.append((x0, y0, x1, y1, size, baseline, text, index, segs, letters))

    for i in range(count):
        if i in leave:
            continue
        code = pdfium.raw.FPDFText_GetUnicode(textpage, i)
        if 0xD800 <= code < 0xDC00 and i + 1 < count:
            # Windows gives signs beyond the basic plane, like emoji, in two halves.
            half = pdfium.raw.FPDFText_GetUnicode(textpage, i + 1)
            if 0xDC00 <= half < 0xE000:
                code = 0x10000 + ((code - 0xD800) << 10) + half - 0xDC00
        if not code or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            continue
        ch = "-" if code == 2 else chr(code)  # PDFium marks a hyphen at the end of a line like this.
        if ch.isspace():
            space = space or ch not in "\r\n"
            continue
        if ch < " " or ch in "\u200b\ufeff":
            continue
        matrix = pdfium.raw.FS_MATRIX()
        pdfium.raw.FPDFText_GetMatrix(textpage, i, matrix)
        ox, oy = ctypes.c_double(), ctypes.c_double()
        pdfium.raw.FPDFText_GetCharOrigin(textpage, i, ox, oy)
        ax, baseline = screen(ox.value, oy.value)
        x, y, r, t = textpage.get_charbox(i, loose=True)
        a, b = screen(x, y)
        c, d = screen(r, t)
        x0, y0, x1, y1 = min(a, c), min(b, d), max(a, c), max(b, d)
        if x1 <= x0 or y1 <= y0:
            continue
        size = pdfium.raw.FPDFText_GetFontSize(textpage, i) * math.hypot(matrix.c, matrix.d)
        if not 0 < size < 10000:
            size = y1 - y0
        if run:
            prev = run[-1]
            em = min(size, prev.size)
            gap = x0 - prev.right
            # Separate columns, leaders, superscripts, and a new paint pass.
            if (abs(baseline - run[0].baseline) > 0.24 * em or gap > 0.78 * em
                    or ax < prev.origin - 0.1 * em or abs(size - run[0].size) > 0.24 * em
                    or (ch in leaders and prev.text[-1] not in leaders
                        and i + 1 < count
                        and pdfium.raw.FPDFText_GetUnicode(textpage, i + 1) == code)
                    or (ch not in leaders and len(run) >= 2
                        and all(g.text[-1] in leaders for g in run[-2:]))):
                flush()
            elif space and gap > em * 0.08:
                ch = " " + ch
        run.append(_Glyph(ch, x0, y0, x1, y1, size, baseline, ax, i))
        space = False
    flush()
    return [
        dict(text=text, nx=x / pw, ny=y / ph, nw=(r - x) / pw, nh=(b - y) / ph,
             font_size=round(size, 3), baseline=(base - y) / ph,
             **({"edges": segs} if edges else {}), **({"spots": letters, "lead": index} if spots else {}),
             **({"segs": segs} if reader and segs else ({} if reader else _source_style(textpage, index))))
        for x, y, r, b, size, base, text, index, segs, letters in sorted(lines, key=lambda row: (row[1], row[0]))
    ]


def _is_icon(line: dict[str, Any], width: float) -> bool:
    """A few signs that are neither words nor numbers. What they are called in the document is often wrong."""
    text = line["text"]
    return len(text) <= 8 and line["nw"] * width < 5 * line["font_size"] and not re.search("[0-9A-Za-z\u3000-\u303f\u3400-\u9fff\uff00-\uffef]", text)


def _join_rows(lines: list[dict[str, Any]], width: float, content) -> list[dict[str, Any]]:
    """Put words together again that an icon between them has parted: "name [icon] text". They are changed as one line.

    content: gives the letters of the page as they are written in it. Only asked when there is something to join.
    """
    icons = [line for line in lines if _is_icon(line, width)]
    if not icons:
        return lines
    known, used, joined = None, set(), []
    for start in sorted(range(len(lines)), key=lambda i: lines[i]["nx"]):
        if start in used:
            continue
        row, words = [start], [] if _is_icon(lines[start], width) else [start]
        while True:
            last = lines[row[-1]]
            em = last["font_size"] / width
            after = [i for i, o in enumerate(lines) if i not in used and i not in row and
                     -1.3 * em < o["nx"] - last["nx"] - last["nw"] < 1.5 * em and o["nx"] + o["nw"] > last["nx"] + last["nw"] - 0.5 * em and
                     min(o["ny"] + o["nh"], last["ny"] + last["nh"]) - max(o["ny"], last["ny"]) > 0.5 * min(o["nh"], last["nh"])]
            if not after:
                break
            best = min(after, key=lambda i: lines[i]["nx"])
            if not _is_icon(lines[best], width):
                if row[-1] in words:  # Two words side by side are two lines for a reason.
                    break
                if words and (abs(lines[best]["font_size"] - lines[words[-1]]["font_size"]) > 0.06 * last["font_size"] or abs(
                        lines[best]["ny"] + lines[best]["baseline"] - lines[words[-1]]["ny"] - lines[words[-1]]["baseline"])
                        > 0.2 * lines[best]["nh"]):
                    break
                words.append(best)
            row.append(best)
        if not words or len(row) < 2:
            continue
        # A single sign at some distance in front is the mark of a list.
        mark, text = lines[row[0]], lines[row[1]]
        if row[1] in words and len(mark["text"]) < 2 and text["nx"] - mark["nx"] - mark["nw"] > 0.4 * text["font_size"] / width:
            continue
        known = known or content()
        spots = [{**spot, "icon": True} if i not in words else spot for i in row for spot in lines[i]["spots"]]
        if not spots or not can_change(known, spots):
            continue
        main = lines[max(words, key=lambda i: lines[i]["nw"])]
        left, right = min(lines[i]["nx"] for i in row), max(lines[i]["nx"] + lines[i]["nw"] for i in row)
        top, bottom = min(lines[i]["ny"] for i in row), max(lines[i]["ny"] + lines[i]["nh"] for i in row)
        joined.append({**main, "text": "".join(lines[i]["text"] for i in row), "nx": left, "nw": right - left, "ny": top,
                       "nh": bottom - top, "baseline": main["ny"] + main["baseline"] - top, "spots": spots,
                       **({"edges": [e for i in row for e in lines[i]["edges"]]} if "edges" in main else {})})
        used.update(row)
    if not joined:
        return lines
    return sorted([line for i, line in enumerate(lines) if i not in used] + joined, key=lambda line: (line["ny"], line["nx"]))


def _rows_of(lines: list[dict[str, Any]], width: float, pdf_path, number: int, password: Optional[str] = None) -> list[dict[str, Any]]:
    if not any(line.get("spots") and _is_icon(line, width) for line in lines):
        return lines
    try:
        with _open_pikepdf(pdf_path, password=password) as pdf:
            return _join_rows(lines, width, lambda: PageText(pdf, pdf.pages[number]))
    except Exception:
        logging.debug("The rows of page %d stay as they are", number + 1, exc_info=True)
        return lines


def _name_fonts(pdf_path, page_index: int, lines: list[dict[str, Any]], password: Optional[str] = None, *,
                keep_spots: bool = False) -> None:
    """Add the closest font there is to every line of a page. Takes the spots away again."""
    whole = [line.get("spots") for line in lines]
    leads = [line.pop("lead", None) for line in lines]
    spots = [(at := line.pop("spots", None)) and sorted(at, key=lambda s: s["index"] != lead) for line, lead in zip(lines, leads)]
    if any(at and line.get("font_name") == "" for line, at in zip(lines, spots)):
        # PDFium keeps quiet about fonts whose letters are drawings, which browsers often write.
        try:
            with _open_pikepdf(pdf_path, password=password) as pdf:
                content = PageText(pdf, pdf.pages[page_index])
                for line, at in zip(lines, spots):
                    if at and line.get("font_name") == "":
                        found = content.near(at[0]["x"], at[0]["y"], 0.3)
                        if found:
                            line.update(found[-1].show.font.look())
        except Exception:
            logging.debug("The fonts of page %d could not be read", page_index + 1, exc_info=True)
    for line in lines:
        serif = line.pop("serif", False)
        if "font_name" in line:
            line["font_id"] = match_font(line["font_name"], serif=serif)[0]
            line["font_here"] = has_font(line["font_name"])
    if keep_spots:
        for line, at in zip(lines, whole):
            line["spots"] = at


# ---------------------------------------------------------------------------
# Text that does not run from left to right on the screen, mostly on pages that have been turned. All that has to do
# with lines works on upright ones, so the page is turned for that and turned back afterwards.
# ---------------------------------------------------------------------------


def text_turn(pdf_path: str | Path, page_index: int, *, password: Optional[str] = None) -> int:
    """How far the text of a page is turned clockwise as the page is shown: 0, 90, 180 or 270"""
    with _PDFIUM_LOCK, closing(pdfium.PdfDocument(str(pdf_path), password=password or None)) as doc, \
            closing(doc[page_index]) as page, closing(page.get_textpage()) as textpage:
        return _text_turn(textpage, page)


def _text_turn(textpage: Any, page: Any) -> int:
    """The caller holds the lock."""
    total = textpage.count_chars()
    counted = {0: 0, 90: 0, 180: 0, 270: 0}
    for i in range(0, total, max(1, total // 1500)):
        if pdfium.raw.FPDFText_GetUnicode(textpage, i) <= 32:
            continue
        angle = math.degrees(pdfium.raw.FPDFText_GetCharAngle(textpage, i))
        shown = (page.get_rotation() + angle) % 360
        nearest = round(shown / 90) * 90
        if abs(shown - nearest) < 8:
            counted[nearest % 360] += 1
    most = max(counted, key=counted.get)
    return most if counted[most] > 0.5 * sum(counted.values()) else 0


def _lies_on_its_side(textpage: Any) -> bool:
    """For a page that is not turned itself. The caller holds the lock."""
    total = textpage.count_chars()
    some = [abs(math.sin(pdfium.raw.FPDFText_GetCharAngle(textpage, i))) > 0.9 or math.cos(pdfium.raw.FPDFText_GetCharAngle(textpage, i)) < -0.9
            for i in range(0, total, max(1, total // 300)) if pdfium.raw.FPDFText_GetUnicode(textpage, i) > 32]
    return sum(some) > 0.5 * len(some)


def turn_pages(pdf_path: str | Path, output_path: str | Path, numbers: Sequence[int], degrees: int,
               *, password: Optional[str] = None) -> Path:
    """The same document with some pages shown another way round"""
    with _open_pikepdf(pdf_path, password=password) as pdf:
        for number in set(numbers):
            page = pdf.pages[number]
            page.Rotate = (int(page.get("/Rotate", 0) or 0) + degrees) % 360
        made = Path(output_path).with_suffix(f".{uuid.uuid4().hex[:8]}.pdf")  # It may be the document that is open here.
        pdf.save(str(made))
    return made.replace(output_path)


def _turn_of(edit: dict[str, Any]) -> int:
    turn = int(edit.get("turn") or 0) % 360
    return turn if turn in (90, 180, 270) else 0


def recognize_line(pdf_path: str | Path, page_index: int, region: str) -> str:
    """Re-read one visible line without using or changing the PDF text layer."""
    try:
        x, y, w, h = map(float, region.split(","))
    except ValueError as exc:
        raise PDFEngineError("文字行範圍無效。") from exc
    if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0
            and x + w <= 1.000001 and y + h <= 1.000001):
        raise PDFEngineError("文字行範圍無效。")
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            page = doc[page_index]
            try:
                pw, ph = page.get_size()
                width, height = pw * w, ph * h
                # Give recognition a sharp crop, independent of viewer zoom.
                scale = min(6, 72 / height, 2400 / width, 64000 / max(pw, ph))
                if min(width, height) * scale < 6 or width > height * 100:
                    raise PDFEngineError("此行太小或太長，無法單獨辨識。")
                pad = height * .06
                crop = tuple(max(0, n - pad) for n in (
                    x * pw, (1 - y - h) * ph, (1 - x - w) * pw, y * ph))
                bitmap = page.render(scale=scale, crop=crop)
                try:
                    image = bitmap.to_pil().convert("RGB")
                finally:
                    bitmap.close()
            finally:
                page.close()
        finally:
            doc.close()
    with image:
        engine = _get_ocr_engine()
        with _OCR_LOCK:
            result = engine(image, use_det=False, use_cls=False)
    if not result.txts or result.scores[0] < .5:
        return ""
    return result.txts[0].strip()


def ocr_text_blocks(image, height):
    """Read-only OCR for the line editor, which shows every line where it is seen. Return page-relative boxes."""
    blocks = []
    for points, text, *_ in _ocr_lines(image):
        if not text.strip():
            continue
        xs, ys = zip(*points)
        left, right = max(0, min(xs)), min(image.width, max(xs))
        top, bottom = max(0, min(ys)), min(image.height, max(ys))
        if right <= left or bottom <= top:
            continue
        nh = float(bottom - top) / image.height
        blocks.append(dict(nx=float(left)/image.width, ny=float(top)/image.height,
                           nw=float(right-left)/image.width, nh=nh,
                           font_size=nh * height * .85, text=text.strip()))
    return blocks


def capture_page_area(path, nx, ny, nw, nh, density):
    """Render a part of the first page, given as shares of the page. Density is in pixels per point."""
    area = (nx, ny, nw, nh)
    if any(type(v) not in (float, int) or not 0 <= v <= 1 for v in area) or nx + nw > 1.0001 or ny + nh > 1.0001:
        raise PDFEngineError("請重新框選截圖範圍。")
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(path))
        try:
            page = doc[0]
            try:
                width, height = page.get_size()
                w, h = nw * width, nh * height
                if w < 1 or h < 1:
                    raise PDFEngineError("框選的範圍太小，請重新框選。")
                # Sharp enough to enlarge, within what the clipboard and other programs still handle
                scale = min(max(float(density), 200 / 72), 400 / 72, (24_000_000 / (w * h)) ** 0.5)
                crop = (nx * width, max(0, (1 - ny - nh) * height), max(0, (1 - nx - nw) * width), ny * height)
                # Whole pixels, so that rounding cannot take away the last one
                bitmap = page.render(scale=scale, crop=tuple(int(c * scale) / scale for c in crop))
                try:
                    return bitmap.to_pil().convert("RGB")
                finally:
                    bitmap.close()
            finally:
                page.close()
        finally:
            doc.close()


def image_text(image) -> str:
    """Read the text in a picture. What stands side by side stays on one line."""
    # Text at the very edge is found less well.
    with ImageOps.expand(image, 24, fill=image.getpixel((0, 0))) as padded:
        turn, blocks = upright_text_blocks(padded, padded.width, padded.height)
        shape = padded.width / padded.height if not turn % 180 else padded.height / padded.width
    rows: list[list[dict]] = []
    for block in sorted(blocks, key=lambda b: b["ny"] + b["nh"] / 2):
        middle = block["ny"] + block["nh"] / 2
        first = rows[-1][0] if rows else None
        if first and first["ny"] < middle < first["ny"] + first["nh"]:
            rows[-1].append(block)
        else:
            rows.append([block])
    lines = []
    for row in rows:
        row.sort(key=lambda b: b["nx"])
        line = row[0]["text"]
        for before, block in zip(row, row[1:]):
            # A wide gap is a column, which a tab keeps apart in a spreadsheet.
            gap = (block["nx"] - before["nx"] - before["nw"]) * shape
            line += ("\t" if gap > 1.5 * block["nh"] else " ") + block["text"]
        lines.append(line)
    return "\n".join(lines)


def extract_page_text_blocks(
    pdf_path: str | Path,
    page_index: int,
    *,
    password: Optional[str] = None,
    ocr: bool = False,
    spots: bool = False,
) -> dict[str, Any]:
    """Extract visual text bounding boxes on a page in normalized top-left coords (0..1)."""
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(pdf_path), password=password or None)
        try:
            if page_index < 0 or page_index >= len(doc):
                raise PDFEngineError(f"頁碼索引超出範圍：{page_index + 1}")
            page = doc[page_index]
            try:
                pw, ph = page.get_size()
                pw = max(1.0, float(pw))
                ph = max(1.0, float(ph))
                textpage = page.get_textpage()
                try:
                    blocks = _rows_of(_visual_lines(textpage, page, spots=True), pw, pdf_path, page_index, password)
                    _name_fonts(pdf_path, page_index, blocks, password, keep_spots=spots)
                finally:
                    textpage.close()
                image = None
                if ocr and not blocks:
                    bitmap = page.render(scale=min(2.5, 3000 / max(pw, ph)))
                    try:
                        image = bitmap.to_pil().convert("RGB")
                    finally:
                        bitmap.close()
            finally:
                page.close()
        finally:
            doc.close()
    # Model loading and recognition must not block other PDFium operations.
    if image is not None:
        with image:
            blocks = ocr_text_blocks(image, ph)
    for idx, block in enumerate(blocks):
        if image is None:
            block["id"] = f"tb_{page_index}_{idx}"
        else:
            block["id"] = f"ocr_{page_index}_{idx}"
            block["baseline"] = block["nh"] * 0.86
    return {"page_index": page_index, "width": pw, "height": ph, "blocks": blocks}


def extract_embedded_image(path, index, password, rotation, nx, ny, fmt):
    """Hit-test a page point, then decode the topmost image at native resolution."""
    if (fmt not in ("png", "jpg") or any(type(v) not in (float, int) or not 0 <= v <= 1 for v in (nx, ny))):
        raise PDFEngineError("請指定有效的圖片位置與格式。")
    with (_PDFIUM_LOCK, closing(pdfium.PdfDocument(str(path), password=password or None)) as doc,
          closing(doc[index]) as page):
        left, bottom, right, top = page.get_bbox()
        for _ in range(((page.get_rotation() + rotation) % 360) // 90):
            nx, ny = ny, 1 - nx
        x, y = left + nx * (right - left), top - ny * (top - bottom)
        hit = None
        for obj in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
            matrix = obj.get_matrix()
            parent = obj.container
            while parent is not None:
                matrix = matrix.multiply(parent.get_matrix())
                parent = parent.container
            # Invert the image's unit square, including nested forms and skew.
            det = matrix.a * matrix.d - matrix.b * matrix.c
            if not det:
                continue
            dx, dy = x - matrix.e, y - matrix.f
            u = (matrix.d * dx - matrix.c * dy) / det
            v = (matrix.a * dy - matrix.b * dx) / det
            if 0 <= u <= 1 and 0 <= v <= 1:
                hit = obj
        if hit is None:
            raise PDFEngineError("這個位置沒有可擷取的內嵌圖片。整頁內容請選擇匯出頁面。")
        width, height = hit.get_px_size()
        if not 0 < width * height <= 24_000_000 or max(width, height) > 32768:
            raise PDFEngineError("圖片尺寸超過擷取限制，請改用整頁匯出。")
        # Discard the placement transform on this disposable document only.
        # Rendering the object at 1:1 applies its own soft mask without page artwork.
        hit.set_matrix(pdfium.PdfMatrix(a=width, d=height))
        bitmap = hit.get_bitmap(render=True, scale_to_original=False)
        try:
            image = bitmap.to_pil().copy()
        finally:
            bitmap.close()
    output = io.BytesIO()
    if fmt == "jpg":
        rgb = Image.new("RGB", image.size, "white")
        rgb.paste(image, mask=image.getchannel("A") if "A" in image.getbands() else None)
        rgb.save(output, "JPEG", quality=95)
    else:
        image.save(output, "PNG")
    return output.getvalue()


def _pictures(page) -> Optional[list[list[float]]]:
    """Where the page has pictures, normalized from the top left. None when there are too many objects to look at."""
    left, bottom, right, top = page.get_bbox()
    width, height = max(1.0, right - left), max(1.0, top - bottom)
    raw, found = pdfium.raw, []
    kinds = [raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_TEXT, raw.FPDF_PAGEOBJ_IMAGE]
    for count, obj in enumerate(page.get_objects(filter=kinds)):
        if count > 4000:
            return None
        if obj.type != raw.FPDF_PAGEOBJ_IMAGE:
            continue
        matrix, parent = obj.get_matrix(), obj.container
        while parent is not None:
            matrix = matrix.multiply(parent.get_matrix())
            parent = parent.container
        xs = [matrix.e + u * matrix.a + v * matrix.c for u in (0, 1) for v in (0, 1)]
        ys = [matrix.f + u * matrix.b + v * matrix.d for u in (0, 1) for v in (0, 1)]
        found.append([round(v, 4) for v in (
            (min(xs) - left) / width, (top - max(ys)) / height, (max(xs) - left) / width, (top - min(ys)) / height)])
    return found


def _frames(page) -> list[list[float]]:
    """Frames and shaded areas, normalized from the top left. They show which lines belong together."""
    left, bottom, right, top = page.get_bbox()
    width, height = max(1.0, right - left), max(1.0, top - bottom)
    found: dict[tuple[float, ...], None] = {}
    for count, obj in enumerate(page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_PATH], max_depth=1)):
        if count > 4000 or len(found) >= 300:  # A drawing or a map
            break
        x0, y0, x1, y1 = obj.get_bounds()
        box = tuple(round(v, 4) for v in ((x0 - left) / width, (top - y1) / height, (x1 - left) / width, (top - y0) / height))
        if box[2] - box[0] > 0.06 and box[3] - box[1] > 0.02 and (box[2] - box[0]) * (box[3] - box[1]) < 0.9:
            found[box] = None
    return [list(box) for box in found]


def reader_text(path, index, password, rotation):
    """Lines, frames and pictures of a page turned so that its text is upright. The viewer turns the whole layer back."""
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(path), password=password or None)
        try:
            page = doc[index]
            try:
                textpage = page.get_textpage()
                try:
                    left, bottom, right, top = page.get_bbox()
                    width, height = max(1.0, float(right - left)), max(1.0, float(top - bottom))
                    text = _text_turn(textpage, page)
                    upright = (page.get_rotation() - text) % 360
                    if upright % 180:
                        width, height = height, width
                    pictures = _pictures(page)
                    return {"blocks": _visual_lines(textpage, page, reader=True, turn=upright),
                            "boxes": [turned_box(box, upright) for box in _frames(page)],
                            "pictures": pictures and [turned_box(box, upright) for box in pictures],
                            "rotation": (text + rotation) % 360, "page_width": width, "page_height": height}
                finally:
                    textpage.close()
            finally:
                page.close()
        finally:
            doc.close()


def search_pdf_text(
    pdf_path: str | Path,
    query: str,
    *,
    password: Optional[str] = None,
    case_sensitive: bool = False,
    reader_pages: Optional[Sequence[tuple[int, int, int]]] = None,
    editable_lines: bool = False,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Search for keyword matches across all pages, returning normalized top-left boxes."""
    needle = (query or "").strip()
    if not needle:
        raise PDFEngineError("請輸入要搜尋的關鍵字。")

    matches: list[dict[str, Any]] = []
    # Quickly reject pages with no candidate before resolving individual glyphs.
    compact_needle = "".join(needle.lower().split()) if editable_lines else ""
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(pdf_path), password=password or None)
        try:
            pages = reader_pages if reader_pages is not None else ((i, i, 0) for i in range(len(doc)))
            for p_idx, src_idx, extra_rotation in pages:
                page = doc[src_idx]
                try:
                    pw, ph = page.get_size()
                    pw = max(1.0, float(pw))
                    ph = max(1.0, float(ph))
                    textpage = page.get_textpage()
                    try:
                        if editable_lines:
                            # Use the same line boundaries and IDs as inline editing.
                            # Only horizontal lines in an unrotated view are editable.
                            if (page.get_rotation() + extra_rotation) % 360:
                                continue
                            content = textpage.get_text_bounded().replace("\u200b", "").replace("\ufeff", "")
                            if compact_needle not in "".join(content.lower().split()):
                                continue
                            if _lies_on_its_side(textpage):
                                continue
                            found_lines = [
                                dict(block, id=f"tb_{p_idx}_{i}", page_index=p_idx)
                                for i, block in enumerate(_rows_of(
                                    _visual_lines(textpage, page, edges=True, spots=True), pw, pdf_path, src_idx, password))
                                if needle.lower() in block["text"].lower()]
                            if limit is not None:
                                found_lines = found_lines[:limit - len(matches)]
                            _name_fonts(pdf_path, src_idx, found_lines, password)
                            matches += found_lines
                            if limit is not None and len(matches) >= limit:
                                return matches
                            continue
                        if reader_pages is not None:
                            x0, y0, x1, y1 = page.get_bbox()
                            rotation = (page.get_rotation() + extra_rotation) % 360
                            if extra_rotation % 180:
                                pw, ph = ph, pw
                        searcher = textpage.search(needle, match_case=case_sensitive)
                        try:
                            while True:
                                found = searcher.get_next()
                                if found is None:
                                    break
                                char_idx, char_count = found
                                if char_count <= 0:
                                    continue
                                xs: list[float] = []
                                ys: list[float] = []
                                for ci in range(char_idx, char_idx + char_count):
                                    try:
                                        l, b, r, t = textpage.get_charbox(ci)
                                        if r > l or t > b:
                                            xs.extend([float(l), float(r)])
                                            ys.extend([float(b), float(t)])
                                    except Exception:
                                        continue
                                if not xs or not ys:
                                    continue
                                if reader_pages is not None:
                                    # CropBox offsets and /Rotate apply to both native and edited pages.
                                    a, b, c, d = min(xs) - x0, y1 - max(ys), max(xs) - x0, y1 - min(ys)
                                    width, height = x1 - x0, y1 - y0
                                    for _ in range(rotation // 90):
                                        a, b, c, d = height - d, a, height - b, c
                                        width, height = height, width
                                    a, b = max(0, a - 1), max(0, b - 1)
                                    c, d = min(pw, c + 1), min(ph, d + 1)
                                    if a < c and b < d:
                                        matches.append(dict(page_index=p_idx, nx=a/pw, ny=b/ph,
                                                            nw=(c-a)/pw, nh=(d-b)/ph))
                                        if limit is not None and len(matches) >= limit:
                                            return matches
                                    continue
                                pad_x = 1.5
                                pad_y = 1.5
                                left = max(0.0, min(xs) - pad_x)
                                right = min(pw, max(xs) + pad_x)
                                bottom = max(0.0, min(ys) - pad_y)
                                top = min(ph, max(ys) + pad_y)
                                nx = max(0.0, min(1.0, left / pw))
                                ny = max(0.0, min(1.0, (ph - top) / ph))
                                nw = max(0.004, min(1.0 - nx, (right - left) / pw))
                                nh = max(0.006, min(1.0 - ny, (top - bottom) / ph))
                                snippet = (textpage.get_text_range(char_idx, char_count) or needle).strip()
                                matches.append(
                                    {
                                        "page_index": p_idx,
                                        "page_number": p_idx + 1,
                                        "text": snippet,
                                        "nx": round(nx, 5),
                                        "ny": round(ny, 5),
                                        "nw": round(nw, 5),
                                        "nh": round(nh, 5),
                                    }
                                )
                        finally:
                            searcher.close()
                    finally:
                        textpage.close()
                finally:
                    page.close()
        finally:
            doc.close()
    return matches


# ---------------------------------------------------------------------------
# 2. Vector/Image Annotations, Stamps, Signatures & Light Text Edits
# ---------------------------------------------------------------------------


def _draw_styled_text_line(
    c: rl_canvas.Canvas,
    text: str,
    x: float,
    y: float,
    box_w: float,
    font_name: str,
    font_size: float,
    color: HexColor,
    *,
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    align: str = "left",
) -> None:
    """Draw a single text line with optional faux-bold, italic slant, underline, and alignment."""
    if not text:
        return
    tw = text_width(text, font_name, font_size)
    al = (align or "left").strip().lower()
    if al == "center":
        draw_x = x + max(0.0, (box_w - tw) * 0.5)
    elif al == "right":
        draw_x = x + max(0.0, box_w - tw)
    else:
        draw_x = x

    c.saveState()
    try:
        c.setFillColor(color)
        c.setStrokeColor(color)
        c.setFillAlpha(1.0)
        c.setStrokeAlpha(1.0)
        if italic:
            c.translate(draw_x, y)
            c.transform(1.0, 0.0, 0.21, 1.0, 0.0, 0.0)
            tx, ty = 0.0, 0.0
        else:
            tx, ty = draw_x, y

        tobj = c.beginText()
        if bold:
            c.setLineWidth(max(0.35, font_size * 0.032))
            tobj.setTextRenderMode(2)  # Fill + subtle stroke for crisp CJK/Latin bold
        else:
            tobj.setTextRenderMode(0)
        tobj.setTextOrigin(tx, ty)
        for face, part in font_runs(text, font_name):
            tobj.setFont(face, font_size)
            tobj.textOut(part)
        c.drawText(tobj)
    finally:
        c.restoreState()

    if underline and tw > 0.5:
        c.saveState()
        try:
            c.setStrokeColor(color)
            c.setStrokeAlpha(1.0)
            c.setLineWidth(max(0.6, font_size * 0.065))
            uy = y - font_size * 0.14
            c.line(draw_x, uy, draw_x + tw, uy)
        finally:
            c.restoreState()


# Of a text box: the space around its text in points, and the height of a line for each point of the letters
TEXTBOX_PAD, TEXTBOX_SPACING = 4.0, 1.28
# Of a sticky note, in points: the least width, and the space around its text
NOTE_WIDTH, NOTE_SIDE, NOTE_TOP = 60.0, 7.0, 5.0


_packing = threading.Lock()


def _put_picture(c: rl_canvas.Canvas, picture: ImageReader, x: float, y: float, w: float, h: float, mask: Any = None) -> None:
    """Pictures go into the file as they are packed. Written as text, as reportlab does by itself, they take a quarter
    more room and most of the time of saving."""
    with _packing:
        before, rl_config.useA85 = rl_config.useA85, 0
        try:
            c.drawImage(picture, x, y, width=w, height=h, mask=mask)
        finally:
            rl_config.useA85 = before


def _draw_single_annotation(c: rl_canvas.Canvas, ann: dict[str, Any], w: float, h: float, default_font_name: str) -> None:
    kind = str(ann.get("type") or "").strip().lower()
    nx = float(ann.get("nx", 0.0))
    ny = float(ann.get("ny", 0.0))
    nw = float(ann.get("nw", 0.0))
    nh = float(ann.get("nh", 0.0))

    x = nx * w
    rect_w = max(1.0, nw * w)
    rect_h = max(1.0, nh * h)
    # Convert normalized top-left y to PDF bottom-left y
    y = h - (ny + nh) * h

    req_font_id = ann.get("font_id")
    font_name = resolve_font_name(str(req_font_id)) if req_font_id else default_font_name
    is_bold = bool(ann.get("bold", False))
    is_italic = bool(ann.get("italic", False))
    is_underline = bool(ann.get("underline", False))
    align = str(ann.get("align") or "left")

    c.saveState()
    try:
        if kind == "highlight":
            col = _safe_hex_color(ann.get("color"), "#FDE047")
            opacity = max(0.1, min(float(ann.get("opacity", 0.36)), 0.85))
            c.setFillColor(col)
            c.setFillAlpha(opacity)
            c.rect(x, y, rect_w, rect_h, fill=1, stroke=0)

        elif kind == "textmark":
            # One path for all lines, so that nothing gets darker where two lines meet.
            c.setFillColor(_safe_hex_color(ann.get("color"), "#FDE047"))
            c.setFillAlpha(max(0.1, min(float(ann.get("opacity", 1.0)), 1.0)))
            path = c.beginPath()
            for px, py, pw, ph in ann.get("parts") or []:
                path.rect((nx + float(px) * nw) * w, h - (ny + (float(py) + float(ph)) * nh) * h,
                          float(pw) * nw * w, float(ph) * nh * h)
            c.drawPath(path, stroke=0, fill=1, fillMode=1)

        elif kind == "underline":
            col = _safe_hex_color(ann.get("color"), "#E11D48")
            sw = max(0.8, min(float(ann.get("stroke_width", 2.0)), 12.0))
            c.setStrokeColor(col)
            c.setLineWidth(sw)
            c.setLineCap(1)
            c.line(x, y, x + rect_w, y)

        elif kind in ("rect", "ellipse"):
            col = _safe_hex_color(ann.get("color"), "#00695F")
            sw = max(0.8, min(float(ann.get("stroke_width", 2.0)), 18.0))
            fill_op = max(0.0, min(float(ann.get("fill_opacity", 0.0)), 0.6))
            c.setStrokeColor(col)
            c.setLineWidth(sw)
            c.setStrokeAlpha(max(0.15, min(float(ann.get("opacity", 1)), 1.0)))
            if ann.get("dashed"):
                c.setDash(4 * sw, 3 * sw)
            fill = int(fill_op > 0.01)
            if fill:
                c.setFillColor(col)
                c.setFillAlpha(fill_op)
            if kind == "ellipse":
                c.ellipse(x, y, x + rect_w, y + rect_h, fill=fill, stroke=1)
            else:
                c.rect(x, y, rect_w, rect_h, fill=fill, stroke=1)

        elif kind == "ink":
            pts = ann.get("points") or []
            if len(pts) >= 2:
                col = _safe_hex_color(ann.get("color"), "#E11D48")
                sw = max(0.8, min(float(ann.get("stroke_width", 2.4)), 18.0))
                opacity = max(0.15, min(float(ann.get("opacity", 1.0)), 1.0))
                c.setStrokeColor(col)
                c.setStrokeAlpha(opacity)
                c.setLineWidth(sw)
                c.setLineCap(1)
                c.setLineJoin(1)
                if ann.get("dashed"):
                    c.setDash(4 * sw, 3 * sw)
                p = c.beginPath()
                px0 = float(pts[0][0]) * w
                py0 = h - float(pts[0][1]) * h
                p.moveTo(px0, py0)
                for pt in pts[1:]:
                    p.lineTo(float(pt[0]) * w, h - float(pt[1]) * h)
                c.drawPath(p, stroke=1, fill=0)

        elif kind == "textbox":
            text = str(ann.get("text") or "")
            if not text.strip():
                return
            font_size = max(4.0, min(float(ann.get("font_size", 13.0)), 144.0))
            col = _safe_hex_color(ann.get("color"), "#202124")
            bg = ann.get("bg_color")
            border = ann.get("border_color")
            # The lines as they were on the screen, all of them. The box grows with its text. See layTextbox().
            pad = TEXTBOX_PAD
            inner_w = max(8.0, rect_w - pad * 2)
            spacing = max(0.8, min(float(ann.get("line_spacing") or TEXTBOX_SPACING), 4.0))
            lines = ann.get("lines")
            if not isinstance(lines, list) or "".join("".join(map(str, lines)).split()) != "".join(text.split()):
                lines = _wrap_text_lines(text, font_name, font_size, inner_w)
            lines = [str(line) for line in lines]
            line_h = font_size * spacing
            top = y + rect_h
            rect_h = max(rect_h, 2 * pad + len(lines) * line_h)
            y = top - rect_h
            if bg and bg != "transparent":
                c.setFillColor(_safe_hex_color(bg, "#FFFFFF"))
                c.setFillAlpha(float(ann.get("bg_opacity", 0.92)))
                if border and border != "transparent":
                    c.setStrokeColor(_safe_hex_color(border, "#00B8A5"))
                    c.setLineWidth(0.9)
                    c.roundRect(x, y, rect_w, rect_h, 3, fill=1, stroke=1)
                else:
                    c.rect(x, y, rect_w, rect_h, fill=1, stroke=0)
            top_y = y + rect_h - pad - font_size * 0.88
            for idx, ln in enumerate(lines):
                cy = top_y - idx * line_h
                _draw_styled_text_line(
                    c,
                    ln,
                    x + pad,
                    cy,
                    inner_w,
                    font_name,
                    font_size,
                    col,
                    bold=is_bold,
                    italic=is_italic,
                    underline=is_underline,
                    align=align,
                )

        elif kind == "note":
            # Drawn like the note on the screen: see .kind-note and createDraggableBoxElement.
            text = str(ann.get("text") or "").strip()
            opacity = max(0.0, min(float(ann.get("bg_opacity", 1.0)), 1.0))
            note_w = max(NOTE_WIDTH, rect_w)
            font_size = max(8.0, min(float(ann.get("font_size", 10.5)), 72.0))
            lines = _wrap_text_lines(text, font_name, font_size, note_w - 2 * NOTE_SIDE)
            line_h = font_size * 1.32
            note_h = max(rect_h, 2 * NOTE_TOP + len(lines) * line_h)
            top = min(h, max(note_h + 4.0, h - ny * h))  # Never above the page: there it begins.
            if opacity:
                c.setFillColor(_safe_hex_color(ann.get("color"), "#FEF08A"))
                c.setFillAlpha(opacity)
                c.setStrokeColor(_safe_hex_color(ann.get("border_color"), "#CA8A04"))
                c.setStrokeAlpha(opacity)
                c.setLineWidth(1.0)
                c.roundRect(x + 0.5, top - note_h + 0.5, note_w - 1.0, note_h - 1.0, 5, fill=1, stroke=1)
            c.setFillAlpha(1.0)
            c.setStrokeAlpha(1.0)
            note_fg = _safe_hex_color(ann.get("text_color"), "#1F2937")
            for idx, ln in enumerate(lines):
                _draw_styled_text_line(
                    c,
                    ln,
                    x + NOTE_SIDE,
                    top - NOTE_TOP - font_size * 1.05 - idx * line_h,
                    note_w - 2 * NOTE_SIDE,
                    font_name,
                    font_size,
                    note_fg,
                    bold=is_bold,
                    italic=is_italic,
                    underline=is_underline,
                    align="left",
                )

        elif kind in ("image", "signature", "stamp"):
            b64 = str(ann.get("image_base64") or "")
            if not b64:
                return
            opacity = max(0.05, min(float(ann.get("opacity", 1.0)), 1.0))
            known = c.__dict__.setdefault("foldpdf_pictures", {})  # Copies on a page are read once.
            if (b64, opacity) in known:
                _put_picture(c, known[b64, opacity][0], x, y, rect_w, rect_h, mask=known[b64, opacity][1])
                return
            raw_bytes = _decode_data_url_or_b64(b64)
            with Image.open(io.BytesIO(raw_bytes)) as im:
                turned = im.getexif().get(0x0112, 1) not in (0, 1)  # A photo that is shown another way than it is stored
                if im.format == "JPEG" and im.mode in ("RGB", "L") and opacity >= 0.99 and not turned:
                    known[b64, opacity] = ImageReader(io.BytesIO(raw_bytes)), None  # As it is
                    _put_picture(c, known[b64, opacity][0], x, y, rect_w, rect_h)
                    return
                shown = ImageOps.exif_transpose(im) if turned else im
                clear = opacity < 0.99 or shown.mode in ("RGBA", "LA", "PA", "La", "RGBa") or "transparency" in shown.info
                picture = shown.convert("RGBA" if clear else "RGB")
            if opacity < 0.99:
                picture.putalpha(picture.getchannel("A").point(lambda px: int(px * opacity)))
            known[b64, opacity] = ImageReader(picture), "auto" if clear else None
            _put_picture(c, known[b64, opacity][0], x, y, rect_w, rect_h, mask=known[b64, opacity][1])

        elif kind == "text_edit":
            # Light text editing: opaque background cover rect + rewrite in chosen open-source/OS font
            new_text = str(ann.get("text") or "")
            bg = _safe_hex_color(ann.get("bg_color"), "#FFFFFF")
            fg = _safe_hex_color(ann.get("color"), "#202124")
            pad_x = pad_y = 0.0 if ann.get("baseline") is not None else 1.5
            cover_x = max(0.0, x - pad_x)
            cover_y = max(0.0, y - pad_y)
            cover_w = rect_w + pad_x * 2
            cover_h = rect_h + pad_y * 2
            c.setFillColor(bg)
            c.setFillAlpha(1.0)
            c.rect(cover_x, cover_y, cover_w, cover_h, fill=1, stroke=0)
            if new_text:
                font_size = max(6.5, min(float(ann.get("font_size", max(9.0, rect_h * 0.78))), 72.0))
                lines = new_text.replace("\r\n", "\n").split("\n")
                if len(lines) == 1:
                    # Only the replacement line can resize. The cover above
                    # always uses the original PDF/OCR bounds.
                    line_h = rect_h
                    if ann.get("line_width") and ann.get("line_height"):
                        rect_w = max(1.0, min(w - x, float(ann["line_width"]) * w))
                        line_h = max(1.0, min(h * (1 - ny), float(ann["line_height"]) * h))
                        font_size = min(font_size, line_h * 0.9)
                    tw = text_width(lines[0], font_name, font_size)
                    # Keep the original point size and baseline. A wider
                    # replacement contracts only horizontally, as in the preview.
                    if tw > rect_w:
                        c.translate(x, 0)
                        c.scale(rect_w / tw, 1)
                        x = 0
                        rect_w = tw
                    if line_h != rect_h:
                        baseline = y + rect_h - line_h * 0.5 - font_size * 0.4
                    elif ann.get("baseline") is not None:
                        baseline = y + rect_h - float(ann["baseline"]) * h
                    else:
                        baseline = y + max(1.0, (rect_h - font_size * 0.82) * 0.5)
                    _draw_styled_text_line(
                        c,
                        lines[0],
                        x,
                        baseline,
                        rect_w,
                        font_name,
                        font_size,
                        fg,
                        bold=is_bold,
                        italic=is_italic,
                        underline=is_underline,
                        align=align,
                    )
                else:
                    line_h = font_size * 1.24
                    top_y = y + rect_h - font_size * 0.85
                    for idx, ln in enumerate(lines):
                        _draw_styled_text_line(
                            c,
                            ln,
                            x,
                            top_y - idx * line_h,
                            rect_w,
                            font_name,
                            font_size,
                            fg,
                            bold=is_bold,
                            italic=is_italic,
                            underline=is_underline,
                            align=align,
                        )
    finally:
        c.restoreState()


def _letters_of_font(fonts: Fonts, name: str, letters: set[str], keep: list) -> dict[str, Any]:
    """Letters of an installed font, cut out and ready to go into the document."""
    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer)
    draw_font_runs(c, "".join(sorted(letters | {" "})), 0, 0, name, 12)
    c.save()
    buffer.seek(0)
    source = pikepdf.open(buffer)
    keep.append(source)  # Its fonts are read when the document is saved.
    return lend(fonts, source.pages[0])


def _shares(color: str) -> tuple[float, float, float]:
    """#RRGGBB as shares of red, green and blue"""
    return tuple(part / 255 for part in _hex_to_rgb_tuple(color))


def change_lines(input_path: str | Path, output_path: str | Path, edits: Sequence[dict[str, Any]], *,
                 password: Optional[str] = None) -> set[int]:
    """Change words of lines and keep every other letter in its own font.

    Returns the edits that worked, by their position. The file is written only when there are any.
    """
    by_page: dict[int, list[int]] = {}
    letters: set[str] = set()
    for i, edit in enumerate(edits):
        if edit.get("type") == "text_edit" and isinstance(edit.get("in_place"), str):
            by_page.setdefault(int(edit.get("page_index", 0)), []).append(i)
            letters |= new_letters(edit["in_place"], str(edit.get("text") or ""))
    done: set[int] = set()
    if not by_page:
        return done
    keep: list[pikepdf.Pdf] = []
    with _open_pikepdf(input_path, password=password) as pdf:
        fonts, installed = Fonts(pdf), {}
        with _PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(input_path), password=password or None)
        try:
            for number, wanted in by_page.items():
                if not 0 <= number < len(pdf.pages):
                    continue
                try:
                    content = PageText(pdf, pdf.pages[number], fonts)
                    lines, styles, width, left = _lines_to_change(doc, number, [edits[i] for i in wanted], content)
                except Exception:
                    logging.debug("Page %d cannot be edited in place", number + 1, exc_info=True)
                    continue

                def borrow(look, spot):
                    style = {**look, **{k: v for k, v in styles.get(spot, {}).items() if v}}
                    font_id, real = match_font(style["font_name"], bold=style["bold"], serif=look["serif"])
                    if font_id not in installed:
                        installed[font_id] = _letters_of_font(fonts, resolve_font_name(font_id), letters, keep)
                    ink = style.get("ink_color") or "#202124"
                    return Ink(installed[font_id], style["bold"] and not real, style["italic"], chosen or _shares(ink))

                changed, sheet, chosen = False, None, None
                for i in wanted:
                    line = _same_line(lines, edits[i])
                    if line is None:
                        continue
                    try:
                        text = str(edits[i].get("text") or "")
                        chosen = _shares(edits[i]["new_color"]) if edits[i].get("new_color") else None
                        size = float(edits[i].get("new_size") or 0)
                        scale = max(4.0, min(size, 144.0)) / line["font_size"] if size else 1.0
                        if sheet is None and (scale != 1.0 or len(text) != len(line["text"])):
                            sheet = _gray_page(doc, number)
                        limits = _line_limits(lines, line, width, left, sheet)
                        change_line(content, line["spots"], text, borrow=borrow, limits=limits, color=chosen, scale=scale,
                                    align=_line_align(lines, line, (limits[2] - left) / width, (limits[1] - left) / width))
                    except Unsupported as reason:
                        logging.debug("A line on page %d is written again: %s", number + 1, reason)
                        continue
                    done.add(i)
                    changed = True
                if changed:
                    content.write()
        finally:
            with _PDFIUM_LOCK:
                doc.close()
        if done:
            pdf.save(str(output_path))
    for source in keep:
        source.close()
    return done


def show_changed_lines(input_path: str | Path, folder: Path, edits: Sequence[dict[str, Any]],
                       scale: float) -> list[Optional[dict[str, Any]]]:
    """Pictures of changed lines, as they will be in the saved file. None where a line has to be written again."""
    shown: list[Optional[dict[str, Any]]] = [None] * len(edits)
    turns = {_turn_of(edit) for edit in edits}
    if turns - {0}:
        for turn in turns:
            some = [i for i, edit in enumerate(edits) if _turn_of(edit) == turn]
            upright = Path(folder) / f"upright_{uuid.uuid4().hex[:10]}.pdf"
            try:
                turn_pages(input_path, upright, [int(edits[i].get("page_index", 0)) for i in some], -turn)
                found = show_changed_lines(upright, folder, [{**edits[i], "turn": 0} for i in some], scale)
            finally:
                upright.unlink(missing_ok=True)
            for i, one in zip(some, found):
                shown[i] = one
        return shown
    changed = Path(folder) / f"lines_{uuid.uuid4().hex[:10]}.pdf"
    try:
        done = change_lines(input_path, changed, edits)
        for number in sorted({int(edits[i].get("page_index", 0)) for i in done}):
            with _PDFIUM_LOCK:
                doc = pdfium.PdfDocument(str(changed))
                try:
                    page = doc[number]
                    textpage = page.get_textpage()
                    try:
                        width, height = page.get_size()
                        lines = _visual_lines(textpage, page, edges=True)
                    finally:
                        textpage.close()
                        page.close()
                finally:
                    doc.close()
            with Image.open(io.BytesIO(render_page_png(changed, number, scale=scale))) as opened:
                picture = opened.convert("RGB")
            for i in done:
                edit = edits[i]
                if int(edit.get("page_index", 0)) != number:
                    continue
                x, y, w, h = (float(edit[key]) for key in ("nx", "ny", "nw", "nh"))
                text = str(edit.get("text") or "").strip()
                # The old line, and the new one if it got longer
                parts = [o for o in lines if abs(o["ny"] + o["baseline"] - y - float(edit["baseline"])) < 0.2 * h
                         and o["nx"] >= x - 0.002 and o["text"] in text]
                right = max([x + w] + [o["nx"] + o["nw"] for o in parts])
                pad = 0.12 * h
                if edit.get("new_size") and edit.get("old_size"):  # Taller letters reach further up.
                    more = max(0.0, float(edit["new_size"]) / float(edit["old_size"]) - 1) * h
                    y, h = y - more, h + 1.3 * more
                box = (math.floor(max(0, x - pad * height / width) * picture.width),
                       math.floor(max(0, y - pad) * picture.height),
                       math.ceil(min(1, right + pad * height / width) * picture.width),
                       math.ceil(min(1, y + h + pad) * picture.height))
                data = io.BytesIO()
                picture.crop(box).save(data, "PNG")
                whole = next((o for o in parts if o["text"] == text), None)
                shown[i] = dict(image="data:image/png;base64," + base64.b64encode(data.getvalue()).decode(),
                                nx=box[0] / picture.width, ny=box[1] / picture.height,
                                nw=(box[2] - box[0]) / picture.width, nh=(box[3] - box[1]) / picture.height,
                                edges=whole["edges"] if whole else None)
    finally:
        changed.unlink(missing_ok=True)
    return shown


def _lines_to_change(doc, number: int, edits: list[dict[str, Any]], content: PageText):
    with _PDFIUM_LOCK:
        page = doc[number]
        try:
            textpage = page.get_textpage()
            try:
                lines = _join_rows(_visual_lines(textpage, page, spots=True), page.get_size()[0], lambda: content)
                styles = {spot["index"]: _source_style(textpage, spot["index"])
                          for line in (_same_line(lines, edit) for edit in edits) if line for spot in line["spots"]}
                return lines, styles, page.get_size()[0], page.get_bbox()[0]
            finally:
                textpage.close()
        finally:
            page.close()


def _gray_page(doc, number: int) -> np.ndarray:
    with _PDFIUM_LOCK:
        page = doc[number]
        try:
            bitmap = page.render(scale=min(2, 4000 / max(page.get_size())), grayscale=True)
            try:
                return np.array(bitmap.to_pil().convert("L"), dtype=np.int16)
            finally:
                bitmap.close()
        finally:
            page.close()


def _same_line(lines: list[dict[str, Any]], edit: dict[str, Any]) -> Optional[dict[str, Any]]:
    for line in lines:
        if line["text"] == edit["in_place"] and line["spots"] and all(
                abs(line[key] - float(edit.get(key, -1))) < 0.002 for key in ("nx", "ny", "nw", "nh")):
            return line
    return None


def _line_align(lines: list[dict[str, Any]], line: dict[str, Any], before: float, free: float) -> float:
    """Which part of a line stays in place when its length changes. Told by the lines around it."""
    def same(value, key):
        return any(abs(key(o) - value) < 0.001 for o in lines if o is not line)

    start, end = line["nx"], line["nx"] + line["nw"]
    at_start, at_end = same(start, lambda o: o["nx"]), same(end, lambda o: o["nx"] + o["nw"])
    if at_start != at_end:
        return float(at_end)
    middle = (start + end) / 2
    if not at_start and line["nw"] < 0.75 and (abs(middle - 0.5) < 0.002 or same(middle, lambda o: o["nx"] + o["nw"] / 2)):
        return 0.5
    # At the right end of its table cell, like most numbers
    return 1.0 if free - end < 0.5 * (start - before) and free - end < 1.5 * line["nh"] else 0.0


def _line_limits(lines: list[dict[str, Any]], line: dict[str, Any], width: float, left: float,
                 sheet=None) -> tuple[float, float, float]:
    """The right edge of its column, and both ends of the free space around it."""
    start, end = line["nx"], line["nx"] + line["nw"]
    gap, margin = 0.4 * line["font_size"] / width, 18 / width
    row = [o for o in lines if o is not line
           and min(o["ny"] + o["nh"], line["ny"] + line["nh"]) - max(o["ny"], line["ny"]) > 0.3 * min(o["nh"], line["nh"])]
    free = min([1 - margin] + [o["nx"] - gap for o in row if o["nx"] >= end - 0.002])
    before = max([margin] + [o["nx"] + o["nw"] + gap for o in row if o["nx"] + o["nw"] <= start + 0.002])
    if sheet is not None:
        # The border of a table or card
        free = _until_border(sheet, line, end, free, 2 / width)
        before = _until_border(sheet, line, start, before, 2 / width)
    column = max(o["nx"] + o["nw"] for o in lines if o["nx"] < end and o["nx"] + o["nw"] > start)
    free, before = max(free, end), min(before, start)
    return left + max(end, min(column, free)) * width, left + free * width, left + before * width


def _until_border(sheet, line: dict[str, Any], at: float, to: float, space: float) -> float:
    """How far one can go from the end of a line before an upright line or another background starts."""
    height, width = sheet.shape
    pad = 0.05 * line["nh"]
    band = sheet[max(0, round((line["ny"] - pad) * height)):round((line["ny"] + line["nh"] + pad) * height)]
    a, b = sorted((round(at * width), round(to * width)))
    if to > at:
        a += 2
        band = band[:, a:b]
    else:
        b -= 2
        band = band[:, a:b][:, ::-1]
    if band.shape[1] < 3 or not band.shape[0]:
        return to
    tone = np.median(band, axis=0)
    plain = (np.abs(band - tone) < 14).mean(axis=0) > 0.8
    jump = np.abs(np.diff(tone)) > 14
    found = np.flatnonzero(jump & plain[1:] & plain[:-1])
    if not len(found):
        return to
    step = (int(found[0]) + 1) / width
    return a / width + step - space if to > at else b / width - step + space


def _is_page_text(ann: dict[str, Any]) -> bool:
    """A change to the text of the page itself. It lies under everything that is drawn on the page."""
    return ann.get("type") == "text_edit" or bool(ann.get("below"))


def _apply_turned(input_path, output_path, annotations, turned, password) -> dict[str, Any]:
    """Changes to lines that run another way are made while their pages are upright."""
    folder = Path(output_path).parent
    folder.mkdir(parents=True, exist_ok=True)
    now, made = Path(input_path), []
    try:
        def step() -> Path:
            made.append(folder / f"turned_{uuid.uuid4().hex[:10]}.pdf")
            return made[-1]

        for turn in turned:
            some = [{key: value for key, value in ann.items() if key != "turn"} for ann in annotations if _is_page_text(ann) and _turn_of(ann) == turn]
            numbers = [int(ann.get("page_index", 0)) for ann in some]
            upright = turn_pages(now, step(), numbers, -turn, password=password)
            password = None
            res = apply_annotations(upright, changed := step(), some)
            now = turn_pages(changed, step(), numbers, turn)
        rest = [ann for ann in annotations if not (_is_page_text(ann) and _turn_of(ann))]
        if rest:
            res = apply_annotations(now, output_path, rest)
        else:
            now.replace(output_path)
    finally:
        for path in made:
            path.unlink(missing_ok=True)
    return {**res, "output_path": str(output_path), "size_bytes": Path(output_path).stat().st_size, "annotation_count": len(annotations),
            "pages_modified": len({int(ann.get("page_index", 0)) for ann in annotations})}


def apply_annotations(
    input_path: str | Path,
    output_path: str | Path,
    annotations: Sequence[dict[str, Any]],
    *,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Burn interactive annotations, stamps, signatures, images, and light text edits onto a PDF."""
    if not annotations:
        raise PDFEngineError("目前沒有待套用的批註或文字修改項目。")
    turned = sorted({_turn_of(ann) for ann in annotations if _is_page_text(ann)} - {0})
    if turned:
        return _apply_turned(input_path, output_path, annotations, turned, password)

    # Words that changed inside a line go into the page itself. The rest is drawn on top.
    changed_path = Path(output_path).with_suffix(f".{uuid.uuid4().hex[:8]}.lines.pdf")
    changed_path.parent.mkdir(parents=True, exist_ok=True)
    done = change_lines(input_path, changed_path, annotations, password=password)

    by_page: dict[int, list[dict[str, Any]]] = {}
    modified = {int(ann.get("page_index", 0)) for ann in annotations}
    for i, ann in enumerate(annotations):
        if i not in done:
            by_page.setdefault(int(ann.get("page_index", 0)), []).append(ann)

    font_name = get_cjk_font_name()

    def builder(idx: int, total: int, w: float, h: float) -> Optional[bytes]:
        items = by_page.get(idx, [])
        if not items:
            return None
        buf = io.BytesIO()
        c = rl_canvas.Canvas(buf, pagesize=(w, h))
        for ann in sorted(items, key=lambda item: not _is_page_text(item)):  # The rest in the order it was drawn
            turn = _turn_of(ann)
            if not turn:
                _draw_single_annotation(c, ann, w, h, font_name)
                continue
            c.saveState()  # Drawn before the page was turned, and turned with it
            c.transform(*sheet_matrix(turn, w, h))
            _draw_single_annotation(c, ann, *((h, w) if turn % 180 else (w, h)), font_name)
            c.restoreState()
        c.showPage()
        c.save()
        return buf.getvalue()

    try:
        res = (_merge_overlay_onto_pdf(changed_path, output_path, builder) if done else
               _merge_overlay_onto_pdf(input_path, output_path, builder, password=password))
    finally:
        changed_path.unlink(missing_ok=True)
    res["annotation_count"] = len(annotations)
    res["pages_modified"] = len(modified)
    return res


# ---------------------------------------------------------------------------
# 3. True Permanent Redaction (Destroys Underlying Text & Pixels!)
# ---------------------------------------------------------------------------


MAX_REDACT_PIXELS = 80_000_000  # More than A0 at 220 DPI


def apply_redactions(
    input_path: str | Path,
    output_path: str | Path,
    redactions: Sequence[dict[str, Any]],
    *,
    dpi: int = 220,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Permanently redact specified regions by rasterizing affected pages with opaque masks.

    Guarantees that underlying text, vector glyphs, and embedded images within redacted
    regions are physically erased from the PDF content stream and cannot be copied or searched.
    Pages without redaction boxes remain untouched vector pages.
    """
    if not redactions:
        raise PDFEngineError("請先在頁面上框選或搜尋至少一處要塗黑的敏感區域。")

    by_page: dict[int, list[dict[str, Any]]] = {}
    for r in redactions:
        p_idx = int(r.get("page_index", 0))
        by_page.setdefault(p_idx, []).append(r)

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    eff_dpi = max(150, min(int(dpi), 300))
    scale = eff_dpi / 72.0
    font_name = get_cjk_font_name()

    with _open_pikepdf(input_path, password=password) as src:
        total = len(src.pages)
        out_pdf = pikepdf.Pdf.new()
        temp_pdfs: list[pikepdf.Pdf] = []
        try:
            for p_idx in range(total):
                page_rects = by_page.get(p_idx)
                if not page_rects:
                    out_pdf.pages.append(src.pages[p_idx])
                    continue

                # Determine exact visual page size in PDF points
                with _PDFIUM_LOCK:
                    fdoc = pdfium.PdfDocument(str(input_path), password=password or None)
                    try:
                        fpage = fdoc[p_idx]
                        try:
                            vis_w, vis_h = fpage.get_size()
                        finally:
                            fpage.close()
                    finally:
                        fdoc.close()

                # Render affected page to crisp RGB bitmap and paint solid opaque masks directly on pixels.
                # A drawing of several meters is rendered less finely, so that it fits in memory.
                fit = min(scale, math.sqrt(MAX_REDACT_PIXELS / max(1.0, vis_w * vis_h)))
                png_bytes = render_page_png(input_path, p_idx, scale=fit, password=password)
                with Image.open(io.BytesIO(png_bytes)) as im:
                    rgb = im.convert("RGB")
                    iw, ih = rgb.size
                    draw = ImageDraw.Draw(rgb)
                    bleed_px = max(2, int(round(fit * 1.2)))
                    for rect in page_rects:
                        nx = max(0.0, min(1.0, float(rect.get("nx", 0.0))))
                        ny = max(0.0, min(1.0, float(rect.get("ny", 0.0))))
                        nw = max(0.002, min(1.0 - nx, float(rect.get("nw", 0.0))))
                        nh = max(0.002, min(1.0 - ny, float(rect.get("nh", 0.0))))
                        x0 = max(0, int(math.floor(nx * iw)) - bleed_px)
                        y0 = max(0, int(math.floor(ny * ih)) - bleed_px)
                        x1 = min(iw, int(math.ceil((nx + nw) * iw)) + bleed_px)
                        y1 = min(ih, int(math.ceil((ny + nh) * ih)) + bleed_px)
                        fill_rgb = _hex_to_rgb_tuple(rect.get("color"), (0, 0, 0))
                        draw.rectangle([x0, y0, x1, y1], fill=fill_rgb)

                    img_buf = io.BytesIO()
                    rgb.save(img_buf, format="JPEG", quality=92, optimize=True)
                    img_buf.seek(0)

                # Build brand-new clean single-page PDF containing ONLY the redacted image (+ optional label)
                page_buf = io.BytesIO()
                c = rl_canvas.Canvas(page_buf, pagesize=(vis_w, vis_h))
                c.drawImage(ImageReader(img_buf), 0, 0, width=vis_w, height=vis_h)
                for rect in page_rects:
                    label = str(rect.get("label") or "").strip()
                    if not label:
                        continue
                    nx = max(0.0, min(1.0, float(rect.get("nx", 0.0))))
                    ny = max(0.0, min(1.0, float(rect.get("ny", 0.0))))
                    nw = max(0.002, min(1.0 - nx, float(rect.get("nw", 0.0))))
                    nh = max(0.002, min(1.0 - ny, float(rect.get("nh", 0.0))))
                    rx = nx * vis_w
                    rw = nw * vis_w
                    rh = nh * vis_h
                    ry = vis_h - (ny + nh) * vis_h
                    fs = max(6.0, min(11.0, rh * 0.55))
                    tw = stringWidth(label, font_name, fs)
                    if tw > rw * 0.92 and rw > 16.0:
                        fs = max(5.5, fs * ((rw * 0.9) / tw))
                    c.setFillColor(HexColor("#FFFFFF"))
                    c.setFont(font_name, fs)
                    c.drawCentredString(rx + rw * 0.5, ry + (rh - fs * 0.72) * 0.5, label)
                c.showPage()
                c.save()

                page_buf.seek(0)
                redacted_pdf = pikepdf.open(page_buf)
                temp_pdfs.append(redacted_pdf)
                out_pdf.pages.append(redacted_pdf.pages[0])

            out_pdf.remove_unreferenced_resources()
            out_pdf.save(str(out_path), object_stream_mode=pikepdf.ObjectStreamMode.generate)
        finally:
            for tp in temp_pdfs:
                try:
                    tp.close()
                except Exception:
                    pass
            out_pdf.close()

    return {
        "output_path": str(out_path),
        "page_count": total,
        "redacted_pages": sorted(p + 1 for p in by_page.keys()),
        "redaction_count": len(redactions),
        "size_bytes": out_path.stat().st_size,
    }


# ---------------------------------------------------------------------------
# 4. Interactive PDF AcroForm Inspection & Filling
# ---------------------------------------------------------------------------


def _resolve_field_full_name(annot_obj: Any) -> str:
    parts: list[str] = []
    cur = annot_obj
    depth = 0
    while cur is not None and depth < 12:
        t = cur.get("/T")
        if t:
            parts.append(str(t))
        parent = cur.get("/Parent")
        cur = parent.get_object() if hasattr(parent, "get_object") else parent
        depth += 1
    parts.reverse()
    return ".".join(parts)


def _resolve_inherited(annot_obj: Any, key: str) -> Any:
    cur = annot_obj
    depth = 0
    while cur is not None and depth < 12:
        if key in cur:
            val = cur.get(key)
            return val.get_object() if hasattr(val, "get_object") else val
        parent = cur.get("/Parent")
        cur = parent.get_object() if hasattr(parent, "get_object") else parent
        depth += 1
    return None


def inspect_form_fields(pdf_path: str | Path, *, password: Optional[str] = None) -> list[dict[str, Any]]:
    """Inspect all AcroForm widget fields across pages with normalized coordinates."""
    norm_buf = io.BytesIO()
    with _open_pikepdf(pdf_path, password=password) as src:
        repair(src)  # The names are the same when the fields are filled in.
        src.save(norm_buf)
    norm_buf.seek(0)

    reader = pypdf.PdfReader(norm_buf)
    fields: list[dict[str, Any]] = []
    seen_names: dict[str, dict[str, Any]] = {}

    for p_idx, page in enumerate(reader.pages):
        box = page.cropbox if page.cropbox is not None else page.mediabox
        x0 = float(box.left)
        y0 = float(box.bottom)
        pw = max(1.0, float(box.right) - x0)
        ph = max(1.0, float(box.top) - y0)

        annots = page.get("/Annots") or []
        if hasattr(annots, "get_object"):
            annots = annots.get_object()
        for ref in annots:
            try:
                obj = ref.get_object()
            except Exception:
                continue
            if str(obj.get("/Subtype", "")) != "/Widget":
                continue
            ft = str(_resolve_inherited(obj, "/FT") or "")
            if ft not in ("/Tx", "/Btn", "/Ch"):
                continue
            name = _resolve_field_full_name(obj)
            if not name:
                continue

            rect = obj.get("/Rect")
            nx = ny = nw = nh = 0.0
            if rect and len(rect) == 4:
                rl, rb, rr, rt = [float(v) for v in rect]
                left = min(rl, rr) - x0
                right = max(rl, rr) - x0
                bottom = min(rb, rt) - y0
                top = max(rb, rt) - y0
                nx = max(0.0, min(1.0, left / pw))
                ny = max(0.0, min(1.0, (ph - top) / ph))
                nw = max(0.01, min(1.0 - nx, (right - left) / pw))
                nh = max(0.01, min(1.0 - ny, (top - bottom) / ph))
                # Where the box is on the page as it is shown
                for _ in range(int(page.get("/Rotate", 0) or 0) % 360 // 90):
                    nx, ny, nw, nh = 1.0 - ny - nh, nx, nh, nw

            ff = int(_resolve_inherited(obj, "/Ff") or 0)
            raw_val = _resolve_inherited(obj, "/V")
            val_str = "" if raw_val is None else str(raw_val).lstrip("/")

            on_state = "Yes"
            ap = obj.get("/AP")
            if ap and hasattr(ap, "get_object"):
                ap = ap.get_object()
            if isinstance(ap, dict) and "/N" in ap:
                ap_n = ap["/N"]
                if hasattr(ap_n, "get_object"):
                    ap_n = ap_n.get_object()
                if isinstance(ap_n, dict):
                    states = [str(k).lstrip("/") for k in ap_n.keys() if str(k) != "/Off"]
                    if states:
                        on_state = states[0]

            if ft == "/Tx":
                field_type = "text"
                value: Any = "" if raw_val is None else str(raw_val)
                options: list[str] = []
            elif ft == "/Ch":
                field_type = "choice"
                value = "" if raw_val is None else str(raw_val)
                raw_opt = _resolve_inherited(obj, "/Opt") or []
                options = []
                for o in raw_opt:
                    o = o.get_object() if hasattr(o, "get_object") else o
                    if isinstance(o, (list, tuple)) and o:
                        options.append(str(o[-1]))
                        if raw_val is not None and str(o[0]) == str(raw_val):
                            value = str(o[-1])  # The document keeps a short form of it.
                    else:
                        options.append(str(o))
            else:
                is_radio = bool(ff & (1 << 15))
                is_push = bool(ff & (1 << 16))
                if is_push:
                    continue
                if is_radio:
                    field_type = "radio"
                    value = val_str if val_str != "Off" else ""
                    options = [on_state]
                else:
                    field_type = "checkbox"
                    as_val = str(obj.get("/AS", "") or "").lstrip("/")
                    checked = (val_str not in ("", "Off")) or (as_val not in ("", "Off"))
                    value = checked
                    options = []

            if name in seen_names:  # The same field in another place, or one more choice of it
                first = seen_names[name]
                if ft == "/Btn" and first["field_type"] in ("radio", "checkbox") and on_state != first["on_state"]:
                    if first["field_type"] == "checkbox":
                        first.update(field_type="radio", options=[first["on_state"]], value="" if val_str == "Off" else val_str)
                    if on_state not in first["options"]:
                        first["options"].append(on_state)
                continue

            alt_label = str(_resolve_inherited(obj, "/TU") or "").strip() or name
            entry = {
                "name": name,
                "label": alt_label,
                "field_type": field_type,
                "value": value,
                "options": options,
                "on_state": on_state,
                "page_index": p_idx,
                "page_number": p_idx + 1,
                "nx": round(nx, 5),
                "ny": round(ny, 5),
                "nw": round(nw, 5),
                "nh": round(nh, 5),
            }
            seen_names[name] = entry
            fields.append(entry)

    return fields


def _fields_shown(pdf: pikepdf.Pdf) -> dict[str, list[tuple[Any, Any]]]:
    """The boxes of each field with the page they are on"""
    found: dict[str, list[tuple[Any, Any]]] = {}
    for page in pdf.pages:
        for annot in page.obj.get("/Annots") or []:
            if isinstance(annot, pikepdf.Dictionary) and annot.get("/Subtype") == pikepdf.Name.Widget:
                name = full_name(annot)
                if name:
                    found.setdefault(name, []).append((page, annot))
    return found


def _box_size(widget: Any) -> tuple[float, float, int]:
    left, bottom, right, top = (float(v) for v in widget["/Rect"])
    turn = int((widget.get("/MK") or {}).get("/R", 0) or 0) % 360
    width, height = max(1.0, abs(right - left)), max(1.0, abs(top - bottom))
    return (height, width, turn) if turn in (90, 270) else (width, height, turn)


def _pdf_color(values: Any) -> Optional[str]:
    v = [max(0.0, min(1.0, float(x))) for x in values or []]
    if len(v) == 1:
        v = v * 3
    elif len(v) == 4:
        v = [(1 - x) * (1 - v[3]) for x in v[:3]]
    return "#" + "".join(f"{round(x * 255):02x}" for x in v) if len(v) == 3 else None


def _draw_field(c: Any, widget: Any, text: str, form: Any) -> None:
    """What a text field shows: its frame, and the text in the size and color it asks for"""
    width, height, _ = _box_size(widget)
    look = widget.get("/MK") or {}
    ground, edge = _pdf_color(look.get("/BG")), _pdf_color(look.get("/BC"))
    line = float((widget.get("/BS") or {}).get("/W", 1)) if edge else 0.0
    if ground or line:
        c.setLineWidth(line)
        c.setFillColor(HexColor(ground or "#ffffff"))
        c.setStrokeColor(HexColor(edge or "#000000"))
        c.rect(line / 2, line / 2, width - line, height - line, fill=int(bool(ground)), stroke=int(line > 0))
    if not text.strip():
        return
    wanted = str(inherited(widget, "/DA") or form.get("/DA") or "")
    size = re.search(r"([\d.]+)\s+Tf", wanted)
    fs = float(size.group(1)) if size else 0.0
    if not fs or fs > height:
        fs = max(6.0, min(14.0, height * 0.62))
    ink = re.search(r"((?:[\d.]+\s+){1,4})(?:g|rg|k)\b", wanted)
    c.setFillColor(HexColor(_pdf_color(ink.group(1).split()) or "#111827") if ink else HexColor("#111827"))
    flags = int(inherited(widget, "/Ff") or 0)
    align = int(inherited(widget, "/Q") or form.get("/Q") or 0)
    limit = int(inherited(widget, "/MaxLen") or 0)
    if flags & (1 << 13):
        text = "*" * len(text)
    font = get_cjk_font_name()

    def put(line_text: str, y: float) -> None:
        wide = stringWidth(line_text, font, fs)
        x = 3.0 if align == 0 else (width - wide) / 2 if align == 1 else width - wide - 3.0
        c.drawString(max(1.0, x), y, line_text)

    c.setFont(font, fs)
    if flags & (1 << 24) and limit:  # One letter in each cell
        cell = width / limit
        for i, letter in enumerate(text[:limit]):
            c.drawString((i + 0.5) * cell - stringWidth(letter, font, fs) / 2, (height - fs * 0.82) / 2, letter)
    elif flags & (1 << 12) or height > fs * 2.1:
        y = height - 3.0 - fs * 0.85
        for part in _wrap_text_lines(text, font, fs, max(20.0, width - 6.0)):
            if y < 0:
                break
            put(part, y)
            y -= fs * 1.25
    else:
        text = " ".join(text.splitlines())
        wide = stringWidth(text, font, fs)
        if wide > width - 4.0 and width > 20.0:
            fs = max(5.0, fs * (width - 4.0) / wide)
            c.setFont(font, fs)
        put(text, max(1.5, (height - fs * 0.82) / 2))


def _look_of(widget: Any) -> Optional[Any]:
    """The picture of a field for the state it is in"""
    normal = (widget.get("/AP") or {}).get("/N")
    if isinstance(normal, pikepdf.Dictionary) and not isinstance(normal, pikepdf.Stream):
        normal = normal.get(widget.get("/AS", pikepdf.Name.Off))
    return normal if isinstance(normal, pikepdf.Stream) else None


def _put_on_page(pdf: pikepdf.Pdf, page: Any, widget: Any, look: Any) -> None:
    """Draw the picture of a field where readers show it, as part of the page"""
    box = [float(v) for v in look.get("/BBox", [0, 0, 1, 1])]
    m = [float(v) for v in look.get("/Matrix", [1, 0, 0, 1, 0, 0])]
    corners = [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x in box[::2] for y in box[1::2]]
    x0, x1 = min(p[0] for p in corners), max(p[0] for p in corners)
    y0, y1 = min(p[1] for p in corners), max(p[1] for p in corners)
    rect = [float(v) for v in widget["/Rect"]]
    left, right, bottom, top = min(rect[::2]), max(rect[::2]), min(rect[1::2]), max(rect[1::2])
    if x1 - x0 < 1e-6 or y1 - y0 < 1e-6:
        return
    sx, sy = (right - left) / (x1 - x0), (top - bottom) / (y1 - y0)
    look["/Type"], look["/Subtype"] = pikepdf.Name.XObject, pikepdf.Name.Form
    name = page.add_resource(look, pikepdf.Name.XObject)
    page.contents_add(f"q {sx:.6f} 0 0 {sy:.6f} {left - x0 * sx:.4f} {bottom - y0 * sy:.4f} cm {name} Do Q\n".encode())


def fill_form_fields(
    input_path: str | Path,
    output_path: str | Path,
    values: dict[str, Any],
    *,
    flatten: bool = False,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Write values into the fields of a form. They become part of the page when it is flattened.

    The text is drawn into the field, so it is where the field is, also on a page that has been turned.
    """
    field_map = {f["name"]: f for f in inspect_form_fields(input_path, password=password)}
    if not field_map:
        raise PDFEngineError("此 PDF 不包含互動式表單欄位；請改用左側的「文字框」與「簽名」填寫。")
    unknown = [name for name in values if name not in field_map]
    if unknown:
        raise PDFEngineError(f"找不到表單欄位「{unknown[0]}」，請按「重新掃描表單欄位」後再填寫。")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wanted: dict[str, Any] = {}
    with _open_pikepdf(input_path, password=password) as pdf:
        repair(pdf)
        form = pdf.Root.AcroForm
        redraw = bool(form.get("/NeedAppearances", False))
        shown = _fields_shown(pdf)
        to_draw: list[tuple[Any, str]] = []
        for name, meta in field_map.items():
            kind, raw = meta["field_type"], values.get(name, meta["value"])
            boxes = [widget for _, widget in shown.get(name, [])]
            if not boxes:
                raise PDFEngineError(f"表單欄位「{name}」無法寫入，內容尚未變更。")
            if kind in ("checkbox", "radio"):
                if kind == "checkbox":
                    wanted[name] = bool(raw) and str(raw).lower() not in ("false", "0", "off")
                    state = f"/{meta['on_state']}" if wanted[name] else "/Off"
                else:
                    wanted[name] = str(raw or "").strip()
                    state = f"/{wanted[name]}" if wanted[name] else "/Off"
                for one in map(field_of, boxes):  # It can be written as several of the same name.
                    one["/V"] = pikepdf.Name(state)
                for widget in boxes:
                    if "/T" not in widget and "/V" in widget:
                        del widget["/V"]
                    states = (widget.get("/AP") or {}).get("/N") or {}
                    widget["/AS"] = pikepdf.Name(state if state in states else "/Off")
                continue
            text = wanted[name] = "" if raw is None else str(raw)
            if text != meta["value"]:
                kept = text
                for option in inherited(boxes[0], "/Opt") or [] if kind == "choice" else []:
                    if isinstance(option, pikepdf.Array) and len(option) and str(option[-1]) == text:
                        kept = str(option[0])
                for one in map(field_of, boxes):
                    one["/V"] = pikepdf.String(kept)
                    for key in ("/RV", "/I"):  # The same content in another form
                        if key in one:
                            del one[key]
            for widget in boxes:
                if redraw or text != meta["value"] or _look_of(widget) is None:
                    to_draw.append((widget, text))

        drawn = None
        try:
            if to_draw:
                buf = io.BytesIO()
                c = rl_canvas.Canvas(buf)
                for widget, text in to_draw:
                    c.setPageSize(_box_size(widget)[:2])
                    _draw_field(c, widget, text, form)
                    c.showPage()
                c.save()
                drawn = pikepdf.open(io.BytesIO(buf.getvalue()))
                for (widget, _), art in zip(to_draw, drawn.pages):
                    look = pdf.copy_foreign(art.as_form_xobject())
                    turn = _box_size(widget)[2]
                    if turn:
                        cos, sin = {90: (0, 1), 180: (-1, 0), 270: (0, -1)}.get(turn, (1, 0))
                        look["/Matrix"] = pikepdf.Array([cos, sin, -sin, cos, 0, 0])
                    widget["/AP"] = pikepdf.Dictionary(N=look)
            if "/NeedAppearances" in form:
                del form["/NeedAppearances"]  # Each field has its picture now.
            if flatten:
                for page in pdf.pages:
                    annots = page.obj.get("/Annots") or []
                    fields = [a for a in annots if isinstance(a, pikepdf.Dictionary) and a.get("/Subtype") == pikepdf.Name.Widget]
                    if not fields:
                        continue
                    page.contents_add(b"q\n", prepend=True)
                    page.contents_add(b"\nQ\n")
                    for widget in fields:
                        button = str(inherited(widget, "/FT")) == "/Btn" and int(inherited(widget, "/Ff") or 0) & (1 << 16)
                        look = _look_of(widget)
                        if look is not None and not button and not int(widget.get("/F", 0)) & 0b100010:
                            _put_on_page(pdf, page, widget, look)
                    left = [a for a in annots if not any(a is w for w in fields)
                            and not (isinstance(a, pikepdf.Dictionary) and a.get("/Subtype") == pikepdf.Name.Widget)]
                    if left:
                        page.obj["/Annots"] = pikepdf.Array(left)
                    else:
                        del page.obj["/Annots"]
                del pdf.Root["/AcroForm"]
            pages = len(pdf.pages)
            pdf.save(str(out_path))
        finally:
            if drawn is not None:
                drawn.close()

    # Say that it is done only when it is in the file.
    stored = {f["name"]: f["value"] for f in inspect_form_fields(out_path)}
    failed = list(stored) if flatten else [name for name in values if stored.get(name) != wanted[name]]
    if failed:
        out_path.unlink(missing_ok=True)
        raise PDFEngineError(f"表單欄位「{failed[0]}」沒有寫入成功，文件保持原樣。")
    return {
        "output_path": str(out_path),
        "filled_count": len(values),
        "flattened": flatten,
        "page_count": pages,
        "size_bytes": out_path.stat().st_size,
    }


# ---------------------------------------------------------------------------
# 5. Offline Traditional Chinese / English Scanned PDF OCR (RapidOCR ONNX)
# ---------------------------------------------------------------------------


def ocr_pdf_to_searchable(
    input_path: str | Path,
    output_path: str | Path,
    *,
    page_indices: Optional[Sequence[int]] = None,
    dpi: int = 180,
    skip_existing_text: bool = False,
    password: Optional[str] = None,
    progress: Optional[Callable[[float, int], None]] = None,
) -> dict[str, Any]:
    """Run 100% offline RapidOCR on scanned PDF pages and inject an invisible searchable text layer."""
    eff_dpi = max(120, min(int(dpi), 260))
    scale = eff_dpi / 72.0
    font_name = get_cjk_font_name()

    with _open_pikepdf(input_path, password=password) as src:
        total_pages = len(src.pages)
    if total_pages <= 0:
        raise PDFEngineError("文件沒有任何頁面可執行 OCR。")

    targets = set(page_indices) if page_indices is not None else set(range(total_pages))
    ocr_by_page: dict[int, list[tuple[list[float], str, int]]] = {}  # The box as shares of the page, the text and its turn
    page_texts: list[dict[str, Any]] = []
    skipped_pages: list[int] = []
    total_lines = 0

    wanted = [p_idx for p_idx in sorted(targets) if 0 <= p_idx < total_pages]
    for number, p_idx in enumerate(wanted):
        if progress:
            progress(number / len(wanted), len(wanted))

        if skip_existing_text:
            existing = extract_page_text_blocks(input_path, p_idx, password=password)
            existing_chars = sum(len(b["text"]) for b in existing["blocks"])
            if existing_chars >= 15:
                skipped_pages.append(p_idx + 1)
                page_texts.append(
                    {
                        "page_number": p_idx + 1,
                        "skipped": True,
                        "text": "\n".join(b["text"] for b in existing["blocks"]),
                    }
                )
                continue

        png_bytes = render_page_png(input_path, p_idx, scale=scale, password=password)
        with Image.open(io.BytesIO(png_bytes)) as im:
            with im.convert("RGB") as rgb:
                _, lines = recognized_lines(rgb)
        txt_chunks = [text for _, text, _ in lines]

        ocr_by_page[p_idx] = lines
        total_lines += len(lines)
        page_texts.append(
            {
                "page_number": p_idx + 1,
                "skipped": False,
                "line_count": len(lines),
                "text": "\n".join(txt_chunks),
            }
        )

    if progress and wanted:
        progress(1, len(wanted))

    def builder(idx: int, total: int, w: float, h: float) -> Optional[bytes]:
        lines = ocr_by_page.get(idx)
        if not lines:
            return None
        buf = io.BytesIO()
        c = rl_canvas.Canvas(buf, pagesize=(w, h))
        for box, text, turn in lines:
            # Each line is written upright on a sheet that lies on the page as the line does.
            wide, tall = (h, w) if turn % 180 else (w, h)
            x0, y0, x1, y1 = turned_box(box, -turn)
            bx0, by_bot = x0 * wide, (1 - y1) * tall
            bw = max(4.0, (x1 - x0) * wide)
            bh = max(4.0, (y1 - y0) * tall)

            font_size = max(5.0, min(72.0, bh * 0.85))
            tw = text_width(text, font_name, font_size)
            horiz_scale = 100.0
            if tw > 0.5:
                horiz_scale = max(35.0, min(220.0, (bw / tw) * 100.0))

            tobj = c.beginText()
            tobj.setTextRenderMode(3)  # Invisible searchable/selectable text layer
            tobj.setHorizScale(horiz_scale)
            tobj.setTextOrigin(bx0, by_bot + bh * 0.14)
            for face, part in font_runs(text, font_name):
                tobj.setFont(face, font_size)
                tobj.textOut(part)
            c.saveState()
            c.transform(*sheet_matrix(turn, w, h))
            c.drawText(tobj)
            c.restoreState()

        c.showPage()
        c.save()
        return buf.getvalue()

    res = _merge_overlay_onto_pdf(input_path, output_path, builder, password=password)
    res["ocr_pages"] = len(ocr_by_page)
    res["skipped_pages"] = skipped_pages
    res["total_lines"] = total_lines
    res["pages"] = page_texts
    res["full_text"] = "\n\n".join(
        f"--- 第 {pt['page_number']} 頁 ---\n{pt['text']}" for pt in page_texts if pt.get("text")
    )
    return res
