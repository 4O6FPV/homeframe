"""A realistic multi-area house for the mock Home Assistant (mock_ha.py)."""

from __future__ import annotations

from typing import Any

from tests.doubles.mock_ha import MockHAState


def build_house_state() -> MockHAState:
    """A newcomer's house, shaped like a real one: seven areas over two floors,
    devices in them, a light group, scenes per room, a Cast speaker and a
    Music Assistant one, a TV, blinds, a thermostat, a fan, a kitchen timer, a
    front door lock and contact, a garage door, two people, the weather, two
    calendars, a shopping list, a Frigate camera and a Plex player. What the
    starter boards, the "What do you have?" checklist and the first-run crawl
    are tested against (tools/admincrawl `firstrun`). Demo names only.
    """
    areas = [
        {"area_id": aid, "name": name, "floor_id": floor, "aliases": []}
        for aid, name, floor in (
            ("kitchen", "Kitchen", "ground"),
            ("living_room", "Living Room", "ground"),
            ("hallway", "Hallway", "ground"),
            ("garage", "Garage", "ground"),
            ("primary_bedroom", "Primary Bedroom", "upstairs"),
            ("kids_room", "Kids' Room", "upstairs"),
            ("office", "Office", "upstairs"),
        )
    ]
    devices: list[dict[str, Any]] = []
    entity_registry: list[dict[str, Any]] = []
    states: dict[str, dict[str, Any]] = {}

    def device(dev_id: str, name: str, area: str | None, maker: str, model: str) -> str:
        devices.append(
            {
                "id": dev_id,
                "name": name,
                "name_by_user": None,
                "manufacturer": maker,
                "model": model,
                "area_id": area,
            }
        )
        return dev_id

    def add(
        eid: str,
        name: str,
        state: str,
        /,
        *,
        area: str | None = None,
        dev: str | None = None,
        platform: str | None = None,
        device_class: str | None = None,
        **attrs: Any,
    ) -> None:
        entity_registry.append(
            {
                "entity_id": eid,
                "unique_id": f"uid_{eid}",
                "platform": platform or eid.split(".")[0],
                "name": None,
                "original_name": name,
                "device_id": dev,
                "area_id": area,
                "device_class": None,
                "original_device_class": device_class,
                "unit_of_measurement": attrs.get("unit_of_measurement"),
                "icon": None,
                "original_icon": None,
                "disabled_by": None,
                "hidden_by": None,
                "entity_category": None,
            }
        )
        attributes = {"friendly_name": name, **attrs}
        if device_class:
            attributes["device_class"] = device_class
        states[eid] = {
            "entity_id": eid,
            "state": state,
            "attributes": attributes,
            "last_changed": "2025-07-25T12:00:00+00:00",
            "last_updated": "2025-07-25T12:00:00+00:00",
            "context": {"id": "01", "parent_id": None, "user_id": None},
        }

    dimmable = {
        "brightness": 180,
        "color_mode": "brightness",
        "supported_color_modes": ["brightness"],
    }
    # Kitchen: two lights behind a group, scenes, a timer, a Cast speaker, a blind.
    k = device("dev_kitchen_hue", "Kitchen lights", "kitchen", "Signify", "Hue bridge")
    add(
        "light.kitchen_ceiling",
        "Kitchen Ceiling",
        "on",
        area="kitchen",
        dev=k,
        platform="hue",
        **dimmable,
    )
    add("light.kitchen_island", "Kitchen Island", "off", area="kitchen", dev=k, platform="hue")
    add(
        "light.kitchen",
        "Kitchen",
        "on",
        area="kitchen",
        platform="hue",
        entity_id=["light.kitchen_ceiling", "light.kitchen_island"],
        **dimmable,
    )
    add("scene.kitchen_bright", "Kitchen Bright", "scening", area="kitchen", platform="hue")
    add("scene.kitchen_relax", "Kitchen Relax", "scening", area="kitchen", platform="hue")
    add("timer.kitchen_timer", "Kitchen timer", "idle", area="kitchen", duration="0:10:00")
    add(
        "media_player.kitchen_speaker",
        "Kitchen speaker",
        "idle",
        area="kitchen",
        dev=device("dev_kitchen_nest", "Kitchen speaker", "kitchen", "Google", "Nest Audio"),
        platform="cast",
        device_class="speaker",
        volume_level=0.3,
    )
    add(
        "cover.kitchen_blind",
        "Kitchen Blind",
        "open",
        area="kitchen",
        platform="somfy",
        device_class="blind",
        current_position=100,
    )
    # Living room: lamps, scenes, a TV, a Sonos, shades, the thermostat.
    add(
        "light.living_room_lamp",
        "Living Room Lamp",
        "on",
        area="living_room",
        platform="hue",
        **dimmable,
    )
    add(
        "light.living_room_ceiling",
        "Living Room Ceiling",
        "off",
        area="living_room",
        platform="hue",
    )
    add(
        "scene.living_room_movie",
        "Living Room Movie",
        "scening",
        area="living_room",
        platform="hue",
    )
    add(
        "scene.living_room_relax",
        "Living Room Relax",
        "scening",
        area="living_room",
        platform="hue",
    )
    add(
        "media_player.living_room_tv",
        "Living Room TV",
        "on",
        area="living_room",
        dev=device(
            "dev_living_tv", "Living Room TV", "living_room", "Google", "Chromecast with Google TV"
        ),
        platform="androidtv_remote",
        device_class="tv",
        app_name="YouTube",
    )
    add(
        "media_player.living_room_sonos",
        "Living Room Sonos",
        "paused",
        area="living_room",
        platform="sonos",
        volume_level=0.25,
        media_title="Morning Jazz",
    )
    add(
        "cover.living_room_shades",
        "Living Room Shades",
        "closed",
        area="living_room",
        platform="somfy",
        device_class="shade",
        current_position=0,
    )
    add(
        "climate.thermostat",
        "Thermostat",
        "heat",
        area="living_room",
        platform="ecobee",
        temperature=69,
        current_temperature=68,
        hvac_modes=["off", "heat", "cool", "heat_cool"],
    )
    # Hallway: a light, the front door's lock and contact.
    add("light.hallway", "Hallway", "off", area="hallway", platform="zha")
    add("lock.front_door", "Front Door", "locked", area="hallway", platform="zwave_js")
    add(
        "binary_sensor.front_door_contact",
        "Front Door",
        "off",
        area="hallway",
        platform="zwave_js",
        device_class="door",
    )
    # Garage: the door (a door, never a starter tile).
    add(
        "cover.garage_door",
        "Garage Door",
        "closed",
        area="garage",
        platform="ratgdo",
        device_class="garage",
    )
    add("light.garage", "Garage", "off", area="garage", platform="shelly")
    # Primary bedroom: a lamp, the ceiling fan, blackout blinds, scenes.
    add(
        "light.bedroom_lamp",
        "Bedroom Lamp",
        "off",
        area="primary_bedroom",
        platform="hue",
        **dimmable,
    )
    add(
        "fan.bedroom_ceiling",
        "Bedroom Ceiling Fan",
        "off",
        area="primary_bedroom",
        platform="bond",
        percentage=0,
    )
    add(
        "cover.bedroom_blackout",
        "Bedroom Blackout",
        "open",
        area="primary_bedroom",
        platform="somfy",
        device_class="blind",
        current_position=100,
    )
    add(
        "scene.primary_bedroom_read",
        "Primary Bedroom Read",
        "scening",
        area="primary_bedroom",
        platform="hue",
    )
    add(
        "scene.primary_bedroom_nightlight",
        "Primary Bedroom Nightlight",
        "scening",
        area="primary_bedroom",
        platform="hue",
    )
    # Kids' room and office.
    add("light.kids_room", "Kids' Room", "off", area="kids_room", platform="hue")
    add("light.office_desk", "Office Desk", "on", area="office", platform="hue", **dimmable)
    add(
        "media_player.office_speaker",
        "Office speaker",
        "idle",
        area="office",
        platform="music_assistant",
        mass_player_type="player",
    )
    # The house: people, weather, calendars, a list, a camera, Plex, the sun.
    add("person.alex", "Alex", "home", platform="person")
    add("person.sam", "Sam", "not_home", platform="person")
    add(
        "weather.forecast_home",
        "Forecast Home",
        "partlycloudy",
        platform="met",
        temperature=61,
        humidity=72,
        temperature_unit="°F",
    )
    add("calendar.family", "Family", "off", platform="google")
    add("calendar.holidays", "Holidays", "off", platform="holiday")
    add("todo.shopping_list", "Shopping List", "3", platform="shopping_list")
    add("camera.front_door", "Front Door", "recording", platform="frigate")
    add("media_player.plex_living_room", "Plex (Living Room TV)", "idle", platform="plex")
    add(
        "sun.sun",
        "Sun",
        "above_horizon",
        platform="sun",
        next_dawn="2025-07-26T10:12:00+00:00",
        next_dusk="2025-07-26T00:48:00+00:00",
        elevation=42.1,
    )
    add("zone.home", "Home", "1", platform="zone", latitude=51.5, longitude=-0.12, radius=100)
    return MockHAState(
        states=states, entity_registry=entity_registry, device_registry=devices, area_registry=areas
    )
