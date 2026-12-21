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
    """iCloud shared albums, picture links and Nextcloud folders (pictures/remote.py)."""

    id, name, credential, help = "shared_albums", "Shared albums", "api_key", "images"
    fix = "#/design/pictures/picture-albums-link"

    def _albums(self) -> list[dict[str, Any]]:
        from homeframe.tv import store as db

        try:
            rows = db.q("select id, kind, source from albums"
                        " where kind in ('icloud', 'links', 'nextcloud')")
            return [dict(r) for r in rows]
        except Exception:  # noqa: BLE001 - before the TV store opens: none
            return []

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        """Read every shared album again now. An iCloud album is asked for its
        list of pictures; a set of picture links has no list to ask for, so
        its first link is asked whether it still answers."""
        from homeframe.pictures import remote

        albums = self._albums()
        failing: list[str] = []
        for album in albums:
            why = await remote.read_now(album)
            if not why and album.get("kind") == "links":
                links = remote.parse_links(str(album.get("source") or ""))
                why = await remote.link_answers(links[0]) if links else ""
            if why:
                failing.append(why)
        if failing:
            return IntegrationStatus("problem", problem_of(failing[0]), failing=len(failing),
                                     total=len(albums))
        return IntegrationStatus("ok", total=len(albums))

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
        # A picture link that stopped answering is only found by a Test:
        # nothing else asks it once its picture is cached.
        checked = memory.checks.get(self.id)
        if checked is not None and checked.state == "problem":
            return checked
        # Read since this server started (remote.py keeps the last read per album).
        read = [a for a in albums if a["id"] in remote._albums]  # noqa: SLF001
        return IntegrationStatus("ok" if read else "unknown", total=len(albums))


class Ntfy(Integration):
    """Phone notifications through ntfy (messages/push.py): whether the last
    one went out. Nothing is sent to find out: a Test would buzz a phone, so
    Test reads again what the last real notification found."""

    id, name, credential, help = "ntfy", "ntfy notifications", "token", ""
    fix = "#/people"
    live = False

    def set_up(self, ctx: Any) -> bool:
        people = getattr(ctx, "people", None)
        if people is None:
            return False
        try:
            return any(getattr(getattr(p, "push", None), "ntfy", False) for p in people.list())
        except Exception:  # noqa: BLE001 - an unreadable record: not set up
            return False

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        health = getattr(ctx, "ntfy_health", None)
        if health is None or (health.last_ok is None and health.last_failed is None):
            people = self.people(ctx, health)
            return IntegrationStatus(
                "unknown", extra={"delivery": {"last_ok": None, "last_failed": None,
                                               "people": people}} if people else {})
        people = self.people(ctx, health)
        extra = {"delivery": {"last_ok": health.last_ok, "last_failed": health.last_failed,
                              "people": people}}
        # Whose are not arriving: the row says so, even when someone else's
        # got through last (#239), so one wrong token is not hidden as "Working".
        failing = [p for p in people if p["state"] == "problem"]
        counts = {"failing": len(failing), "total": len(people)}
        if health.last_failed is not None and health.last_failed >= (health.last_ok or 0.0):
            return IntegrationStatus(
                "problem", Problem(health.failure or "error"), since=health.failed_since,
                host=health.host, extra=extra, **counts,
            )
        if failing:
            first = min(failing, key=lambda p: p["since"] or p["last_failed"] or 0.0)
            code = (first["problem"] or {}).get("code") or "error"
            return IntegrationStatus(
                "problem", Problem(code), since=first["since"] or first["last_failed"],
                host=health.host, extra=extra, **counts,
            )
        return IntegrationStatus("ok", since=health.ok_since, host=health.host, extra=extra,
                                 **counts)

    @staticmethod
    def people(ctx: Any, health: Any) -> list[dict[str, Any]]:
        """Each person with ntfy set up, by name: whether their own last
        notification got through (#239). Their name and the times, never
        their topic or token."""
        try:
            records = [p for p in ctx.people.list()
                       if getattr(getattr(p, "push", None), "ntfy", False)]
        except Exception:  # noqa: BLE001 - unreadable: no one to list
            return []
        try:
            from homeframe.messages import world

            names = dict(world.household(ctx))
        except Exception:  # noqa: BLE001 - no registry yet: the records' own names
            names = {}
        out = []
        for record in records:
            name = (record.display_name or names.get(record.entity_id)
                    or record.entity_id.split(".", 1)[-1].replace("_", " ").title())
            kept = health.person(record.id) if health is not None else None
            last_ok = (kept or {}).get("last_ok")
            last_failed = (kept or {}).get("last_failed")
            if last_failed is not None and last_failed >= (last_ok or 0.0):
                state, since = "problem", (kept or {}).get("failed_since")
                problem: dict[str, Any] | None = Problem(
                    (kept or {}).get("failure") or "error").public()
            else:
                state = "ok" if last_ok is not None else "unknown"
                since, problem = None, None
            # Why the last one failed, even once theirs arrive again: a token
            # that keeps lapsing shows up before it lapses for good.
            last_problem = Problem((kept or {}).get("failure") or "error").public() \
                if last_failed is not None else None
            out.append({"id": record.id, "name": name[:64], "state": state, "since": since,
                        "last_ok": last_ok, "last_failed": last_failed, "problem": problem,
                        "last_problem": last_problem})
        out.sort(key=lambda p: (p["state"] != "problem", p["name"].casefold()))
        return out
