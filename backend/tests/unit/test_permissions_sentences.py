"""Sentence-trigger automations a Kid or Guest tablet's voice would still run
(#109, permissions/sentences.py): which automations are listed (a sentence
trigger, something it does reaches a lock, the alarm, a garage door or a door,
no condition on the device that heard it), and when they are looked for."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from homeframe.permissions.model import Options, PermissionsConfig
from homeframe.permissions.policy import Fact
from homeframe.permissions.scenes import SceneGuard, Unreachable
from homeframe.permissions.sentences import (
    SentenceGuard,
    device_limited,
    inspect_automation,
    sentences,
)

FACTS = {
    "light.lounge": Fact("light", "lounge", None, "Lounge"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "cover.garage_door": Fact("cover", "garage", "garage", "Garage door"),
    "alarm_control_panel.home": Fact("alarm_control_panel", None, None, "Alarm"),
    "automation.unlock_by_voice": Fact("automation", None, None, "Unlock by voice"),
}

UNLOCK = {"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}}
LAMP = {"action": "light.turn_on", "target": {"entity_id": "light.lounge"}}
ADULTS_ONLY = {"condition": "template",
               "value_template": "{{ trigger.device_id in ['abc123'] }}"}


def heard(*commands: str, key: str = "trigger") -> dict[str, Any]:
    return {key: "conversation", "command": list(commands)}


def automation(*steps: Any, triggers: Any = None, **extra: Any) -> dict[str, Any]:
    return {"alias": "An automation",
            "triggers": [heard("unlock the front door")] if triggers is None else triggers,
            "actions": list(steps), **extra}


class FakeHa:
    def __init__(self, automations=None, scripts=None, offline=False) -> None:
        self.configs: dict[str, Any] = automations or {}
        self.scripts: dict[str, Any] = scripts or {}
        self.offline = offline

    async def automations(self):
        if self.offline:
            raise Unreachable()
        return list(self.configs)

    async def automation(self, entity_id):
        if self.offline:
            raise Unreachable()
        return self.configs.get(entity_id)

    async def script(self, entity_id):
        return self.scripts.get(entity_id)

    async def scene(self, entity_id):
        return None

    def fact(self, entity_id):
        return FACTS.get(entity_id)

    def expand(self, kind, ident, domain):
        return None


def look(config: dict[str, Any], **ha: Any):
    source = FakeHa(automations={"automation.one": config}, **ha)
    return asyncio.run(inspect_automation("automation.one", source))


# --- which automations ----------------------------------------------------------


def test_a_sentence_trigger_is_read_in_both_spellings() -> None:
    assert sentences({"triggers": [heard("open up", "unlock [the] door")]}) == (
        "open up", "unlock [the] door")
    # As Home Assistant wrote them before 2024.10, and one trigger not in a list.
    assert sentences({"trigger": {"platform": "conversation", "command": "open up"}}) == (
        "open up",)
    assert sentences({"triggers": [{"trigger": "state", "entity_id": "light.lounge"}]}) == ()
    assert sentences({"triggers": [{**heard("open up"), "enabled": False}]}) == ()
    assert sentences({}) == ()


@pytest.mark.parametrize("step", [
    UNLOCK,
    {"action": "cover.open_cover", "target": {"entity_id": "cover.garage_door"}},
    {"action": "alarm_control_panel.alarm_disarm",
     "target": {"entity_id": "alarm_control_panel.home"}},
    # Behind a choice, and through a script it runs.
    {"if": [], "then": [LAMP], "else": [UNLOCK]},
    {"action": "script.let_in"},
])
def test_one_that_reaches_a_lock_the_alarm_or_the_garage_is_listed(step) -> None:
    found = look(automation(LAMP, step), scripts={"script.let_in": {"sequence": [UNLOCK]}})
    assert found is not None and found.why == "sensitive"
    assert found.sentences == ("unlock the front door",)
    assert found.touches in ("lock.front_door", "cover.garage_door", "alarm_control_panel.home")


def test_one_that_only_switches_a_lamp_is_not() -> None:
    assert look(automation(LAMP)) is None
    assert look(automation(LAMP, {"set_conversation_response": "Done"})) is None


def test_one_without_a_sentence_trigger_is_not_whatever_it_does() -> None:
    assert look(automation(UNLOCK, triggers=[{"trigger": "state", "entity_id": "x.y"}])) is None


def test_what_cannot_be_read_is_said_not_passed_over() -> None:
    found = look(automation({"action": "homeassistant.turn_on",
                             "target": {"entity_id": "{{ trigger.slots.thing }}"}}))
    assert found is not None and (found.why, found.touches) == ("unreadable", None)


def test_a_blueprint_automation_is_not_listed() -> None:
    assert look({"alias": "From a blueprint", "use_blueprint": {"path": "a/b.yaml"}}) is None


@pytest.mark.parametrize("conditions", [
    [ADULTS_ONLY],
    ["{{ trigger.device_id == 'abc123' }}"],
    [{"condition": "and", "conditions": [ADULTS_ONLY, {"condition": "sun", "after": "sunrise"}]}],
    [{"condition": "not", "conditions": [
        {"condition": "template", "value_template": "{{ trigger.device_id in ['kid1'] }}"}]}],
    [{"condition": "template", "value_template": "{{ trigger.satellite_id != 'x.kid' }}"}],
])
def test_a_condition_on_the_device_that_heard_it_is_the_fix(conditions) -> None:
    assert device_limited({"conditions": conditions})
    assert look(automation(UNLOCK, conditions=conditions)) is None
    # The older spelling too.
    assert look(automation(UNLOCK, condition=conditions)) is None


@pytest.mark.adversarial
@pytest.mark.parametrize("conditions", [
    [],
    [{"condition": "sun", "after": "sunrise"}],
    [{"condition": "template", "value_template": "{{ is_state('person.sam', 'home') }}"}],
    # Any of these: the other branch lets every device through.
    [{"condition": "or", "conditions": [ADULTS_ONLY, {"condition": "sun", "after": "sunrise"}]}],
    [{**ADULTS_ONLY, "enabled": False}],
])
def test_any_other_condition_is_not(conditions) -> None:
    assert not device_limited({"conditions": conditions})
    assert look(automation(UNLOCK, conditions=conditions)) is not None


# --- looked for, and kept --------------------------------------------------------


class Ctx:
    def __init__(self) -> None:
        config = PermissionsConfig(options={"kid": Options()})
        self.permissions = type("P", (), {"get": lambda _self: config,
                                          "facts": lambda _self, e: FACTS.get(e)})()
        self.audit = None


def guard_for(ha: FakeHa, *, wanted: bool = True) -> SentenceGuard:
    guard = SentenceGuard(Ctx(), source=lambda: ha)
    guard.wanted = lambda: wanted  # type: ignore[method-assign]
    return guard


def test_the_admin_is_shown_each_one_with_its_sentences_and_what_it_reaches() -> None:
    ha = FakeHa(automations={
        "automation.unlock_by_voice": automation(UNLOCK, triggers=[heard("open up", "let me in")]),
        "automation.lamp": automation(LAMP),
    })
    guard = guard_for(ha)
    assert guard.stale() and guard.status() == {"checked_at": None, "automations": []}
    asyncio.run(guard.scan())
    status = guard.status()
    assert not guard.stale() and status["checked_at"] is not None
    assert status["automations"] == [{
        "entity_id": "automation.unlock_by_voice", "name": "Unlock by voice",
        "sentences": ["open up", "let me in"], "why": "sensitive",
        "touches": "lock.front_door", "touches_name": "Front door",
    }]
    # The fix in Home Assistant: at the next look it is gone.
    ha.configs["automation.unlock_by_voice"]["conditions"] = [ADULTS_ONLY]
    asyncio.run(guard.scan())
    assert guard.status()["automations"] == []


def test_home_assistant_away_keeps_the_last_answer() -> None:
    ha = FakeHa(automations={"automation.unlock_by_voice": automation(UNLOCK)})
    guard = guard_for(ha)
    asyncio.run(guard.scan())
    ha.offline = True
    asyncio.run(guard.scan())
    assert len(guard.status()["automations"]) == 1


def test_with_no_kid_or_guest_tablet_nothing_is_read_or_shown() -> None:
    ha = FakeHa(automations={"automation.unlock_by_voice": automation(UNLOCK)})
    asked = []
    ha.automations = lambda: asked.append(1)  # type: ignore[method-assign]
    guard = guard_for(ha, wanted=False)
    asyncio.run(guard.scan())
    assert asked == [] and not guard.stale()
    assert guard.status() == {"checked_at": None, "automations": []}


def test_they_are_looked_for_when_the_approved_scenes_are_checked_again() -> None:
    ha = FakeHa(automations={"automation.unlock_by_voice": automation(UNLOCK)})
    ctx = Ctx()
    ctx.permissions.sentences = guard_for(ha)
    scenes = SceneGuard(ctx, source=lambda: ha)
    asyncio.run(scenes.check_all())
    assert len(ctx.permissions.sentences.status()["automations"]) == 1
    # A reload of Home Assistant's automations looks again, with no scene approved.
    called = []
    scenes.schedule = lambda *a: called.append(a)  # type: ignore[method-assign]
    scenes.on_event({"data": {"domain": "light", "service": "turn_on"}})
    assert called == []
    scenes.on_event({"data": {"domain": "automation", "service": "reload"}})
    assert len(called) == 1
    # Nobody to warn and nothing approved: a reload asks nothing.
    ctx.permissions.sentences = guard_for(ha, wanted=False)
    scenes.on_event({"data": {"domain": "automation", "service": "reload"}})
    assert len(called) == 1
