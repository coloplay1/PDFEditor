"""FoldPDF Multi-File & Folder Batch Processing Center Engine.

100% offline, commercial-safe batch orchestration built on foldpdf.pdf_engine.
Never overwrites original source files; isolates per-file errors so one damaged
or password-locked PDF never aborts the rest of the batch.
"""

from __future__ import annotations

import base64
import io
import re
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import pikepdf
from PIL import Image

from .protection import is_locked, require_changes_allowed
from .scan_ops import Recent, check_scan_options, fix_scan_image, fix_scan_pdf, scan_page
from .mono_ops import (
    BW_LEVELS,
    MONO_MODES,
    convert_image_to_mono,
    convert_pdf_to_mono,
    preview_page_as_mono,
)
from .pdf_engine import (
    IMAGE_EXTS,
    OperationCancelled,
    PDFEngineError,
    PasswordRequiredError,
    apply_header_footer,
    apply_watermark,
    render_batch_preview,
    compress_pdf,
    image_to_pdf_bytes,
    normalize_page_sizes,
    ensure_pdfium_readable,
    is_writable_pdf,
    pdf_to_images,
    protect_pdf,
    unprotect_pdf,
)

BATCH_OPERATIONS: dict[str, dict[str, str]] = {
    "unlock": {"label": "批次解除密碼", "default_suffix": "_解密"},
    "scan": {"label": "批次掃描檔修正", "default_suffix": "_修正"},
    "watermark": {"label": "批次加浮水印", "default_suffix": "_浮水印"},
    "header_footer": {"label": "批次加頁碼／頁首頁尾", "default_suffix": "_頁碼"},
    "mono": {"label": "批次轉灰階／黑白", "default_suffix": "_灰階黑白"},
    "compress": {"label": "批次壓縮最佳化", "default_suffix": "_壓縮"},
    "protect": {"label": "批次密碼保護", "default_suffix": "_加密"},
    "resize": {"label": "批次統一紙張尺寸", "default_suffix": "_統一尺寸"},
    "to_images": {"label": "批次轉存圖片", "default_suffix": "_圖片"},
}

PIPELINE_ORDER: tuple[str, ...] = (
    "unlock",
    "scan",
    "resize",
    "watermark",
    "header_footer",
    "mono",
    "compress",
    "protect",
    "to_images",
)

# These also work on a picture directly, which then stays a picture.
PICTURE_OPERATIONS = {"scan", "mono"}

PIPELINE_SHORT_LABELS: dict[str, str] = {
    "unlock": "解除密碼",
    "scan": "掃描檔修正",
    "resize": "統一尺寸",
    "watermark": "浮水印",
    "header_footer": "頁碼頁首尾",
    "mono": "灰階／黑白",
    "compress": "壓縮",
    "protect": "密碼保護",
    "to_images": "轉存圖片",
}

_SIZE_LABELS = {
    "a4": "A4",
    "a3": "A3",
    "letter": "Letter",
    "b5": "B5",
    "16x9": "16:9",
}


def _natural_sort_key(text: str) -> list[Any]:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


def _sanitize_name(name: str, fallback: str = "document") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (name or "").strip()).strip(". ")
    return cleaned or fallback


def _clean_subfolder(value: Any) -> str:
    """A relative folder path that stays inside the output folder, whatever it was given."""
    parts = [part.strip() for part in re.split(r"[\\/]+", str(value or ""))]
    return "/".join(_sanitize_name(part, "_") for part in parts if part.strip(". "))


def _fmt_size(num_bytes: int) -> str:
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{int(val)} {unit}" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} GB"


def _probe_pdf_meta(pdf_path: Path) -> tuple[Optional[int], bool]:
    """Return (page_count, encrypted) without raising on password-locked or broken files."""
    try:
        with pikepdf.open(str(pdf_path)) as pdf:
            return len(pdf.pages), False
    except pikepdf.PasswordError:
        return None, True
    except Exception:
        return None, False


def _unique_output_path(target_dir: Path, stem: str, suffix: str, ext: str, source_path: Optional[Path] = None) -> Path:
    """Choose a collision-free output path that never overwrites source_path or an existing file."""
    safe_stem = _sanitize_name(stem, "document")
    safe_suffix = _sanitize_name(suffix, "") if suffix else ""
    src_resolved = None
    if source_path is not None:
        try:
            src_resolved = source_path.resolve()
        except Exception:
            src_resolved = None

    for idx in range(1, 10000):
        extra = "" if idx == 1 else f"_{idx}"
        candidate = target_dir / f"{safe_stem}{safe_suffix}{extra}{ext}"
        try:
            cand_resolved = candidate.resolve()
        except Exception:
            cand_resolved = candidate
        if src_resolved is not None and cand_resolved == src_resolved:
            continue
        if not candidate.exists():
            return candidate
    return target_dir / f"{safe_stem}_{uuid.uuid4().hex[:6]}{ext}"


def _unique_output_dir(target_dir: Path, stem: str, suffix: str) -> Path:
    safe_stem = _sanitize_name(stem, "document")
    safe_suffix = _sanitize_name(suffix, "") if suffix else ""
    for idx in range(1, 10000):
        extra = "" if idx == 1 else f"_{idx}"
        candidate = target_dir / f"{safe_stem}{safe_suffix}{extra}"
        if not candidate.exists():
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
    fallback = target_dir / f"{safe_stem}_{uuid.uuid4().hex[:6]}"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def collect_pdfs_from_folder(
    folder_path: str | Path, *, recursive: bool = False, images: bool = False
) -> list[Path]:
    """Scan a folder for PDFs in natural filename order. Pictures join on request, or when there is no PDF."""
    root = Path(folder_path)
    if not root.exists() or not root.is_dir():
        raise PDFEngineError(f"找不到資料夾：{folder_path}")
    iterator = root.rglob("*") if recursive else root.iterdir()
    files = [p for p in iterator if p.is_file()]
    pictures = [p for p in files if p.suffix.lower() in IMAGE_EXTS]
    found = [p for p in files if p.suffix.lower() == ".pdf"]
    if images or not found:
        found += pictures
    found.sort(key=lambda p: _natural_sort_key(str(p.relative_to(root))))
    return found


