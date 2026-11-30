"""Voice search's door (voice/listen.py): the room's satellite listens once.

`GET /api/voice?room=`: whether this screen can listen, and where. A panel or
a TV listens in its own room; a signed-in person (a phone) names one, and is
offered the rooms that have a satellite (`rooms`). A phone's browser may do its
own speech recognition instead; that never reaches here.
`POST /api/voice/listen` {room?, surface?}: the satellite chimes and listens;
the answer is `{text, room}` or `{detail: {error, code}}` with `no_room`,
`no_satellite`, `busy`, `nothing_heard`, `cancelled`, `not_connected`,
`stt_unavailable`, `failed`.
`POST /api/voice/cancel` {room?}: stop waiting (the press again, Back, leaving).
`GET /api/voice/chime.wav`: the ding the satellite plays (fetched by Home
Assistant for the speaker, so no sign-in; the same 0.3 s for everyone).

A TV calls the same three by its device token, here or on the TVs' listener
(`tv_router`, mounted by tv/server.py); the room is the TV's own.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_viewer
from homeframe.voice.listen import VoiceError, VoiceListen, chime_wav, voice_of

ROOM = r"^[a-z0-9_\-]{1,64}$"


class ListenBody(BaseModel):
    room: str | None = Field(default=None, pattern=ROOM)
    # Which screen pressed it ("wall", "tablet", "phone", "tv"): for the log only.
    surface: str | None = Field(default=None, max_length=16)


def _fail(error: VoiceError) -> HTTPException:
    detail = {"error": error.message, "code": error.code}
    return HTTPException(status_code=error.status, detail=detail)


def _is_person(who: Any) -> bool:
    return hasattr(who, "password_hash")


def _is_tv(who: Any) -> bool:
    return isinstance(who, dict)


def _room_of(who: Any, asked: str | None) -> str | None:
    """A screen's own room (a panel's, a TV's); a person's choice."""
    if _is_person(who):
        return asked
    if _is_tv(who):
        return who.get("room") or None
    return getattr(who, "room_id", None)


def _caller(who: Any, surface: str | None) -> str:
    if _is_tv(who):
        return f"tv:{who.get('id', '?')}:tv"
    kind = "person" if _is_person(who) else "panel"
    return f"{kind}:{getattr(who, 'id', '?')}:{surface or '-'}"


def _tv(x_device_token: str | None = Header(None)) -> dict:
    from homeframe.api.music_mode import _tv_auth

    return _tv_auth(x_device_token)


def screen_or_person(request: Request, x_device_token: str | None = Header(None)) -> Any:
    """A TV by its `x-device-token` (no CSRF: nothing sends it on a browser's
    behalf), else a panel or a signed-in person (`require_viewer`)."""
    if x_device_token:
        return _tv(x_device_token)
    from homeframe.auth.deps import current_panel, current_user, require_csrf

    ctx = get_context(request)
    user = current_user(request, ctx)
    panel = current_panel(request, ctx)
    require_csrf(request)
    return require_viewer(user, panel, None)


def _routes(router: APIRouter, service: Any, who_dep: Any) -> None:
    @router.get("")
    def status(room: str | None = Query(default=None, pattern=ROOM),
               voice: VoiceListen = Depends(service), who=Depends(who_dep)) -> dict[str, Any]:
        body = voice.status(_room_of(who, room))
        person = _is_person(who)
        body["who"] = "person" if person else "screen"
        if person:
            body["rooms"] = voice.rooms()
        return body

    @router.post("/listen")
    async def listen(body: ListenBody, voice: VoiceListen = Depends(service),
                     who=Depends(who_dep)) -> dict[str, Any]:
        try:
            return await voice.listen(_room_of(who, body.room), caller=_caller(who, body.surface))
        except VoiceError as error:
            raise _fail(error) from error

    @router.post("/cancel")
    def cancel(body: ListenBody | None = None, voice: VoiceListen = Depends(service),
               who=Depends(who_dep)) -> dict[str, Any]:
        return {"cancelled": voice.cancel(_room_of(who, body.room if body else None))}


def _service(request: Request) -> VoiceListen:
    return voice_of(get_context(request))


router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.get("/chime.wav")
def chime() -> Response:
    return Response(chime_wav(), media_type="audio/wav",
                    headers={"Cache-Control": "public, max-age=86400"})


_routes(router, _service, screen_or_person)


# --- the TVs' listener ---------------------------------------------------------

# Bound by tv/server.py: the TV listener is its own app.
tv_service: VoiceListen | None = None


def _tv_voice() -> VoiceListen:
    if tv_service is None:
        raise HTTPException(503, {"error": "Voice is not ready", "code": "not_ready"})
    return tv_service


tv_router = APIRouter(prefix="/api/voice", tags=["voice"])
_routes(tv_router, _tv_voice, _tv)
