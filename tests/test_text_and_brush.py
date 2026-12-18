"""Regression cases for text grouping, draft selection and brush coordinates."""

import shutil
import subprocess
from pathlib import Path

import pypdfium2 as pdfium
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from foldpdf.editor_ops import apply_annotations, extract_page_text_blocks


def test_individually_positioned_title_keeps_page_number_separate(tmp_path: Path):
    source = tmp_path / "toc.pdf"
    c = Canvas(str(source), pagesize=(420, 260))
    c.scale(0.75, 0.75)
    c.setFont("Helvetica", 16)
    x = 40
    for char in "ABC2026":
        c.drawString(x, 200, char)
        x += stringWidth(char, "Helvetica", 16)
    c.drawString(x + 8, 200, ".....................")
    c.drawString(450, 200, "39")
    c.drawString(40, 170, "Next row")
    c.save()
    lines = extract_page_text_blocks(source, 0)["blocks"]
    assert {b["text"] for b in lines} == {"ABC2026", "39", "Next row"}
    assert all(b["font_size"] == 12 for b in lines)
    assert all(abs((b["ny"] + b["baseline"]) * 260 - 110) < 0.01
               for b in lines if b["text"] != "Next row")


def test_repeated_formatting_reads_latest_visible_run(tmp_path: Path):
    # Windows packaging downloads the bundled fonts after running the tests.
    # Use ReportLab's own Vera font so this fixture is independent of the OS.
    from unittest.mock import patch
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont("TestVera", "Vera.ttf"))
    path = tmp_path / "first.pdf"
    c = Canvas(str(path), pagesize=(500, 500))
    c.setFont("TestVera", 14)
    c.drawString(40, 400, "Invoice 1234")
    c.save()
    with patch("foldpdf.editor_ops.resolve_font_name", return_value="TestVera"):
        for i in range(2):
            blocks = extract_page_text_blocks(path, 0)["blocks"]
            assert len(blocks) == 1
            block = blocks[0]
            block.update(text="Invoice 9999", type="text_edit", page_index=0, font_id="vera")
            output = tmp_path / f"edited-{i}.pdf"
            apply_annotations(path, output, [block])
            path = output
            blocks = extract_page_text_blocks(path, 0)["blocks"]
            assert [b["text"] for b in blocks] == ["Invoice 9999"]
            assert blocks[0]["font_size"] == 14


def test_brush_export_tracks_centerline(tmp_path: Path):
    source, output = tmp_path / "blank.pdf", tmp_path / "lines.pdf"
    c = Canvas(str(source), pagesize=(400, 600))
    c.showPage()
    c.save()
    apply_annotations(source, output, [
        dict(type="ink", page_index=0, points=[[0.8, 0.3], [0.2, 0.3]],
             stroke_width=2, color="#FF0000"),
        dict(type="ink", page_index=0, points=[[0.2, 0.5], [0.5, 0.7], [0.8, 0.5]],
             stroke_width=3, color="#FF0000"),
    ])
    doc = pdfium.PdfDocument(str(output))
    try:
        page = doc[0]
        image = page.render(scale=2).to_pil().convert("RGB")
        for x, y in [(400, 360), (400, 840), (280, 720)]:
            assert image.getpixel((x, y))[1] < 60
            assert image.getpixel((x, y + 12))[1] > 240
    finally:
        doc.close()


def test_editor_gestures():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("Node.js is required for the JS gesture test")
    subprocess.run([node, str(Path(__file__).with_name("editor_gestures.js"))], check=True, timeout=15)


def test_ellipse_transparency_and_dashed_line(tmp_path: Path):
    source, output = tmp_path / "shape.pdf", tmp_path / "styled.pdf"
    c = Canvas(str(source), pagesize=(400, 600))
    c.showPage()
    c.save()
    apply_annotations(source, output, [
        dict(type="ellipse", nx=.25, ny=.25, nw=.5, nh=.5,
             stroke_width=4, opacity=.5, color="#FF0000"),
        dict(type="ink", points=[[.1, .1], [.9, .1]], stroke_width=4,
             dashed=True, color="#FF0000"),
    ])
    doc = pdfium.PdfDocument(str(output))
    try:
        image = doc[0].render(scale=2).to_pil().convert("RGB")
        assert 100 < image.getpixel((400, 300))[1] < 160
        assert image.getpixel((200, 300))[1] > 240
        assert image.getpixel((90, 120))[1] < 60
        assert image.getpixel((124, 120))[1] > 240
    finally:
        doc.close()
