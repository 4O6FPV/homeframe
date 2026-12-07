"""Adding, changing and deleting calendar events from a screen (core/calendar_edit.py).

What is pinned down here:

- the shapes Home Assistant is sent: `calendar.create_event` for a new event
  (`calendar/event/create` for a repeating one), the websocket's
  `calendar/event/update` and `/delete` for the rest, with the occurrence's
  `recurrence_id` and, for "this and following", its range (#129);
- feature gating: a calendar offers only what its `supported_features` allow,
  and the server refuses the rest whatever the client sends;
- authorization: a signed-in session may change any calendar, a wall only one
  on a board it shows that lets walls edit (`Dashboard.calendar_edits`, off by
  default) — the chrome's every-calendar read is never a license to write.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from homeframe.api import ha_data
from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import lights, window_board
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

TOKEN_HEADER = "X-Panel-Token"  # noqa: S105 - header name, not a credential
ALL_FEATURES = 1 | 2 | 4  # CalendarEntityFeature: create, delete, update

SINGLE = {
    "uid": "evt-1",
    "summary": "Piano lesson",
    "start": "2026-07-27T16:00:00+00:00",
    "end": "2026-07-27T17:00:00+00:00",
}
REPEATING = {
    "uid": "evt-2",
    "recurrence_id": "20260728T090000Z",
    "rrule": "FREQ=WEEKLY",
    "summary": "Swimming",
    "start": "2026-07-28T09:00:00+00:00",
    "end": "2026-07-28T10:00:00+00:00",
}


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        server = runner.mock
        server.state.calendar_events["calendar.family"] = [dict(SINGLE), dict(REPEATING)]
        yield server


def _features(ha: MockHA, app, bits: int) -> None:
    """Give calendar.family these feature bits, in HA and (once synced) here."""
    ha.state.states["calendar.family"]["attributes"]["supported_features"] = bits
    app.state.ctx.states._on_entities_event(  # noqa: SLF001
        {"a": {"calendar.family": {"s": "off", "a": {"supported_features": bits}}}}
    )


@pytest.fixture
def house(admin_client: AdminClient, ha: MockHA, app) -> AdminClient:
    """The kitchen board names the family calendar; the hall board names none."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    for _ in range(100):
        if admin_client.get("/api/ha/status").json().get("registry_synced"):
            break
        time.sleep(0.05)
    _features(ha, app, ALL_FEATURES)
    return admin_client


def _board(admin: AdminClient, board_id: str, *, calendars: list[str], edits: bool) -> None:
    record = window_board(
        board_id, tiles=lights("light.kitchen_main"), config={"calendars": calendars},
        calendar_edits=edits,
    )
    assert admin.put(f"/api/dashboards/{board_id}", json=record).status_code in (200, 201)
    assert admin.post(f"/api/dashboards/{board_id}/publish").status_code == 200


def _panel(admin: AdminClient, board_id: str) -> dict[str, str]:
    created = admin.post(
        "/api/panels", json={"id": f"{board_id}-panel", "name": board_id, "dashboard_id": board_id}
    )
    assert created.status_code == 201, created.text
    return {TOKEN_HEADER: created.json()["token"], CSRF_HEADER_NAME: "panel-csrf"}


def _as_panel(raw) -> None:
    raw.cookies.set(CSRF_COOKIE_NAME, "panel-csrf")


NEW_TIMED = {
    "entity_id": "calendar.family",
    "summary": "  Dentist  ",
    "all_day": False,
    "start": "2026-07-29T14:30:00-07:00",
    "end": "2026-07-29T15:15:00-07:00",
    "location": "Main Street",
    "description": "",
}


# --- shaping ---------------------------------------------------------------


def test_a_new_timed_event_is_create_event_with_its_times(house: AdminClient, ha: MockHA) -> None:
    response = house.post("/api/ha/calendar/event", json=NEW_TIMED)
    assert response.status_code == 200, response.text
    call = next(c for c in ha.service_calls if c.service == "create_event")
    assert (call.domain, call.target) == ("calendar", {"entity_id": "calendar.family"})
    # Trimmed, offset kept, and an empty description left out altogether.
    assert call.service_data == {
        "summary": "Dentist",
        "start_date_time": "2026-07-29T14:30:00-07:00",
        "end_date_time": "2026-07-29T15:15:00-07:00",
        "location": "Main Street",
    }


