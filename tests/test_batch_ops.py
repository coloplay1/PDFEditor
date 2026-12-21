"""Unit and HTTP API tests for FoldPDF Multi-File & Folder Batch Processing Center."""

from __future__ import annotations

import base64
import io
import json
import time
import urllib.request
import zipfile
from pathlib import Path

import pikepdf
import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from foldpdf.batch_ops import BatchManager, collect_pdfs_from_folder
from foldpdf.editor_ops import extract_page_text_blocks
from foldpdf.pdf_engine import PDFEngineError, protect_pdf
from foldpdf.server import FoldPDFServer


def _make_pdf(path: Path, text: str, *, pages: int = 1, pagesize=(595, 842)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    c = Canvas(str(path), pagesize=pagesize)
    for i in range(pages):
        c.drawString(72, pagesize[1] - 72, f"{text} - Page {i + 1}")
        c.showPage()
    c.save()
    return path


def _wait_job(manager: BatchManager, job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = manager.get_job(job_id)
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise TimeoutError(f"Batch job {job_id} did not finish in {timeout}s")


def test_collect_pdfs_from_folder_natural_sort_and_recursive(tmp_path: Path):
    src = tmp_path / "docs"
    _make_pdf(src / "report_10.pdf", "Ten")
    _make_pdf(src / "report_2.pdf", "Two")
    _make_pdf(src / "sub" / "report_1.pdf", "One")
    (src / "notes.txt").write_text("ignore", encoding="utf-8")

    top_only = collect_pdfs_from_folder(src, recursive=False)
    assert [p.name for p in top_only] == ["report_2.pdf", "report_10.pdf"]

    all_pdfs = collect_pdfs_from_folder(src, recursive=True)
    assert [p.name for p in all_pdfs] == ["report_2.pdf", "report_10.pdf", "report_1.pdf"]


def test_batch_manager_all_six_operations_and_error_isolation(tmp_path: Path):
    src_dir = tmp_path / "input"
    work_dir = tmp_path / "work"
    export_dir = tmp_path / "export"
    p1 = _make_pdf(src_dir / "alpha.pdf", "Alpha Contract", pages=2, pagesize=(400, 520))
    p2 = _make_pdf(src_dir / "beta.pdf", "Beta Invoice", pages=1, pagesize=(720, 460))
    p1_orig_bytes = p1.read_bytes()

    # Also add a password-locked PDF to verify per-file error isolation.
    locked_raw = _make_pdf(tmp_path / "raw_locked.pdf", "Secret")
    locked = src_dir / "gamma_locked.pdf"
    protect_pdf(locked_raw, locked, user_password="secret")

    downloads: dict[str, Path] = {}

    def reg_dl(file_path: Path, filename: str, mime: str) -> str:
        downloads[filename] = file_path
        return f"/api/download/{filename}"

    mgr = BatchManager(work_dir, export_dir, reg_dl)
    try:
        res = mgr.add_paths(folder=src_dir, recursive=False)
        assert res["added"] == 3
        assert len(res["queue"]) == 3
        # Re-adding same folder skips duplicates cleanly.
        res2 = mgr.add_paths(folder=src_dir, recursive=False)
        assert res2["added"] == 0 and res2["skipped_duplicates"] == 3

        # 1. Batch Watermark -> output directly to local folder; locked file errors cleanly, 2 succeed.
        wm_out = tmp_path / "out_wm"
        job = mgr.start_job(
            operation="watermark",
            options={"wm_type": "text", "text": "機密樣本", "opacity": 0.3, "pos_x": 0.5, "pos_y": 0.5},
            output_dir=str(wm_out),
            suffix="_浮水印",
        )
        done = _wait_job(mgr, job["job_id"])
        assert done["status"] == "completed"
        assert done["succeeded"] == 2 and done["failed"] == 1
        assert (wm_out / "alpha_浮水印.pdf").is_file()
        assert (wm_out / "beta_浮水印.pdf").is_file()
        import pypdf
        assert "機密樣本" in (pypdf.PdfReader(str(wm_out / "alpha_浮水印.pdf")).pages[0].extract_text() or "")
        # Original file is completely untouched.
        assert p1.read_bytes() == p1_orig_bytes

        # Remove locked file for remaining clean-batch checks.
        locked_id = next(it["id"] for it in mgr.get_queue() if it["name"] == "gamma_locked.pdf")
        mgr.remove_item(locked_id)
        assert len(mgr.get_queue()) == 2

        # 2. Batch Header/Footer -> ZIP download mode (no output_dir).
        job = mgr.start_job(
            operation="header_footer",
            options={"footer_center": "第 {n} 頁 / 共 {total} 頁"},
        )
        done = _wait_job(mgr, job["job_id"])
        assert done["status"] == "completed" and done["succeeded"] == 2
        assert done["download_url"] and done["zip_filename"].endswith(".zip")
        zip_path, _ = mgr.get_job_zip(job["job_id"])
        with zipfile.ZipFile(zip_path) as zf:
            names = sorted(zf.namelist())
            assert names == ["alpha_頁碼.pdf", "beta_頁碼.pdf"]

        # 3. Batch Compress
        cmp_out = tmp_path / "out_cmp"
        job = mgr.start_job(operation="compress", options={"level": "lossless"}, output_dir=str(cmp_out))
        done = _wait_job(mgr, job["job_id"])
        assert done["status"] == "completed" and done["succeeded"] == 2
        assert (cmp_out / "alpha_壓縮.pdf").is_file()

        # 4. Batch Protect (AES-256)
        sec_out = tmp_path / "out_sec"
        with pytest.raises(PDFEngineError):
            mgr.start_job(operation="protect", options={"user_password": ""})
        job = mgr.start_job(
            operation="protect",
            options={"user_password": "pw123", "allow_print": True, "allow_copy": False},
            output_dir=str(sec_out),
        )
        done = _wait_job(mgr, job["job_id"])
        assert done["status"] == "completed" and done["succeeded"] == 2
        with pytest.raises(pikepdf.PasswordError):
            pikepdf.open(str(sec_out / "alpha_加密.pdf"))
        with pikepdf.open(str(sec_out / "alpha_加密.pdf"), password="pw123") as dec:
            assert len(dec.pages) == 2

        # 5. Batch Uniform Page Size (A4)
        rs_out = tmp_path / "out_a4"
        job = mgr.start_job(
            operation="resize",
            options={"target_size": "a4", "orientation": "portrait", "margin_mm": 0},
            output_dir=str(rs_out),
            suffix="_A4",
        )
        done = _wait_job(mgr, job["job_id"])
        assert done["status"] == "completed" and done["succeeded"] == 2
        with pikepdf.open(str(rs_out / "beta_A4.pdf")) as pdf:
            box = pdf.pages[0].mediabox
            assert float(box[2]) == pytest.approx(595.28, abs=1.5)
            assert float(box[3]) == pytest.approx(841.89, abs=1.5)

        # 6. Batch Export to Images (ZIP mode, each PDF in its own subfolder)
        job = mgr.start_job(operation="to_images", options={"format": "png", "dpi": 100})
        done = _wait_job(mgr, job["job_id"])
        assert done["status"] == "completed" and done["succeeded"] == 2
        zip_path, _ = mgr.get_job_zip(job["job_id"])
        with zipfile.ZipFile(zip_path) as zf:
            names = sorted(zf.namelist())
            assert len(names) == 3  # 2 pages from alpha + 1 page from beta
            assert any(n.startswith("alpha_圖片/") and n.endswith(".png") for n in names)
            assert any(n.startswith("beta_圖片/") and n.endswith(".png") for n in names)
    finally:
        mgr.cleanup()


@pytest.mark.parametrize("mode", ["image", "both"])
def test_batch_http_api_upload_watermark_image_and_download(tmp_path: Path, mode):
    p1 = _make_pdf(tmp_path / "doc1.pdf", "Doc One")
    wm_png = tmp_path / "logo.png"
    Image.new("RGBA", (80, 80), (0, 184, 165, 255)).save(wm_png)

    server = FoldPDFServer()
    base = server.start()
    token = server.app_state.token
    headers = {"X-FoldPDF-Token": token, "Content-Type": "application/json"}

    def post(path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{base}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get(path: str) -> dict:
        req = urllib.request.Request(f"{base}{path}", headers={"X-FoldPDF-Token": token})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        up = post(
            "/api/batch/queue/upload",
            {"files": [{"name": "doc1.pdf", "base64": base64.b64encode(p1.read_bytes()).decode("ascii")}]},
        )
        assert up["added"] == 1
        assert len(get("/api/batch/queue")["queue"]) == 1

        started = post(
            "/api/batch/start",
            {
                "operation": "watermark",
                "options": {
                    "wm_type": mode,
                    "text": "FoldPDF",
                    "image_pos_x": 0.2,
                    "image_pos_y": 0.2,
                    "image_base64": base64.b64encode(wm_png.read_bytes()).decode("ascii"),
                    "opacity": 0.4,
                    "image_scale": 0.3,
                },
            },
        )
        job_id = started["job"]["job_id"]
        deadline = time.time() + 15
        job = started["job"]
        while job["status"] == "running" and time.time() < deadline:
            time.sleep(0.05)
            job = get(f"/api/batch/jobs/{job_id}")["job"]

        assert job["status"] == "completed"
        assert job["succeeded"] == 1
        assert job["download_url"].startswith("/api/download/")
        with urllib.request.urlopen(f"{base}{job['download_url']}", timeout=10) as dl:
            raw_zip = dl.read()
        assert raw_zip[:2] == b"PK"
        from pypdf import PdfReader
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive:
            page = PdfReader(io.BytesIO(archive.read(archive.namelist()[0]))).pages[0]
            assert len(page.images) == 1
            assert ("FoldPDF" in page.extract_text()) == (mode == "both")

        cleared = post("/api/batch/queue/clear", {})
        assert cleared["queue"] == []
    finally:
        server.stop()


def test_batch_preview_access_dimensions_and_results(tmp_path):
    from urllib.error import HTTPError
    server = FoldPDFServer()
    app = server.app_state
    base = server.start()
    try:
        raw = _make_pdf(tmp_path / "wide.pdf", "Sample", pages=2, pagesize=(720, 450))
        locked = tmp_path / "locked.pdf"
        protect_pdf(raw, locked, user_password="example")
        manager = app.batch_manager
        items = manager.add_paths([raw, locked])["queue"]
        src = next(i["id"] for i in items if not i["encrypted"])
        private = next(i["id"] for i in items if i["encrypted"])

        def preview(uid, params="", token=app.token):
            req = urllib.request.Request(base + "api/batch/preview?id=" + uid + params,
                                         headers={"X-FoldPDF-Token": token})
            with urllib.request.urlopen(req, timeout=10) as response:
                size = [float(response.headers[h]) for h in ("X-Page-Width", "X-Page-Height")]
                assert response.headers["Cache-Control"] == "no-store"
                return size, Image.open(io.BytesIO(response.read()))

        size, small = preview(src, "&thumb=1")
        assert size == [720, 450] and max(small.size) <= 113
        _, original = preview(src, "&page=2")
        assert max(original.size) <= 2201
        assert not app.session.pages
        for uid, params, token, status in [(src, "", "bad", 401), (private, "", app.token, 401),
                                           (src, "&page=3", app.token, 400),
                                           ("not-in-queue", "", app.token, 400),
                                           (src, "&job=unknown", app.token, 400)]:
            with pytest.raises(HTTPError) as failure:
                preview(uid, params, token)
            assert failure.value.code == status
        manager.remove_item(private)
        for paper, out, expected in [("16x9", "", (960, 540)), ("b5", str(tmp_path / "out"), (708.66, 498.90))]:
            job = manager.start_job(operation="resize", options={"target_size": paper}, output_dir=out)
            assert _wait_job(manager, job["job_id"])["succeeded"] == 1
            dims, _ = preview(src, "&job=" + job["job_id"])
            assert dims == pytest.approx(expected, abs=0.05)
        manager.clear_queue()
        with pytest.raises(HTTPError):
            preview(src)
    finally:
        server.stop()


def test_image_watermark_uses_short_edge_consistently_for_portrait_and_landscape(tmp_path: Path):
    import pypdfium2 as pdfium
    from foldpdf.pdf_engine import apply_watermark

    portrait_src = _make_pdf(tmp_path / "portrait_a4.pdf", "Portrait", pagesize=(595.28, 841.89))
    landscape_src = _make_pdf(tmp_path / "landscape_a4.pdf", "Landscape", pagesize=(841.89, 595.28))
    logo = tmp_path / "brand_mark.png"
    Image.new("RGBA", (160, 80), (0, 184, 165, 255)).save(logo)

    portrait_out = tmp_path / "portrait_wm.pdf"
    landscape_out = tmp_path / "landscape_wm.pdf"
    apply_watermark(portrait_src, portrait_out, text="", image_path=logo, image_scale=0.35, opacity=1.0, angle=0, pos_x=0.5, pos_y=0.5)
    apply_watermark(landscape_src, landscape_out, text="", image_path=logo, image_scale=0.35, opacity=1.0, angle=0, pos_x=0.5, pos_y=0.5)

    def teal_bbox_width(pdf_path: Path) -> int:
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            img = doc[0].render(scale=1.0).to_pil().convert("RGB")
        finally:
            doc.close()
        w, h = img.size
        px = img.load()
        xs = [x for y in range(h) for x in range(w) if px[x, y][0] < 40 and px[x, y][1] > 140 and px[x, y][2] > 120]
        assert xs, f"Expected teal watermark pixels in {pdf_path.name}"
        return max(xs) - min(xs) + 1

    pw = teal_bbox_width(portrait_out)
    lw = teal_bbox_width(landscape_out)
    expected = 595.28 * 0.35
    assert pw == pytest.approx(expected, abs=4)
    assert lw == pytest.approx(expected, abs=4)
    assert abs(pw - lw) <= 3


def test_batch_multi_step_pipeline_and_conflict_validation(tmp_path: Path):
    from urllib.error import HTTPError
    import pypdf

    p_wide = _make_pdf(tmp_path / "slides.pdf", "Wide Slide", pages=2, pagesize=(720, 450))
    p_small = _make_pdf(tmp_path / "memo.pdf", "Small Memo", pages=1, pagesize=(400, 520))

    server = FoldPDFServer()
    base = server.start()
    token = server.app_state.token
    headers = {"X-FoldPDF-Token": token, "Content-Type": "application/json"}

    def post(path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{base}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get(path: str) -> dict:
        req = urllib.request.Request(f"{base}{path}", headers={"X-FoldPDF-Token": token})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        items = server.app_state.batch_manager.add_paths([p_wide, p_small])["queue"]
        wide_id = next(it["id"] for it in items if it["name"] == "slides.pdf")

        # Conflicting steps (protect + to_images) must be rejected with HTTP 400.
        with pytest.raises(HTTPError) as conflict_err:
            post(
                "/api/batch/start",
                {
                    "operation": "pipeline",
                    "steps": [
                        {"operation": "protect", "options": {"user_password": "secret"}},
                        {"operation": "to_images", "options": {"format": "png", "dpi": 100}},
                    ],
                },
            )
        assert conflict_err.value.code == 400

        # Submit 4 steps intentionally out of order; engine must normalize to canonical order.
        out_dir = tmp_path / "pipeline_out"
        started = post(
            "/api/batch/start",
            {
                "operation": "pipeline",
                "steps": [
                    {"operation": "compress", "options": {"level": "lossless"}},
                    {"operation": "header_footer", "options": {"footer_center": "PAGE-{n}/{total}"}},
                    {"operation": "watermark", "options": {"wm_type": "text", "text": "PIPELINE-MARK"}},
                    {"operation": "resize", "options": {"target_size": "a4", "orientation": "portrait", "margin_mm": 0}},
                ],
                "output_dir": str(out_dir),
                "suffix": "_批次處理",
            },
        )
        job = started["job"]
        assert job["operation"] == "pipeline"
        assert job["operations"] == ["resize", "watermark", "header_footer", "compress"]
        assert job["has_pdf_result"] is True

        deadline = time.time() + 20
        while job["status"] == "running" and time.time() < deadline:
            time.sleep(0.05)
            job = get(f"/api/batch/jobs/{job['job_id']}")["job"]

        assert job["status"] == "completed"
        assert job["succeeded"] == 2 and job["failed"] == 0

        out_pdf = out_dir / "slides_批次處理.pdf"
        assert out_pdf.is_file()
        with pikepdf.open(str(out_pdf)) as pdf:
            box = pdf.pages[0].mediabox
            assert float(box[2]) == pytest.approx(595.28, abs=1.5)
            assert float(box[3]) == pytest.approx(841.89, abs=1.5)
        extracted = pypdf.PdfReader(str(out_pdf)).pages[0].extract_text() or ""
        assert "PIPELINE-MARK" in extracted
        assert "PAGE-1/2" in extracted

        # Result preview must work for completed pipeline PDF jobs.
        prev_req = urllib.request.Request(
            f"{base}api/batch/preview?id={wide_id}&page=1&job={job['job_id']}",
            headers={"X-FoldPDF-Token": token},
        )
        with urllib.request.urlopen(prev_req, timeout=10) as resp:
            assert float(resp.headers["X-Page-Width"]) == pytest.approx(595.28, abs=1.5)
            assert float(resp.headers["X-Page-Height"]) == pytest.approx(841.89, abs=1.5)

        # Pipeline ending in to_images produces PNG folders and marks has_pdf_result=False.
        img_started = post(
            "/api/batch/start",
            {
                "operation": "pipeline",
                "steps": [
                    {"operation": "resize", "options": {"target_size": "a4", "orientation": "portrait"}},
                    {"operation": "to_images", "options": {"format": "png", "dpi": 100}},
                ],
            },
        )
        img_job = img_started["job"]
        assert img_job["has_pdf_result"] is False
        deadline = time.time() + 20
        while img_job["status"] == "running" and time.time() < deadline:
            time.sleep(0.05)
            img_job = get(f"/api/batch/jobs/{img_job['job_id']}")["job"]
        assert img_job["status"] == "completed" and img_job["succeeded"] == 2
        with pytest.raises(HTTPError) as no_pdf_prev:
            urllib.request.urlopen(
                urllib.request.Request(
                    f"{base}api/batch/preview?id={wide_id}&page=1&job={img_job['job_id']}",
                    headers={"X-FoldPDF-Token": token},
                ),
                timeout=10,
            )
        assert no_pdf_prev.value.code == 400
    finally:
        server.stop()


def test_batch_unlock_single_and_pipeline_with_result_preview_and_presets(tmp_path: Path):
    import pypdf
    from foldpdf.workspace import Workspace

    src_plain = tmp_path / "plain.pdf"
    src_enc_raw = tmp_path / "enc_raw.pdf"
    src_enc = tmp_path / "locked.pdf"
    _make_pdf(src_plain, "Plain Batch Doc")
    _make_pdf(src_enc_raw, "Secret Batch Doc")
    protect_pdf(src_enc_raw, src_enc, user_password="open123")

    out_dir = tmp_path / "unlocked_out"
    mgr = BatchManager(tmp_path / "batch_work", tmp_path / "batch_export", lambda p, n, m: f"/api/download/{n}")
    mgr.add_paths([src_plain, src_enc])
    queue = mgr.get_queue()
    enc_item = next(it for it in queue if it["name"] == "locked.pdf")
    assert enc_item["encrypted"] is True

    # 1. Single-step unlock decrypts locked.pdf and passes plain.pdf through cleanly
    job = mgr.start_job(operation="unlock", options={"password": "open123"}, output_dir=str(out_dir), suffix="_解密")
    job = _wait_job(mgr, job["job_id"])
    assert job["status"] == "completed"
    assert job["succeeded"] == 2 and job["failed"] == 0

    unlocked_pdf = out_dir / "locked_解密.pdf"
    assert unlocked_pdf.is_file()
    with pikepdf.open(str(unlocked_pdf)) as pdf:
        assert not pdf.is_encrypted
        assert len(pdf.pages) == 1

    # Result preview must succeed for the newly-unlocked PDF even though source was encrypted
    png_bytes, w, h = mgr.preview(enc_item["id"], 1, job_id=job["job_id"])
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    assert w > 100 and h > 100

    # 2. Pipeline unlock -> watermark decrypts and stamps locked.pdf in one pass
    pipe_dir = tmp_path / "pipe_out"
    pipe_job = mgr.start_job(
        operation="pipeline",
        steps=[
            {"operation": "unlock", "options": {"password": "open123"}},
            {"operation": "watermark", "options": {"wm_type": "text", "text": "UNLOCKED-WM", "opacity": 0.3, "angle": 0}},
        ],
        output_dir=str(pipe_dir),
        suffix="_解密浮水印",
    )
    pipe_job = _wait_job(mgr, pipe_job["job_id"])
    assert pipe_job["status"] == "completed" and pipe_job["succeeded"] == 2
    pipe_pdf = pipe_dir / "locked_解密浮水印.pdf"
    assert pipe_pdf.is_file()
    extracted = pypdf.PdfReader(str(pipe_pdf)).pages[0].extract_text() or ""
    assert "UNLOCKED-WM" in extracted

    # 3. Saved batch presets strictly strip password fields from disk persistence
    ws = Workspace(tmp_path / "ws")
    saved = ws.batch_presets(
        {
            "action": "save",
            "name": "報價單標準流程",
            "suffix": "_報價",
            "steps": [
                {"operation": "unlock", "options": {"password": "TOP-SECRET-UNLOCK"}},
                {"operation": "watermark", "options": {"wm_type": "text", "text": "僅供參考", "opacity": 0.25}},
                {"operation": "protect", "options": {"user_password": "TOP-SECRET-USER", "owner_password": "TOP-SECRET-OWNER", "allow_print": False}},
            ],
        }
    )
    assert len(saved) == 1
    raw_disk = (tmp_path / "ws" / "batch_presets.json").read_text(encoding="utf-8")
    assert "TOP-SECRET" not in raw_disk
    loaded = json.loads(raw_disk)
    assert loaded[0]["steps"][0]["options"] == {}
    assert loaded[0]["steps"][2]["options"] == {"allow_print": False}

    after_del = ws.batch_presets({"action": "delete", "id": saved[0]["id"]})
    assert after_del == []
