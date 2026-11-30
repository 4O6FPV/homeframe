"""The trip countdown's endpoints (api/trips.py) and its settings."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from tests.conftest import AdminClient

LA = ZoneInfo("America/Los_Angeles")
EVENTS = [
    {"summary": "Vietnam", "start": "2026-11-05", "end": "2026-11-20"},
    {"summary": "Stay at Conrad Las Vegas at Resorts World", "start": "2027-04-09",
     "end": "2027-04-13"},
    {"summary": "Flight to Las Vegas (AS 636)", "start": "2027-04-09T20:50:00-07:00",
     "end": "2027-04-09T23:31:00-07:00"},
    {"summary": "Flight to Denver (AS 403)", "start": "2027-04-12T19:45:00-07:00",
     "end": "2027-04-12T22:32:00-07:00"},
]


def _travel_calendar(admin_client: AdminClient) -> list[list[str]]:
    from homeframe.trips.service import trips_of

    service = trips_of(admin_client.raw.app.state.ctx)
    reads: list[list[str]] = []

    async def fetch(calendars, start, end):
        reads.append(list(calendars))
        return [{**e, "calendar": "calendar.travel"} for e in EVENTS]

    service._fetch = fetch
    service._now = lambda: datetime(2026, 11, 1, 9, 0, tzinfo=LA)
    service._zone = LA
    return reads


def test_no_travel_calendar_is_no_countdown(admin_client: AdminClient) -> None:
    reads = _travel_calendar(admin_client)
    assert admin_client.get("/api/trips/next").json() == {"trip": None}
    assert admin_client.get("/api/trips").json()["trips"] == []
    assert reads == []


def test_the_admin_sees_the_trips_and_renames_one(admin_client: AdminClient) -> None:
    reads = _travel_calendar(admin_client)
    current = admin_client.get("/api/appearance").json()
    assert (current["trip_calendars"], current["trip_horizon_days"], current["trip_names"]) == (
        [], 120, {})
    saved = admin_client.put("/api/appearance", json={
        **current, "trip_calendars": ["calendar.travel"], "trip_horizon_days": 200,
    })
    assert saved.status_code == 200, saved.text

    listed = admin_client.get("/api/trips").json()
    assert [(t["key"], t["name"], t["days"]) for t in listed["trips"]] == [
        ("2026-11-05", "Vietnam", 15), ("2027-04-09", "Las Vegas", 4)]
    assert listed["trips"][1]["events"] == [
        "Stay at Conrad Las Vegas at Resorts World", "Flight to Las Vegas (AS 636)",
        "Flight to Denver (AS 403)"]
    assert listed["countdown"] == "Vietnam in 4 days"
    assert admin_client.get("/api/trips/next").json()["trip"]["text"] == "Vietnam in 4 days"

    current = admin_client.get("/api/appearance").json()
    admin_client.put("/api/appearance", json={**current, "trip_names": {"2027-04-09": "Vegas"}})
    renamed = admin_client.post("/api/trips/refresh").json()["trips"][1]
    assert (renamed["name"], renamed["computed"]) == ("Vegas", "Las Vegas")
    assert reads and set(map(tuple, reads)) == {("calendar.travel",)}


def test_a_bad_trip_setting_is_refused(admin_client: AdminClient) -> None:
    current = admin_client.get("/api/appearance").json()
    bad = admin_client.put("/api/appearance", json={**current, "trip_calendars": ["light.x"]})
    assert bad.status_code == 422


def test_the_trip_list_is_for_admins(admin_client: AdminClient) -> None:
    from tests.conftest import without_session

    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/trips").status_code in (401, 403)
        assert anonymous.get("/api/trips/next").status_code in (401, 403)
