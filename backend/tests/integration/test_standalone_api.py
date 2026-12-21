"""A house without Home Assistant: the standalone API and the screens' own endpoints.

No Home Assistant is configured in these tests: every calendar, forecast and
list read below is answered by Homeframe itself (standalone/hub.py), through
the same `/api/ha/*` endpoints the screens already use.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import AdminClient, without_session

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"
FEED = (FIXTURES / "family.ics").read_bytes()
FORECAST = json.loads((FIXTURES / "open_meteo_forecast_berlin.json").read_text())
SECRET_LINK = "https://calendar.example.test/calendar/ical/fam/private-0123secret/basic.ics"


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> dict[str, list]:
    """Recorded answers in place of the feed and Open-Meteo."""
    from homeframe.standalone import ics, weather

    asked: dict[str, list] = {"ics": [], "forecast": [], "search": []}

    async def fetch_ics(url: str, **_: object) -> bytes:
        asked["ics"].append(url)
        if "broken" in url:
            return b"<html>sign in</html>"
        return FEED

    async def fetch_forecast(lat: float, lon: float, **_: object) -> dict:
        asked["forecast"].append((lat, lon))
        return FORECAST

    async def search_places(query: str, **_: object) -> list[dict]:
        asked["search"].append(query)
        return [
            {
                "name": "Berlin",
                "region": "Land Berlin",
                "country": "Germany",
                "country_code": "DE",
                "latitude": 52.52,
                "longitude": 13.41,
                "timezone": "Europe/Berlin",
            }
        ]

    # Picking a town adopts its time zone process-wide (core/timezone.py): not in a test.
    from homeframe.core import timezone

    monkeypatch.setattr(timezone, "adopt", lambda zone: False)
    monkeypatch.setattr(ics, "fetch_ics", fetch_ics)
    monkeypatch.setattr(weather, "fetch_forecast", fetch_forecast)
    monkeypatch.setattr(weather, "search_places", search_places)
    return asked


def test_the_mode_starts_unset_and_is_answered(admin_client: AdminClient) -> None:
    got = admin_client.get("/api/standalone").json()
    assert (got["mode"], got["effective_mode"], got["ha_configured"]) == ("unset", "full", False)
    assert [item["id"] for item in got["lists"]] == ["shopping", "todo"]
    saved = admin_client.put("/api/standalone/mode", json={"mode": "standalone"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["effective_mode"] == "standalone"
    assert admin_client.put("/api/standalone/mode", json={"mode": "maybe"}).status_code == 422


def test_a_calendar_link_works_with_no_home_assistant(
    admin_client: AdminClient, offline: dict
) -> None:
    tried = admin_client.post("/api/standalone/calendars/test", json={"url": SECRET_LINK}).json()
    assert tried["ok"] and tried["name"] == "Family"
    added = admin_client.post("/api/standalone/calendars", json={"url": SECRET_LINK, "person": ""})
    assert added.status_code == 200, added.text
    body = added.json()
    calendar = body["calendars"][0]
    assert (calendar["id"], calendar["entity_id"], calendar["has_link"]) == (
        "family",
        "calendar.homeframe_family",
        True,
    )
    # The secret link never comes back.
    assert "private-0123secret" not in added.text
    assert calendar["link_host"] == "https://calendar.example.test/…"

    events = admin_client.get(
        "/api/ha/calendar",
        params={
            "entity_ids": "calendar.homeframe_family",
            "start": "2026-12-01T00:00:00-05:00",
            "end": "2026-12-08T00:00:00-05:00",
        },
    )
    assert events.status_code == 200, events.text
    summaries = [e["summary"] for e in events.json()["events"]]
    assert "Swim lessons" in summaries
    assert all(e["entity_id"] == "calendar.homeframe_family" for e in events.json()["events"])

    # The pickers see it as an entity.
    states = admin_client.get("/api/ha/entities", params={"domain": "calendar"})
    if states.status_code == 200:
        assert "calendar.homeframe_family" in states.text


def test_a_link_that_is_not_a_calendar_is_refused(admin_client: AdminClient, offline: dict) -> None:
    refused = admin_client.post(
        "/api/standalone/calendars", json={"url": "https://calendar.example.test/broken.ics"}
    )
    assert refused.status_code == 422
    assert "did not return a calendar" in refused.json()["detail"]
    assert admin_client.get("/api/standalone").json()["calendars"] == []


def test_a_calendar_is_changed_and_removed(admin_client: AdminClient, offline: dict) -> None:
    admin_client.post("/api/standalone/calendars", json={"url": SECRET_LINK, "name": "Kids"})
    changed = admin_client.put(
        "/api/standalone/calendars/kids",
        json={"name": "Kids' clubs", "colour": "#112233", "refresh_minutes": 61},
    )
    assert changed.status_code == 200, changed.text
    calendar = changed.json()["calendars"][0]
    assert (calendar["name"], calendar["colour"], calendar["refresh_minutes"]) == (
        "Kids' clubs",
        "#112233",
        60,
    )
    gone = admin_client.delete("/api/standalone/calendars/kids").json()
    assert gone["calendars"] == []
    ctx = admin_client.raw.app.state.ctx
    assert ctx.local.store.calendar_url("kids") == ""


def test_weather_by_town_with_no_key(admin_client: AdminClient, offline: dict) -> None:
    found = admin_client.get("/api/standalone/weather/search", params={"q": "Berlin"}).json()
    place = found["places"][0]
    # The units a place gets unless one is chosen: the house's (a new house is US English).
    assert (place["label"], place["units"]) == ("Berlin, Land Berlin, Germany", "imperial")
    saved = admin_client.put(
        "/api/standalone/weather",
        json={
            "name": place["name"],
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "timezone": place["timezone"],
            "country_code": place["country_code"],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["weather"]["now"]["condition"] == "cloudy"
    assert (saved.json()["weather"]["units"], saved.json()["weather"]["units_auto"]) == (
        "imperial",
        True,
    )

    forecast = admin_client.get(
        "/api/ha/weather/forecast",
        params={"entity_id": "weather.homeframe", "forecast_type": "daily"},
    )
    assert forecast.status_code == 200, forecast.text
    assert len(forecast.json()["forecast"]) == 7
    # Its units, left to the language: a screen in another language converts (#95).
    assert (forecast.json()["units"], forecast.json()["units_follow_language"]) == (
        "imperial", True)
    assert offline["forecast"]

    cleared = admin_client.delete("/api/standalone/weather").json()
    assert cleared["weather"] is None


def test_a_homeframe_list_on_the_screens_endpoints(admin_client: AdminClient) -> None:
    add = admin_client.post(
        "/api/ha/todo/add", json={"entity_id": "todo.homeframe_shopping", "item": "Milk"}
    )
    assert add.status_code == 200, add.text
    items = admin_client.get(
        "/api/ha/todo", params={"entity_id": "todo.homeframe_shopping"}
    ).json()["items"]
    assert [(i["summary"], i["status"]) for i in items] == [("Milk", "needs_action")]
    tick = admin_client.post(
        "/api/ha/todo/update",
        json={
            "entity_id": "todo.homeframe_shopping",
            "item": items[0]["uid"],
            "status": "completed",
        },
    )
    assert tick.status_code == 200, tick.text
    listed = admin_client.post(
        "/api/standalone/lists", json={"name": "Camping trip", "kind": "todo"}
    ).json()
    assert "camping_trip" in [item["id"] for item in listed["lists"]]


def test_countdowns_for_the_screens(admin_client: AdminClient) -> None:
    from datetime import date, timedelta

    soon = (date.today() + timedelta(days=3)).isoformat()
    added = admin_client.post(
        "/api/standalone/countdowns", json={"title": "Lisbon", "date": soon, "emoji": "✈"}
    )
    assert added.status_code == 200, added.text
    assert (
        admin_client.post(
            "/api/standalone/countdowns", json={"title": "Nope", "date": "2026-02-30"}
        ).status_code
        == 422
    )
    showing = admin_client.get("/api/standalone/countdowns/next").json()["countdowns"]
    assert [(c["title"], c["days"]) for c in showing] == [("Lisbon", 3)]


def test_trash_day_is_off_until_a_day_is_picked_and_the_feature_follows(
    admin_client: AdminClient,
) -> None:
    from datetime import date, timedelta

    def feature_on() -> bool:
        listed = admin_client.get("/api/features").json()
        found = [f for group in listed.values() if isinstance(group, list)
                 for f in group if isinstance(f, dict) and f.get("id") == "trash_day"]
        return bool(found and found[0].get("enabled"))

    # Nothing set: nothing shown, and the feature is off.
    assert admin_client.get("/api/standalone").json()["trash"]["weekday"] is None
    assert admin_client.get("/api/standalone/trash/next").json() == {"trash": None}
    assert not feature_on()

    today = date.today()
    saved = admin_client.put(
        "/api/standalone/trash", json={"weekday": today.weekday(), "recycling": "every"}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["trash"]["next"] == today.isoformat()
    assert saved.json()["trash"]["next_recycling"] is True
    assert feature_on()
    assert admin_client.get("/api/standalone/trash/next").json()["trash"] == {
        "when": "today", "date": today.isoformat(), "recycling": True, "moved": False}

    # A holiday today moves today's pickup to tomorrow; an old one is let go.
    long_ago = (today - timedelta(days=90)).isoformat()
    moved = admin_client.put("/api/standalone/trash", json={
        "weekday": today.weekday(), "recycling": "every",
        "holidays": [today.isoformat(), long_ago]})
    assert moved.json()["trash"]["holidays"] == [today.isoformat()]
    assert moved.json()["trash"]["next"] == (today + timedelta(days=1)).isoformat()
    assert moved.json()["trash"]["next_moved"] is True
    assert admin_client.put("/api/standalone/trash", json={
        "weekday": today.weekday(), "holidays": ["2099-02-30"]}).status_code == 422
    # Looked-up days off (#136): listed for about a year, each with its switch.
    looked = admin_client.put("/api/standalone/trash", json={
        "weekday": today.weekday(), "holiday_country": "US",
        "skip_holidays": ["labor_day"]}).json()["trash"]
    assert looked["holiday_country"] == "US"
    assert {row["key"] for row in looked["looked_up"]} >= {"christmas", "thanksgiving"}
    assert all(row["skipped"] == (row["key"] == "labor_day") for row in looked["looked_up"])
    assert admin_client.put("/api/standalone/trash", json={
        "weekday": today.weekday(), "holiday_country": "XX"}).status_code == 422
    admin_client.put("/api/standalone/trash",
                     json={"weekday": today.weekday(), "recycling": "every"})

    # Every other week without its week is refused, and nothing changes.
    refused = admin_client.put(
        "/api/standalone/trash", json={"weekday": 2, "recycling": "alternate"}
    )
    assert refused.status_code == 422
    assert admin_client.get("/api/standalone").json()["trash"]["weekday"] == today.weekday()

    # Clearing the day turns it off again.
    cleared = admin_client.put("/api/standalone/trash", json={"weekday": None})
    assert cleared.json()["trash"]["weekday"] is None
    assert admin_client.get("/api/standalone/trash/next").json() == {"trash": None}
    assert not feature_on()


def test_the_features_switch_turns_trash_day_off(admin_client: AdminClient) -> None:
    from datetime import date

    admin_client.put("/api/standalone/trash", json={"weekday": date.today().weekday()})
    assert admin_client.get("/api/standalone/trash/next").json()["trash"]["when"] == "today"
    switched = admin_client.put("/api/features/trash_day", json={"enabled": False})
    assert switched.status_code == 200, switched.text
    assert admin_client.get("/api/standalone/trash/next").json() == {"trash": None}
    # The day is kept for when it is switched back on.
    assert admin_client.get("/api/standalone").json()["trash"]["weekday"] == date.today().weekday()


def test_the_sources_are_for_admins(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/standalone").status_code in (401, 403)
        assert anonymous.put("/api/standalone/mode", json={"mode": "standalone"}).status_code in (
            401,
            403,
        )


def test_someone_without_home_assistant_joins_the_household(admin_client: AdminClient) -> None:
    added = admin_client.post("/api/people", json={"name": "Grandma Rose"})
    assert added.status_code == 201, added.text
    person = added.json()
    assert (person["name"], person["local"], person["kid"]) == ("Grandma Rose", True, False)
    assert person["colour"].startswith("#")
    recoloured = admin_client.patch(f"/api/people/{person['id']}", json={"colour": "#AA3366"})
    assert recoloured.status_code == 200, recoloured.text
    assert recoloured.json()["colour"] == "#aa3366"
    listed = admin_client.get("/api/people").json()["people"]
    assert [p["name"] for p in listed if p["id"] == person["id"]] == ["Grandma Rose"]
    assert admin_client.post("/api/people", json={"name": " "}).status_code == 422


def test_a_persons_shift_rotation_is_kept_and_cleared(admin_client: AdminClient) -> None:
    """#129: a repeating work pattern, for the family calendar's light band."""
    person = admin_client.post("/api/people", json={"name": "Robin"}).json()
    rota = {"start": "2026-12-07",
            "steps": [{"label": "Nights", "days": 4}, {"label": "Off", "days": 4}]}
    saved = admin_client.patch(f"/api/people/{person['id']}", json={"rotation": rota})
    assert saved.status_code == 200, saved.text
    assert saved.json()["rotation"] == rota
    listed = admin_client.get("/api/people").json()["people"]
    assert next(p for p in listed if p["id"] == person["id"])["rotation"] == rota
    bad = admin_client.patch(f"/api/people/{person['id']}",
                             json={"rotation": {"start": "2026-12-07", "steps": []}})
    assert bad.status_code == 422
    cleared = admin_client.patch(f"/api/people/{person['id']}", json={"clear_rotation": True})
    assert cleared.json()["rotation"] is None

