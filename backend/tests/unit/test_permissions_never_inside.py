"""A person's "Never allowed" inside a scene, a script or an automation
(#150, docs/PERMISSIONS.md "One person's overrides"): the walk lists what each
one acts on (`reach`), and the check refuses that person one that reaches a
kind they may never use, naming the thing, or one Homeframe can't read.

The road through the service funnel and the audit trail is in
tests/integration/test_permissions_overrides.py.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from homeframe.permissions.model import Options, PermissionsConfig
from homeframe.permissions.policy import (
    Fact,
    check_call,
    policy_for,
    with_denials,
)
from homeframe.permissions.scenes import SceneGuard, SceneReach, reach
from homeframe.permissions.voice import VoicePolicy, check_voice
from tests.unit.test_permissions_scenes import FACTS, FakeHa, script

facts = {
    **FACTS,
    "camera.porch": Fact("camera", "porch", None, "Porch camera"),
    "scene.movie_night": Fact("scene", None, None, "Movie night"),
    "scene.cozy": Fact("scene", None, None, "Cozy"),
    "script.bedtime": Fact("script", None, None, "Bedtime"),
}.get
NOW = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)

#: What each one acts on, as the guard last read it.
READ = {
    "scene.movie_night": ("light.lounge", "media_player.tv"),
    "scene.cozy": ("light.lounge", "cover.blind"),
    "script.bedtime": ("light.porch", "lock.front_door"),
    "script.peek": ("camera.porch",),
}


def inside(entity_id: str):
    return READ.get(entity_id)


def adult_denied(*capabilities: str):
    policy = with_denials(None, "adult", {c: "deny" for c in capabilities})
    from dataclasses import replace

    return replace(policy, inside=inside)


def refusal(policy, domain: str, service: str, *refs: str):
    return check_call([policy], domain, service, set(refs), facts=facts, now=NOW)


# --- the walk --------------------------------------------------------------------


def test_the_walk_lists_everything_a_script_reaches_locks_included() -> None:
    ha = FakeHa(
        scripts={"script.bedtime": script(
            {"action": "light.turn_off", "target": {"area_id": "lounge"}},
            {"action": "lock.lock", "target": {"entity_id": "lock.front_door"}},
            {"action": "scene.turn_on", "target": {"entity_id": "scene.dim"}},
        )},
        scenes={"scene.dim": ["light.porch", "media_player.tv"]},
    )
    found = asyncio.run(reach("script.bedtime", ha))
    assert found.ok
    # An Adult may run a lock: listed, not refused, for the "Never" check to read.
    # A light's service on a room reaches the room's lights only.
    assert set(found.entities) == {"light.lounge", "lock.front_door", "light.porch",
                                   "media_player.tv"}


def test_what_cant_be_read_is_not_guessed() -> None:
    ha = FakeHa(scripts={"script.x": script(
        {"action": "{{ 'light.turn_on' }}", "target": {"entity_id": "light.lounge"}})})
    found = asyncio.run(reach("script.x", ha))
    assert not found.ok and found.why == "template"
    assert asyncio.run(reach("script.missing", FakeHa())).why == "missing"


# --- the check -------------------------------------------------------------------


def test_a_scene_that_reaches_a_denied_kind_is_refused_naming_the_thing() -> None:
    policy = adult_denied("media")
    refused = refusal(policy, "scene", "turn_on", "scene.movie_night")
    assert refused is not None
    assert (refused.why, refused.touches, refused.via) == (
        "override", "media_player.tv", "scene.movie_night")
    # A scene that stays clear of it runs, as before.
    assert refusal(policy, "scene", "turn_on", "scene.cozy") is None
    # The thing itself, directly, as before #150.
    assert refusal(policy, "media_player", "turn_on", "media_player.tv") is not None


@pytest.mark.parametrize(("domain", "service", "refs"), [
    ("script", "turn_on", ("script.bedtime",)),
    ("script", "bedtime", ()),                       # a script called as a service
    ("homeassistant", "turn_on", ("script.bedtime",)),
    ("script", "toggle", ("script.bedtime",)),
])
def test_every_way_of_running_one_is_held(domain, service, refs) -> None:
    refused = refusal(adult_denied("lights"), domain, service, *refs)
    assert refused is not None and refused.touches == "light.porch"
    assert refused.via == "script.bedtime"


def test_turning_a_script_off_runs_nothing_so_is_not_held() -> None:
    assert refusal(adult_denied("lights"), "script", "turn_off", "script.bedtime") is None


def test_one_that_cant_be_read_is_refused_for_a_person_with_a_never() -> None:
    refused = refusal(adult_denied("lights"), "script", "turn_on", "script.unread")
    assert refused is not None
    assert (refused.why, refused.touches, refused.via) == ("override", None, "script.unread")
    # Without any "Never", nothing is read and nothing changes.
    assert check_call([], "script", "turn_on", {"script.unread"}, facts=facts, now=NOW) is None


@pytest.mark.parametrize(("denied", "runs"), [
    ("cameras", "script.peek"),          # a camera inside
    ("music", "scene.movie_night"),      # the speakers inside
    ("covers", "scene.cozy"),
])
def test_the_cameras_and_the_music_reach_inside_too(denied, runs) -> None:
    assert refusal(adult_denied(denied), "script" if runs.startswith("script") else "scene",
                   "turn_on", runs) is not None


def test_a_kid_approved_scene_is_held_to_their_never_too() -> None:
    kid = policy_for("kid", Options(kinds=["lights", "media"]),
                     scenes=["scene.movie_night"])
    from dataclasses import replace

    assert refusal(kid, "scene", "turn_on", "scene.movie_night") is None
    denied = replace(with_denials(kid, "kid", {"media": "deny"}), inside=inside)
    refused = refusal(denied, "scene", "turn_on", "scene.movie_night")
    assert refused is not None and refused.touches == "media_player.tv"
    assert refused.reason == "ask_adult"


def test_no_never_reads_nothing() -> None:
    kid = policy_for("kid", Options(kinds=["lights"]), scenes=["scene.movie_night"])
    assert kid.never == frozenset() and kid.inside is None
    assert refusal(kid, "scene", "turn_on", "scene.movie_night") is None


# --- by voice --------------------------------------------------------------------


def test_the_scoped_voice_holds_an_approved_scene_to_the_never() -> None:
    voice = VoicePolicy(profile="kid", allow=frozenset({"lights"}), room="lounge",
                        scenes=frozenset({"scene.movie_night", "scene.cozy"}),
                        never=frozenset({"media_player"}), inside=inside)
    verdict = check_voice(voice, "HassTurnOn", ["scene.movie_night"], facts=facts, now=NOW)
    assert not verdict.allow
    assert (verdict.why, verdict.target) == ("override", "media_player.tv")
    assert check_voice(voice, "HassTurnOn", ["scene.cozy"], facts=facts, now=NOW).allow
    unread = VoicePolicy(profile="kid", allow=frozenset(), room="lounge",
                         scenes=frozenset({"scene.other"}),
                         never=frozenset({"media_player"}), inside=inside)
    assert check_voice(unread, "HassTurnOn", ["scene.other"], facts=facts, now=NOW).why == \
        "override"


# --- the guard -------------------------------------------------------------------


class Runnables(FakeHa):
    async def runnables(self):
        return sorted([*self.scripts, *self.scenes, *self.automations])


class Ctx:
    def __init__(self, overrides) -> None:
        config = PermissionsConfig(overrides=overrides)
        self.permissions = type("P", (), {"get": lambda _self: config,
                                          "facts": lambda _self, e: facts(e)})()
        self.audit = None


def test_the_guard_reads_them_only_while_somebody_has_a_never() -> None:
    ha = Runnables(scripts={"script.bedtime": script(
        {"action": "light.turn_off", "target": {"entity_id": "light.porch"}})},
        scenes={"scene.cozy": ["light.lounge"]})
    nobody = SceneGuard(Ctx({"sam": {"lights": "allow"}}), source=lambda: ha)
    asyncio.run(nobody.check_all())
    assert nobody.reach_of("script.bedtime") is None
    guard = SceneGuard(Ctx({"sam": {"media": "deny"}}), source=lambda: ha)
    guard.schedule = lambda *a: None  # type: ignore[method-assign]
    asyncio.run(guard.check_all())
    assert guard.inside("script.bedtime") == ("light.porch",)
    assert guard.inside("scene.cozy") == ("light.lounge",)
    assert guard.inside("scene.new") is None
    # Home Assistant away: what was read stands.
    ha.offline = True
    asyncio.run(guard.check_all())
    assert guard.inside("script.bedtime") == ("light.porch",)


def test_a_reload_reads_them_again_when_somebody_has_a_never() -> None:
    guard = SceneGuard(Ctx({"sam": {"media": "deny"}}), source=lambda: Runnables())
    called = []
    guard.schedule = lambda *a: called.append(a)  # type: ignore[method-assign]
    guard.on_event({"data": {"domain": "script", "service": "reload"}})
    assert called


def test_an_unreadable_one_reads_as_unknown() -> None:
    guard = SceneGuard(Ctx({"sam": {"media": "deny"}}), source=lambda: Runnables())
    guard._reach["script.x"] = SceneReach("script.x", ok=False, why="template")  # noqa: SLF001
    assert guard.inside("script.x") is None
