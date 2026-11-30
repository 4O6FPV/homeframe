"""Make the built-in sample pictures: calm painted landscapes, drawn by code.

    python3 scripts/make_sample_photos.py [OUT_DIR]

A new install has no photos yet, so its resting screens would be plain dark.
These eight scenes (dawn, a lake, dusk over the sea, a night sky, …) fill the
built-in album until the household adds its own. They are drawn here, from
gradients and layered ridgelines, so they belong to the project and carry no
one else's licence or anyone's home (licensing/inventory.toml).

Deterministic: the same script makes the same files. Needs numpy and Pillow
(run it in a python image: `pip install numpy pillow`).
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

W, H = 1920, 1080
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    Path(__file__).resolve().parent.parent / "backend/homeframe/pictures/samples"
)


def hex_rgb(h: str) -> np.ndarray:
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32)


def sky(stops: list[tuple[float, str]]) -> np.ndarray:
    """A vertical gradient through (position 0..1, colour) stops."""
    y = np.linspace(0, 1, H, dtype=np.float32)
    pos = [p for p, _ in stops]
    cols = np.stack([hex_rgb(c) for _, c in stops])
    col = np.stack([np.interp(y, pos, cols[:, k]) for k in range(3)], axis=1)
    return np.repeat(col[:, None, :], W, axis=1)


def glow(img: np.ndarray, cx: float, cy: float, radius: float, colour: str, strength: float) -> None:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt((xx - cx * W) ** 2 + (yy - cy * H) ** 2) / (radius * W)
    a = np.clip(np.exp(-d * d) * strength, 0, 1)[..., None]
    img[:] = img * (1 - a) + hex_rgb(colour) * a


def disc(img: np.ndarray, cx: float, cy: float, r: float, colour: str, alpha: float = 1.0) -> None:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt((xx - cx * W) ** 2 + (yy - cy * H) ** 2) - r * W
    a = (np.clip(0.5 - d / 2.0, 0, 1) * alpha)[..., None]
    img[:] = img * (1 - a) + hex_rgb(colour) * a


def ridge(seed: int, base: float, amp: float, rough: float) -> np.ndarray:
    """A ridgeline's height (fraction of H from the top) for every column."""
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 1, W, dtype=np.float32)
    h = np.full(W, base, dtype=np.float32)
    for octave in range(6):
        f = (octave + 1) ** 1.7 * 1.3
        a = amp / (octave + 1) ** rough
        h += a * np.sin(2 * math.pi * (f * x + rng.random())) * (0.6 + 0.4 * rng.random())
    return h


def layer(img: np.ndarray, top: np.ndarray, colour: str, haze: float = 0.0, haze_colour: str = "#ffffff") -> None:
    """Fill below a ridgeline, soft-edged; with `haze`, lighter towards the
    layer's top (measured from its mean height, so peaks cast no streaks)."""
    yy = np.arange(H, dtype=np.float32)[:, None] / H
    edge = np.clip((yy - top[None, :]) * H / 1.5 + 0.5, 0, 1)
    fill = np.broadcast_to(hex_rgb(colour), (H, W, 3)).copy()
    if haze:
        mean = float(top.mean()) - 0.03
        depth = np.clip((yy - mean) / 0.22, 0, 1)[..., None]
        mist = haze * (1 - depth)
        fill = fill * (1 - mist) + hex_rgb(haze_colour) * mist
    a = edge[..., None]
    img[:] = img * (1 - a) + fill * a


def water(img: np.ndarray, line: float, tint: str, reflect: float = 0.55) -> None:
    """Mirror what is above `line` below it, tinted and darker with distance,
    with a little ripple."""
    top = int(line * H)
    rows = H - top
    above = img[max(0, top - rows):top][::-1].copy()
    if above.shape[0] < rows:
        above = np.concatenate([above, np.repeat(above[-1:], rows - above.shape[0], axis=0)])
    r = np.arange(rows)[:, None]
    ripple = (np.sin(r * 0.9 + np.arange(W)[None, :] * 0.02) * (1 + r / 60)).astype(int)
    idx = np.clip(np.arange(W)[None, :] + ripple, 0, W - 1)
    mirrored = np.take_along_axis(above, np.repeat(idx[..., None], 3, axis=2), axis=1)
    fade = (reflect * (1 - 0.45 * r / rows))[..., None]
    img[top:] = mirrored * fade + hex_rgb(tint) * (1 - fade)


def stars(img: np.ndarray, seed: int, count: int, below: float) -> None:
    rng = np.random.default_rng(seed)
    for _ in range(count):
        x, y = rng.random() * W, rng.random() * below * H
        b = 120 + rng.random() * 135
        r = 0.6 + rng.random() * 0.9
        x0, y0 = int(x), int(y)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                fall = math.exp(-((dx) ** 2 + (dy) ** 2) / (r * r))
                yy, xx = y0 + dy, x0 + dx
                if 0 <= yy < H and 0 <= xx < W:
                    img[yy, xx] = np.maximum(img[yy, xx], b * fall)


def finish(img: np.ndarray, seed: int, name: str) -> None:
    rng = np.random.default_rng(seed)
    img += rng.normal(0, 1.6, img.shape).astype(np.float32)  # grain: no banding on TVs
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")
    out = out.filter(ImageFilter.GaussianBlur(0.6))
    OUT.mkdir(parents=True, exist_ok=True)
    out.save(OUT / f"{name}.jpg", quality=84, optimize=True, progressive=True)
    print("made", OUT / f"{name}.jpg")


