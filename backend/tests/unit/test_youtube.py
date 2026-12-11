"""YouTube on wall screens (media/youtube.py, #265): the switch, search with
the household's own key (kept briefly, counted against the day's quota), the
recent row, and that none of it runs while the feature is off."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from homeframe.media.wallwatch import WatchRefused
from homeframe.media.youtube import (
    API_KEY,
    DAILY_SEARCHES,
    RECENT_DAYS,
    RECENT_KEPT,
    SEARCH_KEPT_S,
    YouTubeError,
    YouTubeService,
    _quota_day,
    thumbnail_url,
)
from homeframe.permissions.http import categories
from homeframe.storage.json_store import RecordNotFound

VIDEO = "dQw4w9WgXcQ"
KEY = "household-key-0123456789"


class Col:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def get(self, ident: str) -> dict:
        if ident not in self.rows:
            raise RecordNotFound(ident)
        return dict(self.rows[ident])

    def put(self, ident: str, record: dict) -> None:
        self.rows[ident] = dict(record)


class Secrets:
    def __init__(self) -> None:
        self.kept: dict[str, str] = {}

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.kept.get(key, default)

    def set(self, key: str, value: str) -> None:
        self.kept[key] = value

    def delete(self, key: str) -> None:
        self.kept.pop(key, None)


class Watch:
    """media/wallwatch.py's part: which screens may, and the play itself."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, dict]] = []
        self.youtube: Any = None

    def served(self, panel: Any) -> dict | None:
        return panel.watch

    def play_youtube(self, panel_id: str, link: str, *, by: str, **said: Any) -> dict:
        self.sent.append((panel_id, link, said))
        item = {"kind": "youtube", "video_id": link, "start_s": 0}
        self.youtube.played(panel_id, {**item, **said})
        return item


def make(*, on: bool = True, handler: Any = None, now: list[float] | None = None):
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if handler is not None:
            return handler(request)
        return httpx.Response(200, json={"items": [
            {"id": {"videoId": VIDEO}, "snippet": {
                "title": "A DJ Set", "channelTitle": "Some Channel",
                "liveBroadcastContent": "live",
                "thumbnails": {
                    "default": {"url": f"https://i.ytimg.com/vi/{VIDEO}/default.jpg"},
                    "medium": {"url": f"https://i.ytimg.com/vi/{VIDEO}/mqdefault.jpg"},
                    "high": {"url": f"https://i.ytimg.com/vi/{VIDEO}/hqdefault.jpg"}}}},
            {"id": {"videoId": "bbbbbbbbbbb"},
             "snippet": {"title": "Another", "channelTitle": "Ch"}},
            {"id": {"channelId": "not-a-video"}, "snippet": {"title": "A channel"}},
        ]})

    clock = now if now is not None else [1_800_000_000.0]
    watch = Watch()
    panels = SimpleNamespace(list=lambda: [
        SimpleNamespace(id="kitchen", name="Kitchen", watch={"youtube": True, "volume": 40}),
        SimpleNamespace(id="desk", name="Desk", watch={"youtube": False, "volume": 40}),
        SimpleNamespace(id="hall", name="Hall", watch=None),
    ])
    state = {"on": on}
    secrets = Secrets()
    service = YouTubeService(
        collection=Col(), secrets=secrets, wall_watch=watch, panels=panels,
        enabled=lambda: state["on"], transport=httpx.MockTransport(answer), clock=lambda: clock[0],
    )
    watch.youtube = service
    return SimpleNamespace(
        service=service, seen=seen, watch=watch, secrets=secrets, state=state, clock=clock
    )


def test_off_answers_nothing_and_keeps_nothing() -> None:
    it = make(on=False)
    it.secrets.set(API_KEY, KEY)
    assert it.service.status() == {"on": False, "search": False, "screens": [], "recent": []}
    with pytest.raises(WatchRefused) as refused:
        it.service.play("kitchen", VIDEO, by="panel:kitchen")
    assert refused.value.code == "youtube_feature_off"
    with pytest.raises(YouTubeError) as failed:
        asyncio.run(it.service.search("dj set"))
    assert failed.value.code == "off"
    # A link sent the old way (the admin, Home Assistant) is not written down either.
    it.service.played("kitchen", {"video_id": VIDEO})
    it.state["on"] = True
    assert it.service.recent() == []
    assert it.seen == []


