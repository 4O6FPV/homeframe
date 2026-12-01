"""Entity / device / area registry sync — FR-HA-5.

This is the thing that is easy to forget: friendly names,
`device_class`, units, icons, and area membership come from the *registries*
(WS API), not from `/api/states`. Without them the entity picker across a few thousand
entities is unusable and every widget shows a raw entity id.

Two subtleties this module exists to get right:

1. **An entity's area is inherited from its device.** HA stores `area_id` on the
   entity registry entry only when it has been overridden; otherwise the entity
   belongs to whatever area its *device* is in. Reading only the entity registry
   leaves most entities apparently area-less, which silently breaks "group by
   room" and area auto-generation (FR-B-8).

2. **The display name has a precedence chain.** `name` (the user's override)
   beats `original_name` (the integration's name), which beats the live state's
   `friendly_name`, which beats the entity id. Getting this order wrong means
   the operator's renames don't show up.

The snapshot is rebuilt wholesale on connect and on registry-change events.
At our scale a full rebuild is a few milliseconds and it cannot drift, which
an incremental patch path can.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.client import HAClient
from homeframe.ha.errors import HAError

log = get_logger(__name__)

ENTITY_REGISTRY_COMMAND = "config/entity_registry/list"
DEVICE_REGISTRY_COMMAND = "config/device_registry/list"
AREA_REGISTRY_COMMAND = "config/area_registry/list"
STATES_COMMAND = "get_states"
SERVICES_COMMAND = "get_services"

# HA fires these when something is renamed, re-homed, added, or removed.
REGISTRY_EVENTS = (
    "entity_registry_updated",
    "device_registry_updated",
    "area_registry_updated",
)

# A resync waits for registry events to go quiet for this long, so an
# integration reload emitting dozens of them costs one pull rather than
# dozens. Trailing, not fixed: production pulled the whole 3,113-entity
# registry up to 173 times an hour while integrations churned (2026-10-27),
# because a 1 s fixed delay fired between every pair of events.
REGISTRY_RESYNC_DELAY_SECONDS = 5.0
# ...but never longer than this from the first event, so a constantly
# chattering integration cannot hold a real rename off the panels forever.
REGISTRY_RESYNC_MAX_WAIT_SECONDS = 30.0


@dataclass(frozen=True)
class AreaInfo:
    area_id: str
    name: str
    floor_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"area_id": self.area_id, "name": self.name, "floor_id": self.floor_id}


@dataclass(frozen=True)
class DeviceInfo:
    device_id: str
    name: str | None
    area_id: str | None
    manufacturer: str | None = None
    model: str | None = None
    # The network MACs HA's integration knows the device by (its `connections`),
    # lowercase: how a TV's screen watch finds the HA entity for a set it knows
    # only by address (tv/screen_watch.py).
    macs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "area_id": self.area_id,
            "manufacturer": self.manufacturer,
            "model": self.model,
        }


@dataclass(frozen=True)
class EntityInfo:
    entity_id: str
    domain: str
    name: str
    area_id: str | None
    area_name: str | None
    device_id: str | None
    device_name: str | None
    device_class: str | None
    unit_of_measurement: str | None
    icon: str | None
    entity_category: str | None
    disabled: bool
    hidden: bool
    # The integration that provides it ("tesla_fleet", "music_assistant"): what
    # the window planner reads to tell a car's climate from a house's.
    platform: str = ""
    # The integration instance it belongs to: what a Music Assistant service call
    # names (`config_entry_id`) to reach the server its players are on.
    config_entry_id: str = ""
    # The integration's own id for it. For a Music Assistant player this is the
    # Music Assistant player id, which is how music mode (music/mode.py) tells
    # which speaker in Music Assistant is the one Home Assistant put in a room.
    unique_id: str = ""
    # Precomputed lowercase haystack so search is a substring test, not a
    # per-query string build across 2,199 entities (FR-B-4: < 300 ms).
    search_text: str = field(default="", repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "domain": self.domain,
            "name": self.name,
            "area_id": self.area_id,
            "area_name": self.area_name,
            "device_id": self.device_id,
            "device_name": self.device_name,
            "device_class": self.device_class,
            "unit_of_measurement": self.unit_of_measurement,
            "icon": self.icon,
            "entity_category": self.entity_category,
            "disabled": self.disabled,
            "hidden": self.hidden,
        }


@dataclass
class RegistrySnapshot:
    entities: dict[str, EntityInfo] = field(default_factory=dict)
    devices: dict[str, DeviceInfo] = field(default_factory=dict)
    areas: dict[str, AreaInfo] = field(default_factory=dict)
    synced_at: float | None = None

    @property
    def is_synced(self) -> bool:
        return self.synced_at is not None


class Registry:
    """Holds the current registry snapshot and answers picker queries."""

    def __init__(self, client: HAClient) -> None:
        self._client = client
        self._snapshot = RegistrySnapshot()
        self._watching = False
        # Event-driven resync, single-flight: an event marks the snapshot
        # dirty, one task drains that flag, and a burst arriving mid-pull is
        # one more pull rather than one per event.
        self._dirty = False
        self._refresh_task: asyncio.Task | None = None
        self._on_change: list[Callable[[], Any]] = []
        # Home Assistant's service names per domain, as of the last pull (None:
        # not known). The feature detection asks it ("is there a notify
        # service for a phone?") without a call of its own on page load.
        self.services: dict[str, frozenset[str]] | None = None
        # Homeframe's own entities (standalone/hub.py): found by the pickers
        # with or without Home Assistant, but never making the registry
        # "synced" (that means Home Assistant's is known).
        self._local: dict[str, EntityInfo] = {}

    def set_local(self, entries: list[dict[str, Any]], states: list[dict[str, Any]]) -> None:
        self._local = build_snapshot(entries, [], [], states).entities

    @property
    def snapshot(self) -> RegistrySnapshot:
        return self._snapshot

    @property
    def is_synced(self) -> bool:
        return self._snapshot.is_synced

    # --- sync --------------------------------------------------------------

    async def refresh(self) -> RegistrySnapshot:
        """Pull all three registries and rebuild the snapshot.

        On failure the previous snapshot is kept: stale area names are much
        better than an entity picker that empties itself because HA hiccuped.
        """
        started = time.monotonic()
        try:
            entities_raw = await self._client.send_command(ENTITY_REGISTRY_COMMAND)
            devices_raw = await self._client.send_command(DEVICE_REGISTRY_COMMAND)
            areas_raw = await self._client.send_command(AREA_REGISTRY_COMMAND)
        except HAError as exc:
            log.warning("registry_sync_failed", error=str(exc), kept_previous=self.is_synced)
            raise
        # The entity registry's list has no device class or unit (Home
        # Assistant keeps them on the entity and in its state): without the
        # states every "pick a bed sensor" and "find a presence sensor" saw a
        # house with none. A failure here keeps the registry, without them.
        try:
            states_raw = await self._client.send_command(STATES_COMMAND)
        except Exception as exc:  # noqa: BLE001 - the registry is still worth having
            log.warning("registry_states_failed", error=str(exc))
            states_raw = []
        try:
            services_raw = await self._client.send_command(SERVICES_COMMAND)
            if isinstance(services_raw, dict):
                self.services = {
                    str(domain): frozenset(names or {}) for domain, names in services_raw.items()
                }
        except Exception as exc:  # noqa: BLE001 - kept from the last pull
            log.warning("registry_services_failed", error=str(exc))

        snapshot = build_snapshot(entities_raw, devices_raw, areas_raw, states_raw)
        self._snapshot = snapshot
        log.info(
            "registry_synced",
            entities=len(snapshot.entities),
            devices=len(snapshot.devices),
            areas=len(snapshot.areas),
            duration_ms=round((time.monotonic() - started) * 1000, 1),
        )
        return snapshot

    async def watch(self) -> None:
        """Subscribe to the registry-change events, without a refresh.

        Subscribe-only, so it is safe at boot before the socket has
        authenticated: the client records a subscription while disconnected
        and re-issues it on every connect, including the first. `start()`
        used to be the only way to register these and it ended in a refresh
        that raises with HA down, so it was never called from the app — and
        a rename in HA reached the picker, the panel chrome and the alert
        resolution only at the next reconnect.
        """
        if self._watching:
            return
        for event_type in REGISTRY_EVENTS:
            try:
                await self._client.subscribe(self._on_registry_event, event_type=event_type)
            except HAError as exc:
                log.warning("registry_watch_failed", event_type=event_type, error=str(exc))
                return
        self._watching = True

    async def start(self) -> None:
        """Sync now and re-sync whenever HA reports a registry change."""
        await self.watch()
        await self.refresh()

    def on_change(self, callback: Callable[[], Any]) -> None:
        """Run after every event-driven resync — the consumers that answer
        from the snapshot ("every lock", "every person") re-resolve here.

        Not fired by the on-connect refresh: that edge already has its own
        `on_connect` siblings wired beside `registry.refresh`.
        """
        self._on_change.append(callback)

    def _on_registry_event(self, _event: dict[str, Any]) -> None:
        # Callbacks are sync (they run in the read loop); hand the refresh to
        # the loop so a slow registry pull can never stall event dispatch.
        self._dirty = True
        self._last_event_at = asyncio.get_running_loop().time()
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = asyncio.create_task(self._coalesced_refresh())

    async def _coalesced_refresh(self) -> None:
        loop = asyncio.get_running_loop()
        while self._dirty:
            first = loop.time()
            # Trailing debounce: until the events stop, or the cap.
            while True:
                quiet_for = loop.time() - getattr(self, "_last_event_at", first)
                waited = loop.time() - first
                settled = quiet_for >= REGISTRY_RESYNC_DELAY_SECONDS
                if settled or waited >= REGISTRY_RESYNC_MAX_WAIT_SECONDS:
                    break
                await asyncio.sleep(min(REGISTRY_RESYNC_DELAY_SECONDS - quiet_for,
                                        REGISTRY_RESYNC_MAX_WAIT_SECONDS - waited))
            self._dirty = False
            try:
                before = self._snapshot
                after = await self.refresh()
                # Most churn changes nothing this server reads (a last-seen
                # stamp, an option). Then the watchers have nothing to
                # re-derive, and they are not asked to.
                if (after.entities, after.devices, after.areas) != (
                    before.entities, before.devices, before.areas
                ):
                    await self._fire_on_change()
            except Exception as exc:  # noqa: BLE001 - a failed resync must not propagate
                log.warning("registry_resync_failed", error=str(exc))

    async def _fire_on_change(self) -> None:
        for callback in list(self._on_change):
            try:
                result = callback()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:  # noqa: BLE001
                log.exception("registry_on_change_callback_failed")

    # --- queries (the entity picker) --------------------------------------

    def get_entity(self, entity_id: str) -> EntityInfo | None:
        return self._snapshot.entities.get(entity_id) or self._local.get(entity_id)

    def get_area(self, area_id: str) -> AreaInfo | None:
        return self._snapshot.areas.get(area_id)

    def list_areas(self) -> list[AreaInfo]:
        return sorted(self._snapshot.areas.values(), key=lambda a: a.name.lower())

    def list_devices(self) -> list[DeviceInfo]:
        return sorted(self._snapshot.devices.values(), key=lambda d: (d.name or "").lower())

    def domains(self) -> list[str]:
        return sorted({e.domain for e in self._snapshot.entities.values()})

    def search(
        self,
        query: str = "",
        *,
        domains: list[str] | None = None,
        area_id: str | None = None,
        device_id: str | None = None,
        device_class: str | None = None,
        include_hidden: bool = False,
        include_disabled: bool = False,
        limit: int | None = None,
        include_local: bool = False,
    ) -> list[EntityInfo]:
        """Filter for FR-B-4's picker. Linear scan — at 2,199 entities that is
        well under a millisecond, and it keeps filter semantics obvious.
        `include_local`: Homeframe's own entities too (standalone/), for a
        picker; off for code that reasons about what Home Assistant has."""
        needle = query.strip().lower()
        domain_set = set(domains) if domains else None

        results = []
        mine = self._snapshot.entities
        local = [e for key, e in self._local.items() if key not in mine] if include_local else []
        for entity in [*mine.values(), *local]:
            if not include_disabled and entity.disabled:
                continue
            if not include_hidden and entity.hidden:
                continue
            if domain_set is not None and entity.domain not in domain_set:
                continue
            if area_id is not None and entity.area_id != area_id:
                continue
            if device_id is not None and entity.device_id != device_id:
                continue
            if device_class is not None and entity.device_class != device_class:
                continue
            if needle and needle not in entity.search_text:
                continue
            results.append(entity)

        results.sort(key=lambda e: (e.name.lower(), e.entity_id))
        return results[:limit] if limit is not None else results

    def entities_in_area(self, area_id: str) -> list[EntityInfo]:
        """Backs area auto-generation (FR-B-8)."""
        return self.search(area_id=area_id)


def build_snapshot(
    entities_raw: list[dict[str, Any]],
    devices_raw: list[dict[str, Any]],
    areas_raw: list[dict[str, Any]],
    states_raw: list[dict[str, Any]] | None = None,
) -> RegistrySnapshot:
    """Pure function over the three raw registry payloads — trivially testable.

    Defensive about missing keys throughout: HA adds and removes registry fields
    between releases, and a KeyError here would take out the entity picker for
    every panel ("malformed HA responses").
    """
    areas = {}
    for raw in areas_raw or []:
        area_id = raw.get("area_id")
        if not area_id:
            continue
        areas[area_id] = AreaInfo(
            area_id=area_id,
            name=raw.get("name") or area_id,
            floor_id=raw.get("floor_id"),
        )

    devices = {}
    for raw in devices_raw or []:
        device_id = raw.get("id")
        if not device_id:
            continue
        devices[device_id] = DeviceInfo(
            device_id=device_id,
            # `name_by_user` is the rename the operator typed; it wins.
            name=raw.get("name_by_user") or raw.get("name"),
            area_id=raw.get("area_id"),
            manufacturer=raw.get("manufacturer"),
            model=raw.get("model"),
            macs=tuple(
                str(c[1]).lower()
                for c in raw.get("connections") or []
                if isinstance(c, (list, tuple)) and len(c) == 2 and c[0] == "mac"
            ),
        )

    # Device class and unit, from each entity's state (`states_raw`): the
    # registry list leaves them out.
    attributes: dict[str, dict[str, Any]] = {}
    for state in states_raw if isinstance(states_raw, list) else []:
        if isinstance(state, dict) and isinstance(state.get("attributes"), dict):
            attributes[str(state.get("entity_id"))] = state["attributes"]

    entities = {}
    for raw in entities_raw or []:
        entity_id = raw.get("entity_id")
        if not entity_id or "." not in entity_id:
            continue

        device_id = raw.get("device_id")
        device = devices.get(device_id) if device_id else None

        # Entity override first, then the device's area (see module docstring).
        area_id = raw.get("area_id") or (device.area_id if device else None)
        area = areas.get(area_id) if area_id else None

        name = raw.get("name") or raw.get("original_name") or entity_id
        attrs = attributes.get(entity_id) or {}
        device_class = (
            raw.get("device_class") or raw.get("original_device_class") or attrs.get("device_class")
        )
        icon = raw.get("icon") or raw.get("original_icon")
        domain = entity_id.split(".", 1)[0]

        search_text = " ".join(
            part.lower()
            for part in (entity_id, name, area.name if area else "", device.name if device else "")
            if part
        )

        entities[entity_id] = EntityInfo(
            entity_id=entity_id,
            domain=domain,
            name=name,
            area_id=area_id,
            area_name=area.name if area else None,
            device_id=device_id,
            device_name=device.name if device else None,
            device_class=device_class,
            unit_of_measurement=raw.get("unit_of_measurement")
            or attrs.get("unit_of_measurement"),
            icon=icon,
            entity_category=raw.get("entity_category"),
            disabled=raw.get("disabled_by") is not None,
            hidden=raw.get("hidden_by") is not None,
            platform=str(raw.get("platform") or ""),
            config_entry_id=str(raw.get("config_entry_id") or ""),
            unique_id=str(raw.get("unique_id") or ""),
            search_text=search_text,
        )

    return RegistrySnapshot(
        entities=entities, devices=devices, areas=areas, synced_at=time.time()
    )
