"""The calendar feed (#146): the house's calendar, published back out by link.

A phone's calendar app subscribes to an address and reads it every so often.
This makes that address: iCalendar (RFC 5545) for the whole household, or for
one person, read-only, behind a secret link that can be reset. Off until an
admin turns it on.

**The link is the credential.** Each one is 32 random bytes from `secrets`,
shown once when it is made and kept only as a digest (auth/tokens.py), the
way a webhook's id is (storage/api_tokens.py). A reset makes a new one and the
old address stops at once. A wrong, old or switched-off link is all the same
"not found": nothing says whether it ever worked.

**What a feed holds** is what the screens already show, never more:

- the household's: the calendars the published boards read
  (`rules/looking.py board_sources`) and those of people who share their day
  on every screen (`brief.everywhere`), the morning brief's own rule for the
  house (brief/service.py `for_house`);
- a person's: those, and their own calendars (People → their calendars).

Events whose title holds one of the house's hidden words are left out, as on
every screen (core/calendar_filter.py). The day's dinner from the meal plan is
an all-day event, as the family calendar shows it under each day. Chores are
not on the family calendar, so they are not here.

**Repeats come expanded.** Home Assistant answers `calendar.get_events` with
each occurrence in the window, never the rule, so the feed lists occurrences:
`PAST_DAYS` back and `AHEAD_DAYS` ahead (together the 90 days the calendar API
allows a read). Timed events are written in UTC, all-day events as dates. An
event has no id of its own in that answer, so its UID is a digest of its
title, start and end: stable while it does not change, and the same event on
two people's calendars comes out once.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from icalendar import Calendar, Event
from pydantic import BaseModel, Field

from homeframe.auth.tokens import hash_token, verify_token
from homeframe.core.calendar_filter import shown
from homeframe.core.calendar_read import get_events
from homeframe.core.logging import get_logger
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.mealie.client import MealieError
from homeframe.mealie.mealplan import entries_of
from homeframe.rules.looking import board_sources
from homeframe.storage.json_store import RecordNotFound

log = get_logger(__name__)

RECORD_ID = "calendar_feed"
#: 256 bits; the acceptance floor is 128.
TOKEN_BYTES = 32
PAST_DAYS = 7
AHEAD_DAYS = 83
#: A screen asks for a fortnight of meals at most (api/mealplan.py).
MEAL_DAYS = 14
#: A calendar app polls every few minutes to hours; one read serves them all.
CACHE_SECONDS = 300
HOUSE = "house"
PRODID = "-//Homeframe//Calendar feed//EN"

Fetch = Callable[[list[str], datetime, datetime], Awaitable[list[dict[str, Any]]]]


class FeedSettings(BaseModel):
    enabled: bool = False
    #: The household link's digest; None until one is made.
    house: str | None = None
    #: Each person's link's digest, by person id.
    people: dict[str, str] = Field(default_factory=dict)


class FeedStore:
    def __init__(self, ctx: Any) -> None:
        self._col = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)

    def get(self) -> FeedSettings:
        try:
            record = self._col.get(RECORD_ID)
        except RecordNotFound:
            return FeedSettings()
        record = {k: v for k, v in record.items() if k in FeedSettings.model_fields}
        try:
            return FeedSettings.model_validate(record)
        except ValueError:
            return FeedSettings()

    def save(self, settings: FeedSettings) -> FeedSettings:
        self._col.put(RECORD_ID, settings.model_dump())
        return settings


def house_calendars(ctx: Any) -> list[str]:
    """The calendars the household already sees: every published board's, and
    those of people who share their day on every screen."""
    wanted: list[str] = []
    for board in ctx.dashboards.list_published():
        wanted.extend(board_sources(ctx.dashboards, board.id)[0])
    for person in ctx.people.list():
        if person.brief.everywhere:
            wanted.extend(person.own_calendars)
    return list(dict.fromkeys(wanted))


def _when(value: Any) -> date | datetime | None:
    """A bare date for an all-day event, else the moment in UTC."""
    text = str(value or "")
    try:
        if len(text) == 10:
            return date.fromisoformat(text)
        return datetime.fromisoformat(text).astimezone(UTC)
    except ValueError:
        return None


def uid_of(summary: str, start: str, end: str) -> str:
    digest = hashlib.sha256("\x1f".join((summary, start, end)).encode()).hexdigest()
    return f"{digest[:32]}@homeframe"


def meal_events(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each day's dinner as an all-day event."""
    out = []
    for entry in entries:
        if entry.get("slot") != "dinner" or not entry.get("title"):
            continue
        try:
            day = date.fromisoformat(entry["date"])
        except ValueError:
            continue
        out.append({
            "summary": f"Dinner: {entry['title']}",
            "start": day.isoformat(),
            "end": (day + timedelta(days=1)).isoformat(),
            "description": entry.get("note") or "",
        })
    return out


