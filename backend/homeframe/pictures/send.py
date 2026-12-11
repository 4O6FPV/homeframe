"""A photo sent from a phone to the screens: one screen, a room's, or every one.

Roadmap section 3 ("Send a photo from a phone to a screen, or to every
screen"). Nothing here is a second way to show something:

- the photo goes into the picture library (library.save_upload: upright,
  resized to the screens' two renditions, its EXIF and XMP left behind) in the
  "Sent from phones" album, and, when the sender asks, a copy in the family
  album, so a screensaver can show it again later;
- the walls get it on their attention card through the display bus
  (alerts/house.py `display`, `what: "photo"`), the way Home Assistant's
  display_request and the announcements reach them;
- the TVs have no picture card, so they get the announcement card
  (tv/notes.py's `announce` command) saying who sent what, with the picture's
  ref riding along for a TV app that can draw it.

Night is the screen scheduler's (rules/screen.py `is_night`, the one place that
decides): a screen in its night is left dark unless the sender picked that very
screen. "Everywhere" and "the bedroom" at 2am do not light the bedroom; "the
bedroom wall" does, because somebody chose it.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.pictures import library
from homeframe.tv import store as db

log = get_logger(__name__)

#: The album every sent photo lands in, made the first time one is sent.
PHONES_ALBUM_ID = "phones"
PHONES_ALBUM_NAME = "Sent from phones"
#: "Also keep in the family album": the household's upload album with "family"
#: in its name, or this one, made when first asked for.
FAMILY_ALBUM_ID = "family"
FAMILY_ALBUM_NAME = "Family"
#: A phone's photo is a few MB (a 48 MP one nearer 20). Past this it is not a
#: snapshot somebody meant for the kitchen wall.
MAX_SEND_BYTES = 25 * 1024 * 1024
#: The sent album keeps this many; older ones go (a copy kept in the family
#: album stays). A phone that sends one a day fills it in half a year.
KEEP_SENT = 200
CAPTION_MAX = 140
SECONDS_DEFAULT, SECONDS_MIN, SECONDS_MAX = 60, 10, 600
#: How a TV is named among the screens (api/integration.py's TV_SCREEN).
TV_SCREEN = "tv:"


@dataclass(frozen=True)
class Target:
    """Where to: every screen, one room's screens, or one screen."""

    kind: str  # everywhere | room | screen
    value: str = ""

    @property
    def explicit(self) -> bool:
        """The sender picked this very screen: it shows even at night."""
        return self.kind == "screen"


def parse_target(raw: str) -> Target:
    """"everywhere", "room:<id>" or "screen:<id>" (a TV's id is "tv:<id>")."""
    raw = (raw or "").strip()
    if raw in ("", "everywhere", "all"):
        return Target("everywhere")
    kind, _, value = raw.partition(":")
    value = value.strip()
    if kind in ("room", "screen") and value and len(value) <= 80:
        return Target(kind, value.lower() if kind == "room" else value)
    raise Invalid("Choose a room, a screen, or everywhere")


# --- the library --------------------------------------------------------------


def _ensure_album(album_id: str, name: str) -> str:
    if not db.q("select id from albums where id = ?", album_id):
        db.x(
            "insert into albums (id, name, kind, immich_album_id, created) values (?,?,?,?,?)",
            album_id, name, "upload", "", time.time(),
        )
    return album_id


def family_album() -> dict[str, Any] | None:
    """The household's own upload album for keeping a sent photo, if it has one."""
    for row in db.q("select id, name from albums where kind = 'upload' order by created"):
        if row["id"] != PHONES_ALBUM_ID and "family" in str(row["name"]).lower():
            return {"id": row["id"], "name": row["name"]}
    return None


def store(data: bytes, *, keep: bool) -> dict[str, Any]:
    """Save a sent photo in the library: the sent album, and the family album
    too when `keep`. Seconds of CPU (two WebP encodes): run on a worker thread.

    Raises Invalid for bytes that are no picture this server can read."""
    if len(data) > MAX_SEND_BYTES:
        raise Invalid(f"That photo is larger than {MAX_SEND_BYTES // (1024 * 1024)} MB")
    album = _ensure_album(PHONES_ALBUM_ID, PHONES_ALBUM_NAME)
    try:
        saved = library.save_upload(album, data)
    except library.NotAPicture as exc:
        raise Invalid("That is not a photo this server can read") from exc
    kept_in = None
    if keep:
        family = family_album()
        kept_in = family["id"] if family else _ensure_album(FAMILY_ALBUM_ID, FAMILY_ALBUM_NAME)
        library.copy_image(saved["id"], kept_in)
    _prune()
    return {**saved, "ref": f"u/{saved['id']}", "kept_in": kept_in}