def validate_batch_request(operation: str, options: dict[str, Any]) -> None:
    """Validate batch operation parameters before launching the worker thread."""
    if operation not in BATCH_OPERATIONS:
        raise PDFEngineError(f"不支援的批次作業類型：{operation}")
    if operation == "unlock":
        if not str(options.get("password") or ""):
            raise PDFEngineError("請輸入要解除保護的開啟密碼。")
    elif operation == "watermark":
        wm_type = str(options.get("wm_type") or ("image" if options.get("image_base64") else "text")).lower()
        if wm_type not in ("image", "text", "both"):
            raise PDFEngineError("不支援的浮水印類型。")
        if wm_type != "text" and not str(options.get("image_base64") or "").strip():
            raise PDFEngineError("請先選擇一張浮水印圖片。")
        if wm_type != "image" and not str(options.get("text") or "").strip():
            raise PDFEngineError("請先輸入浮水印文字。")
    elif operation == "header_footer":
        fields = (
            options.get("header_left", ""),
            options.get("header_center", ""),
            options.get("header_right", ""),
            options.get("footer_left", ""),
            options.get("footer_center", ""),
            options.get("footer_right", ""),
        )
        if not any(str(f or "").strip() for f in fields):
            raise PDFEngineError("請至少填寫一項頁首、頁尾或頁碼內容。")
    elif operation == "scan":
        check_scan_options(options.get("straighten", True), options.get("angle"), options.get("clean", ""), options.get("edges", False),
                           options.get("white", False))
    elif operation == "mono":
        if str(options.get("mode") or "gray") not in MONO_MODES or str(options.get("level") or "normal") not in BW_LEVELS:
            raise PDFEngineError("請選擇轉為灰階或黑白。")
    elif operation == "protect":
        if not str(options.get("user_password") or "") and not str(options.get("owner_password") or ""):
            raise PDFEngineError("請至少設定「開啟密碼」或「權限密碼」。")


def normalize_batch_steps(
    operation: str = "",
    options: Optional[dict[str, Any]] = None,
    steps: Optional[list[dict[str, Any]]] = None,
) -> list[tuple[str, dict[str, Any]]]:
    """Normalize a single-operation or multi-step batch request into canonical execution order."""
    if steps is not None:
        if not isinstance(steps, list) or not steps:
            raise PDFEngineError("請先勾選至少一項批次作業。")
        normalized: list[tuple[str, dict[str, Any]]] = []
        seen: set[str] = set()
        for entry in steps:
            if not isinstance(entry, dict):
                raise PDFEngineError("批次步驟格式無效。")
            op = str(entry.get("operation") or "").strip()
            opts = dict(entry.get("options") or {})
            validate_batch_request(op, opts)
            if op in seen:
                raise PDFEngineError(f"批次步驟包含重複項目：{PIPELINE_SHORT_LABELS.get(op, op)}")
            seen.add(op)
            normalized.append((op, opts))
        if "protect" in seen and "to_images" in seen:
            raise PDFEngineError("「密碼保護」與「轉存圖片」無法同時執行，請擇一勾選。")
        if "mono" in seen and any(op == "compress" and opts.get("level") == "extreme" for op, opts in normalized):
            raise PDFEngineError("「極致掃描瘦身」會把頁面重畫成 100 DPI，灰階或黑白的文字會變糊。請改選其他壓縮等級。")
        order_idx = {op: idx for idx, op in enumerate(PIPELINE_ORDER)}
        normalized.sort(key=lambda pair: order_idx.get(pair[0], len(PIPELINE_ORDER)))
        return normalized

    opts = dict(options or {})
    validate_batch_request(operation, opts)
    return [(operation, opts)]


def is_batch_image(path: str | Path) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


def _mono_options(options: dict[str, Any]) -> dict[str, Any]:
    return {
        "mode": str(options.get("mode") or "gray"),
        "level": str(options.get("level") or "normal"),
        "dots": bool(options.get("dots", False)),
        "enhance": bool(options.get("enhance", False)),
    }


def _scan_options(options: dict[str, Any]) -> dict[str, Any]:
    return {"straighten": bool(options.get("straighten", True)), "angle": options.get("angle"), "clean": str(options.get("clean") or ""),
            "edges": bool(options.get("edges", False)), "white": bool(options.get("white", False))}


