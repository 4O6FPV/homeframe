"""Home Assistant's voice alarms mirrored into Homeframe's (alarms/voice_bridge.py).

A fake Home Assistant holds the helpers' states and records every service
call; `ha.echo()` plays those calls back as HA would, as state changes, so
the tests can check that our own calls coming back change nothing.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from homeframe.alarms import voice_bridge
from homeframe.alarms.model import AlarmError
from homeframe.alarms.service import AlarmService
from homeframe.storage.json_store import JsonStore
from tests.unit.test_alarms_service import (
    MIN,
    ZONE,
    Bus,
    Clock,
    Effects,
    Panels,
    People,
    ms,
    person,
)

RINGING = "input_boolean.alarm_ringing"
ALEX = "input_datetime.alarm_alex"
SHARED = "input_datetime.alarm_shared"


class FakeHA:
    """The state store's face (get/listen/acquire/release) plus recorded calls."""

    def __init__(self) -> None:
        self.values: dict[str, dict] = {}
        self.listeners: list = []
        self.calls: list[tuple[str, str, dict, dict]] = []
        self._unplayed: list[tuple[str, str, dict, dict]] = []

    # the state store
    def get(self, entity_id):
        return self.values.get(entity_id)

    def listen(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    async def acquire(self, entity_ids, wait_timeout=0.0):
        return None

    async def release(self, entity_ids):
        return None

    def set(self, entity_id, state, **attributes):
        value = {"entity_id": entity_id, "state": state, "attributes": attributes}
        self.values[entity_id] = value
        for listener in list(self.listeners):
            listener({entity_id: value})

    def set_alarm(self, entity_id, at_ms):
        moment = datetime.fromtimestamp(at_ms / 1000, tz=ZONE)
        self.set(entity_id, moment.strftime("%Y-%m-%d %H:%M:%S"),
                 has_date=True, has_time=True, timestamp=at_ms / 1000)

    # the services
    def call(self, domain, service, data, target):
        self.calls.append((domain, service, data, target))
        self._unplayed.append((domain, service, data, target))

    def echo(self) -> None:
        """What HA does with the calls so far: their states come back."""
        calls, self._unplayed = self._unplayed, []
        for domain, service, data, target in calls:
            entity = target["entity_id"]
            if (domain, service) == ("input_boolean", "turn_off"):
                self.set(entity, "off")
            elif (domain, service) == ("input_datetime", "set_datetime"):
                self.set_alarm(entity, int(data["timestamp"]) * 1000)

    def took(self) -> list[tuple[str, str, dict, dict]]:
        calls, self.calls = self.calls, []
        return calls


CONFIG = {
    "enabled": True,
    "slots": [
        {"slot": "alex", "datetime_entity": ALEX,
         "room_entity": "input_text.alarm_alex_room", "person": "person_alex"},
        {"slot": "shared", "datetime_entity": SHARED,
         "room_entity": "input_text.alarm_shared_room", "person": None},
    ],
    "ringing_entity": RINGING,
    "panels_by_room": {"bedroom": ["bedroom"], "office": ["hall"]},
    # As the household's own config names it; nothing is assumed by default.
    "default_room": "bedroom",
    "snooze_minutes": 9,
}


def make(tmp_path, *, config=CONFIG, at=None):
    clock = Clock(at if at is not None else ms(2026, 11, 2, 22, 0))
    ha = FakeHA()
    ha.set(RINGING, "off")
    ha.set("input_text.alarm_alex_room", "bedroom")
    ha.set("input_text.alarm_shared_room", "bedroom")
    ha.set_alarm(ALEX, 0)
    ha.set_alarm(SHARED, 0)
    ctx = SimpleNamespace(directives=Bus(), states=ha, panels=Panels(),
                          people=People(person("person_alex", "person.alex"),
                                        person("person_sam", "person.sam")))
    collection = JsonStore(tmp_path).collection("alarms")
    service = AlarmService(ctx, collection, clock=clock, zone=lambda: ZONE, effects=Effects())
    service.voice._call = ha.call  # noqa: SLF001 - record instead of calling HA
    service.voice.start()
    if config is not None:
        service.voice.set_config(config)
    return service, ha, clock


SIX_THIRTY = ms(2026, 11, 3, 6, 30)


def voice(service):
    return [a for a in service.state()["alarms"] if a["source"] == "voice"]


def ringing(service, alarm_id="voice-alex"):
    return next((r for r in service.state()["ringing"] if r["alarm_id"] == alarm_id), None)


def ring_at_six_thirty(service, ha, clock):
    """Set by voice, then 06:30 comes: HA turns its boolean on, we ring too."""
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    clock.to(SIX_THIRTY + 1000)
    ha.set(RINGING, "on")
    service.tick()
    assert ringing(service) is not None and not ringing(service)["snoozed_until"]


# --- the mirror -----------------------------------------------------------------------


def test_voice_set_makes_one_mirror(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    assert voice(service) == []
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    service.tick()
    [alarm] = voice(service)
    assert alarm["id"] == "voice-alex"
    assert (alarm["date"], alarm["time"], alarm["days"]) == ("2026-11-03", "06:30", [])
    assert alarm["person"] == "person_alex" and alarm["panels"] == ["bedroom"]
    assert alarm["label"] == "Voice alarm" and alarm["sound"] == "gentle"
    assert alarm["wake"]["lights"] == [] and alarm["wake"]["lead_minutes"] == 0
    assert service.state()["upcoming"][0] == {
        "alarm_id": "voice-alex", "at": SIX_THIRTY, "panels": ["bedroom"], "sound": "gentle"}
    assert ha.took() == []


def test_mirror_follows_the_helper_and_its_room(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    ha.set_alarm(ALEX, SIX_THIRTY + 15 * MIN)
    ha.set("input_text.alarm_alex_room", "office")
    service.tick()
    [alarm] = voice(service)
    assert alarm["time"] == "06:45" and alarm["panels"] == ["hall"]
    # A room with no screens: nothing to ring, so no mirror.
    ha.set("input_text.alarm_alex_room", "garage")
    service.tick()
    assert voice(service) == []


def test_a_shared_slot_never_skips_for_away(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(SHARED, SIX_THIRTY)
    service.tick()
    [alarm] = voice(service)
    assert alarm["person"] is None and alarm["skip_when_away"] is False


def test_rings_on_its_own_clock_and_goes_once_dismissed(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    clock.to(SIX_THIRTY)  # due this very second: kept, then rung
    service.tick()
    assert ringing(service) is not None
    service.dismiss("voice-alex", caller="panel:bedroom")
    service.tick()
    assert voice(service) == []  # in the past and not ringing


def test_voice_cancel_removes_the_mirror(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    ha.set_alarm(ALEX, 0)  # "cancel my alarm": timestamp 0
    service.tick()
    assert voice(service) == []
    assert ha.took() == []


# --- answered in Home Assistant -------------------------------------------------------


def test_voice_stop_dismisses_the_mirror(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ring_at_six_thirty(service, ha, clock)
    clock.add(30_000)
    ha.set(RINGING, "off")  # "stop the alarm"
    service.tick()
    assert ringing(service) is not None  # waits a moment: a snooze turns it off first
    clock.add(voice_bridge.STOP_GRACE_MS)
    service.tick()
    assert ringing(service) is None
    assert ("voice-alex", "dismissed") in service.effects.events
    assert ha.took() == []  # nothing called back
    service.tick()
    assert voice(service) == []


def test_voice_snooze_snoozes_the_mirror(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ring_at_six_thirty(service, ha, clock)
    clock.add(20_000)
    # HA's snooze: the boolean off first, then the helper nine minutes on.
    ha.set(RINGING, "off")
    service.tick()
    later = SIX_THIRTY + 9 * MIN
    ha.set_alarm(ALEX, later)
    clock.add(1000)
    service.tick()
    clock.add(voice_bridge.STOP_GRACE_MS * 2)
    service.tick()
    ring = ringing(service)
    assert ring is not None and ring["snoozed_until"] == later
    assert ("voice-alex", "snoozed") in service.effects.events
    assert ("voice-alex", "dismissed") not in service.effects.events
    assert ha.took() == []
    # It rings again at the helper's new time.
    clock.to(later)
    service.tick()
    assert ringing(service)["snoozed_until"] is None


def test_moved_far_while_ringing_is_a_new_alarm(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ring_at_six_thirty(service, ha, clock)
    tomorrow = SIX_THIRTY + 24 * 60 * MIN
    ha.set_alarm(ALEX, tomorrow)
    service.tick()
    assert ringing(service) is None
    [alarm] = voice(service)
    assert alarm["date"] == "2026-11-04" and alarm["enabled"]


# --- answered on a screen ---------------------------------------------------------------


def test_screen_dismiss_turns_ringing_off_without_an_echo_loop(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ring_at_six_thirty(service, ha, clock)
    service.dismiss("voice-alex", caller="panel:bedroom")
    assert ha.took() == [("input_boolean", "turn_off", {}, {"entity_id": RINGING})]
    ha.echo()
    clock.add(voice_bridge.STOP_GRACE_MS * 2)
    service.tick()
    assert ha.took() == []
    assert service.effects.events.count(("voice-alex", "dismissed")) == 1


def test_screen_snooze_moves_the_helper_and_turns_ringing_off(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ring_at_six_thirty(service, ha, clock)
    now = service.now_ms()
    service.snooze("voice-alex", caller="panel:bedroom")
    until = now + 9 * MIN
    assert ha.took() == [
        ("input_datetime", "set_datetime", {"timestamp": until // 1000}, {"entity_id": ALEX}),
        ("input_boolean", "turn_off", {}, {"entity_id": RINGING}),
    ]
    ha.echo()  # the helper moves, the boolean goes off: both our own
    for _ in range(3):
        clock.add(voice_bridge.STOP_GRACE_MS)
        service.tick()
    assert ringing(service)["snoozed_until"] == until
    assert ha.took() == []
    assert ("voice-alex", "dismissed") not in service.effects.events
    # HA rings again at that time; so do we.
    clock.to(until)
    ha.set(RINGING, "on")
    service.tick()
    assert ringing(service)["snoozed_until"] is None


def test_screen_dismiss_while_snoozed_clears_the_helper(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ring_at_six_thirty(service, ha, clock)
    service.snooze("voice-alex", caller="panel:bedroom")
    ha.echo()
    ha.took()
    service.dismiss("voice-alex", caller="panel:bedroom")
    calls = ha.took()
    assert ("input_datetime", "set_datetime", {"timestamp": 0}, {"entity_id": ALEX}) in calls
    assert ("input_boolean", "turn_off", {}, {"entity_id": RINGING}) in calls
    service.tick()  # the helper still shows the snooze time: not re-mirrored
    assert voice(service) == []
    ha.echo()
    service.tick()
    assert voice(service) == [] and ha.took() == []


def test_delete_clears_the_helper(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    service.delete("voice-alex")
    assert ha.took() == [
        ("input_datetime", "set_datetime", {"timestamp": 0}, {"entity_id": ALEX})]
    service.tick()  # before HA has answered: not brought back
    assert voice(service) == []
    ha.echo()
    service.tick()
    assert voice(service) == []


def test_delete_that_never_lands_brings_the_mirror_back(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    service.delete("voice-alex")
    clock.add(voice_bridge.CLEAR_WAIT_MS + 1000)
    service.tick()  # HA still has it, so it is still an alarm
    assert [a["id"] for a in voice(service)] == ["voice-alex"]


def test_delete_while_ringing_also_stops_it(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ring_at_six_thirty(service, ha, clock)
    service.delete("voice-alex")
    calls = ha.took()
    assert ("input_boolean", "turn_off", {}, {"entity_id": RINGING}) in calls


def test_a_mirror_cannot_be_edited(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    with pytest.raises(AlarmError) as caught:
        service.update("voice-alex", {"time": "07:00"})
    assert caught.value.status == 409 and "voice" in str(caught.value)
    with pytest.raises(AlarmError):
        service.toggle_skip_next("voice-alex")


# --- Home Assistant restarting, and the bridge off ----------------------------------------


def test_unknown_states_change_nothing(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    ha.set(ALEX, "unavailable")
    ha.set("input_text.alarm_alex_room", "unknown")
    service.tick()
    assert [a["id"] for a in voice(service)] == ["voice-alex"]
    ha.set_alarm(ALEX, SIX_THIRTY)  # back after the restart
    service.tick()
    assert voice(service)[0]["panels"] == ["bedroom"]


def test_without_a_default_room_the_only_room_is_used_and_none_is_assumed() -> None:
    one = voice_bridge.VoiceBridgeConfig.model_validate(
        {**CONFIG, "default_room": "", "panels_by_room": {"den": ["den-wall"]}})
    assert one.default_room == ""
    assert voice_bridge.VoiceBridgeConfig().default_room == "", "no house's room by default"


def test_ringing_through_a_restart_is_not_a_stop(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ring_at_six_thirty(service, ha, clock)
    ha.set(RINGING, "unavailable")
    service.tick()
    ha.set(RINGING, "off")  # restored after the restart, not someone saying stop
    clock.add(voice_bridge.STOP_GRACE_MS * 2)
    service.tick()
    assert ringing(service) is not None


def test_disabled_bridge_does_nothing(tmp_path) -> None:
    service, ha, clock = make(tmp_path, config={**CONFIG, "enabled": False})
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    assert voice(service) == []
    clock.to(SIX_THIRTY + 1000)
    ha.set(RINGING, "on")
    service.tick()
    ha.set(RINGING, "off")
    service.tick()
    assert ha.took() == [] and service.state()["ringing"] == []


def test_switching_off_drops_the_mirrors(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    service.voice.set_config({**CONFIG, "enabled": False})
    assert voice(service) == []


def test_config_survives_a_restart_and_is_off_by_default(tmp_path) -> None:
    service, ha, clock = make(tmp_path, config=None)
    assert service.voice.view()["enabled"] is False
    service.voice.set_config(CONFIG)
    ha.set_alarm(ALEX, SIX_THIRTY)
    service.tick()
    again = AlarmService(service._ctx, service._col, clock=clock, zone=lambda: ZONE,  # noqa: SLF001
                         effects=Effects())
    assert again.voice.view()["slots"][0]["slot"] == "alex"
    assert again.find("voice-alex").source == "voice"


def test_config_is_checked(tmp_path) -> None:
    service, ha, clock = make(tmp_path, config=None)
    for bad in (
        {**CONFIG, "panels_by_room": {"bedroom": ["nowhere"]}},
        {**CONFIG, "slots": [{**CONFIG["slots"][0], "person": "person_nobody"}]},
        {**CONFIG, "slots": [{**CONFIG["slots"][0], "datetime_entity": "light.lamp"}]},
        {**CONFIG, "slots": [CONFIG["slots"][0], CONFIG["slots"][0]]},
    ):
        with pytest.raises(AlarmError) as caught:
            service.voice.set_config(bad)
        assert caught.value.status == 422


def test_a_screen_alarm_cannot_claim_to_be_voice(tmp_path) -> None:
    service, ha, clock = make(tmp_path)
    body = service.create({"time": "07:00", "panels": ["bedroom"], "source": "voice"})
    assert body["alarms"][-1]["source"] == "homeframe"
    alarm_id = body["alarms"][-1]["id"]
    assert service.update(alarm_id, {"source": "voice"})["alarms"][-1]["source"] == "homeframe"


def test_dated_one_off_rings_only_on_its_date(tmp_path) -> None:
    from homeframe.alarms import schedule
    from homeframe.alarms.model import build

    alarm = build("a", {"time": "06:30", "date": "2026-11-05", "panels": ["bedroom"]})
    assert schedule.first_after(alarm, ms(2026, 11, 2, 22, 0), ZONE) == ms(2026, 11, 5, 6, 30)
    assert schedule.first_after(alarm, ms(2026, 11, 5, 6, 30), ZONE) is None
    with pytest.raises(AlarmError):
        build("b", {"time": "06:30", "date": "2026-11-05", "days": [1], "panels": ["x"]})
    with pytest.raises(AlarmError):
        build("c", {"time": "06:30", "date": "2026-13-45", "panels": ["x"]})
