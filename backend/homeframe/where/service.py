"""Where is everyone, live: the model fed from Home Assistant and Frigate.

The decision is `where/model.py`'s; this is the wiring around it:

- **Built** from the admin's settings — each room's occupancy sensors, floor
  and cameras (`Room`), each person's devices (`Person.where`), the house's
  transition sensors and numbers (`WhereSettings`) — and rebuilt whenever
  any of them is saved, the rooms are re-synced from Home Assistant's areas,
  or Home Assistant reconnects.
- **Fed** from the state stream (`StateStore.listen`, holding interest in
  exactly the entities it reads), from Frigate's face recognition on the
  server's one broker connection (the same messages who's-looking reads),
  and from a 10-second tick, because a dwell runs out with nothing changing.
- **Told**: `sensor.homeframe_<person>_room` over MQTT discovery (state the
  room's name, `Away` or `Unknown`; attributes `room_id`, `confidence`,
  `reason`, `since`), the rules engine (`room_of`, the `person_in_room`
  condition), the API and the admin's "Where is everyone" page, which also
  reads the last day of every source from `Timeline`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from homeframe.core.logging import get_logger
from homeframe.frigate.faces import FaceSighting, parse
from homeframe.models.person import frigate_face_of, person_id_for
from homeframe.models.where import PersonWhere, WhereSettings
from homeframe.mqtt.discovery import PersonRoomTopics
from homeframe.where.model import (
    AWAY,
    NO_READING,
    PRESENCE_CLASSES,
    House,
    PersonSpec,
    Placement,
    RoomSpec,
    WhereModel,
)
from homeframe.where.timeline import Timeline

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

LISTENER_KEY = "frigate-where"
TICK_SECONDS = 10.0
# A changed reason with the same room and confidence is said at most this often.
PUBLISH_EVERY = 30.0
# A look scheduled for the end of a wait runs this long after it (seconds).
DUE_SLACK = 0.05


class WhereIsEveryone:
    def __init__(self, ctx: AppContext, *, clock: Callable[[], float] = time.time) -> None:
        self._ctx = ctx
        self._clock = clock
        self._settings = WhereSettings()
        self._model = WhereModel(House())
        self.timeline = Timeline()
        # person id -> (person entity, slug for Home Assistant, display name).
        self._people: dict[str, tuple[str, str, str]] = {}
        self._entities: frozenset[str] = frozenset()
        self._unlisten: Callable[[], None] | None = None
        self._tick: asyncio.Task | None = None
        self._refreshing: asyncio.Task | None = None
        self._again = False
        # The server's event loop, kept at start: the admin's save endpoints
        # run in FastAPI's thread pool, where there is no running loop, and
        # reload() from there did nothing (a saved room or person changed
        # nothing until a restart, 2026-10-31).
        self._loop: asyncio.AbstractEventLoop | None = None
        self._prefix = "frigate"
        # person id -> (state, attributes, when) last said to Home Assistant.
        self._published: dict[str, tuple[str, dict[str, Any], float]] = {}
        self._dirty: set[str] = set()
        # Slugs whose sensor was taken out of Home Assistant while publishing is off.
        self._retired: set[str] = set()
        # Told the ids of the people whose answer moved, as it moves (`listen`).
        self._listeners: list[Callable[[list[str]], None]] = []
        # The look scheduled for when a wait for a room to hold ends (`_arm`).
        self._due_timer: asyncio.TimerHandle | None = None
        self._due_at: float | None = None

    # --- wiring -------------------------------------------------------------

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self._unlisten is None:
            self._unlisten = self._ctx.states.listen(self._on_states)
        await self.refresh()
        if self._tick is None:
            self._tick = asyncio.get_running_loop().create_task(self._ticking())

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if self._tick is not None:
            self._tick.cancel()
            self._tick = None
        self._disarm()

    def listen(self, listener: Callable[[list[str]], None]) -> Callable[[], None]:
        """Call `listener` with the ids of the people whose answer just moved
        (music/follow.py acts on it rather than on its next look). It runs
        where the decision was made, so it must not block."""
        self._listeners.append(listener)

        def unlisten() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unlisten

    def attach(self, bridge: Any, prefix: str = "frigate") -> None:
        """Hear Frigate's faces on the bridge's broker connection."""
        self._prefix = prefix or "frigate"
        bridge.listen(
            LISTENER_KEY,
            [f"{self._prefix}/tracked_object_update", f"{self._prefix}/events"],
            self.on_message,
        )

    def reload(self) -> None:
        """Settings changed (a room, a person, the house's): rebuild soon.

        Callable from the event loop or from a worker thread (a sync endpoint)."""
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        loop = running or self._loop
        if loop is None or loop.is_closed():
            return  # not started: start() builds from the settings anyway
        if running is loop:
            self._schedule_refresh(loop)
        else:
            loop.call_soon_threadsafe(self._schedule_refresh, loop)

    def _schedule_refresh(self, loop: asyncio.AbstractEventLoop) -> None:
        # One rebuild at a time, never canceled half-way (it holds interest
        # in entities, counted): a change during one runs one more after it.
        self._again = True
        if self._refreshing is None or self._refreshing.done():
            self._refreshing = loop.create_task(self._guarded_refresh())

    async def _guarded_refresh(self) -> None:
        while self._again:
            self._again = False
            try:
                await self.refresh()
            except Exception:  # noqa: BLE001 - a bad setting must not stop the stream
                log.exception("where_refresh_failed")

    async def refresh(self) -> None:
        """Rebuild the house from the settings and seed it with what Home
        Assistant holds now."""
        settings = self._ctx.where_settings.get()
        self._settings = settings
        house, people = self.build(settings)
        self._model.reconfigure(house)
        gone = set(self._people) - set(people)
        self._people = people
        for person_id in gone:
            self.timeline.forget(f"{person_id}:")
            self._published.pop(person_id, None)
        wanted = frozenset(house.entities())
        states = self._ctx.states
        try:
            if wanted - self._entities:
                await states.acquire(wanted - self._entities, wait_timeout=1.0)
            if self._entities - wanted:
                await states.release(self._entities - wanted)
        except Exception as exc:  # noqa: BLE001 - no Home Assistant yet: the stream catches up
            log.debug("where_acquire_failed", error=str(exc))
        self._entities = wanted
        now = self._clock()
        for entity_id in wanted:
            state = states.get(entity_id)
            if state is not None:
                self._observe(entity_id, state, _seconds(state.get("last_changed")) or now)
        self._evaluate(now, force=True)
        self._retire(gone)
        log.info("where_built", people=len(people), rooms=len(house.rooms),
                 entities=len(wanted))

    def build(self, settings: WhereSettings) -> tuple[House, dict[str, tuple[str, str, str]]]:
        """The model's House from the admin's settings, and who is in it."""
        rooms = tuple(
            RoomSpec(
                id=room.id, name=room.name, floor=room.floor,
                occupancy=tuple(room.occupancy_sources), cameras=tuple(room.cameras),
                presence=tuple(e for e in room.occupancy_sources if self._presence_sensor(e)),
            )
            for room in self._ctx.panels.list_rooms()
        )
        specs: list[PersonSpec] = []
        people: dict[str, tuple[str, str, str]] = {}
        for entity_id, ha_name in self._household():
            record = self._ctx.people.get(person_id_for(entity_id))
            where = record.where if record is not None else PersonWhere()
            if not where.configured:
                continue
            person_id = person_id_for(entity_id)
            name = (record.display_name if record else "") or ha_name
            specs.append(PersonSpec(
                id=person_id, name=name, watch=where.watch, phone=where.phone,
                presence=where.presence or entity_id, sleep=where.sleep,
                sleep_states=tuple(where.sleep_states), bedroom=where.bedroom,
                faces=(frigate_face_of(entity_id, record),),
            ))
            people[person_id] = (entity_id, entity_id.split(".", 1)[-1], name)
        house = House(rooms=rooms, people=tuple(specs),
                      transition=tuple(settings.transition_sources), tuning=settings.tuning())
        return house, people

    def _presence_sensor(self, entity_id: str) -> bool:
        """Whether an occupancy source is a presence sensor (an mmWave radar, a
        camera's person occupancy), by its device class: the registry's, else
        its state's. Plain motion, or a class nobody says, is not."""
        found = None
        registry = getattr(self._ctx, "registry", None)
        if registry is not None:
            info = registry.snapshot.entities.get(entity_id)
            found = getattr(info, "device_class", None) if info is not None else None
        if not found:
            states = getattr(self._ctx, "states", None)
            state = states.get(entity_id) if states is not None else None
            found = ((state or {}).get("attributes") or {}).get("device_class")
        return str(found or "").casefold() in PRESENCE_CLASSES

    def _household(self) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        registry = getattr(self._ctx, "registry", None)
        if registry is not None:
            for entity_id, info in registry.snapshot.entities.items():
                if info.domain == "person" and not info.disabled:
                    found.append((entity_id, info.name or entity_id.split(".", 1)[-1]))
        if not found:
            # Before the registry has synced: whoever has a stored record.
            found = [(p.entity_id, p.display_name or p.entity_id.split(".", 1)[-1])
                     for p in self._ctx.people.list() if p.entity_id.startswith("person.")]
        return sorted(found)

    # --- what happened --------------------------------------------------------

    def _on_states(self, changes: dict[str, Any]) -> None:
        """From the HA read loop: must not block."""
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
        self._model.observe(entity_id, value, at, attributes)
        self._record_sources(entity_id, at)

    def on_message(self, topic: str, payload: str) -> None:
        """The bridge's callback, on the event loop."""
        sighting = parse(topic, payload, self._prefix)
        if sighting is not None:
            self.face(sighting)

    def face(self, sighting: FaceSighting) -> str | None:
        """One recognition: the person it placed, if any."""
        if sighting.source == "tracked_object_update" and (
            sighting.score < self._settings.face_min_score
        ):
            return None
        now = self._clock()
        person_id = self._model.face(sighting.name, sighting.camera, now)
        if person_id is None:
            return None
        seen = self._model.last_face(person_id)
        if seen is None or seen[2] != now:
            return None  # a camera in no room
        self.timeline.record(f"{person_id}:face", seen[0], now)
        self._evaluate(now)
        return person_id

    async def _ticking(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the next tick tries again
                log.exception("where_tick_failed")

    def tick(self) -> None:
        now = self._clock()
        for person_id in self._people:
            seen = self._model.last_face(person_id)
            if seen is not None and now - seen[2] > self._settings.face_seconds:
                self.timeline.record(f"{person_id}:face", None,
                                     seen[2] + self._settings.face_seconds)
        self._evaluate(now)
        for person_id in list(self._dirty):
            self._publish(person_id, force=True)

    # --- the decision, and saying it --------------------------------------------

    def _evaluate(self, now: float, force: bool = False) -> None:
        moved = set(self._model.evaluate(now))
        for person_id in self._people:
            placement = self._model.placement(person_id)
            if self.timeline.record(f"{person_id}:room", placement.room, now):
                log.info("where_moved", person=person_id, room=placement.room,
                         confidence=placement.confidence, reason=placement.reason)
            if person_id in moved or force:
                self._publish(person_id, force=force)
        if moved:
            for listener in list(self._listeners):
                try:
                    listener(sorted(moved))
                except Exception:  # noqa: BLE001 - a listener must not stop the deciding
                    log.exception("where_listener_failed")
        self._arm(now)

    # --- looking again the moment a wait ends -------------------------------------

    def next_look(self, now: float) -> float | None:
        """Seconds until a room somebody is waiting to be moved to will have
        held long enough; None when nobody is waiting. Without this the move
        was only seen at the next tick, up to `TICK_SECONDS` late."""
        due = self._model.next_due(now)
        return None if due is None else max(0.0, due - now)

    def _arm(self, now: float) -> None:
        loop = self._loop
        wait = self.next_look(now)
        if loop is None or loop.is_closed():
            return
        due = None if wait is None else now + wait
        if due == self._due_at:
            return
        self._due_at = due
        # Decisions are also made off the loop (the state stream's callback).
        loop.call_soon_threadsafe(self._set_timer, wait)

    def _set_timer(self, wait: float | None) -> None:
        if self._due_timer is not None:
            self._due_timer.cancel()
            self._due_timer = None
        if wait is not None and self._loop is not None and self._unlisten is not None:
            # A little past the moment, so the dwell reads as met.
            self._due_timer = self._loop.call_later(wait + DUE_SLACK, self._due)

    def _disarm(self) -> None:
        if self._due_timer is not None:
            self._due_timer.cancel()
        self._due_timer = None
        self._due_at = None

    def _due(self) -> None:
        self._due_timer = None
        self._due_at = None
        try:
            self._evaluate(self._clock())
        except Exception:  # noqa: BLE001 - the tick looks again
            log.exception("where_due_failed")

    def _publish(self, person_id: str, force: bool = False) -> None:
        if person_id not in self._people:
            self._dirty.discard(person_id)
            return
        if not self._settings.publish:
            self._dirty.discard(person_id)
            return
        entity_id, slug, name = self._people[person_id]
        placement = self._model.placement(person_id)
        if placement.room is None and not self._model.heard(person_id):
            # Started before Home Assistant's states came in: keep the room
            # Home Assistant already holds rather than blink "Unknown".
            self._dirty.discard(person_id)
            return
        state = self.room_name(placement.room)
        attributes = {
            "room_id": placement.room,
            "confidence": placement.confidence,
            "reason": placement.reason,
            "since": _iso(placement.since),
            "candidate": placement.candidate,
            "person": entity_id,
        }
        now = self._clock()
        last = self._published.get(person_id)
        if last is not None and last[0] == state and last[1] == attributes:
            self._dirty.discard(person_id)
            return
        if (
            not force and last is not None and last[0] == state
            and last[1].get("confidence") == attributes["confidence"]
            and now - last[2] < PUBLISH_EVERY
        ):
            self._dirty.add(person_id)  # only the reason moved: said on a tick
            return
        self._dirty.discard(person_id)
        self._published[person_id] = (state, attributes, now)
        self._ctx.mqtt.publish_person_room(slug, name, state, attributes)

    def _retire(self, gone: set[str]) -> None:
        """Take sensors out of Home Assistant: a person no longer placed, or
        everyone while publishing is off (once, not on every rebuild)."""
        live = {slug for _e, slug, _n in self._people.values()}
        for person_id in gone:
            slug = person_id.removeprefix("person_")
            if slug not in live:
                self._ctx.mqtt.retire_person_room(slug)
        if self._settings.publish:
            self._retired.clear()
            return
        for person_id, (_entity, slug, _name) in self._people.items():
            self._published.pop(person_id, None)
            if slug not in self._retired:
                self._retired.add(slug)
                self._ctx.mqtt.retire_person_room(slug)

    def _record_sources(self, entity_id: str, at: float) -> None:
        house = self._model.house
        for person in house.people:
            for source, entity in (("watch", person.watch), ("phone", person.phone),
                                   ("sleep", person.sleep), ("presence", person.presence)):
                if entity != entity_id:
                    continue
                value = self._model.state_of(entity_id)
                if source in ("watch", "phone"):
                    # The room, or the area name with a "?" when it is no
                    # room here (so the page shows a mapping that is missing).
                    room = self._model.area_room(entity_id)
                    value = room or (None if value is None or value.casefold() in NO_READING
                                     else f"?{value}")
                self.timeline.record(f"{person.id}:{source}", value, at)
        for room in house.rooms:
            if entity_id in room.occupancy:
                occupied = self._model.occupied(room.id, at)
                self.timeline.record(f"room:{room.id}", None if occupied is None
                                     else ("on" if occupied else "off"), at)
        if entity_id in house.transition:
            age = self._model.transition_age(at)
            self.timeline.record("transition", "on" if age == 0.0 else "off", at)

    # --- reads ------------------------------------------------------------------

    def room_name(self, room: str | None) -> str:
        if room == AWAY:
            return "Away"
        spec = self._model.house.room(room)
        return spec.name if spec else "Unknown"

    def room_of(self, person_entity: str) -> str | None:
        """The room id a `person.*` is in, `away`, or None (not placed)."""
        return self._model.placement(person_id_for(person_entity)).room

    def placement(self, person_entity: str) -> Placement:
        return self._model.placement(person_id_for(person_entity))

    def placement_of(self, person_id: str) -> Placement:
        """As `placement`, by the person's id (`person_alex`)."""
        return self._model.placement(person_id)

    def there_since(self, person_id: str) -> float | None:
        """Since when the person has been in the room they are placed in
        (where/model.py `there_since`)."""
        return self._model.there_since(person_id)

    def room_signals(self) -> list[tuple[str, str, bool]]:
        """Each placed person: their id, their name, and whether a watch or a
        phone says which room they are in (home/away alone is not a room)."""
        return [
            (spec.id, self._people.get(spec.id, (spec.id, spec.id, spec.name))[2],
             bool(spec.watch or spec.phone))
            for spec in self._model.house.people
        ]

    def bedrooms(self) -> set[str]:
        """The rooms that are somebody's bedroom."""
        return {spec.bedroom for spec in self._model.house.people if spec.bedroom}

    def snapshot(self) -> dict[str, Any]:
        """Everything the admin's page shows, now."""
        now = self._clock()
        house = self._model.house
        people = []
        for spec in house.people:
            entity_id, slug, name = self._people.get(spec.id, (spec.id, spec.id, spec.name))
            placement = self._model.placement(spec.id)
            seen = self._model.last_face(spec.id)
            people.append({
                "id": spec.id,
                "entity_id": entity_id,
                "name": name,
                "sensor": PersonRoomTopics(slug).entity_id,
                "room": placement.room,
                "room_name": self.room_name(placement.room),
                "confidence": placement.confidence,
                "reason": placement.reason,
                "since": placement.since,
                "candidate": placement.candidate,
                "sources": {
                    source: {"entity_id": entity, "state": self._model.state_of(entity),
                             "room": self.timeline.current(f"{spec.id}:{source}")}
                    for source, entity in (("watch", spec.watch), ("phone", spec.phone),
                                           ("presence", spec.presence), ("sleep", spec.sleep))
                    if entity
                },
                "face": ({"room": seen[0], "camera": seen[1], "age": round(now - seen[2])}
                         if seen else None),
            })
        rooms = [{
            "id": room.id, "name": room.name, "floor": room.floor,
            "cameras": list(room.cameras), "occupancy": list(room.occupancy),
            "presence": list(room.presence),
            "occupied": self._model.occupied(room.id, now),
        } for room in house.rooms]
        age = self._model.transition_age(now)
        return {
            "now": now,
            "people": people,
            "rooms": rooms,
            "transition": {"entities": list(house.transition),
                           "age": None if age is None else round(age)},
            "publishing": self._settings.publish
            and bool(getattr(self._ctx.mqtt, "connected", False)),
        }

    def lanes(self, hours: float = 24.0) -> dict[str, Any]:
        """The timeline from `hours` ago: every lane, keyed as recorded
        (`<person>:room|watch|phone|face|sleep|presence`, `room:<id>`,
        `transition`)."""
        now = self._clock()
        since = now - max(0.1, min(hours, 24.0)) * 3600
        return {
            "start": since,
            "end": now,
            "lanes": {lane: [[at, value] for at, value in self.timeline.lane(lane, since)]
                      for lane in self.timeline.lanes()},
        }


def _seconds(value: Any) -> float | None:
    """HA's last_changed: epoch seconds on the compressed stream, ISO elsewhere."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            return None
    return None


def _iso(at: float | None) -> str | None:
    if at is None:
        return None
    return datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds")
