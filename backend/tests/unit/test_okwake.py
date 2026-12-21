"""The ok-to-wake clock's stages (#136, rules/okwake.py): pure, by the wall clock."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from homeframe.models.panel import OkToWake, ScreenPolicy
from homeframe.rules import okwake


def policy(**clock) -> ScreenPolicy:
    night = {key: clock.pop(key) for key in ("night_start", "night_end", "night_brightness")
             if key in clock}
    return ScreenPolicy(**night, ok_to_wake=OkToWake(enabled=True, **clock))


def at(text: str) -> datetime:
    return datetime.fromisoformat(text)


# 2026-07-27 is a Monday.
SCHOOL = policy(start="19:00", weekday_time="07:00", weekend_time="08:00",
                almost_minutes=15, ok_minutes=30)


@pytest.mark.parametrize(("when", "expected"), [
    ("2026-07-27 18:59:59", None),
    ("2026-07-27 19:00:00", "night"),
    ("2026-07-27 23:59:59", "night"),
    ("2026-07-28 00:00:00", "night"),       # across midnight
    ("2026-07-28 06:44:59", "night"),
    ("2026-07-28 06:45:00", "almost"),
    ("2026-07-28 06:59:59", "almost"),
    ("2026-07-28 07:00:00", "ok"),
    ("2026-07-28 07:29:59", "ok"),
    ("2026-07-28 07:30:00", None),
    ("2026-07-28 12:00:00", None),
])
def test_a_night_runs_moon_then_rising_sun_then_sun(when, expected) -> None:
    assert okwake.stage(SCHOOL, at(when)) == expected


def test_the_morning_decides_which_wake_time_applies() -> None:
    """Friday evening's night ends on Saturday: the weekend's time. Sunday
    evening's ends on Monday: a school day's."""
    assert okwake.stage(SCHOOL, at("2026-08-01 07:10:00")) == "night"   # Saturday
    assert okwake.stage(SCHOOL, at("2026-08-01 07:50:00")) == "almost"
    assert okwake.stage(SCHOOL, at("2026-08-01 08:00:00")) == "ok"
    assert okwake.stage(SCHOOL, at("2026-08-02 08:10:00")) == "ok"      # Sunday
    assert okwake.stage(SCHOOL, at("2026-08-03 07:10:00")) == "ok"      # Monday
    assert okwake.stage(SCHOOL, at("2026-08-03 07:40:00")) is None


def test_off_is_nothing_at_any_hour() -> None:
    quiet = ScreenPolicy(night_start="19:00", night_end="07:00")
    assert quiet.ok_to_wake.enabled is False
    for hour in range(24):
        assert okwake.stage(quiet, at(f"2026-07-27 {hour:02d}:30:00"), asleep=True) is None


def test_the_night_face_starts_with_the_screens_night_when_it_has_no_time_of_its_own() -> None:
    follows = policy(night_start="20:30", night_end="06:00")
    assert okwake.start_time(follows) == "20:30"
    assert okwake.stage(follows, at("2026-07-27 20:29:00")) is None
    assert okwake.stage(follows, at("2026-07-27 20:30:00")) == "night"
    # The clock outlasts the screen's own night: the moon until the wake time.
    assert okwake.stage(follows, at("2026-07-28 06:30:00")) == "night"


def test_no_almost_stage_when_its_lead_is_zero() -> None:
    plain = policy(start="19:00", almost_minutes=0)
    assert okwake.stage(plain, at("2026-07-28 06:59:59")) == "night"
    assert okwake.stage(plain, at("2026-07-28 07:00:00")) == "ok"


def test_a_start_the_same_morning_is_that_morning() -> None:
    nap = policy(start="05:00", weekday_time="07:00")
    assert okwake.stage(nap, at("2026-07-28 04:59:00")) is None
    assert okwake.stage(nap, at("2026-07-28 05:00:00")) == "night"
    assert okwake.stage(nap, at("2026-07-27 21:00:00")) is None


def test_a_room_asleep_early_gets_the_moon_early_and_never_after_the_ok_time() -> None:
    """Tied to sleep: the screen's own night (a sleep signal included) starts
    the moon before its time. It does not bring the moon back after the sun
    because the screen's night window is still open."""
    assert okwake.stage(SCHOOL, at("2026-07-27 18:20:00"), asleep=True) == "night"
    assert okwake.stage(SCHOOL, at("2026-07-27 18:20:00"), asleep=False) is None
    assert okwake.stage(SCHOOL, at("2026-07-28 07:45:00"), asleep=True) is None
    # Asleep or not changes nothing inside the clock's own night.
    assert okwake.stage(SCHOOL, at("2026-07-28 07:10:00"), asleep=True) == "ok"


def test_the_wall_clock_decides_on_the_mornings_the_clocks_change() -> None:
    """ "07:00" is seven by the clock in the hall, whatever the offset: an
    aware time is read by its own wall clock, on either side of a change."""
    winter, summer = timezone(timedelta(hours=-5)), timezone(timedelta(hours=-4))
    # Spring forward, 2026-03-08 in North America: the night began at -5.
    assert okwake.stage(SCHOOL, datetime(2026, 3, 7, 23, 0, tzinfo=winter)) == "night"
    assert okwake.stage(SCHOOL, datetime(2026, 3, 8, 7, 59, tzinfo=summer)) == "almost"
    assert okwake.stage(SCHOOL, datetime(2026, 3, 8, 8, 0, tzinfo=summer)) == "ok"
    # Fall back, 2026-11-01: seven is still seven.
    assert okwake.stage(SCHOOL, datetime(2026, 11, 1, 7, 44, tzinfo=winter)) == "night"
    assert okwake.stage(SCHOOL, datetime(2026, 11, 1, 8, 0, tzinfo=winter)) == "ok"
    assert okwake.stage(SCHOOL, datetime(2026, 7, 28, 7, 0, tzinfo=UTC)) == "ok"


