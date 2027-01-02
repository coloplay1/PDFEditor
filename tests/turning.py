"""A page whose corners all differ, to be turned in every way, and what is needed to check where things are on it.

`sheet()` draws the page as it shall look and stores it with any /Rotate. Two files that look alike must still look alike
after the same work, however each of them came to its direction: that is how the tests find what is counted wrongly.
"""
from __future__ import annotations

import io
import math
from pathlib import Path

import numpy as np
import pikepdf
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from foldpdf.pdf_engine import render_page_png

TURNS = (0, 90, 180, 270)
SIZE = (420, 600)  # Of the page before it is turned, in points
MM = 72 / 25.4

# Where the middle of each is on the upright page, as a share of it, and its color
CORNERS = {"TL": (0.12, 0.08, (214, 40, 40)), "TR": (0.88, 0.08, (20, 150, 60)),
           "BL": (0.12, 0.92, (40, 70, 210)), "BR": (0.88, 0.92, (240, 140, 0))}
# A picture with four different quarters: upper left, upper right, lower left, lower right
QUARTERS = ((0, 190, 200), (200, 0, 190), (120, 70, 20), (110, 200, 20))
ADDED = ((250, 230, 0), (90, 0, 90), (130, 200, 255), (255, 120, 90))  # The same for a picture that the test puts on the page


def turned(x: float, y: float, turn: int) -> tuple[float, float]:
    """A place on the page, as a share of it, after the page was turned to the right"""
    for _ in range(turn % 360 // 90):
        x, y = 1 - y, x
    return x, y


def quarters(size: int = 120, colors=ADDED) -> Image.Image:
    image = Image.new("RGB", (size, size))
    for i, color in enumerate(colors):
        x, y = i % 2 * size // 2, i // 2 * size // 2
        image.paste(color, (x, y, x + size // 2, y + size // 2))
    return image


def _draw(c: Canvas, scan: bool) -> None:
    w, h = SIZE
    at = {name: (x * w, h - y * h) for name, (x, y, _) in CORNERS.items()}
    fill = lambda name: c.setFillColorRGB(*[v / 255 for v in CORNERS[name][2]])
    fill("TL")
    c.rect(at["TL"][0] - 18, at["TL"][1] - 18, 36, 36, stroke=0, fill=1)
    fill("TR")
    c.circle(*at["TR"], 20, stroke=0, fill=1)
    fill("BL")
    (x, y), path = at["BL"], c.beginPath()
    path.moveTo(x - 20, y - 16)
    path.lineTo(x + 20, y - 16)
    path.lineTo(x, y + 20)
    path.close()
    c.drawPath(path, stroke=0, fill=1)
    fill("BR")
    x, y = at["BR"]
    c.rect(x - 20, y - 6, 40, 12, stroke=0, fill=1)
    c.rect(x - 6, y - 20, 12, 40, stroke=0, fill=1)
    c.setFillColorRGB(0.1, 0.1, 0.1)
    c.setFont("Helvetica-Bold", 13)
    for name, (x, y) in at.items():
        c.drawCentredString(x, y + (30 if name[0] == "B" else -40), f"{name}-corner")
    c.setFont("Helvetica", 16)
    for i, line in enumerate(("Contract number TEST-2027-001", "Delivery within thirty days", "Total amount 12,345 dollars")):
        c.drawString(0.16 * w, h - (0.3 + 0.05 * i) * h, line)
    c.drawImage(ImageReader(quarters(colors=QUARTERS)), 0.55 * w, h - 0.72 * h, 100, 100)
    if scan:  # A dark edge of the scanner on the left
        c.setFillColorRGB(0.05, 0.05, 0.05)
        c.rect(0, 0, 7, h, stroke=0, fill=1)


def sheet(path: str | Path, *, look: int = 0, rotate: int = 0, origin: tuple[float, float] = (0, 0), inherited: bool = False,
          cropped: bool = False, scan: bool = False, tilt: float = 0.0, form: bool = False, pages: int = 1) -> Path:
    """The page turned by "look", stored with /Rotate. It looks the same for every rotate, origin, inherited and cropped.

    origin: the lower left corner of the page is not at 0, 0. inherited: /Rotate is in the tree above the page.
    cropped: the page is a part of a larger sheet. scan: one picture of the page.
    """
    w, h = SIZE
    lying = (look - rotate) % 180  # How the content is laid onto the stored page, which is turned by rotate afterwards
    stored = (h, w) if lying else (w, h)
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=stored)
    for _ in range(pages):
        c.saveState()
        c.transform(*{0: (1, 0, 0, 1, 0, 0), 90: (0, -1, 1, 0, 0, w), 180: (-1, 0, 0, -1, w, h), 270: (0, 1, -1, 0, h, 0)}[(look - rotate) % 360])
        if scan:
            inner = io.BytesIO()
            one = Canvas(inner, pagesize=SIZE)
            _draw(one, True)
            one.save()
            folder = Path(path).parent / f"_{Path(path).stem}.pdf"
            folder.write_bytes(inner.getvalue())
            image = Image.open(io.BytesIO(render_page_png(folder, 0, scale=200 / 72))).convert("RGB")
            folder.unlink()
            if tilt:
                image = image.rotate(tilt, Image.Resampling.BICUBIC, fillcolor="white")
            c.drawImage(ImageReader(image), 0, 0, w, h)
        else:
            _draw(c, False)
        c.restoreState()
        if form:
            # A field cannot be drawn through a matrix. It goes where the part below the picture is shown.
            x0, y0, x1, y1 = 0.16, 0.78, 0.6, 0.83
            (ax, ay), (bx, by) = turned(x0, y0, look - rotate), turned(x1, y1, look - rotate)
            left, right, top, bottom = min(ax, bx), max(ax, bx), min(ay, by), max(ay, by)
            c.acroForm.textfield(name="field", x=left * stored[0], y=(1 - bottom) * stored[1], width=(right - left) * stored[0],
                                 height=(bottom - top) * stored[1], value="", borderWidth=1)
        c.showPage()
    c.save()
    with pikepdf.open(io.BytesIO(buf.getvalue())) as pdf:
        for page in pdf.pages:
            x, y = origin
            if x or y or cropped:
                page.contents_add(f"q 1 0 0 1 {x} {y} cm".encode(), prepend=True)
                page.contents_add(b"Q")
                for note in page.obj.get("/Annots") or []:
                    note["/Rect"] = pikepdf.Array([float(v) + (y if i % 2 else x) for i, v in enumerate(note["/Rect"])])
            box = [x, y, x + stored[0], y + stored[1]]
            page.obj["/MediaBox"] = pikepdf.Array([x - 40, y - 25, x + stored[0] + 15, y + stored[1] + 60] if cropped else box)
            if cropped:
                page.obj["/CropBox"] = pikepdf.Array(box)
            if "/Rotate" in page.obj:
                del page.obj["/Rotate"]
            if rotate and not inherited:
                page.obj["/Rotate"] = rotate
        if rotate and inherited:
            pdf.Root.Pages["/Rotate"] = rotate
        pdf.save(str(path))
    return Path(path)


def picture(path: str | Path, page: int = 0, scale: float = 1.0) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(render_page_png(path, page, scale=scale, forms=True))).convert("RGB")).astype(int)


