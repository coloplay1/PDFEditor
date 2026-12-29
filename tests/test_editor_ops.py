"""Tests for FoldPDF Phase 2 & 3 features: annotations, light text edit, forms, true redaction & offline OCR."""

from __future__ import annotations

import base64
import io
import json
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas

from foldpdf.editor_ops import (
    reader_text,
    apply_annotations,
    apply_redactions,
    extract_page_text_blocks,
    fill_form_fields,
    inspect_form_fields,
    is_ocr_available,
    ocr_pdf_to_searchable,
    search_pdf_text,
)
from foldpdf.pdf_engine import inspect_pdf, render_page_png
from foldpdf.server import FoldPDFAppState, FoldPDFServer


def _make_text_pdf(path: Path, lines_by_page: list[list[str]]) -> Path:
    c = rl_canvas.Canvas(str(path), pagesize=A4)
    for lines in lines_by_page:
        c.setFont("Helvetica-Bold", 18)
        y = 750
        for line in lines:
            c.drawString(72, y, line)
            y -= 42
        c.showPage()
    c.save()
    return path


def _make_acroform_pdf(path: Path) -> Path:
    c = rl_canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 13)
    c.drawString(60, 760, "Applicant Name:")
    c.acroForm.textfield(
        name="applicant_name",
        tooltip="申請人姓名",
        x=180,
        y=752,
        width=220,
        height=24,
        borderWidth=1,
    )
    c.drawString(60, 710, "Approved:")
    c.acroForm.checkbox(
        name="is_approved",
        tooltip="核准勾選",
        x=180,
        y=706,
        size=18,
        checked=False,
    )
    c.showPage()
    c.save()
    return path


def _make_scanned_image_pdf(path: Path) -> Path:
    # Create high-contrast bitmap image with crisp text (zero embedded PDF text layer!)
    img = Image.new("RGB", (900, 320), "white")
    draw = ImageDraw.Draw(img)
    # Render large crisp block letters using scaled PIL image so OCR reads cleanly without system fonts
    small = Image.new("RGB", (300, 100), "white")
    sdraw = ImageDraw.Draw(small)
    sdraw.text((24, 34), "FoldPDF OCR 2026", fill="black")
    big = small.resize((900, 300), Image.Resampling.NEAREST)
    img.paste(big, (0, 10))
    img_path = path.with_suffix(".png")
    img.save(img_path, format="PNG")

    c = rl_canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(str(img_path), 40, 420, width=515, height=183)
    c.showPage()
    c.save()
    return path


