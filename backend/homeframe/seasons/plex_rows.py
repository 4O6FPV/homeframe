"""The TVs' Plex rows, built here from the Plex server set in Seasons.

A house used to need a publisher of its own (a Home Assistant app reading Plex)
to fill the TVs' New / Continue / This week / Watchlist / Leaving soon rows and
the Plex part of their search (feeds.py). This builds the same feeds from the
Plex server Homeframe already reads for the seasonal rows, in the same shape
the publisher sent, so the TVs and the artwork proxy are unchanged:

    rows       {continue, watchlist, downloads, this_week, leaving, updated}
    new        {rating key: details} for the New in Plex row's preview
    search-<id> {query, results}

and New in Plex's own list (`new_items`), which the TVs read from a Home
Assistant entity (rows_source.py puts it there).

Each list mirrors the publisher's rules: Continue is Plex's On Deck; This week is
everything added in the last 7 days, one entry per show; Leaving soon is the
members of any collection with "leaving" in its name; the watchlist is the
token's plex.tv account watchlist matched to the library; New is unwatched
movies added in the last 45 days and the next episode of recently added shows.
A show plays its next episode: Plex's On Deck, else the first unwatched one
outside the specials.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from homeframe.core.logging import get_logger
from homeframe.seasons.plex import PlexError, PlexLibrary

log = get_logger(__name__)

CONTINUE_MAX = 20
WEEK_DAYS = 7
WEEK_MAX = 30
RECENT_SCAN = 300
LEAVING_MAX = 30
WATCHLIST_MAX = 30
NEW_DAYS = 45
NEW_MOVIES_PER_SECTION = 15
NEW_EPISODES_SCAN = 60
NEW_SHOWS_PER_SECTION = 12
NEW_MAX = 20
SEARCH_LIMIT = 20
SUMMARY_MAX = 420

Node = dict[str, Any]


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _key(node: Node) -> int | None:
    return _int(node.get("ratingKey"))


def _year(node: Node) -> int | None:
    return _int(node.get("year"))


def _when(node: Node, field: str) -> float | None:
    value = _int(node.get(field))
    return float(value) if value else None


def _played(node: Node) -> bool:
    return bool(_int(node.get("viewCount")))


def _metadata(container: dict[str, Any]) -> list[Node]:
    return [n for n in container.get("Metadata") or [] if isinstance(n, dict)]


def on_deck(show: Node) -> Node | None:
    """Plex's On Deck episode in a show's metadata (`includeOnDeck=1`). Plex's JSON
    gives it as one object, not a list."""
    deck = show.get("OnDeck")
    found = deck.get("Metadata") if isinstance(deck, dict) else None
    if isinstance(found, list):
        found = found[0] if found else None
    return found if isinstance(found, dict) and found.get("ratingKey") else None


def progress(node: Node) -> dict[str, Any]:
    """How far into a title, for the poster's bar: none when it is not started."""
    off, dur = _int(node.get("viewOffset")) or 0, _int(node.get("duration")) or 0
    if not off or not dur:
        return {}
    return {"progress": round(off / dur, 3), "left_min": max(1, round((dur - off) / 60000))}


def poster(node: Node) -> str:
    return f"/plex/image/{node.get('ratingKey')}/poster" if node.get("thumb") else ""


def art(node: Node) -> str:
    return f"/plex/image/{node.get('ratingKey')}/art" if node.get("art") else ""


def card(item: Node, show: Node | None = None) -> dict[str, Any]:
    """One poster for the TV: what to play (an episode for a show) and how far in."""
    src = show or item
    out: dict[str, Any] = {
        "rating_key": _key(item),
        "title": src.get("title"),
        "year": _year(src),
        "type": "episode" if show else (item.get("type") or "movie"),
        "poster": poster(src),
        **progress(item),
    }
    if show is not None:
        out.update(
            episode=f"S{_int(item.get('parentIndex'))}E{_int(item.get('index'))}",
            episode_title=item.get("title"),
            show_rating_key=_key(show),
        )
    return out


