"""Download all 4 SIL OFL 1.1 open-source Traditional Chinese TrueType fonts for portable builds.

1. Noto Sans TC (思源黑體) - SIL OFL 1.1
2. Noto Serif TC (思源宋體) - SIL OFL 1.1
3. LXGW WenKai TC (霞鶩文楷 — 開源楷體) - SIL OFL 1.1
4. jf-openhuninn 2.1 (粉圓體) - SIL OFL 1.1 (fallback: Zen Maru Gothic)
"""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "foldpdf" / "assets" / "fonts"

FONT_TARGETS: list[tuple[str, str, list[str]]] = [
    (
        "NotoSansTC-Regular.ttf",
        "思源黑體 (Noto Sans TC)",
        [
            "https://github.com/google/fonts/raw/main/ofl/notosanstc/NotoSansTC%5Bwght%5D.ttf",
        ],
    ),
    (
        "NotoSerifTC-Regular.ttf",
        "思源宋體 (Noto Serif TC)",
        [
            "https://github.com/google/fonts/raw/main/ofl/notoseriftc/NotoSerifTC%5Bwght%5D.ttf",
        ],
    ),
    (
        "LXGWWenKaiTC-Regular.ttf",
        "霞鶩文楷 (LXGW WenKai TC)",
        [
            "https://github.com/google/fonts/raw/main/ofl/lxgwwenkaitc/LXGWWenKaiTC-Regular.ttf",
        ],
    ),
    (
        "jf-openhuninn-Regular.ttf",
        "粉圓體 (jf-openhuninn 2.1)",
        [
            "https://github.com/justfont/open-huninn-font/releases/download/v2.1/jf-openhuninn-2.1.ttf",
            "https://github.com/google/fonts/raw/main/ofl/zenmarugothic/ZenMaruGothic-Regular.ttf",
        ],
    ),
]


def _verify_reportlab_ttf(font_path: Path, idx: int) -> bool:
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        pdfmetrics.registerFont(TTFont(f"_FoldPDF_Verify_{idx}", str(font_path)))
        return True
    except Exception as exc:
        print(f"Font verification failed for {font_path.name}: {exc}", file=sys.stderr)
        return False


def main() -> int:
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    ok_count = 0

    for idx, (filename, label, urls) in enumerate(FONT_TARGETS):
        target = FONT_DIR / filename
        if target.is_file() and _verify_reportlab_ttf(target, idx):
            print(f"[OK] Already present & verified: {label} -> {target.name} ({target.stat().st_size / (1024 * 1024):.1f} MB)")
            ok_count += 1
            continue

        downloaded = False
        for url in urls:
            try:
                print(f"Downloading {label} from {url} ...")
                urllib.request.urlretrieve(url, target)
                if _verify_reportlab_ttf(target, idx):
                    print(f"[OK] Verified {label}: {target.name} ({target.stat().st_size / (1024 * 1024):.1f} MB)")
                    ok_count += 1
                    downloaded = True
                    break
                target.unlink(missing_ok=True)
            except Exception as exc:
                print(f"Download failed ({url}): {exc}", file=sys.stderr)
                target.unlink(missing_ok=True)
        if not downloaded:
            print(f"[WARN] Could not download {label}; runtime OS / fallback font remains active.", file=sys.stderr)

    print(f"Bundled SIL OFL fonts ready: {ok_count}/{len(FONT_TARGETS)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
