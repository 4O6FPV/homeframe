"""Drawing a `Face` for an e-paper panel, at its own resolution and grays.

Two layers, so text stays crisp while fills look gray:

  art   flat grays — a cloud, a note's background — dithered to the panel's
        levels (eink/dither.py), so a 1-bit panel shows them as a dot pattern;
  ink   text, lines and outlines, with a coverage mask; quantized to the
        nearest level and laid over the art, never dithered.

On a 1-bit panel the ink is drawn without anti-aliasing (FreeType's hinted
mono glyphs), the sharpest text that panel can show; on 4 or 16 grays it is
anti-aliased and its edges land on the panel's own grays.

Right to left: a house whose language is written right to left (Arabic) gets
the same layouts mirrored. The canvas flips every x it is given, so the day
and date sit on the right, the weather on the left, a state's value before
its label; text is anchored at its other edge, never mirrored itself. The
weather icons and the clock are drawn the right way round. Text in a script
the house faces lack (Arabic) is drawn in Noto Sans Arabic, shaped
(eink/text.py); text without it is drawn exactly as before.

Three layouts, picked by shape rather than by model: `wide` (7.5" 800x480,
10.3" 1872x1404 and anything landscape), `tall` (the same blocks stacked, for
a portrait panel) and `strip` (2.9" 296x128 and other small panels: the date,
the weather and the one thing worth knowing). Sizes inside a layout scale from
its 800x480 design, and the body takes whatever height the panel has.
"""

from __future__ import annotations

import io
import math
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from homeframe.eink import text as script
from homeframe.eink import words
from homeframe.eink.dither import Dither, check_levels, dither, grey_values, quantize_nearest
from homeframe.eink.face import Face, Weather, clock
from homeframe.eink.style import DEFAULT as DEFAULT_STYLE
from homeframe.eink.style import Style

FONT_DIR = Path(__file__).parent / "fonts"
Weight = Literal["regular", "bold"]
# "png8": an 8-bit grayscale PNG (no palette), for an e-reader whose own
# picture tool wants one (a Kindle's `eips`; eink/readers.py).
ImageFormat = Literal["png", "bmp", "png8"]

MIN_SIZE = 64
# 2560 a side: room for the Kindle Scribe (1860x2480 upright), drawn at its own
# pixels rather than scaled. The face is pure Pillow on 8-bit layers, so a
# picture this size costs a few of its own size in memory and is bounded in
# time and memory by a test (tests/unit/test_eink_render.py, "largest").
MAX_SIZE = 2560

BLACK = 0
WHITE = 255
# The grays the design asks for; each lands on the nearest the panel has.
DARK = 85  # secondary text on 4/16-grey panels (black on 1-bit)
MID = 150  # a cloud's body (dithered)
LIGHT = 215  # the note's background (dithered)


# The theme the face is being drawn in (eink/style.py): set for one render.
_STYLE: ContextVar[Style] = ContextVar("eink_style", default=DEFAULT_STYLE)
# The house's language for one render: its words, its digits, its direction.
_LOCALE: ContextVar[str] = ContextVar("eink_locale", default="en-US")


# The text scale for one render: 1.0 is the house's face, more is a display set
# to large text (EinkDisplay.large_text). It scales the type and the row pitch
# of the lists, notes, alert band and footer; the day, date and weather header
# are already large and keep their place, and a list that no longer fits shows
# fewer rows, as it does when there are too many events.
_TEXT: ContextVar[float] = ContextVar("eink_text_scale", default=1.0)
LARGE_TEXT = 1.25


def ts() -> float:
    return _TEXT.get()


def style() -> Style:
    return _STYLE.get()


def locale() -> str:
    return _LOCALE.get()


def right_to_left() -> bool:
    """Whether the house's language is written right to left."""
    return words.is_rtl(_LOCALE.get())


def say(key: str, **values: object) -> str:
    return words.word(_LOCALE.get(), key, **values)


@lru_cache(maxsize=32)
def display_font(name: str, weight: int, size: int) -> ImageFont.FreeTypeFont:
    """A theme's display face (a variable WOFF2 in eink/fonts) at `weight`."""
    f = ImageFont.truetype(str(FONT_DIR / name), max(6, size), layout_engine=ImageFont.Layout.BASIC)
    try:
        f.set_variation_by_axes([weight])
    except OSError:
        pass  # a face with no weight axis draws at its own
    f.hf_bold = weight >= 600  # type: ignore[attr-defined]  # which Arabic face stands in
    return f


def heading_font(size: int, *, light: bool = False) -> ImageFont.FreeTypeFont:
    """The day heading's face: the theme's display face, or Inter Bold."""
    st = style()
    if st.display:
        try:
            return display_font(st.display, 400 if light else st.display_weight, size)
        except OSError:
            pass
    return font("regular" if light else "bold", size)


@lru_cache(maxsize=64)
def font(weight: Weight, size: int) -> ImageFont.FreeTypeFont:
    name = "Inter-Bold.ttf" if weight == "bold" else "Inter-Regular.ttf"
    # Basic layout, not raqm: raqm is only there when the system has libraqm, and
    # the same face must draw the same pixels on every server (and in the tests).
    f = ImageFont.truetype(
        str(FONT_DIR / name), max(6, size), layout_engine=ImageFont.Layout.BASIC
    )
    f.hf_bold = weight == "bold"  # type: ignore[attr-defined]
    return f


