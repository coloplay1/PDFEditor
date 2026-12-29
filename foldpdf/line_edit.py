"""Change some words of a line in a PDF and leave every other letter as it is.

The letters are taken out of (and put into) the content of the page itself, so the rest of the line keeps
the font, weight and color it has. New letters use the font of the letters they replace when that font,
which is usually cut down to the letters of the document, has them. Otherwise the caller lends the
closest font there is.

Everything that cannot be done with certainty raises Unsupported. The caller then covers the line and
writes it again, as it does for scanned pages.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import pikepdf
from pikepdf import Array, Dictionary, Name, Operator, String
from reportlab.pdfbase import pdfmetrics

from .fonts import document_font_name

MAX_DEPTH = 6


class Unsupported(Exception):
    """This line has to be covered and written again."""


# --- Fonts ----------------------------------------------------------------

def _hex(text: str) -> str:
    return bytes.fromhex(text if len(text) % 2 == 0 else text + "0").decode("utf-16-be", "ignore")


def _unicode_map(data: bytes) -> dict[bytes, str]:
    """The letters of a ToUnicode table, by their code in the page."""
    text = data.decode("latin-1")
    found: dict[bytes, str] = {}
    for body in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for code, value in re.findall(r"<\s*([0-9A-Fa-f]+)\s*>\s*<\s*([0-9A-Fa-f]*)\s*>", body):
            if len(code) % 2 == 0:
                found[bytes.fromhex(code)] = _hex(value)
    for body in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        for low, high, value in re.findall(
                r"<\s*([0-9A-Fa-f]+)\s*>\s*<\s*([0-9A-Fa-f]+)\s*>\s*(<\s*[0-9A-Fa-f]*\s*>|\[.*?\])", body, re.S):
            a, b, size = int(low, 16), int(high, 16), len(low) // 2
            if len(low) % 2 or not 0 <= b - a < 70000:
                continue
            if value.startswith("["):
                values = [_hex(v) for v in re.findall(r"<\s*([0-9A-Fa-f]*)\s*>", value)]
            else:
                start = _hex(value.strip("<> \r\n\t"))
                if not start:
                    continue
                values = [start[:-1] + chr(ord(start[-1]) + i) for i in range(b - a + 1)
                          if ord(start[-1]) + i < 0x110000]
            for i, letters in enumerate(values[:b - a + 1]):
                found[(a + i).to_bytes(size, "big")] = letters
    return found


def _font_name(name: Any) -> str:
    """Names from older programs are not UTF-8, so they cannot be read as text directly."""
    if name is None:
        return ""
    raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), name.unparse()) if isinstance(
        name, pikepdf.Name) else bytes(name)
    return document_font_name(raw.lstrip(b"/"))


class _Font:
    """Just enough of a font to tell where each letter of a text stands."""

    def __init__(self, obj: Any):
        self.obj = obj
        kind = str(obj.get("/Subtype", ""))
        self.wide = kind == "/Type0"
        self.missing = 0.0
        self.widths: dict[int, float] = {}
        inner = obj
        if self.wide:
            if str(obj.get("/Encoding", "")) != "/Identity-H":
                raise Unsupported("encoding")
            inner = obj.DescendantFonts[0]
            self.missing = float(inner.get("/DW", 1000))
            row = list(inner.get("/W", []))
            i = 0
            while i + 1 < len(row):
                first = int(row[i])
                if isinstance(row[i + 1], pikepdf.Array):
                    for k, width in enumerate(row[i + 1]):
                        self.widths[first + k] = float(width)
                    i += 2
                else:
                    if i + 2 >= len(row) or int(row[i + 1]) - first > 70000:
                        raise Unsupported("widths")
                    for code in range(first, int(row[i + 1]) + 1):
                        self.widths[code] = float(row[i + 2])
                    i += 3
        elif "/Widths" in obj:
            scale = abs(float(obj.FontMatrix[0])) * 1000 if kind == "/Type3" and "/FontMatrix" in obj else 1.0
            first = int(obj.get("/FirstChar", 0))
            self.widths = {first + k: float(width) * scale for k, width in enumerate(obj.Widths)}
        about = inner.get("/FontDescriptor") or Dictionary()
        if not self.wide:
            self.missing = float(about.get("/MissingWidth", 0))
        self.name = _font_name(about.get("/FontName") or obj.get("/BaseFont"))
        self.family = str(about.get("/FontFamily") or "")
        weight = about.get("/FontWeight")
        self.weight = float(weight) if weight is not None else 0.0
        self.flags = int(about.get("/Flags", 0) or 0)
        embedded = kind == "/Type3" or any(key in about for key in ("/FontFile", "/FontFile2", "/FontFile3"))
        self.letters: dict[bytes, str] = {}
        table = obj.get("/ToUnicode")
        if isinstance(table, pikepdf.Stream):
            self.letters = _unicode_map(table.read_bytes())
        elif not self.wide and str(obj.get("/Encoding", "")) == "/WinAnsiEncoding" and not embedded:
            self.letters = {bytes([c]): bytes([c]).decode("cp1252", "ignore") for c in range(32, 256)}
            if not self.widths:
                base = str(obj.get("/BaseFont", "")).lstrip("/")
                if base not in pdfmetrics.standardFonts:
                    raise Unsupported("widths")
                self.widths = {c[0]: pdfmetrics.stringWidth(t, base, 1000) for c, t in self.letters.items() if t}
        self.codes: dict[str, bytes] = {}
        for code, letter in self.letters.items():
            # A letter without a width is not part of the font that was kept.
            if len(letter) == 1 and letter != "\0" and len(code) == (2 if self.wide else 1) and (
                    self.width(code) > 0):
                self.codes.setdefault(letter, code)

    def split(self, data: bytes) -> list[bytes]:
        step = 2 if self.wide else 1
        return [data[i:i + step] for i in range(0, len(data) - step + 1, step)]

    def width(self, code: bytes) -> float:
        return self.widths.get(int.from_bytes(code, "big"), self.missing)

    def look(self) -> dict[str, Any]:
        name = self.name
        return dict(font_name=name or self.family,
                    bold=self.weight >= 600 or bool(re.search("bold|black|heavy", name, re.I)),
                    italic=bool(self.flags & 64 or re.search("italic|oblique", name, re.I)),
                    serif=bool(self.flags & 2))


# --- Where every letter of the page stands ----------------------------------

def _times(a, b):
    """First a, then b."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


