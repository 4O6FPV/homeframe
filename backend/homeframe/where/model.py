"""Where is everyone — the decision, as a pure function of what was heard.

Which room a person is in is answered from sources that disagree, each
wrong in its own way:

- **The watch's (or phone's) Bluetooth area** (Bermuda): knows *who*, but
  not reliably *where* — through a floor or a wall the nearest receiver is
  often the wrong room, and it flips between neighbors for minutes.
- **A room's occupancy sensors** (mmWave radar, a camera's person
  occupancy): reliable *where*, but not *who*.
- **A recognized face** on a camera in a room: who *and* where, but only
  while they face the camera.
- **Asleep or in bed**: the bedroom, beyond argument.
- **Home or away**.

Picking whichever source spoke last (the template this replaces) makes the
answer bounce with every source taking its turn. So the sources have
different jobs here: the face, sleep and presence settle it outright; the
watch (the phone when the watch has nothing) *proposes* a room, and the
proposal is taken only once the room's own sensors agree someone is there
and it has held for a dwell. A move to another floor wants somebody on the
stairs lately, or a much longer dwell, because a floor is what Bluetooth
gets wrong most.

Per person, on every input and on a tick:

1. Not home: away.
2. Asleep or in bed: their bedroom.
3. A face recognized within `face_seconds` on a camera in room R: R.
4. Otherwise the candidate is the watch's room (the phone's when the watch
   is unavailable).
5. Move to the candidate once it has held for `dwell_seconds` and the room's
   occupancy shows someone (a room without sensors: `dwell_unsensed_seconds`);
   a candidate held for `override_seconds` wins even with its sensors quiet,
   as long as the current room's are quiet too (a person sitting still in a
   corner the radar does not see must not be pinned to the last room). The
   dwell starts no earlier than a face or the bed letting go, or the watch
   that disagreed all through a face sighting would win the moment it ended
   — the sources taking turns again.
   A room with a presence sensor (mmWave radar, a camera's person
   occupancy: not plain motion) waits only `presence_dwell_seconds`, when
   that sensor saw somebody *arrive* (on after `quiet_seconds` of quiet)
   around when the watch moved: the radar says somebody walked in, the
   watch says who. Neighboring rooms cannot trade the person this way: the
   room just left was not quiet, so going back to it is never an arrival
   and waits the full dwell.
6. To another floor, evidence that somebody changed floors around when the
   watch moved: a transition (stairs) sensor within `transition_seconds`, the
   candidate room coming to life (a sensor quiet for `quiet_seconds` turning
   on, within `arrival_seconds`), or the current room empty for
   `empty_seconds`. Without any, `floor_dwell_seconds`.

Nothing here reads a clock, Home Assistant or a store: `observe` and `face`
are told what happened and when, `evaluate(now)` decides. The live service
(`where/service.py`) and the offline replay (`scripts/where-replay.py`) run
this same code.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

ON_STATES = frozenset({"on", "home", "detected", "occupied", "true"})
OFF_STATES = frozenset({"off", "not_home", "away", "false", "clear"})
NOT_REPORTING = frozenset({"", "unknown", "unavailable"})
# What an area sensor says when it has no room.
NO_READING = NOT_REPORTING | {"none", "not_home", "away"}
DEFAULT_SLEEP_STATES = ("in_bed", "asleep")

AWAY = "away"
# The device classes of a presence sensor (mmWave radar, a camera's person
# occupancy): what earns a room the shorter dwell. Motion is not one.
PRESENCE_CLASSES = frozenset({"occupancy", "presence"})

HIGH = "high"
MEDIUM = "medium"
LOW = "low"


@dataclass(frozen=True)
class Tuning:
    """The few numbers the decision is made with (seconds). The defaults are
    the replay's (docs/WHERE-IS-EVERYONE.md)."""

    face_seconds: float = 120.0
    dwell_seconds: float = 30.0
    dwell_unsensed_seconds: float = 120.0
    floor_dwell_seconds: float = 300.0
    transition_seconds: float = 120.0
    # A room coming to life (one of its sensors, quiet for `quiet_seconds`,
    # seeing someone) this close before the watch moved there, or any time
    # since, is somebody arriving; the room the person is in left empty for
    # `empty_seconds` is somebody gone. Either is as good as the stairs for a
    # floor change. The quiet is what keeps a chattering camera, which drops
    # out for a second while somebody sits still, from arriving all day.
    arrival_seconds: float = 60.0
    quiet_seconds: float = 60.0
    empty_seconds: float = 60.0
    override_seconds: float = 600.0
    # The dwell for a room whose presence sensor saw somebody arrive (step 5).
    presence_dwell_seconds: float = 8.0


