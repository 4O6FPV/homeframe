"""Local policy evaluation — the thing that keeps working when the server does not."""

from __future__ import annotations

import json
from datetime import datetime, time
from pathlib import Path

import pytest

from hadash_agent.policy import (
    AWAKE,
    DEFAULT_CACHE,
    ScreenPolicy,
    load_cached,
    save_cached,
)

KITCHEN = ScreenPolicy(
    idle_seconds=900, idle_mode="clock", wake_on=["binary_sensor.kitchen_presence_occupancy"]
)
BEDROOM = ScreenPolicy(
    idle_seconds=600, idle_mode="black",
    night_start="22:00", night_end="07:00", night_mode="off",
)


def at(hour, minute=0):
    return datetime(2026, 7, 26, hour, minute)


def test_kitchen_shows_a_clock_once_idle() -> None:
    assert KITCHEN.desired_state(now=at(14), idle_seconds=0) == AWAKE
    assert KITCHEN.desired_state(now=at(14), idle_seconds=901) == "clock"


def test_bedroom_is_dark_through_the_night() -> None:
    # Left alone, which is the normal state of a bedroom panel at night.
    assert BEDROOM.desired_state(now=at(23), idle_seconds=61) == "off"
    assert BEDROOM.desired_state(now=at(3), idle_seconds=61) == "off"
    assert BEDROOM.desired_state(now=at(12), idle_seconds=61) == AWAKE


def test_night_still_lets_you_use_the_panel() -> None:
    """Touched a second ago at 2am: awake, not asleep.

    Night used to outrank idle outright — "still 2am, still dark". That is
    true at 2am and wrong at 11pm, when somebody is awake with a hand on the
    panel and it replaces itself with a sleeping face. The window now changes
    how *fast* it sleeps, not whether it can be used at all.
    """
    assert BEDROOM.desired_state(now=at(2), idle_seconds=0) == AWAKE


def test_night_sleeps_faster_than_the_day_does() -> None:
    # A minute of being left alone at night, against ten in the afternoon.
    assert BEDROOM.desired_state(now=at(2), idle_seconds=61) == "off"
    assert BEDROOM.desired_state(now=at(14), idle_seconds=61) == AWAKE


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [(21, 59, AWAKE), (22, 1, "off"), (3, 0, "off"), (6, 59, "off"), (7, 1, AWAKE)],
)
def test_the_night_window_wraps_midnight(hour, minute, expected) -> None:
    # Between the two thresholds: past the night one (60s) and short of the
    # day one (600s), so this tests the *window* rather than either timer.
    assert BEDROOM.desired_state(now=at(hour, minute), idle_seconds=61) == expected


def test_a_policy_with_nothing_set_never_blanks() -> None:
    assert ScreenPolicy().desired_state(now=at(3), idle_seconds=99999) == AWAKE


# --- tolerance --------------------------------------------------------------


def test_unknown_fields_from_a_newer_server_are_ignored() -> None:
    """A newer server must be able to add a field without every panel needing
    an agent update first."""
    policy = ScreenPolicy.from_dict(
        {"idle_seconds": 60, "brand_new_setting": "whatever", "idle_mode": "black"}
    )
    assert policy.idle_seconds == 60
    assert policy.idle_mode == "black"


def test_a_malformed_time_disables_the_window_rather_than_crashing() -> None:
    policy = ScreenPolicy(night_start="25:99", night_end="07:00", night_mode="off")
    assert policy.desired_state(now=at(3), idle_seconds=0) == AWAKE


def test_from_dict_survives_nothing() -> None:
    assert ScreenPolicy.from_dict(None).idle_seconds == 0
    assert ScreenPolicy.from_dict({}).idle_mode == "clock"


# --- the day's brightness (#217) ----------------------------------------------


def test_the_day_level_is_the_servers_and_full_when_it_has_none() -> None:
    assert ScreenPolicy().day_level == 100
    assert ScreenPolicy.from_dict({"day_brightness": None}).day_level == 100
    assert ScreenPolicy.from_dict({"day_brightness": 60}).day_level == 60
    assert ScreenPolicy.from_dict({"day_brightness": 1}).day_level == 1


