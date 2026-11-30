"""House-wide appearance — read by any panel, written by an admin.

Read is `require_viewer` for the same reason the ignore list is: a panel styles
itself, so it has to be able to ask. Write is `require_admin`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from homeframe.api.revision import admin_edit
from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.appearance import Appearance
from homeframe.storage.json_store import Edit

log = get_logger(__name__)

router = APIRouter(prefix="/api/appearance", tags=["appearance"])


@router.get("")
def get_appearance(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    return ctx.appearance.get().model_dump(mode="json")


@router.put("")
def put_appearance(
    body: Appearance,
    edit: Edit = Depends(admin_edit),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    saved = ctx.appearance.save(body, edit=edit)

    # Every panel, because this is house-wide by definition. The runtime reads it
    # once per boot — the same shape as the ignore list — so a change reaches
    # nothing until the page reloads, and a setting that appears to do nothing is
    # worse than not having it.
    reloaded = ctx.directives.reload_all()
    # The trip countdown's calendars, horizon or names may have changed: read
    # again, and tell the TVs if the line did (trips/service.py).
    from homeframe.trips.service import trips_of

    trips_of(ctx).invalidate()
    log.info("appearance_saved", panels_reloaded=reloaded)
    return {**saved.model_dump(mode="json"), "panels_reloaded": reloaded}
