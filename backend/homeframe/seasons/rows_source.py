"""Who fills the TVs' Plex rows, and Homeframe filling them.

The rows used to come only from a publisher a house ran itself (feeds.py). Now
Homeframe builds them from the Plex server set in Seasons (plex_rows.py), and a
publisher is optional. The setting (Connections → Plex) is one of:

    auto       Homeframe builds them, unless a publisher sent its rows in the
               last hour: then the publisher's are kept and nothing is built
               (a house that already runs one keeps it, unchanged).
    homeframe  Homeframe builds them; a publisher's rows and New are ignored.
    publisher  only a publisher's; Homeframe builds nothing.

Homeframe builds Continue / This week / Leaving soon / Watchlist / Downloading
every 10 minutes and New in Plex every 15, into the same feeds a publisher sends,
so the TVs and the artwork proxy are unchanged. Plex not answering keeps what
the TVs have.

The TVs read New in Plex's list from a Home Assistant entity (the TV's
`plex_new` role), as they did the publisher's `sensor.plex_new_unwatched`: this
writes `sensor.homeframe_plex_new` into Home Assistant (ha/rest.py), again after
every reconnect, and a TV that has not set the role is sent that entity.

The TV search's Plex results and a poster's Mark watched / Hide need the
house's own scripts (hooks `tv_plex_search`, `tv_plex_action`) with a publisher;
with Plex set up and no such script, they are answered here (tv/actions.py)
and the TVs are told so by a stand-in hook name (`BUILTIN_HOOK`), which the TV
app reads as "available". A house's own script still wins.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.seasons.feeds import PlexFeeds
from homeframe.seasons.plex import PlexError
from homeframe.seasons.plex_rows import PlexRowsBuilder

log = get_logger(__name__)

SENSOR = "sensor.homeframe_plex_new"
SENSOR_NAME = "Plex new and unwatched"
DETAILS_PATH = "/api/tv/plex/feed/new"
# What a TV is sent for a Plex hook the server answers itself: any non-empty name
# turns the TV's menu items on. A TV calls it through the server; with the server
# away the app tries a script by that name in Home Assistant, which has none.
BUILTIN_HOOK = "builtin"
BUILTIN_HOOKS = ("tv_plex_search", "tv_plex_action")
ROWS_EVERY = 600.0
NEW_EVERY = 900.0
TICK_SECONDS = 60.0
# A publisher that sent its rows this recently is the source (it sends every 10-15 min).
PUBLISHER_FRESH = 3600.0
PLEX_ACTIONS = ("watched", "unwatched", "hide", "unhide_all")
SEARCH_ID = re.compile(r"^[0-9a-f]{8,32}$")
QUERY_MAX = 80

PublishState = Callable[[str, Any, dict[str, Any]], Awaitable[bool]]


class PlexRowsSource:
    def __init__(
        self,
        store: Any,
        feeds: PlexFeeds,
        builder: PlexRowsBuilder,
        *,
        hidden_path: Path,
        publish_state: PublishState | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.feeds = feeds
        self.builder = builder
        self._hidden_path = hidden_path
        self._publish_state = publish_state
        self._clock = clock
        self.rows_at = 0.0  # the last try at each, for the timer
        self.new_at = 0.0
        self.built_at = 0.0  # the last rows that worked, for the admin
        self.error = ""
        self._sensor: dict[str, Any] | None = None
        self._sent: tuple[str, bool] | None = None
        self._tasks: set[asyncio.Task] = set()
        self._lock = asyncio.Lock()

    # --- who -------------------------------------------------------------------------

    def setting(self) -> str:
        return self.store.rows_source()

    def plex_configured(self) -> bool:
        return bool(self.store.plex_public()["configured"])

    def publisher_fresh(self) -> bool:
        return self._clock() - self.feeds.publisher_at() < PUBLISHER_FRESH

    def active(self) -> str:
        """Who fills the rows now: "homeframe", "publisher" or "none"."""
        setting = self.setting()
        if setting == "publisher":
            return "publisher"
        if not self.plex_configured():
            return "publisher" if self.publisher_fresh() else "none"
        if setting == "homeframe":
            return "homeframe"
        return "publisher" if self.publisher_fresh() else "homeframe"

    def builtin_actions(self) -> bool:
        """Whether the TV search's Plex part and Mark watched / Hide are answered
        here when the house has no script for them."""
        return self.plex_configured() and self.setting() != "publisher"

    def takes_publisher(self) -> bool:
        """Whether a publisher's rows and New are kept (not with "homeframe")."""
        return self.setting() != "homeframe"

    def public(self) -> dict[str, Any]:
        at = self.feeds.publisher_at()
        return {
            "source": self.setting(),
            "active": self.active(),
            "publisher_at": at or None,
            "built_at": self.built_at or None,
            "error": self.error,
            "entity": SENSOR,
        }

    # --- what the TVs are sent -----------------------------------------------------

    def tv_entities(self, found: dict[str, Any]) -> dict[str, Any]:
        """The roles a TV has not set: New in Plex is this server's entity while it
        builds the rows."""
        if self.active() != "homeframe" or found.get("plex_new"):
            return found
        return {**found, "plex_new": SENSOR}

    def tv_hooks(self, hooks: dict[str, str]) -> dict[str, str]:
        """Search is answered here whoever fills the rows; Mark watched / Hide only while
        Homeframe builds New in Plex (a publisher's New never reads this Hide list)."""
        if not self.builtin_actions():
            return hooks
        offered = BUILTIN_HOOKS if self.active() == "homeframe" else ("tv_plex_search",)
        return {**hooks, **{h: BUILTIN_HOOK for h in offered if not hooks.get(h)}}

    # --- building --------------------------------------------------------------------

    async def refresh_rows(self) -> bool:
        self.rows_at = self._clock()
        try:
            rows = await self.builder.rows(self.feeds.get_json("rows"))
        except PlexError as exc:
            self.error = str(exc)
            log.warning("plex_rows_build_failed", error=str(exc))
            return False
        if self.active() != "homeframe":
            return False  # a publisher started sending during the build: its rows stay
        self.feeds.put("rows", rows, by="homeframe")
        self.built_at = self._clock()
        self.error = ""
        log.info("plex_rows_built", **{k: len(v) for k, v in rows.items() if isinstance(v, list)})
        return True

    async def refresh_new(self) -> bool:
        self.new_at = self._clock()
        try:
            items, found = await self.builder.new(self.hidden())
            machine = await self.builder.machine_id()
        except PlexError as exc:
            self.error = str(exc)
            log.warning("plex_new_build_failed", error=str(exc))
            return False
        if self.active() != "homeframe":
            return False
        self.feeds.put("new", found, by="homeframe")
        self._sensor = {
            "state": len(items),
            "attributes": {
                "friendly_name": SENSOR_NAME,
                "machine_id": machine,
                "items": items,
                "details": DETAILS_PATH,
                "updated": time.strftime("%Y-%m-%d %H:%M", time.localtime(self._clock())),
            },
        }
        await self._publish()
        log.info("plex_new_built", items=len(items))
        return True

    async def _publish(self) -> None:
        if self._sensor is None or self._publish_state is None:
            return
        try:
            await self._publish_state(SENSOR, self._sensor["state"], self._sensor["attributes"])
        except Exception as exc:  # noqa: BLE001 - the next round sends it again
            log.warning("plex_new_publish_failed", error=type(exc).__name__)

    async def on_ha_connect(self) -> None:
        """Home Assistant forgets a written entity when it restarts: send it again."""
        if self.active() == "homeframe":
            await self._publish()

    async def tick(self, push: Callable[[], Awaitable[None]]) -> None:
        active = self.active()
        if active == "homeframe":
            async with self._lock:
                now = self._clock()
                if now - self.rows_at >= ROWS_EVERY:
                    await self.refresh_rows()
                if now - self.new_at >= NEW_EVERY:
                    await self.refresh_new()
        # The TVs' New in Plex entity and their Plex menu items follow who fills the
        # rows: send them their config when that changes.
        sent = (active, self.builtin_actions())
        if self._sent is None:
            self._sent = sent
        elif sent != self._sent:
            self._sent = sent
            await push()

    def kick(self, push: Callable[[], Awaitable[None]]) -> None:
        """After the admin changed the setting: a round now, in the background (a build
        can take a while, and longer with Plex away)."""
        task = asyncio.get_running_loop().create_task(self.tick(push))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def loop(self, push: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await self.tick(push)
            except Exception:  # noqa: BLE001 - the next tick tries again
                log.exception("plex_rows_tick_failed")
            await asyncio.sleep(TICK_SECONDS)

    # --- the TVs' actions ------------------------------------------------------------

    async def search(self, query: str, search_id: str) -> None:
        """A TV search's Plex part: the results as feed `search-<id>`, which the TV
        reads back. Plex not answering is no results, as with the publisher."""
        query = (query or "").strip()[:QUERY_MAX]
        if not query or not SEARCH_ID.match(search_id or ""):
            raise ValueError("A search needs words and its id")
        try:
            results = await self.builder.search(query)
        except PlexError as exc:
            log.info("plex_search_failed", error=str(exc))
            results = []
        self.feeds.put(f"search-{search_id}", {"query": query, "results": results}, by="homeframe")

    async def action(self, rating_key: str, action: str) -> None:
        """A poster's Mark watched / unwatched (in Plex) or Hide from New in Plex."""
        rating_key = str(rating_key or "").strip()
        if action not in PLEX_ACTIONS:
            raise ValueError(f"{action!r} is not a Plex action")
        if action != "unhide_all" and not (rating_key.isascii() and rating_key.isdigit()):
            raise ValueError("Which title?")
        if action in ("watched", "unwatched"):
            await self.builder.library.scrobble(rating_key, watched=action == "watched")
        elif action == "hide":
            self._save_hidden(self.hidden() | {rating_key})
        else:
            self._save_hidden(set())
        log.info("plex_action", action=action, rating_key=rating_key)
        if self.active() == "homeframe":
            # What the TVs show changes now, not at the next round (in the background:
            # the TV is told it worked without waiting for the rebuild).
            task = asyncio.get_running_loop().create_task(self._after_action(action))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _after_action(self, action: str) -> None:
        async with self._lock:
            if action in ("watched", "unwatched"):
                await self.refresh_rows()
            await self.refresh_new()

    # --- hidden from New in Plex -----------------------------------------------------

    def hidden(self) -> set[str]:
        try:
            found = json.loads(self._hidden_path.read_text())
        except (OSError, ValueError):
            return set()
        return {str(k) for k in found} if isinstance(found, list) else set()

    def _save_hidden(self, keys: set[str]) -> None:
        self._hidden_path.parent.mkdir(parents=True, exist_ok=True)
        partial = self._hidden_path.with_suffix(".part")
        partial.write_text(json.dumps(sorted(keys)))
        os.replace(partial, self._hidden_path)
