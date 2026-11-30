"""A morning brief as a Homeframe object (ADMIN-UX-PLAN §16.1).

    Brief "Weekday mornings"
      for:     the people it is for (empty: whoever is up)
      says:    weather · first events · leave by · open doors · car · bins ·
               reminders · sleep (order, on/off each)
      speaks:  on | off, voice short (the assistant's 2–3 sentences) | full
      when:    a window, workdays or every day, once a day; starts on a
               trigger; never when away, on vacation, with guests, asleep
      where:   screens in their room (a TV turns on and stays), a speaker in
               their room else a default one, phones

One record per brief in its own collection (`briefs`). For now every brief
is in **shadow mode**: Homeframe decides and logs what it would have done
(brief/shadow.py) while Home Assistant keeps speaking. `live` is not a value
the model accepts; the API answers 409 to a request for it until a week of
shadow decisions has matched Home Assistant's own (§16.1 migration, step 3).
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from homeframe.ha.entity_ids import valid_entity_id
from homeframe.storage.json_store import Edit, JsonStore, RecordNotFound, StorageError

BRIEF_COLLECTION = "briefs"
BRIEF_SCHEMA_VERSION = 1
BRIEF_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"

SectionId = Literal["weather", "events", "leave_by", "doors", "car", "bins", "reminders", "sleep"]
SECTION_IDS: tuple[str, ...] = (
    "weather",
    "events",
    "leave_by",
    "doors",
    "car",
    "bins",
    "reminders",
    "sleep",
)
TriggerKind = Literal["left_bedroom", "off_charger", "awake", "first_motion", "time"]
GuardKind = Literal["away", "vacation", "guests", "asleep"]

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _entity(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    value = str(value).strip()
    if not valid_entity_id(value):
        raise ValueError(f"{value!r} is not a valid Home Assistant entity id")
    return value


def _hhmm(value: str | None) -> str | None:
    if value is None:
        return None
    if not _HHMM.match(value):
        raise ValueError(f"{value!r} is not a time like 06:30")
    return value


class Section(BaseModel):
    id: SectionId
    on: bool = True


class Trigger(BaseModel):
    """What starts it. A state change on `entity` (from one of `from_states`,
    to one of `to_states`, held `hold_s` seconds), or the clock at `at`.
    `person` is whose morning it starts; unset, everyone the brief is for."""

    kind: TriggerKind
    entity: str | None = None
    from_states: list[str] = Field(default_factory=list, max_length=8)
    to_states: list[str] = Field(default_factory=list, max_length=8)
    hold_s: int = Field(default=0, ge=0, le=3600)
    at: str | None = None
    person: str | None = None
    # Only on workdays, or only on days off (a TV at 06:00 on workdays, at the
    # first shower otherwise). The brief's own `days` still applies.
    on_days: Literal["any", "workdays", "days_off"] = "any"

    check_entities = field_validator("entity", "person")(_entity)
    check_times = field_validator("at")(_hhmm)

    @model_validator(mode="after")
    def _shape(self) -> Trigger:
        if self.kind == "time" and not self.at:
            raise ValueError("a time trigger needs a time")
        if self.kind != "time" and not self.entity:
            raise ValueError("this trigger needs the sensor it watches")
        return self


class Guard(BaseModel):
    """Never when: `entity` says so (on for vacation and guests; asleep or in
    bed for asleep). Away reads the person's own person entity."""

    kind: GuardKind
    entity: str | None = None

    check_entities = field_validator("entity")(_entity)


class When(BaseModel):
    start: str = "05:00"
    end: str = "11:00"
    days: Literal["workdays", "every_day"] = "workdays"
    # "Works today": on or true means a workday. Unset, Monday to Friday.
    workday_entity: str | None = None
    once_a_day: bool = True
    triggers: list[Trigger] = Field(default_factory=list, max_length=24)
    never_when: list[Guard] = Field(default_factory=list, max_length=8)
    # A switch in Home Assistant the brief also follows (the one it was
    # imported from): off, no brief.
    follow_entity: str | None = None

    check_times = field_validator("start", "end")(_hhmm)
    check_entities = field_validator("workday_entity", "follow_entity")(_entity)

    @model_validator(mode="after")
    def _window(self) -> When:
        if self.end <= self.start:
            raise ValueError("the window has to end after it starts")
        return self


class Speaks(BaseModel):
    on: bool = False
    voice: Literal["short", "full"] = "short"


_ROOM_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


class RoomSensor(BaseModel):
    """A sensor that says which room a person is in, read as a room's name or
    id. `unless`: skip it while this is on (a watch on its charger is not where
    anybody is)."""

    entity: str = Field(max_length=255)
    unless: str | None = Field(default=None, max_length=255)

    check_unless = field_validator("unless")(_entity)

    @field_validator("entity")
    @classmethod
    def _sensor(cls, value: str) -> str:
        if _entity(value) is None:
            raise ValueError("a room sensor needs its entity")
        return value.strip()


