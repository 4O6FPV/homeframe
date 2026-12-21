"""What the e-ink face says, worked out from Home Assistant's states and events."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from homeframe.eink.data import (
    alerts_for,
    doors_from,
    events_from,
    people_from,
    states_from,
    weather_from,
)
from homeframe.eink.face import Event, Person, State, Weather

NOW = datetime(2026, 10, 31, 12, 0)


def test_events_are_said_the_way_a_person_reads_them() -> None:
    raw = [
        {"summary": "Later", "start": "2026-11-02T08:15:00", "end": "2026-11-02T09:00:00"},
        {"summary": "Swim", "start": "2026-10-31T15:30:00", "end": "2026-10-31T16:30:00"},
        {"summary": "Bins", "start": "2026-11-01", "end": "2026-11-02"},
        {"summary": "Over", "start": "2026-10-31T09:00:00", "end": "2026-10-31T10:00:00"},
        {"summary": "Going on", "start": "2026-10-31T11:30:00", "end": "2026-10-31T13:00:00"},
        {"summary": "Holiday", "start": "2026-10-30", "end": "2026-11-03"},
        {"summary": "", "start": "2026-10-31T18:00:00", "end": "2026-10-31T19:00:00"},
    ]
    assert events_from(raw, NOW, hour12=True) == [
        Event("Today", "Holiday"),
        Event("Now", "Going on"),
        Event("Today 3:30 pm", "Swim"),
        Event("Today 6 pm", "Busy"),
        Event("Tomorrow", "Bins"),
        Event("Mon 8:15 am", "Later"),
    ]
    assert events_from(raw[1:2], NOW, hour12=False) == [Event("Today 15:30", "Swim")]


def test_an_event_on_two_peoples_calendars_is_one_line() -> None:
    # #81: the same dinner from both calendars, one of them writing it in UTC.
    start = datetime(2026, 10, 31, 18, 0).astimezone()
    end = start + timedelta(hours=2)
    raw = [
        {"summary": "Dinner", "start": start.isoformat(), "end": end.isoformat()},
        {"summary": "dinner ", "start": start.astimezone(UTC).isoformat(),
         "end": end.astimezone(UTC).isoformat()},
        {"summary": "Bins", "start": "2026-11-01", "end": "2026-11-02"},
        {"summary": "Bins", "start": "2026-11-01", "end": "2026-11-02"},
    ]
    assert [e.title for e in events_from(raw, NOW, hour12=True)] == ["Dinner", "Bins"]


def test_events_in_another_zone_are_shown_in_local_time() -> None:
    # An offset-aware start lands in local time (the test's TZ is the process's).
    aware = [{"summary": "Call", "start": "2026-10-31T23:00:00+00:00",
              "end": "2026-10-31T23:30:00+00:00"}]
    shown = events_from(aware, datetime(2026, 10, 30, 12, 0), hour12=False)
    assert len(shown) == 1 and shown[0].title == "Call"


def test_weather_with_todays_high_and_low() -> None:
    states = {"weather.home": {"state": "partlycloudy", "attributes": {"temperature": 11.6}}}
    assert weather_from(states, "weather.home", [{"temperature": 14.2, "templow": -0.4}]) == (
        Weather("12°", "Partly cloudy", "partlycloudy", high="14°", low="0°")
    )
    assert weather_from(states, "weather.none", []) is None
    gone = {"weather.home": {"state": "unavailable", "attributes": {}}}
    assert weather_from(gone, "weather.home", []) is None


def test_people_home_and_away() -> None:
    states = {"person.alex": {"state": "home", "attributes": {"friendly_name": "Alex Doe"}},
              "person.sam": {"state": "work", "attributes": {}}}
    assert people_from(states, ["person.alex", "person.sam", "person.gone"]) == [
        Person("Alex", True), Person("Sam", False)]


def test_doors_say_what_wants_a_look_or_that_all_is_well() -> None:
    states = {
        "lock.front": {"state": "locked", "attributes": {"friendly_name": "Front door"}},
        "cover.garage": {"state": "open", "attributes": {"friendly_name": "Garage"}},
        "binary_sensor.gate": {"state": "off", "attributes": {"friendly_name": "Gate"}},
    }
    locks = {"entities": ["lock.front", "cover.garage", "binary_sensor.gate"]}
    assert doors_from(states, locks) == [State("Garage", "Open", attention=True)]
    states["cover.garage"]["state"] = "closed"
    assert doors_from(states, locks) == [State("Doors & locks", "All secure")]
    assert doors_from(states, None) == []


def test_room_tiles_become_lines_with_problems_first() -> None:
    states = {
        "light.a": {"state": "on"}, "light.b": {"state": "off"},
        "climate.hall": {"state": "heat", "attributes": {"current_temperature": 20.5}},
        "lock.back": {"state": "unlocked", "attributes": {"friendly_name": "Back door"}},
        "media_player.tv": {"state": "off"},
    }
    config = {
        "locks": {"entities": ["lock.back"]},
        "tiles": [
            {"kind": "light", "label": "Kitchen lights", "entity": "light.a",
             "entities": ["light.a", "light.b"]},
            {"kind": "climate", "label": "Heat", "entity": "climate.hall"},
            {"kind": "media", "label": "TV", "entity": "media_player.tv"},
            {"kind": "camera", "camera": "porch"},
        ],
    }
    assert states_from(states, config) == [
        State("Back door", "Unlocked", attention=True),
        State("Kitchen lights", "1 on"),
        State("Heat", "20.5°"),
    ]


# --- the display's notes, one a day ------------------------------------------

from datetime import date as _date  # noqa: E402

from homeframe.eink.face import note_of_the_day  # noqa: E402
from homeframe.eink.models import MAX_NOTE_LENGTH, MAX_NOTES, EinkDisplay  # noqa: E402


def test_one_note_a_day_in_turn_and_the_same_all_day() -> None:
    notes = ["one", "two", "three"]
    day = _date(2026, 11, 1)
    picked = [note_of_the_day(notes, None, _date.fromordinal(day.toordinal() + i))
              for i in range(6)]
    assert sorted(picked[:3]) == sorted(notes)  # each in turn
    assert picked[:3] == picked[3:]  # and round again
    assert note_of_the_day(notes, None, day) == note_of_the_day(list(notes), None, day)


def test_the_override_wins_and_no_notes_is_no_band() -> None:
    day = _date(2026, 11, 1)
    assert note_of_the_day(["one"], "  just today ", day) == "just today"
    assert note_of_the_day(["one"], "   ", day) == "one"
    assert note_of_the_day([], None, day) is None
    assert note_of_the_day(["  "], None, day) is None


def _display(**extra) -> EinkDisplay:
    return EinkDisplay(id="hall", name="Hall", protocol="esphome", model="reterminal_e1001",
                       width=800, height=480, **extra)


def test_notes_are_tidied_and_bounded() -> None:
    display = _display(notes=["  a   note ", "", "another"], note_override="  ")
    assert display.notes == ["a note", "another"]
    assert display.note_override is None
    assert _display().notes == [] and _display().note_override is None
    with pytest.raises(ValueError):
        _display(notes=["x"] * (MAX_NOTES + 1))
    with pytest.raises(ValueError):
        _display(notes=["x" * (MAX_NOTE_LENGTH + 1)])
    with pytest.raises(ValueError):
        _display(note_override="x" * (MAX_NOTE_LENGTH + 1))


class _Watcher:
    def __init__(self, current, upcoming) -> None:
        self._current, self._upcoming = current, upcoming

    def current(self):
        return self._current

    def upcoming(self):
        return self._upcoming


def test_a_displays_alerts_are_its_rooms_worst_first_then_the_ones_due() -> None:
    watcher = _Watcher(
        [
            {"rule_id": "doors_unlocked", "entity_id": "lock.front", "text": "Front unlocked",
             "severity": "warning"},
            {"rule_id": "house:washer", "entity_id": "", "text": "Washer done",
             "severity": "info", "rooms": ["laundry"]},
            {"rule_id": "house:leak", "entity_id": "", "text": "Leak under the sink",
             "severity": "critical", "rooms": ["Kitchen"]},
        ],
        [{"rule_id": "lock_jammed", "entity_id": "lock.back", "text": "Back jammed",
          "severity": "critical", "due_in": 40}],
    )
    got = alerts_for(SimpleNamespace(alert_watcher=watcher), "kitchen")
    assert [(a.title, a.severity, a.due_in) for a in got] == [
        ("Leak under the sink", "critical", None),
        ("Front unlocked", "warning", None),
        ("Back jammed", "critical", 40),
    ]
    assert got[0].key == "house:leak|" and got[1].key == "doors_unlocked|lock.front"


def test_official_weather_alerts_join_the_band_once_each() -> None:
    watcher = _Watcher(
        [
            {"rule_id": "house:weather-alert-abc", "entity_id": "", "kind": "weather",
             "name": "Winter Storm Warning", "text": "Winter Storm Warning — until noon",
             "severity": "warning"},
        ],
        [],
    )
    official = [
        {"id": "example-1", "event": "Tornado Warning", "severity": "extreme"},
        {"id": "example-2", "event": "Winter Storm Warning", "severity": "severe"},
        {"id": "example-3", "event": "Wind Advisory", "severity": "minor"},
    ]
    ctx = SimpleNamespace(alert_watcher=watcher,
                          local=SimpleNamespace(official_alerts=lambda: official))
    got = alerts_for(ctx, "kitchen")
    # The storm is on the attention card already: said once, in the card's words.
    assert [(a.key, a.title, a.severity) for a in got] == [
        ("weather|example-1", "Tornado Warning", "critical"),
        ("house:weather-alert-abc|", "Winter Storm Warning — until noon", "warning"),
        ("weather|example-3", "Wind Advisory", "info"),
    ]
    # No official alerts, or a read that fails: the band is as it was.
    ctx.local = SimpleNamespace(official_alerts=lambda: 1 / 0)
    assert [a.title for a in alerts_for(ctx, "kitchen")] == ["Winter Storm Warning — until noon"]


def test_an_alert_read_that_fails_is_no_alerts() -> None:
    class Broken:
        def current(self):
            raise RuntimeError("boom")

    assert alerts_for(SimpleNamespace(alert_watcher=Broken()), None) == []
    assert alerts_for(SimpleNamespace(), None) == []


def test_a_child_s_room_says_the_ok_to_wake_clock_and_others_do_not() -> None:
    """#136: the display in Robin's room says her clock while it has its say."""
    from homeframe.eink.data import okwake_for
    from homeframe.models.person import Person as Member
    from homeframe.models.person import PersonWake

    robin = Member(id="local_robin", entity_id="", kid=True,
                   wake=PersonWake(room_id="robin_room", weekday_time="07:00"))
    ctx = SimpleNamespace(people=SimpleNamespace(list=lambda: [robin]),
                          panels=SimpleNamespace(list=lambda: []))
    # Sunday 1 November 2026, 21:00: Monday's school-day time is next.
    night = okwake_for(ctx, "robin_room", datetime(2026, 11, 1, 21, 0), "en-US", True)
    assert night is not None and night.stage == "night"
    assert night.text == "Still sleep time · up at 7 am"
    morning = okwake_for(ctx, "robin_room", datetime(2026, 11, 2, 7, 5), "en-US", True)
    assert morning is not None and (morning.stage, morning.text) == ("ok", "OK to get up")
    assert okwake_for(ctx, "robin_room", datetime(2026, 11, 2, 12, 0), "en-US", True) is None
    assert okwake_for(ctx, "kitchen", datetime(2026, 11, 1, 21, 0), "en-US", True) is None
    assert okwake_for(ctx, None, datetime(2026, 11, 1, 21, 0), "en-US", True) is None


