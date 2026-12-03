"""A Kid or Guest tablet's voice assistant is off, and stays off (docs/PERMISSIONS.md, "Voice").

Assist acts as Home Assistant's own user, past every check Homeframe makes, so
a wake word on a kid's or a guest's screen could unlock the front door. Pinned:

- the tablet is served `voice.enabled: false` (with `held_by`) while its screen
  is Kid or Guest, whatever is stored; the stored setting comes back after;
- turning it on is refused while the profile holds; other changes still save;
- a profile change that holds (or lets go of) the voice asks the tablet to read
  its config again at once;
- the admin's panel views say which profile holds it;
- Simple, Adult and Admin leave it alone.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session

ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.3.0", "plugged": True}
URL = "/api/panels/hall/android/voice"


def _tablet(admin: AdminClient) -> str:
    assert admin.post("/api/panels", json={"id": "hall", "name": "Hall tablet"}).status_code == 201
    token = admin.post("/api/panels/hall/token").json()["token"]
    with without_session(admin) as anon:
        assert anon.post("/api/agent/report", json=ANDROID,
                         headers={"X-Panel-Token": token}).status_code == 200
    return token


def _served(admin: AdminClient, token: str) -> dict:
    with without_session(admin) as anon:
        response = anon.get("/api/agent/config", headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()["voice"]


def _assign(admin: AdminClient, profile: str) -> None:
    current = admin.get("/api/permissions").json()["config"]
    screens = {"hall": {"profile": profile}} if profile != "adult" else {}
    response = admin.put("/api/permissions", json={
        **current, "screens": {f"panel:{k}": v for k, v in screens.items()}})
    assert response.status_code == 200, response.text


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_a_kid_or_guest_tablets_voice_is_held_off(app, admin_client, profile) -> None:
    token = _tablet(admin_client)
    assert admin_client.put(URL, json={"enabled": True}).status_code == 200
    assert _served(admin_client, token)["enabled"] is True
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")

    _assign(admin_client, profile)
    voice = _served(admin_client, token)
    assert voice["enabled"] is False and voice["held_by"] == profile
    assert sent == [{"type": "agent_config"}], "the tablet must drop its wake word at once"
    assert admin_client.get("/api/panels/hall").json()["voice_held_by"] == profile
    listed = next(p for p in admin_client.get("/api/panels").json()["panels"] if p["id"] == "hall")
    assert listed["voice_held_by"] == profile

    # Not while the profile holds, however it is asked.
    refused = admin_client.put(URL, json={"enabled": True})
    assert refused.status_code in (400, 422), refused.text
    assert "stays off" in refused.text
    assert _served(admin_client, token)["enabled"] is False
    # Its other settings still save; it stays off.
    renamed = admin_client.put(URL, json={"wake_word": "alexa"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["enabled"] is False and renamed.json()["held_by"] == profile

    # Back to Adult: what the admin chose before comes back, and the tablet is told.
    _assign(admin_client, "adult")
    voice = _served(admin_client, token)
    assert voice["enabled"] is True and "held_by" not in voice
    assert sent[-1] == {"type": "agent_config"} and len(sent) == 3
    assert "voice_held_by" not in admin_client.get("/api/panels/hall").json()


@pytest.mark.parametrize("profile", ["simple", "admin", "adult"])
def test_other_profiles_leave_the_voice_alone(admin_client, profile) -> None:
    token = _tablet(admin_client)
    assert admin_client.put(URL, json={"enabled": True}).status_code == 200
    _assign(admin_client, profile)
    voice = _served(admin_client, token)
    assert voice["enabled"] is True and "held_by" not in voice
    assert admin_client.put(URL, json={"enabled": False}).status_code == 200


@pytest.mark.adversarial
def test_an_ended_guests_voice_stays_off(admin_client) -> None:
    token = _tablet(admin_client)
    assert admin_client.put(URL, json={"enabled": True}).status_code == 200
    current = admin_client.get("/api/permissions").json()["config"]
    admin_client.put("/api/permissions", json={
        **current, "screens": {"panel:hall": {"profile": "guest", "expires": "2000-01-01"}}})
    assert _served(admin_client, token)["enabled"] is False
