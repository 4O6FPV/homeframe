"""An install's old Homeframe scripts become its hooks once Home Assistant connects
(core/context.py adopt_hooks, ha/hooks.py adopt_legacy)."""

from __future__ import annotations

import time

import pytest

from tests.conftest import AdminClient
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def test_old_scripts_are_adopted_by_their_service_name_not_their_entity_id(
    admin_client: AdminClient, ha: MockHA
) -> None:
    # 2026-11-01: script.homeframe_action's entity was script.tv_homeframe_one_press_action
    # (its alias), so adopting from entity ids missed it and two others.
    ha.state.services = {"script": {"homeframe_action": {}, "homeframe_sleep": {}, "unrelated": {}}}
    ha.state.states["script.tv_homeframe_one_press_action"] = {
        "entity_id": "script.tv_homeframe_one_press_action", "state": "off", "attributes": {},
    }
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    scripts: dict = {}
    for _ in range(100):
        scripts = admin_client.get("/api/setup/ha-hooks").json()["scripts"]
        if scripts:
            break
        time.sleep(0.05)
    assert scripts.get("tv_action") == "script.homeframe_action"
    assert scripts.get("tv_sleep") == "script.homeframe_sleep"
    assert "tv_music_group" not in scripts
