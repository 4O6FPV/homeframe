"""The websocket contract, against a real Home Assistant.

The rest of the suite talks to the mock Home Assistant (tests/doubles/mock_ha.py).
This file holds the mock to account: it sends the backend's own commands,
through the backend's own client, to a running Home Assistant, and checks that
every key the mock answers with is in the real answer, with the same kind of
value. A red here is Home Assistant changing something Homeframe reads, or the
mock drifting from Home Assistant; either way the mock-based tests no longer
prove what they claim.

Skipped unless HOMEFRAME_LIVE_HA_URL and HOMEFRAME_LIVE_HA_TOKEN are set. The
nightly run (scripts/ha-nightly.sh, docs/CI.md "Home Assistant beta and dev")
starts Home Assistant's beta and dev images with tools/ci/ha-live-config, onboards
them and sets both. The address is loopback, so the conftest's guard lets it through.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from homeframe.ha.client import HAClient, check_connection
from homeframe.ha.errors import HACommandError
from tests.doubles.mock_ha import VALID_TOKEN, MockHA
from tests.doubles.mock_house import build_house_state

URL = os.environ.get("HOMEFRAME_LIVE_HA_URL", "")
TOKEN = os.environ.get("HOMEFRAME_LIVE_HA_TOKEN", "")
VERSION = os.environ.get("HOMEFRAME_LIVE_HA_VERSION", "")

pytestmark = pytest.mark.skipif(
    not (URL and TOKEN), reason="no live Home Assistant (HOMEFRAME_LIVE_HA_URL, _TOKEN)"
)

SWITCH = "input_boolean.ci_switch"        # tools/ci/ha-live-config/configuration.yaml
SENSOR = "sensor.ci_temperature"


# --- shapes -------------------------------------------------------------------


def kind(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    return type(value).__name__


# Keys the mock house carries that Home Assistant's answer does not, on purpose.
# Each is a known difference the backend already copes with; a new one is red.
MOCK_ONLY = {
    # The entity registry's list has no device class, unit or icon: Home
    # Assistant keeps them on the entity's state, and homeframe/ha/registry.py
    # fills them in from get_states. The mock's entries carry them for the
    # tests that build a house by hand.
    "config/entity_registry/list": {".device_class", ".original_device_class",
                                    ".unit_of_measurement", ".original_icon"},
}


def gaps(mock: Any, real: Any, path: str = "", depth: int = 3) -> list[str]:
    """Where `real` lacks what `mock` has: a missing key, or another kind of
    value. A null on either side is no gap (an entity with no area, an unset
    icon). Lists compare their first items; a list the mock leaves empty, or
    dict values below `depth`, are not looked into."""
    if mock is None or real is None:
        return []
    if kind(mock) != kind(real):
        return [f"{path or '.'}: the mock has {kind(mock)}, Home Assistant {kind(real)}"]
    if depth <= 0:
        return []
    if isinstance(mock, dict):
        out = []
        for key, value in mock.items():
            if key not in real:
                out.append(f"{path}.{key}: missing in Home Assistant's answer")
            else:
                out += gaps(value, real[key], f"{path}.{key}", depth - 1)
        return out
    if isinstance(mock, list) and mock and real:
        return gaps(mock[0], real[0], f"{path}[]", depth - 1)
    return []


def assert_same_shape(command: str, mock: Any, real: Any, depth: int = 3) -> None:
    allowed = MOCK_ONLY.get(command, set())
    found = [g for g in gaps(mock, real, depth=depth) if g.split(":", 1)[0] not in allowed]
    assert not found, f"{command}: " + "; ".join(found)


# --- the two servers ------------------------------------------------------------


async def connect(url: str, token: str) -> HAClient:
    client = HAClient(initial_backoff=0.05, max_backoff=0.5)
    client.configure(url, token)
    await client.start()
    assert await client.wait_connected(timeout=20), f"could not connect to {url}"
    return client


@pytest.fixture
async def real() -> AsyncIterator[HAClient]:
    client = await connect(URL, TOKEN)
    try:
        yield client
    finally:
        await client.stop()


@pytest.fixture
async def mock_server() -> AsyncIterator[MockHA]:
    async with MockHA(state=build_house_state()) as server:
        yield server


@pytest.fixture
async def mock(mock_server: MockHA) -> AsyncIterator[HAClient]:
    client = await connect(mock_server.http_url, VALID_TOKEN)
    try:
        yield client
    finally:
        await client.stop()


async def both(real: HAClient, mock: HAClient, command: str, **payload: Any) -> tuple[Any, Any]:
    return (await mock.send_command(command, **payload),
            await real.send_command(command, **payload))


class Events:
    """A subscription's frames, waited for one at a time."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()

    def __call__(self, event: dict[str, Any]) -> None:
        self.queue.put_nowait(event)

    async def next(self, where: str, timeout: float = 15) -> dict[str, Any]:
        try:
            return await asyncio.wait_for(self.queue.get(), timeout=timeout)
        except TimeoutError:
            pytest.fail(f"no {where} within {timeout} s")


