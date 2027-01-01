"""Core commercial-safe PDF engine for FoldPDF.

Uses only permissive open-source libraries:
- pypdfium2 (PDFium, Apache-2.0 / BSD-3-Clause) for fast rendering
- pikepdf (QPDF, MPL-2.0 / Apache-2.0) for structural editing, AES-256 encryption, optimization
- pypdf (BSD-3-Clause) for overlays and page manipulation
- Pillow (MIT-CMU) for image conversion and resampling
- ReportLab (BSD-3-Clause) for Traditional Chinese vector watermarks and headers/footers
"""

from __future__ import annotations

import atexit
import gc
import io
import logging
import math
import os
import re
import tempfile
import threading
import weakref
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

# PDFium keeps shared state, so only one thread may be in it at a time. That includes closing its objects, which Python also
# does by itself when the last reference goes away: close bitmap and text page, then page, then document, before letting go.
_PDFIUM_LOCK = threading.RLock()

import pikepdf
import pypdf
import pypdfium2 as pdfium
from PIL import Image, ImageOps
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas

from .form_fields import FormKeeper, inherited
from .fonts import draw_font_runs, get_cjk_font_name, resolve_font_name
from .office_converter import OFFICE_EXTS, OfficeConversionError, convert_office_to_pdf, is_office_file

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
PDF_EXTS = {".pdf"}
SUPPORTED_MERGE_EXTS = PDF_EXTS | IMAGE_EXTS | OFFICE_EXTS


def _leave_pdfium(limit: float = 10) -> None:
    """The program ends, and pypdfium2 is about to close every document and PDFium itself

    A window can be closed while a page of it is still being drawn. Wait for that page and keep the lock, so that no
    thread is in PDFium from here on, nor gets into it.
    """
    if not _PDFIUM_LOCK.acquire(timeout=limit):
        logging.shutdown()
        os._exit(0)  # Everything is saved and closed by now. Leaving at once is better than a crash.


# What is registered last runs first. An object to look after makes weakref register its own part, which closes documents.
weakref.finalize(_leave_pdfium, int)
atexit.register(_leave_pdfium)


class PDFEngineError(RuntimeError):
    """Domain error with user-friendly Traditional Chinese message."""


class PasswordRequiredError(PDFEngineError):
    """Raised when opening an encrypted PDF without a valid password."""


class OperationCancelled(PDFEngineError):
    """Raised from a progress callback when the user stops a long operation. Nothing has been changed yet."""

    def __init__(self, message: str = "已中止，文件沒有變更。"):
        super().__init__(message)


