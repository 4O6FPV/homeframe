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
from dataclasses import dataclass, field, replace
from datetime import datetime

from homeframe.permissions.grants import GrantRule
from homeframe.permissions.model import (
    DEFAULT_KINDS,
    KINDS,
    MEDIA_DOMAINS,
    NEVER_SENSITIVE,
    RESTRICTED,
    Hours,
    Options,
    default_intercom,
    default_music,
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
#: The speakers' own controls through Home Assistant: only for "full" music
#: (#67). A "queue only" screen adds songs through Homeframe's music routes.
MUSIC_DOMAINS: frozenset[str] = frozenset({"media_player", "music_assistant"})
#: The cameras' own domain: what a "Never allowed" for the cameras reaches
#: inside a scene or a script (#150).
CAMERA_DOMAINS: frozenset[str] = frozenset({"camera"})
#: What runs other things, and the verbs that run them (permissions/scenes.py).
RUN_DOMAINS: frozenset[str] = frozenset({"scene", "script", "automation"})
RUN_VERBS: frozenset[str] = frozenset({"turn_on", "toggle", "trigger", "apply"})
#: The music levels, least first (model.py MusicLevel).
_MUSIC_RANK: dict[str, int] = {"none": 0, "queue": 1, "full": 2}

_TOKENS = re.compile(r"[^a-z0-9]+")

#: What a refusal says on the glass (the runtime's catalog: `access.<reason>`).
REASONS: tuple[str, ...] = ("ask_adult", "not_here", "media_time", "ended", "guest_music")
#: The English the server sends beside the reason, for clients without a catalog.
WORDS: dict[str, str] = {
    "ask_adult": "Ask an adult",
    "not_here": "Not available on this screen",
    "media_time": "Not TV time right now",
    "ended": "Guest access has ended",
    # "Queue only" music (#67): the one thing such a screen may do with it.
    "guest_music": "Guests can add songs to the queue",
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
    #: How much of the music (model.py MusicLevel): full, queue or none.
    music: str = "full"
    #: With "queue": may put a song next, not only at the end.
    play_next: bool = False
    #: Kid and Guest: the scenes and scripts an admin approved whose last
    #: check against Home Assistant said they stay clear of locks (#65).
    scenes: frozenset[str] = frozenset()
    #: Whom it may call on the intercom (model.py IntercomLevel, #197):
    #: everyone, rooms (and people) or none. Answering is not this.
    intercom: str = "everyone"
    #: Live temporary grants made concrete (#126, grants.py): each allows
    #: what it names on top of the above, until its time.
    grants: tuple[GrantRule, ...] = ()
    #: Domains an admin denied this one person (#150, `with_denials`): refused
    #: whatever the profile, an allow or a live grant says. Deny wins.
    denied: frozenset[str] = frozenset()
    #: Domains this person may never use, looked for inside a scene, a script
    #: or an automation they run too (#150): `denied`, and the cameras or the
    #: music when those were denied.
    never: frozenset[str] = frozenset()
    #: What a scene, script or automation acts on (permissions/scenes.py
    #: `SceneGuard.inside`); None when it is not known. Set with `never`.
    inside: Callable[[str], tuple[str, ...] | None] | None = field(
        default=None, compare=False, repr=False)

    @property
    def granted_doors(self) -> bool:
        """A live, confirmed grant to a lock, the alarm or a garage door."""
        return any(rule.sensitive for rule in self.grants)


@dataclass(frozen=True)
class Refusal:
    profile: str
    #: What the glass says (REASONS).
    reason: str
    #: Why, for the audit trail: sensitive, target, kind, room, destructive,
    #: hours, settings, cameras, ended, request (asking Seerr, #103), override
    #: (an admin denied this one person the thing, #150).
    why: str
    #: A scene or script refused for what it reaches (#150): the entity in it
    #: that was denied (None: what it reaches could not be read), and the
    #: scene or script itself.
    touches: str | None = None
    via: str | None = None
    #: The words to send instead of the glass's own, when there is more to say.
    said: str | None = None

    @property
    def words(self) -> str:
        return self.said or WORDS[self.reason]


def policy_for(
    profile: str,
    options: Options | None = None,
    *,
    here: str | None = None,
    ended: bool = False,
    simple_locks: bool = False,
    music: str | None = None,
    play_next: bool = False,
    scenes: Iterable[str] = (),
    own_rooms: Iterable[str] = (),
) -> Policy | None:
    """The policy for `profile` on a screen in room `here` (None for a phone).

    None for Admin and Adult: they are not checked, unless this screen or
    person was given less of the music (`music`, #67): then a policy that
    restricts the music alone.

    `own_rooms` is a person's own rooms (#126): added to the rooms the
    profile allows (never to its kinds). A profile that allows every room
    already has them.
    """
    if profile not in RESTRICTED:
        if music not in ("queue", "none"):
            return None
        return Policy(profile=profile, domains=None, sensitive=True, rooms=None,
                      destructive=True, settings=True, cameras=True, ended=ended,
                      music=music, play_next=play_next)
    options = options or Options()
    kinds = options.kinds if options.kinds is not None else DEFAULT_KINDS[profile]
    level = music or options.music or default_music(profile, kinds)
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
        rooms = (frozenset(rooms_listed) | frozenset(own_rooms)
                 | (frozenset({here}) if with_here and here else frozenset()))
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
        music=level,
        play_next=play_next,
        scenes=frozenset(scenes) if profile in NEVER_SENSITIVE else frozenset(),
        intercom=options.intercom or default_intercom(profile),
    )


def with_grants(policy: Policy, grants: Iterable[object]) -> Policy:
    """`policy` with these live grants (grants.py `Grant`) added to it (#126).

    Kinds without rooms join the policy's kinds (a grant of TV and music also
    lifts a Kid's hours while it lasts); kinds with rooms, and things by name,
    become rules the check reads. A grant to a lock, the alarm or a garage
    door is dropped for a Kid profile whatever is stored: the hard rule.
    """
    domains = policy.domains
    rules: list[GrantRule] = []
    changes: dict[str, object] = {}
    for grant in grants:
        capability = getattr(grant, "capability", None)
        if capability == "cameras":
            changes["cameras"] = True
        elif capability == "music":
            changes["music"] = "full"
        elif capability == "things":
            sensitive = bool(getattr(grant, "sensitive", False)) and policy.profile != "kid"
            entities = frozenset(getattr(grant, "entities", ()))
            rules.append(GrantRule(entities=entities, sensitive=sensitive))
        elif capability in KINDS and capability != "scenes":
            kind_domains = frozenset(KINDS[capability])
            rooms = getattr(grant, "rooms", ()) or ()
            if rooms:
                rules.append(GrantRule(domains=kind_domains, rooms=frozenset(rooms)))
            else:
                if domains is not None:
                    domains = domains | kind_domains
                if capability == "media":
                    changes["media_hours"] = ()
    if domains is not policy.domains:
        changes["domains"] = domains
    if rules:
        changes["grants"] = (*policy.grants, *rules)
    return replace(policy, **changes) if changes else policy  # type: ignore[arg-type]


def with_allows(policy: Policy | None, overrides: dict[str, str]) -> Policy | None:
    """`policy` with one person's `allow` overrides added (#150).

    An allow is a kind (in the rooms the profile already has), the cameras or
    the music in full, exactly as a temporary grant without rooms adds them,
    less one thing: a Kid's TV and music hours stay. It is never a lock, the
    alarm, a garage door, a gate or a door (the check refuses those before it
    reads a kind), never a scene or a script, and it does nothing for Admin and
    Adult, who have no policy to add to.
    """
    if policy is None:
        return None
    domains = policy.domains
    changes: dict[str, object] = {}
    for capability, effect in overrides.items():
        if effect != "allow":
            continue
        if capability == "cameras":
            changes["cameras"] = True
        elif capability == "music":
            changes["music"] = "full"
        elif capability in KINDS and capability != "scenes" and domains is not None:
            domains = domains | frozenset(KINDS[capability])
    if domains is not policy.domains:
        changes["domains"] = domains
    return replace(policy, **changes) if changes else policy  # type: ignore[arg-type]


def with_denials(policy: Policy | None, profile: str, overrides: dict[str, str], *,
                 ended: bool = False) -> Policy | None:
    """`policy` with one person's `deny` overrides taken away (#150). Applied
    last, after the allows and the live grants, so a deny wins over all three.

    Admin and Adult have no policy; one that is denied something gets a policy
    that restricts that alone (as one given less of the music does, #67).
    Denying TV and music (`media`) also takes the music: it is the same kind.
    """
    denied = [capability for capability, effect in overrides.items() if effect == "deny"]
    if not denied:
        return policy
    if policy is None:
        policy = Policy(profile=profile, domains=None, sensitive=True, rooms=None,
                        destructive=True, settings=True, cameras=True, ended=ended)
    domains = policy.domains
    gone: frozenset[str] = policy.denied
    never: frozenset[str] = policy.never
    changes: dict[str, object] = {}
    for capability in denied:
        if capability == "cameras":
            changes["cameras"] = False
            never = never | CAMERA_DOMAINS
        elif capability == "music":
            changes["music"] = "none"
            never = never | MUSIC_DOMAINS
        elif capability in KINDS:
            gone = gone | frozenset(KINDS[capability])
            if capability == "media":
                changes["music"] = "none"
    never = never | gone
    if never:
        changes["never"] = never
    if gone:
        changes["denied"] = gone
        if domains is not None:
            changes["domains"] = domains - gone
    return replace(policy, **changes) if changes else policy  # type: ignore[arg-type]


def _denied(policy: Policy, domain: str, service: str, refs: set[str], facts: Facts) -> bool:
    """Whether this call touches a kind an admin denied this person (#150)."""
    if not policy.denied:
        return False
    if any(_domain_of(ref, facts) in policy.denied or ref.partition(".")[0] in policy.denied
           for ref in refs):
        return True
    return domain in policy.denied


def _runs(domain: str, service: str, refs: set[str], facts: Facts) -> list[str]:
    """The scenes, scripts and automations this call would run (#150):
    `scene.turn_on`, `script.turn_on`, `script.movie_night` as a service,
    `automation.trigger`, `homeassistant.turn_on` on one of them."""
    out: list[str] = []
    if domain == "script" and service not in ("turn_on", "turn_off", "toggle", "reload"):
        out.append(f"script.{service}")
    if service in RUN_VERBS:
        out += sorted(ref for ref in refs if _domain_of(ref, facts) in RUN_DOMAINS)
    return out


def _never_inside(policy: Policy, domain: str, service: str, refs: set[str],
                  facts: Facts) -> Refusal | None:
    """A person's "Never allowed" inside what they run (#150): a scene, a
    script or an automation that would act on a kind they may never use is
    refused, naming that thing; one Homeframe can't read is refused too."""
    for ran in _runs(domain, service, refs, facts):
        reached = policy.inside(ran) if policy.inside is not None else None
        if reached is None:
            return replace(_reason(policy, "override"), via=ran)
        for entity in reached:
            if _domain_of(entity, facts) in policy.never or \
                    entity.partition(".")[0] in policy.never:
                return replace(_reason(policy, "override"), touches=entity, via=ran)
    return None


def _granted(policy: Policy, domain: str, service: str, refs: set[str], facts: Facts) -> bool:
    """Whether a live grant rule allows every entity this call aims at (#126).

    Only calls on named things: never a delete, never a call whose service
    domain is not the things' own (`script.turn_on` on a lock), never a lock,
    the alarm or a garage door unless a confirmed grant names it, and never
    one of those for a Kid.
    """
    if not policy.grants or not refs or is_destructive(domain, service):
        return False
    generic = domain == "homeassistant" and service in GENERIC_VERBS
    # A call that by its own name opens the house counts every target as a door.
    door_call = domain in SENSITIVE_DOMAINS or "garage" in f"{domain}.{service}"
    for ref in refs:
        fact = facts(ref)
        ref_domain = fact.domain if fact is not None else ref.partition(".")[0]
        if not generic and ref_domain != domain:
            return False
        sensitive = door_call or is_sensitive(ref, fact)
        if sensitive and policy.profile == "kid":
            return False
        if not any(_rule_allows(policy, rule, ref, ref_domain, fact, sensitive)
                   for rule in policy.grants):
            return False
    return True


def _rule_allows(policy: Policy, rule: GrantRule, ref: str, ref_domain: str,
                 fact: Fact | None, sensitive: bool) -> bool:
    if ref in rule.entities:
        return rule.sensitive or not sensitive
    if sensitive or ref_domain not in rule.domains:
        return False
    rooms = rule.rooms if rule.rooms is not None else policy.rooms
    if rooms is None:
        return True
    return fact is not None and fact.area_id in rooms


#: What a screen may do with an approved scene or script (#65): run it, and
#: stop a script it started.
SCENE_VERBS: dict[str, frozenset[str]] = {
    "scene": frozenset({"turn_on"}),
    "script": frozenset({"turn_on", "toggle", "turn_off"}),
}


def _approved_run(policy: Policy, domain: str, service: str, refs: set[str]) -> bool:
    """Whether this call only runs scenes and scripts this policy was given."""
    if not policy.scenes:
        return False
    if domain == "script" and service not in SCENE_VERBS["script"] and service != "reload":
        # `script.movie_night` called as a service: that script, its data its fields.
        return f"script.{service}" in policy.scenes
    if domain in SCENE_VERBS and service in SCENE_VERBS[domain]:
        runs = refs
    elif domain == "homeassistant" and service in ("turn_on", "turn_off", "toggle"):
        runs = refs
        if any(ref.partition(".")[0] not in SCENE_VERBS for ref in runs):
            return False
    else:
        return False
    return bool(runs) and runs <= policy.scenes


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
    elif why == "guest_music":
        reason = "guest_music"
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
    if _denied(policy, domain, service, refs, facts):
        # One person's deny override (#150): before the grants, so it wins.
        return _reason(policy, "override")
    if policy.never and (inside := _never_inside(policy, domain, service, refs, facts)):
        # ... and inside a scene, a script or an automation it runs (#150).
        return inside
    if policy.denied and other_targets:
        # An area, a device or `all` could reach what was denied: refused too.
        return _reason(policy, "override")
    if not other_targets and _granted(policy, domain, service, refs, facts):
        # A live temporary grant names every one of these things (#126).
        return None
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
    if _approved_run(policy, domain, service, refs):
        # Approved by an admin and checked against Home Assistant (#65): the
        # profile's kinds and rooms are about switching things, not this.
        return None
    domains = {_domain_of(ref, facts) for ref in refs}
    if not (domain == "homeassistant" and service in GENERIC_VERBS):
        domains.add(domain)
    elif not refs:
        return _reason(policy, "target")
    if policy.domains is not None and not domains <= policy.domains:
        return _reason(policy, "kind")
    if policy.music != "full" and domains & MUSIC_DOMAINS:
        return _reason(policy, "guest_music" if policy.music == "queue" else "music")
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
#: `music` is every music command but adding to a queue (`music_add`, #67).
#: `media_request` is asking Seerr for a title (#103).
CATEGORIES: tuple[str, ...] = (
    "media", "media_request", "music", "music_add", "destructive", "settings", "cameras",
)
#: Profiles that may look in Seerr but not request (overseerr/requesting.py).
NO_REQUEST_PROFILES: frozenset[str] = frozenset({"kid", "guest"})


def check_category(
    policies: Iterable[Policy], category: str, *, now: datetime | None
) -> Refusal | None:
    """The first refusal for one of the screens' other routes (CATEGORIES)."""
    for policy in policies:
        if policy.ended:
            return _reason(policy, "ended")
        if category == "media":
            if "media_player" in policy.denied:
                return _reason(policy, "override")
            if policy.domains is not None and "media_player" not in policy.domains:
                return _reason(policy, "kind")
            if now is not None and policy.media_hours and not in_hours(now, policy.media_hours):
                return _reason(policy, "hours")
        elif category == "media_request" and policy.profile in NO_REQUEST_PROFILES:
            return _reason(policy, "request")
        elif category in ("music", "music_add"):
            wanted = "full" if category == "music" else "queue"
            if _MUSIC_RANK.get(policy.music, 0) < _MUSIC_RANK[wanted]:
                return _reason(policy, "guest_music" if policy.music == "queue" else "music")
            if now is not None and policy.media_hours and not in_hours(now, policy.media_hours):
                return _reason(policy, "hours")
        elif category == "destructive" and not policy.destructive:
            return _reason(policy, "destructive")
        elif category == "settings" and not policy.settings:
            return _reason(policy, "settings")
        elif category == "cameras" and not policy.cameras:
            return _reason(policy, "cameras")
    return None


def music_level(policies: Iterable[Policy]) -> str:
    """The least music any policy allows (#67): full, queue or none. No
    policy at all (Admin, Adult) is full; an ended guest none."""
    level = "full"
    for policy in policies:
        mine = "none" if policy.ended else policy.music
        if _MUSIC_RANK.get(mine, 0) < _MUSIC_RANK[level]:
            level = mine
    return level


def may_play_next(policies: Iterable[Policy]) -> bool:
    """Whether a "queue only" caller may put a song next (every policy that
    holds it to the queue says so)."""
    return all(policy.play_next for policy in policies if policy.music != "full")


def blocked(policies: Iterable[Policy], entity_id: str, facts: Facts) -> bool:
    """Whether this screen may never switch `entity_id` (to leave its tile off).

    Hours are left out: TV time comes and goes, and a tile that vanished at
    19:30 would be stranger than one that says so when tapped.
    """
    policies = list(policies)
    if not policies or _domain_of(entity_id, facts) in READ_ONLY_DOMAINS:
        return False
    domain = _domain_of(entity_id, facts)
    verb = "turn_on" if domain in SCENE_VERBS else "toggle"
    return check_call(policies, domain, verb, {entity_id}, facts=facts, now=None) is not None
