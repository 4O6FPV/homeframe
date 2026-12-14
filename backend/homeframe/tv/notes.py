"""Family notes and announcements — one way in, every screen in the room.

Both were TV-only (the hub's), written three times over (the admin, the voice
bridge, the TV app's own note), and the walls had neither (Phase 4,
2026-10-30). Now:

- a **note** ("Pick up milk") is stored once and shown quietly by every screen
  in its rooms: the TVs in their notes area, the walls as a line under the
  day's weather, until it expires;
- an **announcement** ("Dinner is ready") goes over whatever is on: the TVs'
  card with a soft chime, the walls' attention card, for `seconds`.

Rooms are the house's rooms (a TV's `room`, a wall's `room_id`); `all` is
every screen.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from homeframe.tv import store as db
from homeframe.tv.pubsub import hub


def add(text: str, rooms: list[str], hours: float) -> str:
    note_id = uuid.uuid4().hex[:10]
    db.x(
        "insert into notes (id, text, rooms, created, expires) values (?,?,?,?,?)",
        note_id,
        text[:300],
        json.dumps(rooms or ["all"]),
        time.time(),
        time.time() + hours * 3600 if hours else 0,
    )
    return note_id


def listing() -> list[dict[str, Any]]:
    """Every note, newest first, expired or not (the admin's list)."""
    return db.q("select * from notes order by created desc")


def remove(note_id: str) -> None:
    db.x("delete from notes where id = ?", note_id)


def live() -> list[dict[str, Any]]:
    """Every note not yet expired, whatever its rooms, newest first: a morning
    brief reads the ones addressed to its person (brief/assemble.py)."""
    now = time.time()
    return [
        {"id": note["id"], "text": note["text"], "created": note["created"]}
        for note in db.q("select * from notes order by created desc")
        if not ((note["expires"] or 0) and note["expires"] < now)
    ]


def for_room(room: str | None) -> list[dict[str, Any]]:
    """The live notes a screen in `room` shows (a screen with no room: `all` ones)."""
    now = time.time()
    out = []
    for note in db.q("select * from notes order by created desc"):
        rooms = json.loads(note["rooms"])
        if (note["expires"] or 0) and note["expires"] < now:
            continue
        if "all" in rooms or (room and room in rooms):
            out.append({"id": note["id"], "text": note["text"], "created": note["created"],
                        "expires": note["expires"] or None})
    return out


async def changed(ctx: Any) -> None:
    """Every screen re-reads its notes: the TVs' whole config, the walls a directive."""
    from homeframe.tv.admin import push_config

    for tv in db.q("select id from tvs"):
        await push_config(tv["id"])
    for panel in ctx.panels.list():
        ctx.directives.send(panel.id, {"type": "notes", "notes": for_room(panel.room_id)})


async def announce(
    ctx: Any, text: str, *, title: str = "", seconds: int = 60, rooms: list[str] | None = None,
    chime: bool = True,
) -> dict[str, list[str]]:
    """Over whatever is on, on every screen in `rooms`; it clears itself."""
    rooms = rooms or ["all"]
    seconds = max(10, min(seconds, 600))
    tvs = await hub.broadcast(
        {"type": "command", "id": uuid.uuid4().hex[:12], "action": "announce",
         "data": {"text": text, "title": title[:60], "seconds": seconds, "chime": chime}},
        None if "all" in rooms else rooms,
    )
    # The walls the way Home Assistant's display_request and the voice brain
    # reach them (alerts/house.py), so a message reaches a wall one way.
    walls = ctx.house.display({"what": "message", "title": title, "message": text,
                               "seconds": seconds, "rooms": rooms})
    from homeframe.system import household_report

    household_report.happened("announcements")
    return {"sent": tvs, "walls": walls}
