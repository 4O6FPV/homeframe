"""The morning brief for the screen asking (brief/).

  GET /api/brief/here   a wall or the tablet: the brief of the person it
                        recognized, else of everyone in its room (several:
                        together, `people`), else the house's; a phone: the
                        signed-in person's own; `?person=person.x`, for an
                        admin only: that person's (the brief editor's preview)

A screen never names whose brief it wants: the server decides from where it
is and who is there, so a wall cannot ask for someone's day from a room they
are not in (brief/assemble.py, who sees whose).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from homeframe.auth.deps import current_panel, current_user, get_context, require_viewer
from homeframe.brief.service import BriefService
from homeframe.core.context import AppContext
from homeframe.ha.entity_ids import valid_entity_id

router = APIRouter(prefix="/api/brief", tags=["brief"])


@router.get("/here")
async def brief_here(
    ctx: AppContext = Depends(get_context),
    _viewer: Any = Depends(require_viewer),
    panel: Any = Depends(current_panel),
    user: Any = Depends(current_user),
    person: str | None = None,
) -> dict[str, Any]:
    service = BriefService(ctx)
    if panel is not None:
        return {"brief": await service.for_panel(panel)}
    admin = getattr(user, "role", None) == "admin"
    if person and admin and valid_entity_id(person) and person.startswith("person."):
        return {"brief": await service.for_person(person)}
    return {"brief": await service.for_user(user)}
