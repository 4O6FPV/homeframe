"""How light and how busy each corner of a picture is, for legible words over it.

A Frame writes the time, the weather or a caption in one corner of a photo.
White over a bright sky disappears; a heavy black band over a dark photo is
an ugly rectangle. So for each corner the screen is told three things, worked
out once per picture on a small copy and kept in the cache like the crop
focus (pictures/focus.py):

- how light it is (relative luminance, 0..1), so the words are dark over a
  light corner and light over a dark one;
- how busy it is (the spread of its luminance), so a quiet corner gets a
  faint scrim and a busy one a stronger one;
- its own color, deep and muted, so the scrim is a shade of the photo rather
  than gray laid over it.

Cheap: a 64-pixel thumbnail, a millisecond or two a picture.
"""

from __future__ import annotations

import colorsys
import json
import os
import threading
import uuid
from typing import Any

from PIL import Image, ImageOps, ImageStat

from homeframe.core.logging import get_logger

log = get_logger(__name__)

THUMB = 64
#: How much of the width and height a corner region covers: about where the
#: corner's words sit on a 16:9 screen, cropped or filled.
REGION = (0.42, 0.34)
CORNERS = ("tl", "tr", "bl", "br")

_lock = threading.Lock()
_known: dict[str, dict[str, Any]] = {}
_loaded_from: str | None = None


def _store_path(cache: str) -> str:
    return os.path.join(cache, "tone.json")


def _load(cache: str) -> None:
    global _loaded_from
    if _loaded_from == cache:
        return
    _known.clear()
    try:
        with open(_store_path(cache), encoding="utf-8") as handle:
            data = json.load(handle)
        for key, value in (data or {}).items():
            if isinstance(value, dict):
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


def _luminance(r: float, g: float, b: float) -> float:
    """Relative luminance (WCAG) of an sRGB color given as 0..255."""

    def lin(channel: float) -> float:
        c = channel / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _deep(r: float, g: float, b: float) -> str:
    """The region's color as a scrim: its hue, muted, and dark enough that
    light words read over it."""
    h, _l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    rr, gg, bb = colorsys.hls_to_rgb(h, 0.12, min(s, 0.45))
    return f"#{round(rr * 255):02x}{round(gg * 255):02x}{round(bb * 255):02x}"


def _pale(r: float, g: float, b: float) -> str:
    """The same color, pale: the scrim behind dark words over a light corner."""
    h, _l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    rr, gg, bb = colorsys.hls_to_rgb(h, 0.92, min(s, 0.35))
    return f"#{round(rr * 255):02x}{round(gg * 255):02x}{round(bb * 255):02x}"


def regions_of(image: Image.Image) -> dict[str, Any]:
    """The tone of an image already open: per corner `[luminance, busy,
    deep color, pale color]`, and `light` for the picture as a whole."""
    small = ImageOps.exif_transpose(image).convert("RGB")
    small.thumbnail((THUMB, THUMB))
    width, height = small.size
    rw, rh = max(1, round(width * REGION[0])), max(1, round(height * REGION[1]))
    boxes = {
        "tl": (0, 0, rw, rh),
        "tr": (width - rw, 0, width, rh),
        "bl": (0, height - rh, rw, height),
        "br": (width - rw, height - rh, width, height),
    }
    out: dict[str, Any] = {}
    for name, box in boxes.items():
        region = small.crop(box)
        r, g, b = ImageStat.Stat(region).mean[:3]
        gray = ImageStat.Stat(region.convert("L"))
        # The spread of brightness, 0..1: a sky is ~0.03, leaves are ~0.2.
        busy = min(1.0, gray.stddev[0] / 128.0)
        out[name] = [round(_luminance(r, g, b), 3), round(busy, 3), _deep(r, g, b), _pale(r, g, b)]
    whole = ImageStat.Stat(small).mean[:3]
    out["light"] = _luminance(*whole) > 0.45
    return out


def known(cache: str, ref: str) -> dict[str, Any] | None:
    with _lock:
        _load(cache)
        return _known.get(ref)


def forget(cache: str, refs: list[str]) -> None:
    """These pictures changed (edited in Immich, #122): their tone is worked out again."""
    with _lock:
        _load(cache)
        gone = [ref for ref in refs if _known.pop(ref, None) is not None]
        if gone:
            try:
                _save(cache)
            except OSError:
                log.info("tone_not_saved")


def flush(cache: str) -> None:
    with _lock:
        _load(cache)
        try:
            _save(cache)
        except OSError:
            log.info("tone_not_saved")


def work_out(cache: str, ref: str, path: str, *, save: bool = True) -> dict[str, Any] | None:
    """Find and keep `ref`'s tone from its file. Blocking: call in a thread."""
    try:
        with Image.open(path) as image:
            image.draft("RGB", (THUMB * 4, THUMB * 4))
            tone = regions_of(image)
    except Exception:  # noqa: BLE001 - no tone is the screen's own scrim, as before
        log.debug("tone_unreadable", ref=ref)
        return None
    with _lock:
        _load(cache)
        _known[ref] = tone
        if save:
            try:
                _save(cache)
            except OSError:
                log.info("tone_not_saved")
    return tone
