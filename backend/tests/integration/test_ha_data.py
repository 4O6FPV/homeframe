"""Service-backed widget data — FR-W-7 (calendar), FR-W-8 (to-do), FR-W-10 (weather).

All three read data that is *not* in entity state, via `call_service` with
`return_response`. That is the property these tests are really pinning down: a
widget that read state would show a next-event, an item count, and current
conditions — and no calendar, list, or forecast at all.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        server = runner.mock
        server.state.calendar_events["calendar.family"] = [
            {
                "summary": "Bin day",
                "start": "2026-07-27",  # date-only: an all-day event
                "end": "2026-07-28",
                "description": "",
            },
            {
                "summary": "Dentist",
                "start": "2026-07-27T14:30:00+00:00",
                "end": "2026-07-27T15:15:00+00:00",
                "location": "High Street",
            },
        ]
        server.state.calendar_events["calendar.family"].append(
            {
                "summary": "Sam working",
                "start": "2026-07-27T07:00:00+00:00",
                "end": "2026-07-27T15:30:00+00:00",
            }
        )
        server.state.calendar_events["calendar.work"] = [
            {
                "summary": "Standup",
                "start": "2026-07-27T09:00:00+00:00",
                "end": "2026-07-27T09:15:00+00:00",
            },
        ]
        server.state.todo_items["todo.shopping"] = [
            {"summary": "Milk", "status": "needs_action"},
            {"summary": "Bread", "status": "completed"},
        ]
        server.state.forecasts[("weather.home", "daily")] = [
            {"datetime": "2026-07-27T00:00:00+00:00", "temperature": 24, "templow": 14},
            {"datetime": "2026-07-28T00:00:00+00:00", "temperature": 22, "templow": 13},
        ]
        server.state.forecasts[("weather.home", "hourly")] = [
            {"datetime": "2026-07-27T12:00:00+00:00", "temperature": 21},
        ]
        yield server


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA) -> AdminClient:
    response = admin_client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
    )
    assert response.status_code == 200
    return admin_client


# --- calendar (FR-W-7) -----------------------------------------------------


def test_events_merge_across_calendars(connected: AdminClient) -> None:
    """FR-W-7: "Renders events from ≥2 calendar.* entities"."""
    body = connected.get(
        "/api/ha/calendar",
        params={
            "entity_ids": "calendar.family,calendar.work",
            "start": "2026-07-27T00:00:00+00:00",
            "end": "2026-07-28T00:00:00+00:00",
        },
    ).json()

    assert len(body["events"]) == 4
    # Each event knows which calendar it came from, which is what lets the
    # widget colour-code by source.
    sources = {event["entity_id"] for event in body["events"]}
    assert sources == {"calendar.family", "calendar.work"}


def test_the_houses_hidden_words_keep_events_off_the_screens(connected: AdminClient) -> None:
    """A shift pattern is on the family calendar for the house to read, not for
    the walls and TVs to show: the house lists its words once (Setup → Look)."""
    appearance = connected.get("/api/appearance").json()
    saved = connected.put("/api/appearance", json={**appearance, "calendar_hide": ["sam working"]})
    assert saved.status_code == 200, saved.text
    body = connected.get(
        "/api/ha/calendar",
        params={
            "entity_ids": "calendar.family",
            "start": "2026-07-27T00:00:00+00:00",
            "end": "2026-07-28T00:00:00+00:00",
        },
    ).json()
    assert [event["summary"] for event in body["events"]] == ["Bin day", "Dentist"]


def test_events_are_returned_in_time_order(connected: AdminClient) -> None:
    body = connected.get(
        "/api/ha/calendar",
        params={
            "entity_ids": "calendar.family,calendar.work",
            "start": "2026-07-27T00:00:00+00:00",
            "end": "2026-07-28T00:00:00+00:00",
        },
    ).json()
    starts = [event["start"] for event in body["events"]]
    assert starts == sorted(starts)


def test_all_day_events_keep_their_date_only_form(connected: AdminClient) -> None:
    """The widget distinguishes all-day from timed by the absence of a time,
    so the backend must not normalise that away."""
    body = connected.get(
        "/api/ha/calendar",
        params={"entity_ids": "calendar.family"},
    ).json()
    bin_day = next(event for event in body["events"] if event["summary"] == "Bin day")
    assert "T" not in bin_day["start"]


def test_calendar_defaults_to_a_week(connected: AdminClient) -> None:
    body = connected.get("/api/ha/calendar", params={"entity_ids": "calendar.family"}).json()
    assert body["start"] and body["end"]


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "params",
    [
        {"entity_ids": "light.not_a_calendar"},
        {"entity_ids": "not-an-entity"},
        {"entity_ids": ""},
        {"entity_ids": ",".join(f"calendar.c{i}" for i in range(40))},
    ],
)
def test_calendar_rejects_bad_entity_lists(connected: AdminClient, params: dict) -> None:
    assert connected.get("/api/ha/calendar", params=params).status_code == 422


@pytest.mark.adversarial
def test_calendar_range_is_bounded(connected: AdminClient) -> None:
    """An unbounded range would make HA's recorder do a great deal of work."""
    response = connected.get(
        "/api/ha/calendar",
        params={
            "entity_ids": "calendar.family",
            "start": "2020-01-01T00:00:00+00:00",
            "end": "2030-01-01T00:00:00+00:00",
        },
    )
    assert response.status_code == 422


