"""Music mode's endpoints (api/music_mode.py) and the playlist ones (api/music.py).

Against a fake Music Assistant: nothing here can play anything. What is
protected is who may do what (settings and discovery are admin-only; a TV may
drive the session by its device token, without CSRF; nobody signed out may),
the `{error, code}` shape, and that the routes reach the service.
"""

from __future__ import annotations

import json
import time

import pytest

from homeframe.tv import store as tv_store
from homeframe.tv.tv_api import token_hash
from tests.conftest import AdminClient, without_session

SETTINGS = {
    "rooms": [
        {"id": "kitchen", "name": "Kitchen", "player_id": "p-kitchen", "normal_volume": 30},
        {"id": "garage", "name": "Garage", "player_id": "p-garage", "audio": "tv",
         "tv": "tv-garage", "normal_volume": None},
    ],
    "leader_order": ["kitchen"],
    "idle_minutes": 0,
}


class FakeMusic:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.players = [
            {"player_id": "p-kitchen", "name": "K", "available": True, "volume_level": 20,
             "can_group_with": ["sonos"], "type": "player"},
            {"player_id": "p-garage", "name": "G", "available": True, "volume_level": 50,
             "can_group_with": [], "type": "player"},
        ]

    async def command(self, cmd, args=None):
        self.sent.append((cmd, args or {}))
        if cmd == "players/all":
            return self.players
        if cmd == "player_queues/get":
            return {"queue_id": "p-kitchen", "state": "playing", "current_index": None}
        if cmd == "music/playlists/library_items":
            return [{"item_id": "7", "name": "Dinner", "uri": "library://playlist/7"}]
        return None

    async def playlists(self):
        return [{"id": "7", "name": "Dinner"}]

    async def playlist_tracks(self, playlist_id):
        return [{"uri": "u", "name": "One", "position": 0}]

    async def create_playlist(self, name):
        return {"id": "8", "name": name}

    async def add_playlist_tracks(self, playlist_id, uris):
        self.sent.append(("add", {"id": playlist_id, "uris": uris}))

    async def remove_playlist_tracks(self, playlist_id, positions):
        self.sent.append(("remove", {"id": playlist_id, "positions": positions}))

    async def close(self):
        pass


@pytest.fixture
def music(app):
    fake = FakeMusic()
    app.state.ctx.music = fake
    return fake


@pytest.fixture
def configured(admin_client: AdminClient, music):
    response = admin_client.put("/api/music/mode/settings", json=SETTINGS)
    assert response.status_code == 200, response.text
    return music


def test_settings_round_trip_and_are_admin_only(admin_client: AdminClient, music) -> None:
    body = admin_client.put("/api/music/mode/settings", json=SETTINGS).json()
    assert body["discovered"] is False
    assert [r["id"] for r in body["rooms"]] == ["kitchen", "garage"]
    assert body["settings"]["rooms"][0]["start_volume"] == "keep"
    assert admin_client.get("/api/music/mode/settings").json()["settings"]["idle_minutes"] == 0
    with without_session(admin_client) as anon:
        assert anon.get("/api/music/mode/settings").status_code in (401, 403)
        assert anon.get("/api/music/mode/discovered").status_code in (401, 403)
        assert anon.get("/api/music/mode").status_code == 401


def test_bad_settings_are_refused(admin_client: AdminClient, music) -> None:
    rooms = SETTINGS["rooms"] + [SETTINGS["rooms"][0]]
    assert admin_client.put("/api/music/mode/settings",
                            json={**SETTINGS, "rooms": rooms}).status_code == 422


def test_discovered_lists_the_players_with_their_grouping(admin_client: AdminClient,
                                                          music) -> None:
    body = admin_client.get("/api/music/mode/discovered").json()
    players = {p["id"]: p for p in body["players"]}
    assert players["p-kitchen"]["can_group_with"] == ["sonos"]
    assert set(body) >= {"players", "tvs", "house_rooms", "rooms"}


