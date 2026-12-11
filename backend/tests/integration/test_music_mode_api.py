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


# --- Follow me (music/follow.py) --------------------------------------------------


class FollowHouse:
    """A made-up presence feed: one person the house can place, one it cannot."""

    def __init__(self) -> None:
        from homeframe.music.follow import Sighting

        self.where = Sighting("kitchen", confident=True)

    def enabled(self):
        return True

    def people(self):
        return [{"id": "person_ana", "name": "Ana", "signal": True},
                {"id": "person_ben", "name": "Ben", "signal": False}]

    def sighting(self, person_id):
        return self.where

    def room_name(self, room_id):
        return room_id

    def asleep(self, room_id):
        return False

    def bedroom(self, room_id):
        return False

    def may_play(self, person_id, room_id):
        return True

    def minute(self, now):
        return 720


def test_follow_is_off_for_a_house_that_never_turned_it_on(admin_client: AdminClient,
                                                           configured) -> None:
    state = admin_client.post("/api/music/mode/start", json={"rooms": ["kitchen"]}).json()
    assert state["follow"] is None
    response = admin_client.post("/api/music/mode/follow", json={"on": True})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "follow_off"
    settings = admin_client.get("/api/music/mode/settings").json()["settings"]
    assert settings["follow"]["excluded_rooms"] == []
    assert settings["follow"]["dwell_seconds"] == 10


def test_follow_on_off_and_who_may(admin_client: AdminClient, configured, app) -> None:
    from homeframe.music.mode_link import music_mode_of

    mode = music_mode_of(app.state.ctx)
    mode.follow.house = FollowHouse()
    mode.follow._run = lambda: None
    # not without a session
    response = admin_client.post("/api/music/mode/follow", json={"on": True})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_active"
    admin_client.post("/api/music/mode/start", json={"rooms": ["kitchen"]})
    # somebody the house cannot place: said plainly
    response = admin_client.post("/api/music/mode/follow",
                                 json={"on": True, "person": "person_ben"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "no_signal"
    assert "Ben" in response.json()["detail"]["error"]
    assert admin_client.post("/api/music/mode/follow",
                             json={"on": True, "person": "Not A Slug"}).status_code == 422
    # nobody named: the only person who can be followed
    state = admin_client.post("/api/music/mode/follow", json={"on": True}).json()
    assert state["follow"]["on"] is True
    assert state["follow"]["person"] == {"id": "person_ana", "name": "Ana"}
    assert state["follow"]["status"] == "following"
    assert admin_client.get("/api/music/mode").json()["follow"]["on"] is True
    response = admin_client.post("/api/music/mode/follow/resume")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_paused"
    state = admin_client.post("/api/music/mode/follow", json={"on": False}).json()
    assert state["follow"]["on"] is False
    with without_session(admin_client) as anon:
        assert anon.post("/api/music/mode/follow", json={"on": True}).status_code in (401, 403)
    entries = admin_client.get("/api/music/mode/log").json()["entries"]
    assert [e["action"] for e in entries[:3]] == ["follow", "follow_resume", "follow"]
    assert entries[2]["args"] == {"on": True}
    # it ends with the session
    admin_client.post("/api/music/mode/follow", json={"on": True})
    state = admin_client.post("/api/music/mode/end").json()
    assert state["follow"]["on"] is False


def test_follow_settings_are_saved_and_checked(admin_client: AdminClient, music) -> None:
    follow = {"excluded_rooms": ["garage"], "night_rooms": ["kitchen"], "caps": {"kitchen": 18},
              "dwell_seconds": 8, "grace_seconds": 300, "night_start": "22:00"}
    body = admin_client.put("/api/music/mode/settings", json={**SETTINGS, "follow": follow}).json()
    saved = body["settings"]["follow"]
    assert saved["excluded_rooms"] == ["garage"] and saved["caps"] == {"kitchen": 18}
    assert saved["night_start"] == "22:00" and saved["night_end"] == "07:00"
    bad = {**SETTINGS, "follow": {"night_start": "9pm"}}
    assert admin_client.put("/api/music/mode/settings", json=bad).status_code == 422


def test_the_household_switch_offers_follow_and_says_when_nobody_can_be_followed(
        admin_client: AdminClient, configured, app) -> None:
    from homeframe.music.mode_link import music_mode_of

    assert admin_client.put("/api/features/music_follow",
                            json={"enabled": True}).status_code == 200
    # the switch is read at most every few seconds: read it again now
    music_mode_of(app.state.ctx).follow.house._switch = None
    admin_client.post("/api/music/mode/start", json={"rooms": ["kitchen"]})
    follow = admin_client.get("/api/music/mode").json()["follow"]
    assert follow is not None and follow["on"] is False
    assert follow["available"] is False and follow["people"] == []
    response = admin_client.post("/api/music/mode/follow", json={"on": True})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "no_signal"


# --- a wall screen's sound as the source (music/screen_sound.py, #265) ---------------


def test_a_screens_sound_is_off_until_the_household_turns_it_on(admin_client: AdminClient,
                                                                configured, music) -> None:
    """Opt-in: with the feature off nothing is offered, a start is refused,
    and nothing is asked of a speaker or a screen."""
    assert admin_client.get("/api/music/mode").json()["screen_sound"] is None
    choices = admin_client.get("/api/music/mode/screen-sound", params={"screen": "kitchen"})
    assert choices.status_code == 200 and choices.json() == {"available": False}
    response = admin_client.post("/api/music/mode/screen-sound/start",
                                 json={"screen": "kitchen", "rooms": ["kitchen"]})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "feature_off"
    assert not [cmd for cmd, _ in music.sent if cmd == "player_queues/play_media"]
    # The refusal is in the command log, and stopping what never started is nothing.
    log = admin_client.get("/api/music/mode/log").json()
    assert "screen_sound" in json.dumps(log) and "feature_off" in json.dumps(log)
    assert admin_client.post("/api/music/mode/screen-sound/stop").json()["active"] is False
    # Somebody who is not a screen has to say which screen is meant.
    assert admin_client.post("/api/music/mode/screen-sound/start",
                             json={"rooms": ["kitchen"]}).status_code == 422


def test_switching_a_screens_sound_off_tells_its_service_at_once(admin_client: AdminClient, app,
                                                                 configured) -> None:
    """Features → off is heard by the service then (the stream stops and it is
    no longer offered), not when its cached answer or a screen's report says."""
    from homeframe.music.mode_link import screen_sound_of

    sound = screen_sound_of(app.state.ctx)
    assert sound.enabled() is False
    assert admin_client.put("/api/features/screen_sound",
                            json={"enabled": True}).status_code == 200
    # Read at once: without the switch's word this stays False for seconds.
    assert sound.enabled() is True
    assert admin_client.put("/api/features/screen_sound",
                            json={"enabled": False}).status_code == 200
    assert sound.enabled() is False
