"""PDFium is only ever used by one thread at a time: while the server draws pages, and when the program ends."""
import gc
import subprocess
import sys
from contextlib import closing, nullcontext
from pathlib import Path
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest

from foldpdf import compare_ops, editor_ops, mono_ops, paragraphs, pdf_engine, word_export
from tests import pdfium_guard
from tests.test_speech import make

ROOT = Path(__file__).resolve().parent.parent
LINES = [[(80, 100, 14, "第一頁的內容"), (80, 130, 14, "Amount: 1,250")], [(80, 100, 14, "第二頁的內容"), (80, 130, 14, "Total: 3,400")]]


def run(code, *arguments, seconds=120):
    """A program of its own, as a crash of PDFium ends the whole process"""
    done = subprocess.run([sys.executable, "-X", "faulthandler", "-c", code, *map(str, arguments)], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=seconds)
    assert done.returncode == 0, f"exit code {done.returncode}\n{done.stderr[-3000:]}"
    return done.stdout


def draw_gray(path):
    with closing(pdfium.PdfDocument(str(path))) as doc:
        editor_ops._gray_page(doc, 0)


@pytest.mark.parametrize("module, work", [
    (pdf_engine, lambda path: pdf_engine.render_page_png(path, 0)),
    (editor_ops, draw_gray),
    (editor_ops, lambda path: editor_ops.extract_page_text_blocks(path, 0)),
    (compare_ops, lambda path: compare_ops.compare_pdfs(path, path)),
])
def test_use_without_the_lock_is_noticed(tmp_path, monkeypatch, module, work):
    path = make(tmp_path / "a.pdf", LINES)
    work(path)
    assert not pdfium_guard.unlocked
    monkeypatch.setattr(module, "_PDFIUM_LOCK", nullcontext())
    work(path)
    assert any("FPDF_LoadPage" in call and Path(module.__file__).name in call for call in pdfium_guard.unlocked)
    pdfium_guard.unlocked.clear()


def test_a_page_dropped_by_the_program_is_noticed(tmp_path):
    """Python closes a page itself when the last reference to it goes away. This is what crashed on GitHub."""
    def drop(doc):
        with pdf_engine._PDFIUM_LOCK:
            page = doc[0]
        assert page

    with closing(pdfium.PdfDocument(str(make(tmp_path / "a.pdf", LINES)))) as doc:
        drop(doc)
        gc.collect()  # Some versions of pypdfium2 leave the page in a circle, where it stays until Python cleans up.
    assert any("FPDF_ClosePage from an object left to Python" in call for call in pdfium_guard.unlocked)
    assert any(f"{Path(__file__).name}:" in place and "in drop" in place for place in pdfium_guard.left_open)
    pdfium_guard.unlocked.clear()
    pdfium_guard.left_open.clear()


def test_a_page_closed_with_its_document_is_noticed(tmp_path):
    """Until its document is closed, Python may take the page away in another thread. Seen every time, not once in many runs."""
    with pdf_engine._PDFIUM_LOCK, closing(pdfium.PdfDocument(str(make(tmp_path / "a.pdf", LINES)))) as doc:
        kept = doc[0]
    assert kept and not pdfium_guard.unlocked
    assert [place.split(" opened")[0] for place in pdfium_guard.left_open] == ["PdfPage"]
    pdfium_guard.left_open.clear()


def test_everything_is_closed_after_use(tmp_path):
    """No page, text page, picture or document is left to be closed at some later time, by whatever thread"""
    from pypdfium2.internal import bases

    path, other = make(tmp_path / "a.pdf", LINES), make(tmp_path / "b.pdf", [LINES[0], [(80, 100, 14, "不同的內容"), (80, 130, 14, "Total: 9,400")]])

    def left():
        return {kind.__name__: len(objects) for kind, objects in bases.ObjectTracker.items() if objects}

    before = left()
    pdf_engine.render_page_png(path, 0)
    pdf_engine.render_batch_preview(path, 0)
    pdf_engine.pdf_to_images(path, tmp_path / "pictures")
    page = editor_ops.extract_page_text_blocks(path, 0, spots=True)
    paragraphs.add_paragraphs(path, 0, page)
    editor_ops.reader_text(path, 0, None, 0)
    editor_ops.search_pdf_text(path, "Amount", editable_lines=True)
    editor_ops.search_pdf_text(path, "Amount")
    editor_ops.capture_page_area(path, 0.1, 0.1, 0.5, 0.5, 2)
    compare_ops.compare_pdfs(path, other)
    mono_ops.convert_pdf_to_mono(path, tmp_path / "mono.pdf")
    word_export.export_docx(path, tmp_path / "a.docx", [0, 1], mode="editable", ocr=False, annotations=[], progress=SimpleNamespace(update=print))
    assert left() == before


AT_ONCE = """
import sys, threading, time
from contextlib import closing
from pathlib import Path
import pypdfium2 as pdfium
from foldpdf import compare_ops, editor_ops, paragraphs, pdf_engine
path = Path(sys.argv[1])

def lines():
    page = editor_ops.extract_page_text_blocks(path, 0, spots=True)
    paragraphs.add_paragraphs(path, 0, page)

work = [lambda: pdf_engine.render_page_png(path, 1), lines, lambda: editor_ops.search_pdf_text(path, "Total", editable_lines=True),
        lambda: compare_ops.compare_pdfs(path, path), lambda: editor_ops.reader_text(path, 1, None, 0)]
end, rounds, failed = time.time() + float(sys.argv[2]), [0] * len(work), []

def repeat(number):
    try:
        while time.time() < end:
            work[number]()
            rounds[number] += 1
    except Exception as exc:
        failed.append(repr(exc))

threads = [threading.Thread(target=repeat, args=(number,)) for number in range(len(work))]
for thread in threads: thread.start()
for thread in threads: thread.join()
assert not failed and all(rounds), (failed, rounds)
"""


def test_many_threads_at_once(tmp_path):
    run(AT_ONCE, make(tmp_path / "a.pdf", LINES), 6)


ENDS = """
import sys, threading, time
from pathlib import Path
from foldpdf import pdf_engine
drawing = threading.Event()

def draw():
    while True:
        pdf_engine.render_page_png(Path(sys.argv[1]), 0, scale=4)
        drawing.set()

for _ in range(3):
    threading.Thread(target=draw, daemon=True).start()
drawing.wait(60)
time.sleep(float(sys.argv[2]))
"""


def test_the_program_can_end_while_a_page_is_drawn(tmp_path):
    """Closing the window ends the program, with threads of the server still at work. It crashed in more than half of the cases."""
    path = make(tmp_path / "a.pdf", [[(40, 40 + 25 * i, 14, "一二三四五六七八九十" * 3) for i in range(30)]])
    for number in range(8):
        run(ENDS, path, number * 0.013)


def test_the_program_does_not_wait_for_ever(tmp_path):
    code = """
import threading, time
from foldpdf import pdf_engine
def hold():
    with pdf_engine._PDFIUM_LOCK:
        held.set()
        time.sleep(600)
held = threading.Event()
threading.Thread(target=hold, daemon=True).start()
held.wait()
pdf_engine._leave_pdfium.__defaults__ = (0.2,)
"""
    run(code, seconds=30)
