"""Homeframe without Home Assistant: the mode, and the household's own sources.

  GET    /api/standalone                     the admin: mode, calendars, weather, lists, countdowns
  PUT    /api/standalone/mode                {"mode": "standalone" | "full"}
  POST   /api/standalone/calendars/test      try a link before saving it
  POST   /api/standalone/calendars           add a calendar (link or CalDAV)
  PUT    /api/standalone/calendars/{id}      change its name, color, person, refresh, link
  DELETE /api/standalone/calendars/{id}
  POST   /api/standalone/calendars/{id}/refresh
  GET    /api/standalone/weather/search?q=   towns (Open-Meteo geocoding)
  PUT    /api/standalone/weather             the town and units
  PUT    /api/standalone/weather/provider    which service forecasts it (and its key)
  PUT    /api/standalone/weather/alerts      official alerts (NWS): shown, and on the attention card
  DELETE /api/standalone/weather
  POST   /api/standalone/accounts/start      sign in to Google or Microsoft 365: a code to show
                                             (with `account`: that account again, for wider
                                             permissions such as changes, #239)
  POST   /api/standalone/accounts/poll       has the person signed in yet?
  POST   /api/standalone/accounts/finish     Google's Desktop-app way: the pasted address
  GET    /api/standalone/accounts/{id}/calendars   the account's calendars to pick from
  POST   /api/standalone/accounts/{id}/calendars   add one of them
  DELETE /api/standalone/accounts/{id}      disconnect: revoke, forget, remove its calendars
  POST   /api/standalone/lists               a new list
  PUT    /api/standalone/lists/{id}          rename
  DELETE /api/standalone/lists/{id}
  GET    /api/standalone/countdowns/next     any screen: the countdowns showing now
  POST/PUT/DELETE /api/standalone/countdowns[/{id}]

A list's items are read and changed through the same endpoints as Home
Assistant's lists (`/api/ha/todo`), with `todo.homeframe_<id>`: the screens
need nothing new. Feed links, passwords, weather keys, client secrets and
refresh tokens are written to the secret store and never sent back
(`has_link`, `has_key`).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.core.context import AppContext
from homeframe.standalone import (
    accounts,
    countdowns,
    holidays,
    ics,
    trash,
    weather,
    weather_providers,
)
from homeframe.standalone.model import (
    ACCOUNT_KINDS,
    PALETTE,
    CalendarAccount,
    CalendarSource,
    Countdown,
    HaWeatherAlerts,
    LocalList,
    StandaloneConfig,
    TrashDay,
    WeatherSource,
    slug,
)

router = APIRouter(prefix="/api/standalone", tags=["standalone"])


def _link_host(ctx: AppContext, source: CalendarSource, config: StandaloneConfig) -> str:
    if source.by_account:
        account = config.account(source.account)
        return account.label if account is not None else ""
    if source.account:
        found = config.dav_account(source.account)
        if found is not None:
            return found.label
    return ics.redact_url(ctx.local.store.calendar_url(source.id))


def _public(ctx: AppContext) -> dict[str, Any]:
    config = ctx.local.config()
    weather_now = ctx.local.weather_now()
    return {
        "mode": config.mode,
        "effective_mode": ctx.mode(),
        "ha_configured": ctx.ha_config.is_configured,
        "calendars": [
            {
                **source.model_dump(mode="json"),
                "entity_id": source.entity_id,
                "has_link": bool(ctx.local.store.calendar_url(source.id)),
                "link_host": _link_host(ctx, source, config),
                "has_password": bool(ctx.local.store.calendar_password(source.id)),
                "status": ctx.local.feed_status(source.id),
            }
            for source in config.calendars
        ],
        "weather": None
        if config.weather is None
        else {
            **config.weather.model_dump(mode="json"),
            # The units in use, and whether they follow the house's (none chosen).
            "units": ctx.local.weather_units(config.weather),
            "units_auto": config.weather.units is None,
            "entity_id": "weather.homeframe",
            "error": ctx.local.weather_error,
            # An OpenWeatherMap key is saved (the only service with one).
            "has_key": bool(ctx.local.store.weather_key("openweathermap")),
            # The chosen service failed and Open-Meteo stands in: why.
            "provider_error": ctx.local.provider_error,
            "provider_error_code": ctx.local.provider_error_code,
            "showing": ctx.local.weather_from,
            # Official alerts (National Weather Service only): how many are in
            # effect, and why the last read failed.
            "alerts_now": len(ctx.local.alerts.items),
            "alerts_error": ctx.local.alerts.error,
            # Read directly in Europe (standalone/eu_alerts.py): which of DWD and
            # MeteoAlarm cover the place, the MeteoAlarm region found for it,
            # how many warnings each has now, why a read failed, DWD's levels.
            "europe": ctx.local.europe.status(config.weather),
            "now": None
            if weather_now is None
            else {
                "condition": weather_now["state"]["state"],
                "temperature": weather_now["state"]["attributes"].get("temperature"),
                "unit": weather_now["state"]["attributes"].get("temperature_unit"),
                "rain_soon": weather_now.get("rain_soon"),
                "notices": weather_now.get("notices"),
            },
        },
        # Official alerts read from Home Assistant's alert entities
        # (standalone/ha_alerts.py): the entities, how many alerts are in
        # effect, and the entities that cannot be read now.
        "ha_alerts": {
            **config.ha_alerts.model_dump(mode="json"),
            "now": len(ctx.local.ha_alerts),
            "unread": list(ctx.local.ha_alerts_unread),
        },
        "lists": [
            {
                "id": item.id,
                "name": item.name,
                "kind": item.kind,
                "entity_id": item.entity_id,
                "open": sum(1 for i in item.items if i.status == "needs_action"),
                # Also kept in a task manager (standalone/tasks.py): which one,
                # through which account, and how its last sync went.
                **(
                    {
                        "source": item.source,
                        "account": item.account,
                        "status": ctx.local.list_status(item.id),
                    }
                    if item.source
                    else {}
                ),
            }
            for item in config.lists
        ],
        "countdowns": [c.model_dump(mode="json") for c in config.countdowns],
        # Trash day (standalone/trash.py): the weekday, recycling, and the next pickup.
        "trash": _trash_out(config.trash),
        "accounts": [
            {
                "id": account.id,
                "provider": account.provider,
                "label": account.label,
                "tenant": account.tenant,
                "connected_at": account.connected_at,
                "calendars": sum(1 for c in config.calendars if c.account == account.id),
                "signed_out": ctx.local.account_errors.get(account.id) == "signed_out",
                # Microsoft: signed in for Microsoft To Do too.
                "tasks": account.tasks,
                # Signed in with changes allowed: its calendars can be made writable.
                "writes": account.writes,
            }
            for account in config.accounts
        ],
        # Apple iCloud, Nextcloud and other CalDAV accounts (api/connections.py).
        "dav_accounts": [
            {
                "id": account.id,
                "provider": account.provider,
                "label": account.label,
                "username": account.username,
                "server": ics.redact_url(account.server),
                "connected_at": account.connected_at,
                "calendars": sum(1 for c in config.calendars if c.account == account.id),
                "error": ctx.local.dav_errors.get(account.id, ""),
                # Nextcloud: the folder documents from the inbox are stored in.
                "folder": account.folder,
            }
            for account in config.dav_accounts
        ],
        "todoist": None
        if config.todoist is None
        else {
            "label": config.todoist.label,
            "connected_at": config.todoist.connected_at,
            "error": ctx.local.service_errors.get("todoist", ""),
        },
        "paperless": None
        if config.paperless is None
        else {
            "url": config.paperless.url,
            "tags": config.paperless.tags,
            "inbox_tag": config.paperless.inbox_tag,
            "connected_at": config.paperless.connected_at,
            "has_token": bool(ctx.local.store.service_token("paperless")),
            "error": ctx.local.service_errors.get("paperless", ""),
        },
    }


@router.get("")
async def get_standalone(
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    return _public(ctx)


class ModeBody(BaseModel):
    mode: Literal["standalone", "full"]


@router.put("/mode")
async def set_mode(
    body: ModeBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    def apply(config: StandaloneConfig) -> None:
        config.mode = body.mode

    ctx.local.store.update(apply)
    ctx.audit.record(
        actor=admin.id, action="standalone.mode", request=request, detail={"mode": body.mode}
    )
    return _public(ctx)


# --- calendars ----------------------------------------------------------------


class CalendarTest(BaseModel):
    url: str = Field(max_length=2048)
    kind: Literal["ics", "caldav"] = "ics"
    username: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=400)


class CalendarBody(BaseModel):
    name: str = Field(default="", max_length=60)
    url: str | None = Field(default=None, max_length=2048)
    #: google and microsoft only when changing one added through an account.
    kind: Literal["ics", "caldav", "google", "microsoft"] = "ics"
    username: str = Field(default="", max_length=200)
    password: str | None = Field(default=None, max_length=400)
    colour: str | None = None
    person: str = Field(default="", max_length=64)
    refresh_minutes: int = 30
    on_screens: bool = True
    countdown: bool = False
    #: Events can be added and changed from Homeframe: CalDAV, or a Google or
    #: Microsoft calendar of an account signed in with changes allowed. None
    #: on a change keeps what it was.
    writable: bool | None = None
    #: Nobody's, in its own name and color on the screens (a school or team feed).
    own_lane: bool = False


def _host(url: str) -> str:
    try:
        return (httpx.URL(ics.normalise_url(url)).host or "").lower()
    except Exception:  # noqa: BLE001 - not a URL: no host
        return ""


async def _try_calendar(body: CalendarTest) -> dict[str, Any]:
    now = datetime.now(UTC)
    zone = datetime.now().astimezone().tzinfo or UTC
    try:
        if body.kind == "caldav":
            chunks = await ics.fetch_caldav(
                body.url,
                body.username,
                body.password,
                now - timedelta(days=1),
                now + timedelta(days=30),
            )
            name = ""
        else:
            raw = await ics.fetch_ics(body.url)
            chunks = [raw]
            name = ics.calendar_name(raw)
        events: list[dict[str, Any]] = []
        for chunk in chunks:
            events.extend(await asyncio.to_thread(
                ics.parse_calendar, chunk, now, now + timedelta(days=30), zone))
    except ics.FeedError as exc:
        return {"ok": False, "error": str(exc), "code": exc.code}
    return {
        "ok": True,
        "name": name,
        "upcoming": len(events),
        "next": [{"summary": e["summary"], "start": e["start"]} for e in events[:3]],
    }


@router.post("/calendars/test")
async def test_calendar(
    body: CalendarTest,
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    if not ics.valid_url(body.url):
        return {"ok": False, "error": "That is not a web link.", "code": "bad_url"}
    return await _try_calendar(body)


@router.post("/calendars")
async def add_calendar(
    body: CalendarBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    if body.kind in ACCOUNT_KINDS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Add an account's calendars from the account."
        )
    if not body.url or not ics.valid_url(body.url):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That is not a web link.")
    tried = await _try_calendar(
        CalendarTest(
            url=body.url, kind=body.kind, username=body.username, password=body.password or ""
        )
    )
    if not tried["ok"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, tried["error"])
    config = ctx.local.config()
    if len(config.calendars) >= 30:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "That is a lot of calendars: 30 at most."
        )
    name = (body.name or tried.get("name") or "Calendar").strip()[:60]
    # Someone's calendar takes their color from People, when they have one.
    whose = ctx.people.get(body.person) if body.person else None
    colour = (
        body.colour
        or (whose.colour if whose is not None else None)
        or PALETTE[len(config.calendars) % len(PALETTE)]
    )
    try:
        # A placeholder id, checked here; the real one is chosen inside the save.
        source = CalendarSource(
            id="new",
            name=name,
            kind=body.kind,
            colour=colour,
            person=body.person,
            refresh_minutes=body.refresh_minutes,
            username=body.username,
            on_screens=body.on_screens,
            countdown=body.countdown,
            writable=bool(body.writable) and body.kind == "caldav",
            own_lane=body.own_lane and not body.person,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    chosen: dict[str, str] = {}

    def add(config: StandaloneConfig) -> None:
        # The id is picked under the store's lock, so two adds of one name at
        # once get two ids (and two links), not one.
        chosen["id"] = slug(name, {c.id for c in config.calendars})
        config.calendars.append(source.model_copy(update={"id": chosen["id"]}))
        ctx.local.store.set_calendar_url(chosen["id"], ics.normalise_url(body.url or ""))
        if body.kind == "caldav" and body.password:
            ctx.local.store.set_calendar_password(chosen["id"], body.password)

    ctx.local.store.update(add)
    calendar_id = chosen["id"]
    ctx.audit.record(
        actor=admin.id,
        action="standalone.calendar.add",
        request=request,
        detail={"id": calendar_id, "kind": body.kind},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


@router.put("/calendars/{calendar_id}")
async def change_calendar(
    calendar_id: str,
    body: CalendarBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    existing = ctx.local.config().calendar(calendar_id)
    if existing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such calendar")
    if existing.by_account or body.kind in ACCOUNT_KINDS:
        # Through an account: where and how it is read never change here.
        if body.kind != existing.kind:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "That calendar is read through an account."
            )
        return await _change_account_calendar(calendar_id, body, request, ctx, admin)
    old_url = ctx.local.store.calendar_url(calendar_id)
    link_changed = bool(body.url) and ics.normalise_url(body.url or "") != old_url
    if existing.account:
        # Found through a CalDAV account: where it is and whose password reads
        # it are the account's, never changed here.
        if body.kind != "caldav" or link_changed or body.password:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "That calendar is read through an account."
            )
        body.username = existing.username
    if link_changed:
        if not ics.valid_url(body.url or ""):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That is not a web link.")
        if (
            body.kind == "caldav"
            and not body.password
            and _host(body.url or "") != _host(old_url)
        ):
            # The stored app password is never sent to a server it was not typed for.
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Type the app password again for the new address.",
            )
        tried = await _try_calendar(
            CalendarTest(
                url=body.url,
                kind=body.kind,
                username=body.username,
                password=body.password or ctx.local.store.calendar_password(calendar_id),
            )
        )
        if not tried["ok"]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, tried["error"])
        ctx.local.store.set_calendar_url(calendar_id, ics.normalise_url(body.url or ""))
    if body.password:
        ctx.local.store.set_calendar_password(calendar_id, body.password)

    def apply(config: StandaloneConfig) -> None:
        for index, source in enumerate(config.calendars):
            if source.id == calendar_id:
                config.calendars[index] = CalendarSource(
                    id=calendar_id,
                    name=body.name or source.name,
                    kind=body.kind,
                    colour=body.colour or source.colour,
                    person=body.person,
                    refresh_minutes=body.refresh_minutes,
                    username=body.username,
                    on_screens=body.on_screens,
                    countdown=body.countdown,
                    account=source.account,
                    remote_id=source.remote_id,
                    writable=body.kind == "caldav"
                    and (source.writable if body.writable is None else body.writable),
                    own_lane=body.own_lane and not body.person,
                )

    try:
        ctx.local.store.update(apply)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    # Read again only when where or how it is read changed, not for a new name or color.
    how_changed = body.kind != existing.kind or body.username != existing.username
    if link_changed or body.password or how_changed:
        ctx.local.forget_feed(calendar_id)
    ctx.audit.record(
        actor=admin.id,
        action="standalone.calendar.change",
        request=request,
        detail={"id": calendar_id},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


async def _account_writable(ctx: AppContext, source: CalendarSource, wanted: bool | None) -> bool:
    """Whether an account calendar is to be writable: only for an account
    signed in with changes allowed, and a calendar the account may change."""
    if wanted is None or wanted == source.writable:
        return source.writable
    if not wanted:
        return False
    account = ctx.local.config().account(source.account)
    if account is None or not account.writes:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Sign in to this account again with changes allowed first.",
        )
    try:
        token = await ctx.local.access_token(account)
        found = await accounts.list_calendars(
            account.provider, token, transport=ctx.local._transport
        )
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    remote = next((c for c in found if c["remote_id"] == source.remote_id), None)
    if remote is None or not remote.get("writable"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The account can only read that calendar.",
        )
    return True


async def _change_account_calendar(
    calendar_id: str, body: CalendarBody, request: Request, ctx: AppContext, admin: Any
) -> dict[str, Any]:
    existing = ctx.local.config().calendar(calendar_id)
    writable = await _account_writable(ctx, existing, body.writable) if existing else False

    def apply(config: StandaloneConfig) -> None:
        for index, source in enumerate(config.calendars):
            if source.id == calendar_id:
                # Checked as a whole again (the color, the refresh interval).
                config.calendars[index] = CalendarSource.model_validate(
                    {
                        **source.model_dump(),
                        "name": (body.name or source.name)[:60],
                        "colour": body.colour or source.colour,
                        "person": body.person,
                        "refresh_minutes": body.refresh_minutes,
                        "on_screens": body.on_screens,
                        "countdown": body.countdown,
                        "own_lane": body.own_lane and not body.person,
                        "writable": writable,
                        # Writing turned off: what waited for the service is let go.
                        "queue": source.queue if writable else [],
                    }
                )

    try:
        ctx.local.store.update(apply)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if existing is not None and writable != existing.writable:
        # Read again: a calendar that can be changed names its events by the provider's ids.
        ctx.local.forget_feed(calendar_id)
    ctx.audit.record(
        actor=admin.id, action="standalone.calendar.change", request=request,
        detail={"id": calendar_id, **({"writable": writable} if existing is not None
                                      and writable != existing.writable else {})},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


@router.delete("/calendars/{calendar_id}")
async def remove_calendar(
    calendar_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    def apply(config: StandaloneConfig) -> None:
        config.calendars = [c for c in config.calendars if c.id != calendar_id]

    ctx.local.store.update(apply)
    ctx.local.store.forget_calendar(calendar_id)
    ctx.local.forget_feed(calendar_id)
    ctx.audit.record(
        actor=admin.id,
        action="standalone.calendar.remove",
        request=request,
        detail={"id": calendar_id},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


@router.post("/calendars/{calendar_id}/refresh")
async def refresh_calendar(
    calendar_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    source = ctx.local.config().calendar(calendar_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such calendar")
    ctx.local.read_again(calendar_id)
    # Read now is also "seen": a dropped waiting change is no longer said.
    ctx.local.calendar_dropped.pop(calendar_id, None)
    await ctx.local.refresh_calendar(source)
    return _public(ctx)


# --- weather ---------------------------------------------------------------------


@router.get("/weather/search")
async def search_weather_place(
    q: str = Query(..., min_length=2, max_length=80),
    language: str = Query(default="en", max_length=5),
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    try:
        places = await weather.search_places(q, language=language)
    except weather.WeatherError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return {
        "places": [
            {
                **p,
                "label": weather.place_label(p),
                # What the place gets unless one is chosen: the house's units.
                "units": ctx.local.weather_units(),
            }
            for p in places
        ]
    }


class WeatherBody(BaseModel):
    name: str = Field(default="", max_length=120)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    timezone: str = Field(default="", max_length=64)
    country_code: str = Field(default="", max_length=4)
    units: Literal["metric", "imperial"] | None = None
    refresh_minutes: int = 30


@router.put("/weather")
async def set_weather(
    body: WeatherBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    place = WeatherSource(
        name=body.name,
        latitude=body.latitude,
        longitude=body.longitude,
        timezone=body.timezone,
        country_code=body.country_code.upper(),
        # None follows the house's language and units (core/locale.py weather_units).
        units=body.units,
        refresh_minutes=body.refresh_minutes,
    )

    def apply(config: StandaloneConfig) -> None:
        # A new town keeps the service chosen for the old one, and its alerts.
        if config.weather is not None:
            place.provider = config.weather.provider
            place.alerts = config.weather.alerts
            place.alerts_announce = config.weather.alerts_announce
            place.alerts_dwd = config.weather.alerts_dwd
            place.alerts_meteoalarm = config.weather.alerts_meteoalarm
        config.weather = place

    ctx.local.store.update(apply)
    ctx.local.forget_weather()
    ctx.adopt_local_timezone()
    ctx.audit.record(
        actor=admin.id, action="standalone.weather", request=request, detail={"name": place.name}
    )
    await ctx.local.sources_changed()
    await ctx.local.refresh_weather(force=True)
    return _public(ctx)


class ProviderBody(BaseModel):
    provider: Literal["open_meteo", "nws", "met_norway", "bright_sky", "openweathermap"]
    #: Only for a service that needs one; left out keeps the stored key.
    api_key: str | None = Field(default=None, max_length=200)


@router.put("/weather/provider")
async def set_weather_provider(
    body: ProviderBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """Choose the service. It is tried first: a key it refuses, or a place it
    does not cover, is said here rather than saved."""
    place = ctx.local.config().weather
    if place is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick your town first.")
    key = (body.api_key or "").strip()
    if body.provider in weather_providers.NEEDS_KEY:
        key = key or ctx.local.store.weather_key(body.provider)
        if not key:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"{weather_providers.NAMES[body.provider]} needs your key.",
            )
    provider = weather_providers.make(body.provider)
    if provider is not None:
        try:
            await provider.fetch(
                place.latitude, place.longitude, units=ctx.local.weather_units(place),
                place=place.name, timezone=place.timezone, key=key,
            )
        except weather.WeatherError as exc:
            if exc.code in ("denied", "not_covered"):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
            # Down for now: saved, and Open-Meteo stands in until it answers.
    if body.provider in weather_providers.NEEDS_KEY and body.api_key:
        ctx.local.store.set_weather_key(body.provider, key)

    def apply(config: StandaloneConfig) -> None:
        if config.weather is not None:
            config.weather.provider = body.provider

    ctx.local.store.update(apply)
    ctx.local.forget_weather()
    ctx.audit.record(
        actor=admin.id, action="standalone.weather.provider", request=request,
        detail={"provider": body.provider},
    )
    await ctx.local.refresh_weather(force=True)
    await ctx.local.refresh_alerts()
    return _public(ctx)


class AlertsBody(BaseModel):
    #: Official alerts on the weather tile and in its sheet (the National Weather Service's).
    alerts: bool
    #: Severe and Extreme alerts also raise the attention card.
    announce: bool = False
    #: Read directly in Europe (standalone/eu_alerts.py); left out keeps what is saved.
    dwd: bool | None = None
    meteoalarm: bool | None = None


@router.put("/weather/alerts")
async def set_weather_alerts(
    body: AlertsBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """Official alerts read directly: the National Weather Service's (#62),
    DWD's and MeteoAlarm's (#240), and whether the severe ones raise the
    attention card."""
    place = ctx.local.config().weather
    if place is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick your town first.")
    dwd = place.alerts_dwd if body.dwd is None else body.dwd
    meteoalarm = place.alerts_meteoalarm if body.meteoalarm is None else body.meteoalarm
    announce = (body.alerts or dwd or meteoalarm) and body.announce

    def apply(config: StandaloneConfig) -> None:
        if config.weather is not None:
            config.weather.alerts = body.alerts
            config.weather.alerts_dwd = dwd
            config.weather.alerts_meteoalarm = meteoalarm
            config.weather.alerts_announce = announce

    ctx.local.store.update(apply)
    ctx.audit.record(
        actor=admin.id, action="standalone.weather.alerts", request=request,
        detail={"alerts": body.alerts, "dwd": dwd, "meteoalarm": meteoalarm,
                "announce": announce},
    )
    await ctx.local.refresh_alerts()
    ctx.local.poke()
    return _public(ctx)


class MeteoAlarmRegionBody(BaseModel):
    #: A region from the place's list (`europe.regions`), or "" for the one
    #: found from the place's coordinates.
    region: str = Field(default="", max_length=12)


@router.put("/weather/meteoalarm-region")
async def set_meteoalarm_region(
    body: MeteoAlarmRegionBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """Pick the place's MeteoAlarm region by hand, when the one found from the
    bundled map is wrong or none was found; "" goes back to finding it."""
    place = ctx.local.config().weather
    if place is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick your town first.")
    region = body.region.strip().upper()
    if region and region not in {code for code, _ in ctx.local.europe.regions(
            place.country_code)}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "That region is not one of this place's. Pick one from the list.")

    def apply(config: StandaloneConfig) -> None:
        if config.weather is not None:
            config.weather.meteoalarm_region = region

    ctx.local.store.update(apply)
    ctx.audit.record(
        actor=admin.id, action="standalone.weather.meteoalarm_region", request=request,
        detail={"region": region or "automatic"},
    )
    await ctx.local.refresh_alerts()
    ctx.local.poke()
    return _public(ctx)


class HaAlertsBody(BaseModel):
    #: Home Assistant entities of an alerts integration (standalone/ha_alerts.py).
    entities: list[str] = Field(default_factory=list, max_length=6)
    #: Severe and Extreme alerts also raise the attention card.
    announce: bool = False


@router.put("/weather/ha-alerts")
async def set_ha_weather_alerts(
    body: HaAlertsBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """Official weather alerts from Home Assistant's alert entities (#240):
    which entities, and whether the severe ones raise the attention card."""
    try:
        chosen = HaWeatherAlerts(
            entities=body.entities, announce=body.announce and bool(body.entities)
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not an entity id.") from exc

    ctx.local.store.update(lambda config: setattr(config, "ha_alerts", chosen))
    ctx.audit.record(
        actor=admin.id, action="standalone.weather.ha_alerts", request=request,
        detail={"entities": len(chosen.entities), "announce": chosen.announce},
    )
    ctx.local.poke()
    return _public(ctx)


@router.delete("/weather")
async def clear_weather(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    def apply(config: StandaloneConfig) -> None:
        config.weather = None

    ctx.local.store.update(apply)
    ctx.local.forget_weather()
    ctx.audit.record(actor=admin.id, action="standalone.weather.clear", request=request)
    await ctx.local.sources_changed()
    return _public(ctx)


# --- lists ------------------------------------------------------------------------


class ListBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["shopping", "todo"] = "todo"


@router.post("/lists")
async def add_list(
    body: ListBody,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    config = ctx.local.config()
    if len(config.lists) >= 20:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "20 lists at most.")
    list_id = slug(body.name, {item.id for item in config.lists})
    ctx.local.store.update(
        lambda c: c.lists.append(LocalList(id=list_id, name=body.name.strip(), kind=body.kind))
    )
    await ctx.local.sources_changed()
    return _public(ctx)


@router.put("/lists/{list_id}")
async def rename_list(
    list_id: str,
    body: ListBody,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    def apply(config: StandaloneConfig) -> None:
        found = config.list_(list_id)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such list")
        found.name = body.name.strip()
        found.kind = body.kind

    ctx.local.store.update(apply)
    await ctx.local.sources_changed()
    return _public(ctx)


@router.delete("/lists/{list_id}")
async def remove_list(
    list_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    from homeframe.storage.trash import trash_of

    found = ctx.local.config().list_(list_id)
    if found is not None:
        # Kept for 30 days; Settings → Activity puts it back (storage/trash.py).
        trash_of(ctx).keep_list(found, by=getattr(_admin, "id", None))

    def apply(config: StandaloneConfig) -> None:
        config.lists = [item for item in config.lists if item.id != list_id]

    ctx.local.store.update(apply)
    ctx.local.forget_list_sync(list_id)
    await ctx.local.sources_changed()
    return _public(ctx)


# --- countdowns ---------------------------------------------------------------------


class CountdownBody(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    date: str = Field(max_length=10)
    yearly: bool = False
    show_days: int = Field(default=30, ge=1, le=366)
    emoji: str = Field(default="", max_length=8)
    person: str = Field(default="", max_length=64)


def _countdown(countdown_id: str, body: CountdownBody) -> Countdown:
    try:
        return Countdown(id=countdown_id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "That date is not a real day."
        ) from exc


@router.get("/countdowns/next")
async def next_countdowns(
    ctx: AppContext = Depends(get_context),
    _viewer: Any = Depends(require_viewer),
) -> dict[str, Any]:
    return {"countdowns": countdowns.showing(ctx.local.config().countdowns, date.today())}


@router.post("/countdowns")
async def add_countdown(
    body: CountdownBody,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    if len(ctx.local.config().countdowns) >= 100:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "100 countdowns at most.")
    item = _countdown(uuid.uuid4().hex[:10], body)
    ctx.local.store.update(lambda c: c.countdowns.append(item))
    return _public(ctx)


@router.put("/countdowns/{countdown_id}")
async def change_countdown(
    countdown_id: str,
    body: CountdownBody,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    item = _countdown(countdown_id, body)

    def apply(config: StandaloneConfig) -> None:
        if not any(c.id == countdown_id for c in config.countdowns):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such countdown")
        config.countdowns = [item if c.id == countdown_id else c for c in config.countdowns]

    ctx.local.store.update(apply)
    return _public(ctx)


@router.delete("/countdowns/{countdown_id}")
async def remove_countdown(
    countdown_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    def apply(config: StandaloneConfig) -> None:
        config.countdowns = [c for c in config.countdowns if c.id != countdown_id]

    ctx.local.store.update(apply)
    return _public(ctx)


# --- trash day (#157) -----------------------------------------------------------------------

TRASH_FEATURE = "trash_day"


def _trash_out(day: TrashDay) -> dict[str, Any]:
    day_skips = set(day.skip_holidays)
    found = trash.next_pickups(day, date.today())
    return {
        **day.model_dump(mode="json"),
        "next": found[1].isoformat() if found else None,
        "next_recycling": trash.recycling_on(day, found[0]) if found else False,
        # A holiday moved it a day (#136).
        "next_moved": bool(found and found[0] != found[1]),
        # The looked-up days off for about a year, each with its switch (#136).
        "looked_up": [
            {"key": key, "date": when.isoformat(), "skipped": key in day_skips}
            for key, when in holidays.upcoming(day.holiday_country, date.today())
        ] if day.holiday_country else [],
    }


@router.get("/trash/next")
async def next_trash(
    ctx: AppContext = Depends(get_context),
    _viewer: Any = Depends(require_viewer),
) -> dict[str, Any]:
    """What a screen says about trash day now: from the evening before, and
    on the day. Nothing while the feature is off or no weekday is picked."""
    from homeframe.features.gates import feature_on

    day = ctx.local.config().trash
    if day.weekday is None or not feature_on(ctx, TRASH_FEATURE):
        return {"trash": None}
    return {"trash": trash.showing(day, datetime.now().astimezone())}


class TrashBody(BaseModel):
    #: 0 Monday to 6 Sunday; null turns trash day off.
    weekday: int | None = Field(default=None, ge=0, le=6)
    recycling: Literal["never", "every", "alternate"] = "never"
    recycling_starts: str | None = Field(default=None, max_length=10)
    evening_from: str = Field(default="17:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    #: Days with no pickup (YYYY-MM-DD): that week's pickup moves a day later.
    holidays: list[str] = Field(default_factory=list, max_length=60)
    #: Look the hauler's usual days off up for this country; null: off.
    holiday_country: Literal["US", "CA", "GB"] | None = None
    #: Looked-up days off the hauler works anyway, by key.
    skip_holidays: list[str] = Field(default_factory=list, max_length=20)


@router.put("/trash")
async def set_trash(
    body: TrashBody,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    from homeframe.features.gates import switch_on_use

    # A holiday long past moves nothing more: let it go, so the list stays short.
    recent = (date.today() - timedelta(days=30)).isoformat()
    fields = {**body.model_dump(), "holidays": [d for d in body.holidays if d >= recent]}
    try:
        day = TrashDay(**fields)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Every other week needs a real date in a week recycling goes out, "
            "and each holiday needs a real date.",
        ) from exc

    def apply(config: StandaloneConfig) -> None:
        config.trash = day

    ctx.local.store.update(apply)
    # Picking a day is turning it on; clearing the day turns it off.
    switch_on_use(ctx, TRASH_FEATURE, day.weekday is not None)
    return _public(ctx)


# --- calendars through a signed-in account -------------------------------------------------

#: A sign-in under way is forgotten this long after its code runs out.
SIGNIN_GRACE = 60.0
MAX_SIGNINS = 5
MAX_ACCOUNTS = 10


class SignInStart(BaseModel):
    provider: Literal["google", "microsoft"]
    #: Not needed when signing in again (`account`): the account's own is used.
    client_id: str = Field(default="", max_length=300)
    #: Google only (its clients have one); never sent back.
    client_secret: str = Field(default="", max_length=300)
    tenant: str = Field(default="common", max_length=100)
    #: "device": a code to type in; "paste" (Google): a link, then the address pasted back.
    method: Literal["device", "paste"] = "device"
    #: Microsoft only: sign in for Microsoft To Do as well (its lists, two-way).
    tasks: bool = False
    #: Let Homeframe change the account's calendars (the wider permission, #239).
    writes: bool = False
    #: Sign this account in again (to allow changes, or To Do): it keeps its
    #: calendars, and the sign-in must be the same account.
    account: str = Field(default="", max_length=40)


class SignInPoll(BaseModel):
    flow: str = Field(min_length=8, max_length=64)


class SignInFinish(SignInPoll):
    pasted: str = Field(min_length=1, max_length=4096)


def _tidy_signins(ctx: AppContext) -> None:
    now = time.time()
    for flow, item in list(ctx.local.signins.items()):
        if item["expires_at"] + SIGNIN_GRACE < now:
            ctx.local.signins.pop(flow, None)


def _account_error(exc: accounts.AccountError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


@router.post("/accounts/start")
async def start_sign_in(
    body: SignInStart,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    _tidy_signins(ctx)
    if len(ctx.local.signins) >= MAX_SIGNINS:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many sign-ins at once. Wait a few minutes."
        )
    again = ctx.local.config().account(body.account) if body.account else None
    if body.account and (again is None or again.provider != body.provider):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such account")
    if again is not None:
        # The same app as before: its client ID, tenant and (Google) secret.
        body.client_id = again.client_id
        body.tenant = again.tenant
        body.client_secret = body.client_secret.strip() or ctx.local.store.account_secret(
            again.id, "client_secret")
    elif len(ctx.local.config().accounts) >= MAX_ACCOUNTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "10 accounts at most.")
    client_id = body.client_id.strip()
    if len(client_id) < 8:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "That does not look like a client ID.")
    tenant = (body.tenant or "common").strip()
    if body.provider == "microsoft" and not accounts.valid_tenant(tenant):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "That is not a Microsoft tenant."
        )
    if body.provider == "google" and not body.client_secret.strip():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Google's sign-in needs the client secret too."
        )
    flow = uuid.uuid4().hex
    item: dict[str, Any] = {
        "provider": body.provider,
        "client_id": client_id,
        "client_secret": body.client_secret.strip(),
        "tenant": tenant,
        "method": body.method,
        # Signing in again keeps To Do when the account had it (its lists stay linked).
        "tasks": (body.tasks or (again is not None and again.tasks))
        and body.provider == "microsoft",
        "writes": body.writes,
        "account": again.id if again is not None else "",
    }
    if body.method == "paste":
        if body.provider != "google":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Microsoft signs in with a code."
            )
        try:
            link, verifier, state = accounts.paste_start(client_id, writes=body.writes)
        except accounts.AccountError as exc:
            raise _account_error(exc) from exc
        item.update(verifier=verifier, state=state, expires_at=time.time() + 600)
        ctx.local.signins[flow] = item
        return {"flow": flow, "method": "paste", "auth_url": link, "expires_in": 600}
    try:
        code = await accounts.start_device(
            body.provider, client_id, tenant=tenant, transport=ctx.local._transport,
            **({"tasks": True} if item["tasks"] else {}),
            **({"writes": True} if item["writes"] else {}),
        )
    except accounts.AccountError as exc:
        if exc.code == "scope_refused":
            return {"flow": "", "method": "device", "error": str(exc), "code": exc.code}
        raise _account_error(exc) from exc
    item.update(
        device_code=code.device_code,
        interval=code.interval,
        next_poll=time.time() + code.interval,
        expires_at=time.time() + code.expires_in,
    )
    ctx.local.signins[flow] = item
    return {
        "flow": flow,
        "method": "device",
        "user_code": code.user_code,
        "verification_url": code.verification_url,
        "interval": code.interval,
        "expires_in": code.expires_in,
    }


async def _connect(
    ctx: AppContext, item: dict[str, Any], tokens: accounts.Tokens, request: Request, admin: Any
) -> str:
    """Keep a finished sign-in as an account; its id."""
    try:
        found = await accounts.list_calendars(
            item["provider"], tokens.access_token, transport=ctx.local._transport
        )
    except accounts.AccountError:
        found = []
    label = accounts.account_label(found, item["provider"])
    if item.get("account"):
        return await _connect_again(ctx, item, tokens, found, request, admin)
    chosen: dict[str, str] = {}

    def add(config: StandaloneConfig) -> None:
        chosen["id"] = slug(f"{item['provider']} account", {a.id for a in config.accounts})
        config.accounts.append(
            CalendarAccount(
                id=chosen["id"],
                provider=item["provider"],
                label=label,
                client_id=item["client_id"],
                tenant=item["tenant"],
                connected_at=time.time(),
                tasks=bool(item.get("tasks")),
                writes=bool(item.get("writes")),
            )
        )

    ctx.local.store.update(add)
    account_id = chosen["id"]
    ctx.local.store.set_account_secret(account_id, "refresh_token", tokens.refresh_token)
    if item.get("client_secret"):
        ctx.local.store.set_account_secret(account_id, "client_secret", item["client_secret"])
    ctx.local.tokens.put(account_id, tokens)
    ctx.audit.record(
        actor=admin.id, action="standalone.account.connect", request=request,
        detail={"id": account_id, "provider": item["provider"]},
    )
    return account_id


async def _connect_again(
    ctx: AppContext, item: dict[str, Any], tokens: accounts.Tokens,
    found: list[dict[str, Any]], request: Request, admin: Any,
) -> str:
    """A sign-in again for an account already here (wider permissions): its
    new refresh token and what it now allows, its calendars kept. Refused
    when it is another account: none of its calendars is in the sign-in."""
    account_id = item["account"]
    account = ctx.local.config().account(account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such account")
    mine = {c.remote_id for c in ctx.local.config().calendars if c.account == account_id}
    seen = {c["remote_id"] for c in found}
    if not found or (mine and not mine & seen):
        await accounts.revoke(item["provider"], tokens.refresh_token,
                              transport=ctx.local._transport)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"That is another account: sign in as {account.label or 'the same account'}.",
        )

    def apply(config: StandaloneConfig) -> None:
        target = config.account(account_id)
        if target is not None:
            target.writes = bool(item.get("writes"))
            target.tasks = bool(item.get("tasks"))
            if not target.writes:
                for calendar in config.calendars:
                    if calendar.account == account_id:
                        calendar.writable, calendar.queue = False, []

    ctx.local.store.update(apply)
    ctx.local.store.set_account_secret(account_id, "refresh_token", tokens.refresh_token)
    if item.get("client_secret"):
        ctx.local.store.set_account_secret(account_id, "client_secret", item["client_secret"])
    ctx.local.forget_account(account_id)
    ctx.local.tokens.put(account_id, tokens)
    for calendar in ctx.local.config().calendars:
        if calendar.account == account_id:
            ctx.local.forget_feed(calendar.id)
    ctx.audit.record(
        actor=admin.id, action="standalone.account.reconnect", request=request,
        detail={"id": account_id, "provider": item["provider"],
                "writes": bool(item.get("writes")), "tasks": bool(item.get("tasks"))},
    )
    await ctx.local.sources_changed()
    return account_id


@router.post("/accounts/poll")
async def poll_sign_in(
    body: SignInPoll,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    item = ctx.local.signins.get(body.flow)
    if item is None or item.get("method") != "device":
        return {"state": "expired"}
    now = time.time()
    if now > item["expires_at"]:
        ctx.local.signins.pop(body.flow, None)
        return {"state": "expired"}
    if now < item["next_poll"]:
        # Never faster than the provider asked, however often the admin asks.
        return {"state": "pending", "interval": item["interval"]}
    item["next_poll"] = now + item["interval"]
    try:
        tokens = await accounts.poll_device(
            item["provider"], item["client_id"], item["device_code"],
            client_secret=item["client_secret"], tenant=item["tenant"],
            transport=ctx.local._transport,
        )
    except accounts.AccountError as exc:
        if exc.code == "slow_down":
            item["interval"] += 5
            item["next_poll"] = now + item["interval"]
            return {"state": "pending", "interval": item["interval"]}
        if exc.code == "pending":
            return {"state": "pending", "interval": item["interval"]}
        if exc.code in ("denied", "expired", "bad_client", "scope_refused"):
            ctx.local.signins.pop(body.flow, None)
        return {"state": "failed", "error": str(exc), "code": exc.code}
    ctx.local.signins.pop(body.flow, None)
    account_id = await _connect(ctx, item, tokens, request, admin)
    return {"state": "done", "account": account_id, "standalone": _public(ctx)}


@router.post("/accounts/finish")
async def finish_sign_in(
    body: SignInFinish,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    item = ctx.local.signins.get(body.flow)
    if item is None or item.get("method") != "paste" or time.time() > item["expires_at"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "That sign-in ran out. Start again."
        )
    try:
        code = accounts.code_from_pasted(body.pasted, item["state"])
        tokens = await accounts.paste_finish(
            item["client_id"], item["client_secret"], code, item["verifier"],
            transport=ctx.local._transport,
        )
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    ctx.local.signins.pop(body.flow, None)
    account_id = await _connect(ctx, item, tokens, request, admin)
    return {"state": "done", "account": account_id, "standalone": _public(ctx)}


def _account_or_404(ctx: AppContext, account_id: str) -> CalendarAccount:
    account = ctx.local.config().account(account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such account")
    return account


@router.get("/accounts/{account_id}/calendars")
async def account_calendars(
    account_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    account = _account_or_404(ctx, account_id)
    try:
        token = await ctx.local.access_token(account)
        found = await accounts.list_calendars(
            account.provider, token, transport=ctx.local._transport
        )
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    added = {
        c.remote_id: c.id for c in ctx.local.config().calendars if c.account == account.id
    }
    return {
        "calendars": [
            {**item, "added": item["remote_id"] in added, "id": added.get(item["remote_id"], "")}
            for item in found
        ]
    }


class AccountCalendarBody(BaseModel):
    remote_id: str = Field(min_length=1, max_length=1024)
    name: str = Field(default="", max_length=60)
    colour: str | None = None
    person: str = Field(default="", max_length=64)
    refresh_minutes: int = 30
    #: Events can be changed from Homeframe: only for an account signed in
    #: with changes allowed, and a calendar it may change.
    writable: bool = False


@router.post("/accounts/{account_id}/calendars")
async def add_account_calendar(
    account_id: str,
    body: AccountCalendarBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    account = _account_or_404(ctx, account_id)
    try:
        token = await ctx.local.access_token(account)
        found = await accounts.list_calendars(
            account.provider, token, transport=ctx.local._transport
        )
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    remote = next((c for c in found if c["remote_id"] == body.remote_id), None)
    if remote is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That calendar is not in the account.")
    config = ctx.local.config()
    if any(c.account == account.id and c.remote_id == body.remote_id for c in config.calendars):
        raise HTTPException(status.HTTP_409_CONFLICT, "That calendar is already added.")
    if len(config.calendars) >= 30:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "That is a lot of calendars: 30 at most."
        )
    name = (body.name or remote["name"] or "Calendar").strip()[:60]
    whose = ctx.people.get(body.person) if body.person else None
    colour = (
        body.colour
        or (whose.colour if whose is not None else None)
        or remote["colour"]
        or PALETTE[len(config.calendars) % len(PALETTE)]
    )
    try:
        source = CalendarSource(
            id="new", name=name, kind=account.provider, colour=colour, person=body.person,
            refresh_minutes=body.refresh_minutes, account=account.id, remote_id=body.remote_id,
            writable=body.writable and account.writes and bool(remote.get("writable")),
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    def add(config: StandaloneConfig) -> None:
        new_id = slug(name, {c.id for c in config.calendars})
        config.calendars.append(source.model_copy(update={"id": new_id}))

    ctx.local.store.update(add)
    ctx.audit.record(
        actor=admin.id, action="standalone.calendar.add", request=request,
        detail={"kind": account.provider, "account": account.id},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


@router.delete("/accounts/{account_id}")
async def disconnect_account(
    account_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    account = _account_or_404(ctx, account_id)
    revoked = await accounts.revoke(
        account.provider,
        ctx.local.store.account_secret(account.id, "refresh_token"),
        transport=ctx.local._transport,
    )
    removed: list[str] = []

    def apply(config: StandaloneConfig) -> None:
        removed.extend(c.id for c in config.calendars if c.account == account.id)
        config.calendars = [c for c in config.calendars if c.account != account.id]
        config.accounts = [a for a in config.accounts if a.id != account.id]
        for item in config.lists:
            if item.source == "microsoft_todo" and item.account == account.id:
                # Its To Do lists stay as Homeframe's own, with their items.
                item.unlink()

    ctx.local.store.update(apply)
    ctx.local.store.forget_account(account.id)
    ctx.local.forget_account(account.id)
    for calendar_id in removed:
        ctx.local.forget_feed(calendar_id)
    ctx.audit.record(
        actor=admin.id, action="standalone.account.disconnect", request=request,
        detail={"id": account.id, "revoked": revoked},
    )
    await ctx.local.sources_changed()
    return {**_public(ctx), "revoked": revoked}
