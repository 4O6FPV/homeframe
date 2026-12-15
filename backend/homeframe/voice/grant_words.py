"""The words of a grant by voice (#239, docs/PERMISSIONS.md "Grants by
voice"): "let Sam use the TV for an hour", "let Mia use the lights for 30
minutes". Pure, so every word the voice could hear can be asked in a test.

- `access(words)`: what is asked for, as a grant's capability (grants.py
  `CAPABILITIES`), or the sensitive thing that is never given by voice (a
  lock, the alarm, the garage, a door, a gate, the cameras, the admin), or
  nothing known.
- `duration(words)`: how long, as a `timedelta` ("an hour", "half an hour",
  "90 minutes", "two and a half hours", "the evening" is not a length and
  is not guessed).
- `said_duration(delta)`: the length as it is said back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta

#: A grant by voice lasts at most this long; longer is the admin's page.
VOICE_GRANT_MAX = timedelta(hours=24)
#: And at least this long.
VOICE_GRANT_MIN = timedelta(minutes=1)

#: Words for what is never given by voice: the hard rule's things, and the
#: cameras and the admin pages, which an adult gives on the Permissions page.
SENSITIVE: dict[str, str] = {
    "lock": "the locks", "locks": "the locks", "unlock": "the locks", "deadbolt": "the locks",
    "door": "the doors", "doors": "the doors", "front door": "the doors",
    "back door": "the doors",
    "garage": "the garage", "garage door": "the garage",
    "gate": "the gate", "gates": "the gate",
    "alarm": "the alarm", "security": "the alarm", "security system": "the alarm",
    "camera": "the cameras", "cameras": "the cameras", "doorbell": "the cameras",
    "admin": "the admin pages", "settings": "the admin pages", "permissions": "the admin pages",
    "homeframe": "the admin pages",
}
#: Words for what may be given by voice -> the grant's capability.
KINDS: dict[str, str] = {
    "light": "lights", "lights": "lights", "lamp": "lights", "lamps": "lights",
    "switch": "switches", "switches": "switches", "plug": "switches", "plugs": "switches",
    "fan": "fans", "fans": "fans",
    "blind": "covers", "blinds": "covers", "shade": "covers", "shades": "covers",
    "curtain": "covers", "curtains": "covers", "window covering": "covers",
    "heat": "climate", "heating": "climate", "heater": "climate", "thermostat": "climate",
    "air conditioning": "climate", "ac": "climate", "a c": "climate", "cooling": "climate",
    "heating and cooling": "climate", "temperature": "climate",
    "tv": "media", "television": "media", "telly": "media", "tv and music": "media",
    "movies": "media", "shows": "media", "speakers": "media", "speaker": "media",
    "music": "music",
    "list": "lists", "lists": "lists", "shopping list": "lists", "to do list": "lists",
    "calendar": "calendars", "calendars": "calendars",
    "vacuum": "vacuums", "robot vacuum": "vacuums", "vacuums": "vacuums",
}
#: "use the TV" is the TV and music; "watch TV" too.
_LEAD = re.compile(
    r"^(?:(?:use|have|control|watch|play|turn on|switch|change|run|access|access to|"
    r"to use|to have|to watch)\s+)?(?:(?:the|my|our|their|his|her)\s+)?",
    re.IGNORECASE)
_TV = re.compile(r"(?:^|\s)(tvs?|television|telly)$", re.IGNORECASE)

_NUMBERS: dict[str, float] = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "fifty": 50,
    "sixty": 60, "ninety": 90, "a couple of": 2, "a couple": 2, "couple of": 2,
    "a few": 3, "few": 3, "twenty four": 24,
}
_UNIT = re.compile(r"^(min|mins|minute|minutes|hr|hrs|hour|hours|day|days)$")


@dataclass(frozen=True)
class Access:
    """What a grant by voice asks for."""

    #: The grant's capability, when it is one voice may give.
    capability: str | None = None
    #: The sensitive thing asked for, in words ("the locks"): never by voice.
    sensitive: str | None = None
    #: The words named a TV ("the TV", "the playroom TV"): the TV and music
    #: may go to that TV itself, where a TV can be found.
    tv: str | None = None


def _clean(words: str) -> str:
    said = re.sub(r"[^a-z0-9. ]+", " ", str(words or "").casefold())
    # A point only between digits ("1.5 hours"); any other is a stop.
    return " ".join(re.sub(r"(?<!\d)\.|\.(?!\d)", " ", said).split())


def access(words: str) -> Access:
    """What `words` ask for ("the TV", "the lights", "the front door")."""
    said = _clean(words)
    said = _LEAD.sub("", said, count=1).strip()
    if not said:
        return Access()
    tokens = said.split()
    # The hard rule first, wherever the word is: "the front door light" is a
    # door to Homeframe's check too, and is not given by voice.
    for size in (2, 1):
        for i in range(len(tokens) - size + 1):
            phrase = " ".join(tokens[i:i + size])
            if phrase in SENSITIVE:
                return Access(sensitive=SENSITIVE[phrase])
    if said in KINDS:
        capability = KINDS[said]
        return Access(capability=capability, tv=said if capability == "media" and
                      _TV.search(said) else None)
    if _TV.search(said):
        # "the playroom TV": the TV and music, on that TV.
        return Access(capability="media", tv=said)
    for kind in sorted(KINDS, key=len, reverse=True):
        if said.endswith(f" {kind}") or said.startswith(f"{kind} "):
            return Access(capability=KINDS[kind])
    return Access()


def duration(words: str) -> timedelta | None:
    """How long `words` say ("an hour", "30 minutes", "an hour and a half",
    "half an hour", "2 hours"); None when they say no length."""
    said = _clean(words).removeprefix("for ").strip()
    said = said.replace("another ", "an ").replace("the next ", "")
    if not said:
        return None
    if said in ("half an hour", "a half hour", "half hour"):
        return timedelta(minutes=30)
    if said in ("quarter of an hour", "a quarter of an hour", "a quarter hour", "quarter hour"):
        return timedelta(minutes=15)
    if said in ("the day", "a day", "one day", "the whole day", "all day", "24 hours"):
        return timedelta(hours=24)
    half = 0.0
    for tail in (" and a half", " and half"):
        if said.endswith(tail):
            said, half = said[: -len(tail)].strip(), 0.5
    parts = said.rsplit(" ", 1)
    if len(parts) != 2 or not _UNIT.match(parts[1]):
        return None
    amount = _amount(parts[0])
    if amount is None or amount <= 0:
        return None
    amount += half
    unit = parts[1]
    if unit.startswith("min"):
        return timedelta(minutes=amount)
    if unit.startswith("day"):
        return timedelta(days=amount)
    return timedelta(hours=amount)


def _amount(words: str) -> float | None:
    words = words.strip()
    for tail in (" and a half", " and half"):
        if words.endswith(tail):  # "two and a half" (hours)
            whole = _amount(words[: -len(tail)])
            return None if whole is None else whole + 0.5
    try:
        return float(words)
    except ValueError:
        pass
    if words in _NUMBERS:
        return _NUMBERS[words]
    head, _, tail = words.partition(" ")
    if head in _NUMBERS and tail in _NUMBERS and _NUMBERS[head] >= 20 and _NUMBERS[tail] < 10:
        return _NUMBERS[head] + _NUMBERS[tail]  # "twenty five"
    return None


def said_duration(delta: timedelta) -> str:
    """"1 hour", "30 minutes", "1 hour and 30 minutes"."""
    minutes = round(delta.total_seconds() / 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour" + ("" if hours == 1 else "s"))
    if minutes or not hours:
        parts.append(f"{minutes} minute" + ("" if minutes == 1 else "s"))
    return " and ".join(parts)
