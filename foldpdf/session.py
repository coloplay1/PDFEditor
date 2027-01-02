"""Non-destructive document editing session and batch merge queue for FoldPDF."""

from __future__ import annotations

import copy
import os
import shutil
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import pikepdf

from .form_fields import field_names, rename_taken
from .office_converter import convert_office_to_pdf, is_office_file
from .protection import DocumentLockedError, copy_original, is_owner_password, read_protection, write_saved
from .temp_cleanup import make_owned_temp_dir
from .pdf_engine import (
    IMAGE_EXTS,
    SUPPORTED_MERGE_EXTS,
    PDFEngineError,
    assemble_document,
    classify_file,
    ensure_pdfium_readable,
    image_to_pdf_bytes,
    inspect_pdf,
    natural_sort_key,
    image_preview_png,
    render_blank_page_png,
    render_page_fitted,
    render_page_png,
)


def _expand_paths(paths: Sequence[str | Path], recursive: bool = False) -> list[Path]:
    """Expand files and directories into supported mergeable file paths."""
    expanded: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            if p.suffix.lower() in SUPPORTED_MERGE_EXTS:
                expanded.append(p)
        elif p.is_dir():
            iterator = p.rglob("*") if recursive else p.iterdir()
            children = [
                c for c in iterator if c.is_file() and c.suffix.lower() in SUPPORTED_MERGE_EXTS
            ]
            children.sort(key=lambda item: natural_sort_key(item.name))
            expanded.extend(children)
    return expanded