def process_single_batch_file(
    src_path: Path,
    dest_root: Path,
    *,
    operation: str,
    options: dict[str, Any],
    suffix: str,
    display_stem: str,
    scratch_dir: Path,
    wm_image_path: Optional[Path] = None,
    progress: Optional[Callable[[float, int, int], None]] = None,
) -> dict[str, Any]:
    """Execute one batch operation on one PDF file and return a per-file result summary."""
    input_bytes = src_path.stat().st_size if src_path.exists() else 0
    if operation not in ("unlock", "to_images"):
        require_changes_allowed(src_path)

    if operation == "unlock":
        out_path = _unique_output_path(dest_root, display_stem, suffix, ".pdf", source_path=src_path)
        _pages, is_enc = _probe_pdf_meta(src_path)
        if not is_enc and not is_locked(src_path):
            shutil.copyfile(src_path, out_path)
            return {
                "output_path": str(out_path),
                "output_name": out_path.name,
                "input_bytes": input_bytes,
                "output_bytes": out_path.stat().st_size,
                "detail": "原檔未加密（已保留原樣）",
            }
        res = unprotect_pdf(src_path, out_path, password=str(options.get("password") or ""))
        out_bytes = int(res.get("size_bytes") or out_path.stat().st_size)
        return {
            "output_path": str(out_path),
            "output_name": out_path.name,
            "input_bytes": input_bytes,
            "output_bytes": out_bytes,
            "detail": "已解除密碼保護",
        }

    if operation == "watermark":
        out_path = _unique_output_path(dest_root, display_stem, suffix, ".pdf", source_path=src_path)
        wm_type = str(options.get("wm_type") or ("image" if wm_image_path else "text")).lower()
        raw_angle = options.get("angle")
        angle_val = 0.0 if raw_angle is None or raw_angle == "" else float(raw_angle)
        res = apply_watermark(
            src_path,
            out_path,
            text="" if wm_type == "image" else str(options.get("text", "")),
            image_path=wm_image_path if wm_type != "text" else None,
            image_pos_x=options.get("image_pos_x"),
            image_pos_y=options.get("image_pos_y"),
            font_size=float(options.get("font_size", 36)),
            opacity=float(options.get("opacity", 0.25)),
            angle=angle_val,
            color=str(options.get("color", "#00695F")),
            tiled=bool(options.get("tiled", False)),
            image_scale=float(options.get("image_scale", 0.35)),
            font_id=options.get("font_id") or None,
            pos_x=float(options.get("pos_x", 0.5)),
            pos_y=float(options.get("pos_y", 0.5)),
        )
        out_bytes = int(res.get("size_bytes") or out_path.stat().st_size)
        return {
            "output_path": str(out_path),
            "output_name": out_path.name,
            "input_bytes": input_bytes,
            "output_bytes": out_bytes,
            "detail": f"已套用浮水印（{res.get('pages', 0)} 頁）",
        }

    if operation == "header_footer":
        out_path = _unique_output_path(dest_root, display_stem, suffix, ".pdf", source_path=src_path)
        res = apply_header_footer(
            src_path,
            out_path,
            header_left=str(options.get("header_left", "")),
            header_center=str(options.get("header_center", "")),
            header_right=str(options.get("header_right", "")),
            footer_left=str(options.get("footer_left", "")),
            footer_center=str(options.get("footer_center", "")),
            footer_right=str(options.get("footer_right", "")),
            start_number=int(options.get("start_number", 1)),
            font_size=float(options.get("font_size", 10)),
            margin_pt=float(options.get("margin_pt", 28)),
            color=str(options.get("color", "#202124")),
            font_id=options.get("font_id") or None,
        )
        out_bytes = int(res.get("size_bytes") or out_path.stat().st_size)
        return {
            "output_path": str(out_path),
            "output_name": out_path.name,
            "input_bytes": input_bytes,
            "output_bytes": out_bytes,
            "detail": f"已加入頁碼／頁首頁尾（{res.get('pages', 0)} 頁）",
        }

    if operation == "scan":
        scan = _scan_options(options)
        if is_batch_image(src_path):
            made, found = fix_scan_image(src_path, scratch_dir / f"scan_{uuid.uuid4().hex[:8]}", **scan)
            out_path = _unique_output_path(dest_root, display_stem, suffix, made.suffix, source_path=src_path)
            shutil.move(str(made), str(out_path))
            turned, specks, edged = int(bool(found["angle"] or found["lean"])), found["specks"], int(bool(found["edges"]))
            whitened = int(bool(found["white"]))
        else:
            out_path = _unique_output_path(dest_root, display_stem, suffix, ".pdf", source_path=src_path)
            res = fix_scan_pdf(
                src_path, out_path, **scan,
                progress=progress and (lambda done, pages: progress(done, min(pages, int(done * pages) + 1), pages)))
            turned, specks, edged = res["straightened"], res["specks"], res["edged"]
            whitened = res["whitened"]
        parts = [f"轉正 {turned} 頁"] if turned else []
        if edged:
            parts.append(f"清除 {edged} 頁黑邊")
        if whitened:
            parts.append(f"變白 {whitened} 頁")
        if specks:
            parts.append(f"清除 {specks} 個黑點")
        return {
            "output_path": str(out_path),
            "output_name": out_path.name,
            "input_bytes": input_bytes,
            "output_bytes": out_path.stat().st_size,
            "detail": "已" + "、".join(parts) if parts else "沒有需要修正的地方",
        }

    if operation == "mono":
        mono = _mono_options(options)
        label = "灰階" if mono["mode"] == "gray" else "黑白"
        if is_batch_image(src_path):
            made = convert_image_to_mono(src_path, scratch_dir / f"mono_{uuid.uuid4().hex[:8]}", **mono)
            out_path = _unique_output_path(dest_root, display_stem, suffix, made.suffix, source_path=src_path)
            shutil.move(str(made), str(out_path))
            detail = f"已轉為{label}圖片"
        else:
            out_path = _unique_output_path(dest_root, display_stem, suffix, ".pdf", source_path=src_path)
            res = convert_pdf_to_mono(
                src_path, out_path, **mono,
                progress=progress and (lambda done, pages: progress(done, min(pages, int(done * pages) + 1), pages)))
            detail = f"已轉為{label}（{res['pages']} 頁）"
            if res["soft_pages"]:
                detail += f"，其中 {res['soft_pages']} 頁來源解析度較低，已保留平滑邊緣"
        out_bytes = out_path.stat().st_size
        return {
            "output_path": str(out_path),
            "output_name": out_path.name,
            "input_bytes": input_bytes,
            "output_bytes": out_bytes,
            "detail": f"{detail}，{_fmt_size(input_bytes)} → {_fmt_size(out_bytes)}",
        }

    if operation == "compress":
        out_path = _unique_output_path(dest_root, display_stem, suffix, ".pdf", source_path=src_path)
        level = str(options.get("level") or "balanced").lower()
        res = compress_pdf(
            src_path, out_path, level=level,
            progress=progress and (lambda done, pages: progress(done, min(pages, int(done * pages) + 1), pages)))
        out_bytes = int(res.get("compressed_bytes") or out_path.stat().st_size)
        pct = float(res.get("saved_percent") or 0.0)
        if pct > 0:
            detail = f"{_fmt_size(input_bytes)} → {_fmt_size(out_bytes)}（瘦身 {pct:.1f}%）"
        else:
            detail = f"{_fmt_size(input_bytes)} → {_fmt_size(out_bytes)}（已是最佳體積）"
        return {
            "output_path": str(out_path),
            "output_name": out_path.name,
            "input_bytes": input_bytes,
            "output_bytes": out_bytes,
            "detail": detail,
        }

    if operation == "protect":
        out_path = _unique_output_path(dest_root, display_stem, suffix, ".pdf", source_path=src_path)
        res = protect_pdf(
            src_path,
            out_path,
            user_password=str(options.get("user_password", "")),
            owner_password=str(options.get("owner_password", "")),
            allow_print=bool(options.get("allow_print", True)),
            allow_copy=bool(options.get("allow_copy", True)),
            allow_modify=bool(options.get("allow_modify", False)),
        )
        out_bytes = int(res.get("size_bytes") or out_path.stat().st_size)
        return {
            "output_path": str(out_path),
            "output_name": out_path.name,
            "input_bytes": input_bytes,
            "output_bytes": out_bytes,
            "detail": "已套用 AES-256 密碼保護",
        }

    if operation == "resize":
        out_path = _unique_output_path(dest_root, display_stem, suffix, ".pdf", source_path=src_path)
        target_size = str(options.get("target_size") or "a4").lower()
        orientation = str(options.get("orientation") or "auto").lower()
        margin_mm = float(options.get("margin_mm", 0.0) or 0.0)
        res = normalize_page_sizes(
            src_path,
            out_path,
            target_size=target_size,
            orientation=orientation,
            margin_mm=margin_mm,
        )
        out_bytes = int(res.get("size_bytes") or out_path.stat().st_size)
        size_lbl = _SIZE_LABELS.get(target_size, target_size.upper())
        return {
            "output_path": str(out_path),
            "output_name": out_path.name,
            "input_bytes": input_bytes,
            "output_bytes": out_bytes,
            "detail": f"統一為 {size_lbl}（{res.get('affected_pages', 0)} 頁）",
        }

    if operation == "to_images":
        fmt = str(options.get("format") or "png").lower()
        dpi = int(options.get("dpi", 150) or 150)
        img_folder = _unique_output_dir(dest_root, display_stem, suffix)
        try:
            res = pdf_to_images(
                src_path,
                img_folder,
                fmt=fmt,
                dpi=dpi,
                base_name=_sanitize_name(display_stem, "page"),
                progress=progress and (lambda done, pages: progress(done, min(pages, int(done * pages) + 1), pages)),
            )
        except OperationCancelled:
            shutil.rmtree(img_folder, ignore_errors=True)  # Never leave half of the pages behind.
            raise
        files = [Path(f) for f in res.get("files", [])]
        out_bytes = sum(f.stat().st_size for f in files if f.exists())
        return {
            "output_path": str(img_folder),
            "output_name": img_folder.name,
            "input_bytes": input_bytes,
            "output_bytes": out_bytes,
            "detail": f"已匯出 {len(files)} 張 {fmt.upper()}（{dpi} DPI）",
            "is_dir": True,
        }

    raise PDFEngineError(f"不支援的批次作業：{operation}")


