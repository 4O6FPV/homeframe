"""CalDAV accounts: finding the calendars, and writing events and tasks
(standalone/caldav.py), against the in-memory server (tests/doubles/fake_caldav.py)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from homeframe.ha.errors import HACommandError
from homeframe.standalone import caldav, ics
from homeframe.standalone.hub import LocalSources
from homeframe.standalone.model import CalendarSource, DavAccount
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore
from tests.doubles.fake_caldav import FakeCalDAV

NY = ZoneInfo("America/New_York")
PUBLIC = "93.184.216.34"
START, END = datetime(2026, 12, 1, tzinfo=NY), datetime(2026, 12, 15, tzinfo=NY)

SWIM = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Example//EN
BEGIN:VEVENT
UID:swim-1
DTSTART;TZID=America/New_York:20261201T173000
DTEND;TZID=America/New_York:20261201T183000
RRULE:FREQ=WEEKLY;BYDAY=TU,TH
SUMMARY:Swim lessons
END:VEVENT
END:VCALENDAR
"""

DENTIST = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:dentist-1
DTSTART:20261203T150000Z
DTEND:20261203T160000Z
SUMMARY:Dentist
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture(autouse=True)
def resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return [PUBLIC]

    monkeypatch.setattr(ics, "_resolve", resolve)


@pytest.fixture
def server() -> FakeCalDAV:
    fake = FakeCalDAV()
    fake.add_calendar("family", name="Family", colour="#E8796B")
    fake.add_calendar("holidays", name="Holidays", writable=False)
    fake.add_calendar("chores", name="Chores", components=("VTODO",))
    fake.put("family", "swim-1.ics", SWIM)
    fake.put("family", "dentist-1.ics", DENTIST)
    return fake


def _me(server: FakeCalDAV) -> tuple[str, str]:
    return server.username, server.password


async def _events(server: FakeCalDAV, slug: str = "family") -> list[dict[str, Any]]:
    chunks = await ics.fetch_caldav(
        server.url(slug), *_me(server), START, END, transport=server.transport
    )
    out: list[dict[str, Any]] = []
    for chunk in chunks:
        out.extend(ics.parse_calendar(chunk, START, END, NY, repeats=True))
    return sorted(out, key=lambda e: e["start"])


# --- finding an account's calendars ------------------------------------------------


async def test_an_account_gives_its_calendars_and_task_lists(server: FakeCalDAV) -> None:
    found = await caldav.discover(
        f"https://{server.host}/", *_me(server), transport=server.transport
    )
    by_name = {c.name: c for c in found}
    assert sorted(by_name) == ["Chores", "Family", "Holidays"]
    family = by_name["Family"]
    assert (family.url, family.colour) == (server.url("family"), "#e8796b")
    assert (family.events, family.tasks, family.writable) == (True, False, True)
    assert by_name["Holidays"].writable is False
    assert (by_name["Chores"].events, by_name["Chores"].tasks) == (False, True)
    # The principal, then its home, then the home's collections.
    assert server.methods() == ["PROPFIND", "PROPFIND", "PROPFIND"]


async def test_a_bare_host_is_found_through_well_known() -> None:
    server = FakeCalDAV(well_known_only=True)
    server.add_calendar("family")
    found = await caldav.discover(
        f"https://{server.host}", *_me(server), transport=server.transport
    )
    assert [c.name for c in found] == ["Family"]


async def test_a_calendars_own_address_answers_with_that_calendar(server: FakeCalDAV) -> None:
    found = await caldav.discover(server.url("family"), *_me(server), transport=server.transport)
    assert [c.name for c in found] == ["Family"]


async def test_a_wrong_app_password_is_said(server: FakeCalDAV) -> None:
    with pytest.raises(ics.FeedError) as caught:
        await caldav.discover(
            f"https://{server.host}/", server.username, "wrong", transport=server.transport
        )
    assert caught.value.code == "denied"


