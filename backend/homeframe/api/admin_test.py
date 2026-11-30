"""Admin-only test triggers: check what the screens do without waiting for the
house to do it (docs/UI-QUALITY.md, "Test triggers").

Each puts a clearly labelled TEST on the glass, through the same path the real
thing takes, and nothing else:

- `POST /api/admin/test/alert` — a house alert (info, warn or critical) on the
  walls, tablets and phones; never the TVs. Cleared with `/alert/clear`, or by
  Dismiss on any screen, or after `seconds`.
- `POST /api/admin/test/camera` — a camera popup on the named screens only
  (the path Home Assistant's `display_request` takes); never the TVs.
- `POST /api/admin/test/night` — one screen's night face for `seconds`.
- `POST /api/admin/test/tv` — a TEST chip on one TV (or `all`), the way a
  house alert or a rule's chip reaches it (`show_alert`): info, warn, a camera
  chip (OK on it opens that camera), a timer or a reminder. No button runs
  anything; Back puts it away. Cleared with `/tv/clear`, or after `seconds`.
- `POST /api/admin/test/presence` — one account's phone reads as away (or
  home) for `seconds`, and its open phone is rerouted as a real departure
  would; every other account, and the person, are untouched.

Nothing here locks, opens, arms, announces or plays a sound on a speaker.
Every call is logged with who made it.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.errors import NotFound
from homeframe.core.logging import get_logger

log = get_logger(__name__)

router = APIRouter(prefix="/api/admin/test", tags=["admin-test"])

TEST_ALERT_PREFIX = "test-alert-"


class AlertRequest(BaseModel):
    severity: Literal["info", "warn", "critical"] = "warn"
    rooms: list[str] = Field(default_factory=lambda: ["all"], max_length=20)
    seconds: int = Field(default=180, ge=10, le=1800)


class CameraRequest(BaseModel):
    camera: str = Field(min_length=1, max_length=64)
    screens: list[str] = Field(min_length=1, max_length=20)
    seconds: int = Field(default=30, ge=5, le=300)


class NightRequest(BaseModel):
    screen: str = Field(min_length=1, max_length=64)
    seconds: int = Field(default=60, ge=5, le=600)


class TvChipRequest(BaseModel):
    tv: str = Field(min_length=1, max_length=64)
    kind: Literal["info", "warn", "camera", "timer", "reminder"] = "info"
    camera: str = Field(default="", max_length=64)
    seconds: int = Field(default=120, ge=10, le=900)


class TvClearRequest(BaseModel):
    tv: str = Field(min_length=1, max_length=64)


TV_TEST_PREFIX = "test-tv-"
TV_TEST_WORDS = {
    "info": "Test notice",
    "warn": "Test alert",
    "camera": "Test camera",
    "timer": "Test timer done",
    "reminder": "Test reminder",
}


class PresenceRequest(BaseModel):
    user: str = Field(min_length=1, max_length=64)
    away: bool | None = True
    seconds: int = Field(default=120, ge=10, le=900)


def _panel(ctx: AppContext, panel_id: str):
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No screen {panel_id}")
    return panel


@router.post("/alert")
async def test_alert(
    body: AlertRequest, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    words = {"info": "Test notice", "warn": "Test alert", "critical": "Test critical alert"}[
        body.severity
    ]
    key = TEST_ALERT_PREFIX + body.severity
    ctx.house.raise_alert(
        key=key,
        title=f"{words} — nothing is wrong",
        message="Sent from the admin to check the screens",
        kind="test",
        rooms=body.rooms or ["all"],
        seconds=body.seconds,
        severity=body.severity,
        tvs=False,
    )
    log.info("admin_test_alert", by=admin.id, severity=body.severity, rooms=body.rooms)
    return {"key": key}


@router.post("/alert/clear")
async def test_alert_clear(
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    cleared = []
    for key in [k for k in ctx.house.alerts if k.startswith(TEST_ALERT_PREFIX)]:
        await ctx.house.dismiss(key, caller=f"admin-test:{admin.id}")
        cleared.append(key)
    return {"cleared": cleared}


@router.post("/camera")
async def test_camera(
    body: CameraRequest,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    for screen in body.screens:
        _panel(ctx, screen)
    reached = ctx.house.display(
        {
            "what": "camera",
            "camera": body.camera,
            "screens": body.screens,
            "seconds": body.seconds,
            "title": "Test camera popup",
        }
    )
    log.info("admin_test_camera", by=admin.id, camera=body.camera, screens=body.screens)
    return {"screens": reached}


@router.post("/night")
async def test_night(
    body: NightRequest, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    _panel(ctx, body.screen)
    sent = ctx.directives.send(
        body.screen, {"type": "preview", "what": "night", "seconds": body.seconds}
    )
    log.info("admin_test_night", by=admin.id, screen=body.screen, seconds=body.seconds)
    return {"sent": sent}


async def _tv_send(tv: str, message: dict) -> list[str]:
    from homeframe.tv import tvs as tv_store
    from homeframe.tv.pubsub import hub

    msg = {"type": "command", "id": uuid.uuid4().hex[:12], **message}
    if tv == "all":
        return await hub.broadcast(msg)
    try:
        tv_store.get(tv)
    except NotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No TV {tv}") from exc
    return [tv] if await hub.send(tv, msg) else []


@router.post("/tv")
async def test_tv_chip(body: TvChipRequest, admin: User = Depends(require_admin)) -> dict:
    """A TEST chip on a TV: what a TV does when an alert arrives mid-navigation, over an
    app, over its own screens (docs/UI-QUALITY.md, "TV exhaustive crawl")."""
    if body.kind == "camera" and not body.camera:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="A camera chip names a camera"
        )
    key = TV_TEST_PREFIX + body.kind
    data = {
        "key": key,
        "kind": body.kind if body.kind != "warn" else "info",
        "title": f"{TV_TEST_WORDS[body.kind]} — nothing is wrong",
        "message": "Sent from the admin to check the TVs",
        "camera": body.camera if body.kind == "camera" else "",
        "seconds": body.seconds,
        "actions": [],
    }
    reached = await _tv_send(body.tv, {"action": "show_alert", "data": data})
    log.info("admin_test_tv_chip", by=admin.id, tv=body.tv, kind=body.kind, reached=reached)
    return {"key": key, "tvs": reached}


@router.post("/tv/clear")
async def test_tv_clear(body: TvClearRequest, admin: User = Depends(require_admin)) -> dict:
    cleared = []
    for kind in TV_TEST_WORDS:
        key = TV_TEST_PREFIX + kind
        await _tv_send(body.tv, {"action": "clear_alert", "data": {"key": key}})
        cleared.append(key)
    log.info("admin_test_tv_clear", by=admin.id, tv=body.tv)
    return {"cleared": cleared}


@router.post("/presence")
async def test_presence(
    body: PresenceRequest,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    user = ctx.users.get(body.user)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No account {body.user}")
    ctx.presence.force_away(user.id, body.away, body.seconds)
    choice = ctx.presence.choose_for_user(user)
    sent = ctx.presence_switch.push() if ctx.presence_switch is not None else 0
    log.info("admin_test_presence", by=admin.id, user=user.id, away=body.away, seconds=body.seconds)
    return {"board": choice.board_id, "rerouted": sent}
