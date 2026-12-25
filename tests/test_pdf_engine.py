"""Unit and integration tests for FoldPDF core PDF engine using synthetic fixtures."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pikepdf
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas

from foldpdf.pdf_engine import (
    PDFEngineError,
    PasswordRequiredError,
    apply_header_footer,
    apply_watermark,
    compress_pdf,
    inspect_pdf,
    merge_files,
    natural_sort_key,
    parse_page_ranges,
    pdf_to_images,
    protect_pdf,
    render_page_png,
    split_pdf_extract,
    unprotect_pdf,
)


def _make_sample_pdf(path: Path, num_pages: int = 3, with_big_image: bool = False) -> Path:
    c = rl_canvas.Canvas(str(path), pagesize=A4)
    for i in range(1, num_pages + 1):
        c.setFont("Helvetica", 20)
        c.drawString(72, 760, f"Synthetic Page {i}")
        if with_big_image:
            # Uncompressed-looking noisy RGB image so compression has meaningful savings
            img = Image.new("RGB", (1800, 1200), (240, 245, 255))
            draw = ImageDraw.Draw(img)
            for k in range(0, 1800, 30):
                draw.line([(k, 0), (1800 - k, 1200)], fill=(40 + (k % 180), 90, 200), width=4)
            tmp_img = path.parent / f"_tmp_img_{i}.png"
            img.save(tmp_img, format="PNG")
            c.drawImage(str(tmp_img), 60, 200, width=460, height=310)
            tmp_img.unlink(missing_ok=True)
        c.showPage()
    c.save()
    return path


def _make_sample_image(path: Path, fmt: str = "PNG", size=(640, 480)) -> Path:
    img = Image.new("RGBA" if fmt == "PNG" else "RGB", size, (37, 99, 235, 200) if fmt == "PNG" else (37, 99, 235))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, size[0] - 40, size[1] - 40], outline=(255, 255, 255), width=6)
    img.save(path, format=fmt)
    return path


def test_parse_page_ranges_and_natural_sort():
    assert parse_page_ranges("1-3, 5, 8-9", 10) == [0, 1, 2, 4, 7, 8]
    assert parse_page_ranges("3-1, 2", 5) == [2, 1, 0]
    with pytest.raises(PDFEngineError):
        parse_page_ranges("1-12", 5)
    with pytest.raises(PDFEngineError):
        parse_page_ranges("abc", 5)

    names = ["doc10.pdf", "doc2.pdf", "doc1.pdf", "doc20.pdf"]
    assert sorted(names, key=natural_sort_key) == ["doc1.pdf", "doc2.pdf", "doc10.pdf", "doc20.pdf"]


def test_inspect_and_render_png(tmp_path: Path):
    pdf = _make_sample_pdf(tmp_path / "sample.pdf", num_pages=2)
    info = inspect_pdf(pdf)
    assert info["page_count"] == 2
    assert info["is_encrypted"] is False

    png = render_page_png(pdf, 0, scale=1.0, extra_rotation=90)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(png)) as im:
        assert im.width > im.height  # rotated A4 portrait becomes landscape


def test_merge_mixed_pdf_and_images_with_bookmarks(tmp_path: Path):
    p1 = _make_sample_pdf(tmp_path / "01_report.pdf", num_pages=2)
    p2 = _make_sample_image(tmp_path / "02_scan.png", fmt="PNG")
    p3 = _make_sample_image(tmp_path / "03_photo.jpg", fmt="JPEG", size=(900, 600))
    # Multi-page TIFF
    tif_path = tmp_path / "04_multi.tiff"
    f1 = Image.new("RGB", (400, 300), (200, 50, 50))
    f2 = Image.new("RGB", (400, 300), (50, 200, 50))
    f1.save(tif_path, format="TIFF", save_all=True, append_images=[f2])

    out = tmp_path / "merged.pdf"
    res = merge_files([p1, p2, p3, tif_path], out, add_bookmarks=True, image_page_mode="a4")
    assert res["total_pages"] == 6  # 2 + 1 + 1 + 2
    assert inspect_pdf(out)["page_count"] == 6

    with pikepdf.open(out) as merged:
        with merged.open_outline() as outline:
            titles = [item.title for item in outline.root]
    assert titles == ["01_report", "02_scan", "03_photo", "04_multi"]


def test_split_extract_and_every_n(tmp_path: Path):
    from foldpdf.split_ops import plan_split, write_split

    src = _make_sample_pdf(tmp_path / "five.pdf", num_pages=5)
    extracted = tmp_path / "extracted.pdf"
    res = split_pdf_extract(src, [0, 2, 4], extracted)
    assert res["page_count"] == 3
    assert inspect_pdf(extracted)["page_count"] == 3

    zip_out = tmp_path / "chunks.zip"
    parts = write_split(src, plan_split(5, "five", {"every_n": 2}), tmp_path / "parts", zip_output=zip_out)
    assert len(parts) == 3  # 2, 2, 1
    assert zip_out.is_file()
    with zipfile.ZipFile(zip_out) as zf:
        assert len(zf.namelist()) == 3


def test_traditional_chinese_watermark_and_header_footer(tmp_path: Path):
    src = _make_sample_pdf(tmp_path / "doc.pdf", num_pages=2)
    wm_out = tmp_path / "wm_text.pdf"
    apply_watermark(src, wm_out, text="機密文件 僅供內部參考", tiled=True, opacity=0.25)
    assert inspect_pdf(wm_out)["page_count"] == 2
    assert render_page_png(wm_out, 0, scale=0.8).startswith(b"\x89PNG")

    logo = _make_sample_image(tmp_path / "logo.png", fmt="PNG", size=(200, 120))
    wm_img_out = tmp_path / "wm_img.pdf"
    apply_watermark(src, wm_img_out, image_path=logo, opacity=0.3)
    assert inspect_pdf(wm_img_out)["page_count"] == 2

    hf_out = tmp_path / "hf.pdf"
    apply_header_footer(
        src,
        hf_out,
        header_center="FoldPDF 測試文件",
        footer_center="第 {n} 頁 / 共 {total} 頁",
        start_number=1,
    )
    assert inspect_pdf(hf_out)["page_count"] == 2
    assert render_page_png(hf_out, 1, scale=0.8).startswith(b"\x89PNG")


def test_compress_reduces_heavy_image_pdf(tmp_path: Path):
    heavy = _make_sample_pdf(tmp_path / "heavy.pdf", num_pages=2, with_big_image=True)
    out = tmp_path / "compressed.pdf"
    res = compress_pdf(heavy, out, level="high")
    assert res["compressed_bytes"] < res["original_bytes"]
    assert res["saved_percent"] > 10.0
    assert inspect_pdf(out)["page_count"] == 2


def test_protect_and_unprotect_aes256(tmp_path: Path):
    src = _make_sample_pdf(tmp_path / "plain.pdf", num_pages=2)
    locked = tmp_path / "locked.pdf"
    protect_pdf(src, locked, user_password="Secret123!", allow_print=True, allow_copy=False)

    with pytest.raises(PasswordRequiredError):
        inspect_pdf(locked)

    info = inspect_pdf(locked, password="Secret123!")
    assert info["is_encrypted"] is True
    assert info["page_count"] == 2

    unlocked = tmp_path / "unlocked.pdf"
    unprotect_pdf(locked, unlocked, password="Secret123!")
    info_open = inspect_pdf(unlocked)
    assert info_open["is_encrypted"] is False
    assert info_open["page_count"] == 2


def test_pdf_to_images_and_zip(tmp_path: Path):
    src = _make_sample_pdf(tmp_path / "imgs.pdf", num_pages=2)
    zip_out = tmp_path / "imgs.zip"
    res = pdf_to_images(src, tmp_path / "out_imgs", fmt="jpg", dpi=120, zip_output=zip_out)
    assert res["count"] == 2
    with zipfile.ZipFile(zip_out) as zf:
        names = zf.namelist()
        assert len(names) == 2
        assert all(n.endswith(".jpg") for n in names)


def test_concurrent_render_and_chinese_path(tmp_path: Path):
    from concurrent.futures import ThreadPoolExecutor

    zh_dir = tmp_path / "測試使用者_中文資料夾"
    zh_dir.mkdir()
    src = _make_sample_pdf(zh_dir / "LIMS伺服器資安報告.pdf", num_pages=8)

    def _job(idx: int) -> bytes:
        return render_page_png(src, idx % 8, scale=1.2)

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(_job, range(24)))

    assert len(results) == 24
    assert all(b.startswith(b"\x89PNG\r\n\x1a\n") for b in results)


def test_header_footer_visible_on_offset_cropbox_and_rotated_pdf(tmp_path: Path):
    import io
    import pikepdf

    src = _make_sample_pdf(tmp_path / "cropped.pdf", num_pages=2)
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.pages[0].CropBox = [50, 50, 550, 750]
        pdf.pages[1].Rotate = 180
        pdf.save(src)

    out = tmp_path / "cropped_hf.pdf"
    apply_header_footer(
        src,
        out,
        footer_center="第 {n} 頁 / 共 {total} 頁",
        margin_pt=20,
        font_size=12,
        color="#000000",
    )

    for page_idx in (0, 1):
        png = render_page_png(out, page_idx, scale=1.5)
        im = Image.open(io.BytesIO(png)).convert("L")
        w, h = im.size
        bottom_strip = im.crop((0, int(h * 0.85), w, h))
        dark_px = sum(1 for px in bottom_strip.tobytes() if px < 200)
        assert dark_px > 40, f"Expected visible footer pixels on page {page_idx + 1}, got {dark_px}"


def test_compress_granular_options_grayscale_metadata_and_rasterize(tmp_path: Path):
    import pikepdf

    # Build a realistic photo/scan-like high-res RGB image PDF with metadata
    photo = Image.effect_noise((1600, 1100), 40).convert("RGB")
    photo_path = tmp_path / "scan_photo.png"
    photo.save(photo_path, format="PNG")

    heavy = tmp_path / "heavy_meta.pdf"
    c = rl_canvas.Canvas(str(heavy), pagesize=A4)
    for i in range(2):
        c.setFont("Helvetica", 14)
        c.drawString(50, 800, f"Scan Page {i + 1}")
        c.drawImage(str(photo_path), 40, 220, width=515, height=354)
        c.showPage()
    c.save()

    with pikepdf.open(heavy, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Author"] = "Sensitive Author"
        pdf.docinfo["/Title"] = "Internal Draft"
        pdf.save(heavy)

    out_custom = tmp_path / "compressed_custom.pdf"
    res = compress_pdf(
        heavy,
        out_custom,
        level="custom",
        image_dpi=100,
        jpeg_quality=55,
        grayscale=True,
        remove_metadata=True,
        rasterize_pages=False,
    )
    assert res["compressed_bytes"] < res["original_bytes"]
    assert res["saved_percent"] > 50.0
    assert res["settings"]["grayscale"] is True
    assert res["settings"]["remove_metadata"] is True
    with pikepdf.open(out_custom) as pdf:
        assert "/Author" not in pdf.docinfo
        assert len(pdf.pages) == 2

    out_raster = tmp_path / "compressed_extreme.pdf"
    res_r = compress_pdf(heavy, out_raster, level="extreme")
    assert res_r["compressed_bytes"] < res_r["original_bytes"]
    assert res_r["mode_used"] == "rasterized"
    assert inspect_pdf(out_raster)["page_count"] == 2


def test_compress_vector_grayscale_and_smask_png_visual_change(tmp_path: Path):
    from reportlab.lib.colors import blue, red

    rgba = Image.new("RGBA", (800, 600), (20, 120, 230, 255))
    dr = ImageDraw.Draw(rgba)
    dr.rectangle([50, 50, 750, 550], fill=(220, 40, 40, 210))
    rgba_path = tmp_path / "rgba_logo.png"
    rgba.save(rgba_path, format="PNG")

    src = tmp_path / "color_office.pdf"
    c = rl_canvas.Canvas(str(src), pagesize=A4)
    c.setFillColor(red)
    c.setFont("Helvetica-Bold", 24)
    c.drawString(60, 760, "COLOR TITLE")
    c.setFillColor(blue)
    c.rect(60, 660, 280, 50, fill=1, stroke=0)
    c.drawImage(str(rgba_path), 60, 200, width=400, height=300, mask="auto")
    c.showPage()
    c.save()

    out_gray = tmp_path / "gray_vector.pdf"
    res = compress_pdf(
        src,
        out_gray,
        level="custom",
        image_dpi=120,
        jpeg_quality=60,
        grayscale=True,
        rasterize_pages=False,
    )
    assert res["images_recompressed"] == 1
    png = render_page_png(out_gray, 0, scale=1.0)
    im = Image.open(io.BytesIO(png)).convert("RGB")
    raw = im.tobytes()
    colored = sum(
        1
        for i in range(0, len(raw), 3)
        if max(abs(raw[i] - raw[i + 1]), abs(raw[i + 1] - raw[i + 2]), abs(raw[i] - raw[i + 2])) > 12
    )
    assert colored == 0, f"Expected all vector & SMask colors to become grayscale, found {colored} colored pixels"


def test_compress_never_inflates_already_minimal_pdf(tmp_path: Path):
    src = _make_sample_pdf(tmp_path / "minimal.pdf", num_pages=2)
    out = tmp_path / "minimal_cmp.pdf"
    res = compress_pdf(src, out, level="medium")
    assert res["compressed_bytes"] <= res["original_bytes"]
    assert inspect_pdf(out)["page_count"] == 2


def test_truncated_pdf_auto_repairs_working_copy_for_rendering_without_modifying_original(tmp_path: Path):
    from foldpdf.pdf_engine import render_batch_preview
    from foldpdf.session import DocumentSession

    healthy = _make_sample_pdf(tmp_path / "healthy.pdf", num_pages=5)
    raw = healthy.read_bytes()
    truncated = tmp_path / "truncated_tail.pdf"
    truncated_bytes = raw[: int(len(raw) * 0.82)]
    truncated.write_bytes(truncated_bytes)

    session = DocumentSession()
    try:
        doc_state = session.open_path(truncated)
        assert doc_state["page_count"] == 5
        for page_entry in doc_state["pages"]:
            png = session.render_page(page_entry["uid"], scale=0.8)
            assert png[:8] == b"\x89PNG\r\n\x1a\n"
            img = Image.open(io.BytesIO(png))
            assert img.size[0] > 100 and img.size[1] > 100
        # Batch preview on the original truncated file also succeeds without mutating original.
        batch_png, w, h = render_batch_preview(truncated, 0)
        assert batch_png[:8] == b"\x89PNG\r\n\x1a\n"
        assert w > 100 and h > 100
        # What was repaired can be saved, and the result is complete for other programs.
        import pypdf

        from foldpdf.pdf_engine import apply_watermark

        session.export_assembled_pdf(tmp_path / "saved.pdf")
        assert len(pypdf.PdfReader(str(tmp_path / "saved.pdf"), strict=True).pages) == 5
        # The original alone, as in batch processing, can be worked on too.
        apply_watermark(truncated, tmp_path / "marked.pdf", text="A")
        assert len(pypdf.PdfReader(str(tmp_path / "marked.pdf")).pages) == 5
        # Original file on disk must remain byte-for-byte untouched.
        assert truncated.read_bytes() == truncated_bytes
    finally:
        session.close()


def test_a_missing_end_is_repaired_for_saving_and_every_tool(tmp_path: Path):
    """Only the last lines were missing. It opened, but could neither be saved nor changed."""
    import pypdf

    from foldpdf.pdf_engine import compress_pdf
    from foldpdf.session import DocumentSession

    raw = _make_sample_pdf(tmp_path / "healthy.pdf", num_pages=3).read_bytes()
    (tmp_path / "cut.pdf").write_bytes(raw[:-300])
    session = DocumentSession()
    try:
        assert session.open_path(tmp_path / "cut.pdf")["page_count"] == 3
        work = session.materialize_temp_pdf()
        compress_pdf(work, tmp_path / "small.pdf", level="medium")
        session.export_assembled_pdf(tmp_path / "saved.pdf")
        for name in ("small.pdf", "saved.pdf"):
            assert len(pypdf.PdfReader(str(tmp_path / name), strict=True).pages) == 3
    finally:
        session.close()


def test_a_drawing_of_several_meters_can_be_redacted(tmp_path: Path):
    from foldpdf.editor_ops import apply_redactions

    c = rl_canvas.Canvas(str(tmp_path / "plan.pdf"), pagesize=(7000, 5000))
    c.drawString(100, 100, "PLAN")
    c.save()
    apply_redactions(tmp_path / "plan.pdf", tmp_path / "out.pdf", [{"page_index": 0, "nx": 0, "ny": .9, "nw": .2, "nh": .1}])
    info = inspect_pdf(tmp_path / "out.pdf")
    assert info["page_count"] == 1


def test_non_pdf_and_empty_file_return_friendly_chinese_errors_without_temp_paths(tmp_path: Path):
    from foldpdf.session import DocumentSession

    fake_pdf = tmp_path / "not_a_pdf.pdf"
    fake_pdf.write_text("This is plain text pretending to be a PDF.", encoding="utf-8")
    empty_pdf = tmp_path / "empty.pdf"
    empty_pdf.write_bytes(b"")

    session = DocumentSession()
    try:
        with pytest.raises(PDFEngineError) as fake_exc:
            session.open_path(fake_pdf)
        msg = str(fake_exc.value)
        assert "不是有效的 PDF" in msg
        assert "foldpdf_session_" not in msg
        assert "src_" not in msg
        assert "trailer" not in msg.lower()

        with pytest.raises(PDFEngineError) as empty_exc:
            session.open_path(empty_pdf)
        emsg = str(empty_exc.value)
        assert "為空" in emsg
        assert "foldpdf_session_" not in emsg
        assert "src_" not in emsg
    finally:
        session.close()


def test_large_image_merge_closes_sources_incrementally_and_streams_renders(tmp_path: Path):
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    pic_path = tmp_path / "pic.jpg"
    Image.new("RGB", (600, 400), (0, 184, 165)).save(pic_path, format="JPEG", quality=85)
    inputs: list[Path] = []
    for i in range(30):
        p = tmp_path / f"img_doc_{i:02d}.pdf"
        c = Canvas(str(p), pagesize=(595, 842))
        c.drawString(50, 780, f"Doc {i + 1}")
        c.drawImage(ImageReader(str(pic_path)), 50, 320, width=480, height=320)
        c.showPage()
        c.save()
        inputs.append(p)
    inputs.append(pic_path)

    out_pdf = tmp_path / "merged_many.pdf"
    summary = merge_files(inputs, out_pdf, add_bookmarks=True)
    assert summary["total_pages"] == 31
    info = inspect_pdf(out_pdf)
    assert info["page_count"] == 31
    assert len(info["bookmarks"]) == 31
    first_png = render_page_png(out_pdf, 0, scale=0.75)
    last_png = render_page_png(out_pdf, 30, scale=0.75)
    assert first_png[:8] == b"\x89PNG\r\n\x1a\n"
    assert last_png[:8] == b"\x89PNG\r\n\x1a\n"


def test_read_and_update_pdf_metadata_and_strip_all_pii(tmp_path: Path):
    import pikepdf
    from reportlab.pdfgen.canvas import Canvas
    from foldpdf.pdf_engine import read_pdf_metadata, update_pdf_metadata

    src = tmp_path / "with_meta.pdf"
    c = Canvas(str(src), pagesize=(595, 842))
    c.drawString(48, 760, "Metadata Test Page")
    c.showPage()
    c.save()
    with pikepdf.open(str(src), allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Title"] = "機密合約"
        pdf.docinfo["/Author"] = "王小明"
        pdf.docinfo["/Subject"] = "年度報價"
        pdf.docinfo["/Keywords"] = "保密, 合約"
        pdf.docinfo["/Creator"] = "SecretEditor"
        pdf.docinfo["/Producer"] = "SecretProducer"
        pdf.Root["/Metadata"] = pdf.make_stream(b"<x:xmpmeta><dc:creator>HiddenXMP</dc:creator></x:xmpmeta>")
        pdf.save(str(src))

    info = read_pdf_metadata(src)
    assert info["metadata"]["title"] == "機密合約"
    assert info["metadata"]["author"] == "王小明"
    assert info["has_xmp"] is True

    edited = tmp_path / "edited_meta.pdf"
    res = update_pdf_metadata(src, edited, title="公開簡報", author="行銷部", subject="")
    assert res["metadata"]["title"] == "公開簡報"
    assert res["metadata"]["author"] == "行銷部"
    assert res["metadata"]["subject"] == ""
    assert res["has_xmp"] is False

    cleaned = tmp_path / "stripped_meta.pdf"
    strip_res = update_pdf_metadata(src, cleaned, strip_all=True)
    assert strip_res["has_xmp"] is False
    for k in ("title", "author", "subject", "keywords", "creator", "producer"):
        assert strip_res["metadata"][k] == ""
    with pikepdf.open(str(cleaned)) as pdf:
        assert "/Metadata" not in pdf.Root
        assert len(pdf.docinfo) == 0


def test_orphan_temp_cleanup_only_removes_dead_or_old_foldpdf_dirs(tmp_path: Path):
    import os
    import time
    from foldpdf.temp_cleanup import (
        cleanup_orphan_temp_dirs,
        make_owned_temp_dir,
        mark_temp_dir_owner,
        scan_orphan_temp_dirs,
    )

    dead_prefixed = tmp_path / "foldpdf_session_p99999999_dead1"
    dead_prefixed.mkdir()
    (dead_prefixed / "src_1.pdf").write_bytes(b"1234567890")

    dead_marked = tmp_path / "foldpdf_queue_dead2"
    dead_marked.mkdir()
    (dead_marked / "q.pdf").write_bytes(b"12345")
    mark_temp_dir_owner(dead_marked, pid=99999997)

    live_dir = make_owned_temp_dir("foldpdf_session_", dir=tmp_path)
    (live_dir / "src_live.pdf").write_bytes(b"live")

    active_dir = tmp_path / "foldpdf_batch_p99999998_active1"
    active_dir.mkdir()
    (active_dir / "work.bin").write_bytes(b"active")

    old_unmarked = tmp_path / "foldpdf_exports_old1"
    old_unmarked.mkdir()
    (old_unmarked / "old.pdf").write_bytes(b"abcdef")
    old_ts = time.time() - 7200
    os.utime(old_unmarked, (old_ts, old_ts))

    fresh_unmarked = tmp_path / "foldpdf_tool_fresh1"
    fresh_unmarked.mkdir()
    (fresh_unmarked / "fresh.pdf").write_bytes(b"fresh")

    other_dir = tmp_path / "unrelated_temp_dir"
    other_dir.mkdir()
    (other_dir / "keep.txt").write_text("keep", encoding="utf-8")

    if os.name == "nt":
        import ctypes

        ctypes.set_last_error(5)  # Left behind by something else. It once made every ended program look alive.
    scanned = scan_orphan_temp_dirs(tmp_path, active_paths=[active_dir], min_unmarked_age_seconds=3600)
    scanned_names = {p.name for p in scanned["dirs"]}
    assert scanned_names == {"foldpdf_session_p99999999_dead1", "foldpdf_queue_dead2", "foldpdf_exports_old1"}

    summary = cleanup_orphan_temp_dirs(tmp_path, active_paths=[active_dir], min_unmarked_age_seconds=3600)
    assert summary["removed_dirs"] == 3
    assert summary["freed_bytes"] >= 21
    assert not dead_prefixed.exists()
    assert not dead_marked.exists()
    assert not old_unmarked.exists()
    assert live_dir.exists()
    assert active_dir.exists()
    assert fresh_unmarked.exists()
    assert other_dir.exists()


@pytest.mark.parametrize("operation, options", [("resize", {"target_size": "a4"}), ("to_images", {"format": "jpg", "dpi": 72})])
def test_batch_takes_restricted_and_damaged_files(tmp_path: Path, operation, options):
    """Statements of banks often restrict printing only, and could not be put on another paper size."""
    from foldpdf.batch_ops import process_batch_pipeline_file

    raw = _make_sample_pdf(tmp_path / "healthy.pdf", num_pages=2).read_bytes()
    (tmp_path / "cut.pdf").write_bytes(raw[:-300])
    with pikepdf.open(tmp_path / "healthy.pdf") as pdf:
        pdf.save(tmp_path / "restricted.pdf", encryption=pikepdf.Encryption(
            user="", owner="owner", allow=pikepdf.Permissions(print_highres=False, extract=False)))
    (tmp_path / "scratch").mkdir()
    (tmp_path / "out").mkdir()
    for name in ("restricted", "cut"):
        before = (tmp_path / f"{name}.pdf").read_bytes()
        result = process_batch_pipeline_file(
            tmp_path / f"{name}.pdf", tmp_path / "out", steps=[(operation, options)], suffix="_x",
            display_stem=name, scratch_dir=tmp_path / "scratch")
        made = Path(result["output_path"])  # Pictures come in a folder
        assert all(file.stat().st_size > 0 for file in ([made] if made.is_file() else [*made.iterdir()] or [made]))
        assert made.is_file() or len(list(made.iterdir())) == 2
        assert (tmp_path / f"{name}.pdf").read_bytes() == before
    assert not list((tmp_path / "scratch").iterdir())
