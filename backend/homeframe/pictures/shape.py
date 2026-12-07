"""Each photo's shape, and whether it fits a screen (#83, docs/help/frames.md).

A portrait wall frame showing a landscape photo shows a thin band of it over a
blurred copy of itself: honest, never black bars, and still weak. Knowing each
photo's shape lets a Frame or a screensaver pick the photos that fit its glass
("Fit to this screen") and the admin suggest the ones that fit best.

**Where the shape comes from.** Immich says it with every search result:
`exifInfo.exifImageWidth/Height` are the sensor's, before the EXIF orientation
is applied, so orientations 5 to 8 (turned a quarter) swap them; the asset's
own `width`/`height` are the fallback. Recorded as the library reads Immich
(pictures/library.py), with the megapixels, the favorite mark, how many people
Immich recognized and when it was taken, all in the same answer, so no extra
call. An upload's size is in the picture table; a bundled or a downloaded
picture's is read from its file's header (no decode). Kept in `shapes.json`
in the picture cache, like the crop focus (pictures/focus.py), so the screen
gets `aspect` in its manifest and never decodes a photo to learn its shape.

**What "fits" means.** The photo's aspect is within `FIT_TOLERANCE` of the
screen's (after its rotation: the size the screen reports), which is the same
limit the Frame's *Auto* uses to crop rather than fill (pages/frame-look.js
`CROP_LIMIT`), so a photo that fits is cropped a little, never shown over the
blurred fill; and it is sharp enough: at least `SHARP_ENOUGH` of the screen's
pixels in the cropped direction. On a wide screen a Frame that pairs
portraits shows two side by side (pages/frame-order.js), so there a portrait
fits half the glass.
"""

from __future__ import annotations

import datetime
import json
import os
import threading
import uuid
from collections.abc import Iterable
from typing import Any, Literal

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: How far a photo's aspect may be from the screen's and still fit: the Frame's
#: crop limit (pages/frame-look.js CROP_LIMIT), so a fitting photo is cropped,
#: never filled.
FIT_TOLERANCE = 1.4
#: The least of the screen's pixels a fitting photo has (0.7: a 1350-pixel
#: photo fills a 1920-pixel screen well enough at arm's length).
SHARP_ENOUGH = 0.7
#: As pages/frame-order.js: a portrait worth pairing, and a screen wide enough.
PORTRAIT = 0.9
WIDE = 1.2

FitToScreen = Literal["all", "prefer", "only"]
FIT_MODES: tuple[str, ...] = ("all", "prefer", "only")

_lock = threading.Lock()
_known: dict[str, dict[str, Any]] = {}
_loaded_from: str | None = None


# --- a photo's shape -------------------------------------------------------------


def upright(width: Any, height: Any, orientation: Any = None) -> tuple[int, int] | None:
    """(width, height) as the photo is seen: EXIF orientations 5 to 8 are a
    quarter turn, so the sensor's width is the picture's height."""
    try:
        w, h = int(width or 0), int(height or 0)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    try:
        turned = int(str(orientation or "1").strip() or 1) in (5, 6, 7, 8)
    except ValueError:
        turned = False
    return (h, w) if turned else (w, h)


def from_immich(asset: dict[str, Any]) -> dict[str, Any] | None:
    """An Immich asset's shape and the little else the suggestions rank by
    and the photo rules judge by (pictures/rules.py, #122)."""
    exif = asset.get("exifInfo") or {}
    edited = edit_mark(asset)
    size = None
    if not edited:
        size = upright(exif.get("exifImageWidth"), exif.get("exifImageHeight"),
                       exif.get("orientation"))
    if size is None:
        # Immich's own width and height are already upright, and after an
        # edit in Immich (a crop, a turn) they are the edited picture's: the
        # sensor's size in the EXIF is then the wrong shape.
        size = upright(asset.get("width"), asset.get("height"))
    if size is None and edited:
        size = upright(exif.get("exifImageWidth"), exif.get("exifImageHeight"),
                       exif.get("orientation"))
    if size is None:
        return None
    people = asset.get("people")
    return make(
        *size,
        favorite=bool(asset.get("isFavorite")),
        people=sum(1 for p in people if isinstance(p, dict) and p.get("name"))
        if isinstance(people, list) else None,
        taken=str(asset.get("localDateTime") or asset.get("fileCreatedAt") or "")[:19] or None,
        # A video clip's length (#83): the Frame plays it through, then moves on.
        seconds=clip_seconds(asset.get("duration")) if asset.get("type") == "VIDEO" else None,
        rating=_rating(exif.get("rating")),
        archived=bool(asset.get("isArchived")) or asset.get("visibility") == "archive",
        edit=edited,
    )


def _rating(value: Any) -> int:
    """Immich's star rating, 1 to 5; 0 for none (older servers said -1 for "rejected")."""
    try:
        stars = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return stars if 1 <= stars <= 5 else 0


