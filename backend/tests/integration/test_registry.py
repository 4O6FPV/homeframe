"""Registry sync — FR-HA-5, FR-B-4 (picker search)."""

from __future__ import annotations

import asyncio
import time

import pytest

from homeframe.ha.client import HAClient
from homeframe.ha.registry import REGISTRY_EVENTS, Registry, build_snapshot
from tests.conftest import AdminClient
from tests.doubles.mock_ha import (
    DEFAULT_DEVICE_COUNT,
    DEFAULT_ENTITY_COUNT,
    LIVE_ENTITY_COUNT,
    VALID_TOKEN,
    MockHA,
    build_large_state,
    threaded_mock_ha,
)
from tests.doubles.recording_log import RecordingLog

# The coalescing delay, shortened so a resync test is not a second of sleep.
RESYNC_DELAY = 0.1


@pytest.fixture
def fast_resync(monkeypatch):
    monkeypatch.setattr("homeframe.ha.registry.REGISTRY_RESYNC_DELAY_SECONDS", RESYNC_DELAY)


@pytest.fixture
async def ha() -> MockHA:
    async with MockHA() as server:
        yield server


async def synced_registry(server: MockHA) -> tuple[HAClient, Registry]:
    client = HAClient(initial_backoff=0.01, max_backoff=0.05)
    client.configure(server.http_url, VALID_TOKEN)
    await client.start()
    assert await client.wait_connected(timeout=5)
    registry = Registry(client)
    await registry.start()
    return client, registry


# --- FR-HA-5: all three registries synced ---------------------------------


async def test_syncs_entity_device_and_area_registries(ha: MockHA) -> None:
    client, registry = await synced_registry(ha)
    try:
        snapshot = registry.snapshot
        assert snapshot.is_synced
        assert len(snapshot.entities) == DEFAULT_ENTITY_COUNT
        assert len(snapshot.devices) == DEFAULT_DEVICE_COUNT
        assert {a.area_id for a in registry.list_areas()} == {
            "kitchen",
            "bedroom",
            "garage",
        }
    finally:
        await client.stop()


async def test_entity_has_friendly_name_unit_and_device_class(ha: MockHA) -> None:
    """The picker needs all three (FR-HA-5)."""
    client, registry = await synced_registry(ha)
    try:
        temp = registry.get_entity("sensor.bedroom_temperature")
        assert temp.name == "Bedroom Temperature"
        assert temp.unit_of_measurement == "°F"
        assert temp.device_class == "temperature"
        assert temp.domain == "sensor"
    finally:
        await client.stop()


async def test_area_membership_resolved(ha: MockHA) -> None:
    client, registry = await synced_registry(ha)
    try:
        light = registry.get_entity("light.kitchen_main")
        assert light.area_id == "kitchen"
        assert light.area_name == "Kitchen"
    finally:
        await client.stop()


async def test_entity_inherits_area_from_its_device(ha: MockHA) -> None:
    """Most entities have no own area_id — it comes from the device.

    `sensor.bedroom_temperature` has area_id set on its registry entry in the
    fixture; this checks the *inheritance* path explicitly instead.
    """
    entities = [
        {
            "entity_id": "sensor.inherits",
            "device_id": "dev1",
            "area_id": None,
            "original_name": "Inherits",
        }
    ]
    devices = [{"id": "dev1", "name": "Some Device", "area_id": "kitchen"}]
    areas = [{"area_id": "kitchen", "name": "Kitchen"}]

    snapshot = build_snapshot(entities, devices, areas)
    entity = snapshot.entities["sensor.inherits"]
    assert entity.area_id == "kitchen"
    assert entity.area_name == "Kitchen"
    assert entity.device_name == "Some Device"


def test_entity_area_override_beats_device_area() -> None:
    entities = [
        {"entity_id": "sensor.x", "device_id": "dev1", "area_id": "bedroom",
         "original_name": "X"}
    ]
    devices = [{"id": "dev1", "name": "D", "area_id": "kitchen"}]
    areas = [{"area_id": "kitchen", "name": "Kitchen"}, {"area_id": "bedroom",
             "name": "Bedroom"}]
    snapshot = build_snapshot(entities, devices, areas)
    assert snapshot.entities["sensor.x"].area_id == "bedroom"


