"""Forms and lines of text on pages that have been turned, moved, scaled or put together"""
import io
import math

import numpy as np
import pikepdf
import pypdf
import pytest
from pikepdf import Array, Dictionary, Name
from PIL import Image
from reportlab.pdfgen import canvas

from foldpdf.editor_ops import apply_annotations, extract_page_text_blocks, fill_form_fields, inspect_form_fields, text_turn, turn_pages
from foldpdf.pdf_engine import merge_files, normalize_page_sizes, render_page_png, split_pdf_extract
from tests.test_protection import open_it, plain, server  # noqa: F401
from tests.test_paragraphs import BODY, paragraph, setup_module, write  # noqa: F401
from tests.test_speech import App, browser_test, make
from tests.test_windows import post
from tests.until import at_rest, until

TURNS = (0, 90, 180, 270)
LINES = [(72, 90, 20, "合成文件的標題"), (72, 140, 14, "合約編號：TEST-2026-001"), (72, 180, 14, "甲方：範例股份有限公司")]


def values(path):
    return {name: field.get("/V") for name, field in pypdf.PdfReader(path).get_fields().items()}


def picture(path, index=0, scale=1.0):
    return np.asarray(Image.open(io.BytesIO(render_page_png(path, index, scale=scale, forms=True))).convert("RGB")).astype(int)


def part(image, box, around=0.0):
    h, w = image.shape[:2]
    x0, y0, x1, y1 = box["nx"] - around, box["ny"] - around, box["nx"] + box["nw"] + around, box["ny"] + box["nh"] + around
    return image[max(0, int(y0 * h)):math.ceil(y1 * h), max(0, int(x0 * w)):math.ceil(x1 * w)]


def saved(server, path):
    server.app_state.session.export_assembled_pdf(path)
    return path


# --- Forms ---------------------------------------------------------------

@pytest.mark.parametrize("change", ["turn", "move", "both"])
def test_values_are_stored_after_pages_were_turned_or_moved(server, tmp_path, change):
    """The boxes stayed on the pages without the form they belong to: the value was reported as filled in, and was not."""
    open_it(server, plain(tmp_path / "a.pdf"))
    uids = [page["uid"] for page in server.app_state.session.pages]
    if change != "move":
        post(server, "doc/rotate", uids=[uids[0]])
    if change != "turn":
        assert "error" not in post(server, "doc/reorder", ordered_uids=uids[::-1])
    result = post(server, "tools/fill_forms", values={"field1": "NEW123", "field0": "陳小明"}, preview_only=True)
    assert result["summary"]["filled_count"] == 2
    out = saved(server, tmp_path / "out.pdf")
    assert values(out) == {"field0": "陳小明", "field1": "NEW123", "field2": "value 2"}
    assert len(pypdf.PdfReader(out).trailer["/Root"]["/AcroForm"]["/Fields"]) == 3


