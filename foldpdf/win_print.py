"""Printing on Windows without the preview of the browser: choose a printer, ask what it can do, send pages to it

FoldPDF has a print window of its own. Pages go to the printer as pictures in its resolution, through the same functions
of Windows that every other program uses, so nothing has to be installed. What only the maker of a printer knows (trays,
staples) is set in the window of its driver, which `setup` opens. `system` opens the print window of Windows. Both begin with
what was chosen in FoldPDF, and tell what was changed.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Iterable, NamedTuple, Optional

from PIL import Image

from .pdf_engine import OperationCancelled, PDFEngineError

MOST_DPI = 300  # Letters are sharp then, and a page takes about 25 MB while it is sent.
# What people here have in their printers: name, number in Windows, width and height in mm
PAPERS = (("A4", 9, 210, 297), ("A3", 8, 297, 420), ("A5", 11, 148, 210), ("B4", 12, 257, 364), ("B5", 13, 182, 257),
          ("Letter", 1, 215.9, 279.4), ("Legal", 5, 215.9, 355.6))


class Sheet(NamedTuple):
    """A sheet as the printer sees it, in its dots: the whole paper, and where the part begins that it can print on"""
    width: int
    height: int
    left: int
    top: int
    dpi_x: int
    dpi_y: int


def placement(page: tuple[float, float], sheet: Sheet, actual: bool = False) -> tuple[int, int, int, int]:
    """Where a page of `page` points goes: left, top, width and height in dots, from the corner that can be printed on"""
    width, height = page[0] / 72 * sheet.dpi_x, page[1] / 72 * sheet.dpi_y
    scale = 1.0 if actual else min(sheet.width / width, sheet.height / height)
    if 0.997 < scale < 1.012:
        scale = 1.0  # A4 on A4 stays as it is, whatever both are rounded to.
    width, height = width * scale, height * scale
    return (round((sheet.width - width) / 2 - sheet.left), round((sheet.height - height) / 2 - sheet.top), round(width), round(height))


def lies(page: tuple[float, float], layout: str = "auto") -> bool:
    """Whether the sheet of a page lies on its long side: as the page does, or as it was chosen for all of them"""
    return layout == "landscape" if layout in ("portrait", "landscape") else page[0] > page[1]


def sequence(pages: int, copies: int, both_sides: bool) -> list[Optional[int]]:
    """The pages to send when the copies are ours to make, by number from 0. None is an empty side.

    On both sides of the sheets, a copy of 3 pages would otherwise be followed by the next one on the back of its last sheet.
    """
    order: list[Optional[int]] = []
    for copy in range(copies):
        if copy and both_sides and pages % 2:
            order.append(None)
        order.extend(range(pages))
    return order


def available() -> bool:
    return sys.platform == "win32"


if sys.platform == "win32":
    from ctypes import wintypes

    _spool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    _gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _dialogs = ctypes.WinDLL("comdlg32", use_last_error=True)

    class _DevMode(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", ctypes.c_wchar * 32), ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
            ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
            ("dmOrientation", ctypes.c_short), ("dmPaperSize", ctypes.c_short), ("dmPaperLength", ctypes.c_short),
            ("dmPaperWidth", ctypes.c_short), ("dmScale", ctypes.c_short), ("dmCopies", ctypes.c_short),
            ("dmDefaultSource", ctypes.c_short), ("dmPrintQuality", ctypes.c_short), ("dmColor", ctypes.c_short),
            ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
            ("dmCollate", ctypes.c_short), ("dmFormName", ctypes.c_wchar * 32), ("dmLogPixels", wintypes.WORD),
            ("dmBitsPerPel", wintypes.DWORD), ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
            ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD), ("dmICMMethod", wintypes.DWORD),
            ("dmICMIntent", wintypes.DWORD), ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
            ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD), ("dmPanningWidth", wintypes.DWORD),
            ("dmPanningHeight", wintypes.DWORD),
        ]

    class _DocInfo(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_int), ("lpszDocName", wintypes.LPCWSTR), ("lpszOutput", wintypes.LPCWSTR),
                    ("lpszDatatype", wintypes.LPCWSTR), ("fwType", wintypes.DWORD)]

    class _BitmapHead(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    class _PrinterName(ctypes.Structure):  # PRINTER_INFO_4W: quick, since no printer in the network is asked
        _fields_ = [("pPrinterName", wintypes.LPWSTR), ("pServerName", wintypes.LPWSTR), ("Attributes", wintypes.DWORD)]

    class _PrintDlg(ctypes.Structure):
        if ctypes.sizeof(ctypes.c_void_p) == 4:
            _pack_ = 1
        _fields_ = [("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND), ("hDevMode", wintypes.HGLOBAL), ("hDevNames", wintypes.HGLOBAL),
                    ("hDC", wintypes.HDC), ("Flags", wintypes.DWORD), ("nFromPage", wintypes.WORD), ("nToPage", wintypes.WORD),
                    ("nMinPage", wintypes.WORD), ("nMaxPage", wintypes.WORD), ("nCopies", wintypes.WORD), ("hInstance", wintypes.HINSTANCE),
                    ("lCustData", wintypes.LPARAM), ("lpfnPrintHook", ctypes.c_void_p), ("lpfnSetupHook", ctypes.c_void_p),
                    ("lpPrintTemplateName", wintypes.LPCWSTR), ("lpSetupTemplateName", wintypes.LPCWSTR), ("hPrintTemplate", wintypes.HGLOBAL),
                    ("hSetupTemplate", wintypes.HGLOBAL)]

    for _library, _name, _answer, *_takes in (
        (_kernel, "GlobalAlloc", wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t),
        (_kernel, "GlobalLock", ctypes.c_void_p, wintypes.HGLOBAL),
        (_kernel, "GlobalUnlock", wintypes.BOOL, wintypes.HGLOBAL),
        (_kernel, "GlobalSize", ctypes.c_size_t, wintypes.HGLOBAL),
        (_kernel, "GlobalFree", wintypes.HGLOBAL, wintypes.HGLOBAL),
        (_dialogs, "PrintDlgW", wintypes.BOOL, ctypes.POINTER(_PrintDlg)),
        (_dialogs, "CommDlgExtendedError", wintypes.DWORD),
        (_spool, "EnumPrintersW", wintypes.BOOL, wintypes.DWORD, wintypes.LPWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
         ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)),
        (_spool, "GetDefaultPrinterW", wintypes.BOOL, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)),
        (_spool, "OpenPrinterW", wintypes.BOOL, wintypes.LPWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p),
        (_spool, "ClosePrinter", wintypes.BOOL, wintypes.HANDLE),
        (_spool, "DeviceCapabilitiesW", ctypes.c_int, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.WORD, ctypes.c_void_p, ctypes.c_void_p),
        (_spool, "DocumentPropertiesW", wintypes.LONG, wintypes.HWND, wintypes.HANDLE, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
         wintypes.DWORD),
        (_gdi, "CreateDCW", wintypes.HDC, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p),
        (_gdi, "ResetDCW", wintypes.HDC, wintypes.HDC, ctypes.c_void_p),
        (_gdi, "DeleteDC", wintypes.BOOL, wintypes.HDC),
        (_gdi, "GetDeviceCaps", ctypes.c_int, wintypes.HDC, ctypes.c_int),
        (_gdi, "StartDocW", ctypes.c_int, wintypes.HDC, ctypes.POINTER(_DocInfo)),
        (_gdi, "StartPage", ctypes.c_int, wintypes.HDC),
        (_gdi, "EndPage", ctypes.c_int, wintypes.HDC),
        (_gdi, "EndDoc", ctypes.c_int, wintypes.HDC),
        (_gdi, "AbortDoc", ctypes.c_int, wintypes.HDC),
        (_gdi, "SetStretchBltMode", ctypes.c_int, wintypes.HDC, ctypes.c_int),
        (_gdi, "SetBrushOrgEx", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p),
        (_gdi, "StretchDIBits", ctypes.c_int, wintypes.HDC, *[ctypes.c_int] * 8, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.DWORD),
    ):
        _function = getattr(_library, _name)
        _function.restype, _function.argtypes = _answer, _takes

    DM_ORIENTATION, DM_PAPERSIZE, DM_COPIES, DM_COLOR, DM_DUPLEX, DM_COLLATE = 0x1, 0x2, 0x100, 0x800, 0x1000, 0x8000
    DM_OUT_BUFFER, DM_IN_PROMPT, DM_IN_BUFFER = 2, 4, 8
    DUPLEX = {"off": 1, "long": 2, "short": 3}

    def printers() -> dict[str, Any]:
        needed, number = wintypes.DWORD(), wintypes.DWORD()
        kinds = 0x2 | 0x4  # Those of this computer, and those that are connected
        _spool.EnumPrintersW(kinds, None, 4, None, 0, ctypes.byref(needed), ctypes.byref(number))
        names = []
        if needed.value:
            room = ctypes.create_string_buffer(needed.value)
            if not _spool.EnumPrintersW(kinds, None, 4, room, needed, ctypes.byref(needed), ctypes.byref(number)):
                raise PDFEngineError("無法取得印表機清單。")
            names = [entry.pPrinterName for entry in ctypes.cast(room, ctypes.POINTER(_PrinterName))[:number.value] if entry.pPrinterName]
        length = wintypes.DWORD(512)
        name = ctypes.create_unicode_buffer(512)
        usual = name.value if _spool.GetDefaultPrinterW(name, ctypes.byref(length)) else ""
        return {"printers": sorted(names, key=str.casefold), "default": usual if usual in names else (names[0] if names else "")}

    def _settings(name: str, before: Optional[bytes] = None, owner: int = 0, ask: bool = False) -> Optional[ctypes.Array]:
        """How a printer is set, as the block of data that belongs to its driver. None when the person closed the window."""
        handle = wintypes.HANDLE()
        if not _spool.OpenPrinterW(name, ctypes.byref(handle), None):
            raise PDFEngineError(f"無法使用印表機「{name}」，可能已移除或離線。")
        try:
            size = _spool.DocumentPropertiesW(None, handle, name, None, None, 0)
            if size <= 0:
                raise PDFEngineError(f"無法讀取印表機「{name}」的設定。")
            block = ctypes.create_string_buffer(max(size, len(before or b"")))
            how, given = DM_OUT_BUFFER, None
            if before:
                given = ctypes.create_string_buffer(before, max(size, len(before)))
                how |= DM_IN_BUFFER
            answer = _spool.DocumentPropertiesW(owner or None, handle, name, block, given, how | (DM_IN_PROMPT if ask else 0))
            if answer < 0:
                raise PDFEngineError(f"無法讀取印表機「{name}」的設定。")
            return block if answer == 1 else None
        finally:
            _spool.ClosePrinter(handle)

    def _mode(block: ctypes.Array) -> _DevMode:
        return ctypes.cast(block, ctypes.POINTER(_DevMode)).contents

    def _now(block: ctypes.Array) -> dict[str, Any]:
        """The settings that FoldPDF shows as well. The paper by its number in Windows"""
        mode = _mode(block)
        return {"paper": mode.dmPaperSize if mode.dmFields & DM_PAPERSIZE else 0, "copies": max(1, mode.dmCopies) if mode.dmFields & DM_COPIES else 1,
                "gray": bool(mode.dmFields & DM_COLOR and mode.dmColor == 1),
                "landscape": bool(mode.dmFields & DM_ORIENTATION and mode.dmOrientation == 2),
                "duplex": {2: "long", 3: "short"}.get(mode.dmDuplex, "off") if mode.dmFields & DM_DUPLEX else "off"}

    def _ready(name: str, options: dict[str, Any], landscape: bool) -> ctypes.Array:
        """The settings of a printer with what was chosen in FoldPDF"""
        block = _settings(name, options.get("driver"))
        mode, copies = _mode(block), max(1, min(int(options.get("copies") or 1), 999))
        most = _spool.DeviceCapabilitiesW(name, None, 18, None, None)
        mode.dmFields |= DM_ORIENTATION | DM_COPIES
        mode.dmOrientation = 2 if landscape else 1
        mode.dmCopies = copies if most >= copies else 1
        if most >= copies and copies > 1:
            mode.dmFields |= DM_COLLATE
            mode.dmCollate = 1
        if options.get("paper"):
            mode.dmFields |= DM_PAPERSIZE
            mode.dmPaperSize = int(options["paper"])
        if "gray" in options:
            mode.dmFields |= DM_COLOR
            mode.dmColor = 1 if options["gray"] else 2
        if options.get("duplex") in DUPLEX and _spool.DeviceCapabilitiesW(name, None, 7, None, None) == 1:
            mode.dmFields |= DM_DUPLEX
            mode.dmDuplex = DUPLEX[options["duplex"]]
        return _settings(name, bytes(block))  # The driver puts right what does not go together.

    def _for_later(name: str, options: dict[str, Any], block: bytes, keep: Iterable[str]) -> bytes:
        """What a window of Windows told, as the next print begins: with trays and staples, but without what was chosen for this one only"""
        later = ctypes.create_string_buffer(block, len(block))
        mode, old = _mode(later), _mode(_settings(name, options.get("driver")))
        for what, flags, fields in (("copies", DM_COPIES, ("dmCopies",)), ("gray", DM_COLOR, ("dmColor",)), ("duplex", DM_DUPLEX, ("dmDuplex",)),
                                    ("landscape", DM_ORIENTATION, ("dmOrientation",)),
                                    ("paper", DM_PAPERSIZE | 0x4 | 0x8 | 0x10000, ("dmPaperSize", "dmPaperLength", "dmPaperWidth", "dmFormName"))):
            if what not in keep:
                mode.dmFields = mode.dmFields & ~flags | old.dmFields & flags
                for field in fields:
                    setattr(mode, field, getattr(old, field))
        return bytes(later)

    def _numbers(name: str, what: int) -> list[int]:
        count = _spool.DeviceCapabilitiesW(name, None, what, None, None)
        if count <= 0:
            return []
        room = (wintypes.WORD * count)()
        return list(room[:max(0, _spool.DeviceCapabilitiesW(name, None, what, room, None))])

    def about(name: str, before: Optional[bytes] = None) -> dict[str, Any]:
        """What this printer can do and how it is set now. One in the network may take a moment to answer."""
        block, known = _settings(name, before), set(_numbers(name, 2))
        set_now = _now(block)
        papers = [{"id": number, "name": paper, "width": width, "height": height} for paper, number, width, height in PAPERS if number in known]
        now = next((paper["id"] for paper in papers if paper["id"] == set_now["paper"]), 0)
        if not now:
            sheet = _sheet_of(name, before)
            papers.insert(0, {"id": 0, "name": "印表機目前的紙張", "width": round(sheet.width / sheet.dpi_x * 25.4, 1),
                              "height": round(sheet.height / sheet.dpi_y * 25.4, 1)})
        return {
            "color": _spool.DeviceCapabilitiesW(name, None, 32, None, None) == 1, "duplex": _spool.DeviceCapabilitiesW(name, None, 7, None, None) == 1,
            "papers": papers,
            "now": {**set_now, "paper": now},
        }

    def _sheet(dc: int) -> Sheet:
        return Sheet(*(_gdi.GetDeviceCaps(dc, what) for what in (110, 111, 112, 113, 88, 90)))

    def _sheet_of(name: str, before: Optional[bytes]) -> Sheet:
        dc = _gdi.CreateDCW("WINSPOOL", name, None, _settings(name, before))
        if not dc:
            raise PDFEngineError(f"無法使用印表機「{name}」。")
        try:
            return _sheet(dc)
        finally:
            _gdi.DeleteDC(dc)

    def _with_windows(show: Callable[[], Any]) -> Any:
        """Some drivers show parts of Explorer in their windows."""
        ole = ctypes.windll.ole32
        started = ole.CoInitializeEx(None, 2) in (0, 1)
        try:
            return show()
        finally:
            if started:
                ole.CoUninitialize()

    def setup(name: str, options: dict[str, Any], owner: int) -> Optional[dict[str, Any]]:
        """The window of the driver, which begins with what was chosen in FoldPDF. None when it was closed without OK.

        driver: the settings as data for the next call. changed: what is different now, by the names of `about`
        """
        given = _ready(name, options, bool(options.get("landscape")))
        block = _with_windows(lambda: _settings(name, bytes(given), owner, ask=True))
        if block is None:
            return None
        before, now = _now(given), _now(block)
        changed = [what for what in now if now[what] != before[what]]
        return {"driver": _for_later(name, options, bytes(block), {*changed} - {"copies"}), "now": now, "changed": changed}

    def _memory(data: bytes) -> int:
        handle = _kernel.GlobalAlloc(0x42, len(data))  # It can be moved, and is empty at first.
        if not handle:
            raise PDFEngineError("記憶體不足，無法開啟列印視窗。")
        ctypes.memmove(_kernel.GlobalLock(handle), data, len(data))
        _kernel.GlobalUnlock(handle)
        return handle

    def _taken(handle: Optional[int]) -> bytes:
        if not handle:
            return b""
        try:
            return ctypes.string_at(_kernel.GlobalLock(handle), _kernel.GlobalSize(handle))
        finally:
            _kernel.GlobalUnlock(handle)

    def system(name: str, options: dict[str, Any], owner: int, span: Optional[tuple[int, int]], last: int) -> Optional[dict[str, Any]]:
        """The print window of Windows, which begins with what was chosen in FoldPDF. None when it was closed without printing.

        span: the first and the last page, or None for pages that do not follow each other. They cannot be changed there.
        The answer is that of `setup`, with the printer and the pages that were chosen.
        """
        given = _ready(name, options, bool(options.get("landscape")))
        mode = _mode(given)
        mode.dmFields |= DM_COPIES
        mode.dmCopies = copies = max(1, min(int(options.get("copies") or 1), 999))  # Also when the driver leaves the copies to us
        names, places = "", []
        for part in ("winspool", name, ""):
            places.append(4 + len(names))
            names += part + "\0"
        last = max(1, min(last, 0xFFFF))
        flags = 0x4 | 0x80000 | 0x100000  # No choice of objects, and no printing into a file of the printer
        if span is None:
            flags |= 0x8
        elif span != (1, last):
            flags |= 0x2
        asked = _PrintDlg(lStructSize=ctypes.sizeof(_PrintDlg), hwndOwner=owner or None, Flags=flags, nMinPage=1, nMaxPage=last, nCopies=copies)
        asked.nFromPage, asked.nToPage = span or (1, last)
        try:
            asked.hDevMode = _memory(bytes(given))
            asked.hDevNames = _memory(b"".join(place.to_bytes(2, "little") for place in [*places, 0]) + names.encode("utf-16-le"))
            if not _with_windows(lambda: _dialogs.PrintDlgW(ctypes.byref(asked))):
                code = _dialogs.CommDlgExtendedError()
                if code:
                    raise PDFEngineError(f"無法開啟系統列印視窗（{code:#x}）。")
                return None
            driver, told = _taken(asked.hDevMode), _taken(asked.hDevNames)
        finally:
            for handle in (asked.hDevMode, asked.hDevNames):
                if handle:
                    _kernel.GlobalFree(handle)
        place = int.from_bytes(told[2:4], "little") * 2
        printer = told[place:].decode("utf-16-le", "ignore").split("\0", 1)[0] or name
        block = ctypes.create_string_buffer(driver, len(driver))
        # Another printer begins with its own settings there. Only what was set in the window counts then, not that.
        before, now = _now(given if printer == name else _settings(printer)), _now(block)
        now["copies"] = max(asked.nCopies, now["copies"])
        changed = ["copies", *(what for what in now if what != "copies" and now[what] != before[what])]
        rare = "paper" in changed and now["paper"] not in [number for _, number, *_ in PAPERS]  # FoldPDF has no name for it.
        return {"printer": printer, "now": now, "changed": changed,
                "driver": _for_later(printer, options if printer == name else {}, driver, ["paper"] if rare else []),
                "span": None if span is None else (asked.nFromPage, asked.nToPage) if asked.Flags & 0x2 else (1, last)}

    def _draw(dc: int, image: Image.Image, place: tuple[int, int, int, int]) -> None:
        wide = (image.width * 3 + 3) & ~3
        data = image.convert("RGB").tobytes("raw", "BGR", wide, 1)
        head = _BitmapHead(ctypes.sizeof(_BitmapHead), image.width, -image.height, 1, 24, 0, len(data), 0, 0, 0, 0)
        _gdi.SetStretchBltMode(dc, 4)
        _gdi.SetBrushOrgEx(dc, 0, 0, None)
        if _gdi.StretchDIBits(dc, *place, 0, 0, image.width, image.height, data, ctypes.byref(head), 0, 0x00CC0020) <= 0:
            raise PDFEngineError("印表機沒有接受這一頁，已停止列印。")

    def send(name: str, title: str, pages: Iterable[tuple[tuple[float, float], Callable[[float], Image.Image]]], options: dict[str, Any],
             output: str = "", report: Optional[Callable[[int], None]] = None) -> None:
        """Prints the pages, each given by its size in points and a function that draws it at so many dots per point.

        A page that lies turns its sheet, unless one way is chosen for all. Ending between two pages takes back the whole job.
        """
        copies, pages = max(1, min(int(options.get("copies") or 1), 999)), list(pages)
        turned = [lies(size, options.get("layout") or "auto") for size, _ in pages]
        block = _ready(name, options, turned[0])
        mode = _mode(block)
        dc = _gdi.CreateDCW("WINSPOOL", name, None, block)
        if not dc:
            raise PDFEngineError(f"無法使用印表機「{name}」。")
        begun = False
        try:
            info = _DocInfo(ctypes.sizeof(_DocInfo), title[:200] or "FoldPDF", output or None, None, 0)
            if _gdi.StartDocW(dc, ctypes.byref(info)) <= 0:
                code = ctypes.get_last_error()
                if code == 1223:  # Closed the window that asked where to put the file
                    raise OperationCancelled()
                raise PDFEngineError(f"印表機「{name}」無法開始列印（{code}）。請確認印表機已連線。")
            begun, now, done = True, turned[0], 0
            both_sides = bool(mode.dmFields & DM_DUPLEX and mode.dmDuplex in (2, 3))
            for number in sequence(len(pages), 1 if mode.dmCopies >= copies else copies, both_sides):
                if report:
                    report(done)
                if number is None:
                    if _gdi.StartPage(dc) <= 0 or _gdi.EndPage(dc) <= 0:
                        raise PDFEngineError("印表機停止接收，已停止列印。")
                    continue
                (size, draw), lying = pages[number], turned[number]
                if lying != now:
                    mode.dmOrientation, now = 2 if lying else 1, lying
                    if not _gdi.ResetDCW(dc, block):
                        raise PDFEngineError("印表機無法改變紙張方向，已停止列印。")
                sheet = _sheet(dc)
                place = placement(size, sheet, options.get("fit") == "actual")
                image = draw(place[2] / size[0] * min(1.0, MOST_DPI / max(1, sheet.dpi_x)))
                if options.get("gray"):
                    image = image.convert("L")
                if _gdi.StartPage(dc) <= 0:
                    raise PDFEngineError("印表機停止接收，已停止列印。")
                _draw(dc, image, place)
                if _gdi.EndPage(dc) <= 0:
                    raise PDFEngineError("印表機停止接收，已停止列印。")
                done += 1
            if report:
                report(done)
            if _gdi.EndDoc(dc) <= 0:
                raise PDFEngineError("印表機沒有完成列印。")
            begun = False
        finally:
            if begun:
                _gdi.AbortDoc(dc)
            _gdi.DeleteDC(dc)

else:
    def printers() -> dict[str, Any]:
        return {"printers": [], "default": ""}

    def about(name: str, before: Optional[bytes] = None) -> dict[str, Any]:
        raise PDFEngineError("這台電腦無法直接列印。")

    def setup(name: str, options: dict[str, Any], owner: int) -> Optional[dict[str, Any]]:
        raise PDFEngineError("這台電腦無法直接列印。")

    def system(name: str, options: dict[str, Any], owner: int, span: Optional[tuple[int, int]], last: int) -> Optional[dict[str, Any]]:
        raise PDFEngineError("這台電腦無法直接列印。")

    def send(name: str, title: str, pages: Iterable[Any], options: dict[str, Any], output: str = "",
             report: Optional[Callable[[int], None]] = None) -> None:
        raise PDFEngineError("這台電腦無法直接列印。")


def writes_a_file(name: str) -> bool:
    """The printer of Windows that makes a PDF asks where to put it. FoldPDF asks itself, as it does for saving."""
    return name.casefold() == "microsoft print to pdf"


def check(folder: Path) -> str:
    """For the build on Windows: prints a page that stands and one that lies into a file, without anybody there"""
    from .pdf_engine import inspect_pdf

    found = printers()
    logging.info("Printers: %s", found)
    name = next((one for one in found["printers"] if writes_a_file(one)), "")
    if not name:
        return "no printer that writes a file"
    told = about(name)
    logging.info("%s: %s", name, told)
    steps: list[int] = []

    def page(color: str) -> Callable[[float], Image.Image]:
        def draw(scale: float) -> Image.Image:
            image = Image.new("RGB", (round(595 * scale), round(842 * scale)) if color == "red" else (round(842 * scale), round(595 * scale)), "white")
            image.paste(color, (0, 0, image.width // 2, image.height // 2))
            return image
        return draw

    def printed(layout: str) -> list[tuple[int, int]]:
        out = folder / f"{layout}.pdf"
        send(name, "FoldPDF", [((595, 842), page("red")), ((842, 595), page("blue"))], {"copies": 1, "paper": 9, "fit": "fit", "layout": layout}, str(out),
             steps.append)
        for _ in range(100):  # The driver writes the file after the last page.
            if out.is_file() and out.stat().st_size and not threading.Event().wait(0.3):
                try:
                    return [(round(one["width"]), round(one["height"])) for one in inspect_pdf(out)["pages"]]
                except Exception:  # Not all of it is there yet.
                    continue
            threading.Event().wait(0.1)
        raise RuntimeError("the printed file did not come")

    sizes = {layout: printed(layout) for layout in ("auto", "landscape", "portrait")}
    wanted = {"auto": [False, True], "landscape": [True, True], "portrait": [False, False]}
    if any([w > h for w, h in sizes[layout]] != wanted[layout] for layout in wanted) or steps != [0, 1, 2] * 3:
        raise RuntimeError(f"unexpected print: {sizes} {steps}")
    from .pdf_engine import render_page_png
    import io

    def near(image: Image.Image, spot: tuple[float, float], want: tuple[int, int, int]) -> bool:
        seen = image.getpixel((round(spot[0] * image.width), round(spot[1] * image.height)))
        return all(abs(a - b) < 40 for a, b in zip(seen, want))

    red, blue, white = (255, 0, 0), (0, 0, 255), (255, 255, 255)
    # Upright in the middle of a sheet that lies, a page is half as wide as the sheet: its colored quarter ends in the middle.
    for layout, number, spots in (("auto", 0, {(0.25, 0.25): red, (0.75, 0.75): white}), ("auto", 1, {(0.25, 0.25): blue, (0.75, 0.75): white}),
                                  ("landscape", 0, {(0.4, 0.25): red, (0.1, 0.25): white, (0.6, 0.25): white, (0.4, 0.75): white}),
                                  ("portrait", 1, {(0.25, 0.4): blue, (0.25, 0.1): white, (0.25, 0.6): white, (0.75, 0.4): white})):
        image = Image.open(io.BytesIO(render_page_png(folder / f"{layout}.pdf", number, scale=0.5))).convert("RGB")
        if not all(near(image, spot, want) for spot, want in spots.items()):
            raise RuntimeError(f"page {number + 1} of {layout} looks wrong")
    return f"{name}: {sizes}"
