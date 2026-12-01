"""A house without Home Assistant: the standalone API and the screens' own endpoints.

No Home Assistant is configured in these tests: every calendar, forecast and
list read below is answered by Homeframe itself (standalone/hub.py), through
the same `/api/ha/*` endpoints the screens already use.
"""

from __future__ import annotations

import json
from pathlib import Path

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
