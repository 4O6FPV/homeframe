"""What the realtime assistant may do, for whoever is speaking (#241).

A realtime model hears the request itself, so Home Assistant's sentence
matcher and the scoped agent (custom_components/homeframe/conversation.py) are
not in the way: everything the model wants done comes to Homeframe as a tool
call, and every tool call is decided here first.

The rules, in order:

1. A screen that is not on the realtime list, or realtime voice turned off:
   nothing (the session is refused before any sound leaves the house).
2. A Kid or Guest screen, or an Adult screen holding a voice it does not
   recognize (#126): the scoped voice's own check (permissions/voice.py
   `check_voice`), with the speaker resolved the same way (a known grown-up
   on a Kid screen gets the house's voice when the Kid profile allows it).
   A lock, the garage or the alarm is refused there always.
3. The house's own voice (an Adult screen, or a grown-up recognized): things
   to switch anywhere (`HOUSE_DOMAINS`: no scenes or scripts), except a lock,
   a garage door, the alarm, a gate or a door (policy.py `is_sensitive`),
   which are refused unless BOTH an adult allowed realtime voice to reach
   them (settings.py `sensitive`) AND the house's voice ID recognizes a
   grown-up speaking right now. The model's own
   word on who is speaking counts for nothing.
4. Anything else, a tool Homeframe has never heard of included: refused.

Pure, like permissions/voice.py, so each case can be asked in a test.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from homeframe.permissions.policy import Facts, is_sensitive
from homeframe.permissions.voice import TARGET_INTENTS, VoicePolicy, check_voice, refusal_speech

#: What a refused sensitive request hears on the house's own voice.
SENSITIVE_SPEECH = "I can't do that by voice. Use the app or the screen."
UNKNOWN_SPEECH = "I can't do that here."
#: What the house's own realtime voice may switch. A scene, a script or an
#: automation can reach anything inside it, so none of them, by voice, yet.
HOUSE_DOMAINS: frozenset[str] = frozenset({
    "light", "switch", "fan", "cover", "climate", "media_player", "input_boolean",
    "lock", "alarm_control_panel",
})


@dataclass(frozen=True)
class Speaker:
    """Who the request is held to. `policy` None: the house's own voice.
    `adult`: the house's voice ID (or Home Assistant's user) recognizes a
    grown-up speaking now, never the model's guess."""

    policy: VoicePolicy | None
    adult: bool = False


@dataclass(frozen=True)
class Decision:
    allow: bool
    #: Why not, for the audit trail: the scoped check's word, or sensitive,
    #: sensitive_unrecognized (allowed by an adult but no grown-up heard), intent.
    why: str | None = None
    speech: str | None = None
    target: str | None = None
    targets: tuple[str, ...] = field(default_factory=tuple)
    #: The scoped profile it was held to, None for the house's own voice.
    profile: str | None = None


def decide(
    speaker: Speaker,
    intent: str,
    targets: Iterable[str],
    *,
    facts: Facts,
    now: datetime | None,
    sensitive_allowed: bool,
) -> Decision:
    refs = tuple(sorted({str(t).strip().lower() for t in targets if str(t).strip()}))
    if speaker.policy is not None:
        verdict = check_voice(speaker.policy, intent, refs, facts=facts, now=now)
        return Decision(allow=verdict.allow, why=verdict.why, speech=verdict.speech,
                        target=verdict.target, targets=refs, profile=verdict.profile)
    if intent not in TARGET_INTENTS or not refs:
        return Decision(allow=False, why="intent", speech=UNKNOWN_SPEECH, targets=refs)
    for ref in refs:
        fact = facts(ref)
        domain = fact.domain if fact is not None else ref.partition(".")[0]
        if domain not in HOUSE_DOMAINS:
            return Decision(allow=False, why="kind", speech=UNKNOWN_SPEECH,
                            target=ref, targets=refs)
    for ref in refs:
        if not is_sensitive(ref, facts(ref)):
            continue
        if not sensitive_allowed:
            return Decision(allow=False, why="sensitive", speech=SENSITIVE_SPEECH,
                            target=ref, targets=refs)
        if not speaker.adult:
            return Decision(allow=False, why="sensitive_unrecognized",
                            speech=refusal_speech("kid"), target=ref, targets=refs)
    return Decision(allow=True, targets=refs)
