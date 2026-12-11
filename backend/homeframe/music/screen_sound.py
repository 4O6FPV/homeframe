"""A wall screen's sound, played in the rooms somebody picks (#265).

Somebody is watching on the kitchen's screen and wants to hear it in the
living room too: the screen's sound becomes a music mode source, "Kitchen
screen's sound", and the picture stays where it is.

**What it is.** A capture of everything the screen's sound server plays (the
agent's soundstream.py: the monitor of its output), served by the screen as
one MP3 stream on the home network. It is not tied to any page or player:
whatever the screen plays is what the rooms hear, and when the screen plays
nothing the rooms hear nothing. Nothing here reads or changes what the screen
shows.

**In step.** The stream is played once, on the music session's leader, and
every other room is joined to that speaker's own group (music/mode.py), so
the rooms are in step with each other. They run a second or two behind the
picture: that is the speakers' buffer, and it is the same for all of them. A
room whose sound is its TV cannot join that group and is left out.

**The screen's own room.** When it has a speaker and is one of the rooms
picked, the screen's own speakers are silenced and the room's speaker plays,
so that room matches the others. A screen set to keep its own speakers
(`Panel.sound_keep_speakers`) plays on, ahead of the other rooms, and its
room's speaker stays out. A room that is not picked changes nothing.

**Off until asked for, twice.** The household switch (the feature registry's
`screen_sound`, opt-in), and then only while somebody has started it: the
screen's agent is told to serve its sound (`agent_block`, a token made for
that one session) and told to stop when the session ends, something else is
played, or the feature is turned off. A screen is offered only when its
agent says it can (`capable` in its report): the stream's unit, ffmpeg and
the sound server are there.

**Rooms it stays out of**: a room where somebody is in bed or asleep, a
speaker that is playing something else, and a room with no usable speaker.
A room on music mode's "never follow" list can be picked: that list is about
music moving after a person by itself, and here somebody chose the room. Who
may start it is the music's own rule (a Kid's hours, a guest's "queue only"):
the route asks the house's profiles as every music mode command does.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import secrets
import time
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from homeframe.core.logging import get_logger
from homeframe.music.mode import ModeError, MusicMode
from homeframe.music.mode_settings import RoomSetting

log = get_logger(__name__)

FEATURE_ID = "screen_sound"
#: The household switch is read from the store at most this often (seconds).
_SWITCH_TTL = 5.0
#: How long a start waits for the screen to say its stream is up (seconds).
READY_WAIT = 12.0
DEFAULT_PORT = 8797
#: Why a room is not played in (the picker says each in words).
LEFT_OUT = ("unavailable", "tv_sound", "asleep", "busy", "own_speakers")


class ScreenSoundReport(BaseModel):
    """`screen_sound` in a wall agent's report (agent soundshare.py)."""

    capable: bool = False
    state: Literal["off", "starting", "ready", "live", "failed"] = "off"
    why: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,32}$")
    address: str | None = Field(default=None, max_length=45)
    port: int | None = Field(default=None, ge=1024, le=65535)
    rev: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")


def home_address(text: Any) -> str | None:
    """An address on the home network, or None: the stream is never asked of
    anywhere else."""
    try:
        address = ipaddress.ip_address(str(text))
    except ValueError:
        return None
    if address.version != 4 or not address.is_private or address.is_loopback:
        return None
    return str(address)


