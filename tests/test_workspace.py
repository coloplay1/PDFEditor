"""Real PDF, disk and HTTP regressions for the local workspace."""
import base64
import json
import threading
import urllib.request
from pathlib import Path
from unittest.mock import patch

from reportlab.pdfgen.canvas import Canvas

from foldpdf.pdf_engine import inspect_pdf, PDFEngineError
from foldpdf.server import FoldPDFServer, FoldPDFAppState
from foldpdf.session import DocumentSession
from foldpdf.workspace import Workspace


def pdf(path, count):
    c = Canvas(str(path), pagesize=(400, 600))
    for n in range(count):
        c.drawString(54, 512, f"Original page {n+1}")
        c.showPage()
    c.save()
    return path


def test_long_pdf_page_targets(tmp_path: Path):
    session = DocumentSession()
    try:
        doc = session.open_path(pdf(tmp_path / "long.pdf", 174))
        pages = doc["pages"]
        page = pages[146]["uid"]
        for angle in (90, 180, 270, 0):
            rotated = session.rotate_pages([page])
            assert rotated["pages"][146]["rotation"] == angle
            assert rotated["pages"][1]["rotation"] == 0
        session.undo()
        try:
            session.rotate_pages([page, "gone"])
        except PDFEngineError:
            pass
        else:
            raise AssertionError("Partially stale page selections must not rotate anything")
        assert session.redo()["pages"] == pages
        session.rotate_pages([page, pages[147]["uid"]], 270)
        session.insert_blank_page(at_index=146)
        out = session.insert_path(pdf(tmp_path / "new.pdf", 2), at_index=148)
        assert out["pages"][146]["is_blank"]
        assert out["pages"][147]["uid"] == page
        assert out["pages"][150]["uid"] == pages[147]["uid"]
        target = tmp_path / "out.pdf"
        session.export_assembled_pdf(target)
        result = inspect_pdf(target)
        assert result["page_count"] == 177
        assert [i+1 for i, p in enumerate(result["pages"]) if p["rotation"] == 270] == [148, 151]
    finally:
        session.close()


def test_local_preferences_and_signatures(tmp_path: Path):
    ws = Workspace(tmp_path)
    ws.preferences({"order": ["split", "merge", "split"], "favorites": ["split"], "compact": False,
                    "hidden": ["ocr"], "skipClose": True, "motion": True, "drawerWidth": 444})
    ws.remember(tmp_path / "first.pdf")
    ws.update_recent("pin", ws.recent[0]["id"])
    for i in range(15):
        ws.remember(tmp_path / f"{i}.pdf")
    url = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
    sig = ws.signature(dict(action="add", dataUrl=url))[0]
    ws.signature(dict(action="rename", id=sig["id"], name="簽名"))
    again = Workspace(tmp_path)
    assert again.prefs == ws.prefs
    assert again.prefs["order"] == ["split", "merge"]
    assert again.recent[0]["pinned"] and len(again.recent) == 13
    assert again.signatures[0]["name"] == "簽名"
    again.signature(dict(action="delete", id=sig["id"]))
    again.preferences({"remember": False})
    again.remember(tmp_path / "another.pdf")
    assert not Workspace(tmp_path).recent
    assert not Workspace(tmp_path).signatures


