"""The alarm record, as the screens and the tablet app see it.

Kept in this package rather than `models/` on purpose: nothing outside alarms
reads these, and the shapes are the wire contract the bedside face and the
tablet's native fallback were built against, so they live beside the only
code that writes them.

An alarm is a wall-clock time in the house's own zone ("06:30"), the weekdays
it repeats on (none: once), who it is for and which screens ring. Everything
the server needs to remember *about* an alarm that is not the alarm itself
(which occurrence it has already handled, what is ringing) is kept by the
service next to these records, never on them, so a PATCH from a screen can
never rewind the bookkeeping.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from homeframe.ha.entity_ids import valid_entity_id
from homeframe.models.person import PERSON_ID_PATTERN

TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
#: Who owns an alarm: one set on a screen, or a mirror of a Home Assistant
#: voice alarm (alarms/voice_bridge.py), which only HA's helper may change.
SOURCES = ("homeframe", "voice")
#: Enough for a house: more than this is a stuck button, not a bedroom.
MAX_ALARMS = 50
MAX_ENTITIES = 20
MAX_PANELS = 20
SOUND_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,47}$"
DAY_MS = 24 * 3600 * 1000


class AlarmError(ValueError):
    """A request that cannot be done: `status` for the API."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


def _entities(value: list[str], domain: str) -> list[str]:
    out: list[str] = []
    for entity_id in value:
        entity_id = str(entity_id).strip()
        if not (entity_id.startswith(f"{domain}.") and valid_entity_id(entity_id)):
            raise ValueError(f"{entity_id!r} is not a {domain} entity id")
        if entity_id not in out:
            out.append(entity_id)
    return out


class Wake(BaseModel):
    """The optional wake routine: lights (and the alarm's own screens) that rise
    before the alarm, covers that open at it."""

    lights: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    brightness: int = Field(default=80, ge=1, le=100)
    #: 0 means no light ramp at all, whatever `lights` says.
    lead_minutes: int = Field(default=0, ge=0, le=60)
    covers: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    #: The alarm's own screens are a wake light too (#85): lit and brightened
    #: over the same `lead_minutes`, under a warm glow the page draws.
    screen: bool = False

    @field_validator("lights")
    @classmethod
    def _lights(cls, value: list[str]) -> list[str]:
        return _entities(value, "light")

    @field_validator("covers")
    @classmethod
    def _covers(cls, value: list[str]) -> list[str]:
        return _entities(value, "cover")

    @property
    def ramps(self) -> bool:
        return bool(self.lights) and self.lead_minutes > 0

    @property
    def screen_rises(self) -> bool:
        return self.screen and self.lead_minutes > 0


class AlarmAnswer(BaseModel):
    """The body of a snooze or dismiss: `at`, when the screen pressed it (epoch ms), from
    a screen that could not reach the server then and sends it now (service.snooze)."""

    at: int | None = Field(default=None, gt=0)


