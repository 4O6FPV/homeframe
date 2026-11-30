"""The seasons' store, the cached library, and the rows the TVs are sent.

The seasons and Plex's address are ordinary config in the JSON store; the Plex
token lives only in the encrypted secret store and never crosses the API (the
admin is told `has_token`). The library is scanned once a day, and again when a
season starts, and kept on disk so a restart doesn't rescan; a TV's config asks
for `rows()`, which is worked out once a day (or after an edit or a scan) and
then answered from memory.

With Overseerr/Seerr connected (requests.py), a season's row also ends with
tiles for its suggested classics that aren't in Plex, and the TVs that want it
get Coming soon: both looked up on the same round, never on a TV's request.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.seasons import calendar, matching
from homeframe.seasons.model import builtin, check_seasons
from homeframe.seasons.plex import PlexError, PlexLibrary
from homeframe.seasons.requests import REQUESTABLE, SeasonRequests
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

RECORD_ID = "seasons"
PLEX_TOKEN = "plex.token"  # noqa: S105 - key name, not a credential
RESCAN_AFTER = 20 * 3600
TICK_SECONDS = 30 * 60
SEARCH_LIMIT = 20
ROWS_SOURCES = ("auto", "homeframe", "publisher")


def today() -> date:
    return datetime.now().astimezone().date()


class SeasonStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets
        self.version = 0

    def _record(self) -> dict[str, Any]:
        try:
            return self._col.get(RECORD_ID)
        except RecordNotFound:
            return {"id": RECORD_ID}

    def _put(self, **changes: Any) -> None:
        self._col.put(RECORD_ID, {**self._record(), "id": RECORD_ID, **changes})
        self.version += 1

    def seasons(self) -> list[dict[str, Any]]:
        """The household's seasons; the built-ins until it edits them. A built-in
        season added in a later release joins an edited list (off seasons stay off)."""
        stored = self._record().get("seasons")
        offered = builtin(self.region())
        if not isinstance(stored, list):
            return offered
        try:
            out = check_seasons(stored)
        except ValueError:
            log.warning("seasons_record_unreadable_using_builtin")
            return offered
        have = {s["id"] for s in out}
        return out + [s for s in offered if s["id"] not in have]

    def region(self) -> str:
        """Where the house is, for which built-in seasons it is offered: its own choice
        (`save_region`), else Home Assistant's country, else "" (every season)."""
        chosen = str(self._record().get("region") or "").strip().upper()
        if chosen:
            return chosen
        from homeframe.core import timezone

        return timezone.ha_country()

    def save_region(self, region: str) -> str:
        region = (region or "").strip().upper()
        if region and not (len(region) == 2 and region.isalpha()):
            raise ValueError("A region is a two-letter country code, like US or GB")
        self._put(region=region)
        return self.region()

    def save_seasons(self, raw: Any) -> list[dict[str, Any]]:
        seasons = check_seasons(raw)
        self._put(seasons=seasons)
        return self.seasons()

    def plex_url(self) -> str:
        return str(self._record().get("plex_url") or "")

    def plex_token(self) -> str:
        return self._secrets.get(PLEX_TOKEN) or ""

    def save_plex(self, base_url: str, *, token: str | None = None) -> None:
        """`token=None` keeps the stored one; "" removes it."""
        if token == "":
            self._secrets.delete(PLEX_TOKEN)
        elif token:
            self._secrets.set(PLEX_TOKEN, token)
        self._put(plex_url=base_url.strip().rstrip("/"))

    def rows_source(self) -> str:
        """Who fills the TVs' Plex rows (rows_source.py): "auto" (Homeframe, unless a
        publisher is sending them), "homeframe" or "publisher"."""
        chosen = str(self._record().get("plex_rows_source") or "auto")
        return chosen if chosen in ROWS_SOURCES else "auto"

    def save_rows_source(self, source: str) -> str:
        if source not in ROWS_SOURCES:
            raise ValueError("auto, homeframe or publisher")
        self._put(plex_rows_source=source)
        return self.rows_source()

    def plex_public(self) -> dict[str, Any]:
        return {"base_url": self.plex_url(), "has_token": bool(self.plex_token()),
                "configured": bool(self.plex_url() and self.plex_token())}


def _poster(rating_key: str) -> str:
    """Where a TV loads a seasonal poster: the TVs' listener (tv_api.py), its
    token added by the app."""
    return f"/plex/poster/{rating_key}"


