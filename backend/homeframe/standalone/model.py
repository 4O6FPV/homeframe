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

from pydantic import BaseModel, Field, field_validator, model_validator

STANDALONE_RECORD_ID = "standalone"
STANDALONE_SCHEMA_VERSION = 1

Mode = Literal["unset", "standalone", "full"]
CalendarKind = Literal["ics", "caldav", "google", "microsoft"]
#: A calendar read through a signed-in account (standalone/accounts.py), not a link.
AccountProvider = Literal["google", "microsoft"]
ACCOUNT_KINDS: tuple[str, ...] = ("google", "microsoft")
#: A CalDAV account whose calendars and task lists are found for the household
#: (standalone/caldav.py), not pasted one address at a time.
DavProvider = Literal["icloud", "nextcloud", "caldav"]
#: Where a list's items also live (standalone/tasks.py); "" is Homeframe alone.
ListSource = Literal["", "todoist", "microsoft_todo", "caldav"]
Units = Literal["metric", "imperial"]
#: Where the forecast comes from (standalone/weather_providers.py).
WeatherProviderId = Literal["open_meteo", "nws", "met_norway", "bright_sky", "openweathermap"]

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


class QueuedEvent(BaseModel):
    """A change to a Google or Microsoft calendar that the service could not
    take when it was made (it was down, or asked Homeframe to slow down).
    The screens show it at once, marked waiting; it is sent when the service
    answers again, tried again with the lists' back-off (standalone/tasks.py).
    Kept with the calendar, so a restart does not lose it."""

    id: str
    op: Literal["create", "update", "delete"]
    #: The event as the calendar knows it (update, delete); a create's own key
    #: (the event's id at Google, Graph's transactionId), so a create tried
    #: again is never made twice.
    uid: str = Field(default="", max_length=1024)
    recurrence_id: str = Field(default="", max_length=1024)
    #: create, update: the event (calendar_edit's `event` fields).
    event: dict[str, str] = Field(default_factory=dict)
    queued_at: float = 0.0
    attempts: int = 0
    #: Not tried again before this (a Unix time): the back-off.
    next_at: float = 0.0
    error: str = Field(default="", max_length=300)


class CalendarSource(BaseModel):
    """One calendar: by link (an ICS feed, or CalDAV with an app password), or
    one calendar of a signed-in Google or Microsoft 365 account."""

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
    #: Nobody's, and not the household's either: a school's or a team's feed,
    #: shown in its own name and color in the screens' legend rather than
    #: under "Family" (#129). Only for a calendar with no person.
    own_lane: bool = False
    #: Google or Microsoft 365: the account (CalendarAccount.id) and the
    #: calendar's id in that account. CalDAV found through an account
    #: (DavAccount.id): the account whose user name and app password read it.
    account: str = Field(default="", max_length=40)
    remote_id: str = Field(default="", max_length=1024)
    #: Events may be added, changed and deleted from Homeframe: a CalDAV
    #: calendar, or one of a Google or Microsoft account signed in with
    #: changes allowed (CalendarAccount.writes).
    writable: bool = False
    #: Google or Microsoft: changes the service could not take when they were
    #: made, sent in order when it answers again (standalone/hub.py).
    queue: list[QueuedEvent] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError("id must be lower-case letters, digits and _")
        return value

    @property
    def by_account(self) -> bool:
        return self.kind in ACCOUNT_KINDS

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


class CalendarAccount(BaseModel):
    """A Google or Microsoft 365 account signed in for its calendars.

    The client id is the household's own (nothing is shared by the project);
    the refresh token and Google's client secret are secrets, in the store."""

    id: str
    provider: AccountProvider
    #: What the admin calls it: the account's main calendar name, usually its address.
    label: str = Field(default="", max_length=200)
    client_id: str = Field(max_length=300)
    #: Microsoft only: "common", "organizations", "consumers" or a tenant id or domain.
    tenant: str = Field(default="common", max_length=100)
    connected_at: float = 0.0
    #: Microsoft only: signed in for Microsoft To Do as well (its lists can be
    #: read and changed); an account from before this signs in again for it.
    tasks: bool = False
    #: Signed in with changes allowed (the wider permission, #239): its
    #: calendars can then be made writable one by one. Off: read-only.
    writes: bool = False

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError("id must be lower-case letters, digits and _")
        return value


class DavAccount(BaseModel):
    """An Apple iCloud, Nextcloud or other CalDAV account: its calendars and
    task lists are found from the server. The app password is a secret, in the
    store."""

    id: str
    provider: DavProvider = "caldav"
    label: str = Field(default="", max_length=200)
    #: Where discovery starts (iCloud's own address, a Nextcloud's DAV path).
    server: str = Field(max_length=2048)
    username: str = Field(max_length=200)
    connected_at: float = 0.0
    #: Nextcloud only: the folder (in the user's files) that documents from the
    #: household inbox are stored in; "" until the household names one.
    folder: str = Field(default="", max_length=300)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError("id must be lower-case letters, digits and _")
        return value