def length(text: str, f: ImageFont.FreeTypeFont) -> float:
    """How wide `text` is drawn: `f.getlength` for text in the face's own
    scripts; with the Arabic face and its shaping for text that needs them."""
    return script.length(text, f, right_to_left())


@dataclass(frozen=True)
class Spec:
    """The panel: its pixels, its grays, how fills are dithered."""

    width: int
    height: int
    levels: int = 2
    dither: Dither = "ordered"

    def __post_init__(self) -> None:
        if not (MIN_SIZE <= self.width <= MAX_SIZE and MIN_SIZE <= self.height <= MAX_SIZE):
            raise ValueError(f"size must be {MIN_SIZE}..{MAX_SIZE} pixels a side")
        check_levels(self.levels)

    @property
    def layout(self) -> str:
        if self.height < 200 or self.width < 300:
            return "strip"
        return "tall" if self.width / self.height < 1.15 else "wide"


class Canvas:
    """The two layers, and drawing calls that know which layer they draw on."""

    def __init__(self, spec: Spec, *, rtl: bool | None = None) -> None:
        self.spec = spec
        # Right to left: every x is mirrored about the middle (see the module).
        self.rtl = right_to_left() if rtl is None else rtl
        size = (spec.width, spec.height)
        self.art = Image.new("L", size, WHITE)
        self.ink = Image.new("L", size, WHITE)
        self.mask = Image.new("L", size, 0)
        self._art = ImageDraw.Draw(self.art)
        self._ink = ImageDraw.Draw(self.ink)
        self._mask = ImageDraw.Draw(self.mask)
        self.mono = spec.levels == 2

    # --- mirroring ---------------------------------------------------------

    def _x(self, x: float) -> float:
        """A pixel column's mirror image (shapes)."""
        return self.spec.width - 1 - x if self.rtl else x

    def _box(self, box):
        if not self.rtl:
            return box
        x0, y0, x1, y1 = box
        return (self._x(x1), y0, self._x(x0), y1)

    def _points(self, points):
        if not self.rtl:
            return points
        return [(self._x(px), py) for px, py in points]

    @contextmanager
    def upright(self, box) -> Iterator[tuple]:
        """Draw inside `box` (in layout coordinates) the right way round:
        yields where the box lands, with mirroring off while inside it. For
        what is not read in a direction: weather, clocks, charts."""
        landed = self._box(box)
        was = self.rtl
        self.rtl = False
        try:
            yield landed
        finally:
            self.rtl = was

    def tone(self, grey: int) -> int:
        """Secondary grays are black on a 1-bit panel: a dithered letter is noise."""
        if grey == DARK:
            grey = style().dark
        return BLACK if self.mono and grey < 200 else grey

    # --- art (dithered) ---------------------------------------------------

    def fill(self, box, grey: int, radius: int = 0, *, snap: bool = False) -> None:
        """A flat gray, dithered. `snap` puts it on the panel's nearest gray
        instead, for a background text sits on: letters over a dot pattern
        are the hardest thing on a face to read."""
        if snap:
            grey = min(grey_values(self.spec.levels), key=lambda v: abs(v - grey))
        box = self._box(box)
        if radius:
            self._art.rounded_rectangle(box, radius=radius, fill=grey)
        else:
            self._art.rectangle(box, fill=grey)

    def art_ellipse(self, box, grey: int) -> None:
        self._art.ellipse(self._box(box), fill=grey)

    # --- ink (crisp) --------------------------------------------------------

    def rect(self, box, *, fill: int | None = None, outline: int | None = None,
             width: int = 1, radius: int = 0) -> None:
        box = self._box(box)
        for draw, value in ((self._ink, None), (self._mask, 255)):
            f = None if fill is None else (value if value is not None else fill)
            o = None if outline is None else (value if value is not None else outline)
            if radius:
                draw.rounded_rectangle(box, radius=radius, fill=f, outline=o, width=width)
            else:
                draw.rectangle(box, fill=f, outline=o, width=width)

    def line(self, points, *, fill: int = BLACK, width: int = 1) -> None:
        points = self._points(points)
        self._ink.line(points, fill=fill, width=width)
        self._mask.line(points, fill=255, width=width)

    def ellipse(self, box, *, fill: int | None = None, outline: int | None = None,
                width: int = 1) -> None:
        box = self._box(box)
        self._ink.ellipse(box, fill=fill, outline=outline, width=width)
        self._mask.ellipse(
            box,
            fill=None if fill is None else 255,
            outline=None if outline is None else 255,
            width=width,
        )

    def polygon(self, points, *, fill: int = BLACK) -> None:
        points = self._points(points)
        self._ink.polygon(points, fill=fill)
        self._mask.polygon(points, fill=255)

    def text(self, xy, text: str, f: ImageFont.FreeTypeFont, *, fill: int = BLACK,
             anchor: str = "la", slant: float = 0.0) -> None:
        """Glyphs into the coverage mask, the color into the ink where they fall.

        `slant` leans them right by that much of their height (0.2 reads as
        italic): the faces ship no italic, and a sheared upright is what a
        panel this coarse would show of one anyway.
        """
        if not text:
            return
        if self.rtl:
            # Anchored at the other edge of where the layout put it.
            xy = (self.spec.width - xy[0], xy[1])
            anchor = {"l": "r", "r": "l"}.get(anchor[0], anchor[0]) + anchor[1:]
        x, y = round(xy[0]), round(xy[1])
        if script.has_arabic(text):
            laid = self._lay_out(text, f, anchor)
            if laid is None:
                return
            glyphs, (left, top) = laid
            width, height = glyphs.size
            box = (x + left, y + top, x + left + width, y + top + height)
        else:
            text = script.plain(text)
            left, top, right, bottom = f.getbbox(text, anchor=anchor)
            box = (x + left, y + top, x + right, y + bottom)
            width, height = box[2] - box[0], box[3] - box[1]
            if width <= 0 or height <= 0:
                return
            glyphs = Image.new("L", (width, height), 0)
            draw = ImageDraw.Draw(glyphs)
            draw.fontmode = "1" if self.mono else "L"
            draw.text((-left, -top), text, font=f, fill=255, anchor=anchor)
        if slant:
            lean = math.ceil(slant * height)
            glyphs = glyphs.transform(
                (width + lean, height), Image.Transform.AFFINE,
                (1, slant, -slant * height, 0, 1, 0),
                Image.Resampling.NEAREST if self.mono else Image.Resampling.BILINEAR,
            )
            # Lean about the middle, so centered text stays centered.
            shift = lean // 2
            box = (box[0] - shift, box[1], box[2] - shift + lean, box[3])
        solid = glyphs.point(lambda v: 255 if v else 0)
        self.ink.paste(fill, box[:2], mask=solid)
        # The mask keeps the brighter of what was there and the new glyphs.
        region = self.mask.crop(box)
        self.mask.paste(Image.composite(glyphs, region, glyphs), box[:2])

    def _lay_out(self, text: str, f: ImageFont.FreeTypeFont, anchor: str):
        """A line in more than one face (eink/text.py) as one glyph mask, and
        where its top-left sits from the anchor point; None when it has no ink.

        The runs share the base face's baseline, placed by the anchor's
        vertical part as that face alone would place it.
        """
        runs = script.runs(text, f, self.rtl)
        advances = [run.length() for run in runs]
        total = sum(advances)
        start = {"l": 0.0, "m": -total / 2, "r": -total}.get(anchor[0], 0.0)
        vertical = anchor[1] if len(anchor) > 1 else "a"
        baseline = f.getbbox("H", anchor="l" + vertical)[1] - f.getbbox("H", anchor="ls")[1]
        boxes = []
        pen = start
        for run, advance in zip(runs, advances, strict=True):
            boxes.append((pen, *run.font.getbbox(run.drawn, anchor="ls", **run.kwargs())))
            pen += advance
        left = math.floor(min(p + x0 for p, x0, _, _, _ in boxes))
        right = math.ceil(max(p + x1 for p, _, _, x1, _ in boxes))
        top = min(y0 for _, _, y0, _, _ in boxes) + baseline
        bottom = max(y1 for _, _, _, _, y1 in boxes) + baseline
        if right <= left or bottom <= top:
            return None
        glyphs = Image.new("L", (right - left, bottom - top), 0)
        draw = ImageDraw.Draw(glyphs)
        draw.fontmode = "1" if self.mono else "L"
        for run, (pen, *_rest) in zip(runs, boxes, strict=True):
            draw.text((round(pen - left), baseline - top), run.drawn, font=run.font, fill=255,
                      anchor="ls", **run.kwargs())
        return glyphs, (left, top)

    # --- the panel's image -------------------------------------------------

    def image(self) -> Image.Image:
        """The finished picture: `1` on a 1-bit panel, else `L` on the panel's grays."""
        levels = self.spec.levels
        art = dither(self.art, levels, self.spec.dither)
        ink = quantize_nearest(self.ink, levels)
        out = quantize_nearest(Image.composite(ink, art, self.mask), levels)
        return out.convert("1", dither=Image.Dither.NONE) if levels == 2 else out


