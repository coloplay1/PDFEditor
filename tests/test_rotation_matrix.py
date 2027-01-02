"""Every tool on pages in every direction: stored turned, turned after opening, and both.

Two documents that look alike are given to each tool. One of them was never turned. What comes out must look alike as
well, and the thing that was added must be where it was put and the right way up.
"""
import base64
import io
import zipfile

import numpy as np
import pikepdf
import pypdf
import pytest
from PIL import Image

from foldpdf.editor_ops import _line_turns, extract_page_text_blocks, ocr_pdf_to_searchable, reader_text, search_pdf_text, text_turn, turn_pages
from foldpdf.page_turn import turned_box
from foldpdf.pdf_engine import render_page_png
from tests.test_protection import open_it, server  # noqa: F401
from tests.test_windows import post
from tests.turning import CORNERS, MM, QUARTERS, TURNS, check_corners, check_quarters, differs, found, picture, quarters, sheet, turned

PINK, NAVY = (255, 20, 147), (0, 0, 120)


def b64(image):
    out = io.BytesIO()
    image.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


ALL = [(rotate, turn) for rotate in TURNS for turn in TURNS]
WORDS = sorted(["TL-corner", "TR-corner", "BL-corner", "BR-corner", "Contract number TEST-2027-001", "Delivery within thirty days",
                "Total amount 12,345 dollars"])
SOME = [(0, 90), (90, 0), (180, 90), (270, 180), (90, 270)]  # Every stored and every shown direction, for what takes longer
KINDS = {"plain": {}, "offset": {"origin": (50, -30)}, "inherited": {"inherited": True}, "cropped": {"cropped": True}}


