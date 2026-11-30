"""Cook mode (cook/service.py): steps done per recipe, and the kitchen's timers.

`require_viewer`, like the recipes themselves: the kitchen wall that shows a
recipe is a panel, and it is the screen that ticks the steps and starts the
timers. Every answer is the whole cook state, the same body every other screen
is pushed, so the screen that pressed the button paints from the reply without
waiting for the push.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_viewer
from homeframe.auth.users import User
from homeframe.cook.service import MAX_SECONDS, MAX_STEPS, CookError, cook_of
from homeframe.core.context import AppContext

router = APIRouter(prefix="/api/cook", tags=["cook"])


def _fail(error: CookError) -> HTTPException:
    return HTTPException(status_code=error.status, detail=str(error))


def _caller(who) -> str:
    """"panel:<id>" or "user:<id>", for the log of who dismissed what."""
    kind = "user" if isinstance(who, User) else "panel"
    return f"{kind}:{getattr(who, 'id', '?')}"


class StepIn(BaseModel):
    step: int = Field(ge=0, lt=MAX_STEPS)
    done: bool = True


class TimerIn(BaseModel):
    slug: str = Field(min_length=1, max_length=160)
    recipe: str = Field(default="", max_length=200)
    step: int = Field(ge=0, lt=MAX_STEPS)
    key: str = Field(default="", max_length=32)
    label: str = Field(default="", max_length=80)
    seconds: int = Field(ge=1, le=MAX_SECONDS)


@router.get("")
async def read_cook(
    ctx: AppContext = Depends(get_context),
    _who=Depends(require_viewer),
) -> dict:
    return cook_of(ctx).state()


@router.post("/progress/{slug}/step")
async def mark_step(
    slug: str,
    body: StepIn,
    ctx: AppContext = Depends(get_context),
    _who=Depends(require_viewer),
) -> dict:
    try:
        return cook_of(ctx).set_step(slug, body.step, body.done)
    except CookError as exc:
        raise _fail(exc) from exc


@router.post("/progress/{slug}/reset")
async def start_over(
    slug: str,
    ctx: AppContext = Depends(get_context),
    _who=Depends(require_viewer),
) -> dict:
    try:
        return cook_of(ctx).reset(slug)
    except CookError as exc:
        raise _fail(exc) from exc


@router.post("/timers")
async def start_timer(
    body: TimerIn,
    ctx: AppContext = Depends(get_context),
    _who=Depends(require_viewer),
) -> dict:
    try:
        return cook_of(ctx).start(**body.model_dump())
    except CookError as exc:
        raise _fail(exc) from exc


@router.post("/timers/{timer_id}/{action}")
async def control_timer(
    timer_id: str,
    action: str,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    service = cook_of(ctx)
    try:
        if action == "pause":
            return service.pause(timer_id)
        if action == "resume":
            return service.resume(timer_id)
        if action == "cancel":
            return await service.cancel(timer_id, caller=_caller(who))
    except CookError as exc:
        raise _fail(exc) from exc
    raise HTTPException(status_code=404, detail="Not a timer action")
