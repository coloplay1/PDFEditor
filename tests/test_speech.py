"""Reading aloud: what is said, in which order, by which voice, and what is marked on the page.

A stand-in for the voices of Windows writes down what it is asked to say.
"""
import os

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from foldpdf.server import FoldPDFServer
from foldpdf.workspace import _preferences

browser_test = pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
pdfmetrics.registerFont(UnicodeCIDFont("MSung-Light"))

ENGINE = """(() => {
  const voice = (name, lang, localService = true) => ({ name, lang, localService, voiceURI: name, default: false });
  const engine = new EventTarget();
  window.said = []; window.now = null; window.auto = true;
  engine.list = [voice("Microsoft David - English (United States)", "en-US"),
    voice("Microsoft HsiaoChen Online (Natural) - Chinese (Taiwan)", "zh-TW", false),
    voice("Microsoft Huihui - Chinese (Simplified, PRC)", "zh-CN"),
    voice("Microsoft Hanhan - Chinese (Traditional, Taiwan)", "zh-TW")];
  engine.getVoices = () => engine.list;
  engine.speak = (u) => {
    window.now = u; said.push([u.text, u.voice?.name.split(" ")[1], u.rate]);
    setTimeout(() => { if (window.now !== u) return; u.onstart?.({}); if (window.auto) finish(); }, 5);
  };
  window.finish = () => { const u = window.now; window.now = null; u?.onend?.({}); };
  engine.cancel = () => { const u = window.now; window.now = null; if (u) setTimeout(() => u.onerror?.({ error: "canceled" }), 1); };
  Object.defineProperty(window, "speechSynthesis", { value: engine });
  window.SpeechSynthesisUtterance = function (text) { this.text = text; };
})();"""


def make(path, pages, size=A4):
    """Pages as lists of (x, y from the top, size, text)"""
    c = Canvas(str(path), pagesize=size)
    for page in pages:
        for x, y, font, text in page:
            c.setFont("MSung-Light", font)
            c.drawString(x, size[1] - y, text)
        c.showPage()
    c.save()
    return path