class Case:
    """A document in one direction, and what a tool made of it"""

    def __init__(self, server, folder, look, rotate=0, turn=0, **how):
        self.server, self.folder, self.look = server, folder, (look + turn) % 360
        self.name = f"{look}_{rotate}_{turn}_{len(list(folder.iterdir()))}"
        source = sheet(folder / f"{self.name}.pdf", look=look, rotate=rotate, **how)
        open_it(server, source)
        self.session = server.app_state.session
        if turn:
            # Step by step, as with the button
            for _ in range(turn // 90):
                assert "error" not in post(server, "doc/rotate", uids=[p["uid"] for p in self.session.pages])

    def use(self, tool, **body):
        answer = post(self.server, f"tools/{tool}", preview_only=True, **body)
        assert "error" not in answer, answer
        return answer

    def saved(self):
        out = self.folder / f"{self.name}_out.pdf"
        self.session.export_assembled_pdf(out)
        return out

    def look_of(self, page=0, scale=1.0):
        return picture(self.saved(), page, scale)


def pair(server, folder, rotate, turn, **how):
    """Two documents that look alike, one after the other: the second one has no rotation at all."""
    yield Case(server, folder, 0, rotate, turn, **how)
    yield Case(server, folder, turn, **how)


def sized(case):
    """The size the window counts with is the size the page is shown in."""
    page = case.session.get_state()["pages"][0]
    image = case.look_of()
    assert abs(page["width"] - image.shape[1]) <= 1 and abs(page["height"] - image.shape[0]) <= 1


@pytest.mark.parametrize("rotate,turn,kind", [*[(*way, "plain") for way in ALL], *[(*way, kind) for way in SOME[1:3] for kind in list(KINDS)[1:]]])
def test_a_page_is_shown_and_saved_as_it_was_turned(server, tmp_path, rotate, turn, kind):
    plain = Case(server, tmp_path, turn).look_of()
    case = Case(server, tmp_path, 0, rotate, turn, **KINDS[kind])
    sized(case)
    image = case.look_of()
    check_corners(image, turn)
    check_quarters(image, turned(0.55 + 50 / 420, 0.72 - 50 / 600, turn), turn, colors=QUARTERS)
    assert differs(image, plain) < 0.001
    shown = np.asarray(Image.open(io.BytesIO(case.session.render_page(case.session.pages[0]["uid"], 1.0))).convert("RGB")).astype(int)
    assert differs(image, shown) < 0.001


def annotations(w, h):
    """One of each kind, all over the page, each in a color of its own"""
    return [
        {"type": "textbox", "nx": 0.3, "ny": 0.14, "nw": 0.34, "nh": 0.08, "text": "TYPED", "font_size": 22, "color": "#FF1493", "bold": True},
        {"type": "image", "nx": 0.1, "ny": 0.52, "nw": 90 / w, "nh": 90 / h, "image_base64": b64(quarters())},
        {"type": "rect", "nx": 0.62, "ny": 0.3, "nw": 0.2, "nh": 0.05, "color": "#000078", "stroke_width": 4, "fill_opacity": 0.0},
    ]


def add_drawn(case):
    page = case.session.get_state()["pages"][0]
    case.use("annotate", annotations=[dict(a, page_index=0) for a in annotations(page["width"], page["height"])])


def check_drawn(image, case):
    at = found(image, PINK)
    assert at and 0.3 <= at[0] <= 0.5 and 0.14 <= at[1] <= 0.22, at
    y, x = np.nonzero(np.abs(image - np.array(PINK)).max(axis=2) <= 26)
    assert x.max() - x.min() > 2 * (y.max() - y.min()), "The text does not run from left to right"
    assert np.allclose(found(image, NAVY), (0.72, 0.325), atol=0.01)
    h, w = image.shape[:2]
    check_quarters(image, (0.1 + 45 / w, 0.52 + 45 / h))


def add_watermark(case):
    case.use("watermark", image_base64=b64(quarters()), image_scale=0.2, image_angle=0, image_opacity=1, opacity=1, pos_x=0.3, pos_y=0.56,
             image_pos_x=0.3, image_pos_y=0.56, text="")


def add_words_as_watermark(case):
    case.use("watermark", text="DRAFT", font_size=30, opacity=1, angle=0, color="#FF1493", pos_x=0.3, pos_y=0.2)


def check_words(image, case):
    assert np.allclose(found(image, PINK), (0.3, 0.2), atol=0.03)
    y, x = np.nonzero(np.abs(image - np.array(PINK)).max(axis=2) <= 26)
    assert x.max() - x.min() > 2 * (y.max() - y.min())


def add_header(case):
    case.use("header_footer", header_center="HEADLINE", footer_right="{n}", font_size=16, color="#FF1493")


def check_header(image, case):
    y, x = np.nonzero(np.abs(image - np.array(PINK)).max(axis=2) <= 40)
    h, w = image.shape[:2]
    top = y < h / 2
    assert top.any() and abs((x[top].min() + x[top].max()) / 2 / w - 0.5) < 0.03 and y[top].max() < 60
    assert (~top).any() and x[~top].min() > w * 0.8 and y[~top].min() > h - 60


def cut(case):
    """10 mm at the top, 4 at the right, 7 at the bottom, 15 at the left, as the page is shown"""
    page = case.session.get_state()["pages"][0]
    case.size = page["width"], page["height"]
    case.use("crop_resize", mode="crop", top_mm=4, right_mm=2, bottom_mm=3, left_mm=6)


def check_cut(image, case):
    w, h = case.size
    left, top, right, bottom = 6 * MM, 4 * MM, 2 * MM, 3 * MM
    assert abs(image.shape[1] - (w - left - right)) <= 1.5 and abs(image.shape[0] - (h - top - bottom)) <= 1.5
    for name, (x, y, color) in CORNERS.items():
        x, y = turned(x, y, case.look)
        wanted = (x * w - left) / (w - left - right), (y * h - top) / (h - top - bottom)
        # A mark may be cut at the edge, so its middle can be a little further inside.
        assert np.allclose(found(image, color), wanted, atol=0.03), name


def resize(case):
    case.use("crop_resize", mode="resize", target_size="a5", orientation="auto", margin_mm=0)


def black_out(case):
    """The corner that is at the upper left of the upright page, wherever it is now"""
    (ax, ay), (bx, by) = turned(0.03, 0.02, case.look), turned(0.24, 0.17, case.look)
    case.use("redact", redactions=[{"page_index": 0, "nx": min(ax, bx), "ny": min(ay, by), "nw": abs(ax - bx), "nh": abs(ay - by)}])


def check_black(image, case):
    check_corners(image, case.look, leave=("TL",))
    h, w = image.shape[:2]
    x, y = turned(0.135, 0.095, case.look)
    assert image[int(y * h), int(x * w)].max() < 30
    assert found(image, CORNERS["TL"][2]) is None
    text = "".join(pypdf.PdfReader(case.saved()).pages[0].extract_text())
    assert "TL-corner" not in text
    with pikepdf.open(case.saved()) as pdf:
        assert b"TL-corner" not in b"".join(bytes(o.read_bytes()) for o in pdf.objects if isinstance(o, pikepdf.Stream) and o.get("/Subtype") != "/Image")


TOOLS = {
    "drawn": (add_drawn, check_drawn), "picture watermark": (add_watermark, lambda image, case: check_quarters(image, (0.3, 0.56))), "words as watermark": (add_words_as_watermark, check_words),
    "header and footer": (add_header, check_header), "crop": (cut, check_cut), "paper size": (resize, None), "black out": (black_out, check_black),
    "compress": (lambda case: case.use("compress", level="medium"), None),
    "compress as pictures": (lambda case: case.use("compress", level="custom", rasterize_pages=True, image_dpi=150, jpeg_quality=85), None),
    "gray": (lambda case: case.use("mono", mode="gray"), None),
    "black and white": (lambda case: case.use("mono", mode="bw"), None),
}


@pytest.mark.parametrize("rotate,turn", SOME)
@pytest.mark.parametrize("tool", TOOLS)
def test_a_tool_sees_the_page_as_it_is_shown(server, tmp_path, tool, rotate, turn):
    use, check = TOOLS[tool]
    images = []
    for case in pair(server, tmp_path, rotate, turn, origin=(20, 35) if rotate else (0, 0)):
        use(case)
        sized(case)
        images.append(case.look_of())
        if tool in ("drawn", "picture watermark", "words as watermark", "header and footer", "paper size"):
            check_corners(images[-1], case.look, within=0.07 if tool == "paper size" else 0.012)
        if check:
            check(images[-1], case)
    if tool == "black and white":  # A picture that is laid turned onto the page gets other shades. Where things are is the same.
        h, w = images[0].shape[:2]
        (ax, ay), (bx, by) = turned(0.53, 0.54, turn), turned(0.81, 0.74, turn)
        for image in images:
            image[int(min(ay, by) * h):int(max(ay, by) * h), int(min(ax, bx) * w):int(max(ax, bx) * w)] = 255
    assert differs(*images) < 0.004, f"{differs(*images):.4f} of the page is different"


@pytest.mark.parametrize("rotate,turn", SOME)
def test_pictures_of_the_pages_lie_as_the_pages_do(server, tmp_path, rotate, turn):
    case = Case(server, tmp_path, 0, rotate, turn)
    answer = case.use("to_images", format="png", dpi=72)
    with zipfile.ZipFile(server.app_state.downloads[answer["download_id"]][0]) as files:
        image = np.asarray(Image.open(io.BytesIO(files.read(files.namelist()[0]))).convert("RGB")).astype(int)
    check_corners(image, turn)
    assert differs(image, case.look_of()) < 0.001


@pytest.mark.parametrize("rotate,turn", SOME)
def test_a_field_is_filled_in_where_it_is(server, tmp_path, rotate, turn):
    case = Case(server, tmp_path, 0, rotate, turn, form=True)
    before = case.look_of()
    case.use("fill_forms", values={"field": "WWWWWW"}, flatten=True)
    after = case.look_of()
    y, x = np.nonzero(np.abs(after - before).max(axis=2) > 120)
    (ax, ay), (bx, by) = turned(0.16, 0.78, turn), turned(0.6, 0.83, turn)
    h, w = after.shape[:2]
    assert len(x) > 30 and min(ax, bx) * w - 1 <= x.min() and x.max() <= max(ax, bx) * w + 1 and min(ay, by) * h - 1 <= y.min() and y.max() <= max(ay, by) * h + 1
    check_corners(after, turn)


@pytest.mark.parametrize("rotate,look", ALL)
def test_lines_are_read_whole_whichever_way_the_page_is_stored(tmp_path, rotate, look):
    """Text that stands upright on a page stored with /Rotate was taken for text upside down, and every letter for a line."""
    path = sheet(tmp_path / "a.pdf", look=look, rotate=rotate, origin=(30, -20))
    assert text_turn(path, 0) == look
    upright = turn_pages(path, tmp_path / "b.pdf", [0], -look)
    assert sorted(block["text"] for block in extract_page_text_blocks(upright, 0)["blocks"]) == WORDS


@pytest.mark.parametrize("rotate,look", ALL)
def test_text_is_selected_in_whole_lines(tmp_path, rotate, look):
    path = sheet(tmp_path / "a.pdf", look=look, rotate=rotate)
    found = reader_text(path, 0, None, 0)
    assert sorted(block["text"] for block in found["blocks"]) == WORDS and found["rotation"] == look


@pytest.mark.parametrize("rotate,look", [(0, 0), (90, 0), (270, 0), (0, 90), (0, 180), (0, 270), (90, 270)])
def test_recognized_words_lie_where_they_are_seen(tmp_path, rotate, look):
    read = ocr_pdf_to_searchable(sheet(tmp_path / "a.pdf", look=look, rotate=rotate, scan=True), tmp_path / "b.pdf")
    [place] = [m for m in search_pdf_text(tmp_path / "b.pdf", "thirty", reader_pages=[(0, 0, 0)])]
    at = place["nx"] + place["nw"] / 2, place["ny"] + place["nh"] / 2
    assert np.allclose(at, turned(0.47, 0.345, look), atol=0.04), at
    found = reader_text(tmp_path / "b.pdf", 0, None, 0)
    assert found["rotation"] == look and sorted(block["text"] for block in found["blocks"]) == WORDS
    assert read["full_text"].index("Contract") < read["full_text"].index("Delivery") < read["full_text"].index("Total")


def test_one_line_against_all_others_is_not_upside_down():
    def line(*centers):
        return [("x", 1.0, [[x - 1, y - 1], [x + 1, y - 1], [x + 1, y + 1], [x - 1, y + 1]]) for x, y in centers]
    assert _line_turns(["abcdef", "12", "x", "side"], [line((0, 0), (50, 1)), line((20, 30), (10, 30)), (), line((90, 80), (91, 20))]) == [0, 0, 0, 270]
    assert _line_turns(["abcdef", "x"], [line((5, 0), (4, 50)), None]) == [90, 90]


def _to_word(path, out, edits=(), ocr=True):
    """The paragraphs of the page in Word, its width and height, and the largest letters in points"""
    import docx
    from foldpdf.word_export import export_docx

    progress = type("Progress", (), {"update": lambda self, done: None})()
    stats = export_docx(path, out, [0], mode="editable", ocr=ocr, annotations=list(edits), progress=progress)
    made = docx.Document(out)
    sizes = [run.font.size.pt for p in made.paragraphs for run in p.runs if run.font.size and run.text.strip()]
    page = made.sections[0]
    return stats, [p.text for p in made.paragraphs if p.text.strip()], (page.page_width, page.page_height), max(sizes)


BODY = ["Contract number TEST-2027-001", "Delivery within thirty days", "Total amount 12,345 dollars"]


@pytest.mark.parametrize("recognized_before", [False, True])
@pytest.mark.parametrize("rotate,look", [(0, 0), (0, 90), (0, 180), (0, 270), (90, 0), (270, 180)])
def test_scanned_pages_are_upright_in_word(tmp_path, monkeypatch, rotate, look, recognized_before):
    """Found by GPT on 90c8cd4: turned scans came out as one line in letters of 72 points, or from bottom to top."""
    from foldpdf import editor_ops

    path = sheet(tmp_path / "a.pdf", look=look, rotate=rotate, scan=True)
    if recognized_before:
        ocr_pdf_to_searchable(path, path := tmp_path / "b.pdf")
    read, once = [], editor_ops._ocr_lines
    monkeypatch.setattr(editor_ops, "_ocr_lines", lambda image: read.append(image.size) or once(image))
    stats, said, (width, height), largest = _to_word(path, tmp_path / "a.docx")
    assert stats["ocr_pages"] == ([] if recognized_before else [1]) and not stats["image_pages"] and not stats["ocr_failed"]
    # Only pages on their side are read once more, upright: single figures are not found otherwise.
    assert len(read) == (0 if recognized_before else 2 if look % 180 else 1)
    assert [line for line in said if line in BODY] == BODY, said
    assert width < height and largest < 26
    assert not any(tmp_path.glob("*.boxes.pdf"))


@pytest.mark.parametrize("wider", [-0.006, 0.0, 0.006])
def test_separate_lines_stay_separate_whatever_the_size_of_recognized_boxes(wider):
    """On Windows the first line was found a little wider and with letters of the same size, and took in the second one."""
    from foldpdf.word_export import _paragraphs

    rows = [[dict(nx=0.154, ny=top, nw=width + wider, nh=0.035, font_size=17.7, text=text)]
            for top, width, text in zip((0.276, 0.326, 0.377), (0.573, 0.448, 0.485), BODY)]
    assert [len(group) for group in _paragraphs(rows, 0.82)] == [1, 1, 1]
    full = [[dict(rows[0][0], nw=0.7)], [dict(rows[1][0], text="and the rest of the sentence")]]
    assert [len(group) for group in _paragraphs(full, 0.82)] == [2]


@pytest.mark.parametrize("look", [0, 90, 180, 270])
def test_edits_and_side_notes_on_scanned_pages_in_word(tmp_path, monkeypatch, look):
    from foldpdf import editor_ops

    def seen(*box):
        return dict(zip(("nx", "ny", "nw", "nh"), ((b := turned_box(box, look))[0], b[1], b[2] - b[0], b[3] - b[1])))

    edit = dict(seen(0.15, 0.32, 0.6, 0.37), type="text_edit", page_index=0, text="Delivery changed", font_size=16)
    _, said, size, largest = _to_word(sheet(tmp_path / "a.pdf", look=look, scan=True), tmp_path / "a.docx", [edit])
    assert [line for line in said if line in (BODY[0], "Delivery changed", BODY[2])] == [BODY[0], "Delivery changed", BODY[2]], said
    assert not any("thirty" in line for line in said) and size[0] < size[1] and largest < 26

    # A note that runs down the edge neither turns the page nor gets letters as tall as its words are long.
    once = editor_ops._ocr_lines

    def with_note(image):
        box = turned_box((0.93, 0.5, 0.96, 0.75), look)
        corners = [[x * image.width, y * image.height] for x, y in ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]))]
        return [(corners, "Side note", 0.9, (look + 90) % 360), *once(image)]
    monkeypatch.setattr(editor_ops, "_ocr_lines", with_note)
    _, said, size, largest = _to_word(sheet(tmp_path / "a.pdf", look=look, scan=True), tmp_path / "b.docx")
    assert [line for line in said if line in BODY] == BODY and any("Side note" in line for line in said), said
    assert size[0] < size[1] and largest < 26