def test_the_screens_listed_are_those_that_may_play_youtube() -> None:
    it = make()
    assert it.service.status()["screens"] == [{"id": "kitchen", "name": "Kitchen"}]


def test_a_switch_that_cannot_be_read_is_off() -> None:
    it = make()

    def broken() -> bool:
        raise RuntimeError("no store")

    it.service._enabled = broken  # noqa: SLF001
    assert it.service.enabled() is False


def test_search_needs_the_households_key() -> None:
    it = make()
    assert it.service.status()["search"] is False
    with pytest.raises(YouTubeError) as failed:
        asyncio.run(it.service.search("dj set"))
    assert failed.value.code == "no_key"
    assert it.seen == []


def test_search_asks_for_embeddable_videos_and_gives_youtubes_words_unchanged() -> None:
    it = make()
    it.service.set_key(KEY)
    found = asyncio.run(it.service.search("  live   dj set "))
    assert found == [
        {"video_id": VIDEO, "title": "A DJ Set", "channel": "Some Channel", "live": True,
         "thumbnail": f"https://i.ytimg.com/vi/{VIDEO}/mqdefault.jpg"},
        {"video_id": "bbbbbbbbbbb", "title": "Another", "channel": "Ch", "live": False,
         "thumbnail": None},
    ]
    asked = it.seen[0].url
    assert asked.host == "www.googleapis.com" and asked.path == "/youtube/v3/search"
    assert dict(asked.params) == {
        "part": "snippet", "type": "video", "videoEmbeddable": "true", "safeSearch": "moderate",
        "maxResults": "12", "q": "live dj set", "key": KEY,
    }


def test_a_results_picture_is_only_ever_on_youtubes_picture_host() -> None:
    """The page loads it as it is given: an answer that names another host,
    plain http, a port or a sign-in is not passed on."""
    def of(url: Any, size: str = "medium") -> str | None:
        return thumbnail_url({"thumbnails": {size: {"url": url}}})

    good = f"https://i.ytimg.com/vi/{VIDEO}/mqdefault.jpg"
    assert of(good) == good
    assert of(good, "high") == good and of(good, "default") == good
    # The middle size first: it is what a wall's row is drawn at.
    assert thumbnail_url({"thumbnails": {
        "high": {"url": good.replace("mq", "hq")}, "medium": {"url": good}}}) == good
    for bad in (
        good.replace("https://", "http://"),
        "https://example.com/vi/x/mqdefault.jpg",
        "https://ytimg.com.example.com/x.jpg",
        "https://notytimg.com/x.jpg",
        "https://user:pw@i.ytimg.com/x.jpg",
        "https://i.ytimg.com:8443/x.jpg",
        "https://i.ytimg.com/" + "x" * 300,
        "javascript:alert(1)", "", None, 7,
    ):
        assert of(bad) is None, bad
    assert thumbnail_url({}) is None and thumbnail_url({"thumbnails": "no"}) is None
    assert thumbnail_url({"thumbnails": {"medium": "no"}}) is None


def test_the_same_search_is_answered_from_memory_for_a_while() -> None:
    it = make()
    it.service.set_key(KEY)
    asyncio.run(it.service.search("dj set"))
    asyncio.run(it.service.search("DJ  Set"))
    assert len(it.seen) == 1
    it.clock[0] += SEARCH_KEPT_S + 1
    asyncio.run(it.service.search("dj set"))
    assert len(it.seen) == 2
    # One letter is not a search.
    assert asyncio.run(it.service.search("d")) == []
    assert len(it.seen) == 2