def test_a_session_start_to_end(admin_client: AdminClient, configured) -> None:
    state = admin_client.get("/api/music/mode").json()
    assert state["active"] is False
    state = admin_client.post("/api/music/mode/start",
                              json={"rooms": ["kitchen"], "uri": "spotify://x"}).json()
    assert state["active"] is True
    assert ("player_queues/play_media",
            {"queue_id": "p-kitchen", "media": "spotify://x", "option": "replace"}) \
        in configured.sent
    assert admin_client.post("/api/music/mode/volume",
                             json={"level": 25, "room": "kitchen"}).status_code == 200
    state = admin_client.post("/api/music/mode/end").json()
    assert state["active"] is False


def test_errors_carry_a_code(admin_client: AdminClient, configured) -> None:
    response = admin_client.post("/api/music/mode/transport", json={"action": "next"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_active"
    response = admin_client.post("/api/music/mode/start", json={"rooms": ["attic"]})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unknown_room"


def test_a_tv_drives_the_session_by_its_device_token(admin_client: AdminClient,
                                                     configured) -> None:
    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "tv-garage", "garage", "Garage TV", token_hash("tv-secret"), json.dumps({}), time.time(),
    )
    with without_session(admin_client) as anon:
        assert anon.get("/api/music/mode", headers={"x-device-token": "wrong"}).status_code == 401
        ok = anon.get("/api/music/mode", headers={"x-device-token": "tv-secret"})
        assert ok.status_code == 200
        # A POST with no CSRF pair: a device token is not ambient.
        started = anon.post("/api/music/mode/start", json={"rooms": ["garage"]},
                            headers={"x-device-token": "tv-secret"})
        assert started.status_code == 200, started.text
        assert started.json()["rooms"][1]["tv"] == "tv-garage"


def test_playlists(admin_client: AdminClient, music) -> None:
    assert admin_client.get("/api/music/playlists").json()["playlists"][0]["id"] == "7"
    assert admin_client.get("/api/music/playlists/7/tracks").json()["tracks"][0]["position"] == 0
    assert admin_client.post("/api/music/playlists",
                             json={"name": "Party"}).json()["playlist"]["id"] == "8"
    assert admin_client.post("/api/music/playlists/7/tracks",
                             json={"uris": ["spotify://track/1"]}).status_code == 200
    assert admin_client.raw.request(
        "DELETE", "/api/music/playlists/7/tracks", json={"positions": [2]},
        headers={"X-CSRF-Token": admin_client.csrf_token},
    ).status_code == 200
    assert ("remove", {"id": "7", "positions": [2]}) in music.sent
    assert admin_client.get("/api/music/playlists/..%2Fx/tracks").status_code in (404, 422)


def test_every_command_is_logged_with_who_sent_it(admin_client: AdminClient, configured) -> None:
    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "tv-garage", "garage", "Garage TV", token_hash("tv-secret"), json.dumps({}), time.time(),
    )
    admin_client.post("/api/music/mode/start", json={"rooms": ["kitchen"]})
    with without_session(admin_client) as anon:
        assert anon.post("/api/music/mode/mute", json={"muted": True, "room": "kitchen"},
                         headers={"x-device-token": "tv-secret"}).status_code == 200
        assert anon.get("/api/music/mode/log").status_code in (401, 403)
    assert admin_client.post("/api/music/mode/mute", json={"muted": True}).status_code == 200
    assert admin_client.post("/api/music/mode/transport",
                             json={"action": "seek"}).status_code == 422
    entries = admin_client.get("/api/music/mode/log").json()["entries"]
    assert [e["action"] for e in entries[:4]] == ["transport", "mute_all", "mute", "start"]
    assert entries[0]["error"] == "bad_request"
    assert entries[1]["who"]["kind"] == "user"
    assert entries[2]["who"] == {"kind": "tv", "id": "tv-garage", "name": "Garage TV"}
    assert entries[2]["args"] == {"muted": True, "room": "kitchen"}