@pytest.mark.parametrize("look", [0, 90, 180, 270])
def test_captured_text_is_read_from_its_own_top(tmp_path, look):
    from foldpdf.editor_ops import image_text

    image = Image.open(io.BytesIO(render_page_png(sheet(tmp_path / "a.pdf", look=look), 0, scale=2.5))).convert("RGB")
    wanted = ["TL-corner\tTR-corner", *BODY, "BL-corner\tBR-corner"]  # The shapes are sometimes taken for letters.
    assert [line for line in image_text(image).split("\n") if line in wanted] == wanted


@pytest.mark.parametrize("rotate,look", [(0, 0), (90, 0), (0, 90), (180, 270), (0, 180)])
def test_lines_on_their_side_are_upright_in_word(tmp_path, rotate, look):
    import docx
    from foldpdf.word_export import export_docx

    path = sheet(tmp_path / "a.pdf", look=look, rotate=rotate)
    upright = turn_pages(path, tmp_path / "b.pdf", [0], -look) if look else path
    [line] = [block for block in extract_page_text_blocks(upright, 0)["blocks"] if block["text"].startswith("Delivery")]
    edit = dict(line, type="text_edit", page_index=0, text="Delivery changed", turn=look)
    progress = type("Progress", (), {"update": lambda self, done: None})()
    export_docx(path, tmp_path / "a.docx", [0], mode="editable", ocr=False, annotations=[edit], progress=progress)
    said = "\n".join(p.text for p in docx.Document(tmp_path / "a.docx").paragraphs)
    assert said.index("Contract number TEST-2027-001") < said.index("Delivery changed") < said.index("Total amount 12,345 dollars")
    assert "thirty" not in said
