"""Build all FoldPDF brand vector (SVG), high-DPI PNG, and multi-size Windows ICO assets.

Single source of truth for geometry and colors (loaded from brand/tokens.json).
Generates:
- brand/Logo.svg
- brand/Logo-light.svg
- brand/Logo-dark.svg
- brand/AppIcon.svg, brand/AppIcon.png, brand/AppIcon.ico (16..256px)
- brand/PDF-FileIcon.svg, brand/PDF-FileIcon.png, brand/PDF-FileIcon.ico (16..256px)
- brand/favicon.ico (16..256px)
- brand/SplashScreen.svg
- brand/GitHub-Banner.svg, brand/GitHub-Banner.png
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BRAND_DIR = ROOT / "brand"
TOKENS = json.loads((BRAND_DIR / "tokens.json").read_text(encoding="utf-8"))

C_PRIMARY = TOKENS["colors"]["primary"]      # #00B8A5 (mint teal)
C_SECONDARY = TOKENS["colors"]["secondary"]  # #00695F (deep peacock green)
C_DARK = TOKENS["colors"]["dark"]            # #0B2239
C_BG = TOKENS["colors"]["background"]        # #F5F7FA
C_TEXT = TOKENS["colors"]["text"]            # #202124
C_WHITE = TOKENS["colors"]["white"]          # #FFFFFF
ICO_SIZES = list(TOKENS["icoSizes"])         # [16, 24, 32, 48, 64, 128, 256]

# Exact isometric geometry on 120x120 coordinate system matching the brand sheet
LEFT_PAGE_PTS = [(14.0, 18.0), (60.0, 44.0), (60.0, 104.0), (14.0, 78.0)]
RIGHT_PAGE_PTS = [(60.0, 44.0), (106.0, 18.0), (106.0, 78.0), (60.0, 104.0)]
# Tapered central fold line (V-aligned with top slopes, tapering cleanly to bottom spine)
CREASE_PTS = [(58.5, 43.15), (60.0, 44.0), (61.5, 43.15), (60.25, 103.85), (59.75, 103.85)]


def _iso_left(u: float, v: float) -> tuple[float, float]:
    """Map local (u, v) in [0,1]^2 onto the isometric left page."""
    return (round(14.0 + 46.0 * u, 2), round(18.0 + 26.0 * u + 60.0 * v, 2))


# White negative-space geometric 'F' strictly parallel to the left page slope
F_LETTER_UV = [
    (0.22, 0.20),
    (0.80, 0.20),
    (0.80, 0.34),
    (0.37, 0.34),
    (0.37, 0.46),
    (0.68, 0.46),
    (0.68, 0.59),
    (0.37, 0.59),
    (0.37, 0.81),
    (0.22, 0.81),
]
F_LETTER_PTS = [_iso_left(u, v) for (u, v) in F_LETTER_UV]


def _hex_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def _svg_pts(pts: Iterable[tuple[float, float]]) -> str:
    return " ".join(f"{x:g},{y:g}" for x, y in pts)


def _svg_mark_group(tx: float = 0.0, ty: float = 0.0, scale: float = 1.0) -> str:
    transform = f' transform="translate({tx:g} {ty:g}) scale({scale:g})"' if (tx or ty or scale != 1.0) else ""
    return (
        f'  <g id="foldpdf-mark"{transform}>\n'
        f'    <polygon points="{_svg_pts(LEFT_PAGE_PTS)}" fill="{C_PRIMARY}"/>\n'
        f'    <polygon points="{_svg_pts(RIGHT_PAGE_PTS)}" fill="{C_SECONDARY}"/>\n'
        f'    <polygon points="{_svg_pts(F_LETTER_PTS)}" fill="{C_WHITE}"/>\n'
        f'    <polygon points="{_svg_pts(CREASE_PTS)}" fill="{C_WHITE}"/>\n'
        f'  </g>'
    )


def _draw_mark_pil(
    draw: ImageDraw.ImageDraw,
    ox: float,
    oy: float,
    scale: float,
) -> None:
    def xf(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
        return [(ox + x * scale, oy + y * scale) for x, y in pts]

    draw.polygon(xf(LEFT_PAGE_PTS), fill=_hex_rgba(C_PRIMARY))
    draw.polygon(xf(RIGHT_PAGE_PTS), fill=_hex_rgba(C_SECONDARY))
    draw.polygon(xf(F_LETTER_PTS), fill=_hex_rgba(C_WHITE))
    draw.polygon(xf(CREASE_PTS), fill=_hex_rgba(C_WHITE))


def _load_bold_font(px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, px)
            except Exception:
                continue
    return ImageFont.load_default()


def build_svgs() -> None:
    # 1. Logo.svg (standalone folded pages icon mark)
    logo_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" width="120" height="120" role="img" aria-label="FoldPDF Logo">\n'
        f'{_svg_mark_group()}\n'
        '</svg>\n'
    )
    (BRAND_DIR / "Logo.svg").write_text(logo_svg, encoding="utf-8")

    # 2. Logo-light.svg (light background horizontal lockup: Fold dark gray, PDF peacock green)
    logo_light_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 120" width="420" height="120" role="img" aria-label="FoldPDF">\n'
        f'{_svg_mark_group(8, 10, 0.84)}\n'
        f'  <text x="122" y="80" font-family="\'Segoe UI Variable Display\', \'Segoe UI\', \'Noto Sans TC\', sans-serif" '
        f'font-size="60" font-weight="700" letter-spacing="-1.2">'
        f'<tspan fill="{C_TEXT}">Fold</tspan><tspan fill="{C_SECONDARY}">PDF</tspan></text>\n'
        '</svg>\n'
    )
    (BRAND_DIR / "Logo-light.svg").write_text(logo_light_svg, encoding="utf-8")

    # 3. Logo-dark.svg (dark background horizontal lockup: Fold white, PDF mint teal)
    logo_dark_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 120" width="420" height="120" role="img" aria-label="FoldPDF">\n'
        f'{_svg_mark_group(8, 10, 0.84)}\n'
        f'  <text x="122" y="80" font-family="\'Segoe UI Variable Display\', \'Segoe UI\', \'Noto Sans TC\', sans-serif" '
        f'font-size="60" font-weight="700" letter-spacing="-1.2">'
        f'<tspan fill="{C_WHITE}">Fold</tspan><tspan fill="{C_PRIMARY}">PDF</tspan></text>\n'
        '</svg>\n'
    )
    (BRAND_DIR / "Logo-dark.svg").write_text(logo_dark_svg, encoding="utf-8")

    # 4. AppIcon.svg (rounded white squircle + subtle border + centered FoldPDF mark)
    app_icon_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" role="img" aria-label="FoldPDF App Icon">\n'
        f'  <rect x="24" y="24" width="464" height="464" rx="104" fill="{C_WHITE}" stroke="#DCE3EC" stroke-width="10"/>\n'
        f'{_svg_mark_group(64, 58, 3.2)}\n'
        '</svg>\n'
    )
    (BRAND_DIR / "AppIcon.svg").write_text(app_icon_svg, encoding="utf-8")

    # 5. PDF-FileIcon.svg (white folded-corner sheet + FoldPDF mark + PDF label)
    pdf_file_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" role="img" aria-label="FoldPDF File Icon">\n'
        '  <defs>\n'
        '    <filter id="docShadow" x="-10%" y="-10%" width="120%" height="120%">\n'
        '      <feDropShadow dx="0" dy="8" stdDeviation="12" flood-color="#0B2239" flood-opacity="0.14"/>\n'
        '    </filter>\n'
        '  </defs>\n'
        f'  <path d="M96 36 H336 L432 132 V456 C432 470 420 482 406 482 H122 C108 482 96 470 96 456 Z" fill="{C_WHITE}" stroke="#DCE3EC" stroke-width="4" filter="url(#docShadow)"/>\n'
        '  <path d="M336 36 V110 C336 122 346 132 358 132 H432 Z" fill="#E3E9F0"/>\n'
        f'{_svg_mark_group(136, 124, 2.0)}\n'
        f'  <text x="256" y="428" text-anchor="middle" font-family="\'Segoe UI Variable Display\', \'Segoe UI\', sans-serif" '
        f'font-size="96" font-weight="800" letter-spacing="2" fill="{C_SECONDARY}">PDF</text>\n'
        '</svg>\n'
    )
    (BRAND_DIR / "PDF-FileIcon.svg").write_text(pdf_file_svg, encoding="utf-8")

    # 6. SplashScreen.svg (clean white Fluent splash card with brand progress bar)
    splash_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 340" width="640" height="340" role="img" aria-label="FoldPDF Splash Screen">\n'
        f'  <rect x="8" y="8" width="624" height="324" rx="16" fill="{C_WHITE}" stroke="#DCE3EC" stroke-width="2"/>\n'
        f'{_svg_mark_group(108, 72, 1.15)}\n'
        f'  <text x="262" y="164" font-family="\'Segoe UI Variable Display\', \'Segoe UI\', \'Noto Sans TC\', sans-serif" '
        f'font-size="76" font-weight="700" letter-spacing="-1.6">'
        f'<tspan fill="{C_TEXT}">Fold</tspan><tspan fill="{C_SECONDARY}">PDF</tspan></text>\n'
        f'  <rect x="56" y="272" width="528" height="10" rx="5" fill="#E6EEF2"/>\n'
        f'  <rect x="56" y="272" width="352" height="10" rx="5" fill="{C_SECONDARY}"/>\n'
        '</svg>\n'
    )
    (BRAND_DIR / "SplashScreen.svg").write_text(splash_svg, encoding="utf-8")

    # 7. GitHub-Banner.svg (1280x420 dark navy + faceted mint/peacock folds on right)
    banner_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 420" width="1280" height="420" role="img" aria-label="FoldPDF GitHub Banner">\n'
        '  <defs>\n'
        '    <clipPath id="bannerClip"><rect width="1280" height="420" rx="24"/></clipPath>\n'
        '  </defs>\n'
        '  <g clip-path="url(#bannerClip)">\n'
        f'    <rect width="1280" height="420" fill="{C_DARK}"/>\n'
        # Right geometric folded paper facets matching the reference banner
        f'    <polygon points="720,420 1280,120 1280,420" fill="#073D4A"/>\n'
        f'    <polygon points="810,420 1070,220 1280,420" fill="{C_SECONDARY}"/>\n'
        f'    <polygon points="940,420 1280,140 1280,310 1090,420" fill="{C_PRIMARY}" opacity="0.72"/>\n'
        f'    <polygon points="1030,420 1280,245 1280,420" fill="{C_SECONDARY}" opacity="0.92"/>\n'
        f'    <polygon points="855,420 1020,258 1110,420" fill="{C_PRIMARY}" opacity="0.45"/>\n'
        f'{_svg_mark_group(112, 118, 1.55)}\n'
        f'    <text x="330" y="238" font-family="\'Segoe UI Variable Display\', \'Segoe UI\', \'Noto Sans TC\', sans-serif" '
        f'font-size="112" font-weight="700" letter-spacing="-2">'
        f'<tspan fill="{C_WHITE}">Fold</tspan><tspan fill="{C_PRIMARY}">PDF</tspan></text>\n'
        '  </g>\n'
        '</svg>\n'
    )
    (BRAND_DIR / "GitHub-Banner.svg").write_text(banner_svg, encoding="utf-8")


def _render_app_icon(size: int) -> Image.Image:
    """Render crisp supersampled AppIcon (White #FFFFFF rounded square + FoldPDF mark)."""
    ss = 4
    w = size * ss
    img = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(w * (24 / 512))
    radius = int(w * (104 / 512))
    border_w = max(2, int(w * (10 / 512)))
    draw.rounded_rectangle(
        [pad, pad, w - pad, w - pad],
        radius=radius,
        fill=_hex_rgba(C_WHITE),
        outline=_hex_rgba("#CBD5E1"),
        width=border_w,
    )

    scale = (w / 512.0) * 3.2
    _draw_mark_pil(draw, ox=w * (64 / 512.0), oy=w * (58 / 512.0), scale=scale)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def _render_pdf_file_icon(size: int) -> Image.Image:
    """Render crisp supersampled PDF-FileIcon (rounded white folded sheet + FoldPDF mark + PDF text)."""
    ss = 4
    w = size * ss
    img = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    s = w / 512.0
    left, top, right, bottom = 92 * s, 32 * s, 428 * s, 480 * s
    fold = 96 * s
    r = int(28 * s)

    # Rounded white document base
    sheet = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sheet)
    sd.rounded_rectangle(
        [left, top, right, bottom],
        radius=r,
        fill=_hex_rgba(C_WHITE),
        outline=_hex_rgba("#CBD5E1"),
        width=max(2, int(4 * s)),
    )
    # Cut out the top-right triangle cleanly along the exact fold diagonal
    mask = Image.new("L", (w, w), 255)
    md = ImageDraw.Draw(mask)
    md.polygon([(right - fold, 0), (w, 0), (w, top + fold), (right, top + fold), (right - fold, top)], fill=0)
    sheet.putalpha(Image.composite(sheet.getchannel("A"), Image.new("L", (w, w), 0), mask))
    img.alpha_composite(sheet)

    draw = ImageDraw.Draw(img)
    # Crisp folded corner flap with subtle inner bevel
    flap_poly = [
        (right - fold, top),
        (right, top + fold),
        (right - fold, top + fold),
    ]
    draw.polygon(flap_poly, fill=_hex_rgba("#DCE4EE"))
    draw.line([(right - fold, top), (right, top + fold)], fill=_hex_rgba("#CBD5E1"), width=max(2, int(3 * s)))

    # FoldPDF mark centered in upper-middle area
    _draw_mark_pil(draw, ox=140 * s, oy=116 * s, scale=1.96 * s)

    # Bold peacock-green 'PDF' text (skip tiny unreadable text at 16px, keep clean mark)
    if size >= 24:
        font = _load_bold_font(max(12, int(92 * s)))
        bbox = draw.textbbox((0, 0), "PDF", font=font)
        tw = bbox[2] - bbox[0]
        tx = (left + right - tw) / 2.0 - bbox[0]
        ty = 344 * s - bbox[1]
        draw.text((tx, ty), "PDF", fill=_hex_rgba(C_SECONDARY), font=font)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def _render_favicon_icon(size: int) -> Image.Image:
    """Render high-contrast FoldPDF favicon (rounded dark badge for crisp browser/tab readability)."""
    return _render_app_icon(size)