@dataclass(frozen=True)
class RoomSpec:
    id: str
    name: str
    # Rooms on one floor share a value; None is "no floor", which never
    # makes a move a floor change.
    floor: str | None = None
    occupancy: tuple[str, ...] = ()
    # Frigate cameras that look into this room.
    cameras: tuple[str, ...] = ()
    # Which of `occupancy` are presence sensors (mmWave radar, a camera's
    # person occupancy), not plain motion: they make the shorter dwell.
    presence: tuple[str, ...] = ()


@dataclass(frozen=True)
class PersonSpec:
    id: str
    name: str
    watch: str | None = None
    phone: str | None = None
    presence: str | None = None
    sleep: str | None = None
    sleep_states: tuple[str, ...] = DEFAULT_SLEEP_STATES
    bedroom: str | None = None
    # Frigate face-library names, case-folded.
    faces: tuple[str, ...] = ()


@dataclass(frozen=True)
class House:
    rooms: tuple[RoomSpec, ...] = ()
    people: tuple[PersonSpec, ...] = ()
    # Entities whose "on" means somebody is between floors (a stairs camera's
    # person occupancy, a stairs motion sensor).
    transition: tuple[str, ...] = ()
    tuning: Tuning = field(default_factory=Tuning)

    def room(self, room_id: str | None) -> RoomSpec | None:
        return next((r for r in self.rooms if r.id == room_id), None) if room_id else None

    def entities(self) -> set[str]:
        """Every Home Assistant entity the decision reads."""
        found: set[str] = set(self.transition)
        for room in self.rooms:
            found |= set(room.occupancy)
        for person in self.people:
            found |= {e for e in (person.watch, person.phone, person.presence, person.sleep) if e}
        return found


@dataclass(frozen=True)
class Placement:
    """A person's answer: a room id, `AWAY`, or None (not known yet)."""

    room: str | None = None
    confidence: str = LOW
    reason: str = "Nothing heard yet"
    since: float | None = None
    # What the watch or phone proposes, and since when (the debug view's).
    candidate: str | None = None
    # Waiting for the proposed room to hold: when it will have (where/service.py
    # looks again then rather than at its next tick). None: nothing to wait for.
    due: float | None = None
    # The room's presence sensor sees someone (music/follow.py waits less).
    sensed: bool = False


@dataclass
class _Reading:
    state: str
    since: float
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Face:
    room: str
    camera: str
    at: float


