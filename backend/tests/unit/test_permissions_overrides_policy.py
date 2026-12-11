"""One person's overrides, in the pure check (#150).

What an allow adds and never adds, what a deny takes away, and the order they
meet in: the allows, then the live grants, then the denials, so a deny wins.
The roads are in tests/integration/test_permissions_overrides.py.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from homeframe.permissions.grants import Grant
from homeframe.permissions.matrix import cells, override_of
from homeframe.permissions.model import OVERRIDE_CAPABILITIES, Options, PermissionsConfig
from homeframe.permissions.policy import (
    Fact,
    check_call,
    check_category,
    policy_for,
    with_allows,
    with_denials,
    with_grants,
)

HOUSE = {
    "light.bedroom": Fact("light", "bedroom", None, "Bedroom light"),
    "climate.hall": Fact("climate", "hall", None, "Hall thermostat"),
    "fan.bedroom": Fact("fan", "bedroom", None, "Bedroom fan"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "cover.garage_door": Fact("cover", "garage", "garage", "Garage door"),
    "cover.bedroom_blind": Fact("cover", "bedroom", "blind", "Bedroom blind"),
    "switch.garage_opener": Fact("switch", "garage", None, "Garage opener"),
    "alarm_control_panel.home": Fact("alarm_control_panel", None, None, "Alarm"),
    "media_player.den": Fact("media_player", "den", None, "Den speaker"),
    "scene.movie_night": Fact("scene", None, None, "Movie night"),
}
facts = HOUSE.get
NOW = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
EVERYTHING = {capability: "allow" for capability in OVERRIDE_CAPABILITIES}


def allowed(policy, domain: str, service: str, *refs: str, other: bool = False) -> bool:
    return check_call([policy], domain, service, set(refs), facts=facts, now=None,
                      other_targets=other) is None


def test_the_catalog_names_no_door_no_scene_and_nothing_by_name() -> None:
    assert not {"locks", "alarm", "things", "scenes", "admin"} & set(OVERRIDE_CAPABILITIES)


@pytest.mark.parametrize("capability", ["locks", "alarm", "things", "scenes", "admin", ""])
@pytest.mark.parametrize("effect", ["allow", "deny"])
def test_the_record_refuses_an_override_outside_the_catalog(capability, effect) -> None:
    with pytest.raises(ValidationError):
        PermissionsConfig(overrides={"mia": {capability: effect}})


def test_a_person_with_no_override_is_not_stored() -> None:
    config = PermissionsConfig(overrides={"mia": {}, "sam": {"music": "deny", "lights": "allow"}})
    assert config.overrides == {"sam": {"lights": "allow", "music": "deny"}}
    assert config.overrides_of("mia") == {} and config.overrides_of(None) == {}
    assert config.restricts_anything is True
    assert PermissionsConfig(overrides={"sam": {"lights": "allow"}}).restricts_anything is False


@pytest.mark.parametrize("profile", ["admin", "adult"])
def test_an_allow_does_nothing_for_an_adult(profile) -> None:
    assert with_allows(policy_for(profile), EVERYTHING) is None


@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_every_allow_at_once_reaches_no_door_and_no_scene(profile) -> None:
    policy = with_allows(policy_for(profile, Options(rooms=None, here=False)), EVERYTHING)
    assert policy is not None and policy.sensitive is False
    assert not allowed(policy, "lock", "unlock", "lock.front_door")
    assert not allowed(policy, "cover", "open_cover", "cover.garage_door")
    assert not allowed(policy, "switch", "turn_on", "switch.garage_opener")
    assert not allowed(policy, "alarm_control_panel", "alarm_disarm", "alarm_control_panel.home")
    assert not allowed(policy, "homeassistant", "toggle", "lock.front_door")
    assert not allowed(policy, "scene", "turn_on", "scene.movie_night")
    assert not allowed(policy, "light", "turn_on", other=True)
    assert not allowed(policy, "calendar", "delete_event", "calendar.family")
    assert policy.destructive is False and policy.settings is False


def test_an_allow_adds_the_kind_in_the_profiles_rooms_only() -> None:
    base = policy_for("guest", Options(kinds=["lights"], rooms=["bedroom"], here=False))
    policy = with_allows(base, {"fans": "allow", "cameras": "allow", "music": "allow"})
    assert allowed(policy, "fan", "turn_on", "fan.bedroom")
    assert not allowed(policy, "climate", "set_temperature", "climate.hall")
    assert not allowed(policy, "media_player", "media_play", "media_player.den")
    assert policy.cameras is True and policy.music == "full"
    assert base.cameras is False


def test_an_allow_keeps_a_kids_tv_hours() -> None:
    from homeframe.permissions.model import Hours

    base = policy_for("kid", Options(media_hours=[Hours(start="16:00", end="17:00")]))
    policy = with_allows(base, {"media": "allow"})
    assert policy.media_hours == base.media_hours
    refusal = check_call([policy], "media_player", "media_play", {"media_player.den"},
                         facts=facts, now=NOW)
    assert refusal is not None and refusal.why == "hours"


def test_a_deny_takes_the_kind_from_any_profile() -> None:
    for profile in ("admin", "adult", "kid", "guest", "simple"):
        policy = with_denials(policy_for(profile), profile, {"lights": "deny"})
        assert policy is not None, profile
        refusal = check_call([policy], "light", "turn_on", {"light.bedroom"}, facts=facts,
                             now=None)
        assert refusal is not None and refusal.why == "override", profile
        assert not allowed(policy, "homeassistant", "toggle", "light.bedroom")
        assert not allowed(policy, "homeassistant", "turn_on", other=True)
    adult = with_denials(None, "adult", {"lights": "deny"})
    # An Adult denied the lights is an Adult in everything else.
    assert allowed(adult, "lock", "unlock", "lock.front_door")
    assert allowed(adult, "fan", "turn_on", "fan.bedroom")
    assert adult.destructive and adult.settings and adult.cameras and adult.music == "full"
    assert with_denials(None, "adult", {"lights": "allow"}) is None


def test_a_deny_of_the_cameras_or_the_music_reaches_the_routes() -> None:
    policy = with_denials(None, "adult", {"cameras": "deny", "music": "deny"})
    assert check_category([policy], "cameras", now=None) is not None
    assert check_category([policy], "music", now=None) is not None
    assert check_category([policy], "music_add", now=None) is not None
    assert check_category([policy], "media", now=None) is None
    media = with_denials(None, "adult", {"media": "deny"})
    refusal = check_category([media], "media", now=None)
    assert refusal is not None and refusal.why == "override"
    assert check_category([media], "music", now=None) is not None


def test_deny_wins_over_an_allow_and_a_live_grant() -> None:
    overrides = {"music": "allow", "media": "deny", "lights": "deny"}
    grants = [
        Grant(to="person:mia", capability="lights", until=NOW + timedelta(hours=1)),
        Grant(to="person:mia", capability="lights", rooms=["bedroom"],
              until=NOW + timedelta(hours=1)),
        Grant(to="person:mia", capability="things", entities=["light.bedroom"],
              until=NOW + timedelta(hours=1)),
        Grant(to="person:mia", capability="music", until=NOW + timedelta(hours=1)),
    ]
    policy = with_allows(policy_for("kid"), overrides)
    policy = with_grants(policy, grants)
    assert allowed(policy, "light", "turn_on", "light.bedroom")
    policy = with_denials(policy, "kid", overrides)
    assert not allowed(policy, "light", "turn_on", "light.bedroom")
    assert not allowed(policy, "homeassistant", "turn_on", "light.bedroom")
    assert not allowed(policy, "media_player", "media_play", "media_player.den")
    assert policy.music == "none"
    # What was not denied is as the profile has it.
    assert allowed(policy, "fan", "turn_on", "fan.bedroom")


def test_the_matrix_says_which_cells_an_override_decides() -> None:
    overrides = {"lights": "deny", "climate": "allow", "music": "allow", "media": "deny"}
    policy = with_denials(with_allows(policy_for("kid"), overrides), "kid", overrides)
    row = cells([policy], admin=False, facts=facts, overrides=overrides)
    assert row["lights"]["level"] == "none" and row["lights"]["override"] == "deny"
    assert row["climate"]["level"] == "all" and row["climate"]["override"] == "allow"
    assert row["music"]["level"] == "none" and row["music"]["override"] == "deny"
    assert "override" not in row["cameras"] and "override" not in row["locks"]
    assert row["locks"]["level"] == "none" and row["admin"]["level"] == "none"
    assert override_of("locks", {"lights": "allow"}) is None
    # An admin denied one thing is an admin still.
    admin = with_denials(None, "admin", {"cameras": "deny"})
    row = cells([admin], admin=True, facts=facts, overrides={"cameras": "deny"})
    assert row["admin"]["level"] == "all" and row["cameras"]["level"] == "none"
    assert row["locks"]["level"] == "all"
    assert cells([policy], admin=False, facts=facts)["lights"].get("override") is None
