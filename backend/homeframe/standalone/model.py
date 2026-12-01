"""What a household without Home Assistant sets up: the record and its parts.

One record, `standalone`, in the config collection. Feed links and CalDAV
passwords are secrets (Google calls its link a "secret address": anyone who has
it reads the calendar), so they live in the encrypted secret store and only
`has_link` crosses the API.

`mode` answers "Do you use Home Assistant?":
- "unset": nobody has answered (an install from before this existed reads as
  "full" when Home Assistant is set up, see `effective_mode`);
- "standalone": no Home Assistant; the admin hides what needs it;
- "full": Home Assistant is (or is about to be) connected.

Everything set up here keeps working after the household connects Home
Assistant: the local calendars, weather and lists sit beside Home Assistant's
own, under their own entity ids (`calendar.homeframe_*`, `weather.homeframe`,
`todo.homeframe_*`), so converting loses nothing.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

STANDALONE_RECORD_ID = "standalone"
STANDALONE_SCHEMA_VERSION = 1

Mode = Literal["unset", "standalone", "full"]
CalendarKind = Literal["ics", "caldav"]
Units = Literal["metric", "imperial"]

#: The entity-id namespace the local sources answer for. Home Assistant
#: object ids are [a-z0-9_]; the prefix keeps ours from colliding with a
#: household's own entities.
PREFIX = "homeframe_"
WEATHER_ENTITY = "weather.homeframe"

_SLUG_RE = re.compile(r"^[a-z0-9_]{1,40}$")
_COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

#: A calm palette for calendars and people, picked in turn so two calendars
#: added one after the other never get the same color.
PALETTE = (
    "#4f8ef7",
    "#e8796b",
    "#5bb98c",
    "#c58af0",
    "#f2b84b",
    "#4fc3d9",
    "#ef8fb8",
    "#9aa86b",
    "#8b9cf4",
    "#d9925b",
)

REFRESH_MINUTES = (5, 15, 30, 60, 180, 720)


def slug(text: str, taken: set[str] | None = None) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")[:30] or "calendar"
    taken = taken or set()
    candidate, n = base, 2
    while candidate in taken:
        candidate = f"{base}_{n}"[:40]
        n += 1
    return candidate


class CalendarSource(BaseModel):
    """One calendar by link: an ICS feed, or CalDAV with an app password."""

    id: str
    name: str = Field(default="Calendar", max_length=60)
    kind: CalendarKind = "ics"
    colour: str = "#4f8ef7"
    #: The household member it belongs to (people record id), or "" for everyone.
    person: str = Field(default="", max_length=64)
    refresh_minutes: int = 30
    #: CalDAV only: the user name (the password is a secret).
    username: str = Field(default="", max_length=200)
    #: Shown on screens? A calendar can be kept for the brief only.
    on_screens: bool = True
    #: Its events count for the trip countdown.
    countdown: bool = False

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError("id must be lower-case letters, digits and _")
        return value

    @field_validator("colour")
    @classmethod
    def _colour(cls, value: str) -> str:
        if not _COLOUR_RE.match(value or ""):
            raise ValueError("color must be #rrggbb")
        return value.lower()

    @field_validator("refresh_minutes")
    @classmethod
    def _refresh(cls, value: int) -> int:
        return min(REFRESH_MINUTES, key=lambda m: abs(m - int(value)))

    @property
    def entity_id(self) -> str:
        return f"calendar.{PREFIX}{self.id}"


class WeatherSource(BaseModel):
    """The one place the weather is for (Open-Meteo, no key)."""

    name: str = Field(default="", max_length=120)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    timezone: str = Field(default="", max_length=64)
    country_code: str = Field(default="", max_length=4)
    #: Chosen for this place; None follows the house's language and units
    #: (homeframe.core.locale.weather_units: imperial in US English and where the
    #: region is unknown, metric in British English).
    units: Units | None = None
    refresh_minutes: int = 30

    @field_validator("refresh_minutes")
    @classmethod
    def _refresh(cls, value: int) -> int:
        return max(15, min(180, int(value)))


class ListItem(BaseModel):
    uid: str
    summary: str = Field(max_length=255)
    status: Literal["needs_action", "completed"] = "needs_action"
    #: Who added it (a people id), or "".
    by: str = ""
    added: float = 0.0
    done_at: float = 0.0


class LocalList(BaseModel):
    """A shopping or to-do list kept by Homeframe itself."""

    id: str
    name: str = Field(default="List", max_length=60)
    kind: Literal["shopping", "todo"] = "todo"
    items: list[ListItem] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError("id must be lower-case letters, digits and _")
        return value

    @property
    def entity_id(self) -> str:
        return f"todo.{PREFIX}{self.id}"


class Countdown(BaseModel):
    """A date the household is counting down to: a birthday, a trip, an exam."""

    id: str
    title: str = Field(max_length=80)
    #: ISO date (YYYY-MM-DD).
    date: str
    #: Every year on that day (birthdays, anniversaries).
    yearly: bool = False
    #: How many days ahead it starts showing.
    show_days: int = Field(default=30, ge=1, le=366)
    emoji: str = Field(default="", max_length=8)
    person: str = Field(default="", max_length=64)

    @field_validator("date")
    @classmethod
    def _date(cls, value: str) -> str:
        from datetime import date as _date

        _date.fromisoformat(value)
        return value


class StandaloneConfig(BaseModel):
    id: str = STANDALONE_RECORD_ID
    schema_version: int = STANDALONE_SCHEMA_VERSION
    mode: Mode = "unset"
    calendars: list[CalendarSource] = Field(default_factory=list)
    weather: WeatherSource | None = None
    lists: list[LocalList] = Field(default_factory=list)
    countdowns: list[Countdown] = Field(default_factory=list)

    def calendar(self, calendar_id: str) -> CalendarSource | None:
        return next((c for c in self.calendars if c.id == calendar_id), None)

    def list_(self, list_id: str) -> LocalList | None:
        return next((item for item in self.lists if item.id == list_id), None)


def default_lists() -> list[LocalList]:
    return [
        LocalList(id="shopping", name="Shopping", kind="shopping"),
        LocalList(id="todo", name="To do", kind="todo"),
    ]
