"""The household inbox, for the admin (panels/inbox.py, inbox/; #127, #52).

  GET    /api/inbox                          the items, newest first, the pending count
  POST   /api/inbox/upload                   a photo or a PDF dropped on the admin
  POST   /api/inbox/text                     words pasted in (an email, a message)
  POST   /api/inbox/link                     a photo by its link, kept as the link (inbox/links.py)
  GET    /api/inbox/{id}/file                the file as it was shared (its checked type)
  POST   /api/inbox/{id}/read                read it (again) for proposals
  POST   /api/inbox/{id}/proposals/{pid}     approve (with edits) or reject one
  POST   /api/inbox/{id}                     mark it done, dismissed or pending again
  DELETE /api/inbox/{id}                     delete it and its file

All admin. Items also come in from someone's own Homeframe app
(`POST /api/agent/personal/share`), the email mailbox (inbox/email.py) and the
Telegram bot (inbox/telegram.py).
Settings are api/inbox_settings.py.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.inbox import decide
from homeframe.inbox.service import reader_for, service_of
from homeframe.panels.inbox import MAX_BYTES, inbox_of, public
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
        # Whether anything reads the inbox (Inbox settings): off, it is a to-do.
        "reading": reader_for(ctx) is not None,
    }


@router.post("/upload")
async def upload(
    request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Multipart `file` (a photo or a PDF) and an optional `note`."""
    import asyncio

    from starlette.datastructures import UploadFile

    declared = request.headers.get("content-length") or ""
    if declared.isdigit() and int(declared) > MAX_BYTES + 64 * 1024:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "That file is larger than 25 MB.")
    form = await request.form(max_files=1, max_fields=4)
    try:
        upload_file = form.get("file")
        if not isinstance(upload_file, UploadFile):
            raise Invalid("Choose a photo or a PDF.")
        data = await upload_file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE,
                                "That file is larger than 25 MB.")
        name, note = upload_file.filename or "", str(form.get("note") or "")
    finally:
        await form.close()
    record = await asyncio.to_thread(
        inbox_of(ctx).add, data, name=name, note=note, by=f"user:{admin.id}",
        by_name=admin.name, via="admin",
    )
    ctx.audit.record(actor=f"user:{admin.id}", action="inbox.add", target=record["id"],
                     detail={"kind": record["kind"], "via": "admin"}, request=request)
    service_of(ctx).added(record)
    return public(inbox_of(ctx).get(record["id"]))


class TextBody(BaseModel):
    text: str = Field(min_length=1, max_length=40_000)
    note: str = Field(default="", max_length=300)


@router.post("/text")
async def add_text(
    body: TextBody, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    record = inbox_of(ctx).add_text(body.text, name="", note=body.note,
                                    by=f"user:{admin.id}", by_name=admin.name, via="admin")
    ctx.audit.record(actor=f"user:{admin.id}", action="inbox.add", target=record["id"],
                     detail={"kind": "text", "via": "admin"}, request=request)
    service_of(ctx).added(record)
    return public(inbox_of(ctx).get(record["id"]))


class LinkBody(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    note: str = Field(default="", max_length=300)


@router.post("/link")
async def add_link(
    body: LinkBody, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """A photo by its link: fetched once to check it is a photo, then kept as the link."""
    from homeframe.inbox import links

    url = links.clean(body.url)
    photo = await links.fetch(ctx, url)
    record = inbox_of(ctx).add_link(url, photo.content_type, name="", note=body.note,
                                    by=f"user:{admin.id}", by_name=admin.name, via="admin")
    ctx.audit.record(actor=f"user:{admin.id}", action="inbox.add", target=record["id"],
                     detail={"kind": "photo", "via": "admin", "link": True}, request=request)
    service_of(ctx).added(record)
    return public(inbox_of(ctx).get(record["id"]))


#: Shown in the admin's own tab, never run: no script in a PDF or an SVG-like
#: file reaches the admin's origin.
_FILE_HEADERS = {
    "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; "
    "style-src 'unsafe-inline'; object-src 'self'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, no-store",
}


@router.get("/{item_id}/file")
async def item_file(
    item_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> Response:
    try:
        path, record = inbox_of(ctx).file(item_id)
    except RecordNotFound:
        raise _missing() from None
    if record.get("link") and not record.get("file_gone"):
        # A photo by its link: fetched for this look, through the same checks.
        from homeframe.inbox import links

        photo = await links.fetch(ctx, str(record["link"]))
        return Response(photo.data, media_type=photo.content_type, headers={
            **_FILE_HEADERS,
            "Content-Disposition": f'inline; filename="inbox-{record["id"]}.{photo.ext}"'})
    if path is None or not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "The original was deleted (the inbox keeps them for a while only).")
    return FileResponse(
        path,
        media_type=str(record["content_type"]),
        headers={
            **_FILE_HEADERS,
            "Content-Disposition": f'inline; filename="inbox-{record["id"]}.{record["ext"]}"',
        },
    )


@router.post("/{item_id}/read")
async def read_item(
    item_id: str, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Read it in the background; the item says `reading.state` queued at once."""
    inbox_of(ctx).get(item_id)
    if not service_of(ctx).submit(item_id):
        raise Invalid("Reading is off. Choose who reads the inbox under Inbox settings.")
    ctx.audit.record(actor=f"user:{admin.id}", action="inbox.read_asked", target=item_id,
                     request=request)
    return public(inbox_of(ctx).get(item_id))


class DecisionBody(BaseModel):
    action: Literal["approve", "reject"]
    #: A person's changes before approving (inbox/decide.py `EDITABLE`).
    edits: dict[str, Any] | None = None


@router.post("/{item_id}/proposals/{proposal_id}")
async def decide_proposal(
    item_id: str, proposal_id: str, body: DecisionBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    who = decide.admin_decider(admin)
    if body.action == "reject":
        return public(decide.reject(ctx, item_id, proposal_id, who, request=request))
    try:
        record = await decide.approve(ctx, item_id, proposal_id, who, body.edits,
                                      request=request)
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return public(record)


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
    item_id: str, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    try:
        inbox_of(ctx).delete(item_id)
    except RecordNotFound:
        raise _missing() from None
    ctx.audit.record(actor=f"user:{admin.id}", action="inbox.delete", target=item_id,
                     request=request)
    return {"ok": True}
