"""100% offline PDF comparison engine (text line diff + visual pixel diff + HTML report)."""

from __future__ import annotations

import difflib
import html
import io
import time
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from PIL import Image, ImageChops

from .editor_ops import _visual_lines
from .pdf_engine import _PDFIUM_LOCK, PDFEngineError, PasswordRequiredError, _open_pikepdf


def _open_pdfium(path: str | Path, password: str = "") -> pdfium.PdfDocument:
    p = Path(path)
    if not p.is_file():
        raise PDFEngineError(f"找不到要比較的 PDF 檔案：{p.name}")
    try:
        return pdfium.PdfDocument(str(p), password=password or None)
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise PasswordRequiredError(f"檔案「{p.name}」受密碼保護，請輸入正確密碼。") from exc
        # Fallback: if pikepdf can repair a partially damaged PDF, render from repaired bytes.
        try:
            buf = io.BytesIO()
            with _open_pikepdf(p, password=password) as repaired:
                repaired.save(buf)
            return pdfium.PdfDocument(buf.getvalue())
        except PasswordRequiredError:
            raise
        except Exception as repair_exc:
            raise PDFEngineError(f"無法讀取 PDF「{p.name}」：檔案不是有效的 PDF 或內容已損壞。") from repair_exc


def _extract_doc_pages(path: str | Path, password: str = "", *, need_images: bool = True) -> list[dict[str, Any]]:
    """Extract per-page visual dimensions, text lines, and optional low-res grayscale images."""
    pages: list[dict[str, Any]] = []
    with _PDFIUM_LOCK:
        doc = _open_pdfium(path, password=password)
        try:
            for idx in range(len(doc)):
                page = doc[idx]
                try:
                    w, h = page.get_size()
                    textpage = page.get_textpage()
                    try:
                        lines = _visual_lines(textpage, page, reader=False)
                    finally:
                        textpage.close()
                    thumb_img = None
                    if need_images:
                        bitmap = page.render(scale=0.55)
                        thumb_img = bitmap.to_pil().convert("L")
                    pages.append(
                        {
                            "index": idx,
                            "width": round(float(w), 2),
                            "height": round(float(h), 2),
                            "lines": lines,
                            "gray": thumb_img,
                        }
                    )
                finally:
                    page.close()
        finally:
            doc.close()
    return pages


def _norm_key(text: str, ignore_whitespace: bool) -> str:
    if ignore_whitespace:
        return " ".join(text.split())
    return text.rstrip("\r\n")


def _box_of(line: dict[str, Any]) -> dict[str, float]:
    return {
        "nx": round(float(line.get("nx", 0.0)), 5),
        "ny": round(float(line.get("ny", 0.0)), 5),
        "nw": round(float(line.get("nw", 0.0)), 5),
        "nh": round(float(line.get("nh", 0.0)), 5),
    }


def _detect_visual_diff(old_img: Image.Image | None, new_img: Image.Image | None) -> dict[str, Any] | None:
    if old_img is None or new_img is None:
        return None
    w = max(1, old_img.width)
    h = max(1, old_img.height)
    if new_img.size != (w, h):
        new_cmp = new_img.resize((w, h), Image.Resampling.BILINEAR)
    else:
        new_cmp = new_img
    diff = ImageChops.difference(old_img, new_cmp)
    mask = diff.point(lambda p: 255 if p > 22 else 0)
    bbox = mask.getbbox()
    if not bbox:
        return None
    hist = mask.histogram()
    changed_pixels = hist[255] if len(hist) > 255 else 0
    ratio = changed_pixels / float(w * h)
    if ratio < 0.0015:
        return None
    x0, y0, x1, y1 = bbox
    box = {
        "nx": round(x0 / float(w), 5),
        "ny": round(y0 / float(h), 5),
        "nw": round(max(1, x1 - x0) / float(w), 5),
        "nh": round(max(1, y1 - y0) / float(h), 5),
    }
    return {
        "ratio": round(ratio, 4),
        "box": box,
    }


