"""Letters that are selected on the screen are where the document shows them, however wide the text is spaced."""
import io
import re

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from foldpdf import fonts
from foldpdf.editor_ops import extract_page_text_blocks, reader_text
from tests.pdfium_guard import picture
from tests.test_speech import App, browser_test
from tests.until import until

TITLE = "範例文件管理措施及紀錄申報辦法"
PITCHES = (20, 22, 24, 26, 30)

PLACES = """() => {
  const wrap = document.querySelector('.preview-canvas-wrap'), page = wrap.getBoundingClientRect(), scale = page.width / 595;
  return [...wrap.querySelectorAll('.reader-line')].map((line) => {
    const out = [], walk = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) for (let i = 0; i < n.data.length; i++) {
      if (n.data[i] === ' ') continue;
      const range = document.createRange(); range.setStart(n, i); range.setEnd(n, i + 1);
      const box = range.getBoundingClientRect();
      out.push([n.data[i], (box.left - page.left) / scale, (box.right - page.left) / scale]);
    }
    return out;
  });
}"""


def spaced(path):
    """Each letter placed on its own, as in justified or widened titles from Word"""
    pdfmetrics.registerFont(TTFont("PlaceKai", "foldpdf/assets/fonts/LXGWWenKaiTC-Regular.ttf"))
    c = Canvas(str(path), pagesize=(595, 842))
    c.setFont("PlaceKai", 20)
    for row, pitch in enumerate(PITCHES):
        for i, ch in enumerate(TITLE):
            c.drawString(72 + i * pitch, 760 - 40 * row, ch)
    c.save()
    return path


@browser_test
@pytest.mark.parametrize("density", [1, 1.5])
def test_selected_letters_are_where_the_page_shows_them(tmp_path, density):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        url = app.page.url
        page = app.browser.new_context(viewport={"width": 2560, "height": 1300}, device_scale_factor=density).new_page()
        page.goto(url)
        # Not every computer has a font with narrow spaces.
        page.add_style_tag(content='.reader-text span, .reader-text i { font-family: "DejaVu Sans Mono", "Noto Sans TC", sans-serif !important; }')
        expect(page.locator("#splash-overlay")).to_be_hidden(timeout=20000)
        expect(page.locator(".reader-text .rseg").first).to_be_attached()
        page.wait_for_timeout(500)
        lines = page.evaluate(PLACES)
        assert len(lines) == len(PITCHES)
        for pitch, line in zip(PITCHES, lines):
            # Letters that stand close together share the little space between them.
            near = 1 if pitch - 20 > 3 else pitch - 19.5
            assert "".join(ch for ch, *_ in line) == TITLE
            for i, (_, left, right) in enumerate(line):
                assert abs(left - 72 - i * pitch) < near and abs(right - 92 - i * pitch) < near, (pitch, i, left, right)
        # With the mouse: from the second letter to the fourth
        box = page.locator(".preview-canvas-wrap").first.bounding_box()
        scale, y = box["width"] / 595, box["y"] + (842 - 760 + 40 * 3 - 7) * box["width"] / 595
        page.mouse.move(box["x"] + (72 + 26 + 1) * scale, y)
        page.mouse.down()
        page.mouse.move(box["x"] + (72 + 26 * 3 + 19) * scale, y, steps=8)
        page.mouse.up()
        assert page.evaluate("getSelection().toString()").replace(" ", "").replace("\n", "") == TITLE[1:4]


def test_every_letter_of_a_spaced_line_has_its_own_place(tmp_path):
    line = reader_text(spaced(tmp_path / "a.pdf"), 0, None, 0)["blocks"][3]
    letters = [seg for seg in line["segs"] if seg[0].strip()]
    assert [round(seg[1] * 595) for seg in letters] == [72 + 26 * i for i in range(len(TITLE))]
    assert all(abs(seg[2] * 595 - 20) < 0.1 for seg in letters)
    assert "".join(seg[0] for seg in line["segs"]) == line["text"]


