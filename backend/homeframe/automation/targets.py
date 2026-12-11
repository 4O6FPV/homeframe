"""Which screens an action reaches: rooms, screen ids, or every screen.

Walls and tablets (the panel store) and TVs (the TV hub's store) keep separate
ids, and a room's wall and its TV are often both named after the room, so a
TV is `tv:<id>` here. These used to live in api/integration.py; every way in
now shares them (automation/core.py).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

TV_SCREEN = "tv:"


def rooms_or_all(rooms: list[str]) -> list[str]:
    cleaned = [r.strip().lower() for r in rooms if r and r.strip()]
    return cleaned or ["all"]


def clean_rooms(rooms: list[str]) -> list[str]:
    return [r.strip().lower() for r in rooms if r and r.strip()]


def tv_rows() -> list[dict[str, Any]]:
    from homeframe.tv import store as tv_store

    try:
        return tv_store.q("select * from tvs")
    except Exception:  # noqa: BLE001 - no TV store on this server is no TVs
        return []


def split_screens(ctx: Any, screens: list[str]) -> tuple[list[str], list[str]]:
    """Screen ids → (wall/tablet ids, TV ids). `tv:<id>` is a TV; a bare id is
    a wall or tablet, else a TV of that id (an id typed in YAML)."""
    tv_ids = {row["id"] for row in tv_rows()}
    panel_ids = {panel.id for panel in ctx.panels.list()}
    walls: list[str] = []
    tvs: list[str] = []
    for screen in screens:
        if screen.startswith(TV_SCREEN):
            tvs.append(screen[len(TV_SCREEN):])
        elif screen in panel_ids or screen not in tv_ids:
            walls.append(screen)
        else:
            tvs.append(screen)
    return walls, tvs


async def to_tvs(
    ctx: Any, action: str, data: dict[str, Any], targets: list[str] | None
) -> list[str]:
    """One command to the TVs in `targets` (rooms or TV ids; None is every TV),
    over the hub Home Assistant's `homeframe_command` events reach them by."""
    from homeframe.tv.pubsub import hub

    message = {"type": "command", "id": uuid.uuid4().hex[:12], "action": action, "data": data}
    try:
        return await hub.broadcast(message, targets)
    except Exception:  # noqa: BLE001 - the walls already have it; a TV miss is logged
        log.exception("automation_tv_command_failed", action=action)
        return []


def panel_kind(panel: Any) -> str:
    if getattr(panel, "frame", None) is not None:
        return "frame"
    if panel.kind in ("fully", "kiosk") or panel.platform in ("android", "ios"):
        return "tablet"
    return "wall"


def panel_sensors(ctx: Any, panel: Any) -> dict[str, Any] | None:
    """What a tablet running the Homeframe app senses, for Home Assistant's
    entities where MQTT discovery does not already make them: only the
    readings the app has given, so a tablet with no light sensor has no
    `illuminance` and a Pi has no sensors at all.

    `battery` (%), `plugged`, `charging`, `battery_temperature` (°C),
    `illuminance` (lux; whole lux, a tenth under ten), `motion` (only for a
    tablet whose camera is ever open; with it `motion_started`, the time
    motion last began, once it has) and `proximity` (only for a tablet that
    has said what its proximity sensor reads)."""
    android = panel.android
    if android is None or panel.platform != "android":
        return None

    def said(key: str) -> Any:
        # A record loaded via model_construct carries a plain dict here.
        return android.get(key) if isinstance(android, dict) else getattr(android, key, None)

    out: dict[str, Any] = {}
    for key, field in (
        ("battery", "battery"),
        ("plugged", "plugged"),
        ("charging", "charging"),
        ("battery_temperature", "battery_temp_c"),
    ):
        if said(field) is not None:
            out[key] = said(field)
    if said("light_lux") is not None:
        lux = float(said("light_lux"))
        out["illuminance"] = round(lux, 1) if lux < 10 else round(lux)
    heard = getattr(ctx.mqtt, "motion", None)
    motion = heard(panel) if callable(heard) else None
    if motion is not None:
        out["motion"] = bool(motion)
        # When it last began (this run of the server): a value that changed
        # is one more motion, for the integration's motion event.
        began = getattr(ctx.mqtt, "motion_started", None)
        started = began(panel) if callable(began) else None
        if started:
            out["motion_started"] = started
    heard = getattr(ctx.mqtt, "proximity", None)
    near = heard(panel) if callable(heard) else None
    if near is not None:
        out["proximity"] = bool(near)
    return out or None


def _watch(ctx: Any, panel: Any) -> dict[str, Any] | None:
    service = getattr(ctx, "wall_watch", None)
    served = service.served(panel) if service is not None else None
    if served is None:
        return None
    return {**served, "playing": service.session(panel.id)}


def screens_listing(ctx: Any) -> dict[str, Any]:
    """Every screen — walls, tablets and TVs — with its room and whether it is
    up, and the house's rooms."""
    from homeframe.automation.frames import library_albums
    from homeframe.core import frames

    rooms = {room.id: room.name for room in ctx.panels.list_rooms()}
    mqtt = bool(getattr(ctx.mqtt, "connected", False))
    out: list[dict[str, Any]] = []
    for panel in ctx.panels.list():
        out.append({
            "id": panel.id,
            "name": panel.name,
            "kind": panel_kind(panel),
            "room": panel.room_id,
            "room_name": rooms.get(panel.room_id or ""),
            "online": panel.is_online,
            "screen": panel.screen_state,
            # Its entities are already in Home Assistant over MQTT discovery.
            "mqtt": mqtt,
            # A Frame's state: paused, which album (core/frames.py). None on
            # every other screen; Home Assistant adds the Frame's controls
            # (next, previous, pause, album) only where this is set.
            "frame": frames.status(ctx, panel),
            # A tablet's own sensors (the Homeframe app's report): battery,
            # charging, the room's light, motion. None where there are none.
            "sensors": panel_sensors(ctx, panel),
            # Video on the screen itself (#234): set only where the screen may
            # play it; Home Assistant adds a media player there, with what
            # it is playing now (`playing`, or None).
            "watch": _watch(ctx, panel),
        })
    from homeframe.tv import activity, screen_watch
    from homeframe.tv.pubsub import hub

    for tv in tv_rows():
        try:
            state = json.loads(tv.get("state") or "{}") or {}
        except ValueError:
            state = {}
        tv_on = screen_watch.current.get(tv["id"])
        screen = (
            "off" if tv_on is False
            else "screensaver" if state.get("screensaver_active")
            else "on" if tv_on else None
        )
        out.append({
            "id": f"{TV_SCREEN}{tv['id']}",
            "name": tv["name"],
            "kind": "tv",
            "room": tv["room"],
            "room_name": rooms.get(tv["room"]),
            "online": hub.online(tv["id"]),
            "screen": screen,
            "version": tv.get("app_version") or None,
            # Only the TV set's power is published over MQTT, never the app.
            "mqtt": False,
            # What it is doing (tv/activity.py); the `homeframe_tv_activity`
            # event carries each change as it happens.
            "activity": {
                k: v for k, v in (activity.for_tv(tv["id"]) or {}).items() if k != "updated"
            } or None,
        })
    return {
        "screens": out,
        "rooms": [{"id": room_id, "name": name} for room_id, name in sorted(rooms.items())],
        # The picture library's albums, for a Frame's album picker.
        "albums": library_albums(),
    }
