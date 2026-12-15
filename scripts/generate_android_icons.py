#!/usr/bin/env python3
"""Generate Android launcher icon assets from the source artwork `logo.png`.

Outputs (under app/android/app/src/main/res):
  - drawable-<density>/ic_launcher_foreground.png  (adaptive foreground, 108dp canvas,
    opaque out to the canvas edge: the artwork's square fills the inner 66dp safe
    zone so MIUI / ColorOS / circle masks never clip the scan pattern, and the
    surplus is edge-extended so the pale background layer never shows as a ring)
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


def _exterior_mask(img: Image.Image) -> Image.Image:
    """Return an L mask (255) of the near-white area connected to the image border."""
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
    return exterior


def cut_out_exterior(img: Image.Image) -> Image.Image:
    """Return RGBA copy where the near-white area outside the rounded square is transparent."""
    rgb = img.convert("RGB")
    exterior = _exterior_mask(rgb)
    # Feather the cut edge slightly so downscaling does not leave a white fringe.
    exterior = exterior.filter(ImageFilter.GaussianBlur(0.8))
    alpha = Image.eval(exterior, lambda v: 255 - v)
    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    return out


def build_full_bleed_art(img: Image.Image) -> Image.Image:
    """Fill the area outside the rounded square by continuing its edge colours.

    The adaptive foreground must be opaque out to the 108dp canvas edge: a
    transparent margin (or the artwork's own rounded corners) exposes the pale
    background layer as a white ring inside launchers such as ColorOS 15.
    The artwork is scaled so that the original square still spans the 66dp safe
    zone, and the surplus border is edge-extended.
    """
    rgb = img.convert("RGB")
    exterior = _exterior_mask(rgb)
    w, h = rgb.size
    src = rgb.load()
    epx = exterior.load()

    # 1) Replace the rounded-corner exterior with the nearest in-row interior colour,
    #    so no white rim survives resampling.
    filled = Image.new("RGB", (w, h))
    fpx = filled.load()
    for y in range(h):
        row = [x for x in range(w) if not epx[x, y]]
        if not row:
            continue
        first, last = row[0], row[-1]
        left = src[first, y]
        right = src[last, y]
        for x in range(w):
            if x < first:
                fpx[x, y] = left
            elif x > last:
                fpx[x, y] = right
            else:
                fpx[x, y] = src[x, y]
    # Rows entirely outside the artwork (the top/bottom few pixels) copy their neighbour.
    last_row = None
    for y in range(h):
        if any(not epx[x, y] for x in range(w)):
            last_row = y
        elif last_row is not None:
            for x in range(w):
                fpx[x, y] = fpx[x, last_row]
    last_row = None
    for y in range(h - 1, -1, -1):
        if any(not epx[x, y] for x in range(w)):
            last_row = y
        elif last_row is not None:
            for x in range(w):
                fpx[x, y] = fpx[x, last_row]

    # 2) Expand the square to the full 108dp canvas by replicating its edge columns
    #    and rows; the central 1024px still maps onto the 66dp safe zone.
    full = round(w * CANVAS_DP / SAFE_DP)
    pad = (full - w) // 2
    out = Image.new("RGB", (full, full))
    out.paste(filled, (pad, pad))
    opx = out.load()
    for y in range(pad, pad + h):
        left = fpx[0, y - pad]
        right = fpx[w - 1, y - pad]
        for x in range(pad):
            opx[x, y] = left
            opx[full - 1 - x, y] = right
    for x in range(full):
        top = opx[x, pad]
        bottom = opx[x, pad + h - 1]
        for y in range(pad):
            opx[x, y] = top
            opx[x, full - 1 - y] = bottom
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

    # Adaptive foreground: the artwork's square fills the 66dp safe zone and the
    # surplus is edge-extended, so the layer is opaque across the whole 108dp canvas.
    full_bleed = build_full_bleed_art(Image.open(src))
    for name, scale in DENSITIES.items():
        canvas_px = round(CANVAS_DP * scale)
        layer = full_bleed.resize((canvas_px, canvas_px), Image.LANCZOS).convert("RGBA")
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
