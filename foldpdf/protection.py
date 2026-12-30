"""What the author of a PDF laid down for it: which changes are allowed, and whether it is signed.

Everything here is read from the file. Nothing is broken open: changing a document that forbids it takes the password
of its author, and what is saved keeps the protection of the original.
"""

from __future__ import annotations

import shutil
import time
import warnings
from pathlib import Path
from typing import Any, Optional

import pikepdf

from .pdf_engine import PDFEngineError, _open_pikepdf


class DocumentLockedError(PDFEngineError):
    """The author does not allow this change, and the password for it has not been given."""

    def __init__(self, message: str = "", name: str = ""):
        super().__init__(message or f"「{name}」禁止修改，請先輸入權限密碼。")


def _signatures(pdf: pikepdf.Pdf) -> int:
    """Signature fields that have been signed. A picture of a signature is none."""
    count, seen = 0, set()
    try:
        waiting = [(field, "") for field in (pdf.Root.get("/AcroForm") or {}).get("/Fields", [])]
        while waiting:
            field, inherited = waiting.pop()
            if field.is_indirect:
                if field.objgen in seen:
                    continue
                seen.add(field.objgen)
            kind = str(field.get("/FT", inherited))
            value = field.get("/V")
            if kind == "/Sig" and isinstance(value, pikepdf.Dictionary) and "/ByteRange" in value:
                count += 1
            waiting += [(kid, kind) for kid in field.get("/Kids", [])]
    except (AttributeError, TypeError, ValueError, pikepdf.PdfError):
        pass  # A damaged form says nothing about signatures.
    return count


def read_protection(path: str | Path, password: str = "") -> dict[str, Any]:
    with _open_pikepdf(path, password=password) as pdf:
        allow = pdf.allow
        return {
            "encrypted": bool(pdf.is_encrypted),
            "owner": not pdf.is_encrypted or bool(pdf.owner_password_matched),
            # One right includes others: whoever may change everything may also comment, and so on.
            "allow": {
                "modify": bool(allow.modify_other),
                "annotate": bool(allow.modify_other or allow.modify_annotation),
                "form": bool(allow.modify_other or allow.modify_annotation or allow.modify_form),
                "assemble": bool(allow.modify_other or allow.modify_assembly),
            },
            "signatures": _signatures(pdf),
        }


def is_owner_password(path: str | Path, password: str) -> bool:
    if not password:
        return False
    try:
        with pikepdf.open(str(path), password=password) as pdf:
            return bool(pdf.owner_password_matched)
    except pikepdf.PasswordError:
        return False


def is_locked(path: str | Path) -> bool:
    """Whether a file can be read by anyone and changed only with the password of its author."""
    try:
        with pikepdf.open(str(path)) as pdf:
            return bool(pdf.is_encrypted and not pdf.owner_password_matched and not pdf.allow.modify_other)
    except (pikepdf.PdfError, OSError):
        return False  # A file that asks for a password to be read is told elsewhere.


def require_changes_allowed(path: str | Path) -> None:
    """For work on a file that is not open in a tab, such as a batch"""
    if is_locked(path):
        raise DocumentLockedError("這份文件禁止修改。請先加入「解除密碼」步驟並輸入權限密碼。")


def _stamp(pdf: pikepdf.Pdf) -> None:
    """The date of the last change. It helps to tell versions apart and proves nothing, as anyone can change it."""
    now = time.localtime()
    zone = time.strftime("%z", now) or "+0000"
    pdf.docinfo["/ModDate"] = time.strftime("D:%Y%m%d%H%M%S", now) + f"{zone[:3]}'{zone[3:5]}'"
    if "/Metadata" in pdf.Root:
        try:
            with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
                meta["xmp:ModifyDate"] = time.strftime("%Y-%m-%dT%H:%M:%S", now) + f"{zone[:3]}:{zone[3:5]}"
        except Exception:
            pass  # The description cannot be read. The document itself is not affected.


def write_saved(source: str | Path, target: str | Path, *, stamp: bool = True,
                original: Optional[Path] = None, password: str = "") -> None:
    """Write a changed document. With an original that is protected, the result has the same passwords and limits.

    Not all passwords need to be known, so the pages go into the original, whose protection is kept as it is.
    """
    with _open_pikepdf(source) as pdf:
        if stamp:
            _stamp(pdf)
        if original is None:
            pdf.save(str(target))
            return
        with _open_pikepdf(original, password=password) as kept:
            del kept.pages[:]
            with warnings.catch_warnings():
                # Fields and links are kept: the rest of the document follows below, from the same source.
                warnings.simplefilter("ignore")
                kept.pages.extend(pdf.pages)
            for mine, theirs in ((kept.Root, pdf.Root), (kept.docinfo, pdf.docinfo)):
                for key in list(mine.keys()):
                    if key not in ("/Type", "/Pages"):
                        del mine[key]
                for key, value in list(theirs.items()):
                    if key not in ("/Type", "/Pages"):
                        mine[key] = kept.copy_foreign(value if value.is_indirect else pdf.make_indirect(value)) \
                            if isinstance(value, pikepdf.Object) else value
            kept.save(str(target), encryption=True)


def copy_original(original: Path, target: str | Path) -> None:
    """An unchanged document is saved as it came, so signatures stay valid."""
    shutil.copyfile(original, target)
