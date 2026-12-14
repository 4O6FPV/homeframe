"""Official weather alerts on the TVs (#240, tv/weather_alerts.py): the line's
alerts in a TV's config, sent again when they change, and waking a TV that
asked: never one that did not, and never in its quiet hours unless the alert
is Extreme and the TV asked for that too."""

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from homeframe.core.errors import Invalid
from homeframe.tv import config
from homeframe.tv import weather_alerts as tva

STORM = {
    "id": "urn:oid:example.1", "event": "Winter Storm Warning", "severity": "severe",
    "headline": "Winter Storm Warning issued by NWS Example Office",
    "until": "2026-12-11T20:00:00+00:00", "description": "Heavy snow. " * 400,
    "instruction": "Travel only in an emergency.", "sender": "NWS Example Office",
}
TORNADO = {**STORM, "id": "urn:oid:example.7", "event": "Tornado Warning", "severity": "extreme"}
NOON = datetime(2026, 12, 11, 12, 0)
MIDNIGHT = datetime(2026, 12, 11, 23, 30)


class House:
    def __init__(self, tvs: dict[str, dict[str, Any]], *, rooms: dict[str, str] | None = None,
                 now: datetime = NOON) -> None:
        self.tvs = tvs
        self.rooms = rooms or {tv_id: tv_id for tv_id in tvs}
        self.now = now
        self.alerts: list[dict[str, Any]] = []
        self.woke: list[str] = []
        self.pushed: list[str] = []
        self.night_walls: set[str] = set()
        self.fails: dict[str, str] = {}
        panels = [SimpleNamespace(id="wall-bedroom", room_id="bedroom")]
        self.ctx = SimpleNamespace(
            local=SimpleNamespace(official_alerts=lambda: list(self.alerts)),
            panels=SimpleNamespace(list=lambda: panels),
            screens=SimpleNamespace(is_night=lambda panel: panel.id in self.night_walls),
        )

        async def wake(tv_id: str) -> str | None:
            if tv_id in self.fails:
                return self.fails[tv_id]
            self.woke.append(tv_id)
            return None

        async def push(tv_id: str) -> bool:
            self.pushed.append(tv_id)
            return True

        self.service = tva.TvWeatherAlerts(
            self.ctx, rows=self.rows, wake=wake, push=push, now=lambda: self.now
        )

    def rows(self) -> list[dict[str, Any]]:
        return [
            {"id": tv_id, "room": self.rooms[tv_id], "config": json.dumps(cfg)}
            for tv_id, cfg in self.tvs.items()
        ]


# --- off until asked for -----------------------------------------------------------


def test_every_switch_is_off_for_a_new_tv_and_for_one_stored_before_them() -> None:
    fresh = config.default_config("den")
    assert fresh["weather_alerts"] is False
    assert fresh["wake_for_weather"] is False
    assert fresh["wake_for_weather_at_night"] is False
    house = House({"den": {}})
    house.alerts = [STORM]
    assert house.service.for_tv({}) == []
    assert house.service.for_tv({"weather_alerts": "yes"}) == []


def test_a_switch_is_on_or_off_and_nothing_else() -> None:
    cfg = config.default_config("den")
    assert config.merge(cfg, {"wake_for_weather": True})["wake_for_weather"] is True
    for key in config.WEATHER_SWITCHES:
        with pytest.raises(Invalid):
            config.merge(cfg, {key: "true"})


# --- the line ----------------------------------------------------------------------


def test_a_tv_that_shows_them_is_sent_the_first_few_with_their_text_cut() -> None:
    house = House({"den": {"weather_alerts": True}})
    assert house.service.for_tv({"weather_alerts": True}) == []
    house.alerts = [TORNADO, STORM, STORM, STORM, STORM]
    sent = house.service.for_tv({"weather_alerts": True})
    assert len(sent) == tva.MAX_ALERTS
    assert sent[0] == {
        "event": "Tornado Warning", "severity": "extreme",
        "headline": "Winter Storm Warning issued by NWS Example Office",
        "until": "2026-12-11T20:00:00+00:00", "sender": "NWS Example Office",
        "description": ("Heavy snow. " * 400)[:4000],
        "instruction": "Travel only in an emergency.",
    }
    # An alert with none of the long text still says the empty words.
    assert tva.for_screen([{"event": "Wind Advisory"}])[0]["description"] == ""