def test_a_persons_calendar_takes_their_colour(admin_client: AdminClient, offline: dict) -> None:
    person = admin_client.post("/api/people", json={"name": "Robin", "colour": "#aa3366"}).json()
    added = admin_client.post(
        "/api/standalone/calendars", json={"url": SECRET_LINK, "person": person["id"]}
    )
    assert added.status_code == 200, added.text
    assert added.json()["calendars"][0]["colour"] == "#aa3366"


def test_an_album_from_picture_links(admin_client: AdminClient) -> None:
    made = admin_client.post("/api/tv-hub/albums", json={
        "name": "Garden", "kind": "links",
        "source": "https://pics.example.test/a.jpg\nnot a link\nhttps://pics.example.test/b.jpg"})
    assert made.status_code == 200, made.text
    albums = admin_client.get("/api/tv-hub/albums").json()
    garden = next(a for a in albums if a["name"] == "Garden")
    assert (garden["kind"], garden["count"]) == ("links", 2)
    assert all(ref.startswith("r/") for ref in garden["images"])
    bad = admin_client.post(
        "/api/tv-hub/albums", json={"name": "x", "kind": "icloud", "source": "nope"})
    assert bad.status_code in (400, 422)


def test_a_stored_app_password_is_not_sent_to_a_new_server(
    admin_client: AdminClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from homeframe.standalone import ics

    async def fetch_caldav(url, username, password, start, end, **_):
        return [FEED]

    monkeypatch.setattr(ics, "fetch_caldav", fetch_caldav)
    added = admin_client.post("/api/standalone/calendars", json={
        "url": "https://dav.example.test/cal/", "kind": "caldav", "username": "sam",
        "password": "app-pass", "name": "Work"})
    assert added.status_code == 200, added.text
    moved = admin_client.put("/api/standalone/calendars/work", json={
        "url": "https://elsewhere.example.test/cal/", "kind": "caldav", "username": "sam",
        "name": "Work"})
    assert moved.status_code == 422
    assert "app password again" in moved.json()["detail"]


def test_the_house_board_without_home_assistant_uses_homeframes_own(
    admin_client: AdminClient, offline: dict
) -> None:
    """The starter house board (core/starter.py) for a screen in no room, in a
    house with no Home Assistant: Homeframe's weather, calendars and list."""
    admin_client.put("/api/standalone/mode", json={"mode": "standalone"})
    admin_client.post("/api/standalone/calendars", json={"url": SECRET_LINK})
    admin_client.put("/api/standalone/weather", json={
        "name": "Berlin", "latitude": 52.52, "longitude": 13.41, "timezone": "Europe/Berlin"})
    preview = admin_client.get("/api/starter/house")
    assert preview.status_code == 200, preview.text
    made = admin_client.post("/api/starter/house", json={})
    assert made.status_code == 200, made.text
    board_id = made.json().get("board_id", "house-window")
    board = admin_client.get(f"/api/dashboards/{board_id}").json()
    board = board.get("draft", board) if "pages" not in board else board
    config = board["pages"][0]["widgets"][0]["config"]
    assert config["weather"] == {"entity": "weather.homeframe"}
    assert "calendar.homeframe_family" in config["calendars"]
    assert config["todo"] == "todo.homeframe_shopping"


def test_a_screen_before_the_question_is_answered_gets_no_board(
    admin_client: AdminClient,
) -> None:
    """No Home Assistant yet and nobody answered (Set up later): a screen paired
    now is not pinned to a house board made of the default lists alone, so Home
    Assistant's starter can follow when it is connected."""
    import asyncio

    from homeframe.core import starter

    ctx = admin_client.raw.app.state.ctx
    assert admin_client.post("/api/panels", json={"id": "spare", "name": "Spare"}).status_code < 300
    assert ctx.mode() == "full" and not ctx.ha.is_connected
    made = asyncio.run(starter.ensure_for_panel(ctx, "spare", admin=None, house=True))
    assert made is None
    assert ctx.dashboards.get_published(starter.HOUSE_BOARD) is None


def test_the_weather_units_follow_the_house_language_until_chosen(
    admin_client: AdminClient, offline: dict
) -> None:
    from homeframe.models.appearance import Appearance

    ctx = admin_client.raw.app.state.ctx
    ctx.appearance.save(Appearance(locale="en-GB"))
    town = {"name": "Leeds", "latitude": 53.8, "longitude": -1.5, "country_code": "GB"}
    saved = admin_client.put("/api/standalone/weather", json=town).json()["weather"]
    assert (saved["units"], saved["units_auto"]) == ("metric", True)
    assert ctx.local.store.get().weather.units is None
    assert saved["now"]["unit"] == "°C"

    chosen = admin_client.put("/api/standalone/weather", json={**town, "units": "imperial"})
    assert chosen.status_code == 200, chosen.text
    weather = chosen.json()["weather"]
    assert (weather["units"], weather["units_auto"]) == ("imperial", False)
    assert weather["now"]["unit"] == "°F"


# --- another weather service (#41) ------------------------------------------------------------

BERLIN = {"name": "Berlin", "latitude": 52.52, "longitude": 13.41,
          "timezone": "Europe/Berlin", "country_code": "DE"}


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch, offline: dict) -> dict[str, list]:
    """Bright Sky and OpenWeatherMap answering from recordings; OpenWeatherMap
    refuses any key but "good-key"."""
    from homeframe.standalone import weather, weather_providers

    current = json.loads((FIXTURES / "bright_sky_current_berlin.json").read_text())
    hours = json.loads((FIXTURES / "bright_sky_weather_berlin.json").read_text())
    asked: dict[str, list] = {"keys": [], "down": []}

    class Service(weather_providers.Provider):
        def __init__(self, provider_id: str) -> None:
            self.id = provider_id

        async def fetch(self, latitude, longitude, *, units, place="", timezone="", key="",
                        transport=None):  # noqa: ANN001
            if self.id in asked["down"]:
                raise weather.WeatherError(f"{self.name} answered 503.")
            if self.id == "openweathermap":
                asked["keys"].append(key)
                if key != "good-key":
                    raise weather.WeatherError("OpenWeatherMap refused the key.", code="denied")
            built = weather_providers.build_bright_sky(current, hours, units=units, place=place,
                                                       timezone="Europe/Berlin")
            built["state"]["attributes"]["source"] = self.id
            return built

    monkeypatch.setattr(weather_providers, "make", lambda provider_id: Service(provider_id)
                        if provider_id != "open_meteo" else None)
    return asked


