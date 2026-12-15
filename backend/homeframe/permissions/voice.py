"""The scoped voice assistant's check: may a Kid or Guest tablet's voice do
this? Pure, like policy.py, so every allowed and refused category can be
asked in a test (#68, docs/PERMISSIONS.md "Voice").

A Kid or Guest tablet keeps its wake word, but its voice goes through the
Homeframe integration's scoped conversation agent in Home Assistant
(custom_components/homeframe/conversation.py). That agent recognizes what was
said with Home Assistant's own sentence matcher, works out which entities the
intent would act on, and asks this check (`POST /api/integration/v1/voice/check`)
before anything runs. Only what is allowed is handed on to Home Assistant's
built-in agent; everything else gets a calm spoken answer and a line in the
audit trail.

The rules, in order:

1. An ended Guest, or a profile whose voice is off: nothing.
2. Intents that are never allowed, whatever the options: announcements to other
   rooms (`HassBroadcast`), asking Seerr for a movie or show (#103), giving
   somebody access (#239, voice/grant.py).
3. The hard rule: a lock, the alarm, a garage door, a gate or a door is refused,
   always (policy.py `is_sensitive`, the same test the taps get).
4. Scenes and scripts only when the admin approved that one and its check
   against Home Assistant said it touches no lock (#65, permissions/scenes.py).
5. Things to switch (lights, fans, covers, climate): only in the screen's own
   room (and, for a person the house's voice ID knows, their own rooms, #126),
   and only the categories allowed. A request Homeframe can't place in a room
   is refused.
6. Timers, weather, the time, lists, messages and music: by category; music
   also by the screen's music level and a Kid's TV and music hours.
7. Homeframe's household actions (#131, voice/actions.py): a camera, the
   calendar, the photos or the morning brief only on the screens of the
   screen's own room (a camera only where the profile may see the cameras),
   today's calendar only for that room, and a Homeframe list by the lists
   category (`check_action`, asked again when the action runs).
8. Anything else, including an intent Homeframe has never heard of: refused.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime

from homeframe.permissions.model import VOICE_DOMAINS, Hours
from homeframe.permissions.policy import Facts, in_hours, is_sensitive

#: What a refused request hears, by profile.
SPEECH: dict[str, str] = {
    "kid": "That needs a grown-up.",
    "guest": "That's not available on this screen.",
}
DEFAULT_SPEECH = SPEECH["guest"]

#: Intents with no target, by the category that allows them.
INTENT_CATEGORIES: dict[str, str] = {
    "HassStartTimer": "timers",
    "HassCancelTimer": "timers",
    "HassCancelAllTimers": "timers",
    "HassIncreaseTimer": "timers",
    "HassDecreaseTimer": "timers",
    "HassPauseTimer": "timers",
    "HassUnpauseTimer": "timers",
    "HassTimerStatus": "timers",
    "HassGetWeather": "weather",
    "HassGetCurrentTime": "time",
    "HassGetCurrentDate": "time",
    "HassShoppingListAddItem": "lists",
    "HassShoppingListCompleteItem": "lists",
    "HassListAddItem": "lists",
    "HassListCompleteItem": "lists",
    # Homeframe's own: one song to the end of the room's queue (the scoped
    # agent hears "add <song> to the queue" itself).
    "HomeframeQueueSong": "music",
    # A voice message to one of the household (#70, voice/message.py).
    "HomeframeSendMessage": "messages",
    # "Add milk to the shopping list", a Homeframe list (#131, voice/actions.py).
    "HomeframeAddToList": "lists",
}
#: Homeframe's household actions that put something on screens or read the
#: calendar (#131): the profile's voice must be on, and where they reach is
#: checked when the action runs (`check_action`, voice/actions.py), where the
#: screens are known.
SHOW_CAMERA_INTENT = "HomeframeShowCamera"
ROOM_INTENTS: frozenset[str] = frozenset({
    SHOW_CAMERA_INTENT, "HomeframeShowOnScreen", "HomeframeWhatsOn",
    # "Take it off the TV" (#241): its own room's screens, as showing is.
    "HomeframeClearScreen",
})
#: Intents that act on named things: each target is checked.
TARGET_INTENTS: frozenset[str] = frozenset({
    "HassTurnOn", "HassTurnOff", "HassToggle", "HassLightSet", "HassSetPosition",
    "HassFanSetSpeed", "HassClimateSetTemperature", "HassGetState",
    "HassClimateGetTemperature",
})
#: Never, for Kid or Guest, whatever the options say.
NEVER_INTENTS: dict[str, str] = {
    "HassBroadcast": "announce",
    "HomeframeRequestMedia": "media_request",
    # Giving somebody access by voice (#239): a grown-up's voice only.
    "HomeframeGrantAccess": "grant",
}
#: Harmless: nothing happens ("never mind").
ALWAYS_INTENTS: frozenset[str] = frozenset({"HassNevermind"})
#: A domain -> the category that switches it (lights, fans, covers, climate).
DOMAIN_CATEGORY: dict[str, str] = {
    domain: category for category, domains in VOICE_DOMAINS.items() for domain in domains
}
_MUSIC_RANK: dict[str, int] = {"none": 0, "queue": 1, "full": 2}


@dataclass(frozen=True)
class VoicePolicy:
    """One Kid or Guest screen's voice, made concrete."""

    profile: str
    #: The categories allowed (model.py VOICE_CATEGORIES).
    allow: frozenset[str]
    #: The screen's own room (a Home Assistant area); None: not placed.
    room: str | None
    #: Scenes and scripts the admin listed.
    scenes: frozenset[str] = frozenset()
    #: The profile's voice is on.
    enabled: bool = True
    #: A Guest profile past its last day.
    ended: bool = False
    #: The screen's music level (full, queue, none).
    music: str = "full"
    #: A Kid's TV and music hours; empty: any time.
    media_hours: tuple[Hours, ...] = ()
    #: A known person's own rooms (#126), allowed besides `room`.
    rooms: frozenset[str] = frozenset()
    #: An Adult screen holding a voice it does not recognize to this
    #: cautious profile (#126); a voice it knows is held to its person.
    unknown: bool = False
    #: A person's "Never allowed" (#150, policy.py `Policy.never`): looked for
    #: inside an approved scene or script, with what each one reaches.
    never: frozenset[str] = frozenset()
    inside: Callable[[str], tuple[str, ...] | None] | None = field(
        default=None, compare=False, repr=False)