class Fonts:
    """The fonts of a document, each read once."""

    def __init__(self, pdf: pikepdf.Pdf):
        self.pdf = pdf
        self._read: dict[Any, Optional[_Font]] = {}
        self._same: Optional[dict[str, list[_Font]]] = None

    def get(self, obj) -> Optional[_Font]:
        key = obj.objgen if obj.objgen != (0, 0) else id(obj)
        if key not in self._read:
            try:
                self._read[key] = _Font(obj)
            except Exception:
                self._read[key] = None
        return self._read[key]

    def parts(self, font: _Font) -> list[_Font]:
        """This font and the others that hold more letters of the same one."""
        if self._same is None:
            self._same = {}
            for obj in self.pdf.objects:
                if isinstance(obj, pikepdf.Dictionary) and obj.get("/Type") == Name.Font and "/ToUnicode" in obj:
                    other = self.get(obj)
                    if other and other.name:
                        self._same.setdefault(other.look()["font_name"], []).append(other)
        return [font] + [f for f in self._same.get(font.look()["font_name"], []) if f is not font]


@dataclass
class Ink:
    """How to write letters with a font from outside the document."""
    codes: dict[str, tuple[_Font, bytes]]
    bold: bool = False      # Drawn with an outline, because the font has no bold face
    italic: bool = False
    color: tuple = (0.0, 0.0, 0.0)


