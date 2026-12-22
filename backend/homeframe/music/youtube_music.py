"""YouTube Music through Music Assistant: search it, and play a pasted link.

Music Assistant has a YouTube Music provider (`ytmusic`). Where the house has
added it there, music mode can search YouTube Music's songs, albums and
playlists and play them on the house's speakers like anything else, with no
key or account in Homeframe: Music Assistant does the asking, signed in as the
household set it up. Where it has not, nothing here is offered and a pasted
YouTube link is not something the speakers can play (they need the provider
to turn it into sound).

- `available`: whether Music Assistant has a YouTube Music provider loaded,
  asked of its `providers` command and kept for `KEPT_S`.
- `search`: Music Assistant's own search, keeping only what YouTube Music
  answered (by the item's provider, or a provider mapping of the library's
  item), so music mode's "YouTube" filter shows YouTube and nothing else.
- `resolve`: a link in any form (media/youtube_links.py) as the address
  Music Assistant's YouTube Music provider reads, and that item's name and
  picture where Music Assistant can say them.

Playing is not here: music mode's own play and start routes do it, so a Kid's
hours and a guest's "queue only" are held exactly as for anything else.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.media.youtube_links import YouTubeLink, music_uri, parse
from homeframe.music.client import MusicError, normalise

log = get_logger(__name__)

DOMAIN = "ytmusic"
KEPT_S = 60.0
#: What YouTube Music answers that music mode plays off a search.
KINDS = ("tracks", "albums", "playlists", "artists")


def _from_youtube(item: dict[str, Any]) -> bool:
    provider = str(item.get("provider") or "")
    if provider == DOMAIN or provider.startswith(f"{DOMAIN}--"):
        return True
    for mapping in item.get("provider_mappings") or []:
        if isinstance(mapping, dict) and mapping.get("provider_domain") == DOMAIN:
            return True
    uri = str(item.get("uri") or "")
    return uri.startswith(f"{DOMAIN}://")


class YouTubeMusic:
    def __init__(self, music: Any, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._music = music
        self._clock = clock
        self._known: tuple[float, bool] | None = None

    async def available(self) -> bool:
        """Whether Music Assistant has YouTube Music. Never raises: not knowing is no."""
        if not getattr(self._music, "configured", False):
            return False
        now = self._clock()
        if self._known and now - self._known[0] < KEPT_S:
            return self._known[1]
        try:
            providers = await self._music.command("providers") or []
        except MusicError:
            # Not cached: Music Assistant away for a moment is asked again next time.
            return False
        found = any(
            isinstance(p, dict) and p.get("domain") == DOMAIN
            and p.get("available", True) is not False
            for p in providers
        )
        self._known = (now, found)
        return found

    async def search(self, query: str, *, limit: int = 12) -> dict[str, Any]:
        words = " ".join((query or "").split())[:200]
        if not words:
            return {"results": {}, "query": ""}
        if not await self.available():
            raise MusicError("Music Assistant has no YouTube Music", code="no_youtube_music")
        raw = await self._music.command("music/search", {
            "search_query": words, "limit": limit,
            "media_types": [kind.rstrip("s") for kind in KINDS],
        }) or {}
        results: dict[str, list[dict[str, Any]]] = {}
        for kind in KINDS:
            items = raw.get(kind) if isinstance(raw, dict) else None
            if not isinstance(items, list):
                continue
            kept = [normalise(item, kind) for item in items
                    if isinstance(item, dict) and _from_youtube(item)][:limit]
            if kept:
                results[kind] = kept
        return {"results": results, "query": words}

    async def resolve(self, text: str) -> dict[str, Any]:
        """The link in `text` as music mode plays it. Raises MusicError
        `not_youtube` (no YouTube link in it) or `no_youtube_music`."""
        link: YouTubeLink | None = parse(text)
        if link is None:
            raise MusicError("That is not a YouTube link", code="not_youtube")
        if not await self.available():
            raise MusicError("Music Assistant has no YouTube Music", code="no_youtube_music")
        uri = music_uri(link)
        kind = "track" if link.video_id else ("album" if (link.list_id or "").startswith("OLAK5uy_")
                                               else "playlist")
        item: dict[str, Any] = {"uri": uri, "name": "", "kind": kind, "artist": "",
                                "album": "", "image": None, "explicit": False}
        try:
            found = await self._music.command("music/item_by_uri", {"uri": uri})
        except MusicError as exc:
            # Played as it is: Music Assistant looks it up again when it plays.
            log.info("youtube_music_lookup_failed", code=exc.code)
            found = None
        if isinstance(found, dict):
            named = normalise(found, f"{kind}s")
            item.update({k: v for k, v in named.items() if v})
        return {"link": link.as_dict(), "item": item}
