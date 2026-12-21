"""Official warnings read directly in Europe (#240, standalone/eu_alerts.py):
Deutscher Wetterdienst (with its UV and heat levels) and MeteoAlarm, and their
place on weather.homeframe and the attention card. No network.

The answers are recordings (backend/tests/fixtures/standalone), made on
2026-12-15 around 09:10 UTC:

- dwd_warnings_hoernum.json: DWD's GeoServer for a point in Hörnum (Sylt);
- dwd_uvi.json, dwd_gt.json: DWD's UV index and thermal hazard index files;
- meteoalarm_austria.json, meteoalarm_norway.json: a few warnings each, cut
  from those countries' MeteoAlarm feeds (Austria names areas by EMMA_ID
  code, Norway by polygon).

dwd_warnings_heat_uv.json is not a recording (there is no heat in December):
it is the Hörnum recording with its warning swapped for a heat and a UV one,
using DWD's event names and groups for those.
"""

from __future__ import annotations

import copy
import json
import time
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from homeframe.alerts.house import HouseContracts
from homeframe.standalone import eu_alerts as eu
from homeframe.standalone import ha_alerts
from homeframe.standalone import weather_alerts as wa
from homeframe.standalone.hub import LocalSources
from homeframe.standalone.model import WeatherSource
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore
from tests.unit.test_standalone_weather_providers import OPEN_METEO, Recorder

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "standalone"
RECORDED = datetime(2026, 12, 15, 9, 20, tzinfo=UTC)
HOERNUM = (54.757, 8.296)
AMSTETTEN = (47.85, 14.8595)  # inside MeteoAlarm's region AT305
OSLO = (59.91, 10.75)


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# --- DWD -----------------------------------------------------------------------------


def test_dwd_warnings_are_read_in_the_services_words_with_their_sender() -> None:
    [alert] = eu.parse_dwd(_load("dwd_warnings_hoernum.json"), now=RECORDED)
    assert alert["event"] == "WINDBÖEN"
    assert alert["headline"] == "Amtliche WARNUNG vor WINDBÖEN"
    assert alert["severity"] == "minor" and alert["urgency"] == "immediate"
    assert alert["until"] == "2026-12-16T13:00:00+00:00"
    assert alert["onset"] == "2026-12-15T18:00:00+00:00"
    assert alert["sender"] == "Deutscher Wetterdienst"
    assert alert["area"] == "Hörnum (Sylt)"
    assert alert["group"] == "wind"
    # Ended: left out.
    assert eu.parse_dwd(_load("dwd_warnings_hoernum.json"),
                        now=datetime(2026, 12, 16, 14, tzinfo=UTC)) == []


def test_dwd_heat_and_uv_warnings_come_through_with_their_level() -> None:
    alerts = eu.parse_dwd(_load("dwd_warnings_heat_uv.json"),
                          now=datetime(2026, 7, 1, 10, tzinfo=UTC))
    assert [(a["event"], a["severity"], a["group"]) for a in alerts] == [
        ("STARKE HITZE", "moderate", "heat"), ("UV-INDEX", "minor", "uv")]


def test_dwd_is_asked_only_for_a_place_in_germany_and_names_only_the_point() -> None:
    assert eu.in_germany(*HOERNUM, "DE") and eu.in_germany(*HOERNUM, "")
    assert not eu.in_germany(*AMSTETTEN, "AT") and not eu.in_germany(47.8, 13.0, "AT")
    params = eu.dwd_params(*HOERNUM)
    assert params["CQL_FILTER"] == "INTERSECTS(THE_GEOM,POINT(54.7570 8.2960))"
    assert "THE_GEOM" not in params["propertyName"]


def test_an_odd_answer_is_an_error() -> None:
    for parse in (lambda p: eu.parse_dwd(p, now=RECORDED),
                  lambda p: eu.parse_meteoalarm(p, latitude=0, longitude=0, region=None,
                                                language="en", now=RECORDED)):
        try:
            parse({"nothing": []})
        except eu.WeatherError as exc:
            assert exc.code == "unreadable"
        else:
            raise AssertionError("an odd answer was read")


# --- DWD's UV and heat levels --------------------------------------------------------


