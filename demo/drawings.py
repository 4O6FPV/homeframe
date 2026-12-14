"""Jamie's drawings, for the demo house's photos at rest (#240, from #161).

A family photographs its kids' drawings into an album and says whose they
are; the demo does the same with three drawn here, as a child might, so no
picture has to ship with the demo: a house in the sun, the cat, a rainbow.
Each is a sheet of paper (portrait, as most are), so a landscape screen shows
it whole over its own blurred colors.
"""

from __future__ import annotations

import io
import math
import random

from PIL import Image, ImageDraw

#: A sheet of paper, portrait: 3 by 4.
SIZE = (900, 1200)
PAPER = (250, 246, 236)
INK = {
    "red": (220, 60, 50), "orange": (240, 140, 40), "yellow": (250, 205, 40),
    "green": (70, 170, 80), "blue": (60, 120, 215), "purple": (140, 80, 190),
    "brown": (130, 85, 50), "black": (45, 40, 40), "gray": (120, 120, 125),
}


def _crayon(draw: ImageDraw.ImageDraw, points: list[tuple[float, float]], color: str,
            width: int, wobble: random.Random) -> None:
    """A line as a crayon draws it: a little unsteady, gone over twice."""
    for _ in range(2):
        shaky = [(x + wobble.uniform(-4, 4), y + wobble.uniform(-4, 4)) for x, y in points]
        draw.line(shaky, fill=INK[color], width=width, joint="curve")


def _ring(cx: float, cy: float, rx: float, ry: float, steps: int = 40) -> list[tuple[float, float]]:
    return [(cx + rx * math.cos(2 * math.pi * i / steps), cy + ry * math.sin(2 * math.pi * i / steps))
            for i in range(steps + 1)]


def _scribble(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], color: str,
              wobble: random.Random, gap: int = 14) -> None:
    """Coloring in, back and forth, not quite to the lines."""
    left, top, right, bottom = box
    y = top + 6
    while y < bottom - 4:
        _crayon(draw, [(left + 6, y), (right - 6, y + gap / 2)], color, 9, wobble)
        y += gap


def _house(draw: ImageDraw.ImageDraw, wobble: random.Random) -> None:
    _scribble(draw, (0, 1000, 900, 1200), "green", wobble)
    _crayon(draw, _ring(720, 200, 90, 90), "yellow", 14, wobble)
    _scribble(draw, (650, 130, 790, 270), "yellow", wobble, gap=18)
    for n in range(10):
        a = 2 * math.pi * n / 10
        _crayon(draw, [(720 + 115 * math.cos(a), 200 + 115 * math.sin(a)),
                       (720 + 170 * math.cos(a), 200 + 170 * math.sin(a))], "orange", 10, wobble)
    _scribble(draw, (190, 620, 610, 1000), "red", wobble, gap=20)
    _crayon(draw, [(190, 1000), (190, 620), (610, 620), (610, 1000), (190, 1000)], "black", 8, wobble)
    _crayon(draw, [(150, 640), (400, 410), (650, 640), (150, 640)], "brown", 12, wobble)
    _crayon(draw, [(340, 1000), (340, 820), (460, 820), (460, 1000)], "blue", 10, wobble)
    _crayon(draw, [(240, 680), (320, 680), (320, 760), (240, 760), (240, 680)], "blue", 8, wobble)
    _crayon(draw, [(480, 680), (560, 680), (560, 760), (480, 760), (480, 680)], "blue", 8, wobble)
    for x in (120, 300):  # two birds
        _crayon(draw, [(x, 200), (x + 30, 180), (x + 60, 200), (x + 90, 180), (x + 120, 200)],
                "black", 6, wobble)


def _cat(draw: ImageDraw.ImageDraw, wobble: random.Random) -> None:
    _scribble(draw, (0, 980, 900, 1200), "blue", wobble, gap=22)
    _crayon(draw, _ring(450, 760, 230, 200), "orange", 12, wobble)
    _crayon(draw, _ring(450, 430, 170, 150), "orange", 12, wobble)
    _crayon(draw, [(310, 340), (320, 190), (400, 300)], "orange", 12, wobble)
    _crayon(draw, [(500, 300), (580, 190), (590, 340)], "orange", 12, wobble)
    for cx in (390, 510):
        _crayon(draw, _ring(cx, 410, 22, 28, 16), "green", 10, wobble)
    _crayon(draw, [(430, 470), (470, 470), (450, 495), (430, 470)], "red", 8, wobble)
    for dy in (-12, 12):
        _crayon(draw, [(400, 495 + dy), (260, 480 + 2 * dy)], "black", 5, wobble)
        _crayon(draw, [(500, 495 + dy), (640, 480 + 2 * dy)], "black", 5, wobble)
    _crayon(draw, [(670, 820), (780, 700), (800, 560), (760, 500)], "orange", 14, wobble)


def _rainbow(draw: ImageDraw.ImageDraw, wobble: random.Random) -> None:
    for n, color in enumerate(("red", "orange", "yellow", "green", "blue", "purple")):
        radius = 380 - n * 42
        arc = [(450 + radius * math.cos(math.pi + math.pi * i / 30),
                760 + radius * 1.1 * math.sin(math.pi + math.pi * i / 30)) for i in range(31)]
        _crayon(draw, arc, color, 30, wobble)
    for cx in (130, 770):
        for dx, dy, r in ((-50, 0, 60), (30, -30, 70), (90, 10, 55)):
            _crayon(draw, _ring(cx + dx, 790 + dy, r, r * 0.8, 24), "gray", 9, wobble)
    _scribble(draw, (0, 1040, 900, 1200), "green", wobble)
    for x in range(80, 900, 140):  # flowers
        _crayon(draw, [(x, 1040), (x, 960)], "green", 7, wobble)
        _crayon(draw, _ring(x, 945, 20, 20, 12), "purple" if x % 280 else "red", 10, wobble)


DRAWINGS = (("house-in-the-sun", _house), ("our-cat", _cat), ("rainbow", _rainbow))


def drawings(seed: int = 7) -> list[tuple[str, bytes]]:
    """The drawings as PNG files: (file name, bytes). The same every time."""
    out = []
    for n, (name, draw_it) in enumerate(DRAWINGS):
        sheet = Image.new("RGB", SIZE, PAPER)
        draw_it(ImageDraw.Draw(sheet), random.Random(seed + n))
        data = io.BytesIO()
        sheet.save(data, "PNG", optimize=True)
        out.append((f"{name}.png", data.getvalue()))
    return out