def test_device_class_and_unit_come_from_the_state_when_the_registry_list_has_none() -> None:
    """Home Assistant's `config/entity_registry/list` carries no device class
    or unit (checked against a 2026.11 house): without the states, no bed,
    presence or travel-time sensor was ever found by class or unit."""
    entities = [
        {"entity_id": "binary_sensor.bed_occupied", "original_name": "Bed"},
        {"entity_id": "sensor.work_travel_time", "original_name": "Work"},
        {"entity_id": "binary_sensor.door", "original_name": "Door", "device_class": "window"},
    ]
    states = [
        {"entity_id": "binary_sensor.bed_occupied", "attributes": {"device_class": "occupancy"}},
        {"entity_id": "sensor.work_travel_time", "attributes": {"unit_of_measurement": "min"}},
        # The user's own override (a door shown as a window) beats the state.
        {"entity_id": "binary_sensor.door", "attributes": {"device_class": "door"}},
    ]
    snapshot = build_snapshot(entities, [], [], states)
    assert snapshot.entities["binary_sensor.bed_occupied"].device_class == "occupancy"
    assert snapshot.entities["sensor.work_travel_time"].unit_of_measurement == "min"
    assert snapshot.entities["binary_sensor.door"].device_class == "window"
    bare = build_snapshot(entities, [], [], None)
    assert bare.entities["binary_sensor.bed_occupied"].device_class is None


def test_name_precedence_user_override_wins() -> None:
    """`name` (operator's rename) beats `original_name` (integration's name)."""
    entities = [
        {"entity_id": "light.a", "name": "My Renamed Light", "original_name": "Light A"}
    ]
    snapshot = build_snapshot(entities, [], [])
    assert snapshot.entities["light.a"].name == "My Renamed Light"


def test_name_falls_back_to_entity_id() -> None:
    snapshot = build_snapshot([{"entity_id": "light.nameless"}], [], [])
    assert snapshot.entities["light.nameless"].name == "light.nameless"


def test_device_name_by_user_wins() -> None:
    snapshot = build_snapshot(
        [{"entity_id": "sensor.x", "device_id": "d"}],
        [{"id": "d", "name": "Factory Name", "name_by_user": "Sam's sensor"}],
        [],
    )
    assert snapshot.entities["sensor.x"].device_name == "Sam's sensor"


# --- search / filter (FR-B-4) ---------------------------------------------


async def test_search_by_name_and_entity_id(ha: MockHA) -> None:
    client, registry = await synced_registry(ha)
    try:
        assert [e.entity_id for e in registry.search("kettle")] == ["switch.kitchen_kettle"]
        assert [e.entity_id for e in registry.search("garage_door")] == ["cover.garage_door"]
    finally:
        await client.stop()


async def test_search_is_case_insensitive(ha: MockHA) -> None:
    client, registry = await synced_registry(ha)
    try:
        assert registry.search("KETTLE")[0].entity_id == "switch.kitchen_kettle"
    finally:
        await client.stop()


async def test_filter_by_domain_area_and_device_class(ha: MockHA) -> None:
    client, registry = await synced_registry(ha)
    try:
        lights = registry.search(domains=["light"])
        assert {e.entity_id for e in lights} == {
            "light.kitchen_main",
            "light.kitchen_under_cabinet",
        }

        bedroom = registry.search(area_id="bedroom")
        assert {e.entity_id for e in bedroom} == {
            "sensor.bedroom_temperature",
            "binary_sensor.bedroom_motion",
        }

        motion = registry.search(device_class="motion")
        assert [e.entity_id for e in motion] == ["binary_sensor.bedroom_motion"]

        by_device = registry.search(device_id="dev_kitchen_lights")
        assert len(by_device) == 2
    finally:
        await client.stop()


async def test_search_by_area_name(ha: MockHA) -> None:
    """Typing a room name should find its entities."""
    client, registry = await synced_registry(ha)
    try:
        assert {e.entity_id for e in registry.search("garage")} >= {"cover.garage_door"}
    finally:
        await client.stop()


async def test_entities_in_area_backs_auto_generation(ha: MockHA) -> None:
    client, registry = await synced_registry(ha)
    try:
        kitchen = registry.entities_in_area("kitchen")
        assert {e.entity_id for e in kitchen} == {
            "light.kitchen_main",
            "light.kitchen_under_cabinet",
            "switch.kitchen_kettle",
        }
    finally:
        await client.stop()


def test_disabled_and_hidden_excluded_by_default() -> None:
    snapshot = build_snapshot(
        [
            {"entity_id": "light.ok", "original_name": "OK"},
            {"entity_id": "light.off", "original_name": "Off", "disabled_by": "user"},
            {"entity_id": "light.hid", "original_name": "Hid", "hidden_by": "user"},
        ],
        [],
        [],
    )
    registry = Registry.__new__(Registry)
    registry._snapshot = snapshot  # noqa: SLF001 - pure-query test, no client needed

    assert [e.entity_id for e in registry.search()] == ["light.ok"]
    assert len(registry.search(include_disabled=True, include_hidden=True)) == 3