def test_the_night_face_is_never_brighter_than_the_screens_night() -> None:
    assert okwake.face_level(policy(start="19:00", brightness=30, night_brightness=12)) == 12
    assert okwake.face_level(policy(start="19:00", brightness=3, night_brightness=12)) == 3


def test_what_the_page_is_given() -> None:
    assert okwake.schedule(SCHOOL) == {
        "weekday": "07:00", "weekend": "08:00", "start": "19:00",
        "almost_minutes": 15, "ok_minutes": 30,
    }


def test_the_light_follows_each_stage_and_goes_off_after() -> None:
    lit = OkToWake(enabled=True, start="19:00", light="light.lamp",
                   light_night=0, light_almost=10, light_ok=40)
    assert okwake.light_call(lit, "night") == ("turn_off", {})
    service, data = okwake.light_call(lit, "almost")
    assert service == "turn_on"
    assert data == {"brightness_pct": 10, "rgb_color": list(okwake.LIGHT_COLORS["almost"])}
    assert okwake.light_call(lit, "ok")[1]["brightness_pct"] == 40
    assert okwake.light_call(lit, None) == ("turn_off", {})
    assert okwake.light_call(OkToWake(enabled=True, start="19:00"), "ok") is None


def test_on_needs_a_start_and_the_light_must_be_a_light() -> None:
    with pytest.raises(ValidationError, match="start time"):
        ScreenPolicy(ok_to_wake={"enabled": True})
    assert ScreenPolicy(ok_to_wake={"enabled": True, "start": "19:30"}).ok_to_wake.start == "19:30"
    assert ScreenPolicy(night_start="20:00", night_end="07:00",
                        ok_to_wake={"enabled": True, "start": ""}).ok_to_wake.start is None
    with pytest.raises(ValidationError, match="light"):
        OkToWake(light="switch.lamp")
    with pytest.raises(ValidationError):
        OkToWake(weekday_time="7am")
    with pytest.raises(ValidationError):
        OkToWake(weekday_time="24:00")


def test_a_screen_saved_before_the_clock_existed_reads_as_off() -> None:
    old = ScreenPolicy.model_validate({"night_start": "22:00", "night_end": "07:00"})
    assert old.ok_to_wake == OkToWake()
    assert old.ok_to_wake.light is None


def test_a_child_s_clock_is_the_clock_of_the_screens_in_their_room() -> None:
    """#136: the times come from the child; the screen keeps its brightness
    and turns no light; a screen's own clock is never replaced."""
    from homeframe.models.person import Person, PersonWake

    robin = Person(id="local_robin", entity_id="", kid=True,
                   wake=PersonWake(room_id="robin_room", weekday_time="06:30"))
    pet = Person(id="rex", entity_id="", wake=PersonWake(room_id="hall"),
                 pet={"species": "dog"})
    plain = ScreenPolicy(ok_to_wake=OkToWake(light="light.lamp", brightness=3))
    worn = okwake.policy_for(plain, "robin_room", [robin])
    assert worn.ok_to_wake.enabled and worn.ok_to_wake.weekday_time == "06:30"
    assert worn.ok_to_wake.start == "19:00"
    assert (worn.ok_to_wake.brightness, worn.ok_to_wake.light) == (3, None)
    assert okwake.policy_for(plain, "hall", [robin, pet]) is plain
    assert okwake.policy_for(plain, None, [robin]) is plain
    assert okwake.policy_for(SCHOOL, "robin_room", [robin]) is SCHOOL


def test_the_clock_in_words_for_screens_that_draw_no_picture() -> None:
    said = okwake.line(SCHOOL, at("2026-07-28 06:00:00"),
                       lambda stage, wake: f"{stage} {wake:%H:%M}")
    assert said == {"stage": "night", "wake": "07:00", "text": "night 07:00"}
    assert okwake.line(SCHOOL, at("2026-07-28 12:00:00"), lambda *_: "") is None


def test_changes_are_the_coming_picture_changes() -> None:
    # Monday 18:00: the night at 19:00, the sun coming up 06:45, the sun 07:00, done 07:30.
    found = okwake.changes(SCHOOL, at("2026-07-27 18:00:00"))
    assert found[:4] == [
        (at("2026-07-27 19:00:00"), "night"),
        (at("2026-07-28 06:45:00"), "almost"),
        (at("2026-07-28 07:00:00"), "ok"),
        (at("2026-07-28 07:30:00"), None),
    ]
    # In the night, only what is still to come.
    assert okwake.changes(SCHOOL, at("2026-07-28 06:50:00"))[0] == (at("2026-07-28 07:00:00"), "ok")


def test_changes_skip_an_almost_that_starts_with_the_night() -> None:
    clock = policy(start="06:50", weekday_time="07:00", weekend_time="07:00",
                   almost_minutes=30, ok_minutes=30)
    found = okwake.changes(clock, at("2026-07-28 06:00:00"))
    assert found[:3] == [(at("2026-07-28 06:50:00"), "almost"),
                         (at("2026-07-28 07:00:00"), "ok"), (at("2026-07-28 07:30:00"), None)]


def test_no_changes_without_the_clock() -> None:
    assert okwake.changes(ScreenPolicy(), at("2026-07-28 06:00:00")) == []