async def test_icloud_keeps_calendars_on_another_icloud_host() -> None:
    server = FakeCalDAV(host="caldav.icloud.com", home_host="p42-caldav.icloud.com")
    server.add_calendar("home", name="Home")
    found = await caldav.discover(caldav.ICLOUD, *_me(server), transport=server.transport)
    assert found[0].url == "https://p42-caldav.icloud.com/dav/calendars/sam/home/"


async def test_the_app_password_never_follows_an_answer_to_another_host() -> None:
    server = FakeCalDAV(home_host="elsewhere.example.test")
    server.add_calendar("family")
    with pytest.raises(ics.FeedError) as caught:
        await caldav.discover(
            f"https://{server.host}/", *_me(server), transport=server.transport
        )
    assert caught.value.code == "redirected"
    assert all(r.headers["host"] == server.host for r in server.seen)


def test_where_discovery_starts() -> None:
    assert caldav.server_url("icloud", "") == "https://caldav.icloud.com/"
    assert (
        caldav.server_url("nextcloud", "https://cloud.example.test")
        == "https://cloud.example.test/remote.php/dav/"
    )
    assert (
        caldav.server_url("nextcloud", "https://example.test/nextcloud/")
        == "https://example.test/nextcloud/remote.php/dav/"
    )
    kept = "https://cloud.example.test/remote.php/dav/calendars/sam/"
    assert caldav.server_url("nextcloud", kept) == kept
    assert caldav.server_url("caldav", "https://dav.example.test/x/") == (
        "https://dav.example.test/x/"
    )


# --- reading which occurrence an event is ------------------------------------------


async def test_a_writable_calendars_events_say_which_occurrence_they_are(
    server: FakeCalDAV,
) -> None:
    events = await _events(server)
    swims = [e for e in events if e["summary"] == "Swim lessons"]
    assert [e["start"][:10] for e in swims] == [
        "2026-12-01", "2026-12-03", "2026-12-08", "2026-12-10"]
    assert swims[0]["recurrence_id"] == "20261201T223000Z"
    assert swims[0]["rrule"] == "FREQ=WEEKLY;BYDAY=TU,TH"
    dentist = next(e for e in events if e["summary"] == "Dentist")
    assert "recurrence_id" not in dentist and "rrule" not in dentist
    # Every other reader says how it repeats (the screens, #129) with the same
    # rule, but never which occurrence: only a writable calendar is written to.
    plain = ics.parse_calendar(SWIM, START, END, NY)
    assert all("recurrence_id" not in e for e in plain)
    assert {e.get("rrule") for e in plain if e["summary"] == "Swim lessons"} == {
        "FREQ=WEEKLY;BYDAY=TU,TH"}


# --- writing -----------------------------------------------------------------------


def _fields(day: int, hour: int, summary: str, **more: str) -> caldav.EventFields:
    start = datetime(2026, 12, day, hour, tzinfo=NY)
    return caldav.EventFields(summary, start, start + timedelta(hours=1), **more)


async def test_a_new_event_lands_in_the_calendar(server: FakeCalDAV) -> None:
    uid = await caldav.create_event(
        server.url("family"), *_me(server),
        _fields(5, 9, "Vet", location="Main St"), transport=server.transport,
    )
    put = server.seen[-1]
    assert (put.method, put.headers["if-none-match"]) == ("PUT", "*")
    assert put.url.path.endswith(f"/family/{uid}.ics")
    vet = next(e for e in await _events(server) if e["summary"] == "Vet")
    assert (vet["start"], vet["location"], vet["uid"]) == (
        "2026-12-05T14:00:00+00:00", "Main St", uid)


async def test_an_all_day_event_is_written_as_dates(server: FakeCalDAV) -> None:
    await caldav.create_event(
        server.url("family"), *_me(server),
        caldav.EventFields("Trip", date(2026, 12, 6), date(2026, 12, 8)),
        transport=server.transport,
    )
    trip = next(e for e in await _events(server) if e["summary"] == "Trip")
    assert (trip["start"], trip["end"]) == ("2026-12-06", "2026-12-08")


