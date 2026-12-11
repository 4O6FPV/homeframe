"""Official weather alerts read from Home Assistant's alert entities (#240,
standalone/ha_alerts.py): the three documented shapes, the watch that reads
the chosen entities, and Home Assistant's weather entities carrying them.
Every place, id and text here is made up."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from homeframe.alerts.house import HouseContracts
from homeframe.ha.states import StateStore
from homeframe.standalone import ha_alerts as ha
from homeframe.standalone import weather_alerts as wa
from homeframe.standalone.model import HaWeatherAlerts

NOW = datetime.now(UTC).replace(microsecond=0)


def _at(hours: float) -> str:
    return (NOW + timedelta(hours=hours)).isoformat()


def nws_sensor(*alerts: dict[str, Any]) -> dict[str, Any]:
    """The `nws_alerts` sensor: the count, and the alerts in `Alerts`."""
    return {"state": str(len(alerts)), "attributes": {"Alerts": list(alerts)}}


def nws_alert(number: int, **changes: Any) -> dict[str, Any]:
    return {
        "Event": "Winter Storm Warning",
        "ID": f"00000000-0000-0000-0000-{number:012d}",
        "URL": f"https://api.weather.gov/alerts/example-{number}",
        "Headline": "HEAVY SNOW EXPECTED IN EXAMPLE COUNTY",
        "Type": "Alert", "Status": "Actual", "Severity": "Severe", "Certainty": "Likely",
        "Sent": _at(-1), "Onset": _at(1), "Expires": _at(3), "Ends": _at(6),
        "AreasAffected": "Example County",
        "Description": "Heavy snow expected.", "Instruction": "Travel only in an emergency.",
        **changes,
    }


METEOALARM = {
    "state": "on",
    "attributes": {
        "attribution": "Information provided by MeteoAlarm",
        "awareness_level": "3; orange; Severe",
        "awareness_type": "1; Wind",
        "event": "Severe wind warning",
        "headline": "Orange wind warning for Example Region",
        "description": "Gusts over the hills.",
        "instruction": "Secure loose objects.",
        "onset": _at(-2), "effective": _at(-3), "expires": _at(5),
        "severity": "Severe", "certainty": "Likely", "urgency": "Immediate",
        "identifier": "2.49.0.0.000.0.XX.000000000000.0000_000000",
        "sent": _at(-3),
    },
}

DWD = {
    "state": "3",
    "attributes": {
        "region_name": "Example Stadt", "region_id": 100000000, "warning_count": 2,
        "warning_1_name": "STURMBÖEN", "warning_1_type": 52, "warning_1_level": 2,
        "warning_1_headline": "Amtliche Warnung vor STURMBÖEN",
        "warning_1_description": "Es treten Sturmböen auf.",
        "warning_1_instruction": "Achten Sie auf herabfallende Gegenstände.",
        "warning_1_start": _at(-1), "warning_1_end": _at(4),
        "warning_2_name": "SCHWERES GEWITTER", "warning_2_type": 40, "warning_2_level": 3,
        "warning_2_headline": "Amtliche UNWETTERWARNUNG vor SCHWEREM GEWITTER",
        "warning_2_description": "Von Westen ziehen Gewitter auf.",
        "warning_2_instruction": None,
        "warning_2_start": _at(0), "warning_2_end": _at(2),
    },
}


def test_the_nws_alerts_sensor_is_read_as_the_service_wrote_it() -> None:
    got = ha.from_state("sensor.nws_alerts", nws_sensor(
        nws_alert(1),
        nws_alert(2, Event="Test Message", Status="Test"),
        nws_alert(3, Event="Flood Watch", Type="Cancel"),
        nws_alert(4, Event="Wind Advisory", Severity="Minor", Ends=None),
    ))
    assert [(a["event"], a["severity"]) for a in got] == [
        ("Winter Storm Warning", "severe"), ("Wind Advisory", "minor")]
    storm, wind = got
    assert storm["id"] == "00000000-0000-0000-0000-000000000001"
    assert storm["until"] == _at(6) and wind["until"] == _at(3)  # ends, else expires
    assert (storm["headline"], storm["area"], storm["instruction"]) == (
        "HEAVY SNOW EXPECTED IN EXAMPLE COUNTY", "Example County", "Travel only in an emergency.")
    assert set(ha.wire(got)[0]) == set(wa._WIRE)  # noqa: SLF001 - the screens' one shape
    assert ha.from_state("sensor.nws_alerts", nws_sensor()) == []


def test_a_meteoalarm_sensor_gives_its_warning_while_it_is_on() -> None:
    (got,) = ha.from_state("binary_sensor.meteoalarm", METEOALARM)
    assert (got["event"], got["severity"], got["urgency"], got["until"], got["onset"]) == (
        "Severe wind warning", "severe", "immediate", _at(5), _at(-2))
    assert got["id"] == METEOALARM["attributes"]["identifier"] and got["sender"] == "MeteoAlarm"
    assert ha.from_state("binary_sensor.meteoalarm", {"state": "off", "attributes": {}}) == []
    # A country that gives less: the severity and the kind from the awareness words.
    less = {"state": "on", "attributes": {
        "awareness_level": "4; red; Extreme", "awareness_type": "8; forest-fire"}}
    (got,) = ha.from_state("binary_sensor.meteoalarm", less)
    assert (got["event"], got["severity"], got["until"]) == ("forest-fire", "extreme", None)
    assert got["id"].startswith("ha-")


def test_a_dwd_sensor_gives_each_warning_with_its_level_as_the_severity() -> None:
    got = ha.from_state("sensor.example_current_warning_level", DWD)
    assert [(a["event"], a["severity"], a["until"]) for a in got] == [
        ("STURMBÖEN", "moderate", _at(4)), ("SCHWERES GEWITTER", "severe", _at(2))]
    assert got[1]["instruction"] == "" and got[0]["area"] == "Example Stadt"
    assert got[0]["id"] != got[1]["id"]
    # The same warning read again keeps its id: it is told once.
    assert ha.from_state("sensor.example_current_warning_level", DWD)[0]["id"] == got[0]["id"]
    none = {"state": "0", "attributes": {"warning_count": 0, "region_name": "Example Stadt"}}
    assert ha.from_state("sensor.example_current_warning_level", none) == []


def test_an_entity_of_another_kind_gives_nothing_and_a_missing_one_is_unread() -> None:
    door = {"state": "on", "attributes": {"device_class": "door"}}
    assert ha.from_state("binary_sensor.example_door", door) == []
    assert ha.from_state("sensor.example", {"state": "21.5", "attributes": {}}) == []
    assert ha.from_state("sensor.nws_alerts", None) is None
    assert ha.from_state("sensor.nws_alerts", {"state": "unavailable", "attributes": {}}) is None


def test_alerts_are_in_order_once_each_and_gone_when_they_end() -> None:
    alerts = [
        *ha.from_state("sensor.example_current_warning_level", DWD),
        *ha.from_state("binary_sensor.meteoalarm", METEOALARM),
        *ha.from_state("binary_sensor.meteoalarm", METEOALARM),
        *ha.from_state("sensor.nws_alerts", nws_sensor(nws_alert(9, Ends=_at(-1)))),
    ]
    assert [a["event"] for a in ha.in_order(alerts, now=NOW)] == [
        "Severe wind warning", "SCHWERES GEWITTER", "STURMBÖEN"]


# --- the watch --------------------------------------------------------------------------------


class House:
    """The chosen entities, Home Assistant's states, and where the alerts go."""

    def __init__(self, *entities: str, announce: bool = False) -> None:
        self.found: dict[str, dict[str, Any]] = {}
        self.held: set[str] = set()
        self.dressed: list[list[dict[str, Any]]] = []
        self.chosen = HaWeatherAlerts(entities=list(entities), announce=announce)
        self.feed = wa.Feed()

        async def acquire(ids: set[str]) -> None:
            self.held |= set(ids)

        async def release(ids: set[str]) -> None:
            self.held -= set(ids)

        self.local = SimpleNamespace(
            alerts=self.feed, ha_alerts=[], ha_alerts_read=True, ha_alerts_unread=[],
            config=lambda: SimpleNamespace(weather=None, ha_alerts=self.chosen),
        )

        def set_ha_alerts(items: list, *, read: bool = True, unread: list | None = None) -> None:
            self.local.ha_alerts, self.local.ha_alerts_read = items, read
            self.local.ha_alerts_unread = unread or []

        self.local.set_ha_alerts = set_ha_alerts
        self.ctx = SimpleNamespace(
            local=self.local,
            states=SimpleNamespace(
                acquire=acquire, release=release,
                get_many=lambda ids: {i: self.found[i] for i in ids if i in self.found},
                set_weather_alerts=self.dressed.append,
            ),
            panels=SimpleNamespace(list=lambda: []),
            alert_watcher=SimpleNamespace(push=lambda: None),
        )
        self.house = HouseContracts(self.ctx)
        self.house.tv_send = None
        self.ctx.house = self.house
        self.watch = ha.Watch(self.ctx)