def test_the_rooms_ok_to_wake_changes_for_the_display_to_wake_for() -> None:
    from homeframe.eink.data import okwake_changes
    from homeframe.models.person import Person as Member
    from homeframe.models.person import PersonWake

    robin = Member(id="local_robin", entity_id="", kid=True,
                   wake=PersonWake(room_id="robin_room", weekday_time="07:00"))
    ctx = SimpleNamespace(people=SimpleNamespace(list=lambda: [robin]),
                          panels=SimpleNamespace(list=lambda: []))
    found = okwake_changes(ctx, "robin_room", datetime(2026, 11, 2, 5, 0))
    assert [stage for _, stage in found[:3]] == ["almost", "ok", None]
    assert found[1][0] == datetime(2026, 11, 2, 7, 0)
    assert okwake_changes(ctx, "kitchen", datetime(2026, 11, 2, 5, 0)) == []
    assert okwake_changes(ctx, None, datetime(2026, 11, 2, 5, 0)) == []


def test_trash_day_on_a_face_is_the_screens_line(monkeypatch) -> None:
    from homeframe.eink import data
    from homeframe.features import gates
    from homeframe.standalone.model import TrashDay

    monkeypatch.setattr(gates, "feature_on", lambda ctx, feature: True)
    day = TrashDay(weekday=4, recycling="every", holidays=["2026-12-25"])
    ctx = SimpleNamespace(local=SimpleNamespace(config=lambda: SimpleNamespace(trash=day)))
    assert data.trash_for(ctx, datetime(2026, 12, 25, 18, 0), "en-US") == (
        "Trash and recycling go out tomorrow, moved for a holiday")
    assert data.trash_for(ctx, datetime(2026, 12, 23, 18, 0), "en-US") is None
