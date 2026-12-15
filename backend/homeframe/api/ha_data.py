"""Service-backed data for widgets — FR-W-7, FR-W-8, FR-W-10.

Calendars, to-do lists, and weather forecasts share an awkward property: the
data a widget needs is *not* in the entity's state. A `calendar.*` entity's
state is only its next event; a `todo.*` entity's state is an item count; a
`weather.*` entity carries current conditions but its forecast moved out of
attributes and into the `weather.get_forecasts` service.

So all three are service calls with `return_response: true`, which is why they
live here rather than being read from the state store. `require_viewer`,
because a panel needs them. The writes beside them — a to-do item, a calendar
event — go through the service-call layer like any other control.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import entity_scope, get_context, require_viewer
from homeframe.auth.users import User
from homeframe.core import calendar_edit
from homeframe.core.calendar_filter import shown
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.ha.errors import HAError, HANotConnected
from homeframe.ha.local import is_local
from homeframe.ha.service import ServiceCallError, ServiceCallResult
from homeframe.ha.urls import rest_url
from homeframe.models.dashboard import ENTITY_ID_RE

log = get_logger(__name__)

router = APIRouter(prefix="/api/ha", tags=["ha-data"])

# A calendar view spans at most a month or two; anything wider is a mistake or
# an attempt to make HA's recorder do a lot of work.
MAX_CALENDAR_DAYS = 90
MAX_ENTITIES = 25


class TodoItemRequest(BaseModel):
    entity_id: str = Field(max_length=255)
    item: str = Field(min_length=1, max_length=512)
    status: str | None = Field(default=None, pattern="^(needs_action|completed)$")
    rename: str | None = Field(default=None, max_length=512)
    # A task's details (#239), only when sent; null or "" clears one. Home
    # Assistant's own names for the due date; `priority` and `parent` (an
    # item's uid) are Homeframe's lists' own (the list's `task_fields` say which).
    due_date: str | None = Field(default=None, max_length=10)
    due_datetime: str | None = Field(default=None, max_length=40)
    priority: str | None = Field(default=None, pattern="^(|high|medium|low)$")
    parent: str | None = Field(default=None, max_length=512)

    def details(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in ("due_date", "due_datetime", "priority", "parent")
                if k in self.model_fields_set}


class CalendarEventRef(BaseModel):
    """One event of one calendar: a delete's whole request."""

    entity_id: str = Field(max_length=255)
    uid: str = Field(min_length=1, max_length=1024)
    # One occurrence of a repeating event; absent for a single event, or for
    # every occurrence of a repeating one.
    recurrence_id: str | None = Field(default=None, max_length=255)
    # "THISANDFUTURE": that occurrence and the ones after it (#129).
    recurrence_range: str | None = Field(default=None, max_length=32)


class CalendarEventFields(BaseModel):
    """What the screen's event sheet edits."""

    entity_id: str = Field(max_length=255)
    summary: str = Field(min_length=1, max_length=255)
    all_day: bool = False
    # All day: dates, the end exclusive. Timed: datetimes with their offset.
    start: str = Field(max_length=64)
    end: str = Field(max_length=64)
    description: str = Field(default="", max_length=4000)
    location: str = Field(default="", max_length=255)
    # How it repeats, an iCalendar RRULE (core/calendar_repeat.py); none for once.
    rrule: str | None = Field(default=None, max_length=255)


class CalendarEventChange(CalendarEventFields):
    uid: str = Field(min_length=1, max_length=1024)
    recurrence_id: str | None = Field(default=None, max_length=255)
    recurrence_range: str | None = Field(default=None, max_length=32)


def _caller(principal: object) -> str:
    """The audit and rate-limit key: a person's account, or a wall's token."""
    if isinstance(principal, User):
        return f"user:{principal.id}"
    return f"panel:{getattr(principal, 'id', 'unknown')}"


def _validated(entity_id: str, *, domain: str | None = None) -> str:
    if not ENTITY_ID_RE.match(entity_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid entity_id: {entity_id!r}",
        )
    if domain and not entity_id.startswith(f"{domain}."):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Expected a {domain}.* entity, got {entity_id!r}",
        )
    return entity_id