@dataclass(frozen=True)
class VoiceVerdict:
    allow: bool
    profile: str
    #: The category that allowed it, or the one asked for.
    category: str | None = None
    #: Why not, for the audit trail: off, ended, never, sensitive, scene,
    #: kind, room, target, music, hours, cameras, intent, override (a
    #: person's "Never allowed" inside an approved scene, #150).
    why: str | None = None
    #: The entity that was refused, when one was.
    target: str | None = None
    speech: str | None = None
    #: Every entity it would act on, for the trail.
    targets: tuple[str, ...] = field(default_factory=tuple)


def refusal_speech(profile: str) -> str:
    return SPEECH.get(profile, DEFAULT_SPEECH)


def _no(policy: VoicePolicy, why: str, *, category: str | None = None,
        target: str | None = None, targets: Iterable[str] = ()) -> VoiceVerdict:
    return VoiceVerdict(allow=False, profile=policy.profile, category=category, why=why,
                        target=target, speech=refusal_speech(policy.profile),
                        targets=tuple(targets))


def _yes(policy: VoicePolicy, category: str | None,
         targets: Iterable[str] = ()) -> VoiceVerdict:
    return VoiceVerdict(allow=True, profile=policy.profile, category=category,
                        targets=tuple(targets))


def check_voice(
    policy: VoicePolicy,
    intent: str,
    targets: Iterable[str],
    *,
    facts: Facts,
    now: datetime | None,
) -> VoiceVerdict:
    """Whether this screen's voice may run `intent` on `targets` (the entity
    ids Home Assistant would act on, as the scoped agent resolved them)."""
    refs = sorted({str(t).strip().lower() for t in targets if str(t).strip()})
    if policy.ended:
        return _no(policy, "ended", targets=refs)
    if not policy.enabled:
        return _no(policy, "off", targets=refs)
    if intent in ALWAYS_INTENTS:
        return _yes(policy, None)
    if intent in NEVER_INTENTS:
        return _no(policy, "never", category=NEVER_INTENTS[intent], targets=refs)
    # The hard rule first, whatever the intent: a lock, the alarm, a garage, a door.
    for ref in refs:
        if is_sensitive(ref, facts(ref)):
            return _no(policy, "sensitive", target=ref, targets=refs)
    if intent in INTENT_CATEGORIES:
        category = INTENT_CATEGORIES[intent]
        if category not in policy.allow:
            return _no(policy, "kind", category=category, targets=refs)
        if category == "music":
            if _MUSIC_RANK.get(policy.music, 0) < _MUSIC_RANK["queue"]:
                return _no(policy, "music", category=category)
            if now is not None and policy.media_hours and not in_hours(now, policy.media_hours):
                return _no(policy, "hours", category=category)
        return _yes(policy, category, refs)
    if intent in TARGET_INTENTS:
        return _check_targets(policy, refs, facts)
    if intent in ROOM_INTENTS:
        # A camera by voice is its own tick, off as a Kid or Guest profile
        # comes (model.py DEFAULT_VOICE): not on its own room's screens either.
        if intent == SHOW_CAMERA_INTENT and "cameras" not in policy.allow:
            return _no(policy, "kind", category="cameras", targets=refs)
        # Where it reaches is asked when it runs (`check_action`).
        return _yes(policy, None, refs)
    return _no(policy, "intent", targets=refs)


