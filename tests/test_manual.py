"""The manual is one source built into a page and a PDF. Its links and pictures have to exist."""

import re
import unicodedata
from pathlib import Path

import pypdf

from foldpdf import APP_VERSION

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "docs" / "manual.src.html").read_text(encoding="utf-8")


def test_links_and_pictures_exist():
    ids = re.findall(r'\bid="([^"]+)"', SOURCE)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'href="#([^"]+)"', SOURCE)) <= set(ids)
    # No section is empty.
    for section in re.findall(r'<section class="topic".*?</section>', SOURCE, re.S):
        assert len(re.sub(r"<h3>.*?</h3>|<[^>]+>|\s", "", section, flags=re.S)) > 40, section[:80]
    pictures = re.findall(r"\{\{IMG:([^}]+)\}\}", SOURCE)
    assert pictures and all((ROOT / "docs" / "assets" / f"{name}.jpg").is_file() for name in pictures)


def test_built_manual_is_current():
    html = (ROOT / "foldpdf" / "web" / "manual.html").read_text(encoding="utf-8")
    assert html == (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert "{{" not in html and f"FoldPDF v{APP_VERSION}" in html

    # Every section has a bookmark that leads to the page with its title.
    reader = pypdf.PdfReader(str(ROOT / "docs" / "FoldPDF-使用手冊.pdf"))
    marks = []

    def walk(items):
        for item in items:
            walk(item) if isinstance(item, list) else marks.append(item)

    walk(reader.outline)
    titles = re.findall(r"<h3>([\d.]+ .+?)</h3>", SOURCE)
    assert len(titles) > 50
    named = {mark.title: reader.get_destination_page_number(mark) for mark in marks}
    for title in titles:
        text = "".join(unicodedata.normalize("NFKC", reader.pages[named[title]].extract_text() or "").split())
        assert "".join(unicodedata.normalize("NFKC", title).split()) in text, title
