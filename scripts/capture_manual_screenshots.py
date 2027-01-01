"""Capture crisp, annotated real-UI screenshots for the FoldPDF User Manual.

Uses 100% synthetic Traditional Chinese business PDFs (zero real user data) and
live Playwright element bounding boxes so callout badges always align accurately.
"""

from __future__ import annotations

import base64
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pikepdf
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import expect, sync_playwright
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from foldpdf import win_print
from foldpdf.pdf_engine import protect_pdf
from foldpdf.server import FoldPDFServer

# A picture from the clipboard, as after Win+Shift+S
PASTE = """(data) => {
    const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0)), clip = new DataTransfer();
    clip.items.add(new File([bytes], "shot.png", { type: "image/png" }));
    document.body.dispatchEvent(new ClipboardEvent("paste", { clipboardData: clip, bubbles: true, cancelable: true }));
}"""

ASSETS_OUT = ROOT / "docs" / "assets"
FONT_TC = ROOT / "foldpdf" / "assets" / "fonts" / "NotoSansTC-Regular.ttf"
FONT_BADGE_CANDIDATES = [
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    FONT_TC,
]


def _register_tc_font() -> str:
    name = "ManualNotoTC"
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(name, str(FONT_TC)))
    return name


def _make_sample_scan_pdf(path: Path) -> None:
    """A page as a scanner would deliver it: turned a little and with specks."""
    import random

    from PIL import Image, ImageDraw, ImageFont

    font_path = str(Path(__file__).resolve().parents[1] / "foldpdf/assets/fonts/NotoSansTC-Regular.ttf")
    big, small = ImageFont.truetype(font_path, 44), ImageFont.truetype(font_path, 28)
    image = Image.new("L", (1654, 2339), 249)
    draw = ImageDraw.Draw(image)
    draw.text((600, 170), "設備檢查紀錄表", font=big, fill=25)
    columns, rows = (170, 480, 820, 1150, 1490), 24
    for row in range(rows + 1):
        draw.line((columns[0], 300 + row * 68, columns[-1], 300 + row * 68), fill=50, width=3)
    for x in columns:
        draw.line((x, 300, x, 300 + rows * 68), fill=50, width=3)
    for row in range(rows):
        cells = ("項目", "檢查內容", "數值", "結果") if not row else (f"範例 {row:02d}", "外觀與接點", f"{20 + row * 0.7:.1f}", "正常")
        for x, text in zip(columns, cells):
            draw.text((x + 18, 312 + row * 68), text, font=small, fill=30)
    image = image.rotate(-2.3, Image.Resampling.BICUBIC, fillcolor=249)
    draw, spots = ImageDraw.Draw(image), random.Random(7)
    for _ in range(130):
        x, y = spots.randrange(60, 1590), spots.randrange(60, 2280)
        draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill=30)
    draw.rectangle((0, 0, 26, 2339), fill=22)
    color = image.convert("RGB")
    color.putdata([(v, round(v * 0.96), round(v * 0.82)) for v in image.getdata()])
    color.save(path, resolution=200)


