"""What differs when FoldPDF is installed from the Microsoft Store (MSIX).

Windows keeps what a Store app writes to AppData or the registry in a private copy that
other programs cannot see. FoldPDF hands files to Word, Edge and the printer, so its own
files and temporary files go to the package's folder by its real path instead.
"""
from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Optional

APP_ID = "FoldPDF"  # Application Id in the manifest


def _current(function: str) -> str:
    """Ask Windows for the name of the running package; empty for an ordinary install."""
    if sys.platform != "win32":
        return ""
    try:
        ask = getattr(ctypes.WinDLL("kernel32"), function)
        ask.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.c_wchar_p]
        ask.restype = ctypes.c_long
        size = ctypes.c_uint32(0)
        ask(ctypes.byref(size), None)
        if not size.value:  # APPMODEL_ERROR_NO_PACKAGE
            return ""
        name = ctypes.create_unicode_buffer(size.value)
        return name.value if ask(ctypes.byref(size), name) == 0 else ""
    except (AttributeError, OSError):
        return ""


@lru_cache(maxsize=1)
def family_name() -> str:
    return _current("GetCurrentPackageFamilyName")


def is_store_app() -> bool:
    return bool(family_name())


def app_user_model_id() -> str:
    return f"{family_name()}!{APP_ID}"


def data_dir() -> Optional[Path]:
    """The package's own folder, which Windows removes together with the app."""
    if not is_store_app():
        return None
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    return base / "Packages" / family_name() / "LocalCache" / "FoldPDF"


def prepare() -> None:
    """Point temporary files of this process and its children to a folder other programs can read."""
    folder = data_dir()
    if folder is None:
        return
    temp = folder / "Temp"
    temp.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = os.environ["TMP"] = str(temp)
    tempfile.tempdir = str(temp)
