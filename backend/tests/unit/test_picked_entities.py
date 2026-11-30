"""What a setting names must exist in Home Assistant (ha/picked.py)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.ha import picked


class HA:
    def __init__(self, connected: bool = True, *, states=(), services=None, entries=None):
        self.is_connected = connected
        self._answers = {
            "get_states": [{"entity_id": e} for e in states],
            "get_services": services if services is not None else {},
            "config_entries/get": entries,
        }
        self.asked: list[str] = []

    async def send_command(self, command, **_):
        self.asked.append(command)
        return self._answers[command]


def ctx(ha, registry=("todo.groceries",)) -> SimpleNamespace:
    reg = SimpleNamespace(is_synced=True,
                          get_entity=lambda e: SimpleNamespace() if e in registry else None)
    return SimpleNamespace(ha=ha, registry=reg, states=SimpleNamespace(get=lambda e: None))


async def test_a_phone_action_home_assistant_does_not_have_is_named():
    c = ctx(HA(services={"notify": {"mobile_app_alex": {}}}))
    assert await picked.missing(c, ["notify.mobile_app_alex"]) == []
    assert await picked.missing(c, ["notify.mobile_app_gone"]) == ["notify.mobile_app_gone"]
    with pytest.raises(picked.Missing, match="Home Assistant has no notify.mobile_app_gone"):
        await picked.require(c, ["notify.mobile_app_gone"])


async def test_entities_come_from_the_registry_then_the_states_then_scripts():
    ha = HA(states=["input_boolean.yaml_guest"], services={"script": {"doorbell_say": {}}})
    c = ctx(ha)
    assert await picked.missing(c, ["todo.groceries"]) == []
    assert ha.asked == [], "the registry answered: Home Assistant is not asked"
    assert await picked.missing(c, ["input_boolean.yaml_guest", "script.doorbell_say"]) == []
    assert await picked.missing(c, ["todo.shopping_list"]) == ["todo.shopping_list"]


async def test_nothing_is_refused_when_home_assistant_cannot_be_asked():
    assert await picked.missing(ctx(HA(connected=False)), ["todo.nope"]) == []
    assert await picked.missing(ctx(HA(), registry=()), [None, ""]) == []


async def test_an_llm_vision_provider_is_one_of_its_entries():
    c = ctx(HA(entries=[{"entry_id": "abc123"}]))
    assert await picked.llm_vision_provider_missing(c, "abc123") is False
    assert await picked.llm_vision_provider_missing(c, "zzz") is True
    assert await picked.llm_vision_provider_missing(ctx(HA(connected=False)), "zzz") is False
