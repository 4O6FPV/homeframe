"""Frigate API — FR-W-2 (camera), NFR-3, FR-SEC-3, FR-SEC-6.

Read paths are `require_viewer` rather than `require_admin`: a kitchen panel
must be able to show a camera without holding admin rights. Configuration is
admin-only.

Every camera and stream name is validated against what Frigate itself
published before it is used. FR-SEC-6 requires camera URLs be validated, and
the practical attack is a dashboard JSON naming a stream that points somewhere
else — so the allowlist is Frigate's own camera list, not a pattern match.
"""

from __future__ import annotations

import contextlib

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer, ws_origin_allowed
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.frigate.client import FrigateError
from homeframe.frigate.config import Camera, RtspAuthError, camera_label
from homeframe.ha.errors import HAInvalidURL
from homeframe.ha.urls import normalize_base_url

log = get_logger(__name__)

router = APIRouter(prefix="/api/frigate", tags=["frigate"])

# Snapshots change constantly; a short cache stops a wall of tiles from
# hammering Frigate while keeping the image visibly live.
SNAPSHOT_CACHE_SECONDS = 5


class FrigateConfigRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=2048)
    username: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, max_length=512)
    # Without a new pair the stored one is kept; this removes it.
    clear_credentials: bool = False
    # go2rtc's RTSP login, for the server's own reads of port 8554 (the desk's
    # MJPEG). Absent keeps it; both empty clears it; a username alone keeps
    # the stored password. Write-only: answers carry `rtsp_auth` and the
    # username, never the password. Lengths are checked in the route, not
    # here, so a 422 never echoes the value back.
    rtsp_username: str | None = None
    rtsp_password: str | None = None
    # go2rtc's RTSP port, when the house moved it from 8554; absent keeps it.
    rtsp_port: int | None = Field(default=None, ge=1, le=65535)


class StreamName(BaseModel):
    stream: str = Field(min_length=1, max_length=128)


class WebRTCOffer(BaseModel):
    stream: str = Field(min_length=1, max_length=128)
    # The SDP offer produced by the panel's RTCPeerConnection.
    sdp: str = Field(min_length=1, max_length=64 * 1024)
    type: str = Field(default="offer", pattern="^offer$")


def offers_audio_upstream(sdp: str) -> bool:
    """Does this WebRTC offer send sound to the camera (a talk-back), as against
    only receiving its picture and sound? The audio section's direction: none
    written means send-and-receive. Pure."""
    in_audio = False
    direction = ""
    for raw in sdp.splitlines():
        line = raw.strip()
        if line.startswith("m="):
            if in_audio:
                break
            in_audio = line.startswith("m=audio ")
            direction = "sendrecv"
        elif in_audio and line in ("a=sendrecv", "a=sendonly", "a=recvonly", "a=inactive"):
            direction = line[2:]
    return in_audio and direction in ("sendrecv", "sendonly")


# --- configuration (admin) -------------------------------------------------


async def _tvs_follow() -> None:
    """The TVs reach Frigate at addresses worked out from this connection, show its
    cameras by the household's names (tv/defaults.py): a change is sent to them at once."""
    from homeframe.tv import tvs

    await tvs.push_all()


