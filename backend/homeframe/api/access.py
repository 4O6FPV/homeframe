"""Anonymous-access config — admin-only, both directions (#75).

Unlike appearance there is no panel read path: the record decides what the
*server* serves an unauthenticated request, and the only party who should see
or change that decision is the admin.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from homeframe.api.dashboards import require_window_board
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.access import ViewerAccess

log = get_logger(__name__)

router = APIRouter(prefix="/api/access", tags=["access"])


@router.get("")
def get_access(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    body = ctx.access.get().model_dump(mode="json")
    # Whether local/remote classification can work at all, so the admin can
    # say "set HOMEFRAME_TRUSTED_LOCAL_CIDRS" instead of a guest board that
    # silently never serves.
    body["local_network_configured"] = bool(ctx.settings.trusted_local_networks)
    return body


@router.put("")
def put_access(
    body: ViewerAccess,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    # Published, not merely existing — the same guard as panel reassignment:
    # an anonymous phone served an unpublished board gets a closed socket.
    if body.guest_dashboard_id and ctx.dashboards.get_published(body.guest_dashboard_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Dashboard {body.guest_dashboard_id!r} has never been published. "
                "Publish it first."
            ),
        )
    require_window_board(ctx, body.guest_dashboard_id)
    saved = ctx.access.save(body)
    ctx.audit.record(
        actor=admin.id,
        action="access.update",
        detail={"guest_dashboard_id": saved.guest_dashboard_id},
        request=request,
    )
    return saved.model_dump(mode="json")
