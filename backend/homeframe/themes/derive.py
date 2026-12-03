"""A theme, compiled for the screens: custom-property values and attributes.

The runtime (frontend core/world.js) writes `base` once and each stage's map
under that stage's selector, and puts `attrs` on the root as data-attributes,
which select the variants (runtime/css/themes/). Values are sRGB hex: every
panel, webview and the TV's Compose theme reads hex; the OKLCH source stays
the theme's.

Derived tokens (a second card, the raised card, the border, the ink on an
alert fill, the ink over a photograph, the glyph on a hue disc) are computed
here from paper, card and ink unless the theme names them, so a theme cannot
break the scale by leaving one out.
"""

from __future__ import annotations

from homeframe.themes import color as C
from homeframe.themes.schema import HUES, SEASONS, STAGES, Stage, StagePatch, Theme

# Every stack falls to Noto Sans Arabic for Arabic letters, right after its own
# face (none of the theme faces has them): the runtime vendors it with a
# unicode-range (frontend runtime/css/tokens/fonts.css), so it is fetched only
# when Arabic is on the glass.
_ARABIC = "'Noto Sans Arabic'"
_SANS = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
FONT_STACKS = {
    "plus-jakarta-sans": f"'Plus Jakarta Sans', {_ARABIC}, " + _SANS,
    "geist": f"'Geist', {_ARABIC}, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif",
    "geist-mono": f"'Geist Mono', ui-monospace, 'SF Mono', Menlo, Consolas, {_ARABIC}, monospace",
    "newsreader": f"'Newsreader', {_ARABIC}, Georgia, 'Times New Roman', serif",
    "atkinson-hyperlegible-next": f"'Atkinson Hyperlegible Next', {_ARABIC}, " + _SANS,
    "fredoka": f"'Fredoka', {_ARABIC}, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif",
    "cormorant-garamond": f"'Cormorant Garamond', {_ARABIC}, Georgia, 'Times New Roman', serif",
}

#: Motion personalities (lead decision 8): calm 220 ms (the runtime's own
#: rhythm, root.css), snappy 140 ms with a
#: slight overshoot on press, minimal fades only (the variant CSS drops the
#: transforms). Reduced motion is honored by root.css whatever the theme.
MOTION = {
    "calm": {
        "--hd-motion-fast": "140ms",
        "--hd-motion-base": "220ms",
        "--hd-motion-slow": "420ms",
        "--hd-motion-exit": "140ms",
        "--hd-ease": "cubic-bezier(0.2, 0.7, 0.3, 1)",
        "--th-ease-press": "cubic-bezier(0.2, 0.7, 0.3, 1)",
    },
    "snappy": {
        "--hd-motion-fast": "100ms",
        "--hd-motion-base": "140ms",
        "--hd-motion-slow": "280ms",
        "--hd-motion-exit": "100ms",
        "--hd-ease": "cubic-bezier(0.2, 0.8, 0.2, 1)",
        "--th-ease-press": "cubic-bezier(0.34, 1.4, 0.64, 1)",
    },
    "minimal": {
        "--hd-motion-fast": "120ms",
        "--hd-motion-base": "180ms",
        "--hd-motion-slow": "240ms",
        "--hd-motion-exit": "120ms",
        "--hd-ease": "linear",
        "--th-ease-press": "linear",
    },
}
DENSITY = {"compact": (7, 11, 12), "comfortable": (10, 14, 14), "spacious": (14, 18, 20)}
HUE_VAR = {
    "light": "--hue-light",
    "cover": "--hue-cover",
    "presence": "--hue-presence",
    "camera": "--hue-camera",
    "climate": "--hue-climate",
    "media": "--hue-media",
}


def _hex(v: str) -> str:
    return C.hex_of(v)


def _best(fg_options: list[str], bg: str) -> str:
    return max(fg_options, key=lambda f: C.ratio(f, bg))


_WHITE = "oklch(100% 0 0)"
#: The quiet ink over a photograph (a recipe's servings, a camera's "Live") is
#: the ink at this alpha: still 4.5:1 on the photo scrim at its lightest
#: (contrast.py, "Quiet ink on a white photo").
ON_PHOTO_DIM = 0.9