def dawn_ridges() -> None:
    img = sky([(0, "#2b3a5c"), (0.45, "#c7837a"), (0.62, "#f2c38c"), (1, "#f6dcae")])
    glow(img, 0.68, 0.56, 0.30, "#ffe2a8", 0.8)
    disc(img, 0.68, 0.56, 0.035, "#fff1cf")
    for i, (base, col, haze) in enumerate([(0.56, "#9d7a8a", 0.7), (0.63, "#6e5a75", 0.5), (0.72, "#45405c", 0.3), (0.84, "#262840", 0.0)]):
        layer(img, ridge(10 + i, base, 0.05 - i * 0.008, 1.2), col, haze, "#f2c38c")
    finish(img, 1, "01-dawn-ridges")


def still_lake() -> None:
    img = sky([(0, "#8fb3c9"), (0.5, "#dfe7e2"), (0.6, "#eef0e6"), (1, "#eef0e6")])
    glow(img, 0.3, 0.45, 0.35, "#ffffff", 0.5)
    layer(img, ridge(21, 0.47, 0.035, 1.1), "#7f9a9b", 0.6, "#e3ebe6")
    layer(img, ridge(22, 0.53, 0.03, 1.3), "#4f6b66", 0.3, "#dfe7e2")
    water(img, 0.6, "#9fb7bb", 0.6)
    finish(img, 2, "02-still-lake")


def dusk_sea() -> None:
    img = sky([(0, "#1d2346"), (0.35, "#5b3a6b"), (0.55, "#d9727a"), (0.64, "#f5b27a"), (1, "#f5b27a")])
    glow(img, 0.42, 0.63, 0.25, "#ffc98a", 0.9)
    disc(img, 0.42, 0.62, 0.05, "#ffd9a0")
    water(img, 0.64, "#241f40", 0.62)
    finish(img, 3, "03-dusk-sea")


def night_hills() -> None:
    img = sky([(0, "#070b1c"), (0.6, "#16224a"), (0.85, "#2c3c6e"), (1, "#2c3c6e")])
    stars(img, 4, 900, 0.75)
    disc(img, 0.78, 0.2, 0.022, "#f3f0e2")
    glow(img, 0.78, 0.2, 0.12, "#8ea2d8", 0.35)
    layer(img, ridge(41, 0.72, 0.04, 1.2), "#141c38", 0.0)
    layer(img, ridge(42, 0.82, 0.03, 1.4), "#0a0f22", 0.0)
    finish(img, 4, "04-night-hills")


def autumn_valley() -> None:
    img = sky([(0, "#7fa6c4"), (0.5, "#e8d6b5"), (1, "#e8d6b5")])
    glow(img, 0.2, 0.3, 0.3, "#fff3d6", 0.5)
    for i, (base, col, haze) in enumerate([(0.5, "#b88a5a", 0.6), (0.6, "#a2603a", 0.4), (0.7, "#7c4a2e", 0.2), (0.82, "#4e3322", 0.0)]):
        layer(img, ridge(50 + i, base, 0.06 - i * 0.01, 1.0), col, haze, "#e8d6b5")
    finish(img, 5, "05-autumn-valley")


def winter_ridge() -> None:
    img = sky([(0, "#a9c1d9"), (0.55, "#e4ecf3"), (1, "#e4ecf3")])
    layer(img, ridge(61, 0.45, 0.09, 0.9), "#d9e2ec", 0.3, "#f4f7fa")
    layer(img, ridge(62, 0.58, 0.06, 1.1), "#b7c6d6", 0.2, "#eef2f6")
    layer(img, ridge(63, 0.74, 0.05, 1.3), "#7d90a6", 0.0)
    layer(img, ridge(64, 0.88, 0.03, 1.5), "#4d5d72", 0.0)
    finish(img, 6, "06-winter-ridge")


def desert_dunes() -> None:
    img = sky([(0, "#4f87b8"), (0.5, "#d9c9a8"), (1, "#d9c9a8")])
    glow(img, 0.8, 0.35, 0.25, "#fff1d0", 0.6)
    for i, (base, col) in enumerate([(0.58, "#d8a66e"), (0.68, "#c98a52"), (0.8, "#b06f3c"), (0.92, "#8c5530")]):
        layer(img, ridge(70 + i, base, 0.035, 2.0), col, 0.25 if i == 0 else 0.0, "#e9d3ad")
    finish(img, 7, "07-desert-dunes")


def aurora() -> None:
    img = sky([(0, "#04101a"), (0.7, "#0b2333"), (1, "#0b2333")])
    stars(img, 8, 600, 0.6)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    x = xx / W
    base = 0.42 + 0.07 * np.sin(x * 2 * math.pi * 1.1 + 0.7) + 0.03 * np.sin(x * 2 * math.pi * 2.7)
    y = yy / H
    # Curtains: brightest at their lower edge, fading upward; fine vertical folds.
    above = np.exp(-np.clip(base - y, 0, None) / 0.16) * (y <= base)
    below = np.exp(-((np.clip(y - base, 0, None) / 0.012) ** 2)) * (y > base)
    folds = 0.78 + 0.22 * np.sin(x * 140 + 6 * np.sin(x * 7)) * np.sin(x * 37 + 1.3)
    a = np.clip((above + below) * folds, 0, 1)[..., None] * 0.55
    img[:] = img * (1 - a) + hex_rgb("#5fe0a8") * a
    top = base - 0.2
    a2 = (np.exp(-(((y - top) / 0.07) ** 2)) * 0.22 * folds)[..., None]
    img[:] = img * (1 - a2) + hex_rgb("#8f6fd8") * a2
    layer(img, ridge(81, 0.74, 0.05, 1.2), "#0a1a22", 0.0)
    water(img, 0.82, "#061620", 0.5)
    finish(img, 8, "08-aurora")


if __name__ == "__main__":
    for make in (dawn_ridges, still_lake, dusk_sea, night_hills, autumn_valley, winter_ridge, desert_dunes, aurora):
        make()