async def test_an_event_is_changed_only_if_nobody_else_changed_it(server: FakeCalDAV) -> None:
    await caldav.change_event(
        server.url("family"), *_me(server), "dentist-1", None,
        _fields(3, 11, "Dentist (moved)"), zone=NY, transport=server.transport,
    )
    assert server.seen[-1].headers["if-match"]
    moved = next(e for e in await _events(server) if e["uid"] == "dentist-1")
    assert (moved["summary"], moved["start"]) == ("Dentist (moved)", "2026-12-03T16:00:00+00:00")

    # A phone changes it between Homeframe's read and its write: nothing is overwritten.
    real = server._put

    def racing(collection: Any, name: str, request: Any) -> Any:
        server.put("family", "dentist-1.ics", DENTIST)
        return real(collection, name, request)

    server._put = racing  # type: ignore[method-assign]
    with pytest.raises(ics.FeedError) as caught:
        await caldav.change_event(
            server.url("family"), *_me(server), "dentist-1", None,
            _fields(3, 12, "Mine wins?"), zone=NY, transport=server.transport,
        )
    assert caught.value.code == "conflict"
    assert "Mine wins?" not in "".join(server.texts("family"))


async def test_one_occurrence_of_a_repeating_event_is_changed_not_the_series(
    server: FakeCalDAV,
) -> None:
    await caldav.change_event(
        server.url("family"), *_me(server), "swim-1", "20261203T223000Z",
        _fields(3, 18, "Swim gala"), zone=NY, transport=server.transport,
    )
    kept = next(t for t in server.texts("family") if "swim-1" in t)
    assert "RRULE:FREQ=WEEKLY;BYDAY=TU,TH" in kept
    assert "RECURRENCE-ID;TZID=America/New_York:20261203T173000" in kept
    swims = [e for e in await _events(server) if e["uid"] == "swim-1"]
    assert [(e["summary"], e["start"][:16]) for e in swims] == [
        ("Swim lessons", "2026-12-01T17:30"),
        ("Swim gala", "2026-12-03T23:00"),
        ("Swim lessons", "2026-12-08T17:30"),
        ("Swim lessons", "2026-12-10T17:30"),
    ]
    # The changed occurrence still answers to the day it was moved from.
    assert swims[1]["recurrence_id"] == "20261203T223000Z"
    # And still says how its series repeats, as the series' own rule.
    assert {e["rrule"] for e in swims} == {"FREQ=WEEKLY;BYDAY=TU,TH"}
    # Changed again: the same override, not a second one.
    await caldav.change_event(
        server.url("family"), *_me(server), "swim-1", "20261203T223000Z",
        _fields(3, 19, "Swim gala (late)"), zone=NY, transport=server.transport,
    )
    kept = next(t for t in server.texts("family") if "swim-1" in t)
    assert kept.count("RECURRENCE-ID") == 1 and "Swim gala (late)" in kept


async def test_one_occurrence_is_deleted_and_then_the_whole_event(server: FakeCalDAV) -> None:
    await caldav.change_event(
        server.url("family"), *_me(server), "swim-1", "20261208T223000Z",
        _fields(8, 18, "Moved swim"), zone=NY, transport=server.transport,
    )
    await caldav.delete_event(
        server.url("family"), *_me(server), "swim-1", "20261208T223000Z",
        zone=NY, transport=server.transport,
    )
    kept = next(t for t in server.texts("family") if "swim-1" in t)
    assert "EXDATE;TZID=America/New_York:20261208T173000" in kept
    assert "Moved swim" not in kept and "RRULE" in kept
    swims = [e["start"][:10] for e in await _events(server) if e["uid"] == "swim-1"]
    assert swims == ["2026-12-01", "2026-12-03", "2026-12-10"]

    await caldav.delete_event(
        server.url("family"), *_me(server), "dentist-1", None,
        zone=NY, transport=server.transport,
    )
    assert server.seen[-1].method == "DELETE"
    assert not any("dentist-1" in t for t in server.texts("family"))
    with pytest.raises(ics.FeedError) as caught:
        await caldav.delete_event(
            server.url("family"), *_me(server), "dentist-1", None,
            zone=NY, transport=server.transport,
        )
    assert caught.value.code == "not_found"