def _render_github_banner_png() -> Image.Image:
    """Render 1280x420 high-DPI GitHub Banner PNG."""
    ss = 2
    W, H = 1280 * ss, 420 * ss
    img = Image.new("RGBA", (W, H), _hex_rgba(C_DARK))
    draw = ImageDraw.Draw(img)

    def pt(x: float, y: float) -> tuple[float, float]:
        return (x * ss, y * ss)

    # Geometric folded facets on right half
    draw.polygon([pt(720, 420), pt(1280, 120), pt(1280, 420)], fill=_hex_rgba("#073D4A"))
    draw.polygon([pt(810, 420), pt(1070, 220), pt(1280, 420)], fill=_hex_rgba(C_SECONDARY))
    draw.polygon([pt(940, 420), pt(1280, 140), pt(1280, 310), pt(1090, 420)], fill=_hex_rgba(C_PRIMARY, 185))
    draw.polygon([pt(1030, 420), pt(1280, 245), pt(1280, 420)], fill=_hex_rgba(C_SECONDARY, 235))
    draw.polygon([pt(855, 420), pt(1020, 258), pt(1110, 420)], fill=_hex_rgba(C_PRIMARY, 115))

    _draw_mark_pil(draw, ox=112 * ss, oy=118 * ss, scale=1.55 * ss)

    font = _load_bold_font(int(108 * ss))
    fold_box = draw.textbbox((0, 0), "Fold", font=font)
    fold_w = fold_box[2] - fold_box[0]
    base_x = 328 * ss
    base_y = 148 * ss
    draw.text((base_x, base_y), "Fold", fill=_hex_rgba(C_WHITE), font=font)
    draw.text((base_x + fold_w + 1 * ss, base_y), "PDF", fill=_hex_rgba(C_PRIMARY), font=font)

    return img.resize((1280, 420), Image.Resampling.LANCZOS)


