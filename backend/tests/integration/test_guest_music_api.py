"""Guest music, "queue only" (#67), enforced on the server.

A guest's screen (and a guest's TV, and an Adult screen set to "queue only")
may see what plays and add a song to the queue; every other music command is
refused by the server whatever the page draws: skip, previous, seek, pause,
volume, mute, rooms, removing, reordering, clearing, ending, starting, playing
now and the playlists. A refused command never reaches Music Assistant.

Against a fake Music Assistant queue: nothing here plays anything.
"""

from __future__ import annotations

import json
import time

import pytest

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.tv import store as tv_store
from homeframe.tv.tv_api import token_hash
from tests.conftest import without_session
from tests.integration.test_permissions_enforcement import (  # noqa: F401 - fixtures
    assign,
    ha,
    hello_of,
    house,
)

SETTINGS = {
    "rooms": [{"id": "kitchen", "name": "Kitchen", "player_id": "p-kitchen", "normal_volume": 30}],
    "leader_order": ["kitchen"],
    "idle_minutes": 0,
}
#: The commands only the hosts may send: (route, body).
REFUSED = [
    ("/api/music/mode/start", {"rooms": ["kitchen"]}),
    ("/api/music/mode/rooms", {"add": ["kitchen"]}),
    ("/api/music/mode/rooms", {"remove": ["kitchen"]}),
    ("/api/music/mode/transport", {"action": "next"}),
    ("/api/music/mode/transport", {"action": "previous"}),
    ("/api/music/mode/transport", {"action": "seek", "position": 30}),
    ("/api/music/mode/transport", {"action": "pause"}),
    ("/api/music/mode/transport", {"action": "toggle"}),
    ("/api/music/mode/mode", {"shuffle": True}),
    ("/api/music/mode/volume", {"level": 90}),
    ("/api/music/mode/volume", {"level": 90, "room": "kitchen"}),
    ("/api/music/mode/mute", {"muted": True}),
    ("/api/music/mode/queue", {"action": "remove", "item_id": "q1"}),
    ("/api/music/mode/queue", {"action": "move", "item_id": "q2", "to": 1}),
    ("/api/music/mode/queue", {"action": "play_index", "item_id": "q2"}),
    ("/api/music/mode/queue", {"action": "clear"}),
    ("/api/music/mode/end", {}),
    ("/api/music/mode/play", {"uri": "library://track/a", "enqueue": "play"}),
    ("/api/music/mode/play", {"uri": "library://track/a", "enqueue": "replace"}),
    ("/api/music/mode/play", {"uri": "library://track/a", "enqueue": "next"}),
    ("/api/music/play", {"uri": "library://track/a", "player_id": "p-kitchen"}),
    ("/api/music/playlists", {"name": "Party"}),
    ("/api/music/playlists/7/tracks", {"uris": ["library://track/a"]}),
]
#: What reaches Music Assistant only from a host's command.
HOST_ONLY = {"player_queues/play_media", "player_queues/delete_item", "player_queues/move_item",
             "player_queues/clear", "player_queues/play_index", "player_queues/next",
             "player_queues/previous", "player_queues/seek", "player_queues/pause",
             "player_queues/play", "player_queues/play_pause", "players/cmd/volume_set",
             "players/cmd/volume_mute", "players/cmd/group_many", "players/cmd/ungroup"}


