"""Alarm clocks (alarms/service.py): set, change and answer them from any screen.

`require_viewer`, like cook mode: the bedside panel is where an alarm is set
and silenced, and a signed-in phone may do the same. Every answer is the
whole alarms state, the same body every screen is pushed, so the screen that
pressed Snooze paints from the reply without waiting for the push.

A panel that creates an alarm without naming `panels` gets one that rings on
itself, which is what "set an alarm" on a bedside screen means. A person
signed in elsewhere has to say where it rings.

`GET/PUT /api/alarms/voice-bridge` (admin) is the mirror of Home Assistant's
voice alarms (alarms/voice_bridge.py): which helpers, whose, which screens.
A mirrored alarm (`source: "voice"`) answers PATCH and skip-next with 409.

The sound library (alarms/sounds.py): `GET /api/alarms/sounds` (viewer),
uploads, renames and removals (admin), and `GET /api/alarms/sounds/<id>/file`
with no sign-in at all, because a Home Assistant speaker fetches it too and
a sound is not a secret. `GET/PUT /api/alarms/defaults` (admin): what every
new alarm starts from, so a screen only asks for the time and the days.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from homeframe.alarms.model import AlarmAnswer, AlarmError, AlarmFields
from homeframe.alarms.service import alarms_of
from homeframe.alarms.sounds import MAX_UPLOAD_BYTES
from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext

router = APIRouter(prefix="/api/alarms", tags=["alarms"])


def _caller(who) -> str:
    """"panel:<id>" or "user:<id>", for the log of who silenced what."""
    kind = "user" if isinstance(who, User) else "panel"
    return f"{kind}:{getattr(who, 'id', '?')}"


def _fail(error: AlarmError) -> HTTPException:
    return HTTPException(status_code=error.status, detail=str(error))


@router.get("")
async def read_alarms(
    ctx: AppContext = Depends(get_context),
    _who=Depends(require_viewer),
) -> dict:
    return alarms_of(ctx).state()


@router.get("/voice-bridge")
async def read_voice_bridge(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return alarms_of(ctx).voice.view()


@router.put("/voice-bridge")
async def put_voice_bridge(
    body: dict[str, Any] = Body(...),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    try:
        return alarms_of(ctx).voice.set_config(body)
    except AlarmError as exc:
        raise _fail(exc) from exc


@router.get("/sounds")
async def list_sounds(
    ctx: AppContext = Depends(get_context),
    _who=Depends(require_viewer),
) -> dict:
    return {"sounds": alarms_of(ctx).sounds.list()}


@router.get("/sounds/{sound_id}/file")
async def sound_file(sound_id: str, ctx: AppContext = Depends(get_context)) -> FileResponse:
    try:
        path, media_type = alarms_of(ctx).sounds.file(sound_id)
    except AlarmError as exc:
        raise _fail(exc) from exc
    # An id names one file for good (an upload gets a new id), so it can be kept.
    return FileResponse(path, media_type=media_type,
                        headers={"Cache-Control": "public, max-age=604800"})


@router.post("/sounds")
async def upload_sound(
    file: UploadFile = File(...),
    name: str = Form(""),
    kind: str = Form("alarm"),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    try:
        return alarms_of(ctx).sounds.add(data, file.filename or "", name,
                                         "sleep" if kind == "sleep" else "alarm")
    except AlarmError as exc:
        raise _fail(exc) from exc


@router.patch("/sounds/{sound_id}")
async def change_sound(
    sound_id: str,
    body: dict[str, Any] = Body(...),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    kind = body.get("kind")
    try:
        return alarms_of(ctx).sounds.change(
            sound_id, name=body.get("name"), kind=kind if kind in ("alarm", "sleep") else None
        )
    except AlarmError as exc:
        raise _fail(exc) from exc


@router.delete("/sounds/{sound_id}")
async def remove_sound(
    sound_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    service = alarms_of(ctx)
    used = [a.label or a.time for a in service.all() if sound_id in (a.sound, *a.sounds)]
    if used:
        raise HTTPException(status_code=409, detail=f"Rung by: {', '.join(used[:5])}")
    try:
        service.sounds.remove(sound_id)
    except AlarmError as exc:
        raise _fail(exc) from exc
    return {"ok": True}


def _own_screen(who, panel_id: str) -> None:
    """A screen plays and stops its own sleep sound; a signed-in person any."""
    if not isinstance(who, User) and getattr(who, "id", None) != panel_id:
        raise HTTPException(status_code=403, detail="A screen controls only its own sleep sound")


@router.get("/sleep/{panel_id}")
async def read_sleep_sound(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    _own_screen(who, panel_id)
    return alarms_of(ctx).sleep.block(panel_id)


@router.put("/sleep/{panel_id}")
async def play_sleep_sound(
    panel_id: str,
    body: dict[str, Any] = Body(...),
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    _own_screen(who, panel_id)
    panels = getattr(ctx, "panels", None)
    if panels is not None and panels.get(panel_id) is None:
        raise HTTPException(status_code=404, detail="No such screen")
    try:
        minutes = body.get("minutes")
        return alarms_of(ctx).sleep.play(
            panel_id, str(body.get("sound", "")), volume=int(body.get("volume", 40)),
            minutes=int(minutes) if minutes else None,
        )
    except (TypeError, ValueError) as exc:
        if isinstance(exc, AlarmError):
            raise _fail(exc) from exc
        raise HTTPException(status_code=422, detail="volume and minutes are numbers") from exc


@router.patch("/sleep/{panel_id}")
async def sleep_sound_volume(
    panel_id: str,
    body: dict[str, Any] = Body(...),
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    """Louder or quieter while it plays (the sheet's slider), keeping sound and timer."""
    _own_screen(who, panel_id)
    try:
        return alarms_of(ctx).sleep.set_volume(panel_id, int(body.get("volume", 0)))
    except AlarmError as exc:
        raise _fail(exc) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="volume is a number") from exc


