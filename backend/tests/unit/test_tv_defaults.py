"""A new TV starts from what the house has, not from this house's code (Phase 6).

Its room's lights, speaker, thermostat and controls come from Home Assistant's
areas; calendars and weather from HA's entities; its cameras, and the addresses
to reach them, from the Frigate connection each time a config is sent.
Or it copies another TV and takes only its own room's bits from the house.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeframe.tv import config, defaults


def _entity(
    entity_id: str,
    area: str | None = "office",
    *,
    platform: str = "",
    category: str | None = None,
    name: str = "",
    device_class: str | None = None,
    entry: str = "",
):
    return SimpleNamespace(
        entity_id=entity_id,
        domain=entity_id.split(".")[0],
        area_id=area,
        platform=platform,
        config_entry_id=entry,
        entity_category=category,
        name=name or entity_id,
        device_class=device_class,
    )


class FakeRegistry:
    is_synced = True

    def __init__(self, entities):
        self.entities = entities

    def entities_in_area(self, area):
        return [e for e in self.entities if e.area_id == area]

    def search(self, *, domains=None, **_):
        return [e for e in self.entities if not domains or e.domain in domains]


class FakeFrigate:
    async def cameras(self):
        return [SimpleNamespace(name="porch"), SimpleNamespace(name="yard")]


def _ctx(entities, frigate_url="http://nvr.lan:5000"):
    connection = SimpleNamespace(base_url=frigate_url) if frigate_url else None
    return SimpleNamespace(
        registry=FakeRegistry(entities),
        frigate_config=SimpleNamespace(get=lambda: connection),
        frigate=FakeFrigate(),
    )


HOUSE = [
    _entity("light.desk_lamp"),
    _entity("light.ceiling"),
    _entity("light.status_led", category="config"),
    _entity("media_player.office_tv"),
    _entity("media_player.office_speaker", platform="music_assistant"),
    _entity("climate.upstairs"),
    _entity("fan.office_fan"),
    _entity("light.kitchen", area="kitchen"),
    _entity("calendar.family", area=None),
    _entity("calendar.work", area=None),
    _entity("weather.home", area=None),
]


def test_a_new_tv_reads_its_room_and_the_house() -> None:
    cfg = config.default_config("office", asyncio.run(defaults.gather(_ctx(HOUSE), "office")))

    assert cfg["room_lights"] == ["light.ceiling", "light.desk_lamp"]
    assert cfg["music_player"] == "media_player.office_speaker"
    assert cfg["climate_entity"] == "climate.upstairs"
    assert cfg["quick_controls"] == ["light.ceiling", "light.desk_lamp", "fan.office_fan"]
    assert [a["action"] for a in cfg["quick_actions"]] == ["lights_toggle"]
    assert (cfg["calendars"], cfg["weather_entity"]) == (
        ["calendar.family", "calendar.work"],
        "weather.home",
    )
    assert (cfg["cameras_mode"], cfg["cameras"]) == ("all", []), "Frigate's, followed when sent"
    for key in config.FROM_FRIGATE:
        assert key not in cfg, "worked out when sent, so it follows Frigate"


def test_a_house_with_nothing_yet_gets_an_empty_but_working_config() -> None:
    cfg = config.default_config(
        "garage", asyncio.run(defaults.gather(_ctx([], frigate_url=None), "garage"))
    )

    for key in ("room_lights", "quick_actions", "quick_controls", "cameras", "calendars"):
        assert cfg[key] == []
    assert (cfg["music_player"], cfg["weather_entity"]) == ("", "")
    assert cfg["layout"] in config.LAYOUTS


def test_no_household_values_are_built_in() -> None:
    text = repr(config.default_config("office"))
    for word in ("192.168", "192.0.2", "alex", "person.", "calendar.family", "main_floor"):
        assert word not in text.lower()


def test_a_copy_keeps_the_settings_and_takes_its_own_rooms_bits() -> None:
    office = config.default_config("office", asyncio.run(defaults.gather(_ctx(HOUSE), "office")))
    office.update({"theme": "warm", "favorites": [{"package": "a.b", "icon": "glyph"}]})

    garage = config.copied_config(office, asyncio.run(defaults.gather(_ctx(HOUSE), "garage")))

    assert garage["theme"] == "warm" and garage["favorites"] == office["favorites"]
    assert (garage["cameras_mode"], garage["cameras"]) == ("all", [])
    assert (garage["room_lights"], garage["music_player"], garage["quick_actions"]) == ([], "", [])


# --- the house's entities by role (what the info lines read) ----------------------

HOME = [
    _entity("person.ann", None),
    _entity("person.bo", None),
    _entity("lock.back_door", None),
    _entity("lock.porch", None, name="Front Porch Lock"),
    _entity("cover.bay", None, device_class="garage"),
    _entity("cover.blinds", None, device_class="shade"),
    _entity("input_datetime.alarm_ann", None),
    _entity("input_datetime.alarm_shared", None),
    _entity("input_datetime.pets_fed", None),
    _entity("input_number.packages_waiting", None),
    _entity("input_boolean.guest_mode", None),
    _entity("input_boolean.guest_wifi", None),
    _entity("sensor.homeframe_den_tv", None),
    _entity("sensor.homeframe_attic_tv", None),
    _entity("timer.homeframe_bedtime", None),
]


def test_only_what_needs_no_guess_is_found_in_home_assistant() -> None:
    found = defaults.house_entities(FakeRegistry(HOME))

    assert found["people"] == ["person.ann", "person.bo"]
    assert found["garage_door"] == "cover.bay", "a cover Home Assistant calls a garage door"
    # Two locks: which is the front door is a guess, so it is a suggestion only.
    assert "front_lock" not in found
    for role in ("alarms", "pets_fed", "packages", "guest_mode", "quick_timer", "tv_rooms"):
        assert role not in found, role


def test_the_names_suggest_the_rest_for_the_editor() -> None:
    suggested = defaults.suggested_entities(FakeRegistry(HOME))

    assert suggested["front_lock"] == "lock.porch", "a lock called front, before the first one"
    assert suggested["alarms"] == ["input_datetime.alarm_ann", "input_datetime.alarm_shared"]
    assert (suggested["pets_fed"], suggested["packages"]) == (
        "input_datetime.pets_fed",
        "input_number.packages_waiting",
    )
    assert "guest_mode" not in suggested, "two guest switches: not obvious, left to the editor"
    # Homeframe ships no Goodnight countdowns: what a house calls its own is set in the editor.
    for role in ("leave_by", "car", "travel", "plex_new", "room_lights_map", "bedtime"):
        assert role not in suggested


def test_the_house_s_one_lock_is_its_front_door() -> None:
    assert defaults.house_entities(FakeRegistry([_entity("lock.a", None)])) == {
        "front_lock": "lock.a"}
    two = FakeRegistry([_entity("lock.b", None), _entity("lock.a", None)])
    assert defaults.house_entities(two) == {}
    assert defaults.suggested_entities(two)["front_lock"] == "lock.a"


def test_nothing_is_found_before_home_assistant_has_synced() -> None:
    registry = FakeRegistry(HOME)
    registry.is_synced = False
    assert defaults.house_entities(registry) == {}
    assert defaults.house_entities(None) == {}


def test_a_new_tv_starts_with_the_found_entities() -> None:
    cfg = config.default_config("office", asyncio.run(defaults.gather(_ctx(HOME), "office")))
    assert cfg["entities"]["people"] == ["person.ann", "person.bo"]


def test_the_roles_a_tv_has_not_set_come_from_home_assistant_when_sent() -> None:
    found = defaults.house_entities(FakeRegistry(HOME))
    stored = {
        "people": ["person.ann"],
        "front_lock": "",
        "car": {"name": "Zippy", "range": "sensor.range"},
    }

    sent = config.effective_entities(stored, found)

    assert sent["people"] == ["person.ann"], "set: kept"
    assert sent["front_lock"] == "", "cleared: stays cleared"
    assert sent["garage_door"] == "cover.bay", "not set: found"
    assert sent["car"] == {
        "name": "Zippy",
        "range": "sensor.range",
        "level": "",
        "cable": "",
        "charging": "",
    }
    assert sent["command_sensor"] == "", "no command sensor unless the house has one"
    assert set(sent) == set(config.ENTITY_ROLES), "every role, so the TV parses one shape"
    # a TV made before the roles existed reads what HA has
    assert config.effective_entities(None, found)["people"] == ["person.ann", "person.bo"]


def test_entity_roles_are_kept_in_the_shape_the_tv_parses() -> None:
    clean = config.normalize_entities(
        {
            "people": "person.ann",  # one id where a list goes
            "alarms": ["input_datetime.a", 7, "", "input_datetime.a"],
            "leave_by": [
                "sensor.bo_leave_by",
                {"sensor": "", "name": "x"},
                {"sensor": "sensor.c", "name": " Cy "},
            ],
            "front_lock": "not an id",
            "names": {"lock.porch": "Porch", "x": None},
            "bedtime": "timer.x",
            "unknown_role": "sensor.x",
        }
    )
    assert clean["people"] == ["person.ann"]
    assert clean["alarms"] == ["input_datetime.a"]
    assert [entry["sensor"] for entry in clean["leave_by"]] == ["sensor.bo_leave_by", "sensor.c"]
    assert clean["leave_by"][1]["name"] == "Cy"
    assert clean["front_lock"] == "" and clean["names"] == {"lock.porch": "Porch"}
    assert clean["bedtime"] == {"timer": "", "lights_off_timer": "", "room": ""}
    assert "unknown_role" not in clean


def test_an_editor_patch_stores_only_the_roles_it_names() -> None:
    cfg = config.merge({"layout": "frame"}, {"entities": {"people": ["person.ann"], "bogus": 1}})
    assert cfg["entities"] == {"people": ["person.ann"]}


# --- the settings read from Home Assistant each time a config is sent ---------------

MUSIC = [
    _entity("media_player.den_speaker", "den", platform="music_assistant", entry="ma1"),
    _entity("media_player.attic_speaker", "attic", platform="music_assistant", entry="ma1"),
    _entity("media_player.den_tv", "den", platform="androidtv"),
    _entity("assist_satellite.den_voice", "den", platform="esphome"),
]


def test_a_room_reads_its_music_and_voice_from_home_assistant() -> None:
    den = defaults.room_settings(FakeRegistry(MUSIC), "den")
    assert den == {
        "music_players": ["media_player.attic_speaker", "media_player.den_speaker"],
        "ma_entry": "ma1",
        "voice_search": True,
    }
    assert defaults.room_settings(FakeRegistry(MUSIC), "attic")["voice_search"] is False
    # No Music Assistant, no voice assistant: nothing to play on, no microphone button.
    assert defaults.room_settings(FakeRegistry([]), "den") == {
        "music_players": [],
        "ma_entry": "",
        "voice_search": False,
    }
    unsynced = FakeRegistry(MUSIC)
    unsynced.is_synced = False
    assert defaults.room_settings(unsynced, "den") == {}


def test_a_setting_the_tv_has_made_its_own_is_not_rediscovered() -> None:
    found = defaults.room_settings(FakeRegistry(MUSIC), "den")
    stored = {"music_players": [], "voice_search": False, "layout": "frame"}

    sent = config.effective_settings(stored, found)

    assert sent["music_players"] == [], "cleared: stays cleared"
    assert sent["voice_search"] is False
    assert sent["ma_entry"] == "ma1", "not set: found"
    assert config.effective_settings({}, {"layout": "panel"}) == {
        "camera_stream_base": "", "camera_snapshot_base": "", "camera_message": "",
        "camera_message_key": "",
    }, "only the found settings"


def test_every_tv_reaches_frigate_at_its_connections_address() -> None:
    """A TV's camera addresses follow the Frigate connection, whenever the TV was
    made: the ones made before stored an empty address, which is no address."""
    found = defaults.camera_addresses(_ctx([]).frigate_config)
    assert found == {"camera_snapshot_base": "http://nvr.lan:5000/api",
                     "camera_stream_base": "rtsp://nvr.lan:8554", "camera_message": "",
                     "camera_message_key": ""}

    old_tv = {"camera_snapshot_base": "", "camera_stream_base": "", "layout": "frame"}
    assert {k: config.effective_settings(old_tv, found)[k] for k in found} == found
    assert {k: config.effective_settings({}, found)[k] for k in found} == found

    own = {"camera_snapshot_base": "http://cams.example/api"}
    sent = config.effective_settings(own, found)
    assert sent["camera_snapshot_base"] == "http://cams.example/api", "the TV's own wins"
    assert sent["camera_stream_base"] == "rtsp://nvr.lan:8554"


def test_without_frigate_a_tv_is_sent_no_camera_address() -> None:
    found = defaults.camera_addresses(_ctx([], frigate_url=None).frigate_config)
    assert found == {"camera_snapshot_base": "", "camera_stream_base": "",
                     "camera_message": defaults.NO_FRIGATE_MESSAGE,
                     "camera_message_key": "no_frigate"}
    assert defaults.camera_addresses(None) == found
    sent = config.effective_settings({}, found)
    assert (sent["camera_snapshot_base"], sent["camera_stream_base"]) == ("", "")
    assert sent["camera_message"].startswith("Cameras need Frigate")
    # The key a TV words in its own language (#240); none with an address of its own.
    assert sent["camera_message_key"] == "no_frigate"
    own = config.effective_settings({"camera_stream_base": "rtsp://cams.example"}, found)
    assert (own["camera_message"], own["camera_message_key"]) == ("", "")


def test_go2rtcs_login_and_port_reach_the_tvs_and_a_signed_in_frigate_goes_through_us():
    store = SimpleNamespace(
        get=lambda: SimpleNamespace(base_url="http://nvr.lan:5000"),
        rtsp_port=lambda: 18554, rtsp_credentials=lambda: ("tv", "p@ss word"),
        credentials=lambda: ("admin", "secret"),
    )
    found = defaults.camera_addresses(store)
    assert found["camera_stream_base"] == "rtsp://tv:p%40ss%20word@nvr.lan:18554"
    assert found["camera_snapshot_base"] == defaults.TV_FRIGATE_PATH


def test_found_settings_carry_the_camera_addresses_before_the_registry_loads(
    monkeypatch,
) -> None:
    unsynced = FakeRegistry(list(MUSIC))
    unsynced.is_synced = False
    monkeypatch.setattr(defaults, "_registry", unsynced)
    monkeypatch.setattr(defaults, "_frigate_config", _ctx([]).frigate_config)
    assert defaults.found_settings("den") == {
        "camera_snapshot_base": "http://nvr.lan:5000/api",
        "camera_stream_base": "rtsp://nvr.lan:8554",
        "camera_message": "",
        "camera_message_key": "",
    }


def test_a_new_tv_has_no_morning_expectations() -> None:
    cfg = config.default_config("office")
    assert cfg["morning_check"] == {"expected": "", "off_after": False}
    assert cfg["goodnight_now"] is False
    for key in config.DISCOVERED:
        assert key not in cfg, "read from Home Assistant until the TV sets it"


def test_a_tv_sent_its_config_before_the_registry_loaded_gets_it_again(monkeypatch) -> None:
    """After a restart a TV can connect before HA's registry has loaded, and be sent no
    Music Assistant entry and no voice search; once it loads, the TV is sent them."""
    from homeframe.tv import tvs

    registry = FakeRegistry(list(MUSIC))
    registry.is_synced = False
    rows = [
        {"id": "den-tv", "room": "den", "config": "{}"},
        {"id": "attic-tv", "room": "attic", "config": "{}"},
        {"id": "off-tv", "room": "den", "config": "{}"},
    ]
    pushed: list[str] = []

    async def push(tv_id: str) -> bool:
        pushed.append(tv_id)
        return True

    monkeypatch.setattr(defaults, "_registry", registry)
    monkeypatch.setattr(tvs, "_found_seen", {})
    monkeypatch.setattr(tvs.db, "q", lambda *_: rows)
    monkeypatch.setattr(tvs.hub, "online", lambda tv_id: tv_id != "off-tv")
    monkeypatch.setattr(tvs, "push_config", push)

    assert asyncio.run(tvs.push_found_changes()) == [], "nothing found yet: nothing to send"

    registry.is_synced = True
    assert asyncio.run(tvs.push_found_changes()) == ["den-tv", "attic-tv"]
    assert asyncio.run(tvs.push_found_changes()) == [], "a reconnect with nothing new"

    # A voice assistant added in the attic: only the attic's TV is sent its config.
    registry.entities.append(_entity("assist_satellite.attic_voice", "attic"))
    assert asyncio.run(tvs.push_found_changes()) == ["attic-tv"]
    assert pushed == ["den-tv", "attic-tv", "attic-tv"]


def test_the_morning_and_night_notes_are_a_tvs_own_and_bounded() -> None:
    import pytest

    from homeframe.core.errors import Invalid

    cfg = config.default_config("office")
    assert cfg["morning_notes"] == [] and cfg["night_notes"] == [], "empty: the app's own"

    out = config.merge(cfg, {"morning_notes": ["  Have a good one.  ", "", "Hi {pets}."]})
    assert out["morning_notes"] == ["Have a good one.", "Hi {pets}."]
    assert config.merge(out, {"morning_notes": None})["morning_notes"] == []
    assert config.merge(cfg, {"layout": "panel"})["night_notes"] == []

    for bad in (["x" * 201], ["n"] * 51, "Sleep well.", [3]):
        with pytest.raises(Invalid):
            config.merge(cfg, {"night_notes": bad})
