"""How long an e-ink display sleeps: night, someone in the room, nobody home, battery."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest

from homeframe.eink.models import RefreshSettings
from homeframe.eink.refresh import (
    MAX_SECONDS,
    MIN_SECONDS,
    NAP_SECONDS,
    Presence,
    battery_percent,
    next_refresh,
)

DEFAULTS = RefreshSettings()


@pytest.fixture(autouse=True)
def _utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """These nights are naive local times; another test may have set the
    process zone to one whose clock changes on Nov 1 (core/timezone.py)."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()
NOON = datetime(2026, 10, 31, 12, 0)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, 31, hour, minute)


def test_daytime_is_the_ordinary_interval() -> None:
    refresh = next_refresh(DEFAULTS, now=NOON, presence=Presence(someone_home=True))
    assert (refresh.seconds, refresh.reason) == (900, "daytime")


def test_someone_in_the_room_is_faster() -> None:
    refresh = next_refresh(DEFAULTS, now=NOON, presence=Presence(someone_home=True, in_room=True))
    assert refresh.seconds == 300
    assert refresh.reason == "someone is in the room"


def test_nobody_home_is_slower() -> None:
    refresh = next_refresh(DEFAULTS, now=NOON, presence=Presence(someone_home=False))
    assert (refresh.seconds, refresh.reason) == (3600, "nobody is home")


def test_unknown_presence_is_daytime() -> None:
    assert next_refresh(DEFAULTS, now=NOON, presence=Presence()).seconds == 900


@pytest.mark.parametrize(
    ("now", "seconds"),
    [
        (at(23, 0), 7 * 3600),  # the window opens: sleep till six
        (at(23, 30), int(6.5 * 3600)),
        (at(2, 0), 4 * 3600),  # past midnight, inside the wrapped window
        (at(5, 59), 60),
    ],
)
def test_night_sleeps_until_the_morning(now: datetime, seconds: int) -> None:
    refresh = next_refresh(DEFAULTS, now=now, presence=Presence(in_room=True))
    assert refresh.seconds == seconds
    assert refresh.reason == "night, until 06:00"


def test_night_ends_on_time() -> None:
    assert next_refresh(DEFAULTS, now=at(6, 0), presence=Presence()).reason == "daytime"


def test_a_long_night_is_capped_at_eight_hours() -> None:
    settings = RefreshSettings(night_start="20:00", night_end="08:00")
    refresh = next_refresh(settings, now=at(20, 0), presence=Presence())
    assert refresh.seconds == MAX_SECONDS
    assert "at most 8 hours" in refresh.reason


def test_the_house_asleep_outside_the_window_is_a_nap() -> None:
    refresh = next_refresh(DEFAULTS, now=at(22, 0), presence=Presence(asleep=True, in_room=True))
    assert (refresh.seconds, refresh.reason) == (NAP_SECONDS, "the house is asleep")


def test_the_sleep_state_can_be_ignored() -> None:
    settings = RefreshSettings(follow_sleep_state=False)
    refresh = next_refresh(settings, now=at(22, 0), presence=Presence(asleep=True, in_room=True))
    assert refresh.seconds == 300


def test_no_night_window() -> None:
    settings = RefreshSettings(night_start=None, night_end=None)
    assert next_refresh(settings, now=at(2, 0), presence=Presence()).reason == "daytime"


def test_a_low_battery_halves_the_rate_unless_charging() -> None:
    low = next_refresh(DEFAULTS, now=NOON, presence=Presence(), battery=12)
    assert low.seconds == 1800
    assert "battery 12%" in low.reason
    charging = next_refresh(DEFAULTS, now=NOON, presence=Presence(), battery=12, charging=True)
    assert charging.seconds == 900
    fine = next_refresh(DEFAULTS, now=NOON, presence=Presence(), battery=60)
    assert fine.seconds == 900


def test_the_answer_is_always_in_bounds() -> None:
    settings = RefreshSettings(active_seconds=60)
    refresh = next_refresh(settings, now=NOON, presence=Presence(in_room=True))
    assert MIN_SECONDS <= refresh.seconds <= MAX_SECONDS


def test_night_settings_go_together() -> None:
    with pytest.raises(ValueError):
        RefreshSettings(night_start="22:00", night_end=None)
    with pytest.raises(ValueError):
        RefreshSettings(night_start="25:00", night_end="06:00")


def test_battery_percent_from_volts() -> None:
    assert battery_percent(None) is None
    assert battery_percent(0) is None
    assert battery_percent(4.2) == 100
    assert battery_percent(3.7) == 50
    assert battery_percent(3.0) == 0


# --- urgent: an alert brings the next wake forward, within a budget -----------

from homeframe.eink.models import UrgentLog  # noqa: E402
from homeframe.eink.refresh import DUE_MARGIN, Watched, spend  # noqa: E402

JAMMED = Watched("lock_jammed|lock.front", "Front door is jammed", "critical")
UNLOCKED = Watched("doors_unlocked|lock.front", "Front door is unlocked", "warning")


