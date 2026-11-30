"""What to do about an alert, if there is one obvious thing — said once, here.

An alert that can only be *read* is half a control. "The garage has been open
for ten minutes" on a wall or a TV is a fact you then have to go and act on
somewhere else. The remedy is nearly always singular and obvious, so the alert
carries it: the walls draw it as their remedy chip, and a TV's alert popup
puts it under OK on the remote.

It used to be worked out in the browser (frontend core/alerts.js `remedyFor`)
and the TVs had none at all. One answer for every screen means it lives on
the server, beside the clock that decides the alert is live.

Derived from the entity's domain rather than stored on the rule, so a rule
somebody writes for a door they installed this afternoon gets the same
behaviour without describing it. None when there is no one obvious answer:
a smoke alarm is not something a screen should offer to silence, and a door
*sensor* (`binary_sensor`) has no service that closes a door — offering one
that silently does nothing is worse than offering nothing.

Every remedy moves the house toward safe: lock, close, off. Never the other
way, which is why a screen may offer it under one button press.
"""

from __future__ import annotations

from typing import Any

# domain -> (service, label on a wall, the verb: a TV's button and "Lock the …?")
_REMEDIES: dict[str, tuple[str, str, str]] = {
    "cover": ("cover.close_cover", "Close it", "Close"),
    "lock": ("lock.lock", "Lock it", "Lock"),
    "switch": ("switch.turn_off", "Turn it off", "Turn off"),
    "light": ("light.turn_off", "Turn it off", "Turn off"),
    "fan": ("fan.turn_off", "Turn it off", "Turn off"),
}

# What the button says while the service runs and the alert has not cleared yet.
_WORKING = {"Close": "Closing…", "Lock": "Locking…", "Turn off": "Turning off…"}


def remedy_for(entity_id: str | None) -> dict[str, str] | None:
    """`{service, label, verb, working}` for the one obvious fix, or None."""
    domain = str(entity_id or "").split(".", 1)[0]
    found = _REMEDIES.get(domain)
    if found is None:
        return None
    service, label, verb = found
    return {"service": service, "label": label, "verb": verb, "working": _WORKING[verb]}


# device_class -> the kind a screen draws its icon for.
_CLASS_KINDS = {
    "garage": "garage", "garage_door": "garage",
    "door": "door", "gate": "door", "opening": "door",
    "window": "window",
    "smoke": "smoke", "gas": "smoke", "carbon_monoxide": "smoke",
    "moisture": "leak",
}


def kind_for(entity_id: str | None, device_class: str | None = None) -> str:
    """What the alert is about, for its icon: lock, garage, door, window, smoke,
    leak, cover, power — or info when nothing more specific is known."""
    entity_id = str(entity_id or "")
    domain = entity_id.split(".", 1)[0]
    if domain == "lock":
        return "lock"
    by_class = _CLASS_KINDS.get(str(device_class or ""))
    if by_class:
        return by_class
    if domain == "cover":
        # A garage door with no class still says so in its id, as most do.
        return "garage" if "garage" in entity_id else "cover"
    if domain in ("switch", "light", "fan"):
        return "power"
    return "info"


def tv_actions(alert: dict[str, Any]) -> list[dict[str, Any]]:
    """A rule alert's remedy as a TV chip's buttons (the bridge's `show_alert`
    `actions`). `resolves`: the chip stays up, saying it is working, until the
    alert clears — the watcher takes it down when the door has actually locked."""
    remedy = alert.get("remedy")
    if not remedy:
        return []
    return [{
        "label": remedy["verb"],
        "service": remedy["service"],
        "data": {"entity_id": alert["entity_id"]},
        "resolves": True,
        "working": remedy.get("working") or "",
    }]
