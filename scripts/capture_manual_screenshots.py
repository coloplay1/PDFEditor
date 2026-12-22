"""Capture crisp, annotated real-UI screenshots for the FoldPDF User Manual.

Uses 100% synthetic Traditional Chinese business PDFs (zero real user data) and
live Playwright element bounding boxes so callout badges always align accurately.
"""

from __future__ import annotations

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

from foldpdf.pdf_engine import protect_pdf
from foldpdf.server import FoldPDFServer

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
        ("1. 離線 PDF 辦公軟體授權", "Windows 桌面版 × 50 席（免雲端上傳）", "NT$ 60,000"),
        ("2. 繁中 OCR 與表單導入", "掃描件本機辨識、核准章範本建置", "NT$ 42,000"),
        ("3. 批次處理流程與教育訓練", "浮水印／頁碼／加密範本與 2 小時實作", "NT$ 26,000"),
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

    badge_r = int(17 * scale)
    font = _load_badge_font(int(19 * scale))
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
                    fill=(*color, 18),
                )
            if pos == "top-right":
                cx, cy = rx2 - int(4 * scale), ry1 + int(4 * scale)
            elif pos == "bottom-left":
                cx, cy = rx1 + int(4 * scale), ry2 - int(4 * scale)
            elif pos == "bottom-right":
                cx, cy = rx2 - int(4 * scale), ry2 - int(4 * scale)
            elif pos == "left-center":
                cx, cy = rx1, (ry1 + ry2) // 2
            elif pos == "top-center":
                cx, cy = (rx1 + rx2) // 2, ry1
            else:
                cx, cy = rx1 + int(4 * scale), ry1 + int(4 * scale)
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
                raw1 = tmp_dir / "01.png"
                page.screenshot(path=str(raw1))
                out1 = ASSETS_OUT / "01-home-overview.jpg"
                _annotate_image(
                    raw1,
                    out1,
                    [
                        {"num": 1, "box": _box(page, "#file-button"), "pos": "bottom-left"},
                        {"num": 2, "box": _box(page, ".home-nav"), "pos": "top-right"},
                        {"num": 3, "box": _box(page, "#recent-section"), "pos": "top-right"},
                        {"num": 4, "box": _box(page, "#btn-help"), "pos": "bottom-left"},
                    ],
                    scale=1.5,
                )
                saved.append(out1)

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
                raw2 = tmp_dir / "02.png"
                page.screenshot(path=str(raw2))
                out2 = ASSETS_OUT / "02-reader-workspace.jpg"
                _annotate_image(
                    raw2,
                    out2,
                    [
                        {"num": 1, "box": _box(page, "#edit-rail"), "pos": "bottom-right"},
                        {"num": 2, "box": _box(page, "#left-pane"), "pos": "top-right"},
                        {"num": 3, "box": _box(page, "#zoom-select") or _box(page, "#page-num-input"), "pos": "bottom-left"},
                        {"num": 4, "box": _box(page, "#tool-rail-list"), "pos": "top-left"},
                    ],
                    scale=1.5,
                )
                saved.append(out2)

                # 3. Edit, Annotate, Stamp & Signature
                page.click('#tool-rail-list [data-open-drawer="annotate"]')
                expect(page.locator("#drawer-annotate")).to_be_visible()
                page.click('#edit-rail [data-canvas-tool="text_edit"]')
                page.wait_for_timeout(400)
                raw3 = tmp_dir / "03.png"
                page.screenshot(path=str(raw3))
                out3 = ASSETS_OUT / "03-edit-stamp-sign.jpg"
                _annotate_image(
                    raw3,
                    out3,
                    [
                        {"num": 1, "box": _box(page, '#edit-rail [data-canvas-tool="text_edit"]'), "pos": "top-right"},
                        {"num": 2, "box": _box(page, "#quick-sign"), "pos": "top-right"},
                        {"num": 3, "box": _box(page, "#drawer-annotate"), "pos": "top-left"},
                    ],
                    scale=1.5,
                )
                saved.append(out3)
                page.click('#edit-rail [data-canvas-tool=""]')

                # 4. Security: Ctrl+D Document Metadata & One-Click PII Sanitizer
                page.keyboard.press("Control+d")
                expect(page.locator("#doc-info")).to_be_visible()
                expect(page.locator("#meta-title")).to_have_value("2026 年度企業服務報價單（範例）")
                page.wait_for_timeout(250)
                raw4 = tmp_dir / "04.png"
                page.screenshot(path=str(raw4))
                out4 = ASSETS_OUT / "04-security-pii.jpg"
                _annotate_image(
                    raw4,
                    out4,
                    [
                        {"num": 1, "box": _box(page, "#meta-xmp-badge"), "pos": "top-right"},
                        {"num": 2, "box": _box(page, ".doc-meta-grid"), "pos": "top-left"},
                        {"num": 3, "box": _box(page, "#btn-meta-strip"), "pos": "bottom-left"},
                    ],
                    scale=1.5,
                )
                saved.append(out4)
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
                raw5 = tmp_dir / "05.png"
                page.screenshot(path=str(raw5))
                out5 = ASSETS_OUT / "05-batch-center.jpg"
                _annotate_image(
                    raw5,
                    out5,
                    [
                        {"num": 1, "box": _box(page, "#batch-table-wrap"), "pos": "top-right"},
                        {"num": 2, "box": _box(page, "#batch-sheet"), "pos": "top-left"},
                        {"num": 3, "box": _box(page, ".batch-preset-box"), "pos": "top-left"},
                        {"num": 4, "box": _box(page, "#batch-pipeline-list"), "pos": "bottom-left"},
                    ],
                    scale=1.5,
                )
                saved.append(out5)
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
                raw6 = tmp_dir / "06.png"
                page.screenshot(path=str(raw6))
                out6 = ASSETS_OUT / "06-compare-diff.jpg"
                _annotate_image(
                    raw6,
                    out6,
                    [
                        {"num": 1, "box": _box(page, "#stage-compare"), "pos": "top-left"},
                        {"num": 2, "box": _box(page, "#cmp-diff-list"), "pos": "top-left"},
                        {"num": 3, "box": _box(page, "#btn-cmp-export-report"), "pos": "bottom-left"},
                    ],
                    scale=1.5,
                )
                saved.append(out6)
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
                raw7 = tmp_dir / "07.png"
                page.screenshot(path=str(raw7))
                out7 = ASSETS_OUT / "07-advanced-maintenance.jpg"
                _annotate_image(
                    raw7,
                    out7,
                    [
                        {"num": 1, "box": _box(page, ".adv-stats-grid"), "pos": "top-left"},
                        {"num": 2, "box": _box(page, "#adv-stat-temp"), "pos": "top-right"},
                        {"num": 3, "box": _box(page, "#adv-release-mem"), "pos": "bottom-left"},
                    ],
                    scale=1.5,
                )
                saved.append(out7)

                browser.close()
        finally:
            server.stop()

    for p in saved:
        print(f"Captured {p.relative_to(ROOT)} ({p.stat().st_size / 1024:.1f} KB)")
    return saved


if __name__ == "__main__":
    capture_all()
