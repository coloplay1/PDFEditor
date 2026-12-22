"""Sharp grayscale and black-and-white conversion for PDFs and images.

Grayscale rewrites the colors inside the PDF. Text and lines stay vector and pictures keep every pixel,
so nothing gets blurred. A page that still shows color afterwards (rare constructs such as mesh gradients)
is drawn once at print resolution instead.

Black and white draws each page at 600 DPI and decides every dot against its surroundings, so light text
on a dark bar and dark text on a tinted cell both stay readable. The original text is kept underneath the
picture, which leaves the page searchable and copyable. Letters in a coarse scan are only a few dots wide and
would clump together that way, so those pages keep smooth edges between their black and white.
"""

from __future__ import annotations

import io
import math
import re
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageFilter, ImageOps

from .pdf_engine import _PDFIUM_LOCK, IMAGE_EXTS, PDFEngineError, _open_pikepdf

MONO_MODES = ("gray", "bw")
# How close to its surroundings a dot may be and still count as ink.
BW_LEVELS = {"light": 0.65, "normal": 0.78, "dark": 0.87}
# In a scan the split lies between the local ink and the paper, this far from the paper.
SCAN_LEVELS = {"light": 0.64, "normal": 0.5, "dark": 0.36}
# Below this resolution a picture of text needs smooth edges.
COARSE_DPI = 190
SOFT_DPI = 300
GRAY_DPI = 300
BW_DPI = 600
MAX_PIXELS_LONG_SIDE = 7200

Name = pikepdf.Name


def _clean_options(mode: str, level: str) -> None:
    if mode not in MONO_MODES:
        raise PDFEngineError("請選擇轉為灰階或黑白。")
    if level not in BW_LEVELS:
        raise PDFEngineError("不支援的黑白深淺設定。")


# --- Color math -----------------------------------------------------------

def _lum(r: float, g: float, b: float) -> float:
    return max(0.0, min(1.0, 0.299 * r + 0.587 * g + 0.114 * b))


def _cmyk_lum(c: float, m: float, y: float, k: float) -> float:
    """Multiply real ink colors. Pure black stays exactly black."""
    c, m, y, k = (max(0.0, min(1.0, v)) for v in (c, m, y, k))
    r = (1 - c) * (1 - 0.07 * m)
    g = (1 - 0.32 * c) * (1 - m) * (1 - 0.05 * y)
    b = (1 - 0.06 * c) * (1 - 0.45 * m) * (1 - y)
    return _lum(r * (1 - k), g * (1 - k), b * (1 - k))


def _num(value: Any) -> float:
    return float(value)


def _parse_calculator(source: bytes) -> list[Any]:
    """Read a PDF calculator function, such as {dup 0.5 mul exch}, into nested lists."""
    tokens = re.findall(rb"[{}]|[^\s{}]+", re.sub(rb"%[^\r\n]*", b"", source))
    stack: list[list[Any]] = [[]]
    for token in tokens:
        if token == b"{":
            stack.append([])
        elif token == b"}":
            block = stack.pop()
            stack[-1].append(block)
        else:
            try:
                stack[-1].append(float(token))
            except ValueError:
                stack[-1].append(token.decode("latin-1"))
    return stack[0][0]


_CALCULATE: dict[str, tuple[int, Callable[..., Any]]] = {
    "add": (2, lambda a, b: a + b), "sub": (2, lambda a, b: a - b), "mul": (2, lambda a, b: a * b),
    "div": (2, lambda a, b: a / b if b else 0.0), "idiv": (2, lambda a, b: float(int(a / b)) if b else 0.0),
    "mod": (2, lambda a, b: math.fmod(a, b) if b else 0.0), "neg": (1, lambda a: -a), "abs": (1, abs),
    "ceiling": (1, lambda a: float(math.ceil(a))), "floor": (1, lambda a: float(math.floor(a))),
    "round": (1, lambda a: float(math.floor(a + 0.5))), "truncate": (1, lambda a: float(int(a))),
    "cvi": (1, lambda a: float(int(a))), "cvr": (1, float), "sqrt": (1, lambda a: math.sqrt(max(0.0, a))),
    "sin": (1, lambda a: math.sin(math.radians(a))), "cos": (1, lambda a: math.cos(math.radians(a))),
    "atan": (2, lambda a, b: math.degrees(math.atan2(a, b)) % 360), "exp": (2, lambda a, b: a ** b),
    "ln": (1, lambda a: math.log(a)), "log": (1, lambda a: math.log10(a)),
    "eq": (2, lambda a, b: a == b), "ne": (2, lambda a, b: a != b), "gt": (2, lambda a, b: a > b),
    "ge": (2, lambda a, b: a >= b), "lt": (2, lambda a, b: a < b), "le": (2, lambda a, b: a <= b),
    "and": (2, lambda a, b: (a and b) if isinstance(a, bool) else float(int(a) & int(b))),
    "or": (2, lambda a, b: (a or b) if isinstance(a, bool) else float(int(a) | int(b))),
    "not": (1, lambda a: (not a) if isinstance(a, bool) else float(~int(a))),
}


def _run_calculator(program: list[Any], stack: list[Any]) -> None:
    for i, step in enumerate(program):
        if isinstance(step, (float, list)):
            stack.append(step)
        elif step in ("true", "false"):
            stack.append(step == "true")
        elif step in _CALCULATE:
            count, action = _CALCULATE[step]
            values = stack[-count:]
            del stack[-count:]
            stack.append(action(*values))
        elif step == "pop":
            stack.pop()
        elif step == "dup":
            stack.append(stack[-1])
        elif step == "exch":
            stack[-1], stack[-2] = stack[-2], stack[-1]
        elif step == "copy":
            count = int(stack.pop())
            if count:
                stack.extend(stack[-count:])
        elif step == "index":
            stack.append(stack[-1 - int(stack.pop())])
        elif step == "roll":
            shift, count = int(stack.pop()), int(stack.pop())
            if count:
                part = stack[-count:]
                shift %= count
                stack[-count:] = part[-shift:] + part[:-shift] if shift else part
        elif step == "if":
            block, test = stack.pop(), stack.pop()
            if test:
                _run_calculator(block, stack)
        elif step == "ifelse":
            other, block, test = stack.pop(), stack.pop(), stack.pop()
            _run_calculator(block if test else other, stack)
        else:
            raise ValueError(f"unsupported calculator step {step}")