def test_a_weather_service_is_chosen_tried_and_kept_with_the_town(
    admin_client: AdminClient, services: dict
) -> None:
    assert admin_client.put("/api/standalone/weather/provider",
                            json={"provider": "bright_sky"}).status_code == 422  # no town yet
    admin_client.put("/api/standalone/weather", json=BERLIN)
    chosen = admin_client.put("/api/standalone/weather/provider", json={"provider": "bright_sky"})
    assert chosen.status_code == 200, chosen.text
    got = chosen.json()["weather"]
    assert (got["provider"], got["showing"], got["provider_error"]) == ("bright_sky",
                                                                         "bright_sky", "")
    # Another town keeps the service.
    moved = admin_client.put("/api/standalone/weather", json={**BERLIN, "name": "Potsdam"})
    assert moved.json()["weather"]["provider"] == "bright_sky"


def test_official_alerts_are_shown_by_default_and_the_attention_card_is_a_choice(
    admin_client: AdminClient, services: dict
) -> None:
    body = {"alerts": True, "announce": True}
    assert admin_client.put("/api/standalone/weather/alerts",
                            json=body).status_code == 422  # no town yet
    start = admin_client.put("/api/standalone/weather", json=BERLIN).json()["weather"]
    assert (start["alerts"], start["alerts_announce"]) == (True, False)
    assert (start["alerts_now"], start["alerts_error"]) == (0, "")
    saved = admin_client.put("/api/standalone/weather/alerts", json=body)
    assert saved.status_code == 200, saved.text
    assert (saved.json()["weather"]["alerts"], saved.json()["weather"]["alerts_announce"]) == (
        True, True)
    # Another town and another service keep the choice.
    admin_client.put("/api/standalone/weather/provider", json={"provider": "nws"})
    moved = admin_client.put("/api/standalone/weather", json={**BERLIN, "name": "Potsdam"})
    got = moved.json()["weather"]
    assert (got["provider"], got["alerts"], got["alerts_announce"]) == ("nws", True, True)
    # Alerts off: the attention card is off with them.
    off = admin_client.put("/api/standalone/weather/alerts",
                           json={"alerts": False, "announce": True}).json()["weather"]
    assert (off["alerts"], off["alerts_announce"]) == (False, False)
    with without_session(admin_client) as anonymous:
        assert anonymous.put("/api/standalone/weather/alerts",
                             json=body).status_code in (401, 403)


