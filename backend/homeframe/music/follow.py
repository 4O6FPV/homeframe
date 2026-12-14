"""Follow me: a music session that follows one person from room to room.

Off twice over until somebody asks: the household switch (the feature
registry's `music_follow`, opt-in) and, per session, whoever turns "Follow
<name>" on at a screen showing the music. It ends with the session and
nothing about it is kept afterwards except each room's last music volume.

**What it listens to.** One thing: where "Where is everyone" (where/model.py)
has placed the person. That answer is already the considered one (the watch
or phone's Bluetooth room, taken once the room's own sensors agree and it has
held), so nothing here reads a raw Bluetooth area. Only a person with a watch
or phone room sensor can be followed; `people()` says who has one.

**A move.** The person's room changed, the placement is confident (not
"low"), and they have been there for `dwell_seconds`, counted from when the
house first had them there (`Sighting.since`), so the time "Where is
everyone" took to be sure is not waited a second time. The room just left
is the exception: back into it needs `flap_seconds` counted from when
following itself saw the return, so two neighboring rooms do not trade the
music. A room whose presence sensor (mmWave radar, not plain motion) sees
them waits only `SENSED_DWELL` instead of the dwell: "Where is everyone"
already moved them there on that sensor seeing somebody walk in, after its
own shorter wait. The way back into the room just left is never shortened.
The new room's speaker joins quietly and fades up to the room's remembered music
volume, never above its cap; `overlap_seconds` later the old room fades out
and leaves. A room anybody added by hand is pinned: following never drops it.

**Never into** a room with no usable speaker, an excluded room, a room where
somebody is in bed or asleep, a speaker that is playing something else, a
room the person's profile may not use, or a bedroom at night unless it is
allowed. The last room keeps playing and the screens say why.

**Away, or no reading.** The last room plays on for `grace_seconds`, then the
session is paused (never stopped) and says so. Coming back offers "Resume";
nothing resumes by itself. While other people's rooms (pinned ones) are in
the session it is not paused: only the followed room is let go.

**When it looks.** The moment "Where is everyone" moves the person
(`nudge`), the moment a wait it is counting (the dwell, the overlap, the
grace) ends (`next_look`), and every `TICK_SECONDS` regardless, for what
arrives with no event (a sleeper getting up, a speaker falling free).

**A server restart.** Who is followed and which rooms are theirs are kept
while following is on (music/follow_keep.py) and picked up again when the
session is (`restore`), unless the server was away too long, the music is
no longer playing, or the person can no longer be followed. Picking up
only ever watches: it never presses play.

The decision is `tick(now)`, told the time; the session's speakers are only
reached through the session (`MusicMode.change_rooms`, `transport`), so a
test drives this with a fake presence feed and fake speakers.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from homeframe.core.logging import get_logger
from homeframe.music import follow_keep
from homeframe.music.mode_settings import FollowSettings, RoomSetting

if TYPE_CHECKING:
    from homeframe.music.mode import MusicMode

log = get_logger(__name__)

# A followed session looks at where its person is at least this often
# (seconds). A move does not wait for it: see `nudge` and `next_look`.
TICK_SECONDS = 2.0
# Never looked at again sooner than this (seconds), so a wait that is due
# "now" cannot spin the loop.
SHORTEST_LOOK = 0.05
# "The room just left" stays that for this long (seconds).
FLAP_WINDOW = 120.0
# A fade is this many volume steps.
FADE_STEPS = 4
# The session's moves kept for its screens (and gone with the session).
MOVES_KEPT = 20
# The dwell (seconds, from when they got there) in a room whose presence
# sensor sees them. "Where is everyone" has already waited its own presence
# dwell (where/model.py `presence_dwell_seconds`), which is longer.
SENSED_DWELL = 3.0


@dataclass(frozen=True)
class Sighting:
    """Where the house places a person now: a house room id, away, or neither
    (no reading). `confident` is false for a guess. `since`: from when they
    have been in that room, if the house can say (it had to watch them there
    a while before it was sure, and that while counts toward the dwell).
    `sensed`: the room's presence sensor sees someone (the shorter dwell)."""

    room: str | None = None
    away: bool = False
    confident: bool = False
    since: float | None = None
    sensed: bool = False