@dataclass(eq=False)
class _Letter:
    code: bytes
    x: float          # Where it stands on the page
    y: float
    advance: float    # How far the next one is, on the page
    show: "_Show"
    at: float         # The same, in the measure of the text itself
    to: Optional[float] = None    # Its new place on the page
    squeeze: float = 1.0
    gone: bool = False
    font: Optional[_Font] = None  # Only of new letters
    ink: Optional[Ink] = None
    color: Optional[tuple] = None  # Chosen for the whole line, like the size
    scale: float = 1.0


@dataclass(eq=False)
class _Show:
    """One instruction that writes text."""
    layer: "_Layer"
    index: int
    font: _Font
    size: float
    spacing: float
    word: float
    stretch: float
    matrix: tuple
    visible: bool
    name: str = ""
    text: tuple = ()        # The text matrix where it starts,
    line: tuple = ()        # that of the start of its line,
    offset: float = 0.0     # and the way between them
    mode: int = 0
    width: float = 1.0      # Of outlines
    stroke: tuple = ()      # The instructions that chose the color of outlines
    fill: tuple = ()        # and that of the letters
    spelled: tuple = ()     # Instructions around it that say what it reads
    letters: list[_Letter] = field(default_factory=list)
    end: float = 0.0
    added: list[_Letter] = field(default_factory=list)

    def step(self, code: bytes, squeeze: float = 1.0, font: Optional[_Font] = None) -> float:
        space = self.word if code == b" " else 0.0
        return ((font or self.font).width(code) / 1000 * self.size + self.spacing + space) * self.stretch * squeeze


@dataclass(eq=False)
class _Layer:
    """The content of the page, or of a form that is drawn on it."""
    stream: Any
    resources: Any
    parent: Optional["_Layer"] = None
    index: int = 0
    steps: list = field(default_factory=list)
    shows: list[_Show] = field(default_factory=list)
    layers: list["_Layer"] = field(default_factory=list)


