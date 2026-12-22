"""The admin's routes for the Homeframe tablet app (docs/TABLET-APP.md).

Admin only. The tablet's own traffic is the Pi agent's (api/agent.py); these
are the setup guide's steps and the console's buttons, over ADB:

    GET/POST /api/panels/android/apk                 the tablet APK store
    GET/POST /api/panels/android/update-when-idle    the idle-update queue
    POST /api/panels/{id}/android/check              where the tablet stands
    POST /api/panels/{id}/android/pair               Wireless debugging's code
    POST /api/panels/{id}/android/install            the newest build
    POST /api/panels/{id}/android/provision          server, token, secret
    POST /api/panels/{id}/android/home               make it the home app
    POST /api/panels/{id}/android/permissions        grants, keep ADB
    PUT  /api/panels/{id}/android/webview-debugging  DevTools on the board, for measuring
    POST /api/panels/{id}/android/device-owner/check the accounts check
    POST /api/panels/{id}/android/device-owner       dpm set-device-owner
    PUT  /api/panels/{id}/android/exit-pin           the hidden exit's PIN
    PUT  /api/panels/{id}/android/camera             the security-camera stream
    PUT  /api/panels/{id}/android/display            face wake, brightness, burn-in
    PUT  /api/panels/{id}/android/voice              the voice satellite, wake words
    PUT  /api/panels/{id}/android/speaker            the tablet as a speaker (#85)
    PUT  /api/panels/{id}/android/bluetooth-proxy    the tablet as a Bluetooth proxy (#241)
    POST /api/panels/{id}/android/switch-back        back to Fully Kiosk
    GET/PUT /api/panels/{id}/android/volume          sound levels (the screen itself too)

The routes translate HTTP; what each one does is panels/android.py.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.screen_url import screen_base
from homeframe.models.panel import ESPHOME_NAME, SENDSPIN_URL, VOLUME_KINDS, WAKE_WORD
from homeframe.panels import android, app_update, tablet_camera

router = APIRouter(prefix="/api/panels", tags=["android"])


class Target(BaseModel):
    """Where the tablet's ADB answers; omitted, the address that answered at setup."""

    ip: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9.-]+$")
    port: int | None = Field(default=None, ge=1, le=65535)


class Pairing(BaseModel):
    ip: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9.-]+$")
    pair_port: int = Field(ge=1, le=65535)
    code: str = Field(min_length=6, max_length=6)
    # The connect port from the Wireless debugging screen, when already known.
    port: int | None = Field(default=None, ge=1, le=65535)


class Provision(Target):
    # This server as the tablet reaches it. Omitted: the address the admin
    # was opened on, as the Pi installer uses (api/provision.py).
    server_url: str | None = Field(default=None, max_length=512)


class CameraBody(BaseModel):
    """The security-camera stream. Absent fields keep what is set; `url`
    null clears it. The URL is untyped on purpose: checked by
    panels/tablet_camera.py, whose refusals never repeat it, where a typed
    field's 422 would echo it back (and a password in it)."""

    enabled: bool | None = None
    # off, always, or only when nobody is home; wins over `enabled`.
    mode: Literal["off", "always", "away"] | None = None
    motion_sensor: bool | None = None
    url: Any = None
    only_when_plugged: bool | None = None
    resolution: str | None = Field(default=None, max_length=16)
    fps: int | None = None
    bitrate_kbps: int | None = None
    # A wall screen's camera mounted upside down (a tablet's app ignores it).
    upside_down: bool | None = None
    # A wall screen's picture settings; null is "the camera's own" / "automatic".
    sharpness: int | None = Field(default=None, ge=0, le=10)
    mains_hz: Literal[50, 60] | None = None


class DisplayBody(BaseModel):
    """Display care (models/panel.py `TabletDisplay`). Absent fields keep what is set."""

    face_wake: bool | None = None
    auto_brightness: bool | None = None
    burn_in_shift: bool | None = None
    burn_in_minutes: int | None = Field(default=None, ge=1, le=60)
    burn_in_px: int | None = Field(default=None, ge=1, le=12)
    orientation: Literal[
        "auto", "landscape", "landscape_reverse", "portrait", "portrait_reverse"
    ] | None = None


class VoiceBody(BaseModel):
    """The voice satellite (models/panel.py `TabletVoice`). Absent fields keep
    what is set; `second_wake_word` sent as null is none, `sensitivity` sent
    as null is standard, and `name` sent as "" is back to `homeframe-<panel id>`."""

    enabled: bool | None = None
    wake_word: str | None = Field(default=None, pattern=WAKE_WORD)
    second_wake_word: str | None = Field(default=None, pattern=WAKE_WORD)
    name: str | None = Field(default=None, pattern=f"^$|{ESPHOME_NAME}")
    sensitivity: Literal["less", "more", "most"] | None = None