def found(image: np.ndarray, color: tuple[int, int, int], near: int = 26) -> tuple[float, float] | None:
    """The middle of all that has this color, as a share of the page"""
    y, x = np.nonzero(np.abs(image - np.array(color)).max(axis=2) <= near)
    return ((x.min() + x.max() + 1) / 2 / image.shape[1], (y.min() + y.max() + 1) / 2 / image.shape[0]) if len(x) > 12 else None


def check_corners(image: np.ndarray, look: int, leave: tuple[str, ...] = (), within: float = 0.012) -> None:
    for name, (x, y, color) in CORNERS.items():
        if name in leave:
            continue
        at, wanted = found(image, color), turned(x, y, look)
        assert at and math.dist(at, wanted) <= within, f"{name} is at {at} and not at {wanted}"


def check_quarters(image: np.ndarray, at: tuple[float, float], turn: int = 0, within: float = 0.02, colors=ADDED) -> None:
    """A picture of four quarters is there, and lies the way it should"""
    places = [found(image, color, 18) for color in colors]
    assert all(places), places
    middle = [sum(p[i] for p in places) / 4 for i in (0, 1)]
    assert math.dist(middle, at) <= within, f"The picture is at {middle} and not at {at}"
    for (x, y), place in zip(((0, 0), (1, 0), (0, 1), (1, 1)), places):
        right, down = turned(x, y, turn)
        assert (place[0] > middle[0]) == bool(right) and (place[1] > middle[1]) == bool(down), "The picture is turned the wrong way"


def differs(one: np.ndarray, two: np.ndarray, least: int = 90) -> float:
    """The share of the page that looks different. Edges of letters may fall on other pixels."""
    assert one.shape == two.shape, (one.shape, two.shape)

    def soft(image):
        small = Image.fromarray(image.astype(np.uint8)).resize((image.shape[1] // 2, image.shape[0] // 2), Image.Resampling.BOX)
        return np.asarray(small).astype(int)
    return float((np.abs(soft(one) - soft(two)).max(axis=2) > least).mean())
