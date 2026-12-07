"""Where to look in a picture: a focus point for cropping it to any screen.

A screen fills itself with a photo (`object-fit: cover`), so a portrait photo
on a landscape wall loses its top and bottom, and a landscape photo on a
portrait tablet its sides. Cropped from the middle, that is often the faces.
This finds the busy part of the picture (edges: faces, people, things, not sky
or wall) on a small grayscale copy, and the screens crop around it
(`object-position`). Cheap: a 96-pixel thumbnail, a few milliseconds a photo,
worked out once and kept in the cache.

The answer is (x, y) in percent, pulled a little toward the upper middle
where photographers put what matters, and kept off the very edges.
"""

from __future__ import annotations

import json
import os
import threading
import uuid

from PIL import Image, ImageFilter, ImageOps

from homeframe.core.logging import get_logger

log = get_logger(__name__)

THUMB = 96
# Where a photo's subject usually is, and how much that guess counts.
PRIOR = (50.0, 42.0)
PRIOR_WEIGHT = 0.35
LIMIT = (12.0, 88.0)

_lock = threading.Lock()
_known: dict[str, tuple[float, float]] = {}
_loaded_from: str | None = None


def _store_path(cache: str) -> str:
    return os.path.join(cache, "focus.json")


def _load(cache: str) -> None:
    global _loaded_from
    if _loaded_from == cache:
        return
    _known.clear()
    try:
        with open(_store_path(cache), encoding="utf-8") as handle:
            data = json.load(handle)
        for key, value in (data or {}).items():
            if isinstance(value, list) and len(value) == 2:
                _known[str(key)] = (float(value[0]), float(value[1]))
    except (OSError, ValueError, TypeError):
        pass
    _loaded_from = cache


def _save(cache: str) -> None:
    os.makedirs(cache, exist_ok=True)
    tmp = f"{_store_path(cache)}.{uuid.uuid4().hex[:6]}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump({k: list(v) for k, v in _known.items()}, handle)
    os.replace(tmp, _store_path(cache))


def point_of(image: Image.Image) -> tuple[float, float]:
    """The focus of an image already open, in percent."""
    small = ImageOps.exif_transpose(image).convert("L")
    small.thumbnail((THUMB, THUMB))
    edges = small.filter(ImageFilter.FIND_EDGES)
    width, height = edges.size
    data = list(edges.getdata())
    total = sx = sy = 0.0
    for index, value in enumerate(data):
        # Ignore the outer pixel ring (the filter's own border) and faint texture.
        x, y = index % width, index // width
        if x in (0, width - 1) or y in (0, height - 1) or value < 24:
            continue
        weight = float(value) ** 2
        total += weight
        sx += weight * x
        sy += weight * y
    if not total or width < 3 or height < 3:
        return PRIOR
    fx = 100.0 * (sx / total) / (width - 1)
    fy = 100.0 * (sy / total) / (height - 1)
    fx = fx * (1 - PRIOR_WEIGHT) + PRIOR[0] * PRIOR_WEIGHT
    fy = fy * (1 - PRIOR_WEIGHT) + PRIOR[1] * PRIOR_WEIGHT
    return (round(min(max(fx, LIMIT[0]), LIMIT[1]), 1), round(min(max(fy, LIMIT[0]), LIMIT[1]), 1))


def known(cache: str, ref: str) -> tuple[float, float] | None:
    with _lock:
        _load(cache)
        return _known.get(ref)


def forget(cache: str, refs: list[str]) -> None:
    """These pictures changed (edited in Immich, #122): their focus is worked out again."""
    with _lock:
        _load(cache)
        gone = [ref for ref in refs if _known.pop(ref, None) is not None]
        if gone:
            try:
                _save(cache)
            except OSError:
                log.info("focus_not_saved")


def flush(cache: str) -> None:
    """Write what is known: once per batch of `work_out(..., save=False)`, not per picture."""
    with _lock:
        _load(cache)
        try:
            _save(cache)
        except OSError:
            log.info("focus_not_saved")


def work_out(
    cache: str, ref: str, path: str, *, save: bool = True
) -> tuple[float, float] | None:
    """Find and keep `ref`'s focus from its file. Blocking: call in a thread.
    `save=False` leaves the writing to `flush` (a batch writes the file once)."""
    try:
        with Image.open(path) as image:
            image.draft("L", (THUMB * 4, THUMB * 4))
            point = point_of(image)
    except Exception:  # noqa: BLE001 - no focus is the middle, which is what we had
        log.debug("focus_unreadable", ref=ref)
        return None
    with _lock:
        _load(cache)
        _known[ref] = point
        if save:
            try:
                _save(cache)
            except OSError:
                log.info("focus_not_saved")
    return point
