"""Voice search's routes (api/voice.py) end to end against a pretend Home
Assistant: a panel listens in its own room, a person names one (and is offered
the rooms that can), a TV by its device token, the errors carry a code, and
nobody signed out can make a speaker listen."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.models.panel import Room
from homeframe.tv import store as tv_store
from homeframe.tv.tv_api import token_hash
from homeframe.voice.listen import VoiceListen
from tests.conftest import AdminClient, without_session

CSRF = "test-csrf-value"


class FakeHA:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.sentence = "something by the beatles"

    async def send_command(self, command, **payload):
        self.sent.append(payload)
        return {"response": {"id": None, "sentence": self.sentence}}


@pytest.fixture
def house(app):
    ctx = app.state.ctx
    ha = FakeHA()
    sat = SimpleNamespace(entity_id="assist_satellite.puck_den", domain="assist_satellite",
                          area_id="den", device_name="Voice", name="Den speaker", disabled=False)
    registry = SimpleNamespace(
        snapshot=SimpleNamespace(entities={sat.entity_id: sat}),
        get_area=lambda area: SimpleNamespace(name="Den") if area == "den" else None,
    )
    ctx._voice_listen = VoiceListen(  # noqa: SLF001
        SimpleNamespace(ha=ha, registry=registry, states=SimpleNamespace(get=lambda e: None),
                        panels=ctx.panels)
    )
    return ha


def panel_in(admin: AdminClient, app, panel_id: str, room: str | None) -> str:
    if room:
        app.state.ctx.panels.save_room(Room(id=room, name=room.title()))
    body = {"id": panel_id, "name": panel_id.title(), **({"room_id": room} if room else {})}
    created = admin.post("/api/panels", json=body)
    assert created.status_code == 201, created.text
    return created.json()["token"]


def as_panel(raw, token: str) -> dict:
    raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}


def test_a_panel_listens_in_its_own_room(admin_client: AdminClient, app, house) -> None:
    den = panel_in(admin_client, app, "den-wall", "den")
    hall = panel_in(admin_client, app, "hall-wall", "hall")
    with without_session(admin_client) as anon:
        status = anon.get("/api/voice", headers=as_panel(anon, den)).json()
        assert status["available"] is True and status["who"] == "screen" and "rooms" not in status
        # a panel's room is its own: it can't make another room listen
        heard = anon.post("/api/voice/listen", json={"room": "hall", "surface": "wall"},
                          headers=as_panel(anon, den))
        assert heard.status_code == 200, heard.text
        assert heard.json() == {"text": "something by the beatles", "room": "den"}
        assert house.sent[0]["service_data"]["entity_id"] == "assist_satellite.puck_den"

        assert anon.get("/api/voice", headers=as_panel(anon, hall)).json()["available"] is False
        none = anon.post("/api/voice/listen", json={}, headers=as_panel(anon, hall))
        assert none.status_code == 404 and none.json()["detail"]["code"] == "no_satellite"
        assert anon.post("/api/voice/cancel", json={}, headers=as_panel(anon, den)).json() == {
            "cancelled": False}


def test_the_ding_needs_no_sign_in(admin_client: AdminClient) -> None:
    """Home Assistant fetches it for the speaker, with no Homeframe session."""
    with without_session(admin_client) as anon:
        ding = anon.get("/api/voice/chime.wav")
    assert ding.status_code == 200 and ding.headers["content-type"] == "audio/wav"
    assert ding.content[:4] == b"RIFF"


def test_a_person_chooses_the_room(admin_client: AdminClient, house) -> None:
    status = admin_client.get("/api/voice").json()
    assert status["who"] == "person" and status["available"] is False
    assert status["rooms"] == [{"id": "den", "name": "Den"}]
    assert admin_client.post("/api/voice/listen", json={}).json()["detail"]["code"] == "no_room"
    heard = admin_client.post("/api/voice/listen", json={"room": "den", "surface": "phone"})
    assert heard.json()["text"] == "something by the beatles"
    house.sentence = ""
    silent = admin_client.post("/api/voice/listen", json={"room": "den"})
    assert silent.status_code == 422 and silent.json()["detail"]["code"] == "nothing_heard"


def test_a_tv_listens_in_its_room_by_its_token(admin_client: AdminClient, house) -> None:
    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "tv-den", "den", "Den TV", token_hash("tv-secret"), json.dumps({}), time.time(),
    )
    with without_session(admin_client) as anon:
        assert anon.post("/api/voice/listen", json={},
                         headers={"x-device-token": "wrong"}).status_code == 401
        heard = anon.post("/api/voice/listen", json={}, headers={"x-device-token": "tv-secret"})
        assert heard.status_code == 200, heard.text
        assert heard.json()["room"] == "den"
        assert anon.get("/api/voice", headers={"x-device-token": "tv-secret"}).json()["available"]


def test_nobody_signed_out_makes_a_speaker_listen(admin_client: AdminClient, house) -> None:
    with without_session(admin_client) as anon:
        assert anon.post("/api/voice/listen", json={"room": "den"}).status_code in (401, 403)
    assert house.sent == []