def test_font_names_of_older_documents_are_understood():
    assert fonts.document_font_name("標楷體".encode("cp950")) == "標楷體"
    assert fonts.document_font_name("ABCDEF+標楷體".encode()) == "標楷體"
    assert fonts.document_font_name("@新細明體".encode("cp950")) == "新細明體"
    assert fonts.document_font_name(b"BCDEEE+DFKaiShu-SB-Estd-BF") == "DFKaiShu-SB-Estd-BF"


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """A computer with more fonts than anyone needs, and 標楷體 far behind in the alphabet"""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    folder = tmp_path / "Fonts"
    folder.mkdir()

    def font(file, names):
        build = FontBuilder(1000, isTTF=True)
        build.setupGlyphOrder([".notdef", "A"])
        build.setupCharacterMap({65: "A"})
        pen = TTGlyphPen(None)
        for i, at in enumerate(((0, 0), (0, 700), (500, 700))):
            (pen.lineTo if i else pen.moveTo)(at)
        pen.closePath()
        build.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "A": pen.glyph()})
        build.setupHorizontalMetrics({".notdef": (500, 0), "A": (500, 0)})
        build.setupHorizontalHeader(ascent=800, descent=-200)
        build.setupNameTable(names)
        build.setupOS2()
        build.setupPost()
        build.save(folder / file)

    for i in range(200):
        font(f"a{i:03}.ttf", {"familyName": f"Aaa {i}", "styleName": "Regular"})
    font("kaiu.ttf", {"familyName": {"en": "DFKai-SB", "zh-Hant-TW": "標楷體"}, "styleName": "Regular",
                      "psName": "DFKaiShu-SB-Estd-BF"})
    monkeypatch.setattr(fonts, "_system_font_dirs", lambda: [folder])
    monkeypatch.setattr(fonts, "_CATALOG_CACHE", None)
    yield folder
    fonts._CATALOG_CACHE = None


def test_the_usual_fonts_of_windows_stand_in_for_missing_ones(monkeypatch):
    entry = lambda id, *names: dict(id=id, label=names[0], category="system", bold=False, keys={fonts._font_key(n) for n in names})
    ming, hei = entry("ming", "新細明體", "PMingLiU", "MingLiU"), entry("hei", "微軟正黑體", "Microsoft JhengHei")
    monkeypatch.setattr(fonts, "_CATALOG_CACHE", [ming, hei])
    assert fonts.default_font() == ("ming", False)
    for name, best in (("PMingLiU", "ming"), ("MingLiU", "ming"), ("STSong", "ming"), ("FZShuSong", "ming"), ("SimHei", "hei"),
                       ("HeitiTC", "hei"), ("ABCUnknown", "ming"), ("NotoSerifCJKtc-Regular", "builtin_noto_serif_tc")):
        assert fonts.match_font(name) == (best, False), name
    monkeypatch.setattr(fonts, "_CATALOG_CACHE", [hei])
    assert fonts.default_font() == ("builtin_noto_sans_tc", False)


def test_the_font_of_the_document_is_found_among_many(installed, tmp_path):
    kai = next(f for f in fonts.list_available_fonts() if f["label"] == "標楷體")
    assert len(fonts.list_available_fonts()) > 200
    for name in ("DFKaiShu-SB-Estd-BF", "DFKai-SB", "標楷體", "DFKaiShu-SB-Estd-BF,Bold", "BiauKai", "KaiTi"):
        assert fonts.match_font(name) == (kai["id"], False), name

    # A font nobody knows, and scans, which have none. Others stay with what looks like them.
    assert fonts.match_font("ABCUnknown")[0] == fonts.default_font()[0] == kai["id"]
    assert fonts.match_font("SourceHanSansTC-Regular")[0] == "builtin_noto_sans_tc"

    # Named in the code page of Windows, not embedded, as older programs write it
    pdf = pikepdf.new()
    name = pikepdf.Object.parse(b"/" + "".join(f"#{b:02X}" for b in "標楷體".encode("cp950")).encode())
    info = Dictionary(Type=Name.FontDescriptor, FontName=name, Flags=4, FontBBox=Array([0, -200, 1000, 900]),
                      ItalicAngle=0, Ascent=900, Descent=-200, CapHeight=700, StemV=80)
    inner = Dictionary(Type=Name.Font, Subtype=Name.CIDFontType2, BaseFont=name, DW=1000,
                       CIDSystemInfo=Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("CNS1"), Supplement=0),
                       FontDescriptor=pdf.make_indirect(info))
    page = pdf.add_blank_page(page_size=(400, 200))
    page.Resources = Dictionary(Font=Dictionary(F1=pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type0, BaseFont=name, Encoding=Name("/ETen-B5-H"),
        DescendantFonts=Array([pdf.make_indirect(inner)])))))
    page.Contents = pdf.make_stream(b"BT /F1 20 Tf 40 100 Td <" + "公文主旨".encode("cp950").hex().encode() + b"> Tj ET")
    pdf.save(tmp_path / "old.pdf")
    line = extract_page_text_blocks(tmp_path / "old.pdf", 0)["blocks"][0]
    assert (line["text"], line["font_id"]) == ("公文主旨", kai["id"])