# --- text helpers ----------------------------------------------------------


def fit(text: str, f: ImageFont.FreeTypeFont, width: int) -> str:
    """`text`, cut with an ellipsis to fit `width` pixels."""
    if length(text, f) <= width:
        return text
    ellipsis = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if length(text[:mid].rstrip() + ellipsis, f) <= width:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ellipsis) if lo else ""


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int, lines: int) -> list[str]:
    """Up to `lines` lines of `text` within `width`; the last one ellipsized."""
    words = text.split()
    out: list[str] = []
    current = ""
    for index, word in enumerate(words):
        trial = f"{current} {word}".strip()
        if length(trial, f) <= width or not current:
            current = trial
            continue
        out.append(current)
        current = word
        if len(out) == lines - 1:
            current = " ".join(words[index:])
            break
    if current:
        out.append(current)
    out = out[:lines]
    return [fit(line, f, width) for line in out]


def drawn(face: Face) -> str:
    return clock(face.drawn_at, face.hour12, face.locale)


def _date_words(face: Face) -> tuple[str, str]:
    """The day and the date in the house's language and order."""
    return words.day_and_date(face.drawn_at, face.locale)


# --- weather icons ---------------------------------------------------------


def _sun(c: Canvas, cx: float, cy: float, r: float, w: int) -> None:
    c.ellipse((cx - r, cy - r, cx + r, cy + r), outline=BLACK, width=w)
    for i in range(8):
        a = i * math.pi / 4
        c.line(
            [(cx + math.cos(a) * r * 1.45, cy + math.sin(a) * r * 1.45),
             (cx + math.cos(a) * r * 1.85, cy + math.sin(a) * r * 1.85)],
            width=w,
        )


