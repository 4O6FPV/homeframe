"""What a new TV starts with, read from the house rather than written in code.

The room's lights (the Lights button and its long-press list), its speaker,
its thermostat and a few of its controls come from Home Assistant's areas; the
calendars and the weather from Home Assistant's entities. Its cameras are
Frigate's, read each time a config is sent (`frigate_cameras`, and
config.effective_cameras for a TV that shows only some), and so are the
addresses a TV streams and snapshots them from (`camera_addresses`), so every
TV follows Frigate, whenever it was made.
The entities its info lines read (`house_entities`: people, the house's one lock,
a garage door by its device class) come from Home Assistant too, both for a new
TV and, for the roles a TV has not set, each time a config is sent
(tv_api.bundle_for); what only an entity's name suggests is offered to the editor
(`suggested_entities`) and never sent unasked; so do
its music card's speakers and whether its room has a voice assistant
(`room_settings`).
Anything the house does not have stays empty, and the editor fills the rest.
A TV can also start as a copy of another one (`config.copied_config`).
"""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote, urlsplit

from homeframe.core.logging import get_logger
from homeframe.ha import vehicles
from homeframe.ha.local import is_local
from homeframe.tv.config import qa

log = get_logger(__name__)

# go2rtc's RTSP restream port, which Frigate exposes beside its web port.
GO2RTC_RTSP_PORT = 8554
# Frigate's snapshots and events for a TV, through this server (tv_api.py), when
# Frigate asks for a sign-in a TV does not have.
TV_FRIGATE_PATH = "/api/tv/frigate"
NO_FRIGATE_MESSAGE = "Cameras need Frigate: connect it in the admin, under Connections."
#: The same, as a key a TV words in its own language (`camera_message_key`, #240):
#: the English above stays for a TV app from before then.
NO_FRIGATE_KEY = "no_frigate"
QUICK_CONTROL_DOMAINS = ("light", "fan", "cover", "scene")


def _room_facts(registry: Any, room: str) -> dict[str, Any]:
    # Settings and diagnostics are not controls anybody reaches for from a sofa.
    entities = [e for e in registry.entities_in_area(room) if not e.entity_category]
    by_domain: dict[str, list[Any]] = {}
    for entity in sorted(entities, key=lambda e: e.entity_id):
        by_domain.setdefault(entity.domain, []).append(entity)
    lights = [e.entity_id for e in by_domain.get("light", [])]
    # A Music Assistant player before a TV's own media player: music is what
    # the TV's speaker row plays.
    players = sorted(
        by_domain.get("media_player", []), key=lambda e: e.platform != "music_assistant"
    )
    facts: dict[str, Any] = {
        "room_lights": lights,
        "music_player": players[0].entity_id if players else "",
        "climate_entity": next((e.entity_id for e in by_domain.get("climate", [])), ""),
        "quick_controls": [
            e.entity_id for domain in QUICK_CONTROL_DOMAINS for e in by_domain.get(domain, [])
        ][:3],
    }
    # The one button that needs nothing from Home Assistant but the room's lights.
    if lights:
        facts["quick_actions"] = [qa("Lights", "lights_toggle", "bulb")]
    return facts


def _house_facts(registry: Any) -> dict[str, Any]:
    def found(domain: str) -> list[str]:
        # Home Assistant's own first: Homeframe's (`weather.homeframe`) is the fallback.
        return sorted(
            (e.entity_id for e in registry.search(domains=[domain], include_local=True)),
            key=lambda entity_id: (is_local(entity_id), entity_id),
        )

    calendars, weather = found("calendar"), found("weather")
    return {"calendars": calendars, "weather_entity": weather[0] if weather else ""}


def house_entities(registry: Any) -> dict[str, Any]:
    """What the TV's info lines can read, found in Home Assistant without a guess:
    everyone in its person registry, the lock when the house has exactly one, a cover
    Home Assistant calls a garage door (device class `garage`), the car when it has
    exactly one (ha/vehicles.py). Anything that would
    need a guess from an entity's name is a suggestion instead (`suggested_entities`),
    which the editor offers and a TV is never sent on its own (config.ENTITY_ROLES)."""
    if registry is None or not getattr(registry, "is_synced", False):
        return {}
    locks = _domain(registry, "lock")
    garage = next(
        (e for e in _domain(registry, "cover") if getattr(e, "device_class", None) == "garage"),
        None,
    )
    cars = vehicles.readable(registry)
    found: dict[str, Any] = {
        "people": [e.entity_id for e in _domain(registry, "person")],
        "front_lock": locks[0].entity_id if len(locks) == 1 else "",
        "garage_door": garage.entity_id if garage else "",
        # The car when the house has exactly one (ha/vehicles.py); with several,
        # the editor's picker chooses (GET /api/tv-hub/vehicles).
        "car": cars[0].tv_role() if len(cars) == 1 else {},
    }
    return {role: value for role, value in found.items() if value}


