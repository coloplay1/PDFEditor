"""Commercial-safe Traditional Chinese font catalog & ReportLab registration.

Bundled fonts: strictly SIL OFL 1.1 open-source Traditional Chinese fonts
(Noto Sans TC, Noto Serif TC, LXGW WenKai TC, jf-openhuninn).
System fonts: runtime-only discovery of TrueType (.ttf/.ttc) fonts already
installed on the user's own OS (never redistributed).
"""

from __future__ import annotations

import hashlib
import os
import re
import struct
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont

_FONT_LOCK = threading.RLock()
_REGISTERED_DEFAULT: Optional[str] = None
_REGISTERED_INFO: str = ""
_REGISTERED_BY_ID: dict[str, str] = {}
_CATALOG_CACHE: Optional[list[dict[str, Any]]] = None

# 4 bundled SIL OFL 1.1 open-source Traditional Chinese fonts
BUNDLED_FONT_SPECS: list[dict[str, str]] = [
    {
        "id": "builtin_noto_sans_tc",
        "filename": "NotoSansTC-Regular.ttf",
        "label": "思源黑體（Noto Sans TC）",
        "css_family": "FoldFont_NotoSansTC",
        "category": "builtin",
        "license": "SIL OFL 1.1",
    },
    {
        "id": "builtin_noto_serif_tc",
        "filename": "NotoSerifTC-Regular.ttf",
        "label": "思源宋體（Noto Serif TC）",
        "css_family": "FoldFont_NotoSerifTC",
        "category": "builtin",
        "license": "SIL OFL 1.1",
    },
    {
        "id": "builtin_lxgw_wenkai_tc",
        "filename": "LXGWWenKaiTC-Regular.ttf",
        "label": "霞鶩文楷（開源楷體）",
        "css_family": "FoldFont_LXGWWenKaiTC",
        "category": "builtin",
        "license": "SIL OFL 1.1",
    },
    {
        "id": "builtin_huninn",
        "filename": "jf-openhuninn-Regular.ttf",
        "label": "粉圓體（jf-openhuninn）",
        "css_family": "FoldFont_Huninn",
        "category": "builtin",
        "license": "SIL OFL 1.1",
    },
]

# Friendly Traditional Chinese display names & CSS families for well-known Windows system fonts
_WIN_FRIENDLY_NAMES: dict[str, tuple[str, str, int]] = {
    "msjh.ttc": ("微軟正黑體", "Microsoft JhengHei", 1),
    "msjhbd.ttc": ("微軟正黑體 Bold", "Microsoft JhengHei", 2),
    "msjhl.ttc": ("微軟正黑體 Light", "Microsoft JhengHei Light", 3),
    "kaiu.ttf": ("標楷體", "DFKai-SB", 4),
    "mingliu.ttc": ("細明體 / 新細明體", "PMingLiU", 5),
    "mingliub.ttc": ("細明體-ExtB", "PMingLiU-ExtB", 6),
    "msyh.ttc": ("微軟雅黑", "Microsoft YaHei", 7),
    "simsun.ttc": ("宋體 (SimSun)", "SimSun", 8),
    "simhei.ttf": ("黑體 (SimHei)", "SimHei", 9),
    "calibri.ttf": ("Calibri", "Calibri", 10),
    "arial.ttf": ("Arial", "Arial", 11),
    "times.ttf": ("Times New Roman", "Times New Roman", 12),
    "segoeui.ttf": ("Segoe UI", "Segoe UI", 13),
    "consola.ttf": ("Consolas", "Consolas", 14),
    "georgia.ttf": ("Georgia", "Georgia", 15),
    "verdana.ttf": ("Verdana", "Verdana", 16),
    "tahoma.ttf": ("Tahoma", "Tahoma", 17),
}


def _bundle_font_dirs() -> list[Path]:
    roots = [Path(__file__).resolve().parent]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.insert(0, Path(meipass) / "foldpdf")
        roots.insert(0, exe_dir / "_internal" / "foldpdf")
        roots.insert(0, exe_dir / "foldpdf")
    return [r / "assets" / "fonts" for r in roots]