def _entity_list(raw: str, *, domain: str | None = None) -> list[str]:
    entities = [item.strip() for item in raw.split(",") if item.strip()]
    if not entities:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="No entities given"
        )
    if len(entities) > MAX_ENTITIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"At most {MAX_ENTITIES} entities per request",
        )
    return [_validated(entity, domain=domain) for entity in entities]


async def _call_with_response(
    ctx: AppContext, domain: str, service: str, target: dict, data: dict
) -> Any:
    """`call_service` with `return_response`, which is how HA returns data."""
    try:
        result = await ctx.ha.send_command(
            "call_service",
            domain=domain,
            service=service,
            target=target,
            service_data=data,
            return_response=True,
        )
    except HANotConnected as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant is not connected",
        ) from exc
    except HAError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return (result or {}).get("response", {}) if isinstance(result, dict) else {}


# --- calendars (FR-W-7) ----------------------------------------------------


@router.get("/calendar")
async def calendar_events(
    entity_ids: str = Query(..., max_length=2048),
    start: str | None = Query(default=None, max_length=64),
    end: str | None = Query(default=None, max_length=64),
    editable: bool = Query(default=False),
    ctx: AppContext = Depends(get_context),
    principal: User | object = Depends(require_viewer),
) -> dict:
    """Events across several calendars, merged and tagged by source.

    A `calendar.*` entity's *state* is only its next event, so a widget that
    read state could never show a week. `calendar.get_events` is the only way
    to get a range.

    With `editable`, the answer also says what this caller may do to each
    calendar (`editable: {entity_id: ["create", "delete", "update"]}`), and a
    calendar it may change or delete on is read with each event's `uid` —
    which `get_events` does not give, and an edit cannot be aimed without.
    """
    entities = _entity_list(entity_ids, domain="calendar")

    now = datetime.now(UTC)
    start_dt = _parse_time(start) or now
    end_dt = _parse_time(end) or (start_dt + timedelta(days=7))
    if end_dt <= start_dt:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="end must be after start"
        )
    if (end_dt - start_dt).days > MAX_CALENDAR_DAYS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Range must be at most {MAX_CALENDAR_DAYS} days",
        )

    response = await _call_with_response(
        ctx,
        "calendar",
        "get_events",
        {"entity_id": entities},
        {"start_date_time": start_dt.isoformat(), "end_date_time": end_dt.isoformat()},
    )
    response = dict(response or {})

    rights = calendar_edit.rights(ctx, principal, entities) if editable else {}
    for entity_id, verbs in rights.items():
        if not {"update", "delete"} & set(verbs):
            continue
        # A calendar whose REST read fails keeps its service read: shown, but
        # with no uid to edit by — the sheet then offers no edit on it.
        listed = await _rest_events(ctx, entity_id, start_dt, end_dt)
        if listed is not None:
            response[entity_id] = {"events": listed}

    # HA keys the response by entity id; the widget wants one merged list with
    # each event knowing which calendar it came from (for color-coding).
    events: list[dict[str, Any]] = []
    hide = ctx.appearance.get().calendar_hide
    for entity_id, payload in response.items():
        # A linked calendar's own color (standalone/), so the screens match the admin.
        colour = _local_colour(ctx, entity_id)
        for event in (payload or {}).get("events", []):
            if shown(event, hide):
                extra = {"colour": colour} if colour else {}
                events.append({**event, "entity_id": entity_id, **extra})

    events.sort(key=lambda event: str(event.get("start", "")))
    body: dict[str, Any] = {
        "events": events, "start": start_dt.isoformat(), "end": end_dt.isoformat(),
    }
    if editable:
        body["editable"] = rights
    return body


# Long enough for a busy HA to list a fortnight, short enough that the sheet
# falls back to its read-only events rather than hanging.
CALENDAR_REST_TIMEOUT_SECONDS = 6.0