def test_an_all_day_event_is_sent_as_dates(house: AdminClient, ha: MockHA) -> None:
    body = {**NEW_TIMED, "all_day": True, "start": "2026-07-31", "end": "2026-08-01"}
    assert house.post("/api/ha/calendar/event", json=body).status_code == 200
    call = next(c for c in ha.service_calls if c.service == "create_event")
    assert call.service_data["start_date"] == "2026-07-31"
    assert call.service_data["end_date"] == "2026-08-01"
    assert "start_date_time" not in call.service_data


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        ({"end": "2026-07-29T14:00:00-07:00"}, "end after it starts"),
        ({"start": "2026-07-29T14:30:00", "end": "2026-07-29T15:00:00"}, "offset"),
        ({"start": "tomorrow"}, "Not a time"),
    ],
)
def test_an_impossible_event_is_refused_before_ha(
    house: AdminClient, ha: MockHA, change: dict[str, Any], detail: str
) -> None:
    response = house.post("/api/ha/calendar/event", json={**NEW_TIMED, **change})
    assert response.status_code == 422
    assert detail in response.json()["detail"]
    assert not [c for c in ha.service_calls if c.service == "create_event"]


def test_a_change_is_the_update_command_for_that_occurrence(house: AdminClient, ha: MockHA) -> None:
    body = {
        **NEW_TIMED, "summary": "Swimming (pool B)", "uid": "evt-2",
        "recurrence_id": "20260728T090000Z", "description": "",
    }
    response = house.post("/api/ha/calendar/event/update", json=body)
    assert response.status_code == 200, response.text
    sent = next(m for m in ha.commands_received if m.get("type") == "calendar/event/update")
    assert sent["entity_id"] == "calendar.family"
    assert sent["uid"] == "evt-2"
    assert sent["recurrence_id"] == "20260728T090000Z"
    # "This event only": the range is HA's default, never sent.
    assert "recurrence_range" not in sent
    # An update replaces the event: a cleared description goes as empty.
    assert sent["event"] == {
        "summary": "Swimming (pool B)",
        "dtstart": "2026-07-29T14:30:00-07:00",
        "dtend": "2026-07-29T15:15:00-07:00",
        "description": "",
        "location": "Main Street",
    }


def test_a_delete_is_the_delete_command(house: AdminClient, ha: MockHA) -> None:
    response = house.post(
        "/api/ha/calendar/event/delete", json={"entity_id": "calendar.family", "uid": "evt-1"}
    )
    assert response.status_code == 200, response.text
    sent = next(m for m in ha.commands_received if m.get("type") == "calendar/event/delete")
    assert {k: sent[k] for k in ("entity_id", "uid")} == {
        "entity_id": "calendar.family", "uid": "evt-1",
    }
    assert "recurrence_id" not in sent and "recurrence_range" not in sent


def test_a_repeating_event_is_the_create_command_with_its_rule(
    house: AdminClient, ha: MockHA
) -> None:
    response = house.post(
        "/api/ha/calendar/event", json={**NEW_TIMED, "rrule": "FREQ=WEEKLY;BYDAY=WE;COUNT=10"}
    )
    assert response.status_code == 200, response.text
    sent = next(m for m in ha.commands_received if m.get("type") == "calendar/event/create")
    assert sent["entity_id"] == "calendar.family"
    assert sent["event"]["rrule"] == "FREQ=WEEKLY;BYDAY=WE;COUNT=10"
    assert sent["event"]["dtstart"] == "2026-07-29T14:30:00-07:00"
    # Not the service as well: one event, once.
    assert not [c for c in ha.service_calls if c.service == "create_event"]


def test_a_rule_no_sheet_makes_never_reaches_ha(house: AdminClient, ha: MockHA) -> None:
    response = house.post("/api/ha/calendar/event", json={**NEW_TIMED, "rrule": "FREQ=MINUTELY"})
    assert response.status_code == 422
    assert not [m for m in ha.commands_received if m.get("type") == "calendar/event/create"]


