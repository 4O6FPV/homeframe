"""The demo house for the TV app's "Try a demo house" (docs/DEMO.md, "In the apps").

    python3 tools/demo/app_house.py CAPTURE_JSON OUT_JSON

Run at build time by tv-app/scripts/demo-assets.sh, from the same capture the
in-browser demo replays (frontend/demo/fixtures/capture.json, made by
tools/demo/capture.py from demo/house.py), so the TV's demo and the web demo
are the same house and cannot drift apart: the same rooms, people, lights,
weather, calendars and note.

What it writes is what the TV's in-app hub (tv-app/app/.../DemoHub.kt) serves:

- `states`: every entity the server sent the demo's screens, as Home
  Assistant reports it (state and attributes);
- `events` and `forecast`: the calendars and the forecast as captured; the app
  moves them to the viewer's own day (DemoHouse.kt), as the web demo does;
- `bundle`: the TV's config as the server would send a new TV in the living
  room (the rules of backend/homeframe/tv/defaults.py: the room's lights, its
  speaker and thermostat, the house's calendars, weather, people, lock and
  garage door);
- `plex` and `music`: a made-up film library and music library, because the
  demo house has neither Plex nor Music Assistant. Titles are invented, and
  every poster and cover is drawn by the app (DemoArt.kt): no artwork of any
  real film or record is shipped.

Nothing here leaves the device; the app makes no network request in demo mode.
Standard library only (it runs on build hosts with nothing installed).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

SCHEMA = 1
#: The TV's room in the demo: the living room, where the demo house's TV is.
ROOM = "living_room"
#: Where the in-app hub's pictures are (backend/homeframe/pictures/samples).
PICTURES = [
    "01-dawn-ridges.jpg", "02-still-lake.jpg", "03-dusk-sea.jpg", "04-night-hills.jpg",
    "05-autumn-valley.jpg", "06-winter-ridge.jpg", "07-desert-dunes.jpg",
]
#: The Plex rows' entity, as the server names its own (seasons/rows_source.py).
PLEX_SENSOR = "sensor.homeframe_plex_new"
QUICK_CONTROL_DOMAINS = ("light", "fan", "cover", "scene")

# A made-up library. Two colors and a motif per title: DemoArt.kt paints the
# poster and the backdrop from them.
FILMS: list[dict[str, Any]] = [
    {"rk": "9101", "type": "movie", "title": "The Orchard at Low Tide", "year": 2025,
     "colors": ["#1f4e5f", "#e9c46a"], "motif": "sun", "minutes": 104, "rating": "PG",
     "genres": ["Drama", "Family"], "studio": "Harbour Lane Pictures",  # a made-up name; us-spelling: ignore
     "tagline": "Some summers stay with you.",
     "summary": "Three siblings return to their grandmother's seaside orchard for one last "
                "harvest, and find the letters she never sent."},
    {"rk": "9102", "type": "movie", "title": "Paper Comets", "year": 2026,
     "colors": ["#2b2d42", "#ef8354"], "motif": "comet", "minutes": 96, "rating": "PG",
     "genres": ["Animation", "Adventure"], "studio": "Kite Street Animation",
     "tagline": "Fold a wish. Let it fly.",
     "summary": "A girl who folds paper stars accidentally launches one into orbit, and has "
                "a single night to bring it home."},
    {"rk": "9103", "type": "episode", "title": "Northbound", "year": 2024, "show_rk": "9203",
     "episode": "S2E4", "episode_title": "The Long Siding", "seasons": 2,
     "colors": ["#0b3954", "#bfd7ea"], "motif": "rails", "minutes": 52, "rating": "TV-14",
     "genres": ["Drama", "Mystery"], "studio": "Fernhill Television",
     "tagline": "",
     "summary": "A snowbound night train, a missing conductor and a passenger list that "
                "does not add up."},
    {"rk": "9104", "type": "movie", "title": "Signal Garden", "year": 2025,
     "colors": ["#3a5a40", "#a3b18a"], "motif": "waves", "minutes": 112, "rating": "PG-13",
     "genres": ["Science Fiction"], "studio": "Quiet Field Films",
     "tagline": "Listen to what grows.",
     "summary": "A botanist on a remote research station discovers that her greenhouse is "
                "answering the radio."},
    {"rk": "9105", "type": "episode", "title": "Kitchen Table", "year": 2026, "show_rk": "9205",
     "episode": "S1E7", "episode_title": "Sunday Bread", "seasons": 1,
     "colors": ["#9c6644", "#ede0d4"], "motif": "circle", "minutes": 28, "rating": "TV-G",
     "genres": ["Food", "Reality"], "studio": "Homegrown Media",
     "tagline": "",
     "summary": "Home cooks share the one recipe their family asks for every week."},
    {"rk": "9106", "type": "movie", "title": "Lanterns over Halden", "year": 2023,
     "colors": ["#1b1b3a", "#f4a259"], "motif": "lanterns", "minutes": 118, "rating": "PG",
     "genres": ["Fantasy", "Romance"], "studio": "Northlight Studios",
     "tagline": "One night a year, the sky remembers.",
     "summary": "In a mountain town where lanterns carry messages to the dead, a "
                "lamplighter finds one addressed to her."},
    {"rk": "9107", "type": "movie", "title": "Tidewater", "year": 2024,
     "colors": ["#14213d", "#8ecae6"], "motif": "waves", "minutes": 99, "rating": "PG-13",
     "genres": ["Thriller"], "studio": "Grey Estuary",  # a made-up name; us-spelling: ignore
     "tagline": "The water always comes back.",
     "summary": "A ferry pilot races the tide to reach a stranded island before nightfall."},
    {"rk": "9108", "type": "episode", "title": "Field Notes", "year": 2025, "show_rk": "9208",
     "episode": "S3E1", "episode_title": "Moths", "seasons": 3,
     "colors": ["#283618", "#dda15e"], "motif": "circle", "minutes": 44, "rating": "TV-G",
     "genres": ["Documentary", "Nature"], "studio": "Open Meadow",
     "tagline": "",
     "summary": "The night shift of the natural world, filmed in one back garden."},
]

#: The rows the hub's Plex feed has (seasons/plex_rows.py `rows`): by rating key.
ROWS = {
    "continue": [("9103", 0.42), ("9107", 0.71)],
    "this_week": ["9105", "9108"],
    "watchlist": ["9106", "9104"],
}

PLAYLISTS: list[dict[str, Any]] = [
    {"id": "quiet-hours", "name": "Quiet Hours", "owner": "Alex", "colors": ["#264653", "#e9c46a"]},
    {"id": "saturday-kitchen", "name": "Saturday Kitchen", "owner": "Sam",
     "colors": ["#e76f51", "#f4a261"]},
    {"id": "homework-focus", "name": "Homework Focus", "owner": "Jamie",
     "colors": ["#2a9d8f", "#8ab17d"]},
    {"id": "road-trip", "name": "Road Trip", "owner": "Sam", "colors": ["#3d405b", "#f2cc8f"]},
    {"id": "rainy-day", "name": "Rainy Day", "owner": "Alex", "colors": ["#457b9d", "#a8dadc"]},
    {"id": "bedtime-stories", "name": "Bedtime Stories", "owner": "Jamie",
     "colors": ["#22223b", "#9a8c98"]},
]

#: The queue music mode starts with: the speaker's song first (demo/house.py).
TRACKS = [
    ("Morning Light", "The Demo Band", "Quiet Hours", 214),
    ("Kettle Song", "The Demo Band", "Quiet Hours", 187),
    ("Lantern Street", "Harbour Lane", "Small Weather", 243),  # a made-up name; us-spelling: ignore
    ("Seven Bridges", "Harbour Lane", "Small Weather", 205),  # a made-up name; us-spelling: ignore
    ("Paper Moon Waltz", "Ada Fern", "Late Windows", 176),
    ("Slow Orchard", "Ada Fern", "Late Windows", 228),
    ("Window Seat", "The Demo Band", "Quiet Hours", 199),
    ("Low Tide", "Northbound Trio", "Siding", 251),
]


def _states(capture: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every entity the server sent the demo's screens (their `states` frames)."""
    out: dict[str, dict[str, Any]] = {}
    for frames in capture.get("sockets", {}).values():
        for frame in frames:
            if isinstance(frame, dict) and frame.get("type") == "states":
                for entity_id, state in (frame.get("states") or {}).items():
                    out[entity_id] = {"s": str(state.get("state", "")),
                                      "a": dict(state.get("attributes") or {})}
    return dict(sorted(out.items()))