def suggested_entities(registry: Any) -> dict[str, Any]:
    """The roles Home Assistant's entity names suggest, for the editor to offer:
    the lock with "front" in its name, a cover with "garage" in its id, the helper
    for each routine (an input_datetime with "alarm", "_fed" or "severe_weather", an
    input_boolean with "guest", ...), the timer named for the kitchen. Guesses, so
    they are only ever a suggestion the admin accepts (they used to be filled in on
    every TV, which suited one house's names and nobody else's)."""
    if registry is None or not getattr(registry, "is_synced", False):
        return {}

    def named(entity: Any, word: str) -> bool:
        return (
            word in entity.entity_id.lower() or word in (getattr(entity, "name", "") or "").lower()
        )

    def only(name: str, word: str) -> str:
        found = [e.entity_id for e in _domain(registry, name) if word in e.entity_id]
        return found[0] if len(found) == 1 else ""

    locks = _domain(registry, "lock")
    front = next((e for e in locks if named(e, "front")), locks[0] if locks else None)
    garage = next(
        (e for e in _domain(registry, "cover")
         if getattr(e, "device_class", None) == "garage" or "garage" in e.entity_id),
        None,
    )
    timers = [e.entity_id for e in _domain(registry, "timer")]
    suggested: dict[str, Any] = {
        **house_entities(registry),
        "front_lock": front.entity_id if front else "",
        "garage_door": garage.entity_id if garage else "",
        "alarms": [e.entity_id for e in _domain(registry, "input_datetime")
                   if "alarm" in e.entity_id],
        "guest_mode": only("input_boolean", "guest"),
        "packages": only("input_number", "package"),
        "pets_fed": only("input_datetime", "_fed"),
        "severe_weather": only("input_datetime", "severe_weather"),
        "plex_new": only("sensor", "plex_new"),
        "plex_watchlist": only("sensor", "plex_watchlist"),
        "quick_timer": next((t for t in timers if "kitchen" in t), timers[0] if timers else ""),
    }
    return {role: value for role, value in suggested.items() if value}


def _domain(registry: Any, name: str) -> list[Any]:
    return sorted(registry.search(domains=[name]), key=lambda e: e.entity_id)


def room_settings(registry: Any, room: str) -> dict[str, Any]:
    """What a TV in `room` reads that Home Assistant can tell, for the settings the TV has
    not made its own (config.DISCOVERED): Music Assistant's players for the music card, and
    the Music Assistant server they are on; whether the room has a voice assistant (the
    search screen's "Ask the speaker")."""
    if registry is None or not getattr(registry, "is_synced", False):
        return {}
    music = sorted(
        (e for e in registry.search(domains=["media_player"]) if e.platform == "music_assistant"),
        key=lambda e: e.entity_id,
    )
    entries = [e.config_entry_id for e in music if e.config_entry_id]
    return {
        "music_players": [e.entity_id for e in music],
        "ma_entry": entries[0] if entries else "",
        "voice_search": bool(room) and any(
            e.domain == "assist_satellite" for e in registry.entities_in_area(room)
        ),
    }


# Home Assistant's registry, the Frigate connection and its client, bound at startup
# (tv/server.py): what `found_entities`, `found_settings` and `frigate_cameras` read.
_registry: Any = None
_frigate_config: Any = None
_frigate: Any = None
# How long a config waits for Frigate's camera list when the server has none yet.
CAMERAS_SECONDS = 5.0


def bind(registry: Any, frigate_config: Any = None, frigate: Any = None) -> None:
    global _registry, _frigate_config, _frigate
    _registry = registry
    _frigate_config = frigate_config
    _frigate = frigate


def synced() -> bool:
    """Whether the bound registry has loaded: before that nothing can be found."""
    return _registry is not None and bool(getattr(_registry, "is_synced", False))


def found_settings(room: str) -> dict[str, Any]:
    """The settings a TV in `room` is sent from the house unless it has its own:
    `room_settings` from the bound registry (none before Home Assistant has synced) and
    `camera_addresses` from the Frigate connection."""
    found: dict[str, Any] = {}
    try:
        found.update(room_settings(_registry, room))
    except Exception as exc:  # noqa: BLE001 - a TV still gets its config without them
        log.info("tv_defaults_room_unavailable", error=str(exc))
    try:
        found.update(camera_addresses(_frigate_config))
    except Exception as exc:  # noqa: BLE001 - as above: no cameras is a working config
        log.info("tv_defaults_cameras_unavailable", error=str(exc))
    return found


