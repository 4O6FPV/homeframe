"""Frames in the admin, and what a Frame's page asks for (core/frames.py).

  GET    /api/panels/{id}/frame          its settings (null: not a Frame), and the defaults
  PUT    /api/panels/{id}/frame          make it a Frame, or save a Frame's settings
  DELETE /api/panels/{id}/frame          back to an ordinary screen
  POST   /api/panels/{id}/frame/command  {action: next|previous|pause|resume}
  PUT    /api/panels/{id}/frame/album    {album: <id> | null}
  GET    /api/frame/photo/{kind}/{ref}   when and where a photo was taken (a caption)
  GET    /api/panels/{id}/frame/suggestions      the photos that fit this screen best (#83)
  POST   /api/panels/{id}/frame/suggestions/add  {ref, album}: one of them into an album

The Home Assistant integration reaches the same commands through
`/api/integration/v1/frame` (api/integration.py), and an automation API can
call `core.frames.command` and `set_album` the same way.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, ValidationError

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core import frames
from homeframe.core.context import AppContext
from homeframe.models.frame import ALBUM_ID, FrameSettings, new_frame
from homeframe.models.panel import Panel

router = APIRouter(prefix="/api", tags=["frames"])

_REF = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _panel(ctx: AppContext, panel_id: str) -> Panel:
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such screen")
    return panel


@router.get("/panels/{panel_id}/frame")
def get_frame(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    panel = _panel(ctx, panel_id)
    return {
        "frame": panel.frame.model_dump(mode="json") if panel.frame else None,
        # What "Make this screen a Frame" saves: photos that fit it first.
        "defaults": new_frame().model_dump(mode="json"),
        "paused": frames.paused(panel.id),
        # What the page will do about dimming: the backlight, or itself.
        "page_dims": frames.page_dims(panel),
        "house_night": bool(getattr(ctx.appearance.get(), "sleep_entity", None)),
    }


@router.put("/panels/{panel_id}/frame")
def put_frame(
    panel_id: str,
    body: FrameSettings,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    panel = _panel(ctx, panel_id)
    try:
        updated = frames.make(ctx, panel.id, body)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    ctx.audit.record(actor=admin.id, action="frame.save", target=panel.id,
                     detail={"new": panel.frame is None}, request=request)
    return updated.public()


@router.delete("/panels/{panel_id}/frame")
def delete_frame(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    panel = _panel(ctx, panel_id)
    if panel.frame is None:
        return panel.public()
    updated = frames.unmake(ctx, panel.id)
    ctx.audit.record(actor=admin.id, action="frame.remove", target=panel.id, request=request)
    return updated.public()


class FrameCommand(BaseModel):
    action: Literal["next", "previous", "pause", "resume"]


@router.post("/panels/{panel_id}/frame/command")
def frame_command(
    panel_id: str,
    body: FrameCommand,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    _panel(ctx, panel_id)
    try:
        return frames.command(ctx, panel_id, body.action)
    except KeyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "That screen is not a Frame") from exc


class FrameAlbum(BaseModel):
    album: str | None = Field(default=None, pattern=ALBUM_ID)


@router.put("/panels/{panel_id}/frame/album")
def frame_album(
    panel_id: str,
    body: FrameAlbum,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    _panel(ctx, panel_id)
    try:
        return frames.set_album(ctx, panel_id, body.album).public()
    except KeyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "That screen is not a Frame") from exc
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No such album") from exc


@router.get("/panels/{panel_id}/frame/suggestions")
async def frame_suggestions(
    panel_id: str,
    scope: Literal["albums", "library"] = "albums",
    limit: int = Query(default=24, ge=1, le=frames.SUGGEST_MOST),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """"Best for this screen": the photos that fit it, best first, and how many
    fit, from the albums it shows or (`scope=library`) all of Immich."""
    return await frames.suggestions(ctx, _panel(ctx, panel_id), scope=scope, limit=limit)


class SuggestionAdd(BaseModel):
    ref: str = Field(pattern=r"^[iu]/[A-Za-z0-9._-]{1,128}$")
    album: str = Field(pattern=ALBUM_ID)


@router.post("/panels/{panel_id}/frame/suggestions/add")
async def frame_suggestion_add(
    panel_id: str,
    body: SuggestionAdd,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """One suggested photo into an album: an Immich album (added there, nothing
    else in Immich touched) or a Homeframe upload album (a copy kept here)."""
    panel = _panel(ctx, panel_id)
    try:
        added = await frames.add_to_album(ctx, panel, body.ref, body.album)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    ctx.audit.record(actor=admin.id, action="frame.suggestion.add", target=panel.id,
                     detail={"ref": body.ref, "album": body.album}, request=request)
    return added


@router.get("/frame/photo/{kind}/{ref}")
async def photo_info(
    kind: str,
    ref: str,
    ctx: AppContext = Depends(get_context),
    who: object = Depends(require_viewer),
) -> dict[str, Any]:
    """A caption for a photo a Frame or a resting wall shows: when it was
    taken and, if this screen allows it, where (a Frame's corner settings, a
    wall's screensaver's). Only Immich photos carry either: an upload had
    its metadata stripped when it was saved (pictures/library.py)."""
    from homeframe.pictures import library

    if not _REF.match(ref):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    caption, place = (frames.caption_choice(ctx, who) if isinstance(who, Panel)
                      else (True, True))
    if not caption:
        # A screen that does not show captions has no business asking.
        return {"taken": None, "place": None}
    info = await library.immich_photo_info(ref) if kind in ("i", "v") else None
    info = dict(info or {"taken": None, "place": None})
    if not place:
        info["place"] = None
    return info
