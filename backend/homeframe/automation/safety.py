"""The hard rule: locks, garage doors and alarms are never controlled through
the automation layer (docs/AUTOMATION-API.md, "Safety").

No action calls a Home Assistant service except the to-do services on a
`todo.` entity, so the only door left is an alert's buttons: a Home Assistant
automation may attach buttons that call a service when somebody presses them
on a TV. A button that names a guarded domain, or any entity of one, or
anything with "garage" in it, is dropped here, whoever sent it. Dropped, not
refused: the alert itself (a door left open, a leak) still has to reach the
screens.

A script can do anything, and Homeframe cannot see inside one. That is the
house's own configuration, and the reason an API key can never attach buttons
at all (automation/scopes.py `SERVICE_BUTTONS`).
"""

from __future__ import annotations

import re
from typing import Any

#: Never controlled from here: a lock, an alarm panel, a cover (garage doors
#: and gates are covers in Home Assistant, and a button's data does not say
#: which kind of cover it means, so every cover is guarded).
GUARDED_DOMAINS = frozenset({"lock", "alarm_control_panel", "cover"})
_GARAGE = re.compile(r"garage", re.IGNORECASE)
_ENTITY = re.compile(r"^([a-z_]+)\.[a-z0-9_]+$")
#: How deep a button's data is searched for entity ids.
_MAX_DEPTH = 6


def guarded_entity(value: str) -> bool:
    """Whether `value` names a guarded entity, or anything garage."""
    if _GARAGE.search(value):
        return True
    match = _ENTITY.match(value.strip().lower())
    return bool(match and match.group(1) in GUARDED_DOMAINS)


def _strings(value: Any, depth: int = 0) -> list[str]:
    if depth > _MAX_DEPTH:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        pairs = value.items()
        return [s for k, v in pairs for s in (*_strings(k, depth + 1), *_strings(v, depth + 1))]
    if isinstance(value, list | tuple):
        return [s for item in value for s in _strings(item, depth + 1)]
    return []


def guarded_button(service: str, data: dict[str, Any]) -> bool:
    """Whether an alert button calling `service` with `data` would touch a lock,
    a garage door or an alarm."""
    domain = service.partition(".")[0]
    if domain in GUARDED_DOMAINS or _GARAGE.search(service):
        return True
    return any(guarded_entity(text) for text in _strings(data))
