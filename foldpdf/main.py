"""Main entry point for FoldPDF desktop application and CLI modes."""

from __future__ import annotations

import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import shutil
import subprocess
import sys
import threading
import traceback
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional, Sequence

from . import APP_NAME, APP_VERSION, opening, packaged
from .ipc import (
    SingleInstanceGuard,
    clear_instance_info,
    get_runtime_dir,
    try_forward_with_retry,
    write_instance_info,
)

if TYPE_CHECKING:
    from .server import FoldPDFAppState


def _setup_logging() -> Path:
    log_dir = get_runtime_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "foldpdf.log"
    handlers: list[logging.Handler] = [
        RotatingFileHandler(log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8", delay=True)
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    return log_file


def _parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="FoldPDF", description=f"{APP_NAME} v{APP_VERSION}")
    parser.add_argument("--open", dest="open_files", nargs="*", help="開啟指定 PDF 檔案")
    parser.add_argument("--merge", dest="merge_files", nargs="*", help="將指定檔案或資料夾加入合併清單")
    parser.add_argument("--serve-only", action="store_true", help="僅啟動本機伺服器（供測試或瀏覽器模式使用）")
    parser.add_argument("--port", type=int, default=0, help="指定本機伺服器埠號（預設自動選擇）")
    parser.add_argument("--browser", action="store_true", help="改以系統預設瀏覽器開啟介面")
    parser.add_argument("--no-ipc", action="store_true", help="停用單一實例 IPC 轉發")
    parser.add_argument(
        "--check-webview",
        action="store_true",
        help="內部診斷：檢查原生桌面視窗（pywebview / pythonnet / WebView2）是否完整封裝",
    )
    parser.add_argument("--warm-up", action="store_true", help="內部使用：安裝時先載入元件，讓第一次開啟較快")
    parser.add_argument(
        "--office-convert-worker",
        nargs=2,
        metavar=("SRC", "DST"),
        help="內部使用：於獨立子行程執行 Microsoft Office 轉 PDF",
    )
    parser.add_argument("positional", nargs="*", help="拖曳或命令列傳入的檔案路徑")
    return parser.parse_args(list(argv))


def _resolve_initial_intent(args: argparse.Namespace) -> tuple[str, list[str]]:
    if args.merge_files is not None:
        paths = list(args.merge_files) + list(args.positional)
        return "merge", [p for p in paths if p]
    if args.open_files is not None:
        paths = list(args.open_files) + list(args.positional)
        if len(paths) > 1:
            return "merge", paths
        return "open", [p for p in paths if p]
    if args.positional:
        if len(args.positional) > 1 or any(Path(p).is_dir() for p in args.positional):
            return "merge", list(args.positional)
        return "open", list(args.positional)
    return "", []


def _check_webview_packaging() -> int:
    """Verify native desktop window dependencies are importable (used by Windows CI)."""
    try:
        import webview  # type: ignore

        logging.info("pywebview loaded: %s", getattr(webview, "__file__", "ok"))
        if sys.platform == "win32":
            import clr  # type: ignore  # noqa: F401
            import webview.platforms.edgechromium  # type: ignore  # noqa: F401
            import webview.platforms.winforms  # type: ignore  # noqa: F401

            logging.info("Windows pywebview / pythonnet / edgechromium verified.")
        return 0
    except Exception:
        logging.exception("WebView packaging verification failed.")
        return 1


def _find_edge_or_chrome_app_exe() -> Optional[str]:
    """Locate Microsoft Edge or Chrome on Windows for frameless --app fallback."""
    if sys.platform != "win32":
        return None
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return shutil.which("msedge") or shutil.which("chrome")


def _bring_win32_window_to_front(win: object = None, title_prefix: str = APP_NAME) -> None:
    """Reliably raise the FoldPDF desktop window above Windows Explorer without shrinking maximized windows."""
    if sys.platform != "win32":
        if win is not None:
            try:
                win.restore()
            except Exception:
                pass
        return

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    sw_show = 5
    sw_restore = 9
    hwnd_topmost = ctypes.c_void_p(-1)
    hwnd_notopmost = ctypes.c_void_p(-2)
    swp_nomove = 0x0002
    swp_nosize = 0x0001
    swp_showwindow = 0x0040
    swp_flags = swp_nomove | swp_nosize | swp_showwindow

    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetActiveWindow.argtypes = [wintypes.HWND]
    user32.SetActiveWindow.restype = wintypes.HWND
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    hwnd = 0
    # 1. Prefer direct WinForms native handle from pywebview if available
    if win is not None:
        native = getattr(win, "native", None)
        if native is not None:
            try:
                hwnd = int(native.Handle.ToInt64())
            except Exception:
                try:
                    hwnd = int(native.Handle)
                except Exception:
                    hwnd = 0

    # 2. Otherwise enumerate visible top-level windows for this PID or matching title prefix
    if not hwnd:
        my_pid = os.getpid()
        pid_matches: list[int] = []
        title_matches: list[int] = []
        enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _enum_cb(h: int, _lp: int) -> bool:
            if not user32.IsWindowVisible(h):
                return True
            length = user32.GetWindowTextLengthW(h)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(h, buf, length + 1)
            title = buf.value or ""
            proc_id = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(h, ctypes.byref(proc_id))
            if proc_id.value == my_pid and title_prefix.lower() in title.lower():
                pid_matches.append(int(h))
            elif title.lower().startswith(title_prefix.lower()):
                title_matches.append(int(h))
            return True

        try:
            user32.EnumWindows(enum_proc_t(_enum_cb), 0)
        except Exception:
            pass
        if pid_matches:
            hwnd = pid_matches[0]
        elif title_matches:
            hwnd = title_matches[0]

    if hwnd:
        try:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, sw_restore)
            elif not user32.IsWindowVisible(hwnd):
                user32.ShowWindow(hwnd, sw_show)

            fg_hwnd = user32.GetForegroundWindow()
            fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
            cur_tid = kernel32.GetCurrentThreadId()
            target_tid = user32.GetWindowThreadProcessId(hwnd, None)
            attached_fg = False
            attached_target = False
            try:
                if fg_tid and fg_tid != cur_tid:
                    attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
                if target_tid and target_tid != cur_tid:
                    attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))
                user32.SetWindowPos(hwnd, hwnd_topmost, 0, 0, 0, 0, swp_flags)
                user32.SetWindowPos(hwnd, hwnd_notopmost, 0, 0, 0, 0, swp_flags)
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                user32.SetActiveWindow(hwnd)
            finally:
                if attached_target:
                    user32.AttachThreadInput(cur_tid, target_tid, False)
                if attached_fg:
                    user32.AttachThreadInput(cur_tid, fg_tid, False)
        except Exception:
            logging.debug("Win32 視窗喚醒置頂發生非致命錯誤。", exc_info=True)

    # 3. Also nudge WinForms UI thread directly so internal focus/activation syncs cleanly
    if win is not None:
        native = getattr(win, "native", None)
        if native is not None:
            try:
                from System import Action  # type: ignore

                def _ui_activate():
                    try:
                        if int(native.WindowState) == 1:  # FormWindowState.Minimized
                            native.WindowState = 0  # FormWindowState.Normal
                        native.TopMost = True
                        native.Activate()
                        native.TopMost = False
                    except Exception:
                        pass

                native.BeginInvoke(Action(_ui_activate))
            except Exception:
                pass


