"""Sleep sounds (alarms/sleep_sounds.py): what a bedside screen plays through the night."""

from __future__ import annotations

import pytest

from homeframe.alarms.model import AlarmError
from homeframe.alarms.sleep_sounds import (
    BEFORE_ALARM_MS,
    FADE_SECONDS,
    QUIET_BEFORE_MS,
    SleepSounds,
)

MIN = 60_000


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000_000

    def __call__(self) -> int:
        return self.t


def make(upcoming=None):
    clock = Clock()
    told: list[str] = []
    sleep = SleepSounds(
        clock, lambda s: s in {"rain-light", "fan"}, lambda: upcoming or [], told.append
    )
    return sleep, clock, told


def test_it_plays_until_its_timer_and_then_stops() -> None:
    sleep, clock, told = make()
    block = sleep.play("bedside", "rain-light", volume=35, minutes=45)
    assert block == {
        "playing": True,
        "sound": "rain-light",
        "url": "/api/alarms/sounds/rain-light/file",
        "volume": 35,
        "until": clock.t + 45 * MIN,
        "fade_seconds": FADE_SECONDS,
    }
    assert told == ["bedside"]
    clock.t += 45 * MIN
    sleep.tick()
    assert sleep.block("bedside")["playing"] is False and told == ["bedside", "bedside"]


def test_all_night_lasts_until_the_alarm_and_fades_ahead_of_it() -> None:
    ring = 1_000_000_000 + 7 * 60 * MIN
    sleep, clock, _told = make(
        [{"at": ring, "panels": ["bedside"]}, {"at": ring - MIN, "panels": ["hall"]}]
    )
    block = sleep.play("bedside", "fan")
    # Silent a little before the ring, after a long fade.
    assert (
        block["until"] == ring - QUIET_BEFORE_MS
        and block["fade_seconds"] == BEFORE_ALARM_MS // 1000
    )
    clock.t = ring - QUIET_BEFORE_MS
    sleep.tick()
    assert sleep.block("bedside")["playing"] is False


def test_a_timer_that_ends_first_is_kept() -> None:
    ring = 1_000_000_000 + 7 * 60 * MIN
    sleep, clock, _ = make([{"at": ring, "panels": ["bedside"]}])
    assert sleep.play("bedside", "fan", minutes=30)["until"] == clock.t + 30 * MIN


def test_nonsense_is_refused() -> None:
    sleep, _clock, told = make()
    for call in (
        lambda: sleep.play("bedside", "kazoo"),
        lambda: sleep.play("bedside", "fan", volume=0),
        lambda: sleep.play("bedside", "fan", minutes=24 * 60),
    ):
        with pytest.raises(AlarmError):
            call()
    assert told == [] and sleep.stop("bedside") == {"playing": False, "fade_seconds": FADE_SECONDS}


def test_it_survives_a_restart() -> None:
    sleep, clock, _ = make()
    sleep.play("bedside", "fan", minutes=60)
    again = SleepSounds(clock, lambda s: True, lambda: [], lambda p: None, sleep.record())
    assert again.block("bedside")["sound"] == "fan"


def test_on_a_speaker_the_screen_itself_stays_quiet() -> None:
    clock = Clock()
    sleep = SleepSounds(clock, lambda s: s == "rain-light", lambda: [], lambda _p: None,
                        speaker_for=lambda p: "media_player.bedroom" if p == "bedroom" else None)
    sleep.play("bedroom", "rain-light", volume=30)
    assert sleep.block("bedroom")["speaker"] == "media_player.bedroom"
    assert sleep.block("bedroom")["playing"] is True  # the sheet shows it playing
    assert sleep.device_block("bedroom")["playing"] is False  # the app does not play it
    sleep.play("bedside", "rain-light", volume=30)
    assert sleep.device_block("bedside")["playing"] is True
    assert "speaker" not in sleep.block("bedside")