@browser_test
def test_new_text_boxes_are_in_the_font_of_the_page(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    for name, file in (("PlaceKai", "LXGWWenKaiTC"), ("PlaceSerif", "NotoSerifTC")):
        pdfmetrics.registerFont(TTFont(name, f"foldpdf/assets/fonts/{file}-Regular.ttf"))
    c = Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    for font, rows in (("PlaceKai", 5), ("PlaceSerif", 5)):
        c.setFont("Helvetica", 12)
        c.drawString(72, 800, "A long line with many English words and numbers 0123456789, more than all others")
        c.setFont(font, 14)
        for i in range(rows):
            c.drawString(72, 760 - 24 * i, f"這一頁的第{i}行文字")
        c.showPage()
    c.showPage()  # An empty page
    c.save()
    with sync_playwright() as pw, App(pw, tmp_path / "a.pdf") as app:
        page = app.page

        def box(number, down=330):
            page.locator("#input-page-jump").fill(str(number))
            page.locator("#input-page-jump").press("Enter")
            page.wait_for_timeout(900)
            if page.evaluate("FoldPDFEditor.getMode()") != "textbox":
                page.click('#edit-rail [data-canvas-tool="textbox"]')
            layer = page.locator(".page-overlay-layer").nth(number - 1)
            area = layer.bounding_box()
            x, y = area["x"] + 200, max(area["y"], 130) + down
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 260, y + 60, steps=4)
            page.mouse.up()
            page.wait_for_timeout(400)
            return page.locator(".inline-textbox-input")

        fonts_now = lambda: [d["font_id"] for d in page.evaluate("FoldPDFEditor.annotationPayload()") if d["type"] == "textbox"]
        field = box(1)
        expect(field).to_have_css("font-family", re.compile("WenKai"))
        field.fill("甲")
        page.keyboard.press("Control+Enter")
        box(2).fill("乙")
        page.keyboard.press("Control+Enter")
        assert fonts_now() == ["builtin_lxgw_wenkai_tc", "builtin_noto_serif_tc"]
        box(3).fill("丙")
        page.keyboard.press("Control+Enter")
        assert fonts_now()[2] in ("builtin_lxgw_wenkai_tc", "builtin_noto_serif_tc")
        # What is picked for a text box is used for the next one as well.
        page.evaluate("""() => { const s = document.getElementById('fmt-font-select'); s.value = 'builtin_huninn';
          s.dispatchEvent(new Event('change', { bubbles: true })); }""")
        box(1, 430).fill("丁")
        page.keyboard.press("Control+Enter")
        assert fonts_now()[2:] == ["builtin_huninn", "builtin_huninn"]


