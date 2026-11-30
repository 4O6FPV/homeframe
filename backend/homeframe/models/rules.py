"""Context rules — FR-R-1..7.

The rule model from §6½, with the fields that make it safe to run unattended.
Three deserve explanation because they are what stop a reactive system becoming
hostile:

- **`cooldown`** stops a flapping sensor producing a strobe. §6½ names anti-flap
  explicitly; a motion sensor that chatters is normal hardware behaviour, not an
  edge case.
- **`quiet_hours`** stops a 3am camera popup. The per-rule override exists
  because a doorbell at 3am *is* worth waking for and motion is not — that
  asymmetry is the whole point of having the override rather than a global
  switch.
- **`priority`** decides which of two simultaneous rules wins a panel, so the
  behaviour is defined rather than whichever evaluated first.
"""

from __future__ import annotations

import re
from datetime import time as time_of_day
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from homeframe.ha.entity_ids import valid_entity_id

RULE_COLLECTION = "rules"
RULE_SCHEMA_VERSION = 1

ID_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"

# `frigate`: an object Frigate is tracking (rules/camera.py), not an entity.
TriggerType = Literal["entity_state", "event", "time", "presence", "occupancy", "frigate"]
ActionType = Literal[
    "switch_dashboard",
    "switch_page",
    "popup_widget",
    "show_button",
    "toast",
    "wake_screen",
    "dismiss_overlay",
    "set_screensaver",
    "call_service",
    # House-wide rather than per panel (rules/outputs.py): one alert, note or
    # morning brief for the scope's rooms, on the walls and the TVs alike.
    "house_alert",
    "note",
    "morning_brief",
    # The camera rule's own (rules/camera.py): only with a `frigate` trigger.
    "camera_alert",
]
VerifyMode = Literal["off", "frigate", "ai"]
ScopeKind = Literal["panel", "room", "occupied-room", "global"]


class Trigger(BaseModel):
    type: TriggerType = "entity_state"
    entity_id: str | None = Field(default=None, max_length=255)
    from_state: str | None = Field(default=None, alias="from", max_length=255)
    to_state: str | None = Field(default=None, alias="to", max_length=255)
    attribute: str | None = Field(default=None, max_length=128)
    # Seconds the condition must hold before firing — the `for:` in HA terms.
    for_seconds: float | None = Field(default=None, ge=0, le=86400)
    # Numeric: fires when the value drops below this (a washer's power going
    # idle), instead of landing on `to`. With `for_seconds`, it must stay below.
    below: float | None = None
    event_type: str | None = Field(default=None, max_length=128)
    event_data: dict[str, Any] = Field(default_factory=dict)
    at: str | None = Field(default=None, max_length=32)

    model_config = {"populate_by_name": True}

    @field_validator("entity_id")
    @classmethod
    def _entity_is_a_real_id(cls, entity_id: str | None) -> str | None:
        # Absent is fine — a time or event trigger names no entity — but a
        # present id has to be one HA will accept, or it poisons the shared
        # subscription for every panel.
        if entity_id is not None and not valid_entity_id(entity_id):
            raise ValueError(f"{entity_id!r} is not a valid Home Assistant entity id")
        return entity_id


class Condition(BaseModel):
    """AND-combined gates on a trigger (§6½)."""

    # `person_in_room`: `entity_id` (a person.*) is in `room_id` (or "away"),
    # as where is everyone places them (where/service.py).
    type: Literal[
        "entity_state", "panel_awake", "room_occupied", "person_in_room", "time_window"
    ] = "entity_state"
    entity_id: str | None = Field(default=None, max_length=255)
    state: str | None = Field(default=None, max_length=255)
    state_not: str | None = Field(default=None, max_length=255)
    room_id: str | None = Field(default=None, max_length=64)
    after: str | None = Field(default=None, max_length=32)
    before: str | None = Field(default=None, max_length=32)

    @field_validator("entity_id")
    @classmethod
    def _entity_is_a_real_id(cls, entity_id: str | None) -> str | None:
        if entity_id is not None and not valid_entity_id(entity_id):
            raise ValueError(f"{entity_id!r} is not a valid Home Assistant entity id")
        return entity_id


