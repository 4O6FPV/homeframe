"""The words a brief would say, from the one assembled brief (brief/assemble.py).

- **full**: the server's own template, every fact the brief says, in its order.
- **short**: the same facts, fewer: the greeting and the first three. Live, the
  short voice hands these facts to the household's assistant to say in two or
  three sentences; in shadow mode nothing is sent anywhere, so the preview
  shows the facts it would be given.

Each section says something only when there is something to say: rain from a
40 % chance, a sleep line only with a figure, no reminders line without one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

RAIN_FROM = 40
SHORT_FACTS = 3

_CONDITION = {
    "clear-night": "clear",
    "sunny": "sunny",
    "partlycloudy": "partly cloudy",
    "cloudy": "cloudy",
    "rainy": "rainy",
    "pouring": "pouring",
    "snowy": "snowy",
    "snowy-rainy": "sleety",
    "fog": "foggy",
    "hail": "hailing",
    "lightning": "stormy",
    "lightning-rainy": "stormy",
    "windy": "windy",
    "windy-variant": "windy",
    "exceptional": "unsettled",
}


def _first(name: str) -> str:
    return (name or "").split()[0] if name else ""


def _greeting(facts: Mapping[str, Any]) -> str:
    names = []
    if facts.get("person"):
        names.append(_first(facts["person"].get("name", "")))
    for entry in facts.get("people") or []:
        if entry.get("person"):
            names.append(_first(entry["person"].get("name", "")))
    names = [n for n in names if n]
    if not names:
        return "Good morning."
    joined = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    return f"Good morning, {joined}."


def _at(value: str | None) -> str:
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return ""
    hour = moment.hour % 12 or 12
    return f"{hour}" if moment.minute == 0 else f"{hour}:{moment.minute:02d}"


def _degrees(value: Any) -> str | None:
    try:
        return f"{round(float(value))}°"
    except (TypeError, ValueError):
        return None


def _weather(facts: Mapping[str, Any], *, short: bool) -> str | None:
    weather = facts.get("weather") or {}
    now = _degrees(weather.get("temperature"))
    condition = _CONDITION.get(str(weather.get("condition") or ""), "")
    if not now and not condition:
        return None
    head = f"{now} and {condition}" if now and condition else (now or condition.capitalize())
    if short:
        return f"{head}."
    parts = [head]
    high, low = _degrees(weather.get("high")), _degrees(weather.get("low"))
    if high:
        parts.append(f"high {high}")
    if low:
        parts.append(f"low {low}")
    chance = weather.get("rain_chance")
    if isinstance(chance, (int, float)) and chance >= RAIN_FROM:
        parts.append(f"{round(chance)}% chance of rain")
    return ", ".join(parts) + "."


def _events(facts: Mapping[str, Any], *, short: bool) -> str | None:
    timed = [e for e in facts.get("events") or [] if not e.get("all_day") and e.get("title")]
    if not timed:
        return None
    said = [f"{e['title']} at {_at(e.get('start'))}" for e in timed[: 1 if short else 3]]
    return ", then ".join(said) + "."


def _commutes(facts: Mapping[str, Any]) -> str | None:
    """"Downtown is 19 minutes away today." when the calendar says where they
    go, else every place: "Drive times: Office 14 minutes, Downtown 19."""
    places = [c for c in facts.get("commutes") or [] if c.get("name") and c.get("minutes")]
    if not places:
        return None
    if places[0].get("today"):
        return f"{places[0]['name']} is {places[0]['minutes']} minutes away today."
    said = [f"{c['name']} {c['minutes']} minutes" for c in places]
    return f"Drive times: {', '.join(said)}."


def _leave(facts: Mapping[str, Any], *, short: bool) -> str | None:
    leaves = [leave for leave in facts.get("leave_by") or [] if leave.get("at")]
    if not leaves:
        return _commutes(facts)
    leave = leaves[0]
    if short or not leave.get("event"):
        return f"Leave by {_at(leave['at'])}."
    return f"Leave by {_at(leave['at'])} for {leave['event']}."


def _sleep(facts: Mapping[str, Any], *, short: bool) -> str | None:
    minutes = (facts.get("sleep") or {}).get("minutes")
    if not isinstance(minutes, int) or minutes <= 0:
        return None
    hours, rest = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if rest:
        parts.append(f"{rest} minute{'s' if rest != 1 else ''}")
    return f"You slept {' '.join(parts)}."


def _reminders(facts: Mapping[str, Any], *, short: bool) -> str | None:
    notes = [str(n) for n in facts.get("notes") or [] if n]
    if not notes:
        return None
    if len(notes) == 1:
        return f"Reminder: {notes[0].rstrip('.')}."
    return f"Reminders: {'; '.join(n.rstrip('.') for n in notes[:3])}."


def _doors(facts: Mapping[str, Any], *, short: bool) -> str | None:
    doors = [str(d) for d in facts.get("doors") or [] if d]
    if not doors:
        return None
    if len(doors) == 1:
        return f"The {doors[0].lower()} is open."
    return f"Open: {', '.join(doors)}."


def _car(facts: Mapping[str, Any], *, short: bool) -> str | None:
    car = facts.get("car") or {}
    battery = car.get("battery")
    if not isinstance(battery, (int, float)) or car.get("plugged_in"):
        return None
    return f"The car is at {round(battery)}% and not plugged in."


def _bins(facts: Mapping[str, Any], *, short: bool) -> str | None:
    bins = facts.get("bins")
    return f"{bins.rstrip('.')}." if isinstance(bins, str) and bins else None


_SAY = {
    "weather": _weather,
    "events": _events,
    "leave_by": _leave,
    "doors": _doors,
    "car": _car,
    "bins": _bins,
    "reminders": _reminders,
    "sleep": _sleep,
}


def facts(brief: Mapping[str, Any], sections: Iterable[str], *, short: bool = False) -> list[str]:
    """Each section's sentence, in the brief's order; silent sections left out."""
    out = []
    for section in sections:
        say = _SAY.get(section)
        line = say(brief, short=short) if say else None
        if line:
            out.append(line)
    return out


def full(brief: Mapping[str, Any], sections: Iterable[str]) -> str:
    return " ".join([_greeting(brief), *facts(brief, sections)])


def short(brief: Mapping[str, Any], sections: Iterable[str]) -> str:
    return " ".join([_greeting(brief), *facts(brief, sections, short=True)[:SHORT_FACTS]])
