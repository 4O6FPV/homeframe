"""Signature moments (moments/, docs/MOMENTS.md).

  GET  /api/moments            admin: the settings, and the doorbells found with their cameras
  PUT  /api/moments/settings   admin: change them
  POST /api/moments/dinner     a screen or a signed-in phone: "Dinner's ready", to everyone home
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from homeframe.auth.deps import current_panel, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.moments import settings as moment_settings
from homeframe.moments.dinner import call_dinner
from homeframe.moments.doorbell import doorbell_of
from homeframe.moments.settings import MomentSettings

router = APIRouter(prefix="/api/moments", tags=["moments"])


def _overview(ctx: AppContext) -> dict[str, Any]:
    return {
        "settings": moment_settings.load(ctx).model_dump(mode="json"),
        "doorbells": doorbell_of(ctx).status(),
        # The house's own automation rings its doorbell: left to it (docs/MOMENTS.md).
        "doorbell_left_to_house": moment_settings.house_rings_doorbell(ctx) is not None,
    }


@router.get("")
def overview(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return _overview(ctx)


@router.put("/settings")
async def save_settings(
    body: MomentSettings,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    moment_settings.save(ctx, body)
    if body.doorbell:
        # Saved with the doorbell on: Homeframe rings it again, even where it
        # had left it to the house's own automation.
        moment_settings.note_house_rings_doorbell(ctx, None)
    await doorbell_of(ctx).refresh()
    ctx.audit.record(actor=admin.id, action="moments.settings", target=None,
                     detail={"doorbell": body.doorbell, "dinner": body.dinner},
                     request=request, outcome="ok")
    return _overview(ctx)


@router.post("/dinner")
async def dinner(
    ctx: AppContext = Depends(get_context),
    viewer=Depends(require_viewer),
    panel=Depends(current_panel),
) -> dict[str, Any]:
    """"Dinner's ready" from this screen (its menu) or this phone: `said` is
    what the screen shows ("Told Sam and Jamie.")."""
    person = None
    if panel is None:
        person = getattr(viewer, "person_entity_id", None) or None
    return call_dinner(ctx, panel=panel, person=person).wire()