def _bind_desktop_drop(win, url: str) -> None:
    """pywebview attaches the original path only to its Python drop event."""
    def on_drop(event):
        request = event.get("foldpdfDropId")
        files = event.get("dataTransfer", {}).get("files", [])
        if not request or not files:
            return
        paths = []
        for file in files:
            path = Path(file.get("pywebviewFullPath") or "")
            try:
                if not (path.is_absolute() and path.name == file.get("name")
                        and path.is_file() and path.stat().st_size == file.get("size")):
                    path = None
            except OSError:
                path = None
            paths.append(str(path) if path else None)
        # The page reads the files itself when one of them cannot be told for certain.
        detail = json.dumps({"id": request, "path": paths[0], "paths": paths if all(paths) else None})
        win.run_js(
            f"if (location.href === {json.dumps(url)}) "
            f"window.dispatchEvent(new CustomEvent('foldpdf-drop', {{detail: {detail}}}));"
        )

    try:
        if win.get_current_url() != url:
            return
        target = getattr(win.dom, "body", None) or win.dom.get_element("#center-stage")
        if target:
            target.on("drop", on_drop)
            win.run_js(
                "document.body.dataset.nativeDrop = '1';"
                "const _cs = document.getElementById('center-stage'); if (_cs) _cs.dataset.nativeDrop = '1';"
            )
    except Exception:
        logging.warning("無法啟用原生拖放路徑，改以檔案內容開啟。", exc_info=True)


