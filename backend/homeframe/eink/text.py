"""Text in more than one script: which face draws what, in which order.

The face's own faces (Inter, a theme's display face) have no Arabic. A line
with Arabic in it is cut into runs:

  face       Arabic letters (and the spaces, digits and marks between them,
             which Noto Sans Arabic has) go to Noto Sans Arabic at the base
             face's size and weight; everything else stays in the base face,
             so a Latin name in an Arabic sentence is still Inter;
  order      the Unicode bidirectional algorithm (UAX #9) for one paragraph
             with no explicit embeddings, from each character's bidi class
             (`unicodedata`): levels, then the runs reordered for display;
  shaping    each Arabic run is drawn by raqm (HarfBuzz + FriBiDi) with its
             direction and language, so its letters join; measuring uses the
             same engine, so fitting and wrapping see the drawn width.

raqm is a system library Pillow loads when it is there (the production image
has it). Without it the Arabic runs still use the Arabic face, in reading
order (reversed for a right-to-left run), but unjoined: legible enough for a
test machine, not what a house should see.

A line with no Arabic in it never comes here: it is drawn by the base face
alone exactly as before, so the English faces are unchanged to the pixel.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont, features

FONT_DIR = Path(__file__).parent / "fonts"

#: Whether Pillow can shape (libraqm, with FriBiDi, loaded).
RAQM = bool(features.check_feature("raqm"))

# The ranges Noto Sans Arabic draws: Arabic, its supplement, extended-A/B, and
# the presentation forms.
_ARABIC = ((0x0600, 0x06FF), (0x0750, 0x077F), (0x0870, 0x08FF), (0xFB50, 0xFDFF),
           (0xFE70, 0xFEFF))
# Not Arabic, but in Noto Sans Arabic too: kept in an Arabic run rather than
# splitting it (a space between two Arabic words, a time's colon).
_SHARED = frozenset(" 0123456789:.,!?()-/‌‍‎‏؜")
_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")
_NEUTRAL = frozenset({"ON", "WS", "B", "S", "BN"})
# Marks that steer the order (LRM, RLM, ALM) and draw nothing.
CONTROLS = "\u200e\u200f\u061c"
_NO_CONTROLS = str.maketrans("", "", CONTROLS)


def plain(text: str) -> str:
    """`text` without its direction marks: for a face that has no glyph for them."""
    return text.translate(_NO_CONTROLS) if any(c in text for c in CONTROLS) else text


def is_arabic(ch: str) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _ARABIC)


def has_arabic(text: str) -> bool:
    return any(is_arabic(ch) for ch in text)


@lru_cache(maxsize=64)
def arabic_font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    """Noto Sans Arabic at `size`, shaped by raqm where Pillow has it."""
    name = "NotoSansArabic-Bold.ttf" if bold else "NotoSansArabic-Regular.ttf"
    engine = ImageFont.Layout.RAQM if RAQM else ImageFont.Layout.BASIC
    return ImageFont.truetype(str(FONT_DIR / name), max(6, size), layout_engine=engine)


def _is_bold(f: ImageFont.FreeTypeFont) -> bool:
    tagged = getattr(f, "hf_bold", None)
    if tagged is not None:
        return bool(tagged)
    try:
        return "bold" in (f.getname()[1] or "").lower()
    except Exception:  # noqa: BLE001 - a face without a name is a regular one
        return False


# --- the bidirectional algorithm, one paragraph ---------------------------------


def _classes(text: str) -> list[str]:
    out = []
    for ch in text:
        c = unicodedata.bidirectional(ch) or "L"
        if c in ("LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"):
            c = "ON"  # no explicit embeddings here: the face writes none
        out.append(c)
    return out


def first_strong(text: str) -> bool | None:
    """True for right to left, False for left to right, None when nothing says."""
    for c in _classes(text):
        if c == "L":
            return False
        if c in ("R", "AL"):
            return True
    return None


def levels(text: str, rtl: bool) -> list[int]:
    """Each character's embedding level (UAX #9 W1-W7, N1-N2, I1-I2, L1)."""
    base = 1 if rtl else 0
    sos = "R" if rtl else "L"
    t = _classes(text)
    n = len(t)
    # W1: a mark takes the class of what it marks.
    for i in range(n):
        if t[i] == "NSM":
            t[i] = t[i - 1] if i and t[i - 1] not in _NEUTRAL else (sos if i == 0 else "ON")
    # W2, W3: European digits after Arabic letters are Arabic numbers; AL is R.
    last = sos
    for i in range(n):
        if t[i] in ("L", "R", "AL"):
            last = t[i]
        elif t[i] == "EN" and last == "AL":
            t[i] = "AN"
    t = ["R" if c == "AL" else c for c in t]
    # W4: one separator between two numbers of a kind joins them.
    for i in range(1, n - 1):
        if t[i] == "ES" and t[i - 1] == t[i + 1] == "EN":
            t[i] = "EN"
        elif t[i] == "CS" and t[i - 1] == t[i + 1] and t[i - 1] in ("EN", "AN"):
            t[i] = t[i - 1]
    # W5: terminators (°, %) next to European digits are part of them.
    i = 0
    while i < n:
        if t[i] == "ET":
            j = i
            while j < n and t[j] == "ET":
                j += 1
            if (i > 0 and t[i - 1] == "EN") or (j < n and t[j] == "EN"):
                for k in range(i, j):
                    t[k] = "EN"
            i = j
        else:
            i += 1
    # W6: what separators are left are neutral.
    t = ["ON" if c in ("ES", "ET", "CS") else c for c in t]
    # W7: European digits after Latin text are Latin.
    last = sos
    for i in range(n):
        if t[i] in ("L", "R"):
            last = t[i]
        elif t[i] == "EN" and last == "L":
            t[i] = "L"
    # N1, N2: neutrals between two of a direction take it; the rest the paragraph's.
    i = 0
    while i < n:
        if t[i] in _NEUTRAL:
            j = i
            while j < n and t[j] in _NEUTRAL:
                j += 1
            before = sos if i == 0 else ("R" if t[i - 1] in ("R", "EN", "AN") else "L")
            after = sos if j == n else ("R" if t[j] in ("R", "EN", "AN") else "L")
            fill = before if before == after else sos
            for k in range(i, j):
                t[k] = fill
            i = j
        else:
            i += 1
    # I1, I2.
    out = []
    for c in t:
        if base == 0:
            out.append(1 if c == "R" else 2 if c in ("AN", "EN") else 0)
        else:
            out.append(2 if c in ("L", "EN", "AN") else 1)
    # L1: trailing white space goes back to the paragraph's level.
    k = n - 1
    while k >= 0 and unicodedata.bidirectional(text[k]) in ("WS", "B", "S", "BN"):
        out[k] = base
        k -= 1
    return out


