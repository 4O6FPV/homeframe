"""The music endpoints.

The thing worth protecting hardest is that the token never comes back out.
Everything else here is about telling two failures apart: a token the server
rejects sends somebody to the settings page, an unreachable server sends them
to check whether a container is running, and a single "music unavailable"
sends them to the wrong one half the time.
"""

from __future__ import annotations

import pytest

from homeframe.music.client import MusicError
from tests.conftest import AdminClient, without_session

TOKEN = "eyJhbGciOi.not-a-real-one.signature"


class FakeMusic:
    """Stands in for the client, without a socket."""

    def __init__(self) -> None:
        self.searched: list[tuple] = []
        self.played: list[dict] = []
        self.commands: list[str] = []
        self.closed = 0
        self.raises: MusicError | None = None
        self.server_info = {"server_version": "2.9.0b9"}

    async def close(self):
        self.closed += 1

    async def command(self, command, args=None):
        self.commands.append(command)
        if self.raises:
            raise self.raises
        return []

    async def search(self, query, *, limit=8, kinds=None):
        if self.raises:
            raise self.raises
        self.searched.append((query, limit, kinds))
        return {"query": query, "results": {"tracks": [{"name": "Birdland", "uri": "u"}]}}

    async def players(self):
        if self.raises:
            raise self.raises
        return [{"id": "kitchen", "name": "Kitchen", "available": True, "playing": False}]

    async def play(self, uri, player_id, *, enqueue="replace", radio_mode=False):
        if self.raises:
            raise self.raises
        self.played.append({"uri": uri, "player_id": player_id, "enqueue": enqueue})

    async def play_group(self, uri, player_ids, *, enqueue="replace", radio_mode=False):
        if self.raises:
            raise self.raises
        self.played.append({"uri": uri, "player_ids": list(player_ids), "enqueue": enqueue})


@pytest.fixture
def music(app):
    fake = FakeMusic()
    app.state.ctx.music = fake
    return fake


# --- the token --------------------------------------------------------------


def test_the_token_never_comes_back_out(admin_client: AdminClient, music) -> None:
    # The one thing that must hold however the rest of this changes. A long-
    # lived token in an API response ends up in a browser cache, a screenshot,
    # or a pasted issue.
    admin_client.put("/api/music/config",
                     json={"base_url": "http://ma.lan:8095", "token": TOKEN})

    body = admin_client.get("/api/music/config").json()
    assert body["has_token"] is True
    assert TOKEN not in str(body)
    assert "token" not in {key for key in body if key != "has_token"}


def test_saving_only_the_url_keeps_the_token(admin_client: AdminClient, music) -> None:
    # The form shows "token stored" rather than the token, so a save that fixes
    # a port number sends no token. Treating that as "clear it" would log the
    # panel out every time somebody corrected a typo.
    admin_client.put("/api/music/config",
                     json={"base_url": "http://ma.lan:8095", "token": TOKEN})
    admin_client.put("/api/music/config", json={"base_url": "http://ma.lan:8096"})

    body = admin_client.get("/api/music/config").json()
    assert body["has_token"] is True
    assert body["base_url"] == "http://ma.lan:8096"


def test_clearing_removes_the_token_not_just_the_url(admin_client: AdminClient, music) -> None:
    admin_client.put("/api/music/config",
                     json={"base_url": "http://ma.lan:8095", "token": TOKEN})
    admin_client.delete("/api/music/config")

    body = admin_client.get("/api/music/config").json()
    assert body["has_token"] is False
    assert body["configured"] is False


def test_configuration_is_admin_only(admin_client: AdminClient, music) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/api/music/config").status_code in (401, 403)


# --- verifying on save ------------------------------------------------------


def test_a_working_server_is_marked_verified(admin_client: AdminClient, music) -> None:
    body = admin_client.put(
        "/api/music/config", json={"base_url": "http://ma.lan:8095", "token": TOKEN}
    ).json()
    assert body["verified"] is True
    # Proven by actually talking to it: a reachable server that rejects the
    # token looks identical from the outside.
    assert music.commands == ["players/all"]


