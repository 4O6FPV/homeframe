"""The tablet as a speaker (#85; models/panel.py `TabletSpeaker`, panels/android.py).

Pinned:

- whether a tablet is a speaker is per tablet, off by default, and only for
  a tablet, iPhone or iPad running the app (test_ios_app.py has the iPad's);
- it reaches the tablet as `speaker` in `GET /api/agent/config` (a Pi is
  told nothing), with the screen's name for Music Assistant and the
  Sendspin server: the one set, else Music Assistant's host on Sendspin's
  port, else none (the app looks on the network);
- a change is kept, merged, audited and pushed (`agent_config`);
- the address can be cleared with "" or null, and a bad one is refused.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session

ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.3.0", "plugged": True}
DEFAULTS = {"enabled": False, "server_url": None, "duck": True}
URL = "/api/panels/hall/android/speaker"


def _tablet(admin: AdminClient, panel_id: str = "hall", *, android: bool = True) -> str:
    assert (
        admin.post("/api/panels", json={"id": panel_id, "name": "Hall tablet"}).status_code == 201
    )
    token = admin.post(f"/api/panels/{panel_id}/token").json()["token"]
    if android:
        _report(admin, token, **ANDROID)
    return token


def _report(admin: AdminClient, token: str, **body) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _config(admin: AdminClient, token: str) -> dict:
    with without_session(admin) as anon:
        response = anon.get("/api/agent/config", headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def test_off_by_default_and_served_to_the_tablet(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    assert admin_client.get("/api/panels/hall").json()["tablet_speaker"] == DEFAULTS
    # No Music Assistant connection and no address set: the app looks on the network.
    assert _config(admin_client, token)["speaker"] == {
        **DEFAULTS, "player_name": "Hall tablet",
    }
    # Only the config: a heartbeat reply says nothing of it.
    assert "speaker" not in _report(admin_client, token, **ANDROID)


def test_the_server_is_music_assistants_host(app, admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    app.state.ctx.music_config.save("http://192.0.2.7:8095/")
    assert _config(admin_client, token)["speaker"]["server_url"] == "ws://192.0.2.7:8927/sendspin"
    # One set by hand wins, and "" goes back to Music Assistant's.
    answer = admin_client.put(URL, json={"server_url": "ws://192.0.2.9:8930/sendspin"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["server_url"] == "ws://192.0.2.9:8930/sendspin"
    assert _config(admin_client, token)["speaker"]["server_url"] == "ws://192.0.2.9:8930/sendspin"
    cleared = admin_client.put(URL, json={"server_url": ""})
    assert cleared.json()["server_url"] == "ws://192.0.2.7:8927/sendspin"
    assert admin_client.get("/api/panels/hall").json()["tablet_speaker"] == DEFAULTS


def test_a_change_is_kept_merged_and_pushed(app, admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    answer = admin_client.put(URL, json={"enabled": True})
    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "enabled": True, "server_url": None, "duck": True, "player_name": "Hall tablet",
    }
    # Absent fields keep what is set.
    again = admin_client.put(URL, json={"server_url": "ws://192.0.2.9:8927/sendspin"})
    assert again.json()["enabled"] is True
    assert _config(admin_client, token)["speaker"]["enabled"] is True
    assert admin_client.get("/api/panels/hall").json()["tablet_speaker"] == {
        "enabled": True, "server_url": "ws://192.0.2.9:8927/sendspin", "duck": True,
    }
    # Ducking can be turned off on its own, and the rest stays.
    off = admin_client.put(URL, json={"duck": False})
    assert off.json()["duck"] is False and off.json()["enabled"] is True
    admin_client.put(URL, json={"duck": True})
    assert sent == [{"type": "agent_config"}] * 4
    actions = [row.get("action") for row in app.state.ctx.audit.tail()]
    assert actions.count("panel.android.speaker") == 4


def test_bad_addresses_are_refused(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    for body in (
        {"server_url": "http://192.0.2.7:8927/sendspin"},
        {"server_url": "192.0.2.7:8927"},
        {"server_url": "ws://"},
        {"server_url": "ws://host/path with space"},
        {"server_url": "ws://" + "h" * 260},
    ):
        assert admin_client.put(URL, json=body).status_code == 422, body
    assert admin_client.get("/api/panels/hall").json()["tablet_speaker"] == DEFAULTS


def test_only_a_tablet_is_a_speaker(admin_client: AdminClient) -> None:
    token = _tablet(admin_client, android=False)
    refused = admin_client.put(URL, json={"enabled": True})
    assert refused.status_code == 422
    assert "speaker" in refused.text
    _report(admin_client, token, screen_state="on", agent_version="0.2.4")
    assert "speaker" not in _config(admin_client, token)
    assert admin_client.put("/api/panels/nobody/android/speaker", json={}).status_code == 404


def test_the_route_is_admin_only(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    with without_session(admin_client) as anon:
        assert anon.put(URL, json={"enabled": True}).status_code in (401, 403)


# --- what the speaker is doing, for the admin (#112) --------------------------------


def _status(admin: AdminClient) -> dict | None:
    one = admin.get("/api/panels/hall").json()
    listed = next(p for p in admin.get("/api/panels").json()["panels"] if p["id"] == "hall")
    assert listed["speaker_status"] == one["speaker_status"]
    return one["speaker_status"]


def test_the_admin_sees_what_the_speaker_is_doing(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    assert _status(admin_client) is None, "not a speaker"
    assert admin_client.put(URL, json={"enabled": True}).status_code == 200
    assert _status(admin_client) is None, "on, and the app has not said yet"

    _report(admin_client, token, **ANDROID, speaker={
        "state": "connecting", "error": "failed to connect to ws://192.0.2.7:8927/sendspin",
    })
    status = _status(admin_client)
    assert (status["state"], status["server"]) == ("connecting", None)
    assert status["error"] == "failed to connect to the address"
    assert status["at"]

    _report(admin_client, token, **ANDROID, speaker={"state": "playing", "server": "Home music"})
    status = _status(admin_client)
    assert (status["state"], status["server"], status["error"]) == ("playing", "Home music", None)

    # A state this server does not know, or none: not said, never a refused report.
    _report(admin_client, token, **ANDROID, speaker={"state": "dancing"})
    assert _status(admin_client) is None
    _report(admin_client, token, **ANDROID, speaker={"state": "connected", "server": "Home music"})
    assert _status(admin_client)["state"] == "connected"
    _report(admin_client, token, **ANDROID)
    assert _status(admin_client) is None, "the app stopped its player"

    # Turned off in the admin: nothing shown, whatever the app last said.
    _report(admin_client, token, **ANDROID, speaker={"state": "playing"})
    assert admin_client.put(URL, json={"enabled": False}).status_code == 200
    assert _status(admin_client) is None


def test_a_pi_has_no_speaker_status(admin_client: AdminClient) -> None:
    _tablet(admin_client, android=False)
    assert "speaker_status" not in admin_client.get("/api/panels/hall").json()