def found_entities() -> dict[str, Any]:
    """`house_entities` from the bound registry; empty before Home Assistant has synced."""
    try:
        return house_entities(_registry)
    except Exception as exc:  # noqa: BLE001 - a TV still gets its config without them
        log.info("tv_defaults_entities_unavailable", error=str(exc))
        return {}


def camera_addresses(frigate_config: Any) -> dict[str, str]:
    """Where a TV reaches Frigate (config.FROM_FRIGATE), from its connection: snapshots
    from its API, streams from the go2rtc it ships on the same host. Both empty without
    a connection: a TV then shows no camera connection rather than guessing one, and
    `camera_message` says why.

    go2rtc's RTSP login, when the house turned one on, goes in the stream address
    (`rtsp://user:pass@host:port`, which the TV's player signs in with), and its
    port is the connection's (8554 unless moved). A Frigate that asks for a sign-in
    of its own cannot be read by a TV directly, so its snapshots and events come
    through this server instead (`TV_FRIGATE_PATH`, relative: the TV puts its server
    in front and signs the request with its token)."""
    connection = frigate_config.get() if frigate_config is not None else None
    if connection is None:
        return {"camera_stream_base": "", "camera_snapshot_base": "",
                "camera_message": NO_FRIGATE_MESSAGE, "camera_message_key": NO_FRIGATE_KEY}
    base = connection.base_url.rstrip("/")
    host = urlsplit(base).hostname or ""
    if ":" in host:
        host = f"[{host}]"
    port_of = getattr(frigate_config, "rtsp_port", None)
    port = port_of() if callable(port_of) else GO2RTC_RTSP_PORT
    login_of = getattr(frigate_config, "rtsp_credentials", None)
    login = login_of() if callable(login_of) else None
    userinfo = f"{quote(login[0], safe='')}:{quote(login[1], safe='')}@" if login else ""
    signed_in_of = getattr(frigate_config, "credentials", None)
    signed_in = bool(signed_in_of() if callable(signed_in_of) else None)
    return {
        "camera_snapshot_base": TV_FRIGATE_PATH if signed_in else f"{base}/api",
        "camera_stream_base": f"rtsp://{userinfo}{host}:{port}",
        "camera_message": "",
        "camera_message_key": "",
    }


def live_base() -> str:
    """Where a TV asks for a camera's live video as HLS (`<base>/<camera>/live.m3u8`,
    tv/frigate_proxy.py): this server, relative, when there is a Frigate connection and
    the ffmpeg that repackages its streams; empty when not, and the TV keeps to stills.
    Only an Apple TV reads it: an Android TV plays `camera_stream_base` (RTSP) itself."""
    if _frigate_config is None or _frigate_config.get() is None or _frigate is None:
        return ""
    hls = getattr(_frigate, "hls", None)
    return TV_FRIGATE_PATH if hls is not None and hls.available() else ""


async def frigate_cameras() -> list[str] | None:
    """The cameras Frigate has on, in its order: empty without a Frigate connection,
    None when Frigate has not answered since the server started (config.effective_cameras
    then keeps a TV's chosen list). The client's cached list when it has one, so sending
    a config never waits on Frigate once it has answered; a fetch that outlasts
    CAMERAS_SECONDS carries on, and the client says when it lands (tv/server.py)."""
    if _frigate_config is None or _frigate_config.get() is None or _frigate is None:
        return []
    cached = _frigate.cached_cameras()
    if cached is None:
        fetch = asyncio.ensure_future(_frigate.cameras())
        # Read here, so a fetch that outlasts the wait and fails is not logged as unread.
        fetch.add_done_callback(lambda done: done.cancelled() or done.exception())
        try:
            cached = await asyncio.wait_for(asyncio.shield(fetch), CAMERAS_SECONDS)
        except Exception as exc:  # noqa: BLE001 - Frigate down: a TV keeps what it chose
            log.info("tv_defaults_cameras_unavailable", error=str(exc))
            return None
    return [camera.name for camera in cached if camera.enabled]


async def gather(ctx: Any, room: str) -> dict[str, Any]:
    """Everything the house can tell a new TV in `room`; empty parts are left to the editor."""
    facts: dict[str, Any] = {}
    registry = getattr(ctx, "registry", None)
    if registry is not None and registry.is_synced:
        facts.update(_house_facts(registry))
        facts.update(_room_facts(registry, room))
        facts["entities"] = house_entities(registry)
    elif registry is not None:
        # No Home Assistant: Homeframe's own calendars and weather (standalone/).
        facts.update({k: v for k, v in _house_facts(registry).items() if v})
    return facts
