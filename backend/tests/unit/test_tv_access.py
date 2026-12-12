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
    # No lists for a Guest as it comes: the TV draws no Lists button (#241); a Kid has them.
    assert said["lists"] is False
    assert access.access_for(Permissions(kid()), None, TV, CFG)["lists"] is True
    assert access.OPEN["lists"] is True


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


# --- a temporary grant is drawn while it lasts (#150) ----------------------------


class Granting(Permissions):
    """The double, with the live grants the real service reads for a TV."""

    def __init__(self, *policies, grants=()) -> None:
        super().__init__(*policies)
        self.grants = list(grants)

    def live_grants(self, to):
        return [g for g in self.grants if g.to == to]


def _guest_tv(grants=()):
    from homeframe.permissions.policy import with_grants

    policy = policy_for("guest", Options(), here="den")
    # As the service builds a TV's policy: a grant marked as a lock's is not read.
    read = [g for g in grants if not g.sensitive]
    return Granting(with_grants(policy, read), grants=grants)


def _grant(**fields):
    from datetime import UTC, datetime, timedelta

    from homeframe.permissions.grants import Grant

    fields.setdefault("to", "tv:den")
    fields.setdefault("until", datetime(2026, 12, 4, 18, 0, tzinfo=UTC) + timedelta(hours=3))
    return Grant(**fields)


def test_a_tv_draws_what_a_live_grant_names_and_says_until_when() -> None:
    porch = _grant(capability="things", entities=["light.porch"])
    perms = _guest_tv([porch])
    shaped = access.shape_config(perms, TV, CFG)
    # After the TV's own quick controls; the porch lamp was never in its config.
    assert shaped["quick_controls"] == ["light.den", "light.porch"]
    said = access.access_for(perms, None, TV, CFG)
    assert said["granted"] == [{
        "id": porch.id, "capability": "things", "entities": ["light.porch"],
        "names": {"light.porch": "Porch"}, "rooms": [],
        "until": "2026-12-04T21:00:00+00:00", "until_ms": 1796418000000}]
    assert "light.porch" not in said["blocked"]
    assert len(CFG["quick_controls"]) == 5


def test_a_grant_that_ended_is_no_longer_drawn() -> None:
    # The service hands back only live grants: none left, the TV is as its profile.
    perms = _guest_tv([])
    shaped = access.shape_config(perms, TV, CFG)
    assert shaped["quick_controls"] == ["light.den"]
    assert "granted" not in access.access_for(perms, None, TV, CFG)


def test_a_grant_to_another_screen_or_of_a_kind_adds_no_control() -> None:
    elsewhere = _grant(to="tv:bedroom", capability="things", entities=["light.porch"])
    kind = _grant(capability="climate", rooms=["porch"])
    perms = _guest_tv([kind])
    perms.grants.append(elsewhere)
    assert access.shape_config(perms, TV, CFG)["quick_controls"] == ["light.den"]
    said = access.access_for(perms, None, TV, CFG)
    # What was given is said (a kind has no one control to draw).
    assert [g["capability"] for g in said["granted"]] == ["climate"]


def test_a_tv_never_draws_a_lock_even_if_a_grant_names_one() -> None:
    """Refused when it is given and dropped at the check; here a third time:
    a stored grant that names a lock puts no lock on a TV."""
    lock = _grant(capability="things", entities=["lock.front_door", "cover.garage_door"],
                  sensitive=True)
    perms = _guest_tv([lock])
    shaped = access.shape_config(perms, TV, CFG)
    assert shaped["quick_controls"] == ["light.den"]
    kid_perms = Granting(kid(), grants=[lock])
    assert "lock.front_door" not in access.shape_config(kid_perms, TV, CFG)["quick_controls"]


def test_an_adult_tv_with_a_grant_is_sent_what_it_always_was() -> None:
    perms = Granting(grants=[_grant(capability="things", entities=["light.porch"])])
    assert access.shape_config(perms, TV, CFG) is CFG
    assert access.access_for(perms, None, TV, CFG) == access.OPEN
