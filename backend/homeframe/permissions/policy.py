"""The check itself: may this profile do this? Pure, so every path asks the
same question and a test can ask it of every profile (docs/PERMISSIONS.md).

A `Policy` is one profile made concrete for one screen or one person: the
domains it may switch, the rooms, the hours for TV and music, and whether it
may delete things, change the screen's settings, see cameras or touch locks.
Admin and Adult have no policy at all (`None`): they are not checked, which is
what keeps an install that never opens the Permissions page exactly as it was.

When a screen and a person both apply, both policies are asked and the first
refusal wins (the intersection).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from homeframe.permissions.model import (
    DEFAULT_KINDS,
    KINDS,
    MEDIA_DOMAINS,
    NEVER_SENSITIVE,
    RESTRICTED,
    Hours,
    Options,
)

#: Locks and alarms, by domain. Covers and relays are judged per entity below.
SENSITIVE_DOMAINS: frozenset[str] = frozenset({"lock", "alarm_control_panel"})
#: A cover of one of these classes is a way into the house.
SENSITIVE_COVER_CLASSES: frozenset[str] = frozenset({"garage", "gate", "door"})
#: Things that can be wired to an opener (a relay on a garage door is a switch;
#: a gate is often a button). Judged by their id and name.
ACTUATORS: frozenset[str] = frozenset(
    {"switch", "button", "input_button", "cover", "input_boolean", "valve", "siren"}
)
#: Words that, in an actuator's id or name, mean it opens or guards the house.
SENSITIVE_WORDS: frozenset[str] = frozenset(
    {"garage", "gate", "gates", "lock", "locks", "unlock", "deadbolt", "alarm", "door", "doors"}
)
#: Domains that only report: there is nothing to switch, so nothing to hide.
READ_ONLY_DOMAINS: frozenset[str] = frozenset({
    "sensor", "binary_sensor", "weather", "sun", "person", "zone", "device_tracker",
    "camera", "image", "event", "update", "group", "counter", "timer", "input_select",
    "input_number", "input_text", "input_datetime", "number", "select", "text", "date",
    "time", "datetime",
})
#: Places without a room: a list or a calendar belongs to the household.
ROOMLESS_DOMAINS: frozenset[str] = frozenset({"todo", "shopping_list", "calendar"})
#: `homeassistant.toggle` and friends act on the domain of what they target.
GENERIC_VERBS: frozenset[str] = frozenset({"toggle", "turn_on", "turn_off"})
DESTRUCTIVE_PREFIXES: tuple[str, ...] = ("delete", "remove", "clear", "purge")

_TOKENS = re.compile(r"[^a-z0-9]+")

#: What a refusal says on the glass (the runtime's catalog: `access.<reason>`).
REASONS: tuple[str, ...] = ("ask_adult", "not_here", "media_time", "ended")
#: The English the server sends beside the reason, for clients without a catalog.
WORDS: dict[str, str] = {
    "ask_adult": "Ask an adult",
    "not_here": "Not available on this screen",
    "media_time": "Not TV time right now",
    "ended": "Guest access has ended",
}


@dataclass(frozen=True)
class Fact:
    """What the check needs to know about one entity."""

    domain: str
    area_id: str | None = None
    device_class: str | None = None
    name: str = ""


Facts = Callable[[str], "Fact | None"]


@dataclass(frozen=True)
class Policy:
    profile: str
    #: May switch these domains; None: any.
    domains: frozenset[str] | None
    #: May touch locks, the alarm, garage doors and doors.
    sensitive: bool
    #: Only things in these rooms; None: any room.
    rooms: frozenset[str] | None
    #: TV and music only in these windows; empty: any time.
    media_hours: tuple[Hours, ...] = ()
    destructive: bool = False
    settings: bool = False
    cameras: bool = True
    #: A Guest profile past its last day: nothing at all.
    ended: bool = False


@dataclass(frozen=True)
class Refusal:
    profile: str
    #: What the glass says (REASONS).
    reason: str
    #: Why, for the audit trail: sensitive, target, kind, room, destructive,
    #: hours, settings, cameras, ended.
    why: str

    @property
    def words(self) -> str:
        return WORDS[self.reason]


def policy_for(
    profile: str,
    options: Options | None = None,
    *,
    here: str | None = None,
    ended: bool = False,
    simple_locks: bool = False,
) -> Policy | None:
    """The policy for `profile` on a screen in room `here` (None for a phone).

    None for Admin and Adult: they are not checked.
    """
    if profile not in RESTRICTED:
        return None
    options = options or Options()
    kinds = options.kinds if options.kinds is not None else DEFAULT_KINDS[profile]
    domains: frozenset[str] | None
    if kinds is None:
        domains = None
    else:
        allowed = [kind for kind in kinds if not (profile in NEVER_SENSITIVE and kind == "scenes")]
        domains = frozenset(d for kind in allowed for d in KINDS[kind])
    if profile == "guest":
        rooms_listed = options.rooms if options.rooms is not None else []
        with_here = True if options.here is None else options.here
    else:
        rooms_listed = options.rooms
        with_here = bool(options.here)
    rooms: frozenset[str] | None
    if rooms_listed is None:
        rooms = None
    else:
        rooms = frozenset(rooms_listed) | (frozenset({here}) if with_here and here else frozenset())
    return Policy(
        profile=profile,
        domains=domains,
        # The hard rule: Kid and Guest never, whatever was stored.
        sensitive=False if profile in NEVER_SENSITIVE else (profile == "simple" and simple_locks),
        rooms=rooms,
        media_hours=tuple(options.media_hours) if profile == "kid" else (),
        destructive=False,
        settings=False,
        cameras=profile != "guest",
        ended=ended,
    )


def is_sensitive(entity_id: str, fact: Fact | None) -> bool:
    """Whether this entity is a lock, an alarm, a garage door, a gate or a door."""
    entity_id = entity_id.strip().lower()
    domain, _, object_id = entity_id.partition(".")
    if "garage" in entity_id or domain in SENSITIVE_DOMAINS:
        return True
    if domain == "cover":
        # Not known to the house at all: refused rather than guessed.
        if fact is None:
            return True
        if (fact.device_class or "").lower() in SENSITIVE_COVER_CLASSES:
            return True
    if domain in ACTUATORS:
        words = set(_TOKENS.split(f"{object_id} {(fact.name if fact else '')}".lower()))
        if words & SENSITIVE_WORDS:
            return True
    return False


def is_destructive(domain: str, service: str) -> bool:
    return service.startswith(DESTRUCTIVE_PREFIXES) or (domain, service) == (
        "calendar", "delete_event"
    )


def in_hours(now: datetime, hours: Iterable[Hours]) -> bool:
    """Whether `now` (the house's local time) falls in any of the windows."""
    clock = now.strftime("%H:%M")
    for window in hours:
        if window.start < window.end:
            day = now.weekday() if window.start <= clock < window.end else None
        elif clock >= window.start:
            day = now.weekday()
        elif clock < window.end:
            # Past midnight: the window belongs to the day it started on.
            day = (now.weekday() - 1) % 7
        else:
            day = None
        if day is not None and (not window.days or day in window.days):
            return True
    return False


def _reason(policy: Policy, why: str) -> Refusal:
    if why == "ended":
        reason = "ended"
    elif why == "hours":
        reason = "media_time"
    else:
        reason = "ask_adult" if policy.profile == "kid" else "not_here"
    return Refusal(profile=policy.profile, reason=reason, why=why)


def _domain_of(ref: str, facts: Facts) -> str:
    fact = facts(ref)
    return fact.domain if fact is not None else ref.partition(".")[0]


def check_call(
    policies: Iterable[Policy],
    domain: str,
    service: str,
    refs: set[str],
    *,
    facts: Facts,
    now: datetime | None,
    other_targets: bool = False,
) -> Refusal | None:
    """The first refusal any policy gives this call, or None when all allow it.

    `refs` is every entity the call aims at (ha/service.py `entity_refs`);
    `other_targets` is a target Homeframe cannot check (an area, a device, a
    label, `all`). `now` None leaves the hours out (hiding a tile is about what
    a screen may ever do, not what it may do this minute).
    """
    for policy in policies:
        refusal = _check_one(policy, domain, service, refs, facts, now, other_targets)
        if refusal is not None:
            return refusal
    return None


def _check_one(
    policy: Policy,
    domain: str,
    service: str,
    refs: set[str],
    facts: Facts,
    now: datetime | None,
    other_targets: bool,
) -> Refusal | None:
    if policy.ended:
        return _reason(policy, "ended")
    if "all" in refs:
        other_targets = True
        refs = refs - {"all"}
    if not policy.sensitive and (
        domain in SENSITIVE_DOMAINS
        or "garage" in f"{domain}.{service}"
        or any(is_sensitive(ref, facts(ref)) for ref in refs)
    ):
        return _reason(policy, "sensitive")
    # Every policy here restricts something; an area or a device as a target
    # could reach anything in it, so only named things are checked and allowed.
    if other_targets:
        return _reason(policy, "target")
    domains = {_domain_of(ref, facts) for ref in refs}
    if not (domain == "homeassistant" and service in GENERIC_VERBS):
        domains.add(domain)
    elif not refs:
        return _reason(policy, "target")
    if policy.domains is not None and not domains <= policy.domains:
        return _reason(policy, "kind")
    if policy.rooms is not None:
        placed = [ref for ref in refs if _domain_of(ref, facts) not in ROOMLESS_DOMAINS]
        if not refs and domain not in ROOMLESS_DOMAINS:
            return _reason(policy, "room")
        for ref in placed:
            fact = facts(ref)
            if fact is None or fact.area_id not in policy.rooms:
                return _reason(policy, "room")
    if not policy.destructive and is_destructive(domain, service):
        return _reason(policy, "destructive")
    if now is not None and policy.media_hours and domains & MEDIA_DOMAINS:
        if not in_hours(now, policy.media_hours):
            return _reason(policy, "hours")
    return None


#: The screens' HTTP routes that are not a service call, by what they do.
CATEGORIES: tuple[str, ...] = ("media", "destructive", "settings", "cameras")


def check_category(
    policies: Iterable[Policy], category: str, *, now: datetime | None
) -> Refusal | None:
    """The first refusal for one of the screens' other routes (CATEGORIES)."""
    for policy in policies:
        if policy.ended:
            return _reason(policy, "ended")
        if category == "media":
            if policy.domains is not None and "media_player" not in policy.domains:
                return _reason(policy, "kind")
            if now is not None and policy.media_hours and not in_hours(now, policy.media_hours):
                return _reason(policy, "hours")
        elif category == "destructive" and not policy.destructive:
            return _reason(policy, "destructive")
        elif category == "settings" and not policy.settings:
            return _reason(policy, "settings")
        elif category == "cameras" and not policy.cameras:
            return _reason(policy, "cameras")
    return None


def blocked(policies: Iterable[Policy], entity_id: str, facts: Facts) -> bool:
    """Whether this screen may never switch `entity_id` (to leave its tile off).

    Hours are left out: TV time comes and goes, and a tile that vanished at
    19:30 would be stranger than one that says so when tapped.
    """
    policies = list(policies)
    if not policies or _domain_of(entity_id, facts) in READ_ONLY_DOMAINS:
        return False
    domain = _domain_of(entity_id, facts)
    return check_call(policies, domain, "toggle", {entity_id}, facts=facts, now=None) is not None
