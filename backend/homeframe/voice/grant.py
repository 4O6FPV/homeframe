"""Grants by voice (#239, docs/PERMISSIONS.md "Grants by voice"): a grown-up
says "let Sam use the TV for an hour", and Sam (or the TV) gets that one
non-sensitive thing until then, exactly as an admin's temporary grant
(permissions/grants.py), audited the same way.

The integration's `HomeframeGrantAccess` intent lands here through
`voice/action` (`action: grant`, with `who`, `access` and `duration` as said).
Security first, in this order; the first that fails answers and grants
nothing:

1. A request held to a Kid or Guest profile (a Kid or Guest tablet's voice, a
   satellite in a room with one, an unknown voice on a cautious Adult tablet)
   is refused: the scoped voice never grants (permissions/voice.py
   `NEVER_INTENTS`), and the refusal is written down like every other one.
2. The speaker must be recognized as a grown-up by the same rules the scoped
   voice uses (voice/scoped.py `known_adult`): the Home Assistant user of the
   conversation, or the house's voice ID heard within 45 seconds, is a
   household person who is not a kid, with the Adult or Admin profile; and
   nobody recognized as a kid or a Kid or Guest is in the mix. Otherwise:
   "Only a grown-up I recognize can give access by voice."
3. Never by voice: a lock, the alarm, the garage, a gate, a door, the cameras,
   the admin pages, a scene or a script, or one thing by name. The answer says
   why and where it can be given instead.
4. How long: said, at least a minute and at most a day (`VOICE_GRANT_MAX`).
5. To whom: a household person with the Kid or Guest profile, not the speaker,
   whose stay has not ended, who is not denied that kind by an admin's
   "Never allowed" (it would win anyway; said rather than given for nothing).
6. Where: the TV and music asked for on a TV ("use the TV", "use the playroom
   TV") goes to that TV when one is found (a TV doesn't know who is watching;
   the TV then shows the time left); otherwise to the person (their phone and
   their voice).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeframe.automation import targets as screen_targets
from homeframe.core.logging import get_logger
from homeframe.voice.grant_words import (
    VOICE_GRANT_MAX,
    VOICE_GRANT_MIN,
    access,
    duration,
    said_duration,
)

log = get_logger(__name__)

INTENT = "HomeframeGrantAccess"
#: The audit trail's action for a grant by voice that was refused before it
#: reached the grants (who spoke, what, how long).
REFUSED = "voice.grant"

NOT_KNOWN = "Only a grown-up I recognize can give access by voice."
WHAT = ("I can give the lights, the fans, the blinds, the heating, the TV, the music, the "
        "lists or the calendars by voice.")
HOW_LONG = "For how long?"
TOO_LONG = "By voice, access can last up to a day. For longer, use Homeframe's Permissions page."


def clock(moment: datetime) -> str:
    """"7:45 PM" in the house's own time."""
    local = moment.astimezone()
    hour = local.hour % 12 or 12
    return f"{hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


