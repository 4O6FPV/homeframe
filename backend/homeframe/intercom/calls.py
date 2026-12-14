"""Calls between rooms: who can be called, the ring, the call, the end.

Three kinds of end, by what their microphone can do today:

- **screen**: the Homeframe app as a room's screen (`Panel.platform` android
  or ios, reporting `intercom`). Live both ways; the app does the audio, the
  page draws.
  And a wall screen (a Pi or a PC with Homeframe's agent) whose household
  turned its intercom on (`ScreenAv.intercom`, off as it comes) and whose
  sound server lists a microphone: its page does the audio, as a phone's does.
- **phone**: a signed-in household member's browser. Live where the browser
  gives a microphone (the https address); listen-only where it does not.
- **puck**: a Home Assistant `assist_satellite` in an area. Its microphone
  belongs to the assist pipeline, so a call to it is a walkie-talkie: the
  caller's clip is announced there, and "reply …" comes back as text.

A wall without that setting, or without a microphone, is no end at all.

**A wall's camera in a call** (#242, `_plan_video`): a wall whose household
also turned on `ScreenAv.intercom_camera` shows its camera to the other end
while a call it placed, or answered by hand, is live. Its page opens the
camera and sends small JPEG pictures up a second socket (api/intercom.py
`/video`), relayed to the other end's page and kept nowhere, as the audio is.
Never on a call that answered itself, never to an end whose profile may not
see cameras, and only while somebody's page is there to show it. The wall's
agent is told to keep the camera for the page that long (`camera_hold`), so a
house camera stream on the same device stands down and comes back after.

**A tablet's camera in a call** (`_tablet_camera`): the same, by the same
rules, for a tablet whose household turned on `Panel.intercom_camera` and
whose app said it can (0.24.0), and for an iPhone or iPad running the app as a
room's screen, which says the same (`intercom_camera`). A WebView is given
no camera, so the app opens the front camera and sends the pictures itself
(`/video?send=1`), its own security-camera stream, face wake and counting
standing down for that long;
the call's view says `video.native`, and the page shows the app's word of it
("Your camera is on", the person's own picture). Stop camera there asks the
server (`camera_off`), the app follows the view, and pictures from an end
that turned its camera off are dropped.

**Who is called** (`reach`): a room (`room:<id>`), a person wherever they are
(`person:<person entity>`), one phone (`user:<id>`), one screen (`panel:<id>`)
or everyone (`everyone`). A room is every tablet in it, a person is the tablets
of the room Where is everyone puts them in and their own phones, and all of
those ring at once: the call is one object here, so the first Answer takes it
and every other end stops ringing ("answered elsewhere") in the same step.

**Who may** (`rights`): the permissions profile of the screen or the person
(permissions/policy.py `Policy.intercom`, a setting per profile, #197). As
they come, a Guest answers but does not call and a Kid calls rooms and people
but not everyone; an end whose access has ended is not rung.

**Quiet hours**: a screen in its night, or a room that is asleep, is not rung
and not lit unless the call is urgent. The caller is told at once; the quiet
end keeps a missed call (`missed`) for whoever opens Intercom there next.

**Missed calls** are kept for a day in the store (collection `intercom`), so
a restart keeps them (#197). A call to a person that they did not get is also
kept for their phone, open or not, and sent to it as a notification through
the messages' own path (messages/push.py) when Homeframe was not open there.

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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from homeframe.core.logging import get_logger
from homeframe.models.panel import APP_PLATFORMS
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
# One picture of a wall's camera in a call: a JPEG, at most this big and at
# most this often. More is dropped, never queued.
MAX_PICTURE_BYTES = 256 * 1024
MIN_PICTURE_GAP = 1 / 20
# The wall's agent keeps the camera for its page this long after it was last
# told (`camera_hold`), and is told again this often while the call is live:
# a call whose end the agent never hears of gives the camera back by itself.
CAMERA_HOLD_SECONDS = 45
CAMERA_HOLD_EVERY = 15
# Ended calls stay answerable to "what happened" this long, then go.
ENDED_KEEP_SECONDS = 60
# A door answered keeps its quick replies while its camera is up on the screen
# that has it (the page's DOOR_WATCH_MS, two minutes), and a little longer.
DOOR_REPLY_KEEP_SECONDS = 130
# One quick reply at a time at the door (#211): the next one waits this long,
# whoever taps it, and a ring takes this many in all.
DOOR_REPLY_EVERY_SECONDS = 5.0
DOOR_REPLY_MAX = 8
# A missed call is offered for calling back this long, the newest few.
MISSED_KEEP_SECONDS = 24 * 3600
MISSED_KEEP = 20
# Where they are kept (storage/json_store.py), as the messages keep theirs.
MISSED_COLLECTION = "intercom"
MISSED_RECORD = "missed"
MISSED_SCHEMA = 1
# A missed call's notification stays on the phone this long, and one caller
# sends one person no more than one in this many seconds.
MISSED_PUSH_HOURS = 12
MISSED_PUSH_EVERY = 60
# Where is everyone's "not at home" (where/model.py AWAY).
AWAY = "away"

# The last three are only what a caller sees while several ends ring.
# "doorbell" is the caller of a doorbell's ring: the door itself.
EndKind = Literal["screen", "phone", "puck", "room", "person", "everyone", "doorbell"]
ACTIVE = ("ringing", "live", "recording", "sending", "waiting")


class IntercomError(Exception):
    """A refusal: `code` is what a screen says it by, in its own language;
    `detail` is what those words need (`name`, `notified`)."""

    def __init__(self, status: int, message: str, code: str, **detail: Any) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.detail = {k: v for k, v in detail.items() if v not in (None, "", False)}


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
    # A door with a speaker (#211): the quick replies its card offers, and how
    # one is said out there (`say(words, by)`: None when said, else why not).
    replies: tuple[str, ...] = ()
    say: Callable[[str, str], Awaitable[str | None]] | None = None
    said_at: float | None = None
    said_count: int = 0
    # Told once when the call ends (the doorbell clears its TVs' chips).
    on_end: Callable[[Call], None] | None = None
    # The ends that show their camera to the other while it is live (a wall
    # whose household turned that on), decided when the call goes live.
    video: set[str] = field(default_factory=set)
    # Those of them whose camera is mounted upside down: their page turns
    # the picture, as their house camera's stream does.
    upside_down: set[str] = field(default_factory=set)
    # When the wall's agent was last told to keep the camera for its page.
    held_at: float | None = None
    # Those of `video` that are tablets: the app opens the camera and sends
    # the pictures, not the page (a WebView there is given no camera).
    video_native: set[str] = field(default_factory=set)
    # Those of `video` whose person turned the camera off in this call (a
    # tablet's Stop camera: the page asks, the app follows).
    camera_off: set[str] = field(default_factory=set)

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
        store: Any | None = None,
    ) -> None:
        self._ctx = ctx
        self._clock = clock
        self._wall = wall
        self._calls: dict[str, Call] = {}
        # (call id, end key) -> push(bytes): the audio socket of one end.
        self._audio: dict[tuple[str, str], Callable[[bytes], None]] = {}
        # The same for a wall's camera pictures, and when each end last sent one.
        self._pictures: dict[tuple[str, str], Callable[[bytes], None]] = {}
        self._pictured: dict[tuple[str, str], float] = {}
        # token -> (wav bytes, expires at): clips a puck fetches once.
        self._clips: dict[str, tuple[bytes, float]] = {}
        # end key -> its missed calls, oldest first; kept in `store` (a
        # JsonCollection; the context's `intercom` collection unless given).
        self._missed: dict[str, list[dict[str, Any]]] = {}
        self._store = store if store is not None else self._open_store()
        self._load_missed()
        # (person, caller) -> when a missed call was last sent to their phone.
        self._pushed: dict[tuple[str, str], float] = {}
        # Tests swap in the messages service; None is the context's own.
        self.messages: Callable[[], Any] | None = None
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

    def _wall_av(self, panel: Any) -> tuple[bool, bool]:
        """(calls, camera) for a wall screen: the household's two settings,
        each with its device there (panels/av.py `intercom`)."""
        from homeframe.panels import av

        try:
            return av.intercom(self._ctx, panel)
        except Exception:  # noqa: BLE001 - settings that cannot be read are off
            log.exception("intercom_wall_settings_failed")
            return False, False

    def browser_audio(self, who: Any) -> bool:
        """Whether this end's page does the call's audio itself: a phone, and
        a wall with its intercom on. A tablet's app does its own."""
        return hasattr(who, "password_hash") or self._wall_av(who)[0]

    def _page_audio(self, end_key: str) -> bool:
        """`browser_audio` for an end of a call, by its key."""
        kind, _, ident = end_key.partition(":")
        if kind == "user":
            return True
        if kind != "panel":
            return False
        panel = self._ctx.panels.get(ident)
        return panel is not None and self._wall_av(panel)[0]

    def can_talk(self, panel: Any) -> bool:
        """A screen with a microphone the intercom can use, connected now."""
        if self._wall_av(panel)[0]:
            # A wall talks through its page: the page has to be there.
            return self._ctx.directives.has_browser(panel.id)
        android = getattr(panel, "android", None)
        said = (
            android.get("intercom")
            if isinstance(android, dict)
            else getattr(android, "intercom", None)
        )
        # The Homeframe app, Android's or the iPhone and iPad one (ios-app/):
        # either says `intercom` once it may use the microphone.
        return (
            getattr(panel, "platform", None) in APP_PLATFORMS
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
        from homeframe.permissions.model import default_intercom

        ended = any(getattr(p, "ended", False) for p in policies)
        # Whom each profile may call (#197): its setting, else as it comes.
        levels = [
            str(getattr(p, "intercom", None) or default_intercom(str(getattr(p, "profile", ""))))
            for p in policies
        ]
        call = not ended and "none" not in levels
        everyone = call and all(level == "everyone" for level in levels)
        return {"call": call, "everyone": everyone, "answer": not ended}

    def _answers(self, ends: list[End], besides: str | None) -> tuple[End, ...]:
        """Those of `ends` that may be rung, once each, the asker left out."""
        seen: dict[str, End] = {}
        for end in ends:
            if end.key != besides and end.key not in seen and self.rights(end)["answer"]:
                seen[end.key] = end
        return tuple(seen.values())

    def _screens_in(self, room_id: str) -> list[Any]:
        return [p for p in self._ctx.panels.list() if p.room_id == room_id and self.can_talk(p)]

    def _pucks_in(self, room_id: str, *, own: bool = False) -> list[Any]:
        """The room's voice speakers. `own`: instead, the satellites that are
        the room's screens themselves (the Homeframe app on a tablet)."""
        registry = getattr(self._ctx, "registry", None)
        snapshot = getattr(registry, "snapshot", None)
        entities = getattr(snapshot, "entities", None) or {}
        out = []
        for entity in entities.values():
            if entity.domain != "assist_satellite" or entity.disabled or entity.area_id != room_id:
                continue
            # The tablet app is a satellite too; it is called as a screen.
            screen = str(entity.device_name or entity.name or "").lower().startswith("homeframe")
            if screen != own:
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

    def _everyone_screens(self, caller: End, *, urgent: bool) -> tuple[list[str], list[End]]:
        """Where a message to everyone plays in the rooms that have no speaker
        (#197), the caller's own room left out: the screens' own satellites
        (the Homeframe app on a tablet takes `assist_satellite.announce` like
        a speaker), and, in a room with neither, the screens whose page is
        open, which play the clip themselves. A room counts by its screens: a
        screen whose access has ended, one in a call or with an alarm ringing,
        one in its night and a room asleep (unless urgent) are left out, and a
        room with none left hears nothing."""
        directives = self._ctx.directives
        satellites: list[str] = []
        pages: list[End] = []
        for room in self._ctx.panels.list_rooms():
            if (caller.room_id and room.id == caller.room_id) or self._pucks_in(room.id):
                continue
            ends = [
                self.screen_end(p)
                for p in self._ctx.panels.list()
                if p.room_id == room.id and getattr(p, "use", "room") != "personal"
            ]
            free = [
                e for e in self._answers(ends, caller.key)
                if not self._busy(e.key) and (urgent or not self._asleep(e))
            ]
            if not free:
                continue
            own = self._pucks_in(room.id, own=True)
            if own:
                satellites.extend(e.entity_id for e in own)
            else:
                pages.extend(e for e in free if e.bus and directives.has_browser(e.bus))
        return sorted(satellites), pages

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
        """A room's quiet hours, read where the messages read theirs (#212)."""
        from homeframe.messages.world import room_asleep

        return room_asleep(self._ctx, room_id)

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
        # A doorbell ringing here does not hold the screen (#212): placing a
        # call is Dismiss on this one, once the call is known to go through.
        engaged = self._active_for(caller.key)
        door = engaged if engaged is not None and self._door_rings_on(engaged, caller.key) else None
        if engaged is not None and door is None:
            raise IntercomError(409, "You're already on a call", "caller_busy")
        reach = self.reach(target, caller)
        now = self._clock()
        call_id = secrets.token_hex(8)
        started_ms = int(self._wall() * 1000)
        if reach is None:
            # A phone with Homeframe closed: its person hears of the call there.
            notified = self._tell_person(target, caller, "no_answer", call_id, started_ms,
                                         urgent, push=True)
            raise IntercomError(404, "There's nobody to call there", "nobody",
                                notified=notified)
        if not reach.ends and reach.puck is None:
            # Nobody rings for this person now: the call is kept for their
            # phone, and sent to it unless they are in a room that is asleep.
            awake = urgent or not self._room_asleep(reach.room_id)
            notified = self._tell_person(target, caller, "no_answer" if awake else "quiet",
                                         call_id, started_ms, urgent, push=awake)
            raise IntercomError(404, reach.words, reach.why, name=reach.name, notified=notified)
        if reach.ends:
            free = [e for e in reach.ends if not self._busy(e.key)]
            if not free:
                raise IntercomError(409, f"{reach.name} is busy", "busy", name=reach.name)
            rung = [e for e in free if urgent or not self._quiet(reach, e)]
            # Quiet hours: not rung, not lit. Each quiet end keeps a missed
            # call; the caller hears why at once when that was all of them.
            for end in free:
                if end not in rung:
                    self._miss(end, caller, "quiet", call_id, started_ms, urgent)
            if not rung:
                self._tell_person(target, caller, "quiet", call_id, started_ms, urgent,
                                  push=False)
                raise IntercomError(409, f"{reach.name} is asleep", "asleep", name=reach.name)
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
                    self._plan_video(call)
            else:
                call.shown = End(target, reach.kind, reach.name, reach.room_id, None)
        else:
            callee = reach.puck
            assert callee is not None  # noqa: S101 - checked above: ends or a puck
            if (
                callee.key == EVERYONE
                and not self._everyone(caller, urgent=urgent)
                and not any(self._everyone_screens(caller, urgent=urgent))
            ):
                raise IntercomError(409, "Every room is asleep", "asleep")
            if self._busy(callee.key):
                raise IntercomError(409, f"{callee.name} is busy", "busy", name=callee.name)
            if not urgent and self._quiet(reach, callee):
                raise IntercomError(409, f"{callee.name} is asleep", "asleep", name=callee.name)
            call = Call(
                id=call_id, caller=caller, callee=callee, mode="walkie", state="recording",
                urgent=urgent, created=now, started_ms=started_ms, target=target, shown=callee,
            )
        if door is not None:
            self._step_away(door, caller.key)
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
            if not call.test:
                from homeframe.system import household_report

                household_report.happened("doorbell_answered")
            self._record(call, "answered")
            self._end(call, "answered", also=others)
            return self.view(call, end.key)
        call.state = "live"
        self._plan_video(call)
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

    @staticmethod
    def _door_rings_on(call: Call, end_key: str) -> bool:
        return call.mode == "doorbell" and call.state == "ringing" and end_key in call.ringing

    def _step_away(self, call: Call, end_key: str) -> None:
        """This one end stops ringing (not its room, as Dismiss does): the
        ring goes on everywhere else, and is over when this was the last."""
        if len(call.ringing) <= 1:
            self._end(call, "declined")
            return
        gone = call.ringing.pop(end_key)
        call.left[end_key] = (gone, "declined")
        if call.callee.key not in call.ringing:
            call.callee = next(iter(call.ringing.values()))
        self._push(call, also=[gone])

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
            if call.mode == "live":
                # A person who did not get it: on their phone too, open or not.
                self._tell_person(call.target, call.caller, reason, call.id, call.started_ms,
                                  call.urgent, push=True, rang=set(call.ringing))
        call.state, call.reason, call.ended = "ended", reason, self._clock()
        seconds = round(call.ended - call.answered) if call.answered else 0
        log.info("intercom_call_ended", call=call.id, reason=reason, seconds=seconds)
        self._record(call, "ended", reason=reason, seconds=seconds)
        self._push(call, also=also)
        for key in [k for k in self._audio if k[0] == call.id]:
            self._audio.pop(key, None)
        for kept in (self._pictures, self._pictured):
            for key in [k for k in kept if k[0] == call.id]:
                kept.pop(key, None)
        self._hold_cameras(call, on=False)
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
        replies: list[str] | tuple[str, ...] = (),
        say: Callable[[str, str], Awaitable[str | None]] | None = None,
    ) -> Call | None:
        """The doorbell rang: ring every end that may answer, at once. The
        rules are a call's own: an end whose access has ended is not rung, a
        busy one (in a call, an alarm ringing, another door ringing there) and
        a quiet one are not rung or lit and keep a missed call. A test ring
        still up is taken back first. None when nothing rang. A door
        already ringing keeps its one call, and chimes again (`rechime`).

        `test` (the admin's "Try it"): the same ring and the same rules, but
        marked as a test and never a missed call; `silent` shows the card
        without the chime; `only` is one screen's panel id to ring instead of
        all (no phones). `anyway` (a test only): rings the screens despite
        quiet hours. `skipped`, when given, is filled with why each screen
        did not ring: {"screen": panel id, "name", "why": quiet | busy |
        no_page | access}.

        `replies` with `say` (a door with a speaker, #211): the quick replies
        the card offers, and how one is said out there (`door_reply`)."""
        ringing = next((c for c in self._calls.values()
                        if c.active and c.caller.key == door.key), None)
        if ringing is not None:
            if test and ringing.test:
                ringing.silent = silent
            self.rechime(ringing.id)
            return ringing
        if not test:
            # A real visitor is not kept waiting by the admin's "Try it" (#212).
            for trial in [c for c in self._calls.values()
                          if c.active and c.mode == "doorbell" and c.test]:
                self._end(trial, "cancelled")
        ends = self._door_ends()
        if only:
            ends = [e for e in ends if e.key == f"panel:{only}"]
        able = self._answers(ends, None)
        free = [e for e in able if not self._busy(e.key)]
        call_id = secrets.token_hex(8)
        started_ms = int(self._wall() * 1000)
        anyway = anyway and test
        rung = free if anyway else [e for e in free if not self._door_quiet(e)]
        if skipped is not None:
            skipped.extend(self._door_skips(only, {e.key for e in rung}))
        if not test:
            # Not rung: in quiet hours, or busy (in a call, another door
            # ringing there, #212). Each keeps a missed doorbell, with the
            # door's camera where its profile may see one.
            for end in able:
                if end not in rung:
                    self._miss(end, door, "quiet" if end in free else "busy", call_id,
                               started_ms, False,
                               camera=camera if self._sees_cameras(end) else "")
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
            replies=tuple(replies) if say is not None else (), say=say,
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

    async def door_reply(self, call_id: str, end: End, index: int) -> dict[str, Any]:
        """A quick reply (#211): say the door's `index`th reply at its speaker.
        For whoever may take the door: an end it rings on, and the one that
        answered while its camera is still up. The card stays as it is; every
        end still showing the ring is told what was said and by whom
        (`door.said`). One at a time for the whole house (429 `too_soon`),
        and no more than a few a ring."""
        call = self._get(call_id, end.key)
        if call.mode != "doorbell" or call.say is None or not call.replies:
            raise IntercomError(409, "There is no speaker at this door", "no_speaker")
        has_it = call.reason == "answered" and call.picked and call.callee.key == end.key
        if not has_it:
            self._ringing_here(call, end)
        if not self.rights(end)["answer"]:
            raise IntercomError(403, "This profile doesn't answer calls", "not_permitted")
        await self._say_reply(call, end, index)
        return self.view(call, end.key)

    async def door_reply_tv(
        self, call_id: str, tv_id: str, name: str, index: int
    ) -> dict[str, Any]:
        """A quick reply from a TV's doorbell chip (#261). A TV is not one of
        the call's ends (the doorbell reaches it as a chip, moments/doorbell.py),
        so it may reply while the door still rings, under its own permissions
        profile (`tv:<id>`); the limits and what every screen is told are
        `door_reply`'s. Returns `door.said`."""
        call = self._calls.get(call_id)
        if call is None or call.mode != "doorbell" or call.state != "ringing":
            raise IntercomError(409, "That call isn't ringing here", "not_ringing")
        if call.say is None or not call.replies:
            raise IntercomError(409, "There is no speaker at this door", "no_speaker")
        end = End(f"tv:{tv_id}", "screen", name)
        if not self.rights(end)["answer"]:
            raise IntercomError(403, "This profile doesn't answer calls", "not_permitted")
        await self._say_reply(call, end, index)
        return dict((call.door or {}).get("said") or {})

    async def _say_reply(self, call: Call, end: End, index: int) -> None:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(
                call.replies):
            raise IntercomError(422, "No such reply", "bad_reply")
        now = self._clock()
        if call.said_count >= DOOR_REPLY_MAX or (
                call.said_at is not None and now - call.said_at < DOOR_REPLY_EVERY_SECONDS):
            raise IntercomError(429, "Give the last one a moment", "too_soon")
        words = call.replies[index]
        # Counted before it is said: a second tap meanwhile waits its turn.
        before = call.said_at
        call.said_at, call.said_count = now, call.said_count + 1
        why = await call.say(words, end.key)
        if why is not None:
            call.said_at, call.said_count = before, call.said_count - 1
            if why == "no_tts":
                raise IntercomError(
                    503, "Home Assistant has no text-to-speech for that speaker", "no_tts")
            raise IntercomError(502, "The speaker at the door didn't take it", "speaker_failed")
        log.info("intercom_door_replied", call=call.id, by=end.key, reply=index)
        if call.door is not None:
            call.door["said"] = {"text": words, "by": end.name, "count": call.said_count}
        if call.active:
            self._push(call)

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
              urgent: bool, camera: str = "") -> dict[str, Any] | None:
        """A call this end did not get: nobody answered (`no_answer`), the
        caller gave up (`withdrawn`), it was not rung in quiet hours
        (`quiet`), or (a doorbell) it was in a call (`busy`). Kept for a day,
        in the store."""
        if end.kind == "puck":
            return None
        back = caller.key
        if caller.kind == "screen" and caller.room_id:
            back = f"room:{caller.room_id}"
        kept = self._missed.setdefault(end.key, [])
        entry = {"id": call_id, "from": caller.public(), "target": back, "why": why,
                 "urgent": urgent, "at_ms": at_ms, "_at": self._clock(),
                 # A missed doorbell: its camera, to open the picture of that moment.
                 **({"camera": camera} if camera else {})}
        kept.append(entry)
        del kept[:-MISSED_KEEP]
        self._save_missed()
        events = getattr(self._ctx, "events", None)
        if events is not None and end.kind == "screen" and end.bus:
            events.record(end.bus, "intercom", call=call_id, what="missed", peer=caller.name,
                          mode="doorbell" if caller.kind == "doorbell" else "live", reason=why)
        return entry

    def missed(self, end: End) -> list[dict[str, Any]]:
        """This end's missed calls, newest first."""
        return [
            {k: v for k, v in entry.items() if not k.startswith("_")}
            for entry in reversed(self._missed.get(end.key, []))
        ]

    def clear_missed(self, end: End) -> None:
        gone = self._missed.pop(end.key, None)
        if gone is None:
            return
        self._save_missed()
        # Seen in Homeframe: the notification on the phone goes too.
        self._take_back({str(m["_message"]) for m in gone if m.get("_message")})

    # --- kept across a restart -----------------------------------------------------

    def _open_store(self) -> Any | None:
        store = getattr(self._ctx, "store", None)
        if store is None:
            return None
        try:
            return store.collection(MISSED_COLLECTION, current_version=MISSED_SCHEMA)
        except Exception:  # noqa: BLE001 - no store: missed calls live as long as the server
            log.exception("intercom_store_unavailable")
            return None

    def _load_missed(self) -> None:
        """The missed calls a restart kept, each with the age it had: a day
        is a day from the call, not from the restart."""
        if self._store is None:
            return
        from homeframe.storage.json_store import RecordNotFound, StorageError

        try:
            record = self._store.get(MISSED_RECORD)
        except RecordNotFound:
            return
        except StorageError as exc:
            log.error("intercom_missed_unreadable", error=str(exc)[:200])
            return
        now, wall_ms = self._clock(), self._wall() * 1000
        ends = record.get("ends")
        for key, entries in (ends if isinstance(ends, dict) else {}).items():
            kept = []
            for raw in entries if isinstance(entries, list) else []:
                if not isinstance(raw, dict) or not isinstance(raw.get("at_ms"), int | float):
                    continue
                age = max(0.0, (wall_ms - raw["at_ms"]) / 1000)
                if age <= MISSED_KEEP_SECONDS:
                    kept.append({**raw, "_at": now - age})
            if kept:
                self._missed[str(key)] = kept[-MISSED_KEEP:]

    def _save_missed(self) -> None:
        if self._store is None:
            return
        ends = {
            key: [{k: v for k, v in entry.items() if k != "_at"} for entry in kept]
            for key, kept in self._missed.items()
        }
        try:
            self._store.put(MISSED_RECORD, {"ends": ends})
        except Exception:  # noqa: BLE001 - still kept in memory; the call goes on
            log.exception("intercom_missed_not_saved")

    # --- a person's phone, open or not -----------------------------------------------

    def _person_of_target(self, target: str) -> str | None:
        """The household person a call's target is: `person:<entity>`, or the
        account of `user:<id>` when it is linked to one."""
        kind, _, ident = target.partition(":")
        if kind == "person" and ident:
            entity_id = ident if "." in ident else f"person.{ident}"
            return entity_id if entity_id in self._people() else None
        if kind == "user" and ident:
            user = self._ctx.users.get(ident)
            return getattr(user, "person_entity_id", None) if user is not None else None
        return None

    def _tell_person(self, target: str, caller: End, why: str, call_id: str, at_ms: int,
                     urgent: bool, *, push: bool, rang: set[str] | None = None) -> bool:
        """A call to a person that they did not get (#197): kept as a missed
        call for each of their accounts, so their phone lists it when Homeframe
        is next opened there; and, with `push`, sent to their phone as a
        notification (`_push_missed`) unless one of their own ends rang (`rang`:
        Homeframe was open there, and said it). True when it was sent."""
        entity_id = self._person_of_target(target)
        if entity_id is None or caller.kind == "doorbell":
            return False
        if self._own_person(caller) == entity_id:
            return False  # their own phone, calling themselves
        # An account whose access has ended is not rung, and not told either.
        accounts = [
            u for u in self._linked(entity_id) if self.rights(self.phone_end(u))["answer"]
        ]
        own = {f"user:{u.id}" for u in accounts}
        ids = {u.id for u in accounts}
        own |= {
            f"panel:{p.id}" for p in self._ctx.panels.list()
            if getattr(p, "use", "room") == "personal" and getattr(p, "user_id", None) in ids
        }
        entries = []
        for user in accounts:
            end = self.phone_end(user)
            if any(m["id"] == call_id for m in self._missed.get(end.key, [])):
                continue
            entry = self._miss(end, caller, why, call_id, at_ms, urgent)
            if entry is not None:
                entries.append(entry)
        if not push or own & (rang or set()):
            return False
        message_id = self._push_missed(entity_id, caller, urgent)
        if message_id is None:
            return False
        for entry in entries:
            entry["_message"] = message_id
        self._save_missed()
        return True

    def _messages(self) -> Any:
        if self.messages is not None:
            return self.messages()
        from homeframe.messages.service import messages_of

        return messages_of(self._ctx)

    def _push_missed(self, entity_id: str, caller: End, urgent: bool) -> str | None:
        """ "Missed call from Kitchen" on their phone, the way a message for
        their phone goes (messages/service.py `deliver="phone"`): their
        Homeframe app's own notification, and the notification service they
        picked under People (the Home Assistant app, ntfy). Nothing is sent
        to a person with no phone set up. The message's id, or None."""
        last = self._pushed.get((entity_id, caller.key))
        now = self._clock()
        if last is not None and now - last < MISSED_PUSH_EVERY:
            return None
        try:
            message = self._messages().send(
                text=f"Missed call from {caller.name}.", person=entity_id, deliver="phone",
                hours=MISSED_PUSH_HOURS, sender=caller.name, urgent=urgent,
            )
        except Exception as exc:  # noqa: BLE001 - no phone set up, or no messages: still listed
            log.info("intercom_missed_not_pushed", caller=caller.key, error=str(exc)[:200])
            return None
        self._pushed[(entity_id, caller.key)] = now
        log.info("intercom_missed_pushed", caller=caller.key, message=message.id)
        return str(message.id)

    def _take_back(self, message_ids: set[str]) -> None:
        for message_id in message_ids:
            try:
                self._messages().cancel(message_id)
            except Exception as exc:  # noqa: BLE001 - seen or gone already is taken back enough
                log.debug("intercom_missed_push_gone", id=message_id, error=str(exc)[:200])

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
        pages: list[End] = []
        if call.callee.key == EVERYONE:
            # Every room's speaker, and in a room without one its screens (#197).
            satellites, pages = self._everyone_screens(call.caller, urgent=call.urgent)
            entity_id = sorted([*self._everyone(call.caller, urgent=call.urgent), *satellites])
            if not entity_id and not pages:
                self._end(call, "failed")
                raise IntercomError(409, "Every room is asleep", "asleep")
        if entity_id:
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
                    502, f"{call.callee.name} didn't take the message", "announce_failed",
                    name=call.callee.name,
                )
        self._play_on_pages(call, pages, token)
        call.state, call.answered = "waiting", self._clock()
        self._record(call, "sent")
        self._push(call)
        return self.view(call, end.key)

    def _play_on_pages(self, call: Call, pages: list[End], token: str) -> None:
        """The message on the screens of a room with no speaker at all (#197):
        each page is sent the call as over, with the clip to play (`reason`
        `message`), chimes and plays it. The page fetches the clip from this
        server by a path, so no address is needed."""
        events = getattr(self._ctx, "events", None)
        for end in pages:
            if not end.bus or not call.active:
                continue
            view = {
                **self._view(call, end.key, call.caller, None),
                "state": "ended", "reason": "message",
                "clip": f"/api/intercom/clips/{token}.wav",
            }
            self._ctx.directives.send(end.bus, {"type": "intercom", "call": view})
            if events is not None:
                events.record(end.bus, "intercom", call=call.id, what="message",
                              peer=call.caller.name, mode=call.mode)
        if pages:
            log.info("intercom_message_on_screens", call=call.id, screens=len(pages))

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

    # --- a wall's camera in a call (#242) ------------------------------------------

    def _shows_camera(self, call: Call, end: End, peer: End) -> bool:
        """Whether `end` shows its camera to `peer` in this call: a wall whose
        household turned that on, that took the call by hand, to an end with
        a page that may see cameras."""
        if end.kind != "screen" or not end.bus:
            return False
        if call.auto and end.key == call.callee.key:
            # A call that answered itself opens the microphone after a chime
            # (the household's choice). It never opens the camera.
            return False
        panel = self._ctx.panels.get(end.bus)
        if panel is None or not (self._wall_av(panel)[1] or self._tablet_camera(panel)):
            return False
        return (
            peer.kind in ("screen", "phone")
            and bool(peer.bus)
            and self._ctx.directives.has_browser(peer.bus)
            and self._sees_cameras(peer)
        )

    def _tablet_camera(self, panel: Any) -> bool:
        """A tablet that shows its front camera in calls: the household turned
        that on (`Panel.intercom_camera`), its app said it can (0.24.0, a
        tablet with a front camera; or the iPhone and iPad app, ios-app/
        Intercom/CallCamera.swift), and both the app (it sends the pictures)
        and the page (it says "Your camera is on") are there."""
        if getattr(panel, "platform", None) not in APP_PLATFORMS:
            return False
        if not getattr(panel, "intercom_camera", False):
            return False
        android = getattr(panel, "android", None)
        said = (
            android.get("intercom_camera")
            if isinstance(android, dict)
            else getattr(android, "intercom_camera", None)
        )
        return (
            bool(said)
            and self._ctx.directives.has_agent(panel.id)
            and self._ctx.directives.has_browser(panel.id)
        )

    def _plan_video(self, call: Call) -> None:
        """The call just went live: which of its two ends shows its camera,
        and those walls' agents told to keep the camera for their pages."""
        if call.mode != "live":
            return
        pair = (call.caller, call.callee)
        call.video = {
            end.key for end, peer in (pair, pair[::-1]) if self._shows_camera(call, end, peer)
        }
        for end in pair:
            panel = self._ctx.panels.get(end.bus) if end.key in call.video else None
            if panel is not None and getattr(panel, "platform", None) in APP_PLATFORMS:
                # The app (Android or iOS) turns its pictures upright itself,
                # whichever way the device is held.
                call.video_native.add(end.key)
            elif getattr(getattr(panel, "camera_stream", None), "upside_down", False):
                call.upside_down.add(end.key)
        if call.video:
            log.info("intercom_call_video", call=call.id, ends=sorted(call.video))
            self._hold_cameras(call, on=True)

    def _hold_cameras(self, call: Call, *, on: bool) -> None:
        """Tell each wall that shows its camera in this call to keep the
        camera for its page (agent camera.py: the house camera's stream gives
        it up), or, the call over, to let go. An agent that never hears the
        second lets go by itself when the first runs out."""
        if not call.video:
            return
        call.held_at = self._clock() if on else None
        for end in (call.caller, call.callee):
            if end.key in call.video and end.key not in call.video_native and end.bus:
                self._ctx.directives.send(end.bus, {
                    "type": "camera_hold", "owner": "intercom",
                    "seconds": CAMERA_HOLD_SECONDS if on else 0,
                })

    def set_camera(self, call_id: str, end: End, on: bool) -> dict[str, Any]:
        """The person at `end` turns their camera off, or back on, in this
        call. A tablet's page asks this (its app has the camera, and follows
        the call's view); a wall's page closes its own camera itself."""
        call = self._get(call_id, end.key)
        if call.state != "live" or end.key not in call.video:
            return self.view(call, end.key)
        if on == (end.key not in call.camera_off):
            return self.view(call, end.key)
        if on:
            call.camera_off.discard(end.key)
        else:
            call.camera_off.add(end.key)
        self._push(call)
        return self.view(call, end.key)

    def camera_off(self, call_id: str, end: End) -> dict[str, Any]:
        return self.set_camera(call_id, end, False)

    def camera_on(self, call_id: str, end: End) -> dict[str, Any]:
        return self.set_camera(call_id, end, True)

    def attach_video(
        self, call_id: str, end: End, push: Callable[[bytes], None], *, send_only: bool = False,
    ) -> Callable[[], None]:
        """This end's socket for the pictures: it sends its own camera's, or
        is shown the other end's, as `view` said. An end with neither has no
        business here. `send_only` is a tablet's app: it sends its camera's
        pictures and is shown none (the tablet's page has the socket the
        other end's arrive on, and keeps it)."""
        call = self._get(call_id, end.key)
        if call.mode != "live" or call.state != "live" or not call.party(end.key):
            raise IntercomError(409, "That call has ended", "ended")
        if not call.video:
            raise IntercomError(409, "This call has no camera", "no_video")
        if send_only:
            if end.key not in call.video_native:
                raise IntercomError(409, "This call has no camera", "no_video")
            return lambda: None
        self._pictures[(call.id, end.key)] = push

        def detach() -> None:
            if self._pictures.get((call.id, end.key)) is push:
                self._pictures.pop((call.id, end.key), None)

        return detach

    def picture(self, call_id: str, end: End, data: bytes) -> bool:
        """One picture from `end`'s camera, to the other end. Never kept."""
        call = self._calls.get(call_id)
        if call is None or call.state != "live" or end.key not in call.video:
            return False
        if end.key in call.camera_off:
            return False
        if not data or len(data) > MAX_PICTURE_BYTES or data[:2] != b"\xff\xd8":
            return False
        now = self._clock()
        if now - self._pictured.get((call.id, end.key), 0.0) < MIN_PICTURE_GAP:
            return False
        peer = self._pictures.get((call.id, call.peer_of(end.key).key))
        if peer is None:
            return False
        self._pictured[(call.id, end.key)] = now
        try:
            peer(data)
        except Exception:  # noqa: BLE001 - a full queue drops a picture, not the call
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
                if call.video and now - (call.held_at or 0.0) >= CAMERA_HOLD_EVERY:
                    self._hold_cameras(call, on=True)
                for end in (call.caller, call.callee):
                    if (call.id, end.key) in self._audio:
                        continue
                    since = call.detached.get(end.key) or call.answered or call.created
                    if now - since > AUDIO_GRACE_SECONDS:
                        self._end(call, "dropped")
                        break
            elif call.state == "ended" and now - (call.ended or now) > (
                    DOOR_REPLY_KEEP_SECONDS if call.replies and call.reason == "answered"
                    else ENDED_KEEP_SECONDS):
                self._calls.pop(call.id, None)
        for token, (_, expires) in list(self._clips.items()):
            if expires < now:
                self._clips.pop(token, None)
        dropped = False
        for key, kept in list(self._missed.items()):
            fresh = [m for m in kept if now - m["_at"] <= MISSED_KEEP_SECONDS]
            dropped = dropped or len(fresh) != len(kept)
            kept[:] = fresh
            if not kept:
                self._missed.pop(key, None)
        if dropped:
            self._save_missed()
        for pair, at in list(self._pushed.items()):
            if now - at > MISSED_PUSH_EVERY:
                self._pushed.pop(pair, None)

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
            if call.replies:
                # A speaker at the door: what one tap says there (#211).
                door["replies"] = list(call.replies)
            out["door"] = door
        return out

    def _view(self, call: Call, end_key: str, peer: End,
              gone: tuple[End, str] | None) -> dict[str, Any]:
        live = call.state == "live" and gone is None and call.party(end_key)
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
            # Who does this end's audio (as `GET /api/intercom` says it): its
            # page for a phone and a wall, the app for a tablet. Said with
            # the call, so a wall whose intercom was turned on a minute ago
            # does not answer a call it then brings no sound to.
            "audio": "browser" if self._page_audio(end_key) else "native",
            # A wall's camera in the call (#242): whether this end's page
            # opens its camera and sends it, and whether the other end's is
            # coming. Both false but on a live call with a wall set up for it.
            "video": {
                "send": live and end_key in call.video,
                "receive": live and peer.key in call.video and peer.key != end_key,
                "upside_down": live and end_key in call.upside_down,
                # A tablet: its app opens the camera and sends the pictures
                # (`native`), the page shows what the app says of it, and
                # `off` is the person there having turned it off in this call.
                **(
                    {"native": True, "off": end_key in call.camera_off}
                    if live and end_key in call.video_native
                    else {}
                ),
            },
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