def _save_multi_size_ico(renderer, out_path: Path) -> None:
    """Save a true multi-resolution Windows ICO containing all required sizes (16..256px)."""
    # Render each size individually for crisp pixel alignment at small sizes
    frames = [renderer(sz) for sz in sorted(ICO_SIZES, reverse=True)]
    frames[0].save(
        out_path,
        format="ICO",
        append_images=frames[1:],
    )


def build_rasters_and_icos() -> None:
    # AppIcon.png (512px) & AppIcon.ico (16..256px)
    _render_app_icon(512).save(BRAND_DIR / "AppIcon.png", format="PNG")
    _save_multi_size_ico(_render_app_icon, BRAND_DIR / "AppIcon.ico")

    # PDF-FileIcon.png (512px) & PDF-FileIcon.ico (16..256px)
    _render_pdf_file_icon(512).save(BRAND_DIR / "PDF-FileIcon.png", format="PNG")
    _save_multi_size_ico(_render_pdf_file_icon, BRAND_DIR / "PDF-FileIcon.ico")

    # favicon.ico (16..256px)
    _save_multi_size_ico(_render_favicon_icon, BRAND_DIR / "favicon.ico")

    # GitHub-Banner.png (1280x420)
    _render_github_banner_png().save(BRAND_DIR / "GitHub-Banner.png", format="PNG")


def verify_ico_sizes(ico_path: Path) -> list[int]:
    with Image.open(ico_path) as im:
        sizes = sorted({w for (w, h) in im.ico.sizes()})
    missing = [s for s in ICO_SIZES if s not in sizes]
    if missing:
        raise RuntimeError(f"{ico_path.name} missing ICO sizes: {missing} (got {sizes})")
    return sizes


def main() -> int:
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    build_svgs()
    build_rasters_and_icos()

    for ico_name in ("AppIcon.ico", "PDF-FileIcon.ico", "favicon.ico"):
        sizes = verify_ico_sizes(BRAND_DIR / ico_name)
        print(f"Verified {ico_name}: sizes={sizes}")
    print("All FoldPDF brand assets built successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