@router.delete("/sleep/{panel_id}")
async def stop_sleep_sound(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    _own_screen(who, panel_id)
    return alarms_of(ctx).sleep.stop(panel_id)


@router.get("/defaults")
async def read_defaults(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return alarms_of(ctx).defaults()


@router.put("/defaults")
async def put_defaults(
    body: dict[str, Any] = Body(...),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    try:
        return alarms_of(ctx).set_defaults(body)
    except AlarmError as exc:
        raise _fail(exc) from exc


@router.post("")
async def create_alarm(
    body: AlarmFields,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    # Only what was sent: the rest comes from the defaults (alarms/service.py).
    fields = body.model_dump(mode="json", exclude_unset=True)
    if not fields.get("panels") and not isinstance(who, User):
        fields["panels"] = [who.id]
    try:
        return alarms_of(ctx).create(fields, from_screen=not isinstance(who, User))
    except AlarmError as exc:
        raise _fail(exc) from exc


@router.patch("/{alarm_id}")
async def update_alarm(
    alarm_id: str,
    patch: dict[str, Any] = Body(...),
    ctx: AppContext = Depends(get_context),
    _who=Depends(require_viewer),
) -> dict:
    try:
        return alarms_of(ctx).update(alarm_id, patch)
    except AlarmError as exc:
        raise _fail(exc) from exc


@router.delete("/{alarm_id}")
async def delete_alarm(
    alarm_id: str,
    ctx: AppContext = Depends(get_context),
    _who=Depends(require_viewer),
) -> dict:
    try:
        return alarms_of(ctx).delete(alarm_id)
    except AlarmError as exc:
        raise _fail(exc) from exc


@router.post("/{alarm_id}/{action}")
async def answer_alarm(
    alarm_id: str,
    action: str,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
    body: AlarmAnswer | None = None,
) -> dict:
    """Snooze, dismiss or skip-next. A screen that pressed it offline sends `at`
    (epoch ms) with it, so a late snooze runs from the press (service.snooze) and a
    late dismiss passes an occurrence the server has not rung yet (service.dismiss)."""
    service = alarms_of(ctx)
    try:
        if action == "snooze":
            pressed_at = body.at if body else None
            return service.snooze(alarm_id, caller=_caller(who), pressed_at=pressed_at)
        if action == "dismiss":
            pressed_at = body.at if body else None
            return service.dismiss(alarm_id, caller=_caller(who), pressed_at=pressed_at)
        if action == "skip-next":
            return service.toggle_skip_next(alarm_id)
    except AlarmError as exc:
        raise _fail(exc) from exc
    raise HTTPException(status_code=404, detail="Not an alarm action")
