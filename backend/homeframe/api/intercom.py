"""The home intercom's door (intercom/calls.py).

`GET /api/intercom`: who this screen or phone can call (rooms, people,
everyone), its calls now and the calls it missed.
`POST /api/intercom/calls` {target, urgent?}: ring a room, a person wherever
they are, or everyone. Answer, decline, hang up and `send` (a walkie-talkie
message is done) under the call's id. `POST /api/intercom/missed/seen`
forgets this end's missed calls.
Every answer is the asker's own view of the call; the other end hears of it
as an `intercom` directive.

`POST /api/intercom/calls/{id}/door-reply` {reply}: a quick reply at the door
(#211), one of the ring's own (`door.replies`), said at the door's speaker by
whoever the door rings for; the ring stays as it is.

`POST /api/intercom/calls/{id}/clip`: the walkie-talkie message, a WAV. The
tablet app sends it with its device token in the header, as it sends its
heartbeat; a phone sends it with its session.
`GET /api/intercom/clips/<token>.wav`: no sign-in, because the Home Assistant
speaker fetches it; the token is single-call, random and gone in ten minutes.

`/api/intercom/ws?call=<id>`: the call's audio, 16 kHz mono PCM16 in binary
frames, relayed to the other end and kept nowhere.
`/api/intercom/video?call=<id>`: a wall's camera in the call (#242), one JPEG
a frame, relayed to the other end's page and kept nowhere. Only on a call
whose view says `video`. A tablet's app sends its front camera's the same way
(`&send=1`: it is shown none, the tablet's page is).
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, WebSocket
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_viewer, ws_origin_allowed
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.intercom.calls import MAX_CLIP_BYTES, IntercomError, intercom_of

log = get_logger(__name__)

router = APIRouter(prefix="/api/intercom", tags=["intercom"])

_TOKEN = re.compile(r"^[0-9a-f]{32}$")
_CALL = re.compile(r"^[0-9a-f]{16}$")


def _fail(error: IntercomError) -> HTTPException:
    # `code` is what a screen says it by, in its language; `name` and
    # `notified` (a missed call went to the person's phone) are for those words.
    return HTTPException(
        status_code=error.status,
        detail={"error": str(error), "code": error.code, **error.detail},
    )


def _asker(ctx: AppContext, who: Any):
    service = intercom_of(ctx)
    return service, service.end_of(who)


@router.get("")
def overview(ctx: AppContext = Depends(get_context), who=Depends(require_viewer)) -> dict:
    service, end = _asker(ctx, who)
    rights = service.rights(end)
    can_call = service.caller_ok(who) and rights["call"]
    return {
        "can_call": can_call,
        "can_answer": rights["answer"],
        # Who does the audio: the tablet app natively, a phone in its browser.
        # A wall with its intercom on is a browser too (#242).
        "audio": "browser" if service.browser_audio(who) else "native",
        "rooms": service.directory(end) if can_call else [],
        "calls": service.calls_for(end),
        "missed": service.missed(end),
    }


@router.post("/missed/seen")
def missed_seen(ctx: AppContext = Depends(get_context), who=Depends(require_viewer)) -> dict:
    service, end = _asker(ctx, who)
    service.clear_missed(end)
    return {"missed": []}


@router.post("/calls")
def place(
    body: dict[str, Any] = Body(...),
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    service, end = _asker(ctx, who)
    if not service.caller_ok(who):
        raise HTTPException(status_code=403, detail="This screen has no microphone to call with")
    try:
        return service.place(end, str(body.get("target", "")), urgent=bool(body.get("urgent")))
    except IntercomError as error:
        raise _fail(error) from error


async def _clip_sender(request: Request, ctx: AppContext):
    """The device token in the header (the tablet app), else a session with CSRF."""
    from homeframe.api.panels import PANEL_TOKEN_HEADER, authenticate_panel_async
    from homeframe.auth.deps import current_user, require_csrf

    if request.headers.get(PANEL_TOKEN_HEADER):
        panel = await authenticate_panel_async(request, ctx)
        if panel is not None:
            return panel
    user = current_user(request, ctx)
    # A wall's page (#242) records in its browser as a phone does, and is
    # known by its screen's cookie.
    who = user or await authenticate_panel_async(request, ctx)
    if who is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    require_csrf(request)
    return who


# Before `/calls/{call_id}/{action}`: routes match in order, and the generic one
# took "clip" as an action, so the app's upload met require_viewer's CSRF check
# and every message was refused (the bedside, 2026-11-03).
@router.post("/calls/{call_id}/clip")
async def clip(call_id: str, request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    who = await _clip_sender(request, ctx)
    body = await request.body()
    if len(body) > MAX_CLIP_BYTES:
        raise HTTPException(status_code=413, detail="A message is 20 seconds at most")
    service, end = _asker(ctx, who)
    try:
        return await service.send_clip(call_id, end, body)
    except IntercomError as error:
        raise _fail(error) from error


class DoorReplyBody(BaseModel):
    #: Which of the ring's quick replies (`door.replies`), from 0.
    reply: int = Field(ge=0, le=63)


# Before the generic route too, for the same reason.
@router.post("/calls/{call_id}/door-reply")
async def door_reply(
    call_id: str,
    body: DoorReplyBody,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    """A quick reply at the door (#211): one of the ring's own replies, said at
    the door's speaker. The ring stays as it is."""
    service, end = _asker(ctx, who)
    try:
        return await service.door_reply(call_id, end, body.reply)
    except IntercomError as error:
        raise _fail(error) from error


@router.post("/calls/{call_id}/{action}")
def act(
    call_id: str,
    action: str,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    service, end = _asker(ctx, who)
    verbs = {
        "answer": service.answer,
        "decline": service.decline,
        "hangup": service.hangup,
        "send": service.finish_recording,
        # A tablet's Stop camera and Start camera in a live call (#242).
        "camera_off": service.camera_off,
        "camera_on": service.camera_on,
    }
    verb = verbs.get(action)
    if verb is None:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        return verb(call_id, end)
    except IntercomError as error:
        raise _fail(error) from error


@router.get("/clips/{name}")
def clip_file(name: str, ctx: AppContext = Depends(get_context)) -> Response:
    token = name.removesuffix(".wav")
    data = intercom_of(ctx).clip(token) if _TOKEN.match(token) else None
    if data is None:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-store"})


async def _relay(
    websocket: WebSocket, call: str, *, video: bool, send_only: bool = False,
) -> None:
    """One end's socket of a live call: its frames to the other end, the
    other end's to it, until the call is over. Sound, or (`video`) a wall's
    camera pictures; nothing of either is kept."""
    ctx: AppContext = websocket.app.state.ctx
    if not ws_origin_allowed(websocket) or not _CALL.match(call):
        await websocket.close(code=4403)
        return
    from homeframe.api.panel_ws import _authenticate
    from homeframe.api.panels import authenticate_panel_async

    panel = await authenticate_panel_async(websocket, ctx)
    who: Any = panel
    if who is None:
        user_id = _authenticate(websocket, ctx)
        who = ctx.users.get(user_id) if user_id else None
    if who is None:
        await websocket.close(code=4401)
        return
    service, end = _asker(ctx, who)
    # Sound waits a second at most; of pictures only the newest is worth showing.
    queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=2 if video else 50)

    def push(data: bytes) -> None:
        # A full queue (a slow end) drops the oldest: late audio is worse than none.
        if queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                queue.get_nowait()
        queue.put_nowait(data)

    try:
        if video:
            detach = service.attach_video(call, end, push, send_only=send_only)
        else:
            detach = service.attach(call, end, push)
    except IntercomError:
        await websocket.close(code=4409)
        return
    await websocket.accept()
    log.info("intercom_video_attached" if video else "intercom_audio_attached",
             call=call, end=end.key)
    take = service.picture if video else service.frame

    async def send() -> None:
        # Until the call ends, from either side: then the socket closes too.
        while service.is_live(call):
            try:
                data = await asyncio.wait_for(queue.get(), timeout=1.0)
            except TimeoutError:
                continue
            await websocket.send_bytes(data)

    async def receive() -> None:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                return
            data = message.get("bytes")
            if data:
                take(call, end, data)

    sender = asyncio.create_task(send())
    receiver = asyncio.create_task(receive())
    try:
        await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (sender, receiver):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        detach()
        with contextlib.suppress(Exception):
            await websocket.close()
        log.info("intercom_video_detached" if video else "intercom_audio_detached",
                 call=call, end=end.key)


@router.websocket("/ws")
async def audio(
    websocket: WebSocket,
    call: str = Query(..., max_length=32),
) -> None:
    await _relay(websocket, call, video=False)


@router.websocket("/video")
async def video(
    websocket: WebSocket,
    call: str = Query(..., max_length=32),
    send: bool = Query(False),
) -> None:
    # `send=1`: a tablet's app, which sends its camera's pictures and is shown
    # none (its page has the socket the other end's arrive on).
    await _relay(websocket, call, video=True, send_only=send)
