"""The trip countdown (trips/): grouping, naming, wording and the provider.

The travel calendar here is shaped the way a real one is: one trip as a single
all-day event, the next only as its bookings (a stay and two flights).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from homeframe.ha.errors import HANotConnected
from homeframe.models.appearance import Appearance
from homeframe.trips import model
from homeframe.trips.service import TripService

LA = ZoneInfo("America/Los_Angeles")

VIETNAM = {"summary": "Vietnam", "start": "2026-11-05", "end": "2026-11-20"}
VEGAS = [
    {"summary": "Stay at Conrad Las Vegas at Resorts World", "start": "2027-04-09",
     "end": "2027-04-13"},
    {"summary": "Flight to Las Vegas (AS 636)", "start": "2027-04-09T20:50:00-07:00",
     "end": "2027-04-09T23:31:00-07:00"},
    {"summary": "Flight to Denver (AS 403)", "start": "2027-04-12T19:45:00-07:00",
     "end": "2027-04-12T22:32:00-07:00"},
]
CALENDAR = [VIETNAM, *VEGAS]


def trips(events, **kw) -> list[model.Trip]:
    return model.group(model.events_of(events, LA), **kw)


def said(events, today: date, horizon: int = 366, **kw) -> str | None:
    trip = model.next_trip(trips(events, **kw), today, horizon)
    return model.countdown(trip, today) if trip else None


# --- the household's own calendar ---------------------------------------------------


def test_the_calendar_is_two_trips_vietnam_then_las_vegas() -> None:
    found = trips(CALENDAR)
    assert [t.name for t in found] == ["Vietnam", "Las Vegas"]
    vietnam, vegas = found
    # The all-day end is exclusive: the 5th to the 19th, fifteen days.
    assert (vietnam.first_day, vietnam.last_day, vietnam.days) == (
        date(2026, 11, 5), date(2026, 11, 19), 15)
    assert (vegas.first_day, vegas.last_day, vegas.days) == (
        date(2027, 4, 9), date(2027, 4, 12), 4)
    assert len(vegas.pieces) == 3
    assert vegas.key == "2027-04-09"


@pytest.mark.parametrize(
    ("today", "line"),
    [
        (date(2026, 11, 1), "Vietnam in 4 days"),
        (date(2026, 11, 4), "Vietnam tomorrow"),
        (date(2026, 11, 5), "Vietnam today"),
        (date(2026, 11, 7), "Vietnam · day 3 of 15"),
        (date(2026, 11, 18), "Vietnam · day 14 of 15"),
        (date(2026, 11, 19), "Vietnam · last day"),
        (date(2026, 11, 20), "Las Vegas in 140 days"),
        (date(2027, 4, 8), "Las Vegas tomorrow"),
        (date(2027, 4, 10), "Las Vegas · day 2 of 4"),
        (date(2027, 4, 12), "Las Vegas · last day"),
        (date(2027, 4, 13), None),
    ],
)
def test_what_the_screens_say_day_by_day(today: date, line: str | None) -> None:
    assert said(CALENDAR, today) == line


def test_a_trip_beyond_the_horizon_is_not_counted_down_yet() -> None:
    # The default horizon: Las Vegas is 140 days off once Vietnam is over.
    assert said(CALENDAR, date(2026, 11, 20), horizon=120) is None
    assert said(CALENDAR, date(2026, 12, 10), horizon=120) == "Las Vegas in 120 days"


def test_a_rename_is_kept_under_the_first_day() -> None:
    renamed = trips(CALENDAR, names={"2027-04-09": "Vegas"})
    assert [(t.name, t.computed) for t in renamed] == [
        ("Vietnam", "Vietnam"), ("Vegas", "Las Vegas")]
    assert said(CALENDAR, date(2027, 4, 9), names={"2027-04-09": "Vegas"}) == "Vegas today"


def test_the_summary_carries_the_facts_behind_the_line() -> None:
    vietnam = trips(CALENDAR)[0]
    assert model.summary(vietnam, date(2026, 11, 1)) == {
        "text": "Vietnam in 4 days", "name": "Vietnam", "key": "2026-11-05",
        "first_day": "2026-11-05", "last_day": "2026-11-19", "days": 15,
        "phase": "before", "days_until": 4,
    }
    assert model.summary(vietnam, date(2026, 11, 7))["phase"] == "during"
    assert model.summary(vietnam, date(2026, 11, 20)) is None


# --- naming --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "dest"),
    [
        ("Flight to Las Vegas (AS 636)", "Las Vegas"),
        ("Flight to Denver (AS 403)", "Denver"),
        ("Flight from Denver to Las Vegas", "Las Vegas"),
        ("Flight AS 636 to Las Vegas", "Las Vegas"),
        ("Flight to Hanoi - VN 123", "Hanoi"),
        ("Flight to Paris, France", "Paris"),
        ("Train to Edinburgh", "Edinburgh"),
        ("Stay at the Ritz", None),
        ("Vietnam", None),
    ],
)
def test_where_a_journey_goes(title: str, dest: str | None) -> None:
    assert model.destination(title) == dest


@pytest.mark.parametrize(
    ("title", "place"),
    [
        ("Stay at Conrad Las Vegas at Resorts World", "Conrad Las Vegas at Resorts World"),
        ("Hotel stay at The Grand", "The Grand"),
        ("Hotel: Park Hyatt Tokyo", "Park Hyatt Tokyo"),
        ("Reservation at Casa Azul", "Casa Azul"),
        ("Check-in at Lakeside Lodge", "Lakeside Lodge"),
        ("Hotel Indigo", None),
        ("Vietnam", None),
    ],
)
def test_where_a_stay_is(title: str, place: str | None) -> None:
    assert model.stay_place(title) == place


def test_a_plain_all_day_trip_name_wins_over_its_bookings() -> None:
    events = [
        {"summary": "Flight to Hanoi (VN 1)", "start": "2026-11-05T10:00:00-08:00",
         "end": "2026-11-06T18:00:00+07:00"},
        VIETNAM,
        {"summary": "Hotel: Sofitel Legend Metropole", "start": "2026-11-06", "end": "2026-11-10"},
    ]
    assert [t.name for t in trips(events)] == ["Vietnam"]


def test_a_multi_day_booking_is_not_taken_for_the_trip_name() -> None:
    # The stay is all day over several days, but it is a booking: the flight names it.
    assert trips(VEGAS)[0].name == "Las Vegas"


def test_a_stay_names_a_trip_without_a_journey() -> None:
    events = [{"summary": "Stay at Cannon Beach Cottage", "start": "2027-06-01",
               "end": "2027-06-04"}]
    assert trips(events)[0].name == "Cannon Beach Cottage"


def test_the_first_title_names_anything_else() -> None:
    events = [{"summary": "Car rental pick-up", "start": "2027-06-01T09:00:00-07:00",
               "end": "2027-06-01T10:00:00-07:00"}]
    assert trips(events)[0].name == "Car rental pick-up"


def test_a_lone_flight_is_a_trip_named_for_where_it_goes() -> None:
    events = [{"summary": "Flight to Boston (B6 488)", "start": "2027-01-10T08:00:00-08:00",
               "end": "2027-01-10T16:30:00-05:00"}]
    trip = trips(events)[0]
    assert (trip.name, trip.days) == ("Boston", 1)
    assert said(events, date(2027, 1, 10)) == "Boston today"


def test_a_red_eye_runs_into_the_next_day() -> None:
    events = [{"summary": "Flight to New York (AS 20)", "start": "2027-01-10T22:30:00-08:00",
               "end": "2027-01-11T07:05:00-05:00"}]
    trip = trips(events)[0]
    assert (trip.first_day, trip.last_day, trip.days) == (date(2027, 1, 10), date(2027, 1, 11), 2)


def test_the_flight_home_never_names_a_trip() -> None:
    # A trip whose outbound flight is not on the calendar: home is learned from
    # the trips that end on a flight there, so its stay names it instead.
    lone_return = [
        {"summary": "Stay at Hotel Zetta", "start": "2027-08-01", "end": "2027-08-04"},
        {"summary": "Flight to Denver (AS 101)", "start": "2027-08-03T18:00:00-07:00",
         "end": "2027-08-03T20:00:00-07:00"},
    ]
    found = trips([*VEGAS, *lone_return])
    assert [t.name for t in found] == ["Las Vegas", "Hotel Zetta"]


# --- grouping --------------------------------------------------------------------------


def test_overlapping_trips_are_one_named_for_the_longest() -> None:
    events = [
        {"summary": "Japan", "start": "2027-03-01", "end": "2027-03-15"},
        {"summary": "Kyoto", "start": "2027-03-10", "end": "2027-03-13"},
    ]
    found = trips(events)
    assert len(found) == 1
    assert (found[0].name, found[0].days) == ("Japan", 14)


def test_a_one_day_gap_joins_and_a_longer_one_does_not() -> None:
    first = {"summary": "Stay at Inn A", "start": "2027-05-01", "end": "2027-05-03"}
    joined = {"summary": "Stay at Inn B", "start": "2027-05-04", "end": "2027-05-06"}
    apart = {"summary": "Stay at Inn C", "start": "2027-05-05", "end": "2027-05-07"}
    assert len(trips([first, joined])) == 1
    assert len(trips([first, apart])) == 2


def test_a_flight_in_another_zone_joins_the_trip_in_local_time() -> None:
    # Home on the 20th at 08:00 in Hanoi is the 19th in the afternoon at home:
    # inside the trip, which still ends on the 19th.
    events = [
        VIETNAM,
        {"summary": "Flight to Denver (VN 98)", "start": "2026-11-20T08:00:00+07:00",
         "end": "2026-11-20T10:00:00+07:00"},
    ]
    (trip,) = trips(events)
    assert trip.last_day == date(2026, 11, 19)
    assert trip.pieces[-1].start.tzinfo == LA
    assert trip.pieces[-1].start.hour == 17


def test_daylight_saving_neither_splits_a_trip_nor_miscounts_its_days() -> None:
    # The clocks went back on 2026-11-01: a 25-hour day inside the trip and
    # inside the one-day gap between its stays.
    events = [
        {"summary": "Stay at Inn A", "start": "2026-10-29", "end": "2026-11-01"},
        {"summary": "Stay at Inn B", "start": "2026-11-02", "end": "2026-11-04"},
    ]
    (trip,) = trips(events)
    assert (trip.first_day, trip.last_day, trip.days) == (
        date(2026, 10, 29), date(2026, 11, 3), 6)
    assert said(events, date(2026, 11, 2)) == "Inn A · day 5 of 6"
    assert trip.start.utcoffset() == timedelta(hours=-7)
    assert trip.end.utcoffset() == timedelta(hours=-8)


def test_unreadable_events_are_passed_over() -> None:
    events = [{"summary": "", "start": "2027-01-01", "end": "2027-01-02"},
              {"summary": "No start"}, {"summary": "Bad", "start": "soon"}, VIETNAM]
    assert [t.name for t in trips(events)] == ["Vietnam"]


def test_nothing_on_the_calendar_says_nothing() -> None:
    assert said([], date(2026, 11, 1)) is None


# --- the provider ------------------------------------------------------------------------


class _Appearance:
    def __init__(self, **kw) -> None:
        self.value = Appearance(**kw)

    def get(self) -> Appearance:
        return self.value


def _service(now: datetime, events=CALENDAR, **settings):
    reads: list[list[str]] = []
    failing = {"now": False}

    async def fetch(calendars, start, end):
        reads.append(list(calendars))
        if failing["now"]:
            raise HANotConnected("not connected: http://ha.lan:8123 refused")
        return [{**e, "calendar": "calendar.travel"} for e in events]

    ctx = SimpleNamespace(appearance=_Appearance(**settings))
    clock = {"now": now}
    service = TripService(ctx, fetch=fetch, now=lambda: clock["now"], zone=LA)
    return SimpleNamespace(service=service, ctx=ctx, reads=reads, failing=failing, clock=clock)


NOV_1 = datetime(2026, 11, 1, 9, 0, tzinfo=LA)


async def test_no_calendars_is_no_countdown_and_no_read() -> None:
    world = _service(NOV_1)
    assert await world.service.next() is None
    assert world.reads == []


async def test_the_provider_reads_once_and_answers_from_its_read() -> None:
    world = _service(NOV_1, trip_calendars=["calendar.travel"])
    assert (await world.service.next())["text"] == "Vietnam in 4 days"
    assert (await world.service.next())["text"] == "Vietnam in 4 days"
    assert world.reads == [["calendar.travel"]]
    world.clock["now"] = datetime(2026, 11, 7, 9, 0, tzinfo=LA)
    assert world.service.current()["text"] == "Vietnam · day 3 of 15"


async def test_a_rename_and_a_calendar_taken_off_show_without_a_read() -> None:
    world = _service(datetime(2027, 4, 1, 9, 0, tzinfo=LA), trip_calendars=["calendar.travel"])
    assert [t.name for t in world.service.upcoming()] == []
    await world.service.refresh()
    assert [t.computed for t in world.service.upcoming()] == ["Las Vegas"]
    world.ctx.appearance.value.trip_names = {"2027-04-09": "Vegas"}
    assert world.service.current()["text"] == "Vegas in 8 days"
    world.ctx.appearance.value.trip_calendars = []
    assert world.service.current() is None


async def test_a_failed_read_keeps_the_last_good_one() -> None:
    world = _service(NOV_1, trip_calendars=["calendar.travel"])
    await world.service.refresh()
    world.failing["now"] = True
    await world.service.refresh()
    # A sentence for the admin, never the exception's own text.
    assert world.service.error == "Home Assistant is not connected"
    assert world.service.current()["text"] == "Vietnam in 4 days"


def test_an_unread_reason_is_a_sentence_never_the_exception_text() -> None:
    from homeframe.trips.service import _why_unread

    why = _why_unread(OSError("[Errno 111] connect to 10.0.0.5:8123 refused"))
    assert why == "The trip calendars could not be read"
    assert _why_unread(TimeoutError()) == "Home Assistant took too long to answer"


async def test_the_screens_are_told_when_the_line_changes() -> None:
    world = _service(NOV_1, trip_calendars=["calendar.travel"])
    told: list[str] = []

    async def listener() -> None:
        told.append(world.service.current()["text"])

    world.service.on_change(listener)
    await world.service.start()
    try:
        for _ in range(50):
            if told:
                break
            await asyncio.sleep(0.01)
        assert told == ["Vietnam in 4 days"]
        # A rename reaches the loop from the admin's thread and is said again.
        world.ctx.appearance.value.trip_names = {"2026-11-05": "Viet Nam"}
        await asyncio.to_thread(world.service.invalidate)
        for _ in range(50):
            if len(told) > 1:
                break
            await asyncio.sleep(0.01)
        assert told == ["Vietnam in 4 days", "Viet Nam in 4 days"]
    finally:
        await world.service.stop()


def test_the_settings_are_checked() -> None:
    a = Appearance(trip_calendars=[" calendar.travel ", "calendar.travel"],
                   trip_names={"2027-04-09": " Vegas ", "2026-11-05": "  "})
    assert a.trip_calendars == ["calendar.travel"]
    assert a.trip_names == {"2027-04-09": "Vegas"}
    assert a.trip_horizon_days == 120
    with pytest.raises(ValueError):
        Appearance(trip_calendars=["sensor.travel"])
    with pytest.raises(ValueError):
        Appearance(trip_horizon_days=2)
    with pytest.raises(ValueError):
        Appearance(trip_names={"April": "Vegas"})
