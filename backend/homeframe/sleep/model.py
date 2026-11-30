"""Is anyone in this room, and are they asleep — the decision, as pure code.

One `RoomModel` per room with a sleep/presence config (sleep/config.py). It
is told what happened and when (`observe`, `tablet`, `touched`, `left`,
`moved_away`, `alarm_dismissed`) and decides on `evaluate(now, minute)`;
nothing here reads a clock, Home Assistant or a store, so the tests drive it
with a fake clock and synthetic timelines (tests/unit/test_sleep_model.py).

**Sticky occupancy.** A bedroom's sensors go quiet exactly when someone is
in it: the radar loses a still sleeper within minutes, the tablet's camera
sees nothing in the dark. So the room is occupied on positive evidence and
stays occupied until there is evidence of leaving, never because evidence
stopped:

- *Occupied* when the radar (`occupancy_entities`, `bed_entities`,
  `presence_entities`) says someone, or a tablet in the room (fresh, at most
  `tablet_stale_seconds` old) counts people > 0. Dogs are counted apart and
  are never evidence of a person.
- *Held* while every sensor is quiet, in the dark or not.
- *Cleared*, while no in-room evidence is current, by:
  1. a person on a `leave_cameras` Frigate camera (a `new` event) from
     `leave_grace_seconds` before the room's last evidence to
     `leave_window_seconds` after it — somebody walking out, not the
     partner on the sofa three hours later;
  2. the person-room model (where/) moving everyone placed here to another
     occupied room, or away, after the last evidence;
  3. the radar's presence off for `presence_quiet_seconds` while the room is
     lit (a light on, illuminance above `dark_lux`, or a tablet's frame
     brighter than `tablet_light`): a lit room with nobody on the radar is
     empty, where a dark one may hold a sleeper.
- *Cleared even against the radar* by a tablet that has seen 0 people with
  the room lit for `tablet_empty_seconds` while it sees a dog: the radar is
  the dog. The radar readings that were on then are ignored until they go
  off and on again (a dog asleep on the bed must not re-occupy the room in
  the dark). With no dog seen, a radar still on is someone out of the
  camera's view, and the room stays occupied.

**The sleep guess** (`empty | awake | in_bed | asleep`):

- `empty`: not occupied.
- `in_bed`: occupied, in the night window, dark (no light on, illuminance
  and the tablet's frame below their thresholds), and the bed zone sees
  someone or a phone is charging. After someone got out of bed, a charging
  phone alone does not put them back: the bed zone has to see them again
  (a phone left on the nightstand during a bathroom trip).
- `asleep`: `in_bed` with no movement (a target faster than `still_mps`) and
  no touch on a room's screen for `asleep_after_seconds`.
- Once in bed or asleep it holds past the window's end and through the
  radar losing a still sleeper; it ends (to `awake`) on a light on, someone
  in the room outside the bed zone (out of bed), the bed zone empty with no
  room presence sensor to say otherwise, or an alarm on a room's screen
  dismissed (awake for `alarm_awake_seconds` whatever the lights). A touch
  on a room's screen takes `asleep` back to `in_bed`.
- `awake` otherwise.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from homeframe.sleep.config import RoomSleepConfig

ON_STATES = frozenset({"on", "home", "detected", "occupied", "true"})
OFF_STATES = frozenset({"off", "not_home", "clear", "false", "not_detected"})
CHARGING_STATES = frozenset({"charging", "full"})

EMPTY = "empty"
AWAKE = "awake"
IN_BED = "in_bed"
ASLEEP = "asleep"

HIGH = "high"
MEDIUM = "medium"
LOW = "low"

# Speed units Home Assistant may show a radar target's speed in, to m/s.
# No unit is read as m/s.
_TO_MPS = {
    "m/s": 1.0, "mph": 0.44704, "km/h": 1 / 3.6, "kph": 1 / 3.6, "ft/s": 0.3048,
    "in/s": 0.0254, "cm/s": 0.01, "mm/s": 0.001, "kn": 0.514444,
}


@dataclass(frozen=True)
class Tuning:
    """The numbers the decision is made with (seconds unless named)."""

    # A tablet's count older than this is not heard (and its sensors say unknown).
    tablet_stale_seconds: float = 120.0
    # A leave camera's person this long before the room's last evidence
    # still counts (the radar's own off delay), and this long after it.
    leave_grace_seconds: float = 30.0
    leave_window_seconds: float = 180.0
    # The radar quiet this long in a lit room: empty.
    presence_quiet_seconds: float = 600.0
    # Where-is-everyone placing nobody here this long, in daylight or a lit room, clears
    # an occupancy nobody was seen leaving: the radar's fan-driven phantom by the
    # window held the bedroom "occupied" all afternoon with the house empty (2026-11-02).
    unplaced_seconds: float = 600.0
    # A tablet seeing nobody in a lit room this long (with a dog): empty.
    tablet_empty_seconds: float = 300.0
    # A tablet frame's mean luma above this is a lit room.
    tablet_light: float = 0.25
    # In bed and still this long: asleep.
    asleep_after_seconds: float = 1200.0
    # A radar target faster than this is someone moving (m/s).
    still_mps: float = 0.2
    # Someone in the room outside the bed zone is out of bed when they move
    # (a target faster than `still_mps` this recently) or stay there this
    # long: the bed zone and the room going quiet one after the other, as a
    # radar losing a still sleeper does, is neither.
    moving_seconds: float = 30.0
    out_of_bed_seconds: float = 20.0
    # Every bed pressure sensor off this long, from in bed: out of bed. Longer
    # before 05:00 (a trip to the bathroom is not getting up).
    pressure_left_seconds: float = 180.0
    pressure_left_night_seconds: float = 600.0
    # A touch on a room's screen this recent: not asleep.
    touch_quiet_seconds: float = 600.0
    # Awake this long after an alarm on a room's screen was dismissed.
    alarm_awake_seconds: float = 2700.0


@dataclass(frozen=True)
class Occupancy:
    occupied: bool = False
    reason: str = "Nothing heard yet"
    since: float | None = None
    # How the last clear was decided: "leave" (somebody seen going) or
    # "quiet" (a lit room quiet, a tablet seeing nobody), for confidence.
    cleared_by: str | None = None


@dataclass(frozen=True)
class Sleep:
    state: str = EMPTY
    reasons: tuple[str, ...] = ("Nothing heard yet",)
    since: float | None = None
    confidence: str = LOW


@dataclass
class _Reading:
    state: str
    since: float
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Tablet:
    people: int
    dogs: int
    light: float | None
    at: float
    # Since when it has seen nobody in a lit room (None: it has not).
    nobody_lit_since: float | None = None


def in_window(minute: int, start: int, end: int) -> bool:
    """Whether minute-of-day `minute` is in [start, end), wrapping midnight."""
    if start == end:
        return True
    if start < end:
        return start <= minute < end
    return minute >= start or minute < end


def speed_mps(state: str, attributes: dict[str, Any] | None) -> float | None:
    try:
        value = abs(float(state))
    except (TypeError, ValueError):
        return None
    unit = str((attributes or {}).get("unit_of_measurement") or "m/s").strip().casefold()
    return value * _TO_MPS.get(unit, 1.0)


class RoomModel:
    def __init__(self, room_id: str, config: RoomSleepConfig, tuning: Tuning | None = None) -> None:
        self.room_id = room_id
        self._config = config
        self._tuning = tuning or Tuning()
        self._readings: dict[str, _Reading] = {}
        self._tablets: dict[str, _Tablet] = {}
        self._leaves: deque[tuple[float, str]] = deque(maxlen=32)
        self._moved: tuple[float, str] | None = None
        # Since when where/ has placed nobody in this room (None: somebody is, or unknown).
        self._unplaced_since: float | None = None
        self._placed_known = False
        self._minute: int | None = None
        self._last_evidence: float | None = None
        self._veto_at: float | None = None
        self._lit_since: float | None = None
        self._last_movement: float | None = None
        self._last_touch: float | None = None
        self._alarm_at: float | None = None
        self._in_bed_since: float | None = None
        self._out_of_bed: bool = False
        self._outside_bed_since: float | None = None
        self.occupancy = Occupancy()
        self.sleep = Sleep()

    # --- configuration --------------------------------------------------------

    @property
    def config(self) -> RoomSleepConfig:
        return self._config

    @property
    def tuning(self) -> Tuning:
        return self._tuning

    def reconfigure(self, config: RoomSleepConfig) -> None:
        self._config = config
        wanted = config.entities()
        for entity_id in [e for e in self._readings if e not in wanted]:
            del self._readings[entity_id]
        for panel_id in [p for p in self._tablets if p not in config.panel_ids]:
            del self._tablets[panel_id]

    # --- what happened --------------------------------------------------------

    def _evidence_entities(self) -> set[str]:
        c = self._config
        return {*c.occupancy_entities, *c.bed_entities, *c.presence_entities,
                *c.pressure_entities}

    def observe(
        self, entity_id: str, state: str | None, at: float,
        attributes: dict[str, Any] | None = None,
    ) -> None:
        """An entity's state (None: gone). A repeat keeps its first time."""
        value = "unavailable" if state is None else str(state)
        held = self._readings.get(entity_id)
        if held is None or held.state != value:
            if (
                held is not None and entity_id in self._evidence_entities()
                and held.state.casefold() in ON_STATES
                and value.casefold() not in ON_STATES
            ):
                # The evidence lasted until now.
                self._last_evidence = max(self._last_evidence or at, at)
            self._readings[entity_id] = _Reading(value, at, dict(attributes or {}))
        elif attributes:
            held.attributes = dict(attributes)
        if entity_id in self._config.movement_entities:
            speed = speed_mps(value, attributes or (held.attributes if held else None))
            if speed is not None and speed > self._tuning.still_mps:
                self._last_movement = at

    def tablet(
        self, panel_id: str, people: int, dogs: int, light: float | None, at: float,
    ) -> None:
        """A tablet in the room counted `people` and `dogs` (the contract)."""
        before = self._tablets.get(panel_id)
        lit = light is not None and light > self._tuning.tablet_light
        nobody_lit = None
        if people <= 0 and lit:
            fresh = before is not None and at - before.at <= self._tuning.tablet_stale_seconds
            nobody_lit = before.nobody_lit_since if fresh and before.nobody_lit_since else at
        if people > 0 or (before is not None and before.people > 0):
            self._last_evidence = max(self._last_evidence or at, at)
        self._tablets[panel_id] = _Tablet(max(0, people), max(0, dogs), light, at, nobody_lit)

    def forget_tablet(self, panel_id: str) -> None:
        """A tablet's counting rests (the dark): what it last counted is unknown now,
        as if it had gone stale. Unknown is not empty: nothing here clears the room."""
        self._tablets.pop(panel_id, None)

    def touched(self, at: float) -> None:
        """Someone touched one of the room's screens."""
        self._last_touch = at

    def left(self, camera: str, at: float) -> None:
        """A person appeared on a camera outside the room."""
        self._leaves.append((at, camera))

    def moved_away(self, reason: str, at: float) -> None:
        """The person-room model moved everyone placed here elsewhere."""
        self._moved = (at, reason)

    def placed(self, count: int | None, at: float) -> None:
        """How many people where/ places in this room now (None: it cannot say)."""
        self._placed_known = count is not None
        if count == 0:
            if self._unplaced_since is None:
                self._unplaced_since = at
        else:
            self._unplaced_since = None

    def alarm_dismissed(self, at: float) -> None:
        self._alarm_at = at

    # --- reads ------------------------------------------------------------------

    def state_of(self, entity_id: str) -> str | None:
        reading = self._readings.get(entity_id)
        return reading.state if reading else None

    def _on(self, entities: list[str] | set[str], *, after: float | None = None) -> list[str]:
        found = []
        for entity_id in entities:
            reading = self._readings.get(entity_id)
            if reading is None or reading.state.casefold() not in ON_STATES:
                continue
            if after is not None and reading.since <= after:
                continue
            found.append(entity_id)
        return found

    def _all_off(self, entities: list[str]) -> tuple[bool, float | None]:
        """(every one reports off, since when the last went off)."""
        latest = None
        for entity_id in entities:
            reading = self._readings.get(entity_id)
            if reading is None or reading.state.casefold() not in OFF_STATES:
                return False, None
            latest = reading.since if latest is None else max(latest, reading.since)
        return bool(entities), latest

    def fresh_tablets(self, now: float) -> dict[str, _Tablet]:
        limit = self._tuning.tablet_stale_seconds
        return {p: t for p, t in self._tablets.items()
                if p in self._config.panel_ids and now - t.at <= limit}

    def lit(self, now: float) -> tuple[bool, str | None]:
        """(the room is lit, why)."""
        if self._on(self._config.light_entities):
            return True, "Lights on"
        for entity_id in self._config.illuminance_entities:
            reading = self._readings.get(entity_id)
            try:
                lux = float(reading.state) if reading else None
            except ValueError:
                lux = None
            if lux is not None and lux > self._config.dark_lux:
                return True, "Room is bright"
        for tablet in self.fresh_tablets(now).values():
            if tablet.light is not None and tablet.light > self._tuning.tablet_light:
                return True, "Tablet sees light"
        return False, None

    def _dark_known(self) -> bool:
        c = self._config
        return bool(c.light_entities or c.illuminance_entities)

    # --- the decision -------------------------------------------------------------

    def evaluate(self, now: float, minute: int) -> bool:
        """Decide afresh at `now` (`minute`: house minute of the day). True when
        the occupancy or the sleep guess moved (state, reasons or confidence)."""
        before = (self.occupancy, self.sleep)
        lit, _why = self.lit(now)
        if lit and self._lit_since is None:
            on = [self._readings[e].since for e in self._on(self._config.light_entities)]
            self._lit_since = min([*on, now])
        elif not lit:
            self._lit_since = None
        if self._config.movement_entities:
            for entity_id in self._config.movement_entities:
                reading = self._readings.get(entity_id)
                if reading is None:
                    continue
                speed = speed_mps(reading.state, reading.attributes)
                if speed is not None and speed > self._tuning.still_mps:
                    self._last_movement = now
        self._minute = minute
        self._decide_occupancy(now)
        self._decide_sleep(now, minute, lit)
        return (self.occupancy, self.sleep) != before

    def _charging(self) -> bool:
        return any(
            (self.state_of(e) or "").strip().casefold() in CHARGING_STATES
            for e in self._config.charging_entities
        )

    def radar_trusted(self, now: float) -> bool:
        """Whether the radar may be believed on its own: always, unless something
        that fools it (`interference_entities`, the ceiling fan) is on; then only when
        something else agrees someone is here."""
        if not self._on(self._config.interference_entities):
            return True
        people = sum(t.people for t in self.fresh_tablets(now).values())
        placed = self._unplaced_since is None and self._placed_known
        return people > 0 or self._charging() or placed

    def _decide_occupancy(self, now: float) -> None:
        tuning = self._tuning
        current = self.occupancy
        tablets = self.fresh_tablets(now)
        people = sum(t.people for t in tablets.values())
        sensors = self._on(self._evidence_entities(), after=self._veto_at)
        if sensors and not self.radar_trusted(now):
            # The fan fools the radar, not a pressure strip.
            sensors = [e for e in sensors if e in self._config.pressure_entities]
        evidence: list[str] = []
        if people > 0:
            evidence.append(f"Tablet sees {people} {'person' if people == 1 else 'people'}")
            self._veto_at = None
        if sensors:
            evidence.append("Bed pressure" if set(sensors) <= set(self._config.pressure_entities)
                            else "Radar sees someone")
        if evidence:
            self._last_evidence = now
        nobody = [
            t for t in tablets.values()
            if t.nobody_lit_since is not None
            and now - t.nobody_lit_since >= tuning.tablet_empty_seconds
        ]
        dogs = sum(t.dogs for t in tablets.values())

        if people == 0 and nobody and (dogs > 0 or not sensors):
            if current.occupied or sensors:
                why = ("Tablet sees only the dogs in the light" if dogs > 0
                       else "Tablet sees nobody in the light")
                self._veto_at = now
                self.occupancy = Occupancy(False, why, now if current.occupied else current.since,
                                           "quiet")
            return

        if not current.occupied:
            if evidence:
                self.occupancy = Occupancy(True, evidence[0], now)
            return

        if evidence:
            if current.reason != evidence[0]:
                self.occupancy = Occupancy(True, evidence[0], current.since)
            return

        since = current.since or now
        last = self._last_evidence if self._last_evidence is not None else since
        for at, camera in reversed(self._leaves):
            if at >= since and last - tuning.leave_grace_seconds <= at <= (
                last + tuning.leave_window_seconds
            ):
                self.occupancy = Occupancy(False, f"Seen leaving on the {camera} camera", now,
                                           "leave")
                return
        if self._moved is not None:
            at, reason = self._moved
            if at >= since and at >= last - tuning.leave_grace_seconds:
                self.occupancy = Occupancy(False, reason, now, "leave")
                return
        quiet_entities = self._config.presence_entities or self._config.occupancy_entities
        quiet, quiet_since = self._all_off(quiet_entities)
        if quiet and self._lit_since is not None and quiet_since is not None:
            start = max(quiet_since, self._lit_since)
            if now - start >= tuning.presence_quiet_seconds:
                minutes = round(tuning.presence_quiet_seconds / 60)
                self.occupancy = Occupancy(
                    False, f"No presence for {minutes} min with the light on", now, "quiet")
                return
        # Nobody placed here for a while: not in the dark at night, where a sleeper whose
        # watch has drifted to another room must still hold the room.
        if self._unplaced_since is not None:
            start = max(self._unplaced_since, last)
            night = self._minute is not None and in_window(
                self._minute, *self._config.night_window.minutes())
            lit_or_day = self._lit_since is not None or not night
            if now - start >= tuning.unplaced_seconds and lit_or_day:
                self.occupancy = Occupancy(
                    False, "Nobody is placed here (where is everyone)", now, "quiet")
                return
        held = "Held: quiet, no sign of leaving"
        if current.reason != held:
            self.occupancy = Occupancy(True, held, current.since)

    def _decide_sleep(self, now: float, minute: int, lit: bool) -> None:
        tuning = self._tuning
        config = self._config
        current = self.sleep
        occupancy = self.occupancy

        def put(state: str, reasons: list[str], confidence: str) -> None:
            since = current.since if state == current.state else now
            self.sleep = Sleep(state, tuple(reasons), since, confidence)

        if not occupancy.occupied:
            self._in_bed_since = None
            self._out_of_bed = False
            confidence = HIGH if occupancy.cleared_by == "leave" else (
                MEDIUM if occupancy.cleared_by else LOW)
            put(EMPTY, [occupancy.reason], confidence)
            return

        beds = config.beds()
        pressure = config.pressure_entities
        pressed = bool(self._on(pressure))
        unpressed, unpressed_since = self._all_off(pressure)
        bed_on = pressed or (bool(self._on(beds)) and self.radar_trusted(now))
        bed_off, _ = self._all_off(beds)
        if pressure:
            bed_off = unpressed
        awake_on = self._on(config.awake_entities)
        _, awake_off_since = self._all_off(config.awake_entities)
        room_presence = bool(self._on([e for e in config.presence_entities if e not in beds]))
        outside = bed_off and room_presence
        if not outside:
            self._outside_bed_since = None
        elif self._outside_bed_since is None:
            self._outside_bed_since = now
        moving = self._last_movement is not None and (
            now - self._last_movement <= tuning.moving_seconds)
        out_of_bed = outside and (
            moving or now - (self._outside_bed_since or now) >= tuning.out_of_bed_seconds)
        if pressure:
            # The strips say it outright (and wait out a trip to the bathroom);
            # the radar seeing someone beside the bed is the other sleeper.
            out_of_bed = False
        if out_of_bed:
            self._out_of_bed = True
        elif bed_on:
            self._out_of_bed = False
        charging = any(
            (self.state_of(e) or "").strip().casefold() in CHARGING_STATES
            for e in config.charging_entities
        )
        start, end = config.night_window.minutes()
        night = in_window(minute, start, end)
        dismissed = (self._alarm_at is not None
                     and now - self._alarm_at < tuning.alarm_awake_seconds)
        touched = (self._last_touch is not None
                   and now - self._last_touch < tuning.touch_quiet_seconds)
        abed = current.state in (IN_BED, ASLEEP)

        if dismissed:
            self._in_bed_since = None
            put(AWAKE, ["Alarm dismissed"], HIGH)
            return
        if lit:
            self._in_bed_since = None
            put(AWAKE, [self.lit(now)[1] or "Lights on"], HIGH)
            return
        if abed and out_of_bed:
            self._in_bed_since = None
            put(AWAKE, ["Out of bed"], HIGH)
            return

        if abed and unpressed and unpressed_since is not None:
            limit = (tuning.pressure_left_night_seconds if minute < 5 * 60
                     else tuning.pressure_left_seconds)
            if now - unpressed_since >= limit:
                self._in_bed_since = None
                put(AWAKE, ["Out of bed (bed pressure)"], HIGH)
                return

        support: list[str] = []
        if pressed:
            support.append("Bed pressure")
        elif bed_on:
            support.append("Bed zone occupied")
        if charging:
            support.append("Phone charging")
        if self._dark_known():
            support.append("Dark")
        if abed:
            lost = not bed_on and not charging
            if lost and pressure and unpressed:
                support.append("Held: just off the bed")
            elif lost and bed_off and not config.presence_entities:
                self._in_bed_since = None
                put(AWAKE, ["Left the bed"], MEDIUM)
                return
            elif lost:
                support.append("Held: the radar lost a still sleeper")
        elif night and (bed_on or (charging and not self._out_of_bed)):
            self._in_bed_since = now
            put(IN_BED, ["Night window", *support], _confidence(len(support)))
            return
        else:
            why = []
            if out_of_bed:
                why.append("Out of bed")
            if not night:
                why.append("Outside the night window")
            if not bed_on and not charging:
                why.append("Not in bed")
            elif charging and self._out_of_bed and not out_of_bed:
                why.append("Got up; the bed has not seen them since")
            put(AWAKE, why or ["Awake"], MEDIUM)
            return

        # In bed: asleep, still in bed, or woken by a touch.
        if self._in_bed_since is None:
            self._in_bed_since = current.since or now
        points = len([s for s in support if not s.startswith("Held")])
        capped = MEDIUM if any(s.startswith("Held") for s in support) else None
        if awake_on:
            # Watching TV in bed: in bed, not asleep.
            self._in_bed_since = now
            put(IN_BED, ["In bed", "TV on", *support], _cap(_confidence(points), capped))
            return
        if current.state == ASLEEP:
            if self._last_touch is not None and self._last_touch >= (current.since or now):
                self._in_bed_since = now
                put(IN_BED, ["Touched a screen", *support], _cap(_confidence(points), capped))
                return
            put(ASLEEP, self._asleep_reasons(support), _cap(
                _confidence(points + bool(config.movement_entities)), capped))
            return
        quiet_from = max(self._in_bed_since, self._last_movement or 0.0, self._last_touch or 0.0,
                         awake_off_since or 0.0)
        if not touched and now - quiet_from >= tuning.asleep_after_seconds:
            put(ASLEEP, self._asleep_reasons(support), _cap(
                _confidence(points + bool(config.movement_entities)), capped))
            return
        reasons = ["In bed", *support]
        if touched:
            reasons.append("Screen touched lately")
        put(IN_BED, reasons, _cap(_confidence(points), capped))

    def _asleep_reasons(self, support: list[str]) -> list[str]:
        minutes = round(self._tuning.asleep_after_seconds / 60)
        still = "Still" if self._config.movement_entities else "Quiet"
        return [f"{still} in bed for {minutes} min", *support]


def _confidence(points: int) -> str:
    return HIGH if points >= 3 else MEDIUM if points == 2 else LOW


def _cap(confidence: str, cap: str | None) -> str:
    if cap == MEDIUM and confidence == HIGH:
        return MEDIUM
    return confidence
