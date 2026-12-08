"""Actions that put something on the screens: alerts, messages, cameras, pages,
announcements and the TVs' photo frame.

Nothing here is a second implementation. Each goes into the code path Home
Assistant's events always used (api/integration.py's history):

- `alert`    → `HouseContracts.on_house_alert` (the `house_alert` event) for
               the walls, and the `show_alert` / `clear_alert` TV command;
- `display`  → `HouseContracts.display` (the `display_request` event) for the
               walls, and the matching TV command, as the voice bridge sends it;
- `announce` → `tv.notes.announce` (the admin's and the bridge's).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from homeframe.automation import safety
from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import SCREENS, SERVICE_BUTTONS
from homeframe.automation.targets import (
    clean_rooms,
    rooms_or_all,
    split_screens,
    to_tvs,
)
from homeframe.core.logging import get_logger

log = get_logger(__name__)

# What the TVs are sent for each `display` kind (tv/tv_api.py's bridge commands).
TV_ACTION = {"camera": "show_camera", "message": "show_message", "clear": "close_overlay"}
# The TV's own screens a `page` can name.
TV_PAGES = {
    "home": "go_home",
    "weather": "show_weather",
    "morning": "show_morning",
    "night": "show_night",
    "cameras": "show_cameras",
}

def rooms_field() -> Any:
    return Field(default_factory=list, max_length=64,
                 description="Room ids (see the rooms list). Empty: every room.")


def screens_field() -> Any:
    return Field(
        default_factory=list, max_length=64,
        description="Screen ids (a TV is tv:<id>). Empty: the rooms named, or every screen.",
    )


# --- alerts -------------------------------------------------------------------


class AlertAction(BaseModel):
    """A button on the TV's alert chip: a Home Assistant service call."""

    label: str = Field(min_length=1, max_length=40)
    service: str = Field(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$")
    data: dict[str, Any] = Field(default_factory=dict)


class AlertBody(BaseModel):
    """The `house_alert` event's data, as `script.house_alert` sent it."""

    key: str = Field(min_length=1, max_length=120,
                     description="The alert's own id: raising the same key again replaces it.")
    title: str = Field(default="", max_length=200)
    message: str = Field(default="", max_length=500)
    severity: Literal["info", "warn", "alert", "critical"] = "info"
    kind: str = Field(default="info", max_length=32)
    rooms: list[str] = rooms_field()
    camera: str = Field(default="", max_length=64)
    seconds: int = Field(default=0, ge=0, le=7 * 24 * 3600,
                         description="How long it stays up; 0 until cleared.")
    actions: list[AlertAction] = Field(default_factory=list, max_length=4)
    clear: bool = False


def _buttons(body: AlertBody, caller: Caller) -> tuple[list[AlertAction], list[str]]:
    """The alert's buttons it may keep, and the labels of those dropped."""
    if body.actions and SERVICE_BUTTONS not in caller.scopes:
        raise ActionError(
            "Only Home Assistant's integration can add buttons that call a service.",
            status=403,
        )
    kept, dropped = [], []
    for button in body.actions:
        if safety.guarded_button(button.service, button.data):
            dropped.append(button.label)
        else:
            kept.append(button)
    if dropped:
        log.warning("automation_alert_buttons_dropped", key=body.key, labels=dropped)
    return kept, dropped


async def _alert(ctx: Any, body: AlertBody, caller: Caller) -> dict[str, Any]:
    buttons, dropped = _buttons(body, caller)
    rooms = rooms_or_all(body.rooms)
    data = body.model_dump(mode="json")
    data["rooms"] = rooms
    data["actions"] = [b.model_dump(mode="json") for b in buttons]
    # The walls: exactly the `house_alert` event, as Home Assistant would have fired it.
    ctx.house.on_house_alert({"event_type": "house_alert", "data": data})
    targets = None if "all" in rooms else rooms
    if body.clear:
        tvs = await to_tvs(ctx, "clear_alert", {"key": body.key}, None)
    else:
        tvs = await to_tvs(ctx, "show_alert", {
            "key": body.key, "kind": body.kind, "title": body.title or body.key,
            "message": body.message, "camera": body.camera, "seconds": body.seconds,
            "actions": data["actions"],
        }, targets)
    out = {"ok": True, "key": body.key, "active": body.key in ctx.house.alerts, "tvs": tvs}
    if dropped:
        out["dropped_buttons"] = dropped
    return out


@action(
    "alert", scope=SCREENS, model=AlertBody, title="Raise an alert",
    description="""Raise an alert on every screen in some rooms (or all screens): an
    attention card on the walls and tablets and a chip on the TVs, until it is cleared,
    dismissed or its seconds run out. Raising the same key again replaces it; `clear: true`
    takes it down. For something urgent the household must notice, not for chat.""",
    said="raised an alert", target=lambda b: b.key,
)
async def alert(ctx: Any, body: AlertBody, caller: Caller) -> dict[str, Any]:
    return await _alert(ctx, body, caller)


class ClearAlertBody(BaseModel):
    key: str = Field(min_length=1, max_length=120, description="The key the alert was raised with.")


@action(
    "clear_alert", scope=SCREENS, model=ClearAlertBody, title="Clear an alert",
    description="Take an alert down from every screen, by the key it was raised with.",
    idempotent=True, said="cleared an alert", target=lambda b: b.key,
)
async def clear_alert(ctx: Any, body: ClearAlertBody, caller: Caller) -> dict[str, Any]:
    return await _alert(ctx, AlertBody(key=body.key, clear=True), caller)


# --- display ------------------------------------------------------------------


class DisplayBody(BaseModel):
    """The `display_request` event's data, plus screens by id and a page."""

    what: Literal["camera", "message", "page", "clear"]
    camera: str = Field(default="", max_length=64)
    title: str = Field(default="", max_length=60)
    message: str = Field(default="", max_length=300)
    page: str = Field(default="", max_length=64)
    seconds: int = Field(default=60, ge=5, le=3600)
    rooms: list[str] = rooms_field()
    screens: list[str] = screens_field()


async def _display(ctx: Any, body: DisplayBody) -> dict[str, Any]:
    if body.what == "camera" and not body.camera:
        raise ActionError("Which camera?")
    if body.what == "page" and not body.page:
        raise ActionError("Which page?")
    rooms = clean_rooms(body.rooms)
    screens = [s.strip() for s in body.screens if s.strip()]
    panel_ids, tv_named = split_screens(ctx, screens)
    data = body.model_dump(mode="json")
    data["rooms"] = rooms or ([] if screens else ["all"])
    data["screens"] = panel_ids
    # The walls: `display_request`'s own handler.
    walls = ctx.house.display(data) if rooms or panel_ids or not screens else []

    # The TVs: the command the voice bridge sends for the same thing.
    targets: list[str] | None = rooms + tv_named if rooms or screens else None
    tv_action = TV_PAGES.get(body.page) if body.what == "page" else TV_ACTION[body.what]
    tvs: list[str] = []
    if tv_action and (targets is None or targets):
        tv_data: dict[str, Any] = {"seconds": body.seconds}
        if body.what == "camera":
            tv_data["camera"] = body.camera
        elif body.what == "message":
            tv_data.update(title=body.title, message=body.message)
        tvs = await to_tvs(ctx, tv_action, tv_data, targets)
    return {"ok": True, "walls": walls, "tvs": tvs}


@action(
    "display", scope=SCREENS, model=DisplayBody, title="Show something on screens",
    description="""A camera, a message or a page on the screens in some rooms (or named
    screens, or every screen), or take it down (`what: clear`).""",
    mcp=False, said="put something on the screens", target=lambda b: b.what,
)
async def display(ctx: Any, body: DisplayBody, caller: Caller) -> dict[str, Any]:
    return await _display(ctx, body)


class MessageBody(BaseModel):
    message: str = Field(min_length=1, max_length=300, description="The words to show.")
    title: str = Field(default="", max_length=60)
    seconds: int = Field(default=60, ge=5, le=3600, description="How long it stays up.")
    rooms: list[str] = rooms_field()
    screens: list[str] = screens_field()


@action(
    "show_message", scope=SCREENS, model=MessageBody, title="Show a message",
    description="""Show a short message over whatever the screens are showing, for some
    seconds, then it goes by itself. Quiet: no chime (use announce for that). Rooms or
    screens narrow it; neither means every screen in the house.""",
    said="showed a message on the screens",
)
async def show_message(ctx: Any, body: MessageBody, caller: Caller) -> dict[str, Any]:
    return await _display(ctx, DisplayBody(what="message", **body.model_dump()))


class CameraBody(BaseModel):
    camera: str = Field(min_length=1, max_length=64,
                        description="The camera's name, as Frigate or Home Assistant names it.")
    title: str = Field(default="", max_length=60)
    seconds: int = Field(default=60, ge=5, le=3600)
    rooms: list[str] = rooms_field()
    screens: list[str] = screens_field()


@action(
    "show_camera", scope=SCREENS, model=CameraBody, title="Show a camera",
    description="""Show one camera's live picture on the screens for some seconds (who is
    at the door, the baby's room). Viewing only: nothing here opens, unlocks or arms
    anything.""",
    said="showed a camera on the screens", target=lambda b: b.camera,
)
async def show_camera(ctx: Any, body: CameraBody, caller: Caller) -> dict[str, Any]:
    return await _display(ctx, DisplayBody(what="camera", **body.model_dump()))


class PageBody(BaseModel):
    page: str = Field(min_length=1, max_length=64,
                      description="A page of the screen's board, or a TV page: home, weather, "
                                  "morning, night, cameras.")
    rooms: list[str] = rooms_field()
    screens: list[str] = screens_field()


@action(
    "show_page", scope=SCREENS, model=PageBody, title="Show a page",
    description="Turn the screens to one page of the board they show (or a TV page).",
    said="turned the screens to a page", target=lambda b: b.page,
)
async def show_page(ctx: Any, body: PageBody, caller: Caller) -> dict[str, Any]:
    return await _display(ctx, DisplayBody(what="page", **body.model_dump()))


class ClearBody(BaseModel):
    rooms: list[str] = rooms_field()
    screens: list[str] = screens_field()


@action(
    "clear_screens", scope=SCREENS, model=ClearBody, title="Clear the screens",
    description="Take down a message or camera shown on the screens, before its time is up.",
    idempotent=True, said="cleared the screens",
)
async def clear_screens(ctx: Any, body: ClearBody, caller: Caller) -> dict[str, Any]:
    return await _display(ctx, DisplayBody(what="clear", **body.model_dump()))


# --- announce -------------------------------------------------------------------


class AnnounceBody(BaseModel):
    message: str = Field(min_length=1, max_length=300)
    title: str = Field(default="", max_length=60)
    seconds: int = Field(default=60, ge=10, le=600)
    rooms: list[str] = rooms_field()
    chime: bool = True


@action(
    "announce", scope=SCREENS, model=AnnounceBody, title="Make an announcement",
    description="""An announcement over whatever is on, with a soft chime, on every screen
    in the rooms (all when none): "Dinner is ready". For the whole household to notice now.""",
    said="made an announcement",
)
async def announce(ctx: Any, body: AnnounceBody, caller: Caller) -> dict[str, Any]:
    from homeframe.tv import notes

    out = await notes.announce(
        ctx, body.message.strip(), title=body.title, seconds=body.seconds,
        rooms=rooms_or_all(body.rooms), chime=body.chime,
    )
    return {"ok": True, "walls": out["walls"], "tvs": out["sent"]}


# --- the photo frame: TVs, Frames and resting walls ------------------------------


class PhotoBody(BaseModel):
    rooms: list[str] = rooms_field()
    screens: list[str] = screens_field()


def _photo_state(ctx: Any, panel: Any) -> str:
    """What "next photo" did on one wall, tablet or Frame: `advanced`,
    `offline`, or `not_photos` (it is not set to show photos)."""
    from homeframe.core import frames

    shows_photos = frames.is_frame(panel) or panel.screen.idle_mode == "photos"
    if not shows_photos:
        return "not_photos"
    if not panel.is_online:
        return "offline"
    if frames.is_frame(panel):
        delivered = frames.command(ctx, panel.id, "next")["delivered"]
    else:
        # A resting wall's photos (its screensaver): the page moves on when
        # it is resting (runtime/photoframe.js), and ignores this otherwise.
        delivered = ctx.directives.send(panel.id, {"type": "frame", "action": "next"})
    return "advanced" if delivered else "offline"


_PHOTO_WORDS = {
    "advanced": "moved on to the next photo",
    "offline": "is offline, so it did not move on",
    "not_photos": "is not set to show photos (a Frame, or a screensaver in photo mode)",
}


@action(
    "next_photo", scope=SCREENS, model=PhotoBody, title="Next photo",
    description="""Move on to the next picture on the photo screens: Frames, walls and
    tablets whose resting face is photos (it moves on while they are resting), and the TVs'
    photo frame. Say which screens it reached; a screen that is offline or not showing
    photos is named in the answer and left alone.""",
    said="moved the photo frame on",
)
async def next_photo(ctx: Any, body: PhotoBody, caller: Caller) -> dict[str, Any]:
    rooms = clean_rooms(body.rooms)
    named = [s.strip() for s in body.screens if s.strip()]
    walls_named, tv_named = split_screens(ctx, named)
    panels = [
        p for p in ctx.panels.list()
        if (not named and not rooms)
        or p.id in walls_named
        or (p.room_id or "").lower() in rooms
    ]
    screens = []
    for panel in panels:
        state = _photo_state(ctx, panel)
        screens.append({
            "id": panel.id, "name": panel.name, "result": state,
            "said": f"{panel.name} {_PHOTO_WORDS[state]}.",
        })
    tvs: list[str] = []
    if not (named and not tv_named and not rooms):
        targets = (rooms + tv_named) or None
        tvs = await to_tvs(ctx, "next_wallpaper", {}, targets)
    return {"ok": True, "tvs": tvs, "screens": screens,
            "moved_on": [s["id"] for s in screens if s["result"] == "advanced"] + list(tvs)}
