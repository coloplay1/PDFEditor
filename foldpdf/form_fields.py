"""The structure of a form: fields belong to the document, their boxes (widgets) to the pages.

Copying pages into another document copies the boxes only. Without the fields nobody can fill them in any more, and
readers do not even show what was filled in.
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

import pikepdf
from pikepdf import Array, Dictionary, Name, String

MAX_DEPTH = 32


def inherited(field: Any, key: str) -> Any:
    for _ in range(MAX_DEPTH):
        if key in field:
            return field[key]
        field = field.get("/Parent")
        if not isinstance(field, Dictionary):
            break
    return None


def field_of(widget: Any) -> Any:
    """The object that has the name and the value. Several boxes can show the same field."""
    field = widget
    for _ in range(MAX_DEPTH):
        if "/T" in field or not isinstance(field.get("/Parent"), Dictionary):
            break
        field = field["/Parent"]
    return field


def full_name(widget: Any) -> str:
    parts, field = [], widget
    for _ in range(MAX_DEPTH):
        if "/T" in field and str(field["/T"]):
            parts.append(str(field["/T"]))
        field = field.get("/Parent")
        if not isinstance(field, Dictionary):
            break
    return ".".join(reversed(parts))


def _top(widget: Any) -> Any:
    field = widget
    for _ in range(MAX_DEPTH):
        if not isinstance(field.get("/Parent"), Dictionary):
            break
        field = field["/Parent"]
    return field


RADIO = 1 << 15


def _contents(top: Any) -> dict[str, tuple[str, str]]:
    """Kind and value of the fields below, by their name"""
    found: dict[str, tuple[str, str]] = {}

    def look(field: Any, name: str, depth: int) -> None:
        kids = [kid for kid in field.get("/Kids") or [] if isinstance(kid, Dictionary) and "/T" in kid] if depth < MAX_DEPTH else []
        for kid in kids:
            look(kid, f"{name}.{kid['/T']}", depth + 1)
        if not kids:
            kind = str(inherited(field, "/FT"))
            if kind == "/Btn" and int(inherited(field, "/Ff") or 0) & RADIO:
                kind = "radio"
            found[name] = kind, str(inherited(field, "/V") or "")

    look(top, "", 0)
    return found


def _kept_apart(tops: list[Any], loose: bool) -> list[list[Any]]:
    """Fields of one name are one field, also when they were written as several, unless they hold different texts:
    filling in one would overwrite the others. loose is for documents that lost their form, as when an earlier version
    put several together. There only the buttons that exclude each other belong together.
    """
    groups: list[tuple[dict, list[Any]]] = []
    for top in tops:
        mine = _contents(top)
        radio = any(kind == "radio" for kind, _ in mine.values())
        for theirs, members in groups:
            other = any(theirs.get(name, (kind, value))[1] != value for name, (kind, value) in mine.items() if kind in ("/Tx", "/Ch"))
            if not other and (radio or not loose):
                members.append(top)
                break
        else:
            groups.append((mine, [top]))
    return [members for _, members in groups]


def _give_names(groups: list[tuple[str, list[Any]]], taken: set[str]) -> None:
    """The first of a name keeps it. A new name is one that nothing else has, also not further on."""
    used, given = taken | {name for name, _ in groups}, set(taken)
    for name, members in groups:
        free, n = name, 2
        if name in given:
            while free in used:
                free, n = f"{name}_{n}", n + 1
            for top in members:
                top["/T"] = String(free)
        used.add(free)
        given.add(free)


def _by_name(tops: list[Any]) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {}
    for top in tops:
        if str(top.get("/T", "")):
            found.setdefault(str(top["/T"]), []).append(top)
    return found


def _tops(pdf: pikepdf.Pdf) -> list[Any]:
    """The fields that have boxes on the pages, in the order of the pages"""
    tops, seen = [], set()
    for page in pdf.pages:
        for i, annot in enumerate(page.obj.get("/Annots") or []):
            if not isinstance(annot, Dictionary) or annot.get("/Subtype") != Name.Widget or not full_name(annot):
                continue
            if not annot.is_indirect:
                page.obj["/Annots"][i] = annot = pdf.make_indirect(annot)
            top = _top(annot)
            if top.objgen not in seen:
                seen.add(top.objgen)
                tops.append(top)
    return tops


def field_names(pdf: pikepdf.Pdf) -> set[str]:
    form = pdf.Root.get("/AcroForm")
    listed = [field for field in form.get("/Fields") or [] if isinstance(field, Dictionary)] if isinstance(form, Dictionary) else []
    return set(_by_name(listed + _tops(pdf)))


def rename_taken(pdf: pikepdf.Pdf, taken: set[str]) -> bool:
    """Before the pages go into a document that has fields of these names: they are not the same fields.

    Done once, when the pages come in, the names stay the same while pages are moved and deleted.
    """
    repair(pdf)
    tops = _tops(pdf)
    if not any(name in taken for name in _by_name(tops)):
        return False
    _give_names(list(_by_name(tops).items()), taken)
    return True


class FormKeeper:
    """Collects the forms of the documents whose pages are put together, and writes one for the result."""

    def __init__(self, out: pikepdf.Pdf, *, signatures: bool = False, first: Sequence[Any] = ()):
        self.out = out
        self.first = first  # The documents in the order in which their fields keep their names
        self.signatures = signatures  # They belong to the document that was signed, not to pages of it elsewhere.
        self.origins: list[tuple[Any, int]] = []  # For each page the document it is from, and its place there
        self.form: Optional[pikepdf.Object] = None
        self.order: list[Any] = []
        self.taken: set = set()

    def added(self, source: Optional[pikepdf.Pdf], count: int = 1, origin: Any = None, first: int = 0) -> None:
        """The last pages of the result are from this document, which is still open."""
        self.origins += [(origin, first + i) for i in range(count)]
        form = source.Root.get("/AcroForm") if source is not None else None
        if not isinstance(form, Dictionary) or origin in self.taken:
            return
        self.taken.add(origin)
        if self.form is None:
            self.form = self.out.make_indirect(Dictionary())
        for key in ("/DA", "/Q", "/NeedAppearances") + (("/SigFlags",) if self.signatures else ()):
            if key in form and key not in self.form:
                self.form[key] = String(str(form[key])) if key == "/DA" else form[key]
        if isinstance(form.get("/DR"), Dictionary):
            copied = self.out.copy_foreign(source.make_indirect(form["/DR"]))
            if "/DR" not in self.form:
                self.form["/DR"] = copied
            elif isinstance(copied.get("/Font"), Dictionary):
                fonts = self.form["/DR"].get("/Font")
                if not isinstance(fonts, Dictionary):
                    self.form["/DR"]["/Font"] = copied["/Font"]
                else:
                    for name, font in copied["/Font"].items():
                        if name not in fonts:
                            fonts[name] = font
        order = form.get("/CO")
        if isinstance(order, Array):
            self.order += [self.out.copy_foreign(field) for field in order if isinstance(field, Dictionary) and field.is_indirect]

    def finish(self) -> None:
        live: set = set()
        tops: list[tuple[Any, tuple[Any, int]]] = []
        seen: set = set()
        for page, origin in zip(self.out.pages, self.origins):
            annots = page.obj.get("/Annots")
            if not isinstance(annots, Array):
                continue
            for i, annot in enumerate(annots):
                if not isinstance(annot, Dictionary) or annot.get("/Subtype") != Name.Widget:
                    continue
                if not annot.is_indirect:
                    annots[i] = annot = self.out.make_indirect(annot)
                if not self.signatures and str(inherited(annot, "/FT")) == "/Sig":
                    continue
                annot["/P"] = page.obj
                live.add(annot.objgen)
                top = _top(annot)
                if top.is_indirect and top.objgen not in seen:
                    seen.add(top.objgen)
                    tops.append((top, origin))
        kept: set = set()

        def prune(field: Any, depth: int = 0) -> bool:
            """What belongs to pages that are not there goes, with everything that was filled in on them."""
            kids = field.get("/Kids")
            if not isinstance(kids, Array) or depth > MAX_DEPTH:
                here = field.objgen in live
            else:
                left = [kid for kid in kids if isinstance(kid, Dictionary) and kid.is_indirect and prune(kid, depth + 1)]
                if len(left) != len(kids):
                    field["/Kids"] = Array(left)
                here = bool(left)
            if here:
                kept.add(field.objgen)
            return here

        # Names do not depend on the order of the pages, which can be changed while a form is being filled in.
        rank = {origin: n for n, origin in enumerate(dict.fromkeys([*self.first, *(origin for origin, _ in self.origins)]))}
        tops = [(top, place) for top, place in tops if prune(top)]
        fields = [top for top, _ in tops]
        ordered = sorted(tops, key=lambda item: (rank[item[1][0]], item[1][1]))
        groups = []
        for origin in dict.fromkeys(place[0] for _, place in ordered):
            for name, same in _by_name([top for top, place in ordered if place[0] == origin]).items():
                groups += [(name, members) for members in _kept_apart(same, origin not in self.taken)]
        _give_names(groups, set())
        if not fields:
            return
        form = self.form if self.form is not None else self.out.make_indirect(Dictionary())
        form["/Fields"] = Array(fields)
        order = [field for field in self.order if field.objgen in kept]
        if order:
            form["/CO"] = Array(order)
        self.out.Root["/AcroForm"] = form


def repair(pdf: pikepdf.Pdf) -> None:
    """Earlier versions lost the form when pages were turned, moved or put together. The boxes still tell what the
    fields were. And fields of the same name with different texts get names of their own, see _kept_apart()."""
    form = pdf.Root.get("/AcroForm")
    known = set()
    if isinstance(form, Dictionary):
        known = {field.objgen for field in form.get("/Fields") or [] if isinstance(field, Dictionary)}
    tops = _tops(pdf)
    lost = [top for top in tops if top.objgen not in known]
    groups = []
    for name, same in _by_name(tops).items():
        groups += [(name, members) for members in _kept_apart(same, all(top.objgen not in known for top in same))]
    _give_names(groups, set())
    if not lost:
        return
    if not isinstance(form, Dictionary):
        form = pdf.Root["/AcroForm"] = pdf.make_indirect(Dictionary(Fields=Array()))
    form["/Fields"] = Array(list(form.get("/Fields") or []) + lost)
