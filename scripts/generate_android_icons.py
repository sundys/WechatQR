#!/usr/bin/env python3
"""Generate Android launcher icon assets from the source artwork `logo.png`.

Outputs (under app/android/app/src/main/res):
  - drawable-<density>/ic_launcher_foreground.png  (adaptive foreground, 108dp canvas,
    artwork confined to the inner 66dp safe zone so MIUI / ColorOS / circle masks
    never clip the scan pattern)
  - mipmap-<density>/ic_launcher.png               (legacy icon, API < 26)
  - mipmap-<density>/ic_launcher_round.png         (legacy round icon, API 25/26)

The adaptive background is a vector gradient in drawable/ic_launcher_background.xml
and the adaptive descriptor lives in mipmap-anydpi-v26/ic_launcher.xml.

Usage: python scripts/generate_android_icons.py [source.png]
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "app" / "android" / "app" / "src" / "main" / "res"
DENSITIES = {
    "mdpi": 1.0,
    "hdpi": 1.5,
    "xhdpi": 2.0,
    "xxhdpi": 3.0,
    "xxxhdpi": 4.0,
}

# Adaptive icon geometry (dp).
CANVAS_DP = 108.0
SAFE_DP = 66.0  # guaranteed-visible circle diameter; keep the scan pattern inside it


def cut_out_exterior(img: Image.Image) -> Image.Image:
    """Return RGBA copy where the near-white area outside the rounded square is transparent."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    px = rgb.load()

    def is_exterior(x: int, y: int) -> bool:
        r, g, b = px[x, y]
        return min(r, g, b) >= 242 and (max(r, g, b) - min(r, g, b)) <= 12

    exterior = Image.new("L", (w, h), 0)
    epx = exterior.load()
    stack = []
    for x in range(w):
        stack.append((x, 0))
        stack.append((x, h - 1))
    for y in range(h):
        stack.append((0, y))
        stack.append((w - 1, y))
    while stack:
        x, y = stack.pop()
        if x < 0 or y < 0 or x >= w or y >= h or epx[x, y]:
            continue
        if not is_exterior(x, y):
            continue
        epx[x, y] = 255
        stack.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))

    # Feather the cut edge slightly so downscaling does not leave a white fringe.
    exterior = exterior.filter(ImageFilter.GaussianBlur(0.8))
    alpha = Image.eval(exterior, lambda v: 255 - v)

    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    return out


def round_crop(img: Image.Image) -> Image.Image:
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, w - 1, h - 1), fill=255)
    out = img.copy()
    alpha = out.getchannel("A")
    from PIL import ImageChops

    out.putalpha(ImageChops.multiply(alpha, mask))
    return out


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "logo.png"
    art = cut_out_exterior(Image.open(src))
    art_round = round_crop(art)

    # Adaptive foreground: 108dp canvas, artwork scaled into the 66dp safe zone.
    for name, scale in DENSITIES.items():
        canvas_px = round(CANVAS_DP * scale)
        art_px = round(SAFE_DP * scale)
        layer = Image.new("RGBA", (canvas_px, canvas_px), (0, 0, 0, 0))
        resized = art.resize((art_px, art_px), Image.LANCZOS)
        offset = (canvas_px - art_px) // 2
        layer.alpha_composite(resized, (offset, offset))
        out = RES / f"drawable-{name}" / "ic_launcher_foreground.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        layer.save(out, optimize=True)
        print("wrote", out.relative_to(ROOT))

        # Legacy square + round launcher icons.
        legacy_px = round(48 * scale)
        legacy = art.resize((legacy_px, legacy_px), Image.LANCZOS)
        out = RES / f"mipmap-{name}" / "ic_launcher.png"
        legacy.save(out, optimize=True)
        print("wrote", out.relative_to(ROOT))

        legacy_round = art_round.resize((legacy_px, legacy_px), Image.LANCZOS)
        out = RES / f"mipmap-{name}" / "ic_launcher_round.png"
        legacy_round.save(out, optimize=True)
        print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
