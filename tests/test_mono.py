"""Sharp grayscale and black-and-white conversion of PDFs and pictures."""

from __future__ import annotations

import io
import time
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.colors import CMYKColor, CMYKColorSep, HexColor
from reportlab.pdfgen.canvas import Canvas

from foldpdf.batch_ops import BatchManager
from foldpdf.mono_ops import convert_image_to_mono, convert_pdf_to_mono
from foldpdf.pdf_engine import PDFEngineError, compress_pdf


def _render(path: Path, index: int = 0, scale: float = 2.0) -> np.ndarray:
    with open(path, "rb") as fh:
        doc = pdfium.PdfDocument(fh)
        page = doc[index]
        image = np.asarray(page.render(scale=scale).to_pil().convert("RGB")).astype(int)
        page.close()
        doc.close()
    return image


def _text(path: Path, index: int = 0) -> str:
    with open(path, "rb") as fh:
        doc = pdfium.PdfDocument(fh)
        page = doc[index]
        text = page.get_textpage().get_text_range()
        page.close()
        doc.close()
    return text


def _colorful(path: Path) -> Path:
    photo = Image.fromarray(np.stack([*np.meshgrid(np.arange(240), np.arange(160)), np.full((160, 240), 90)], 2).astype("uint8"))
    photo.save(path.with_suffix(".png"))
    c = Canvas(str(path), pagesize=(400, 500))
    c.setFont("Helvetica-Bold", 20)
    for i, color in enumerate(("#D32F2F", "#1565C0", "#F9A825", "#9E9E9E")):
        c.setFillColor(HexColor(color))
        c.drawString(20, 460 - i * 26, f"Color line {i}")
    # Header cells: light text on a tint, dark text on the same kind of tint.
    for x, tint, ink, word in ((200, "#90CAF9", "#FFFFFF", "LIGHT"), (300, "#A0A0A0", "#000000", "DARK")):
        c.setFillColor(HexColor(tint))
        c.rect(x, 440, 90, 34, fill=1, stroke=0)
        c.setFillColor(HexColor(ink))
        c.drawString(x + 8, 450, word)
    c.setFillColor(CMYKColor(1, 0.2, 0, 0))
    c.rect(20, 320, 60, 30, fill=1, stroke=0)
    c.setFillColor(CMYKColorSep(0, 0.5, 1, 0, spotName="SPOT"))
    c.rect(100, 320, 60, 30, fill=1, stroke=0)
    c.drawImage(str(path.with_suffix(".png")), 20, 180, 180, 120)
    c.saveState()
    area = c.beginPath()
    area.rect(20, 120, 300, 40)
    c.clipPath(area, stroke=0)
    c.linearGradient(20, 120, 320, 120, (HexColor("#D32F2F"), HexColor("#1565C0")))
    c.restoreState()
    c.linkURL("https://example.com", (20, 455, 120, 480))
    c.showPage()
    c.save()
    return path


def test_grayscale_keeps_vectors_and_picture_size(tmp_path):
    source = _colorful(tmp_path / "color.pdf")
    out = tmp_path / "gray.pdf"
    summary = convert_pdf_to_mono(source, out, mode="gray")
    assert summary["pages"] == 1 and summary["drawn_pages"] == 0

    before, after = _render(source), _render(out)
    assert (after.max(axis=2) - after.min(axis=2)).max() <= 2
    luminance = before @ np.array([0.299, 0.587, 0.114])
    assert np.abs(luminance - after[..., 0]).mean() < 4
    assert "Color line 3" in _text(out)
    with pikepdf.open(out) as pdf:
        images = [obj for obj in pdf.objects if isinstance(obj, pikepdf.Stream) and obj.get("/Subtype") == "/Image"]
        assert [(int(i.Width), int(i.Height), str(i.ColorSpace)) for i in images] == [(240, 160, "/DeviceGray")]
        assert b"Tj" in pdf.pages[0].Contents.read_bytes()


