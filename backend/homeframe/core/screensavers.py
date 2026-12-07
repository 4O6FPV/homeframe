"""Applying screensaver profiles (models/screensaver.py) to every kind of screen.

One profile, three readers:
- a wall's idle timer and resting look (its ScreenPolicy idle fields are
  written from the profile, so the scheduler and the agent read them as
  before);
- the photos: a window board's background album list and the photo-frame
  manifest are the profile's albums, per wall;
- a TV's `screensaver` config block, filled from its profile when the TV
  fetches its config (the TV app is unchanged).
"""

from __future__ import annotations

import hashlib
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.screensaver import Screensaver

log = get_logger(__name__)


def wall_idle(profile: Screensaver) -> dict[str, Any]:
    """The ScreenPolicy idle fields a wall wears for this profile."""
    return {
        "idle_seconds": profile.start_after_minutes * 60 if profile.enabled else 0,
        "idle_mode": "photos" if profile.style == "frame" else "ambient",
    }


def apply_to_walls(ctx: Any, only: str | None = None) -> list[str]:
    """Write each wall's idle fields from its profile; returns the walls changed.

    `only` limits it to the walls using that profile (after a profile edit)."""
    changed = []
    for panel in ctx.panels.list():
        if getattr(panel, "frame", None) is not None:
            # A Frame's idle is its presence setting (core/frames.py), never
            # the screensaver's: it has no board to rest from.
            continue
        profile = ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))
        if only and profile.id != only:
            continue
        want = wall_idle(profile)
        if all(getattr(panel.screen, k) == v for k, v in want.items()):
            continue
        ctx.panels.update(panel.id, {"screen": {**panel.screen.model_dump(mode="json"), **want}})
        changed.append(panel.id)
    if changed:
        ctx.screens.refresh_watched_soon()
        log.info("screensaver_applied", walls=changed)
    return changed


def board_for_wall(record: dict[str, Any], profile: Screensaver,
                   albums: list[str] | None = None) -> dict[str, Any]:
    """A window board as one wall should draw it: its album background is the
    wall's screensaver photos, rotating at the profile's pace unless the board
    sets its own `rotate_minutes` (runtime/backgrounds.js decides). The
    after-dark variant too, when it is an album. `albums`: the wall's own
    plan's (its room's photos, a "same as": core/frames.py `photo_plan`)
    where that is not the profile's."""
    background = record.get("background") or {}

    def wall(bg: dict[str, Any]) -> dict[str, Any]:
        return {**bg, "value": ",".join(albums or profile.albums or ["bundled"]),
                "interval_seconds": profile.interval_seconds}

    night = background.get("night_variant")
    night_album = isinstance(night, dict) and night.get("kind") == "album"
    if background.get("kind") != "album" and not night_album:
        return record
    out = wall(background) if background.get("kind") == "album" else {**background}
    if night_album:
        out["night_variant"] = wall(night)
    return {**record, "background": out}


def manifest_refs(refs: list[str]) -> list[dict[str, str]]:
    """Picture refs as the photo frame's manifest: stable shuffled order, served by
    /api/wallpapers."""
    ordered = sorted(refs, key=lambda ref: hashlib.sha256(ref.encode()).hexdigest())
    return [
        {"id": ref.replace("/", "_"), "url": f"/api/wallpapers/img/{ref}?size=hd"}
        for ref in ordered
    ]


def tv_block(profile: Screensaver, current: dict[str, Any] | None) -> dict[str, Any]:
    """A TV's `screensaver` config block from its profile (other keys it has are kept)."""
    return {
        **(current or {}),
        "albums": profile.albums or ["bundled"],
        "interval_seconds": profile.interval_seconds,
        "effect": profile.effect,
        # The TV app has no "off": a day-long timeout is the nearest thing.
        "timeout_minutes": profile.start_after_minutes if profile.enabled else 1440,
        "show_weather": profile.show_weather,
        "show_next_event": profile.show_next_event,
        "memories": profile.memories,
        # Immich people whose photos it never shows (#83): left out here, by
        # the server, before the TV gets its list (tv/tv_api.py).
        "leave_out": list(getattr(profile, "leave_out", []) or []),
    }
