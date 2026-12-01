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
  DELETE /api/standalone/weather
  POST   /api/standalone/lists               a new list
  PUT    /api/standalone/lists/{id}          rename
  DELETE /api/standalone/lists/{id}
  GET    /api/standalone/countdowns/next     any screen: the countdowns showing now
  POST/PUT/DELETE /api/standalone/countdowns[/{id}]

A list's items are read and changed through the same endpoints as Home
Assistant's lists (`/api/ha/todo`), with `todo.homeframe_<id>`: the screens
need nothing new. Feed links and passwords are written to the secret store
and never sent back (`has_link`).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.core.context import AppContext
from homeframe.standalone import countdowns, ics, weather
from homeframe.standalone.model import (
    PALETTE,
    CalendarSource,
    Countdown,
    LocalList,
    StandaloneConfig,
    WeatherSource,
    slug,
)

router = APIRouter(prefix="/api/standalone", tags=["standalone"])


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
                "link_host": ics.redact_url(ctx.local.store.calendar_url(source.id)),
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
        "lists": [
            {
                "id": item.id,
                "name": item.name,
                "kind": item.kind,
                "entity_id": item.entity_id,
                "open": sum(1 for i in item.items if i.status == "needs_action"),
            }
            for item in config.lists
        ],
        "countdowns": [c.model_dump(mode="json") for c in config.countdowns],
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
    kind: Literal["ics", "caldav"] = "ics"
    username: str = Field(default="", max_length=200)
    password: str | None = Field(default=None, max_length=400)
    colour: str | None = None
    person: str = Field(default="", max_length=64)
    refresh_minutes: int = 30
    on_screens: bool = True
    countdown: bool = False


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
    if not body.url or not ics.valid_url(body.url):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That is not a web link.")
    tried = await _try_calendar(
        CalendarTest(
            url=body.url, kind=body.kind, username=body.username, password=body.password or ""
        )
    )
    if not tried["ok"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, tried["error"])
    config = ctx.local.config()
    if len(config.calendars) >= 30:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "That is a lot of calendars: 30 at most."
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
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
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
    old_url = ctx.local.store.calendar_url(calendar_id)
    link_changed = bool(body.url) and ics.normalise_url(body.url or "") != old_url
    if link_changed:
        if not ics.valid_url(body.url or ""):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That is not a web link.")
        if (
            body.kind == "caldav"
            and not body.password
            and _host(body.url or "") != _host(old_url)
        ):
            # The stored app password is never sent to a server it was not typed for.
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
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
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, tried["error"])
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
                )

    try:
        ctx.local.store.update(apply)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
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
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "20 lists at most.")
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
    def apply(config: StandaloneConfig) -> None:
        config.lists = [item for item in config.lists if item.id != list_id]

    ctx.local.store.update(apply)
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
            status.HTTP_422_UNPROCESSABLE_ENTITY, "That date is not a real day."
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
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "100 countdowns at most.")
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
