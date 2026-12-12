"""The demo house: a fictional family's Home Assistant, played by the repo's mock.

Everything here is made up (ADMIN-UX-PLAN: no PII): the Rivera household (Alex,
Sam and their kid Jamie) in a five-room house. It is the test double
(backend/tests/doubles/mock_ha.py) with a fuller state, plus `react`, which
makes the house answer a service call the way Home Assistant would: a light
turned on reports `on`, a blind closed reports `closed`. The test double itself
never changes state on a call (the tests drive it), so the demo adds that.

Dates are made at start-up, relative to now, so the calendar and the forecast
always show the coming days.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any

from tests.doubles.mock_ha import MockHA, MockHAState, ServiceCall

#: Home Assistant's long-lived token for the demo's mock: not a secret, the
#: mock accepts only this one and listens on the container's loopback.
DEMO_HA_TOKEN = "demo-house-token"  # noqa: S105 - a fixture, loopback only

#: The appliance whose status makes a chore (demo/seed.py `_chores`).
DISHWASHER = "sensor.dishwasher_status"

AREAS = [
    ("living_room", "Living Room", "downstairs"),
    ("kitchen", "Kitchen", "downstairs"),
    ("hall", "Hall", "downstairs"),
    ("bedroom", "Bedroom", "upstairs"),
    ("office", "Office", "upstairs"),
]

#: (entity_id, friendly name, area, device_class, unit, state, attributes)
ENTITIES: list[tuple[str, str, str | None, str | None, str | None, str, dict[str, Any]]] = [
    # Living room
    ("light.living_room_ceiling", "Ceiling", "living_room", None, None, "on",
     {"brightness": 180, "color_mode": "brightness", "supported_color_modes": ["brightness"]}),
    ("light.living_room_floor_lamp", "Floor Lamp", "living_room", None, None, "on",
     {"brightness": 120, "color_mode": "color_temp", "color_temp_kelvin": 2700,
      "supported_color_modes": ["color_temp"], "min_color_temp_kelvin": 2200,
      "max_color_temp_kelvin": 6500}),
    ("cover.living_room_blinds", "Blinds", "living_room", "blind", None, "open",
     {"current_position": 70, "supported_features": 15}),
    ("media_player.living_room_speaker", "Living Room Speaker", "living_room", "speaker", None,
     "playing", {"volume_level": 0.32, "media_title": "Morning Light",
                 "media_artist": "The Demo Band",
                 "media_album_name": "Quiet Hours", "media_content_type": "music",
                 "media_duration": 214, "media_position": 63, "supported_features": 152463}),
    ("media_player.living_room_tv", "Living Room TV", "living_room", "tv", None, "off",
     {"supported_features": 21437}),
    ("climate.living_room", "Thermostat", "living_room", None, None, "heat",
     {"temperature": 21, "current_temperature": 20.5, "hvac_modes": ["off", "heat", "cool", "auto"],
      "min_temp": 7, "max_temp": 30, "target_temp_step": 0.5}),
    ("sensor.living_room_temperature", "Temperature", "living_room", "temperature", "°C", "20.5",
     {}),
    ("binary_sensor.living_room_presence", "Presence", "living_room", "occupancy", None, "on", {}),
    ("scene.movie_night", "Movie night", "living_room", None, None,
     "2026-01-01T19:00:00+00:00", {}),
    # Kitchen
    ("light.kitchen_main", "Kitchen Main", "kitchen", None, None, "on",
     {"brightness": 220, "color_mode": "brightness", "supported_color_modes": ["brightness"]}),
    ("light.kitchen_under_cabinet", "Under Cabinet", "kitchen", None, None, "off",
     {"color_mode": None, "supported_color_modes": ["onoff"]}),
    ("switch.kitchen_kettle", "Kettle", "kitchen", "outlet", None, "off", {}),
    ("media_player.kitchen_speaker", "Kitchen Speaker", "kitchen", "speaker", None, "idle",
     {"volume_level": 0.25, "supported_features": 152463}),
    ("sensor.kitchen_temperature", "Temperature", "kitchen", "temperature", "°C", "21.2", {}),
    ("binary_sensor.kitchen_motion", "Motion", "kitchen", "motion", None, "on", {}),
    ("timer.oven", "Oven timer", "kitchen", None, None, "idle", {"duration": "0:20:00"}),
    # Hall
    ("light.hall", "Hall Light", "hall", None, None, "off",
     {"color_mode": None, "supported_color_modes": ["brightness"]}),
    ("lock.front_door", "Front Door", "hall", None, None, "locked", {}),
    ("binary_sensor.front_door", "Front Door", "hall", "door", None, "off", {}),
    ("cover.garage_door", "Garage Door", "hall", "garage", None, "closed",
     {"current_position": 0, "supported_features": 3}),
    ("binary_sensor.hall_motion", "Motion", "hall", "motion", None, "off", {}),
    # The doorbell, and the camera beside it: Homeframe finds both on its own and
    # rings the house when it is pressed (backend moments/doorbell.py).
    ("event.front_door_doorbell", "Front Door Doorbell", "hall", "doorbell", None, "unknown",
     {"event_types": ["ring"]}),
    ("camera.front_door", "Front Door", "hall", None, None, "idle", {}),
    # Bedroom
    ("light.bedroom_bedside", "Bedside", "bedroom", None, None, "off",
     {"color_mode": None, "supported_color_modes": ["brightness"]}),
    ("light.bedroom_ceiling", "Ceiling", "bedroom", None, None, "off",
     {"color_mode": None, "supported_color_modes": ["brightness"]}),
    ("cover.bedroom_blinds", "Blinds", "bedroom", "blind", None, "closed",
     {"current_position": 0, "supported_features": 15}),
    ("fan.bedroom", "Fan", "bedroom", None, None, "off",
     {"percentage": 0, "supported_features": 1}),
    ("media_player.bedroom_speaker", "Bedroom Speaker", "bedroom", "speaker", None, "idle",
     {"volume_level": 0.2, "supported_features": 152463}),
    ("sensor.bedroom_temperature", "Temperature", "bedroom", "temperature", "°C", "19.4", {}),
    ("binary_sensor.bedroom_motion", "Motion", "bedroom", "motion", None, "off", {}),
    # Office
    ("light.office_ceiling", "Ceiling", "office", None, None, "on",
     {"brightness": 200, "color_mode": "brightness", "supported_color_modes": ["brightness"]}),
    ("light.office_desk", "Desk Light", "office", None, None, "on",
     {"brightness": 160, "color_mode": "brightness", "supported_color_modes": ["brightness"]}),
    ("switch.office_heater", "Heater", "office", "outlet", None, "off", {}),
    ("sensor.office_temperature", "Temperature", "office", "temperature", "°C", "20.1", {}),
    ("sensor.office_humidity", "Humidity", "office", "humidity", "%", "44", {}),
    ("binary_sensor.office_presence", "Presence", "office", "occupancy", None, "on", {}),
    # The house
    ("person.alex", "Alex", None, None, None, "home", {}),
    ("person.sam", "Sam", None, None, None, "not_home", {}),
    ("person.jamie", "Jamie", None, None, None, "home", {}),
    ("weather.forecast_home", "Forecast Home", None, None, None, "partlycloudy",
     {"temperature": 12.4, "humidity": 71, "wind_speed": 14.0, "pressure": 1016,
      "temperature_unit": "°C", "wind_speed_unit": "km/h", "pressure_unit": "hPa",
      "supported_features": 3}),
    ("calendar.family", "Family", None, None, None, "off", {}),
    ("calendar.school", "School", None, None, None, "off", {}),
    ("todo.shopping_list", "Shopping List", None, None, None, "4", {"supported_features": 15}),
    ("input_boolean.sleep_state", "Sleep State", None, None, None, "off", {}),
    ("input_boolean.guest_mode", "Guest Mode", None, None, None, "off", {}),
    # Chores the house knows about (#145): the dishwasher's status makes a
    # chore when it reports `clean` (demo/run.py finishes its cycle once the
    # house is seeded), and Jamie's chores unlock screen time.
    (DISHWASHER, "Dishwasher", None, "enum", None, "running",
     {"options": ["standby", "running", "clean"]}),
    ("input_boolean.screen_time", "Screen time", None, None, None, "off", {}),
    ("script.goodnight", "Goodnight", None, None, None, "off", {}),
    ("sensor.solar_power", "Solar Power", None, "power", "W", "1840",
     {"state_class": "measurement"}),
    ("vacuum.downstairs", "Robot Vacuum", None, None, None, "docked", {"battery_level": 100}),
    # Alex's drive times (a Waze-style travel-time sensor per place): the morning
    # brief's commutes (demo/seed.py `_commutes`).
    ("sensor.alex_travel_time_office", "Alex to the office", None, "duration", "min", "18",
     {"state_class": "measurement"}),
    ("sensor.alex_travel_time_studio", "Alex to the studio", None, "duration", "min", "26",
     {"state_class": "measurement"}),
    ("sun.sun", "Sun", None, None, None, "above_horizon", {"elevation": 21.0}),
    # A made-up place: the demo house is nowhere in particular (0°, 0° is at sea).
    ("zone.home", "Home", None, None, None, "2",
     {"latitude": 0.0, "longitude": 0.0, "radius": 100}),
]

SENSOR_DOMAINS = ("sensor", "binary_sensor")

SHOPPING = ["Oat milk", "Bananas", "Coffee beans", "Birthday candles"]


#: The house's own time zone (the mock Home Assistant's, tests/doubles/mock_ha.py):
#: "Dinner at 7 PM" is 7 PM there, on every screen and on the e-ink boards.
HOUSE_ZONE = ZoneInfo("America/New_York")


def _events(today: date) -> dict[str, list[dict[str, Any]]]:
    def at(days: int, hour: int, minute: int = 0) -> str:
        moment = datetime.combine(today + timedelta(days=days), datetime.min.time()).replace(
            hour=hour, minute=minute, tzinfo=HOUSE_ZONE)
        return moment.isoformat()

    def event(uid: str, summary: str, start: str, end: str, location: str = "") -> dict[str, Any]:
        return {"uid": uid, "summary": summary, "start": start, "end": end,
                "description": "", "location": location}

    family = [
        event("f1", "Dentist (Sam)", at(0, 15, 30), at(0, 16, 15), "Main Street Clinic"),
        event("f2", "Dinner with the neighbors", at(0, 19), at(0, 21)),
        event("f3", "Trash out", (today + timedelta(days=1)).isoformat(),
              (today + timedelta(days=2)).isoformat()),
        event("f4", "Swimming lesson (Jamie)", at(1, 17), at(1, 18), "Leisure Center"),
        event("f5", "Book club", at(2, 20), at(2, 22)),
        event("f6", "Grandparents visit", (today + timedelta(days=5)).isoformat(),
              (today + timedelta(days=7)).isoformat()),
    ]
    school = [
        event("s1", "School trip: science museum", at(1, 9), at(1, 15)),
        event("s2", "Parents' evening", at(3, 18), at(3, 19, 30)),
    ]
    return {"calendar.family": family, "calendar.school": school}


def _forecasts(now: datetime) -> dict[tuple[str, str], list[dict[str, Any]]]:
    conditions = ["partlycloudy", "sunny", "rainy", "cloudy", "sunny", "partlycloudy", "rainy"]
    daily = [
        {"datetime": (now + timedelta(days=i)).replace(hour=12, minute=0, second=0,
                                                        microsecond=0).isoformat(),
         "condition": conditions[i], "temperature": 13 + (i % 3), "templow": 5 + (i % 2),
         "precipitation_probability": 60 if conditions[i] == "rainy" else 10}
        for i in range(7)
    ]
    hourly = [
        {"datetime": (now + timedelta(hours=i)).replace(minute=0, second=0,
                                                         microsecond=0).isoformat(),
         "condition": "partlycloudy" if i < 6 else "cloudy", "temperature": 12 - i // 4,
         "precipitation_probability": 10}
        for i in range(24)
    ]
    return {("weather.forecast_home", "daily"): daily, ("weather.forecast_home", "hourly"): hourly}


def build_demo_state(now: datetime | None = None) -> MockHAState:
    """The demo house's Home Assistant: areas, one device per room, entities."""
    now = now or datetime.now(UTC)
    areas = [{"area_id": a, "name": n, "floor_id": f, "aliases": []} for a, n, f in AREAS]
    # One sensor per room as a device. Lights and the rest stand alone: a light
    # on the same device as a motion sensor reads as the sensor's status LED
    # (core/window_plan.py), not as the room's lights.
    devices = [{"id": f"dev_{a}", "name": f"{n} Sensor", "name_by_user": None,
                "manufacturer": "Demo", "model": "Room Sensor", "area_id": a} for a, n, _ in AREAS]
    registry: list[dict[str, Any]] = []
    states: dict[str, dict[str, Any]] = {}
    stamp = now.isoformat()
    for entity_id, name, area, device_class, unit, state, attrs in ENTITIES:
        registry.append({
            "entity_id": entity_id, "unique_id": f"demo_{entity_id}",
            "platform": entity_id.split(".")[0], "name": None, "original_name": name,
            "device_id": f"dev_{area}" if area and entity_id.split(".")[0] in SENSOR_DOMAINS
            else None,
            "area_id": area,
            "device_class": None, "original_device_class": device_class,
            "unit_of_measurement": unit, "icon": None, "original_icon": None,
            "disabled_by": None, "hidden_by": None, "entity_category": None,
        })
        attributes = {"friendly_name": name, **attrs}
        if device_class:
            attributes["device_class"] = device_class
        if unit:
            attributes["unit_of_measurement"] = unit
        states[entity_id] = {"entity_id": entity_id, "state": state, "attributes": attributes,
                             "last_changed": stamp, "last_updated": stamp,
                             "context": {"id": "01", "parent_id": None, "user_id": None}}
    todo = [{"uid": f"t{i}", "summary": s, "status": "needs_action"}
            for i, s in enumerate(SHOPPING)]
    services = {
        "script": {"goodnight": {"name": "Goodnight", "description": "Lights off, doors locked."}},
        "light": {"turn_on": {}, "turn_off": {}, "toggle": {}},
        "switch": {"turn_on": {}, "turn_off": {}, "toggle": {}},
        "cover": {"open_cover": {}, "close_cover": {}, "set_cover_position": {}, "stop_cover": {}},
        "lock": {"lock": {}, "unlock": {}},
        "media_player": {"media_play": {}, "media_pause": {}, "media_play_pause": {},
                         "volume_set": {}, "turn_on": {}, "turn_off": {}},
        "notify": {"mobile_app_alex_phone": {}, "mobile_app_sam_phone": {}},
        "timer": {"start": {}, "cancel": {}, "finish": {}},
    }
    return MockHAState(
        states=states, entity_registry=registry, device_registry=devices, area_registry=areas,
        calendar_events=_events(now.astimezone(HOUSE_ZONE).date()), todo_items={"todo.shopping_list": todo},
        forecasts=_forecasts(now), services=services,
    )


