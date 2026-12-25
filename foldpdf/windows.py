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
        # Set by the desktop program: (window, address, the window it comes from, whether it follows the mouse)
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


def _user32():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD]
    return user32


def _see_through(user32: Any, handle: int, on: bool) -> None:
    """Shows the tab bar below the window that is being dragged, as a sign that letting go puts the tab in there."""
    style, layered = user32.GetWindowLongW(handle, -20), 0x80000
    if on:
        user32.SetWindowLongW(handle, -20, style | layered)
        user32.SetLayeredWindowAttributes(handle, 0, 150, 2)
    else:
        user32.SetLayeredWindowAttributes(handle, 0, 255, 2)
        user32.SetWindowLongW(handle, -20, style & ~layered)


TAB_BAR = 46  # Height of the tab bar of the page with a little room, at 96 dpi


def _tab_bar_below(user32: Any, handle: int, point: tuple[int, int], windows: dict[int, Any]) -> Optional[tuple[Any, int]]:
    """The window whose tab bar or title bar is at this point, right below the one that is being dragged."""
    import ctypes
    from ctypes import wintypes

    below = user32.GetWindow(handle, 2)  # GW_HWNDNEXT: the next one further back
    while below:
        area, cloaked = wintypes.RECT(), wintypes.DWORD()
        user32.GetWindowRect(below, ctypes.byref(area))
        if (area.left <= point[0] < area.right and area.top <= point[1] < area.bottom
                and user32.IsWindowVisible(below) and not user32.IsIconic(below)):
            # Suspended store apps count as visible.
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(below), 14, ctypes.byref(cloaked), 4)
            if not cloaked.value:
                if int(below) not in windows:
                    return None
                origin = wintypes.POINT(0, 0)
                user32.ClientToScreen(below, ctypes.byref(origin))
                if point[1] >= origin.y + TAB_BAR * user32.GetDpiForSystem() / 96:
                    return None
                return windows[int(below)], point[0] - origin.x
        below = user32.GetWindow(below, 2)
    return None


def pointer() -> Optional[tuple[int, int]]:
    """Where the mouse is on the screen."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    point = wintypes.POINT()
    return (point.x, point.y) if _user32().GetCursorPos(ctypes.byref(point)) else None


def follow_pointer(handle: int, grab: Optional[tuple[int, int]] = None,
                   windows: Optional[dict[int, Any]] = None) -> Optional[tuple[Any, int]]:
    """Move a window with the mouse until the button is released, as if its title bar was held.

    `grab` is the place in the window that stays under the mouse. Without it that is the place where the mouse is.
    Returns which of the other `windows` it was let go over, and how far from the left of it.
    """
    import ctypes
    import time
    from ctypes import wintypes

    user32 = _user32()
    button = 2 if user32.GetSystemMetrics(23) else 1  # The left one, also when the buttons are swapped

    def held() -> bool:
        return bool(user32.GetAsyncKeyState(button) & 0x8000)

    def rect() -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        user32.GetWindowRect(handle, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    start = pointer()
    if not start or not held():
        return None
    left, top, right, _bottom = rect()
    if grab is None:
        grab = (start[0] - left, start[1] - top)
        if user32.IsZoomed(handle):
            # A maximized window gets its normal size back and stays under the mouse.
            share = grab[0] / max(1, right - left)
            user32.ShowWindowAsync(handle, 9)
            for _ in range(50):
                if not user32.IsZoomed(handle):
                    break
                time.sleep(0.01)
            left, _top, right, _bottom = rect()
            grab = (round((right - left) * share), grab[1])
    shown = over = None
    while held():
        point = pointer()
        if point and point != shown:
            shown = point
            # Same size and order, not activated, and without waiting for a page that is still loading
            user32.SetWindowPos(handle, None, point[0] - grab[0], point[1] - grab[1], 0, 0, 0x0001 | 0x0004 | 0x0010 | 0x4000)
            before, over = over, _tab_bar_below(user32, handle, point, windows or {})
            if bool(before) != bool(over):
                _see_through(user32, handle, bool(over))
        time.sleep(0.008)
    if over:
        _see_through(user32, handle, False)
    return over


GRAB = (150, 16)  # The place in a new window that is under the mouse: its title bar


def fit_window(point: Optional[tuple[int, int]], size: tuple[int, int], area: tuple[int, int, int, int],
               grab: tuple[int, int] = GRAB) -> tuple[int, int, int, int]:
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
        point = (old.left + 40 + GRAB[0], old.top + 40 + GRAB[1])
    info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
    if not user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(*point), 2), ctypes.byref(info)):
        return None
    work = info.rcWork
    return fit_window(point, (old.right - old.left, old.bottom - old.top), (work.left, work.top, work.right, work.bottom))