def test_a_rejected_token_is_saved_but_not_verified(admin_client: AdminClient, music) -> None:
    # Kept rather than discarded — the URL is probably right and the server is
    # probably starting — but never claimed to work.
    music.raises = MusicError("Music Assistant rejected the token", code="invalid_token")

    body = admin_client.put(
        "/api/music/config", json={"base_url": "http://ma.lan:8095", "token": TOKEN}
    ).json()

    assert body["verified"] is False
    assert body["code"] == "invalid_token"
    assert body["base_url"] == "http://ma.lan:8095"


def test_saving_drops_a_socket_authenticated_with_the_old_token(
    admin_client: AdminClient, music
) -> None:
    admin_client.put("/api/music/config",
                     json={"base_url": "http://ma.lan:8095", "token": TOKEN})
    assert music.closed >= 1


# --- what a panel asks ------------------------------------------------------


def test_status_never_errors_even_with_nothing_configured(
    admin_client: AdminClient, music
) -> None:
    # A panel asks this to decide whether to draw a search box at all. A 502
    # here would mean handling a failure to answer a question whose answer
    # is "no".
    body = admin_client.get("/api/music/status").json()
    assert body["available"] is False


def test_status_names_the_server_it_is_connected_to_now(
    admin_client: AdminClient, music
) -> None:
    """Read from the client at call time, never remembered by this route.

    Music Assistant was upgraded in place from 2.9.0b9 to 2.10.0b10 and its
    container recreated; commands reconnected to the new server while this
    endpoint kept answering `{"available":true,"server":"2.9.0b9"}` — a build
    that no longer existed anywhere.
    """
    admin_client.put("/api/music/config",
                     json={"base_url": "http://ma.lan:8095", "token": TOKEN})
    assert admin_client.get("/api/music/status").json()["server"] == "2.9.0b9"

    music.server_info = {"server_version": "2.10.0b10"}

    body = admin_client.get("/api/music/status").json()
    assert body["server"] == "2.10.0b10"
    assert body["available"] is True


def test_status_names_no_server_while_disconnected_but_keeps_the_search_box(
    admin_client: AdminClient, music
) -> None:
    # The two fields answer different questions. `server` describes a connection
    # we are holding, so it is empty when we hold none rather than naming the
    # last server we saw; `available` is about configuration, so the panel still
    # draws its search box and the next search reconnects.
    admin_client.put("/api/music/config",
                     json={"base_url": "http://ma.lan:8095", "token": TOKEN})
    music.server_info = {}

    body = admin_client.get("/api/music/status").json()
    assert body["server"] == ""
    assert body["available"] is True


def test_searching_returns_what_the_panel_draws(admin_client: AdminClient, music) -> None:
    body = admin_client.get("/api/music/search?q=birdland").json()
    assert body["results"]["tracks"][0]["name"] == "Birdland"


def test_only_known_kinds_are_passed_through(admin_client: AdminClient, music) -> None:
    # `kinds` comes off a query string, so it is caller-controlled text on its
    # way to the music server.
    admin_client.get("/api/music/search?q=x&kinds=tracks,../etc,albums")
    assert music.searched[-1][2] == ["tracks", "albums"]


def test_an_empty_query_is_refused_before_the_server(
    admin_client: AdminClient, music
) -> None:
    assert admin_client.get("/api/music/search?q=").status_code == 422
    assert music.searched == []


def test_a_panel_may_search_without_being_an_admin(admin_client: AdminClient, music) -> None:
    # Panels are viewers, and a wall panel that cannot search is not a music
    # screen.
    assert admin_client.get("/api/music/search?q=jazz").status_code == 200


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("not_configured", 503),
        ("not_connected", 502),
        ("timeout", 504),
        ("invalid_token", 502),
    ],
)
def test_failures_are_distinguishable(
    admin_client: AdminClient, music, code: str, expected: int
) -> None:
    # One sends somebody to the settings page and another sends them to check a
    # container. A single "music unavailable" sends them to the wrong one half
    # the time.
    music.raises = MusicError("nope", code=code)
    response = admin_client.get("/api/music/search?q=jazz")
    assert response.status_code == expected
    assert response.json()["detail"]["code"] == code