class SpeakerBody(BaseModel):
    """The tablet as a speaker (models/panel.py `TabletSpeaker`). Absent fields
    keep what is set; `server_url` sent as "" or null is back to the Music
    Assistant connection's."""

    enabled: bool | None = None
    server_url: str | None = Field(default=None, pattern=f"^$|{SENDSPIN_URL}", max_length=255)
    duck: bool | None = None


class BluetoothProxyBody(BaseModel):
    """The tablet as a Bluetooth proxy (models/panel.py `TabletBluetoothProxy`)."""

    enabled: bool | None = None


class ExitPin(BaseModel):
    # Write-only: digits, never echoed. null clears it.
    pin: str | None = Field(default=None, pattern=r"^[0-9]{4,12}$")


class Queue(BaseModel):
    panels: list[str] | None = None


# --- the store and the queue ------------------------------------------------


@router.get("/android/apk")
def list_apks(_admin: User = Depends(require_admin)) -> dict[str, Any]:
    """`newest_build`: the newest one's version when it is the tablet app's, the
    build "Download the app" and the app's own update offer (#111)."""
    build = app_update.newest()
    return {
        "apks": android.apks(),
        "newest": android.newest(),
        "newest_build": build.offer() if build else None,
    }


@router.post("/android/apk")
async def upload_apk(
    file: UploadFile = File(...), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return {"ok": True, "apk": await android.save_apk(await file.read())}


@router.post("/android/update-when-idle")
async def update_when_idle(
    body: Queue | None = None,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Queue set-up tablets (all, or `panels`) for the newest build; each installs
    when nobody has touched it for five minutes (checked every 2 min)."""
    return {"queued": android.update_when_idle(ctx, (body or Queue()).panels)}


@router.get("/android/update-when-idle")
def update_queue(_admin: User = Depends(require_admin)) -> dict[str, Any]:
    return {"queued": android.queued()}


# --- one tablet ---------------------------------------------------------------


@router.post("/{panel_id}/android/check")
async def check(
    panel_id: str, body: Target,
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """The guide's poll: unreachable / unauthorized / offline / ready."""
    return await android.check(ctx, panel_id, body.ip, body.port)


@router.post("/{panel_id}/android/pair")
async def pair(
    panel_id: str, body: Pairing,
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await android.pair(ctx, panel_id, body.ip, body.pair_port, body.code, body.port)


@router.post("/{panel_id}/android/install")
async def install(
    panel_id: str, body: Target,
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await android.install(ctx, panel_id, body.ip, body.port)


@router.post("/{panel_id}/android/provision")
async def provision(
    panel_id: str, body: Provision, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Hand the app this server, its token and the discovery secret. Neither
    secret is in the answer."""
    server_url = (body.server_url or screen_base(request, ctx)).strip()
    return await android.provision(
        ctx, panel_id, server_url, body.ip, body.port, actor=admin.id, request=request
    )


@router.post("/{panel_id}/android/home")
async def make_home(
    panel_id: str, body: Target,
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await android.make_home(ctx, panel_id, body.ip, body.port)


@router.post("/{panel_id}/android/permissions")
async def permissions(
    panel_id: str, body: Target,
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await android.grant(ctx, panel_id, body.ip, body.port)


class WebViewDebugging(Target):
    on: bool


@router.put("/{panel_id}/android/webview-debugging")
async def webview_debugging(
    panel_id: str, body: WebViewDebugging, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Chrome DevTools on the tablet's board (docs/TABLET-APP.md): off unless
    turned on here."""
    return await android.webview_debugging(
        ctx, panel_id, body.on, body.ip, body.port, actor=admin.id, request=request
    )


@router.post("/{panel_id}/android/device-owner/check")
async def owner_check(
    panel_id: str, body: Target,
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await android.owner_check(ctx, panel_id, body.ip, body.port)


@router.post("/{panel_id}/android/device-owner")
async def device_owner(
    panel_id: str, body: Target, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await android.make_owner(
        ctx, panel_id, body.ip, body.port, actor=admin.id, request=request
    )


@router.put("/{panel_id}/android/exit-pin")
def put_exit_pin(
    panel_id: str, body: ExitPin, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """The PIN behind the app's hidden exit, reaching the tablet with its next
    config. Never in an answer: only whether one is set."""
    has = android.set_exit_pin(ctx, panel_id, body.pin, actor=admin.id, request=request)
    return {"has_exit_pin": has}


@router.put("/{panel_id}/android/camera")
def put_camera(
    panel_id: str, body: CameraBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """The tablet's front camera as a security camera: pushed over RTSP to
    go2rtc, for Frigate. The answer has the URL masked, never in full."""
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return tablet_camera.update(ctx, panel_id, sent, actor=admin.id, request=request,
                                tablet_only=True)


@router.put("/{panel_id}/android/display")
def put_display(
    panel_id: str, body: DisplayBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Face wake, auto brightness and the burn-in shift, run on the tablet."""
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return android.set_display(ctx, panel_id, sent, actor=admin.id, request=request)


@router.put("/{panel_id}/android/voice")
def put_voice(
    panel_id: str, body: VoiceBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """The tablet as a Home Assistant voice satellite: on, wake words, name."""
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return android.set_voice(ctx, panel_id, sent, actor=admin.id, request=request)


@router.put("/{panel_id}/android/speaker")
def put_speaker(
    panel_id: str, body: SpeakerBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """The tablet as a speaker: a Music Assistant player (Sendspin) and a
    media player in Home Assistant."""
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return android.set_speaker(ctx, panel_id, sent, actor=admin.id, request=request)


@router.put("/{panel_id}/android/bluetooth-proxy")
def put_bluetooth_proxy(
    panel_id: str, body: BluetoothProxyBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """The tablet as a Home Assistant Bluetooth proxy: passive scanning on
    its ESPHome device."""
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return android.set_bluetooth_proxy(ctx, panel_id, sent, actor=admin.id, request=request)


@router.post("/{panel_id}/android/switch-back")
async def switch_back(
    panel_id: str, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Back to Fully Kiosk: kind `fully` again and a new token, which re-points
    Fully and cuts the app off. The token is not in the answer: Fully gets it
    from the server, and nothing else needs it."""
    return await android.switch_back(
        ctx, panel_id, base_url=screen_base(request, ctx), actor=admin.id, request=request
    )


class VolumeBody(BaseModel):
    """Sound levels (models/panel.py `TabletVolume`); absent ones keep what is
    set. `percent`, the one level of an older sheet, is `replies` and
    `announcements` together, unless those are sent as well."""

    percent: int | None = Field(default=None, ge=0, le=100)
    replies: int | None = Field(default=None, ge=0, le=100)
    announcements: int | None = Field(default=None, ge=0, le=100)
    calls: int | None = Field(default=None, ge=0, le=100)
    alarms: int | None = Field(default=None, ge=0, le=100)


def _own_tablet(ctx: AppContext, who, panel_id: str):
    """A screen sets its own volume; a signed-in person any tablet's."""
    if not isinstance(who, User) and getattr(who, "id", None) != panel_id:
        raise HTTPException(status_code=403, detail="A screen sets only its own volume")
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise HTTPException(status_code=404, detail="Panel not found")
    if panel.platform != "android":
        raise HTTPException(
            status_code=409, detail="Only a tablet running the Homeframe app has a volume"
        )
    return panel


@router.get("/{panel_id}/android/volume")
def read_volume(
    panel_id: str, ctx: AppContext = Depends(get_context), who=Depends(require_viewer)
) -> dict:
    """`percent`: the media stream as the tablet last reported it; `levels`:
    each kind of sound as the Volume sheet shows it (panels/android.py)."""
    panel = _own_tablet(ctx, who, panel_id)
    return {
        "percent": panel.android.media_volume if panel.android else None,
        "levels": android.volume_levels(ctx, panel),
    }


@router.put("/{panel_id}/android/volume")
def put_volume(
    panel_id: str,
    body: VolumeBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    """Saved on the panel and sent to the app at once; `percent` in the answer
    is the media stream the app is asked for (the louder of replies and
    announcements)."""
    _own_tablet(ctx, who, panel_id)
    sent = {kind: getattr(body, kind) for kind in VOLUME_KINDS}
    if body.percent is not None:
        for kind in ("replies", "announcements"):
            if sent[kind] is None:
                sent[kind] = body.percent
    if all(level is None for level in sent.values()):
        raise HTTPException(status_code=422, detail="No level to set")
    actor = who.id if isinstance(who, User) else f"panel:{panel_id}"
    return android.set_volume_levels(ctx, panel_id, sent, actor=actor, request=request)
