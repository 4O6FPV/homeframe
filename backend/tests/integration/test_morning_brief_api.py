"""The morning brief over the wire (brief/): a person's settings, whose brief a
wall is given, and the TVs' config carrying it. Made-up people, rooms and
entities throughout; Home Assistant is not connected, so the calendars and the
weather are simply missing, which is itself the point of one test.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from homeframe.tv import pubsub, server, tv_api
from tests.conftest import AdminClient, without_session


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


def test_a_persons_calendars_and_brief_settings_round_trip(admin_client: AdminClient) -> None:
    first = admin_client.patch("/api/people/person_alex", json={
        "entity_id": "person.alex", "calendar": "calendar.alex_work",
    }).json()
    assert first["calendars"] == ["calendar.alex_work"], "the single calendar reads as their list"
    saved = admin_client.patch("/api/people/person_alex", json={
        "calendars": ["calendar.alex_work", "calendar.alex_home", "calendar.alex_work"],
        "brief": {"travel_time": "sensor.alex_travel", "sleep_duration": " ", "everywhere": True},
    })
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["calendars"] == ["calendar.alex_work", "calendar.alex_home"]
    assert body["calendar"] is None
    assert body["brief"] == {
        "travel_time": "sensor.alex_travel",
        "commutes": [],
        "sleep_duration": None,
        "everywhere": True,
    }
    assert (
        admin_client.patch(
            "/api/people/person_alex", json={"calendars": ["sensor.nope"]}
        ).status_code
        == 422
    )
    assert admin_client.patch("/api/people/person_alex",
                              json={"brief": {"travel_time": "not an id"}}).status_code == 422
    cleared = admin_client.patch("/api/people/person_alex", json={"calendars": []}).json()
    assert cleared["calendars"] == []


def _panel(admin_client: AdminClient, panel_id: str, room: str) -> str:
    created = admin_client.post(
        "/api/panels", json={"id": panel_id, "name": panel_id, "room_id": room}
    )
    assert created.status_code == 201, created.text
    return admin_client.post(f"/api/panels/{panel_id}/token").json()["token"]


def test_a_wall_gets_the_brief_of_the_person_in_its_room_and_no_one_elses(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    admin_client.patch(
        "/api/people/person_alex", json={"entity_id": "person.alex", "display_name": "Alex"}
    )
    bedroom = _panel(admin_client, "bedroom-wall", "bedroom")
    kitchen = _panel(admin_client, "kitchen-wall", "kitchen")
    rooms = {"person.alex": "bedroom"}
    monkeypatch.setattr(app.state.ctx.where, "room_of", lambda entity: rooms.get(entity))

    with without_session(admin_client) as screen:
        here = screen.get("/api/brief/here", headers={"X-Panel-Token": bedroom})
        there = screen.get("/api/brief/here", headers={"X-Panel-Token": kitchen})
        nobody = screen.get("/api/brief/here")
    assert here.status_code == 200, here.text
    assert here.json()["brief"]["person"]["name"] == "Alex"
    # Nothing could be read (no Home Assistant): no calendar, weather or sleep, and no error.
    assert set(here.json()["brief"]) == {"person", "date"}
    assert there.json()["brief"]["person"] is None
    assert nobody.status_code == 401


def test_an_admin_previews_a_persons_brief_and_a_wall_cannot(admin_client: AdminClient) -> None:
    admin_client.patch(
        "/api/people/person_alex", json={"entity_id": "person.alex", "display_name": "Alex"}
    )
    preview = admin_client.get("/api/brief/here", params={"person": "person.alex"}).json()
    assert preview["brief"]["person"]["name"] == "Alex"
    wall = _panel(admin_client, "hall-wall", "hall")
    with without_session(admin_client) as screen:
        asked = screen.get(
            "/api/brief/here", params={"person": "person.alex"}, headers={"X-Panel-Token": wall}
        )
    assert asked.json()["brief"]["person"] is None


def test_a_signed_in_account_without_a_person_gets_the_houses(admin_client: AdminClient) -> None:
    body = admin_client.get("/api/brief/here").json()
    assert body["brief"]["person"] is None


def test_a_tvs_config_carries_the_brief_for_its_room(
    admin_client: AdminClient, monkeypatch
) -> None:
    tv = TestClient(server.create_tv_app())
    asked = []

    async def brief(room, calendars, weather):
        asked.append(room)
        return {"person": {"entity_id": "person.alex", "id": "person_alex", "name": "Alex"},
                "date": "2026-11-02", "sleep": {"minutes": 440}}

    monkeypatch.setattr(tv_api, "morning_brief", brief)
    created = admin_client.post(
        "/api/tv-hub/tvs", json={"id": "bedroom", "room": "bedroom", "name": "Bedroom"}
    )
    assert created.status_code == 200, created.text
    token = created.json()["token"]
    sent = tv.get("/api/tv/config", headers={"x-device-token": token}).json()
    assert sent["brief"]["sleep"] == {"minutes": 440}
    assert asked[-1] == "bedroom"

    async def broken(room, calendars, weather):
        raise RuntimeError("no brief today")

    monkeypatch.setattr(tv_api, "morning_brief", broken)
    assert "brief" not in tv.get("/api/tv/config", headers={"x-device-token": token}).json()


def test_a_tv_is_sent_a_fresh_config_just_before_its_morning_screen(monkeypatch) -> None:
    hub = pubsub.Hub()
    order: list[str] = []

    async def send(tv_id, message):
        order.append(f"{tv_id}:{message.get('action') or message.get('type')}")
        return True

    async def before(tv_id, message):
        if message.get("action") == "show_morning":
            await send(tv_id, {"type": "config"})

    monkeypatch.setattr(hub, "send", send)
    monkeypatch.setattr("homeframe.tv.store.q", lambda *_: [{"id": "bedroom", "room": "bedroom"}])
    hub.before_command = before
    asyncio.run(
        hub.broadcast({"type": "command", "action": "show_morning", "data": {}}, ["bedroom"])
    )
    asyncio.run(hub.broadcast({"type": "command", "action": "go_home", "data": {}}, None))
    assert order == ["bedroom:config", "bedroom:show_morning", "bedroom:go_home"]


def test_a_persons_brief_in_the_morning_counts_once_per_screen_for_the_report(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    """The household report's "morning briefs" (#239): a person's brief read
    in the morning, once per screen a day; the house's and a preview never."""
    from homeframe.moments import morning
    from homeframe.system import household_report as hr

    heard: list[tuple[str, str]] = []
    hr.bind(SimpleNamespace(happened=lambda moment, once="": heard.append((moment, once))))
    try:
        monkeypatch.setattr(morning, "is_morning", lambda now: True)
        admin_client.patch(
            "/api/people/person_alex", json={"entity_id": "person.alex", "display_name": "Alex"}
        )
        bedroom = _panel(admin_client, "bedroom-wall", "bedroom")
        kitchen = _panel(admin_client, "kitchen-wall", "kitchen")
        monkeypatch.setattr(app.state.ctx.where, "room_of",
                            lambda entity: {"person.alex": "bedroom"}.get(entity))
        admin_client.get("/api/brief/here", params={"person": "person.alex"})  # a preview
        with without_session(admin_client) as screen:
            for token in (bedroom, bedroom, kitchen):
                screen.get("/api/brief/here", headers={"X-Panel-Token": token})
        assert heard == [("morning_briefs", "panel:bedroom-wall")] * 2
    finally:
        hr.bind(None)
