"""Uploaded pictures — the bytes rules for anything the admin lets you upload.

Today that is a person's face (models/person.py). Sniffing magic bytes, capping
a size and mapping a content type to a file extension live here rather than
there so the next upload path imports them instead of re-deriving its own
allow-list — a second list drifts, and the direction it drifts is always
*wider*: somebody adds SVG for one feature and every other feature is now
serving script. (Photos for walls and TVs go through the picture library,
homeframe/pictures/library.py, which re-encodes everything it is given.)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

# What a browser will actually decode. Deliberately short: an upload path that
# accepts anything is an upload path that serves anything. SVG is absent on
# purpose — it is a document format that executes script, not a picture.
ALLOWED_IMAGE_TYPES: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

ImageContentType = Literal["image/jpeg", "image/png", "image/webp"]

# The admin downscales before it uploads, so a real photograph arrives well
# under 200KB. The cap is for the case where it did not — a hand-rolled POST,
# or a browser where the canvas step failed — and exists so a panel on a slow
# link is never asked to fetch a 12-megapixel original.
MAX_PHOTO_BYTES = 2 * 1024 * 1024

# Magic bytes, checked against the declared content type. A `Content-Type`
# header is a claim by the client; these are a property of the file.
_MAGIC: dict[str, tuple[bytes, ...]] = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/webp": (b"RIFF",),
}


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def sniff_image_type(data: bytes) -> str | None:
    """The image type the *bytes* say they are, or None if they say nothing."""
    for content_type, prefixes in _MAGIC.items():
        if any(data.startswith(prefix) for prefix in prefixes):
            # WebP shares its RIFF header with several other formats, so it
            # needs the second signature too.
            if content_type == "image/webp" and data[8:12] != b"WEBP":
                continue
            return content_type
    return None