def _make_sample_quotation_pdf(path: Path, *, version_label: str = "v1.0", total_text: str = "NT$ 128,000", extra_line: str = "") -> None:
    font = _register_tc_font()
    c = Canvas(str(path), pagesize=(595.28, 841.89))

    # Page 1: Business Quotation
    c.setFillColor(colors.HexColor("#00695F"))
    c.rect(0, 772, 595.28, 70, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont(font, 20)
    c.drawString(44, 804, "範例科技股份有限公司 — 年度企業服務報價單")
    c.setFont(font, 10)
    c.drawString(44, 785, f"文件編號：DEMO-2026-0815（{version_label}）　　日期：2026 年 12 月 21 日")

    c.setFillColor(colors.HexColor("#1F2937"))
    c.setFont(font, 12)
    c.drawString(44, 738, "客戶名稱：星辰實業股份有限公司（虛構範例）")
    c.drawString(44, 718, "專案名稱：內部文件數位化與 PDF 離線編輯導入方案")
    c.drawString(44, 698, "有效期限：自報價日起 30 個日曆天內有效")

    # Table header
    y = 656
    c.setFillColor(colors.HexColor("#E6F4F1"))
    c.rect(44, y - 6, 507, 26, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#0B2239"))
    c.setFont(font, 11)
    c.drawString(54, y + 3, "項目名稱")
    c.drawString(300, y + 3, "規格與交付內容")
    c.drawRightString(540, y + 3, "金額（未稅）")

    rows = [
        ("1. 離線 PDF 辦公軟體授權", "Windows 桌面版 × 50 席", "NT$ 60,000"),
        ("2. 繁中 OCR 與表單導入", "掃描件本機辨識、核准章範本建置", "NT$ 42,000"),
        ("3. 批次處理流程與教育訓練", "浮水印、頁碼與加密範本實作", "NT$ 26,000"),
    ]
    c.setFont(font, 10.5)
    for idx, (col1, col2, col3) in enumerate(rows):
        ry = y - 34 - idx * 34
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.line(44, ry - 10, 551, ry - 10)
        c.setFillColor(colors.HexColor("#1F2937"))
        c.drawString(54, ry + 2, col1)
        c.setFillColor(colors.HexColor("#475569"))
        c.drawString(300, ry + 2, col2)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.drawRightString(540, ry + 2, col3)

    # Total box
    ty = 485
    c.setFillColor(colors.HexColor("#F8FAFC"))
    c.setStrokeColor(colors.HexColor("#00B8A5"))
    c.setLineWidth(1.2)
    c.roundRect(320, ty, 231, 44, 6, fill=1, stroke=1)
    c.setFillColor(colors.HexColor("#00695F"))
    c.setFont(font, 13)
    c.drawString(336, ty + 16, f"報價總計：{total_text}")

    # Terms
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont(font, 11)
    c.drawString(44, 430, "備註與交付條款：")
    c.setFont(font, 10)
    c.drawString(56, 408, "• 所有文件處理皆於使用者本機電腦離線完成，不需上傳外部伺服器。")
    c.drawString(56, 388, "• 本報價單確認簽署後，預計 5 個工作天內完成環境部署與教育訓練。")
    if extra_line:
        c.setFillColor(colors.HexColor("#00695F"))
        c.drawString(56, 368, extra_line)
    else:
        c.drawString(56, 368, "• 付款條件：驗收完成後 30 日內匯款（開立三聯式統一發票）。")

    # Signature blocks
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.rect(44, 150, 230, 120, fill=0, stroke=1)
    c.rect(321, 150, 230, 120, fill=0, stroke=1)
    c.setFillColor(colors.HexColor("#64748B"))
    c.setFont(font, 10)
    c.drawString(56, 250, "甲方（客戶核准簽章處）")
    c.drawString(333, 250, "乙方（範例科技簽章處）")
    c.showPage()

    # Page 2: Service Scope
    c.setFillColor(colors.HexColor("#0B2239"))
    c.setFont(font, 16)
    c.drawString(44, 780, "附錄一｜導入時程與驗收清單")
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont(font, 11)
    items = [
        "第 1 週：提供安裝版（FoldPDF-Setup.exe）與免安裝綠色版部署測試。",
        "第 2 週：建立各部門常用公司章、批次浮水印範本與壓縮設定。",
        "第 3 週：完成敏感文件塗黑與對外分享前清除個資（Ctrl+D）作業規範。",
        "第 4 週：正式上線與 IT 維護交接（含手動離線更新流程確認）。",
    ]
    for i, text in enumerate(items):
        c.drawString(52, 736 - i * 32, text)
    c.showPage()

    # Page 3: SLA
    c.setFillColor(colors.HexColor("#0B2239"))
    c.setFont(font, 16)
    c.drawString(44, 780, "附錄二｜資安與離線合規聲明")
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont(font, 11)
    c.drawString(52, 736, "1. 軟體執行期間不回傳任何 PDF 內容、檔名或個人資訊至遠端伺服器。")
    c.drawString(52, 704, "2. 支援透過「永久塗黑」徹底移除底層敏感文字與「一鍵清除個資」移除 XMP。")
    c.save()

    # Embed synthetic DocInfo + XMP + Bookmarks for realistic metadata & bookmark screenshots
    with pikepdf.open(str(path), allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Title"] = "2026 年度企業服務報價單（範例）"
        pdf.docinfo["/Author"] = "範例業務部・林小華"
        pdf.docinfo["/Subject"] = "企業離線 PDF 導入報價"
        pdf.docinfo["/Keywords"] = "報價單, 範例, 內部草案"
        pdf.docinfo["/Creator"] = "DemoOffice Writer 2026"
        pdf.docinfo["/Producer"] = "DemoPDF Engine"
        pdf.Root["/Metadata"] = pdf.make_stream(
            b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            b'<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            b'<dc:creator><rdf:Seq><rdf:li>DemoInternalUser</rdf:li></rdf:Seq></dc:creator>'
            b'</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
        )
        with pdf.open_outline() as outline:
            outline.root.append(pikepdf.OutlineItem("一、報價明細與總計", 0))
            outline.root.append(pikepdf.OutlineItem("二、導入時程與驗收清單", 1))
            outline.root.append(pikepdf.OutlineItem("三、資安與離線合規聲明", 2))
        pdf.save(str(path))


def _load_badge_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for cand in FONT_BADGE_CANDIDATES:
        if cand.is_file():
            try:
                return ImageFont.truetype(str(cand), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _annotate_image(
    src_png: Path,
    out_jpg: Path,
    callouts: list[dict],
    *,
    scale: float = 1.0,
) -> None:
    """Draw crisp highlight frames and numbered callout circles onto a screenshot."""
    im = Image.open(src_png).convert("RGBA")
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    badge_r = int(13 * scale)
    font = _load_badge_font(int(15 * scale))
    stroke_w = max(2, int(2.6 * scale))

    badge_positions: list[tuple[int, int, str, tuple[int, int, int]]] = []
    for item in callouts:
        num = str(item["num"])
        box = item.get("box")
        pos = item.get("pos", "top-left")
        color = item.get("color", (220, 38, 38))  # Crisp coral-red callouts contrast well against teal UI
        if box:
            x1 = int(box["x"] * scale)
            y1 = int(box["y"] * scale)
            x2 = int((box["x"] + box["width"]) * scale)
            y2 = int((box["y"] + box["height"]) * scale)
            pad = int(4 * scale)
            rx1 = max(2, min(im.width - 8, x1 - pad))
            ry1 = max(2, min(im.height - 8, y1 - pad))
            rx2 = max(rx1 + 4, min(im.width - 3, x2 + pad))
            ry2 = max(ry1 + 4, min(im.height - 3, y2 + pad))
            if item.get("highlight", True) and rx2 > rx1 + 4 and ry2 > ry1 + 4:
                draw.rounded_rectangle(
                    [rx1, ry1, rx2, ry2],
                    radius=int(8 * scale),
                    outline=(*color, 235),
                    width=stroke_w,
                )
            # Just outside the frame, so that a number never hides the label it points at.
            out = int(badge_r * 0.7)
            if pos == "top-right":
                cx, cy = rx2 + out, ry1 - out
            elif pos == "bottom-left":
                cx, cy = rx1 - out, ry2 + out
            elif pos == "bottom-right":
                cx, cy = rx2 + out, ry2 + out
            elif pos == "left-center":
                cx, cy = rx1 - badge_r, (ry1 + ry2) // 2
            elif pos == "right-center":
                cx, cy = rx2 + badge_r, (ry1 + ry2) // 2
            elif pos == "bottom-center":
                cx, cy = (rx1 + rx2) // 2, ry2 + badge_r
            elif pos == "top-center":
                cx, cy = (rx1 + rx2) // 2, ry1 - badge_r
            else:
                cx, cy = rx1 - out, ry1 - out
        elif "x" in item and "y" in item:
            cx = int(item["x"] * scale)
            cy = int(item["y"] * scale)
        else:
            continue

        cx = max(badge_r + 6, min(im.width - badge_r - 6, cx))
        cy = max(badge_r + 6, min(im.height - badge_r - 6, cy))
        badge_positions.append((cx, cy, num, color))

    for cx, cy, num, color in badge_positions:
        # Drop shadow
        draw.ellipse(
            [cx - badge_r + 2, cy - badge_r + 3, cx + badge_r + 2, cy + badge_r + 3],
            fill=(15, 23, 42, 95),
        )
        # White outer ring + colored fill
        ring = int(3 * scale)
        draw.ellipse(
            [cx - badge_r - ring, cy - badge_r - ring, cx + badge_r + ring, cy + badge_r + ring],
            fill=(255, 255, 255, 255),
        )
        draw.ellipse(
            [cx - badge_r, cy - badge_r, cx + badge_r, cy + badge_r],
            fill=(*color, 255),
        )
        tb = draw.textbbox((0, 0), num, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        draw.text((cx - tw / 2 - tb[0], cy - th / 2 - tb[1]), num, fill=(255, 255, 255, 255), font=font)

    merged = Image.alpha_composite(im, overlay).convert("RGB")
    # Crisp 1360px wide output balances high print clarity with compact single-file HTML size
    if merged.width > 1360:
        new_h = int(merged.height * 1360 / merged.width)
        merged = merged.resize((1360, new_h), Image.Resampling.LANCZOS)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    merged.save(out_jpg, format="JPEG", quality=88, optimize=True)


def _box(page, selector: str) -> dict | None:
    loc = page.locator(selector).first
    try:
        if loc.is_visible():
            return loc.bounding_box()
    except Exception:
        return None
    return None


def _shoot(page, out: Path, callouts: list[dict], *, clip: dict | None = None) -> Path:
    """Photograph the window, or the part of it in clip. The temporary folder of this script is shown as an ordinary example folder."""
    page.evaluate(
        r"""() => {
            const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
            for (let node = walker.nextNode(); node; node = walker.nextNode())
                if (node.data.includes("foldpdf_manual_cap_"))
                    node.data = node.data.replace(/\S*foldpdf_manual_cap_[^/\\]+[/\\]/g, "D:\\範例文件\\").replaceAll("/", "\\");
        }"""
    )
    page.wait_for_function("() => !document.querySelector('#toast-stack > *')", timeout=15000)
    with tempfile.TemporaryDirectory(prefix="foldpdf_manual_shot_") as tmp:
        raw = Path(tmp) / "raw.png"
        page.screenshot(path=str(raw), **({"clip": clip} if clip else {}))
        if clip:
            callouts = [{**c, "box": c["box"] and {**c["box"], "x": c["box"]["x"] - clip["x"], "y": c["box"]["y"] - clip["y"]}} for c in callouts]
        _annotate_image(raw, out, callouts, scale=1.5)
    return out


def capture_all() -> list[Path]:
    ASSETS_OUT.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []

    with tempfile.TemporaryDirectory(prefix="foldpdf_manual_cap_") as tmp:
        tmp_dir = Path(tmp)
        quote_v1 = tmp_dir / "2026年度企業服務報價單.pdf"
        quote_v2 = tmp_dir / "2026年度企業服務報價單_v2.pdf"
        locked_pdf = tmp_dir / "財務報表_加密範例.pdf"
        _make_sample_quotation_pdf(quote_v1, version_label="v1.0", total_text="NT$ 128,000")
        _make_sample_quotation_pdf(
            quote_v2,
            version_label="v2.0",
            total_text="NT$ 115,000",
            extra_line="• 特別優惠：年度續約加贈 1 次線上資安健檢與客製範本協助。",
        )
        protect_pdf(quote_v1, locked_pdf, user_password="demo")

        # Isolated workspace dir so screenshots never expose local user history
        os.environ["XDG_CACHE_HOME"] = str(tmp_dir / "xdg_cache")
        os.environ["LOCALAPPDATA"] = str(tmp_dir / "local_appdata")
        server = FoldPDFServer()
        app = server.app_state
        app.workspace.remember(str(quote_v1))
        app.workspace.remember(str(quote_v2))
        app.workspace.update_recent("pin_path", path=str(quote_v1))
        app.workspace.batch_presets(
            {
                "action": "save",
                "name": "報價單標準流程",
                "suffix": "_對外版",
                "steps": [
                    {"operation": "resize", "options": {"target_size": "a4", "orientation": "auto"}},
                    {"operation": "watermark", "options": {"wm_type": "text", "text": "僅供內部核對", "opacity": 0.25, "angle": 0}},
                    {"operation": "compress", "options": {"level": "balanced"}},
                ],
            }
        )
        app.batch_manager.add_paths([quote_v1, quote_v2, locked_pdf])
        url = server.start()

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome")
                context = browser.new_context(viewport={"width": 1360, "height": 840}, device_scale_factor=1.5)
                page = context.new_page()
                page.set_default_timeout(15000)

                # 1. Home Overview
                page.goto(url)
                expect(page.locator("#splash-overlay")).to_be_hidden(timeout=10000)
                expect(page.locator("#stage-home")).to_be_visible()
                page.wait_for_timeout(350)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "01-home-overview.jpg",
                    [
                        {"num": 1, "box": _box(page, "#file-button"), "pos": "bottom-left"},
                        {"num": 2, "box": _box(page, ".home-nav"), "pos": "right-center"},
                        {"num": 3, "box": _box(page, "#recent-section"), "pos": "bottom-center"},
                        {"num": 4, "box": _box(page, "#btn-help"), "pos": "bottom-left"},
                    ],
                ))

                # 2. Reader Workspace (open sample quotation PDF)
                app.open_in_new_tab(quote_v1)
                page.reload()
                expect(page.locator("#splash-overlay")).to_be_hidden(timeout=10000)
                expect(page.locator('#stage-reader img[alt="第 1 頁預覽"]')).to_be_visible()
                # Expand left sidebar if collapsed so thumbnails & bookmarks are visible
                if page.locator("#left-pane.collapsed").count() > 0:
                    toggle = page.locator("#btn-toggle-left")
                    if toggle.is_visible():
                        toggle.click()
                # Fit whole page cleanly so the entire document page is crisp in frame
                fit_btn = page.locator("#btn-fit-page")
                if fit_btn.is_visible():
                    fit_btn.click()
                page.wait_for_function(
                    """() => {
                        const img = document.querySelector('#stage-reader img[alt="第 1 頁預覽"]');
                        return Boolean(img && img.complete && img.naturalWidth > 200);
                    }""",
                    timeout=10000,
                )
                page.wait_for_timeout(350)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "02-reader-workspace.jpg",
                    [
                        {"num": 1, "box": _box(page, "#edit-rail"), "pos": "bottom-center"},
                        {"num": 2, "box": _box(page, "#left-pane"), "pos": "right-center"},
                        {"num": 3, "box": _box(page, "#zoom-control"), "pos": "bottom-center"},
                        {"num": 4, "box": _box(page, "#tool-rail-list"), "pos": "left-center"},
                    ],
                ))

                # 3. Edit, Annotate, Stamp & Signature
                page.click('#tool-rail-list [data-open-drawer="annotate"]')
                expect(page.locator("#drawer-annotate")).to_be_visible()
                page.click('#edit-rail [data-canvas-tool="text_edit"]')
                page.wait_for_timeout(400)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "03-edit-stamp-sign.jpg",
                    [
                        {"num": 1, "box": _box(page, '#edit-rail [data-canvas-tool="text_edit"]'), "pos": "right-center"},
                        {"num": 2, "box": _box(page, "#quick-sign"), "pos": "right-center"},
                        {"num": 3, "box": _box(page, "#drawer-annotate"), "pos": "left-center"},
                    ],
                ))
                page.click('#edit-rail [data-canvas-tool=""]')

                # 4. Security: Ctrl+D Document Metadata & One-Click PII Sanitizer
                page.keyboard.press("Control+d")
                expect(page.locator("#doc-info")).to_be_visible()
                expect(page.locator("#meta-title")).to_have_value("2026 年度企業服務報價單（範例）")
                page.wait_for_timeout(250)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "04-security-pii.jpg",
                    [
                        {"num": 1, "box": _box(page, "#meta-xmp-badge"), "pos": "right-center"},
                        {"num": 2, "box": _box(page, ".doc-meta-grid"), "pos": "left-center"},
                        {"num": 3, "box": _box(page, "#btn-meta-strip"), "pos": "right-center"},
                    ],
                ))
                page.click('#doc-info form[method="dialog"] button')
                expect(page.locator("#doc-info")).to_be_hidden()

                # 5. Multi-File Batch Processing Center (Accordion + Presets + Live Overlay Preview)
                page.click("#file-button")
                page.click("#file-batch")
                expect(page.locator("#batch-sheet")).to_be_visible()
                page.click('[data-batch-toggle="resize"]')
                page.click('[data-batch-toggle="compress"]')
                page.click('[data-batch-toggle="watermark"]')
                page.locator("#batch-wm-text").fill("僅供內部核對")
                page.wait_for_timeout(450)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "05-batch-center.jpg",
                    [
                        {"num": 1, "box": _box(page, "#batch-table-wrap"), "pos": "right-center"},
                        {"num": 2, "box": _box(page, "#batch-sheet"), "pos": "left-center"},
                        {"num": 3, "box": _box(page, ".batch-preset-box"), "pos": "left-center"},
                        {"num": 4, "box": _box(page, "#batch-pipeline-list"), "pos": "left-center"},
                    ],
                ))
                page.click("#btn-batch-exit")

                # 6. Side-by-Side PDF Comparison
                app.open_in_new_tab(quote_v2)
                page.reload()
                expect(page.locator("#splash-overlay")).to_be_hidden(timeout=10000)
                expect(page.locator('#stage-reader img[alt="第 1 頁預覽"]')).to_be_visible()
                page.click('#tool-rail-list [data-open-drawer="compare"]')
                expect(page.locator("#drawer-compare")).to_be_visible()
                tab_opts = page.locator("#cmp-old-source option").evaluate_all(
                    "els => els.map(e => e.value).filter(v => v && v.startsWith('tab:'))"
                )
                if len(tab_opts) >= 2:
                    page.locator("#cmp-old-source").select_option(tab_opts[0])
                    page.locator("#cmp-new-source").select_option(tab_opts[1])
                    page.click("#btn-run-compare")
                    expect(page.locator("#cmp-summary-card")).to_be_visible(timeout=15000)
                    page.wait_for_timeout(700)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "06-compare-diff.jpg",
                    [
                        {"num": 1, "box": _box(page, "#stage-compare"), "pos": "bottom-center"},
                        {"num": 2, "box": _box(page, "#cmp-diff-list"), "pos": "left-center"},
                        {"num": 3, "box": _box(page, "#btn-cmp-export-report"), "pos": "left-center"},
                    ],
                ))
                if page.locator("#btn-cmp-clear").is_visible():
                    page.click("#btn-cmp-clear")

                # 7. Advanced Performance & Orphan Temp Cleanup Dialog (switch to 即時維護 section)
                page.click("#file-button")
                page.click("#file-advanced")
                expect(page.locator("#advanced-dialog")).to_be_visible()
                maint_btn = page.locator('#advanced-dialog button:has-text("即時維護")').first
                if maint_btn.is_visible():
                    maint_btn.click()
                page.wait_for_timeout(450)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "07-advanced-maintenance.jpg",
                    [
                        {"num": 1, "box": _box(page, ".adv-stats-grid"), "pos": "left-center"},
                        {"num": 2, "box": _box(page, "#adv-stat-temp"), "pos": "right-center"},
                        {"num": 3, "box": _box(page, "#adv-release-mem"), "pos": "right-center"},
                    ],
                ))

                # 8. Two documents side by side, the right one in use
                page.reload()
                expect(page.locator("#splash-overlay")).to_be_hidden(timeout=10000)
                expect(page.locator('#stage-reader img[alt="第 1 頁預覽"]')).to_be_visible()
                if page.locator("#left-pane.collapsed").count() == 0:
                    page.click("#btn-toggle-left")
                page.click("#btn-split-view")
                page.locator("#split-right-tabs button").first.click()
                right = page.frame_locator("#split-pane-frame")
                expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
                right.locator(".reader-page-item").first.click()
                expect(page.locator("#split-pane-host.is-split-focused")).to_be_visible()
                page.mouse.move(2, 838)
                page.wait_for_timeout(700)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "08-split-view.jpg",
                    [
                        {"num": 1, "box": _box(page, ".doc-tab-split-group"), "pos": "right-center"},
                        {"num": 2, "box": _box(page, "#split-left-bar .split-pane-pager"), "pos": "left-center"},
                        {"num": 3, "box": _box(page, "#btn-split-right-close"), "pos": "bottom-center"},
                        {"num": 4, "box": _box(page, "#zoom-control"), "pos": "left-center"},
                        {"num": 5, "box": _box(page, "#split-divider"), "pos": "left-center"},
                        {"num": 6, "box": _box(page, "#btn-split-view"), "pos": "right-center"},
                    ],
                ))
                page.click("#btn-split-view")
                page.click("#btn-split-close")

                # 9. Grayscale and black and white
                page.click('#tool-rail-list [data-open-drawer="mono"]')
                page.locator('input[name="mono-mode"][value="bw"]').check()
                page.click("#btn-run-mono")
                expect(page.locator("#mono-result-box")).to_be_visible(timeout=60000)
                expect(page.locator("#loading-overlay")).to_be_hidden()
                page.click("#btn-fit-page")
                page.wait_for_timeout(1200)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "09-mono.jpg",
                    [
                        {"num": 1, "box": _box(page, "#drawer-mono .mono-choice"), "pos": "left-center"},
                        {"num": 2, "box": _box(page, "#mono-bw-options"), "pos": "left-center"},
                        {"num": 3, "box": _box(page, "#btn-run-mono"), "pos": "left-center"},
                        {"num": 4, "box": _box(page, "#btn-mono-batch"), "pos": "left-center"},
                    ],
                ))

                # 11. A tilted scan with specks, drawn here like every other sample
                scan = tmp_dir / "掃描的檢查紀錄.pdf"
                _make_sample_scan_pdf(scan)
                app.open_in_new_tab(scan)
                page.goto(url)
                expect(page.locator("#splash-overlay")).to_be_hidden(timeout=10000)
                page.click('#tool-rail-list [data-open-drawer="scan"]')
                page.click("#btn-fit-page")
                page.locator("#scan-straighten").check()
                page.locator("#scan-edges").check()
                page.locator("#scan-white").check()
                page.locator("#scan-clean").check()
                expect(page.locator("#scan-status")).to_contain_text("清除", timeout=20000)
                expect(page.locator(".scan-preview").first).to_be_visible()
                page.wait_for_timeout(1000)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "11-scan.jpg",
                    [
                        {"num": 1, "box": _box(page, "#drawer-scan .sub-card >> nth=0"), "pos": "left-center"},
                        {"num": 2, "box": _box(page, "#drawer-scan .sub-card >> nth=3"), "pos": "left-center"},
                        {"num": 3, "box": _box(page, "#scan-status"), "pos": "left-center"},
                        {"num": 4, "box": _box(page, "#btn-run-scan"), "pos": "left-center"},
                    ],
                ))

                # 10. Finished batch of a folder with subfolders, as in the desktop window
                folder = tmp_dir / "客戶報價"
                for year, name in (("2025 年", "星辰實業報價單.pdf"), ("2025 年", "晨光貿易報價單.pdf"), ("2026 年", "海風設計報價單.pdf")):
                    (folder / year).mkdir(parents=True, exist_ok=True)
                    _make_sample_quotation_pdf(folder / year / name)
                app.native_dialogs["open_output_folder"] = lambda: str(tmp_dir)
                app.batch_manager.clear_queue()
                app.batch_manager.add_paths(folder=folder, recursive=True)
                page.goto(url)
                expect(page.locator("#splash-overlay")).to_be_hidden(timeout=10000)
                page.click("#file-button")
                page.click("#file-batch")
                page.click('[data-batch-toggle="mono"]')
                page.click("#btn-batch-run")
                expect(page.locator("#btn-batch-save-folder")).to_be_visible(timeout=60000)
                page.click('[data-batch-mode="result"]')
                page.wait_for_timeout(5000)
                saved.append(_shoot(
                    page,
                    ASSETS_OUT / "10-batch-result.jpg",
                    [
                        {"num": 1, "box": _box(page, ".batch-progress-head > div"), "pos": "right-center"},
                        {"num": 2, "box": _box(page, "#btn-batch-save-folder"), "pos": "bottom-center"},
                        {"num": 3, "box": _box(page, "#batch-table-wrap"), "pos": "right-center"},
                        {"num": 4, "box": _box(page, ".batch-modes"), "pos": "right-center"},
                    ],
                ))

                browser.close()
        finally:
            server.stop()

    saved += capture_details()
    for p in saved:
        print(f"Captured {p.relative_to(ROOT)} ({p.stat().st_size / 1024:.1f} KB)")
    return saved


