"""The seasonal Plex rows end to end: the admin's Seasons settings, a TV's config
carrying today's row, and its posters. Plex is a stand-in (no network)."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from homeframe.seasons.plex import PlexError
from homeframe.tv import server, tv_api


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


def film(key: str, title: str, **extra) -> dict:
    return {"rating_key": key, "type": "movie", "title": title, "year": 1990, "summary": "",
            "genres": [], "labels": [], "collections": [], "watched": False,
            "thumb": f"/library/metadata/{key}/thumb/1", **extra}


class StandInPlex:
    def __init__(self) -> None:
        self.token_ok = True
        self.items = [film("1", "The Haunted Mill"), film("2", "Ghost Ship Party"),
                      film("3", "Midnight Creature", genres=["Horror"]), film("4", "Garden Days"),
                      film("5", "A Christmas Wish")]

    async def identity(self):
        if not self.token_ok:
            raise PlexError("Plex refused the token", code="invalid_token")
        return {"name": "Example Plex", "version": "1.40.0"}

    async def scan(self, *, collections, labels):
        return [dict(i) for i in self.items]

    async def poster(self, thumb):
        return b"\xff\xd8jpeg", "image/jpeg"


@pytest.fixture
def plex(app, monkeypatch) -> StandInPlex:
    stand_in = StandInPlex()
    rows = app.state.ctx.seasons
    monkeypatch.setattr(rows, "library", stand_in)
    monkeypatch.setattr(rows, "_clock", lambda: date(2026, 10, 20))
    # What TvRuntime binds at startup (tv/server.py).
    monkeypatch.setattr(tv_api, "seasonal", rows)
    return stand_in


def test_the_built_in_seasons_before_plex_is_set_up(admin_client, plex) -> None:
    body = admin_client.get("/api/tv-hub/seasons").json()

    ids = [s["id"] for s in body["seasons"]]
    assert ids[:3] == ["halloween", "thanksgiving", "christmas"]
    assert body["plex"] == {"base_url": "", "has_token": False, "configured": False}
    assert body["date"] == "2026-10-20"
    halloween = next(p for p in body["preview"] if p["id"] == "halloween")
    assert halloween["active"] is True and halloween["shown"] is False and halloween["matched"] == 0


def test_connecting_plex_reads_the_library_and_the_token_stays_secret(admin_client, plex) -> None:
    out = admin_client.put(
        "/api/tv-hub/seasons/plex",
        json={"base_url": "http://plex.example.lan:32400/", "token": "secret-plex-token"},
    )

    assert out.status_code == 200, out.text
    body = out.json()
    assert body["ok"] is True and body["server"]["name"] == "Example Plex"
    assert body["plex"] == {
        "base_url": "http://plex.example.lan:32400",
        "has_token": True,
        "configured": True,
    }
    assert body["library"]["items"] == 5
    assert "secret-plex-token" not in out.text
    halloween = next(p for p in body["preview"] if p["id"] == "halloween")
    assert halloween["shown"] is True
    assert sorted(i["rating_key"] for i in halloween["items"]) == ["1", "2", "3"]
    assert {i["why"] for i in halloween["items"]} == {
        "title: Haunted",
        "title: Ghost",
        "genre: Horror",
    }

    # A preview of another day: Christmas has one title, too few for a row.
    december = admin_client.get("/api/tv-hub/seasons?date=2026-12-10").json()
    christmas = next(p for p in december["preview"] if p["id"] == "christmas")
    assert christmas["active"] is True and christmas["matched"] == 1 and christmas["shown"] is False


def test_a_refused_token_is_said(admin_client, plex) -> None:
    plex.token_ok = False
    body = admin_client.put(
        "/api/tv-hub/seasons/plex",
        json={"base_url": "http://plex.example.lan:32400", "token": "wrong"},
    ).json()
    assert body["ok"] is False and "refused" in body["error"]
    assert (
        admin_client.put("/api/tv-hub/seasons/plex", json={"base_url": "plex:32400"}).status_code
        == 422
    )


def test_editing_seasons_and_the_title_search(admin_client, plex) -> None:
    admin_client.put(
        "/api/tv-hub/seasons/plex", json={"base_url": "http://plex.example.lan:32400", "token": "t"}
    )
    seasons = admin_client.get("/api/tv-hub/seasons").json()["seasons"]
    halloween = next(s for s in seasons if s["id"] == "halloween")
    halloween["exclude"] = [{"rating_key": "3", "title": "Midnight Creature", "year": 1990}]
    halloween["include"] = [{"rating_key": "4", "title": "Garden Days", "year": 1990}]
    halloween["title"] = "Spooky season"
    seasons.append(
        {
            "id": "harvest",
            "name": "Harvest",
            "window": {"kind": "fixed", "start": "09-01", "end": "09-30"},
            "keywords": ["Garden"],
        }
    )

    saved = admin_client.put("/api/tv-hub/seasons", json={"seasons": seasons})
    assert saved.status_code == 200, saved.text
    preview = next(p for p in saved.json()["preview"] if p["id"] == "halloween")
    assert [i["rating_key"] for i in preview["items"]][0] == "4"  # pinned leads
    assert "3" not in [i["rating_key"] for i in preview["items"]]
    assert preview["title"] == "Spooky season"
    assert saved.json()["seasons"][-1]["id"] == "harvest"

    bad = admin_client.put(
        "/api/tv-hub/seasons",
        json={"seasons": [{"id": "x", "name": "X", "window": {"kind": "moon"}}]},
    )
    assert bad.status_code == 422 and "window" in bad.json()["detail"]

    hits = admin_client.get("/api/tv-hub/seasons/search?q=ghost").json()
    assert hits == [{"rating_key": "2", "title": "Ghost Ship Party", "year": 1990, "type": "movie"}]


def test_a_tv_gets_todays_row_and_its_posters(admin_client, plex) -> None:
    admin_client.put(
        "/api/tv-hub/seasons/plex", json={"base_url": "http://plex.example.lan:32400", "token": "t"}
    )
    token = admin_client.post(
        "/api/tv-hub/tvs", json={"id": "den", "room": "den", "name": "Den"}
    ).json()["token"]
    tv = TestClient(server.create_tv_app())

    bundle = tv.get("/api/tv/config", headers={"x-device-token": token}).json()
    assert [r["title"] for r in bundle["seasonal"]] == ["For Halloween"]
    item = bundle["seasonal"][0]["items"][0]
    assert set(item) == {"rating_key", "title", "year", "type", "poster"}

    poster = tv.get(item["poster"], headers={"x-device-token": token})
    assert poster.status_code == 200 and poster.content.startswith(b"\xff\xd8")
    assert tv.get(item["poster"]).status_code == 401
    assert tv.get("/plex/poster/999", headers={"x-device-token": token}).status_code == 404


def test_out_of_season_a_tv_gets_no_row(admin_client, plex, app, monkeypatch) -> None:
    admin_client.put(
        "/api/tv-hub/seasons/plex", json={"base_url": "http://plex.example.lan:32400", "token": "t"}
    )
    monkeypatch.setattr(app.state.ctx.seasons, "_clock", lambda: date(2026, 8, 10))
    token = admin_client.post(
        "/api/tv-hub/tvs", json={"id": "den", "room": "den", "name": "Den"}
    ).json()["token"]

    bundle = (
        TestClient(server.create_tv_app())
        .get("/api/tv/config", headers={"x-device-token": token})
        .json()
    )
    assert bundle["seasonal"] == []
