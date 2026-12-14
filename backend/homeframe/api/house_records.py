"""Household records (house_records/store.py): appliances, warranties, manuals.

Adults only: the admin, or a signed-in account linked to a person who is not
marked as a kid (chores/household.py `is_adult`). A screen's device token is
refused, and so is a kid's account: a serial number and a receipt date are
not a wall's business.

- `GET /api/house-records`: every appliance, with the days its warranty has left.
- `POST`, `PUT /{id}`, `DELETE /{id}`: add, change, remove one.
- `POST /{id}/manual` (a PDF upload), `GET /{id}/manual`, `DELETE /{id}/manual`.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse

from homeframe.auth.deps import current_user, get_context, require_csrf
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.house_records.store import (
    MAX_MANUAL_BYTES,
    ApplianceFields,
    RecordsError,
    records_of,
)

router = APIRouter(prefix="/api/house-records", tags=["house-records"])


def require_adult(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> User:
    from homeframe.chores.household import is_adult

    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Authentication required")
    if not is_adult(ctx, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Household records are for adults")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        request.state.audit_actor = user.id
    return user


def _fail(error: RecordsError) -> HTTPException:
    return HTTPException(status_code=error.status, detail=str(error))


def _state(ctx: AppContext) -> dict:
    today = date.today()
    return {"today": today.isoformat(),
            "appliances": [item.public(today) for item in records_of(ctx).all()]}


@router.get("")
def read_records(
    ctx: AppContext = Depends(get_context),
    _adult: User = Depends(require_adult),
) -> dict:
    return _state(ctx)


@router.post("")
def add_record(
    body: ApplianceFields,
    ctx: AppContext = Depends(get_context),
    _adult: User = Depends(require_adult),
) -> dict:
    try:
        item = records_of(ctx).add(body)
    except RecordsError as exc:
        raise _fail(exc) from exc
    return {**_state(ctx), "id": item.id}


@router.put("/{record_id}")
def change_record(
    record_id: str,
    body: ApplianceFields,
    ctx: AppContext = Depends(get_context),
    _adult: User = Depends(require_adult),
) -> dict:
    try:
        records_of(ctx).change(record_id, body)
    except RecordsError as exc:
        raise _fail(exc) from exc
    return _state(ctx)


@router.delete("/{record_id}")
def remove_record(
    record_id: str,
    ctx: AppContext = Depends(get_context),
    _adult: User = Depends(require_adult),
) -> dict:
    try:
        records_of(ctx).remove(record_id)
    except RecordsError as exc:
        raise _fail(exc) from exc
    return _state(ctx)


@router.post("/{record_id}/manual")
async def upload_manual(
    record_id: str,
    file: UploadFile = File(...),
    ctx: AppContext = Depends(get_context),
    _adult: User = Depends(require_adult),
) -> dict:
    data = await file.read(MAX_MANUAL_BYTES + 1)
    try:
        records_of(ctx).save_manual(record_id, data, file.filename or "")
    except RecordsError as exc:
        raise _fail(exc) from exc
    return _state(ctx)


@router.get("/{record_id}/manual")
def read_manual(
    record_id: str,
    ctx: AppContext = Depends(get_context),
    _adult: User = Depends(require_adult),
) -> FileResponse:
    try:
        path, name = records_of(ctx).manual_path(record_id)
    except RecordsError as exc:
        raise _fail(exc) from exc
    return FileResponse(path, media_type="application/pdf", filename=name,
                        content_disposition_type="inline",
                        headers={"Cache-Control": "private, no-store"})


@router.delete("/{record_id}/manual")
def remove_manual(
    record_id: str,
    ctx: AppContext = Depends(get_context),
    _adult: User = Depends(require_adult),
) -> dict:
    try:
        records_of(ctx).remove_manual(record_id)
    except RecordsError as exc:
        raise _fail(exc) from exc
    return _state(ctx)
