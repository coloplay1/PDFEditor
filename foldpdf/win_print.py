"""Printing on Windows without the preview of the browser: choose a printer, ask what it can do, send pages to it

FoldPDF has a print window of its own. Pages go to the printer as pictures in its resolution, through the same functions
of Windows that every other program uses, so nothing has to be installed. What only the maker of a printer knows (trays,
staples) is set in the window of its driver, which `setup` opens.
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


def available() -> bool:
    return sys.platform == "win32"


if sys.platform == "win32":
    from ctypes import wintypes

    _spool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    _gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)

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

    for _library, _name, _answer, *_takes in (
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

    def _numbers(name: str, what: int) -> list[int]:
        count = _spool.DeviceCapabilitiesW(name, None, what, None, None)
        if count <= 0:
            return []
        room = (wintypes.WORD * count)()
        return list(room[:max(0, _spool.DeviceCapabilitiesW(name, None, what, room, None))])

    def about(name: str, before: Optional[bytes] = None) -> dict[str, Any]:
        """What this printer can do and how it is set now. One in the network may take a moment to answer."""
        mode, known = _mode(_settings(name, before)), set(_numbers(name, 2))
        papers = [{"id": number, "name": paper, "width": width, "height": height} for paper, number, width, height in PAPERS if number in known]
        now = next((paper["id"] for paper in papers if paper["id"] == mode.dmPaperSize), 0)
        if not now:
            sheet = _sheet_of(name, before)
            papers.insert(0, {"id": 0, "name": "印表機目前的紙張", "width": round(sheet.width / sheet.dpi_x * 25.4, 1),
                              "height": round(sheet.height / sheet.dpi_y * 25.4, 1)})
        return {
            "color": _spool.DeviceCapabilitiesW(name, None, 32, None, None) == 1, "duplex": _spool.DeviceCapabilitiesW(name, None, 7, None, None) == 1,
            "papers": papers,
            "now": {"paper": now, "copies": max(1, mode.dmCopies) if mode.dmFields & DM_COPIES else 1,
                    "gray": bool(mode.dmFields & DM_COLOR and mode.dmColor == 1),
                    "landscape": bool(mode.dmFields & DM_ORIENTATION and mode.dmOrientation == 2),
                    "duplex": {2: "long", 3: "short"}.get(mode.dmDuplex, "off") if mode.dmFields & DM_DUPLEX else "off"},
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

    def setup(name: str, before: Optional[bytes], owner: int) -> Optional[bytes]:
        """The window of the driver. Its settings as data for the next call, or None when nothing was chosen"""
        ole = ctypes.windll.ole32
        started = ole.CoInitializeEx(None, 2) in (0, 1)  # Some drivers show parts of Explorer in there.
        try:
            block = _settings(name, before, owner, ask=True)
            return bytes(block) if block is not None else None
        finally:
            if started:
                ole.CoUninitialize()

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
        block = _settings(name, options.get("driver"))
        mode, copies = _mode(block), max(1, min(int(options.get("copies") or 1), 999))
        most = _spool.DeviceCapabilitiesW(name, None, 18, None, None)
        mode.dmFields |= DM_ORIENTATION | DM_COPIES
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
        pages = list(pages)
        turned = [lies(size, options.get("layout") or "auto") for size, _ in pages]
        mode.dmOrientation = 2 if turned[0] else 1
        block = _settings(name, bytes(block))  # The driver puts right what does not go together.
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
            for _ in range(1 if mode.dmCopies >= copies else copies):
                for (size, draw), lying in zip(pages, turned):
                    if report:
                        report(done)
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

    def setup(name: str, before: Optional[bytes], owner: int) -> Optional[bytes]:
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