class _Function:
    """The PDF functions used by spot colors and gradients."""

    def __init__(self, obj: Any):
        if isinstance(obj, pikepdf.Array):
            self.parts = [_Function(item) for item in obj]
            self.kind = -1
            return
        self.kind = int(obj["/FunctionType"])
        self.domain = [_num(v) for v in obj["/Domain"]]
        if self.kind == 2:
            self.c0 = [_num(v) for v in obj.get("/C0", [0])]
            self.c1 = [_num(v) for v in obj.get("/C1", [1])]
            self.n = _num(obj["/N"])
        elif self.kind == 3:
            self.parts = [_Function(item) for item in obj["/Functions"]]
            self.bounds = [_num(v) for v in obj["/Bounds"]]
            self.encode = [_num(v) for v in obj["/Encode"]]
        elif self.kind == 0:
            size = [int(v) for v in obj["/Size"]]
            bits = int(obj["/BitsPerSample"])
            if len(size) != 1 or bits not in (8, 16):
                raise ValueError("unsupported sampled function")
            self.range = [_num(v) for v in obj["/Range"]]
            outputs = len(self.range) // 2
            raw = np.frombuffer(obj.read_bytes(), dtype=np.uint8 if bits == 8 else ">u2")
            table = raw[: size[0] * outputs].reshape(size[0], outputs).astype(float) / (2 ** bits - 1)
            decode = [_num(v) for v in obj.get("/Decode", self.range)]
            self.table = np.stack(
                [decode[2 * i] + table[:, i] * (decode[2 * i + 1] - decode[2 * i]) for i in range(outputs)], axis=1)
            self.encode = [_num(v) for v in obj.get("/Encode", [0, size[0] - 1])]
        elif self.kind == 4:
            self.range = [_num(v) for v in obj["/Range"]]
            self.program = _parse_calculator(obj.read_bytes())
        else:
            raise ValueError("unsupported function type")

    def __call__(self, *inputs: float) -> list[float]:
        x = inputs[0]
        if self.kind == -1:
            return [part(*inputs)[0] for part in self.parts]
        if self.kind == 4:
            stack: list[Any] = [max(self.domain[2 * i], min(self.domain[2 * i + 1], v)) for i, v in enumerate(inputs)]
            _run_calculator(self.program, stack)
            count = len(self.range) // 2
            return [max(self.range[2 * i], min(self.range[2 * i + 1], v)) for i, v in enumerate(stack[-count:])]
        if len(inputs) != 1:
            raise ValueError("unsupported number of inputs")
        low, high = self.domain[0], self.domain[1]
        x = max(low, min(high, x))
        if self.kind == 2:
            p = x ** self.n if x > 0 or self.n > 0 else 1.0
            return [a + p * (b - a) for a, b in zip(self.c0, self.c1)]
        if self.kind == 3:
            index = sum(1 for bound in self.bounds if x >= bound)
            index = min(index, len(self.parts) - 1)
            start = self.bounds[index - 1] if index else low
            end = self.bounds[index] if index < len(self.bounds) else high
            e0, e1 = self.encode[2 * index], self.encode[2 * index + 1]
            return self.parts[index](e0 if end == start else e0 + (x - start) / (end - start) * (e1 - e0))
        e0, e1 = self.encode[0], self.encode[1]
        pos = e0 + (x - low) / ((high - low) or 1) * (e1 - e0)
        pos = max(0.0, min(len(self.table) - 1, pos))
        i = int(pos)
        nxt = min(i + 1, len(self.table) - 1)
        return list(self.table[i] + (self.table[nxt] - self.table[i]) * (pos - i))


class _Space:
    """Turns the operands of one color space into a gray value."""

    def __init__(self, n: int, to_gray: Callable[[list[float]], float], initial: list[float], neutral: bool = False):
        self.n, self.to_gray, self.initial, self.neutral = n, to_gray, initial, neutral


_GRAY = _Space(1, lambda v: max(0.0, min(1.0, v[0])), [0.0], neutral=True)
_RGB = _Space(3, lambda v: _lum(*v), [0.0, 0.0, 0.0])
_CMYK = _Space(4, lambda v: _cmyk_lum(*v), [0.0, 0.0, 0.0, 1.0])
_BY_COUNT = {1: _GRAY, 3: _RGB, 4: _CMYK}


def _resolve_space(cs: Any, resources: Any, depth: int = 0) -> Optional[_Space]:
    """None means a pattern or a color space that cannot be converted here."""
    if cs is None or depth > 4:
        return None
    if isinstance(cs, Name):
        name = str(cs)
        known = {"/DeviceGray": _GRAY, "/G": _GRAY, "/CalGray": _GRAY, "/DeviceRGB": _RGB, "/RGB": _RGB,
                 "/CalRGB": _RGB, "/DeviceCMYK": _CMYK, "/CMYK": _CMYK}
        if name in known:
            return known[name]
        spaces = resources.get("/ColorSpace") if resources is not None else None
        if spaces is not None and name in spaces:
            return _resolve_space(spaces[name], None, depth + 1)
        return None
    if not isinstance(cs, pikepdf.Array) or not len(cs):
        return None
    family = str(cs[0])
    if family in ("/CalGray", "/DeviceGray", "/G"):
        return _GRAY
    if family in ("/CalRGB", "/DeviceRGB", "/RGB"):
        return _RGB
    if family in ("/DeviceCMYK", "/CMYK"):
        return _CMYK
    if family == "/ICCBased":
        return _BY_COUNT.get(int(cs[1].get("/N", 0)))
    if family == "/Lab":
        def lab(v: list[float]) -> float:
            t = (max(0.0, min(100.0, v[0])) + 16) / 116
            y = t ** 3 if t > 6 / 29 else 3 * (6 / 29) ** 2 * (t - 4 / 29)
            return max(0.0, min(1.0, 12.92 * y if y <= 0.0031308 else 1.055 * y ** (1 / 2.4) - 0.055))
        return _Space(3, lab, [0.0, 0.0, 0.0])
    if family == "/Separation":
        base = _resolve_space(cs[2], resources, depth + 1)
        if base is None:
            return None
        tint = _Function(cs[3])
        return _Space(1, lambda v: base.to_gray(tint(v[0])), [1.0])
    if family == "/DeviceN":
        base = _resolve_space(cs[2], resources, depth + 1)
        if base is None:
            return None
        mix, count = _Function(cs[3]), len(cs[1])
        return _Space(count, lambda v: base.to_gray(mix(*v)), [1.0] * count)
    if family in ("/Indexed", "/I"):
        base = _resolve_space(cs[1], resources, depth + 1)
        if base is None:
            return None
        lookup = cs[3].read_bytes() if isinstance(cs[3], pikepdf.Stream) else bytes(cs[3])

        def indexed(v: list[float]) -> float:
            i = max(0, int(v[0])) * base.n
            return base.to_gray([b / 255 for b in lookup[i:i + base.n]])
        return _Space(1, indexed, [0.0])
    return None


