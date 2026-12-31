"""Keep test documents, signatures, and preferences out of the real profile."""
import pytest

from tests import pdfium_guard

pdfium_guard.install()


@pytest.fixture(autouse=True)
def isolated_workspace(tmp_path, monkeypatch):
    root = tmp_path / "profile"
    root.mkdir()
    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: root)


@pytest.fixture(autouse=True)
def pdfium_only_with_its_lock():
    """Fails the test during which the program used PDFium without the lock, whether it crashed or not"""
    pdfium_guard.unlocked.clear()
    pdfium_guard.left_open.clear()
    yield
    found = sorted(set(pdfium_guard.unlocked))
    assert not found, "PDFium was called without _PDFIUM_LOCK:\n" + "\n".join(found[:20])
    found = sorted(set(pdfium_guard.left_open))
    assert not found, "Nobody closed this, so Python may do it in any thread, without _PDFIUM_LOCK:\n" + "\n".join(found[:20])