class FollowHouse(Protocol):
    """What following needs to know about the house (mode_link.py `FollowLink`)."""

    def enabled(self) -> bool: ...
    def people(self) -> list[dict[str, Any]]: ...
    def sighting(self, person_id: str) -> Sighting: ...
    def room_name(self, room_id: str) -> str: ...
    def asleep(self, room_id: str) -> bool: ...
    def bedroom(self, room_id: str) -> bool: ...
    def may_play(self, person_id: str, room_id: str) -> bool: ...
    def minute(self, now: float) -> int: ...


class NoHouse:
    """No presence to ask: following is not offered."""

    def enabled(self) -> bool:
        return False

    def people(self) -> list[dict[str, Any]]:
        return []

    def sighting(self, person_id: str) -> Sighting:
        return Sighting()

    def room_name(self, room_id: str) -> str:
        return room_id

    def asleep(self, room_id: str) -> bool:
        return False

    def bedroom(self, room_id: str) -> bool:
        return False

    def may_play(self, person_id: str, room_id: str) -> bool:
        return True

    def minute(self, now: float) -> int:
        return 12 * 60


def _minutes(clock: str) -> int:
    hours, _, minutes = clock.partition(":")
    return int(hours) * 60 + int(minutes)


def at_night(minute: int, settings: FollowSettings) -> bool:
    start, end = _minutes(settings.night_start), _minutes(settings.night_end)
    if start == end:
        return False
    if start < end:
        return start <= minute < end
    return minute >= start or minute < end


def volume_steps(player: dict[str, Any] | None) -> bool:
    """Whether the speaker takes a volume level (so it can fade). A player
    that does not list its features is taken to."""
    features = (player or {}).get("supported_features")
    if not isinstance(features, list | tuple):
        return True
    return "volume_set" in features