def process_batch_pipeline_file(
    src_path: Path,
    dest_root: Path,
    *,
    steps: list[tuple[str, dict[str, Any]]],
    suffix: str,
    display_stem: str,
    scratch_dir: Path,
    wm_image_path: Optional[Path] = None,
    progress: Optional[Callable[[float, int, int], None]] = None,
) -> dict[str, Any]:
    """Execute one or more batch operations sequentially on a single PDF or picture."""
    if is_batch_image(src_path) and not {op for op, _ in steps} <= PICTURE_OPERATIONS:
        # Every other operation works on pages, so the picture becomes a PDF first.
        work = Path(tempfile.mkdtemp(prefix="img_", dir=str(scratch_dir)))
        try:
            page = work / "picture.pdf"
            page.write_bytes(image_to_pdf_bytes(src_path, "fit", quality=93))
            rest = [step for step in steps if step[0] != "unlock"]
            if not rest:
                raise PDFEngineError("圖片沒有密碼保護，不需要解除。")
            result = process_batch_pipeline_file(
                page, dest_root, steps=rest, suffix=suffix, display_stem=display_stem,
                scratch_dir=scratch_dir, wm_image_path=wm_image_path, progress=progress)
            return {**result, "input_bytes": src_path.stat().st_size}
        finally:
            shutil.rmtree(work, ignore_errors=True)
    if src_path.suffix.lower() == ".pdf" and not is_writable_pdf(src_path):
        # Repaired as when it is opened. The original stays as it is.
        work = Path(tempfile.mkdtemp(prefix="fix_", dir=str(scratch_dir)))
        try:
            copy = work / src_path.name
            shutil.copyfile(src_path, copy)
            if ensure_pdfium_readable(copy):
                result = process_batch_pipeline_file(
                    copy, dest_root, steps=steps, suffix=suffix, display_stem=display_stem,
                    scratch_dir=scratch_dir, wm_image_path=wm_image_path, progress=progress)
                return {**result, "input_bytes": src_path.stat().st_size}
        finally:
            shutil.rmtree(work, ignore_errors=True)
    if len(steps) == 1:
        op, opts = steps[0]
        return process_single_batch_file(
            src_path,
            dest_root,
            operation=op,
            options=opts,
            suffix=suffix,
            display_stem=display_stem,
            scratch_dir=scratch_dir,
            wm_image_path=wm_image_path if op == "watermark" else None,
            progress=progress,
        )

    input_bytes = src_path.stat().st_size if src_path.exists() else 0
    stage_dir = Path(tempfile.mkdtemp(prefix="pipe_", dir=str(scratch_dir)))
    current_src = src_path
    details: list[str] = []
    try:
        for idx, (op, opts) in enumerate(steps):
            is_last = idx == len(steps) - 1
            if progress:
                progress(idx / len(steps), 0, 0)  # Also lets a stop take effect between two steps.
            res = process_single_batch_file(
                current_src,
                dest_root if is_last else stage_dir,
                operation=op,
                options=opts,
                suffix=suffix if is_last else f"_step{idx + 1}",
                display_stem=display_stem,
                scratch_dir=scratch_dir,
                wm_image_path=wm_image_path if op == "watermark" else None,
                progress=progress and (
                    lambda done, page, pages, before=idx: progress((before + done) / len(steps), page, pages)),
            )
            details.append(str(res.get("detail") or PIPELINE_SHORT_LABELS.get(op, op)))
            if is_last:
                return {
                    **res,
                    "input_bytes": input_bytes,
                    "detail": " → ".join(details),
                }
            current_src = Path(res["output_path"])
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)

    raise PDFEngineError("批次串接步驟為空。")


