#!/usr/bin/env python3
"""Replay a house's Home Assistant history through "where is everyone".

Reads the recorded history of every entity the model would read (one
`/api/history/period` request, `minimal_response`, read-only), plays it
through the same decision the server runs (`homeframe/where/model.py`), and
reports per person:

- room changes, and bounces (A -> B -> A with under 3 minutes in B);
- for comparison, the same counts for the raw watch area and for an existing
  "room" entity (the template the model replaces), when the map names one;
- the lag of real moves: for every move of the watch to a room it then stays
  in for 5 minutes, how long after the watch the model got there (median),
  and how many it never reached within 15 minutes.

    scripts/where-replay.py --url http://homeassistant.local:8123 \\
        --token-file ~/.config/ha-token --map where-map.json \\
        --start 2026-01-01T07:00Z --end 2026-01-04T19:00Z

The token is read from the file and sent only to `--url`; it is never printed.
`--save`/`--load` keep the fetched history in a file, so tuning can be
replayed offline: `--set dwell_seconds=45` overrides one number.

The entity map (kept out of the repo — it names a real house):

    {
      "people": {
        "alex": {"watch_area": "sensor.alex_watch_area",
                 "phone_area": "sensor.alex_phone_area",
                 "present": "binary_sensor.alex_home",
                 "sleep": "sensor.alex_sleep", "sleep_states": ["in_bed", "asleep"],
                 "bedroom": "Bedroom", "face_name": "alex",
                 "compare": "sensor.alex_room"}
      },
      "rooms": {"Living Room": {"floor": 2, "occupancy": ["binary_sensor.lr_radar"]},
                "Bedroom": {"floor": 3, "occupancy": ["binary_sensor.bed_radar"]}},
      "faces": {"living_room": "Living Room", "porch": "Outside"},
      "face_sensor": "sensor.{camera}_last_recognized_face",
      "transition": ["binary_sensor.stairs_person_occupancy"]
    }

A face is read from Frigate's `<camera> last recognized face` sensor: a name
there is a sighting for as long as it shows. A room named only by a camera
(Outside) is a room without sensors or a floor.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import urllib.parse
import urllib.request
from dataclasses import fields, replace
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from homeframe.where.model import (  # noqa: E402
    AWAY,
    ON_STATES,
    House,
    PersonSpec,
    RoomSpec,
    Tuning,
    WhereModel,
)

TICK = 10.0
BOUNCE_SECONDS = 180.0
REAL_MOVE_SECONDS = 300.0
LAG_LIMIT = 900.0
# A move the person left home in the middle of (the watch keeps its last area).
LEFT = -1.0
NOT_A_FACE = {"", "none", "unknown", "unavailable"}
NOT_A_ROOM = {"", "unknown", "unavailable", "none"}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")


def parse_time(value: str) -> float:
    value = value.strip().replace("Z", "+00:00")
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.timestamp()


def iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# --- the map -----------------------------------------------------------------


def build_house(entity_map: dict, tuning: Tuning) -> tuple[House, dict[str, str]]:
    """The House the map describes, and face sensor -> camera."""
    rooms: dict[str, dict] = {}
    for name, spec in (entity_map.get("rooms") or {}).items():
        rooms[name] = {"floor": spec.get("floor"), "occupancy": spec.get("occupancy") or [],
                       "cameras": list(spec.get("cameras") or [])}
    for camera, room in (entity_map.get("faces") or {}).items():
        rooms.setdefault(room, {"floor": None, "occupancy": [], "cameras": []})
        rooms[room]["cameras"].append(camera)
    room_specs = tuple(
        RoomSpec(
            id=slug(name), name=name,
            floor=None if spec["floor"] is None else str(spec["floor"]),
            occupancy=tuple(spec["occupancy"]), cameras=tuple(spec["cameras"]),
        )
        for name, spec in rooms.items()
    )
    people = tuple(
        PersonSpec(
            id=person_id, name=person_id,
            watch=spec.get("watch_area"), phone=spec.get("phone_area"),
            presence=spec.get("present"), sleep=spec.get("sleep"),
            sleep_states=tuple(spec.get("sleep_states") or ("in_bed", "asleep")),
            bedroom=slug(spec["bedroom"]) if spec.get("bedroom") else None,
            faces=(str(spec.get("face_name") or person_id).casefold(),),
        )
        for person_id, spec in (entity_map.get("people") or {}).items()
    )
    house = House(rooms=room_specs, people=people,
                  transition=tuple(entity_map.get("transition") or ()), tuning=tuning)
    template = entity_map.get("face_sensor") or "sensor.{camera}_last_recognized_face"
    face_sensors = {
        template.format(camera=camera): camera
        for room in room_specs for camera in room.cameras
    }
    return house, face_sensors


def wanted_entities(entity_map: dict, house: House, face_sensors: dict[str, str]) -> list[str]:
    found = house.entities() | set(face_sensors)
    for spec in (entity_map.get("people") or {}).values():
        if spec.get("compare"):
            found.add(spec["compare"])
    return sorted(found)


# --- history -----------------------------------------------------------------


def fetch(url: str, token: str, entities: list[str], start: str, end: str) -> dict:
    query = urllib.parse.urlencode({
        "filter_entity_id": ",".join(entities),
        "end_time": end,
        "minimal_response": "",
        "no_attributes": "",
    })
    if not url.startswith(("http://", "https://")):
        raise SystemExit("--url must be http:// or https://")
    stamp = urllib.parse.quote(start)
    request = urllib.request.Request(  # noqa: S310 - http(s) only, checked above
        f"{url.rstrip('/')}/api/history/period/{stamp}?{query}",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310 - the house's own HA
        data = json.load(response)
    history: dict[str, list[tuple[float, str]]] = {}
    for series in data:
        if not series:
            continue
        entity_id = series[0]["entity_id"]
        history[entity_id] = [
            (parse_time(row.get("last_changed") or row["last_updated"]), str(row["state"]))
            for row in series
        ]
    return history


# --- the replay ---------------------------------------------------------------


def replay(house: House, face_sensors: dict[str, str], history: dict, start: float,
           end: float, watch=None) -> dict[str, list[tuple[float, str | None]]]:
    """Each person's decided room over time: [(at, room id | AWAY | None)]."""
    model = WhereModel(house)
    events = sorted(
        (at, entity_id, state)
        for entity_id, rows in history.items()
        for at, state in rows
    )
    faces_showing: dict[str, str] = {}
    out: dict[str, list[tuple[float, str | None]]] = {p.id: [] for p in house.people}

    def decide(now: float) -> None:
        for sensor, name in faces_showing.items():
            model.face(name, face_sensors[sensor], now)
        moved = model.evaluate(now)
        if watch is not None and moved:
            watch(now, model, moved)
        for person_id, placement in model.placements().items():
            series = out[person_id]
            if not series or series[-1][1] != placement.room:
                series.append((now, placement.room))

    index = 0
    now = start
    while now <= end:
        while index < len(events) and events[index][0] <= now:
            at, entity_id, state = events[index]
            index += 1
            if entity_id in face_sensors:
                if state.strip().casefold() in NOT_A_FACE:
                    faces_showing.pop(entity_id, None)
                else:
                    faces_showing[entity_id] = state
                    model.face(state, face_sensors[entity_id], at)
            else:
                model.observe(entity_id, state, at)
            decide(max(at, start))
        decide(now)
        now += TICK
    return out