async def toggle(client: HAClient) -> Any:
    return await client.send_command(
        "call_service", domain="input_boolean", service="toggle", target={"entity_id": SWITCH})


# --- connect and sign in ----------------------------------------------------------


async def test_connects_and_names_its_version(real: HAClient) -> None:
    assert real.info().ha_version
    if VERSION:
        assert real.info().ha_version == VERSION
    checked = await check_connection(URL, TOKEN, summary=True)
    assert checked["ok"], checked
    assert checked["ha_version"] == real.info().ha_version


async def test_a_wrong_token_is_refused_as_the_mock_refuses_it() -> None:
    checked = await check_connection(URL, "not-a-token")
    assert not checked["ok"]
    assert checked["reason"] == "auth", checked


async def test_current_user(real: HAClient, mock: HAClient) -> None:
    m, r = await both(real, mock, "auth/current_user")
    assert_same_shape("auth/current_user", m, r)
    assert r["is_admin"] is True


# --- what the house is ------------------------------------------------------------


async def test_states(real: HAClient, mock: HAClient) -> None:
    m, r = await both(real, mock, "get_states")
    by_id = {s["entity_id"]: s for s in r}
    assert SWITCH in by_id and SENSOR in by_id, sorted(by_id)
    # The state object's own keys; attributes differ by entity, so one level.
    assert_same_shape("get_states", m[0], by_id[SWITCH], depth=1)
    assert by_id[SENSOR]["attributes"]["unit_of_measurement"] == "°F"


async def test_config(real: HAClient, mock: HAClient) -> None:
    m, r = await both(real, mock, "get_config")
    assert_same_shape("get_config", m, r)


async def test_services(real: HAClient, mock: HAClient) -> None:
    r = await real.send_command("get_services")
    assert "toggle" in r["input_boolean"]
    assert isinstance(r["input_boolean"]["toggle"], dict)


async def test_registries(real: HAClient, mock: HAClient) -> None:
    # A fresh Home Assistant may have no area yet: make one and put the switch in it.
    areas = await real.send_command("config/area_registry/list")
    if not areas:
        await real.send_command("config/area_registry/create", name="CI room")
        areas = await real.send_command("config/area_registry/list")
    await real.send_command(
        "config/entity_registry/update", entity_id=SWITCH, area_id=areas[0]["area_id"])
    for command in ("config/entity_registry/list", "config/area_registry/list",
                    "config/device_registry/list"):
        m, r = await both(real, mock, command)
        if not r and command == "config/device_registry/list":
            continue  # a YAML-only instance can have no device at all
        assert r, f"{command}: empty"
        assert_same_shape(command, m[0], r[0], depth=1)
    entities = {e["entity_id"]: e for e in await real.send_command("config/entity_registry/list")}
    assert entities[SWITCH]["area_id"] == areas[0]["area_id"]


# --- what changes --------------------------------------------------------------------


async def test_state_changed_events_and_call_service(
    real: HAClient, mock: HAClient, mock_server: MockHA
) -> None:
    mock_events = Events()
    await mock.subscribe(mock_events, event_type="state_changed")
    await mock_server.set_state(SWITCH, "on")
    mock_event = await mock_events.next("the mock's state_changed")

    events = Events()
    await real.subscribe(events, event_type="state_changed")
    result = await toggle(real)
    assert "context" in result, result
    while True:
        event = await events.next("state_changed for the switch")
        if event.get("data", {}).get("entity_id") == SWITCH:
            break
    assert_same_shape("subscribe_events state_changed", mock_event, event)
    assert event["data"]["new_state"]["state"] in ("on", "off")


