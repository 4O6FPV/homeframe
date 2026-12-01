"""Weather from Open-Meteo (standalone/weather.py), on recorded answers. No network."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from homeframe.standalone import weather

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"
FORECAST = json.loads((FIXTURES / "open_meteo_forecast_berlin.json").read_text())
GEOCODE = (FIXTURES / "open_meteo_geocode_springfield.json").read_bytes()


def test_a_forecast_reads_like_a_home_assistant_weather_entity() -> None:
    built = weather.build(FORECAST, place="Berlin")
    state = built["state"]
    assert state["state"] == "cloudy"  # code 3 at night stays cloudy
    attributes = state["attributes"]
    assert attributes["friendly_name"] == "Berlin"
    assert attributes["temperature"] == FORECAST["current"]["temperature_2m"]
    assert attributes["humidity"] == FORECAST["current"]["relative_humidity_2m"]
    assert attributes["temperature_unit"] == "°C"
    assert attributes["wind_speed_unit"] == "km/h"
    assert "Open-Meteo" in attributes["attribution"]
    assert len(built["daily"]) == 7
    first = built["daily"][0]
    assert set(first) >= {
        "datetime",
        "condition",
        "temperature",
        "templow",
        "precipitation_probability",
    }
    assert first["temperature"] == FORECAST["daily"]["temperature_2m_max"][0]
    assert len(built["hourly"]) == 48
    # Local times carry their offset, so a screen anywhere reads the right hour.
    assert built["hourly"][0]["datetime"].endswith("+01:00")
    assert built["timezone"] == "Europe/Berlin"


def test_conditions_follow_the_wmo_codes() -> None:
    assert weather.condition(0, 1) == "sunny"
    assert weather.condition(0, 0) == "clear-night"
    assert weather.condition(2) == "partlycloudy"
    assert weather.condition(65) == "pouring"
    assert weather.condition(75) == "snowy"
    assert weather.condition(95) == "lightning-rainy"
    assert weather.condition("nonsense") == "cloudy"


def test_rain_soon_is_the_first_likely_hour() -> None:
    hours = [
        {
            "datetime": "2026-12-01T10:00+01:00",
            "precipitation_probability": 10,
            "condition": "cloudy",
        },
        {
            "datetime": "2026-12-01T11:00+01:00",
            "precipitation_probability": 70,
            "condition": "rainy",
        },
    ]
    assert weather.rain_soon(hours) == {
        "at": "2026-12-01T11:00+01:00",
        "probability": 70,
        "condition": "rainy",
    }
    assert weather.rain_soon(hours[:1]) is None


def test_notices_come_from_the_forecast_and_follow_the_units() -> None:
    days = [
        {
            "datetime": "2026-07-01",
            "condition": "lightning-rainy",
            "wind_gust_speed": 90,
            "precipitation": 40,
            "snowfall": 0,
            "temperature": 37,
            "templow": 22,
        },
        {
            "datetime": "2026-07-02",
            "condition": "sunny",
            "wind_gust_speed": 20,
            "precipitation": 0,
            "snowfall": 0,
            "temperature": 25,
            "templow": 15,
        },
    ]
    kinds = [n["kind"] for n in weather.notices(days)]
    assert kinds == ["thunderstorm", "gusts", "heavy_rain", "heat"]
    # 37 °F is not a heat wave.
    imperial = [
        n["kind"]
        for n in weather.notices(
            [{**days[0], "condition": "sunny", "wind_gust_speed": 30, "precipitation": 0.5}],
            units="imperial",
        )
    ]
    assert imperial == []
    cold = weather.notices(
        [
            {
                "datetime": "2027-01-10",
                "condition": "snowy",
                "snowfall": 25,
                "temperature": -12,
                "templow": -20,
            }
        ]
    )
    assert [n["kind"] for n in cold] == ["heavy_snow", "cold"]


def test_units_default_by_country() -> None:
    assert weather.default_units("US") == "imperial"
    assert weather.default_units("de") == "metric"
    params = weather.forecast_params(37.2, -93.3, "imperial")
    assert (
        params["temperature_unit"],
        params["wind_speed_unit"],
        params["precipitation_unit"],
    ) == ("fahrenheit", "mph", "inch")


async def test_town_search_and_forecast_go_only_to_open_meteo() -> None:
    hosts: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(200, content=GEOCODE)
        return httpx.Response(200, json=FORECAST)

    transport = httpx.MockTransport(answer)
    places = await weather.search_places("Springfield", transport=transport)
    assert places[0]["name"] == "Springfield"
    assert places[0]["country_code"] == "US"
    assert places[0]["timezone"] == "America/Chicago"
    assert weather.place_label(places[0]).startswith("Springfield, ")
    raw = await weather.fetch_forecast(52.52, 13.405, transport=transport)
    assert raw["timezone"] == "Europe/Berlin"
    assert hosts == ["geocoding-api.open-meteo.com", "api.open-meteo.com"]
    assert await weather.search_places("x", transport=transport) == []


async def test_a_failing_open_meteo_is_an_error_not_a_crash() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(503))
    try:
        await weather.fetch_forecast(1, 2, transport=transport)
    except weather.WeatherError as exc:
        assert "503" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected WeatherError")