def test_black_white_is_pure_sharp_and_searchable(tmp_path):
    source = _colorful(tmp_path / "color.pdf")
    out = tmp_path / "bw.pdf"
    convert_pdf_to_mono(source, out, mode="bw")
    assert "Color line 0" in _text(out) and "LIGHT" in _text(out)
    with pikepdf.open(out) as pdf:
        page = pdf.pages[0]
        image = page.Resources.XObject.FoldMono
        assert int(image.BitsPerComponent) == 1
        assert int(image.Height) == round(500 / 72 * 600)
        assert [str(a.Subtype) for a in page.obj.Annots] == ["/Link"]

    # Text stays readable in both cells, whichever of text and tint is the darker one.
    view = _render(out, scale=600 / 72)[..., 0]
    unit = 600 / 72
    cell = lambda x: view[int((500 - 470) * unit):int((500 - 444) * unit), int((x + 6) * unit):int((x + 84) * unit)]
    light, dark = (cell(200) > 128).mean(), (cell(300) > 128).mean()
    assert 0.05 < light < 0.5, light   # white letters on black
    assert 0.5 < dark < 0.95, dark     # black letters on white
    # Light gray and amber letters do not disappear either.
    lines = view[int(30 * unit):int(130 * unit), int(20 * unit):int(150 * unit)]
    assert all((part < 128).mean() > 0.05 for part in np.array_split(lines, 4))


def test_scan_background_is_removed(tmp_path):
    scan = Image.new("RGB", (900, 1200), (232, 224, 200))
    draw = ImageDraw.Draw(scan)
    for i in range(20):
        draw.rectangle((80, 60 + i * 55, 700, 72 + i * 55), fill=(60, 60, 110))
    shade = np.asarray(scan).astype(float) * np.linspace(1, 0.6, 900)[None, :, None]
    shade += np.random.default_rng(3).normal(0, 4, shade.shape)
    picture = tmp_path / "scan.jpg"
    Image.fromarray(np.clip(shade, 0, 255).astype("uint8")).save(picture, quality=85)

    result = convert_image_to_mono(picture, tmp_path / "scan_bw", mode="bw")
    with Image.open(result) as image:
        assert image.mode == "1" and image.size == (1800, 2400)
        data = np.asarray(image)
    assert data[20:100, 20:1780].mean() > 0.999  # paper, including the shaded side
    assert data[124:140, 200:1380].mean() < 0.001  # ink

    gray = convert_image_to_mono(picture, tmp_path / "scan_gray", mode="gray", enhance=True)
    assert gray.suffix == ".jpg"
    with Image.open(gray) as image:
        assert image.mode == "L" and image.size == (900, 1200)
        assert np.asarray(image)[10:50, 10:890].min() > 225


