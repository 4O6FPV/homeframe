"""The intercom's routes end to end (api/intercom.py): a tablet that says it can
talk is offered rooms, rings another, the other answers with its own token, the
audio socket relays a frame, and a puck's clip is served once by its token."""

from __future__ import annotations

import pytest

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.intercom.calls import intercom_of
from homeframe.models.panel import Room
from tests.conftest import AdminClient, without_session

CSRF = "test-csrf-value"


@pytest.fixture
def two_tablets(admin_client: AdminClient, app):
    ctx = app.state.ctx
    ctx.panels.save_room(Room(id="bedroom", name="Bedroom"))
    ctx.panels.save_room(Room(id="living_room", name="Living room"))
    tokens = {}
    for panel_id, room in (("bedside", "bedroom"), ("lounge", "living_room")):
        created = admin_client.post(
            "/api/panels", json={"id": panel_id, "name": panel_id.title(), "room_id": room}
        )
        assert created.status_code == 201, created.text
        tokens[panel_id] = created.json()["token"]
        # Standing in for the app's agent socket: `has_agent` is what can_talk reads.
        ctx.directives.subscribe(panel_id, lambda directive: None, kind="agent")
    with without_session(admin_client) as anon:
        for panel_id, token in tokens.items():
            reported = anon.post(
                "/api/agent/report",
                json={"platform": "android", "intercom": True},
                headers={"X-Panel-Token": token},
            )
            assert reported.status_code == 200, reported.text
    return admin_client, tokens


def as_panel(raw, token: str) -> dict:
    raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}


def test_a_tablet_calls_another_and_the_audio_is_relayed(two_tablets) -> None:
    admin, tokens = two_tablets
    with without_session(admin) as anon:
        bedside = as_panel(anon, tokens["bedside"])
        lounge = as_panel(anon, tokens["lounge"])
        overview = anon.get("/api/intercom", headers=bedside).json()
        assert overview["can_call"] is True and overview["audio"] == "native"
        assert [r["target"] for r in overview["rooms"]] == ["room:living_room"]

        placed = anon.post(
            "/api/intercom/calls", json={"target": "room:living_room"}, headers=bedside
        )
        assert placed.status_code == 200, placed.text
        call_id = placed.json()["id"]
        ringing = anon.get("/api/intercom", headers=lounge).json()["calls"]
        assert ringing[0]["state"] == "ringing" and ringing[0]["role"] == "callee"
        assert (
            anon.post(f"/api/intercom/calls/{call_id}/answer", headers=bedside).status_code == 409
        )
        answered = anon.post(f"/api/intercom/calls/{call_id}/answer", headers=lounge)
        assert answered.json()["state"] == "live"

        with (
            anon.websocket_connect(
                f"/api/intercom/ws?call={call_id}", headers={"X-Panel-Token": tokens["lounge"]}
            ) as lounge_ws,
            anon.websocket_connect(
                f"/api/intercom/ws?call={call_id}", headers={"X-Panel-Token": tokens["bedside"]}
            ) as bedside_ws,
        ):
            bedside_ws.send_bytes(b"\x10\x20" * 160)
            assert lounge_ws.receive_bytes() == b"\x10\x20" * 160
            hung = anon.post(f"/api/intercom/calls/{call_id}/hangup", headers=bedside)
            assert hung.json()["state"] == "ended"


def test_a_pi_without_a_microphone_cannot_call(admin_client: AdminClient, app) -> None:
    created = admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    token = created.json()["token"]
    with without_session(admin_client) as anon:
        headers = as_panel(anon, token)
        assert anon.get("/api/intercom", headers=headers).json()["can_call"] is False
        refused = anon.post("/api/intercom/calls", json={"target": "room:bedroom"}, headers=headers)
        assert refused.status_code == 403


def test_a_clip_is_served_by_its_token_only(app, admin_client: AdminClient) -> None:
    service = intercom_of(app.state.ctx)
    service._clips["a" * 32] = (b"RIFFdataWAVE", service._clock() + 60)  # noqa: SLF001
    assert admin_client.get("/api/intercom/clips/" + "a" * 32 + ".wav").content == b"RIFFdataWAVE"
    assert admin_client.get("/api/intercom/clips/" + "b" * 32 + ".wav").status_code == 404
    assert admin_client.get("/api/intercom/clips/nope.wav").status_code == 404


def test_the_app_sends_a_message_with_its_device_token_alone(two_tablets) -> None:
    """The tablet app's native upload carries X-Panel-Token and nothing else:
    no CSRF pair, no cookie. A 403 there kept every message off the speakers
    (the bedside, 2026-11-03)."""
    admin, tokens = two_tablets
    with without_session(admin) as anon:
        anon.cookies.clear()
        sent = anon.post(
            "/api/intercom/calls/" + "0" * 16 + "/clip",
            content=b"RIFF0000WAVE",
            headers={"X-Panel-Token": tokens["bedside"], "Content-Type": "audio/wav"},
        )
        assert sent.status_code != 403, sent.text
