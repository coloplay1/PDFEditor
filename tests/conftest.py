"""Keep test documents, signatures, and preferences out of the real profile."""
import pytest


@pytest.fixture(autouse=True)
def isolated_workspace(tmp_path, monkeypatch):
    root = tmp_path / "profile"
    root.mkdir()
    monkeypatch.setattr("foldpdf.server.get_runtime_dir", lambda: root)
