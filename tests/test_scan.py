"""Straightening scanned pages and removing specks. Every page here is drawn by the test."""

from __future__ import annotations

import io
import json
import math
import os
import re

import numpy as np
import pikepdf
import pytest
from PIL import Image, ImageDraw, ImageFont
from pikepdf import Dictionary, Name

from foldpdf.editor_ops import extract_page_text_blocks
from foldpdf.mono_ops import _image_stream, _Renderer
from foldpdf.pdf_engine import PDFEngineError
from foldpdf.scan_ops import _color_stream, _paint_out, _specks, _whitened, _without_edges, fix_scan_image, fix_scan_pdf, measure_page, measure_tilt
from tests.until import at_rest

FONT = "foldpdf/assets/fonts/NotoSansTC-Regular.ttf"
W, H = 595, 842
SPOTS = [(150, 1900), (700, 2050), (1250, 1950), (1450, 2200), (400, 2250)]


@pytest.fixture(autouse=True)
def nothing_chosen_last_time(isolated_workspace, tmp_path):
    """Most tests are about one choice at a time. How the tool starts by itself has a test of its own."""
    (tmp_path / "profile" / "workspace.json").write_text(json.dumps({"scanChoice": {
        "straighten": False, "clean": False, "edges": False, "white": False, "level": "normal"}}), encoding="utf-8")


def scan(angle=0.0, lean=0.0, spots=(), paper=248, table=True):
    """A page at 200 dpi, turned clockwise, with vertical rules leaning a little more."""
    font = ImageFont.truetype(FONT, 28)
    image = Image.new("L", (1654, 2339), paper)
    draw = ImageDraw.Draw(image)
    for i in range(14):
        draw.text((170, 180 + i * 48), f"第 {i} 項 檢查紀錄 3.14 No.{i} (i) 完成。 數量 1,234.5 ・ 備註", font=font, fill=30)
    if table:
        for r in range(15):
            draw.line((170, 950 + r * 54, 1500, 950 + r * 54), fill=40, width=2)
        for x in (170, 480, 900, 1200, 1500):
            draw.line((x, 950, x, 950 + 14 * 54), fill=40, width=2)
        for r in range(14):
            draw.text((184, 958 + r * 54), f"項目 {r}.5", font=font, fill=30)
    a, v = math.radians(angle), math.radians(angle + lean)
    back = np.linalg.inv(np.array([[math.cos(a), -math.sin(v)], [math.sin(a), math.cos(v)]]))
    middle = np.array([827, 1169.5])
    move = middle - back @ middle
    image = image.transform(image.size, Image.Transform.AFFINE, (*back[0], move[0], *back[1], move[1]),
                            Image.Resampling.BICUBIC, fillcolor=paper)
    draw = ImageDraw.Draw(image)
    for x, y in spots:
        draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill=20)
    return image


def as_pdf(path, image, *, rotate=0, text=""):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(W, H))
    page = pdf.pages[0]
    stream = _image_stream(pdf, image, jpeg=True) if image.mode != "RGB" else _color_stream(pdf, image, True)
    stream["/Type"], stream["/Subtype"] = Name.XObject, Name.Image
    page.obj["/Resources"] = Dictionary(XObject=Dictionary(A=pdf.make_indirect(stream)), Font=Dictionary(
        F=Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)))
    # No q around the picture, as many scanners write it.
    page.obj["/Contents"] = pdf.make_stream(
        f"BT /F 12 Tf 3 Tr 60 700 Td ({text}) Tj ET {W} 0 0 {H} 0 0 cm /A Do".encode())
    page.obj["/Rotate"] = rotate
    pdf.save(path)
    return path


def drawn(path, longest=1900):
    renderer = _Renderer(path.read_bytes(), forms=False)
    try:
        return renderer.draw(0, longest=longest, gray=True)
    finally:
        renderer.close()


@pytest.mark.parametrize("angle,lean", [(0, 0), (0.3, 0), (-1.7, 0), (4.2, 0), (-9.5, 0), (1.2, 1.0), (-2, -1.4)])
def test_tilt_is_measured_from_text_and_rules(angle, lean):
    tilt = measure_tilt(scan(angle, lean))
    assert abs(tilt.angle - angle) <= 0.08 and abs(tilt.lean - lean) <= 0.12
    if not lean:
        assert abs(measure_tilt(scan(angle, table=False)).angle - angle) <= 0.1


def test_black_edges_and_folds_do_not_count():
    """The black rim that a scanner leaves is straight, while the page on the glass is not."""
    for table in (True, False):
        image = scan(1.6, table=table)
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 34, 2339), fill=20)
        draw.rectangle((0, 0, 1654, 12), fill=20)
        draw.line((827, 0, 827, 2339), fill=120, width=3)
        tilt = measure_tilt(image)
        assert abs(tilt.angle - 1.6) <= 0.1 and abs(tilt.lean) <= 0.12, (table, tilt)


def test_pages_without_lines_are_not_turned():
    noise = np.random.default_rng(3).random((40, 30)) * 255
    photo = Image.fromarray(noise.astype(np.uint8)).resize((1200, 1600), Image.Resampling.BICUBIC)
    for image in (photo, Image.new("L", (1200, 1600), 250)):
        assert not measure_tilt(image).needed


@pytest.mark.parametrize("kind", ["gray", "color", "fax", "stencil", "turned"])
def test_a_scanned_pdf_is_straightened_without_redrawing(tmp_path, kind):
    image = scan(1.8, 0.6, SPOTS, paper=236 if kind == "color" else 250)
    if kind == "color":
        image = Image.merge("RGB", (image, image, image.point(lambda v: max(0, v - 25))))
    elif kind in ("fax", "stencil"):
        image = image.point(lambda v: 255 if v > 140 else 0).convert("1")
    source = as_pdf(tmp_path / "scan.pdf", image, rotate=90 if kind == "turned" else 0, text="FINDME")
    if kind == "stencil":
        with pikepdf.open(source, allow_overwriting_input=True) as pdf:
            stream = pdf.pages[0].Resources.XObject.A
            stream["/ImageMask"] = True
            del stream["/ColorSpace"]
            pdf.save(source)
    before = drawn(source)
    result = fix_scan_pdf(source, tmp_path / "out.pdf", clean="normal")
    found = result["found"][0]
    assert abs(found["angle"] - 1.8) <= 0.08 and abs(found["lean"] - 0.6) <= 0.12
    assert len(SPOTS) <= found["specks"] <= len(SPOTS) + 1
    after = drawn(tmp_path / "out.pdf")
    left = measure_tilt(after)
    assert abs(left.angle) <= 0.06 and abs(left.lean) <= 0.12
    # The same amount of ink, so nothing was cut off, inverted or lost.
    ink = [float((np.asarray(i) < 128).mean()) for i in (before, after)]
    assert 0.9 < ink[1] / ink[0] < 1.05, ink
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        picture = pdf.pages[0].Resources.XObject.A
        assert (picture.Width, picture.Height) == image.size
    text = extract_page_text_blocks(tmp_path / "out.pdf", 0)["blocks"]
    assert "".join(b["text"] for b in text) == "FINDME"


