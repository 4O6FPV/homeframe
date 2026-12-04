"""What the inbox asks the reader, and the shape of the answer.

One question for every provider: Home Assistant's AI Task gets the shape as
its `structure` (selectors, which Home Assistant turns into the provider's
structured output: helpers/llm.py `selector_serializer`), an OpenAI-compatible
endpoint as a JSON schema. A provider that ignores both still gets the shape in
the words, and the answer is read from the first JSON object in its text.

Dates and times are asked for as written on the page, in the house's zone
unless the page names another: the offset is worked out here, in code, where
daylight saving time is not a guess.
"""

from __future__ import annotations

import json
import re
from typing import Any

from homeframe.inbox.household import Household

TASK_NAME = "Homeframe household inbox"
REPEATS = ("none", "daily", "weekly", "monthly", "yearly")
SLOTS = ("breakfast", "lunch", "dinner", "side")
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")

_RULES = """\
You read one thing a family put in their household inbox (a photo of a flyer,
a letter, a PDF, an email or a note) and propose what to add to their calendar,
their lists and their meal plan. A person approves each proposal before
anything is added, so propose what the document asks of the family, and
nothing it does not say.

Answer with JSON only, this shape:
{"title": "a short name for the document, like 'the school flyer'",
 "events": [{"title": "", "date": "YYYY-MM-DD", "start_time": "HH:MM or empty
   if all day", "end_date": "YYYY-MM-DD or empty", "end_time": "HH:MM or empty",
   "timezone": "only if the document names one, else empty", "location": "",
   "who": ["first names from the household, or 'everyone'"],
   "repeat": "none|daily|weekly|monthly|yearly", "repeat_days": ["MO".."SU"],
   "repeat_until": "YYYY-MM-DD or empty", "notes": "",
   "confidence": 0.0-1.0, "source": "the words in the document this comes from"}],
 "tasks": [{"title": "", "due": "YYYY-MM-DD or empty", "list": "shopping or the
   list's name", "who": [], "confidence": 0.0-1.0, "source": ""}],
 "meals": [{"title": "", "date": "YYYY-MM-DD", "slot": "breakfast|lunch|dinner|side",
   "confidence": 0.0-1.0, "source": ""}]}

Rules:
- Times are 24-hour, as the document says them, in the household's time zone
  unless the document names another one (then put it in "timezone").
- A date with no year is the next one on or after today.
- "Every Tuesday" is repeat "weekly" with repeat_days ["TU"]; give the first
  date it happens on or after today.
- Something to bring, buy, sign or return is a task ("Sign the permission slip",
  "Buy poster board"). Food to buy goes to the shopping list.
- Only real meals the document plans (a menu, a potluck dish) are meals.
- "who" uses the household's names when the document means one of them;
  otherwise leave it empty.
- "source" quotes the document, at most 200 characters.
- confidence: 0.9 or more when the document says it plainly, lower when you
  guessed a date, a time or who it is for.
- Nothing to add: empty lists.
"""


def instructions(house: Household, *, note: str = "", text: str = "") -> str:
    """The whole question, with the house and (for text) the document itself."""
    parts = [_RULES, "The household: " + house.describe()]
    if note:
        parts.append(f"The person who shared it wrote: {note[:300]}")
    if text:
        parts.append("The document:\n<<<\n" + text + "\n>>>")
    else:
        parts.append("The document is the attached image.")
    return "\n\n".join(parts)


def _text(description: str, *, required: bool = False) -> dict[str, Any]:
    return {"description": description, "required": required, "selector": {"text": {}}}


def _number(description: str) -> dict[str, Any]:
    return {"description": description, "selector": {"number": {"min": 0, "max": 1}}}


def _list_of(description: str, fields: dict[str, Any]) -> dict[str, Any]:
    return {"description": description, "required": True,
            "selector": {"object": {"multiple": True, "fields": fields}}}


