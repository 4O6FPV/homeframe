"""Trips from a travel calendar, and the countdown said about the next one. Pure.

A travel calendar fills up with whatever the booking emails put there: the trip
itself ("Vietnam", all day for a fortnight), or only its pieces ("Flight to Las
Vegas (AS 636)", "Stay at Conrad Las Vegas at Resorts World", "Flight to
Denver (AS 403)"). The screens want neither every flight nor every hotel, only
the trip as a whole: "Las Vegas in 5 months", "Vietnam · day 3 of 15".

- `events_of` reads Home Assistant's `calendar.get_events` rows into `Piece`s
  in local time: an all-day event runs from its first day's midnight to its end
  date's (Home Assistant's all-day end is exclusive), a timed one between its
  instants, whatever zone the airline wrote them in.
- `group` puts pieces that overlap, or sit within `GAP` of each other, into one
  `Trip`, from the earliest start to the latest end, and names it (`name_of`).
- `next_trip` is the trip under way, else the next one within the horizon.
- `countdown` says it, by local days.

Names come from general English booking phrasing — "Flight to", "Stay at",
"Hotel", "Reservation at" — never from anything about one household; a name
that still comes out wrong is renamed in the admin (`Appearance.trip_names`,
keyed by the trip's first day).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

#: Pieces this close (one's end to the next one's start) are the same trip.
GAP = timedelta(days=1)

# "Flight to Las Vegas", "Flight from Denver to Las Vegas", "Train to Paris",
# "Flying to Denver": the destination is what follows the last "to".
_TRAVEL = re.compile(
    r"^\s*(?:(?:return|connecting|outbound)\s+)?"
    r"(?:flight|flights|fly|flying|train|ferry|bus|coach|cruise|drive|driving)\b"
    r".*?\s(?:to|→|->)\s+(?P<dest>.+)$",
    re.IGNORECASE,
)
# "Stay at X", "Hotel stay at X", "Hotel: X", "Reservation at X", "Check-in at X", "Lodging at X".
_STAY = re.compile(
    r"^\s*(?:(?:hotel|airbnb|vrbo|rental|lodging|accommodation)\s+)?"
    r"(?:stay(?:ing)?\s+(?:at|in)|reservation\s+(?:at|for)|booking\s+(?:at|for)|"
    r"check[\s-]?in\s+(?:at|to)?|check[\s-]?out\s+(?:of|from)?|lodging\s+(?:at|in)|"
    r"(?:hotel|airbnb|vrbo|accommodation)\s*(?::|-|–|—)|(?:hotel|airbnb|vrbo|accommodation)\s+(?:at|in)\s)"
    r"\s*(?P<place>.+)$",
    re.IGNORECASE,
)
# Other things a booking email puts on a calendar that are never a trip's name.
_BOOKING = re.compile(
    r"\b(?:flight|flights|hotel|stay|reservation|booking|check[\s-]?in|check[\s-]?out|"
    r"car\s+rental|rental\s+car|pick[\s-]?up|drop[\s-]?off|boarding|layover|airbnb|vrbo|"
    r"confirmation|itinerary|ticket|tickets|train|ferry|shuttle|transfer)\b",
    re.IGNORECASE,
)
# A flight code the destination should not carry: "(AS 636)", "- AS636", "UA 1234".
_CODE_PAREN = re.compile(r"\s*[(\[][^)\]]*[)\]]\s*$")
_CODE_TAIL = re.compile(
    r"\s*(?:[-–—,·:]\s*)?\b(?:[A-Z]{2}|[A-Z]\d|\d[A-Z])\s?\d{1,4}[A-Z]?\s*$"
)
# Words that close a destination, not part of it: "Las Vegas on Thursday", "Paris, departs 9am".
_DEST_TAIL = re.compile(
    r"\s*(?:,|\s-\s|\s–\s|\s—\s|\bon\b|\bat\b|\bvia\b|\bdeparts?\b).*$", re.IGNORECASE
)


@dataclass(frozen=True)
class Piece:
    """One calendar event, in local time."""

    title: str
    start: datetime
    end: datetime
    all_day: bool

    @property
    def first_day(self) -> date:
        return self.start.date()

    @property
    def last_day(self) -> date:
        """The last local day it covers (an end at midnight belongs to the day before)."""
        return max(self.start, self.end - timedelta(microseconds=1)).date()


@dataclass(frozen=True)
class Trip:
    #: The name the screens say: `computed`, unless the household renamed it.
    name: str
    #: The name worked out from the pieces (`name_of`).
    computed: str
    start: datetime
    end: datetime
    pieces: tuple[Piece, ...] = field(default_factory=tuple)

    @property
    def first_day(self) -> date:
        return self.start.date()

    @property
    def last_day(self) -> date:
        return max(self.start, self.end - timedelta(microseconds=1)).date()

    @property
    def days(self) -> int:
        return (self.last_day - self.first_day).days + 1

    @property
    def key(self) -> str:
        """What a rename is kept under: the trip's first local day."""
        return self.first_day.isoformat()


