"""Native Windows Standard File Open / Save As / Folder dialogs via Win32 API.

Uses comdlg32.dll (GetOpenFileNameW / GetSaveFileNameW) so FoldPDF always opens
the standard Microsoft Windows file dialog regardless of whether the UI runs
inside pywebview, Edge --app mode, or a local browser window.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import Any, Callable, Optional

if sys.platform == "win32":
    from ctypes import wintypes

    OFN_ALLOWMULTISELECT = 0x00000200
    OFN_EXPLORER = 0x00080000
    OFN_FILEMUSTEXIST = 0x00001000
    OFN_HIDEREADONLY = 0x00000004
    OFN_NOCHANGEDIR = 0x00000008
    OFN_OVERWRITEPROMPT = 0x00000002
    OFN_PATHMUSTEXIST = 0x00000800

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ("lStructSize", wintypes.DWORD),
            ("hwndOwner", wintypes.HWND),
            ("hInstance", wintypes.HINSTANCE),
            ("lpstrFilter", wintypes.LPCWSTR),
            ("lpstrCustomFilter", wintypes.LPWSTR),
            ("nMaxCustFilter", wintypes.DWORD),
            ("nFilterIndex", wintypes.DWORD),
            ("lpstrFile", wintypes.LPWSTR),
            ("nMaxFile", wintypes.DWORD),
            ("lpstrFileTitle", wintypes.LPWSTR),
            ("nMaxFileTitle", wintypes.DWORD),
            ("lpstrInitialDir", wintypes.LPCWSTR),
            ("lpstrTitle", wintypes.LPCWSTR),
            ("Flags", wintypes.DWORD),
            ("nFileOffset", wintypes.WORD),
            ("nFileExtension", wintypes.WORD),
            ("lpstrDefExt", wintypes.LPCWSTR),
            ("lCustData", ctypes.c_void_p),
            ("lpfnHook", ctypes.c_void_p),
            ("lpTemplateName", wintypes.LPCWSTR),
            ("pvReserved", ctypes.c_void_p),
            ("dwReserved", wintypes.DWORD),
            ("FlagsEx", wintypes.DWORD),
        ]

    _comdlg32 = ctypes.windll.comdlg32
    _user32 = ctypes.windll.user32
    _comdlg32.GetOpenFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
    _comdlg32.GetOpenFileNameW.restype = wintypes.BOOL
    _comdlg32.GetSaveFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
    _comdlg32.GetSaveFileNameW.restype = wintypes.BOOL


def documents_folder() -> str:
    """The documents of the user, also where OneDrive or an administrator moved them. Empty when there is none."""
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                folder = os.path.expandvars(winreg.QueryValueEx(key, "Personal")[0])
            if os.path.isdir(folder):
                return folder
        except OSError:
            pass
    home = Path.home()
    return next((str(folder) for folder in (home / "Documents", home) if folder.is_dir()), "")


def save_folder(*wanted: str) -> str:
    """The first of these folders that can be written to, else the documents.

    A window that is not told a real folder may open in one of the views of Windows, such as Home,
    where it answers every file name with "You can't save here".
    """
    for folder in wanted:
        if folder and os.path.isabs(folder) and os.path.isdir(folder) and os.access(folder, os.W_OK):
            return folder
    return documents_folder()


def _make_filter(pairs: list[tuple[str, str]]) -> str:
    parts: list[str] = []
    for label, pattern in pairs:
        parts.append(label)
        parts.append(pattern)
    return "\0".join(parts) + "\0\0"


def _parse_multi_buffer(buf: Any) -> list[str]:
    """Parse null-separated multi-select buffer returned by GetOpenFileNameW."""
    raw = ctypes.wstring_at(buf, len(buf))
    head, _, _ = raw.partition("\0\0")
    if not head:
        return []
    segments = [s for s in head.split("\0") if s]
    if len(segments) == 1:
        return [segments[0]]
    folder = Path(segments[0])
    return [str(folder / name) for name in segments[1:]]


def open_file_dialog(
    title: str = "開啟檔案",
    filters: Optional[list[tuple[str, str]]] = None,
    allow_multiple: bool = False,
) -> Optional[list[str]]:
    if sys.platform != "win32":
        return None
    buf_len = 65536 if allow_multiple else 4096
    file_buf = ctypes.create_unicode_buffer(buf_len)
    filter_str = _make_filter(
        filters
        or [
            (
                "所有支援檔案 (*.pdf;*.png;*.jpg;*.docx;*.xlsx;*.pptx)",
                "*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp;*.doc;*.docx;*.xls;*.xlsx;*.ppt;*.pptx",
            ),
            ("PDF 檔案 (*.pdf)", "*.pdf"),
            ("所有檔案 (*.*)", "*.*"),
        ]
    )
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = _user32.GetForegroundWindow()
    ofn.lpstrFilter = filter_str
    ofn.nFilterIndex = 1
    ofn.lpstrFile = ctypes.cast(file_buf, wintypes.LPWSTR)
    ofn.nMaxFile = buf_len
    ofn.lpstrTitle = title
    flags = OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_HIDEREADONLY | OFN_NOCHANGEDIR
    if allow_multiple:
        flags |= OFN_ALLOWMULTISELECT
    ofn.Flags = flags

    ok = _comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
    if not ok:
        return None
    if allow_multiple:
        res = _parse_multi_buffer(file_buf)
        return res or None
    val = file_buf.value.strip()
    return [val] if val else None


def save_file_dialog(default_filename: str = "FoldPDF_輸出.pdf") -> Optional[str]:
    if sys.platform != "win32":
        return None
    clean_name = Path(default_filename or "FoldPDF_輸出.pdf").name
    lower_name = clean_name.lower()
    if lower_name.endswith(".docx"):
        filters = [("Word 文件 (*.docx)", "*.docx")]
        def_ext = "docx"
    elif lower_name.endswith(".zip"):
        filters = [("ZIP 壓縮檔 (*.zip)", "*.zip"), ("所有檔案 (*.*)", "*.*")]
        def_ext = "zip"
    elif lower_name.endswith(".html"):
        filters = [("網頁報告 (*.html)", "*.html"), ("所有檔案 (*.*)", "*.*")]
        def_ext = "html"
    elif lower_name.endswith(".png"):
        filters = [("PNG 圖片 (*.png)", "*.png"), ("所有檔案 (*.*)", "*.*")]
        def_ext = "png"
    elif lower_name.endswith((".jpg", ".jpeg")):
        filters = [("JPEG 圖片 (*.jpg)", "*.jpg"), ("所有檔案 (*.*)", "*.*")]
        def_ext = "jpg"
    else:
        filters = [("PDF 檔案 (*.pdf)", "*.pdf"), ("所有檔案 (*.*)", "*.*")]
        def_ext = "pdf"

    file_buf = ctypes.create_unicode_buffer(clean_name, 4096)
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = _user32.GetForegroundWindow()
    ofn.lpstrFilter = _make_filter(filters)
    ofn.nFilterIndex = 1
    ofn.lpstrFile = ctypes.cast(file_buf, wintypes.LPWSTR)
    ofn.nMaxFile = 4096
    ofn.lpstrTitle = "另存新檔 — FoldPDF"
    ofn.lpstrInitialDir = documents_folder() or None  # Windows goes on from here to the folder used last.
    ofn.lpstrDefExt = def_ext
    ofn.Flags = OFN_EXPLORER | OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR

    ok = _comdlg32.GetSaveFileNameW(ctypes.byref(ofn))
    if not ok:
        return None
    val = file_buf.value.strip()
    return val or None


def open_folder_dialog(title: str = "選擇要合併的資料夾") -> Optional[str]:
    if sys.platform != "win32":
        return None
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore

        pythoncom.CoInitialize()
        try:
            shell = win32com.client.Dispatch("Shell.Application")
            hwnd = int(_user32.GetForegroundWindow() or 0)
            # 0x0041 = BIF_NEWDIALOGSTYLE | BIF_RETURNONLYFSDIRS
            folder = shell.BrowseForFolder(hwnd, title, 0x0041)
            if folder is None:
                return None
            return str(folder.Self.Path)
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        return None


def build_native_dialogs() -> dict[str, Callable[..., Any]]:
    """Return Windows native dialog callbacks on win32; empty dict on other OSes."""
    if sys.platform != "win32":
        return {}
    return {
        "open_pdf": lambda: open_file_dialog(
            title="開啟檔案 — FoldPDF",
            allow_multiple=False,
        ),
        "open_merge_files": lambda: open_file_dialog(
            title="選擇要合併的檔案（可多選）— FoldPDF",
            allow_multiple=True,
        ),
        "open_batch_pdfs": lambda: open_file_dialog(
            title="選擇要批次處理的 PDF 或圖片（可多選）— FoldPDF",
            filters=[
                ("PDF 與圖片", "*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp"),
                ("PDF 檔案 (*.pdf)", "*.pdf"),
                ("圖片檔案", "*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp"),
            ],
            allow_multiple=True,
        ),
        "open_folder": lambda: open_folder_dialog("選擇資料夾 — FoldPDF"),
        "open_output_folder": lambda: open_folder_dialog("選擇批次輸出資料夾 — FoldPDF"),
        "save_file": save_file_dialog,
    }
