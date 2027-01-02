"""Local-only HTTP API server powering the FoldPDF desktop UI and IPC receiver."""

from __future__ import annotations

import base64
import gc
import io
import json
import logging
import mimetypes
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from collections import Counter, OrderedDict, deque
from contextlib import ExitStack, contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

from . import APP_NAME, APP_TAGLINE, APP_VERSION
from .editor_ops import (
    apply_annotations,
    apply_redactions,
    capture_page_area,
    extract_embedded_image,
    image_text,
    extract_page_text_blocks,
    show_changed_lines,
    text_turn,
    turn_pages,
    fill_form_fields,
    inspect_form_fields,
    is_ocr_available,
    is_ocr_loaded,
    ocr_pdf_to_searchable,
    recognize_line,
    reader_text,
    search_pdf_text,
    unload_ocr_engine,
)
from .paragraphs import add_paragraphs
from .fonts import MissingGlyphError, default_font, get_font_file_path, get_font_info, list_available_fonts
from .ipc import get_runtime_dir
from .packaged import is_store_app
from .updates import Updates, UpdateError, disabled as updates_disabled
from .windows import WindowGroup
from .office_converter import detect_office_capabilities
from .batch_ops import BATCH_OPERATIONS, BatchManager, _sanitize_name, add_to_folder, fill_new_folder
from .mono_ops import convert_pdf_to_mono
from .scan_ops import Recent, check_scan_options, fix_scan_pdf, scan_page
from .compare_ops import build_compare_report_html, compare_pdfs
from .crop_ops import find_margins
from .split_ops import bookmarks_for, describe_plan, plan_split, write_split
from .pdf_engine import (
    MM_TO_PT,
    PAPER_SIZES_PT,
    OperationCancelled,
    PDFEngineError,
    PasswordRequiredError,
    apply_header_footer,
    apply_watermark,
    assemble_document,
    compress_pdf,
    crop_pdf_pages,
    merge_files,
    normalize_page_sizes,
    parse_page_ranges,
    pdf_to_images,
    protect_pdf,
    read_pdf_metadata,
    render_page_png,
    split_pdf_extract,
    unprotect_pdf,
    update_pdf_metadata,
)
from .workspace import Workspace
from . import word_export
from .printing import PrintQueue, print_html
from .protection import DocumentLockedError
from .session import DocumentSession, MergeQueue
from .temp_cleanup import cleanup_orphan_temp_dirs, make_owned_temp_dir, scan_orphan_temp_dirs
from .shell_integration import (
    show_in_folder,
    get_shell_integration_status,
    install_context_menu,
    install_sendto,
    open_default_apps_settings,
    uninstall_context_menu,
    uninstall_sendto,
)


def _get_web_dir() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            cand = Path(meipass) / "foldpdf" / "web"
            if cand.is_dir():
                return cand
    return Path(__file__).resolve().parent / "web"


def _get_brand_dir() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            cand = Path(meipass) / "brand"
            if cand.is_dir():
                return cand
    return Path(__file__).resolve().parent.parent / "brand"


