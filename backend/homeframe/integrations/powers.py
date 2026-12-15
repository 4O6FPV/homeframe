"""What each integration powers in this house: "Photos on 3 screens",
"Music in 4 rooms", "Doorbell camera".

Each line is a `what` (the admin has its words, `admin.integrations.powers.*`)
and, where it counts something, `count`. `screens` is how many screens rely
on the integration: Home's banner names an integration only when it is
broken and some screen relies on it.

All from what the server holds: the screens, their screensaver profiles,
Home Assistant's registry, Frigate's last camera list, the calendars. Each
reader is on its own: one that fails leaves its integration with no lines.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

Line = dict[str, Any]


def _line(what: str, count: int | None = None) -> Line:
    return {"what": what} if count is None else {"what": what, "count": count}


class Facts:
    """The house, read once per page: the screens by kind, and lazily the rest."""

    def __init__(self, ctx: Any, screens: list[dict[str, Any]]) -> None:
        self.ctx = ctx
        self.screens = screens
        self.total = len(screens)
        self.tvs = sum(1 for s in screens if s.get("kind") == "tv")

    def immich_screens(self) -> int:
        """Screens resting on a screensaver profile with an Immich album, the
        Immich favorites or a person, or Immich's memories."""
        from homeframe.tv import store as db

        kinds = {r["id"]: r["kind"] for r in db.q("select id, kind from albums")}
        profiles = self.ctx.screensavers

        def immich(profile_id: str | None) -> bool:
            profile = profiles.resolve(profile_id)
            return bool(profile.memories) or any(
                str(kinds.get(a, "")).startswith("immich") for a in profile.albums
            )

        count = sum(1 for panel in self.ctx.panels.list() if immich(panel.screensaver_id))
        for row in db.q("select config from tvs"):
            config = json.loads(row["config"] or "{}")
            count += 1 if immich(config.get("screensaver_id")) else 0
        return count

    def music_rooms(self) -> int | None:
        reg = getattr(self.ctx, "registry", None)
        if reg is None or not getattr(reg, "is_synced", False):
            return None
        players = [e for e in reg.search(domains=["media_player"])
                   if getattr(e, "platform", "") == "music_assistant"]
        return len({e.area_id for e in players if getattr(e, "area_id", None)}) or None

    def music_players(self) -> int:
        reg = getattr(self.ctx, "registry", None)
        if reg is None or not getattr(reg, "is_synced", False):
            return 0
        return sum(1 for e in reg.search(domains=["media_player"])
                   if getattr(e, "platform", "") == "music_assistant")

    def frigate_cameras(self) -> list[str]:
        cached = self.ctx.frigate.cached_cameras()
        return [c.name for c in cached] if cached else []

    def doorbell_on_frigate(self, cameras: list[str]) -> bool:
        reg = getattr(self.ctx, "registry", None)
        if not cameras or reg is None or not getattr(reg, "is_synced", False):
            return False
        from homeframe.moments.doorbell import discover

        return any(bell.camera in cameras for bell in discover(reg.search(), frigate=cameras))

    def calendars_on_screens(self, by_account: str | None) -> int:
        local = getattr(self.ctx, "local", None)
        if local is None:
            return 0
        found = [c for c in local.config().calendars if c.on_screens]
        if by_account is None:
            return sum(1 for c in found if not c.by_account)
        return sum(1 for c in found if c.kind == by_account)


def _home_assistant(f: Facts) -> tuple[list[Line], int]:
    return [_line("controls", f.total)] if f.total else [_line("house")], f.total


def _mqtt(f: Facts) -> tuple[list[Line], int]:
    return [_line("screens_in_ha")], 0


def _frigate(f: Facts) -> tuple[list[Line], int]:
    cameras = f.frigate_cameras()
    lines = [_line("cameras", len(cameras))] if cameras else [_line("cameras_some")]
    if f.doorbell_on_frigate(cameras):
        lines.append(_line("doorbell"))
    return lines, f.total if cameras else 0


def _seerr(f: Facts) -> tuple[list[Line], int]:
    return [_line("requests", f.tvs)] if f.tvs else [_line("requests_none")], f.tvs


def _plex(f: Facts) -> tuple[list[Line], int]:
    return [_line("plex_rows", f.tvs)] if f.tvs else [_line("plex_none")], f.tvs


def _immich(f: Facts) -> tuple[list[Line], int]:
    count = f.immich_screens()
    return [_line("photos", count)] if count else [_line("photos_none")], count


def _music(f: Facts) -> tuple[list[Line], int]:
    rooms = f.music_rooms()
    if rooms:
        return [_line("music_rooms", rooms)], f.total
    players = f.music_players()
    return ([_line("speakers", players)] if players else [_line("music")]), f.total


def _mealie(f: Facts) -> tuple[list[Line], int]:
    return [_line("recipes")], f.total


def _calendars(kind: str | None) -> Callable[[Facts], tuple[list[Line], int]]:
    def lines(f: Facts) -> tuple[list[Line], int]:
        count = f.calendars_on_screens(kind)
        return [_line("calendars", count)] if count else [_line("calendars_brief")], (
            f.total if count else 0
        )

    return lines


def _weather(f: Facts) -> tuple[list[Line], int]:
    return [_line("weather", f.total)] if f.total else [_line("weather_none")], f.total


def _albums(f: Facts) -> tuple[list[Line], int]:
    return [_line("albums")], 0


def _linked(*sources: str, provider: str = "") -> Callable[[Facts], tuple[list[Line], int]]:
    """Lists kept with a task manager (and, for a CalDAV account, its calendars)."""

    def read(f: Facts) -> tuple[list[Line], int]:
        config = f.ctx.local.config()
        accounts = {a.id for a in config.dav_accounts if a.provider == provider}
        lists = sum(1 for item in config.lists if item.source in sources and (
            not provider or item.account in accounts))
        calendars = sum(1 for c in config.calendars if c.account in accounts) if provider else 0
        lines = [_line("calendars_kept", calendars)] if calendars else []
        if lists:
            lines.append(_line("lists", lists))
        return lines or [_line("lists_none")], 0

    return read


def _paperless(f: Facts) -> tuple[list[Line], int]:
    return [_line("documents")], 0


READERS: dict[str, Callable[[Facts], tuple[list[Line], int]]] = {
    "home_assistant": _home_assistant,
    "mqtt": _mqtt,
    "frigate": _frigate,
    "overseerr": _seerr,
    "plex": _plex,
    "immich": _immich,
    "music_assistant": _music,
    "mealie": _mealie,
    "calendar_links": _calendars(None),
    "calendar_google": _calendars("google"),
    "calendar_microsoft": _calendars("microsoft"),
    "weather": _weather,
    "shared_albums": _albums,
    "todoist": _linked("todoist"),
    "microsoft_todo": _linked("microsoft_todo"),
    "icloud": _linked("caldav", provider="icloud"),
    "nextcloud": _linked("caldav", provider="nextcloud"),
    "caldav": _linked("caldav", provider="caldav"),
    "paperless": _paperless,
}


def powers(integration_id: str, facts: Facts) -> tuple[list[Line], int]:
    reader = READERS.get(integration_id)
    if reader is None:
        return [], 0
    try:
        return reader(facts)
    except Exception as exc:  # noqa: BLE001 - one reader must not blank the page
        log.warning("integration_powers_failed", integration=integration_id,
                    error=type(exc).__name__)
        return [], 0