class DocumentSession:
    """Tracks the currently open PDF, virtual page plan, undo/redo history, and render cache."""

    MAX_HISTORY = 40
    MAX_RENDER_CACHE = 80
    MAX_RENDER_BYTES = 64 * 1024 * 1024

    def __init__(self, work_dir: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._owns_work_dir = work_dir is None
        self.work_dir = work_dir or make_owned_temp_dir("foldpdf_session_")
        self.work_dir.mkdir(parents=True, exist_ok=True)

        self.revision = 0
        self.recovery_id = uuid.uuid4().hex
        self.private_source = False
        self.doc_name: str = ""
        self.origin_path: str = ""
        self.ocr_source_path = ""
        self.untitled = False
        self.origin_stamp = None
        self.converted: Optional[dict[str, str]] = None  # The picture or Office file this PDF was made from
        self.save_stamp = None
        self.protection: dict[str, Any] = {}  # What the file that was opened says about changes and signatures
        self.original: Optional[Path] = None  # A copy of that file, untouched, while it is protected or signed
        self.no_dates = False  # The user has removed all details of the document
        self.signature_told = False  # That it does not hold for what has been saved
        self._steps = 0
        self.sources: dict[str, Path] = {}
        self.source_passwords: dict[str, str] = {}
        self.pages: list[dict[str, Any]] = []
        self.bookmarks: list[dict[str, Any]] = []
        self._bookmarks_modified: bool = False
        self.dirty: bool = False
        self._clean_layout = None
        self._history: list[dict[str, Any]] = []
        self._history_index: int = -1
        self._history_trimmed: bool = False
        self._render_cache: OrderedDict[tuple[str, float, int], bytes] = OrderedDict()

    @property
    def max_history(self) -> int:
        return self.MAX_HISTORY

    @property
    def max_render_cache(self) -> int:
        return self.MAX_RENDER_CACHE

    @property
    def max_render_bytes(self) -> int:
        return self.MAX_RENDER_BYTES

    def apply_limits(
        self,
        *,
        max_history: Optional[int] = None,
        max_render_cache: Optional[int] = None,
        max_render_bytes: Optional[int] = None,
    ) -> None:
        with self._lock:
            if max_history is not None:
                self.MAX_HISTORY = max(1, int(max_history))
                while len(self._history) > self.MAX_HISTORY + 1:
                    if self._history_index > 0:
                        self._history.pop(0)
                        self._history_index -= 1
                        self._history_trimmed = True
                    else:
                        self._history.pop()
            if max_render_cache is not None:
                self.MAX_RENDER_CACHE = max(1, int(max_render_cache))
            if max_render_bytes is not None:
                self.MAX_RENDER_BYTES = max(1024 * 1024, int(max_render_bytes))
            size = sum(map(len, self._render_cache.values()))
            while (
                len(self._render_cache) > self.MAX_RENDER_CACHE
                or size > self.MAX_RENDER_BYTES
            ):
                size -= len(self._render_cache.popitem(last=False)[1])

    def cache_stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "items": len(self._render_cache),
                "bytes": sum(map(len, self._render_cache.values())),
            }

    def release_previews(self) -> None:
        with self._lock:
            self._render_cache.clear()
            # A render already outside the lock must not refill a released cache.
            self._render_cache = OrderedDict()

    def close(self) -> None:
        with self._lock:
            self.release_previews()
            if self._owns_work_dir:
                shutil.rmtree(self.work_dir, ignore_errors=True)

    def _clear_doc_state(self) -> None:
        self.revision += 1
        self.private_source = False
        self.doc_name = ""
        self.origin_path = ""
        self.ocr_source_path = ""
        self.untitled = False
        self.origin_stamp = None
        self.converted = None
        self.save_stamp = None
        if self.original:
            try:
                self.original.unlink(missing_ok=True)
            except OSError:
                pass  # As below
        self.protection, self.original, self.no_dates, self.signature_told = {}, None, False, False
        # Only discard copies registered by this session, never the source PDF.
        for sid, path in self.sources.items():
            if path == self.work_dir / f"src_{sid}.pdf":
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass  # A concurrent Windows reader may still hold this file.
        self.sources.clear()
        self.source_passwords.clear()
        self.pages.clear()
        self.bookmarks.clear()
        self._bookmarks_modified = False
        self.dirty = False
        self._clean_layout = None
        self._history.clear()
        self._history_index = -1
        self._history_trimmed = False
        self.release_previews()

    def _anchor_bookmarks(self, raw: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        total = len(self.pages)
        anchored: list[dict[str, Any]] = []
        if total <= 0:
            return anchored
        for bm in raw:
            title = str(bm.get("title") or "").strip()
            if not title:
                continue
            try:
                page_num = max(1, min(total, int(bm.get("page_number", 1))))
            except (TypeError, ValueError):
                page_num = 1
            try:
                level = max(0, min(3, int(bm.get("level", 0))))
            except (TypeError, ValueError):
                level = 0
            anchored.append(
                {
                    "id": str(bm.get("id") or f"bm_{uuid.uuid4().hex[:8]}"),
                    "title": title[:200],
                    "page_number": page_num,
                    "page_uid": self.pages[page_num - 1]["uid"],
                    "level": level,
                }
            )
        return anchored

    def _sync_bookmarks_to_pages(self) -> None:
        if not self.bookmarks:
            return
        total = len(self.pages)
        if total <= 0:
            self.bookmarks.clear()
            return
        uid_to_num = {p["uid"]: i + 1 for i, p in enumerate(self.pages)}
        synced: list[dict[str, Any]] = []
        for bm in self.bookmarks:
            p_uid = bm.get("page_uid")
            if p_uid:
                if p_uid not in uid_to_num:
                    continue
                bm["page_number"] = uid_to_num[p_uid]
            else:
                num = max(1, min(total, int(bm.get("page_number", 1))))
                bm["page_number"] = num
                bm["page_uid"] = self.pages[num - 1]["uid"]
            synced.append(bm)
        self.bookmarks = synced

    def _layout(self):
        # Immutable page IDs + bookmark state distinguish different document states cleanly.
        return (
            tuple((p["uid"], p["rotation"]) for p in self.pages),
            tuple((b["title"], b["page_number"], b["level"]) for b in self.bookmarks),
        )

    def _remember_clean_layout(self):
        if not self.dirty:
            self._clean_layout = self._layout()

    @staticmethod
    def _now_label() -> str:
        return time.strftime("%H:%M:%S")

    def _init_history(self, label: str = "開啟文件", detail: str = "") -> None:
        self._history = [
            {
                "pages": copy.deepcopy(self.pages),
                "bookmarks": copy.deepcopy(self.bookmarks),
                "bookmarks_modified": self._bookmarks_modified,
                "label": label,
                "detail": detail or f"共 {len(self.pages)} 頁",
                "time": self._now_label(),
                "step": self._next_step(),
            }
        ]
        self._history_index = 0
        self._history_trimmed = False

    def _next_step(self) -> int:
        """Counts up for the whole life of the document, so what is drawn on it can be put in order with its steps."""
        self._steps += 1
        return self._steps

    def _prepare_history(self) -> None:
        self._remember_clean_layout()
        if not self._history and self.pages:
            self._init_history()
        self.revision += 1

    def _commit_history(self, label: str, detail: str = "") -> None:
        if self._history_index >= 0:
            del self._history[self._history_index + 1 :]
        self._history.append(
            {
                "pages": copy.deepcopy(self.pages),
                "bookmarks": copy.deepcopy(self.bookmarks),
                "bookmarks_modified": self._bookmarks_modified,
                "label": label,
                "detail": detail,
                "time": self._now_label(),
                "no_dates": self.no_dates,
                "step": self._next_step(),
            }
        )
        while len(self._history) > self.max_history + 1:
            self._history.pop(0)
            self._history_trimmed = True
        self._history_index = len(self._history) - 1

    def _register_source_pdf(self, path: Path, password: str = "", *,
                             image_page_mode: str = "a4", replace: bool = False) -> tuple[str, dict[str, Any]]:
        src_id = uuid.uuid4().hex[:10]
        local_copy = self.work_dir / f"src_{src_id}.pdf"
        kind = classify_file(path)
        repaired = False
        try:
            if kind == "pdf":
                shutil.copyfile(path, local_copy)
            elif kind == "image":
                local_copy.write_bytes(image_to_pdf_bytes(path, page_mode=image_page_mode))
            elif kind == "office":
                convert_office_to_pdf(path, local_copy)
            else:
                raise PDFEngineError(f"不支援開啟此檔案格式：{path.suffix or '(無副檔名)'}")
            info = inspect_pdf(local_copy, password=password)
            if kind == "pdf":
                repaired = ensure_pdfium_readable(local_copy, password=password)
                if repaired and not info["page_count"]:
                    info = inspect_pdf(local_copy)
                elif repaired:
                    info["size_bytes"] = local_copy.stat().st_size
            if not info["page_count"]:
                raise PDFEngineError("這份 PDF 裡找不到任何頁面，檔案可能已經損壞。")
        except Exception:
            local_copy.unlink(missing_ok=True)
            raise
        if replace:
            self._clear_doc_state()
        self.private_source |= bool(info.get("is_encrypted") or password)
        self.sources[src_id] = local_copy
        if password and not repaired:
            self.source_passwords[src_id] = password
        return src_id, info

    def open_path(self, path: str | Path, password: str = "", display_name: Optional[str] = None) -> dict[str, Any]:
        p = Path(path)
        if not p.is_file():
            raise PDFEngineError(f"找不到檔案：{display_name or p.name}")
        with self._lock:
            stamp = self.file_stamp(p) if not display_name else None
            tmp_id, info = self._register_source_pdf(p, password=password, replace=True)
            # The open-time stamp identifies an unlocked tab, never a Ctrl+S destination.
            self.origin_stamp = stamp
            self.doc_name = display_name or (p.stem + ".pdf")
            self.origin_path = str(p.resolve()) if not display_name else ""
            kind = classify_file(p)
            self.converted = {"kind": kind, "name": p.name} if kind != "pdf" else None
            if kind == "pdf":
                self._read_protection(p, password)
            for page_info in info["pages"]:
                self.pages.append(
                    {
                        "uid": uuid.uuid4().hex[:10],
                        "source_id": tmp_id,
                        "page_index": page_info["index"],
                        "rotation": 0,
                        "is_blank": False,
                        "width": page_info["width"],
                        "height": page_info["height"],
                    }
                )
            self.bookmarks = self._anchor_bookmarks(info.get("bookmarks") or [])
            self._init_history("開啟文件", f"共 {len(self.pages)} 頁")
            return self.get_state()

    def _read_protection(self, path: Path, password: str) -> None:
        found = read_protection(path, password)
        if not found["encrypted"] and not found["signatures"]:
            return
        self.original = self.work_dir / f"original_{uuid.uuid4().hex[:10]}.pdf"
        shutil.copyfile(path, self.original)
        self.protection = {**found, "password": password}

    def allows(self, change: str) -> bool:
        """Whether the author lets this be done: modify, annotate, form or assemble (the pages and bookmarks)."""
        with self._lock:
            return not self.protection or self.protection["owner"] or self.protection["allow"][change]

    def require(self, change: str) -> None:
        if not self.allows(change):
            raise DocumentLockedError(name=self.doc_name)

    def unlock(self, password: str) -> bool:
        """Take the password of the author. Its limits stay in what is saved."""
        with self._lock:
            if self.allows("modify"):
                return True
            if not is_owner_password(self.original, password):
                return False
            self.protection["owner"] = True
            self.revision += 1
            return True

    def write_for_saving(self, assembled: Optional[Path], target: Path, *, changed: bool) -> None:
        """The document as it is saved. What was laid down for the original also holds for the changed one."""
        with self._lock:
            protection, original, stamp = self.protection, self.original, changed and not self.no_dates
        if original and not changed:
            copy_original(original, target)
        elif protection.get("encrypted"):
            write_saved(assembled, target, stamp=stamp, original=original, password=protection["password"])
        else:
            write_saved(assembled, target, stamp=stamp)

    def is_changed(self) -> bool:
        """Whether it differs from what was opened. A document that has been saved with changes still does."""
        with self._lock:
            taken_back = self.original and self._history_index == 0  # Undone up to what was opened
            return self._history_index > 0 or self._history_trimmed or (self.dirty and not taken_back)

    def open_bytes(self, data: bytes, filename: str, password: str = "") -> dict[str, Any]:
        safe_ext = Path(filename).suffix.lower() or ".pdf"
        staged = self.work_dir / f"upload_{uuid.uuid4().hex[:10]}{safe_ext}"
        try:
            staged.write_bytes(data)
            self.open_path(staged, password=password, display_name=Path(filename).stem + ".pdf")
            if self.converted:
                self.converted["name"] = Path(filename).name  # Not the name of the staged copy
            return self.get_state()
        finally:
            staged.unlink(missing_ok=True)

    def replace_with_pdf(
        self,
        pdf_path: str | Path,
        display_name: Optional[str] = None,
        *,
        history_label: str = "更新文件",
        history_detail: str = "",
        no_dates: Optional[bool] = None,
    ) -> dict[str, Any]:
        """Replace current pages with a newly processed PDF while preserving Undo history."""
        p = Path(pdf_path)
        if not p.is_file():
            raise PDFEngineError(f"找不到處理後的檔案：{p}")
        with self._lock:
            src_id, info = self._register_source_pdf(p)
            had_pages = bool(self.pages)
            if had_pages:
                self._prepare_history()
            else:
                self.revision += 1
            if no_dates is not None:
                self.no_dates = no_dates
            # The same pages with other content. What is drawn on them stays with them.
            before = self.pages if len(self.pages) == len(info["pages"]) else []
            self.pages = [
                {
                    "uid": uuid.uuid4().hex[:10],
                    "source_id": src_id,
                    "page_index": page_info["index"],
                    "rotation": 0,
                    "is_blank": False,
                    "width": page_info["width"],
                    "height": page_info["height"],
                }
                for page_info in info["pages"]
            ]
            for page, old in zip(self.pages, before):
                page.update(place=old.get("place") or old["uid"], turned=old.get("turned", 0))
            if display_name and display_name != self.doc_name:
                self.origin_path = ""
                self.origin_stamp = None
                self.save_stamp = None
                self.doc_name = display_name
            if info.get("bookmarks"):
                self.bookmarks = self._anchor_bookmarks(info["bookmarks"])
            elif self.bookmarks:
                self.bookmarks = self._anchor_bookmarks(self.bookmarks)
            self.dirty = True
            detail = history_detail or f"共 {len(self.pages)} 頁"
            if had_pages:
                self._commit_history(history_label, detail)
            else:
                self._init_history(history_label, detail)
            return self.get_state()

    def close_document(self) -> dict[str, Any]:
        with self._lock:
            self._clear_doc_state()
            return self.get_state()

    def _name_fields_apart(self, src_id: str) -> None:
        """A form that is put into another one keeps its own fields. Both can come from the same template."""
        def opened(sid: str) -> pikepdf.Pdf:
            return pikepdf.open(self.sources[sid], password=self.source_passwords.get(sid, ""))
        with opened(src_id) as pdf:
            if not field_names(pdf):
                return
            taken: set[str] = set()
            for sid in {page["source_id"] for page in self.pages if page.get("source_id")}:
                with opened(sid) as other:
                    taken |= field_names(other)
            if not rename_taken(pdf, taken):
                return
            renamed = self.sources[src_id].with_name(f"{src_id}_{uuid.uuid4().hex[:8]}.pdf")
            pdf.save(renamed, encryption=bool(pdf.is_encrypted))
        renamed.replace(self.sources[src_id])

    def insert_path(
        self,
        path: str | Path,
        *,
        at_index: Optional[int] = None,
        password: str = "",
        image_page_mode: str = "a4",
        history_label: str = "",
        history_detail: str = "",
    ) -> dict[str, Any]:
        p = Path(path)
        if not p.is_file():
            raise PDFEngineError(f"找不到要插入的檔案：{p}")
        with self._lock:
            src_id, info = self._register_source_pdf(p, password=password, image_page_mode=image_page_mode)
            self._name_fields_apart(src_id)
            new_entries = [
                {
                    "uid": uuid.uuid4().hex[:10],
                    "source_id": src_id,
                    "page_index": page_info["index"],
                    "rotation": 0,
                    "is_blank": False,
                    "width": page_info["width"],
                    "height": page_info["height"],
                }
                for page_info in info["pages"]
            ]
            had_pages = bool(self.pages)
            if had_pages:
                self._prepare_history()
            else:
                self.revision += 1
            if not self.doc_name:
                self.doc_name = p.stem + ".pdf"
            pos = len(self.pages) if at_index is None else max(0, min(int(at_index), len(self.pages)))
            self.pages[pos:pos] = new_entries
            self._sync_bookmarks_to_pages()
            self.dirty = True
            label = history_label or "插入檔案"
            detail = history_detail or f"第 {pos + 1} 頁 · 新增 {len(new_entries)} 頁"
            if had_pages:
                self._commit_history(label, detail)
            else:
                self._init_history("開啟文件", f"共 {len(self.pages)} 頁")
            return self.get_state()

    def insert_bytes(
        self,
        data: bytes,
        filename: str,
        *,
        at_index: Optional[int] = None,
        password: str = "",
        image_page_mode: str = "a4",
    ) -> dict[str, Any]:
        safe_ext = Path(filename).suffix.lower() or ".pdf"
        staged = self.work_dir / f"insert_{uuid.uuid4().hex[:10]}{safe_ext}"
        try:
            staged.write_bytes(data)
            return self.insert_path(
                staged,
                at_index=at_index,
                password=password,
                image_page_mode=image_page_mode,
                history_label="插入檔案",
                history_detail=Path(filename).name,
            )
        finally:
            staged.unlink(missing_ok=True)

    def new_blank_document(self, name: str, size: Optional[tuple[float, float]] = None) -> dict[str, Any]:
        """The initial sheet is the starting state, not an inserted page edit."""
        with self._lock:
            if self.pages:
                raise PDFEngineError("請先建立新的分頁。")
            self.doc_name = name
            self.insert_blank_page(preset="a4", size=size)
            self.untitled = True
            self.dirty = False
            self._init_history("新建空白文件", "共 1 頁")
            return self.get_state()

    def is_untouched_blank(self) -> bool:
        """A new sheet nobody has worked on. Undone work still counts, because it can be redone."""
        with self._lock:
            return self.untitled and not self.dirty and len(self.pages) == 1 and len(self._history) <= 1

    def insert_blank_page(
        self,
        *,
        at_index: Optional[int] = None,
        preset: str = "match",
        size: Optional[tuple[float, float]] = None,
    ) -> dict[str, Any]:
        with self._lock:
            pos = len(self.pages) if at_index is None else max(0, min(int(at_index), len(self.pages)))
            width, height = 595.28, 841.89
            if size:
                width, height = size
            elif preset == "a4_landscape":
                width, height = 841.89, 595.28
            elif preset == "match" and self.pages:
                ref = self.pages[max(0, min(pos - 1, len(self.pages) - 1))]
                width, height = float(ref["width"]), float(ref["height"])

            had_pages = bool(self.pages)
            if had_pages:
                self._prepare_history()
            else:
                self.revision += 1
            if not self.doc_name:
                self.doc_name = "未命名文件.pdf"
            self.pages.insert(
                pos,
                {
                    "uid": uuid.uuid4().hex[:10],
                    "source_id": "",
                    "page_index": -1,
                    "rotation": 0,
                    "is_blank": True,
                    "width": round(width, 2),
                    "height": round(height, 2),
                },
            )
            self._sync_bookmarks_to_pages()
            self.dirty = True
            if had_pages:
                self._commit_history("插入空白頁", f"第 {pos + 1} 頁 · 共 {len(self.pages)} 頁")
            else:
                self._init_history("新建空白文件", "共 1 頁")
            return self.get_state()

    def reorder_pages(self, ordered_uids: Sequence[str]) -> dict[str, Any]:
        with self._lock:
            if len(ordered_uids) != len(self.pages):
                raise PDFEngineError("頁面排序清單與目前總頁數不相符。")
            by_uid = {p["uid"]: p for p in self.pages}
            new_order = []
            for uid in ordered_uids:
                if uid not in by_uid:
                    raise PDFEngineError(f"無效的頁面識別碼：{uid}")
                new_order.append(by_uid[uid])
            if [p["uid"] for p in new_order] == [p["uid"] for p in self.pages]:
                return self.get_state()
            self._prepare_history()
            self.pages = new_order
            self._sync_bookmarks_to_pages()
            self.dirty = True
            self._commit_history("調整頁面順序", f"共 {len(self.pages)} 頁")
            return self.get_state()

    def rotate_pages(self, uids: Sequence[str], delta_degrees: int = 90) -> dict[str, Any]:
        with self._lock:
            target = set(uids)
            if not target:
                raise PDFEngineError("請先選擇要旋轉的頁面。")
            delta = int(delta_degrees) % 360
            if delta not in (0, 90, 180, 270):
                raise PDFEngineError("旋轉角度必須為 90 度的倍數。")
            if not target.issubset({p["uid"] for p in self.pages}):
                raise PDFEngineError("找不到指定的頁面。")
            page_nums = [i + 1 for i, p in enumerate(self.pages) if p["uid"] in target]
            self._prepare_history()
            for page in self.pages:
                if page["uid"] in target:
                    page["rotation"] = (int(page["rotation"]) + delta) % 360
                    page["turned"] = (page.get("turned", 0) + delta) % 360
                    if delta in (90, 270):
                        page["width"], page["height"] = page["height"], page["width"]
            self.dirty = True
            label = {90: "向右旋轉 90°", 270: "向左旋轉 90°", 180: "旋轉 180°"}.get(delta, "旋轉頁面")
            detail = f"第 {page_nums[0]} 頁" if len(page_nums) == 1 else f"共 {len(page_nums)} 頁"
            self._commit_history(label, detail)
            return self.get_state()

    def delete_pages(self, uids: Sequence[str], *, label: str = "刪除頁面", detail: str = "") -> dict[str, Any]:
        with self._lock:
            target = set(uids)
            if not target:
                raise PDFEngineError("請先選擇要刪除的頁面。")
            page_nums = [i + 1 for i, p in enumerate(self.pages) if p["uid"] in target]
            remaining = [p for p in self.pages if p["uid"] not in target]
            if len(remaining) == len(self.pages):
                raise PDFEngineError("找不到要刪除的頁面。")
            if len(remaining) == 0:
                raise PDFEngineError("至少需要保留一頁，無法刪除全部頁面。")
            self._prepare_history()
            self.pages = remaining
            self._sync_bookmarks_to_pages()
            self.dirty = True
            detail = detail or (
                f"第 {page_nums[0]} 頁 · 剩餘 {len(remaining)} 頁"
                if len(page_nums) == 1
                else f"刪除 {len(page_nums)} 頁 · 剩餘 {len(remaining)} 頁"
            )
            self._commit_history(label, detail)
            return self.get_state()

    def edit_bookmarks(
        self,
        action: str,
        *,
        bookmark_id: str = "",
        title: str = "",
        page_number: Optional[int] = None,
        page_uid: str = "",
        level: int = 0,
        direction: str = "",
        delta: int = 0,
        target_index: Optional[int] = None,
    ) -> dict[str, Any]:
        with self._lock:
            if not self.pages:
                raise PDFEngineError("目前沒有開啟任何文件。")
            act = str(action or "").strip().lower()
            if act == "add":
                clean_title = str(title or "").strip()[:200]
                if not clean_title:
                    raise PDFEngineError("請輸入書籤名稱。")
                p_idx = -1
                if page_uid:
                    p_idx = next((i for i, p in enumerate(self.pages) if p["uid"] == page_uid), -1)
                if p_idx < 0:
                    num = int(page_number) if page_number is not None else 1
                    p_idx = max(0, min(len(self.pages) - 1, num - 1))
                lv = max(0, min(3, int(level or 0)))
                self._prepare_history()
                self.bookmarks.append(
                    {
                        "id": f"bm_{uuid.uuid4().hex[:8]}",
                        "title": clean_title,
                        "page_number": p_idx + 1,
                        "page_uid": self.pages[p_idx]["uid"],
                        "level": lv,
                    }
                )
                self._bookmarks_modified = True
                self.dirty = True
                self._commit_history("新增書籤", f"「{clean_title}」· 第 {p_idx + 1} 頁")
                return self.get_state()

            if act == "clear":
                if not self.bookmarks:
                    return self.get_state()
                count = len(self.bookmarks)
                self._prepare_history()
                self.bookmarks.clear()
                self._bookmarks_modified = True
                self.dirty = True
                self._commit_history("清除全部書籤", f"移除 {count} 個書籤")
                return self.get_state()

            idx = next((i for i, b in enumerate(self.bookmarks) if b["id"] == bookmark_id), -1)
            if idx < 0:
                raise PDFEngineError("找不到指定的書籤項目。")

            if act == "rename":
                clean_title = str(title or "").strip()[:200]
                if not clean_title:
                    raise PDFEngineError("書籤名稱不能為空白。")
                if self.bookmarks[idx]["title"] == clean_title:
                    return self.get_state()
                self._prepare_history()
                self.bookmarks[idx]["title"] = clean_title
                self._bookmarks_modified = True
                self.dirty = True
                self._commit_history("重新命名書籤", f"「{clean_title}」")
                return self.get_state()

            if act == "set_page":
                if page_number is None:
                    raise PDFEngineError("請輸入有效的目標頁碼。")
                try:
                    num = int(page_number)
                except (TypeError, ValueError) as exc:
                    raise PDFEngineError("請輸入有效的目標頁碼。") from exc
                if num < 1 or num > len(self.pages):
                    raise PDFEngineError(f"目標頁碼須介於 1 到 {len(self.pages)} 之間。")
                p_idx = num - 1
                if self.bookmarks[idx]["page_number"] == num and self.bookmarks[idx].get("page_uid") == self.pages[p_idx]["uid"]:
                    return self.get_state()
                self._prepare_history()
                self.bookmarks[idx]["page_number"] = num
                self.bookmarks[idx]["page_uid"] = self.pages[p_idx]["uid"]
                self._bookmarks_modified = True
                self.dirty = True
                self._commit_history("修改書籤頁碼", f"「{self.bookmarks[idx]['title']}」→ 第 {num} 頁")
                return self.get_state()

            if act == "delete":
                removed = self.bookmarks[idx]["title"]
                self._prepare_history()
                self.bookmarks.pop(idx)
                self._bookmarks_modified = True
                self.dirty = True
                self._commit_history("刪除書籤", f"「{removed}」")
                return self.get_state()

            if act == "move":
                step = -1 if direction == "up" else 1 if direction == "down" else 0
                new_idx = idx + step
                if step == 0 or new_idx < 0 or new_idx >= len(self.bookmarks):
                    return self.get_state()
                self._prepare_history()
                item = self.bookmarks.pop(idx)
                self.bookmarks.insert(new_idx, item)
                self._bookmarks_modified = True
                self.dirty = True
                self._commit_history("調整書籤順序", f"「{item['title']}」")
                return self.get_state()

            if act == "reorder":
                if target_index is None:
                    raise PDFEngineError("請指定目標排序位置。")
                try:
                    new_idx = max(0, min(len(self.bookmarks) - 1, int(target_index)))
                except (TypeError, ValueError) as exc:
                    raise PDFEngineError("目標排序位置無效。") from exc
                if new_idx == idx:
                    return self.get_state()
                self._prepare_history()
                item = self.bookmarks.pop(idx)
                self.bookmarks.insert(new_idx, item)
                self._bookmarks_modified = True
                self.dirty = True
                self._commit_history("拖曳調整書籤順序", f"「{item['title']}」")
                return self.get_state()

            if act == "level":
                cur_lv = int(self.bookmarks[idx].get("level", 0))
                next_lv = max(0, min(3, cur_lv + int(delta)))
                if next_lv == cur_lv:
                    return self.get_state()
                self._prepare_history()
                self.bookmarks[idx]["level"] = next_lv
                self._bookmarks_modified = True
                self.dirty = True
                self._commit_history("調整書籤層級", f"「{self.bookmarks[idx]['title']}」· 第 {next_lv + 1} 層")
                return self.get_state()

            raise PDFEngineError(f"不支援的書籤操作：{action}")

    def jump_history(self, index: int) -> dict[str, Any]:
        with self._lock:
            if not self._history:
                return self.get_state()
            target = int(index)
            if target < 0 or target >= len(self._history):
                raise PDFEngineError("找不到指定的歷史紀錄步驟。")
            if target == self._history_index:
                return self.get_state()
            self._remember_clean_layout()
            self._history_index = target
            self.revision += 1
            entry = self._history[target]
            self.pages = copy.deepcopy(entry["pages"])
            self.no_dates = bool(entry.get("no_dates", False))
            if not self.is_changed():
                self.signature_told = False  # It is the signed document again.
            if "bookmarks" in entry:
                self.bookmarks = copy.deepcopy(entry["bookmarks"])
                self._bookmarks_modified = bool(entry.get("bookmarks_modified", False))
            self.dirty = self._layout() != self._clean_layout
            return self.get_state()

    def mark_move(self, move_id: str) -> None:
        """Pages moved between two documents leave a step in each. The mark says that they belong together."""
        with self._lock:
            self._history[self._history_index]["move"] = move_id

    def has_move(self, move_id: str) -> bool:
        with self._lock:
            return any(entry.get("move") == move_id for entry in self._history)

    def pending_move(self, redo: bool = False) -> str:
        """The mark of the step that undo (or redo) would take next."""
        with self._lock:
            index = self._history_index + (1 if redo else 0)
            if index <= 0 or index >= len(self._history):
                return ""
            return self._history[index].get("move", "")

    def undo(self) -> dict[str, Any]:
        with self._lock:
            if self._history_index <= 0:
                return self.get_state()
            return self.jump_history(self._history_index - 1)

    def redo(self) -> dict[str, Any]:
        with self._lock:
            if self._history_index < 0 or self._history_index >= len(self._history) - 1:
                return self.get_state()
            return self.jump_history(self._history_index + 1)

    def render_page(self, uid: str, scale: float = 1.2, before: int = 0) -> bytes:
        """"before" is the number of a step: the page as it was then, without going back in the history"""
        with self._lock:
            page = next((p for p in self.pages if p["uid"] == uid), None)
            if before and page is not None:
                place = page.get("place") or uid
                steps = [entry["step"] for entry in self._history[:self._history_index + 1]]
                at = steps.index(before) if before in steps else 0
                page = next((p for p in self._history[at - 1]["pages"] if (p.get("place") or p["uid"]) == place), None) if at else None
                uid = page["uid"] if page else uid
            if page is None:
                raise PDFEngineError(f"找不到頁面：{uid}")
            rounded_scale = round(max(0.2, min(float(scale), 3.0)), 2)
            rot = int(page["rotation"]) % 360
            cache = self._render_cache
            cache_key = (uid, rounded_scale, rot)
            if cache_key in self._render_cache:
                self._render_cache.move_to_end(cache_key)
                return self._render_cache[cache_key]

            is_blank = bool(page["is_blank"])
            width = float(page["width"])
            height = float(page["height"])
            src_id = page["source_id"]
            page_index = int(page["page_index"])
            src_path = self.sources.get(src_id)
            pw = self.source_passwords.get(src_id, "")

        if is_blank:
            png = render_blank_page_png(width, height, scale=rounded_scale)
        else:
            if not src_path:
                raise PDFEngineError("來源檔案不存在。")
            png = render_page_png(
                src_path,
                page_index=page_index,
                scale=rounded_scale,
                extra_rotation=rot,
                password=pw,
                forms=True,
            )

        with self._lock:
            if cache is self._render_cache and len(png) <= self.max_render_bytes:
                cache[cache_key] = png
                cache.move_to_end(cache_key)
                # Recount to handle concurrent duplicate renders.
                size = sum(map(len, cache.values()))
                while len(cache) > self.max_render_cache or size > self.max_render_bytes:
                    size -= len(cache.popitem(last=False)[1])
        return png

    def export_assembled_pdf(self, output_path: str | Path, mark_clean: bool = False) -> dict[str, Any]:
        with self._lock:
            if not self.pages:
                raise PDFEngineError("目前沒有開啟任何文件。")
            sources_copy = dict(self.sources)
            plan_copy = copy.deepcopy(self.pages)
            pw_copy = dict(self.source_passwords)
            bookmarks_copy = copy.deepcopy(self.bookmarks) if (self._bookmarks_modified or self.bookmarks) else None

        result = assemble_document(
            sources_copy,
            plan_copy,
            output_path,
            source_passwords=pw_copy,
            bookmarks=bookmarks_copy,
        )
        if mark_clean:
            with self._lock:
                self.dirty = False
                self._bookmarks_modified = False
                self._clean_layout = self._layout()
                self.untitled = False
                self.origin_path = str(Path(output_path).resolve())
                self.origin_stamp = self.file_stamp(output_path)
                self.doc_name = Path(output_path).name
        return result

    def on_pages(self, annotations: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """What is drawn on the document, by the numbers its pages have now. A page can have been moved since,
        and what is on a page that has been deleted stays out."""
        with self._lock:
            numbers = {page.get("place") or page["uid"]: i for i, page in enumerate(self.pages)}
        return [{**ann, "page_index": numbers[ann["place"]]} if ann.get("place") else ann
                for ann in annotations if isinstance(ann, dict) and (not ann.get("place") or ann["place"] in numbers)]

    def export_page_pdf(self, uid: str, output_path: str | Path) -> None:
        """Write one page of the document as it is now."""
        with self._lock:
            page = next((dict(p) for p in self.pages if p["uid"] == uid), None)
            if page is None:
                raise PDFEngineError("頁面已變更，請重新操作。")
            sources, passwords = dict(self.sources), dict(self.source_passwords)
        assemble_document(sources, [page], output_path, source_passwords=passwords)

    @staticmethod
    def file_stamp(path):
        try:
            st = Path(path).stat()
            return st.st_mtime_ns, st.st_size, st.st_ino
        except OSError:
            return None

    def saved_destination(self):
        # Ctrl+S may only reuse an explicitly confirmed, unchanged PDF destination.
        if self.save_stamp and self.origin_path and self.file_stamp(self.origin_path) == self.save_stamp:
            return self.origin_path
        return None

    def materialize_temp_pdf(self) -> Path:
        """Assemble current virtual pages to a temp PDF for downstream tools (watermark/split/compress/etc.)."""
        out = self.work_dir / f"snapshot_{uuid.uuid4().hex[:10]}.pdf"
        self.export_assembled_pdf(out, mark_clean=False)
        return out

    def tab_summary(self) -> dict[str, Any]:
        """Tab lists need no page plans, bookmark copies or filesystem stats."""
        with self._lock:
            return {"revision": self.revision, "doc_name": self.doc_name or "未命名.pdf",
                    "page_count": len(self.pages), "dirty": bool(self.dirty)}

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            used_sources = {p["source_id"] for p in self.pages if p.get("source_id")}
            est_size = 0
            for sid in used_sources:
                sp = self.sources.get(sid)
                if sp and sp.is_file():
                    try:
                        est_size += sp.stat().st_size
                    except OSError:
                        pass
            return {
                "revision": self.revision,
                "has_document": len(self.pages) > 0,
                "session": self.recovery_id,
                "doc_name": self.doc_name,
                "origin_path": self.origin_path,
                "converted": self.converted,
                "limits": {change: self.allows(change) for change in ("modify", "annotate", "form", "assemble")},
                "signatures": 0 if self.signature_told else self.protection.get("signatures", 0),
                "changed": self.is_changed(),
                "untitled": self.untitled,
                "page_count": len(self.pages),
                "size_bytes": est_size,
                "dirty": self.dirty,
                "can_undo": self._history_index > 0,
                "can_redo": 0 <= self._history_index < len(self._history) - 1,
                "history_index": self._history_index,
                "step": self._history[self._history_index]["step"] if self._history_index >= 0 else 0,
                "history": [
                    {
                        "index": i,
                        "label": "最早保留的狀態" if i == 0 and self._history_trimmed else entry["label"],
                        "detail": entry["detail"],
                        "time": entry["time"],
                        "page_count": len(entry["pages"]),
                        "step": entry["step"],
                        "current": i == self._history_index,
                        "future": i > self._history_index,
                    }
                    for i, entry in enumerate(self._history)
                ],
                "bookmarks": copy.deepcopy(self.bookmarks),
                "pages": [
                    {
                        "uid": p["uid"],
                        # What is drawn on a page follows its place. It outlasts new content, moving and undoing.
                        "place": p.get("place") or p["uid"],
                        "turned": p.get("turned", 0),
                        "page_number": i + 1,
                        "rotation": p["rotation"],
                        "is_blank": p["is_blank"],
                        "width": p["width"],
                        "height": p["height"],
                    }
                    for i, p in enumerate(self.pages)
                ],
            }


class MergeQueue:
    """Manages files queued for batch merging (including Windows multi-select IPC deliveries)."""

    def __init__(self, staging_dir: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._owns_dir = staging_dir is None
        self.staging_dir = staging_dir or make_owned_temp_dir("foldpdf_queue_")
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.items: list[dict[str, Any]] = []
        self._uploads: set[Path] = set()
        self._merges = 0
        self.incoming_seq: int = 0
        self.last_incoming_mode: str = ""
        self._past: list[list[dict[str, Any]]] = []  # Earlier lists, to undo a removal or another order
        self.merged = False  # This list was merged as it is, and stays only so the order can be changed
        self._merged_ids: list[str] = []
        self._reused = False  # Merged once and changed since, so what Explorer sends next is told apart from it
        self._emptied: list[dict[str, Any]] = []  # The list before it was emptied, at once or file by file
        self._removing = False
        self.batch = 0  # Goes up when files from Explorer start a new list

    def close(self) -> None:
        with self._lock:
            if self._owns_dir:
                shutil.rmtree(self.staging_dir, ignore_errors=True)

    def _build_item(self, path: Path, display_name: Optional[str] = None) -> dict[str, Any]:
        kind = classify_file(path)
        size = path.stat().st_size if path.is_file() else 0
        mtime = path.stat().st_mtime if path.is_file() else 0.0
        pages: Optional[int] = None
        encrypted = False
        if kind == "pdf":
            try:
                info = inspect_pdf(path)
                pages = info["page_count"]
                encrypted = info["is_encrypted"]
            except Exception:
                encrypted = True
                pages = None
        elif kind == "image":
            pages = 1
        return {
            "id": uuid.uuid4().hex[:10],
            "path": str(path.resolve()),
            "name": display_name or path.name,
            "kind": kind,
            "ext": path.suffix.lower(),
            "size_bytes": size,
            "mtime": mtime,
            "pages": pages,
            "encrypted": encrypted,
            "kept": False,  # Set aside for later, so not part of what is chosen next
        }

    def _changed(self) -> None:
        self._removing = False
        self._reused = self._reused or self.merged
        self.merged = False

    def _remember(self) -> None:
        self._past.append(list(self.items))
        del self._past[:-30]

    def undo(self) -> dict[str, Any]:
        with self._lock:
            if self._past:
                self.items = self._past.pop()
                self._changed()
                self._release_uploads()
            return self.get_state()

    def preview(self, item_id: str, number: int = 1, width: int = 240) -> bytes:
        """A page of a waiting file as PNG. Office files have none before they are converted."""
        with self._lock:
            item = next((it for it in self.items if it["id"] == item_id), None)
        if item is None or item["kind"] not in ("pdf", "image") or item["encrypted"]:
            raise PDFEngineError("這個檔案無法預覽。")
        width = max(60, min(int(width), 1600))
        path = Path(item["path"])
        if item["kind"] == "pdf":
            return render_page_fitted(path, number - 1, width)
        try:
            return image_preview_png(path, width)
        except OSError as exc:
            raise PDFEngineError("無法讀取這張圖片。") from exc

    def add_paths(
        self,
        paths: Sequence[str | Path],
        *,
        recursive: bool = False,
        from_external: bool = False,
    ) -> dict[str, Any]:
        expanded = _expand_paths(paths, recursive=recursive)
        skipped: list[str] = []
        for raw in paths:
            p = Path(raw)
            if p.is_file() and p.suffix.lower() not in SUPPORTED_MERGE_EXTS:
                skipped.append(p.name)

        added_items: list[dict[str, Any]] = []
        with self._lock:
            # Explorer hands over the files one by one, so only the first of them starts a new list.
            if from_external and expanded and self.merged:
                self.clear()
                self.batch += 1
            elif from_external and expanded and not self.items:
                self._past.clear()  # What was emptied before has nothing to do with these files
                self._emptied = []
                self._merged_ids = []
                self._reused = False
            elif from_external and expanded and self._reused:
                for item in self.items:
                    item["kept"] = True
                self._reused = False
            elif expanded:
                self._changed()
            if expanded and not from_external:
                self._remember()
            existing_paths = {it["path"] for it in self.items}
            for p in expanded:
                resolved = str(p.resolve())
                if from_external and resolved in existing_paths:
                    for item in self.items:
                        if item["path"] == resolved:
                            item["kept"] = False  # Chosen again this time
                    continue
                item = self._build_item(p)
                self.items.append(item)
                added_items.append(item)
                existing_paths.add(resolved)
            if from_external and expanded:
                self.incoming_seq += 1
                self.last_incoming_mode = "merge"
            state = self.get_state()
        state["added_count"] = len(added_items)
        state["skipped"] = skipped
        return state

    def add_uploaded_file(self, filename: str, data: bytes) -> dict[str, Any]:
        safe_name = Path(filename).name
        ext = Path(safe_name).suffix.lower()
        if ext not in SUPPORTED_MERGE_EXTS:
            raise PDFEngineError(f"不支援的合併格式：{safe_name}")
        staged = self.staging_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
        try:
            staged.write_bytes(data)
            item = self._build_item(staged, display_name=safe_name)
        except Exception:
            staged.unlink(missing_ok=True)
            raise
        with self._lock:
            self._uploads.add(staged)
            self._remember()
            self.items.append(item)
            self._changed()
            return self.get_state()

    def add_document(self, name: str, save: Callable[[Path], Any], mtime: float = 0.0) -> dict[str, Any]:
        """Add an open document as it is now. save writes it to the path it is given."""
        name = Path(name).name or "文件.pdf"
        staged = self.staging_dir / f"{uuid.uuid4().hex[:8]}_{name}"
        if staged.suffix.lower() != ".pdf":
            staged = staged.with_name(staged.name + ".pdf")
        try:
            save(staged)
            item = self._build_item(staged, display_name=name)
        except Exception:
            staged.unlink(missing_ok=True)
            raise
        if mtime:
            item["mtime"] = mtime  # That of the file it was opened from, for sorting by time
        with self._lock:
            self._uploads.add(staged)
            self._remember()
            self.items.append(item)
            self._changed()
            return self.get_state()

    def _release_uploads(self) -> None:
        if self._merges or not self._uploads:
            return
        retained = {it["path"] for items in (self.items, self._emptied, *self._past) for it in items}
        for path in self._uploads.copy():
            if str(path.resolve()) not in retained:
                try:
                    path.unlink(missing_ok=True)
                    self._uploads.remove(path)
                except OSError:
                    pass  # Retry after the next queue change or at shutdown.

    @contextmanager
    def borrow_files(self):
        # A concurrent remove/clear must not invalidate a running conversion.
        with self._lock:
            entries = self.get_file_entries()
            self._merges += 1
        try:
            yield entries
        finally:
            with self._lock:
                self._merges -= 1
                self._release_uploads()

    def mark_merged(self, entries: Sequence[tuple[str, str]]) -> dict[str, Any]:
        with self._lock:
            if self.items and list(entries) == self.get_file_entries():
                self.merged = True
                self._merged_ids = [it["id"] for it in self.items]
                self._reused = False
                for item in self.items:
                    item["kept"] = False
            return self.get_state()

    def keep(self) -> dict[str, Any]:
        """Leave the list for later. One that is still as it was merged is not waiting for anything."""
        with self._lock:
            self._reused = False
            if self.items and [it["id"] for it in self.items] == self._merged_ids:
                self.merged = True
                return self.get_state()
            for item in self.items:
                item["kept"] = True
            return self.get_state()

    def drop_kept(self) -> dict[str, Any]:
        with self._lock:
            self._remember()
            self.items = [item for item in self.items if not item["kept"]]
            self._release_uploads()
            return self.get_state()

    def reorder(self, ordered_ids: Sequence[str]) -> dict[str, Any]:
        with self._lock:
            self._changed()
            by_id = {it["id"]: it for it in self.items}
            new_list = [by_id[i] for i in ordered_ids if i in by_id]
            if len(new_list) == len(self.items):
                self._remember()
                self.items = new_list
            return self.get_state()

    def sort_items(self, by: str = "name", reverse: bool = False) -> dict[str, Any]:
        with self._lock:
            self._changed()
            self._remember()
            if by == "mtime":
                self.items.sort(key=lambda it: (it["mtime"], natural_sort_key(it["name"])), reverse=reverse)
            elif by == "size":
                self.items.sort(key=lambda it: (it["size_bytes"], natural_sort_key(it["name"])), reverse=reverse)
            else:
                self.items.sort(key=lambda it: natural_sort_key(it["name"]), reverse=reverse)
            return self.get_state()

    def remove(self, *item_ids: str) -> dict[str, Any]:
        with self._lock:
            removing = self._removing
            self._changed()
            self._remember()
            if not removing:
                self._emptied = list(self.items)
            self._removing = True
            self.items = [it for it in self.items if it["id"] not in item_ids]
            self._release_uploads()
            return self.get_state()

    def restore(self) -> dict[str, Any]:
        """Bring back the whole list after it was emptied."""
        with self._lock:
            if self._emptied and not self.items:
                self._changed()
                self.items, self._emptied = self._emptied, []
                self.merged = [it["id"] for it in self.items] == self._merged_ids
                self._reused = self._reused and not self.merged
            return self.get_state()

    def clear(self, restorable: bool = False) -> dict[str, Any]:
        with self._lock:
            self._emptied = list(self.items) if restorable else []
            self.items = []
            self._past.clear()
            self.merged = self._reused = self._removing = False
            if not restorable:
                self._merged_ids = []
            self._release_uploads()
            return self.get_state()

    def get_file_paths(self) -> list[str]:
        with self._lock:
            return [it["path"] for it in self.items]

    def get_file_entries(self) -> list[tuple[str, str]]:
        with self._lock:
            return [(it["path"], it["name"]) for it in self.items]

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "count": len(self.items),
                "can_undo": bool(self._past),
                "can_restore": bool(self._emptied and not self.items),
                "incoming_seq": self.incoming_seq,
                "merged": self.merged,
                "batch": self.batch,
                "last_incoming_mode": self.last_incoming_mode,
                "items": copy.deepcopy(self.items),
            }
