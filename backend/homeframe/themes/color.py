"""OKLCH colour maths for themes: parsing, sRGB, WCAG 2 contrast, mixing.

Contrast is measured, never assumed: an OKLCH value is converted to sRGB
(clipped to the gamut, as a browser draws it) and scored with the WCAG 2
formula. `color-mix(in oklab, a t, b)` is reproduced so derived tokens and
tinted tiles are scored as they will be drawn.
"""

from __future__ import annotations

import math
import re

_OKLCH = re.compile(
    r"^oklch\(\s*(?P<l>\d{1,3}(?:\.\d{1,4})?)%\s+(?P<c>\d(?:\.\d{1,4})?)\s+(?P<h>\d{1,3}(?:\.\d{1,4})?)"
    r"(?:\s*/\s*(?P<a>0(?:\.\d{1,4})?|1(?:\.0+)?))?\s*\)$"
)

Lab = tuple[float, float, float]


class ColorError(ValueError):
    pass


def parse(value: str) -> tuple[float, float, float, float]:
    """`oklch(L% C H [/ a])` -> (L 0..1, C, H degrees, alpha). Strict: nothing else."""
    m = _OKLCH.match(value.strip()) if isinstance(value, str) else None
    if not m:
        raise ColorError(f"{value!r} is not an oklch(L% C H) colour")
    L, C, H = float(m["l"]), float(m["c"]), float(m["h"])
    a = float(m["a"]) if m["a"] is not None else 1.0
    if not (0 <= L <= 100 and 0 <= C <= 0.4 and 0 <= H <= 360):
        raise ColorError(f"{value!r} is out of range (L 0-100%, C 0-0.4, H 0-360)")
    return L / 100, C, H, a


def fmt(L: float, C: float, H: float, a: float = 1.0) -> str:
    """Back to the canonical string, L in percent."""
    base = f"oklch({_num(L * 100, 3)}% {_num(C, 4)} {_num(H, 3)}"
    return base + (f" / {_num(a, 3)})" if a < 1 else ")")


def _num(x: float, places: int) -> str:
    s = f"{x:.{places}f}"
    s = s.rstrip("0").rstrip(".")
    return s or "0"


def to_lab(value: str) -> Lab:
    L, C, H, _ = parse(value)
    h = math.radians(H)
    return L, C * math.cos(h), C * math.sin(h)


def _lab_to_lin(lab: Lab) -> tuple[float, float, float]:
    L, a, b = lab
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    lc, mc, sc = l_**3, m_**3, s_**3
    return (
        4.0767416621 * lc - 3.3077115913 * mc + 0.2309699292 * sc,
        -1.2684380046 * lc + 2.6097574011 * mc - 0.3413193965 * sc,
        -0.0041960863 * lc - 0.7034186147 * mc + 1.7076147010 * sc,
    )


def _enc(c: float) -> float:
    c = min(1.0, max(0.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _dec(v: float) -> float:
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def lab_to_rgb(lab: Lab) -> tuple[int, int, int]:
    return tuple(round(_enc(x) * 255) for x in _lab_to_lin(lab))  # type: ignore[return-value]


def hex_of(value: str) -> str:
    """sRGB hex (alpha appended as two hex digits when under 1)."""
    r, g, b = lab_to_rgb(to_lab(value))
    a = parse(value)[3]
    out = f"#{r:02x}{g:02x}{b:02x}"
    return out + (f"{round(a * 255):02x}" if a < 1 else "")


def from_hex(hexcolor: str) -> str:
    """Hex -> the canonical oklch string (used to author today's looks exactly)."""
    h = hexcolor.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    lr, lg, lb = _dec(r), _dec(g), _dec(b)
    lc = 0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb
    mc = 0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb
    sc = 0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb
    l_, m_, s_ = (math.copysign(abs(x) ** (1 / 3), x) for x in (lc, mc, sc))
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    A = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    B = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    C = math.hypot(A, B)
    H = math.degrees(math.atan2(B, A)) % 360 if C > 1e-4 else 0.0
    return fmt(L, round(C, 4), round(H, 3))


def lum_lab(lab: Lab) -> float:
    r, g, b = (_enc(x) for x in _lab_to_lin(lab))
    return 0.2126 * _dec(r) + 0.7152 * _dec(g) + 0.0722 * _dec(b)


def lum(value: str) -> float:
    return lum_lab(to_lab(value))


def ratio_l(l1: float, l2: float) -> float:
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def ratio(a: str, b: str) -> float:
    return ratio_l(lum(a), lum(b))


def mix_lab(a: str, b: str, t: float) -> Lab:
    """color-mix(in oklab, a t, b): t is a's share."""
    A, B = to_lab(a), to_lab(b)
    return tuple(A[i] * t + B[i] * (1 - t) for i in range(3))  # type: ignore[return-value]


def mix(a: str, b: str, t: float) -> str:
    L, A, B = mix_lab(a, b, t)
    C = math.hypot(A, B)
    H = math.degrees(math.atan2(B, A)) % 360 if C > 1e-4 else 0.0
    return fmt(L, round(C, 4), round(H, 3))


def with_alpha(value: str, a: float) -> str:
    L, C, H, _ = parse(value)
    return fmt(L, C, H, a)


def over(fg: str, bg: str) -> str:
    """A translucent colour composited over an opaque one (in oklab, as mixing)."""
    a = parse(fg)[3]
    if a >= 1:
        return fg
    L, C, H, _ = parse(fg)
    return mix(fmt(L, C, H), bg, a)


def lightness(value: str) -> float:
    return parse(value)[0] * 100


def is_dark(value: str) -> bool:
    return parse(value)[0] < 0.5
