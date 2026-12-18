"""Commercial-safe Traditional Chinese font resolution for ReportLab overlays."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional, Tuple

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont

_REGISTERED_FONT_NAME: Optional[str] = None
_REGISTERED_FONT_INFO: str = ""


def _candidate_font_paths() -> list[Tuple[Path, int]]:
    """Return candidate TrueType font files in priority order: (path, subfont_index)."""
    candidates: list[Tuple[Path, int]] = []

    # 1. Bundled SIL OFL open-source font (shipped in portable Windows builds)
    roots = [Path(__file__).resolve().parent]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.insert(0, Path(meipass) / "foldpdf")
        roots.insert(0, Path(sys.executable).resolve().parent / "foldpdf")

    for root in roots:
        font_dir = root / "assets" / "fonts"
        for name in (
            "NotoSansTC-Regular.ttf",
            "NotoSansTC-VariableFont_wght.ttf",
            "TW-Sung-98_1.ttf",
            "TW-Kai-98_1.ttf",
        ):
            p = font_dir / name
            if p.is_file():
                candidates.append((p, 0))

    # 2. Local OS TrueType Chinese fonts (runtime lookup only; never redistributed)
    if sys.platform == "win32":
        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for name, idx in (
            ("msjh.ttc", 0),
            ("mingliu.ttc", 0),
            ("kaiu.ttf", 0),
            ("simhei.ttf", 0),
        ):
            p = win_fonts / name
            if p.is_file():
                candidates.append((p, idx))
    elif sys.platform == "darwin":
        for p_str, idx in (
            ("/System/Library/Fonts/PingFang.ttc", 0),
            ("/Library/Fonts/Arial Unicode.ttf", 0),
        ):
            p = Path(p_str)
            if p.is_file():
                candidates.append((p, idx))
    else:
        for p_str, idx in (
            ("/usr/share/fonts/truetype/noto/NotoSansTC-Regular.ttf", 0),
            ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
            ("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", 0),
            ("/usr/share/fonts/truetype/arphic/uming.ttc", 0),
            ("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf", 0),
        ):
            p = Path(p_str)
            if p.is_file():
                candidates.append((p, idx))

    return candidates


def get_cjk_font_name() -> str:
    """Register and return a ReportLab font name capable of rendering Traditional Chinese."""
    global _REGISTERED_FONT_NAME, _REGISTERED_FONT_INFO
    if _REGISTERED_FONT_NAME:
        return _REGISTERED_FONT_NAME

    font_alias = "FoldPDF_TC"
    for font_path, subfont_idx in _candidate_font_paths():
        try:
            if font_path.suffix.lower() == ".ttc":
                pdfmetrics.registerFont(TTFont(font_alias, str(font_path), subfontIndex=subfont_idx))
            else:
                pdfmetrics.registerFont(TTFont(font_alias, str(font_path)))
            _REGISTERED_FONT_NAME = font_alias
            _REGISTERED_FONT_INFO = f"TrueType ({font_path.name})"
            return font_alias
        except Exception:
            continue

    # Guaranteed fallback: built-in Traditional Chinese CID font supported by PDF viewers/PDFium
    cid_name = "MSung-Light"
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(cid_name))
        _REGISTERED_FONT_NAME = cid_name
        _REGISTERED_FONT_INFO = "CID Fallback (MSung-Light)"
        return cid_name
    except Exception:
        _REGISTERED_FONT_NAME = "Helvetica"
        _REGISTERED_FONT_INFO = "Fallback (Helvetica)"
        return "Helvetica"


def get_font_info() -> str:
    """Return human-readable info about the active CJK font."""
    get_cjk_font_name()
    return _REGISTERED_FONT_INFO
