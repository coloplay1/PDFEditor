"""The structure of a form: fields belong to the document, their boxes (widgets) to the pages.

Copying pages into another document copies the boxes only. Without the fields nobody can fill them in any more, and
readers do not even show what was filled in.
"""

from __future__ import annotations

from typing import Any, Optional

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


class FormKeeper:
    """Collects the forms of the documents whose pages are put together, and writes one for the result."""

    def __init__(self, out: pikepdf.Pdf, *, signatures: bool = False):
        self.out = out
        self.signatures = signatures  # They belong to the document that was signed, not to pages of it elsewhere.
        self.origins: list[Any] = []  # For each page the document it is from
        self.form: Optional[pikepdf.Object] = None
        self.order: list[Any] = []
        self.taken: set = set()

    def added(self, source: Optional[pikepdf.Pdf], count: int = 1, origin: Any = None) -> None:
        """The last pages of the result are from this document, which is still open."""
        self.origins += [origin if origin is not None else len(self.origins)] * count
        form = source.Root.get("/AcroForm") if source is not None else None
        if not isinstance(form, Dictionary) or (origin is not None and origin in self.taken):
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
        tops: list[tuple[Any, Any]] = []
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

        fields, names = [], {}
        for top, origin in tops:
            if not prune(top):
                continue
            # Fields of the same name in two documents are not the same field.
            name = str(top.get("/T", ""))
            if name:
                free, n = name, 2
                while names.get(free, origin) != origin:
                    free, n = f"{name}_{n}", n + 1
                names[free] = origin
                if free != name:
                    top["/T"] = String(free)
            fields.append(top)
        if not fields:
            return
        form = self.form if self.form is not None else self.out.make_indirect(Dictionary())
        form["/Fields"] = Array(fields)
        order = [field for field in self.order if field.objgen in kept]
        if order:
            form["/CO"] = Array(order)
        self.out.Root["/AcroForm"] = form


def repair(pdf: pikepdf.Pdf) -> None:
    """Earlier versions lost the form when pages were turned or moved. The boxes still tell what the fields were."""
    form = pdf.Root.get("/AcroForm")
    known = set()
    if isinstance(form, Dictionary):
        known = {field.objgen for field in form.get("/Fields", []) if isinstance(field, Dictionary)}
    lost, seen = [], set()
    for page in pdf.pages:
        for i, annot in enumerate(page.obj.get("/Annots") or []):
            if not isinstance(annot, Dictionary) or annot.get("/Subtype") != Name.Widget or not full_name(annot):
                continue
            if not annot.is_indirect:
                page.obj["/Annots"][i] = annot = pdf.make_indirect(annot)
            top = _top(annot)
            if top.objgen not in known and top.objgen not in seen:
                seen.add(top.objgen)
                lost.append(top)
    if not lost:
        return
    if not isinstance(form, Dictionary):
        form = pdf.Root["/AcroForm"] = pdf.make_indirect(Dictionary(Fields=Array()))
    form["/Fields"] = Array(list(form.get("/Fields", [])) + lost)