class RuleAction(BaseModel):
    type: ActionType
    dashboard_id: str | None = Field(default=None, max_length=64)
    page_id: str | None = Field(default=None, max_length=64)
    # A whole widget instance for popup/button actions (§6½).
    widget: dict[str, Any] | None = None
    label: str | None = Field(default=None, max_length=128)
    message: str | None = Field(default=None, max_length=512)
    duration: float | None = Field(default=30.0, ge=1, le=3600)
    dismiss_on: Literal["tap", "timeout", "state"] = "tap"
    service: str | None = Field(default=None, max_length=128)
    service_data: dict[str, Any] = Field(default_factory=dict)
    # house_alert: the alert's headline and its chip's icon (camera, laundry,
    # package, dogs, info...); `message` is the line under it.
    title: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=32)
    # house_alert: how long the screens hold it (0: until it is dismissed).
    seconds: int | None = Field(default=None, ge=0, le=86400)
    # note: how long the note stays on the screens.
    hours: float | None = Field(default=None, ge=0, le=168)

    @model_validator(mode="after")
    def _action_has_what_it_needs(self) -> RuleAction:
        if self.type == "switch_dashboard" and not self.dashboard_id:
            raise ValueError("switch_dashboard requires dashboard_id")
        if self.type == "switch_page" and not self.page_id:
            raise ValueError("switch_page requires page_id")
        if self.type in ("popup_widget", "show_button") and not self.widget:
            raise ValueError(f"{self.type} requires a widget")
        if self.type == "call_service" and not self.service:
            raise ValueError("call_service requires a service")
        if self.type == "house_alert" and not (self.title or self.message):
            raise ValueError("house_alert requires a title or a message")
        if self.type == "note" and not self.message:
            raise ValueError("note requires a message")
        return self


class Scope(BaseModel):
    kind: ScopeKind = "global"
    panel_id: str | None = Field(default=None, max_length=64)
    room_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _scope_has_a_target(self) -> Scope:
        if self.kind == "panel" and not self.panel_id:
            raise ValueError("panel scope requires panel_id")
        if self.kind == "room" and not self.room_id:
            raise ValueError("room scope requires room_id")
        return self


class QuietHours(BaseModel):
    """Do-not-disturb window (§11½ "Do-not-disturb windows")."""

    start: str = Field(default="22:00", max_length=5)
    end: str = Field(default="07:00", max_length=5)
    # A doorbell may override quiet hours; motion may not.
    override: bool = False

    @field_validator("start", "end")
    @classmethod
    def _valid_time(cls, value: str) -> str:
        parse_hhmm(value)  # raises on malformed input
        return value

    def contains(self, moment: time_of_day) -> bool:
        start = parse_hhmm(self.start)
        end = parse_hhmm(self.end)
        # A window that wraps midnight (22:00→07:00) is the normal case for
        # quiet hours, so it is the case that must be handled first.
        if start <= end:
            return start <= moment < end
        return moment >= start or moment < end


# A Frigate camera or object label: what Frigate's own config allows.
FRIGATE_NAME = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"