# --- playing ----------------------------------------------------------------


def test_playing_names_the_speaker_and_how(admin_client: AdminClient, music) -> None:
    response = admin_client.post("/api/music/play", json={
        "uri": "spotify://track/1", "player_id": "kitchen", "enqueue": "replace",
    })
    assert response.status_code == 200
    assert music.played == [
        {"uri": "spotify://track/1", "player_id": "kitchen", "enqueue": "replace"}
    ]


def test_several_speakers_play_as_one_group(admin_client: AdminClient, music) -> None:
    # The multi-room form goes through play_group — group-then-play, never
    # play-to-each. Four independent queues drift apart within a minute.
    response = admin_client.post("/api/music/play", json={
        "uri": "spotify://album/1", "player_ids": ["kitchen", "living", "office"],
    })
    assert response.status_code == 200
    assert music.played == [
        {"uri": "spotify://album/1", "player_ids": ["kitchen", "living", "office"],
         "enqueue": "replace"}
    ]


def test_one_entry_in_the_list_form_plays_without_grouping(
    admin_client: AdminClient, music
) -> None:
    # A single selected room takes the plain path — no group command for a
    # group of one.
    response = admin_client.post("/api/music/play", json={
        "uri": "spotify://track/1", "player_ids": ["kitchen"],
    })
    assert response.status_code == 200
    assert music.played == [
        {"uri": "spotify://track/1", "player_id": "kitchen", "enqueue": "replace"}
    ]


def test_naming_no_speaker_at_all_is_refused(admin_client: AdminClient, music) -> None:
    response = admin_client.post("/api/music/play", json={"uri": "spotify://track/1"})
    assert response.status_code == 422
    assert music.played == []


def test_an_unknown_enqueue_mode_is_refused(admin_client: AdminClient, music) -> None:
    # The server takes a fixed set; anything else is a typo that would fail
    # somewhere less obvious.
    response = admin_client.post("/api/music/play", json={
        "uri": "spotify://track/1", "player_id": "kitchen", "enqueue": "obliterate",
    })
    assert response.status_code == 422
    assert music.played == []


# --- what the admin's badge says ----------------------------------------------


def test_the_status_is_the_server_answering_now_not_the_last_save(
    admin_client: AdminClient, music, app
) -> None:
    # A connection that arrived without the form's Test and save (the
    # environment at first start) read "configured, not connected" while the
    # widgets used it all day. Looking at the page asks the server itself.
    app.state.ctx.music_config.save("http://ma.lan:8095", token=TOKEN, verified=False)
    assert admin_client.get("/api/music/config").json()["verified"] is True
    assert "players/all" in music.commands

    music.raises = MusicError("gone", code="unreachable")
    assert admin_client.get("/api/music/config").json()["verified"] is False


# --- up next on a speaker (#202) ----------------------------------------------


def test_up_next_answers_a_speaker_with_no_queue_without_asking(
    admin_client: AdminClient, music
) -> None:
    said = admin_client.get("/api/music/up-next", params={"entity": "media_player.nobody"})
    assert said.status_code == 200, said.text
    assert said.json() == {"available": False, "current": None, "items": []}
    assert music.commands == []
    # Only a media player, and only a few songs.
    assert admin_client.get("/api/music/up-next", params={"entity": "light.x"}).status_code == 422
    assert admin_client.get(
        "/api/music/up-next", params={"entity": "media_player.kitchen", "limit": 50}
    ).status_code == 422
    with without_session(admin_client) as anon:
        assert anon.get(
            "/api/music/up-next", params={"entity": "media_player.kitchen"}
        ).status_code in (401, 403)
