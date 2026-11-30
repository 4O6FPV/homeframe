"""The cars Home Assistant knows about, found without a guess from their names.

A car is a device in Home Assistant's registry that either comes from a car
integration (`VEHICLE_PLATFORMS`: Tesla Fleet, Teslemetry, Kia/Hyundai, BMW
...) or, for an integration Homeframe has never heard of, looks like one: a
battery-level sensor and a range sensor (a distance sensor with "range" in
its id or name) on the same device. A phone has a battery and a location but
no range, so the companion app is never taken for a car.

Each car's roles are picked from its own entities by Home Assistant's device
classes first and the integration's usual entity ids second (`*_battery_level`,
`*_battery_range`, `*_charging`, `*_charge_cable`). The TVs' car role
(tv/config.py CAR_FIELDS) and the window's car (models/dashboard.py) read the
same entities; tv/defaults.py fills a TV's car from the one car a house has,
and the admin offers a picker when there are several (GET /api/tv-hub/vehicles).

Only reads the registry snapshot: nothing here calls Home Assistant.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from typing import Any

from homeframe.core.window_plan import VEHICLE_PLATFORMS

# Integrations whose devices are never a car, whatever their sensors say.
NOT_VEHICLES = frozenset({"mobile_app", "ios", "android_ip_webcam", "fully_kiosk"})
# The domains a car's roles come from.
DOMAINS = ["sensor", "binary_sensor", "lock", "device_tracker", "climate"]


@dataclass(frozen=True)
class Vehicle:
    """One car: its device, its name, and the entity for each role ("" when it
    has none)."""

    id: str
    name: str
    platform: str
    battery: str = ""
    range: str = ""
    charging: str = ""
    cable: str = ""
    lock: str = ""
    location: str = ""
    climate: str = ""

    def tv_role(self) -> dict[str, str]:
        """The TVs' `car` role (tv/config.py CAR_FIELDS)."""
        role = {
            "name": self.name,
            "range": self.range,
            "level": self.battery,
            "cable": self.cable,
            "charging": self.charging,
        }
        return {key: value for key, value in role.items() if value}

    def window_role(self) -> dict[str, str]:
        """The window's car (People sheet, models/dashboard.py `car`): what the
        board shows of it. Read-only rows; nothing on a wall unlocks a car."""
        role = {
            "name": self.name,
            "battery": self.battery,
            "range": self.range,
            "lock": self.lock,
            "charging": self.charging,
            "location": self.location,
            "cable": self.cable,
        }
        return {key: value for key, value in role.items() if value}

    def public(self) -> dict[str, Any]:
        return {**asdict(self), "tv_role": self.tv_role()}


def house_car(registry: Any) -> dict[str, str]:
    """The window's car when the house has exactly one Homeframe can read, the
    way a TV's car is filled (tv/defaults.py `house_entities`); with several,
    nothing: the board's editor picks, and a guess would show the wrong car."""
    cars = readable(registry)
    return cars[0].window_role() if len(cars) == 1 else {}


def _object_id(entity: Any) -> str:
    return str(entity.entity_id).split(".", 1)[-1].lower()


def _words(entity: Any) -> str:
    return f"{_object_id(entity)} {(getattr(entity, 'name', '') or '').lower()}"


def _is_battery_level(entity: Any) -> bool:
    return (
        entity.domain == "sensor"
        and getattr(entity, "device_class", None) == "battery"
        and (getattr(entity, "unit_of_measurement", None) in (None, "%"))
    )


_DISTANCE_UNITS = frozenset({"km", "mi", "m", "ft"})
# An energy site's sensors (a Powerwall on Tesla Fleet / Teslemetry): a battery
# with a charge level, on a car integration, that is not a car.
_ENERGY_SITE = ("percentage_charged", "grid_status", "backup_reserve", "solar_power",
                "island_status", "energy_left")


def _tokens(entity: Any) -> set[str]:
    return set(re.split(r"[^a-z0-9]+", _words(entity))) - {""}


def _is_range(entity: Any) -> bool:
    """A distance sensor with "range" as a word of its id or name ("orange" is not)."""
    return (
        entity.domain == "sensor"
        and (getattr(entity, "device_class", None) == "distance"
             or getattr(entity, "unit_of_measurement", None) in _DISTANCE_UNITS)
        and "range" in _tokens(entity)
    )


