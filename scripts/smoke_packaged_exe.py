"""End-to-end smoke test against a running packaged FoldPDF.exe instance.

Verifies:
1. /api/health returns ok=true
2. /, /brand/Logo.svg, /favicon.ico serve HTTP 200
3. Opening a multi-page PDF via /api/doc/open works
4. Concurrent /api/doc/page/<uid>/render requests all return valid PNG images
"""

from __future__ import annotations

import base64
import io
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas


def _make_pdf_b64(pages: int = 4) -> str:
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    for i in range(pages):
        c.setFont("Helvetica", 18)
        c.drawString(72, 740, f"Packaged Smoke Test Page {i + 1}")
        if i == 2:
            # One wide header cell and a smaller, vertically merged label.
            c.setFont("Helvetica", 11)
            for y in (700, 660, 620, 540):
                c.line(72, y, 512, y)
            c.line(192, 580, 512, 580)
            for x in (72, 192, 512):
                c.line(x, 540, x, 700)
            c.line(358, 540, 358, 660)
            c.drawString(90, 675, "Group")
            c.drawString(204, 675, "Inventory")
            c.drawString(204, 635, "Item")
            c.drawString(380, 635, "Count")
            c.drawString(90, 575, "Servers")
            c.drawString(204, 595, "VM01")
            c.drawString(204, 554, "VM02")
        c.showPage()
    c.save()
    return base64.b64encode(buf.getvalue()).decode("ascii")


