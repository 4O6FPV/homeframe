"""Seerr requests end to end: Home Assistant's `request_media` through the
integration API (automation layer, scope `media`, audit trail), and a TV's
Search section through the TVs' listener. Seerr is a stand-in behind
httpx.MockTransport (tests/doubles/fake_seerr.py): nothing leaves the process
and nothing is requested for real."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from homeframe.overseerr.requesting import requests_of
from homeframe.tv import server, tv_api
from tests.conftest import without_session
from tests.doubles.fake_seerr import API_KEY, BASE_URL, FakeSeerr, movie, show, show_details


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture
def seerr(app, monkeypatch) -> FakeSeerr:
    fake = FakeSeerr()
    dune_two = movie(693134, "Dune: Part Two", 2024, popularity=400.0)
    fake.searches.update({
        "dune part two": [dune_two],
        "dune": [movie(438631, "Dune", 2021, popularity=180.0),
                 movie(841, "Dune", 1984, popularity=40.0), dune_two],
        "oppenheimer": [movie(872585, "Oppenheimer", 2023, status=5, rating_key="42")],
        "the bear": [show(136315, "The Bear", 2022, status=4, popularity=200.0)],
    })
    fake.details[("tv", 136315)] = show_details(fake.searches["the bear"][0],
                                                 {1: 5, 2: None, 3: None})
    ctx = app.state.ctx
    ctx.overseerr_config.save(BASE_URL, api_key=API_KEY, verified=True)
    monkeypatch.setattr(ctx.overseerr, "_transport", fake.transport)
    monkeypatch.setattr(tv_api, "seerr", requests_of(ctx))
    return fake


def integration_token(admin_client) -> str:
    return admin_client.post("/api/integration/tokens",
                             json={"name": "Home Assistant"}).json()["token"]


def test_home_assistant_requests_by_name_and_it_is_audited(admin_client, app, seerr) -> None:
    token = integration_token(admin_client)
    with without_session(admin_client) as raw:
        def ask(**body):
            out = raw.post("/api/integration/v1/request_media", json=body,
                           headers={"Authorization": f"Bearer {token}"})
            assert out.status_code == 200, out.text
            return out.json()

        unclear = ask(title="Dune")
        assert unclear["outcome"] == "ambiguous" and seerr.requested == []
        assert unclear["speech"] == "I found 2 matches for Dune; which year? 2021 or 1984?"
        assert [c["year"] for c in unclear["candidates"]] == [2021, 1984]

        done = ask(title="Dune Part Two")
        assert done["speech"] == "Requested Dune: Part Two (2024)."
        assert seerr.requested == [{"mediaType": "movie", "mediaId": 693134}]

        have = ask(title="Oppenheimer")
        assert have["outcome"] == "in_plex" and len(seerr.requested) == 1

        bad = raw.post("/api/integration/v1/request_media", json={"title": ""},
                       headers={"Authorization": f"Bearer {token}"})
        assert bad.status_code == 422

    trail = [e for e in app.state.ctx.audit.tail(30)
             if e["action"] == "automation.request_media"]
    # The trail's tail is newest first.
    assert [e["outcome"] for e in trail] == ["in_plex", "requested", "ambiguous"]
    assert all(e["detail"]["via"] == "integration" for e in trail)


def test_an_api_key_needs_the_media_scope(admin_client, seerr) -> None:
    plain = admin_client.post("/api/automation/keys", json={"name": "Script"}).json()
    media = admin_client.post("/api/automation/keys",
                              json={"name": "Assistant", "scopes": ["media"]}).json()
    with without_session(admin_client) as raw:
        refused = raw.post("/api/automation/v1/actions/request_media", json={"title": "Dune"},
                           headers={"Authorization": f"Bearer {plain['token']}"})
        assert refused.status_code == 403 and "media" in refused.json()["detail"]
        ok = raw.post("/api/automation/v1/actions/request_media",
                      json={"title": "Dune", "year": 1984},
                      headers={"Authorization": f"Bearer {media['token']}"})
        assert ok.status_code == 200 and ok.json()["outcome"] == "requested"
    assert seerr.requested == [{"mediaType": "movie", "mediaId": 841}]


def test_a_kid_speaker_is_refused_through_the_integration(admin_client, app, seerr,
                                                          monkeypatch) -> None:
    kid = SimpleNamespace(id="sam", entity_id="", display_name="Sam", kid=True)
    monkeypatch.setattr(app.state.ctx.people, "get",
                        lambda pid: kid if pid == "sam" else None)
    token = integration_token(admin_client)
    with without_session(admin_client) as raw:
        out = raw.post("/api/integration/v1/request_media",
                       json={"title": "Dune Part Two", "person": "sam"},
                       headers={"Authorization": f"Bearer {token}"}).json()
    assert out["outcome"] == "not_permitted" and "adult" in out["speech"]
    assert seerr.requested == []
    [entry] = [e for e in app.state.ctx.audit.tail(10)
               if e["action"] == "automation.request_media"]
    assert entry["outcome"] == "not_permitted"


def tv_token(admin_client) -> str:
    return admin_client.post(
        "/api/tv-hub/tvs", json={"id": "den", "room": "den", "name": "Den"}
    ).json()["token"]


def test_a_tvs_search_section_and_its_request(admin_client, seerr) -> None:
    token = tv_token(admin_client)
    tv = TestClient(server.create_tv_app())
    headers = {"x-device-token": token}
    config = tv.get("/api/tv/config", headers=headers).json()
    assert config["seerr"] == {"search": True, "request": True, "why": ""}

    assert tv.get("/api/tv/seerr/search", params={"q": "dune"}).status_code == 401
    # Not shown by a search yet: refused.
    early = tv.post("/api/tv/seerr/request", headers=headers,
                    json={"media_type": "movie", "tmdb_id": 693134})
    assert early.status_code == 404 and seerr.requested == []

    found = tv.get("/api/tv/seerr/search", params={"q": "the bear"}, headers=headers).json()
    assert found["request"] is True
    [bear] = found["results"]
    assert (bear["type"], bear["status"], bear["poster"]) == (
        "show", "partial", "/seerr/poster/t136315.jpg")
    seasons = tv.get("/api/tv/seerr/show/136315", headers=headers).json()["seasons"]
    assert [(s["number"], s["state"]) for s in seasons] == [
        (1, "available"), (2, "requestable"), (3, "requestable")]
    out = tv.post("/api/tv/seerr/request", headers=headers,
                  json={"media_type": "tv", "tmdb_id": 136315})
    assert out.status_code == 200, out.text
    assert out.json()["request"] == "requested"
    # "All seasons": the ones not in Plex already.
    assert seerr.requested == [{"mediaType": "tv", "mediaId": 136315, "seasons": [2, 3]}]


def test_without_seerr_the_section_is_hidden(admin_client, app, seerr) -> None:
    app.state.ctx.overseerr_config.clear()
    token = tv_token(admin_client)
    tv = TestClient(server.create_tv_app())
    headers = {"x-device-token": token}
    assert tv.get("/api/tv/config", headers=headers).json()["seerr"]["search"] is False
    assert tv.get("/api/tv/seerr/search", params={"q": "dune"}, headers=headers).status_code \
        == 404


def test_seerr_away_is_said_to_the_tv(admin_client, seerr) -> None:
    token = tv_token(admin_client)
    seerr.down = True
    out = TestClient(server.create_tv_app()).get(
        "/api/tv/seerr/search", params={"q": "dune"}, headers={"x-device-token": token})
    assert out.status_code == 502


def test_a_kid_tv_and_a_guest_person_through_the_real_permissions(admin_client, app,
                                                                  seerr) -> None:
    """With the permissions service (docs/PERMISSIONS.md): a Kid TV sees the section and is
    refused, and a Guest person's voice request is never sent."""
    from homeframe.permissions.model import Assignment, PermissionsConfig

    ctx = app.state.ctx
    ctx.permissions.save(PermissionsConfig(
        screens={"tv:den": Assignment(profile="kid")},
        people={"person_robin": Assignment(profile="guest")},
    ))
    token = tv_token(admin_client)
    tv = TestClient(server.create_tv_app())
    headers = {"x-device-token": token}
    assert tv.get("/api/tv/config", headers=headers).json()["seerr"] == {
        "search": True, "request": False, "why": "Ask an adult"}
    tv.get("/api/tv/seerr/search", params={"q": "dune part two"}, headers=headers)
    refused = tv.post("/api/tv/seerr/request", headers=headers,
                      json={"media_type": "movie", "tmdb_id": 693134})
    assert refused.status_code == 403
    assert refused.json()["detail"]["error"] == "Ask an adult"

    hook = integration_token(admin_client)
    with without_session(admin_client) as raw:
        out = raw.post("/api/integration/v1/request_media",
                       json={"title": "Dune Part Two", "person": "person.robin"},
                       headers={"Authorization": f"Bearer {hook}"}).json()
    assert out["outcome"] == "not_permitted"
    assert seerr.requested == []
