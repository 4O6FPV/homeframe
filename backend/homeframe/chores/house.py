"""What the house knows that a paper chart cannot (#145).

Pure helpers for `service.py` and `api/chores.py`:

- when a sensor's chore falls due (`due_at`);
- who is away (`is_away`), from their `person.*` state;
- what finishing chores may switch (`unlock_refusal`): a plug or a helper,
  and never anything the permissions call sensitive: a lock, the alarm, a
  garage door, a gate or a door, by its domain, class, id or name
  (permissions/policy.py `is_sensitive`, the test every tap gets);
- the entities worth suggesting as a chore's trigger (`suggest_triggers`): a
  dishwasher, a washer, a dryer, a litter box, a trash day, found by name and
  device class, with the states that mean "finished".
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from homeframe.chores.household import Member
from homeframe.chores.model import MORNING, NIGHT_FROM, Trigger
from homeframe.permissions.policy import Fact, is_sensitive

_TOKENS = re.compile(r"[^a-z0-9]+")

#: A person state that is not "away": at home, or not known at all.
NOT_AWAY = frozenset({"home", "unknown", "unavailable", "none", ""})

#: The kinds of appliance worth offering, and the words that find them.
KINDS: tuple[tuple[str, frozenset[str]], ...] = (
    ("dishwasher", frozenset({"dishwasher"})),
    ("washer", frozenset({"washer", "washing"})),
    ("dryer", frozenset({"dryer", "tumble"})),
    ("litter", frozenset({"litter", "litterbox"})),
    ("trash", frozenset({"trash", "garbage", "bin", "bins", "recycling", "waste", "rubbish"})),
)
#: Where a trigger can live. A sensor with a unit measures something (watts,
#: minutes left); the one that says "clean" has none.
TRIGGER_DOMAINS = frozenset(
    {"sensor", "binary_sensor", "calendar", "schedule", "input_select", "select",
     "input_boolean"}
)
#: States that mean a cycle ended, as the common integrations spell them.
DONE_WORDS = frozenset(
    {"clean", "done", "finish", "finished", "complete", "completed", "end", "ended", "ready",
     "programended", "full"}
)
#: What to offer when Home Assistant has not said which states the entity has.
FALLBACK_STATES: dict[str, list[str]] = {
    "dishwasher": ["clean", "done", "finished"],
    "washer": ["done", "finished", "complete"],
    "dryer": ["done", "finished", "complete"],
    "litter": ["full", "on"],
    "trash": ["on"],
}
#: A binary sensor of one of these classes is on while the machine runs.
RUNNING_CLASSES = frozenset({"running", "power", "vibration", "moving"})
MAX_SUGGESTIONS = 40


def due_at(trigger: Trigger, at: datetime) -> datetime:
    """When a chore a sensor made at `at` is due: `due_minutes` later, or the
    next morning when that would be in the night."""
    due = at + timedelta(minutes=trigger.due_minutes)
    if due.time() > NIGHT_FROM or due.time() < MORNING:
        morning = due.replace(hour=MORNING.hour, minute=0, second=0, microsecond=0)
        if due.time() > NIGHT_FROM:
            morning += timedelta(days=1)
        return morning
    return due


def is_away(ctx: Any, member: Member) -> bool:
    """Whether Home Assistant says this person is somewhere else. A kid
    profile, or a person nobody tracks, is never away: their chores stay theirs."""
    if not member.entity_id.startswith("person."):
        return False
    get = getattr(getattr(ctx, "states", None), "get", None)
    state = get(member.entity_id) if get is not None else None
    if not state:
        return False
    return str(state.get("state") or "").strip().lower() not in NOT_AWAY


def _fact(ctx: Any, entity_id: str) -> Fact | None:
    permissions = getattr(ctx, "permissions", None)
    facts = getattr(permissions, "facts", None)
    if facts is not None:
        return facts(entity_id)
    info = None
    registry = getattr(ctx, "registry", None)
    if registry is not None:
        info = registry.snapshot.entities.get(entity_id)
    if info is None:
        return None
    return Fact(domain=entity_id.partition(".")[0],
                device_class=getattr(info, "device_class", None),
                name=str(getattr(info, "name", "") or ""))


def entity_name(ctx: Any, entity_id: str) -> str:
    fact = _fact(ctx, entity_id)
    if fact is not None and fact.name:
        return fact.name
    return entity_id.partition(".")[2].replace("_", " ").capitalize()


def unlock_refusal(ctx: Any, entity_id: str) -> str | None:
    """Why finishing chores may not switch this, in words for the admin; None: it may."""
    domain = entity_id.partition(".")[0]
    if domain not in ("switch", "input_boolean"):
        return "Finishing chores can turn on a switch or a helper (an input_boolean), nothing else"
    if is_sensitive(entity_id, _fact(ctx, entity_id)):
        return "A lock, the alarm, a garage door, a gate or a door is never a reward"
    return None


# --- suggestions ---------------------------------------------------------------------


def _kind(tokens: set[str]) -> str | None:
    for kind, words in KINDS:
        if tokens & words:
            # "Dishwasher" is not a washer; the list is in that order on purpose.
            return kind
    return None


def _done_states(kind: str, domain: str, device_class: str | None, options: list[str]) -> list[str]:
    if domain in ("calendar", "schedule", "input_boolean"):
        return ["on"]
    if domain == "binary_sensor":
        return ["off"] if (device_class or "") in RUNNING_CLASSES else ["on"]
    found = [o for o in options if set(_TOKENS.split(o.lower())) & DONE_WORDS]
    return [s.lower() for s in found][:6] or FALLBACK_STATES[kind]


def suggest_triggers(ctx: Any, states: dict[str, dict[str, Any]] | None = None) -> list[dict]:
    """Likely appliances, best first: `{entity_id, name, kind, states, options, state}`.

    `states` is Home Assistant's own (one `get_states`), for the options an
    entity lists and what it says now; without it the suggestion still stands.
    """
    states = states or {}
    registry = getattr(ctx, "registry", None)
    entities = registry.snapshot.entities if registry is not None else {}
    found: list[tuple[int, dict]] = []
    for entity_id, info in entities.items():
        domain = entity_id.partition(".")[0]
        if domain not in TRIGGER_DOMAINS or info.disabled or getattr(info, "hidden", False):
            continue
        words = f"{entity_id} {info.name or ''} {getattr(info, 'device_name', '') or ''}".lower()
        kind = _kind(set(_TOKENS.split(words)))
        if kind is None:
            continue
        if kind == "trash" and domain not in ("calendar", "schedule", "binary_sensor",
                                              "input_boolean"):
            continue
        if domain == "sensor" and getattr(info, "unit_of_measurement", None):
            continue
        state = states.get(entity_id) or {}
        attributes = state.get("attributes") or {}
        options = [str(o) for o in (attributes.get("options") or []) if isinstance(o, str)][:30]
        device_class = getattr(info, "device_class", None) or attributes.get("device_class")
        # A status that lists its states first, then the rest by name.
        rank = 0 if options else 1 if domain in ("sensor", "calendar", "schedule") else 2
        found.append((rank, {
            "entity_id": entity_id,
            "name": info.name or entity_name(ctx, entity_id),
            "kind": kind,
            "states": _done_states(kind, domain, device_class, options),
            "options": options,
            "state": state.get("state"),
        }))
    found.sort(key=lambda item: (item[0], item[1]["kind"], item[1]["name"].lower()))
    return [item for _rank, item in found[:MAX_SUGGESTIONS]]
