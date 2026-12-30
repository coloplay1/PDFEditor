"""PDFium keeps shared state and must never run in two threads at once

The program takes _PDFIUM_LOCK around everything it does with PDFium. A call without it works nearly always, and once in
a few hundred runs it ends the whole process, far from its cause. So during the tests every call says whether the lock is
held. Calls of a test itself take the lock one by one, as the server of the same test may be drawing a page.
"""
from __future__ import annotations

import sys
import threading
import weakref
from contextlib import closing
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as raw
from PIL import Image

from foldpdf.pdf_engine import _PDFIUM_LOCK

PROGRAM = str(Path(__file__).resolve().parent.parent / "foldpdf")
LIBRARY = str(Path(pdfium.__file__).resolve().parent)
unlocked: list[str] = []


def _from_program() -> str:
    """Where the program called, seen from the innermost frame. Empty for a call of a test."""
    frame = sys._getframe(2)
    dropped = ""
    while frame is not None:
        name = frame.f_code.co_filename
        if name.startswith(PROGRAM):
            return dropped + f"{Path(name).name}:{frame.f_lineno} in {frame.f_code.co_name}"
        if name == weakref.__file__ and frame.f_back and not frame.f_back.f_code.co_filename.startswith(LIBRARY):
            # Nobody closed it. Python does when the last reference goes away, after the lock has been let go.
            dropped = f"an object left to Python, at {Path(frame.f_back.f_code.co_filename).name}:{frame.f_back.f_lineno}, "
        frame = frame.f_back
    return dropped or ("" if threading.current_thread() is threading.main_thread() else f"thread {threading.current_thread().name}")


class _Guarded:
    """A function of PDFium that notes when it is called without the lock"""

    def __init__(self, function: Any):
        self.__dict__["function"] = function

    def __call__(self, *args: Any) -> Any:
        if not _PDFIUM_LOCK._is_owned():
            place = _from_program()
            if place:
                unlocked.append(f"{self.function.__name__} from {place}")
        with _PDFIUM_LOCK:
            return self.function(*args)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.function, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self.function, name, value)


def install() -> None:
    for name in dir(raw):
        function = getattr(raw, name)
        if name.startswith(("FPDF", "FORM", "FSDK")) and hasattr(function, "argtypes") and not isinstance(function, (type, _Guarded)):
            setattr(raw, name, _Guarded(function))


def picture(path: str | Path, number: int = 0, scale: float = 2) -> Image.Image:
    """A page of a saved file as it looks. The server of the test may go on drawing meanwhile."""
    with (_PDFIUM_LOCK, closing(pdfium.PdfDocument(str(path))) as doc, closing(doc[number]) as page,
          closing(page.render(scale=scale)) as bitmap):
        return bitmap.to_pil().convert("RGB")