async def test_a_calendar_the_account_may_not_write_says_so(server: FakeCalDAV) -> None:
    with pytest.raises(ics.FeedError) as caught:
        await caldav.create_event(
            server.url("holidays"), *_me(server), _fields(5, 9, "Nope"),
            transport=server.transport,
        )
    assert caught.value.code == "read_only"


def test_an_event_as_the_calendar_sheet_sends_it() -> None:
    timed = caldav.fields_from({
        "summary": " Vet ", "start_date_time": "2026-12-05T09:00:00-05:00",
        "end_date_time": "2026-12-05T10:00:00-05:00",
    })
    assert not timed.all_day and timed.start.utcoffset() == timedelta(hours=-5)
    whole = caldav.fields_from(
        {"summary": "Trip", "dtstart": "2026-12-06", "dtend": "2026-12-08"})
    assert whole.all_day and whole.end == date(2026, 12, 8)
    for bad in (
        {"summary": "x", "dtstart": "2026-12-06", "dtend": "2026-12-06"},
        {"summary": "x", "dtstart": "2026-12-06T09:00:00", "dtend": "2026-12-06T10:00:00"},
        {"summary": "x", "dtstart": "2026-12-06", "dtend": "2026-12-06T10:00:00+00:00"},
        {"summary": "x"},
    ):
        with pytest.raises(ValueError):
            caldav.fields_from(bad)


# --- tasks -----------------------------------------------------------------------


async def test_tasks_are_added_ticked_renamed_and_removed(server: FakeCalDAV) -> None:
    where = (server.url("chores"), *_me(server))
    uid = await caldav.add_todo(*where, "Take out the trash", transport=server.transport)
    await caldav.add_todo(*where, "Water the plants", transport=server.transport)
    await caldav.change_todo(*where, uid, done=True, transport=server.transport)
    await caldav.change_todo(*where, uid, summary="Trash and recycling",
                             transport=server.transport)
    todos = {t.summary: t for t in await caldav.fetch_todos(*where, transport=server.transport)}
    assert todos["Trash and recycling"].done and not todos["Water the plants"].done
    await caldav.change_todo(*where, uid, done=False, transport=server.transport)
    await caldav.delete_todo(*where, todos["Water the plants"].uid, transport=server.transport)
    left = await caldav.fetch_todos(*where, transport=server.transport)
    assert [(t.summary, t.done) for t in left] == [("Trash and recycling", False)]
    # Gone already is not an error: the list just reads again.
    await caldav.delete_todo(*where, "never-there", transport=server.transport)


# --- the calendar as an entity the screens can write to -------------------------------


class NoHA:
    is_configured = False

    async def _send_remote(self, command_type: str, **payload: Any) -> Any:
        raise AssertionError("nothing goes to Home Assistant")


@pytest.fixture
def sources(tmp_path: Path, server: FakeCalDAV) -> LocalSources:
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )
    local = LocalSources(store, transport=server.transport)
    store.set_dav_password("icloud_dav", server.password)

    def setup(config: Any) -> None:
        config.dav_accounts.append(DavAccount(
            id="icloud_dav", provider="icloud", label=server.username,
            server=f"https://{server.host}/", username=server.username))
        config.calendars.append(CalendarSource(
            id="family", name="Family", kind="caldav", account="icloud_dav", writable=True))
        config.calendars.append(CalendarSource(
            id="holidays", name="Holidays", kind="caldav", account="icloud_dav"))

    store.update(setup)
    store.set_calendar_url("family", server.url("family"))
    store.set_calendar_url("holidays", server.url("holidays"))
    local.rebuild_states()
    return local


