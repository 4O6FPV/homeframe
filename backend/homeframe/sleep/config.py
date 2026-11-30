"""A room's sleep/presence settings, and a tablet's person counting.

Kept in this package's own store (sleep/service.py), not on the room or the
panel records: they are read by one feature, and the admin edits them in one
place (`GET/PUT /api/sleep/rooms/{room_id}`,
`GET/PUT /api/panels/{panel_id}/android/presence`).

None of it names a house: every entity, camera and panel is the admin's to
pick. The JSON this house was given is a suggestion made from its Home
Assistant states, never a default here.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator

from homeframe.ha.entity_ids import validate_entity_ids

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_ENTITIES = 16


class NightWindow(BaseModel):
    """When going to bed is going to bed (house time, wraps midnight)."""

    start: str = "21:00"
    end: str = "09:00"

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, value: str) -> str:
        value = value.strip()
        if not _HHMM.match(value):
            raise ValueError(f"{value!r} is not a time like 21:30")
        return value

    def minutes(self) -> tuple[int, int]:
        def to(value: str) -> int:
            hours, minutes = value.split(":")
            return int(hours) * 60 + int(minutes)

        return to(self.start), to(self.end)


class RoomSleepConfig(BaseModel):
    """What one room's sticky occupancy and sleep guess read (sleep/model.py)."""

    enabled: bool = True
    # Positive evidence somebody is here (an mmWave room or zone occupancy).
    occupancy_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    # The bed zone. Empty: `occupancy_entities` stand in for it.
    bed_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    # The radar's raw, room-wide presence: someone in the room outside the
    # bed zone is somebody out of bed; long quiet with the light on, gone.
    presence_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    # The radar's target speeds (an LD2450's `sensor.<x>_target_N_speed`):
    # stillness for asleep. Any speed unit Home Assistant converts to.
    movement_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    light_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    # Illuminance sensors (lx): above `dark_lux` is not dark.
    illuminance_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    dark_lux: float = Field(default=10.0, ge=0, le=10_000)
    # Phones' battery state: "Charging" (or "Full") is a phone on its charger.
    charging_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    # Things that make the radar see a person who is not there while they are on: the
    # bedroom's ceiling fan stirs the bedding into a target right on the pillows
    # (walk test, 2026-11-02). While one is on, the radar counts only if something
    # else agrees: where/ places someone here, a tablet sees a person, a phone charges.
    interference_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    # Bed pressure sensors (a strip under the mattress): weight, not radar, so the
    # fan never fools them, and all of them off is somebody out of bed rather
    # than a still sleeper the radar lost.
    pressure_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    # On while whoever is in bed is still awake — the bedroom TV: in bed, never
    # asleep, and the quiet that leads to asleep starts when it goes off.
    awake_entities: list[str] = Field(default_factory=list, max_length=MAX_ENTITIES)
    # Screens in the room: a tablet's person counts, and anyone's touches.
    panel_ids: list[str] = Field(default_factory=list, max_length=8)
    night_window: NightWindow = Field(default_factory=NightWindow)
    # Frigate cameras outside the room: a person on one as the room went
    # quiet is somebody who left. Empty: every other room's cameras.
    leave_cameras: list[str] = Field(default_factory=list, max_length=32)

    @field_validator(
        "occupancy_entities", "bed_entities", "presence_entities", "movement_entities",
        "light_entities", "illuminance_entities", "charging_entities", "interference_entities",
        "pressure_entities", "awake_entities",
    )
    @classmethod
    def _entities(cls, values: list[str]) -> list[str]:
        return validate_entity_ids(list(dict.fromkeys(v.strip() for v in values)))

    @field_validator("panel_ids", "leave_cameras")
    @classmethod
    def _names(cls, values: list[str]) -> list[str]:
        values = list(dict.fromkeys(v.strip() for v in values))
        for value in values:
            if not _NAME.match(value):
                raise ValueError(f"{value!r} is not a panel or camera name")
        return values

    def beds(self) -> list[str]:
        return self.bed_entities or self.occupancy_entities

    def entities(self) -> set[str]:
        return {
            *self.occupancy_entities, *self.bed_entities, *self.presence_entities,
            *self.movement_entities, *self.light_entities, *self.illuminance_entities,
            *self.charging_entities, *self.interference_entities,
            *self.pressure_entities, *self.awake_entities,
        }


class PanelPresence(BaseModel):
    """A tablet's on-device person/dog counting (the presence contract)."""

    enabled: bool = False
    fps: float = Field(default=1.0, ge=0.1, le=10.0)
