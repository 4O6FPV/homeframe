"""The Plex library, read for the seasonal rows.

Home Assistant's Plex integration browses titles but not their genres, labels,
collections or summaries, which is what a season is matched on, so this reads
Plex's own API with a token the admin gives (kept in the secret store). It is
read once a day (service.py) and kept on disk; a TV's request never reaches
Plex, except for a poster the server has not fetched before.

A scan is a handful of requests whatever the library's size: the sections, one
listing per movie or show section, and the members of only those collections
and labels some season is named for.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from homeframe.core.logging import get_logger
from homeframe.core.redirects import same_host_redirects
from homeframe.seasons.matching import has_word

log = get_logger(__name__)

DEFAULT_TIMEOUT = 30.0
# plex.tv's metadata service, where an account's watchlist is (the server's token works).
DISCOVER_URL = "https://discover.provider.plex.tv"
POSTER_WIDTH, POSTER_HEIGHT = 240, 360
# A safety net for a library with thousands of auto-made collections.
MAX_TAG_FETCHES = 60


class PlexError(RuntimeError):
    def __init__(self, message: str, *, code: str = "error") -> None:
        super().__init__(message)
        self.code = code


#: What the admin is told for each code. A PlexError's own message can carry the
#: HTTP library's text (an address, a socket error): that goes to the log, and a
#: person reads one of these.
SAID = {
    "not_configured": "Plex is not set up",
    "unreachable": "Could not reach Plex. Check the address, and that Plex is running.",
    "invalid_token": "Plex refused the token",
    "upstream": "Plex answered with an error",
    "bad_response": "Plex did not answer as expected",
}


def said(code: str) -> str:
    """The sentence for a PlexError's code (SAID), for a person to read."""
    return SAID.get(code, "Plex did not answer")


def _same(title: str) -> str:
    return " ".join(title.casefold().split())


def _playable(node: dict[str, Any], title: str) -> dict[str, Any]:
    return {"rating_key": str(node["ratingKey"]), "title": str(node.get("title") or title)}


def _tags(node: dict[str, Any], key: str) -> list[str]:
    return [str(t.get("tag")) for t in node.get(key) or [] if isinstance(t, dict) and t.get("tag")]


def library_item(node: dict[str, Any]) -> dict[str, Any] | None:
    """One movie or show from a section listing, as the seasons see it."""
    kind = node.get("type")
    key = str(node.get("ratingKey") or "")
    if kind not in ("movie", "show") or not key:
        return None
    if kind == "movie":
        watched = int(node.get("viewCount") or 0) > 0
    else:
        leaves = int(node.get("leafCount") or 0)
        watched = leaves > 0 and int(node.get("viewedLeafCount") or 0) >= leaves
    year = node.get("year")
    return {
        "rating_key": key,
        "type": kind,
        "title": str(node.get("title") or ""),
        "year": year if isinstance(year, int) else None,
        "summary": str(node.get("summary") or "")[:1000],
        "genres": _tags(node, "Genre"),
        "labels": _tags(node, "Label"),
        "collections": _tags(node, "Collection"),
        "content_rating": str(node.get("contentRating") or ""),
        "watched": watched,
        "added_at": int(node.get("addedAt") or 0),
        "thumb": str(node.get("thumb") or ""),
    }


