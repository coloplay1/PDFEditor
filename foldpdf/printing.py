"""Short-lived immutable print copies. Previewing never commits the editor's history."""
from __future__ import annotations

import html
import threading
import uuid
from pathlib import Path
from urllib.parse import urlencode

from .editor_ops import apply_annotations
from .pdf_engine import PDFEngineError, inspect_pdf, parse_page_ranges, render_page_png


class PrintQueue:
    def __init__(self, directory: Path):
        self.directory = directory
        self.lock = threading.RLock()
        self.jobs = {}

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
            if not body.get("include_marks", True):
                edits = [a for a in edits if a.get("type") == "text_edit"]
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


def print_html(queue, token, params):
    ident = params["job"]
    _, name, pages = queue.get(ident)
    indices = parse_page_ranges(params.get("pages") or f"1-{len(pages)}", len(pages))
    paper = params.get("paper", "auto")
    if paper not in {"auto", "a4", "letter", "actual"}:
        raise PDFEngineError("無效的列印尺寸。")
    styles, sheets = [], []
    if paper == "auto":
        # Omit @page size so the OS / WebView2 print dialog controls portrait/landscape
        # orientation and paper size dynamically without locking the preview.
        styles.append("@page {margin:0;}")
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
                w, h = (ph, pw) if w > h else (pw, ph)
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