def on_photo(s: Stage) -> str:
    """The ink over a photograph: the theme's own, else white with a tenth of
    the stage's lightest color in it, so it is the theme's white and still
    light on the photo scrim in every stage. The scrim never flips with the
    theme, so neither may this: the window's ink, dark on a light theme, put
    dark titles on dark scrims (#100)."""
    if s.on_photo:
        return s.on_photo
    lightest = max((s.paper, s.card, s.ink), key=C.lum)
    return C.mix(lightest, _WHITE, 0.1)


def stage_vars(s: Stage) -> dict[str, str]:
    paper, card, ink = s.paper, s.card, s.ink
    out = {
        "--hd-bg": paper,
        "--hd-bg-accent": s.paper_2 or C.mix(ink, paper, 0.04),
        "--hd-surface": card,
        "--hd-surface-2": s.card_2 or C.mix(ink, card, 0.06),
        "--hd-surface-raised": s.card_raised or C.mix(ink, card, 0.03),
        "--hd-text": ink,
        "--hd-text-dim": s.dim,
        "--hd-accent": s.accent,
        "--hd-accent-ink": s.on_accent,
        "--hd-accent-text": s.accent_text or s.accent,
        "--hd-ok": s.ok,
        "--hd-alert": s.alert,
        "--hd-alert-ink": s.on_alert or _best([paper, ink, card], s.alert),
        "--hd-ink-on-photo": on_photo(s),
        "--hd-ink-on-photo-dim": C.with_alpha(on_photo(s), ON_PHOTO_DIM),
        "--hd-border": s.border or C.with_alpha(ink, 0.12),
        "--th-rule": s.rule or s.border or C.with_alpha(ink, 0.12),
        "--th-glyph": _best([ink, card], C.mix(s.hues.light, s.hues.media, 0.5)),
    }
    for h in HUES:
        out[HUE_VAR[h]] = getattr(s.hues, h)
    for key, var in (
        ("band", "--th-band"),
        ("band_ink", "--th-band-ink"),
        ("field_1", "--th-field-1"),
        ("field_2", "--th-field-2"),
        ("art_1", "--th-art-1"),
        ("art_2", "--th-art-2"),
        ("art_3", "--th-art-3"),
        ("photo_tint", "--th-photo-tint"),
    ):
        if getattr(s, key):
            out[var] = getattr(s, key)
    return {k: _hex(v) for k, v in out.items()}


def patched(s: Stage, patch: StagePatch) -> Stage:
    data = s.model_dump()
    data.update({k: v for k, v in patch.model_dump(exclude_none=True).items()})
    return Stage.model_validate(data)


def with_season(theme: Theme, season: str) -> Theme:
    """The theme as it is in `season` (Seasons): each stage patched."""
    seasons = theme.tokens.seasons
    if not seasons:
        return theme
    out = theme.model_copy(deep=True)
    for stage, patch in getattr(seasons, season).stages.items():
        setattr(out.tokens.stages, stage, patched(getattr(out.tokens.stages, stage), patch))
    return out