def test_alerts_that_cannot_be_read_are_no_alerts() -> None:
    house = House({"den": {"weather_alerts": True}})

    def broken() -> list[dict[str, Any]]:
        raise RuntimeError("no")

    house.ctx.local.official_alerts = broken
    assert house.service.for_tv({"weather_alerts": True}) == []
    assert tva.TvWeatherAlerts(SimpleNamespace()).current() == []


async def test_only_the_tvs_that_show_them_get_a_new_config_and_only_on_a_change() -> None:
    house = House(
        {"den": {"weather_alerts": True}, "bedroom": {}, "office": {"wake_for_weather": True}}
    )
    await house.service.tick()
    assert house.pushed == []
    house.alerts = [STORM]
    await house.service.tick()
    await house.service.tick()
    assert house.pushed == ["den"]
    # Its full text changing is news too: the TV's weather screen opens it (#240).
    house.alerts = [{**STORM, "description": "Less snow."}]
    await house.service.tick()
    assert house.pushed == ["den", "den"]
    # What a TV is never sent (its id, area) changing is not.
    house.alerts = [{**STORM, "description": "Less snow.", "area": "Elsewhere"}]
    await house.service.tick()
    assert house.pushed == ["den", "den"]
    house.alerts = []
    await house.service.tick()
    assert house.pushed == ["den", "den", "den"]


# --- waking ------------------------------------------------------------------------


async def test_no_tv_is_woken_unless_it_asked() -> None:
    house = House(
        {"den": {}, "bedroom": {"weather_alerts": True, "wake_for_weather_at_night": True}}
    )
    assert await house.service.wake(TORNADO, {"all"}) == []
    assert house.woke == []


async def test_a_tv_that_asked_is_woken_in_the_rooms_told() -> None:
    house = House({"den": {"wake_for_weather": True}, "office": {"wake_for_weather": True}})
    assert await house.service.wake(STORM, {"Den"}) == ["den"]
    assert await house.service.wake(STORM, {"all"}) == ["den", "office"]


@pytest.mark.parametrize(
    ("bedtime", "now", "quiet"),
    [
        ({}, NOON, False),
        ({}, MIDNIGHT, True),
        ({}, datetime(2026, 12, 11, 5, 59), True),
        ({}, datetime(2026, 12, 11, 6, 0), False),
        # Its own hours, whether or not it dims for bedtime.
        ({"enabled": False, "after": "20:00", "until": "07:30"}, datetime(2026, 12, 11, 7), True),
        ({"after": "13:00", "until": "15:00"}, datetime(2026, 12, 11, 14, 0), True),
        ({"after": "13:00", "until": "15:00"}, MIDNIGHT, False),
        # Hours that are not times are the usual ones; the same time twice is no night.
        ({"after": "late", "until": None}, MIDNIGHT, True),
        ({"after": "08:00", "until": "08:00"}, MIDNIGHT, False),
    ],
)
def test_a_tvs_own_night(bedtime: dict[str, Any], now: datetime, quiet: bool) -> None:
    assert tva.in_bedtime({"bedtime": bedtime}, now) is quiet
    assert tva.in_bedtime({}, MIDNIGHT) is True


async def test_at_night_a_tv_stays_off_unless_it_asked_for_extreme_alerts() -> None:
    house = House(
        {"den": {"wake_for_weather": True},
         "bedroom": {"wake_for_weather": True, "wake_for_weather_at_night": True}},
        now=MIDNIGHT,
    )
    # Severe at night: nobody, whatever they chose.
    assert await house.service.wake(STORM, {"all"}) == []
    # Extreme at night: only the TV that asked for that.
    assert await house.service.wake(TORNADO, {"all"}) == ["bedroom"]
    house.now = NOON
    assert await house.service.wake(STORM, {"all"}) == ["den", "bedroom"]


async def test_a_wall_in_its_night_in_the_tvs_room_keeps_the_tv_off_by_day_too() -> None:
    house = House({"bedroom": {"wake_for_weather": True}, "den": {"wake_for_weather": True}})
    house.night_walls = {"wall-bedroom"}
    assert await house.service.wake(STORM, {"all"}) == ["den"]


async def test_a_tv_that_cannot_be_woken_does_not_stop_the_next() -> None:
    house = House({"den": {"wake_for_weather": True}, "office": {"wake_for_weather": True}})
    house.fails = {"den": "No address for the TV yet"}
    assert await house.service.wake(STORM, {"all"}) == ["office"]
