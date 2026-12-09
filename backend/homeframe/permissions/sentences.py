"""Sentence-trigger automations a Kid or Guest tablet's voice would still run
(#109, docs/PERMISSIONS.md "Voice").

Home Assistant runs an automation with a "Sentence" trigger before any
conversation agent, on every Assist pipeline. The scoped voice agent
(permissions/voice.py) is never asked: an automation that hears "unlock the
front door" unlocks it from a Kid tablet as from any other. Homeframe cannot
stop that; it can find such automations and say so where the scoped voice is
set up, with the fix: a condition on `trigger.device_id`, so that only the
grown-ups' devices run it.

An automation is listed when all of these hold:

- it has a sentence trigger (`trigger: conversation`, or the older
  `platform: conversation`);
- what it does touches a lock, the alarm, a garage door, a gate or a door, by
  the same walk the approved scenes and scripts get (permissions/scenes.py),
  or cannot be read (a templated target, a label, a step of an unknown kind):
  said as "could not be read", never passed over;
- none of its conditions asks which device heard the sentence
  (`trigger.device_id`, or `trigger.satellite_id`).

A blueprint automation keeps its triggers in the blueprint, where Homeframe
does not read them: it is not listed. Looked for only while a tablet has the
Kid or Guest profile with its voice on, at the times the approved scenes are
checked again (a reload in Home Assistant, a registry change, a reconnect,
every half hour).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.permissions.scenes import (
    CHECK_TIMEOUT_S,
    Source,
    Unreachable,
    _listed,
    _Refused,
    _Walk,
)

log = get_logger(__name__)

#: What a condition must mention to count as limiting the automation by device.
DEVICE_WORDS: tuple[str, ...] = ("trigger.device_id", "trigger.satellite_id")
#: At most this many automations read in one look, and this many listed.
MAX_AUTOMATIONS = 500
MAX_LISTED = 50
#: How long one look may take in all.
SCAN_TIMEOUT_S = 2 * CHECK_TIMEOUT_S


@dataclass(frozen=True)
class SentenceFinding:
    """One automation a scoped tablet's voice would still run."""

    entity_id: str
    #: The sentences it listens for, as written in the trigger.
    sentences: tuple[str, ...]
    #: "sensitive": it touches `touches`; "unreadable": Homeframe could not
    #: read everything it does.
    why: str
    touches: str | None = None

    def to_json(self, name: Callable[[str], str]) -> dict[str, Any]:
        return {"entity_id": self.entity_id, "name": name(self.entity_id),
                "sentences": list(self.sentences), "why": self.why, "touches": self.touches,
                "touches_name": name(self.touches) if self.touches else None}


def sentences(config: dict[str, Any]) -> tuple[str, ...]:
    """The sentences an automation's triggers listen for; empty when it has
    no sentence trigger."""
    out: list[str] = []
    found = False
    for trigger in _listed(config.get("triggers", config.get("trigger"))):
        if not isinstance(trigger, dict):
            continue
        if "conversation" not in (trigger.get("trigger"), trigger.get("platform")):
            continue
        if trigger.get("enabled") is False:
            continue
        found = True
        out += [str(command).strip() for command in _listed(trigger.get("command"))
                if isinstance(command, str) and command.strip()]
    # A sentence trigger whose sentences could not be read is still one.
    return tuple(out) if out else (("",) if found else ())


def _mentions_device(condition: Any) -> bool:
    if isinstance(condition, str):
        return any(word in condition for word in DEVICE_WORDS)
    if not isinstance(condition, dict) or condition.get("enabled") is False:
        return False
    kind = condition.get("condition")
    if kind == "template":
        return _mentions_device(condition.get("value_template"))
    # All of these must hold, or none of these may: either way the device is asked.
    # "Any of these" is not a limit: another branch lets every device through.
    for key in ("and", "not"):
        if kind == key or key in condition:
            return any(_mentions_device(c)
                       for c in _listed(condition.get("conditions", condition.get(key))))
    return False


def device_limited(config: dict[str, Any]) -> bool:
    """Whether a condition of the automation asks which device heard it."""
    return any(_mentions_device(c)
               for c in _listed(config.get("conditions", config.get("condition"))))


async def inspect_automation(entity_id: str, source: Source) -> SentenceFinding | None:
    """This automation as a finding, or None: no sentence trigger, limited by
    device, or everything it does read and clear of the house's locks.
    Raises `Unreachable` when Home Assistant could not be asked."""
    config = await source.automation(entity_id)
    if config is None or "use_blueprint" in config:
        return None
    said = sentences(config)
    if not said or device_limited(config):
        return None
    said = tuple(s for s in said if s)
    walk = _Walk(source)
    walk.seen.add(entity_id)
    try:
        await walk.steps(config.get("actions", config.get("action")))
    except _Refused as refused:
        if refused.why == "sensitive":
            return SentenceFinding(entity_id, said, "sensitive", refused.touches)
        return SentenceFinding(entity_id, said, "unreadable")
    return None


class SentenceGuard:
    """The sentence automations found at the last look, for the admin."""

    def __init__(self, ctx: Any, *, source: Callable[[], Any] | None = None) -> None:
        self._ctx = ctx
        self._source = source
        self._found: list[SentenceFinding] = []
        self._checked_at: float | None = None

    def wanted(self) -> bool:
        """A tablet's voice is scoped: there is somebody to warn."""
        from homeframe.voice.scoped import scoped_voice_of

        try:
            return any(row.get("scope") for row in scoped_voice_of(self._ctx).scopes())
        except Exception:  # noqa: BLE001 - no panels yet, or a half-built context
            return False

    def _name(self, entity_id: str) -> str:
        permissions = getattr(self._ctx, "permissions", None)
        fact = permissions.facts(entity_id) if permissions is not None else None
        return fact.name if fact is not None and fact.name else entity_id

    def status(self) -> dict[str, Any]:
        """What the admin is shown. `checked_at` None: not looked for yet (no
        scoped tablet, or Home Assistant could not be asked)."""
        if not self.wanted():
            return {"checked_at": None, "automations": []}
        return {"checked_at": self._checked_at,
                "automations": [f.to_json(self._name) for f in self._found[:MAX_LISTED]]}

    def stale(self) -> bool:
        """Wanted, and never looked for: an admin just made a tablet Kid or Guest."""
        return self._checked_at is None and self.wanted()

    async def scan(self) -> None:
        """Look again. Home Assistant away leaves the last answer as it was."""
        if not self.wanted():
            self._found, self._checked_at = [], None
            return
        try:
            found = await asyncio.wait_for(self._scan(), SCAN_TIMEOUT_S)
        except (Unreachable, TimeoutError):
            return
        self._found, self._checked_at = found, time.time()

    async def _scan(self) -> list[SentenceFinding]:
        from homeframe.permissions.scenes import HaSource

        source = self._source() if self._source is not None else HaSource(self._ctx)
        found: list[SentenceFinding] = []
        for entity_id in sorted(await source.automations())[:MAX_AUTOMATIONS]:
            finding = await inspect_automation(entity_id, source)
            if finding is not None:
                found.append(finding)
        if found:
            log.info("permissions_sentence_automations", count=len(found))
        return found

