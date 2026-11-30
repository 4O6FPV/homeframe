"""The TVs' Plex rows from a house publisher, end to end (seasons/feeds.py).

They used to be files in Home Assistant's `www/`, which anyone can download:
now the publisher sends them with an integration token, a TV reads them back
with its device token, and the artwork comes from Plex through the server.
Plex is a stand-in (no network).
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from homeframe.seasons.plex import PlexError
from homeframe.tv import server, tv_api


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


class StandInPlex:
    def __init__(self) -> None:
        self.asked: list[tuple[str, int, int, int | None]] = []
        self.down = False

    async def image(self, source, width, height, *, quality=None):
        self.asked.append((source, width, height, quality))
        if self.down:
            raise PlexError("Could not reach Plex", code="unreachable")
        return b"\xff\xd8" + source.encode(), "image/jpeg"


@pytest.fixture
def plex(app, monkeypatch) -> StandInPlex:
    stand_in = StandInPlex()
    feeds = app.state.ctx.plex_feeds
    monkeypatch.setattr(feeds, "library", stand_in)
    # What TvRuntime binds at startup (tv/server.py).
    monkeypatch.setattr(tv_api, "plex_feeds", feeds)
    return stand_in


@pytest.fixture
def tv() -> TestClient:
    return TestClient(server.create_tv_app())


def _publisher(admin) -> dict[str, str]:
    made = admin.post("/api/integration/tokens", json={"name": "Plex publisher"})
    assert made.status_code == 201, made.text
    return {"Authorization": f"Bearer {made.json()['token']}"}


def _tv_token(admin) -> dict[str, str]:
    r = admin.post("/api/tv-hub/tvs", json={"id": "office", "room": "office", "name": "Office"})
    assert r.status_code == 200, r.text
    return {"x-device-token": r.json()["token"]}


def test_the_publishers_rows_reach_a_tv_as_sent(admin_client, tv, plex) -> None:
    rows = {"continue": [{"rating_key": "12", "title": "A Film",
                          "poster": "/plex/image/12/poster"}], "watchlist": []}

    sent = admin_client.put("/api/integration/v1/plex/feed/rows", json=rows,
                            headers=_publisher(admin_client))

    assert sent.status_code == 200, sent.text
    got = tv.get("/api/tv/plex/feed/rows", headers=_tv_token(admin_client))
    assert got.status_code == 200
    assert got.json() == rows
    assert got.headers["cache-control"] == "no-store"


def test_only_the_integration_token_writes_and_only_a_tv_reads(admin_client, tv, plex) -> None:
    assert admin_client.put("/api/integration/v1/plex/feed/rows", json={},
                            headers={"Authorization": "Bearer nope"}).status_code == 401
    admin_client.put("/api/integration/v1/plex/feed/rows", json={"a": 1},
                     headers=_publisher(admin_client))

    assert tv.get("/api/tv/plex/feed/rows").status_code == 401
    assert tv.get("/api/tv/plex/feed/rows",
                  headers={"x-device-token": "not-a-tv"}).status_code == 401
    assert tv.get("/plex/image/12/poster").status_code == 401


def test_a_feed_is_a_known_name_and_a_json_object(admin_client, tv, plex) -> None:
    auth = _publisher(admin_client)
    put = admin_client.put

    assert put("/api/integration/v1/plex/feed/secrets", json={}, headers=auth).status_code == 404
    assert put("/api/integration/v1/plex/feed/search-XYZ", json={}, headers=auth).status_code == 404
    assert put("/api/integration/v1/plex/feed/new", json=[1, 2], headers=auth).status_code == 422
    assert put("/api/integration/v1/plex/feed/new", content=b"not json",
               headers=auth).status_code == 422
    big = {"x": "a" * (600 * 1024)}
    assert put("/api/integration/v1/plex/feed/new", json=big, headers=auth).status_code == 413
    assert tv.get("/api/tv/plex/feed/new", headers=_tv_token(admin_client)).status_code == 404


def test_search_results_are_kept_by_the_tvs_id_and_only_the_latest_few(
    admin_client, tv, plex
) -> None:
    auth = _publisher(admin_client)
    for i in range(25):
        sid = f"search-{i:016x}"
        r = admin_client.put(f"/api/integration/v1/plex/feed/{sid}",
                             json={"results": [{"title": str(i)}]}, headers=auth)
        assert r.status_code == 200, r.text
        os.utime(tv_api.plex_feeds._feeds / f"{sid}.json", (1000 + i, 1000 + i))

    admin_client.put("/api/integration/v1/plex/feed/search-ffffffffffffffff",
                     json={"results": []}, headers=auth)

    kept = sorted(p.name for p in tv_api.plex_feeds._feeds.glob("search-*.json"))
    assert len(kept) <= 20
    assert "search-ffffffffffffffff.json" in kept
    assert "search-0000000000000000.json" not in kept
    got = tv.get("/api/tv/plex/feed/search-ffffffffffffffff", headers=_tv_token(admin_client))
    assert got.json() == {"results": []}


def test_artwork_comes_from_plex_once_at_the_tvs_size(admin_client, tv, plex) -> None:
    headers = _tv_token(admin_client)

    poster = tv.get("/plex/image/12/poster", headers=headers)
    again = tv.get("/plex/image/12/poster", headers=headers)
    art = tv.get("/plex/image/12/art", params={"t": headers["x-device-token"]})

    assert poster.status_code == again.status_code == art.status_code == 200
    assert poster.headers["content-type"] == "image/jpeg"
    assert poster.content == b"\xff\xd8/library/metadata/12/thumb"
    assert plex.asked == [("/library/metadata/12/thumb", 300, 450, None),
                          ("/library/metadata/12/art", 1280, 720, 80)]


def test_artwork_is_only_a_rating_keys_poster_or_backdrop(admin_client, tv, plex) -> None:
    headers = _tv_token(admin_client)

    assert tv.get("/plex/image/12/banner", headers=headers).status_code == 404
    assert tv.get("/plex/image/..%2Fx/poster", headers=headers).status_code == 404
    assert tv.get("/plex/image/abc/poster", headers=headers).status_code == 404
    assert plex.asked == []


def test_plex_down_is_a_404_but_a_kept_copy_still_shows(
    admin_client, tv, plex, monkeypatch
) -> None:
    headers = _tv_token(admin_client)
    plex.down = True
    assert tv.get("/plex/image/7/poster", headers=headers).status_code == 404

    plex.down = False
    assert tv.get("/plex/image/7/poster", headers=headers).status_code == 200
    # A week later Plex is down again: yesterday's copy beats a hole.
    feeds = tv_api.plex_feeds
    monkeypatch.setattr(feeds, "_clock", lambda: 10**10)
    plex.down = True
    assert tv.get("/plex/image/7/poster", headers=headers).status_code == 200


# --- Homeframe building the rows itself (seasons/rows_source.py) -----------------------


def test_set_to_homeframe_a_publishers_rows_are_noted_not_kept(admin_client, tv, plex, app) -> None:
    chosen = admin_client.put("/api/tv-hub/seasons/plex-rows", json={"source": "homeframe"})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["plex_rows"]["source"] == "homeframe"

    sent = admin_client.put("/api/integration/v1/plex/feed/rows", json={"continue": []},
                            headers=_publisher(admin_client))

    assert sent.status_code == 200 and sent.json()["kept"] is False
    assert tv.get("/api/tv/plex/feed/rows", headers=_tv_token(admin_client)).status_code == 404
    assert app.state.ctx.plex_feeds.publisher_at() > 0, "the admin can say one is running"
    assert admin_client.put("/api/tv-hub/seasons/plex-rows",
                            json={"source": "nobody"}).status_code == 422


def test_while_homeframe_builds_a_tv_gets_its_new_in_plex_entity_and_plex_menus(
    admin_client, tv, app, monkeypatch
) -> None:
    rows = app.state.ctx.plex_rows
    monkeypatch.setattr(tv_api, "plex_rows", rows)
    headers = _tv_token(admin_client)

    cfg = tv.get("/api/tv/config", headers=headers).json()["config"]
    assert "tv_plex_search" not in cfg["hooks"], "no Plex set up: nothing is offered"

    monkeypatch.setattr(rows, "plex_configured", lambda: True)
    cfg = tv.get("/api/tv/config", headers=headers).json()["config"]
    assert cfg["entities"]["plex_new"] == "sensor.homeframe_plex_new"
    assert cfg["hooks"]["tv_plex_search"] == cfg["hooks"]["tv_plex_action"] == "builtin"
    assert "builtin" not in tv_api.hook_scripts(), "never a script a TV may run"

    monkeypatch.setattr(tv_api, "ha_hooks", lambda: {"tv_plex_search": "script.find"})
    admin_client.put("/api/tv-hub/tvs/office/config",
                     json={"entities": {"plex_new": "sensor.plex_new_unwatched"}})
    cfg = tv.get("/api/tv/config", headers=headers).json()["config"]
    assert cfg["entities"]["plex_new"] == "sensor.plex_new_unwatched", "the TV's choice is kept"
    assert cfg["hooks"]["tv_plex_search"] == "script.find", "the house's script wins"
