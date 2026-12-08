"""An assistant's proposed change to a board, in the admin (#71).

  GET    /api/dashboards/{id}/proposal   the proposal waiting on the board, if any: who
                                         asked, why, what publishing it would change on
                                         the screens, and the tiles and arrangement it
                                         asks for (the editor puts them in the draft)
  DELETE /api/dashboards/{id}/proposal   discard it

There is no publish here on purpose. A person reviews the proposal in the board
editor, which puts it in the board's draft, and publishes it with the board's
own Publish (api/dashboards.py): validated, versioned and rolled back as any
edit. That publish closes the proposal it carried
(core/board_proposals.py `close_if_published`). Admin sessions only: an API key
cannot reach these, so an assistant can never publish or discard as a person.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core import board_proposals as proposals
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger

log = get_logger(__name__)

router = APIRouter(prefix="/api/dashboards", tags=["dashboards"])


@router.get("/{dashboard_id}/proposal")
def get_proposal(
    dashboard_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    board = ctx.dashboards.get_draft(dashboard_id)
    if board is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    found = ctx.dashboards.get_proposal(dashboard_id)
    if found is None:
        return {"proposal": None}
    shown = proposals.content(ctx.dashboards.get_published(dashboard_id) or board)
    return {
        "proposal": {
            "by": {"key": found.by.key, "via": found.by.via, "client": found.by.client},
            "reasons": found.reasons,
            "created_at": found.created_at,
            "updated_at": found.updated_at,
            # Against what the screens show now: what publishing it changes.
            "summary": proposals.diff(shown, found),
            # The draft moved on since: publishing this puts the tiles back as
            # the assistant saw them.
            "outdated": proposals.outdated(found, board),
            # Already in the saved draft (reviewed and saved, not yet published).
            "in_draft": proposals.same(proposals.content(board), found),
            "tiles": found.tiles,
            "arrange": found.arrange.model_dump(mode="json") if found.arrange else None,
        }
    }


@router.delete("/{dashboard_id}/proposal")
def discard_proposal(
    dashboard_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    found = ctx.dashboards.get_proposal(dashboard_id)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No proposal")
    ctx.dashboards.delete_proposal(dashboard_id)
    board = ctx.dashboards.get_draft(dashboard_id)
    ctx.audit.record(
        actor=admin.id,
        action="dashboard.proposal.discard",
        target=dashboard_id,
        detail={"name": board.name if board else dashboard_id, "key": found.by.key,
                "key_id": found.by.key_id, "via": found.by.via},
        request=request,
    )
    log.info("board_proposal_discarded", board=dashboard_id, key=found.by.key_id)
    return {"ok": True}