@browser_test
def test_the_font_box_follows_the_line(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    for name, file in (("PlaceKai", "LXGWWenKaiTC"), ("PlaceSerif", "NotoSerifTC")):
        pdfmetrics.registerFont(TTFont(name, f"foldpdf/assets/fonts/{file}-Regular.ttf"))
    c = Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    c.setFont("PlaceSerif", 16)
    c.drawString(72, 780, "這是標題文字")
    c.drawString(72, 740, "1.2")  # The number is in another font than the words.
    c.setFont("PlaceKai", 16)
    c.drawString(98, 740, "數字後面的文字")
    c.setFont("MSung-Light", 16)
    c.drawString(72, 700, "電腦沒有的字型")
    c.save()
    with sync_playwright() as pw, App(pw, tmp_path / "a.pdf") as app:
        page, shown = app.page, app.page.locator("#font-preview-trigger")
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        for number, label in ((0, "思源宋體"), (1, "霞鶩文楷"), (2, "MSung-Light"), (0, "思源宋體")):
            page.locator(".overlay-text-block").nth(number).click()
            expect(shown).to_contain_text(label)
            page.keyboard.press("Escape")
        # A chosen font takes over.
        page.locator(".overlay-text-block").nth(2).click()
        shown.click()
        page.locator(".font-preview-row", has_text="粉圓體").click()
        expect(shown).to_contain_text("粉圓體")


@browser_test
def test_a_text_box_leaves_no_frame_on_the_page(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        page, box = app.page, app.page.locator(".kind-textbox")
        frame = lambda: box.evaluate("e => getComputedStyle(e).outlineStyle")
        page.click('#edit-rail [data-canvas-tool="textbox"]')
        page.wait_for_timeout(300)
        area = page.locator(".page-overlay-layer").first.bounding_box()
        x, y = area["x"] + 200, area["y"] + 560
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 260, y + 90, steps=4)
        page.mouse.up()
        page.keyboard.type("11")
        page.mouse.click(x + 400, y + 40)
        expect(box).to_have_count(1)
        assert "selected" not in box.get_attribute("class") and until(frame, lambda style: style == "none") == "none"
        page.mouse.move(x + 100, y + 60)  # It shows again when one gets near it.
        assert until(frame, lambda style: style == "dashed") == "dashed"
        assert page.evaluate("FoldPDFEditor.commitAnnotations()")
        saved = app.server.app_state.session.materialize_temp_pdf()
        image = picture(saved)
        saved.unlink()
        assert not any(g - r > 60 for r, g, _ in image.getdata())  # Nothing green


@browser_test
def test_the_buttons_of_boxes_and_notes_are_not_cut_off(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        page = app.page
        item = lambda kind, x, y, w, h: dict(id=kind + str(x), type=kind, page_index=0, nx=x, ny=y, nw=w, nh=h, text="33333",
                                             font_size=13, color="#8CFFDA" if kind == "note" else "#202124")
        tab = page.evaluate("document.querySelector('.doc-tab.active').dataset.tabId || ''")
        page.evaluate("([tab, drafts]) => FoldPDFEditor.importTabDraft(tab, { drafts, redactions: [] })",
                      [tab, [item("note", 0.2, 0.3, 0.3, 0.1), item("textbox", 0.2, 0.5, 0.3, 0.08), item("note", 0.7, 0, 0.3, 0.1)]])
        expect(page.locator(".kind-note")).to_have_count(2)
        page.evaluate("document.fonts.ready.then(() => new Promise((done) => setTimeout(done, 100)))")
        for box in page.locator(".overlay-draft-item").all():
            box.scroll_into_view_if_needed()
            box.hover()
            for button in (".draft-del-btn", ".draft-resize-handle"):
                # What is there at each side of the button is the button itself.
                assert box.locator(button).evaluate("""(e) => {
                  const b = e.getBoundingClientRect(), x = b.x + b.width / 2, y = b.y + b.height / 2;
                  return [[b.left + 2, y], [b.right - 2, y], [x, b.top + 2], [x, b.bottom - 2]]
                    .every(([px, py]) => document.elementFromPoint(px, py) === e);
                }"""), button


@browser_test
def test_the_colors_of_a_note_can_be_changed(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        page, note = app.page, app.page.locator(".kind-note")
        data = lambda: next(d for d in page.evaluate("FoldPDFEditor.annotationPayload()") if d["type"] == "note")
        page.click('#edit-rail [data-canvas-tool="note"]')
        page.wait_for_timeout(300)
        page.locator(".page-overlay-layer").first.click(position={"x": 200, "y": 500})
        expect(page.locator("#te-modal-bg-label")).to_have_text("便利貼底色")
        expect(page.locator("#te-modal-bg")).to_have_value("#fef08a")
        expect(page.locator("#te-modal-text")).to_be_focused()  # The dialog puts the cursor there, a moment after it opens.
        page.fill("#te-modal-text", "記得確認")
        page.fill("#te-modal-bg", "#8cffda")
        page.click("#btn-te-modal-ok")
        expect(note).to_have_css("background-color", "rgb(140, 255, 218)")
        page.click('#edit-rail [data-canvas-tool=""]')
        note.dblclick()
        expect(page.locator("#te-modal-bg")).to_have_value("#8cffda")
        expect(page.locator("#btn-te-modal-ok")).to_have_text("確定")
        expect(page.locator("#te-modal-text")).to_be_focused()
        small = note.locator(".note-content").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        page.fill("#te-modal-size", "16")
        page.fill("#te-modal-fg", "#cc0000")
        page.fill("#te-modal-bg", "#0000ff")
        page.click("#btn-te-modal-ok")
        expect(note).to_have_css("background-color", "rgb(0, 0, 255)")
        expect(note).to_have_css("color", "rgb(204, 0, 0)")
        size = lambda: note.locator(".note-content").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        assert until(size, lambda now: now > small * 1.4) > small * 1.4
        assert (data()["color"], data()["text_color"], data()["font_size"]) == ("#0000ff", "#cc0000", 16)
        assert page.evaluate("FoldPDFEditor.commitAnnotations()")
        saved = app.server.app_state.session.materialize_temp_pdf()
        seen = list(picture(saved).getdata())
        saved.unlink()
        assert sum(b > 200 and r < 60 for r, g, b in seen) > 2000 and any(r > 180 and b < 40 and g < 40 for r, g, b in seen)


@browser_test
def test_a_note_can_be_dragged_wider_while_typing(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        page, note, field = app.page, app.page.locator(".kind-note"), app.page.locator("#te-modal-text")
        data = lambda: next(d for d in page.evaluate("FoldPDFEditor.annotationPayload()") if d["type"] == "note")
        page.click('#edit-rail [data-canvas-tool="note"]')
        page.wait_for_timeout(300)
        page.locator(".page-overlay-layer").first.click(position={"x": 200, "y": 200})
        field.press_sequentially("第一次會議的重點")

        def drag(dx, dy):
            box = field.bounding_box()
            x, y = box["x"] + box["width"], box["y"] + box["height"]
            page.mouse.move(x - 5, y - 5)
            page.mouse.down()
            page.mouse.move(x - 5 + dx, y - 5 + dy, steps=6)
            page.mouse.up()
            now = field.bounding_box()
            # The corner stays under the pointer.
            assert abs(now["x"] + now["width"] - x - dx) < 3 and abs(now["y"] + now["height"] - y - dy) < 3
            return now["width"] / box["width"], now["height"] / box["height"]

        wider, taller = drag(120, 50)
        page.screenshot(path=str(tmp_path / "note.png"))
        page.click("#btn-te-modal-ok")
        assert abs(data()["nw"] - 0.24 * wider) < 0.01 and abs(data()["nh"] - 0.11 * taller) < 0.01
        page.click('#edit-rail [data-canvas-tool=""]')
        # Opened again it has that size. Nothing changes until it is dragged.
        nw, nh = data()["nw"], data()["nh"]
        note.dblclick()
        page.click("#btn-te-modal-ok")
        assert (data()["nw"], data()["nh"]) == (nw, nh)
        note.dblclick()
        narrower, _ = drag(-60, 0)
        page.click("#btn-te-modal-ok")
        assert abs(data()["nw"] - nw * narrower) < 0.01 and data()["nh"] == nh
        expect(note).to_have_count(1)


@browser_test
def test_a_note_can_be_resized_with_its_tool_in_hand(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        page, note = app.page, app.page.locator(".kind-note")
        page.click('#edit-rail [data-canvas-tool="note"]')
        page.wait_for_timeout(300)
        page.locator(".page-overlay-layer").first.click(position={"x": 200, "y": 160})
        page.fill("#te-modal-text", "111")
        page.click("#btn-te-modal-ok")

        def drag(place, dx, dy):
            box = note.bounding_box()
            x, y = place(box)
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + dx, y + dy, steps=6)
            page.mouse.up()
            now = note.bounding_box()
            expect(page.locator("#text-edit-modal")).to_be_hidden()
            return round(now["width"] - box["width"]), round(now["height"] - box["height"])

        corner = lambda b: (b["x"] + b["width"], b["y"] + b["height"])
        near = lambda got, want: all(abs(a - b) <= 2 for a, b in zip(got, want))
        # Smaller at once, not only after another tool was chosen
        assert near(drag(corner, -60, -70), (-60, -70)) and near(drag(corner, 90, 40), (90, 40))
        assert near(drag(lambda b: (b["x"] + b["width"] + 3, b["y"] + 20), 30, 25), (30, 0))
        assert near(drag(lambda b: (b["x"] + 30, b["y"] + b["height"] + 3), 25, 30), (0, 30))
        # Slightly beside the corner
        assert near(drag(lambda b: (b["x"] + b["width"] + 8, b["y"] + b["height"] + 8), 20, 20), (20, 20))


@browser_test
def test_the_look_of_a_note_is_remembered(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.workspace import _preferences

    good = {"color": "#8cffda", "text_color": "#cc0000", "font_id": "", "bg_opacity": 0.4, "font_size": 16}
    assert _preferences({"noteLook": good}) == {"noteLook": good}
    assert _preferences({"noteLook": {**good, "color": "red"}}) == _preferences({"noteLook": {**good, "font_size": True}}) == {}

    fields = ("font", "size", "fg", "bg", "opacity")
    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        page = app.page
        look = lambda: [page.locator("#te-modal-" + key).input_value() for key in fields]
        kept = lambda: app.server.app_state.workspace.prefs.get("noteLook")

        def add(y):
            page.locator(".page-overlay-layer").first.click(position={"x": 600, "y": y})
            expect(page.locator("#text-edit-modal")).to_be_visible()

        def confirm():
            page.fill("#te-modal-text", "記得")
            page.click("#btn-te-modal-ok")

        page.click('#edit-rail [data-canvas-tool="note"]')
        page.wait_for_timeout(500)
        add(60)
        plain = look()
        assert plain[1:] == ["11", "#1f2937", "#fef08a", "100"]
        field = page.locator("#te-modal-text")
        font = lambda: field.evaluate("e => [parseFloat(getComputedStyle(e).fontSize), getComputedStyle(e).fontFamily]")
        size, family = font()
        page.locator("#te-modal-size").fill("22")
        assert abs(font()[0] / size - 2) < 0.02  # At once
        page.select_option("#te-modal-font", "builtin_noto_serif_tc")
        assert font()[1] != family
        page.fill("#te-modal-fg", "#cc0000")
        page.fill("#te-modal-bg", "#8cffda")
        page.locator("#te-modal-opacity").fill("40")
        chosen = look()
        confirm()
        page.wait_for_function("true")
        assert next(d for d in page.evaluate("FoldPDFEditor.annotationPayload()"))["font_id"] == "builtin_noto_serif_tc"
        # Also after another tool, and when the program is opened again
        page.click('#edit-rail [data-canvas-tool=""]')
        page.click('#edit-rail [data-canvas-tool="note"]')
        add(300)
        assert look() == chosen
        page.wait_for_timeout(300)
        assert kept()["font_id"] == "builtin_noto_serif_tc" and kept()["color"] == "#8cffda"
        # The plain look is only kept when the note is added.
        page.click("#btn-te-modal-reset")
        assert look() == plain
        page.click("#btn-te-modal-cancel")
        add(300)
        assert look() == chosen
        page.click("#btn-te-modal-reset")
        confirm()
        page.wait_for_timeout(300)
        assert kept()["font_id"] == "" and kept()["bg_opacity"] == 1
        add(500)
        assert look() == plain


@browser_test
def test_a_note_looks_the_same_before_and_after_saving(tmp_path):
    from PIL import Image, ImageChops
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        page = app.page
        page.click('#edit-rail [data-canvas-tool="note"]')
        page.wait_for_timeout(500)
        page.locator(".page-overlay-layer").first.click(position={"x": 200, "y": 160})
        page.fill("#te-modal-text", "便利貼的內容比較長，會自動換行，也看得到底下的文字")
        page.fill("#te-modal-bg", "#8cffda")
        page.locator("#te-modal-opacity").fill("40")
        assert page.locator("#te-modal-opacity-value").inner_text() == "40%"
        page.fill("#te-modal-size", "14")
        page.click("#btn-te-modal-ok")
        page.click('#edit-rail [data-canvas-tool=""]')
        page.keyboard.press("Escape")
        assert page.evaluate("FoldPDFEditor.annotationPayload()")[0]["bg_opacity"] == 0.4

        def shot():
            page.mouse.move(700, 810)
            page.evaluate("document.getElementById('reader-scroll').scrollTop = 0")
            page.wait_for_timeout(700)
            box = page.locator(".page-overlay-layer").first.bounding_box()
            return Image.open(io.BytesIO(page.screenshot(clip=dict(x=box["x"] + 180, y=box["y"] + 140, width=340, height=300)))).convert("RGB")

        before = shot()
        assert page.evaluate("FoldPDFEditor.commitAnnotations()")
        page.wait_for_timeout(1200)
        # Letters are drawn a little differently, areas and places are the same.
        small = lambda image: image.resize((34, 30), Image.BOX)
        apart = lambda: max(max(pixel) for pixel in ImageChops.difference(small(before), small(shot())).getdata())
        assert until(apart, lambda most: most < 60) < 60


@browser_test
def test_the_opening_screen_does_not_wait_for_the_fonts(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, spaced(tmp_path / "a.pdf")) as app:
        page, asked = app.page, []
        page.route("**/api/info*", lambda route: asked.append(route))  # Never answered
        page.reload()
        expect(page.locator("#splash-overlay")).to_be_hidden(timeout=4000)
        expect(page.locator(".page-overlay-layer").first).to_be_visible()
        assert asked
        for route in asked:
            route.abort()
        app.errors.clear()