# --- reading ---------------------------------------------------------------------


def _midnight(day: date, zone: tzinfo | None) -> datetime:
    """Local midnight starting `day`, with the offset it has then (daylight saving)."""
    if zone is None:
        return datetime(day.year, day.month, day.day).astimezone()
    return datetime(day.year, day.month, day.day, tzinfo=zone)


def _local(moment: datetime, zone: tzinfo | None) -> datetime:
    if moment.tzinfo is None:
        # A naive time from Home Assistant is already local.
        return moment.replace(tzinfo=zone) if zone is not None else moment.astimezone()
    return moment.astimezone(zone) if zone is not None else moment.astimezone()


def _when(value: Any) -> date | datetime | None:
    if isinstance(value, Mapping):
        value = value.get("dateTime") or value.get("date")
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def piece_of(event: Mapping[str, Any], zone: tzinfo | None = None) -> Piece | None:
    """One `calendar.get_events` row as a `Piece`, or None when it cannot be read."""
    title = str(event.get("summary") or "").strip()
    start, end = _when(event.get("start")), _when(event.get("end"))
    if not title or start is None:
        return None
    if isinstance(start, date) and not isinstance(start, datetime):
        last = end if isinstance(end, date) and not isinstance(end, datetime) else None
        # Exclusive end; a missing or backwards one is the one day.
        if last is None or last <= start:
            last = start + timedelta(days=1)
        return Piece(title, _midnight(start, zone), _midnight(last, zone), True)
    begin = _local(start, zone)  # type: ignore[arg-type]
    finish = _local(end, zone) if isinstance(end, datetime) else begin
    return Piece(title, begin, max(begin, finish), False)


def events_of(events: Iterable[Mapping[str, Any]], zone: tzinfo | None = None) -> list[Piece]:
    return [p for p in (piece_of(e, zone) for e in events if isinstance(e, Mapping)) if p]


# --- naming ----------------------------------------------------------------------


def _clean(text: str) -> str:
    text = _CODE_PAREN.sub("", text.strip())
    text = _CODE_TAIL.sub("", text)
    return text.strip(" \t-–—,·:")


def destination(title: str) -> str | None:
    """"Las Vegas" from "Flight to Las Vegas (AS 636)"; None for anything not a journey."""
    match = _TRAVEL.match(title)
    if not match:
        return None
    dest = _DEST_TAIL.sub("", _clean(match.group("dest")))
    dest = _clean(dest)
    return dest or None


def stay_place(title: str) -> str | None:
    """"Conrad Las Vegas at Resorts World" from "Stay at Conrad Las Vegas at Resorts World"."""
    match = _STAY.match(title)
    if not match:
        return None
    place = _clean(match.group("place"))
    return place or None


def is_booking(title: str) -> bool:
    """A flight, a stay or another booking's line, rather than a name for a trip."""
    return bool(_TRAVEL.match(title) or _STAY.match(title) or _BOOKING.search(title))


def name_of(pieces: Iterable[Piece], home: Iterable[str] = ()) -> str:
    """A trip's name from its pieces, in this order:

    1. a plain all-day event over several days that is not a booking ("Vietnam"),
       the longest if there are several;
    2. else where the first journey goes ("Flight to Las Vegas (AS 636)" → "Las
       Vegas"), passing over one that goes `home` — so a trip whose outbound
       flight is not on the calendar is not named after the flight back;
    3. else the place of a stay ("Stay at Hotel X" → "Hotel X");
    4. else the first piece's title.
    """
    ordered = sorted(pieces, key=lambda p: (p.start, p.title))
    if not ordered:
        return ""
    plain = [
        p for p in ordered
        if p.all_day and p.last_day > p.first_day and not is_booking(p.title)
    ]
    if plain:
        return max(plain, key=lambda p: (p.end - p.start, -p.start.timestamp())).title
    going_home = {h.casefold() for h in home}
    for piece in ordered:
        dest = destination(piece.title)
        if dest and dest.casefold() not in going_home:
            return dest
    for piece in ordered:
        place = stay_place(piece.title)
        if place:
            return place
    return ordered[0].title