def _window() -> dict[str, str]:
    return {"start_date_time": START.isoformat(), "end_date_time": END.isoformat()}


async def _listed(local: LocalSources, entity_id: str = "calendar.homeframe_family") -> list:
    answer = await local.handle(NoHA(), "call_service", {
        "domain": "calendar", "service": "get_events",
        "target": {"entity_id": [entity_id]}, "service_data": _window()})
    return answer["response"][entity_id]["events"]


async def test_the_screens_add_change_and_delete_on_a_writable_calendar(
    sources: LocalSources, server: FakeCalDAV
) -> None:
    family = sources.get("calendar.homeframe_family")
    holidays = sources.get("calendar.homeframe_holidays")
    assert family["attributes"]["supported_features"] == 7
    assert holidays["attributes"]["supported_features"] == 0

    assert len(await _listed(sources)) == 5
    await sources.handle(NoHA(), "call_service", {
        "domain": "calendar", "service": "create_event",
        "target": {"entity_id": "calendar.homeframe_family"},
        "service_data": {"summary": "Vet", "start_date_time": "2026-12-05T09:00:00-05:00",
                         "end_date_time": "2026-12-05T10:00:00-05:00"}})
    # Shown at once: the calendar is read again after a write, not at its interval.
    listed = await _listed(sources)
    vet = next(e for e in listed if e["summary"] == "Vet")

    assert await sources.handle(NoHA(), "calendar/event/update", {
        "entity_id": "calendar.homeframe_family", "uid": vet["uid"],
        "event": {"summary": "Vet (cat)", "dtstart": "2026-12-05T10:00:00-05:00",
                  "dtend": "2026-12-05T11:00:00-05:00", "description": "", "location": ""},
    }) is None
    swim = next(e for e in listed if e["summary"] == "Swim lessons")
    await sources.handle(NoHA(), "calendar/event/delete", {
        "entity_id": "calendar.homeframe_family", "uid": swim["uid"],
        "recurrence_id": swim["recurrence_id"]})
    after = await _listed(sources)
    assert [e["summary"] for e in after].count("Swim lessons") == 3
    assert any(e["summary"] == "Vet (cat)" for e in after)
    # The account's app password read and wrote it; none is kept on the calendar.
    assert sources.store.calendar_password("family") == ""


async def test_a_read_only_calendar_refuses_and_says_why(
    sources: LocalSources, server: FakeCalDAV
) -> None:
    with pytest.raises(HACommandError) as caught:
        await sources.handle(NoHA(), "call_service", {
            "domain": "calendar", "service": "create_event",
            "target": {"entity_id": "calendar.homeframe_holidays"},
            "service_data": {"summary": "x", "start_date": "2026-12-05",
                             "end_date": "2026-12-06"}})
    assert caught.value.code == "not_supported"
    with pytest.raises(HACommandError) as caught:
        await sources.handle(NoHA(), "calendar/event/update", {
            "entity_id": "calendar.homeframe_family", "uid": "dentist-1",
            "event": {"summary": "x", "dtstart": "2026-12-05", "dtend": "2026-12-05"}})
    assert caught.value.code == "invalid_request"
    assert "PUT" not in server.methods()


async def test_home_assistants_own_calendars_still_go_to_home_assistant(
    sources: LocalSources,
) -> None:
    from homeframe.ha.local import NOT_LOCAL

    class WithHA(NoHA):
        is_configured = True

    answer = await sources.handle(WithHA(), "calendar/event/delete", {
        "entity_id": "calendar.family_google", "uid": "x"})
    assert answer is NOT_LOCAL