@pytest.mark.parametrize("turn", TURNS)
@pytest.mark.parametrize("flatten", [False, True])
def test_what_is_filled_in_is_drawn_in_its_field_on_a_turned_page(tmp_path, turn, flatten):
    turn_pages(plain(tmp_path / "a.pdf", 1), tmp_path / "t.pdf", [0], turn)
    [field] = inspect_form_fields(tmp_path / "t.pdf")
    assert (field["nh"] > field["nw"]) is (turn % 180 == 90)
    before = picture(tmp_path / "t.pdf", scale=2)
    fill_form_fields(tmp_path / "t.pdf", tmp_path / "out.pdf", {"field0": "中文 ABC"}, flatten=flatten)
    after = picture(tmp_path / "out.pdf", scale=2)
    changed = np.abs(after - before).max(axis=2) > 60
    assert changed.sum() > 100
    inside = part(changed[..., None], field, 0.004)
    assert inside.sum() == changed.sum(), "Something was drawn outside of the field"
    reader = pypdf.PdfReader(tmp_path / "out.pdf")
    assert (reader.get_fields() or {}).keys() == (set() if flatten else {"field0"})
    if flatten:
        assert "ABC" in reader.pages[0].extract_text()
    # The writing runs along the field: read upright, its ink is on the left.
    ink = np.rot90(part(after, field).min(axis=2) < 100, turn // 90)[6:-6, 6:-6]
    assert ink[:, :ink.shape[1] // 2].sum() > 40 > 4 > ink[:, -ink.shape[1] // 4:].sum()


def test_a_filled_in_form_is_seen_and_printed(server, tmp_path):
    """English and numbers in a field were stored, but not shown in FoldPDF."""
    open_it(server, plain(tmp_path / "a.pdf", 1))
    session = server.app_state.session
    field = inspect_form_fields(tmp_path / "a.pdf")[0]
    for text, some in (("ABC 123", True), ("", False)):
        post(server, "tools/fill_forms", values={"field0": text}, preview_only=True)
        image = np.asarray(Image.open(io.BytesIO(session.render_page(session.pages[0]["uid"], 2.0))).convert("L"))
        ink = part(image[..., None], field)[8:-8, 8:-8] < 100
        assert ink.any() == some


def test_forms_stay_when_documents_are_put_together_and_taken_apart(tmp_path):
    a, b = plain(tmp_path / "a.pdf", 2), plain(tmp_path / "b.pdf", 2)
    fill_form_fields(b, tmp_path / "b2.pdf", {"field0": "other"})
    merge_files([a, tmp_path / "b2.pdf"], tmp_path / "m.pdf")
    found = values(tmp_path / "m.pdf")
    assert found == {"field0": "value 0", "field1": "value 1", "field0_2": "other", "field1_2": "value 1"}
    fill_form_fields(tmp_path / "m.pdf", tmp_path / "m2.pdf", {"field0": "first"})
    assert values(tmp_path / "m2.pdf")["field0_2"] == "other"
    split_pdf_extract(a, [1], tmp_path / "s.pdf")
    assert values(tmp_path / "s.pdf") == {"field1": "value 1"}  # And nothing of the page that is not in it
    assert b"value 0" not in pikepdf.open(tmp_path / "s.pdf").Root.AcroForm.to_json()


def ticket(path, text, name="ticket"):
    c = canvas.Canvas(str(path), pagesize=(400, 300))
    c.drawString(40, 250, "Form")
    c.acroForm.textfield(name=name, x=40, y=150, width=200, height=30, value=text)
    c.acroForm.checkbox(name="agree", x=40, y=100, checked=text.startswith("A"))
    for i, choice in enumerate("xy"):
        c.acroForm.radio(name="way", value=choice, x=100 + 40 * i, y=100, selected=choice == "x")
    c.save()
    return path


def pages(path):
    """What is written on each page. A form that is part of the page is read as text."""
    return [[word for word in page.extract_text().split() if word[0] in "ABC" and word[1:].isdigit()] for page in pypdf.PdfReader(path).pages]


@pytest.mark.parametrize("order", ["A B C", "BC A", "A BC", "BC BC", "A BC A BC"])
def test_every_form_in_a_merged_document_is_filled_in_on_its_own(tmp_path, order):
    """BC already had ticket_2 for its second page, and its first page was given the same name after A."""
    for name in "ABC":
        ticket(tmp_path / f"{name}.pdf", f"{name}123")
    merge_files([tmp_path / "B.pdf", tmp_path / "C.pdf"], tmp_path / "BC.pdf")
    merge_files([tmp_path / f"{name}.pdf" for name in order.split()], tmp_path / "m.pdf")
    wanted = [f"{name}123" for name in order.replace(" ", "")]
    fields = [f for f in inspect_form_fields(tmp_path / "m.pdf") if f["field_type"] == "text"]
    assert [f["value"] for f in fields] == wanted and [f["page_number"] for f in fields] == list(range(1, len(wanted) + 1))
    assert len(inspect_form_fields(tmp_path / "m.pdf")) == 3 * len(wanted)
    # Only the first B is changed. Kept as a form, opened again and made part of the page, the others are as before.
    n = wanted.index("B123")
    fill_form_fields(tmp_path / "m.pdf", tmp_path / "f.pdf", {fields[n]["name"]: "B999"})
    wanted[n] = "B999"
    found = [f for f in inspect_form_fields(tmp_path / "f.pdf") if f["field_type"] == "text"]
    assert [(f["name"], f["value"]) for f in found] == [(f["name"], text) for f, text in zip(fields, wanted)]
    fill_form_fields(tmp_path / "f.pdf", tmp_path / "flat.pdf", {}, flatten=True)
    assert pages(tmp_path / "flat.pdf") == [[text] for text in wanted]
    # The two ways of one form still exclude each other.
    ways = [f for f in inspect_form_fields(tmp_path / "m.pdf") if f["field_type"] == "radio"]
    assert len(ways) == len(wanted) and all(sorted(f["options"]) == ["x", "y"] for f in ways)


def test_names_stay_while_pages_of_several_forms_are_moved_and_deleted(server, tmp_path):
    """What is typed into the panel is kept by the name of the field."""
    for name in "ABC":
        ticket(tmp_path / f"{name}.pdf", f"{name}123")
    merge_files([tmp_path / "B.pdf", tmp_path / "C.pdf"], tmp_path / "BC.pdf")
    with pikepdf.open(tmp_path / "BC.pdf") as pdf:
        pdf.save(tmp_path / "secret.pdf", encryption=pikepdf.Encryption(user="open", owner="author"))
    open_it(server, tmp_path / "A.pdf")
    assert "error" not in post(server, "doc/insert", path=str(tmp_path / "secret.pdf"), password="open")
    session = server.app_state.session

    def named():
        out = saved(server, tmp_path / "now.pdf")
        return {f["value"]: f["name"] for f in inspect_form_fields(out) if f["field_type"] == "text"}

    names, uids = named(), [page["uid"] for page in session.pages]
    assert sorted(names) == ["A123", "B123", "C123"] and len(set(names.values())) == 3
    assert "error" not in post(server, "doc/reorder", ordered_uids=uids[::-1])
    assert named() == names
    post(server, "doc/delete", uids=uids[:1])
    assert named() == {text: name for text, name in names.items() if text != "A123"}
    post(server, "tools/fill_forms", values={names["C123"]: "C999"}, preview_only=True)
    assert values(saved(server, tmp_path / "out.pdf"))[names["B123"]] == "B123"


def test_documents_that_already_have_a_name_twice(tmp_path):
    """From earlier versions, which put the boxes together and lost the form, and from other programs"""
    ticket(tmp_path / "A.pdf", "A1")
    ticket(tmp_path / "B.pdf", "B1")
    for lost in (True, False):
        with pikepdf.open(tmp_path / "A.pdf") as pdf, pikepdf.open(tmp_path / "B.pdf") as other:
            pdf.pages.append(other.pages[0])
            if lost:
                del pdf.Root["/AcroForm"]
            else:
                pdf.Root.AcroForm.Fields.append(next(a for a in pdf.pages[1].Annots if a.get("/T") == "ticket"))
            pdf.save(tmp_path / "two.pdf")
        texts = [f for f in inspect_form_fields(tmp_path / "two.pdf") if f["field_type"] == "text"]
        assert [f["value"] for f in texts] == ["A1", "B1"]
        fill_form_fields(tmp_path / "two.pdf", tmp_path / "out.pdf", {texts[1]["name"]: "B9"})
        assert [f["value"] for f in inspect_form_fields(tmp_path / "out.pdf") if f["field_type"] == "text"] == ["A1", "B9"]
    # The same text in both: it is one field with two boxes, and both of them change.
    ticket(tmp_path / "B.pdf", "A1")
    with pikepdf.open(tmp_path / "A.pdf") as pdf, pikepdf.open(tmp_path / "B.pdf") as other:
        pdf.pages.append(other.pages[0])
        pdf.Root.AcroForm.Fields.append(next(a for a in pdf.pages[1].Annots if a.get("/T") == "ticket"))
        pdf.save(tmp_path / "two.pdf")
    fill_form_fields(tmp_path / "two.pdf", tmp_path / "out.pdf", {"ticket": "Z9"})
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        assert [str(a.V) for page in pdf.pages for a in page.Annots if a.get("/T") == "ticket"] == ["Z9", "Z9"]


@pytest.mark.parametrize("tool,body", [
    ("watermark", {"text": "DRAFT"}), ("header_footer", {"footer_center": "{page}"}), ("compress", {"preset": "balanced"}),
    ("crop_resize", {"mode": "crop", "top_mm": 5}), ("crop_resize", {"mode": "resize", "target_size": "a3"}), ("mono", {"mode": "gray"})])
def test_other_tools_keep_the_form_of_a_turned_page(server, tmp_path, tool, body):
    open_it(server, plain(tmp_path / "a.pdf", 2))
    post(server, "doc/rotate", uids=[server.app_state.session.pages[0]["uid"]])
    result = post(server, f"tools/{tool}", preview_only=True, **body)
    assert "error" not in result, result
    out = saved(server, tmp_path / "out.pdf")
    assert values(out) == {"field0": "value 0", "field1": "value 1"}
    # The box is still where it is drawn on the page.
    field = inspect_form_fields(out)[0]
    assert field["nh"] > 5 * field["nw"]
    fill_form_fields(out, tmp_path / "x.pdf", {"field0": "WWWWWWWW"})
    changed = np.abs(picture(tmp_path / "x.pdf") - picture(out)).max(axis=2) > 60
    assert part(changed[..., None], field, 0.004).sum() == changed.sum() > 0


def test_a_field_that_cannot_be_filled_in_is_no_success(server, tmp_path):
    open_it(server, plain(tmp_path / "a.pdf", 1))
    result = post(server, "tools/fill_forms", values={"nothing": "x"}, preview_only=True)
    assert "nothing" in result["error"]
    assert not server.app_state.session.is_changed()


@pytest.mark.parametrize("turn", TURNS)
def test_everything_on_a_page_goes_along_to_another_paper_size(tmp_path, turn):
    """Fields and links of turned pages were left where they were, and patterns never went along."""
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(800, 600))
    c.setFont("Helvetica", 30)
    c.drawString(100, 500, "Hello")
    c.linkURL("https://example.com", (100, 490, 180, 530))
    c.acroForm.textfield(name="a", x=500, y=400, width=200, height=40, value="abc", fontSize=20)
    c.showPage()
    c.save()
    with pikepdf.open(tmp_path / "a.pdf") as pdf:
        page = pdf.pages[0]
        colors = Dictionary(FunctionType=2, Domain=Array([0, 1]), C0=Array([1, 0, 0]), C1=Array([0, 0, 1]), N=1)
        page.obj.Resources.Pattern = Dictionary(
            P1=pdf.make_stream(b"0 0.5 0 rg 0 0 40 40 re f", Type=Name.Pattern, PatternType=1, PaintType=1, TilingType=1,
                               BBox=Array([0, 0, 80, 80]), XStep=80, YStep=80, Resources=Dictionary()),
            P2=Dictionary(Type=Name.Pattern, PatternType=2, Shading=Dictionary(
                ShadingType=2, ColorSpace=Name.DeviceRGB, Coords=Array([500, 0, 700, 0]), Function=colors)))
        page.contents_add(b"Q /Pattern cs /P1 scn 80 240 320 160 re f /P2 scn 500 150 200 100 re f")  # One Q too many
        page.Rotate = turn
        page.obj.CropBox = Array([20, 30, 780, 595.0])
        pdf.save(tmp_path / "in.pdf")
    normalize_page_sizes(tmp_path / "in.pdf", tmp_path / "out.pdf", target_size="a5", margin_mm=10)
    before, after = picture(tmp_path / "in.pdf"), picture(tmp_path / "out.pdf", scale=2)
    assert (after.shape[0] > after.shape[1]) is (before.shape[0] > before.shape[1])
    margin = 10 / 25.4 * 144
    fit = min((after.shape[0] - 2 * margin) / before.shape[0], (after.shape[1] - 2 * margin) / before.shape[1])
    h, w = round(before.shape[0] * fit), round(before.shape[1] * fit)
    top, left = round((after.shape[0] - h) / 2), round((after.shape[1] - w) / 2)
    inside = Image.fromarray(after[top:top + h, left:left + w].astype("uint8")).resize(before.shape[1::-1], Image.LANCZOS)
    assert np.abs(np.asarray(inside).astype(int) - before).mean() < 4
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        assert "20 Tf" not in str([a for a in pdf.pages[0].Annots if a.Subtype == "/Widget"][0].DA)


# --- Lines of text --------------------------------------------------------

def test_lines_are_read_along_the_page_and_changed_in_place(tmp_path):
    """Every letter of a page on its side was a line of its own, and what was typed stood upright in another font."""
    make(tmp_path / "a.pdf", [LINES])
    upright = None
    for turn in TURNS:
        turned, back = tmp_path / f"t{turn}.pdf", tmp_path / f"b{turn}.pdf"
        turn_pages(tmp_path / "a.pdf", turned, [0], turn)
        assert text_turn(turned, 0) == turn
        turn_pages(turned, back, [0], -turn)
        block = extract_page_text_blocks(back, 0)["blocks"][1]
        assert block["text"] == LINES[1][3]
        apply_annotations(turned, tmp_path / f"o{turn}.pdf", [{
            "type": "text_edit", "page_index": 0, "text": LINES[1][3].replace("2026", "9999"), "in_place": LINES[1][3], "turn": turn,
            "color": "#000000", "font_size": 14, **{key: block[key] for key in ("nx", "ny", "nw", "nh", "baseline")}}])
        reader = pypdf.PdfReader(tmp_path / f"o{turn}.pdf")
        assert reader.pages[0].rotation == turn
        assert "TEST-9999-001" in reader.pages[0].extract_text()
        image = np.rot90(picture(tmp_path / f"o{turn}.pdf", scale=2), turn // 90)
        upright = image if upright is None else upright
        assert (np.abs(image - upright).max(axis=2) > 90).mean() < 0.002


def test_an_upright_page_with_some_words_on_the_side_is_read_as_before(tmp_path):
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(595, 842))
    for n in range(5):
        c.drawString(72, 700 - 30 * n, f"An ordinary line number {n}")
    c.rotate(90)
    c.drawString(200, -30, "On the side")
    c.save()
    assert text_turn(tmp_path / "a.pdf", 0) == 0


def test_the_open_document_itself_can_be_turned(tmp_path):
    turn_pages(plain(tmp_path / "a.pdf", 2), tmp_path / "a.pdf", [1], 90)
    assert [page.rotation for page in pypdf.PdfReader(tmp_path / "a.pdf").pages] == [0, 90]


@browser_test
@pytest.mark.parametrize("turns", [1, 2, 3])
def test_a_line_of_a_turned_page_is_changed_where_it_is(tmp_path, turns):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, write(tmp_path / "a.pdf", LINES)) as app:
        page, turn = app.page, 90 * turns
        for n in range(turns):
            page.click("#btn-rotate-right")
            until(lambda: app.server.app_state.session.pages[0]["rotation"] == 90 * (n + 1))
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        lines = page.locator(".overlay-text-block")
        expect(lines).to_have_count(3)
        line = lines.nth(1)
        line.scroll_into_view_if_needed()
        box = at_rest(line)
        assert (box["height"] > 5 * box["width"]) is (turn % 180 == 90)
        along = 0.6 if turn == 90 else 0.4
        at = (0.5, along) if turn % 180 else (0.4, 0.5)
        page.mouse.click(box["x"] + box["width"] * at[0], box["y"] + box["height"] * at[1])
        field = page.locator(".inline-pdf-text")
        expect(field).to_have_value(LINES[1][3])
        caret = field.evaluate("e => e.selectionStart")
        assert abs(caret - 10) <= 3
        typed = field.bounding_box()
        assert (typed["height"] > 3 * typed["width"]) is (turn % 180 == 90)
        assert abs(typed["x"] - box["x"]) < 12 and abs(typed["y"] + typed["height"] / 2 - box["y"] - box["height"] / 2) < 40
        page.keyboard.type("改")
        page.keyboard.press("Enter")
        expect(page.locator(".source-edit.as-saved")).to_have_count(1)
        page.click("#btn-undo")
        expect(page.locator(".source-edit")).to_have_count(0)
        page.click("#btn-redo")
        expect(page.locator(".source-edit.as-saved")).to_have_count(1)
        with page.expect_download() as download:
            page.click("#btn-primary-cta")
        out = pypdf.PdfReader(download.value.path()).pages[0]
        text = LINES[1][3]
        assert out.rotation == turn
        assert text[:caret] + "改" + text[caret:] in out.extract_text()
        assert not app.errors