async def test_the_watch_reads_only_the_chosen_entities_and_lets_go_of_the_rest() -> None:
    house = House("sensor.nws_alerts")
    house.found = {"sensor.nws_alerts": nws_sensor(nws_alert(1)),
                   "binary_sensor.meteoalarm": METEOALARM}
    await house.watch.tick()
    assert house.held == {"sensor.nws_alerts"}
    assert [a["event"] for a in house.local.ha_alerts] == ["Winter Storm Warning"]
    assert [a["event"] for a in house.dressed[-1]] == ["Winter Storm Warning"]
    house.chosen = HaWeatherAlerts(entities=["binary_sensor.meteoalarm"])
    await house.watch.tick()
    assert house.held == {"binary_sensor.meteoalarm"}
    assert [a["event"] for a in house.local.ha_alerts] == ["Severe wind warning"]
    house.chosen = HaWeatherAlerts()
    await house.watch.tick()
    assert house.held == set() and house.local.ha_alerts == [] and house.dressed[-1] == []


async def test_an_entity_that_goes_away_keeps_its_alerts_until_they_end() -> None:
    house = House("sensor.nws_alerts")
    # Home Assistant has not answered yet: nothing is known, and that is said.
    await house.watch.tick()
    assert (house.local.ha_alerts, house.local.ha_alerts_read) == ([], False)
    assert house.local.ha_alerts_unread == ["sensor.nws_alerts"]
    house.found = {"sensor.nws_alerts": nws_sensor(nws_alert(1))}
    await house.watch.tick()
    assert house.local.ha_alerts_read and len(house.local.ha_alerts) == 1
    house.found = {"sensor.nws_alerts": {"state": "unavailable", "attributes": {}}}
    await house.watch.tick()
    assert len(house.local.ha_alerts) == 1 and house.local.ha_alerts_unread == ["sensor.nws_alerts"]
    # Its end passes while the entity is still away: it goes.
    house.watch._clock = lambda: (NOW + timedelta(hours=7)).timestamp()  # noqa: SLF001
    await house.watch.tick()
    assert house.local.ha_alerts == []


