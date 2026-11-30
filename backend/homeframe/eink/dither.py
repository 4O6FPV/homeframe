"""Grey levels for e-paper: ordered (Bayer) and Floyd–Steinberg dithering, and
the nearest-level quantizer text goes through instead.

An e-paper panel shows 2, 4 or 16 greys. Flat grey fills (a cloud, a panel's
background) are dithered so they read as grey; text and lines are never
dithered — a letter drawn as a speckle pattern is unreadable at arm's length —
so they are quantized to the nearest level, which keeps every edge clean.

Pure Pillow: no numpy, so it runs wherever the server does.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from PIL import Image, ImageChops

Dither = Literal["ordered", "floyd"]
LEVELS = (2, 4, 16)

# The 8x8 Bayer index matrix: thresholds spread so a flat grey becomes an even,
# stable pattern (an e-paper refresh of the same grey gives the same dots).
_BAYER8 = (
    (0, 32, 8, 40, 2, 34, 10, 42),
    (48, 16, 56, 24, 50, 18, 58, 26),
    (12, 44, 4, 36, 14, 46, 6, 38),
    (60, 28, 52, 20, 62, 30, 54, 22),
    (3, 35, 11, 43, 1, 33, 9, 41),
    (51, 19, 59, 27, 49, 17, 57, 25),
    (15, 47, 7, 39, 13, 45, 5, 37),
    (63, 31, 55, 23, 61, 29, 53, 21),
)


def check_levels(levels: int) -> int:
    if levels not in LEVELS:
        raise ValueError(f"levels must be one of {LEVELS}, not {levels}")
    return levels


def grey_values(levels: int) -> list[int]:
    """The 0..255 values a panel with `levels` greys can show, black first."""
    check_levels(levels)
    return [round(i * 255 / (levels - 1)) for i in range(levels)]


@lru_cache(maxsize=8)
def _quantize_lut(levels: int) -> tuple[int, ...]:
    values = grey_values(levels)
    return tuple(min(values, key=lambda v, x=x: (abs(v - x), -v)) for x in range(256))


def quantize_nearest(image: Image.Image, levels: int) -> Image.Image:
    """Each pixel to the nearest grey the panel has: no dithering, crisp edges."""
    return image.convert("L").point(list(_quantize_lut(levels)))


@lru_cache(maxsize=8)
def _threshold_tile(levels: int) -> Image.Image:
    """The Bayer thresholds scaled to one step between greys."""
    step = 255 / (levels - 1)
    tile = Image.new("L", (8, 8))
    tile.putdata([int((_BAYER8[y][x] + 0.5) / 64 * step) for y in range(8) for x in range(8)])
    return tile


def _thresholds(size: tuple[int, int], levels: int) -> Image.Image:
    tile = _threshold_tile(levels)
    width, height = size
    row = Image.new("L", (width + 8, 8))
    for x in range(0, width + 8, 8):
        row.paste(tile, (x, 0))
    full = Image.new("L", (width, height + 8))
    for y in range(0, height + 8, 8):
        full.paste(row, (0, y))
    return full.crop((0, 0, width, height))


def ordered(image: Image.Image, levels: int) -> Image.Image:
    """Ordered (Bayer) dithering to `levels` greys.

    The standard form: level = floor(v / step + t), t the cell's threshold in
    [0, 1). Adding the scaled threshold and flooring is two Pillow operations.
    """
    check_levels(levels)
    grey = image.convert("L")
    step = 255 / (levels - 1)
    values = grey_values(levels)
    lifted = ImageChops.add(grey, _thresholds(grey.size, levels))
    lut = [values[min(levels - 1, int(x // step))] for x in range(256)]
    out = lifted.point(lut)
    # The ends stay exactly themselves: `add` clips at 255, and a threshold of
    # almost a whole step could otherwise lift a black pixel a level, which on
    # a flat black fill would sprinkle it with grey.
    out.paste(0, mask=grey.point(lambda v: 255 if v == 0 else 0))
    out.paste(255, mask=grey.point(lambda v: 255 if v == 255 else 0))
    return out


def floyd_steinberg(image: Image.Image, levels: int) -> Image.Image:
    """Error-diffusion dithering to `levels` greys (Pillow's own Floyd–Steinberg).

    Better for photographs than ordered dithering; worse for flat fills, which
    it turns into drifting worms.
    """
    check_levels(levels)
    grey = image.convert("L")
    if levels == 2:
        return grey.convert("1", dither=Image.Dither.FLOYDSTEINBERG).convert("L")
    palette = Image.new("P", (1, 1))
    flat: list[int] = []
    for value in grey_values(levels):
        flat += [value, value, value]
    palette.putpalette(flat + [0] * (768 - len(flat)))
    reduced = grey.convert("RGB").quantize(
        colors=levels, palette=palette, dither=Image.Dither.FLOYDSTEINBERG
    )
    return reduced.convert("L")


def dither(image: Image.Image, levels: int, method: Dither = "ordered") -> Image.Image:
    return floyd_steinberg(image, levels) if method == "floyd" else ordered(image, levels)