def series_of(rows: list[tuple[float, str]], resolve) -> list[tuple[float, str | None]]:
    """A raw entity as a room series, readings that name no room dropped."""
    out: list[tuple[float, str | None]] = []
    for at, state in rows:
        room = resolve(state)
        if room is None:
            continue
        if not out or out[-1][1] != room:
            out.append((at, room))
    return out


def count(series: list[tuple[float, str | None]]) -> tuple[int, int]:
    """(changes, bounces A->B->A with under BOUNCE_SECONDS in B)."""
    changes = max(0, len(series) - 1)
    bounces = 0
    for i in range(1, len(series) - 1):
        before, middle, after = series[i - 1], series[i], series[i + 1]
        if before[1] == after[1] and after[0] - middle[0] < BOUNCE_SECONDS:
            bounces += 1
    return changes, bounces


def lags(watch: list[tuple[float, str | None]], decided: list[tuple[float, str | None]],
         end: float, confirmed=None) -> tuple[list[float], int, int]:
    """Lag of the decision behind the watch's real moves; (lags, moves, missed).

    A real move is the watch going to a room and staying 5 minutes, and the
    room's own sensors seeing someone in that time (`confirmed(room, start,
    end)`): a watch "in" a room whose radar saw nobody for 5 minutes was not
    there, and the model staying put then is the model being right."""
    found: list[float] = []
    moves = missed = 0
    for i, (at, room) in enumerate(watch):
        if i == 0:
            continue
        until = watch[i + 1][0] if i + 1 < len(watch) else end
        if until - at < REAL_MOVE_SECONDS:
            continue
        if confirmed is not None and not confirmed(room, at, until):
            continue
        moves += 1
        lag = _reached(decided, room, at)
        if lag == LEFT:
            moves -= 1
            continue
        if lag is None:
            missed += 1
        else:
            found.append(lag)
    return found, moves, missed


def _reached(decided: list[tuple[float, str | None]], room: str | None, at: float) -> float | None:
    current = None
    for t, value in decided:
        if t <= at:
            current = value
            continue
        if current == room:
            return 0.0
        if t - at > LAG_LIMIT:
            return None
        if value == room:
            return t - at
        if value == AWAY:
            return LEFT
        current = value
    return 0.0 if current == room else None