class PlexLibrary:
    """Plex's API at an address and token read per call (an admin change needs no restart)."""

    def __init__(
        self,
        base_url: Callable[[], str],
        token: Callable[[], str],
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
        discover_url: str = DISCOVER_URL,
    ) -> None:
        self._base_url = base_url
        self._token = token
        self._timeout = timeout
        self._transport = transport
        self._discover_url = discover_url

    @property
    def configured(self) -> bool:
        return bool((self._base_url() or "").strip() and self._token())

    def client(self) -> httpx.AsyncClient:
        """A client on this server, for a caller making several reads in a row (`get`)."""
        return self._client()

    async def get(self, client: httpx.AsyncClient, path: str, **params: Any) -> dict[str, Any]:
        """One read on a `client()`: the answer's MediaContainer."""
        return await self._get(client, path, **params)

    def _client(self, base: str | None = None) -> httpx.AsyncClient:
        base = (base or self._base_url() or "").rstrip("/")
        token = self._token() or ""
        if not base or not token:
            raise PlexError("Plex is not set up", code="not_configured")
        return httpx.AsyncClient(
            base_url=base,
            timeout=self._timeout,
            follow_redirects=True,
            # The token is a header httpx would carry to another host.
            event_hooks=same_host_redirects(),
            transport=self._transport,
            headers={
                "X-Plex-Token": token,
                "Accept": "application/json",
                "X-Plex-Client-Identifier": "homeframe-seasons",
                "X-Plex-Product": "Homeframe",
            },
        )

    async def _get(self, client: httpx.AsyncClient, path: str, **params: Any) -> dict[str, Any]:
        try:
            response = await client.get(path, params=params or None)
        except httpx.HTTPError as exc:
            raise PlexError(f"Could not reach Plex: {exc}", code="unreachable") from exc
        if response.status_code in (401, 403):
            raise PlexError("Plex refused the token", code="invalid_token")
        if response.status_code >= 400:
            raise PlexError(f"Plex answered {response.status_code}", code="upstream")
        try:
            body = response.json()
        except ValueError as exc:
            raise PlexError("Plex did not answer in JSON", code="bad_response") from exc
        container = body.get("MediaContainer") if isinstance(body, dict) else None
        return container if isinstance(container, dict) else {}

    async def library_titles(self) -> dict[str, str]:
        """The first movie and the first show library's names ({"movie": "Films", ...}):
        what Home Assistant's Plex title search needs when a room did not name them."""
        async with self._client() as client:
            sections = (await self._get(client, "/library/sections")).get("Directory") or []
        out: dict[str, str] = {}
        for section in sections:
            if isinstance(section, dict) and section.get("type") in ("movie", "show"):
                out.setdefault(str(section["type"]), str(section.get("title") or ""))
        return {k: v for k, v in out.items() if v}

    async def identity(self) -> dict[str, Any]:
        """The server's name and version: the proof a saved address and token work."""
        async with self._client() as client:
            root = await self._get(client, "/")
        return {
            "name": str(root.get("friendlyName") or ""),
            "version": str(root.get("version") or ""),
        }

    async def machine_id(self) -> str:
        """The server's machine identifier: what a TV's Plex deep link names it by."""
        async with self._client() as client:
            root = await self._get(client, "/")
        machine = str(root.get("machineIdentifier") or "")
        if not machine:
            raise PlexError("Plex did not say who it is", code="bad_response")
        return machine

    async def find_playable(
        self, media_type: str, title: str, year: int | None = None
    ) -> dict[str, Any] | None:
        """The item "Watch on <room>" should start: a movie by title (and year), or a
        show's next episode — on deck, else the first unwatched, else the first.

        `None` when the library has no such title. Matching is on the title as
        typed, case and spacing aside; a year, when given, picks among remakes.
        """
        kind = "movie" if media_type == "movie" else "show"
        wanted = _same(title)
        async with self._client() as client:
            found = await self._get(client, "/search", query=title)
            matches = [
                node for node in found.get("Metadata") or []
                if isinstance(node, dict) and node.get("type") == kind
                and _same(str(node.get("title") or "")) == wanted and node.get("ratingKey")
            ]
            if year:
                matches.sort(key=lambda node: node.get("year") != year)
            if not matches:
                return None
            best = matches[0]
            if kind == "movie":
                return _playable(best, title)
            show_key = str(best["ratingKey"])
            show = await self._get(client, f"/library/metadata/{show_key}", includeOnDeck=1)
            for node in show.get("Metadata") or []:
                if not isinstance(node, dict):
                    continue
                # Plex's JSON gives On Deck as one object (a list in older answers).
                deck = (node.get("OnDeck") or {}).get("Metadata") or []
                deck = deck[0] if isinstance(deck, list) and deck else deck
                if isinstance(deck, dict) and deck.get("ratingKey"):
                    return _playable(deck, title)
            listing = await self._get(client, f"/library/metadata/{show_key}/allLeaves")
            leaves = [
                node for node in listing.get("Metadata") or []
                if isinstance(node, dict) and node.get("ratingKey")
            ]
            if not leaves:
                return None
            unwatched = [node for node in leaves if not int(node.get("viewCount") or 0)]
            return _playable((unwatched or leaves)[0], title)

    async def scan(self, *, collections: list[str], labels: list[str]) -> list[dict[str, Any]]:
        """Every movie and show, with the members of the named collections and labels marked."""
        async with self._client() as client:
            sections = (await self._get(client, "/library/sections")).get("Directory") or []
            items: dict[str, dict[str, Any]] = {}
            fetches = 0
            for section in sections:
                if not isinstance(section, dict) or section.get("type") not in ("movie", "show"):
                    continue
                key = str(section.get("key") or "")
                listing = await self._get(client, f"/library/sections/{key}/all")
                for node in listing.get("Metadata") or []:
                    item = library_item(node) if isinstance(node, dict) else None
                    if item is not None:
                        items[item["rating_key"]] = item

                # Section listings don't always carry collections and labels: read the
                # members of the ones a season is named for.
                found = (await self._get(client, f"/library/sections/{key}/collections")).get(
                    "Metadata"
                ) or []
                for coll in found:
                    name = str(coll.get("title") or "") if isinstance(coll, dict) else ""
                    if not name or not has_word(name, collections) or fetches >= MAX_TAG_FETCHES:
                        continue
                    fetches += 1
                    members = await self._get(
                        client, f"/library/collections/{coll.get('ratingKey')}/children"
                    )
                    for node in members.get("Metadata") or []:
                        item = items.get(str(node.get("ratingKey") or ""))
                        if item is not None and name not in item["collections"]:
                            item["collections"].append(name)

                found = (await self._get(client, f"/library/sections/{key}/label")).get(
                    "Directory"
                ) or []
                for tag in found:
                    name = str(tag.get("title") or "") if isinstance(tag, dict) else ""
                    if not name or not has_word(name, labels) or fetches >= MAX_TAG_FETCHES:
                        continue
                    fetches += 1
                    members = await self._get(
                        client, f"/library/sections/{key}/all", label=tag.get("key")
                    )
                    for node in members.get("Metadata") or []:
                        item = items.get(str(node.get("ratingKey") or ""))
                        if item is not None and name not in item["labels"]:
                            item["labels"].append(name)
        log.info("seasons_library_scanned", items=len(items), tag_fetches=fetches)
        return list(items.values())

    async def watchlist(self, limit: int = 30) -> list[dict[str, Any]]:
        """The Plex account's watchlist on plex.tv (the token's account), newest first:
        each entry's title, year and type ("movie" / "show")."""
        async with self._client(self._discover_url) as client:
            found = await self._get(
                client, "/library/sections/watchlist/all",
                includeCollections=1, includeExternalMedia=1,
                **{"X-Plex-Container-Start": 0, "X-Plex-Container-Size": max(1, limit)},
            )
        return [node for node in found.get("Metadata") or [] if isinstance(node, dict)][:limit]

    async def scrobble(self, rating_key: str, *, watched: bool) -> None:
        """Mark a title (a movie, an episode or a whole show) watched or unwatched."""
        verb = "scrobble" if watched else "unscrobble"
        async with self._client() as client:
            try:
                response = await client.get(
                    f"/:/{verb}",
                    params={"key": rating_key, "identifier": "com.plexapp.plugins.library"},
                )
            except httpx.HTTPError as exc:
                raise PlexError(f"Could not reach Plex: {exc}", code="unreachable") from exc
        if response.status_code in (401, 403):
            raise PlexError("Plex refused the token", code="invalid_token")
        if response.status_code >= 400:
            raise PlexError(f"Plex answered {response.status_code}", code="upstream")

    async def poster(self, thumb: str) -> tuple[bytes, str]:
        """A title's poster at the TV row's size, through Plex's own resizer."""
        return await self.image(thumb, POSTER_WIDTH, POSTER_HEIGHT)

    async def image(
        self, source: str, width: int, height: int, *, quality: int | None = None
    ) -> tuple[bytes, str]:
        """Any of Plex's images (a thumb or art path) resized by Plex to fit the box."""
        params: dict[str, Any] = {
            "url": source,
            "width": width,
            "height": height,
            "minSize": 1,
            "upscale": 1,
        }
        if quality:
            params["quality"] = quality
        async with self._client() as client:
            try:
                response = await client.get("/photo/:/transcode", params=params)
            except httpx.HTTPError as exc:
                raise PlexError(f"Could not reach Plex: {exc}", code="unreachable") from exc
        if response.status_code >= 400:
            raise PlexError(f"Plex answered {response.status_code}", code="upstream")
        return response.content, response.headers.get("content-type", "image/jpeg")
