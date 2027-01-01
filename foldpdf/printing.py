"""Short-lived immutable print copies. Previewing never commits the editor's history."""
from __future__ import annotations

import html
import threading
import uuid
from pathlib import Path
from urllib.parse import urlencode

from .editor_ops import apply_annotations
from . import win_print
from .pdf_engine import PDFEngineError, inspect_pdf, parse_page_ranges, render_page_image, render_page_png


class PrintQueue:
    def __init__(self, directory: Path):
        self.directory = directory
        self.lock = threading.RLock()
        self.jobs = {}
        self.setups: dict[str, bytes] = {}  # What was set in the window of a driver, until the program ends
        self.answers: dict[str, tuple[str, bytes]] = {}  # The same, before the print window that asked for it has taken it

    def prepare(self, session, body):
        with session._lock:
            if session.revision != body.get("revision"):
                raise PDFEngineError("文件已變更，請重新開啟列印預覽。")
            name = session.doc_name
            snapshot = session.materialize_temp_pdf()
        ident = uuid.uuid4().hex
        target = self.directory / f"print_{ident}.pdf"
        try:
            edits = body.get("annotations") or []
            if edits:
                apply_annotations(snapshot, target, edits)
            else:
                snapshot.replace(target)
            pages = inspect_pdf(target)["pages"]
            with self.lock:
                while len(self.jobs) >= 3:
                    self.release(next(iter(self.jobs)))
                self.jobs[ident] = (target, name, pages)
            return {"id": ident, "pages": pages}
        except Exception:
            target.unlink(missing_ok=True)
            raise
        finally:
            snapshot.unlink(missing_ok=True)

    def release(self, ident):
        with self.lock:
            job = self.jobs.pop(ident, None)
            if job:
                job[0].unlink(missing_ok=True)

    def get(self, ident):
        with self.lock:
            if ident not in self.jobs:
                raise PDFEngineError("列印預覽已過期，請重新開啟。")
            return self.jobs[ident]

    def image(self, ident, number, preview):
        with self.lock:
            path, _, pages = self.get(ident)
            if not 1 <= number <= len(pages):
                raise PDFEngineError("無效的列印頁次。")
            return render_page_png(path, number - 1, scale=0.85 if preview else 2.2, forms=True)


    def about(self, name):
        return {**win_print.about(name, self.setups.get(name)), "file": win_print.writes_a_file(name)}

    def _options(self, printer, body):
        copies = body.get("copies", 1)
        if type(copies) is not int or not 1 <= copies <= 999:  # Never another number than the one that was meant
            raise PDFEngineError("份數請輸入 1 到 999 的整數。")
        return {"copies": copies, "paper": body.get("paper"), "gray": bool(body.get("gray")),
                "duplex": body.get("duplex"), "driver": self.setups.get(printer)}

    def _chosen(self, printer, found):
        """What the person chose in a window of Windows, for the print window of FoldPDF"""
        if not found:
            return {"chosen": False}
        ident = uuid.uuid4().hex
        self.answers[ident] = printer, found["driver"]
        for old in list(self.answers)[:-8]:
            self.answers.pop(old, None)
        told = {**win_print.about(printer, found["driver"]), "file": win_print.writes_a_file(printer)}
        now = dict(found["now"])
        if now["paper"] not in [paper["id"] for paper in told["papers"]]:
            now["paper"] = told["now"]["paper"]
        return {**told, "chosen": True, "printer": printer, "changed": found["changed"], "now": now, "settings": ident}

    def keep(self, ident):
        """The print window is still the one that asked. An answer that comes after it was closed is never kept."""
        if ident not in self.answers:
            raise PDFEngineError("印表機設定已失效，請重新設定。")
        printer, driver = self.answers.pop(ident)
        self.setups[printer] = driver
        return {"ok": True}

    def setup(self, body, owner):
        """The window of the driver"""
        printer = str(body.get("printer") or "")
        return self._chosen(printer, win_print.setup(printer, {**self._options(printer, body), "landscape": bool(body.get("landscape"))}, owner))

    def system(self, body, owner):
        """The print window of Windows. What is chosen there is printed by FoldPDF, in the same way as from its own."""
        printer, last, span = str(body.get("printer") or ""), max(1, int(body.get("last") or 1)), body.get("span")
        if span is not None:
            span = int(span[0]), int(span[1])
            if not 1 <= span[0] <= span[1] <= last:
                raise PDFEngineError("無效的列印頁次。")
        layout = body.get("layout") if body.get("layout") in ("portrait", "landscape") else "auto"
        found = win_print.system(printer, {**self._options(printer, body), "layout": layout, "lying": bool(body.get("lying")),
                                           "wish": {what: value for what, value in dict(body.get("wish") or {}).items() if what in ("gray", "paper", "duplex")}},
                                 owner, span, last)
        return {**self._chosen(found["printer"] if found else printer, found), "span": found and found["span"], "whole": True}

    def send(self, ident, body, save_dialog=None, progress=None):
        """To the printer that was chosen. A printer that writes a file asks where to, unless that is closed."""
        path, name, pages = self.get(ident)
        printer = str(body.get("printer") or "")
        if printer not in win_print.printers()["printers"]:
            raise PDFEngineError("找不到選擇的印表機，請重新選擇。")
        numbers = [int(number) for number in body.get("pages") or []]
        if not numbers or not all(1 <= number <= len(pages) for number in numbers):
            raise PDFEngineError("無效的列印頁次。")
        output = ""
        if save_dialog and win_print.writes_a_file(printer):
            output = save_dialog(Path(name).stem + "_列印.pdf")
            if not output:
                return {"cancelled": True}

        def page(number):
            size = pages[number - 1]["width"], pages[number - 1]["height"]
            return size, lambda scale: render_page_image(path, number - 1, scale=scale, forms=True)

        options = {**self._options(printer, body), "fit": "actual" if body.get("fit") == "actual" else "fit",
                   "layout": body.get("layout") if body.get("layout") in ("portrait", "landscape") else "auto"}
        copies = options["copies"]
        total = len(numbers) * copies
        win_print.send(printer, name, [page(number) for number in numbers], options, output,
                       progress and (lambda done: progress(min(1.0, done / total), total)))
        return {"ok": True, "printer": printer, **({"saved_path": output} if output else {})}