class QueueMusic:
    """A fake Music Assistant holding one queue for the kitchen speaker."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.items: list[dict] = []
        self.current = 0
        self._n = 0
        for n in range(3):
            self._add(f"library://track/host{n}")

    def _add(self, uri: str, at: int | None = None) -> None:
        self._n += 1
        item = {"queue_item_id": f"q{self._n}", "name": uri,
                "media_item": {"uri": uri, "name": uri}}
        if at is None:
            self.items.append(item)
        else:
            self.items.insert(at, item)

    async def command(self, cmd, args=None):
        args = args or {}
        self.sent.append((cmd, args))
        if cmd == "players/all":
            return [{"player_id": "p-kitchen", "name": "K", "available": True,
                     "volume_level": 20, "playback_state": "playing", "can_group_with": []},
                    {"player_id": "p-office", "name": "O", "available": True,
                     "volume_level": 20, "playback_state": "idle", "can_group_with": []}]
        if cmd == "player_queues/get":
            return {"queue_id": args.get("queue_id"), "state": "playing",
                    "current_index": self.current, "items": len(self.items),
                    "current_item": self.items[self.current] if self.items else None}
        if cmd == "player_queues/items":
            offset = args.get("offset", 0)
            return self.items[offset:offset + args.get("limit", 200)]
        if cmd == "player_queues/play_media":
            self._add(args["media"], self.current + 1 if args.get("option") == "next" else None)
        return None

    async def play(self, uri, player_id, *, enqueue="replace", radio_mode=False):
        self.sent.append(("play", {"uri": uri, "player_id": player_id, "enqueue": enqueue}))
        self._add(uri, self.current + 1 if enqueue == "next" else None)

    async def playlists(self):
        return []

    async def create_playlist(self, name):
        self.sent.append(("create_playlist", {"name": name}))
        return {"id": "8", "name": name}

    async def add_playlist_tracks(self, playlist_id, uris):
        self.sent.append(("add", {"id": playlist_id}))

    async def close(self):
        pass


@pytest.fixture
def party(house, ha):  # noqa: F811 - the fixtures imported above
    """The kitchen wall in a music session the host started, and its fake queue."""
    admin, token = house
    music = QueueMusic()
    admin.raw.app.state.ctx.music = music
    assert admin.put("/api/music/mode/settings", json=SETTINGS).status_code == 200
    started = admin.post("/api/music/mode/start", json={"rooms": ["kitchen"]})
    assert started.status_code == 200, started.text
    return admin, token, music


#: A wall's own CSRF pair (its cookie and header), as the runtime sends it.
CSRF = "test-csrf-token"


def panel(token: str) -> dict:
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF,
            "Cookie": f"{CSRF_COOKIE_NAME}={CSRF}"}


def add(client, headers, uri="library://track/a", enqueue="add"):
    return client.post("/api/music/mode/play", headers=headers,
                       json={"uri": uri, "enqueue": enqueue})


def host_commands(music: QueueMusic, since: int) -> list[str]:
    return [cmd for cmd, _ in music.sent[since:] if cmd in HOST_ONLY or cmd in (
        "play", "create_playlist", "add")]


@pytest.mark.adversarial
@pytest.mark.parametrize("route,body", REFUSED, ids=[f"{r}:{json.dumps(b)}" for r, b in REFUSED])
def test_a_guest_screen_is_refused_every_host_command(party, route, body) -> None:
    admin, token, music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    since = len(music.sent)
    with without_session(admin) as anon:
        response = anon.post(route, headers=panel(token), json=body)
    assert response.status_code == 403, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "not_permitted"
    assert detail["reason"] == "guest_music"
    assert host_commands(music, since) == [], "a refused command reached Music Assistant"


def test_a_guest_adds_a_song_and_is_told_where_it_is(party) -> None:
    admin, token, music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        seen = anon.get("/api/music/mode", headers=panel(token))
        response = add(anon, panel(token))
    assert seen.status_code == 200 and seen.json()["active"] is True
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["added"]["in_line"] == "3rd in line"
    assert body["added"]["position"] == 3
    assert music.items[-1]["media_item"]["uri"] == "library://track/a"
    # The command log says a guest added it.
    log = admin.get("/api/music/mode/log").json()["entries"]
    assert log[0]["action"] == "guest_add" and "error" not in log[0]


def test_play_next_only_where_the_screen_allows_it(party) -> None:
    admin, token, music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest", "play_next": True}})
    with without_session(admin) as anon:
        response = add(anon, panel(token), enqueue="next")
        now = add(anon, panel(token), enqueue="play")
    assert response.status_code == 200, response.text
    assert response.json()["added"]["in_line"] == "1st in line"
    assert music.items[1]["media_item"]["uri"] == "library://track/a"
    assert now.status_code == 403


def test_at_most_three_guest_songs_wait_at_once(party) -> None:
    admin, token, music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        for n in range(3):
            assert add(anon, panel(token), uri=f"library://track/g{n}").status_code == 200
        fourth = add(anon, panel(token), uri="library://track/g3")
        assert fourth.status_code == 429
        assert fourth.json()["detail"]["code"] == "guest_limit"
        assert "3 songs from guests" in fourth.json()["detail"]["error"]
        # One of them plays: a place is free again.
        music.current = 4
        assert add(anon, panel(token), uri="library://track/g3").status_code == 200
    # The admin's own number holds too.
    assign(admin, guest_queue_limit=1)
    with without_session(admin) as anon:
        assert add(anon, panel(token), uri="library://track/g4").status_code == 429


def test_a_guest_adds_songs_not_albums(party) -> None:
    admin, token, _music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        response = add(anon, panel(token), uri="library://album/3")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "guest_tracks_only"


def test_the_hosts_may_see_who_added_what(party) -> None:
    admin, token, _music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        assert add(anon, panel(token)).status_code == 200
    items = admin.get("/api/music/mode").json()["queue"]["items"]
    assert not any("added_by" in item for item in items), "badges are off until chosen"
    assign(admin, guest_badges=True)
    items = admin.get("/api/music/mode").json()["queue"]["items"]
    assert [item.get("added_by") for item in items if item.get("added_by")] == ["Kitchen"]


def test_an_adult_screen_can_be_queue_only_for_a_party(party) -> None:
    admin, token, music = party
    assign(admin, screens={"panel:kitchen": {"profile": "adult", "music": "queue"}})
    since = len(music.sent)
    with without_session(admin) as anon:
        skip = anon.post("/api/music/mode/transport", headers=panel(token), json={"action": "next"})
        added = add(anon, panel(token))
    assert skip.status_code == 403
    assert added.status_code == 200
    assert "player_queues/next" not in [cmd for cmd, _ in music.sent[since:]]
    # The host, signed in, still has it all.
    assert admin.post("/api/music/mode/transport", json={"action": "next"}).status_code == 200


def test_a_screen_with_no_music_may_not_even_add(party) -> None:
    admin, token, _music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest", "music": "none"}})
    with without_session(admin) as anon:
        assert add(anon, panel(token)).status_code == 403


@pytest.mark.adversarial
def test_a_guests_tv_is_held_to_it_by_its_device_token(party) -> None:
    admin, _token, music = party
    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "tv-den", "kitchen", "Den TV", token_hash("tv-secret"), json.dumps({}), time.time(),
    )
    assign(admin, screens={"tv:tv-den": {"profile": "guest"}})
    since = len(music.sent)
    with without_session(admin) as anon:
        tv = {"x-device-token": "tv-secret"}
        skip = anon.post("/api/music/mode/transport", headers=tv, json={"action": "next"})
        volume = anon.post("/api/music/mode/volume", headers=tv, json={"level": 100})
        added = add(anon, tv)
    assert skip.status_code == 403 and volume.status_code == 403
    assert added.status_code == 200, added.text
    assert added.json()["added"]["in_line"]
    assert [c for c, _ in music.sent[since:] if c in HOST_ONLY] == ["player_queues/play_media"]


def test_the_music_sheet_adds_to_a_room_already_playing(party) -> None:
    admin, token, music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        ok = anon.post("/api/music/play", headers=panel(token), json={
            "uri": "library://track/s", "player_id": "p-kitchen", "enqueue": "add"})
        idle = anon.post("/api/music/play", headers=panel(token), json={
            "uri": "library://track/s", "player_id": "p-office", "enqueue": "add"})
        two = anon.post("/api/music/play", headers=panel(token),
                        json={"uri": "library://track/s", "player_ids": ["p-kitchen", "p-office"],
                              "enqueue": "add"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["added"]["in_line"] == "3rd in line"
    assert idle.status_code == 409 and idle.json()["detail"]["code"] == "not_active"
    assert two.status_code == 403


def test_the_screen_is_told_its_music(party) -> None:
    admin, token, _music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest", "play_next": True}})
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello = hello_of(ws)
    assert hello["access"]["music"] == "queue"
    assert hello["access"]["play_next"] is True


def test_refusals_are_written_down(party) -> None:
    admin, token, _music = party
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        anon.post("/api/music/mode/transport", headers=panel(token), json={"action": "next"})
    sentences = [r["sentence"] for r in admin.get("/api/permissions").json()["refusals"]]
    assert any("was not allowed to change the music" in s for s in sentences), sentences


def test_a_guest_tv_is_told_its_music_in_its_config(party, monkeypatch) -> None:
    """#106: the TV's config says what music it may use, as a wall's hello
    does, and a change of profile sends the TV its config again."""
    import asyncio

    from homeframe.tv import tv_api, tvs

    admin, _token, _music = party
    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "tv-den", "kitchen", "Den TV", token_hash("tv-secret"), json.dumps({"notes": False}),
        time.time(),
    )
    ctx = admin.raw.app.state.ctx
    monkeypatch.setattr(tv_api, "permissions", ctx.permissions)
    monkeypatch.setattr(tv_api, "appearance", ctx.appearance)
    monkeypatch.setattr(tv_api, "screensavers", ctx.screensavers)
    pushed: list[str] = []

    async def push(tv_id: str) -> bool:
        pushed.append(tv_id)
        return True

    monkeypatch.setattr(tvs, "push_config", push)
    tv = tv_store.q("select * from tvs where id = ?", "tv-den")[0]
    assert asyncio.run(tv_api.bundle_for(tv))["access"] == {
        "music": "full", "play_next": True, "profile": None, "doors": "full", "blocked": [],
        "ask": "", "ended": False, "lists": True}

    assign(admin, screens={"tv:tv-den": {"profile": "guest", "play_next": True}})
    assert pushed == ["tv-den"]
    said = asyncio.run(tv_api.bundle_for(tv))["access"]
    assert (said["music"], said["play_next"]) == ("queue", True)
    # What it may switch, as a wall is served it (#66).
    assert (said["profile"], said["doors"], said["ask"]) == ("guest", "status", "not_here")

    assign(admin, screens={"tv:tv-den": {"profile": "guest", "music": "none"}})
    assert asyncio.run(tv_api.bundle_for(tv))["access"]["music"] == "none"
    # Saving again with nothing changed for the TV sends it nothing.
    before = len(pushed)
    assign(admin, screens={"tv:tv-den": {"profile": "guest", "music": "none"}})
    assert len(pushed) == before


def test_switching_a_tv_to_kid_sends_it_through_the_server_at_once(party, monkeypatch) -> None:
    """#113: a TV on "direct" would call Home Assistant past the profile check.
    Made Kid, it is sent its config at once, with the server transport and
    `ha_direct` false (the app erases its token); made Adult again, it is back
    on the transport its admin chose."""
    import asyncio

    from homeframe.tv import tv_api, tvs

    admin, _token, _music = party
    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "tv-den", "kitchen", "Den TV", token_hash("tv-secret"),
        json.dumps({"ha_transport": "direct"}), time.time(),
    )
    ctx = admin.raw.app.state.ctx
    monkeypatch.setattr(tv_api, "permissions", ctx.permissions)
    monkeypatch.setattr(tv_api, "appearance", ctx.appearance)
    monkeypatch.setattr(tv_api, "screensavers", ctx.screensavers)
    pushed: list[dict] = []

    async def push(tv_id: str) -> bool:
        row = tv_store.q("select * from tvs where id = ?", tv_id)[0]
        pushed.append((await tv_api.bundle_for(row))["config"])
        return True

    monkeypatch.setattr(tvs, "push_config", push)
    tv = tv_store.q("select * from tvs where id = ?", "tv-den")[0]
    cfg = asyncio.run(tv_api.bundle_for(tv))["config"]
    assert (cfg["ha_transport"], cfg["ha_direct"]) == ("direct", True)

    assign(admin, screens={"tv:tv-den": {"profile": "kid"}})
    assert len(pushed) == 1
    assert (pushed[0]["ha_transport"], pushed[0]["ha_direct"]) == ("proxy", False)

    assign(admin, screens={"tv:tv-den": {"profile": "adult"}})
    assert len(pushed) == 2
    assert (pushed[1]["ha_transport"], pushed[1]["ha_direct"]) == ("direct", True)
    # What is stored is the admin's choice: only what is sent is forced.
    stored = json.loads(tv_store.q("select config from tvs where id = ?", "tv-den")[0]["config"])
    assert stored["ha_transport"] == "direct"


def test_a_bare_tv_app_has_full_music(monkeypatch) -> None:
    from homeframe.tv import tv_api

    monkeypatch.setattr(tv_api, "permissions", None)
    assert tv_api.access_for({"id": "any"}) == {
        "music": "full", "play_next": True, "profile": None, "doors": "full", "blocked": [],
        "ask": "", "ended": False, "lists": True}
