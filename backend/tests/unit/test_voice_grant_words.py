"""The words of a grant by voice (#239, voice/grant_words.py): what is asked
for, never a sensitive thing, and how long."""

from __future__ import annotations

from datetime import timedelta

import pytest

from homeframe.voice.grant_words import access, duration, said_duration


@pytest.mark.parametrize(("said", "capability", "tv"), [
    ("the TV", "media", "tv"),
    ("TV", "media", "tv"),
    ("the playroom TV", "media", "playroom tv"),
    ("the TV and music", "media", None),
    ("the lights", "lights", None),
    ("the bedroom lights", "lights", None),
    ("the fan", "fans", None),
    ("the blinds", "covers", None),
    ("the heating", "climate", None),
    ("the thermostat", "climate", None),
    ("the music", "music", None),
    ("the shopping list", "lists", None),
    ("the calendar", "calendars", None),
    ("the robot vacuum", "vacuums", None),
])
def test_what_voice_may_give(said, capability, tv) -> None:
    asked = access(said)
    assert (asked.capability, asked.sensitive, asked.tv) == (capability, None, tv)


@pytest.mark.parametrize(("said", "sensitive"), [
    ("the front door", "the doors"), ("the door", "the doors"), ("the back door", "the doors"),
    ("the locks", "the locks"), ("the deadbolt", "the locks"),
    ("the garage", "the garage"), ("the garage door", "the garage"),
    ("the gate", "the gate"), ("the alarm", "the alarm"), ("the security system", "the alarm"),
    ("the cameras", "the cameras"), ("the doorbell", "the cameras"),
    ("admin", "the admin pages"), ("the settings", "the admin pages"),
    # A door word anywhere is a door: "the garage lights" too.
    ("the garage lights", "the garage"), ("the front door light", "the doors"),
])
def test_never_a_lock_the_alarm_the_garage_a_door_or_the_cameras(said, sensitive) -> None:
    asked = access(said)
    assert (asked.capability, asked.sensitive) == (None, sensitive)


@pytest.mark.parametrize("said", ["", "the hot tub", "movie night", "everything", "the house"])
def test_anything_else_is_nothing(said) -> None:
    assert access(said).capability is None and access(said).sensitive is None


@pytest.mark.parametrize(("said", "minutes"), [
    ("an hour", 60), ("1 hour", 60), ("one hour", 60), ("for an hour", 60),
    ("30 minutes", 30), ("thirty minutes", 30), ("half an hour", 30), ("a half hour", 30),
    ("15 mins", 15), ("a quarter of an hour", 15), ("an hour and a half", 90),
    ("two and a half hours", 150), ("2 hours", 120), ("1.5 hours", 90), ("90 minutes", 90),
    ("twenty five minutes", 25), ("a couple of hours", 120), ("a day", 24 * 60),
    ("2 days", 48 * 60), ("another hour", 60),
])
def test_how_long(said, minutes) -> None:
    assert duration(said) == timedelta(minutes=minutes)


@pytest.mark.parametrize("said", ["", "a while", "tonight", "until bedtime", "0 minutes",
                                  "forever", "hours"])
def test_no_length_is_not_guessed(said) -> None:
    assert duration(said) is None


def test_the_length_said_back() -> None:
    assert said_duration(timedelta(hours=1)) == "1 hour"
    assert said_duration(timedelta(minutes=30)) == "30 minutes"
    assert said_duration(timedelta(minutes=90)) == "1 hour and 30 minutes"
    assert said_duration(timedelta(hours=2)) == "2 hours"
    assert said_duration(timedelta(minutes=1)) == "1 minute"
