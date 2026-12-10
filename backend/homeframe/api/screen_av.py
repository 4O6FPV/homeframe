"""A wall screen's microphone, speaker and camera, for the admin (#232).

    GET  /api/panels/{id}/av              what it has, what it uses, the last test
    PUT  /api/panels/{id}/av              which microphone, speaker, camera; volumes; mute
    POST /api/panels/{id}/av/test         run one test: microphone, speaker or camera
    GET  /api/panels/{id}/av/test         that test's result (poll while `running`)
    GET  /api/panels/{id}/av/still        the camera test's one still (JPEG)
    POST /api/panels/{id}/av/setup        install the screen's sound server
    PUT  /api/panels/{id}/voice           the screen as a voice satellite (a wall or a tablet)
    PUT  /api/panels/{id}/camera          the screen's camera as a house camera (a wall or a tablet)
    GET  /api/panels/{id}/av/levels       the board's own Volume sheet: levels and mute
    PUT  /api/panels/{id}/av/levels       ... changed from the screen itself

Admins only, every one of them but the last two: a screen reads and sets its
own levels and mute (never another screen's, never which device is used), as
a tablet does its volume (api/android.py). A test is written to the audit
trail and the screen's history; only levels and one still leave the screen
(panels/av.py).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from homeframe.api.android import CameraBody, VoiceBody
from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.panels import av, tablet_camera

router = APIRouter(prefix="/api/panels", tags=["screen-av"])


class AvBody(BaseModel):
    """Absent fields keep what is set; a device or a volume sent as null is
    back to automatic (models/panel.py `ScreenAv`)."""

    microphone: str | None = Field(default=None, min_length=1, max_length=200)
    speaker: str | None = Field(default=None, min_length=1, max_length=200)
    camera: str | None = Field(default=None, min_length=1, max_length=200)
    speaker_volume: int | None = Field(default=None, ge=0, le=100)
    microphone_volume: int | None = Field(default=None, ge=0, le=100)
    voice_muted: bool | None = None
    # null is each wake word's own (models/panel.py `ScreenAv`).
    wake_sensitivity: Literal["less", "more", "most"] | None = None
    # Live intercom calls on this wall, and its camera in them (#242).
    intercom: bool | None = None
    intercom_camera: bool | None = None


class LevelsBody(BaseModel):
    """What the board's Volume sheet sends: any of the three; absent ones keep
    what is set. The same fields, with the same 0-100, as `AvBody`."""

    speaker_volume: int | None = Field(default=None, ge=0, le=100)
    microphone_volume: int | None = Field(default=None, ge=0, le=100)
    voice_muted: bool | None = None


class TestBody(BaseModel):
    test: Literal["microphone", "speaker", "camera"]
    # The device to test; absent is the one the screen uses.
    device: str | None = Field(default=None, min_length=1, max_length=200)
    # The speaker test's loudness, percent.
    volume: int | None = Field(default=None, ge=0, le=100)


@router.get("/{panel_id}/av")
def get_av(
    panel_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return av.view(ctx, panel_id)


@router.put("/{panel_id}/av")
def put_av(
    panel_id: str, body: AvBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    for switch in av.SWITCHES:
        if sent.get(switch, False) is None:
            sent.pop(switch)
    return av.set_settings(ctx, panel_id, sent, actor=admin.id, request=request)


@router.post("/{panel_id}/av/test")
def post_test(
    panel_id: str, body: TestBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return av.start_test(ctx, panel_id, body.test, device=body.device, volume=body.volume,
                         actor=admin.id, request=request)


@router.get("/{panel_id}/av/test")
def get_test(
    panel_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return {"test": av.test_view(ctx, panel_id)}


@router.get("/{panel_id}/av/still")
def get_still(
    panel_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> Response:
    kept = av.still(ctx, panel_id)
    if kept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No camera picture yet")
    image, taken_at = kept
    return Response(image, media_type="image/jpeg",
                    headers={"Cache-Control": "no-store", "X-Taken-At": taken_at})


@router.post("/{panel_id}/av/setup")
def post_setup(
    panel_id: str, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return av.setup_sound(ctx, panel_id, actor=admin.id, request=request)


@router.put("/{panel_id}/voice")
def put_voice(
    panel_id: str, body: VoiceBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """The screen as a Home Assistant voice satellite: on, wake words, name.
    A tablet's `PUT .../android/voice` under a name that fits a wall too."""
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return av.set_voice(ctx, panel_id, sent, actor=admin.id, request=request)


@router.put("/{panel_id}/camera")
def put_camera(
    panel_id: str, body: CameraBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """The screen's own camera as a house camera: pushed over RTSP to go2rtc,
    for Frigate. A tablet's `PUT .../android/camera` under a name that fits a
    wall too. The answer has the URL masked, never in full."""
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return tablet_camera.update(ctx, panel_id, sent, actor=admin.id, request=request)


def _own_screen(who: Any, panel_id: str) -> str:
    """A screen reads and sets only its own sound; a signed-in person any
    wall's (the tablet's rule, api/android.py `_own_tablet`). The actor."""
    if isinstance(who, User):
        return who.id
    if getattr(who, "id", None) != panel_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="A screen sets only its own volume")
    return f"panel:{panel_id}"


@router.get("/{panel_id}/av/levels")
def get_levels(
    panel_id: str, ctx: AppContext = Depends(get_context), who: Any = Depends(require_viewer),
) -> dict[str, Any]:
    """The speaker and microphone this wall uses, their levels, and the voice
    assistant's mute, for the board's own Volume sheet (panels/av.py)."""
    _own_screen(who, panel_id)
    return av.levels(ctx, panel_id)


@router.put("/{panel_id}/av/levels")
def put_levels(
    panel_id: str, body: LevelsBody, request: Request,
    ctx: AppContext = Depends(get_context), who: Any = Depends(require_viewer),
) -> dict[str, Any]:
    """Saved in the screen's own settings (the ones its admin page edits) and
    sent to its agent at once."""
    actor = _own_screen(who, panel_id)
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return av.set_levels(ctx, panel_id, sent, actor=actor, request=request)
