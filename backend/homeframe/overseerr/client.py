"""Overseerr HTTP client — #111 (the media command center).

The panel never talks to Overseerr and never learns its API key; everything
goes through here, exactly as the Frigate proxy works. That includes the
posters: a poster URL in an Overseerr response points at TMDB, and a panel
must never fetch the internet directly (the CSP forbids it, and a wall panel
resolving arbitrary hosts is a wall panel that can be pointed at one). So the
client relays poster bytes from the configured Overseerr origin only, through
`imageproxy` — the one upstream this module is allowed to dial.

Response shapes are pinned by the tests against realistic fixture payloads
(`tests/doubles/mock_overseerr.py`); the endpoints used are:

- `GET  /api/v1/status`                       version, for "test connection"
- `GET  /api/v1/search?query=`                movies/tv (and people, dropped)
- `POST /api/v1/request`                      `{mediaType, mediaId, seasons?}`
- `GET  /api/v1/media?filter=allavailable&sort=mediaAdded`   bare media records (no titles)
- `GET  /api/v1/movie/{tmdbId}`, `/tv/{id}`   titles/posters for those records,
                                              and a title's status (seasons/requests.py)
- `GET  /api/v1/request?filter=&take=`        open requests, for the TVs' Coming soon
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import quote

import httpx

from homeframe.core.logging import get_logger
from homeframe.core.redirects import same_host_redirects
from homeframe.overseerr.config import OverseerrConfigStore

log = get_logger(__name__)

DEFAULT_TIMEOUT = 10.0

# How long a (media_type, media_id) pair is remembered after a successful
# request. Within it, an identical request is refused *here*, before Overseerr
# sees it — a tablet's request button being hammered must produce one request,
# not a queue of 409s racing each other upstream.
REQUEST_DEDUP_SECONDS = 60.0

# The recently-added rail is one bare `/media` page plus a details lookup per
# item; cached because a tablet re-mounting its dashboard must not re-crawl it.
RECENT_TTL_SECONDS = 300.0
MAX_RECENT_ITEMS = 20
# How long a failed crawl is remembered: inside it the stale rail is served
# without a request, and a cold rail raises without one.
RECENT_NEGATIVE_TTL_SECONDS = 60.0
# Detail lookups in flight at once. Twenty serial 10s timeouts held the rail
# lock for minutes; four at a time keeps a slow Overseerr to seconds without
# hammering it.
DETAIL_CONCURRENCY = 4

# TMDB poster size the proxy serves. One size: the widget renders one card.
POSTER_SIZE = "w342"

# TMDB's own image host, for an Overseerr whose image cache is switched off: its
# proxy then answers every poster 404 ("Image caching is disabled.") and every
# request tile was a bare title (2026-11-26). Fixed host, no credentials sent.
TMDB_IMAGE_BASE = "https://image.tmdb.org"

# A TMDB poster path is exactly `/<hash>.jpg` — anything else (an absolute
# URL, a traversal, a query string) is refused before a URL is even built.
POSTER_PATH_RE = re.compile(r"^/[A-Za-z0-9]+\.(?:jpg|jpeg|png)$")

# Poster cache: bounded by bytes, not entries, because the failure mode is
# memory. LRU eviction; a hot rail of 20 posters at ~30KB each fits many
# times over.
POSTER_CACHE_MAX_BYTES = 24 * 1024 * 1024
MAX_POSTER_BYTES = 4 * 1024 * 1024

# Overseerr media status enum → what a panel shows on the card.
_STATUS_NAMES = {
    1: "not_requested",  # UNKNOWN: Overseerr knows of it, nobody asked
    2: "requested",      # PENDING approval
    3: "requested",      # PROCESSING (approved, downloading)
    4: "partial",        # PARTIALLY_AVAILABLE (some seasons)
    5: "available",      # AVAILABLE on Plex
}


class OverseerrError(Exception):
    """Overseerr could not be reached or refused us. `code` says which."""

    def __init__(self, message: str, *, code: str = "upstream") -> None:
        super().__init__(message)
        self.code = code


def public_status(media_info: dict[str, Any] | None) -> str:
    """Card status from a result's `mediaInfo` (absent → never requested)."""
    if not isinstance(media_info, dict):
        return "not_requested"
    return _STATUS_NAMES.get(media_info.get("status"), "not_requested")