def test_uv_and_heat_are_the_nearest_stations_for_today_and_tomorrow() -> None:
    uvi, heat = _load("dwd_uvi.json"), _load("dwd_gt.json")
    today = date(2026, 12, 15)
    assert eu.parse_uv(uvi, *HOERNUM, today) == {"today": 0, "tomorrow": 0, "near": "List auf Sylt"}
    # Wernigerode's recorded heat stress: none today, low tomorrow night.
    assert eu.parse_heat(heat, 51.85, 10.77, today) == {
        "today": "none", "tomorrow": "low", "near": "Wernigerode"}
    # Summer, in Berlin: the highest of a day's four forecasts.
    summer = copy.deepcopy(heat)
    berlin = next(row for row in summer["content"] if row["city"] == "Berlin")
    berlin["forecast"].update(today_15MEZ="stark", today_21MEZ="mittel", tomorrow_15MEZ="extrem")
    assert eu.parse_heat(summer, 52.52, 13.405, today) == {
        "today": "strong", "tomorrow": "extreme", "near": "Berlin"}
    # The file is from yesterday (not yet updated): its "tomorrow" is today.
    assert eu.parse_heat(summer, 52.52, 13.405, date(2026, 12, 16))["today"] == "extreme"
    # Too far from every station (or outside Germany): none.
    assert eu.parse_uv(uvi, *AMSTETTEN, today) is None


async def test_levels_are_asked_after_each_update_and_conditionally() -> None:
    calls: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        name = "dwd_uvi.json" if request.url.path.endswith("uvi.json") else "dwd_gt.json"
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, json=_load(name), headers={"etag": '"v1"'})

    levels = eu.Levels()
    now = RECORDED.timestamp()
    transport = httpx.MockTransport(answer)
    await levels.refresh(*HOERNUM, now=now, transport=transport)
    assert len(calls) == 2 and levels.wire()["uv"]["near"] == "List auf Sylt"
    # An hour on: the files said their next update is tomorrow morning.
    await levels.refresh(*HOERNUM, now=now + 3600, transport=transport)
    assert len(calls) == 2
    # After it: asked again, with the tag, and a 304 keeps what was read.
    await levels.refresh(*HOERNUM, now=now + 24 * 3600, transport=transport)
    assert len(calls) == 4 and calls[-1].headers["if-none-match"] == '"v1"'
    # A day on, the kept file's "tomorrow" is today.
    assert levels.wire()["heat"] == {"today": "none", "tomorrow": "low", "near": "List"}
    assert levels.error == ""


# --- MeteoAlarm ----------------------------------------------------------------------


def test_the_region_is_found_from_the_places_coordinates() -> None:
    assert eu.find_region(*AMSTETTEN, "AT") == ("AT305", "Amstetten")
    assert eu.find_region(48.8566, 2.3522, "FR") == ("FR101", "Paris")
    # The smaller of two that contain it: the city, not its county.
    assert eu.find_region(52.52, 13.405, "DE")[0] == "DE202"
    # A country whose feed draws polygons has no regions; nor does the open sea.
    assert eu.find_region(*OSLO, "NO") is None
    assert eu.find_region(45.0, -30.0, "PT") is None


def test_meteoalarm_keeps_the_houses_region_in_the_houses_language() -> None:
    feed = _load("meteoalarm_austria.json")
    december_10 = datetime(2026, 12, 10, 6, tzinfo=UTC)
    [english] = eu.parse_meteoalarm(feed, latitude=46.77, longitude=14.36, region="AT205",
                                    language="en", now=december_10)
    assert english["event"] == "Snow-Icewarning" and english["severity"] == "moderate"
    assert english["sender"] == "GeoSphere Austria"
    assert english["area"] == "Sankt Veit an der Glan"
    [german] = eu.parse_meteoalarm(feed, latitude=46.77, longitude=14.36, region="AT205",
                                   language="de", now=december_10)
    assert german["event"] == "Glatteiswarnung" and german["id"] == english["id"]
    # Arabic is not written: English.
    assert eu.parse_meteoalarm(feed, latitude=46.77, longitude=14.36, region="AT205",
                               language="ar", now=december_10)[0]["event"] == "Snow-Icewarning"
    # Another region's warnings are not the house's: Amstetten gets its own only.
    elsewhere = eu.parse_meteoalarm(feed, latitude=AMSTETTEN[0], longitude=AMSTETTEN[1],
                                    region="AT305", language="en", now=december_10)
    assert elsewhere and english["id"] not in {a["id"] for a in elsewhere}
    assert {a["area"] for a in elsewhere} == {"Amstetten"}