# --- scale (FR-HA-5 "all 2,199 entities", FR-B-4 "< 300 ms") ---------------


async def test_syncs_and_searches_a_full_size_instance() -> None:
    async with MockHA(state=build_large_state()) as server:
        client, registry = await synced_registry(server)
        try:
            assert len(registry.snapshot.entities) == LIVE_ENTITY_COUNT

            started = time.monotonic()
            for _ in range(20):
                registry.search("generated_1")
            elapsed_ms = (time.monotonic() - started) * 1000 / 20

            assert elapsed_ms < 300, f"search took {elapsed_ms:.1f}ms, budget 300ms"
            assert registry.search("generated_17", limit=5).__len__() <= 5
        finally:
            await client.stop()


# --- resync behavior ------------------------------------------------------


async def test_resyncs_on_registry_updated_event(ha: MockHA, fast_resync, monkeypatch) -> None:
    """HA announces the change; the registry must pick it up unprompted.

    This test used to broadcast a *state* change and then call `refresh()` by
    hand, which proved nothing about the event path — and the event path was
    never wired in production. Now the event itself is what resyncs.
    """
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.ha.registry.log", recorder)
    client, registry = await synced_registry(ha)
    try:
        ha.state.area_registry.append(
            {"area_id": "office", "name": "Office", "floor_id": None}
        )
        await ha.emit_event("area_registry_updated", {"action": "create", "area_id": "office"})
        await asyncio.sleep(RESYNC_DELAY + 0.3)
        assert registry.get_area("office").name == "Office"

        # Single-flight: a burst of events is one refresh, at most two.
        synced_before = recorder.count("registry_synced")
        for _ in range(5):
            await ha.emit_event("entity_registry_updated", {"action": "update"})
        await asyncio.sleep(RESYNC_DELAY * 2 + 0.5)
        assert 1 <= recorder.count("registry_synced") - synced_before <= 2
    finally:
        await client.stop()


async def test_watch_is_registered_before_ha_connects(ha: MockHA) -> None:
    """`watch()` is subscribe-only, so it is safe at boot before auth, and
    the client re-issues it on every connect — including the first."""
    client = HAClient(initial_backoff=0.01, max_backoff=0.05)
    client.configure(ha.http_url, VALID_TOKEN)
    registry = Registry(client)

    await registry.watch()
    subscriptions = list(client._subscriptions.values())  # noqa: SLF001
    assert len(subscriptions) == 3
    assert all(s.active_id is None for s in subscriptions)
    assert {s.command["event_type"] for s in subscriptions} == set(REGISTRY_EVENTS)

    await client.start()
    assert await client.wait_connected(timeout=5)
    assert await client.wait_ready(timeout=5)
    await asyncio.sleep(0.05)
    try:
        assert client.live_subscription_count == 3
        # Idempotent: a second call registers nothing more.
        await registry.watch()
        assert client.subscription_count == 3

        await ha.drop_all_connections()
        await asyncio.sleep(0.05)
        assert await client.wait_connected(timeout=5)
        assert await client.wait_ready(timeout=5)
        await asyncio.sleep(0.05)
        assert client.subscription_count == 3
        assert client.live_subscription_count == 3
    finally:
        await client.stop()


async def test_on_change_fires_after_an_event_driven_resync(
    ha: MockHA, fast_resync
) -> None:
    client, registry = await synced_registry(ha)
    changes: list[int] = []
    registry.on_change(lambda: changes.append(len(registry.snapshot.areas)))
    try:
        ha.state.area_registry.append({"area_id": "attic", "name": "Attic"})
        await ha.emit_event("area_registry_updated", {"action": "create", "area_id": "attic"})
        await asyncio.sleep(RESYNC_DELAY + 0.3)
        assert changes == [4]
    finally:
        await client.stop()


def test_the_running_app_watches_the_registry(
    app, admin_client: AdminClient, fast_resync, monkeypatch
) -> None:
    """End to end through the real context wiring: the three registry events
    are subscribed at boot, and an HA rename resyncs the snapshot and
    re-resolves everything that answers from it (the alert watcher here)."""
    registry_log = RecordingLog()
    alerts_log = RecordingLog()
    monkeypatch.setattr("homeframe.ha.registry.log", registry_log)
    monkeypatch.setattr("homeframe.alerts.watcher.log", alerts_log)
    with threaded_mock_ha() as runner:
        ha = runner.mock
        response = admin_client.post(
            "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
        )
        assert response.status_code == 200, response.text
        time.sleep(0.3)

        watched = {
            command.get("event_type")
            for command in ha.commands_received
            if command["type"] == "subscribe_events"
        }
        assert set(REGISTRY_EVENTS) <= watched
        synced_before = registry_log.count("registry_synced")
        watching_before = alerts_log.count("alerts_watching")

        ha.state.area_registry.append({"area_id": "office", "name": "Office"})
        runner.call(ha.emit_event("entity_registry_updated", {"action": "update"}))
        time.sleep(RESYNC_DELAY + 0.6)

        assert registry_log.count("registry_synced") == synced_before + 1
        assert alerts_log.count("alerts_watching") == watching_before + 1
        assert app.state.ctx.registry.get_area("office") is not None


