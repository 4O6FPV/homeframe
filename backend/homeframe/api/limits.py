"""Cover travel limits.

Read is `require_viewer`: a panel needs the limits to build its service calls,
because the clamp has to happen where the call is made rather than being hoped
for afterwards.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.models.dashboard import ENTITY_ID_RE
from homeframe.models.limits import CoverLimits, PositionRange

router = APIRouter(prefix="/api/cover-limits", tags=["cover-limits"])


class RangeBody(BaseModel):
    min: int = Field(ge=0, le=100)
    max: int = Field(ge=0, le=100)


class LimitsBody(BaseModel):
    default: RangeBody
    per_entity: dict[str, RangeBody] = Field(default_factory=dict)


@router.get("")
def get_limits(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    return ctx.cover_limits.get().model_dump(mode="json")


@router.put("")
def put_limits(
    body: LimitsBody,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    for entity_id in body.per_entity:
        if not ENTITY_ID_RE.match(entity_id) or not entity_id.startswith("cover."):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"{entity_id!r} is not a cover entity id",
            )
    limits = CoverLimits(
        default=PositionRange(**body.default.model_dump()),
        per_entity={
            entity_id: PositionRange(**span.model_dump())
            for entity_id, span in body.per_entity.items()
        },
    )
    return ctx.cover_limits.save(limits).model_dump(mode="json")
