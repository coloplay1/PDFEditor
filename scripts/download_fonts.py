"""Download all 4 SIL OFL 1.1 open-source Traditional Chinese TrueType fonts for portable builds.

1. Noto Sans TC (思源黑體) - SIL OFL 1.1
2. Noto Serif TC (思源宋體) - SIL OFL 1.1
3. LXGW WenKai TC (霞鶩文楷 — 開源楷體) - SIL OFL 1.1
4. jf-openhuninn 2.1 (粉圓體) - SIL OFL 1.1
"""

from __future__ import annotations

import shutil
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "foldpdf" / "assets" / "fonts"

FONT_TARGETS: list[tuple[str, str, list[str]]] = [
    (
        "NotoSansTC-Regular.ttf",
        "Noto Sans TC",
        [
            "https://github.com/google/fonts/raw/main/ofl/notosanstc/NotoSansTC%5Bwght%5D.ttf",
        ],
    ),
    (
        "NotoSerifTC-Regular.ttf",
        "Noto Serif TC",
        [
            "https://github.com/google/fonts/raw/main/ofl/notoseriftc/NotoSerifTC%5Bwght%5D.ttf",
        ],
    ),
    (
        "LXGWWenKaiTC-Regular.ttf",
        "LXGW WenKai TC",
        [
            "https://github.com/google/fonts/raw/main/ofl/lxgwwenkaitc/LXGWWenKaiTC-Regular.ttf",
        ],
    ),
    (
        "jf-openhuninn-Regular.ttf",
        "jf-openhuninn 2.1",
        [
            "https://github.com/justfont/open-huninn-font/releases/download/v2.1/jf-openhuninn-2.1.ttf",
        ],
    ),
]


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _download_file(url: str, target: Path) -> None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "FoldPDF-Builder/1.0 (+https://github.com/coloplay1/PDFEditor)"},
    )
    tmp_path = target.with_suffix(target.suffix + ".part")
    try:
        with urllib.request.urlopen(req, timeout=90) as resp, open(tmp_path, "wb") as out:
            shutil.copyfileobj(resp, out)
        tmp_path.replace(target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _prepare_regular(path: Path) -> None:
    """Freeze variable outlines at Regular; changing just the filename has no effect."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    tmp = path.with_suffix(".regular.tmp")
    try:
        with TTFont(path) as font:
            if "fvar" in font:
                axes = {a.axisTag: a.defaultValue for a in font["fvar"].axes}
                axes["wght"] = 400
                instantiateVariableFont(font, axes, inplace=True, updateFontNames=True)
                font.save(tmp)
            elif font["OS/2"].usWeightClass != 400:
                raise ValueError("Expected a Regular (400) face")
            else:
                return
        with TTFont(tmp) as check:
            if "fvar" in check or check["OS/2"].usWeightClass != 400:
                raise ValueError("Static Regular font generation failed")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _verify_reportlab_ttf(font_path: Path, idx: int) -> bool:
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        _prepare_regular(font_path)
        pdfmetrics.registerFont(TTFont(f"_FoldPDF_Verify_{idx}", str(font_path)))
        return True
    except Exception as exc:
        print(f"Font verification failed for {font_path.name}: {exc}", file=sys.stderr)
        return False


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = argv if argv is not None else sys.argv[1:]
    strict = "--strict" in args

    FONT_DIR.mkdir(parents=True, exist_ok=True)
    ok_count = 0

    for idx, (filename, label, urls) in enumerate(FONT_TARGETS):
        target = FONT_DIR / filename
        if target.is_file() and _verify_reportlab_ttf(target, idx):
            print(
                f"[OK] Already present & verified: {label} -> {target.name} "
                f"({target.stat().st_size / (1024 * 1024):.1f} MB)"
            )
            ok_count += 1
            continue

        downloaded = False
        # The servers are busy now and then, so each address gets a few tries.
        for url, pause in [(url, pause) for pause in (0, 10, 30, 60) for url in urls]:
            try:
                time.sleep(pause)
                print(f"Downloading {label} from {url} ...")
                _download_file(url, target)
                if _verify_reportlab_ttf(target, idx):
                    print(
                        f"[OK] Verified {label}: {target.name} "
                        f"({target.stat().st_size / (1024 * 1024):.1f} MB)"
                    )
                    ok_count += 1
                    downloaded = True
                    break
                target.unlink(missing_ok=True)
            except Exception as exc:
                print(f"Download failed ({url}): {exc}", file=sys.stderr)
                target.unlink(missing_ok=True)
        if not downloaded:
            print(
                f"[WARN] Could not download {label}; runtime OS / fallback font remains active.",
                file=sys.stderr,
            )

    print(f"Bundled SIL OFL fonts ready: {ok_count}/{len(FONT_TARGETS)}")
    if strict and ok_count < len(FONT_TARGETS):
        print(
            f"[ERROR] Strict mode enabled: expected {len(FONT_TARGETS)} fonts, got {ok_count}.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