def test_only_the_chosen_pages_change_and_an_angle_can_be_set(tmp_path):
    one = as_pdf(tmp_path / "one.pdf", scan(1.5))
    with pikepdf.new() as pdf, pikepdf.open(one) as page:
        for _ in range(3):
            pdf.pages.append(page.pages[0])
        pdf.save(tmp_path / "three.pdf")
    result = fix_scan_pdf(tmp_path / "three.pdf", tmp_path / "out.pdf", pages=[1], angle=-3)
    assert [r["page"] for r in result["found"]] == [2] and result["straightened"] == 1
    renderer = _Renderer((tmp_path / "out.pdf").read_bytes())
    angles = [measure_tilt(renderer.draw(i, longest=1900, gray=True)).angle for i in range(3)]
    renderer.close()
    assert np.allclose(angles, [1.5, 4.5, 1.5], atol=0.12), angles  # PDFium rounds turned pictures a little
    for bad in ({"angle": 40}, {"angle": float("nan")}, {"clean": "much"}, {"straighten": False}, {"pages": [7]}, {"pages": []}):
        with pytest.raises(PDFEngineError):
            fix_scan_pdf(tmp_path / "three.pdf", tmp_path / "bad.pdf", **bad)


def test_ordinary_pages_keep_their_pictures_and_text(tmp_path):
    """A page that is not a scan is never cleaned, and a straight one is left alone."""
    from reportlab.pdfgen.canvas import Canvas

    c = Canvas(str(tmp_path / "text.pdf"), pagesize=(W, H))
    for i in range(20):
        c.drawString(60, 760 - i * 24, f"Line {i} of an ordinary page. 3.14 . . . i j")
    c.save()
    result = fix_scan_pdf(tmp_path / "text.pdf", tmp_path / "out.pdf", clean="strong")
    assert (result["straightened"], result["specks"], result["not_scans"]) == (0, 0, 1)


@pytest.mark.parametrize("dpi", [150, 200, 300])
def test_punctuation_survives(dpi):
    k = dpi / 72
    image = Image.new("L", (int(8 * dpi), int(9 * dpi)), 250)
    draw = ImageDraw.Draw(image)
    y = 0.4 * dpi
    for size in (8, 10, 12, 16):
        font = ImageFont.truetype(FONT, int(size * k))
        for text in ("項目一 ・ 項目二 · 第三項", "Total ........................ 12.5", "3.14159 元、0.5；i j : ; ! ?",
                     "完成。 a . b . c", "• bullet one", "é ä ö ü ñ ... … 0.05"):
            draw.text((0.5 * dpi, y), text, font=font, fill=30)
            y += size * 1.7 * k
    for level in ("light", "normal"):
        assert _specks(np.asarray(image), dpi, level)[1] == 0, level
    # Dirt in the empty part goes, in a color picture without leaving a mark.
    spots = [(int(6.5 * dpi), int(v * dpi)) for v in (1.1, 2.3, 4.2, 6.6)]
    for x, y in spots:
        r = 0.15 / 25.4 * dpi
        draw.ellipse((x - r, y - r, x + r, y + r), fill=25)
    color = Image.merge("RGB", (image, image, image.point(lambda v: v * 0.9)))
    cleaned, count = _paint_out(color, dpi, "normal")
    assert count == len(spots)
    for x, y in spots:
        assert np.asarray(cleaned)[y - 3:y + 4, x - 3:x + 4].reshape(-1, 3).min(axis=0).tolist() >= [240, 240, 215]


def test_most_specks_go_even_between_letters_and_table_rules():
    """Dirt is found inside a table too, while the page without it loses nothing."""
    clean = scan(1.5)
    assert _specks(np.asarray(clean), 200, "normal")[1] == 0
    plain, spots = np.asarray(clean), np.random.default_rng(4)
    dirty, places = clean.copy(), []
    draw = ImageDraw.Draw(dirty)
    while len(places) < 200:
        x, y = int(spots.integers(180, 1480)), int(spots.integers(200, 1680))
        if plain[y - 4:y + 5, x - 4:x + 5].min() > 200:
            draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill=int(spots.integers(15, 80)))
            places.append((x, y))
    marked, _count = _specks(np.asarray(dirty), 200, "normal")
    found = sum(bool(marked[y - 1:y + 2, x - 1:x + 2].any()) for x, y in places)
    assert found >= 170, found


def test_a_page_is_straightened_once(tmp_path):
    source = as_pdf(tmp_path / "scan.pdf", scan(1.8, 0, SPOTS))
    first = fix_scan_pdf(source, tmp_path / "one.pdf")
    again = fix_scan_pdf(tmp_path / "one.pdf", tmp_path / "two.pdf", clean="normal")["found"][0]
    assert first["straightened"] == 1 and again["done_before"] and again["angle"] == 0 and again["specks"] >= len(SPOTS)
    # An angle of one's own still counts, and the page may be measured again afterwards.
    fix_scan_pdf(tmp_path / "two.pdf", tmp_path / "three.pdf", angle=-3)
    last = fix_scan_pdf(tmp_path / "three.pdf", tmp_path / "four.pdf")["found"][0]
    assert abs(last["angle"] - 3) <= 0.12


