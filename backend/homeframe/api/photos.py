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
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile

from homeframe.auth.deps import current_user, get_context, require_csrf, require_viewer
from homeframe.auth.users import User
from homeframe.core import frames
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.core.screensavers import manifest_refs
from homeframe.models.panel import Panel
from homeframe.pictures import drawings, focus, library, rotation, send, shape, shown, tone
from homeframe.pictures import rules as photo_rules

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
    # Whose photos it shows (its own, its room's, "same as": core/frames.py
    # `photo_plan`, #122), at its own pace.
    albums, interval = frames.photo_source(ctx, panel)
    # Its order, short clips, the people it leaves out (#83) and its photo
    # rules (#122).
    options = frames.photo_options(ctx, panel)
    refs = await library.album_items(albums, videos=options.videos)
    refs = await library.leave_out(refs, options.leave_out)
    # Each photo's shape (pictures/shape.py, #83): the screen pairs portraits
    # without decoding them, and "Fit to this screen" keeps to the ones that fit.
    shapes = await asyncio.to_thread(shape.shapes_for, library.cache_dir(), refs)
    # The kids' drawings among them (an album marked "Drawings by", #240):
    # the filters and the fit below judge photos, and leave a drawing alone.
    who = await drawings.of_albums(albums)
    drawn = [ref for ref in refs if ref in who]
    refs = [ref for ref in refs if ref not in who]
    # Favorites only, a minimum rating, archived photos left out (#122).
    refs = photo_rules.keep(refs, shapes, options.rules)
    mode, pair = frames.fit_choice(ctx, panel)
    # Worked out (and what the screen said kept) whatever the mode: the
    # admin's suggestions judge by it too.
    size, _source = frames.screen_size(ctx, panel, (w, h) if w and h else None)
    if mode != "all":
        refs = shape.choose(refs, shapes, mode, size, pair=pair)
    entries = with_clips(with_focus(with_aspect(with_edits(manifest_refs(refs + drawn), shapes),
                                                shapes)), shapes)
    drawings.mark(entries, who, shapes)
    today = date.today()
    birthdays: dict[str, str] = {}
    if options.rules.birthdays and options.order not in rotation.BY_DATE:
        birthdays = await library.immich_birthdays(today, options.leave_out)
    entries, ordered, report = arrange(entries, shapes, options, today=today,
                                       screen=panel.id if panel is not None else None,
                                       birthdays=birthdays)
    caption, _place = frames.caption_choice(ctx, panel) if panel is not None else (False, False)
    fingerprint = hashlib.sha256(
        ("|".join(f"{e['id']}{e.get('focus', '')}{'t' if 'tone' in e else ''}{e.get('aspect', '')}"
                  f"{e['url'].partition('&e=')[2]}{_memory_mark(e)}{_drawing_mark(e)}"
                  for e in entries)
         + f"@{interval}{'o' if ordered else ''}{'r' if report else ''}{'c' if caption else ''}"
         ).encode()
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
            "today": entries[0]["id"] if entries else None,
            # The screen walks this order as it is (no shuffle of its own),
            # and says what it showed (`POST /api/photos/shown`): #122.
            "ordered": ordered, "report": report,
            # A resting wall's caption (its screensaver's; a Frame's is in
            # its corner settings).
            "caption": caption}
    return Response(
        content=json.dumps(body),
        media_type="application/json",
        headers=headers,
    )


def _memory_mark(entry: dict[str, Any]) -> str:
    memory = entry.get("memory")
    return f"m{memory['kind']}{memory.get('year', '')}{memory.get('name', '')}" if memory else ""


def _drawing_mark(entry: dict[str, Any]) -> str:
    drawing = entry.get("drawing")
    return f"d{drawing['by']}{drawing['month']}" if drawing else ""


