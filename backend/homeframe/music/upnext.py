"""What is up next on a Music Assistant player, outside music mode (#202).

Music mode's session carries its own queue to every screen (music/mode.py).
A speaker playing anything else from Music Assistant has a queue too, and the
Now Playing card on a wall (frontend pages/window-nowplaying.js) lists its
next few songs. This is where that list comes from.

Cheap on purpose, since every screen in a room asks about the same speaker:

- Nothing is asked of Home Assistant. Which queue a speaker plays comes from
  what the server already holds: the entity's `active_queue` attribute (the
  Music Assistant integration's own word, which follows a group to its
  leader), else the entity's unique id, which is its Music Assistant player id
  (ha/registry.py).
- Music Assistant is asked over the socket the server already keeps
  (music/client.py): the queue, then the few items after the current one.
- One answer per queue is kept for a short while and shared: screens asking
  together wait on one read, and a failure is kept as long as an answer, so a
  server that is away is not asked again by every screen. Music Assistant's
  own queue events drop the kept answer, so a changed queue is read fresh.
- A screen asks when its track changes, never on a timer (the card's rule).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.music.client import MusicError
from homeframe.music.mode import queue_item

log = get_logger(__name__)

# How long one answer serves everybody who asks about the same queue.
KEEP_S = 20.0
# The most songs kept (and so the most a screen can ask for).
MOST = 10
# The integration that provides Music Assistant's players in Home Assistant.
PLATFORM = "music_assistant"

_NONE: dict[str, Any] = {"available": False, "current": None, "items": []}


class UpNext:
    def __init__(self, ctx: Any, *, clock=time.monotonic) -> None:
        self._ctx = ctx
        self._clock = clock
        # queue id -> (kept until, answer)
        self._kept: dict[str, tuple[float, dict[str, Any]]] = {}
        # queue id -> the read under way, shared by everybody who asks meanwhile
        self._reading: dict[str, asyncio.Future] = {}
        self._heard: Any = None

    # --- which queue --------------------------------------------------------

    def queue_of(self, entity_id: str) -> str | None:
        """The Music Assistant queue this Home Assistant speaker plays, or
        None when it is not one of Music Assistant's players."""
        registry = getattr(self._ctx, "registry", None)
        entity = registry.get_entity(entity_id) if registry is not None else None
        if entity is None or getattr(entity, "platform", "") != PLATFORM:
            return None
        states = getattr(self._ctx, "states", None)
        state = states.get(entity_id) if states is not None else None
        active = ((state or {}).get("attributes") or {}).get("active_queue")
        if isinstance(active, str) and active:
            return active
        return getattr(entity, "unique_id", "") or None

    # --- reading ------------------------------------------------------------

    def _listen(self, music: Any) -> None:
        """Hear this client's queue events, once per client."""
        if self._heard is music:
            return
        self._heard = music
        self._kept.clear()
        if callable(getattr(music, "listen", None)):
            music.listen(self._on_event)
        if callable(getattr(music, "on_disconnect", None)):
            # Events sent while the socket was away are gone: nothing kept is sure.
            music.on_disconnect(lambda *_: self._kept.clear())

    def _on_event(self, message: dict) -> None:
        if message.get("event") in ("queue_updated", "queue_items_updated"):
            self._kept.pop(str(message.get("object_id") or ""), None)

    async def read(self, entity_id: str, limit: int = 3) -> dict[str, Any]:
        """The next `limit` songs on this speaker's queue: `{available,
        current: {title} | None, items: [{id, title, artist}]}`. Never an
        error: no queue to read is `available: false` and no items."""
        music = getattr(self._ctx, "music", None)
        if music is None or not getattr(music, "configured", True):
            return dict(_NONE)
        queue_id = self.queue_of(entity_id)
        if queue_id is None:
            return dict(_NONE)
        self._listen(music)
        answer = await self._answer(music, queue_id)
        return {**answer, "items": answer["items"][: max(1, min(limit, MOST))]}

    async def _answer(self, music: Any, queue_id: str) -> dict[str, Any]:
        kept = self._kept.get(queue_id)
        if kept is not None and kept[0] > self._clock():
            return kept[1]
        reading = self._reading.get(queue_id)
        if reading is None:
            reading = asyncio.ensure_future(self._read(music, queue_id))
            self._reading[queue_id] = reading
            reading.add_done_callback(lambda _done: self._reading.pop(queue_id, None))
        # Shielded: one screen going away must not cancel the read the others wait on.
        return await asyncio.shield(reading)

    async def _read(self, music: Any, queue_id: str) -> dict[str, Any]:
        try:
            answer = await self._ask(music, queue_id)
        except MusicError as exc:
            log.info("up_next_unavailable", code=exc.code)
            answer = dict(_NONE)
        self._kept[queue_id] = (self._clock() + KEEP_S, answer)
        return answer

    @staticmethod
    async def _ask(music: Any, queue_id: str) -> dict[str, Any]:
        queue = await music.command("player_queues/get", {"queue_id": queue_id})
        if not isinstance(queue, dict):
            return dict(_NONE)
        current = queue.get("current_index")
        # A queue that is not playing is what was played last, not what is next.
        if queue.get("state") not in ("playing", "paused") or not isinstance(current, int):
            return {"available": True, "current": None, "items": []}
        playing = queue.get("current_item")
        title = queue_item(playing)["title"] if isinstance(playing, dict) else ""
        raw = await music.command("player_queues/items", {
            "queue_id": queue_id, "limit": MOST, "offset": current + 1,
        })
        items = []
        for item in raw or []:
            if not isinstance(item, dict):
                continue
            said = queue_item(item)
            if said["title"]:
                items.append({"id": said["id"], "title": said["title"], "artist": said["artist"]})
        return {"available": True, "current": {"title": title} if title else None, "items": items}


def up_next_of(ctx: Any) -> UpNext:
    """The server's one reader, made on first use (as music/mode_link.py)."""
    service = getattr(ctx, "_up_next", None)
    if service is None:
        service = UpNext(ctx)
        ctx._up_next = service  # noqa: SLF001
    return service
