#!/usr/bin/env python3
"""Chip art for slot 18, on metal5: a halftone of the designer's dog and the initials "VN".

    python3 chip_art.py      # writes doc/chip_art_preview.png (what the art looks like)

slot18.py calls art() and paints the returned rectangles. Under a microscope metal5 is the
brightest thing on the die, so metal = light:

  * Dog: art/dog_cutout.png (photo, background cut away; alpha = the dog). One square per
    1.8 um grid cell, its size set by the brightness of the photo there (white fur = big
    square, black fur = small or none, a newspaper halftone). Outline cells get the biggest
    square so the silhouette reads even where the fur is dark.
  * "VN": solid metal5 letters.
  * Fill-block markers for metal3/4/5 (42/5, 46/5, 81/5) cover the art area, so the foundry's
    metal fill does not land between or under the squares and clutter the picture.

Metal5 rules held by construction: square side 0.76 - 1.32 um (min width 0.44, min area
0.5625 um^2 -> side >= 0.75), gap between squares >= 0.48 um (min spacing 0.46), letters
drawn on a 0.5 um grid, no solid metal5 wider than 30 um both ways (MSLOT5.1), all floating
(no net, nothing for LVS to see).
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
DOG = HERE / "art" / "dog_cutout.png"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

PITCH, SMIN, SMAX = 1.8, 0.76, 1.32       # halftone grid and square sizes, um
TGRID = 0.5                                # letter raster, um

# placement in the slot (um): the free strip above the signal channel (y > 212)
DOG_BOX = (984.0, 222.0, 180.0)            # x0, y0, height
TEXT_Y, TEXT_CAP, TEXT_GAP = 272.0, 80.0, 24.0    # letters: bottom, cap height, gap to the dog
BLOCK_Y = (216.0, 406.0)                   # metal5 fill-block marker over the art (y range)
GAMMA = 1.8                                # > 1: darker mid-tones, so the black patches read


def _q(v, g=0.01):
    return round(round(v / g) * g, 3)


def dog(x0, y0, height):
    im = Image.open(DOG).convert("RGBA")
    rows = int(height / PITCH)
    cols = int(round(rows * im.size[0] / im.size[1]))
    small = im.resize((cols, rows), Image.BOX)
    a = np.asarray(small).astype(float) / 255
    inside = a[..., 3] > 0.5
    lum = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    lum = np.where(a[..., 3] > 0, lum / np.maximum(a[..., 3], 1e-3), 0)
    lo, hi = np.percentile(lum[inside], [3, 97])                    # stretch the dog's own range
    lum = np.clip((lum - lo) / (hi - lo), 0, 1) ** GAMMA
    pad = np.pad(inside, 1)
    edge = inside & ~(pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:])
    bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16 + 1 / 32
    cmax, cmin = (SMAX / PITCH) ** 2, (SMIN / PITCH) ** 2
    rects = []
    for r in range(rows):
        for c in range(cols):
            if not inside[r, c]:
                continue
            cov = lum[r, c] * cmax
            if edge[r, c]:
                s = SMAX
            elif cov >= cmin:
                s = min(SMAX, _q(PITCH * cov ** 0.5, 0.02))
            elif cov / cmin > bayer[r % 4, c % 4]:
                s = SMIN
            else:
                continue
            cx = x0 + (c + 0.5) * PITCH
            cy = y0 + (rows - r - 0.5) * PITCH                       # image rows run downwards
            rects.append((_q(cx - s / 2), _q(cy - s / 2), _q(cx + s / 2), _q(cy + s / 2)))
    return rects, (x0, y0, x0 + cols * PITCH, y0 + rows * PITCH)


def text(s, x0, y0, cap):
    font = ImageFont.truetype(FONT, 400)
    l, t, r, b = font.getbbox(s)
    img = Image.new("L", (r - l + 8, b - t + 8), 0)
    ImageDraw.Draw(img).text((4 - l, 4 - t), s, fill=255, font=font)
    ny = int(round(cap / TGRID))
    nx = int(round(img.size[0] * ny / img.size[1]))
    m = np.asarray(img.resize((nx, ny), Image.LANCZOS)) > 127
    from scipy import ndimage as ndi                                  # no 1-pixel (0.5 um) holes or
    k = np.ones((3, 3), bool)                                        # slivers: metal5 next to wide
    m = ndi.binary_opening(ndi.binary_closing(np.pad(m, 2), k), k)[2:-2, 2:-2]   # metal needs 0.6 um
    rects, runs = [], {}                                             # row runs merged downwards
    for r in range(ny):
        y = y0 + (ny - r - 1) * TGRID
        row, c, cur = m[r], 0, {}
        while c < nx:
            if row[c]:
                c1 = c
                while c1 < nx and row[c1]:
                    c1 += 1
                cur[(c, c1)] = runs.pop((c, c1), y + TGRID)          # keep top y of the run
                c = c1
            else:
                c += 1
        for (a, b_), top in runs.items():
            rects.append((x0 + a * TGRID, y + TGRID, x0 + b_ * TGRID, top))
        runs = cur
    for (a, b_), top in runs.items():
        rects.append((x0 + a * TGRID, y0, x0 + b_ * TGRID, top))
    return [tuple(_q(v) for v in rc) for rc in rects], m


def art():
    """metal5 rectangles and the fill-block box, slot coordinates (um)."""
    d, _ = dog(*DOG_BOX)
    t, m = text("VN", 0.0, TEXT_Y, TEXT_CAP)
    dx = DOG_BOX[0] - TEXT_GAP - max(r[2] for r in t)                # right-align the letters to the dog
    t = [(_q(a + dx), b, _q(c + dx), d_) for a, b, c, d_ in t]
    from scipy.ndimage import distance_transform_cdt
    widest = 2 * distance_transform_cdt(np.pad(m, 1), metric="chessboard").max() * TGRID
    assert widest < 30.0, f"letters too wide for MSLOT5.1 ({widest} um)"
    x0 = min(r[0] for r in t) - 15.0
    return d + t, (x0, BLOCK_Y[0], 1206.0, BLOCK_Y[1])


def preview(path=HERE / "doc" / "chip_art_preview.png", scale=4):
    rects, block = art()
    x0, y0, x1, y1 = block
    img = Image.new("RGB", (int((x1 - x0) * scale), int((y1 - y0) * scale)), (28, 34, 46))
    dr = ImageDraw.Draw(img)
    for a, b, c, d in rects:
        dr.rectangle([(a - x0) * scale, (y1 - d) * scale, (c - x0) * scale - 1, (y1 - b) * scale - 1],
                     fill=(236, 226, 200))
    img.save(path)
    return len(rects)


if __name__ == "__main__":
    print(preview(), "rectangles ->", HERE / "doc" / "chip_art_preview.png")