class App:
    def __init__(self, playwright, *paths):
        from playwright.sync_api import expect

        self.server = FoldPDFServer()
        for path in paths:
            self.server.app_state.open_in_new_tab(path)
        self.errors = []
        self.browser = playwright.chromium.launch(channel="chrome")
        self.context = self.browser.new_context(viewport={"width": 1400, "height": 820})
        self.context.add_init_script(ENGINE)
        self.page = self.context.new_page()
        self.page.set_default_timeout(12000)
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.goto(self.server.start())
        expect(self.page.locator("#splash-overlay")).to_be_hidden()
        if paths:
            expect(self.page.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")

    def __enter__(self):
        return self

    def __exit__(self, *failed):
        self.browser.close()
        self.server.stop()
        assert failed[0] or not self.errors, self.errors

    def said(self, frame=None):
        return [text for text, *_ in (frame or self.page).evaluate("said")]

    def read(self, scope="on"):
        from playwright.sync_api import expect

        self.page.evaluate("said.length = 0")
        if not self.page.locator("#speech-bar").is_visible():
            self.page.click("#btn-speech")
        self.page.select_option("#speech-scope", scope)
        self.page.click("#speech-play")
        expect(self.page.locator("#speech-stop")).to_be_disabled()
        return self.said()


def test_settings_for_reading_are_checked():
    assert _preferences({"speechRate": 1.44, "speechVoice": "Hanhan"}) == {"speechRate": 1.4, "speechVoice": "Hanhan"}
    assert _preferences({"speechRate": 9, "speechVoice": 3}) == _preferences({"speechRate": True, "speechVoice": "x" * 300}) == {}


@browser_test
def test_lines_become_sentences_without_headers_and_page_numbers(tmp_path):
    from playwright.sync_api import sync_playwright

    pages = []
    for n in (1, 2, 3):
        pages.append([
            (60, 40, 9, f"測試公司 內部文件 {n}"),
            (60, 100, 18, f"第{'一二三'[n - 1]}章 標題"),
            (60, 140, 12, "這是第一句話，因為句子很長所以會排到下一行才結束，這裡還沒有完，要一直寫到這一行的"),
            (60, 158, 12, "最右邊。第二句話在同一段！"),
            (60, 190, 12, "The report was sent by Mr. Chen. It has a hyphen-"),
            (60, 208, 12, "ated word and 3.14 inside."),
            (60, 240, 12, "目錄項目........................ 12"),
            (290, 810, 9, f"- {n} -"),
        ])
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", pages)) as app:
        said = app.read("page")
        assert said[:3] == ["第一章 標題", "這是第一句話，因為句子很長所以會排到下一行才結束，這裡還沒有完，要一直寫到這一行的最右邊。", "第二句話在同一段！"]
        assert [s.strip() for s in said[3:5]] == ["The report was sent by Mr. Chen.", "It has a hyphenated word and 3.14 inside."]
        assert "目錄項目" in said[5] and "..." not in "".join(said)
        assert not any("測試公司" in s or s.strip() == "- 1 -" for s in said)
        voices = {text.strip(): voice for text, voice, _ in app.page.evaluate("said")}
        assert voices["第一章 標題"] == "Hanhan" and voices["The report was sent by Mr. Chen."] == "David"
        assert [s for s in app.read("on") if "章" in s] == ["第一章 標題", "第二章 標題", "第三章 標題"]


@browser_test
def test_columns_are_read_one_after_the_other_and_tables_by_row(tmp_path):
    from playwright.sync_api import sync_playwright

    left = [f"左欄第{n}行有很多字可以唸出來" for n in "一二三四五"]
    right = [f"右欄第{n}行有很多字可以唸出來" for n in "一二三四五"]
    page = [(60, 100, 20, "橫跨兩欄的大標題寫在整個頁面的最上面")]
    page += [(60, 150 + 18 * i, 12, t) for i, t in enumerate(left)] + [(320, 150 + 18 * i, 12, t) for i, t in enumerate(right)]
    page += [(60, 300, 12, "欄位下面的一整行說明文字也要在最後才唸，寬度橫跨左右兩個欄位的所有範圍")]
    table = [(60 + 160 * c, 400 + 20 * r, 12, f"{'甲乙丙'[c]}{r + 1}") for r in range(4) for c in range(3)]
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", [page + table])) as app:
        text = "".join(app.read("page"))
        order = [text.index(t) for t in ["橫跨兩欄", *left, *right, "欄位下面", "甲1", "乙1", "丙1", "甲2", "丙4"]]
        assert order == sorted(order)


@browser_test
def test_playing_pausing_and_marking(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    pages = [[(60, 100 + 30 * i, 14, f"第{p}頁的第{i + 1}個句子。") for i in range(4)] for p in (1, 2, 3)]
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", pages)) as app:
        page = app.page
        page.evaluate("window.auto = false")
        page.keyboard.press("Control+Shift+U")
        expect(page.locator("#speech-play")).to_have_attribute("title", "暫停")
        first = page.locator('.reader-page-item[data-uid]').nth(0)
        mark = page.locator(".speech-layer i")
        expect(mark).to_have_count(1)
        line = first.locator(".reader-text span").first.bounding_box()
        box = mark.bounding_box()
        assert abs(box["y"] - line["y"]) < 6 and abs(box["x"] - line["x"]) < 4 and box["width"] > 80
        page.wait_for_function("said.length === 1")

        # Next, back, and a pause that goes on where it was
        page.click("#speech-next")
        page.wait_for_function("said.at(-1)[0] === '第1頁的第2個句子。'")
        page.click("#speech-prev")
        page.wait_for_function("said.at(-1)[0] === '第1頁的第1個句子。'")
        page.evaluate("window.now.onboundary({ charIndex: 5 })")
        page.keyboard.press("Control+Shift+U")
        expect(page.locator("#speech-play")).to_have_attribute("title", "繼續朗讀")
        assert page.evaluate("window.now") is None
        count = page.evaluate("said.length")
        page.wait_for_timeout(300)
        assert page.evaluate("said.length") == count
        page.click("#speech-play")
        page.wait_for_function(f"said.length === {count + 1}")

        # Another speed is heard at once and is kept.
        page.locator("#speech-rate").fill("1.5")
        page.wait_for_function("said.at(-1)[2] === 1.5")
        expect(page.locator("#speech-rate-label")).to_have_text("1.5×")
        page.wait_for_timeout(300)
        assert app.server.app_state.workspace.prefs["speechRate"] == 1.5

        # The view turns to the next page together with the voice.
        for _ in range(4):
            page.evaluate("finish()")
            page.wait_for_timeout(120)
        expect(page.locator("#speech-where")).to_have_text("第 2 頁")
        expect(page.locator("#input-page-jump")).to_have_value("2")
        expect(mark).to_be_in_viewport()
        # Someone who scrolls away is not pulled back, but can go back.
        page.locator("#reader-scroll").evaluate("e => e.scrollTop = e.scrollHeight")
        page.wait_for_timeout(500)
        before = page.locator("#reader-scroll").evaluate("e => e.scrollTop")
        page.evaluate("finish()")
        page.wait_for_timeout(300)
        assert page.locator("#reader-scroll").evaluate("e => e.scrollTop") == before
        page.click("#speech-where")
        expect(mark).to_be_in_viewport()

        page.click("#speech-stop")
        expect(mark).to_have_count(0)
        page.select_option("#speech-scope", "custom")
        page.fill("#speech-range", "3, 1")
        page.evaluate("said.length = 0; window.auto = true")
        page.click("#speech-play")
        expect(page.locator("#speech-stop")).to_be_disabled()
        assert [s[1] for s in app.said()] == list("33331111")


@browser_test
def test_reading_a_selection_or_from_a_place(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    pages = [[(60, 100 + 30 * i, 14, f"第{p}頁的第{i + 1}個句子。") for i in range(4)] for p in (1, 2)]
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", pages)) as app:
        page = app.page
        line = page.locator(".reader-text span", has_text="第1頁的第3個句子。")
        box = line.bounding_box()
        page.mouse.click(box["x"] + 40, box["y"] + 6, button="right")
        page.locator(".ctx-item", has_text="朗讀").click()
        page.locator(".ctx-item", has_text="從這裡開始").click()
        expect(page.locator("#speech-bar")).to_be_visible()
        page.wait_for_function("said.length > 0")
        expect(page.locator("#speech-stop")).to_be_disabled()
        assert app.said() == ["第1頁的第3個句子。", "第1頁的第4個句子。"] + [f"第2頁的第{i}個句子。" for i in range(1, 5)]

        page.evaluate("said.length = 0")
        page.locator("#reader-scroll").evaluate("e => e.scrollTop = 0")
        page.wait_for_timeout(500)
        box = line.bounding_box()
        line.evaluate("e => getSelection().selectAllChildren(e)")
        page.mouse.click(box["x"] + 40, box["y"] + 6, button="right")
        page.click("#pdf-context-menu [data-do=speak]")
        page.wait_for_function("said.length > 0")
        expect(page.locator("#speech-stop")).to_be_disabled()
        assert app.said() == ["第1頁的第3個句子。"]


@browser_test
def test_only_what_the_mouse_has_selected_is_read(tmp_path):
    """The play button began at the top of the page, whatever was selected."""
    from playwright.sync_api import expect, sync_playwright

    pages = [[(60, 100 + 30 * i, 14, f"第{p}頁的第{i + 1}個句子，後面還有字。") for i in range(6)] for p in (1, 2)]
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", pages)) as app:
        page = app.page
        page.click('#edit-rail [data-canvas-tool=""]')
        spans = page.locator(".reader-page-item").first.locator(".reader-text span")

        def select(first, last, a=0.0, b=1.0):
            start, end = spans.nth(first).bounding_box(), spans.nth(last).bounding_box()
            page.mouse.move(start["x"] + start["width"] * a + 1, start["y"] + start["height"] / 2)
            page.mouse.down()
            page.mouse.move(end["x"] + end["width"] * b - 1, end["y"] + end["height"] / 2, steps=6)
            page.mouse.up()
            page.wait_for_timeout(150)

        def spoken():
            page.wait_for_function("said.length > 0")
            expect(page.locator("#speech-stop")).to_be_disabled()
            said = app.said()
            page.evaluate("said.length = 0")
            return said

        # The speaker reads a selection at once.
        select(2, 3)
        page.click("#btn-speech")
        assert spoken() == ["第1頁的第3個句子，後面還有字。", "第1頁的第4個句子，後面還有字。"]
        expect(page.locator("#speech-scope")).to_have_value("picked")
        expect(page.locator("#speech-scope option:checked")).to_have_text("選取的文字")
        # The same again with the play button, although that has been pressed since
        page.click("#speech-play")
        assert len(spoken()) == 2

        # A part of a line, marked where it is
        page.evaluate("window.auto = false")
        select(4, 4, a=0.5)
        page.keyboard.press("Control+Shift+U")
        page.wait_for_function("said.length === 1")
        (text,) = app.said()
        assert text.endswith("後面還有字。") and len(text) < 11
        mark, line = page.locator(".speech-layer i").bounding_box(), spans.nth(4).bounding_box()
        assert abs(mark["x"] - line["x"] - line["width"] / 2) < 16 and abs(mark["y"] - line["y"]) < 6
        # Paused, and something else is selected: that is read, and not the rest of the former.
        page.click("#speech-play")
        select(0, 0)
        page.click("#speech-play")
        page.wait_for_function("said.at(-1)[0] === '第1頁的第1個句子，後面還有字。'")
        page.click("#speech-stop")

        # Without a selection it is the page again.
        page.evaluate("window.auto = true; said.length = 0")
        page.locator(".reader-page-item").first.locator(".preview-canvas-wrap").click(position={"x": 300, "y": 500})
        expect(page.locator("#speech-scope")).to_have_value("on")
        page.click("#speech-play")
        assert len(spoken()) == 12


@browser_test
def test_yating_reads_everything_where_it_is_installed(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    path = make(tmp_path / "a.pdf", [[(60, 100, 14, "這裡有一個句子。"), (60, 160, 14, "This is an English sentence.")]])
    with sync_playwright() as pw, App(pw, path) as app:
        app.server.app_state.workspace.preferences({"speechVoice": "Microsoft Hanhan - Chinese (Traditional, Taiwan)"})
        page = app.page
        page.evaluate("""speechSynthesis.list.push({ name: "Microsoft Yating - Chinese (Traditional, Taiwan)", lang: "zh-TW",
          localService: true, voiceURI: "yating" })""")
        app.read("page")
        assert [voice for _, voice, _ in page.evaluate("said")] == ["Yating", "Yating"]
        expect(page.locator("#speech-voice")).to_be_hidden()


@browser_test
def test_a_turned_page_and_unsaved_edits(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    page_lines = [(60, 100 + 40 * i, 16, f"原本的第{i + 1}個句子。") for i in range(3)]
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", [page_lines])) as app:
        page = app.page
        page.keyboard.press("Control+h")
        page.fill("#find-query", "本的第2個")
        page.fill("#replace-value", "來改過的")
        expect(page.locator("#replace-one")).to_be_enabled()
        page.click("#replace-one")
        page.wait_for_function("FoldPDFEditor.pending().edits === 1")
        page.click("#find-close")
        said = app.read("page")
        assert said == ["原本的第1個句子。", "原來改過的句子。", "原本的第3個句子。"]

    with sync_playwright() as pw, App(pw, make(tmp_path / "b.pdf", [page_lines])) as app:
        page = app.page
        page.evaluate("window.auto = false")
        page.locator(".reader-page-item").first.locator(".preview-canvas-wrap").click(button="right", position={"x": 300, "y": 400})
        page.locator(".ctx-item", has_text="旋轉").click()
        page.locator(".ctx-item", has_text="向右旋轉").click()
        expect(page.locator(".reader-text span").first).to_be_visible()
        page.wait_for_timeout(500)
        page.click("#btn-speech")
        page.click("#speech-play")
        mark = page.locator(".speech-layer i")
        expect(mark).to_have_count(1)
        box, line = mark.bounding_box(), page.locator(".reader-text span").first.bounding_box()
        assert box["height"] > box["width"]
        assert abs(box["x"] + box["width"] / 2 - line["x"] - line["width"] / 2) < 8 and abs(box["y"] - line["y"]) < 6


@browser_test
def test_only_one_document_is_read_at_a_time(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    paths = [make(tmp_path / f"{n}.pdf", [[(60, 100 + 30 * i, 14, f"{n}文件的第{i + 1}個句子。") for i in range(4)]]) for n in "ab"]
    with sync_playwright() as pw, App(pw, *paths) as app:
        page = app.page
        page.locator("#doc-tabs-strip .doc-tab", has_text="a.pdf").click()
        expect(page.locator(".doc-tab.active")).to_contain_text("a.pdf")
        page.locator("#doc-tabs-strip .doc-tab", has_text="b.pdf").click(button="right")
        page.locator(".ctx-item", has_text="加入分割").first.click()
        right = page.frame_locator("#split-pane-frame")
        expect(right.locator(".preview-canvas-wrap").first).to_be_visible()
        frame = page.locator("#split-pane-frame").element_handle().content_frame()
        page.evaluate("window.auto = false")
        frame.evaluate("window.auto = false")
        page.locator(".split-half-left").click()
        page.click("#btn-speech")
        page.click("#speech-play")
        page.wait_for_function("said.length === 1")
        page.locator(".split-half-right").click()
        page.keyboard.press("Control+Shift+U")
        expect(right.locator("#speech-bar")).to_be_visible()
        frame.wait_for_function("said.length === 1")
        assert app.said(frame) == ["b文件的第1個句子。"]
        expect(page.locator("#speech-play")).to_have_attribute("title", "繼續朗讀")
        assert page.evaluate("window.now") is None

        # Another window begins to read.
        app.server.app_state.speech_elsewhere += 1
        expect(right.locator("#speech-play")).to_have_attribute("title", "繼續朗讀")
        # Closing the split or changing the tab ends it.
        page.click("#btn-split-view")
        page.click("#btn-split-close")
        expect(page.locator("#speech-bar")).to_be_hidden()


@browser_test
def test_what_is_missing_is_explained(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    path = make(tmp_path / "a.pdf", [[(60, 100, 14, "這裡有一個句子。")], []])
    with sync_playwright() as pw, App(pw, path) as app:
        page = app.page
        page.click("#btn-speech")
        # Voices that send the text to a server are not offered.
        assert page.locator("#speech-voice option").all_inner_texts() == [
            "自動選擇聲音", "Hanhan（中文（台灣））", "Huihui（中文（中國））", "David（英文（美國））"]
        expect(page.locator("#speech-hint")).to_be_hidden()
        page.select_option("#speech-scope", "custom")
        page.fill("#speech-range", "9")
        page.click("#speech-play")
        expect(page.locator("#toast-stack, .toast").first).to_contain_text("請輸入正確的頁碼")
        page.fill("#speech-range", "2")
        page.click("#speech-play")
        expect(page.locator("#speech-hint")).to_contain_text("沒有可以朗讀的文字")
        page.evaluate("speechSynthesis.list.splice(1); speechSynthesis.dispatchEvent(new Event('voiceschanged'))")
        expect(page.locator("#speech-hint")).to_contain_text("沒有中文語音")
        page.select_option("#speech-scope", "all")
        page.click("#speech-play")
        expect(page.locator("#speech-hint")).to_contain_text("沒有中文語音")
        assert app.said() == []


@browser_test
def test_the_save_button_stays_in_sight_in_the_smallest_window(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", [[(60, 100, 14, "一")], [(60, 100, 14, "二")]])) as app:
        page = app.page
        for step in ("one page", "two pages"):
            if step == "two pages":
                page.set_viewport_size({"width": 1400, "height": 700})
                page.click("#btn-two-page")
            for width in (944, 1000, 1080, 1100, 1200, 1212, 1220, 1240, 1242, 1280, 1366):
                page.set_viewport_size({"width": width, "height": 700})
                page.wait_for_timeout(100)
                right = page.evaluate("Math.max(...[...document.querySelectorAll('.actionbar button')].map(b => b.getBoundingClientRect().right))")
                assert right <= width, (step, width, right)
                assert page.locator("#btn-speech").is_visible()


def boxed(path, draw, size=A4):
    """A page drawn with frames: draw(text, frame) with positions from the top left"""
    c = Canvas(str(path), pagesize=size)

    def text(x, y, font, words):
        c.setFont("MSung-Light", font)
        c.setFillGray(0)
        c.drawString(x, size[1] - y, words)

    def frame(x, y, w, h, fill=False):
        c.setFillGray(.93)
        c.rect(x, size[1] - y - h, w, h, stroke=1, fill=int(fill))

    draw(text, frame)
    c.save()
    return path


def in_order(said, *parts):
    text = "".join(said)
    places = [text.index(part) for part in parts]
    assert places == sorted(places), text


def cards(text, frame, framed=True):
    text(60, 90, 20, "三個方案的比較說明")
    for n, x in enumerate((50, 220, 390)):
        for row, y in enumerate((120, 330)):
            name = "甲乙丙丁戊己"[row * 3 + n]
            if framed:
                frame(x, y, 155, 190, fill=n % 2)
            text(x + 10, y + 30, 15, f"{name}方案")
            for i in range(4):
                text(x + 10, y + 60 + 18 * i, 11, f"{name}的第{i + 1}行內容")
    text(60, 560, 12, "以上內容僅供參考，實際情形以現場公告為準。")


@browser_test
@pytest.mark.parametrize("framed", [True, False])
def test_blocks_side_by_side_are_read_one_after_the_other(tmp_path, framed):
    """They were read straight across, one line of each block at a time."""
    from playwright.sync_api import expect, sync_playwright

    path = boxed(tmp_path / "a.pdf", lambda text, frame: cards(text, frame, framed))
    with sync_playwright() as pw, App(pw, path) as app:
        said = app.read("page")
        for name in "甲乙丙丁戊己":
            in_order(said, "三個方案", f"{name}方案", *[f"{name}的第{i}行" for i in (1, 2, 3, 4)], "以上內容")
            block = "".join(said)[("".join(said)).index(f"{name}方案"):][:31]
            assert not set(block) & (set("甲乙丙丁戊己") - {name})
        in_order(said, *[f"{name}方案" for name in "甲乙丙丁戊己"])

        # One block from the menu, and a selection that does not take the lines beside it
        page = app.page
        page.locator("#reader-scroll").evaluate("e => e.scrollTop = 0")
        page.wait_for_timeout(500)
        line = page.locator(".reader-text span", has_text="乙的第2行內容").bounding_box()
        page.evaluate("said.length = 0")
        page.mouse.click(line["x"] + 20, line["y"] + 5, button="right")
        page.locator(".ctx-item", has_text="朗讀").click()
        page.locator(".ctx-item", has_text="只唸這個區塊").click()
        page.wait_for_function("said.length > 0")
        expect(page.locator("#speech-stop")).to_be_disabled()
        assert "".join(app.said()) == "乙方案" + "".join(f"乙的第{i}行內容" for i in (1, 2, 3, 4))
        page.locator("#reader-scroll").evaluate("e => e.scrollTop = 0")
        page.wait_for_timeout(500)
        first, last = (page.locator(".reader-text span", has_text=f"甲的第{i}行內容").bounding_box() for i in (1, 3))
        page.evaluate("said.length = 0")
        page.mouse.move(first["x"] + 1, first["y"] + 5)
        page.mouse.down()
        page.mouse.move(last["x"] + last["width"] - 1, last["y"] + 5, steps=5)
        page.mouse.up()
        page.keyboard.press("Control+Shift+U")
        page.wait_for_function("said.length > 0")
        expect(page.locator("#speech-stop")).to_be_disabled()
        assert "".join(app.said()) == "甲的第1行內容甲的第2行內容甲的第3行內容"
        assert "乙" not in page.evaluate("getSelection().toString()")


@browser_test
def test_two_blocks_of_details_and_a_framed_table(tmp_path):
    from playwright.sync_api import sync_playwright

    def draw(text, frame):
        text(60, 90, 18, "企業服務報價單")
        for i, (a, b) in enumerate([("客戶名稱：星辰實業股份有限公司", "報價單號：第二零二六之八號"), ("聯絡人員：王小明先生（虛構）", "報價日期：十二月二十一日"),
                                    ("公司地址：範例市範例路一段一號", "有效期限：三十個日曆天內")]):
            text(60, 130 + 20 * i, 11, a)
            text(330, 130 + 20 * i, 11, b)
        frame(55, 210, 480, 100)
        for r, row in enumerate([("項目", "規格說明", "金額"), ("軟體授權", "桌面版五十席", "六萬元"), ("教育訓練", "兩小時實作", "二萬元"), ("合計", "", "八萬元")]):
            frame(55, 210 + 25 * r, 480, 25, fill=r == 0)
            for x, cell in zip((65, 220, 440), row):
                if cell:
                    text(x, 227 + 25 * r, 11, cell)
        text(60, 360, 12, "付款方式：")
        text(160, 360, 12, "月結三十天，以匯款方式支付，匯款手續費由付款的一方自行負擔，")
        text(160, 378, 12, "逾期未付款者依合約規定處理。")
        text(60, 410, 12, "備註：")
        text(160, 410, 12, "以上金額皆未含稅。")

    with sync_playwright() as pw, App(pw, boxed(tmp_path / "a.pdf", draw)) as app:
        said = app.read("page")
        assert "客戶名稱：星辰實業股份有限公司" in said and "聯絡人員：王小明先生（虛構）" in said  # With a pause between them
        in_order(said, "企業服務", "客戶名稱", "聯絡人員", "公司地址", "報價單號", "報價日期", "有效期限", "項目", "規格說明", "金額",
                 "軟體授權", "桌面版五十席", "六萬元", "教育訓練", "兩小時實作", "二萬元", "合計", "八萬元", "付款方式", "月結三十天", "逾期未付款", "備註", "以上金額")
