"""Scripted mock Overseerr — #111's fixture server.

Implements the surface the media center actually uses, with payloads shaped
like a real Overseerr 1.x answers them (pinned from its OpenAPI document, not
invented):

- `GET  /api/v1/status`                       `{"version": "1.33.2", ...}`
- `GET  /api/v1/search?query=`                paged results carrying camelCase
                                              TMDB fields and, when Overseerr
                                              knows the media, a `mediaInfo`
                                              whose `status` is the 1–5 enum.
- `POST /api/v1/request`                      201 with the request record;
                                              409 for a duplicate.
- `GET  /api/v1/media?filter=allavailable&sort=mediaAdded`   bare media records: `tmdbId`,
                                              `mediaType`, `status` — **no
                                              titles, no posters**, which is
                                              why the client enriches them.
- `GET  /api/v1/movie/{id}`, `/api/v1/tv/{id}` the enrichment lookups.
- `GET  /api/v1/request?filter=&take=`        request records (`media` carries a
                                              tmdbId and status, no title), for
                                              the TVs' Coming soon.
- `GET  /imageproxy/tmdb/t/p/{size}{path}`    poster bytes (`/imageproxy/t/p/…` before 1.33).

Fault injection covers the adversarial list: bad API key, dead server,
oversized poster, duplicate requests.
"""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from aiohttp import web

from tests.doubles.mock_frigate import TINY_JPEG

DEFAULT_API_KEY = "MTY-not-a-real-overseerr-key"


def _movie(tmdb_id: int, title: str, year: str, poster: str, status: int | None) -> dict:
    """A search result shaped like Overseerr's `MovieResult`."""
    result: dict[str, Any] = {
        "id": tmdb_id,
        "mediaType": "movie",
        "popularity": 543.2,
        "posterPath": poster,
        "backdropPath": "/some-backdrop.jpg",
        "voteCount": 8123,
        "voteAverage": 8.2,
        "genreIds": [878, 12],
        "overview": f"The one about {title}.",
        "originalLanguage": "en",
        "title": title,
        "originalTitle": title,
        "releaseDate": f"{year}-02-27",
        "adult": False,
        "video": False,
    }
    if status is not None:
        result["mediaInfo"] = _media_record(tmdb_id, "movie", status)
    return result


def _tv(tmdb_id: int, name: str, year: str, poster: str, status: int | None) -> dict:
    result: dict[str, Any] = {
        "id": tmdb_id,
        "mediaType": "tv",
        "posterPath": poster,
        "voteAverage": 7.9,
        "overview": f"The series about {name}.",
        "name": name,
        "originalName": name,
        "firstAirDate": f"{year}-02-20",
    }
    if status is not None:
        result["mediaInfo"] = _media_record(tmdb_id, "tv", status)
    return result


def _media_record(tmdb_id: int, media_type: str, status: int) -> dict:
    """One row of `/api/v1/media` — note: no title, no poster."""
    return {
        "id": 1000 + tmdb_id % 1000,
        "mediaType": media_type,
        "tmdbId": tmdb_id,
        "tvdbId": None,
        "status": status,
        "createdAt": "2026-07-20T04:07:15.000Z",
        "updatedAt": "2026-07-21T04:07:15.000Z",
        "mediaAddedAt": "2026-07-21T04:00:00.000Z",
    }


@dataclass
class MockOverseerrState:
    version: str = "1.33.2"
    # Search results by lowercase query substring.
    search: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # Bare media rows for /api/v1/media?filter=allavailable&sort=mediaAdded.
    recently_added: list[dict[str, Any]] = field(default_factory=list)
    # tmdbId → details payload, for /api/v1/movie/{id} and /api/v1/tv/{id}.
    movie_details: dict[int, dict[str, Any]] = field(default_factory=dict)
    tv_details: dict[int, dict[str, Any]] = field(default_factory=dict)
    # Request records by filter ("pending", "processing"), for GET /api/v1/request.
    request_lists: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # Poster paths the imageproxy will serve.
    posters: set[str] = field(default_factory=set)
    # Overseerr before 1.33 served posters at /imageproxy/t/p/…; since, only at
    # /imageproxy/tmdb/t/p/… (the old path answers 400). The house runs the new one.
    legacy_imageproxy: bool = False
    # Overseerr's "Enable image caching" setting: off, its proxy answers every
    # poster 404 "Image caching is disabled." (the house's, 2026-11-26).
    image_caching: bool = True


