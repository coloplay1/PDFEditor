"""The comparison as a whole on made-up documents: nothing told in vain, nothing missed, and no more promised than is known"""
from __future__ import annotations

import pypdfium2 as pdfium
import pytest

from foldpdf import compare_ops
from foldpdf.compare_ops import NOT_READ, NOTHING_FOUND, build_compare_report_html, compare_pdfs
from foldpdf.compare_values import changed_values, note
from foldpdf.editor_ops import apply_annotations
from foldpdf.pdf_engine import OperationCancelled
from tests.compare_cases import AGAIN, CASES, END, FIRST, NOTE, QUOTE, _paragraphs, judge, letter, printed, scan, shot, text, wrapped
from tests.test_speech import App, browser_test
from tests.until import compare_tabs


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_what_differs_is_told_and_nothing_else(case, tmp_path):
    result = compare_pdfs(*case.build(tmp_path))
    vain, missed = judge(result, case.truth)
    assert not vain and not missed, (vain, missed)
    assert result["notes"]["result"] == ("" if case.truth else NOTHING_FOUND)
    report = build_compare_report_html(result)
    for words in ("完全一致", "完全相同", "內容一致"):
        assert words not in report
    assert (NOTHING_FOUND in report) == (not case.truth)
    scanned = case.name.startswith(("掃描", "重新掃描"))
    assert bool(result["notes"]["unread"]) == scanned and (NOT_READ in report) == scanned


@pytest.mark.parametrize("old, new, lines", [
    (FIRST, AGAIN, ["本段包含重要數值變更", "NT$ 128,000 → NT$ 123,000", "30 日 → 90 日", "另有其他數值變更"]),
    ("付款期限 30 日", "付款期限 45 日", ["本段包含重要數值變更", "30 日 → 45 日"]),
    ("自 2026/01/01 起", "自 2026/03/01 起", ["本段包含重要數值變更", "2026/01/01 → 2026/03/01"]),
    ("共 12 台，每台 2,780 元", "共 15 台，每台 2,780 元", ["本段包含重要數值變更", "12 台 → 15 台"]),
    ("折扣 5%", "折扣 8%", ["本段包含重要數值變更", "5% → 8%"]),
    # What a number stands for counts as well: these paragraphs hold the same numbers.
    ("付款期限 30 日，保固期限 90 日", "付款期限 90 日，保固期限 30 日", ["本段包含重要數值變更", "付款期限：30 日 → 90 日", "保固期限：90 日 → 30 日"]),
    ("定金 8,000 元、尾款 2,000 元", "定金 2,000 元、尾款 8,000 元", ["本段包含重要數值變更", "定金：8,000 元 → 2,000 元", "尾款：2,000 元 → 8,000 元"]),
    ("定金 5,000 元，尾款 8,000 元", "尾款 7,000 元，定金 6,000 元", ["本段包含重要數值變更", "定金：5,000 元 → 6,000 元", "尾款：8,000 元 → 7,000 元"]),
    ("付款期限 30 日，保固期限 90 日", "保固期限 90 日，付款期限 30 日", []), ("定金 8,000 元，尾款 2,000 元", "尾款 2,000 元，定金 8,000 元", []),
    ("驗收後 30 日內付款，保固一年", "付款期限為 30 日，保固期間 12 個月", []), ("於 30 日內付款", "於 30 日內完成保固", ["本段包含數值變更"]),
    ("上限 5%", "下限 5%", ["本段包含數值變更"]), ("總價 5,000 元（含稅）", "總價 5,000 元（未稅）", ["本段包含數值變更"]),
    # Signs, also wide ones and the true minus. A plus says nothing new, and in 3-5% there is no minus.
    ("調整率 +5%", "調整率 -5%", ["本段包含重要數值變更", "+5% → -5%"]), ("調整率 ＋5%", "調整率 －5%", ["本段包含重要數值變更", "+5% → -5%"]),
    ("調整率 5%", "調整率 −5%", ["本段包含重要數值變更", "5% → −5%"]), ("調整率 5%", "調整率 +5%", []), ("調整率負百分之五", "調整率 -5%", []),
    ("調整金額 NT$ 500", "調整金額 -NT$ 500", ["本段包含重要數值變更", "NT$ 500 → -NT$ 500"]), ("區間 3-5%", "區間 3%-5%", []), ("區間 3-5%", "區間 4-5%", ["本段包含重要數值變更", "3% → 4%"]),
    # Days written with points are days, and versions are not.
    ("付款日 2026.01.01", "付款日 2026.02.01", ["本段包含重要數值變更", "2026.01.01 → 2026.02.01"]), ("付款日 2026.01.01", "付款日 2026/1/1", []),
    ("付款日 115.01.01", "付款日 115.02.01", ["本段包含重要數值變更", "115.01.01 → 115.02.01"]), ("適用 v1.1.16", "適用 v1.1.17", []), ("軟體版本 2026.1.1", "軟體版本 2026.2.1", []),
    # Which became which is not said when it is not certain.
    ("應於 30 日內付款", "保固期間為 90 日", ["本段包含數值變更"]),
    ("甲方付 5,000 元及 8,000 元", "買方付 6,000 元及 7,000 元", ["本段包含數值變更"]),
    ("不另收費", "另收手續費 500 元", ["本段包含數值變更"]),
    # Written in another way
    ("總價 NT$ 128,000 元", "總價新臺幣１２８，０００元整", []), ("民國 115 年 3 月 1 日", "2026/03/01", []), ("三十日內", "30 天內", []), ("保固一年", "保固 12 個月", []), ("伍拾萬元整", "50 萬元", []),
    # Where something stands is no amount.
    ("見第 3 頁第 5 章 4.2.1 節", "見第 8 頁第 6 章 4.3.2 節", []), ("附件 2 說明 p.12", "附件 3 說明 p.15", []), ("第三條第二項", "第四條第一項", []), ("分機 8361", "分機 8362", []),
])
def test_numbers_that_somebody_answers_for(old, new, lines):
    assert note(changed_values(old, new)) == lines


