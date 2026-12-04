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
import time
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from starlette.datastructures import UploadFile

from homeframe.auth.deps import current_user, get_context, require_csrf, require_viewer
from homeframe.auth.users import User
from homeframe.core import frames
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.core.screensavers import manifest_refs
from homeframe.models.panel import Panel
from homeframe.pictures import focus, library, rotation, send, shape, tone

router = APIRouter(prefix="/api/photos", tags=["photos"])


@router.get("/manifest")
async def manifest(
    request: Request,
    w: int | None = Query(default=None, ge=0, le=20_000),
    h: int | None = Query(default=None, ge=0, le=20_000),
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
    # A Frame's own albums and pace where it set them (core/frames.py).
    albums, interval = frames.photo_source(ctx, panel)
    # Its order, short clips and the people it leaves out (#83).
    options = frames.photo_options(ctx, panel)
    refs = await library.album_items(albums, videos=options.videos)
    refs = await library.leave_out(refs, options.leave_out)
    # Each photo's shape (pictures/shape.py, #83): the screen pairs portraits
    # without decoding them, and "Fit to this screen" keeps to the ones that fit.
    shapes = await asyncio.to_thread(shape.shapes_for, library.cache_dir(), refs)
    mode, pair = frames.fit_choice(ctx, panel)
    # Worked out (and what the screen said kept) whatever the mode: the
    # admin's suggestions judge by it too.
    size, _source = frames.screen_size(ctx, panel, (w, h) if w and h else None)
    if mode != "all":
        refs = shape.choose(refs, shapes, mode, size, pair=pair)
    entries = with_clips(with_focus(with_aspect(manifest_refs(refs), shapes)), shapes)
    if options.order in rotation.BY_DATE:
        entries = rotation.by_date(entries, shapes, newest=options.order == "newest")
    else:
        entries = photo_of_the_day(entries, date.today())
    fingerprint = hashlib.sha256(
        ("|".join(f"{e['id']}{e.get('focus', '')}{'t' if 'tone' in e else ''}{e.get('aspect', '')}"
                  for e in entries)
         + f"@{interval}").encode()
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

    body = {"photos": entries, "interval_seconds": interval,
            "today": entries[0]["id"] if entries else None}
    return Response(
        content=json.dumps(body),
        media_type="application/json",
        headers=headers,
    )


def with_aspect(entries: list[dict[str, Any]], shapes: dict[str, Any]) -> list[dict[str, Any]]:
    """Each entry with its photo's width / height where the shape is known."""
    for entry in entries:
        ratio = shape.aspect(shapes.get(entry["id"].replace("_", "/", 1)))
        if ratio:
            entry["aspect"] = ratio
    return entries


def with_clips(entries: list[dict[str, Any]], shapes: dict[str, Any]) -> list[dict[str, Any]]:
    """Each video clip's entry with where it plays and for how long (#83).

    Its `url` stays a picture, Immich's preview of the clip: the poster a
    screen shows while the clip loads, and in its place on a screen that
    plays no clips. `video` is the transcoded clip (api/wallpapers.py)."""
    for entry in entries:
        if entry["id"].startswith("v_"):
            asset = entry["id"][2:]
            entry["video"] = f"/api/wallpapers/video/{asset}"
            seconds = (shapes.get(f"v/{asset}") or {}).get("dur")
            if seconds:
                entry["seconds"] = seconds
    return entries


def photo_of_the_day(entries: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """The rotation starting from today's photo: a different one each day, the
    same one all day on every screen (the one a screen shows first when it rests)."""
    if not entries:
        return entries
    start = today.toordinal() % len(entries)
    return entries[start:] + entries[:start]


# Crop focus (pictures/focus.py) is learned in the background, one batch at a
# time for the whole server: never more than one worker, so a big library is
# worked through slowly instead of every screen's poll starting its own. A
# picture that would not load is not tried again for a while (Immich down, a
# broken file), and each batch writes focus.json once.
_FOCUS_BATCH = 40
_FOCUS_RETRY_SECONDS = 6 * 3600
_FOCUS_FAILED: dict[str, float] = {}
_FOCUS_TASKS: set[asyncio.Task] = set()


def with_focus(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each entry with the point to crop around (`focus`, CSS object-position),
    where it is known; the rest are worked out in the background for next time."""
    cache = library.cache_dir()
    now = time.monotonic()
    missing: list[str] = []
    for entry in entries:
        ref = entry["id"].replace("_", "/", 1)
        point = focus.known(cache, ref)
        shade = tone.known(cache, ref)
        if point is not None:
            entry["focus"] = f"{point[0]}% {point[1]}%"
        if shade is not None:
            # Each corner's light, busyness and colors, for the words over it
            # (pictures/tone.py); a Frame reads it, the other screens skip it.
            entry["tone"] = shade
        if (point is None or shade is None) and _FOCUS_FAILED.get(ref, 0.0) <= now:
            missing.append(ref)
    if missing and not _FOCUS_TASKS:
        task = asyncio.get_running_loop().create_task(
            _work_out_focus(cache, missing[:_FOCUS_BATCH])
        )
        _FOCUS_TASKS.add(task)
        task.add_done_callback(_FOCUS_TASKS.discard)
    return entries


async def _work_out_focus(cache: str, refs: list[str]) -> None:
    learned = False
    try:
        for ref in refs:
            kind, _, name = ref.partition("/")
            try:
                path = await library.image_path(kind, name, "hd")
            except Exception:  # noqa: BLE001 - a picture that will not load has no focus
                path = None
            point = (
                await asyncio.to_thread(focus.work_out, cache, ref, path, save=False)
                if path
                else None
            )
            if path and point is not None:
                await asyncio.to_thread(tone.work_out, cache, ref, path, save=False)
            if point is None:
                _FOCUS_FAILED[ref] = time.monotonic() + _FOCUS_RETRY_SECONDS
            else:
                _FOCUS_FAILED.pop(ref, None)
                learned = True
    finally:
        if learned:
            await asyncio.to_thread(focus.flush, cache)
            await asyncio.to_thread(tone.flush, cache)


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
        status.HTTP_413_CONTENT_TOO_LARGE,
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