def spread_drawings(out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The drawings spread among the photos (pictures/drawings.py `weave`),
    each kind in the order it already has."""
    return drawings.weave([e for e in out if "drawing" not in e],
                          [e for e in out if "drawing" in e])


def arrange(entries: list[dict[str, Any]], shapes: dict[str, Any], options: frames.PhotoOptions,
            *, today: date, screen: str | None, birthdays: dict[str, str] | None = None
            ) -> tuple[list[dict[str, Any]], bool, bool]:
    """The entries in the order this screen walks them, whether that order is
    the server's to keep (the screen must not shuffle it), and whether the
    screen should say what it shows.

    By date when the screen asked for that. Otherwise the shuffle: weighted
    toward recent photos, with today's memories first. Either way, with "No
    repeats" the photos this screen has not shown this round come before the
    ones it has (pictures/rules.py, pictures/shown.py). With none of those it
    is the stable shuffle as before, starting from the photo of the day.

    The kids' drawings (entries marked `drawing`, #240) are spread among the
    photos of a shuffled order, one after every few, and the order is then
    the server's to keep. By date they stand where their dates put them."""
    rules = options.rules
    by_date = options.order in rotation.BY_DATE
    remember = bool(rules.no_repeats and screen)
    spread = not by_date and any("drawing" in entry for entry in entries)

    def ordered_for(salt: str) -> tuple[list[dict[str, Any]], bool]:
        if by_date:
            return rotation.by_date(entries, shapes, newest=options.order == "newest"), True
        if rules.favor_recent:
            out, kept = photo_rules.favoring_recent(entries, shapes, today, salt), True
        elif remember:
            out, kept = photo_rules.shuffled(entries, salt), True
        else:
            out, kept = photo_of_the_day(entries, today), False
        if rules.leads:
            out = photo_rules.with_memories(out, shapes, rules, today, birthdays)
            kept = kept or any("memory" in entry for entry in out)
        return out, kept

    if not remember:
        # A new weighted order each day; the same all day, so the ETag holds.
        out, kept = ordered_for(today.isoformat())
        return (spread_drawings(out), True, False) if spread else (out, kept, False)
    who = str(screen)
    out, _kept = ordered_for(f"{who}:{shown.round_of(who)}")
    seen = shown.seen(who)
    if spread:
        # The drawings' own round inside the photos': once every drawing has
        # been shown and photos are still waiting, the drawings start again,
        # rather than staying away until the last photo has had its turn.
        drawn = [photo_rules.ref_of(e) for e in out if "drawing" in e]
        if all(ref in seen for ref in drawn) and any(
                photo_rules.ref_of(e) not in seen for e in out):
            shown.unmark(who, drawn)
            seen = shown.seen(who)
    out, left = photo_rules.unshown_first(out, seen)
    if out and not left:
        # Every photo has had its turn: the next round, in a new order.
        out, _kept = ordered_for(f"{who}:{shown.new_round(who)}")
    return (spread_drawings(out) if spread else out), True, True


def with_edits(entries: list[dict[str, Any]], shapes: dict[str, Any]) -> list[dict[str, Any]]:
    """A photo edited in Immich (#122) under an address that changes with the
    edit, so no screen keeps showing the copy it cached before the crop."""
    for entry in entries:
        ref = entry["id"].replace("_", "/", 1)
        entry["url"] = library.picture_url(ref, "hd", shapes.get(ref))
    return entries


class Shown(BaseModel):
    ids: list[Annotated[str, Field(pattern=r"^[a-z]_[A-Za-z0-9._-]{1,128}$")]] = Field(
        min_length=1, max_length=64)


@router.post("/shown")
def photos_shown(
    body: Shown,
    request: Request,
    ctx: AppContext = Depends(get_context),
) -> dict[str, Any]:
    """A screen saying which photos it just showed, for "No repeats" (#122).

    By its own device token and about itself only (no screen id is taken); a
    screen whose rules do not ask for it is told so and nothing is kept."""
    from homeframe.api.panels import _authenticate_panel

    panel = _authenticate_panel(request, ctx)
    if panel is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A valid device token is required")
    if not frames.photo_options(ctx, panel).rules.no_repeats:
        return {"ok": True, "kept": 0, "report": False}
    kept = shown.mark(panel.id, [photo_id.replace("_", "/", 1) for photo_id in body.ids])
    return {"ok": True, "kept": kept, "report": True}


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


# --- show this photo now (#122) ---------------------------------------------------


def _everything(user: User) -> bool:
    """An admin may pick from all of Immich; anybody else from the house's albums."""
    return getattr(user, "role", None) == "admin"


@router.get("/pick")
async def pick_albums(_user: User = Depends(require_signed_in)) -> dict[str, Any]:
    """The albums "Show this photo now" picks from: the picture library's."""
    return {"albums": send.pick_albums(everything=_everything(_user))}


@router.get("/pick/{album_id}")
async def pick_photos(
    album_id: str,
    offset: int = Query(default=0, ge=0, le=100_000),
    limit: int = Query(default=60, ge=1, le=120),
    _user: User = Depends(require_signed_in),
) -> dict[str, Any]:
    """One album's photos, newest first, a page at a time."""
    try:
        return await send.pick_photos(album_id, everything=_everything(_user),
                                      offset=offset, limit=limit)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such album") from exc


class ShowNow(BaseModel):
    ref: str = Field(pattern=send.PICK_REF)
    album: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    target: str = Field(default="everywhere", max_length=100)
    caption: str = Field(default="", max_length=send.CAPTION_MAX)
    seconds: int = Field(default=send.SECONDS_DEFAULT, ge=send.SECONDS_MIN, le=send.SECONDS_MAX)


@router.post("/show")
async def show_now(
    body: ShowNow,
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_signed_in),
) -> dict[str, Any]:
    """A photo already in the library (an upload, or one of Immich's), on a
    screen, a room's screens or every screen, now: the same attention card a
    photo sent from a phone gets (pictures/send.py). Nothing is copied or
    changed; night is honored as for a sent photo."""
    if not ctx.photo_sends.check(user.id):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "That is a lot of photos at once; wait a few minutes.",
            headers={"Retry-After": str(ctx.photo_sends.retry_after(user.id))},
        )
    target = send.parse_target(body.target)
    if not await send.can_show(body.ref, body.album, everything=_everything(user)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That photo is not in that album")
    out = await send.show(ctx, body.ref, target=target, caption=body.caption,
                          sender=user.name, seconds=body.seconds)
    ctx.audit.record(
        actor=user.id, action="photo.show", target=body.ref,
        detail={"to": f"{target.kind}:{target.value}" if target.value else target.kind,
                "walls": out["walls"], "tvs": out["tvs"], "held": out["held"]},
        request=request,
    )
    return {"ok": True, "image": body.ref, **out}
