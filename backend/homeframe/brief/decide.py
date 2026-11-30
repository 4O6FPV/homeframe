"""Would this brief run now, for this person? (§16.1, shadow mode)

Pure: the brief, the person, the time and a way to read a state in, a yes or a
plain reason out ("it is not a workday", "Alex is still asleep"). The shadow
runner (brief/shadow.py) and the admin's "right now" line both ask here, so
the log and the editor can never disagree about why.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from homeframe.brief.briefs import SECTION_IDS, Brief, Trigger

__all__ = [
    "SECTION_IDS",
    "TRUE",
    "clock",
    "decide",
    "sentence",
    "speaking_room",
    "state_of",
    "trigger_matches",
]

StateRead = Callable[[str], dict[str, Any] | None]

TRUE = {"on", "true", "yes", "1", "home"}
_ASLEEP = {"asleep", "in_bed", "sleeping"}
_UNKNOWN = {"", "unknown", "unavailable", "none"}


def state_of(read: StateRead, entity: str | None) -> str | None:
    if not entity:
        return None
    try:
        state = read(entity)
    except Exception:  # noqa: BLE001 - an unreadable state is an unknown one
        return None
    value = str((state or {}).get("state") or "").strip().lower()
    return None if value in _UNKNOWN else value


def first_name(name: str | None, entity_id: str) -> str:
    if name:
        return name.split()[0]
    return entity_id.split(".", 1)[-1].split("_")[0].title()


def clock(at: datetime) -> str:
    return f"{at.hour % 12 or 12}:{at.minute:02d}"


def is_workday(brief: Brief, now: datetime, read: StateRead) -> bool:
    """The brief's "works today" signal when it has one, else Monday to Friday."""
    entity = brief.when.workday_entity
    if not entity:
        return now.weekday() < 5
    return state_of(read, entity) in TRUE


def decide(
    brief: Brief,
    person: str,
    now: datetime,
    read: StateRead,
    *,
    done_today: bool,
    name: str | None = None,
) -> tuple[bool, str]:
    who = first_name(name, person)
    if not brief.on:
        return False, "the brief is off"
    when = brief.when
    if when.follow_entity:
        switch = state_of(read, when.follow_entity)
        if switch is None:
            # As Home Assistant's own "state: on" reads it: unavailable is not on.
            return False, "its switch in Home Assistant is not answering"
        if switch not in TRUE:
            return False, "its switch in Home Assistant is off"
    hhmm = now.strftime("%H:%M")
    if hhmm < when.start:
        return False, f"it is before {when.start}"
    if hhmm >= when.end:
        return False, f"it is after {when.end}"
    if when.days == "workdays" and not is_workday(brief, now, read):
        return False, "it is not a workday"
    if when.once_a_day and done_today:
        return False, "already briefed today"
    for guard in when.never_when:
        if guard.kind == "away":
            if state_of(read, guard.entity or person) not in (None, *TRUE):
                return False, f"{who} is away"
        elif guard.kind == "asleep":
            if state_of(read, guard.entity) in _ASLEEP:
                return False, f"{who} is still asleep"
        elif state_of(read, guard.entity) in TRUE:
            return (
                False,
                "the house is on vacation" if guard.kind == "vacation" else "guests are staying",
            )
    return True, ""


def trigger_matches(trigger: Trigger, old: str | None, new: str | None) -> bool:
    """A state change that starts this trigger (before any hold)."""
    if trigger.kind == "time":
        return False
    before, after = (str(v or "").strip().lower() for v in (old, new))
    # From unknown is Home Assistant (re)starting or a first snapshot, not a morning.
    if before == after or after in _UNKNOWN or before in _UNKNOWN:
        return False
    if trigger.from_states and before not in {s.lower() for s in trigger.from_states}:
        return False
    if trigger.to_states and after not in {s.lower() for s in trigger.to_states}:
        return False
    return True


def speaking_room(brief: Brief, room: str | None, also: Iterable[str | None] = ()) -> str | None:
    """Where it would speak: the first of the rooms they are in (`room`, then
    `also`, as the brief's sensors read them) that has a speaker, a room without
    one taking the room it speaks for; else the default."""
    where = brief.where
    if not where.speakers:
        return None
    for candidate in (room, *also):
        speaker = where.speak_for.get(candidate, candidate) if candidate else None
        if speaker and (not where.speaker_rooms or speaker in where.speaker_rooms):
            return speaker
    return where.default_room


def sentence(name: str, room_name: str | None, at: datetime) -> str:
    where = f" in the {room_name}" if room_name else ""
    return f"Would brief {name}{where} at {clock(at)}."
