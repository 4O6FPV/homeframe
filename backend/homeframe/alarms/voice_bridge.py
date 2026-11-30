"""Home Assistant's voice alarms, mirrored into Homeframe's: one alarm list.

A house that already sets alarms by voice keeps them in Home Assistant
helpers, one "slot" per sleeper: a dated `input_datetime` (has date and
time, rings once), an `input_text` naming the room it was set in, and one
`input_boolean` that is on while any of them rings. HA's own automation
rings the satellite, plays the music and fades the lamps, and keeps doing
so. This only reads those helpers' states and calls services on them; it
never changes Home Assistant's configuration.

For each configured slot whose helper is in the future there is exactly one
Homeframe alarm, `voice-<slot>` (`source: "voice"`): a dated one-off at the
helper's time, for the slot's person, ringing on the screens of the helper's
room (`panels_by_room`), with no wake routine (HA fades the lamps). The
helper owns it: screens may snooze, dismiss or delete it, never edit it.

The rules, both ways:

- Helper set or moved (not ringing): the mirror follows. Helper cleared or
  in the past and nothing ringing: the mirror goes.
- HA's ringing boolean goes off while a mirror rings: HA was told "stop", so
  the mirror is dismissed (no call back). It waits `STOP_GRACE_MS` first,
  because HA's snooze turns the boolean off *before* it moves the helper on.
- The helper moves forward (within `SNOOZE_HORIZON_MS`) while its mirror
  rings: HA snoozed it, so the mirror is snoozed to the helper's time.
- Dismissed on a screen: the boolean off (and the helper cleared, if it was
  snoozed to a time still to come, or HA would ring again then).
- Snoozed on a screen: the helper to the snooze time, the boolean off. HA
  rings again at that time and the mirror follows.
- Deleted on a screen: the helper set to the epoch (as the voice package's
  "cancel" does), and the boolean off if it was ringing.

Our own calls echo back as state changes. The boolean's echo is ignored for
`ECHO_MS`; a helper we cleared is not re-mirrored while it still shows the
value we cleared; a helper we snoozed reads the same as the snoozed mirror
already does, so it changes nothing. Unknown or unavailable states (HA
restarting) change nothing either: the mirror keeps what it last knew.

The config lives in the alarms collection beside the alarms (`RECORD_ID`)
and is off until an admin turns it on (api/alarms.py `/voice-bridge`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from datetime import date, datetime, tzinfo
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, field_validator

from homeframe.alarms import schedule
from homeframe.alarms.model import Alarm, AlarmError, Wake, validation_message
from homeframe.core.logging import get_logger
from homeframe.ha.entity_ids import valid_entity_id
from homeframe.models.person import PERSON_ID_PATTERN
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

if TYPE_CHECKING:
    from homeframe.alarms.service import AlarmService

log = get_logger(__name__)

RECORD_ID = "voice-bridge"
ID_PREFIX = "voice-"
LABEL = "Voice alarm"
#: How long after the ringing boolean goes off a mirror waits for the helper
#: to move on (HA's snooze) before it counts as stopped.
STOP_GRACE_MS = 4_000
#: How long the boolean's off is taken as the echo of our own turn_off.
ECHO_MS = 10_000
#: How long a helper we cleared may still show its old value.
CLEAR_WAIT_MS = 60_000
#: A ringing helper moved forward by at most this much is a snooze; further is
#: a new alarm (the ring ends, the mirror moves).
SNOOZE_HORIZON_MS = 60 * schedule.MINUTE_MS
#: A snooze we set reads back within this of what we asked for.
SAME_MS = 60_000
#: As the service's ring window: a mirror due within it is about to ring.
RING_WINDOW_MS = 30 * schedule.MINUTE_MS
UNKNOWN = {None, "", "unknown", "unavailable"}
SLOT_PATTERN = r"^[a-z0-9][a-z0-9_]{0,25}$"
MAX_SLOTS = 10


def _entity(value: str | None, domain: str) -> str | None:
    if value in (None, ""):
        return None
    value = str(value).strip()
    if not (value.startswith(f"{domain}.") and valid_entity_id(value)):
        raise ValueError(f"{value!r} is not an {domain} entity id")
    return value


class VoiceSlot(BaseModel):
    slot: str = Field(pattern=SLOT_PATTERN)
    datetime_entity: str
    room_entity: str | None = None
    person: str | None = Field(default=None, pattern=PERSON_ID_PATTERN)

    @field_validator("datetime_entity")
    @classmethod
    def _datetime(cls, value: str) -> str:
        entity = _entity(value, "input_datetime")
        if entity is None:
            raise ValueError("datetime_entity is required")
        return entity

    @field_validator("room_entity")
    @classmethod
    def _room(cls, value: str | None) -> str | None:
        return _entity(value, "input_text")

    @property
    def alarm_id(self) -> str:
        return ID_PREFIX + self.slot


class VoiceBridgeConfig(BaseModel):
    enabled: bool = False
    slots: list[VoiceSlot] = Field(default_factory=list, max_length=MAX_SLOTS)
    ringing_entity: str | None = None
    #: room (the room helper's value) -> the panels a mirror from it rings on.
    panels_by_room: dict[str, list[str]] = Field(default_factory=dict)
    #: The room when the room helper says nothing. Empty: the one room in
    #: `panels_by_room` when there is only one ("bedroom" was one house's).
    default_room: str = Field(default="", max_length=40)
    snooze_minutes: int = Field(default=9, ge=1, le=30)

    @field_validator("ringing_entity")
    @classmethod
    def _ringing(cls, value: str | None) -> str | None:
        return _entity(value, "input_boolean")

    @field_validator("slots")
    @classmethod
    def _unique(cls, value: list[VoiceSlot]) -> list[VoiceSlot]:
        names = [s.slot for s in value]
        if len(names) != len(set(names)):
            raise ValueError("slot names must be unique")
        return value

    @field_validator("panels_by_room")
    @classmethod
    def _panels(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for room, panels in value.items():
            room = str(room).strip()
            ids = [str(p).strip() for p in panels if str(p).strip()]
            if room and ids:
                out[room] = list(dict.fromkeys(ids))
        return out

    def entities(self) -> set[str]:
        out = {s.datetime_entity for s in self.slots}
        out |= {s.room_entity for s in self.slots if s.room_entity}
        if self.ringing_entity:
            out.add(self.ringing_entity)
        return out


def helper_ms(state: dict[str, Any] | None, zone: tzinfo) -> tuple[bool, int | None]:
    """(known, epoch ms) of a dated input_datetime's state; (False, None) while unknown."""
    if not state or state.get("state") in UNKNOWN:
        return False, None
    stamp = (state.get("attributes") or {}).get("timestamp")
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
        return True, int(round(float(stamp) * 1000))
    try:
        moment = datetime.strptime(str(state["state"]), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False, None
    return True, schedule.to_ms(moment.replace(tzinfo=zone))


class VoiceBridge:
    CALLER = "voice"

    def __init__(
        self,
        service: AlarmService,
        ctx,
        collection: JsonCollection,
        *,
        zone: Callable[[], tzinfo] = schedule.house_zone,
        call: Callable[[str, str, dict, dict], None] | None = None,
    ) -> None:
        self._service = service
        self._ctx = ctx
        self._col = collection
        self._zone = zone
        self._call = call if call is not None else self._ha_call
        self.config = self._load()
        self._unlisten: Callable[[], None] | None = None
        self._watched: frozenset[str] = frozenset()
        self._tasks: set[asyncio.Task] = set()
        #: The ringing boolean's last state seen, to see on -> off.
        self._ringing_was: str | None = None
        self._stop_at: int | None = None
        self._echo_off_until = 0
        #: slot -> (the helper's raw state when we cleared it, give up at ms).
        self._clearing: dict[str, tuple[Any, int]] = {}

    # --- config ------------------------------------------------------------------

    def _load(self) -> VoiceBridgeConfig:
        try:
            raw = self._col.get(RECORD_ID)
        except RecordNotFound:
            return VoiceBridgeConfig()
        except StorageError as exc:
            log.error("voice_bridge_unreadable", error=str(exc))
            return VoiceBridgeConfig()
        try:
            return VoiceBridgeConfig.model_validate(raw.get("config") or {})
        except ValueError as exc:
            log.error("voice_bridge_invalid", error=str(exc)[:200])
            return VoiceBridgeConfig()

    def view(self) -> dict[str, Any]:
        return self.config.model_dump(mode="json")

    def set_config(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Replace the config (a whole `VoiceBridgeConfig`), or `AlarmError(422)`."""
        try:
            config = VoiceBridgeConfig.model_validate(raw)
        except ValueError as exc:
            message = validation_message(exc) if hasattr(exc, "errors") else str(exc)
            raise AlarmError(message) from exc
        panels = getattr(self._ctx, "panels", None)
        if panels is not None:
            unknown = sorted({p for ids in config.panels_by_room.values() for p in ids
                              if panels.get(p) is None})
            if unknown:
                raise AlarmError(f"No such panel: {', '.join(unknown)}")
        people = getattr(self._ctx, "people", None)
        if people is not None:
            unknown = sorted({s.person for s in config.slots
                              if s.person and people.get(s.person) is None})
            if unknown:
                raise AlarmError(f"No such person: {', '.join(unknown)}")
        self.config = config
        self._col.put(RECORD_ID, {"config": config.model_dump(mode="json")})
        self._clearing.clear()
        self._stop_at = None
        log.info("voice_bridge_configured", enabled=config.enabled,
                 slots=[s.slot for s in config.slots])
        self._drop_strays()
        if config.enabled:
            self.tick(self._service.now_ms())
        return self.view()

    def _slot_of(self, alarm: Alarm) -> VoiceSlot | None:
        return next((s for s in self.config.slots if s.alarm_id == alarm.id), None)

    def _drop_strays(self) -> None:
        """Mirrors of slots no longer configured (or of a bridge switched off) go."""
        live = {s.alarm_id for s in self.config.slots} if self.config.enabled else set()
        for alarm in list(self._service.mirrored()):
            if alarm.id not in live and self._service.ring_of(alarm.id) is None:
                self._service.mirror_remove(alarm.id)

    # --- Home Assistant -------------------------------------------------------------

    def _state(self, entity_id: str | None) -> dict[str, Any] | None:
        states = getattr(self._ctx, "states", None)
        if not entity_id or states is None:
            return None
        return states.get(entity_id)

    def _ha_call(self, domain: str, service: str, data: dict, target: dict) -> None:
        services = getattr(self._ctx, "services", None)
        if services is None:
            return

        async def call() -> None:
            try:
                result = await services.call(domain, service, service_data=data,
                                             target=target, caller="alarms-voice")
                if not result.ok:
                    log.warning("voice_bridge_call_failed", service=f"{domain}.{service}",
                                error=result.error)
            except Exception as exc:  # noqa: BLE001 - the screens ring either way
                log.warning("voice_bridge_call_failed", service=f"{domain}.{service}",
                            error=str(exc))

        self._spawn(call())

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _ringing_off(self, now: int) -> None:
        entity = self.config.ringing_entity
        if not entity:
            return
        self._echo_off_until = now + ECHO_MS
        self._call("input_boolean", "turn_off", {}, {"entity_id": entity})

    def _set_helper(self, slot: VoiceSlot, at_ms: int) -> None:
        # A timestamp, not a wall-clock string: no zone for HA to read it in.
        self._call("input_datetime", "set_datetime", {"timestamp": at_ms // 1000},
                   {"entity_id": slot.datetime_entity})

    def _clear_helper(self, slot: VoiceSlot, now: int) -> None:
        raw = (self._state(slot.datetime_entity) or {}).get("state")
        self._clearing[slot.slot] = (raw, now + CLEAR_WAIT_MS)
        # What the voice package's "cancel my alarm" does.
        self._call("input_datetime", "set_datetime", {"timestamp": 0},
                   {"entity_id": slot.datetime_entity})

    # --- told by the service: a screen answered a mirror -----------------------------

    def dismissed(self, alarm: Alarm) -> None:
        slot = self._slot_of(alarm)
        if not self.config.enabled or slot is None:
            return
        now = self._service.now_ms()
        self._ringing_off(now)
        known, at = helper_ms(self._state(slot.datetime_entity), self._zone())
        if known and at is not None and at > now:
            self._clear_helper(slot, now)  # it was snoozed: HA would ring again
        log.info("voice_alarm_dismissed_here", slot=slot.slot)

    def snoozed(self, alarm: Alarm, until_ms: int) -> None:
        slot = self._slot_of(alarm)
        if not self.config.enabled or slot is None:
            return
        self._set_helper(slot, until_ms)
        self._ringing_off(self._service.now_ms())
        log.info("voice_alarm_snoozed_here", slot=slot.slot, until=until_ms)

    def deleted(self, alarm: Alarm, *, ringing: bool) -> None:
        slot = self._slot_of(alarm)
        if not self.config.enabled or slot is None:
            return
        now = self._service.now_ms()
        self._clear_helper(slot, now)
        if ringing:
            self._ringing_off(now)
        log.info("voice_alarm_deleted_here", slot=slot.slot)

    # --- watching ----------------------------------------------------------------------

    def start(self) -> None:
        states = getattr(self._ctx, "states", None)
        if states is not None and self._unlisten is None and hasattr(states, "listen"):
            self._unlisten = states.listen(self._on_states)

    def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None

    async def watch(self) -> None:
        """Hold the helpers in the state store while the bridge is on."""
        states = getattr(self._ctx, "states", None)
        if states is None:
            return
        wanted = frozenset(self.config.entities()) if self.config.enabled else frozenset()
        if wanted - self._watched:
            await states.acquire(wanted - self._watched, wait_timeout=0.5)
        if self._watched - wanted:
            await states.release(self._watched - wanted)
        self._watched = wanted

    def _on_states(self, changes: dict[str, Any]) -> None:
        entity = self.config.ringing_entity
        if self.config.enabled and entity and entity in changes:
            state = changes[entity]
            self._observe_ringing(state.get("state") if state else None,
                                  self._service.now_ms())

    def _observe_ringing(self, state: str | None, now: int) -> None:
        was, self._ringing_was = self._ringing_was, state
        if not (was == "on" and state == "off"):
            return
        if now < self._echo_off_until:
            return  # our own turn_off coming back
        self._stop_at = now

    # --- the tick (from AlarmService.tick, before alarms fire) -------------------------

    def tick(self, now: int) -> None:
        if not self.config.enabled:
            return
        ringing = self._state(self.config.ringing_entity)
        self._observe_ringing(ringing.get("state") if ringing else None, now)
        zone = self._zone()
        for slot in self.config.slots:
            try:
                self._reconcile(slot, now, zone)
            except Exception:  # noqa: BLE001 - one slot must not stop the others
                log.exception("voice_bridge_slot_failed", slot=slot.slot)
        if self._stop_at is not None and now - self._stop_at >= STOP_GRACE_MS:
            self._stop_at = None
            for slot in self.config.slots:
                ring = self._service.ring_of(slot.alarm_id)
                if ring is not None and not ring.get("snoozed_until"):
                    log.info("voice_alarm_stopped_in_ha", slot=slot.slot)
                    self._service.dismiss(slot.alarm_id, caller=self.CALLER)
        self._drop_strays()

    def _reconcile(self, slot: VoiceSlot, now: int, zone: tzinfo) -> None:
        state = self._state(slot.datetime_entity)
        known, at = helper_ms(state, zone)
        if not known:
            return  # HA restarting, or not heard yet: keep what we know
        clearing = self._clearing.get(slot.slot)
        if clearing is not None:
            raw, give_up = clearing
            if state.get("state") == raw and now < give_up:
                at = None  # our clear has not landed yet: it is as good as cleared
            else:
                del self._clearing[slot.slot]
        alarm_id = slot.alarm_id
        mirror = self._service.find(alarm_id)
        ring = self._service.ring_of(alarm_id)
        if at is not None and at > now:
            if ring is not None:
                snoozed = ring.get("snoozed_until")
                if snoozed and abs(int(snoozed) - at) < SAME_MS:
                    return  # already snoozed to it (our own snooze's echo, too)
                if at - now <= SNOOZE_HORIZON_MS:
                    log.info("voice_alarm_snoozed_in_ha", slot=slot.slot)
                    self._service.mirror_snooze(alarm_id, at)
                    return
                # Moved well on while ringing: that ring is over, this is a new alarm.
                self._service.dismiss(alarm_id, caller=self.CALLER)
            alarm = self._mirror_of(slot, at, zone)
            if alarm is not None:
                self._service.mirror_put(alarm)
            elif mirror is not None and self._service.ring_of(alarm_id) is None:
                self._service.mirror_remove(alarm_id)  # set in a room with no screens
            return
        if ring is not None or mirror is None:
            return  # a ringing mirror rings until it is answered
        if (mirror.enabled and at is not None and now - at < RING_WINDOW_MS
                and self._same_time(mirror, at, zone)):
            return  # due this very moment: the service is about to ring it
        self._service.mirror_remove(alarm_id)

    @staticmethod
    def _same_time(alarm: Alarm, at: int, zone: tzinfo) -> bool:
        moment = schedule.from_ms(at, zone)
        return (alarm.date, alarm.time) == (moment.date().isoformat(), moment.strftime("%H:%M"))

    def _room(self, slot: VoiceSlot) -> str:
        state = self._state(slot.room_entity)
        value = state.get("state") if state else None
        if value not in UNKNOWN:
            return str(value).strip()
        if self.config.default_room:
            return self.config.default_room
        rooms = list(self.config.panels_by_room)
        return rooms[0] if len(rooms) == 1 else ""

    def _mirror_of(self, slot: VoiceSlot, at: int, zone: tzinfo) -> Alarm | None:
        room = self._room(slot)
        panels = self.config.panels_by_room.get(room) or []
        if not panels:
            log.info("voice_alarm_no_panels", slot=slot.slot, room=room)
            return None
        moment = schedule.from_ms(at, zone)
        return Alarm(
            id=slot.alarm_id, label=LABEL, time=moment.strftime("%H:%M"),
            date=date.isoformat(moment.date()), days=[], enabled=True,
            person=slot.person, panels=panels, snooze_minutes=self.config.snooze_minutes,
            sound="gentle",
            # HA's ring skips an absent person and never skips the shared slot.
            skip_when_away=slot.person is not None, skip_next=False, wake=Wake(),
            source="voice",
        )
