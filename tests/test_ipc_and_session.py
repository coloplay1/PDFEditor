"""Tests for DocumentSession editing/undo-redo, MergeQueue folder expansion, IPC, and Office isolation."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas

from foldpdf.ipc import (
    StartupElectionLock,
    clear_instance_info,
    send_to_running_instance,
    write_instance_info,
)
from foldpdf.office_converter import OfficeConversionError, convert_office_to_pdf
from foldpdf.pdf_engine import inspect_pdf
from foldpdf.server import FoldPDFAppState, FoldPDFServer
from foldpdf.session import DocumentSession, MergeQueue


def _make_pdf(path: Path, pages: int = 2) -> Path:
    c = rl_canvas.Canvas(str(path), pagesize=A4)
    for i in range(pages):
        c.drawString(72, 750, f"{path.name} p{i + 1}")
        c.showPage()
    c.save()
    return path


def test_document_session_editing_and_undo_redo(tmp_path: Path):
    p1 = _make_pdf(tmp_path / "base.pdf", pages=3)
    p2 = _make_pdf(tmp_path / "extra.pdf", pages=1)
    session = DocumentSession(work_dir=tmp_path / "work")
    try:
        st = session.open_path(p1)
        assert st["page_count"] == 3
        uids = [p["uid"] for p in st["pages"]]

        # Reorder: move last page to front
        st = session.reorder_pages([uids[2], uids[0], uids[1]])
        assert [p["uid"] for p in st["pages"]] == [uids[2], uids[0], uids[1]]

        # Rotate first page 90 degrees
        st = session.rotate_pages([uids[2]], 90)
        assert st["pages"][0]["rotation"] == 90

        # Insert blank page at index 1
        st = session.insert_blank_page(at_index=1)
        assert st["page_count"] == 4
        assert st["pages"][1]["is_blank"] is True

        # Insert extra PDF at end
        st = session.insert_path(p2)
        assert st["page_count"] == 5

        # Delete blank page
        blank_uid = st["pages"][1]["uid"]
        st = session.delete_pages([blank_uid])
        assert st["page_count"] == 4

        # Undo restores blank page; redo removes it again
        st = session.undo()
        assert st["page_count"] == 5
        st = session.redo()
        assert st["page_count"] == 4

        # Export assembled PDF and verify geometry/rotation
        out_pdf = tmp_path / "assembled.pdf"
        session.export_assembled_pdf(out_pdf, mark_clean=True)
        info = inspect_pdf(out_pdf)
        assert info["page_count"] == 4
        assert info["pages"][0]["rotation"] == 90
    finally:
        session.close()


def test_merge_queue_folder_expansion_and_natural_sort(tmp_path: Path):
    folder = tmp_path / "batch_folder"
    folder.mkdir()
    _make_pdf(folder / "doc10.pdf", pages=1)
    _make_pdf(folder / "doc2.pdf", pages=2)
    Image.new("RGB", (300, 200), (10, 120, 220)).save(folder / "doc1.png")
    (folder / "ignore_me.txt").write_text("not supported", encoding="utf-8")

    q = MergeQueue(staging_dir=tmp_path / "q")
    try:
        st = q.add_paths([folder])
        names = [it["name"] for it in st["items"]]
        assert names == ["doc1.png", "doc2.pdf", "doc10.pdf"]

        # Reverse sort
        st = q.sort_items(by="name", reverse=True)
        assert [it["name"] for it in st["items"]] == ["doc10.pdf", "doc2.pdf", "doc1.png"]
    finally:
        q.close()


def test_single_instance_ipc_coalescing(tmp_path: Path):
    f1 = _make_pdf(tmp_path / "a.pdf", pages=1)
    f2 = _make_pdf(tmp_path / "b.pdf", pages=1)
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()

    lock = StartupElectionLock(runtime_dir=runtime_dir)
    assert lock.acquire() is True
    # Second contender cannot grab election lock while held
    lock2 = StartupElectionLock(runtime_dir=runtime_dir)
    assert lock2.acquire() is False
    lock.release()

    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    server.start()
    try:
        write_instance_info(server.port, state.token, runtime_dir=runtime_dir)
        assert send_to_running_instance("merge", [str(f1)], runtime_dir=runtime_dir) is True
        assert send_to_running_instance("merge", [str(f2)], runtime_dir=runtime_dir) is True

        q_state = state.merge_queue.get_state()
        assert q_state["count"] == 2
        assert [it["name"] for it in q_state["items"]] == ["a.pdf", "b.pdf"]
        assert state.last_event["kind"] == "merge"
    finally:
        clear_instance_info(runtime_dir=runtime_dir)
        server.stop()


def test_office_converter_rejects_missing_and_invalid_safely(tmp_path: Path):
    with pytest.raises(OfficeConversionError):
        convert_office_to_pdf(tmp_path / "missing.docx", tmp_path / "out.pdf")

    bad = tmp_path / "note.txt"
    bad.write_text("hello", encoding="utf-8")
    with pytest.raises(OfficeConversionError):
        convert_office_to_pdf(bad, tmp_path / "out.pdf")


def test_single_instance_guard_and_delayed_cold_start_forward(tmp_path: Path):
    import threading
    import time
    from foldpdf.ipc import SingleInstanceGuard, try_forward_with_retry

    runtime_dir = tmp_path / "guard_rt"
    runtime_dir.mkdir()
    f1 = _make_pdf(tmp_path / "multi1.pdf", pages=1)
    f2 = _make_pdf(tmp_path / "multi2.pdf", pages=1)

    guard1 = SingleInstanceGuard(runtime_dir=runtime_dir)
    guard2 = SingleInstanceGuard(runtime_dir=runtime_dir)
    assert guard1.acquire() is True
    assert guard2.acquire() is False

    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    try:
        # Simulate primary taking 0.45s to finish cold start before writing instance.json
        def delayed_boot():
            time.sleep(0.45)
            server.start()
            state.merge_queue.add_paths([str(f1)], from_external=True)
            write_instance_info(server.port, state.token, runtime_dir=runtime_dir)

        t = threading.Thread(target=delayed_boot, daemon=True)
        t.start()

        # Secondary process (which lost guard election) waits without prematurely bailing out
        forwarded = try_forward_with_retry(
            "merge",
            [str(f2)],
            runtime_dir=runtime_dir,
            wait_seconds=5.0,
            stop_if_no_lock=False,
        )
        t.join(timeout=5.0)
        assert forwarded is True
        q_state = state.merge_queue.get_state()
        assert q_state["count"] == 2
        assert q_state["incoming_seq"] >= 2
        assert {it["name"] for it in q_state["items"]} == {"multi1.pdf", "multi2.pdf"}
    finally:
        clear_instance_info(runtime_dir=runtime_dir)
        server.stop()
        guard1.release()

    # Once primary releases guard, a new primary can acquire it cleanly
    assert guard2.acquire() is True
    guard2.release()


def test_render_cache_limits_and_tab_release(tmp_path, monkeypatch):
    state = FoldPDFAppState()
    try:
        first = state.active_tab_id
        session = state.session
        st = session.open_path(_make_pdf(tmp_path / "one.pdf", pages=3))
        a, b, c = [page["uid"] for page in st["pages"]]
        monkeypatch.setattr(session, "MAX_RENDER_BYTES", 8)
        monkeypatch.setattr("foldpdf.session.render_page_png", lambda *args, **kw: b"png!")
        for uid in (a, b, a, c):
            assert session.render_page(uid) == b"png!"
        assert [k[0] for k in session._render_cache] == [a, c]
        monkeypatch.setattr("foldpdf.session.render_page_png", lambda *args, **kw: b"x" * 9)
        assert session.render_page(b) == b"x" * 9
        assert [k[0] for k in session._render_cache] == [a, c]
        session.insert_blank_page()
        state.open_in_new_tab(_make_pdf(tmp_path / "two.pdf"))
        assert not session._render_cache
        with monkeypatch.context() as check:
            check.setattr(session, "get_state", lambda: pytest.fail("tab list rebuilt a page plan"))
            assert [s["page_count"] for s in state.get_tabs_state()] == [4, 2]
        assert state.switch_tab(first)["can_undo"]
        assert session.undo()["page_count"] == 3

        def switch_during_render(*args, **kw):
            state.switch_tab(next(tid for tid in state.tabs if tid != first))
            return b"late"

        monkeypatch.setattr("foldpdf.session.render_page_png", switch_during_render)
        assert session.render_page(a) == b"late"
        assert not session._render_cache
    finally:
        state.close()


def test_stage_cleanup_and_failed_open_preserve_original(tmp_path):
    from foldpdf.pdf_engine import PDFEngineError

    source = _make_pdf(tmp_path / "input.pdf")
    original = source.read_bytes()
    session = DocumentSession(work_dir=tmp_path / "work")
    sentinel = session.work_dir / "keep.txt"
    sentinel.write_text("keep")
    try:
        session.open_bytes(original, "first.pdf")
        session.insert_bytes(original, "copy.pdf")
        with pytest.raises(PDFEngineError):
            session.open_bytes(b"invalid", "broken.pdf")
        assert session.get_state()["page_count"] == 4
        assert set(session.work_dir.iterdir()) == {sentinel, *session.sources.values()}
        assert session.undo()["page_count"] == 2
        assert session.redo()["page_count"] == 4
        session.open_path(source)
        assert len(session.sources) == 1
        assert set(session.work_dir.iterdir()) == {sentinel, *session.sources.values()}
        session.close_document()
        assert list(session.work_dir.iterdir()) == [sentinel]
        assert source.read_bytes() == original
    finally:
        session.close()


def test_clear_queue_only_removes_idle_uploads(tmp_path):
    queue = MergeQueue(staging_dir=tmp_path / "staging")
    original = _make_pdf(tmp_path / "staging" / "original.pdf")
    queue.add_paths([original])
    upload = queue.add_uploaded_file("copy.pdf", original.read_bytes())["items"][-1]
    copy = Path(upload["path"])
    with queue.borrow_files() as entries:
        assert len(entries) == 2
        queue.remove(upload["id"])
        queue.clear()
        assert original.exists() and copy.exists()
    assert original.exists() and not copy.exists()


def test_log_rotation_bounds(tmp_path, monkeypatch):
    import logging
    from unittest.mock import patch
    from foldpdf import main

    monkeypatch.setattr(main, "get_runtime_dir", lambda: tmp_path)
    with patch.object(logging, "basicConfig") as configure:
        path = main._setup_logging()
    handler = configure.call_args.kwargs["handlers"][0]
    try:
        assert handler.maxBytes == 2 * 1024 * 1024 and handler.backupCount == 3
        handler.maxBytes = 100
        for n in range(10):
            handler.handle(logging.makeLogRecord({"msg": str(n) + "x" * 60, "levelno": logging.INFO}))
        assert len(list(path.parent.glob("foldpdf.log*"))) == 4
        assert path.read_text().startswith("9")
    finally:
        handler.close()


def test_password_input_only_restores_the_same_ime(monkeypatch):
    from foldpdf import password_input
    windows = [12]
    calls = []
    monkeypatch.setattr(password_input, "_focused_ime", lambda root: windows[0])

    def send(handle, command, value=0):
        calls.append((handle, command, value))
        return 1 if command == 5 and handle == 12 else 0

    monkeypatch.setattr(password_input, "_ime_message", send)
    focus = password_input.PasswordInput(lambda: 100)
    focus(True)
    focus(False)
    assert calls == [(12, 5, 0), (12, 6, 0), (12, 6, 1)]
    calls.clear()
    focus(True)
    windows[0] = 13
    focus(False)
    focus(True)
    focus(False)
    assert calls == [(12, 5, 0), (12, 6, 0), (13, 5, 0)]


def test_unlocked_tab_matches_only_unchanged_source(tmp_path, monkeypatch):
    from foldpdf.pdf_engine import protect_pdf

    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: tmp_path)
    source = _make_pdf(tmp_path / "source.pdf")
    first = tmp_path / "protected.pdf"
    other = tmp_path / "folder" / first.name
    other.parent.mkdir()
    protect_pdf(source, first, user_password="alpha")
    protect_pdf(source, other, user_password="beta")
    app = FoldPDFAppState()
    try:
        assert app.open_external_file(str(first)) is None
        app.open_in_new_tab(first, password="alpha")
        original = app.active_tab_id
        unlocked = app.session
        assert unlocked.saved_destination() is None and not app.pending_unlocks
        unlocked.rotate_pages([unlocked.pages[0]["uid"]])
        app.open_in_new_tab(source)
        assert app.open_external_file(str(first))["already_open"]
        assert app.active_tab_id == original and len(app.tabs) == 2 and app.session is unlocked
        assert unlocked.dirty and unlocked.pages[0]["rotation"] == 90
        assert app.open_external_file(str(other)) is None
        other.replace(first)
        assert app.open_external_file(str(first)) is None
        app.open_in_new_tab(first, password="beta")
        assert app.active_tab_id != original and unlocked.dirty
        app.close_tab()
        assert app.open_external_file(str(first)) is None
    finally:
        app.close()


def test_files_from_explorer_start_a_new_list_after_a_merge(tmp_path):
    files = [_make_pdf(tmp_path / f"{name}.pdf") for name in "abcd"]
    queue = MergeQueue(staging_dir=tmp_path / "queue")
    names = lambda: [item["name"] for item in queue.items]
    # Explorer starts the program once per file, so a list arrives in parts.
    queue.add_paths(files[:1], from_external=True)
    queue.add_paths(files[1:2], from_external=True)
    with queue.borrow_files() as entries:
        state = queue.mark_merged(entries)
    assert state["merged"] and names() == ["a.pdf", "b.pdf"]  # Kept, to change the order
    queue.add_paths(files[2:3], from_external=True)
    state = queue.add_paths(files[3:], from_external=True)
    assert names() == ["c.pdf", "d.pdf"] and state["batch"] == 1 and not state["merged"]

    # The same files can be merged again, and a list in use is added to.
    queue.mark_merged(queue.get_file_entries())
    queue.add_paths(files[2:3], from_external=True)
    assert names() == ["c.pdf"]
    queue.mark_merged(queue.get_file_entries())
    queue.reorder([queue.items[0]["id"]])
    queue.add_paths(files[:1], from_external=True)
    assert names() == ["c.pdf", "a.pdf"]

    # What was set aside is told apart from what is chosen next, unless it is chosen again.
    queue.keep()
    queue.add_paths(files[1:2], from_external=True)
    queue.add_paths(files[:1], from_external=True)
    assert [(item["name"], item["kept"]) for item in queue.items] == [("c.pdf", True), ("a.pdf", False), ("b.pdf", False)]
    queue.drop_kept()
    assert names() == ["a.pdf", "b.pdf"]
    queue.remove(queue.items[1]["id"])

    # Files that came in during a merge were not part of it.
    entries = queue.get_file_entries()
    queue.add_paths(files[1:2], from_external=True)
    assert not queue.mark_merged(entries)["merged"]
    queue.close()


def test_a_slow_opening_is_not_repeated_after_the_tab_was_closed(tmp_path, monkeypatch):
    """The second process gave up waiting and sent the file again, which brought a closed tab back."""
    from foldpdf import ipc
    from foldpdf.ipc import try_forward_with_retry

    source, runtime_dir = _make_pdf(tmp_path / "slow.pdf"), tmp_path / "runtime"
    state = FoldPDFAppState()
    server = FoldPDFServer(port=0, app_state=state)
    calls, opened, send = [], state.open_external_file, ipc.send_to_running_instance

    def slow(path):
        calls.append(path)
        result = opened(path)
        state.open_in_new_tab(_make_pdf(tmp_path / "other.pdf"))
        state.close_tab(next(tab for tab, item in state.tabs.items() if item.doc_name == "slow.pdf"))
        time.sleep(0.8)
        return result

    monkeypatch.setattr(state, "open_external_file", slow)
    monkeypatch.setattr(ipc, "send_to_running_instance", lambda *a, **k: send(*a, **{**k, "timeout": 0.3}))
    try:
        server.start()
        write_instance_info(server.port, state.token, runtime_dir=runtime_dir)
        assert try_forward_with_retry("open", [str(source)], runtime_dir=runtime_dir, wait_seconds=5.0)
        time.sleep(1.0)
        assert len(calls) == 1
        assert [item.doc_name for item in state.tabs.values()] == ["other.pdf"]
        # Opening the file again on purpose is a new hand-over.
        monkeypatch.setattr(state, "open_external_file", opened)
        assert try_forward_with_retry("open", [str(source)], runtime_dir=runtime_dir, wait_seconds=5.0)
        assert "slow.pdf" in [item.doc_name for item in state.tabs.values()]
    finally:
        clear_instance_info(runtime_dir=runtime_dir)
        server.stop()


def test_what_was_taken_off_the_merge_list_can_be_undone(tmp_path):
    from foldpdf.session import MergeQueue

    canvas = rl_canvas.Canvas(str(tmp_path / "a.pdf"))
    canvas.drawString(50, 700, "A")
    canvas.save()
    raw = (tmp_path / "a.pdf").read_bytes()
    queue = MergeQueue(staging_dir=tmp_path / "queue")
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        queue.add_uploaded_file(name, raw)
    a, b, c = (item["id"] for item in queue.items)
    names = lambda: [item["name"] for item in queue.items]
    queue.reorder([c, a, b])
    queue.remove(a, b)
    assert names() == ["c.pdf"]
    # The files are still there, so they come back whole.
    assert queue.undo()["can_undo"] and names() == ["c.pdf", "a.pdf", "b.pdf"]
    assert queue.preview(a, 1, 200)[:4] == b"\x89PNG"
    queue.undo()
    assert names() == ["a.pdf", "b.pdf", "c.pdf"]
    queue.clear()
    assert not queue.get_state()["can_undo"] and not list((tmp_path / "queue").iterdir())