class AlarmFields(BaseModel):
    """Everything about an alarm a person sets; the id is the server's."""

    label: str = Field(default="", max_length=60)
    time: str = Field(pattern=TIME_PATTERN)
    #: 0=Mon..6=Sun. Empty is a one-off: it rings once, then switches itself off.
    days: list[int] = Field(default_factory=list, max_length=7)
    #: A one-off on one calendar date ("2026-11-03", house zone) rather than
    #: the next time `time` comes round. Only without `days`.
    date: str | None = Field(default=None, pattern=DATE_PATTERN)
    enabled: bool = True
    person: str | None = Field(default=None, pattern=PERSON_ID_PATTERN)
    panels: list[str] = Field(default_factory=list, max_length=MAX_PANELS)
    snooze_minutes: int = Field(default=9, ge=1, le=30)
    #: A sound's id in the library (alarms/sounds.py).
    sound: str = Field(default="gentle", pattern=SOUND_PATTERN)
    #: Several, taken in turn, a different one each morning; `sound` when empty.
    sounds: list[str] = Field(default_factory=list, max_length=20)
    #: How long it takes to rise from quiet to `volume`.
    rise_seconds: int = Field(default=60, ge=0, le=1800)
    #: How loud it ends up, as a share of the screen's (or speaker's) full volume.
    volume: int = Field(default=80, ge=10, le=100)
    #: Home Assistant speakers that ring it too (a room whose screen has none).
    speakers: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    skip_when_away: bool = True
    skip_next: bool = False
    wake: Wake = Field(default_factory=Wake)

    @field_validator("sounds")
    @classmethod
    def _sounds(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for sound_id in value:
            sound_id = str(sound_id).strip()
            if not re.match(SOUND_PATTERN, sound_id):
                raise ValueError(f"{sound_id!r} is not a sound id")
            if sound_id not in out:
                out.append(sound_id)
        return out

    @field_validator("speakers")
    @classmethod
    def _speakers(cls, value: list[str]) -> list[str]:
        return _entities(value, "media_player")

    def sound_at(self, at_ms: int) -> str:
        """The sound this alarm rings with at `at_ms`: one of `sounds` in turn,
        a different one each day, else `sound`. The same answer on the server,
        the page and the tablet, since it rides with each ring."""
        if not self.sounds:
            return self.sound
        return self.sounds[(at_ms // DAY_MS) % len(self.sounds)]

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        return value.strip()

    @field_validator("days")
    @classmethod
    def _days(cls, value: list[int]) -> list[int]:
        if any(not 0 <= day <= 6 for day in value):
            raise ValueError("days are 0 (Monday) to 6 (Sunday)")
        return sorted(set(value))

    @field_validator("date")
    @classmethod
    def _date(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("date is YYYY-MM-DD") from exc
        return value

    @model_validator(mode="after")
    def _dated_one_off(self):
        if self.date is not None and self.days:
            raise ValueError("an alarm with a date cannot repeat on days")
        return self

    @field_validator("panels")
    @classmethod
    def _panels(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for panel_id in value:
            panel_id = str(panel_id).strip()
            if panel_id and panel_id not in out:
                out.append(panel_id)
        return out


class Alarm(AlarmFields):
    id: str = Field(min_length=1, max_length=32)
    #: An alarm that rings nowhere is not an alarm.
    panels: list[str] = Field(min_length=1, max_length=MAX_PANELS)
    #: Not settable from a screen (AlarmFields has no `source`): only the
    #: voice bridge makes "voice" alarms.
    source: Literal["homeframe", "voice"] = "homeframe"

    @property
    def one_off(self) -> bool:
        return not self.days

    @property
    def mirrored(self) -> bool:
        return self.source == "voice"

    def wire(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def validation_message(exc: ValidationError) -> str:
    """One readable line from pydantic's list, for a 422 a screen can show."""
    parts = []
    for error in exc.errors()[:3]:
        where = ".".join(str(p) for p in error.get("loc", ()) if p != "body")
        parts.append(f"{where}: {error.get('msg')}" if where else str(error.get("msg")))
    return "; ".join(parts) or "Invalid alarm"


def build(alarm_id: str, fields: dict[str, Any]) -> Alarm:
    """An `Alarm` from untrusted fields, or `AlarmError(422)`."""
    try:
        return Alarm.model_validate({**fields, "id": alarm_id})
    except ValidationError as exc:
        raise AlarmError(validation_message(exc)) from exc


def merge(alarm: Alarm, patch: dict[str, Any]) -> Alarm:
    """`alarm` with `patch` laid over it; `wake` merges a level down, so a
    screen can change the brightness without resending the lights."""
    if not isinstance(patch, dict):
        raise AlarmError("A patch is an object")
    current = alarm.model_dump(mode="json")
    patch = {k: v for k, v in patch.items() if k not in ("id", "source")}
    if isinstance(patch.get("wake"), dict):
        patch["wake"] = {**current["wake"], **patch["wake"]}
    return build(alarm.id, {**current, **patch})
