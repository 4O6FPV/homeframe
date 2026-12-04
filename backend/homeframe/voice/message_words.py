"""Voice messages taken apart (#70, voice/message.py): "tell Sam dinner's ready"
is Sam, "Dinner's ready.". Pure: the sentence and the household's names in,
who and what out, so every phrasing can be pinned in a test.

The forms: "tell <who> <message>", "tell <who> to <do something>", "let <who>
know <message>", "send a message to <who> <message>", "message <who> ...",
"text <who> ..." (their phone), "remind <who> to ...", "ask <who> to ...",
"tell everyone ...". "On their phone" right after the name or at the end sends
it to their phone; "on their phone too" to their room and their phone.
"""


from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

INTENT = "HomeframeSendMessage"
TEXT_MAX = 300
#: How close a heard name must be to a person's name ("Sammy" for Sam is not;
#: "Alexa" for Alex is). Speech-to-text spells names its own way.
FUZZY = 0.8
EVERYONE = "everyone"

_LEAD = re.compile(
    r"^(?:(?:hey|ok|okay|please|so|um|uh)[\s,]+)*"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?", re.IGNORECASE)
#: The verbs, each with what follows the name.
_VERBS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("let", re.compile(r"^let\s+(?P<rest>.+)$", re.IGNORECASE)),
    ("send", re.compile(
        r"^(?:send|write|leave)\s+(?:a\s+|an\s+)?(?:message|note|text)\s+(?:to|for)\s+"
        r"(?P<rest>.+)$",
        re.IGNORECASE)),
    ("text", re.compile(r"^text\s+(?P<rest>.+)$", re.IGNORECASE)),
    ("send", re.compile(r"^message\s+(?P<rest>.+)$", re.IGNORECASE)),
    ("remind", re.compile(r"^remind\s+(?P<rest>.+)$", re.IGNORECASE)),
    ("ask", re.compile(r"^ask\s+(?P<rest>.+)$", re.IGNORECASE)),
    ("tell", re.compile(r"^tell\s+(?P<rest>.+)$", re.IGNORECASE)),
)
#: First words that are not somebody: "tell me a joke", "tell the time",
#: "let it snow", "ask how far the moon is". Not a message: handed on.
_NOT_SOMEBODY = frozenset({
    "me", "us", "you", "him", "her", "them", "it", "a", "an", "this", "that", "what",
    "how", "when", "where", "who", "why", "about", "my", "our", "your", "everything",
    "something", "anything", "nothing", "if", "whether", "is", "are", "the", "some",
    "go", "know",
})
_EVERYONE = re.compile(
    r"^(?:everyone|everybody|all of you|all of us|the whole (?:house|family|household)"
    r"|the family|the household|the house|y'all)\b", re.IGNORECASE)
_PHONE = r"(?:phone|phones|cell|cellphone|cell phone|mobile)"
_WHOSE = r"(?:(?:their|his|her|the|your)\s+|[\w'’-]+['’]s\s+)?"
#: "on their phone" (phone), "on their phone too" / "and on their phone" (both).
_DELIVER_AFTER_NAME = re.compile(
    rf"^\s*,?\s*(?P<and>and\s+)?(?:on|to|via)\s+{_WHOSE}{_PHONE}"
    r"(?P<too>\s+(?:too|as well|also))?\b",
    re.IGNORECASE)