def _make_stamp_data_url() -> str:
    im = Image.new("RGBA", (180, 80), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([4, 4, 175, 75], outline=(200, 30, 30, 255), width=5)
    d.line([20, 40, 160, 40], fill=(200, 30, 30, 255), width=4)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def test_annotations_stamps_signatures_and_light_text_edit(tmp_path: Path):
    src = _make_text_pdf(tmp_path / "base.pdf", [["Original 2025 Amount", "Second Line Content"]])
    blocks_info = extract_page_text_blocks(src, 0)
    assert blocks_info["blocks"]
    target_block = next((b for b in blocks_info["blocks"] if "2025" in b["text"]), blocks_info["blocks"][0])

    stamp_b64 = _make_stamp_data_url()
    out = tmp_path / "annotated.pdf"
    res = apply_annotations(
        src,
        out,
        [
            {"type": "highlight", "page_index": 0, "nx": 0.1, "ny": 0.12, "nw": 0.4, "nh": 0.04, "color": "#FDE047"},
            {"type": "underline", "page_index": 0, "nx": 0.1, "ny": 0.18, "nw": 0.35, "nh": 0.01, "color": "#E11D48"},
            {"type": "rect", "page_index": 0, "nx": 0.1, "ny": 0.25, "nw": 0.3, "nh": 0.08, "color": "#00695F"},
            {
                "type": "ink",
                "page_index": 0,
                "points": [[0.15, 0.4], [0.25, 0.42], [0.35, 0.39]],
                "color": "#2563EB",
                "stroke_width": 2.5,
            },
            {
                "type": "textbox",
                "page_index": 0,
                "nx": 0.12,
                "ny": 0.48,
                "nw": 0.42,
                "nh": 0.08,
                "text": "繁體中文批註文字方塊",
                "font_size": 14,
                "color": "#00695F",
                "bg_color": "#FFFFFF",
                "border_color": "#00B8A5",
            },
            {
                "type": "note",
                "page_index": 0,
                "nx": 0.6,
                "ny": 0.48,
                "nw": 0.26,
                "nh": 0.1,
                "text": "請財務部確認金額",
                "color": "#FEF08A",
            },
            {
                "type": "stamp",
                "page_index": 0,
                "nx": 0.62,
                "ny": 0.15,
                "nw": 0.24,
                "nh": 0.08,
                "image_base64": stamp_b64,
                "opacity": 0.9,
            },
            {
                "type": "text_edit",
                "page_index": 0,
                "nx": target_block["nx"],
                "ny": target_block["ny"],
                "nw": target_block["nw"],
                "nh": target_block["nh"],
                "text": "修正後 2026 金額",
                "font_size": target_block["font_size"],
                "color": "#111827",
                "bg_color": "#FFFFFF",
            },
        ],
    )
    assert res["annotation_count"] == 8
    assert res["pages_modified"] == 1
    assert inspect_pdf(out)["page_count"] == 1
    before_png = render_page_png(src, 0, scale=1.0)
    after_png = render_page_png(out, 0, scale=1.0)
    assert after_png.startswith(b"\x89PNG")
    assert after_png != before_png


def test_true_permanent_redaction_erases_underlying_text(tmp_path: Path):
    src = _make_text_pdf(
        tmp_path / "sensitive.pdf",
        [
            ["Employee Confidential Record", "ID: SECRET_A123456789"],
            ["Public Appendix Page Two"],
        ],
    )
    matches = search_pdf_text(src, "SECRET_A123456789")
    assert len(matches) == 1
    assert matches[0]["page_index"] == 0

    out = tmp_path / "redacted.pdf"
    res = apply_redactions(
        src,
        out,
        [
            {
                "page_index": matches[0]["page_index"],
                "nx": matches[0]["nx"],
                "ny": matches[0]["ny"],
                "nw": matches[0]["nw"],
                "nh": matches[0]["nh"],
                "color": "#000000",
                "label": "已塗黑",
            }
        ],
        dpi=200,
    )
    assert res["redacted_pages"] == [1]
    assert res["redaction_count"] == 1
    assert inspect_pdf(out)["page_count"] == 2

    # Underlying text MUST be 100% gone (unsearchable & not in PDF bytes)
    assert search_pdf_text(out, "SECRET_A123456789") == []
    assert search_pdf_text(out, "A123456789") == []
    assert b"A123456789" not in out.read_bytes()

    # Unaffected page 2 must still remain intact & searchable!
    p2_matches = search_pdf_text(out, "Public Appendix")
    assert len(p2_matches) == 1 and p2_matches[0]["page_index"] == 1


def test_acroform_inspect_fill_and_flatten(tmp_path: Path):
    src = _make_acroform_pdf(tmp_path / "form.pdf")
    fields = inspect_form_fields(src)
    names = {f["name"]: f for f in fields}
    assert "applicant_name" in names and names["applicant_name"]["field_type"] == "text"
    assert "is_approved" in names and names["is_approved"]["field_type"] == "checkbox"

    # 1. Fill editable form (with Traditional Chinese text)
    filled_edit = tmp_path / "form_filled.pdf"
    res1 = fill_form_fields(
        src,
        filled_edit,
        {"applicant_name": "王小明", "is_approved": True},
        flatten=False,
    )
    assert res1["filled_count"] == 2
    assert res1["flattened"] is False
    assert render_page_png(filled_edit, 0, scale=1.0).startswith(b"\x89PNG")

    # 2. Fill and flatten form (locks content, strips interactive widget fields)
    filled_flat = tmp_path / "form_flat.pdf"
    res2 = fill_form_fields(
        src,
        filled_flat,
        {"applicant_name": "王小明", "is_approved": True},
        flatten=True,
    )
    assert res2["flattened"] is True
    assert inspect_form_fields(filled_flat) == []
    assert render_page_png(filled_flat, 0, scale=1.0).startswith(b"\x89PNG")


def test_offline_rapidocr_creates_searchable_pdf(tmp_path: Path):
    assert is_ocr_available() is True
    scanned = _make_scanned_image_pdf(tmp_path / "scanned.pdf")
    # Confirm scanned PDF initially has ZERO text layer
    assert extract_page_text_blocks(scanned, 0)["blocks"] == []

    out_ocr = tmp_path / "scanned_ocr.pdf"
    res = ocr_pdf_to_searchable(scanned, out_ocr, dpi=180, skip_existing_text=False)
    assert res["ocr_pages"] == 1
    assert res["total_lines"] >= 1
    assert "2026" in res["full_text"] or "FoldPDF" in res["full_text"]

    # Confirm the resulting PDF now has a real searchable/selectable text layer!
    found = search_pdf_text(out_ocr, "2026")
    assert len(found) >= 1
    assert render_page_png(out_ocr, 0, scale=1.0).startswith(b"\x89PNG")


def test_offline_rapidocr_to_word(tmp_path):
    from docx import Document
    from foldpdf.word_export import export_docx, ExportProgress

    scanned = _make_scanned_image_pdf(tmp_path / "scanned.pdf")
    progress = ExportProgress()
    progress.start("ocr", 1)
    target = tmp_path / "scan.docx"
    result = export_docx(scanned, target, [0], mode="editable", ocr=True, annotations=[], progress=progress)
    assert result["ocr_pages"] == [1] and not result["image_pages"]
    assert "2026" in "".join(p.text for p in Document(target).paragraphs)


def _api_req(url: str, token: str, payload: dict | None = None):
    headers = {"X-FoldPDF-Token": token}
    data = None
    method = "GET"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status, json.loads(resp.read())


def test_phase2_and_phase3_http_api_end_to_end(tmp_path: Path):
    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")
    tok = state.token

    pdf_path = _make_text_pdf(tmp_path / "api_edit.pdf", [["Invoice #2026-01", "Phone: 0912-345-678"]])
    form_path = _make_acroform_pdf(tmp_path / "api_form.pdf")

    try:
        # /api/info reports OCR availability
        st, info = _api_req(f"{base}/api/info", tok)
        assert st == 200 and info["ocr_available"] is True

        # Open document
        st, open_res = _api_req(f"{base}/api/doc/open", tok, {"path": str(pdf_path), "new_tab": True})
        assert st == 200
        uid0 = open_res["document"]["pages"][0]["uid"]

        # Fetch text blocks for Light Text Edit
        st, tb_res = _api_req(f"{base}/api/doc/page/{uid0}/text_blocks", tok)
        assert st == 200 and len(tb_res["blocks"]) >= 2

        # Burn annotation via /api/tools/annotate
        st, ann_res = _api_req(
            f"{base}/api/tools/annotate",
            tok,
            {
                "annotations": [
                    {"type": "highlight", "page_index": 0, "nx": 0.1, "ny": 0.1, "nw": 0.3, "nh": 0.04, "color": "#FDE047"}
                ],
                "preview_only": True,
            },
        )
        assert st == 200 and ann_res["summary"]["annotation_count"] == 1
        assert ann_res["document"]["can_undo"] is True

        # Keyword search & true permanent redaction via HTTP API
        st, rs_res = _api_req(f"{base}/api/tools/redact_search", tok, {"query": "0912-345-678"})
        assert st == 200 and rs_res["count"] == 1
        m = rs_res["matches"][0]
        st, red_res = _api_req(
            f"{base}/api/tools/redact",
            tok,
            {"redactions": [{"page_index": m["page_index"], "nx": m["nx"], "ny": m["ny"], "nw": m["nw"], "nh": m["nh"]}]},
        )
        assert st == 200 and red_res["summary"]["redaction_count"] == 1

        # Confirm redacted phone number is gone via /api/tools/redact_search
        st, rs_after = _api_req(f"{base}/api/tools/redact_search", tok, {"query": "0912-345-678"})
        assert st == 200 and rs_after["count"] == 0

        # Open AcroForm PDF in new tab, inspect and fill via HTTP API
        st, _ = _api_req(f"{base}/api/doc/open", tok, {"path": str(form_path), "new_tab": True})
        assert st == 200
        st, forms_res = _api_req(f"{base}/api/doc/forms", tok)
        assert st == 200 and forms_res["count"] == 2
        st, fill_res = _api_req(
            f"{base}/api/tools/fill_forms",
            tok,
            {"values": {"applicant_name": "林小華", "is_approved": True}, "flatten": True, "preview_only": True},
        )
        assert st == 200 and fill_res["summary"]["filled_count"] == 2
    finally:
        server.stop()


def test_font_catalog_word_style_batch_font_change(tmp_path: Path):
    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")
    tok = state.token

    pdf_path = _make_text_pdf(tmp_path / "word_fonts.pdf", [["Paragraph One Title", "Paragraph Two Body"]])
    try:
        st, fonts_res = _api_req(f"{base}/api/fonts?refresh=1", tok)
        assert st == 200
        fonts = fonts_res["fonts"]
        assert len(fonts) >= 1
        chosen = fonts[0]

        # Verify /api/fonts/file/<id> serves valid TrueType/TTC bytes if web_font_url exists
        if chosen.get("web_font_url"):
            req = urllib.request.Request(f"{base}{chosen['web_font_url']}", headers={"X-FoldPDF-Token": tok})
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw_font = resp.read()
                assert resp.status == 200 and len(raw_font) > 1000

        # Open PDF, detect all paragraphs, and batch-apply chosen font + bold + italic + underline + align
        st, open_res = _api_req(f"{base}/api/doc/open", tok, {"path": str(pdf_path), "new_tab": True})
        assert st == 200
        uid0 = open_res["document"]["pages"][0]["uid"]
        st, tb_res = _api_req(f"{base}/api/doc/page/{uid0}/text_blocks", tok)
        blocks = tb_res["blocks"]
        assert len(blocks) >= 2

        batch_edits = [
            {
                "type": "text_edit",
                "page_index": 0,
                "nx": b["nx"],
                "ny": b["ny"],
                "nw": b["nw"],
                "nh": b["nh"],
                "text": b["text"],
                "font_size": b["font_size"],
                "font_id": chosen["id"],
                "bold": True,
                "italic": True,
                "underline": True,
                "align": "center",
                "color": "#00695F",
                "bg_color": "#FFFFFF",
            }
            for b in blocks
        ]
        st, ann_res = _api_req(
            f"{base}/api/tools/annotate",
            tok,
            {"annotations": batch_edits, "preview_only": True},
        )
        assert st == 200 and ann_res["summary"]["annotation_count"] == len(blocks)

        # Watermark & Header/Footer also accept font_id cleanly
        st, wm_res = _api_req(
            f"{base}/api/tools/watermark",
            tok,
            {"text": "字型浮水印", "font_id": chosen["id"], "preview_only": True},
        )
        assert st == 200 and wm_res["document"]["can_undo"] is True

        st, hf_res = _api_req(
            f"{base}/api/tools/header_footer",
            tok,
            {"footer_center": "第 {n} 頁", "font_id": chosen["id"], "preview_only": True},
        )
        assert st == 200 and hf_res["document"]["can_undo"] is True
    finally:
        server.stop()



def test_traditional_ocr_round_trip_without_downloads(tmp_path, monkeypatch):
    from PIL import ImageFont
    from docx import Document
    from foldpdf import editor_ops
    from foldpdf.word_export import export_docx, ExportProgress
    from rapidocr.utils.download_file import DownloadFile

    def no_download(*args, **kwargs):
        raise AssertionError("Offline OCR must use bundled models")

    monkeypatch.setattr(DownloadFile, "run", no_download)
    monkeypatch.setattr(editor_ops, "_OCR_ENGINE", None)
    lines = ["帳號與權限管理", "廠商聯絡窗口與聯絡電話", "關聯資料與帳戶清單", "聯繫與稽核紀錄"]
    font = ImageFont.truetype("foldpdf/assets/fonts/NotoSansTC-Regular.ttf", 36)
    image = Image.new("RGB", (600, 340), "white")
    for i, line in enumerate(lines):
        ImageDraw.Draw(image).text((30, 20 + i * 72), line, fill="#18324a", font=font)
    src = tmp_path / "tc-scan.pdf"
    c = rl_canvas.Canvas(str(src), pagesize=(480, 360))
    c.drawInlineImage(image, 30, 61, 420, 238)
    c.save()
    assert not extract_page_text_blocks(src, 0)["blocks"]
    blocks = extract_page_text_blocks(src, 0, ocr=True)["blocks"]
    assert [b["text"] for b in blocks] == lines
    region = ",".join(str(blocks[0][k]) for k in ("nx", "ny", "nw", "nh"))
    assert editor_ops.recognize_line(src, 0, region) == lines[0]
    # A line-only call must not turn off page detection for subsequent exports.
    out = tmp_path / "searchable.pdf"
    result = ocr_pdf_to_searchable(src, out)
    assert result["pages"][0]["text"].splitlines() == lines
    assert [b["text"] for b in extract_page_text_blocks(out, 0)["blocks"]] == lines
    progress = ExportProgress()
    progress.start("ocr", 1)
    docx = tmp_path / "tc.docx"
    export_docx(src, docx, [0], mode="editable", ocr=True, annotations=[], progress=progress)
    text = "".join(p.text for p in Document(docx).paragraphs)
    assert all(line in text for line in lines)


def test_hyphens_at_line_ends_are_kept(tmp_path):
    """PDFium reports them as a control character. Editing such a line lost its hyphen."""
    path = tmp_path / "a.pdf"
    canvas = rl_canvas.Canvas(str(path))
    canvas.drawString(60, 700, "It has a hyphen-")
    canvas.drawString(60, 682, "ated word")
    canvas.save()
    assert [b["text"] for b in extract_page_text_blocks(path, 0)["blocks"]] == ["It has a hyphen-", "ated word"]
    assert reader_text(path, 0, None, 0)["blocks"][0]["segs"][-1][0].endswith("-")


def test_lines_of_boxes_and_notes_break_as_on_the_screen():
    from foldpdf.editor_ops import _wrap_text_lines
    from foldpdf.fonts import get_cjk_font_name

    wrap = lambda text, width: _wrap_text_lines(text, get_cjk_font_name(), 10, width)
    assert wrap("一二三四五，六七", 50) == ["一二三四", "五，六七"]
    assert wrap("一二三四「五」六", 50) == ["一二三四", "「五」六"]
    assert wrap("one two three", 45) == ["one two", "three"]
    assert wrap("第一行\n\n第三行", 50) == ["第一行", "", "第三行"]
    long = wrap("https://a.very.long.address/without/any/space", 60)
    assert len(long) > 2 and "".join(long) == "https://a.very.long.address/without/any/space"
    assert wrap("", 50) == [""]


def test_looking_for_ocr_does_not_load_it():
    """Every start asks for it. Loading it kept the opening screen for seconds."""
    import subprocess
    import sys

    code = ("import sys; from foldpdf.editor_ops import is_ocr_available; assert is_ocr_available(); "
            "print([m for m in ('onnxruntime', 'rapidocr', 'cv2') if m in sys.modules])")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "[]"
