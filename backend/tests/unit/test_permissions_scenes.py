"""Approved scenes and scripts for Kid and Guest (#65, permissions/scenes.py):
each one followed through Home Assistant's definitions to everything it would
touch, refused when that is a lock, the alarm, a garage door, a gate or a
door, or when Homeframe can't read it; and the taps' check runs only the ones
whose last check said yes."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import pytest

from homeframe.permissions.model import Options, PermissionsConfig, VoiceOptions
from homeframe.permissions.policy import Fact, blocked, check_call, policy_for
from homeframe.permissions.scenes import SceneGuard, Unreachable, inspect

FACTS = {
    "light.lounge": Fact("light", "lounge", None, "Lounge"),
    "light.porch": Fact("light", "porch", None, "Porch"),
    "media_player.tv": Fact("media_player", "lounge", "tv", "TV"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "cover.blind": Fact("cover", "lounge", "blind", "Lounge blind"),
    "cover.patio": Fact("cover", "lounge", "door", "Patio door"),
    "switch.relay_2": Fact("switch", "garage", None, "Gate opener"),
    "alarm_control_panel.home": Fact("alarm_control_panel", None, None, "Alarm"),
}
#: area/device/floor -> entities in it.
PLACES = {
    ("area_id", "lounge"): ["light.lounge", "media_player.tv", "cover.blind", "cover.patio"],
    ("area_id", "hall"): ["lock.front_door"],
    ("device_id", "dev_lock"): ["lock.front_door"],
    ("device_id", "dev_lamp"): ["light.lounge"],
    ("floor_id", "ground"): ["light.lounge", "lock.front_door"],
}


class FakeHa:
    def __init__(self, scripts=None, automations=None, scenes=None, offline=False) -> None:
        self.scripts: dict[str, Any] = scripts or {}
        self.automations: dict[str, Any] = automations or {}
        self.scenes: dict[str, Any] = scenes or {}
        self.offline = offline
        self.reads = 0

    async def script(self, entity_id):
        if self.offline:
            raise Unreachable()
        self.reads += 1
        return self.scripts.get(entity_id)

    async def automation(self, entity_id):
        if self.offline:
            raise Unreachable()
        return self.automations.get(entity_id)

    async def scene(self, entity_id):
        if self.offline:
            raise Unreachable()
        return self.scenes.get(entity_id)

    def fact(self, entity_id):
        return FACTS.get(entity_id)

    def expand(self, kind, ident, domain):
        members = PLACES.get((kind, ident))
        if members is None:
            return None
        return [m for m in members if domain is None or m.partition(".")[0] == domain]


def run(entity_id: str, ha: FakeHa):
    return asyncio.run(inspect(entity_id, ha))


def script(*steps) -> dict:
    return {"alias": "x", "sequence": list(steps)}


def test_a_script_that_only_dims_the_lights_is_approved() -> None:
    ha = FakeHa(scripts={"script.movie_night": script(
        {"action": "light.turn_on", "target": {"entity_id": "light.lounge"},
         "data": {"brightness_pct": 20}},
        {"action": "media_player.turn_on", "target": {"area_id": "lounge"}},
        {"delay": "00:00:02"},
        {"event": "movie_started"},
        {"condition": "state", "entity_id": "light.porch", "state": "on"},
    )})
    result = run("script.movie_night", ha)
    assert result.ok and result.why is None


@pytest.mark.adversarial
@pytest.mark.parametrize("step", [
    {"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}},
    {"service": "lock.lock", "entity_id": "lock.front_door"},
    {"action": "homeassistant.toggle", "target": {"entity_id": "lock.front_door"}},
    {"action": "alarm_control_panel.alarm_disarm",
     "target": {"entity_id": "alarm_control_panel.home"}},
    {"action": "cover.open_cover", "target": {"entity_id": "cover.patio"}},
    {"action": "switch.turn_on", "target": {"entity_id": "switch.relay_2"}},
    {"action": "cover.open_cover", "target": {"area_id": "lounge"}},
    {"action": "homeassistant.turn_off", "target": {"floor_id": "ground"}},
    {"domain": "lock", "type": "unlock", "device_id": "dev_lock", "entity_id": "abc123"},
    {"action": "rest_command.open_garage"},
    {"action": "shell_command.unlock_front"},
    {"choose": [{"conditions": [], "sequence": [
        {"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}}]}]},
    {"if": [], "then": [],
     "else": [{"action": "cover.open_cover", "data": {"entity_id": "cover.patio"}}]},
    {"repeat": {"count": 2,
                "sequence": [{"action": "lock.unlock", "entity_id": "lock.front_door"}]}},
    {"parallel": [{"sequence": [{"action": "lock.unlock", "entity_id": "lock.front_door"}]}]},
    {"sequence": [{"action": "scene.apply",
                   "data": {"entities": {"lock.front_door": "unlocked"}}}]},
])
def test_any_step_that_reaches_the_house_is_refused(step) -> None:
    ha = FakeHa(scripts={"script.movie_night": script(
        {"action": "light.turn_on", "target": {"entity_id": "light.lounge"}}, step)})
    result = run("script.movie_night", ha)
    assert not result.ok
    assert result.why == "sensitive"


@pytest.mark.adversarial
def test_nested_scripts_automations_and_scenes_are_followed() -> None:
    ha = FakeHa(
        scripts={
            "script.movie_night": script({"action": "script.turn_on",
                                          "target": {"entity_id": "script.wind_down"}}),
            "script.wind_down": script({"action": "automation.trigger",
                                        "target": {"entity_id": "automation.night"}}),
        },
        automations={"automation.night": {"triggers": [], "actions": [
            {"scene": "scene.lights_out"}]}},
        scenes={"scene.lights_out": ["light.lounge", "lock.front_door"]},
    )
    result = run("script.movie_night", ha)
    assert (result.ok, result.why, result.touches) == (False, "sensitive", "lock.front_door")
    assert result.via == ("script.wind_down", "automation.night", "scene.lights_out")


def test_a_script_called_as_a_service_is_followed_too() -> None:
    ha = FakeHa(scripts={
        "script.movie_night": script({"action": "script.lock_up"}),
        "script.lock_up": script({"action": "lock.lock", "entity_id": "lock.front_door"}),
    })
    assert run("script.movie_night", ha).touches == "lock.front_door"


def test_a_loop_of_scripts_ends() -> None:
    ha = FakeHa(scripts={
        "script.a": script({"action": "script.b"}),
        "script.b": script({"action": "script.a"},
                           {"action": "light.turn_off", "target": {"entity_id": "light.porch"}}),
    })
    assert run("script.a", ha).ok


def test_turning_a_script_off_runs_nothing() -> None:
    ha = FakeHa(scripts={"script.stop": script(
        {"action": "script.turn_off", "target": {"entity_id": "script.lock_up"}})})
    assert run("script.stop", ha).ok


def test_a_scene_is_its_entities() -> None:
    ha = FakeHa(scenes={"scene.cozy": ["light.lounge", "cover.blind"],
                        "scene.leaving": ["light.lounge", "cover.patio"]})
    assert run("scene.cozy", ha).ok
    assert run("scene.leaving", ha).touches == "cover.patio"


@pytest.mark.adversarial
@pytest.mark.parametrize(("ha", "why"), [
    (FakeHa(scripts={"script.x": script(
        {"action": "light.turn_on", "target": {"entity_id": "{{ states('input_text.which') }}"}})}),
     "template"),
    (FakeHa(scripts={"script.x": script({"action": "{{ what }}"})}), "template"),
    (FakeHa(scripts={"script.x": script(
        {"action": "light.turn_on", "target": {"label_id": "kids"}})}), "target"),
    (FakeHa(scripts={"script.x": script(
        {"action": "light.turn_on", "target": {"area_id": "nowhere"}})}), "target"),
    (FakeHa(scripts={"script.x": {"use_blueprint": {"path": "x.yaml", "input": {}}}}), "blueprint"),
    (FakeHa(scripts={"script.x": script({"something_new": {}})}), "unreadable"),
    (FakeHa(), "missing"),
    (FakeHa(offline=True), "offline"),
])
def test_what_cant_be_read_is_refused_not_guessed(ha, why) -> None:
    result = run("script.x", ha)
    assert (result.ok, result.why) == (False, why)


def test_a_scene_home_assistant_lists_no_entities_for_is_refused() -> None:
    assert run("scene.hue_relax", FakeHa()).why == "unreadable"


def test_a_garage_script_is_refused_by_its_name() -> None:
    ha = FakeHa(scripts={"script.open_garage": script({"delay": 1})})
    assert run("script.open_garage", ha).why == "sensitive"


def test_disabled_steps_are_skipped() -> None:
    ha = FakeHa(scripts={"script.x": script(
        {"action": "lock.unlock", "entity_id": "lock.front_door", "enabled": False})})
    assert run("script.x", ha).ok


# --- the list itself ------------------------------------------------------------


def test_the_list_is_the_profiles_and_an_old_voice_list_moves_there() -> None:
    options = Options(voice=VoiceOptions(scenes=["Scene.Bedtime"]), scenes=["script.story"])
    assert options.scenes == ["script.story", "scene.bedtime"]
    assert options.voice is not None and options.voice.scenes == []
    stored = PermissionsConfig.model_validate(
        {"options": {"kid": {"voice": {"scenes": ["scene.bedtime"]}}}})
    assert stored.options["kid"].scenes == ["scene.bedtime"]


def test_only_kid_and_guest_have_the_list() -> None:
    with pytest.raises(ValueError, match="Kid and Guest"):
        PermissionsConfig(options={"simple": Options(scenes=["scene.bedtime"])})
    with pytest.raises(ValueError, match="not a scene or a script"):
        Options(scenes=["lock.front_door"])


# --- the taps -------------------------------------------------------------------

NOON = datetime(2026, 12, 3, 12, 0)


def facts(entity_id):
    return FACTS.get(entity_id)


def tap(policy, domain, service, *refs):
    return check_call([policy], domain, service, set(refs), facts=facts, now=NOON)


@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_an_approved_and_checked_scene_runs_and_nothing_else_does(profile) -> None:
    policy = policy_for(profile, Options(), here="lounge",
                        scenes={"scene.cozy", "script.movie_night"})
    assert tap(policy, "scene", "turn_on", "scene.cozy") is None
    assert tap(policy, "script", "turn_on", "script.movie_night") is None
    assert tap(policy, "script", "movie_night") is None
    assert tap(policy, "script", "turn_off", "script.movie_night") is None
    assert tap(policy, "homeassistant", "turn_on", "scene.cozy") is None
    assert tap(policy, "scene", "turn_on", "scene.other").why == "kind"
    assert tap(policy, "script", "other") is not None
    assert tap(policy, "scene", "turn_on", "scene.cozy", "scene.other") is not None
    assert tap(policy, "scene", "apply", "scene.cozy") is not None
    assert tap(policy, "script", "reload") is not None
    assert not blocked([policy], "scene.cozy", facts)
    assert blocked([policy], "scene.other", facts)


@pytest.mark.adversarial
def test_an_approved_script_cannot_carry_a_lock_in_its_data() -> None:
    policy = policy_for("kid", Options(), scenes={"script.movie_night"})
    refusal = check_call([policy], "script", "movie_night", {"lock.front_door"},
                         facts=facts, now=NOON)
    assert refusal is not None and refusal.why == "sensitive"


def test_an_ended_guest_runs_nothing() -> None:
    policy = policy_for("guest", Options(), scenes={"scene.cozy"}, ended=True)
    assert tap(policy, "scene", "turn_on", "scene.cozy").reason == "ended"


def test_simple_does_not_take_the_list() -> None:
    assert policy_for("simple", Options(), scenes={"scene.cozy"}).scenes == frozenset()


# --- the guard ------------------------------------------------------------------


class Ctx:
    def __init__(self, scenes) -> None:
        config = PermissionsConfig(options={"kid": Options(scenes=scenes)})
        self.permissions = type("P", (), {"get": lambda _self: config,
                                          "facts": lambda _self, e: FACTS.get(e)})()
        self.audit = None


def test_the_guard_allows_only_what_its_last_check_said_yes_to() -> None:
    ha = FakeHa(scripts={"script.movie_night": script(
        {"action": "light.turn_on", "target": {"entity_id": "light.lounge"}})})
    ctx = Ctx(["script.movie_night", "scene.cozy"])
    guard = SceneGuard(ctx, source=lambda: ha)
    # Before any check: nothing.
    assert guard.allowed(["script.movie_night"]) == frozenset()
    asyncio.run(guard.check_all())
    assert guard.allowed(["script.movie_night", "scene.cozy"]) == {"script.movie_night"}
    status = guard.status()
    assert status["scene.cozy"]["why"] == "unreadable"
    # Home Assistant's script changes: the next check refuses it.
    ha.scripts["script.movie_night"]["sequence"].append(
        {"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}})
    asyncio.run(guard.check_all())
    assert guard.allowed(["script.movie_night"]) == frozenset()
    assert guard.status()["script.movie_night"]["touches"] == "lock.front_door"
    assert guard.status()["script.movie_night"]["touches_name"] == "Front door"


def test_home_assistant_away_keeps_the_last_answer() -> None:
    ha = FakeHa(scripts={"script.movie_night": script({"delay": 1})})
    guard = SceneGuard(Ctx(["script.movie_night"]), source=lambda: ha)
    asyncio.run(guard.check_all())
    ha.offline = True
    asyncio.run(guard.check_all())
    assert guard.ok("script.movie_night")


def test_a_reload_schedules_a_check() -> None:
    guard = SceneGuard(Ctx(["script.movie_night"]), source=lambda: FakeHa())
    called = []
    guard.schedule = lambda *a: called.append(a)  # type: ignore[method-assign]
    guard.on_event({"data": {"domain": "light", "service": "turn_on"}})
    assert called == []
    guard.on_event({"data": {"domain": "script", "service": "reload"}})
    guard.on_event({"data": {"domain": "scene", "service": "reload"}})
    assert len(called) == 2
