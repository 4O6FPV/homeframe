"""One-time move to one picture library and screensaver profiles (2026-10-29).

1. (Done on the one house that had it, and since removed with the old photo
   store: the panels' "Photo frame" album was copied into the library as the
   album "Family photos".)
2. Profiles are made from what each screen does today, so nothing on a wall or
   a TV changes on the day: the walls' rest, the living-room tablet's photo
   frame, the TVs' slideshow. They can be merged afterwards in the admin.

Each step records itself in the config collection and never runs twice.
"""

from __future__ import annotations

import json
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.core.screensavers import apply_to_walls
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.models.screensaver import DEFAULT_SCREENSAVER, Screensaver
from homeframe.tv import store as db

log = get_logger(__name__)

MARKER = "pictures_migration"
FAMILY = "family"


def _config(ctx: Any):
    return ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)


def _done(ctx: Any) -> dict[str, Any]:
    config = _config(ctx)
    return config.get(MARKER) if config.exists(MARKER) else {}


def _mark(ctx: Any, **steps: Any) -> None:
    _config(ctx).put(MARKER, {**_done(ctx), **steps})


def make_profiles(ctx: Any) -> list[str]:
    """Profiles from today's screens, assigned to them; returns the ids made."""
    if _done(ctx).get("profiles") or ctx.screensavers.list():
        return []
    family = [FAMILY] if db.q("select id from albums where id = ?", FAMILY) else []
    panels = ctx.panels.list()
    walls = [p for p in panels if p.screen.idle_mode != "photos"]
    frames = [p for p in panels if p.screen.idle_mode == "photos"]
    wall_albums: list[str] = []
    for board in ctx.dashboards.list_published():
        bg = (board.to_record().get("background") or {})
        if bg.get("kind") == "album":
            wall_albums += [
                a for a in str(bg.get("value", "")).split(",") if a and a not in wall_albums
            ]
    idle = sorted(p.screen.idle_seconds for p in walls if p.screen.idle_seconds) or [600]
    made = []
    ctx.screensavers.put(Screensaver(
        id=DEFAULT_SCREENSAVER, name="Walls", style="window",
        albums=wall_albums or family, start_after_minutes=max(1, idle[0] // 60),
        # The walls' photo has changed every 15 minutes (runtime/backgrounds.js).
        interval_seconds=900, effect="crossfade"))
    made.append(DEFAULT_SCREENSAVER)
    if frames:
        ctx.screensavers.put(
            Screensaver(
                id="photo-frame",
                name="Photo frame",
                style="frame",
                albums=family,
                # 45 s a photo: the photo frame's fixed dwell until now (runtime/photoframe.js).
                start_after_minutes=max(1, frames[0].screen.idle_seconds // 60),
                interval_seconds=45,
                effect="crossfade",
            )
        )
        made.append("photo-frame")
        for panel in frames:
            ctx.panels.update(panel.id, {"screensaver_id": "photo-frame"})
    tvs = db.q("select id, config from tvs")
    if tvs:
        savers = [json.loads(t["config"]).get("screensaver", {}) for t in tvs]
        first = savers[0]
        albums: list[str] = []
        for s in savers:
            albums += [a for a in s.get("albums", ["bundled"]) if a not in albums]
        ctx.screensavers.put(Screensaver(
            id="tvs", name="TVs", style="frame", albums=albums or ["bundled"],
            memories=any(s.get("memories") for s in savers),
            start_after_minutes=int(first.get("timeout_minutes", 10)),
            interval_seconds=int(first.get("interval_seconds", 20)),
            effect=first.get("effect", "crossfade_pan"),
            show_weather=bool(first.get("show_weather", True)),
            show_next_event=bool(first.get("show_next_event", True))))
        made.append("tvs")
        for t in tvs:
            cfg = json.loads(t["config"])
            cfg["screensaver_id"] = "tvs"
            db.x("update tvs set config = ? where id = ?", json.dumps(cfg), t["id"])
    apply_to_walls(ctx)
    _mark(ctx, profiles=made)
    log.info("screensaver_profiles_made", profiles=made)
    return made


def run(ctx: Any) -> None:
    make_profiles(ctx)
