"""Publishing validates first, and starts a watch when there is something to roll back to."""

from __future__ import annotations

import time

import pytest

from tests.conftest import AdminClient
from tests.doubles.boards import lights, window_board
from tests.doubles.mock_ha import MockHA, threaded_mock_ha
from tests.integration.test_panel_ws import connect_ha


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def board(entity_id: str | None = None) -> dict:
    return window_board("guarded", tiles=lights(entity_id) if entity_id else [])


def test_a_board_with_errors_is_refused_at_publish_unless_forced(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """A board naming an entity Home Assistant does not have used to publish
    and then render a dead tile on the wall."""
    connect_ha(admin_client, ha)
    time.sleep(0.3)  # the registry sync lands just after connect
    saved = admin_client.put("/api/dashboards/guarded", json=board("light.no_such_lamp"))
    assert saved.status_code == 200, saved.text

    refused = admin_client.post("/api/dashboards/guarded/publish")
    assert refused.status_code == 422, refused.text
    codes = {issue["code"] for issue in refused.json()["detail"]["issues"]}
    assert "dead_entity" in codes

    forced = admin_client.post("/api/dashboards/guarded/publish?force=true")
    assert forced.status_code == 200


def test_a_clean_board_publishes_and_a_republish_is_watched(admin_client: AdminClient) -> None:
    assert admin_client.put("/api/dashboards/guarded", json=board()).status_code == 200
    first = admin_client.post("/api/dashboards/guarded/publish").json()
    assert first["ok"] is True
    assert first["watching"] is False, "nothing to roll back to on a first publish"

    assert admin_client.put("/api/dashboards/guarded", json=board()).status_code == 200
    second = admin_client.post("/api/dashboards/guarded/publish").json()
    assert second["watching"] is True
