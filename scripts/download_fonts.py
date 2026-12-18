"""Download SIL OFL open-source Traditional Chinese TrueType font for portable builds."""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "foldpdf" / "assets" / "fonts"
TARGET = FONT_DIR / "NotoSansTC-Regular.ttf"

# Official SIL OFL 1.1 TrueType font sources (checked in order)
FONT_URLS = [
    "https://github.com/google/fonts/raw/main/ofl/notosanstc/NotoSansTC%5Bwght%5D.ttf",
]


def _verify_reportlab_ttf(font_path: Path) -> bool:
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        pdfmetrics.registerFont(TTFont("_FoldPDF_Verify", str(font_path)))
        return True
    except Exception as exc:
        print(f"Font verification failed for {font_path.name}: {exc}", file=sys.stderr)
        return False


def main() -> int:
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    if TARGET.is_file() and _verify_reportlab_ttf(TARGET):
        print(f"Font already present and verified: {TARGET}")
        return 0

    for url in FONT_URLS:
        try:
            print(f"Downloading SIL OFL font from {url} ...")
            urllib.request.urlretrieve(url, TARGET)
            if _verify_reportlab_ttf(TARGET):
                print(f"Verified TrueType font: {TARGET} ({TARGET.stat().st_size} bytes)")
                return 0
            TARGET.unlink(missing_ok=True)
        except Exception as exc:
            print(f"Download failed ({url}): {exc}", file=sys.stderr)
            TARGET.unlink(missing_ok=True)

    print("Proceeding without bundled font (runtime OS / CID fallback remains active).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