class MockOverseerr:
    """A fake Overseerr, running on its own thread (the mock-Frigate pattern)."""

    def __init__(
        self,
        *,
        state: MockOverseerrState | None = None,
        api_key: str = DEFAULT_API_KEY,
    ) -> None:
        self.state = state or build_default_overseerr_state()
        self.api_key = api_key

        # Observability.
        self.requests: list[tuple[str, str]] = []
        self.media_requests: list[dict[str, Any]] = []
        # Headers of each fetch from the TMDB image host stand-in.
        self.tmdb_requests: list[dict[str, str]] = []

        # Fault injection.
        self.reject_key = False
        self.fail_all = False
        # Seconds each details lookup takes to answer — a slow Overseerr.
        self.detail_delay = 0.0
        self.oversized_poster = False
        # (mediaType, mediaId) pairs Overseerr already holds a request for.
        self.existing_requests: set[tuple[str, int]] = set()

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._runner: web.AppRunner | None = None
        self._ready = threading.Event()
        self._port = 0

    # --- lifecycle ---------------------------------------------------------

    def start(self) -> MockOverseerr:
        self._thread = threading.Thread(target=self._run, daemon=True, name="mock-overseerr")
        self._thread.start()
        if not self._ready.wait(timeout=10):
            raise RuntimeError("Mock Overseerr failed to start")
        return self

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._start_server())
        self._ready.set()
        self._loop.run_forever()

    async def _start_server(self) -> None:
        app = web.Application(middlewares=[self._middleware])
        app.add_routes(
            [
                web.get("/api/v1/status", self._status),
                web.get("/api/v1/search", self._search),
                web.post("/api/v1/request", self._request),
                web.get("/api/v1/request", self._request_list),
                web.get("/api/v1/media", self._media),
                web.get("/api/v1/movie/{tmdb_id}", self._movie_details),
                web.get("/api/v1/tv/{tmdb_id}", self._tv_details),
                web.get("/imageproxy/t/p/{size}/{name}", self._legacy_poster),
                web.get("/imageproxy/tmdb/t/p/{size}/{name}", self._current_poster),
                # TMDB's image host, served from here when a test points
                # client.TMDB_IMAGE_BASE at this mock
                web.get("/t/p/{size}/{name}", self._tmdb_poster),
            ]
        )
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self._port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001

    def stop(self) -> None:
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._runner.cleanup(), self._loop).result(timeout=10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)
        self._loop.close()
        self._loop = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    # --- middleware --------------------------------------------------------

    @web.middleware
    async def _middleware(self, request: web.Request, handler):
        self.requests.append((request.method, str(request.rel_url)))
        if self.fail_all:
            return web.json_response({"message": "Something went wrong"}, status=500)
        # The imageproxy is Overseerr's public image cache; the API needs a key.
        if str(request.rel_url).startswith("/api/") and (
            self.reject_key or request.headers.get("X-Api-Key") != self.api_key
        ):
            return web.json_response(
                {"message": "You do not have permission to access this endpoint"},
                status=403,
            )
        return await handler(request)

    # --- endpoints ---------------------------------------------------------

    async def _status(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "version": self.state.version,
                "commitTag": "local",
                "updateAvailable": False,
                "commitsBehind": 0,
                "restartRequired": False,
            }
        )

    async def _search(self, request: web.Request) -> web.Response:
        # The real server's validator refuses a query not percent-encoded
        # throughout: a space sent as "+", or a reserved character left bare.
        raw = request.rel_url.raw_query_string.split("query=", 1)[-1].split("&", 1)[0]
        if re.search(r"[+'!()*]", raw):
            return web.json_response(
                {"message": "Parameter 'query' must be url encoded. Its value may not "
                            "contain reserved characters."},
                status=400,
            )
        query = request.query.get("query", "").lower()
        results: list[dict[str, Any]] = []
        for needle, payloads in self.state.search.items():
            if needle in query:
                results.extend(payloads)
        return web.json_response(
            {
                "page": int(request.query.get("page", "1")),
                "totalPages": 1,
                "totalResults": len(results),
                "results": results,
            }
        )

    async def _request(self, request: web.Request) -> web.Response:
        body = await request.json()
        key = (body.get("mediaType"), body.get("mediaId"))
        if key in self.existing_requests:
            return web.json_response(
                {"message": "Request for this media already exists."}, status=409
            )
        self.existing_requests.add(key)
        self.media_requests.append(body)
        return web.json_response(
            {
                "id": len(self.media_requests),
                "status": 1,
                "media": _media_record(body.get("mediaId", 0), body.get("mediaType", ""), 2),
                "createdAt": "2026-07-28T15:00:00.000Z",
                "requestedBy": {"id": 1, "displayName": "Homeframe"},
            },
            status=201,
        )

    async def _request_list(self, request: web.Request) -> web.Response:
        # Overseerr validates the filter enum, as it does /media's.
        allowed = {"all", "approved", "available", "pending", "processing", "unavailable",
                   "failed", "deleted", "completed"}
        which = request.query.get("filter", "all")
        if which not in allowed:
            return web.json_response(
                {"message": "request.query.filter should be equal to one of the allowed values"},
                status=400,
            )
        take = int(request.query.get("take", "10"))
        records = self.state.request_lists.get(which, [])
        return web.json_response(
            {
                "pageInfo": {"pages": 1, "pageSize": take, "results": len(records), "page": 1},
                "results": records[:take],
            }
        )

    async def _media(self, request: web.Request) -> web.Response:
        # Live Overseerr 1.34 validates this enum and rejected our first guess
        # ("recentlyAdded") — the mock enforces it too so the regression cannot
        # quietly return.
        allowed = {"all", "available", "partial", "allavailable", "processing", "pending"}
        if request.query.get("filter") not in allowed:
            return web.json_response(
                {"message": "request.query.filter should be equal to one of the "
                            "allowed values: all, available, partial, allavailable, "
                            "processing, pending"},
                status=400,
            )
        take = int(request.query.get("take", "20"))
        return web.json_response(
            {
                "pageInfo": {"pages": 1, "pageSize": take, "results": len(
                    self.state.recently_added), "page": 1},
                "results": self.state.recently_added[:take],
            }
        )

    async def _movie_details(self, request: web.Request) -> web.Response:
        if self.detail_delay:
            await asyncio.sleep(self.detail_delay)
        tmdb_id = int(request.match_info["tmdb_id"])
        details = self.state.movie_details.get(tmdb_id)
        if details is None:
            return web.json_response({"message": "Not found"}, status=404)
        return web.json_response(details)

    async def _tv_details(self, request: web.Request) -> web.Response:
        if self.detail_delay:
            await asyncio.sleep(self.detail_delay)
        tmdb_id = int(request.match_info["tmdb_id"])
        details = self.state.tv_details.get(tmdb_id)
        if details is None:
            return web.json_response({"message": "Not found"}, status=404)
        return web.json_response(details)

    async def _tmdb_poster(self, request: web.Request) -> web.Response:
        self.tmdb_requests.append(dict(request.headers))
        return await self._poster(request)

    async def _legacy_poster(self, request: web.Request) -> web.Response:
        if not self.state.image_caching:
            return web.json_response({"message": "Image caching is disabled."}, status=404)
        if not self.state.legacy_imageproxy:
            return web.json_response({"message": "Bad request"}, status=400)
        return await self._poster(request)

    async def _current_poster(self, request: web.Request) -> web.Response:
        if not self.state.image_caching:
            return web.json_response({"message": "Image caching is disabled."}, status=404)
        if self.state.legacy_imageproxy:
            return web.json_response({"message": "Not found"}, status=404)
        return await self._poster(request)

    async def _poster(self, request: web.Request) -> web.Response:
        path = "/" + request.match_info["name"]
        if self.oversized_poster:
            return web.Response(
                body=b"\xff" * (5 * 1024 * 1024), content_type="image/jpeg"
            )
        if path not in self.state.posters:
            return web.json_response({"message": "Not found"}, status=404)
        return web.Response(body=TINY_JPEG, content_type="image/jpeg")


