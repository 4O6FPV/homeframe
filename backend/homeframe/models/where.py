"""Where is everyone — the settings (where/model.py decides, where/service.py runs it).

Three places hold them, each beside what it describes:

- **A room** (`models/panel.py` `Room`): its occupancy sensors (which it
  always had), its `floor`, and the Frigate `cameras` that look into it.
- **A person** (`models/person.py` `Person.where`, this file's `PersonWhere`):
  the devices that say who they are — the watch's and the phone's Bluetooth
  area sensors — their home/away entity, their sleep entity and bedroom.
- **The house** (`WhereSettings`, one record): the transition (stairs)
  sensors, the face score, and the decision's numbers, whose defaults are
  the replay's (docs/WHERE-IS-EVERYONE.md).

None of it names a house: every entity is picked in the admin.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from homeframe.ha.entity_ids import valid_entity_id, validate_entity_ids
from homeframe.where.model import DEFAULT_SLEEP_STATES, Tuning

WHERE_RECORD_ID = "where"
WHERE_SCHEMA_VERSION = 1

_DEFAULTS = Tuning()


def _entity_or_none(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not valid_entity_id(value):
        raise ValueError(f"{value!r} is not a valid Home Assistant entity id")
    return value


class PersonWhere(BaseModel):
    """What says where one person is. Empty, they are not placed."""

    # Bluetooth area sensors (Bermuda's `sensor.<device>_area`): their state
    # is a Home Assistant area, which is a room here by id or name.
    watch: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=255)
    # Home or away. Unset, the person entity itself (`home` is home; any
    # other zone is away).
    presence: str | None = Field(default=None, max_length=255)
    # A sleep entity: while it reads one of `sleep_states`, they are in
    # `bedroom` (a room id).
    sleep: str | None = Field(default=None, max_length=255)
    sleep_states: list[str] = Field(
        default_factory=lambda: list(DEFAULT_SLEEP_STATES), max_length=8
    )
    bedroom: str | None = Field(default=None, max_length=64)

    @field_validator("watch", "phone", "presence", "sleep")
    @classmethod
    def _entities(cls, value: str | None) -> str | None:
        return _entity_or_none(value)

    @field_validator("sleep_states")
    @classmethod
    def _states(cls, values: list[str]) -> list[str]:
        return [v.strip()[:64] for v in values if v and v.strip()]

    @field_validator("bedroom")
    @classmethod
    def _room(cls, value: str | None) -> str | None:
        return value.strip() or None if value else None

    @property
    def configured(self) -> bool:
        return bool(self.watch or self.phone or self.sleep)


class WhereSettings(BaseModel):
    """The house-wide half."""

    id: str = WHERE_RECORD_ID
    # Publish `sensor.homeframe_<person>_room` to Home Assistant over MQTT.
    publish: bool = True
    # Entities whose "on" means somebody is between floors.
    transition_sources: list[str] = Field(default_factory=list, max_length=16)
    # Frigate's running face score must reach this (its own default
    # recognition threshold); an `events` sub label is past it already.
    face_min_score: float = Field(default=0.9, ge=0.5, le=1.0)
    face_seconds: float = Field(default=_DEFAULTS.face_seconds, ge=10, le=1800)
    dwell_seconds: float = Field(default=_DEFAULTS.dwell_seconds, ge=0, le=900)
    dwell_unsensed_seconds: float = Field(default=_DEFAULTS.dwell_unsensed_seconds, ge=0, le=1800)
    floor_dwell_seconds: float = Field(default=_DEFAULTS.floor_dwell_seconds, ge=0, le=3600)
    transition_seconds: float = Field(default=_DEFAULTS.transition_seconds, ge=10, le=900)
    arrival_seconds: float = Field(default=_DEFAULTS.arrival_seconds, ge=0, le=600)
    quiet_seconds: float = Field(default=_DEFAULTS.quiet_seconds, ge=0, le=900)
    empty_seconds: float = Field(default=_DEFAULTS.empty_seconds, ge=0, le=1800)
    override_seconds: float = Field(default=_DEFAULTS.override_seconds, ge=60, le=7200)
    presence_dwell_seconds: float = Field(default=_DEFAULTS.presence_dwell_seconds, ge=0, le=900)
    schema_version: int = WHERE_SCHEMA_VERSION

    @field_validator("transition_sources")
    @classmethod
    def _sources(cls, values: list[str]) -> list[str]:
        return validate_entity_ids(values)

    def tuning(self) -> Tuning:
        return Tuning(
            face_seconds=self.face_seconds,
            dwell_seconds=self.dwell_seconds,
            dwell_unsensed_seconds=self.dwell_unsensed_seconds,
            floor_dwell_seconds=self.floor_dwell_seconds,
            transition_seconds=self.transition_seconds,
            arrival_seconds=self.arrival_seconds,
            quiet_seconds=self.quiet_seconds,
            empty_seconds=self.empty_seconds,
            override_seconds=self.override_seconds,
            presence_dwell_seconds=self.presence_dwell_seconds,
        )