def test_meteoalarm_drops_what_ended_and_what_an_update_replaced() -> None:
    feed = _load("meteoalarm_austria.json")
    december_13 = datetime(2026, 12, 13, 12, tzinfo=UTC)
    events = [a["event"] for a in eu.parse_meteoalarm(
        feed, latitude=AMSTETTEN[0], longitude=AMSTETTEN[1], region="AT305", language="en",
        now=december_13)]
    # The snow warning of the 10th ended on the 12th; two in effect now.
    assert sorted(events) == ["Snow-Icewarning", "Stormwarning"]
    replaced = copy.deepcopy(feed)
    updated = replaced["warnings"][3]["alert"]
    updated["references"] = "cap@zamg.ac.at,{},2026-12-13T10:00:00+01:00".format(
        replaced["warnings"][2]["alert"]["identifier"])
    left = eu.parse_meteoalarm(replaced, latitude=AMSTETTEN[0], longitude=AMSTETTEN[1],
                               region="AT305", language="en", now=december_13)
    assert [a["id"] for a in left] == [updated["identifier"]]


def test_meteoalarm_polygons_and_no_green_warnings() -> None:
    feed = _load("meteoalarm_norway.json")
    [ice] = eu.parse_meteoalarm(feed, latitude=OSLO[0], longitude=OSLO[1], region=None,
                                language="en", now=RECORDED)
    assert ice["sender"] == "MET Norway" and ice["until"] == "2026-12-15T10:00:00+00:00"
    green = copy.deepcopy(feed)
    for warning in green["warnings"]:
        for info in warning["alert"]["info"]:
            for item in info.get("parameter") or []:
                if item["valueName"] == "awareness_level":
                    item["value"] = "1; green; Minor"
    assert eu.parse_meteoalarm(green, latitude=OSLO[0], longitude=OSLO[1], region=None,
                               language="en", now=RECORDED) == []


# --- polite polling ------------------------------------------------------------------


async def test_a_feed_waits_its_minimum_and_backs_off_when_failing() -> None:
    feed = eu.Feed("Example", 300)
    asked: list[float] = []
    outcome: list[Any] = [[], eu.WeatherError("down"), eu.WeatherError("down"), []]

    async def ask() -> list[dict[str, Any]]:
        asked.append(now)
        result = outcome.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    now = 1000.0
    await feed.refresh("here", now, ask)
    now += 299
    await feed.refresh("here", now, ask)
    assert len(asked) == 1 and feed.read
    now += 1
    await feed.refresh("here", now, ask)  # fails: two minutes
    assert feed.error == "down"
    now += 120
    await feed.refresh("here", now, ask)  # fails again: four
    now += 200
    await feed.refresh("here", now, ask)
    assert len(asked) == 3
    now += 40
    await feed.refresh("here", now, ask)
    assert len(asked) == 4 and feed.error == ""


async def test_a_429_waits_what_retry_after_asks() -> None:
    feed = eu.Feed("Example", 300)
    response = httpx.Response(429, headers={"retry-after": "1800"})

    async def ask() -> list[dict[str, Any]]:
        eu._check(response, "Example", 0)  # noqa: SLF001
        return []

    await feed.refresh("here", 0.0, ask)
    assert feed.error and feed._next == 1800  # noqa: SLF001


# --- on weather.homeframe ------------------------------------------------------------


def _hub(tmp_path: Path, *, place: WeatherSource,
         answers: dict[str, Any]) -> tuple[LocalSources, Recorder]:
    recorder = Recorder(answers)
    tmp_path.mkdir(parents=True, exist_ok=True)
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )

    async def fetch_forecast(lat: float, lon: float, *, units: str = "metric") -> dict:
        return OPEN_METEO

    local = LocalSources(store, fetch_forecast=fetch_forecast, transport=recorder.transport)
    local._now = lambda: RECORDED.timestamp()  # noqa: SLF001
    store.update(lambda config: setattr(config, "weather", place))
    return local, recorder


def _germany(**switches: bool) -> WeatherSource:
    return WeatherSource(name="Hörnum", latitude=HOERNUM[0], longitude=HOERNUM[1],
                         timezone="Europe/Berlin", country_code="DE", **switches)


DWD_ANSWERS = {
    "/geoserver/dwd/ows": _load("dwd_warnings_hoernum.json"),
    "/uvi.json": _load("dwd_uvi.json"),
    "/gt.json": _load("dwd_gt.json"),
    "/feeds-germany": {"warnings": []},
}


def _asked(recorder: Recorder, path: str) -> int:
    return sum(request.url.path.endswith(path) for request in recorder.seen)