def test_european_warnings_are_off_until_turned_on_where_they_cover_the_town(
    admin_client: AdminClient, services: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DWD and MeteoAlarm (#240): the admin says which cover the town; each is
    off until turned on; a new town keeps the choice. Answers are recordings."""
    import httpx

    from homeframe.standalone import weather_providers

    asked: list[str] = []

    async def get(url, *, name, params=None, headers=None, transport=None):  # noqa: ANN001, ANN202
        asked.append(url)
        file = {"ows": "dwd_warnings_hoernum.json", "uvi.json": "dwd_uvi.json",
                "gt.json": "dwd_gt.json"}.get(url.rsplit("/", 1)[-1])
        if file is None:
            return httpx.Response(200, json={"warnings": []})
        answer = json.loads((FIXTURES / file).read_text())
        # Whenever this runs: the warnings still stand, the forecasts are today's.
        for feature in answer.get("features", []):
            feature["properties"]["EXPIRES"] = "2099-01-01T00:00:00Z"
        if "forecast_day" in answer:
            answer["forecast_day"] = datetime.now(ZoneInfo("Europe/Berlin")).date().isoformat()
        return httpx.Response(200, json=answer)

    monkeypatch.setattr(weather_providers, "_get", get)
    start = admin_client.put("/api/standalone/weather", json=BERLIN).json()["weather"]
    assert (start["alerts_dwd"], start["alerts_meteoalarm"]) == (False, False)
    assert start["europe"]["covers"] == {"dwd": True, "meteoalarm": True}
    assert start["europe"]["region"] == "Stadt Berlin"
    assert asked == []
    on = admin_client.put("/api/standalone/weather/alerts",
                          json={"alerts": True, "announce": False, "dwd": True})
    assert on.status_code == 200, on.text
    got = on.json()["weather"]
    assert (got["alerts_dwd"], got["alerts_meteoalarm"]) == (True, False)
    assert got["europe"]["dwd_now"] == 1
    assert got["europe"]["levels"]["sender"] == "Deutscher Wetterdienst"
    # Left out: kept. A new town keeps both.
    kept = admin_client.put("/api/standalone/weather/alerts",
                            json={"alerts": True, "announce": True}).json()["weather"]
    assert (kept["alerts_dwd"], kept["alerts_announce"]) == (True, True)
    moved = admin_client.put("/api/standalone/weather", json={**BERLIN, "name": "Potsdam"})
    assert moved.json()["weather"]["alerts_dwd"] is True
    # The MeteoAlarm region by hand: one from the place's list, or back to the map.
    admin_client.put("/api/standalone/weather/alerts",
                     json={"alerts": True, "announce": False, "meteoalarm": True})
    path = "/api/standalone/weather/meteoalarm-region"
    regions = admin_client.get("/api/standalone").json()["weather"]["europe"]["regions"]
    pick = next(r for r in regions if r["name"] == "Stadt Potsdam")
    for wrong in ("AT305", "Potsdam", "DE9999999"):
        assert admin_client.put(path, json={"region": wrong}).status_code == 422, wrong
    picked = admin_client.put(path, json={"region": pick["code"]})
    assert picked.status_code == 200, picked.text
    europe = picked.json()["weather"]["europe"]
    assert (europe["region"], europe["region_chosen"]) == ("Stadt Potsdam", True)
    back = admin_client.put(path, json={"region": ""}).json()["weather"]["europe"]
    assert (back["region"], back["region_chosen"]) == ("Stadt Berlin", False)
    with without_session(admin_client) as anonymous:
        assert anonymous.put(path, json={"region": ""}).status_code in (401, 403)


def test_alert_entities_from_home_assistant_are_a_choice_and_none_by_default(
    admin_client: AdminClient, services: dict
) -> None:
    start = admin_client.get("/api/standalone").json()["ha_alerts"]
    assert start == {"entities": [], "announce": False, "now": 0, "unread": []}
    body = {"entities": ["sensor.nws_alerts", "sensor.nws_alerts"], "announce": True}
    saved = admin_client.put("/api/standalone/weather/ha-alerts", json=body)
    assert saved.status_code == 200, saved.text
    got = saved.json()["ha_alerts"]
    assert (got["entities"], got["announce"]) == (["sensor.nws_alerts"], True)
    assert admin_client.put("/api/standalone/weather/ha-alerts",
                            json={"entities": ["not an entity"]}).status_code == 422
    # No entities: the attention card is off with them.
    cleared = admin_client.put("/api/standalone/weather/ha-alerts",
                               json={"entities": [], "announce": True}).json()["ha_alerts"]
    assert (cleared["entities"], cleared["announce"]) == ([], False)
    with without_session(admin_client) as anonymous:
        assert anonymous.put("/api/standalone/weather/ha-alerts",
                             json=body).status_code in (401, 403)


def test_a_key_is_needed_checked_kept_secret_and_never_sent_back(
    admin_client: AdminClient, services: dict
) -> None:
    admin_client.put("/api/standalone/weather", json=BERLIN)
    missing = admin_client.put("/api/standalone/weather/provider",
                               json={"provider": "openweathermap"})
    assert missing.status_code == 422 and "key" in missing.json()["detail"]
    wrong = admin_client.put("/api/standalone/weather/provider",
                             json={"provider": "openweathermap", "api_key": "bad"})
    assert wrong.status_code == 422
    assert admin_client.get("/api/standalone").json()["weather"]["provider"] == "open_meteo"
    right = admin_client.put("/api/standalone/weather/provider",
                             json={"provider": "openweathermap", "api_key": "good-key"})
    assert right.status_code == 200, right.text
    assert right.json()["weather"]["has_key"] is True
    assert "good-key" not in right.text
    # Chosen again later, the stored key is used.
    admin_client.put("/api/standalone/weather/provider", json={"provider": "open_meteo"})
    again = admin_client.put("/api/standalone/weather/provider",
                             json={"provider": "openweathermap"})
    assert again.status_code == 200 and services["keys"][-1] == "good-key"


def test_a_service_that_is_down_falls_back_to_open_meteo_with_a_note(
    admin_client: AdminClient, services: dict
) -> None:
    admin_client.put("/api/standalone/weather", json=BERLIN)
    services["down"].append("met_norway")
    saved = admin_client.put("/api/standalone/weather/provider", json={"provider": "met_norway"})
    assert saved.status_code == 200, saved.text
    got = saved.json()["weather"]
    assert (got["provider"], got["showing"]) == ("met_norway", "open_meteo")
    assert "503" in got["provider_error"]
    forecast = admin_client.get(
        "/api/ha/weather/forecast",
        params={"entity_id": "weather.homeframe", "forecast_type": "daily"},
    )
    assert len(forecast.json()["forecast"]) == 7


# --- calendars by signing in (#43) ---------------------------------------------------------------

GOOGLE_ANSWERS = json.loads((FIXTURES / "google_calendar_answers.json").read_text())
CLIENT = "123-abc.apps.googleusercontent.com"


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Google's sign-in and Calendar API, answered from documented examples."""
    from homeframe.standalone import accounts

    state: dict[str, Any] = {"polls": 0, "signed_in_after": 2, "revoked": [], "refreshed": 0}

    async def start_device(provider: str, client_id: str, **asked: object) -> accounts.DeviceCode:
        state.setdefault("started", []).append({"client_id": client_id, **asked})
        code = GOOGLE_ANSWERS["device_code"]
        return accounts.DeviceCode(code["device_code"], code["user_code"],
                                   code["verification_url"], code["expires_in"], 5)

    async def poll_device(provider: str, client_id: str, device_code: str,
                          **_: object) -> accounts.Tokens:
        state["polls"] += 1
        if state["polls"] < state["signed_in_after"]:
            raise accounts.AccountError("Waiting", code="pending")
        token = GOOGLE_ANSWERS["token"]
        return accounts.Tokens(token["access_token"], 3600, token["refresh_token"])

    async def list_calendars(provider: str, access_token: str, **_: object) -> list[dict]:
        return [
            {"remote_id": i["id"], "name": i["summary"], "colour": i["backgroundColor"],
             "primary": bool(i.get("primary")),
             "writable": i.get("accessRole") in ("owner", "writer")}
            for i in GOOGLE_ANSWERS["calendar_list"]["items"]
        ]

    async def fetch_events(provider: str, access_token: str, remote_id: str, start, end, zone,
                           **_: object) -> list[dict]:  # noqa: ANN001
        return [{"summary": "Swim practice", "start": "2026-12-03T17:30:00-05:00",
                 "end": "2026-12-03T18:30:00-05:00", "description": "", "location": "",
                 "uid": "evt1"}]

    async def refresh(*_: object, **__: object) -> accounts.Tokens:
        state["refreshed"] += 1
        return accounts.Tokens("ya29.renewed", 3600)

    async def revoke(provider: str, token: str, **_: object) -> bool:
        state["revoked"].append(token)
        return True

    for fake in (start_device, poll_device, list_calendars, fetch_events, refresh, revoke):
        monkeypatch.setattr(accounts, fake.__name__, fake)
    return state


def _sign_in(admin_client: AdminClient) -> dict[str, Any]:
    started = admin_client.post("/api/standalone/accounts/start", json={
        "provider": "google", "client_id": CLIENT, "client_secret": "the-client-secret"})
    assert started.status_code == 200, started.text
    flow = started.json()
    assert (flow["user_code"], flow["verification_url"]) == ("GQVQ-JKEC",
                                                             "https://www.google.com/device")
    signins = admin_client.raw.app.state.ctx.local.signins
    # Asked too soon, the provider is not asked at all.
    assert admin_client.post("/api/standalone/accounts/poll",
                             json={"flow": flow["flow"]}).json()["state"] == "pending"
    for _ in range(3):
        for item in signins.values():
            item["next_poll"] = 0  # the interval has passed
        answer = admin_client.post("/api/standalone/accounts/poll",
                                   json={"flow": flow["flow"]}).json()
        if answer["state"] == "done":
            return answer
    raise AssertionError("never signed in")


def test_google_sign_in_picks_calendars_and_keeps_tokens_on_the_server(
    admin_client: AdminClient, google: dict
) -> None:
    done = _sign_in(admin_client)
    account = done["standalone"]["accounts"][0]
    assert (account["provider"], account["label"]) == ("google", "someone@example.com")
    listed = admin_client.get(f"/api/standalone/accounts/{account['id']}/calendars").json()
    family = next(c for c in listed["calendars"] if c["name"] == "Family")
    assert family["added"] is False
    added = admin_client.post(f"/api/standalone/accounts/{account['id']}/calendars",
                              json={"remote_id": family["remote_id"]})
    assert added.status_code == 200, added.text
    calendar = next(c for c in added.json()["calendars"] if c["kind"] == "google")
    assert (calendar["name"], calendar["link_host"]) == ("Family", "someone@example.com")
    # No token or client secret ever comes back.
    for text in (added.text, admin_client.get("/api/standalone").text):
        assert "example-refresh-token" not in text and "the-client-secret" not in text
        assert "ya29" not in text
    # Twice is refused; renamed like any calendar; its events on the screens' endpoint.
    assert admin_client.post(f"/api/standalone/accounts/{account['id']}/calendars",
                             json={"remote_id": family["remote_id"]}).status_code == 409
    renamed = admin_client.put(f"/api/standalone/calendars/{calendar['id']}", json={
        "name": "Us", "kind": "google", "colour": calendar["colour"], "person": "",
        "refresh_minutes": 30})
    assert renamed.status_code == 200, renamed.text
    events = admin_client.get("/api/ha/calendar", params={
        "entity_ids": calendar["entity_id"],
        "start": "2026-12-01T00:00:00+00:00", "end": "2026-12-10T00:00:00+00:00"})
    assert events.status_code == 200, events.text
    assert "Swim practice" in events.text


def test_disconnecting_revokes_and_removes_the_accounts_calendars(
    admin_client: AdminClient, google: dict
) -> None:
    done = _sign_in(admin_client)
    account = done["standalone"]["accounts"][0]
    admin_client.post(f"/api/standalone/accounts/{account['id']}/calendars",
                      json={"remote_id": "someone@example.com"})
    gone = admin_client.delete(f"/api/standalone/accounts/{account['id']}")
    assert gone.status_code == 200, gone.text
    body = gone.json()
    assert body["revoked"] is True and google["revoked"] == ["1//example-refresh-token"]
    assert body["accounts"] == [] and not [c for c in body["calendars"] if c["kind"] == "google"]
    store = admin_client.raw.app.state.ctx.local.store  # type: ignore[attr-defined]
    assert store.account_secret(account["id"], "refresh_token") == ""


def test_changes_need_a_sign_in_again_then_the_calendar_takes_screen_writes(
    admin_client: AdminClient, google: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from homeframe.standalone import accounts

    made: list[dict[str, Any]] = []

    async def create_event(provider: str, token: str, remote_id: str, fields, zone,  # noqa: ANN001
                           **asked: Any) -> str:
        made.append({"remote_id": remote_id, "summary": fields.summary, "key": asked["key"]})
        return asked["key"]

    monkeypatch.setattr(accounts, "create_event", create_event)
    account = _sign_in(admin_client)["standalone"]["accounts"][0]
    assert account["writes"] is False
    added = admin_client.post(f"/api/standalone/accounts/{account['id']}/calendars",
                              json={"remote_id": FAMILY_ID, "writable": True}).json()
    calendar = next(c for c in added["calendars"] if c["kind"] == "google")
    assert calendar["writable"] is False  # read-only sign-in: asked for, not given
    change = {"name": "Family", "kind": "google", "colour": calendar["colour"], "person": "",
              "refresh_minutes": 30, "writable": True}
    refused = admin_client.put(f"/api/standalone/calendars/{calendar['id']}", json=change)
    assert refused.status_code == 422 and "again" in refused.json()["detail"]
    # Signed in again, changes allowed: the same account, its client and secret kept.
    google["polls"] = 0
    again = admin_client.post("/api/standalone/accounts/start", json={
        "provider": "google", "account": account["id"], "writes": True})
    assert again.status_code == 200, again.text
    assert (google["started"][-1]["client_id"], google["started"][-1]["writes"]) == (
        CLIENT, True)
    signins = admin_client.raw.app.state.ctx.local.signins
    for _ in range(3):
        for item in signins.values():
            item["next_poll"] = 0
        answer = admin_client.post("/api/standalone/accounts/poll",
                                   json={"flow": again.json()["flow"]}).json()
        if answer["state"] == "done":
            break
    assert answer["state"] == "done" and answer["account"] == account["id"]
    state = answer["standalone"]
    assert len(state["accounts"]) == 1 and state["accounts"][0]["writes"] is True
    assert [c["id"] for c in state["calendars"] if c["kind"] == "google"] == [calendar["id"]]
    # A calendar the account may only read stays read-only.
    holidays = admin_client.post(f"/api/standalone/accounts/{account['id']}/calendars",
                                 json={"remote_id": HOLIDAYS_ID}).json()
    holiday = next(c for c in holidays["calendars"] if c["remote_id"] == HOLIDAYS_ID)
    assert admin_client.put(f"/api/standalone/calendars/{holiday['id']}", json={
        **change, "name": "Holidays"}).status_code == 422
    turned = admin_client.put(f"/api/standalone/calendars/{calendar['id']}", json=change)
    assert turned.status_code == 200, turned.text
    # The screens' own endpoint, with the same rules as every calendar write.
    sent = admin_client.post("/api/ha/calendar/event", json={
        "entity_id": calendar["entity_id"], "summary": "Pizza night", "all_day": False,
        "start": "2026-12-05T18:00:00-05:00", "end": "2026-12-05T19:00:00-05:00"})
    assert sent.status_code == 200, sent.text
    assert made == [{"remote_id": FAMILY_ID, "summary": "Pizza night", "key": made[0]["key"]}]


FAMILY_ID = "family0example@group.calendar.google.com"
HOLIDAYS_ID = "en.usa#holiday@group.v.calendar.google.com"


def test_sign_in_needs_googles_secret_and_a_real_tenant(admin_client: AdminClient,
                                                         google: dict) -> None:
    assert admin_client.post("/api/standalone/accounts/start", json={
        "provider": "google", "client_id": CLIENT}).status_code == 422
    assert admin_client.post("/api/standalone/accounts/start", json={
        "provider": "microsoft", "client_id": CLIENT, "tenant": "a/b"}).status_code == 422
    assert admin_client.post("/api/standalone/accounts/poll",
                             json={"flow": "nonexistent"}).json()["state"] == "expired"
    assert admin_client.post("/api/standalone/calendars", json={
        "url": "https://x.example.test/a.ics", "kind": "google"}).status_code == 422
    with without_session(admin_client) as anonymous:
        assert anonymous.post("/api/standalone/accounts/start", json={
            "provider": "google", "client_id": CLIENT,
            "client_secret": "s"}).status_code in (401, 403)