class ScreenSoundService:
    def __init__(
        self,
        ctx: Any,
        *,
        mode: Callable[[], MusicMode],
        enabled: Callable[[], bool] | None = None,
        asleep: Callable[[str], bool] | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
        ready_wait: float = READY_WAIT,
    ) -> None:
        self._ctx = ctx
        self._mode = mode
        self._enabled = enabled
        self._asleep = asleep or (lambda room: False)
        self._sleep = sleep
        self._ready_wait = ready_wait
        self._switch: tuple[float, bool] | None = None
        # The one session: which screen, its token, whether it is silenced.
        self._session: dict[str, Any] | None = None
        self._lock = asyncio.Lock()

    # --- the household switch -------------------------------------------------------

    def enabled(self) -> bool:
        if self._enabled is not None:
            return bool(self._enabled())
        now = time.monotonic()
        if self._switch is not None and now - self._switch[0] < _SWITCH_TTL:
            return self._switch[1]
        on = False
        try:
            from homeframe.features import registry
            from homeframe.features.gates import FeatureGates
            from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

            feature = registry.load().features.get(FEATURE_ID)
            gates = FeatureGates(
                self._ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION))
            on = feature is not None and gates.enabled(feature)
        except Exception:  # noqa: BLE001 - no switches to read: off
            on = False
        self._switch = (now, on)
        return on

    # --- what a screen's agent says, and is told -----------------------------------

    def heard(self, panel: Any, report: Any) -> None:
        """A wall's `screen_sound`. A shape this server does not know is not
        kept, and never refuses the heartbeat. Kept in memory."""
        try:
            now = ScreenSoundReport.model_validate(report).model_dump(mode="json")
        except ValidationError:
            return
        self._ctx.av.setdefault(panel.id, {})["screen_sound"] = now

    def _said(self, panel_id: str) -> dict[str, Any]:
        return (self._ctx.av.get(panel_id) or {}).get("screen_sound") or {}

    def capable(self, panel: Any) -> bool:
        """Whether this screen can serve its sound, by its agent's own word."""
        if panel is None or (getattr(panel, "kind", None) or "agent") != "agent":
            return False
        if getattr(panel, "platform", None) == "android":
            return False
        said = self._said(panel.id)
        return bool(said.get("capable")) and home_address(said.get("address")) is not None

    def offered(self, panel: Any) -> bool:
        """Whether this screen's sound is offered as a source at all."""
        return self.enabled() and self.capable(panel)

    def agent_block(self, panel: Any) -> dict[str, Any]:
        """`screen_sound` in the agent's config: the one place the stream's
        token leaves the server."""
        session = self._session
        if session is None or session["screen"] != panel.id or not self.enabled():
            return {"on": False, "rev": ""}
        return {"on": True, "token": session["token"], "port": DEFAULT_PORT,
                "mute": bool(session["mute"]), "rev": session["rev"]}

    def rev(self, panel: Any) -> str:
        """`screen_sound_rev` in every report's reply: the session this
        screen is serving, "" for none."""
        session = self._session
        if session is None or session["screen"] != panel.id or not self.enabled():
            return ""
        return str(session["rev"])

    def _silent(self, panel: Any) -> bool:
        """The household has it off and this screen serves nothing: its
        agent is told nothing at all, as before the feature existed."""
        return not self.enabled() and self._said(panel.id).get("state", "off") == "off"

    def served(self, panel: Any) -> dict[str, Any]:
        """What the agent's config carries about it."""
        return {} if self._silent(panel) else {"screen_sound": self.agent_block(panel)}

    def reply(self, panel: Any) -> dict[str, Any]:
        """What every report's reply carries about it."""
        return {} if self._silent(panel) else {"screen_sound_rev": self.rev(panel)}

    def _tell(self, panel_id: str) -> None:
        self._ctx.directives.send(panel_id, {"type": "agent_config"})

    # --- the rooms -------------------------------------------------------------------

    def _panel(self, panel_id: str) -> Any:
        try:
            return self._ctx.panels.get(panel_id)
        except Exception:  # noqa: BLE001 - a store that raises for unknown ids
            return None

    def _room_name(self, room_id: str) -> str:
        where = getattr(self._ctx, "where", None)
        try:
            return str(where.room_name(room_id)) if where is not None else room_id
        except Exception:  # noqa: BLE001
            return room_id

    def own_room(self, panel: Any) -> RoomSetting | None:
        """The music room the screen is in: the same id, else the same name."""
        house_room = getattr(panel, "room_id", None)
        if not house_room:
            return None
        rooms = self._mode().rooms()
        found = next((r for r in rooms if r.id == house_room), None)
        if found is None:
            name = self._room_name(house_room).strip().casefold()
            found = next((r for r in rooms if name and r.name.strip().casefold() == name), None)
        return found

    def refusal(self, room: RoomSetting) -> str | None:
        """Why this room does not get a screen's sound; None when it may."""
        mode = self._mode()
        if room.audio == "tv":
            return "tv_sound"
        if not mode.room_available(room):
            return "unavailable"
        if room.id in mode.rooms_in:
            return None
        with contextlib.suppress(Exception):  # unknown is not asleep
            if self._asleep(room.id):
                return "asleep"
        if mode.room_busy(room):
            return "busy"
        return None

    async def choices(self, panel_id: str) -> dict[str, Any]:
        """What the picker on a screen shows: each room, whether it can be
        picked and why not, and what happens in the screen's own room."""
        panel = self._panel(panel_id)
        if panel is None or not self.offered(panel):
            return {"available": False}
        mode = self._mode()
        await mode.refresh_rooms()
        own = self.own_room(panel)
        keep = bool(getattr(panel, "sound_keep_speakers", False))
        session = self._session
        on_here = session is not None and session["screen"] == panel.id and mode.active
        rooms = []
        for room in mode.rooms():
            why = self.refusal(room)
            is_own = own is not None and room.id == own.id
            if is_own and keep and why is None:
                why = "own_speakers"
            rooms.append({"id": room.id, "name": room.name, "own": is_own, "why": why,
                          "in": on_here and room.id in mode.rooms_in})
        return {
            "available": True, "screen": panel.id, "name": panel.name, "on": on_here,
            "rooms": rooms,
            "own_room": None if own is None else {
                "id": own.id, "name": own.name, "keeps_speakers": keep},
        }

    # --- start and stop ----------------------------------------------------------------

    async def start(self, panel_id: str, rooms: list[str] | None = None) -> dict[str, Any]:
        """Play this screen's sound in `rooms` (None: the rooms the session
        already plays in). One stream to the leader; the rest join it."""
        if not self.enabled():
            raise ModeError("Playing a screen's sound in rooms is turned off",
                            code="feature_off", status=403)
        panel = self._panel(panel_id)
        if panel is None:
            raise ModeError("No such screen", code="unknown_screen", status=404)
        if not self.capable(panel):
            raise ModeError("This screen cannot share its sound", code="not_capable", status=409)
        mode = self._mode()
        async with self._lock:
            await mode.refresh_rooms()
            wanted = list(dict.fromkeys(rooms if rooms is not None else mode.rooms_in))
            by_id = {room.id: room for room in mode.rooms()}
            unknown = [room for room in wanted if room not in by_id]
            if unknown:
                raise ModeError(f"No music room {unknown[0]!r}", code="unknown_room")
            own = self.own_room(panel)
            keep = bool(getattr(panel, "sound_keep_speakers", False))
            playing: list[str] = []
            left_out: list[dict[str, str]] = []
            for room_id in wanted:
                room = by_id[room_id]
                why = self.refusal(room)
                if why is None and keep and own is not None and room.id == own.id:
                    why = "own_speakers"
                if why is None:
                    playing.append(room.id)
                else:
                    left_out.append({"room": room.id, "name": room.name, "why": why})
            if not playing:
                raise ModeError("None of those rooms can play this screen's sound",
                                code="no_rooms", status=409)
            # The screen's own room plays through its speaker: the screen's
            # own speakers are silenced so that room matches the others.
            mute = own is not None and own.id in playing
            said = self._said(panel.id)
            address = home_address(said.get("address"))
            previous = self._session
            if mode.live is not None:
                # Another start under way or playing: its stream is let go
                # without ending the music session.
                mode.set_live(None)
            token = secrets.token_urlsafe(24)
            self._session = {"screen": panel.id, "name": panel.name, "token": token,
                             "rev": secrets.token_urlsafe(8), "mute": mute,
                             "left_out": left_out}
            if previous is not None and previous["screen"] != panel.id:
                self._tell(previous["screen"])
            self._tell(panel.id)
            session = self._session
            if not await self._ready(panel.id, session["rev"]):
                self._drop(session)
                raise ModeError("The screen did not start sharing its sound",
                                code="screen_not_ready", status=504)
            uri = f"http://{address}:{self._said(panel.id).get('port') or DEFAULT_PORT}" \
                  f"/sound/{token}/screen.mp3"
            mode.set_live({"screen": panel.id, "name": panel.name, "token": token, "uri": uri})
            try:
                # A room the session already has whose sound is its TV cannot
                # play this in step: it leaves, before the stream where the
                # session keeps another room, and after it where a speaker
                # has only now taken the session over.
                await self._drop_tv_rooms(mode, by_id, left_out)
                await mode.start(playing, uri, "replace")
                await self._drop_tv_rooms(mode, by_id, left_out)
            except Exception:
                mode.set_live(None)
                self._drop(session)
                raise
            log.info("screen_sound_started", screen=panel.id, rooms=playing,
                     silenced=mute, left_out=[entry["why"] for entry in left_out])
        await mode.push(force=True)
        return {**mode.state(), "left_out": left_out}

    @staticmethod
    async def _drop_tv_rooms(mode: MusicMode, by_id: dict[str, RoomSetting],
                             left_out: list[dict[str, str]]) -> None:
        leaving = [r for r in mode.rooms_in if r in by_id and by_id[r].audio == "tv"]
        if not leaving or len(leaving) == len(mode.rooms_in):
            return
        await mode.change_rooms(remove=leaving)
        said = {entry["room"] for entry in left_out}
        left_out.extend({"room": r, "name": by_id[r].name, "why": "tv_sound"}
                        for r in leaving if r not in said)

    async def _ready(self, panel_id: str, rev: str) -> bool:
        waited = 0.0
        while True:
            said = self._said(panel_id)
            if said.get("rev") == rev and said.get("state") in ("ready", "live"):
                return True
            if said.get("rev") == rev and said.get("state") == "failed":
                return False
            if waited >= self._ready_wait:
                return False
            await self._sleep(0.25)
            waited += 0.25

    def _drop(self, session: dict[str, Any] | None) -> None:
        """This session's stream is over: its screen is told."""
        if session is None:
            return
        if self._session is session:
            self._session = None
        self._tell(session["screen"])

    def live_ended(self) -> None:
        """Music mode says the live source is over (the session ended, or
        something else was played): the capture stops."""
        session = self._session
        if session is not None:
            log.info("screen_sound_stopped", screen=session["screen"])
        self._drop(session)

    async def stop(self) -> dict[str, Any]:
        """Stop playing the screen's sound: the music session it was the
        source of ends (the rooms go back to how they were), and the screen
        stops serving it."""
        mode = self._mode()
        session = self._session
        if session is None:
            return mode.state()
        if mode.active and mode.live is not None:
            return await mode.end()  # tells `live_ended` on its way
        mode.set_live(None)
        self.live_ended()
        return mode.state()

    def feature_changed(self) -> None:
        """The household switch moved (api/features.py says so at once): read
        it again, and a session that is no longer allowed loses its stream
        now, not at its screen's next report."""
        self._switch = None
        if self._session is not None and not self.enabled():
            self._mode().set_live(None)
            self.live_ended()

    # --- what the screens are told -------------------------------------------------------

    def sources(self) -> list[dict[str, str]]:
        try:
            panels = list(self._ctx.panels.list())
        except Exception:  # noqa: BLE001
            return []
        return [{"screen": panel.id, "name": panel.name}
                for panel in panels if self.capable(panel)]

    def view(self) -> dict[str, Any] | None:
        """`screen_sound` in the session's state: None while the household
        switch is off or no screen can do it and none is."""
        if not self.enabled():
            return None
        session = self._session
        mode = self._mode()
        on = None
        if session is not None and mode.live is not None:
            on = {"screen": session["screen"], "name": session["name"],
                  "silenced": bool(session["mute"]), "left_out": session["left_out"]}
        sources = self.sources()
        if not sources and on is None:
            return None
        return {"sources": sources, "on": on}
