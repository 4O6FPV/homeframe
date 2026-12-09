"""The profiles' check, pure (permissions/policy.py, docs/PERMISSIONS.md)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from homeframe.permissions.model import (
    KINDS,
    Hours,
    Options,
    PermissionsConfig,
)
from homeframe.permissions.policy import (
    Fact,
    blocked,
    check_call,
    check_category,
    in_hours,
    is_sensitive,
    policy_for,
)

HOUSE = {
    "light.kitchen": Fact("light", "kitchen", None, "Kitchen"),
    "light.bedroom": Fact("light", "bedroom", None, "Bedroom"),
    "lock.front": Fact("lock", "hallway", None, "Front door"),
    "cover.garage": Fact("cover", "garage", "garage", "Garage"),
    "cover.blind": Fact("cover", "kitchen", "blind", "Kitchen blind"),
    "cover.patio": Fact("cover", "kitchen", "door", "Patio door"),
    "switch.relay_2": Fact("switch", "garage", None, "Garage opener"),
    "switch.kettle": Fact("switch", "kitchen", "outlet", "Kettle"),
    "media_player.tv": Fact("media_player", "kitchen", "tv", "TV"),
    "todo.shopping": Fact("todo", None, None, "Shopping"),
    "climate.hall": Fact("climate", "kitchen", None, "Hall"),
    "sensor.temp": Fact("sensor", "kitchen", "temperature", "Temperature"),
}


def facts(entity_id: str) -> Fact | None:
    return HOUSE.get(entity_id)


NOON = datetime(2026, 12, 2, 12, 0)


def refused(policy, domain, service, *refs, now=NOON, other=False):
    return check_call([policy], domain, service, set(refs), facts=facts, now=now,
                      other_targets=other)


def test_admin_and_adult_are_not_checked() -> None:
    assert policy_for("admin") is None
    assert policy_for("adult") is None


@pytest.mark.parametrize("profile", ["kid", "guest"])
@pytest.mark.parametrize(
    "domain,service,ref",
    [("lock", "unlock", "lock.front"), ("cover", "open_cover", "cover.garage"),
     ("cover", "open_cover", "cover.patio"), ("switch", "turn_on", "switch.relay_2"),
     ("homeassistant", "toggle", "lock.front"), ("alarm_control_panel", "alarm_disarm",
                                                 "alarm_control_panel.home"),
     ("cover", "open_cover", "cover.unknown_to_the_house")],
)
def test_kid_and_guest_never_reach_the_house_s_doors(profile, domain, service, ref) -> None:
    # Every option an admin could set, and Simple's switch: none of it applies.
    policy = policy_for(profile, Options(kinds=list(KINDS)[:-1], rooms=["hallway", "garage",
                                                                         "kitchen"]),
                        here="kitchen", simple_locks=True)
    refusal = refused(policy, domain, service, ref)
    assert refusal is not None and refusal.why == "sensitive"


def test_simple_may_have_the_locks_only_when_allowed() -> None:
    assert refused(policy_for("simple"), "lock", "unlock", "lock.front").why == "sensitive"
    assert refused(policy_for("simple", simple_locks=True), "lock", "unlock", "lock.front") is None


def test_the_options_refuse_scenes_for_kid_and_guest() -> None:
    for profile in ("kid", "guest"):
        with pytest.raises(ValidationError, match="never"):
            PermissionsConfig(options={profile: Options(kinds=["lights", "scenes"])})
    PermissionsConfig(options={"simple": Options(kinds=["lights", "scenes"])})


def test_admin_and_adult_have_no_options() -> None:
    with pytest.raises(ValidationError):
        PermissionsConfig(options={"adult": Options()})


def test_only_a_guest_ends() -> None:
    with pytest.raises(ValidationError):
        PermissionsConfig(screens={"panel:x": {"profile": "kid", "expires": "2026-01-01"}})


def test_adult_assignments_are_not_stored() -> None:
    config = PermissionsConfig(screens={"panel:x": {"profile": "adult"},
                                        "panel:y": {"profile": "kid"}})
    assert list(config.screens) == ["panel:y"]
    assert config.restricts_anything


def test_kid_kinds() -> None:
    kid = policy_for("kid")
    assert refused(kid, "light", "toggle", "light.kitchen") is None
    assert refused(kid, "cover", "open_cover", "cover.blind") is None
    assert refused(kid, "climate", "set_temperature", "climate.hall").reason == "ask_adult"
    assert refused(kid, "script", "turn_on", "script.anything").why == "kind"


def test_guest_has_the_room_it_is_in_and_the_rooms_given() -> None:
    guest = policy_for("guest", here="kitchen")
    assert refused(guest, "light", "toggle", "light.kitchen") is None
    assert refused(guest, "light", "toggle", "light.bedroom").why == "room"
    assert refused(guest, "light", "toggle", "light.bedroom").reason == "not_here"
    more = policy_for("guest", Options(rooms=["bedroom"]), here="kitchen")
    assert refused(more, "light", "toggle", "light.bedroom") is None
    # On a phone (no room), only the rooms given.
    assert refused(policy_for("guest"), "light", "toggle", "light.kitchen").why == "room"


def test_a_target_homeframe_cannot_see_into_is_refused() -> None:
    simple = policy_for("simple")
    assert refused(simple, "light", "turn_on", other=True).why == "target"
    assert refused(simple, "light", "turn_on", "all").why == "target"
    assert refused(simple, "homeassistant", "turn_on").why == "target"


def test_nothing_destructive() -> None:
    simple = policy_for("simple")
    assert refused(simple, "todo", "remove_item", "todo.shopping").why == "destructive"
    assert refused(simple, "calendar", "delete_event", "calendar.family").why == "destructive"
    assert refused(simple, "todo", "add_item", "todo.shopping") is None


def test_kid_tv_hours() -> None:
    kid = policy_for("kid", Options(media_hours=[Hours(start="16:00", end="19:30")]))
    evening = datetime(2026, 12, 2, 20, 0)
    assert refused(kid, "media_player", "media_play", "media_player.tv", now=evening).reason == (
        "media_time")
    assert refused(kid, "media_player", "media_play", "media_player.tv",
                   now=datetime(2026, 12, 2, 17, 0)) is None
    # The lights are not the TV.
    assert refused(kid, "light", "toggle", "light.kitchen", now=evening) is None
    assert check_category([kid], "media", now=evening).reason == "media_time"


def test_hours_over_midnight_belong_to_the_day_they_start() -> None:
    friday_night = [Hours(start="21:00", end="01:00", days=[4])]
    assert in_hours(datetime(2026, 12, 4, 22, 0), friday_night)  # Friday 22:00
    assert in_hours(datetime(2026, 12, 5, 0, 30), friday_night)  # Saturday 00:30
    assert not in_hours(datetime(2026, 12, 6, 0, 30), friday_night)  # Sunday 00:30
    assert not in_hours(datetime(2026, 12, 4, 12, 0), friday_night)


def test_an_ended_guest_can_do_nothing() -> None:
    ended = policy_for("guest", here="kitchen", ended=True)
    assert refused(ended, "light", "toggle", "light.kitchen").reason == "ended"
    assert check_category([ended], "media", now=NOON).reason == "ended"


def test_the_first_refusal_of_screen_and_person_wins() -> None:
    screen, person = policy_for("simple"), policy_for("kid")
    both = check_call([screen, person], "climate", "set_temperature", {"climate.hall"},
                      facts=facts, now=NOON)
    assert both.profile == "kid"


def test_categories() -> None:
    guest, kid, simple = policy_for("guest"), policy_for("kid"), policy_for("simple")
    assert check_category([guest], "cameras", now=NOON).why == "cameras"
    assert check_category([kid], "cameras", now=NOON) is None
    assert check_category([guest], "media", now=NOON).why == "kind"
    assert check_category([kid], "media", now=NOON) is None
    for policy in (guest, kid, simple):
        assert check_category([policy], "settings", now=NOON).why == "settings"
        assert check_category([policy], "destructive", now=NOON).why == "destructive"
    # Asking Seerr (#103): Kid and Guest look but don't request; Simple may.
    assert check_category([kid], "media_request", now=NOON).reason == "ask_adult"
    assert check_category([guest], "media_request", now=NOON).reason == "not_here"
    assert check_category([simple], "media_request", now=NOON) is None


@pytest.mark.parametrize("entity_id,fact,expected", [
    ("switch.garage_opener", None, True),
    ("button.front_gate", None, True),
    ("switch.relay_2", HOUSE["switch.relay_2"], True),  # by its name
    ("switch.kettle", HOUSE["switch.kettle"], False),
    ("light.front_door", Fact("light", None, None, "Front door"), False),  # a lamp opens nothing
    ("switch.doorbell_chime", None, False),
    ("switch.gateway_power", None, False),
    ("cover.blind", HOUSE["cover.blind"], False),
    ("cover.patio", HOUSE["cover.patio"], True),
])
def test_what_counts_as_a_door(entity_id, fact, expected) -> None:
    assert is_sensitive(entity_id, fact) is expected


def test_blocked_is_about_switching_not_reading() -> None:
    kid = [policy_for("kid")]
    assert blocked(kid, "sensor.temp", facts) is False
    assert blocked(kid, "lock.front", facts) is True
    assert blocked(kid, "light.kitchen", facts) is False


# --- every road to Home Assistant is one the check stands on -----------------

#: Every place that sends `call_service` to Home Assistant without the funnel
#: (ha/service.py `ServiceCaller`, where the profile check is), and why that is
#: safe. A new one fails here until it is reviewed: a road around the funnel is
#: a road around the profiles.
DIRECT_CALLS = {
    "homeframe/ha/service.py": "the funnel itself",
    "homeframe/eink/data.py": "reads only: weather.get_forecasts for an e-ink display",
    "homeframe/brief/service.py": "reads only: the morning brief's sources",
    "homeframe/automation/lists.py": "an API key's lists (its own scopes, AUTOMATION-API.md)",
    "homeframe/rules/camera.py": "the house's camera rule (llmvision), no person's tap",
    "homeframe/voice/listen.py": "the voice flow's own satellite, no person's tap",
    "homeframe/api/mealplan.py": "reads only: todo.get_items",
    "homeframe/api/ha_data.py": "reads only: get_forecasts, get_events, get_items",
    "homeframe/tv/ha_proxy.py": "checked by ServiceCaller.check before the call, then reads",
    "homeframe/rules/looking.py": "the house's greeting rule, no person's tap",
    "homeframe/music/tv_volume_mirror.py": "music mode mirroring a level the funnel allowed",
    "homeframe/core/calendar_read.py": "reads only: calendar.get_events",
    "homeframe/messages/push.py": "a message to its person's own notify service, set by "
    "the admin under People; no person's tap",
    "homeframe/inbox/readers.py": "the household inbox's reader (ai_task.generate_data), "
    "chosen by the admin; it writes nothing, its proposals go through the funnel when approved",
}


def test_no_new_road_around_the_funnel() -> None:
    root = Path(__file__).resolve().parents[2]
    found = set()
    for path in (root / "homeframe").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r'send_command\(\s*"call_service"', text):
            found.add(path.relative_to(root).as_posix())
    assert found == set(DIRECT_CALLS), (
        "a new direct call_service: route it through ServiceCaller (or call "
        "ServiceCaller.check first) and add it here with why")


def test_the_read_only_reaches_are_reads() -> None:
    """The reviewed 'reads only' files name only read services."""
    root = Path(__file__).resolve().parents[2]
    reads = {"get_forecasts", "get_events", "get_items"}
    for rel, why in DIRECT_CALLS.items():
        if not why.startswith("reads only"):
            continue
        text = (root / rel).read_text(encoding="utf-8")
        named = set(re.findall(r'service="([a-z_]+)"', text))
        assert named <= reads, f"{rel} names {named - reads}"


def test_whom_a_profile_may_call_on_the_intercom() -> None:
    """#197: a setting per profile; as they come, a Kid calls rooms and people,
    a Guest nobody, and everyone else everyone."""
    from homeframe.permissions.model import profiles_catalog

    assert policy_for("kid").intercom == "rooms"
    assert policy_for("guest").intercom == "none"
    assert policy_for("simple").intercom == "everyone"
    assert policy_for("guest", Options(intercom="rooms")).intercom == "rooms"
    assert policy_for("kid", Options(intercom="everyone")).intercom == "everyone"
    assert policy_for("simple", Options(intercom="none")).intercom == "none"
    # An Adult given less of the music is still an Adult on the intercom.
    assert policy_for("adult", music="queue").intercom == "everyone"
    with pytest.raises(ValidationError):
        Options(intercom="sometimes")
    assert {p["id"]: p["intercom"] for p in profiles_catalog()} == {
        "admin": "everyone", "adult": "everyone", "kid": "rooms", "guest": "none",
        "simple": "everyone",
    }