# --- Pictures -------------------------------------------------------------

def _image_to_gray(image: Image.Image) -> Image.Image:
    if image.mode in ("1", "L"):
        return image.convert("L")
    if image.mode == "CMYK":
        out = np.empty((image.height, image.width), dtype=np.uint8)
        for top in range(0, image.height, 512):
            block = np.asarray(image.crop((0, top, image.width, min(image.height, top + 512))), dtype=np.float32) / 255
            c, m, y, k = (block[..., i] for i in range(4))
            r = (1 - c) * (1 - 0.07 * m)
            g = (1 - 0.32 * c) * (1 - m) * (1 - 0.05 * y)
            b = (1 - 0.06 * c) * (1 - 0.45 * m) * (1 - y)
            lum = (0.299 * r + 0.587 * g + 0.114 * b) * (1 - k)
            out[top:top + block.shape[0]] = np.clip(lum * 255 + 0.5, 0, 255).astype(np.uint8)
        return Image.fromarray(out)
    if image.mode.startswith(("I", "F")):
        data = np.asarray(image, dtype=np.float32)
        top = 65535.0 if data.max(initial=0) > 255 else 255.0
        return Image.fromarray(np.clip(data / top * 255, 0, 255).astype(np.uint8))
    return image.convert("RGB").convert("L")


def _step(size: tuple[int, int]) -> int:
    """Reduction that leaves about 440 dots along the long side, 0.7 mm each on A4."""
    return max(1, round(max(size) / 440))


def _surroundings(gray: Image.Image, step: int) -> np.ndarray:
    """The local paper tone, at reduced size: the brightest area around each spot, smoothed."""
    small = gray.reduce(step) if step > 1 else gray
    return np.asarray(small.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.GaussianBlur(6)), dtype=np.uint8)


def _even_areas(data: np.ndarray) -> np.ndarray:
    """Spots whose neighbors have exactly the same tone, which paper, photos and gradients never show."""
    even = np.zeros(data.shape, dtype=bool)
    middle = data[1:-1, 1:-1]
    even[1:-1, 1:-1] = ((middle == data[:-2, 1:-1]) & (middle == data[2:, 1:-1])
                        & (middle == data[1:-1, :-2]) & (middle == data[1:-1, 2:]))
    return even


def _overview(gray: Image.Image) -> np.ndarray:
    return np.asarray(gray.reduce(max(1, round(max(gray.size) / 1800))))


def _is_clean(gray: Image.Image) -> bool:
    """Drawn by a program, not scanned or photographed."""
    return float(_even_areas(_overview(gray)).mean()) > 0.45


def _is_scan(gray: Image.Image, step: int) -> bool:
    """Mostly one evenly lit paper tone with some ink on it, unlike a photo."""
    paper = _surroundings(gray, step).astype(np.float32)
    small = np.asarray(gray.resize(paper.shape[::-1], Image.Resampling.BOX), dtype=np.float32)
    dark, bright = np.percentile(paper, (5, 95))
    return bool(bright > 90 and dark > 0.45 * bright and (small > 0.8 * paper).mean() > 0.6)