def main() -> int:
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:18945"

    # Wait up to 15s for FoldPDF.exe HTTP server
    ready = False
    for _ in range(30):
        try:
            with urllib.request.urlopen(f"{base}/api/health", timeout=2) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("ok") is True:
                    ready = True
                    break
        except Exception:
            time.sleep(0.5)
    if not ready:
        print("ERROR: FoldPDF.exe /api/health did not become ready in time", file=sys.stderr)
        return 1

    # Verify HTML & extract session token
    with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
        html = resp.read().decode("utf-8")
    m = re.search(r"window\.__FOLDPDF_BOOTSTRAP__\s*=\s*(\{.*?\});", html)
    if not m:
        print("ERROR: bootstrap payload missing from /", file=sys.stderr)
        return 1
    token = json.loads(m.group(1))["token"]

    # Verify brand SVG, favicon, animations & Phase 2/3 editor script
    for asset in ("/brand/Logo.svg", "/favicon.ico", "/brand-tokens.css", "/animations.js", "/editor_tools.js",
                  "/workspace.js", "/file_menu.js", "/scan_fix.js", "/before_view.js", "/crop.js", "/drawn_pages.js", "/object_layout.js", "/split_tool.js", "/reader.js", "/reading_order.js", "/paragraph.js", "/speech.js", "/selection_bar.js", "/merge_page.js", "/batch_preview.js", "/batch_center.js", "/app.js"):
        with urllib.request.urlopen(f"{base}{asset}", timeout=5) as resp:
            if resp.status != 200 or len(resp.read()) == 0:
                print(f"ERROR: failed to serve {asset}", file=sys.stderr)
                return 1

    # Verify offline RapidOCR is bundled in packaged FoldPDF.exe
    info_req = urllib.request.Request(f"{base}/api/info", headers={"X-FoldPDF-Token": token})
    with urllib.request.urlopen(info_req, timeout=5) as resp:
        info_data = json.loads(resp.read().decode("utf-8"))
        if not info_data.get("ocr_available"):
            print("ERROR: RapidOCR is not available inside packaged FoldPDF.exe", file=sys.stderr)
            return 1

    # Verify all 4 bundled SIL OFL fonts + OS system fonts are discovered
    fonts_req = urllib.request.Request(f"{base}/api/fonts", headers={"X-FoldPDF-Token": token})
    with urllib.request.urlopen(fonts_req, timeout=5) as resp:
        fonts_data = json.loads(resp.read().decode("utf-8"))
        builtins = [f for f in fonts_data.get("fonts", []) if f.get("category") == "builtin"]
        systems = [f for f in fonts_data.get("fonts", []) if f.get("category") == "system"]
        if len(builtins) < 4:
            print(f"ERROR: expected 4 bundled OFL fonts, found {len(builtins)}", file=sys.stderr)
            return 1
        if len(systems) < 1:
            print("ERROR: expected OS system fonts to be discovered", file=sys.stderr)
            return 1

    from fontTools.ttLib import TTFont
    for font in builtins:
        req = urllib.request.Request(base + font["web_font_url"], headers={"X-FoldPDF-Token": token})
        with urllib.request.urlopen(req, timeout=15) as resp, TTFont(io.BytesIO(resp.read())) as face:
            assert "fvar" not in face and face["OS/2"].usWeightClass == 400, font["id"]
            assert all(ord(ch) in face.getBestCmap() for ch in "繁體中文"), font["id"]
    print("Verified four packaged Regular 400 fonts.")

    # Open 4-page PDF and concurrently render all pages as PNG
    payload = json.dumps({"filename": "中文測試報告.pdf", "data_base64": _make_pdf_b64(4)}).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/api/doc/open",
        data=payload,
        headers={"Content-Type": "application/json", "X-FoldPDF-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        doc = json.loads(resp.read().decode("utf-8"))["document"]
    uids = [p["uid"] for p in doc["pages"]]
    assert len(uids) == 4

    def _render(uid: str) -> bytes:
        url = f"{base}/api/doc/page/{uid}/render?scale=1.25&token={token}"
        with urllib.request.urlopen(url, timeout=15) as r:
            assert r.status == 200
            return r.read()

    with ThreadPoolExecutor(max_workers=8) as pool:
        pngs = list(pool.map(_render, uids * 2))

    for idx, data in enumerate(pngs):
        if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 500:
            print(f"ERROR: render {idx} returned invalid PNG ({len(data)} bytes)", file=sys.stderr)
            return 1

    # The executable needs python-docx's template and XML data, not just its module.
    from docx import Document
    for mode in ("editable", "layout"):
        payload = json.dumps(dict(job="smoke", revision=doc["revision"], pages="3,1",
                                  mode=mode, ocr=False)).encode()
        req = urllib.request.Request(f"{base}/api/doc/word", data=payload,
                                     headers={"Content-Type": "application/json", "X-FoldPDF-Token": token})
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.load(resp)
        with urllib.request.urlopen(base + result["download_url"], timeout=15) as resp:
            word = Document(io.BytesIO(resp.read()))
        assert len(word.sections) == 2
        if mode == "editable":
            assert word.paragraphs[0].text == "Packaged Smoke Test Page 3"
            assert word.paragraphs[-1].text == "Packaged Smoke Test Page 1"
            assert result["summary"]["merged_cells"] == 2
            grid = word.tables[0]
            assert grid.cell(0, 1)._tc is grid.cell(0, 2)._tc
            assert grid.cell(2, 0)._tc is grid.cell(3, 0)._tc
            assert grid.cell(3, 1).text == "VM02"
        else:
            assert len(word.inline_shapes) == 2
    print("Packaged editable and layout DOCX exports verified.")

    # Black and white needs OpenCV and fax-compressed images, which are only loaded for this tool.
    for mode in ("gray", "bw"):
        for path, body in (("tools/mono", {"mode": mode}), ("doc/undo", {})):
            req = urllib.request.Request(f"{base}/api/{path}", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "X-FoldPDF-Token": token})
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.load(resp)
            if path == "tools/mono":
                assert result["summary"]["pages"] == 4
                assert result["summary"]["drawn_pages"] == (4 if mode == "bw" else 0)
    print("Packaged grayscale and black-and-white conversion verified.")

    for path, body in (("tools/scan_fix", {"straighten": True, "clean": "normal", "angle": 1.5}), ("doc/undo", {})):
        req = urllib.request.Request(f"{base}/api/{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-FoldPDF-Token": token})
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.load(resp)
        if path == "tools/scan_fix":
            assert result["summary"]["straightened"] == 4
    print("Packaged scan correction verified.")

    # Exercise lazy model loading and the embedded character dictionary too.
    from PIL import Image, ImageDraw, ImageFont
    from pathlib import Path
    font_path = Path(__file__).resolve().parents[1] / "foldpdf/assets/fonts/NotoSansTC-Regular.ttf"
    font = ImageFont.truetype(str(font_path), 48)
    image = Image.new("RGB", (460, 110), "white")
    expected = "帳號與聯絡資料"
    ImageDraw.Draw(image).text((32, 76), expected, anchor="ls", fill="#18324a", font=font)
    scan = io.BytesIO()
    c = rl_canvas.Canvas(scan, pagesize=(490, 340))
    c.drawInlineImage(image, 30, 175, 230, 55)
    c.save()
    payload = json.dumps({"filename": "scan.pdf", "new_tab": True,
                          "data_base64": base64.b64encode(scan.getvalue()).decode("ascii")}).encode()
    req = urllib.request.Request(f"{base}/api/doc/open", data=payload,
                                 headers={"Content-Type": "application/json", "X-FoldPDF-Token": token})
    with urllib.request.urlopen(req, timeout=15) as resp:
        uid = json.load(resp)["document"]["pages"][0]["uid"]
    req = urllib.request.Request(f"{base}/api/doc/page/{uid}/text_blocks?ocr=1",
                                 headers={"X-FoldPDF-Token": token})
    with urllib.request.urlopen(req, timeout=90) as resp:
        assert [block["text"] for block in json.load(resp)["blocks"]] == [expected]
    print("Packaged Traditional Chinese OCR verified.")

    # Part of a page as a picture and as text
    with urllib.request.urlopen(urllib.request.Request(f"{base}/api/state", headers={"X-FoldPDF-Token": token}), timeout=15) as resp:
        revision = json.load(resp)["document"]["revision"]
    area = {"uid": uid, "revision": revision, "nx": 0.04, "ny": 0.28, "nw": 0.52, "nh": 0.24, "density": 2}
    for action in ("copy", "text"):
        req = urllib.request.Request(f"{base}/api/doc/page/capture", data=json.dumps({**area, "action": action}).encode(),
                                     headers={"Content-Type": "application/json", "X-FoldPDF-Token": token})
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = resp.read()
        if action == "copy":
            assert Image.open(io.BytesIO(data)).width > 600
        else:
            assert json.loads(data)["text"] == expected
    print("Packaged page capture verified.")

    if sys.platform == "win32":
        # The menu pastes what another program put on the clipboard of Windows.
        import subprocess
        subprocess.run(["powershell", "-NoProfile", "-STA", "-Command",
                        "Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
                        "$b = New-Object System.Drawing.Bitmap 123, 45; "
                        "[System.Windows.Forms.Clipboard]::SetImage($b)"], check=True, timeout=60)
        req = urllib.request.Request(f"{base}/api/clipboard/picture", data=b"{}",
                                     headers={"Content-Type": "application/json", "X-FoldPDF-Token": token})
        with urllib.request.urlopen(req, timeout=15) as resp:
            assert resp.headers["Content-Type"] == "image/png", resp.read()
            assert Image.open(io.BytesIO(resp.read())).size == (123, 45)
        print("Packaged clipboard picture verified.")

    print(
        f"Packaged FoldPDF.exe smoke test passed: {len(builtins)} bundled OFL fonts, "
        f"{len(systems)} OS system fonts, {len(pngs)} concurrent PNG renders verified."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
