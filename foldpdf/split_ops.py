"""Take a PDF apart: by a number of pages, by its bookmarks, or by ranges of one's own.

The plan is made first and says which pages go into which file. The panel shows it before anything is written.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any, Optional, Sequence

import pikepdf

from .batch_ops import _sanitize_name
from .pdf_engine import PDFEngineError, _open_pikepdf, _write_bookmarks, parse_page_ranges

NAMINGS = ("title", "pages", "number")


def runs_text(pages: Sequence[int]) -> str:
    """0-based pages in their order, as "1-3+7"."""
    runs: list[list[int]] = []
    for page in pages:
        if runs and page == runs[-1][1] + 1:
            runs[-1][1] = page
        else:
            runs.append([page, page])
    return "+".join(str(a + 1) if a == b else f"{a + 1}-{b + 1}" for a, b in runs)


def _by_bookmarks(total: int, bookmarks: Sequence[dict[str, Any]], every_level: bool) -> list[tuple[list[int], str]]:
    if not bookmarks:
        raise PDFEngineError("這份文件沒有書籤，請改用其他拆分方式。")
    top = min(int(b.get("level", 0)) for b in bookmarks)
    starts: dict[int, list[str]] = {}
    for mark in bookmarks:
        page = int(mark["page_number"]) - 1
        if 0 <= page < total and (every_level or int(mark.get("level", 0)) == top):
            starts.setdefault(page, []).append(str(mark["title"]).strip())
    first = min(starts)
    parts = [(list(range(first)), "開頭頁面")] if first else []
    order = sorted(starts)
    for start, end in zip(order, [*order[1:], total]):
        # A page cannot be split, so sections that begin on the same page stay together.
        parts.append((list(range(start, end)), "、".join(dict.fromkeys(starts[start]))))
    return parts


def plan_split(total: int, base: str, options: dict[str, Any], bookmarks: Sequence[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """[{"name", "pages"}], with 0-based pages and names that differ, also for Windows."""
    mode, naming = options.get("mode") or "every", options.get("naming") or "pages"
    if mode not in ("every", "bookmarks", "ranges") or naming not in NAMINGS:
        raise PDFEngineError("不支援的拆分方式。")
    ranges = str(options.get("ranges") or "").strip()
    parts: list[tuple[list[int], str]]
    if mode == "every":
        try:
            every = int(options.get("every_n") or 0)
        except (TypeError, ValueError):
            every = 0
        if every < 1:
            raise PDFEngineError("每份頁數必須大於或等於 1。")
        pages = parse_page_ranges(ranges, total) if ranges else list(range(total))
        parts = [(pages[i:i + every], "") for i in range(0, len(pages), every)]
    elif mode == "ranges":
        pieces = [piece for piece in re.split(r"[,，、;；\n]+", ranges) if piece.strip()]
        if not pieces:
            raise PDFEngineError("請輸入每一份的頁碼，例如：1-3, 4-8。")
        parts = [(parse_page_ranges(re.sub(r"[+＋]", ",", piece), total), "") for piece in pieces]
    else:
        parts = _by_bookmarks(total, bookmarks, bool(options.get("every_level")))

    width, taken, plan = max(2, len(str(len(parts)))), set(), []
    for number, (pages, title) in enumerate(parts, 1):
        shown = runs_text(pages)
        if len(shown) > 40:
            shown = f"{shown[:36].rsplit('+', 1)[0]}等"
        wanted = f"{base}_第{shown}頁"
        if naming == "number":
            wanted = f"{base}_{number:0{width}d}"
        elif naming == "title" and title:
            wanted = title
        wanted = _sanitize_name(wanted[:120], f"{base}_{number:0{width}d}")
        name, again = wanted, 2
        while name.casefold() in taken:
            name, again = f"{wanted} ({again})", again + 1
        taken.add(name.casefold())
        plan.append({"name": f"{name}.pdf", "pages": pages})
    return plan


def describe_plan(plan: Sequence[dict[str, Any]], total: int) -> dict[str, Any]:
    """What the panel says about it. Pages that end up in no file are easily overlooked."""
    used = {page for part in plan for page in part["pages"]}
    return {
        "count": len(plan),
        "files": [{"name": part["name"], "pages": len(part["pages"]), "range": runs_text(part["pages"])} for part in plan],
        "left_out": runs_text([page for page in range(total) if page not in used]),
    }


def bookmarks_for(pages: Sequence[int], bookmarks: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The bookmarks of these pages, for a document that has only these."""
    place = {page: number for number, page in enumerate(pages, 1)}
    kept = [{**mark, "page_number": place[int(mark["page_number"]) - 1]} for mark in bookmarks if int(mark["page_number"]) - 1 in place]
    lowest = min((int(mark.get("level", 0)) for mark in kept), default=0)
    return [{**mark, "level": int(mark.get("level", 0)) - lowest} for mark in kept]


def write_split(source: str | Path, plan: Sequence[dict[str, Any]], folder: str | Path,
                bookmarks: Sequence[dict[str, Any]] = (), zip_output: Optional[str | Path] = None) -> list[Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    with _open_pikepdf(source) as pdf:
        for part in plan:
            with pikepdf.Pdf.new() as out:
                for page in part["pages"]:
                    out.pages.append(pdf.pages[page])
                own = bookmarks_for(part["pages"], bookmarks)
                if own:
                    _write_bookmarks(out, own)
                made.append(folder / part["name"])
                out.save(str(made[-1]))
    if zip_output:
        with zipfile.ZipFile(zip_output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in made:
                archive.write(path, arcname=path.name)
    return made