def test_the_days_searches_stop_before_the_keys_quota_and_start_again_the_next_day() -> None:
    it = make()
    it.service.set_key(KEY)
    for n in range(DAILY_SEARCHES):
        asyncio.run(it.service.search(f"query {n}"))
    with pytest.raises(YouTubeError) as failed:
        asyncio.run(it.service.search("one more"))
    assert failed.value.code == "quota"
    assert len(it.seen) == DAILY_SEARCHES
    # What was found today is still given.
    assert asyncio.run(it.service.search("query 89"))
    it.clock[0] += 86_400
    assert asyncio.run(it.service.search("one more"))


def test_a_key_youtube_says_is_used_up_is_left_alone_until_the_next_day() -> None:
    def used_up(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})

    it = make(handler=used_up)
    it.service.set_key(KEY)
    for _ in range(2):
        with pytest.raises(YouTubeError) as failed:
            asyncio.run(it.service.search("dj set"))
        assert failed.value.code == "quota"
    assert len(it.seen) == 1


def test_the_quota_day_turns_at_midnight_pacific() -> None:
    from datetime import UTC, datetime

    assert _quota_day(datetime(2026, 12, 11, 7, 59, tzinfo=UTC)) == "2026-12-10"
    assert _quota_day(datetime(2026, 12, 11, 8, 1, tzinfo=UTC)) == "2026-12-11"


def test_a_refused_key_and_a_silent_youtube_are_told_apart_without_the_key_in_the_words() -> None:
    bad = {"error": {"errors": [{"reason": "keyInvalid"}]}}
    it = make(handler=lambda request: httpx.Response(400, json=bad))
    with pytest.raises(YouTubeError) as failed:
        asyncio.run(it.service.check_key(KEY))
    assert failed.value.code == "bad_key" and KEY not in str(failed.value)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    it = make(handler=down)
    it.service.set_key(KEY)
    with pytest.raises(YouTubeError) as failed:
        asyncio.run(it.service.search("dj set"))
    assert failed.value.code == "unreachable" and KEY not in str(failed.value)
    assert failed.value.__cause__ is None


def test_what_was_played_is_the_recent_row_newest_first_once_each() -> None:
    it = make()
    it.service.play(
        "kitchen", VIDEO, by="panel:desk", title="A DJ Set", channel="Some Channel", live=True
    )
    it.service.play("kitchen", "bbbbbbbbbbb", by="panel:desk")
    it.service.play("kitchen", VIDEO, by="panel:desk")
    assert it.service.recent() == [
        {"video_id": VIDEO, "title": "A DJ Set", "channel": "Some Channel", "live": True},
        {"video_id": "bbbbbbbbbbb", "title": "", "channel": "", "live": False},
    ]
    # A pasted link has no title until the screen's player says it.
    it.service.play("kitchen", "bbbbbbbbbbb", by="panel:desk")
    it.service.titled("kitchen", "Said By The Player")
    assert it.service.recent()[0]["title"] == "Said By The Player"
    it.service.titled("desk", "Another screen's film")
    assert [row["title"] for row in it.service.recent()] == ["Said By The Player", "A DJ Set"]


def test_the_row_is_short_forgets_after_thirty_days_and_clears() -> None:
    it = make()
    for n in range(RECENT_KEPT + 3):
        it.service.played("kitchen", {"video_id": f"{n:011d}"})
    assert len(it.service.recent()) == RECENT_KEPT
    it.clock[0] += RECENT_DAYS * 86_400 + 1
    assert it.service.recent() == []
    it.service.played("kitchen", {"video_id": VIDEO})
    assert [row["video_id"] for row in it.service.recent()] == [VIDEO]
    it.service.clear_recent()
    assert it.service.recent() == []
    # The player of a video sent before the clear does not bring it back.
    it.service.titled("kitchen", "Old")
    assert it.service.recent() == []


def test_a_kid_or_guest_screen_is_held_to_its_media_rule_and_the_key_is_the_admins() -> None:
    for method, path in (("GET", "/api/media/youtube"), ("POST", "/api/media/youtube/play"),
                         ("GET", "/api/media/youtube/search")):
        assert "media" in categories(method, path), path
    assert set(categories("DELETE", "/api/media/youtube/recent")) == {"media", "destructive"}
    assert categories("GET", "/api/media/youtube/config") == []
    assert "media" not in categories("POST", "/api/media/youtube/config")
