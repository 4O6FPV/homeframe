"""Photo rules: which of a collection's photos a screen shows, and which first (#122).

A Frame, a screensaver and a room each carry a `PhotoRules` beside their
albums (models/frame.py, models/screensaver.py, `RoomPhotos` here), and
core/frames.py `photo_plan` decides whose a screen follows. Everything here
is worked out from what Immich already said with each photo (its shape record,
pictures/shape.py): no extra call per photo, and nothing is ever written to
Immich.

- **Filters.** Favorites only, a minimum star rating, and archived photos
  left out. They judge Immich's photos and clips; an upload, a bundled scene
  or a picture from a link has no favorite mark or rating to judge and stays
  (the household put it in that album by hand). An Immich photo nothing is
  known about does not pass "favorites only" or a rating: unknown is not a
  favorite.
- **No repeats.** The screen says what it showed (pictures/shown.py); the
  photos it has not shown this round come first, the rest after them, oldest
  shown first. When none is left unshown the round is over and a new one
  starts in a new order.
- **Favor recent.** A shuffle weighted by age: a photo from the last month
  tends to come several times sooner than one from years ago, and nothing is
  ever left out.
- **Memories.** Photos from the screen's own collection taken on this day
  (or within a few days of it) in an earlier year come first, each saying so;
  with birthdays, so do the photos of anybody whose birthday in Immich is
  today. Only from the collection the screen already shows: a room's rules
  choose from the room's photos, never from the whole library.
"""

from __future__ import annotations

import datetime
import hashlib
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

from homeframe.pictures.rotation import ScreensaverOrder, person_ids

#: The most photos a day's memories put at the front: enough to notice, not
#: an hour of them on a slow Frame.
LEAD_MOST = 24
#: How far either side of today a past year's photo still counts as "this week".
NEAR_DAYS = 3
#: Favor recent: how much sooner a photo this new tends to come (days, weight).
RECENT_WEIGHTS = ((30, 6.0), (180, 3.0), (365, 2.0))

ALBUM_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
ROOM_ID = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"


class PhotoRules(BaseModel):
    # Only the photos marked as favorites in Immich.
    favorites_only: bool = False
    # Only photos with at least this many stars in Immich (0: any).
    min_rating: int = Field(default=0, ge=0, le=5)
    # Photos archived in Immich are left out.
    skip_archived: bool = True
    # Remember what this screen showed and do not show it again until every
    # photo has had its turn.
    no_repeats: bool = False
    # Newer photos come up sooner and more often first.
    favor_recent: bool = False
    # Photos taken on this day in earlier years come first, saying so.
    memories: bool = False
    # On somebody's birthday (as Immich has it), their photos come first.
    birthdays: bool = False

    @property
    def filters(self) -> bool:
        return self.favorites_only or self.min_rating > 0 or self.skip_archived

    @property
    def leads(self) -> bool:
        return self.memories or self.birthdays


class RoomPhotos(BaseModel):
    """A room's photos: what every screen in it shows unless the screen has
    its own (core/frames.py `photo_plan`)."""

    # "Same as" another room: that room's photos and rules, whatever they
    # become. The rest of this record is then not read.
    same_as: str | None = Field(default=None, pattern=ROOM_ID)
    albums: list[str] = Field(default_factory=list, max_length=32)
    order: ScreensaverOrder = "shuffle"
    videos: bool = False
    leave_out: list[str] = Field(default_factory=list, max_length=32)
    rules: PhotoRules = Field(default_factory=PhotoRules)

    @field_validator("albums")
    @classmethod
    def _album_ids(cls, albums: list[str]) -> list[str]:
        for album in albums:
            if not ALBUM_ID.fullmatch(album):
                raise ValueError(f"{album!r} is not an album id")
        return list(dict.fromkeys(albums))

    @field_validator("leave_out")
    @classmethod
    def _people(cls, ids: list[str]) -> list[str]:
        return person_ids(ids)

    @property
    def set(self) -> bool:
        return bool(self.same_as or self.albums)


# --- filters -----------------------------------------------------------------------


def _immich(ref: str) -> bool:
    return ref[:2] in ("i/", "v/")


def passes(shape: dict[str, Any] | None, rules: PhotoRules) -> bool:
    """Whether an Immich photo with this shape record is shown under `rules`."""
    if shape is None:
        return not (rules.favorites_only or rules.min_rating)
    if rules.skip_archived and shape.get("arch"):
        return False
    if rules.favorites_only and not shape.get("fav"):
        return False
    return not (rules.min_rating and int(shape.get("rating") or 0) < rules.min_rating)


def keep(refs: list[str], shapes: dict[str, dict[str, Any] | None], rules: PhotoRules
         ) -> list[str]:
    """`refs` without the Immich photos and clips the filters leave out."""
    if not rules.filters:
        return list(refs)
    return [ref for ref in refs if not _immich(ref) or passes(shapes.get(ref), rules)]


# --- order -------------------------------------------------------------------------


def ref_of(entry: dict[str, Any]) -> str:
    """A manifest entry's picture ref ("i_abc" is "i/abc")."""
    return str(entry["id"]).replace("_", "/", 1)


