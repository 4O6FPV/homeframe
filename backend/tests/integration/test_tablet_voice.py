"""A tablet as a voice satellite (models/panel.py `TabletVoice`, panels/android.py).

Pinned:

- whether the tablet is a Home Assistant voice satellite, its wake words and
  the ESPHome name it advertises are per tablet, off by default, checked,
  and only for a tablet running the app;
- they reach the tablet as `voice` in `GET /api/agent/config`, the name
  resolved as `device_name` (a Pi is told nothing), and a change asks it to
  read its config again;
- the second wake word can be cleared with null, the name with "";
- the wake sensitivity (#275) is served as `voice.sensitivity`, null is
  standard (each model's own cutoff), and a change is pushed.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session

ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.3.0", "plugged": True}
DEFAULTS = {
    "enabled": False, "wake_word": "okay_nabu", "second_wake_word": "hey_jarvis", "name": None,
    "sensitivity": None,
}
SERVED = {**DEFAULTS, "device_name": "homeframe-hall"}
URL = "/api/panels/hall/android/voice"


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
    assert admin_client.get("/api/panels/hall").json()["tablet_voice"] == DEFAULTS
    assert _config(admin_client, token)["voice"] == SERVED
    # Only the config: a heartbeat reply says nothing of it.
    assert "voice" not in _report(admin_client, token, **ANDROID)


def test_the_default_name_is_esphome_shaped(admin_client: AdminClient) -> None:
    token = _tablet(admin_client, "guest_room")
    assert _config(admin_client, token)["voice"]["device_name"] == "homeframe-guest-room"


def test_a_change_is_kept_merged_and_pushed(app, admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    answer = admin_client.put(URL, json={"enabled": True, "wake_word": "alexa"})
    assert answer.status_code == 200, answer.text
    assert answer.json() == {**SERVED, "enabled": True, "wake_word": "alexa"}
    # Absent (or null) fields keep what is set.
    again = admin_client.put(URL, json={"name": "kitchen-voice", "wake_word": None})
    expected = {**DEFAULTS, "enabled": True, "wake_word": "alexa", "name": "kitchen-voice"}
    assert again.json() == {**expected, "device_name": "kitchen-voice"}
    assert _config(admin_client, token)["voice"] == {**expected, "device_name": "kitchen-voice"}
    assert admin_client.get("/api/panels/hall").json()["tablet_voice"] == expected
    assert sent == [{"type": "agent_config"}, {"type": "agent_config"}]
    actions = [row.get("action") for row in app.state.ctx.audit.tail()]
    assert actions.count("panel.android.voice") == 2


def test_the_second_wake_word_is_cleared_with_null(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    answer = admin_client.put(URL, json={"second_wake_word": None})
    assert answer.status_code == 200, answer.text
    assert answer.json()["second_wake_word"] is None
    assert _config(admin_client, token)["voice"]["second_wake_word"] is None
    # Not sent is not cleared: it stays none, and the first is now free to be anything.
    later = admin_client.put(URL, json={"wake_word": "hey_jarvis"})
    assert later.status_code == 200, later.text
    assert later.json()["second_wake_word"] is None


def test_the_name_is_cleared_with_an_empty_string(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    admin_client.put(URL, json={"name": "hall-voice"})
    answer = admin_client.put(URL, json={"name": ""})
    assert answer.status_code == 200, answer.text
    assert answer.json()["name"] is None
    assert _config(admin_client, token)["voice"]["device_name"] == "homeframe-hall"


def test_the_wake_sensitivity_is_served_and_cleared_with_null(
    app, admin_client: AdminClient,
) -> None:
    token = _tablet(admin_client)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    answer = admin_client.put(URL, json={"sensitivity": "more"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["sensitivity"] == "more"
    assert _config(admin_client, token)["voice"]["sensitivity"] == "more"
    assert sent == [{"type": "agent_config"}]
    # Not sent keeps it; null is back to standard.
    admin_client.put(URL, json={"wake_word": "alexa"})
    assert _config(admin_client, token)["voice"]["sensitivity"] == "more"
    admin_client.put(URL, json={"sensitivity": None})
    assert _config(admin_client, token)["voice"]["sensitivity"] is None
    assert admin_client.put(URL, json={"sensitivity": "extreme"}).status_code == 422


def test_bad_settings_are_refused(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    for body in (
        {"wake_word": "Okay Nabu"},
        {"wake_word": ""},
        {"second_wake_word": "hey-jarvis"},
        {"wake_word": "hey_jarvis"},  # the same as the second
        {"wake_word": "alexa", "second_wake_word": "alexa"},
        {"name": "Hall"},
        {"name": "-hall"},
        {"name": "hall_voice"},
        {"name": "h" * 32},
    ):
        assert admin_client.put(URL, json=body).status_code == 422, body
    assert admin_client.get("/api/panels/hall").json()["tablet_voice"] == DEFAULTS


def test_only_a_tablet_is_a_voice_satellite(admin_client: AdminClient) -> None:
    token = _tablet(admin_client, android=False)
    refused = admin_client.put(URL, json={"enabled": True})
    assert refused.status_code == 422
    assert "voice satellite" in refused.text
    _report(admin_client, token, screen_state="on", agent_version="0.2.4")
    # A wall has a satellite of its own (panels/av.py, test_screen_av.py),
    # served under the same key and off like the tablet's; the tablet's
    # route stays the tablet's.
    assert _config(admin_client, token)["voice"]["enabled"] is False
    assert admin_client.put("/api/panels/nobody/android/voice", json={}).status_code == 404


def test_the_route_is_admin_only(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    with without_session(admin_client) as anon:
        assert anon.put(URL, json={"enabled": True}).status_code in (401, 403)
