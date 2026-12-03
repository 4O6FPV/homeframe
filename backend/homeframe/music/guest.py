"""Guest music (#67): what a "queue only" screen or person may add, and how
many of their songs are waiting in each room's queue.

A guest may see what plays and add a song to the queue, at the end (or next,
where the admin allowed it), and nothing else: no skip, no pause, no volume, no
rooms, no removing or reordering. The routes refuse the rest (api/music.py,
api/music_mode.py); this keeps count of what guests added, so one party cannot
fill a room's queue (`limit` songs from guests waiting at once), and says who
added each, for the hosts' "Added by" badges.

The count is read from Music Assistant's queue each time, not kept by hand: a
song that played, or that the host removed or skipped past, no longer counts.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: A song, not an album, an artist or a playlist (a guest adds one at a time).
TRACK_URI = re.compile(r"^[A-Za-z0-9_.+-]+://track/.+")
#: How far past the current track the count looks (Music Assistant's page).
WINDOW = 200
#: A song whose place in the queue was never found counts this long (seconds).
UNPLACED_S = 15 * 60
#: Guests added this many songs across the house before the oldest are forgotten.
KEEP = 200


class GuestRefused(Exception):
    """A guest's add the house says no to, in words for the glass."""

    def __init__(self, message: str, *, code: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass
class Added:
    queue_id: str
    uri: str
    who: str
    at: float = field(default_factory=time.time)
    #: Music Assistant's id for the queue item, once found.
    item_id: str | None = None
    #: Where it was in the whole queue, when last seen.
    index: int | None = None


def is_track(uri: str) -> bool:
    return bool(TRACK_URI.match(uri or ""))


def check_enqueue(enqueue: str, *, play_next: bool) -> None:
    """Only "add to the end", and "next" where allowed. Anything that plays now
    or replaces the queue is the hosts'."""
    if enqueue == "add":
        return
    if enqueue == "next" and play_next:
        return
    raise GuestRefused(
        "Guests can add songs to the end of the queue" if enqueue == "next"
        else "Guests can add songs to the queue, not play them now",
        code="not_permitted", status=403,
    )


def ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 11th, 22nd."""
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _uri_of(item: dict[str, Any]) -> str:
    return str((item.get("media_item") or {}).get("uri") or "")


class GuestQueue:
    """Songs guests added, by queue (a Music Assistant queue id: a room's, or
    music mode's leader's)."""

    def __init__(self) -> None:
        self._added: list[Added] = []
        self._lock = asyncio.Lock()

    # --- reading the queue -------------------------------------------------

    @staticmethod
    async def _queue(music: Any, queue_id: str) -> tuple[int, int]:
        """(current index, or -1 when nothing is current; the queue's length)."""
        queue = await music.command("player_queues/get", {"queue_id": queue_id})
        queue = queue if isinstance(queue, dict) else {}
        current = queue.get("current_index")
        total = queue.get("items")
        return (current if isinstance(current, int) else -1,
                total if isinstance(total, int) else 0)

    @staticmethod
    async def _items(music: Any, queue_id: str, offset: int, limit: int) -> list[dict]:
        items = await music.command("player_queues/items", {
            "queue_id": queue_id, "limit": limit, "offset": max(0, offset)})
        return [item for item in items or [] if isinstance(item, dict)]

    async def waiting(self, music: Any, queue_id: str) -> list[Added]:
        """The songs guests added to this queue that have not played yet."""
        mine = [added for added in self._added if added.queue_id == queue_id]
        if not mine:
            return []
        current, total = await self._queue(music, queue_id)
        upcoming = await self._items(music, queue_id, current + 1, WINDOW)
        where = {str(item.get("queue_item_id") or ""): current + 1 + n
                 for n, item in enumerate(upcoming)}
        whole = current + 1 + len(upcoming) >= total
        now = time.time()
        kept: list[Added] = []
        for added in mine:
            if added.item_id is not None and added.item_id in where:
                added.index = where[added.item_id]
                kept.append(added)
            elif added.item_id is None:
                # Never placed: it counts for a while rather than not at all.
                if now - added.at < UNPLACED_S:
                    kept.append(added)
            elif not whole and added.index is not None and added.index > current + len(upcoming):
                # Further along than the page read: still waiting.
                kept.append(added)
        gone = {id(added) for added in mine} - {id(added) for added in kept}
        self._added = [added for added in self._added if id(added) not in gone]
        return kept

    # --- adding --------------------------------------------------------------

    async def add(self, music: Any, queue_id: str, uri: str, enqueue: str, who: str,
                  limit: int, play: Any) -> dict[str, Any]:
        """Check the room's guest songs against `limit`, run `play` (the add
        itself) and find where the song landed: `{position, in_line}` (1 is
        next, "3rd in line")."""
        if not is_track(uri):
            raise GuestRefused("Guests can add songs one at a time", code="guest_tracks_only",
                               status=422)
        async with self._lock:
            waiting = await self.waiting(music, queue_id)
            if len(waiting) >= limit:
                raise GuestRefused(
                    f"The queue already has {limit} {'song' if limit == 1 else 'songs'} "
                    "from guests. Add another once one has played.",
                    code="guest_limit", status=429)
            result = await play()
            added = Added(queue_id=queue_id, uri=uri, who=who)
            current = -1
            try:
                current = await self._place(music, added, enqueue)
            except Exception:  # noqa: BLE001 - it was added; where is a nicety
                log.debug("guest_queue_place_failed", queue=queue_id)
            self._added.append(added)
            del self._added[:-KEEP]
        position = added.index - current if added.index is not None else None
        if position is not None and position < 1:
            position = None
        log.info("guest_music_added", queue=queue_id, who=who, position=position)
        return {"result": result, "position": position,
                "in_line": f"{ordinal(position)} in line" if position else None,
                "waiting": len(waiting) + 1, "limit": limit}

    async def _place(self, music: Any, added: Added, enqueue: str) -> int:
        """Find the song just added (its item id and index); the current index."""
        current, total = await self._queue(music, added.queue_id)
        guess = current + 1 if enqueue == "next" else total - 1
        offset = max(0, guess - 4)
        near = await self._items(music, added.queue_id, offset, 9)
        found = [(offset + n, item) for n, item in enumerate(near) if _uri_of(item) == added.uri]
        if found:
            # The one nearest the guess (the same song may be in the queue twice).
            index, item = min(found, key=lambda pair: abs(pair[0] - guess))
            added.item_id = str(item.get("queue_item_id") or "") or None
            added.index = index
        return current

    # --- the hosts' badges -----------------------------------------------------

    def who_added(self, item_id: str) -> str | None:
        for added in reversed(self._added):
            if added.item_id == item_id:
                return added.who
        return None
