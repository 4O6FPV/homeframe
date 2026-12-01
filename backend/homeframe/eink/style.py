"""A theme, as an e-paper panel can wear it (ADMIN-UX-PLAN §16.4).

A panel that reflects the room has no palette to speak of: its paper is the
panel and its ink is black. What a theme can still give it is

  type     the theme's display face for the day heading, when the theme sets
           its figures in it (`figures: themed`); the body stays Inter, hinted
           for 1-bit, which no theme face is;
  face     the clock axis as a header: `editorial` sets the day large in the
           display face over a heavier rule, `minimal` drops the rule to a
           hairline, the rest keep the house's header;
  grays    the theme's secondary ink mapped onto the theme's own gray ramp
           (`devices.eink.greys` levels), which the panel then snaps to its own;
  corners  the theme's radius on the boxes (0 squares them);
  status   how a state that wants a look is marked: inverted (pill, field),
           a filled dot (dot) or an underline (underline) — always the word too.

`Style()` is the house's own face before themes; `render()` draws it unless
told otherwise, so a display with no theme is unchanged to the pixel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Status = Literal["pill", "dot", "underline", "field"]
Header = Literal["numeric", "editorial", "minimal", "analog", "instrument"]

# The faces a theme may name (themes/schema.py FONTS), by their CSS family.
FACES = {
    "plus jakarta sans": "plus-jakarta-sans-latin.woff2",
    "geist": "geist-latin.woff2",
    "geist mono": "geist-mono-latin.woff2",
    "newsreader": "newsreader-latin.woff2",
    "atkinson hyperlegible next": "atkinson-hyperlegible-next-latin.woff2",
    "fredoka": "fredoka-latin.woff2",
    "cormorant garamond": "cormorant-garamond-latin.woff2",
}

DARK = 85
LIGHT = 215


@dataclass(frozen=True)
class Style:
    # The day heading's face (a file in eink/fonts) and its weight; None is Inter Bold.
    display: str | None = None
    display_weight: int = 700
    header: Header = "numeric"
    # Secondary ink, and the note's ground, before the panel snaps them.
    dark: int = DARK
    light: int = LIGHT
    # The theme's gray ramp (devices.eink.greys) its palette was mapped onto.
    greys: int = 4
    # The theme's corners against the house's 16px.
    corner: float = 1.0
    status: Status = "pill"

    def r(self, radius: float) -> int:
        """A radius in the theme's corners."""
        return round(radius * self.corner)


DEFAULT = Style()


def _family(stack: str | None) -> str:
    first = (stack or "").split(",")[0].strip().strip("'\"").lower()
    return first


def _luminance(hex_colour: str | None) -> float | None:
    m = re.fullmatch(r"#([0-9a-f]{6})([0-9a-f]{2})?", (hex_colour or "").lower())
    if not m:
        return None
    channels = [int(m.group(1)[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _grey(lum: float) -> int:
    """A luminance as an 8-bit gray, perceptually (L*)."""
    lstar = 116 * lum ** (1 / 3) - 16 if lum > 216 / 24389 else lum * 24389 / 27
    return round(max(0.0, min(100.0, lstar)) * 2.55)


def _radius(value: str | None) -> float:
    m = re.search(r"(-?\d+(?:\.\d+)?)px", value or "")
    return max(0.0, float(m.group(1)) / 16) if m else 1.0


def _snap(grey: int, greys: int, *, lo: int, hi: int) -> int:
    """`grey` on a `greys`-level ramp, kept between `lo` and `hi` so secondary
    ink never becomes paper or full black."""
    step = 255 / (greys - 1)
    levels = [round(i * step) for i in range(greys)]
    inside = [v for v in levels if lo <= v <= hi] or [lo]
    return min(inside, key=lambda v: abs(v - grey))


def style_for(theme: dict | None) -> Style:
    """The `Style` for a compiled theme (themes/derive.py), or the house's own."""
    if not theme or not isinstance(theme, dict):
        return DEFAULT
    attrs = theme.get("attrs") or {}
    base = theme.get("base") or {}
    day = (theme.get("stages") or {}).get("day") or {}
    greys = int(((theme.get("devices") or {}).get("eink") or {}).get("greys") or 4)
    greys = greys if greys in (2, 4, 16) else 4
    display = None
    weight = 700
    if attrs.get("figures") == "themed":
        display = FACES.get(_family(base.get("--hd-font-display")))
        try:
            weight = max(400, min(800, int(base.get("--hd-display-weight") or 700)))
        except ValueError:
            weight = 700
    # The theme's dim ink, as the panel can print it: an e-paper face is always
    # dark ink on light paper, so a dark theme's dim (light) ink is mirrored.
    dark = DARK
    lum_dim, lum_paper = _luminance(day.get("--hd-text-dim")), _luminance(day.get("--hd-bg"))
    if lum_dim is not None and lum_paper is not None:
        grey = _grey(lum_dim)
        if lum_paper < 0.18:
            grey = 255 - grey
        dark = _snap(grey, max(4, greys), lo=DARK, hi=170)
    header = (
        attrs.get("clock")
        if attrs.get("clock") in ("numeric", "editorial", "minimal", "analog", "instrument")
        else "numeric"
    )
    status = (
        attrs.get("status")
        if attrs.get("status") in ("pill", "dot", "underline", "field")
        else "pill"
    )
    return Style(
        display=display,
        display_weight=weight,
        header=header,
        dark=dark,
        greys=greys,
        corner=_radius(base.get("--hd-radius")),
        status=status,
    )