def test_a_day_level_that_is_not_a_percentage_is_full_never_dark() -> None:
    """A zero, a negative, a word, a fraction: none of them may leave a wall
    dark by day with nothing in the admin that says why."""
    for bad in (0, -5, 101, 250, "60", 59.5, True, False, [60], {}):
        assert ScreenPolicy.from_dict({"day_brightness": bad}).day_level == 100, bad


def test_the_day_level_is_kept_in_the_saved_policy(tmp_path: Path) -> None:
    path = tmp_path / "policy.json"
    save_cached(ScreenPolicy.from_dict({"day_brightness": 45, "brightness_follows": "sensor.lux"}), path)
    kept = load_cached(path)
    assert (kept.day_level, kept.brightness_follows) == (45, "sensor.lux")


# --- a dimmer stretch of the day (#217) ---------------------------------------


def test_the_lit_level_is_the_dimmer_windows_while_it_is_open() -> None:
    policy = ScreenPolicy.from_dict({
        "day_brightness": 80, "dimmer_start": "20:00", "dimmer_end": "22:00", "dimmer_brightness": 30,
    })
    assert policy.lit_level(time(19, 59)) == 80
    assert policy.lit_level(time(20, 0)) == 30
    assert policy.lit_level(time(21, 59)) == 30
    assert policy.lit_level(time(22, 0)) == 80


def test_a_dimmer_window_wraps_midnight_and_never_brightens() -> None:
    late = ScreenPolicy.from_dict({"dimmer_start": "21:00", "dimmer_end": "01:00", "dimmer_brightness": 25})
    assert [late.lit_level(time(h, 30)) for h in (20, 21, 0, 1)] == [100, 25, 25, 100]
    low = ScreenPolicy.from_dict({
        "day_brightness": 20, "dimmer_start": "21:00", "dimmer_end": "01:00", "dimmer_brightness": 40,
    })
    assert low.lit_level(time(22, 0)) == 20


def test_a_dimmer_window_that_is_not_whole_or_has_no_level_changes_nothing() -> None:
    for served in (
        {},
        {"dimmer_start": "20:00", "dimmer_brightness": 30},
        {"dimmer_end": "22:00", "dimmer_brightness": 30},
        {"dimmer_start": "20:00", "dimmer_end": "20:00", "dimmer_brightness": 30},
        {"dimmer_start": "20:00", "dimmer_end": "23:00"},
        {"dimmer_start": "20:00", "dimmer_end": "23:00", "dimmer_brightness": 0},
        {"dimmer_start": "20:00", "dimmer_end": "23:00", "dimmer_brightness": "30"},
        {"dimmer_start": "20:00", "dimmer_end": "23:00", "dimmer_brightness": True},
        {"dimmer_start": "soon", "dimmer_end": "23:00", "dimmer_brightness": 30},
        {"dimmer_start": 20, "dimmer_end": 23, "dimmer_brightness": 30},
    ):
        policy = ScreenPolicy.from_dict({"day_brightness": 70, **served})
        assert policy.lit_level(time(20, 30)) == 70, served


def test_the_dimmer_window_is_kept_in_the_saved_policy(tmp_path: Path) -> None:
    path = tmp_path / "policy.json"
    save_cached(ScreenPolicy.from_dict(
        {"dimmer_start": "20:00", "dimmer_end": "22:00", "dimmer_brightness": 30}), path)
    assert load_cached(path).lit_level(time(21, 0)) == 30


def test_a_policy_saved_before_the_day_level_was_kept_is_full(tmp_path: Path) -> None:
    """What an agent before 0.7.25 left on the disk has no day level in it."""
    path = tmp_path / "policy.json"
    path.write_text('{"idle_seconds": 0, "night_mode": "dim", "night_brightness": 12}')
    assert load_cached(path).day_level == 100


# --- the cache --------------------------------------------------------------


def test_a_cached_policy_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "policy.json"
    assert save_cached(BEDROOM, path) is True
    assert load_cached(path) == BEDROOM


def test_the_cache_is_what_keeps_the_bedroom_dark_with_the_server_down(tmp_path) -> None:
    """The reason this file exists: no server, still 2am, still dark."""
    path = tmp_path / "policy.json"
    save_cached(BEDROOM, path)
    offline = load_cached(path)
    assert offline.desired_state(now=at(2), idle_seconds=61) == "off"