def test_rotated_cropped_encrypted_and_unusual_pages(tmp_path):
    from pikepdf import Array, Dictionary, Name

    pdf = pikepdf.new()

    def add(content, **resources):
        page = pdf.add_blank_page(page_size=(300, 300))
        page.obj.Contents = pdf.make_stream(content)
        page.obj.Resources = Dictionary({f"/{k}": v for k, v in resources.items()})
        return page

    font = Dictionary(F=Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    page = add(b"1 0 0 rg 60 60 100 60 re f BT /F 20 Tf 0 0 1 rg 60 150 Td (Turned) Tj ET", Font=font)
    page.obj.CropBox = Array([40, 40, 260, 200])
    page.obj.Rotate = 90
    # A pattern colored from outside cannot be rewritten, so this page has to be drawn.
    tile = pdf.make_stream(b"0 0 10 10 re f", Type=Name.Pattern, PatternType=1, PaintType=2, TilingType=1,
                           BBox=Array([0, 0, 20, 20]), XStep=20, YStep=20, Resources=Dictionary())
    add(b"/CP cs 0 0.6 0 /P scn 50 50 200 200 re f BT /F 20 Tf 0 g 60 260 Td (Pattern) Tj ET",
        Pattern=Dictionary(P=tile), ColorSpace=Dictionary(CP=Array([Name.Pattern, Name.DeviceRGB])), Font=font)
    source = tmp_path / "locked.pdf"
    pdf.save(source, encryption=pikepdf.Encryption(owner="owner", user="open"))
    plain = tmp_path / "plain.pdf"
    pdf.save(plain)

    with pytest.raises(PDFEngineError):
        convert_pdf_to_mono(source, tmp_path / "never.pdf")
    for mode, drawn in (("gray", 1), ("bw", 2)):
        out = tmp_path / f"{mode}.pdf"
        assert convert_pdf_to_mono(source, out, mode=mode, password="open")["drawn_pages"] == drawn
        for index, word in enumerate(("Turned", "Pattern")):
            before, after = _render(plain, index), _render(out, index)
            assert before.shape == after.shape
            assert word in _text(out, index)
            assert (after.max(axis=2) - after.min(axis=2)).max() <= 2
            ink, now = before.min(axis=2) < 100, after[..., 0] < 190
            if word == "Turned":
                assert now[ink].mean() > 0.95 and now[~ink].mean() < 0.05  # in the same places as before
            else:
                assert now.mean() == pytest.approx(ink.mean(), rel=0.2)


def test_compression_leaves_black_white_pictures_alone(tmp_path):
    source, out, small = _colorful(tmp_path / "color.pdf"), tmp_path / "bw.pdf", tmp_path / "small.pdf"
    convert_pdf_to_mono(source, out, mode="bw")
    compress_pdf(out, small, level="balanced")
    with pikepdf.open(small) as pdf:
        assert int(pdf.pages[0].Resources.XObject.FoldMono.BitsPerComponent) == 1


def _wait(manager: BatchManager, job_id: str) -> dict:
    for _ in range(300):
        job = manager.get_job(job_id)
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("batch did not finish")


def test_batch_converts_only_chosen_pdfs_and_pictures(tmp_path):
    folder, out = tmp_path / "in", tmp_path / "out"
    folder.mkdir()
    _colorful(folder / "a.pdf")  # Also writes a.png beside it.
    Image.new("RGB", (300, 200), (200, 40, 40)).save(folder / "b.jpg")
    Image.new("RGB", (300, 200), (200, 40, 40)).save(folder / "skip.jpg")
    manager = BatchManager(tmp_path / "work", tmp_path / "export", lambda *a: "/download")
    try:
        assert [i["name"] for i in manager.add_paths(folder=folder)["queue"]] == ["a.pdf"]
        queue = manager.add_paths(folder=folder, images=True)["queue"]
        assert {i["name"]: i["kind"] for i in queue} == {"a.pdf": "pdf", "a.png": "image", "b.jpg": "image", "skip.jpg": "image"}
        by_name = {i["name"]: i["id"] for i in queue}
        assert manager.preview(by_name["b.jpg"], 1)[0].startswith(b"\x89PNG")

        chosen = [by_name[n] for n in ("a.pdf", "a.png", "b.jpg")]
        job = _wait(manager, manager.start_job(
            operation="mono", options={"mode": "gray"}, output_dir=str(out), suffix="_灰階", item_ids=chosen)["job_id"])
        assert job["succeeded"] == 3 and job["total"] == 3
        assert sorted(p.name for p in out.iterdir()) == ["a_灰階.pdf", "a_灰階.png", "b_灰階.jpg"]
        assert manager.preview(by_name["b.jpg"], 1, job_id=job["job_id"])[0].startswith(b"\x89PNG")

        # Together with a page operation a picture becomes a PDF. Black and white survives compression.
        job = _wait(manager, manager.start_job(steps=[
            {"operation": "compress", "options": {"level": "balanced"}},
            {"operation": "mono", "options": {"mode": "bw"}},
            {"operation": "resize", "options": {"target_size": "a4"}},
        ], output_dir=str(tmp_path / "chain"), suffix="_x", item_ids=chosen)["job_id"])
        assert job["succeeded"] == 3, job
        for name in ("a_x.pdf", "a_x_2.pdf", "b_x.pdf"):
            with pikepdf.open(tmp_path / "chain" / name) as pdf:
                assert int(pdf.pages[0].Resources.XObject.FoldMono.BitsPerComponent) == 1

        with pytest.raises(PDFEngineError, match="100 DPI"):
            manager.start_job(steps=[
                {"operation": "mono", "options": {}}, {"operation": "compress", "options": {"level": "extreme"}}])
        # A folder holding nothing but pictures is meant as pictures.
        only = tmp_path / "only"
        only.mkdir()
        Image.new("L", (50, 50)).save(only / "c.png")
        assert manager.add_paths(folder=only)["added"] == 1
    finally:
        manager.cleanup()
