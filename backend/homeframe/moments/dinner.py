"""Dinner's ready (#142, docs/MOMENTS.md "Dinner's ready").

One tap on a screen ("Dinner's ready" in its menu), and each person at home
hears it where they are: a message to each of them (messages/), so it shows
on the screens of the room they are in with its chime, else on their phone,
quiet hours and privacy as for any message; Got it anywhere clears it
everywhere, and it is gone on its own after an hour (nobody needs it at
breakfast). Whoever is already in the room it was tapped in is not told:
they are there. Said aloud ("tell everyone dinner's ready") it is the voice
message of #70, the same messages.

A Kid or Guest screen may call the household only when its profile's
**Messages to the household** is ticked, as by voice (Kid as it comes, not
Guest) (docs/PERMISSIONS.md#voice).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeframe.core.errors import ServiceError
from homeframe.core.logging import get_logger
from homeframe.moments import settings as moment_settings

log = get_logger(__name__)

#: Unseen after this, it goes by itself.
HOURS = 1.0


@dataclass
class Called:
    ok: bool
    #: What the screen says, a short line.
    said: str
    to: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    why: str | None = None

    def wire(self) -> dict[str, Any]:
        return {"ok": self.ok, "said": self.said, "to": self.to, "ids": self.ids,
                "why": self.why}


def _names(names: list[str]) -> str:
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def _refused(ctx: Any, panel_id: str | None) -> str | None:
    """Why this screen may not call the household, or None."""
    if not panel_id:
        return None
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return None
    try:
        policy = permissions.voice_policy(f"panel:{panel_id}")
    except Exception:  # noqa: BLE001 - an unreadable profile is a refusal
        return "That needs a grown-up."
    if policy is None:
        return None
    from homeframe.permissions.voice import check_voice
    from homeframe.voice.message_words import INTENT
    from homeframe.voice.scoped import _now

    verdict = check_voice(policy, INTENT, [], facts=permissions.facts, now=_now())
    return None if verdict.allow else (verdict.speech or "That needs a grown-up.")


def call_dinner(ctx: Any, *, panel: Any = None, person: str | None = None) -> Called:
    """Tell everyone at home dinner's ready, from `panel` (a screen) or by
    `person` (a phone signed in as them)."""
    from homeframe.messages import world
    from homeframe.messages.service import messages_of

    settings = moment_settings.load(ctx)
    if not settings.dinner:
        return Called(False, "Dinner's ready is switched off.", why="off")
    panel_id = getattr(panel, "id", None)
    refused = _refused(ctx, panel_id)
    if refused:
        log.info("dinner_refused", panel=panel_id)
        return Called(False, refused, why="profile")
    service = messages_of(ctx)
    room = getattr(panel, "room_id", None)
    rooms = service.rooms()
    where = getattr(ctx, "where", None)
    sender = ""
    if person:
        sender = dict(service.people()).get(person, "")
    if not sender:
        sender = rooms.get(room or "", "") or "Homeframe"
    sent, names = [], []
    for entity_id, name in service.people():
        if entity_id == person:
            continue
        if world._home(ctx, entity_id) is False:  # noqa: SLF001
            continue  # out: not coming to dinner
        placed = where.placement(entity_id).room if where is not None else None
        if room and placed == room:
            continue  # already here
        try:
            message = service.send(text=settings.dinner_text, person=entity_id,
                                   deliver="auto", hours=HOURS, sender=sender)
        except ServiceError as exc:
            log.info("dinner_not_sent", person=entity_id, error=exc.detail[:200])
            continue
        sent.append(message.id)
        names.append(name)
    if not names:
        return Called(False, "There's nobody else home to tell.", why="nobody")
    log.info("dinner_called", panel=panel_id, count=len(names))
    return Called(True, f"Told {_names(names)}.", names, sent)