def test_the_write_is_atomic(tmp_path: Path) -> None:
    """A panel that loses power mid-write must not come back with a truncated
    policy and no idea when night is."""
    path = tmp_path / "policy.json"
    save_cached(KITCHEN, path)
    assert not list(tmp_path.glob("*.tmp")), "temp file left behind"
    assert json.loads(path.read_text())["idle_seconds"] == 900


@pytest.mark.adversarial
def test_a_corrupt_cache_reads_as_absent_rather_than_raising(tmp_path: Path) -> None:
    path = tmp_path / "policy.json"
    path.write_text("{ this is not json")
    assert load_cached(path) is None


@pytest.mark.adversarial
def test_a_missing_cache_is_not_an_error(tmp_path: Path) -> None:
    assert load_cached(tmp_path / "never-written.json") is None


@pytest.mark.adversarial
def test_an_unwritable_cache_directory_does_not_stop_the_agent(tmp_path: Path) -> None:
    """Losing the cache degrades the offline behavior; it must not take down
    the screen control that still works."""
    blocked = tmp_path / "ro"
    blocked.mkdir()
    blocked.chmod(0o500)
    try:
        assert save_cached(KITCHEN, blocked / "sub" / "policy.json") is False
    finally:
        blocked.chmod(0o700)


@pytest.mark.adversarial
def test_the_unit_can_write_the_path_the_code_caches_to() -> None:
    """The unit and the default path drifted, and only the panel knew.

    `ProtectSystem=strict` makes the whole filesystem read-only bar what is
    named, and nothing named /var/lib/hadash-agent. So every fetch logged
    `policy_cache_write_failed … Read-only file system` and carried on, exactly
    as the graceful-degradation test above says it should — which is why no
    test caught it. The fallback was working perfectly; the thing it was
    falling back *from* had never run once on real hardware.

    So this asserts the rung rather than the outcome: that the unit grants
    write access to the directory `DEFAULT_CACHE` actually lives in.
    """
    unit = (
        Path(__file__).resolve().parents[1] / "systemd" / "hadash-agent.service"
    ).read_text()

    directory = DEFAULT_CACHE.parent
    assert directory == Path("/var/lib") / "hadash-agent"

    # Line-anchored, not a substring. The first version of this test was a
    # substring check and passed happily against a commented-out
    # `#StateDirectory=` — a test for a systemd directive that could not tell
    # a directive from a note about one.
    directives = {
        line.strip() for line in unit.splitlines() if not line.strip().startswith("#")
    }
    granted = (
        f"StateDirectory={directory.name}" in directives
        or f"ReadWritePaths={directory}" in directives
    )
    assert granted, (
        f"{unit} does not let the service write {directory}, so the cached "
        "policy a panel falls back on when the server is down is never written."
    )


@pytest.mark.adversarial
def test_the_writable_rung_is_asserted_before_the_cache_is_trusted(
    tmp_path: Path, caplog
) -> None:
    """The test above proves the fallback works; this proves the agent no
    longer *lands* on the fallback silently. A configured directory that
    cannot be written is probed at startup, the unit's own state directory
    is used instead, and the probe leaves nothing behind in either."""
    from hadash_agent.config import writable_cache_dir

    blocked = tmp_path / "ro"
    blocked.mkdir()
    blocked.chmod(0o500)
    fallback = tmp_path / "state"
    try:
        with caplog.at_level("WARNING"):
            assert writable_cache_dir(blocked, fallback) == fallback
        assert "cache_dir_unwritable" in caplog.text
        assert fallback.is_dir()
        assert list(fallback.iterdir()) == [], "the probe file must be removed"
        assert list(blocked.iterdir()) == []

        # The configured directory wins whenever it can be written.
        assert writable_cache_dir(fallback, blocked) == fallback

        # Neither writable: the configured path comes back so the failure
        # stays visible in policy_cache_write_failed, and nothing raises.
        caplog.clear()
        with caplog.at_level("WARNING"):
            assert writable_cache_dir(blocked, blocked / "deeper") == blocked
        assert "cache_dir_unavailable" in caplog.text
    finally:
        blocked.chmod(0o700)