async def test_registry_resyncs_after_reconnect(ha: MockHA) -> None:
    """An HA restart must not leave the picker holding a stale snapshot."""
    client = HAClient(initial_backoff=0.01, max_backoff=0.05)
    client.configure(ha.http_url, VALID_TOKEN)
    registry = Registry(client)
    client.on_connect(registry.refresh)
    await client.start()
    assert await client.wait_connected(timeout=5)
    await asyncio.sleep(0.1)
    try:
        assert registry.is_synced
        ha.state.area_registry.append({"area_id": "attic", "name": "Attic"})

        await ha.drop_all_connections()
        assert await client.wait_connected(timeout=5)
        # The resync runs after the reconnect; wait for it (a busy CI host can
        # take longer than a fixed sleep) rather than guessing how long it takes.
        for _ in range(100):
            if registry.get_area("attic") is not None:
                break
            await asyncio.sleep(0.05)

        assert registry.get_area("attic") is not None
    finally:
        await client.stop()


# --- adversarial: malformed HA responses (M0 gate) -------------------------


@pytest.mark.adversarial
def test_malformed_registry_entries_are_skipped_not_fatal() -> None:
    """HA adds/removes registry fields between releases; a KeyError here would
    take out the entity picker for every panel."""
    snapshot = build_snapshot(
        [
            {},  # no entity_id
            {"entity_id": None},
            {"entity_id": "no-dot-so-no-domain"},
            {"entity_id": "light.good", "original_name": "Good"},
            {"entity_id": "sensor.sparse"},  # every optional field missing
        ],
        [{}, {"id": None}, {"id": "d", "name": "D"}],
        [{}, {"area_id": None}, {"area_id": "a"}],  # area with no name
    )
    assert set(snapshot.entities) == {"light.good", "sensor.sparse"}
    assert snapshot.entities["sensor.sparse"].name == "sensor.sparse"
    assert snapshot.areas["a"].name == "a"  # falls back to the id


@pytest.mark.adversarial
def test_none_payloads_do_not_crash() -> None:
    snapshot = build_snapshot(None, None, None)
    assert snapshot.entities == {}
    assert snapshot.is_synced


@pytest.mark.adversarial
def test_entity_referencing_missing_device_or_area() -> None:
    """Dangling references must degrade, not explode (FR-HA-9)."""
    snapshot = build_snapshot(
        [{"entity_id": "light.x", "device_id": "ghost", "area_id": "nowhere"}], [], []
    )
    entity = snapshot.entities["light.x"]
    assert entity.device_name is None
    assert entity.area_name is None
    assert entity.area_id == "nowhere"


@pytest.mark.adversarial
async def test_failed_refresh_keeps_previous_snapshot(ha: MockHA) -> None:
    """A hiccup must not empty the entity picker."""
    from homeframe.ha.errors import HAError

    client, registry = await synced_registry(ha)
    try:
        assert len(registry.snapshot.entities) == DEFAULT_ENTITY_COUNT

        ha.fail_command_types = {"config/entity_registry/list"}
        with pytest.raises(HAError):
            await registry.refresh()

        assert len(registry.snapshot.entities) == DEFAULT_ENTITY_COUNT
    finally:
        ha.fail_command_types = set()
        await client.stop()


async def test_a_burst_of_registry_events_costs_one_pull_and_no_change_no_rederive(
    ha: MockHA, fast_resync
) -> None:
    """Production pulled the whole registry up to 173 times an hour while an
    integration churned. A burst is one pull; a pull that changed nothing the
    server reads does not wake the watchers."""
    client, registry = await synced_registry(ha)
    pulls = {"n": 0}
    real = registry.refresh

    async def counting():
        pulls["n"] += 1
        return await real()

    registry.refresh = counting
    woken: list[int] = []
    registry.on_change(lambda: woken.append(1))
    for _ in range(10):
        registry._on_registry_event({})
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.4)
    assert pulls["n"] == 1
    assert woken == [], "nothing changed, so nothing re-derives"
    await client.stop()