def _create_window(webview, url: str, app_state: FoldPDFAppState, place: Optional[tuple[int, int, int, int]] = None):
    """One native window with its dialogs. `place` is left, top, width and height in pixels of the screen."""
    file_dialog_enum = getattr(webview, "FileDialog", None)
    dlg_open = getattr(file_dialog_enum, "OPEN", getattr(webview, "OPEN_DIALOG", 10))
    dlg_folder = getattr(file_dialog_enum, "FOLDER", getattr(webview, "FOLDER_DIALOG", 20))
    dlg_save = getattr(file_dialog_enum, "SAVE", getattr(webview, "SAVE_DIALOG", 30))

    window_ref: dict[str, object] = {}

    def open_pdf_dialog():
        win = window_ref.get("win")
        if not win:
            return None
        file_types = ("PDF 與支援檔案 (*.pdf;*.png;*.jpg;*.jpeg;*.docx;*.xlsx;*.pptx)", "所有檔案 (*.*)")
        return win.create_file_dialog(dlg_open, allow_multiple=False, file_types=file_types)

    def open_merge_files_dialog():
        win = window_ref.get("win")
        if not win:
            return None
        file_types = (
            "所有支援檔案 (*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp;*.doc;*.docx;*.xls;*.xlsx;*.ppt;*.pptx)",
            "PDF 檔案 (*.pdf)",
            "圖片檔案 (*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp)",
            "Office 檔案 (*.doc;*.docx;*.xls;*.xlsx;*.ppt;*.pptx)",
            "所有檔案 (*.*)",
        )
        return win.create_file_dialog(dlg_open, allow_multiple=True, file_types=file_types)

    def open_batch_pdfs_dialog():
        win = window_ref.get("win")
        if not win:
            return None
        file_types = (
            "PDF 與圖片 (*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp)",
            "PDF 檔案 (*.pdf)",
            "圖片檔案 (*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp)",
        )
        return win.create_file_dialog(dlg_open, allow_multiple=True, file_types=file_types)

    def open_folder_dialog():
        win = window_ref.get("win")
        if not win:
            return None
        return win.create_file_dialog(dlg_folder)

    def save_file_dialog(default_filename: str):
        win = window_ref.get("win")
        if not win:
            return None
        lower = default_filename.lower()
        if lower.endswith(".docx"):
            file_types = ("Word 文件 (*.docx)",)
        elif lower.endswith(".zip"):
            file_types = ("ZIP 壓縮檔 (*.zip)", "所有檔案 (*.*)")
        elif lower.endswith(".html"):
            file_types = ("網頁報告 (*.html)", "所有檔案 (*.*)")
        elif lower.endswith(".png"):
            file_types = ("PNG 圖片 (*.png)", "所有檔案 (*.*)")
        elif lower.endswith((".jpg", ".jpeg")):
            file_types = ("JPEG 圖片 (*.jpg)", "所有檔案 (*.*)")
        else:
            file_types = ("PDF 檔案 (*.pdf)", "所有檔案 (*.*)")
        from .win_dialogs import save_folder

        # Without a folder pywebview passes one that lacks its drive.
        origin = app_state.session.origin_path
        res = win.create_file_dialog(
            dlg_save,
            directory=save_folder(app_state.last_save_folder, os.path.dirname(origin) if origin else ""),
            save_filename=default_filename,
            file_types=file_types,
        )
        if isinstance(res, (list, tuple)):
            res = res[0] if res else None
        if res:
            app_state.last_save_folder = os.path.dirname(res)
        return res

    def activate_window():
        win = window_ref.get("win")
        threading.Thread(
            target=_bring_win32_window_to_front,
            args=(win, APP_NAME),
            daemon=True,
        ).start()

    app_state.native_dialogs = {
        "open_pdf": open_pdf_dialog,
        "open_merge_files": open_merge_files_dialog,
        "open_batch_pdfs": open_batch_pdfs_dialog,
        "open_folder": open_folder_dialog,
        "open_output_folder": open_folder_dialog,
        "save_file": save_file_dialog,
    }
    app_state.on_activate_window = activate_window

    options: dict[str, Any] = {"width": 1320, "height": 860}
    if place:
        # pywebview counts in units of 96 dpi.
        import ctypes

        scale = ctypes.windll.user32.GetDpiForSystem() / 96
        options = dict(zip(("x", "y", "width", "height"), (round(value / scale) for value in place)))
    from .server import _read_theme

    dark = opening.is_dark(_read_theme())
    win = webview.create_window(APP_NAME, url=url, min_size=(960, 620), confirm_close=False,
                                background_color=opening.PAPER[dark][0], **options)
    window_ref["win"] = win
    if sys.platform == "win32":
        from .password_input import PasswordInput

        from .windows import follow_pointer

        def move_window(grab=None):
            others = {w.window_handle(): w for w in app_state.group.others(app_state) if w.window_handle}
            return follow_pointer(app_state.window_handle(), grab, others)

        app_state.window_handle = lambda: int(win.native.Handle.ToInt64())
        app_state.move_window = move_window
        app_state.native_dialogs["password_focus"] = PasswordInput(app_state.window_handle)

    # Never wait for JS or a file dialog on the native UI thread. The regular
    # state poll delivers the request, then JS explicitly approves a second close.
    def on_closing():
        if app_state.exit_allowed.is_set() or not app_state.last_heartbeat:
            return True
        if app_state.printing_active.is_set():
            return False
        app_state.close_requested.set()
        return False

    win.events.loaded += lambda: _bind_desktop_drop(win, url)
    win.events.closing += on_closing

    def destroy():
        # A tab that went back into its window before its own page was there
        if not win.events.loaded.is_set():
            win.hide()
            win.events.loaded.wait(20)
        win.destroy()

    app_state.destroy_window = destroy

    def on_shown():
        # Files from Explorer go to the window used last.
        try:
            win.native.Activated += lambda _sender, _args: app_state.group.used(app_state)
        except Exception:
            logging.debug("無法得知視窗切換。", exc_info=True)

    def on_closed():
        # Not on the thread that draws the windows: it waits for requests that are still being answered.
        server = app_state.group.servers.get(id(app_state))
        if server:
            threading.Thread(target=server.window_closed, daemon=True).start()

    if sys.platform == "win32":
        win.events.shown += on_shown
        if app_state.group.first is app_state:
            opening.cover_until_loaded(win, dark)
    win.events.closed += on_closed
    return win