def test_a_rewritten_paragraph_says_which_numbers_changed(tmp_path):
    result = compare_pdfs(_paragraphs(tmp_path / "a.pdf", FIRST), _paragraphs(tmp_path / "b.pdf", AGAIN))
    change, = result["pages"][0]["changes"]
    assert change["block"] and change["alert"][1:3] == ["NT$ 128,000 → NT$ 123,000", "30 日 → 90 日"] and result["summary"]["total_changes"] == 1
    assert not any(part["alert"] for part in change["parts"])
    report = build_compare_report_html(result)
    assert "⚠ 本段包含重要數值變更" in report and "NT$ 128,000 → NT$ 123,000" in report
    # The same numbers in other words
    same = AGAIN.replace("90", "30").replace("123,000", "128,000").replace("。若有", "，逾期加計千分之一。若有")
    change, = compare_pdfs(_paragraphs(tmp_path / "a.pdf", FIRST), _paragraphs(tmp_path / "b.pdf", same))["pages"][0]["changes"]
    assert change["block"] and change["alert"] == []


def test_a_page_that_fails_is_never_one_without_differences(tmp_path, monkeypatch):
    pages = [wrapped(NOTE, 36), wrapped(FIRST, 36), wrapped(END, 36)]
    old, new = text(tmp_path / "a.pdf", pages), text(tmp_path / "b.pdf", pages, [(0, shot(), 60, 500, 200, 133)])
    assert compare_pdfs(old, old)["summary"]["nothing_found"]
    # Its words cannot be read,
    real = compare_ops.text_runs
    monkeypatch.setattr(compare_ops, "text_runs", lambda textpage, page: real(textpage, page) if FIRST[:6] not in textpage.get_text_range() else 1 / 0)
    result = compare_pdfs(old, old)
    assert result["pages"][1]["status"] == "failed" and result["summary"]["failed_pages"] == ["第 2 頁"] and result["summary"]["total_changes"] == 0
    assert not result["summary"]["nothing_found"] and not result["notes"]["result"] and "未完成" in result["notes"]["failed"]
    report = build_compare_report_html(result)
    assert "這一頁未完成比對" in report and NOTHING_FOUND not in report and "未完成" in report
    # or what it looks like.
    monkeypatch.setattr(compare_ops, "text_runs", real)
    monkeypatch.setattr(compare_ops, "_visual_changes", lambda *args: 1 / 0)
    result = compare_pdfs(old, new)
    assert not result["summary"]["nothing_found"] and len(result["summary"]["failed_pages"]) == 3