async def _rest_events(
    ctx: AppContext, entity_id: str, start: datetime, end: datetime
) -> list[dict[str, Any]] | None:
    """One calendar's events with their `uid`s, through HA's REST calendar read.

    None when it cannot be read; the caller then keeps the service's events.
    """
    if ctx.local is not None and ctx.local.owns(entity_id):
        # One of Homeframe's own calendars (standalone/hub.py): its events
        # already carry their `uid`, and Home Assistant has never heard of it.
        return None
    connection = ctx.ha_config.get()
    token = ctx.ha_config.get_token()
    if connection is None or not token:
        return None
    try:
        async with httpx.AsyncClient(timeout=CALENDAR_REST_TIMEOUT_SECONDS) as client:
            upstream = await client.get(
                rest_url(connection.base_url, f"/api/calendars/{entity_id}"),
                params={"start": start.isoformat(), "end": end.isoformat()},
                headers={"Authorization": f"Bearer {token}"},
            )
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        log.warning("calendar_rest_failed", entity_id=entity_id, error=type(exc).__name__)
        return None
    if upstream.status_code != 200:
        log.warning("calendar_rest_failed", entity_id=entity_id, status=upstream.status_code)
        return None
    try:
        listed = upstream.json()
    except ValueError:
        return None
    if not isinstance(listed, list):
        return None
    return [calendar_edit.from_rest(event) for event in listed if isinstance(event, dict)]


def _may_change(ctx: AppContext, principal: object, entity_id: str, verb: str) -> None:
    """The two gates (core/calendar_edit.py): this caller, then the calendar."""
    _validated(entity_id, domain="calendar")
    if not calendar_edit.allowed(ctx, principal, entity_id):
        log.warning("calendar_edit_not_allowed", caller=_caller(principal),
                    entity_id=entity_id, verb=verb)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This screen cannot change that calendar",
        )
    if verb not in calendar_edit.supported(ctx.states.get(entity_id)):
        words = {"create": "take new events", "update": "let events be changed",
                 "delete": "let events be deleted"}
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"That calendar does not {words[verb]}",
        )


def _shaped(build: Any, **fields: Any) -> dict[str, Any]:
    try:
        return build(**fields)
    except calendar_edit.EventInvalid as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from None


def _answered(result: ServiceCallResult, fallback: str) -> dict:
    if not result.ok:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=result.error or fallback
        )
    return {"ok": True}


def _refused(exc: ServiceCallError) -> HTTPException:
    code = (status.HTTP_429_TOO_MANY_REQUESTS if exc.code == "rate_limited"
            else status.HTTP_403_FORBIDDEN)
    if getattr(exc, "reason", None):
        # A profile's refusal (docs/PERMISSIONS.md): the glass says it in its own words.
        return HTTPException(status_code=code, detail={
            "error": exc.message, "code": exc.code, "reason": exc.reason})
    return HTTPException(status_code=code, detail=exc.message)


@router.post("/calendar/event")
async def calendar_event_create(
    body: CalendarEventFields,
    ctx: AppContext = Depends(get_context),
    principal: User | object = Depends(require_viewer),
) -> dict:
    """A new event, by `calendar.create_event`; a repeating one by the
    websocket's `calendar/event/create`, the only way a rule reaches HA."""
    _may_change(ctx, principal, body.entity_id, "create")
    if body.rrule:
        command = _shaped(
            calendar_edit.create_command, entity_id=body.entity_id, summary=body.summary,
            all_day=body.all_day, start=body.start, end=body.end, rrule=body.rrule,
            description=body.description, location=body.location,
        )
        try:
            result = await ctx.services.command(
                "calendar/event/create", caller=_caller(principal), **command
            )
        except ServiceCallError as exc:
            raise _refused(exc) from None
        return _answered(result, "Could not add the event")
    data = _shaped(
        calendar_edit.create_data, summary=body.summary, all_day=body.all_day,
        start=body.start, end=body.end, description=body.description, location=body.location,
    )
    try:
        result = await ctx.services.call(
            "calendar", "create_event", target={"entity_id": body.entity_id},
            service_data=data, caller=_caller(principal),
        )
    except ServiceCallError as exc:
        raise _refused(exc) from None
    return _answered(result, "Could not add the event")