def ratings(node: Node) -> list[dict[str, Any]]:
    """The critics' and audience's scores Plex has, as the TV's preview badges them."""
    out = []
    for value, image in (
        (node.get("rating"), node.get("ratingImage") or ""),
        (node.get("audienceRating"), node.get("audienceRatingImage") or ""),
    ):
        try:
            value = float(value) if value is not None else 0.0
        except (TypeError, ValueError):
            continue
        if not value:
            continue
        if image.startswith("rottentomatoes://"):
            kind = "tomatoes" if "ripe" in image or "rotten" in image.split(".")[-1] else "audience"
            if "upright" in image or "spilled" in image:
                kind = "audience"
            out.append({"source": kind, "value": f"{round(value * 10)}%", "good": value >= 6})
        elif image.startswith("imdb://"):
            out.append({"source": "imdb", "value": f"{value:.1f}", "good": value >= 7})
        elif image.startswith("themoviedb://"):
            out.append({"source": "tmdb", "value": f"{round(value * 10)}%", "good": value >= 7})
    return out


def trailer(extras: list[Node]) -> dict[str, Any] | None:
    """Plex's own trailer (an extra), so the TV can play it in Plex."""
    for x in extras:
        if x.get("subtype") == "trailer" or _int(x.get("extraType")) == 1:
            return {"key": x.get("key"), "rating_key": str(x.get("ratingKey") or ""),
                    "guid": x.get("guid") or "", "title": x.get("title")}
    return None


def details(item: Node, show: Node | None, extras: list[Node]) -> dict[str, Any]:
    """Everything the TV's preview needs for one title of New in Plex."""
    src = show or item
    # An episode's own summary, else its show's.
    summary = item.get("summary") if show is not None else None
    summary = summary or src.get("summary")
    return {
        "rating_key": _key(item),
        "type": "episode" if show is not None else "movie",
        "title": src.get("title"),
        "year": _year(src),
        "art": art(src),
        "summary": (summary or "")[:SUMMARY_MAX],
        "tagline": src.get("tagline") or "",
        "content_rating": src.get("contentRating") or "",
        "minutes": round((_int(item.get("duration")) or 0) / 60000) or None,
        "genres": [str(g.get("tag")) for g in src.get("Genre") or [] if isinstance(g, dict)][:3],
        "studio": src.get("studio") or src.get("network") or "",
        "ratings": ratings(src),
        "episode": f"S{_int(item.get('parentIndex'))}E{_int(item.get('index'))}"
        if show is not None else "",
        "episode_title": item.get("title") if show is not None else "",
        "seasons": _int(show.get("childCount")) if show is not None else None,
        "trailer": trailer(extras),
    }


