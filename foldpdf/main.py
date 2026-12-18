"""Main entry point for FoldPDF desktop application and CLI modes."""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import subprocess
import sys
import traceback
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Sequence

from . import APP_NAME, APP_VERSION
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
    handlers: list[logging.Handler] = [logging.FileHandler(log_file, encoding="utf-8")]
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


def _launch_desktop_window(url: str, app_state: FoldPDFAppState) -> bool:
    """Launch a standalone native Windows Edge WebView2 window via pywebview."""
    try:
        import webview  # type: ignore
    except Exception:
        logging.exception("匯入 pywebview 失敗。")
        return False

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
        if lower.endswith(".zip"):
            file_types = ("ZIP 壓縮檔 (*.zip)", "所有檔案 (*.*)")
        elif lower.endswith(".png"):
            file_types = ("PNG 圖片 (*.png)", "所有檔案 (*.*)")
        elif lower.endswith((".jpg", ".jpeg")):
            file_types = ("JPEG 圖片 (*.jpg)", "所有檔案 (*.*)")
        else:
            file_types = ("PDF 檔案 (*.pdf)", "所有檔案 (*.*)")
        res = win.create_file_dialog(
            dlg_save,
            save_filename=default_filename,
            file_types=file_types,
        )
        if isinstance(res, (list, tuple)):
            return res[0] if res else None
        return res

    def activate_window():
        win = window_ref.get("win")
        if win is not None:
            try:
                win.restore()
            except Exception:
                pass

    app_state.native_dialogs = {
        "open_pdf": open_pdf_dialog,
        "open_merge_files": open_merge_files_dialog,
        "open_folder": open_folder_dialog,
        "save_file": save_file_dialog,
    }
    app_state.on_activate_window = activate_window

    win = webview.create_window(
        f"{APP_NAME} v{APP_VERSION}",
        url=url,
        width=1320,
        height=860,
        min_size=(960, 620),
        confirm_close=False,
    )
    window_ref["win"] = win
    try:
        if sys.platform == "win32":
            webview.start(gui="edgechromium", debug=False)
        else:
            webview.start(debug=False)
        return True
    except Exception:
        logging.exception("WebView2 原生視窗啟動失敗，將嘗試獨立 App 視窗模式。")
        from .win_dialogs import build_native_dialogs

        app_state.native_dialogs = build_native_dialogs()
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

    # Internal isolated COM conversion worker mode (for frozen Windows executable)
    if args.office_convert_worker:
        from .office_converter import run_cli_worker

        return run_cli_worker(args.office_convert_worker)

    _setup_logging()

    if args.check_webview:
        return _check_webview_packaging()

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
                    app_state.session.open_path(initial_paths[0])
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