def natural_sort_key(text: str) -> list[Any]:
    """Natural sort key so file2.pdf comes before file10.pdf."""
    parts = re.split(r"(\d+)", text.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def classify_file(path: str | Path) -> str:
    ext = Path(path).suffix.lower()
    if ext in PDF_EXTS:
        return "pdf"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in OFFICE_EXTS:
        return "office"
    return "unsupported"


def parse_page_ranges(spec: str, total_pages: int) -> list[int]:
    """Parse 1-based range strings like '1-3, 5, 8-10' into sorted unique 0-based indices.

    Order is preserved as specified by the user; duplicates are removed.
    """
    if total_pages <= 0:
        raise PDFEngineError("文件沒有任何頁面。")
    cleaned = (spec or "").strip()
    if not cleaned:
        raise PDFEngineError("請輸入要處理的頁碼範圍，例如：1-3, 5。")

    result: list[int] = []
    seen: set[int] = set()
    tokens = [t.strip() for t in re.split(r"[,，;\s]+", cleaned) if t.strip()]
    for token in tokens:
        if "-" in token:
            parts = token.split("-")
            if len(parts) != 2:
                raise PDFEngineError(f"頁碼格式錯誤：{token}")
            try:
                start = int(parts[0])
                end = int(parts[1])
            except ValueError as exc:
                raise PDFEngineError(f"頁碼格式錯誤：{token}") from exc
            if start < 1 or end < 1 or start > total_pages or end > total_pages:
                raise PDFEngineError(f"頁碼超出範圍（1–{total_pages}）：{token}")
            step = 1 if start <= end else -1
            for p in range(start, end + step, step):
                idx = p - 1
                if idx not in seen:
                    seen.add(idx)
                    result.append(idx)
        else:
            try:
                p = int(token)
            except ValueError as exc:
                raise PDFEngineError(f"頁碼格式錯誤：{token}") from exc
            if p < 1 or p > total_pages:
                raise PDFEngineError(f"頁碼超出範圍（1–{total_pages}）：{token}")
            idx = p - 1
            if idx not in seen:
                seen.add(idx)
                result.append(idx)
    if not result:
        raise PDFEngineError("未選取任何有效頁面。")
    return result


def _friendly_pdf_open_error(path: Path, exc: Exception) -> str:
    """Translate low-level pikepdf/qpdf parser errors into friendly Traditional Chinese without leaking temp paths."""
    if isinstance(exc, pikepdf.PasswordError):
        return "此 PDF 受密碼保護，請輸入正確密碼。"
    try:
        if path.is_file() and path.stat().st_size == 0:
            return "無法開啟此檔案：檔案內容為空（0 位元組）。"
    except OSError:
        pass
    msg = str(exc).lower()
    if any(
        kw in msg
        for kw in (
            "trailer",
            "not a pdf",
            "invalid",
            "header",
            "damaged",
            "eof",
            "xref",
            "dictionary",
            "syntax",
            "expected",
            "object",
            "stream",
        )
    ):
        return "無法開啟此檔案：檔案不是有效的 PDF 格式，或內容已嚴重損壞。"
    return "無法開啟此 PDF 檔案：檔案格式無效或無法讀取。"


def _open_pikepdf(path: str | Path, password: Optional[str] = None) -> pikepdf.Pdf:
    p = Path(path)
    try:
        pdf = pikepdf.open(str(p), password=password or "")
        if "/Size" not in pdf.trailer:
            # Recovered from a file whose end is missing. Without an entry to correct, saving would leave it out again.
            pdf.trailer["/Size"] = len(pdf.objects) + 1
        return pdf
    except pikepdf.PasswordError as exc:
        raise PasswordRequiredError("此 PDF 受密碼保護，請輸入正確密碼。") from exc
    except Exception as exc:
        raise PDFEngineError(_friendly_pdf_open_error(p, exc)) from exc


def is_writable_pdf(path: Path, password: Optional[str] = None) -> bool:
    """Whether the parts are there that saving and the tools build on."""
    try:
        with pikepdf.open(str(path), password=password or "") as pdf:
            return "/Size" in pdf.trailer and "/Root" in pdf.trailer and len(pdf.pages) > 0
    except pikepdf.PasswordError:
        return True  # Asked for elsewhere
    except Exception:
        return False


def ensure_pdfium_readable(path: str | Path, password: Optional[str] = None) -> bool:
    """Verify that path can be shown and written; if not, repair the working copy.

    PDFium also shows files whose end is missing, which no other tool could then save.

    Only call on temporary/working copies, NEVER on the user's original source file.
    Returns True if the working copy was replaced with a repaired copy.
    """
    p = Path(path)
    if not p.is_file():
        return False

    def _probe(target: Path, pw: Optional[str]) -> bool:
        with _PDFIUM_LOCK:
            try:
                with open(target, "rb") as fh:
                    doc = pdfium.PdfDocument(fh, password=pw or None)
                    try:
                        if len(doc) <= 0:
                            return False
                        pg = doc[0]
                        try:
                            w, h = pg.get_size()
                            return w > 0 and h > 0
                        finally:
                            pg.close()
                    finally:
                        doc.close()
            except pdfium.PdfiumError as exc:
                if "password" in str(exc).lower():
                    raise PasswordRequiredError("此 PDF 受密碼保護，請輸入正確密碼。") from exc
                return False

    shown = _probe(p, password)
    if shown and is_writable_pdf(p, password):
        return False

    repaired = p.with_name(f"{p.stem}.repaired{p.suffix}")
    try:
        try:
            with _open_pikepdf(p, password=password) as pdf:
                pdf.save(str(repaired))
        except PasswordRequiredError:
            raise
        except Exception:
            if not shown:
                raise
        if shown and not (repaired.is_file() and is_writable_pdf(repaired) and _probe(repaired, None)):
            with _PDFIUM_LOCK, open(p, "rb") as source:
                doc = pdfium.PdfDocument(source, password=password or None)
                try:
                    doc.save(str(repaired))
                finally:
                    doc.close()
        if not _probe(repaired, None):
            repaired.unlink(missing_ok=True)
            return False
        os.replace(repaired, p)
        return True
    except PasswordRequiredError:
        repaired.unlink(missing_ok=True)
        raise
    except Exception:
        repaired.unlink(missing_ok=True)
        return False


def _extract_bookmarks(pdf: pikepdf.Pdf) -> list[dict[str, Any]]:
    """Extract flattened PDF outline bookmarks with 1-based page numbers."""
    bookmarks: list[dict[str, Any]] = []
    page_objgen_to_num: dict[tuple[int, int], int] = {}
    for idx, page in enumerate(pdf.pages):
        try:
            page_objgen_to_num[page.obj.objgen] = idx + 1
        except Exception:
            continue

    def walk(items: Any, level: int = 0) -> None:
        for item in items:
            if len(bookmarks) >= 300:
                return
            title = str(getattr(item, "title", "") or "").strip()
            page_num: Optional[int] = None
            try:
                dest = getattr(item, "destination", None)
                if dest is not None and len(dest) > 0:
                    target = dest[0]
                    if hasattr(target, "objgen") and target.objgen in page_objgen_to_num:
                        page_num = page_objgen_to_num[target.objgen]
                    elif isinstance(target, int) and 0 <= target < len(pdf.pages):
                        page_num = target + 1
            except Exception:
                page_num = None
            if title and page_num is not None:
                bookmarks.append({"title": title, "page_number": page_num, "level": level})
            children = getattr(item, "children", None)
            if children:
                walk(children, level + 1)

    try:
        with pdf.open_outline() as outline:
            walk(outline.root, 0)
    except Exception:
        return []
    return bookmarks


def _write_bookmarks(pdf: pikepdf.Pdf, bookmarks: Sequence[dict[str, Any]]) -> None:
    """Replace a PDF's outline tree from flattened bookmark dicts ({title, page_number, level})."""
    total = len(pdf.pages)
    if total <= 0:
        return
    clean: list[tuple[str, int, int]] = []
    for bm in bookmarks:
        title = str(bm.get("title") or "").strip()
        if not title:
            continue
        try:
            page_num = int(bm.get("page_number", 1))
        except (TypeError, ValueError):
            page_num = 1
        page_idx = max(0, min(total - 1, page_num - 1))
        try:
            level = max(0, min(3, int(bm.get("level", 0))))
        except (TypeError, ValueError):
            level = 0
        clean.append((title[:200], page_idx, level))

    with pdf.open_outline() as outline:
        outline.root.clear()
        stack: list[tuple[int, pikepdf.OutlineItem]] = []
        for title, page_idx, level in clean:
            item = pikepdf.OutlineItem(title, page_idx)
            while stack and stack[-1][0] >= level:
                stack.pop()
            if stack:
                stack[-1][1].children.append(item)
            else:
                outline.root.append(item)
            stack.append((level, item))


def inspect_pdf(path: str | Path, password: Optional[str] = None) -> dict[str, Any]:
    """Inspect basic metadata, bookmarks, and per-page dimensions of a PDF file."""
    p = Path(path)
    if not p.is_file():
        raise PDFEngineError(f"找不到檔案：{p.name}")
    with _open_pikepdf(p, password=password) as pdf:
        pages_info = []
        for idx, page in enumerate(pdf.pages):
            mb = page.get("/CropBox") or page.mediabox
            width = float(mb[2]) - float(mb[0])
            height = float(mb[3]) - float(mb[1])
            rot = int(page.get("/Rotate", 0)) % 360
            if rot in (90, 270):
                disp_w, disp_h = height, width
            else:
                disp_w, disp_h = width, height
            pages_info.append(
                {
                    "index": idx,
                    "width": round(abs(disp_w), 2),
                    "height": round(abs(disp_h), 2),
                    "rotation": rot,
                }
            )
        return {
            "path": str(p),
            "name": p.name,
            "size_bytes": p.stat().st_size,
            "page_count": len(pdf.pages),
            "is_encrypted": bool(pdf.is_encrypted),
            "pages": pages_info,
            "bookmarks": _extract_bookmarks(pdf),
        }


def render_page_png(
    path: str | Path,
    page_index: int,
    scale: float = 1.5,
    extra_rotation: int = 0,
    password: Optional[str] = None,
    forms: bool = False,
) -> bytes:
    """Render a PDF page to PNG bytes using PDFium via streaming file handle (low-memory & Unicode-path-safe)."""
    pil_img = render_page_image(path, page_index, scale=max(0.2, min(float(scale), 4.0)), extra_rotation=extra_rotation, password=password, forms=forms)
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def render_page_image(
    path: str | Path,
    page_index: int,
    *,
    scale: float = 1.5,
    extra_rotation: int = 0,
    password: Optional[str] = None,
    forms: bool = False,
) -> Image.Image:
    p = Path(path)
    if not p.is_file():
        raise PDFEngineError(f"找不到要渲染的 PDF 檔案：{p.name}")

    def _render_from_handle(fh: Any, pw: Optional[str]) -> Image.Image:
        with _PDFIUM_LOCK:
            doc = None
            try:
                doc = pdfium.PdfDocument(fh, password=pw or None)
            except pdfium.PdfiumError as exc:
                if "password" in str(exc).lower():
                    raise PasswordRequiredError("此 PDF 受密碼保護，請輸入正確密碼。") from exc
                raise

            try:
                if page_index < 0 or page_index >= len(doc):
                    raise PDFEngineError(f"頁碼索引超出範圍：{page_index}")
                if forms:  # What is filled in belongs to the fields, not to the page. This has to come before the page.
                    try:
                        doc.init_forms()
                    except pdfium.PdfiumError:
                        pass
                page = doc[page_index]
                try:
                    bitmap = page.render(scale=scale, rotation=int(extra_rotation) % 360)
                    try:
                        return bitmap.to_pil().copy()
                    finally:
                        bitmap.close()
                finally:
                    page.close()
            finally:
                if doc is not None:
                    doc.close()

    try:
        with open(p, "rb") as fh:
            pil_img = _render_from_handle(fh, password)
    except (PasswordRequiredError, PDFEngineError):
        raise
    except pdfium.PdfiumError as exc:
        # Fallback for partially damaged PDFs: repair transiently via pikepdf without modifying source.
        try:
            with tempfile.TemporaryFile() as tmp:
                with _open_pikepdf(p, password=password) as repaired:
                    repaired.save(tmp)
                tmp.seek(0)
                pil_img = _render_from_handle(tmp, None)
        except (PasswordRequiredError, PDFEngineError):
            raise
        except Exception as repair_exc:
            raise PDFEngineError("無法顯示此 PDF 頁面：檔案內容損壞或格式不受支援。") from repair_exc
    return pil_img


def render_page_fitted(path: Path, index: int, width: int) -> bytes:
    """One page as PNG, about as wide as asked for, whatever its size on paper."""
    size = _page_size(path, index)
    return render_page_png(path, index, scale=width / max(1.0, size[0]))


def _page_size(path: Path, index: int) -> tuple[float, float]:
    try:
        with _PDFIUM_LOCK, open(path, "rb") as fh, pdfium.PdfDocument(fh) as doc:
            if not 0 <= index < len(doc):
                raise PDFEngineError("預覽頁碼超出範圍。")
            return doc.get_page_size(index)
    except pdfium.PdfiumError:
        return 595.0, 842.0  # Damaged. Drawing the page repairs it first.


def image_preview_png(path: Path, width: int) -> bytes:
    with Image.open(path) as image:
        image.draft("RGB", (width * 2, width * 3))  # A photo need not be decoded at full size
        picture = ImageOps.exif_transpose(image)
        if picture.mode not in ("RGB", "RGBA", "L"):
            picture = picture.convert("RGB")
        picture.thumbnail((width, width * 3))
        buf = io.BytesIO()
        picture.save(buf, format="PNG")
        return buf.getvalue()


def render_batch_preview(source, index: int, *, thumbnail: bool = False) -> tuple[bytes, float, float]:
    """Render one visible page without loading the entire document into Python."""
    def _render_once(src_obj) -> tuple[Image.Image, float, float]:
        with _PDFIUM_LOCK:
            with pdfium.PdfDocument(src_obj) as doc:
                if not 0 <= index < len(doc):
                    raise PDFEngineError("預覽頁碼超出範圍。")
                page = doc[index]
                try:
                    w, h = page.get_size()
                    if min(w, h) <= 0 or not math.isfinite(w + h):
                        raise PDFEngineError("無效的頁面尺寸。")
                    scale = min(4.0, (112 if thumbnail else 2200) / max(w, h))
                    bitmap = page.render(scale=scale)
                    try:
                        return bitmap.to_pil().copy(), w, h
                    finally:
                        bitmap.close()
                finally:
                    page.close()

    try:
        if isinstance(source, (str, Path)):
            with open(source, "rb") as fh:
                image, w, h = _render_once(fh)
        else:
            image, w, h = _render_once(source)
    except PDFEngineError:
        raise
    except pdfium.PdfiumError as exc:
        if isinstance(source, (str, Path)):
            try:
                with tempfile.TemporaryFile() as tmp:
                    with _open_pikepdf(source) as repaired:
                        repaired.save(tmp)
                    tmp.seek(0)
                    image, w, h = _render_once(tmp)
            except Exception:
                raise PDFEngineError("無法預覽這份 PDF，請確認檔案完整且未加密。") from exc
        else:
            raise PDFEngineError("無法預覽這份 PDF，請確認檔案完整且未加密。") from exc
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue(), w, h


def render_blank_page_png(width_pt: float = 595.28, height_pt: float = 841.89, scale: float = 1.0) -> bytes:
    """Render a crisp blank white page preview PNG."""
    w = max(24, int(round(width_pt * scale)))
    h = max(24, int(round(height_pt * scale)))
    img = Image.new("RGB", (w, h), (255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def image_to_pdf_bytes(image_path: str | Path, page_mode: str = "a4", *, quality: int = 75) -> bytes:
    """Convert an image (including multi-frame TIFF) to PDF bytes. quality applies to page_mode "fit"."""
    p = Path(image_path)
    if not p.is_file():
        raise PDFEngineError(f"找不到圖片檔案：{p.name}")

    frames: list[Image.Image] = []
    try:
        with Image.open(p) as img:
            n_frames = getattr(img, "n_frames", 1)
            for i in range(n_frames):
                img.seek(i)
                frame = ImageOps.exif_transpose(img.copy())
                if frame.mode in ("RGBA", "LA") or (frame.mode == "P" and "transparency" in frame.info):
                    bg = Image.new("RGB", frame.size, (255, 255, 255))
                    rgba = frame.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[3])
                    frame = bg
                elif frame.mode != "RGB":
                    frame = frame.convert("RGB")
                frames.append(frame)
    except Exception as exc:
        raise PDFEngineError(f"無法讀取圖片「{p.name}」：格式不支援或檔案已損壞。") from exc

    if not frames:
        raise PDFEngineError(f"圖片 {p.name} 沒有有效畫面。")

    try:
        if page_mode == "fit":
            buf = io.BytesIO()
            frames[0].save(buf, format="PDF", resolution=150.0, quality=quality, save_all=True, append_images=frames[1:])
            return buf.getvalue()

        # Standard A4 page mode with generous margins and automatic portrait/landscape match
        buf = io.BytesIO()
        c = rl_canvas.Canvas(buf)
        margin = 24.0
        for frame in frames:
            iw, ih = frame.size
            page_w, page_h = (A4[1], A4[0]) if iw > ih else (A4[0], A4[1])
            c.setPageSize((page_w, page_h))
            avail_w = page_w - 2 * margin
            avail_h = page_h - 2 * margin
            ratio = min(avail_w / iw, avail_h / ih)
            draw_w = iw * ratio
            draw_h = ih * ratio
            x = (page_w - draw_w) / 2.0
            y = (page_h - draw_h) / 2.0
            img_buf = io.BytesIO()
            frame.save(img_buf, format="JPEG", quality=92)
            img_buf.seek(0)
            c.drawImage(ImageReader(img_buf), x, y, width=draw_w, height=draw_h)
            c.showPage()
        c.save()
        return buf.getvalue()
    finally:
        for frame in frames:
            try:
                frame.close()
            except Exception:
                pass


def create_blank_pdf_bytes(width_pt: float = 595.28, height_pt: float = 841.89) -> bytes:
    """Create a single-page blank PDF in memory."""
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(width_pt, height_pt))
    c.showPage()
    c.save()
    return buf.getvalue()


@dataclass
class MergeItemResult:
    path: str
    name: str
    kind: str
    pages_added: int
    status: str
    error: str = ""


def merge_files(
    file_paths: Sequence[str | Path],
    output_path: str | Path,
    *,
    add_bookmarks: bool = True,
    bookmark_titles: Optional[Sequence[str]] = None,
    image_page_mode: str = "a4",
    passwords: Optional[dict[str, str]] = None,
    skip_errors: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> dict[str, Any]:
    """Merge PDFs, images, and Office documents into a single PDF with bounded memory."""
    if not file_paths:
        raise PDFEngineError("請至少選擇一個要合併的檔案。")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pw_map = passwords or {}

    results: list[MergeItemResult] = []
    bookmarks: list[dict[str, Any]] = []
    out_pdf = pikepdf.Pdf.new()
    form = FormKeeper(out_pdf)
    total = len(file_paths)

    with tempfile.TemporaryDirectory(prefix="foldpdf_merge_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        try:
            for idx, raw_path in enumerate(file_paths, start=1):
                src = Path(raw_path)
                kind = classify_file(src)
                custom_title = (
                    bookmark_titles[idx - 1]
                    if bookmark_titles and (idx - 1) < len(bookmark_titles) and bookmark_titles[idx - 1]
                    else src.stem
                )
                if progress_cb:
                    progress_cb(idx, total, custom_title)

                if not src.is_file():
                    err = f"找不到檔案：{src.name}"
                    if skip_errors:
                        results.append(MergeItemResult(str(src), src.name, kind, 0, "error", err))
                        continue
                    raise PDFEngineError(err)

                if kind == "unsupported":
                    err = f"不支援合併的格式：{src.suffix or '(無副檔名)'}"
                    if skip_errors:
                        results.append(MergeItemResult(str(src), src.name, kind, 0, "error", err))
                        continue
                    raise PDFEngineError(err)

                try:
                    start_page = len(out_pdf.pages)
                    src_bookmarks: list[dict[str, Any]] = []
                    if kind == "pdf":
                        pw = pw_map.get(str(src), "")
                        with _open_pikepdf(src, password=pw) as src_pdf:
                            if add_bookmarks:
                                src_bookmarks = _extract_bookmarks(src_pdf)
                            added = len(src_pdf.pages)
                            out_pdf.pages.extend(src_pdf.pages)
                            form.added(src_pdf, added, idx)
                    elif kind == "image":
                        pdf_bytes = image_to_pdf_bytes(src, page_mode=image_page_mode)
                        with pikepdf.open(io.BytesIO(pdf_bytes)) as src_pdf:
                            added = len(src_pdf.pages)
                            out_pdf.pages.extend(src_pdf.pages)
                            form.added(None, added, idx)
                        del pdf_bytes
                    elif kind == "office":
                        converted = tmp_root / f"office_{idx:04d}.pdf"
                        try:
                            convert_office_to_pdf(src, converted)
                            with _open_pikepdf(converted) as src_pdf:
                                added = len(src_pdf.pages)
                                out_pdf.pages.extend(src_pdf.pages)
                                form.added(src_pdf, added, idx)
                        finally:
                            converted.unlink(missing_ok=True)
                    else:
                        added = 0

                    if added > 0 and add_bookmarks:
                        bookmarks.append({"title": custom_title, "page_number": start_page + 1, "level": 0})
                        for sub in src_bookmarks:
                            sub_page = max(1, min(added, int(sub.get("page_number", 1))))
                            bookmarks.append(
                                {
                                    "title": str(sub.get("title") or "").strip(),
                                    "page_number": start_page + sub_page,
                                    "level": min(3, int(sub.get("level", 0)) + 1),
                                }
                            )
                    results.append(MergeItemResult(str(src), src.name, kind, added, "ok"))
                except (PDFEngineError, OfficeConversionError) as exc:
                    if skip_errors:
                        results.append(MergeItemResult(str(src), src.name, kind, 0, "error", str(exc)))
                        continue
                    raise PDFEngineError(f"處理 {src.name} 時發生錯誤：{exc}") from exc

            if len(out_pdf.pages) == 0:
                raise PDFEngineError("合併結果沒有任何有效頁面。")

            form.finish()
            if add_bookmarks and bookmarks:
                _write_bookmarks(out_pdf, bookmarks)

            out_pdf.save(str(out_path))
        finally:
            out_pdf.close()
            gc.collect()

    return {
        "output_path": str(out_path),
        "total_pages": sum(r.pages_added for r in results),
        "output_size_bytes": out_path.stat().st_size,
        "items": [r.__dict__ for r in results],
    }


def assemble_document(
    source_paths: dict[str, str | Path],
    page_plan: Sequence[dict[str, Any]],
    output_path: str | Path,
    source_passwords: Optional[dict[str, str]] = None,
    bookmarks: Optional[Sequence[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Assemble a new PDF from a virtual page plan (reorder, rotate, delete, insert blank/other PDFs)."""
    if not page_plan:
        raise PDFEngineError("無法儲存空白文件，請至少保留一頁。")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pw_map = source_passwords or {}

    # Fast path: unmodified single-source document preserves /AcroForm, outlines, and metadata 100% intact
    if page_plan and all(not e.get("is_blank") and int(e.get("rotation", 0)) % 360 == 0 for e in page_plan):
        first_sid = str(page_plan[0]["source_id"])
        if all(str(e["source_id"]) == first_sid for e in page_plan):
            src_path = source_paths.get(first_sid)
            if src_path:
                with _open_pikepdf(src_path, password=pw_map.get(first_sid, "")) as src_pdf:
                    if [int(e["page_index"]) for e in page_plan] == list(range(len(src_pdf.pages))):
                        if bookmarks is not None:
                            _write_bookmarks(src_pdf, bookmarks)
                        src_pdf.save(str(out_path))
                        return {
                            "output_path": str(out_path),
                            "page_count": len(page_plan),
                            "size_bytes": out_path.stat().st_size,
                        }

    opened_sources: dict[str, pikepdf.Pdf] = {}
    extra_pdfs: list[pikepdf.Pdf] = []
    out_pdf = pikepdf.Pdf.new()
    form = FormKeeper(out_pdf, signatures=True, first=list(source_paths))

    try:
        for entry in page_plan:
            if entry.get("is_blank"):
                w = float(entry.get("width", 595.28))
                h = float(entry.get("height", 841.89))
                blank_pdf = pikepdf.open(io.BytesIO(create_blank_pdf_bytes(w, h)))
                extra_pdfs.append(blank_pdf)
                out_pdf.pages.append(blank_pdf.pages[0])
                form.added(None)
                continue

            src_id = str(entry["source_id"])
            if src_id not in opened_sources:
                src_path = source_paths.get(src_id)
                if not src_path:
                    raise PDFEngineError(f"找不到來源文件：{src_id}")
                opened_sources[src_id] = _open_pikepdf(src_path, password=pw_map.get(src_id, ""))

            src_pdf = opened_sources[src_id]
            p_idx = int(entry["page_index"])
            if p_idx < 0 or p_idx >= len(src_pdf.pages):
                raise PDFEngineError(f"頁面索引超出範圍：{p_idx}")

            # Append page and apply incremental rotation relative to source page
            out_pdf.pages.append(src_pdf.pages[p_idx])
            form.added(src_pdf, origin=src_id, first=p_idx)
            new_page = out_pdf.pages[-1]
            delta_rot = int(entry.get("rotation", 0)) % 360
            if delta_rot:
                existing_rot = int(new_page.get("/Rotate", 0)) % 360
                new_page.Rotate = (existing_rot + delta_rot) % 360

        form.finish()
        if bookmarks is not None:
            _write_bookmarks(out_pdf, bookmarks)

        out_pdf.save(str(out_path))
    finally:
        for obj in opened_sources.values():
            try:
                obj.close()
            except Exception:
                pass
        for obj in extra_pdfs:
            try:
                obj.close()
            except Exception:
                pass
        out_pdf.close()

    return {
        "output_path": str(out_path),
        "page_count": len(page_plan),
        "size_bytes": out_path.stat().st_size,
    }


def split_pdf_extract(
    input_path: str | Path,
    page_indices: Sequence[int],
    output_path: str | Path,
    password: Optional[str] = None,
    bookmarks: Optional[Sequence[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Extract specified 0-based page indices into a new PDF."""
    if not page_indices:
        raise PDFEngineError("請選擇至少一頁進行抽取。")
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with _open_pikepdf(input_path, password=password) as src:
        total = len(src.pages)
        out_pdf = pikepdf.Pdf.new()
        try:
            for idx in page_indices:
                if idx < 0 or idx >= total:
                    raise PDFEngineError(f"頁碼超出範圍（1–{total}）：{idx + 1}")
                out_pdf.pages.append(src.pages[idx])
            form = FormKeeper(out_pdf)
            form.added(src, len(page_indices), "source")
            form.finish()
            if bookmarks:
                _write_bookmarks(out_pdf, bookmarks)
            out_pdf.save(str(out_path))
        finally:
            out_pdf.close()
    return {
        "output_path": str(out_path),
        "page_count": len(page_indices),
        "size_bytes": out_path.stat().st_size,
    }


def _build_watermark_overlay(
    width: float,
    height: float,
    *,
    text: str = "",
    image_path: Optional[str | Path] = None,
    font_size: float = 36.0,
    opacity: float = 0.22,
    angle: float = 35.0,
    color: str = "#64748b",
    tiled: bool = False,
    image_scale: float = 0.35,
    image_angle: Optional[float] = None,
    image_opacity: Optional[float] = None,
    image_pos_x: Optional[float] = None,
    image_pos_y: Optional[float] = None,
    font_id: Optional[str] = None,
    pos_x: float = 0.5,
    pos_y: float = 0.5,
) -> bytes:
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(width, height))
    opacity = max(0.03, min(float(opacity), 1.0))
    px_norm = max(0.05, min(float(pos_x), 0.95))
    py_norm = max(0.05, min(float(pos_y), 0.95))
    anchor_x = width * px_norm
    anchor_y = height * (1.0 - py_norm)

    wm_text = (text or "").strip()
    if not wm_text and not image_path:
        raise PDFEngineError("請輸入浮水印文字或選擇浮水印圖片。")

    # Draw the logo first and the text above it in one undoable overlay.
    if image_path:
        alpha = opacity if image_opacity is None else max(0.03, min(float(image_opacity), 1.0))
        ix = anchor_x if image_pos_x is None else width * max(0.05, min(float(image_pos_x), 0.95))
        iy = anchor_y if image_pos_y is None else height * (1 - max(0.05, min(float(image_pos_y), 0.95)))
        img_p = Path(image_path)
        if not img_p.is_file():
            raise PDFEngineError(f"找不到浮水印圖片：{img_p}")
        with Image.open(img_p) as im:
            im_rgba = im.convert("RGBA")
            r, g, b, a = im_rgba.split()
            a = a.point(lambda px: int(px * alpha))
            im_rgba.putalpha(a)
            iw, ih = im_rgba.size
            png_buf = io.BytesIO()
            im_rgba.save(png_buf, format="PNG")
            png_buf.seek(0)
            reader = ImageReader(png_buf)

        target_w = min(width, height) * max(0.08, min(float(image_scale), 0.9))
        target_h = target_w * (ih / iw)
        positions = (
            [(x, y) for x in (width * 0.25, width * 0.75) for y in (height * 0.25, height * 0.75)]
            if tiled
            else [(ix, iy)]
        )
        for cx, cy in positions:
            c.saveState()
            c.translate(cx, cy)
            c.rotate(float(angle if image_angle is None else image_angle))
            c.drawImage(reader, -target_w / 2.0, -target_h / 2.0, width=target_w, height=target_h, mask="auto")
            c.restoreState()
    if wm_text:
        font_name = resolve_font_name(font_id)
        c.setFont(font_name, float(font_size))
        try:
            c.setFillColor(HexColor(color))
        except Exception:
            c.setFillColor(HexColor("#64748b"))
        c.setFillAlpha(opacity)

        if tiled:
            step_x = max(160.0, float(font_size) * max(4.0, len(wm_text) * 0.95))
            step_y = max(130.0, float(font_size) * 4.2)
            cols = max(2, int(math.ceil(width / step_x)) + 1)
            rows = max(2, int(math.ceil(height / step_y)) + 1)
            for row in range(rows):
                for col in range(cols):
                    cx = (col + (0.5 if row % 2 else 0.0)) * step_x
                    cy = row * step_y + step_y * 0.4
                    c.saveState()
                    c.translate(cx, cy)
                    c.rotate(float(angle))
                    draw_font_runs(c, wm_text, 0, -float(font_size) * 0.34, font_name, float(font_size), "center")
                    c.restoreState()
        else:
            c.saveState()
            c.translate(anchor_x, anchor_y)
            c.rotate(float(angle))
            draw_font_runs(c, wm_text, 0, -float(font_size) * 0.34, font_name, float(font_size), "center")
            c.restoreState()

    c.showPage()
    c.save()
    return buf.getvalue()


def _merge_overlay_onto_pdf(
    input_path: str | Path,
    output_path: str | Path,
    overlay_builder: Callable[[int, int, float, float], Optional[bytes]],
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Apply per-page vector overlay PDFs cleanly onto a source PDF.

    The overlay is made for the page as it is shown, and turned with it. The page keeps its
    /Rotate, since links, form fields and notes on it would otherwise stay where they were.
    """
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Normalize via pikepdf first so encrypted/quirky PDFs are always readable by pypdf
    norm_buf = io.BytesIO()
    with _open_pikepdf(input_path, password=password) as src:
        src.save(norm_buf)
    norm_buf.seek(0)

    writer = pypdf.PdfWriter(clone_from=norm_buf)
    total = len(writer.pages)

    for idx, page in enumerate(writer.pages):
        rot = int(page.get("/Rotate", 0) or 0) % 360
        box = page.cropbox if page.cropbox is not None else page.mediabox
        x0 = float(box.left)
        y0 = float(box.bottom)
        vis_w = max(1.0, float(box.right) - x0)
        vis_h = max(1.0, float(box.top) - y0)

        overlay_bytes = overlay_builder(idx, total, *((vis_h, vis_w) if rot % 180 else (vis_w, vis_h)))
        if overlay_bytes:
            ov_reader = pypdf.PdfReader(io.BytesIO(overlay_bytes))
            ov_page = ov_reader.pages[0]
            if rot:
                turned = {90: (0, 1, -1, 0, vis_w, 0), 180: (-1, 0, 0, -1, vis_w, vis_h), 270: (0, -1, 1, 0, 0, vis_h)}.get(rot, (1, 0, 0, 1, 0, 0))
                page.merge_transformed_page(ov_page, pypdf.Transformation(turned).translate(x0, y0))
            elif abs(x0) > 0.01 or abs(y0) > 0.01:
                page.merge_transformed_page(ov_page, pypdf.Transformation().translate(x0, y0))
            else:
                page.merge_page(ov_page)

    with open(out_path, "wb") as f:
        writer.write(f)
    size = out_path.stat().st_size
    if size > 8_000_000:
        # The parts of the document point at each other, so they would stay until Python looks for such rings by itself.
        del writer, norm_buf
        gc.collect()

    return {
        "output_path": str(out_path),
        "page_count": total,
        "size_bytes": size,
    }


def apply_watermark(
    input_path: str | Path,
    output_path: str | Path,
    *,
    text: str = "",
    image_path: Optional[str | Path] = None,
    font_size: float = 36.0,
    opacity: float = 0.22,
    angle: float = 35.0,
    color: str = "#64748b",
    tiled: bool = False,
    image_scale: float = 0.35,
    image_angle: Optional[float] = None,
    image_opacity: Optional[float] = None,
    image_pos_x: Optional[float] = None,
    image_pos_y: Optional[float] = None,
    font_id: Optional[str] = None,
    pos_x: float = 0.5,
    pos_y: float = 0.5,
    page_indices: Optional[Sequence[int]] = None,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Stamp text and/or an image onto specified (or all) pages."""
    target_set = set(page_indices) if page_indices is not None else None

    def builder(idx: int, total: int, w: float, h: float) -> Optional[bytes]:
        if target_set is not None and idx not in target_set:
            return None
        return _build_watermark_overlay(
            w,
            h,
            text=text,
            image_path=image_path,
            font_size=font_size,
            opacity=opacity,
            angle=angle,
            color=color,
            tiled=tiled,
            image_scale=image_scale,
            image_angle=image_angle,
            image_opacity=image_opacity,
            image_pos_x=image_pos_x,
            image_pos_y=image_pos_y,
            font_id=font_id,
            pos_x=pos_x,
            pos_y=pos_y,
        )

    return _merge_overlay_onto_pdf(input_path, output_path, builder, password=password)


def apply_header_footer(
    input_path: str | Path,
    output_path: str | Path,
    *,
    header_left: str = "",
    header_center: str = "",
    header_right: str = "",
    footer_left: str = "",
    footer_center: str = "",
    footer_right: str = "",
    start_number: int = 1,
    font_size: float = 10.0,
    margin_pt: float = 28.0,
    color: str = "#334155",
    font_id: Optional[str] = None,
    page_indices: Optional[Sequence[int]] = None,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Add page numbers and/or custom headers & footers with Traditional Chinese support."""
    fields = (header_left, header_center, header_right, footer_left, footer_center, footer_right)
    if not any((f or "").strip() for f in fields):
        raise PDFEngineError("請至少填寫一項頁首、頁尾或頁碼內容。")

    target_set = set(page_indices) if page_indices is not None else None
    font_name = resolve_font_name(font_id)
    fsize = max(6.0, min(float(font_size), 48.0))

    def fmt(tpl: str, n: int, total: int) -> str:
        return (tpl or "").replace("{n}", str(n)).replace("{total}", str(total))

    def builder(idx: int, total: int, w: float, h: float) -> Optional[bytes]:
        if target_set is not None and idx not in target_set:
            return None
        page_num = start_number + idx
        buf = io.BytesIO()
        c = rl_canvas.Canvas(buf, pagesize=(w, h))
        c.setFont(font_name, fsize)
        try:
            c.setFillColor(HexColor(color))
        except Exception:
            c.setFillColor(HexColor("#334155"))

        margin = max(8.0, min(float(margin_pt), min(w, h) * 0.35))
        top_y = h - margin - fsize * 0.72
        bot_y = margin
        left_x = margin
        center_x = w / 2.0
        right_x = w - margin

        hl = fmt(header_left, page_num, total)
        hc = fmt(header_center, page_num, total)
        hr = fmt(header_right, page_num, total)
        fl = fmt(footer_left, page_num, total)
        fc = fmt(footer_center, page_num, total)
        fr = fmt(footer_right, page_num, total)

        if hl:
            draw_font_runs(c, hl, left_x, top_y, font_name, fsize, "left")
        if hc:
            draw_font_runs(c, hc, center_x, top_y, font_name, fsize, "center")
        if hr:
            draw_font_runs(c, hr, right_x, top_y, font_name, fsize, "right")
        if fl:
            draw_font_runs(c, fl, left_x, bot_y, font_name, fsize, "left")
        if fc:
            draw_font_runs(c, fc, center_x, bot_y, font_name, fsize, "center")
        if fr:
            draw_font_runs(c, fr, right_x, bot_y, font_name, fsize, "right")

        c.showPage()
        c.save()
        return buf.getvalue()

    return _merge_overlay_onto_pdf(input_path, output_path, builder, password=password)


COMPRESS_PRESETS: dict[str, dict[str, Any]] = {
    "lossless": {
        "image_dpi": None,
        "jpeg_quality": 92,
        "grayscale": False,
        "remove_metadata": False,
        "remove_unreferenced": True,
        "recompress_streams": True,
        "rasterize_pages": False,
    },
    "low": {
        "image_dpi": None,
        "jpeg_quality": 92,
        "grayscale": False,
        "remove_metadata": False,
        "remove_unreferenced": True,
        "recompress_streams": True,
        "rasterize_pages": False,
    },
    "balanced": {
        "image_dpi": 150,
        "jpeg_quality": 76,
        "grayscale": False,
        "remove_metadata": False,
        "remove_unreferenced": True,
        "recompress_streams": True,
        "rasterize_pages": False,
    },
    "medium": {
        "image_dpi": 150,
        "jpeg_quality": 76,
        "grayscale": False,
        "remove_metadata": False,
        "remove_unreferenced": True,
        "recompress_streams": True,
        "rasterize_pages": False,
    },
    "email": {
        "image_dpi": 120,
        "jpeg_quality": 62,
        "grayscale": False,
        "remove_metadata": True,
        "remove_unreferenced": True,
        "recompress_streams": True,
        "rasterize_pages": False,
    },
    "high": {
        "image_dpi": 100,
        "jpeg_quality": 58,
        "grayscale": False,
        "remove_metadata": True,
        "remove_unreferenced": True,
        "recompress_streams": True,
        "rasterize_pages": False,
    },
    "extreme": {
        "image_dpi": 100,
        "jpeg_quality": 50,
        "grayscale": True,
        "remove_metadata": True,
        "remove_unreferenced": True,
        "recompress_streams": True,
        "rasterize_pages": True,
    },
    "custom": {
        "image_dpi": 150,
        "jpeg_quality": 75,
        "grayscale": False,
        "remove_metadata": False,
        "remove_unreferenced": True,
        "recompress_streams": True,
        "rasterize_pages": False,
    },
}


def _dpi_to_max_dim(image_dpi: Optional[int]) -> Optional[int]:
    """Map target DPI (relative to an A4 long edge ~11.7 in) to a max pixel dimension."""
    if image_dpi is None or int(image_dpi) <= 0:
        return None
    dpi = max(60, min(int(image_dpi), 600))
    return max(500, int(round(dpi * 10.6)))


def _recompress_smask(smask_obj: Any, target_size: tuple[int, int]) -> bool:
    """Resize and Flate-compress an image's /SMask stream to match a downsampled parent image."""
    import zlib

    try:
        smask_pil = pikepdf.PdfImage(smask_obj).as_pil_image().convert("L")
        if smask_pil.size != target_size:
            smask_pil = smask_pil.resize(target_size, Image.Resampling.LANCZOS)
        flate_bytes = zlib.compress(smask_pil.tobytes(), level=9)
        smask_obj.write(flate_bytes, filter=pikepdf.Name("/FlateDecode"))
        smask_obj["/Width"] = smask_pil.width
        smask_obj["/Height"] = smask_pil.height
        smask_obj["/BitsPerComponent"] = 8
        smask_obj["/ColorSpace"] = pikepdf.Name("/DeviceGray")
        if "/DecodeParms" in smask_obj:
            del smask_obj["/DecodeParms"]
        return True
    except Exception:
        return False


def _recompress_xobject_dict(
    xobjects: Any,
    *,
    max_dim: Optional[int],
    jpeg_quality: int,
    grayscale: bool,
    seen_objgens: set[tuple[int, int]],
    depth: int = 0,
) -> int:
    import zlib

    if depth > 6:
        return 0
    recompressed = 0
    for key in list(xobjects.keys()):
        try:
            obj = xobjects[key]
        except Exception:
            continue
        if not isinstance(obj, pikepdf.Stream):
            continue
        subtype = obj.get("/Subtype")
        if subtype == "/Form":
            sub_res = obj.get("/Resources")
            if sub_res and "/XObject" in sub_res:
                recompressed += _recompress_xobject_dict(
                    sub_res["/XObject"],
                    max_dim=max_dim,
                    jpeg_quality=jpeg_quality,
                    grayscale=grayscale,
                    seen_objgens=seen_objgens,
                    depth=depth + 1,
                )
            continue
        if subtype != "/Image":
            continue
        if "/Mask" in obj:
            continue  # Keep stencil/chroma-key masks intact
        if obj.get("/ImageMask", False) or int(obj.get("/BitsPerComponent", 8)) == 1 or "/FoldMono" in obj:
            continue  # Black-and-white pictures are small already, and JPEG would only blur their edges.
        objgen = obj.objgen
        if objgen != (0, 0):
            if objgen in seen_objgens:
                continue
            seen_objgens.add(objgen)

        # Inspect optional /SMask (alpha channel common in Office/Chrome PNG exports)
        has_smask = "/SMask" in obj
        smask_opaque = False
        if has_smask:
            try:
                sm_img = pikepdf.PdfImage(obj["/SMask"]).as_pil_image().convert("L")
                min_a, _ = sm_img.getextrema()
                smask_opaque = min_a >= 254
            except Exception:
                continue  # Unknown/unsupported SMask structure; skip safely

        try:
            pdf_img = pikepdf.PdfImage(obj)
            pil_img = pdf_img.as_pil_image()
        except Exception:
            continue

        orig_w, orig_h = pil_img.size
        if orig_w < 48 and orig_h < 48:
            continue

        if grayscale:
            new_img = pil_img.convert("L")
        elif pil_img.mode not in ("RGB", "L"):
            new_img = pil_img.convert("RGB")
        else:
            new_img = pil_img

        longest = max(orig_w, orig_h)
        resized = False
        if max_dim is not None and longest > max_dim:
            ratio = max_dim / float(longest)
            new_size = (max(1, int(orig_w * ratio)), max(1, int(orig_h * ratio)))
            new_img = new_img.resize(new_size, Image.Resampling.LANCZOS)
            resized = True

        out_buf = io.BytesIO()
        new_img.save(out_buf, format="JPEG", quality=jpeg_quality, optimize=True)
        jpeg_bytes = out_buf.getvalue()

        # Also compare FlateDecode when grayscale or when JPEG doesn't beat flat graphics/line-art
        best_bytes = jpeg_bytes
        best_filter = pikepdf.Name("/DCTDecode")
        try:
            old_raw_len = len(obj.read_raw_bytes())
        except Exception:
            old_raw_len = len(jpeg_bytes) + 1

        if grayscale or len(jpeg_bytes) >= old_raw_len:
            flate_bytes = zlib.compress(new_img.tobytes(), level=9)
            if len(flate_bytes) < len(best_bytes):
                best_bytes = flate_bytes
                best_filter = pikepdf.Name("/FlateDecode")

        # Replace when smaller, resized/downsampled, opaque SMask droppable, or grayscale requested
        should_replace = (
            len(best_bytes) < old_raw_len
            or (grayscale and pil_img.mode != "L")
            or (has_smask and smask_opaque)
            or (resized and jpeg_quality <= 75)
        )
        if should_replace:
            if has_smask:
                if smask_opaque:
                    del obj["/SMask"]
                elif resized:
                    if not _recompress_smask(obj["/SMask"], (new_img.width, new_img.height)):
                        continue
            obj.write(best_bytes, filter=best_filter)
            obj["/Width"] = new_img.width
            obj["/Height"] = new_img.height
            obj["/BitsPerComponent"] = 8
            obj["/ColorSpace"] = pikepdf.Name("/DeviceGray" if new_img.mode == "L" else "/DeviceRGB")
            if "/DecodeParms" in obj:
                del obj["/DecodeParms"]
            recompressed += 1
    return recompressed


def _recompress_pdf_images(
    pdf: pikepdf.Pdf,
    max_dim: Optional[int],
    jpeg_quality: int,
    *,
    grayscale: bool = False,
    progress: Optional[Callable[[float, int], None]] = None,
) -> int:
    """Downsample and recompress raster images embedded inside a PDF (including Form XObjects & SMask PNGs)."""
    recompressed = 0
    seen_objgens: set[tuple[int, int]] = set()
    total = len(pdf.pages)
    for index, page in enumerate(pdf.pages):
        if progress:
            progress(index / total, total)
        resources = page.get("/Resources")
        if not resources or "/XObject" not in resources:
            continue
        recompressed += _recompress_xobject_dict(
            resources["/XObject"],
            max_dim=max_dim,
            jpeg_quality=jpeg_quality,
            grayscale=grayscale,
            seen_objgens=seen_objgens,
        )
    return recompressed


def _is_numeric_operand(val: Any) -> bool:
    if isinstance(val, (int, float)):
        return True
    try:
        float(val)
        return not isinstance(val, (str, bytes, pikepdf.Name, pikepdf.String))
    except Exception:
        return False


def _convert_stream_colors_to_grayscale(pdf: pikepdf.Pdf, target_obj: Any) -> bool:
    """Rewrite RGB/CMYK vector color operators (rg/RG/k/K/sc/SC/scn/SCN) in a content stream to DeviceGray."""
    try:
        instructions = pikepdf.parse_content_stream(target_obj)
    except Exception:
        return False

    new_inst = []
    changed = False
    for operands, operator in instructions:
        op = str(operator)
        if op in ("rg", "RG") and len(operands) == 3 and all(_is_numeric_operand(x) for x in operands):
            r, g, b = float(operands[0]), float(operands[1]), float(operands[2])
            lum = round(max(0.0, min(1.0, 0.299 * r + 0.587 * g + 0.114 * b)), 4)
            new_inst.append(([lum], pikepdf.Operator("g" if op == "rg" else "G")))
            changed = True
        elif op in ("k", "K") and len(operands) == 4 and all(_is_numeric_operand(x) for x in operands):
            c, m, y, k = (float(x) for x in operands)
            r = (1.0 - c) * (1.0 - k)
            g = (1.0 - m) * (1.0 - k)
            b = (1.0 - y) * (1.0 - k)
            lum = round(max(0.0, min(1.0, 0.299 * r + 0.587 * g + 0.114 * b)), 4)
            new_inst.append(([lum], pikepdf.Operator("g" if op == "k" else "G")))
            changed = True
        elif op in ("sc", "SC", "scn", "SCN") and len(operands) in (3, 4) and all(_is_numeric_operand(x) for x in operands):
            is_fill = op in ("sc", "scn")
            if len(operands) == 3:
                r, g, b = float(operands[0]), float(operands[1]), float(operands[2])
            else:
                c, m, y, k = (float(x) for x in operands)
                r = (1.0 - c) * (1.0 - k)
                g = (1.0 - m) * (1.0 - k)
                b = (1.0 - y) * (1.0 - k)
            lum = round(max(0.0, min(1.0, 0.299 * r + 0.587 * g + 0.114 * b)), 4)
            new_inst.append(([lum], pikepdf.Operator("g" if is_fill else "G")))
            changed = True
        else:
            new_inst.append((operands, operator))

    if changed:
        try:
            data = pikepdf.unparse_content_stream(new_inst)
            if isinstance(target_obj, pikepdf.Page):
                target_obj.Contents = pdf.make_stream(data)
            else:
                target_obj.write(data)
        except Exception:
            return False
    return changed


def _convert_xobject_forms_to_grayscale(
    pdf: pikepdf.Pdf,
    xobjects: Any,
    seen_objgens: set[tuple[int, int]],
    depth: int = 0,
) -> None:
    if depth > 6:
        return
    for key in list(xobjects.keys()):
        try:
            obj = xobjects[key]
        except Exception:
            continue
        if not isinstance(obj, pikepdf.Stream) or obj.get("/Subtype") != "/Form":
            continue
        objgen = obj.objgen
        if objgen != (0, 0):
            if objgen in seen_objgens:
                continue
            seen_objgens.add(objgen)
        _convert_stream_colors_to_grayscale(pdf, obj)
        sub_res = obj.get("/Resources")
        if sub_res and "/XObject" in sub_res:
            _convert_xobject_forms_to_grayscale(pdf, sub_res["/XObject"], seen_objgens, depth + 1)


def _convert_pdf_vectors_to_grayscale(pdf: pikepdf.Pdf) -> None:
    """Convert colored vector text, strokes, fills, and Form XObjects across all pages to grayscale."""
    seen_forms: set[tuple[int, int]] = set()
    for page in pdf.pages:
        _convert_stream_colors_to_grayscale(pdf, page)
        resources = page.get("/Resources")
        if resources and "/XObject" in resources:
            _convert_xobject_forms_to_grayscale(pdf, resources["/XObject"], seen_forms)


def _rasterize_pdf_to_compressed(
    input_path: Path,
    output_path: Path,
    *,
    dpi: int = 120,
    jpeg_quality: int = 60,
    grayscale: bool = False,
    password: Optional[str] = None,
    progress: Optional[Callable[[float, int], None]] = None,
) -> int:
    """Re-render every page to JPEG-backed PDF pages for stubborn heavy scans/vectors."""
    target_dpi = max(72, min(int(dpi or 120), 300))
    scale = target_dpi / 72.0

    rendered_pages: list[tuple[float, float, bytes]] = []
    with _PDFIUM_LOCK, open(input_path, "rb") as fh:
        doc = pdfium.PdfDocument(fh, password=password or None)
        try:
            for idx in range(len(doc)):
                if progress:
                    progress(idx / len(doc), len(doc))
                page = doc[idx]
                try:
                    w_pt, h_pt = page.get_size()
                    bitmap = page.render(scale=scale)
                    try:
                        pil_img = bitmap.to_pil().copy()
                    finally:
                        bitmap.close()
                finally:
                    page.close()
                img_conv = pil_img.convert("L") if grayscale else pil_img.convert("RGB")
                img_buf = io.BytesIO()
                img_conv.save(img_buf, format="JPEG", quality=jpeg_quality, optimize=True)
                rendered_pages.append((float(w_pt), float(h_pt), img_buf.getvalue()))
        finally:
            doc.close()

    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf)
    for w_pt, h_pt, jpeg_bytes in rendered_pages:
        c.setPageSize((w_pt, h_pt))
        c.drawImage(ImageReader(io.BytesIO(jpeg_bytes)), 0, 0, width=w_pt, height=h_pt)
        c.showPage()
    c.save()

    with pikepdf.open(io.BytesIO(buf.getvalue())) as out_pdf:
        out_pdf.save(
            str(output_path),
            compress_streams=True,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
        )
    return len(rendered_pages)


def _strip_pdf_metadata(pdf: pikepdf.Pdf) -> None:
    """Remove DocInfo and XMP metadata streams for privacy and smaller footprint."""
    try:
        for k in list(pdf.docinfo.keys()):
            del pdf.docinfo[k]
    except Exception:
        pass
    try:
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]
    except Exception:
        pass


def compress_pdf(
    input_path: str | Path,
    output_path: str | Path,
    *,
    level: str = "medium",
    image_dpi: Optional[int] = None,
    jpeg_quality: Optional[int] = None,
    grayscale: Optional[bool] = None,
    remove_metadata: Optional[bool] = None,
    remove_unreferenced: Optional[bool] = None,
    recompress_streams: Optional[bool] = None,
    rasterize_pages: Optional[bool] = None,
    password: Optional[str] = None,
    progress: Optional[Callable[[float, int], None]] = None,
) -> dict[str, Any]:
    """Compress a PDF with granular presets and custom controls (DPI, quality, grayscale, metadata, rasterize)."""
    src_path = Path(input_path)
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    orig_size = src_path.stat().st_size

    preset_key = (level or "medium").lower().strip()
    if preset_key not in COMPRESS_PRESETS:
        raise PDFEngineError("無效的壓縮模式，請選擇預設方案或自訂設定。")

    cfg = dict(COMPRESS_PRESETS[preset_key])
    if image_dpi is not None:
        cfg["image_dpi"] = None if int(image_dpi) <= 0 else int(image_dpi)
    if jpeg_quality is not None:
        cfg["jpeg_quality"] = max(25, min(int(jpeg_quality), 98))
    if grayscale is not None:
        cfg["grayscale"] = bool(grayscale)
    if remove_metadata is not None:
        cfg["remove_metadata"] = bool(remove_metadata)
    if remove_unreferenced is not None:
        cfg["remove_unreferenced"] = bool(remove_unreferenced)
    if recompress_streams is not None:
        cfg["recompress_streams"] = bool(recompress_streams)
    if rasterize_pages is not None:
        cfg["rasterize_pages"] = bool(rasterize_pages)

    max_dim = _dpi_to_max_dim(cfg["image_dpi"])
    eff_quality = int(cfg["jpeg_quality"])
    eff_gray = bool(cfg["grayscale"])
    eff_meta = bool(cfg["remove_metadata"])
    eff_unref = bool(cfg["remove_unreferenced"])
    eff_streams = bool(cfg["recompress_streams"])
    eff_raster = bool(cfg["rasterize_pages"])

    # Redrawing the pages is a second pass over the document.
    passes = 2 if eff_raster else 1

    def step(before: int) -> Optional[Callable[[float, int], None]]:
        return progress and (lambda done, pages: progress((before + done) / passes, pages))

    with tempfile.TemporaryDirectory(prefix="foldpdf_cmp_") as tmp_dir:
        tmp_dir_p = Path(tmp_dir)
        tmp_struct = tmp_dir_p / "structural.pdf"
        images_touched = 0
        mode_used = "structural"

        with _open_pikepdf(src_path, password=password) as pdf:
            if eff_unref:
                pdf.remove_unreferenced_resources()
            if eff_meta:
                _strip_pdf_metadata(pdf)
            if eff_gray:
                _convert_pdf_vectors_to_grayscale(pdf)

            should_touch_images = (max_dim is not None) or eff_gray or (preset_key == "custom" and eff_quality < 92)
            if should_touch_images:
                images_touched = _recompress_pdf_images(
                    pdf,
                    max_dim=max_dim,
                    jpeg_quality=eff_quality,
                    grayscale=eff_gray,
                    progress=step(0),
                )

            pdf.save(
                str(tmp_struct),
                compress_streams=eff_streams,
                object_stream_mode=(
                    pikepdf.ObjectStreamMode.generate if eff_streams else pikepdf.ObjectStreamMode.preserve
                ),
                recompress_flate=eff_streams,
                linearize=False,
            )

        best_path = tmp_struct

        if eff_raster:
            tmp_raster = tmp_dir_p / "rasterized.pdf"
            raster_pages = _rasterize_pdf_to_compressed(
                src_path,
                tmp_raster,
                dpi=cfg["image_dpi"] or 120,
                jpeg_quality=eff_quality,
                grayscale=eff_gray,
                password=password,
                progress=step(1),
            )
            # Pick rasterized result when explicitly requested and smaller or grayscale/extreme
            if tmp_raster.stat().st_size < best_path.stat().st_size or eff_gray or preset_key == "custom":
                best_path = tmp_raster
                images_touched = max(images_touched, raster_pages)
                mode_used = "rasterized"

        # If not explicitly forcing grayscale/rasterize and result grew larger than lossless, fall back to lossless
        if not eff_gray and not eff_raster and best_path.stat().st_size > orig_size and preset_key not in ("lossless", "low"):
            tmp_lossless = tmp_dir_p / "lossless.pdf"
            with _open_pikepdf(src_path, password=password) as pdf:
                if eff_unref:
                    pdf.remove_unreferenced_resources()
                if eff_meta:
                    _strip_pdf_metadata(pdf)
                pdf.save(
                    str(tmp_lossless),
                    compress_streams=True,
                    object_stream_mode=pikepdf.ObjectStreamMode.generate,
                    recompress_flate=True,
                )
            if tmp_lossless.stat().st_size < best_path.stat().st_size:
                best_path = tmp_lossless
                mode_used = "lossless_fallback"

        # Never inflate an already-optimal PDF when user didn't force grayscale/metadata/rasterize
        if not eff_gray and not eff_meta and not eff_raster and best_path.stat().st_size > orig_size:
            out_path.write_bytes(src_path.read_bytes())
            mode_used = "original_kept"
        else:
            out_path.write_bytes(best_path.read_bytes())

    new_size = out_path.stat().st_size
    saved = orig_size - new_size
    pct = round((saved / orig_size) * 100.0, 1) if orig_size > 0 else 0.0
    return {
        "output_path": str(out_path),
        "level": preset_key,
        "mode_used": mode_used,
        "images_recompressed": images_touched,
        "original_bytes": orig_size,
        "compressed_bytes": new_size,
        "saved_bytes": saved,
        "saved_percent": pct,
        "settings": {
            "image_dpi": cfg["image_dpi"],
            "jpeg_quality": eff_quality,
            "grayscale": eff_gray,
            "remove_metadata": eff_meta,
            "remove_unreferenced": eff_unref,
            "recompress_streams": eff_streams,
            "rasterize_pages": eff_raster,
        },
    }


def protect_pdf(
    input_path: str | Path,
    output_path: str | Path,
    *,
    user_password: str = "",
    owner_password: str = "",
    allow_print: bool = True,
    allow_copy: bool = True,
    allow_modify: bool = False,
    current_password: Optional[str] = None,
) -> dict[str, Any]:
    """Encrypt a PDF using AES-256 (PDF 2.0 / R=6)."""
    if not user_password and not owner_password:
        raise PDFEngineError("請至少設定「開啟密碼」或「權限密碼」。")
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    owner_pw = owner_password or user_password
    perms = pikepdf.Permissions(
        print_lowres=allow_print,
        print_highres=allow_print,
        extract=allow_copy,
        modify_assembly=allow_modify,
        modify_annotation=allow_modify,
        modify_form=allow_modify,
        modify_other=allow_modify,
    )
    enc = pikepdf.Encryption(user=user_password, owner=owner_pw, R=6, allow=perms)
    with _open_pikepdf(input_path, password=current_password) as pdf:
        pdf.save(str(out_path), encryption=enc)

    return {
        "output_path": str(out_path),
        "size_bytes": out_path.stat().st_size,
        "encrypted": True,
    }


def unprotect_pdf(
    input_path: str | Path,
    output_path: str | Path,
    *,
    password: str,
) -> dict[str, Any]:
    """Remove password protection from a PDF given the valid password."""
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with _open_pikepdf(input_path, password=password) as pdf:
        if pdf.is_encrypted and not pdf.owner_password_matched and not pdf.allow.modify_other:
            raise PDFEngineError("這份文件禁止修改，解除保護需要權限密碼。")
        pdf.save(str(out_path))
    return {
        "output_path": str(out_path),
        "size_bytes": out_path.stat().st_size,
        "encrypted": False,
    }


def pdf_to_images(
    input_path: str | Path,
    output_dir: str | Path,
    *,
    fmt: str = "png",
    dpi: int = 150,
    page_indices: Optional[Sequence[int]] = None,
    base_name: str = "page",
    password: Optional[str] = None,
    zip_output: Optional[str | Path] = None,
    progress: Optional[Callable[[float, int], None]] = None,
) -> dict[str, Any]:
    """Export PDF pages to PNG or JPEG images, optionally bundled into a ZIP."""
    fmt = (fmt or "png").lower()
    if fmt == "jpeg":
        fmt = "jpg"
    if fmt not in ("png", "jpg"):
        raise PDFEngineError("僅支援輸出 PNG 或 JPG 圖片格式。")
    dpi = max(72, min(int(dpi), 400))
    scale = dpi / 72.0

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    with _PDFIUM_LOCK, open(input_path, "rb") as fh:
        try:
            doc = pdfium.PdfDocument(fh, password=password or None)
        except pdfium.PdfiumError as exc:
            if "password" in str(exc).lower():
                raise PasswordRequiredError("此 PDF 受密碼保護，請輸入正確密碼。") from exc
            raise PDFEngineError("無法讀取此 PDF 檔案：檔案可能已損壞或格式無效。") from exc

        try:
            total = len(doc)
            targets = list(range(total)) if page_indices is None else list(page_indices)
            if not targets:
                raise PDFEngineError("沒有要匯出的頁面。")
            for number, idx in enumerate(targets):
                if progress:
                    progress(number / len(targets), len(targets))
                if idx < 0 or idx >= total:
                    raise PDFEngineError(f"頁碼超出範圍（1–{total}）：{idx + 1}")
                page = doc[idx]
                try:
                    bitmap = page.render(scale=scale)
                    try:
                        pil_img = bitmap.to_pil().copy()
                    finally:
                        bitmap.close()
                finally:
                    page.close()

                out_file = out_dir / f"{base_name}_p{idx + 1:03d}.{fmt}"
                if fmt == "jpg":
                    pil_img.convert("RGB").save(out_file, format="JPEG", quality=92, optimize=True)
                else:
                    pil_img.save(out_file, format="PNG")
                created.append(out_file)
        finally:
            doc.close()

    zip_path_str = ""
    if zip_output:
        zp = Path(zip_output)
        zp.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for f in created:
                zf.write(f, arcname=f.name)
        zip_path_str = str(zp)

    return {
        "files": [str(f) for f in created],
        "count": len(created),
        "zip_path": zip_path_str,
    }


MM_TO_PT = 72.0 / 25.4

PAPER_SIZES_PT: dict[str, tuple[float, float]] = {
    "a4": (595.28, 841.89),
    "a3": (841.89, 1190.55),
    "a5": (419.53, 595.28),
    "letter": (612.0, 792.0),
    "legal": (612.0, 1008.0),
    "b5": (176 * MM_TO_PT, 250 * MM_TO_PT),
    "16x9": (960.0, 540.0),
}


def crop_pdf_pages(
    input_path: str | Path,
    output_path: str | Path,
    *,
    page_indices: Optional[Sequence[int]] = None,
    top_mm: float = 0.0,
    bottom_mm: float = 0.0,
    left_mm: float = 0.0,
    right_mm: float = 0.0,
    each: Optional[dict[int, tuple[float, float, float, float]]] = None,
    password: str = "",
) -> dict[str, Any]:
    """Crop margins (in visual top/bottom/left/right mm) on selected PDF pages.

    each has the margins of single pages by index, as top, bottom, left and right, and takes the place of the others.
    """
    same = tuple(max(0.0, float(v)) * MM_TO_PT for v in (top_mm, bottom_mm, left_mm, right_mm))
    own = None if each is None else {int(i): tuple(max(0.0, float(v)) * MM_TO_PT for v in m) for i, m in each.items() if any(float(v) > 0 for v in m)}
    if not (any(same) if own is None else own):
        raise PDFEngineError("請至少輸入一側大於 0 mm 的裁切邊距。")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with _open_pikepdf(input_path, password=password) as pdf:
        total = len(pdf.pages)
        targets = set(range(total)) if page_indices is None else set(page_indices)
        if own is not None:
            targets &= set(own)
        if not targets:
            raise PDFEngineError("沒有要裁切的頁面。")

        affected = 0
        for idx in sorted(targets):
            if idx < 0 or idx >= total:
                raise PDFEngineError(f"頁碼超出範圍（1–{total}）：{idx + 1}")
            top, bottom, left, right = same if own is None else own[idx]
            page = pdf.pages[idx]
            box = page.get("/CropBox") or page.mediabox
            x0, y0, x1, y1 = float(box[0]), float(box[1]), float(box[2]), float(box[3])
            if x1 < x0:
                x0, x1 = x1, x0
            if y1 < y0:
                y0, y1 = y1, y0

            rot = int(page.get("/Rotate", 0)) % 360
            if rot == 90:
                nx0, nx1, ny0, ny1 = x0 + top, x1 - bottom, y0 + left, y1 - right
            elif rot == 180:
                nx0, nx1, ny0, ny1 = x0 + right, x1 - left, y0 + top, y1 - bottom
            elif rot == 270:
                nx0, nx1, ny0, ny1 = x0 + bottom, x1 - top, y0 + right, y1 - left
            else:
                nx0, nx1, ny0, ny1 = x0 + left, x1 - right, y0 + bottom, y1 - top

            if (nx1 - nx0) < 36.0 or (ny1 - ny0) < 36.0:
                raise PDFEngineError(f"第 {idx + 1} 頁裁切邊距過大，請縮小數值以保留有效內容。")

            new_box = pikepdf.Array([round(nx0, 2), round(ny0, 2), round(nx1, 2), round(ny1, 2)])
            page.CropBox = new_box
            page.MediaBox = new_box
            if "/TrimBox" in page:
                page.TrimBox = new_box
            affected += 1

        pdf.save(str(out_path))

    return {
        "output_path": str(out_path),
        "page_count": total,
        "affected_pages": affected,
        "size_bytes": out_path.stat().st_size,
    }


def _visible_box(page: pikepdf.Page) -> tuple[float, float, float, float]:
    """The part of the page that is shown, in its own coordinates."""
    def corners(box: Any) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = (float(v) for v in box)
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)
    whole, shown = corners(page.mediabox), corners(page.cropbox)
    cut = max(whole[0], shown[0]), max(whole[1], shown[1]), min(whole[2], shown[2]), min(whole[3], shown[3])
    return cut if cut[0] < cut[2] and cut[1] < cut[3] else whole


def _scale_page(
    pdf: pikepdf.Pdf, page: pikepdf.Page, done: set, box: tuple[float, float, float, float], scale: float, tx: float, ty: float,
    size: tuple[float, float],
) -> None:
    """Scale what is on the page, with the links, form fields and notes on it, and put it on paper of another size."""
    # More Q than q would also end the scaling, so there are as many q before.
    depth = missing = 0
    for _, operator in pikepdf.parse_content_stream(page, "q Q"):
        depth += 1 if str(operator) == "q" else -1
        missing = max(missing, -depth)
    x0, y0, x1, y1 = box
    start = f"q {scale:.6f} 0 0 {scale:.6f} {tx:.4f} {ty:.4f} cm {x0:.4f} {y0:.4f} {x1 - x0:.4f} {y1 - y0:.4f} re W n " + "q " * missing
    resources = inherited(page.obj, "/Resources")
    page.contents_add(start.encode("ascii"), prepend=True)
    page.contents_add(("\n" + "Q " * (depth + missing + 1)).encode("ascii"))

    # Patterns and shadings keep to the page and not to what is drawn, so they are scaled on their own.
    patterns = resources.get("/Pattern") if isinstance(resources, pikepdf.Dictionary) else None
    if isinstance(patterns, pikepdf.Dictionary) and len(patterns):
        scaled = pikepdf.Dictionary()
        for name, pattern in patterns.items():
            if isinstance(pattern, pikepdf.Stream):
                own = pdf.make_stream(pattern.read_raw_bytes())
                for key, value in pattern.items():
                    if key != "/Length":
                        own[key] = value
            else:
                own = pdf.make_indirect(pikepdf.Dictionary({str(key): value for key, value in pattern.items()}))
            a, b, c, d, e, f = (float(v) for v in own.get("/Matrix", [1, 0, 0, 1, 0, 0]))
            own["/Matrix"] = pikepdf.Array([round(v, 6) for v in (a * scale, b * scale, c * scale, d * scale, e * scale + tx, f * scale + ty)])
            scaled[name] = own
        resources = pikepdf.Dictionary({str(key): value for key, value in resources.items()})
        resources["/Pattern"] = scaled
        page.obj["/Resources"] = resources

    def moved(points: Any) -> pikepdf.Array:
        return pikepdf.Array([round(float(v) * scale + (ty if i % 2 else tx), 4) for i, v in enumerate(points)])

    for annot in page.obj.get("/Annots") or []:
        if not isinstance(annot, pikepdf.Dictionary) or (annot.is_indirect and annot.objgen in done):
            continue  # Two pages can share what is on them.
        done.add(annot.objgen)
        for key in ("/Rect", "/QuadPoints", "/Vertices", "/L", "/CL"):
            if isinstance(annot.get(key), pikepdf.Array):
                annot[key] = moved(annot[key])
        if isinstance(annot.get("/InkList"), pikepdf.Array):
            annot["/InkList"] = pikepdf.Array([moved(line) for line in annot["/InkList"]])
        look = inherited(annot, "/DA") if annot.get("/Subtype") == pikepdf.Name.Widget else None
        if look is not None:
            annot["/DA"] = pikepdf.String(re.sub(r"([\d.]+)(\s+Tf)", lambda m: f"{float(m[1]) * scale:.2f}{m[2]}", str(look)))

    for key in ("/TrimBox", "/BleedBox", "/ArtBox", "/UserUnit"):
        if key in page.obj:
            del page.obj[key]
    page.obj["/MediaBox"] = page.obj["/CropBox"] = pikepdf.Array([0, 0, round(size[0], 2), round(size[1], 2)])


def normalize_page_sizes(
    input_path: str | Path,
    output_path: str | Path,
    *,
    page_indices: Optional[Sequence[int]] = None,
    target_size: str = "a4",
    orientation: str = "auto",
    margin_mm: float = 0.0,
    password: str = "",
) -> dict[str, Any]:
    """Scale and center selected pages proportionally onto a uniform standard paper size (e.g., A4)."""
    size_key = str(target_size or "a4").strip().lower()
    if size_key not in PAPER_SIZES_PT:
        raise PDFEngineError(f"不支援的目標紙張尺寸：{target_size}")
    orient = str(orientation or "auto").strip().lower()
    if orient not in ("auto", "portrait", "landscape"):
        raise PDFEngineError(f"不支援的方向設定：{orientation}")
    margin_pt = max(0.0, float(margin_mm)) * MM_TO_PT

    base_w, base_h = PAPER_SIZES_PT[size_key]
    if min(base_w, base_h) - 2.0 * margin_pt < 36.0:
        raise PDFEngineError("留白邊距過大，請縮小數值。")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    affected = 0
    with _open_pikepdf(input_path, password=password) as pdf:
        total = len(pdf.pages)
        targets = set(range(total)) if page_indices is None else set(page_indices)
        if not targets:
            raise PDFEngineError("沒有要調整尺寸的頁面。")
        done: set = set()
        for idx in range(total):
            page = pdf.pages[idx]
            if idx not in targets or page.obj.objgen in done:
                continue
            done.add(page.obj.objgen)
            x0, y0, x1, y1 = _visible_box(page)
            src_w, src_h = x1 - x0, y1 - y0
            if src_w <= 0 or src_h <= 0:
                continue
            # The page keeps its /Rotate: links, form fields and notes turn with it.
            lying = int(inherited(page.obj, "/Rotate") or 0) % 180 != 0
            wide = src_h > src_w if lying else src_w > src_h
            if orient == "landscape" or (orient == "auto" and wide):
                dst_w, dst_h = max(base_w, base_h), min(base_w, base_h)
            else:
                dst_w, dst_h = min(base_w, base_h), max(base_w, base_h)
            if lying:
                dst_w, dst_h = dst_h, dst_w

            avail_w = dst_w - 2.0 * margin_pt
            avail_h = dst_h - 2.0 * margin_pt
            if min(avail_w, avail_h) <= 0:
                raise PDFEngineError("留白超出紙張範圍，請縮小留白。")
            scale = min(avail_w / src_w, avail_h / src_h)
            tx = margin_pt + (avail_w - src_w * scale) / 2.0 - x0 * scale
            ty = margin_pt + (avail_h - src_h * scale) / 2.0 - y0 * scale
            _scale_page(pdf, page, done, (x0, y0, x1, y1), scale, tx, ty, (dst_w, dst_h))
            affected += 1
        pdf.save(str(out_path))

    return {
        "output_path": str(out_path),
        "page_count": total,
        "affected_pages": affected,
        "target_size": size_key.upper(),
        "orientation": orient,
        "size_bytes": out_path.stat().st_size,
    }


_METADATA_FIELDS: tuple[tuple[str, str], ...] = (
    ("title", "/Title"),
    ("author", "/Author"),
    ("subject", "/Subject"),
    ("keywords", "/Keywords"),
    ("creator", "/Creator"),
    ("producer", "/Producer"),
)


def read_pdf_metadata(path: str | Path, password: Optional[str] = None) -> dict[str, Any]:
    """Read DocInfo metadata fields and detect whether hidden XMP metadata exists."""
    p = Path(path)
    if not p.is_file():
        raise PDFEngineError(f"找不到檔案：{p.name}")
    with _open_pikepdf(p, password=password) as pdf:
        meta: dict[str, str] = {}
        for key, pdf_key in _METADATA_FIELDS:
            raw = pdf.docinfo.get(pdf_key)
            meta[key] = str(raw) if raw is not None else ""
        for extra_key, pdf_key in (("creation_date", "/CreationDate"), ("mod_date", "/ModDate")):
            raw = pdf.docinfo.get(pdf_key)
            meta[extra_key] = str(raw) if raw is not None else ""
        has_xmp = "/Metadata" in pdf.Root
        extra_docinfo = [
            str(k) for k in pdf.docinfo.keys()
            if str(k) not in {pk for _, pk in _METADATA_FIELDS} | {"/CreationDate", "/ModDate"}
        ]
        return {
            "metadata": meta,
            "has_xmp": bool(has_xmp),
            "extra_keys": extra_docinfo,
            "pdf_version": str(pdf.pdf_version),
            "is_encrypted": bool(pdf.is_encrypted),
        }


def update_pdf_metadata(
    input_path: str | Path,
    output_path: str | Path,
    *,
    title: str = "",
    author: str = "",
    subject: str = "",
    keywords: str = "",
    creator: str = "",
    producer: str = "",
    strip_all: bool = False,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Update PDF DocInfo metadata or strip all DocInfo + XMP PII metadata cleanly."""
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    values = {
        "/Title": str(title or "").strip(),
        "/Author": str(author or "").strip(),
        "/Subject": str(subject or "").strip(),
        "/Keywords": str(keywords or "").strip(),
        "/Creator": str(creator or "").strip(),
        "/Producer": str(producer or "").strip(),
    }

    with _open_pikepdf(input_path, password=password) as pdf:
        if strip_all:
            for k in list(pdf.docinfo.keys()):
                del pdf.docinfo[k]
            if "/Metadata" in pdf.Root:
                del pdf.Root["/Metadata"]
        else:
            for pdf_key, val in values.items():
                if val:
                    pdf.docinfo[pdf_key] = val
                elif pdf_key in pdf.docinfo:
                    del pdf.docinfo[pdf_key]
            # Remove stale XMP stream so external viewers reflect the updated DocInfo accurately.
            if "/Metadata" in pdf.Root:
                del pdf.Root["/Metadata"]
        pdf.save(str(out_path))

    after = read_pdf_metadata(out_path)
    return {
        "output_path": str(out_path),
        "size_bytes": out_path.stat().st_size,
        **after,
    }