def _launch_desktop_window(url: str, app_state: FoldPDFAppState) -> bool:
    """Launch a standalone native Windows Edge WebView2 window via pywebview."""
    try:
        import webview  # type: ignore
    except Exception:
        logging.exception("匯入 pywebview 失敗。")
        return False

    group = app_state.group

    def open_native(window: FoldPDFAppState, address: str, source: FoldPDFAppState, follow: bool) -> None:
        from .windows import GRAB, pointer, window_place

        place = window_place(source.window_handle(), pointer() if follow else None) if source.window_handle else None
        _create_window(webview, address, window, place)
        if follow and window.move_window:
            def follow_mouse():
                over = window.move_window(GRAB)
                if over:
                    window.let_go(*over)

            threading.Thread(target=follow_mouse, daemon=True).start()

    group.open_native = open_native
    _create_window(webview, url, app_state)
    try:
        if sys.platform == "win32":
            webview.start(gui="edgechromium", debug=False)
        else:
            webview.start(debug=False)
        return True
    except Exception:
        logging.exception("WebView2 原生視窗啟動失敗，將嘗試獨立 App 視窗模式。")
        from .win_dialogs import build_native_dialogs

        group.open_native = None
        app_state.destroy_window = None
        app_state.native_dialogs = build_native_dialogs()
        app_state.on_activate_window = lambda: _bring_win32_window_to_front(None, APP_NAME)
        return False


def _launch_frameless_app_fallback(url: str) -> Optional[subprocess.Popen]:
    """Fallback to Edge/Chrome --app window (no address bar or tabs) if WebView2 fails."""
    exe = _find_edge_or_chrome_app_exe()
    if not exe:
        return None
    profile_dir = get_runtime_dir() / "app_window_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        "--window-size=1320,860",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=PasswordManagerOnboarding,AutofillServerCommunication",
    ]
    try:
        return subprocess.Popen(cmd)
    except Exception:
        logging.exception("Edge/Chrome --app 模式啟動失敗。")
        return None


def _wait_server_ready(port: int, timeout: float = 5.0) -> None:
    """Wait until local HTTP server is actively accepting connections before opening window."""
    import time
    import urllib.request

    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}/api/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.05)


