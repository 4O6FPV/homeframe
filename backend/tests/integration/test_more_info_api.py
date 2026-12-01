"""History / logbook / state endpoints backing more-info — FR-W-4.

A shallow more-info dialog is one of only two things that would
make this feel worse than Lovelace. These are the data behind its depth.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.conftest import AdminClient
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA) -> AdminClient:
    response = admin_client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
    )
    assert response.status_code == 200
    return admin_client


def test_history_returns_points(connected: AdminClient) -> None:
    body = connected.get(
        "/api/ha/history", params={"entity_id": "light.kitchen_main", "hours": 24}
    ).json()
    assert body["entity_id"] == "light.kitchen_main"
    assert len(body["history"]) == 3
    assert body["history"][0]["s"] == "off"


def test_logbook_returns_entries(connected: AdminClient) -> None:
    body = connected.get(
        "/api/ha/logbook", params={"entity_id": "light.kitchen_main"}
    ).json()
    assert body["entries"][0]["entity_id"] == "light.kitchen_main"
    assert body["entries"][0]["name"] == "Kitchen Main"


def test_state_merges_registry_metadata(connected: AdminClient) -> None:
    """The dialog shows the area/device a Lovelace dialog links to."""
    body = connected.get("/api/ha/state", params={"entity_id": "light.kitchen_main"}).json()
    assert body["registry"]["name"] == "Kitchen Main"
    assert body["registry"]["area_name"] == "Kitchen"
    assert body["registry"]["device_name"] == "Kitchen Light Controller"


def test_unknown_entity_404s(connected: AdminClient) -> None:
    response = connected.get("/api/ha/state", params={"entity_id": "light.nope"})
    assert response.status_code == 404


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "bad", ["../etc/passwd", "no-dot", "UPPER.Case", "light.x; DROP", ""]
)
def test_malformed_entity_ids_rejected(connected: AdminClient, bad: str) -> None:
    for path in ("/api/ha/history", "/api/ha/logbook", "/api/ha/state"):
        response = connected.get(path, params={"entity_id": bad})
        assert response.status_code == 422, f"{path} accepted {bad!r}"


@pytest.mark.adversarial
def test_history_window_is_capped(connected: AdminClient) -> None:
    """An unbounded window would have HA serialize a month of readings to a Pi."""
    response = connected.get(
        "/api/ha/history", params={"entity_id": "light.kitchen_main", "hours": 100000}
    )
    assert response.status_code == 422


@pytest.mark.adversarial
def test_more_info_requires_authentication(app) -> None:
    with TestClient(app) as anon:
        for path in ("/api/ha/history", "/api/ha/logbook", "/api/ha/state"):
            response = anon.get(path, params={"entity_id": "light.kitchen_main"})
            assert response.status_code == 401


@pytest.mark.adversarial
def test_history_degrades_when_ha_disconnected(admin_client: AdminClient) -> None:
    """No recorder / no HA must be a clear state, not a 500."""
    response = admin_client.get(
        "/api/ha/history", params={"entity_id": "light.kitchen_main"}
    )
    assert response.status_code == 503


@pytest.mark.adversarial
def test_missing_recorder_returns_empty_not_error(connected: AdminClient, ha: MockHA) -> None:
    ha.fail_command_types = {"history/history_during_period"}
    body = connected.get(
        "/api/ha/history", params={"entity_id": "light.kitchen_main"}
    ).json()
    assert body["history"] == []
    assert "error" in body
    ha.fail_command_types = set()


# --- server-side downsampling (#117) ----------------------------------------
#
# The recorder answers with every state change; a chatty power sensor is tens
# of thousands over a week. The panel side is a sparkline ~300px wide, so the
# reduction happens here and a Pi never parses the raw output.


def _chatty(count: int = 1000) -> list[dict]:
    return [
        {"s": str(round(20 + (index % 7) * 0.1, 1)), "lu": 1721000000.0 + index * 60}
        for index in range(count)
    ]


def test_history_is_downsampled_for_a_chatty_sensor(
    connected: AdminClient, ha: MockHA
) -> None:
    ha.history_series["sensor.bedroom_temperature"] = _chatty(1000)
    body = connected.get(
        "/api/ha/history", params={"entity_id": "sensor.bedroom_temperature"}
    ).json()
    assert body["downsampled"] is True
    assert 2 <= len(body["history"]) <= 96
    # The window's edges are kept exactly: a series that starts mid-morning
    # because its first point was sampled away reads as a recording gap.
    assert body["history"][0]["lu"] == 1721000000.0
    assert body["history"][-1]["lu"] == 1721000000.0 + 999 * 60


def test_downsampling_keeps_the_spike(connected: AdminClient, ha: MockHA) -> None:
    """Extremes survive: the spike is the reason the graph was worth a glance."""
    series = _chatty(1000)
    series[700] = {"s": "35.5", "lu": series[700]["lu"]}
    ha.history_series["sensor.bedroom_temperature"] = series
    body = connected.get(
        "/api/ha/history", params={"entity_id": "sensor.bedroom_temperature"}
    ).json()
    assert any(point["s"] == "35.5" for point in body["history"])


def test_a_short_series_passes_through_untouched(connected: AdminClient) -> None:
    body = connected.get(
        "/api/ha/history", params={"entity_id": "light.kitchen_main"}
    ).json()
    assert len(body["history"]) == 3
    assert body["downsampled"] is False


def test_the_point_budget_is_a_parameter(connected: AdminClient, ha: MockHA) -> None:
    ha.history_series["sensor.bedroom_temperature"] = _chatty(1000)
    body = connected.get(
        "/api/ha/history",
        params={"entity_id": "sensor.bedroom_temperature", "points": 10},
    ).json()
    assert len(body["history"]) <= 10


def test_a_state_timeline_collapses_duplicates_first(
    connected: AdminClient, ha: MockHA
) -> None:
    # 900 pushes of "on" then 100 of "off" is two bands, not a thousand points
    # — collapsing runs is lossless for a timeline, so no striding happens.
    ha.history_series["light.kitchen_main"] = [
        {"s": "on" if index < 900 else "off", "lu": 1721000000.0 + index * 60}
        for index in range(1000)
    ]
    body = connected.get(
        "/api/ha/history", params={"entity_id": "light.kitchen_main"}
    ).json()
    assert [point["s"] for point in body["history"]] == ["on", "off"]


@pytest.mark.adversarial
@pytest.mark.parametrize("bad", [0, 1, -5, 100000])
def test_a_nonsense_point_budget_is_refused(connected: AdminClient, bad: int) -> None:
    response = connected.get(
        "/api/ha/history",
        params={"entity_id": "sensor.bedroom_temperature", "points": bad},
    )
    assert response.status_code == 422


# --- long-term statistics (FR-W-14) -----------------------------------------


def test_statistics_returns_downsampled_rows(connected: AdminClient, ha: MockHA) -> None:
    """Distinct from history, and not a nicer version of it.

    The recorder keeps raw state for days and statistics for years, one row an
    hour. A week of a temperature sensor is tens of thousands of state rows and
    168 statistics rows — asking history for a week is asking a Pi to parse
    megabytes to draw a line 300px wide.
    """
    ha.statistics.add("sensor.bedroom_temperature")

    body = connected.get(
        "/api/ha/statistics",
        params={"entity_id": "sensor.bedroom_temperature", "hours": 24},
    ).json()

    assert body["entity_id"] == "sensor.bedroom_temperature"
    assert body["period"] == "hour"
    assert body["types"] == ["mean"]
    assert len(body["statistics"]) == 3
    assert body["statistics"][0]["mean"] == 20.0


def test_an_entity_with_no_statistics_is_empty_not_an_error(connected: AdminClient) -> None:
    # Only entities with a `state_class` get statistics, which is most of them
    # not — so this is the common case, and it has to leave the widget free to
    # fall back to history rather than showing an error box.
    response = connected.get(
        "/api/ha/statistics", params={"entity_id": "light.kitchen_main"}
    )
    assert response.status_code == 200
    assert response.json()["statistics"] == []


def test_energy_asks_for_sum_rather_than_mean(connected: AdminClient, ha: MockHA) -> None:
    """The mean of a meter reading is meaningless; the increase is the answer."""
    ha.statistics.add("sensor.bedroom_temperature")

    body = connected.get(
        "/api/ha/statistics",
        params={"entity_id": "sensor.bedroom_temperature", "types": "sum,mean"},
    ).json()

    assert body["types"] == ["sum", "mean"]
    assert body["statistics"][0]["sum"] == 100.0


def test_a_daily_period_is_accepted(connected: AdminClient, ha: MockHA) -> None:
    ha.statistics.add("sensor.bedroom_temperature")
    body = connected.get(
        "/api/ha/statistics",
        params={"entity_id": "sensor.bedroom_temperature", "period": "day", "hours": 168},
    ).json()
    assert body["period"] == "day"


@pytest.mark.adversarial
def test_an_unknown_period_is_refused(connected: AdminClient) -> None:
    response = connected.get(
        "/api/ha/statistics",
        params={"entity_id": "sensor.bedroom_temperature", "period": "fortnight"},
    )
    assert response.status_code == 422


@pytest.mark.adversarial
def test_unknown_statistic_types_are_refused(connected: AdminClient) -> None:
    # Forwarded straight to HA otherwise; the set is closed at the door.
    response = connected.get(
        "/api/ha/statistics",
        params={"entity_id": "sensor.bedroom_temperature", "types": "everything"},
    )
    assert response.status_code == 422


@pytest.mark.adversarial
def test_known_types_survive_an_unknown_one_beside_them(
    connected: AdminClient, ha: MockHA
) -> None:
    ha.statistics.add("sensor.bedroom_temperature")
    body = connected.get(
        "/api/ha/statistics",
        params={"entity_id": "sensor.bedroom_temperature", "types": "mean,nonsense"},
    ).json()
    assert body["types"] == ["mean"]


@pytest.mark.adversarial
def test_a_malformed_entity_id_is_refused(connected: AdminClient) -> None:
    response = connected.get("/api/ha/statistics", params={"entity_id": "no-domain"})
    assert response.status_code == 422


def test_statistics_degrade_when_ha_is_disconnected(admin_client: AdminClient) -> None:
    response = admin_client.get(
        "/api/ha/statistics", params={"entity_id": "sensor.bedroom_temperature"}
    )
    assert response.status_code == 503