@router.get("/config")
async def get_frigate_config(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """The connection as it stands now: `verified` is Frigate answering when the page
    looks (and every few minutes, core/reprobe.py), not when it was last saved."""
    from homeframe.core.reprobe import probe_frigate

    await probe_frigate(ctx)
    return ctx.frigate_config.to_public()


@router.post("/config")
async def save_frigate_config(
    body: FrigateConfigRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    try:
        base_url = normalize_base_url(body.base_url)
    except HAInvalidURL as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    # Checked here rather than in a model validator: a validator's 422 echoes
    # the whole body, passwords and all.
    if bool(body.username) != bool(body.password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Give both a username and a password, or neither",
        )
    if len(body.rtsp_username or "") > 128 or len(body.rtsp_password or "") > 512:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The RTSP username or password is too long",
        )
    try:
        ctx.frigate_config.save(
            base_url, username=body.username, password=body.password, verified=False,
            clear_credentials=body.clear_credentials,
            rtsp_username=body.rtsp_username, rtsp_password=body.rtsp_password,
            rtsp_port=body.rtsp_port,
        )
    except RtspAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    from homeframe.core.reprobe import probe_frigate

    result = await probe_frigate(ctx) or {"ok": False}
    log.info(
        "frigate_config_saved", base_url=base_url, ok=result.get("ok"),
        rtsp_auth=ctx.frigate_config.rtsp_credentials() is not None,
    )
    await _tvs_follow()
    return {**result, "connection": ctx.frigate_config.to_public()}


@router.delete("/config")
async def clear_frigate_config(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    ctx.frigate_config.clear()
    ctx.status.clear("frigate")
    await _tvs_follow()
    return {"ok": True}


# --- cameras ---------------------------------------------------------------


@router.get("/cameras")
async def list_cameras(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """Camera list with stream names.

    Note what is *not* here: the go2rtc stream URLs. Those are RTSP endpoints
    that typically embed camera credentials, and relaying the raw Frigate
    config to a panel would hand them over (FR-SEC-3).
    """
    if not ctx.frigate_config.is_configured:
        return {"configured": False, "cameras": []}
    try:
        cameras = await ctx.frigate.cameras()
    except FrigateError as exc:
        # Frigate's own wording (and the HTTP library's, with an address in it)
        # goes to the log; a panel only needs to know the cameras are not there.
        log.info("frigate_cameras_unavailable", error=str(exc))
        return {"configured": True, "cameras": [], "error": "Frigate did not answer"}
    names = ctx.frigate_config.camera_names()
    return {
        "configured": True,
        "cameras": [
            {**camera.to_dict(), "label": camera_label(camera.name, names)} for camera in cameras
        ],
    }


class CameraNames(BaseModel):
    names: dict[str, str] = Field(default_factory=dict, max_length=64)


@router.put("/camera-names")
async def put_camera_names(
    body: CameraNames,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """The household's names for the cameras (the panels, the TVs, the voice)."""
    names = ctx.frigate_config.set_camera_names(body.names)
    await _tvs_follow()
    return {"names": names}


@router.get("/events")
async def list_events(
    camera: str | None = Query(default=None, max_length=128),
    label: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=20, ge=1, le=100),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    await _validated_camera(ctx, camera) if camera else None
    try:
        events = await ctx.frigate.events(camera=camera, label=label, limit=limit)
    except FrigateError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return {"events": events}


@router.get("/snapshot/{camera}")
async def camera_snapshot(
    camera: str,
    # What the tile will actually show, in device pixels. Optional so an older
    # panel (or a curl) still gets a full-size frame.
    h: int | None = Query(default=None, ge=1, le=4320),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> Response:
    await _validated_camera(ctx, camera)
    try:
        body, content_type = await ctx.frigate.snapshot(camera, height=h)
    except FrigateError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return Response(
        content=body,
        media_type=content_type,
        headers={"Cache-Control": f"private, max-age={SNAPSHOT_CACHE_SECONDS}"},
    )


@router.get("/events/{event_id}/snapshot")
async def event_snapshot(
    event_id: str,
    thumbnail: bool = Query(default=False),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> Response:
    if not event_id or len(event_id) > 128 or "/" in event_id or ".." in event_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid event id"
        )
    try:
        body, content_type = await ctx.frigate.event_snapshot(event_id, thumbnail=thumbnail)
    except FrigateError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    # Event snapshots are immutable once the event has ended.
    return Response(
        content=body,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


# --- live ------------------------------------------------------------------


@router.post("/webrtc")
async def webrtc_offer(
    body: WebRTCOffer,
    request: Request,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    """Relay a WHEP offer to go2rtc (NFR-3: hardware-decoded WebRTC first).

    Only the signaling crosses this endpoint. Media flows directly from
    go2rtc to the panel, so we never become a video relay — which is what
    would actually be expensive.

    An offer that sends sound to the camera (talking back, issue 135) is the
    intercom's call and under its rules: whoever may not call may not do it.
    """
    caller = request.client.host if request.client else "unknown"
    if not ctx.stream_limiter.check(caller):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many stream negotiations; slow down",
        )

    # Validate against the allowlist here so an unknown stream is a 404 rather
    # than a 502. Both refuse it, but 502 says "the upstream is broken" and
    # sends whoever is debugging to look at Frigate, when the real answer is
    # that the dashboard names a camera that does not exist.
    await _validated_stream(ctx, body.stream)

    if offers_audio_upstream(body.sdp):
        from homeframe.intercom.calls import intercom_of

        service = intercom_of(ctx)
        if not (service.caller_ok(who) and service.rights(service.end_of(who))["call"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This screen may not talk through a camera",
            )

    try:
        answer = await ctx.frigate.webrtc_offer(
            body.stream, {"type": body.type, "sdp": body.sdp}
        )
    except FrigateError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return answer


@router.post("/warm")
async def warm_stream(
    body: StreamName,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """Have the server hold a stream's camera connection up for a few seconds:
    a tap on a camera is about to open it. Nothing flows to the caller, and a
    stream already warm (or too many warm) is not an error."""
    caller = request.client.host if request.client else "unknown"
    if not ctx.stream_limiter.check(caller):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many stream negotiations; slow down",
        )
    await _validated_stream(ctx, body.stream)
    return {"warming": ctx.frigate.warm(body.stream)}


@router.get("/mjpeg/{camera}")
async def mjpeg_stream(
    camera: str,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> StreamingResponse:
    """MJPEG relay — the CPU-bound last resort (NFR-3).

    Unlike WebRTC, MJPEG genuinely does flow through us, because it is a plain
    HTTP multipart response and there is no signaling to hand off. That is
    another reason it is last: it costs the *server* bandwidth as well as
    costing the panel a CPU core.

    Note this addresses a **camera**, not a go2rtc stream: Frigate's MJPEG
    endpoint takes the camera name and picks its own stream.
    """
    known = await _validated_camera(ctx, camera)
    # The camera's own stream through go2rtc first (live, the camera's motion);
    # Frigate's detection-frame MJPEG only if that cannot start (client.py).
    stream = known.substream or known.default_stream

    async def relay():
        started = False
        if stream:
            try:
                async for chunk in ctx.frigate.mjpeg_live(stream):
                    started = True
                    yield chunk
                return
            except FrigateError as exc:
                if started:
                    log.warning("mjpeg_live_ended", camera=camera, error=str(exc))
                    return
                log.info("mjpeg_live_unavailable", camera=camera, error=str(exc))
        try:
            async for chunk in ctx.frigate.mjpeg(camera):
                yield chunk
        except FrigateError as exc:
            log.warning("mjpeg_relay_failed", camera=camera, error=str(exc))

    return StreamingResponse(
        relay(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store"},
    )


@router.websocket("/mse")
async def mse_stream(websocket: WebSocket, stream: str = Query(..., max_length=128)) -> None:
    """MSE relay — the second rung of the ladder (NFR-3).

    go2rtc's MSE transport is a WebSocket carrying fMP4 segments. Relaying it
    keeps Frigate's address and credentials off the panel, at the cost of the
    bytes passing through us — acceptable because MSE is only reached when
    WebRTC could not be established.
    """
    ctx: AppContext = websocket.app.state.ctx

    # Origin before identity: the handshake carries the session cookie for
    # any page that opens it, ours or not (see `ws_origin_allowed`).
    if not ws_origin_allowed(websocket):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Origin not allowed")
        return

    user = await _authenticate_ws(websocket, ctx)
    if user is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Unauthorized")
        return

    # The cameras are a profile's to see or not (permissions/http.py names
    # every `/api/frigate/` route). That check reads HTTP requests only, and
    # this is a socket: a Guest screen refused the list, the snapshot and the
    # WebRTC offer could still open the picture here (#135).
    permissions = getattr(ctx, "permissions", None)
    if permissions is not None and permissions.get().restricts_anything:
        caller = user if user.startswith("panel:") else f"user:{user}"
        if permissions.check_route(caller, ["cameras"], "/api/frigate/mse") is not None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Not permitted")
            return

    try:
        if stream not in await ctx.frigate.known_streams():
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION, reason="Unknown stream"
            )
            return
    except FrigateError:
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR, reason="Frigate unavailable")
        return

    await websocket.accept()
    try:
        await ctx.frigate.relay_mse(stream, websocket)
    except WebSocketDisconnect:
        pass
    except FrigateError as exc:
        log.warning("mse_relay_failed", stream=stream, error=str(exc))
    finally:
        with contextlib.suppress(Exception):
            await websocket.close()


async def _authenticate_ws(websocket: WebSocket, ctx: AppContext) -> str | None:
    """An admin session *or* a panel device token.

    The panel branch is the one that matters: a kiosk holds a device token and
    no session, so accepting only sessions meant every camera on a real panel
    fell all the way down the transport ladder to MJPEG — which still shows a
    picture, so the panel looked like it was working while quietly using the
    most expensive path (NFR-3). The HTTP endpoints had exactly this bug; the
    socket had its own copy of the check and did not get the fix.
    """
    cookie = websocket.cookies.get(ctx.settings.session_cookie_name)
    if cookie:
        session = ctx.sessions.verify(cookie)
        if session is not None:
            user = ctx.users.get(session.user_id)
            if user is not None and user.token_version == session.token_version:
                return user.id

    from homeframe.api.panels import authenticate_panel_async

    panel = await authenticate_panel_async(websocket, ctx)
    return f"panel:{panel.id}" if panel is not None else None


async def _validated_stream(ctx: AppContext, stream: str) -> None:
    """Reject any stream go2rtc has not published.

    Same allowlist argument as `_validated_camera`, applied to the go2rtc
    stream names rather than Frigate's camera names — the two are different
    namespaces, and a dashboard names both.
    """
    try:
        known = await ctx.frigate.known_streams()
    except FrigateError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    if stream not in known:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown stream: {stream!r}"
        )


async def _validated_camera(ctx: AppContext, camera: str) -> Camera:
    """Reject any camera Frigate has not published.

    The allowlist is Frigate's own camera list rather than a name pattern: a
    dashboard is operator-authored but a malformed or tampered one must not be
    able to steer a request at an arbitrary path (FR-SEC-6).
    """
    try:
        known = await ctx.frigate.camera(camera)
    except FrigateError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    if known is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown camera: {camera!r}"
        )
    return known