# --- runs ------------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    # The run's characters in logical order, as raqm takes them.
    text: str
    font: ImageFont.FreeTypeFont
    rtl: bool
    shaped: bool

    def kwargs(self) -> dict:
        """What Pillow's text calls need to lay this run out."""
        if not self.shaped:
            return {}
        return {"direction": "rtl" if self.rtl else "ltr", "language": "ar"}

    @property
    def drawn(self) -> str:
        """The characters as handed to Pillow: unshaped right-to-left runs are
        put in display order (and their brackets mirrored) here."""
        if self.rtl and not self.shaped:
            return self.text[::-1].translate(_MIRROR)
        return self.text

    def length(self) -> float:
        return self.font.getlength(self.drawn, **self.kwargs())


def runs(text: str, base: ImageFont.FreeTypeFont, rtl: bool) -> list[Run]:
    """`text` as runs in display order (left to right), each in one face and
    one direction. `rtl` is the paragraph's direction when the text has none
    of its own to say."""
    strong = first_strong(text)
    paragraph_rtl = rtl if strong is None or rtl else strong
    lv = levels(text, paragraph_rtl)
    arabic = arabic_font(_is_bold(base), int(base.size))
    faces: list[bool] = []
    for i, ch in enumerate(text):
        if is_arabic(ch):
            faces.append(True)
        elif ch in _SHARED and i and faces[i - 1]:
            faces.append(True)
        else:
            faces.append(False)
    # A shared character before the Arabic it leads into ("(" or a digit) too.
    for i in range(len(text) - 2, -1, -1):
        if not faces[i] and text[i] in _SHARED and faces[i + 1] and text[i] != " ":
            faces[i] = True
    pieces: list[tuple[int, bool, str]] = []
    for i, ch in enumerate(text):
        if ch in CONTROLS:
            continue  # it has done its work on the levels
        if pieces and pieces[-1][0] == lv[i] and pieces[-1][1] == faces[i]:
            level, face, chars = pieces[-1]
            pieces[-1] = (level, face, chars + ch)
        else:
            pieces.append((lv[i], faces[i], ch))
    # L2: from the highest level down to the lowest odd one, reverse every
    # stretch of runs at that level or above.
    if pieces:
        top = max(p[0] for p in pieces)
        low = min(p[0] for p in pieces)
        low_odd = low if low % 2 else low + 1
        for level in range(top, low_odd - 1, -1):
            i = 0
            while i < len(pieces):
                if pieces[i][0] >= level:
                    j = i
                    while j < len(pieces) and pieces[j][0] >= level:
                        j += 1
                    pieces[i:j] = pieces[i:j][::-1]
                    i = j
                else:
                    i += 1
    out = []
    for level, face, chars in pieces:
        f = arabic if face else base
        out.append(Run(chars, f, bool(level % 2), shaped=face and RAQM))
    return out


def length(text: str, f: ImageFont.FreeTypeFont, rtl: bool = False) -> float:
    """How wide `text` is drawn in `f` (and the Arabic face where it needs it)."""
    if not has_arabic(text):
        return f.getlength(plain(text))
    return sum(run.length() for run in runs(text, f, rtl))
