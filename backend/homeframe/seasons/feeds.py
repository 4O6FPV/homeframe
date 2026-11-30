"""The TVs' Plex rows (built here, or from a house publisher), and their Plex artwork.

Homeframe builds the rows itself from the Plex server set in Seasons
(plex_rows.py, rows_source.py) and keeps them here like a publisher's.

The TVs' New / Continue / This week / Watchlist / Leaving soon rows and the
Plex part of their search come from a publisher outside Homeframe (a Home
Assistant app that reads Plex). It used to write them, and small copies of
every poster and backdrop, into Home Assistant's `www/` folder, which Home
Assistant serves at `/local/` to anyone who asks, no login. Now it hands the
rows to Homeframe (`PUT /api/integration/v1/plex/feed/{name}`, with an
integration token) and names artwork by the title's Plex rating key; a TV
reads both from its own listener with its device token:

    GET /api/tv/plex/feed/{name}          the JSON the publisher last sent
    GET /plex/image/{rating_key}/{kind}   a poster or backdrop, through Plex's resizer

The feed is kept as sent: Homeframe does not know its shape beyond "a JSON
object". The artwork is fetched from Plex the first time a TV asks and kept on
disk, so a TV never holds the Plex token and Plex is asked once per title.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.seasons.plex import PlexError, PlexLibrary

log = get_logger(__name__)

# `rows`, `new`, or one search's results (`search-<id>`, the id the TV made up).
FEED_NAME = re.compile(r"^(rows|new|search-[0-9a-f]{8,32})$")
MAX_FEED_BYTES = 512 * 1024
# A search is read once, within seconds of being written: keep only the latest few.
KEEP_SEARCHES = 20
# When a publisher last sent `rows` or `new` (rows_source.py leaves the rows to it).
PUBLISHER_STAMP = "publisher.json"
SEARCH_MAX_AGE = 3600.0

# What each kind of artwork is, at the size the TVs draw it (the sizes the
# publisher used for its own copies): Plex's resizer source and the box.
IMAGE_KINDS: dict[str, tuple[str, int, int, int | None]] = {
    "poster": ("thumb", 300, 450, None),
    "art": ("art", 1280, 720, 80),
}
# Artwork is refetched after a week (a title's poster can change) and the
# cache is trimmed to the most recently used files.
IMAGE_MAX_AGE = 7 * 24 * 3600.0
KEEP_IMAGES = 600


class PlexFeeds:
    def __init__(
        self,
        root: Path,
        library: PlexLibrary,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._feeds = root / "feeds"
        self._images = root / "images"
        self.library = library
        self._clock = clock

    # --- the feeds --------------------------------------------------------------

    @staticmethod
    def valid_name(name: str) -> bool:
        return bool(FEED_NAME.match(name))

    def put(self, name: str, body: dict[str, Any], *, by: str = "publisher") -> int:
        """Keep a feed under `name`, sent by the house's publisher or built here
        (`by="homeframe"`, rows_source.py); the size written."""
        if not self.valid_name(name):
            raise ValueError("unknown feed")
        if by != "publisher" and not (self._feeds.parent / PUBLISHER_STAMP).exists():
            # The first feed built here: keep what the files said of a publisher first.
            self._stamp(self._legacy_at())
        data = json.dumps(body, separators=(",", ":")).encode()
        if len(data) > MAX_FEED_BYTES:
            raise ValueError("feed too large")
        self._feeds.mkdir(parents=True, exist_ok=True)
        path = self._feeds / f"{name}.json"
        partial = path.with_suffix(".part")
        partial.write_bytes(data)
        os.replace(partial, path)
        if by == "publisher" and name in ("rows", "new"):
            self.saw_publisher()
        if name.startswith("search-"):
            self._trim_searches()
        return len(data)

    def saw_publisher(self) -> None:
        """A publisher sent its rows: Homeframe leaves them to it (rows_source.py)."""
        self._stamp(self._clock())

    def _stamp(self, at: float) -> None:
        self._feeds.mkdir(parents=True, exist_ok=True)
        stamp = self._feeds.parent / PUBLISHER_STAMP
        partial = stamp.with_suffix(".part")
        partial.write_text(json.dumps({"at": at}))
        os.replace(partial, stamp)

    def publisher_at(self) -> float:
        """When a publisher last sent its rows (0: never). Before the stamp existed only
        a publisher wrote the feeds, so without one their age says when it last did."""
        try:
            return float(json.loads((self._feeds.parent / PUBLISHER_STAMP).read_text())["at"])
        except (OSError, ValueError, KeyError, TypeError):
            return self._legacy_at()

    def _legacy_at(self) -> float:
        found = 0.0
        for name in ("rows", "new"):
            try:
                found = max(found, (self._feeds / f"{name}.json").stat().st_mtime)
            except OSError:
                continue
        return found

    def get_json(self, name: str) -> dict[str, Any] | None:
        body = self.get(name)
        try:
            found = json.loads(body) if body is not None else None
        except ValueError:
            return None
        return found if isinstance(found, dict) else None

    def get(self, name: str) -> bytes | None:
        if not self.valid_name(name):
            return None
        try:
            return (self._feeds / f"{name}.json").read_bytes()
        except OSError:
            return None

    def _trim_searches(self) -> None:
        now = self._clock()
        found = sorted(self._feeds.glob("search-*.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for i, path in enumerate(found):
            if i >= KEEP_SEARCHES or now - path.stat().st_mtime > SEARCH_MAX_AGE:
                path.unlink(missing_ok=True)

    # --- the artwork ------------------------------------------------------------

    async def image(self, rating_key: str, kind: str) -> Path | None:
        """A title's poster or backdrop on disk, from Plex the first time (or once a
        week); None when Plex has none, is not set up, or cannot be reached."""
        if not rating_key.isdigit() or kind not in IMAGE_KINDS:
            return None
        path = self._images / kind / f"{rating_key}.jpg"
        now = self._clock()
        try:
            fresh = now - path.stat().st_mtime < IMAGE_MAX_AGE
        except OSError:
            fresh = False
        if fresh:
            os.utime(path)  # recently used: kept by the trim
            return path
        source, width, height, quality = IMAGE_KINDS[kind]
        try:
            body, _type = await self.library.image(
                f"/library/metadata/{rating_key}/{source}", width, height, quality=quality
            )
        except PlexError as exc:
            if path.exists():
                return path  # yesterday's copy beats a hole
            log.info("plex_image_failed", rating_key=rating_key, kind=kind, error=str(exc))
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        partial.write_bytes(body)
        os.replace(partial, path)
        self._trim_images(path.parent)
        return path

    @staticmethod
    def _trim_images(folder: Path) -> None:
        found = sorted(folder.glob("*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in found[KEEP_IMAGES:]:
            path.unlink(missing_ok=True)