# --- grouping --------------------------------------------------------------------


def _clusters(pieces: Iterable[Piece], gap: timedelta) -> list[list[Piece]]:
    out: list[list[Piece]] = []
    reach: datetime | None = None
    for piece in sorted(pieces, key=lambda p: (p.start, p.end)):
        if out and reach is not None and piece.start - reach <= gap:
            out[-1].append(piece)
            reach = max(reach, piece.end)
        else:
            out.append([piece])
            reach = piece.end
    return out


def home_of(clusters: Iterable[list[Piece]]) -> set[str]:
    """Where the household's journeys end: the last journey's destination of
    every trip that has more than one. "Denver", for a calendar of trips that
    each end on a "Flight to Denver"."""
    home: set[str] = set()
    for pieces in clusters:
        ordered = sorted(pieces, key=lambda p: p.start)
        dests = [d for d in (destination(p.title) for p in ordered) if d]
        if len(dests) > 1:
            home.add(dests[-1].casefold())
    return home


def group(
    pieces: Iterable[Piece],
    *,
    names: Mapping[str, str] | None = None,
    gap: timedelta = GAP,
) -> list[Trip]:
    """Pieces into trips, soonest first, each named (`names`: renames by `Trip.key`)."""
    clusters = _clusters(pieces, gap)
    home = home_of(clusters)
    trips = []
    for cluster in clusters:
        computed = name_of(cluster, home)
        trip = Trip(
            name=computed,
            computed=computed,
            start=min(p.start for p in cluster),
            end=max(p.end for p in cluster),
            pieces=tuple(sorted(cluster, key=lambda p: (p.start, p.title))),
        )
        rename = ((names or {}).get(trip.key) or "").strip()
        trips.append(replace(trip, name=rename) if rename else trip)
    return trips


def upcoming(trips: Iterable[Trip], today: date, horizon_days: int) -> list[Trip]:
    """The trips not over by `today` that start within the horizon, soonest first."""
    until = today + timedelta(days=horizon_days)
    return sorted(
        (t for t in trips if t.last_day >= today and t.first_day <= until),
        key=lambda t: t.start,
    )


def next_trip(trips: Iterable[Trip], today: date, horizon_days: int) -> Trip | None:
    """The trip under way, else the next one within the horizon; None when there is none."""
    ahead = upcoming(trips, today, horizon_days)
    return ahead[0] if ahead else None


# --- wording ---------------------------------------------------------------------


def countdown(trip: Trip, today: date) -> str | None:
    """The trip in a line, by local days; None once it is over.

    Before: "Vietnam in 4 days", "Vietnam tomorrow", "Vietnam today".
    During: "Vietnam · day 3 of 15", and "Vietnam · last day" on its last.
    """
    if today > trip.last_day:
        return None
    if today <= trip.first_day:
        days = (trip.first_day - today).days
        if days == 0:
            return f"{trip.name} today"
        if days == 1:
            return f"{trip.name} tomorrow"
        return f"{trip.name} in {days} days"
    if today == trip.last_day:
        return f"{trip.name} · last day"
    return f"{trip.name} · day {(today - trip.first_day).days + 1} of {trip.days}"


def summary(trip: Trip, today: date) -> dict[str, Any] | None:
    """What a screen is sent: the line and the facts behind it; None once it is over."""
    text = countdown(trip, today)
    if text is None:
        return None
    return {
        "text": text,
        "name": trip.name,
        "key": trip.key,
        "first_day": trip.first_day.isoformat(),
        "last_day": trip.last_day.isoformat(),
        "days": trip.days,
        # "before" until it starts, "during" from its first day on.
        "phase": "before" if today < trip.first_day else "during",
        "days_until": max(0, (trip.first_day - today).days),
    }