def base_vars(theme: Theme) -> dict[str, str]:
    t = theme.tokens
    ty = t.type
    lad = t.radius.ladder or [t.radius.tile * f for f in (1.125, 1, 0.875, 0.75, 0.625)]
    gap, pad, pad_tv = DENSITY[t.density]
    uses_mono = "geist-mono" in (ty.body, ty.display)
    out = {
        "--hd-font-family": FONT_STACKS[ty.body],
        "--hd-font-display": FONT_STACKS[ty.display],
        "--hd-display-weight": str(ty.display_weight),
        "--hd-display-tracking": f"{ty.display_tracking:g}em",
        "--hd-body-weight": str(ty.body_weight),
        # Names beside thin figures step down a weight (Bloom's 500).
        "--hd-name-weight": "500" if ty.display_weight < 400 else "600",
        # The few places a value is code or a figure: the theme's mono face
        # where it has one, else its text face. Never a third face: Geist Mono
        # under every Geist theme and the system's monospace under the rest
        # put a face in notes and messages the theme never named (#53).
        "--hd-mono": FONT_STACKS["geist-mono"] if uses_mono else FONT_STACKS[ty.body],
        "--th-type-scale": f"{t.switches.type_scale:g}",
        "--th-tint": f"{t.switches.tile_tint:g}%",
        "--th-bw": f"{t.switches.border_width:g}px",
    }
    # Comfortable is the runtime's own rhythm (root.css, and every profile's
    # tighter steps below it): only the other densities say anything.
    if t.density != "comfortable":
        out["--hd-gap"] = f"{gap}px"
        out["--hd-tile-pad"] = f"calc({pad}px * var(--hd-scale))"
    for name, px in zip(
        ("--hd-radius-lg", "--hd-radius", "--hd-radius-sm", "--hd-radius-row", "--hd-radius-chip"),
        lad,
        strict=True,
    ):
        out[name] = f"calc({px:g}px * var(--hd-scale))"
    out.update(MOTION[t.motion])
    if t.night_ink:
        out["--hd-night-ink"] = _hex(t.night_ink)
    return out


def attrs(theme: Theme) -> dict[str, str]:
    v, sw = theme.variants, theme.tokens.switches
    # Figures (the clocks, the big numbers) wear the theme's display face when
    # it says something the runtime's own figure weights do not: a second
    # family, or a weight other than the default 600.
    ty = theme.tokens.type
    figures = "themed" if (ty.display != ty.body or ty.display_weight != 600) else "default"
    return {
        "world": theme.id,
        "chrome": v.chrome,
        "surface": v.surface,
        "art": v.art,
        "icons": v.icons,
        "icon-weight": v.icon_weight,
        "icon-disc": "1" if sw.icon_disc else "0",
        "clock": v.clock,
        "viz": v.viz,
        "spark": "1" if v.sparklines else "0",
        "status": v.status,
        "motion": theme.tokens.motion,
        "night-face": v.night_face,
        "night-framed": "1" if v.night_framed else "0",
        "rest-face": v.rest_face,
        "layout": v.layout,
        "window": v.window,
        "sheets": v.sheets,
        "value-text": sw.value_text,
        "density": theme.tokens.density,
        "figures": figures,
    }


def fonts(theme: Theme) -> list[str]:
    ty = theme.tokens.type
    # Its two faces and no other (#53): --hd-mono is one of them.
    return [ty.body] + ([ty.display] if ty.display != ty.body else [])


def compile_theme(theme: Theme) -> dict:
    """Everything a screen needs to wear `theme`; the season patches too, so a
    panel connected for weeks turns with the year on its own."""
    stages = {name: stage_vars(getattr(theme.tokens.stages, name)) for name in STAGES}
    seasons = None
    if theme.tokens.seasons:
        seasons = {}
        for season in SEASONS:
            st = with_season(theme, season)
            full = {name: stage_vars(getattr(st.tokens.stages, name)) for name in STAGES}
            seasons[season] = {
                "name": getattr(theme.tokens.seasons, season).name,
                "stages": {
                    n: {k: v for k, v in full[n].items() if stages[n].get(k) != v} for n in STAGES
                },
            }
    return {
        "id": theme.id,
        "name": theme.name,
        "attrs": attrs(theme),
        "base": base_vars(theme),
        "stages": stages,
        "seasons": seasons,
        "fonts": fonts(theme),
        "photo": theme.photo,
        "devices": theme.devices.model_dump(mode="json"),
    }


def catalog_fixture() -> dict:
    """Every shipped theme compiled, for the screens' crawl harness and the
    admin's offline previews (frontend/src/harness/themes.json). Written by
    `python -m homeframe.themes.derive`; a test keeps it in step."""
    from homeframe.themes.store import ORDER, shipped

    return {tid: compile_theme(shipped()[tid][0]) for tid in ORDER if tid in shipped()}


if __name__ == "__main__":  # pragma: no cover - a writer, checked by its test
    import json
    import sys
    from pathlib import Path

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "../frontend/src/harness/themes.json")
    out.write_text(json.dumps(catalog_fixture(), indent=1, sort_keys=True) + "\n")
    print(out)
