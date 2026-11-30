"""Request tiles and Coming soon end to end: Overseerr connected in the admin, a
TV's config carrying the tiles, a TV requesting one, its poster relayed, and
Coming soon for a TV that turned it on. Overseerr is the scripted mock on
localhost and Plex a stand-in: nothing leaves the machine."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient

from homeframe.overseerr.client import OverseerrError
from homeframe.tv import server, tv_api
from tests.doubles.mock_overseerr import (
    DEFAULT_API_KEY,
    MockOverseerr,
    _media_record,
    _movie,
    mock_overseerr,
    request_record,
)


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


def film(key: str, title: str, year: int = 1990) -> dict:
    return {"rating_key": key, "type": "movie", "title": title, "year": year, "summary": "",
            "genres": [], "labels": [], "collections": [], "watched": False,
            "thumb": f"/library/metadata/{key}/thumb/1"}


class StandInPlex:
    items = [film("1", "The Haunted Mill"), film("2", "Ghost Ship Party"),
             film("3", "Haunted Hallway"), film("4", "Beetlejuice", 1988)]

    async def identity(self):
        return {"name": "Example Plex", "version": "1.40.0"}

    async def scan(self, *, collections, labels):
        return [dict(i) for i in self.items]

    async def poster(self, thumb):
        return b"\xff\xd8jpeg", "image/jpeg"


@pytest.fixture
def overseerr() -> MockOverseerr:
    with mock_overseerr() as server_:
        state = server_.state
        hocus = _movie(10, "Hocus Pocus", "1993", "/hocuspocus.jpg", None)
        casper = _movie(20, "Casper", "1995", "/casper.jpg", 3)
        state.search.update({"hocus": [hocus], "casper": [casper]})
        state.movie_details.update({
            10: {**hocus},
            20: {**casper},
            # Coming soon: an approved request, and its details for the title.
            693134: {**state.movie_details[693134], "mediaInfo": _media_record(693134, "movie", 3)},
        })
        state.request_lists = {
            "processing": [request_record(1, 693134, "movie", status=2, media_status=3)],
            "pending": [],
        }
        state.posters |= {"/hocuspocus.jpg", "/casper.jpg"}
        yield server_


@pytest.fixture
def house(app, admin_client, overseerr, monkeypatch):
    """Plex connected, Halloween on, Overseerr connected; the suggestions trimmed to
    the two the mock knows."""
    rows = app.state.ctx.seasons
    monkeypatch.setattr(rows, "library", StandInPlex())
    monkeypatch.setattr(rows, "_clock", lambda: date(2026, 10, 20))
    monkeypatch.setattr(tv_api, "seasonal", rows)
    admin_client.put("/api/tv-hub/seasons/plex",
                     json={"base_url": "http://plex.example.lan:32400", "token": "t"})
    assert admin_client.post(
        "/api/media/config", json={"base_url": overseerr.base_url, "api_key": DEFAULT_API_KEY}
    ).json()["ok"] is True
    seasons = admin_client.get("/api/tv-hub/seasons").json()["seasons"]
    for s in seasons:
        if s["id"] == "halloween":
            s["suggest"] = [{"title": "Hocus Pocus", "year": 1993},
                            {"title": "Casper", "year": 1995},
                            {"title": "Beetlejuice", "year": 1988}]
    saved = admin_client.put("/api/tv-hub/seasons", json={"seasons": seasons})
    assert saved.status_code == 200, saved.text
    return saved.json()


def tv_token(admin_client) -> str:
    return admin_client.post(
        "/api/tv-hub/tvs", json={"id": "den", "room": "den", "name": "Den"}
    ).json()["token"]


def test_the_client_reads_details_and_open_requests(app, overseerr) -> None:
    client = app.state.ctx.overseerr
    app.state.ctx.overseerr_config.save(overseerr.base_url, api_key=DEFAULT_API_KEY)

    details = asyncio.run(client.details("movie", 20))
    assert details["title"] == "Casper" and details["mediaInfo"]["status"] == 3
    records = asyncio.run(client.requests("processing", take=5))
    assert records[0]["media"]["tmdbId"] == 693134
    assert ("GET", "/api/v1/request?filter=processing&take=5&sort=added") in overseerr.requests
    with pytest.raises(OverseerrError) as refused:
        asyncio.run(client.requests("recentlyAdded"))
    assert refused.value.code == "rejected"
    with pytest.raises(OverseerrError):
        asyncio.run(client.details("person", 1))


def test_the_admin_sees_each_suggestion(house, admin_client) -> None:
    assert house["requests"]["configured"] is True and house["requests"]["error"] == ""
    halloween = next(p for p in house["preview"] if p["id"] == "halloween")
    assert halloween["suggested"] == [
        {"title": "Hocus Pocus", "year": 1993, "state": "requestable"},
        {"title": "Casper", "year": 1995, "state": "coming_soon"},
        {"title": "Beetlejuice", "year": 1988, "state": "in_plex"},
    ]
    assert "suggested" in {i["match"] for i in halloween["items"]}
    # The key stays where it was: never in the seasons' answer.
    assert DEFAULT_API_KEY not in admin_client.get("/api/tv-hub/seasons").text

    bad = admin_client.put("/api/tv-hub/seasons", json={"seasons": [
        {**house["seasons"][0], "suggest": [{"year": 1993}]}]})
    assert bad.status_code == 422 and "suggested title" in bad.json()["detail"]


def test_a_tv_requests_a_tile_and_every_tv_hears(house, admin_client, overseerr) -> None:
    token = tv_token(admin_client)
    tv = TestClient(server.create_tv_app())
    headers = {"x-device-token": token}

    row = tv.get("/api/tv/config", headers=headers).json()["seasonal"][0]
    tiles = [i for i in row["items"] if i.get("tmdb_id")]
    assert [(t["title"], t["request"]) for t in tiles] == [
        ("Hocus Pocus", "requestable"), ("Casper", "coming_soon")]

    assert tv.post("/api/tv/request", json={"tmdb_id": 10}).status_code == 401
    assert tv.post("/api/tv/request", json={"tmdb_id": 999}, headers=headers).status_code == 404
    out = tv.post("/api/tv/request", json={"tmdb_id": 10}, headers=headers)
    assert out.status_code == 200, out.text
    assert out.json() == {"ok": True, "request": "requested"}
    assert overseerr.media_requests == [{"mediaType": "movie", "mediaId": 10}]

    # Pressed again (or on another TV): said, not sent again.
    assert tv.post("/api/tv/request", json={"tmdb_id": 10}, headers=headers).json()["request"] \
        == "requested"
    assert len(overseerr.media_requests) == 1
    row = tv.get("/api/tv/config", headers=headers).json()["seasonal"][0]
    assert next(i for i in row["items"] if i.get("tmdb_id") == 10)["request"] == "requested"


def test_overseerr_away_is_said_to_the_tv(house, admin_client, overseerr) -> None:
    token = tv_token(admin_client)
    overseerr.fail_all = True
    out = TestClient(server.create_tv_app()).post(
        "/api/tv/request", json={"tmdb_id": 10}, headers={"x-device-token": token})
    assert out.status_code == 502


def test_a_tiles_poster_is_relayed(house, admin_client) -> None:
    token = tv_token(admin_client)
    tv = TestClient(server.create_tv_app())
    row = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["seasonal"][0]
    poster = next(i for i in row["items"] if i.get("tmdb_id") == 10)["poster"]
    assert poster == "/seerr/poster/hocuspocus.jpg"

    got = tv.get(poster, headers={"x-device-token": token})
    assert got.status_code == 200 and got.content.startswith(b"\xff\xd8")
    assert tv.get(poster).status_code == 401
    assert tv.get("/seerr/poster/not..a.poster", headers={"x-device-token": token}).status_code \
        == 404


def test_coming_soon_only_for_a_tv_that_shows_it(house, admin_client) -> None:
    token = tv_token(admin_client)
    tv = TestClient(server.create_tv_app())
    headers = {"x-device-token": token}
    assert tv.get("/api/tv/config", headers=headers).json()["coming_soon"] == []

    admin_client.put("/api/tv-hub/tvs/den/config", json={"coming_soon": True})
    soon = tv.get("/api/tv/config", headers=headers).json()["coming_soon"]
    assert [(s["title"], s["request"]) for s in soon] == [("Dune: Part Two", "coming_soon")]


def test_without_overseerr_a_tv_gets_the_plex_row_only(house, admin_client) -> None:
    admin_client.delete("/api/media/config")
    # The Seasons page asks for a fresh look-up when the connection changes.
    view = admin_client.post("/api/tv-hub/seasons/requests").json()
    assert view["requests"]["configured"] is False
    halloween = next(p for p in view["preview"] if p["id"] == "halloween")
    assert {s["state"] for s in halloween["suggested"]} == {"no_requests", "in_plex"}
    token = tv_token(admin_client)
    admin_client.put("/api/tv-hub/tvs/den/config", json={"coming_soon": True})
    tv = TestClient(server.create_tv_app())

    bundle = tv.get("/api/tv/config", headers={"x-device-token": token}).json()
    assert bundle["coming_soon"] == []
    assert all(set(i) == {"rating_key", "title", "year", "type", "poster"}
               for i in bundle["seasonal"][0]["items"])
    assert "4" not in {i["rating_key"] for i in bundle["seasonal"][0]["items"]}
    assert tv.post("/api/tv/request", json={"tmdb_id": 10},
                   headers={"x-device-token": token}).status_code == 404