async def grant_by_voice(ctx: Any, body: dict[str, Any], caller: Any, held: Any,
                         refuse: Any, find_tv: Any) -> dict[str, Any]:
    """Give what `body` asks for, or say why not. `held`: the Kid or Guest
    policy the request is held to (None: the house's own voice); `refuse`:
    VoiceActions._refused for it; `find_tv(words)`: the TVs the words name."""
    from homeframe.permissions.grants import Grant, GrantRefused
    from homeframe.voice.scoped import _now, _person_record, scoped_voice_of

    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return _no("Permissions aren't set up.")
    # 1. A Kid or Guest voice never grants.
    if held is not None:
        refused = refuse(body, INTENT)
        if refused:
            return refused
    text = str(body.get("text") or "")[:160]
    # 2. A grown-up the house recognizes, and nobody else in the mix.
    speaker = scoped_voice_of(ctx).known_adult(body)
    if speaker is None:
        _write(ctx, caller, "speaker", text)
        return _no(NOT_KNOWN)
    # 3. What: never a lock, the alarm, the garage, a door, the cameras.
    asked = access(str(body.get("access") or ""))
    if asked.sensitive:
        _write(ctx, caller, "sensitive", text, by=speaker.id)
        return _no(f"I can't give {asked.sensitive} by voice. An admin can give that in "
                   "Homeframe's Permissions, with a confirmation.")
    if asked.capability is None:
        return _no(WHAT)
    # 4. How long.
    length = duration(str(body.get("duration") or ""))
    if length is None:
        return _no(HOW_LONG)
    if length > VOICE_GRANT_MAX:
        return _no(TOO_LONG)
    if length < VOICE_GRANT_MIN:
        return _no(HOW_LONG)
    # 5. To whom.
    said_who = " ".join(str(body.get("who") or "").split())
    person = _person_record(ctx, said_who) if said_who else None
    if person is None:
        return _no(f"I don't know who {said_who} is." if said_who else "Who is it for?")
    name = str(getattr(person, "display_name", "") or person.id)
    if person.id == speaker.id:
        return _no("You can already do that.")
    assignment = permissions.person_assignment(person.id)
    if assignment.profile not in ("kid", "guest"):
        return _no(f"{name} doesn't need it: only a kid or a guest is given access by voice.")
    if assignment.expires is not None and assignment.expires < _now().date():
        return _no(f"{name}'s stay has ended. An admin can extend it in Homeframe.")
    overrides = permissions.get().overrides_of(person.id)
    if overrides.get(asked.capability) == "deny" or (
            asked.capability == "music" and overrides.get("media") == "deny"):
        return _no(f"An admin set that {name} may never have that, so I can't give it.")
    # 6. Where: a TV asked for by name or as "the TV" gets it itself.
    to, place = f"person:{person.id}", None
    if asked.tv is not None:
        tvs, problem = find_tv(asked.tv)
        if problem and (asked.tv not in ("tv", "tvs", "television", "telly")
                        or screen_targets.tv_rows()):
            # "The playroom TV" that isn't there; "the TV" in a house with
            # TVs where none is meant: asked, not given to the wrong place.
            return _no(problem)
        if len(tvs) > 1:
            return _no("Which TV?")
        if len(tvs) == 1:
            tv = tvs[0]
            to = f"tv:{tv['id']}"
            place = str(tv.get("name") or "the TV")
            if not permissions.policies_for(to):
                return _no(f"{_capital(place)} isn't limited, so there's nothing to give.")
    now = _now()
    until = now + length
    try:
        grant = permissions.grant(
            Grant(to=to, capability=asked.capability, until=until,
                  note=f"By voice, for {name}"[:120]),
            actor=f"person:{speaker.id}")
    except GrantRefused as refused:
        return _no(f"{refused}.")
    except ValueError:
        return _no("I couldn't give that.")
    if to.startswith("tv:"):
        await _push_tv(to.removeprefix("tv:"))
    words = permissions.grant_words({"capability": asked.capability})
    log.info("voice_grant", to=to, capability=asked.capability,
             minutes=round(length.total_seconds() / 60))
    if place is not None:
        speech = (f"Okay, {name} can use {place} for {said_duration(length)}, "
                  f"until {clock(until)}.")
    else:
        speech = f"Okay, {name} can {words} for {said_duration(length)}, until {clock(until)}."
    return {"handled": True, "ok": True, "grant": grant.id, "to": to,
            "until": until.isoformat(), "speech": speech}


async def _push_tv(tv_id: str) -> None:
    """The TV draws what it was given at once (tv/access.py)."""
    from homeframe.tv import tvs

    try:
        await tvs.push_config(tv_id)
    except Exception as exc:  # noqa: BLE001 - it gets it as it connects
        log.warning("voice_grant_tv_push_failed", tv=tv_id, error=str(exc)[:120])


def _write(ctx: Any, caller: Any, why: str, text: str, *, by: str | None = None) -> None:
    """A grant by voice refused before the grants were asked, in the trail."""
    audit = getattr(ctx, "audit", None)
    if audit is None:
        return
    try:
        audit.record(actor=caller.actor, action=REFUSED, target=by, outcome="refused",
                     detail={"via": caller.via, "why": why, "text": text},
                     request=caller.request)
    except Exception:  # noqa: BLE001 - the trail is never worth a failed answer
        log.exception("voice_grant_audit_failed")


def _no(speech: str) -> dict[str, Any]:
    return {"handled": True, "ok": False, "speech": speech}


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]