def _fraction(salt: str, key: str) -> float:
    """A number in (0, 1) that is the same for the same salt and key."""
    digest = hashlib.sha256(f"{salt}|{key}".encode()).digest()
    return (int.from_bytes(digest[:8], "big") + 1) / (2**64 + 2)


def _taken(shape: dict[str, Any] | None) -> datetime.datetime | None:
    try:
        return datetime.datetime.fromisoformat(str((shape or {}).get("taken")))
    except (TypeError, ValueError):
        return None


def shuffled(entries: list[dict[str, Any]], salt: str) -> list[dict[str, Any]]:
    """A shuffle that is the same every time for the same salt."""
    return sorted(entries, key=lambda e: _fraction(salt, e["id"]))


def recent_weight(shape: dict[str, Any] | None, today: datetime.date) -> float:
    taken = _taken(shape)
    if taken is None:
        return 1.0
    age = (today - taken.date()).days
    for days, weight in RECENT_WEIGHTS:
        if age <= days:
            return weight
    return 1.0


def favoring_recent(entries: list[dict[str, Any]], shapes: dict[str, Any],
                    today: datetime.date, salt: str) -> list[dict[str, Any]]:
    """A weighted shuffle (each photo's draw raised to 1 / weight, largest
    first): a heavier photo tends to come sooner, none is left out, and the
    order is the same for the same salt."""
    def key(entry: dict[str, Any]) -> float:
        weight = recent_weight(shapes.get(ref_of(entry)), today)
        return -(_fraction(salt, entry["id"]) ** (1.0 / weight))

    return sorted(entries, key=key)


def this_day(shape: dict[str, Any] | None, today: datetime.date) -> dict[str, Any] | None:
    """`{"kind": "this_day" | "this_week", "year": 2021, "years": 3}` for a
    photo taken on (or within `NEAR_DAYS` of) today's date in an earlier year."""
    taken = _taken(shape)
    if taken is None or taken.year >= today.year:
        return None
    try:
        anniversary = taken.date().replace(year=today.year)
    except ValueError:  # 29 February in a year without one
        anniversary = datetime.date(today.year, 2, 28)
    apart = abs((anniversary - today).days)
    # Either side of the new year: 30 December is three days from 2 January.
    apart = min(apart, 365 - apart) if apart > 180 else apart
    if apart > NEAR_DAYS:
        return None
    return {"kind": "this_day" if apart == 0 else "this_week", "year": taken.year,
            "years": today.year - taken.year, "_apart": apart}


def birthday_today(born: Any, today: datetime.date) -> bool:
    """Whether a birth date as Immich writes it ("2019-03-08") falls today
    (29 February on the 28th in a year without one)."""
    try:
        date = datetime.date.fromisoformat(str(born)[:10])
    except ValueError:
        return False
    if (date.month, date.day) == (today.month, today.day):
        return True
    leap = today.year % 4 == 0 and (today.year % 100 != 0 or today.year % 400 == 0)
    return (date.month, date.day) == (2, 29) and (today.month, today.day) == (2, 28) and not leap


def with_memories(entries: list[dict[str, Any]], shapes: dict[str, Any], rules: PhotoRules,
                  today: datetime.date, birthdays: dict[str, str] | None = None
                  ) -> list[dict[str, Any]]:
    """Today's memories marked (`memory` on the entry) and brought to the
    front: birthdays first, then this very day, then the days around it.
    `birthdays`: Immich asset id -> whose birthday it is today."""
    lead: list[tuple[tuple[int, int], dict[str, Any]]] = []
    rest: list[dict[str, Any]] = []
    for at, entry in enumerate(entries):
        ref = ref_of(entry)
        memory: dict[str, Any] | None = None
        rank = 9
        name = (birthdays or {}).get(ref[2:]) if rules.birthdays and _immich(ref) else None
        if name:
            memory, rank = {"kind": "birthday", "name": name}, 0
        elif rules.memories:
            memory = this_day(shapes.get(ref), today)
            if memory:
                rank = 1 + int(memory.pop("_apart"))
        if memory is None:
            rest.append(entry)
            continue
        entry["memory"] = memory
        lead.append(((rank, at), entry))
    lead.sort(key=lambda pair: pair[0])
    first = [entry for _, entry in lead[:LEAD_MOST]]
    # Past the most that lead, a memory keeps its place and still says so.
    late = {id(entry) for _, entry in lead[LEAD_MOST:]}
    if late:
        rest = [e for e in entries if id(e) in late or "memory" not in e]
    return first + rest


def unshown_first(entries: list[dict[str, Any]], seen: dict[str, float]
                  ) -> tuple[list[dict[str, Any]], int]:
    """The photos this screen has not shown this round, in their order, then
    the ones it has, the longest ago first; and how many are still unshown."""
    fresh = [e for e in entries if ref_of(e) not in seen]
    old = sorted((e for e in entries if ref_of(e) in seen), key=lambda e: seen[ref_of(e)])
    return fresh + old, len(fresh)