def _prune() -> None:
    rows = db.q(
        "select id from images where album_id = ? order by created desc", PHONES_ALBUM_ID
    )
    for row in rows[KEEP_SENT:]:
        library.delete_image(row["id"])


# --- a photo already in the library (#122) --------------------------------------

#: "All of Immich", newest first: an admin's choice among the albums to pick from.
LIBRARY_ALBUM = "immich"
#: A ref "Show this photo now" takes: an upload, an Immich photo, a bundled
#: scene or a picture from a link. Never a clip: the card shows a picture.
PICK_REF = r"^[iubr]/[A-Za-z0-9._-]{1,128}$"


def pick_albums(*, everything: bool) -> list[dict[str, Any]]:
    """The albums a photo can be picked from: the picture library's, and for
    an admin all of Immich. Somebody who is not an admin sees only what the
    household already put in the library, never the whole of Immich."""
    out = [{"id": row["id"], "name": row["name"], "kind": row["kind"]}
           for row in db.q("select id, name, kind from albums order by created")]
    if everything and library.immich_url():
        out.append({"id": LIBRARY_ALBUM, "name": "All of Immich", "kind": "immich_all"})
    return out


async def _pickable(album_id: str, *, everything: bool) -> list[str] | None:
    """The photos in one album as refs, without clips; None for no such album
    (or all of Immich asked for by somebody who may not)."""
    if album_id == LIBRARY_ALBUM and not db.q("select id from albums where id = ?", album_id):
        if not everything:
            return None
        return [f"i/{asset}" for asset in await library.immich_search({})]
    if not db.q("select id from albums where id = ?", album_id):
        return None
    return list(dict.fromkeys(await library.album_items([album_id])))


async def pick_photos(album_id: str, *, everything: bool, offset: int = 0,
                      limit: int = 60) -> dict[str, Any]:
    """A page of an album's photos, newest first (undated ones last), each
    with a small picture to choose by. Photos archived in Immich are left out."""
    import asyncio

    from homeframe.pictures import shape

    refs = await _pickable(album_id, everything=everything)
    if refs is None:
        raise LookupError(album_id)
    shapes = await asyncio.to_thread(shape.shapes_for, library.cache_dir(), refs)
    refs = [ref for ref in refs if not (shapes.get(ref) or {}).get("arch")]
    refs.sort(key=lambda ref: str((shapes.get(ref) or {}).get("taken") or ""), reverse=True)
    page = refs[offset:offset + limit]
    return {
        "album": album_id,
        "total": len(refs),
        "offset": offset,
        "photos": [{
            "ref": ref,
            "url": library.picture_url(ref, "sd", shapes.get(ref)),
            "taken": str((shapes.get(ref) or {}).get("taken") or "")[:10] or None,
        } for ref in page],
    }


async def can_show(ref: str, album_id: str, *, everything: bool) -> bool:
    """Whether `ref` is a photo of that album: the server's own check, so a
    phone cannot ask for a picture it was never offered."""
    refs = await _pickable(album_id, everything=everything)
    return refs is not None and ref in refs


# --- the screens ----------------------------------------------------------------


def _tv_rows() -> list[dict[str, Any]]:
    try:
        return db.q("select id, room, name from tvs order by name")
    except Exception:  # noqa: BLE001 - no TV store on this server is no TVs
        return []


def _room_names(ctx: Any) -> dict[str, str]:
    return {room.id: room.name for room in ctx.panels.list_rooms()}


def _pretty(room_id: str) -> str:
    return room_id.replace("_", " ").replace("-", " ").capitalize()


def _night(ctx: Any, panel: Any) -> bool:
    try:
        return bool(ctx.screens.is_night(panel))
    except Exception:  # noqa: BLE001 - a scheduler that cannot say is not night
        return False


def targets(ctx: Any) -> dict[str, Any]:
    """What a phone can send to: the rooms that have screens, and every screen,
    each saying whether it is night there now (it will wait unless picked)."""
    names = _room_names(ctx)
    screens: list[dict[str, Any]] = []
    for panel in ctx.panels.list():
        screens.append({
            "id": panel.id,
            "name": panel.name,
            "kind": (
                "tablet"
                if panel.kind in ("fully", "kiosk") or panel.platform in ("android", "ios")
                else "wall"
            ),
            "room": panel.room_id,
            "online": bool(panel.is_online),
            "night": _night(ctx, panel),
        })
    from homeframe.tv.pubsub import hub

    for tv in _tv_rows():
        screens.append({
            "id": f"{TV_SCREEN}{tv['id']}",
            "name": tv["name"],
            "kind": "tv",
            "room": tv["room"],
            "online": bool(hub.online(tv["id"])),
            "night": False,
        })
    room_ids = sorted({s["room"] for s in screens if s["room"]},
                      key=lambda r: names.get(r, _pretty(r)).lower())
    rooms = [{
        "id": room_id,
        "name": names.get(room_id, _pretty(room_id)),
        "screens": sum(1 for s in screens if s["room"] == room_id),
        # Every wall there is at night: sending to the room shows only on its TV.
        "night": any(s["night"] for s in screens if s["room"] == room_id),
    } for room_id in room_ids]
    for screen in screens:
        screen["room_name"] = names.get(screen["room"] or "", _pretty(screen["room"] or "")) or None
    family = family_album()
    return {
        "rooms": rooms,
        "screens": screens,
        "family_album": family["name"] if family else FAMILY_ALBUM_NAME,
        "max_bytes": MAX_SEND_BYTES,
        "caption_max": CAPTION_MAX,
    }