def time_in(series: list[tuple[float, str | None]], start: float, end: float) -> dict:
    spent: dict[str | None, float] = {}
    for i, (at, room) in enumerate(series):
        until = series[i + 1][0] if i + 1 < len(series) else end
        spent[room] = spent.get(room, 0.0) + max(0.0, until - max(at, start))
    return spent


def confirmer(house: House, history: dict):
    """`confirmed(room, start, end)`: the room's sensors saw someone then (a
    room without sensors always says yes)."""

    def confirmed(room_id: str | None, since: float, until: float) -> bool:
        room = house.room(room_id)
        if room is None or not room.occupancy:
            return True
        for entity_id in room.occupancy:
            state = None
            for at, value in history.get(entity_id, []):
                if at <= since:
                    state = value
                elif at <= until:
                    if value.casefold() in ON_STATES:
                        return True
                else:
                    break
            if state is not None and state.casefold() in ON_STATES:
                return True
        return False

    return confirmed


def report(entity_map: dict, house: House, face_sensors: dict[str, str], history: dict,
           start: float, end: float) -> dict:
    decided = replay(house, face_sensors, history, start, end)
    model = WhereModel(house)
    rooms_by_name = {r.name.casefold(): r.id for r in house.rooms} | {
        r.id: r.id for r in house.rooms}

    def resolve(state: str) -> str | None:
        return model.room_for_area(state)

    def resolve_compare(state: str) -> str | None:
        value = state.strip().casefold()
        if value in NOT_A_ROOM:
            return None
        if value == "away":
            return AWAY
        return rooms_by_name.get(value, "other:" + value)

    confirmed = confirmer(house, history)

    def measured(series: list[tuple[float, str | None]], watch) -> dict:
        changes, bounces = count(series)
        lag_list, moves, missed = lags(watch, series, end, confirmed)
        return {
            "changes": changes,
            "bounces": bounces,
            "real_moves": moves,
            "missed": missed,
            "median_lag_s": round(statistics.median(lag_list), 1) if lag_list else None,
            # Leaving out the moves it had already made (a face or sleep put
            # them there first, or it followed an earlier flicker of the watch).
            "already_there": sum(1 for lag in lag_list if lag == 0),
            "median_lag_moving_s": (
                round(statistics.median(moving), 1)
                if (moving := [lag for lag in lag_list if lag > 0]) else None),
        }

    result = {}
    for person in house.people:
        spec = entity_map["people"][person.id]
        watch = series_of(history.get(person.watch or "", []), resolve)
        row: dict = {"model": measured(decided[person.id], watch)}
        row["model"]["hours_in"] = {
            (k or "unknown"): round(v / 3600, 1)
            for k, v in sorted(time_in(decided[person.id], start, end).items(),
                               key=lambda kv: -kv[1])
        }
        row["watch"] = dict(zip(("changes", "bounces"), count(watch), strict=True))
        if spec.get("compare"):
            compared = series_of(history.get(spec["compare"], []), resolve_compare)
            row["compare"] = measured(compared, watch)
        result[person.id] = row
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", help="Home Assistant's URL")
    parser.add_argument("--token-file", help="a file holding a long-lived access token")
    parser.add_argument("--map", required=True, help="the entity map (JSON)")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--save", help="write the fetched history here")
    parser.add_argument("--load", help="replay this saved history instead of fetching")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=SECONDS",
                        help="override a tuning value (" + ", ".join(
                            f.name for f in fields(Tuning)) + ")")
    parser.add_argument("--timeline", metavar="PERSON",
                        help="also print that person's decided rooms")
    args = parser.parse_args(argv)

    tuning = Tuning()
    for item in args.set:
        name, _, value = item.partition("=")
        tuning = replace(tuning, **{name: float(value)})
    entity_map = json.loads(Path(args.map).expanduser().read_text())
    house, face_sensors = build_house(entity_map, tuning)
    start, end = parse_time(args.start), parse_time(args.end)

    if args.load:
        raw = json.loads(Path(args.load).read_text())
        history = {k: [(float(a), str(s)) for a, s in v] for k, v in raw.items()}
    else:
        if not args.url or not args.token_file:
            parser.error("--url and --token-file are needed unless --load is given")
        token = Path(args.token_file).expanduser().read_text().strip()
        history = fetch(args.url, token, wanted_entities(entity_map, house, face_sensors),
                        iso(start), iso(end))
        if args.save:
            Path(args.save).write_text(json.dumps(history))

    print(json.dumps({"tuning": tuning.__dict__,
                      "people": report(entity_map, house, face_sensors, history, start, end)},
                     indent=2))
    if args.timeline:
        decided = replay(house, face_sensors, history, start, end)
        for at, room in decided.get(args.timeline, []):
            print(iso(at), room)
    return 0


if __name__ == "__main__":
    sys.exit(main())