def test_scans_are_paired_by_what_they_show_and_never_called_the_same_for_it(tmp_path):
    sheets = [printed(letter(n)) for n in range(1, 6)]
    labels = lambda new: [(page["old_page_index"], page["new_page_index"]) for page in compare_pdfs(scan(tmp_path / "a.pdf", sheets), scan(tmp_path / "b.pdf", new))["pages"]]
    assert labels(sheets) == [(n, n) for n in range(5)]
    assert labels([sheets[0], *sheets[2:]]) == [(0, 0), (1, None), (2, 1), (3, 2), (4, 3)]
    assert labels([sheets[0], printed(letter(50)), *sheets[1:4]]) == [(0, 0), (None, 1), (1, 2), (2, 3), (3, 4), (4, None)]
    # Two pages that are alike in small are still looked at closely.
    other = [line.replace("96,000", "95,000") for line in QUOTE]
    result = compare_pdfs(scan(tmp_path / "a.pdf", [sheets[0], printed(QUOTE)]), scan(tmp_path / "b.pdf", [sheets[0], printed(other, seed=3)]))
    assert [len(page["changes"]) for page in result["pages"]] == [0, 1]


def test_a_comparison_can_be_followed_and_stopped(tmp_path):
    pages = [wrapped(NOTE, 36)] * 4
    old, new = text(tmp_path / "a.pdf", pages), text(tmp_path / "b.pdf", pages)
    seen = []
    compare_pdfs(old, new, progress=lambda done, count: seen.append((done, count)))
    assert seen == sorted(seen) and len(seen) == 12 and seen[0] == (0, 4) and seen[-1][0] < 1
    for last in (3, 10):
        calls = []

        def stop(done, count):
            calls.append(done)
            if len(calls) == last:
                raise OperationCancelled()

        with pytest.raises(OperationCancelled):
            compare_pdfs(old, new, progress=stop)
        assert len(calls) == last
        # Nothing is left open: the files can be opened and written again.
        pdfium.PdfDocument(str(old)).close()
        old.write_bytes(old.read_bytes())


@browser_test
def test_the_result_says_what_it_does_not_know_and_can_be_cancelled(tmp_path, monkeypatch):
    import threading

    from playwright.sync_api import expect, sync_playwright

    old, new = _paragraphs(tmp_path / "old.pdf", FIRST), _paragraphs(tmp_path / "new.pdf", AGAIN)
    sheet, again = scan(tmp_path / "sheet.pdf", [printed(QUOTE)]), scan(tmp_path / "again.pdf", [printed(QUOTE, seed=2)])
    with sync_playwright() as pw, App(pw, old) as app:
        ui, loc = app.page, app.page.locator
        tabs = [app.server.app_state.open_in_new_tab(path) for path in (new, sheet, again)]
        assert tabs
        ui.reload()
        ui.click('#tool-rail-list [data-open-drawer="compare"]')
        compare_tabs(ui)
        ui.click("#btn-run-compare")
        item = loc(".cmp-diff-item")
        expect(item).to_have_count(1)
        expect(item.locator(".cmp-alert")).to_contain_text("NT$ 128,000 → NT$ 123,000")
        expect(loc(".cmp-filter")).to_have_count(0)
        expect(loc("#cmp-remarks")).to_be_empty()

        def choose(one, two):
            if loc("#btn-cmp-choose").is_visible():
                ui.click("#btn-cmp-choose")
            for side, name in (("old", one), ("new", two)):
                loc(f"#cmp-{side}-source").select_option(label=f"分頁：{name}（1 頁）")

        choose("sheet.pdf", "again.pdf")
        ui.click("#btn-run-compare")
        expect(loc("#cmp-remarks")).to_contain_text(NOT_READ)
        expect(loc("#cmp-summary-text")).to_have_text(NOTHING_FOUND)
        expect(loc("#cmp-diff-list")).to_have_text(NOTHING_FOUND)
        expect(loc("#cmp-stage-meta")).to_have_text(NOTHING_FOUND)
        expect(loc(".toast", has_text=NOTHING_FOUND)).to_be_visible()

        # A long comparison shows where it is, and ends between two pages. The files stay chosen.
        gate, real = threading.Event(), compare_ops.scan_changes
        monkeypatch.setattr(compare_ops, "scan_changes", lambda *args: (gate.wait(20), real(*args))[1])
        choose("sheet.pdf", "again.pdf")
        ui.click("#btn-run-compare")
        expect(loc("#loading-progress-text")).to_have_text("正在比對第 1 / 1 頁")
        expect(loc("#btn-loading-stop")).to_have_text("取消比對")
        ui.click("#btn-loading-stop")
        expect(loc("#btn-loading-stop")).to_have_text("正在取消…")
        gate.set()
        expect(loc("#loading-overlay")).to_be_hidden()
        expect(loc(".toast", has_text="已取消比對")).to_be_visible()
        expect(loc("#cmp-old-file-name")).to_have_text("sheet.pdf")
        assert app.server.app_state.tool_progress == {}

        # A page that could not be compared is not one without differences.
        monkeypatch.setattr(compare_ops, "scan_changes", lambda *args: 1 / 0)
        ui.click("#btn-run-compare")
        expect(loc("#cmp-remarks .failed")).to_contain_text("比對未完成")
        expect(loc(".cmp-page-badge").first).to_have_text("未完成比對")
        assert NOTHING_FOUND not in loc("#drawer-compare").inner_text() + loc("#stage-compare").inner_text()


