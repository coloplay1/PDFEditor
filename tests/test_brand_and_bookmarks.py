"""Tests for FoldPDF brand asset integrity, multi-size ICO compliance, bookmark extraction, and static routes."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

import pytest
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas

from foldpdf.pdf_engine import inspect_pdf, merge_files
from foldpdf.server import FoldPDFServer
from foldpdf.session import DocumentSession

ROOT = Path(__file__).resolve().parent.parent
BRAND_DIR = ROOT / "brand"
REQUIRED_ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


def _make_pdf(path: Path, pages: int = 2) -> Path:
    c = rl_canvas.Canvas(str(path), pagesize=A4)
    for i in range(pages):
        c.drawString(72, 740, f"{path.stem} p{i + 1}")
        c.showPage()
    c.save()
    return path


def test_brand_assets_and_tokens_exist():
    tokens = json.loads((BRAND_DIR / "tokens.json").read_text(encoding="utf-8"))
    assert tokens["colors"]["primary"] == "#00B8A5"
    assert tokens["colors"]["secondary"] == "#00695F"
    assert tokens["colors"]["dark"] == "#0B2239"
    assert tokens["colors"]["background"] == "#F5F7FA"
    assert tokens["colors"]["text"] == "#202124"
    assert tokens["colors"]["white"] == "#FFFFFF"

    required_files = [
        "Logo.svg",
        "Logo-light.svg",
        "Logo-dark.svg",
        "AppIcon.ico",
        "AppIcon.png",
        "PDF-FileIcon.ico",
        "SplashScreen.svg",
        "GitHub-Banner.svg",
        "GitHub-Banner.png",
        "favicon.ico",
    ]
    for name in required_files:
        p = BRAND_DIR / name
        assert p.is_file() and p.stat().st_size > 0, f"Missing brand asset: {name}"


def test_windows_ico_files_contain_all_required_resolutions():
    for ico_name in ("AppIcon.ico", "PDF-FileIcon.ico", "favicon.ico"):
        with Image.open(BRAND_DIR / ico_name) as im:
            sizes = sorted({w for (w, _h) in im.ico.sizes()})
        assert sizes == REQUIRED_ICO_SIZES, f"{ico_name} sizes mismatch: {sizes}"


def test_bookmark_extraction_from_merged_pdf(tmp_path: Path):
    p1 = _make_pdf(tmp_path / "第一章_摘要.pdf", pages=2)
    p2 = _make_pdf(tmp_path / "第二章_報表.pdf", pages=3)
    merged = tmp_path / "merged_with_bookmarks.pdf"

    merge_files([p1, p2], merged, add_bookmarks=True)
    info = inspect_pdf(merged)
    assert info["bookmarks"] == [
        {"title": "第一章_摘要", "page_number": 1, "level": 0},
        {"title": "第二章_報表", "page_number": 3, "level": 0},
    ]

    session = DocumentSession(work_dir=tmp_path / "sess")
    try:
        st = session.open_path(merged)
        assert len(st["bookmarks"]) == 2
        assert st["bookmarks"][1]["page_number"] == 3
    finally:
        session.close()


def test_server_serves_brand_assets_and_animation_modules():
    server = FoldPDFServer(port=0)
    base = server.start().rstrip("/")
    try:
        for path, expected_snippet in [
            ("/brand/Logo.svg", b"<svg"),
            ("/brand/Logo-light.svg", b"#00695F"),
            ("/brand/Logo-dark.svg", b"#00B8A5"),
            ("/brand-tokens.css", b"--brand-primary: #00B8A5"),
            ("/animations.js", b"FoldAnimations"),
        ]:
            with urllib.request.urlopen(f"{base}{path}", timeout=5) as resp:
                assert resp.status == 200
                assert expected_snippet in resp.read()

        with urllib.request.urlopen(f"{base}/favicon.ico", timeout=5) as resp:
            assert resp.status == 200
            assert len(resp.read()) > 100
    finally:
        server.stop()


def test_product_name_appears_once_in_native_title_bar(monkeypatch):
    """The OS title bar carries the name (no version); the page must not repeat it."""
    import sys
    from types import SimpleNamespace

    from foldpdf import main

    titles = []

    def create_window(title, **_kwargs):
        titles.append(title)
        raise RuntimeError("stop before opening a real window")

    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(
        create_window=create_window, FileDialog=SimpleNamespace(OPEN=1, FOLDER=2, SAVE=3), settings={},
    ))
    with pytest.raises(RuntimeError, match="stop before"):
        main._launch_desktop_window("http://127.0.0.1:1/", SimpleNamespace(group=SimpleNamespace()))
    assert titles == ["FoldPDF"]

    html = (ROOT / "foldpdf" / "web" / "index.html").read_text(encoding="utf-8")
    header = html.split('<header class="tabstrip">', 1)[1].split("</header>", 1)[0]
    assert "/brand/Logo.svg" not in header and "wm-pdf" not in header
    assert 'id="app-version"' in header


def test_document_icon_badge_distinguishes_it_from_executable():
    def has_badge(icon, size):
        frame = icon.ico.getimage((size, size)).convert("RGBA")
        colors = frame.crop((0, size // 2, size, size)).getcolors(maxcolors=size * size)
        red_pixels = sum(count for count, (r, g, b, a) in colors
                         if r > 160 and g < 85 and b < 105 and a > 220)
        return red_pixels > size * size * .05

    with Image.open(BRAND_DIR / "PDF-FileIcon.ico") as doc, Image.open(BRAND_DIR / "AppIcon.ico") as app:
        for size in REQUIRED_ICO_SIZES:
            assert has_badge(doc, size) and not has_badge(app, size), size
