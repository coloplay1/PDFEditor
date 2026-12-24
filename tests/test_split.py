"""Taking a PDF apart by pages, bookmarks and ranges."""

from __future__ import annotations

import os
from pathlib import Path

import pikepdf
import pytest
from reportlab.pdfgen.canvas import Canvas

from foldpdf.pdf_engine import PDFEngineError, _extract_bookmarks, split_pdf_extract
from foldpdf.split_ops import bookmarks_for, describe_plan, plan_split, write_split

MARKS = [
    {"title": "報價單", "page_number": 2, "level": 0},
    {"title": "明細", "page_number": 3, "level": 1},
    {"title": "合約: A/B", "page_number": 5, "level": 0},
    {"title": "附件", "page_number": 5, "level": 0},
    {"title": "報價單", "page_number": 8, "level": 0},
]


def document(path: Path, count=9, marks=MARKS) -> Path:
    canvas = Canvas(str(path), pagesize=(400, 500))
    for number in range(1, count + 1):
        canvas.drawString(50, 400, f"Page {number}")
        for index, mark in enumerate(marks):
            if mark["page_number"] == number:
                canvas.bookmarkPage(f"m{index}")
                canvas.addOutlineEntry(mark["title"], f"m{index}", level=mark["level"])
        canvas.showPage()
    canvas.save()
    return path


def outline(path):
    with pikepdf.open(path) as pdf:
        return [(b["title"], b["page_number"], b["level"]) for b in _extract_bookmarks(pdf)]


def files(options, total=9, marks=()):
    return [(part["name"], [p + 1 for p in part["pages"]]) for part in plan_split(total, "文件", options, marks)]


def test_split_by_a_number_of_pages():
    assert files({"every_n": 4}) == [("文件_第1-4頁.pdf", [1, 2, 3, 4]), ("文件_第5-8頁.pdf", [5, 6, 7, 8]), ("文件_第9頁.pdf", [9])]
    assert files({"every_n": 2, "ranges": "1, 3-5", "naming": "number"}) == [("文件_01.pdf", [1, 3]), ("文件_02.pdf", [4, 5])]
    assert files({"every_n": 2, "ranges": "1, 3-5"})[0][0] == "文件_第1+3頁.pdf"
    names = [name for name, _ in files({"every_n": 1, "naming": "number"}, total=120)]
    assert names[0] == "文件_001.pdf" and names == sorted(names)
    for bad in ({"every_n": 0}, {"every_n": "x"}, {"every_n": None}, {"every_n": 1, "ranges": "12"}, {"mode": "other"}, {"every_n": 1, "naming": "?"}):
        with pytest.raises(PDFEngineError):
            files(bad)


def test_split_by_ranges_of_ones_own():
    options = {"mode": "ranges", "ranges": "1-3，5+7、 8-9;2"}
    assert files(options) == [("文件_第1-3頁.pdf", [1, 2, 3]), ("文件_第5+7頁.pdf", [5, 7]), ("文件_第8-9頁.pdf", [8, 9]), ("文件_第2頁.pdf", [2])]
    told = describe_plan(plan_split(9, "文件", options), 9)
    assert told["count"] == 4 and told["left_out"] == "4+6" and told["files"][1] == {"name": "文件_第5+7頁.pdf", "pages": 2, "range": "5+7"}
    # The same range twice gives two files, and a long list of pages does not make an endless name.
    assert [name for name, _ in files({"mode": "ranges", "ranges": "1,1"})] == ["文件_第1頁.pdf", "文件_第1頁 (2).pdf"]
    name = files({"mode": "ranges", "ranges": "+".join(str(n) for n in range(1, 60, 2))}, total=60)[0][0]
    assert name.endswith("等頁.pdf") and len(name) < 60
    for bad in ("", " , ", "3-99", "a"):
        with pytest.raises(PDFEngineError):
            files({"mode": "ranges", "ranges": bad})


def test_split_by_bookmarks():
    by = {"mode": "bookmarks", "naming": "title"}
    # Pages before the first one are kept, sections that share a page stay together, and names that repeat differ.
    assert files(by, marks=MARKS) == [("開頭頁面.pdf", [1]), ("報價單.pdf", [2, 3, 4]), ("合約_ A_B、附件.pdf", [5, 6, 7]), ("報價單 (2).pdf", [8, 9])]
    assert [name for name, _ in files({**by, "every_level": True}, marks=MARKS)] == [
        "開頭頁面.pdf", "報價單.pdf", "明細.pdf", "合約_ A_B、附件.pdf", "報價單 (2).pdf"]
    assert files({**by, "naming": "pages"}, marks=MARKS)[1][0] == "文件_第2-4頁.pdf"
    with pytest.raises(PDFEngineError, match="沒有書籤"):
        files(by)