def edit_mark(asset: dict[str, Any]) -> str | None:
    """A short mark for an asset edited in Immich (cropped, turned, mirrored:
    `isEdited`, Immich 2.5 and later), different after each edit: the cached
    picture is kept under it, so a new edit is fetched again. None when the
    photo is as it was taken."""
    if not asset.get("isEdited"):
        return None
    import hashlib

    stamp = str(asset.get("thumbhash") or asset.get("updatedAt") or "edited")
    return hashlib.sha256(stamp.encode()).hexdigest()[:10]


def clip_seconds(duration: Any) -> float | None:
    """A clip's length in seconds, as Immich says it: milliseconds (a number,
    Immich 3.x) or "0:00:07.250000" (hours:minutes:seconds, older servers)."""
    if isinstance(duration, bool):
        return None
    if isinstance(duration, (int, float)):
        total = float(duration) / 1000
    else:
        text = str(duration or "").strip()
        parts = text.split(":")
        try:
            if len(parts) == 3:
                total = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
            elif text.isdigit():
                total = int(text) / 1000
            else:
                return None
        except ValueError:
            return None
    return round(total, 1) if total > 0 else None


def make(width: int, height: int, *, favorite: bool = False, people: int | None = None,
         taken: str | None = None, seconds: float | None = None, rating: int = 0,
         archived: bool = False, edit: str | None = None) -> dict[str, Any]:
    shape: dict[str, Any] = {"w": int(width), "h": int(height),
                             "mp": round(width * height / 1_000_000, 1)}
    if favorite:
        shape["fav"] = True
    if people:
        shape["people"] = int(people)
    if taken:
        shape["taken"] = taken
    if seconds:
        shape["dur"] = seconds
    if rating:
        shape["rating"] = int(rating)
    if archived:
        shape["arch"] = True
    if edit:
        shape["edit"] = edit
    return shape


def aspect(shape: dict[str, Any] | None) -> float | None:
    if not shape or not shape.get("w") or not shape.get("h"):
        return None
    return round(shape["w"] / shape["h"], 3)


# --- the store -------------------------------------------------------------------


def _store_path(cache: str) -> str:
    return os.path.join(cache, "shapes.json")


def _load(cache: str) -> None:
    global _loaded_from
    if _loaded_from == cache:
        return
    _known.clear()
    try:
        with open(_store_path(cache), encoding="utf-8") as handle:
            data = json.load(handle)
        for key, value in (data or {}).items():
            if isinstance(value, dict) and value.get("w") and value.get("h"):
                _known[str(key)] = value
    except (OSError, ValueError, TypeError):
        pass
    _loaded_from = cache


def _save(cache: str) -> None:
    os.makedirs(cache, exist_ok=True)
    tmp = f"{_store_path(cache)}.{uuid.uuid4().hex[:6]}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(_known, handle, separators=(",", ":"))
    os.replace(tmp, _store_path(cache))


def remember(cache: str, found: Iterable[tuple[str, dict[str, Any] | None]]) -> None:
    """Keep these refs' shapes; the file is written once, and only when one changed."""
    with _lock:
        _load(cache)
        changed = False
        for ref, shape in found:
            if shape and _known.get(ref) != shape:
                _known[ref] = shape
                changed = True
        if changed:
            try:
                _save(cache)
            except OSError:
                log.info("shapes_not_saved")


def known(cache: str, ref: str) -> dict[str, Any] | None:
    with _lock:
        _load(cache)
        return _known.get(ref)


def _from_file(path: str | None) -> dict[str, Any] | None:
    """A picture file's upright size from its header (PIL reads no pixels)."""
    if not path or not os.path.exists(path):
        return None
    from PIL import Image

    try:
        with Image.open(path) as image:
            orientation = image.getexif().get(0x0112)
            size = upright(image.width, image.height, orientation)
    except Exception:  # noqa: BLE001 - not a picture PIL reads: no shape
        return None
    return make(*size) if size else None


