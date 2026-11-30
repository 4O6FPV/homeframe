"""The photos a wall at rest rotates through — its screensaver's albums; and a
photo sent from a phone to the screens (`/api/photos/send`, pictures/send.py).

The panel polls this manifest to learn the rotation; the response carries an
ETag over exactly the facts that would change what the panel does (the ordered
ids and the interval), so an idle panel revalidating overnight gets 304s
costing a few hundred bytes, not the album. The pictures themselves live in
the picture library (homeframe/pictures/library.py) and are managed under
Pictures in the admin.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from starlette.datastructures import UploadFile

from homeframe.auth.deps import current_user, get_context, require_csrf, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.core.screensavers import manifest_refs
from homeframe.models.panel import Panel
from homeframe.pictures import library, send

router = APIRouter(prefix="/api/photos", tags=["photos"])


@router.get("/manifest")
async def manifest(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> Response:
    """The rotation, in the order a panel should walk it.

    Shuffled-stable: the order is a fixed permutation of the ids, so the same
    album always produces the same body — which is what lets the ETag say
    "nothing changed" and mean it. The tag covers ids *and* revisions, so
    replacing a photo's bytes under the same id still busts through.
    """
    # The calling wall's screensaver photos (models/screensaver.py), from the
    # picture library; an admin previewing gets the default's.
    panel = _user if isinstance(_user, Panel) else None
    profile = ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))
    entries = manifest_refs(await library.album_items(profile.albums))
    fingerprint = hashlib.sha256(
        ("|".join(e["id"] for e in entries) + f"@{profile.interval_seconds}").encode()
    ).hexdigest()[:32]
    etag = f'"album-{fingerprint}"'
    headers = {
        "ETag": etag,
        # Always revalidate — the revalidation is the cheap part, the body is
        # what the ETag saves.
        "Cache-Control": "no-cache",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)

    body = {"photos": entries, "interval_seconds": profile.interval_seconds}
    return Response(
        content=json.dumps(body),
        media_type="application/json",
        headers=headers,
    )


# --- a photo from a phone ---------------------------------------------------------


def require_signed_in(
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> User:
    """A person signed in on their phone (any role). A wall's device token is
    not one: a screen does not send photos to the other screens."""
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to send a photo")
    return user


@router.get("/send/targets")
def send_targets(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_signed_in),
) -> dict[str, Any]:
    """Where a photo can go: the rooms with screens, and each screen."""
    return send.targets(ctx)


# The multipart's own framing and the few small fields beside the photo.
_FORM_OVERHEAD = 64 * 1024


def _too_large() -> HTTPException:
    return HTTPException(
        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        f"That photo is larger than {send.MAX_SEND_BYTES // (1024 * 1024)} MB",
    )


async def _read_capped(upload: UploadFile, cap: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while chunk := await upload.read(1024 * 1024):
        size += len(chunk)
        if size > cap:
            raise _too_large()
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/send")
async def send_photo(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_signed_in),
) -> dict[str, Any]:
    """A photo from the phone's camera roll, onto a screen, a room's screens or
    every screen, and into the picture library.

    Multipart: `photo` (the file), `target` ("everywhere", "room:<id>",
    "screen:<id>"), `caption`, `seconds`, `keep` ("also keep in the family
    album"). The form is read only once the sender is known and the declared
    size is within the limit, so nobody can make the server spool a gigabyte
    first; a body that lied about its size is still cut off at the cap.
    """
    if not ctx.photo_sends.check(user.id):
        ctx.audit.record(actor=user.id, action="photo.send", request=request,
                         outcome="failed 429", detail={"reason": "rate limited"})
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "That is a lot of photos at once; wait a few minutes.",
            headers={"Retry-After": str(ctx.photo_sends.retry_after(user.id))},
        )
    declared = request.headers.get("content-length") or ""
    if declared.isdigit() and int(declared) > send.MAX_SEND_BYTES + _FORM_OVERHEAD:
        raise _too_large()
    form = await request.form(max_files=1, max_fields=8)
    try:
        photo = form.get("photo")
        if not isinstance(photo, UploadFile):
            raise Invalid("Choose a photo to send")
        if photo.content_type and not photo.content_type.startswith("image/"):
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "That is not a photo")
        target = send.parse_target(str(form.get("target") or "everywhere"))
        caption = str(form.get("caption") or "").strip()
        if len(caption) > send.CAPTION_MAX:
            raise Invalid(f"Keep the caption under {send.CAPTION_MAX} characters")
        try:
            seconds = int(str(form.get("seconds") or send.SECONDS_DEFAULT))
        except ValueError as exc:
            raise Invalid("How long should it show?") from exc
        keep = str(form.get("keep") or "").lower() in ("1", "true", "on", "yes")
        data = await _read_capped(photo, send.MAX_SEND_BYTES)
    finally:
        await form.close()
    if not data:
        raise Invalid("Choose a photo to send")
    # Decoding and two WebP encodes: seconds of CPU, off the event loop.
    saved = await asyncio.to_thread(send.store, data, keep=keep)
    out = await send.show(ctx, saved["ref"], target=target, caption=caption,
                          sender=user.name, seconds=seconds)
    # A screensaver showing either album has a new picture to rotate in.
    from homeframe.tv import tvs

    await tvs.push_all()
    ctx.audit.record(
        actor=user.id,
        action="photo.send",
        target=saved["ref"],
        detail={"to": f"{target.kind}:{target.value}" if target.value else target.kind,
                "walls": out["walls"], "tvs": out["tvs"], "held": out["held"],
                "kept": bool(saved["kept_in"])},
        request=request,
    )
    return {"ok": True, "image": saved["ref"], "kept": bool(saved["kept_in"]), **out}