def request_record(request_id: int, tmdb_id: int, media_type: str, *, status: int,
                   media_status: int) -> dict:
    """One row of `GET /api/v1/request`: the request's status (1 pending approval,
    2 approved) and its media by tmdbId and status — no title."""
    return {
        "id": request_id,
        "status": status,
        "type": media_type,
        "is4k": False,
        "createdAt": "2026-10-28T15:00:00.000Z",
        "updatedAt": "2026-10-28T15:00:00.000Z",
        "media": _media_record(tmdb_id, media_type, media_status),
        "requestedBy": {"id": 1, "displayName": "Example Household"},
    }


@contextmanager
def mock_overseerr(**kwargs: Any) -> Iterator[MockOverseerr]:
    server = MockOverseerr(**kwargs).start()
    try:
        yield server
    finally:
        server.stop()


def build_default_overseerr_state() -> MockOverseerrState:
    """A small library shaped like the house's: one of everything the widget
    distinguishes — available, requested, partially available, unknown."""
    state = MockOverseerrState()

    dune = _movie(693134, "Dune: Part Two", "2024", "/dune2poster.jpg", 5)
    fall_guy = _movie(746036, "The Fall Guy", "2024", "/fallguyposter.jpg", 2)
    civil_war = _movie(929590, "Civil War", "2024", "/civilwarposter.jpg", None)
    from_tv = _tv(124364, "From", "2022", "/fromposter.jpg", 4)

    state.search = {
        "dune": [dune],
        "fall": [fall_guy],
        "civil": [civil_war],
        "from": [from_tv],
        # A person result, which must be dropped: you cannot request an actor.
        "ryan": [
            {"id": 30614, "mediaType": "person", "name": "Ryan Gosling",
             "profilePath": "/ryan.jpg", "knownFor": []},
            fall_guy,
        ],
    }

    state.recently_added = [
        _media_record(693134, "movie", 5),
        _media_record(124364, "tv", 4),
    ]
    state.movie_details = {
        693134: {
            "id": 693134,
            "title": "Dune: Part Two",
            "releaseDate": "2024-02-27",
            "posterPath": "/dune2poster.jpg",
            "overview": "The one about Dune: Part Two.",
            "mediaInfo": _media_record(693134, "movie", 5),
        },
    }
    state.tv_details = {
        124364: {
            "id": 124364,
            "name": "From",
            "firstAirDate": "2022-02-20",
            "posterPath": "/fromposter.jpg",
            "overview": "The series about From.",
            "mediaInfo": _media_record(124364, "tv", 4),
        },
    }
    state.posters = {"/dune2poster.jpg", "/fallguyposter.jpg", "/fromposter.jpg"}
    return state
