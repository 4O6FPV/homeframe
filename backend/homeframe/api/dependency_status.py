"""GET /api/status/dependencies: what each optional dependency and feature is doing.

The admin's source for "why is this empty?" and "what is down?" badges
(core/dependency_status.py). Statuses keyed `feature.<id>` are a feature's
own (the registry's feature ids, backend/homeframe/features/registry.yaml);
the rest are dependencies (`immich`, `mqtt`, `speakers`, ...).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext

router = APIRouter(prefix="/api/status", tags=["status"])

FEATURE_PREFIX = "feature."


@router.get("/dependencies")
def dependencies(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    everything = [s.public() for s in ctx.status.all()]
    return {
        "dependencies": [s for s in everything if not s["key"].startswith(FEATURE_PREFIX)],
        "features": [s for s in everything if s["key"].startswith(FEATURE_PREFIX)],
    }
