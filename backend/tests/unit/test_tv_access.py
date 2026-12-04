"""What a Kid or Guest TV is offered (#66, tv/access.py): the walls' served
policy for the TV, so it does not draw what its profile could never use."""

from __future__ import annotations

from homeframe.permissions.model import Options
from homeframe.permissions.policy import Fact, policy_for
from homeframe.tv import access

FACTS = {
    "light.den": Fact("light", "den", None, "Den"),
    "light.porch": Fact("light", "porch", None, "Porch"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "cover.garage_door": Fact("cover", "garage", "garage", "Garage door"),
    "media_player.den": Fact("media_player", "den", "speaker", "Den speaker"),
    "climate.den": Fact("climate", "den", None, "Den"),
    "timer.goodnight": Fact("timer", None, None, "Goodnight"),
    "scene.cozy": Fact("scene", "den", None, "Cozy"),
    "scene.party": Fact("scene", "den", None, "Party"),
}


class Permissions:
    def __init__(self, *policies) -> None:
        self.policies = [p for p in policies if p is not None]

    def policies_for(self, caller):
        return self.policies

    def facts(self, entity_id):
        return FACTS.get(entity_id)


TV = {"id": "den", "room": "den"}
CFG = {
    "quick_controls": ["light.den", "lock.front_door", "cover.garage_door", "scene.cozy",
                       "scene.party"],
    "quick_actions": [{"label": "Lights", "action": "lights_toggle"},
                      {"label": "Lock up", "action": "lock_up"},
                      {"label": "Close the garage", "action": "garage_close"},
                      {"label": "Goodnight", "action": "bedtime"},
                      {"label": "Cozy", "action": "scene:cozy"},
                      {"label": "Party", "action": "scene:party"},
                      {"label": "TV off", "action": "tv_off"}],
    "room_lights": ["light.den"],
    "music_player": "media_player.den",
    "climate_entity": "climate.den",
    "entities": {"front_lock": "lock.front_door", "garage_door": "cover.garage_door",
                 "bedtime": {"timer": "timer.goodnight"}},
}


def kid(**kw):
    return policy_for("kid", Options(), here="den", scenes={"scene.cozy"}, **kw)


def test_an_adult_tv_is_offered_everything_as_before() -> None:
    assert access.access_for(Permissions(), None, TV, CFG) == access.OPEN
    assert access.shape_config(Permissions(), TV, CFG) is CFG


def test_a_kid_tv_gets_no_door_buttons_and_doors_as_status() -> None:
    perms = Permissions(kid())
    said = access.access_for(perms, None, TV, CFG)
    assert said["profile"] == "kid" and said["doors"] == "status" and said["ask"] == "ask_adult"
    assert {"lock.front_door", "cover.garage_door", "scene.party"} <= set(
        said["blocked"])
    assert "light.den" not in said["blocked"]
    assert "scene.cozy" not in said["blocked"]
    shaped = access.shape_config(perms, TV, CFG)
    assert shaped["quick_controls"] == ["light.den", "scene.cozy"]
    assert [qa["action"] for qa in shaped["quick_actions"]] == [
        "lights_toggle", "scene:cozy", "tv_off"]
    # The stored config is not touched.
    assert len(CFG["quick_controls"]) == 5


def test_a_guest_tv_says_not_here_and_its_kinds_hold() -> None:
    perms = Permissions(policy_for("guest", Options(), here="den"))
    said = access.access_for(perms, None, TV, CFG)
    assert said["ask"] == "not_here"
    # Guest's kinds are lights, heating and fans: no speakers.
    assert "media_player.den" in said["blocked"]
    assert "climate.den" not in said["blocked"]


def test_an_alert_chip_keeps_only_the_buttons_the_tv_may_press() -> None:
    message = {"type": "command", "action": "show_alert", "data": {
        "key": "front", "title": "Front door unlocked", "actions": [
            {"label": "Lock it", "service": "lock.lock",
             "data": {"entity_id": "lock.front_door"}},
            {"label": "Lights off", "service": "light.turn_off",
             "data": {"entity_id": "light.den"}},
            {"label": "Run", "service": "script.lock_up", "house_action": True}]}}
    shaped = access.shape_command(Permissions(kid()), "den", message)
    assert [a["label"] for a in shaped["data"]["actions"]] == ["Lights off"]
    assert len(message["data"]["actions"]) == 3
    assert access.shape_command(Permissions(), "den", message) is message
    other = {"type": "command", "action": "show_morning", "data": {}}
    assert access.shape_command(Permissions(kid()), "den", other) is other


def test_an_ended_guest_is_told_so() -> None:
    perms = Permissions(policy_for("guest", Options(), here="den", ended=True))
    said = access.access_for(perms, None, TV, CFG)
    assert said["ended"] is True
    assert "light.den" in said["blocked"]
