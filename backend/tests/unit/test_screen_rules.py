

def test_discovery_names_are_slugified() -> None:
    """A hyphenated panel id once produced an INVALID HA entity id in the
    scheduler's watch set, and one invalid id fails the whole
    subscribe_entities call — every panel's state stream died for it. The
    scheduler no longer subscribes to touch entities at all (the id it
    guessed never matched the one HA composes from the device name; a tap
    arrives through the agent's report), but MQTT discovery still names
    devices with this slug, and it must stay a valid entity-id fragment."""
    from homeframe.mqtt.discovery import slugify

    assert slugify("livingroom-tab") == "livingroom_tab"
    assert slugify("Kitchen Panel!") == "kitchen_panel"
