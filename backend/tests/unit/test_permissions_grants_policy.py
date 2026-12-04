"""Rooms per person and temporary grants, in the pure check (#126).

Every rule asked of `check_call` directly: what a grant adds, what it never
adds (a delete, a target Homeframe can't see, a lock for a Kid, a lock nobody
confirmed, another service's domain), and what a person's rooms add (rooms,
never kinds). The roads are in tests/integration/test_permissions_grants.py.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from homeframe.permissions.grants import Grant, GrantRefused, confirm_token, validate_new
from homeframe.permissions.matrix import cells
from homeframe.permissions.model import Assignment, Options, PermissionsConfig
from homeframe.permissions.policy import Fact, check_call, policy_for, with_grants

HOUSE = {
    "light.bedroom": Fact("light", "bedroom", None, "Bedroom light"),
    "light.kitchen": Fact("light", "kitchen", None, "Kitchen light"),
    "climate.bedroom": Fact("climate", "bedroom", None, "Bedroom thermostat"),
    "climate.hall": Fact("climate", "hall", None, "Hall thermostat"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "lock.back_door": Fact("lock", "hall", None, "Back door"),
    "cover.garage_door": Fact("cover", "garage", "garage", "Garage door"),
    "alarm_control_panel.home": Fact("alarm_control_panel", None, None, "Alarm"),
    "switch.porch": Fact("switch", "porch", None, "Porch light"),
}
facts = HOUSE.get
NOW = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
SECRET = b"s" * 32


def grant(**fields) -> Grant:
    fields.setdefault("to", "person:mia")
    fields.setdefault("until", NOW + timedelta(hours=3))
    return Grant(**fields)


def allowed(policy, domain: str, service: str, *refs: str, other: bool = False) -> bool:
    return check_call([policy], domain, service, set(refs), facts=facts, now=None,
                      other_targets=other) is None


# --- rooms per person ------------------------------------------------------------


def test_a_persons_rooms_add_rooms_not_kinds() -> None:
    guest = policy_for("guest", Options(kinds=["lights"]), own_rooms=["bedroom"])
    assert allowed(guest, "light", "turn_on", "light.bedroom")
    assert not allowed(guest, "light", "turn_on", "light.kitchen")
    assert not allowed(guest, "climate", "set_temperature", "climate.bedroom")
    assert not allowed(guest, "lock", "unlock", "lock.front_door")


def test_a_profile_with_every_room_is_unchanged_by_a_persons_rooms() -> None:
    kid = policy_for("kid", None, own_rooms=["bedroom"])
    assert kid.rooms is None
    assert allowed(kid, "light", "turn_on", "light.kitchen")


def test_rooms_are_for_people_and_unknown_voices_for_adult_tablets() -> None:
    PermissionsConfig(people={"mia": Assignment(profile="kid", rooms=["bedroom"])})
    with pytest.raises(ValueError):
        PermissionsConfig(screens={"panel:hall": Assignment(profile="guest", rooms=["bedroom"])})
    with pytest.raises(ValueError):
        Assignment(profile="kid", unknown_voice="guest")
    with pytest.raises(ValueError):
        PermissionsConfig(screens={"tv:den": Assignment(unknown_voice="guest")})
    with pytest.raises(ValueError):
        PermissionsConfig(people={"mia": Assignment(unknown_voice="kid")})
    stored = PermissionsConfig(screens={"panel:hall": Assignment(unknown_voice="kid")},
                               voice_speaker_entity="input_text.who")
    assert stored.unknown_voices and "panel:hall" in stored.screens


# --- grants in the check ----------------------------------------------------------


def test_a_kind_grant_with_rooms_allows_only_those_rooms() -> None:
    guest = with_grants(policy_for("guest", Options(kinds=["lights"]), here="kitchen"),
                        [grant(capability="climate", rooms=["bedroom"])])
    assert allowed(guest, "climate", "set_temperature", "climate.bedroom")
    assert not allowed(guest, "climate", "set_temperature", "climate.hall")
    # Two things at once: every one must be covered.
    assert not allowed(guest, "climate", "turn_on", "climate.bedroom", "climate.hall")
    assert not allowed(guest, "climate", "set_temperature", "climate.bedroom", other=True)


def test_a_kind_grant_without_rooms_keeps_the_profiles_rooms() -> None:
    guest = with_grants(policy_for("guest", Options(kinds=["lights"]), here="kitchen"),
                        [grant(capability="switches")])
    assert not allowed(guest, "switch", "turn_on", "switch.porch")
    guest = with_grants(policy_for("guest", Options(kinds=["lights"], rooms=["porch"])),
                        [grant(capability="switches")])
    assert allowed(guest, "switch", "turn_on", "switch.porch")


@pytest.mark.adversarial
def test_a_lock_needs_a_confirmed_grant_that_names_it() -> None:
    base = policy_for("guest", None)
    unconfirmed = with_grants(base, [grant(capability="things", entities=["lock.front_door"])])
    assert not allowed(unconfirmed, "lock", "unlock", "lock.front_door")
    confirmed = with_grants(base, [grant(capability="things", entities=["lock.front_door"],
                                         sensitive=True)])
    assert allowed(confirmed, "lock", "unlock", "lock.front_door")
    assert allowed(confirmed, "homeassistant", "toggle", "lock.front_door")
    assert not allowed(confirmed, "lock", "unlock", "lock.back_door")
    assert not allowed(confirmed, "lock", "unlock", "lock.front_door", "lock.back_door")
    assert not allowed(confirmed, "cover", "open_cover", "cover.garage_door")
    assert not allowed(confirmed, "alarm_control_panel", "alarm_disarm",
                       "alarm_control_panel.home")
    # Not through another domain's service, not at an area, not as a delete.
    assert not allowed(confirmed, "script", "turn_on", "lock.front_door")
    assert not allowed(confirmed, "lock", "unlock", "lock.front_door", other=True)
    assert not allowed(confirmed, "lock", "remove_code", "lock.front_door")
    # A lamp's grant does not cover a service that by its name opens the garage.
    lamp = with_grants(base, [grant(capability="things", entities=["switch.porch"])])
    assert allowed(lamp, "switch", "turn_on", "switch.porch")
    assert not allowed(lamp, "switch", "open_garage", "switch.porch")


@pytest.mark.adversarial
def test_a_kid_never_gets_a_lock_from_a_grant_whatever_is_stored() -> None:
    kid = with_grants(policy_for("kid", None), [grant(
        capability="things", entities=["lock.front_door", "cover.garage_door"],
        sensitive=True)])
    assert not allowed(kid, "lock", "unlock", "lock.front_door")
    assert not allowed(kid, "cover", "open_cover", "cover.garage_door")
    assert not kid.granted_doors


@pytest.mark.adversarial
def test_a_kind_grant_never_reaches_a_door() -> None:
    guest = with_grants(policy_for("guest", None), [grant(capability="covers"),
                                                    grant(capability="switches",
                                                          rooms=["garage"])])
    assert not allowed(guest, "cover", "open_cover", "cover.garage_door")


@pytest.mark.adversarial
def test_an_ended_guest_gets_nothing_from_a_grant() -> None:
    ended = with_grants(policy_for("guest", None, ended=True),
                        [grant(capability="things", entities=["light.kitchen"])])
    assert not allowed(ended, "light", "turn_on", "light.kitchen")


def test_cameras_music_and_tv_grants() -> None:
    from homeframe.permissions.model import Hours
    from homeframe.permissions.policy import check_category

    guest = policy_for("guest", None)
    assert check_category([guest], "cameras", now=None) is not None
    given = with_grants(guest, [grant(capability="cameras"), grant(capability="music")])
    assert check_category([given], "cameras", now=None) is None
    assert check_category([given], "music", now=None) is None
    kid = policy_for("kid", Options(media_hours=[Hours(start="16:00", end="17:00")]))
    late = datetime(2026, 12, 4, 21, 0)
    assert check_category([kid], "media", now=late) is not None
    assert check_category([with_grants(kid, [grant(capability="media")])], "media",
                          now=late) is None


# --- giving a grant ----------------------------------------------------------------


def _validate(g: Grant, *, profile: str = "guest", confirm: str | None = None) -> Grant:
    return validate_new(g, now=NOW, profile=profile,
                        is_sensitive=lambda e: e.startswith(("lock.", "cover.garage", "alarm")),
                        confirm=confirm, secret=SECRET)


@pytest.mark.adversarial
def test_a_sensitive_grant_needs_the_token_for_exactly_that_grant() -> None:
    g = grant(capability="things", entities=["lock.front_door"])
    with pytest.raises(GrantRefused) as caught:
        _validate(g)
    assert caught.value.code == "confirm"
    token = caught.value.extra["confirm"]
    later = g.model_copy(update={"until": g.until + timedelta(hours=1)})
    with pytest.raises(GrantRefused):
        _validate(later, confirm=token)
    other = g.model_copy(update={"to": "person:sam"})
    with pytest.raises(GrantRefused):
        _validate(other, confirm=token)
    assert _validate(g, confirm=token).sensitive is True
    assert token == confirm_token(g, SECRET)


@pytest.mark.adversarial
def test_sensitive_is_decided_by_what_it_names_not_by_the_request() -> None:
    claims = grant(capability="things", entities=["light.kitchen"], sensitive=True)
    assert _validate(claims).sensitive is False
    hides = grant(capability="things", entities=["lock.front_door"], sensitive=False)
    with pytest.raises(GrantRefused):
        _validate(hides)


@pytest.mark.adversarial
@pytest.mark.parametrize(("to", "profile"), [
    ("person:mia", "kid"), ("panel:playroom", "kid"), ("tv:den", "guest"), ("visitors", "guest"),
])
def test_some_never_get_a_lock(to: str, profile: str) -> None:
    g = grant(to=to, capability="things", entities=["lock.front_door"])
    with pytest.raises(GrantRefused) as caught:
        _validate(g, profile=profile, confirm=confirm_token(g, SECRET))
    assert caught.value.code == "hard_rule"


def test_grants_are_bounded() -> None:
    with pytest.raises(GrantRefused):
        _validate(grant(capability="lights", until=NOW - timedelta(seconds=1)))
    with pytest.raises(GrantRefused):
        _validate(grant(capability="lights", until=NOW + timedelta(days=32)))
    g = grant(capability="things", entities=["lock.front_door"], until=NOW + timedelta(days=8))
    with pytest.raises(GrantRefused):
        _validate(g, confirm=confirm_token(g, SECRET))
    assert _validate(grant(capability="lights", until=NOW + timedelta(days=30)))


@pytest.mark.parametrize("bad", [
    {"capability": "things", "entities": ["script.open_garage"]},
    {"capability": "things", "entities": ["scene.movie_night"]},
    {"capability": "things", "entities": []},
    {"capability": "scenes"},
    {"capability": "lights", "entities": ["light.kitchen"]},
    {"capability": "cameras", "rooms": ["kitchen"]},
    {"capability": "lights", "to": "everyone"},
    {"capability": "lights", "until": datetime(2026, 12, 4, 21, 0)},
])
def test_a_grant_says_what_it_gives(bad: dict) -> None:
    with pytest.raises(ValueError):
        grant(**bad)


def test_a_grant_is_live_until_its_time_or_revoked() -> None:
    g = grant(capability="lights")
    assert g.live(NOW) and not g.live(g.until)
    assert not g.model_copy(update={"revoked_at": NOW}).live(NOW)


# --- who can do what ------------------------------------------------------------------


def test_the_matrix_reads_the_policy() -> None:
    mia = with_grants(policy_for("kid", Options(rooms=[]), own_rooms=["bedroom"]), [])
    row = cells([mia], admin=False, facts=facts)
    assert row["lights"] == {"level": "some", "rooms": ["bedroom"], "things": [], "grants": []}
    assert row["climate"]["level"] == "none"
    assert row["locks"]["level"] == "none" and row["alarm"]["level"] == "none"
    assert row["music"]["level"] == "full" and row["calendar"]["level"] == "none"
    adult = cells([], admin=True, facts=facts)
    assert adult["lights"]["level"] == "all" and adult["locks"]["level"] == "all"
    assert adult["admin"]["level"] == "all" and adult["calendar"]["delete"] is True
    g = grant(capability="things", entities=["lock.front_door"], sensitive=True)
    sitter = with_grants(policy_for("guest", None), [g])
    row = cells([sitter], admin=False, facts=facts, grants=[g])
    assert row["locks"]["level"] == "some" and row["locks"]["things"] == ["lock.front_door"]
    assert row["locks"]["grants"][0]["id"] == g.id
    assert row["alarm"]["level"] == "none"
    ended = cells([policy_for("guest", None, ended=True)], admin=False, facts=facts)
    assert all(cell["level"] == "none" for cell in ended.values())