def compare_pdfs(
    old_path: str | Path,
    new_path: str | Path,
    *,
    old_name: str = "",
    new_name: str = "",
    old_password: str = "",
    new_password: str = "",
    ignore_whitespace: bool = True,
    visual_diff: bool = True,
) -> dict[str, Any]:
    """Compare two PDFs page-by-page using text line diff + optional visual pixel diff."""
    old_p = Path(old_path)
    new_p = Path(new_path)
    old_pages = _extract_doc_pages(old_p, password=old_password, need_images=visual_diff)
    new_pages = _extract_doc_pages(new_p, password=new_password, need_images=visual_diff)

    old_count = len(old_pages)
    new_count = len(new_pages)
    total_pages = max(old_count, new_count)

    pages_out: list[dict[str, Any]] = []
    replaced = 0
    inserted = 0
    deleted = 0
    visual_only = 0
    added_pages = 0
    removed_pages = 0
    pages_changed = 0
    change_seq = 0

    for idx in range(total_pages):
        old_pg = old_pages[idx] if idx < old_count else None
        new_pg = new_pages[idx] if idx < new_count else None
        page_num = idx + 1

        if old_pg is None and new_pg is not None:
            added_pages += 1
            pages_changed += 1
            change_seq += 1
            pages_out.append(
                {
                    "page_number": page_num,
                    "status": "added",
                    "old_page_index": None,
                    "new_page_index": idx,
                    "old_width": 0,
                    "old_height": 0,
                    "new_width": new_pg["width"],
                    "new_height": new_pg["height"],
                    "visual_changed": True,
                    "changes": [
                        {
                            "id": f"chg_{change_seq}",
                            "kind": "insert",
                            "page_number": page_num,
                            "old_text": "",
                            "new_text": f"新版新增第 {page_num} 頁",
                            "old_boxes": [],
                            "new_boxes": [{"nx": 0.02, "ny": 0.02, "nw": 0.96, "nh": 0.96}],
                        }
                    ],
                }
            )
            inserted += 1
            continue

        if new_pg is None and old_pg is not None:
            removed_pages += 1
            pages_changed += 1
            change_seq += 1
            pages_out.append(
                {
                    "page_number": page_num,
                    "status": "removed",
                    "old_page_index": idx,
                    "new_page_index": None,
                    "old_width": old_pg["width"],
                    "old_height": old_pg["height"],
                    "new_width": 0,
                    "new_height": 0,
                    "visual_changed": True,
                    "changes": [
                        {
                            "id": f"chg_{change_seq}",
                            "kind": "delete",
                            "page_number": page_num,
                            "old_text": f"舊版第 {page_num} 頁已於新版刪除",
                            "new_text": "",
                            "old_boxes": [{"nx": 0.02, "ny": 0.02, "nw": 0.96, "nh": 0.96}],
                            "new_boxes": [],
                        }
                    ],
                }
            )
            deleted += 1
            continue

        assert old_pg is not None and new_pg is not None
        old_lines = old_pg["lines"]
        new_lines = new_pg["lines"]
        old_keys = [_norm_key(ln["text"], ignore_whitespace) for ln in old_lines]
        new_keys = [_norm_key(ln["text"], ignore_whitespace) for ln in new_lines]

        matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
        changes: list[dict[str, Any]] = []
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            old_slice = old_lines[i1:i2]
            new_slice = new_lines[j1:j2]
            old_txt = " ".join(ln["text"].strip() for ln in old_slice if ln["text"].strip())
            new_txt = " ".join(ln["text"].strip() for ln in new_slice if ln["text"].strip())
            if not old_txt and not new_txt:
                continue
            change_seq += 1
            if tag == "replace":
                replaced += 1
            elif tag == "insert":
                inserted += 1
            elif tag == "delete":
                deleted += 1
            changes.append(
                {
                    "id": f"chg_{change_seq}",
                    "kind": tag,
                    "page_number": page_num,
                    "old_text": old_txt[:400],
                    "new_text": new_txt[:400],
                    "old_boxes": [_box_of(ln) for ln in old_slice],
                    "new_boxes": [_box_of(ln) for ln in new_slice],
                }
            )

        visual_changed = False
        if visual_diff:
            vdiff = _detect_visual_diff(old_pg["gray"], new_pg["gray"])
            if vdiff is not None:
                visual_changed = True
                if not changes:
                    visual_only += 1
                    change_seq += 1
                    pct = max(0.1, round(vdiff["ratio"] * 100.0, 1))
                    changes.append(
                        {
                            "id": f"chg_{change_seq}",
                            "kind": "visual",
                            "page_number": page_num,
                            "old_text": f"版面／影像差異（約 {pct}% 畫面區域不同）",
                            "new_text": "印章、簽名、圖片或掃描內容有變動",
                            "old_boxes": [vdiff["box"]],
                            "new_boxes": [vdiff["box"]],
                        }
                    )

        size_diff = (
            abs(old_pg["width"] - new_pg["width"]) > 2.0
            or abs(old_pg["height"] - new_pg["height"]) > 2.0
        )
        if size_diff and not changes:
            visual_only += 1
            change_seq += 1
            changes.append(
                {
                    "id": f"chg_{change_seq}",
                    "kind": "visual",
                    "page_number": page_num,
                    "old_text": f"舊版尺寸 {round(old_pg['width'] * 25.4 / 72)} × {round(old_pg['height'] * 25.4 / 72)} mm",
                    "new_text": f"新版尺寸 {round(new_pg['width'] * 25.4 / 72)} × {round(new_pg['height'] * 25.4 / 72)} mm",
                    "old_boxes": [],
                    "new_boxes": [],
                }
            )

        status = "changed" if changes else "same"
        if status != "same":
            pages_changed += 1

        pages_out.append(
            {
                "page_number": page_num,
                "status": status,
                "old_page_index": idx,
                "new_page_index": idx,
                "old_width": old_pg["width"],
                "old_height": old_pg["height"],
                "new_width": new_pg["width"],
                "new_height": new_pg["height"],
                "visual_changed": visual_changed,
                "changes": changes,
            }
        )

    total_changes = replaced + inserted + deleted + visual_only
    return {
        "old_name": old_name or old_p.name,
        "new_name": new_name or new_p.name,
        "old_pages": old_count,
        "new_pages": new_count,
        "total_pages": total_pages,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "total_changes": total_changes,
            "replaced": replaced,
            "inserted": inserted,
            "deleted": deleted,
            "visual_only": visual_only,
            "pages_changed": pages_changed,
            "added_pages": added_pages,
            "removed_pages": removed_pages,
            "identical": total_changes == 0,
        },
        "pages": pages_out,
    }


