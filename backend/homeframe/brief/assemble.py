"""A morning brief from what was read, and who may see it (pure).

A brief is a dict, the same one a wall, a phone and a TV are sent:

    {
      "person":   {"entity_id", "id", "name"} | None,   # None: the house's
      "date":     "2026-11-01",
      "weather":  {"condition", "temperature", "high", "low", "rain_chance"},
      "events":   [{"title", "start", "start_ms", "all_day", "location", "calendar", "uid"}],
      "leave_by": [{"at", "at_ms", "event", "minutes", "name"}],
      "sleep":    {"minutes"},
      "notes":    ["Call the plumber"],
    }

A screen in a room with several people (the bedroom, both of them in bed) is
sent their briefs together (`room_brief`): `person` is None, as in the
house's, and `people` lists each one's (`person`, `events`, `leave_by`,
`sleep`, `notes`). The weather and the house's events (the screen's calendars,
and an event that is on two of their calendars) are said once at the top, with
everyone's leave-by, named, beside them for a client that reads no `people`.

Every piece is optional and simply absent when its source is not set, not
there or not readable: a brief with only the weather is a brief, never an
error. Inside `weather` and the items, a value that is unknown is left out
too.

**Who sees whose.** A person's brief shows only on a screen in the room they
are in (where is everyone, which puts someone asleep or in bed in their
bedroom), on a screen that recognised them (the tablet's viewer), or on their
own phone; on every screen only if they allow it
(`Person.brief.everywhere`). A screen with nobody it may show is given the
house's brief: the weather, the screen's own (house) calendars, and the
events and leave-by of the people who allow theirs everywhere.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any

from homeframe.core.calendar_filter import shown

# How many of the day's events a brief carries.
MAX_EVENTS = 6
# A leave-by stays this long after its time (a late start), then goes.
LEAVE_GRACE = timedelta(minutes=15)
_GONE = {"", "unknown", "unavailable", "none"}
# The brief's weather keys and the daily forecast's.
_FORECAST_KEYS = (
    ("high", "temperature"), ("low", "templow"), ("rain_chance", "precipitation_probability"),
)
_HOURS = ("h", "hr", "hrs", "hour", "hours")
_SECONDS = ("s", "sec", "secs", "second", "seconds")


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN is not a number here


def _unit(state: Mapping[str, Any]) -> str:
    return str((state.get("attributes") or {}).get("unit_of_measurement") or "").strip().lower()


def _live(state: Mapping[str, Any] | None) -> bool:
    return bool(state) and str(state.get("state") or "").strip().lower() not in _GONE


# --- the pieces ------------------------------------------------------------------


def weather_of(
    state: Mapping[str, Any] | None,
    daily: Iterable[Mapping[str, Any]] = (),
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Now, today's high and low and the chance of rain, from a `weather.*`
    state and its daily forecast; None when neither says anything."""
    out: dict[str, Any] = {}
    if _live(state):
        out["condition"] = str(state["state"])
        temperature = _number((state.get("attributes") or {}).get("temperature"))
        if temperature is not None:
            out["temperature"] = round(temperature)
    days = [d for d in daily if isinstance(d, Mapping)]
    today = (now or datetime.now().astimezone()).date()
    pick = next((d for d in days if _day_of(d.get("datetime")) == today), days[0] if days else None)
    if pick is not None:
        for key, source in _FORECAST_KEYS:
            value = _number(pick.get(source))
            if value is not None:
                out[key] = round(value)
        if "condition" not in out and pick.get("condition"):
            out["condition"] = str(pick["condition"])
    return out or None


def _day_of(value: Any) -> date | None:
    start, _ = event_start(value)
    if isinstance(start, datetime):
        return start.astimezone().date()
    return start


def event_start(value: Any) -> tuple[datetime | date | None, bool]:
    """(start, all day?) from a calendar event's `start` (a string or {dateTime | date})."""
    if isinstance(value, Mapping):
        value = value.get("dateTime") or value.get("date")
    if not isinstance(value, str) or not value:
        return None, False
    if len(value) == 10:
        try:
            return date.fromisoformat(value), True
        except ValueError:
            return None, False
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None, False
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment, False


