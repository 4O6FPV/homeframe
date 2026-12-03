"""Contrast, measured, and "Fix contrast" (ADMIN-UX-PLAN §8.2).

The rules, per stage:
  ink on paper and on card      >= 7:1 (night 4.5:1)
  dim ink on paper and on card  >= 4.5:1
  accent as text (paper, card)  >= 4.5:1
  text on the accent            >= 4.5:1 (pills and chips are bold, so AA large,
                                   3:1, is the floor; under 4.5 is a warning)
  alert and ok as text on card  >= 4.5:1
  hues as value text on card    >= 4.5:1 where value text is the hue, else 3:1
                                   (non-text graphics: icons, bars, dots)
  ink on a tinted tile          >= the ink target
  ink on the band (Linen)       >= 4.5:1 (it carries the clock, large text)
  ink on glass, worst case      >= the ink target (glass at 78% over the photo tint)
  night ink                     <= 70% lightness
  ink on photos (and its quiet  >= 4.5:1 on the photo scrim at its lightest
  step) over a white photo and     under words, and over a black photo
  a black one
Every number is from color.py: OKLCH -> sRGB -> WCAG 2. Ink on photos is
composited in sRGB, as the glass composites it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from homeframe.themes import color as C
from homeframe.themes.derive import ON_PHOTO_DIM, on_photo
from homeframe.themes.schema import HUES, STAGES, Stage, Theme

#: The photo scrim (frontend tokens/root.css --hd-win-photo-scrim) and the
#: lightest it may be anywhere words sit on it. Every scrim under ink on a
#: photograph holds at least this alpha where the words are: .72 on the recipe
#: card and under the recipe and meal heads' words, .62 of black under a
#: camera tile's name (a shade darker than .62 of this). Measured on the glass
#: over white and black photos (#100).
PHOTO_SCRIM = (6, 9, 13)
PHOTO_SCRIM_FLOOR = 0.62


def _rgb(value: str) -> tuple[float, float, float]:
    h = C.hex_of(value)[1:7]
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _over(fg: tuple, a: float, bg: tuple) -> tuple:
    """`fg` at alpha `a` over `bg`, in sRGB as a browser composites it."""
    return tuple(f * a + b * (1 - a) for f, b in zip(fg, bg, strict=True))


def _lum_rgb(rgb: tuple) -> float:
    def lin(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def on_photo_ratio(ink: str, alpha: float, photo: tuple) -> float:
    """Ink (at `alpha`) on the photo scrim at its floor over a `photo` color."""
    ground = _over(PHOTO_SCRIM, PHOTO_SCRIM_FLOOR, photo)
    return C.ratio_l(_lum_rgb(_over(_rgb(ink), alpha, ground)), _lum_rgb(ground))


@dataclass
class Pair:
    stage: str
    name: str
    tok: str  # the token "Fix" moves
    ratio: float
    need: float
    ok: bool
    warn: bool = False

    def as_dict(self) -> dict:
        return {
            "stage": self.stage,
            "name": self.name,
            "token": self.tok,
            "ratio": round(self.ratio, 2),
            "need": self.need,
            "ok": self.ok,
            "warn": self.warn,
        }


@dataclass
class Report:
    pairs: list[Pair] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(p.ok for p in self.pairs)

    @property
    def failures(self) -> list[Pair]:
        return [p for p in self.pairs if not p.ok]

    def as_dict(self) -> dict:
        return {"ok": self.ok, "pairs": [p.as_dict() for p in self.pairs]}


def _min(fg: str, bgs: list[str]) -> float:
    return min(C.ratio(fg, C.over(b, bgs[0]) if C.parse(b)[3] < 1 else b) for b in bgs)


def check_stage(theme: Theme, name: str, s: Stage) -> list[Pair]:
    night = name == "night"
    need_ink = 4.5 if night else 7.0
    sw = theme.tokens.switches
    out: list[Pair] = []

    def add(label: str, tok: str, r: float, need: float, *, soft: float | None = None) -> None:
        if soft is not None and soft <= r < need:
            out.append(Pair(name, label, tok, r, need, True, warn=True))
        else:
            out.append(Pair(name, label, tok, r, need, r >= need))

    add("Ink on paper", "ink", C.ratio(s.ink, s.paper), need_ink)
    add("Ink on card", "ink", C.ratio(s.ink, s.card), need_ink)
    add("Dim ink", "dim", _min(s.dim, [s.card, s.paper]), 4.5)
    add("Accent as text", "accent_text", _min(s.accent_text or s.accent, [s.card, s.paper]), 4.5)
    add("Text on the accent", "on_accent", C.ratio(s.on_accent, s.accent), 4.5, soft=3.0)
    add("Alert as text", "alert", C.ratio(s.alert, s.card), 4.5)
    add("OK as text", "ok", C.ratio(s.ok, s.card), 4.5)
    if sw.value_text == "dim":
        # The hues are fills (discs, fields) under a glyph, never text: the
        # glyph (ink or card, whichever reads better) needs 3:1 on each.
        for h in HUES:
            hv = getattr(s.hues, h)
            add(
                f"Glyph on the {h} hue",
                f"hues.{h}",
                max(C.ratio(s.ink, hv), C.ratio(s.card, hv)),
                3.0,
            )
    else:
        hue_need = 4.5 if sw.value_text == "hue" else 3.0
        for h in HUES:
            add(f"{h.capitalize()} hue", f"hues.{h}", C.ratio(getattr(s.hues, h), s.card), hue_need)
    if sw.tile_tint and not night:
        t = sw.tile_tint / 100
        worst = min(
            C.ratio_l(C.lum(s.ink), C.lum_lab(C.mix_lab(getattr(s.hues, h), s.card, t)))
            for h in HUES
        )
        add("Ink on a tinted tile", "ink", worst, need_ink)
    if s.band and s.band_ink:
        add(
            "Ink on the band", "band_ink", C.ratio(s.band_ink, s.band), 4.5
        )  # the band carries the clock: large text
    if theme.variants.chrome == "glass" and s.photo_tint:
        glass = C.mix_lab(s.card, s.photo_tint, 0.78)
        add(
            "Ink on glass over the photo",
            "ink",
            C.ratio_l(C.lum(s.ink), C.lum_lab(glass)),
            need_ink,
        )
    ink = on_photo(s)
    white, black = (255, 255, 255), (0, 0, 0)
    add("Ink on a white photo", "on_photo", on_photo_ratio(ink, 1.0, white), 4.5)
    add("Quiet ink on a white photo", "on_photo", on_photo_ratio(ink, ON_PHOTO_DIM, white), 4.5)
    add("Ink on a black photo", "on_photo", on_photo_ratio(ink, 1.0, black), 4.5)
    if night:
        L = C.lightness(s.ink)
        out.append(Pair(name, "Night ink no brighter than 70%", "ink", L, 70.0, L <= 70.0005))
    return out


def check(theme: Theme) -> Report:
    rep = Report()
    for name in STAGES:
        rep.pairs.extend(check_stage(theme, name, getattr(theme.tokens.stages, name)))
    return rep


def _get(s: Stage, tok: str) -> str:
    if tok.startswith("hues."):
        return getattr(s.hues, tok[5:])
    return getattr(s, tok) or (s.accent if tok == "accent_text" else None)


def _set(s: Stage, tok: str, value: str) -> None:
    if tok.startswith("hues."):
        setattr(s.hues, tok[5:], value)
    else:
        setattr(s, tok, value)


def fix(theme: Theme) -> tuple[Theme, list[dict]]:
    """Nudge each failing tok's lightness 1% at a time until its pairs pass:
    lighter on a dark ground, darker on a light one; night ink is capped at
    70%. Returns a fixed copy and the before/after of every tok it moved."""
    fixed = theme.model_copy(deep=True)
    moves: list[dict] = []
    for name in STAGES:
        s = getattr(fixed.tokens.stages, name)
        for _ in range(3):  # tokens interact (ink also bounds night L): settle
            fails = [p for p in check_stage(fixed, name, s) if not p.ok]
            if not fails:
                break
            for tok in dict.fromkeys(p.tok for p in fails):
                before = _get(s, tok)
                if before is None:
                    continue
                L, Cc, H, a = C.parse(before)
                L *= 100
                dark = C.is_dark(s.paper)
                cap = (
                    70.0
                    if name == "night" and tok == "ink"
                    else (72.0 if name == "night" and tok != "on_photo" else 100.0)
                )
                cur = before
                for _step in range(100):
                    _set(s, tok, cur)
                    if all(p.ok for p in check_stage(fixed, name, s) if p.tok == tok):
                        break
                    if tok == "ink" and name == "night" and L > 70:
                        L = 70.0
                    elif tok == "on_accent":
                        L = L + 1 if C.lightness(s.accent) < 55 else L - 1
                    elif tok == "on_photo":
                        L = L + 1  # the scrim is dark in every stage
                    else:
                        L = L + 1 if dark else L - 1
                    L = max(0.0, min(cap, L))
                    cur = C.fmt(L / 100, Cc, H, a)
                if cur != before:
                    moves.append({"stage": name, "token": tok, "before": before, "after": cur})
    return fixed, moves
