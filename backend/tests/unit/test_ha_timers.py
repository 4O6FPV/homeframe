"""A board's Home Assistant timer rings on the walls when it finishes (alerts/ha_timers.py)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import homeframe.alerts.ha_timers as ha_timers
from homeframe.alerts.ha_timers import HaTimerRinger, alert_key, tile_timers


class Board:
    def __init__(self, data):
        self._data = data

    def model_dump(self):
        return self._data


class House:
    def __init__(self) -> None:
        self.alerts: dict[str, dict] = {}
        self.dismissed: list[str] = []

    def raise_alert(self, *, key, title, message="", kind="info", severity="info", seconds=0, **_):
        self.alerts[key] = {
            "title": title,
            "message": message,
            "kind": kind,
            "severity": severity,
            "seconds": seconds,
        }

    async def dismiss(self, key, *, caller):
        self.alerts.pop(key, None)
        self.dismissed.append(key)
        return True


def ctx_with(boards):
    states = {"timer.kitchen": {"attributes": {"friendly_name": "Kitchen Timer"}}}
    return SimpleNamespace(
        dashboards=SimpleNamespace(list_published=lambda: boards),
        states=SimpleNamespace(get=states.get),
        house=House(),
    )


KITCHEN = Board(
    {
        "pages": [
            {
                "widgets": [
                    {
                        "type": "window",
                        "config": {
                            "tiles": [
                                {"kind": "timer", "label": "Timer", "entity": "timer.kitchen"},
                                {"kind": "light", "entities": ["light.a"]},
                            ]
                        },
                    }
                ]
            }
        ]
    }
)


def test_only_timers_on_a_timer_tile_are_watched() -> None:
    other = Board(
        {
            "bedtime": {"timer": "timer.goodnight"},
            "tiles": [{"kind": "entity", "entity": "timer.x"}],
        }
    )
    assert tile_timers([KITCHEN, other]) == {"timer.kitchen"}


def finish(ringer, entity_id, *, before=None):
    async def run() -> None:
        ringer.on_event({"event_type": "timer.finished", "data": {"entity_id": entity_id}})
        if before:
            before()
        await asyncio.sleep(0.05)

    asyncio.run(run())


def test_a_tile_timer_that_finishes_rings_like_a_cook_timer(monkeypatch) -> None:
    monkeypatch.setattr(ha_timers, "HOUSE_SAYS_WITHIN", 0.01)
    ctx = ctx_with([KITCHEN])
    finish(HaTimerRinger(ctx), "timer.kitchen")
    alert = ctx.house.alerts[alert_key("timer.kitchen")]
    assert alert["kind"] == "timer"
    assert alert["title"] == "Kitchen Timer is done"


def test_it_does_not_ring_twice_when_the_house_says_so_itself(monkeypatch) -> None:
    monkeypatch.setattr(ha_timers, "HOUSE_SAYS_WITHIN", 0.01)
    ctx = ctx_with([KITCHEN])
    # The house's own automation raises its alert a moment later.
    finish(
        HaTimerRinger(ctx),
        "timer.kitchen",
        before=lambda: ctx.house.raise_alert(key="timer-kitchen", title="Kitchen timer is done"),
    )
    assert list(ctx.house.alerts) == ["timer-kitchen"]


def test_an_automation_timer_does_not_ring(monkeypatch) -> None:
    monkeypatch.setattr(ha_timers, "HOUSE_SAYS_WITHIN", 0.01)
    ctx = ctx_with([KITCHEN])
    finish(HaTimerRinger(ctx), "timer.goodnight")
    assert ctx.house.alerts == {}


def test_starting_it_again_answers_the_ring_everywhere(monkeypatch) -> None:
    monkeypatch.setattr(ha_timers, "HOUSE_SAYS_WITHIN", 0.01)
    ctx = ctx_with([KITCHEN])
    ringer = HaTimerRinger(ctx)

    async def run() -> None:
        ringer.on_event({"event_type": "timer.finished", "data": {"entity_id": "timer.kitchen"}})
        await asyncio.sleep(0.05)
        ringer.on_event({"event_type": "timer.started", "data": {"entity_id": "timer.kitchen"}})
        await asyncio.sleep(0)

    asyncio.run(run())
    assert ctx.house.alerts == {}
    assert ctx.house.dismissed == [alert_key("timer.kitchen")]