def _targets(call: ServiceCall) -> list[str]:
    ids = call.target.get("entity_id") or call.service_data.get("entity_id") or []
    return [ids] if isinstance(ids, str) else list(ids)


def next_state(call: ServiceCall, current: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """What an entity reports after `call`, the way Home Assistant would; None: no change."""
    state, attrs = current["state"], dict(current["attributes"])
    service, data = call.service, call.service_data
    domain = current["entity_id"].split(".")[0]
    if service == "toggle":
        service = "turn_off" if state == "on" else "turn_on"
    if domain in ("light", "switch", "fan", "input_boolean") and service in ("turn_on", "turn_off"):
        if domain == "light":
            if service == "turn_on":
                attrs["brightness"] = int(data.get("brightness", attrs.get("brightness") or 200))
                if "brightness_pct" in data:
                    attrs["brightness"] = round(int(data["brightness_pct"]) * 255 / 100)
            else:
                attrs.pop("brightness", None)
        if domain == "fan":
            attrs["percentage"] = int(data.get("percentage", 50)) if service == "turn_on" else 0
        return ("on" if service == "turn_on" else "off"), attrs
    if domain == "cover":
        if service == "open_cover":
            attrs["current_position"] = 100
            return "open", attrs
        if service == "close_cover":
            attrs["current_position"] = 0
            return "closed", attrs
        if service == "set_cover_position":
            position = max(0, min(100, int(data.get("position", 0))))
            attrs["current_position"] = position
            return ("open" if position else "closed"), attrs
        return None
    if domain == "lock" and service in ("lock", "unlock"):
        return ("locked" if service == "lock" else "unlocked"), attrs
    if domain == "media_player":
        if service in ("media_play", "media_pause", "media_play_pause"):
            playing = service == "media_play" or (
                service == "media_play_pause" and state != "playing")
            return ("playing" if playing else "paused"), attrs
        if service == "volume_set":
            attrs["volume_level"] = float(data.get("volume_level", attrs.get("volume_level", 0.3)))
            return state, attrs
        if service in ("turn_on", "turn_off"):
            return ("on" if service == "turn_on" else "off"), attrs
        return None
    if domain == "climate" and service == "set_temperature" and "temperature" in data:
        attrs["temperature"] = float(data["temperature"])
        return state, attrs
    return None


#: The screens contract's scripts (packages/screens_contracts.yaml) and the
#: event each fires on Home Assistant's bus, which the server listens for
#: (backend alerts/house.py): `script.house_alert` raises or clears an alert on
#: the screens, `script.display` puts a camera or a message on them.
CONTRACT_SCRIPTS = {
    "house_alert": "homeframe_alert",
    "homeframe_alert": "homeframe_alert",
    "display": "homeframe_display",
    "homeframe_display": "homeframe_display",
}


def _seconds(value: Any) -> int:
    """A timer's duration ("0:20:00", "00:00:05" or seconds) in seconds."""
    if isinstance(value, int | float):
        return max(0, int(value))
    parts = [int(float(p)) for p in str(value or "0").split(":") if p.strip()]
    total = 0
    for part in parts:
        total = total * 60 + part
    return max(0, total)


def _clock(seconds: int) -> str:
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


#: The demo's own service (not Home Assistant's): somebody presses the doorbell.
#: A real doorbell's `event` entity takes the time of the press as its state.
RING_DOORBELL = ("demo", "ring_doorbell")
DOORBELL = "event.front_door_doorbell"


#: The demo's own service: the house as a US Home Assistant reports it (°F, mph,
#: inHg). The house is metric as it starts; the capture asks for this once, last,
#: so the server draws the e-ink boards a US visitor is shown (tools/demo/capture.py).
US_UNITS = ("demo", "us_units")
_SET_POINTS = ("temperature", "current_temperature", "target_temp_low", "target_temp_high",
               "min_temp", "max_temp")


def _fahrenheit(celsius: float) -> int:
    return round(celsius * 9 / 5 + 32)


async def us_units(mock: MockHA) -> None:
    metric = {entity_id for entity_id, current in mock.state.states.items()
              if (current.get("attributes") or {}).get("temperature_unit") == "°C"}
    for key, forecast in mock.state.forecasts.items():
        if key[0] not in metric:  # asked twice: already a US house
            continue
        mock.state.forecasts[key] = [
            {**entry, **{name: _fahrenheit(entry[name]) for name in ("temperature", "templow")
                         if isinstance(entry.get(name), (int, float))}}
            for entry in forecast]
    for entity_id, current in list(mock.state.states.items()):
        attrs = dict(current.get("attributes") or {})
        state = current["state"]
        domain = entity_id.split(".")[0]
        if domain == "weather" and attrs.get("temperature_unit") == "°C":
            attrs.update(temperature=_fahrenheit(attrs["temperature"]), temperature_unit="°F",
                         wind_speed=round(attrs.get("wind_speed", 0) / 1.609344),
                         wind_speed_unit="mph",
                         pressure=round(attrs.get("pressure", 1013) * 0.02953, 2),
                         pressure_unit="inHg")
        elif domain == "sensor" and attrs.get("unit_of_measurement") == "°C":
            state = str(_fahrenheit(float(state)))
            attrs["unit_of_measurement"] = "°F"
        elif domain == "climate" and not attrs.get("demo_us"):
            attrs.update({name: _fahrenheit(attrs[name]) for name in _SET_POINTS
                          if isinstance(attrs.get(name), (int, float))}, demo_us=True)
        else:
            continue
        await mock.set_state(entity_id, state, attrs)


async def ring_doorbell(mock: MockHA) -> None:
    current = mock.state.states.get(DOORBELL) or {"attributes": {}}
    attrs = {**current["attributes"], "event_type": "ring"}
    await mock.set_state(DOORBELL, datetime.now(UTC).isoformat(timespec="milliseconds"), attrs)


def react(mock: MockHA):
    """A service-call hook for `mock`: the house answers what it was asked."""
    running: dict[str, asyncio.Task] = {}

    async def timer(call: ServiceCall) -> None:
        # Home Assistant's timer helper: `active` while it runs, `idle` after,
        # and `timer.started` / `timer.finished` / `timer.cancelled` on the bus
        # (the server rings a wall when a Timer tile's timer finishes).
        for entity_id in _targets(call):
            current = mock.state.states.get(entity_id)
            if current is None:
                continue
            attrs = dict(current["attributes"])
            task = running.pop(entity_id, None)
            if task is not None and task is not asyncio.current_task():
                task.cancel()
            if call.service == "start":
                seconds = _seconds(call.service_data.get("duration") or attrs.get("duration"))
                ends = datetime.now(UTC) + timedelta(seconds=seconds)
                attrs.update(remaining=_clock(seconds), finishes_at=ends.isoformat())
                await mock.set_state(entity_id, "active", attrs)
                await mock.emit_event("timer.started", {"entity_id": entity_id})
                running[entity_id] = asyncio.get_running_loop().create_task(
                    _finish_later(entity_id, seconds))
            elif call.service in ("finish", "cancel"):
                attrs.pop("finishes_at", None)
                attrs["remaining"] = attrs.get("duration", "0:00:00")
                await mock.set_state(entity_id, "idle", attrs)
                event = "timer.finished" if call.service == "finish" else "timer.cancelled"
                await mock.emit_event(event, {"entity_id": entity_id})

    async def _finish_later(entity_id: str, seconds: int) -> None:
        await asyncio.sleep(seconds)
        running.pop(entity_id, None)
        await timer(ServiceCall("timer", "finish", {}, {"entity_id": entity_id}))

    async def on_call(call: ServiceCall) -> None:
        if call.domain == "todo":
            await _todo(mock, call)
            return
        if call.domain == "script" and call.service in CONTRACT_SCRIPTS:
            await mock.emit_event(CONTRACT_SCRIPTS[call.service], dict(call.service_data))
            return
        if call.domain == "timer":
            await timer(call)
            return
        if (call.domain, call.service) == US_UNITS:
            await us_units(mock)
            return
        if (call.domain, call.service) == RING_DOORBELL:
            await ring_doorbell(mock)
            return
        for entity_id in _targets(call):
            current = mock.state.states.get(entity_id)
            if current is None:
                continue
            changed = next_state(call, current)
            if changed is not None:
                await mock.set_state(entity_id, changed[0], changed[1])

    return on_call


async def _todo(mock: MockHA, call: ServiceCall) -> None:
    for entity_id in _targets(call):
        items = mock.state.todo_items.setdefault(entity_id, [])
        if call.service == "add_item" and call.service_data.get("item"):
            items.append({"uid": f"t{len(items) + 100}", "summary": str(call.service_data["item"]),
                          "status": "needs_action"})
        elif call.service == "update_item":
            wanted = call.service_data.get("item")
            for item in items:
                if wanted in (item["uid"], item["summary"]):
                    item["status"] = call.service_data.get("status", item["status"])
                    item["summary"] = call.service_data.get("rename", item["summary"])
        elif call.service == "remove_item":
            gone = call.service_data.get("item")
            gone = gone if isinstance(gone, list) else [gone]
            items[:] = [i for i in items if i["uid"] not in gone and i["summary"] not in gone]
        else:
            continue
        open_count = sum(1 for item in items if item["status"] == "needs_action")
        await mock.set_state(entity_id, str(open_count))
