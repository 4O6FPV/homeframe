"""Music mode's settings: the rooms registry and the knobs, as admin sets them.

Everything house-specific lives here and nowhere in code: which Music Assistant
player is which room's, which TV belongs to it, how loud "normal" is. Stored in
the `music_mode` collection (record `settings`). A house that never opened the
admin page still gets a working registry: `rooms: null` means "use what was
discovered" (music/mode_link.py `discover`), and the first save turns the
discovered list into the admin's own.

The shape is the contract the admin UI is built against (docs/MUSIC-MODE.md,
"Settings").
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from homeframe.storage.json_store import JsonCollection, RecordNotFound

SETTINGS_RECORD_ID = "settings"
SESSION_RECORD_ID = "session"
VOLUMES_RECORD_ID = "follow_volumes"
FOLLOW_RECORD_ID = "follow"
COLLECTION = "music_mode"
SCHEMA_VERSION = 1

ROOM_ID = r"^[a-z0-9_-]{1,64}$"


class RoomSetting(BaseModel):
    id: str = Field(pattern=ROOM_ID)
    name: str = Field(min_length=1, max_length=80)
    # The Music Assistant player that makes this room's sound.
    player_id: str = Field(min_length=1, max_length=200)
    # "speaker": joins the native (Sonos-class) group. "tv": plays through the TV,
    # outside the group, following the shared queue (docs/MUSIC-MODE.md, Grouping).
    audio: Literal["speaker", "tv"] = "speaker"
    # A Homeframe TV id, or none.
    tv: str | None = Field(default=None, max_length=64)
    # The loudest a reset may leave this room. None: no cap (a soundbar whose
    # level is the TV's own).
    normal_volume: int | None = Field(default=None, ge=0, le=100)
    # Set when the room joins, or "keep" what it was at.
    start_volume: int | Literal["keep"] = "keep"
    # Whether adding the room turns its TV on (and showing music mode on it).
    wake_tv: bool = True
    # Part of "everywhere" (`/start {rooms: "all"}`).
    everywhere: bool = True
    # The room's TV as Home Assistant's media player (webOS, say), for a remote whose
    # VOL± and MUTE go to the TV by IR: in music mode they move this room's music
    # instead, and the TV is put back (music/tv_volume_mirror.py). None: not done.
    tv_volume_entity: str | None = Field(
        default=None, pattern=r"^media_player\.[a-z0-9_]+$", max_length=200
    )

    @field_validator("start_volume")
    @classmethod
    def _start_volume(cls, value: int | str) -> int | str:
        if isinstance(value, int) and not 0 <= value <= 100:
            raise ValueError("start_volume must be 0-100 or 'keep'")
        return value


CLOCK = r"^([01]\d|2[0-3]):[0-5]\d$"


class FollowSettings(BaseModel):
    """Follow me (music/follow.py): how music follows one person from room
    to room. The household switch is the feature registry's `music_follow`;
    these are the knobs once it is on."""

    # In the new room this long (seconds) before the music moves there.
    dwell_seconds: float = Field(default=10.0, ge=0, le=120)
    # Back to the room just left: this long instead, so two neighboring rooms
    # a Bluetooth reading flips between do not trade the music back and forth.
    flap_seconds: float = Field(default=30.0, ge=0, le=600)
    # Both rooms play this long before the old one is dropped.
    overlap_seconds: float = Field(default=4.0, ge=0, le=60)
    # Away, or no reading: the last room plays on this long, then a pause.
    grace_seconds: float = Field(default=120.0, ge=5, le=3600)
    # A room fades in and out over this long (0: no fade).
    fade_seconds: float = Field(default=2.0, ge=0, le=10)
    # Never louder than this in a followed room: the room's own cap here,
    # else its `normal_volume`, else `default_cap`.
    caps: dict[str, int] = Field(default_factory=dict, max_length=64)
    default_cap: int = Field(default=35, ge=0, le=100)
    # Rooms the music never follows into.
    excluded_rooms: list[str] = Field(default_factory=list, max_length=64)
    # Bedrooms are not followed into between these (local, HH:MM) ...
    night_start: str = Field(default="21:00", pattern=CLOCK)
    night_end: str = Field(default="07:00", pattern=CLOCK)
    # ... except these.
    night_rooms: list[str] = Field(default_factory=list, max_length=64)
    # Whether a room whose sound is its TV is followed into (it wakes no TV
    # either way; off, such rooms count as having no speaker).
    tv_rooms: bool = False

    @field_validator("caps")
    @classmethod
    def _caps(cls, value: dict[str, int]) -> dict[str, int]:
        for room, cap in value.items():
            if not 0 <= int(cap) <= 100:
                raise ValueError(f"the cap for {room!r} must be 0-100")
        return value


class ModeSettings(BaseModel):
    # None: the discovered rooms (see module docstring).
    rooms: list[RoomSetting] | None = Field(default=None, max_length=64)
    # Room ids, most preferred first, for which speaker leads the native group.
    # Rooms not named follow in registry order.
    leader_order: list[str] = Field(default_factory=list, max_length=64)
    # Paused or stopped this long with nobody touching it: the session ends
    # itself with the full reset. 0 = never.
    idle_minutes: int = Field(default=30, ge=0, le=24 * 60)
    # Whether a TV in a room whose sound is a speaker also shows music mode.
    tv_in_speaker_rooms: bool = True
    # The most session pushes a second (panels and TVs alike).
    pushes_per_second: float = Field(default=4.0, ge=0.5, le=10.0)
    # A TV-audio room further than this from the leader is seeked back in step.
    tv_drift_seconds: float = Field(default=3.0, ge=0.5, le=30.0)
    # The normal_volume a discovered room gets until admin sets its own.
    default_normal_volume: int | None = Field(default=40, ge=0, le=100)
    follow: FollowSettings = Field(default_factory=FollowSettings)

    @model_validator(mode="after")
    def _unique_rooms(self) -> ModeSettings:
        if self.rooms is not None:
            ids = [room.id for room in self.rooms]
            if len(ids) != len(set(ids)):
                raise ValueError("room ids must be unique")
            players = [room.player_id for room in self.rooms]
            if len(players) != len(set(players)):
                raise ValueError("a player can belong to one room only")
        return self


class SettingsStore:
    """The settings record, cached: read on every session call, written by admin."""

    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection
        self._cached: ModeSettings | None = None

    @property
    def collection(self) -> JsonCollection:
        return self._col

    def get(self) -> ModeSettings:
        if self._cached is None:
            try:
                record = self._col.get(SETTINGS_RECORD_ID)
            except RecordNotFound:
                record = {}
            body = {k: v for k, v in record.items()
                    if k not in ("id", "schema_version", "revision")}
            try:
                self._cached = ModeSettings.model_validate(body)
            except ValueError:
                self._cached = ModeSettings()
        return self._cached

    def save(self, settings: ModeSettings) -> ModeSettings:
        self._col.put(SETTINGS_RECORD_ID, settings.model_dump(mode="json"))
        self._cached = settings
        return settings

    # The session's snapshot, so a restart mid-session can still reset the house.
    def load_session(self) -> dict[str, Any]:
        try:
            record = self._col.get(SESSION_RECORD_ID)
        except RecordNotFound:
            return {}
        return record

    def save_session(self, session: dict[str, Any]) -> None:
        self._col.put(SESSION_RECORD_ID, session)

    # Each room's last music volume, for "Follow me" (music/follow.py). Only
    # written while that feature is in use.
    def load_volumes(self) -> dict[str, int]:
        try:
            record = self._col.get(VOLUMES_RECORD_ID)
        except RecordNotFound:
            return {}
        rooms = record.get("rooms")
        if not isinstance(rooms, dict):
            return {}
        return {str(k): int(v) for k, v in rooms.items() if isinstance(v, int | float)}

    def save_volumes(self, rooms: dict[str, int]) -> None:
        self._col.put(VOLUMES_RECORD_ID, {"rooms": rooms})

    # Who a session is following, so a restart can go on following them
    # (music/follow_keep.py). Only there while following is on.
    def load_follow(self) -> dict[str, Any]:
        try:
            return self._col.get(FOLLOW_RECORD_ID)
        except RecordNotFound:
            return {}

    def save_follow(self, kept: dict[str, Any] | None) -> None:
        if kept is not None:
            self._col.put(FOLLOW_RECORD_ID, kept)
        elif self._col.exists(FOLLOW_RECORD_ID):
            self._col.delete(FOLLOW_RECORD_ID)
