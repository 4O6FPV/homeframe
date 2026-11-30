"""Request tiles for the seasonal rows, and the TVs' Coming soon, from Overseerr/Seerr.

A season's suggested classics (model.py `suggest`) that aren't in Plex are
looked up in Overseerr (Seerr and Jellyseerr answer the same API) and offered
at the end of the season's row: a tile to request, or "Requested" / "Coming
soon" once somebody has. A title Overseerr says is available is in Plex under
another name, and is left to the Plex side of the row.

The connection is the media center's (overseerr/config.py: the address in the
JSON store, the API key in the secret store, Connections → Overseerr in the
admin); nothing here holds a second one. With it unset nothing is looked up
and the rows are exactly the Plex ones.

Everything is worked out on the seasons' round (service.py `tick`, every half
hour) and kept in memory, so a TV's config never waits on Overseerr: a title
is found by a search once a day, its status read on each round with
`/api/v1/movie/{id}`, and the open requests listed for Coming soon.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.overseerr.client import OverseerrClient, OverseerrError

log = get_logger(__name__)

# A title found is looked up again after a day; one not found, after an hour.
RESOLVE_AFTER = 24 * 3600
RETRY_AFTER = 3600
LOOKUP_CONCURRENCY = 4
COMING_SOON_LIMIT = 20
# Open requests read per round: more than are shown, as some turn out to be in
# Plex already. Their titles are looked up once and kept, so this costs a list.
REQUEST_SCAN = 50

REQUESTABLE, REQUESTED, COMING_SOON = "requestable", "requested", "coming_soon"
# Overseerr's media status: 1 known, nobody asked; 2 pending approval;
# 3 processing (approved, on its way); 4 partly and 5 fully available.
_STATE = {None: REQUESTABLE, 1: REQUESTABLE, 2: REQUESTED, 3: COMING_SOON}
AVAILABLE = "available"
# The media statuses that mean a request's title is in the library already: 5
# for anything; for a movie also 4, which Overseerr only means in part for a
# show (some of its seasons).
_IN_LIBRARY = (5,)
_IN_LIBRARY_MOVIE = (4, 5)
# Errors that mean Overseerr as a whole is out of reach: the round stops there
# (and keeps the last good answers) instead of noting every title as missing.
AWAY = ("unreachable", "invalid_key", "not_configured", "upstream")


def state_of(media_info: Any) -> str:
    """A title's tile state from its `mediaInfo` (absent: nobody has asked)."""
    status = media_info.get("status") if isinstance(media_info, dict) else None
    return _STATE.get(status, AVAILABLE)


def norm(title: str) -> str:
    """A title for comparing: "When Harry Met Sally..." is "when harry met sally"."""
    return " ".join(re.sub(r"[^\w]+", " ", (title or "").casefold()).split())


def _year(date: Any) -> int | None:
    text = str(date or "")
    return int(text[:4]) if len(text) >= 4 and text[:4].isdigit() else None


def _near(a: int | None, b: int | None) -> bool:
    """Years a release date may be off by (a festival year, a time zone)."""
    return a is None or b is None or abs(a - b) <= 1


def in_plex(title: str, year: int | None, items: list[dict[str, Any]]) -> bool:
    want = norm(title)
    return any(
        norm(i.get("title") or "") == want and _near(year, i.get("year"))
        for i in items
        if i.get("type") == "movie"
    )


def best_match(title: str, year: int | None, results: list[Any]) -> dict[str, Any] | None:
    """The search result (overseerr/client.py `public_result`) that is this title:
    the same title, and year when one is given.

    Never just the first result: a tile requests what it shows, and a wrong
    guess would request somebody's film by mistake.
    """
    want = norm(title)
    same = [
        r for r in results
        if isinstance(r, dict) and r.get("media_type") == "movie" and r.get("tmdb_id")
        and norm(r.get("title") or "") == want
    ]
    if year is not None:
        exact = [r for r in same if _year(r.get("year")) == year]
        near = [r for r in same if _near(year, _year(r.get("year")))]
        return (exact or near or [None])[0]
    return same[0] if same else None


def poster_path(poster: Any) -> str:
    """Where a TV loads a request tile's poster: relayed by the TVs' listener
    (tv_api.py) from Overseerr's image proxy — a TV never reaches TMDB."""
    text = str(poster or "")
    return f"/seerr/poster{text}" if text.startswith("/") else ""


