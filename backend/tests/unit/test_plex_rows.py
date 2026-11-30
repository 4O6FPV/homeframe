"""The TVs' Plex rows built by Homeframe from Plex (seasons/plex_rows.py), and who
fills them (seasons/rows_source.py).

The feeds' shapes are the ones the house publisher sent and the TV app parses
(PlexRows.kt, HomeUi.kt NewInPlex, PlexHero.kt, SearchUi.kt): the same field
names and types. Plex and plex.tv are a stand-in (httpx.MockTransport).
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from homeframe.seasons.feeds import PlexFeeds
from homeframe.seasons.plex import PlexLibrary
from homeframe.seasons.plex_rows import PlexRowsBuilder, downloads_from, ratings
from homeframe.seasons.rows_source import (
    BUILTIN_HOOK,
    NEW_EVERY,
    PUBLISHER_FRESH,
    ROWS_EVERY,
    SENSOR,
    PlexRowsSource,
)

# Now-ish: the feeds' files carry real modification times (the search trim reads them).
NOW = float(int(time.time()))
DAY = 86400

SHOW = {
    "ratingKey": "50", "type": "show", "title": "Harbour Lights", "year": 2019,
    "thumb": "/t/50", "art": "/a/50", "childCount": 3, "summary": "A coastal town.",
    "studio": "", "network": "Channel 9", "contentRating": "TV-14",
    "Genre": [{"tag": "Drama"}, {"tag": "Mystery"}, {"tag": "Crime"}, {"tag": "Extra"}],
    # Plex's JSON gives On Deck as one object.
    "OnDeck": {"Metadata": {"ratingKey": "53", "type": "episode", "title": "The Tide",
                            "parentIndex": 2, "index": 1, "grandparentRatingKey": "50",
                            "duration": 3_000_000, "viewOffset": 600_000}},
}
DONE_SHOW = {"ratingKey": "60", "type": "show", "title": "Finished Thing", "year": 2001,
             "thumb": "/t/60"}
EPISODES_60 = [
    {"ratingKey": "61", "type": "episode", "title": "Special", "parentIndex": 0, "index": 1},
    {"ratingKey": "62", "type": "episode", "title": "Pilot", "parentIndex": 1, "index": 1,
     "viewCount": 1},
]
MOVIE = {
    "ratingKey": "11", "type": "movie", "title": "Quiet Snow", "year": 2024, "thumb": "/t/11",
    "art": "/a/11", "addedAt": int(NOW - 2 * DAY), "duration": 6_000_000,
    "summary": "x" * 500, "tagline": "Hush.", "contentRating": "PG",
    "studio": "North Films", "Genre": [{"tag": "Drama"}],
    "rating": 9.1, "ratingImage": "rottentomatoes://image.rating.ripe",
    "audienceRating": 8.4, "audienceRatingImage": "rottentomatoes://image.rating.upright",
}
OLD_MOVIE = {"ratingKey": "12", "type": "movie", "title": "Long Ago", "year": 1990,
             "thumb": "/t/12", "addedAt": int(NOW - 90 * DAY)}


def fake_plex(*, down: bool = False):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path, params = request.url.path, request.url.params
        calls.append(request.url.host + path)
        if down:
            raise httpx.ConnectError("no route")
        if request.headers.get("X-Plex-Token") != "secret-token":
            return httpx.Response(401)
        if request.url.host == "discover.example":
            assert path == "/library/sections/watchlist/all"
            return _mc({"Metadata": [
                {"title": "Quiet Snow", "year": 2023, "type": "movie"},  # a year out: still it
                {"title": "Not Here", "year": 2020, "type": "movie"},
            ]})
        if path == "/":
            return _mc({"machineIdentifier": "abc123"})
        if path == "/library/onDeck":
            return _mc({"Metadata": [
                {**MOVIE, "viewOffset": 1_500_000, "lastViewedAt": int(NOW - 3600)},
                {"ratingKey": "53", "type": "episode", "title": "The Tide", "parentIndex": 2,
                 "index": 1, "grandparentRatingKey": "50", "year": 2024,
                 "lastViewedAt": int(NOW - 60)},
            ]})
        if path == "/library/metadata/50":
            return _mc({"Metadata": [SHOW]})
        if path == "/library/metadata/60":
            return _mc({"Metadata": [DONE_SHOW]})
        if path == "/library/metadata/60/allLeaves":
            return _mc({"Metadata": EPISODES_60})
        if path == "/library/metadata/11":
            assert params.get("includeExtras") == "1"
            return _mc({"Metadata": [{**MOVIE, "Genre": [{"tag": "Drama"}, {"tag": "Family"}],
                                      "Extras": {"Metadata": [
                                          {"ratingKey": "99", "key": "/library/metadata/99",
                                           "subtype": "trailer", "title": "Quiet Snow",
                                           "guid": "iva://1"}]}}]})
        if path == "/library/recentlyAdded":
            return _mc({"Metadata": [
                {"ratingKey": "52", "type": "season", "parentRatingKey": "50",
                 "addedAt": int(NOW - DAY)},
                {"ratingKey": "54", "type": "episode", "grandparentRatingKey": "50",
                 "addedAt": int(NOW - DAY)},  # the same show: once
                {"ratingKey": "62", "type": "episode", "grandparentRatingKey": "60",
                 "addedAt": int(NOW - 2 * DAY)},  # all watched: its last episode
                {**MOVIE},
                {"ratingKey": "70", "type": "album", "addedAt": int(NOW - DAY)},
                {**OLD_MOVIE},
            ]})
        if path == "/library/sections":
            return _mc({"Directory": [{"key": "1", "type": "movie"}, {"key": "2", "type": "show"},
                                      {"key": "3", "type": "artist"}]})
        if path == "/library/sections/1/collections":
            return _mc({"Metadata": [{"ratingKey": "800", "title": "Leaving Soon"},
                                     {"ratingKey": "801", "title": "Favourites"}]})
        if path == "/library/sections/2/collections":
            return _mc({"Metadata": []})
        if path == "/library/collections/800/children":
            return _mc({"Metadata": [OLD_MOVIE, DONE_SHOW]})
        if path == "/library/all":
            if params.get("title") == "Quiet Snow" and params.get("type") == "1":
                return _mc({"Metadata": [MOVIE]})
            return _mc({"Metadata": []})
        if path == "/library/sections/1/all":
            assert params.get("unwatched") == "1" and params.get("sort") == "addedAt:desc"
            return _mc({"Metadata": [MOVIE, OLD_MOVIE]})
        if path == "/library/sections/2/all":
            assert params.get("type") == "4"
            return _mc({"Metadata": [
                {"ratingKey": "54", "type": "episode", "grandparentRatingKey": "50",
                 "addedAt": int(NOW - DAY)},
                {"ratingKey": "55", "type": "episode", "grandparentRatingKey": "50",
                 "addedAt": int(NOW - DAY)},
            ]})
        if path == "/library/metadata/50/extras" or path.endswith("/extras"):
            return _mc({"Metadata": []})
        if path == "/hubs/search":
            return _mc({"Hub": [
                {"type": "movie", "Metadata": [MOVIE]},
                {"type": "episode", "Metadata": [
                    {"ratingKey": "53", "type": "episode", "grandparentRatingKey": "50"},
                    {"ratingKey": "54", "type": "episode", "grandparentRatingKey": "50"},
                ]},
                {"type": "actor", "Metadata": [{"ratingKey": "7", "type": "actor"}]},
            ]})
        if path in ("/:/scrobble", "/:/unscrobble"):
            return httpx.Response(200)
        return httpx.Response(404)

    return handler, calls


def _mc(body):
    return httpx.Response(200, json={"MediaContainer": body})


def library(handler) -> PlexLibrary:
    return PlexLibrary(lambda: "http://plex.example:32400", lambda: "secret-token",
                       transport=httpx.MockTransport(handler), discover_url="https://discover.example")


def builder(handler, downloads=None) -> PlexRowsBuilder:
    return PlexRowsBuilder(library(handler), downloads=downloads, clock=lambda: NOW)


# --- the builder ----------------------------------------------------------------------


def test_the_rows_have_the_publishers_shape() -> None:
    handler, _ = fake_plex()

    async def downloads():
        return [{"title": "Big One", "progress": 0.5, "eta": "", "status": "downloading"}]

    rows = asyncio.run(builder(handler, downloads).rows())

    assert set(rows) == {"continue", "watchlist", "downloads", "this_week", "leaving", "updated"}
    movie, episode = rows["continue"]
    assert movie == {"rating_key": 11, "title": "Quiet Snow", "year": 2024, "type": "movie",
                     "poster": "/plex/image/11/poster", "progress": 0.25, "left_min": 75,
                     "viewed_at": NOW - 3600}
    # An episode is drawn as its show (the show's year and poster) and plays itself.
    assert episode == {"rating_key": 53, "title": "Harbour Lights", "year": 2019,
                       "type": "episode", "poster": "/plex/image/50/poster", "episode": "S2E1",
                       "episode_title": "The Tide", "show_rating_key": 50, "viewed_at": NOW - 60}
    # This week: one entry per show (its next episode), a show with nothing left plays its
    # last episode, no albums, nothing older than a week.
    assert [(c["rating_key"], c.get("show_rating_key"), c["added"]) for c in rows["this_week"]] == [
        (53, 50, NOW - DAY), (62, 60, NOW - 2 * DAY), (11, None, NOW - 2 * DAY)]
    # Leaving soon: a collection named for it; a show with nothing left is skipped.
    assert [c["rating_key"] for c in rows["leaving"]] == [12]
    assert rows["watchlist"][0]["in_library"] is True
    assert rows["watchlist"][0]["rating_key"] == 11
    assert rows["watchlist"][1] == {"title": "Not Here", "year": 2020, "type": "movie",
                                    "in_library": False}
    assert rows["downloads"][0]["title"] == "Big One"
    assert rows["updated"] == NOW


def test_new_in_plex_and_its_previews() -> None:
    handler, _ = fake_plex()

    items, found = asyncio.run(builder(handler).new(set()))

    assert [i["rating_key"] for i in items] == [53, 11], "newest first; the old film left out"
    show = items[0]
    assert show == {"type": "episode", "title": "Harbour Lights", "year": 2019, "episode": "S2E1",
                    "episode_title": "The Tide", "rating_key": 53, "show_rating_key": 50,
                    "added": NOW - DAY, "poster": "/plex/image/50/poster", "progress": 0.2,
                    "left_min": 40}
    assert set(found) == {"53", "11"}, "keyed by rating key as text, as JSON has it"
    film = found["11"]
    assert film["genres"] == ["Drama", "Family"], "from the full metadata, not the listing"
    assert len(film["summary"]) == 420 and film["minutes"] == 100
    assert film["ratings"] == [{"source": "tomatoes", "value": "91%", "good": True},
                               {"source": "audience", "value": "84%", "good": True}]
    assert film["trailer"] == {"key": "/library/metadata/99", "rating_key": "99",
                               "guid": "iva://1", "title": "Quiet Snow"}
    assert (film["episode"], film["seasons"], film["art"]) == ("", None, "/plex/image/11/art")
    episode = found["53"]
    assert (episode["type"], episode["genres"], episode["studio"], episode["seasons"]) == (
        "episode", ["Drama", "Mystery", "Crime"], "Channel 9", 3)
    assert episode["trailer"] is None

    hidden_show, _ = asyncio.run(builder(handler).new({"50"}))
    assert [i["rating_key"] for i in hidden_show] == [11], "hiding a show hides its episodes"


def test_search_is_movies_and_shows_once_each() -> None:
    handler, _ = fake_plex()

    results = asyncio.run(builder(handler).search("snow"))

    assert [(r["rating_key"], r["type"]) for r in results] == [(11, "movie"), (53, "episode")]


def test_plex_down_raises_and_a_failing_plex_tv_keeps_yesterdays_watchlist() -> None:
    from homeframe.seasons.plex import PlexError

    handler, _ = fake_plex(down=True)
    with pytest.raises(PlexError):
        asyncio.run(builder(handler).rows())

    good, _ = fake_plex()

    def no_discover(request: httpx.Request) -> httpx.Response:
        if request.url.host == "discover.example":
            raise httpx.ConnectError("plex.tv away")
        return good(request)

    rows = asyncio.run(builder(no_discover).rows({"watchlist": [{"title": "Kept"}]}))
    assert rows["watchlist"] == [{"title": "Kept"}]
    assert rows["continue"], "the rest is built"


def test_downloads_and_ratings_read_as_the_publisher_did() -> None:
    reqs = [{"media": {"downloadStatus": [
        {"title": "A", "size": 200, "sizeLeft": 50, "estimatedCompletionTime": "soon",
         "status": "downloading"},
        {"title": "B", "size": 0}]}}, {"media": None}]
    assert downloads_from(reqs) == [
        {"title": "A", "progress": 0.75, "eta": "soon", "status": "downloading"},
        {"title": "B", "progress": 0, "eta": "", "status": ""},
    ]
    assert ratings({"rating": 7.25, "ratingImage": "imdb://image.rating",
                    "audienceRating": 6.0, "audienceRatingImage": "themoviedb://image.rating"}) == [
        {"source": "imdb", "value": "7.2", "good": True},
        {"source": "tmdb", "value": "60%", "good": False},
    ]


# --- who fills the rows ----------------------------------------------------------------


class Store:
    def __init__(self, source="auto", configured=True) -> None:
        self.source = source
        self.configured = configured

    def rows_source(self):
        return self.source

    def plex_public(self):
        return {"configured": self.configured}


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> float:
        return self.now


def make_source(tmp_path, handler=None, *, source="auto", configured=True):
    handler = handler or fake_plex()[0]
    clock = Clock()
    feeds = PlexFeeds(tmp_path / "plex-feed", library(handler), clock=clock)
    sent: list[tuple[str, object, dict]] = []

    async def publish(entity_id, state, attrs):
        sent.append((entity_id, state, attrs))
        return True

    rows = PlexRowsSource(
        Store(source, configured), feeds,
        PlexRowsBuilder(library(handler), clock=clock),
        hidden_path=tmp_path / "plex" / "hidden.json", publish_state=publish, clock=clock,
    )
    return rows, feeds, clock, sent


async def _no_push() -> None:
    return None


def test_auto_builds_until_a_publisher_sends_then_leaves_it_alone(tmp_path) -> None:
    rows, feeds, clock, sent = make_source(tmp_path)
    assert rows.active() == "homeframe"

    asyncio.run(rows.tick(_no_push))

    assert json.loads(feeds.get("rows"))["continue"][0]["rating_key"] == 11
    assert set(json.loads(feeds.get("new"))) == {"53", "11"}
    entity, state, attrs = sent[-1]
    assert (entity, state) == (SENSOR, 2)
    assert attrs["machine_id"] == "abc123"
    assert attrs["details"] == "/api/tv/plex/feed/new"
    assert [i["rating_key"] for i in attrs["items"]] == [53, 11]

    # A publisher sends its rows: they are kept and nothing more is built.
    feeds.put("rows", {"continue": [], "from": "publisher"})
    assert rows.active() == "publisher"
    clock.now += ROWS_EVERY + NEW_EVERY
    asyncio.run(rows.tick(_no_push))
    assert json.loads(feeds.get("rows"))["from"] == "publisher"

    # It stops: an hour later Homeframe builds again.
    clock.now += PUBLISHER_FRESH
    asyncio.run(rows.tick(_no_push))
    assert rows.active() == "homeframe"
    assert "from" not in json.loads(feeds.get("rows"))


def test_the_setting_wins_and_no_plex_is_nobody(tmp_path) -> None:
    rows, feeds, _clock, _sent = make_source(tmp_path, source="homeframe")
    feeds.put("rows", {"continue": []})
    assert rows.active() == "homeframe" and rows.takes_publisher() is False

    rows, _feeds, _clock, _sent = make_source(tmp_path / "b", source="publisher")
    assert rows.active() == "publisher" and rows.builtin_actions() is False

    rows, _feeds, _clock, _sent = make_source(tmp_path / "c", configured=False)
    assert rows.active() == "none" and rows.builtin_actions() is False
    assert rows.tv_entities({}) == {} and rows.tv_hooks({}) == {}


def test_plex_down_keeps_what_the_tvs_have(tmp_path) -> None:
    rows, feeds, clock, sent = make_source(tmp_path)
    asyncio.run(rows.tick(_no_push))
    before = feeds.get("rows")

    rows.builder = PlexRowsBuilder(library(fake_plex(down=True)[0]), clock=clock)
    clock.now += ROWS_EVERY + NEW_EVERY
    asyncio.run(rows.tick(_no_push))

    assert feeds.get("rows") == before
    assert rows.error and len(sent) == 1, "the entity is not rewritten from nothing"


def test_the_entity_is_sent_again_after_home_assistant_reconnects(tmp_path) -> None:
    rows, _feeds, _clock, sent = make_source(tmp_path)
    asyncio.run(rows.on_ha_connect())
    assert sent == [], "nothing built yet"
    asyncio.run(rows.tick(_no_push))
    asyncio.run(rows.on_ha_connect())
    assert len(sent) == 2 and sent[0] == sent[1]


def test_the_tvs_are_sent_the_entity_and_the_stand_in_hooks(tmp_path) -> None:
    rows, feeds, _clock, _sent = make_source(tmp_path)

    assert rows.tv_entities({"people": ["person.a"]}) == {"people": ["person.a"],
                                                          "plex_new": SENSOR}
    assert rows.tv_hooks({"tv_plex_search": "script.mine"}) == {
        "tv_plex_search": "script.mine", "tv_plex_action": BUILTIN_HOOK}, "the house's wins"

    feeds.put("rows", {"continue": []})  # a publisher: its New sensor is the TV's own choice
    assert rows.tv_entities({}) == {}
    assert rows.tv_hooks({}) == {"tv_plex_search": BUILTIN_HOOK}, (
        "search still answered here; Hide would not reach the publisher's New")


def test_feeds_from_before_the_stamp_are_a_publishers(tmp_path) -> None:
    """On the first start of this code the files there were all a publisher's: a
    publisher still running is left alone, not overwritten on the first round."""
    rows, feeds, clock, _sent = make_source(tmp_path)
    feeds._feeds.mkdir(parents=True)
    (feeds._feeds / "rows.json").write_text('{"continue": [], "from": "publisher"}')
    clock.now = feeds._feeds.joinpath("rows.json").stat().st_mtime + 60
    assert rows.active() == "publisher"
    asyncio.run(rows.tick(_no_push))
    assert json.loads(feeds.get("rows"))["from"] == "publisher"

    clock.now += PUBLISHER_FRESH  # it stopped long ago: built here, and the stamp kept
    asyncio.run(rows.tick(_no_push))
    assert "from" not in json.loads(feeds.get("rows"))
    assert rows.active() == "homeframe"


def test_a_title_plex_cannot_give_is_left_out_not_the_row() -> None:
    good, _ = fake_plex()

    def show_gone(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/library/metadata/50":
            return httpx.Response(500)
        return good(request)

    rows = asyncio.run(builder(show_gone).rows())
    assert [c["rating_key"] for c in rows["continue"]] == [11]
    items, _found = asyncio.run(builder(show_gone).new(set()))
    assert [i["rating_key"] for i in items] == [11]


def test_the_tvs_get_their_config_again_when_the_source_changes(tmp_path) -> None:
    rows, feeds, _clock, _sent = make_source(tmp_path)
    pushes: list[int] = []

    async def push() -> None:
        pushes.append(1)

    asyncio.run(rows.tick(push))
    assert pushes == []
    feeds.put("rows", {"continue": []})
    asyncio.run(rows.tick(push))
    assert pushes == [1]


def test_search_and_actions_answered_here(tmp_path) -> None:
    handler, calls = fake_plex()
    rows, feeds, _clock, _sent = make_source(tmp_path, handler)

    async def go():
        await rows.search("  snow ", "0123abcd0123abcd")
        await rows.action("11", "watched")
        await rows.action("50", "hide")
        await asyncio.gather(*rows._tasks)

    asyncio.run(go())

    found = json.loads(feeds.get("search-0123abcd0123abcd"))
    assert found["query"] == "snow" and found["results"][0]["rating_key"] == 11
    assert "plex.example/:/scrobble" in calls
    assert rows.hidden() == {"50"}
    assert set(json.loads(feeds.get("new"))) == {"11"}, "hidden at once"
    asyncio.run(rows.action("", "unhide_all"))
    assert rows.hidden() == set()
    with pytest.raises(ValueError):
        asyncio.run(rows.search("snow", "../../etc"))
    with pytest.raises(ValueError):
        asyncio.run(rows.action("11", "delete"))


def test_the_actions_go_here_only_without_the_houses_script(monkeypatch) -> None:
    from homeframe.tv import actions as module
    from homeframe.tv.actions import TvActions

    # No Home Assistant registry in a unit test: the TV's own config is all there is.
    monkeypatch.setattr(module.defaults, "_registry", None)

    seen: list[tuple] = []

    class Rows:
        def builtin_actions(self):
            return True

        async def search(self, query, sid):
            seen.append(("search", query, sid))

        async def action(self, key, act):
            seen.append(("action", key, act))

    calls: list[tuple] = []

    class Services:
        async def call(self, domain, service, *, service_data=None, target=None, caller="?"):
            calls.append((domain, service, service_data))
            return SimpleNamespace(ok=True, error=None)

    def make(hooks):
        ctx = SimpleNamespace(services=Services(), plex_rows=Rows(),
                              ha_hooks=SimpleNamespace(script=lambda h: hooks.get(h, "")),
                              states=SimpleNamespace(get=lambda _e: None))
        return TvActions(ctx)

    tv = {"id": "den", "room": "den", "name": "Den", "config": "{}"}
    asyncio.run(make({}).run(tv, "plex_search", {"query": "dune", "id": "ab12ab12"}))
    asyncio.run(make({}).run(tv, "plex_action", {"rating_key": "5", "action": "hide"}))
    assert seen == [("search", "dune", "ab12ab12"), ("action", "5", "hide")]
    asyncio.run(make({"tv_plex_search": "script.find"}).run(
        tv, "plex_search", {"query": "dune", "id": "ab12ab12"}))
    assert len(seen) == 2 and calls[-1][:2] == ("script", "find")
