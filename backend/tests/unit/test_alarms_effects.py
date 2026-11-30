"""What an alarm tells Home Assistant: hook scripts, events, lights, covers, sensors.

All best effort: a failing call is logged, never raised into the tick.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from homeframe.alarms import publish
from homeframe.alarms.effects import HouseEffects


class Services:
    def __init__(self, ok=True, boom=False) -> None:
        self.calls: list[tuple] = []
        self.ok = ok
        self.boom = boom

    async def call(self, domain, service, *, service_data=None, target=None, caller=""):
        self.calls.append((domain, service, service_data, target, caller))
        if self.boom:
            raise RuntimeError("rate limited")
        return SimpleNamespace(ok=self.ok, error=None if self.ok else "nope")


class Ha:
    is_connected = True

    def __init__(self) -> None:
        self.commands: list[tuple] = []

    async def send_command(self, kind, **data):
        self.commands.append((kind, data))


class Mqtt:
    def __init__(self) -> None:
        self.retained: dict[str, list] = {}
        self.retired: dict[str, list] = {}

    def publish_retained(self, key, build):
        self.retained[key] = build("hadash")

    def retire_retained(self, key, build):
        self.retained.pop(key, None)
        self.retired[key] = build("hadash")


def make(**kw):
    ctx = SimpleNamespace(
        services=kw.get("services", Services()),
        ha=Ha(),
        mqtt=Mqtt(),
        ha_hooks=SimpleNamespace(
            script=lambda hook: "script.morning" if hook == "alarm_ringing" else ""),
    )
    return HouseEffects(ctx), ctx


async def test_a_named_hook_runs_its_script_and_an_empty_one_nothing() -> None:
    effects, ctx = make()
    effects.hook("alarm_ringing", "a1", "Work", "person_alex")
    effects.hook("alarm_dismissed", "a1", "Work", None)
    await effects.settle()
    assert ctx.services.calls == [("script", "morning", {
        "alarm_id": "a1", "label": "Work", "person": "person_alex"}, {}, "alarms")]


async def test_lights_and_covers_are_one_call_each() -> None:
    effects, ctx = make()
    effects.lights_to(["light.bed", "light.lamp"], 30)
    effects.open_covers(["cover.blind"])
    effects.open_covers([])
    await effects.settle()
    assert ctx.services.calls == [
        ("light", "turn_on", {"brightness_pct": 30},
         {"entity_id": ["light.bed", "light.lamp"]}, "alarms"),
        ("cover", "open_cover", {}, {"entity_id": ["cover.blind"]}, "alarms"),
    ]


async def test_a_failing_call_is_swallowed() -> None:
    for services in (Services(ok=False), Services(boom=True)):
        effects, _ctx = make(services=services)
        effects.lights_to(["light.bed"], 10)
        await effects.settle()
        assert services.calls


async def test_events_go_on_home_assistants_bus() -> None:
    effects, ctx = make()
    effects.event("a1", "Work", None, "snoozed")
    await effects.settle()
    assert ctx.ha.commands == [("fire_event", {"event_type": "homeframe_alarm", "event_data": {
        "alarm_id": "a1", "label": "Work", "person": None, "state": "snoozed"}})]
    ctx.ha.is_connected = False
    effects.event("a1", "Work", None, "dismissed")
    await effects.settle()
    assert len(ctx.ha.commands) == 1


def test_sensors_publish_changes_only_and_retire_the_gone() -> None:
    effects, ctx = make()
    effects.publish_sensors({("person", "alex"): ("Alex", "2026-11-02T06:30:00-08:00"),
                             ("panel", "bedroom"): ("Bedroom", None)})
    config_topic, config = ctx.mqtt.retained["alarms:person:alex"][0]
    assert config_topic == "homeassistant/sensor/hadash_alarms_person_alex/next_alarm/config"
    config = json.loads(config)
    assert config["default_entity_id"] == "sensor.homeframe_alex_next_alarm"
    assert config["device_class"] == "timestamp"
    assert ctx.mqtt.retained["alarms:person:alex"][1] == (
        "hadash/alarms/person/alex/next/state", "2026-11-02T06:30:00-08:00")
    panel = json.loads(ctx.mqtt.retained["alarms:panel:bedroom"][0][1])
    assert panel["default_entity_id"] == "sensor.homeframe_next_alarm_bedroom"
    assert ctx.mqtt.retained["alarms:panel:bedroom"][1][1] == "unknown"
    ctx.mqtt.retained.clear()
    effects.publish_sensors({("panel", "bedroom"): ("Bedroom", None)})
    assert ctx.mqtt.retained == {}  # unchanged: not sent again
    assert ctx.mqtt.retired["alarms:person:alex"] == [
        ("homeassistant/sensor/hadash_alarms_person_alex/next_alarm/config", "")]


def test_person_slug_is_the_entitys_own_name() -> None:
    assert publish.person_slug("person.alex", "person_alex") == "alex"
    assert publish.person_slug("", "person_sam") == "sam"


async def test_a_speaker_rings_the_sound_rising_and_gets_its_volume_back(monkeypatch) -> None:
    from homeframe.alarms import effects as fx

    effects, ctx = make()
    ctx.settings = SimpleNamespace(port=8080, allowed_hosts_list=lambda: [
        "home.example", "127.0.0.1:8080", "10.0.0.7:8080"])
    ctx.states = SimpleNamespace(get=lambda e: {"attributes": {"volume_level": 0.3}})
    monkeypatch.setattr(fx, "SPEAKER_STEP_SECONDS", 0)  # no waiting in a test
    effects.ring_speakers("a1", ["media_player.bedroom"], "dawn-chorus", rise_seconds=20, volume=60)
    await effects.settle()
    calls = [(c[0], c[1], c[2]) for c in ctx.services.calls]
    assert ("media_player", "play_media", {
        "media_content_id": "http://10.0.0.7:8080/api/alarms/sounds/dawn-chorus/file",
        "media_content_type": "music"}) in calls
    levels = [c[2]["volume_level"] for c in calls if c[1] == "volume_set"]
    assert levels[0] < 0.1 and levels[-1] == 0.6 and levels == sorted(levels)
    ctx.services.calls.clear()
    effects.stop_speakers("a1")
    await effects.settle()
    calls = [(c[1], c[2]) for c in ctx.services.calls]
    assert ("media_stop", {}) in calls and ("volume_set", {"volume_level": 0.3}) in calls
    # Stopped twice is nothing the second time.
    ctx.services.calls.clear()
    effects.stop_speakers("a1")
    await effects.settle()
    assert ctx.services.calls == []


def test_no_lan_address_means_no_speaker_url() -> None:
    from homeframe.alarms.effects import speaker_base

    named = SimpleNamespace(allowed_hosts_list=lambda: ["home.example"], port=8080)
    assert speaker_base(named) is None
    lan = SimpleNamespace(allowed_hosts_list=lambda: ["10.0.0.5"], port=9000)
    assert speaker_base(lan) == "http://10.0.0.5:9000"
    # The real Settings has it as a property, a list: calling it raised.
    real = SimpleNamespace(allowed_hosts_list=["home.example", "10.0.0.5:8080"], port=8080)
    assert speaker_base(real) == "http://10.0.0.5:8080"


async def test_a_sleep_sound_plays_on_the_screens_speaker_and_stops_there() -> None:
    effects, ctx = make()
    ctx.settings = SimpleNamespace(port=8080, allowed_hosts_list=["10.0.0.7:8080"])
    block = {"playing": True, "sound": "rain-light", "url": "/api/alarms/sounds/rain-light/file",
             "volume": 30, "speaker": "media_player.bedroom"}
    effects.sleep_speaker("bedroom", block)
    await effects.settle()
    calls = [(c[1], c[2]) for c in ctx.services.calls]
    assert ("play_media", {"media_content_id": "http://10.0.0.7:8080/api/alarms/sounds/rain-light/file",
                           "media_content_type": "music"}) in calls
    assert ("volume_set", {"volume_level": 0.3}) in calls
    assert ("repeat_set", {"repeat": "one"}) in calls
    # Quieter: the volume, not the sound again.
    ctx.services.calls.clear()
    effects.sleep_speaker("bedroom", {**block, "volume": 20})
    await effects.settle()
    assert [c[1] for c in ctx.services.calls] == ["volume_set"]
    # Over: stopped on that speaker.
    ctx.services.calls.clear()
    effects.sleep_speaker("bedroom", {"playing": False})
    await effects.settle()
    assert ("media_stop", {}) in [(c[1], c[2]) for c in ctx.services.calls]