async def test_off_unless_turned_on_and_nothing_is_asked(tmp_path: Path) -> None:
    local, recorder = _hub(tmp_path, place=_germany(), answers=DWD_ANSWERS)
    await local.refresh_weather()
    await local.refresh_alerts()
    assert recorder.seen == []
    attributes = local.get("weather.homeframe")["attributes"]
    assert "alerts" not in attributes and "health_levels" not in attributes


async def test_dwd_on_puts_its_warnings_and_levels_on_the_weather(tmp_path: Path) -> None:
    local, recorder = _hub(tmp_path, place=_germany(alerts_dwd=True, alerts_meteoalarm=True),
                           answers=DWD_ANSWERS)
    await local.refresh_weather()
    await local.refresh_alerts()
    attributes = local.get("weather.homeframe")["attributes"]
    assert [a["event"] for a in attributes["alerts"]] == ["WINDBÖEN"]
    assert set(attributes["alerts"][0]) == set(wa._WIRE)  # noqa: SLF001
    assert attributes["health_levels"] == {
        "uv": {"today": 0, "tomorrow": 0, "near": "List auf Sylt"},
        "heat": {"today": "none", "tomorrow": "none", "near": "List"},
        "sender": "Deutscher Wetterdienst",
    }
    # Only the point is sent, with the project's User-Agent.
    [request] = [r for r in recorder.seen if r.url.path.endswith("/ows")]
    assert "POINT(54.7570 8.2960)" in request.url.params["CQL_FILTER"]
    assert request.headers["user-agent"].startswith("Homeframe/")
    # MeteoAlarm gets Germany's warnings from DWD: not asked as well.
    assert _asked(recorder, "/feeds-germany") == 0
    # The admin's view.
    status = local.europe.status(local.config().weather)
    assert status["covers"] == {"dwd": True, "meteoalarm": True}
    assert status["dwd_now"] == 1 and status["meteoalarm_now"] == 0


async def test_meteoalarm_on_in_austria_reads_the_countrys_feed(tmp_path: Path) -> None:
    place = WeatherSource(name="Amstetten", latitude=AMSTETTEN[0], longitude=AMSTETTEN[1],
                          timezone="Europe/Vienna", country_code="AT", alerts_meteoalarm=True,
                          alerts_dwd=True)
    local, recorder = _hub(tmp_path, place=place,
                           answers={"/feeds-austria": _load("meteoalarm_austria.json")})
    local._now = lambda: datetime(2026, 12, 13, 12, tzinfo=UTC).timestamp()  # noqa: SLF001
    await local.refresh_weather()
    await local.refresh_alerts()
    assert _asked(recorder, "/feeds-austria") == 1 and _asked(recorder, "/ows") == 0
    alerts = local.get("weather.homeframe")["attributes"]["alerts"]
    assert {a["area"] for a in alerts} == {"Amstetten"}
    assert local.europe.status(place)["region"] == "Amstetten"


async def test_a_region_picked_by_hand_stands_over_the_maps(tmp_path: Path) -> None:
    """The map put the house in Amstetten; the admin says Sankt Veit: its
    warnings are the house's, asked again at once, and the picker lists the
    country's regions by name."""
    place = WeatherSource(name="Amstetten", latitude=AMSTETTEN[0], longitude=AMSTETTEN[1],
                          timezone="Europe/Vienna", country_code="AT", alerts_meteoalarm=True)
    local, recorder = _hub(tmp_path, place=place,
                           answers={"/feeds-austria": _load("meteoalarm_austria.json")})
    local._now = lambda: datetime(2026, 12, 10, 6, tzinfo=UTC).timestamp()  # noqa: SLF001
    await local.refresh_weather()
    await local.refresh_alerts()
    status = local.europe.status(local.config().weather)
    assert (status["region"], status["region_chosen"]) == ("Amstetten", False)
    names = [r["name"] for r in status["regions"]]
    assert "Sankt Veit an der Glan" in names and names == sorted(names, key=str.casefold)
    assert all(r["code"].startswith("AT") for r in status["regions"])

    local.store.update(lambda config: setattr(config.weather, "meteoalarm_region", "AT205"))
    await local.refresh_alerts()
    assert _asked(recorder, "/feeds-austria") == 2
    alerts = local.get("weather.homeframe")["attributes"]["alerts"]
    assert {a["area"] for a in alerts} == {"Sankt Veit an der Glan"}
    status = local.europe.status(local.config().weather)
    assert (status["region"], status["region_chosen"], status["region_code"]) == (
        "Sankt Veit an der Glan", True, "AT205")


