"""Generate the multi-resolution FoldPDF application icon (ICO + PNG)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "foldpdf" / "assets"
WEB_DIR = ROOT / "foldpdf" / "web"


def draw_foldpdf_icon(size: int = 256) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.08)
    r = int(size * 0.16)

    # Rounded dark-blue background badge
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=r,
        fill=(37, 99, 235, 255),
    )

    # Folded white document silhouette inside
    doc_l = int(size * 0.24)
    doc_t = int(size * 0.20)
    doc_r = int(size * 0.76)
    doc_b = int(size * 0.80)
    fold = int(size * 0.18)

    body_poly = [
        (doc_l, doc_t),
        (doc_r - fold, doc_t),
        (doc_r, doc_t + fold),
        (doc_r, doc_b),
        (doc_l, doc_b),
    ]
    draw.polygon(body_poly, fill=(255, 255, 255, 255))

    # Folded corner triangle (soft sky blue)
    corner_poly = [
        (doc_r - fold, doc_t),
        (doc_r, doc_t + fold),
        (doc_r - fold, doc_t + fold),
    ]
    draw.polygon(corner_poly, fill=(147, 197, 253, 255))

    # Crisp blue document lines representing stacked/folded pages
    line_h = max(4, int(size * 0.055))
    line_l = int(size * 0.32)
    for idx, frac_y in enumerate((0.46, 0.58, 0.70)):
        y = int(size * frac_y)
        right = int(size * (0.68 if idx < 2 else 0.56))
        draw.rounded_rectangle(
            [line_l, y, right, y + line_h],
            radius=line_h // 2,
            fill=(37, 99, 235, 255),
        )

    return img


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    WEB_DIR.mkdir(parents=True, exist_ok=True)

    master = draw_foldpdf_icon(256)
    ico_path = ASSETS_DIR / "foldpdf.ico"
    png_path = WEB_DIR / "favicon.png"

    master.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    master.resize((64, 64), Image.Resampling.LANCZOS).save(png_path, format="PNG")
    print(f"Generated {ico_path} and {png_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
