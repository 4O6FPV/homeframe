"""Notes, announcements and alerts reach every kind of screen (Phase 4, 2026-10-30).

A family note shows on the walls in its rooms as well as the TVs; an
announcement goes over the walls as a timed card as well as the TVs' card; the
screens' own rule alerts show on the TVs as chips (Home Assistant's own reach
them from HA already).
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.tv import pubsub
from tests.doubles.boards import window_board


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture
def tv_sent(monkeypatch):
    """What the TVs were sent, by room filter."""
    sent: list[tuple[dict, list[str] | None]] = []

    async def broadcast(message, rooms=None):
        sent.append((message, rooms))
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)
    return sent


def _wall(admin, app, panel_id: str, room: str) -> list[dict]:
    if not admin.get("/api/dashboards").json()["dashboards"]:
        admin.put("/api/dashboards/kitchen-window", json=window_board("kitchen-window"))
        admin.post("/api/dashboards/kitchen-window/publish", params={"force": True})
    created = admin.post("/api/panels", json={
        "id": panel_id, "name": panel_id, "room_id": room, "dashboard_id": "kitchen-window",
    })
    assert created.status_code == 201, created.text
    seen: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, seen.append, kind="browser")
    return seen


def test_a_note_reaches_the_walls_in_its_rooms(admin_client, app, tv_sent) -> None:
    kitchen = _wall(admin_client, app, "kitchen", "kitchen")
    office = _wall(admin_client, app, "desk", "office")

    added = admin_client.post(
        "/api/tv-hub/notes", json={"text": "Pick up milk", "rooms": ["kitchen"], "hours": 2}
    )
    assert added.status_code == 200, added.text

    to_kitchen = [d for d in kitchen if d.get("type") == "notes"][-1]["notes"]
    to_office = [d for d in office if d.get("type") == "notes"][-1]["notes"]
    assert [n["text"] for n in to_kitchen] == ["Pick up milk"]
    assert to_office == []

    admin_client.delete(f"/api/tv-hub/notes/{added.json()['id']}")
    assert [d for d in kitchen if d.get("type") == "notes"][-1]["notes"] == []


def test_an_announcement_is_a_timed_card_on_the_walls_and_the_tvs(
    admin_client, app, tv_sent
) -> None:
    from homeframe.system import household_report as hr

    kitchen = _wall(admin_client, app, "kitchen", "kitchen")
    office = _wall(admin_client, app, "desk", "office")

    heard: list[str] = []
    hr.bind(SimpleNamespace(happened=lambda moment, once="": heard.append(moment)))
    try:
        out = admin_client.post(
            "/api/tv-hub/announce",
            json={"text": "Dinner is ready", "rooms": ["kitchen"], "seconds": 45},
        )
    finally:
        hr.bind(None)
    # The household report counts one announcement, not what it said (#239).
    assert heard == ["announcements"]

    assert out.status_code == 200, out.text
    assert out.json()["walls"] == ["kitchen"]
    toast = [d for d in kitchen if d.get("type") == "toast"][-1]
    assert (toast["message"], toast["seconds"]) == ("Dinner is ready", 45)
    assert not [d for d in office if d.get("type") == "toast"]
    message, rooms = tv_sent[-1]
    assert message["action"] == "announce" and rooms == ["kitchen"]


def test_rule_alerts_show_on_the_tvs_and_clear(app, tv_sent) -> None:
    watcher = app.state.ctx.alert_watcher
    door = {"rule_id": "doors", "entity_id": "binary_sensor.back_door", "text": "Back door is open",
            "name": "Back door", "severity": "warning", "seconds": 60}
    house = {"rule_id": "house:washer", "entity_id": "house.washer", "text": "Washer is done",
             "name": "Washer", "severity": "info", "seconds": 1}
    health = {"rule_id": "offline", "entity_id": "panel.desk", "text": "Desk is offline",
              "name": "Desk", "severity": "warning", "seconds": 1}

    async def run() -> None:
        watcher._sync_tvs([door, house, health])
        await asyncio.gather(*watcher._tv_tasks)
        watcher._sync_tvs([])
        await asyncio.gather(*watcher._tv_tasks)

    asyncio.run(run())
    actions = [(m["action"], m["data"]["key"]) for m, _ in tv_sent]
    assert actions == [
        ("show_alert", "screens-doors-binary_sensor.back_door"),
        ("clear_alert", "screens-doors-binary_sensor.back_door"),
    ]
