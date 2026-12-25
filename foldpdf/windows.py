"""Several windows of one running FoldPDF.

Every window has its own tabs, its own events and its own local server, so nothing in it has to know about the
others. What belongs to the user rather than to a window is shared: settings, recent files, recovery drafts, the
merge list, the batch center and finished downloads. A tab moves by handing its document session over.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any, Callable, Optional

if TYPE_CHECKING:
    from .server import FoldPDFAppState, FoldPDFServer


class WindowGroup:
    """The open windows, the one used last at the end. The lock of the windows, which they share, guards it."""

    def __init__(self, first: "FoldPDFAppState"):
        self.first = first  # Its server also receives files from Explorer, even after its window has closed.
        self.windows: list[FoldPDFAppState] = [first]
        self.servers: dict[int, FoldPDFServer] = {}
        # Set by the desktop program: (window, address, the window it comes from, where it was dropped)
        self.open_native: Optional[Callable[..., None]] = None

    def current(self) -> "FoldPDFAppState":
        return self.windows[-1] if self.windows else self.first

    def others(self, window: "FoldPDFAppState") -> list["FoldPDFAppState"]:
        return [w for w in self.windows if w is not window]

    def used(self, window: "FoldPDFAppState") -> None:
        if window in self.windows and self.windows[-1] is not window:
            self.windows.remove(window)
            self.windows.append(window)

    def sessions(self) -> list[Any]:
        return [session for window in self.windows for session in window.tabs.values()]


def pointer_position(handle: int) -> dict[str, Any]:
    """Where the mouse is, whether that is over this window, and whether a drag was called off.

    The page cannot tell these: it does not see keys during a drag, and other windows may lie over this one.
    After Esc the mouse button is still held down, after a drop it is not.
    """
    if sys.platform != "win32":
        return {}
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAsyncKeyState.restype = ctypes.c_short
    point = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        return {}
    root = user32.GetAncestor(user32.WindowFromPoint(point), 2)  # GA_ROOT
    return {"x": point.x, "y": point.y, "inside": bool(handle) and int(root or 0) == int(handle),
            "cancelled": any(user32.GetAsyncKeyState(key) & 0x8000 for key in (0x01, 0x02, 0x1B))}


def fit_window(point: Optional[tuple[int, int]], size: tuple[int, int], area: tuple[int, int, int, int],
               grab: tuple[int, int] = (150, 16)) -> tuple[int, int, int, int]:
    """Left, top, width and height of a window that has its first tab under the mouse and stays on its screen."""
    left, top, right, bottom = area
    width, height = min(size[0], right - left), min(size[1], bottom - top)
    x, y = (point[0] - grab[0], point[1] - grab[1]) if point else (left, top)
    return (max(left, min(x, right - width)), max(top, min(y, bottom - height)), width, height)


def window_place(handle: int, point: Optional[tuple[int, int]]) -> Optional[tuple[int, int, int, int]]:
    """A place for a new window of the same size as this one, on the screen where the tab was dropped."""
    if sys.platform != "win32" or not handle:
        return None
    import ctypes
    from ctypes import wintypes

    class Placement(ctypes.Structure):
        _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                    ("ptMinPosition", wintypes.POINT), ("ptMaxPosition", wintypes.POINT),
                    ("rcNormalPosition", wintypes.RECT)]

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32")
    user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(Placement)]
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MonitorInfo)]
    placement = Placement(length=ctypes.sizeof(Placement))
    if not user32.GetWindowPlacement(handle, ctypes.byref(placement)):
        return None
    old = placement.rcNormalPosition
    if point is None:
        # From the menu: a little below the window it comes from
        point = (old.left + 40 + 150, old.top + 40 + 16)
    info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
    if not user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(*point), 2), ctypes.byref(info)):
        return None
    work = info.rcWork
    return fit_window(point, (old.right - old.left, old.bottom - old.top), (work.left, work.top, work.right, work.bottom))