def add_to_folder(folder: str | Path, files: Sequence[Path]) -> Path:
    """Put files into a folder that exists. Those with a name that is taken get a number."""
    folder = Path(folder)
    if not folder.is_dir():
        raise PDFEngineError("找不到要存放的資料夾。")
    made: list[Path] = []
    try:
        for file in files:
            target, number = folder / file.name, 2
            while target.exists():
                target, number = folder / f"{file.stem} ({number}){file.suffix}", number + 1
            made.append(target)
            shutil.copyfile(file, target)
    except OSError as exc:
        for target in made:
            target.unlink(missing_ok=True)
        raise PDFEngineError(f"無法存到這個資料夾：{exc.strerror or exc}") from exc
    return folder


def fill_new_folder(parent: str | Path, name: str, write: Callable[[Path], None]) -> Path:
    """Make a folder of its own for several results, so that nothing is replaced. A failed one is taken away again."""
    parent = Path(parent)
    if not parent.is_dir():
        raise PDFEngineError("找不到要存放的資料夾。")
    target, number = parent / name, 2
    while target.exists():
        target, number = parent / f"{name} ({number})", number + 1
    try:
        target.mkdir()
        write(target)
    except Exception as exc:
        shutil.rmtree(target, ignore_errors=True)
        if isinstance(exc, OSError):
            raise PDFEngineError(f"無法存到這個資料夾：{exc.strerror or exc}") from exc
        raise
    return target


