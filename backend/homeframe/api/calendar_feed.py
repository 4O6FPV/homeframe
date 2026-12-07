"""The calendar feed (core/calendar_feed.py, #146).

  GET    /api/calendar-feed               the admin: on or off, and who has a link
  PUT    /api/calendar-feed               the admin: turn it on or off
  POST   /api/calendar-feed/link          the admin: make or reset a link; the
                                          only answer that ever holds it
  DELETE /api/calendar-feed/link          the admin: remove a link
  PUT    /api/calendar-feed/calendars     the admin: which calendars the
                                          household's link shares (#174)
  GET    /api/calendar-feed/{token}.ics   anyone holding the link: the calendar

The last one takes no session: a phone's calendar app cannot sign in. The link
is the credential, so a wrong one is a plain 404, the address is never logged,
and each client address is held to `READS_PER_MINUTE`.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import _client_ip, get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.calendar_feed import CACHE_SECONDS, MAX_CALENDARS, feed_of
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.models.dashboard import CALENDAR_ENTITY_PATTERN
from homeframe.models.person import PERSON_ID_PATTERN
from homeframe.panels import quick

log = get_logger(__name__)

router = APIRouter(prefix="/api/calendar-feed", tags=["calendar-feed"])

READS_PER_MINUTE = 30
_reads = RateLimiter(max_events=READS_PER_MINUTE, window_seconds=60.0)
#: How long a calendar app waits before asking again when the read failed.
RETRY_SECONDS = 300


class FeedSwitch(BaseModel):
    enabled: bool


class LinkRequest(BaseModel):
    #: Whose link; none is the household's.
    person: str | None = Field(default=None, pattern=PERSON_ID_PATTERN)


class CalendarChoice(BaseModel):
    #: The household link's calendars; none goes back to what the screens show.
    calendars: list[Annotated[str, Field(pattern=CALENDAR_ENTITY_PATTERN)]] | None = Field(
        default=None, max_length=MAX_CALENDARS
    )


def _status(ctx: AppContext) -> dict[str, Any]:
    """The feed's state, and the calendars an admin can choose from: every
    calendar the house has, each with whose own it is (so nobody's private
    calendar is shared with the household by accident)."""
    state = feed_of(ctx).status()
    owner: dict[str, str] = {}
    for person in ctx.people.list():
        for calendar in person.own_calendars:
            owner.setdefault(calendar, person.display_name or person.id)
    names = {
        e.entity_id: e.name or ""
        for e in quick._entities(ctx, "calendar")  # noqa: SLF001
    }
    # One that is shared but no longer listed is still offered, to be unticked.
    for calendar in (*state["default_calendars"], *(state["calendars"] or [])):
        names.setdefault(calendar, "")
    gone = set(state["gone"])
    choices = [
        {"id": calendar, "name": quick._name(None, calendar, name),  # noqa: SLF001
         "owner": owner.get(calendar), "gone": calendar in gone}
        for calendar, name in names.items()
    ]
    choices.sort(key=lambda c: (c["owner"] is not None, c["name"].casefold()))
    return {**state, "choices": choices}


def _path(token: str) -> str:
    return f"/api/calendar-feed/{token}.ics"


def _person(ctx: AppContext, person_id: str | None) -> str | None:
    if person_id is not None and ctx.people.get(person_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such person.")
    return person_id


@router.get("")
def read_feed(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return _status(ctx)


@router.put("/calendars")
def choose_calendars(
    body: CalendarChoice,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Which calendars the household's link shares. A person's link is not
    changed by it: theirs still adds only their own."""
    feed_of(ctx).set_calendars(body.calendars)
    ctx.audit.record(
        actor=admin.id, action="calendar_feed.calendars",
        detail={"calendars": body.calendars}, request=request,
    )
    return _status(ctx)


@router.put("")
def switch_feed(
    body: FeedSwitch,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    feed = feed_of(ctx)
    feed.set_enabled(body.enabled)
    ctx.audit.record(
        actor=admin.id, action="calendar_feed.switch", detail={"enabled": body.enabled},
        request=request,
    )
    return _status(ctx)


@router.post("/link")
def make_link(
    body: LinkRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """A new link for the household or one person. An old one stops at once."""
    feed = feed_of(ctx)
    token = feed.new_link(_person(ctx, body.person))
    ctx.audit.record(
        actor=admin.id, action="calendar_feed.link", target=body.person or "house",
        request=request,
    )
    # The only time the link is ever sent.
    return {**_status(ctx), "path": _path(token)}


@router.delete("/link")
def remove_link(
    request: Request,
    person: str | None = Query(default=None, pattern=PERSON_ID_PATTERN),
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    feed = feed_of(ctx)
    feed.remove_link(person)
    ctx.audit.record(
        actor=admin.id, action="calendar_feed.unlink", target=person or "house",
        request=request,
    )
    return _status(ctx)


@router.get("/{token}.ics")
async def read_calendar(
    token: str, request: Request, ctx: AppContext = Depends(get_context)
) -> Response:
    client = _client_ip(request)
    if not _reads.check(client):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests.",
            headers={"Retry-After": str(_reads.retry_after(client))},
        )
    try:
        body = await feed_of(ctx).ics(token)
    except Exception as exc:  # noqa: BLE001 - whatever failed, the address stays out of the log
        # Not an empty calendar: a phone would drop every event it holds. And
        # never an unhandled error, whose report would carry the link.
        log.warning("calendar_feed_failed", error=type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The calendars could not be read just now.",
            headers={"Retry-After": str(RETRY_SECONDS)},
        ) from exc
    if body is None:
        # Wrong, reset, or switched off: all one answer.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Cache-Control": f"private, max-age={CACHE_SECONDS}",
            "Content-Disposition": 'inline; filename="homeframe.ics"',
            "X-Robots-Tag": "noindex",
        },
    )
