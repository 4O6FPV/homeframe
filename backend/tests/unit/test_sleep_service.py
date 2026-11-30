"""The sleep service's wiring (sleep/service.py): where/ moving everyone out,
an alarm dismissed on the room's screen, and what reaches Home Assistant.
A fake context and clock; made-up rooms, people and panels."""

from __future__ import annotations

from datetime import UTC
from types import SimpleNamespace

from homeframe.sleep.config import RoomSleepConfig
from homeframe.sleep.service import SleepService
from homeframe.storage.json_store import JsonStore


class Clock:
    def __init__(self) -> None:
        self.t = 1_800_000_000.0  # 2027-01-15 08:00 UTC

    def __call__(self) -> float:
        return self.t


class Mqtt:
    def __init__(self) -> None:
        self.retained: dict[str, object] = {}

    def publish_retained(self, key, build) -> None:
        self.retained[key] = build

    def retire_retained(self, key, build) -> None:
        self.retained.pop(key, None)

    def state(self, key: str, topic: str) -> str | None:
        return dict(self.retained[key]("homeframe")).get(topic)


class Where:
    def __init__(self) -> None:
        self.people = [{"entity_id": "person.alex", "room": "den", "room_name": "Den"}]
        self.rooms = [{"id": "den", "occupied": None}, {"id": "kitchen", "occupied": True}]

    def snapshot(self) -> dict:
        return {"people": self.people, "rooms": self.rooms}


def make(tmp_path):
    rooms = {
        "den": SimpleNamespace(id="den", name="Den", cameras=[]),
        "kitchen": SimpleNamespace(id="kitchen", name="Kitchen", cameras=["kitchen_cam"]),
    }
    ctx = SimpleNamespace(
        store=JsonStore(tmp_path),
        panels=SimpleNamespace(get=lambda _p: None, get_room=rooms.get,
                               list_rooms=lambda: list(rooms.values())),
        audit=SimpleNamespace(record=lambda **_k: None),
        directives=SimpleNamespace(send=lambda *_a: None),
        mqtt=Mqtt(),
        where=Where(),
    )
    clock = Clock()
    service = SleepService(ctx, clock=clock, zone=lambda: UTC)
    service.set_room_config("den", RoomSleepConfig(
        occupancy_entities=["binary_sensor.den_radar"], panel_ids=["nightstand"],
        night_window={"start": "21:00", "end": "09:00"},
    ))
    return service, ctx, clock


def occupied(ctx) -> str | None:
    return ctx.mqtt.state("sleep:den", "homeframe/sleep/den/occupied/state")


def test_everyone_moving_to_another_occupied_room_clears_the_room(tmp_path) -> None:
    service, ctx, clock = make(tmp_path)
    service._observe("binary_sensor.den_radar", {"state": "on"}, clock.t)  # noqa: SLF001
    service.tick()
    assert occupied(ctx) == "ON"
    clock.t += 30
    service._observe("binary_sensor.den_radar", {"state": "off"}, clock.t)  # noqa: SLF001
    service.tick()
    assert occupied(ctx) == "ON"  # held: quiet is not gone
    clock.t += 60
    ctx.where.people = [{"entity_id": "person.alex", "room": "kitchen", "room_name": "Kitchen"}]
    service.tick()
    assert occupied(ctx) == "OFF"
    view = service.room_view("den")
    assert view["occupancy"]["reason"] == "Moved to Kitchen (where is everyone)"
    assert view["leave_cameras"] == ["kitchen_cam"]


def test_an_alarm_dismissed_on_the_rooms_screen_is_awake(tmp_path) -> None:
    service, ctx, clock = make(tmp_path)
    service._observe("binary_sensor.den_radar", {"state": "on"}, clock.t)  # noqa: SLF001
    clock.t -= 3600  # 07:00, in the night window
    service.tick()
    assert service.room_view("den")["sleep"]["state"] == "in_bed"
    service.alarm_dismissed(SimpleNamespace(panels=["elsewhere"]))
    assert service.room_view("den")["sleep"]["state"] == "in_bed"
    service.alarm_dismissed(SimpleNamespace(panels=["nightstand"]))
    view = service.room_view("den")["sleep"]
    assert (view["state"], view["reasons"]) == ("awake", ["Alarm dismissed"])
    assert ctx.mqtt.state("sleep:den", "homeframe/sleep/den/sleep/state") == "awake"


def test_settings_survive_a_restart(tmp_path) -> None:
    service, ctx, _clock = make(tmp_path)
    again = SleepService(ctx, zone=lambda: UTC)
    assert again.room_config("den") == service.room_config("den")