def public_result(item: dict[str, Any]) -> dict[str, Any] | None:
    """One search/details payload → the fields a card renders.

    Everything else — vote counts, genre ids, backdrop paths, the requester's
    account — is Overseerr's business, and relaying it would bloat every
    search a tablet makes.
    """
    media_type = item.get("mediaType")
    if media_type not in ("movie", "tv"):
        return None  # people results are not requestable
    date = item.get("releaseDate") or item.get("firstAirDate") or ""
    return {
        "media_type": media_type,
        "tmdb_id": item.get("id"),
        "title": item.get("title") or item.get("name") or "",
        "year": date[:4] if len(date) >= 4 else None,
        "overview": (item.get("overview") or "")[:400],
        "poster": item.get("posterPath"),
        "status": public_status(item.get("mediaInfo")),
    }


class OverseerrClient:
    def __init__(
        self,
        config: OverseerrConfigStore,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = config
        self._timeout = timeout
        # Tests hand in an httpx.MockTransport; production dials the network.
        self._transport = transport
        self._last_version: str = ""
        # (media_type, tmdb_id) → monotonic time of the last successful request.
        self._recent_requests: dict[tuple[str, int], float] = {}
        # Poster path → (bytes, content_type). Ordered for LRU eviction.
        self._posters: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._poster_bytes = 0
        # The enriched recently-added rail, cached whole.
        self._recent: list[dict[str, Any]] | None = None
        self._recent_at: float | None = None
        self._recent_lock = asyncio.Lock()
        # The last failed crawl, the error it raised, and whether the stale
        # rail has been said to be stale this episode.
        self._recent_failed_at: float | None = None
        self._recent_error: OverseerrError | None = None
        self._recent_stale_logged = False

    # --- plumbing ----------------------------------------------------------

    def _base_url(self) -> str:
        connection = self._config.get()
        if connection is None or not self._config.get_api_key():
            raise OverseerrError("Overseerr is not configured", code="not_configured")
        return connection.base_url.rstrip("/")

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        url = f"{self._base_url()}{path}"
        headers = {"X-Api-Key": self._config.get_api_key() or ""}
        # Tests hand in a transport; otherwise httpx's own (and nothing passed, so
        # a test that patches AsyncClient with its own transport still can).
        extra: dict[str, Any] = {"transport": self._transport} if self._transport else {}
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=True,
                # X-Api-Key is a header httpx would carry to another host.
                event_hooks=same_host_redirects(),
                **extra,
            ) as client:
                response = await client.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise OverseerrError(
                f"Could not reach Overseerr: {exc}", code="unreachable"
            ) from exc

        if response.status_code in (401, 403):
            raise OverseerrError("Overseerr rejected the API key", code="invalid_key")
        if response.status_code >= 500:
            raise OverseerrError(
                f"Overseerr returned {response.status_code}", code="upstream"
            )
        return response

    async def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self._request(method, path, **kwargs)
        if response.status_code >= 400:
            detail = ""
            try:
                detail = (response.json() or {}).get("message", "")
            except ValueError:
                pass
            raise OverseerrError(
                detail or f"Overseerr returned {response.status_code}", code="rejected"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise OverseerrError(
                "Overseerr returned a non-JSON response", code="bad_response"
            ) from exc

    # --- search ------------------------------------------------------------

    async def search(self, query: str, *, page: int = 1) -> dict[str, Any]:
        # Overseerr's request validator takes the query only percent-encoded
        # throughout (a space as %20, not +; an apostrophe as %27): httpx's
        # form-style params were refused for any title with a space.
        body = await self._json(
            "GET", f"/api/v1/search?query={quote(query, safe='')}&page={int(page)}"
        )
        raw = body.get("results") if isinstance(body, dict) else None
        if not isinstance(raw, list):
            raise OverseerrError("Overseerr returned an unexpected search shape",
                                 code="bad_response")
        results = [r for r in (public_result(item) for item in raw if isinstance(item, dict))
                   if r is not None]
        return {
            "results": results,
            "page": body.get("page", page),
            "total_results": body.get("totalResults", len(results)),
        }

    async def search_raw(self, query: str, *, page: int = 1) -> list[dict[str, Any]]:
        """Overseerr's search results as it sends them: movies, shows and people,
        with the fields `public_result` leaves out (popularity, genres, a
        person's `knownFor`, `mediaInfo.ratingKey`). For the TVs' search and the
        voice request (overseerr/finder.py), which rank and describe titles."""
        body = await self._json(
            "GET", f"/api/v1/search?query={quote(query, safe='')}&page={int(page)}"
        )
        raw = body.get("results") if isinstance(body, dict) else None
        if not isinstance(raw, list):
            raise OverseerrError("Overseerr returned an unexpected search shape",
                                 code="bad_response")
        return [item for item in raw if isinstance(item, dict)]

    async def details(self, media_type: str, tmdb_id: int) -> dict[str, Any]:
        """One title's details as Overseerr answers them (its `mediaInfo` is the status)."""
        if media_type not in ("movie", "tv"):
            raise OverseerrError(f"Not a media type: {media_type!r}", code="bad_request")
        body = await self._json("GET", f"/api/v1/{media_type}/{int(tmdb_id)}")
        if not isinstance(body, dict):
            raise OverseerrError("Overseerr returned an unexpected details shape",
                                 code="bad_response")
        return body

    async def requests(self, which: str, *, take: int = 20) -> list[dict[str, Any]]:
        """Request records under one of Overseerr's filters ("pending", "processing", ...).

        A record names its media by tmdbId and status only, like `/media` does —
        a caller wanting titles looks them up with `details`.
        """
        body = await self._json(
            "GET", "/api/v1/request",
            params={"filter": which, "take": max(1, min(take, 100)), "sort": "added"},
        )
        records = body.get("results") if isinstance(body, dict) else None
        if not isinstance(records, list):
            raise OverseerrError("Overseerr returned an unexpected request shape",
                                 code="bad_response")
        return [r for r in records if isinstance(r, dict)]

    # --- requesting --------------------------------------------------------

    async def request_media(
        self, media_type: str, media_id: int, *, seasons: list[int] | None = None
    ) -> dict[str, Any]:
        """POST a request, refusing an obvious duplicate before Overseerr sees it.

        Two rungs, both needed: the local memory catches a double-tap (and a
        panel retrying an ack it never got), and Overseerr's own 409 catches a
        request that another household member already made. Both surface as
        `code="duplicate"` so the widget shows "already requested" either way.
        """
        key = (media_type, media_id)
        last = self._recent_requests.get(key)
        if last is not None and (time.monotonic() - last) < REQUEST_DEDUP_SECONDS:
            raise OverseerrError(
                "This was already requested a moment ago", code="duplicate"
            )

        payload: dict[str, Any] = {"mediaType": media_type, "mediaId": media_id}
        if seasons:
            payload["seasons"] = seasons

        response = await self._request("POST", "/api/v1/request", json=payload)
        if response.status_code == 409:
            # Someone else got there first; remember it so the next tap is
            # refused locally too.
            self._recent_requests[key] = time.monotonic()
            raise OverseerrError("Already requested", code="duplicate")
        if response.status_code >= 400:
            detail = ""
            try:
                detail = (response.json() or {}).get("message", "")
            except ValueError:
                pass
            raise OverseerrError(
                detail or f"Overseerr refused the request ({response.status_code})",
                code="rejected",
            )

        self._recent_requests[key] = time.monotonic()
        # Requests changed what "recently added" will show soon; and the map
        # must not grow forever.
        self._prune_request_memory()
        try:
            body = response.json()
        except ValueError:
            body = {}
        return {"id": (body or {}).get("id"), "status": "requested"}

    def _prune_request_memory(self) -> None:
        cutoff = time.monotonic() - REQUEST_DEDUP_SECONDS
        stale = [key for key, at in self._recent_requests.items() if at < cutoff]
        for key in stale:
            del self._recent_requests[key]

    # --- recently added ----------------------------------------------------

    async def recently_added(self, *, limit: int = 12, force: bool = False) -> list[dict[str, Any]]:
        """The rail of what just landed on Plex, with titles and posters.

        Overseerr's `/media` records carry no title or poster — only a tmdbId
        and a status — so each is enriched with one details lookup. Cached
        whole: a tablet re-mounting its dashboard must not re-crawl twenty
        detail pages.
        """
        limit = max(1, min(limit, MAX_RECENT_ITEMS))
        async with self._recent_lock:
            now = time.monotonic()
            fresh = (
                self._recent_at is not None and (now - self._recent_at) < RECENT_TTL_SECONDS
            )
            if self._recent is not None and fresh and not force:
                return self._recent[:limit]

            failed_recently = (
                self._recent_failed_at is not None
                and (now - self._recent_failed_at) < RECENT_NEGATIVE_TTL_SECONDS
            )
            if failed_recently and not force:
                # Inside the negative window nothing is dialed: the stale
                # rail is served, and a rail that never existed stays absent.
                if self._recent is not None:
                    return self._recent[:limit]
                error = self._recent_error
                raise OverseerrError(
                    str(error) if error else "Overseerr unreachable (cached)",
                    code=error.code if error else "upstream",
                )

            try:
                items = await self._crawl_recent()
            except OverseerrError as exc:
                self._recent_failed_at = time.monotonic()
                self._recent_error = exc
                if self._recent is None:
                    raise
                # A stale rail beats an empty one: the titles that landed
                # last week are still the titles that landed last week.
                if not self._recent_stale_logged:
                    log.warning("overseerr_recent_stale", error=str(exc))
                    self._recent_stale_logged = True
                return self._recent[:limit]

            self._recent = items
            self._recent_at = time.monotonic()
            self._recent_failed_at = None
            self._recent_error = None
            self._recent_stale_logged = False
            return items[:limit]

    async def _crawl_recent(self) -> list[dict[str, Any]]:
        body = await self._json(
            "GET",
            "/api/v1/media",
            params={
                # Live Overseerr 1.34 rejects the docs-flavoured
                # "recentlyAdded"; its /media filter enum is
                # all/available/partial/allavailable/processing/pending,
                # and "what just landed on Plex" is available media sorted
                # by when it was added — verified against the real
                # instance the day the API key arrived.
                "filter": "allavailable",
                "take": MAX_RECENT_ITEMS,
                "sort": "mediaAdded",
            },
        )
        records = body.get("results") if isinstance(body, dict) else None
        if not isinstance(records, list):
            raise OverseerrError(
                "Overseerr returned an unexpected media shape", code="bad_response"
            )

        wanted: list[tuple[str, int, dict[str, Any]]] = []
        for record in records:
            if not isinstance(record, dict):
                continue
            media_type = record.get("mediaType")
            tmdb_id = record.get("tmdbId")
            if media_type not in ("movie", "tv") or not tmdb_id:
                continue
            wanted.append((media_type, int(tmdb_id), record))

        # The lookups run a few at a time rather than one after another;
        # the order of the rail is the order of `/media`, kept by `gather`.
        semaphore = asyncio.Semaphore(DETAIL_CONCURRENCY)
        details = await asyncio.gather(
            *(self._detail(semaphore, media_type, tmdb_id) for media_type, tmdb_id, _ in wanted)
        )

        items: list[dict[str, Any]] = []
        for (media_type, tmdb_id, record), found in zip(wanted, details, strict=True):
            if found is None:
                continue
            item = public_result({**found, "mediaType": media_type, "id": tmdb_id})
            if item is not None:
                item["status"] = public_status(record)
                items.append(item)
        return items

    async def _detail(
        self, semaphore: asyncio.Semaphore, media_type: str, tmdb_id: int
    ) -> dict[str, Any] | None:
        async with semaphore:
            try:
                return await self._json("GET", f"/api/v1/{media_type}/{tmdb_id}")
            except OverseerrError as exc:
                # One unresolvable title must not empty the rail.
                log.warning("overseerr_details_failed", tmdb_id=tmdb_id, error=str(exc))
                return None

    # --- posters -----------------------------------------------------------

    async def _tmdb_poster(self, path: str) -> httpx.Response:
        url = f"{TMDB_IMAGE_BASE}/t/p/{POSTER_SIZE}{path}"
        try:
            async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False) as client:
                return await client.get(url)
        except httpx.HTTPError as exc:
            raise OverseerrError(f"Could not reach TMDB: {exc}", code="unreachable") from exc

    async def poster(self, path: str) -> tuple[bytes, str]:
        """Poster bytes for a TMDB poster path, via Overseerr's image proxy.

        The path is validated against the exact shape TMDB uses before any URL
        is built, and the host is always the configured Overseerr origin —
        this method structurally cannot be steered at an arbitrary host.
        """
        if not POSTER_PATH_RE.match(path):
            raise OverseerrError(f"Not a poster path: {path!r}", code="bad_request")

        cached = self._posters.get(path)
        if cached is not None:
            self._posters.move_to_end(path)
            return cached

        # Overseerr 1.33 moved the proxy under /tmdb and answers the old path 400:
        # every poster on the panels was a letter (uicrawl, 2026-10-29). The new
        # path first, the old one for an older install.
        response = await self._request("GET", f"/imageproxy/tmdb/t/p/{POSTER_SIZE}{path}")
        if response.status_code in (400, 404):
            response = await self._request("GET", f"/imageproxy/t/p/{POSTER_SIZE}{path}")
        if response.status_code in (400, 404):
            # Overseerr's image cache is off (or this poster isn't in it): TMDB itself,
            # the same path Overseerr would have fetched, never with Overseerr's key.
            response = await self._tmdb_poster(path)
        if response.status_code >= 400:
            raise OverseerrError(f"No poster at {path!r}", code="rejected")
        body = response.content
        if len(body) > MAX_POSTER_BYTES:
            raise OverseerrError("Overseerr returned an oversized image", code="bad_response")
        content_type = response.headers.get("content-type", "image/jpeg")
        if not content_type.startswith("image/"):
            raise OverseerrError(
                f"Unexpected content type for a poster: {content_type}", code="bad_response"
            )

        self._posters[path] = (body, content_type)
        self._poster_bytes += len(body)
        while self._poster_bytes > POSTER_CACHE_MAX_BYTES and self._posters:
            _, (evicted, _type) = self._posters.popitem(last=False)
            self._poster_bytes -= len(evicted)
        return body, content_type

    # --- status ------------------------------------------------------------

    @property
    def last_version(self) -> str:
        return self._last_version

    async def test_connection(self) -> dict[str, Any]:
        """Admin "Save" — never raises, always a message."""
        try:
            body = await self._json("GET", "/api/v1/status")
        except OverseerrError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc), "code": "upstream"}
        version = str(body.get("version", "")) if isinstance(body, dict) else ""
        self._last_version = version
        return {"ok": True, "version": version}