def _flatten(gray: Image.Image, step: int) -> Image.Image:
    """Divide by the paper tone. Shadows and gray scan backgrounds turn white, ink stays dark."""
    paper = _surroundings(gray, step)
    # A dark bar in a scan is not paper, however large it is.
    paper = np.maximum(paper, int(max(60, 0.6 * float(np.percentile(paper, 90)))))
    full = Image.fromarray(paper).resize(gray.size, Image.Resampling.BILINEAR)
    out = np.empty((gray.height, gray.width), dtype=np.uint8)
    for top in range(0, gray.height, 1024):
        box = (0, top, gray.width, min(gray.height, top + 1024))
        ink = np.asarray(gray.crop(box), dtype=np.uint16)
        base = np.asarray(full.crop(box), dtype=np.uint16)
        out[top:box[3]] = np.minimum(ink * 255 // np.maximum(base, 1), 255).astype(np.uint8)
    return Image.fromarray(out)


def _enhance(gray: Image.Image) -> Image.Image:
    if _is_clean(gray):
        flat = gray
    elif _is_scan(gray, _step(gray.size)):
        flat = _flatten(gray, _step(gray.size))
    else:
        return gray
    low, high = 0.12, 0.88
    return flat.point([int(max(0, min(255, (i / 255 - low) / (high - low) * 255))) for i in range(256)])


def _near(mask: np.ndarray, reach: int) -> np.ndarray:
    """Every spot with part of the mask within reach, as a square."""
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (reach + 1, reach)
        total = np.cumsum(np.pad(mask, pad), axis=axis, dtype=np.int32)
        size = mask.shape[axis]
        mask = (np.take(total, np.arange(size) + 2 * reach + 1, axis=axis) - np.take(total, np.arange(size), axis=axis)) > 0
    return mask


def _cut_map(gray: Image.Image, cut: int) -> Optional[tuple[np.ndarray, np.ndarray]]:
    """Where to split ink from background on a page with tinted areas, and how far a soft edge may reach.

    White letters on a blue bar need the bar black; black letters on a gray cell need the cell white. Every
    flat tint is therefore judged by the letters inside it, so no text can melt into its background.
    """
    import cv2  # Part of the OCR engine that ships with the program; loaded only when needed.

    data = _overview(gray)
    even = _even_areas(data)
    counts = np.bincount(data[even], minlength=256)
    tones: list[int] = []
    for tone in np.argsort(counts)[::-1]:
        tone = int(tone)
        if counts[tone] < data.size * 0.0005 or len(tones) == 16:
            break
        if 30 <= tone <= 247 and all(abs(tone - other) > 6 for other in tones):
            tones.append(tone)
    if not tones:
        return None
    result = np.full(data.shape, cut, dtype=np.uint8)
    reach = np.full(data.shape, 28, dtype=np.uint8)
    for tone in tones:
        flat = np.abs(data.astype(np.int16) - tone) <= 3
        # Fill the gaps that letters leave in the tint, without growing the tint itself.
        grown = _near(flat & even, 8)
        area = (~_near(~grown, 5)).astype(np.uint8)
        # Dense characters leave holes that are too wide to close. They belong to the tint around them.
        edges, tree = cv2.findContours(area, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        for i, edge in enumerate(edges):
            if tree[0][i][3] >= 0 and cv2.contourArea(edge) < 40000:
                cv2.drawContours(area, edges, i, 1, cv2.FILLED)
        inside = ~_near(area == 0, 5) & ~flat  # Well inside, so the outline does not count as a letter.
        total, labels = cv2.connectedComponents(area, connectivity=4)
        light = np.bincount(labels[inside & (data > tone + 25)], minlength=total)
        dark = np.bincount(labels[inside & (data < tone - 25)], minlength=total)
        # Keep the split clearly on one side of the tint itself. Areas without letters keep the general split.
        split = np.where(light > dark, min(254, (tone + 255) // 2 + 1), max(1, int(tone * 0.7)))
        split[np.maximum(light, dark) < 12] = 0
        split[0] = 0
        chosen = split[labels]
        result = np.where(chosen > 0, chosen, result).astype(np.uint8)
        # A soft edge must not reach the tint itself, or the area would turn gray.
        reach = np.where(chosen > 0, np.minimum(28, np.maximum(1, np.abs(chosen - tone) - 4)), reach).astype(np.uint8)
    return result, reach


def _ink_cut(flat: Image.Image, step: int, level: str, soft: bool) -> np.ndarray:
    """Halfway between the ink and the paper around each spot, which keeps thin strokes thin."""
    import cv2

    small = np.asarray(flat.reduce(max(1, round(step / 4))))
    ink = cv2.blur(cv2.erode(small, np.ones((25, 25), np.uint8)), (25, 25)).astype(np.float32)
    # Soft edges may start closer to the paper, but the grain of the paper itself has to stay white.
    cut = 255 - (255 - ink) * SCAN_LEVELS[level] * (0.8 if soft else 1)
    return np.where(255 - ink < 55, 130, np.clip(cut, 100, 185 if soft else 220)).astype(np.uint8)


def _to_black_white(
    gray: Image.Image, level: str, dots: bool, *, soft: bool = False, step: Optional[int] = None
) -> Image.Image:
    limit = BW_LEVELS[level]
    if dots:
        # Text keeps solid edges because its tones are already at the ends; only real midtones turn into dots.
        low, high = limit - 0.5, 0.93
        table = [int(max(0, min(255, (i / 255 - low) / (high - low) * 255))) for i in range(256)]
        return gray.point(table).convert("1")
    step = step or _step(gray.size)
    general = int(limit * 255)
    cuts: Optional[np.ndarray] = None
    reach: Any = 28
    if _is_clean(gray):
        found = _cut_map(gray, general)
        if found is not None:
            cuts, reach = found
    elif _is_scan(gray, step):
        gray = _flatten(gray, step)
        cuts, reach = _ink_cut(gray, step, level, soft), 45
    if cuts is None and not soft:
        return gray.point([0 if i < general else 255 for i in range(256)], "1")
    if cuts is None:
        return gray.point([round(max(0, min(255, (i - general + 28) / 56 * 255)) / 17) * 17 for i in range(256)])

    def full(values: np.ndarray) -> np.ndarray:
        return np.asarray(Image.fromarray(values).resize(gray.size, Image.Resampling.NEAREST))

    if not soft:
        return Image.fromarray(np.asarray(gray) >= full(cuts))
    out = np.empty((gray.height, gray.width), dtype=np.uint8)
    middle, width = full(cuts), full(reach) if isinstance(reach, np.ndarray) else None
    ink = np.asarray(gray)
    for top in range(0, gray.height, 1024):
        rows = slice(top, top + 1024)
        half = width[rows].astype(np.float32) if width is not None else float(reach)
        value = (ink[rows].astype(np.float32) - middle[rows] + half) / (2 * half) * 255
        # Sixteen tones are enough for smooth edges and compress far better.
        out[rows] = np.round(np.clip(value, 0, 255) / 17).astype(np.uint8) * 17
    return Image.fromarray(out)


def _sharpen(gray: Image.Image, spread: float) -> Image.Image:
    """Undo the blur of enlarging a coarse picture. spread is how many dots one original dot covers."""
    return gray.filter(ImageFilter.UnsharpMask(radius=max(0.8, spread * 0.7), percent=90, threshold=0))


_Box = tuple[float, float, float, float]


def _page_to_black_white(renderer: "_Renderer", index: int, page: pikepdf.Page, level: str, dots: bool
                         ) -> list[tuple[Image.Image, _Box]]:
    """The finished page, followed by patches with smooth edges for its coarse pictures."""
    x0, y0, x1, y1 = whole = _visible_box(page)
    coarse = [] if dots else renderer.coarse_pictures(index)
    layers: list[tuple[Image.Image, _Box]] = []
    covered = any(min(right, x1) - max(left, x0) > 0.97 * (x1 - x0) and min(top, y1) - max(bottom, y0) > 0.97 * (y1 - y0)
                  for (left, bottom, right, top), _dpi in coarse)
    if not covered:
        layers.append((_to_black_white(renderer.draw(index, dpi=BW_DPI, gray=True), level, dots), whole))
    if not coarse:
        return layers
    gray = renderer.draw(index, dpi=SOFT_DPI, gray=True)
    scale = gray.width / (x1 - x0)
    step = _step(gray.size)
    if covered:
        coarse = [(whole, min(dpi for _box, dpi in coarse))]
    for (left, bottom, right, top), source_dpi in coarse:
        box = (max(0, round((left - x0) * scale)), max(0, round((y1 - top) * scale)),
               min(gray.width, round((right - x0) * scale)), min(gray.height, round((y1 - bottom) * scale)))
        if box[2] - box[0] < 40 or box[3] - box[1] < 40:
            continue
        part = _sharpen(gray.crop(box), scale * 72 / source_dpi)
        place = (x0 + box[0] / scale, y1 - box[3] / scale, x0 + box[2] / scale, y1 - box[1] / scale)
        layers.append((_to_black_white(part, level, False, soft=True, step=step), place))
    return layers


def _png_stream(pdf: pikepdf.Pdf, image: Image.Image) -> pikepdf.Stream:
    """Lossless image data with PNG prediction, which is much smaller than plain Flate."""
    buf = io.BytesIO()
    image.save(buf, format="PNG", compress_level=6)
    data, parts, pos = buf.getvalue(), [], 8
    while pos < len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        if data[pos + 4:pos + 8] == b"IDAT":
            parts.append(data[pos + 8:pos + 8 + length])
        pos += 12 + length
    bits = 1 if image.mode == "1" else 8
    stream = pdf.make_stream(b"")
    stream.write(b"".join(parts), filter=Name.FlateDecode, decode_parms=pikepdf.Dictionary(
        Predictor=15, Colors=1, BitsPerComponent=bits, Columns=image.width))
    return stream


def _fax_stream(pdf: pikepdf.Pdf, image: Image.Image) -> Optional[pikepdf.Stream]:
    """Fax compression, the smallest and fastest choice for black-and-white text."""
    buf = io.BytesIO()
    image.save(buf, format="TIFF", compression="group4", tiffinfo={278: image.height})
    with Image.open(io.BytesIO(buf.getvalue())) as tif:
        offsets, counts, photometric = tif.tag_v2[273], tif.tag_v2[279], tif.tag_v2[262]
        if len(offsets) != 1 or tif.tag_v2.get(266, 1) != 1:
            return None
    stream = pdf.make_stream(b"")
    stream.write(buf.getvalue()[offsets[0]:offsets[0] + counts[0]], filter=Name.CCITTFaxDecode,
                 decode_parms=pikepdf.Dictionary(K=-1, Columns=image.width, Rows=image.height, BlackIs1=photometric == 1))
    return stream


def _image_stream(pdf: pikepdf.Pdf, image: Image.Image, *, jpeg: bool = False) -> pikepdf.Stream:
    stream = _fax_stream(pdf, image) if image.mode == "1" else None
    # Dotted photos are the one kind that fax compression makes larger.
    if stream is None or len(stream.read_raw_bytes()) > image.width * image.height / 8 / 6:
        lossless = _png_stream(pdf, image)
        if stream is None or len(lossless.read_raw_bytes()) < len(stream.read_raw_bytes()):
            stream = lossless
    if jpeg and image.mode != "1":
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=93, optimize=True)
        if buf.tell() < len(stream.read_raw_bytes()):
            stream.write(buf.getvalue(), filter=Name.DCTDecode)
    stream["/Type"], stream["/Subtype"] = Name.XObject, Name.Image
    stream["/Width"], stream["/Height"] = image.width, image.height
    stream["/ColorSpace"] = Name.DeviceGray
    stream["/BitsPerComponent"] = 1 if image.mode == "1" else 8
    return stream


# --- Rewriting colors in place --------------------------------------------

class _GrayRewriter:
    def __init__(self, pdf: pikepdf.Pdf, enhance: bool):
        self.pdf, self.enhance = pdf, enhance
        self.seen: set[tuple[int, int]] = set()

    def _first_visit(self, obj: Any) -> bool:
        try:
            key = obj.objgen
        except Exception:
            return True
        if key == (0, 0):
            return True
        if key in self.seen:
            return False
        self.seen.add(key)
        return True

    def tone(self, value: float) -> float:
        if self.enhance:
            value = (value - 0.12) / 0.76
        return round(max(0.0, min(1.0, value)), 4)

    def page(self, page: pikepdf.Page) -> None:
        resources = page.resources
        data = self._rewrite(page, resources)
        if data is not None:
            page.obj["/Contents"] = self.pdf.make_stream(data)
        self.resources(resources)
        for annot in page.obj.get("/Annots", []):
            try:
                self._appearance(annot.get("/AP"))
                self.field(annot)
            except Exception:
                continue

    def field(self, obj: Any, depth: int = 0) -> None:
        """Form fields are drawn again from their own color settings when someone types into them."""
        if obj is None or depth > 8 or (depth and not self._first_visit(obj)):
            return
        if "/DA" in obj:
            data = self._rewrite(self.pdf.make_stream(bytes(obj["/DA"])), None)
            if data is not None:
                obj["/DA"] = pikepdf.String(data.decode("latin-1").replace("\n", " "))
        look = obj.get("/MK")
        for key in ("/BC", "/BG"):
            if look is not None and key in look and len(look[key]) in (1, 3, 4):
                values = [_num(v) for v in look[key]]
                look[key] = [self.tone(_BY_COUNT[len(values)].to_gray(values))]
        self.field(obj.get("/Parent"), depth + 1)

    def _appearance(self, node: Any, depth: int = 0) -> None:
        if node is None or depth > 3:
            return
        if isinstance(node, pikepdf.Stream):
            self.form(node, None)
        elif isinstance(node, pikepdf.Dictionary):
            for key in list(node.keys()):
                self._appearance(node[key], depth + 1)

    def form(self, stream: Any, inherited: Any) -> None:
        if not self._first_visit(stream):
            return
        resources = stream.get("/Resources", inherited)
        data = self._rewrite(stream, resources)
        if data is not None:
            stream.write(data)
        if resources is not None:
            self.resources(resources)

    def resources(self, resources: Any) -> None:
        if resources is None or not self._first_visit(resources):
            return

        def each(kind: str):
            group = resources.get(kind)
            if group is None:
                return
            for key in list(group.keys()):
                try:
                    yield group, key, group[key]
                except Exception:
                    continue

        for _group, _key, obj in each("/XObject"):
            if not isinstance(obj, pikepdf.Stream):
                continue
            if obj.get("/Subtype") == "/Form":
                self.form(obj, resources)
            elif obj.get("/Subtype") == "/Image" and self._first_visit(obj):
                self.image(obj, resources)
        for _group, _key, obj in each("/Pattern"):
            if isinstance(obj, pikepdf.Stream):
                self.form(obj, resources)
            elif "/Shading" in obj:
                self.shading(obj["/Shading"], resources)
        for _group, _key, obj in each("/Shading"):
            self.shading(obj, resources)
        for _group, _key, obj in each("/Font"):
            if obj.get("/Subtype") == "/Type3" and self._first_visit(obj):
                for glyph in list(obj.get("/CharProcs", {}).keys()):
                    self.form(obj["/CharProcs"][glyph], obj.get("/Resources", resources))
        for _group, _key, obj in each("/ExtGState"):
            mask = obj.get("/SMask")
            if isinstance(mask, pikepdf.Dictionary) and isinstance(mask.get("/G"), pikepdf.Stream):
                self.form(mask["/G"], resources)

    def image(self, obj: Any, resources: Any) -> None:
        if obj.get("/ImageMask", False) or isinstance(obj.get("/Mask"), pikepdf.Array):
            return
        try:
            space = _resolve_space(obj.get("/ColorSpace"), resources)
            if space is not None and space.neutral and not self.enhance:
                return
            picture = pikepdf.PdfImage(obj).as_pil_image()
            gray = _image_to_gray(picture)
        except Exception:
            return  # The check after conversion notices remaining color and draws the page instead.
        if self.enhance and max(gray.size) >= 600:
            gray = _enhance(gray)
        filters = obj.get("/Filter")
        names = [str(f) for f in filters] if isinstance(filters, pikepdf.Array) else [str(filters)]
        new = _image_stream(self.pdf, gray, jpeg="/DCTDecode" in names or "/JPXDecode" in names)
        parms = new.get("/DecodeParms")
        obj.write(new.read_raw_bytes(), filter=new["/Filter"], decode_parms=parms)
        for key in ("/ColorSpace", "/BitsPerComponent", "/Width", "/Height"):
            obj[key] = new[key]
        for key in ("/Decode", "/Intent", "/SMaskInData"):
            if key in obj:
                del obj[key]

    def shading(self, obj: Any, resources: Any) -> None:
        if not self._first_visit(obj):
            return
        try:
            space = _resolve_space(obj.get("/ColorSpace"), resources)
            if space is None or int(obj["/ShadingType"]) not in (2, 3):
                return
            if space.neutral and not self.enhance:
                return
            function = _Function(obj["/Function"])
            domain = [_num(v) for v in obj.get("/Domain", [0, 1])]
            samples = bytes(
                int(self.tone(space.to_gray(function(domain[0] + (domain[1] - domain[0]) * i / 255))) * 255 + 0.5)
                for i in range(256))
            table = self.pdf.make_stream(samples, {
                "/FunctionType": 0, "/Domain": domain, "/Range": [0, 1], "/Size": [256], "/BitsPerSample": 8})
            if "/Background" in obj:
                obj["/Background"] = [self.tone(space.to_gray([_num(v) for v in obj["/Background"]]))]
            obj["/Function"] = self.pdf.make_indirect(table)
            obj["/ColorSpace"] = Name.DeviceGray
        except Exception:
            return

    def _rewrite(self, owner: Any, resources: Any) -> Optional[bytes]:
        """Return the content with every color operator replaced, or None when nothing changed."""
        try:
            instructions = pikepdf.parse_content_stream(owner)
        except Exception:
            return None
        fill: Optional[_Space] = _GRAY
        stroke: Optional[_Space] = _GRAY
        stack: list[tuple[Any, Any]] = []
        out, changed = [], False
        for item in instructions:
            operands, operator = item.operands, str(item.operator)
            if operator == "q":
                stack.append((fill, stroke))
            elif operator == "Q" and stack:
                fill, stroke = stack.pop()
            elif operator in ("g", "G", "rg", "RG", "k", "K"):
                space = {"g": _GRAY, "rg": _RGB, "k": _CMYK}[operator.lower()]
                if operator.islower():
                    fill = space
                else:
                    stroke = space
                try:
                    values = [_num(v) for v in operands]
                    if len(values) == space.n and (not space.neutral or self.enhance):
                        out.append(([self.tone(space.to_gray(values))], pikepdf.Operator("g" if operator.islower() else "G")))
                        changed = True
                        continue
                except (TypeError, ValueError):
                    pass
            elif operator in ("cs", "CS") and len(operands) == 1:
                try:
                    space = _resolve_space(operands[0], resources)
                except Exception:
                    space = None
                if operator == "cs":
                    fill = space
                else:
                    stroke = space
                if space is not None:
                    out.append(([self.tone(space.to_gray(space.initial))], pikepdf.Operator("g" if operator == "cs" else "G")))
                    changed = True
                    continue
            elif operator in ("sc", "scn", "SC", "SCN") and len(operands) and not isinstance(operands[-1], Name):
                space = fill if operator.islower() else stroke
                if space is not None:
                    try:
                        values = [_num(v) for v in operands]
                        # A form may rely on the color space of the page that draws it.
                        use = space if len(values) == space.n else _BY_COUNT.get(len(values))
                        if use is not None:
                            out.append(([self.tone(use.to_gray(values))], pikepdf.Operator("g" if operator.islower() else "G")))
                            changed = True
                            continue
                    except (TypeError, ValueError):
                        pass
            out.append(item)
        return pikepdf.unparse_content_stream(out) if changed else None


# --- Drawing whole pages --------------------------------------------------

def _visible_box(page: pikepdf.Page) -> tuple[float, float, float, float]:
    media = [_num(v) for v in page.mediabox]
    crop = [_num(v) for v in page.cropbox]
    media = [min(media[0], media[2]), min(media[1], media[3]), max(media[0], media[2]), max(media[1], media[3])]
    crop = [min(crop[0], crop[2]), min(crop[1], crop[3]), max(crop[0], crop[2]), max(crop[1], crop[3])]
    box = [max(media[0], crop[0]), max(media[1], crop[1]), min(media[2], crop[2]), min(media[3], crop[3])]
    return tuple(box) if box[2] - box[0] > 1 and box[3] - box[1] > 1 else tuple(media)


_TEXT_OPERATORS = {
    "q", "Q", "cm", "BT", "ET", "Tc", "Tw", "Tz", "TL", "Tf", "Ts", "Td", "TD", "Tm", "T*", "Tj", "TJ", "'", '"',
    "BMC", "BDC", "EMC",
}


def _text_only(pdf: pikepdf.Pdf, owner: Any, resources: Any, depth: int = 0) -> tuple[bytes, pikepdf.Dictionary]:
    """Keep only the text of a page, invisible, so the drawn picture stays searchable."""
    forms = resources.get("/XObject", {}) if resources is not None else {}
    kept_forms = pikepdf.Dictionary()
    out = []
    for item in pikepdf.parse_content_stream(owner):
        operator = str(item.operator)
        if operator in _TEXT_OPERATORS:
            out.append(item)
            if operator == "BT":
                out.append(([3], pikepdf.Operator("Tr")))
        elif operator == "Do" and depth < 6 and str(item.operands[0]) in forms:
            source = forms[str(item.operands[0])]
            if source.get("/Subtype") != "/Form":
                continue
            data, inner = _text_only(pdf, source, source.get("/Resources", resources), depth + 1)
            if b"BT" not in data and "/XObject" not in inner:
                continue
            copy = pdf.make_stream(data, {
                "/Type": Name.XObject, "/Subtype": Name.Form, "/BBox": source["/BBox"], "/Resources": inner})
            if "/Matrix" in source:
                copy["/Matrix"] = source["/Matrix"]
            kept_forms[str(item.operands[0])] = pdf.make_indirect(copy)
            out.append(item)
    kept = pikepdf.Dictionary()
    for key in ("/Font", "/Properties"):
        if resources is not None and key in resources:
            kept[key] = resources[key]
    if len(kept_forms):
        kept["/XObject"] = kept_forms
    return pikepdf.unparse_content_stream(out), kept


def _replace_page(pdf: pikepdf.Pdf, page: pikepdf.Page, layers: list[tuple[Image.Image, "_Box"]]) -> None:
    """Show the pictures on top of the page's own, now invisible, text."""
    try:
        text, resources = _text_only(pdf, page, page.resources)
    except Exception:
        text, resources = b"", pikepdf.Dictionary()
    if "/XObject" not in resources:
        resources["/XObject"] = pikepdf.Dictionary()
    draw = b"\nQ\n"
    for number, (image, (x0, y0, x1, y1)) in enumerate(layers):
        name = f"/FoldMono{number or ''}"
        stream = _image_stream(pdf, image, jpeg=len(layers) == 1 and image.mode == "L")
        stream["/FoldMono"] = True  # Compression leaves these alone: they are small, and it would blur them.
        resources["/XObject"][name] = pdf.make_indirect(stream)
        draw += f"q {x1 - x0:.4f} 0 0 {y1 - y0:.4f} {x0:.4f} {y0:.4f} cm {name} Do Q\n".encode()
    # Unbalanced q operators in the original must not shift the picture.
    depth = text.split().count(b"q") - text.split().count(b"Q")
    page.obj["/Contents"] = pdf.make_stream(b"q\n" + text + b"\nQ" * max(0, depth) + draw)
    page.obj["/Resources"] = resources
    if "/Group" in page.obj:
        del page.obj["/Group"]
    # Everything else drawn on the page is part of the picture now.
    links = [annot for annot in page.obj.get("/Annots", []) if annot.get("/Subtype") == "/Link"]
    if links:
        for link in links:
            link["/Border"] = [0, 0, 0]
            if "/AP" in link:
                del link["/AP"]
        page.obj["/Annots"] = pikepdf.Array(links)
    elif "/Annots" in page.obj:
        del page.obj["/Annots"]


class _Renderer:
    """Draws upright pages, so a picture can be put back without repeating the page rotation."""

    def __init__(self, data: bytes, forms: bool = True):
        with pikepdf.open(io.BytesIO(data)) as pdf:
            if any(int(page.obj.get("/Rotate", page.rotation if hasattr(page, "rotation") else 0) or 0) % 360 for page in pdf.pages) or \
                    any("/UserUnit" in page.obj for page in pdf.pages):
                for page in pdf.pages:
                    page.obj["/Rotate"] = 0
                    if "/UserUnit" in page.obj:
                        del page.obj["/UserUnit"]
                buf = io.BytesIO()
                pdf.save(buf)
                data = buf.getvalue()
        with _PDFIUM_LOCK:
            self.doc = pdfium.PdfDocument(data)
            if forms:
                try:
                    self.doc.init_forms()
                except Exception:
                    pass

    def draw(self, index: int, *, dpi: float = 0, longest: int = 0, gray: bool = False) -> Image.Image:
        with _PDFIUM_LOCK:
            page = self.doc[index]
            try:
                side = max(page.get_size())
                scale = longest / side if longest else min(dpi / 72, MAX_PIXELS_LONG_SIDE / side)
                bitmap = page.render(scale=scale, grayscale=gray)
                try:
                    return bitmap.to_pil().convert("L" if gray else "RGB")
                finally:
                    bitmap.close()
            finally:
                page.close()

    def coarse_pictures(self, index: int) -> list[tuple[tuple[float, float, float, float], float]]:
        """Larger pictures whose resolution is too low for hard edges, with their place on the page."""
        found = []
        with _PDFIUM_LOCK:
            page = self.doc[index]
            try:
                width, height = page.get_size()
                for picture in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=1):
                    left, bottom, right, top = picture.get_bounds()
                    if (right - left) * (top - bottom) < 0.02 * width * height:
                        continue
                    columns, rows = picture.get_px_size()
                    # A turned picture swaps its sides, so compare long with long.
                    dpi = max(columns, rows) / max(right - left, top - bottom) * 72
                    if dpi < COARSE_DPI and picture.get_metadata().bits_per_pixel != 1:
                        found.append(((left, bottom, right, top), dpi))
            finally:
                page.close()
        return found

    def close(self) -> None:
        with _PDFIUM_LOCK:
            self.doc.close()


def _still_colored(image: Image.Image) -> bool:
    # Averaging removes the colored edges that screen smoothing puts around small letters.
    data = np.asarray(image.reduce(4), dtype=np.int16)
    spread = data.max(axis=2) - data.min(axis=2)
    return int((spread > 16).sum()) > max(4, spread.size // 10000)


def _looks_different(before: Image.Image, after: Image.Image) -> bool:
    if before.size != after.size:
        return True
    blur = ImageFilter.GaussianBlur(2)
    a = np.asarray(before.convert("L").filter(blur), dtype=np.int16)
    b = np.asarray(after.convert("L").filter(blur), dtype=np.int16)
    return int((np.abs(a - b) > 70).sum()) > a.size // 400


def convert_pdf_to_mono(
    input_path: str | Path,
    output_path: str | Path,
    *,
    mode: str = "gray",
    level: str = "normal",
    dots: bool = False,
    enhance: bool = False,
    password: Optional[str] = None,
    progress: Optional[Callable[[float, int], None]] = None,
) -> dict[str, Any]:
    """Convert every page and report how many had to be drawn as pictures.

    `progress` receives the finished share (0 to 1) and the number of pages."""
    _clean_options(mode, level)
    with _open_pikepdf(input_path, password) as pdf:
        plain = io.BytesIO()
        pdf.save(plain)
        original = _Renderer(plain.getvalue())
        drawn = soft = 0
        pages = len(pdf.pages)

        def report(done: float) -> None:
            if progress:
                progress(done / pages, pages)

        report(0)
        try:
            if mode == "gray":
                rewriter = _GrayRewriter(pdf, enhance)
                for index, page in enumerate(pdf.pages):
                    rewriter.page(page)
                    report((index + 1) / 2)  # The second half checks what every page looks like.
                rewriter.field(pdf.Root.get("/AcroForm"))
                buf = io.BytesIO()
                pdf.save(buf)
                # Interactive fields get colored screen smoothing, which would look like leftover color.
                result = _Renderer(buf.getvalue(), forms=False)
                before = _Renderer(plain.getvalue(), forms=False)
                try:
                    for index, page in enumerate(pdf.pages):
                        after = result.draw(index, longest=1400)
                        redo = _still_colored(after) or (
                            not enhance and _looks_different(before.draw(index, longest=1400), after))
                        if redo:
                            picture = original.draw(index, dpi=GRAY_DPI, gray=True)
                            _replace_page(pdf, page, [(_enhance(picture) if enhance else picture, _visible_box(page))])
                            drawn += 1
                        report((pages + index + 1) / 2)
                finally:
                    result.close()
                    before.close()
            else:
                for index, page in enumerate(pdf.pages):
                    layers = _page_to_black_white(original, index, page, level, dots)
                    _replace_page(pdf, page, layers)
                    drawn += 1
                    soft += any(image.mode == "L" for image, _box in layers)
                    report(index + 1)
                if "/AcroForm" in pdf.Root:
                    del pdf.Root["/AcroForm"]
        finally:
            original.close()
        pdf.remove_unreferenced_resources()
        pdf.save(str(output_path), compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return {"mode": mode, "pages": pages, "drawn_pages": drawn, "soft_pages": soft, "size_bytes": Path(output_path).stat().st_size}


def convert_image_to_mono(
    input_path: str | Path,
    output_base: str | Path,
    *,
    mode: str = "gray",
    level: str = "normal",
    dots: bool = False,
    enhance: bool = False,
) -> Path:
    """Convert one picture at its full size. The returned path carries the fitting extension."""
    _clean_options(mode, level)
    source = Path(input_path)
    if source.suffix.lower() not in IMAGE_EXTS:
        raise PDFEngineError(f"不支援的圖片格式：{source.name}")
    frames: list[Image.Image] = []
    try:
        with Image.open(source) as image:
            multi = image.format == "TIFF" and getattr(image, "n_frames", 1) > 1
            dpi = image.info.get("dpi")
            jpeg = image.format in ("JPEG", "MPO")
            for index in range(image.n_frames if multi else 1):
                image.seek(index)
                frame = ImageOps.exif_transpose(image.copy())
                if frame.mode in ("RGBA", "LA", "PA") or "transparency" in frame.info:
                    rgba = frame.convert("RGBA")
                    paper = Image.new("RGB", rgba.size, (255, 255, 255))
                    paper.paste(rgba, mask=rgba.getchannel("A"))
                    frame = paper
                gray = _image_to_gray(frame)
                if mode == "bw":
                    # A4 at 190 DPI is 2200 dots high. Smaller pictures are enlarged and keep smooth edges.
                    coarse = max(gray.size) < 2200 and not dots
                    if coarse:
                        gray = gray.resize((gray.width * 2, gray.height * 2), Image.Resampling.LANCZOS)
                        gray = _sharpen(gray, 2)
                        if index == 0 and dpi:
                            dpi = (float(dpi[0]) * 2, float(dpi[1]) * 2)
                    frames.append(_to_black_white(gray, level, dots, soft=coarse))
                else:
                    frames.append(_enhance(gray) if enhance else gray)
    except PDFEngineError:
        raise
    except Exception as exc:
        raise PDFEngineError(f"無法讀取圖片「{source.name}」：格式不支援或檔案已損壞。") from exc
    options: dict[str, Any] = {}
    if dpi and all(math.isfinite(float(v)) and float(v) > 1 for v in dpi):
        options["dpi"] = (float(dpi[0]), float(dpi[1]))
    base = Path(output_base)
    if multi:
        target = base.with_name(base.name + ".tif")
        frames[0].save(target, save_all=True, append_images=frames[1:],
                       compression="group4" if all(f.mode == "1" for f in frames) else "tiff_deflate", **options)
    elif jpeg and mode == "gray":
        target = base.with_name(base.name + ".jpg")
        frames[0].save(target, quality=95, **options)
    else:
        target = base.with_name(base.name + ".png")
        frames[0].save(target, optimize=True, **options)
    return target


def preview_page_as_mono(source: Any, index: int, options: dict[str, Any]) -> io.BytesIO:
    """Convert one page for real, so a preview shows exactly what the finished file will look like."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="foldpdf_mono_") as folder:
        single, done = Path(folder) / "page.pdf", Path(folder) / "done.pdf"
        with pikepdf.open(source) as pdf, pikepdf.new() as one:
            if not 0 <= index < len(pdf.pages):
                raise PDFEngineError("預覽頁碼超出範圍。")
            one.pages.append(pdf.pages[index])
            one.save(single)
        convert_pdf_to_mono(single, done, **options)
        return io.BytesIO(done.read_bytes())
