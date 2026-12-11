"""Who can do what (#126, docs/PERMISSIONS.md "Who can do what"): every
person and every screen against the capabilities an admin thinks in (rooms
and lights, climate, cameras, locks and the garage, the alarm, music, the
calendar, admin), as the server's check would decide them now.

Pure: a cell is read off the same `Policy` the check asks (policy.py, with the
person's own rooms and the live grants already in it), so the page cannot say
something the server would not do. The words are the admin page's (its i18n
catalog builds the sentences from these facts).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeframe.permissions.policy import Policy, is_sensitive, music_level

#: The columns, in the page's order.
CAPABILITIES: tuple[str, ...] = (
    "lights", "climate", "cameras", "locks", "alarm", "music", "calendar", "admin",
)
#: The kind behind each room-scoped column, and its domains.
_ROOMED: dict[str, tuple[str, ...]] = {
    "lights": ("light",),
    "climate": ("climate",),
}


def _door_kind(entity_id: str, fact: Any) -> str | None:
    """`alarm` for an alarm panel, `locks` for any other lock, garage or door."""
    if entity_id.startswith("alarm_control_panel."):
        return "alarm"
    if is_sensitive(entity_id, fact):
        return "locks"
    return None


#: The override behind each column (#150, model.py OVERRIDE_CAPABILITIES):
#: the capabilities whose `allow` or `deny` decides that cell. A deny of TV and
#: music takes the music with it.
_OVERRIDES: dict[str, tuple[str, ...]] = {
    "lights": ("lights",),
    "climate": ("climate",),
    "cameras": ("cameras",),
    "music": ("music", "media"),
    "calendar": ("calendars",),
}


def override_of(column: str, overrides: dict[str, str]) -> str | None:
    """`deny`, `allow` or None: what this person's overrides say of a column.
    Deny wins where two meet (music allowed, TV and music denied)."""
    said = {overrides.get(capability) for capability in _OVERRIDES.get(column, ())}
    if "deny" in said:
        return "deny"
    return "allow" if overrides.get(_OVERRIDES.get(column, ("",))[0]) == "allow" else None


def cells(policies: list[Policy], *, admin: bool, facts: Any,
          grants: Iterable[Any] = (),
          overrides: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """One row of the matrix: per capability, `level` (all, some, none; music
    full, queue, none), `rooms` (None: every room), `things` (entity ids a
    grant names), `grants` (the live grants behind it: id and until) and the
    small print (`delete`, `hours`)."""
    grants = list(grants)
    out: dict[str, dict[str, Any]] = {}
    ended = any(policy.ended for policy in policies)

    def granted(capability: str, entities: Iterable[str] = ()) -> list[dict[str, str]]:
        wanted = set(entities)
        return [{"id": g.id, "until": g.until.isoformat()} for g in grants
                if g.capability == capability
                or (g.capability == "things" and wanted & set(g.entities))]

    for column, domains in _ROOMED.items():
        out[column] = _roomed(policies, domains, ended)
        out[column]["grants"] = granted(column)
    out["cameras"] = {"level": "none" if ended or any(not p.cameras for p in policies) else "all",
                      "grants": granted("cameras")}
    for column in ("locks", "alarm"):
        if ended:
            out[column] = {"level": "none", "things": [], "grants": []}
            continue
        if all(policy.sensitive for policy in policies):
            out[column] = {"level": "all", "things": [], "grants": []}
            continue
        # Only what a live, confirmed grant names, on every policy that applies.
        things: set[str] | None = None
        for policy in policies:
            if policy.sensitive:
                continue
            mine = {entity for rule in policy.grants if rule.sensitive
                    for entity in rule.entities if _door_kind(entity, facts(entity)) == column}
            things = mine if things is None else things & mine
        named = sorted(things or ())
        out[column] = {"level": "some" if named else "none", "things": named,
                       "grants": granted("things", named) if named else []}
    level = "none" if ended else music_level(policies)
    hours = any(policy.media_hours for policy in policies)
    out["music"] = {"level": level, "hours": hours and level != "none", "grants": granted("music")}
    calendar = not ended and all(
        "calendar" not in p.denied and (p.domains is None or "calendar" in p.domains)
        for p in policies)
    out["calendar"] = {"level": "all" if calendar else "none",
                       "delete": calendar and all(p.destructive for p in policies),
                       "grants": granted("calendars")}
    # An admin denied one thing (#150) is an admin still: the admin pages go
    # by the account's role.
    still = bool(overrides) and all(p.profile in ("admin", "adult") for p in policies)
    out["admin"] = {"level": "all" if admin and (not policies or still) else "none",
                    "grants": []}
    for column, cell in out.items():
        # `allow` or `deny` when an override decides this cell (people only).
        said = override_of(column, overrides or {})
        if said is not None:
            cell["override"] = said
    return out


def _roomed(policies: list[Policy], domains: tuple[str, ...], ended: bool) -> dict[str, Any]:
    if ended:
        return {"level": "none", "rooms": [], "things": []}
    rooms: set[str] | None = None  # None: every room
    every = True
    things: set[str] | None = None
    for policy in policies:
        mine_rooms: set[str] | None
        if set(domains) & policy.denied:
            # Denied this one person (#150): no room, no grant, no thing.
            things = set()
            every = False
            rooms = set()
            continue
        if policy.domains is None or set(domains) <= policy.domains:
            mine_rooms = None if policy.rooms is None else set(policy.rooms)
        else:
            mine_rooms = set()
        # Grants by kind with rooms add those rooms (#126).
        for rule in policy.grants:
            if set(domains) & rule.domains and mine_rooms is not None:
                if rule.rooms is None:
                    mine_rooms = None if policy.rooms is None else mine_rooms | set(policy.rooms)
                else:
                    mine_rooms |= set(rule.rooms)
        named = {entity for rule in policy.grants for entity in rule.entities
                 if entity.partition(".")[0] in domains}
        things = named if things is None else things & named
        if mine_rooms is None:
            continue
        every = False
        rooms = mine_rooms if rooms is None else rooms & mine_rooms
    if every:
        return {"level": "all", "rooms": None, "things": []}
    rooms = rooms or set()
    named = sorted(things or ())
    return {"level": "some" if rooms or named else "none", "rooms": sorted(rooms),
            "things": named}