@router.post("/calendar/event/update")
async def calendar_event_update(
    body: CalendarEventChange,
    ctx: AppContext = Depends(get_context),
    principal: User | object = Depends(require_viewer),
) -> dict:
    """One event changed: for a repeating one, one occurrence, or that one
    and the following ones (`recurrence_range`)."""
    _may_change(ctx, principal, body.entity_id, "update")
    payload = _shaped(
        calendar_edit.update_payload, entity_id=body.entity_id, uid=body.uid,
        recurrence_id=body.recurrence_id, summary=body.summary, all_day=body.all_day,
        start=body.start, end=body.end, description=body.description, location=body.location,
        rrule=body.rrule, recurrence_range=body.recurrence_range,
    )
    try:
        result = await ctx.services.command(
            "calendar/event/update", caller=_caller(principal), **payload
        )
    except ServiceCallError as exc:
        raise _refused(exc) from None
    return _answered(result, "Could not change the event")


@router.post("/calendar/event/delete")
async def calendar_event_delete(
    body: CalendarEventRef,
    ctx: AppContext = Depends(get_context),
    principal: User | object = Depends(require_viewer),
) -> dict:
    """One event deleted: for a repeating one, an occurrence, it and the
    following ones, or (no `recurrence_id`) the whole series."""
    _may_change(ctx, principal, body.entity_id, "delete")
    payload = _shaped(
        calendar_edit.delete_payload, entity_id=body.entity_id, uid=body.uid,
        recurrence_id=body.recurrence_id, recurrence_range=body.recurrence_range,
    )
    try:
        result = await ctx.services.command(
            "calendar/event/delete", caller=_caller(principal), **payload
        )
    except ServiceCallError as exc:
        raise _refused(exc) from None
    return _answered(result, "Could not delete the event")


# --- to-do (FR-W-8) --------------------------------------------------------


@router.get("/todo")
async def todo_items(
    entity_id: str = Query(..., max_length=255),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    _validated(entity_id, domain="todo")
    response = await _call_with_response(
        ctx, "todo", "get_items", {"entity_id": entity_id}, {}
    )
    items = (response.get(entity_id) or {}).get("items", []) if response else []
    # A list that has had a meal's ingredients reads with each item's aisle and
    # the house's aisle order (groceries/store.py); any other list as before.
    aisles = ctx.groceries.annotate(entity_id, items)
    return {"entity_id": entity_id, "items": items, **(aisles or {})}


@router.post("/todo/add")
async def todo_add(
    body: TodoItemRequest,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
) -> dict:
    _validated(body.entity_id, domain="todo")
    result = await ctx.services.call(
        "todo",
        "add_item",
        target={"entity_id": body.entity_id},
        service_data={"item": body.item, **body.details()},
        caller=_caller(user),
    )
    if not result.ok:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=result.error or "Could not add item"
        )
    return {"ok": True}


@router.post("/todo/update")
async def todo_update(
    body: TodoItemRequest,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
) -> dict:
    """Check/uncheck or rename an item (FR-W-8)."""
    _validated(body.entity_id, domain="todo")
    data: dict[str, Any] = {"item": body.item}
    if body.status:
        data["status"] = body.status
    if body.rename:
        data["rename"] = body.rename
    data.update(body.details())

    result = await ctx.services.call(
        "todo",
        "update_item",
        target={"entity_id": body.entity_id},
        service_data=data,
        caller=_caller(user),
    )
    if not result.ok:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=result.error or "Could not update item",
        )
    return {"ok": True}


# --- entity pictures --------------------------------------------------------


# Long enough to catch a fetch through a busy HA, short enough that a panel
# full of avatars does not queue behind a dead one.
PICTURE_TIMEOUT_SECONDS = 5.0