async def test_subscribe_entities_initial_and_change(real: HAClient) -> None:
    frames = Events()
    await real.subscribe(frames, "subscribe_entities", entity_ids=[SWITCH, SENSOR])
    first = await frames.next("the initial subscribe_entities frame")
    assert set(first["a"]) == {SWITCH, SENSOR}, first
    assert {"s", "a"} <= set(first["a"][SWITCH]), first["a"][SWITCH]
    before = first["a"][SWITCH]["s"]
    await toggle(real)
    while True:
        frame = await frames.next("a subscribe_entities change frame")
        if SWITCH in frame.get("c", {}):
            break
    change = frame["c"][SWITCH]["+"]
    assert change["s"] in ("on", "off") and change["s"] != before, frame


async def test_subscribe_entities_refuses_an_invalid_id(real: HAClient) -> None:
    # The mock's strict_entity_ids mode says real Home Assistant answers
    # invalid_format and registers nothing (homeframe/ha/entity_ids.py).
    with pytest.raises(HACommandError) as refused:
        await real.subscribe(Events(), "subscribe_entities", entity_ids=["not an entity"])
    assert refused.value.code == "invalid_format"


async def test_render_template(real: HAClient) -> None:
    frames = Events()
    await real.subscribe(frames, "render_template",
                         template="{{ states('" + SENSOR + "') }}")
    frame = await frames.next("a template_result")
    assert frame["result"] in ("70", 70), frame
    assert "listeners" in frame, frame


async def test_render_template_error(real: HAClient) -> None:
    """A template that fails to render is an error, as the mock's
    template_error models it: either the command's own error or an event
    carrying `error`."""
    frames = Events()
    try:
        await real.subscribe(frames, "render_template", template="{{ 1 / }}",
                             report_errors=True)
    except HACommandError:
        return
    frame = await frames.next("a template error")
    assert "error" in frame, frame


# --- the recorder -----------------------------------------------------------------------


def window() -> tuple[str, str]:
    now = datetime.now(UTC)
    return (now - timedelta(hours=1)).isoformat(), (now + timedelta(minutes=1)).isoformat()


def a_mock_light(server: MockHA) -> str:
    return next(e for e in server.state.states if e.startswith("light."))


async def test_history_minimal_response(
    real: HAClient, mock: HAClient, mock_server: MockHA
) -> None:
    await toggle(real)
    light = a_mock_light(mock_server)
    r: dict = {}
    for _ in range(15):  # the recorder commits on its own schedule
        await asyncio.sleep(1)
        start, end = window()
        payload = dict(start_time=start, end_time=end, minimal_response=True,
                       no_attributes=True, significant_changes_only=False)
        r = await real.send_command("history/history_during_period", entity_ids=[SWITCH], **payload)
        if len(r.get(SWITCH, [])) >= 2:
            break
    m = await mock.send_command("history/history_during_period", entity_ids=[light], **payload)
    assert len(r.get(SWITCH, [])) >= 2, r
    # The first point is the full state; the later ones the minimal {s, lu}.
    assert_same_shape("history/history_during_period", m[light][-1], r[SWITCH][-1], depth=1)


async def test_logbook(real: HAClient, mock: HAClient, mock_server: MockHA) -> None:
    await toggle(real)
    light = a_mock_light(mock_server)
    entries: list = []
    for _ in range(15):
        await asyncio.sleep(1)
        start, end = window()
        r = await real.send_command("logbook/get_events", start_time=start, end_time=end,
                                    entity_ids=[SWITCH])
        entries = [e for e in r if "state" in e]
        if entries:
            break
    m = await mock.send_command("logbook/get_events", start_time=start, end_time=end,
                                entity_ids=[light])
    assert entries, f"logbook/get_events: no state entry for a switch toggled just now: {r}"
    assert_same_shape("logbook/get_events", m[0], entries[-1], depth=1)


async def test_statistics_answer_is_keyed_by_id(real: HAClient) -> None:
    # A fresh instance has compiled no statistics yet: the answer is an empty
    # object, which is the case the widgets fall back to history on.
    start, end = window()
    r = await real.send_command("recorder/statistics_during_period", start_time=start,
                                end_time=end, statistic_ids=[SENSOR], period="hour",
                                types=["mean", "min", "max"])
    assert isinstance(r, dict), r


async def test_energy_unconfigured_is_an_error(real: HAClient) -> None:
    # The mock answers a house without energy preferences with an error
    # ("matching real HA"), which the energy card's honest empty state needs.
    with pytest.raises(HACommandError):
        await real.send_command("energy/get_prefs")


async def test_unknown_command(real: HAClient, mock: HAClient) -> None:
    for client in (mock, real):
        with pytest.raises(HACommandError) as refused:
            await client.send_command("homeframe/no_such_command")
        assert refused.value.code == "unknown_command"