def _moon(c: Canvas, cx: float, cy: float, r: float, w: int) -> None:
    c.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BLACK)
    c.ellipse((cx - r * 0.35, cy - r * 1.15, cx + r * 1.45, cy + r * 0.6), fill=WHITE)


def _cloud(c: Canvas, x: float, y: float, w: float, stroke: int, grey: int = MID) -> None:
    """A cloud `w` wide with its base at `y`: gray body (dithered), black outline."""
    h = w * 0.55
    parts = [
        (x + w * 0.05, y - h * 0.62, x + w * 0.45, y),
        (x + w * 0.25, y - h, x + w * 0.75, y - h * 0.08),
        (x + w * 0.55, y - h * 0.7, x + w * 0.95, y),
    ]
    for box in parts:
        c.ellipse((box[0] - stroke, box[1] - stroke, box[2] + stroke, box[3] + stroke), fill=BLACK)
    base = (x + w * 0.2 - stroke, y - h * 0.35 - stroke, x + w * 0.8 + stroke, y + stroke)
    c.rect(base, fill=BLACK)
    # The body: the ink layer cleared to "no ink" so the dithered gray shows.
    inner = [(b[0], b[1], b[2], b[3]) for b in parts]
    for box in inner:
        c._ink.ellipse(box, fill=WHITE)
        c._mask.ellipse(box, fill=0)
        c.art_ellipse(box, grey)
    body = (x + w * 0.2, y - h * 0.35, x + w * 0.8, y)
    c._ink.rectangle(body, fill=WHITE)
    c._mask.rectangle(body, fill=0)
    c.fill(body, grey)


def weather_icon(c: Canvas, weather: Weather, box: tuple[int, int, int, int]) -> None:
    """The sky in `box`; never mirrored (a cloud has no reading direction)."""
    with c.upright(box) as landed:
        _weather_icon(c, weather, landed)