@router.get("/picture")
async def entity_picture(
    entity_id: str = Query(..., max_length=255),
    # The panel's cache-buster: it varies `v` with the picture value so a new
    # track is a new URL. Accepted and deliberately unused — the Cache-Control
    # below is what it exists to bust. Long: it is HA's whole picture path, and a
    # media proxy path with its token and cache key is over 128 characters; the
    # old cap answered 422 and every album cover on the walls was blank (2026-10-28).
    v: str | None = Query(default=None, max_length=2048),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> Response:
    """Relay one entity's `entity_picture` from the Home Assistant host.

    HA hands out album art and person avatars as HASS-host-relative paths —
    `/api/media_player_proxy/media_player.office_sonos?token=…` — and the state
    stream relays them verbatim. A panel resolving that path against *our*
    origin got a 404 on every cover and every avatar, fleet-wide, because the
    route only ever existed on the HA host.

    The path is read from our own state cache, never from the request, so this
    cannot be aimed anywhere but the configured HA host: the client names an
    entity, and HA named the path. A panel may only ask about its own boards'
    entities (security-5) — a person's photo is as private as their history.
    """
    _validated(entity_id)
    if scope is not None and entity_id not in scope:
        log.warning("entity_read_not_allowed", entity_id=entity_id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{entity_id} is not on this panel's board",
        )
    state = ctx.states.get(entity_id) or {}
    picture = (state.get("attributes") or {}).get("entity_picture")
    # Anything but a host-relative path is not ours to fetch — an entity with
    # no picture, an entity we do not hold, and the occasional integration that
    # emits an absolute URL all land on the same honest 404. `//host/…` is
    # scheme-relative, which is an absolute URL wearing a leading slash.
    if (
        not isinstance(picture, str)
        or not picture.startswith("/")
        or picture.startswith("//")
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No picture for {entity_id}",
        )

    connection = ctx.ha_config.get()
    if connection is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant is not configured",
        )

    # The bearer token is harmless where the path's own `token=` query
    # suffices (the media proxy), and required where it does not (a person's
    # uploaded photo under /api/image/serve).
    headers = {}
    token = ctx.ha_config.get_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        async with httpx.AsyncClient(timeout=PICTURE_TIMEOUT_SECONDS) as client:
            upstream = await client.get(
                rest_url(connection.base_url, picture), headers=headers
            )
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        # The class name, not str(exc): httpx error text can embed the request
        # URL, and the URL carries the picture's access token.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not fetch the picture: {type(exc).__name__}",
        ) from None
    if upstream.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Home Assistant answered HTTP {upstream.status_code} for the picture",
        )

    return Response(
        content=upstream.content,
        media_type=upstream.headers.get("content-type") or "application/octet-stream",
        # An hour, privately. The panel's `v` varies with the picture value, so
        # a changed track busts this by URL rather than by waiting it out.
        headers={"Cache-Control": "private, max-age=3600"},
    )


# --- weather (FR-W-10) -----------------------------------------------------


@router.get("/weather/forecast")
async def weather_forecast(
    entity_id: str = Query(..., max_length=255),
    forecast_type: str = Query(default="daily", pattern="^(daily|hourly|twice_daily)$"),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """Forecast via `weather.get_forecasts`.

    Forecasts left `weather.*` attributes in HA 2024.4; a widget reading
    attributes would show current conditions and an empty forecast, which looks
    like a bug in us rather than a moved API.
    """
    _validated(entity_id, domain="weather")
    response = await _call_with_response(
        ctx,
        "weather",
        "get_forecasts",
        {"entity_id": entity_id},
        {"type": forecast_type},
    )
    forecast = (response.get(entity_id) or {}).get("forecast", []) if response else []
    return {"entity_id": entity_id, "type": forecast_type, "forecast": forecast,
            **_forecast_units(ctx, entity_id)}


def _forecast_units(ctx: AppContext, entity_id: str) -> dict:
    """Homeframe's own weather says its units and whether they follow the
    language (#95), so a screen in another language converts the forecast as
    it does the state (frontend core/weather-units.js). Home Assistant's: nothing."""
    if not is_local(entity_id):
        return {}
    from homeframe.standalone.weather_units import FOLLOWS, units_of

    attributes = (ctx.states.get(entity_id) or {}).get("attributes") or {}
    units = units_of(attributes)
    if units is None:
        return {}
    return {"units": units, FOLLOWS: bool(attributes.get(FOLLOWS))}


def _local_colour(ctx: AppContext, entity_id: str) -> str:
    if not is_local(entity_id):
        return ""
    state = ctx.states.get(entity_id) or {}
    colour = (state.get("attributes") or {}).get("colour")
    return colour if isinstance(colour, str) else ""


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid timestamp: {value!r}",
        ) from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