def check_action(
    policy: VoicePolicy,
    intent: str,
    *,
    rooms: Iterable[str | None] = (),
    cameras: bool = True,
    facts: Facts,
    now: datetime | None,
) -> VoiceVerdict:
    """Whether this screen's voice may run one of Homeframe's household actions
    (#131). `rooms`: the room of every screen it would reach (None: a screen in
    no room), or the room whose calendar is asked for. `cameras`: the profile
    may see the cameras at all. A Kid or Guest voice reaches its own room's
    screens (and, a person the voice ID knows, their own rooms) and no other,
    and a camera only when the profile's voice has `cameras` ticked."""
    verdict = check_voice(policy, intent, [], facts=facts, now=now)
    if not verdict.allow or intent not in ROOM_INTENTS:
        return verdict
    if intent == SHOW_CAMERA_INTENT and not cameras:
        return _no(policy, "cameras", category="cameras")
    own = policy.rooms | ({policy.room} if policy.room else set())
    wanted = list(rooms)
    if not wanted or any(room is None or room not in own for room in wanted):
        return _no(policy, "room")
    return _yes(policy, None)


def _check_targets(policy: VoicePolicy, refs: list[str], facts: Facts) -> VoiceVerdict:
    if not refs:
        # "Turn everything off": Homeframe can't see what that reaches.
        return _no(policy, "target")
    categories: set[str] = set()
    for ref in refs:
        fact = facts(ref)
        domain = fact.domain if fact is not None else ref.partition(".")[0]
        if domain in ("scene", "script"):
            if ref not in policy.scenes:
                return _no(policy, "scene", target=ref, targets=refs)
            if policy.never:
                # A person's "Never allowed" reaches inside it (#150).
                reached = policy.inside(ref) if policy.inside is not None else None
                if reached is None:
                    return _no(policy, "override", target=ref, targets=refs)
                for entity in reached:
                    inner = facts(entity)
                    kind = inner.domain if inner is not None else entity.partition(".")[0]
                    if kind in policy.never:
                        return _no(policy, "override", target=entity, targets=refs)
            categories.add("scenes")
            continue
        category = DOMAIN_CATEGORY.get(domain)
        if category is None or category not in policy.allow:
            return _no(policy, "kind", category=category, target=ref, targets=refs)
        rooms = policy.rooms | ({policy.room} if policy.room else set())
        if fact is None or fact.area_id is None or fact.area_id not in rooms:
            return _no(policy, "room", category=category, target=ref, targets=refs)
        categories.add(category)
    first = sorted(categories)[0] if len(categories) == 1 else ",".join(sorted(categories))
    return _yes(policy, first, refs)
