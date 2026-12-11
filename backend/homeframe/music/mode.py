"""Music mode: one queue, any set of rooms, the same picture on every screen.

The contract is docs/MUSIC-MODE.md. This is the session behind it: which rooms
are in, who leads, what Music Assistant says is playing, and the reset that
puts the house back when it ends.

**Grouping.** Speaker rooms are one native group (`players/cmd/group_many`
under a leader), so they stay sample-synced; the queue is the leader's. A
TV-audio room (a Chromecast player that cannot join that group) is a
*follower*: this service plays the leader's current track on it, mirrors
pause/stop, and seeks it back when it drifts more than `tv_drift_seconds`.
Music Assistant's universal group was the other candidate and was rejected:
it sends every member its own stream and detaches synced members first, and a
member change on a player it holds is redirected to the group itself
(controllers/players/grouping_plan.py `set_members_group`), so the Sonos rooms
would stop being one native group. Why, in more words: docs/MUSIC-MODE.md.

**What it may touch.** Music Assistant players and queues, the rooms' TVs
(power, through the room's Harmony activity where one is configured, else the
box over ADB) and nothing else: no Home Assistant service outside `remote.*`
for TV power is reachable from here (mode_link.py).

**Pushes.** Music Assistant's events update a local picture; a single loop
turns that into at most `pushes_per_second` pushes, and only when something a
screen draws changed. The position moving on schedule is not a change:
screens extrapolate from `position` + `position_at`, on the server's clock
(`now`, in every state). The published position is one timeline per track:
a re-read of the speakers that lands within `POSITION_JUMP` of it is not a
new position, so every push carries the same anchor and no screen's bar
jumps (2026-11-26).

**The session's rooms are the truth; the speakers are reconciled to them.**
Music Assistant can re-form a group without a member it was never told about
(a speaker joined natively through Home Assistant because it holds the
speakers through two Sonos providers): adding two rooms dropped the living
room's soundbar while the session still said it was in (2026-11-26). After
every grouping change, on speaker events, after a restart and every
`RECONCILE_EVERY` seconds while a session is on, the actual group (Home
Assistant's Sonos `group_members` where it has the speaker, else Music
Assistant's) is read and repaired: a missing room joined again, a room that
is not in the session taken out, each repair backed off when refused.
`consistency` in the state says what is still off; a room is `playing` only
when it is actually in the group.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import time
from collections.abc import Callable
from typing import Any, Protocol
from urllib.parse import quote

from homeframe.core.logging import get_logger
from homeframe.music.client import MusicError
from homeframe.music.follow import Follow, volume_steps
from homeframe.music.guest import GuestQueue
from homeframe.music.mode_settings import ModeSettings, RoomSetting, SettingsStore

log = get_logger(__name__)

QUEUE_ITEMS_LIMIT = 200
# How many already-played items the queue window keeps before the current one.
QUEUE_ITEMS_BEFORE = 20
# The watchdog's tick: idle check, reconnect while active.
TICK_SECONDS = 15.0
# A follower is corrected at most this often (seconds), so a slow Cast start is
# not seeked again before it has had a chance to play.
CORRECT_EVERY = 15.0
# A position that moved this far from where the last push said it would be is
# pushed (a seek, a stall); anything closer is the speakers re-read, not news.
POSITION_JUMP = 1.5
# While a session is on, the speakers' grouping is checked this often (seconds).
RECONCILE_EVERY = 30.0
# A grouping change settles in the speakers before it is checked (seconds).
RECONCILE_SETTLE = 3.0
# A repair that did not take is tried again after these (seconds), then the last.
REPAIR_BACKOFF = (10.0, 30.0, 60.0, 120.0, 300.0)
# The session commands kept for the admin's log (GET /api/music/mode/log).
COMMAND_LOG_SIZE = 200
# A silent stream (see `_stream_stall`): how long a suspect has to last before
# it is confirmed (seconds), how long the confirmation waits before it reads the
# speakers again and restarts, how far past a track's end the leader may be,
# and how often a restart may happen at all, and per track.
STALL_GRACE = 10.0
STALL_CONFIRM = 3.0
STALL_PAST_END = 8.0
# Two readings of the leader's own position at least this far apart (seconds)
# that moved less than `FROZEN_MOVED` mean its position stopped.
FROZEN_APART = 3.0
FROZEN_MOVED = 1.0
# A stopped speaker is re-read every poll (5 s); a reading older than this
# means it is moving again (or nobody is asking).
FROZEN_FRESH = 12.0
RESTART_EVERY = 60.0
RESTARTS_PER_ITEM = 2
# After a grouping change (a room added or removed, a leader handing over, a
# TV room's stream started) the leader is watched this long (seconds) for a
# pause nobody asked for: on 2026-11-26 the Sonos group went to
# PAUSED_PLAYBACK at a Cast room's start, at a room's removal and at a handover
# while the session meant to play. Outside that window a pause is somebody's
# (the Sonos app, Home Assistant) and is left alone.
DISTURB_WINDOW = 60.0
# How long the leader may sit paused, unasked, in that window before it is played again.
LEADER_PAUSED_GRACE = 5.0
# A play after a pause is checked this long after (seconds): Music Assistant's
# Sonos S1 player can count the paused stream as finished and skip to the next
# item (`_guard_resume`).
RESUME_CHECK = 2.0
# How long a grouping waits for Music Assistant's group to form before joining
# the rest natively (seconds).
GROUP_WAIT = 3.0
# A TV this server slept is taken as off for this long, whatever its screen
# reading: screen_watch keeps a CEC "on" for ON_FRESH_S (180 s) after the set's
# last word, and the garage's said "on" for 70 s after an end had slept it, so
# the next session left that set on (2026-11-27).
SLEPT_TRUST = 300.0
# A soundbar whose set music mode woke is watched this long for the set taking
# it to its TV input (Sonos "TV autoplay": ~3-10 s after the set comes on).
SOUNDBAR_WATCH = 25.0


class ModeError(Exception):
    """A request music mode refuses: carries the contract's `{error, code}`."""

    def __init__(self, message: str, *, code: str = "bad_request", status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class HouseLink(Protocol):
    """Everything outside Music Assistant that music mode reaches (mode_link.py)."""

    def tv_screen(self, tv_id: str) -> bool | None: ...
    async def tv_power_on(self, tv_id: str) -> str | None: ...
    async def tv_power_off(self, tv_id: str) -> str | None: ...
    async def tv_send(self, tv_id: str, message: dict[str, Any]) -> bool: ...
    async def tv_broadcast(self, message: dict[str, Any]) -> None: ...
    def panels_send_all(self, message: dict[str, Any]) -> None: ...
    def panel_send(self, key: str, message: dict[str, Any]) -> None: ...
    async def discover(self, music: Any, settings: ModeSettings) -> dict[str, Any]: ...
    async def speaker_join(self, leader: str, members: list[str]) -> str | None: ...
    async def speaker_unjoin(self, player_id: str) -> str | None: ...
    def speaker_members(self, player_id: str) -> list[str] | None: ...
    async def watch_speakers(self, player_ids: list[str], on_change: Any) -> None: ...
    async def unwatch_speakers(self) -> None: ...


def _artists(media: dict) -> str:
    return ", ".join(a.get("name", "") for a in media.get("artists") or [] if a.get("name"))


def cover(image: Any, width: int) -> str | None:
    """A Music Assistant image as a screen can fetch it: through the server's
    cover shrinker (api/media.py `/api/media/cover`), which only fetches public
    addresses. An image only Music Assistant itself can serve is left out."""
    path = ""
    if isinstance(image, str):
        path = image
    elif isinstance(image, dict):
        path = str(image.get("path") or "")
    if not path.startswith(("http://", "https://")):
        return None
    return f"/api/media/cover?w={width}&url={quote(path, safe='')}"


def _item_image(item: dict) -> Any:
    if item.get("image"):
        return item["image"]
    media = item.get("media_item") or {}
    for image in (media.get("metadata") or {}).get("images") or []:
        return image
    album = media.get("album") or {}
    return album.get("image")


def queue_item(item: dict, width: int = 256) -> dict[str, Any]:
    media = item.get("media_item") or {}
    duration = item.get("duration") or media.get("duration")
    return {
        "id": str(item.get("queue_item_id") or ""),
        "uri": str(media.get("uri") or ""),
        "title": str(media.get("name") or item.get("name") or ""),
        "artist": _artists(media),
        "album": str((media.get("album") or {}).get("name") or ""),
        "image": cover(_item_image(item), width),
        "duration": float(duration) if duration else None,
    }


def summarise(args: dict[str, Any]) -> dict[str, Any]:
    """A command's arguments as the log keeps them: no empty ones, long
    strings and lists cut short."""
    out: dict[str, Any] = {}
    for key, value in args.items():
        if value is None or value == []:
            continue
        if isinstance(value, str) and len(value) > 120:
            value = value[:117] + "..."
        elif isinstance(value, list | tuple):
            value = [str(v)[:64] for v in value[:16]]
        out[key] = value
    return out


def scaled_volumes(levels: dict[str, int], target: int,
                   balance: dict[str, float]) -> tuple[dict[str, int], dict[str, float]]:
    """Every room moved to `target` for the loudest, keeping their balance.

    The balance (each room over the loudest) is remembered while the level is
    above zero, so pulling the global level to 0 and back restores the rooms'
    mix instead of flattening it."""
    loudest = max(levels.values(), default=0)
    if loudest > 0:
        balance = {room: level / loudest for room, level in levels.items()}
    out = {}
    for room in levels:
        ratio = balance.get(room, 1.0)
        out[room] = max(0, min(100, round(target * ratio)))
    return out, balance


class MusicMode:
    def __init__(self, music: Any, settings: SettingsStore, link: HouseLink, *,
                 settle: float = 1.0, reconcile_settle: float = RECONCILE_SETTLE,
                 stall_confirm: float = STALL_CONFIRM,
                 resume_check: float = RESUME_CHECK) -> None:
        self._music = music
        self._stall_confirm = stall_confirm
        self._resume_check = resume_check
        # Every session command, newest last: who sent what (`record`).
        self._commands: collections.deque[dict[str, Any]] = collections.deque(
            maxlen=COMMAND_LOG_SIZE)
        self._settings = settings
        self._link = link
        self._settle = settle  # a follower's start, before it is seeked in step
        self._reconcile_settle = reconcile_settle
        self._reconcile_lock = asyncio.Lock()
        self._reconcile_task: asyncio.Task | None = None
        self._lock = asyncio.Lock()  # one session change at a time
        self._mirror_lock = asyncio.Lock()
        # "Follow me" (music/follow.py): off until a screen turns it on for a
        # session; its house (presence, sleep, profiles) is bound by mode_link.py.
        self.follow = Follow(self)
        # A live source (music/screen_sound.py: a wall screen's own sound,
        # one stream to the session's leader). None unless that feature is on
        # and somebody started one. `screen_sound_view` is what the screens
        # are told about it (None: the household has it off).
        self._live: dict[str, Any] | None = None
        self.on_live_end: Callable[[], None] | None = None
        self.screen_sound_view: Callable[[], dict[str, Any] | None] = lambda: None
        self._reset_state()
        self._players: dict[str, dict] = {}
        self._discovered_rooms: list[RoomSetting] | None = None
        self._dirty = asyncio.Event()
        self._runner: asyncio.Task | None = None
        self._ticker: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._tv_opening: asyncio.Task | None = None
        self._tv_closing: asyncio.Task | None = None
        self._soundbar_watch = SOUNDBAR_WATCH
        self._soundbar_poll = 0.5
        # TVs this server put to sleep, and when: their screen reading lags.
        self._slept: dict[str, float] = {}
        self._last_signature: Any = None
        self._last_position: tuple[float, float, bool] | None = None
        self._last_push = 0.0
        # The songs guests added ("queue only", #67, music/guest.py), and
        # whether the queue says who added each (the admin's choice).
        self.guests = GuestQueue()
        self.guest_badges: Callable[[], bool] = lambda: False
        if hasattr(music, "listen"):
            music.listen(self._on_event)
        if hasattr(music, "on_connect"):
            music.on_connect(self._on_connect)

    def _reset_state(self) -> None:
        self.follow.clear()
        self._active = False
        self._rooms_in: list[str] = []
        self._leader: str | None = None
        self._snap: dict[str, dict[str, Any]] = {}
        self._started_at: float | None = None
        self._touched = time.time()
        self._idle_since: float | None = None
        self._queue: dict | None = None
        self._items: list[dict] = []
        self._items_offset = 0
        self._followers: dict[str, dict[str, Any]] = {}
        # Speakers joined through Home Assistant because Music Assistant refused: player -> leader.
        # Saved with the session: a restart must still undo them.
        self._native: dict[str, str] = {}
        self._balance: dict[str, float] = {}
        # The published position: one timeline per track (see `_timeline`).
        self._anchor: dict[str, Any] | None = None
        # The reconciler: when it last looked, and each repair's failures and next try.
        self._last_reconcile: float | None = None
        self._repairs: dict[str, dict[str, float]] = {}
        # The silent-stream watch: the current suspect, the restart in flight,
        # when the last restart was and how many each track has had.
        self._suspect: dict[str, Any] | None = None
        # The leader's last position reading, and since when it has not moved.
        self._reading: dict[str, Any] | None = None
        self._restarting = False
        self._last_restart = 0.0
        self._restarts: dict[str, int] = {}
        self._watch_later: asyncio.Task | None = None
        # What the session means to do (play or not), by its own commands; and
        # until when a grouping change may have knocked the leader (`DISTURB_WINDOW`).
        self._intent_playing = False
        self._disturbed_until = 0.0
        # Bumped by every command that moves the queue on purpose (next, play_index, ...):
        # a skip after a resume that Homeframe asked for is not Music Assistant's.
        self._moves = 0

    @property
    def music(self) -> Any:
        """The Music Assistant client the session talks through."""
        return self._music

    @property
    def queue_id(self) -> str | None:
        """The session's queue (its leader's), while it runs."""
        return self._leader if self._active else None

    def need_active(self) -> None:
        self._need_active()

    # --- what following reaches (music/follow.py) ------------------------------

    @property
    def active(self) -> bool:
        return self._active

    @property
    def rooms_in(self) -> list[str]:
        return list(self._rooms_in) if self._active else []

    def changed(self) -> None:
        self._mark()

    # --- a live source (music/screen_sound.py) ---------------------------------

    @property
    def live(self) -> dict[str, Any] | None:
        return self._live

    def set_live(self, live: dict[str, Any] | None) -> None:
        """The session's sound is a live stream (`uri`, the `token` in it,
        its `name`): one play on the leader, every other room joined to it.
        None: no longer (nobody is told through `on_live_end`)."""
        self._live = dict(live) if live else None
        self._mark()

    def _end_live(self) -> None:
        """The live source is over (the session ended, or something else was
        played): whoever serves it is told to stop."""
        if self._live is None:
            return
        self._live = None
        if self.on_live_end is not None:
            with contextlib.suppress(Exception):
                self.on_live_end()

    def _is_live(self, uri: Any) -> bool:
        token = (self._live or {}).get("token")
        return bool(token) and token in str(uri or "")

    def _live_item(self, item: dict[str, Any]) -> dict[str, Any]:
        """The live stream as a screen is told of it: its name, and never
        its address (which carries the stream's token)."""
        live = self._live or {}
        return {**item, "uri": f"screen-sound:{live.get('screen', '')}",
                "title": str(live.get("name") or ""), "artist": "", "album": "",
                "image": None, "duration": None, "live": True}

    def room_available(self, room: RoomSetting) -> bool:
        return self._available(room)

    def room_busy(self, room: RoomSetting) -> bool:
        """A speaker outside the session that is playing, or held in somebody
        else's group: taking it would stop what plays there."""
        if room.id in self._rooms_in:
            return False
        return self._state_of(room.player_id) == "playing" or self._synced(room.player_id)

    def room_volume(self, room: RoomSetting) -> Any:
        return (self._players.get(room.player_id) or {}).get("volume_level")

    def room_fades(self, room: RoomSetting) -> bool:
        return volume_steps(self._players.get(room.player_id))

    async def set_room_volume(self, room: RoomSetting, level: int) -> None:
        await self._set_volume(room.player_id, level)
        self._mark()

    def load_follow_volumes(self) -> dict[str, int]:
        try:
            return self._settings.load_volumes()
        except Exception:  # noqa: BLE001 - nothing remembered is not an error
            return {}

    def save_follow_volumes(self, rooms: dict[str, int]) -> None:
        try:
            self._settings.save_volumes(rooms)
        except Exception:  # noqa: BLE001 - a disk hiccup must not stop the music
            log.exception("music_mode_follow_volumes_save_failed")

    @property
    def started_at(self) -> float | None:
        return self._started_at if self._active else None

    @property
    def playing(self) -> bool:
        """The session's queue is playing, by Music Assistant's last word."""
        return self._active and (self._queue or {}).get("state") == "playing"

    def load_follow_kept(self) -> dict[str, Any]:
        try:
            return self._settings.load_follow()
        except Exception:  # noqa: BLE001 - nothing kept is not an error
            return {}

    def save_follow_kept(self, kept: dict[str, Any] | None) -> None:
        try:
            self._settings.save_follow(kept)
        except Exception:  # noqa: BLE001 - a disk hiccup must not stop the music
            log.exception("music_mode_follow_save_failed")

    async def _resumed(self) -> None:
        """After a restart: read the speakers, then go on following whoever
        was being followed if that still makes sense (music/follow.py)."""
        await self._resync(reconcile=True)
        try:
            self.follow.restore()
        except Exception:  # noqa: BLE001 - the session itself is picked up regardless
            log.exception("music_mode_follow_restore_failed")

    async def follow_set(self, on: bool, person: str | None = None,
                         by: str = "") -> dict[str, Any]:
        """Turn "Follow <name>" on or off for this session."""
        if on:
            await self._ensure_rooms()
            self.touch()
            self.follow.start(person, by)
        else:
            self.follow.stop()
        await self.push(force=True)
        return self.state()

    async def follow_resume(self) -> dict[str, Any]:
        self.touch()
        await self.follow.resume()
        await self.push(force=True)
        return self.state()

    async def refresh_queue(self) -> None:
        """Read the queue again now (a guest's song, to say who added it)."""
        await self._refresh_queue()

    # --- registry ---------------------------------------------------------------

    @property
    def settings(self) -> ModeSettings:
        return self._settings.get()

    def rooms(self) -> list[RoomSetting]:
        configured = self.settings.rooms
        if configured is not None:
            return configured
        return self._discovered_rooms or []

    def _room(self, room_id: str) -> RoomSetting:
        for room in self.rooms():
            if room.id == room_id:
                return room
        raise ModeError(f"No music room {room_id!r}", code="unknown_room")

    def _by_player(self, player_id: str) -> RoomSetting | None:
        return next((r for r in self.rooms() if r.player_id == player_id), None)

    async def discover(self) -> dict[str, Any]:
        found = await self._link.discover(self._music, self.settings)
        self._discovered_rooms = [RoomSetting.model_validate(r) for r in found.get("rooms", [])]
        return found

    async def _ensure_rooms(self) -> None:
        if self.settings.rooms is None and self._discovered_rooms is None:
            with contextlib.suppress(Exception):
                await self.discover()

    def settings_changed(self) -> None:
        """Admin saved: the new registry and knobs apply from the next call."""
        self._mark()

    # --- Music Assistant --------------------------------------------------------

    async def _cmd(self, command: str, args: dict | None = None) -> Any:
        return await self._music.command(command, args or {})

    async def _soft(self, command: str, args: dict | None = None) -> Any:
        """A command whose failure is logged, not raised: a reset must go on to
        the next room when one speaker does not answer."""
        try:
            return await self._cmd(command, args)
        except MusicError as exc:
            log.warning("music_mode_command_failed", command=command, error=str(exc))
            return None

    async def _refresh(self) -> None:
        players = await self._cmd("players/all") or []
        self._players = {p["player_id"]: p for p in players
                         if isinstance(p, dict) and p.get("player_id")}
        if self._active and self._leader in self._players:
            self._read_position(self._players[self._leader])
        await self._refresh_queue()

    async def _refresh_queue(self) -> None:
        if not self._leader:
            self._queue, self._items = None, []
            return
        queue = await self._soft("player_queues/get", {"queue_id": self._leader})
        self._queue = queue if isinstance(queue, dict) else None
        await self._refresh_items()

    async def _refresh_items(self) -> None:
        if not self._leader:
            return
        # A window around the current track, not the whole queue: a playlist
        # of thousands is not sent to every screen on every change.
        current = (self._queue or {}).get("current_index")
        offset = max(0, int(current) - QUEUE_ITEMS_BEFORE) if isinstance(current, int) else 0
        items = await self._soft("player_queues/items", {
            "queue_id": self._leader, "limit": QUEUE_ITEMS_LIMIT, "offset": offset,
        })
        self._items = [i for i in items or [] if isinstance(i, dict)]
        self._items_offset = offset
        self._mark()

    def _available(self, room: RoomSetting) -> bool:
        player = self._players.get(room.player_id)
        return bool(player) and bool(player.get("available", True)) \
            and player.get("enabled", True) is not False

    # --- events -----------------------------------------------------------------

    def _on_event(self, message: dict) -> None:
        event = message.get("event")
        object_id = message.get("object_id")
        data = message.get("data")
        if event in ("player_updated", "player_added") and isinstance(data, dict):
            player_id = data.get("player_id") or object_id
            if player_id:
                before = (self._players.get(player_id) or {}).get("group_members")
                self._players[player_id] = data
                if self._active and player_id == self._leader:
                    self._read_position(data)
                if (self._active and data.get("group_members") != before
                        and (player_id == self._leader or self._by_player(player_id) is not None)):
                    self._schedule_reconcile("music_assistant_event")
                if player_id in self._followers:
                    self._schedule_mirror()
                # Outside a session nobody is drawing music mode: a volume
                # change on a speaker is not worth a push to every screen.
                if self._active and self._by_player(player_id) is not None:
                    self._mark()
        elif event == "player_removed" and object_id:
            self._players.pop(object_id, None)
            if self._active:
                self._mark()
        elif object_id and object_id == self._leader:
            if event in ("queue_updated", "queue_items_updated") and isinstance(data, dict):
                before = self._current_id()
                self._queue = data
                if event == "queue_items_updated" or self._current_id() != before:
                    self._spawn(self._refresh_items())
                self._schedule_mirror()
                self._mark()
                self.watch_stream()
            elif event == "queue_time_updated" and self._queue is not None:
                with contextlib.suppress(TypeError, ValueError):
                    self._queue["elapsed_time"] = float(data)
                    self._queue["elapsed_time_last_updated"] = time.time()
                    self._mark()
                self.watch_stream()

    def _on_connect(self) -> None:
        """Back on Music Assistant (a restart, a dropped socket): the events in
        between are gone, so the picture is read again."""
        if self._active:
            self._spawn(self._resync())

    async def _resync(self, *, reconcile: bool = False) -> None:
        try:
            await self._refresh()
        except MusicError as exc:
            log.info("music_mode_resync_failed", error=str(exc))
        self._schedule_mirror()
        self._mark()
        if reconcile:
            # Picked up after a restart: what the speakers do is what was meant.
            self._intent_playing = (self._queue or {}).get("state") == "playing"
            await self._watch()
            with contextlib.suppress(Exception):
                await self.reconcile("resume")

    def _spawn(self, coro) -> bool:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return False
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True

    def _current_id(self) -> str | None:
        item = (self._queue or {}).get("current_item") or {}
        return item.get("queue_item_id")

    # --- state ------------------------------------------------------------------

    def _leader_position(self, now: float | None = None) -> float:
        queue = self._queue or {}
        position = float(queue.get("elapsed_time") or 0)
        if queue.get("state") == "playing":
            at = float(queue.get("elapsed_time_last_updated") or time.time())
            position += max(0.0, (now or time.time()) - at)
        return position

    def _timeline(self, queue: dict, now: float) -> dict[str, Any]:
        """The position every screen draws from: kept as one anchor per track
        while Music Assistant's re-reads land within `POSITION_JUMP` of it.
        Each re-read (whole seconds from Sonos, stamped when heard) is a little
        off; published as is, every push moved every bar (2026-11-26)."""
        item = (queue.get("current_item") or {}).get("queue_item_id")
        playing = queue.get("state") == "playing"
        position = float(queue.get("elapsed_time") or 0)
        at = float(queue.get("elapsed_time_last_updated") or now)
        anchor = self._anchor
        if anchor is not None and anchor["item"] == item and anchor["playing"] == playing:
            if playing:
                theirs = position + max(0.0, now - at)
                ours = anchor["position"] + max(0.0, now - anchor["at"])
                if abs(theirs - ours) <= POSITION_JUMP:
                    return anchor
            elif abs(position - anchor["position"]) < 0.05:
                return anchor
        self._anchor = {"item": item, "playing": playing, "position": position, "at": at}
        return self._anchor

    def _membership(self) -> dict[str, Any]:
        """The speaker group as it is, against the session's rooms.

        `actual` is Home Assistant's Sonos `group_members` for the leader where
        it has that speaker (the speakers' own word, and the only one that sees
        a native join), else Music Assistant's. None when no speaker leads."""
        empty = {"desired": [], "actual": None, "source": None,
                 "missing": [], "extra": [], "foreign": []}
        leader = self._leader
        leader_room = self._by_player(leader or "")
        if not self._active or not leader or leader_room is None or leader_room.audio != "speaker":
            return empty
        desired = self._speakers_in()
        if leader not in desired:
            desired = [leader, *desired]
        actual: list[str] | None = None
        source = None
        reader = getattr(self._link, "speaker_members", None)
        if reader is not None:
            try:
                seen = reader(leader)
            except Exception:  # noqa: BLE001 - no Home Assistant reading: Music Assistant's
                seen = None
            if seen:
                actual, source = list(seen), "home_assistant"
        if actual is None:
            members = (self._players.get(leader) or {}).get("group_members")
            actual = list(members) if isinstance(members, list) and members else [leader]
            source = "music_assistant"
        have = set(actual) | {leader}
        registry = {room.player_id for room in self.rooms()}
        return {
            "desired": desired, "actual": sorted(have), "source": source,
            "missing": [p for p in desired if p not in have],
            "extra": sorted(p for p in have if p in registry and p not in desired),
            "foreign": sorted(p for p in have if p not in registry),
        }

    def consistency(self, membership: dict[str, Any] | None = None) -> dict[str, Any]:
        """What the session says against what the speakers do: `ok` and each
        room that is off (`missing`: in the session, not in the group;
        `extra`: in the group, not in the session; `foreign`: in the group and
        no music room at all)."""
        m = membership or self._membership()
        drift = []
        for kind in ("missing", "extra", "foreign"):
            for player in m[kind]:
                room = self._by_player(player)
                entry: dict[str, Any] = {"kind": kind, "room": room.id if room else None,
                                         "player": player}
                repair = self._repairs.get(player)
                if repair:
                    entry["failed"] = int(repair["fails"])
                    entry["retry_at"] = round(repair["next"], 3)
                drift.append(entry)
        return {"ok": not drift, "drift": drift, "source": m["source"],
                "checked_at": round(self._last_reconcile, 3) if self._last_reconcile else None}

    def _all_muted(self) -> bool:
        """Every room in the session muted (none in it: not muted): `all_muted`."""
        inside = [r for r in self.rooms() if self._active and r.id in self._rooms_in]
        return bool(inside) and all(
            bool((self._players.get(r.player_id) or {}).get("volume_muted")) for r in inside)

    def state(self) -> dict[str, Any]:
        now = time.time()
        rooms = []
        levels = []
        membership = self._membership()
        grouped = set(membership["actual"] or [])
        session_playing = (self._queue or {}).get("state") == "playing"
        for room in self.rooms():
            player = self._players.get(room.player_id) or {}
            inside = self._active and room.id in self._rooms_in
            volume = player.get("volume_level")
            their_state = player.get("playback_state") or player.get("state")
            if inside and room.audio == "speaker" and membership["actual"] is not None:
                # In the group that plays the session, not merely "playing"
                # something: a soundbar dropped from the group and still on its
                # own stream (or the TV) is not playing the session.
                playing = session_playing and room.player_id in grouped
            else:
                playing = inside and their_state == "playing"
            rooms.append({
                "id": room.id, "name": room.name, "in": inside,
                "available": self._available(room), "audio": room.audio, "tv": room.tv,
                "volume": volume, "muted": bool(player.get("volume_muted")),
                "playing": playing,
            })
            if inside and isinstance(volume, int | float):
                levels.append(int(volume))
        queue = self._queue if self._active else None
        now_playing = None
        if queue and queue.get("current_item"):
            item = queue_item(queue["current_item"], 1024)
            if (self._is_live(item["uri"]) or self._is_live(item["title"])):
                item = self._live_item(item)
            timeline = self._timeline(queue, now)
            now_playing = {
                "state": queue.get("state") or "idle",
                "uri": item["uri"], "title": item["title"], "artist": item["artist"],
                "album": item["album"], "image": item["image"],
                "duration": item["duration"],
                "position": round(timeline["position"], 3),
                "position_at": round(timeline["at"], 3),
                **({"live": True} if item.get("live") else {}),
            }
        return {
            "active": self._active,
            "rooms": rooms,
            "volume": max(levels, default=0),
            # Every room in the session muted (none in it: not muted). Screens
            # say so plainly and offer one "Unmute all".
            "all_muted": self._all_muted(),
            "now_playing": now_playing,
            "queue": self._queue_view(queue),
            "shuffle": bool((queue or {}).get("shuffle_enabled")),
            "repeat": str((queue or {}).get("repeat_mode") or "off"),
            "started_at": self._started_at if self._active else None,
            "consistency": self.consistency(membership),
            # "Follow me": None while the household switch is off (music/follow.py).
            "follow": self.follow.view(),
            # A wall screen's sound as a source: None while the household
            # switch is off (music/screen_sound.py).
            "screen_sound": self._screen_sound(),
            "updated_at": round(now, 3),
            # The server's clock as this was sent: screens draw the position on it.
            "now": round(now, 3),
        }

    def _screen_sound(self) -> dict[str, Any] | None:
        try:
            return self.screen_sound_view()
        except Exception:  # noqa: BLE001 - the session's state never fails over it
            return None

    def _queue_view(self, queue: dict | None) -> dict[str, Any]:
        """`items` is a window of the queue; `index` is the current track's
        position *within items* (None when it is not in the window), `offset`
        where the window starts in the whole queue, `total` the queue's length."""
        if not queue:
            return {"index": None, "items": [], "offset": 0, "total": 0}
        current = queue.get("current_index")
        index = None
        if isinstance(current, int):
            index = current - self._items_offset
            if not 0 <= index < len(self._items):
                index = None
        items = [queue_item(i, 128) for i in self._items]
        if self._live is not None:
            items = [
                self._live_item(i) if self._is_live(i["uri"]) or self._is_live(i["title"]) else i
                for i in items]
        if self.guest_badges():
            # "Added by" for the hosts (#67): the songs guests added.
            for item in items:
                who = self.guests.who_added(item["id"])
                if who:
                    item["added_by"] = who
        return {
            "index": index,
            "items": items,
            "offset": self._items_offset,
            "total": int(queue.get("items") or len(self._items)),
        }

    # --- pushes -----------------------------------------------------------------

    def _mark(self) -> None:
        self._dirty.set()
        if self._runner is None or self._runner.done():
            try:
                self._runner = asyncio.get_running_loop().create_task(self._push_loop())
            except RuntimeError:
                self._runner = None

    def _changed(self, state: dict[str, Any]) -> bool:
        playing = state["now_playing"]
        signature = {k: v for k, v in state.items() if k not in ("updated_at", "now")}
        signature["consistency"] = {k: v for k, v in state["consistency"].items()
                                    if k != "checked_at"}
        if playing:
            signature["now_playing"] = {k: v for k, v in playing.items()
                                        if k not in ("position", "position_at")}
        jumped = False
        if playing:
            position = playing["position"] + (
                max(0.0, state["updated_at"] - playing["position_at"])
                if playing["state"] == "playing" else 0.0
            )
            if self._last_position is not None:
                was, at, moving = self._last_position
                expected = was + ((state["updated_at"] - at) if moving else 0.0)
                jumped = abs(position - expected) > POSITION_JUMP
            current = (position, state["updated_at"], playing["state"] == "playing")
        else:
            current = None
        if signature == self._last_signature and not jumped:
            return False
        self._last_signature = signature
        self._last_position = current
        return True

    async def _push_loop(self) -> None:
        while True:
            await self._dirty.wait()
            self._dirty.clear()
            interval = 1.0 / self.settings.pushes_per_second
            wait = self._last_push + interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
                self._dirty.clear()
            await self.push()

    async def push(self, *, force: bool = False) -> dict[str, Any]:
        state = self.state()
        if not self._changed(state) and not force:
            return state
        self._last_push = time.monotonic()
        message = {"type": "music_mode", "state": state}
        try:
            self._link.panels_send_all(message)
        except Exception:  # noqa: BLE001 - a push never breaks the session
            log.exception("music_mode_panel_push_failed")
        try:
            await self._link.tv_broadcast(message)
        except Exception:  # noqa: BLE001
            log.exception("music_mode_tv_push_failed")
        return state

    def resend(self, key: str) -> None:
        """The current state to one screen that just connected, while a session
        is on. Not otherwise: every screen in the house connects, and "off" is
        what a screen assumes (and can GET) without a frame on every connect."""
        if not self._active:
            return
        with contextlib.suppress(Exception):
            self._link.panel_send(key, {"type": "music_mode", "state": self.state()})

    async def resend_tv(self, tv_id: str) -> None:
        if not self._active:
            return
        await self._link.tv_send(tv_id, {"type": "music_mode", "state": self.state()})
        room = next((r for r in self.rooms() if r.tv == tv_id and r.id in self._rooms_in), None)
        if room is not None and self._shows_tv(room) \
                and not (self._snap.get(room.id) or {}).get("tv_untouched"):
            await self._link.tv_send(tv_id, {"type": "music_mode_open"})

    # --- lifecycle --------------------------------------------------------------

    def resume(self) -> None:
        """A session that was running when the server stopped is picked up
        again, so its reset still restores the house."""
        record = self._settings.load_session()
        if record.get("active"):
            self._active = True
            self._rooms_in = list(dict.fromkeys(
                r for r in record.get("rooms_in") or [] if isinstance(r, str)))
            self._leader = record.get("leader")
            self._snap = dict(record.get("snap") or {})
            self._started_at = record.get("started_at")
            self._followers = {p: {"item": None, "corrected": 0.0}
                               for p in record.get("followers") or []}
            self._native = {str(k): str(v) for k, v in (record.get("native") or {}).items()}
            self._touched = time.time()
            self._start_ticker()
            self._spawn(self._resumed())
            log.info("music_mode_resumed", rooms=self._rooms_in)

    async def stop(self) -> None:
        for task in (self._runner, self._ticker, self._reconcile_task, self._watch_later,
                     self._tv_opening, self._tv_closing, *self._tasks):
            if task is not None:
                task.cancel()
        self._runner = self._ticker = None
        self.follow.shutting_down()
        self.follow.clear()

    def _save(self) -> None:
        try:
            self._settings.save_session({
                "active": self._active, "rooms_in": self._rooms_in, "leader": self._leader,
                "snap": self._snap, "started_at": self._started_at,
                "followers": list(self._followers), "native": self._native,
            })
        except Exception:  # noqa: BLE001 - a disk hiccup must not stop the music
            log.exception("music_mode_session_save_failed")

    def _start_ticker(self) -> None:
        if self._ticker is None or self._ticker.done():
            try:
                self._ticker = asyncio.get_running_loop().create_task(self._tick_loop())
            except RuntimeError:
                self._ticker = None

    async def _tick_loop(self) -> None:
        while self._active:
            await asyncio.sleep(TICK_SECONDS)
            with contextlib.suppress(Exception):
                await self.tick()

    async def tick(self, now: float | None = None) -> None:
        """Idle auto-end, and reconnecting to Music Assistant while active."""
        if not self._active:
            return
        now = now or time.time()
        if not getattr(self._music, "connected", True):
            # Reconnects; `_on_connect` re-reads the picture.
            await self._soft("players/all")
        if self._last_reconcile is None or now - self._last_reconcile >= RECONCILE_EVERY:
            with contextlib.suppress(Exception):
                await self.reconcile("periodic", now=now)
        self.watch_stream(now)
        # A TV room that dropped out (idle on the leader's track) is only noticed
        # by its own events; the tick looks again.
        self._schedule_mirror()
        playing = (self._queue or {}).get("state") == "playing"
        if playing:
            self._idle_since = None
            return
        if self._idle_since is None:
            self._idle_since = now
        minutes = self.settings.idle_minutes
        if minutes <= 0:
            return
        limit = minutes * 60
        if now - self._idle_since >= limit and now - self._touched >= limit:
            log.info("music_mode_idle_end", minutes=minutes)
            await self.end()

    def touch(self) -> None:
        self._touched = time.time()

    # --- the command log --------------------------------------------------------

    def record(self, action: str, args: dict[str, Any] | None = None,
               who: dict[str, Any] | None = None, *, error: str | None = None) -> dict[str, Any]:
        """One session command, kept (the last `COMMAND_LOG_SIZE`) and logged as
        `music_mode_command`: what, with which arguments, from whom (a panel, a
        TV, a person, Home Assistant's token, or music mode itself). Every room
        went silent once and nothing said who muted them (2026-11-26)."""
        entry: dict[str, Any] = {
            "at": round(time.time(), 3), "action": action,
            "args": summarise(args or {}), "who": who or {"kind": "music_mode"},
        }
        if error is not None:
            entry["error"] = error
        self._commands.append(entry)
        log.info("music_mode_command", action=action, args=entry["args"],
                 who=entry["who"], error=error)
        return entry

    def commands(self) -> list[dict[str, Any]]:
        """The command log, newest first."""
        return list(reversed(self._commands))

    # --- the session ------------------------------------------------------------

    def _pick_leader(self, player_ids: list[str]) -> str | None:
        if not player_ids:
            return None
        order = {room_id: i for i, room_id in enumerate(self.settings.leader_order)}
        registry = {room.player_id: i for i, room in enumerate(self.rooms())}

        def rank(player_id: str) -> tuple[int, int]:
            room = self._by_player(player_id)
            return (order.get(room.id, len(order)) if room else len(order),
                    registry.get(player_id, 999))

        return min(player_ids, key=rank)

    def _shows_tv(self, room: RoomSetting) -> bool:
        return bool(room.tv) and (room.audio == "tv" or self.settings.tv_in_speaker_rooms)

    def _speakers_in(self) -> list[str]:
        out = []
        for room_id in self._rooms_in:
            room = next((r for r in self.rooms() if r.id == room_id), None)
            if room is not None and room.audio == "speaker" and self._available(room):
                out.append(room.player_id)
        return out

    def _resolve(self, rooms: list[str] | str) -> list[RoomSetting]:
        if rooms == "all":
            return [room for room in self.rooms() if room.everywhere]
        if not isinstance(rooms, list):
            raise ModeError("rooms must be a list of room ids or \"all\"")
        return [self._room(room_id) for room_id in rooms]

    async def _snapshot(self, room: RoomSetting) -> None:
        if room.id in self._snap:
            return
        player = self._players.get(room.player_id) or {}
        tv_on = self._link.tv_screen(room.tv) if room.tv else None
        if room.tv and time.time() - self._slept.get(room.tv, 0.0) < SLEPT_TRUST:
            # Put to sleep by the last end moments ago: the screen reading still
            # said "on" when a new session started 9 s later, so that session
            # left the bedroom's set on after it (2026-11-27).
            tv_on = False
        self._snap[room.id] = {
            "volume": player.get("volume_level"),
            "muted": player.get("volume_muted"),
            "tv_on": tv_on,
            "woke": False,
        }

    async def _open_tv(self, room: RoomSetting) -> None:
        if not self._shows_tv(room):
            return
        snap = self._snap.get(room.id) or {}
        if room.wake_tv and snap.get("tv_on") is not True:
            problem = await self._link.tv_power_on(room.tv)
            if problem is None:
                snap["woke"] = True
                if room.audio == "speaker" and self._has_tv_input(room.player_id):
                    self._spawn(self._keep_soundbar(room))
            else:
                log.info("music_mode_tv_wake_failed", room=room.id, error=problem)
        await self._link.tv_send(room.tv, {"type": "music_mode_open"})

    def _has_tv_input(self, player_id: str) -> bool:
        reader = getattr(self._link, "speaker_has_tv_input", None)
        if reader is None:
            return False
        try:
            return bool(reader(player_id))
        except Exception:  # noqa: BLE001 - no reading: not a soundbar we know of
            return False

    async def _keep_soundbar(self, room: RoomSetting) -> None:
        """A soundbar's set, woken by music mode, takes it to its TV input a few
        seconds later (Sonos TV autoplay): the living room alone went silent
        for good, as a member it left the group for ~8 s until the reconciler
        saw it (2026-11-27). Watch it for that switch and give the music back
        at once: the leader's item again at its position, a member joined again."""
        reader = getattr(self._link, "speaker_source", None)
        if reader is None:
            return
        deadline = time.monotonic() + self._soundbar_watch
        while time.monotonic() < deadline:
            await asyncio.sleep(self._soundbar_poll)
            if not self._active or room.id not in self._rooms_in:
                return
            try:
                source = reader(room.player_id)
            except Exception as exc:  # noqa: BLE001 - no reading this time
                log.debug("music_mode_soundbar_unread", room=room.id, error=str(exc))
                source = None
            if source != "TV":
                continue
            async with self._lock:
                if not self._active or room.id not in self._rooms_in:
                    return
                if room.player_id == self._leader:
                    with contextlib.suppress(MusicError):
                        await self._refresh_queue()
                    queue = self._queue or {}
                    item = (queue.get("current_item") or {}).get("queue_item_id")
                    if item and self._intent_playing:
                        await self._soft("player_queues/play_index", {
                            "queue_id": room.player_id, "index": item,
                            "seek_position": int(float(queue.get("elapsed_time") or 0)),
                        })
                else:
                    await self._group(self._leader, [room.player_id])
            log.info("music_mode_soundbar_back", room=room.id,
                     leader=room.player_id == self._leader)
            self.record("soundbar_back", {"room": room.id})
            return

    async def _close_tv(self, room: RoomSetting, snap: dict | None = None) -> None:
        if not room.tv or not self._shows_tv(room):
            return
        snap = snap if snap is not None else (self._snap.get(room.id) or {})
        if snap.get("tv_untouched"):
            return  # a room following brought: its TV was never music mode's
        # Off if it was off, or if nothing knew (None: the bedroom's CEC reading
        # before the TV has spoken) and music mode had to wake it: a None is not
        # "on", and the TV it woke must not be left on.
        was_on = snap.get("tv_on")
        restore = "off" if was_on is False or (was_on is None and snap.get("woke")) else "home"
        # A TV music mode woke is put back to sleep by the server alone: the TV
        # told "off" as well runs its own TV-off, and with a remote whose power
        # is one toggle (a Sofabaton/Harmony activity) the second press turned
        # the living room's TV back on (2026-11-27). So the TV hears "home".
        server_off = restore == "off" and bool(snap.get("woke"))
        await self._link.tv_send(room.tv, {"type": "music_mode_close",
                                           "restore": "home" if server_off else restore})
        if server_off:
            problem = await self._link.tv_power_off(room.tv)
            if problem is not None:
                log.info("music_mode_tv_off_failed", room=room.id, error=problem)
            else:
                self._slept[room.tv] = time.time()

    async def _start_volume(self, room: RoomSetting) -> None:
        if isinstance(room.start_volume, int):
            await self._set_volume(room.player_id, room.start_volume)

    async def _join_unmuted(self, room: RoomSetting) -> None:
        """A room joining a session is heard: its speaker unmuted if it was muted
        before, and left unmuted when it leaves (the mute was a leftover).
        The bedroom joined muted, left so by an earlier test, and played
        silently while every screen showed it playing (2026-11-28). A room
        muted from music mode itself stays muted: that is a choice made in
        this session, not a leftover."""
        player = self._players.get(room.player_id) or {}
        if room.audio != "speaker" or not player.get("volume_muted"):
            return
        await self._soft("players/cmd/volume_mute", {"player_id": room.player_id, "muted": False})
        if room.player_id in self._players:
            self._players[room.player_id]["volume_muted"] = False
        # and it stays heard when it leaves: putting a leftover mute back silenced the
        # bedroom again the moment it left the session (2026-11-28)
        if room.id in self._snap:
            self._snap[room.id]["muted"] = False
        log.info("music_mode_room_unmuted_on_join", room=room.id)

    async def _join_volume(self, room: RoomSetting) -> None:
        """A room joining a session that is already on: its start volume, else
        where it is but never louder than its normal level. A speaker left loud
        since last time joined at 48% where it normally plays at 20%
        (2026-11-26)."""
        if isinstance(room.start_volume, int):
            level = room.start_volume
            if room.normal_volume is not None:
                level = min(level, room.normal_volume)
            await self._set_volume(room.player_id, level)
            return
        if room.normal_volume is None:
            return
        current = (self._players.get(room.player_id) or {}).get("volume_level")
        if isinstance(current, int | float) and current > room.normal_volume:
            await self._set_volume(room.player_id, room.normal_volume)

    async def _set_volume(self, player_id: str, level: int) -> None:
        level = max(0, min(100, int(level)))
        await self._cmd("players/cmd/volume_set", {"player_id": player_id, "volume_level": level})
        if player_id in self._players:
            self._players[player_id]["volume_level"] = level

    async def _restore_room(self, room: RoomSetting, *, close_tv: bool = True) -> None:
        snap = self._snap.get(room.id) or {}
        volume = snap.get("volume")
        if isinstance(volume, int | float):
            cap = room.normal_volume
            level = int(volume) if cap is None else min(int(volume), cap)
            with contextlib.suppress(MusicError):
                await self._set_volume(room.player_id, level)
        elif room.normal_volume is not None:
            # Nothing known about before: never leave it louder than normal.
            current = (self._players.get(room.player_id) or {}).get("volume_level")
            if isinstance(current, int | float) and current > room.normal_volume:
                with contextlib.suppress(MusicError):
                    await self._set_volume(room.player_id, room.normal_volume)
        muted = snap.get("muted")
        if isinstance(muted, bool):
            await self._soft("players/cmd/volume_mute",
                             {"player_id": room.player_id, "muted": muted})
        if close_tv:
            await self._close_tv(room)

    async def start(self, rooms: list[str] | str, uri: str | None = None,
                    enqueue: str | None = None) -> dict[str, Any]:
        await self._ensure_rooms()
        chosen = self._resolve(rooms)
        if not chosen:
            raise ModeError("No rooms to play in", code="no_rooms")
        self.touch()
        if uri and not self._is_live(uri):
            self._end_live()
        if self._live is not None:
            # A live stream plays in step only in the speakers' own group: a
            # room whose sound is its TV would pull a second copy of it.
            chosen = [r for r in chosen if r.audio == "speaker"]
            if not chosen:
                raise ModeError("Those rooms cannot play a screen's sound in step",
                                code="not_in_step", status=409)
        if self._active:
            await self.change_rooms(add=[r.id for r in chosen])
            if uri:
                await self.play(uri, enqueue or "replace")
            return self.state()
        async with self._lock:
            await self._tvs_closed()
            await self._refresh_players()
            usable = [r for r in chosen if self._available(r)]
            if not usable:
                raise ModeError("None of those rooms' speakers is available",
                                code="unavailable", status=409)
            for room in usable:
                await self._snapshot(room)
            speakers = [r.player_id for r in usable if r.audio == "speaker"]
            tv_players = [r.player_id for r in usable if r.audio == "tv"]
            leader = self._pick_leader(speakers) or tv_players[0]
            self._leader = leader
            self._rooms_in = [r.id for r in usable]
            self._followers = {p: {"item": None, "corrected": 0.0}
                               for p in tv_players if p != leader}
            self._active = True
            self._started_at = time.time()
            self._idle_since = None
            self._intent_playing = True
            self._save()
            members = [p for p in speakers if p != leader]
            if members:
                await self._group(leader, members)
            for room in usable:
                with contextlib.suppress(MusicError):
                    await self._start_volume(room)
                await self._join_unmuted(room)
            self._save()
            if uri:
                await self._cmd("player_queues/play_media", {
                    "queue_id": leader, "media": uri, "option": enqueue or "replace",
                })
            else:
                # Resume what the leader has: a paused queue at its item and
                # position (`_play_on`), not unpaused onto the next track.
                await self._refresh_queue()
                with contextlib.suppress(MusicError):
                    await self._play_on()
            await self._refresh_queue()
            # The TVs after the music, and after the answer: waking a set
            # through its remote takes seconds each, and nobody should wait for
            # them to hear it, nor for the start to say it worked. Waiting for
            # them made an 18 s start that the TV app (8 s timeout) reported as
            # "The server isn't answering" while the music played (2026-11-27).
            self._open_tvs_later(usable)
            self._save()
            self._start_ticker()
            log.info("music_mode_started", rooms=self._rooms_in, leader=leader,
                     reconcile_every=RECONCILE_EVERY, stall_watch=True)
        await self._watch()
        self._schedule_reconcile("start")
        self._schedule_mirror()
        await self.push(force=True)
        return self.state()

    async def _group(self, leader: str, members: list[str], *,
                     music_assistant: bool = True) -> None:
        """Join `members` to `leader`'s group. Music Assistant first; it can refuse
        without an error (it only logs "can not be grouped" when it holds the
        speakers through different Sonos providers), and re-forming a group it
        drops any member it did not group itself (a native join, 2026-11-26).
        So the result is checked against every speaker the session wants, not
        only the new ones, and whatever is missing is joined through Home
        Assistant's Sonos integration, which groups the speakers natively.

        Right after Music Assistant's grouping, Home Assistant's reading lags
        (its Sonos events are a moment behind): a speaker either says is grouped
        counts as grouped here, and the reconciler checks the speakers' own word
        a few seconds later. A native join for speakers Music Assistant is
        still grouping raced it and timed out (10 s, a 24 s start, 2026-11-27).
        `music_assistant=False` (a handover: Music Assistant has just regrouped
        what it holds) asks Home Assistant only."""
        if music_assistant:
            await self._soft("players/cmd/group_many",
                             {"target_player": leader, "child_player_ids": members})
        wanted = list(dict.fromkeys([*members, *self._speakers_in()]))
        wanted = [p for p in wanted if p != leader]

        def grouped_now() -> set[str]:
            seen = set(self._grouped_with(leader))
            if music_assistant:
                seen |= set((self._players.get(leader) or {}).get("group_members") or [])
            return seen

        # Music Assistant answers group_many before the speakers have grouped
        # (a Sonos S1 group forms over a second or two): wait, up to a few
        # seconds, for the speakers it can group to show up, so the native
        # join below is only for what it cannot (it raced Music Assistant and
        # timed out at 10 s: a 24 s start, 2026-11-27).
        groupable = self._groupable(leader, wanted) if music_assistant else []
        deadline = time.monotonic() + min(GROUP_WAIT, self._reconcile_settle)
        while True:
            with contextlib.suppress(MusicError):
                await self._refresh_players()
            grouped = grouped_now()
            if all(p in grouped for p in groupable) or time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.5)
        missing = [m for m in wanted if m not in grouped]
        if missing:
            await self._join_natively(leader, missing)
        self._schedule_reconcile("grouped")

    def _groupable(self, leader: str, members: list[str]) -> list[str]:
        """The members Music Assistant can group with `leader` (its
        `can_group_with`, player ids); all of them when it does not say."""
        can = (self._players.get(leader) or {}).get("can_group_with")
        if not isinstance(can, list) or not any(p in can for p in self._players):
            return list(members)
        return [p for p in members if p in can]

    def _grouped_with(self, leader: str) -> list[str]:
        """Who is in `leader`'s group now, by the same reading as `_membership`."""
        reader = getattr(self._link, "speaker_members", None)
        if reader is not None:
            with contextlib.suppress(Exception):
                seen = reader(leader)
                if seen:
                    return list(seen)
        return list((self._players.get(leader) or {}).get("group_members") or [leader])

    async def _join_natively(self, leader: str, missing: list[str]) -> str | None:
        problem = await self._link.speaker_join(leader, missing)
        if problem is None:
            for member in missing:
                self._native[member] = leader
            self._save()
            log.info("music_mode_grouped_natively", leader=leader, members=missing)
        else:
            log.warning("music_mode_group_failed", leader=leader, members=missing, error=problem)
        return problem

    # --- the reconciler -----------------------------------------------------------

    def _schedule_reconcile(self, reason: str, delay: float | None = None) -> None:
        """A check soon (debounced): a grouping change settles in the speakers
        first, and a burst of events is one check."""
        if not self._active:
            return
        if self._reconcile_task is not None and not self._reconcile_task.done():
            return
        wait = self._reconcile_settle if delay is None else delay

        async def later() -> None:
            await asyncio.sleep(wait)
            try:
                await self.reconcile(reason)
            except Exception:  # noqa: BLE001 - the next check tries again
                log.exception("music_mode_reconcile_failed", reason=reason)

        try:
            self._reconcile_task = asyncio.get_running_loop().create_task(later())
        except RuntimeError:
            self._reconcile_task = None

    def _due(self, player: str, now: float) -> bool:
        repair = self._repairs.get(player)
        return repair is None or now >= repair["next"]

    def _failed(self, player: str, now: float) -> None:
        repair = self._repairs.setdefault(player, {"fails": 0.0, "next": now})
        step = REPAIR_BACKOFF[min(int(repair["fails"]), len(REPAIR_BACKOFF) - 1)]
        repair["fails"] += 1
        repair["next"] = now + step

    async def reconcile(self, reason: str = "check", *, now: float | None = None) -> dict[str, Any]:
        """Make the speakers match the session: read the group as it is, join
        the rooms that fell out, take out the rooms that should not be there.
        Each repair that does not take is backed off (`REPAIR_BACKOFF`). Skipped
        while a session change is running: that change reconciles after."""
        if not self._active or self._lock.locked() or self._reconcile_lock.locked():
            return self.consistency()
        async with self._reconcile_lock:
            with contextlib.suppress(MusicError):
                await self._refresh_players()
            now = now or time.time()
            self._last_reconcile = now
            m = self._membership()
            for player in list(self._repairs):
                if player not in m["missing"] and player not in m["extra"]:
                    self._repairs.pop(player, None)
            if not (m["missing"] or m["extra"] or m["foreign"]):
                return self.consistency(m)
            log.warning("music_mode_drift", reason=reason, source=m["source"],
                        missing=self._room_ids(m["missing"]), extra=self._room_ids(m["extra"]),
                        foreign=m["foreign"])
            leader = self._leader
            joining = [p for p in m["missing"] if self._due(p, now)]
            leaving = [p for p in m["extra"] if self._due(p, now)]
            if joining and leader:
                await self._soft("players/cmd/group_many",
                                 {"target_player": leader, "child_player_ids": joining})
                with contextlib.suppress(MusicError):
                    await self._refresh_players()
                grouped = set(self._grouped_with(leader))
                still = [p for p in joining if p not in grouped]
                if still and await self._join_natively(leader, still) is not None:
                    for player in still:
                        self._failed(player, now)
            for player in leaving:
                await self._soft("players/cmd/ungroup", {"player_id": player})
                problem = await self._link.speaker_unjoin(player)
                self._native.pop(player, None)
                if problem is not None:
                    log.info("music_mode_unjoin_failed", player=player, error=problem)
            if joining or leaving:
                self._save()
                with contextlib.suppress(MusicError):
                    await self._refresh_players()
                after = self._membership()
                for player in joining + leaving:
                    if player in after["missing"] or player in after["extra"]:
                        if player not in self._repairs or self._repairs[player]["next"] <= now:
                            self._failed(player, now)
                    else:
                        self._repairs.pop(player, None)
                fixed = [p for p in joining + leaving
                         if p not in after["missing"] and p not in after["extra"]]
                if fixed:
                    log.info("music_mode_repaired", rooms=self._room_ids(fixed), reason=reason)
                m = after
            self._mark()
            return self.consistency(m)

    def _room_ids(self, players: list[str]) -> list[str]:
        return [(room.id if (room := self._by_player(p)) else p) for p in players]

    async def _watch(self) -> None:
        """Home Assistant's Sonos entities for the music rooms, held while a
        session is on: their `group_members` is what `_membership` reads, and a
        change there is a reason to check."""
        watch = getattr(self._link, "watch_speakers", None)
        if watch is None:
            return
        speakers = [room.player_id for room in self.rooms() if room.audio == "speaker"]
        try:
            await watch(speakers, lambda: self._schedule_reconcile("home_assistant_event"))
        except Exception as exc:  # noqa: BLE001 - no Home Assistant: Music Assistant's reading
            log.info("music_mode_watch_failed", error=str(exc))

    async def _dissolve(self, leader: str | None, speakers: list[str]) -> None:
        """The end: every speaker out of the group, whoever grouped it.

        Home Assistant's `unjoin` for every speaker the speakers themselves say
        is in the leader's group (or that was joined natively), then Music
        Assistant's `ungroup`, one speaker at a time (`ungroup_many` fails whole
        when one speaker refuses, as the soundbar Music Assistant holds through
        another provider did, 2026-11-26), and a stop to anything still playing
        that Music Assistant does not hold in a group (a group member's stop is
        redirected to its leader)."""
        grouped: set[str] = set()
        reader = getattr(self._link, "speaker_members", None)
        if leader and reader is not None:
            with contextlib.suppress(Exception):
                grouped = set(reader(leader) or [])
        for player in speakers:
            if player == leader:
                continue
            if player in grouped or self._native.pop(player, None):
                await self._link.speaker_unjoin(player)
            self._native.pop(player, None)
        with contextlib.suppress(MusicError):
            await self._refresh_players()
        involved = set(speakers)
        # Whatever Music Assistant still holds with a session speaker: the
        # session's members, and a speaker it sees as synced to one of them.
        held = [p for p, data in self._players.items()
                if p in involved and (self._synced(p) or (data.get("group_members") or [p]) != [p])
                or data.get("synced_to") in involved]
        for player in held:
            if player != leader:
                await self._soft("players/cmd/ungroup", {"player_id": player})
        if leader in held:
            await self._soft("players/cmd/ungroup", {"player_id": leader})
        with contextlib.suppress(MusicError):
            await self._refresh_players()
        for player in speakers:
            if not self._synced(player) and self._state_of(player) == "playing":
                await self._soft("players/cmd/stop", {"player_id": player})

    async def _refresh_players(self) -> None:
        players = await self._cmd("players/all") or []
        self._players = {p["player_id"]: p for p in players
                         if isinstance(p, dict) and p.get("player_id")}

    def _need_active(self) -> None:
        if not self._active or not self._leader:
            raise ModeError("Music mode is not on", code="not_active", status=409)

    async def change_rooms(self, add: list[str] | None = None,
                           remove: list[str] | None = None, *, by_follow: bool = False,
                           join_levels: dict[str, int] | None = None) -> dict[str, Any]:
        """`by_follow`: the change is following's own (music/follow.py), not a
        person's: the room joins at `join_levels` (to fade up from), its TV is
        left alone, and nothing is pinned."""
        await self._ensure_rooms()
        self._need_active()
        self.touch()
        adding = [self._room(r) for r in add or [] if r not in self._rooms_in]
        removing = [self._room(r) for r in remove or [] if r in self._rooms_in]
        if self._live is not None and any(r.audio == "tv" for r in adding):
            # See `start`: one stream, one group.
            adding = [r for r in adding if r.audio != "tv"]
            if not adding and not removing:
                raise ModeError("That room cannot play a screen's sound in step",
                                code="not_in_step", status=409)
        if adding or removing:
            self._disturb()
        async with self._lock:
            if adding:
                await self._refresh_players()
            # Somebody muted every room ("Mute all"): a room added now joins
            # muted too. The living room, then the garage, played out loud on
            # their own in a muted house (2026-11-27). Its own mute from before
            # is in the snapshot and comes back when it leaves.
            house_muted = self._all_muted()
            for room in adding:
                # Read again under the lock: two screens adding the same room at
                # once both saw it out, and it was in the session twice (its TV
                # woken twice, one removal left it in), 2026-11-27.
                if room.id in self._rooms_in or not self._available(room):
                    continue
                await self._snapshot(room)
                quiet = (join_levels or {}).get(room.id)
                if quiet is not None:
                    # Before it joins, so it never joins loud.
                    with contextlib.suppress(MusicError):
                        await self._set_volume(room.player_id, quiet)
                await self._add(room)
                if quiet is None:
                    with contextlib.suppress(MusicError):
                        await self._join_volume(room)
                if house_muted:
                    await self._soft("players/cmd/volume_mute",
                                     {"player_id": room.player_id, "muted": True})
                    if room.player_id in self._players:
                        self._players[room.player_id]["volume_muted"] = True
                else:
                    await self._join_unmuted(room)
                if by_follow:
                    # Walking into a room does not turn its TV on, and leaving
                    # it does not touch a TV somebody turned on meanwhile.
                    self._snap[room.id]["tv_untouched"] = True
                else:
                    await self._open_tv(room)
                self._rooms_in.append(room.id)
                self._save()
            if removing:
                await self._tvs_opened()
            for room in removing:
                if room.id not in self._rooms_in:
                    continue
                await self._remove(room)
                self._save()
        if not by_follow:
            self.follow.hand_changed(list(add or []), list(remove or []))
        if not self._rooms_in:
            return await self.end()
        await self._refresh_queue()
        self._schedule_reconcile("rooms")
        self._schedule_mirror()
        await self.push(force=True)
        return self.state()

    async def _add(self, room: RoomSetting) -> None:
        player = room.player_id
        if room.audio == "tv":
            self._followers[player] = {"item": None, "corrected": 0.0}
            return
        leader_room = self._by_player(self._leader or "")
        if leader_room is not None and leader_room.audio == "tv":
            # Only TV-audio rooms so far: the speaker takes the queue over, and
            # the TV that held it follows like any other TV room.
            old = self._leader
            await self._cmd("player_queues/transfer", {
                "source_queue_id": old, "target_queue_id": player, "auto_play": True,
            })
            self._leader = player
            self._followers[old] = {"item": None, "corrected": 0.0}
            return
        await self._group(self._leader, [player])

    async def _remove(self, room: RoomSetting) -> None:
        player = room.player_id
        self._rooms_in.remove(room.id)
        if player in self._followers:
            self._followers.pop(player, None)
            await self._soft("player_queues/stop", {"queue_id": player})
        elif player == self._leader:
            await self._hand_over(player)
        else:
            await self._leave_group(player)
        await self._restore_room(room)
        self._snap.pop(room.id, None)

    def _state_of(self, player: str) -> str | None:
        data = self._players.get(player) or {}
        return data.get("playback_state") or data.get("state")

    def _synced(self, player: str) -> bool:
        """Whether Music Assistant holds `player` as a member of someone's group:
        a playback command to it is then redirected to that group's leader."""
        data = self._players.get(player) or {}
        if data.get("synced_to"):
            return True
        return any(player != lead and player in (p.get("group_members") or [])
                   for lead, p in self._players.items())

    async def _leave_group(self, player: str) -> None:
        """A member leaves the group and the group plays on.

        Home Assistant's Sonos `unjoin` first: it is the speaker's own command,
        works whichever Music Assistant provider holds it, and leaves the speaker
        stopped. Music Assistant's `ungroup` only if it still holds the speaker
        in a group afterwards. And never a stop to a speaker Music Assistant
        holds in a group: it "redirects the command" to the leader, which stopped
        the whole house when the living room left (2026-11-26)."""
        problem = await self._link.speaker_unjoin(player)
        self._native.pop(player, None)
        if problem is not None:
            log.info("music_mode_unjoin_failed", player=player, error=problem)
        with contextlib.suppress(MusicError):
            await self._refresh_players()
        if self._synced(player):
            await self._soft("players/cmd/ungroup", {"player_id": player})
            with contextlib.suppress(MusicError):
                await self._refresh_players()
        if not self._synced(player) and self._state_of(player) == "playing":
            await self._soft("players/cmd/stop", {"player_id": player})

    async def _queue_holder(self, candidates: list[str], prefer: str | None) -> str | None:
        """The speaker whose Music Assistant queue holds the session after a
        handover (Music Assistant moves it to a leader of its choosing), or None."""
        def uri(queue: dict | None) -> str | None:
            current = (queue or {}).get("current_item") or {}
            return (current.get("media_item") or {}).get("uri") or current.get("uri")

        ours = uri(self._queue)
        order = ([prefer] if prefer in candidates else []) + [p for p in candidates if p != prefer]
        same: list[str] = []
        for player in order:
            queue = await self._soft("player_queues/get", {"queue_id": player})
            if not isinstance(queue, dict) or not (queue.get("items") or 0):
                continue
            # A speaker's own idle queue keeps its old items: the holder is the
            # one playing the session's track (or, paused, holding it).
            if ours is None or uri(queue) == ours:
                if queue.get("state") == "playing":
                    return player
                same.append(player)
        return same[0] if same else None

    async def _hand_over(self, old: str) -> None:
        """The leader leaves and the music goes on, in every remaining room.

        Music Assistant hands the group to a remaining member when a leader
        removes itself (grouping_plan.py `_hands_over_leadership`): it moves the
        queue there (`transfer_queue`), regroups the members it holds, and plays
        on. So the new leader is the remaining speaker that now holds the queue,
        read back rather than assumed: on 2026-11-26 a second transfer from the
        old leader (by then empty) wiped the queue the handover had just moved.
        Only when nobody holds it (the handover was refused) is the queue
        transferred here. Then every remaining room is grouped with the new
        leader at once, natively where Music Assistant will not (a soundbar it
        holds through another provider stayed with the old leader)."""
        remaining = self._speakers_in()
        if remaining:
            wanted = self._pick_leader(remaining)
            try:
                await self._cmd("players/cmd/set_members", {
                    "target_player": old, "player_ids_to_remove": [old],
                })
                handed = True
            except MusicError as exc:
                log.info("music_mode_handover_refused", error=str(exc))
                handed = False
            with contextlib.suppress(MusicError):
                await self._refresh_players()
            new = await self._queue_holder(remaining, wanted) if handed else None
            if new is None:
                new = wanted
                source = await self._soft("player_queues/get", {"queue_id": old})
                if isinstance(source, dict) and (source.get("items") or 0):
                    await self._cmd("player_queues/transfer", {
                        "source_queue_id": old, "target_queue_id": new,
                        "auto_play": self._intent_playing,
                    })
            self._leader = new
            for member, lead in list(self._native.items()):
                if lead == old:
                    self._native.pop(member)    # joined to the new leader below, if it has to be
            others = [p for p in remaining if p != new]
            if others:
                # Music Assistant has regrouped what it holds (and says so of a
                # speaker it did not manage to move: the bedroom stayed out for
                # 17 s, 2026-11-27); a moment for the speakers to settle, then
                # every room the speakers themselves do not show with the new
                # leader is joined natively, without another Music Assistant
                # regroup racing it.
                settle = min(1.5, self._reconcile_settle)
                if settle:
                    await asyncio.sleep(settle)
                await self._group(new, others, music_assistant=False)
            with contextlib.suppress(MusicError):
                await self._refresh_players()
            if not self._synced(old) and self._state_of(old) in ("playing", "paused"):
                await self._soft("players/cmd/stop", {"player_id": old})
            log.info("music_mode_handed_over", old=old, new=new, handed=handed)
            return
        if self._followers:
            new = next(iter(self._followers))
            self._followers.pop(new)
            await self._cmd("player_queues/transfer", {
                "source_queue_id": old, "target_queue_id": new, "auto_play": True,
            })
            self._leader = new
            await self._soft("player_queues/stop", {"queue_id": old})
            return
        await self._soft("player_queues/stop", {"queue_id": old})

    def _open_tvs_later(self, rooms: list[RoomSetting]) -> None:
        async def run() -> None:
            await asyncio.gather(*(self._open_tv(room) for room in rooms),
                                 return_exceptions=True)
            self._save()

        try:
            self._tv_opening = asyncio.get_running_loop().create_task(run())
        except RuntimeError:
            self._tv_opening = None

    def _close_tvs_later(self, rooms: list[tuple[RoomSetting, dict]]) -> None:
        async def run() -> None:
            results = await asyncio.gather(*(self._close_tv(room, snap) for room, snap in rooms),
                                           return_exceptions=True)
            for (room, _), result in zip(rooms, results, strict=True):
                if isinstance(result, BaseException):
                    log.warning("music_mode_tv_close_failed", room=room.id, error=str(result))

        try:
            self._tv_closing = asyncio.get_running_loop().create_task(run())
        except RuntimeError:
            self._tv_closing = None

    async def _tvs_closed(self) -> None:
        """A start right after an end waits for the end's TVs to be put back,
        so it reads them as they are (and does not wake one being slept)."""
        task, self._tv_closing = self._tv_closing, None
        if task is not None and not task.done():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.shield(task), 30)

    async def _tvs_opened(self) -> None:
        """Let the start's TV wakes finish before a TV is put back: a set
        still being woken would otherwise be turned on after its reset."""
        task, self._tv_opening = self._tv_opening, None
        if task is not None and not task.done():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.shield(task), 30)

    async def end(self) -> dict[str, Any]:
        async with self._lock:
            if not self._active:
                return self.state()
            await self._tvs_opened()
            leader = self._leader
            self.follow.session_ending()
            log.info("music_mode_ending", rooms=self._rooms_in)
            if leader:
                await self._soft("player_queues/stop", {"queue_id": leader})
            for follower in list(self._followers):
                await self._soft("player_queues/stop", {"queue_id": follower})
            speakers = [r.player_id for r in self.rooms()
                        if r.id in self._rooms_in and r.audio == "speaker"]
            await self._dissolve(leader, speakers)
            with contextlib.suppress(MusicError):
                await self._refresh_players()
            closing = []
            for room_id in list(self._rooms_in):
                room = next((r for r in self.rooms() if r.id == room_id), None)
                if room is not None:
                    closing.append((room, dict(self._snap.get(room.id) or {})))
                    try:
                        await self._restore_room(room, close_tv=False)
                    except Exception:  # noqa: BLE001 - the next room is reset regardless
                        log.exception("music_mode_restore_failed", room=room_id)
            # The TVs after the answer, all at once: the bedroom's "TV off"
            # script waits up to 20 s for its set and one after another made
            # a 17 s end (2026-11-27). A start waits for them (_tvs_closed).
            self._close_tvs_later(closing)
            self._reset_state()
            self._end_live()
            self._save()
            if self._ticker is not None:
                self._ticker.cancel()
                self._ticker = None
            if self._reconcile_task is not None:
                self._reconcile_task.cancel()
                self._reconcile_task = None
            unwatch = getattr(self._link, "unwatch_speakers", None)
            if unwatch is not None:
                with contextlib.suppress(Exception):
                    await unwatch()
        await self.push(force=True)
        return self.state()

    # --- controls ---------------------------------------------------------------

    async def transport(self, action: str, position: float | None = None, *,
                        by_follow: bool = False) -> dict[str, Any]:
        self._need_active()
        self.touch()
        if not by_follow and action in ("play", "toggle", "next", "previous"):
            self.follow.played_by_hand()
        queue = self._leader
        self._reading = None  # a seek or a skip is not a speaker standing still
        if action == "seek":
            if position is None:
                raise ModeError("seek needs a position")
            await self._cmd("player_queues/seek", {"queue_id": queue, "position": int(position)})
            for follower in self._followers:
                await self._soft("player_queues/seek",
                                 {"queue_id": follower, "position": int(position)})
        elif action not in ("play", "pause", "toggle", "next", "previous"):
            raise ModeError(f"Unknown transport action {action!r}")
        elif action == "pause" or (action == "toggle" and self._playing()):
            self._intent_playing = False
            await self._cmd("player_queues/pause", {"queue_id": queue})
        elif action in ("play", "toggle"):
            self._intent_playing = True
            await self._play_on()
        else:
            self._intent_playing = True
            self._moves += 1
            await self._cmd(f"player_queues/{action}", {"queue_id": queue})
        self._schedule_mirror()
        return self.state()

    def _playing(self) -> bool:
        return (self._queue or {}).get("state") == "playing"

    async def _play_on(self) -> None:
        """Play the leader's queue on from where it is.

        A paused queue is not unpaused (`player_queues/play`): Music Assistant's
        Sonos S1 player drops its stream at a pause ("disconnected prematurely"),
        and its play then opens the next item's stream, so every pause/play
        skipped a track (2026-11-26, the API, the TV's key and Music Assistant's
        own commands alike). It is started again at the item and position it
        paused on (`player_queues/play_index` with `seek_position`, what Music
        Assistant's own `resume` does), and checked: a skip after all goes back
        (`_guard_resume`)."""
        queue = self._queue or {}
        item = (queue.get("current_item") or {}).get("queue_item_id")
        if queue.get("state") == "paused" and item:
            position = int(float(queue.get("elapsed_time") or 0))
            index = queue.get("current_index")
            await self._cmd("player_queues/play_index", {
                "queue_id": self._leader, "index": item, "seek_position": position,
            })
            self._spawn(self._guard_resume(item, index, position, self._moves))
            return
        await self._cmd("player_queues/play", {"queue_id": self._leader})

    async def _guard_resume(self, item: str, index: Any, position: int, moves: int) -> None:
        """`RESUME_CHECK` after a play that followed a pause: the queue moved
        one item on and nobody asked for it, so the paused item is played
        again at its position."""
        if self._resume_check:
            await asyncio.sleep(self._resume_check)
        if not self._active or self._moves != moves:
            return
        with contextlib.suppress(MusicError):
            await self._refresh_queue()
        queue = self._queue or {}
        now_item = (queue.get("current_item") or {}).get("queue_item_id")
        now_index = queue.get("current_index")
        if now_item == item or self._moves != moves:
            return
        if isinstance(index, int) and isinstance(now_index, int) and now_index != index + 1:
            return
        log.warning("music_mode_resume_skipped", item=item, now=now_item, position=position)
        await self._soft("player_queues/play_index", {
            "queue_id": self._leader, "index": item, "seek_position": position,
        })
        self.record("resume_back", {"item": item, "position": position})
        self._schedule_mirror()

    def _disturb(self, seconds: float = DISTURB_WINDOW) -> None:
        """A grouping change: the leader is watched for a pause nobody asked for."""
        self._disturbed_until = max(self._disturbed_until, time.time() + seconds)

    async def mode(self, shuffle: bool | None = None, repeat: str | None = None) -> dict[str, Any]:
        self._need_active()
        self.touch()
        if shuffle is not None:
            await self._cmd("player_queues/shuffle",
                            {"queue_id": self._leader, "shuffle_enabled": shuffle})
            if self._queue is not None:
                self._queue["shuffle_enabled"] = shuffle
        if repeat is not None:
            if repeat not in ("off", "one", "all"):
                raise ModeError("repeat is off, one or all")
            await self._cmd("player_queues/repeat",
                            {"queue_id": self._leader, "repeat_mode": repeat})
            if self._queue is not None:
                self._queue["repeat_mode"] = repeat
        self._mark()
        return self.state()

    def _in_players(self, room_id: str | None) -> dict[str, str]:
        if room_id is not None:
            if room_id not in self._rooms_in:
                raise ModeError(f"{room_id!r} is not in music mode", code="not_in_session")
            return {room_id: self._room(room_id).player_id}
        return {r.id: r.player_id for r in self.rooms() if r.id in self._rooms_in}

    async def volume(self, level: int, room: str | None = None) -> dict[str, Any]:
        self._need_active()
        self.touch()
        players = self._in_players(room)
        if room is not None:
            await self._set_volume(players[room], level)
        else:
            levels = {}
            for room_id, player in players.items():
                current = (self._players.get(player) or {}).get("volume_level")
                levels[room_id] = int(current) if isinstance(current, int | float) else 0
            targets, self._balance = scaled_volumes(levels, level, self._balance)
            for room_id, target in targets.items():
                try:
                    await self._set_volume(players[room_id], target)
                except MusicError as exc:
                    log.info("music_mode_volume_failed", room=room_id, error=str(exc))
        self._mark()
        return self.state()

    async def mute(self, muted: bool, room: str | None = None) -> dict[str, Any]:
        self._need_active()
        self.touch()
        for player in self._in_players(room).values():
            await self._soft("players/cmd/volume_mute", {"player_id": player, "muted": muted})
            if player in self._players:
                self._players[player]["volume_muted"] = muted
        self._mark()
        return self.state()

    async def play(self, uri: str, enqueue: str = "play") -> dict[str, Any]:
        self._need_active()
        self.touch()
        if enqueue not in ("play", "next", "add", "replace", "replace_next"):
            raise ModeError(f"Unknown enqueue mode {enqueue!r}")
        if enqueue in ("play", "replace") and not self._is_live(uri):
            self._end_live()
        await self._cmd("player_queues/play_media",
                        {"queue_id": self._leader, "media": uri, "option": enqueue})
        if enqueue in ("play", "replace"):
            self._intent_playing = True
            self._moves += 1
        self._schedule_mirror()
        return self.state()

    async def queue(self, action: str, item_id: str | None = None,
                    to: int | None = None) -> dict[str, Any]:
        self._need_active()
        self.touch()
        queue = self._leader
        if action == "clear":
            await self._cmd("player_queues/clear", {"queue_id": queue})
        elif action in ("play_index", "remove", "move"):
            if not item_id:
                raise ModeError(f"{action} needs an item_id")
            if action == "play_index":
                self._intent_playing = True
                self._moves += 1
                await self._cmd("player_queues/play_index", {"queue_id": queue, "index": item_id})
            elif action == "remove":
                await self._cmd("player_queues/delete_item",
                                {"queue_id": queue, "item_id_or_index": item_id})
            else:
                if to is None:
                    raise ModeError("move needs `to`")
                index = next((n for n, item in enumerate(self._items)
                              if str(item.get("queue_item_id")) == item_id), None)
                if index is None:
                    raise ModeError("No such item in the queue", code="unknown_item")
                shift = int(to) - index
                if shift:
                    await self._cmd("player_queues/move_item",
                                    {"queue_id": queue, "queue_item_id": item_id,
                                     "pos_shift": shift})
        else:
            raise ModeError(f"Unknown queue action {action!r}")
        await self._refresh_items()
        return self.state()

    async def refresh_rooms(self) -> None:
        """The rooms and their speakers as they are now, for something that is
        about to choose among them (music/screen_sound.py)."""
        await self._ensure_rooms()
        with contextlib.suppress(MusicError):
            await self._refresh_players()

    async def snapshot(self) -> dict[str, Any]:
        """GET: the state, read fresh when nothing has been heard yet."""
        await self._ensure_rooms()
        if not self._players:
            with contextlib.suppress(MusicError):
                if self._active:
                    await self._refresh()
                else:
                    await self._refresh_players()
        return self.state()

    # --- a stream that went silent --------------------------------------------------

    def _read_position(self, player: dict) -> None:
        """One report of the leader's position from the speaker itself.

        Music Assistant's Sonos providers poll the speaker every few seconds and
        publish its position only when it is off the extrapolated one by more
        than 1.5 s (sonos_s1/player.py `_update_media_position`). So a playing
        speaker reports once per track, and one whose stream died (position
        stuck) reports the same position again on every poll: two reports
        apart in time with the same position is a stopped speaker."""
        elapsed = player.get("elapsed_time")
        at = player.get("elapsed_time_last_updated")
        media = player.get("current_media") or {}
        if elapsed is None or at is None:
            elapsed, at = media.get("elapsed_time"), media.get("elapsed_time_last_updated")
        if not isinstance(elapsed, int | float) or not isinstance(at, int | float):
            return
        item = media.get("queue_item_id")
        last = self._reading
        playing = (player.get("playback_state") or player.get("state")) == "playing"
        if last is None or last["item"] != item or not playing:
            self._reading = {"item": item, "elapsed": float(elapsed), "at": float(at),
                             "frozen_since": None}
            return
        if at - last["at"] < FROZEN_APART:
            return
        moved = float(elapsed) - last["elapsed"]
        frozen = abs(moved) < FROZEN_MOVED
        self._reading = {"item": item, "elapsed": float(elapsed), "at": float(at),
                         "frozen_since": (last["frozen_since"] or last["at"]) if frozen else None}

    def _stream_stall(self) -> str | None:
        """Why the leader looks like it is playing nothing, or None.

        On 2026-11-26 every layer said "playing" (the Sonos transport, its
        position, Music Assistant's queue) and nothing was heard until a
        pause/play opened a new stream; Music Assistant only logged "Player
        Kitchen disconnected prematurely from stream" (streams/controller.py),
        which it sends to no client: no event, no state, and the stream's
        `stream_error` is left out of the queue item it publishes. So this
        watches what it does publish, for the shapes of a dead stream:

        - `past_end`: the queue's own position is past the track's end (a
          player waiting on audio that never comes still counts the seconds);
        - `not_buffered`: the queue's `index_in_buffer` (the item whose stream
          the player last opened, `track_loaded_in_buffer`) is behind the
          current one: the player moved on without fetching the new track;
        - `other_item`: the leader player says it plays another queue item than
          the queue does;
        - `frozen`: the speaker's own position stopped moving (`_read_position`);
        - `leader_paused`: within `DISTURB_WINDOW` of a grouping change the
          session meant to play (its own last command was a play) and the leader
          is paused anyway: on 2026-11-26 the Sonos group went to PAUSED_PLAYBACK
          when a Cast room started, a room left and the leader handed over, its
          members still saying PLAYING, ~45 s of silence until a manual play.
        """
        queue = self._queue or {}
        if not self._active or not self._leader:
            return None
        if self._intent_playing and time.time() < self._disturbed_until:
            leader = self._players.get(self._leader) or {}
            if queue.get("current_item") and "paused" in (
                    queue.get("state"), leader.get("playback_state") or leader.get("state")):
                return "leader_paused"
        if queue.get("state") != "playing":
            return None
        current = queue.get("current_item") or {}
        media = current.get("media_item") or {}
        duration = current.get("duration") or media.get("duration")
        elapsed = queue.get("elapsed_time")
        if (isinstance(duration, int | float) and duration > 0
                and isinstance(elapsed, int | float) and elapsed > duration + STALL_PAST_END):
            return "past_end"
        index, buffered = queue.get("current_index"), queue.get("index_in_buffer")
        if isinstance(index, int) and isinstance(buffered, int) and buffered < index:
            return "not_buffered"
        player = self._players.get(self._leader) or {}
        theirs = (player.get("current_media") or {}).get("queue_item_id")
        ours = current.get("queue_item_id")
        if (theirs and ours and theirs != ours
                and (player.get("playback_state") or player.get("state")) == "playing"):
            return "other_item"
        reading = self._reading
        if (reading is not None and reading["frozen_since"] is not None
                and reading["item"] in (None, ours)
                and time.time() - reading["at"] < FROZEN_FRESH):
            return "frozen"
        return None

    def watch_stream(self, now: float | None = None) -> None:
        """A suspect that lasts `STALL_GRACE` (a track's end at once) is
        confirmed and the stream restarted (`_restart_stream`)."""
        now = now or time.time()
        if self._live is not None:
            # A live stream has no length and no position to stall at.
            self._suspect = None
            return
        reason = self._stream_stall()
        if reason is None:
            self._suspect = None
            return
        item = self._current_id()
        suspect = self._suspect
        if suspect is None or suspect["reason"] != reason or suspect["item"] != item:
            suspect = self._suspect = {"reason": reason, "item": item, "since": now}
        grace = {"past_end": 0.0, "leader_paused": LEADER_PAUSED_GRACE}.get(reason, STALL_GRACE)
        if now - suspect["since"] < grace:
            # Nothing else may come to look again (a paused queue sends no
            # time updates): look again when the grace is over.
            self._look_again(suspect["since"] + grace - now + 0.1)
            return
        if self._restarting or self._lock.locked():
            return
        if now - self._last_restart < RESTART_EVERY:
            return
        if self._restarts.get(item or "", 0) >= RESTARTS_PER_ITEM:
            return
        self._restarting = self._spawn(self._restart_stream(reason, item))

    def _look_again(self, delay: float) -> None:
        if self._watch_later is not None and not self._watch_later.done():
            return

        async def later() -> None:
            await asyncio.sleep(max(0.0, delay))
            self._watch_later = None
            with contextlib.suppress(MusicError):
                await self._refresh()
            self.watch_stream()

        try:
            self._watch_later = asyncio.get_running_loop().create_task(later())
        except RuntimeError:
            self._watch_later = None

    async def _restart_stream(self, reason: str, item: str | None) -> None:
        """Read the speakers again after `stall_confirm`; still the same: start
        the leader's current item again at its position, a new stream (what a
        pause/play by hand did, without the skip a Sonos S1 play-after-pause
        makes, `_play_on`). A track already past its end goes on to the next."""
        try:
            if self._stall_confirm:
                await asyncio.sleep(self._stall_confirm)
            with contextlib.suppress(MusicError):
                await self._refresh()
            if self._stream_stall() != reason or self._current_id() != item:
                log.info("music_mode_stream_recovered", reason=reason)
                self._suspect = None
                return
            leader = self._leader
            position = (self._queue or {}).get("elapsed_time")
            log.warning("music_mode_stream_stalled", reason=reason, leader=leader, item=item,
                        position=position)
            self._last_restart = time.time()
            self._restarts[item or ""] = self._restarts.get(item or "", 0) + 1
            if reason == "past_end":
                self._moves += 1
                await self._soft("player_queues/next", {"queue_id": leader})
            elif item:
                await self._soft("player_queues/play_index", {
                    "queue_id": leader, "index": item,
                    "seek_position": int(float(position or 0)),
                })
            else:
                await self._soft("player_queues/play", {"queue_id": leader})
            self._suspect = None
            self._reading = None
            self.record("stream_restart", {"reason": reason, "item": item})
            log.info("music_mode_stream_restarted", reason=reason, leader=leader, item=item)
            self._schedule_mirror()
        finally:
            self._restarting = False

    # --- TV-audio rooms follow the leader ----------------------------------------

    def _schedule_mirror(self) -> None:
        if self._followers and self._active:
            self._spawn(self.mirror())

    async def mirror(self) -> None:
        """Bring each TV-audio room in step with the leader's queue: the same
        track, the same pause, within `tv_drift_seconds`."""
        if self._mirror_lock.locked():
            return
        async with self._mirror_lock:
            queue = self._queue or {}
            state = queue.get("state")
            current = queue.get("current_item") or {}
            uri = (current.get("media_item") or {}).get("uri") or current.get("uri")
            item_id = current.get("queue_item_id")
            now = time.time()
            tolerance = self.settings.tv_drift_seconds
            for player, follow in list(self._followers.items()):
                theirs = self._players.get(player) or {}
                their_state = theirs.get("playback_state") or theirs.get("state")
                # Playing the leader's track and then dropped out (idle, its Cast
                # stream gone): started again, at most every CORRECT_EVERY. On
                # 2026-11-26 the garage stayed idle for the rest of the session.
                dropped = (follow.get("item") == item_id and their_state not in
                           ("playing", "paused", "buffering")
                           and now - follow["corrected"] >= CORRECT_EVERY)
                try:
                    if state == "playing" and uri:
                        if follow.get("item") != item_id or dropped:
                            if dropped:
                                log.info("music_mode_follower_restarted", player=player,
                                         was=their_state)
                            if dropped or follow.get("item") is None:
                                # A Cast stream starting (not a track change):
                                # the Sonos group paused at the garage's start.
                                self._disturb()
                            await self._cmd("player_queues/play_media", {
                                "queue_id": player, "media": uri, "option": "replace",
                            })
                            follow["item"] = item_id
                            follow["corrected"] = now
                            if self._settle:
                                await asyncio.sleep(self._settle)
                            await self._soft("player_queues/seek", {
                                "queue_id": player, "position": int(self._leader_position()),
                            })
                        elif their_state == "paused":
                            await self._cmd("player_queues/play", {"queue_id": player})
                        elif (their_state == "playing"
                              and now - follow["corrected"] >= CORRECT_EVERY):
                            # The follower's queue position, not its player's: a
                            # Cast player in Music Assistant's flow mode reports
                            # ~0 (the flow stream's start), which read as 90 s of
                            # drift and re-seeked the garage every 15 s, a new
                            # stream each time (2026-11-27).
                            follow["corrected"] = now
                            mine = await self._soft("player_queues/get", {"queue_id": player})
                            mine = mine if isinstance(mine, dict) else {}
                            elapsed = mine.get("elapsed_time")
                            if isinstance(elapsed, int | float) and mine.get("state") == "playing":
                                at = float(mine.get("elapsed_time_last_updated") or now)
                                theirs_now = float(elapsed) + max(0.0, now - at)
                                ours = self._leader_position(now)
                                if abs(theirs_now - ours) > tolerance:
                                    follow["corrected"] = now
                                    await self._cmd("player_queues/seek", {
                                        "queue_id": player, "position": int(ours),
                                    })
                    elif state == "paused":
                        if their_state == "playing":
                            await self._cmd("player_queues/pause", {"queue_id": player})
                    elif their_state in ("playing", "paused") and follow.get("item"):
                        await self._cmd("player_queues/stop", {"queue_id": player})
                        follow["item"] = None
                except MusicError as exc:
                    log.info("music_mode_follower_failed", player=player, error=str(exc))
