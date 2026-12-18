"""Tests for DocumentSession editing/undo-redo, MergeQueue folder expansion, IPC, and Office isolation."""

from __future__ import annotations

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