class SeasonRequests:
    """The looked-up suggestions and open requests, refreshed on the seasons' round."""

    def __init__(self, client: OverseerrClient, configured: Callable[[], bool]) -> None:
        self.client = client
        self._configured = configured
        # (normalized title, year) -> (when, the movie or None when not found)
        self._found: dict[tuple[str, int | None], tuple[float, dict[str, Any] | None]] = {}
        # tmdb id -> its tile state, as of the last round (or a request since)
        self._state: dict[int, str] = {}
        # (media type, tmdb id) -> title, year, poster: titles don't change
        self._details: dict[tuple[str, int], dict[str, Any]] = {}
        self._coming: list[dict[str, Any]] = []
        self.version = 0
        self.error = ""
        self.checked_at = 0.0

    @property
    def configured(self) -> bool:
        try:
            return bool(self._configured())
        except Exception:  # noqa: BLE001 - an unreadable connection is no connection
            return False

    def public(self) -> dict[str, Any]:
        return {"configured": self.configured, "error": self.error,
                "checked_at": self.checked_at}

    # --- the round ----------------------------------------------------------------

    async def refresh(self, wanted: list[dict[str, Any]], plex: list[dict[str, Any]]) -> bool:
        """Look up the suggested titles not in Plex and the open requests. True if
        anything a TV shows changed. A failed round keeps the last good answers."""
        if not self.configured:
            changed = bool(self._state or self._coming)
            self._state, self._coming = {}, []
            if changed:
                self.version += 1
            return changed
        before = (dict(self._state), list(self._coming))
        semaphore = asyncio.Semaphore(LOOKUP_CONCURRENCY)
        missing = [w for w in wanted if not in_plex(w["title"], w.get("year"), plex)]
        try:
            found = await asyncio.gather(*(self._resolve(semaphore, w) for w in missing))
            ids = sorted({m["id"] for m in found if m})
            states = await asyncio.gather(*(self._status(semaphore, i) for i in ids))
            coming = await self._open_requests(semaphore, plex)
        except OverseerrError as exc:
            self.error = str(exc)
            log.warning("seasons_requests_failed", error=self.error, code=exc.code)
            return False
        self._state = {i: s for i, s in zip(ids, states, strict=True) if s}
        self._coming = coming
        self.error = ""
        self.checked_at = time.time()
        changed = before != (self._state, self._coming)
        if changed:
            self.version += 1
        return changed

    async def _resolve(
        self, semaphore: asyncio.Semaphore, want: dict[str, Any]
    ) -> dict[str, Any] | None:
        key = (norm(want["title"]), want.get("year"))
        cached = self._found.get(key)
        if cached is not None:
            at, movie = cached
            if time.time() - at < (RESOLVE_AFTER if movie else RETRY_AFTER):
                return movie
        async with semaphore:
            try:
                results = (await self.client.search(want["title"]))["results"]
            except OverseerrError as exc:
                if exc.code in AWAY:
                    raise
                # One search Overseerr refused: tried again within the hour.
                log.warning("seasons_suggestion_search_failed", title=want["title"],
                            error=str(exc))
                results = []
        match = best_match(want["title"], want.get("year"), results)
        movie = None
        if match is not None:
            movie = {
                "id": int(match["tmdb_id"]),
                "title": str(match.get("title") or want["title"]),
                "year": _year(match.get("year")),
                "poster": poster_path(match.get("poster")),
            }
            self._details[("movie", movie["id"])] = movie
        else:
            log.info("seasons_suggestion_not_found", title=want["title"], year=want.get("year"))
        self._found[key] = (time.time(), movie)
        return movie

    async def _status(self, semaphore: asyncio.Semaphore, tmdb_id: int) -> str:
        async with semaphore:
            try:
                details = await self.client.details("movie", tmdb_id)
            except OverseerrError as exc:
                if exc.code in AWAY:
                    raise
                # One title Overseerr can't answer for: keep what it was.
                return self._state.get(tmdb_id, "")
        return state_of(details.get("mediaInfo"))

    async def _open_requests(
        self, semaphore: asyncio.Semaphore, plex: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Titles requested and not yet in Plex, newest first: approved ones are on
        their way ("Coming soon"), the rest wait for approval ("Requested").

        Overseerr's own status is not enough: it lags a library scan, misses a
        film added to Plex by hand, and a request's record keeps the status it
        had. So a movie is dropped when Plex has it, by the same title test the
        request tiles use. A show in Plex is not: its open request is for a
        season still on the way (status 4, partly available, is exactly that).
        """
        out: dict[tuple[str, int], dict[str, Any]] = {}
        for which, state in (("processing", COMING_SOON), ("pending", REQUESTED)):
            for record in await self.client.requests(which, take=REQUEST_SCAN):
                media = record.get("media") if isinstance(record.get("media"), dict) else {}
                kind = media.get("mediaType") or record.get("type")
                tmdb_id = media.get("tmdbId")
                if kind not in ("movie", "tv") or not tmdb_id:
                    continue
                if media.get("status") in (_IN_LIBRARY_MOVIE if kind == "movie" else _IN_LIBRARY):
                    continue
                out.setdefault((kind, int(tmdb_id)), {"state": state})
        keys = list(out)
        found = await asyncio.gather(*(self._detail(semaphore, k, i) for k, i in keys))
        coming = [
            {"rating_key": "", "title": d["title"], "year": d["year"],
             "type": "movie" if kind == "movie" else "show", "poster": d["poster"],
             "tmdb_id": tmdb_id, "request": out[(kind, tmdb_id)]["state"]}
            for (kind, tmdb_id), d in zip(keys, found, strict=True)
            if d is not None and not (kind == "movie" and in_plex(d["title"], d["year"], plex))
        ]
        return coming[:COMING_SOON_LIMIT]

    async def _detail(
        self, semaphore: asyncio.Semaphore, kind: str, tmdb_id: int
    ) -> dict[str, Any] | None:
        cached = self._details.get((kind, tmdb_id))
        if cached is not None:
            return cached
        async with semaphore:
            try:
                body = await self.client.details(kind, tmdb_id)
            except OverseerrError as exc:
                if exc.code in AWAY:
                    raise
                log.warning("seasons_request_details_failed", tmdb_id=tmdb_id, error=str(exc))
                return None
        detail = {
            "id": tmdb_id,
            "title": str(body.get("title") or body.get("name") or ""),
            "year": _year(body.get("releaseDate") or body.get("firstAirDate")),
            "poster": poster_path(body.get("posterPath")),
        }
        self._details[(kind, tmdb_id)] = detail
        return detail

    # --- what the TVs are sent ---------------------------------------------------

    def tiles(self, season: dict[str, Any], plex: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The season's request tiles, in its list's order: suggested titles not in
        Plex that Overseerr found and that aren't available already."""
        if not self.configured:
            return []
        out: list[dict[str, Any]] = []
        for want in season.get("suggest") or []:
            if in_plex(want["title"], want.get("year"), plex):
                continue
            cached = self._found.get((norm(want["title"]), want.get("year")))
            movie = cached[1] if cached else None
            state = self._state.get(movie["id"], "") if movie else ""
            if not movie or state not in (REQUESTABLE, REQUESTED, COMING_SOON):
                continue
            if in_plex(movie["title"], movie["year"], plex) or any(
                t["tmdb_id"] == movie["id"] for t in out
            ):
                continue
            out.append({"rating_key": "", "title": movie["title"], "year": movie["year"],
                        "type": "movie", "poster": movie["poster"], "tmdb_id": movie["id"],
                        "request": state})
        return out

    def plex_keys(self, season: dict[str, Any], plex: list[dict[str, Any]]) -> list[str]:
        """The Plex movies that are this season's suggested titles: in its row as
        Plex titles (matching.py `suggested`), only while Overseerr is set up."""
        if not self.configured:
            return []
        wanted = [(norm(w["title"]), w.get("year")) for w in season.get("suggest") or []]
        return [
            str(i["rating_key"]) for i in plex
            if i.get("type") == "movie" and any(
                norm(i.get("title") or "") == t and _near(y, i.get("year")) for t, y in wanted
            )
        ]

    def suggestion_states(
        self, season: dict[str, Any], plex: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Each suggested title and where it stands, for the admin's season editor."""
        out = []
        for want in season.get("suggest") or []:
            if in_plex(want["title"], want.get("year"), plex):
                state = "in_plex"
            elif not self.configured:
                state = "no_requests"
            else:
                cached = self._found.get((norm(want["title"]), want.get("year")))
                movie = cached[1] if cached else None
                if cached is None:
                    state = "not_checked"
                elif movie is None:
                    state = "not_found"
                else:
                    state = self._state.get(movie["id"], "") or "not_checked"
            out.append({"title": want["title"], "year": want.get("year"), "state": state})
        return out

    def coming_soon(self) -> list[dict[str, Any]]:
        return list(self._coming) if self.configured else []

    def offered(self, tmdb_id: int) -> str:
        """A movie's state if it is one the TVs were offered, else ""."""
        return self._state.get(tmdb_id, "") if self.configured else ""

    async def request(self, tmdb_id: int) -> str:
        """Request a movie a TV was offered. Its state after: "requested", or what
        it already was. Raises OverseerrError when Overseerr refused or is away."""
        state = self.offered(tmdb_id)
        if state != REQUESTABLE:
            return state
        try:
            await self.client.request_media("movie", tmdb_id)
        except OverseerrError as exc:
            if exc.code != "duplicate":
                raise
        self._state[tmdb_id] = REQUESTED
        self.version += 1
        return REQUESTED

    async def poster(self, name: str) -> tuple[bytes, str]:
        return await self.client.poster("/" + name)