def wake(settings=DEFAULTS, *, now=NOON, alerts=(), log=None, battery=None, after_urgent=False,
         presence=Presence(someone_home=True)):
    return next_refresh(settings, now=now, presence=presence, battery=battery, alerts=alerts,
                        log=log, after_urgent=after_urgent)


def test_a_critical_alert_wakes_it_sooner() -> None:
    refresh = wake(alerts=[JAMMED])
    assert refresh.seconds == DEFAULTS.urgent_seconds == 300
    assert refresh.reason == "urgent: Front door is jammed"
    assert refresh.urgent_key == JAMMED.key


def test_a_warning_waits_for_the_usual_wake_by_default() -> None:
    refresh = wake(alerts=[UNLOCKED])
    assert (refresh.seconds, refresh.reason, refresh.urgent_key) == (900, "daytime", None)


def test_the_least_severity_is_a_setting() -> None:
    settings = RefreshSettings(urgent_severity="warning")
    assert wake(settings, alerts=[UNLOCKED]).reason == "urgent: Front door is unlocked"
    off = RefreshSettings(urgent_severity="off")
    assert wake(off, alerts=[JAMMED]).seconds == 900


def test_urgent_never_makes_it_sleep_longer() -> None:
    settings = RefreshSettings(active_seconds=120, urgent_seconds=300)
    refresh = wake(settings, alerts=[JAMMED], presence=Presence(in_room=True))
    assert (refresh.seconds, refresh.urgent_key) == (120, None)


def test_urgent_interval_is_bounded() -> None:
    with pytest.raises(ValueError):
        RefreshSettings(urgent_seconds=60)
    with pytest.raises(ValueError):
        RefreshSettings(urgent_seconds=901)


def test_a_rule_alert_counting_down_wakes_it_when_due() -> None:
    due = Watched("lock_jammed|lock.back", "Back door is jammed", "critical", due_in=200)
    refresh = wake(alerts=[due])
    assert refresh.seconds == 200 + DUE_MARGIN
    assert refresh.reason == "urgent: Back door is jammed (due)"
    # Due after the usual wake anyway: nothing to bring forward.
    assert wake(alerts=[Watched("k", "Later", "critical", due_in=2000)]).seconds == 900


def test_each_alert_gets_a_few_early_wakes_then_its_usual_pace() -> None:
    log = None
    seconds = []
    for _ in range(5):
        refresh = wake(alerts=[JAMMED], log=log)
        seconds.append(refresh.seconds)
        log = spend(log, refresh, NOON)
    assert seconds == [300, 300, 300, 900, 900]
    assert log.alerts == {JAMMED.key: 3} and log.today == 3
    assert wake(alerts=[JAMMED], log=log).reason == "daytime; early wakes for this alert used up"
    # Another alert has its own.
    other = Watched("safety|binary_sensor.smoke", "Smoke", "critical")
    assert wake(alerts=[JAMMED, other], log=log).urgent_key == other.key


def test_a_day_has_a_budget_and_the_next_day_a_new_one() -> None:
    settings = RefreshSettings(urgent_per_day=2)
    log = UrgentLog(day=NOON.date().isoformat(), today=2, alerts={})
    refresh = wake(settings, alerts=[JAMMED], log=log)
    assert refresh.seconds == 900
    assert refresh.reason == "daytime; early wakes for today used up"
    tomorrow = NOON + timedelta(days=1)
    assert wake(settings, now=tomorrow, alerts=[JAMMED], log=log).seconds == 300
    assert spend(log, wake(settings, now=tomorrow, alerts=[JAMMED], log=log), tomorrow).today == 1


def test_the_wake_that_finds_it_cleared_says_so_and_paces_as_usual() -> None:
    first = wake(alerts=[JAMMED])
    log = spend(None, first, NOON)
    cleared = wake(alerts=[], log=log, after_urgent=True)
    assert (cleared.seconds, cleared.reason) == (900, "all clear; daytime")
    # And the cleared alert is forgotten, so its next time starts afresh.
    assert spend(log, cleared, NOON).alerts == {}
    assert spend(log, cleared, NOON).today == 1


def test_at_night_only_a_critical_alert_wakes_it() -> None:
    settings = RefreshSettings(urgent_severity="warning")
    night = wake(settings, now=at(2, 0), alerts=[UNLOCKED])
    assert (night.seconds, night.reason) == (4 * 3600, "night, until 06:00")
    critical = wake(settings, now=at(2, 0), alerts=[JAMMED])
    assert (critical.seconds, critical.reason) == (300, "urgent: Front door is jammed")
    asleep = wake(settings, now=at(21, 0), alerts=[UNLOCKED], presence=Presence(asleep=True))
    assert asleep.seconds == NAP_SECONDS


def test_a_low_battery_never_wakes_early() -> None:
    refresh = wake(alerts=[JAMMED], battery=12)
    assert refresh.seconds == 1800
    assert refresh.urgent_key is None
    assert "battery 12%" in refresh.reason
    due = wake(alerts=[Watched("k", "Due", "critical", due_in=60)], battery=12)
    assert due.seconds == 1800