class BatchManager:
    """Thread-safe queue and background job runner for FoldPDF's Batch Processing Center."""

    def __init__(self, work_dir: Path, export_dir: Path, register_download: Callable[[Path, str, str], str]):
        self.work_dir = Path(work_dir)
        self.upload_dir = self.work_dir / "batch_uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.export_dir = Path(export_dir)
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self._register_download = register_download
        self._scans = Recent(400, 60 * 1024 * 1024)  # What the preview of a scan already found out
        self._lock = threading.RLock()
        self._queue: list[dict[str, Any]] = []
        self._jobs: dict[str, dict[str, Any]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_job_id: Optional[str] = None

    def get_queue(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "id": item["id"],
                    "name": item["name"],
                    "source_dir": item["source_dir"],
                    "subfolder": item["subfolder"],
                    "size_bytes": item["size_bytes"],
                    "page_count": item["page_count"],
                    "encrypted": item["encrypted"],
                    "kind": item["kind"],
                }
                for item in self._queue
            ]

    @staticmethod
    def _probe(path: Path) -> dict[str, Any]:
        if is_batch_image(path):
            try:
                with Image.open(path) as image:
                    return {"page_count": getattr(image, "n_frames", 1) if image.format == "TIFF" else 1,
                            "encrypted": False, "kind": "image"}
            except Exception:
                return {"page_count": None, "encrypted": False, "kind": "image"}
        pages, encrypted = _probe_pdf_meta(path)
        return {"page_count": pages, "encrypted": encrypted, "kind": "pdf"}

    def _picture_page(self, source: Any, name: str) -> io.BytesIO:
        """Pictures are previewed as one page, through the same renderer as every PDF."""
        with tempfile.TemporaryDirectory(dir=str(self.work_dir)) as folder:
            copy = Path(folder) / f"picture{Path(name).suffix.lower()}"
            with open(copy, "wb") as out:
                shutil.copyfileobj(source, out)
            return io.BytesIO(image_to_pdf_bytes(copy, "fit", quality=90))

    def _scan_preview(self, path: Path, page: int, folder: Path, scan: dict[str, Any], mono: Optional[dict[str, Any]]):
        """Adds what was found on the page to the usual picture and size."""
        key = str(path), path.stat().st_mtime_ns, page
        if is_batch_image(path):
            made, found = scan_page(self._scans, key, path, folder, _scan_options(scan))
            done = folder / "shown.pdf"
            with open(made, "rb") as picture:
                done.write_bytes(self._picture_page(picture, made.name).getvalue())
        else:
            single = folder / "page.pdf"
            with pikepdf.open(path) as pdf, pikepdf.new() as one:
                one.pages.append(pdf.pages[page - 1])
                one.save(single)
            done, found = scan_page(self._scans, key, single, folder, _scan_options(scan))
            page = 1
        if not mono:
            return *render_batch_preview(io.BytesIO(done.read_bytes()), page - 1), found
        validate_batch_request("mono", mono)
        return *render_batch_preview(preview_page_as_mono(done, page - 1, _mono_options(mono)), 0), found

    def preview(self, item_id: str, page: int, *, thumbnail: bool = False, job_id: str = "",
                mono: Optional[dict[str, Any]] = None, scan: Optional[dict[str, Any]] = None):
        """Resolve queue IDs locally. Do not accept arbitrary paths or activate reader tabs."""
        with self._lock:
            item = next((it for it in self._queue if it["id"] == item_id), None)
            if not item:
                raise PDFEngineError("檔案已移出批次清單。")
            if not job_id:
                if item["encrypted"]:
                    raise PasswordRequiredError("受密碼保護，請勾選「1 解除密碼」或先解鎖。")
                if not item["page_count"] or not 1 <= page <= item["page_count"]:
                    raise PDFEngineError("無法預覽此頁。")
            elif page < 1:
                raise PDFEngineError("無法預覽此頁。")
            path = Path(item["path"])
            archive = None
            if job_id:
                job = self._jobs.get(job_id)
                has_pdf_result = bool(job.get("has_pdf_result", job["operation"] not in ("protect", "to_images"))) if job else False
                if not job or job["status"] == "running" or not has_pdf_result:
                    raise PDFEngineError("此項目沒有可預覽的輸出 PDF。")
                row = next((it for it in job["items"] if it["id"] == item_id and it["status"] == "done"), None)
                if not row:
                    raise PDFEngineError("這份 PDF 尚未完成處理。")
                path = Path(row["output_path"])
                if not job["output_dir"]:
                    archive, _ = self.get_job_zip(job_id)
        try:
            if archive:
                # PDFium needs random access. Spool only this result, never the whole ZIP.
                with zipfile.ZipFile(archive) as zf, zf.open(row["output_name"]) as src, tempfile.TemporaryFile() as tmp:
                    if is_batch_image(path):
                        return render_batch_preview(self._picture_page(src, path.name), page - 1)
                    shutil.copyfileobj(src, tmp)
                    tmp.seek(0)
                    return render_batch_preview(tmp, page - 1)
            if scan and not job_id:
                validate_batch_request("scan", scan)
                with tempfile.TemporaryDirectory(dir=str(self.work_dir)) as folder:
                    return self._scan_preview(path, page, Path(folder), scan, mono)
            if mono and not job_id:
                validate_batch_request("mono", mono)
                if not is_batch_image(path):
                    return render_batch_preview(preview_page_as_mono(path, page - 1, _mono_options(mono)), 0)
                with tempfile.TemporaryDirectory(dir=str(self.work_dir)) as folder:
                    made = convert_image_to_mono(path, Path(folder) / "mono", **_mono_options(mono))
                    with open(made, "rb") as picture:
                        shown, width, height = render_batch_preview(self._picture_page(picture, made.name), page - 1)
                    # A coarse picture was enlarged. The page keeps the size that every other step works with.
                    with Image.open(path) as before, Image.open(made) as after:
                        factor = max(before.size) / max(after.size)
                    return shown, width * factor, height * factor
            if is_batch_image(path):
                with open(path, "rb") as picture:
                    return render_batch_preview(self._picture_page(picture, path.name), page - 1, thumbnail=thumbnail)
            return render_batch_preview(path, page - 1, thumbnail=thumbnail)
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            raise PDFEngineError("檔案已移動或無法讀取，請重新加入或重新執行批次。") from exc

    def add_paths(
        self,
        paths: Optional[list[str | Path]] = None,
        *,
        folder: Optional[str | Path] = None,
        recursive: bool = False,
        images: bool = False,
    ) -> dict[str, Any]:
        # Files found below a chosen folder remember where, so the results keep the same subfolders.
        candidates: list[tuple[Path, str]] = []

        def add_folder(root: Path) -> None:
            for found in collect_pdfs_from_folder(root, recursive=recursive, images=images):
                candidates.append((found, _clean_subfolder(found.parent.relative_to(root).as_posix())))

        if folder:
            add_folder(Path(folder))
        for raw in paths or []:
            p = Path(raw)
            if p.is_dir():
                add_folder(p)
            elif p.is_file() and (p.suffix.lower() == ".pdf" or is_batch_image(p)):
                candidates.append((p, ""))

        added = 0
        skipped_dup = 0
        with self._lock:
            existing = {item["resolved_path"] for item in self._queue}
            for p, subfolder in candidates:
                try:
                    resolved = str(p.resolve())
                except Exception:
                    resolved = str(p)
                if resolved in existing:
                    skipped_dup += 1
                    continue
                self._queue.append(
                    {
                        "id": uuid.uuid4().hex[:10],
                        "path": str(p),
                        "resolved_path": resolved,
                        "name": p.name,
                        "source_dir": p.parent.name or str(p.parent),
                        "subfolder": subfolder,
                        "size_bytes": p.stat().st_size,
                        **self._probe(p),
                        "uploaded": False,
                    }
                )
                existing.add(resolved)
                added += 1
        return {
            "added": added,
            "skipped_duplicates": skipped_dup,
            "queue": self.get_queue(),
        }

    def add_uploaded_files(self, files: list[dict[str, Any]]) -> dict[str, Any]:
        added = 0
        with self._lock:
            for entry in files:
                orig_name = Path(str(entry.get("name") or "file.pdf")).name
                extension = Path(orig_name).suffix.lower()
                if extension != ".pdf" and extension not in IMAGE_EXTS:
                    continue
                data = entry.get("data")
                if not isinstance(data, (bytes, bytearray)):
                    b64 = str(entry.get("base64") or "")
                    if not b64:
                        continue
                    data = base64.b64decode(b64)
                uid = uuid.uuid4().hex[:10]
                stored = self.upload_dir / f"{uid}_{_sanitize_name(Path(orig_name).stem)}{extension}"
                stored.write_bytes(data)
                self._queue.append(
                    {
                        "id": uid,
                        "path": str(stored),
                        "resolved_path": str(stored.resolve()),
                        "name": orig_name,
                        "source_dir": str(entry.get("source_dir") or "本機檔案"),
                        "subfolder": _clean_subfolder(entry.get("subfolder")),
                        "size_bytes": len(data),
                        **self._probe(stored),
                        "uploaded": True,
                    }
                )
                added += 1
        return {"added": added, "queue": self.get_queue()}

    def remove_item(self, item_id: str) -> list[dict[str, Any]]:
        with self._lock:
            kept: list[dict[str, Any]] = []
            for item in self._queue:
                if item["id"] == item_id:
                    if item.get("uploaded"):
                        try:
                            Path(item["path"]).unlink(missing_ok=True)
                        except Exception:
                            pass
                else:
                    kept.append(item)
            self._queue = kept
        return self.get_queue()

    def clear_queue(self) -> list[dict[str, Any]]:
        with self._lock:
            for item in self._queue:
                if item.get("uploaded"):
                    try:
                        Path(item["path"]).unlink(missing_ok=True)
                    except Exception:
                        pass
            self._queue = []
        return []

    def start_job(
        self,
        *,
        operation: str = "",
        options: Optional[dict[str, Any]] = None,
        steps: Optional[list[dict[str, Any]]] = None,
        output_dir: str = "",
        suffix: Optional[str] = None,
        item_ids: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        normalized_steps = normalize_batch_steps(operation, options, steps)
        operations = [op for op, _ in normalized_steps]
        if len(normalized_steps) == 1:
            eff_operation = operations[0]
            op_label = BATCH_OPERATIONS[eff_operation]["label"]
            default_suffix = BATCH_OPERATIONS[eff_operation]["default_suffix"]
        else:
            eff_operation = "pipeline"
            op_label = "批次串接（" + " → ".join(PIPELINE_SHORT_LABELS.get(op, op) for op in operations) + "）"
            default_suffix = "_批次處理"
        has_pdf_result = not any(op in ("protect", "to_images") for op in operations)

        with self._lock:
            if self._active_job_id:
                active = self._jobs.get(self._active_job_id)
                if active and active.get("status") == "running":
                    raise PDFEngineError("已有批次作業正在執行中，請稍候或先中止目前作業。")
            selected = list(self._queue)
            if item_ids:
                want = set(item_ids)
                selected = [it for it in selected if it["id"] in want]
            if not selected:
                raise PDFEngineError("批次清單目前是空的，請先加入 PDF、圖片或資料夾。")

            job_id = uuid.uuid4().hex[:10]
            eff_suffix = default_suffix if suffix is None else str(suffix).strip()
            clean_out_dir = str(output_dir or "").strip()
            if clean_out_dir:
                out_dir_path = Path(clean_out_dir)
                out_dir_path.mkdir(parents=True, exist_ok=True)
                clean_out_dir = str(out_dir_path.resolve())

            job_items = [
                {
                    "id": it["id"],
                    "name": it["name"],
                    "source_path": it["path"],
                    "subfolder": it["subfolder"],
                    "size_bytes": it["size_bytes"],
                    "page_count": it["page_count"],
                    "status": "queued",
                    "detail": "等待處理",
                    "output_name": "",
                    "output_path": "",
                    "output_bytes": 0,
                }
                for it in selected
            ]
            job = {
                "job_id": job_id,
                "operation": eff_operation,
                "operations": operations,
                "operation_label": op_label,
                "has_pdf_result": has_pdf_result,
                "suffix": eff_suffix,
                "output_dir": clean_out_dir,
                "status": "running",
                "total": len(job_items),
                "completed": 0,
                "succeeded": 0,
                "failed": 0,
                "cancelled_count": 0,
                "percent": 0,
                "current_file": "",
                "current_page": 0,
                "current_pages": 0,
                "packing": False,
                "total_input_bytes": sum(int(it["size_bytes"]) for it in job_items),
                "total_output_bytes": 0,
                "download_url": "",
                "zip_filename": "",
                "_zip_path": "",
                "error": "",
                "started_at": time.time(),
                "finished_at": None,
                "items": job_items,
            }
            self._jobs[job_id] = job
            cancel_ev = threading.Event()
            self._cancel_events[job_id] = cancel_ev
            self._active_job_id = job_id

        worker = threading.Thread(
            target=self._run_job_worker,
            args=(job_id, normalized_steps, clean_out_dir, eff_suffix, cancel_ev),
            daemon=True,
            name=f"foldpdf-batch-{job_id}",
        )
        worker.start()
        return self.get_job(job_id)

    def _run_job_worker(
        self,
        job_id: str,
        steps: list[tuple[str, dict[str, Any]]],
        output_dir: str,
        suffix: str,
        cancel_ev: threading.Event,
    ) -> None:
        scratch = Path(tempfile.mkdtemp(prefix=f"foldpdf_batch_{job_id}_", dir=str(self.work_dir)))
        try:
            wm_image_path: Optional[Path] = None
            for step_op, step_opts in steps:
                if step_op == "watermark" and step_opts.get("image_base64"):
                    wm_image_path = scratch / "wm_image.png"
                    wm_image_path.write_bytes(base64.b64decode(str(step_opts["image_base64"])))
                    break

            dest_root = Path(output_dir) if output_dir else (scratch / "outputs")
            dest_root.mkdir(parents=True, exist_ok=True)
            produced: list[tuple[Path, bool]] = []

            with self._lock:
                items_snapshot = list(self._jobs[job_id]["items"])
                total = len(items_snapshot)

            for idx, item in enumerate(items_snapshot):
                if cancel_ev.is_set():
                    with self._lock:
                        for rest in self._jobs[job_id]["items"][idx:]:
                            rest["status"] = "cancelled"
                            rest["detail"] = "已中止"
                            self._jobs[job_id]["cancelled_count"] += 1
                    break

                with self._lock:
                    row = self._jobs[job_id]["items"][idx]
                    row["status"] = "running"
                    row["detail"] = "處理中…"
                    self._jobs[job_id].update(current_file=row["name"], current_page=0, current_pages=0)

                def report(done: float, page: int, pages: int, row=row, before=idx) -> None:
                    if cancel_ev.is_set():
                        raise OperationCancelled()
                    with self._lock:
                        row["detail"] = f"處理中：第 {page} / {pages} 頁" if pages else "處理中…"
                        self._jobs[job_id].update(
                            current_page=page, current_pages=pages, percent=int((before + done) / total * 100))

                src_path = Path(item["source_path"])
                display_stem = Path(item["name"]).stem
                target_dir = dest_root / item["subfolder"] if item["subfolder"] else dest_root
                new_folder = not target_dir.exists()
                stopped = False
                try:
                    target_dir.mkdir(parents=True, exist_ok=True)
                    res = process_batch_pipeline_file(
                        src_path,
                        target_dir,
                        steps=steps,
                        suffix=suffix,
                        display_stem=display_stem,
                        scratch_dir=scratch,
                        wm_image_path=wm_image_path,
                        progress=report,
                    )
                    out_p = Path(res["output_path"])
                    produced.append((out_p, bool(res.get("is_dir"))))
                    with self._lock:
                        row = self._jobs[job_id]["items"][idx]
                        row["status"] = "done"
                        row["detail"] = res["detail"]
                        row["output_name"] = out_p.relative_to(dest_root).as_posix()
                        row["output_path"] = res["output_path"]
                        row["output_bytes"] = int(res["output_bytes"])
                        self._jobs[job_id]["succeeded"] += 1
                        self._jobs[job_id]["total_output_bytes"] += int(res["output_bytes"])
                except OperationCancelled:
                    stopped = True
                    if new_folder and not any(target_dir.iterdir()):
                        target_dir.rmdir()
                    with self._lock:
                        row = self._jobs[job_id]["items"][idx]
                        row["status"] = "cancelled"
                        row["detail"] = "已中止"
                        self._jobs[job_id]["cancelled_count"] += 1
                except PasswordRequiredError as exc:
                    with self._lock:
                        row = self._jobs[job_id]["items"][idx]
                        row["status"] = "error"
                        row["detail"] = f"受密碼保護無法處理：{exc}"
                        self._jobs[job_id]["failed"] += 1
                except Exception as exc:
                    with self._lock:
                        row = self._jobs[job_id]["items"][idx]
                        row["status"] = "error"
                        row["detail"] = str(exc) or "處理失敗"
                        self._jobs[job_id]["failed"] += 1
                finally:
                    if not stopped:
                        with self._lock:
                            self._jobs[job_id]["completed"] += 1
                            self._jobs[job_id]["percent"] = int(round((self._jobs[job_id]["completed"] / max(1, total)) * 100))

            download_url = ""
            zip_filename = ""
            zip_path_str = ""
            if produced and not output_dir:
                with self._lock:
                    self._jobs[job_id]["packing"] = True
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                if len(steps) == 1:
                    only_op = steps[0][0]
                    op_short = BATCH_OPERATIONS[only_op]["default_suffix"].lstrip("_") or only_op
                else:
                    op_short = "多步驟"
                zip_filename = f"FoldPDF_批次_{op_short}_{stamp}.zip"
                zip_path = self.export_dir / f"batch_{job_id}_{uuid.uuid4().hex[:6]}.zip"
                with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    for out_p, is_dir in produced:
                        if is_dir and out_p.is_dir():
                            for child in sorted(out_p.rglob("*")):
                                if child.is_file():
                                    arc = str(child.relative_to(dest_root)).replace("\\", "/")
                                    zf.write(child, arcname=arc)
                        elif out_p.is_file():
                            zf.write(out_p, arcname=out_p.relative_to(dest_root).as_posix())
                zip_path_str = str(zip_path)
                download_url = self._register_download(zip_path, zip_filename, "application/zip")

            with self._lock:
                job = self._jobs[job_id]
                job["current_file"] = ""
                job["packing"] = False
                job["download_url"] = download_url
                job["zip_filename"] = zip_filename
                job["_zip_path"] = zip_path_str
                job["finished_at"] = time.time()
                if job["cancelled_count"]:
                    job["status"] = "cancelled"
                elif job["succeeded"] == 0 and job["failed"] > 0:
                    job["status"] = "failed"
                else:
                    job["status"] = "completed"
                job["percent"] = 100 if job["status"] in ("completed", "failed") else job["percent"]
        except Exception as exc:
            with self._lock:
                job = self._jobs[job_id]
                job["packing"] = False
                job["status"] = "failed"
                job["error"] = str(exc)
                job["finished_at"] = time.time()
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise PDFEngineError("找不到指定的批次處理作業。")
            return {
                **{k: v for k, v in job.items() if k != "items" and not k.startswith("_")},
                "items": [
                    {
                        "id": it["id"],
                        "name": it["name"],
                        "size_bytes": it["size_bytes"],
                        "page_count": it["page_count"],
                        "status": it["status"],
                        "detail": it["detail"],
                        "output_name": it["output_name"],
                        "output_bytes": it["output_bytes"],
                    }
                    for it in job["items"]
                ],
            }

    def get_job_zip(self, job_id: str) -> tuple[Path, str]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or not job.get("_zip_path"):
                raise PDFEngineError("此批次作業沒有可下載的結果壓縮包。")
            p = Path(job["_zip_path"])
            if not p.is_file():
                raise PDFEngineError("結果壓縮包已不存在，請重新執行批次處理。")
            return p, str(job.get("zip_filename") or "FoldPDF_批次結果.zip")

    def save_results(self, job_id: str, folder: str | Path) -> Path:
        """Write the finished files into a new folder, with their subfolders and without a ZIP to unpack."""
        archive, name = self.get_job_zip(job_id)

        def unpack(target: Path) -> None:
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(target)

        return fill_new_folder(folder, Path(name).stem, unpack)

    def get_active_job(self) -> Optional[dict[str, Any]]:
        with self._lock:
            if not self._active_job_id or self._active_job_id not in self._jobs:
                return None
            return self.get_job(self._active_job_id)

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            ev = self._cancel_events.get(job_id)
            if not ev:
                raise PDFEngineError("找不到指定的批次處理作業。")
            ev.set()
        return self.get_job(job_id)

    def cleanup(self) -> None:
        with self._lock:
            for ev in self._cancel_events.values():
                ev.set()
            self._queue.clear()
        shutil.rmtree(self.upload_dir, ignore_errors=True)
