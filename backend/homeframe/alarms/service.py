"""Alarm clocks, rung by the server's clock on the screens they belong to.

The server is the one source of truth, as for cook timers (cook/service.py):
a bedroom may have a wall panel and a tablet on the nightstand, and snoozing
on one must silence both. Screens are pushed the whole state (an `alarms`
directive) on every change and whenever they (re)connect, since directives
are never queued for a panel that is offline. It is a few dozen alarms at
most, so whole state is simpler and harder to get wrong than diffs.

How an occurrence is handled, once a second in `tick()`:

- Each alarm remembers the last occurrence it has dealt with (its *anchor*,
  kept beside the alarms, not in them). The next occurrence is the first one
  after the anchor (schedule.py), so a restart neither loses an alarm nor
  rings one twice. Creating an alarm, or changing its time, days or switching
  it on, moves the anchor to now: setting "06:00" at 06:10 means tomorrow.
- When an occurrence comes due, `skip_next` passes it (and clears itself),
  then `skip_when_away` passes it if the person (or, with nobody named, the
  whole house) is away. Otherwise it rings on its panels.
- One that came due while the server was off rings late if it is still within
  the 30-minute ring window, and is logged as missed if not.
- Snooze silences it until `snoozed_until`, then the same occurrence rings
  again. Dismiss ends it; a one-off switches itself off. Thirty minutes of
  ringing with nobody answering ends it as timed out.

The wake routine (wake.py) runs in the same tick, and Home Assistant hears
about everything through effects.py. Home Assistant's own voice alarms are
mirrored in as `source: "voice"` alarms by voice_bridge.py, which owns them:
a screen may snooze, dismiss or delete one, never edit it. The tablet app's
heartbeat carries this panel's next 48 hours (`agent_block`) so its native
fallback can ring even if the page in its WebView is wedged, and each alarm's
rule so it keeps ringing past those 48 hours with the server away.

Everything runs on the event loop, so there is no lock.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import secrets
import time
from collections.abc import Callable
from datetime import tzinfo
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from homeframe.alarms import agent_view, schedule
from homeframe.alarms.effects import HouseEffects
from homeframe.alarms.model import (
    MAX_ALARMS,
    Alarm,
    AlarmError,
    AlarmFields,
    build,
    merge,
    validation_message,
)
from homeframe.alarms.presence import HousePresence
from homeframe.alarms.publish import next_alarm_sensors
from homeframe.alarms.sleep_mqtt import SleepSoundEntities
from homeframe.alarms.sleep_sounds import SleepSounds
from homeframe.alarms.sounds import SoundLibrary
from homeframe.alarms.voice_bridge import VoiceBridge
from homeframe.alarms.wake import ScreenRises, WakeRamps
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

COLLECTION = "alarms"
RECORD_ID = "alarms"
SCHEMA_VERSION = 1
TICK_SECONDS = 1.0
RING_TIMEOUT_MS = 30 * schedule.MINUTE_MS
#: What the admin sets once for every new alarm (Alarms > Defaults): a screen
#: then only asks for the time and the days.
DEFAULT_KEYS = ("sound", "sounds", "rise_seconds", "volume", "snooze_minutes",
                "skip_when_away", "wake", "speakers")
#: The sleep sound a bedside starts on its own when its person gets into bed
#: (the entity the screen's night follows turning to `in_bed`). Off unless set.
BEDTIME_DEFAULT = {"enabled": False, "sound": "rain-light", "volume": 30, "minutes": 60}
BEDTIME_ONCE_MS = 8 * 3600 * 1000


class AlarmService:
    def __init__(
        self,
        ctx,
        collection: JsonCollection | None = None,
        *,
        clock: Callable[[], float] = time.time,
        zone: Callable[[], tzinfo] = schedule.house_zone,
        effects: HouseEffects | None = None,
    ) -> None:
        self._ctx = ctx
        self._col = collection if collection is not None else ctx.store.collection(
            COLLECTION, current_version=SCHEMA_VERSION
        )
        self._clock = clock
        self._zone = zone
        self.effects = effects if effects is not None else HouseEffects(ctx)
        self.house = HousePresence(ctx, self.now_ms)
        self.ramps = WakeRamps(self.effects.lights_to, self.house.state_of)
        # The alarm's own screens as a wake light (#85). An effects double
        # without the three calls (an older test's) simply has no screens.
        self.rises = ScreenRises(
            getattr(self.effects, "rise_screens", lambda panels: None),
            getattr(self.effects, "screens_to", lambda panels, percent: None),
            getattr(self.effects, "rise_over", lambda panels: None),
        )
        self._task: asyncio.Task | None = None
        record = self._read()
        self._alarms: dict[str, Alarm] = {}
        for raw in record.get("alarms") or []:
            try:
                alarm = Alarm.model_validate(raw)
            except ValueError as exc:
                log.error("alarm_record_invalid", error=str(exc)[:200])
                continue
            self._alarms[alarm.id] = alarm
        now = self.now_ms()
        self._anchors: dict[str, int] = {
            k: int(v) for k, v in (record.get("anchors") or {}).items() if k in self._alarms
        }
        for alarm_id in self._alarms:
            self._anchors.setdefault(alarm_id, now)
        self._ringing: list[dict[str, Any]] = [
            r for r in (record.get("ringing") or [])
            if isinstance(r, dict) and r.get("alarm_id") in self._alarms
        ]
        self._revision = int(record.get("revision") or 0)
        self._defaults: dict[str, Any] = dict(record.get("defaults") or {})
        # The household's own sounds live with the rest of its data.
        data_dir = getattr(getattr(ctx, "settings", None), "data_dir", None) or "/data"
        self.sounds = SoundLibrary(Path(data_dir) / "alarms" / "sounds")
        self.sleep = SleepSounds(self.now_ms, self.sounds.exists, self.upcoming,
                                 self._sleep_changed, record.get("sleep"),
                                 speaker_for=self._sleep_speaker_of)
        # Home Assistant's select and volume for each tablet (sleep_mqtt.py).
        self.sleep_entities = SleepSoundEntities(ctx, self)
        #: The last state of each bedside's sleep entity, so getting into bed is a change.
        self._bed_states: dict[str, str | None] = {}
        self._bed_started: dict[str, int] = {}
        self._digest = self._fingerprint()
        # Told of every dismissal (sleep/service.py: dismissed is awake).
        self._dismiss_listeners: list[Callable[[Alarm], None]] = []
        self.voice = VoiceBridge(self, ctx, self._col, zone=zone)

    def on_dismiss(self, listener: Callable[[Alarm], None]) -> None:
        if listener not in self._dismiss_listeners:
            self._dismiss_listeners.append(listener)

    # --- storage and the clock -------------------------------------------------

    def now_ms(self) -> int:
        return int(self._clock() * 1000)

    def _read(self) -> dict[str, Any]:
        try:
            return self._col.get(RECORD_ID)
        except RecordNotFound:
            return {}
        except StorageError as exc:
            # Damaged: start empty rather than take the bedside screen down.
            log.error("alarms_record_unreadable", error=str(exc))
            return {}

    def _save(self) -> None:
        self._col.put(RECORD_ID, {
            "alarms": [a.wire() for a in self._alarms.values()],
            "anchors": self._anchors,
            "ringing": self._ringing,
            "revision": self._revision,
            "defaults": self._defaults,
            "sleep": self.sleep.record() if hasattr(self, "sleep") else {},
            "schema_version": SCHEMA_VERSION,
        })

    def _bedtime_sounds(self) -> None:
        """A bedside whose person has just got into bed starts its sleep sound,
        once a night (the admin's `bedtime_sound`, off unless set)."""
        bedtime = self.defaults()["bedtime_sound"]
        panels = getattr(self._ctx, "panels", None)
        if not bedtime["enabled"] or panels is None:
            return
        for panel in panels.list():
            entity = getattr(getattr(panel, "screen", None), "night_follows", None)
            if panel.platform != "android" or not entity:
                continue
            state = (self.house.state_of(entity) or {}).get("state")
            before, self._bed_states[panel.id] = self._bed_states.get(panel.id), state
            if state != "in_bed" or before in (None, "in_bed", "asleep"):
                continue
            # Once a night: back to bed at 3 a.m. after the loo is not bedtime again.
            if self.sleep.block(panel.id).get("playing") or (
                    self.now_ms() - self._bed_started.get(panel.id, 0) < BEDTIME_ONCE_MS):
                continue
            self._bed_started[panel.id] = self.now_ms()
            log.info("bedtime_sound", panel=panel.id, sound=bedtime["sound"])
            try:
                self.sleep.play(panel.id, bedtime["sound"], volume=bedtime["volume"],
                                minutes=bedtime["minutes"] or None)
            except AlarmError as exc:
                log.warning("bedtime_sound_failed", panel=panel.id, error=str(exc))

    def _sleep_speaker_of(self, panel_id: str) -> str | None:
        """The speaker a screen's sleep sounds play on (the admin's defaults)."""
        return (self._defaults.get("sleep_speaker_by_panel") or {}).get(panel_id) or None

    def _sleep_changed(self, panel_id: str) -> None:
        """Kept, and told to the screen now: its app reads its config again."""
        self._save()
        if hasattr(self.effects, "sleep_speaker"):
            self.effects.sleep_speaker(panel_id, self.sleep.block(panel_id))
        directives = getattr(self._ctx, "directives", None)
        if directives is not None:
            directives.send(panel_id, {"type": "agent_config"})
            directives.send(panel_id, {"type": "sleep_sound", **self.sleep.block(panel_id)})
        self.sleep_entities.publish(panel_id)

    def presence(self) -> dict[str, str | None]:
        return self.house.presence()

    # --- what the screens see --------------------------------------------------

    def _ring_of(self, alarm_id: str) -> dict[str, Any] | None:
        return next((r for r in self._ringing if r["alarm_id"] == alarm_id), None)

    def _schedulable(self) -> list[Alarm]:
        """Enabled alarms with an occurrence still to come: a one-off already
        ringing has had its one."""
        return [a for a in self._alarms.values()
                if a.enabled and not (a.one_off and self._ring_of(a.id))]

    def upcoming(self, presence: dict[str, str | None] | None = None) -> list[dict[str, Any]]:
        presence = self.presence() if presence is None else presence
        zone = self._zone()
        out = []
        for alarm in self._schedulable():
            at = schedule.next_ring(alarm, self._anchors[alarm.id], zone, presence)
            if at is not None:
                out.append({"alarm_id": alarm.id, "at": at, "panels": list(alarm.panels),
                            "sound": alarm.sound_at(at)})
        return sorted(out, key=lambda u: (u["at"], u["alarm_id"]))

    def _body(self, presence: dict[str, str | None] | None = None) -> dict[str, Any]:
        return {
            "alarms": [a.wire() for a in self._alarms.values()],
            "upcoming": self.upcoming(presence),
            "ringing": [dict(r) for r in self._ringing],
        }

    def state(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """The whole-state message: the `alarms` directive and every API reply."""
        # `zone` and `covered_ms` let a screen that loses the server ring a
        # repeating alarm from its rule past `upcoming` (#187), as the tablet does.
        return {"type": "alarms", "now": self.now_ms(), "revision": self._revision,
                "zone": agent_view.zone_name(self._zone()) or "",
                "covered_ms": agent_view.HORIZON_MS,
                **(body if body is not None else self._body())}

    def _fingerprint(self, body: dict[str, Any] | None = None) -> str:
        text = json.dumps(body if body is not None else self._body(), sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()

    def _refresh(self, *, force: bool = False) -> dict[str, Any]:
        """Save, push and publish if anything the screens see moved.

        Compared by content rather than flagged by each change, because
        presence moves `upcoming` without anybody touching an alarm: the house
        going away clears the bedside face's "Alarm 6:30" within a second.
        """
        body = self._body()
        digest = self._fingerprint(body)
        if force or digest != self._digest:
            self._digest = digest
            self._revision += 1
            self._save()
            directives = getattr(self._ctx, "directives", None)
            if directives is not None:
                directives.send_all(self.state(body))
            self._publish(body)
        return self.state(body)

    def resend(self, panel_id: str) -> None:
        """The whole state to one panel that has just (re)connected."""
        directives = getattr(self._ctx, "directives", None)
        if directives is not None:
            directives.send(panel_id, self.state())

    def _publish(self, body: dict[str, Any]) -> None:
        panels = getattr(self._ctx, "panels", None)

        def panel_name(panel_id: str) -> str:
            record = panels.get(panel_id) if panels is not None else None
            return getattr(record, "name", "") or ""

        self.effects.publish_sensors(next_alarm_sensors(
            list(self._alarms.values()), body["upcoming"], self.house.people(),
            panel_name, self._zone(),
        ))

    def agent_block(self, panel_id: str) -> dict[str, Any]:
        """The tablet app's view (api/agent.py, alarms/agent_view.py)."""
        return agent_view.block(
            panel_id, alarms=self._schedulable(), ringing=self._ringing,
            by_id=self._alarms, anchors=self._anchors, revision=self._revision,
            now=self.now_ms(), zone=self._zone(), presence=self.presence(),
        )

    # --- editing -----------------------------------------------------------------

    def all(self) -> list[Alarm]:
        return list(self._alarms.values())

    def get(self, alarm_id: str) -> Alarm:
        return self._alarm(alarm_id)

    def _alarm(self, alarm_id: str) -> Alarm:
        alarm = self._alarms.get(alarm_id)
        if alarm is None:
            raise AlarmError("No such alarm", status=404)
        return alarm

    def _check_refs(self, alarm: Alarm) -> None:
        panels = getattr(self._ctx, "panels", None)
        if panels is not None:
            unknown = [p for p in alarm.panels if panels.get(p) is None]
            if unknown:
                raise AlarmError(f"No such panel: {', '.join(unknown)}")
        people = getattr(self._ctx, "people", None)
        if alarm.person and people is not None and people.get(alarm.person) is None:
            raise AlarmError(f"No such person: {alarm.person}")
        self._check_sounds([alarm.sound, *alarm.sounds])

    def _check_sounds(self, ids: list[str]) -> None:
        unknown = [sound_id for sound_id in ids if not self.sounds.exists(sound_id)]
        if unknown:
            raise AlarmError(f"No such sound: {', '.join(unknown)}")

    # --- the defaults ------------------------------------------------------------

    def defaults(self) -> dict[str, Any]:
        """Every default key, the admin's where set, the model's otherwise, and
        `person_by_panel`: whose an alarm set on that screen is."""
        fields = AlarmFields.model_validate({"time": "07:00", **self._fields_defaults()})
        out = {key: getattr(fields, key) for key in DEFAULT_KEYS}
        out["wake"] = fields.wake.model_dump(mode="json")
        out["person_by_panel"] = dict(self._defaults.get("person_by_panel") or {})
        out["sleep_speaker_by_panel"] = dict(self._defaults.get("sleep_speaker_by_panel") or {})
        out["bedtime_sound"] = {**BEDTIME_DEFAULT, **(self._defaults.get("bedtime_sound") or {})}
        return out

    def _fields_defaults(self) -> dict[str, Any]:
        return {k: v for k, v in self._defaults.items() if k in DEFAULT_KEYS}

    def set_defaults(self, body: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise AlarmError("The defaults are an object")
        wanted = {**self._fields_defaults(), **{k: v for k, v in body.items() if k in DEFAULT_KEYS}}
        try:
            fields = AlarmFields.model_validate({"time": "07:00", **wanted})
        except ValidationError as exc:
            raise AlarmError(validation_message(exc)) from exc
        self._check_sounds([fields.sound, *fields.sounds])
        clean = {key: fields.model_dump(mode="json")[key] for key in wanted}
        by_panel = body.get("person_by_panel", self._defaults.get("person_by_panel") or {})
        if not isinstance(by_panel, dict):
            raise AlarmError("person_by_panel maps a screen to a person")
        people = getattr(self._ctx, "people", None)
        for person in by_panel.values():
            if person and people is not None and people.get(person) is None:
                raise AlarmError(f"No such person: {person}")
        clean["person_by_panel"] = {str(k): v for k, v in by_panel.items() if v}
        speakers = body.get("sleep_speaker_by_panel",
                            self._defaults.get("sleep_speaker_by_panel") or {})
        if not isinstance(speakers, dict) or any(
            v and not str(v).startswith("media_player.") for v in speakers.values()
        ):
            raise AlarmError("sleep_speaker_by_panel maps a screen to a media_player")
        clean["sleep_speaker_by_panel"] = {str(k): str(v) for k, v in speakers.items() if v}
        bedtime = {**BEDTIME_DEFAULT, **(self._defaults.get("bedtime_sound") or {}),
                   **(body.get("bedtime_sound") or {})}
        if bedtime["enabled"] and not self.sounds.exists(str(bedtime["sound"])):
            raise AlarmError(f"No such sound: {bedtime['sound']}")
        try:
            clean["bedtime_sound"] = {
                "enabled": bool(bedtime["enabled"]), "sound": str(bedtime["sound"]),
                "volume": max(1, min(100, int(bedtime["volume"]))),
                "minutes": max(0, min(720, int(bedtime["minutes"] or 0))),
            }
        except (TypeError, ValueError) as exc:
            raise AlarmError("bedtime_sound volume and minutes are numbers") from exc
        self._defaults = clean
        self._save()
        log.info("alarm_defaults_set", keys=sorted(clean))
        return self.defaults()

    def with_defaults(self, fields: dict[str, Any], *, from_screen: bool = False) -> dict[str, Any]:
        """A new alarm's fields: what was sent, over the defaults. An alarm set
        on a screen without saying whose is that screen's person's; one set in
        the admin with nobody chosen stays nobody's. One set without a volume
        rings at its screens' alarm level (the loudest, where a tablet has one
        set: models/panel.py `TabletVolume`) over the house's default."""
        out = {**self._fields_defaults(), **fields}
        if fields.get("volume") is None:
            level = self._screen_alarm_level(out.get("panels") or [])
            if level is not None:
                out["volume"] = level
        if from_screen and not out.get("person"):
            by_panel = self._defaults.get("person_by_panel") or {}
            person = next((by_panel[p] for p in out.get("panels") or [] if by_panel.get(p)), None)
            if person:
                out["person"] = person
        return out

    def _screen_alarm_level(self, panel_ids: list[str]) -> int | None:
        """The loudest alarm level set on these screens, at least an alarm's
        quietest (alarms/model.py `volume`); None when none has one."""
        levels = []
        for panel_id in panel_ids:
            panels = getattr(self._ctx, "panels", None)
            panel = panels.get(panel_id) if panels is not None else None
            saved = getattr(panel, "tablet_volume", None)
            level = saved.get("alarms") if isinstance(saved, dict) else getattr(
                saved, "alarms", None)
            if isinstance(level, int):
                levels.append(level)
        return max(10, min(100, max(levels))) if levels else None

    def create(self, fields: dict[str, Any], *, from_screen: bool = False) -> dict[str, Any]:
        if len(self._alarms) >= MAX_ALARMS:
            raise AlarmError(f"{MAX_ALARMS} alarms is the most a house can have", status=409)
        # Only the voice bridge makes mirrors (mirror_put).
        fields = self.with_defaults({k: v for k, v in fields.items() if k != "source"},
                                    from_screen=from_screen)
        alarm = build(secrets.token_hex(4), fields)
        self._check_refs(alarm)
        self._alarms[alarm.id] = alarm
        self._anchors[alarm.id] = self.now_ms()
        log.info("alarm_created", alarm_id=alarm.id, time=alarm.time, days=alarm.days,
                 panels=alarm.panels)
        return self._refresh(force=True)

    @staticmethod
    def _not_mirrored(alarm: Alarm) -> None:
        if alarm.mirrored:
            raise AlarmError(
                "This alarm was set by voice in Home Assistant and follows it there: "
                "snooze, dismiss or delete it here, or set it again by voice",
                status=409,
            )

    def update(self, alarm_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        before = self._alarm(alarm_id)
        self._not_mirrored(before)
        alarm = merge(before, patch)
        self._check_refs(alarm)
        self._alarms[alarm_id] = alarm
        moved = (alarm.time, alarm.days) != (before.time, before.days)
        if moved or (alarm.enabled and not before.enabled):
            # A new time counts from now: "06:00" set at 06:10 is tomorrow's.
            self._anchors[alarm_id] = self.now_ms()
        if not alarm.enabled and self._ring_of(alarm_id):
            self._ringing = [r for r in self._ringing if r["alarm_id"] != alarm_id]
        log.info("alarm_updated", alarm_id=alarm_id, fields=sorted(patch))
        return self._refresh(force=True)

    def delete(self, alarm_id: str) -> dict[str, Any]:
        alarm = self._alarm(alarm_id)
        if alarm.mirrored:
            self.voice.deleted(alarm, ringing=self._ring_of(alarm_id) is not None)
        del self._alarms[alarm_id]
        self._anchors.pop(alarm_id, None)
        self._ringing = [r for r in self._ringing if r["alarm_id"] != alarm_id]
        log.info("alarm_deleted", alarm_id=alarm_id)
        return self._refresh(force=True)

    def toggle_skip_next(self, alarm_id: str) -> dict[str, Any]:
        alarm = self._alarm(alarm_id)
        self._not_mirrored(alarm)
        alarm.skip_next = not alarm.skip_next
        log.info("alarm_skip_next", alarm_id=alarm_id, skip_next=alarm.skip_next)
        return self._refresh(force=True)

    # --- answering a ringing alarm -----------------------------------------------

    def snooze(
        self, alarm_id: str, *, caller: str = "", pressed_at: int | None = None
    ) -> dict[str, Any]:
        """Snooze a ringing alarm. `pressed_at` is when the snooze was pressed, for a
        screen that pressed it while it could not reach the server and sends it once it
        can (the tablet's queue, the board's): the snooze runs from the press, as it did
        on that screen, not from now. Held between the ring's start and now."""
        alarm = self._alarm(alarm_id)
        ring = self._ring_of(alarm_id)
        if ring is None or ring.get("snoozed_until"):
            raise AlarmError("That alarm is not ringing", status=409)
        now = self.now_ms()
        start = now if pressed_at is None else max(int(ring["since"]), min(now, int(pressed_at)))
        ring["snoozed_until"] = start + alarm.snooze_minutes * schedule.MINUTE_MS
        log.info("alarm_snoozed", alarm_id=alarm_id, minutes=alarm.snooze_minutes, by=caller)
        self.effects.event(alarm.id, alarm.label, alarm.person, "snoozed")
        if hasattr(self.effects, "stop_speakers"):
            self.effects.stop_speakers(alarm.id)
        if hasattr(self.effects, "ring_over"):
            self.effects.ring_over(list(alarm.panels))
        if alarm.mirrored:
            self.voice.snoozed(alarm, int(ring["snoozed_until"]))
        return self._refresh(force=True)

    def dismiss(
        self, alarm_id: str, *, caller: str = "", pressed_at: int | None = None
    ) -> dict[str, Any]:
        """Dismiss a ringing alarm. `pressed_at` is when a screen that could not reach
        the server pressed it (#134): a screen rings an alarm by itself when the server
        is away (frontend core/alarms.js localRings), and a server that was away too
        has not rung that occurrence yet. Its Dismiss, sent once the server is back,
        must not be refused and the occurrence then rung late after it (the outage
        check caught exactly that): an occurrence that came due at or before the press
        and has not been dealt with is passed as dismissed."""
        alarm = self._alarm(alarm_id)
        if self._ring_of(alarm_id) is None:
            if pressed_at is not None and self._dismiss_unrung(alarm, int(pressed_at), caller):
                return self._refresh(force=True)
            raise AlarmError("That alarm is not ringing", status=409)
        if alarm.mirrored and caller != VoiceBridge.CALLER:
            self.voice.dismissed(alarm)
        self._end(alarm, "dismissed")
        log.info("alarm_dismissed", alarm_id=alarm_id, by=caller)
        self.effects.hook("alarm_dismissed", alarm.id, alarm.label, alarm.person)
        for listener in list(self._dismiss_listeners):
            try:
                listener(alarm)
            except Exception:  # noqa: BLE001 - a listener must not fail a dismissal
                log.exception("alarm_dismiss_listener_failed")
        return self._refresh(force=True)

    def _dismiss_unrung(self, alarm: Alarm, pressed_at: int, caller: str) -> bool:
        """Pass the occurrence a screen rang and dismissed while the server was away,
        if it has not been dealt with here yet. True when one was passed."""
        if not alarm.enabled or alarm.id not in self._anchors:
            return False
        now = self.now_ms()
        at = schedule.first_after(alarm, self._anchors[alarm.id], self._zone())
        # Due at or before the press, the press not from the future, and not so old
        # that the server would have logged it as missed rather than rung it.
        if at is None or at > min(pressed_at, now) or now - at > RING_TIMEOUT_MS:
            return False
        self._anchors[alarm.id] = at
        if alarm.one_off:
            alarm.enabled = False
        log.info("alarm_dismissed", alarm_id=alarm.id, by=caller, offline=True)
        self.effects.event(alarm.id, alarm.label, alarm.person, "dismissed")
        self.effects.hook("alarm_dismissed", alarm.id, alarm.label, alarm.person)
        for listener in list(self._dismiss_listeners):
            try:
                listener(alarm)
            except Exception:  # noqa: BLE001 - a listener must not fail a dismissal
                log.exception("alarm_dismiss_listener_failed")
        return True

    def _end(self, alarm: Alarm, state: str) -> None:
        self._ringing = [r for r in self._ringing if r["alarm_id"] != alarm.id]
        if hasattr(self.effects, "stop_speakers"):
            self.effects.stop_speakers(alarm.id)
        if hasattr(self.effects, "ring_over"):
            self.effects.ring_over(list(alarm.panels))
        if alarm.one_off:
            alarm.enabled = False
        self.effects.event(alarm.id, alarm.label, alarm.person, state)

    # --- the voice bridge's side (voice_bridge.py) ---------------------------------

    def find(self, alarm_id: str) -> Alarm | None:
        return self._alarms.get(alarm_id)

    def mirrored(self) -> list[Alarm]:
        return [a for a in self._alarms.values() if a.mirrored]

    def ring_of(self, alarm_id: str) -> dict[str, Any] | None:
        ring = self._ring_of(alarm_id)
        return dict(ring) if ring is not None else None

    def mirror_put(self, alarm: Alarm) -> bool:
        """Make or change a mirrored alarm; False if its panels or person are unknown.

        A new one, or one whose date or time moved, or one switched back on,
        counts from now, as an edit from a screen would.
        """
        try:
            self._check_refs(alarm)
        except AlarmError as exc:
            log.warning("voice_alarm_not_mirrored", alarm_id=alarm.id, error=str(exc))
            return False
        before = self._alarms.get(alarm.id)
        if before is not None and before.wire() == alarm.wire():
            return True
        if before is None and len(self._alarms) >= MAX_ALARMS:
            log.warning("voice_alarm_not_mirrored", alarm_id=alarm.id, error="too many alarms")
            return False
        self._alarms[alarm.id] = alarm
        moved = before is None or (alarm.date, alarm.time) != (before.date, before.time)
        if moved or (alarm.enabled and not before.enabled):
            self._anchors[alarm.id] = self.now_ms()
        log.info("voice_alarm_mirrored", alarm_id=alarm.id, date=alarm.date, time=alarm.time,
                 panels=alarm.panels, new=before is None)
        self._refresh()
        return True

    def mirror_remove(self, alarm_id: str) -> None:
        if alarm_id in self._alarms:
            del self._alarms[alarm_id]
            self._anchors.pop(alarm_id, None)
            self._ringing = [r for r in self._ringing if r["alarm_id"] != alarm_id]
            log.info("voice_alarm_unmirrored", alarm_id=alarm_id)
            self._refresh()

    def mirror_snooze(self, alarm_id: str, until_ms: int) -> None:
        """Home Assistant snoozed it (moved the helper on while it rang)."""
        alarm = self._alarms.get(alarm_id)
        ring = self._ring_of(alarm_id)
        if alarm is None or ring is None:
            return
        was = ring.get("snoozed_until")
        ring["snoozed_until"] = int(until_ms)
        if not was:
            log.info("alarm_snoozed", alarm_id=alarm_id, by=VoiceBridge.CALLER)
            self.effects.event(alarm.id, alarm.label, alarm.person, "snoozed")
        self._refresh()

    # --- the clock ---------------------------------------------------------------

    def tick(self) -> None:
        now = self.now_ms()
        zone = self._zone()
        self.voice.tick(now)
        presence = self.presence()
        self._run_ramps(now, zone, presence)
        for alarm in self._schedulable():
            self._fire_due(alarm, now, zone, presence)
        for ring in list(self._ringing):
            alarm = self._alarms[ring["alarm_id"]]
            snoozed = ring.get("snoozed_until")
            if snoozed and snoozed <= now:
                ring.update(snoozed_until=None, since=now)
                self._announce_ring(alarm, again=True)
            elif not snoozed and now - int(ring["since"]) >= RING_TIMEOUT_MS:
                self._end(alarm, "timed_out")
                log.info("alarm_timed_out", alarm_id=alarm.id)
            elif not snoozed:
                # Every tick: it is one dict write per panel in the scheduler.
                self.effects.keep_awake(list(ring["panels"]))
        self.sleep.tick()
        self._bedtime_sounds()
        self._refresh()

    def _fire_due(self, alarm: Alarm, now: int, zone: tzinfo, presence: dict) -> None:
        while alarm.enabled:
            at = schedule.first_after(alarm, self._anchors[alarm.id], zone)
            if at is None or at > now:
                return
            self._anchors[alarm.id] = at
            if now - at > RING_TIMEOUT_MS:
                # Came and went while the server was off: too late to wake anyone.
                log.warning("alarm_missed", alarm_id=alarm.id, at=schedule.iso(at, zone))
                if alarm.one_off:
                    alarm.enabled = False
                continue
            why = schedule.would_skip(alarm, presence)
            if why is not None:
                if why == "skip_next":
                    alarm.skip_next = False
                if alarm.one_off:
                    alarm.enabled = False
                log.info("alarm_skipped", alarm_id=alarm.id, reason=why)
                self.effects.event(alarm.id, alarm.label, alarm.person, "skipped")
                return
            self._ringing = [r for r in self._ringing if r["alarm_id"] != alarm.id]
            self._ringing.append({"alarm_id": alarm.id, "occurrence_at": at, "since": now,
                                  "snoozed_until": None, "panels": list(alarm.panels),
                                  "sound": alarm.sound_at(at)})
            self._announce_ring(alarm, again=False)
            self.effects.open_covers(alarm.wake.covers)
            if alarm.wake.covers and not alarm.wake.ramps:
                self.effects.hook("wake_routine_started", alarm.id, alarm.label, alarm.person)
            return

    def _announce_ring(self, alarm: Alarm, *, again: bool) -> None:
        log.info("alarm_ringing", alarm_id=alarm.id, label=alarm.label, after_snooze=again)
        self.effects.wake_screens(list(alarm.panels))
        if alarm.speakers and hasattr(self.effects, "ring_speakers"):
            ring = self._ring_of(alarm.id) or {}
            self.effects.ring_speakers(alarm.id, list(alarm.speakers),
                                       ring.get("sound") or alarm.sound,
                                       rise_seconds=alarm.rise_seconds, volume=alarm.volume)
        self.effects.hook("alarm_ringing", alarm.id, alarm.label, alarm.person)
        self.effects.event(alarm.id, alarm.label, alarm.person, "ringing")

    def _run_ramps(self, now: int, zone: tzinfo, presence: dict) -> None:
        wanted: set[tuple[str, int]] = set()
        rising: dict[tuple[str, int], tuple[int, list[str]]] = {}
        for alarm in self._schedulable():
            wake = alarm.wake
            screens = wake.screen_rises and bool(alarm.panels)
            if not wake.ramps and not screens:
                continue
            at = schedule.first_after(alarm, self._anchors[alarm.id], zone)
            start = (at or 0) - wake.lead_minutes * schedule.MINUTE_MS
            if at is None or now < start or now - at > RING_TIMEOUT_MS:
                continue
            if schedule.would_skip(alarm, presence) is not None:
                continue
            if wake.ramps:
                wanted.add((alarm.id, at))
                if not self.ramps.running(alarm.id, at) and now < at:
                    self.ramps.begin(alarm.id, at_ms=at, start_ms=start,
                                     brightness=wake.brightness,
                                     lights=wake.lights, now_ms=now)
                    self.effects.hook("wake_routine_started", alarm.id, alarm.label, alarm.person)
            if screens and now < at:
                rising[(alarm.id, at)] = (start, list(alarm.panels))
        self.ramps.keep_only(wanted)
        self.ramps.step(now)
        try:
            self._run_rises(now, rising)
        except Exception:  # noqa: BLE001 - a light; the alarm below must still ring
            log.exception("screen_rise_failed")

    def _run_rises(self, now: int, rising: dict[tuple[str, int], tuple[int, list[str]]]) -> None:
        """The screens' own rise (#85). Apart from `_run_ramps`, and guarded
        there: whatever goes wrong with a screen's light, the tick goes on to
        ring the alarm."""
        for (alarm_id, at), (start, panels) in rising.items():
            if not self.rises.running(alarm_id, at):
                self.rises.begin(alarm_id, at_ms=at, start_ms=start, panels=panels)
        self.rises.keep_only(set(rising), now)
        # A screen another alarm is ringing on stays at the ring's full level.
        ringing = {panel for ring in self._ringing if not ring.get("snoozed_until")
                   for panel in ring["panels"]}
        held = self.rises.step(now, leave=ringing)
        if held:
            # Every tick, as while it rings: one dict write per panel.
            self.effects.keep_awake(held)

    # --- the loop ------------------------------------------------------------------

    async def _watch(self) -> None:
        lights = {light for a in self._alarms.values() if a.enabled and a.wake.ramps
                  for light in a.wake.lights}
        await self.house.watch(lights, any_alarms=bool(self._alarms))
        await self.voice.watch()

    async def start_ticking(self) -> None:
        self.voice.start()
        try:
            self.sleep_entities.attach()
        except Exception:  # noqa: BLE001 - Home Assistant's select is a nicety
            log.exception("sleep_sound_entities_failed")
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        self.voice.stop()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        while True:
            try:
                await self._watch()
                self.tick()
            except Exception:  # noqa: BLE001 - a tick must not die
                log.exception("alarm_tick_failed")
            await asyncio.sleep(TICK_SECONDS)


def alarms_of(ctx) -> AlarmService:
    """The one service per context, made on first use (as cook/service.py)."""
    service = getattr(ctx, "_alarms", None)
    if service is None:
        service = AlarmService(ctx)
        ctx._alarms = service  # noqa: SLF001
    return service
