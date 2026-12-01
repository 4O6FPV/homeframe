"""What every window carries: the doors a wall can act on."""

from homeframe.core.window_plan import house_context


def _s(state: str, **attributes) -> dict:
    return {"state": state, "attributes": attributes}


def test_a_garage_door_opens_and_its_openers_remote_lockout_is_not_a_lock() -> None:
    """ratgdo exposes the door (a cover) and a lock that only locks out its remotes.
    Under Locks that read as "Garage Door  Unlock" (2026-10-28)."""
    states = {
        "lock.front_door_lock": _s("locked"),
        "lock.garage_door_lock": _s("locked"),
        "cover.garage_door": _s("closed"),
        "cover.kitchen_blind": _s("open", device_class="blind"),
    }
    locks = house_context(states, [])["locks"]
    assert locks["entities"] == ["lock.front_door_lock", "cover.garage_door"]
    # Still the house's switch for the remotes, as the old boards had it.
    assert locks["lockouts"] == {"entities": ["lock.garage_door_lock"]}


def test_every_thermostat_but_a_cars_is_in_heating_and_cooling() -> None:
    from types import SimpleNamespace

    states = {
        "climate.main_floor": _s("heat"),
        "climate.kitchen_window_air_conditioner": _s("off"),
        "climate.car_climate": _s("off"),
    }
    registry = {
        "climate.car_climate": SimpleNamespace(
            platform="tesla_fleet", device_id="car", device_class=None, area_id=None
        )
    }
    assert house_context(states, [], registry)["climate"] == {
        "entities": ["climate.kitchen_window_air_conditioner", "climate.main_floor"]
    }


def test_each_persons_phone_battery_is_found_from_the_tracker_they_follow() -> None:
    from types import SimpleNamespace

    def reg(device: str, cls: str | None = None) -> SimpleNamespace:
        return SimpleNamespace(
            platform="mobile_app", device_id=device, device_class=cls, area_id=None
        )

    states = {
        "person.alex": _s("home", device_trackers=["device_tracker.alexs_iphone"]),
        "person.sam": _s("home", device_trackers=["device_tracker.sams_phone"]),
        "person.guest": _s("not_home"),
        "device_tracker.alexs_iphone": _s("home"),
        "sensor.alexs_iphone_battery_level": _s("80", device_class="battery"),
        "sensor.alexs_iphone_battery_state": _s("Charging"),
        "sensor.sams_phone_battery_level": _s("70"),
    }
    registry = {
        "device_tracker.alexs_iphone": reg("g"),
        "sensor.alexs_iphone_battery_level": reg("g", "battery"),
        "sensor.alexs_iphone_battery_state": reg("g"),
    }
    # By device for Alex; by the tracker's name for Sam, who is not in the registry.
    assert house_context(states, [], registry)["people"] == {
        "entities": ["person.alex", "person.guest", "person.sam"],
        "phones": [
            {"person": "person.alex", "entity": "sensor.alexs_iphone_battery_level"},
            {"person": "person.sam", "entity": "sensor.sams_phone_battery_level"},
        ],
    }


def test_door_and_gate_contacts_come_too_but_not_a_cars_or_a_debounced_copy() -> None:
    from types import SimpleNamespace

    states = {
        "lock.front_door_lock": _s("locked"),
        "binary_sensor.back_gate_sensor_door": _s("off", device_class="door"),
        "binary_sensor.front_gate_open_debounced": _s("off", device_class="door"),
        "binary_sensor.car_front_driver_door": _s("off", device_class="door"),
        "binary_sensor.kitchen_motion": _s("off", device_class="motion"),
    }
    registry = {
        "binary_sensor.car_front_driver_door": SimpleNamespace(
            platform="tesla_fleet", device_id="car", device_class=None, area_id=None
        )
    }
    assert house_context(states, [], registry)["locks"]["entities"] == [
        "lock.front_door_lock",
        "binary_sensor.back_gate_sensor_door",
    ]


def test_without_a_garage_door_every_lock_stays() -> None:
    states = {"lock.front_door_lock": _s("locked"), "lock.garage_side_door": _s("locked")}
    assert house_context(states, [])["locks"]["entities"] == [
        "lock.front_door_lock",
        "lock.garage_side_door",
    ]


def test_the_directory_puts_each_speaker_in_its_room_and_names_the_cameras() -> None:
    from homeframe.core.window_plan import house_directory

    ma = {"mass_player_type": "player"}
    states = {
        "media_player.kitchen": _s("idle", friendly_name="Kitchen", **ma),
        "media_player.office_3": _s("idle", friendly_name="Office Speaker", **ma),
        "media_player.whole_house": _s("idle", mass_player_type="group"),
        "media_player.smart_tv": _s("idle", friendly_name="Smart TV", **ma),
    }
    out = house_directory(
        states,
        {},
        {"kitchen": "Kitchen", "office": "Office"},
        ["frontdoor", "front_porch"],
        {"frontdoor": "Patio", "front_porch": "Front door"},
    )
    assert out["rooms"] == [
        {"id": "kitchen", "name": "Kitchen", "speakers": ["media_player.kitchen"]},
        {"id": "office", "name": "Office", "speakers": ["media_player.office_3"]},
    ]
    assert out["cameras"] == [
        {"camera": "frontdoor", "label": "Patio"},
        {"camera": "front_porch", "label": "Front door"},
    ]


def test_a_house_without_home_assistant_gets_its_own_calendars_weather_and_list() -> None:
    """Homeframe's own sources (standalone/): the window names them like Home Assistant's."""
    from homeframe.core.window_plan import house_context

    local = {
        "weather.homeframe": {"state": "rainy", "attributes": {}},
        "calendar.homeframe_family": {"state": "off", "attributes": {"on_screens": True}},
        "calendar.homeframe_work": {"state": "off", "attributes": {"on_screens": False}},
        "todo.homeframe_shopping": {"state": "0", "attributes": {}},
    }
    context = house_context(local, [])
    assert context["weather"] == {"entity": "weather.homeframe"}
    assert context["calendars"] == ["calendar.homeframe_family"]
    assert context["todo"] == "todo.homeframe_shopping"

    # Beside Home Assistant: its weather and list first, both calendars' kinds.
    beside = {**local, "weather.home": {"state": "sunny", "attributes": {}},
              "calendar.family": {"state": "off", "attributes": {}},
              "todo.shopping_list": {"state": "0", "attributes": {}}}
    context = house_context(beside, [])
    assert context["weather"] == {"entity": "weather.home"}
    assert context["calendars"] == ["calendar.family", "calendar.homeframe_family"]
    assert "todo" not in context
