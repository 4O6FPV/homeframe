"""Kids' drawings in the photo rotation (#240, from #161 and #122).

A household photographs or scans a child's drawings into an album and says
whose they are (Pictures, the album's **Drawings by**; `albums.drawings_by`).
Nothing else is new to set: the album is checked on a Frame, a screensaver or
a room like any other, and from then on its pictures are drawings wherever
they show:

- each says whose it is and when, small, where a caption goes: "Mia · March
  2024". The date is when Immich says the picture was taken, or the day an
  upload was added; a picture with no date says the name alone;
- each is shown whole, never cropped to the glass: the edge of a drawing is
  part of the drawing;
- the photo rules' filters and "Fit to this screen" leave them alone (a sheet
  of paper is never a favorite, and never the screen's shape);
- in a shuffled rotation they are spread among the photos, one after every
  few (`EVERY`), so twenty drawings are not lost among five thousand photos
  and do not come all at once either. With "No repeats" the drawings have a
  round of their own inside the photos' round (api/photos.py `arrange`).

An album nobody marked is an album of photos, exactly as before.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from homeframe.pictures import library
from homeframe.tv import store as db

#: A drawing comes after this many photos.
EVERY = 4
#: ... the first one after this many, so a screen that rests shows one soon.
FIRST_AFTER = 2
NAME_MOST = 40

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")
_SPACE = re.compile(r"\s+")
_UNPRINTABLE = re.compile(r"[\x00-\x1f\x7f]")


def clean_name(by: Any) -> str:
    """A child's name as typed, tidied: one line, single spaces, not too long."""
    return _SPACE.sub(" ", _UNPRINTABLE.sub(" ", str(by or ""))).strip()[:NAME_MOST].strip()


def marked() -> dict[str, str]:
    """Album id -> whose drawings it holds, for the albums that say so."""
    try:
        rows = db.q("select id, drawings_by from albums where drawings_by != ''")
    except sqlite3.Error:
        # No picture library to read (a bare install's first moments): no drawings.
        return {}
    return {str(row["id"]): str(row["drawings_by"]) for row in rows}


async def of_albums(album_ids: list[str] | tuple[str, ...]) -> dict[str, str]:
    """Picture ref -> whose drawing it is, for the drawings in these albums.
    Empty (and nothing is asked of Immich) when none of them is marked."""
    names = marked()
    out: dict[str, str] = {}
    for album in album_ids:
        if album not in names:
            continue
        for ref in await library.album_items([album]):
            # Not the built-in scenes a linked album falls back to when
            # Immich is down: those are nobody's drawings.
            if not ref.startswith("b/"):
                out.setdefault(ref, names[album])
    return out


def month_of(shape: dict[str, Any] | None) -> str:
    """"2024-03" from a shape's `taken` (pictures/shape.py); "" without one."""
    taken = str((shape or {}).get("taken") or "")
    return taken[:7] if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", taken[:7]) else ""


def mark(entries: list[dict[str, Any]], who: dict[str, str],
         shapes: dict[str, dict[str, Any] | None]) -> list[dict[str, Any]]:
    """Each drawing's manifest entry saying so: `drawing: {by, month}`."""
    if not who:
        return entries
    for entry in entries:
        ref = str(entry["id"]).replace("_", "/", 1)
        if ref in who:
            entry["drawing"] = {"by": who[ref], "month": month_of(shapes.get(ref))}
    return entries


def caption(by: str, month: str) -> str:
    """"Mia · March 2024", as a TV writes it (walls word their own)."""
    if not month:
        return by
    year, _, number = month.partition("-")
    return f"{by} · {_MONTHS[int(number) - 1]} {year}"


def weave(photos: list[Any], drawn: list[Any], *, every: int = EVERY,
          first_after: int = FIRST_AFTER) -> list[Any]:
    """`drawn` spread through `photos`: one after the first `first_after`
    photos, then one after every `every`. Both keep their own order; whatever
    is left of either follows at the end."""
    if not drawn or not photos:
        return [*photos, *drawn]
    out: list[Any] = []
    waiting = iter(drawn)
    for at, photo in enumerate(photos):
        out.append(photo)
        if at + 1 >= first_after and (at + 1 - first_after) % every == 0:
            nxt = next(waiting, None)
            if nxt is not None:
                out.append(nxt)
    out.extend(waiting)
    return out
