"""The order a Frame or a screensaver walks its photos, and whose it leaves out (#83).

Two of a Frame's choices that are not about one photo's look but about the
whole rotation, shared with the screensavers (models/frame.py,
models/screensaver.py):

- **Order.** `shuffle` (the default) and, on a Frame, `album`, as before;
  `newest` and `oldest` walk the photos by when each was taken: Immich's
  date for its photos and clips, the day an upload was added for an upload.
  Photos with no date (the bundled scenes, pictures from a link) come last,
  by name, so the order is the same on every screen and every poll.
- **People left out.** Immich person ids; the library leaves their photos
  and clips out (pictures/library.py `leave_out`, through Immich's person
  search filter). Validated here so a model refuses anything that is not
  an id.
"""

from __future__ import annotations

import re
from typing import Any, Literal

FrameOrder = Literal["shuffle", "album", "newest", "oldest"]
ScreensaverOrder = Literal["shuffle", "newest", "oldest"]
BY_DATE = ("newest", "oldest")

#: An Immich person id: a UUID, though only its alphabet is held to.
PERSON_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def person_ids(ids: list[str]) -> list[str]:
    for person in ids:
        if not PERSON_ID.fullmatch(str(person)):
            raise ValueError(f"{person!r} is not an Immich person id")
    return list(dict.fromkeys(ids))


def by_date(entries: list[dict[str, Any]], shapes: dict[str, Any], *, newest: bool
            ) -> list[dict[str, Any]]:
    """Manifest entries by when each was taken (`taken` in its shape,
    pictures/shape.py), newest or oldest first; undated ones last, by id."""
    def taken(entry: dict[str, Any]) -> str:
        shape = shapes.get(entry["id"].replace("_", "/", 1)) or {}
        return str(shape.get("taken") or "")

    dated = [e for e in entries if taken(e)]
    undated = sorted((e for e in entries if not taken(e)), key=lambda e: e["id"])
    # ISO dates sort as text; the id settles a tie the same way every time.
    dated.sort(key=lambda e: e["id"])
    dated.sort(key=taken, reverse=newest)
    return dated + undated
