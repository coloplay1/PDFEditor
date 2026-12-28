"""Pictures for the Microsoft Store page, from the real program with made-up documents.

Partner Center takes PNG from 1366 x 768 to 3840 x 2160 for desktop, up to ten.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from PIL import Image  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402

import capture_manual_screenshots as manual  # noqa: E402
from foldpdf.pdf_engine import merge_files  # noqa: E402
from foldpdf.server import FoldPDFServer  # noqa: E402

OUT = ROOT / "store" / "listing"
SIZE = {"width": 1366, "height": 768}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    with tempfile.TemporaryDirectory(prefix="foldpdf_manual_cap_") as tmp:
        folder = Path(tmp)
        quote, second, form, scan = (folder / f"{n}.pdf" for n in ("企業服務報價單", "企業服務報價單_第2版", "教育訓練報名表", "設備檢查紀錄表"))
        manual._make_sample_quotation_pdf(quote)
        manual._make_sample_quotation_pdf(second, version_label="v2.0", total_text="NT$ 115,000")
        manual._make_sample_form_pdf(form)
        manual._make_sample_scan_pdf(scan)
        os.environ["XDG_CACHE_HOME"] = str(folder / "cache")
        server = FoldPDFServer()
        app = server.app_state
        url = server.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome")
                page = browser.new_context(viewport=SIZE, device_scale_factor=2).new_page()
                page.set_default_timeout(20000)
                loc = page.locator

                def load() -> None:
                    page.goto(url)
                    expect(loc("#splash-overlay")).to_be_hidden(timeout=15000)

                def fresh(*files: Path, fit: str = "#btn-fit-page") -> None:
                    for tab in list(app.tabs):
                        app.close_tab(tab)
                    for file in files:
                        app.open_in_new_tab(file)
                    load()
                    if files:
                        expect(loc('#stage-reader img[alt="第 1 頁預覽"]')).to_be_visible()
                        page.click(fit)
                        page.wait_for_timeout(1200)

                def shoot(name: str) -> None:
                    page.wait_for_function("() => !document.querySelector('#toast-stack > *')", timeout=20000)
                    page.wait_for_timeout(500)
                    page.evaluate(r"""() => {
                        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                        for (let node = walker.nextNode(); node; node = walker.nextNode())
                            if (node.data.includes("foldpdf_manual_cap_"))
                                node.data = node.data.replace(/\S*foldpdf_manual_cap_[^/\\]+[/\\]/g, "D:\\範例文件\\").replaceAll("/", "\\");
                    }""")
                    page.screenshot(path=str(OUT / f"{name}.png"))

                def tool(name: str) -> None:
                    page.click(f'#tool-rail-list [data-open-drawer="{name}"]')
                    page.wait_for_timeout(500)

                sheet = lambda: loc(".page-overlay-layer").first.bounding_box()  # noqa: E731

                def drag(start, end) -> None:
                    b = sheet()
                    page.mouse.move(b["x"] + start[0] * b["width"], b["y"] + start[1] * b["height"])
                    page.mouse.down()
                    page.mouse.move(b["x"] + end[0] * b["width"], b["y"] + end[1] * b["height"], steps=6)
                    page.mouse.up()

                def rail(name: str) -> None:
                    page.click(f'#edit-rail [data-canvas-tool="{name}"]')
                    page.wait_for_timeout(350)

                # 1. Notes on a page, and the icons beside selected words
                fresh(quote, fit="#btn-fit-width")
                rail("rect")
                drag((.77, .205), (.945, .355))
                rail("arrow")
                drag((.72, .115), (.855, .198))
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
                rail("")
                rows = loc(".reader-text > *").evaluate_all(
                    "els => els.map(e => { const b = e.getBoundingClientRect(); return { x: b.x, y: b.y, w: b.width, h: b.height, t: e.textContent } })")
                row = next(b for b in rows if "專案名稱" in b["t"])
                page.mouse.move(row["x"] + 2, row["y"] + row["h"] / 2)
                page.mouse.down()
                page.mouse.move(row["x"] + row["w"] * .98, row["y"] + row["h"] / 2, steps=6)
                page.mouse.up()
                loc("#selection-bar").wait_for()
                shoot("1-標註與選取文字")

                # 2. Merge
                fresh()
                photo = folder / "公司標誌.png"
                Image.open(ROOT / "brand" / "AppIcon.png").convert("RGBA").save(photo)
                app.merge_queue.add_paths([quote, form, photo, scan, second])
                load()
                tool("merge")
                page.click("#btn-merge-open-page")
                loc("#merge-prep-list .merge-card").nth(4).wait_for()
                page.wait_for_timeout(2500)
                shoot("2-合併檔案")
                app.merge_queue.clear()

                # 3. Scans
                fresh(scan)
                tool("scan")
                for box in ("straighten", "edges", "white", "clean"):
                    loc(f"#scan-{box}").check()
                expect(loc("#scan-status")).to_contain_text("清除", timeout=30000)
                expect(loc(".scan-preview").first).to_be_visible()
                page.wait_for_timeout(1500)
                shoot("3-掃描檔修正")

                # 4. Side by side
                fresh(second, quote, fit="#btn-fit-width")
                if loc("#left-pane.collapsed").count() == 0:
                    page.click("#btn-toggle-left")
                page.click("#btn-split-view")
                loc("#split-right-tabs button").first.click()
                right = page.frame_locator("#split-pane-frame")
                expect(right.locator(".reader-page-item").first.locator("img")).to_have_attribute("data-loaded", "1")
                right.locator(".reader-page-item").first.click()
                page.mouse.move(2, 766)
                page.wait_for_timeout(1500)
                shoot("4-左右並排")

                # 5. Pages
                booklet = folder / "專案文件.pdf"
                merge_files([quote, scan, form, second], booklet)
                fresh(booklet)
                page.click("#btn-toggle-organize")
                loc("#organize-grid [data-uid]").nth(7).wait_for()
                page.wait_for_timeout(2000)
                loc("#organize-grid [data-uid]").nth(1).click()
                shoot("5-組織頁面")

                # 6. Permanent redaction
                fresh(quote, fit="#btn-fit-width")
                tool("redact")
                for count, word in enumerate(("NT$ 60,000", "NT$ 42,000", "NT$ 26,000", "NT$ 128,000"), 1):
                    loc("#redact-search-input").fill(word)
                    page.click("#btn-redact-search")
                    expect(loc("#redact-draft-count")).to_have_text(str(count))
                loc("#drawer-redact").evaluate("(e) => { for (let p = e; p; p = p.parentElement) p.scrollTop = 0; }")
                page.wait_for_timeout(1000)
                shoot("6-永久塗黑")

                # 7. Batch
                app.batch_manager.add_paths([quote, second, form])
                load()
                page.click("#file-button")
                page.click("#file-batch")
                expect(loc("#batch-sheet")).to_be_visible()
                page.click('[data-batch-toggle="compress"]')
                page.click('[data-batch-toggle="watermark"]')
                loc("#batch-wm-text").fill("僅供內部核對")
                page.wait_for_timeout(1200)
                shoot("7-批次處理")
                browser.close()
        finally:
            server.stop()
    icon = Image.open(ROOT / "brand" / "AppIcon.png").convert("RGBA")
    icon.resize((300, 300), Image.LANCZOS).save(OUT / "商店圖示-300x300.png")
    for picture in sorted(OUT.glob("*.png")):
        print(picture.name, Image.open(picture).size, f"{picture.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