def test_bookmarks_stay_with_their_pages(tmp_path):
    source = document(tmp_path / "source.pdf")
    made = write_split(source, plan_split(9, "文件", {"mode": "bookmarks", "naming": "title"}, MARKS), tmp_path / "parts", MARKS)
    assert [outline(path) for path in made] == [
        [], [("報價單", 1, 0), ("明細", 2, 1)], [("合約: A/B", 1, 0), ("附件", 1, 0)], [("報價單", 1, 0)]]
    # A section whose parent is not there moves up.
    split_pdf_extract(source, [2, 4], tmp_path / "some.pdf", bookmarks=bookmarks_for([2], MARKS))
    assert outline(tmp_path / "some.pdf") == [("明細", 1, 0)]


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_split_panel_shows_the_files_first(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    document(tmp_path / "plain.pdf", 3, ())
    document(tmp_path / "文件.pdf")
    (tmp_path / "out").mkdir()
    server = FoldPDFServer()
    for name in ("plain.pdf", "文件.pdf"):
        server.app_state.open_in_new_tab(tmp_path / name)
    server.app_state.native_dialogs["open_folder"] = lambda: str(tmp_path / "out")
    session = server.app_state.session
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 950})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            loc(".doc-tab", has_text="文件.pdf").first.click()
            page.click('#tool-rail-list [data-open-drawer="split"]')
            plan, names, mode = loc("#split-plan"), loc("#split-plan-files li"), loc("#split-mode")

            expect(plan).to_have_text("會拆成 9 份。")
            loc("#split-every-n").fill("4")
            expect(plan).to_have_text("會拆成 3 份，最後一份 1 頁。")
            expect(names).to_have_text(["文件_第1-4頁.pdf4 頁", "文件_第5-8頁.pdf4 頁", "文件_第9頁.pdf1 頁"])
            loc("#split-every-n").fill("0")
            expect(plan).to_contain_text("每份頁數必須大於")
            expect(loc("#btn-run-split-files")).to_be_disabled()
            loc("#split-every-n").fill("4")
            hint, every = loc("#split-pages-hint"), loc("#btn-split-all")
            expect(hint).to_have_text("沒有填寫時，會拆分全部 9 頁。")
            every.click()
            expect(loc("#split-ranges")).to_have_value("1-9")
            expect(hint).to_have_text("已全選，共 9 頁。")
            every.click()
            expect(loc("#split-ranges")).to_have_value("")
            expect(every).to_have_text("全選")
            loc("#split-ranges").fill("1-6")
            expect(hint).to_have_text("已選 6 頁，共 9 頁。")
            expect(plan).to_contain_text("第 7-9 頁不會包含在內")
            expect(loc("#split-naming").get_by_text("書籤名")).to_be_hidden()

            mode.get_by_text("依書籤").click()
            expect(plan).to_have_text("會拆成 4 份。")
            expect(names.nth(1)).to_have_text("報價單.pdf第 2-4 頁")
            expect(loc("#split-marks-info")).to_have_text("有 5 個書籤")
            expect(loc("#split-ranges")).to_be_hidden()
            loc("#split-level").get_by_text("所有層級").click()
            expect(plan).to_have_text("會拆成 5 份。")
            loc("#split-naming").get_by_text("編號").click()
            expect(names.first).to_have_text("文件_01.pdf第 1 頁")
            loc("#split-naming").get_by_text("書籤名").click()
            loc("#split-level").get_by_text("只看最上層").click()
            expect(plan).to_have_text("會拆成 4 份。")
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "splitplan.png")
            page.click("#btn-run-split-files")
            expect(loc("#split-result-box")).to_contain_text("已拆分為 4 份 PDF")
            made = tmp_path / "out" / "文件_拆分結果"
            assert sorted(p.name for p in made.iterdir()) == sorted(["開頭頁面.pdf", "報價單.pdf", "合約_ A_B、附件.pdf", "報價單 (2).pdf"])
            assert outline(made / "報價單.pdf") == [("報價單", 1, 0), ("明細", 2, 1)]

            mode.get_by_text("依範圍").click()
            expect(loc("#split-result-box")).to_be_hidden()
            expect(plan).to_contain_text("輸入每一份的頁碼")
            expect(loc("#split-naming").get_by_text("書籤名")).to_be_hidden()
            loc("#split-own-ranges").fill("1-3, 4-6+8")
            expect(names).to_have_text(["文件_第1-3頁.pdf3 頁", "文件_第4-6+8頁.pdf4 頁"])
            expect(plan).to_contain_text("第 7, 9 頁不會包含在內")
            assert not session.dirty

            # The panel follows the document that is shown.
            loc(".doc-tab", has_text="plain.pdf").first.click()
            expect(plan).to_contain_text("頁碼超出範圍")
            mode.get_by_text("依書籤").click()
            expect(loc("#split-marks-info")).to_contain_text("還沒有書籤")
            expect(plan).to_contain_text("加上書籤後")
            expect(loc("#split-level-field")).to_be_hidden()
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "nomarks.png")
            # From here to the place where bookmarks are made. The result follows.
            loc("#btn-split-marks").click()
            loc("#bm-new-title").fill("第二份")
            loc("#bm-new-page").fill("2")
            loc("#btn-bm-add").click()
            expect(names).to_have_text(["開頭頁面.pdf第 1 頁", "第二份.pdf第 2-3 頁"])

            # What is extracted keeps its bookmarks as well.
            loc(".doc-tab", has_text="文件.pdf").first.click()
            loc("#split-task").get_by_text("抽取成一份").click()
            expect(plan).to_be_hidden()
            loc("#split-ranges").fill("")
            expect(hint).to_have_text("尚未選擇頁面，共 9 頁。")
            expect(loc("#btn-run-extract")).to_be_disabled()
            loc("#split-ranges").fill("5-12")
            expect(hint).to_have_text("請檢查頁碼，這份文件是第 1 到 9 頁。")
            loc("#split-ranges").fill("5-6")
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "extract.png")
            page.click("#btn-run-extract")
            expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(3)
            assert [(b["title"], b["page_number"]) for b in server.app_state.session.get_state()["bookmarks"]] == [("合約: A/B", 1), ("附件", 1)]
            assert not errors, errors
            browser.close()
    finally:
        server.stop()
