"""Groups — the unit of control.

Nobody dims the center pendant and leaves the other two. They dim *the kitchen*,
and then once a month they want just the one over the sink. A design that only
addresses single entities makes the common case a chore and the rare case the
default, so the group is what a card shows and the individual light is one level
down.

**Why groups live here and not in Home Assistant.** HA can group entities, but
doing it there means editing YAML or helpers, restarting, and creating entities
that exist only to serve this dashboard. Worse, it makes regrouping a room a
change to somebody's home automation config rather than a change to their
dashboard. A group defined here is a display concern: it can be renamed,
re-membered or deleted without touching anything that runs the house.

**Why a group is a stored object rather than widget config.** The same group —
"kitchen lights" — appears on the kitchen panel, the hallway panel and the
tablet. As widget config that is three copies that drift; as an object it is one
name, referenced three times, and renaming it renames it everywhere.

**Nesting, and the cycle it invites.** "Kitchen lights" containing "Pendants"
and "Under-cabinet" is the natural way to describe a room, so members may be
either entity ids or references to other groups. That immediately admits a group
that contains itself, directly or through a chain — which is easy to create by
accident when regrouping and which, resolved naively, is an infinite loop on a
wall panel that then needs a power cut. So resolution is iterative with a seen
set, and the API refuses to save a membership that would close a loop.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

GROUP_COLLECTION = "groups"
GROUP_SCHEMA_VERSION = 1

GROUP_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"

# `group:` rather than a separate field. A member list is ordered and mixed —
# "the three pendants, then the under-cabinet strip, then the toe-kick group" —
# and splitting it into two lists loses the order and makes every consumer merge
# them back. An entity id can never contain a colon, so the prefix is
# unambiguous.
GROUP_REF_PREFIX = "group:"

# How deep nesting may go before we call it a mistake. Three levels is a room
# inside a floor inside a house, which is deeper than anyone has needed; past
# that it is far more likely to be a loop the cycle check somehow missed.
MAX_DEPTH = 4


def is_group_ref(member: str) -> bool:
    return member.startswith(GROUP_REF_PREFIX)


def group_ref(group_id: str) -> str:
    return f"{GROUP_REF_PREFIX}{group_id}"


def ref_target(member: str) -> str:
    return member[len(GROUP_REF_PREFIX):]


class Group(BaseModel):
    """A named set of entities, possibly containing other groups."""

    id: str = Field(pattern=GROUP_ID_PATTERN)
    name: str = Field(min_length=1, max_length=64)
    # Entity ids and `group:` references, in the order they should be shown.
    members: list[str] = Field(default_factory=list)
    # Overrides the domain inferred from the members. Only needed for a mixed
    # group — a "kitchen" group holding lights and a switch — where the
    # inference has no single answer to give.
    domain: str | None = Field(default=None, max_length=32)
    icon: str | None = Field(default=None, max_length=128)
    # Where it came from. A suggested group that the user has never touched can
    # be safely re-derived when the HA area changes; one they have edited must
    # not be overwritten by a later suggestion.
    source: str = Field(default="manual", pattern="^(manual|area)$")
    area_id: str | None = Field(default=None, max_length=64)
    schema_version: int = GROUP_SCHEMA_VERSION

    @property
    def entity_members(self) -> list[str]:
        return [m for m in self.members if not is_group_ref(m)]

    @property
    def group_members(self) -> list[str]:
        return [ref_target(m) for m in self.members if is_group_ref(m)]


def resolve_members(
    group_id: str,
    groups: dict[str, Group],
    *,
    max_depth: int = MAX_DEPTH,
) -> list[str]:
    """Flatten a group to the entity ids it ultimately controls.

    Order-preserving and de-duplicated: an entity reachable by two paths — the
    under-cabinet strip that is in both "kitchen lights" and "task lighting" —
    is operated once, because sending the same service call twice makes a light
    visibly stutter.

    Iterative rather than recursive, and cycle-safe by construction: a group
    already expanded on this walk is skipped rather than followed. A cycle
    therefore resolves to the entities it legitimately contains instead of
    hanging, which matters because the alternative is a panel that stops
    responding and has to be power-cycled off a wall.
    """
    seen_groups: set[str] = set()
    entities: list[str] = []
    seen_entities: set[str] = set()

    # (group id, depth), processed depth-first so the flattened order matches
    # the order somebody sees in the editor.
    stack: list[tuple[str, int]] = [(group_id, 0)]
    while stack:
        current_id, depth = stack.pop()
        if current_id in seen_groups or depth > max_depth:
            continue
        seen_groups.add(current_id)
        current = groups.get(current_id)
        if current is None:
            continue

        pending: list[tuple[str, int]] = []
        for member in current.members:
            if is_group_ref(member):
                pending.append((ref_target(member), depth + 1))
            elif member not in seen_entities:
                seen_entities.add(member)
                entities.append(member)
        # Reversed, because `stack.pop()` takes from the end and the members
        # should be walked in the order they are written.
        stack.extend(reversed(pending))

    return entities


def would_cycle(group_id: str, members: list[str], groups: dict[str, Group]) -> bool:
    """Would giving `group_id` these members close a loop?

    Checked before saving rather than only handled at resolution, because a
    cycle that merely resolves safely is still a group whose contents nobody can
    reason about — and the person who just built it is the only one who will
    ever know why.
    """
    targets = [ref_target(m) for m in members if is_group_ref(m)]
    if group_id in targets:
        return True

    seen: set[str] = {group_id}
    stack = list(targets)
    while stack:
        current_id = stack.pop()
        if current_id == group_id:
            return True
        if current_id in seen:
            continue
        seen.add(current_id)
        child = groups.get(current_id)
        if child is not None:
            stack.extend(child.group_members)
    return False


def infer_domain(entity_ids: list[str]) -> str | None:
    """The one domain a group operates, or None when it operates several.

    A group of lights can be dimmed; a group holding a light and a lock cannot
    be anything but a list. Returning None is the honest answer for the latter,
    and the card renders accordingly rather than offering a brightness slider
    that would fail on half its members.
    """
    domains = {e.split(".", 1)[0] for e in entity_ids if "." in e}
    return domains.pop() if len(domains) == 1 else None