class TodoistLink(BaseModel):
    """Todoist is connected (its API token is a secret, in the store)."""

    label: str = Field(default="", max_length=200)
    connected_at: float = 0.0


class PaperlessLink(BaseModel):
    """A Paperless-ngx server the household inbox can file documents in and
    read new documents from (its API token is a secret, in the store)."""

    url: str = Field(max_length=2048)
    #: Tags every document filed from Homeframe gets (names, made when missing).
    tags: list[str] = Field(default_factory=list, max_length=10)
    #: Documents with this tag are shown in the household inbox ("" for none).
    inbox_tag: str = Field(default="", max_length=60)
    connected_at: float = 0.0
    #: The Paperless documents already copied into the inbox (their ids).
    seen: list[int] = Field(default_factory=list)

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for tag in value:
            text = str(tag).strip()[:60]
            if text and text.lower() not in {t.lower() for t in out}:
                out.append(text)
        return out


class WeatherSource(BaseModel):
    """The one place the weather is for, and which service forecasts it."""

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
    #: Open-Meteo unless the household chose another (its key, if it needs
    #: one, is a secret in the store).
    provider: WeatherProviderId = "open_meteo"
    #: Official alerts for the place (standalone/weather_alerts.py): read and
    #: shown only with the National Weather Service chosen.
    alerts: bool = True
    #: Severe and Extreme alerts are also raised on the attention card (from
    #: every source read directly: NWS, DWD and MeteoAlarm).
    alerts_announce: bool = False
    #: Warnings read directly in Europe (standalone/eu_alerts.py), off unless
    #: the household turns them on: Deutscher Wetterdienst for a place in
    #: Germany (with its UV and heat levels), MeteoAlarm in its member countries.
    alerts_dwd: bool = False
    alerts_meteoalarm: bool = False
    #: The MeteoAlarm region (its EMMA_ID code) an admin picked for the place,
    #: when the one found from the bundled map is wrong or none was found;
    #: "" works it out from the coordinates (standalone/eu_alerts.py).
    meteoalarm_region: str = Field(default="", max_length=12)

    @field_validator("meteoalarm_region")
    @classmethod
    def _emma_id(cls, value: str) -> str:
        value = (value or "").strip().upper()
        if value and not re.fullmatch(r"[A-Z]{2}\d{3,6}", value):
            raise ValueError("Not a MeteoAlarm region")
        return value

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
    #: The item's id in the service the list is kept with ("" until it is there).
    remote_id: str = Field(default="", max_length=512)
    #: A task's details (#239): the due date ("YYYY-MM-DD" or an ISO date and
    #: time), the priority, and the task this one is a sub-task of. On a
    #: linked list they come from the task manager (standalone/tasks.py) and
    #: `parent` is the service's id of the parent (or, until the parent is
    #: there too, its uid here); on a list of Homeframe's own, the uid. Empty
    #: when there is none.
    due: str = Field(default="", max_length=40)
    priority: Literal["", "high", "medium", "low"] = ""
    parent: str = Field(default="", max_length=512)

    def extras(self) -> dict[str, str]:
        """The due date and priority as `todo.get_items` answers them, only
        when set (Home Assistant's own items carry `due` the same way)."""
        return {k: v for k, v in (("due", self.due), ("priority", self.priority)) if v}


class QueuedChange(BaseModel):
    """A change to a linked list that its task manager could not take when it
    was made (the service was down): Homeframe's copy already shows it, and it
    is sent, in order, when the service answers again (standalone/tasks.py).
    Kept with the list, so a restart does not lose it."""

    id: str
    op: Literal["add", "update", "delete"]
    #: The item on this list.
    uid: str = Field(default="", max_length=40)
    #: delete: the task's id in the service (the item is gone here already).
    remote_id: str = Field(default="", max_length=512)
    #: update: what changed; None is "left as it was", "" a detail cleared.
    summary: str | None = Field(default=None, max_length=255)
    done: bool | None = None
    due: str | None = Field(default=None, max_length=40)
    priority: Literal["", "high", "medium", "low"] | None = None
    parent: str | None = Field(default=None, max_length=512)
    queued_at: float = 0.0
    attempts: int = 0
    #: Not tried again before this (a Unix time): the back-off.
    next_at: float = 0.0
    error: str = Field(default="", max_length=300)