def build_compare_report_html(result: dict[str, Any]) -> str:
    """Render a self-contained Traditional Chinese HTML comparison report."""
    summary = result.get("summary") or {}
    esc = html.escape
    kind_labels = {
        "replace": ("修改", "#b45309", "#fef3c7"),
        "insert": ("新增", "#047857", "#d1fae5"),
        "delete": ("刪除", "#b91c1c", "#fee2e2"),
        "visual": ("視覺差異", "#1d4ed8", "#dbeafe"),
    }

    rows: list[str] = []
    for pg in result.get("pages") or []:
        for chg in pg.get("changes") or []:
            label, fg, bg = kind_labels.get(chg.get("kind", "replace"), ("變更", "#374151", "#f3f4f6"))
            rows.append(
                f"<tr>"
                f"<td class='num'>第 {int(pg['page_number'])} 頁</td>"
                f"<td><span class='badge' style='color:{fg};background:{bg}'>{esc(label)}</span></td>"
                f"<td class='old'>{esc(chg.get('old_text') or '—')}</td>"
                f"<td class='new'>{esc(chg.get('new_text') or '—')}</td>"
                f"</tr>"
            )

    body_rows = (
        "\n".join(rows)
        if rows
        else "<tr><td colspan='4' class='empty'>兩份 PDF 內容完全一致，未偵測到任何差異。</td></tr>"
    )

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<title>FoldPDF 檔案比對差異報告</title>
<style>
  body {{ font-family: "Microsoft JhengHei", "Noto Sans TC", sans-serif; color: #202124; background: #f5f7fa; margin: 0; padding: 24px; }}
  .card {{ max-width: 980px; margin: 0 auto; background: #fff; border: 1px solid #dce3ec; border-radius: 10px; padding: 24px; }}
  h1 {{ margin: 0 0 6px; font-size: 20px; color: #0b2239; }}
  .meta {{ color: #5f6b7a; font-size: 13px; margin-bottom: 16px; }}
  .stats {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 18px; }}
  .stat {{ background: #f5f7fa; border: 1px solid #dce3ec; border-radius: 8px; padding: 10px 12px; }}
  .stat span {{ display: block; font-size: 12px; color: #5f6b7a; }}
  .stat strong {{ font-size: 18px; color: #00695f; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ border: 1px solid #dce3ec; padding: 8px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f0f4f8; color: #0b2239; }}
  td.num {{ white-space: nowrap; width: 78px; }}
  td.old {{ background: #fff7f7; }}
  td.new {{ background: #f3fcf8; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-weight: 600; font-size: 12px; white-space: nowrap; }}
  .empty {{ text-align: center; color: #047857; font-weight: 600; padding: 20px; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .card {{ border: 0; padding: 0; }} }}
</style>
</head>
<body>
  <div class="card">
    <h1>FoldPDF 檔案比對差異報告</h1>
    <div class="meta">
      舊版：{esc(str(result.get('old_name', '')))}（{int(result.get('old_pages', 0))} 頁） ／
      新版：{esc(str(result.get('new_name', '')))}（{int(result.get('new_pages', 0))} 頁）<br />
      產生時間：{esc(str(result.get('generated_at', '')))}（100% 本機離線比對）
    </div>
    <div class="stats">
      <div class="stat"><span>差異總數</span><strong>{int(summary.get('total_changes', 0))} 處</strong></div>
      <div class="stat"><span>變更頁數</span><strong>{int(summary.get('pages_changed', 0))} / {int(result.get('total_pages', 0))} 頁</strong></div>
      <div class="stat"><span>修改 / 新增 / 刪除</span><strong>{int(summary.get('replaced', 0))} / {int(summary.get('inserted', 0))} / {int(summary.get('deleted', 0))}</strong></div>
      <div class="stat"><span>純視覺差異</span><strong>{int(summary.get('visual_only', 0))} 處</strong></div>
    </div>
    <table>
      <thead>
        <tr><th>頁碼</th><th>類型</th><th>舊版內容</th><th>新版內容</th></tr>
      </thead>
      <tbody>
        {body_rows}
      </tbody>
    </table>
  </div>
</body>
</html>
"""
