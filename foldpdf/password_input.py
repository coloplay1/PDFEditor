"""Temporarily prefer direct input in FoldPDF's own Windows password fields."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from threading import Lock


class _GuiInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("active", wintypes.HWND), ("focus", wintypes.HWND),
                ("other", wintypes.HWND * 4), ("caret", wintypes.RECT)]


def _focused_ime(root):
    user = ctypes.windll.user32
    info = _GuiInfo()
    info.cbSize = ctypes.sizeof(info)
    if not root or not user.GetGUIThreadInfo(0, ctypes.byref(info)) or not info.focus:
        return None
    if info.focus != root and not user.IsChild(wintypes.HWND(root), wintypes.HWND(info.focus)):
        return None
    default_ime = ctypes.windll.imm32.ImmGetDefaultIMEWnd
    default_ime.restype = wintypes.HWND
    return default_ime(wintypes.HWND(info.focus))


def _ime_message(hwnd, command, value=0):
    # WM_IME_CONTROL. Bound the wait when WebView2 is being closed.
    result = ctypes.c_size_t()
    ok = ctypes.windll.user32.SendMessageTimeoutW(
        wintypes.HWND(hwnd), 0x0283, command, value, 0x0002, 120, ctypes.byref(result)
    )
    return result.value if ok else None


class PasswordInput:
    def __init__(self, root_handle):
        self._root_handle = root_handle
        self._restore = None
        self._lock = Lock()

    def __call__(self, focused: bool):
        with self._lock:
            if not focused:
                previous, self._restore = self._restore, None
                if previous and previous == _focused_ime(self._root_handle()):
                    _ime_message(previous, 0x0006, 1)  # IMC_SETOPENSTATUS
                return
            handle = _focused_ime(self._root_handle())
            if handle and _ime_message(handle, 0x0005):  # IMC_GETOPENSTATUS
                if _ime_message(handle, 0x0006, 0) is not None:
                    self._restore = handle
