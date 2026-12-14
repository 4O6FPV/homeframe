"""YouTube on wall screens over its routes (api/youtube.py, #265): off until
the household turns it on, a link from one screen to another, the recent row,
and the admin's key, which is never sent back."""

from __future__ import annotations

import httpx

from homeframe.media.youtube import API_KEY
from tests.conftest import AdminClient, without_session
from tests.integration.test_wallwatch_api import VIDEO, as_panel, kitchen, patch, screen  # noqa: F401

KEY = "household-key-0123456789"


def turn_on(admin: AdminClient) -> None:
    switched = admin.put("/api/features/youtube_wall", json={"enabled": True})
    assert switched.status_code == 200, switched.text


def fake_youtube(admin: AdminClient, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    admin.raw.app.state.ctx.youtube._transport = httpx.MockTransport(answer)  # noqa: SLF001
    return seen


def test_it_is_off_until_the_household_turns_it_on(
    admin_client: AdminClient, kitchen: str  # noqa: F811
) -> None:
    assert admin_client.raw.app.state.ctx.youtube.enabled() is False
    with without_session(admin_client) as raw:
        headers = as_panel(raw, kitchen)
        assert raw.get("/api/media/youtube", headers=headers).json() == {
            "on": False, "search": False, "screens": [], "recent": [], "here": False}
        refused = raw.post("/api/media/youtube/play", json={"url": VIDEO}, headers=headers)
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "youtube_feature_off"
        searched = raw.get("/api/media/youtube/search", params={"q": "dj set"}, headers=headers)
        assert searched.status_code == 409
    assert admin_client.get("/api/media/youtube/config").json()["recent"] == 0


def test_a_screen_plays_a_link_on_itself_and_a_phone_sends_one_to_it(
    admin_client: AdminClient, kitchen: str  # noqa: F811
) -> None:
    turn_on(admin_client)
    phone = screen(admin_client, "phone")
    ctx = admin_client.raw.app.state.ctx
    got: list[dict] = []
    ctx.directives.subscribe("kitchen", got.append)
    with without_session(admin_client) as raw:
        here = raw.get("/api/media/youtube", headers=as_panel(raw, kitchen)).json()
        assert here["on"] is True and here["here"] is True and here["search"] is False
        assert here["screens"] == [{"id": "kitchen", "name": "Kitchen", "here": True}]
        played = raw.post("/api/media/youtube/play", headers=as_panel(raw, kitchen),
                          json={"url": f"https://youtu.be/{VIDEO}?t=5"})
        assert played.status_code == 200, played.text

        there = raw.get("/api/media/youtube", headers=as_panel(raw, phone)).json()
        assert there["here"] is False
        assert there["screens"] == [{"id": "kitchen", "name": "Kitchen", "here": False}]
        sent = raw.post("/api/media/youtube/play", headers=as_panel(raw, phone), json={
            "url": VIDEO, "screen": "kitchen", "title": "A DJ Set", "channel": "Some Channel",
            "live": True})
        assert sent.status_code == 200, sent.text
        # The phone cannot play one itself, and is told so.
        refused = raw.post("/api/media/youtube/play", json={"url": VIDEO},
                           headers=as_panel(raw, phone))
        assert refused.status_code == 409 and refused.json()["detail"]["code"] == "not_capable"
        refused = raw.post("/api/media/youtube/play", headers=as_panel(raw, phone),
                           json={"url": "https://example.com/v", "screen": "kitchen"})
        assert refused.status_code == 422 and refused.json()["detail"]["code"] == "not_youtube"

        assert [d["item"] for d in got] == [
            {"kind": "youtube", "video_id": VIDEO, "start_s": 5},
            {"kind": "youtube", "video_id": VIDEO, "start_s": 0, "title": "A DJ Set", "live": True},
        ]
        row = raw.get("/api/media/youtube", headers=as_panel(raw, phone)).json()["recent"]
        assert row == [
            {"video_id": VIDEO, "title": "A DJ Set", "channel": "Some Channel", "live": True}]

        # The screen's player says the title of what it plays: the row takes it.
        raw.post("/api/media/here/state", headers=as_panel(raw, kitchen), json={
            "kind": "youtube", "state": "playing", "title": "A DJ Set (Live)", "position_s": 3,
            "duration_s": 0, "volume": 35, "muted": False})
        row = raw.get("/api/media/youtube", headers=as_panel(raw, phone)).json()["recent"]
        assert row[0]["title"] == "A DJ Set (Live)"

        cleared = raw.delete("/api/media/youtube/recent", headers=as_panel(raw, phone))
        assert cleared.status_code == 200
        assert raw.get("/api/media/youtube", headers=as_panel(raw, phone)).json()["recent"] == []


def test_the_admins_own_send_also_lands_in_the_row_once_the_feature_is_on(
    admin_client: AdminClient, kitchen: str  # noqa: F811
) -> None:
    ctx = admin_client.raw.app.state.ctx
    ctx.directives.subscribe("kitchen", lambda _d: None)
    assert admin_client.post("/api/panels/kitchen/watch", json={"url": VIDEO}).status_code == 200
    assert ctx.youtube.recent() == []
    turn_on(admin_client)
    assert admin_client.post("/api/panels/kitchen/watch", json={"url": VIDEO}).status_code == 200
    assert [row["video_id"] for row in ctx.youtube.recent()] == [VIDEO]


def test_the_key_is_checked_kept_as_a_secret_and_never_sent_back(
    admin_client: AdminClient, kitchen: str  # noqa: F811
) -> None:
    turn_on(admin_client)
    ctx = admin_client.raw.app.state.ctx
    seen = fake_youtube(admin_client, lambda request: httpx.Response(
        400, json={"error": {"errors": [{"reason": "keyInvalid"}]}}))
    refused = admin_client.post("/api/media/youtube/config", json={"api_key": KEY})
    assert refused.status_code == 502 and refused.json()["detail"]["code"] == "bad_key"
    assert ctx.secrets.get(API_KEY) is None

    seen = fake_youtube(admin_client, lambda request: httpx.Response(200, json={"items": [
        {"id": {"videoId": VIDEO}, "snippet": {"title": "A DJ Set", "channelTitle": "Ch",
                                                "liveBroadcastContent": "none"}}]}))
    saved = admin_client.post("/api/media/youtube/config", json={"api_key": KEY})
    assert saved.status_code == 200 and saved.json() == {"enabled": True, "key_set": True}
    assert seen[0].url.path == "/youtube/v3/videos"
    assert ctx.secrets.get(API_KEY) == KEY
    assert KEY not in admin_client.get("/api/media/youtube/config").text

    with without_session(admin_client) as raw:
        headers = as_panel(raw, kitchen)
        status = raw.get("/api/media/youtube", headers=headers)
        assert status.json()["search"] is True and KEY not in status.text
        found = raw.get("/api/media/youtube/search", params={"q": "dj set"}, headers=headers)
        assert found.status_code == 200 and KEY not in found.text
        assert found.json()["results"] == [
            {"video_id": VIDEO, "title": "A DJ Set", "channel": "Ch", "live": False,
             "thumbnail": None}]
        # A screen cannot read or set the key.
        assert raw.get("/api/media/youtube/config", headers=headers).status_code in (401, 403)
        tried = raw.post("/api/media/youtube/config", json={"api_key": KEY}, headers=headers)
        assert tried.status_code in (401, 403)

    assert admin_client.delete("/api/media/youtube/config").json()["key_set"] is False
    assert ctx.secrets.get(API_KEY) is None


def test_a_search_picture_comes_through_the_server_and_no_other_address_does(
    admin_client: AdminClient, kitchen: str  # noqa: F811
) -> None:
    """#240: the screens load a result's picture from this server, which fetches
    only YouTube's pictures of a video: it is no open proxy."""
    picture = f"https://i.ytimg.com/vi/{VIDEO}/mqdefault.jpg"
    with without_session(admin_client) as raw:
        off = raw.get("/api/media/youtube/picture", params={"url": picture},
                      headers=as_panel(raw, kitchen))
        assert off.status_code == 409
    turn_on(admin_client)
    seen = fake_youtube(admin_client, lambda request: httpx.Response(
        200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"}))
    with without_session(admin_client) as raw:
        headers = as_panel(raw, kitchen)
        got = raw.get("/api/media/youtube/picture", params={"url": picture}, headers=headers)
        assert got.status_code == 200 and got.content == b"\xff\xd8jpeg"
        assert got.headers["content-type"] == "image/jpeg"
        for other in ("https://example.com/a.jpg", "http://127.0.0.1:8000/api/panels",
                      f"https://i.ytimg.com.example.com/vi/{VIDEO}/mqdefault.jpg"):
            refused = raw.get("/api/media/youtube/picture", params={"url": other},
                              headers=headers)
            assert refused.status_code == 422, other
            assert refused.json()["detail"]["code"] == "not_a_picture"
        # Nobody signed in gets nothing.
        assert raw.get("/api/media/youtube/picture", params={"url": picture}).status_code in (
            401, 403)
    assert [str(r.url) for r in seen] == [picture]


def test_a_play_tells_the_screen_whether_the_video_has_captions(
    admin_client: AdminClient, kitchen: str  # noqa: F811
) -> None:
    turn_on(admin_client)
    ctx = admin_client.raw.app.state.ctx
    got: list[dict] = []
    ctx.directives.subscribe("kitchen", got.append)
    ctx.secrets.set(API_KEY, KEY)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/videos"):
            return httpx.Response(200, json={"items": [
                {"id": VIDEO, "contentDetails": {"caption": "false"}}]})
        return httpx.Response(200, json={"items": []})

    seen = fake_youtube(admin_client, answer)
    with without_session(admin_client) as raw:
        played = raw.post("/api/media/youtube/play", headers=as_panel(raw, kitchen),
                          json={"url": VIDEO})
        assert played.status_code == 200, played.text
    assert got[-1]["item"]["captions"] is False
    assert [r.url.path for r in seen] == ["/youtube/v3/videos", "/youtube/v3/captions"]
