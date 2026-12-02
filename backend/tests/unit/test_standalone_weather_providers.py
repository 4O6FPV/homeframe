"""Weather services other than Open-Meteo (standalone/weather_providers.py) and the
fallback to Open-Meteo (standalone/hub.py). No network.

NWS, MET Norway and Bright Sky answers are recorded from the live services for
public places (Washington DC, Oslo, Berlin) and trimmed; OpenWeatherMap's are
in its documented shape (it needs a key to record).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from homeframe.standalone import weather
from homeframe.standalone import weather_providers as wp
from homeframe.standalone.hub import LocalSources
from homeframe.standalone.model import WeatherSource
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


NWS_POINTS = _load("nws_points_washington.json")
NWS_HOURLY = _load("nws_hourly_washington.json")
NWS_DAILY = _load("nws_forecast_washington.json")
MET = _load("met_norway_oslo.json")
BS_NOW = _load("bright_sky_current_berlin.json")
BS_WEATHER = _load("bright_sky_weather_berlin.json")
OWM_NOW = _load("openweathermap_current_toronto.json")
OWM_FORECAST = _load("openweathermap_forecast_toronto.json")
OPEN_METEO = _load("open_meteo_forecast_berlin.json")

CONDITIONS = {
    "sunny", "clear-night", "partlycloudy", "cloudy", "fog", "rainy", "pouring", "snowy",
    "snowy-rainy", "hail", "lightning-rainy", "windy", "exceptional",
}


def _same_shape(built: dict[str, Any]) -> None:
    """What every reader of weather.homeframe takes, as Open-Meteo's build gives it."""
    reference = weather.build(OPEN_METEO, place="Berlin")
    assert set(built) == set(reference)
    assert built["state"]["state"] in CONDITIONS
    assert set(reference["state"]["attributes"]) <= set(built["state"]["attributes"])
    for day in built["daily"]:
        assert {"datetime", "condition", "temperature", "templow",
                "precipitation_probability"} <= set(day)
        assert day["condition"] in CONDITIONS
    for hour in built["hourly"]:
        assert set(reference["hourly"][0]) <= set(hour) | {"wind_gust_speed"}
        assert hour["condition"] in CONDITIONS
    assert len(built["daily"]) <= 7
    assert len(built["hourly"]) <= 48


