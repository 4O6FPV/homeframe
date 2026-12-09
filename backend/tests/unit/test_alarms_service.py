"""Alarm clocks on the server: ringing, snoozing, dismissing, skipping, timing out.

What matters: an occurrence rings once, on its panels, and every screen is
pushed the change; a restart neither loses an alarm nor rings one twice;
snooze rings the same occurrence again; dismiss ends it and switches a one-off
off; nobody answering for thirty minutes ends it; the skips skip; and Home
Assistant hears about each turn through hooks, events and sensors.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from homeframe.alarms import agent_view, schedule
from homeframe.alarms.model import AlarmError
from homeframe.alarms.service import RING_TIMEOUT_MS, AlarmService
from homeframe.storage.json_store import JsonStore

ZONE = ZoneInfo("America/Los_Angeles")
MIN = schedule.MINUTE_MS


def ms(*parts: int) -> int:
    return schedule.to_ms(datetime(*parts, tzinfo=ZONE))


class Clock:
    def __init__(self, at_ms: int) -> None:
        self.t = at_ms / 1000

    def __call__(self) -> float:
        return self.t

    def to(self, at_ms: int) -> None:
        self.t = at_ms / 1000

    def add(self, delta_ms: int) -> None:
        self.t += delta_ms / 1000


class Bus:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.to: list[tuple[str, dict]] = []

    def send_all(self, directive):
        self.sent.append(directive)
        return 1

    def send(self, panel_id, directive):
        self.to.append((panel_id, directive))
        return 1

    def screen_power(self, panel_id, on):
        return self.send(panel_id, {"type": "screen_power", "on": on})

    def brightness(self, panel_id, percent):
        return self.send(panel_id, {"type": "brightness", "percent": percent})


class Effects:
    """Records what would have gone to Home Assistant."""

    def __init__(self) -> None:
        self.hooks: list[tuple[str, str]] = []
        self.events: list[tuple[str, str]] = []
        self.lights: list[tuple[list[str], int]] = []
        self.covers: list[list[str]] = []
        self.sensors: dict = {}
        self.woken: list[list[str]] = []
        self.kept: list[str] = []

    def hook(self, hook, alarm_id, label, person):
        self.hooks.append((hook, alarm_id))

    def event(self, alarm_id, label, person, state):
        self.events.append((alarm_id, state))

    def lights_to(self, lights, percent):
        self.lights.append((list(lights), percent))

    def open_covers(self, covers):
        if covers:
            self.covers.append(list(covers))

    def publish_sensors(self, sensors):
        self.sensors = dict(sensors)

    def wake_screens(self, panels):
        self.woken.append(list(panels))

    def ring_speakers(self, alarm_id, speakers, sound, *, rise_seconds, volume):
        rung = (alarm_id, list(speakers), sound, rise_seconds, volume)
        self.rung = [*getattr(self, "rung", []), rung]

    def stop_speakers(self, alarm_id):
        self.stopped = [*getattr(self, "stopped", []), alarm_id]

    def keep_awake(self, panels):
        self.kept.extend(panels)

    # The screens' own rise (#85): what was lit, each level, what was given back.
    def rise_screens(self, panels):
        self.rose = [*getattr(self, "rose", []), list(panels)]
        return [p for p in panels if p not in getattr(self, "in_use", ())]

    def screens_to(self, panels, percent):
        self.levels = [*getattr(self, "levels", []), (list(panels), percent)]

    def rise_over(self, panels):
        self.given_back = [*getattr(self, "given_back", []), list(panels)]


class States:
    def __init__(self) -> None:
        self.values: dict[str, dict] = {}

    def get(self, entity_id):
        return self.values.get(entity_id)

    def set(self, entity_id, state, **attributes):
        self.values[entity_id] = {"state": state, "attributes": attributes}


def person(pid: str, entity: str):
    return SimpleNamespace(id=pid, entity_id=entity)


class People:
    def __init__(self, *people) -> None:
        self.people = list(people)

    def list(self):
        return self.people

    def get(self, pid):
        return next((p for p in self.people if p.id == pid), None)


class Panels:
    def get(self, pid):
        return SimpleNamespace(id=pid, name=pid.title()) if pid in {"bedroom", "hall"} else None


def make(tmp_path, *, at=None, people=None):
    clock = Clock(at if at is not None else ms(2026, 11, 2, 5, 0))
    ctx = SimpleNamespace(
        directives=Bus(),
        states=States(),
        people=people or People(person("person_alex", "person.alex"),
                                person("person_sam", "person.sam")),
        panels=Panels(),
    )
    effects = Effects()
    collection = JsonStore(tmp_path).collection("alarms")
    service = AlarmService(ctx, collection, clock=clock, zone=lambda: ZONE, effects=effects)
    return service, ctx, clock, effects, collection


def reload(service, ctx, clock, collection):
    effects = Effects()
    return AlarmService(ctx, collection, clock=clock, zone=lambda: ZONE, effects=effects), effects


def add(service, *, from_screen: bool = False, **fields) -> str:
    before = {a["id"] for a in service.state()["alarms"]}
    body = service.create(
        {"time": "06:30", "panels": ["bedroom"], **fields}, from_screen=from_screen
    )
    return next(a["id"] for a in body["alarms"] if a["id"] not in before)


def ringing(service) -> list[str]:
    return [r["alarm_id"] for r in service.state()["ringing"] if not r["snoozed_until"]]


# --- editing ---------------------------------------------------------------------


def test_creating_pushes_the_whole_state_and_lists_the_next_ring(tmp_path) -> None:
    service, ctx, _clock, _fx, _col = make(tmp_path)
    alarm_id = add(service, label="Work", days=[0, 1, 2, 3, 4])
    body = service.state()
    assert body["type"] == "alarms" and body["revision"] == 1
    assert body["alarms"][0]["label"] == "Work"
    assert body["upcoming"] == [{"alarm_id": alarm_id, "at": ms(2026, 11, 2, 6, 30),
                                 "panels": ["bedroom"], "sound": "gentle"}]
    assert ctx.directives.sent[-1]["type"] == "alarms"
    assert ctx.directives.sent[-1]["alarms"][0]["id"] == alarm_id


def test_invalid_alarms_are_refused(tmp_path) -> None:
    service, *_ = make(tmp_path)
    for bad in ({"time": "25:00"}, {"time": "6:30"}, {"panels": []}, {"days": [7]},
                {"snooze_minutes": 0}, {"snooze_minutes": 31}, {"sound": "air_horn"},
                {"wake": {"lights": ["switch.fan"]}}, {"wake": {"brightness": 0}},
                {"wake": {"lead_minutes": 61}}, {"wake": {"covers": ["light.x"]}},
                {"panels": ["nowhere"]}, {"person": "person_nobody"}):
        with pytest.raises(AlarmError) as caught:
            service.create({"time": "06:30", "panels": ["bedroom"], **bad})
        assert caught.value.status == 422, bad


def test_patch_merges_and_moves_the_anchor_only_for_a_new_time(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    alarm_id = add(service, wake={"lights": ["light.bed"], "lead_minutes": 10})
    body = service.update(alarm_id, {"wake": {"brightness": 50}, "label": "  Early "})
    alarm = body["alarms"][0]
    assert alarm["wake"] == {"lights": ["light.bed"], "brightness": 50, "lead_minutes": 10,
                             "covers": [], "screen": False}
    assert alarm["label"] == "Early"
    # 06:40, then set to 06:35: that is tomorrow's, not a ring right now.
    clock.to(ms(2026, 11, 2, 6, 40))
    service.tick()
    service.dismiss(alarm_id)
    service.update(alarm_id, {"time": "06:35", "enabled": True, "days": [0, 1, 2, 3, 4]})
    service.tick()
    assert ringing(service) == []
    assert service.state()["upcoming"][0]["at"] == ms(2026, 11, 3, 6, 35)
    with pytest.raises(AlarmError) as caught:
        service.update("nope", {"label": "x"})
    assert caught.value.status == 404


def test_delete_and_skip_next_toggle(tmp_path) -> None:
    service, *_ = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4])
    assert service.toggle_skip_next(alarm_id)["alarms"][0]["skip_next"] is True
    assert service.state()["upcoming"][0]["at"] == ms(2026, 11, 3, 6, 30)
    assert service.toggle_skip_next(alarm_id)["alarms"][0]["skip_next"] is False
    assert service.delete(alarm_id)["alarms"] == []
    with pytest.raises(AlarmError):
        service.delete(alarm_id)


# --- ringing -----------------------------------------------------------------------


def test_an_occurrence_rings_once_and_tells_home_assistant(tmp_path) -> None:
    service, ctx, clock, fx, _col = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4], wake={"covers": ["cover.blind"]})
    clock.to(ms(2026, 11, 2, 6, 29, 59))
    service.tick()
    assert ringing(service) == []
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    ring = service.state()["ringing"][0]
    assert ring == {"alarm_id": alarm_id, "occurrence_at": ms(2026, 11, 2, 6, 30),
                    "since": ms(2026, 11, 2, 6, 30), "snoozed_until": None,
                    "panels": ["bedroom"], "sound": "gentle"}
    assert ("alarm_ringing", alarm_id) in fx.hooks
    assert ("wake_routine_started", alarm_id) in fx.hooks  # covers with no ramp
    assert (alarm_id, "ringing") in fx.events
    assert fx.covers == [["cover.blind"]]
    assert ctx.directives.sent[-1]["ringing"][0]["alarm_id"] == alarm_id
    pushes = len(ctx.directives.sent)
    clock.add(1000)
    service.tick()
    assert len(ctx.directives.sent) == pushes  # nothing moved, nothing pushed
    assert [h for h in fx.hooks if h[0] == "alarm_ringing"] == [("alarm_ringing", alarm_id)]
    # Its next occurrence is tomorrow's, already on the face.
    assert service.state()["upcoming"][0]["at"] == ms(2026, 11, 3, 6, 30)


def test_snooze_rings_the_same_occurrence_again(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    alarm_id = add(service, snooze_minutes=5)
    with pytest.raises(AlarmError) as caught:
        service.snooze(alarm_id)
    assert caught.value.status == 409
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    body = service.snooze(alarm_id)
    assert body["ringing"][0]["snoozed_until"] == ms(2026, 11, 2, 6, 35)
    assert (alarm_id, "snoozed") in fx.events
    with pytest.raises(AlarmError):
        service.snooze(alarm_id)  # already snoozed
    clock.to(ms(2026, 11, 2, 6, 34, 59))
    service.tick()
    assert ringing(service) == []
    clock.to(ms(2026, 11, 2, 6, 35))
    service.tick()
    ring = service.state()["ringing"][0]
    assert ring["snoozed_until"] is None
    assert ring["occurrence_at"] == ms(2026, 11, 2, 6, 30)
    assert ring["since"] == ms(2026, 11, 2, 6, 35)
    assert [h for h in fx.hooks if h[0] == "alarm_ringing"] == [("alarm_ringing", alarm_id)] * 2


def test_a_snooze_sent_late_runs_from_the_press(tmp_path) -> None:
    # A tablet snoozed at 6:31 with the server away; the server hears of it at 6:40 (#86).
    service, _ctx, clock, _fx, _col = make(tmp_path)
    alarm_id = add(service, snooze_minutes=9)
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    clock.to(ms(2026, 11, 2, 6, 40))
    body = service.snooze(alarm_id, pressed_at=ms(2026, 11, 2, 6, 31))
    assert body["ringing"][0]["snoozed_until"] == ms(2026, 11, 2, 6, 40)
    # Already run out by the time it was heard: it rings again on the next tick.
    service.tick()
    assert ringing(service) == [alarm_id]


def test_a_press_time_is_held_between_the_ring_and_now(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    alarm_id = add(service, snooze_minutes=5)
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    clock.to(ms(2026, 11, 2, 6, 32))
    # From before the ring (a stale press, a clock far out): from the ring.
    body = service.snooze(alarm_id, pressed_at=ms(2026, 11, 2, 5, 0))
    assert body["ringing"][0]["snoozed_until"] == ms(2026, 11, 2, 6, 35)
    service.dismiss(alarm_id)


def test_a_press_from_the_future_counts_from_now(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    alarm_id = add(service, snooze_minutes=5)
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    body = service.snooze(alarm_id, pressed_at=ms(2026, 11, 2, 9, 0))
    assert body["ringing"][0]["snoozed_until"] == ms(2026, 11, 2, 6, 35)


def test_a_dismiss_pressed_offline_passes_an_occurrence_not_rung_yet(tmp_path) -> None:
    # The screen rang 6:30 by itself with the server away and was dismissed at 6:31;
    # the server comes back at 6:33 and hears the dismiss before its first tick (#134).
    service, _ctx, clock, fx, _col = make(tmp_path)
    once = add(service)
    clock.to(ms(2026, 11, 2, 6, 33))
    service.dismiss(once, pressed_at=ms(2026, 11, 2, 6, 31))
    service.tick()
    assert ringing(service) == []
    assert ("alarm_dismissed", once) in fx.hooks
    # A one-off is done with, as after any dismiss.
    assert service.get(once).enabled is False


def test_an_offline_dismiss_from_before_the_time_is_still_refused(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4, 5, 6])
    clock.to(ms(2026, 11, 2, 6, 33))
    with pytest.raises(AlarmError) as caught:
        service.dismiss(alarm_id, pressed_at=ms(2026, 11, 2, 6, 0))
    assert caught.value.status == 409
    service.tick()
    assert ringing(service) == [alarm_id]
    # Without a press time it is refused as before.
    service.dismiss(alarm_id)
    with pytest.raises(AlarmError):
        service.dismiss(alarm_id)


def test_an_offline_dismiss_passes_only_that_occurrence(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    daily = add(service, days=[0, 1, 2, 3, 4, 5, 6])
    clock.to(ms(2026, 11, 2, 6, 33))
    service.dismiss(daily, pressed_at=ms(2026, 11, 2, 6, 31))
    service.tick()
    assert ringing(service) == []
    clock.to(ms(2026, 11, 3, 6, 30))
    service.tick()
    assert ringing(service) == [daily]


def test_dismiss_ends_it_and_a_one_off_switches_itself_off(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    once = add(service)
    daily = add(service, time="06:30", days=[0, 1, 2, 3, 4, 5, 6])
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    assert sorted(ringing(service)) == sorted([once, daily])
    # While a one-off rings it has no next occurrence to show.
    assert [u["alarm_id"] for u in service.state()["upcoming"]] == [daily]
    service.snooze(once)
    body = service.dismiss(once)  # dismiss works while snoozed too
    assert next(a for a in body["alarms"] if a["id"] == once)["enabled"] is False
    body = service.dismiss(daily)
    assert next(a for a in body["alarms"] if a["id"] == daily)["enabled"] is True
    assert body["ringing"] == []
    assert ("alarm_dismissed", once) in fx.hooks and (daily, "dismissed") in fx.events
    with pytest.raises(AlarmError) as caught:
        service.dismiss(daily)
    assert caught.value.status == 409
    with pytest.raises(AlarmError) as caught:
        service.dismiss("nope")
    assert caught.value.status == 404


def test_a_dismissal_is_told_to_its_listeners_and_a_failing_one_is_harmless(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    once = add(service)
    heard: list[str] = []

    def broken(_alarm) -> None:
        raise RuntimeError("listener bug")

    service.on_dismiss(broken)
    service.on_dismiss(lambda alarm: heard.append(alarm.id))
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    service.dismiss(once)
    assert heard == [once]
    assert ringing(service) == []


def test_thirty_minutes_unanswered_times_out(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    alarm_id = add(service)
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    clock.add(RING_TIMEOUT_MS - 1000)
    service.tick()
    assert ringing(service) == [alarm_id]
    clock.add(1000)
    service.tick()
    body = service.state()
    assert body["ringing"] == []
    assert body["alarms"][0]["enabled"] is False
    assert (alarm_id, "timed_out") in fx.events
    assert ("alarm_dismissed", alarm_id) not in fx.hooks


def test_a_snoozed_alarm_does_not_time_out_while_snoozed(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    alarm_id = add(service, snooze_minutes=30)
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    clock.add(20 * MIN)
    service.tick()
    service.snooze(alarm_id)
    clock.add(29 * MIN)
    service.tick()
    assert service.state()["ringing"][0]["snoozed_until"]
    clock.add(1 * MIN)
    service.tick()
    assert ringing(service) == [alarm_id]  # rings again, with a fresh 30 minutes
    clock.add(29 * MIN)
    service.tick()
    assert ringing(service) == [alarm_id]


# --- skipping ----------------------------------------------------------------------


def test_skip_next_skips_once_then_clears(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4], skip_next=True)
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    assert ringing(service) == []
    assert (alarm_id, "skipped") in fx.events
    assert service.state()["alarms"][0]["skip_next"] is False
    clock.to(ms(2026, 11, 3, 6, 30))
    service.tick()
    assert ringing(service) == [alarm_id]


def test_skip_when_away_follows_the_person(tmp_path) -> None:
    service, ctx, clock, fx, _col = make(tmp_path)
    alarm_id = add(service, person="person_alex", days=[0, 1, 2, 3, 4, 5, 6])
    ctx.states.set("person.alex", "not_home")
    ctx.states.set("person.sam", "home")
    service.tick()
    assert service.state()["upcoming"] == []  # away: no next alarm on the face
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    assert ringing(service) == [] and (alarm_id, "skipped") in fx.events
    ctx.states.set("person.alex", "home")
    clock.to(ms(2026, 11, 3, 6, 30))
    service.tick()
    assert ringing(service) == [alarm_id]
    # Switched off, the away rule does not apply.
    house = add(service, time="07:00", skip_when_away=False, person="person_alex")
    ctx.states.set("person.alex", "not_home")
    clock.to(ms(2026, 11, 3, 7, 0))
    service.tick()
    assert house in ringing(service)


def test_with_nobody_named_only_an_empty_house_skips(tmp_path) -> None:
    service, ctx, clock, _fx, _col = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4, 5, 6])
    ctx.states.set("person.alex", "not_home")
    ctx.states.set("person.sam", "home")
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    assert ringing(service) == [alarm_id]
    service.dismiss(alarm_id)
    ctx.states.set("person.sam", "not_home")
    clock.to(ms(2026, 11, 3, 6, 30))
    service.tick()
    assert ringing(service) == []


def test_presence_changes_reach_the_screens_without_an_edit(tmp_path) -> None:
    service, ctx, _clock, _fx, _col = make(tmp_path)
    add(service, person="person_alex")
    revision = service.state()["revision"]
    ctx.states.set("person.alex", "not_home")
    service.tick()
    assert service.state()["revision"] == revision + 1
    assert ctx.directives.sent[-1]["upcoming"] == []


# --- restarts ----------------------------------------------------------------------


def test_a_restart_neither_loses_nor_repeats_a_ring(tmp_path) -> None:
    service, ctx, clock, _fx, col = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4])
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    service.snooze(alarm_id)
    again, fx = reload(service, ctx, clock, col)
    again.tick()
    assert again.state()["ringing"][0]["snoozed_until"] == ms(2026, 11, 2, 6, 39)
    assert fx.hooks == []  # not rung a second time
    clock.to(ms(2026, 11, 2, 6, 39))
    again.tick()
    assert ringing(again) == [alarm_id]


def test_an_occurrence_while_the_server_was_off_rings_late_or_is_missed(tmp_path) -> None:
    service, ctx, clock, _fx, col = make(tmp_path)
    late = add(service, days=[0, 1, 2, 3, 4])
    missed = add(service, time="05:30", days=[0, 1, 2, 3, 4])
    once = add(service, time="05:45")
    clock.to(ms(2026, 11, 2, 6, 50))  # off from 05:00 to 06:50
    again, fx = reload(service, ctx, clock, col)
    again.tick()
    assert ringing(again) == [late]
    by_id = {a["id"]: a for a in again.state()["alarms"]}
    assert by_id[once]["enabled"] is False  # its one occurrence is gone
    assert by_id[missed]["enabled"] is True
    assert ("alarm_ringing", missed) not in fx.hooks


# --- reconnects, the agent and sensors ------------------------------------------------


def test_resend_gives_one_panel_the_whole_state(tmp_path) -> None:
    service, ctx, *_ = make(tmp_path)
    add(service)
    service.resend("bedroom")
    panel_id, body = ctx.directives.to[-1]
    assert panel_id == "bedroom" and body["type"] == "alarms" and len(body["alarms"]) == 1


def test_the_agent_block_is_this_panels_next_48_hours(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    daily = add(service, label="Work", days=[0, 1, 2, 3, 4, 5, 6], sound="classic")
    add(service, time="07:00", panels=["hall"])
    snoozy = add(service, time="05:10", snooze_minutes=9)
    block = service.agent_block("bedroom")
    assert [(e["id"], e["at"]) for e in block["upcoming"]] == [
        (snoozy, ms(2026, 11, 2, 5, 10)),
        (daily, ms(2026, 11, 2, 6, 30)),
        (daily, ms(2026, 11, 3, 6, 30)),
    ]
    assert block["upcoming"][1] == {"id": daily, "at": ms(2026, 11, 2, 6, 30), "label": "Work",
                                    "snooze_minutes": 9, "sound": "classic",
                                    "rise_seconds": 60, "volume": 80}
    assert block["revision"] == service.state()["revision"] and block["ringing"] == []
    clock.to(ms(2026, 11, 2, 5, 10))
    service.tick()
    service.snooze(snoozy)
    entries = service.agent_block("bedroom")["upcoming"]
    assert (snoozy, ms(2026, 11, 2, 5, 19)) in [(e["id"], e["at"]) for e in entries]
    assert service.agent_block("hall")["upcoming"][0]["at"] == ms(2026, 11, 2, 7, 0)
    assert service.agent_block("kitchen") == {
        "revision": block["revision"] + 2, "upcoming": [], "ringing": [],
        "zone": "America/Los_Angeles", "covered_ms": 48 * schedule.HOUR_MS, "rules": []}


def rules_of(service, panel_id="bedroom") -> dict:
    return {r["id"]: r for r in service.agent_block(panel_id)["rules"]}


def test_the_agent_block_carries_each_alarms_rule(tmp_path) -> None:
    service, _ctx, _clock, _fx, _col = make(tmp_path)  # Monday 2026-11-02 05:00
    weekdays = add(service, label="Work", days=[0, 1, 2, 3, 4], sound="classic",
                   sounds=["classic", "gentle"], snooze_minutes=5, rise_seconds=30, volume=70)
    add(service, time="07:00", panels=["hall"])
    once = add(service, time="05:10")
    dated = add(service, time="08:00", date="2026-12-24")
    off = add(service, time="09:00", days=[5, 6], enabled=False)
    block = service.agent_block("bedroom")
    assert block["zone"] == "America/Los_Angeles"
    assert block["covered_ms"] == agent_view.HORIZON_MS
    rules = rules_of(service)
    assert sorted(rules) == sorted([weekdays, once, dated, off])  # not the hall's
    assert rules[weekdays] == {
        "id": weekdays, "label": "Work", "enabled": True, "time": "06:30",
        "days": [0, 1, 2, 3, 4], "once_at": None, "skip_at": None, "snooze_minutes": 5,
        "sound": "classic", "sounds": ["classic", "gentle"], "rise_seconds": 30, "volume": 70}
    # A one-off has no pattern: it carries the one time it rings, however far off.
    assert (rules[once]["days"], rules[once]["once_at"]) == ([], ms(2026, 11, 2, 5, 10))
    assert rules[dated]["once_at"] == ms(2026, 12, 24, 8, 0)
    assert (rules[off]["enabled"], rules[off]["days"]) == (False, [5, 6])
    # What an app from before the rules reads is as it was.
    assert [e["id"] for e in block["upcoming"]] == [once, weekdays, weekdays]


def test_a_rule_names_the_occurrence_skip_next_passes(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    sundays = add(service, time="09:00", days=[6])
    once = add(service, time="08:00", date="2026-12-24")
    assert rules_of(service)[sundays]["skip_at"] is None
    service.toggle_skip_next(sundays)
    service.toggle_skip_next(once)
    rules = rules_of(service)
    # Six days off, past the 48 hours `upcoming` covers: only the rule can say it.
    assert rules[sundays]["skip_at"] == ms(2026, 11, 8, 9, 0)
    assert rules[once]["skip_at"] == rules[once]["once_at"] == ms(2026, 12, 24, 8, 0)
    # Once the skipped Sunday has passed, the rule is plain again.
    clock.to(ms(2026, 11, 8, 9, 0))
    service.tick()
    assert rules_of(service)[sundays]["skip_at"] is None
    assert service.agent_block("bedroom")["ringing"] == []


def test_a_one_off_that_has_rung_has_no_rule_left_to_ring(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    once = add(service, time="05:10")
    clock.to(ms(2026, 11, 2, 5, 10))
    service.tick()
    service.snooze(once)
    rule = rules_of(service)[once]
    # Its snoozed ring is in `upcoming`; the rule must not ring it tomorrow as well.
    assert (rule["enabled"], rule["once_at"]) == (False, None)
    service.dismiss(once)
    assert rules_of(service)[once]["enabled"] is False


def test_an_alarm_changed_or_deleted_changes_its_rule(tmp_path) -> None:
    service, _ctx, _clock, _fx, _col = make(tmp_path)
    daily = add(service, days=[0, 1, 2, 3, 4, 5, 6])
    service.update(daily, {"time": "07:15", "days": [0, 2]})
    rule = rules_of(service)[daily]
    assert (rule["time"], rule["days"]) == ("07:15", [0, 2])
    service.update(daily, {"panels": ["hall"]})
    assert rules_of(service) == {} and daily in rules_of(service, "hall")
    service.delete(daily)
    assert rules_of(service, "hall") == {}


def test_a_zone_without_a_name_sends_no_rules(tmp_path) -> None:
    """A fixed offset has no daylight-saving rules a tablet could look up: it keeps
    to `upcoming`, as with a server from before the rules."""
    service, ctx, clock, _fx, col = make(tmp_path)
    add(service, days=[0, 1, 2, 3, 4, 5, 6])
    fixed = AlarmService(ctx, col, clock=clock, zone=lambda: timezone(timedelta(hours=-8)),
                         effects=Effects())
    block = fixed.agent_block("bedroom")
    assert set(block) == {"revision", "upcoming", "ringing"} and len(block["upcoming"]) == 2
    assert agent_view.zone_name(UTC) == "UTC"


def test_the_agent_block_names_what_rings_here_now(tmp_path) -> None:
    service, _ctx, clock, _fx, _col = make(tmp_path)
    here = add(service)
    add(service, panels=["hall"])
    assert service.agent_block("bedroom")["ringing"] == []
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    assert service.agent_block("bedroom")["ringing"] == [here]
    service.snooze(here)
    assert service.agent_block("bedroom")["ringing"] == []
    clock.add(9 * MIN)
    service.tick()
    assert service.agent_block("bedroom")["ringing"] == [here]
    service.dismiss(here)
    assert service.agent_block("bedroom")["ringing"] == []


def test_sensors_name_the_next_ring_per_person_and_panel(tmp_path) -> None:
    service, _ctx, _clock, fx, _col = make(tmp_path)
    add(service, person="person_alex", days=[0, 1, 2, 3, 4])
    add(service, time="07:00", panels=["hall"], enabled=False)
    assert fx.sensors[("person", "alex")] == ("Alex", "2026-11-02T06:30:00-08:00")
    assert fx.sensors[("panel", "bedroom")] == ("Bedroom", "2026-11-02T06:30:00-08:00")
    assert fx.sensors[("panel", "hall")] == ("Hall", None)


# --- waking the screens -------------------------------------------------------------


def test_ringing_wakes_exactly_the_alarms_panels(tmp_path) -> None:
    from homeframe.alarms.effects import HouseEffects

    service, ctx, clock, _fx, col = make(tmp_path)
    forced: list[tuple[str, str]] = []
    noted: list[str] = []
    ctx.screens = SimpleNamespace(
        force=lambda pid, target, source="": forced.append((pid, target)),
        note_activity=lambda pid, source="": noted.append(pid),
    )
    service = AlarmService(ctx, col, clock=clock, zone=lambda: ZONE, effects=HouseEffects(ctx))
    alarm_id = add(service, panels=["bedroom", "hall"], snooze_minutes=5)
    add(service, time="07:00", panels=["hall"])
    ctx.directives.to.clear()
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    power = [(p, d) for p, d in ctx.directives.to if d["type"] in ("screen_power", "brightness")]
    assert power == [
        ("bedroom", {"type": "screen_power", "on": True}),
        ("bedroom", {"type": "brightness", "percent": 100}),
        ("hall", {"type": "screen_power", "on": True}),
        ("hall", {"type": "brightness", "percent": 100}),
    ]
    assert forced == [("bedroom", "awake"), ("hall", "awake")]
    clock.add(1000)
    service.tick()
    assert noted[-2:] == ["bedroom", "hall"]  # held awake while it rings
    # A snoozed alarm that rings again wakes them again.
    service.snooze(alarm_id)
    ctx.directives.to.clear()
    clock.add(5 * MIN)
    service.tick()
    assert [p for p, d in ctx.directives.to if d["type"] == "screen_power"] == ["bedroom", "hall"]


# --- sounds and the defaults ----------------------------------------------------


def test_the_defaults_fill_what_a_screen_does_not_say(tmp_path) -> None:
    service, *_ = make(tmp_path)
    service.set_defaults({"sound": "birdsong", "rise_seconds": 300, "volume": 60,
                          "snooze_minutes": 5, "person_by_panel": {"bedroom": "person_alex"}})
    alarm = service.get(add(service, from_screen=True))
    assert (alarm.sound, alarm.rise_seconds, alarm.volume, alarm.snooze_minutes) == (
        "birdsong", 300, 60, 5)
    # The screen beside Alex's side of the bed sets Alex's alarms...
    assert alarm.person == "person_alex"
    # ...and what a screen does say wins.
    assert service.get(add(service, from_screen=True, person="person_sam")).person == "person_sam"
    assert service.get(add(service, from_screen=True, sound="chimes")).sound == "chimes"
    # Set in the admin with nobody chosen, it stays nobody's.
    assert service.get(add(service)).person is None


def test_a_set_of_sounds_is_taken_in_turn_a_day_at_a_time(tmp_path) -> None:
    service, *_ = make(tmp_path)
    alarm = service.get(add(service, sounds=["birdsong", "chimes", "piano"]))
    day = 24 * 3600 * 1000
    at = ms(2026, 11, 2, 6, 30)
    turns = [alarm.sound_at(at + n * day) for n in range(4)]
    assert sorted(turns[:3]) == ["birdsong", "chimes", "piano"] and turns[3] == turns[0]
    # The upcoming ring says which, so a screen and the tablet ring the same one.
    first = service.state()["upcoming"][0]
    assert first["sound"] == alarm.sound_at(first["at"])


def test_an_unknown_sound_is_refused(tmp_path) -> None:
    service, *_ = make(tmp_path)
    with pytest.raises(AlarmError, match="No such sound"):
        add(service, sound="kazoo")
    with pytest.raises(AlarmError, match="No such sound"):
        service.set_defaults({"sounds": ["birdsong", "kazoo"]})


def test_an_alarm_with_speakers_rings_them_and_silences_them(tmp_path) -> None:
    service, _ctx, clock, fx, _ = make(tmp_path)
    alarm_id = add(service, speakers=["media_player.bedroom"], sound="birdsong", volume=50)
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    assert fx.rung == [(alarm_id, ["media_player.bedroom"], "birdsong", 60, 50)]
    service.snooze(alarm_id)
    assert fx.stopped == [alarm_id]


def test_a_bedside_starts_its_sleep_sound_once_when_its_person_gets_into_bed(tmp_path) -> None:
    service, ctx, clock, _fx, _ = make(tmp_path)
    bedside = SimpleNamespace(id="bedroom", name="Bedroom", platform="android",
                              screen=SimpleNamespace(night_follows="sensor.alex_sleep"))
    ctx.panels.list = lambda: [bedside]
    played = []
    service.sleep.play = lambda panel, sound, **kw: played.append((panel, sound, kw))
    service.sleep.block = lambda panel: {"playing": False}
    ctx.states.set("sensor.alex_sleep", "awake")
    service.tick()
    ctx.states.set("sensor.alex_sleep", "in_bed")
    service.tick()
    assert played == []  # off until the admin turns it on
    service.set_defaults({"bedtime_sound": {"enabled": True, "sound": "birdsong", "volume": 25}})
    ctx.states.set("sensor.alex_sleep", "awake")
    service.tick()
    ctx.states.set("sensor.alex_sleep", "in_bed")
    service.tick()
    assert played == [("bedroom", "birdsong", {"volume": 25, "minutes": 60})]
    # Up and back to bed in the night: not again.
    for state in ("awake", "in_bed"):
        clock.add(3600_000)
        ctx.states.set("sensor.alex_sleep", state)
        service.tick()
    assert len(played) == 1


def test_the_state_a_screen_gets_names_the_zone_and_how_far_upcoming_reaches(tmp_path) -> None:
    """#187: a page that loses the server rings a repeating alarm from its rule
    past `upcoming`, in the house's zone."""
    service, _ctx, _clock, _fx, _col = make(tmp_path)
    body = service.state()
    assert body["zone"] == "America/Los_Angeles"
    assert body["covered_ms"] == 48 * schedule.HOUR_MS