def test_this_and_following_is_the_update_with_its_range(house: AdminClient, ha: MockHA) -> None:
    body = {
        **NEW_TIMED, "uid": "evt-2", "recurrence_id": "20260728T090000Z",
        "recurrence_range": "THISANDFUTURE", "rrule": "FREQ=WEEKLY;BYDAY=TU,TH",
    }
    response = house.post("/api/ha/calendar/event/update", json=body)
    assert response.status_code == 200, response.text
    sent = next(m for m in ha.commands_received if m.get("type") == "calendar/event/update")
    assert sent["recurrence_range"] == "THISANDFUTURE"
    assert sent["event"]["rrule"] == "FREQ=WEEKLY;BYDAY=TU,TH"


def test_a_whole_series_and_its_rest_are_deleted_as_asked(house: AdminClient, ha: MockHA) -> None:
    every = house.post("/api/ha/calendar/event/delete",
                       json={"entity_id": "calendar.family", "uid": "evt-2"})
    rest = house.post("/api/ha/calendar/event/delete", json={
        "entity_id": "calendar.family", "uid": "evt-2",
        "recurrence_id": "20260728T090000Z", "recurrence_range": "THISANDFUTURE",
    })
    assert every.status_code == 200 and rest.status_code == 200, rest.text
    sent = [m for m in ha.commands_received if m.get("type") == "calendar/event/delete"]
    assert "recurrence_id" not in sent[0]
    assert sent[1]["recurrence_range"] == "THISANDFUTURE"


def test_a_range_without_an_occurrence_is_refused(house: AdminClient, ha: MockHA) -> None:
    response = house.post("/api/ha/calendar/event/delete", json={
        "entity_id": "calendar.family", "uid": "evt-1", "recurrence_range": "THISANDFUTURE",
    })
    assert response.status_code == 422


def test_has_refusal_is_a_502_with_its_words(house: AdminClient) -> None:
    response = house.post(
        "/api/ha/calendar/event/delete", json={"entity_id": "calendar.family", "uid": "nope"}
    )
    assert response.status_code == 502
    assert "Unable to find event" in response.json()["detail"]


# --- feature gating ----------------------------------------------------------


def test_a_read_only_calendar_takes_nothing(house: AdminClient, ha: MockHA, app) -> None:
    _features(ha, app, 0)
    created = house.post("/api/ha/calendar/event", json=NEW_TIMED)
    deleted = house.post(
        "/api/ha/calendar/event/delete", json={"entity_id": "calendar.family", "uid": "evt-1"}
    )
    assert (created.status_code, deleted.status_code) == (422, 422)
    assert "does not take new events" in created.json()["detail"]
    assert not [c for c in ha.service_calls if c.service == "create_event"]
    assert not [m for m in ha.commands_received if m.get("type", "").startswith("calendar/")]


def test_each_verb_follows_its_own_bit(house: AdminClient, ha: MockHA, app) -> None:
    _features(ha, app, 1)  # create only
    assert house.post("/api/ha/calendar/event", json=NEW_TIMED).status_code == 200
    update = {**NEW_TIMED, "uid": "evt-1"}
    assert house.post("/api/ha/calendar/event/update", json=update).status_code == 422