def _registry(capture: dict[str, Any]) -> list[dict[str, Any]]:
    body = capture["http"].get("/api/ha/entities?limit=500", {}).get("body") or {}
    return list(body.get("entities") or [])


def _first(capture: dict[str, Any], prefix: str) -> Any:
    """The body of the first captured GET whose path starts with `prefix`."""
    for path, answer in sorted(capture["http"].items()):
        if path.startswith(prefix):
            return answer.get("body")
    return None


def _room_facts(
    registry: list[dict[str, Any]], states: dict[str, Any], room: str
) -> dict[str, Any]:
    """backend/homeframe/tv/defaults.py `_room_facts`, over the captured registry."""
    known = [e for e in registry if e.get("area_id") == room and not e.get("entity_category")
             and e["entity_id"] in states]
    by_domain: dict[str, list[str]] = {}
    for entity in sorted(known, key=lambda e: e["entity_id"]):
        by_domain.setdefault(entity["domain"], []).append(entity["entity_id"])
    lights = by_domain.get("light", [])
    players = [p for p in by_domain.get("media_player", [])
               if states[p]["a"].get("device_class") != "tv"]
    return {
        "room_lights": lights,
        "music_player": players[0] if players else "",
        "climate_entity": (by_domain.get("climate") or [""])[0],
        "quick_controls": [e for d in QUICK_CONTROL_DOMAINS for e in by_domain.get(d, [])][:3],
    }