def downloads_from(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What Overseerr says is downloading, from its request records."""
    out = []
    for r in requests:
        media = r.get("media") if isinstance(r.get("media"), dict) else {}
        for ds in media.get("downloadStatus") or []:
            if not isinstance(ds, dict):
                continue
            size, left = ds.get("size") or 0, ds.get("sizeLeft") or 0
            out.append({
                "title": ds.get("title") or "",
                "progress": round(1 - left / size, 3) if size else 0,
                "eta": ds.get("estimatedCompletionTime") or "",
                "status": ds.get("status") or "",
            })
    return out


SERVER_GONE = ("unreachable", "invalid_token", "not_configured")


def _only_this_one(exc: PlexError) -> None:
    """One title Plex cannot give (gone since the listing, a 404 or 500) is left out;
    Plex itself away fails the round."""
    if exc.code in SERVER_GONE:
        raise exc


class _Read:
    """One build's reads on one client, each show read once."""

    def __init__(self, library: PlexLibrary, client: httpx.AsyncClient) -> None:
        self.library = library
        self.client = client
        self._shows: dict[str, Node | None] = {}
        self._leaves: dict[str, list[Node]] = {}

    async def get(self, path: str, **params: Any) -> dict[str, Any]:
        return await self.library.get(self.client, path, **params)

    async def show(self, rating_key: Any) -> Node | None:
        """A show's full metadata, with Plex's On Deck episode for it (`OnDeck`)."""
        key = str(rating_key or "")
        if not key:
            return None
        if key not in self._shows:
            try:
                found = _metadata(await self.get(f"/library/metadata/{key}", includeOnDeck=1))
            except PlexError as exc:
                _only_this_one(exc)
                found = []
            self._shows[key] = found[0] if found else None
        return self._shows[key]

    async def episodes(self, show_key: Any) -> list[Node]:
        key = str(show_key)
        if key not in self._leaves:
            try:
                self._leaves[key] = _metadata(
                    await self.get(f"/library/metadata/{key}/allLeaves")
                )
            except PlexError as exc:
                _only_this_one(exc)
                self._leaves[key] = []
        return self._leaves[key]

    async def next_episode(self, show: Node) -> Node | None:
        """On Deck, else the first unwatched episode outside the specials."""
        deck = on_deck(show)
        if deck is not None:
            return deck
        return next(
            (e for e in await self.episodes(show.get("ratingKey"))
             if not _played(e) and (_int(e.get("parentIndex")) or 0) > 0),
            None,
        )

    async def playable(self, node: Node) -> tuple[Node | None, Node | None]:
        """A show -> its next episode and the show; an episode -> it and its show;
        a movie as is. (None, None) for a show with nothing left to watch."""
        kind = node.get("type")
        if kind == "show":
            show = await self.show(node.get("ratingKey")) or node
            nxt = await self.next_episode(show)
            return (nxt, show) if nxt else (None, None)
        if kind == "episode":
            show = await self.show(node.get("grandparentRatingKey"))
            return (node, show) if show is not None else (None, None)
        return node, None

    async def full(self, rating_key: Any) -> tuple[Node | None, list[Node]]:
        """A title's full metadata (a listing leaves genres out) and its extras."""
        try:
            got = await self.get(f"/library/metadata/{rating_key}", includeExtras=1)
        except PlexError as exc:
            _only_this_one(exc)
            log.info("plex_rows_metadata_failed", rating_key=str(rating_key), error=str(exc))
            return None, []
        found = _metadata(got)
        node = found[0] if found else None
        extras = (node or {}).get("Extras")
        listed = extras.get("Metadata") if isinstance(extras, dict) else None
        if isinstance(listed, dict):
            listed = [listed]
        return node, [x for x in listed or [] if isinstance(x, dict)]

    async def sections(self) -> list[Node]:
        found = (await self.get("/library/sections")).get("Directory") or []
        return [s for s in found if isinstance(s, dict) and s.get("type") in ("movie", "show")]


class PlexRowsBuilder:
    """The feeds, from Plex (and Overseerr for what is downloading)."""

    def __init__(
        self,
        library: PlexLibrary,
        *,
        downloads: Callable[[], Awaitable[list[dict[str, Any]]]] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.library = library
        self._downloads = downloads
        self._clock = clock

    # --- rows ---------------------------------------------------------------------

    async def rows(self, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        """Continue, This week, Leaving soon, Watchlist and Downloading.

        Plex not answering raises PlexError (the caller keeps what the TVs have). A
        list that alone fails (plex.tv's watchlist, Overseerr) keeps its `previous`.
        """
        before = previous or {}
        async with self.library.client() as client:
            read = _Read(self.library, client)
            cont = await self._continue(read)
            week = await self._part("this_week", self._this_week(read), before)
            leaving = await self._part("leaving", self._leaving(read), before)
            watchlist = await self._part("watchlist", self._watchlist(read), before)
        downloads: list[dict[str, Any]] = []
        if self._downloads is not None:
            try:
                downloads = await self._downloads()
            except Exception as exc:  # noqa: BLE001 - Overseerr away: what it said last
                log.info("plex_rows_downloads_failed", error=str(exc))
                downloads = list(before.get("downloads") or [])
        return {"continue": cont, "watchlist": watchlist, "downloads": downloads,
                "this_week": week, "leaving": leaving, "updated": self._clock()}

    @staticmethod
    async def _part(
        name: str, work: Awaitable[list[dict[str, Any]]], before: dict[str, Any]
    ) -> list[dict[str, Any]]:
        try:
            return await work
        except PlexError as exc:
            # The server itself gone: the whole round fails. plex.tv (the watchlist)
            # is another server, and its failing says nothing about this one.
            if name != "watchlist" and exc.code in SERVER_GONE:
                raise
            log.info("plex_rows_part_failed", row=name, error=str(exc))
            return list(before.get(name) or [])

    async def _continue(self, read: _Read) -> list[dict[str, Any]]:
        out = []
        for item in _metadata(await read.get("/library/onDeck"))[:CONTINUE_MAX]:
            show = await read.show(item.get("grandparentRatingKey")) \
                if item.get("type") == "episode" else None
            if item.get("type") == "episode" and show is None:
                continue  # its show is gone from Plex since the listing
            entry = card(item, show)
            # when it was last watched: the TVs offer "Continue X?" for a few hours after
            entry["viewed_at"] = _when(item, "lastViewedAt")
            out.append(entry)
        return out

    async def _this_week(self, read: _Read) -> list[dict[str, Any]]:
        week: list[dict[str, Any]] = []
        seen: set[Any] = set()
        cutoff = self._clock() - WEEK_DAYS * 86400
        recent = await read.get(
            "/library/recentlyAdded",
            **{"X-Plex-Container-Start": 0, "X-Plex-Container-Size": RECENT_SCAN},
        )
        for item in _metadata(recent):
            added = _when(item, "addedAt")
            if not added or added < cutoff:
                continue
            kind = item.get("type")
            if kind == "season":
                target = await read.show(item.get("parentRatingKey"))
            elif kind == "episode":
                target = await read.show(item.get("grandparentRatingKey"))
            else:
                target = item
            if target is None or target.get("type") not in ("movie", "show"):
                continue
            if target.get("ratingKey") in seen:
                continue
            seen.add(target.get("ratingKey"))
            play, show = await read.playable(target)
            if play is None and target.get("type") == "show":
                leaves = await read.episodes(target.get("ratingKey"))
                play, show = (leaves[-1] if leaves else None), target
            if play is not None:
                entry = card(play, show)
                entry["added"] = added
                week.append(entry)
            if len(week) >= WEEK_MAX:
                break
        return week

    async def _leaving(self, read: _Read) -> list[dict[str, Any]]:
        out = []
        for section in await read.sections():
            found = _metadata(await read.get(f"/library/sections/{section.get('key')}/collections"))
            for coll in found:
                if "leaving" not in str(coll.get("title") or "").lower():
                    continue
                members = _metadata(
                    await read.get(f"/library/collections/{coll.get('ratingKey')}/children")
                )
                for item in members[:LEAVING_MAX]:
                    play, show = await read.playable(item)
                    if play is not None:
                        out.append(card(play, show))
        return out

    async def _watchlist(self, read: _Read) -> list[dict[str, Any]]:
        out = []
        for want in await self.library.watchlist(WATCHLIST_MAX):
            kind = want.get("type")
            year = _year(want)
            found = None
            if kind in ("movie", "show"):
                hits = _metadata(await read.get(
                    "/library/all", title=want.get("title") or "", type=1 if kind == "movie" else 2
                ))
                for hit in hits[:5]:
                    got = _year(hit)
                    if not year or got in (year, None) or abs((got or 0) - year) <= 1:
                        found = hit
                        break
            entry: dict[str, Any] = {"title": want.get("title"), "year": year, "type": kind,
                                     "in_library": found is not None}
            if found is not None:
                play, show = await read.playable(found)
                if play is not None:
                    entry.update(card(play, show), in_library=True)
            out.append(entry)
        return out

    # --- new ----------------------------------------------------------------------

    async def new(self, hidden: set[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """New in Plex: its posters (the entity's `items`) and each one's preview
        (the `new` feed), less what the household hid."""
        items: list[dict[str, Any]] = []
        found: dict[int | None, dict[str, Any]] = {}
        cutoff = self._clock() - NEW_DAYS * 86400
        async with self.library.client() as client:
            read = _Read(self.library, client)
            for section in await read.sections():
                key = section.get("key")
                if section.get("type") == "movie":
                    movies = _metadata(await read.get(
                        f"/library/sections/{key}/all", type=1, unwatched=1, sort="addedAt:desc",
                        **{"X-Plex-Container-Start": 0,
                           "X-Plex-Container-Size": NEW_MOVIES_PER_SECTION},
                    ))
                    for m in movies[:NEW_MOVIES_PER_SECTION]:
                        added = _when(m, "addedAt")
                        if not added or added < cutoff:
                            continue
                        items.append({"type": "movie", "title": m.get("title"), "year": _year(m),
                                      "rating_key": _key(m), "added": added, "poster": poster(m),
                                      **progress(m)})
                        full, extras = await read.full(m.get("ratingKey"))
                        found[_key(m)] = details(full or m, None, extras)
                    continue
                seen: set[Any] = set()
                episodes = _metadata(await read.get(
                    f"/library/sections/{key}/all", type=4, unwatched=1, sort="addedAt:desc",
                    **{"X-Plex-Container-Start": 0, "X-Plex-Container-Size": NEW_EPISODES_SCAN},
                ))
                for ep in episodes[:NEW_EPISODES_SCAN]:
                    added = _when(ep, "addedAt")
                    grand = ep.get("grandparentRatingKey")
                    if not added or added < cutoff or grand in seen:
                        continue
                    seen.add(grand)
                    show = await read.show(grand)
                    if show is None:
                        continue
                    nxt = await read.next_episode(show) or ep
                    items.append({
                        "type": "episode", "title": show.get("title"), "year": _year(show),
                        "episode": f"S{_int(nxt.get('parentIndex'))}E{_int(nxt.get('index'))}",
                        "episode_title": nxt.get("title"), "rating_key": _key(nxt),
                        "show_rating_key": _key(show), "added": added, "poster": poster(show),
                        **progress(nxt),
                    })
                    _same, extras = await read.full(show.get("ratingKey"))
                    found[_key(nxt)] = details(nxt, show, extras)
                    if len(seen) >= NEW_SHOWS_PER_SECTION:
                        break
        items = [i for i in items if str(i["rating_key"]) not in hidden
                 and str(i.get("show_rating_key")) not in hidden]
        items.sort(key=lambda i: -i["added"])
        items = items[:NEW_MAX]
        keep = {i["rating_key"] for i in items}
        return items, {str(k): v for k, v in found.items() if k in keep}

    async def machine_id(self) -> str:
        return await self.library.machine_id()

    # --- search -------------------------------------------------------------------

    async def search(self, query: str) -> list[dict[str, Any]]:
        """The TV search's Plex results: movies and shows (a show playing its next
        episode), one entry each."""
        out: list[dict[str, Any]] = []
        async with self.library.client() as client:
            read = _Read(self.library, client)
            hubs = (await read.get("/hubs/search", query=query, limit=SEARCH_LIMIT,
                                   includeCollections=1)).get("Hub") or []
            seen: set[Any] = set()
            for hub in hubs:
                if not isinstance(hub, dict):
                    continue
                for node in _metadata(hub):
                    if node.get("type") == "episode":
                        # one entry per show, playing its next episode
                        node = await read.show(node.get("grandparentRatingKey")) or {}
                    if node.get("type") not in ("movie", "show") or node.get("ratingKey") in seen:
                        continue
                    seen.add(node.get("ratingKey"))
                    play, show = await read.playable(node)
                    if play is not None:
                        out.append(card(play, show))
        return out