class LocalList(BaseModel):
    """A shopping or to-do list kept by Homeframe itself, or one that is also
    kept in a task manager (`source`): Homeframe then holds a copy of its items
    and every change goes there first (standalone/tasks.py)."""

    id: str
    name: str = Field(default="List", max_length=60)
    kind: Literal["shopping", "todo"] = "todo"
    items: list[ListItem] = Field(default_factory=list)
    source: ListSource = ""
    #: microsoft_todo: the CalendarAccount; caldav: the DavAccount.
    account: str = Field(default="", max_length=40)
    #: The project (Todoist), list (Microsoft To Do) or collection address (CalDAV).
    remote_id: str = Field(default="", max_length=2048)
    synced_at: float = 0.0
    #: Changes waiting for the service to answer again, oldest first.
    queue: list[QueuedChange] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError("id must be lower-case letters, digits and _")
        return value

    @property
    def entity_id(self) -> str:
        return f"todo.{PREFIX}{self.id}"

    def unlink(self) -> None:
        """Homeframe's alone from now on, with its items: a sub-task keeps its
        parent (by the uid here), and what waited for the service is let go
        (there is nothing left to send it to)."""
        uids = {i.uid for i in self.items}
        uid_of = {i.remote_id: i.uid for i in self.items if i.remote_id}
        for entry in self.items:
            entry.parent = uid_of.get(entry.parent, entry.parent if entry.parent in uids else "")
            entry.remote_id = ""
        self.source, self.account, self.remote_id, self.synced_at = "", "", "", 0.0
        self.queue = []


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


class TrashDay(BaseModel):
    """The weekday the bins go out (standalone/trash.py, #157). Off until a
    weekday is picked."""

    #: 0 Monday to 6 Sunday; None: no trash day, nothing is shown.
    weekday: int | None = Field(default=None, ge=0, le=6)
    #: Recycling goes out with it every week, never, or every other week.
    recycling: Literal["never", "every", "alternate"] = "never"
    #: ISO date (YYYY-MM-DD): any day in a week recycling does go out, for
    #: every other week. The weeks count from that week's Monday.
    recycling_starts: str | None = None
    #: The evening before, the screens say it from this time (HH:MM).
    evening_from: str = Field(default="17:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    #: Holidays with no pickup (ISO dates, #136): one on or before the pickup
    #: day in its week moves that week's pickup a day later. Empty: nothing moves.
    holidays: list[str] = Field(default_factory=list, max_length=60)
    #: Look the hauler's usual days off up for this country (standalone/
    #: holidays.py: "US", "CA", "GB"), counted with the typed-in ones. None:
    #: off, only typed-in days count (the default).
    holiday_country: Literal["US", "CA", "GB"] | None = None
    #: Looked-up days off the hauler works anyway, by key ("labor_day"): they
    #: move nothing. Typed-in days always count.
    skip_holidays: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("skip_holidays")
    @classmethod
    def _skips(cls, values: list[str]) -> list[str]:
        return sorted({str(v)[:40] for v in values if v})

    @field_validator("holidays")
    @classmethod
    def _holidays(cls, values: list[str]) -> list[str]:
        from datetime import date as _date

        for value in values:
            _date.fromisoformat(value)
        return sorted(set(values))

    @field_validator("recycling_starts")
    @classmethod
    def _starts(cls, value: str | None) -> str | None:
        from datetime import date as _date

        if not value:
            return None
        _date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def _complete(self) -> TrashDay:
        if self.recycling == "alternate" and not self.recycling_starts:
            raise ValueError("every other week needs a week recycling goes out")
        return self


class HaWeatherAlerts(BaseModel):
    """Official weather alerts read from Home Assistant entities
    (standalone/ha_alerts.py): none unless the household picked some."""

    entities: list[str] = Field(default_factory=list, max_length=6)
    #: Severe and Extreme alerts are also raised on the attention card.
    announce: bool = False

    @field_validator("entities")
    @classmethod
    def _entities(cls, value: list[str]) -> list[str]:
        from homeframe.ha.entity_ids import validate_entity_ids

        return list(dict.fromkeys(validate_entity_ids(value)))


class StandaloneConfig(BaseModel):
    id: str = STANDALONE_RECORD_ID
    schema_version: int = STANDALONE_SCHEMA_VERSION
    mode: Mode = "unset"
    calendars: list[CalendarSource] = Field(default_factory=list)
    weather: WeatherSource | None = None
    ha_alerts: HaWeatherAlerts = Field(default_factory=HaWeatherAlerts)
    lists: list[LocalList] = Field(default_factory=list)
    countdowns: list[Countdown] = Field(default_factory=list)
    trash: TrashDay = Field(default_factory=TrashDay)
    accounts: list[CalendarAccount] = Field(default_factory=list)
    dav_accounts: list[DavAccount] = Field(default_factory=list)
    todoist: TodoistLink | None = None
    paperless: PaperlessLink | None = None

    def dav_account(self, account_id: str) -> DavAccount | None:
        return next((a for a in self.dav_accounts if a.id == account_id), None)

    def account(self, account_id: str) -> CalendarAccount | None:
        return next((a for a in self.accounts if a.id == account_id), None)

    def calendar(self, calendar_id: str) -> CalendarSource | None:
        return next((c for c in self.calendars if c.id == calendar_id), None)

    def list_(self, list_id: str) -> LocalList | None:
        return next((item for item in self.lists if item.id == list_id), None)


def default_lists() -> list[LocalList]:
    return [
        LocalList(id="shopping", name="Shopping", kind="shopping"),
        LocalList(id="todo", name="To do", kind="todo"),
    ]