class PageText:
    def __init__(self, pdf: pikepdf.Pdf, page: pikepdf.Page, fonts: Optional[Fonts] = None):
        self.pdf, self.page = pdf, page
        self.fonts = fonts or Fonts(pdf)
        self.root = _Layer(page, page.get("/Resources", Dictionary()))
        self.letters: list[_Letter] = []
        self._read(self.root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), 0)
        self._rows: dict[int, list[_Letter]] = {}
        for letter in self.letters:
            if abs(letter.y) < 1e6:
                self._rows.setdefault(int(letter.y // 4), []).append(letter)

    def _read(self, layer: _Layer, ctm: tuple, depth: int) -> None:
        layer.steps = list(pikepdf.parse_content_stream(layer.stream))
        start = dict(ctm=ctm, font=None, size=0.0, spacing=0.0, word=0.0, stretch=1.0, lead=0.0, rise=0.0, mode=0,
                     name="", width=1.0, space=(), stroke=(), fill_space=(), fill=())
        now, saved = dict(start), []
        marks: list[tuple] = []
        named = layer.resources.get("/Properties") or {}
        text = line = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        offset = 0.0
        fonts = layer.resources.get("/Font") or {}
        objects = layer.resources.get("/XObject") or {}

        def newline(x, y):
            nonlocal text, line, offset
            text = line = _times((1, 0, 0, 1, x, y), line)
            offset = 0.0

        def show(index, parts):
            nonlocal text, offset
            font = now["font"]
            if font is None:
                return  # Its letters are missing, which shows when the line is looked up.
            whole = _times((1, 0, 0, 1, 0, now["rise"]), _times(text, now["ctm"]))
            made = _Show(layer, index, font, now["size"], now["spacing"], now["word"], now["stretch"], whole,
                         now["mode"] not in (3, 7), now["name"], text, line, offset, now["mode"], now["width"],
                         now["space"] + now["stroke"], now["fill_space"] + now["fill"],
                         tuple(i for mark in marks for i in mark))
            pen = 0.0
            for part in parts:
                if isinstance(part, pikepdf.String):
                    for code in font.split(bytes(part)):
                        step = made.step(code)
                        made.letters.append(_Letter(code, whole[0] * pen + whole[4], whole[1] * pen + whole[5],
                                                    whole[0] * step, made, pen))
                        pen += step
                else:
                    pen -= float(part) / 1000 * now["size"] * now["stretch"]
            made.end = pen
            layer.shows.append(made)
            self.letters += made.letters
            text = _times((1, 0, 0, 1, pen, 0), text)
            offset += pen

        for index, step in enumerate(layer.steps):
            name, args = str(step.operator), step.operands
            try:
                if name == "q":
                    saved.append(dict(now))
                elif name == "Q":
                    now = saved.pop() if saved else now
                elif name == "cm":
                    now["ctm"] = _times(tuple(float(v) for v in args), now["ctm"])
                elif name == "BT":
                    text = line = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
                    offset = 0.0
                elif name in ("BMC", "BDC"):
                    about = args[1] if name == "BDC" else None
                    if isinstance(about, pikepdf.Name):
                        about = named.get(str(about))
                    marks.append((index,) if about is not None and "/ActualText" in about else ())
                elif name == "EMC":
                    if marks:
                        marks.pop()
                elif name == "w":
                    now["width"] = float(args[0])
                elif name == "CS":
                    now["space"], now["stroke"] = (step,), ()
                elif name in ("SC", "SCN"):
                    now["stroke"] = (step,)
                elif name in ("G", "RG", "K"):
                    now["space"], now["stroke"] = (), (step,)
                elif name == "cs":
                    now["fill_space"], now["fill"] = (step,), ()
                elif name in ("sc", "scn"):
                    now["fill"] = (step,)
                elif name in ("g", "rg", "k"):
                    now["fill_space"], now["fill"] = (), (step,)
                elif name == "Tf":
                    now["font"] = self.fonts.get(fonts[str(args[0])]) if str(args[0]) in fonts else None
                    now["name"] = str(args[0])
                    now["size"] = float(args[1])
                elif name == "gs":
                    extra = (layer.resources.get("/ExtGState") or {}).get(str(args[0]))
                    if extra is not None and "/Font" in extra:
                        now["font"], now["size"] = None, float(extra.Font[1])  # Rare. It has no name to go back to.
                elif name == "Tc":
                    now["spacing"] = float(args[0])
                elif name == "Tw":
                    now["word"] = float(args[0])
                elif name == "Tz":
                    now["stretch"] = float(args[0]) / 100
                elif name == "TL":
                    now["lead"] = float(args[0])
                elif name == "Ts":
                    now["rise"] = float(args[0])
                elif name == "Tr":
                    now["mode"] = int(args[0])
                elif name in ("Td", "TD"):
                    if name == "TD":
                        now["lead"] = -float(args[1])
                    newline(float(args[0]), float(args[1]))
                elif name == "Tm":
                    text = line = tuple(float(v) for v in args)
                    offset = 0.0
                elif name == "T*":
                    newline(0, -now["lead"])
                elif name == "Tj":
                    show(index, [args[0]])
                elif name == "TJ":
                    show(index, list(args[0]))
                elif name == "'":
                    newline(0, -now["lead"])
                    show(index, [args[0]])
                elif name == '"':
                    now["word"], now["spacing"] = float(args[0]), float(args[1])
                    newline(0, -now["lead"])
                    show(index, [args[2]])
                elif name == "Do" and depth < MAX_DEPTH:
                    form = objects.get(str(args[0]))
                    if form is not None and str(form.get("/Subtype")) == "/Form":
                        inner = _Layer(form, form.get("/Resources", layer.resources), layer, index)
                        matrix = tuple(float(v) for v in form.get("/Matrix", [1, 0, 0, 1, 0, 0]))
                        layer.layers.append(inner)
                        self._read(inner, _times(matrix, now["ctm"]), depth + 1)
            except (IndexError, TypeError, ValueError, KeyError, AttributeError, OverflowError):
                continue  # A broken instruction. Viewers skip it too.

    def near(self, x: float, y: float, slack: float) -> list[_Letter]:
        return [a for a in self.row(y, slack) if abs(a.x - x) <= slack]

    def row(self, y: float, slack: float) -> list[_Letter]:
        """The letters on one base line, in the order of the page."""
        return [a for k in range(int((y - slack) // 4), int((y + slack) // 4) + 1)
                for a in self._rows.get(k, ()) if abs(a.y - y) <= slack]

    # --- Writing the page again ---

    def write(self) -> None:
        self._write(self.root)

    def _write(self, layer: _Layer) -> Optional[Any]:
        names: dict[int, str] = {}
        resources = layer.resources
        # Another page may use the same list, so it is copied before anything is added.
        borrowed: dict[int, str] = {}
        for font in {id(a.font): a.font for s in layer.shows for a in s.added if a.font}.values():
            if not borrowed:
                resources = Dictionary(dict(resources.items()))
                resources.Font = Dictionary(dict((resources.get("/Font") or Dictionary()).items()))
            number = 1
            while f"/Added{number}" in resources.Font:
                number += 1
            borrowed[id(font)] = f"/Added{number}"
            resources.Font[f"/Added{number}"] = font.obj
        changed = {s.index: _instructions(s, borrowed) for s in layer.shows
                   if s.added or any(a.gone or a.to is not None or a.color for a in s.letters)}
        for inner in layer.layers:
            made = self._write(inner)
            if made is None:
                continue
            if not names:
                resources = Dictionary(dict(resources.items()))
                resources.XObject = Dictionary(dict((resources.get("/XObject") or Dictionary()).items()))
            number = 1
            while f"/Edited{number}" in resources.XObject:
                number += 1
            names[inner.index] = f"/Edited{number}"
            resources.XObject[names[inner.index]] = made
        if not changed and not names:
            return None
        # What the page says a letter reads is no longer true for a new one.
        untrue = {i for s in layer.shows if s.added or any(a.gone for a in s.letters) for i in s.spelled}
        steps = []
        for index, step in enumerate(layer.steps):
            if index in untrue:
                steps.append(([step.operands[0]], Operator("BMC")))
            elif index in names:
                steps.append(([Name(names[index])], Operator("Do")))
            else:
                steps += changed.get(index, [step])
        data = pikepdf.unparse_content_stream(steps)
        if layer.parent is None:
            self.page.obj.Contents = self.pdf.make_stream(data)
            if resources is not layer.resources:
                self.page.obj.Resources = resources
            return None
        copy = self.pdf.make_stream(data)
        for key, value in layer.stream.stream_dict.items():
            if key not in ("/Length", "/Filter", "/DecodeParms", "/Resources"):
                copy.stream_dict[key] = value
        copy.stream_dict[Name.Resources] = resources
        return copy


def _instructions(show: _Show, borrowed: dict[int, str]) -> list:
    """The same instruction with letters taken out, moved or added."""
    step = show.layer.steps[show.index]
    name, out = str(step.operator), []

    def do(operator, *operands):
        out.append((list(operands), Operator(operator)))

    if name == '"':
        do("Tw", step.operands[0])
        do("Tc", step.operands[1])
    if name in ("'", '"'):
        do("T*")

    def at(x):
        return (x - show.matrix[4]) / show.matrix[0]

    row = [(a.at if a.to is None else at(a.to), a) for a in show.letters if not a.gone]
    row += [(at(a.to), a) for a in show.added]
    row.sort(key=lambda r: r[0])
    pen = 0.0
    plain = (None, None, 1.0, None, 1.0)
    style = plain
    parts: list[Any] = []
    codes = b""

    def move(target):
        nonlocal pen, codes
        gap = target - pen
        if abs(gap) * abs(show.matrix[0]) < 0.004:
            return
        if codes:
            parts.append(String(codes))
            codes = b""
        parts.append(round(-gap * 1000 / (show.size * show.stretch * style[2] * style[4]), 3))
        pen = target

    def flush():
        nonlocal parts, codes
        if codes:
            parts.append(String(codes))
        if parts:
            do("TJ", Array(parts))
        parts, codes = [], b""

    def turn(to):
        """Switch to the font, look and width of the next letters."""
        nonlocal style
        if to == style:
            return
        flush()
        old, style = style, to
        if old[0] is not to[0] or old[4] != to[4]:
            do("Tf", Name(borrowed[id(to[0])] if to[0] else show.name), round(show.size * to[4], 4))
        if old[4] != to[4]:
            if show.spacing:
                do("Tc", round(show.spacing * to[4], 5))
            if show.word:
                do("Tw", round(show.word * to[4], 5))
        if old[3] != to[3]:
            if to[3]:
                do("rg", *(round(c, 4) for c in to[3]))
            elif show.fill:
                out.extend(show.fill)
            else:
                do("g", 0)
            if show.mode in (1, 2, 5, 6):  # Bold letters are often drawn with an outline.
                if to[3]:
                    do("RG", *(round(c, 4) for c in to[3]))
                elif show.stroke:
                    out.extend(show.stroke)
                else:
                    do("G", 0)
        if old[2] != to[2]:
            do("Tz", round(show.stretch * to[2] * 100, 4))
        if old[1] is not to[1]:
            was, now = old[1] or Ink({}), to[1] or Ink({})
            if was.bold and not now.bold:
                do("Tr", show.mode)
                do("w", show.width)
                if show.stroke:
                    out.extend(show.stroke)
                else:
                    do("G", 0)
            if now.bold:
                do("Tr", 2)
                do("w", round(max(0.35 / abs(show.matrix[0]), abs(show.size) * 0.032 * abs(show.text[0])), 4))
                do("RG", *(round(c, 4) for c in now.color))
            if now.italic or was.italic:
                here = _times((1, 0, 0, 1, pen, 0), show.text)
                do("Tm", *(round(v, 5) for v in (_times((1, 0, 0.21, 1, 0, 0), here) if now.italic else here)))

    slanted = False
    for target, letter in row:
        to = (letter.font, letter.ink, letter.squeeze, letter.color, letter.scale)
        if to != style:
            move(target)
            turn(to)
        slanted = slanted or bool(letter.ink and letter.ink.italic)
        move(target)
        codes += letter.code
        pen += show.step(letter.code, letter.squeeze * letter.scale, letter.font)
    turn(plain)
    if slanted:
        # The start of the line has moved along with the slanted letters.
        flush()
        do("Tm", *(round(v, 5) for v in show.line))
        pen = -show.offset
    # What follows in the same text block still starts where it did.
    move(show.end)
    flush()
    return out


# --- One line ---------------------------------------------------------------

def _differences(old: str, new: str, joined: list[tuple[int, int]]) -> list[tuple[int, int, int, int]]:
    """Ranges to replace. Letters that share one glyph stay or go together."""
    partner = [-1] * len(old)
    for a, b, size in difflib.SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks():
        for k in range(size):
            partner[a + k] = b + k
    for start, stop in joined:
        got = partner[start:stop]
        if any(p < 0 for p in got) or got != list(range(got[0], got[0] + stop - start)):
            partner[start:stop] = [-1] * (stop - start)
    ranges, i, j = [], 0, 0
    while i < len(old) or j < len(new):
        if i < len(old) and partner[i] == j:
            i, j = i + 1, j + 1
            continue
        a, b = i, j
        while i < len(old) and partner[i] < 0:
            i += 1
        j = partner[i] if i < len(old) else len(new)
        ranges.append((a, i, b, j))
    return ranges


def new_letters(old: str, new: str) -> set[str]:
    return {ch for _, _, a, b in _differences(old, new, []) for ch in new[a:b]}


def lend(fonts: Fonts, page: pikepdf.Page) -> dict[str, tuple[_Font, bytes]]:
    """The letters of a page of another document, ready to be used in this one."""
    codes: dict[str, tuple[_Font, bytes]] = {}
    for obj in page.Resources.Font.values():
        try:
            font = _Font(fonts.pdf.copy_foreign(obj))
        except Exception:
            continue
        for letter, code in font.codes.items():
            codes.setdefault(letter, (font, code))
    return codes


def change_line(content: PageText, spots: list[dict[str, Any]], new: str, *, limits: tuple[float, float, float],
                align: float, borrow: Callable[[dict, int], Ink], color: Optional[tuple] = None, scale: float = 1.0) -> None:
    """Move the letters of one line to their new places. Nothing changes when Unsupported is raised.

    spots: the letters that are seen, as dict(text, x, y, right), where y is the base line.
    limits: how far to the right the line may reach before it is squeezed, how far it may reach at all, and how
    far to the left.
    align: 0 when the left end stays in place, 1 for the right end and 0.5 for the middle.
    borrow: a font from outside for letters that the font of the document does not have, by the look of that
    font and the letter that is replaced.
    color, scale: another color or size for the whole line. Its letters keep their fonts and their weight.
    """
    old = "".join(s["text"] for s in spots)
    if not old:
        raise Unsupported("empty")
    size = max(s["size"] for s in spots)
    row: list[list[_Letter]] = []
    joined: list[tuple[int, int]] = []
    for i, spot in enumerate(spots):
        if spot["text"] == " ":
            row.append([])
            continue
        found = content.near(spot["x"], spot["y"], max(0.15, size * 0.03))
        if not found:
            raise Unsupported("not found")
        if i and row[-1] and found[-1] is row[-1][-1]:
            if joined and joined[-1][1] == i:
                joined[-1] = (joined[-1][0], i + 1)
            else:
                joined.append((i - 1, i + 1))
        row.append(found)
    for found in row:
        for letter in found:
            m, show = letter.show.matrix, letter.show
            # Slanted letters are fine, a slanted line is not.
            if not show.visible or m[0] * show.size <= 0 or show.stretch <= 0 or abs(m[1]) > 0.001 * abs(m[0]):
                raise Unsupported("direction")
    first, last = spots[0], spots[-1]
    # Spaces and repeated layers that the text of the line does not mention
    known = {id(a) for found in row for a in found}
    # PDFium leaves out some of several icons that lie on top of each other. They go where the others go.
    for spot, found in zip(spots, row):
        if spot.get("icon") and found:
            for a in content.row(spot["y"], size * 0.5):
                if id(a) not in known and a.show.font is found[0].show.font and (
                        spot["x"] - 1.2 * size <= a.x <= spot["right"] + 0.2 * size):
                    found.append(a)
                    known.add(id(a))
    right = last["right"]
    more: list[_Letter] = []
    for letter in sorted((a for a in content.row(last["y"], size * 0.03) if a.x > last["x"] + 0.01), key=lambda a: a.x):
        # PDFium loses the place of some letters that are spelled out separately. They follow the line all the same.
        if letter.x >= last["right"] - 0.1 and letter.show.visible and letter.x - right < size * 0.5 and (
                id(letter) not in known):
            more.append(letter)
            right = max(right, letter.x + letter.advance)
    solid = [i for i, spot in enumerate(spots) if spot["text"] != " "]
    for letter in content.row(first["y"], size * 0.03):
        if id(letter) in known or not first["x"] <= letter.x < last["right"] - 0.01:
            continue
        if letter.show.font.letters.get(letter.code, "x").strip():
            raise Unsupported("unknown letter")
        i = max(i for i in solid if spots[i]["x"] <= letter.x + 0.01)
        gap = i + 1 < len(spots) and i + 1 not in solid and letter.x > spots[i]["x"] + 0.01
        row[i + 1 if gap else i].append(letter)

    if not new.strip():
        # All words went to other lines of the paragraph.
        for found in row:
            for letter in found:
                letter.gone = True
        return

    ends = [max(a.x + a.advance for a in found if a.code) if found else 0.0 for found in row]
    places = [spot["x"] if spot["text"] != " " else ends[i - 1] for i, spot in enumerate(spots)] + [last["right"]]
    ranges = _differences(old, new, joined)
    if color:
        for letter in (a for found in (*row, more) for a in found):
            letter.color = color
    if not ranges and scale == 1.0:
        return
    shift, before = 0.0, 0
    moves: list[tuple[list[_Letter], float]] = []
    fresh: list[tuple] = []
    for a, b, c, d in ranges + [(len(old), len(old), len(new), len(new))]:
        for i in range(before, a):
            moves.append((row[i], shift))
        before = b
        if (a, c) == (len(old), len(new)):
            break
        text = new[c:d]
        around = [i for i in list(range(a, b)) + list(range(a - 1, -1, -1)) + list(range(b, len(old))) if i in solid]
        # New words look like the words of the line, not like an icon between them.
        near = next((i for i in around if not spots[i].get("icon")), around[0])
        letter, spot = row[near][-1] if len(row[near]) == 1 else row[near][0], spots[near]
        show = letter.show
        # All in one font: a word with letters of two fonts looks worse than one in a similar font.
        ink, found = None, _find(content.fonts.parts(show.font), text)
        if found is None:
            ink = borrow(show.font.look(), spot["index"])
            found = [ink.codes.get(ch) for ch in text]
            if None in found:
                raise Unsupported("letter")
        steps = [show.step(code, 1.0, font) * show.matrix[0] for font, code in found]
        width = sum(steps)
        # The end of the last letter that was there, or the place of the next one
        end = places[b] if b > a else places[a]
        shift += width - (end - places[a])
        if text:
            fresh.append((show, places[a] + shift - width + (end - places[a]), letter.y, found, steps, ink))
        moves += [(row[i], None) for i in range(a, b)]

    # A line that gets too long is squeezed, as little as possible.
    moves.append((more, shift))
    first_x = places[0]
    more_width = (right - first_x + shift) * scale - (right - first_x)
    base = -more_width * align
    if base < 0:
        base = min(0.0, max(base, limits[2] - first_x))
    origin = first_x + base

    def grown(x):
        return origin + (x - origin) * scale

    end = grown(right + shift + base)
    tight, anchor = 1.0, first_x + base
    if more_width > 0:
        start = places[ranges[0][0]] + base if ranges and scale == 1.0 else anchor
        for limit in limits[:2]:
            if end <= max(limit, right) + 0.01:
                tight = 1.0
                break
            limit = max(limit, right)
            for anchor in (start, first_x + base):
                tight = (limit - anchor) / max(end - anchor, 0.01)
                if tight >= 0.85:
                    break
            if tight >= 0.92:
                break
        if tight < 0.3:
            raise Unsupported("no room")

    def place(x):
        return x if tight == 1.0 or x < anchor else anchor + (x - anchor) * tight

    def squeeze(x):
        return tight if tight != 1.0 and x >= anchor - 0.001 else 1.0

    for letters, by in moves:
        for letter in letters:
            if by is None:
                letter.gone = True
            elif abs(by + base) > 0.001 or scale != 1.0 or squeeze(letter.x + base) != 1.0:
                x = grown(letter.x + by + base)
                letter.to, letter.squeeze, letter.scale = place(x), squeeze(x), scale
    for show, x, y, found, steps, ink in fresh:
        x += base
        for (font, code), step in zip(found, steps):
            show.added.append(_Letter(code, x, y, step, show, 0.0, place(grown(x)), squeeze(grown(x)),
                                      font=None if font is show.font else font, ink=ink, color=color, scale=scale))
            x += step


def can_change(content: PageText, spots: list[dict[str, Any]]) -> bool:
    """Whether all letters of a line are known, so that they can be moved"""
    try:
        # Asked for what the line says already, nothing is changed after the letters were found.
        change_line(content, spots, "".join(s["text"] for s in spots), limits=(0.0, 0.0, 0.0), align=0.0, borrow=lambda *_: Ink({}))
    except Unsupported:
        return False
    return True


def _find(fonts: list[_Font], text: str) -> Optional[list[tuple[_Font, bytes]]]:
    found = []
    for ch in text:
        font = next((f for f in fonts if ch in f.codes), None)
        if font is None:
            return None
        found.append((font, font.codes[ch]))
    return found
