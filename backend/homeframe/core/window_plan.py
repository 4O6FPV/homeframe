"""What a room's window shows, worked out from Home Assistant (Phase 5).

The window boards were hand-written in a script: a new room or a new panel
was a code change. Here a room (an HA area — rooms are synced from areas,
core/rooms.py) yields its candidate tiles from what HA already knows:

  lights   the area's lights, behind its light group when it has one
  blinds   the area's covers (a garage door is its own tile)
  speaker  the area's Music Assistant player
  player   any other speaker in the area (Cast, Sonos), on when it has no Music Assistant one
  tv       the area's television, with its remote when a TV in screens is in this room
  climate  the area's thermostat, else any in the house (off by default)
  fan      the area's fans
  timer    the area's timers
  camera   the house's cameras (on by default only when the camera is this room's)

plus the room's scenes and the house-wide context every window carries:
speakers, cameras, locks, people, weather and the sleep state. The admin picks,
orders and renames; `build_config` turns the pick into the window widget's
config. Nothing here talks to a panel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from homeframe.frigate.config import camera_label
from homeframe.ha.local import LOCAL_SHOPPING, LOCAL_WEATHER, is_local
from homeframe.models.dashboard import MAX_TILES

SKIP_CATEGORIES = ("config", "diagnostic")
GARAGE_CLASSES = ("garage", "gate")
CONTACT_CLASSES = ("door", "garage_door", "opening")


@dataclass
class Candidate:
    key: str
    kind: str
    label: str
    entity: str | None = None
    entities: list[str] = field(default_factory=list)
    camera: str | None = None
    tv_room: str | None = None
    default: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v not in (None, [])}

    def tile(self, label: str | None = None) -> dict[str, Any]:
        tile: dict[str, Any] = {"kind": self.kind, "label": label or self.label}
        if self.entity:
            tile["entity"] = self.entity
        if self.entities:
            tile["entities"] = self.entities
        if self.camera:
            tile["camera"] = self.camera
        if self.tv_room:
            tile["tv_room"] = self.tv_room
        return tile


def _usable(entity) -> bool:
    return not (entity.disabled or entity.hidden or entity.entity_category in SKIP_CATEGORIES)


# Integrations that are a car, not the house: a car's climate and its locks
# are not a room's (the household's Model Y is `tesla_fleet`).
VEHICLE_PLATFORMS = frozenset(
    {
        "tesla_fleet",
        "teslemetry",
        "tessie",
        "tesla_custom",
        "bmw_connected_drive",
        "volvo",
        "volvooncall",
        "mercedes_me",
        "kia_uvo",
        "hyundai_kia_connect",
        "rivian",
        "polestar",
        "subaru",
        "mazda",
        "toyota",
        "ford",
        "fordpass",
        "nissan_leaf",
        "renault",
        "audi_connect",
    }
)
# The scenes a room offers by default when it has many (Hue rooms carry a dozen).
SCENE_PREFERENCE = (
    "relax",
    "read",
    "bright",
    "energize",
    "concentrate",
    "focus",
    "dimmed",
    "nightlight",
)
MAX_DEFAULT_SCENES = 6


def _is_speaker(state: dict | None) -> bool:
    attrs = (state or {}).get("attributes") or {}
    return "mass_player_type" in attrs and attrs.get("mass_player_type") != "group"


def _is_tv(entity, state: dict | None) -> bool:
    attrs = (state or {}).get("attributes") or {}
    return entity.device_class == "tv" or attrs.get("device_class") == "tv"


def _is_group(state: dict | None) -> bool:
    """A media player group (HA's group integration): its members are the speakers."""
    attrs = (state or {}).get("attributes") or {}
    return isinstance(attrs.get("entity_id"), list)


def _friendly(state: dict | None) -> str:
    return str(((state or {}).get("attributes") or {}).get("friendly_name") or "")


def _display_name(entity, states: dict, fallback: str) -> str:
    """What a tile is called: the registry's name, else HA's friendly name, else
    the entity id read as words — never the raw id (an unnamed fan showed as
    `fan.master_bedroom_fan` on a fresh install)."""
    if entity.name and entity.name != entity.entity_id:
        return entity.name
    friendly = _friendly(states.get(entity.entity_id))
    if friendly and friendly != entity.entity_id:
        return friendly
    words = entity.entity_id.split(".", 1)[-1].replace("_", " ").strip()
    return words[:1].upper() + words[1:] if words else fallback


def _available(state: dict | None) -> bool:
    return bool(state) and state.get("state") not in ("unavailable", "unknown")


def _named_for(entity_id: str, state: dict | None, area_id: str, area_name: str) -> bool:
    """A player with no area that is plainly this room's ("Office Speaker", office_3)."""
    obj = entity_id.split(".", 1)[1]
    name = str(((state or {}).get("attributes") or {}).get("friendly_name") or "").lower()
    return obj == area_id or obj.startswith(f"{area_id}_") or name.startswith(area_name.lower())


def plan_room(
    *,
    area_id: str,
    area_name: str,
    area_entities: list,
    states: dict[str, dict],
    frigate_cameras: list[str],
    tv_rooms: set[str],
    registry: dict | None = None,
    panel_rooms: set[str] | None = None,
    camera_names: dict[str, str] | None = None,
    own_entities: list[str] | None = None,
) -> dict[str, Any]:
    """The room's candidates and scenes.

    `own_entities`: the relays and sensors of the room's own screens (a wall
    panel's relay, #148), as their admin linked them (`Panel.own_entities`).
    """
    registry = registry or {}
    panel_rooms = panel_rooms or set()

    def vehicle(entity_id: str) -> bool:
        info = registry.get(entity_id)
        return bool(info and info.platform in VEHICLE_PLATFORMS)

    def elsewhere(entity_id: str) -> bool:
        # Another room with its own panel has it (the kitchen's window AC).
        info = registry.get(entity_id)
        return bool(
            info and info.area_id and info.area_id != area_id and info.area_id in panel_rooms
        )

    mine = [e for e in area_entities if _usable(e) and not vehicle(e.entity_id)]
    by_domain: dict[str, list] = {}
    for entity in mine:
        by_domain.setdefault(entity.domain, []).append(entity)
    candidates: list[Candidate] = []

    # A room's lights, not its gadgets': a WLED lamp's per-segment entities
    # (`_segment_001`…) and a sensor's status LED (an Everything Presence
    # board's ESP32 LED) are not lights anybody switches from a wall.
    sensor_devices = {
        e.device_id
        for e in mine
        if e.device_id
        and e.domain == "binary_sensor"
        and e.device_class in ("occupancy", "motion", "presence")
    }
    lights = [
        e
        for e in by_domain.get("light", [])
        if not re.search(r"_segment_\d+$", e.entity_id) and e.device_id not in sensor_devices
    ]
    groups = [
        e
        for e in lights
        if isinstance(
            ((states.get(e.entity_id) or {}).get("attributes") or {}).get("entity_id"), list
        )
    ]
    members = [e.entity_id for e in lights if e not in groups]
    if lights:
        lead = groups[0].entity_id if groups else lights[0].entity_id
        if groups and not members:
            members = list(states[lead]["attributes"]["entity_id"])
        candidates.append(
            Candidate(
                "lights", "light", f"{area_name} lights", entity=lead, entities=members or [lead]
            )
        )

    covers = by_domain.get("cover", [])
    # The class can live in the registry or only in the state (an ESPHome door).
    garage = [
        e
        for e in covers
        if e.device_class in GARAGE_CLASSES
        or ((states.get(e.entity_id) or {}).get("attributes") or {}).get("device_class")
        in GARAGE_CLASSES
    ]
    blinds = [e for e in covers if e not in garage]
    if blinds:
        candidates.append(
            Candidate(
                "blinds",
                "cover",
                "Blinds",
                entity=blinds[0].entity_id,
                entities=[e.entity_id for e in blinds],
            )
        )
    for e in garage:
        candidates.append(
            Candidate(
                f"garage:{e.entity_id}",
                "cover",
                _display_name(e, states, "Garage"),
                entity=e.entity_id,
                entities=[e.entity_id],
            )
        )

    # Speakers: Music Assistant's players, in the area or plainly named for it.
    speakers = [k for k, v in states.items() if k.startswith("media_player.") and _is_speaker(v)]
    in_area = {e.entity_id for e in by_domain.get("media_player", [])}
    room_speakers = [
        k
        for k in sorted(speakers)
        if k in in_area
        or (
            not (registry.get(k) and registry[k].area_id)
            and _named_for(k, states.get(k), area_id, area_name)
        )
    ]
    for k in room_speakers:
        candidates.append(
            Candidate(
                f"speaker:{k}",
                "media",
                f"{area_name} speaker",
                entity=k,
                default=k == room_speakers[0],
            )
        )
    tvs = [
        e
        for e in by_domain.get("media_player", [])
        if e.entity_id not in speakers
        and _is_tv(e, states.get(e.entity_id))
        and _available(states.get(e.entity_id))
    ]
    for index, e in enumerate(tvs):
        candidates.append(
            Candidate(
                f"tv:{e.entity_id}",
                "media",
                _display_name(e, states, "TV"),
                entity=e.entity_id,
                tv_room=area_id if area_id in tv_rooms else None,
                default=index == 0,
            )
        )

    # Any other player in the room (a Cast or Sonos speaker Music Assistant does
    # not manage): a newcomer's speakers are rarely Music Assistant's yet. Offered,
    # and on by default only where the room has no Music Assistant speaker.
    players = [
        e
        for e in by_domain.get("media_player", [])
        if e.entity_id not in speakers
        and not _is_tv(e, states.get(e.entity_id))
        and _available(states.get(e.entity_id))
        and not _is_group(states.get(e.entity_id))
    ]
    for index, e in enumerate(players):
        candidates.append(
            Candidate(
                f"player:{e.entity_id}",
                "media",
                _display_name(e, states, "Speaker"),
                entity=e.entity_id,
                default=index == 0 and not room_speakers,
            )
        )

    room_climate = by_domain.get("climate", [])
    for e in room_climate:
        candidates.append(
            Candidate(f"climate:{e.entity_id}", "climate", "Heat", entity=e.entity_id)
        )
    if not room_climate:
        for k in sorted(k for k in states if k.startswith("climate.")):
            if vehicle(k) or elsewhere(k) or not _available(states.get(k)):
                continue
            candidates.append(Candidate(f"climate:{k}", "climate", "Heat", entity=k, default=False))
    for e in by_domain.get("fan", []):
        candidates.append(
            Candidate(
                f"fan:{e.entity_id}", "fan", _display_name(e, states, "Fan"), entity=e.entity_id
            )
        )
    timers = {e.entity_id for e in by_domain.get("timer", [])}
    if f"timer.{area_id}_timer" in states:
        timers.add(f"timer.{area_id}_timer")
    for k in sorted(timers):
        candidates.append(Candidate(f"timer:{k}", "timer", "Timer", entity=k))

    room_cams = {e.entity_id.split(".", 1)[1] for e in by_domain.get("camera", [])}
    for cam in frigate_cameras:
        candidates.append(
            Candidate(
                f"camera:{cam}",
                "camera",
                camera_label(cam, camera_names),
                camera=cam,
                default=cam in room_cams or cam == area_id,
            )
        )

    candidates.extend(_own_candidates(own_entities or [], candidates, states))

    scene_ids = {e.entity_id for e in by_domain.get("scene", [])}
    scene_ids |= {k for k in states if k.startswith(f"scene.{area_id}_")}
    scenes = [
        {"entity": s, "label": _scene_label(states.get(s), s, area_name)} for s in sorted(scene_ids)
    ]
    return {
        "candidates": [c.to_dict() for c in candidates],
        "_objects": candidates,
        "scenes": scenes,
        "default_scenes": default_scenes(scenes),
    }


# A screen's own entity as a tile, by its domain. A button press and an event
# have no state worth a tile: they are for Home Assistant's automations.
_OWN_TILE_KIND = {
    "light": "light",
    "switch": "entity",
    "fan": "fan",
    "cover": "cover",
    "climate": "climate",
    "sensor": "entity",
    "binary_sensor": "entity",
}


def _own_candidates(
    own_entities: list[str], existing: list[Candidate], states: dict[str, dict]
) -> list[Candidate]:
    """The room's screens' own relays and readings (#148), offered as tiles.

    Never picked for anybody (a relay may switch nothing, or the ceiling
    light), and never offered twice: one the room already has (its relay is
    in the room's light group) is left where it is.
    """
    taken = {c.entity for c in existing if c.entity}
    taken |= {entity for c in existing for entity in c.entities}
    out: list[Candidate] = []
    for entity_id in own_entities:
        kind = _OWN_TILE_KIND.get(entity_id.split(".", 1)[0])
        if kind is None or entity_id in taken or entity_id not in states:
            continue
        taken.add(entity_id)
        label = _friendly(states.get(entity_id)) or entity_id.split(".", 1)[1].replace(
            "_", " "
        ).capitalize()
        out.append(
            Candidate(
                f"own:{entity_id}",
                kind,
                label,
                entity=entity_id,
                entities=[entity_id] if kind in ("light", "cover") else [],
                default=False,
            )
        )
    return out


def default_scenes(scenes: list[dict[str, Any]]) -> list[str]:
    """Up to six, the everyday ones first; a room with few offers them all."""
    if len(scenes) <= MAX_DEFAULT_SCENES:
        return [s["entity"] for s in scenes]
    rank = {name: i for i, name in enumerate(SCENE_PREFERENCE)}
    ordered = sorted(scenes, key=lambda s: rank.get(s["label"].lower().replace(" ", ""), len(rank)))
    return [s["entity"] for s in ordered[:MAX_DEFAULT_SCENES]]


def _scene_label(state: dict | None, entity_id: str, area_name: str) -> str:
    name = ((state or {}).get("attributes") or {}).get("friendly_name") or entity_id.split(".", 1)[
        1
    ]
    if name.lower().startswith(area_name.lower()):
        name = name[len(area_name) :].strip()
    return name[:1].upper() + name[1:] if name else entity_id


def house_context(
    states: dict[str, dict],
    frigate_cameras: list[str],
    registry: dict | None = None,
    rooms: dict[str, str] | None = None,
    camera_names: dict[str, str] | None = None,
    sleep_entity: str | None = None,
    asleep_states: list[str] | None = None,
    drowsy_states: list[str] | None = None,
    car: dict[str, str] | None = None,
) -> dict[str, Any]:
    """What every window carries, whatever the room. `sleep_entity` is the house's own
    (Setup → Look → Night): a window's night follows it, in the house's own words for
    asleep and drowsy. `car`: the house's one car (ha/vehicles.py `house_car`), filled
    the way the TVs' car is; a board that already names one keeps it (build_config)."""
    registry = registry or {}

    def vehicle(entity_id: str) -> bool:
        info = registry.get(entity_id)
        return bool(info and info.platform in VEHICLE_PLATFORMS)

    rooms = rooms or {}

    def a_rooms(entity_id: str) -> bool:
        # In "Play on" only a speaker that is some room's: by HA area, or plainly
        # named for one. Music Assistant also exposes TVs ("Smart TV") as players.
        info = registry.get(entity_id)
        if info and info.area_id:
            return True
        return any(
            _named_for(entity_id, states.get(entity_id), rid, name) for rid, name in rooms.items()
        )

    speakers = sorted(
        k
        for k, v in states.items()
        if k.startswith("media_player.") and _is_speaker(v) and (not rooms or a_rooms(k))
    )
    # Garage doors open and close; they are not locks. A garage opener (ratgdo)
    # also exposes a lock that only locks out its remotes: shown under Locks as
    # "Garage Door  Unlock" it read as a door to unlock (2026-10-28). The door
    # itself goes with the locks as a door that opens; its lockout does not.
    def garage_door(entity_id: str) -> bool:
        info = registry.get(entity_id)
        cls = (info.device_class if info else None) or (
            (states.get(entity_id) or {}).get("attributes") or {}
        ).get("device_class")
        return entity_id.startswith("cover.") and (
            cls in GARAGE_CLASSES or (not cls and "garage" in entity_id)
        )

    garages = sorted(k for k in states if garage_door(k))
    garage_devices = {
        registry[k].device_id for k in garages if registry.get(k) and registry[k].device_id
    }

    def opener_lockout(entity_id: str) -> bool:
        info = registry.get(entity_id)
        if info and info.device_id:
            return info.device_id in garage_devices
        return bool(garages) and "garage" in entity_id

    locks = sorted(
        k for k in states if k.startswith("lock.") and not vehicle(k) and not opener_lockout(k)
    )
    # The lockout is still the house's switch for the remotes (the old boards had
    # it): it goes with the doors as what it is, never as a lock to unlock.
    lockouts = sorted(
        k for k in states if k.startswith("lock.") and not vehicle(k) and opener_lockout(k)
    )
    # Every thermostat and window unit, not a car's: the house menu's Heating &
    # cooling. Only the bedroom's window had one, as a tile (2026-10-29).
    climate = sorted(k for k in states if k.startswith("climate.") and not vehicle(k))
    # The doors and gates' contacts: whether one stands open. The old boards had them
    # ("Doors & gates"); the window left them out and an open gate read "All secure"
    # (2026-10-28). Not a car's doors (its platform), and not a template's
    # "debounced" copy of a sensor already listed.
    contacts = sorted(
        k
        for k, v in states.items()
        if k.startswith("binary_sensor.")
        and ((v or {}).get("attributes") or {}).get("device_class") in CONTACT_CLASSES
        and not vehicle(k)
        and "debounced" not in k
    )
    people = sorted(k for k in states if k.startswith("person."))

    # Each person's phone battery (the old Away page's gauges): the battery sensor
    # on the device of the tracker HA follows them by.
    def phone_battery(person: str) -> str | None:
        trackers = ((states.get(person) or {}).get("attributes") or {}).get("device_trackers") or []
        for tracker in trackers:
            info = registry.get(tracker)
            device = info.device_id if info else None
            on_device = sorted(
                k
                for k, v in registry.items()
                if device
                and k.startswith("sensor.")
                and v.device_id == device
                and (v.device_class == "battery" or k.endswith("_battery_level"))
                and k in states
            )
            by_name = f"sensor.{tracker.split('.', 1)[-1]}_battery_level"
            pick = next((k for k in on_device if k.endswith("_battery_level")), None) or (
                on_device[0] if on_device else (by_name if by_name in states else None)
            )
            if pick:
                return pick
        return None

    phones = [{"person": p, "entity": b} for p in people if (b := phone_battery(p))]
    # Home Assistant's weather first; Homeframe's own (standalone/) when it has none.
    house_weather = sorted(k for k in states if k.startswith("weather.") and not is_local(k))
    weather = house_weather[0] if house_weather else (
        LOCAL_WEATHER if LOCAL_WEATHER in states else None)
    # Homeframe's linked calendars that are for the screens, beside Home Assistant's.
    local_calendars = sorted(
        k for k in states if k.startswith("calendar.") and is_local(k)
        and (states[k].get("attributes") or {}).get("on_screens", True))
    house_calendars = [k for k in states if k.startswith("calendar.") and not is_local(k)]
    context: dict[str, Any] = {
        "speakers": {"entities": speakers},
        "cameras": [{"camera": c, "label": camera_label(c, camera_names)} for c in frigate_cameras],
        "locks": {"entities": locks + garages + contacts, "lockouts": {"entities": lockouts}},
        "climate": {"entities": climate},
        "people": {"entities": people, "phones": phones},
        # Google's shared "Family" calendar where the house has one, else its first.
        "calendars": (sorted(k for k in house_calendars if k.startswith("calendar.family"))
                      or sorted(house_calendars)[:1]) + local_calendars,
    }
    # No list in Home Assistant: the shopping list is Homeframe's own.
    house_lists = any(k.startswith("todo.") and not is_local(k) for k in states)
    if not house_lists and LOCAL_SHOPPING in states:
        context["todo"] = LOCAL_SHOPPING
    if weather:
        context["weather"] = {"entity": weather}
    if car and (car.get("battery") or car.get("range")):
        context["car"] = dict(car)
    leave_by = sorted(k for k in states if k.startswith("sensor.") and k.endswith("_leave_by"))
    if leave_by:
        context["morning"] = {"leave_by": {"entities": leave_by}}
    if sleep_entity and sleep_entity in states:
        context["night"] = {"entity": sleep_entity, "states": list(asleep_states or ["asleep"])}
        # Only a house whose helper says something else for drowsy carries it: the
        # screens' own default is "drowsy", and a board need not repeat it.
        if drowsy_states and list(drowsy_states) != ["drowsy"]:
            context["night"]["drowsy"] = list(drowsy_states)
    return context


def build_config(
    *,
    candidates: list[Candidate],
    picks: list[dict[str, Any]],
    scenes: list[dict[str, Any]],
    context: dict[str, Any],
    keep: dict[str, Any] | None = None,
    night_states: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """The window widget's config from the admin's picks (ordered, relabelled).
    `night_states`: the sleep entity's states that mean night in this room, when not the
    default (a bedroom's board template: from drowsy on)."""
    by_key = {c.key: c for c in candidates}
    tiles = [by_key[p["key"]].tile(p.get("label")) for p in picks if p.get("key") in by_key]
    tiles = tiles[:MAX_TILES]
    config: dict[str, Any] = {**context, "tiles": tiles, "scenes": scenes}
    if night_states and "night" in config:
        config["night"] = {**config["night"], "states": list(night_states)}
    # What the generator cannot know and the board already says wins: the
    # tablet's media mode and handheld tiles, the glance and rest choices, a
    # hand-tuned night, morning, weather or calendar. Built from scratch, a
    # republish dropped all but three of them (glance, rest, the curated camera
    # names) — the same loss as the board's own settings (2026-10-28). What HA
    # decides (tiles, scenes, speakers, doors, people) stays generated.
    generated = {"tiles", "scenes", "speakers", "locks", "people", "cameras", "climate"}
    for key, value in (keep or {}).items():
        if key not in generated:
            config[key] = value
    # Doors shown as status only (a starter board's, core/starter.py) stay so when
    # the board is republished: which doors is generated, whether they are buttons
    # is the board's own choice.
    kept_locks = (keep or {}).get("locks")
    if isinstance(kept_locks, dict) and kept_locks.get("read_only") and "locks" in config:
        config["locks"] = {**config["locks"], "read_only": True}
    # Cameras: the board's order for the ones it has, then any camera Frigate has
    # added since; the names always the house's (Connections → camera names), so
    # renaming a camera renames it on every board.
    # No list from Frigate (unreachable as the board was republished): the board's
    # cameras stay as they are rather than vanish.
    if keep and keep.get("cameras") and not config.get("cameras"):
        config["cameras"] = keep["cameras"]
    elif keep and keep.get("cameras"):
        house = {c["camera"]: c for c in config.get("cameras", [])}
        kept = [c["camera"] for c in keep["cameras"] if isinstance(c, dict) and c.get("camera")]
        ordered = [house[c] for c in kept if c in house]
        config["cameras"] = ordered + [c for k, c in house.items() if k not in kept]
    return config


def house_directory(
    states: dict[str, dict],
    registry: dict,
    rooms: dict[str, str],
    frigate_cameras: list[str],
    camera_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Who is where, for the voice brain and anything else that names rooms: every
    room (HA area) with its speakers, and the cameras under the household's names.
    The voice brain carried its own maps, and they disagreed with the panels'."""
    speakers = sorted(
        k for k, v in states.items() if k.startswith("media_player.") and _is_speaker(v)
    )

    def room_of(entity_id: str) -> str | None:
        info = registry.get(entity_id)
        if info and info.area_id in rooms:
            return info.area_id
        state = states.get(entity_id)
        named = (rid for rid, name in rooms.items() if _named_for(entity_id, state, rid, name))
        return next(named, None)

    return {
        "rooms": [
            {"id": rid, "name": name, "speakers": [s for s in speakers if room_of(s) == rid]}
            for rid, name in sorted(rooms.items())
        ],
        "cameras": [{"camera": c, "label": camera_label(c, camera_names)} for c in frigate_cameras],
    }
