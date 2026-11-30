"""Sleep sounds in Home Assistant (alarms/sleep_mqtt.py): a select and a volume per tablet."""

from __future__ import annotations

import json
from types import SimpleNamespace

from homeframe.alarms.sleep_mqtt import OFF, SleepSoundEntities, messages
from homeframe.alarms.sleep_sounds import SleepSounds


class Mqtt:
    _prefix = "hadash"

    def __init__(self) -> None:
        self.retained: dict[str, list] = {}
        self.listening: dict[str, list] = {}

    def publish_retained(self, key, build):
        self.retained[key] = build(self._prefix)

    def listen(self, key, topics, handler):
        self.listening[key] = (topics, handler)


class Panels:
    def __init__(self) -> None:
        self.items = [SimpleNamespace(id="bedside", name="Bedside", platform="android"),
                      SimpleNamespace(id="kitchen", name="Kitchen", platform="pi")]

    def list(self):
        return self.items

    def get(self, pid):
        return next((p for p in self.items if p.id == pid), None)


SOUNDS = [{"id": "rain-light", "name": "Light rain", "kind": "sleep"},
          {"id": "birdsong", "name": "Birdsong", "kind": "alarm"}]


def make():
    ctx = SimpleNamespace(mqtt=Mqtt(), panels=Panels())
    service = SimpleNamespace(sounds=SimpleNamespace(list=lambda: SOUNDS))
    entities = SleepSoundEntities(ctx, service)
    service.sleep = SleepSounds(lambda: 1_000, lambda s: s == "rain-light", lambda: [],
                                lambda p: entities.publish(p))
    return ctx, service, entities


def test_the_select_offers_off_and_the_sleep_sounds_on_the_screens_device() -> None:
    msgs = dict(messages("hadash", "bedside", "Bedside", ["Light rain"], OFF, 40))
    select = json.loads(msgs["homeassistant/select/bedside/sleep_sound/config"])
    assert select["options"] == ["Off", "Light rain"]
    assert select["command_topic"] == "hadash/bedside/sleep_sound/set"
    assert select["device"]["identifiers"] == ["hadash_bedside"]
    assert msgs["hadash/bedside/sleep_sound/state"] == "Off"


def test_only_tablets_get_one_and_home_assistant_plays_and_stops() -> None:
    ctx, service, entities = make()
    entities.attach()
    assert set(ctx.mqtt.retained) == {"sleep-sound:bedside"}
    _topics, handler = ctx.mqtt.listening["sleep-sounds"]
    handler("hadash/bedside/sleep_volume/set", "25")
    handler("hadash/bedside/sleep_sound/set", "Light rain")
    block = service.sleep.block("bedside")
    assert block["playing"] and block["sound"] == "rain-light" and block["volume"] == 25
    sent = dict(ctx.mqtt.retained["sleep-sound:bedside"])
    assert sent["hadash/bedside/sleep_sound/state"] == "Light rain"
    # Louder from HA keeps it playing; Off stops it.
    handler("hadash/bedside/sleep_volume/set", "60")
    assert service.sleep.block("bedside")["volume"] == 60
    handler("hadash/bedside/sleep_sound/set", "Off")
    assert service.sleep.block("bedside")["playing"] is False
    # Nonsense is ignored, not raised into the bridge.
    handler("hadash/bedside/sleep_sound/set", "Kazoo")
    handler("hadash/ghost/sleep_sound/set", "Light rain")