async def test_the_attention_card_is_raised_for_them_only_when_asked() -> None:
    house = House("sensor.nws_alerts")
    house.found = {"sensor.nws_alerts": nws_sensor(
        nws_alert(1), nws_alert(2, Event="Wind Advisory", Severity="Minor"))}
    announcer = wa.Announcer(house.ctx)
    await house.watch.tick()
    await announcer.tick()
    assert house.house.wire() == []
    house.chosen = HaWeatherAlerts(entities=["sensor.nws_alerts"], announce=True)
    await house.watch.tick()
    await announcer.tick()
    assert [card["name"] for card in house.house.wire()] == ["Winter Storm Warning"]
    # Its update under a new id is the same event: one card, not raised again.
    held = house.house.alerts[house.house.wire()[0]["key"]]
    house.found = {"sensor.nws_alerts": nws_sensor(nws_alert(3))}
    await house.watch.tick()
    await announcer.tick()
    assert list(house.house.alerts.values()) == [held]
    house.found = {"sensor.nws_alerts": nws_sensor()}
    await house.watch.tick()
    await announcer.tick()
    assert house.house.wire() == []


# --- on Home Assistant's weather entities -------------------------------------------------------


def test_home_assistants_weather_entities_carry_the_alerts_and_lose_them_again() -> None:
    states = StateStore(SimpleNamespace())
    seen: list[dict[str, Any]] = []
    states.listen(seen.append)
    states._on_entities_event({"a": {  # noqa: SLF001 - as Home Assistant sends them
        "weather.example": {"s": "sunny", "a": {"temperature": 20}},
        "light.example": {"s": "on", "a": {}},
    }})
    assert "alerts" not in states.get("weather.example")["attributes"]
    alerts = ha.wire(ha.from_state("binary_sensor.meteoalarm", METEOALARM))
    states.set_weather_alerts(alerts)
    assert set(seen[-1]) == {"weather.example"}
    assert seen[-1]["weather.example"]["attributes"]["alerts"] == alerts
    assert states.get("weather.example")["attributes"] == {"temperature": 20, "alerts": alerts}
    assert "alerts" not in states.get("light.example")["attributes"]
    # A change from Home Assistant keeps them; the same alerts again say nothing.
    states._on_entities_event({"c": {"weather.example": {"+": {"s": "rainy"}}}})  # noqa: SLF001
    assert seen[-1]["weather.example"]["state"] == "rainy"
    assert seen[-1]["weather.example"]["attributes"]["alerts"] == alerts
    said = len(seen)
    states.set_weather_alerts(list(alerts))
    assert len(seen) == said
    states.set_weather_alerts([])
    assert "alerts" not in seen[-1]["weather.example"]["attributes"]
    assert "alerts" not in states.get("weather.example")["attributes"]
