"""The household inbox, for the admin (panels/inbox.py; #127, #52).

  GET    /api/inbox              admin: the items, newest first, and the pending count
  GET    /api/inbox/{id}/file    admin: the file as it was shared (its checked type)
  POST   /api/inbox/{id}         admin: mark it done, dismissed or pending again
  DELETE /api/inbox/{id}         admin: delete it and its file

Items come in from someone's own Homeframe app (`POST /api/agent/personal/share`).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.panels.inbox import inbox_of, public
from homeframe.storage.json_store import RecordNotFound

router = APIRouter(prefix="/api/inbox", tags=["inbox"])


def _missing() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "That item is no longer in the inbox.")


@router.get("")
def list_items(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    items = inbox_of(ctx).items()
    return {
        "items": [public(r) for r in items],
        "pending": sum(1 for r in items if r.get("status") == "pending"),
    }


@router.get("/{item_id}/file")
def item_file(
    item_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> FileResponse:
    try:
        path, record = inbox_of(ctx).file(item_id)
    except RecordNotFound:
        raise _missing() from None
    if not path.exists():
        raise _missing()
    # Shown in the admin's own tab, never run: no script in a PDF or an SVG-like
    # file reaches the admin's origin.
    return FileResponse(
        path,
        media_type=str(record["content_type"]),
        headers={
            "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; "
            "style-src 'unsafe-inline'; object-src 'self'",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Content-Disposition": f'inline; filename="inbox-{record["id"]}.{record["ext"]}"',
        },
    )


class MarkBody(BaseModel):
    status: Literal["pending", "done", "dismissed"]


@router.post("/{item_id}")
def mark_item(
    item_id: str,
    body: MarkBody,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    try:
        return public(inbox_of(ctx).mark(item_id, body.status))
    except RecordNotFound:
        raise _missing() from None


@router.delete("/{item_id}")
def delete_item(
    item_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    try:
        inbox_of(ctx).delete(item_id)
    except RecordNotFound:
        raise _missing() from None
    return {"ok": True}