class WhereModel:
    def __init__(self, house: House) -> None:
        self._house = house
        self._readings: dict[str, _Reading] = {}
        self._faces: dict[str, _Face] = {}
        self._transition_seen: float | None = None
        # room -> since when its sensors have all said no one (absent while
        # someone is there), and when it last came to life after a quiet.
        self._empty_since: dict[str, float] = {}
        self._arrived_at: dict[str, float] = {}
        # room -> when one of its presence sensors last came to life after a quiet.
        self._presence_arrived_at: dict[str, float] = {}
        self._rooms_of = _rooms_of(house)
        self._presence_of = _presence_of(house)
        # person -> when their sleep entity last left a sleep state.
        self._woke: dict[str, float] = {}
        self._placements: dict[str, Placement] = {p.id: Placement() for p in house.people}
        self._room_by_camera = _cameras(house)
        self._room_by_name = _room_names(house)

    # --- configuration ------------------------------------------------------

    @property
    def house(self) -> House:
        return self._house

    def reconfigure(self, house: House) -> None:
        """New settings: what was heard is kept, people no longer here go."""
        self._house = house
        self._room_by_camera = _cameras(house)
        self._room_by_name = _room_names(house)
        self._rooms_of = _rooms_of(house)
        self._presence_of = _presence_of(house)
        self._placements = {
            p.id: self._placements.get(p.id, Placement()) for p in house.people
        }
        rooms = {r.id for r in house.rooms}
        for person_id, placement in list(self._placements.items()):
            if placement.room not in (None, AWAY) and placement.room not in rooms:
                self._placements[person_id] = Placement()

    # --- what happened --------------------------------------------------------

    def observe(
        self, entity_id: str, state: str | None, at: float,
        attributes: dict[str, Any] | None = None,
    ) -> None:
        """An entity's state (None: it went away). A repeat of the same state
        keeps its first time, which is what a dwell is measured from."""
        value = "unavailable" if state is None else str(state)
        held = self._readings.get(entity_id)
        if held is None or held.state != value:
            self._readings[entity_id] = _Reading(value, at, dict(attributes or {}))
            rooms = self._rooms_of.get(entity_id, ())
            if (
                rooms and held is not None and value.casefold() in ON_STATES
                and held.state.casefold() in OFF_STATES
                and at - held.since >= self._house.tuning.quiet_seconds
            ):
                for room_id in rooms:
                    self._arrived_at[room_id] = at
                for room_id in self._presence_of.get(entity_id, ()):
                    self._presence_arrived_at[room_id] = at
            for room_id in rooms:
                self._room_changed(room_id, at)
            if held is not None:
                for person in self._house.people:
                    asleep = {s.casefold() for s in person.sleep_states}
                    if person.sleep == entity_id and held.state.casefold() in asleep and (
                        value.casefold() not in asleep
                    ):
                        self._woke[person.id] = at
        elif attributes:
            held.attributes = dict(attributes)
        if entity_id in self._house.transition and value.casefold() in ON_STATES:
            self._transition_seen = at

    def _room_changed(self, room_id: str, at: float) -> None:
        """Keep when the room's sensors all went quiet (`empty_for`)."""
        occupied = self.occupied(room_id, at)
        if occupied is True:
            self._empty_since.pop(room_id, None)
        elif occupied is False:
            self._empty_since.setdefault(room_id, at)
        else:
            self._empty_since.pop(room_id, None)

    def face(self, name: str, camera: str, at: float) -> str | None:
        """Frigate put `name` to a face on `camera`. The person it is, if any."""
        room = self._room_by_camera.get(camera)
        wanted = name.strip().casefold()
        for person in self._house.people:
            if wanted in person.faces:
                if room is not None:
                    self._faces[person.id] = _Face(room, camera, at)
                return person.id
        return None

    def room_for_area(
        self, state: str | None, attributes: dict[str, Any] | None = None
    ) -> str | None:
        """The room a Bluetooth area sensor's state names, or None."""
        if state is None or state.strip().casefold() in NO_READING:
            return None
        area_id = (attributes or {}).get("area_id")
        if isinstance(area_id, str) and self._house.room(area_id) is not None:
            return area_id
        return self._room_by_name.get(state.strip().casefold())

    # --- reads ------------------------------------------------------------------

    def placement(self, person_id: str) -> Placement:
        return self._placements.get(person_id, Placement())

    def there_since(self, person_id: str) -> float | None:
        """Since when the person has been in the room they are placed in: from
        when their watch or phone first said that room, when it is the one
        saying it; else from when they were placed there. (The placement's
        own `since` is later by the dwell the decision waited.)"""
        placement = self.placement(person_id)
        person = next((p for p in self._house.people if p.id == person_id), None)
        if person is None or placement.room in (None, AWAY):
            return placement.since
        room, _source, since = self._candidate(person)
        if room == placement.room and placement.since is not None and since <= placement.since:
            return since
        return placement.since

    def placements(self) -> dict[str, Placement]:
        return dict(self._placements)

    def last_face(self, person_id: str) -> tuple[str, str, float] | None:
        """(room, camera, when) of the person's last recognized face."""
        seen = self._faces.get(person_id)
        return (seen.room, seen.camera, seen.at) if seen else None

    def occupied(self, room_id: str, now: float) -> bool | None:
        """Whether the room's sensors see someone; None when it has none that
        are reporting."""
        room = self._house.room(room_id)
        if room is None:
            return None
        known = False
        for entity_id in room.occupancy:
            reading = self._readings.get(entity_id)
            if reading is None:
                continue
            value = reading.state.casefold()
            if value in ON_STATES:
                return True
            if value in OFF_STATES:
                known = True
        return False if known else None

    def arrived(self, room_id: str, since: float) -> bool:
        """Whether the room came to life after a quiet at or after `since`."""
        return self._arrived_at.get(room_id, float("-inf")) >= since

    def presence_sees(self, room_id: str) -> bool:
        """Whether one of the room's presence sensors sees someone now."""
        room = self._house.room(room_id)
        if room is None:
            return False
        for entity_id in room.presence:
            reading = self._readings.get(entity_id)
            if reading is not None and reading.state.casefold() in ON_STATES:
                return True
        return False

    def presence_arrived(self, room_id: str, since: float) -> bool:
        """Whether a presence sensor of the room saw somebody arrive (on
        after a quiet) at or after `since`."""
        return self._presence_arrived_at.get(room_id, float("-inf")) >= since

    def empty_for(self, room_id: str, now: float) -> float | None:
        """Seconds the room's sensors have all said no one; None when someone
        is there or it has no sensors reporting."""
        since = self._empty_since.get(room_id)
        if since is None or self.occupied(room_id, now) is not False:
            return None
        return now - since

    def area_room(self, entity_id: str | None) -> str | None:
        """The room an area sensor (the watch's, the phone's) names now."""
        reading = self._readings.get(entity_id) if entity_id else None
        return self.room_for_area(reading.state, reading.attributes) if reading else None

    def heard(self, person_id: str) -> bool:
        """Whether any of the person's own inputs has said anything yet. Until
        one has, their answer is only "nothing heard" (a restart, before Home
        Assistant's states are in), not news."""
        person = next((p for p in self._house.people if p.id == person_id), None)
        if person is None:
            return False
        own = (person.presence, person.watch, person.phone, person.sleep)
        return person_id in self._faces or any(e in self._readings for e in own if e)

    def state_of(self, entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        reading = self._readings.get(entity_id)
        return reading.state if reading else None

    def transition_age(self, now: float) -> float | None:
        """Seconds since a transition sensor last said someone; 0 while it does."""
        for entity_id in self._house.transition:
            reading = self._readings.get(entity_id)
            if reading is not None and reading.state.casefold() in ON_STATES:
                return 0.0
        return None if self._transition_seen is None else max(0.0, now - self._transition_seen)

    # --- the decision -------------------------------------------------------------

    def next_due(self, now: float) -> float | None:
        """When the soonest wait for a room to hold ends, if any still lies ahead."""
        ahead = [p.due for p in self._placements.values() if p.due is not None and p.due > now]
        return min(ahead) if ahead else None

    def evaluate(self, now: float) -> list[str]:
        """Decide everyone afresh; the ids whose answer (room, confidence or
        reason) moved."""
        moved = []
        for person in self._house.people:
            before = self._placements.get(person.id, Placement())
            after = self._decide(person, before, now)
            if (after.room, after.confidence, after.reason) != (
                before.room, before.confidence, before.reason
            ) or after.candidate != before.candidate:
                if after.room != before.room:
                    after = replace(after, since=now)
                else:
                    after = replace(after, since=before.since)
                self._placements[person.id] = after
                moved.append(person.id)
        return moved

    def _decide(self, person: PersonSpec, current: Placement, now: float) -> Placement:
        tuning = self._house.tuning
        names = self._names()

        # 1. Home or away.
        presence = self.state_of(person.presence)
        reporting = presence is not None and presence.casefold() not in NOT_REPORTING
        if reporting and presence.casefold() not in ON_STATES:
            # Off, `not_home`, or a person entity in another zone.
            return Placement(AWAY, HIGH, "Not home")
        if current.room == AWAY and person.presence and not reporting:
            # A presence sensor dropping out (Home Assistant restarting) is
            # not somebody coming home.
            return Placement(AWAY, MEDIUM, "Not home (presence not reporting)")

        # 2. Asleep or in bed.
        sleep = self.state_of(person.sleep)
        bedroom = person.bedroom if self._house.room(person.bedroom) else None
        if bedroom and sleep is not None and sleep.casefold() in {
            s.casefold() for s in person.sleep_states
        }:
            return Placement(bedroom, HIGH, f"{sleep.replace('_', ' ').capitalize()}: "
                             f"in {names.get(bedroom, bedroom)}")

        # 3. A face, lately.
        seen = self._faces.get(person.id)
        fresh = seen is not None and now - seen.at <= tuning.face_seconds
        if seen is not None and fresh and self._house.room(seen.room):
            return Placement(seen.room, HIGH,
                             f"Face recognized on the {seen.camera} camera",
                             candidate=self._candidate(person)[0])

        # 4. The watch's room, else the phone's. Its dwell starts no earlier
        # than the face or the bed letting go: a watch that disagreed all
        # through a face sighting has not been "held" — that is the sources
        # taking turns, which is what this exists to stop.
        candidate, source, since = self._candidate(person)
        moved_at = since
        if seen is not None:
            since = max(since, seen.at + tuning.face_seconds)
        since = max(since, self._woke.get(person.id, since))
        here = current.room if current.room != AWAY else None
        if candidate is None:
            if here is None:
                return Placement(None, LOW, "No watch or phone reading")
            return Placement(here, LOW, "No watch or phone reading: staying put")
        what = f"{source} says {names.get(candidate, candidate)}"
        if here is None:
            # Nothing to stay in (just home, or just started): take it.
            here = candidate

        occupied = self.occupied(candidate, now)
        sensed = self.presence_sees(candidate)
        if candidate == here:
            if occupied is True:
                return Placement(here, HIGH, f"{what}, and someone is there", candidate=candidate,
                                 sensed=sensed)
            if occupied is None:
                return Placement(here, MEDIUM, f"{what} (no sensors there)", candidate=candidate)
            return Placement(here, MEDIUM, f"{what}, its sensors see no one",
                             candidate=candidate)

        # 5 and 6. A different room: move only on evidence.
        held = now - since
        here_name = names.get(here, here)
        cross_floor = self._floors_differ(here, candidate)
        floor_evidence = ""
        if cross_floor:
            # Judged around when the watch moved, not now: the walk up the
            # stairs comes before the dwell that follows it.
            stairs = self.transition_age(now)
            empty = self.empty_for(here, now)
            if stairs is not None and now - stairs >= moved_at - tuning.transition_seconds:
                floor_evidence = "someone on the stairs"
            elif self.arrived(candidate, moved_at - tuning.arrival_seconds):
                floor_evidence = "someone arrived there"
            elif empty is not None and empty >= tuning.empty_seconds:
                floor_evidence = f"{here_name} is empty"
        dwell = tuning.dwell_seconds if occupied is not None else tuning.dwell_unsensed_seconds
        if cross_floor and not floor_evidence:
            dwell = max(dwell, tuning.floor_dwell_seconds)
        # Its presence sensor saw somebody walk in around when the watch moved
        # there: the shorter dwell. (An arrival is floor evidence as well.)
        arrival = sensed and self.presence_arrived(candidate, moved_at - tuning.arrival_seconds)
        if arrival:
            dwell = min(dwell, tuning.presence_dwell_seconds)
        here_occupied = self.occupied(here, now)
        if held >= dwell and occupied is not False:
            why = "someone is there" if occupied else "no sensors there"
            if arrival:
                why = "its presence sensor saw someone arrive"
            if cross_floor:
                why += f", {floor_evidence or 'held long enough'}"
            return Placement(candidate, MEDIUM if occupied is None else HIGH,
                             f"{what}, {why}", candidate=candidate, sensed=sensed)
        if held >= tuning.override_seconds and here_occupied is not True:
            return Placement(candidate, LOW, f"{what} for a long while, and {here_name} "
                             "is empty", candidate=candidate)
        due = None
        if occupied is False:
            # Its own sensor seeing someone is an event, and decides then.
            wait = "its sensors see no one"
        elif cross_floor and not floor_evidence:
            wait = "another floor and no one on the stairs"
            due = since + dwell
        else:
            wait = "waiting for it to hold"
            due = since + dwell
        return Placement(here, LOW, f"{what}, staying in {here_name}: {wait}",
                         candidate=candidate, due=due)

    def _candidate(self, person: PersonSpec) -> tuple[str | None, str, float]:
        """(room, which device, since when it has said so)."""
        for entity_id, source in ((person.watch, "Watch"), (person.phone, "Phone")):
            if not entity_id:
                continue
            reading = self._readings.get(entity_id)
            if reading is None:
                continue
            room = self.room_for_area(reading.state, reading.attributes)
            if room is not None:
                return room, source, reading.since
        return None, "", 0.0

    def _floors_differ(self, a: str, b: str) -> bool:
        ra, rb = self._house.room(a), self._house.room(b)
        if ra is None or rb is None or ra.floor is None or rb.floor is None:
            return False
        return ra.floor != rb.floor

    def _names(self) -> dict[str, str]:
        return {r.id: r.name for r in self._house.rooms}


def _cameras(house: House) -> dict[str, str]:
    return {camera: room.id for room in house.rooms for camera in room.cameras}


def _rooms_of(house: House) -> dict[str, tuple[str, ...]]:
    found: dict[str, list[str]] = {}
    for room in house.rooms:
        for entity_id in room.occupancy:
            found.setdefault(entity_id, []).append(room.id)
    return {entity_id: tuple(rooms) for entity_id, rooms in found.items()}


def _presence_of(house: House) -> dict[str, tuple[str, ...]]:
    found: dict[str, list[str]] = {}
    for room in house.rooms:
        for entity_id in room.presence:
            if entity_id in room.occupancy:
                found.setdefault(entity_id, []).append(room.id)
    return {entity_id: tuple(rooms) for entity_id, rooms in found.items()}


def _room_names(house: House) -> dict[str, str]:
    found: dict[str, str] = {}
    for room in house.rooms:
        for name in (room.id, room.name):
            found.setdefault(name.strip().casefold(), room.id)
    return found