def _best(entities: Iterable[Any], test: Callable[[Any], bool], prefer: tuple[str, ...] = (),
          avoid: tuple[str, ...] = ()) -> str:
    """The entity that passes `test`: one whose object id ends with a `prefer`
    suffix first (in that order), never one with an `avoid` word, then the
    shortest id (`battery_range` before `est_battery_range`)."""
    found = [e for e in entities if test(e) and not any(w in _object_id(e) for w in avoid)]
    if not found:
        return ""

    def rank(entity: Any) -> tuple[int, int, str]:
        oid = _object_id(entity)
        at = next((i for i, suffix in enumerate(prefer) if oid.endswith(suffix)), len(prefer))
        return (at, len(oid), entity.entity_id)

    return min(found, key=rank).entity_id


def _vehicle(device_id: str, entities: list[Any]) -> Vehicle | None:
    platforms = {getattr(e, "platform", "") or "" for e in entities}
    if platforms & NOT_VEHICLES:
        return None
    if any(word in _object_id(e) for e in entities for word in _ENERGY_SITE):
        return None
    known = platforms & VEHICLE_PLATFORMS
    battery = _best(entities, _is_battery_level, prefer=("ev_battery_level", "battery_level",
                                                         "battery"),
                    avoid=("limit", "phone", "key", "12v", "aux", "car_battery"))
    range_ = _best(entities, _is_range, prefer=("battery_range", "range"),
                   avoid=("ideal", "est_", "estimate"))
    if not known and not (battery and range_):
        return None
    charging = _best(
        entities,
        lambda e: (e.domain == "binary_sensor" and e.device_class == "battery_charging")
        or (e.domain == "sensor" and "charging" in _object_id(e)
            and getattr(e, "unit_of_measurement", None) is None),
        prefer=("_charging", "charging_state", "charging"),
    )
    cable = _best(
        entities,
        lambda e: e.domain == "binary_sensor"
        and (e.device_class == "plug" or any(w in _object_id(e) for w in ("charge_cable",
                                                                         "plugged", "charger"))),
        prefer=("charge_cable", "plugged_in", "charger"),
    )
    lock = _best(entities, lambda e: e.domain == "lock", prefer=("_lock", "door_lock", "doors"),
                 avoid=("charge", "cable", "port"))
    location = _best(entities, lambda e: e.domain == "device_tracker",
                     prefer=("location", "tracker"), avoid=("route", "destination"))
    climate = _best(entities, lambda e: e.domain == "climate", prefer=("climate",))
    if not (range_ or location) or not (battery or range_):
        return None  # a car integration's account, charger or wall connector, not a car
    first = entities[0]
    name = (getattr(first, "device_name", None) or "").strip() or _object_id(first).split("_")[0]
    return Vehicle(
        id=device_id,
        name=name,
        platform=sorted(known)[0] if known else sorted(platforms - {""} or {""})[0],
        battery=battery,
        range=range_,
        charging=charging,
        cable=cable,
        lock=lock,
        location=location,
        climate=climate,
    )


def readable(registry: Any) -> list[Vehicle]:
    """The cars Homeframe can show something of (a battery or a range): what a
    TV is filled from and what the editor's picker lists."""
    return [car for car in discover(registry) if car.battery or car.range]


def discover(registry: Any) -> list[Vehicle]:
    """Every car in Home Assistant's registry, by name. Empty before it has synced."""
    if registry is None or not getattr(registry, "is_synced", False):
        return []
    by_device: dict[str, list[Any]] = defaultdict(list)
    for entity in registry.search(domains=DOMAINS):
        if getattr(entity, "disabled", False):
            continue
        device = getattr(entity, "device_id", None)
        if device:
            by_device[device].append(entity)
    vehicles = []
    for device_id, entities in by_device.items():
        entities.sort(key=lambda e: e.entity_id)
        found = _vehicle(device_id, entities)
        if found is not None:
            vehicles.append(found)
    return sorted(vehicles, key=lambda v: (v.name.lower(), v.id))