@pytest.mark.adversarial
def test_calendar_rejects_an_inverted_range(connected: AdminClient) -> None:
    response = connected.get(
        "/api/ha/calendar",
        params={
            "entity_ids": "calendar.family",
            "start": "2026-07-28T00:00:00+00:00",
            "end": "2026-07-27T00:00:00+00:00",
        },
    )
    assert response.status_code == 422


# --- to-do (FR-W-8) --------------------------------------------------------


def test_todo_items_are_listed(connected: AdminClient) -> None:
    body = connected.get("/api/ha/todo", params={"entity_id": "todo.shopping"}).json()
    assert [item["summary"] for item in body["items"]] == ["Milk", "Bread"]
    assert body["items"][1]["status"] == "completed"


def test_adding_an_item_calls_todo_add_item(connected: AdminClient, ha: MockHA) -> None:
    """FR-W-8: "adding calls `todo.add_item`"."""
    response = connected.post(
        "/api/ha/todo/add", json={"entity_id": "todo.shopping", "item": "Eggs"}
    )
    assert response.status_code == 200

    call = next(c for c in ha.service_calls if c.service == "add_item")
    assert call.domain == "todo"
    assert call.service_data == {"item": "Eggs"}
    assert call.target["entity_id"] == "todo.shopping"


def test_checking_an_item_calls_todo_update_item(connected: AdminClient, ha: MockHA) -> None:
    """FR-W-8: "Checking an item calls `todo.update_item`"."""
    response = connected.post(
        "/api/ha/todo/update",
        json={"entity_id": "todo.shopping", "item": "Milk", "status": "completed"},
    )
    assert response.status_code == 200

    call = next(c for c in ha.service_calls if c.service == "update_item")
    assert call.service_data == {"item": "Milk", "status": "completed"}


@pytest.mark.adversarial
@pytest.mark.parametrize("entity_id", ["light.kitchen", "not-an-entity", "todo"])
def test_todo_rejects_non_todo_entities(connected: AdminClient, entity_id: str) -> None:
    assert connected.get("/api/ha/todo", params={"entity_id": entity_id}).status_code == 422


@pytest.mark.adversarial
def test_todo_rejects_an_invalid_status(connected: AdminClient) -> None:
    response = connected.post(
        "/api/ha/todo/update",
        json={"entity_id": "todo.shopping", "item": "Milk", "status": "deleted"},
    )
    assert response.status_code == 422


# --- weather (FR-W-10) -----------------------------------------------------


def test_daily_forecast_uses_get_forecasts(connected: AdminClient, ha: MockHA) -> None:
    """FR-W-10: "Uses `weather.get_forecasts`"."""
    body = connected.get(
        "/api/ha/weather/forecast", params={"entity_id": "weather.home"}
    ).json()

    assert body["type"] == "daily"
    assert len(body["forecast"]) == 2
    assert body["forecast"][0]["temperature"] == 24

    call = next(c for c in ha.service_calls if c.service == "get_forecasts")
    assert call.service_data == {"type": "daily"}


def test_hourly_forecast(connected: AdminClient) -> None:
    body = connected.get(
        "/api/ha/weather/forecast",
        params={"entity_id": "weather.home", "forecast_type": "hourly"},
    ).json()
    assert body["type"] == "hourly"
    assert len(body["forecast"]) == 1


@pytest.mark.adversarial
def test_weather_rejects_a_bad_forecast_type(connected: AdminClient) -> None:
    response = connected.get(
        "/api/ha/weather/forecast",
        params={"entity_id": "weather.home", "forecast_type": "yearly"},
    )
    assert response.status_code == 422


@pytest.mark.adversarial
def test_unknown_entity_returns_an_empty_forecast_not_an_error(
    connected: AdminClient,
) -> None:
    """A dashboard can reference a weather entity that has gone away; that is a
    missing forecast, not a server fault (FR-HA-9)."""
    body = connected.get(
        "/api/ha/weather/forecast", params={"entity_id": "weather.gone"}
    ).json()
    assert body["forecast"] == []


# --- resilience and auth ---------------------------------------------------


@pytest.mark.adversarial
def test_all_endpoints_degrade_when_ha_is_disconnected(admin_client: AdminClient) -> None:
    for path, params in (
        ("/api/ha/calendar", {"entity_ids": "calendar.family"}),
        ("/api/ha/todo", {"entity_id": "todo.shopping"}),
        ("/api/ha/weather/forecast", {"entity_id": "weather.home"}),
    ):
        assert admin_client.get(path, params=params).status_code == 503


@pytest.mark.adversarial
def test_all_endpoints_require_authentication(connected: AdminClient) -> None:
    with without_session(connected) as anon:
        calendar = anon.get("/api/ha/calendar", params={"entity_ids": "calendar.family"})
        assert calendar.status_code == 401
        assert anon.get("/api/ha/todo", params={"entity_id": "todo.shopping"}).status_code == 401
        assert (
            anon.get("/api/ha/weather/forecast", params={"entity_id": "weather.home"}).status_code
            == 401
        )