class CameraWatch(BaseModel):
    """The camera rule (rules/camera.py): something at an outdoor camera,
    shown on the screens of the rooms people are in.

    Every gate is a setting, cheapest first, and none names a house: which
    cameras, which objects, how sure Frigate must be, how the sighting is
    checked, what pauses it, which camera stands in for which, and the
    extras (an announcement, a phone push) that are off until picked.
    """

    cameras: list[str] = Field(default_factory=list, max_length=32)
    labels: list[str] = Field(default_factory=lambda: ["person", "package"], min_length=1,
                              max_length=8)
    # Frigate's `top_score` must reach this before anything else is asked.
    min_score: float = Field(default=0.8, ge=0.3, le=1.0)
    # Only objects inside one of the camera's zones (the path, not the street).
    require_zone: bool = True
    # off: Frigate's gates are enough. frigate: a stricter score, or the paired
    # camera seeing a person too. ai: a yes/no from an AI vision model through
    # Home Assistant (llmvision.image_analyzer), falling back to `frigate`
    # when it does not answer.
    verify: VerifyMode = "frigate"
    # LLM Vision's provider id (its config entry) — the household's choice.
    ai_provider: str | None = Field(default=None, max_length=128)
    strict_score: float = Field(default=0.85, ge=0.3, le=1.0)
    # Nothing happens while this entity is in `pause_state` (a guest mode).
    pause_while: str | None = Field(default=None, max_length=255)
    pause_state: str = Field(default="on", min_length=1, max_length=64)
    # Camera -> the camera to show instead. Cameras showing the same one act
    # as one: either spots, both are checked, the chosen one is shown.
    show_instead: dict[str, str] = Field(default_factory=dict, max_length=32)
    # A face Frigate recognised as a household person (Person.frigate_face) —
    # on this camera's event, or on a paired camera within the window — is
    # somebody who lives here: no popup, no announcement.
    skip_known_faces: bool = True
    face_window_seconds: int = Field(default=90, ge=0, le=900)
    # How long the alert stays on the screens.
    seconds: int = Field(default=120, ge=10, le=3600)
    # Extras, off until picked: a Home Assistant script that speaks (given
    # `message`), and a notify action for a phone push.
    announce_script: str | None = Field(default=None, max_length=255)
    announce_message: str = Field(default="Someone's at the {place}.", max_length=200)
    notify_service: str | None = Field(default=None, max_length=128)
    # Also open the camera on the walls of those rooms, not only the alert.
    popup_on_walls: bool = False
    # Or open it only on the walls of these rooms (room ids), when they are
    # among the rooms shown: the kitchen's wall gets the picture, the bedroom's
    # does not light up at night. Ignored while `popup_on_walls` is on.
    popup_walls: list[str] = Field(default_factory=list, max_length=32)

    @field_validator("popup_walls")
    @classmethod
    def _popup_walls_are_room_ids(cls, rooms: list[str]) -> list[str]:
        out: list[str] = []
        for room in rooms:
            room = room.strip()
            if not room or len(room) > 64:
                raise ValueError("popup_walls holds room ids")
            if room not in out:
                out.append(room)
        return out

    @field_validator("cameras")
    @classmethod
    def _cameras_are_names(cls, cameras: list[str]) -> list[str]:
        for camera in cameras:
            if not re.fullmatch(FRIGATE_NAME, camera):
                raise ValueError(f"{camera!r} is not a Frigate camera name")
        return list(dict.fromkeys(cameras))

    @field_validator("labels")
    @classmethod
    def _labels_are_names(cls, labels: list[str]) -> list[str]:
        for label in labels:
            if not re.fullmatch(FRIGATE_NAME, label):
                raise ValueError(f"{label!r} is not a Frigate label")
        return list(dict.fromkeys(labels))

    @field_validator("show_instead")
    @classmethod
    def _pairs_are_names(cls, pairs: dict[str, str]) -> dict[str, str]:
        for source, shown in pairs.items():
            if not re.fullmatch(FRIGATE_NAME, source) or not re.fullmatch(FRIGATE_NAME, shown):
                raise ValueError(f"{source!r} → {shown!r} is not a pair of Frigate cameras")
        return {source: shown for source, shown in pairs.items() if source != shown}

    @field_validator("pause_while", "announce_script")
    @classmethod
    def _entity_is_a_real_id(cls, entity_id: str | None) -> str | None:
        if entity_id is not None and not valid_entity_id(entity_id):
            raise ValueError(f"{entity_id!r} is not a valid Home Assistant entity id")
        return entity_id

    @field_validator("announce_script")
    @classmethod
    def _announce_is_a_script(cls, entity_id: str | None) -> str | None:
        if entity_id is not None and not entity_id.startswith("script."):
            raise ValueError("announce_script must be a script.* entity")
        return entity_id

    @field_validator("notify_service")
    @classmethod
    def _notify_is_a_notify_action(cls, service: str | None) -> str | None:
        if service is not None and not re.fullmatch(r"notify\.[a-z0-9_]+", service):
            raise ValueError("notify_service must be a notify.* action")
        return service

    def shown(self, camera: str) -> str:
        """The camera a sighting on `camera` puts on the screens."""
        return self.show_instead.get(camera, camera)

    def group(self, camera: str) -> list[str]:
        """`camera` and every camera that acts as one with it, sorted."""
        target = self.shown(camera)
        members = {camera, target}
        members |= {c for c in self.cameras if self.shown(c) == target}
        members |= {s for s, t in self.show_instead.items() if t == target}
        return sorted(members)


class ContextRule(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    trigger: Trigger
    conditions: list[Condition] = Field(default_factory=list, max_length=16)
    action: RuleAction
    scope: Scope = Field(default_factory=Scope)
    # Higher wins when two rules want the same panel at the same moment.
    priority: int = Field(default=0, ge=-100, le=100)
    # Seconds before the same rule may fire again — anti-flap (§6½).
    cooldown: float = Field(default=5.0, ge=0, le=86400)
    quiet_hours: QuietHours | None = None
    # The camera rule's settings; only with a `frigate` trigger.
    camera: CameraWatch | None = None
    schema_version: int = RULE_SCHEMA_VERSION

    @model_validator(mode="after")
    def _camera_rule_is_whole(self) -> ContextRule:
        # The three travel together: a Frigate trigger means nothing to the
        # entity engine, and a camera alert has nothing to show without one.
        frigate = self.trigger.type == "frigate"
        if frigate and self.camera is None:
            raise ValueError("a frigate trigger requires the camera settings")
        if frigate != (self.action.type == "camera_alert"):
            raise ValueError("camera_alert goes with a frigate trigger, and only with one")
        return self

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)

    @property
    def watched_entities(self) -> set[str]:
        """Entities this rule needs state for, so the engine can subscribe."""
        entities: set[str] = set()
        if self.trigger.entity_id:
            entities.add(self.trigger.entity_id)
        for condition in self.conditions:
            if condition.entity_id:
                entities.add(condition.entity_id)
        if self.camera is not None and self.camera.pause_while:
            entities.add(self.camera.pause_while)
        return entities


def parse_hhmm(value: str) -> time_of_day:
    try:
        hours, minutes = value.split(":", 1)
        return time_of_day(int(hours), int(minutes))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid time {value!r}, expected HH:MM") from exc