async def show(
    ctx: Any,
    ref: str,
    *,
    target: Target,
    caption: str = "",
    sender: str = "",
    seconds: int = SECONDS_DEFAULT,
) -> dict[str, Any]:
    """Put a library picture on the chosen screens for `seconds`.

    Returns the walls and TVs it went to, and the screens it left dark because
    it is night there (named, so the phone can say so)."""
    seconds = max(SECONDS_MIN, min(int(seconds), SECONDS_MAX))
    caption = caption.strip()[:CAPTION_MAX]
    title = f"From {sender}" if sender else "A photo"
    panels = ctx.panels.list()
    if target.kind == "everywhere":
        chosen = list(panels)
    elif target.kind == "room":
        chosen = [p for p in panels if (p.room_id or "").lower() == target.value]
    else:
        chosen = [p for p in panels if p.id == target.value]
    night_rooms: set[str] = set()
    walls: list[str] = []
    held: list[str] = []
    for panel in chosen:
        if _night(ctx, panel):
            if panel.room_id:
                night_rooms.add(panel.room_id.lower())
            if not target.explicit:
                held.append(panel.name)
                continue
        walls.append(panel.id)

    if walls:
        # Lit first (a resting wall's saver is over the card); like a tap, so
        # the wall rests again on its own clock afterwards.
        for panel_id in walls:
            try:
                ctx.screens.force(panel_id, "awake", source="photo")
            except Exception:  # noqa: BLE001 - an unlit wall still gets the card
                log.exception("photo_wake_failed", panel=panel_id)
        ctx.house.display({
            "what": "photo",
            "screens": walls,
            "image": _picture_url(ref),
            "title": title,
            "message": caption,
            "seconds": seconds,
        })

    tvs = await _to_tvs(ref, target, title=title, caption=caption, seconds=seconds,
                        night_rooms=night_rooms, held=held)
    # Shown: a page is open there to draw the card (a wall whose browser is
    # down gets nothing, whatever its agent says).
    shown = [w for w in walls if ctx.directives.has_browser(w)]
    log.info("photo_shown", ref=ref, target=f"{target.kind}:{target.value}",
             walls=walls, tvs=tvs, held=held)
    return {"walls": walls, "tvs": tvs, "held": held, "shown": len(shown) + len(tvs)}


async def _to_tvs(
    ref: str, target: Target, *, title: str, caption: str, seconds: int,
    night_rooms: set[str], held: list[str],
) -> list[str]:
    from homeframe.tv.pubsub import hub

    rows = _tv_rows()
    if target.kind == "screen":
        if not target.value.startswith(TV_SCREEN):
            return []
        rows = [r for r in rows if r["id"] == target.value[len(TV_SCREEN):]]
    else:
        if target.kind == "room":
            rows = [r for r in rows if (r["room"] or "").lower() == target.value]
        # A TV in a room whose walls are at night stays as dark as they do.
        for row in [r for r in rows if (r["room"] or "").lower() in night_rooms]:
            held.append(row["name"])
        rows = [r for r in rows if (r["room"] or "").lower() not in night_rooms]
    message = {
        "type": "command",
        "id": uuid.uuid4().hex[:12],
        "action": "announce",
        # The TV's announcement card (Announce.kt) draws text; `image` is the
        # library ref (its /img route) for a TV app that learns to show it.
        "data": {"title": title, "text": caption or "Sent a photo to the screens",
                 "seconds": seconds, "chime": False, "image": ref},
    }
    sent: list[str] = []
    for row in rows:
        try:
            if await hub.send(row["id"], message):
                sent.append(row["id"])
        except Exception:  # noqa: BLE001 - one TV that cannot be told is that TV
            log.exception("photo_tv_send_failed", tv=row["id"])
    return sent


def _picture_url(ref: str) -> str:
    """The card's picture, as Immich has it now when it was edited there (#122)."""
    from homeframe.pictures import shape

    return library.picture_url(ref, "hd", shape.known(library.cache_dir(), ref))