def with_edge(image, kind):
    """The black that different scanners leave around a page, and dark things that belong to one."""
    image = image.convert("RGB")
    width, height = image.size
    draw = ImageDraw.Draw(image)
    if kind == "wedge":
        draw.polygon([(0, 0), (90, 0), (20, height), (0, height)], fill=(18, 18, 20))
        draw.polygon([(0, height), (width, height), (width, height - 40)], fill=(25, 25, 25))
    elif kind == "gap":
        draw.rectangle((12, 0, 60, height), fill=(20, 20, 20))
    elif kind == "soft":
        shade = np.clip((np.arange(width)[::-1] - 20) / 70, 0.05, 1)
        image = Image.fromarray((np.asarray(image) * shade[None, :, None]).astype(np.uint8))
    elif kind == "touch":
        draw.rectangle((0, 0, 30, height), fill=(20, 20, 20))
        draw.line((0, 1004, 400, 1004), fill=(40, 40, 40), width=3)
    elif kind == "band":
        draw.rectangle((0, 0, width, 120), fill=(20, 60, 140))
    elif kind == "frame":
        draw.rectangle((14, 14, width - 14, height - 14), outline=(30, 30, 30), width=3)
    elif kind == "photo":
        draw.rectangle((0, 0, width, height // 2), fill=(35, 35, 35))
    return image


@pytest.mark.parametrize("kind,sides", [("wedge", 2), ("gap", 1), ("soft", 1), ("touch", 1), ("band", 0), ("frame", 0),
                                        ("photo", 0), ("none", 0)])
def test_black_scanner_edges_are_removed(kind, sides):
    page = scan(1.2, paper=236)
    dirty = with_edge(page, kind)
    cleaned, found = _without_edges(dirty, 200)
    assert found == sides
    if not sides:
        assert cleaned is None
        return
    after = np.asarray(cleaned.convert("L"))
    # The rim has the color of the paper, and everything inside stays as it was.
    rim = np.concatenate([after[:, :8].ravel(), after[:, -8:].ravel(), after[:4].ravel(), after[-4:].ravel()])
    assert rim.min() >= 215
    inside = (slice(60, -60), slice(150, -150))
    assert np.array_equal(after[inside], np.asarray(dirty.convert("L"))[inside])
    single = dirty.convert("L").point(lambda v: 255 if v > 128 else 0).convert("1")
    if kind != "soft":
        assert _without_edges(single, 200)[1] == sides


def test_edges_specks_and_tilt_work_together(tmp_path):
    source = as_pdf(tmp_path / "scan.pdf", with_edge(scan(2.0, 0, SPOTS), "wedge"))
    before = drawn(source)
    result = fix_scan_pdf(source, tmp_path / "out.pdf", clean="normal", edges=True)
    found = result["found"][0]
    assert abs(found["angle"] - 2) <= 0.1 and found["edges"] == 2 and found["specks"] >= len(SPOTS) and result["edged"] == 1
    assert float((np.asarray(before) < 60).mean()) > 0.03 > float((np.asarray(drawn(tmp_path / "out.pdf")) < 60).mean())
    # On its own it neither turns the page nor looks for specks.
    only = fix_scan_pdf(source, tmp_path / "only.pdf", straighten=False, edges=True)["found"][0]
    assert (only["angle"], only["specks"], only["edges"]) == (0, 0, 2)
    with_edge(scan(0), "gap").save(tmp_path / "a.png")
    made, summary = fix_scan_image(tmp_path / "a.png", tmp_path / "b", straighten=False, edges=True)
    assert summary["edges"] == 1 and np.asarray(Image.open(made).convert("L"))[:, :70].min() > 200


def tinted(kind):
    """A form with a stamp, a signature and filled areas on paper of different condition."""
    image = scan(0, paper=250).convert("RGB")
    width, height = image.size
    draw = ImageDraw.Draw(image)
    draw.ellipse((1050, 1750, 1350, 2050), outline=(200, 30, 40), width=9)
    draw.line([(300, 1950), (380, 1860), (420, 1980), (520, 1850)], fill=(30, 60, 170), width=6)
    draw.rectangle((172, 952, 1498, 1003), fill=(215, 228, 238))
    draw.rectangle((200, 2120, 700, 2260), fill=(40, 90, 160))
    data = np.asarray(image).astype(float)
    if kind == "yellow":
        data *= np.array([0.97, 0.92, 0.74])
    elif kind == "gray":
        data *= 0.84
    elif kind == "fold":
        data *= (1 - 0.3 * np.exp(-np.arange(width) / 260))[None, :, None] * np.array([0.98, 0.95, 0.86])
    data += np.random.default_rng(1).normal(0, 3, (height, width, 1))
    return Image.fromarray(np.clip(data, 0, 255).astype(np.uint8))


@pytest.mark.parametrize("kind", ["yellow", "gray", "fold"])
def test_paper_turns_white_and_ink_keeps_its_color(kind):
    result = np.asarray(_whitened(tinted(kind), 200)).astype(int)
    mean = lambda y0, y1, x0, x1: result[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)
    for place in ((60, 130, 100, 1600), (1068, 1102, 960, 1180), (2080, 2110, 700, 1500)):
        assert mean(*place).min() >= 252, place
    red, blue, fill, cell = mean(1754, 1757, 1196, 1204), mean(1948, 1951, 299, 302), mean(2140, 2240, 300, 600), mean(962, 995, 700, 890)
    assert red[0] > 180 and red[1:].max() < 70
    assert blue[2] > blue[0] + 60
    assert fill[2] > 130 and fill[0] < 60
    assert cell[0] < 246 and cell[2] > cell[0] + 6  # The light heading of the table is still tinted.
    assert np.percentile(result[180:850, 170:900], 1) < 60
    gray = _whitened(tinted(kind).convert("L"), 200)
    assert gray.mode == "L" and np.asarray(gray)[60:130, 100:1600].mean() >= 252


def test_nearly_white_paper_turns_white_too():
    """It counted as white already, and looked gray beside the pages that were turned white."""
    paper = (np.asarray(scan(0, paper=250).convert("RGB")) * [0.996, 0.996, 0.988]).astype(np.uint8)
    assert paper[60:130, 100:1600].reshape(-1, 3).mean(axis=0).min() < 248
    result = np.asarray(_whitened(Image.fromarray(paper), 200))
    assert result[60:130, 100:1600].reshape(-1, 3).mean(axis=0).min() >= 252
    assert np.percentile(result[180:850, 170:900], 1) < 60


def test_photos_and_white_paper_are_left_alone(tmp_path):
    colors = np.random.default_rng(3).random((30, 40, 3)) * 255
    photo = Image.fromarray(colors.astype(np.uint8)).resize((1600, 1200), Image.Resampling.BICUBIC)
    for image in (photo, scan(0, paper=252), Image.new("1", (1200, 1600), 1), Image.new("RGB", (1200, 1600), (20, 20, 30))):
        assert _whitened(image, 200) is None


def test_white_paper_in_a_tilted_pdf_has_no_colored_corners(tmp_path):
    source = as_pdf(tmp_path / "scan.pdf", Image.fromarray((np.asarray(scan(3.0, paper=250).convert("RGB")) * [0.97, 0.92, 0.74]).astype(np.uint8)))
    result = fix_scan_pdf(source, tmp_path / "out.pdf", white=True)
    assert result["whitened"] == 1 and abs(result["found"][0]["angle"] - 3) <= 0.1
    renderer = _Renderer((tmp_path / "out.pdf").read_bytes())
    page = np.asarray(renderer.draw(0, longest=1200))
    renderer.close()
    for corner in (page[:20, :20], page[:20, -20:], page[-20:, :20], page[-20:, -20:]):
        assert corner.reshape(-1, 3).mean(axis=0).min() >= 250
    made, summary = fix_scan_image_white(tmp_path)
    assert summary["white"] == 1 and np.asarray(Image.open(made).convert("L"))[60:130, 100:1600].mean() >= 250


def fix_scan_image_white(folder):
    tinted("yellow").save(folder / "a.jpg", quality=92)
    return fix_scan_image(folder / "a.jpg", folder / "b", straighten=False, white=True)


def test_printed_photo_dots_are_not_dirt():
    """The dots of a printed photo are small and separate too, but packed together."""
    dots = np.full((1200, 1200), 250, np.uint8)
    for y in range(300, 900, 7):
        for x in range(300, 900, 7):
            dots[y:y + 2, x:x + 2] = 30
    assert _specks(dots, 200, "strong")[1] == 0


def test_pictures_stay_pictures(tmp_path):
    scan(-2.4, 0, SPOTS).save(tmp_path / "a.jpg", quality=95, dpi=(200, 200))
    made, found = fix_scan_image(tmp_path / "a.jpg", tmp_path / "made", clean="normal")
    assert made.suffix == ".jpg" and abs(found["angle"] + 2.4) <= 0.08 and found["specks"] >= len(SPOTS)
    with Image.open(made) as image:
        assert image.size == (1654, 2339) and round(image.info["dpi"][0]) == 200
        assert abs(measure_tilt(image).angle) <= 0.06


def test_batch_repairs_scans_and_previews_them(tmp_path):
    from foldpdf.batch_ops import BatchManager, normalize_batch_steps
    from test_batch_ops import _wait_job

    as_pdf(tmp_path / "scan.pdf", scan(1.8, 0, SPOTS))
    scan(-2.0, 0, SPOTS).save(tmp_path / "photo.png")
    steps = [{"operation": "mono", "options": {"mode": "bw"}}, {"operation": "scan", "options": {"clean": "normal"}}]
    assert [op for op, _ in normalize_batch_steps(steps=steps)] == ["scan", "mono"]
    with pytest.raises(PDFEngineError):
        normalize_batch_steps("scan", {"straighten": False, "clean": ""})
    manager = BatchManager(tmp_path / "work", tmp_path / "export", lambda *a: "id")
    manager.add_paths([tmp_path / "scan.pdf", tmp_path / "photo.png"], images=True)
    for item in manager.get_queue():
        for mono in (None, {"mode": "gray"}):
            shown = manager.preview(item["id"], 1, scan={"straighten": True, "clean": "normal"}, mono=mono)[0]
            assert abs(measure_tilt(Image.open(io.BytesIO(shown))).angle) <= 0.1
        _png, _w, _h, found = manager.preview(item["id"], 1, scan={"straighten": True, "angle": -4.0, "white": True})
        assert found["angle"] == -4 and found["specks"] == 0 and found["scan"]
    out = tmp_path / "out"
    out.mkdir()
    job = _wait_job(manager, manager.start_job(operation="scan", options={"clean": "normal"}, output_dir=str(out))["job_id"])
    assert job["succeeded"] == 2 and all("轉正 1 頁" in row["detail"] and "黑點" in row["detail"] for row in job["items"])
    assert sorted(p.suffix for p in out.iterdir()) == [".pdf", ".png"]


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_scan_panel_previews_applies_and_undoes(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    pages = [scan(2.1, 0, SPOTS), scan(-1.4, 0, SPOTS), scan(0)]
    pages[0].save(tmp_path / "scan.pdf", save_all=True, append_images=pages[1:], resolution=200)
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(tmp_path / "scan.pdf")
    session = server.app_state.session
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            preview, status, run = loc(".scan-preview"), loc("#scan-status"), loc("#btn-run-scan")
            measured = []
            import foldpdf.scan_ops as served
            real = served.measure_page
            monkeypatch.setattr(served, "measure_page", lambda *a: measured.append(1) or real(*a))

            # From the tools page nothing is chosen yet. The first choice brings up the document.
            page.click("#tab-tools")
            page.click('#tools-hub-grid [data-open-drawer="scan"]')
            expect(loc("#scan-straighten")).not_to_be_checked()
            expect(loc("#scan-clean")).not_to_be_checked()
            expect(run).to_be_disabled()
            loc("#scan-straighten").check()
            expect(status).to_have_text("第 1 頁：歪了 2.1°")
            expect(loc("#stage-reader")).to_be_visible()

            # Every page that comes into view shows its result, and keeps it.
            covered = loc(".reader-page-item:has(.scan-preview)")
            page.click("#btn-fit-page")
            page.click("#btn-next-page")
            expect(status).to_have_text("第 2 頁：歪了 1.4°")
            page.click("#btn-next-page")
            expect(status).to_have_text("第 3 頁：沒有傾斜")
            expect(covered).to_have_count(3)

            # Specks are another matter. The tilt of a page is measured once.
            before = len(measured)
            loc("#scan-clean").check()
            expect(status).to_have_text("第 3 頁：沒有傾斜，沒有黑點")
            loc("#scan-level").get_by_text("加強").click()
            loc("#scan-level").get_by_text("標準").click()
            page.click("#btn-prev-page")
            expect(status).to_contain_text("第 2 頁：歪了 1.4°，清除")
            assert before == 3 and len(measured) == 3
            loc("#scan-show").uncheck()
            expect(preview).to_have_count(0)
            revision = session.revision

            # Black edges are a choice of their own.
            loc("#scan-show").check()
            loc("#scan-edges").check()
            expect(status).to_contain_text("第 2 頁：歪了 1.4°，沒有黑邊，清除")
            loc("#scan-white").check()
            expect(status).to_contain_text("沒有黑邊，紙張變白，清除")
            loc("#scan-edges").uncheck()
            loc("#scan-white").uncheck()

            # An angle of one's own is for this page, with lines to compare.
            loc("#scan-clean").uncheck()
            loc("#scan-angle-mode").get_by_text("自己調整").click()
            expect(loc("#scan-scope")).to_have_value("current")
            page.click("#btn-scan-angle-more")
            expect(loc("#scan-angle-value")).to_have_text("順時針 0.1°")
            loc("#scan-angle").fill("1.4")
            expect(loc(".reader-page-item:nth-child(2) .scan-preview.with-lines")).to_have_count(1)
            assert session.revision == revision and not session.dirty
            run.click()
            expect(loc("#scan-result-box")).to_contain_text("轉正 1 頁")
            expect(preview).to_have_count(0)
            renderer = lambda i: measure_tilt(Image.open(io.BytesIO(session.render_page(session.pages[i]["uid"], 2.0)))).angle
            assert abs(renderer(0) - 2.1) <= 0.1 and abs(renderer(1)) <= 0.1

            # The rest at once. What was done is not chosen any more, and a straight page is not turned again.
            loc("#scan-scope").select_option("all")
            loc("#scan-straighten").check()
            run.click()
            expect(loc("#scan-result-box")).to_contain_text("轉正 1 頁")
            expect(loc("#loading-overlay")).to_be_hidden()
            expect(loc("#scan-straighten")).not_to_be_checked()
            assert abs(renderer(0)) <= 0.1 and abs(renderer(1)) <= 0.1
            page.click("#btn-prev-page")
            loc("#scan-clean").check()
            loc("#scan-straighten").check()
            expect(status).to_contain_text("第 1 頁：已經轉正過，清除")
            run.click()
            expect(loc("#scan-result-box")).to_contain_text("黑點")
            expect(loc("#scan-result-box")).not_to_contain_text("轉正")
            for _ in range(2):
                history = session.get_state()["history_index"]
                page.click("#btn-undo")
                expect(loc("#btn-redo")).to_be_enabled()
                page.wait_for_function("(i) => FoldPDFEditor && document.querySelectorAll('#loading-overlay:not(.hidden)').length === 0", arg=history)
                page.wait_for_timeout(300)
            assert abs(renderer(0) - 2.1) <= 0.1

            # The batch opens with the same step ready.
            loc("#scan-clean").check()
            page.click("#btn-scan-batch")
            expect(loc('input[data-batch-pipe="scan"]')).to_be_checked()
            expect(loc('[data-batch-summary="scan"]')).to_have_text("去黑點")
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_batch_step_works_like_the_tool_for_one_document(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    pages = [scan(2.1, 0, SPOTS), scan(-1.4, 0, SPOTS)]
    pages[0].save(tmp_path / "scan.pdf", save_all=True, append_images=pages[1:], resolution=200)
    with_edge(scan(-2.0, 0, SPOTS), "gap").save(tmp_path / "photo.png")
    server = FoldPDFServer()
    server.app_state.open_in_new_tab(tmp_path / "scan.pdf")
    server.app_state.batch_manager.add_paths([tmp_path / "scan.pdf", tmp_path / "photo.png"], images=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            box = lambda name: loc(f"#batch-scan-{name}")
            status, summary = box("status"), loc('[data-batch-summary="scan"]')

            # Nothing is chosen at first, and what depends on a choice is not shown.
            loc('input[data-batch-pipe="scan"]').check()
            for name in ("straighten", "edges", "white", "clean"):
                expect(box(name)).to_be_visible()
                expect(box(name)).not_to_be_checked()
            expect(summary).to_have_text("尚未勾選項目")
            for name in ("angle-box", "level-box"):
                expect(box(name)).to_be_hidden()
            page.click("#btn-batch-run")
            expect(loc(".toast.error")).to_contain_text("請至少勾選一項")

            # Each choice shows what it finds on this page, in the words of the tool.
            box("straighten").check()
            expect(status).to_have_text("第 1 頁：歪了 2.1°")
            expect(box("angle-box")).to_be_visible()
            box("clean").check()
            expect(status).to_contain_text("第 1 頁：歪了 2.1°，清除")
            expect(box("level-box")).to_be_visible()
            page.click("#batch-next")
            expect(status).to_contain_text("第 2 頁：歪了 1.4°")
            loc(".batch-file-select", has_text="photo.png").click()
            box("edges").check()
            box("white").check()
            expect(status).to_contain_text("第 1 頁：歪了 2.0°，清除黑邊，紙張變白，清除")
            expect(summary).to_have_text("轉正 · 去黑邊 · 變白 · 去黑點")
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "same.png")

            # An angle of one's own, with lines to compare.
            box("angle-mode").get_by_text("自己調整").click()
            page.click("#btn-batch-scan-angle-more")
            expect(box("angle-value")).to_have_text("順時針 0.1°")
            expect(loc("#batch-sheet.with-lines")).to_be_visible()
            box("angle-mode").get_by_text("自動偵測").click()
            expect(loc("#batch-sheet.with-lines")).to_have_count(0)
            # All choices are in sight, as in the tool, without the system's own menu.
            expect(loc('[id^="batch-scan"] select, #drawer-scan .sub-card select')).to_have_count(0)
            box("level").get_by_text("加強").click()
            expect(box("level-hint")).to_contain_text("可能誤刪小標點")
            if os.environ.get("FOLDPDF_SHOT"):
                page.wait_for_timeout(400)
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "seg.png")
            page.click('[data-batch-reset="scan"]')
            expect(box("level-hint")).to_contain_text("保留標點")
            for name in ("straighten", "edges", "white", "clean"):
                expect(box(name)).not_to_be_checked()

            # What was chosen for one document is taken along.
            page.click("#btn-batch-exit") if loc("#btn-batch-exit").count() else page.click("#tab-tools")
            page.click("#tab-tools")
            page.click('#tools-hub-grid [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            loc("#scan-white").check()
            # It read like a sentence that was cut off, without a frame and ending in "…".
            expect(loc("#btn-scan-batch")).to_have_text("改用批次修正多份檔案")
            assert loc("#btn-scan-batch").evaluate("b => getComputedStyle(b).borderTopColor") != "rgba(0, 0, 0, 0)"
            assert loc("#scan-status").evaluate("b => getComputedStyle(b).wordBreak") == "keep-all"
            at_rest(loc("#btn-scan-batch"))  # The panel makes room for the preview that has just been asked for.
            page.click("#btn-scan-batch")
            expect(summary).to_have_text("轉正 · 變白")
            expect(box("clean")).not_to_be_checked()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_each_split_side_keeps_its_scan_preview(tmp_path):
    """Clicking the other side moves the panel there; the page left behind went back to how it was."""
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    server = FoldPDFServer()
    for name, tilt in (("left.pdf", 2.1), ("right.pdf", -1.4)):
        scan(tilt, 0, SPOTS).save(tmp_path / name, resolution=200)
        server.app_state.open_in_new_tab(tmp_path / name)
    names = {s.doc_name: s for s in server.app_state.tabs.values()}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            loc(".doc-tab", has_text="left.pdf").first.click()
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            expect(loc("#split-pane-frame")).to_be_visible()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            focus = lambda side: loc(f".doc-tab-split-group.active .split-half-{side}").click()

            focus("left")
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc(".scan-preview")).to_be_visible()

            # Only the side the panel is open for is looked at.
            page.wait_for_timeout(600)
            expect(right.locator(".scan-preview")).to_have_count(0)

            # The panel is now for the right side, which starts with the last choice. The left keeps its preview.
            focus("right")
            expect(right.locator("#scan-straighten")).to_be_visible()
            expect(right.locator("#scan-straighten")).to_be_checked()
            expect(right.locator(".scan-preview")).to_be_visible()
            right.locator("#scan-straighten").uncheck()
            page.wait_for_timeout(600)
            expect(loc(".scan-preview")).to_be_visible()
            expect(right.locator(".scan-preview")).to_have_count(0)
            right.locator("#scan-clean").check()
            expect(right.locator(".scan-preview")).to_be_visible()
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "both.png")

            # And the other way round. Each side still has its own choice.
            focus("left")
            expect(loc("#scan-straighten")).to_be_checked()
            expect(loc("#scan-clean")).not_to_be_checked()
            page.wait_for_timeout(600)
            expect(right.locator(".scan-preview")).to_be_visible()

            # What was applied stays when the other side is used.
            before, mine = names["right.pdf"].revision, names["left.pdf"].revision
            page.click("#btn-run-scan")
            expect(loc("#scan-result-box")).to_contain_text("轉正 1 頁")
            assert names["left.pdf"].revision != mine and names["right.pdf"].revision == before
            shown = loc("#reader-pages-stack .preview-canvas-wrap img").first.get_attribute("src")
            focus("right")
            page.wait_for_timeout(600)
            assert loc("#reader-pages-stack .preview-canvas-wrap img").first.get_attribute("src") == shown
            expect(loc(".scan-preview")).to_have_count(0)

            # Closing the tool does not take back what is on screen.
            focus("left")
            expect(right.locator(".scan-preview")).to_be_visible()
            loc("#btn-drawer-back").click()
            page.wait_for_timeout(600)
            expect(right.locator(".scan-preview")).to_be_visible()
            expect(loc(".scan-preview")).to_have_count(0)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_a_scan_preview_counts_as_unsaved(tmp_path):
    """The page looked corrected, but the tab had no mark, closing did not ask and saving kept the old page."""
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    server = FoldPDFServer()
    for name, tilt in (("left.pdf", 2.1), ("right.pdf", -1.4), ("even.pdf", 0)):
        scan(tilt, 0, SPOTS).save(tmp_path / name, resolution=200)
        server.app_state.open_in_new_tab(tmp_path / name)
    names = {s.doc_name: s for s in server.app_state.tabs.values()}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            tab = lambda name: loc(".doc-tab", has=page.get_by_text(name, exact=True))
            dot = lambda name: tab(name).locator(".dirty-dot")

            # Nothing to correct on this page, so there is nothing to lose.
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc("#scan-status")).to_contain_text("沒有傾斜")
            expect(dot("even.pdf")).to_be_hidden()

            # The next document starts with the same choice.
            expect(dot("left.pdf")).to_be_hidden()
            tab("left.pdf").click()
            expect(loc("#scan-straighten")).to_be_checked()
            expect(loc(".scan-preview")).to_be_visible()
            expect(dot("left.pdf")).to_be_visible()
            expect(loc("#status-save")).to_have_text("尚未儲存")
            assert not names["left.pdf"].dirty
            # A change belongs to the document it was made for.
            tab("right.pdf").click()
            expect(dot("right.pdf")).to_be_visible()
            loc("#scan-straighten").uncheck()
            expect(dot("right.pdf")).to_be_hidden()
            expect(dot("left.pdf")).to_be_visible()

            # Closing asks, also while another document is shown.
            tab("left.pdf").locator(".tab-close").click()
            expect(loc("#close-tab-dirty-warn")).to_contain_text("掃描檔修正尚未儲存")
            expect(loc("#btn-close-tab-save-and-close")).to_be_visible()
            page.click("#btn-close-tab-cancel")
            tab("left.pdf").click()
            expect(loc("#scan-straighten")).to_be_checked()
            expect(loc(".scan-preview")).to_be_visible()

            # The same for the right side of a split.
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            tab("right.pdf").click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            loc(".doc-tab-split-group.active .split-half-right").click()
            right.locator("#scan-clean").check()
            expect(right.locator(".scan-preview")).to_be_visible()
            expect(dot("right.pdf")).to_be_visible()
            expect(dot("left.pdf")).to_be_visible()
            tab("right.pdf").locator(".tab-close").click()
            expect(loc("#close-tab-dirty-warn")).to_contain_text("掃描檔修正尚未儲存")
            page.click("#btn-close-tab-cancel")

            # Saving keeps what is on screen.
            loc(".doc-tab-split-group.active .split-half-left").click()
            before, other = names["left.pdf"].revision, names["right.pdf"].revision
            with page.expect_download() as saved:
                page.keyboard.press("Control+s")
            assert names["left.pdf"].revision > before and names["right.pdf"].revision == other
            saved.value.save_as(tmp_path / "saved.pdf")
            assert abs(measure_page(tmp_path / "saved.pdf").angle) < 0.15
            expect(dot("left.pdf")).to_be_hidden()
            expect(loc("#scan-straighten")).not_to_be_checked()
            with page.expect_download():
                loc(".doc-tab-split-group.active .split-half-right").click()
                tab("right.pdf").locator(".tab-close").click()
                page.click("#btn-close-tab-save-and-close")
            expect(tab("right.pdf")).to_have_count(0)

            # Only taking the choice back does, also after the tool was closed.
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-clean").check()
            expect(dot("left.pdf")).to_be_visible()
            loc("#btn-drawer-back").click()
            expect(loc(".toast", has_text="會保留在畫面上")).to_be_visible()
            expect(loc(".scan-preview")).to_be_visible()
            expect(dot("left.pdf")).to_be_visible()
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-clean").uncheck()
            expect(loc(".scan-preview")).to_have_count(0)
            expect(dot("left.pdf")).to_be_hidden()
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_scan_choices_stay_with_a_split_while_another_tab_is_shown(tmp_path):
    """Going from the split to a single tab closed the panel, and both pages were back to how they were."""
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    server = FoldPDFServer()
    for name, tilt in (("left.pdf", 2.1), ("right.pdf", -1.4), ("single.pdf", 1.0)):
        scan(tilt, 0, SPOTS).save(tmp_path / name, resolution=200)
        server.app_state.open_in_new_tab(tmp_path / name)
    left = next(s for s in server.app_state.tabs.values() if s.doc_name == "left.pdf")
    tilt = lambda doc: measure_page(doc.sources[doc.pages[0]["source_id"]], doc.pages[0]["page_index"]).angle
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            tab = lambda name: loc("#doc-tabs-strip [data-tab-id]", has=page.get_by_text(name, exact=True))
            dot = lambda name: tab(name).locator(".dirty-dot")
            tab("left.pdf").click()
            expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
            page.wait_for_timeout(500)
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            tab("right.pdf").click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            tab("left.pdf").click()
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc(".scan-preview")).to_be_visible()
            tab("right.pdf").click()
            right.locator("#scan-clean").check()
            expect(right.locator(".scan-preview")).to_be_visible()

            # Another tab, on which nothing was chosen, and back.
            tab("single.pdf").click()
            expect(loc(".doc-tab.active", has_text="single.pdf")).to_be_visible()
            page.wait_for_timeout(600)
            expect(loc(".scan-preview")).to_have_count(0)
            for name, marked in (("left.pdf", True), ("right.pdf", True), ("single.pdf", False)):
                expect(dot(name)).to_be_visible() if marked else expect(dot(name)).to_be_hidden()
            tab("left.pdf").click()
            expect(loc(".scan-preview")).to_be_visible()
            expect(right.locator(".scan-preview")).to_be_visible()
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            expect(loc("#scan-straighten")).to_be_checked()
            expect(loc("#scan-clean")).not_to_be_checked()

            # Going round the tabs again and again changes nothing, for a single document either.
            tab("single.pdf").click()
            expect(loc(".doc-tab.active", has_text="single.pdf")).to_be_visible()
            if loc("#scan-straighten").is_hidden():
                page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc(".scan-preview")).to_be_visible()
            for _ in range(4):
                for name in ("right.pdf", "single.pdf", "left.pdf", "right.pdf", "single.pdf"):
                    tab(name).click()
                    page.wait_for_timeout(60)
            expect(loc(".scan-preview")).to_be_visible()
            for name in ("left.pdf", "right.pdf", "single.pdf"):
                expect(dot(name)).to_be_visible()

            # The right document is closed from elsewhere: it asks, and saving includes what was seen.
            tab("single.pdf").click()
            expect(loc(".doc-tab.active", has_text="single.pdf")).to_be_visible()
            tab("right.pdf").locator(".tab-close").click()
            expect(loc("#close-tab-dirty-warn")).to_contain_text("掃描檔修正尚未儲存")
            with page.expect_download() as saved:
                page.click("#btn-close-tab-save-and-close")
            saved.value.save_as(tmp_path / "saved.pdf")
            expect(tab("right.pdf")).to_have_count(0)
            seen = fix_scan_pdf(tmp_path / "saved.pdf", tmp_path / "again.pdf", straighten=False, clean="normal")
            first = fix_scan_pdf(tmp_path / "right.pdf", tmp_path / "first.pdf", straighten=False, clean="normal")
            assert first["specks"] >= 3 and not seen["specks"]

            # Another tool, turning a page and starting an edit do not take it back either.
            tab("left.pdf").click()
            expect(loc(".scan-preview")).to_be_visible()
            if loc("#btn-drawer-back").is_visible():
                loc("#btn-drawer-back").click()
            page.click('#tool-rail-list [data-open-drawer="watermark"]')
            page.wait_for_timeout(500)
            expect(loc(".scan-preview")).to_be_visible()
            assert abs(measure_page(tmp_path / "left.pdf").angle) > 1.5
            page.click("#btn-rotate-right")
            expect(loc(".scan-preview")).to_have_count(0)
            page.wait_for_timeout(800)
            assert left.pages[0]["rotation"] == 90 and left.dirty and abs(tilt(left)) < 0.15
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_editing_one_split_side_does_not_take_back_the_scan_correction_of_the_other(tmp_path):
    """Starting an edit put the scan tool away, and the other page was back to how it was."""
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    server = FoldPDFServer()
    for name, tilt in (("left.pdf", 2.1), ("right.pdf", -1.4)):
        scan(tilt, 0, SPOTS).save(tmp_path / name, resolution=200)
        server.app_state.open_in_new_tab(tmp_path / name)
    names = {s.doc_name: s for s in server.app_state.tabs.values()}
    left, other = names["left.pdf"], names["right.pdf"]
    tilt_of = lambda doc: abs(measure_page(doc.sources[doc.pages[0]["source_id"]], doc.pages[0]["page_index"]).angle)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            loc(".doc-tab", has_text="left.pdf").first.click()
            expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
            page.wait_for_timeout(500)
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            focus = lambda side: loc(f".doc-tab-split-group.active .split-half-{side}").click()
            focus("left")
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc(".scan-preview")).to_be_visible()

            # Drawing on the right: the left page stays as it is shown, whatever is clicked.
            focus("right")
            right.locator("#scan-straighten").uncheck()
            loc('#edit-rail [data-canvas-tool="rect"]').click()
            box = right.locator(".page-overlay-layer").first.bounding_box()
            page.mouse.move(box["x"] + 60, box["y"] + 80)
            page.mouse.down()
            page.mouse.move(box["x"] + 200, box["y"] + 160, steps=3)
            page.mouse.up()
            for _ in range(4):
                focus("left")
                focus("right")
            page.wait_for_timeout(500)
            expect(loc(".scan-preview")).to_be_visible()
            drawn = lambda: page.frame(url=re.compile("split")).evaluate("FoldPDFEditor.annotationPayload().length")
            assert drawn() == 1
            assert tilt_of(left) > 1.5 and not left.dirty
            page.evaluate("document.activeElement.blur()")
            page.keyboard.press("Escape")
            page.keyboard.press("Control+z")
            page.wait_for_timeout(300)
            assert drawn() == 0

            # Changing text needs the corrected page in the document.
            loc('#edit-rail [data-canvas-tool="text_edit"]').click()
            expect(loc(".scan-preview")).to_have_count(0)
            page.wait_for_timeout(800)
            assert tilt_of(left) < 0.15 and tilt_of(other) > 1 and left.dirty and not other.dirty
            assert loc("#reader-pages-stack img").first.get_attribute("src").split("/page/")[1].startswith(left.pages[0]["uid"])
            for _ in range(4):
                focus("left")
                focus("right")
            page.wait_for_timeout(500)
            assert tilt_of(left) < 0.15
            expect(loc(".doc-tab-split-group.active .split-half-left .dirty-dot")).to_be_visible()

            # The correction is one step that can be undone.
            loc('#edit-rail [data-canvas-tool="text_edit"]').click()
            focus("left")
            page.keyboard.press("Control+z")
            page.wait_for_timeout(800)
            assert tilt_of(left) > 1.5

            # The small pages of the organize view show the document, so it is brought up to date first.
            if loc("#scan-straighten").is_hidden():
                page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc(".scan-preview")).to_be_visible()
            page.click("#btn-toggle-organize")
            page.wait_for_timeout(1500)
            expect(loc("#stage-organize")).to_be_visible()
            assert tilt_of(left) < 0.15
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_a_capture_takes_the_scan_preview_and_leaves_the_document_alone(tmp_path):
    """Choosing the capture tool corrected every page of the document first."""
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    server = FoldPDFServer()
    for name, tilt in (("left.pdf", 2.1), ("right.pdf", -1.4)):
        scan(tilt, 0, SPOTS).save(tmp_path / name, resolution=200)
        server.app_state.open_in_new_tab(tmp_path / name)
    names = {s.doc_name: s for s in server.app_state.tabs.values()}
    before = {name: s.revision for name, s in names.items()}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors, corrected = [], []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("request", lambda request: corrected.append(request.url) if request.url.endswith("/scan_fix") else None)
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            tool = loc('#edit-rail [data-canvas-tool="capture"]')

            def tilt_of_capture(frame, name):
                tool.click()
                expect(tool).to_have_attribute("aria-pressed", "true")
                box = frame.locator(".page-overlay-layer").first.bounding_box()
                view = frame.locator("#reader-scroll").bounding_box()
                bottom = min(box["y"] + box["height"], view["y"] + view["height"]) - 3
                page.mouse.move(box["x"] + 2, max(box["y"], view["y"]) + 3)
                page.mouse.down()
                page.mouse.move(box["x"] + box["width"] - 3, bottom, steps=3)
                page.mouse.up()
                with page.expect_download() as saved:
                    frame.locator('#capture-bar [data-capture="save"]').click()
                saved.value.save_as(tmp_path / name)
                with Image.open(tmp_path / name) as picture:
                    return abs(measure_tilt(picture.convert("L")).angle)

            loc(".doc-tab", has_text="left.pdf").first.click()
            expect(loc(".doc-tab.active", has_text="left.pdf")).to_be_visible()
            assert tilt_of_capture(page, "plain.png") > 1.8
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc(".scan-preview")).to_be_visible()
            assert tilt_of_capture(page, "shown.png") < 0.2
            expect(loc(".scan-preview")).to_be_visible()
            expect(loc("#scan-straighten")).to_be_checked()

            # With the preview switched off, the page as it is in the document
            page.click('#tool-rail-list [data-open-drawer="scan"]') if not loc("#scan-show").is_visible() else None
            loc("#scan-show").uncheck()
            expect(loc(".scan-preview")).to_have_count(0)
            assert tilt_of_capture(page, "original.png") > 1.8

            # The same on the right side of a split
            expect(loc(".doc-tab.active")).not_to_contain_text("right.pdf")
            loc(".doc-tab", has_text="right.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            loc(".doc-tab-split-group.active .split-half-right").click()
            right.locator("#scan-straighten").check()
            expect(right.locator(".scan-preview")).to_be_visible()
            assert tilt_of_capture(right, "right.png") < 0.2
            expect(right.locator(".scan-preview")).to_be_visible()

            assert {name: s.revision for name, s in names.items()} == before and not corrected

            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_drawing_on_a_scan_preview_corrects_the_document_only_when_saving(tmp_path):
    """Every tool in the left rail corrected the whole document before it could be used."""
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    server = FoldPDFServer()
    pages = [scan(tilt, 0, SPOTS).convert("RGB") for tilt in (2.1, -1.6)]
    pages[0].save(tmp_path / "scan.pdf", resolution=200, save_all=True, append_images=pages[1:])
    server.app_state.open_in_new_tab(tmp_path / "scan.pdf")
    session = server.app_state.session
    before = session.revision
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            context = browser.new_context(viewport={"width": 1500, "height": 1000})
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page = context.new_page()
            errors, corrected = [], []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("request", lambda request: corrected.append(request.url) if request.url.endswith("/scan_fix") else None)
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-page-item img").first).to_be_visible()
            layer = loc(".page-overlay-layer").first
            drafts = lambda: page.evaluate("FoldPDFEditor.annotationPayload()")

            def drag(tool, start, end):
                loc(f'#edit-rail [data-canvas-tool="{tool}"]').click()
                page.wait_for_timeout(250)
                box = layer.bounding_box()
                at = lambda p: (box["x"] + p[0] * box["width"], box["y"] + p[1] * box["height"])
                page.mouse.move(*at(start))
                page.mouse.down()
                page.mouse.move(*at(end), steps=3)
                page.mouse.up()
                key("Escape")

            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc(".scan-preview").first).to_be_visible()

            # A line exactly level on the page as it is shown, a shape, and a pasted picture
            drag("rect", (.1, .1), (.9, .3))
            drag("line", (.1, .35), (.9, .35))
            page.evaluate("""async () => {
                const c = Object.assign(document.createElement("canvas"), { width: 60, height: 60 });
                const blob = await new Promise(done => c.toBlob(done, "image/png"));
                await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]); }""")
            key("Control+v")
            expect(loc(".overlay-draft-item img")).to_have_count(1)
            for name in ("textbox", "note", "highlight", "eraser", "ink", "arrow", "ellipse"):
                button = loc(f'#edit-rail [data-canvas-tool="{name}"]')
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                button.click()
            assert not corrected and session.revision == before
            expect(loc(".scan-preview").first).to_be_visible()
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "defer.png")
            drawn = drafts()
            assert [d["type"] for d in drawn] == ["rect", "ink", "image"]

            # Saving corrects the page and puts the drawings on it as they were shown.
            with page.expect_download() as saved:
                key("Control+s")
            saved.value.save_as(tmp_path / "saved.pdf")
            assert len(corrected) == 1
            assert abs(measure_page(tmp_path / "saved.pdf", 0).angle) < 0.15 and abs(measure_page(tmp_path / "saved.pdf", 1).angle) < 0.15
            renderer = _Renderer((tmp_path / "saved.pdf").read_bytes())
            pixels = np.asarray(renderer.draw(0, longest=2000).convert("RGB")).astype(int)
            renderer.close()
            line = drawn[0]
            color = [int(line["color"][i:i + 2], 16) for i in (1, 3, 5)]
            rows, columns = np.nonzero(abs(pixels - color).max(axis=2) < 60)
            left, right = (np.median(rows[(abs(columns - x * pixels.shape[1]) < 20) & (rows < .2 * pixels.shape[0])]) for x in (.2, .8))
            assert abs(left - right) <= 1, "the frame was turned with the page"
            assert abs(left / pixels.shape[0] - line["ny"]) < .004

            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_scan_correction_goes_under_drawings_and_comes_first_where_it_must(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    server = FoldPDFServer()
    scan(2.1, 0, SPOTS).save(tmp_path / "scan.pdf", resolution=200)
    server.app_state.open_in_new_tab(tmp_path / "scan.pdf")
    session = server.app_state.session
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(server.start())
            loc, key = page.locator, page.keyboard.press
            expect(loc("#splash-overlay")).to_be_hidden()
            expect(loc(".reader-page-item img").first).to_be_visible()
            drafts = lambda: page.evaluate("FoldPDFEditor.annotationPayload()")
            rail = lambda name: loc(f'#edit-rail [data-canvas-tool="{name}"]')

            def frame():
                rail("rect").click()
                page.wait_for_timeout(250)
                box = loc(".page-overlay-layer").first.bounding_box()
                page.mouse.move(box["x"] + 100, box["y"] + 100)
                page.mouse.down()
                page.mouse.move(box["x"] + 300, box["y"] + 200, steps=3)
                page.mouse.up()
                key("Escape")

            frame()
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            loc("#scan-straighten").check()
            expect(loc(".scan-preview").first).to_be_visible()
            kept, revision = drafts(), session.revision
            page.click("#btn-run-scan")
            expect(loc(".scan-preview")).to_have_count(0, timeout=15000)
            assert session.revision > revision and drafts() == kept
            # The steps go back in the order in which they were made: the correction, then the drawing.
            page.evaluate("document.activeElement.blur()")
            key("Control+z")
            page.wait_for_timeout(800)
            assert drafts() == kept and session.get_state()["history_index"] == 0
            key("Control+z")
            page.wait_for_timeout(300)
            assert drafts() == []

            # A choice of pages is applied when the drawing starts, and so is any for editing the text.
            for scope, tool in (("current", rail("rect")), ("all", rail("text_edit"))):
                loc("#scan-scope").select_option(scope)
                loc("#scan-straighten").check()
                expect(loc(".scan-preview").first).to_be_visible()
                revision = session.revision
                tool.click()
                expect(loc(".scan-preview")).to_have_count(0, timeout=15000)
                assert session.revision > revision
                key("Escape")
                page.evaluate("FoldPDFEditor.setMode(null)")
                page.evaluate("document.activeElement.blur()")
                key("Control+z")
                page.wait_for_timeout(800)
            assert not errors, errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
def test_scan_tool_starts_with_everything_and_then_with_the_last_choice(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from foldpdf.server import FoldPDFServer

    settings = tmp_path / "profile" / "workspace.json"
    settings.unlink()
    for name, tilt in (("one.pdf", 2.1), ("two.pdf", -1.4), ("three.pdf", 1.7)):
        scan(tilt, 0, SPOTS).save(tmp_path / name, resolution=200)
    names = ("straighten", "edges", "white", "clean")

    def ticked(scope, prefix="scan"):
        return [name for name in names if scope.locator(f"#{prefix}-{name}").is_checked()]

    def start(browser, *files):
        server = FoldPDFServer()
        for name in files:
            server.app_state.open_in_new_tab(tmp_path / name)
        page = browser.new_page(viewport={"width": 1500, "height": 900})
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(server.start())
        expect(page.locator("#splash-overlay")).to_be_hidden()
        return server, page

    errors, servers = [], []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            server, page = start(browser, "one.pdf", "two.pdf", "three.pdf")
            servers.append(server)
            loc = page.locator
            tab = lambda name: loc(".doc-tab", has_text=name).first
            tab("one.pdf").click()
            expect(loc(".doc-tab.active", has_text="one.pdf")).to_be_visible()
            page.wait_for_timeout(400)

            # Everything at first. A document the tool was not opened for stays as it is.
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            assert ticked(page) == list(names)
            expect(loc("#scan-status")).to_contain_text("歪了 2.1°")
            expect(loc(".scan-preview").first).to_be_visible()
            expect(tab("two.pdf").locator(".dirty-dot")).to_be_hidden()
            if os.environ.get("FOLDPDF_SHOT"):
                page.screenshot(path=os.environ["FOLDPDF_SHOT"] + "scanall.png")

            # One click takes everything back or chooses everything.
            every = loc("#btn-scan-all")
            expect(every).to_have_text("取消全選")
            every.click()
            assert ticked(page) == []
            expect(loc(".scan-preview")).to_have_count(0)
            expect(tab("one.pdf").locator(".dirty-dot")).to_be_hidden()
            expect(loc("#btn-run-scan")).to_be_disabled()
            expect(every).to_have_text("全選")
            # Taking everything back was about this document. The next one starts as before.
            tab("two.pdf").click()
            expect(loc(".doc-tab.active", has_text="two.pdf")).to_be_visible()
            expect(loc("#scan-white")).to_be_checked()
            assert ticked(page) == list(names)

            # The last choice is where the next document starts, also in the batch.
            loc("#scan-white").uncheck()
            loc("#scan-level").get_by_text("輕微").click()
            expect(every).to_have_text("全選")
            tab("one.pdf").click()
            expect(loc("#scan-straighten")).not_to_be_checked()
            assert ticked(page) == []
            tab("three.pdf").click()
            expect(loc("#scan-straighten")).to_be_checked()
            assert ticked(page) == ["straighten", "edges", "clean"] and loc("#scan-level input:checked").input_value() == "light"
            loc("#btn-drawer-back").click()
            page.click('#tool-rail-list [data-open-drawer="batch"]')
            loc('input[data-batch-pipe="scan"]').check()
            assert ticked(page, "batch-scan") == ["straighten", "edges", "clean"]
            loc("#btn-batch-scan-all").click()
            assert ticked(page, "batch-scan") == list(names)
            expect(loc("#btn-batch-scan-all")).to_have_text("取消全選")
            loc("#btn-batch-scan-all").click()
            expect(loc('[data-batch-summary="scan"]')).to_have_text("尚未勾選項目")
            page.close()

            # It is still known the next time the program starts, and the side of a split that is not in use is left alone.
            assert json.loads(settings.read_text(encoding="utf-8"))["scanChoice"] == {
                "straighten": True, "clean": True, "edges": True, "white": False, "level": "light"}
            server, page = start(browser, "one.pdf", "two.pdf")
            servers.append(server)
            loc = page.locator
            loc(".doc-tab", has_text="one.pdf").first.click()
            expect(loc(".doc-tab.active", has_text="one.pdf")).to_be_visible()
            page.wait_for_timeout(400)
            expect(loc(".doc-tab.active")).not_to_contain_text("two.pdf")
            loc(".doc-tab", has_text="two.pdf").first.click(button="right")
            loc(".ctx-item", has_text="加入分割").first.click()
            right = page.frame_locator("#split-pane-frame")
            expect(right.locator(".reader-page-item img").first).to_be_visible()
            loc(".doc-tab-split-group.active .split-half-left").click()
            page.click('#tool-rail-list [data-open-drawer="scan"]')
            expect(loc(".scan-preview").first).to_be_visible()
            page.wait_for_timeout(1500)
            assert ticked(page) == ["straighten", "edges", "clean"]
            expect(right.locator(".scan-preview")).to_have_count(0)
            loc(".doc-tab-split-group.active .split-half-right").click()
            expect(right.locator(".scan-preview").first).to_be_visible()
            assert ticked(right) == ["straighten", "edges", "clean"]
            expect(loc(".scan-preview").first).to_be_visible()

            # What was done is not done again.
            right.locator("#btn-run-scan").click()
            expect(right.locator("#scan-result-box")).to_contain_text("轉正 1 頁", timeout=20000)
            assert ticked(right) == []
            assert not errors, errors
            browser.close()
    finally:
        for server in servers:
            server.stop()


def test_only_a_complete_scan_choice_is_kept(tmp_path):
    from foldpdf.workspace import _preferences

    choice = {"straighten": True, "clean": False, "edges": True, "white": True, "level": "strong"}
    assert _preferences({"scanChoice": {**choice, "more": 1}}) == {"scanChoice": choice}
    for bad in ({**choice, "level": "all"}, {**choice, "white": 1}, {"straighten": True}, "all", None):
        assert _preferences({"scanChoice": bad}) == {}


@pytest.mark.parametrize("size", [(1, 1), (3, 200), (40, 40), (65, 500)])
def test_tiny_pictures_are_left_as_they_are(tmp_path, size):
    from foldpdf.scan_ops import fix_scan_image

    Image.new("RGB", size, (230, 225, 200)).save(tmp_path / "dot.png")
    made, _summary = fix_scan_image(tmp_path / "dot.png", tmp_path / "out", straighten=True, clean="strong", edges=True, white=True)
    with Image.open(made) as picture:
        assert picture.size == size