def test_the_read_says_what_may_be_done_and_carries_uids(
    house: AdminClient, ha: MockHA, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`get_events` gives no uid; an editable calendar is read through HA's
    REST calendar instead, whose events carry them."""
    seen: list[str] = []

    async def rest(_ctx, entity_id, _start, _end):
        seen.append(entity_id)
        return [{**SINGLE, "start": SINGLE["start"], "description": ""}]

    monkeypatch.setattr(ha_data, "_rest_events", rest)
    _features(ha, app, 1 | 4)
    body = house.get(
        "/api/ha/calendar",
        params={"entity_ids": "calendar.family", "editable": "true",
                "start": "2026-07-27T00:00:00+00:00", "end": "2026-08-03T00:00:00+00:00"},
    ).json()
    assert body["editable"] == {"calendar.family": ["create", "update"]}
    assert seen == ["calendar.family"]
    assert [e["uid"] for e in body["events"]] == ["evt-1"]

    # Without `editable` the read is what it always was.
    plain = house.get("/api/ha/calendar", params={"entity_ids": "calendar.family"}).json()
    assert "editable" not in plain


def test_a_create_only_calendar_is_not_read_twice(
    house: AdminClient, ha: MockHA, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def rest(*_args):
        raise AssertionError("no uid is needed to add an event")

    monkeypatch.setattr(ha_data, "_rest_events", rest)
    _features(ha, app, 1)
    body = house.get(
        "/api/ha/calendar", params={"entity_ids": "calendar.family", "editable": "1"}
    ).json()
    assert body["editable"] == {"calendar.family": ["create"]}


# --- authorization -----------------------------------------------------------


def test_a_wall_may_not_edit_by_default(house: AdminClient, ha: MockHA) -> None:
    """A board names the calendar but has not said walls may change it."""
    _board(house, "kitchen", calendars=["calendar.family"], edits=False)
    headers = _panel(house, "kitchen")
    with without_session(house) as panel:
        _as_panel(panel)
        response = panel.post("/api/ha/calendar/event", json=NEW_TIMED, headers=headers)
        read = panel.get(
            "/api/ha/calendar", params={"entity_ids": "calendar.family", "editable": "1"},
            headers=headers,
        )
    assert response.status_code == 403, response.text
    assert read.json()["editable"] == {}
    assert not [c for c in ha.service_calls if c.service == "create_event"]


def test_a_wall_edits_the_calendars_its_board_allows(house: AdminClient, ha: MockHA) -> None:
    _board(house, "kitchen", calendars=["calendar.family"], edits=True)
    headers = _panel(house, "kitchen")
    with without_session(house) as panel:
        _as_panel(panel)
        created = panel.post("/api/ha/calendar/event", json=NEW_TIMED, headers=headers)
        deleted = panel.post(
            "/api/ha/calendar/event/delete",
            json={"entity_id": "calendar.family", "uid": "evt-1"}, headers=headers,
        )
    assert (created.status_code, deleted.status_code) == (200, 200), created.text
    # The audit and the limiter know it was the wall.
    assert any(c.service == "create_event" for c in ha.service_calls)


@pytest.mark.adversarial
def test_a_wall_cannot_reach_a_calendar_its_board_does_not_name(
    house: AdminClient, ha: MockHA
) -> None:
    """Every calendar is in a wall's chrome (the resting screen reads them);
    that is for showing, not for writing."""
    _board(house, "hall", calendars=[], edits=True)
    headers = _panel(house, "hall")
    with without_session(house) as panel:
        _as_panel(panel)
        response = panel.post(
            "/api/ha/calendar/event/delete",
            json={"entity_id": "calendar.family", "uid": "evt-1"}, headers=headers,
        )
    assert response.status_code == 403
    assert not [m for m in ha.commands_received if m.get("type") == "calendar/event/delete"]


def test_a_calendar_on_the_resting_screen_counts_as_on_the_board(
    house: AdminClient,
) -> None:
    record = window_board(
        "den", tiles=lights("light.kitchen_main"), calendar_edits=True,
        ambient={"people": [], "calendars": ["calendar.family"], "alerts": True, "alert_rules": []},
    )
    assert house.put("/api/dashboards/den", json=record).status_code in (200, 201)
    assert house.post("/api/dashboards/den/publish").status_code == 200
    headers = _panel(house, "den")
    with without_session(house) as panel:
        _as_panel(panel)
        response = panel.post("/api/ha/calendar/event", json=NEW_TIMED, headers=headers)
    assert response.status_code == 200, response.text


def test_signing_in_is_required(house: AdminClient) -> None:
    with without_session(house) as anon:
        _as_panel(anon)
        response = anon.post(
            "/api/ha/calendar/event", json=NEW_TIMED, headers={CSRF_HEADER_NAME: "panel-csrf"}
        )
    assert response.status_code == 401
