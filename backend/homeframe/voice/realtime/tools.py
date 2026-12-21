"""The tools a realtime model is given (#241), the same for every provider.

Three, all decided by gate.py before anything happens:

- `find_devices(query)`: names of things the speaker may switch, matched by
  name or room. The model never sees a list of the whole house, and nothing
  the speaker may not switch is listed.
- `control_device(entity_id, action, brightness_pct?)`.
- `get_state(entity_id)`.

`TOOLS` is written once as JSON Schema; providers.py turns it into each
provider's own shape.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeframe.voice.realtime.gate import HOUSE_DOMAINS

ACTIONS: tuple[str, ...] = ("turn_on", "turn_off", "toggle", "open", "close", "lock",
                            "unlock", "arm_home", "arm_away", "disarm")

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "find_devices",
        "description": ("Find lights and other devices the person speaking may control, "
                        "by name or room. Call this before control_device when you "
                        "don't know the device's entity_id."),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string",
                                     "description": "A name or a room, like 'kitchen'."}},
            "required": ["query"],
        },
    },
    {
        "name": "control_device",
        "description": "Switch one device on or off, open or close it, or dim a light.",
        "parameters": {
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "action": {"type": "string", "enum": list(ACTIONS)},
                "brightness_pct": {"type": "integer", "minimum": 0, "maximum": 100},
            },
            "required": ["entity_id", "action"],
        },
    },
    {
        "name": "get_state",
        "description": "Whether a device is on, off, open or closed, or a sensor's value.",
        "parameters": {
            "type": "object",
            "properties": {"entity_id": {"type": "string"}},
            "required": ["entity_id"],
        },
    },
)
#: What the model is told, for one screen.
INSTRUCTIONS = (
    "You are the voice assistant of a home, speaking from a screen called "
    "{screen}{room}. Answer in one or two short sentences, in a warm, plain voice. "
    "To switch something, call find_devices if you don't know its entity_id, then "
    "control_device. When a tool answers with ok false, say its speech and nothing "
    "more; never say you did something a tool did not do. You cannot unlock, open "
    "or disarm anything unless a tool says it is done."
)


def instructions_for(screen: str, room: str | None) -> str:
    return INSTRUCTIONS.format(screen=screen, room=f" in the {room}" if room else "")


TOOL_NAMES: frozenset[str] = frozenset(t["name"] for t in TOOLS)

#: An action to the scoped check's intent (permissions/voice.py TARGET_INTENTS).
_INTENT: dict[str, str] = {
    "turn_on": "HassTurnOn", "open": "HassTurnOn", "unlock": "HassTurnOn",
    "disarm": "HassTurnOn",
    "turn_off": "HassTurnOff", "close": "HassTurnOff", "lock": "HassTurnOff",
    "arm_home": "HassTurnOff", "arm_away": "HassTurnOff",
    "toggle": "HassToggle",
}
_ON_OFF = {"turn_on": "turn_on", "turn_off": "turn_off", "toggle": "toggle"}
#: (domain, action) -> Home Assistant service.
SERVICES: dict[str, dict[str, str]] = {
    **{d: _ON_OFF for d in ("light", "switch", "fan", "input_boolean", "media_player",
                            "climate")},
    "cover": {"open": "open_cover", "close": "close_cover", "turn_on": "open_cover",
              "turn_off": "close_cover", "toggle": "toggle"},
    "lock": {"lock": "lock", "unlock": "unlock"},
    "alarm_control_panel": {"arm_home": "alarm_arm_home", "arm_away": "alarm_arm_away",
                            "disarm": "alarm_disarm"},
}


def intent_of(name: str, args: dict[str, Any]) -> tuple[str, list[str]]:
    """The scoped check's intent and targets for a tool call; ("", []) for
    one that is not Homeframe's."""
    entity = str(args.get("entity_id") or "").strip().lower()
    if name == "get_state":
        return "HassGetState", [entity] if entity else []
    if name == "control_device":
        action = str(args.get("action") or "")
        if action not in _INTENT:
            return "", [entity] if entity else []
        intent = "HassLightSet" if args.get("brightness_pct") is not None \
            and entity.startswith("light.") else _INTENT[action]
        return intent, [entity] if entity else []
    return "", []


def service_for(entity_id: str, action: str) -> tuple[str, str] | None:
    domain = entity_id.partition(".")[0]
    service = SERVICES.get(domain, {}).get(action)
    return (domain, service) if service else None


def find(entities: dict[str, Any], query: str, allowed: Callable[[str], bool],
         *, limit: int = 10) -> list[dict[str, Any]]:
    """Up to `limit` entities whose name, id or room matches `query` and that
    `allowed` lets the speaker switch. `entities`: id -> registry info with
    `name` and `area_id` (or a dict of them)."""
    words = [w for w in query.casefold().replace("_", " ").split() if w]
    out: list[dict[str, Any]] = []
    for entity_id in sorted(entities):
        if entity_id.partition(".")[0] not in HOUSE_DOMAINS:
            continue
        info = entities[entity_id]
        name = str(_get(info, "name") or _get(info, "original_name") or entity_id)
        room = str(_get(info, "area_name") or _get(info, "area_id") or "")
        hay = f"{entity_id} {name} {room}".casefold().replace("_", " ")
        if words and not all(w in hay for w in words):
            continue
        if not allowed(entity_id):
            continue
        out.append({"entity_id": entity_id, "name": name, "room": room or None})
        if len(out) >= limit:
            break
    return out


def _get(info: Any, key: str) -> Any:
    return info.get(key) if isinstance(info, dict) else getattr(info, key, None)
