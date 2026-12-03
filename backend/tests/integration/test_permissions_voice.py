"""A Kid or Guest tablet's voice assistant is scoped, never the house's own
(#68, docs/PERMISSIONS.md "Voice").

Assist acts as Home Assistant's own user, past every check Homeframe makes, so
a wake word on a kid's or a guest's screen may only run through the Homeframe
integration's scoped agent. Pinned:

- while its screen is Kid or Guest, the tablet is served `voice.enabled: false`
  (with `held_by` and `held_why: routing`) until the integration reports its
  satellite runs through the scoped pipeline; then `enabled` as stored, with
  `scoped`;
- a profile whose voice is off (or an ended guest) keeps it off, and turning it
  on at the tablet is refused; other changes still save;
- every change of how the voice works asks the tablet to read its config again;
- the admin's panel views say which;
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


def _assign(admin: AdminClient, profile: str, **extra) -> None:
    current = admin.get("/api/permissions").json()["config"]
    screens = {"hall": {"profile": profile}} if profile != "adult" else {}
    response = admin.put("/api/permissions", json={
        **current, **extra, "screens": {f"panel:{k}": v for k, v in screens.items()}})
    assert response.status_code == 200, response.text


def _integration(admin: AdminClient) -> dict[str, str]:
    made = admin.post("/api/integration/tokens", json={"name": "Home Assistant"})
    assert made.status_code == 201, made.text
    return {"Authorization": f"Bearer {made.json()['token']}"}


def _report(admin: AdminClient, bearer: dict, routed: bool) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/integration/v1/voice/report", headers=bearer, json={
            "ready": True, "agent": "conversation.homeframe_scoped_voice",
            "pipeline": "Homeframe scoped voice",
            "screens": {"hall": {"routed": routed, "satellite": "assist_satellite.hall",
                                 "select": "select.hall_assistant"}}})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_a_kid_or_guest_tablets_voice_is_scoped_once_routed(app, admin_client, profile) -> None:
    token = _tablet(admin_client)
    bearer = _integration(admin_client)
    assert admin_client.put(URL, json={"enabled": True}).status_code == 200
    assert _served(admin_client, token)["enabled"] is True
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")

    _assign(admin_client, profile)
    voice = _served(admin_client, token)
    # Not routed through the scoped agent yet: off, and the tablet is told at once.
    assert voice["enabled"] is False and voice["held_by"] == profile
    assert voice["held_why"] == "routing"
    assert sent == [{"type": "agent_config"}], "the tablet must drop its wake word at once"
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["voice_held_by"] == profile and panel["voice_held_why"] == "routing"

    # The integration hears which tablets need the scoped assistant...
    with without_session(admin_client) as anon:
        asked = anon.post("/api/integration/v1/voice/report", headers=bearer,
                          json={"query": True}).json()
    assert asked["screens"] == [{"panel": "hall", "name": "Hall tablet", "room": None,
                                 "esphome": "homeframe-hall", "scope": profile}]
    # ... and once it says the satellite runs through the scoped pipeline, the
    # wake word is back, scoped.
    _report(admin_client, bearer, routed=True)
    voice = _served(admin_client, token)
    assert voice["enabled"] is True and voice["scoped"] == profile and "held_by" not in voice
    assert len(sent) == 2
    listed = next(p for p in admin_client.get("/api/panels").json()["panels"] if p["id"] == "hall")
    assert listed["voice_scoped"] == profile and "voice_held_by" not in listed

    # Someone points it elsewhere in Home Assistant: off again.
    _report(admin_client, bearer, routed=False)
    assert _served(admin_client, token)["enabled"] is False
    assert len(sent) == 3

    # The routing is not the admin's to fix at the tablet: its settings still save.
    renamed = admin_client.put(URL, json={"wake_word": "alexa", "enabled": True})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["enabled"] is False and renamed.json()["held_why"] == "routing"

    # Back to Adult: the house's own assistant, as the admin chose.
    _assign(admin_client, "adult")
    voice = _served(admin_client, token)
    assert voice["enabled"] is True and "held_by" not in voice and "scoped" not in voice
    assert "voice_held_by" not in admin_client.get("/api/panels/hall").json()


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_a_profiles_voice_turned_off_stays_off(admin_client, profile) -> None:
    token = _tablet(admin_client)
    bearer = _integration(admin_client)
    assert admin_client.put(URL, json={"enabled": True}).status_code == 200
    current = admin_client.get("/api/permissions").json()["config"]
    _assign(admin_client, profile, options={**current["options"],
                                            profile: {"voice": {"enabled": False}}})
    _report(admin_client, bearer, routed=True)
    voice = _served(admin_client, token)
    assert voice["enabled"] is False and voice["held_why"] == "profile_off"
    refused = admin_client.put(URL, json={"enabled": True})
    assert refused.status_code in (400, 422), refused.text
    assert "stays off" in refused.text
    # The integration is told this tablet needs nothing scoped: it has no voice.
    with without_session(admin_client) as anon:
        asked = anon.post("/api/integration/v1/voice/report", headers=bearer,
                          json={"query": True}).json()
    assert asked["screens"][0]["scope"] is None


@pytest.mark.parametrize("profile", ["simple", "admin", "adult"])
def test_other_profiles_leave_the_voice_alone(admin_client, profile) -> None:
    token = _tablet(admin_client)
    assert admin_client.put(URL, json={"enabled": True}).status_code == 200
    _assign(admin_client, profile)
    voice = _served(admin_client, token)
    assert voice["enabled"] is True and "held_by" not in voice and "scoped" not in voice
    assert admin_client.put(URL, json={"enabled": False}).status_code == 200


@pytest.mark.adversarial
def test_an_ended_guests_voice_stays_off(admin_client) -> None:
    token = _tablet(admin_client)
    bearer = _integration(admin_client)
    assert admin_client.put(URL, json={"enabled": True}).status_code == 200
    current = admin_client.get("/api/permissions").json()["config"]
    admin_client.put("/api/permissions", json={
        **current, "screens": {"panel:hall": {"profile": "guest", "expires": "2000-01-01"}}})
    _report(admin_client, bearer, routed=True)
    voice = _served(admin_client, token)
    assert voice["enabled"] is False and voice["held_why"] == "ended"
