"""Where is everyone — the answer, the last day of why, and the house's settings.

`GET /api/where/people` is the answer, for anything signed in (a phone's
"who is where"). The rest is the admin's page: `GET /api/where` (each
person's room with its evidence, each room's sensors), `GET
/api/where/timeline` (one lane per source, the last day at most), and `PUT
/api/where/settings`. A person's devices are set on the person
(`PATCH /api/people/{id}` with `where`), a room's floor and cameras on the
room (`PUT /api/rooms/{id}`).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.models.where import WhereSettings

router = APIRouter(prefix="/api/where", tags=["where"])


@router.get("/people")
def where_people(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    snapshot = ctx.where.snapshot()
    return {
        "people": [
            {key: person[key] for key in
             ("entity_id", "name", "room", "room_name", "confidence", "since")}
            for person in snapshot["people"]
        ]
    }


@router.get("")
def where_now(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {**ctx.where.snapshot(), "settings": ctx.where_settings.get().model_dump(mode="json")}


@router.get("/timeline")
def where_timeline(
    hours: float = Query(default=24.0, gt=0, le=24),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return ctx.where.lanes(hours)


@router.put("/settings")
def save_settings(
    body: WhereSettings,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    saved = ctx.where_settings.save(body)
    ctx.audit.record(actor=admin.id, action="where.settings", request=request)
    ctx.where.reload()
    return saved.model_dump(mode="json")