def shapes_for(cache: str, refs: list[str]) -> dict[str, dict[str, Any] | None]:
    """Each ref's shape where it is known or cheap to learn: Immich's from the
    store, an upload's from the picture table, a bundled or downloaded
    picture's from its file's header (then kept)."""
    from homeframe.pictures import library
    from homeframe.tv import store as db

    out: dict[str, dict[str, Any] | None] = {}
    learned: list[tuple[str, dict[str, Any] | None]] = []
    uploads = [ref[2:] for ref in refs if ref.startswith("u/")]
    sizes: dict[str, dict[str, Any]] = {}
    for start in range(0, len(uploads), 500):
        chunk = uploads[start:start + 500]
        marks = ",".join("?" * len(chunk))
        for row in db.q(f"select id, width, height, created from images where id in ({marks})",  # noqa: S608 - placeholders only
                        *chunk):
            if row["width"] and row["height"]:
                added = datetime.datetime.fromtimestamp(float(row["created"] or 0))
                sizes[row["id"]] = make(int(row["width"]), int(row["height"]),
                                        taken=added.isoformat(timespec="seconds"))
    with _lock:
        _load(cache)
        stored = {ref: _known.get(ref) for ref in refs}
    for ref in refs:
        kind, _, name = ref.partition("/")
        if kind == "u":
            out[ref] = sizes.get(name)
            continue
        shape = stored.get(ref)
        if shape is None and kind == "b":
            shape = _from_file(library.image_path_sync("b", name, "hd"))
            learned.append((ref, shape))
        elif shape is None and kind == "r":
            from homeframe.pictures import remote

            cached = remote._cached_file(name)  # noqa: SLF001 - the downloaded copy, if there is one
            shape = _from_file(cached)
            learned.append((ref, shape))
        out[ref] = shape
    if any(shape for _, shape in learned):
        remember(cache, learned)
    return out


# --- does it fit? -----------------------------------------------------------------


def judge(shape: dict[str, Any] | None, screen: tuple[int, int], *, pair: bool = False
          ) -> dict[str, Any]:
    """How `shape` meets a screen of `screen` (width, height) pixels.

    `closeness`: how far the aspects are apart (1 is the same shape); `sharp`:
    the share of the screen's pixels the photo has where it is cropped to;
    `paired`: a portrait that shares a wide screen with another (`pair`)."""
    ratio = shape["w"] / shape["h"] if aspect(shape) else None  # unrounded
    sw, sh = screen
    if ratio is None or sw <= 0 or sh <= 0:
        return {"fits": False, "known": False, "closeness": 99.0, "sharp": 0.0, "paired": False}
    glass = sw / sh
    paired = bool(pair and glass >= WIDE and ratio < PORTRAIT)
    width = sw / 2 if paired else sw
    target = width / sh
    closeness = max(ratio / target, target / ratio)
    sharp = min(shape["w"] / width, shape["h"] / sh)  # type: ignore[index]
    return {
        # A pair is always cropped, each to its half (pages/frame.js): never filled.
        "fits": (paired or closeness <= FIT_TOLERANCE) and sharp >= SHARP_ENOUGH,
        "known": True,
        "closeness": round(closeness, 3),
        "sharp": round(min(sharp, 9.99), 2),
        "paired": paired,
    }


def _verdicts(refs: list[str], shapes: dict[str, dict[str, Any] | None],
              screen: tuple[int, int], pair: bool) -> dict[str, dict[str, Any]]:
    verdicts = {ref: judge(shapes.get(ref), screen, pair=pair) for ref in refs}
    # A portrait fits a wide screen only beside another: one alone gets the fill.
    pairs = [ref for ref, v in verdicts.items() if v["paired"] and v["fits"]]
    if len(pairs) < 2:
        for ref in pairs:
            verdicts[ref] = {**verdicts[ref], "fits": False}
    return verdicts


def choose(refs: list[str], shapes: dict[str, dict[str, Any] | None], mode: str,
           screen: tuple[int, int] | None, *, pair: bool = False) -> list[str]:
    """The refs a screen shows under `mode`, in their order.

    `all`: every one. `only`: those that fit (a photo of unknown shape does
    not). `prefer`: those that fit, or every one when none does."""
    if mode not in ("prefer", "only") or screen is None:
        return list(refs)
    verdicts = _verdicts(refs, shapes, screen, pair)
    fitting = [ref for ref in refs if verdicts[ref]["fits"]]
    if mode == "only" or fitting:
        return fitting
    return list(refs)


def _when(shape: dict[str, Any] | None) -> float:
    try:
        return datetime.datetime.fromisoformat(str((shape or {}).get("taken"))).timestamp()
    except (TypeError, ValueError, OSError):
        return 0.0


def rank(refs: list[str], shapes: dict[str, dict[str, Any] | None], screen: tuple[int, int],
         *, pair: bool = False) -> list[dict[str, Any]]:
    """Every ref with its verdict, best for the screen first: fitting, then
    the closest shape (in steps, so a sharper photo of nearly the same shape
    wins), then the sharper, then favorites, then the newest."""
    verdicts = _verdicts(refs, shapes, screen, pair)

    def key(ref: str) -> tuple:
        v, shape = verdicts[ref], shapes.get(ref) or {}
        return (
            not v["fits"],
            round(v["closeness"], 1),
            -min(v["sharp"], 1.5),
            not shape.get("fav"),
            -_when(shape),
        )

    out = []
    for ref in sorted(refs, key=key):
        shape = shapes.get(ref) or {}
        out.append({"ref": ref, **verdicts[ref], "w": shape.get("w"), "h": shape.get("h"),
                    "mp": shape.get("mp"), "fav": bool(shape.get("fav")),
                    "people": shape.get("people") or 0, "taken": shape.get("taken")})
    return out
