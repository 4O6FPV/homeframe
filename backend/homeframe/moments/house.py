"""What the guest and morning moments read of the house, and their one action.

Everything here is found from Homeframe's own rooms and Home Assistant's
registry: a room's lights are the `light` entities in its area, its motion is
the area's motion, occupancy and presence sensors and the sensors the room
names as its own. Nothing names a house.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

SUN = "sun.sun"
MOTION_CLASSES = frozenset({"motion", "occupancy", "presence"})
_ON = frozenset({"on", "home", "detected"})


def _entities(ctx: Any) -> list[Any]:
    snapshot = getattr(getattr(ctx, "registry", None), "snapshot", None)
    return list((getattr(snapshot, "entities", None) or {}).values())


def room_lights(ctx: Any, room: str | None) -> list[str]:
    """The lights in `room`'s area (none hidden or disabled)."""
    if not room:
        return []
    return sorted(e.entity_id for e in _entities(ctx)
                  if e.domain == "light" and e.area_id == room
                  and not e.disabled and not getattr(e, "hidden", False))


def _own_sensors(ctx: Any, room: str) -> list[str]:
    """The binary sensors the room itself names as "someone is here" (its
    `occupancy_sources`), whatever area Home Assistant has them in."""
    get_room = getattr(getattr(ctx, "panels", None), "get_room", None)
    try:
        found = get_room(room) if get_room is not None else None
    except Exception:  # noqa: BLE001 - an unreadable room names no sensors
        return []
    return [e for e in getattr(found, "occupancy_sources", None) or []
            if isinstance(e, str) and e.startswith("binary_sensor.")]


def room_motion(ctx: Any, room: str | None) -> list[str]:
    """`room`'s motion, occupancy and presence sensors: those in its area, and
    the ones the room names as its own (a sensor Home Assistant keeps in
    another area, or in none)."""
    if not room:
        return []
    area = {e.entity_id for e in _entities(ctx)
            if e.domain == "binary_sensor" and e.area_id == room and not e.disabled
            and (e.device_class or "") in MOTION_CLASSES}
    return sorted(area | set(_own_sensors(ctx, room)))


def state_of(ctx: Any, entity_id: str) -> dict[str, Any] | None:
    states = getattr(ctx, "states", None)
    try:
        return states.get(entity_id) if states is not None else None
    except Exception:  # noqa: BLE001 - an unreadable state is unknown
        return None


def any_on(ctx: Any, entity_ids: Iterable[str]) -> bool:
    return any(str((state_of(ctx, e) or {}).get("state") or "").lower() in _ON for e in entity_ids)


def is_dark(ctx: Any) -> bool | None:
    """Is it dark out: the sun below the horizon (Home Assistant's `sun.sun`).
    None when the house has no sun to ask."""
    state = state_of(ctx, SUN)
    if state is None:
        return None
    value = str(state.get("state") or "")
    if value == "below_horizon":
        return True
    if value == "above_horizon":
        return False
    return None


def _stamp(value: Any) -> float | None:
    """One of Home Assistant's times, in seconds since the epoch: a number on
    the live stream, ISO text elsewhere."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def changed_at(state: dict[str, Any] | None) -> float | None:
    """When a state last changed (on to off, off to on), in seconds since the epoch."""
    return _stamp((state or {}).get("last_changed"))


def updated_at(state: dict[str, Any] | None) -> float | None:
    """When anything about a state last changed: the state itself or one of its
    attributes (a light dimmed or recolored). The live stream sends only the
    one that moved, so it is the later of the two."""
    state = state or {}
    stamps = [t for t in (_stamp(state.get("last_changed")), _stamp(state.get("last_updated")))
              if t is not None]
    return max(stamps) if stamps else None


def context_user(state: dict[str, Any] | None) -> str | None:
    """The person behind a state's last change, as Home Assistant's context
    says: their user id, "" when the change had no person (an automation, an
    integration, a wall switch), None when the state carries no context."""
    context = (state or {}).get("context")
    if not isinstance(context, dict):
        return None
    return str(context.get("user_id") or "")


def is_on(ctx: Any, entity_id: str) -> bool:
    return str((state_of(ctx, entity_id) or {}).get("state") or "").lower() in _ON


async def lights_on(ctx: Any, lights: list[str], *, caller: str, brightness: int = 60) -> bool:
    """Turn `lights` on at `brightness`%. True when Home Assistant did it."""
    services = getattr(ctx, "services", None)
    if services is None or not lights:
        return False
    try:
        result = await services.call(
            "light", "turn_on", service_data={"brightness_pct": brightness},
            target={"entity_id": lights}, caller=caller,
        )
    except Exception as exc:  # noqa: BLE001 - refused before Home Assistant (a limit, a profile)
        log.info("moment_lights_refused", caller=caller, error=str(exc)[:200])
        return False
    ok = bool(getattr(result, "ok", False))
    if not ok:
        log.info("moment_lights_failed", caller=caller, error=getattr(result, "error", ""))
    return ok


async def lights_off(ctx: Any, lights: list[str], *, caller: str) -> bool:
    """Turn `lights` off. True when Home Assistant did it."""
    services = getattr(ctx, "services", None)
    if services is None or not lights:
        return False
    try:
        result = await services.call("light", "turn_off", target={"entity_id": lights},
                                     caller=caller)
    except Exception as exc:  # noqa: BLE001 - refused before Home Assistant (a limit, a profile)
        log.info("moment_lights_refused", caller=caller, error=str(exc)[:200])
        return False
    ok = bool(getattr(result, "ok", False))
    if not ok:
        log.info("moment_lights_failed", caller=caller, error=getattr(result, "error", ""))
    return ok


def kitchen(ctx: Any, chosen: str = "") -> str | None:
    """The house's kitchen: the room chosen, else the one called Kitchen."""
    rooms = {room.id: room.name for room in ctx.panels.list_rooms()}
    if chosen:
        return chosen if chosen in rooms else None
    for room_id, name in sorted(rooms.items()):
        if "kitchen" in room_id.lower() or "kitchen" in str(name).lower():
            return room_id
    return None