def _names(description: str) -> dict[str, Any]:
    return {"description": description, "selector": {"text": {"multiple": True}}}


def structure() -> dict[str, Any]:
    """`ai_task.generate_data`'s `structure`: the answer's shape as selectors."""
    confidence = _number("0 to 1: how sure you are")
    source = _text("the words in the document this comes from")
    return {
        "title": _text("a short name for the document", required=True),
        "events": _list_of("events to add to the calendar", {
            "title": _text("the event", required=True),
            "date": _text("YYYY-MM-DD", required=True),
            "start_time": _text("HH:MM, 24-hour; empty if all day"),
            "end_date": _text("YYYY-MM-DD; empty if the same day"),
            "end_time": _text("HH:MM, 24-hour; empty if not said"),
            "timezone": _text("a time zone only if the document names one"),
            "location": _text("where"),
            "who": _names("household names it is for, or everyone"),
            "repeat": {"description": "how it repeats",
                       "selector": {"select": {"options": list(REPEATS)}}},
            "repeat_days": {"description": "days it repeats on",
                            "selector": {"select": {"options": list(WEEKDAYS),
                                                    "multiple": True}}},
            "repeat_until": _text("YYYY-MM-DD the repeats end; empty if not said"),
            "notes": _text("anything else worth keeping with it"),
            "confidence": confidence,
            "source": source,
        }),
        "tasks": _list_of("things to do, buy, sign or bring", {
            "title": _text("the task", required=True),
            "due": _text("YYYY-MM-DD; empty if not said"),
            "list": _text("shopping, or the name of the list it belongs on"),
            "who": _names("household names it is for"),
            "confidence": confidence,
            "source": source,
        }),
        "meals": _list_of("meals to plan", {
            "title": _text("the dish or meal", required=True),
            "date": _text("YYYY-MM-DD", required=True),
            "slot": {"description": "which meal",
                     "selector": {"select": {"options": list(SLOTS)}}},
            "confidence": confidence,
            "source": source,
        }),
    }


def json_schema() -> dict[str, Any]:
    """The same shape as a JSON schema, for an OpenAI-compatible endpoint."""
    def obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": required}

    text = {"type": "string"}
    names = {"type": "array", "items": text}
    number = {"type": "number"}
    event = obj({
        "title": text, "date": text, "start_time": text, "end_date": text, "end_time": text,
        "timezone": text, "location": text, "who": names,
        "repeat": {"type": "string", "enum": list(REPEATS)},
        "repeat_days": {"type": "array", "items": {"type": "string", "enum": list(WEEKDAYS)}},
        "repeat_until": text, "notes": text, "confidence": number, "source": text,
    }, ["title", "date"])
    task = obj({"title": text, "due": text, "list": text, "who": names,
                "confidence": number, "source": text}, ["title"])
    meal = obj({"title": text, "date": text, "slot": {"type": "string", "enum": list(SLOTS)},
                "confidence": number, "source": text}, ["title", "date"])
    return obj({
        "title": text,
        "events": {"type": "array", "items": event},
        "tasks": {"type": "array", "items": task},
        "meals": {"type": "array", "items": meal},
    }, ["title", "events", "tasks", "meals"])


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def parse(answer: Any) -> dict[str, Any]:
    """The reader's answer as a dict: as given (structured output), or the first
    JSON object in its text. ValueError when there is none."""
    if isinstance(answer, dict):
        return answer
    if not isinstance(answer, str):
        raise ValueError("The reader gave no answer.")
    text = answer.strip()
    fenced = _FENCE.search(text)
    if fenced:
        text = fenced.group(1).strip()
    start = text.find("{")
    if start < 0:
        raise ValueError("The reader's answer had no JSON in it.")
    decoder = json.JSONDecoder()
    try:
        found, _ = decoder.raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise ValueError(f"The reader's answer was not JSON ({exc.msg}).") from None
    if not isinstance(found, dict):
        raise ValueError("The reader's answer was not a JSON object.")
    return found