def test_a_long_title_keeps_the_reason_short() -> None:
    refresh = wake(alerts=[Watched("k", "x" * 300, "critical")])
    assert len(refresh.reason) <= 128 and refresh.reason.startswith("urgent: xxx")


# --- ok-to-wake: the display wakes for the clock's changes (#136) -------------

from zoneinfo import ZoneInfo  # noqa: E402

from homeframe.eink.refresh import seconds_until  # noqa: E402

NIGHT_SIX = RefreshSettings(night_start="22:00", night_end="06:00")


def test_the_night_is_cut_for_the_sun_coming_up() -> None:
    # Asleep until 06:00 by the window; the sun starts coming up at 05:45.
    changes = [(datetime(2026, 11, 1, 5, 45), "almost"), (datetime(2026, 11, 1, 6, 0), "ok")]
    refresh = next_refresh(NIGHT_SIX, now=datetime(2026, 11, 1, 2, 0), presence=Presence(),
                           changes=changes)
    assert refresh.seconds == 3 * 3600 + 45 * 60 + DUE_MARGIN
    assert refresh.reason == "ok-to-wake: the sun coming up at 05:45"


def test_a_change_minutes_before_the_usual_wake_still_wakes_for_it() -> None:
    changes = [(at(12, 5), "ok")]
    refresh = next_refresh(DEFAULTS, now=NOON, presence=Presence(someone_home=True),
                           changes=changes)
    assert refresh.seconds == 5 * 60 + DUE_MARGIN
    assert refresh.reason == "ok-to-wake: the sun at 12:05"


def test_no_extra_wake_when_nothing_changes_before_the_usual_one() -> None:
    usual = next_refresh(DEFAULTS, now=NOON, presence=Presence(someone_home=True))
    later = next_refresh(DEFAULTS, now=NOON, presence=Presence(someone_home=True),
                         changes=[(at(12, 30), "ok"), (at(13, 0), None)])
    assert later == usual
    # A change in the margin of the usual wake is no reason for another one.
    edge = next_refresh(DEFAULTS, now=NOON, presence=Presence(someone_home=True),
                        changes=[(NOON + timedelta(seconds=900 - DUE_MARGIN), "ok")])
    assert edge.seconds == 900 and edge.reason == "daytime"


def test_a_change_just_past_is_skipped_and_a_near_one_waits_a_minute() -> None:
    changes = [(NOON - timedelta(minutes=1), "almost"), (NOON + timedelta(seconds=10), "ok")]
    refresh = next_refresh(DEFAULTS, now=NOON, presence=Presence(someone_home=True),
                           changes=changes)
    assert refresh.seconds == MIN_SECONDS


def test_a_low_battery_still_wakes_for_the_sun() -> None:
    refresh = next_refresh(NIGHT_SIX, now=datetime(2026, 11, 1, 2, 0), presence=Presence(),
                           battery=5, changes=[(datetime(2026, 11, 1, 6, 30), "ok")])
    # The night until 06:00 doubled is 8 hours; the sun at 06:30 comes first.
    assert refresh.seconds == 4 * 3600 + 30 * 60 + DUE_MARGIN


def test_the_change_wins_over_an_urgent_wake_and_spends_no_budget() -> None:
    refresh = next_refresh(
        DEFAULTS, now=NOON, presence=Presence(someone_home=True), alerts=[JAMMED],
        changes=[(NOON + timedelta(seconds=60), "ok")])
    assert refresh.seconds == 60 + DUE_MARGIN
    assert refresh.urgent_key is None


NEW_YORK = ZoneInfo("America/New_York")


def test_seconds_until_counts_the_clock_change() -> None:
    # 2026-11-01: clocks go back an hour at 02:00 in New York.
    now = datetime(2026, 11, 1, 0, 30, tzinfo=NEW_YORK)
    assert seconds_until(now, datetime(2026, 11, 1, 7, 0)) == 7 * 3600 + 30 * 60
    # 2026-03-08: clocks go forward an hour at 02:00.
    now = datetime(2026, 3, 8, 0, 30, tzinfo=NEW_YORK)
    assert seconds_until(now, datetime(2026, 3, 8, 7, 0)) == 5 * 3600 + 30 * 60


def test_the_night_and_the_sun_across_a_clock_change() -> None:
    settings = RefreshSettings(night_start="22:00", night_end="08:00")
    now = datetime(2026, 3, 8, 1, 0, tzinfo=NEW_YORK)
    night = next_refresh(settings, now=now, presence=Presence())
    assert night.seconds == 6 * 3600  # 01:00 to 08:00 is six real hours tonight
    sun = next_refresh(settings, now=now, presence=Presence(),
                       changes=[(datetime(2026, 3, 8, 6, 45), "almost")])
    assert sun.seconds == 4 * 3600 + 45 * 60 + DUE_MARGIN
