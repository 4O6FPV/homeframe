"""Calls between rooms: who can be called, the ring, the call, the end.

Three kinds of end, by what their microphone can do today:

- **screen**: the Homeframe tablet app (`Panel.platform` android, reporting
  `intercom`). Live both ways; the app does the audio, the page draws.
- **phone**: a signed-in household member's browser. Live where the browser
  gives a microphone (the https address); listen-only where it does not.
- **puck**: a Home Assistant `assist_satellite` in an area. Its microphone
  belongs to the assist pipeline, so a call to it is a walkie-talkie: the
  caller's clip is announced there, and "reply …" comes back as text.

A Pi panel has no microphone and is no end at all.

**Who is called** (`reach`): a room (`room:<id>`), a person wherever they are
(`person:<person entity>`), one phone (`user:<id>`), one screen (`panel:<id>`)
or everyone (`everyone`). A room is every tablet in it, a person is the tablets
of the room Where is everyone puts them in and their own phones, and all of
those ring at once: the call is one object here, so the first Answer takes it
and every other end stops ringing ("answered elsewhere") in the same step.

**Who may** (`rights`): the permissions profile of the screen or the person
(permissions/policy.py). A Guest answers but does not call; a Kid calls rooms
and people but not everyone; an end whose access has ended is not rung.

**Quiet hours**: a screen in its night, or a room that is asleep, is not rung
and not lit unless the call is urgent. The caller is told at once; the quiet
end keeps a missed call (`missed`) for whoever opens Intercom there next.

**The doorbell** (`ring_door`, moments/doorbell.py) is a call of its own mode
with the same ring: every screen with a page open and every signed-in phone
rings at once, with the door's camera; the first Answer takes it and the rest
stop ringing; a ring nobody took is a missed call; a quiet end is not rung.
It needs no microphone, so a Pi rings too, and it is never `live`: the
tablet app opens its microphone for a live call, and answering a door is not
that. Answered, it is over ("answered" on the end that took it, which keeps
the camera; "answered_elsewhere" on the others).

The server only relays audio (api/intercom.py, 16 kHz mono PCM16 frames) and
keeps none of it: a call is logged — who, whom, how long — and never recorded.
Nothing opens a microphone without the callee hearing a chime and seeing the
red bar: auto-answer (`Panel.intercom_auto_answer`, off unless set) skips the
Answer button, never the ring or the bar.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from homeframe.core.logging import get_logger
from homeframe.rules.presence import viewer_key

log = get_logger(__name__)

RING_SECONDS = 30
# A visitor waits about this long; then the ring is a missed one.
DOOR_RING_SECONDS = 60
MAX_CALL_SECONDS = 600
# A live call whose end has no audio socket this long (never came, or went)
# is over: a tablet that lost Wi-Fi must not hold the other end's microphone.
AUDIO_GRACE_SECONDS = 15
# A walkie-talkie call: the caller has this long to send the clip, and the
# puck's room this long to reply.
RECORD_SECONDS = 60
REPLY_WAIT_SECONDS = 120
CLIP_KEEP_SECONDS = 600
#: The call target that is every room's speaker at once.
EVERYONE = "everyone"
# 20 seconds of 16 kHz mono PCM16, plus a header.
MAX_CLIP_BYTES = 20 * 32_000 + 1_024
MAX_FRAME_BYTES = 8_192
# Ended calls stay answerable to "what happened" this long, then go.
ENDED_KEEP_SECONDS = 60
# A missed call is offered for calling back this long, the newest few.
MISSED_KEEP_SECONDS = 24 * 3600
MISSED_KEEP = 20
# Where is everyone's "not at home" (where/model.py AWAY).
AWAY = "away"

# The last three are only what a caller sees while several ends ring.
# "doorbell" is the caller of a doorbell's ring: the door itself.
EndKind = Literal["screen", "phone", "puck", "room", "person", "everyone", "doorbell"]
ACTIVE = ("ringing", "live", "recording", "sending", "waiting")


class IntercomError(Exception):
    def __init__(self, status: int, message: str, code: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class End:
    key: str  # "panel:<id>", "user:<id>", "puck:<entity_id>"
    kind: EndKind
    name: str
    room_id: str | None = None
    # Where its directives go: a panel id, a phone's viewer key; none for a puck.
    bus: str | None = None

    def public(self) -> dict[str, Any]:
        return {"id": self.key, "kind": self.kind, "name": self.name, "room": self.room_id}


@dataclass(frozen=True)
class Reach:
    """What a target comes to now: the ends to ring at once, else the speaker
    a message goes to, else why nobody can be reached."""

    kind: Literal["room", "person", "phone", "screen", "everyone"]
    name: str
    ends: tuple[End, ...] = ()
    puck: End | None = None
    # The room it is about: the room called, or the one the person is in.
    room_id: str | None = None
    # How a person is reached: "room" (the tablets where they are), "phone",
    # "speaker" (a message to the room's speaker).
    via: str = "room"
    # With no ends and no puck: the refusal's code and words.
    why: str = "nobody"
    words: str = "There's nobody to call there"

    @property
    def how(self) -> str:
        return "live" if self.ends else "walkie"


@dataclass
class Call:
    id: str
    caller: End
    # Who has the call: the end that answered, the speaker of a message; until
    # then the first end rung.
    callee: End
    mode: Literal["live", "walkie", "doorbell"]
    state: str
    urgent: bool
    created: float
    started_ms: int
    answered: float | None = None
    ended: float | None = None
    reason: str | None = None
    auto: bool = False
    reply: str | None = None
    attached: dict[str, float] = field(default_factory=dict)
    detached: dict[str, float] = field(default_factory=dict)
    target: str = ""
    # Whom the caller sees: the room, person or "Everyone" while several ends
    # ring, then the end that answered.
    shown: End | None = None
    # The ends ringing now (a live call before its answer), by key.
    ringing: dict[str, End] = field(default_factory=dict)
    # The ends that stopped ringing while the call went on, with why:
    # "answered_elsewhere", "declined".
    left: dict[str, tuple[End, str]] = field(default_factory=dict)
    picked: bool = False
    # "everyone": one end declining leaves the others ringing.
    group: bool = False
    ring_seconds: int = RING_SECONDS
    # A doorbell's ring: `{place, camera, who}` (who: what Frigate saw there,
    # or None), and the ends that may not see the camera (permissions).
    door: dict[str, Any] | None = None
    # A test ring (admin "Try it"): never a missed call. `silent`: no chime.
    test: bool = False
    silent: bool = False
    # How many times the button was pressed while it rang: each is a chime.
    rings: int = 1
    plain: set[str] = field(default_factory=set)
    # Told once when the call ends (the doorbell clears its TVs' chips).
    on_end: Callable[[Call], None] | None = None

    @property
    def active(self) -> bool:
        return self.state in ACTIVE

    def party(self, end_key: str) -> bool:
        """An end of the call itself: the caller, or the end that has it."""
        if end_key == self.caller.key:
            return True
        return end_key == self.callee.key and (self.picked or self.mode == "walkie")

    def has(self, end_key: str) -> bool:
        return self.party(end_key) or end_key in self.ringing or end_key in self.left

    def engaged(self, end_key: str) -> bool:
        """In it now: a party, or still ringing."""
        return self.party(end_key) or end_key in self.ringing

    def peer_of(self, end_key: str) -> End:
        if end_key == self.caller.key:
            return self.shown or self.callee
        return self.caller

    def ends(self) -> list[End]:
        """Every end that follows the call now."""
        out = {self.caller.key: self.caller, **self.ringing}
        if self.party(self.callee.key):
            out[self.callee.key] = self.callee
        return list(out.values())


def _puck_name(entity: Any) -> str:
    return str(getattr(entity, "area_name", None) or getattr(entity, "name", "") or "Speaker")


class Intercom:
    def __init__(
        self,
        ctx: Any,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self._ctx = ctx
        self._clock = clock
        self._wall = wall
        self._calls: dict[str, Call] = {}
        # (call id, end key) -> push(bytes): the audio socket of one end.
        self._audio: dict[tuple[str, str], Callable[[bytes], None]] = {}
        # token -> (wav bytes, expires at): clips a puck fetches once.
        self._clips: dict[str, tuple[bytes, float]] = {}
        # end key -> its missed calls, oldest first (kept in memory only).
        self._missed: dict[str, list[dict[str, Any]]] = {}
        self._task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()

    # --- the ends --------------------------------------------------------------

    def screen_end(self, panel: Any) -> End:
        # Called by its room, the way people say it: "On a call with Living Room
        # Tablet · …" ran out of room before its timer (2026-11-03).
        room = None
        if panel.room_id:
            try:
                room = self._ctx.panels.get_room(panel.room_id)
            except Exception:  # noqa: BLE001 - a name is not worth failing a call over
                room = None
        name = getattr(room, "name", None) or panel.name
        return End(f"panel:{panel.id}", "screen", name, panel.room_id, panel.id)

    def phone_end(self, user: Any) -> End:
        return End(f"user:{user.id}", "phone", f"{user.name}'s phone", None, viewer_key(user.id))

    def end_of(self, who: Any) -> End:
        """The end a request comes from: a panel, or a signed-in person."""
        if hasattr(who, "password_hash"):
            return self.phone_end(who)
        return self.screen_end(who)

    def can_talk(self, panel: Any) -> bool:
        """A screen with a microphone the intercom can use, connected now."""
        android = getattr(panel, "android", None)
        said = (
            android.get("intercom")
            if isinstance(android, dict)
            else getattr(android, "intercom", None)
        )
        return (
            getattr(panel, "platform", None) == "android"
            and bool(said)
            and self._ctx.directives.has_agent(panel.id)
        )

    def caller_ok(self, who: Any) -> bool:
        if hasattr(who, "password_hash"):
            return True
        return self.can_talk(who)

    def rights(self, end: End) -> dict[str, bool]:
        """What this end's permissions profile lets it do with the intercom
        (docs/PERMISSIONS.md, as panels/quick.py `message_rights` for a
        message): `call` anyone at all, call `everyone`, `answer` a call that
        rings here. No profile restricts nothing; a speaker has none."""
        policies: list[Any] = []
        permissions = getattr(self._ctx, "permissions", None)
        if permissions is not None and end.kind != "puck":
            try:
                policies = list(permissions.policies_for(end.key))
            except Exception:  # noqa: BLE001 - a profile that cannot be read restricts nothing new
                log.exception("intercom_policies_failed", end=end.key)
        ended = any(getattr(p, "ended", False) for p in policies)
        profiles = {str(getattr(p, "profile", "")) for p in policies}
        call = not ended and "guest" not in profiles
        return {"call": call, "everyone": call and "kid" not in profiles, "answer": not ended}

    def _answers(self, ends: list[End], besides: str | None) -> tuple[End, ...]:
        """Those of `ends` that may be rung, once each, the asker left out."""
        seen: dict[str, End] = {}
        for end in ends:
            if end.key != besides and end.key not in seen and self.rights(end)["answer"]:
                seen[end.key] = end
        return tuple(seen.values())

    def _screens_in(self, room_id: str) -> list[Any]:
        return [p for p in self._ctx.panels.list() if p.room_id == room_id and self.can_talk(p)]

    def _pucks_in(self, room_id: str) -> list[Any]:
        registry = getattr(self._ctx, "registry", None)
        snapshot = getattr(registry, "snapshot", None)
        entities = getattr(snapshot, "entities", None) or {}
        out = []
        for entity in entities.values():
            if entity.domain != "assist_satellite" or entity.disabled or entity.area_id != room_id:
                continue
            # The tablet app is a satellite too; it is called as a screen.
            if str(entity.device_name or entity.name or "").lower().startswith("homeframe"):
                continue
            out.append(entity)
        return sorted(out, key=lambda e: e.entity_id)

    def _phones(self) -> list[End]:
        """The phones of the household's people, signed in now. An account
        nobody has linked to a person (the operator, an automation checking a
        board from a laptop) is not somebody to call: the bedside offered
        "Claude (automation)'s phone" while a test browser was open
        (2026-11-27)."""
        users = self._ctx.users
        out = []
        for user_id in users.list_ids():
            user = users.get(user_id)
            if user is None or not getattr(user, "person_entity_id", None):
                continue
            if self._ctx.directives.is_connected(viewer_key(user.id)):
                out.append(self.phone_end(user))
        return out

    def _everyone(self, caller: End, *, urgent: bool) -> list[str]:
        """Every room's speaker but the caller's own, rooms asleep left out
        unless urgent: "everyone" is one message, played on each of them."""
        out = []
        for room in self._ctx.panels.list_rooms():
            if caller.room_id and room.id == caller.room_id:
                continue
            for puck in self._pucks_in(room.id):
                end = End(f"puck:{puck.entity_id}", "puck", _puck_name(puck), room.id, None)
                if urgent or not self._asleep(end):
                    out.append(puck.entity_id)
        return sorted(out)

    def _linked(self, entity_id: str | None = None) -> list[Any]:
        """The accounts linked to a household person (to this one)."""
        users = self._ctx.users
        out = []
        for user_id in users.list_ids():
            user = users.get(user_id)
            entity = getattr(user, "person_entity_id", None) if user is not None else None
            if entity and entity_id in (None, entity):
                out.append(user)
        return out

    def _people(self) -> dict[str, str]:
        """`person.*` -> name: the household (messages/world.py), and anyone
        an account is linked to."""
        out: dict[str, str] = {}
        try:
            from homeframe.messages.world import household

            out.update(dict(household(self._ctx)))
        except Exception:  # noqa: BLE001, S110 - no people store: the linked accounts say
            pass
        for user in self._linked():
            out.setdefault(user.person_entity_id, user.name)
        return out

    def _room_of(self, entity_id: str) -> str | None:
        """Where is everyone's answer for a person: a room id, AWAY, or None."""
        where = getattr(self._ctx, "where", None)
        if where is None:
            return None
        try:
            return where.placement(entity_id).room
        except Exception:  # noqa: BLE001 - no answer is "not placed"
            return None

    def _phones_of(self, entity_id: str) -> list[End]:
        """A person's own ends, reachable now: each signed-in phone, and each
        Homeframe app paired as their personal app that can talk."""
        directives = self._ctx.directives
        out = []
        for user in self._linked(entity_id):
            if directives.is_connected(viewer_key(user.id)):
                out.append(self.phone_end(user))
            for panel in self._ctx.panels.list():
                if (
                    getattr(panel, "use", "room") == "personal"
                    and getattr(panel, "user_id", None) == user.id
                    and self.can_talk(panel)
                ):
                    out.append(self.screen_end(panel))
        return out

    def _room_asleep(self, room_id: str | None) -> bool:
        if not room_id:
            return False
        try:
            from homeframe.sleep.service import sleep_of

            view = sleep_of(self._ctx).room_view(room_id)
            return (view.get("sleep") or {}).get("state") == "asleep"
        except Exception:  # noqa: BLE001 - no sleep model says nothing
            return False

    def _reach_person(self, entity_id: str, besides: str | None) -> Reach | None:
        """A person, wherever they are. In order:

        1. the tablets in the room Where is everyone puts them in, and their
           own phones with Homeframe open, all at once;
        2. else their phones alone (away, or not placed in a room);
        3. else, in a room with only a speaker, a spoken message there;
        4. else nobody: the refusal says they are away, or that Homeframe
           does not know where they are. It never rings the whole house to
           find one person.
        """
        name = self._people().get(entity_id)
        if name is None:
            return None
        room = self._room_of(entity_id)
        placed = room not in (None, AWAY)
        screens = [self.screen_end(p) for p in self._screens_in(room)] if placed else []
        here = self._answers(screens, besides)
        ends = self._answers([*screens, *self._phones_of(entity_id)], besides)
        room_id = room if placed else None
        if ends:
            return Reach("person", name, ends, None, room_id, "room" if here else "phone")
        if placed:
            for puck in self._pucks_in(room):
                end = End(f"puck:{puck.entity_id}", "puck", _puck_name(puck), room, None)
                return Reach("person", name, (), end, room_id, "speaker")
        if room == AWAY:
            return Reach("person", name, why="away", words=f"{name} is away")
        if not placed:
            return Reach("person", name, why="unplaced",
                         words=f"Homeframe doesn't know where {name} is")
        return Reach("person", name, room_id=room_id, why="nobody",
                     words=f"There's no screen or speaker where {name} is")

    def _everyone_live(self, caller: End) -> tuple[End, ...]:
        """Every tablet outside the caller's room and every phone, for an
        "everyone" call in a house without speakers."""
        screens = [
            self.screen_end(p)
            for p in self._ctx.panels.list()
            if self.can_talk(p) and not (caller.room_id and p.room_id == caller.room_id)
        ]
        return self._answers([*screens, *self._phones()], caller.key)

    def reach(self, target: str, caller: End | None = None) -> Reach | None:
        """What `target` comes to now, for this caller. None: no such target."""
        besides = caller.key if caller is not None else None
        if target == EVERYONE:
            asker = caller or End("", "screen", "")
            speakers = self._everyone(asker, urgent=True)
            live = self._everyone_live(asker)
            # Speakers in two rooms or more: one spoken message on all of them.
            # A house without them rings every tablet and phone instead.
            if len(speakers) >= 2 or (speakers and not live):
                return Reach("everyone", "Everyone", (), End(EVERYONE, "puck", "Everyone"))
            if live:
                return Reach("everyone", "Everyone", live)
            return None
        kind, _, ident = target.partition(":")
        if kind == "room":
            ends = self._answers([self.screen_end(p) for p in self._screens_in(ident)], besides)
            name = next((r.name for r in self._ctx.panels.list_rooms() if r.id == ident), None)
            if ends:
                return Reach("room", name or ends[0].name, ends, None, ident)
            for puck in self._pucks_in(ident):
                end = End(f"puck:{puck.entity_id}", "puck", _puck_name(puck), ident, None)
                return Reach("room", name or end.name, (), end, ident)
            return None
        if kind == "person":
            return self._reach_person(ident if "." in ident else f"person.{ident}", besides)
        if kind == "user":
            ends = self._answers([e for e in self._phones() if e.key == target], besides)
            return Reach("phone", ends[0].name, ends) if ends else None
        if kind == "panel":
            panel = self._ctx.panels.get(ident)
            if panel is not None and self.can_talk(panel):
                ends = self._answers([self.screen_end(panel)], besides)
                return Reach("screen", ends[0].name, ends, None, ends[0].room_id) if ends else None
        return None

    def _quiet(self, reach: Reach, end: End) -> bool:
        """Not to be rung unless urgent: its room asleep, its screen in its
        night, or (a person's phone too) the person in a room that is asleep."""
        if reach.kind == "person" and self._room_asleep(reach.room_id):
            return True
        return self._asleep(end)

    def _entry(self, target: str, reach: Reach) -> dict[str, Any]:
        ends = list(reach.ends) or ([reach.puck] if reach.puck else [])
        return {
            "target": target,
            "kind": reach.kind,
            "name": reach.name,
            "how": reach.how,
            "busy": bool(ends) and all(self._busy(e.key) for e in ends),
            "asleep": bool(ends) and all(self._quiet(reach, e) for e in ends),
        }

    def directory(self, asker: End) -> list[dict[str, Any]]:
        """Who this end can call: everyone, the rooms (live or walkie-talkie),
        then the people who can be reached now, wherever they are."""
        out = []
        rights = self.rights(asker)
        if not rights["call"]:
            return out
        everyone = self.reach(EVERYONE, asker) if rights["everyone"] else None
        if everyone is not None and (everyone.puck is not None or len(everyone.ends) >= 2):
            # One speaker, or one tablet, would be that room by another name.
            if everyone.ends or len(self._everyone(asker, urgent=True)) >= 2:
                out.append({"target": EVERYONE, "kind": "everyone", "name": "Everyone",
                            "how": everyone.how, "busy": False, "asleep": False})
        for room in sorted(self._ctx.panels.list_rooms(), key=lambda r: r.name.lower()):
            if asker.room_id and room.id == asker.room_id:
                continue
            reach = self.reach(f"room:{room.id}", asker)
            if reach is None:
                continue
            out.append(self._entry(f"room:{room.id}", reach))
        mine = self._own_person(asker)
        rooms = {room.id: room.name for room in self._ctx.panels.list_rooms()}
        for entity_id, _name in sorted(self._people().items(), key=lambda p: p[1].casefold()):
            if entity_id == mine:
                continue
            reach = self._reach_person(entity_id, asker.key)
            if reach is None or not (reach.ends or reach.puck):
                continue
            if asker.room_id and reach.room_id == asker.room_id:
                # In the room this screen is in: they are standing here, and a
                # message to this room's own speaker would be to oneself.
                continue
            entry = self._entry(f"person:{entity_id}", reach)
            entry["via"] = reach.via
            entry["room"] = reach.room_id
            entry["where"] = rooms.get(reach.room_id) if reach.room_id else None
            out.append(entry)
        return out

    def _own_person(self, end: End) -> str | None:
        """The household person a phone belongs to (nobody calls themselves)."""
        if end.kind != "phone":
            return None
        user = self._ctx.users.get(end.key.removeprefix("user:"))
        return getattr(user, "person_entity_id", None) if user is not None else None

    # --- refusals ----------------------------------------------------------------

    def _active_for(self, end_key: str) -> Call | None:
        return next((c for c in self._calls.values() if c.active and c.engaged(end_key)), None)

    def _busy(self, end_key: str) -> bool:
        if self._active_for(end_key) is not None:
            return True
        if end_key.startswith("panel:"):
            return self._alarm_ringing(end_key.removeprefix("panel:"))
        return False

    def _alarm_ringing(self, panel_id: str) -> bool:
        try:
            from homeframe.alarms.service import alarms_of

            ringing = alarms_of(self._ctx).state().get("ringing") or []
        except Exception:  # noqa: BLE001 - no alarms is no alarm ringing
            return False
        return any(panel_id in (ring.get("panels") or []) for ring in ringing)

    def _asleep(self, end: End) -> bool:
        """The room is asleep, or its screen is in its night."""
        if self._room_asleep(end.room_id):
            return True
        if end.kind == "screen" and end.bus:
            panel = self._ctx.panels.get(end.bus)
            screens = getattr(self._ctx, "screens", None)
            if panel is not None and screens is not None:
                try:
                    return bool(screens.is_night(panel))
                except Exception:  # noqa: BLE001
                    return False
        return False

    # --- placing and answering --------------------------------------------------

    def place(self, caller: End, target: str, *, urgent: bool = False) -> dict[str, Any]:
        rights = self.rights(caller)
        if not rights["call"]:
            raise IntercomError(403, "This profile doesn't place calls", "not_permitted")
        if target == EVERYONE and not rights["everyone"]:
            raise IntercomError(403, "This profile doesn't call everyone", "not_permitted")
        if self._active_for(caller.key) is not None:
            raise IntercomError(409, "You're already on a call", "caller_busy")
        reach = self.reach(target, caller)
        if reach is None:
            raise IntercomError(404, "There's nobody to call there", "nobody")
        if not reach.ends and reach.puck is None:
            raise IntercomError(404, reach.words, reach.why)
        now = self._clock()
        call_id = secrets.token_hex(8)
        started_ms = int(self._wall() * 1000)
        if reach.ends:
            free = [e for e in reach.ends if not self._busy(e.key)]
            if not free:
                raise IntercomError(409, f"{reach.name} is busy", "busy")
            rung = [e for e in free if urgent or not self._quiet(reach, e)]
            # Quiet hours: not rung, not lit. Each quiet end keeps a missed
            # call; the caller hears why at once when that was all of them.
            for end in free:
                if end not in rung:
                    self._miss(end, caller, "quiet", call_id, started_ms, urgent)
            if not rung:
                raise IntercomError(409, f"{reach.name} is asleep", "asleep")
            call = Call(
                id=call_id, caller=caller, callee=rung[0], mode="live", state="ringing",
                urgent=urgent, created=now, started_ms=started_ms, target=target,
                ringing={e.key: e for e in rung}, group=reach.kind == "everyone",
            )
            if len(rung) == 1:
                call.shown = rung[0]
                panel = self._ctx.panels.get(rung[0].bus) if rung[0].kind == "screen" else None
                if panel is not None and getattr(panel, "intercom_auto_answer", False):
                    call.state, call.answered, call.auto = "live", now, True
                    call.picked, call.ringing = True, {}
            else:
                call.shown = End(target, reach.kind, reach.name, reach.room_id, None)
        else:
            callee = reach.puck
            assert callee is not None  # noqa: S101 - checked above: ends or a puck
            if callee.key == EVERYONE and not self._everyone(caller, urgent=urgent):
                raise IntercomError(409, "Every room is asleep", "asleep")
            if self._busy(callee.key):
                raise IntercomError(409, f"{callee.name} is busy", "busy")
            if not urgent and self._quiet(reach, callee):
                raise IntercomError(409, f"{callee.name} is asleep", "asleep")
            call = Call(
                id=call_id, caller=caller, callee=callee, mode="walkie", state="recording",
                urgent=urgent, created=now, started_ms=started_ms, target=target, shown=callee,
            )
        self._calls[call.id] = call
        log.info(
            "intercom_call_placed",
            call=call.id,
            caller=caller.key,
            target=target,
            rung=sorted(call.ringing) or [call.callee.key],
            mode=call.mode,
            urgent=urgent,
            auto=call.auto,
        )
        self._record(call, "placed")
        self._push(call)
        return self.view(call, caller.key)

    def _get(self, call_id: str, end_key: str) -> Call:
        call = self._calls.get(call_id)
        if call is None or not call.has(end_key):
            raise IntercomError(404, "No such call", "no_call")
        return call

    def _ringing_here(self, call: Call, end: End) -> None:
        if call.state == "ringing" and end.key in call.ringing:
            return
        gone = call.left.get(end.key)
        if gone is not None and gone[1] == "answered_elsewhere":
            raise IntercomError(409, "Answered on another screen", "answered_elsewhere")
        raise IntercomError(409, "That call isn't ringing here", "not_ringing")

    def answer(self, call_id: str, end: End) -> dict[str, Any]:
        """The first Answer has the call. Every other end that was ringing is
        told "answered elsewhere" in the same step, so a second Answer, however
        close behind, finds nothing ringing (409 `answered_elsewhere`)."""
        call = self._get(call_id, end.key)
        self._ringing_here(call, end)
        if not self.rights(end)["answer"]:
            raise IntercomError(403, "This profile doesn't answer calls", "not_permitted")
        call.callee = call.ringing.pop(end.key)
        others = list(call.ringing.values())
        call.left.update({e.key: (e, "answered_elsewhere") for e in others})
        call.ringing = {}
        call.shown, call.picked = call.callee, True
        call.answered = self._clock()
        log.info("intercom_call_answered", call=call.id, by=end.key)
        if call.mode == "doorbell":
            # Somebody has the door: no microphone opens, so the call is over.
            self._record(call, "answered")
            self._end(call, "answered", also=others)
            return self.view(call, end.key)
        call.state = "live"
        self._record(call, "answered")
        self._push(call, also=others)
        return self.view(call, end.key)

    def decline(self, call_id: str, end: End) -> dict[str, Any]:
        """Not now. A room or a person is one party: the call is declined. A
        call to everyone goes on ringing elsewhere (the decliner's own room
        stops), and is declined when nobody is left."""
        call = self._get(call_id, end.key)
        self._ringing_here(call, end)
        mine = [
            e for e in call.ringing.values()
            if e.key == end.key or (end.room_id and e.room_id == end.room_id)
        ]
        if call.group and len(mine) < len(call.ringing):
            for gone in mine:
                call.ringing.pop(gone.key, None)
                call.left[gone.key] = (gone, "declined")
            if call.callee.key not in call.ringing:
                call.callee = next(iter(call.ringing.values()))
            self._push(call, also=mine)
            return self.view(call, end.key)
        self._end(call, "declined")
        return self.view(call, end.key)

    def hangup(self, call_id: str, end: End) -> dict[str, Any]:
        call = self._get(call_id, end.key)
        if not call.active or end.key in call.left:
            return self.view(call, end.key)
        if end.key in call.ringing:
            return self.decline(call_id, end)
        # The caller gave up before anyone answered: a missed call there.
        self._end(call, "withdrawn" if call.state == "ringing" else "hung_up")
        return self.view(call, end.key)

    def _end(self, call: Call, reason: str, also: list[End] | tuple[End, ...] = ()) -> None:
        if not call.active:
            return
        if call.state == "ringing" and reason in ("no_answer", "withdrawn") and not call.test:
            camera = str((call.door or {}).get("camera") or "")
            for end in call.ringing.values():
                self._miss(end, call.caller, reason, call.id, call.started_ms, call.urgent,
                           camera=camera if camera and end.key not in call.plain else "")
        call.state, call.reason, call.ended = "ended", reason, self._clock()
        seconds = round(call.ended - call.answered) if call.answered else 0
        log.info("intercom_call_ended", call=call.id, reason=reason, seconds=seconds)
        self._record(call, "ended", reason=reason, seconds=seconds)
        self._push(call, also=also)
        for key in [k for k in self._audio if k[0] == call.id]:
            self._audio.pop(key, None)
        if call.on_end is not None:
            try:
                call.on_end(call)
            except Exception:  # noqa: BLE001 - the call has ended either way
                log.exception("intercom_on_end_failed", call=call.id)

    # --- the doorbell -----------------------------------------------------------------

    def door_end(self, entity_id: str, place: str) -> End:
        """The door as a caller: nothing is sent to it, and it cannot be called."""
        return End(f"doorbell:{entity_id}", "doorbell", place)

    def _door_ends(self) -> list[End]:
        """Who a doorbell rings: every screen with its page open (no
        microphone needed: a Pi too, and someone's own app) and every
        signed-in phone of the household."""
        directives = self._ctx.directives
        screens = [self.screen_end(p) for p in self._ctx.panels.list()
                   if directives.has_browser(p.id)]
        return [*screens, *self._phones()]

    def person_of(self, end: End) -> str | None:
        """The household person a phone end belongs to; None for a screen."""
        return self._own_person(end)

    def _door_quiet(self, end: End) -> bool:
        """Quiet hours, as for a call: the room asleep, the screen in its
        night, or (a phone) its person in a room that is asleep."""
        if self._asleep(end):
            return True
        person = self._own_person(end)
        room = self._room_of(person) if person else None
        return room not in (None, AWAY) and self._room_asleep(room)

    def _sees_cameras(self, end: End) -> bool:
        permissions = getattr(self._ctx, "permissions", None)
        if permissions is None:
            return True
        try:
            return all(getattr(p, "cameras", True) for p in permissions.policies_for(end.key))
        except Exception:  # noqa: BLE001 - a profile that cannot be read shows no camera
            return False

    def ring_door(
        self,
        door: End,
        *,
        place: str,
        camera: str = "",
        on_end: Callable[[Call], None] | None = None,
        test: bool = False,
        silent: bool = False,
        only: str | None = None,
        anyway: bool = False,
        skipped: list[dict[str, str]] | None = None,
    ) -> Call | None:
        """The doorbell rang: ring every end that may answer, at once. The
        rules are a call's own: an end whose access has ended is not rung, a
        busy one (in a call, an alarm ringing) is skipped, a quiet one is not
        rung or lit and keeps a missed call. None when nothing rang. A door
        already ringing keeps its one call, and chimes again (`rechime`).

        `test` (the admin's "Try it"): the same ring and the same rules, but
        marked as a test and never a missed call; `silent` shows the card
        without the chime; `only` is one screen's panel id to ring instead of
        all (no phones). `anyway` (a test only): rings the screens despite
        quiet hours. `skipped`, when given, is filled with why each screen
        did not ring: {"screen": panel id, "name", "why": quiet | busy |
        no_page | access}."""
        ringing = next((c for c in self._calls.values()
                        if c.active and c.caller.key == door.key), None)
        if ringing is not None:
            if test and ringing.test:
                ringing.silent = silent
            self.rechime(ringing.id)
            return ringing
        ends = self._door_ends()
        if only:
            ends = [e for e in ends if e.key == f"panel:{only}"]
        free = [e for e in self._answers(ends, None) if not self._busy(e.key)]
        call_id = secrets.token_hex(8)
        started_ms = int(self._wall() * 1000)
        anyway = anyway and test
        rung = free if anyway else [e for e in free if not self._door_quiet(e)]
        if skipped is not None:
            skipped.extend(self._door_skips(only, {e.key for e in rung}))
        for end in free:
            if end not in rung and not test:
                self._miss(end, door, "quiet", call_id, started_ms, False)
        if not rung:
            log.info("intercom_door_rang_nowhere", door=door.key, quiet=len(free))
            return None
        call = Call(
            id=call_id, caller=door, callee=rung[0], mode="doorbell", state="ringing",
            urgent=False, created=self._clock(), started_ms=started_ms, target=door.key,
            ringing={e.key: e for e in rung}, group=True, ring_seconds=DOOR_RING_SECONDS,
            door={"place": place, "camera": camera, "who": None},
            plain={e.key for e in rung if not self._sees_cameras(e)}, on_end=on_end,
            test=test, silent=silent,
        )
        self._calls[call.id] = call
        log.info("intercom_door_rang", call=call.id, door=door.key, rung=sorted(call.ringing),
                 quiet=len(free) - len(rung), camera=camera or None)
        self._record(call, "placed")
        self._push(call)
        return call

    def _door_skips(self, only: str | None, rung: set[str]) -> list[dict[str, str]]:
        """Why each screen (the one chosen, or all) is not among those rung."""
        out = []
        for panel in self._ctx.panels.list():
            if only and panel.id != only:
                continue
            end = self.screen_end(panel)
            if end.key in rung:
                continue
            if not self._ctx.directives.has_browser(panel.id):
                why = "no_page"
            elif not self.rights(end)["answer"]:
                why = "access"
            elif self._busy(end.key):
                why = "busy"
            else:
                why = "quiet"
            out.append({"screen": panel.id, "name": end.name, "why": why})
        return out

    def rechime(self, call_id: str) -> bool:
        """The button was pressed again while it rings: every screen that is
        ringing chimes again."""
        call = self._calls.get(call_id)
        if call is None or call.mode != "doorbell" or call.state != "ringing":
            return False
        call.rings += 1
        self._push(call)
        return True

    def ringing_names(self, call_id: str) -> list[str]:
        """Who a door's call is ringing now, by the names the ends are shown with."""
        call = self._calls.get(call_id)
        return sorted(e.name for e in call.ringing.values()) if call is not None else []

    def door_open(self, call_id: str) -> bool:
        """Still ringing, or answered a moment ago (its camera is still up)."""
        call = self._calls.get(call_id)
        return call is not None and (call.active or call.reason == "answered")

    def door_who(self, call_id: str, who: dict[str, Any] | None) -> bool:
        """What Frigate saw at the door, once it knows: told to every end
        that still shows the ring."""
        call = self._calls.get(call_id)
        if call is None or call.door is None or not self.door_open(call_id):
            return False
        if call.door.get("who") == who:
            return False
        call.door["who"] = who
        if call.active:
            self._push(call)
            return True
        # Answered: only the screen that has the door still shows it. Not if
        # it is in a call since: the tablet app ends its audio on any "ended".
        end = call.callee
        if end.bus and self._active_for(end.key) is None:
            self._ctx.directives.send(
                end.bus, {"type": "intercom", "call": self.view(call, end.key)})
        return True

    def cancel_door(self, call_id: str) -> bool:
        """The ring is taken back (the house's own automation rang its screens
        too): it stops everywhere, and is nobody's missed call."""
        call = self._calls.get(call_id)
        if call is None or call.mode != "doorbell" or not call.active:
            return False
        self._end(call, "cancelled")
        return True

    # --- missed calls ---------------------------------------------------------------

    def _miss(self, end: End, caller: End, why: str, call_id: str, at_ms: int,
              urgent: bool, camera: str = "") -> None:
        """A call this end did not get: nobody answered (`no_answer`), the
        caller gave up (`withdrawn`), or it was not rung in quiet hours
        (`quiet`). Kept for a day, in memory."""
        if end.kind == "puck":
            return
        back = caller.key
        if caller.kind == "screen" and caller.room_id:
            back = f"room:{caller.room_id}"
        kept = self._missed.setdefault(end.key, [])
        kept.append({"id": call_id, "from": caller.public(), "target": back, "why": why,
                     "urgent": urgent, "at_ms": at_ms, "_at": self._clock(),
                     # A missed doorbell: its camera, to open the picture of that moment.
                     **({"camera": camera} if camera else {})})
        del kept[:-MISSED_KEEP]
        events = getattr(self._ctx, "events", None)
        if events is not None and end.kind == "screen" and end.bus:
            events.record(end.bus, "intercom", call=call_id, what="missed", peer=caller.name,
                          mode="doorbell" if caller.kind == "doorbell" else "live", reason=why)

    def missed(self, end: End) -> list[dict[str, Any]]:
        """This end's missed calls, newest first."""
        return [
            {k: v for k, v in entry.items() if not k.startswith("_")}
            for entry in reversed(self._missed.get(end.key, []))
        ]

    def clear_missed(self, end: End) -> None:
        self._missed.pop(end.key, None)

    # --- the walkie-talkie leg ------------------------------------------------------

    def finish_recording(self, call_id: str, end: End) -> dict[str, Any]:
        """The caller pressed Send: the tablet app stops recording and uploads."""
        call = self._get(call_id, end.key)
        if call.mode != "walkie" or call.caller.key != end.key or call.state != "recording":
            raise IntercomError(409, "That call isn't waiting for a message", "not_recording")
        call.state = "sending"
        self._push(call)
        return self.view(call, end.key)

    def is_live(self, call_id: str) -> bool:
        call = self._calls.get(call_id)
        return call is not None and call.state in ("ringing", "live")

    async def send_clip(self, call_id: str, end: End, wav: bytes) -> dict[str, Any]:
        call = self._get(call_id, end.key)
        if (
            call.mode != "walkie"
            or call.caller.key != end.key
            or call.state not in ("recording", "sending")
        ):
            raise IntercomError(409, "That call isn't waiting for a message", "not_recording")
        if not wav or len(wav) > MAX_CLIP_BYTES or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            raise IntercomError(422, "Send a WAV of 20 seconds or less", "bad_clip")
        from homeframe.alarms.effects import speaker_base

        base = speaker_base(self._ctx.settings)
        if base is None:
            raise IntercomError(
                503, "Speakers can't reach Homeframe: add this server's local IP address and "
                "port to Allowed hosts under Settings → Network.", "no_base")
        token = secrets.token_hex(16)
        self._clips[token] = (wav, self._clock() + CLIP_KEEP_SECONDS)
        entity_id: str | list[str] = call.callee.key.removeprefix("puck:")
        if call.callee.key == EVERYONE:
            entity_id = self._everyone(call.caller, urgent=call.urgent)
            if not entity_id:
                self._end(call, "failed")
                raise IntercomError(409, "Every room is asleep", "asleep")
        result = await self._ctx.services.call(
            "assist_satellite",
            "announce",
            service_data={
                "media_id": f"{base}/api/intercom/clips/{token}.wav",
                "preannounce": True,
            },
            target={"entity_id": entity_id},
            caller=f"intercom:{end.key}",
        )
        if not getattr(result, "ok", False):
            self._end(call, "failed")
            raise IntercomError(
                502, f"{call.callee.name} didn't take the message", "announce_failed"
            )
        call.state, call.answered = "waiting", self._clock()
        self._record(call, "sent")
        self._push(call)
        return self.view(call, end.key)

    def clip(self, token: str) -> bytes | None:
        found = self._clips.get(token)
        if found is None or found[1] < self._clock():
            return None
        return found[0]

    def reply(self, area_id: str, text: str) -> bool:
        """ "Okay Nabu, reply …" in a room a message was sent to: back to the caller."""
        text = " ".join(str(text or "").split())[:300]
        waiting = [
            c for c in self._calls.values() if c.state == "waiting" and c.callee.room_id == area_id
        ]
        if not waiting or not text:
            return False
        call = max(waiting, key=lambda c: c.created)
        call.reply = text
        self._end(call, "replied")
        return True

    # --- by voice, from Home Assistant -------------------------------------------

    def _screen_in_area(self, area_id: str) -> End | None:
        screens = self._screens_in(area_id)
        return self.screen_end(screens[0]) if screens else None

    def voice_call(
        self, from_area: str, target_room: str, *, urgent: bool = False
    ) -> dict[str, Any]:
        caller = self._screen_in_area(from_area)
        if caller is None:
            raise IntercomError(404, "There's no screen here to call from", "no_caller")
        rooms = {r.id: r for r in self._ctx.panels.list_rooms()}
        wanted = str(target_room or "").strip().lower().replace(" ", "_")
        room = rooms.get(wanted) or next(
            (
                r
                for r in rooms.values()
                if r.name.strip().lower() == str(target_room).strip().lower()
            ),
            None,
        )
        if room is None:
            raise IntercomError(404, f"I don't know a room called {target_room}", "no_room")
        return self.place(caller, f"room:{room.id}", urgent=urgent)

    def voice_hangup(self, area_id: str) -> bool:
        caller = self._screen_in_area(area_id)
        call = self._active_for(caller.key) if caller else None
        if call is None or caller is None:
            return False
        self.hangup(call.id, caller)
        return True

    # --- audio relay -------------------------------------------------------------

    def attach(self, call_id: str, end: End, push: Callable[[bytes], None]) -> Callable[[], None]:
        call = self._get(call_id, end.key)
        if call.mode != "live" or not call.active or not call.party(end.key):
            raise IntercomError(409, "That call has ended", "ended")
        self._audio[(call.id, end.key)] = push
        call.attached[end.key] = self._clock()
        call.detached.pop(end.key, None)

        def detach() -> None:
            if self._audio.get((call.id, end.key)) is push:
                self._audio.pop((call.id, end.key), None)
                call.detached[end.key] = self._clock()

        return detach

    def frame(self, call_id: str, end: End, data: bytes) -> bool:
        """One frame from `end`, to the other end. Never kept."""
        call = self._calls.get(call_id)
        if call is None or call.state != "live" or not call.party(end.key):
            return False
        if not data or len(data) > MAX_FRAME_BYTES:
            return False
        peer = self._audio.get((call.id, call.peer_of(end.key).key))
        if peer is None:
            return False
        try:
            peer(data)
        except Exception:  # noqa: BLE001 - a full queue drops a frame, not the call
            return False
        return True

    # --- time ----------------------------------------------------------------------

    def tick(self) -> None:
        now = self._clock()
        for call in list(self._calls.values()):
            if call.state == "ringing" and now - call.created > call.ring_seconds:
                self._end(call, "no_answer")
            elif call.state in ("recording", "sending") and now - call.created > RECORD_SECONDS:
                self._end(call, "cancelled")
            elif (
                call.state == "waiting"
                and now - (call.answered or call.created) > REPLY_WAIT_SECONDS
            ):
                self._end(call, "delivered")
            elif call.state == "live":
                if now - (call.answered or call.created) > MAX_CALL_SECONDS:
                    self._end(call, "time_up")
                    continue
                for end in (call.caller, call.callee):
                    if (call.id, end.key) in self._audio:
                        continue
                    since = call.detached.get(end.key) or call.answered or call.created
                    if now - since > AUDIO_GRACE_SECONDS:
                        self._end(call, "dropped")
                        break
            elif call.state == "ended" and now - (call.ended or now) > ENDED_KEEP_SECONDS:
                self._calls.pop(call.id, None)
        for token, (_, expires) in list(self._clips.items()):
            if expires < now:
                self._clips.pop(token, None)
        for key, kept in list(self._missed.items()):
            kept[:] = [m for m in kept if now - m["_at"] <= MISSED_KEEP_SECONDS]
            if not kept:
                self._missed.pop(key, None)

    async def start_ticking(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the clock keeps going
                log.exception("intercom_tick_failed")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    # --- what each end sees ---------------------------------------------------------

    def view(self, call: Call, end_key: str) -> dict[str, Any]:
        """The call as one end sees it. An end that stopped ringing while the
        call went on (answered elsewhere, declined there) sees it ended."""
        peer = call.peer_of(end_key)
        gone = call.left.get(end_key)
        out = self._view(call, end_key, peer, gone)
        if call.mode == "doorbell":
            door = dict(call.door or {})
            if end_key in call.plain:
                # A profile without cameras: the words, not the picture or the names.
                door.update(camera="", who=None)
            # Who has the door, for the screens that stopped ringing.
            door["by"] = call.callee.name if call.picked else None
            door["test"] = call.test
            door["silent"] = call.silent
            door["rings"] = call.rings
            out["door"] = door
        return out

    def _view(self, call: Call, end_key: str, peer: End,
              gone: tuple[End, str] | None) -> dict[str, Any]:
        return {
            "id": call.id,
            "role": "caller" if end_key == call.caller.key else "callee",
            "peer": peer.public(),
            "mode": call.mode,
            "state": "ended" if gone else call.state,
            "urgent": call.urgent,
            "auto": call.auto,
            "reason": gone[1] if gone else call.reason,
            "reply": call.reply,
            "started_ms": call.started_ms,
            "answered_ms": (
                call.started_ms + int((call.answered - call.created) * 1000)
                if call.answered
                else None
            ),
            "max_seconds": MAX_CALL_SECONDS,
            "ring_seconds": call.ring_seconds,
        }

    def calls_for(self, end: End) -> list[dict[str, Any]]:
        return [
            self.view(c, end.key)
            for c in self._calls.values()
            if (c.active and c.engaged(end.key)) or (c.reason == "replied" and c.party(end.key))
        ]

    def _push(self, call: Call, also: list[End] | tuple[End, ...] = ()) -> None:
        for end in (*call.ends(), *also):
            if end.bus:
                self._ctx.directives.send(
                    end.bus, {"type": "intercom", "call": self.view(call, end.key)}
                )

    def _record(self, call: Call, what: str, **detail: Any) -> None:
        events = getattr(self._ctx, "events", None)
        if events is None:
            return
        for end in call.ends():
            if end.kind == "screen" and end.bus:
                events.record(
                    end.bus,
                    "intercom",
                    call=call.id,
                    what=what,
                    peer=call.peer_of(end.key).name,
                    mode=call.mode,
                    **detail,
                )


MQTT_KEY = "intercom"


def attach_mqtt(ctx: Any, service: Intercom) -> None:
    """Home Assistant's voice commands (ha package voice_intercom.yaml), over MQTT:
    `<prefix>/intercom/call` {"from_area", "room", "urgent"?},
    `<prefix>/intercom/reply` {"area", "text"}, `<prefix>/intercom/hangup` {"area"}."""
    import json

    mqtt = getattr(ctx, "mqtt", None)
    if mqtt is None or not hasattr(mqtt, "listen"):
        return
    # The broker settings' prefix: the bridge only takes it on at connect, which
    # can be after startup.
    try:
        prefix = ctx.mqtt_config.get().prefix
    except Exception:  # noqa: BLE001 - no broker configured: the bridge's default
        prefix = getattr(mqtt, "_prefix", "hadash")  # noqa: SLF001

    def on_message(topic: str, payload: str) -> None:
        try:
            body = json.loads(payload or "{}")
        except ValueError:
            log.warning("intercom_mqtt_bad_payload", topic=topic)
            return
        verb = topic.rsplit("/", 1)[-1]
        try:
            if verb == "call":
                service.voice_call(
                    str(body.get("from_area", "")),
                    str(body.get("room", "")),
                    urgent=bool(body.get("urgent")),
                )
            elif verb == "reply":
                service.reply(str(body.get("area", "")), str(body.get("text", "")))
            elif verb == "hangup":
                service.voice_hangup(str(body.get("area", "")))
        except IntercomError as error:
            log.info("intercom_voice_refused", verb=verb, code=error.code, reason=str(error))

    mqtt.listen(
        MQTT_KEY,
        [f"{prefix}/intercom/call", f"{prefix}/intercom/reply", f"{prefix}/intercom/hangup"],
        on_message,
    )


def intercom_of(ctx: Any) -> Intercom:
    """The one per context, made on first use (as alarms_of)."""
    service = getattr(ctx, "_intercom", None)
    if service is None:
        service = Intercom(ctx)
        ctx._intercom = service  # noqa: SLF001
    return service