def build(name: str, events: list[dict[str, Any]], *, now: datetime) -> bytes:
    """The events (as `calendar.get_events` gives them) as one iCalendar file."""
    calendar = Calendar()
    calendar.add("prodid", PRODID)
    calendar.add("version", "2.0")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("method", "PUBLISH")
    calendar.add("x-wr-calname", name)
    stamp = now.astimezone(UTC).replace(microsecond=0)
    seen: set[str] = set()
    for raw in sorted(events, key=lambda e: (str(e.get("start", "")), str(e.get("summary", "")))):
        summary = str(raw.get("summary") or "").strip()
        start = _when(raw.get("start"))
        if start is None:
            continue
        end = _when(raw.get("end"))
        all_day = not isinstance(start, datetime)
        if end is not None and isinstance(end, datetime) == all_day:
            end = None  # a date beside a time: keep the start, drop the end
        if all_day and (end is None or end <= start):
            end = start + timedelta(days=1)
        if not all_day and end is not None and end < start:
            end = None
        uid = uid_of(summary, str(raw.get("start", "")), str(raw.get("end", "")))
        if uid in seen:
            continue
        seen.add(uid)
        event = Event()
        event.add("uid", uid)
        event.add("dtstamp", stamp)
        event.add("dtstart", start)
        if end is not None:
            event.add("dtend", end)
        event.add("summary", summary)
        for field in ("description", "location"):
            text = str(raw.get(field) or "").strip()
            if text:
                event.add(field, text)
        calendar.add_component(event)
    return calendar.to_ical()


class CalendarFeed:
    def __init__(self, ctx: Any, *, fetch: Fetch | None = None) -> None:
        self._ctx = ctx
        self.store = FeedStore(ctx)
        self._fetch: Fetch = fetch or self._ha_events
        self._now: Callable[[], datetime] = lambda: datetime.now().astimezone()
        self._calendars: Callable[[], list[str]] = lambda: house_calendars(ctx)
        self._cache: dict[str, tuple[float, bytes]] = {}

    # --- the links ----------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """What the admin sees: on or off, and who has a link. Never a link."""
        settings = self.store.get()
        known = {person.id for person in self._ctx.people.list()}
        return {
            "enabled": settings.enabled,
            "house": settings.house is not None,
            "people": sorted(pid for pid in settings.people if pid in known),
        }

    def set_enabled(self, enabled: bool) -> None:
        settings = self.store.get()
        settings.enabled = enabled
        self.store.save(settings)
        self._cache.clear()

    def new_link(self, person_id: str | None) -> str:
        """Make (or reset) the household's link, or one person's. Returns the
        token: the only time it exists outside the admin's clipboard."""
        token = secrets.token_urlsafe(TOKEN_BYTES)
        settings = self.store.get()
        if person_id is None:
            settings.house = hash_token(token)
        else:
            settings.people[person_id] = hash_token(token)
        self.store.save(settings)
        self._cache.pop(person_id or HOUSE, None)
        return token

    def remove_link(self, person_id: str | None) -> None:
        settings = self.store.get()
        if person_id is None:
            settings.house = None
        else:
            settings.people.pop(person_id, None)
        self.store.save(settings)
        self._cache.pop(person_id or HOUSE, None)

    def whose(self, token: str) -> str | None:
        """`HOUSE`, a person's id, or None: no such link (or the feed is off).
        Every stored digest is compared, in constant time each."""
        settings = self.store.get()
        if not settings.enabled:
            return None
        found: str | None = None
        if settings.house and verify_token(settings.house, token):
            found = HOUSE
        for person_id, stored in settings.people.items():
            if verify_token(stored, token):
                found = person_id
        return found

    # --- the file -----------------------------------------------------------

    async def ics(self, token: str) -> bytes | None:
        """The feed a link opens, or None when there is no such link. Raises
        what the calendar read raises: a failed read must not look like an
        empty calendar, or a phone would drop every event."""
        key = self.whose(token)
        if key is None:
            return None
        name = "Homeframe"
        calendars = self._calendars()
        if key != HOUSE:
            person = self._ctx.people.get(key)
            if person is None:
                return None  # forgotten since the link was made
            name = person.display_name or name
            calendars = list(dict.fromkeys([*calendars, *person.own_calendars]))
        held = self._cache.get(key)
        if held is not None and held[0] > time.monotonic():
            return held[1]
        now = self._now()
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        events: list[dict[str, Any]] = []
        if calendars:
            events = await self._fetch(
                calendars, day - timedelta(days=PAST_DAYS), day + timedelta(days=AHEAD_DAYS)
            )
        hide = list(self._ctx.appearance.get().calendar_hide)
        events = [event for event in events if shown(event, hide)]
        events.extend(await self._meals(now.date()))
        body = build(name, events, now=now)
        self._cache[key] = (time.monotonic() + CACHE_SECONDS, body)
        log.debug("calendar_feed_built", feed=HOUSE if key == HOUSE else "person",
                  events=len(events))
        return body

    async def _meals(self, today: date) -> list[dict[str, Any]]:
        """The planned dinners; none when there is no meal plan or it will not answer."""
        if not self._ctx.mealie_config.is_configured:
            return []
        # From yesterday: the server's clock may be a day ahead of the house's.
        start = today - timedelta(days=1)
        end = start + timedelta(days=MEAL_DAYS)
        try:
            body = await self._ctx.mealie.mealplans(start.isoformat(), end.isoformat())
        except MealieError:
            return []
        return meal_events(entries_of(body))

    async def _ha_events(
        self, calendars: list[str], start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        return await get_events(self._ctx.ha, calendars, start, end)


def feed_of(ctx: Any) -> CalendarFeed:
    held = getattr(ctx, "_calendar_feed", None)
    if held is None:
        held = CalendarFeed(ctx)
        ctx._calendar_feed = held  # noqa: SLF001
    return held