class Recorder:
    """A MockTransport answering by URL path, keeping every request."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        for path, answer in self.answers.items():
            if request.url.path.endswith(path):
                if callable(answer):
                    return answer(request)
                if isinstance(answer, httpx.Response):
                    return answer
                return httpx.Response(200, json=answer)
        return httpx.Response(404, json={"title": "Not Found"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


# --- NWS ----------------------------------------------------------------------------


def _nws() -> Recorder:
    return Recorder({
        "/points/38.8977,-77.0365": NWS_POINTS,
        "/forecast/hourly": NWS_HOURLY,
        "/forecast": NWS_DAILY,
    })


async def test_nws_reads_like_every_other_weather_and_names_no_one() -> None:
    answers = _nws()
    built = await wp.NWS().fetch(38.8977, -77.0365, units="metric", place="Washington",
                                 transport=answers.transport)
    _same_shape(built)
    attributes = built["state"]["attributes"]
    assert attributes["source"] == "nws"
    assert "National Weather Service" in attributes["attribution"]
    assert attributes["temperature"] == NWS_HOURLY["properties"]["periods"][0]["temperature"]
    assert attributes["temperature_unit"] == "°C"
    assert built["timezone"] == "America/New_York"
    first_day = NWS_DAILY["properties"]["periods"]
    highs = [p["temperature"] for p in first_day if p["isDaytime"]]
    assert highs[0] in [d["temperature"] for d in built["daily"]]
    # SI asked for; the contact is the project's address, never an email.
    for request in answers.seen:
        agent = request.headers["user-agent"]
        assert wp.CONTACT in agent and "@" not in agent
    assert all(r.url.params.get("units") == "si" for r in answers.seen[1:])


async def test_nws_keeps_the_grid_and_converts_to_imperial() -> None:
    answers = _nws()
    provider = wp.NWS()
    metric = await provider.fetch(38.8977, -77.0365, units="metric", transport=answers.transport)
    imperial = await provider.fetch(38.8977, -77.0365, units="imperial",
                                    transport=answers.transport)
    # /points once for both reads (kept for a day), the forecasts each time.
    assert sum("/points/" in r.url.path for r in answers.seen) == 1
    c = metric["state"]["attributes"]["temperature"]
    f = imperial["state"]["attributes"]["temperature"]
    assert f == pytest.approx(c * 9 / 5 + 32, abs=0.11)
    assert imperial["state"]["attributes"]["temperature_unit"] == "°F"


async def test_nws_outside_the_us_says_it_does_not_cover_it() -> None:
    answers = Recorder({"/points/48.8566,2.3522": httpx.Response(404, json={"title": "x"})})
    with pytest.raises(weather.WeatherError) as caught:
        await wp.NWS().fetch(48.8566, 2.3522, units="metric", transport=answers.transport)
    assert caught.value.code == "not_covered"


def test_nws_icons_map_to_home_assistant_conditions() -> None:
    base = "https://api.weather.gov/icons/land"
    assert wp.nws_condition(f"{base}/day/skc?size=small") == "sunny"
    assert wp.nws_condition(f"{base}/night/few?size=small", is_day=False) == "clear-night"
    assert wp.nws_condition(f"{base}/day/tsra,40/rain,30?size=medium") == "lightning-rainy"
    assert wp.nws_condition(f"{base}/day/rain_snow,70") == "snowy-rainy"
    assert wp.nws_condition(f"{base}/day/ovc") == "cloudy"
    assert wp.nws_condition("") == "cloudy"


# --- MET Norway -----------------------------------------------------------------------


async def test_met_norway_reads_and_keeps_to_its_terms() -> None:
    answers = Recorder({
        "/locationforecast/2.0/complete": lambda request: httpx.Response(
            200, json=MET,
            headers={"Expires": "Thu, 01 Jan 2099 00:00:00 GMT",
                     "Last-Modified": "Wed, 02 Dec 2026 02:30:04 GMT"},
        ),
    })
    provider = wp.MetNorway()
    built = await provider.fetch(59.913868, 10.752245, units="metric", place="Oslo",
                                 timezone="Europe/Oslo", transport=answers.transport)
    _same_shape(built)
    first = MET["properties"]["timeseries"][0]["data"]["instant"]["details"]
    attributes = built["state"]["attributes"]
    assert attributes["temperature"] == round(first["air_temperature"], 1)
    # m/s to km/h.
    assert attributes["wind_speed"] == round(first["wind_speed"] * 3.6, 1)
    assert attributes["source"] == "met_norway"
    assert built["daily"][0]["datetime"].endswith("+01:00")
    request = answers.seen[0]
    # At most 4 decimals, and a User-Agent naming the app and where to reach it.
    assert request.url.params["lat"] == "59.9139" and request.url.params["lon"] == "10.7522"
    assert wp.CONTACT in request.headers["user-agent"]
    # Until Expires, nothing is asked again.
    await provider.fetch(59.913868, 10.752245, units="metric", transport=answers.transport)
    assert len(answers.seen) == 1


async def test_met_norway_asks_if_modified_since_and_reuses_a_304() -> None:
    calls: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json=MET, headers={
                "Expires": "Mon, 01 Jan 2001 00:00:00 GMT",
                "Last-Modified": "Wed, 02 Dec 2026 02:30:04 GMT"})
        return httpx.Response(304, headers={"Expires": "Mon, 01 Jan 2001 00:00:00 GMT"})

    provider = wp.MetNorway()
    transport = httpx.MockTransport(answer)
    first = await provider.fetch(59.9139, 10.7522, units="metric", transport=transport)
    again = await provider.fetch(59.9139, 10.7522, units="metric", transport=transport)
    assert calls[1].headers["if-modified-since"] == "Wed, 02 Dec 2026 02:30:04 GMT"
    assert again["daily"] == first["daily"]


def test_met_norway_symbols_map_to_home_assistant_conditions() -> None:
    assert wp.met_condition("clearsky_day") == "sunny"
    assert wp.met_condition("clearsky_night") == "clear-night"
    assert wp.met_condition("fair_day") == "partlycloudy"
    assert wp.met_condition("heavyrainshowers_day") == "pouring"
    assert wp.met_condition("lightsleet") == "snowy-rainy"
    assert wp.met_condition("rainandthunder") == "lightning-rainy"
    assert wp.met_condition("snow") == "snowy"


# --- DWD (Bright Sky) ---------------------------------------------------------------------


async def test_bright_sky_reads_dwd_in_the_house_units() -> None:
    answers = Recorder({"/current_weather": BS_NOW, "/weather": BS_WEATHER})
    built = await wp.BrightSky().fetch(52.52, 13.405, units="imperial", place="Berlin",
                                       timezone="Europe/Berlin", transport=answers.transport)
    _same_shape(built)
    attributes = built["state"]["attributes"]
    assert attributes["temperature"] == round(BS_NOW["weather"]["temperature"] * 9 / 5 + 32, 1)
    assert attributes["wind_speed_unit"] == "mph"
    assert attributes["source"] == "bright_sky"
    forecast = next(r for r in answers.seen if r.url.path.endswith("/weather"))
    assert forecast.url.params["units"] == "dwd" and forecast.url.params["tz"] == "Europe/Berlin"


async def test_bright_sky_without_a_station_nearby_says_so() -> None:
    answers = Recorder({"/current_weather": httpx.Response(404, json={"detail": "none"})})
    with pytest.raises(weather.WeatherError) as caught:
        await wp.BrightSky().fetch(40.7, -74.0, units="metric", transport=answers.transport)
    assert caught.value.code == "not_covered"


# --- OpenWeatherMap ------------------------------------------------------------------------


async def test_openweathermap_uses_the_households_key() -> None:
    answers = Recorder({"/data/2.5/weather": OWM_NOW, "/data/2.5/forecast": OWM_FORECAST})
    built = await wp.OpenWeatherMap().fetch(43.6532, -79.3832, units="metric", place="Toronto",
                                            timezone="America/Toronto", key="k123",
                                            transport=answers.transport)
    _same_shape(built)
    assert all(r.url.params["appid"] == "k123" for r in answers.seen)
    attributes = built["state"]["attributes"]
    assert attributes["temperature"] == OWM_NOW["main"]["temp"]
    assert built["state"]["state"] == "cloudy"  # 803 broken clouds
    # Rain from the 3-hour steps adds up per day; the chance is a percentage.
    assert any((d["precipitation"] or 0) > 0 for d in built["daily"])
    assert all(0 <= (d["precipitation_probability"] or 0) <= 100 for d in built["daily"])


async def test_openweathermap_with_a_wrong_or_missing_key_is_refused() -> None:
    answers = Recorder({"/data/2.5/weather": httpx.Response(401, json={"cod": 401})})
    with pytest.raises(weather.WeatherError) as caught:
        await wp.OpenWeatherMap().fetch(1, 2, units="metric", key="bad",
                                        transport=answers.transport)
    assert caught.value.code == "denied"
    with pytest.raises(weather.WeatherError):
        await wp.OpenWeatherMap().fetch(1, 2, units="metric", key="")


def test_openweathermap_codes_map_to_home_assistant_conditions() -> None:
    assert wp.owm_condition(800, "01d") == "sunny"
    assert wp.owm_condition(800, "01n") == "clear-night"
    assert wp.owm_condition(211) == "lightning-rainy"
    assert wp.owm_condition(502) == "pouring"
    assert wp.owm_condition(611) == "snowy-rainy"
    assert wp.owm_condition(741) == "fog"


def test_metric_values_convert_to_imperial() -> None:
    item = {"temperature": 100.0, "wind_speed": 16.09344, "precipitation": 25.4, "humidity": 50}
    assert wp.convert(item, "imperial") == {
        "temperature": 212.0, "wind_speed": 10.0, "precipitation": 1.0, "humidity": 50.0}
    assert wp.convert(item, "metric")["temperature"] == 100.0


# --- the hub: a chosen service, and Open-Meteo standing in -------------------------------------


class FakeProvider(wp.Provider):
    id = "nws"

    def __init__(self, fail: str = "") -> None:
        self.fail = fail
        self.calls = 0

    async def fetch(self, latitude, longitude, *, units, place="", timezone="", key="",
                    transport=None):  # noqa: ANN001
        self.calls += 1
        if self.fail:
            raise weather.WeatherError("The National Weather Service answered 503.",
                                       code=self.fail)
        return wp.build_nws(NWS_HOURLY["properties"]["periods"],
                            NWS_DAILY["properties"]["periods"], units=units, place=place,
                            timezone="America/New_York")


def _hub(tmp_path: Path, provider: FakeProvider) -> tuple[LocalSources, list]:
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )
    asked: list = []

    async def fetch_forecast(lat: float, lon: float, *, units: str = "metric") -> dict:
        asked.append((lat, lon))
        return OPEN_METEO

    local = LocalSources(store, fetch_forecast=fetch_forecast, providers={"nws": provider})

    def place(config) -> None:  # noqa: ANN001
        config.weather = WeatherSource(name="Washington", latitude=38.9, longitude=-77.04,
                                       timezone="America/New_York", provider="nws")

    store.update(place)
    return local, asked


async def test_the_chosen_service_is_read_and_open_meteo_is_not(tmp_path: Path) -> None:
    provider = FakeProvider()
    local, asked = _hub(tmp_path, provider)
    data = await local.refresh_weather(force=True)
    assert data is not None and data["state"]["attributes"]["source"] == "nws"
    assert (local.weather_from, local.provider_error, asked) == ("nws", "", [])
    assert local.get("weather.homeframe")["attributes"]["source"] == "nws"


async def test_a_failing_service_falls_back_to_open_meteo_and_says_why(tmp_path: Path) -> None:
    provider = FakeProvider(fail="unreachable")
    local, asked = _hub(tmp_path, provider)
    data = await local.refresh_weather(force=True)
    assert data is not None and data["state"]["attributes"]["source"] == "open_meteo"
    assert local.weather_from == "open_meteo"
    assert "503" in local.provider_error and local.provider_error_code == "unreachable"
    assert len(asked) == 1
    # It answers again: the chosen service is back, the note gone.
    provider.fail = ""
    await local.refresh_weather(force=True)
    assert (local.weather_from, local.provider_error) == ("nws", "")


async def test_each_service_is_read_no_more_often_than_its_terms_allow(tmp_path: Path) -> None:
    provider = FakeProvider()
    local, _ = _hub(tmp_path, provider)
    clock = [1000.0]
    local._now = lambda: clock[0]
    local.store.update(lambda c: setattr(c.weather, "refresh_minutes", 15))
    await local.refresh_weather()
    clock[0] += 20 * 60  # past the house's 15 minutes, not NWS's 30
    await local.refresh_weather()
    assert provider.calls == 1
    clock[0] += 11 * 60
    await local.refresh_weather()
    assert provider.calls == 2