def _get_manual_pdf_path() -> Optional[Path]:
    """Locate the bundled offline PDF user manual across frozen and source layouts."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "FoldPDF-使用手冊.pdf")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "docs" / "FoldPDF-使用手冊.pdf")
            candidates.append(Path(meipass) / "FoldPDF-使用手冊.pdf")
    root = Path(__file__).resolve().parent.parent
    candidates.append(root / "docs" / "FoldPDF-使用手冊.pdf")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


_THEME_MODES = ("system", "light", "dark")


def _read_theme() -> str:
    """The web view has a new origin on each launch, but the user does not."""
    try:
        value = (get_runtime_dir() / "theme.txt").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return "system"
    return value if value in _THEME_MODES else "system"


def _save_theme(mode: str) -> None:
    if mode not in _THEME_MODES:
        raise PDFEngineError("不支援的色彩主題。")
    path = get_runtime_dir() / "theme.txt"
    # Close the temporary file before replacing it on Windows.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
    try:
        tmp.write_text(mode, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def scan_key(page: dict[str, Any]) -> tuple[Any, ...]:
    return page["source_id"], page["page_index"], int(page["rotation"]) % 360


def clipboard_picture() -> Optional[bytes]:
    """The picture on the Windows clipboard as PNG, b"" when there is none, None where this cannot be read."""
    if sys.platform != "win32":
        return None
    from PIL import Image, ImageGrab

    try:
        found = ImageGrab.grabclipboard()
        if isinstance(found, list):
            # A file copied in Explorer
            name = next((f for f in found if str(f).lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"))), None)
            found = Image.open(name) if name else None
        if found is None:
            return b""
        with found:
            output = io.BytesIO()
            found.convert("RGBA" if found.mode in ("RGBA", "LA", "PA") or "transparency" in found.info else "RGB").save(output, "PNG")
        return output.getvalue()
    except (OSError, ValueError) as exc:
        raise PDFEngineError("無法讀取剪貼簿，請再試一次或改按 Ctrl+V。") from exc


class FoldPDFAppState:
    """Shared thread-safe application state supporting multiple open PDF tabs."""

    DOWNLOAD_LIMIT = 30
    DOWNLOAD_IDLE_SECONDS = 24 * 60 * 60

    LOW_MEM_CACHE_ITEMS = 20
    LOW_MEM_CACHE_BYTES = 16 * 1024 * 1024

    def __init__(
        self,
        *,
        token: Optional[str] = None,
        native_dialogs: Optional[dict[str, Callable[..., Any]]] = None,
        on_activate_window: Optional[Callable[[], None]] = None,
        sibling: Optional["FoldPDFAppState"] = None,
    ) -> None:
        """One window with its tabs. A sibling is a window that is open already, see windows.py."""
        self.token = sibling.token if sibling else token or secrets.token_urlsafe(24)
        self._lock = sibling._lock if sibling else threading.RLock()
        self.workspace = sibling.workspace if sibling else Workspace(get_runtime_dir())
        self.updates = sibling.updates if sibling else Updates(self.workspace.root)
        first_id = f"tab_{uuid.uuid4().hex[:8]}"
        self.tabs: OrderedDict[str, DocumentSession] = OrderedDict([(first_id, self.new_session())])
        self.active_tab_id: str = first_id
        self.merge_queue = sibling.merge_queue if sibling else MergeQueue()
        self.export_dir = sibling.export_dir if sibling else make_owned_temp_dir("foldpdf_exports_")
        self.prints = PrintQueue(self.export_dir)
        self.word = word_export.ExportProgress()
        self.tool_progress: dict[str, tuple[float, int]] = {}  # request id -> (finished share, pages)
        self.tool_stops: deque[str] = deque(maxlen=32)  # requests the user wants to stop
        self.scan_results = Recent(400, 60 * 1024 * 1024)  # What the scan preview already found out about a page
        # id -> (path, filename, mime)
        self.downloads: dict[str, tuple[Path, str, str]] = sibling.downloads if sibling else {}
        self._download_used: OrderedDict[str, float] = sibling._download_used if sibling else OrderedDict()
        self._download_users: Counter[str] = sibling._download_users if sibling else Counter()
        self.native_dialogs = native_dialogs or {}
        self.on_activate_window = on_activate_window
        # Keep encrypted Explorer requests separate from last_event: a second
        # open/merge may arrive before the webview starts or finishes a prompt.
        self.pending_unlocks: dict[str, None] = {}
        self.blank_tab = ""
        self.event_seq: int = 0
        self._handovers: dict[str, None] = {}
        self._handovers_lock = threading.Lock()
        self.last_event: dict[str, Any] = {}
        self.last_heartbeat: float = 0.0
        self.saved_paths: deque[str] = deque(maxlen=50)
        self.shutdown_event = threading.Event()
        self.close_requested = threading.Event()
        self.printing_active = threading.Event()
        self.exit_allowed = threading.Event()
        self.destroy_window = None
        self.compare_state: Optional[dict[str, Any]] = None
        self.last_save_folder = ""
        self.window_handle: Optional[Callable[[], int]] = None
        # Along with the mouse while its button is held. Returns the window it was let go over, and where in it.
        self.move_window: Optional[Callable[..., Optional[tuple["FoldPDFAppState", int]]]] = None
        self.dock: Optional[tuple["FoldPDFAppState", int]] = None  # Where the page has to send its tabs
        self.arrivals: list[dict[str, Any]] = []  # Tabs that came from another window, for the page to show
        self.handoff: Optional[dict[str, Any]] = None  # What the page of a new window has to take over
        self.settings_changes = 0  # Made in other windows
        self.speech_elsewhere = 0  # How often another window has begun to read aloud
        if sibling:
            self.batch_work_dir, self.batch_manager = sibling.batch_work_dir, sibling.batch_manager
            self.group = sibling.group
            with self._lock:
                self.group.windows.append(self)
            return
        self.group = WindowGroup(self)
        self.batch_work_dir = make_owned_temp_dir("foldpdf_batch_")
        self.batch_manager = BatchManager(
            work_dir=self.batch_work_dir,
            export_dir=self.export_dir,
            register_download=lambda p, name, mime: f"/api/download/{self.register_download(p, name, mime)}?token={urllib.parse.quote(self.token)}",
        )
        # Non-blocking background cleanup of temp dirs left behind by crashed/killed instances.
        threading.Thread(
            target=cleanup_orphan_temp_dirs,
            kwargs={"active_paths": self._active_temp_dirs()},
            daemon=True,
            name="foldpdf-orphan-cleanup",
        ).start()

    def _active_temp_dirs(self) -> list[Path]:
        with self._lock:
            paths = [self.export_dir, self.batch_work_dir, self.merge_queue.staging_dir]
            for sess in self.group.sessions():
                paths.append(sess.work_dir)
            return paths

    def is_ocr_enabled(self) -> bool:
        return self.workspace.prefs.get("ocrEnabled", True) is not False

    def session_limits(self) -> dict[str, int]:
        prefs = self.workspace.prefs
        low_mem = bool(prefs.get("lowMemoryPreview", False))
        history_limit = prefs.get("historyLimit", DocumentSession.MAX_HISTORY)
        if history_limit not in (1, 10, 40):
            history_limit = DocumentSession.MAX_HISTORY
        return {
            "max_history": history_limit,
            "max_render_cache": self.LOW_MEM_CACHE_ITEMS if low_mem else DocumentSession.MAX_RENDER_CACHE,
            "max_render_bytes": self.LOW_MEM_CACHE_BYTES if low_mem else DocumentSession.MAX_RENDER_BYTES,
        }

    def new_session(self) -> DocumentSession:
        sess = DocumentSession()
        sess.apply_limits(**self.session_limits())
        return sess

    def apply_performance_prefs(self) -> dict[str, Any]:
        limits = self.session_limits()
        with self._lock:
            sessions = self.group.sessions()
        for sess in sessions:
            sess.apply_limits(**limits)
        if not self.is_ocr_enabled():
            unload_ocr_engine()
        return self.performance_stats()

    def performance_stats(self) -> dict[str, Any]:
        with self._lock:
            sessions = self.group.sessions()
        cache_items = 0
        cache_bytes = 0
        open_tabs = 0
        for sess in sessions:
            stats = sess.cache_stats()
            cache_items += stats["items"]
            cache_bytes += stats["bytes"]
            if sess.tab_summary()["page_count"]:
                open_tabs += 1
        rec = self.workspace.recovery_stats()
        orphans = scan_orphan_temp_dirs(active_paths=self._active_temp_dirs())
        return {
            "cache_items": cache_items,
            "cache_bytes": cache_bytes,
            "open_tabs": open_tabs,
            "ocr_available": is_ocr_available(),
            "ocr_enabled": self.is_ocr_enabled(),
            "ocr_loaded": is_ocr_loaded(),
            "recovery_files": rec["files"],
            "recovery_bytes": rec["bytes"],
            "orphan_temp_dirs": orphans["count"],
            "orphan_temp_bytes": orphans["bytes"],
            "limits": self.session_limits(),
        }

    def release_memory(self) -> dict[str, Any]:
        with self._lock:
            sessions = self.group.sessions()
        before_bytes = sum(sess.cache_stats()["bytes"] for sess in sessions)
        for sess in sessions:
            sess.release_previews()
        unloaded_ocr = unload_ocr_engine()
        cleaned = cleanup_orphan_temp_dirs(active_paths=self._active_temp_dirs())
        gc.collect()
        return {
            "freed_cache_bytes": before_bytes,
            "unloaded_ocr": unloaded_ocr,
            "removed_temp_dirs": cleaned["removed_dirs"],
            "freed_temp_bytes": cleaned["freed_bytes"],
            "performance": self.performance_stats(),
        }

    @property
    def session(self) -> DocumentSession:
        with self._lock:
            if self.active_tab_id not in self.tabs:
                tid = f"tab_{uuid.uuid4().hex[:8]}"
                self.tabs[tid] = self.new_session()
                self.active_tab_id = tid
            return self.tabs[self.active_tab_id]

    def step_history(self, tab_id: str, session: DocumentSession, body: dict[str, Any], redo: bool = False) -> dict[str, Any]:
        """One undo takes back moved pages in both documents. `linked_tabs` names those without unsaved edits,
        which are placed by page number and would end up on another page."""
        step = "redo" if redo else "undo"
        with self._lock:
            mark = session.pending_move(redo)
            others = [(key, s) for key, s in self.tabs.items() if s is not session] if mark else []
            other = next(((key, s) for key, s in others
                          if key in (body.get("linked_tabs") or []) and s.pending_move(redo) == mark), None)
            reply: dict[str, Any] = {"document": getattr(session, step)()}
            if other:
                reply["other"] = {"tab_id": other[0], "document": getattr(other[1], step)()}
                reply.update(tabs=self.get_tabs_state(), active_tab_id=tab_id)
            elif mark:
                # The other document may be in another window by now.
                reply["left_behind"] = next((s.doc_name for s in self.group.sessions()
                                             if s is not session and s.has_move(mark)), "")
            return reply

    def get_tabs_state(self) -> list[dict[str, Any]]:
        with self._lock:
            items: list[dict[str, Any]] = []
            for tid, sess in self.tabs.items():
                summary = sess.tab_summary()
                if summary["page_count"]:
                    items.append({"tab_id": tid, **summary, "active": tid == self.active_tab_id})
            return items

    def _activate_tab(self, tab_id: str) -> None:
        # Called with the app lock held. Keep undo history but drop cached PNG previews.
        old = self.tabs.get(self.active_tab_id)
        if old is not None and tab_id != self.active_tab_id:
            if old.tab_summary()["page_count"]:
                old.release_previews()
            else:
                # An empty split pane is never listed as a tab, so nothing can return to it.
                self.tabs.pop(self.active_tab_id).close()
        self.active_tab_id = tab_id

    def resume_view(self, session):
        if not session.private_source and not session.dirty:
            return self.workspace.reading_view(session.origin_path)
        return None

    def resume_page(self, session):
        if session.private_source or session.dirty:
            return 1
        return min(len(session.pages), self.workspace.reading_page(session.origin_path)) or 1

    def open_external_file(self, path: str) -> Optional[dict[str, Any]]:
        """Both command-line startup and IPC defer password entry to the UI."""
        try:
            return self.open_in_new_tab(path, replace_blank=bool(self.blank_tab) and self.blank_tab == self.active_tab_id)
        except PasswordRequiredError:
            with self._lock:
                self.pending_unlocks[str(Path(path).resolve())] = None
            return None

    def tab_with(self, path: str | Path) -> Optional[str]:
        """The tab that shows this file, if there is one."""
        target_key = os.path.normcase(str(Path(path).resolve()))
        for tid, sess in self.tabs.items():
            if not sess.origin_path or not sess.tab_summary()["page_count"]:
                continue
            if os.path.normcase(sess.origin_path) == target_key:
                # Only reuse an unlocked local copy while the source is unchanged.
                # Replacing a PDF at the same path must still ask for its own password.
                if sess.private_source and (not sess.origin_stamp or sess.file_stamp(path) != sess.origin_stamp):
                    continue
                return tid
        return None

    def window_for(self, path: str | Path) -> "FoldPDFAppState":
        """Where a file from outside belongs: the window that has it open, or else the one used last."""
        with self._lock:
            return next((w for w in self.group.windows if w.tab_with(path)), None) or self.group.current()

    def show_from_outside(self, tab_id: str) -> None:
        """Bring a document of this window to the front, asked for by another one."""
        with self._lock:
            self._activate_tab(tab_id)
            self.group.used(self)
            self.emit_event("open", {"already_open": True})
        if self.on_activate_window:
            self.on_activate_window()

    def detach(self, tab_ids: list[str], handoff: dict[str, Any], *, follow: bool = False,
               split_stays: bool = False) -> None:
        """Move tabs with everything that belongs to them into a window of their own.

        A split without documents can move or stay as well. Only the page knows about it.
        """
        if not self.group.open_native:
            raise PDFEngineError("目前處於瀏覽器模式，無法開啟新視窗。")
        with self._lock:
            order = [tab["tab_id"] for tab in self.get_tabs_state()]
            if len(set(tab_ids)) != len(tab_ids) or not set(tab_ids) <= set(order):
                raise PDFEngineError("分頁已變更，請再試一次。")
            staying = [tid for tid in order if tid not in tab_ids]
            if not staying and not split_stays:
                raise PDFEngineError("這個視窗沒有其他文件，不需要移到新視窗。")
            window = FoldPDFAppState(sibling=self)
            if tab_ids:
                window.tabs.popitem()[1].close()
                window.active_tab_id = tab_ids[0]
            for tid in tab_ids:
                window.tabs[tid] = self.tabs.pop(tid)
            window.handoff = handoff
            active = self.active_tab_id
            if active in tab_ids and staying:
                before = [tid for tid in order[:order.index(tab_ids[0])] if tid in staying]
                self._activate_tab(before[-1] if before else staying[0])
        server = None
        try:
            server = FoldPDFServer(app_state=window)
            self.group.open_native(window, server.start(), self, follow)
        except Exception as exc:
            logging.exception("無法開啟新視窗。")
            with self._lock:
                for tid in tab_ids:
                    self.tabs[tid] = window.tabs.pop(tid)
                for tid in order:
                    self.tabs.move_to_end(tid)
                if active in tab_ids:
                    self._activate_tab(active)
            if server:
                server.stop()
            else:
                window.close_window()
            raise PDFEngineError("無法開啟新視窗，文件仍留在原本的視窗。") from exc

    def new_window(self) -> None:
        """An empty window beside this one."""
        if not self.group.open_native:
            raise PDFEngineError("目前處於瀏覽器模式，無法開啟新視窗。")
        server = FoldPDFServer(app_state=FoldPDFAppState(sibling=self))
        try:
            self.group.open_native(server.app_state, server.start(), self, False)
        except Exception as exc:
            logging.exception("無法開啟新視窗。")
            server.stop()
            raise PDFEngineError("無法開啟新視窗，請再試一次。") from exc

    def let_go(self, target: "FoldPDFAppState", x: int) -> bool:
        """This window was dragged onto the tab bar of another one."""
        with self._lock:
            if target is self or target not in self.group.windows:
                return False
            self.dock = (target, x)
            if self.handoff is None:
                return True  # The page adds what is not in the documents yet, see dock_tabs.
            # A tab that was pulled out and put back before its page has loaded
            handoff, self.handoff = self.handoff, None
            self.dock_tabs([tab["tab_id"] for tab in self.get_tabs_state()], handoff)
            return False

    def dock_tabs(self, tab_ids: list[str], handoff: dict[str, Any]) -> None:
        with self._lock:
            (target, x), self.dock = self.dock or (None, 0), None
            if target not in self.group.windows:
                raise PDFEngineError("另一個視窗已關閉，文件仍留在這個視窗。")
            if sorted(tab_ids) != sorted(tab["tab_id"] for tab in self.get_tabs_state()):
                raise PDFEngineError("分頁已變更，請再試一次。")
            for tid in tab_ids:
                target.tabs[tid] = self.tabs.pop(tid)
            target.arrivals.append({"tabs": tab_ids, "handoff": handoff, "x": x})
            self.group.used(target)
            self.exit_allowed.set()
        if target.on_activate_window:
            target.on_activate_window()
        if self.destroy_window:
            threading.Timer(0.15, self.destroy_window).start()

    def close_window(self) -> None:
        """This window has closed while others stay open."""
        self.clear_compare()
        with self._lock:
            sessions = list(self.tabs.values())
            self.tabs.clear()
            if self in self.group.windows:
                self.group.windows.remove(self)
        for sess in sessions:
            sess.close()

    def open_in_new_tab(
        self,
        path: str | Path,
        *,
        password: str = "",
        display_name: Optional[str] = None,
        mark_dirty: bool = False,
        activate: bool = True,
        replace_blank: bool = False,
        replace_tab: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            if not display_name and not mark_dirty:
                resolved = str(Path(path).resolve())
                if tid := self.tab_with(path):
                    sess = self.tabs[tid]
                    if activate:
                        self._activate_tab(tid)
                    if not sess.private_source:
                        self.workspace.remember(path)
                    self.pending_unlocks.pop(resolved, None)
                    st = sess.get_state()
                    st["tab_id"] = tid
                    st["resume_page"] = self.resume_page(sess)
                    st["resume_view"] = self.resume_view(sess)
                    st["already_open"] = True
                    return st
                # Two copies of one file would overwrite each other's changes.
                for other in self.group.others(self):
                    if tid := other.tab_with(path):
                        name = other.tabs[tid].doc_name
                        other.show_from_outside(tid)
                        raise OpenInOtherWindow(f"「{name}」已在另一個視窗開啟，已切換到那份文件。")
            cur = self.session
            if activate and not cur.tab_summary()["page_count"]:
                st = cur.open_path(path, password=password, display_name=display_name)
                if not display_name and not mark_dirty:
                    self.pending_unlocks.pop(resolved, None)
                    self.workspace.remember(path)
                    st["resume_page"] = self.resume_page(cur)
                    st["resume_view"] = self.resume_view(cur)
                if mark_dirty:
                    cur.dirty = True
                    st = cur.get_state()
                st["tab_id"] = self.active_tab_id
                return st
            new_sess = self.new_session()
            try:
                st = new_sess.open_path(path, password=password, display_name=display_name)
                if not display_name and not mark_dirty:
                    self.pending_unlocks.pop(resolved, None)
                    self.workspace.remember(path)
                    st["resume_page"] = self.resume_page(new_sess)
                    st["resume_view"] = self.resume_view(new_sess)
                if mark_dirty:
                    new_sess.dirty = True
                    st = new_sess.get_state()
            except Exception:
                new_sess.close()
                raise
            new_tid, replaced = self._place_session(new_sess, activate, replace_blank, replace_tab)
            st["tab_id"] = new_tid
            if replaced:
                st["replaced_blank"] = True
            return st

    def open_bytes_in_new_tab(
        self,
        data: bytes,
        filename: str,
        *,
        password: str = "",
        activate: bool = True,
        replace_blank: bool = False,
        replace_tab: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            cur = self.session
            if activate and not cur.tab_summary()["page_count"]:
                st = cur.open_bytes(data, filename, password=password)
                st["tab_id"] = self.active_tab_id
                return st
            new_sess = self.new_session()
            try:
                st = new_sess.open_bytes(data, filename, password=password)
            except Exception:
                new_sess.close()
                raise
            new_tid, replaced = self._place_session(new_sess, activate, replace_blank, replace_tab)
            st["tab_id"] = new_tid
            if replaced:
                st["replaced_blank"] = True
            return st

    def _place_session(
        self, session: DocumentSession, activate: bool, replace_blank: bool, replace_tab: str
    ) -> tuple[str, bool]:
        """Add an opened document, taking over an untouched blank sheet's place when asked.

        Called with the app lock held. The caller vouches for edits that only the window knows about.
        """
        target = self.active_tab_id if activate and replace_blank else replace_tab
        blank = self.tabs.get(target) if target else None
        new_tid = f"tab_{uuid.uuid4().hex[:8]}"
        if blank is None or not blank.is_untouched_blank():
            self.tabs[new_tid] = session
            if activate:
                self._activate_tab(new_tid)
            return new_tid, False
        self.workspace.delete(blank.recovery_id)
        if activate:
            # Keep the tab itself, so its position and a split view stay as they are.
            new_tid = target
            self.tabs[target] = session
        else:
            self.tabs = {new_tid if tid == target else tid: session if tid == target else sess
                         for tid, sess in self.tabs.items()}
        blank.close()
        return new_tid, True

    def switch_tab(self, tab_id: str) -> dict[str, Any]:
        with self._lock:
            if tab_id not in self.tabs:
                raise PDFEngineError("找不到指定的分頁。")
            self._activate_tab(tab_id)
            return self.tabs[tab_id].get_state()

    def close_tab(self, tab_id: Optional[str] = None, *, keep_slot: bool = False) -> dict[str, Any]:
        """Close one document. keep_slot leaves an active tab empty instead of activating a neighbour."""
        with self._lock:
            target = tab_id or self.active_tab_id
            if target not in self.tabs:
                return self.session.get_state()
            self.workspace.delete(self.tabs[target].recovery_id)
            tab_ids = list(self.tabs.keys())
            if len(tab_ids) <= 1 or (keep_slot and target == self.active_tab_id):
                return self.tabs[target].close_document()
            idx = tab_ids.index(target)
            old_sess = self.tabs.pop(target)
            old_sess.close()
            remaining = list(self.tabs.keys())
            if self.active_tab_id == target:
                next_idx = max(0, min(idx - 1, len(remaining) - 1))
                self._activate_tab(remaining[next_idx])
            return self.session.get_state()

    def clear_compare(self) -> None:
        with self._lock:
            old_state = self.compare_state
            self.compare_state = None
        if old_state and old_state.get("dir"):
            shutil.rmtree(old_state["dir"], ignore_errors=True)

    def close(self) -> None:
        self.clear_compare()
        with self._lock:
            for sess in list(self.tabs.values()):
                sess.close()
            self.tabs.clear()
        self.updates.close()
        self.merge_queue.close()
        self.batch_manager.cleanup()
        shutil.rmtree(self.batch_work_dir, ignore_errors=True)
        shutil.rmtree(self.export_dir, ignore_errors=True)

    def prune_downloads(self) -> None:
        """Only remove FoldPDF exports with no remaining consumer, never scan TEMP."""
        with self._lock:
            cutoff = time.monotonic() - self.DOWNLOAD_IDLE_SECONDS
            for ident, used in list(self._download_used.items()):
                if used > cutoff and len(self._download_used) <= self.DOWNLOAD_LIMIT:
                    break
                path = self.downloads[ident][0]
                shared = any(other != ident and value[0] == path for other, value in self.downloads.items())
                if not shared and path.parent == self.export_dir and not path.is_symlink():
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        continue  # Retry when a Windows file lock is released.
                del self.downloads[ident]
                del self._download_used[ident]

    @contextmanager
    def use_download(self, ident: str):
        # Do not hold the app lock while streaming or waiting for a native dialog.
        with self._lock:
            self.prune_downloads()
            entry = self.downloads.get(ident)
            if entry:
                self._download_used.pop(ident, None)
                self._download_users[ident] += 1
        try:
            yield entry
        finally:
            if entry:
                with self._lock:
                    self._download_users[ident] -= 1
                    if not self._download_users[ident]:
                        del self._download_users[ident]
                        self._download_used[ident] = time.monotonic()
                        self.prune_downloads()

    def register_download(self, file_path: Path, filename: str, mime: str = "application/pdf",
                          *, request: Optional[ExitStack] = None) -> str:
        dl_id = uuid.uuid4().hex[:12]
        with self._lock:
            self.downloads[dl_id] = (file_path, filename, mime)
            if request is None:
                self._download_used[dl_id] = time.monotonic()
                self.prune_downloads()
            else:
                # Several tools reopen the result as a document before replying.
                request.enter_context(self.use_download(dl_id))
        return dl_id

    def first_time(self, request_id: Any) -> bool:
        """False when another process sends the same hand-over again because the answer took too long."""
        if not request_id:
            return True
        with self._handovers_lock:  # Not the app lock, which is held while a file is being opened
            known = request_id in self._handovers
            self._handovers[request_id] = None
            while len(self._handovers) > 500:
                self._handovers.pop(next(iter(self._handovers)))
            return not known

    def emit_event(self, kind: str, payload: Optional[dict[str, Any]] = None) -> None:
        with self._lock:
            self.event_seq += 1
            self.last_event = {"seq": self.event_seq, "kind": kind, "payload": payload or {}}


class OpenInOtherWindow(PDFEngineError):
    """Not a fault. The other window shows the document now."""


def _paper(wanted: dict[str, Any]) -> tuple[float, float]:
    """The size of a new sheet in points: a known one, upright or lying, or any in millimetres"""
    if wanted.get("width_mm") is not None:
        try:
            size = float(wanted["width_mm"]), float(wanted["height_mm"])
        except (KeyError, TypeError, ValueError):
            size = 0.0, 0.0
        if not all(20 <= side <= 2000 for side in size):
            raise PDFEngineError("頁面的寬和高請輸入 20 至 2000 mm。")
        return size[0] * MM_TO_PT, size[1] * MM_TO_PT
    key = str(wanted.get("size") or "a4").lower()
    if key not in PAPER_SIZES_PT:
        raise PDFEngineError(f"不支援的紙張尺寸：{wanted.get('size')}")
    width, height = PAPER_SIZES_PT[key]
    return (height, width) if wanted.get("orientation") == "landscape" else (width, height)


def _export_as_shown(session: DocumentSession, target: Path, drawn: Optional[list[dict[str, Any]]]) -> None:
    """A copy of an open document with what is on the screen and not saved yet. The document itself does not change."""
    session.export_assembled_pdf(target)
    if drawn:
        plain = target.with_name(f"{uuid.uuid4().hex[:8]}_plain.pdf")
        target.replace(plain)
        try:
            apply_annotations(plain, target, drawn)
        finally:
            plain.unlink(missing_ok=True)


def _drawn_page(session: DocumentSession, uid: str, drawn: list[dict[str, Any]], scale: float, folder: Path) -> bytes:
    """A picture of one page with what is on the screen and not in the document"""
    with tempfile.TemporaryDirectory(dir=folder) as place:
        page, edited = Path(place) / "page.pdf", Path(place) / "drawn.pdf"
        session.export_page_pdf(uid, page)
        apply_annotations(page, edited, drawn)
        return render_page_png(edited, 0, scale=scale, forms=True)


def _with_pictures(data: dict[str, Any]) -> dict[str, Any]:
    """Copies of a picture name its data, which is sent once (objectLayout.asBody). Here they share it again."""
    pictures = data.get("shared_pictures")
    if not isinstance(pictures, list) or not isinstance(data.get("body"), dict):
        return data
    todo: list[Any] = [data["body"]]
    while todo:
        part = todo.pop()
        if isinstance(part, dict):
            named = part.get("image_base64")
            if isinstance(named, dict):
                number = named.get("shared")
                if not isinstance(number, int) or not 0 <= number < len(pictures):
                    raise PDFEngineError("無效的 JSON 請求格式。")
                part["image_base64"] = pictures[number]
            todo.extend(value for value in part.values() if isinstance(value, (dict, list)))
        else:
            todo.extend(value for value in part if isinstance(value, (dict, list)))
    return data["body"]


class _FoldPDFRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def app_state(self) -> FoldPDFAppState:
        return self.server.app_state  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep console output clean in desktop mode
        return

    def _send_bytes(
        self,
        data: bytes,
        content_type: str,
        status: int = 200,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: Path, mime: str, disposition: str) -> None:
        with path.open("rb") as source:
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(os.fstat(source.fileno()).st_size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Disposition", disposition)
            self.end_headers()
            try:
                shutil.copyfileobj(source, self.wfile, length=256 * 1024)
            except ConnectionError:
                return  # The client closed the preview or cancelled a download.

    def _send_json(self, obj: Any, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(raw, "application/json; charset=utf-8", status=status)

    def _check_token(self, query: dict[str, list[str]]) -> bool:
        hdr = self.headers.get("X-FoldPDF-Token", "")
        qtok = (query.get("token") or [""])[0]
        expected = self.app_state.token
        return secrets.compare_digest(hdr, expected) or secrets.compare_digest(qtok, expected)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > 250 * 1024 * 1024:
            raise PDFEngineError("上傳內容超過單次請求大小限制（250 MB）。")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise PDFEngineError("無效的 JSON 請求格式。") from exc
        if not isinstance(data, dict):
            raise PDFEngineError("請求主體必須為 JSON 物件。")
        return _with_pictures(data)

    def _serve_static(self, path: str) -> None:
        if path == "/favicon.ico":
            fav = _get_brand_dir() / "favicon.ico"
            if fav.is_file():
                self._send_bytes(fav.read_bytes(), "image/x-icon")
                return

        if path.startswith("/brand/"):
            brand_dir = _get_brand_dir().resolve()
            rel = path[len("/brand/"):].lstrip("/")
            target = (brand_dir / rel).resolve()
            if not str(target).startswith(str(brand_dir)) or not target.is_file():
                self._send_json({"error": "找不到品牌資源"}, status=404)
                return
            mime, _ = mimetypes.guess_type(str(target))
            if target.suffix.lower() == ".svg":
                mime = "image/svg+xml"
            elif target.suffix.lower() == ".ico":
                mime = "image/x-icon"
            self._send_bytes(target.read_bytes(), mime or "application/octet-stream")
            return

        web_dir = _get_web_dir()
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (web_dir / rel).resolve()
        if not str(target).startswith(str(web_dir.resolve())) or not target.is_file():
            self._send_json({"error": "找不到資源"}, status=404)
            return

        if target.name == "index.html":
            html = target.read_text(encoding="utf-8")
            bootstrap = json.dumps(
                {
                    "token": self.app_state.token,
                    "appName": APP_NAME,
                    "version": APP_VERSION,
                    "tagline": APP_TAGLINE,
                    "themeMode": _read_theme(),
                    "preferences": self.app_state.workspace.prefs,
                    "paperSizes": PAPER_SIZES_PT,
                    "passwordInput": "password_focus" in self.app_state.native_dialogs,
                    "updatesDisabled": updates_disabled(),
                    "storeApp": is_store_app(),
                    "nativeExit": bool(self.app_state.destroy_window),
                    "canReveal": sys.platform == "win32",
                    "hasNativeDialogs": bool(self.app_state.native_dialogs),
                    "moreWindows": bool(self.app_state.group.open_native),
                    "handoff": bool(self.app_state.handoff),
                    "laterWindow": self.app_state.group.first is not self.app_state,
                },
                ensure_ascii=False,
            )
            inject = f'<script>window.__FOLDPDF_BOOTSTRAP__ = {bootstrap};</script>'
            html = html.replace("<!--__FOLDPDF_BOOTSTRAP__-->", inject)
            self._send_bytes(html.encode("utf-8"), "text/html; charset=utf-8")
            return

        mime, _ = mimetypes.guess_type(str(target))
        self._send_bytes(target.read_bytes(), mime or "application/octet-stream")

    def _resolve_tab_and_session(
        self, query: Optional[dict[str, list[str]]] = None
    ) -> tuple[str, DocumentSession]:
        headers = getattr(self, "headers", None)
        req_tab = ((headers.get("X-FoldPDF-Tab") if headers else None) or "").strip()
        if not req_tab and query:
            req_tab = (query.get("tab") or [""])[0].strip()
        with self.app_state._lock:
            if req_tab:
                sess = self.app_state.tabs.get(req_tab)
                if sess is None:
                    raise PDFEngineError("該分頁已關閉，請重新選擇文件。")
                return req_tab, sess
            return self.app_state.active_tab_id, self.app_state.session

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if not path.startswith("/api/"):
            self._serve_static(path)
            return

        if path == "/api/health":
            self._send_json({"ok": True, "app": APP_NAME, "version": APP_VERSION})
            return

        if not self._check_token(query):
            self._send_json({"error": "無效的存取憑證"}, status=HTTPStatus.UNAUTHORIZED)
            return

        try:
            if path == "/api/info":
                self._send_json(
                    {
                        "app_name": APP_NAME,
                        "version": APP_VERSION,
                        "tagline": APP_TAGLINE,
                        "font_info": get_font_info(),
                        "office": detect_office_capabilities(),
                        "shell_integration": get_shell_integration_status(),
                        "has_native_dialogs": bool(self.app_state.native_dialogs),
                        "ocr_available": is_ocr_available(),
                        "ocr_enabled": self.app_state.is_ocr_enabled(),
                        "ocr_loaded": is_ocr_loaded(),
                    }
                )
                return

            if path == "/api/workspace/performance":
                self._send_json(self.app_state.performance_stats())
                return

            if path == "/api/tool_progress":
                done, pages = self.app_state.tool_progress.get((query.get("id") or [""])[0], (0, 0))
                self._send_json({"done": done, "pages": pages})
                return

            if path == "/api/batch/presets":
                self._send_json({"presets": self.app_state.workspace.batch_presets()})
                return

            if path == "/api/doc/metadata":
                _, sess = self._resolve_tab_and_session(query)
                with sess._lock:
                    if not sess.pages:
                        raise PDFEngineError("目前沒有開啟任何 PDF 文件。")
                    first_src_id = next((p.get("source_id") for p in sess.pages if p.get("source_id") and not p.get("is_blank")), "")
                    if first_src_id and first_src_id in sess.sources:
                        meta_res = read_pdf_metadata(sess.sources[first_src_id], password=sess.source_passwords.get(first_src_id, ""))
                    else:
                        meta_res = {
                            "metadata": {"title": "", "author": "", "subject": "", "keywords": "", "creator": "", "producer": "", "creation_date": "", "mod_date": ""},
                            "has_xmp": False,
                            "extra_keys": [],
                            "pdf_version": "1.7",
                            "is_encrypted": False,
                        }
                self._send_json(meta_res)
                return

            if path == "/api/compare/render":
                cmp_state = self.app_state.compare_state
                req_id = (query.get("id") or [""])[0]
                side = (query.get("side") or ["old"])[0]
                if not cmp_state or (req_id and cmp_state.get("id") != req_id):
                    self._send_json({"error": "比對工作階段已結束或不存在"}, status=404)
                    return
                if side not in ("old", "new"):
                    self._send_json({"error": "無效的比對側別"}, status=400)
                    return
                try:
                    page_idx = int((query.get("page") or ["0"])[0])
                    scale = max(0.3, min(3.0, float((query.get("scale") or ["1.2"])[0])))
                except ValueError:
                    self._send_json({"error": "無效的頁碼或縮放參數"}, status=400)
                    return
                src = cmp_state["old_path"] if side == "old" else cmp_state["new_path"]
                pw = cmp_state["old_password"] if side == "old" else cmp_state["new_password"]
                png = render_page_png(src, page_index=page_idx, scale=scale, password=pw)
                self._send_bytes(
                    png,
                    "image/png",
                    extra_headers={"Cache-Control": "private, max-age=300"},
                )
                return

            if path == "/api/fonts":
                refresh = (query.get("refresh") or ["0"])[0] in ("1", "true", "yes")
                fonts = list_available_fonts(refresh=refresh)
                self._send_json({"fonts": fonts, "count": len(fonts), "default": default_font()[0]})
                return

            if path.startswith("/api/fonts/file/"):
                font_id = path.split("/api/fonts/file/", 1)[1].strip("/")
                fpath = get_font_file_path(font_id)
                if not fpath or not fpath.is_file():
                    self._send_json({"error": "找不到指定的字型檔案"}, status=404)
                    return
                mime = "font/ttf" if fpath.suffix.lower() == ".ttf" else "font/collection"
                self._send_bytes(
                    fpath.read_bytes(),
                    mime,
                    extra_headers={"Cache-Control": "private, max-age=86400"},
                )
                return

            if path == "/api/state":
                # The 450 ms IPC poll only needs a full document after a new event.
                event = self.app_state.last_event
                close_req = self.app_state.close_requested.is_set() and not self.app_state.printing_active.is_set()
                flags = {"close_requested": close_req}
                if self.app_state.settings_changes:
                    flags["settings"] = self.app_state.settings_changes
                if self.app_state.speech_elsewhere:
                    flags["quiet"] = self.app_state.speech_elsewhere
                if self.app_state.dock:
                    flags["dock"] = True
                if self.app_state.arrivals:
                    flags["arrivals"] = True
                if self.app_state.pending_unlocks:
                    flags["unlock_pending"] = True
                # Files opened from Explorer arrive without the window, so it reports an unused blank sheet here.
                if "since" in query:
                    self.app_state.blank_tab = (query.get("blank") or [""])[0]
                if query.get("since") == [str(event.get("seq", 0))]:
                    self._send_json(flags)
                    return
                tab_id, target_sess = self._resolve_tab_and_session(query)
                self._send_json(
                    {
                        "document": dict(target_sess.get_state(),
                                         resume_page=self.app_state.resume_page(target_sess),
                                         resume_view=self.app_state.resume_view(target_sess)),
                        "tabs": self.app_state.get_tabs_state(),
                        "active_tab_id": tab_id,
                        "merge_queue": self.app_state.merge_queue.get_state(),
                        "event": event,
                        **flags,
                    }
                )
                return

            if path.startswith("/api/doc/page/") and path.endswith("/render"):
                parts = path.strip("/").split("/")
                # api / doc / page / <uid> / render
                if len(parts) != 5:
                    self._send_json({"error": "無效的頁面路徑"}, status=400)
                    return
                uid = parts[3]
                scale = float((query.get("scale") or ["1.2"])[0])
                _, sess = self._resolve_tab_and_session(query)
                png = sess.render_page(uid, scale=scale, before=int((query.get("before") or ["0"])[0]))
                self._send_bytes(png, "image/png")
                return

            if path.startswith("/api/doc/page/") and path.endswith("/scan_preview"):
                _, session = self._resolve_tab_and_session(query)
                self._send_json(self._scan_preview(session, path.split("/")[-2], query))
                return

            if path.startswith("/api/doc/page/") and path.endswith("/reader_text"):
                uid = path.split("/")[-2]
                _, session = self._resolve_tab_and_session(query)
                with session._lock:
                    page = next((p for p in session.pages if p["uid"] == uid), None)
                    if not page:
                        raise PDFEngineError("頁面已變更。")
                    sid = page["source_id"]
                    result = {"blocks": [], "rotation": 0} if page["is_blank"] else reader_text(
                        session.sources[sid], page["page_index"], session.source_passwords.get(sid), page["rotation"])
                self._send_json(result)
                return

            if path.startswith("/api/doc/page/") and path.endswith("/text_blocks"):
                parts = path.strip("/").split("/")
                if len(parts) != 5:
                    self._send_json({"error": "無效的頁面路徑"}, status=400)
                    return
                uid = parts[3]
                _, sess = self._resolve_tab_and_session(query)
                st = sess.get_state()
                idx = next((i for i, p in enumerate(st["pages"]) if p["uid"] == uid), -1)
                if idx < 0:
                    self._send_json({"error": "找不到指定的頁面"}, status=404)
                    return
                use_ocr = "line" in query or query.get("ocr") == ["1"]
                if use_ocr and not self.app_state.is_ocr_enabled():
                    self._send_json(
                        {"error": "已在「檔案 → 進階」中停用離線 OCR 引擎，請先重新啟用後再使用。"},
                        status=400,
                    )
                    return
                snap = sess.materialize_temp_pdf()
                try:
                    scanned = query.get("ocr") == ["1"]
                    if "line" in query:
                        turn = {"90": 90, "180": 180, "270": 270}.get((query.get("turn") or [""])[0], 0)
                    else:
                        turn = 0 if scanned else text_turn(snap, idx)
                    if turn:  # Lines are read and changed while they are upright.
                        turn_pages(snap, snap, [idx], -turn)
                    if "line" in query:
                        self._send_json({"uid": uid, "text": recognize_line(snap, idx, query["line"][0])})
                        return
                    blocks = extract_page_text_blocks(snap, idx, ocr=scanned, spots=not scanned)
                    chosen = [[int(i) for i in group.split(",") if i.isdigit()]
                              for group in (query.get("together") or [""])[0].split(";")[:200] if group]
                    add_paragraphs(snap, idx, blocks, chosen=chosen)
                    blocks["uid"] = uid
                    if turn:
                        blocks["turn"] = turn
                        for block in blocks["blocks"]:
                            block["turn"] = turn
                    self._send_json(blocks)
                finally:
                    snap.unlink(missing_ok=True)
                return

            if path == "/api/doc/forms":
                _, sess = self._resolve_tab_and_session(query)
                st = sess.get_state()
                if not st["has_document"]:
                    self._send_json({"fields": []})
                    return
                snap = sess.materialize_temp_pdf()
                try:
                    fields = inspect_form_fields(snap)
                    self._send_json({"fields": fields, "count": len(fields)})
                finally:
                    snap.unlink(missing_ok=True)
                return

            if path == "/api/doc/inline.pdf":
                _, sess = self._resolve_tab_and_session(query)
                snap = sess.materialize_temp_pdf()
                try:
                    self._send_file(snap, "application/pdf", 'inline; filename="FoldPDF_preview.pdf"')
                finally:
                    snap.unlink(missing_ok=True)
                return

            if path == "/api/doc/print_image":
                png = self.app_state.prints.image(query.get("job", [""])[0],
                                                  int(query.get("page", ["0"])[0]), "preview" in query)
                self._send_bytes(png, "image/png")
                return

            if path == "/api/doc/print_view":
                params = {key: values[0] for key, values in query.items()}
                if "job" not in params:
                    _, session = self._resolve_tab_and_session(query)
                    params["job"] = self.app_state.prints.prepare(session, {"revision": session.revision})["id"]
                doc = print_html(self.app_state.prints, self.app_state.token, params)
                self.app_state.close_requested.clear()
                self.app_state.printing_active.set()
                self._send_bytes(doc.encode("utf-8"), "text/html; charset=utf-8")
                return

            if path == "/api/merge/preview":
                try:
                    number, width = (int(query.get(name, [default])[0]) for name, default in (("page", "1"), ("w", "240")))
                except ValueError as exc:
                    raise PDFEngineError("無效的預覽頁碼。") from exc
                self._send_bytes(self.app_state.merge_queue.preview(query.get("id", [""])[0], number, width), "image/png")
                return

            if path == "/api/batch/preview":
                try:
                    number = int(query.get("page", ["1"])[0])
                except ValueError as exc:
                    raise PDFEngineError("無效的預覽頁碼。") from exc
                try:
                    angle = float(query["angle"][0]) if "angle" in query else None
                except ValueError as exc:
                    raise PDFEngineError("角度格式無效。") from exc
                png, width, height, *found = self.app_state.batch_manager.preview(
                    query.get("id", [""])[0], number, thumbnail=query.get("thumb") == ["1"],
                    job_id=query.get("job", [""])[0],
                    mono={"mode": query["mono"][0], "level": query.get("level", ["normal"])[0],
                          "dots": query.get("dots") == ["1"], "enhance": query.get("enhance") == ["1"]}
                    if query.get("mono") else None,
                    scan={"straighten": query.get("straighten") == ["1"], "clean": query.get("clean", [""])[0],
                          "edges": query.get("edges") == ["1"], "white": query.get("white") == ["1"], "angle": angle}
                    if query.get("scan") else None,
                )
                try:
                    self._send_bytes(png, "image/png", extra_headers={
                        "X-Page-Width": str(width), "X-Page-Height": str(height),
                        **({"X-Scan-Found": json.dumps(found[0])} if found else {}),
                    })
                except ConnectionError:
                    pass  # A new selection cancelled the prior preview.
                return

            if path == "/api/batch/queue":
                self._send_json(
                    {
                        "queue": self.app_state.batch_manager.get_queue(),
                        "active_job": self.app_state.batch_manager.get_active_job(),
                        "operations": BATCH_OPERATIONS,
                    }
                )
                return

            if path.startswith("/api/batch/jobs/"):
                job_id = path.split("/api/batch/jobs/", 1)[1].strip("/")
                self._send_json({"job": self.app_state.batch_manager.get_job(job_id)})
                return

            if path.startswith("/api/download/"):
                dl_id = path.split("/api/download/", 1)[1].strip("/")
                with self.app_state.use_download(dl_id) as entry:
                    if not entry or not entry[0].is_file():
                        self._send_json({"error": "下載項目已過期或不存在"}, status=404)
                        return
                    file_path, filename, mime = entry
                    quoted = urllib.parse.quote(filename)
                    self._send_file(file_path, mime, f"attachment; filename*=UTF-8''{quoted}")
                return

            self._send_json({"error": "未知的 API 路徑"}, status=404)
        except PasswordRequiredError as exc:
            self._send_json({"error": str(exc), "code": "PASSWORD_REQUIRED"}, status=401)
        except (PDFEngineError, MissingGlyphError) as exc:
            logging.warning("GET %s error: %s", path, exc)
            self._send_json({"error": str(exc)}, status=400)
        except FileNotFoundError:
            # The tab was closed, or the page replaced, while it was still being read.
            logging.warning("GET %s: the document is gone", path)
            self._send_json({"error": "頁面已變更。"}, status=409)
        except Exception as exc:
            logging.exception("GET %s internal error", path)
            self._send_json({"error": f"伺服器內部錯誤：{exc}"}, status=500)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if not self._check_token(query):
            # Closing with unread data resets the connection, and Windows then drops the answer as well.
            try:
                self.connection.settimeout(2)
                self.rfile.read(max(0, min(int(self.headers.get("Content-Length") or 0), 65536)))
            except (OSError, ValueError):
                pass
            self._send_json({"error": "無效的存取憑證"}, status=HTTPStatus.UNAUTHORIZED)
            return

        try:
            body = self._read_json_body()
            with ExitStack() as self.request_resources:
                result = self._dispatch_post(path, body)
                if path in ("/api/doc/embedded_image", "/api/doc/page/capture", "/api/doc/page/drawn", "/api/clipboard/picture") and isinstance(result, bytes):
                    self._send_bytes(result, "image/png")
                    return
                if isinstance(result, dict) and result.get("saved_path"):
                    self.app_state.saved_paths.append(str(result["saved_path"]))
                if isinstance(result, dict) and "document" in result and "tabs" not in result:
                    result["tabs"] = self.app_state.get_tabs_state()
                    if "active_tab_id" not in result:
                        req_tab = (self.headers.get("X-FoldPDF-Tab") or "").strip()
                        result["active_tab_id"] = (
                            req_tab if req_tab and req_tab in self.app_state.tabs else self.app_state.active_tab_id
                        )
                self._send_json(result)
        except PasswordRequiredError as exc:
            self._send_json({"error": str(exc), "code": "PASSWORD_REQUIRED"}, status=401)
        except DocumentLockedError as exc:
            self._send_json({"error": str(exc), "code": "LOCKED"}, status=400)
        except OperationCancelled as exc:
            self._send_json({"error": str(exc), "code": "CANCELLED"}, status=400)
        except OpenInOtherWindow as exc:
            self._send_json({"error": str(exc), "code": "OTHER_WINDOW"}, status=400)
        except (PDFEngineError, MissingGlyphError, UpdateError) as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            self._send_json({"error": f"處理請求時發生錯誤：{exc}"}, status=500)

    @contextmanager
    def _tracked(self, body: dict[str, Any]):
        """Publish the progress of a long operation, and end it between two pages when the user asks."""
        progress_id = str(body.get("progress_id") or "")[:64]
        if not progress_id:
            yield None
            return
        running, stops = self.app_state.tool_progress, self.app_state.tool_stops

        def report(done: float, pages: int) -> None:
            if progress_id in stops:
                raise OperationCancelled()
            running[progress_id] = (done, pages)

        try:
            yield report
            if progress_id in stops:
                raise OperationCancelled()  # Asked during the last page. The result has not been used yet.
        finally:
            running.pop(progress_id, None)

    def _scan_preview(self, session: DocumentSession, uid: str, query: dict[str, list[str]]) -> dict[str, Any]:
        """One page as the scan tool would leave it. The document itself does not change."""
        with session._lock:
            page = next((p for p in session.pages if p["uid"] == uid), None)
            if not page:
                raise PDFEngineError("頁面已變更。")
            sources, passwords = session.sources.copy(), session.source_passwords.copy()
            page = dict(page)
        straighten, edges, white = (query.get(name) == ["1"] for name in ("straighten", "edges", "white"))
        clean = query.get("clean", [""])[0]
        try:
            angle = float(query["angle"][0]) if "angle" in query else None
        except ValueError as exc:
            raise PDFEngineError("角度格式無效。") from exc
        check_scan_options(straighten, angle, clean, edges, white)
        with tempfile.TemporaryDirectory(dir=self.app_state.export_dir) as folder:
            current = Path(folder) / "page.pdf"
            assemble_document(sources, [page], current, source_passwords=passwords)
            current, found = scan_page(self.app_state.scan_results, scan_key(page), current, Path(folder), dict(
                straighten=straighten, angle=angle, clean=clean, edges=edges, white=white))
            png = render_page_png(current, 0, scale=min(3.0, 1900 / max(page["width"], page["height"], 1)), forms=True)
        return {"found": found, "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}

    @staticmethod
    def _copy_output(temp_output: Path, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        # A failed copy must not truncate an existing document.
        with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as fp:
            tmp = Path(fp.name)
        try:
            shutil.copyfile(temp_output, tmp)
            tmp.replace(dst)
        finally:
            tmp.unlink(missing_ok=True)

    def _save_or_download(
        self,
        temp_output: Path,
        default_filename: str,
        *,
        target_path: Optional[str] = None,
        mime: str = "application/pdf",
        use_native_save_dialog: bool = False,
        download_id: Optional[str] = None,
        protected_source: str = "",
    ) -> dict[str, Any]:
        saved_to = ""
        chosen = (target_path or "").strip()
        if not chosen and use_native_save_dialog and "save_file" in self.app_state.native_dialogs:
            chosen = self.app_state.native_dialogs["save_file"](default_filename) or ""
            if not chosen:
                if download_id is None and temp_output.parent == self.app_state.export_dir:
                    temp_output.unlink(missing_ok=True)
                return {"cancelled": True}

        if chosen:
            dst = Path(chosen)
            if protected_source and dst.resolve() == Path(protected_source).resolve():
                if download_id is None and temp_output.parent == self.app_state.export_dir:
                    temp_output.unlink(missing_ok=True)
                raise PDFEngineError("請為 OCR 結果選擇其他檔名或位置，以保留原始 PDF。")
            try:
                self._copy_output(temp_output, dst)
            except OSError:
                if download_id is None and temp_output.parent == self.app_state.export_dir:
                    temp_output.unlink(missing_ok=True)
                raise
            saved_to = str(dst)

        dl_id = download_id or self.app_state.register_download(
            temp_output, default_filename, mime=mime, request=self.request_resources)
        return {
            "cancelled": False,
            "saved_path": saved_to,
            "download_id": dl_id,
            "download_url": f"/api/download/{dl_id}?token={self.app_state.token}",
            "filename": default_filename,
            "size_bytes": temp_output.stat().st_size,
        }

    def _export_word(self, session, body):
        app = self.app_state
        with session._lock:
            if session.revision != body.get("revision"):
                raise PDFEngineError("文件已變更，請重新開啟 Word 匯出。")
            indices = parse_page_ranges(str(body.get("pages", "")), len(session.pages))
            name = (Path(session.doc_name).stem or "FoldPDF") + "_匯出.docx"
        app.word.start(body.get("job"), len(indices))
        try:
            destination = None
            picker = app.native_dialogs.get("save_file")
            if body.get("use_dialog") and picker:
                destination = picker(name)
                if not destination:
                    return {"cancelled": True}
                destination = Path(destination)
                if destination.suffix.lower() != ".docx":
                    raise PDFEngineError("請選用 .docx 副檔名，避免覆寫其他格式的檔案。")
                stamp = session.file_stamp(destination)
            app.word.update(0)
            with tempfile.TemporaryDirectory(dir=app.export_dir) as folder:
                snapshot = Path(folder) / "source.pdf"
                with session._lock:
                    if session.revision != body["revision"]:
                        raise PDFEngineError("文件已變更，請重新開啟 Word 匯出。")
                    session.export_assembled_pdf(snapshot, mark_clean=False)
                output = Path(folder) / "export.docx"
                summary = word_export.export_docx(
                    snapshot, output, indices, mode=body.get("mode", "editable"),
                    ocr=bool(body.get("ocr", True)) and app.is_ocr_enabled(),
                    annotations=body.get("annotations") or [],
                    progress=app.word,
                )
                app.word.update(len(indices))
                if destination and session.file_stamp(destination) != stamp:
                    raise PDFEngineError("匯出期間目標檔案已變更，請重新選擇位置。")
                if destination:
                    self._copy_output(output, destination)
                    return {"saved_path": str(destination), "summary": summary}
                download = app.export_dir / f"word_{uuid.uuid4().hex}.docx"
                output.replace(download)
                return {**self._save_or_download(download, name, mime=word_export.MIME), "summary": summary}
        except word_export.Cancelled:
            return {"cancelled": True}
        except PermissionError as exc:
            raise PDFEngineError("無法寫入 Word 文件。請確認檔案已關閉，或選擇其他位置。") from exc
        finally:
            app.word.finish()

    def _tell_other_windows(self) -> None:
        app = self.app_state
        with app._lock:
            for other in app.group.others(app):
                other.settings_changes += 1

    def _window_request(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        app = self.app_state
        if path == "/api/window/move":
            over = app.move_window() if app.move_window else None
            return {"dock": bool(over) and app.let_go(*over)}
        if path == "/api/window/dock":
            if body.get("cancel"):
                app.dock = None
                return {"ok": True}
            tabs, handoff = body.get("tabs"), body.get("handoff")
            if not isinstance(tabs, list) or not all(isinstance(t, str) for t in tabs) or not isinstance(handoff, dict):
                raise PDFEngineError("分頁已變更，請再試一次。")
            app.dock_tabs(tabs, handoff)
            return {"ok": True}
        if path == "/api/window/arrivals":
            with app._lock:
                arrivals, app.arrivals = app.arrivals, []
                return {"arrivals": arrivals, "tabs": app.get_tabs_state(), "active_tab_id": app.active_tab_id}
        if path == "/api/window/handoff":
            with app._lock:
                handoff, app.handoff = app.handoff, None
            return {"handoff": handoff}
        if path == "/api/window/shared":
            with app._lock:
                if body.get("focused"):
                    app.group.used(app)
                return {"preferences": app.workspace.prefs, "theme": _read_theme(), "windows": len(app.group.windows),
                        "merge_queue": app.merge_queue.get_state()}
        if path == "/api/window/detach":
            tabs, handoff = body.get("tabs"), body.get("handoff")
            if not isinstance(tabs, list) or not all(isinstance(t, str) for t in tabs) or not isinstance(handoff, dict):
                raise PDFEngineError("分頁已變更，請再試一次。")
            app.detach(tabs, handoff, follow=body.get("follow") is True, split_stays=body.get("split_stays") is True)
            return {"document": app.session.get_state()}
        if path == "/api/window/new":
            app.new_window()
            return {"ok": True}
        raise PDFEngineError("找不到指定的功能。")

    # What each operation does to the open document. The rest reads it, or makes another file from its pages.
    CHANGES = {
        **dict.fromkeys(("/api/doc/insert", "/api/doc/insert_blank", "/api/doc/reorder", "/api/doc/rotate",
                         "/api/doc/delete", "/api/doc/bookmarks", "/api/dialogs/pick_insert_file"), "assemble"),
        **dict.fromkeys(["/api/doc/metadata"] + ["/api/tools/" + name for name in (
            "ocr", "crop_resize", "watermark", "header_footer", "compress", "mono", "scan_fix", "protect", "redact")], "modify"),
        "/api/tools/fill_forms": "form",
    }

    def _require_allowed(self, path: str, body: dict[str, Any], session: DocumentSession) -> None:
        """The limits the author of a document has set hold for every way to change it."""
        if path == "/api/tabs/copy_pages":
            target = self.app_state.tabs.get(body.get("target_tab_id"))
            if target:
                target.require("assemble")
            if body.get("move") is True:
                session.require("assemble")
        elif path in ("/api/tools/annotate", "/api/doc/save"):
            for item in body.get("annotations") or []:
                session.require("modify" if item.get("type") == "text_edit" else "annotate")
        elif path == "/api/tools/unprotect":
            if not body.get("path") and not body.get("data_base64") and not session.unlock(str(body.get("password") or "")):
                session.require("modify")
        elif path == "/api/tools/split_extract":
            if (body.get("preview_only") or body.get("apply_to_session")) and not body.get("open_in_new_tab"):
                session.require("assemble")
        elif path in self.CHANGES:
            session.require(self.CHANGES[path])

    def _dispatch_post(self, path: str, body: dict[str, Any]) -> dict[str, Any] | bytes:
        req_tab_id, session = _FoldPDFRequestHandler._resolve_tab_and_session(self)
        if body.get("expected_tab_id") and body["expected_tab_id"] != req_tab_id:
            raise PDFEngineError("文件已切換，請回到原分頁再操作。")
        queue = self.app_state.merge_queue
        self._require_allowed(path, body, session)
        if isinstance(body.get("annotations"), list):
            body["annotations"] = session.on_pages(body["annotations"])

        if path in ("/api/update/check", "/api/update/download", "/api/update/progress", "/api/update/cancel"):
            return self.app_state.updates.request(path.rsplit("/", 1)[1], body.get("id"),
                                                  bool(self.app_state.destroy_window))

        if path == "/api/help/open_manual_pdf":
            manual_pdf = _get_manual_pdf_path()
            if not manual_pdf:
                raise PDFEngineError("找不到隨附的離線 PDF 使用手冊，請先使用內建網頁版使用手冊。")
            doc = self.app_state.open_in_new_tab(manual_pdf, display_name="FoldPDF-使用手冊.pdf")
            return {"document": doc}

        if path == "/api/speech/start":
            with self.app_state._lock:
                for other in self.app_state.group.others(self.app_state):
                    other.speech_elsewhere += 1
            return {"ok": True}
        if path == "/api/speech/settings":
            if sys.platform != "win32":
                raise PDFEngineError("目前環境無法開啟 Windows 設定。")
            os.startfile("ms-settings:speech")
            return {"ok": True}

        if path.startswith("/api/window/"):
            return self._window_request(path, body)

        if path.startswith("/api/workspace/"):
            app = self.app_state
            ws = app.workspace
            if path == "/api/workspace/settings":
                prefs = ws.preferences(body)
                self._tell_other_windows()
                perf = app.apply_performance_prefs()
                return {"preferences": prefs, "performance": perf}
            if path == "/api/workspace/release_memory":
                return app.release_memory()
            if path == "/api/workspace/stamps":
                return {"stamps": ws.stamps(body)}
            if path == "/api/workspace/signature":
                return {"signatures": ws.signature(body) if body else ws.signatures}
            if path == "/api/workspace/position":
                with app._lock:
                    target = app.tabs.get(body.get("tab_id"))
                    if target:
                        with target._lock:
                            number = body.get("page")
                            if (not target.private_source and not target.dirty and type(number) is int
                                    and 1 <= number <= len(target.pages)
                                    and target.pages[number - 1]["uid"] == body.get("uid")):
                                ws.reading_page(target.origin_path, number, body.get("view"))
                return {"ok": True}
            if path == "/api/workspace/recent":
                target_path = None
                if body:
                    action = body.get("action")
                    target_path = body.get("path")
                    if action == "pin_path" and not target_path:
                        with app._lock:
                            cur = app.session
                            if cur and not cur.private_source and cur.origin_path:
                                target_path = str(cur.origin_path)
                    ws.update_recent(action, body.get("id"), path=target_path)
                res = {"recent": ws.recent_entries()}
                if target_path:
                    res["pinned"] = ws.is_pinned(target_path)
                return res
            if path == "/api/workspace/recoveries":
                return {"recoveries": ws.available()}
            if path == "/api/workspace/checkpoint":
                with app._lock:
                    target = app.tabs.get(body.get("tab_id"))
                    if not target or app.exit_allowed.is_set():
                        return {"status": "stale"}
                    return {"status": ws.checkpoint(target, body)}
            if path == "/api/workspace/recover":
                ident = body.get("id")
                with app._lock:
                    if body.get("discard"):
                        if ident in ws.active:
                            raise PDFEngineError("文件已開啟。")
                        ws.delete(ident)
                        return {"ok": True}
                    restored = app.new_session()
                    try:
                        edits = ws.restore(ident, restored)
                    except Exception:
                        restored.close()
                        raise
                    if not session.pages:
                        session.close()
                    else:
                        app._activate_tab(f"tab_{uuid.uuid4().hex[:8]}")
                    app.tabs[app.active_tab_id] = restored
                    return {"document": restored.get_state(), "edits": edits}
            if path == "/api/workspace/exit":
                app.close_requested.clear()
                if body.get("cancel"):
                    return {"ok": True, "windows": len(app.group.windows)}
                with app._lock:
                    if not app.destroy_window or body.get("tabs") != app.get_tabs_state():
                        raise PDFEngineError("文件狀態已變更，請重新確認。")
                    if body.get("discard") is not True and any(s.dirty for s in app.tabs.values()):
                        raise PDFEngineError("還有文件尚未儲存。")
                    if body.get("update"):
                        if app.group.others(app):
                            raise PDFEngineError("更新會關閉所有視窗。請先關閉其他 FoldPDF 視窗，再更新。")
                        # A failed launch must keep the window, changes and recovery drafts intact.
                        app.updates.request("apply", body["update"], True)
                    for current in app.tabs.values():
                        try:
                            ws.delete(current.recovery_id)
                        except OSError:
                            logging.warning("無法移除復原草稿。")
                    app.exit_allowed.set()
                    threading.Timer(0.15, app.destroy_window).start()
                    return {"ok": True}

        if path == "/api/preferences/theme":
            mode = body.get("mode")
            try:
                _save_theme(mode)
            except OSError as exc:
                raise PDFEngineError("無法儲存主題，請檢查本機設定資料夾的寫入權限。") from exc
            self._tell_other_windows()
            return {"mode": mode}

        # --- Keep-alive heartbeat & graceful shutdown for standalone app window ---
        if path == "/api/heartbeat":
            self.app_state.last_heartbeat = time.time()
            self.app_state.prune_downloads()
            return {"ok": True}

        if path == "/api/shutdown":
            self.app_state.shutdown_event.set()
            return {"ok": True}

        # --- IPC from secondary processes ---
        if path == "/api/password-focus":
            callback = self.app_state.native_dialogs.get("password_focus")
            if callback and isinstance(body.get("focused"), bool):
                try:
                    callback(body["focused"])
                except (AttributeError, OSError, RuntimeError):
                    pass  # Unsupported input method / closing native window.
            return {"ok": True}
        if path == "/api/ipc/next-unlock":
            with self.app_state._lock:
                pending = self.app_state.pending_unlocks
                target = next(iter(pending), "")
                pending.pop(target, None)
                return {"path": target}
        if path == "/api/ipc/enqueue":
            mode = body.get("mode", "merge")
            paths = [p for p in (body.get("paths") or []) if p]
            if not self.app_state.first_time(body.get("request_id")):
                return {"ok": True, "mode": mode, "repeated": True}
            # Explorer talks to the first window only.
            single = mode == "open" and len(paths) == 1 and Path(paths[0]).is_file()
            window = self.app_state.window_for(paths[0]) if single else self.app_state.group.current()
            if mode == "activate" or not paths:
                if window.on_activate_window:
                    window.on_activate_window()
                return {"ok": True, "mode": "activate"}
            if single:
                state = window.open_external_file(paths[0])
                if state is not None:
                    window.emit_event("open", {
                        "path": paths[0], "already_open": bool(state.get("already_open")),
                        "replaced_blank": bool(state.get("replaced_blank")),
                    })
                if window.on_activate_window:
                    window.on_activate_window()
                if state is None:
                    return {"ok": True, "mode": "open", "password_required": True}
                return {"ok": True, "mode": "open", "document": state}
            q_state = queue.add_paths(paths, recursive=False, from_external=True)
            window.emit_event(
                "merge",
                {"count": q_state["count"], "incoming_seq": q_state["incoming_seq"]},
            )
            if window.on_activate_window:
                window.on_activate_window()
            return {"ok": True, "mode": "merge", "merge_queue": q_state}

        if path == "/api/clipboard/picture":
            # A menu has no paste event, and WebView2 would ask for permission first.
            data = clipboard_picture()
            return data if data else {"empty": data is not None}

        # --- Native dialog helpers (desktop mode) ---
        if path == "/api/dialogs/pick_open_pdf":
            picker = self.app_state.native_dialogs.get("open_pdf")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，請直接使用檔案選擇器或拖放檔案。")
            selected = picker()
            if not selected:
                return {"cancelled": True}
            p = selected[0] if isinstance(selected, (list, tuple)) else selected
            use_new_tab = bool(body.get("new_tab", False))
            keep_active = bool(body.get("keep_active", False))
            blank_options = {"replace_blank": bool(body.get("replace_blank")), "replace_tab": str(body.get("replace_tab") or "")}
            try:
                state = (
                    self.app_state.open_in_new_tab(p, activate=not keep_active, **blank_options)
                    if (use_new_tab or keep_active)
                    else session.open_path(p)
                )
                out = {"cancelled": False, "document": state}
                if keep_active and state.get("tab_id"):
                    out["split_tab_id"] = state["tab_id"]
                    out["tab_id"] = state["tab_id"]
                    out["active_tab_id"] = self.app_state.active_tab_id
                return out
            except PasswordRequiredError:
                return {"cancelled": False, "password_required": True, "path": str(p)}

        if path == "/api/download/save_as":
            dl_id = str(body.get("download_id") or "").strip()
            with self.app_state.use_download(dl_id) as entry:
                if not entry or not entry[0].is_file():
                    return {"gone": True}
                file_path, filename, mime = entry
                return self._save_or_download(
                    file_path, filename, download_id=dl_id,
                    target_path=body.get("target_path"),
                    mime=mime,
                    use_native_save_dialog=bool(body.get("use_dialog", True)),
                )

        if path == "/api/dialogs/pick_merge_files":
            picker = self.app_state.native_dialogs.get("open_merge_files")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，請直接使用檔案選擇器或拖放檔案。")
            selected = picker()
            if not selected:
                return {"cancelled": True}
            q_state = queue.add_paths(selected, recursive=False)
            return {"cancelled": False, "merge_queue": q_state}

        if path == "/api/dialogs/pick_merge_folder":
            picker = self.app_state.native_dialogs.get("open_folder")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，請直接拖放資料夾或選取多個檔案。")
            folder = picker()
            if not folder:
                return {"cancelled": True}
            f_path = folder[0] if isinstance(folder, (list, tuple)) else folder
            q_state = queue.add_paths([f_path], recursive=bool(body.get("recursive", False)))
            return {"cancelled": False, "merge_queue": q_state}

        if path == "/api/dialogs/pick_insert_file":
            picker = self.app_state.native_dialogs.get("open_pdf")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，請直接使用檔案選擇器。")
            selected = picker()
            if not selected:
                return {"cancelled": True}
            p = selected[0] if isinstance(selected, (list, tuple)) else selected
            state = session.insert_path(
                p,
                at_index=body.get("at_index"),
                image_page_mode=str(body.get("image_page_mode", "a4")),
            )
            return {"cancelled": False, "filename": Path(p).name, "document": state}

        if path == "/api/dialogs/pick_compare_file":
            picker = self.app_state.native_dialogs.get("open_pdf")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，請直接使用檔案選擇器。")
            selected = picker()
            if not selected:
                return {"cancelled": True}
            p = Path(selected[0] if isinstance(selected, (list, tuple)) else selected)
            if p.suffix.lower() != ".pdf":
                raise PDFEngineError("檔案比對目前僅支援 PDF 檔案。")
            return {"cancelled": False, "path": str(p), "filename": p.name}

        if path == "/api/dialogs/pick_batch_files":
            picker = self.app_state.native_dialogs.get("open_batch_pdfs") or self.app_state.native_dialogs.get("open_merge_files")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，請直接使用檔案選擇器或拖放 PDF。")
            selected = picker()
            if not selected:
                return {"cancelled": True}
            res = self.app_state.batch_manager.add_paths(list(selected), recursive=False)
            return {"cancelled": False, **res}

        if path == "/api/dialogs/pick_batch_folder":
            picker = self.app_state.native_dialogs.get("open_folder")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，請直接使用資料夾選擇器或拖放 PDF。")
            folder = picker()
            if not folder:
                return {"cancelled": True}
            f_path = folder[0] if isinstance(folder, (list, tuple)) else folder
            res = self.app_state.batch_manager.add_paths(
                folder=f_path,
                recursive=bool(body.get("recursive", False)),
                images=bool(body.get("images", False)),
            )
            return {"cancelled": False, "folder": str(f_path), **res}

        if path == "/api/dialogs/pick_batch_output_dir":
            picker = self.app_state.native_dialogs.get("open_output_folder") or self.app_state.native_dialogs.get("open_folder")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，結果將自動打包為 ZIP 供下載。")
            folder = picker()
            if not folder:
                return {"cancelled": True}
            f_path = folder[0] if isinstance(folder, (list, tuple)) else folder
            return {"cancelled": False, "output_dir": str(f_path)}

        if path == "/api/batch/queue/add_paths":
            return self.app_state.batch_manager.add_paths(
                paths=body.get("paths") or [],
                folder=body.get("folder") or None,
                recursive=bool(body.get("recursive", False)),
                images=bool(body.get("images", False)),
            )

        if path == "/api/batch/queue/upload":
            files = body.get("files") or []
            if not isinstance(files, list) or not files:
                raise PDFEngineError("請選擇至少一個 PDF 檔案。")
            return self.app_state.batch_manager.add_uploaded_files(files)

        if path == "/api/batch/queue/remove":
            item_id = str(body.get("id") or "")
            return {"queue": self.app_state.batch_manager.remove_item(item_id)}

        if path == "/api/batch/queue/clear":
            return {"queue": self.app_state.batch_manager.clear_queue()}

        if path == "/api/batch/presets":
            return {"presets": self.app_state.workspace.batch_presets(body)}

        if path == "/api/batch/start":
            job = self.app_state.batch_manager.start_job(
                operation=str(body.get("operation") or ""),
                options=body.get("options") or {},
                steps=body.get("steps") if "steps" in body else None,
                output_dir=str(body.get("output_dir") or ""),
                suffix=body.get("suffix"),
                item_ids=body.get("item_ids") or None,
            )
            return {"job": job}

        if path.startswith("/api/batch/jobs/") and path.endswith("/cancel"):
            job_id = path[len("/api/batch/jobs/"):-len("/cancel")].strip("/")
            return {"job": self.app_state.batch_manager.cancel_job(job_id)}

        if path == "/api/batch/save_zip":
            job_id = str(body.get("job_id") or "")
            zip_path, zip_name = self.app_state.batch_manager.get_job_zip(job_id)
            return self._save_or_download(
                zip_path,
                zip_name,
                target_path=body.get("target_path"),
                mime="application/zip",
                use_native_save_dialog=bool(body.get("use_dialog", True)),
            )

        if path == "/api/tool_cancel":
            self.app_state.tool_stops.append(str(body.get("id") or "")[:64])
            return {"ok": True}

        if path == "/api/batch/save_folder":
            job_id = str(body.get("job_id") or "")
            self.app_state.batch_manager.get_job_zip(job_id)
            picker = self.app_state.native_dialogs.get("open_output_folder") or self.app_state.native_dialogs.get("open_folder")
            if not picker:
                raise PDFEngineError("目前處於瀏覽器模式，請改為下載 ZIP。")
            folder = picker()
            if not folder:
                return {"cancelled": True}
            chosen = folder[0] if isinstance(folder, (list, tuple)) else folder
            return {"cancelled": False, "saved_path": str(self.app_state.batch_manager.save_results(job_id, chosen))}

        if path == "/api/batch/open_output_dir":
            target = Path(str(body.get("output_dir") or ""))
            if not target.is_dir():
                raise PDFEngineError("找不到輸出資料夾。")
            if sys.platform == "win32":
                os.startfile(str(target))
            return {"ok": True, "output_dir": str(target)}

        if path == "/api/compare/clear":
            self.app_state.clear_compare()
            return {"ok": True}

        if path == "/api/compare/report":
            cmp_state = self.app_state.compare_state
            if not cmp_state or not cmp_state.get("result"):
                raise PDFEngineError("目前沒有可供匯出的比對結果。")
            html_text = build_compare_report_html(cmp_state["result"])
            old_stem = Path(cmp_state["result"].get("old_name") or "舊版").stem
            new_stem = Path(cmp_state["result"].get("new_name") or "新版").stem
            out_file = self.app_state.export_dir / f"compare_report_{uuid.uuid4().hex[:10]}.html"
            out_file.write_text(html_text, encoding="utf-8")
            default_name = f"比對報告_{old_stem}_vs_{new_stem}.html"
            return self._save_or_download(
                out_file,
                default_name,
                target_path=body.get("target_path"),
                mime="text/html; charset=utf-8",
                use_native_save_dialog=bool(body.get("use_dialog", False)),
            )

        if path == "/api/compare/run":
            app = self.app_state
            cmp_dir = Path(tempfile.mkdtemp(prefix="foldpdf_cmp_", dir=app.export_dir))

            def _stage_side(prefix: str) -> tuple[Path, str, str]:
                source = str(body.get(f"{prefix}_source") or "").strip()
                pw = str(body.get(f"{prefix}_password") or "")
                dst = cmp_dir / f"{prefix}.pdf"
                if source == "current":
                    with app._lock:
                        cur = app.session
                    if not cur.tab_summary()["page_count"]:
                        raise PDFEngineError("目前分頁沒有開啟任何 PDF 文件。")
                    cur.export_assembled_pdf(dst)
                    return dst, cur.doc_name or f"{prefix}.pdf", ""
                if source.startswith("tab:"):
                    tid = source.split(":", 1)[1]
                    with app._lock:
                        target_sess = app.tabs.get(tid)
                    if not target_sess or not target_sess.tab_summary()["page_count"]:
                        raise PDFEngineError("找不到指定的已開啟分頁。")
                    _export_as_shown(target_sess, dst, body.get(f"{prefix}_annotations"))
                    return dst, target_sess.doc_name or f"{prefix}.pdf", ""
                raw_path = str(body.get(f"{prefix}_path") or "").strip()
                if raw_path:
                    p = Path(raw_path)
                    if not p.is_file():
                        raise PDFEngineError(f"找不到要比較的檔案：{p}")
                    if p.suffix.lower() != ".pdf":
                        raise PDFEngineError("檔案比對目前僅支援 PDF 檔案。")
                    shutil.copyfile(p, dst)
                    return dst, p.name, pw
                b64 = body.get(f"{prefix}_data_base64")
                if b64:
                    fname = str(body.get(f"{prefix}_filename") or f"{prefix}.pdf")
                    if Path(fname).suffix.lower() != ".pdf":
                        raise PDFEngineError("檔案比對目前僅支援 PDF 檔案。")
                    dst.write_bytes(base64.b64decode(b64))
                    return dst, fname, pw
                raise PDFEngineError("請先分別選擇「舊版 PDF」與「新版 PDF」再開始比對。")

            try:
                old_pdf, old_name, old_pw = _stage_side("old")
                new_pdf, new_name, new_pw = _stage_side("new")
                with self._tracked(body) as progress:
                    result = compare_pdfs(
                        old_pdf,
                        new_pdf,
                        old_name=old_name,
                        new_name=new_name,
                        old_password=old_pw,
                        new_password=new_pw,
                        ignore_whitespace=bool(body.get("ignore_whitespace", True)),
                        visual_diff=bool(body.get("visual_diff", True)),
                        progress=progress,
                    )
            except Exception:
                shutil.rmtree(cmp_dir, ignore_errors=True)
                raise

            cmp_id = f"cmp_{uuid.uuid4().hex[:10]}"
            app.clear_compare()
            with app._lock:
                app.compare_state = {
                    "id": cmp_id,
                    "dir": cmp_dir,
                    "old_path": old_pdf,
                    "new_path": new_pdf,
                    "old_password": old_pw,
                    "new_password": new_pw,
                    "result": result,
                }
            return {"compare_id": cmp_id, **result}

        # --- Multi-tab management ---
        if path == "/api/tabs/close_all":
            app = self.app_state
            with app._lock:
                if body.get("tabs") != app.get_tabs_state():
                    raise PDFEngineError("分頁已變更，請重新確認。")
                keep = body.get("keep_tab_id")
                if keep is not None and keep not in app.tabs:
                    raise PDFEngineError("找不到要保留的分頁。")
                closing = [tid for tid in app.tabs if tid != keep]
                if not body.get("discard") and any(app.tabs[tid].dirty for tid in closing):
                    raise PDFEngineError("尚有文件未儲存。")
                for tid in closing:
                    app.close_tab(tid)
                return {"document": app.session.get_state()}

        if path == "/api/doc/new":
            app = self.app_state
            with app._lock:
                names = {s.doc_name.casefold() for s in app.tabs.values() if s.pages}
                if app.session.pages:
                    app._activate_tab("tab_" + uuid.uuid4().hex[:8])
                    app.tabs[app.active_tab_id] = app.new_session()
                name = "未命名文件.pdf"
                number = 1
                while name in names:
                    number += 1
                    name = f"未命名文件 ({number}).pdf"
                return {"document": app.session.new_blank_document(name, _paper(body))}

        if path == "/api/saved/reveal":
            # Only what was saved from here
            target = str(body.get("path") or "")
            if target not in self.app_state.saved_paths:
                raise PDFEngineError("找不到這次儲存的檔案。")
            show_in_folder(target)
            return {"ok": True}

        if path == "/api/doc/reveal":
            if sys.platform != "win32" or not session.origin_path:
                raise PDFEngineError("這份文件沒有可開啟的本機位置。")
            folder = Path(session.origin_path).parent
            if not folder.is_dir():
                raise PDFEngineError("找不到原始資料夾。")
            os.startfile(str(folder))
            return {"ok": True}

        if path == "/api/doc/word_status":
            return self.app_state.word.poll(body.get("job"), body.get("cancel", False))

        if path == "/api/doc/word":
            return self._export_word(session, body)

        if path == "/api/doc/print_preview":
            return self.app_state.prints.prepare(session, body)

        if path == "/api/print/printers":
            from . import win_print
            return {"available": win_print.available(), **win_print.printers()}

        if path == "/api/print/about":
            return self.app_state.prints.about(str(body.get("printer") or ""))

        if path == "/api/print/setup":
            handle = self.app_state.window_handle
            return self.app_state.prints.setup(body, handle() if handle else 0)

        if path == "/api/print/keep":
            return self.app_state.prints.keep(str(body.get("settings") or ""))

        if path == "/api/print/system":
            handle = self.app_state.window_handle
            return self.app_state.prints.system(body, handle() if handle else 0)

        if path == "/api/print/send":
            app = self.app_state
            app.printing_active.set()  # The window is not closed while pages are on their way.
            try:
                with self._tracked(body) as progress:
                    return app.prints.send(str(body.get("job") or ""), body, (app.native_dialogs or {}).get("save_file"), progress)
            finally:
                app.close_requested.clear()
                app.printing_active.clear()

        if path == "/api/doc/print_release":
            self.app_state.prints.release(body.get("job"))
            self.app_state.close_requested.clear()
            self.app_state.printing_active.clear()
            return {"ok": True}

        if path == "/api/tabs/copy_pages":
            app = self.app_state
            target_id = body.get("target_tab_id")
            uids = body.get("uids")
            if (not isinstance(uids, list) or not uids or not all(isinstance(u, str) for u in uids)
                    or len(set(uids)) != len(uids)):
                raise PDFEngineError("請重新選取要複製的頁面。")
            with app._lock:
                target = app.tabs.get(target_id)
                # The source is the main document or, in split view, the right one named by the request.
                if (not target or target is session
                        or app.tabs.get(str(body.get("expected_tab_id") or "")) is not session):
                    raise PDFEngineError("請拖曳至另一份已開啟的 PDF。")
                with session._lock, target._lock, tempfile.TemporaryDirectory(dir=app.export_dir) as folder:
                    if (body.get("revision") != session.revision or not target.pages
                            or body.get("target_revision") != target.revision):
                        raise PDFEngineError("文件已變更，請重新拖曳。")
                    # Dropped between two pages of a document beside this one. Otherwise the pages go to the end.
                    place = body.get("at_index")
                    if place is not None and (type(place) is not int or not 0 <= place <= len(target.pages)):
                        raise PDFEngineError("請重新選擇要放入的位置。")
                    selected = set(uids)
                    # Preserve source order, including inserted blanks and rotations.
                    indices = [i for i, page in enumerate(session.pages) if page["uid"] in selected]
                    if len(indices) != len(selected):
                        raise PDFEngineError("選取頁面已變更。")
                    move = body.get("move") is True and place is not None
                    if move and len(indices) == len(session.pages):
                        raise PDFEngineError("原文件至少要保留一頁，無法全部移走。請改用「複製」。")
                    output = Path(folder) / "pages.pdf"
                    assemble_document(session.sources, [session.pages[i] for i in indices], output,
                                      source_passwords=session.source_passwords)
                    mapping = {original: new for new, original in enumerate(indices)}
                    edits = [dict(a, page_index=mapping[a["page_index"]]) for a in body.get("annotations", [])
                             if a.get("page_index") in mapping]
                    if edits:
                        annotated = Path(folder) / "edited.pdf"
                        apply_annotations(output, annotated, edits)
                        output = annotated
                    first = len(target.pages) if place is None else place
                    document = target.insert_path(
                        output,
                        at_index=first,
                        history_label="移入頁面" if move else "跨分頁複製頁面",
                        history_detail=f"第 {first + 1} 頁起 · 新增 {len(indices)} 頁",
                    )
                    target.private_source |= session.private_source
                    if place is None:
                        app._activate_tab(target_id)
                    moved = {}
                    if move:
                        # Taken out only after the other document has them. The mark lets one undo restore both.
                        moved["source_document"] = session.delete_pages(
                            uids, label="移出頁面", detail=f"{len(indices)} 頁移到「{target.doc_name}」")
                        mark = uuid.uuid4().hex
                        session.mark_move(mark)
                        target.mark_move(mark)
                    return {**moved, "document": document, "first": first, "copied": len(indices),
                            "tabs": app.get_tabs_state(),
                            # Beside each other, both windows keep the document they show.
                            "active_tab_id": target_id if place is None else body["expected_tab_id"]}

        if path == "/api/tabs/empty_slot":
            # A blank split starts without a left document. Open documents stay in their own tabs.
            app = self.app_state
            with app._lock:
                if app.session.pages:
                    slot = "tab_" + uuid.uuid4().hex[:8]
                    app.tabs[slot] = app.new_session()
                    app._activate_tab(slot)
                return {"document": app.session.get_state(), "tabs": app.get_tabs_state(),
                        "active_tab_id": app.active_tab_id}

        if path == "/api/tabs/reorder":
            app = self.app_state
            with app._lock:
                order = body.get("order")
                # The empty side of a split view is not listed as a tab.
                slots = [tid for tid, sess in app.tabs.items() if not sess.tab_summary()["page_count"]]
                if (not isinstance(order, list) or not all(isinstance(t, str) for t in order)
                        or len(order) != len(app.tabs) - len(slots) or set(order) != set(app.tabs) - set(slots)):
                    raise PDFEngineError("分頁已變更，請重新拖曳。")
                app.tabs = OrderedDict((tid, app.tabs[tid]) for tid in [*order, *slots])
                return {"tabs": app.get_tabs_state(), "active_tab_id": app.active_tab_id}

        if path == "/api/doc/find":
            query = str(body.get("query") or "").strip()
            if not query or len(query) > 256 or "\x00" in query:
                raise PDFEngineError("請輸入 1 至 256 字的關鍵字。")
            # Search only pages in the current plan. Never assemble a decrypted
            # copy on disk or include deleted pages from the original file.
            with session._lock:
                if body.get("revision") != session.revision:
                    raise PDFEngineError("文件已變更，請重新搜尋。")
                groups = {}
                for index, page in enumerate(session.pages):
                    if not page["is_blank"]:
                        groups.setdefault(page["source_id"], []).append((index, page["page_index"], page["rotation"]))
                sources, passwords = session.sources.copy(), session.source_passwords.copy()
            matches = []
            maximum = 10000
            for sid, pages in groups.items():
                matches.extend(search_pdf_text(sources[sid], query, password=passwords.get(sid),
                                               reader_pages=pages, limit=maximum + 1 - len(matches),
                                               editable_lines=body.get("editable_lines") is True))
                if len(matches) > maximum:
                    break
            matches.sort(key=lambda m: m["page_index"])
            return {"matches": matches[:maximum], "truncated": len(matches) > maximum}

        if path == "/api/tabs/switch":
            tab_id = str(body.get("tab_id") or "").strip()
            return {"document": self.app_state.switch_tab(tab_id)}

        if path == "/api/tabs/close":
            tab_id = str(body.get("tab_id") or "").strip() or None
            app = self.app_state
            keep_slot = bool(body.get("keep_slot", False))
            if "clean_revision" not in body:
                return {"document": app.close_tab(tab_id, keep_slot=keep_slot)}
            with app._lock:
                target = app.tabs.get(tab_id or app.active_tab_id)
                if not target:
                    raise PDFEngineError("找不到指定的分頁。")
                with target._lock:
                    if target.dirty or target.revision != body["clean_revision"]:
                        raise PDFEngineError("分頁已有變更，請重新確認後再關閉。")
                    return {"document": app.close_tab(tab_id, keep_slot=keep_slot)}

        # --- Document open & page management ---
        if path == "/api/doc/close":
            return {"document": self.app_state.close_tab()}

        if path == "/api/doc/open":
            password = str(body.get("password", ""))
            use_new_tab = bool(body.get("new_tab", False))
            keep_active = bool(body.get("keep_active", False))
            blank_options = {"replace_blank": bool(body.get("replace_blank")), "replace_tab": str(body.get("replace_tab") or "")}
            if body.get("path"):
                if use_new_tab or keep_active:
                    doc = self.app_state.open_in_new_tab(
                        body["path"], password=password, activate=not keep_active, **blank_options)
                    out = {"document": doc}
                    if keep_active and doc.get("tab_id"):
                        out["split_tab_id"] = doc["tab_id"]
                        out["tab_id"] = doc["tab_id"]
                        out["active_tab_id"] = self.app_state.active_tab_id
                    return out
                return {"document": session.open_path(body["path"], password=password)}
            if body.get("data_base64"):
                raw = base64.b64decode(body["data_base64"])
                name = str(body.get("filename") or "document.pdf")
                if use_new_tab or keep_active:
                    doc = self.app_state.open_bytes_in_new_tab(
                        raw, name, password=password, activate=not keep_active, **blank_options)
                    out = {"document": doc}
                    if keep_active and doc.get("tab_id"):
                        out["split_tab_id"] = doc["tab_id"]
                        out["tab_id"] = doc["tab_id"]
                        out["active_tab_id"] = self.app_state.active_tab_id
                    return out
                return {"document": session.open_bytes(raw, name, password=password)}
            raise PDFEngineError("請提供要開啟的檔案。")

        if path == "/api/doc/insert":
            at_index = body.get("at_index")
            password = str(body.get("password", ""))
            image_page_mode = str(body.get("image_page_mode", "a4"))
            if body.get("path"):
                return {
                    "document": session.insert_path(
                        body["path"],
                        at_index=at_index,
                        password=password,
                        image_page_mode=image_page_mode,
                    )
                }
            if body.get("data_base64"):
                raw = base64.b64decode(body["data_base64"])
                name = str(body.get("filename") or "insert.pdf")
                return {
                    "document": session.insert_bytes(
                        raw,
                        name,
                        at_index=at_index,
                        password=password,
                        image_page_mode=image_page_mode,
                    )
                }
            raise PDFEngineError("請選擇要插入的檔案。")

        if path == "/api/doc/insert_blank":
            return {
                "document": session.insert_blank_page(
                    at_index=body.get("at_index"),
                    preset=str(body.get("preset", "match")),
                )
            }

        if path == "/api/doc/reorder":
            return {"document": session.reorder_pages(body.get("ordered_uids") or [])}

        if path == "/api/doc/rotate":
            return {
                "document": session.rotate_pages(
                    body.get("uids") or [],
                    delta_degrees=int(body.get("delta", 90)),
                )
            }

        if path == "/api/doc/delete":
            return {"document": session.delete_pages(body.get("uids") or [])}

        if path == "/api/doc/undo":
            return self.app_state.step_history(req_tab_id, session, body)

        if path == "/api/doc/redo":
            return self.app_state.step_history(req_tab_id, session, body, redo=True)

        if path == "/api/doc/history/jump":
            if "index" not in body:
                raise PDFEngineError("請指定要回復的歷史紀錄步驟。")
            return {"document": session.jump_history(int(body["index"]))}

        if path == "/api/doc/bookmarks":
            return {
                "document": session.edit_bookmarks(
                    str(body.get("action", "")),
                    bookmark_id=str(body.get("id", "")),
                    title=str(body.get("title", "")),
                    page_number=body.get("page_number"),
                    page_uid=str(body.get("page_uid", "")),
                    level=int(body.get("level", 0) or 0),
                    direction=str(body.get("direction", "")),
                    delta=int(body.get("delta", 0) or 0),
                    target_index=body.get("target_index"),
                )
            }

        if path == "/api/doc/metadata":
            strip_all = bool(body.get("strip_all", False))
            with tempfile.TemporaryDirectory(dir=self.app_state.export_dir) as tmp_dir:
                tmp_root = Path(tmp_dir)
                assembled = tmp_root / "in.pdf"
                updated = tmp_root / "out.pdf"
                session.export_assembled_pdf(assembled)
                meta_res = update_pdf_metadata(
                    assembled,
                    updated,
                    title=str(body.get("title") or ""),
                    author=str(body.get("author") or ""),
                    subject=str(body.get("subject") or ""),
                    keywords=str(body.get("keywords") or ""),
                    creator=str(body.get("creator") or ""),
                    producer=str(body.get("producer") or ""),
                    strip_all=strip_all,
                )
                doc_state = session.replace_with_pdf(
                    updated,
                    no_dates=strip_all,
                    history_label="清除文件個資與中繼資料" if strip_all else "更新文件屬性",
                    history_detail="已清空 DocInfo 與 XMP" if strip_all else "已套用 PDF 屬性欄位",
                )
            return {
                "document": doc_state,
                "metadata": meta_res["metadata"],
                "has_xmp": meta_res["has_xmp"],
                "extra_keys": meta_res.get("extra_keys", []),
            }

        if path == "/api/doc/unlock":
            if not session.unlock(str(body.get("password") or "")):
                raise PDFEngineError("權限密碼不正確，請重新輸入。")
            return {"document": session.get_state()}

        if path == "/api/doc/save":
            default_name = str(body.get("filename") or session.doc_name or "FoldPDF_output.pdf")
            if not default_name.lower().endswith(".pdf"):
                default_name += ".pdf"
            out_tmp = self.app_state.export_dir / f"save_{uuid.uuid4().hex[:10]}.pdf"
            annotations = body.get("annotations") or []
            changed = bool(annotations) or session.is_changed()
            plain, res = out_tmp.with_name(f"plain_{out_tmp.name}"), None
            try:
                if annotations:
                    snap = session.materialize_temp_pdf()
                    try:
                        apply_annotations(snap, plain, annotations)
                    finally:
                        snap.unlink(missing_ok=True)
                elif changed or not session.original:
                    session.export_assembled_pdf(plain, mark_clean=False)
                session.write_for_saving(plain, out_tmp, changed=changed)
                destination = body.get("target_path")
                if body.get("reuse_destination") and body.get("use_dialog") and not destination:
                    destination = session.saved_destination()
                res = self._save_or_download(
                    out_tmp, default_name, target_path=destination,
                    use_native_save_dialog=bool(body.get("use_dialog", False)),
                    protected_source=session.ocr_source_path,
                )
                # The open document stays as it is, without what is drawn on it: that can still be changed, and is
                # written anew each time.
                if not res.get("cancelled") and (res.get("saved_path") or res.get("download_url")):
                    with self.app_state._lock, session._lock:
                        if res.get("saved_path"):
                            dest = Path(res["saved_path"]).resolve()
                            session.origin_path = str(dest)
                            session.doc_name = dest.name
                            session.save_stamp = session.file_stamp(dest) if dest.suffix.lower() == ".pdf" else None
                            session.origin_stamp = session.save_stamp
                        session.dirty = False
                        session.untitled = False
                        session.revision += 1
                        session.signature_told = changed  # An unchanged copy is still signed.
                        self.app_state.workspace.delete(session.recovery_id)
                    if res.get("saved_path"):
                        self.app_state.workspace.remember(res["saved_path"])
            finally:
                plain.unlink(missing_ok=True)  # Never leave a protected document behind without its protection.
                if res is None:
                    out_tmp.unlink(missing_ok=True)
            res["document"] = session.get_state()
            return res

        # --- Batch merge queue ---
        if path == "/api/merge/add":
            if body.get("paths"):
                return {
                    "merge_queue": queue.add_paths(
                        body["paths"],
                        recursive=bool(body.get("recursive", False)),
                    )
                }
            if body.get("data_base64"):
                raw = base64.b64decode(body["data_base64"])
                name = str(body.get("filename") or "file.pdf")
                return {"merge_queue": queue.add_uploaded_file(name, raw)}
            raise PDFEngineError("請選擇要加入合併清單的檔案。")

        if path == "/api/merge/add_tabs":
            state = queue.get_state()
            for wanted in body.get("tabs") or []:
                with self.app_state._lock:
                    source = self.app_state.tabs.get(str(wanted.get("tab_id") or ""))
                if not source or not source.tab_summary()["page_count"]:
                    raise PDFEngineError("找不到指定的已開啟分頁。")
                origin = Path(source.origin_path) if source.origin_path else None
                state = queue.add_document(
                    source.doc_name or "未命名文件.pdf",
                    lambda target: _export_as_shown(source, target, wanted.get("annotations")),
                    origin.stat().st_mtime if origin and origin.is_file() else 0.0,
                )
            return {"merge_queue": state}

        if path == "/api/merge/reorder":
            return {"merge_queue": queue.reorder(body.get("ordered_ids") or [])}

        if path == "/api/merge/sort":
            return {
                "merge_queue": queue.sort_items(
                    by=str(body.get("by", "name")),
                    reverse=bool(body.get("reverse", False)),
                )
            }

        if path == "/api/merge/remove":
            return {"merge_queue": queue.remove(*[str(ident) for ident in body.get("ids") or [body.get("id", "")]])}

        if path == "/api/merge/undo":
            return {"merge_queue": queue.undo()}

        if path == "/api/merge/keep":
            return {"merge_queue": queue.keep()}

        if path == "/api/merge/drop_kept":
            return {"merge_queue": queue.drop_kept()}

        if path == "/api/merge/clear":
            return {"merge_queue": queue.clear(restorable=body.get("restorable") is True)}

        if path == "/api/merge/restore":
            return {"merge_queue": queue.restore()}

        if path == "/api/merge/execute":
            entries = self.request_resources.enter_context(queue.borrow_files())
            if not entries:
                raise PDFEngineError("合併清單目前是空的，請先加入檔案。")
            file_paths = [p for p, _ in entries]
            bookmark_titles = [Path(name).stem for _, name in entries]
            default_name = str(body.get("filename") or "FoldPDF_合併結果.pdf")
            if not default_name.lower().endswith(".pdf"):
                default_name += ".pdf"
            out_tmp = self.app_state.export_dir / f"merged_{uuid.uuid4().hex[:10]}.pdf"
            summary = merge_files(
                file_paths,
                out_tmp,
                add_bookmarks=bool(body.get("add_bookmarks", True)),
                bookmark_titles=bookmark_titles,
                image_page_mode=str(body.get("image_page_mode", "a4")),
                skip_errors=bool(body.get("skip_errors", False)),
            )
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if not res.get("cancelled"):
                res["merge_queue"] = queue.mark_merged(entries)
            if (preview_only or body.get("open_after_merge")) and not res.get("cancelled"):
                if body.get("open_in_new_tab"):
                    res["document"] = self.app_state.open_in_new_tab(
                        out_tmp, display_name=default_name, mark_dirty=True,
                        replace_blank=bool(body.get("replace_blank")),
                    )
                else:
                    res["document"] = session.open_path(out_tmp, display_name=default_name)
                    session.dirty = True
                    res["document"] = session.get_state()
            return res

        if path == "/api/doc/embedded_image":
            copy = body.get("copy") is True
            fmt = "png" if copy else body.get("format")
            with session._lock:
                page = next((p for p in session.pages if p["uid"] == body.get("uid")), None)
                if not page or page["is_blank"] or session.revision != body.get("revision"):
                    raise PDFEngineError("頁面已變更或為空白頁，請重新選擇圖片。")
                sid = page["source_id"]
                data = extract_embedded_image(session.sources[sid], page["page_index"],
                                              session.source_passwords.get(sid), page["rotation"],
                                              body.get("nx"), body.get("ny"), fmt)
                name = f"{Path(session.doc_name or 'document').stem}_圖片.{fmt}"
            if copy:
                return data
            output = self.app_state.export_dir / f"image_{uuid.uuid4().hex}.{fmt}"
            output.write_bytes(data)
            return self._save_or_download(output, name, mime="image/png" if fmt == "png" else "image/jpeg",
                                          use_native_save_dialog=bool(body.get("use_dialog")))

        if path == "/api/doc/split_plan":
            # What the split would make, before anything is written
            state = session.get_state()
            plan = plan_split(len(state["pages"]), Path(session.doc_name or "document").stem, body, state["bookmarks"])
            return describe_plan(plan, len(state["pages"]))

        if path == "/api/doc/page/export_image":
            uid = str(body.get("uid") or "").strip()
            if not uid:
                raise PDFEngineError("請指定要匯出的頁面。")
            st = session.get_state()
            page_info = next((p for p in st["pages"] if p["uid"] == uid), None)
            if not page_info:
                raise PDFEngineError("找不到指定的頁面。")
            dpi = max(72, min(int(body.get("dpi", 200)), 300))
            drawn = [{**a, "page_index": 0} for a in body.get("annotations") or [] if a.get("page_index") == page_info["page_number"] - 1]
            png_bytes = _drawn_page(session, uid, drawn, dpi / 72.0, self.app_state.export_dir) if drawn else session.render_page(uid, scale=dpi / 72.0)
            base = Path(session.doc_name or "document").stem
            default_name = str(body.get("filename") or f"{base}_第{page_info['page_number']}頁.png")
            if not default_name.lower().endswith(".png"):
                default_name += ".png"
            out_tmp = self.app_state.export_dir / f"page_img_{uuid.uuid4().hex[:10]}.png"
            out_tmp.write_bytes(png_bytes)
            return self._save_or_download(
                out_tmp,
                default_name,
                target_path=body.get("target_path"),
                mime="image/png",
                use_native_save_dialog=bool(body.get("use_dialog", False)),
            )

        if path == "/api/doc/page/drawn":
            # A thumbnail of a page with what is drawn on it
            uid = str(body.get("uid") or "")
            drawn = [{**a, "page_index": 0} for a in body.get("annotations") or []]
            if not drawn:
                raise PDFEngineError("這一頁沒有編輯。")
            return _drawn_page(session, uid, drawn, max(0.2, min(float(body.get("scale") or 0.4), 1.5)), self.app_state.export_dir)

        if path == "/api/doc/lines":
            edits = body.get("edits") or []
            with session._lock:
                if session.revision != body.get("revision"):
                    raise PDFEngineError("頁面已變更。")
                snap = session.materialize_temp_pdf()
            try:
                return {"lines": show_changed_lines(snap, self.app_state.export_dir, edits,
                                                    min(4.0, max(1.0, float(body.get("scale") or 2))))}
            finally:
                snap.unlink(missing_ok=True)

        if path == "/api/doc/page/capture":
            action = body.get("action")
            if action not in ("copy", "save", "text"):
                raise PDFEngineError("未知的截圖操作。")
            if action == "text" and not self.app_state.is_ocr_enabled():
                raise PDFEngineError("已在「檔案 → 進階」中停用離線 OCR 引擎，請先重新啟用後再使用。")
            with session._lock:
                number = next((i for i, p in enumerate(session.pages, 1) if p["uid"] == body.get("uid")), None)
                if not number or session.revision != body.get("revision"):
                    raise PDFEngineError("頁面已變更，請重新框選。")
                key = scan_key(session.pages[number - 1])
                base = Path(session.doc_name or "document").stem
            # The page alone, with the edits that are on screen and not in the document yet
            with tempfile.TemporaryDirectory(dir=self.app_state.export_dir) as folder:
                page_pdf = Path(folder) / "page.pdf"
                session.export_page_pdf(body["uid"], page_pdf)
                scan = body.get("scan")
                if isinstance(scan, dict):
                    # The page as the scan tool shows it. What the preview has worked out is used again.
                    options = {"angle": scan.get("angle"), "clean": scan.get("clean") or "",
                               **{name: bool(scan.get(name)) for name in ("straighten", "edges", "white")}}
                    check_scan_options(options["straighten"], options["angle"], options["clean"], options["edges"], options["white"])
                    page_pdf, _ = scan_page(self.app_state.scan_results, key, page_pdf, Path(folder), options)
                edits = [{**a, "page_index": 0} for a in body.get("annotations") or [] if a.get("page_index") == number - 1]
                if edits:
                    edited = Path(folder) / "edited.pdf"
                    apply_annotations(page_pdf, edited, edits)
                    page_pdf = edited
                image = capture_page_area(page_pdf, *(body.get(key) for key in ("nx", "ny", "nw", "nh")), body.get("density") or 0)
            with image:
                if action == "text":
                    return {"text": image_text(image)}
                data = io.BytesIO()
                image.save(data, "PNG")
            if action == "copy":
                return data.getvalue()
            output = self.app_state.export_dir / f"capture_{uuid.uuid4().hex}.png"
            output.write_bytes(data.getvalue())
            return self._save_or_download(output, f"{base}_第{number}頁_截圖.png", mime="image/png",
                                          use_native_save_dialog=bool(body.get("use_dialog")))

        if path == "/api/doc/crop_margins":
            total = session.tab_summary()["page_count"]
            if not total:
                raise PDFEngineError("請先開啟一份 PDF 文件。")
            wanted = str(body.get("ranges") or "").strip()
            with tempfile.TemporaryDirectory(dir=self.app_state.export_dir) as folder, self._tracked(body) as progress:
                current = Path(folder) / "document.pdf"
                _export_as_shown(session, current, body.get("annotations"))
                return find_margins(current, parse_page_ranges(wanted, total) if wanted else None,
                                    keep_mm=float(body.get("keep_mm") or 0), progress=progress)

        # --- Windows shell integration ---
        if path == "/api/shell/install_sendto":
            return install_sendto()
        if path == "/api/shell/uninstall_sendto":
            return uninstall_sendto()
        if path == "/api/shell/install_context_menu":
            return install_context_menu()
        if path == "/api/shell/uninstall_context_menu":
            return uninstall_context_menu()
        if path == "/api/shell/default_apps":
            return open_default_apps_settings()

        if path.startswith("/api/tools/"):
            # Inputs and intermediates are private to this request. Downloadable
            # results stay in export_dir and survive the end of the request.
            with tempfile.TemporaryDirectory(dir=self.app_state.export_dir) as folder:
                return self._file_tool(path, body, session, Path(folder))
        raise PDFEngineError(f"未知的操作路徑：{path}")

    def _file_tool(self, path: str, body: dict[str, Any], session: DocumentSession, scratch: Path) -> dict[str, Any]:
        snap = scratch / "input.pdf"
        if path == "/api/tools/ocr":
            if not self.app_state.is_ocr_enabled():
                raise PDFEngineError("已在「檔案 → 進階」中停用離線 OCR 引擎，請先重新啟用後再使用。")
            with session._lock:
                source_revision = session.revision
                source_path = session.origin_path or session.ocr_source_path
                if body.get("revision", source_revision) != source_revision:
                    raise PDFEngineError("文件已變更，請重新執行 OCR。")
        if not (path == "/api/tools/unprotect" and (body.get("data_base64") or body.get("path"))):
            session.export_assembled_pdf(snap)

        # --- File tools (preview-first with undo support) ---
        if path == "/api/tools/crop_resize":
            total = session.tab_summary()["page_count"]
            mode = str(body.get("mode", "resize")).strip().lower()
            ranges_spec = str(body.get("ranges", "")).strip()
            indices = parse_page_ranges(ranges_spec, total) if ranges_spec else None
            preview_only = bool(body.get("preview_only", True))
            folder = scratch if preview_only else self.app_state.export_dir
            out_tmp = folder / f"crop_resize_{uuid.uuid4().hex[:10]}.pdf"
            base = Path(session.doc_name or "document").stem

            if mode == "crop":
                top_mm = float(body.get("top_mm", 0) or 0)
                bottom_mm = float(body.get("bottom_mm", 0) or 0)
                left_mm = float(body.get("left_mm", 0) or 0)
                right_mm = float(body.get("right_mm", 0) or 0)
                stats = crop_pdf_pages(
                    snap,
                    out_tmp,
                    page_indices=indices,
                    top_mm=top_mm,
                    bottom_mm=bottom_mm,
                    left_mm=left_mm,
                    right_mm=right_mm,
                    each=None if body.get("each") is None else {
                        int(row["page"]) - 1: tuple(float(row.get(side) or 0) for side in ("top", "bottom", "left", "right"))
                        for row in body["each"]},
                )
                label = "裁切頁面邊距"
                detail = f"套用 {stats['affected_pages']} 頁"
                default_name = f"{base}_已裁切.pdf"
            elif mode == "resize":
                target_size = str(body.get("target_size", "a4") or "a4")
                orientation = str(body.get("orientation", "auto") or "auto")
                margin_mm = float(body.get("margin_mm", 0) or 0)
                stats = normalize_page_sizes(
                    snap,
                    out_tmp,
                    page_indices=indices,
                    target_size=target_size,
                    orientation=orientation,
                    margin_mm=margin_mm,
                )
                orient_label = {"auto": "自動方向", "portrait": "直向", "landscape": "橫向"}.get(orientation, "")
                label = f"統一頁面為 {stats['target_size']}"
                detail = f"{orient_label} · 套用 {stats['affected_pages']} 頁"
                default_name = f"{base}_{stats['target_size']}.pdf"
            else:
                raise PDFEngineError(f"不支援的版面處理模式：{mode}")

            res = {} if preview_only else self._save_or_download(
                out_tmp,
                default_name,
                target_path=body.get("target_path"),
                use_native_save_dialog=bool(body.get("use_dialog", False)),
            )
            if not res.get("cancelled"):
                res["document"] = session.replace_with_pdf(
                    out_tmp,
                    history_label=label,
                    history_detail=detail,
                )
                res["stats"] = stats
            return res

        if path == "/api/tools/split_extract":
            total = session.tab_summary()["page_count"]
            indices = parse_page_ranges(str(body.get("ranges", "")), total)
            base = Path(session.doc_name or "document").stem
            raw_fn = str(body.get("filename") or "").strip()
            if raw_fn:
                default_name = raw_fn if raw_fn.lower().endswith(".pdf") else f"{raw_fn}.pdf"
            elif len(indices) == 1:
                default_name = f"{base}_第{indices[0] + 1}頁.pdf"
            else:
                default_name = f"{base}_抽取頁面.pdf"
            out_tmp = self.app_state.export_dir / f"extract_{uuid.uuid4().hex[:10]}.pdf"
            summary = split_pdf_extract(snap, indices, out_tmp, bookmarks=bookmarks_for(indices, session.get_state()["bookmarks"]))
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if res.get("cancelled"):
                return res
            if body.get("open_in_new_tab"):
                res["document"] = self.app_state.open_in_new_tab(out_tmp, display_name=default_name, mark_dirty=True)
            elif preview_only or body.get("apply_to_session"):
                res["document"] = session.replace_with_pdf(
                    out_tmp,
                    display_name=default_name,
                    history_label="抽取頁面",
                    history_detail=f"保留 {len(indices)} 頁",
                )
            return res

        if path == "/api/tools/split":
            base = Path(session.doc_name or "document").stem
            state = session.get_state()
            plan = plan_split(len(state["pages"]), base, body, state["bookmarks"])
            split_dir = scratch / "parts"
            summary = {"count": len(plan), "files": [part["name"] for part in plan]}
            if body.get("separate"):
                # Each part as a file of its own, without a ZIP to unpack
                picker = self.app_state.native_dialogs.get("open_output_folder") or self.app_state.native_dialogs.get("open_folder")
                if picker:
                    folder = picker()
                    chosen = folder[0] if isinstance(folder, (list, tuple)) and folder else folder
                    if not chosen:
                        return {"cancelled": True}
                    if body.get("new_folder", True):
                        folder_name = _sanitize_name(str(body.get("folder_name") or "")[:120], f"{base}_拆分結果")
                        saved = fill_new_folder(chosen, folder_name, lambda target: write_split(snap, plan, target, state["bookmarks"]))
                    else:
                        saved = add_to_folder(chosen, write_split(snap, plan, split_dir, state["bookmarks"]))
                    return {"cancelled": False, "summary": summary, "saved_path": str(saved)}
                if len(plan) > self.app_state.DOWNLOAD_LIMIT // 2:
                    raise PDFEngineError(f"拆分後有 {len(plan)} 份，瀏覽器無法逐一下載，請改用「打包成 ZIP」。")
                downloads = []
                for part in write_split(snap, plan, split_dir, state["bookmarks"]):
                    kept = self.app_state.export_dir / f"part_{uuid.uuid4().hex}.pdf"
                    shutil.move(part, kept)
                    downloads.append(self._save_or_download(kept, part.name))
                return {"cancelled": False, "summary": summary, "downloads": downloads}
            zip_tmp = self.app_state.export_dir / f"split_{uuid.uuid4().hex[:10]}.zip"
            write_split(snap, plan, split_dir, state["bookmarks"], zip_output=zip_tmp)
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                zip_tmp,
                f"{base}_拆分結果.zip",
                target_path=None if preview_only else body.get("target_path"),
                mime="application/zip",
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            return res

        if path == "/api/tools/watermark":
            replace_prev = bool(body.get("replace_previous", False))
            if replace_prev:
                st_now = session.get_state()
                hist = st_now.get("history") or []
                cur_entry = next((h for h in hist if h.get("current")), None)
                if st_now.get("can_undo") and cur_entry and cur_entry.get("label") == "套用浮水印":
                    session.undo()
                    snap = scratch / "current_replaced.pdf"
                    session.export_assembled_pdf(snap, mark_clean=False)
            total = session.tab_summary()["page_count"]
            ranges_spec = str(body.get("ranges", "")).strip()
            indices = parse_page_ranges(ranges_spec, total) if ranges_spec else None

            wm_image_path: Optional[Path] = None
            if body.get("image_base64"):
                wm_image_path = scratch / "watermark.png"
                wm_image_path.write_bytes(base64.b64decode(body["image_base64"]))

            out_tmp = self.app_state.export_dir / f"wm_out_{uuid.uuid4().hex[:10]}.pdf"
            summary = apply_watermark(
                snap,
                out_tmp,
                text=str(body.get("text", "")),
                image_path=wm_image_path,
                font_size=float(body.get("font_size", 36)),
                opacity=float(body.get("opacity", 0.22)),
                angle=float(body.get("angle", 35)),
                color=str(body.get("color", "#00695F")),
                tiled=bool(body.get("tiled", False)),
                image_scale=float(body.get("image_scale", 0.35)),
                image_angle=body.get("image_angle"),
                image_opacity=body.get("image_opacity"),
                image_pos_x=body.get("image_pos_x"),
                image_pos_y=body.get("image_pos_y"),
                font_id=body.get("font_id") or None,
                pos_x=float(body.get("pos_x", 0.5)),
                pos_y=float(body.get("pos_y", 0.5)),
                page_indices=indices,
            )
            base = Path(session.doc_name or "document").stem
            default_name = f"{base}_浮水印.pdf"
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if (preview_only or body.get("apply_to_session")) and not res.get("cancelled"):
                res["document"] = session.replace_with_pdf(
                    out_tmp,
                    display_name=session.doc_name or default_name,
                    history_label="套用浮水印",
                    history_detail=f"共 {summary.get('pages', total)} 頁",
                )
            return res

        if path == "/api/tools/header_footer":
            total = session.tab_summary()["page_count"]
            ranges_spec = str(body.get("ranges", "")).strip()
            indices = parse_page_ranges(ranges_spec, total) if ranges_spec else None
            out_tmp = self.app_state.export_dir / f"hf_out_{uuid.uuid4().hex[:10]}.pdf"
            summary = apply_header_footer(
                snap,
                out_tmp,
                header_left=str(body.get("header_left", "")),
                header_center=str(body.get("header_center", "")),
                header_right=str(body.get("header_right", "")),
                footer_left=str(body.get("footer_left", "")),
                footer_center=str(body.get("footer_center", "")),
                footer_right=str(body.get("footer_right", "")),
                start_number=int(body.get("start_number", 1)),
                font_size=float(body.get("font_size", 10)),
                margin_pt=float(body.get("margin_pt", 28)),
                color=str(body.get("color", "#202124")),
                font_id=body.get("font_id") or None,
                page_indices=indices,
            )
            base = Path(session.doc_name or "document").stem
            default_name = f"{base}_頁碼.pdf"
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if (preview_only or body.get("apply_to_session")) and not res.get("cancelled"):
                res["document"] = session.replace_with_pdf(
                    out_tmp,
                    display_name=session.doc_name or default_name,
                    history_label="套用頁碼與頁首頁尾",
                    history_detail=f"共 {summary.get('pages', total)} 頁",
                )
            return res

        if path == "/api/tools/compress":
            level = str(body.get("level", "medium"))
            raw_dpi = body.get("image_dpi")
            image_dpi = None if raw_dpi in (None, "", "none") else int(raw_dpi)
            raw_q = body.get("jpeg_quality")
            jpeg_quality = None if raw_q in (None, "") else int(raw_q)

            def _opt_bool(key: str) -> Optional[bool]:
                return None if key not in body or body[key] is None else bool(body[key])

            out_tmp = self.app_state.export_dir / f"cmp_{uuid.uuid4().hex[:10]}.pdf"
            with self._tracked(body) as progress:
                summary = compress_pdf(
                    snap,
                    out_tmp,
                    level=level,
                    image_dpi=image_dpi,
                    jpeg_quality=jpeg_quality,
                    grayscale=_opt_bool("grayscale"),
                    remove_metadata=_opt_bool("remove_metadata"),
                    remove_unreferenced=_opt_bool("remove_unreferenced"),
                    recompress_streams=_opt_bool("recompress_streams"),
                    rasterize_pages=_opt_bool("rasterize_pages"),
                    progress=progress,
                )
            base = Path(session.doc_name or "document").stem
            default_name = f"{base}_壓縮.pdf"
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if (preview_only or body.get("apply_to_session")) and not res.get("cancelled"):
                saved_pct = float(summary.get("saved_percent") or 0.0)
                cmp_detail = "已維持原檔" if summary.get("original_kept") else f"瘦身 {saved_pct:.1f}%"
                res["document"] = session.replace_with_pdf(
                    out_tmp,
                    display_name=session.doc_name or default_name,
                    history_label="壓縮最佳化",
                    history_detail=cmp_detail,
                )
            return res

        if path == "/api/tools/mono":
            out_tmp = self.app_state.export_dir / f"mono_{uuid.uuid4().hex[:10]}.pdf"
            mode = str(body.get("mode") or "gray")
            with self._tracked(body) as progress:
                summary = convert_pdf_to_mono(
                    snap,
                    out_tmp,
                    mode=mode,
                    level=str(body.get("level") or "normal"),
                    dots=bool(body.get("dots", False)),
                    enhance=bool(body.get("enhance", False)),
                    progress=progress,
                )
            label = "灰階" if mode == "gray" else "黑白"
            res = self._save_or_download(
                out_tmp, f"{Path(session.doc_name or 'document').stem}_{label}.pdf",
                target_path=None, use_native_save_dialog=False)
            res["summary"] = {**summary, "original_bytes": Path(snap).stat().st_size}
            res["document"] = session.replace_with_pdf(
                out_tmp,
                display_name=session.doc_name or "document.pdf",
                history_label=f"轉為{label}",
                history_detail=f"共 {summary['pages']} 頁",
            )
            return res

        if path == "/api/tools/scan_fix":
            pages = None
            if body.get("uids") is not None:
                wanted = set(body["uids"]) if isinstance(body["uids"], list) else set()
                pages = [i for i, page in enumerate(session.pages) if page["uid"] in wanted]
                if not pages or len(pages) != len(wanted):
                    raise PDFEngineError("選取頁面已變更，請重新選擇。")
            out_tmp = self.app_state.export_dir / f"scan_{uuid.uuid4().hex[:10]}.pdf"
            with session._lock:
                measured = ((i, self.app_state.scan_results.get(("tilt", scan_key(page)))) for i, page in enumerate(session.pages))
                tilts = {i: tilt for i, tilt in measured if tilt}
            with self._tracked(body) as progress:
                summary = fix_scan_pdf(
                    snap, out_tmp, straighten=bool(body.get("straighten", True)), angle=body.get("angle"),
                    clean=str(body.get("clean") or ""), edges=bool(body.get("edges", False)),
                    white=bool(body.get("white", False)), pages=pages,
                    tilts=tilts, progress=progress)
            if not any(summary[name] for name in ("straightened", "specks", "edged", "whitened")):
                out_tmp.unlink(missing_ok=True)
                return {"summary": summary}
            done = [f"轉正 {summary['straightened']} 頁"] if summary["straightened"] else []
            if summary["edged"]:
                done.append(f"清除 {summary['edged']} 頁黑邊")
            if summary["whitened"]:
                done.append(f"變白 {summary['whitened']} 頁")
            if summary["specks"]:
                done.append(f"清除 {summary['specks']} 個黑點")
            document = session.replace_with_pdf(
                out_tmp, display_name=session.doc_name or "document.pdf",
                history_label="掃描檔修正", history_detail="、".join(done))
            return {"summary": summary, "document": document}

        if path == "/api/tools/protect":
            out_tmp = self.app_state.export_dir / f"enc_{uuid.uuid4().hex[:10]}.pdf"
            summary = protect_pdf(
                snap,
                out_tmp,
                user_password=str(body.get("user_password", "")),
                owner_password=str(body.get("owner_password", "")),
                allow_print=bool(body.get("allow_print", True)),
                allow_copy=bool(body.get("allow_copy", True)),
                allow_modify=bool(body.get("allow_modify", False)),
            )
            base = Path(session.doc_name or "document").stem
            default_name = f"{base}_加密.pdf"
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            return res

        if path == "/api/tools/unprotect":
            pw = str(body.get("password", ""))
            if body.get("data_base64"):
                src_tmp = scratch / "locked.pdf"
                src_tmp.write_bytes(base64.b64decode(body["data_base64"]))
                base = Path(str(body.get("filename") or "document.pdf")).stem
                out_tmp = self.app_state.export_dir / f"unlocked_{uuid.uuid4().hex[:10]}.pdf"
                summary = unprotect_pdf(src_tmp, out_tmp, password=pw)
            elif body.get("path"):
                base = Path(body["path"]).stem
                out_tmp = self.app_state.export_dir / f"unlocked_{uuid.uuid4().hex[:10]}.pdf"
                summary = unprotect_pdf(body["path"], out_tmp, password=pw)
            else:
                base = Path(session.doc_name or "document").stem
                out_tmp = self.app_state.export_dir / f"unlocked_{uuid.uuid4().hex[:10]}.pdf"
                summary = unprotect_pdf(snap, out_tmp, password="")
            default_name = f"{base}_已解除密碼.pdf"
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if (preview_only or body.get("apply_to_session")) and not res.get("cancelled"):
                res["document"] = session.open_path(out_tmp, display_name=default_name)
                session.private_source = True
                session.dirty = True
                res["document"] = session.get_state()
            return res

        if path == "/api/tools/to_images":
            total = session.tab_summary()["page_count"]
            ranges_spec = str(body.get("ranges", "")).strip()
            indices = parse_page_ranges(ranges_spec, total) if ranges_spec else None
            fmt = str(body.get("format", "png"))
            dpi = int(body.get("dpi", 150))
            base = Path(session.doc_name or "document").stem
            img_dir = scratch / "images"
            zip_tmp = self.app_state.export_dir / f"imgs_{uuid.uuid4().hex[:10]}.zip"
            with self._tracked(body) as progress:
                summary = pdf_to_images(
                    snap,
                    img_dir,
                    fmt=fmt,
                    dpi=dpi,
                    page_indices=indices,
                    base_name=base,
                    zip_output=zip_tmp,
                    progress=progress,
                )
            preview_only = bool(body.get("preview_only", False))
            res = self._save_or_download(
                zip_tmp,
                f"{base}_圖片匯出.zip",
                target_path=None if preview_only else body.get("target_path"),
                mime="application/zip",
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            summary["files"] = [Path(f).name for f in summary["files"]]
            res["summary"] = summary
            return res

        # --- Phase 2 & 3: Annotations, Light Text Edit, Forms, True Redaction & Offline OCR ---
        if path == "/api/tools/annotate":
            out_tmp = self.app_state.export_dir / f"ann_{uuid.uuid4().hex[:10]}.pdf"
            annotations = body.get("annotations") or []
            summary = apply_annotations(snap, out_tmp, annotations)
            base = Path(session.doc_name or "document").stem
            default_name = f"{base}_批註.pdf"
            preview_only = bool(body.get("preview_only", True))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if (preview_only or body.get("apply_to_session")) and not res.get("cancelled"):
                res["document"] = session.replace_with_pdf(
                    out_tmp,
                    display_name=session.doc_name or default_name,
                    history_label="寫入批註與改字",
                    history_detail=f"共 {len(annotations)} 項",
                )
            return res

        if path == "/api/tools/redact_search":
            query_text = str(body.get("query") or "")
            case_sensitive = bool(body.get("case_sensitive", False))
            matches = search_pdf_text(snap, query_text, case_sensitive=case_sensitive)
            return {"matches": matches, "count": len(matches)}

        if path == "/api/tools/redact":
            out_tmp = self.app_state.export_dir / f"redact_{uuid.uuid4().hex[:10]}.pdf"
            redactions = body.get("redactions") or []
            dpi = int(body.get("dpi", 220))
            summary = apply_redactions(snap, out_tmp, redactions, dpi=dpi)
            base = Path(session.doc_name or "document").stem
            default_name = f"{base}_已塗黑.pdf"
            preview_only = bool(body.get("preview_only", True))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if (preview_only or body.get("apply_to_session")) and not res.get("cancelled"):
                res["document"] = session.replace_with_pdf(
                    out_tmp,
                    display_name=session.doc_name or default_name,
                    history_label="套用永久塗黑",
                    history_detail=f"共 {len(redactions)} 處",
                )
            return res

        if path == "/api/tools/fill_forms":
            out_tmp = self.app_state.export_dir / f"form_{uuid.uuid4().hex[:10]}.pdf"
            values = body.get("values") or {}
            flatten = bool(body.get("flatten", False))
            summary = fill_form_fields(snap, out_tmp, values, flatten=flatten)
            base = Path(session.doc_name or "document").stem
            default_name = f"{base}_已填表單.pdf"
            preview_only = bool(body.get("preview_only", True))
            res = self._save_or_download(
                out_tmp,
                default_name,
                target_path=None if preview_only else body.get("target_path"),
                use_native_save_dialog=False if preview_only else bool(body.get("use_dialog", False)),
            )
            res["summary"] = summary
            if (preview_only or body.get("apply_to_session")) and not res.get("cancelled"):
                res["document"] = session.replace_with_pdf(
                    out_tmp,
                    display_name=session.doc_name or default_name,
                    history_label="填寫表單",
                    history_detail="永久平面化" if flatten else "可續編輯",
                )
            return res

        if path == "/api/tools/ocr":
            preview_only = bool(body.get("preview_only", True))
            if body.get("annotations"):
                # Use a snapshot so the source tab keeps its editable overlays and undo steps.
                annotated = scratch / "annotated.pdf"
                apply_annotations(snap, annotated, body["annotations"])
                snap = annotated
            folder = scratch if preview_only else self.app_state.export_dir
            out_tmp = folder / f"ocr_{uuid.uuid4().hex[:10]}.pdf"
            total = session.tab_summary()["page_count"]
            ranges_spec = str(body.get("ranges", "")).strip()
            indices = parse_page_ranges(ranges_spec, total) if ranges_spec else None
            dpi = int(body.get("dpi", 180))
            skip_existing = bool(body.get("skip_existing_text", False))
            with self._tracked(body) as progress:
                summary = ocr_pdf_to_searchable(
                    snap,
                    out_tmp,
                    page_indices=indices,
                    dpi=dpi,
                    skip_existing_text=skip_existing,
                    progress=progress,
                )
            base = Path(session.doc_name or "document").stem
            default_name = f"{base}_OCR可搜尋.pdf"
            app = self.app_state
            res = {} if preview_only else self._save_or_download(
                out_tmp,
                default_name,
                target_path=body.get("target_path"),
                use_native_save_dialog=bool(body.get("use_dialog", False)),
                protected_source=source_path,
            )
            res["summary"] = summary
            if (preview_only or body.get("apply_to_session")) and not res.get("cancelled"):
                with app._lock, session._lock:
                    # The right split document runs OCR while the left one stays active.
                    headers = getattr(self, "headers", None)
                    pinned = ((headers.get("X-FoldPDF-Tab") if headers else None) or "").strip()
                    current = app.tabs.get(pinned) if pinned else app.session
                    if current is not session or session.revision != source_revision:
                        if preview_only:
                            raise PDFEngineError("來源文件已切換或變更，請回到原分頁重新執行 OCR。")
                        return res
                    saved = res.get("saved_path")
                    res["document"] = app.open_in_new_tab(
                        saved or out_tmp, display_name=None if saved else default_name, mark_dirty=preview_only)
                    app.session.private_source |= session.private_source
                    app.session.ocr_source_path = source_path
            return res

        raise PDFEngineError(f"未知的操作路徑：{path}")


class FoldPDFServer:
    """Lifecycle wrapper around the local ThreadingHTTPServer."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        app_state: Optional[FoldPDFAppState] = None,
    ) -> None:
        self.app_state = app_state or FoldPDFAppState()
        self._httpd = ThreadingHTTPServer((host, port), _FoldPDFRequestHandler)
        self._httpd.app_state = self.app_state  # type: ignore[attr-defined]
        self.app_state.group.servers[id(self.app_state)] = self
        self._httpd.daemon_threads = True
        self.host, self.port = self._httpd.server_address[:2]
        self._thread: Optional[threading.Thread] = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    def start(self) -> str:
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="FoldPDFHTTP", daemon=True)
        self._thread.start()
        return self.url

    def window_closed(self) -> None:
        """The first server goes on receiving files from Explorer until the last window has closed."""
        if self.app_state.group.first is self.app_state:
            self.app_state.close_window()
        else:
            self.stop()

    def stop(self) -> None:
        group = self.app_state.group
        group.servers.pop(id(self.app_state), None)
        first = group.first is self.app_state
        if first:
            for server in list(group.servers.values()):
                server.stop()
        try:
            if self._thread:
                self._httpd.shutdown()
            self._httpd.server_close()
        finally:
            if first:
                self.app_state.close()
            else:
                self.app_state.close_window()
