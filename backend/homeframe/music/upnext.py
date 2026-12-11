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
- A screen asks when its track changes, and again when told the queue changed:
  a queue edit without a track change (a song removed, moved, added, played
  next) drops the kept answer and, for a queue somebody read lately, pushes a
  small `up_next` frame to the screens, which ask again (#241). Nothing is
  read or pushed for a queue nobody has asked about. A screen with the list
  open also asks now and then (a safety net for a missed event); a screen
  with it closed asks nothing.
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
# A queue somebody asked about this lately is worth a push when it changes.
WATCH_S = 120.0
# Events of one queue within this are one push (a reorder is several).
PUSH_GAP_S = 1.0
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
        # queue id -> when a screen last asked about it
        self._asked: dict[str, float] = {}
        # queue ids with a push waiting out PUSH_GAP_S
        self._pushing: set[str] = set()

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
            self.changed(str(message.get("object_id") or ""))

    def changed(self, queue_id: str) -> None:
        """This queue changed (Music Assistant said so, or Homeframe edited
        it): the kept answer is dropped, and the screens that listed it are
        told to ask again, when somebody asked about it lately."""
        if not queue_id:
            return
        self._kept.pop(queue_id, None)
        asked = self._asked.get(queue_id)
        if asked is None or self._clock() - asked > WATCH_S or queue_id in self._pushing:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._pushing.add(queue_id)
        loop.call_later(PUSH_GAP_S, self._push, queue_id)

    def _push(self, queue_id: str) -> None:
        self._pushing.discard(queue_id)
        self._kept.pop(queue_id, None)
        directives = getattr(self._ctx, "directives", None)
        send = getattr(directives, "send_all", None)
        if not callable(send):
            return
        try:
            send({"type": "up_next", "queue_id": queue_id})
        except Exception:  # noqa: BLE001 - a nudge never breaks the music
            log.exception("up_next_push_failed")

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
        self._asked[queue_id] = self._clock()
        answer = await self._answer(music, queue_id)
        count = max(1, min(limit, MOST))
        return {**answer, "queue_id": queue_id, "items": answer["items"][:count]}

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
