"""The calendar feed (#146): the house's calendar, published back out by link.

A phone's calendar app subscribes to an address and reads it every so often.
This makes that address: iCalendar (RFC 5545) for the whole household, or for
one person, read-only, behind a secret link that can be reset. Off until an
admin turns it on.

**One switch.** The feed is a feature like any other (features/registry.yaml
`calendar_feed`, opt-in: never switched on by an upgrade), so its switch is
the feature's: People → Calendar links and Features → Calendar on your phone
are the same switch, and off at either stops every link.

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
an all-day event, as the family calendar shows it under each day.

**Shift rotations (#171)** are all-day events, one for each named step of the
pattern ("Nights", four days). The household's feed has the rotation of each
person whose own calendar is among the household's, which is when the family
calendar shows their band (frontend widgets/calendar-people.js); a person's
feed has those and their own.

**Chores (#171)** are all-day events on the day the schedule puts them
(chores/service.py `upcoming`), `CHORE_DAYS` ahead, while the Chores feature is
on. The household's feed has everyone's, as the chore chart does, each with
whose it is; a person's feed has only their own, and those that go round a
rotation they are in whose turn is not settled yet. A sensor's chore has no
day, so it is not here.

**Repeats come expanded.** Home Assistant answers `calendar.get_events` with
each occurrence in the window, never the rule, so the feed lists occurrences:
`PAST_DAYS` back and `AHEAD_DAYS` ahead (together the 90 days the calendar API
allows a read). Timed events are written in UTC, all-day events as dates. An
event has no id of its own in that answer, so its UID is a digest of its
title, start and end: stable while it does not change, and the same event on
two people's calendars comes out once. A chore's UID is a digest of its id and
day, a shift's of the person and the step's days: neither moves when it is
renamed, and neither says whose it is.

**The house's language (#173).** The words the feed writes itself ("Dinner:",
"Chore:", the household calendar's name) are said in the house's language
(core/locale.py `house_locale`) from the server's own word list
(eink/words.py), English where that list has no such language. A feed is kept
for `CACHE_SECONDS` under whose it is and that language, so a change of
language is on the next read.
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
from homeframe.chores.household import household
from homeframe.chores.service import chores_of
from homeframe.core.calendar_filter import shown
from homeframe.core.calendar_read import get_events
from homeframe.core.locale import house_locale
from homeframe.core.logging import get_logger
from homeframe.eink.words import phrase
from homeframe.features import registry
from homeframe.features.gates import FeatureGates
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.mealie.client import MealieError
from homeframe.mealie.mealplan import entries_of
from homeframe.rules.looking import board_sources
from homeframe.storage.json_store import RecordNotFound

log = get_logger(__name__)

RECORD_ID = "calendar_feed"
#: The feature whose switch this is (features/registry.yaml).
FEATURE = "calendar_feed"
#: 256 bits; the acceptance floor is 128.
TOKEN_BYTES = 32
PAST_DAYS = 7
AHEAD_DAYS = 83
#: A screen asks for a fortnight of meals at most (api/mealplan.py).
MEAL_DAYS = 14
#: A calendar app polls every few minutes to hours; one read serves them all.
CACHE_SECONDS = 300
#: Chores this far ahead: a daily chore for twelve weeks would bury the events.
CHORE_DAYS = 14
#: The feature chores are part of (features/registry.yaml).
CHORES_FEATURE = "chores"
HOUSE = "house"
PRODID = "-//Homeframe//Calendar feed//EN"

Fetch = Callable[[list[str], datetime, datetime], Awaitable[list[dict[str, Any]]]]


class FeedSettings(BaseModel):
    #: The switch as it was kept before the feed was a listed feature; read
    #: only until the feature's own switch has been set (`CalendarFeed.enabled`).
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


def meal_events(
    entries: list[dict[str, Any]], *, locale: str | None = None
) -> list[dict[str, Any]]:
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
            "summary": phrase(locale, "feed_dinner", title=entry["title"]),
            "start": day.isoformat(),
            "end": (day + timedelta(days=1)).isoformat(),
            "description": entry.get("note") or "",
        })
    return out


def shift_events(person_id: str, rotation: Any, first: date, last: date,
                 *, name: str | None = None, locale: str | None = None) -> list[dict[str, Any]]:
    """A rotation's named steps as all-day events; `name` is whose, where the
    feed is not their own."""
    out = []
    for start, after, label in rotation.spans(first, last):
        out.append({
            "uid": uid_of(f"shift:{person_id}", start.isoformat(), after.isoformat()),
            "summary": (
                phrase(locale, "feed_shift_for", person=name, label=label) if name else label
            ),
            "start": start.isoformat(),
            "end": after.isoformat(),
        })
    return out


def chore_events(rows: list[dict[str, Any]], names: dict[str, str],
                 *, only: str | None = None, locale: str | None = None) -> list[dict[str, Any]]:
    """Chores (chores/service.py `upcoming`) as all-day events. For the
    household each says whose it is; `only` keeps one person's, unnamed."""
    out = []
    for row in rows:
        person = row.get("person")
        if only is not None:
            mine = person == only or (person is None and only in row.get("people", []))
            if not mine:
                continue
        day = date.fromisoformat(row["day"])
        name = names.get(person) if only is None and person else None
        out.append({
            "uid": uid_of(f"chore:{row['id']}", row["day"], ""),
            "summary": (
                phrase(locale, "feed_chore_for", person=name, name=row["name"]) if name
                else phrase(locale, "feed_chore", name=row["name"])
            ),
            "start": day.isoformat(),
            "end": (day + timedelta(days=1)).isoformat(),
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
        uid = raw.get("uid") or uid_of(
            summary, str(raw.get("start", "")), str(raw.get("end", "")))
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
        self._gates = FeatureGates(
            ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        self._fetch: Fetch = fetch or self._ha_events
        self._now: Callable[[], datetime] = lambda: datetime.now().astimezone()
        self._calendars: Callable[[], list[str]] = lambda: house_calendars(ctx)
        #: By whose feed it is: when it lapses, the language it was said in, the file.
        self._cache: dict[str, tuple[float, str, bytes]] = {}

    # --- the links ----------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """What the admin sees: on or off, and who has a link. Never a link."""
        settings = self.store.get()
        known = {person.id for person in self._ctx.people.list()}
        return {
            "enabled": self.enabled(),
            "house": settings.house is not None,
            "people": sorted(pid for pid in settings.people if pid in known),
        }

    def enabled(self) -> bool:
        """Whether the links answer: the feature's switch. A house that turned
        the feed on before it was a listed feature has no such switch yet, and
        keeps what it chose."""
        switched = self._gates.switches().get(FEATURE)
        if switched is None:
            return self.store.get().enabled
        return bool(switched)

    def set_enabled(self, enabled: bool) -> None:
        settings = self.store.get()
        settings.enabled = enabled
        self.store.save(settings)
        feature = registry.load().features[FEATURE]
        # The switches' record has to exist before one of them is set.
        self._gates.migrate(self._ctx, registry.load())
        self._gates.set(feature, enabled)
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
        if not self.enabled():
            return None
        settings = self.store.get()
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
        locale = house_locale(self._ctx.appearance.get())
        name = phrase(locale, "feed_calendar")
        calendars = self._calendars()
        if key != HOUSE:
            person = self._ctx.people.get(key)
            if person is None:
                return None  # forgotten since the link was made
            name = person.display_name or name
            calendars = list(dict.fromkeys([*calendars, *person.own_calendars]))
        held = self._cache.get(key)
        if held is not None and held[0] > time.monotonic() and held[1] == locale:
            return held[2]
        now = self._now()
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        events: list[dict[str, Any]] = []
        if calendars:
            events = await self._fetch(
                calendars, day - timedelta(days=PAST_DAYS), day + timedelta(days=AHEAD_DAYS)
            )
        hide = list(self._ctx.appearance.get().calendar_hide)
        events = [event for event in events if shown(event, hide)]
        # The hidden words are for events: the family calendar shows a
        # rotation's band whatever it is called, and so does the feed.
        events.extend(self._shifts(key, now.date(), locale))
        events.extend(self._chores(key, locale))
        events.extend(await self._meals(now.date(), locale))
        body = build(name, events, now=now)
        self._cache[key] = (time.monotonic() + CACHE_SECONDS, locale, body)
        log.debug("calendar_feed_built", feed=HOUSE if key == HOUSE else "person",
                  events=len(events))
        return body

    def _shifts(self, key: str, today: date, locale: str) -> list[dict[str, Any]]:
        """The shift rotations this feed's reader sees on the family calendar:
        their own, and anyone's whose own calendar is among the household's."""
        house = set(self._calendars())
        first, last = today - timedelta(days=PAST_DAYS), today + timedelta(days=AHEAD_DAYS)
        out: list[dict[str, Any]] = []
        for person in self._ctx.people.list():
            if person.rotation is None:
                continue
            own = person.id == key
            if not own and not house.intersection(person.own_calendars):
                continue
            name = None if own else (person.display_name or None)
            if not own and name is None:
                continue  # nobody to say it is
            out.extend(shift_events(
                person.id, person.rotation, first, last, name=name, locale=locale))
        return out

    def _chores(self, key: str, locale: str) -> list[dict[str, Any]]:
        """The scheduled chores, while the Chores feature is on."""
        feature = registry.load().feature(CHORES_FEATURE)
        if feature is None or not self._gates.enabled(feature):
            return []
        rows = chores_of(self._ctx).upcoming(CHORE_DAYS)
        if not rows:
            return []
        if key != HOUSE:
            return chore_events(rows, {}, only=key, locale=locale)
        names = {p.id: p.display_name for p in self._ctx.people.list() if p.display_name}
        names.update({member.id: member.name for member in household(self._ctx)})
        return chore_events(rows, names, locale=locale)

    async def _meals(self, today: date, locale: str) -> list[dict[str, Any]]:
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
        return meal_events(entries_of(body), locale=locale)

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