def post(server, route, **body):
    req = urllib.request.Request(server.url + "api/" + route, json.dumps(body).encode(),
                                 headers={"X-FoldPDF-Token": server.app_state.token,
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as result:
        return json.load(result)


def test_restart_recovery_and_cleanup(tmp_path: Path):
    with patch("foldpdf.server.get_runtime_dir", return_value=tmp_path):
        source = pdf(tmp_path / "source.pdf", 3)
        first = FoldPDFServer()
        first.start()
        try:
            data = post(first, "doc/open", path=str(source), new_tab=True)
            tab = data["active_tab_id"]
            uid = data["document"]["pages"][1]["uid"]
            draft = {"type": "text", "page_index": 1, "text": "編輯中", "id": "one"}
            prev = data["document"]["revision"]
            data = post(first, "doc/rotate", uids=[uid], delta=90)
            assert post(first, "workspace/checkpoint", tab_id=tab, revision=prev)["status"] == "stale"
            res = post(first, "workspace/checkpoint", tab_id=tab, revision=data["document"]["revision"],
                       drafts=[draft], redactions=[{"page_index": 2}], current=uid)
            assert res["status"] == "saved"
            assert not post(first, "workspace/recoveries")["recoveries"]
            reopened = post(first, "doc/open", path=str(source), new_tab=True)
            assert reopened["active_tab_id"] == tab and reopened["document"]["already_open"] is True
            source2 = pdf(tmp_path / "source2.pdf", 2)
            second = post(first, "doc/open", path=str(source2), new_tab=True)
            post(first, "workspace/checkpoint", tab_id=second["active_tab_id"],
                 revision=second["document"]["revision"], drafts=[draft])
            assert len(list((tmp_path / "recovery").glob("*/state.json"))) == 2
            post(first, "tabs/close", tab_id=second["active_tab_id"])
        finally:
            first.stop()
        source.unlink()
        new = FoldPDFServer()
        new.start()
        try:
            entries = post(new, "workspace/recoveries")["recoveries"]
            assert len(entries) == 1
            result = post(new, "workspace/recover", id=entries[0]["id"])
            assert result["document"]["pages"][1]["rotation"] == 90
            assert result["edits"] == {"drafts": [draft], "redactions": [{"page_index": 2}], "current": uid}
            assert new.app_state.session.render_page(uid, 0.5).startswith(b"\x89PNG")
            post(new, "doc/save", target_path=str(tmp_path / "restored.pdf"))
            assert not list((tmp_path / "recovery").iterdir())
        finally:
            new.stop()


def test_private_and_opt_out(tmp_path: Path):
    ws = Workspace(tmp_path)
    session = DocumentSession()
    try:
        session.insert_blank_page()
        body = {"revision": session.revision}
        assert ws.checkpoint(session, body) == "saved"
        ws.preferences({"recovery": False})
        assert not ws.active and not Workspace(tmp_path).available()
        session.private_source = True
        ws.preferences({"recovery": True})
        assert ws.checkpoint(session, body) == "private"
        assert not Workspace(tmp_path).available()
    finally:
        session.close()


def test_exit_guard(tmp_path: Path):
    with patch("foldpdf.server.get_runtime_dir", return_value=tmp_path):
        state = FoldPDFAppState()
        destroyed = threading.Event()
        state.destroy_window = destroyed.set
        server = FoldPDFServer(app_state=state)
        server.start()
        try:
            state.session.insert_blank_page()
            state.open_in_new_tab(pdf(tmp_path / "two.pdf", 2))
            state.close_requested.set()
            post(server, "workspace/exit", cancel=True)
            assert not state.close_requested.is_set() and not state.exit_allowed.is_set()
            tabs = state.get_tabs_state()
            for values in (dict(tabs=tabs), dict(tabs=tabs[:1], discard=True)):
                try:
                    post(server, "workspace/exit", **values)
                except urllib.error.HTTPError as exc:
                    assert exc.code == 400
                else:
                    raise AssertionError("Stale tabs or unsaved changes should prevent exit")
            assert not destroyed.is_set()
            post(server, "workspace/exit", tabs=tabs, discard=True)
            assert destroyed.wait(2) and state.exit_allowed.is_set()
        finally:
            server.stop()


def test_native_window_close_handshake(tmp_path: Path):
    from types import SimpleNamespace
    from foldpdf.main import _launch_desktop_window

    class Closing:
        def __iadd__(self, callback):
            self.callback = callback
            return self

    event = Closing()
    win = SimpleNamespace(events=SimpleNamespace(closing=event, loaded=Closing(), closed=Closing(), shown=Closing(), before_show=Closing()), destroy=lambda: None)
    webview = SimpleNamespace(create_window=lambda *a, **k: win, start=lambda **k: None)
    with patch("foldpdf.server.get_runtime_dir", return_value=tmp_path), patch.dict("sys.modules", webview=webview):
        app = FoldPDFAppState()
        try:
            assert _launch_desktop_window("http://127.0.0.1/", app)
            app.last_heartbeat = 1.0
            assert not event.callback() and app.close_requested.is_set()
            app.exit_allowed.set()
            assert event.callback()
        finally:
            app.close()


def test_file_commands_and_destination_guard(tmp_path: Path):
    with patch("foldpdf.server.get_runtime_dir", return_value=tmp_path):
        source = pdf(tmp_path / "source.pdf", 2)
        original = source.read_bytes()
        dest, other = tmp_path / "dest.pdf", tmp_path / "other.pdf"
        answers = iter(["", str(dest), "", str(other)])
        server = FoldPDFServer()
        app = server.app_state
        app.native_dialogs["save_file"] = lambda name: next(answers)
        server.start()
        try:
            post(server, "doc/open", path=str(source))
            opts = dict(use_dialog=True, reuse_destination=True)
            assert post(server, "doc/save", **opts)["cancelled"]
            assert post(server, "doc/save", **opts)["saved_path"] == str(dest)
            post(server, "doc/insert_blank")
            assert post(server, "doc/save", **opts)["saved_path"] == str(dest)
            assert inspect_pdf(dest)["page_count"] == 3
            dest.write_bytes(b"external change")
            assert post(server, "doc/save", **opts)["cancelled"]
            assert dest.read_bytes() == b"external change"
            assert post(server, "doc/save", use_dialog=True)["saved_path"] == str(other)
            assert source.read_bytes() == original
            new = post(server, "doc/new")
            assert len(new["tabs"]) == 2 and not new["document"]["dirty"]
            assert not new["document"]["can_undo"]
            revision = new["document"]["revision"]
            assert app.workspace.checkpoint(app.session, {"revision": revision}) == "clean"
            new = post(server, "doc/insert_blank")
            assert new["document"]["dirty"]
            import pytest
            with pytest.raises(urllib.error.HTTPError) as exc:
                post(server, "tabs/close", tab_id=new["active_tab_id"], clean_revision=revision)
            assert exc.value.code == 400 and len(app.session.pages) == 2
            for args in (dict(tabs=[], discard=True), dict(tabs=new["tabs"])):
                try:
                    post(server, "tabs/close_all", **args)
                except urllib.error.HTTPError as exc:
                    assert exc.code == 400
                else:
                    raise AssertionError("Must confirm outstanding changes and current tabs")
            closed = post(server, "tabs/close_all", tabs=new["tabs"], discard=True)
            assert not closed["document"]["has_document"]
            assert not app.exit_allowed.is_set()
        finally:
            server.stop()


def test_print_snapshot_isolation(tmp_path: Path):
    with patch("foldpdf.server.get_runtime_dir", return_value=tmp_path):
        server = FoldPDFServer()
        app = server.app_state
        server.start()
        try:
            data = post(server, "doc/open", path=str(pdf(tmp_path / "report.pdf", 4)))
            doc = data["document"]
            opts = dict(expected_tab_id=data["active_tab_id"], revision=doc["revision"],
                        annotations=[dict(type="highlight", page_index=2, nx=.1, ny=.1, nw=.6, nh=.15)])
            job = post(server, "doc/print_preview", **opts)["id"]
            plain = post(server, "doc/print_preview", **{**opts, "annotations": []})["id"]
            assert app.session.get_state() == doc
            assert app.prints.image(job, 3, True) != app.prints.image(plain, 3, True)
            post(server, "doc/new")
            query = f"?token={app.token}&job={job}"
            with urllib.request.urlopen(server.url + "api/doc/print_view" + query + "&pages=3,1,3&paper=letter") as r:
                html = r.read().decode()
                assert html.count("<img ") == 2 and html.index("第 3 頁") < html.index("第 1 頁")
                assert "612pt 792pt" in html and "window.print()" in html
            with urllib.request.urlopen(server.url + "api/doc/print_image" + query + "&page=3&preview=1") as r:
                assert r.read().startswith(b"\x89PNG")
            for ident in [plain, job]:
                path = app.prints.get(ident)[0]
                post(server, "doc/print_release", job=ident)
                assert not path.exists()
        finally:
            server.stop()


def test_update_discard_rejects_stale_tabs_and_preserves_draft_if_launch_fails():
    from foldpdf.updates import UpdateError
    import pytest
    server = FoldPDFServer()
    state = server.app_state
    state.destroy_window = threading.Event().set
    server.start()
    try:
        state.session.insert_blank_page()
        tabs = state.get_tabs_state()
        state.session.insert_blank_page()
        assert state.workspace.checkpoint(state.session, {"revision": state.session.revision}) == "saved"
        folder = state.workspace.backups / state.session.recovery_id
        with patch.object(state.updates, "request", side_effect=UpdateError("failed")) as apply:
            for stale, discard in [(tabs, True), (state.get_tabs_state(), False), (state.get_tabs_state(), "true")]:
                with pytest.raises(urllib.error.HTTPError) as exc:
                    post(server, "workspace/exit", tabs=stale, discard=discard, update="id")
                assert exc.value.code == 400
            apply.assert_not_called()
            with pytest.raises(urllib.error.HTTPError) as exc:
                post(server, "workspace/exit", tabs=state.get_tabs_state(), discard=True, update="id")
            assert exc.value.code == 400
            apply.assert_called_once_with("apply", "id", True)
        assert folder.exists() and state.session.dirty and not state.exit_allowed.is_set()
    finally:
        server.stop()


def test_reading_position_and_tab_order(tmp_path):
    import pytest
    from urllib.error import HTTPError
    with patch("foldpdf.server.get_runtime_dir", return_value=tmp_path):
        source = pdf(tmp_path / "read.pdf", 3)
        server = FoldPDFServer()
        server.start()
        try:
            data = post(server, "doc/open", path=str(source), new_tab=True)
            tab = data["active_tab_id"]
            page = data["document"]["pages"][2]
            post(server, "workspace/position", tab_id=tab, page=3, uid=page["uid"])
            post(server, "workspace/position", tab_id=tab, page=1, uid=page["uid"])
            assert Workspace(tmp_path).reading_page(source) == 3
            other = post(server, "doc/new")["active_tab_id"]
            with pytest.raises(HTTPError):
                post(server, "tabs/reorder", order=[tab, tab])
            result = post(server, "tabs/reorder", order=[other, tab])
            assert result["active_tab_id"] == other
            assert [t["tab_id"] for t in result["tabs"]] == [other, tab]
        finally:
            server.stop()
        again = FoldPDFServer()
        again.start()
        try:
            assert again.app_state.open_in_new_tab(source)["resume_page"] == 3
            again.app_state.workspace.update_recent("clear")
            again.app_state.workspace.reading_page(source, 2)
            assert not Workspace(tmp_path).recent
            assert again.app_state.open_in_new_tab(source)["resume_page"] == 1
            again.app_state.workspace.preferences({"remember": False})
            again.app_state.workspace.reading_page(source, 3)
            assert not Workspace(tmp_path).recent
        finally:
            again.stop()


def test_reader_search_uses_visible_order_and_rotation(tmp_path):
    import pytest
    from urllib.error import HTTPError
    from foldpdf.editor_ops import reader_text, extract_page_text_blocks

    source = tmp_path / "rotated.pdf"
    c = Canvas(str(source), pagesize=(400, 600))
    c.setFont("Helvetica-BoldOblique", 18)
    c.setFillColorRGB(.2, .4, .6)
    c.drawString(40, 510, "Find me")
    c.showPage()
    c.drawString(40, 510, "Find deleted")
    c.showPage()
    hidden = c.beginText(40, 510)
    hidden.setTextRenderMode(3)
    hidden.textLine("Find hidden")
    c.drawText(hidden)
    c.save()
    style = extract_page_text_blocks(source, 0)["blocks"][0]
    assert style["bold"] and style["italic"] and style["ink_color"] == "#336699"
    assert style["font_size"] == 18 and "Helvetica" in style["font_name"]
    assert "ink_color" not in extract_page_text_blocks(source, 2)["blocks"][0]
    with patch("foldpdf.server.get_runtime_dir", return_value=tmp_path):
        server = FoldPDFServer()
        server.start()
        try:
            state = server.app_state
            pages = state.open_in_new_tab(source)["pages"]
            session = state.session
            session.delete_pages([pages[1]["uid"]])
            session.reorder_pages([pages[2]["uid"], pages[0]["uid"]])
            session.insert_blank_page(at_index=1)
            for angle in (0, 90, 180, 270):
                if angle:
                    session.rotate_pages([pages[0]["uid"]])
                assert reader_text(source, 0, None, angle)["rotation"] == angle
                result = post(server, "doc/find", expected_tab_id=state.active_tab_id,
                              revision=session.revision, query="find")
                assert [m["page_index"] for m in result["matches"]] == [0, 2]
                hit = result["matches"][1]
                if angle == 0:
                    x, y, w, h = (hit[k] for k in ("nx", "ny", "nw", "nh"))
                else:
                    x, y, w, h = 1-y-h, x, h, w
                    assert [hit[k] for k in ("nx", "ny", "nw", "nh")] == pytest.approx([x, y, w, h])
            with pytest.raises(HTTPError):
                post(server, "doc/find", revision=-1, query="Find")
            assert not list(state.export_dir.glob("*.pdf"))
        finally:
            server.stop()


def test_cross_tab_copy_is_independent_and_undoable(tmp_path):
    from urllib.error import HTTPError
    import pytest
    from foldpdf.editor_ops import extract_page_text_blocks

    server = FoldPDFServer()
    server.start()
    try:
        app = server.app_state
        app.open_in_new_tab(pdf(tmp_path / "dest.pdf", 1))
        target_id = app.active_tab_id
        target = app.session
        app.open_in_new_tab(pdf(tmp_path / "source.pdf", 3))
        source_id = app.active_tab_id
        source = app.session
        source.insert_blank_page(at_index=1)
        source.rotate_pages([source.pages[3]["uid"]])
        source.private_source = True
        uids = [source.pages[i]["uid"] for i in (3, 1, 0)]
        kwargs = dict(expected_tab_id=source_id, revision=source.revision,
                      target_tab_id=target_id, target_revision=target.revision)
        for bad in ([uids[0], uids[0]], ["gone"], []):
            with pytest.raises(HTTPError):
                post(server, "tabs/copy_pages", uids=bad, **kwargs)
        with pytest.raises(HTTPError):
            post(server, "tabs/copy_pages", uids=uids, **dict(kwargs, target_revision=-1))
        assert len(target.pages) == 1 and not target.dirty
        # At a chosen place the document in use stays the same.
        for bad in (-1, 2, "0", True):
            with pytest.raises(HTTPError):
                post(server, "tabs/copy_pages", uids=uids, at_index=bad, **kwargs)
        assert len(target.pages) == 1 and not target.dirty
        old = target.pages[0]["uid"]
        reply = post(server, "tabs/copy_pages", uids=uids, at_index=0, **kwargs)
        assert (reply["first"], reply["copied"], reply["active_tab_id"]) == (0, 3, source_id)
        assert [p["uid"] for p in reply["document"]["pages"]].index(old) == 3 and app.session is source
        target.undo()
        assert [p["uid"] for p in target.pages] == [old] and len(source.pages) == 4
        kwargs["target_revision"] = target.revision
        reply = post(server, "tabs/copy_pages", uids=uids, **kwargs)
        assert reply["active_tab_id"] == target_id
        assert reply["first"] == 1 and reply["copied"] == 3
        assert len(source.pages) == 4 and target.private_source
        app.close_tab(source_id)
        out = tmp_path / "copy.pdf"
        target.export_assembled_pdf(out)
        assert "Original page 1" in extract_page_text_blocks(out, 1)["blocks"][0]["text"]
        assert not extract_page_text_blocks(out, 2)["blocks"]
        assert inspect_pdf(out)["pages"][3]["rotation"] == 90
        assert target.undo()["page_count"] == 1
        assert target.redo()["page_count"] == 4
    finally:
        server.stop()


def test_named_stamps_and_reading_view(tmp_path):
    import pytest

    ws = Workspace(tmp_path)
    source = pdf(tmp_path / "read.pdf", 3)
    ws.remember(source)
    view = dict(mode="custom", zoom=1.75, x=.4, y=.6)
    ws.reading_page(source, 2, view)
    assert Workspace(tmp_path).reading_view(source) == view
    ws.reading_page(source, 2, dict(view, zoom=float("nan")))
    assert ws.reading_view(source) == view
    ws.reading_page(source, 2, dict(view, zoom=.3))
    assert ws.reading_view(source)["zoom"] == .3
    ws.reading_page(source, 2, dict(view, x=.8))
    assert Workspace(tmp_path).reading_view(source)["x"] == .8
    ws.preferences({"remember": False})
    ws.reading_page(source, 2, view)
    assert Workspace(tmp_path).reading_view(source) is None
    assert not ws.recent

    form = dict(action="add", text="審核", mode="custom", format="roc", date="2024-02-29",
                color="#00695f", shape="round")
    saved = ws.stamps(form)
    assert saved == Workspace(tmp_path).stamps({})
    assert len(ws.stamps(form)) == 1
    with pytest.raises(PDFEngineError):
        ws.stamps(dict(form, date="2025-02-29"))
    items = ws.stamps(dict(form, mode="today"))
    assert len(items) == 2 and not items[0]["date"]
    assert ws.stamps(dict(action="delete", id=items[1]["id"])) == items[:1]


def test_embedded_image_nested_rotation_and_bounds(tmp_path):
    import io
    import pytest
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from foldpdf.editor_ops import extract_embedded_image

    path = tmp_path / "nested.pdf"
    c = Canvas(str(path), pagesize=(400, 500))
    c.beginForm("photo")
    c.drawImage(ImageReader(Image.new("RGB", (80, 30), "red")), 0, 0, 100, 50)
    c.drawImage(ImageReader(Image.new("RGB", (42, 28), "blue")), 0, 0, 100, 50)
    c.endForm()
    c.translate(50, 400)
    c.doForm("photo")
    c.save()
    for angle, x, y in [(0, .25, .15), (90, .85, .25), (180, .75, .85), (270, .15, .75)]:
        data = extract_embedded_image(path, 0, None, angle, x, y, "png")
        with Image.open(io.BytesIO(data)) as image:
            assert image.size == (42, 28)
            assert image.getpixel((20, 10))[:3] == (0, 0, 255)
    for x, y, fmt in [(.5, .5, "png"), (.25, .15, "pdf"), (0, -1, "jpg")]:
        with pytest.raises(PDFEngineError):
            extract_embedded_image(path, 0, None, 0, x, y, fmt)


def test_blank_and_saved_undo_baseline(tmp_path):
    session = DocumentSession()
    try:
        blank = session.new_blank_document("未命名文件.pdf")
        assert not blank["dirty"] and blank["untitled"]
        assert session.insert_blank_page()["dirty"]
        assert not session.undo()["dirty"]
        assert session.redo()["dirty"]
        session.export_assembled_pdf(tmp_path / "saved.pdf", mark_clean=True)
        assert session.undo()["dirty"]
        clean = session.redo()
        assert not clean["dirty"] and not clean["untitled"]
    finally:
        session.close()


def test_ocr_does_not_replace_source_or_leave_private_backup(tmp_path):
    import pytest
    import shutil
    from urllib.error import HTTPError

    server = FoldPDFServer()
    app = server.app_state
    source = pdf(tmp_path / "original.pdf", 1)
    app.open_in_new_tab(source)
    original = app.session
    original.private_source = True
    server.start()
    try:
        def simulate_ocr(input_path, output_path, **_):
            shutil.copyfile(input_path, output_path)
            return {"ocr_pages": 1}

        with patch("foldpdf.server.ocr_pdf_to_searchable", side_effect=simulate_ocr) as recognizer:
            with pytest.raises(HTTPError):
                post(server, "tools/ocr", revision=original.revision + 1)
            recognizer.assert_not_called()
            result = post(server, "tools/ocr", revision=original.revision, preview_only=True)
            assert len(result["tabs"]) == 2 and not app.downloads
            assert not list(app.export_dir.glob("ocr_*.pdf"))
            assert app.session is not original and app.session.dirty
            assert app.session.private_source
            assert app.workspace.checkpoint(app.session, {"revision": app.session.revision}) == "private"
            assert not original.dirty and original.origin_path == str(source.resolve())
            post(server, "tabs/close", tab_id=result["active_tab_id"])
            assert app.session is original
            output = tmp_path / "copy.pdf"
            saved = post(server, "tools/ocr", preview_only=False, target_path=str(output), apply_to_session=True)
            assert saved["document"]["origin_path"] == str(output.resolve())
            assert not app.session.dirty and app.session.private_source
            assert app.session.ocr_source_path == str(source.resolve()) and app.session is not original
            assert len(saved["tabs"]) == 2
    finally:
        server.stop()


def test_moved_pages_leave_the_source_and_one_undo_restores_both(tmp_path):
    from urllib.error import HTTPError
    import pytest

    server = FoldPDFServer()
    server.start()
    try:
        app = server.app_state
        app.open_in_new_tab(pdf(tmp_path / "dest.pdf", 2))
        target_id, target = app.active_tab_id, app.session
        app.open_in_new_tab(pdf(tmp_path / "source.pdf", 3))
        source_id, source = app.active_tab_id, app.session
        before = [p["uid"] for p in source.pages], [p["uid"] for p in target.pages]
        now = lambda: ([p["uid"] for p in source.pages], [p["uid"] for p in target.pages])

        def move(uids):
            return post(server, "tabs/copy_pages", uids=uids, at_index=1, move=True, expected_tab_id=source_id,
                        revision=source.revision, target_tab_id=target_id, target_revision=target.revision)

        with pytest.raises(HTTPError):
            move(before[0])  # A document keeps at least one page.
        assert now() == before and not source.dirty and not target.dirty

        reply = move(before[0][:2])
        after = now()
        assert after[0] == before[0][2:] and len(after[1]) == 4
        assert [p["uid"] for p in reply["source_document"]["pages"]] == after[0]
        assert [e["label"] for e in (source.get_state()["history"][-1], target.get_state()["history"][-1])] == ["移出頁面", "移入頁面"]

        # The request comes from the source here. Both documents go back and forth together.
        reply = post(server, "doc/undo", linked_tabs=[source_id, target_id])
        assert now() == before and reply["other"]["tab_id"] == target_id and reply["active_tab_id"] == source_id
        assert not source.dirty and not target.dirty
        assert "other" in post(server, "doc/redo", linked_tabs=[target_id]) and now() == after

        # Not with unsaved edits in the other document, and not after a later change there.
        reply = post(server, "doc/undo", linked_tabs=[source_id])
        assert "other" not in reply and reply["left_behind"] == "dest.pdf"
        assert now() == (before[0], after[1])
        post(server, "doc/redo", linked_tabs=[])
        target.rotate_pages([target.pages[0]["uid"]])
        assert post(server, "doc/undo", linked_tabs=[target_id])["left_behind"] == "dest.pdf"
        assert now() == (before[0], after[1])
        # Any other step concerns one document.
        source.rotate_pages([source.pages[0]["uid"]])
        assert not {"other", "left_behind"} & set(post(server, "doc/undo", linked_tabs=[target_id]))
    finally:
        server.stop()


def test_the_opening_screen_goes_when_the_page_is_there(monkeypatch):
    """It is drawn by Windows, so here only when it comes and goes is checked."""
    from types import SimpleNamespace

    from foldpdf import opening

    assert opening.is_dark("dark") and not opening.is_dark("light")
    assert opening._icon().is_file()

    class Event(list):
        def __iadd__(self, callback):
            self.append(callback)
            return self

    done = []
    panel = SimpleNamespace(Dispose=lambda: done.append("disposed"))
    text = SimpleNamespace(Text="")
    native = SimpleNamespace(BeginInvoke=lambda action: action(), Refresh=lambda: done.append("drawn"),
                             Controls=SimpleNamespace(Remove=lambda part: done.append(part is panel)))
    win = SimpleNamespace(native=native, events=SimpleNamespace(before_show=Event(), shown=Event(), loaded=Event()))
    timers = []
    monkeypatch.setattr(opening, "_cover", lambda form, dark: (panel, text))
    monkeypatch.setattr(opening.threading, "Timer", lambda seconds, call, args: timers.append(lambda: call(*args)) or
                        SimpleNamespace(start=lambda: None))
    monkeypatch.setitem(__import__("sys").modules, "System", SimpleNamespace(Action=lambda call: call))
    opening.cover_until_loaded(win, False)
    for event in (win.events.before_show, win.events.shown):
        for call in event:
            call()
    timers[0]()
    assert "請稍候" in text.Text and not done
    win.events.loaded[0]()
    assert done == [True, "disposed", "drawn"]
    for later in timers:  # Too late to do anything
        later()
    win.events.loaded[0]()
    assert len(done) == 3
