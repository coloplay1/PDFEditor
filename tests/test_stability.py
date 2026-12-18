"""Offline typeface coverage and wrong-tab protection."""
from types import SimpleNamespace
from unittest.mock import patch

from foldpdf import fonts
from foldpdf.server import FoldPDFAppState, _FoldPDFRequestHandler, PDFEngineError
from foldpdf.fonts import MissingGlyphError, font_runs, text_width


def test_fallback_mixed_runs_and_measurement():
    faces = {"english": "AB123", "first": "中文", "second": "體"}
    catalog = [dict(id=key, category="builtin", path=key+".ttf") for key in ("first", "second")]

    def font(name):
        return SimpleNamespace(face=SimpleNamespace(charToGlyph={ord(c): 1 for c in faces[name]}))

    def measure(s, name, size):
        assert all(c in faces[name] for c in s)
        return size * len(s)

    with patch.object(fonts, "_CATALOG_CACHE", catalog), \
            patch.object(fonts, "resolve_font_name", side_effect=lambda name: name), \
            patch.object(fonts.pdfmetrics, "getFont", side_effect=font), \
            patch.object(fonts.pdfmetrics, "stringWidth", side_effect=measure):
        assert font_runs("AB中文體123", "english") == [
            ("english", "AB"), ("first", "中文"), ("second", "體"), ("english", "123")]
        assert text_width("AB中文體123", "english", 12) == 96
        try:
            font_runs("缺", "english")
        except MissingGlyphError as exc:
            assert "U+7F3A" in str(exc)
        else:
            raise AssertionError("Do not silently emit missing-glyph boxes")


def test_guard_rejects_stale_tab_before_save():
    state = FoldPDFAppState()
    try:
        try:
            _FoldPDFRequestHandler._dispatch_post(SimpleNamespace(app_state=state), "/api/doc/save",
                                                {"expected_tab_id": "closed-tab"})
        except PDFEngineError as exc:
            assert "分頁" in str(exc)
        else:
            raise AssertionError("A stale request must not save another document")
    finally:
        state.close()