def _house(registry: list[dict[str, Any]], states: dict[str, Any]) -> dict[str, Any]:
    """defaults.py `_house_facts` and `house_entities`: what needs no guess."""
    def domain(name: str) -> list[str]:
        return sorted(e for e in states if e.startswith(name + "."))

    covers = {e["entity_id"]: e for e in registry if e.get("domain") == "cover"}
    garage = next((c for c in domain("cover")
                   if (covers.get(c, {}).get("device_class") or states[c]["a"].get("device_class"))
                   == "garage"), "")
    locks = domain("lock")
    return {
        "calendars": domain("calendar"),
        "weather_entity": (domain("weather") or [""])[0],
        "people": domain("person"),
        "front_lock": locks[0] if len(locks) == 1 else "",
        "garage_door": garage,
        "door_sensors": [b for b in domain("binary_sensor")
                         if states[b]["a"].get("device_class") == "door"],
        "timers": domain("timer"),
        "speakers": [p for p in domain("media_player")
                     if states[p]["a"].get("device_class") == "speaker"],
    }


def _plex() -> dict[str, Any]:
    by_key = {f["rk"]: f for f in FILMS}

    def card(f: dict[str, Any], progress: float | None = None) -> dict[str, Any]:
        poster_key = f.get("show_rk", f["rk"])
        out: dict[str, Any] = {"rating_key": f["rk"], "title": f["title"], "year": f["year"],
                               "type": f["type"], "poster": f"/plex/image/{poster_key}/poster"}
        if f["type"] == "episode":
            out.update(episode=f["episode"], episode_title=f["episode_title"],
                       show_rating_key=f["show_rk"])
        if progress is not None:
            out.update(progress=progress, left_min=max(1, round(f["minutes"] * (1 - progress))))
        return out

    # "added" is filled in by the app (now minus hours), so New always looks new.
    new_items = [{**card(f), "added_hours_ago": 6 + 9 * i} for i, f in enumerate(FILMS[:6])]
    details = {
        f["rk"]: {
            "rating_key": f["rk"], "type": f["type"], "title": f["title"], "year": f["year"],
            "art": f"/plex/image/{f.get('show_rk', f['rk'])}/art", "summary": f["summary"],
            "tagline": f["tagline"], "content_rating": f["rating"], "minutes": f["minutes"],
            "genres": f["genres"], "studio": f["studio"], "ratings": [],
            "episode": f.get("episode", ""), "episode_title": f.get("episode_title", ""),
            "seasons": f.get("seasons"), "trailer": None,
        }
        for f in FILMS
    }
    rows = {
        "continue": [card(by_key[k], p) for k, p in ROWS["continue"]],
        "this_week": [card(by_key[k]) for k in ROWS["this_week"]],
        "watchlist": [{**card(by_key[k]), "in_library": True} for k in ROWS["watchlist"]],
        "downloads": [], "leaving": [],
    }
    art = {f.get("show_rk", f["rk"]): {"title": f["title"], "colors": f["colors"],
                                         "motif": f["motif"]}
           for f in FILMS}
    sensor = {"s": str(len(new_items)), "a": {
        "friendly_name": "New in Plex", "machine_id": "demo-house", "items": new_items,
        "details": "/api/tv/plex/feed/new",
    }}
    return {"sensor": sensor, "rows": rows, "details": details, "art": art}


def _music(speakers: list[str], states: dict[str, Any], areas: dict[str, str]) -> dict[str, Any]:
    playlists = [{"media_type": "playlist", "uri": f"library://playlist/{p['id']}",
                  "name": p["name"], "owner": p["owner"], "image": f"/demo/cover/{p['id']}"}
                 for p in PLAYLISTS]
    covers = {p["id"]: {"title": p["name"], "colors": p["colors"]} for p in PLAYLISTS}
    tracks = [{"id": f"q{i + 1}", "uri": f"library://track/{i + 1}", "title": t, "artist": a,
               "album": al, "image": "/demo/cover/quiet-hours", "duration": float(d)}
              for i, (t, a, al, d) in enumerate(TRACKS)]
    rooms = []
    for player in speakers:
        room = player.removeprefix("media_player.").removesuffix("_speaker")
        name = states[player]["a"].get("friendly_name", "").removesuffix(" Speaker")
        rooms.append({"id": room, "name": areas.get(room, name) or name, "in": False,
                      "available": True, "audio": "speaker",
                      "tv": "demo-living-room" if room == ROOM else None,
                      "volume": round(float(states[player]["a"].get("volume_level", 0.25)) * 100)})
    return {"playlists": playlists, "covers": covers, "tracks": tracks, "rooms": rooms}


