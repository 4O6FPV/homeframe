"""The first run's "What do you have?": a short checklist instead of every feature.

A newcomer met the whole Features catalog (sixty features) to find out what to
turn on. The guide asks instead what the home has, a handful of plain things
(cameras, Plex, Music Assistant, calendars, photos, TVs, tablets, wall
screens, recipes), with what Home Assistant already shows ticked, and turns on
a starter set from the answers. Everything else stays where it was, opt in
under Features: an answer only ever turns features on, never off, so running
it on a house that already uses Homeframe takes nothing away.

The answers also decide which of the guide's connection steps are asked
(`steps`): nobody without Plex is asked for a Plex address.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.features import detect, registry
from homeframe.features.gates import FeatureGates
from homeframe.storage.json_store import RecordNotFound, StorageError

log = get_logger(__name__)

RECORD_ID = "starter_have"


@dataclass(frozen=True)
class Item:
    id: str
    #: Features turned on when it is ticked (only those the registry has).
    features: tuple[str, ...]
    #: The guide's connection steps it asks for (setup_progress STEP_IDS).
    steps: tuple[str, ...] = ()


#: The checklist, in the order the guide shows it. The words are the admin's
#: (admin/have.json `admin.have.<id>.*`).
ITEMS: tuple[Item, ...] = (
    Item("cameras", ("cameras",), ("frigate",)),
    Item("plex", ("watch_on_tv", "plex_rows"), ("media",)),
    Item("music", ("music", "music_mode", "tv_music"), ("music",)),
    Item("calendars", ("calendar", "trips")),
    Item("photos", (), ("immich",)),
    Item("tvs", ("tv_app", "tv_buttons", "tv_remote")),
    Item("tablets", ("tablet_app",)),
    Item("walls", ("wall_screens",)),
    Item("recipes", ("recipes", "meal_plan"), ("mealie",)),
)
BY_ID = {item.id: item for item in ITEMS}

#: Home Assistant's basics: each turned on when Home Assistant has the thing
#: (the dependency, detected), with no question asked.
BASICS: tuple[tuple[str, str | None], ...] = (
    ("weather", "ha_weather"),
    ("todo_lists", "ha_todo"),
    ("thermostat", "climate"),
    ("blinds", "covers"),
    ("vacuum", "vacuum_integration"),
    ("alarms", None),
    ("morning_brief", None),
    ("rules", None),
    ("network_discovery", None),
)
#: What the basics report as found, for the checklist's "Found in Home Assistant".
BASIC_THINGS: tuple[tuple[str, str], ...] = (
    ("lights", "light"),
    ("climate", "climate"),
    ("covers", "cover"),
    ("media", "media_player"),
    ("weather", "weather"),
    ("todo", "todo"),
    ("people", "person"),
    ("locks", "lock"),
)


def _check(probe: detect.Probe, method: str, **params: Any) -> bool:
    try:
        return bool(detect.METHODS[method](probe, params))
    except Exception:  # noqa: BLE001 - unknown is not detected
        return False


def _found_on_network(probe: detect.Probe, kind: str) -> bool:
    """What "Found on your network" last heard (never a new look from here)."""
    app = getattr(probe.request, "app", None)
    finder = getattr(getattr(app, "state", None), "found_on_network", None)
    last = getattr(finder, "_last", None)
    return bool(last and any(getattr(d, "kind", None) == kind for d in last.devices))


def detected(probe: detect.Probe) -> dict[str, bool]:
    """Which items the home plainly has, from what the server already knows."""
    screens = probe.screens or []

    def screen(kind: str) -> bool:
        return any(s.get("kind") == kind for s in screens)

    return {
        "cameras": _check(probe, "ha_integration", domain="frigate")
        or _check(probe, "service_record", record="frigate"),
        "plex": _check(probe, "ha_integration", domain="plex")
        or _check(probe, "setting_set", any_keys=["seasons.plex_url", "plex.token"]),
        "music": _check(probe, "ha_integration", domain="music_assistant")
        or _check(probe, "service_record", record="music"),
        "calendars": _check(probe, "ha_entity_domain", domain="calendar"),
        "photos": _check(probe, "ha_integration", domain="immich")
        or _check(probe, "service_record", record="immich"),
        "tvs": _check(probe, "ha_integration", domains=["androidtv", "androidtv_remote"])
        or screen("tv")
        or _found_on_network(probe, "tv"),
        "tablets": screen("tablet") or _found_on_network(probe, "tablet"),
        "walls": screen("wall"),
        "recipes": _check(probe, "ha_integration", domain="mealie")
        or _check(probe, "service_record", record="mealie"),
    }


def _basics(probe: detect.Probe) -> list[dict[str, Any]]:
    reg = detect._registry(probe)
    if reg is None:
        return []
    out = []
    for thing, domain in BASIC_THINGS:
        count = len([e for e in reg.search(domains=[domain]) if not getattr(e, "disabled", False)])
        if count:
            out.append({"id": thing, "count": count})
    return out


def _record(collection: Any) -> dict[str, Any] | None:
    try:
        return dict(collection.get(RECORD_ID))
    except (RecordNotFound, StorageError):
        return None


def checklist(probe: detect.Probe, collection: Any) -> dict[str, Any]:
    found = detected(probe)
    saved = _record(collection)
    chosen = set(saved["chosen"]) if saved else {i for i, yes in found.items() if yes}
    return {
        "items": [
            {
                "id": item.id,
                "detected": found[item.id],
                "chosen": item.id in chosen,
                "features": list(item.features),
                "steps": list(item.steps),
            }
            for item in ITEMS
        ],
        "basics": _basics(probe),
        "saved": saved is not None,
        "steps": steps_for(chosen, _has_mqtt(probe)),
    }


def steps_for(chosen: set[str], mqtt: bool = False) -> list[str]:
    """The guide's connection steps these answers ask for; MQTT only for a home
    whose Home Assistant has a broker already (it is no newcomer's question)."""
    steps = [step for item in ITEMS if item.id in chosen for step in item.steps]
    return [*steps, "mqtt"] if mqtt else steps


def _has_mqtt(probe: detect.Probe) -> bool:
    return _check(probe, "ha_integration", domain="mqtt") or _check(
        probe, "service_record", record="mqtt"
    )


def apply(
    probe: detect.Probe, collection: Any, gates: FeatureGates, chosen: list[str]
) -> dict[str, Any]:
    """Keep the answers and turn on the starter set: what was ticked, and the
    basics Home Assistant has. Only ever on: nothing already on is turned off."""
    reg = registry.load()
    gates.migrate(probe.ctx, reg)
    picked = [i for i in chosen if i in BY_ID]
    wanted: list[str] = []
    for item_id in picked:
        wanted += list(BY_ID[item_id].features)
    deps = detect.dependency_states(probe, reg)
    for feature_id, dep_id in BASICS:
        if dep_id is None or (dep_id in deps and deps[dep_id].state != "missing"):
            wanted.append(feature_id)
    turned_on = []
    for feature_id in dict.fromkeys(wanted):
        feature = reg.feature(feature_id)
        if feature is None or feature.tier == "core" or feature.opt_in or gates.enabled(feature):
            continue
        gates.set(feature, True)
        turned_on.append(feature_id)
    collection.put(RECORD_ID, {"id": RECORD_ID, "chosen": picked})
    log.info("starter_features", chosen=picked, turned_on=turned_on)
    return {
        "chosen": picked,
        "turned_on": turned_on,
        "steps": steps_for(set(picked), _has_mqtt(probe)),
    }