def test_a_country_without_bundled_regions_offers_those_its_feed_names() -> None:
    feed = _load("meteoalarm_austria.json")
    named = eu.feed_regions(feed)
    assert named["AT205"] == "Sankt Veit an der Glan"
    europe = eu.Europe()
    assert europe.regions("NO") == []
    europe.seen["NO"] = {"NO999": "Somewhere"}
    assert europe.regions("NO") == [("NO999", "Somewhere")]


def test_a_picked_region_must_look_like_one() -> None:
    import pytest
    from pydantic import ValidationError

    assert WeatherSource(latitude=0, longitude=0, meteoalarm_region="at205").meteoalarm_region \
        == "AT205"
    for bad in ("Paris", "AT", "AT2O5", "../x"):
        with pytest.raises(ValidationError):
            WeatherSource(latitude=0, longitude=0, meteoalarm_region=bad)


async def test_the_same_warning_from_home_assistant_is_shown_once(tmp_path: Path) -> None:
    local, _ = _hub(tmp_path, place=_germany(alerts_dwd=True), answers=DWD_ANSWERS)
    await local.refresh_weather()
    await local.refresh_alerts()
    # Home Assistant's DWD integration, for the same place, gives the same warning.
    direct = local.europe.items[0]
    state = {"state": "1", "attributes": {
        "warning_count": 1, "region_name": "Hörnum (Sylt)",
        "warning_1_name": direct["event"], "warning_1_headline": direct["headline"],
        "warning_1_level": 1, "warning_1_start": direct["onset"], "warning_1_end": direct["until"],
        "warning_1_description": direct["description"],
        "warning_1_instruction": direct["instruction"]}}
    local.set_ha_alerts(ha_alerts.from_state("sensor.dwd_warnings", state))
    alerts = local.get("weather.homeframe")["attributes"]["alerts"]
    assert len(alerts) == 1 and alerts[0]["id"] == direct["id"]


async def test_severe_european_warnings_raise_the_attention_card_when_asked() -> None:
    severe = eu.parse_dwd(_load("dwd_warnings_hoernum.json"), now=RECORDED)
    severe[0]["severity"] = "severe"
    severe[0]["until"] = None  # in effect whenever this runs
    place = _germany(alerts_dwd=True, alerts_announce=False)
    europe = SimpleNamespace(items=severe, read=True)
    ctx = SimpleNamespace(
        panels=SimpleNamespace(list=list),
        alert_watcher=SimpleNamespace(push=lambda: None),
        local=SimpleNamespace(alerts=wa.Feed(), europe=europe,
                              config=lambda: SimpleNamespace(weather=place)),
    )
    ctx.house = HouseContracts(ctx)

    async def tv_send(message: dict[str, Any], rooms: list[str] | None) -> None:
        return None

    ctx.house.tv_send = tv_send
    announcer = wa.Announcer(ctx, clock=time.time)
    await announcer.tick()
    assert ctx.house.wire() == []
    place.alerts_announce = True
    await announcer.tick()
    [card] = ctx.house.wire()
    assert card["name"] == "WINDBÖEN"


async def test_home_assistant_is_sent_only_the_warnings_read_directly(tmp_path: Path) -> None:
    """The integration's weather warnings sensors (#240): what DWD said, never
    what came from Home Assistant, which has those already."""
    local, _ = _hub(tmp_path, place=_germany(alerts_dwd=True), answers=DWD_ANSWERS)
    await local.refresh_weather()
    await local.refresh_alerts()
    direct = local.europe.items[0]
    assert [a["id"] for a in local.direct_alerts()] == [direct["id"]]
    state = {"state": "1", "attributes": {
        "warning_count": 1, "region_name": "Elsewhere",
        "warning_1_name": "FROST", "warning_1_headline": "Amtliche WARNUNG vor FROST",
        "warning_1_level": 2, "warning_1_start": direct["onset"], "warning_1_end": direct["until"],
        "warning_1_description": "", "warning_1_instruction": ""}}
    local.set_ha_alerts(ha_alerts.from_state("sensor.dwd_warnings", state))
    shown = {a["event"] for a in local.official_alerts()}
    assert "FROST" in shown and direct["event"] in shown
    assert [a["id"] for a in local.direct_alerts()] == [direct["id"]]
