"""A TV's Home Assistant through the server: what it sees, what it may do."""

import asyncio
from types import SimpleNamespace

from homeframe.tv import ha_proxy


class FakeStates:
    def __init__(self, held):
        self.held, self.listeners, self.interest = held, [], set()

    async def acquire(self, ids):
        self.interest |= set(ids)

    async def release(self, ids):
        self.interest -= set(ids)

    def listen(self, fn):
        self.listeners.append(fn)
        return lambda: self.listeners.remove(fn)

    def get_many(self, ids):
        return {k: v for k, v in self.held.items() if k in ids}


class FakeServices:
    def __init__(self):
        self.calls = []

    async def call(self, domain, service, *, service_data=None, target=None, caller=""):
        self.calls.append((domain, service, service_data, caller))
        return SimpleNamespace(ok=True, error=None)


class FakeHA:
    async def send_command(self, kind, **kw):
        assert kw["return_response"] is True
        if kw["domain"] == "music_assistant":
            return {"response": {"items": ["a song"]}}
        return {"response": {"weather.home": {"forecast": [{"temperature": 51}]}}}


def run(coro):
    return asyncio.run(coro)


def test_the_tv_gets_its_entities_in_has_shape_then_only_its_own_changes():
    states = FakeStates(
        {"light.office": {"state": "on", "attributes": {"brightness": 9}, "last_changed": 1.0}}
    )
    ha_proxy.bind(SimpleNamespace(states=states, services=FakeServices(), ha=FakeHA()))
    sent = []

    async def send(m):
        sent.append(m)

    async def go():
        s = ha_proxy.TvHaSession("office", send)
        await s.subscribe(["light.office", "not an id"])
        assert states.interest == {"light.office"}
        for fn in states.listeners:
            fn(
                {
                    "light.office": {"state": "off", "attributes": {}, "last_changed": 2.0},
                    "light.kitchen": {"state": "on"},
                }
            )
        await asyncio.sleep(0)
        await s.close()
        assert states.interest == set() and states.listeners == []

    run(go())
    assert sent[0] == {
        "type": "ha_states",
        "a": {"light.office": {"s": "on", "a": {"brightness": 9}, "lc": 1.0}},
    }
    assert sent[1] == {"type": "ha_states", "a": {"light.office": {"s": "off", "a": {}, "lc": 2.0}}}
    assert len(sent) == 2, "another room's light is not this TV's business"


def test_a_tv_may_act_only_on_what_it_watches_and_run_only_its_own_scripts():
    services = FakeServices()
    ha_proxy.bind(SimpleNamespace(states=FakeStates({}), services=services, ha=FakeHA()))
    out = []

    async def send(m):
        out.append(m)

    async def go():
        s = ha_proxy.TvHaSession("office", send)
        await s.subscribe(["light.office"])
        await s.handle(
            {
                "type": "ha_call",
                "id": 1,
                "domain": "light",
                "service": "toggle",
                "service_data": {"entity_id": "light.office"},
            }
        )
        await s.handle(
            {
                "type": "ha_call",
                "id": 2,
                "domain": "lock",
                "service": "unlock",
                "service_data": {"entity_id": "lock.front_door"},
            }
        )
        await s.handle(
            {
                "type": "ha_call",
                "id": 3,
                "domain": "script",
                "service": "homeframe_search",
                "service_data": {"query": "x"},
            }
        )
        await s.handle({"type": "ha_call", "id": 4, "domain": "script", "service": "goodnight"})
        await s.handle({"type": "ha_call", "id": 5, "domain": "shell_command", "service": "x"})
        await s.handle(
            {"type": "ha_forecast", "id": 6, "entity_id": "weather.home", "kind": "hourly"}
        )
        await s.handle(
            {"type": "ha_call", "id": 7, "domain": "script", "service": "reminder_act_done"}
        )
        await s.handle(
            {
                "type": "ha_call",
                "id": 8,
                "domain": "homeassistant",
                "service": "toggle",
                "target": {"entity_id": "light.office"},
            }
        )
        await s.handle(
            {
                "type": "ha_call",
                "id": 9,
                "domain": "music_assistant",
                "service": "search",
                "service_data": {"name": "x"},
                "return_response": True,
            }
        )
        await s.handle(
            {
                "type": "ha_call",
                "id": 10,
                "domain": "music_assistant",
                "service": "play_media",
                "service_data": {"entity_id": "media_player.kitchen"},
            }
        )

    run(go())
    results = {m["id"]: m for m in out if m["type"] == "ha_result"}
    assert results[1]["ok"] and results[3]["ok"]
    assert not results[2]["ok"] and "not this TV's" in results[2]["error"]
    assert not results[4]["ok"] and not results[5]["ok"]
    assert results[7]["ok"] and results[8]["ok"] and not results[10]["ok"]
    assert results[9]["response"] == {"items": ["a song"]}
    assert [c[:2] for c in services.calls] == [
        ("light", "toggle"),
        ("script", "homeframe_search"),
        ("script", "reminder_act_done"),
        ("homeassistant", "toggle"),
    ]
    assert services.calls[0][3] == "tv:office"
    assert results[6]["forecast"] == [{"temperature": 51}]
