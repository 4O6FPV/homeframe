"""Calendars, weather and shared albums: Homeframe's own sources
(standalone/hub.py, pictures/remote.py) as integrations.

Each already keeps how its last read went (a calendar feed's state and error
code, the weather's error and the service that answered, an album's last
error); `integration_status()` reads that, and Test reads again now.
"""

from __future__ import annotations

import contextlib
from typing import Any

from homeframe.integrations.model import IntegrationStatus, Memory, Problem, problem_of
from homeframe.integrations.services import Integration


def _local(ctx: Any) -> Any:
    return getattr(ctx, "local", None)


def _feeds(local: Any, calendars: list[Any]) -> IntegrationStatus:
    """Calendars' feeds as one status: a problem when any is failing (the
    first one's reason; the count says how many), ok when all have been read."""
    states = [(c, local.feed_status(c.id)) for c in calendars]
    failing = [(c, s) for c, s in states if s["state"] == "failed"]
    if failing:
        _, first = failing[0]
        return IntegrationStatus(
            "problem", problem_of(str(first.get("error") or ""), str(first.get("code") or "")),
            failing=len(failing), total=len(states),
        )
    if not states or any(s["state"] == "pending" for _, s in states):
        return IntegrationStatus("unknown", total=len(states))
    return IntegrationStatus("ok", total=len(states))


async def _read_now(local: Any, calendars: list[Any]) -> None:
    for calendar in calendars:
        local.read_again(calendar.id)
        await local.refresh_calendar(calendar)


class CalendarLinks(Integration):
    id, name, credential, help = "calendar_links", "Calendar links", "login", "calendar-links"
    fix = "#/settings/sources/standalone-calendars"

    def _calendars(self, ctx: Any) -> list[Any]:
        local = _local(ctx)
        return [c for c in local.config().calendars if not c.by_account] if local else []

    def set_up(self, ctx: Any) -> bool:
        return bool(self._calendars(ctx))

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        return _feeds(_local(ctx), self._calendars(ctx))

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        await _read_now(_local(ctx), self._calendars(ctx))
        return None


class CalendarAccount(Integration):
    """Google's or Microsoft's calendars, by signing in (standalone/accounts.py)."""

    provider = ""
    credential, help = "sign_in", "calendar-sign-in"
    fix = "#/settings/sources/standalone-calendars"

    def _accounts(self, ctx: Any) -> list[Any]:
        local = _local(ctx)
        return [a for a in local.config().accounts if a.provider == self.provider] if local else []

    def _calendars(self, ctx: Any) -> list[Any]:
        ids = {a.id for a in self._accounts(ctx)}
        return [c for c in _local(ctx).config().calendars if c.by_account and c.account in ids]

    def set_up(self, ctx: Any) -> bool:
        return bool(self._accounts(ctx))

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        local = _local(ctx)
        accounts = self._accounts(ctx)
        out = [a for a in accounts if local.account_errors.get(a.id) == "signed_out"]
        if out:
            return IntegrationStatus("problem", Problem("signed_out"), failing=len(out),
                                     total=len(accounts))
        return _feeds(local, self._calendars(ctx))

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        local = _local(ctx)
        for account in self._accounts(ctx):
            # A refused renewal is kept in account_errors (signed_out), which
            # the status reads; the other accounts are still tried.
            with contextlib.suppress(Exception):
                await local.access_token(account)
        await _read_now(local, self._calendars(ctx))
        return None


class GoogleCalendar(CalendarAccount):
    id, name, provider = "calendar_google", "Google Calendar", "google"


class MicrosoftCalendar(CalendarAccount):
    id, name, provider = "calendar_microsoft", "Microsoft 365 calendar", "microsoft"


class Weather(Integration):
    """The forecast Homeframe reads itself: Open-Meteo, or the service chosen
    instead (standalone/weather_providers.py), which Open-Meteo stands in for."""

    id, name, credential, help = "weather", "Weather", "api_key", "weather-providers"
    fix = "#/settings/sources/standalone-weather"

    def set_up(self, ctx: Any) -> bool:
        local = _local(ctx)
        return bool(local is not None and local.config().weather is not None)

    def provider_name(self, ctx: Any) -> str:
        from homeframe.standalone import weather_providers

        chosen = _local(ctx).config().weather.provider
        made = weather_providers.make(chosen) if chosen != "open_meteo" else None
        return made.name if made is not None else "Open-Meteo"

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        local = _local(ctx)
        provider = local.config().weather.provider
        extra = {"provider": self.provider_name(ctx)}
        if getattr(local, "weather_error", ""):
            return IntegrationStatus("problem", problem_of(local.weather_error), extra=extra)
        if provider != "open_meteo" and getattr(local, "provider_error", ""):
            return IntegrationStatus("problem", Problem("fell_back"), extra=extra)
        if local.weather_now() is None:
            return IntegrationStatus("unknown", extra=extra)
        return IntegrationStatus("ok", extra=extra)

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        await _local(ctx).refresh_weather(force=True)
        return None


class SharedAlbums(Integration):
    """iCloud shared albums and picture links (pictures/remote.py)."""

    id, name, credential, help = "shared_albums", "Shared albums", "api_key", "images"
    fix = "#/design/pictures/picture-albums-link"
    live = False

    def _albums(self) -> list[dict[str, Any]]:
        from homeframe.tv import store as db

        try:
            rows = db.q("select id, kind from albums where kind in ('icloud', 'links')")
            return [dict(r) for r in rows]
        except Exception:  # noqa: BLE001 - before the TV store opens: none
            return []

    def set_up(self, ctx: Any) -> bool:
        return bool(self._albums())

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        from homeframe.pictures import remote

        albums = self._albums()
        errors = [remote.album_error(a["id"]) for a in albums]
        failing = [e for e in errors if e]
        if failing:
            return IntegrationStatus("problem", problem_of(failing[0]), failing=len(failing),
                                     total=len(albums))
        # Read since this server started (remote.py keeps the last read per album).
        read = [a for a in albums if a["id"] in remote._albums]  # noqa: SLF001
        return IntegrationStatus("ok" if read else "unknown", total=len(albums))