def _is_truetype_outline(path: Path) -> bool:
    """Fast header check ensuring ReportLab TTFont can embed this .ttf/.ttc (excludes CFF .otf)."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
        if len(head) < 12:
            return False
        tag = head[:4]
        if tag in (b"\x00\x01\x00\x00", b"true"):
            return True
        if tag == b"ttcf":
            # Check first subfont inside TTC
            num_fonts = struct.unpack(">I", head[8:12])[0]
            if num_fonts < 1:
                return False
            first_offset = struct.unpack(">I", head[12:16])[0]
            with open(path, "rb") as f:
                f.seek(first_offset)
                sub_tag = f.read(4)
            return sub_tag in (b"\x00\x01\x00\x00", b"true")
        return False
    except OSError:
        return False


def _read_ttf_family_name(path: Path) -> Optional[str]:
    """Read localized Traditional Chinese (or English) font family name from TTF/TTC name table."""
    try:
        with open(path, "rb") as f:
            header = f.read(16)
            if len(header) < 12:
                return None
            sfnt_offset = 0
            if header[:4] == b"ttcf":
                sfnt_offset = struct.unpack(">I", header[12:16])[0]
            f.seek(sfnt_offset)
            sfnt = f.read(12)
            if len(sfnt) < 12:
                return None
            num_tables = struct.unpack(">H", sfnt[4:6])[0]
            name_offset = None
            name_length = 0
            for _ in range(min(num_tables, 64)):
                rec = f.read(16)
                if len(rec) < 16:
                    break
                if rec[:4] == b"name":
                    name_offset, name_length = struct.unpack(">II", rec[8:16])
                    break
            if name_offset is None or name_length < 6 or name_length > 2_000_000:
                return None
            f.seek(name_offset)
            data = f.read(name_length)
        if len(data) < 6:
            return None
        count = struct.unpack(">H", data[2:4])[0]
        str_storage = struct.unpack(">H", data[4:6])[0]

        best_zh_tw = None
        best_zh = None
        best_en = None
        best_any = None

        for i in range(min(count, 256)):
            off = 6 + i * 12
            if off + 12 > len(data):
                break
            pid, eid, lid, nid, length, soff = struct.unpack(">HHHHHH", data[off : off + 12])
            if nid not in (1, 4, 16):  # Family, Full Name, or Typographic Family
                continue
            start = str_storage + soff
            end = start + length
            if end > len(data) or length <= 0:
                continue
            raw = data[start:end]
            try:
                if pid in (0, 3):
                    text = raw.decode("utf-16-be", errors="ignore").strip()
                elif pid == 1 and eid == 0:
                    text = raw.decode("mac_roman", errors="ignore").strip()
                else:
                    continue
            except Exception:
                continue
            if not text or any(ord(ch) < 32 for ch in text):
                continue

            # Prefer nid=4 (Full name) or nid=1 (Family) cleanly
            if pid == 3 and lid in (0x0404, 0x0C04, 0x1404):  # zh-TW / zh-HK / zh-MO
                if best_zh_tw is None or nid == 1:
                    best_zh_tw = text
            elif pid == 3 and lid in (0x0804, 0x1004):  # zh-CN / zh-SG
                if best_zh is None or nid == 1:
                    best_zh = text
            elif pid == 3 and lid == 0x0409:  # en-US
                if best_en is None or nid == 1:
                    best_en = text
            elif best_any is None:
                best_any = text

        return best_zh_tw or best_zh or best_en or best_any
    except Exception:
        return None


def _font_names(path: Path) -> set[str]:
    """Every name a font file goes by, in all its languages. Documents mostly use the English ones."""
    names: set[str] = set()
    try:
        with open(path, "rb") as f:
            starts = [0]
            if f.read(4) == b"ttcf":
                f.seek(8)
                count = min(struct.unpack(">I", f.read(4))[0], 16)
                starts = struct.unpack(f">{count}I", f.read(4 * count))
            for start in starts:
                f.seek(start + 4)
                tables = f.read(8 + 16 * 64)
                for i in range(min(struct.unpack(">H", tables[:2])[0], 64)):
                    entry = tables[8 + 16 * i:24 + 16 * i]
                    if entry[:4] != b"name":
                        continue
                    offset, length = struct.unpack(">II", entry[8:16])
                    if length > 2_000_000:
                        break
                    f.seek(offset)
                    data = f.read(length)
                    count, base = struct.unpack(">HH", data[2:6])
                    for k in range(min(count, 512)):
                        platform, _, _, kind, size, at = struct.unpack(">6H", data[6 + 12 * k:18 + 12 * k])
                        if kind in (1, 4, 6, 16) and platform in (0, 1, 3):
                            text = data[base + at:base + at + size].decode(
                                "mac_roman" if platform == 1 else "utf-16-be", "ignore").strip()
                            if text:
                                names.add(text)
                    break
    except (OSError, struct.error):
        pass
    return names


def document_font_name(raw: bytes) -> str:
    """The name of a font as a document writes it. Older programs use the code page of Windows, not UTF-8."""
    name = ""
    for coding in ("utf-8", "cp950", "gb18030"):
        try:
            name = raw.decode(coding)
            break
        except UnicodeDecodeError:
            continue
    else:
        name = raw.decode("utf-8", "replace")
    return re.sub(r"^[A-Z]{6}\+", "", name).lstrip("@")


def _font_key(name: str) -> str:
    key = re.sub(r"[\s,_()（）-]", "", name.lower().removeprefix("foldfont_")).replace("cjk", "")
    return re.sub(r"(regular|roman|bold|italic|oblique|medium|semi|demi|light|black|heavy|ps|mt)+$", "", key) or key


def _installed(*keys: str) -> Optional[str]:
    return next((e["id"] for e in _CATALOG_CACHE or [] if e.get("category") == "system" and e["keys"] & set(keys)), None)


def has_font(name: str) -> bool:
    """Whether this computer has the font a document names, so that new letters look the same."""
    key = _font_key(name or "")
    with _FONT_LOCK:
        if _CATALOG_CACHE is None:
            list_available_fonts()
        return bool(key) and (any(key in e["keys"] for e in _CATALOG_CACHE or []) or
                              bool(re.search("^(noto(sans|serif)|sourcehan(sans|serif)|思源)", key)))


def match_font(name: str, *, bold: bool = False, serif: bool = False) -> tuple[str, bool]:
    """The font that comes closest to one of a document, and whether it is a bold face itself."""
    key = _font_key(name or "")
    with _FONT_LOCK:
        if _CATALOG_CACHE is None:
            list_available_fonts()
        assert _CATALOG_CACHE is not None
        same = [e for e in _CATALOG_CACHE if key and key in e["keys"]]
    if bold and (face := next((e for e in same if e["bold"]), None)):
        return face["id"], True
    if regular := next((e for e in same if not e["bold"]), None):
        return regular["id"], False
    if re.search("kai|楷", key):
        return _installed(*_KAI) or "builtin_lxgw_wenkai_tc", False
    if re.search("notosans|sourcehansans|思源黑體", key):
        return "builtin_noto_sans_tc", False
    if re.search("notoserif|sourcehanserif|思源宋體", key):
        return "builtin_noto_serif_tc", False
    if re.search("huninn|粉圓|圓體|yuan", key):
        return "builtin_huninn", False
    sans = re.search("sans|gothic|hei|黑|arial|helvetica|calibri|segoe|verdana|tahoma", key)
    if re.search("serif|mingliu|ming|song|sung|times|georgia|garamond|cambria|roman|明|宋", key) and not sans or (
            serif and not sans):
        return _installed(*_MING) or "builtin_noto_serif_tc", False
    if sans:
        return _installed(*_HEI) or "builtin_noto_sans_tc", False
    return default_font()


# What most documents in Taiwan are written in
_KAI, _MING, _HEI = ("dfkaisb", "標楷體"), ("pmingliu", "mingliu", "新細明體"), ("microsoftjhenghei", "微軟正黑體")


def default_font() -> tuple[str, bool]:
    """For text whose own font is unknown, such as scans"""
    return _installed(*_KAI) or _installed(*_MING) or "builtin_noto_sans_tc", False


def _system_font_dirs() -> list[Path]:
    dirs: list[Path] = []
    if sys.platform == "win32":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        dirs.append(windir / "Fonts")
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            dirs.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs.extend(
            [
                Path("/System/Library/Fonts"),
                Path("/Library/Fonts"),
                Path.home() / "Library" / "Fonts",
            ]
        )
    else:
        dirs.extend(
            [
                Path("/usr/share/fonts"),
                Path("/usr/local/share/fonts"),
                Path.home() / ".local" / "share" / "fonts",
            ]
        )
    return [d for d in dirs if d.is_dir()]


def _make_sys_font_id(path: Path) -> str:
    digest = hashlib.sha1(str(path).lower().encode("utf-8")).hexdigest()[:10]
    return f"sys_{digest}"


def _read_font(path: Path) -> Optional[tuple[str, Optional[str], set[str]]]:
    """Where a font is and what it is called. None for files that cannot be used."""
    try:
        if not path.is_file() or not _is_truetype_outline(path):
            return None
        return str(path.resolve()), _read_ttf_family_name(path), _font_names(path)
    except OSError:
        return None


def _build_font_catalog() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    # 1. Bundled 4 SIL OFL 1.1 open-source Traditional Chinese fonts
    font_dirs = _bundle_font_dirs()
    for spec in BUNDLED_FONT_SPECS:
        found: Optional[Path] = None
        for d in font_dirs:
            cand = d / spec["filename"]
            if cand.is_file() and _is_truetype_outline(cand):
                found = cand
                break
        if found is not None:
            resolved = str(found.resolve())
            seen_paths.add(resolved.lower())
            entries.append(
                {
                    "id": spec["id"],
                    "label": spec["label"],
                    "css_family": spec["css_family"],
                    "category": "builtin",
                    "license": spec["license"],
                    "path": resolved,
                    "subfont_index": 0,
                    "web_font_url": f"/api/fonts/file/{spec['id']}",
                }
            )

    # 2. Runtime discovery of OS-installed TrueType fonts (never redistributed!)
    sys_entries: list[tuple[int, str, dict[str, Any]]] = []
    seen_labels: set[str] = {e["label"].lower() for e in entries}

    for font_dir in _system_font_dirs():
        try:
            iterator = font_dir.rglob("*") if sys.platform != "win32" else font_dir.iterdir()
        except OSError:
            continue
        files = [p for p in iterator if p.suffix.lower() in (".ttf", ".ttc")]
        # Hundreds of small reads, each of which a virus scanner may look at
        with ThreadPoolExecutor(8) as pool:
            read = list(pool.map(_read_font, files))
        for p, about in zip(files, read):
            if about is None:
                continue
            resolved, parsed_name, names = about
            ext = p.suffix.lower()
            if resolved.lower() in seen_paths:
                continue

            fname_lower = p.name.lower()
            if fname_lower in _WIN_FRIENDLY_NAMES:
                label, css_fam, prio = _WIN_FRIENDLY_NAMES[fname_lower]
            else:
                label = css_fam = parsed_name or p.stem
                # Slightly prioritize CJK fonts over obscure symbol fonts
                has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in label)
                prio = 30 if has_cjk else 60

            if label.lower() in seen_labels:
                continue
            seen_labels.add(label.lower())
            seen_paths.add(resolved.lower())

            fid = _make_sys_font_id(p)
            sys_entries.append(
                (
                    prio,
                    label.lower(),
                    {
                        "id": fid,
                        "label": label,
                        "css_family": css_fam,
                        "category": "system",
                        "license": "本機系統字型",
                        "path": resolved,
                        "subfont_index": 1 if fname_lower == "mingliu.ttc" else 0,  # 新細明體, as in the preview
                        "web_font_url": f"/api/fonts/file/{fid}" if ext == ".ttf" else "",
                        "names": names,
                    },
                )
            )
    sys_entries.sort(key=lambda t: (t[0], t[1]))
    entries.extend(item for _, _, item in sys_entries)
    for entry in entries:
        names = {entry["label"], entry["css_family"], *(entry.pop("names", None) or _font_names(Path(entry["path"])))}
        entry["keys"] = {_font_key(n) for n in names}
        entry["bold"] = bool(re.search("bold", entry["label"], re.I))
    return entries


def list_available_fonts(*, refresh: bool = False) -> list[dict[str, Any]]:
    """Return catalog of bundled SIL OFL fonts + OS-installed TrueType fonts."""
    global _CATALOG_CACHE
    with _FONT_LOCK:
        if _CATALOG_CACHE is None or refresh:
            _CATALOG_CACHE = _build_font_catalog()
        return [
            {
                "id": e["id"],
                "label": e["label"],
                "css_family": e["css_family"],
                "category": e["category"],
                "license": e["license"],
                "web_font_url": e["web_font_url"],
            }
            for e in _CATALOG_CACHE
        ]


def get_font_file_path(font_id: str) -> Optional[Path]:
    """Return local path for a cataloged font ID (for safe @font-face serving)."""
    with _FONT_LOCK:
        if _CATALOG_CACHE is None:
            list_available_fonts()
        assert _CATALOG_CACHE is not None
        for entry in _CATALOG_CACHE:
            if entry["id"] == font_id:
                p = Path(entry["path"])
                return p if p.is_file() else None
    return None


def resolve_font_name(font_id: Optional[str] = None) -> str:
    """Register and return a ReportLab font alias for the requested font_id (or default CJK font)."""
    if not font_id or font_id in ("default", "auto"):
        return get_cjk_font_name()

    with _FONT_LOCK:
        if font_id in _REGISTERED_BY_ID:
            return _REGISTERED_BY_ID[font_id]

        if _CATALOG_CACHE is None:
            list_available_fonts()
        assert _CATALOG_CACHE is not None

        entry = next((e for e in _CATALOG_CACHE if e["id"] == font_id), None)
        if entry is None:
            return get_cjk_font_name()

        alias = f"FoldPDF_{font_id}"
        fpath = Path(entry["path"])
        try:
            if fpath.suffix.lower() == ".ttc":
                pdfmetrics.registerFont(TTFont(alias, str(fpath), subfontIndex=int(entry.get("subfont_index", 0))))
            else:
                pdfmetrics.registerFont(TTFont(alias, str(fpath)))
            _REGISTERED_BY_ID[font_id] = alias
            return alias
        except Exception:
            return get_cjk_font_name()


def get_cjk_font_name() -> str:
    """Register and return the default ReportLab font name capable of rendering Traditional Chinese."""
    global _REGISTERED_DEFAULT, _REGISTERED_INFO
    with _FONT_LOCK:
        if _REGISTERED_DEFAULT:
            return _REGISTERED_DEFAULT

        if _CATALOG_CACHE is None:
            list_available_fonts()
        assert _CATALOG_CACHE is not None

        # Prefer bundled SIL OFL fonts first, then CJK system fonts
        ordered = [e for e in _CATALOG_CACHE if e["category"] == "builtin"] + [
            e
            for e in _CATALOG_CACHE
            if e["category"] == "system"
            and (
                Path(e["path"]).name.lower() in ("msjh.ttc", "mingliu.ttc", "kaiu.ttf", "wqy-zenhei.ttc", "wqy-microhei.ttc", "uming.ttc")
                or "noto" in e["label"].lower()
                or "cjk" in e["label"].lower()
            )
        ]

        font_alias = "FoldPDF_TC"
        for entry in ordered:
            fpath = Path(entry["path"])
            try:
                if fpath.suffix.lower() == ".ttc":
                    pdfmetrics.registerFont(TTFont(font_alias, str(fpath), subfontIndex=int(entry.get("subfont_index", 0))))
                else:
                    pdfmetrics.registerFont(TTFont(font_alias, str(fpath)))
                _REGISTERED_DEFAULT = font_alias
                _REGISTERED_BY_ID[entry["id"]] = font_alias
                _REGISTERED_INFO = f"TrueType ({entry['label']})"
                return font_alias
            except Exception:
                continue

        # Guaranteed fallback: built-in Traditional Chinese CID font supported by PDF viewers/PDFium
        cid_name = "MSung-Light"
        try:
            pdfmetrics.registerFont(UnicodeCIDFont(cid_name))
            _REGISTERED_DEFAULT = cid_name
            _REGISTERED_INFO = "CID Fallback (MSung-Light)"
            return cid_name
        except Exception:
            _REGISTERED_DEFAULT = "Helvetica"
            _REGISTERED_INFO = "Fallback (Helvetica)"
            return "Helvetica"


def get_font_info() -> str:
    """Return human-readable summary of active default + available font count."""
    get_cjk_font_name()
    catalog = list_available_fonts()
    builtin_cnt = sum(1 for e in catalog if e["category"] == "builtin")
    sys_cnt = sum(1 for e in catalog if e["category"] == "system")
    return f"{_REGISTERED_INFO}（內建 {builtin_cnt} 套開源字型 + 系統 {sys_cnt} 套）"


class MissingGlyphError(ValueError):
    """No usable font in the offline catalog covers a requested character."""


def _fallback_face(ch: str, primary: str) -> str:
    # Check the same faces in the same order as the WebView preview. Avoid
    # probing arbitrary installed symbol fonts for everyday Chinese text.
    with _FONT_LOCK:
        if _CATALOG_CACHE is None:
            list_available_fonts()
        entries = _CATALOG_CACHE or []
        candidates = [e for e in entries if e["category"] == "builtin"]
        candidates.extend(e for e in entries if Path(e["path"]).name.lower() in
                          ("msjh.ttc", "mingliu.ttc", "kaiu.ttf", "msyh.ttc", "simsun.ttc"))
        for entry in candidates:
            alias = resolve_font_name(entry["id"])
            if alias == primary:
                continue
            cmap = getattr(pdfmetrics.getFont(alias).face, "charToGlyph", {})
            if cmap.get(ord(ch)):
                return alias
        # Source-only development installs can lack all four bundled TTFs.
        if not any(e["category"] == "builtin" for e in entries) and ord(ch) <= 0xFFFF:
            if "MSung-Light" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(UnicodeCIDFont("MSung-Light"))
            return "MSung-Light"
    raise MissingGlyphError(f"找不到可顯示「{ch}」的字型（U+{ord(ch):04X}），請更換字型或文字後重試。")


def font_runs(text: str, primary: str) -> list[tuple[str, str]]:
    """Keep supported glyphs in the chosen font and substitute only missing ones."""
    cmap = getattr(pdfmetrics.getFont(primary).face, "charToGlyph", None)
    if cmap is None:
        return [(primary, text)]
    runs = []
    choices = {}
    start = 0
    current = primary
    for i, ch in enumerate(text):
        if ch not in choices:
            choices[ch] = primary if ch.isspace() or cmap.get(ord(ch)) else _fallback_face(ch, primary)
        if choices[ch] != current:
            if i > start:
                runs.append((current, text[start:i]))
            current = choices[ch]
            start = i
    if start < len(text):
        runs.append((current, text[start:]))
    return runs


def text_width(text: str, primary: str, size: float) -> float:
    return sum(pdfmetrics.stringWidth(part, face, size) for face, part in font_runs(text, primary))


def draw_font_runs(canvas, text: str, x: float, y: float, primary: str, size: float, align="left") -> None:
    if align != "left":
        x -= text_width(text, primary, size) * (0.5 if align == "center" else 1.0)
    obj = canvas.beginText(x, y)
    for face, part in font_runs(text, primary):
        obj.setFont(face, size)
        obj.textOut(part)
    canvas.drawText(obj)
