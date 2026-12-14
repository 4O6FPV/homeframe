"""What a custom tile placed on a board may read and do (#42).

Three layers, each of which can only take away:

1. The manifest (manifest.py) is the most a tile can ever ask for: slots of
   plain kinds of entity, actions from a short list. No locks, alarms, garage
   doors, scripts or scenes exist in that list.
2. The placement (models/dashboard.py `CustomTilePlacement`) is what an admin
   gave this tile on this board: one entity per slot, and the actions approved
   on it. `placement_issues` holds it to the manifest when the board is saved
   or published; `check_call` holds every call to it when it happens.
3. The screen: a call that passes here goes on through the same checks as any
   press on that screen (api/panel_ws/services.py): the board's control scope,
   then the screen's or person's profile (docs/PERMISSIONS.md). A tile can
   never do more than the screen it runs on.

The check is on the server, on every call. The screen's own bridge
(frontend/src/core/custom-tiles.js) makes the same check first, so a refused
call usually never leaves the glass, but nothing here trusts that it did.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from homeframe.permissions.policy import Fact, is_sensitive
from homeframe.tiles.manifest import (
    ACTIONS,
    DATA,
    MAX_DATA_STRING,
    WITHHELD_ATTRIBUTES,
    Manifest,
)
from homeframe.tiles.package import TilePackage

Facts = Callable[[str], "Fact | None"]
#: An entity's members when it is a group (Home Assistant lists them in the
#: state's `entity_id` attribute), else None.
Members = Callable[[str], "Sequence[str] | None"]

#: A tile's calls on one screen: at most this many in this many seconds
#: (docs/CUSTOM-TILES.md, the performance budget). A person presses a button a
#: few times; a loop presses it forever.
CALLS = 10
CALLS_WINDOW_S = 10.0


def _domain(entity_id: str) -> str:
    return entity_id.partition(".")[0]


def members_from(states: Any) -> Members:
    """`Members` read off the live states (ha/states.py): a group of covers,
    lights or switches names what it switches in its `entity_id` attribute."""

    def members(entity_id: str) -> list[str] | None:
        state = states.get(entity_id) if states is not None else None
        listed = ((state or {}).get("attributes") or {}).get("entity_id")
        if isinstance(listed, str):
            listed = [listed]
        if not isinstance(listed, list):
            return None
        return [member.strip().lower() for member in listed if isinstance(member, str)]

    return members


def sensitive_reach(entity_id: str, facts: Facts, members: Members | None = None) -> str | None:
    """The lock, alarm, garage door, gate or door a call on this entity would
    switch: the entity itself, or one it switches as a group ("All covers" with
    the garage door in it), however deep. None when there is none."""
    seen: set[str] = set()
    queue = [entity_id]
    while queue and len(seen) < 256:
        current = queue.pop()
        if current in seen:
            continue
        seen.add(current)
        if is_sensitive(current, facts(current)):
            return current
        if members is not None:
            queue.extend(members(current) or ())
    # Too large to walk to the end: refused rather than guessed.
    return queue[-1] if queue else None


def placement_issues(
    placement: Any,
    package: TilePackage | None,
    facts: Facts,
    members: Members | None = None,
    *,
    revoked: bool = False,
) -> list[str]:
    """Why this placement may not be published, as sentences; [] when it may."""
    name = placement.label or placement.tile
    if revoked:
        return [
            f"Custom tile {name!r}: the community gallery withdrew the version this board "
            "approved. Take the tile off the board."
        ]
    if package is None:
        return [
            f"Custom tile {name!r}: the version this board approved is not installed. "
            "Install it again, or remove the tile from the board."
        ]
    manifest = package.manifest
    issues: list[str] = []
    for slot_name, entity_id in placement.entities.items():
        slot = manifest.slot(slot_name)
        if slot is None:
            issues.append(f"Custom tile {name!r} has no entity called {slot_name!r}.")
            continue
        if _domain(entity_id) not in slot.domains:
            issues.append(
                f"Custom tile {name!r}: {entity_id} does not fit {slot.label!r} "
                f"(it takes: {', '.join(slot.domains)})."
            )
    for slot in manifest.entities:
        if not slot.optional and slot.slot not in placement.entities:
            issues.append(f"Custom tile {name!r}: choose an entity for {slot.label!r}.")
    for slot_name, actions in placement.actions.items():
        slot = manifest.slot(slot_name)
        entity_id = placement.entities.get(slot_name)
        if slot is None or entity_id is None:
            if actions:
                issues.append(
                    f"Custom tile {name!r}: actions were approved for {slot_name!r}, "
                    "which has no entity."
                )
            continue
        for action in actions:
            refusal = _action_refusal(manifest, slot_name, entity_id, action, facts, members)
            if refusal:
                issues.append(f"Custom tile {name!r}: {refusal}")
    return issues


def _action_refusal(
    manifest: Manifest, slot_name: str, entity_id: str, action: str, facts: Facts,
    members: Members | None = None,
) -> str | None:
    slot = manifest.slot(slot_name)
    domain, _, service = action.partition(".")
    if slot is None or action not in slot.actions:
        return f"the tile never asked for {action} on {slot_name!r}."
    if service not in ACTIONS.get(domain, ()):
        return f"{action} is not available to custom tiles."
    if domain != _domain(entity_id):
        return f"{action} is not a service of {entity_id}."
    reached = sensitive_reach(entity_id, facts, members)
    if reached == entity_id:
        # The house's hard rule (docs/PERMISSIONS.md), without the exceptions a
        # household can make for a person: never from third-party code.
        return (
            f"{entity_id} is a lock, an alarm, a garage door, a gate or a door. "
            "Custom tiles can show those, never switch them."
        )
    if reached is not None:
        # A group is every one of its members: "All covers" opens the garage.
        return (
            f"{entity_id} is a group that includes {reached}, which is a lock, an alarm, "
            "a garage door, a gate or a door. Custom tiles can show those, never switch them."
        )
    return None


def data_refusal(action: str, data: Any) -> str | None:
    """Why this call's data is refused; None when it is fine. Only the keys
    DATA names for the action, each a plain value of its kind."""
    if data is None or data == {}:
        return None
    if not isinstance(data, Mapping):
        return "The call's data must be an object."
    allowed = DATA.get(action, {})
    for key, value in data.items():
        kind = allowed.get(key) if isinstance(key, str) else None
        if kind is None:
            return f"{action} does not take {key!r} from a custom tile."
        if kind == "boolean":
            ok = isinstance(value, bool)
        elif kind == "number":
            ok = (
                isinstance(value, int | float)
                and not isinstance(value, bool)
                and math.isfinite(value)
                and abs(value) <= 1_000_000
            )
        else:
            ok = isinstance(value, str) and 0 < len(value) <= MAX_DATA_STRING
        if not ok:
            return f"{key!r} must be a {kind}."
    return None


def check_call(
    placement: Any | None,
    package: TilePackage | None,
    facts: Facts,
    *,
    domain: str,
    service: str,
    service_data: Any,
    target: Any,
    members: Members | None = None,
) -> str | None:
    """Why a custom tile's call is refused; None when the placement allows it.

    The call must aim at exactly one entity, through `target.entity_id`, and
    that entity must be one this placement binds with this action approved.
    """
    if placement is None:
        return "This board has no such custom tile."
    if package is None:
        return "The approved version of this tile is not installed."
    if not isinstance(target, Mapping) or set(target) != {"entity_id"}:
        return "A custom tile's call names one entity."
    entity_id = target["entity_id"]
    if not isinstance(entity_id, str):
        return "A custom tile's call names one entity."
    action = f"{domain}.{service}"
    slots = [
        slot
        for slot, bound in placement.entities.items()
        if bound == entity_id and action in (placement.actions.get(slot) or [])
    ]
    if not slots:
        return f"This tile was not given {action} on {entity_id}."
    refusal = _action_refusal(package.manifest, slots[0], entity_id, action, facts, members)
    if refusal:
        return refusal[0].upper() + refusal[1:]
    return data_refusal(action, service_data)


def served(
    placement: Any,
    package: TilePackage | None,
    *,
    runs: bool,
    why: str | None,
    revoked: bool = False,
) -> dict:
    """A placement as a screen is handed it (the panel socket's hello): what
    its bridge needs to hold the tile to its grant, and nothing of the
    package's code (that is fetched into the sandboxed frame, frame.py).
    A version the gallery withdrew is handed like a missing one (no grant, a
    plain card), marked `revoked` so the card says so."""
    if revoked:
        package = None
    out: dict[str, Any] = {
        "id": placement.id,
        "tile": placement.tile,
        "hash": placement.hash,
        "label": placement.label or (package.manifest.name if package else placement.tile),
        "runs": bool(runs and package is not None),
        "why": why if package is not None else ("revoked" if revoked else "missing"),
        "slots": {},
    }
    if package is None:
        return out
    manifest = package.manifest
    out["version"] = manifest.version
    out["api"] = manifest.api
    for slot in manifest.entities:
        entity_id = placement.entities.get(slot.slot)
        if entity_id is None:
            continue
        approved = [a for a in placement.actions.get(slot.slot) or [] if a in slot.actions]
        out["slots"][slot.slot] = {
            "entity": entity_id,
            # Withheld again here: a package installed before the list grew.
            "attributes": [a for a in slot.attributes if a not in WITHHELD_ATTRIBUTES],
            "actions": {action: dict(DATA.get(action, {})) for action in approved},
        }
    return out


class CallBudget:
    """One screen's count of each tile's calls (CALLS in CALLS_WINDOW_S)."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._calls: dict[str, deque[float]] = {}

    def allow(self, placement_id: str) -> bool:
        now = self._now()
        calls = self._calls.setdefault(placement_id, deque())
        while calls and now - calls[0] > CALLS_WINDOW_S:
            calls.popleft()
        if len(calls) >= CALLS:
            return False
        calls.append(now)
        return True
