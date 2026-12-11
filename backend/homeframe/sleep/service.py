"""Bedroom presence and the sleep guess, live (sleep/model.py decides).

The wiring:

- **Settings** in this package's own store (`sleep` collection, one record):
  each room's `RoomSleepConfig` and each tablet's `PanelPresence` (counting
  on or off, and its frame rate). The tablet hears its setting as `presence`
  in its agent config and every heartbeat reply (api/agent.py).
- **The tablet's counts** arrive in its agent report (`presence`), kept in
  memory per panel with when they came, and published as
  `sensor.homeframe_<panel>_people` / `_dogs` ("unknown" once two minutes
  old). A touch in a report is a touch on that room's screen.
- **Home Assistant**: the rooms' entities, held through the state store
  (`acquire`) and heard on its stream.
- **Frigate**: a person (`new` event) on a room's leave camera, on the
  server's one broker connection (`<frigate prefix>/events`).
- **Where is everyone** (where/service.py): read on every tick; everyone
  placed in a room moving to another occupied room (or away) is leaving.
- **Alarms** (alarms/service.py): a dismissed alarm on a room's screen.
- A 10-second tick, because "quiet for ten minutes" ends with nothing
  changing.

Out: `binary_sensor.homeframe_<room>_occupied` and
`sensor.homeframe_<room>_sleep` (sleep/publish.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime, tzinfo
from typing import Any

from homeframe.alarms import schedule
from homeframe.core.errors import Invalid, NotFound
from homeframe.core.logging import get_logger
from homeframe.sleep import publish
from homeframe.sleep.config import PanelPresence, RoomSleepConfig
from homeframe.sleep.model import RoomModel, Tuning
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

COLLECTION = "sleep"
RECORD_ID = "sleep"
SCHEMA_VERSION = 1
TICK_SECONDS = 10.0
LISTENER_KEY = "sleep-leave"


def _iso(at: float | None) -> str | None:
    if at is None:
        return None
    return datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds")


def parse_person_event(topic: str, payload: str | bytes, prefix: str) -> str | None:
    """The camera of a Frigate `events` message that is a person appearing
    (a `new` event, not a false positive), or None."""
    if topic != f"{prefix}/events":
        return None
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("type") != "new":
        return None
    after = data.get("after")
    if not isinstance(after, dict) or after.get("label") != "person":
        return None
    if after.get("false_positive"):
        return None
    camera = after.get("camera")
    return camera if isinstance(camera, str) and camera else None


class SleepService:
    def __init__(
        self,
        ctx,
        collection: JsonCollection | None = None,
        *,
        clock: Callable[[], float] = time.time,
        zone: Callable[[], tzinfo] = schedule.house_zone,
        tuning: Tuning | None = None,
    ) -> None:
        self._ctx = ctx
        self._col = collection if collection is not None else ctx.store.collection(
            COLLECTION, current_version=SCHEMA_VERSION
        )
        self._clock = clock
        self._zone = zone
        self._tuning = tuning or Tuning()
        record = self._read()
        self._rooms: dict[str, RoomSleepConfig] = {}
        for room_id, raw in (record.get("rooms") or {}).items():
            try:
                self._rooms[room_id] = RoomSleepConfig.model_validate(raw)
            except ValueError as exc:
                log.error("sleep_room_invalid", room=room_id, error=str(exc)[:200])
        self._panels: dict[str, PanelPresence] = {}
        for panel_id, raw in (record.get("panels") or {}).items():
            try:
                self._panels[panel_id] = PanelPresence.model_validate(raw)
            except ValueError as exc:
                log.error("sleep_panel_invalid", panel=panel_id, error=str(exc)[:200])
        self._models: dict[str, RoomModel] = {}
        # panel id -> the last `presence` it reported, and when it came.
        self._counts: dict[str, dict[str, Any]] = {}
        # panel id -> why its counting rests (`presence_paused`), and when it said so.
        self._paused: dict[str, tuple[str, float]] = {}
        # publish key -> what was last sent.
        self._sent: dict[str, tuple] = {}
        # room id -> people (person entity) where/ placed in it last tick.
        self._placed: dict[str, set[str]] = {}
        self._entities: frozenset[str] = frozenset()
        self._unlisten: Callable[[], None] | None = None
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._prefix = "frigate"
        self._rebuild()

    # --- storage ---------------------------------------------------------------

    def _read(self) -> dict[str, Any]:
        try:
            return self._col.get(RECORD_ID)
        except RecordNotFound:
            return {}
        except StorageError as exc:
            log.error("sleep_record_unreadable", error=str(exc))
            return {}

    def _save(self) -> None:
        self._col.put(RECORD_ID, {
            "rooms": {k: v.model_dump(mode="json") for k, v in self._rooms.items()},
            "panels": {k: v.model_dump(mode="json") for k, v in self._panels.items()},
        })

    # --- per-panel counting ------------------------------------------------------

    def panel_presence(self, panel_id: str) -> PanelPresence:
        return self._panels.get(panel_id) or PanelPresence()

    def agent_block(self, panel) -> dict[str, Any]:
        """`presence` for a tablet's agent config and heartbeat reply."""
        return self.panel_presence(panel.id).model_dump(mode="json")

    def set_panel_presence(
        self, panel_id: str, sent: dict[str, Any], *, actor: str = "admin", request: Any = None,
    ) -> dict[str, Any]:
        panel = self._ctx.panels.get(panel_id)
        if panel is None:
            raise NotFound("Panel not found")
        if panel.platform != "android":
            raise Invalid("Only a tablet running the Homeframe app counts people")
        merged = self.panel_presence(panel_id).model_dump(mode="json")
        merged.update({k: v for k, v in sent.items() if k in ("enabled", "fps") and v is not None})
        try:
            settings = PanelPresence.model_validate(merged)
        except ValueError as exc:
            raise Invalid(str(exc).splitlines()[0]) from exc
        self._panels[panel_id] = settings
        self._save()
        self._ctx.audit.record(actor=actor, action="panel.android.presence", target=panel_id,
                               request=request, detail=settings.model_dump(mode="json"))
        log.info("tablet_presence_set", panel=panel_id, enabled=settings.enabled,
                 fps=settings.fps)
        self._ctx.directives.send(panel_id, {"type": "agent_config"})
        if not settings.enabled:
            self._counts.pop(panel_id, None)
            self._paused.pop(panel_id, None)
        self._publish_counts()
        return self.panel_view(panel_id)

    def panel_view(self, panel_id: str) -> dict[str, Any]:
        now = self._clock()
        seen = self._counts.get(panel_id)
        fresh = seen is not None and now - seen["received"] <= self._tuning.tablet_stale_seconds
        paused = self._paused.get(panel_id)
        return {
            **self.panel_presence(panel_id).model_dump(mode="json"),
            "last": ({**{k: seen[k] for k in ("people", "dogs", "light", "fps")},
                      "age": round(now - seen["received"]), "fresh": fresh} if seen else None),
            # Resting ("dark"): the counts are unknown. Only while the tablet keeps saying so.
            "paused": (paused[0] if paused and now - paused[1] <= self._tuning.tablet_stale_seconds
                       else None),
            "sensors": {what: publish.CountTopics(panel_id, what, "x").entity
                        for what in ("people", "dogs")},
        }

    def on_report(
        self, panel, presence: dict[str, Any] | None, *, touched: bool = False,
        paused: str | None = None,
    ) -> None:
        """An agent report: its `presence` (the contract), whether it was touched, and
        `presence_paused` (counting on but resting, e.g. in the dark)."""
        now = self._clock()
        if touched:
            for model in self._models.values():
                if panel.id in model.config.panel_ids:
                    model.touched(now)
        if presence is None and paused and self.panel_presence(panel.id).enabled:
            # Resting is unknown, never "nobody here": the counts are dropped (the
            # sensors read unknown) and the room's model forgets this tablet, as it
            # would a stale one, at once rather than after two minutes.
            already = panel.id in self._paused and panel.id not in self._counts
            self._paused[panel.id] = (paused, now)
            if already:
                return  # every heartbeat while paused: nothing new
            log.info("tablet_presence_paused", panel=panel.id, reason=paused)
            self._counts.pop(panel.id, None)
            for model in self._models.values():
                model.forget_tablet(panel.id)
            self._publish_counts()
            self._evaluate(now)
            return
        if presence is not None:
            self._paused.pop(panel.id, None)
        if presence is None or not self.panel_presence(panel.id).enabled:
            if touched:
                self._evaluate(now)
            return
        people = int(presence.get("people") or 0)
        dogs = int(presence.get("dogs") or 0)
        light = presence.get("light")
        self._counts[panel.id] = {
            "people": people, "dogs": dogs, "light": light, "fps": presence.get("fps"),
            "at": presence.get("at"), "received": now,
        }
        for model in self._models.values():
            if panel.id in model.config.panel_ids:
                model.tablet(panel.id, people, dogs, light, now)
        self._publish_counts()
        self._evaluate(now)

    def unpaused(self, panel_id: str) -> None:
        """A report with neither counts nor a pause: the tablet is not resting now."""
        self._paused.pop(panel_id, None)

    def _publish_counts(self) -> None:
        mqtt = getattr(self._ctx, "mqtt", None)
        if mqtt is None or not hasattr(mqtt, "publish_retained"):
            return
        from homeframe.mqtt.bridge import AGENT_VERSION

        now = self._clock()
        live: set[str] = set()
        for panel_id, settings in self._panels.items():
            panel = self._ctx.panels.get(panel_id)
            if panel is None or not settings.enabled:
                continue
            seen = self._counts.get(panel_id)
            fresh = seen is not None and now - seen["received"] <= self._tuning.tablet_stale_seconds
            name = panel.name or panel_id
            for what in ("people", "dogs"):
                key = f"presence:{panel_id}:{what}"
                live.add(key)
                count = seen[what] if fresh else None
                if self._sent.get(key) == (name, count):
                    continue
                self._sent[key] = (name, count)
                mqtt.publish_retained(key, lambda prefix, p=panel_id, n=name, w=what, c=count: (
                    publish.count_messages(prefix, panel=p, name=n, what=w, count=c,
                                           version=AGENT_VERSION)
                ))
        for gone in [k for k in self._sent if k.startswith("presence:") and k not in live]:
            del self._sent[gone]
            _, panel_id, what = gone.split(":", 2)
            mqtt.retire_retained(gone, lambda prefix, p=panel_id, w=what: [
                (publish.CountTopics(p, w, prefix).discovery, "")
            ])

    # --- per-room config ----------------------------------------------------------

    def rooms(self) -> dict[str, RoomSleepConfig]:
        return dict(self._rooms)

    def room_config(self, room_id: str) -> RoomSleepConfig | None:
        return self._rooms.get(room_id)

    def set_room_config(
        self, room_id: str, config: RoomSleepConfig, *, actor: str = "admin", request: Any = None,
    ) -> dict[str, Any]:
        if self._ctx.panels.get_room(room_id) is None:
            raise NotFound("Room not found")
        self._rooms[room_id] = config
        self._save()
        self._ctx.audit.record(actor=actor, action="sleep.room", target=room_id, request=request,
                               detail={"enabled": config.enabled})
        self.reload()
        return self.room_view(room_id)

    def delete_room_config(
        self, room_id: str, *, actor: str = "admin", request: Any = None,
    ) -> None:
        if self._rooms.pop(room_id, None) is None:
            raise NotFound("That room has no sleep settings")
        self._save()
        self._ctx.audit.record(actor=actor, action="sleep.room.delete", target=room_id,
                               request=request)
        self.reload()

    def room_view(self, room_id: str) -> dict[str, Any]:
        config = self._rooms.get(room_id)
        model = self._models.get(room_id)
        topics = publish.RoomTopics(room_id, "x")
        return {
            "room_id": room_id,
            "config": config.model_dump(mode="json") if config else None,
            "leave_cameras": sorted(self._leave_cameras(room_id)) if config else [],
            "occupancy": ({"occupied": model.occupancy.occupied, "reason": model.occupancy.reason,
                           "since": _iso(model.occupancy.since)} if model else None),
            "sleep": ({"state": model.sleep.state, "reasons": list(model.sleep.reasons),
                       "since": _iso(model.sleep.since), "confidence": model.sleep.confidence}
                      if model else None),
            "sensors": {"occupied": topics.occupied_entity, "sleep": topics.sleep_entity},
        }

    def sleep_state(self, room_id: str) -> str | None:
        """A room's sleep state (`empty`, `awake`, `in_bed`, `asleep`); None
        for a room without sleep settings."""
        model = self._models.get(room_id)
        return model.sleep.state if model else None

    def _leave_cameras(self, room_id: str) -> set[str]:
        config = self._rooms.get(room_id)
        if config is None:
            return set()
        if config.leave_cameras:
            return set(config.leave_cameras)
        own: set[str] = set()
        others: set[str] = set()
        for room in self._ctx.panels.list_rooms():
            (own if room.id == room_id else others).update(room.cameras)
        return others - own

    def _rebuild(self) -> None:
        live = {k: v for k, v in self._rooms.items() if v.enabled}
        for room_id in [r for r in self._models if r not in live]:
            del self._models[room_id]
        for room_id, config in live.items():
            model = self._models.get(room_id)
            if model is None:
                self._models[room_id] = RoomModel(room_id, config, self._tuning)
            else:
                model.reconfigure(config)

    # --- running ---------------------------------------------------------------------

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        states = getattr(self._ctx, "states", None)
        if states is not None and self._unlisten is None:
            self._unlisten = states.listen(self._on_states)
        self.attach()
        with contextlib.suppress(Exception):
            from homeframe.alarms.service import alarms_of

            alarms_of(self._ctx).on_dismiss(self.alarm_dismissed)
        await self.refresh()
        if self._task is None:
            self._task = self._loop.create_task(self._ticking())

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def attach(self) -> None:
        """Hear Frigate's events on the bridge's broker connection."""
        mqtt = getattr(self._ctx, "mqtt", None)
        if mqtt is None or not hasattr(mqtt, "listen"):
            return
        try:
            connection = self._ctx.mqtt_config.get()
        except Exception:  # noqa: BLE001 - no broker configured
            connection = None
        self._prefix = (getattr(connection, "frigate_prefix", None) or "frigate")
        mqtt.listen(LISTENER_KEY, [f"{self._prefix}/events"], self.on_message)

    def reload(self) -> None:
        """Settings changed: rebuild soon, from the loop or a worker thread."""
        self._rebuild()
        self._retire_rooms()
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            loop.create_task(self._guarded_refresh())
        else:
            loop.call_soon_threadsafe(lambda: loop.create_task(self._guarded_refresh()))

    async def _guarded_refresh(self) -> None:
        try:
            await self.refresh()
        except Exception:  # noqa: BLE001 - a bad setting must not stop the service
            log.exception("sleep_refresh_failed")

    async def refresh(self) -> None:
        """Hold the rooms' entities and seed the models with what HA holds now."""
        self._rebuild()
        wanted = frozenset(e for m in self._models.values() for e in m.config.entities())
        states = getattr(self._ctx, "states", None)
        if states is not None:
            try:
                if wanted - self._entities:
                    await states.acquire(wanted - self._entities, wait_timeout=1.0)
                if self._entities - wanted:
                    await states.release(self._entities - wanted)
            except Exception as exc:  # noqa: BLE001 - no HA yet: the stream catches up
                log.debug("sleep_acquire_failed", error=str(exc))
            self._entities = wanted
            now = self._clock()
            for entity_id in wanted:
                state = states.get(entity_id)
                if state is not None:
                    self._observe(entity_id, state, now)
        self.tick()

    def _on_states(self, changes: dict[str, Any]) -> None:
        relevant = [e for e in changes if e in self._entities]
        if not relevant:
            return
        now = self._clock()
        for entity_id in relevant:
            self._observe(entity_id, changes[entity_id], now)
        self._evaluate(now)

    def _observe(self, entity_id: str, state: dict[str, Any] | None, at: float) -> None:
        value = None if state is None else state.get("state")
        attributes = (state or {}).get("attributes") or None
        for model in self._models.values():
            if entity_id in model.config.entities():
                model.observe(entity_id, value, at, attributes)

    def on_message(self, topic: str, payload: str) -> None:
        camera = parse_person_event(topic, payload, self._prefix)
        if camera is None:
            return
        now = self._clock()
        heard = False
        for room_id, model in self._models.items():
            if camera in self._leave_cameras(room_id):
                model.left(camera, now)
                heard = True
        if heard:
            self._evaluate(now)

    def alarm_dismissed(self, alarm) -> None:
        """alarms/service.py: an alarm was dismissed (on whichever screen)."""
        now = self._clock()
        panels = set(getattr(alarm, "panels", None) or [])
        for model in self._models.values():
            if panels & set(model.config.panel_ids):
                model.alarm_dismissed(now)
        self._evaluate(now)

    async def _ticking(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the next tick tries again
                log.exception("sleep_tick_failed")

    def tick(self) -> None:
        now = self._clock()
        self._watch_where(now)
        self._publish_counts()
        self._evaluate(now, force=True)

    def _watch_where(self, now: float) -> None:
        """Everyone where/ placed in a room moved to another occupied room, or away."""
        where = getattr(self._ctx, "where", None)
        if where is None or not self._models:
            return
        try:
            snapshot = where.snapshot()
        except Exception:  # noqa: BLE001 - where/ not built yet
            return
        occupied = {r["id"]: r.get("occupied") for r in snapshot.get("rooms") or []}
        rooms_of = {p["entity_id"]: (p.get("room"), p.get("room_name")) for p in
                    snapshot.get("people") or []}
        for room_id, model in self._models.items():
            here = {e for e, (room, _n) in rooms_of.items() if room == room_id}
            before = self._placed.get(room_id, set())
            self._placed[room_id] = here
            # Only a count where/ can stand behind: with nobody known anywhere, it says nothing.
            model.placed(len(here) if rooms_of else None, now)
            if here or not before:
                continue
            gone = [rooms_of.get(e, (None, None)) for e in before]
            went = [(room, name) for room, name in gone
                    if room == "away" or (room is not None and occupied.get(room) is True)]
            if went and len(went) == len(gone):
                where_to = "away" if went[0][0] == "away" else f"to {went[0][1]}"
                model.moved_away(f"Moved {where_to} (where is everyone)", now)

    # --- deciding and saying ---------------------------------------------------------

    def _minute(self, now: float) -> int:
        local = datetime.fromtimestamp(now, self._zone())
        return local.hour * 60 + local.minute

    def _evaluate(self, now: float, force: bool = False) -> None:
        minute = self._minute(now)
        for room_id, model in self._models.items():
            moved = model.evaluate(now, minute)
            if moved:
                log.info("sleep_room", room=room_id, occupied=model.occupancy.occupied,
                         sleep=model.sleep.state, reason=model.occupancy.reason)
            if moved or force:
                self._publish_room(room_id, model)
        self._retire_rooms()

    def _publish_room(self, room_id: str, model: RoomModel) -> None:
        mqtt = getattr(self._ctx, "mqtt", None)
        if mqtt is None or not hasattr(mqtt, "publish_retained"):
            return
        from homeframe.mqtt.bridge import AGENT_VERSION

        room = self._ctx.panels.get_room(room_id)
        name = room.name if room is not None else room_id
        occ = model.occupancy
        sleep = model.sleep
        occupied_attributes = {"reason": occ.reason, "since": _iso(occ.since)}
        sleep_attributes = {"reasons": list(sleep.reasons), "since": _iso(sleep.since),
                            "confidence": sleep.confidence}
        key = f"sleep:{room_id}"
        sent = (name, occ.occupied, json.dumps(occupied_attributes), sleep.state,
                json.dumps(sleep_attributes))
        if self._sent.get(key) == sent:
            return
        self._sent[key] = sent
        mqtt.publish_retained(key, lambda prefix: publish.room_messages(
            prefix, room=room_id, name=name, occupied=occ.occupied,
            occupied_attributes=occupied_attributes, sleep=sleep.state,
            sleep_attributes=sleep_attributes, version=AGENT_VERSION,
        ))

    def _retire_rooms(self) -> None:
        mqtt = getattr(self._ctx, "mqtt", None)
        if mqtt is None or not hasattr(mqtt, "retire_retained"):
            return
        for key in [k for k in self._sent if k.startswith("sleep:")]:
            room_id = key.split(":", 1)[1]
            if room_id not in self._models:
                del self._sent[key]
                mqtt.retire_retained(key, lambda prefix, r=room_id: (
                    publish.retire_room_messages(prefix, room=r)
                ))

    def snapshot(self) -> dict[str, Any]:
        return {
            "rooms": [self.room_view(room_id) for room_id in sorted(self._rooms)],
            "panels": {panel_id: self.panel_view(panel_id) for panel_id in sorted(self._panels)},
        }


def sleep_of(ctx) -> SleepService:
    """The one service per context, made on first use (as alarms_of)."""
    service = getattr(ctx, "_sleep", None)
    if service is None:
        service = SleepService(ctx)
        ctx._sleep = service  # noqa: SLF001
    return service