def print_html(queue, token, params):
    ident = params["job"]
    _, name, pages = queue.get(ident)
    indices = parse_page_ranges(params.get("pages") or f"1-{len(pages)}", len(pages))
    paper = params.get("paper", "auto")
    if paper not in {"auto", "a4", "letter", "actual"}:
        raise PDFEngineError("無效的列印尺寸。")
    layout = params.get("layout", "auto")
    if layout not in {"auto", "portrait", "landscape"}:
        raise PDFEngineError("無效的列印方向。")
    styles, sheets = ["img {filter:grayscale(1)}"] if params.get("gray") == "1" else [], []
    if paper == "auto":
        # Omit @page size so the OS / WebView2 print dialog controls portrait/landscape
        # orientation and paper size dynamically without locking the preview.
        styles.append("@page {margin:0;}" if layout == "auto" else f"@page {{size:{layout}; margin:0;}}")
        for i in indices:
            query = urlencode({"job": ident, "page": i + 1, "token": token})
            sheets.append(
                f'<div class="sheet"><img alt="第 {i+1} 頁" '
                f'src="/api/doc/print_image?{html.escape(query)}"></div>'
            )
        extra_css = (
            "html, body {margin:0; padding:0;} "
            ".sheet {width:100vw; height:99.8vh; box-sizing:border-box; overflow:hidden; "
            "display:flex; align-items:center; justify-content:center; "
            "break-inside:avoid; page-break-inside:avoid; break-after:page; page-break-after:always;} "
            ".sheet:last-child {break-after:auto; page-break-after:auto;} "
            ".sheet img {width:100%; height:100%; object-fit:contain; display:block;}"
        )
    else:
        for i in indices:
            page = pages[i]
            w, h = page["width"], page["height"]
            if paper != "actual":
                pw, ph = (612, 792) if paper == "letter" else (595.28, 841.89)
                w, h = (ph, pw) if win_print.lies((w, h), layout) else (pw, ph)
            styles.append(f"@page p{i} {{size:{w}pt {h}pt; margin:0;}}")
            query = urlencode({"job": ident, "page": i + 1, "token": token})
            sheets.append(
                f'<div style="page:p{i};width:{w}pt;height:{h}pt"><img alt="第 {i+1} 頁" '
                f'src="/api/doc/print_image?{html.escape(query)}"></div>'
            )
        extra_css = (
            "body {margin:0} div {overflow:hidden; break-inside:avoid; break-after:page} "
            "div:last-child {break-after:auto} img {width:100%; height:100%; object-fit:contain; display:block}"
        )
    return f"""<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<title>{html.escape(name)}</title><style>
{''.join(styles)}
{extra_css}
</style><body>{''.join(sheets)}
<script>
function notify(status) {{
  if (parent !== window) parent.postMessage({{job:"{ident}",status}}, location.origin);
}}
window.onload = () => {{
  if ([...document.images].some(img => !img.naturalWidth)) {{
    notify("failed");
    return;
  }}
  window.onafterprint = () => notify("done");
  try {{ window.focus(); window.print(); }} catch {{ notify("failed"); }}
}};
</script></body></html>"""
