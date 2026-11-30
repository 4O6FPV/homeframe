"""A theme as the TV app wears it: the compact `world` in a TV's config bundle.

The TV (tv-app, Jetpack Compose) has no CSS: it reads hex colours per stage,
the faces by id, the radius in px, the motion personality and the axes, and
maps them onto its own `Look` (tv-app HomeUi.kt `lookFor`). An app that does
not know `world` ignores it and keeps the legacy `theme`/`accent` fields, and
a TV sent no `world` (an old server) draws exactly as it always has.

Seasons are resolved here (the TV has no season logic): the world sent is the
theme as it is this season, northern hemisphere, the walls' default. A config
is resent at least daily (the trip countdown's midnight push), so a TV turns
with the year within a day.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

from homeframe.themes import color as C
from homeframe.themes.derive import stage_vars, with_season
from homeframe.themes.schema import HUES, SEASONS, STAGES, Theme

VERSION = 1

#: The stage palette's keys on the wire, from the runtime's custom properties.
_KEYS = (
    ("bg", "--hd-bg"),
    ("bg2", "--hd-bg-accent"),
    ("surface", "--hd-surface"),
    ("surface2", "--hd-surface-2"),
    ("raised", "--hd-surface-raised"),
    ("ink", "--hd-text"),
    ("dim", "--hd-text-dim"),
    ("accent", "--hd-accent"),
    ("accent_ink", "--hd-accent-ink"),
    ("accent_text", "--hd-accent-text"),
    ("alert", "--hd-alert"),
    ("alert_ink", "--hd-alert-ink"),
    ("ok", "--hd-ok"),
    ("border", "--hd-border"),
    ("field1", "--th-field-1"),
    ("field2", "--th-field-2"),
)
_AXES = (
    "chrome",
    "surface",
    "status",
    "window",
    "clock",
    "viz",
    "icons",
    "night_face",
    "rest_face",
    "layout",
)


def season_of(day: _dt.date) -> str:
    """Meteorological, northern hemisphere: frontend core/world.js seasonOf."""
    m = day.month - 1
    north = 0 if (m == 11 or m <= 1) else 1 if m <= 4 else 2 if m <= 7 else 3
    return SEASONS[north]


def _stage(theme: Theme, name: str) -> dict[str, Any]:
    s = getattr(theme.tokens.stages, name)
    v = stage_vars(s)
    out: dict[str, Any] = {k: v[var] for k, var in _KEYS if var in v}
    out["hues"] = {h: v[f"--hue-{h}"] for h in HUES}
    # Which way the stage's ground goes, so the TV knows whether its palette
    # can sit on the photo's dark scrims (window "photos") as it is.
    out["dark"] = C.is_dark(s.paper)
    return out


def tv_world(theme: Theme, *, today: _dt.date | None = None) -> dict[str, Any]:
    season = None
    if theme.tokens.seasons:
        season = season_of(today or _dt.date.today())
        theme = with_season(theme, season)
    t = theme.tokens
    lad = t.radius.ladder or [t.radius.tile * f for f in (1.125, 1, 0.875, 0.75, 0.625)]
    tv = theme.devices.tv
    variants = theme.variants.model_dump()
    axes = {a: variants[a] for a in _AXES}
    if tv.layout:
        axes["layout"] = tv.layout
    return {
        "v": VERSION,
        "id": theme.id,
        "name": theme.name,
        "season": season,
        "stages": {name: _stage(theme, name) for name in STAGES},
        "fonts": {
            "body": t.type.body,
            "display": t.type.display,
            "display_weight": t.type.display_weight,
        },
        "radius": {"tile": lad[1], "large": lad[0], "small": lad[2], "chip": lad[4]},
        "motion": t.motion,
        "axes": axes,
        "tv": {
            "type_scale": tv.type_scale,
            "focus_ring": tv.focus_ring,
            "density": tv.density,
        },
    }