def test_pages_in_a_row_are_named_as_one():
    pages = [f"第 {n} 頁" for n in (1, 2, 3, 5)] + ["舊版第 6 頁、新版第 7 頁"]
    assert compare_ops._named(pages) == "第 1–3 頁、第 5 頁、舊版第 6 頁／新版第 7 頁"


@pytest.mark.parametrize("old, new, lines", [
    ("付款期限 30 日，保固期限 90 日。", "付款期限 90 日，保固期限 30 日。", ["付款期限：30 日 → 90 日", "保固期限：90 日 → 30 日"]),
    ("定金 8,000 元，尾款 2,000 元。", "定金 2,000 元，尾款 8,000 元。", ["定金：8,000 元 → 2,000 元", "尾款：2,000 元 → 8,000 元"]),
    ("調整率 +5%。", "調整率 -5%。", ["+5% → -5%"]),
    ("付款日 2026.01.01。", "付款日 2026.02.01。", ["2026.01.01 → 2026.02.01"]),
    ("合約總價 NT$ 128,000。", "合約總價 NT$ 123,000。", ["NT$ 128,000 → NT$ 123,000"]),
    ("付款期限 30 日，保固期限 90 日。", "保固期限 90 日，付款期限 30 日。", []),
], ids=["swapped periods", "swapped amounts", "sign", "day with points", "total", "only another order"])
def test_a_rewritten_paragraph_warns_of_what_a_number_stands_for(old, new, lines, tmp_path):
    first = lambda path, words: _paragraphs(path, f"甲方應將本案相關資料以書面方式遞送至對方指定窗口。{words}設備由乙方負責運送與安裝，安裝當天須有甲方人員在場。")
    again = lambda path, words: _paragraphs(path, f"乙方完成交貨並經書面確認後，買受人方可取得授權。{words}若有瑕疵，得先行扣留部分款項直到改善為止。")
    for one, two, back in ((old, new, False), (new, old, True)):
        result = compare_pdfs(first(tmp_path / "a.pdf", one), again(tmp_path / "b.pdf", two))
        change, = result["pages"][0]["changes"]
        turned = [f"{line.split('：')[0] + '：' if '：' in line else ''}{line.split('：')[-1].split(' → ')[1]} → {line.split('：')[-1].split(' → ')[0]}" for line in lines]
        assert change["block"] and sorted(change["alert"][1:]) == sorted(turned if back else lines), change["alert"]
        report = build_compare_report_html(result)
        assert ("本段包含重要數值變更" in report) == bool(lines) and all(line in report for line in change["alert"])


@pytest.mark.parametrize("new_text", [FIRST, AGAIN])
def test_an_arrow_drawn_on_a_page_is_found(tmp_path, new_text):
    """A bent arrow over a paragraph, also when words on the same page have changed. v1.1.13 did not tell of it."""
    old, plain = _paragraphs(tmp_path / "old.pdf", FIRST), _paragraphs(tmp_path / "plain.pdf", new_text)
    curve = [[0.28 + 0.24 * t, 0.235 - 0.17 * t + 0.08 * t * t] for t in (n / 32 for n in range(33))]
    x, y = curve[-1]
    new = tmp_path / "new.pdf"
    apply_annotations(plain, new, [dict(type="ink", page_index=0, stroke_width=1.5, color="#E11D48",
                                        points=[*curve, [x - 0.018, y - 0.007], [x, y], [x - 0.018, y + 0.009]])])
    boxes = [box for chg in compare_pdfs(old, new)["pages"][0]["changes"] if chg["kind"] == "visual" for box in chg["new_boxes"]]
    assert boxes and min(b["nx"] for b in boxes) < 0.3 and max(b["nx"] + b["nw"] for b in boxes) > 0.5
    assert not any(chg["kind"] == "visual" for chg in compare_pdfs(old, plain)["pages"][0]["changes"])
