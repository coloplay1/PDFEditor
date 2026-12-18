"""Main entry point for FoldPDF desktop application and CLI modes."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import traceback
import webbrowser
from pathlib import Path
from typing import Optional, Sequence

from . import APP_NAME, APP_VERSION
from .ipc import (
    StartupElectionLock,
    clear_instance_info,
    get_runtime_dir,
    try_forward_with_retry,
    write_instance_info,
)
from .office_converter import run_cli_worker
from .server import FoldPDFAppState, FoldPDFServer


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


def _launch_desktop_window(url: str, app_state: FoldPDFAppState) -> bool:
    """Try launching a native Edge WebView2 / platform desktop window via pywebview."""
    try:
        import webview  # type: ignore
    except ImportError:
        return False

    window_ref: dict[str, object] = {}

    def open_pdf_dialog():
        win = window_ref.get("win")
        if not win:
            return None
        file_types = ("PDF 與支援檔案 (*.pdf;*.png;*.jpg;*.jpeg;*.docx;*.xlsx;*.pptx)", "所有檔案 (*.*)")
        return win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=file_types)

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
        return win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True, file_types=file_types)

    def open_folder_dialog():
        win = window_ref.get("win")
        if not win:
            return None
        return win.create_file_dialog(webview.FOLDER_DIALOG)

    def save_file_dialog(default_filename: str):
        win = window_ref.get("win")
        if not win:
            return None
        if default_filename.lower().endswith(".zip"):
            file_types = ("ZIP 壓縮檔 (*.zip)", "所有檔案 (*.*)")
        else:
            file_types = ("PDF 檔案 (*.pdf)", "所有檔案 (*.*)")
        res = win.create_file_dialog(
            webview.SAVE_DIALOG,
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
        webview.start(debug=False)
        return True
    except Exception:
        logging.exception("WebView 啟動失敗，將改用系統預設瀏覽器開啟。")
        app_state.native_dialogs = {}
        return False


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)

    # Internal isolated COM conversion worker mode (for frozen Windows executable)
    if args.office_convert_worker:
        return run_cli_worker(args.office_convert_worker)

    _setup_logging()
    mode, initial_paths = _resolve_initial_intent(args)

    election_lock: Optional[StartupElectionLock] = None
    if not args.serve_only and not args.no_ipc:
        if initial_paths and try_forward_with_retry(mode or "merge", initial_paths, wait_seconds=0.35):
            return 0
        election_lock = StartupElectionLock()
        if not election_lock.acquire():
            # Another process is starting right now; wait and forward our paths to it
            if try_forward_with_retry(mode or "merge", initial_paths, wait_seconds=3.0):
                return 0

    app_state = FoldPDFAppState()
    server = FoldPDFServer(port=args.port, app_state=app_state)
    url = server.start()

    try:
        if not args.serve_only and not args.no_ipc:
            write_instance_info(server.port, app_state.token)
        if election_lock:
            election_lock.release()

        # Pre-load initial CLI files if any
        if initial_paths:
            if mode == "open" and len(initial_paths) == 1 and Path(initial_paths[0]).is_file():
                try:
                    app_state.session.open_path(initial_paths[0])
                except Exception:
                    logging.exception("開啟初始檔案失敗：%s", initial_paths[0])
            else:
                app_state.merge_queue.add_paths(initial_paths, recursive=False, from_external=True)
                app_state.emit_event("merge", {"count": app_state.merge_queue.get_state()["count"]})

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
            webbrowser.open(url)
            logging.info("%s started in browser: %s", APP_NAME, url)
            if sys.stdout is not None:
                print(f"{APP_NAME} 已於瀏覽器啟動：{url}（關閉此視窗或按 Ctrl+C 結束）", flush=True)
            try:
                import time

                while True:
                    time.sleep(1.0)
            except KeyboardInterrupt:
                return 0
        return 0
    except Exception:
        logging.error("未預期錯誤：\n%s", traceback.format_exc())
        return 1
    finally:
        if election_lock:
            election_lock.release()
        if not args.serve_only and not args.no_ipc:
            clear_instance_info(expected_pid=os.getpid())
        server.stop()


if __name__ == "__main__":
    raise SystemExit(main())