class Follow:
    def __init__(self, mode: MusicMode, house: FollowHouse | None = None) -> None:
        self._mode = mode
        self.house: FollowHouse = house or NoHouse()
        self.sleep = asyncio.sleep
        self._task: asyncio.Task | None = None
        # Set by `nudge`: the person moved, look now.
        self._wake = asyncio.Event()
        self._loop_of: asyncio.AbstractEventLoop | None = None
        # What was last written for a restart to pick up, and when.
        self._kept: tuple[dict[str, Any] | None, float] = (None, 0.0)
        self._volumes: dict[str, int] | None = None
        self.clear()

    def clear(self) -> None:
        """Following is off and remembers nothing of the session."""
        self.person: dict[str, str] | None = None
        self._by = ""
        # The music room playing for the person, and the house room they are settled in.
        self.home: str | None = None
        self._at: str | None = None
        # A room they may be moving to: when following first saw them there,
        # since when they have been there (the house's word, never later), and
        # whether its presence sensor sees them.
        self._pending: tuple[str, float, float, bool] | None = None
        # Rooms somebody chose by hand (never dropped), and rooms following may drop.
        self.pinned: set[str] = set()
        self._mine: set[str] = set()
        self._drops: dict[str, float] = {}
        self._left: tuple[str | None, float] | None = None
        self.moves: collections.deque[dict[str, Any]] = collections.deque(maxlen=MOVES_KEPT)
        self.note: dict[str, Any] | None = None
        self._lost_since: float | None = None
        self.paused = False
        self.back = False
        # Played again by hand while still away: not paused a second time.
        self._held = False
        # The room they are in was refused: asked again while they stay.
        self._refused = False
        task, self._task = getattr(self, "_task", None), None
        if task is not None and task is not _current_task():
            task.cancel()

    # --- what the screens see -----------------------------------------------------

    @property
    def on(self) -> bool:
        return self.person is not None

    def settings(self) -> FollowSettings:
        return self._mode.settings.follow

    def view(self) -> dict[str, Any] | None:
        """The session state's `follow` block; None while the household switch is off."""
        if not self.house.enabled():
            return None
        people = self.house.people()
        status = "off"
        if self.on:
            status = "paused" if self.paused else (
                "waiting" if self._lost_since is not None else "following")
        return {
            "available": any(p.get("signal") for p in people),
            "people": people,
            "on": self.on,
            "person": dict(self.person) if self.person else None,
            "by": self._by if self.on else None,
            "status": status,
            "room": self.home,
            "note": dict(self.note) if self.note else None,
            "paused": self.paused,
            "back": self.back,
            "pinned": sorted(self.pinned),
            "moves": list(self.moves),
        }

    # --- on and off -----------------------------------------------------------------

    def start(self, person_id: str | None, by: str = "", *, now: float | None = None) -> None:
        from homeframe.music.mode import ModeError

        if not self.house.enabled():
            raise ModeError("Follow me is turned off for this home", code="follow_off", status=409)
        self._mode.need_active()
        people = self.house.people()
        able = [p for p in people if p.get("signal")]
        if person_id is None and len(able) == 1:
            person_id = able[0]["id"]
        if person_id is None:
            raise ModeError(
                "Nobody has a room signal yet, so the music has no one to follow" if not able
                else "Say who the music should follow",
                code="no_signal" if not able else "person_needed", status=409 if not able else 422)
        person = next((p for p in people if p["id"] == person_id), None)
        if person is None:
            raise ModeError("Nobody here by that name", code="unknown_person")
        if not person.get("signal"):
            raise ModeError(
                f"Homeframe does not know which room {person['name']} is in, "
                "so the music cannot follow them", code="no_signal", status=409)
        now = time.time() if now is None else now
        self.clear()
        self.person = {"id": person["id"], "name": person["name"]}
        self._by = by
        rooms_in = list(self._mode.rooms_in)
        sighting = self.house.sighting(person["id"])
        here = self._music_room(sighting.room) if sighting.room else None
        if here is not None and here.id in rooms_in:
            self.home = here.id
        elif len(rooms_in) == 1:
            # One room playing: that is where their music is, wherever the
            # reading has them this second.
            self.home = rooms_in[0]
        if self.home is not None:
            self._mine = {self.home}
            self._at = sighting.room if here is not None and here.id == self.home else None
        self.pinned = set(rooms_in) - self._mine
        if self._volumes is None:
            self._volumes = self._mode.load_follow_volumes()
        self._run()
        self._keep(now)
        self._mode.changed()
        log.info("music_follow_on")

    def stop(self) -> None:
        """One tap: following ends, every room stays as it is."""
        if not self.on:
            return
        self._remember_all()
        self.clear()
        self._forget()
        self._mode.changed()
        log.info("music_follow_off")

    def session_ending(self) -> None:
        if self.on:
            self._remember_all()
        self._forget()

    def shutting_down(self, now: float | None = None) -> None:
        """The server is stopping mid-session: stamp what is kept, so the next
        start can tell a short restart from a long absence."""
        if self.on:
            self._keep(time.time() if now is None else now, force=True)

    # --- kept for a restart (music/follow_keep.py) -----------------------------------

    def rooms_kept(self) -> dict[str, Any]:
        return {"by": self._by, "home": self.home, "at": self._at,
                "mine": sorted(self._mine), "pinned": sorted(self.pinned)}

    def _keep(self, now: float, *, force: bool = False) -> None:
        kept = follow_keep.record(self.person, self.rooms_kept(), self._mode.started_at, now)
        last, at = self._kept
        if not force and follow_keep.same(kept, last) and now - at < follow_keep.STAMP_EVERY:
            return
        self._kept = (kept, now)
        self._mode.save_follow_kept(kept)

    def _forget(self) -> None:
        self._kept = (None, 0.0)
        self._mode.save_follow_kept(None)

    def restore(self, now: float | None = None) -> bool:
        """After a restart, once the session has been picked up and its
        speakers read: go on following whoever was being followed, or forget
        it. Nothing here plays, pauses or moves anything; the next looks do
        what they would have done."""
        now = time.time() if now is None else now
        kept = self._mode.load_follow_kept()
        if not kept:
            return False
        why = follow_keep.stale(kept, now, self._mode, self.house)
        if why is not None:
            self._forget()
            log.info("music_follow_not_restored", reason=why)
            return False
        self.clear()
        back = follow_keep.put_back(kept, self._mode.rooms_in, self.house.people())
        self.person, self._by = back["person"], back["by"]
        self.home, self._at = back["home"], back["at"]
        self._mine, self.pinned = back["mine"], back["pinned"]
        if self._volumes is None:
            self._volumes = self._mode.load_follow_volumes()
        self._run()
        self._keep(now, force=True)
        self._mode.changed()
        log.info("music_follow_restored")
        return True

    async def resume(self) -> None:
        from homeframe.music.mode import ModeError

        if not self.on or not self.paused:
            raise ModeError("Nothing to resume", code="not_paused", status=409)
        self._unpause()
        await self._mode.transport("play")
        self._mode.changed()

    def played_by_hand(self) -> None:
        """Somebody pressed play while following had paused: theirs now."""
        if self.paused:
            self._unpause()
            self._held = True

    def _unpause(self) -> None:
        self.paused = False
        self.back = False
        self._lost_since = None
        self.note = None

    def hand_changed(self, added: list[str], removed: list[str]) -> None:
        """Rooms somebody added or dropped by hand: an added room is pinned."""
        if not self.on:
            return
        for room in added:
            if room in self._mode.rooms_in:
                self.pinned.add(room)
                self._mine.discard(room)
                self._drops.pop(room, None)
        for room in removed:
            self.pinned.discard(room)
            self._mine.discard(room)
            self._drops.pop(room, None)
            if self.home == room:
                self.home = None

    # --- the loop -------------------------------------------------------------------

    def _run(self) -> None:
        if self._task is None or self._task.done():
            try:
                self._loop_of = asyncio.get_running_loop()
                self._task = self._loop_of.create_task(self._loop())
            except RuntimeError:
                self._task = None

    def nudge(self, person_ids: list[str] | None = None) -> None:
        """"Where is everyone" just moved these people (None: anyone): if the
        followed one is among them, look now instead of at the next tick. Safe
        from any thread; the looking itself stays on the session's loop."""
        if not self.on or (person_ids is not None and self.person["id"] not in person_ids):
            return
        loop = self._loop_of
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._wake.set)

    def next_look(self, now: float) -> float:
        """Seconds until the next look: the soonest of the regular tick and
        the waits being counted (the dwell in a new room, an old room's
        overlap, the grace), so a move happens when its wait ends and not up
        to a tick later."""
        due = [now + TICK_SECONDS]
        if self._pending is not None:
            due.append(self._move_due(now))
        due.extend(self._drops.values())
        if self._lost_since is not None and not self.paused and not self._held:
            due.append(self._lost_since + self.settings().grace_seconds)
        return max(SHORTEST_LOOK, min(due) - now)

    async def _wait(self, seconds: float) -> None:
        """Until `seconds` pass or a nudge arrives."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wake.wait(), seconds)
        self._wake.clear()

    async def _loop(self) -> None:
        failed = False
        while self.on:
            # After a look that failed, a full tick: a wait that stays overdue
            # because its look keeps failing must not be retried 20 times a second.
            await self._wait(TICK_SECONDS if failed else self.next_look(time.time()))
            try:
                await self.tick(time.time())
                failed = False
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a bad tick must not end the following
                failed = True
                log.exception("music_follow_tick_failed")

    async def tick(self, now: float) -> None:
        if not self.on:
            return
        if not self._mode.active or not self.house.enabled():
            self.clear()
            self._forget()
            self._mode.changed()
            return
        settings = self.settings()
        await self._drop_due(now)
        try:
            await self._look(now, settings)
        finally:
            if self.on:
                self._keep(now)

    def _move_due(self, now: float) -> float:
        """When the pending room will have held long enough: the dwell from
        when the person got there; for the room just left, also the longer
        wait from when following saw them go back."""
        room, seen, since, sensed = self._pending
        settings = self.settings()
        dwell = min(settings.dwell_seconds, SENSED_DWELL) if sensed else settings.dwell_seconds
        due = since + dwell
        if self._left is not None and now - self._left[1] < FLAP_WINDOW:
            back_to = self._music_room(room)
            if back_to is not None and back_to.id == self._left[0]:
                due = max(due, seen + max(settings.dwell_seconds, settings.flap_seconds))
        return due

    async def _look(self, now: float, settings: FollowSettings) -> None:
        sighting = self.house.sighting(self.person["id"])
        if sighting.room is None:
            self._pending = None
            if self.paused or self._held:
                return
            if self._lost_since is None:
                self._lost_since = now
                self._say({"code": "away" if sighting.away else "lost"})
            elif now - self._lost_since >= settings.grace_seconds:
                await self._gone(sighting.away)
            return
        # Placed in a room.
        self._held = False
        if self._lost_since is not None and not self.paused:
            self._lost_since = None
            self._say(None)
        if self.paused:
            if not self.back:
                self.back = True
                self._mode.changed()
            return
        if not sighting.confident:
            self._pending = None
            return
        if sighting.room == self._at:
            self._pending = None
            if self._refused:
                # Still there: the sleeper got up, the speaker fell free, the night ended.
                await self._move(sighting.room, now)
            return
        if self._pending is None or self._pending[0] != sighting.room:
            since = now if sighting.since is None else min(now, sighting.since)
            self._pending = (sighting.room, now, since, sighting.sensed)
        elif sighting.sensed and not self._pending[3]:
            self._pending = (*self._pending[:3], True)
        if now >= self._move_due(now):
            await self._move(sighting.room, now)

    # --- a move ---------------------------------------------------------------------

    def _music_room(self, house_room: str | None) -> RoomSetting | None:
        """The music room that is this house room: the same id, else the same name."""
        if not house_room:
            return None
        rooms = self._mode.rooms()
        found = next((r for r in rooms if r.id == house_room), None)
        if found is None:
            name = self.house.room_name(house_room).strip().casefold()
            found = next((r for r in rooms if name and r.name.strip().casefold() == name), None)
        return found

    def refusal(self, room: RoomSetting | None, house_room: str, now: float) -> str | None:
        """Why the music does not follow into this room; None when it may."""
        settings = self.settings()
        if room is None or not self._mode.room_available(room):
            return "no_speaker"
        if room.audio == "tv" and not settings.tv_rooms:
            return "no_speaker"
        if room.id in settings.excluded_rooms:
            return "excluded"
        if room.id in self._mode.rooms_in:
            return None
        if self.house.asleep(house_room):
            return "asleep"
        if self._mode.room_busy(room):
            return "busy"
        if not self.house.may_play(self.person["id"], house_room):
            return "not_allowed"
        if (self.house.bedroom(house_room) and room.id not in settings.night_rooms
                and at_night(self.house.minute(now), settings)):
            return "night"
        return None

    def _name(self, room_id: str | None) -> str | None:
        if room_id is None:
            return None
        room = next((r for r in self._mode.rooms() if r.id == room_id), None)
        return room.name if room else room_id

    async def _move(self, house_room: str, now: float) -> None:
        self._pending = None
        self._at = house_room
        room = self._music_room(house_room)
        why = self.refusal(room, house_room, now)
        self._refused = why is not None
        if why is not None:
            self._say({"code": why, "room": room.name if room else
                       self.house.room_name(house_room), "kept": self._name(self.home)})
            return
        if room.id not in self._mode.rooms_in:
            if not await self._bring(room):
                self._refused = True
                self._say({"code": "no_speaker", "room": room.name,
                           "kept": self._name(self.home)})
                return
            self._mine.add(room.id)
        self._drops.pop(room.id, None)
        old, self.home = self.home, room.id
        if old is not None and old != room.id:
            self._left = (old, now)
            if old in self._mine and old not in self.pinned:
                self._drops[old] = now + self.settings().overlap_seconds
        self.note = None
        if old != room.id:
            self.moves.append({"at": round(now), "who": self.person["name"],
                               "from": self._name(old), "to": room.name})
            log.info("music_follow_moved")
        self._mode.changed()

    def level_for(self, room: RoomSetting) -> int | None:
        """The level a followed room plays at: what it last played music at
        (else its start volume, else where it is), never above its cap."""
        settings = self.settings()
        cap = settings.caps.get(room.id)
        if cap is None:
            cap = room.normal_volume if room.normal_volume is not None else settings.default_cap
        level: Any = (self._volumes or {}).get(room.id)
        if level is None and isinstance(room.start_volume, int):
            level = room.start_volume
        if level is None:
            level = self._mode.room_volume(room)
        if not isinstance(level, int | float):
            level = cap
        return max(0, min(int(level), int(cap)))

    async def _bring(self, room: RoomSetting) -> bool:
        target = self.level_for(room)
        fade = self.settings().fade_seconds
        steps = FADE_STEPS if fade > 0 and self._mode.room_fades(room) else 0
        start = max(1, target // 4) if steps and target > 4 else target
        try:
            await self._mode.change_rooms(add=[room.id], by_follow=True,
                                          join_levels={room.id: start})
        except Exception as exc:  # noqa: BLE001 - the last room keeps playing
            log.info("music_follow_add_failed", error=str(exc))
            return False
        if room.id not in self._mode.rooms_in:
            return False
        if steps and start != target:
            await self._fade(room, start, target, fade, steps)
        return True

    async def _fade(self, room: RoomSetting, start: int, end: int, seconds: float,
                    steps: int) -> None:
        for step in range(1, steps + 1):
            await self.sleep(seconds / steps)
            if room.id not in self._mode.rooms_in:
                return
            with contextlib.suppress(Exception):
                await self._mode.set_room_volume(room, round(start + (end - start) * step / steps))

    async def _drop_due(self, now: float) -> None:
        for room_id, due in list(self._drops.items()):
            if now < due:
                continue
            del self._drops[room_id]
            await self._drop(room_id)

    async def _drop(self, room_id: str) -> bool:
        """A room following brought (or took over) leaves, faded out. Never a
        pinned room, and never the session's last room."""
        rooms_in = self._mode.rooms_in
        if room_id in self.pinned or room_id not in rooms_in or len(rooms_in) < 2:
            return False
        room = next((r for r in self._mode.rooms() if r.id == room_id), None)
        if room is None:
            return False
        self._remember(room)
        fade = self.settings().fade_seconds
        level = self._mode.room_volume(room)
        if fade > 0 and self._mode.room_fades(room) and isinstance(level, int | float) \
                and level > 4:
            await self._fade(room, int(level), max(1, int(level) // 4), fade, FADE_STEPS)
        with contextlib.suppress(Exception):
            await self._mode.change_rooms(remove=[room_id], by_follow=True)
        self._mine.discard(room_id)
        return True

    # --- away, or no reading ----------------------------------------------------------

    async def _gone(self, away: bool) -> None:
        rooms_in = self._mode.rooms_in
        others = [r for r in rooms_in if r not in self._mine]
        if others:
            # Other rooms are listening: only the followed room is let go.
            self._held = True
            self._lost_since = None
            self._at = None
            home, self.home = self.home, None
            if home is not None and home in self._mine and await self._drop(home):
                self._say({"code": "left", "room": self._name(home)})
            else:
                self._say(None)
            return
        self.paused = True
        self.back = False
        self.note = {"code": "paused_away" if away else "paused_lost"}
        with contextlib.suppress(Exception):
            await self._mode.transport("pause", by_follow=True)
        self._mode.record("follow_pause", {"reason": "away" if away else "no_reading"})
        self._mode.changed()

    # --- small things -----------------------------------------------------------------

    def _say(self, note: dict[str, Any] | None) -> None:
        if note != self.note:
            self.note = note
            self._mode.changed()

    def _remember(self, room: RoomSetting) -> None:
        level = self._mode.room_volume(room)
        if isinstance(level, int | float) and level > 0:
            if self._volumes is None:
                self._volumes = {}
            if self._volumes.get(room.id) != int(level):
                self._volumes[room.id] = int(level)
                self._mode.save_follow_volumes(self._volumes)

    def _remember_all(self) -> None:
        rooms_in = self._mode.rooms_in
        for room in self._mode.rooms():
            if room.id in rooms_in:
                self._remember(room)


def _current_task() -> asyncio.Task | None:
    try:
        return asyncio.current_task()
    except RuntimeError:
        return None
