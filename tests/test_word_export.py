"""Word files are opened again to verify their actual structure and isolation."""
import io
import json
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from docx import Document
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from foldpdf import word_export
from foldpdf.editor_ops import extract_page_text_blocks
from foldpdf.fonts import get_cjk_font_name
from foldpdf.server import FoldPDFServer


def sample(directory):
    path = directory / "報告.pdf"
    c = Canvas(str(path), pagesize=(400, 600))
    c.setFont(get_cjk_font_name(), 18)
    c.drawString(32, 540, "繁體中文報告")
    c.grid([30, 180, 340], [500, 452, 404, 356])
    c.setFont(get_cjk_font_name(), 12)
    for i, pair in enumerate([("部門", "人數"), ("資訊", "32"), ("總務", "11")]):
        c.drawString(44, 470-48*i, pair[0])
        c.drawString(194, 470-48*i, pair[1])
    c.showPage()
    c.setPageSize((620, 380))
    c.drawString(34, 340, "Landscape")
    c.showPage()
    c.drawString(34, 340, "Private page")
    c.showPage()
    c.save()
    return path


def convert(source, pages, mode="editable", edits=(), ocr=False):
    progress = word_export.ExportProgress()
    progress.start("test", len(pages))
    out = source.with_suffix(".docx")
    stats = word_export.export_docx(source, out, pages, mode=mode, ocr=ocr,
                                    annotations=edits, progress=progress)
    assert progress.poll("test")["done"] == len(pages)
    return Document(out), stats


def test_editable_chinese_table_and_updates(tmp_path):
    path = sample(tmp_path)
    doc, result = convert(path, [1, 0])
    assert len(doc.sections) == 2 and result["tables"] == 1
    assert doc.sections[0].page_width > doc.sections[0].page_height
    assert doc.sections[1].page_width < doc.sections[1].page_height
    assert doc.paragraphs[0].text == "Landscape"
    assert "繁體中文報告" in [p.text for p in doc.paragraphs]
    assert "Private page" not in doc._element.xml
    assert [[cell.text for cell in r.cells] for r in doc.tables[0].rows] == [
        ["部門", "人數"], ["資訊", "32"], ["總務", "11"]]
    blocks = extract_page_text_blocks(path, 0)["blocks"]
    title = dict(blocks[0], type="text_edit", text="更新標題", bold=True)
    cell = dict(next(b for b in blocks if b["text"] == "32"), type="text_edit", text="")
    edited, _ = convert(path, [0], edits=[title, cell])
    assert "更新標題" in edited._element.xml and "繁體中文報告" not in edited._element.xml
    assert edited.tables[0].cell(1, 1).text == ""


def test_layout_and_marks(tmp_path):
    path = sample(tmp_path)
    doc, result = convert(path, [0, 1], mode="layout")
    assert len(doc.sections) == len(doc.inline_shapes) == 2
    assert result["image_pages"] == [1, 2] and not result["ocr_pages"]
    assert "Landscape" not in doc._element.xml
    assert doc.inline_shapes[0].height > doc.inline_shapes[0].width
    assert doc.inline_shapes[1].width > doc.inline_shapes[1].height
    mark = dict(type="highlight", nx=.1, ny=.2, nw=.4, nh=.1, page_index=1)
    mixed, stats = convert(path, [1, 0], edits=[mark])
    assert stats["image_pages"] == [2] and stats["tables"] == 1
    assert len(mixed.inline_shapes) == 1


def test_ocr_disabled_or_failed_keeps_page(tmp_path):
    path = tmp_path / "scan.pdf"
    c = Canvas(str(path))
    c.drawInlineImage(Image.new("RGB", (40, 40), "blue"), 20, 20, 160, 160)
    c.showPage()
    c.save()
    with patch.object(word_export, "_get_ocr_engine", side_effect=RuntimeError) as engine:
        doc, stats = convert(path, [0])
        assert not engine.called and stats["image_pages"] == [1]
        doc, stats = convert(path, [0], ocr=True)
        assert engine.called and stats["ocr_failed"] == [1] and len(doc.inline_shapes) == 1


def post(server, route="word", **body):
    req = urllib.request.Request(server.url + "api/doc/" + route, json.dumps(body).encode(),
                                 headers={"X-FoldPDF-Token": server.app_state.token,
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as result:
        return json.load(result)


def test_word_api_save_download_and_cancel(tmp_path: Path):
    server = FoldPDFServer()
    app = server.app_state
    source = sample(tmp_path)
    original = source.read_bytes()
    app.open_in_new_tab(source)
    app.session.insert_blank_page()
    before = app.session.get_state()
    body = dict(job="one", revision=before["revision"], expected_tab_id=app.active_tab_id,
                pages="2,1-2", mode="editable", ocr=False)
    server.start()
    try:
        res = post(server, **body)
        assert res["filename"] == "報告_匯出.docx" and res["summary"]["pages"] == 2
        with urllib.request.urlopen(server.url.rstrip("/") + res["download_url"]) as response:
            assert response.headers.get_content_type() == word_export.MIME
            assert Document(io.BytesIO(response.read())).paragraphs[0].text == "Landscape"
        target = tmp_path / "另存.docx"
        app.native_dialogs["save_file"] = lambda name: str(target)
        data = post(server, **body, use_dialog=True)
        assert data["saved_path"] == str(target) and len(Document(target).tables) == 1
        app.native_dialogs["save_file"] = lambda name: ""
        assert post(server, **body, use_dialog=True)["cancelled"]
        app.native_dialogs["save_file"] = lambda name: str(source)
        for extra in (dict(pages="0"), dict(revision=-1), dict(expected_tab_id="stale"),
                      dict(use_dialog=True), dict(mode="bad")):
            try:
                post(server, **{**body, **extra})
            except urllib.error.HTTPError as exc:
                assert exc.code == 400
            else:
                raise AssertionError("Invalid request should have been rejected")
        started, resume = threading.Event(), threading.Event()
        original_read = word_export._read_page

        def pause(*args):
            started.set()
            assert resume.wait(10)
            return original_read(*args)

        with patch.object(word_export, "_read_page", pause), ThreadPoolExecutor(1) as pool:
            task = pool.submit(post, server, **body)
            assert started.wait(10)
            try:
                assert post(server, "word_status", job="one", cancel=True)["cancelled"]
            finally:
                resume.set()
            assert task.result()["cancelled"]
        assert not post(server, "word_status", job="one")
        assert not any(p.is_dir() for p in app.export_dir.iterdir())
        assert original == source.read_bytes() and app.session.get_state() == before
    finally:
        server.stop()


def test_inline_image_and_blank_page_textbox(tmp_path):
    path = tmp_path / "pictures.pdf"
    c = Canvas(str(path), pagesize=(595, 842))
    c.drawString(50, 760, "Illustration")
    c.drawInlineImage(Image.new("RGB", (120, 60), "green"), 50, 520, 240, 120)
    c.showPage()
    c.showPage()
    c.save()
    note = dict(type="textbox", page_index=1, text="新增文字", nx=.1, ny=.18, nw=.4, nh=.08)
    doc, stats = convert(path, [0, 1], edits=[note])
    assert len(doc.inline_shapes) == 1 and not stats["image_pages"]
    assert [p.text for p in doc.paragraphs if p.text] == ["Illustration", "新增文字"]
    assert doc.styles["Normal"].paragraph_format.line_spacing == 1.0
    assert all(p.paragraph_format.line_spacing == 1.0
               for p in doc.paragraphs if p._element.xpath(".//w:drawing"))
