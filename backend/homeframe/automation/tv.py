"""Actions for the TVs and music mode: what `script.homeframe_command` and a
remote's buttons (through Home Assistant) always did, now behind the scope `tv`."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field

from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import TV
from homeframe.automation.screens import rooms_field, screens_field
from homeframe.automation.targets import clean_rooms, split_screens, to_tvs
from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: What may be sent to a TV (the TV app's commands, HubService.kt) beyond
#: `display`, `announce` and `alert`, which are actions of their own.
TV_COMMANDS = (
    "go_home",
    "show_weather",
    "show_morning",
    "show_night",
    # The calendar page and the lists page (#241; `list` in the data: which list).
    "show_calendar",
    "show_lists",
    "show_cameras",
    "show_camera",
    "start_screensaver",
    "next_wallpaper",
    "open_app",
    "search",
    "play_plex",
)


class TvCommandBody(BaseModel):
    command: Literal[TV_COMMANDS]  # type: ignore[valid-type]
    data: dict[str, Any] = Field(default_factory=dict)
    rooms: list[str] = rooms_field()
    screens: list[str] = screens_field()


@action(
    "tv_command", scope=TV, model=TvCommandBody, title="Send a TV a command",
    description="""One of the TV app's commands (go home, a page, the screensaver, the
    next wallpaper, open an app, search, play from Plex) on the TVs in some rooms or named
    TVs (all TVs when neither).""",
    said="sent the TVs a command", target=lambda b: b.command,
)
async def tv_command(ctx: Any, body: TvCommandBody, caller: Caller) -> dict[str, Any]:
    if len(json.dumps(body.data)) > 2000:
        raise ActionError("data is too big")
    rooms = clean_rooms(body.rooms)
    _walls, tv_named = split_screens(ctx, [s.strip() for s in body.screens if s.strip()])
    targets = (rooms + tv_named) or None
    if body.screens and not tv_named and not rooms:
        return {"ok": True, "tvs": []}
    tvs = await to_tvs(ctx, body.command, body.data, targets)
    log.info("automation_tv_command", command=body.command, targets=targets, tvs=tvs)
    return {"ok": True, "tvs": tvs}


class MusicVolumeBody(BaseModel):
    """A remote's button as one step of music mode's volume: the whole home's level (every
    room keeps its balance, the Rooms panel's "All") or one room's speaker."""

    scope: Literal["home", "room"] = "home"
    room: str | None = Field(default=None, min_length=1, max_length=64)
    direction: Literal["up", "down"]
    # 3: the TV app's whole-home step (MusicModeLogic.VOLUME_STEP), so a hub's button and
    # a TV's key move the house alike
    step: int = Field(default=3, ge=1, le=10)
    # The room whose remote was pressed: its TV shows the same volume chip a TV's own key
    # shows ("Whole home · music 30%"), so every room's remote reads back alike.
    from_room: str | None = Field(default=None, min_length=1, max_length=64)


@action(
    "music_volume", scope=TV, model=MusicVolumeBody, title="Music volume up or down",
    description="""One step of music mode's volume, for the whole home or one room. With
    music mode off nothing changes, and the answer says so.""",
    said="changed the music's volume",
)
async def music_volume(ctx: Any, body: MusicVolumeBody, caller: Caller) -> dict[str, Any]:
    from homeframe.music.client import MusicError
    from homeframe.music.mode import ModeError
    from homeframe.music.mode_link import music_mode_of

    if body.scope == "room" and not body.room:
        raise ActionError("a room step names the room")
    mode = music_mode_of(ctx)
    state = mode.state()
    if not state.get("active"):
        return {"ok": True, "changed": False, "reason": "music mode is off"}
    room = None
    current = state.get("volume") or 0
    if body.scope == "room":
        room = next((r for r in state.get("rooms", []) if r.get("id") == body.room), None)
        if room is None or not room.get("in"):
            return {"ok": True, "changed": False, "reason": f"{body.room} is not in music mode"}
        current = room.get("volume") if isinstance(room.get("volume"), int | float) else current
    level = max(0, min(100, int(current) + (body.step if body.direction == "up" else -body.step)))
    try:
        await mode.volume(level, room["id"] if room else None)
    except (ModeError, MusicError) as exc:
        raise ActionError(str(exc), status=409) from exc
    log.info("automation_music_volume", scope=body.scope, room=body.room, level=level)
    if body.from_room:
        title = (f"This room · {room.get('name') or room['id']}  {level}%" if room
                 else f"Whole home · music  {level}%")
        await to_tvs(ctx, "show_alert", {
            "key": "volume", "kind": "music", "title": title, "seconds": 2, "actions": [],
        }, [body.from_room])
    return {"ok": True, "changed": True, "scope": body.scope, "level": level}


class MusicTransportBody(BaseModel):
    """A remote's button as music mode's next / previous track."""

    action: Literal["next", "previous"]


@action(
    "music_transport", scope=TV, model=MusicTransportBody, title="Next or previous track",
    description="Next or previous track in music mode; with music mode off nothing happens.",
    said="skipped a track",
)
async def music_transport(ctx: Any, body: MusicTransportBody, caller: Caller) -> dict[str, Any]:
    from homeframe.music.client import MusicError
    from homeframe.music.mode import ModeError
    from homeframe.music.mode_link import music_mode_of

    mode = music_mode_of(ctx)
    if not mode.state().get("active"):
        return {"ok": True, "changed": False, "reason": "music mode is off"}
    try:
        await mode.transport(body.action)
    except (ModeError, MusicError) as exc:
        raise ActionError(str(exc), status=409) from exc
    log.info("automation_music_transport", action=body.action)
    return {"ok": True, "changed": True, "action": body.action}
