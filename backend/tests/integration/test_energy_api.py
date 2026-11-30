"""The energy summary endpoint behind the energy widget, #117.

The contract under test is honesty: consumption and cost are reported only
where HA's own energy configuration makes them derivable, and every other
state is a named answer (`configured: false`, `cost: null`) rather than an
invented number or a 500.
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


def grid_prefs(**flow_overrides) -> dict:
    flow = {
        "stat_energy_from": "sensor.grid_energy",
        "stat_cost": "sensor.grid_cost",
        "entity_energy_price": None,
        "number_energy_price": None,
        **flow_overrides,
    }
    return {
        "energy_sources": [
            {"type": "grid", "flow_from": [flow], "flow_to": []},
            {"type": "solar", "stat_energy_from": "sensor.solar_energy"},
        ],
        "device_consumption": [],
    }


# The mock's statistics rows carry change 2.0 + 4.0 + 7.0 per statistic id.
MOCK_TOTAL = 13.0


def test_summary_reports_consumption_cost_and_solar(
    connected: AdminClient, ha: MockHA
) -> None:
    ha.energy_prefs = grid_prefs()
    ha.statistics |= {"sensor.grid_energy", "sensor.grid_cost", "sensor.solar_energy"}

    body = connected.get("/api/ha/energy/summary").json()

    assert body["configured"] is True
    assert body["consumption"]["today"] == MOCK_TOTAL
    assert body["consumption"]["week"] == MOCK_TOTAL
    assert body["consumption"]["unit"] == "kWh"
    assert body["cost"]["today"] == MOCK_TOTAL
    assert body["cost"]["source"] == "cost_sensors"
    assert body["cost"]["currency"] == "USD"
    assert body["solar"]["week"] == MOCK_TOTAL
    # The shape of the day: one bar per hourly row, values from `change`.
    assert [row["value"] for row in body["today_hours"]] == [2.0, 4.0, 7.0]
    assert all("start" in row for row in body["today_hours"])


def test_a_house_without_an_energy_dashboard_is_a_named_state(
    connected: AdminClient,
) -> None:
    # `energy/get_prefs` errors on a house that never set energy up — the
    # *common* case, and the card's empty state, not a fault.
    body = connected.get("/api/ha/energy/summary").json()
    assert body["configured"] is False
    assert body["reason"]


def test_prefs_with_no_grid_sources_are_unconfigured(
    connected: AdminClient, ha: MockHA
) -> None:
    ha.energy_prefs = {"energy_sources": [], "device_consumption": []}
    body = connected.get("/api/ha/energy/summary").json()
    assert body["configured"] is False


def test_cost_from_a_static_price(connected: AdminClient, ha: MockHA) -> None:
    ha.energy_prefs = grid_prefs(stat_cost=None, number_energy_price=0.5)
    ha.statistics |= {"sensor.grid_energy", "sensor.solar_energy"}

    body = connected.get("/api/ha/energy/summary").json()

    assert body["cost"]["today"] == round(MOCK_TOTAL * 0.5, 2)
    assert body["cost"]["source"] == "static_price"


def test_an_entity_tracked_price_without_cost_sensors_yields_no_cost(
    connected: AdminClient, ha: MockHA
) -> None:
    # The state store only streams entities panels are showing, so a live read
    # of the price entity would usually be absent and sometimes stale — and a
    # stale price times real consumption is a confident wrong number. Real HA
    # materialises `stat_cost` for priced flows, so this config is a corner.
    ha.energy_prefs = grid_prefs(
        stat_cost=None, entity_energy_price="sensor.bedroom_temperature"
    )
    ha.statistics |= {"sensor.grid_energy", "sensor.solar_energy"}

    body = connected.get("/api/ha/energy/summary").json()

    assert body["configured"] is True
    assert body["cost"] is None


def test_no_price_data_means_no_cost_not_a_guess(
    connected: AdminClient, ha: MockHA
) -> None:
    """The cost view's whole contract: absent, never estimated."""
    ha.energy_prefs = grid_prefs(stat_cost=None)
    ha.statistics |= {"sensor.grid_energy", "sensor.solar_energy"}

    body = connected.get("/api/ha/energy/summary").json()

    assert body["configured"] is True
    assert body["consumption"]["today"] == MOCK_TOTAL
    assert body["cost"] is None


def test_consumption_with_no_recorded_rows_is_null_not_zero(
    connected: AdminClient, ha: MockHA
) -> None:
    # Configured but the recorder has nothing (statistics set stays empty):
    # "0 kWh" would claim a measurement that was never made.
    ha.energy_prefs = grid_prefs()

    body = connected.get("/api/ha/energy/summary").json()

    assert body["configured"] is True
    assert body["consumption"]["today"] is None
    assert body["cost"] is None
    assert body["today_hours"] == []


@pytest.mark.adversarial
def test_malformed_stat_ids_from_prefs_are_never_forwarded(
    connected: AdminClient, ha: MockHA
) -> None:
    # Prefs come from HA, but they are still config somebody typed. An id that
    # is neither an entity id nor an external statistic id must not be echoed
    # into a recorder query.
    ha.energy_prefs = {
        "energy_sources": [
            {
                "type": "grid",
                "flow_from": [
                    {"stat_energy_from": "sensor.grid_energy", "stat_cost": None},
                    {"stat_energy_from": "sensor.x; DROP TABLE", "stat_cost": None},
                    {"stat_energy_from": {"nested": "object"}, "stat_cost": None},
                ],
                "flow_to": [],
            }
        ]
    }
    ha.statistics.add("sensor.grid_energy")

    body = connected.get("/api/ha/energy/summary").json()
    assert body["configured"] is True

    queried: set[str] = set()
    for message in ha.commands_received:
        if message.get("type") == "recorder/statistics_during_period":
            queried.update(message.get("statistic_ids") or [])
    assert "sensor.x; DROP TABLE" not in queried
    assert "sensor.grid_energy" in queried


@pytest.mark.adversarial
def test_energy_summary_requires_authentication(app) -> None:
    with TestClient(app) as anon:
        assert anon.get("/api/ha/energy/summary").status_code == 401


@pytest.mark.adversarial
def test_energy_summary_degrades_when_ha_disconnected(
    admin_client: AdminClient,
) -> None:
    assert admin_client.get("/api/ha/energy/summary").status_code == 503


@pytest.mark.adversarial
def test_statistics_failure_after_prefs_is_not_a_500(
    connected: AdminClient, ha: MockHA
) -> None:
    ha.energy_prefs = grid_prefs()
    ha.fail_command_types = {"recorder/statistics_during_period"}
    response = connected.get("/api/ha/energy/summary")
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is True
    assert body["consumption"] is None
    assert body["cost"] is None
    ha.fail_command_types = set()
