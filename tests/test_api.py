"""End-to-end HTTP API tests for FoldPDF local server."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas

from foldpdf.server import FoldPDFAppState, FoldPDFServer


def _make_pdf_bytes(pages: int = 3) -> bytes:
    import io

    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    for i in range(pages):
        c.drawString(72, 740, f"API Test Page {i + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def _req(url: str, token: str | None = None, payload: dict | None = None):
    headers = {}
    if token is not None:
        headers["X-FoldPDF-Token"] = token
    data = None
    method = "GET"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, resp.read(), resp.headers.get("Content-Type", "")


def test_api_auth_and_end_to_end_workflow(tmp_path: Path):
    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")
    tok = state.token

    try:
        # Health is public; info requires valid token
        status, body, _ = _req(f"{base}/api/health")
        assert status == 200 and json.loads(body)["ok"] is True

        with pytest.raises(urllib.error.HTTPError) as exc:
            _req(f"{base}/api/info", token="wrong-token")
        assert exc.value.code == 401

        # Open uploaded PDF
        pdf_b64 = base64.b64encode(_make_pdf_bytes(3)).decode("ascii")
        status, body, _ = _req(f"{base}/api/doc/open", token=tok, payload={"filename": "demo.pdf", "data_base64": pdf_b64})
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["page_count"] == 3
        uid0 = doc["pages"][0]["uid"]

        # Render page PNG
        status, png_bytes, ctype = _req(f"{base}/api/doc/page/{uid0}/render?scale=0.6&token={tok}")
        assert status == 200
        assert "image/png" in ctype
        assert png_bytes.startswith(b"\x89PNG")

        # Apply watermark & download exported PDF
        status, body, _ = _req(
            f"{base}/api/tools/watermark",
            token=tok,
            payload={"text": "內部機密", "apply_to_session": True},
        )
        assert status == 200
        wm_res = json.loads(body)
        status, dl_bytes, dl_type = _req(f"{base}{wm_res['download_url']}")
        assert status == 200
        assert "application/pdf" in dl_type
        assert dl_bytes.startswith(b"%PDF-")

        # Batch merge two uploaded files and verify clean bookmark titles + page render
        _req(f"{base}/api/merge/add", token=tok, payload={"filename": "報告甲.pdf", "data_base64": pdf_b64})
        _req(f"{base}/api/merge/add", token=tok, payload={"filename": "報告乙.pdf", "data_base64": pdf_b64})
        status, body, _ = _req(
            f"{base}/api/merge/execute",
            token=tok,
            payload={"filename": "combined.pdf", "add_bookmarks": True, "open_after_merge": True},
        )
        assert status == 200
        m_res = json.loads(body)
        assert m_res["summary"]["total_pages"] == 6
        assert m_res["document"]["page_count"] == 6
        assert [b["title"] for b in m_res["document"]["bookmarks"]] == ["報告甲", "報告乙"]
        # Verify merged page renders cleanly as PNG
        merged_uid = m_res["document"]["pages"][3]["uid"]
        status, png_merged, _ = _req(f"{base}/api/doc/page/{merged_uid}/render?scale=1.0&token={tok}")
        assert status == 200 and png_merged.startswith(b"\x89PNG\r\n\x1a\n")

        # Heartbeat updates server timestamp
        status, hb_body, _ = _req(f"{base}/api/heartbeat", token=tok, payload={})
        assert status == 200 and json.loads(hb_body)["ok"] is True
        assert state.last_heartbeat > 0

        # Preview-first watermark keeps undo history
        status, wm_prev_body, _ = _req(
            f"{base}/api/tools/watermark",
            token=tok,
            payload={"text": "預覽浮水印", "preview_only": True},
        )
        assert status == 200
        wm_prev = json.loads(wm_prev_body)
        assert wm_prev["document"]["can_undo"] is True

        # Print view & inline PDF endpoints work
        status, print_html, _ = _req(f"{base}/api/doc/print_view?token={tok}")
        assert status == 200 and b"window.print()" in print_html
        status, inline_pdf, inline_type = _req(f"{base}/api/doc/inline.pdf?token={tok}")
        assert status == 200 and "application/pdf" in inline_type and inline_pdf.startswith(b"%PDF-")

        # Verify /api/download/save_as copies exported artifact to target path
        saved_copy = tmp_path / "saved_via_dialog.pdf"
        status, save_as_body, _ = _req(
            f"{base}/api/download/save_as",
            token=tok,
            payload={"download_id": wm_prev["download_id"], "target_path": str(saved_copy), "use_dialog": False},
        )
        assert status == 200 and saved_copy.is_file() and saved_copy.read_bytes().startswith(b"%PDF-")
        assert json.loads(save_as_body)["download_id"] == wm_prev["download_id"]

        # Verify index.html uses CSS-masked text inputs instead of type="password" (no Edge password manager popup)
        status, index_html, _ = _req(f"{base}/")
        assert status == 200 and b'type="password"' not in index_html

        # Detailed compression API payload (custom DPI, quality, grayscale, metadata strip)
        status, cmp_body, _ = _req(
            f"{base}/api/tools/compress",
            token=tok,
            payload={
                "level": "custom",
                "image_dpi": 120,
                "jpeg_quality": 65,
                "grayscale": True,
                "remove_metadata": True,
                "remove_unreferenced": True,
                "recompress_streams": True,
                "rasterize_pages": False,
                "preview_only": True,
            },
        )
        assert status == 200
        cmp_res = json.loads(cmp_body)
        assert cmp_res["summary"]["settings"]["grayscale"] is True
        assert cmp_res["summary"]["settings"]["image_dpi"] == 120
        assert cmp_res["document"]["size_bytes"] > 0

        # Single-page PNG export and single-page extract-to-file (used by right-click context menu)
        page_uid = cmp_res["document"]["pages"][0]["uid"]
        status, exp_img_body, _ = _req(
            f"{base}/api/doc/page/export_image",
            token=tok,
            payload={"uid": page_uid, "dpi": 150, "use_dialog": False},
        )
        assert status == 200
        exp_img = json.loads(exp_img_body)
        assert exp_img["filename"].endswith("_第1頁.png")
        status, exp_png_bytes, exp_png_type = _req(f"{base}{exp_img['download_url']}")
        assert status == 200 and "image/png" in exp_png_type and exp_png_bytes.startswith(b"\x89PNG")

        ext_save = tmp_path / "single_page_save.pdf"
        status, ext_body, _ = _req(
            f"{base}/api/tools/split_extract",
            token=tok,
            payload={"ranges": "2", "preview_only": False, "apply_to_session": False, "target_path": str(ext_save)},
        )
        assert status == 200 and ext_save.is_file() and ext_save.read_bytes().startswith(b"%PDF-")
        assert json.loads(ext_body)["filename"].endswith("_第2頁.pdf")

        # IPC activate mode without paths succeeds cleanly
        status, act_body, _ = _req(f"{base}/api/ipc/enqueue", token=tok, payload={"mode": "activate", "paths": []})
        assert status == 200 and json.loads(act_body)["mode"] == "activate"

        # Undo & close document
        status, undo_body, _ = _req(f"{base}/api/doc/undo", token=tok, payload={})
        assert status == 200 and json.loads(undo_body)["document"]["page_count"] == 6
        status, close_body, _ = _req(f"{base}/api/doc/close", token=tok, payload={})
        assert status == 200 and json.loads(close_body)["document"]["has_document"] is False
    finally:
        server.stop()


def test_api_multitab_extract_switch_and_close():
    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")
    tok = state.token

    try:
        pdf5 = base64.b64encode(_make_pdf_bytes(5)).decode("ascii")
        pdf2 = base64.b64encode(_make_pdf_bytes(2)).decode("ascii")

        # Open original 5-page PDF in first tab
        status, body, _ = _req(
            f"{base}/api/doc/open",
            token=tok,
            payload={"filename": "report.pdf", "data_base64": pdf5, "new_tab": True},
        )
        assert status == 200
        open_res = json.loads(body)
        assert open_res["document"]["page_count"] == 5
        assert len(open_res["tabs"]) == 1
        orig_tab_id = open_res["active_tab_id"]

        # Extract page 3 to a brand-new tab; original tab must remain untouched
        status, ext_body, _ = _req(
            f"{base}/api/tools/split_extract",
            token=tok,
            payload={"ranges": "3", "preview_only": True, "open_in_new_tab": True},
        )
        assert status == 200
        ext_res = json.loads(ext_body)
        assert ext_res["document"]["page_count"] == 1
        assert ext_res["document"]["doc_name"].endswith("_第3頁.pdf")
        assert len(ext_res["tabs"]) == 2
        ext_tab_id = ext_res["active_tab_id"]
        assert ext_tab_id != orig_tab_id

        # Edit extracted tab (insert blank page) and verify original tab still has 5 pages
        status, ins_body, _ = _req(f"{base}/api/doc/insert_blank", token=tok, payload={"at_index": 1})
        assert status == 200 and json.loads(ins_body)["document"]["page_count"] == 2

        status, sw_body, _ = _req(f"{base}/api/tabs/switch", token=tok, payload={"tab_id": orig_tab_id})
        assert status == 200
        sw_res = json.loads(sw_body)
        assert sw_res["active_tab_id"] == orig_tab_id
        assert sw_res["document"]["page_count"] == 5
        assert sw_res["document"]["doc_name"] == "report.pdf"

        # Open another PDF in a third tab
        status, open2_body, _ = _req(
            f"{base}/api/doc/open",
            token=tok,
            payload={"filename": "annex.pdf", "data_base64": pdf2, "new_tab": True},
        )
        assert status == 200
        open2_res = json.loads(open2_body)
        assert len(open2_res["tabs"]) == 3
        assert open2_res["document"]["doc_name"] == "annex.pdf"

        # Close extracted tab and confirm 2 tabs remain
        status, cl_body, _ = _req(f"{base}/api/tabs/close", token=tok, payload={"tab_id": ext_tab_id})
        assert status == 200
        cl_res = json.loads(cl_body)
        assert len(cl_res["tabs"]) == 2
        assert cl_res["document"]["has_document"] is True
    finally:
        server.stop()


def test_api_ipc_activation_reprompt_and_merge_new_tab(tmp_path: Path):
    activated_calls: list[int] = []
    state = FoldPDFAppState()
    state.on_activate_window = lambda: activated_calls.append(1)
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")
    tok = state.token

    f_existing = tmp_path / "already_open.pdf"
    f_a = tmp_path / "B_second.pdf"
    f_b = tmp_path / "A_first.pdf"
    f_existing.write_bytes(_make_pdf_bytes(4))
    f_a.write_bytes(_make_pdf_bytes(1))
    f_b.write_bytes(_make_pdf_bytes(2))

    try:
        # User already has already_open.pdf open
        status, open_body, _ = _req(
            f"{base}/api/doc/open",
            token=tok,
            payload={"path": str(f_existing), "new_tab": True},
        )
        assert status == 200
        orig_tab_id = json.loads(open_body)["active_tab_id"]

        # Explorer right-click sends two files via IPC merge -> must activate window & bump incoming_seq
        status, m1_body, _ = _req(
            f"{base}/api/ipc/enqueue",
            token=tok,
            payload={"mode": "merge", "paths": [str(f_a), str(f_b)]},
        )
        assert status == 200
        m1 = json.loads(m1_body)
        assert len(activated_calls) == 1
        assert m1["merge_queue"]["count"] == 2
        seq1 = m1["merge_queue"]["incoming_seq"]
        assert seq1 >= 1

        # Re-selecting the same file via Explorer still activates window and increments incoming_seq
        status, m2_body, _ = _req(
            f"{base}/api/ipc/enqueue",
            token=tok,
            payload={"mode": "merge", "paths": [str(f_a)]},
        )
        assert status == 200
        assert len(activated_calls) == 2
        assert json.loads(m2_body)["merge_queue"]["incoming_seq"] > seq1

        # Sort by name ascending inside prep modal, then merge into a new tab
        status, sort_body, _ = _req(
            f"{base}/api/merge/sort",
            token=tok,
            payload={"by": "name", "reverse": False},
        )
        assert status == 200
        sorted_names = [it["name"] for it in json.loads(sort_body)["merge_queue"]["items"]]
        assert sorted_names == ["A_first.pdf", "B_second.pdf"]

        status, exec_body, _ = _req(
            f"{base}/api/merge/execute",
            token=tok,
            payload={"filename": "sorted_merge.pdf", "preview_only": True, "open_in_new_tab": True},
        )
        assert status == 200
        exec_res = json.loads(exec_body)
        assert exec_res["document"]["page_count"] == 3
        assert len(exec_res["tabs"]) == 2
        assert exec_res["active_tab_id"] != orig_tab_id

        # Original already_open.pdf tab must remain untouched with 4 pages
        status, sw_body, _ = _req(f"{base}/api/tabs/switch", token=tok, payload={"tab_id": orig_tab_id})
        assert status == 200
        assert json.loads(sw_body)["document"]["page_count"] == 4
    finally:
        server.stop()




def test_save_includes_edits_only_after_dialog_confirms(tmp_path: Path):
    from foldpdf.editor_ops import extract_page_text_blocks

    source, dest = tmp_path / "before.pdf", tmp_path / "after.pdf"
    source.write_bytes(_make_pdf_bytes(1))
    state = FoldPDFAppState()
    state.open_in_new_tab(source)
    server = FoldPDFServer(port=0, app_state=state)
    url = server.start().rstrip("/") + "/api/doc/save"
    try:
        before = state.session.get_state()
        block = extract_page_text_blocks(source, 0)["blocks"][0]
        payload = {"use_dialog": True, "expected_tab_id": state.active_tab_id,
                   "annotations": [dict(block, page_index=0, type="text_edit", text="Changed")]}
        state.native_dialogs["save_file"] = lambda name: ""
        result = json.loads(_req(url, state.token, payload)[1])
        assert result["cancelled"]
        assert state.session.get_state() == before
        state.native_dialogs["save_file"] = lambda name: str(dest)
        result = json.loads(_req(url, state.token, payload)[1])
        assert result["saved_path"] == str(dest)
        assert not result["document"]["dirty"]
        # The edit is in the file. The open document does not change, so the edit can be taken back or saved again.
        assert result["document"]["pages"] == before["pages"] and not result["document"]["can_undo"]
        assert extract_page_text_blocks(dest, 0)["blocks"][0]["text"] == "Changed"
    finally:
        server.stop()


def test_temporary_tool_inputs_and_streamed_results(monkeypatch):
    import io
    from zipfile import ZipFile

    server = FoldPDFServer()
    app = server.app_state
    base = server.start().rstrip("/")
    try:
        app.open_bytes_in_new_tab(_make_pdf_bytes(2), "report.pdf")
        sources = set(app.session.sources.values())
        exports = set(app.export_dir.iterdir())
        original_read = Path.read_bytes

        def guard_read(path):
            if path.suffix == ".zip" or path.name.startswith("snapshot_"):
                pytest.fail("large response should be streamed")
            return original_read(path)

        monkeypatch.setattr(Path, "read_bytes", guard_read)
        assert _req(base + "/api/doc/inline.pdf", app.token)[1].startswith(b"%PDF")
        for tool, body in [("split", {"every_n": 1}), ("to_images", {"dpi": 72})]:
            result = json.loads(_req(base + "/api/tools/" + tool, app.token, body)[1])
            data = _req(base + result["download_url"])[1]
            with ZipFile(io.BytesIO(data)) as archive:
                assert archive.namelist() == result["summary"]["files"]
                assert len(archive.namelist()) == 2
            exports.add(app.downloads[result["download_id"]][0])
            assert set(app.export_dir.iterdir()) == exports
        with pytest.raises(urllib.error.HTTPError) as error:
            _req(base + "/api/tools/split_extract", app.token, {"ranges": "99"})
        assert error.value.code == 400
        assert set(app.export_dir.iterdir()) == exports
        assert set(app.session.work_dir.iterdir()) == sources
    finally:
        server.stop()


def test_poll_skips_unchanged_pages_but_reports_close_and_new_events(monkeypatch):
    server = FoldPDFServer()
    app = server.app_state
    base = server.start().rstrip("/")
    try:
        app.open_bytes_in_new_tab(_make_pdf_bytes(5), "long.pdf")
        with monkeypatch.context() as guard:
            guard.setattr(app.session, "get_state", lambda: pytest.fail("idle poll read full document"))
            app.close_requested.set()
            assert json.loads(_req(base + "/api/state?since=0", app.token)[1]) == {"close_requested": True}
        app.emit_event("open")
        payload = json.loads(_req(base + "/api/state?since=0", app.token)[1])
        assert payload["event"]["seq"] == 1 and len(payload["document"]["pages"]) == 5
        assert "document" not in json.loads(_req(base + "/api/state?since=1", app.token)[1])
        assert "document" in json.loads(_req(base + "/api/state", app.token)[1])
    finally:
        server.stop()


def test_expired_downloads_preserve_active_transfers_and_originals(tmp_path):
    app = FoldPDFAppState()
    try:
        app.DOWNLOAD_LIMIT = 2
        external = tmp_path / "mine.pdf"
        external.write_bytes(b"original")
        app.register_download(external, external.name)
        files = [app.export_dir / f"file_{i}.zip" for i in range(4)]
        for path in files:
            path.write_bytes(b"test")
        first, second = [app.register_download(p, p.name) for p in files[:2]]
        assert external.read_bytes() == b"original"
        with app.use_download(first), app.use_download(first):
            app.register_download(files[2], files[2].name)
            app.register_download(files[3], files[3].name)
            assert not files[1].exists() and second not in app.downloads
            app.DOWNLOAD_IDLE_SECONDS = 0
            app.prune_downloads()
            assert list(app.export_dir.iterdir()) == [files[0]]
        assert not app.downloads and not list(app.export_dir.iterdir())
        assert not app._download_users
    finally:
        app.close()


def test_document_history_timeline_and_jump_api():
    server = FoldPDFServer()
    app = server.app_state
    base = server.start().rstrip("/")
    try:
        doc = app.open_bytes_in_new_tab(_make_pdf_bytes(3), "history-demo.pdf")
        assert doc["history_index"] == 0
        assert [h["label"] for h in doc["history"]] == ["開啟文件"]
        assert doc["history"][0]["current"] is True
        assert doc["history"][0]["future"] is False
        assert len(doc["history"][0]["time"]) == 8  # HH:MM:SS

        uid1 = doc["pages"][0]["uid"]
        status, body, _ = _req(base + "/api/doc/rotate", app.token, {"uids": [uid1], "delta": 90})
        assert status == 200
        doc = json.loads(body)["document"]
        assert [h["label"] for h in doc["history"]] == ["開啟文件", "向右旋轉 90°"]
        assert doc["history_index"] == 1

        status, body, _ = _req(base + "/api/doc/insert_blank", app.token, {"at_index": 1})
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["page_count"] == 4
        assert [h["label"] for h in doc["history"]] == ["開啟文件", "向右旋轉 90°", "插入空白頁"]

        status, body, _ = _req(
            base + "/api/tools/watermark",
            app.token,
            {"text": "DEMO", "preview_only": True},
        )
        assert status == 200
        doc = json.loads(body)["document"]
        assert [h["label"] for h in doc["history"]] == ["開啟文件", "向右旋轉 90°", "插入空白頁", "套用浮水印"]
        assert doc["history_index"] == 3

        # Jump directly back to step 1 (rotated 3-page document).
        status, body, _ = _req(base + "/api/doc/history/jump", app.token, {"index": 1})
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["history_index"] == 1
        assert doc["page_count"] == 3
        assert doc["pages"][0]["rotation"] == 90
        assert doc["can_undo"] is True and doc["can_redo"] is True
        assert [h["future"] for h in doc["history"]] == [False, False, True, True]
        assert [h["current"] for h in doc["history"]] == [False, True, False, False]

        # Jump back to step 0 (initial clean state).
        status, body, _ = _req(base + "/api/doc/history/jump", app.token, {"index": 0})
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["dirty"] is False
        assert doc["can_undo"] is False
        assert doc["can_redo"] is True
        assert doc["pages"][0]["rotation"] == 0

        # Jump forward to step 2 (4-page state).
        status, body, _ = _req(base + "/api/doc/history/jump", app.token, {"index": 2})
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["page_count"] == 4
        assert doc["history_index"] == 2

        # Perform a new mutation from step 2 -> truncates future redo tail ("套用浮水印").
        last_uid = doc["pages"][-1]["uid"]
        status, body, _ = _req(base + "/api/doc/delete", app.token, {"uids": [last_uid]})
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["page_count"] == 3
        assert [h["label"] for h in doc["history"]] == ["開啟文件", "向右旋轉 90°", "插入空白頁", "刪除頁面"]
        assert doc["can_redo"] is False

        # Out-of-range index returns HTTP 400.
        with pytest.raises(urllib.error.HTTPError) as err:
            _req(base + "/api/doc/history/jump", app.token, {"index": 99})
        assert err.value.code == 400
    finally:
        server.stop()


def test_advanced_performance_settings_and_memory_release_api(tmp_path, monkeypatch):
    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    server = FoldPDFServer()
    app = server.app_state
    base = server.start().rstrip("/")
    try:
        doc = app.open_bytes_in_new_tab(_make_pdf_bytes(3), "perf-demo.pdf")
        uid1 = doc["pages"][0]["uid"]

        # Render one page to populate the preview cache.
        status, png, _ = _req(base + f"/api/doc/page/{uid1}/render?scale=1.0", app.token)
        assert status == 200 and png.startswith(b"\x89PNG")

        status, body, _ = _req(base + "/api/workspace/performance", app.token)
        assert status == 200
        perf = json.loads(body)
        assert perf["cache_items"] >= 1 and perf["cache_bytes"] > 0
        assert perf["ocr_enabled"] is True
        assert perf["limits"]["max_history"] == 40
        assert perf["limits"]["max_render_cache"] == 80

        # Build 3 document history steps (4 total entries).
        _req(base + "/api/doc/rotate", app.token, {"uids": [uid1], "delta": 90})
        _req(base + "/api/doc/insert_blank", app.token, {"at_index": 1})
        _req(base + "/api/doc/rotate", app.token, {"uids": [uid1], "delta": 90})
        assert len(app.session.get_state()["history"]) == 4

        # Apply strict low-resource settings via /api/workspace/settings.
        status, body, _ = _req(
            base + "/api/workspace/settings",
            app.token,
            {
                "ocrEnabled": False,
                "lowMemoryPreview": True,
                "disableThumbnails": True,
                "readerTextLayer": False,
                "historyLimit": 1,
                "skipSplash": True,
                "motion": True,
                "recovery": False,
            },
        )
        assert status == 200
        res = json.loads(body)
        assert res["preferences"]["ocrEnabled"] is False
        assert res["preferences"]["lowMemoryPreview"] is True
        assert res["preferences"]["historyLimit"] == 1
        assert res["performance"]["ocr_enabled"] is False
        assert res["performance"]["limits"]["max_history"] == 1
        assert res["performance"]["limits"]["max_render_cache"] == 20
        assert res["performance"]["limits"]["max_render_bytes"] == 16 * 1024 * 1024

        # Existing session history is trimmed immediately to 1 step (+ current = 2 rows).
        trimmed = app.session.get_state()["history"]
        assert len(trimmed) == 2
        assert trimmed[0]["label"] == "最早保留的狀態"

        # OCR tool and page OCR requests are blocked with a clear Traditional Chinese error.
        with pytest.raises(urllib.error.HTTPError) as ocr_err:
            _req(base + "/api/tools/ocr", app.token, {"preview_only": True})
        assert ocr_err.value.code == 400
        assert "檔案 → 進階" in ocr_err.value.read().decode("utf-8")

        with pytest.raises(urllib.error.HTTPError) as tb_err:
            _req(base + f"/api/doc/page/{uid1}/text_blocks?ocr=1", app.token)
        assert tb_err.value.code == 400
        assert "檔案 → 進階" in tb_err.value.read().decode("utf-8")

        # Release memory clears preview cache across open tabs.
        status, body, _ = _req(base + "/api/workspace/release_memory", app.token, {})
        assert status == 200
        released = json.loads(body)
        assert released["freed_cache_bytes"] > 0
        assert released["performance"]["cache_items"] == 0
        assert released["performance"]["cache_bytes"] == 0
    finally:
        server.stop()

    # Verify settings persist cleanly across restart into a new FoldPDFAppState.
    restarted = FoldPDFAppState()
    try:
        assert restarted.is_ocr_enabled() is False
        assert restarted.session_limits()["max_history"] == 1
        assert restarted.session_limits()["max_render_cache"] == 20
        assert restarted.session.max_history == 1
    finally:
        restarted.close()


def test_bookmark_editing_nested_merge_and_crop_resize_api(tmp_path):
    from reportlab.pdfgen.canvas import Canvas
    from foldpdf.pdf_engine import _write_bookmarks, inspect_pdf, merge_files
    import pikepdf

    pdf_a = tmp_path / "報告A.pdf"
    c = Canvas(str(pdf_a), pagesize=(400, 500))
    c.drawString(40, 440, "Report A Page 1")
    c.showPage()
    c.drawString(40, 440, "Report A Page 2")
    c.save()
    with pikepdf.open(str(pdf_a), allow_overwriting_input=True) as pa:
        _write_bookmarks(pa, [{"title": "第一章", "page_number": 1, "level": 0}])
        pa.save(str(pdf_a))

    pdf_b = tmp_path / "附錄B.pdf"
    c = Canvas(str(pdf_b), pagesize=(900, 600))
    c.drawString(40, 520, "Appendix B Landscape")
    c.save()

    merged = tmp_path / "merged.pdf"
    merge_files([pdf_a, pdf_b], merged, add_bookmarks=True)
    merged_info = inspect_pdf(merged)
    assert [(b["title"], b["page_number"], b["level"]) for b in merged_info["bookmarks"]] == [
        ("報告A", 1, 0),
        ("第一章", 1, 1),
        ("附錄B", 3, 0),
    ]

    server = FoldPDFServer()
    app = server.app_state
    base = server.start().rstrip("/")
    try:
        doc = app.open_in_new_tab(merged)
        assert len(doc["bookmarks"]) == 3

        # Add, rename, indent, move, delete bookmarks via /api/doc/bookmarks.
        status, body, _ = _req(
            base + "/api/doc/bookmarks",
            app.token,
            {"action": "add", "title": "結語", "page_number": 2, "level": 0},
        )
        assert status == 200
        doc = json.loads(body)["document"]
        assert len(doc["bookmarks"]) == 4
        new_id = doc["bookmarks"][-1]["id"]

        status, body, _ = _req(
            base + "/api/doc/bookmarks",
            app.token,
            {"action": "rename", "id": new_id, "title": "總結"},
        )
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["bookmarks"][-1]["title"] == "總結"

        status, body, _ = _req(
            base + "/api/doc/bookmarks",
            app.token,
            {"action": "set_page", "id": new_id, "page_number": 3},
        )
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["bookmarks"][-1]["page_number"] == 3

        status, body, _ = _req(
            base + "/api/doc/bookmarks",
            app.token,
            {"action": "reorder", "id": new_id, "target_index": 0},
        )
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["bookmarks"][0]["id"] == new_id
        # Restore back to last index so subsequent assertions stay intact.
        status, body, _ = _req(
            base + "/api/doc/bookmarks",
            app.token,
            {"action": "reorder", "id": new_id, "target_index": 3},
        )
        assert status == 200
        status, body, _ = _req(
            base + "/api/doc/bookmarks",
            app.token,
            {"action": "set_page", "id": new_id, "page_number": 2},
        )
        assert status == 200

        status, body, _ = _req(
            base + "/api/doc/bookmarks",
            app.token,
            {"action": "level", "id": new_id, "delta": 1},
        )
        assert status == 200
        doc = json.loads(body)["document"]
        assert doc["bookmarks"][-1]["level"] == 1

        # Save assembled PDF and verify edited nested bookmarks persist in standard PDF outline.
        saved = tmp_path / "saved_outline.pdf"
        app.session.export_assembled_pdf(saved)
        saved_info = inspect_pdf(saved)
        assert [(b["title"], b["page_number"], b["level"]) for b in saved_info["bookmarks"]] == [
            ("報告A", 1, 0),
            ("第一章", 1, 1),
            ("附錄B", 3, 0),
            ("總結", 2, 1),
        ]

        # Undo restores previous level before indent.
        status, body, _ = _req(base + "/api/doc/undo", app.token, {})
        assert status == 200
        assert json.loads(body)["document"]["bookmarks"][-1]["level"] == 0

        # Normalize all mixed pages to A4 (auto orientation preserves portrait vs landscape) and keeps bookmarks.
        status, body, _ = _req(
            base + "/api/tools/crop_resize",
            app.token,
            {"mode": "resize", "target_size": "a4", "orientation": "auto", "margin_mm": 0, "preview_only": True},
        )
        assert status == 200
        res = json.loads(body)
        pages = res["document"]["pages"]
        assert pages[0]["width"] == pytest.approx(595.28, abs=1.5)
        assert pages[0]["height"] == pytest.approx(841.89, abs=1.5)
        assert pages[2]["width"] == pytest.approx(841.89, abs=1.5)
        assert pages[2]["height"] == pytest.approx(595.28, abs=1.5)
        assert len(res["document"]["bookmarks"]) == 4

        # Crop page 1 by 10mm top/bottom and 15mm left/right; page 2 remains untouched.
        status, body, _ = _req(
            base + "/api/tools/crop_resize",
            app.token,
            {
                "mode": "crop",
                "top_mm": 10,
                "bottom_mm": 10,
                "left_mm": 15,
                "right_mm": 15,
                "ranges": "1",
                "preview_only": True,
            },
        )
        assert status == 200
        cropped = json.loads(body)["document"]["pages"]
        assert cropped[0]["width"] == pytest.approx(595.28 - 30 * 72 / 25.4, abs=1.5)
        assert cropped[0]["height"] == pytest.approx(841.89 - 20 * 72 / 25.4, abs=1.5)
        assert cropped[1]["width"] == pytest.approx(595.28, abs=1.5)

        # Excessive crop margins return HTTP 400.
        with pytest.raises(urllib.error.HTTPError) as err:
            _req(
                base + "/api/tools/crop_resize",
                app.token,
                {"mode": "crop", "top_mm": 200, "bottom_mm": 200, "ranges": "1", "preview_only": True},
            )
        assert err.value.code == 400
    finally:
        server.stop()


def test_compare_pdfs_text_visual_and_report_api(tmp_path):
    from reportlab.pdfgen.canvas import Canvas

    old_pdf = tmp_path / "contract_v1.pdf"
    c1 = Canvas(str(old_pdf), pagesize=(500, 620))
    c1.drawString(50, 540, "Contract Total: 1000")
    c1.drawString(50, 500, "Unchanged Clause")
    c1.showPage()
    c1.drawString(50, 540, "Signature Page")
    c1.save()

    new_pdf = tmp_path / "contract_v2.pdf"
    c2 = Canvas(str(new_pdf), pagesize=(500, 620))
    c2.drawString(50, 540, "Contract Total: 2500")
    c2.drawString(50, 500, "Unchanged Clause")
    c2.showPage()
    c2.drawString(50, 540, "Signature Page")
    # Visual-only stamp addition on page 2 with identical text.
    c2.setFillColorRGB(0.8, 0.1, 0.1)
    c2.rect(180, 200, 140, 80, fill=1, stroke=0)
    c2.showPage()
    c2.drawString(50, 540, "Added Appendix Page")
    c2.save()

    server = FoldPDFServer()
    app = server.app_state
    base = server.start().rstrip("/")
    try:
        app.open_in_new_tab(old_pdf)
        tab1 = app.active_tab_id
        app.open_in_new_tab(new_pdf)
        tab2 = app.active_tab_id

        status, body, _ = _req(
            base + "/api/compare/run",
            app.token,
            {"old_source": f"tab:{tab1}", "new_source": f"tab:{tab2}", "ignore_whitespace": True, "visual_diff": True},
        )
        assert status == 200
        res = json.loads(body)
        cmp_id = res["compare_id"]
        assert res["old_pages"] == 2 and res["new_pages"] == 3
        assert res["summary"]["replaced"] == 1
        assert res["summary"]["visual_only"] == 1
        assert res["summary"]["added_pages"] == 1
        assert res["summary"]["pages_changed"] == 3
        assert res["pages"][0]["status"] == "changed"
        assert res["pages"][0]["changes"][0]["old_boxes"]
        assert res["pages"][0]["changes"][0]["new_boxes"]
        assert res["pages"][1]["visual_changed"] is True
        assert res["pages"][1]["changes"][0]["kind"] == "visual"
        assert res["pages"][2]["status"] == "added"

        # Render comparison pages from both sides.
        st_old, png_old, _ = _req(base + f"/api/compare/render?id={cmp_id}&side=old&page=0&scale=1.0", app.token)
        assert st_old == 200 and png_old.startswith(b"\x89PNG")
        st_new, png_new, _ = _req(base + f"/api/compare/render?id={cmp_id}&side=new&page=2&scale=1.0", app.token)
        assert st_new == 200 and png_new.startswith(b"\x89PNG")

        # Export HTML report and check contents.
        st_rep, rep_body, _ = _req(base + "/api/compare/report", app.token, {"use_dialog": False})
        assert st_rep == 200
        rep = json.loads(rep_body)
        assert rep["filename"].endswith(".html")
        dl_status, dl_bytes, _ = _req(base + rep["download_url"])
        assert dl_status == 200
        html_text = dl_bytes.decode("utf-8")
        assert "FoldPDF 檔案比對差異報告" in html_text
        assert "1000" in html_text and "2500" in html_text

        # Clear compare state removes temp directory and invalidates render URL.
        cmp_dir = app.compare_state["dir"]
        assert cmp_dir.is_dir()
        st_clr, _, _ = _req(base + "/api/compare/clear", app.token, {})
        assert st_clr == 200
        assert not cmp_dir.exists()
        with pytest.raises(urllib.error.HTTPError) as err:
            _req(base + f"/api/compare/render?id={cmp_id}&side=old&page=0", app.token)
        assert err.value.code == 404
    finally:
        server.stop()


def test_metadata_editor_api_batch_presets_and_orphan_temp_stats(tmp_path: Path):
    import pikepdf

    pdf_path = tmp_path / "meta_api.pdf"
    pdf_path.write_bytes(_make_pdf_bytes(1))
    with pikepdf.open(str(pdf_path), allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Title"] = "內部草案"
        pdf.docinfo["/Author"] = "陳大明"
        pdf.Root["/Metadata"] = pdf.make_stream(b"<x:xmpmeta>secret</x:xmpmeta>")
        pdf.save(str(pdf_path))

    server = FoldPDFServer()
    app = server.app_state
    base = server.start().rstrip("/")
    try:
        app.open_in_new_tab(pdf_path)

        # 1. GET /api/doc/metadata
        st, body, _ = _req(base + "/api/doc/metadata", app.token)
        assert st == 200
        payload = json.loads(body)
        assert payload["metadata"]["title"] == "內部草案"
        assert payload["metadata"]["author"] == "陳大明"
        assert payload["has_xmp"] is True

        # 2. POST /api/doc/metadata (edit fields)
        st, body, _ = _req(
            base + "/api/doc/metadata",
            app.token,
            {"title": "對外簡報", "author": "產品部", "subject": "Q4", "keywords": "公開"},
        )
        assert st == 200
        payload2 = json.loads(body)
        assert payload2["metadata"]["title"] == "對外簡報"
        assert payload2["metadata"]["author"] == "產品部"
        assert payload2["has_xmp"] is False

        # 3. POST /api/doc/metadata (strip_all=True) & undoable
        st, body, _ = _req(base + "/api/doc/metadata", app.token, {"strip_all": True})
        assert st == 200
        payload3 = json.loads(body)
        assert payload3["metadata"]["title"] == "" and payload3["metadata"]["author"] == "" and payload3["has_xmp"] is False

        st_undo, _, _ = _req(base + "/api/doc/undo", app.token, {})
        assert st_undo == 200
        st_after, body_after, _ = _req(base + "/api/doc/metadata", app.token)
        assert st_after == 200
        assert json.loads(body_after)["metadata"]["title"] == "對外簡報"

        # 4. GET/POST /api/batch/presets
        st_p, body_p, _ = _req(
            base + "/api/batch/presets",
            app.token,
            {
                "action": "save",
                "name": "A4加浮水印",
                "suffix": "_A4",
                "steps": [
                    {"operation": "resize", "options": {"target_size": "a4", "orientation": "portrait"}},
                    {"operation": "unlock", "options": {"password": "must-not-persist"}},
                ],
            },
        )
        assert st_p == 200
        presets = json.loads(body_p)["presets"]
        assert len(presets) == 1
        assert presets[0]["name"] == "A4加浮水印"
        assert presets[0]["steps"][1]["options"] == {}

        st_g, body_g, _ = _req(base + "/api/batch/presets", app.token)
        assert st_g == 200 and len(json.loads(body_g)["presets"]) == 1

        st_d, body_d, _ = _req(base + "/api/batch/presets", app.token, {"action": "delete", "id": presets[0]["id"]})
        assert st_d == 200 and json.loads(body_d)["presets"] == []

        # 5. Performance stats & release_memory include orphan temp fields
        st_perf, body_perf, _ = _req(base + "/api/workspace/performance", app.token)
        assert st_perf == 200
        stats = json.loads(body_perf)
        assert "orphan_temp_dirs" in stats and "orphan_temp_bytes" in stats

        st_rel, body_rel, _ = _req(base + "/api/workspace/release_memory", app.token, {})
        assert st_rel == 200
        rel_data = json.loads(body_rel)
        assert "removed_temp_dirs" in rel_data and "freed_temp_bytes" in rel_data
    finally:
        server.stop()


def test_close_tab_keep_slot_leaves_active_side_empty(tmp_path: Path):
    state = FoldPDFAppState()
    try:
        ids = []
        for n in range(3):
            path = tmp_path / f"doc{n}.pdf"
            path.write_bytes(_make_pdf_bytes(n + 1))
            ids.append(state.open_in_new_tab(path)["tab_id"])

        # The active side empties in place instead of pulling in a neighbour.
        assert state.close_tab(ids[2], keep_slot=True)["has_document"] is False
        assert state.active_tab_id == ids[2]
        assert [t["tab_id"] for t in state.get_tabs_state()] == ids[:2]

        # The next file fills that same side.
        path = tmp_path / "next.pdf"
        path.write_bytes(_make_pdf_bytes(1))
        assert state.open_in_new_tab(path)["tab_id"] == ids[2]

        # Leaving an empty side drops it, so a later close cannot land on a blank tab.
        state.close_tab(ids[2], keep_slot=True)
        state.switch_tab(ids[0])
        assert list(state.tabs) == ids[:2]
        assert state.close_tab(ids[0])["has_document"] is True
        assert state.active_tab_id == ids[1]
    finally:
        state.close()


def test_ocr_of_right_split_document_opens_result(tmp_path: Path, monkeypatch):
    """The right pane is not the active tab, so OCR must check its own tab before opening the result."""
    import shutil

    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")
    try:
        ids = []
        for name in ("right", "left"):
            path = tmp_path / f"{name}.pdf"
            path.write_bytes(_make_pdf_bytes(1))
            ids.append(state.open_in_new_tab(path)["tab_id"])

        def fake_ocr(src, out, **_kwargs):
            shutil.copyfile(src, out)
            return {"ocr_pages": 1, "total_lines": 1}

        monkeypatch.setattr("foldpdf.server.ocr_pdf_to_searchable", fake_ocr)
        req = urllib.request.Request(
            f"{base}/api/tools/ocr", data=json.dumps({"preview_only": True, "expected_tab_id": ids[0]}).encode(),
            headers={"X-FoldPDF-Token": state.token, "X-FoldPDF-Tab": ids[0], "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            result = json.loads(resp.read())
        assert result["document"]["doc_name"].startswith("right_OCR")
        assert result["document"]["tab_id"] not in ids
        assert [t["tab_id"] for t in state.get_tabs_state()][:2] == ids
    finally:
        server.stop()


def test_open_replaces_only_an_untouched_blank_sheet(tmp_path: Path):
    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")

    def post(route, **payload):
        return json.loads(_req(f"{base}/api/{route}", token=state.token, payload=payload)[1])

    def names():
        return [t["doc_name"] for t in state.get_tabs_state()]

    try:
        paths = {}
        for name in "abcdefg":
            paths[name] = tmp_path / f"{name}.pdf"
            paths[name].write_bytes(_make_pdf_bytes(1))
        state.open_in_new_tab(paths["a"])
        blank = post("doc/new")["active_tab_id"]
        post("doc/open", path=str(paths["b"]), new_tab=True, keep_active=True)
        assert names() == ["a.pdf", "未命名文件.pdf", "b.pdf"]

        # A file that cannot be opened must leave the sheet alone.
        broken = tmp_path / "broken.pdf"
        broken.write_bytes(b"not a pdf")
        with pytest.raises(urllib.error.HTTPError):
            post("doc/open", path=str(broken), new_tab=True, replace_blank=True)
        assert names() == ["a.pdf", "未命名文件.pdf", "b.pdf"]

        # The file takes the sheet's own tab, so the order does not change.
        opened = post("doc/open", path=str(paths["c"]), new_tab=True, replace_blank=True)
        assert opened["document"]["replaced_blank"] and opened["active_tab_id"] == blank
        assert names() == ["a.pdf", "c.pdf", "b.pdf"]

        # A normal document is never replaced.
        post("doc/open", path=str(paths["d"]), new_tab=True, replace_blank=True)
        assert names() == ["a.pdf", "c.pdf", "b.pdf", "d.pdf"]

        # Neither is a sheet that was changed, even if the change was undone.
        post("doc/new")
        post("doc/insert_blank", at_index=1)
        post("doc/undo")
        post("doc/open", path=str(paths["e"]), new_tab=True, replace_blank=True)
        assert names()[-2:] == ["未命名文件.pdf", "e.pdf"]

        # Files opened from Explorer replace the sheet only while the window reports it as unused.
        sheet = post("doc/new")["active_tab_id"]
        seq = (state.last_event or {}).get("seq", 0)
        _req(f"{base}/api/state?since={seq}&blank=", token=state.token)
        assert not state.open_external_file(str(paths["f"])).get("replaced_blank")
        state.switch_tab(sheet)
        _req(f"{base}/api/state?since={seq}&blank={sheet}", token=state.token)
        assert state.open_external_file(str(paths["g"]))["replaced_blank"]
        assert "g.pdf" in names() and state.active_tab_id == sheet
    finally:
        server.stop()


@pytest.mark.parametrize("tool,options", [
    ("ocr", {"preview_only": True}),
    ("mono", {"mode": "bw"}),
    ("mono", {"mode": "gray"}),
    ("compress", {"level": "balanced", "preview_only": True}),
    ("compress", {"level": "extreme", "rasterize_pages": True, "preview_only": True}),
    ("to_images", {"preview_only": True}),
])
def test_stopping_a_tool_changes_nothing(tmp_path: Path, monkeypatch, tool, options):
    """Stopped in the middle of a document, every tool leaves the file, the open document and the disk as they were."""
    source = tmp_path / "source.pdf"
    source.write_bytes(_make_pdf_bytes(6))
    original = source.read_bytes()
    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")

    def post(route, **payload):
        return json.loads(_req(f"{base}/api/{route}", token=state.token, payload=payload)[1])

    monkeypatch.setattr("foldpdf.editor_ops._ocr_lines", lambda image: [])
    seen = []

    class Watched(dict):
        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            seen.append(value)
            if stop and value[0] >= 0.3:
                post("tool_cancel", id=key)

    state.tool_progress = Watched()
    try:
        state.open_in_new_tab(source)
        revision, tabs = state.session.revision, state.get_tabs_state()
        files = sorted(p.name for p in state.export_dir.rglob("*"))
        stop = True
        with pytest.raises(urllib.error.HTTPError) as failure:
            post(f"tools/{tool}", progress_id="job-1", **options)
        answer = json.loads(failure.value.read())
        assert answer["code"] == "CANCELLED" and "沒有變更" in answer["error"]
        assert 0.3 <= seen[-1][0] < 1 and seen[-1][1] == 6
        assert source.read_bytes() == original
        assert state.session.revision == revision and state.get_tabs_state() == tabs
        assert sorted(p.name for p in state.export_dir.rglob("*")) == files
        assert not state.tool_progress

        # The next run is not affected by the stopped one.
        stop = False
        assert "summary" in post(f"tools/{tool}", progress_id="job-2", **options)
        assert source.read_bytes() == original
    finally:
        server.stop()


def test_refused_request_is_answered_in_full():
    """Closing before the body was read reset the connection, and the answer could be lost with it."""
    import socket
    import time
    from urllib.parse import urlparse

    server = FoldPDFServer()
    address = urlparse(server.start())
    try:
        body = b'{"mode": "dark"}' * 2500
        with socket.create_connection((address.hostname, address.port), timeout=5) as client:
            client.sendall(b"POST /api/doc/undo HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\nX-FoldPDF-Token: wrong\r\n"
                           b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            time.sleep(0.4)  # Let the server close first.
            answer = b""
            while part := client.recv(4096):
                answer += part
        assert b" 401 " in answer.split(b"\r\n")[0] and "無效的存取憑證".encode() in answer
    finally:
        server.stop()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_capture_takes_the_area_that_is_shown(tmp_path: Path, monkeypatch, rotation):
    """Also on a turned page, with unsaved edits, and at the edges of the page."""
    import io

    from PIL import Image

    from foldpdf import editor_ops

    source = tmp_path / "page.pdf"
    canvas = rl_canvas.Canvas(str(source), pagesize=(400, 600))
    for color, x, y in (((1, 0, 0), 0, 300), ((0, 1, 0), 200, 300), ((0, 0, 1), 0, 0), ((1, 1, 0), 200, 0)):
        canvas.setFillColorRGB(*color)
        canvas.rect(x, y, 200, 300, stroke=0, fill=1)
    canvas.showPage()
    canvas.save()
    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")
    try:
        state.open_in_new_tab(source)
        session = state.session
        if rotation:
            session.rotate_pages([session.pages[0]["uid"]], rotation)
        doc = session.get_state()
        uid, revision = doc["pages"][0]["uid"], session.revision
        shown = Image.open(io.BytesIO(session.render_page(uid, 2))).convert("RGB")

        def capture(area, **more):
            payload = {"action": "copy", "uid": uid, "revision": revision, "density": 2, **dict(zip(("nx", "ny", "nw", "nh"), area)), **more}
            request = urllib.request.Request(base + "/api/doc/page/capture", method="POST", data=json.dumps(payload).encode(),
                                             headers={"Content-Type": "application/json", "X-FoldPDF-Token": state.token})
            with urllib.request.urlopen(request) as answer:
                return Image.open(io.BytesIO(answer.read())).convert("RGB")

        for area in ((0, 0, .5, .5), (.5, 0, .5, .5), (0, .5, .5, .5), (.5, .5, .5, .5), (.4, .1, .3, .2), (0, 0, 1, 1)):
            picture = capture(area)
            assert abs(picture.width / picture.height - area[2] * shown.width / (area[3] * shown.height)) < 0.02
            for u, v in ((.03, .03), (.97, .03), (.03, .97), (.97, .97), (.6, .6)):
                at = (int((area[0] + u * area[2]) * shown.width), int((area[1] + v * area[3]) * shown.height))
                assert picture.getpixel((int(u * picture.width), int(v * picture.height))) == shown.getpixel(at), (area, u, v)

        edit = {"type": "rect", "page_index": 0, "nx": .1, "ny": .1, "nw": .2, "nh": .2, "color": "#000000", "stroke_width": 8, "opacity": 1}
        with_edit, without = capture((.05, .05, .3, .3), annotations=[edit]), capture((.05, .05, .3, .3), annotations=[{**edit, "page_index": 4}])
        assert (0, 0, 0) in {c for _, c in with_edit.getcolors(1 << 20)} and (0, 0, 0) not in {c for _, c in without.getcolors(1 << 20)}
        assert session.revision == revision

        # The menu asks the server for the picture on the clipboard. Elsewhere than on Windows the page reads it.
        monkeypatch.setattr("foldpdf.server.clipboard_picture", lambda: None)
        assert json.loads(_req(base + "/api/clipboard/picture", state.token, {})[1]) == {"empty": False}
        monkeypatch.setattr("foldpdf.server.clipboard_picture", lambda: b"")
        assert json.loads(_req(base + "/api/clipboard/picture", state.token, {})[1]) == {"empty": True}

        for bad in ({"nw": 0}, {"nx": .9}, {"revision": revision + 1}, {"uid": "gone"}, {"action": "other"}, {"nx": "0"}):
            with pytest.raises(urllib.error.HTTPError) as error:
                capture((.2, .2, .3, .3), **bad)
            assert error.value.code == 400

        # Side by side stays on one line, columns are kept apart, and the order is from top to bottom.
        monkeypatch.setattr(editor_ops, "upright_text_blocks", lambda image, width, height: (0, [
            {"nx": .6, "ny": .5, "nw": .1, "nh": .1, "text": "12"}, {"nx": .1, "ny": .51, "nw": .1, "nh": .1, "text": "item"},
            {"nx": .25, "ny": .1, "nw": .1, "nh": .1, "text": "world"}, {"nx": .1, "ny": .1, "nw": .12, "nh": .1, "text": "hello"}]))
        assert editor_ops.image_text(Image.new("RGB", (400, 400))) == "hello world\nitem\t12"
    finally:
        server.stop()


def test_windows_clipboard_picture(tmp_path: Path, monkeypatch):
    import io

    from PIL import Image, ImageGrab

    from foldpdf import server as module

    monkeypatch.setattr(module.sys, "platform", "win32")
    Image.new("RGB", (30, 20), "red").save(tmp_path / "copied.jpg")
    for found, size in ((Image.new("RGBA", (40, 10)), (40, 10)), ([str(tmp_path / "copied.jpg")], (30, 20)), ([str(tmp_path / "a.txt")], None), (None, None)):
        monkeypatch.setattr(ImageGrab, "grabclipboard", lambda found=found: found)
        data = module.clipboard_picture()
        assert (Image.open(io.BytesIO(data)).size if data else None) == size and data is not None

    def busy():
        raise OSError("clipboard in use")

    monkeypatch.setattr(ImageGrab, "grabclipboard", busy)
    with pytest.raises(module.PDFEngineError, match="剪貼簿"):
        module.clipboard_picture()


def test_split_into_separate_files_without_a_zip(tmp_path: Path):
    import io

    import pikepdf

    source, out = tmp_path / "report.pdf", tmp_path / "out"
    out.mkdir()
    source.write_bytes(_make_pdf_bytes(5))
    state = FoldPDFAppState()
    state.open_in_new_tab(source)
    server = FoldPDFServer(port=0, app_state=state)
    base = server.start().rstrip("/")
    split = lambda **body: json.loads(_req(base + "/api/tools/split", state.token, {"every_n": 2, "separate": True, **body})[1])
    names = ["report_第1-2頁.pdf", "report_第3-4頁.pdf", "report_第5頁.pdf"]
    pages = lambda data: len(pikepdf.open(io.BytesIO(data)).pages)
    try:
        # A browser gets each file as a download of its own.
        result = split()
        assert result["summary"]["files"] == names and [d["filename"] for d in result["downloads"]] == names
        assert [pages(_req(base + d["download_url"])[1]) for d in result["downloads"]] == [2, 2, 1]
        state.DOWNLOAD_LIMIT = 4
        with pytest.raises(urllib.error.HTTPError) as error:
            split()
        assert "ZIP" in json.loads(error.value.read())["error"]

        # The program asks for a place and makes a folder there. Nothing that exists is replaced.
        exports = set(state.export_dir.iterdir())
        state.native_dialogs["open_folder"] = lambda: ""
        assert split() == {"cancelled": True}
        assert not list(out.iterdir())
        state.native_dialogs["open_folder"] = lambda: str(out)
        for folder in ("report_拆分結果", "report_拆分結果 (2)"):
            result = split()
            assert Path(result["saved_path"]) == out / folder and "downloads" not in result
            assert sorted(p.name for p in (out / folder).iterdir()) == names
            assert [pages((out / folder / name).read_bytes()) for name in names] == [2, 2, 1]
        # The folder can have a name of its own, or none is made. Only the pages asked for are split.
        result = split(folder_name=' a/b: "x". ')
        assert Path(result["saved_path"]) == out / "a_b_ _x_"
        plain = tmp_path / "plain"
        plain.mkdir()
        (plain / names[0]).write_text("mine")
        state.native_dialogs["open_folder"] = lambda: str(plain)
        assert Path(split(new_folder=False)["saved_path"]) == plain
        assert (plain / names[0]).read_text() == "mine"
        assert sorted(p.name for p in plain.iterdir()) == sorted([*names, "report_第1-2頁 (2).pdf"])
        result = split(ranges="1, 3-5", folder_name="some")
        assert result["summary"]["files"] == ["report_第1+3頁.pdf", "report_第4-5頁.pdf"]
        with pytest.raises(urllib.error.HTTPError):
            split(ranges="9")
        state.native_dialogs["open_folder"] = lambda: pytest.fail("asked for a place first")
        with pytest.raises(urllib.error.HTTPError):
            split(every_n=0)
        state.native_dialogs["open_folder"] = lambda: str(tmp_path / "gone")
        with pytest.raises(urllib.error.HTTPError):
            split()
        assert set(state.export_dir.iterdir()) == exports and not state.session.dirty
    finally:
        server.stop()


def test_rotated_and_cropped_pages_can_be_resized(tmp_path):
    """A page with /Rotate could not be put on another paper size at all."""
    import io

    import numpy as np
    import pikepdf
    from PIL import Image

    from foldpdf.pdf_engine import normalize_page_sizes, render_page_png

    canvas = rl_canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(400, 600))
    for _ in range(4):
        canvas.rect(40, 500, 60, 60, fill=1, stroke=0)  # At the top left of the upright page
        canvas.showPage()
    canvas.save()
    with pikepdf.open(tmp_path / "a.pdf") as pdf:
        for page, turn in zip(pdf.pages, (0, 90, 180, 270)):
            page.Rotate = turn
        pdf.save(tmp_path / "turned.pdf")
    result = normalize_page_sizes(tmp_path / "turned.pdf", tmp_path / "out.pdf", target_size="a4")
    assert result["affected_pages"] == 4
    for index, corner in enumerate(((0, 0), (0, 1), (1, 1), (1, 0))):
        image = np.asarray(Image.open(io.BytesIO(render_page_png(tmp_path / "out.pdf", index, scale=.5))).convert("L"))
        assert (image.shape[1] > image.shape[0]) is (index % 2 == 1)
        y, x = (np.argwhere(image < 100).mean(axis=0) / image.shape > .5).astype(int)
        assert (y, x) == corner, index
