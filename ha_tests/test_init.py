"""Loading a Homeframe: the devices, the entities it does and does not make, diagnostics."""

from __future__ import annotations

from .conftest import device_for

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.homeframe.const import CONF_TOKEN, DOMAIN
from custom_components.homeframe.entity import device_name
from custom_components.homeframe.diagnostics import async_get_config_entry_diagnostics
from .harness import AiohttpClientMocker, MockConfigEntry

from .conftest import SERVER_ID, TOKEN, URL


async def test_a_device_per_screen_under_the_server(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    assert loaded_entry.state is ConfigEntryState.LOADED
    devices = dr.async_get(hass)
    server = device_for(devices, (DOMAIN, SERVER_ID), loaded_entry.entry_id)
    assert server is not None and server.model == "Homeframe server"
    for screen_id, model in (("kitchen", "Wall screen"), ("hall-tablet", "Tablet"), ("tv:lounge-tv", "TV")):
        device = device_for(devices, (DOMAIN, f"{SERVER_ID}:{screen_id}"), loaded_entry.entry_id)
        assert device is not None, screen_id
        assert device.model == model
        assert device.via_device_id == server.id


async def test_entities_only_where_mqtt_does_not_already_have_them(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    entities = er.async_get(hass)
    unique_ids = {
        entry.unique_id
        for entry in er.async_entries_for_config_entry(entities, loaded_entry.entry_id)
    }
    assert unique_ids == {
        f"{SERVER_ID}:hall-tablet:online",
        f"{SERVER_ID}:hall-tablet:screen",
        f"{SERVER_ID}:tv:lounge-tv:online",
        f"{SERVER_ID}:tv:lounge-tv:activity",
        # The scoped voice agent for Kid and Guest tablets (#68), on the server.
        f"{SERVER_ID}:scoped_voice",
    }
    # The MQTT-published wall screen has none of its own here.
    assert not any(":kitchen:" in uid for uid in unique_ids)

    online = entities.async_get_entity_id("binary_sensor", DOMAIN, f"{SERVER_ID}:tv:lounge-tv:online")
    assert hass.states.get(online).state == "on"
    tablet = entities.async_get_entity_id("binary_sensor", DOMAIN, f"{SERVER_ID}:hall-tablet:online")
    assert hass.states.get(tablet).state == "off"
    screen = entities.async_get_entity_id("sensor", DOMAIN, f"{SERVER_ID}:hall-tablet:screen")
    assert hass.states.get(screen).state == "off"


async def test_unload(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    assert loaded_entry.state is ConfigEntryState.NOT_LOADED


async def test_diagnostics_never_carry_the_token(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert diagnostics["entry"]["token"] == "**REDACTED**"
    assert TOKEN not in str(diagnostics)
    assert "kitchen" in diagnostics["screens"]["screens"]


async def test_a_screen_is_named_inside_its_room(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    devices = dr.async_get(hass)
    tv = device_for(devices, (DOMAIN, f"{SERVER_ID}:tv:lounge-tv"), loaded_entry.entry_id)
    tablet = device_for(devices, (DOMAIN, f"{SERVER_ID}:hall-tablet"), loaded_entry.entry_id)
    # "Living Room" in the Living Room is its TV; "Hall Tablet" in the Hall, a tablet.
    assert (tv.name, tablet.name) == ("TV", "Tablet")
    assert device_name({"id": "x", "name": "Dennis's TV", "room_name": "Den"}) == "Dennis's TV"
    assert device_name({"id": "x", "name": "Desk kiosk", "room_name": "Office"}) == "Desk kiosk"
    assert device_name({"id": "x", "name": "Bedroom", "kind": "wall"}) == "Bedroom"


async def test_a_tv_from_before_screen_ids_had_tv_is_moved_not_doubled(
    hass: HomeAssistant, mock_api: AiohttpClientMocker
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Homeframe", unique_id=SERVER_ID,
                            minor_version=1, data={CONF_URL: URL, CONF_TOKEN: TOKEN})
    entry.add_to_hass(hass)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    old_tv = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"{SERVER_ID}:lounge-tv")},
        name="Living Room", model="TV",
    )
    online = entities.async_get_or_create(
        "binary_sensor", DOMAIN, f"{SERVER_ID}:lounge-tv:online",
        config_entry=entry, device_id=old_tv.id, suggested_object_id="lounge_online",
    )
    tablet = entities.async_get_or_create(
        "binary_sensor", DOMAIN, f"{SERVER_ID}:hall-tablet:online", config_entry=entry,
    )
    entities.async_get_or_create("sensor", DOMAIN, f"{SERVER_ID}:hall-tablet:screen",
                                 config_entry=entry)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.minor_version == 2
    moved = device_for(devices, (DOMAIN, f"{SERVER_ID}:tv:lounge-tv"), entry.entry_id)
    assert moved is not None and moved.id == old_tv.id, "the same device, not a second one"
    assert entities.async_get(online.entity_id).unique_id == f"{SERVER_ID}:tv:lounge-tv:online"
    assert entities.async_get(tablet.entity_id).unique_id == f"{SERVER_ID}:hall-tablet:online"
    assert hass.states.get(online.entity_id).state == "on"


async def test_a_tv_the_old_integration_made_again_is_folded_into_the_original(
    hass: HomeAssistant, mock_api: AiohttpClientMocker
) -> None:
    # The server was upgraded first: the old integration saw "tv:lounge-tv" as a
    # new screen and made a second device and entity for it.
    entry = MockConfigEntry(domain=DOMAIN, title="Homeframe", unique_id=SERVER_ID,
                            minor_version=1, data={CONF_URL: URL, CONF_TOKEN: TOKEN})
    entry.add_to_hass(hass)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    old_tv = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"{SERVER_ID}:lounge-tv")},
        name="Living Room", model="TV",
    )
    online = entities.async_get_or_create(
        "binary_sensor", DOMAIN, f"{SERVER_ID}:lounge-tv:online",
        config_entry=entry, device_id=old_tv.id, suggested_object_id="lounge_online",
    )
    copy = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"{SERVER_ID}:tv:lounge-tv")},
        name="Living Room", model="TV",
    )
    copy_online = entities.async_get_or_create(
        "binary_sensor", DOMAIN, f"{SERVER_ID}:tv:lounge-tv:online",
        config_entry=entry, device_id=copy.id, suggested_object_id="lounge_online_2",
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED and entry.minor_version == 2
    assert devices.async_get(copy.id) is None
    assert entities.async_get(copy_online.entity_id) is None
    kept = device_for(devices, (DOMAIN, f"{SERVER_ID}:tv:lounge-tv"), entry.entry_id)
    assert kept.id == old_tv.id
    assert entities.async_get(online.entity_id).unique_id == f"{SERVER_ID}:tv:lounge-tv:online"


async def test_a_tvs_activity_follows_homeframes_event_at_once(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    entities = er.async_get(hass)
    activity = entities.async_get_entity_id("sensor", DOMAIN, f"{SERVER_ID}:tv:lounge-tv:activity")
    assert hass.states.get(activity).state == "home", "from the poll"

    hass.bus.async_fire("homeframe_tv_activity", {
        "server": SERVER_ID, "tv": "lounge-tv", "room": "living_room", "state": "playing",
        "app": "com.plexapp.android", "app_name": "Plex", "title": "Dune", "awake": True,
    })
    await hass.async_block_till_done()
    state = hass.states.get(activity)
    assert state.state == "playing"
    assert (state.attributes["app_name"], state.attributes["title"]) == ("Plex", "Dune")

    # Another server's TV of the same id is not this one.
    hass.bus.async_fire("homeframe_tv_activity", {"server": "elsewhere", "tv": "lounge-tv",
                                                  "state": "paused"})
    await hass.async_block_till_done()
    assert hass.states.get(activity).state == "playing"