class Where(BaseModel):
    # Screens in the room the person is in; `screen_rooms` names fixed rooms instead.
    screens: bool = True
    screen_rooms: list[str] = Field(default_factory=list, max_length=16)
    # A TV in that room turns on and stays this long. None: TVs are left alone.
    tv_minutes: int | None = Field(default=None, ge=5, le=480)
    speakers: bool = False
    # Rooms with a speaker to use. Empty: any room.
    speaker_rooms: list[str] = Field(default_factory=list, max_length=16)
    default_room: str | None = Field(default=None, max_length=64)
    # A room without a speaker that speaks in another one's ("living_room" ->
    # "kitchen"), as Home Assistant's own rule maps them.
    speak_for: dict[str, str] = Field(default_factory=dict, max_length=32)
    # Where the person is, for the speaker, read in this order. Empty: the room
    # Homeframe places them in.
    room_from: list[RoomSensor] = Field(default_factory=list, max_length=4)
    phones: bool = False

    @model_validator(mode="after")
    def _short_room_ids(self) -> Where:
        for key, value in self.speak_for.items():
            if not (_ROOM_ID.match(key) and _ROOM_ID.match(value)):
                raise ValueError(f"{key!r} or {value!r} is not a room id")
        return self


class Source(BaseModel):
    """Where it was imported from, so the shadow log can compare (read only)."""

    kind: Literal["home_assistant"] = "home_assistant"
    automation: str | None = None
    name: str | None = Field(default=None, max_length=255)
    # Home Assistant's own "last briefed" helper: its changes are Home
    # Assistant's briefs, logged beside Homeframe's decisions.
    done_entity: str | None = None
    imported_at: str | None = None

    check_entities = field_validator("automation", "done_entity")(_entity)


class Brief(BaseModel):
    id: str = Field(pattern=BRIEF_ID_PATTERN)
    name: str = Field(min_length=1, max_length=64)
    on: bool = True
    people: list[str] = Field(default_factory=list, max_length=16)
    sections: list[Section] = Field(default_factory=list, max_length=len(SECTION_IDS))
    speaks: Speaks = Field(default_factory=Speaks)
    when: When = Field(default_factory=When)
    where: Where = Field(default_factory=Where)
    mode: Literal["shadow"] = "shadow"
    source: Source | None = None
    revision: int = Field(default=0, ge=0)
    schema_version: int = BRIEF_SCHEMA_VERSION

    @field_validator("people")
    @classmethod
    def _people(cls, values: list[str]) -> list[str]:
        out = []
        for value in values:
            entity = _entity(value)
            if entity and not entity.startswith("person."):
                raise ValueError(f"{value!r} is not a person")
            if entity and entity not in out:
                out.append(entity)
        return out

    @field_validator("sections")
    @classmethod
    def _sections(cls, values: list[Section]) -> list[Section]:
        ids = [s.id for s in values]
        if len(set(ids)) != len(ids):
            raise ValueError("each section once")
        # A section missing from an older record is added, switched off.
        return values + [Section(id=s, on=False) for s in SECTION_IDS if s not in ids]

    def said(self) -> list[str]:
        return [s.id for s in self.sections if s.on]


def default_brief(brief_id: str, name: str, *, people: list[str] | None = None) -> Brief:
    return Brief(
        id=brief_id,
        name=name,
        people=people or [],
        sections=[
            Section(id=s, on=s in ("weather", "events", "leave_by", "sleep")) for s in SECTION_IDS
        ],
    )


class BriefStore:
    def __init__(self, store: JsonStore) -> None:
        self._records = store.collection(BRIEF_COLLECTION, current_version=BRIEF_SCHEMA_VERSION)

    def list(self) -> list[Brief]:
        out = []
        for record in self._records.list_all():
            try:
                out.append(Brief.model_validate(record))
            except ValueError:
                continue  # one unreadable brief must not hide the others
        out.sort(key=lambda b: b.name.lower())
        return out

    def get(self, brief_id: str) -> Brief | None:
        try:
            return Brief.model_validate(self._records.get(brief_id))
        except (RecordNotFound, StorageError, ValueError):
            return None

    def save(self, brief: Brief, *, edit: Edit | None = None) -> Brief:
        stored = self._records.put(brief.id, brief.model_dump(mode="json"), edit=edit)
        return Brief.model_validate(stored)

    def delete(self, brief_id: str) -> None:
        try:
            self._records.delete(brief_id)
        except (RecordNotFound, StorageError):
            pass


def briefs_of(ctx) -> BriefStore:
    """The one store per context, made on first use (as sleep_of)."""
    store = getattr(ctx, "_briefs", None)
    if store is None:
        store = BriefStore(ctx.store)
        ctx._briefs = store  # noqa: SLF001
    return store
