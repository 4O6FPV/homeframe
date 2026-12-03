"""A Seerr (Overseerr/Jellyseerr) stand-in behind `httpx.MockTransport`.

For the TVs' search and the voice requests (overseerr/requesting.py): the real
`OverseerrClient` runs unchanged and its HTTP calls are answered here, in
process, in the shapes Seerr sends (camelCase TMDB fields, `mediaInfo` with the
1-5 status enum). Nothing is ever sent anywhere: a request is recorded in
`requested`, never made.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from homeframe.overseerr.client import OverseerrClient

BASE_URL = "http://seerr.test:5055"
API_KEY = "not-a-real-seerr-key"


def movie(tmdb_id: int, title: str, year: int, *, status: int | None = None,
          popularity: float = 10.0, genres: tuple[int, ...] = (18,),
          rating_key: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": tmdb_id, "mediaType": "movie", "title": title, "originalTitle": title,
        "releaseDate": f"{year}-03-01", "popularity": popularity, "genreIds": list(genres),
        "posterPath": f"/m{tmdb_id}.jpg", "overview": f"About {title}.",
    }
    if status is not None:
        item["mediaInfo"] = {"tmdbId": tmdb_id, "status": status,
                             **({"ratingKey": rating_key} if rating_key else {})}
    return item


def show(tmdb_id: int, name: str, year: int, *, status: int | None = None,
         popularity: float = 10.0, genres: tuple[int, ...] = (18,)) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": tmdb_id, "mediaType": "tv", "name": name, "originalName": name,
        "firstAirDate": f"{year}-01-10", "popularity": popularity, "genreIds": list(genres),
        "posterPath": f"/t{tmdb_id}.jpg", "overview": f"About {name}.",
    }
    if status is not None:
        item["mediaInfo"] = {"tmdbId": tmdb_id, "status": status}
    return item


def person(name: str, known_for: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": 9000 + len(name), "mediaType": "person", "name": name,
            "knownFor": known_for, "popularity": 50.0}


def show_details(base: dict[str, Any], seasons: dict[int, int | None],
                 episodes: dict[int, int] | None = None) -> dict[str, Any]:
    """A show's `/api/v1/tv/{id}`: its seasons, each with a status (None: nobody asked)."""
    episodes = episodes or {}
    body = {k: v for k, v in base.items() if k != "mediaType"}
    body["seasons"] = [{"seasonNumber": 0, "name": "Specials", "episodeCount": 3}] + [
        {"seasonNumber": n, "name": f"Season {n}", "episodeCount": episodes.get(n, 8)}
        for n in sorted(seasons)
    ]
    known = [{"seasonNumber": n, "status": s} for n, s in seasons.items() if s is not None]
    if known or base.get("mediaInfo"):
        body["mediaInfo"] = {**(base.get("mediaInfo") or {"tmdbId": base["id"], "status": 4}),
                             "seasons": known}
    return body


@dataclass
class FakeSeerr:
    #: query (lowercased, exactly) -> results
    searches: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    details: dict[tuple[str, int], dict[str, Any]] = field(default_factory=dict)
    #: The request bodies POSTed: recorded, never sent anywhere.
    requested: list[dict[str, Any]] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    down: bool = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        assert request.headers.get("X-Api-Key") == API_KEY
        url = urlsplit(str(request.url))
        path = url.path
        if request.method == "GET" and path == "/api/v1/search":
            query = unquote(parse_qs(url.query, keep_blank_values=True)["query"][0]).lower()
            self.queries.append(query)
            results = self.searches.get(query, [])
            return httpx.Response(200, json={"page": 1, "totalPages": 1,
                                             "totalResults": len(results), "results": results})
        if request.method == "GET" and path.startswith(("/api/v1/movie/", "/api/v1/tv/")):
            kind, _, ident = path.removeprefix("/api/v1/").partition("/")
            found = self.details.get((kind, int(ident)))
            if found is None:
                return httpx.Response(404, json={"message": "Not found"})
            return httpx.Response(200, json=found)
        if request.method == "POST" and path == "/api/v1/request":
            body = json.loads(request.content)
            key = (body.get("mediaType"), body.get("mediaId"))
            if any((r.get("mediaType"), r.get("mediaId")) == key for r in self.requested):
                return httpx.Response(409, json={"message": "Request already exists."})
            self.requested.append(body)
            return httpx.Response(201, json={"id": len(self.requested), "status": 1})
        return httpx.Response(404, json={"message": f"no route {path}"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


class StubConfig:
    """The connection as OverseerrClient reads it."""

    def __init__(self, configured: bool = True) -> None:
        self.configured = configured

    def get(self) -> Any:
        if not self.configured:
            return None
        return type("Connection", (), {"base_url": BASE_URL, "verified": True})()

    def get_api_key(self) -> str | None:
        return API_KEY if self.configured else None

    @property
    def is_configured(self) -> bool:
        return self.configured


def client_for(fake: FakeSeerr, config: StubConfig | None = None) -> OverseerrClient:
    config = config or StubConfig()
    return OverseerrClient(config, transport=fake.transport)  # type: ignore[arg-type]