def _wait_for_app_window_session(app_proc: subprocess.Popen, app_state: FoldPDFAppState) -> None:
    """Keep local server alive even when Edge spawns a new profile process on first launch."""
    import time

    started = time.time()
    while not app_state.shutdown_event.is_set():
        time.sleep(0.5)
        now = time.time()
        hb = app_state.last_heartbeat
        # If frontend has sent heartbeats, stay alive until heartbeat goes silent > 12s
        if hb > 0:
            if (now - hb) > 12.0 and app_proc.poll() is not None:
                return
            continue
        # Before first heartbeat arrives, allow generous grace period (20s) for first-run profile setup
        if (now - started) > 20.0 and app_proc.poll() is not None:
            return


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    packaged.prepare()

    # Internal isolated COM conversion worker mode (for frozen Windows executable)
    if args.office_convert_worker:
        from .office_converter import run_cli_worker

        return run_cli_worker(args.office_convert_worker)

    if args.check_webview:
        _setup_logging()
        return _check_webview_packaging()

    if args.warm_up:
        _setup_logging()
        return opening.warm_up()

    mode, initial_paths = _resolve_initial_intent(args)

    instance_guard: Optional[SingleInstanceGuard] = None
    if not args.serve_only and not args.no_ipc:
        instance_guard = SingleInstanceGuard()
        if not instance_guard.acquire():
            # Primary instance is already running or starting up right now.
            # Wait patiently through cold start and forward our intent/paths to it.
            forwarded = try_forward_with_retry(
                mode or "merge",
                initial_paths,
                wait_seconds=20.0,
                stop_if_no_lock=False,
            )
            if forwarded:
                logging.info("已將 %d 個路徑轉交給執行中的 FoldPDF 視窗。", len(initial_paths))
                return 0
            # Re-check once in case primary exited right before we finished forwarding
            if not instance_guard.acquire():
                logging.warning("偵測到已有 FoldPDF 正在執行但逾時未回應，略過開啟重複視窗。")
                return 0
        # We are the sole primary instance: remove any stale instance.json before booting server
        clear_instance_info()

    # A forwarding process must not hold the main log open during Windows rotation.
    _setup_logging()
    from .server import FoldPDFAppState, FoldPDFServer
    from .win_dialogs import build_native_dialogs

    app_state = FoldPDFAppState(native_dialogs=build_native_dialogs())
    server = FoldPDFServer(port=args.port, app_state=app_state)
    url = server.start()
    _wait_server_ready(server.port)

    try:
        # Pre-load initial CLI files BEFORE publishing instance.json so the first paint already has them
        if initial_paths:
            if mode == "open" and len(initial_paths) == 1 and Path(initial_paths[0]).is_file():
                try:
                    app_state.open_external_file(initial_paths[0])
                except Exception:
                    logging.exception("開啟初始檔案失敗：%s", initial_paths[0])
            else:
                q_state = app_state.merge_queue.add_paths(initial_paths, recursive=False, from_external=True)
                app_state.emit_event(
                    "merge",
                    {"count": q_state["count"], "incoming_seq": q_state["incoming_seq"]},
                )

        if not args.serve_only and not args.no_ipc:
            write_instance_info(server.port, app_state.token)

        if args.serve_only:
            logging.info("FoldPDF server ready: %s", url)
            if sys.stdout is not None:
                print(f"FoldPDF server ready: {url}", flush=True)
            try:
                import time

                while True:
                    time.sleep(1.0)
            except KeyboardInterrupt:
                return 0

        opened_native = False if args.browser else _launch_desktop_window(url, app_state)
        if not opened_native:
            app_proc = None if args.browser else _launch_frameless_app_fallback(url)
            if app_proc is not None:
                app_state.on_activate_window = lambda: _bring_win32_window_to_front(None, APP_NAME)
                logging.info("%s started in standalone Edge/Chrome app window: %s", APP_NAME, url)
                _wait_for_app_window_session(app_proc, app_state)
                return 0

            webbrowser.open(url)
            logging.info("%s started in browser: %s", APP_NAME, url)
            if sys.stdout is not None:
                print(f"{APP_NAME} 已於瀏覽器啟動：{url}（關閉此視窗或按 Ctrl+C 結束）", flush=True)
            try:
                import time

                while not app_state.shutdown_event.is_set():
                    time.sleep(1.0)
            except KeyboardInterrupt:
                return 0
        return 0
    except Exception:
        logging.error("未預期錯誤：\n%s", traceback.format_exc())
        return 1
    finally:
        if not args.serve_only and not args.no_ipc:
            clear_instance_info(expected_pid=os.getpid())
        server.stop()
        if instance_guard:
            instance_guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