class SeasonalRows:
    def __init__(self, store: SeasonStore, cache_dir: Path, library: PlexLibrary | None = None,
                 clock: Callable[[], date] = today, requests: SeasonRequests | None = None) -> None:
        self.store = store
        self.library = library or PlexLibrary(store.plex_url, store.plex_token)
        # Overseerr/Seerr's request tiles and Coming soon; None: the Plex rows only.
        self.requests = requests
        self._cache = cache_dir / "plex-library.json"
        self._posters = cache_dir / "plex-posters"
        self._clock = clock
        self._lock = asyncio.Lock()
        self._items: list[dict[str, Any]] = []
        self._by_key: dict[str, dict[str, Any]] = {}
        self.scanned_at = 0.0
        self.error = ""
        self._scan_active: list[str] = []
        self._memo: tuple[Any, list[dict[str, Any]]] | None = None
        self._sent: Any = None
        self._load()

    def day(self) -> date:
        return self._clock()

    # --- the cached library ---------------------------------------------------

    def _load(self) -> None:
        try:
            body = json.loads(self._cache.read_text())
        except (OSError, ValueError):
            return
        self._set_items(body.get("items") or [])
        self.scanned_at = float(body.get("scanned_at") or 0)
        self._scan_active = list(body.get("active") or [])

    def _set_items(self, items: list[dict[str, Any]]) -> None:
        self._items = [i for i in items if isinstance(i, dict) and i.get("rating_key")]
        self._by_key = {str(i["rating_key"]): i for i in self._items}

    def library_public(self) -> dict[str, Any]:
        return {
            "scanned_at": self.scanned_at,
            "items": len(self._items),
            "movies": sum(1 for i in self._items if i.get("type") == "movie"),
            "error": self.error,
        }

    def active_ids(self, day: date | None = None) -> list[str]:
        day = day or self._clock()
        return [
            s["id"]
            for s in self.store.seasons()
            if s["enabled"] and calendar.is_active(s["window"], day)
        ]

    async def refresh(self) -> dict[str, Any]:
        """Read the library again. A failed scan keeps the last good one."""
        async with self._lock:
            seasons = [s for s in self.store.seasons() if s["enabled"]]
            try:
                items = await self.library.scan(
                    collections=sorted({w for s in seasons for w in s["collections"]}),
                    labels=sorted({w for s in seasons for w in s["labels"]}),
                )
            except PlexError as exc:
                self.error = str(exc)
                log.warning("seasons_library_scan_failed", error=self.error, code=exc.code)
                return {**self.library_public(), "ok": False}
            self._set_items(items)
            self.scanned_at = time.time()
            self.error = ""
            self._scan_active = self.active_ids()
            self._memo = None
            self._cache.parent.mkdir(parents=True, exist_ok=True)
            partial = self._cache.with_suffix(".part")
            partial.write_text(
                json.dumps(
                    {
                        "scanned_at": self.scanned_at,
                        "active": self._scan_active,
                        "items": self._items,
                    }
                )
            )
            os.replace(partial, self._cache)
            return {**self.library_public(), "ok": True}

    def search(self, query: str) -> list[dict[str, Any]]:
        """Titles in the cached library for the admin's pin/exclude picker."""
        q = query.strip().casefold()
        if not q:
            return []
        hits = [i for i in self._items if q in (i.get("title") or "").casefold()]
        hits.sort(
            key=lambda i: (
                not (i.get("title") or "").casefold().startswith(q),
                i.get("title") or "",
            )
        )
        return [
            {
                "rating_key": i["rating_key"],
                "title": i.get("title") or "",
                "year": i.get("year"),
                "type": i.get("type"),
            }
            for i in hits[:SEARCH_LIMIT]
        ]

    # --- rows -----------------------------------------------------------------

    def _with_suggested(self, season: dict[str, Any]) -> dict[str, Any]:
        """The season as matching.py sees it: its suggested titles in Plex join it."""
        if self.requests is None:
            return season
        keys = self.requests.plex_keys(season, self._items)
        return {**season, "suggested_keys": keys} if keys else season

    def _tiles(self, season: dict[str, Any]) -> list[dict[str, Any]]:
        return self.requests.tiles(season, self._items) if self.requests is not None else []

    def _requests_version(self) -> Any:
        if self.requests is None:
            return None
        return (self.requests.configured, self.requests.version)

    def rows(self, day: date | None = None) -> list[dict[str, Any]]:
        """The rows the TVs show today: each active season with enough titles, in list order.

        A season's request tiles follow its Plex titles. One with a title to
        request shows even with too few Plex titles for a row of their own (they
        fill it out); one with nothing to request and too few Plex titles, as
        before, shows nothing.
        """
        day = day or self._clock()
        key = (day, self.store.version, self.scanned_at, self._requests_version())
        if self._memo is not None and self._memo[0] == key:
            return self._memo[1]
        out = []
        for season in map(self._with_suggested, self.store.seasons()):
            if not season["enabled"] or not calendar.is_active(season["window"], day):
                continue
            picked = matching.row(season, self._items, day)
            tiles = self._tiles(season)
            if not picked and any(t["request"] == REQUESTABLE for t in tiles):
                found, _curated = matching.chosen(season, self._items)
                picked = matching.order(season["id"], found, day)[: matching.ROW_LIMIT]
            elif not picked:
                tiles = []
            if picked or tiles:
                out.append({"id": season["id"], "title": season["title"], "items": [
                    {"rating_key": m.item["rating_key"], "title": m.item.get("title") or "",
                     "year": m.item.get("year"), "type": m.item.get("type") or "movie",
                     "poster": _poster(m.item["rating_key"]) if m.item.get("thumb") else ""}
                    for m in picked
                ] + tiles})
        self._memo = (key, out)
        return out

    def coming_soon(self) -> list[dict[str, Any]]:
        """Titles requested in Overseerr and not in Plex yet, for the TVs that show them."""
        return self.requests.coming_soon() if self.requests is not None else []

    def _wanted(self) -> list[dict[str, Any]]:
        """The suggested titles of the seasons on today, once each."""
        out: dict[tuple[str, Any], dict[str, Any]] = {}
        active = set(self.active_ids())
        for season in self.store.seasons():
            if season["id"] in active:
                for want in season.get("suggest") or []:
                    out.setdefault((want["title"].casefold(), want.get("year")), want)
        return list(out.values())

    async def refresh_requests(self) -> bool:
        """Look up today's suggested titles and the open requests. True if what the
        TVs show changed."""
        if self.requests is None:
            return False
        return await self.requests.refresh(self._wanted(), self._items)

    async def request(self, tmdb_id: int) -> str:
        """A TV's request for a tile it was offered (requests.py `request`)."""
        if self.requests is None:
            return ""
        return await self.requests.request(tmdb_id)

    def preview(self, day: date | None = None) -> list[dict[str, Any]]:
        """Each season on `day`, for the admin: is it on, what matched and why, and
        what the row shows (nothing, when too few matched)."""
        day = day or self._clock()
        out = []
        for season in map(self._with_suggested, self.store.seasons()):
            start, end = calendar.upcoming(season["window"], day)
            active = season["enabled"] and calendar.is_active(season["window"], day)
            found, curated_only = matching.chosen(season, self._items)
            enough = len(found) >= season["min_count"]
            ordered = matching.order(season["id"], found, day)
            out.append(
                {
                    "id": season["id"],
                    "name": season["name"],
                    "title": season["title"],
                    "enabled": season["enabled"],
                    "active": active,
                    "starts": start.isoformat(),
                    "ends": end.isoformat(),
                    "matched": len(found),
                    "curated_only": curated_only,
                    "min_count": season["min_count"],
                    "shown": active and (enough or any(
                        t["request"] == REQUESTABLE for t in self._tiles(season)
                    )),
                    "items": [
                        {
                            "rating_key": m.item["rating_key"],
                            "title": m.item.get("title") or "",
                            "year": m.item.get("year"),
                            "type": m.item.get("type"),
                            "watched": bool(m.item.get("watched")),
                            "why": m.why,
                            "match": matching.KIND[m.tier],
                        }
                        for m in ordered[: matching.ROW_LIMIT]
                    ],
                    # Each suggested title: in Plex, to request, requested, not found...
                    "suggested": self.requests.suggestion_states(season, self._items)
                    if self.requests is not None else [],
                }
            )
        return out

    # --- posters --------------------------------------------------------------

    async def poster(self, rating_key: str) -> Path | None:
        """A title's poster on disk, fetched from Plex the first time it is asked for."""
        item = self._by_key.get(rating_key)
        if item is None or not item.get("thumb") or not rating_key.isdigit():
            return None
        path = self._posters / f"{rating_key}.jpg"
        if path.exists():
            return path
        try:
            body, _type = await self.library.poster(item["thumb"])
        except PlexError as exc:
            log.warning("seasons_poster_failed", rating_key=rating_key, error=str(exc))
            return None
        self._posters.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        partial.write_bytes(body)
        os.replace(partial, path)
        return path

    # --- the daily round ------------------------------------------------------

    def _stale(self) -> bool:
        if not self.store.plex_public()["configured"]:
            return False
        return (time.time() - self.scanned_at > RESCAN_AFTER
                or sorted(self.active_ids()) != sorted(self._scan_active))

    def _signature(self) -> str:
        return json.dumps({"rows": self.rows(), "coming_soon": self.coming_soon()}, sort_keys=True)

    async def tick(self, push: Callable[[], Awaitable[None]]) -> bool:
        """Rescan when the library is a day old or a season has started or ended,
        and send the TVs their config when the rows changed. True if it sent."""
        if self._stale():
            await self.refresh()
        await self.refresh_requests()
        sig = self._signature()
        if self._sent is None:
            self._sent = sig  # the TVs got these with their config on connecting
            return False
        if sig == self._sent:
            return False
        self._sent = sig
        await push()
        return True

    async def changed(self, push: Callable[[], Awaitable[None]]) -> None:
        """After an edit or a scan from the admin: the TVs get the new rows now."""
        self._sent = self._signature()
        await push()

    async def loop(self, push: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await self.tick(push)
            except Exception:  # noqa: BLE001 - tomorrow's round tries again
                log.exception("seasons_tick_failed")
            await asyncio.sleep(TICK_SECONDS)