@browser_test
def test_lines_of_a_turned_page_are_chosen_with_a_box_and_the_pen(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, make(tmp_path / "a.pdf", [LINES])) as app:
        page = app.page
        page.click("#btn-rotate-right")
        until(lambda: app.server.app_state.session.pages[0]["rotation"] == 90)
        page.click('#edit-rail [data-canvas-tool="text_edit"]')
        expect(page.locator(".overlay-text-block")).to_have_count(3)
        # The last two lines are the two at the left.
        second, third = at_rest(page.locator(".overlay-text-block").nth(1)), page.locator(".overlay-text-block").nth(2).bounding_box()
        assert third["x"] < second["x"]
        page.mouse.move(third["x"] - 15, third["y"] - 15)
        page.mouse.down()
        page.mouse.move(second["x"] + second["width"] / 2, second["y"] + 60, steps=6)
        page.mouse.up()
        expect(page.locator(".overlay-text-block.selected")).to_have_count(2)
        assert not app.errors


@browser_test
def test_the_boxes_of_a_form_follow_when_the_page_is_turned(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, App(playwright, plain(tmp_path / "a.pdf", 1)) as app:
        page = app.page
        page.click('.rail-item[data-open-drawer="forms"]')
        typed = page.locator(".form-field-card input").first
        expect(typed).to_have_value("value 0")
        typed.focus()
        box = page.locator(".overlay-form-highlight")
        expect(box).to_have_count(1)
        assert until(lambda: (b := box.bounding_box()) and b["width"] > 5 * b["height"])
        typed.fill("typed before")
        page.click("#btn-rotate-right")
        until(lambda: app.server.app_state.session.pages[0]["rotation"] == 90)
        expect(box).to_have_count(0)
        expect(typed).to_have_value("typed before")
        typed.focus()
        assert until(lambda: box.count() == 1 and (b := box.bounding_box()) and b["height"] > 5 * b["width"])
        expect(typed).to_have_value("typed before")
        page.click("#btn-apply-forms")
        assert until(lambda: inspect_form_fields(app.server.app_state.session.materialize_temp_pdf())[0]["value"] == "typed before")
        assert not app.errors


@browser_test
def test_a_paragraph_flows_on_a_turned_page_as_on_an_upright_one(tmp_path):
    """The same change on every side: longer text, letters of another size and color, and what was below moves on."""
    from playwright.sync_api import expect, sync_playwright

    upright = None
    for turn in TURNS:
        path = turn_pages(paragraph(tmp_path / f"p{turn}.pdf", 330), tmp_path / f"p{turn}.pdf", [0], turn)
        with sync_playwright() as playwright, App(playwright, path) as app:
            page = app.page
            page.click('#edit-rail [data-canvas-tool="text_edit"]')
            lines = page.locator(".overlay-text-block")
            expect(lines).to_have_count(2 + len(BODY))
            box = lines.nth(1).evaluate("e => { e.scrollIntoView({ block: 'center' }); }") or at_rest(lines.nth(1))
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            field = page.locator(".inline-paragraph textarea")
            expect(field).to_have_value("".join(BODY))
            page.keyboard.press("Home")
            page.keyboard.type("這是加在最前面的一句話，後面的字都要往下一行移動。")
            page.keyboard.press("Control+Enter")
            expect(field).to_have_count(0)
            assert page.evaluate("FoldPDFEditor.commitAnnotations()")
            image = np.rot90(picture(app.server.app_state.session.materialize_temp_pdf(), scale=2), turn // 90)
            assert not app.errors
        upright = image if upright is None else upright
        assert (np.abs(image - upright).max(axis=2) > 90).mean() < 0.002, turn