_DELIVER_AT_END = re.compile(
    rf"\s*,?\s*(?P<and>and\s+)?(?:on|to|via)\s+{_WHOSE}{_PHONE}(?P<too>\s+(?:too|as well|also))?"
    r"\s*[.!?]*\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Heard:
    """A voice message, taken apart."""

    #: "person", "room" or "everyone".
    kind: str
    #: The `person.*` or room id; "everyone" for everyone.
    to: str
    #: Their name as it reads ("Sam", "the kitchen", "everyone").
    name: str
    #: What the message says, as it will show.
    text: str
    #: "phone", "both", or None (the person's own default).
    deliver: str | None = None
    #: tell, let, send, text, remind or ask: for the spoken answer.
    verb: str = "tell"


@dataclass(frozen=True)
class NotHeard:
    """A sentence that is a message but can't be sent: `speech` says why."""

    speech: str


def _key(words: str) -> str:
    """A name as compared: lower case, letters and spaces, no "'s"."""
    words = re.sub(r"['’]s\b", "", words.casefold())
    return " ".join(re.sub(r"[^\w\s]", " ", words).split())


def _names(people: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """(key, entity id, name) for each person: the whole name, the first name,
    and the `person.*` object id read as words."""
    out: list[tuple[str, str, str]] = []
    for entity_id, name in people:
        keys = {_key(name), _key(entity_id.split(".", 1)[-1].replace("_", " "))}
        if " " in _key(name):
            keys.add(_key(name).split(" ")[0])
        out += [(key, entity_id, name) for key in keys if key]
    return out


def match_person(words: list[str], people: list[tuple[str, str]]
                 ) -> tuple[str, str, int] | None:
    """The person the first one to three of `words` name: (entity id, name,
    words used). Exact first, the longest first; else one clear fuzzy match."""
    names = _names(people)
    for size in (3, 2, 1):
        if len(words) < size:
            continue
        said = _key(" ".join(words[:size]))
        hits = {(entity_id, name) for key, entity_id, name in names if key == said}
        if len(hits) == 1:
            entity_id, name = hits.pop()
            return entity_id, name, size
    for size in (2, 1):
        if len(words) < size:
            continue
        said = _key(" ".join(words[:size]))
        if len(said) < 3:
            continue
        scored = sorted(
            ((difflib.SequenceMatcher(None, said, key).ratio(), entity_id, name)
             for key, entity_id, name in names),
            reverse=True,
        )
        if not scored or scored[0][0] < FUZZY:
            continue
        best = scored[0]
        # Two people as close as each other: no guess.
        if any(other[1] != best[1] and best[0] - other[0] < 0.05 for other in scored[1:]):
            continue
        return best[1], best[2], size
    return None


def match_room(words: list[str], rooms: dict[str, str]) -> tuple[str, str, int] | None:
    """A room named by the first words ("the kitchen", "office"): (id, name, words used)."""
    start = 1 if words and words[0].casefold() == "the" else 0
    for size in (3, 2, 1):
        said = _key(" ".join(words[start:start + size]))
        if not said or len(words) < start + size:
            continue
        for room_id, name in rooms.items():
            if said in (_key(name), _key(room_id.replace("_", " "))):
                return room_id, name, start + size
    return None


def _words(text: str) -> list[tuple[str, int]]:
    """Each word with where it ends in `text`."""
    return [(m.group(0), m.end()) for m in re.finditer(r"[\w'’-]+", text)]


def _deliver(match: re.Match[str] | None) -> str | None:
    if match is None:
        return None
    return "both" if match.group("and") or match.group("too") else "phone"


def first_capital(words: str) -> str:
    words = words.strip().strip(",:;").strip()
    if not words:
        return ""
    return words[0].upper() + words[1:]


def end_sentence(words: str, mark: str = ".") -> str:
    words = words.rstrip()
    return words if not words or words[-1] in ".!?" else words + mark


def _text(verb: str, after: str) -> str:
    """What the message says, from what was said after the name."""
    after = after.strip()
    after = re.sub(r"^[,:;]\s*", "", after)
    if verb == "let":
        after = re.sub(r"^know\b\s*", "", after, flags=re.IGNORECASE)
        after = re.sub(r"^(?:that|about)\b\s*", "", after, flags=re.IGNORECASE)
        return end_sentence(first_capital(after))
    if verb == "remind":
        if m := re.match(r"^to\s+(.+)$", after, re.IGNORECASE | re.DOTALL):
            return end_sentence(f"Remember to {m.group(1).strip()}")
        after = re.sub(r"^(?:that|about|of)\b\s*", "", after, flags=re.IGNORECASE)
        return end_sentence(f"Reminder: {after}") if after else ""
    if verb == "ask":
        if m := re.match(r"^to\s+(.+)$", after, re.IGNORECASE | re.DOTALL):
            return f"Can you {m.group(1).strip().rstrip('.!?')}?"
        if m := re.match(r"^(if|whether)\s+(.+)$", after, re.IGNORECASE | re.DOTALL):
            # "ask Sam if they want pizza": the answer is wanted back.
            return f"Can you let me know {m.group(1).lower()} {m.group(2).strip().rstrip('.!?')}?"
        return end_sentence(first_capital(after).rstrip(".!"), "?")
    after = re.sub(r"^(?:that|saying|to say|says)\b\s*", "", after, flags=re.IGNORECASE)
    if verb == "tell" and (m := re.match(r"^to\s+(.+)$", after, re.IGNORECASE | re.DOTALL)):
        # "tell Sam to come down": the message is what to do.
        return end_sentence(first_capital(m.group(1)))
    return end_sentence(first_capital(after))


def parse(text: str, people: list[tuple[str, str]], rooms: dict[str, str] | None = None
          ) -> Heard | NotHeard | None:
    """A sentence as a voice message. None: not one ("tell me a joke"), so the
    sentence is left for the assistant. NotHeard: a message that can't be sent
    as said (nobody by that name, no words). `people` is the household,
    (`person.*`, name); `rooms` (id -> name) allows "tell the kitchen ..."."""
    said = _LEAD.sub("", (text or "").strip()).strip()
    verb = rest = None
    for name, pattern in _VERBS:
        if m := pattern.match(said):
            verb, rest = name, m.group("rest")
            break
    if verb is None or rest is None:
        return None
    if verb == "let" and not re.search(r"\bknow\b", rest, re.IGNORECASE):
        return None  # "let the dog out" is not a message
    # "tell everyone ...".
    if m := _EVERYONE.match(rest):
        target: tuple[str, str, str] | None = ("everyone", EVERYONE, "everyone")
        after = rest[m.end():]
    else:
        words = _words(rest)
        if not words:
            return None
        found = match_person([w for w, _ in words], people)
        if found is not None:
            entity_id, name, size = found
            target, after = ("person", entity_id, name), rest[words[size - 1][1]:]
        elif rooms and (room := match_room([w for w, _ in words], rooms)) is not None:
            room_id, name, size = room
            target, after = ("room", room_id, name), rest[words[size - 1][1]:]
        else:
            target = None
            after = ""
        if target is None:
            first = words[0][0].casefold()
            if first in _NOT_SOMEBODY:
                return None
            return NotHeard(f"I don't know anyone called {words[0][0].capitalize()}.")
    kind, to, name = target
    # Their possessive, as in "Sam's phone", is part of the name just matched.
    after = re.sub(r"^['’]s\b", "", after)
    deliver = "phone" if verb == "text" else None
    if verb == "text":
        verb = "send"
    if m := _DELIVER_AFTER_NAME.match(after):
        deliver, after = _deliver(m), after[m.end():]
    elif m := _DELIVER_AT_END.search(after):
        deliver, after = _deliver(m), after[:m.start()]
    message = _text(verb, after)[:TEXT_MAX]
    if not message:
        who = "everyone" if kind == "everyone" else name
        return NotHeard(f"What should I tell {who}?")
    if kind == "room":
        name = name if name.casefold().startswith("the ") else f"the {name.lower()}"
    return Heard(kind=kind, to=to, name=name, text=message, deliver=deliver, verb=verb)
