"""Saving a setting that names something Home Assistant does not have is refused."""

from __future__ import annotations

import pytest


@pytest.fixture
def ha_has(app, monkeypatch):
    """Home Assistant connected, with these states and services."""
    have = {"get_states": [{"entity_id": "todo.groceries"}],
            "get_services": {"notify": {"mobile_app_alex": {}}}}
    ha = app.state.ctx.ha
    monkeypatch.setattr(type(ha), "is_connected", property(lambda self: True))

    async def send_command(command, **_):
        return have[command]

    monkeypatch.setattr(ha, "send_command", send_command)
    return have


ALERT = {"name": "Lock jammed", "entity_ids": ["lock.front"], "states": ["jammed"],
         "notify": True}


def test_an_alert_to_a_phone_that_is_gone_is_refused(admin_client, ha_has):
    bad = admin_client.put("/api/alerts/jam", json={**ALERT, "notify_service": "notify.gone"})
    assert bad.status_code == 422 and "Home Assistant has no notify.gone" in bad.text
    good = admin_client.put("/api/alerts/jam",
                            json={**ALERT, "notify_service": "notify.mobile_app_alex"})
    assert good.status_code == 200


def test_a_shopping_list_home_assistant_does_not_have_is_refused(admin_client, ha_has):
    bad = admin_client.put("/api/mealie/meal-settings",
                           json={"target": "home_assistant", "entity": "todo.shopping_list"})
    assert bad.status_code == 422 and "todo.shopping_list" in bad.text
    good = admin_client.put("/api/mealie/meal-settings",
                            json={"target": "home_assistant", "entity": "todo.groceries"})
    assert good.status_code == 200