def _weather_icon(c: Canvas, weather: Weather, box: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = box
    size = min(x1 - x0, y1 - y0)
    stroke = max(1, round(size / 22))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    kind = (weather.icon or "").lower()
    if kind in ("sunny", "exceptional") or not kind:
        _sun(c, cx, cy, size * 0.24, stroke)
        return
    if kind == "clear-night":
        _moon(c, cx, cy, size * 0.32, stroke)
        return
    if kind == "partlycloudy":
        _sun(c, x0 + size * 0.36, y0 + size * 0.36, size * 0.17, stroke)
        _cloud(c, x0 + size * 0.12, y0 + size * 0.86, size * 0.84, stroke)
        return
    if kind == "fog":
        for i in range(4):
            yy = y0 + size * (0.3 + i * 0.14)
            c.line([(x0 + size * 0.12, yy), (x1 - size * 0.12, yy)], width=stroke * 2)
        return
    if kind in ("windy", "windy-variant"):
        for i, (a, b) in enumerate(((0.1, 0.75), (0.2, 0.9), (0.1, 0.6))):
            yy = y0 + size * (0.32 + i * 0.18)
            c.line([(x0 + size * a, yy), (x0 + size * b, yy)], width=stroke * 2)
        return
    # Everything else is a cloud, with what falls from it.
    c_y = y0 + size * (0.62 if kind != "cloudy" else 0.78)
    _cloud(c, x0 + size * 0.06, c_y, size * 0.88, stroke)
    below = c_y + size * 0.08
    if kind in ("rainy", "pouring", "lightning-rainy", "snowy-rainy", "hail"):
        drops = 4 if kind == "pouring" else 3
        for i in range(drops):
            xx = x0 + size * (0.28 + i * 0.44 / max(1, drops - 1))
            c.line([(xx, below), (xx - size * 0.06, below + size * 0.2)], width=stroke * 2)
    if kind in ("snowy", "snowy-rainy"):
        for i in range(3):
            xx = x0 + size * (0.3 + i * 0.2) + (size * 0.1 if kind == "snowy-rainy" else 0)
            r = max(2, size * 0.035)
            c.ellipse((xx - r, below + size * 0.1 - r, xx + r, below + size * 0.1 + r), fill=BLACK)
    if kind in ("lightning", "lightning-rainy"):
        bx = x0 + size * 0.5
        c.polygon([(bx, below - size * 0.05), (bx - size * 0.12, below + size * 0.16),
                   (bx, below + size * 0.14), (bx - size * 0.06, below + size * 0.32),
                   (bx + size * 0.12, below + size * 0.08), (bx, below + size * 0.1)])


def _warning(c: Canvas, x: float, y: float, size: float, fg: int, bg: int) -> None:
    """A warning triangle with its "!", `size` tall, its top-left at (x, y)."""
    c.polygon([(x + size / 2, y), (x + size, y + size), (x, y + size)], fill=fg)
    bar = max(1, round(size / 9))
    mid = x + size / 2
    c.rect((mid - bar / 2, y + size * 0.36, mid + bar / 2, y + size * 0.7), fill=bg)
    c.rect((mid - bar / 2, y + size * 0.78, mid + bar / 2, y + size * 0.88), fill=bg)


def _dot(c: Canvas, x: float, cy: float, r: float, filled: bool, w: int) -> None:
    box = (x, cy - r, x + 2 * r, cy + r)
    if filled:
        c.ellipse(box, fill=BLACK)
    else:
        c.ellipse(box, outline=BLACK, width=w)


# --- layouts -------------------------------------------------------------------


def _alert_band(c: Canvas, face: Face, x: int, y: int, w: int, s: float) -> int:
    """The worst news first, white on black across the top; returns its height."""
    if not face.alerts:
        return 0
    h = round(40 * s)
    c.rect((x, y, x + w - 1, y + h - 1), fill=BLACK, radius=style().r(8 * s))
    tri = 22 * s
    _warning(c, x + 12 * s, y + (h - tri) / 2, tri, WHITE, BLACK)
    f = font("bold", round(22 * s * ts()))
    more = "  " + say("more", count=len(face.alerts) - 1) if len(face.alerts) > 1 else ""
    room = w - round(48 * s) - round(length(more, f)) - round(12 * s)
    c.text((x + 44 * s, y + h / 2), fit(face.alerts[0], f, room) + more, f, fill=WHITE, anchor="lm")
    return h


def _people_line(c: Canvas, face: Face, x: int, y: int, w: int, s: float) -> int:
    if not face.people:
        return 0
    f = font("regular", round(19 * s * ts()))
    r = 5.5 * s
    cx = x
    line_h = round(28 * s * ts())
    row = 0
    for person in face.people:
        need = 2 * r + 6 * s + length(person.name, f) + 16 * s
        if cx > x and cx + need > x + w:
            row += 1
            cx = x
            if row >= 2:
                row = 1
                break
        cy = y + row * line_h + line_h / 2
        _dot(c, cx, cy, r, person.home, max(1, round(2 * s)))
        c.text((cx + 2 * r + 6 * s, cy), person.name, f,
               fill=BLACK if person.home else c.tone(DARK), anchor="lm")
        cx += need
    return (row + 1) * line_h


def _heading(c: Canvas, text: str, x: int, y: int, s: float) -> int:
    c.text((x, y), text.upper(), font("bold", round(14 * s * ts())), fill=c.tone(DARK))
    return round(24 * s * ts())


def _footer(c: Canvas, face: Face, x: int, y: int, w: int, s: float) -> None:
    f = font("regular", round(15 * s * ts()))
    bits = [say("updated", time=drawn(face))]
    if face.battery is not None:
        bits.append(say("battery", percent=face.battery))
    right = "  ·  ".join(bits)
    c.text((x + w, y), right, f, fill=c.tone(DARK), anchor="rs")
    room = w - round(length(right, f)) - round(24 * s)
    if face.problem:
        bold = font("bold", round(15 * s * ts()))
        c.text((x, y), fit(face.problem, bold, room), bold, anchor="ls")
    else:
        c.text((x, y), fit(face.title, f, room), f, fill=c.tone(DARK), anchor="ls")


def _note(c: Canvas, face: Face, x: int, y: int, w: int, s: float, *, draw: bool = True) -> int:
    """The family note in a box; returns its height.

    Gray behind it where the panel has grays; on a 1-bit panel an outline,
    because letters over a dot pattern are the hardest thing on the face to read.
    """
    if not face.note:
        return 0
    f = font("regular", round(19 * s * ts()))
    label = font("bold", round(19 * s * ts()))
    pad = round(10 * s)
    lead = say("note") + "  "
    indent = round(length(lead, label))
    lines = wrap(face.note, f, w - 2 * pad - indent - round(4 * s), 2)
    line_h = round(25 * s * ts())
    h = pad * 2 + line_h * len(lines)
    if not draw:
        return h
    box = (x, y, x + w - 1, y + h - 1)
    if c.mono:
        c.rect(box, outline=BLACK, width=max(1, round(2 * s)), radius=style().r(8 * s))
    else:
        c.fill(box, style().light, radius=style().r(8 * s), snap=True)
    c.text((x + pad + round(2 * s), y + pad + line_h / 2), lead.strip(), label, anchor="lm")
    for i, line in enumerate(lines):
        c.text((x + pad + round(2 * s) + indent, y + pad + i * line_h + line_h / 2), line, f,
               anchor="lm")
    return h


def _daily_note(c: Canvas, face: Face, x: int, bottom: int, w: int, s: float) -> int:
    """The display's note for the day, centered in italics on a band whose foot
    is `bottom`, under a fine rule; returns the band's height."""
    if not face.daily_note:
        return 0
    h = round(46 * s * ts())
    top = bottom - h
    inset = round(w * 0.12)
    c.line([(x + inset, top), (x + w - inset, top)], fill=c.tone(DARK), width=1)
    f = font("regular", round(22 * s * ts()))
    room = w - 2 * round(16 * s)
    c.text((x + w / 2, top + h / 2 + round(2 * s)), fit(face.daily_note, f, room), f,
           anchor="mm", slant=0.2)
    return h


def _events(c: Canvas, face: Face, x: int, y: int, w: int, bottom: int, s: float) -> None:
    y += _heading(c, say("coming_up"), x, y, s)
    when_f = font("bold", round(19 * s * ts()))
    what_f = font("regular", round(21 * s * ts()))
    row_h = round(33 * s * ts())
    if not face.events:
        c.text((x, y + row_h / 2), say("nothing_on"), what_f, fill=c.tone(DARK),
               anchor="lm")
        return
    when_w = max(round(length(e.when, when_f)) for e in face.events)
    when_w = min(when_w, round(w * 0.45)) + round(14 * s)
    for event in face.events:
        if y + row_h > bottom:
            break
        c.text((x, y + row_h / 2), fit(event.when, when_f, when_w - round(12 * s)), when_f,
               anchor="lm")
        c.text((x + when_w, y + row_h / 2), fit(event.title, what_f, w - when_w), what_f,
               anchor="lm")
        y += row_h


def _house(c: Canvas, face: Face, x: int, y: int, w: int, bottom: int, s: float) -> None:
    y += _heading(c, say("home"), x, y, s)
    y += _people_line(c, face, x, y, w, s)
    if face.people:
        y += round(6 * s)
    label_f = font("regular", round(19 * s * ts()))
    value_f = font("bold", round(19 * s * ts()))
    row_h = round(31 * s * ts())
    for state in face.states:
        if y + row_h > bottom:
            break
        mid = y + row_h / 2
        value = fit(state.value, value_f, w // 2)
        value_w = round(length(value, value_f))
        if state.attention and style().status in ("dot", "underline"):
            # The word, in a shape that is not a fill: a filled dot before it,
            # or a rule under it (the theme's status language).
            c.text((x + w, mid), value, value_f, anchor="rm")
            if style().status == "dot":
                r = 5 * s
                _dot(c, x + w - value_w - 2 * r - 6 * s, mid, r, True, 1)
                value_w += round(2 * r + 6 * s)
            else:
                under = mid + round(12 * s)
                c.line([(x + w - value_w, under), (x + w, under)], width=max(2, round(2.5 * s)))
        elif state.attention:
            pad = round(8 * s)
            c.rect((x + w - value_w - 2 * pad, y + 3 * s, x + w, y + row_h - 3 * s), fill=BLACK,
                   radius=style().r(6 * s))
            c.text((x + w - pad, mid), value, value_f, fill=WHITE, anchor="rm")
            value_w += 2 * pad
        else:
            c.text((x + w, mid), value, value_f, anchor="rm")
        c.text((x, mid), fit(state.label, label_f, w - value_w - round(12 * s)), label_f,
               anchor="lm")
        y += row_h


def _weather(c: Canvas, weather: Weather | None, right: int, top: int, s: float) -> int:
    """The weather, right-aligned at `right`; returns its left edge."""
    if weather is None:
        return right
    icon = round(66 * s)
    temp_f = font("bold", round(48 * s))
    small = font("regular", round(17 * s))
    hi_lo = "  ".join(
        part
        for part in (
            say("high", value=weather.high) if weather.high else "",
            say("low", value=weather.low) if weather.low else "",
        )
        if part
    )
    lines = [weather.condition] + ([hi_lo] if hi_lo else [])
    text_w = max([round(length(weather.temperature, temp_f))]
                 + [round(length(line, small)) for line in lines])
    c.text((right, top), weather.temperature, temp_f, anchor="ra")
    for i, line in enumerate(lines):
        c.text((right, top + round((54 + i * 20) * s)), line, small, fill=c.tone(DARK), anchor="ra")
    left = right - text_w - round(12 * s)
    weather_icon(c, weather, (left - icon, top, left, top + icon))
    return left - icon


def _plane(c: Canvas, x: float, cy: float, size: float) -> None:
    """A small aeroplane, nose to the right, `size` long, centered on `cy`."""
    u = size / 20
    # Fuselage, wings swept back, tailplane.
    c.polygon([(x, cy - 1.2 * u), (x + 17 * u, cy - 1.2 * u), (x + 20 * u, cy),
               (x + 17 * u, cy + 1.2 * u), (x, cy + 1.2 * u)])
    for side in (-1, 1):
        c.polygon([(x + 8 * u, cy), (x + 13 * u, cy),
                   (x + 6 * u, cy + side * 9 * u), (x + 3.5 * u, cy + side * 9 * u)])
        c.polygon([(x, cy), (x + 3.5 * u, cy),
                   (x + 1 * u, cy + side * 4.5 * u), (x - 0.5 * u, cy + side * 4.5 * u)])


def _trip(c: Canvas, text: str, x: int, top: int, room: int, s: float) -> None:
    """The trip countdown: an aeroplane and the line, in bold, fitted to `room`."""
    f = font("bold", round(19 * s))
    size = round(18 * s)
    mid = top + round(11 * s)
    _plane(c, x, mid, size)
    indent = size + round(8 * s)
    c.text((x + indent, mid), fit(text, f, max(0, room - indent)), f, anchor="lm")


def _wake_moon(c: Canvas, x: float, cy: float, size: float) -> None:
    """A crescent moon: a disc with a white one over its right side."""
    r = size / 2
    c.ellipse((x, cy - r, x + size, cy + r), fill=BLACK)
    c.ellipse((x + r * 0.7, cy - r * 1.05, x + size + r * 0.5, cy + r * 0.85), fill=WHITE)


def _wake_sun(c: Canvas, x: float, cy: float, size: float, *, rising: bool = False) -> None:
    """A sun with its rays; `rising` puts half of it on a horizon line."""
    import math

    cx, r = x + size / 2, size * 0.24
    width = max(1, round(size / 12))
    base = cy + size * 0.3 if rising else cy
    for k in range(8):
        angle = math.pi * k / 4
        if rising and math.sin(angle) > 0.01:
            continue  # below the horizon
        dx, dy = math.cos(angle), -math.sin(angle)
        c.line([(cx + dx * r * 1.4, base + dy * r * 1.4), (cx + dx * r * 2.0, base + dy * r * 2.0)],
               width=width)
    c.ellipse((cx - r, base - r, cx + r, base + r), fill=BLACK)
    if rising:
        c.rect((x - 1, base, x + size + 1, base + r + 2), fill=WHITE)
        c.line([(x, base), (x + size, base)], width=width)


def _trash_bin(c: Canvas, x: float, cy: float, size: float) -> None:
    """A wheelie bin: a lid and a body that narrows to the bottom."""
    u = size / 20
    c.rect((x + 2 * u, cy - 9 * u, x + 18 * u, cy - 6.5 * u), fill=BLACK)
    c.polygon([(x + 3.5 * u, cy - 5.5 * u), (x + 16.5 * u, cy - 5.5 * u),
               (x + 15 * u, cy + 9 * u), (x + 5 * u, cy + 9 * u)])


def _day_lines(face: Face) -> list[tuple[str, str]]:
    """What goes under the date, by kind: the room's ok-to-wake clock first
    (in a child's room it is the line that matters), the trip, trash day."""
    out: list[tuple[str, str]] = []
    if face.okwake:
        out.append((f"okwake_{face.okwake.stage}", face.okwake.text))
    if face.trip:
        out.append(("trip", face.trip))
    if face.trash:
        out.append(("trash", face.trash))
    return out


def _day_line(c: Canvas, kind: str, text: str, x: int, top: int, room: int, s: float) -> None:
    """One line under the date: its picture, then the words in bold, fitted to `room`."""
    if kind == "trip":
        _trip(c, text, x, top, room, s)
        return
    f = font("bold", round(19 * s))
    size = round(18 * s)
    mid = top + round(11 * s)
    if kind == "okwake_night":
        _wake_moon(c, x, mid, size)
    elif kind in ("okwake_almost", "okwake_ok"):
        _wake_sun(c, x, mid, size, rising=kind == "okwake_almost")
    else:
        _trash_bin(c, x, mid, size)
    indent = size + round(8 * s)
    c.text((x + indent, mid), fit(text, f, max(0, room - indent)), f, anchor="lm")


def _wide(c: Canvas, face: Face, *, stacked: bool = False) -> None:
    spec = c.spec
    s = min(spec.width / 800, spec.height / 480) if not stacked else min(
        spec.width / 480, spec.height / 800
    )
    m = round(20 * s)
    x, w = m, spec.width - 2 * m
    y = m
    band = _alert_band(c, face, x, y, w, s)
    if band:
        y += band + round(12 * s)
    # Header: the day and the date on the left, the trip countdown under
    # them; the weather on the right.
    day, date = _date_words(face)
    header = style().header
    if header == "editorial":
        # The day set large in the display face, the date beside the rule.
        c.text((x, y - round(6 * s)), day, heading_font(round(46 * s), light=True))
        c.text((x, y + round(48 * s)), date, heading_font(round(26 * s), light=True))
    else:
        c.text((x, y - round(2 * s)), day, heading_font(round(40 * s)))
        c.text((x, y + round(48 * s)), date, font("regular", round(24 * s)))
    weather_left = _weather(c, face.weather, x + w, y, s)
    lines = _day_lines(face)
    for i, (kind, text) in enumerate(lines):
        room = weather_left - x - round(16 * s)
        _day_line(c, kind, text, x, y + round((80 + 28 * i) * s), room, s)
    y += round((104 + 28 * max(0, len(lines) - 1)) * s)
    rule = {"editorial": max(2, round(3 * s)), "minimal": 1}.get(header, max(2, round(2 * s)))
    c.line([(x, y), (x + w, y)], fill=c.tone(DARK) if header == "minimal" else BLACK, width=rule)
    y += round(12 * s)

    bottom = spec.height - m - round(26 * s)
    band = _daily_note(c, face, x, bottom, w, s)
    if band:
        bottom -= band + round(6 * s)
    if face.note:
        note_h = _note(c, face, x, 0, w, s, draw=False)
        _note(c, face, x, bottom - note_h, w, s)
        bottom -= note_h + round(12 * s)
    if stacked:
        half = y + (bottom - y) // 2
        _events(c, face, x, y, w, half - round(8 * s), s)
        c.line([(x, half), (x + w, half)], fill=c.tone(DARK), width=1)
        _house(c, face, x, half + round(10 * s), w, bottom, s)
    else:
        gap = round(28 * s)
        left_w = round((w - gap) * 0.57)
        _events(c, face, x, y, left_w, bottom, s)
        divider = x + left_w + gap // 2
        c.line([(divider, y + 2 * s), (divider, bottom - 2 * s)], fill=c.tone(DARK), width=1)
        _house(c, face, x + left_w + gap, y, w - left_w - gap, bottom, s)
    _footer(c, face, x, spec.height - m + round(2 * s), w, s)


def _strip(c: Canvas, face: Face) -> None:
    """A small panel: the day, the weather, then the one line worth knowing."""
    spec = c.spec
    s = min(spec.width / 296, spec.height / 128)
    m = round(8 * s)
    x, w = m, spec.width - 2 * m
    day, date = _date_words(face)
    short = words.short_day(face.drawn_at, face.locale)
    c.text((x, m - round(2 * s)), f"{short} {date}", font("bold", round(22 * s)))
    c.text((x, m + round(26 * s)), say("updated", time=drawn(face)), font("regular", round(13 * s)),
           fill=c.tone(DARK))
    if face.weather:
        temp_f = font("bold", round(30 * s))
        c.text((x + w, m - round(4 * s)), face.weather.temperature, temp_f, anchor="ra")
        tw = round(length(face.weather.temperature, temp_f))
        icon = round(34 * s)
        right = x + w - tw - round(6 * s)
        weather_icon(c, face.weather, (right - icon, m, right, m + icon))
    y = m + round(50 * s)
    h = spec.height - y - m
    f = font("bold", round(18 * s))
    if face.alerts:
        c.rect((x, y, x + w, y + h), fill=BLACK, radius=style().r(5 * s))
        tri = round(16 * s)
        _warning(c, x + 8 * s, y + (h - tri) / 2, tri, WHITE, BLACK)
        c.text((x + 32 * s, y + h / 2), fit(face.alerts[0], f, w - round(40 * s)), f, fill=WHITE,
               anchor="lm")
        return
    line = None
    if face.okwake:
        # In a child's room, the clock is the one line worth knowing.
        line = face.okwake.text
    elif face.events:
        line = f"{face.events[0].when}  {face.events[0].title}"
    elif face.trash:
        line = face.trash
    elif face.trip:
        line = face.trip
    elif face.note:
        line = face.note
    elif face.daily_note:
        line = face.daily_note
    elif face.problem:
        line = face.problem
    if line:
        c.line([(x, y), (x + w, y)], width=max(1, round(s)))
        c.text((x, y + h / 2 + round(2 * s)), fit(line, f, w), f, anchor="lm")


def render(face: Face, spec: Spec, theme: Style | None = None, *,
           large_text: bool = False) -> Image.Image:
    """The face, drawn for `spec`'s panel: mode `1` on 1-bit, else `L`.

    `theme` is the display's theme as a panel wears it (eink/style.py
    `style_for`); none is the house's own face, unchanged."""
    token = _STYLE.set(theme or DEFAULT_STYLE)
    lang = _LOCALE.set(face.locale or "en-US")
    scale = _TEXT.set(LARGE_TEXT if large_text else 1.0)
    try:
        c = Canvas(spec)
        if spec.layout == "strip":
            _strip(c, face)
        else:
            _wide(c, face, stacked=spec.layout == "tall")
        return c.image()
    finally:
        _TEXT.reset(scale)
        _LOCALE.reset(lang)
        _STYLE.reset(token)


def render_pairing(code: str, spec: Spec, *, hint: str = "") -> Image.Image:
    """What a new TRMNL display shows until the admin adds it: its code, large."""
    c = Canvas(spec)
    small = spec.layout == "strip"
    s = min(spec.width / (296 if small else 800), spec.height / (128 if small else 480))
    cx = spec.width / 2
    if small:
        c.text((cx, round(10 * s)), "Add this display in Homeframe", font("bold", round(15 * s)),
               anchor="ma")
        c.text((cx, spec.height / 2 + round(8 * s)), code, font("bold", round(44 * s)), anchor="mm")
        return c.image()
    c.text((cx, round(70 * s)), "Homeframe", font("bold", round(40 * s)), anchor="ma")
    c.text((cx, round(130 * s)), "In Homeframe's admin: Screens, E-ink, Add a TRMNL display.",
           font("regular", round(24 * s)), anchor="ma")
    box_w, box_h = round(420 * s), round(130 * s)
    top = round(190 * s)
    box = (cx - box_w / 2, top, cx + box_w / 2, top + box_h)
    if c.mono:
        c.rect(box, outline=BLACK, width=max(2, round(3 * s)), radius=style().r(16 * s))
    else:
        c.fill(box, LIGHT, radius=style().r(16 * s), snap=True)
    c.text((cx, top + box_h / 2), code, font("bold", round(84 * s)), anchor="mm")
    if hint:
        c.text((cx, round(370 * s)), fit(hint, font("regular", round(20 * s)), spec.width - 40),
               font("regular", round(20 * s)), fill=c.tone(DARK), anchor="ma")
    return c.image()


# --- encoding --------------------------------------------------------------------


def encode(image: Image.Image, fmt: ImageFormat = "png", levels: int = 2) -> tuple[bytes, str]:
    """The bytes a panel downloads, and their media type.

    PNG: 1-bit grayscale on a 1-bit panel; otherwise an indexed PNG with a
    palette of the panel's grays (2 or 4 bits a pixel), which TRMNL's decoder
    and ESPHome's both read. BMP: 1-bit only, the TRMNL OG's other format.
    "png8": 8-bit grayscale, for the e-readers.
    """
    out = io.BytesIO()
    if fmt == "bmp":
        if levels != 2:
            raise ValueError("BMP is for 1-bit panels")
        image.convert("1").save(out, "BMP")
        return out.getvalue(), "image/bmp"
    if fmt == "png8":
        # The panel's grays as they are, 8 bits a pixel, not interlaced.
        image.convert("L").save(out, "PNG", optimize=True)
        return out.getvalue(), "image/png"
    if levels == 2:
        image.convert("1").save(out, "PNG", optimize=True)
        return out.getvalue(), "image/png"
    values = grey_values(levels)
    lut = {value: index for index, value in enumerate(values)}
    indexed = image.convert("L").point([lut.get(v, 0) for v in range(256)])
    paletted = Image.frombytes("P", image.size, indexed.tobytes())
    flat: list[int] = []
    for value in values:
        flat += [value, value, value]
    paletted.putpalette(flat)
    paletted.save(out, "PNG", optimize=True, bits=max(1, (levels - 1).bit_length()))
    return out.getvalue(), "image/png"