def todays_events(
    events: Iterable[Mapping[str, Any]], now: datetime, hide: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """Today's events still to come or under way, all-day ones first, in order."""
    hide = list(hide)
    today = now.date()
    out: list[tuple[tuple[int, float], dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()
    for event in events:
        title = str(event.get("summary") or "").strip()
        if not title or not shown(dict(event), hide):
            continue
        start, all_day = event_start(event.get("start"))
        if start is None:
            continue
        end, _ = event_start(event.get("end"))
        if all_day:
            dated = isinstance(end, date) and not isinstance(end, datetime)
            last = end - timedelta(days=1) if dated else start
            if not (start <= today <= max(start, last)):
                continue
            begins = datetime.combine(today, datetime.min.time(), tzinfo=now.tzinfo)
            key = (0, begins.timestamp())
        else:
            local = start.astimezone(now.tzinfo) if now.tzinfo else start
            finish = end.astimezone(now.tzinfo) if isinstance(end, datetime) and now.tzinfo else end
            if local.date() != today or (isinstance(finish, datetime) and finish <= now) or (
                finish is None and local < now
            ):
                continue
            begins = local
            key = (1, local.timestamp())
        if (title, begins.isoformat()) in seen:
            continue  # the same event on two of their calendars
        seen.add((title, begins.isoformat()))
        item: dict[str, Any] = {
            "title": title[:120],
            "start": begins.isoformat(),
            "start_ms": int(begins.timestamp() * 1000),
            "all_day": all_day,
        }
        location = str(event.get("location") or "").strip()
        if location:
            item["location"] = location[:160]
        if event.get("calendar"):
            item["calendar"] = str(event["calendar"])
        if event.get("uid"):
            item["uid"] = str(event["uid"])
        out.append((key, item))
    out.sort(key=lambda pair: pair[0])
    return [item for _, item in out[:MAX_EVENTS]]


def travel_minutes(state: Mapping[str, Any] | None) -> float | None:
    """A travel-time sensor's minutes (its unit: min, h or s; minutes when unsaid)."""
    if not _live(state):
        return None
    value = _number(state.get("state"))
    if value is None or value <= 0:
        return None
    unit = _unit(state) or "min"
    if unit in _HOURS:
        value *= 60
    elif unit in _SECONDS:
        value /= 60
    return value if value < 24 * 60 else None


def leave_by(
    events: list[dict[str, Any]],
    travel: Mapping[str, Any] | None,
    now: datetime,
    name: str | None = None,
) -> dict[str, Any] | None:
    """When to leave for the first of today's timed events that has a place,
    from the travel-time sensor; None without one, or once it is past."""
    minutes = travel_minutes(travel)
    if minutes is None:
        return None
    for event in events:
        if event.get("all_day") or not event.get("location"):
            continue
        start = datetime.fromisoformat(event["start"])
        if start <= now:
            continue
        at = start - timedelta(minutes=round(minutes))
        if now - at > LEAVE_GRACE:
            return None
        out: dict[str, Any] = {
            "at": at.isoformat(),
            "at_ms": int(at.timestamp() * 1000),
            "event": event["title"],
            "minutes": round(minutes),
        }
        if name:
            out["name"] = name
        return out
    return None


def sleep_minutes(state: Mapping[str, Any] | None) -> int | None:
    """How long they slept, from a duration sensor: its unit (h, min, s), else
    hours up to 24 and minutes above; "7:20" reads as hours and minutes."""
    if not _live(state):
        return None
    raw = str(state.get("state")).strip()
    if ":" in raw:
        hours, _, minutes = raw.partition(":")
        h, m = _number(hours), _number(minutes[:2])
        value = h * 60 + m if h is not None and m is not None else None
    else:
        value = _number(raw)
        if value is not None:
            unit = _unit(state)
            if unit in _HOURS:
                value *= 60
            elif unit in _SECONDS:
                value /= 60
            elif unit not in ("min", "mins", "minute", "minutes") and value <= 24:
                value *= 60
    if value is None or value <= 0 or value > 24 * 60:
        return None
    return round(value)


def addressed_notes(notes: Iterable[Mapping[str, Any]], first: str) -> list[str]:
    """The notes addressed to `first` ("Alex: dentist at 4"), the name dropped."""
    from homeframe.rules.looking import addressed_to

    out: list[str] = []
    for note in notes:
        text = addressed_to(str(note.get("text") or ""), first)
        if text and text not in out:
            out.append(text)
    return out


def first_name(name: str, entity_id: str) -> str:
    first = (name.split() or [entity_id.split(".", 1)[-1]])[0]
    return first[:1].upper() + first[1:]


# --- the brief ---------------------------------------------------------------------


def person_brief(
    *,
    now: datetime,
    entity_id: str,
    person_id: str,
    name: str,
    weather: dict[str, Any] | None = None,
    events: Iterable[Mapping[str, Any]] = (),
    hide: Iterable[str] = (),
    travel: Mapping[str, Any] | None = None,
    sleep: Mapping[str, Any] | None = None,
    notes: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """One person's brief; every piece that has nothing to say is left out."""
    brief: dict[str, Any] = {
        "person": {"entity_id": entity_id, "id": person_id, "name": name},
        "date": now.date().isoformat(),
    }
    if weather:
        brief["weather"] = weather
    today = todays_events(events, now, hide)
    if today:
        brief["events"] = today
    leave = leave_by(today, travel, now)
    if leave:
        brief["leave_by"] = [leave]
    slept = sleep_minutes(sleep)
    if slept:
        brief["sleep"] = {"minutes": slept}
    mine = addressed_notes(notes, first_name(name, entity_id))
    if mine:
        brief["notes"] = mine
    return brief


def house_brief(
    *,
    now: datetime,
    weather: dict[str, Any] | None = None,
    events: Iterable[Mapping[str, Any]] = (),
    hide: Iterable[str] = (),
    leaves: Iterable[dict[str, Any] | None] = (),
) -> dict[str, Any]:
    """The house's brief: the weather, the day's events (the screen's calendars
    and those of people who share theirs everywhere) and their leave-by."""
    brief: dict[str, Any] = {"person": None, "date": now.date().isoformat()}
    if weather:
        brief["weather"] = weather
    today = todays_events(events, now, hide)
    if today:
        brief["events"] = today
    going = sorted((leave for leave in leaves if leave), key=lambda leave: leave["at_ms"])
    if going:
        brief["leave_by"] = going
    return brief


def _event_keys(event: Mapping[str, Any]) -> set[tuple[Any, ...]]:
    """What makes two copies of an event one: the same uid, or the same title at the same time."""
    keys: set[tuple[Any, ...]] = {
        ("at", str(event.get("title") or "").strip().casefold(), event.get("start_ms"))
    }
    if event.get("uid"):
        keys.add(("uid", event["uid"]))
    return keys


def room_brief(
    *,
    now: datetime,
    people: Iterable[Mapping[str, Any]],
    weather: dict[str, Any] | None = None,
    events: Iterable[Mapping[str, Any]] = (),
    hide: Iterable[str] = (),
) -> dict[str, Any]:
    """Several people's briefs, as one, for the screen in the room they are in.
    `people` are their own (`person_brief`, without the weather). The weather
    and the house's events (`events`: the screen's calendars) are said once; an
    event on two of their calendars moves up beside the house's, once."""
    people = [dict(person) for person in people]
    shared = todays_events(events, now, hide)
    said: set[tuple[Any, ...]] = set()
    for event in shared:
        said |= _event_keys(event)
    # Which events are on more than one person's calendars.
    owners: dict[tuple[Any, ...], set[int]] = {}
    for index, person in enumerate(people):
        for event in person.get("events") or []:
            for key in _event_keys(event):
                owners.setdefault(key, set()).add(index)
    twice = {key for key, who in owners.items() if len(who) > 1}
    leaves: list[dict[str, Any]] = []
    theirs: list[dict[str, Any]] = []
    for person in people:
        who = person.get("person") or {}
        name = first_name(str(who.get("name") or ""), str(who.get("entity_id") or ""))
        own: list[dict[str, Any]] = []
        for event in person.get("events") or []:
            keys = _event_keys(event)
            if keys & said:
                continue  # the house's already, or moved up from someone else's
            if keys & twice:
                shared.append(event)
                said |= keys
                continue
            own.append(event)
        entry: dict[str, Any] = {"person": person.get("person")}
        if own:
            entry["events"] = own
        named = [{**leave, "name": name} for leave in person.get("leave_by") or []]
        if named:
            entry["leave_by"] = named
            leaves.extend(named)
        for key in ("sleep", "notes"):
            if person.get(key):
                entry[key] = person[key]
        theirs.append(entry)
    brief: dict[str, Any] = {"person": None, "date": now.date().isoformat(), "people": theirs}
    if weather:
        brief["weather"] = weather
    shared.sort(key=lambda event: (not event.get("all_day"), event.get("start_ms") or 0))
    if shared:
        brief["events"] = shared[:MAX_EVENTS]
    if leaves:
        brief["leave_by"] = sorted(leaves, key=lambda leave: leave["at_ms"])
    return brief


# --- who sees whose ------------------------------------------------------------------


def subjects_for_screen(
    screen_room: str | None, *, viewer: str | None, rooms: Mapping[str, str | None]
) -> list[str]:
    """Whose briefs a screen shows: the person it recognised, else everyone
    where is everyone puts in its room (both of them, in bed in the bedroom);
    none (the house's) with nobody there."""
    if viewer:
        return [viewer]
    if not screen_room:
        return []
    return [entity for entity, room in rooms.items() if room and room == screen_room]


def may_show(
    entity_id: str,
    *,
    everywhere: bool,
    screen_room: str | None = None,
    person_room: str | None = None,
    viewer: str | None = None,
    own: bool = False,
) -> bool:
    """May this screen show `entity_id`'s brief? Their own phone, a screen that
    recognised them or one in their room, else only when they share it everywhere."""
    if own or everywhere:
        return True
    if viewer is not None and viewer == entity_id:
        return True
    return bool(screen_room) and person_room == screen_room
