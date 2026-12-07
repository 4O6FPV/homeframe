"""Entities the panel stops noticing on its own.

Read is `require_viewer` — a panel filters its own chrome, because the dock and
the summary strip are built on the panel from live state.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.models.dashboard import ENTITY_ID_RE
from homeframe.models.ignored import IgnoredEntities

router = APIRouter(prefix="/api/ignored", tags=["ignored"])


class IgnoredBody(BaseModel):
    entity_ids: list[str] = Field(default_factory=list, max_length=512)


@router.get("")
def get_ignored(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    return ctx.ignored.get().model_dump(mode="json")


@router.put("")
def put_ignored(
    body: IgnoredBody,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    for entity_id in body.entity_ids:
        if not ENTITY_ID_RE.match(entity_id):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"{entity_id!r} is not an entity id",
            )
    saved = ctx.ignored.save(IgnoredEntities(entity_ids=body.entity_ids))

    # The panel caches this once per boot — `loadIgnored` in the runtime keeps it
    # for the life of the page, deliberately, so it costs one request rather than
    # one per render. The consequence is that a change here reaches nothing until
    # the page reloads, which is why hiding an entity appeared to do nothing at
    # all until somebody restarted the panel.
    reloaded = ctx.directives.reload_all(by="person")
    return {**saved.model_dump(mode="json"), "panels_reloaded": reloaded}
