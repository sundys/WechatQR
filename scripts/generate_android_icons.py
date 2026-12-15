#!/usr/bin/env python3
"""Generate the Android and iOS launcher icon assets from the source artwork `logo.png`.

Outputs (under app/android/app/src/main/res):
  - drawable-<density>/ic_launcher_foreground.png  (adaptive foreground, 108dp canvas,
    opaque out to the canvas edge: the artwork's square fills the inner 66dp safe
    zone so MIUI / ColorOS / circle masks never clip the scan pattern, and the
    surplus is edge-extended so the pale background layer never shows as a ring)
  - mipmap-<density>/ic_launcher.png               (legacy icon, API < 26)
  - mipmap-<density>/ic_launcher_round.png         (legacy round icon, API 25/26)

The adaptive background is a vector gradient in drawable/ic_launcher_background.xml
and the adaptive descriptor lives in mipmap-anydpi-v26/ic_launcher.xml.

Outputs (under app/ios/Runner/Assets.xcassets/AppIcon.appiconset):
  - one opaque RGB PNG per Contents.json entry, composed from the same 72dp visible
    area as the Android adaptive icon so both platforms look alike.

Usage: python scripts/generate_android_icons.py [source.png]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "app" / "android" / "app" / "src" / "main" / "res"
IOS_APPICON = (
    ROOT / "app" / "ios" / "Runner" / "Assets.xcassets" / "AppIcon.appiconset"
)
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


def build_filled_art(img: Image.Image) -> Image.Image:
    """Return the artwork square with everything outside it edge-extended.

    The logo's rounded corners and the soft shadow around them are replaced by
    continuing the adjacent interior colours, so the square is opaque out to its
    edges and no pale rim or rounded corner remains.
    """
    rgb = img.convert("RGB")
    exterior = _exterior_mask(rgb)
    w, h = rgb.size
    src = rgb.load()
    epx = exterior.load()

    # Fill outside the rounded square with its edge colours and flatten the
    # logo's own antialiased rim, so resampling leaves no faint outline.
    band = 12
    reach = 80
    filled = rgb.copy()
    fpx = filled.load()

    def is_pale(c: tuple[int, int, int]) -> bool:
        return min(c) >= 215 and (max(c) - min(c)) <= 30

    def is_strong(c: tuple[int, int, int]) -> bool:
        r, g, b = c
        return (b >= 200 and r <= 100 and b - r > 120) or max(c) < 120

    has_interior = [False] * h
    for y in range(h):
        row = [x for x in range(w) if not epx[x, y]]
        if not row:
            continue
        has_interior[y] = True
        first, last = row[0], row[-1]
        if last - first > 2 * band:
            left = src[first + band, y]
            right = src[last - band, y]
            right_from = last - band
            # Near the bottom-right corner the logo casts a pale shadow outside
            # the wave; continue the wave colour instead of the shadow.
            if is_pale(right):
                for x in range(last - band, max(first + band, last - band - reach), -1):
                    if is_strong(src[x, y]):
                        right = src[x, y]
                        right_from = x + 1
                        break
            for x in range(first + band + 1):
                fpx[x, y] = left
            for x in range(right_from, w):
                fpx[x, y] = right
        else:
            left = src[first, y]
            right = src[last, y]
            for x in range(first + 1):
                fpx[x, y] = left
            for x in range(last, w):
                fpx[x, y] = right
    # The top/bottom rows of the artwork carry the same antialiased rim; flatten
    # the vertical bands where the column has enough interior to sample from.
    for x in range(w):
        col = [y for y in range(h) if not epx[x, y]]
        if not col or col[-1] - col[0] <= 2 * band:
            continue
        top = fpx[x, col[0] + band]
        bottom = fpx[x, col[-1] - band]
        bottom_from = col[-1] - band
        if is_pale(bottom):
            for y in range(col[-1] - band, max(col[0] + band, col[-1] - band - reach), -1):
                if is_strong(fpx[x, y]):
                    bottom = fpx[x, y]
                    bottom_from = y + 1
                    break
        for y in range(col[0] + band + 1):
            fpx[x, y] = top
        for y in range(bottom_from, h):
            fpx[x, y] = bottom
    # Rows entirely outside the artwork (the top/bottom few pixels) copy their neighbour.
    last_row = None
    for y in range(h):
        if has_interior[y]:
            last_row = y
        elif last_row is not None:
            for x in range(w):
                fpx[x, y] = fpx[x, last_row]
    last_row = None
    for y in range(h - 1, -1, -1):
        if has_interior[y]:
            last_row = y
        elif last_row is not None:
            for x in range(w):
                fpx[x, y] = fpx[x, last_row]
    return filled


def expand_to_canvas(filled: Image.Image) -> Image.Image:
    """Expand the filled square to the 108dp adaptive canvas by replicating its edge.

    The artwork square still spans the 66dp safe zone; the surplus border keeps
    the foreground opaque so the background layer never shows as a ring.
    """
    w, h = filled.size
    fpx = filled.load()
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
    source = Image.open(src)
    filled = build_filled_art(source)
    full_bleed = expand_to_canvas(filled)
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

    write_ios_icons(filled)


def write_ios_icons(filled: Image.Image) -> None:
    """Fill the iOS AppIcon set from the edge-extended artwork square.

    iOS applies its own rounded-corner mask to the square icon, so the PNGs are
    opaque RGB with no rounded corners and the artwork's own rounded corners are
    covered by the system mask. The artwork square therefore fills the icon.
    """
    face = filled.convert("RGB")

    contents = json.loads(
        (IOS_APPICON / "Contents.json").read_text(encoding="utf-8")
    )
    written: set[str] = set()
    for entry in contents["images"]:
        filename = entry.get("filename")
        if not filename or filename in written:
            continue
        written.add(filename)
        points = float(entry["size"].split("x")[0])
        scale = float(entry["scale"].rstrip("x"))
        px = round(points * scale)
        out = IOS_APPICON / filename
        face.resize((px, px), Image.LANCZOS).save(out, optimize=True)
        print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