def build(capture: dict[str, Any]) -> dict[str, Any]:
    states = _states(capture)
    if not states:
        raise ValueError("the capture has no states: run scripts/demo-capture.sh again")
    registry = _registry(capture)
    areas = {a["area_id"]: a["name"]
             for a in (capture["http"].get("/api/ha/areas", {}).get("body") or {}).get("areas", [])}
    house = _house(registry, states)
    room = _room_facts(registry, states, ROOM)
    plex = _plex()  # the house has no Plex: its sensor is the in-app hub's own
    states[PLEX_SENSOR] = plex.pop("sensor")
    # The speaker's song has a cover in the demo (Music Assistant would give one).
    for player in house["speakers"]:
        if states[player]["a"].get("media_title"):
            states[player]["a"]["entity_picture"] = "/demo/cover/quiet-hours"
    people_names = {p: states[p]["a"].get("friendly_name", p) for p in house["people"]}
    calendars = house["calendars"]

    events_body = _first(capture, "/api/ha/calendar?") or {}
    events = [{"summary": e["summary"], "start": e["start"], "end": e["end"],
               "entity_id": e.get("entity_id", "")}
              for e in events_body.get("events", [])]
    # The school calendar is asked for by the boards that show it; the house rules
    # (demo/house.py `_events`) are the same, so any capture that has it adds it.
    for path, answer in capture["http"].items():
        if path.startswith("/api/ha/calendar?"):
            for e in (answer.get("body") or {}).get("events", []):
                if not any(x["summary"] == e["summary"] and x["start"] == e["start"]
                           for x in events):
                    events.append({"summary": e["summary"], "start": e["start"], "end": e["end"],
                                   "entity_id": e.get("entity_id", "")})

    def forecast(kind: str) -> list[dict[str, Any]]:
        body = _first(capture, f"/api/ha/weather/forecast?entity_id={house['weather_entity']}"
                               f"&forecast_type={kind}") or {}
        return list(body.get("forecast") or [])

    notes = [{"id": n["id"], "text": n["text"], "created": n.get("created", 0)}
             for n in (capture["http"].get("/api/tv-hub/notes", {}).get("body") or [])]

    config = {
        "layout": "frame",
        "weather_entity": house["weather_entity"],
        "calendars": calendars,
        "quick_controls": room["quick_controls"],
        # the home screen's "At home" card: who is in, what plays, the doors, the sun
        "info_panel": ["people", "now_playing", "doors", "sun"],
        "quick_actions": [{"label": "Lights", "action": "lights_toggle", "icon": "bulb"}],
        "climate_entity": room["climate_entity"],
        "room_lights": room["room_lights"],
        "music_player": room["music_player"],
        "music_players": house["speakers"],
        "ma_entry": "demo",
        "new_in_plex": True,
        "notes": True,
        "sounds": False,
        "resume_prompt": False,
        "ha_transport": "proxy",
        "wallpaper": {"albums": ["bundled"], "rotate_minutes": 30},
        "screensaver": {"albums": ["bundled"], "interval_seconds": 20, "timeout_minutes": 10},
        "entities": {
            "people": house["people"],
            "front_lock": house["front_lock"],
            "garage_door": house["garage_door"],
            "door_sensors": house["door_sensors"],
            "timers": house["timers"],
            "plex_new": PLEX_SENSOR,
            "names": {},
        },
    }
    bundle = {
        "tv": {"id": "demo-living-room", "room": ROOM,
               "name": areas.get(ROOM, "Living Room") + " TV"},
        "config": config,
        "wallpapers": [f"b/{p}" for p in PICTURES],
        "screensaver": [f"b/{p}" for p in PICTURES],
        "notes": notes,
        "brief": {"person": {
            "entity_id": house["people"][0], "id": house["people"][0].replace(".", "_"),
            "name": people_names[house["people"][0]],
        }} if house["people"] else None,
    }
    return {
        "schema": SCHEMA,
        "about": "The demo house (demo/house.py) for the TV app, from the in-browser demo's "
                 "capture by tools/demo/app_house.py. Made up: no real house, no secrets.",
        "captured_at": capture["captured_at"],
        "room": ROOM,
        "pictures": PICTURES,
        "states": states,
        "events": sorted(events, key=lambda e: e["start"]),
        "forecast": {"daily": forecast("daily"), "hourly": forecast("hourly")},
        "bundle": bundle,
        "plex": plex,
        "music": _music(house["speakers"], states, areas),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    capture = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    out = Path(argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build(capture), ensure_ascii=False, separators=(",", ":")) + "\n",
                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
