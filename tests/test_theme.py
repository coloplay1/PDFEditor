"""Check that the per-user theme survives a restart on a different port."""
import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from foldpdf.server import FoldPDFServer


def _bootstrap(server):
    with urllib.request.urlopen(server.url, timeout=5) as resp:
        html = resp.read().decode()
    assert html.index("window.__FOLDPDF_BOOTSTRAP__") < html.index("/animations.js") < html.index("/styles.css")
    return json.loads(re.search(r"window\.__FOLDPDF_BOOTSTRAP__ = (.*?);</script>", html)[1])


def _save(server, mode, token=None):
    request = urllib.request.Request(
        server.url + "api/preferences/theme",
        json.dumps({"mode": mode}).encode(),
        headers={"X-FoldPDF-Token": token or server.app_state.token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def test_theme_across_origins(tmp_path: Path):
    with patch("foldpdf.server.get_runtime_dir", return_value=tmp_path):
        first = FoldPDFServer()
        first.start()
        try:
            assert _bootstrap(first)["themeMode"] == "system"
            assert _save(first, "dark", "invalid") == 401
            assert _save(first, "dark") == 200
            assert _save(first, "unknown") == 400
            second = FoldPDFServer()
        finally:
            first.stop()
        second.start()
        try:
            assert first.port != second.port
            assert _bootstrap(second)["themeMode"] == "dark"
            assert _save(second, "light") == 200
            assert _bootstrap(second)["themeMode"] == "light"
            assert _save(second, "system") == 200
            assert _bootstrap(second)["themeMode"] == "system"
            (tmp_path / "theme.txt").write_bytes(b"\xff")
            assert _bootstrap(second)["themeMode"] == "system"
        finally:
            second.stop()