def _make_sample_form_pdf(path: Path) -> None:
    font = _register_tc_font()
    c = Canvas(str(path), pagesize=(595.28, 841.89))
    c.setFont(font, 20)
    c.drawString(60, 770, "教育訓練報名表（範例）")
    c.setFont(font, 12)
    for y, label in ((700, "姓名"), (650, "部門"), (600, "聯絡分機")):
        c.drawString(60, y, label)
        c.rect(160, y - 8, 300, 24)
        c.acroForm.textfield(name=label, tooltip=label, x=160, y=y - 8, width=300, height=24, borderWidth=1)
    c.drawString(60, 550, "用餐")
    c.rect(160, 545, 18, 18)
    c.acroForm.checkbox(name="需要素食", tooltip="需要素食", x=160, y=545, size=18)
    c.drawString(186, 550, "需要素食")
    c.save()


def capture_details() -> list[Path]:
    """One picture for each tool of the detailed chapters, cut to what the text is about."""
    saved: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="foldpdf_manual_cap_") as tmp:
        tmp_dir = Path(tmp)
        quote, contract, form = tmp_dir / "企業服務報價單.pdf", tmp_dir / "服務合約.pdf", tmp_dir / "教育訓練報名表.pdf"
        _make_sample_quotation_pdf(quote)
        _make_sample_quotation_pdf(contract, version_label="v2.0", total_text="NT$ 115,000")
        _make_sample_form_pdf(form)
        photo = tmp_dir / "現場照片.png"
        Image.new("RGB", (900, 600), (196, 214, 208)).save(photo)
        os.environ["XDG_CACHE_HOME"] = str(tmp_dir / "xdg_cache")
        os.environ["LOCALAPPDATA"] = str(tmp_dir / "local_appdata")
        # The pictures are taken where there is no printer, so one is made up.
        a4 = {"id": 9, "name": "A4", "width": 210, "height": 297}
        win_print.available = lambda: True
        win_print.printers = lambda: {"printers": ["辦公室印表機"], "default": "辦公室印表機"}
        win_print.about = lambda name, before=None: {
            "color": True, "duplex": True, "papers": [a4], "now": {"paper": 9, "copies": 1, "gray": False, "duplex": "off"}}
        server = FoldPDFServer()
        app = server.app_state
        url = server.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome")
                context = browser.new_context(viewport={"width": 1360, "height": 840}, device_scale_factor=1.5)
                page = context.new_page()
                page.set_default_timeout(15000)
                loc, box = page.locator, lambda selector: _box(page, selector)

                def shoot(name: str, callouts: list[dict], clip: dict | None = None) -> None:
                    saved.append(_shoot(page, ASSETS_OUT / f"{name}.jpg", callouts, clip=clip))

                def fresh(*files: Path, native: bool = False) -> None:
                    for tab in list(app.tabs):
                        app.close_tab(tab)
                    app.native_dialogs.clear()
                    if native:
                        app.native_dialogs["open_folder"] = lambda: str(tmp_dir)
                    for file in files:
                        app.open_in_new_tab(file)
                    page.goto(url)
                    expect(loc("#splash-overlay")).to_be_hidden(timeout=10000)
                    if files:
                        expect(loc('#stage-reader img[alt="第 1 頁預覽"]')).to_be_visible()
                        page.click("#btn-fit-page")
                        page.wait_for_timeout(900)

                def tool(name: str) -> None:
                    page.click(f'#tool-rail-list [data-open-drawer="{name}"]')
                    page.wait_for_timeout(400)

                def part(x: float, y: float, width: float, height: float) -> dict:
                    return {"x": x, "y": y, "width": width, "height": height}

                sheet = lambda: loc(".page-overlay-layer").first.bounding_box()

                def drag(start: tuple[float, float], end: tuple[float, float]) -> None:
                    b = sheet()
                    page.mouse.move(b["x"] + start[0] * b["width"], b["y"] + start[1] * b["height"])
                    page.mouse.down()
                    page.mouse.move(b["x"] + end[0] * b["width"], b["y"] + end[1] * b["height"], steps=6)
                    page.mouse.up()

                def rail(name: str) -> None:
                    page.click(f'#edit-rail [data-canvas-tool="{name}"]')
                    page.wait_for_timeout(350)

                # Tools page
                fresh(quote)
                page.click("#tab-tools")
                page.wait_for_timeout(500)
                shoot("12-tools-hub", [
                    {"num": 1, "box": box("#tab-tools"), "pos": "bottom-center"},
                    {"num": 2, "box": box('#tools-hub-grid [data-open-drawer="scan"]'), "pos": "bottom-center"},
                    {"num": 3, "box": box("#btn-customize-rail"), "pos": "left-center"},
                ])

                # Menu of a page
                fresh(quote)
                b = sheet()
                page.mouse.click(b["x"] + b["width"] * .55, b["y"] + b["height"] * .12, button="right")
                page.wait_for_timeout(300)
                loc("#pdf-context-menu .ctx-item", has_text="擷取").click()
                page.wait_for_timeout(150)
                m = box("#pdf-context-menu")
                shoot("13-context-menu", [], clip=part(m["x"] - 190, m["y"] - 40, 640, min(m["height"] + 70, 800 - m["y"] + 40)))

                # The icons beside selected words
                fresh(quote)
                lines = loc(".reader-text > *")
                lines.nth(3).wait_for()
                boxes = [b for b in lines.evaluate_all("els => els.map(e => { const b = e.getBoundingClientRect(); return { x: b.x, y: b.y, w: b.width, h: b.height, n: e.textContent.length } })")
                         if b["n"] > 14 and 150 < b["y"] < 560]
                first = boxes[0]
                page.mouse.move(first["x"] + 2, first["y"] + first["h"] / 2)
                page.mouse.down()
                page.mouse.move(first["x"] + first["w"] * .7, first["y"] + first["h"] / 2, steps=6)
                page.mouse.up()
                loc("#selection-bar").wait_for()
                k = box("#selection-bar")
                shoot("17-marks", [
                    {"num": 1, "box": box("#selection-bar [data-do=copy]"), "pos": "bottom-center"},
                    {"num": 2, "box": box("#selection-bar [data-mark=underline]"), "pos": "bottom-center"},
                    {"num": 3, "box": box("#selection-bar [data-do=speak]"), "pos": "bottom-center"},
                ], clip=part(k["x"] - 230, k["y"] - 90, 640, 200))
                page.keyboard.press("Escape")

                # Reading aloud, with stand-ins for the voices of Windows
                page.keyboard.press("Escape")
                page.evaluate("""() => {
                  speechSynthesis.getVoices = () => [["Yating", "zh-TW"]].map(([name, lang]) =>
                    ({ name: "Microsoft " + name + " - " + lang, lang, localService: true, voiceURI: name }));
                  speechSynthesis.speak = (u) => u.onstart?.({});
                  window.SpeechSynthesisUtterance = function () {};
                }""")
                page.click("#btn-speech")
                page.click("#speech-play")
                loc(".speech-layer i").first.wait_for()
                for _ in range(3):
                    page.click("#speech-next")
                    page.wait_for_timeout(250)
                s = box("#speech-bar")
                shoot("13-speech", [
                    {"num": 1, "box": box("#btn-speech"), "pos": "right-center"},
                    {"num": 2, "box": box("#speech-play"), "pos": "bottom-center"},
                    {"num": 3, "box": box("#speech-scope"), "pos": "bottom-center"},
                    {"num": 4, "box": box(".speech-rate"), "pos": "bottom-center"},
                ], clip=part(s["x"] - 10, 0, s["width"] + 20, s["y"] + 330))
                page.click("#speech-close")

                # Organize
                page.click("#btn-toggle-organize")
                loc("#organize-grid .page-card, #organize-grid [data-uid]").nth(1).wait_for()
                page.keyboard.press("Home")
                page.wait_for_timeout(1500)
                loc("#organize-grid [data-uid]").nth(1).click()
                page.wait_for_timeout(400)
                shoot("14-organize", [
                    {"num": 1, "box": box("#org-zoom-slider"), "pos": "bottom-center"},
                    {"num": 2, "box": box("#org-select-all"), "pos": "bottom-center"},
                    {"num": 3, "box": box("#org-rot-l"), "pos": "bottom-center"},
                    {"num": 4, "box": box("#org-insert-blank"), "pos": "bottom-center"},
                    {"num": 5, "box": box("#org-extract"), "pos": "bottom-center"},
                    {"num": 6, "box": box("#organize-grid [data-uid] >> nth=1"), "pos": "right-center"},
                ], clip=part(0, 0, 1360, 460))

                # Merge
                fresh()
                app.merge_queue.add_paths([quote, contract, photo])
                page.reload()
                expect(loc("#splash-overlay")).to_be_hidden(timeout=10000)
                tool("merge")
                d = box("#right-drawer-view")
                shoot("15-merge", [
                    {"num": 1, "box": box("#btn-merge-add-files"), "pos": "left-center"},
                    {"num": 2, "box": box("#merge-list"), "pos": "left-center"},
                    {"num": 3, "box": box("#merge-image-mode"), "pos": "left-center"},
                    {"num": 4, "box": box("#btn-merge-run"), "pos": "left-center"},
                ], clip=part(d["x"] - 330, 40, 1360 - d["x"] + 330, 720))
                app.merge_queue.add_paths([form])
                page.reload()
                expect(loc("#splash-overlay")).to_be_hidden(timeout=10000)
                tool("merge")
                page.click("#btn-merge-open-page")
                loc("#merge-prep-list .merge-card").nth(1).click()
                page.wait_for_timeout(1500)
                shoot("26-merge-page", [
                    {"num": 1, "box": box("#btn-prep-add-files"), "pos": "bottom-center"},
                    {"num": 2, "box": box("#btn-merge-as-grid"), "pos": "bottom-center"},
                    {"num": 3, "box": box("#merge-prep-list .merge-card >> nth=1"), "pos": "right-center"},
                    {"num": 4, "box": box("#prep-merge-filename"), "pos": "top-center"},
                    {"num": 5, "box": box("#btn-prep-run"), "pos": "bottom-center"},
                ], clip=part(0, 0, 1360, 840))
                app.merge_queue.clear()

                # Split by bookmarks
                page.set_viewport_size({"width": 1360, "height": 930})
                fresh(quote, native=True)
                if loc("#left-pane.collapsed").count():
                    page.click("#btn-toggle-left")
                page.click('#left-pane [data-left-tab="bookmarks"]')
                tool("split")
                loc("#split-mode").get_by_text("依書籤").click()
                expect(loc("#split-plan-files li")).to_have_count(3)
                page.click("#btn-fit-page")
                page.wait_for_timeout(900)
                shoot("16-split", [
                    {"num": 1, "box": box("#bookmark-list"), "pos": "right-center"},
                    {"num": 2, "box": box("#split-task"), "pos": "left-center"},
                    {"num": 3, "box": box("#split-mode"), "pos": "left-center"},
                    {"num": 4, "box": box("#split-plan-files"), "pos": "left-center"},
                    {"num": 5, "box": box("#btn-run-split-files"), "pos": "left-center"},
                ])
                page.click("#btn-toggle-left")
                page.set_viewport_size({"width": 1360, "height": 840})

                # Lines and shapes, with the settings of the chosen one
                fresh(quote)
                page.click("#btn-fit-width")
                page.wait_for_timeout(700)
                rail("highlight")
                drag((.065, .155), (.44, .177))
                rail("rect")
                drag((.78, .205), (.94, .36))
                rail("arrow")
                drag((.52, .165), (.84, .2))
                # Pulled into a curve at the node in the middle
                node, b = box('.shape-grip[data-grip="bend"]'), sheet()
                page.mouse.move(node["x"] + node["width"] / 2, node["y"] + node["height"] / 2)
                page.mouse.down()
                page.mouse.move(b["x"] + .72 * b["width"], b["y"] + .135 * b["height"], steps=4)
                page.mouse.up()
                page.keyboard.press("Escape")
                page.wait_for_timeout(400)
                shoot("17-shapes", [
                    {"num": 1, "box": box('#edit-rail [data-canvas-tool="highlight"]'), "pos": "right-center"},
                    {"num": 2, "box": box("#editor-floating-bar"), "pos": "right-center"},
                    {"num": 3, "box": box('.shape-grip[data-grip="bend"]'), "pos": "top-center"},
                    {"num": 4, "box": box('#edit-rail [data-canvas-tool="eraser"]'), "pos": "right-center"},
                ])

                # Capture
                rail("capture")
                drag((.065, .205), (.945, .36))
                page.wait_for_timeout(400)
                shoot("18-capture", [
                    {"num": 1, "box": box('#edit-rail [data-canvas-tool="capture"]'), "pos": "right-center"},
                    {"num": 2, "box": box(".capture-frame"), "pos": "top-center"},
                    {"num": 3, "box": box("#capture-bar"), "pos": "left-center"},
                ])

                # Find and replace
                fresh(quote)
                page.click("#btn-fit-width")
                page.keyboard.press("Control+h")
                loc("#find-query").fill("報價")
                loc("#replace-value").fill("估價")
                page.wait_for_timeout(1500)
                f = box("#find-query")
                shoot("19-replace", [
                    {"num": 1, "box": box("#find-query"), "pos": "left-center"},
                    {"num": 2, "box": box("#replace-value"), "pos": "top-right"},
                    {"num": 3, "box": box("#replace-one"), "pos": "top-right"},
                ], clip=part(f["x"] - 60, 40, 1360 - f["x"] + 60, 420))

                # Fill in a form
                fresh(form)
                tool("forms")
                loc('#forms-fields-list [data-form-name="姓名"]').fill("林小華（範例）")
                page.wait_for_timeout(600)
                shoot("20-forms", [
                    {"num": 1, "box": box("#forms-fields-list"), "pos": "left-center"},
                    {"num": 2, "box": box("#forms-flatten"), "pos": "left-center"},
                    {"num": 3, "box": box("#btn-apply-forms"), "pos": "left-center"},
                ])

                # Watermark
                fresh(quote)
                tool("watermark")
                loc("#wm-text").fill("僅供內部核對")
                loc("#wm-fontsize").fill("60")
                page.wait_for_timeout(900)
                shoot("21-watermark", [
                    {"num": 1, "box": box("#wm-text"), "pos": "left-center"},
                    {"num": 2, "box": box("#wm-pos-grid"), "pos": "left-center"},
                    {"num": 3, "box": box("#btn-run-watermark"), "pos": "left-center"},
                ])

                # Redaction
                fresh(quote)
                tool("redact")
                loc("#redact-search-input").fill("NT$")
                page.click("#btn-redact-search")
                expect(loc("#redact-draft-count")).not_to_have_text("0")
                page.wait_for_timeout(700)
                shoot("22-redact", [
                    {"num": 1, "box": box("#btn-start-redact-draw"), "pos": "left-center"},
                    {"num": 2, "box": box("#redact-search-input"), "pos": "left-center"},
                    {"num": 3, "box": box("#redact-draft-list"), "pos": "left-center"},
                    {"num": 4, "box": box("#btn-apply-redactions"), "pos": "left-center"},
                ])

                # Export to Word, print, settings
                fresh(quote)
                page.click("#file-button")
                page.click("#file-export")
                page.click("#file-word")
                page.wait_for_timeout(500)
                w = box("#word-dialog")
                shoot("23-word", [
                    {"num": 1, "box": box("#word-scope"), "pos": "left-center"},
                    {"num": 2, "box": box("#word-editable"), "pos": "left-center"},
                    {"num": 3, "box": box("#word-layout"), "pos": "left-center"},
                ], clip=part(w["x"] - 60, w["y"] - 24, w["width"] + 120, w["height"] + 48))
                page.click("#word-cancel")
                page.click("#file-button")
                page.click("#file-print")
                expect(loc("#print-go")).to_be_enabled()
                page.wait_for_timeout(600)
                w = box("#print-dialog")
                shoot("24-print", [
                    {"num": 1, "box": box("#print-printer"), "pos": "left-center"},
                    {"num": 2, "box": box("#print-scope"), "pos": "left-center"},
                    {"num": 3, "box": box("#print-layout"), "pos": "left-center"},
                    {"num": 4, "box": box("#print-sheet"), "pos": "left-center"},
                    {"num": 5, "box": box("#print-marks-row"), "pos": "left-center"},
                    {"num": 6, "box": box("#print-system"), "pos": "left-center"},
                ], clip=part(max(0, w["x"] - 30), max(0, w["y"] - 20), min(1360, w["width"] + 60), min(840 - max(0, w["y"] - 20), w["height"] + 40)))
                page.click("#print-cancel")

                # Several objects of a page
                fresh()
                page.click("#btn-new-tab")
                expect(loc(".doc-tab[data-tab-id]")).to_have_count(1)
                page.click("#btn-fit-page")
                page.wait_for_timeout(900)
                for color in ((196, 214, 208), (214, 204, 190)):
                    Image.new("RGB", (420, 170), color).save(photo)
                    page.evaluate(PASTE, base64.b64encode(photo.read_bytes()).decode())
                    page.wait_for_timeout(500)
                page.click('#edit-rail [data-canvas-tool="rect"]')
                drag((0.2, 0.55), (0.5, 0.63))
                page.keyboard.press("Escape")
                page.keyboard.press("Control+a")
                page.wait_for_timeout(400)
                b = sheet()
                shoot("26-several", [
                    {"num": 1, "box": box(".object-align"), "pos": "top-left"},
                    {"num": 2, "box": box("[data-object=layers]"), "pos": "top-left"},
                    {"num": 3, "box": box("[data-object=copy]"), "pos": "top-left"},
                ], clip=part(b["x"] - 40, b["y"], b["width"] + 80, 840 - b["y"] - 20))

                page.click("#btn-customize-rail")
                page.wait_for_timeout(400)
                w = box("#tools-dialog")
                shoot("25-customize", [], clip=part(w["x"] - 30, w["y"] - 20, w["width"] + 60, min(w["height"] + 40, 840 - w["y"] + 20)))
                browser.close()
        finally:
            server.stop()
    return saved


if __name__ == "__main__":
    capture_all()
