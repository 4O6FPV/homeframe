"""Writing to Google and Microsoft calendars (#239): standalone/accounts.py and
standalone/calendar_writes.py. No network.

The answers are in the shape the providers document (Calendar API v3
events.insert / patch / delete and instances; Graph's event create, update
and delete); nothing was recorded from a real account.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import httpx
import pytest

from homeframe.ha.errors import HACommandError
from homeframe.standalone import accounts, calendar_writes, ics
from homeframe.standalone.hub import WRITE_FEATURES, LocalSources
from homeframe.standalone.model import CalendarAccount, CalendarSource
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore

NY = ZoneInfo("America/New_York")
PUBLIC = "93.184.215.14"
HOSTS = {
    "oauth2.googleapis.com": [PUBLIC],
    "www.googleapis.com": [PUBLIC],
    "login.microsoftonline.com": [PUBLIC],
    "graph.microsoft.com": [PUBLIC],
}
CLIENT = "123-abc.apps.googleusercontent.com"
FAMILY = "family0example@group.calendar.google.com"


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        if host not in HOSTS:
            raise OSError("no such name")
        return list(HOSTS[host])

    monkeypatch.setattr(ics, "_resolve", resolve)


class Answers:
    """Each request to the first route whose needle is in "METHOD host/path?query"."""

    def __init__(self, routes: list[tuple[str, Any]]) -> None:
        self.routes = routes
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        target = (f"{request.method} {request.headers['host']}{request.url.raw_path.decode()}")
        for needle, answer in self.routes:
            if needle in target:
                if callable(answer):
                    return answer(request)
                return answer if isinstance(answer, httpx.Response) else httpx.Response(
                    200, json=answer)
        return httpx.Response(404, json={"error": {"code": "notFound"}})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def sent(self, method: str) -> list[httpx.Request]:
        return [r for r in self.seen if r.method == method]


def _form(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


# --- the wider permission only when asked for ----------------------------------------------


async def test_changes_widen_the_scope_only_when_asked() -> None:
    answers = Answers([("/device/code", {"device_code": "d", "user_code": "U",
                                         "verification_url": "https://www.google.com/device"}),
                       ("/devicecode", {"device_code": "d", "user_code": "U",
                                        "verification_uri": "https://microsoft.com/devicelogin"}),
                       ("/token", {"access_token": "a", "expires_in": 3600})])
    await accounts.start_device("google", CLIENT, transport=answers.transport)
    await accounts.start_device("google", CLIENT, writes=True, transport=answers.transport)
    await accounts.start_device("microsoft", CLIENT, writes=True, tasks=True,
                                transport=answers.transport)
    read, wide, ms = (_form(r)["scope"] for r in answers.seen)
    assert read == "https://www.googleapis.com/auth/calendar.readonly"
    assert wide.split() == ["https://www.googleapis.com/auth/calendar.readonly",
                            "https://www.googleapis.com/auth/calendar.events"]
    assert "Calendars.ReadWrite" in ms and "Calendars.Read " not in ms + " "
    assert "Tasks.ReadWrite" in ms and "offline_access" in ms
    link, _, _ = accounts.paste_start(CLIENT, writes=True)
    assert "calendar.events" in parse_qs(link.split("?", 1)[1])["scope"][0]
    assert "calendar.events" not in parse_qs(accounts.paste_start(CLIENT)[0].split("?", 1)[1])[
        "scope"][0]
    # Microsoft's renewal asks for the same permissions again.
    await accounts.refresh("microsoft", CLIENT, "rt", writes=True, transport=answers.transport)
    assert "Calendars.ReadWrite" in _form(answers.seen[-1])["scope"]


async def test_the_calendar_list_says_which_the_account_may_change() -> None:
    answers = Answers([
        ("/users/me/calendarList", {"items": [
            {"id": "me@example.com", "summary": "me", "accessRole": "owner", "primary": True},
            {"id": "holidays", "summary": "Holidays", "accessRole": "reader"},
        ]}),
        ("/me/calendars", {"value": [{"id": "A", "name": "Calendar", "canEdit": True},
                                     {"id": "B", "name": "Shared", "canEdit": False}]}),
    ])
    google = await accounts.list_calendars("google", "tok", transport=answers.transport)
    graph = await accounts.list_calendars("microsoft", "tok", transport=answers.transport)
    assert [c["writable"] for c in google] == [True, False]
    assert [c["writable"] for c in graph] == [True, False]


# --- the ids a change names ----------------------------------------------------------------


def test_a_writable_read_names_events_by_the_providers_ids() -> None:
    instance = {"id": "swim_20261203T223000Z", "recurringEventId": "swim",
                "iCalUID": "swim@google.com", "summary": "Swim",
                "start": {"dateTime": "2026-12-03T17:30:00-05:00"},
                "end": {"dateTime": "2026-12-03T18:30:00-05:00"}}
    plain = accounts.google_event(instance, NY)
    assert plain["uid"] == "swim@google.com" and "recurrence_id" not in plain
    named = accounts.google_event(instance, NY, ids=True)
    assert (named["uid"], named["recurrence_id"]) == ("swim", "swim_20261203T223000Z")
    single = accounts.google_event({**instance, "id": "dentist", "recurringEventId": None},
                                   NY, ids=True)
    assert single["uid"] == "dentist" and "recurrence_id" not in single
    occurrence = {"id": "occ1", "seriesMasterId": "master", "type": "occurrence",
                  "subject": "Soccer", "start": {"dateTime": "2026-12-04T23:00:00.0000000"},
                  "end": {"dateTime": "2026-12-05T00:00:00.0000000"}}
    named = accounts.graph_event(occurrence, NY, ids=True)
    assert (named["uid"], named["recurrence_id"]) == ("master", "occ1")
    assert accounts.graph_event({**occurrence, "type": "singleInstance"}, NY, ids=True)[
        "uid"] == "occ1"


# --- the writes themselves -----------------------------------------------------------------


async def test_google_create_carries_its_own_key_and_a_lost_answer_is_not_made_twice() -> None:
    answers = Answers([("POST www.googleapis.com", httpx.Response(200, json={"id": "k1"}))])
    fields = accounts.EventWrite("Swim", datetime(2026, 12, 3, 17, 30, tzinfo=NY),
                                 datetime(2026, 12, 3, 18, 30, tzinfo=NY), location="Pool")
    made = await accounts.create_event("google", "tok", FAMILY, fields, NY, key="k1",
                                       transport=answers.transport)
    assert made == "k1"
    sent = answers.seen[0]
    assert sent.url.raw_path.decode().endswith(
        "/calendars/family0example%40group.calendar.google.com/events")
    body = json.loads(sent.content)
    assert body["id"] == "k1" and body["location"] == "Pool"
    assert body["start"] == {"dateTime": "2026-12-03T17:30:00-05:00"}
    assert sent.headers["authorization"] == "Bearer tok"
    # Sent again after a lost answer: Google says it has that id already.
    again = Answers([("POST", httpx.Response(409, json={"error": {"code": 409}}))])
    assert await accounts.create_event("google", "tok", FAMILY, fields, NY, key="k1",
                                       transport=again.transport) == "k1"


async def test_google_takes_a_repeat_with_the_house_zone() -> None:
    answers = Answers([("POST", {"id": "k2"})])
    fields = accounts.EventWrite("Piano", datetime(2026, 12, 7, 16, tzinfo=NY),
                                 datetime(2026, 12, 7, 17, tzinfo=NY), rrule="FREQ=WEEKLY")
    await accounts.create_event("google", "tok", FAMILY, fields, NY, key="k2",
                                transport=answers.transport)
    body = json.loads(answers.seen[0].content)
    assert body["recurrence"] == ["RRULE:FREQ=WEEKLY"]
    assert body["start"]["timeZone"] == "America/New_York"


async def test_graph_create_is_utc_or_all_day_and_refuses_a_new_repeat() -> None:
    answers = Answers([("POST graph.microsoft.com", httpx.Response(201, json={"id": "AAk="}))])
    timed = accounts.EventWrite("Meeting", datetime(2026, 12, 3, 11, tzinfo=NY),
                                datetime(2026, 12, 3, 11, 30, tzinfo=NY), description="Room 12")
    assert await accounts.create_event("microsoft", "tok", "AAMk=", timed, NY, key="k3",
                                       transport=answers.transport) == "AAk="
    body = json.loads(answers.seen[0].content)
    assert body["transactionId"] == "k3" and body["isAllDay"] is False
    assert body["start"] == {"dateTime": "2026-12-03T16:00:00", "timeZone": "UTC"}
    assert body["body"] == {"contentType": "text", "content": "Room 12"}
    allday = accounts.EventWrite("Break", date(2026, 12, 21), date(2026, 12, 23))
    await accounts.create_event("microsoft", "tok", "AAMk=", allday, NY, key="k4",
                                transport=answers.transport)
    body = json.loads(answers.seen[1].content)
    assert body["isAllDay"] is True
    assert body["end"] == {"dateTime": "2026-12-23T00:00:00", "timeZone": "America/New_York"}
    with pytest.raises(accounts.AccountError) as caught:
        await accounts.create_event(
            "microsoft", "tok", "AAMk=",
            accounts.EventWrite("x", date(2026, 12, 1), date(2026, 12, 2), rrule="FREQ=DAILY"),
            NY, key="k5", transport=answers.transport)
    assert caught.value.code == "not_supported" and "Outlook" in str(caught.value)
    assert len(answers.seen) == 2


async def test_one_occurrence_is_changed_alone_and_following_ones_are_refused() -> None:
    answers = Answers([("PATCH", {"id": "swim_1"}), ("DELETE", httpx.Response(204))])
    fields = accounts.EventWrite("Swim (late)", datetime(2026, 12, 3, 18, tzinfo=NY),
                                 datetime(2026, 12, 3, 19, tzinfo=NY))
    await accounts.change_event("google", "tok", FAMILY, "swim", "swim_1", fields, NY,
                                transport=answers.transport)
    assert answers.seen[0].url.raw_path.decode().endswith("/events/swim_1")
    for call in (
        accounts.change_event("google", "tok", FAMILY, "swim", "swim_1", fields, NY,
                              recurrence_range="THISANDFUTURE", transport=answers.transport),
        accounts.delete_event("microsoft", "tok", "AAMk=", "master", "occ1",
                              recurrence_range="THISANDFUTURE", transport=answers.transport),
    ):
        with pytest.raises(accounts.AccountError) as caught:
            await call
        assert caught.value.code == "not_supported"
    assert len(answers.seen) == 1
    # The whole series: its own id. Already gone is not an error.
    await accounts.delete_event("microsoft", "tok", "AAMk=", "master", None,
                                transport=answers.transport)
    assert answers.seen[1].url.raw_path.decode() == "/v1.0/me/calendars/AAMk%3D/events/master"
    gone = Answers([("DELETE", httpx.Response(410))])
    await accounts.delete_event("google", "tok", FAMILY, "swim", None, transport=gone.transport)


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "signed_out"), (403, "read_only"), (404, "not_found"), (429, "unreachable"),
     (503, "unreachable"), (400, "refused")],
)
async def test_a_refused_change_says_why(status: int, code: str) -> None:
    answers = Answers([("PATCH", httpx.Response(status, json={"error": {"code": "x"}}))])
    fields = accounts.EventWrite("x", date(2026, 12, 1), date(2026, 12, 2))
    with pytest.raises(accounts.AccountError) as caught:
        await accounts.change_event("microsoft", "tok", "AAMk=", "e1", None, fields, NY,
                                    transport=answers.transport)
    assert caught.value.code == code


# --- the hub: the same door as CalDAV, and changes that wait ---------------------------------


def _hub(tmp_path: Path, answers: Answers, *, writes: bool = True,
         writable: bool = True, clock: list[float] | None = None) -> LocalSources:
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )

    def setup(config) -> None:  # noqa: ANN001
        config.accounts.append(CalendarAccount(
            id="google_account", provider="google", label="someone@example.com",
            client_id=CLIENT, writes=writes))
        config.calendars.append(CalendarSource(
            id="family", name="Family", kind="google", account="google_account",
            remote_id=FAMILY, writable=writable))

    store.update(setup)
    store.set_account_secret("google_account", "refresh_token", "1//rt")
    store.set_account_secret("google_account", "client_secret", "s")
    now = clock if clock is not None else [1_800_000_000.0]
    return LocalSources(store, transport=answers.transport, now=lambda: now[0])


EVENTS = {"items": [
    {"id": "swim_20261203T223000Z", "recurringEventId": "swim", "iCalUID": "swim@google.com",
     "summary": "Swim", "start": {"dateTime": "2026-12-03T17:30:00-05:00"},
     "end": {"dateTime": "2026-12-03T18:30:00-05:00"}},
    {"id": "dentist", "iCalUID": "dentist@google.com", "summary": "Dentist",
     "start": {"dateTime": "2026-12-04T09:00:00-05:00"},
     "end": {"dateTime": "2026-12-04T10:00:00-05:00"}},
]}
TOKEN = ("/token", {"access_token": "ya29.t", "expires_in": 3600})
CREATE = {"entity_id": "calendar.homeframe_family", "event": {
    "summary": "Pizza night", "start_date_time": "2026-12-05T18:00:00-05:00",
    "end_date_time": "2026-12-05T19:00:00-05:00"}}
WINDOW = (datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 10, tzinfo=UTC))


async def test_a_writable_account_calendar_takes_the_screens_writes(tmp_path: Path) -> None:
    answers = Answers([TOKEN, ("GET www.googleapis.com", EVENTS), ("POST", {"id": "x"}),
                       ("PATCH", {"id": "x"}), ("DELETE", httpx.Response(204))])
    local = _hub(tmp_path, answers)
    local.rebuild_states()
    attributes = local.get("calendar.homeframe_family")["attributes"]
    assert attributes["supported_features"] == WRITE_FEATURES
    # The sheet offers no "this and following" (Google takes new repeats).
    assert attributes["edit_limits"] == ["following"]
    events = await local.events("calendar.homeframe_family", *WINDOW)
    swim = next(e for e in events if e["summary"] == "Swim")
    assert (swim["uid"], swim["recurrence_id"]) == ("swim", "swim_20261203T223000Z")
    await local.write_event("create", CREATE)
    await local.write_event("calendar/event/update", {
        "entity_id": "calendar.homeframe_family", "uid": "swim",
        "recurrence_id": "swim_20261203T223000Z", "event": {
            "summary": "Swim", "dtstart": "2026-12-03T18:00:00-05:00",
            "dtend": "2026-12-03T19:00:00-05:00", "description": "", "location": ""}})
    await local.write_event("calendar/event/delete", {
        "entity_id": "calendar.homeframe_family", "uid": "swim", "recurrence_id": None})
    writes = [(r.method, r.url.raw_path.decode().rsplit("/", 1)[-1])
              for r in answers.seen if r.method != "GET" and "/token" not in r.url.path]
    assert writes == [("POST", "events"), ("PATCH", "swim_20261203T223000Z"),
                      ("DELETE", "swim")]
    with pytest.raises(HACommandError) as caught:
        await local.write_event("calendar/event/delete", {
            "entity_id": "calendar.homeframe_family", "uid": "swim",
            "recurrence_id": "swim_20261203T223000Z", "recurrence_range": "THISANDFUTURE"})
    assert caught.value.code == "not_supported"


@pytest.mark.parametrize(("writes", "writable"), [(False, True), (True, False)])
async def test_without_both_permissions_the_calendar_is_read_only(
    tmp_path: Path, writes: bool, writable: bool
) -> None:
    answers = Answers([TOKEN, ("GET", EVENTS)])
    local = _hub(tmp_path, answers, writes=writes, writable=writable)
    local.rebuild_states()
    assert local.get("calendar.homeframe_family")["attributes"]["supported_features"] == 0
    events = await local.events("calendar.homeframe_family", *WINDOW)
    assert events[0]["uid"] == "swim@google.com"  # read as before
    with pytest.raises(HACommandError) as caught:
        await local.write_event("create", CREATE)
    assert caught.value.code == "not_supported"
    assert all("/token" in r.url.path for r in answers.sent("POST"))


async def test_a_change_google_cannot_take_now_waits_and_is_sent_once_later(
    tmp_path: Path,
) -> None:
    down = {"on": True}
    posted: list[dict] = []

    def create(request: httpx.Request) -> httpx.Response:
        posted.append(json.loads(request.content))
        if down["on"]:
            return httpx.Response(503)
        return httpx.Response(200, json={"id": posted[-1]["id"]})

    answers = Answers([TOKEN, ("GET", EVENTS), ("POST www.googleapis.com", create),
                       ("DELETE", httpx.Response(204))])
    clock = [1_800_000_000.0]
    local = _hub(tmp_path, answers, clock=clock)
    local.rebuild_states()
    await local.write_event("create", CREATE)  # no error: it waits
    source = local.config().calendar("family")
    assert len(source.queue) == 1 and source.queue[0].attempts == 1
    assert local.feed_status("family")["waiting"] == 1
    assert local.get("calendar.homeframe_family")["attributes"]["waiting"] == 1
    # The screens show it at once, marked waiting.
    shown = await local.events("calendar.homeframe_family", *WINDOW)
    pizza = next(e for e in shown if e["summary"] == "Pizza night")
    assert pizza["waiting"] is True and pizza["uid"].startswith(calendar_writes.WAITING)
    assert datetime.fromisoformat(pizza["start"]) == datetime(2026, 12, 5, 23, tzinfo=UTC)
    # A delete made meanwhile waits behind it (in order), shown gone already.
    await local.write_event("calendar/event/delete", {
        "entity_id": "calendar.homeframe_family", "uid": "dentist", "recurrence_id": None})
    assert [q.op for q in local.config().calendar("family").queue] == ["create", "delete"]
    shown = await local.events("calendar.homeframe_family", *WINDOW)
    assert "Dentist" not in [e["summary"] for e in shown]
    # Not tried again before the back-off; then sent, with the same key.
    down["on"] = False
    await local.tick()
    assert len(posted) == 1
    clock[0] += 31
    await local.tick()
    assert len(posted) == 2 and posted[0]["id"] == posted[1]["id"]
    assert local.config().calendar("family").queue == []
    assert answers.sent("DELETE")[0].url.raw_path.decode().endswith("/events/dentist")
    assert local.feed_status("family")["waiting"] == 0


async def test_no_answer_at_all_waits_too(tmp_path: Path) -> None:
    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    answers = Answers([TOKEN, ("GET", EVENTS), ("PATCH", offline)])
    local = _hub(tmp_path, answers)
    await local.write_event("calendar/event/update", {
        "entity_id": "calendar.homeframe_family", "uid": "dentist", "event": {
            "summary": "Dentist", "dtstart": "2026-12-04T10:00:00-05:00",
            "dtend": "2026-12-04T11:00:00-05:00"}})
    queue = local.config().calendar("family").queue
    assert [(q.op, q.uid, q.attempts) for q in queue] == [("update", "dentist", 1)]
    shown = await local.events("calendar.homeframe_family", *WINDOW)
    dentist = next(e for e in shown if e["summary"] == "Dentist")
    assert dentist["waiting"] is True
    assert datetime.fromisoformat(dentist["start"]) == datetime(2026, 12, 4, 15, tzinfo=UTC)


async def test_a_waiting_new_event_is_changed_or_dropped_where_it_waits(tmp_path: Path) -> None:
    answers = Answers([TOKEN, ("GET", EVENTS), ("POST www.googleapis.com", httpx.Response(503))])
    local = _hub(tmp_path, answers)
    local.rebuild_states()
    await local.write_event("create", CREATE)
    waiting = next(e for e in await local.events("calendar.homeframe_family", *WINDOW)
                   if e.get("waiting"))
    await local.write_event("calendar/event/update", {
        "entity_id": "calendar.homeframe_family", "uid": waiting["uid"], "event": {
            "summary": "Taco night", "dtstart": "2026-12-05T18:00:00-05:00",
            "dtend": "2026-12-05T19:30:00-05:00", "description": "", "location": ""}})
    queue = local.config().calendar("family").queue
    assert len(queue) == 1 and queue[0].event["summary"] == "Taco night"
    await local.write_event("calendar/event/delete", {
        "entity_id": "calendar.homeframe_family", "uid": waiting["uid"], "recurrence_id": None})
    assert local.config().calendar("family").queue == []
    assert len(answers.sent("POST")) == 2  # the token and the one try: nothing more sent


async def test_a_refusal_is_said_at_once_and_never_waits(tmp_path: Path) -> None:
    answers = Answers([TOKEN, ("GET", EVENTS),
                       ("PATCH", httpx.Response(403, json={"error": {"code": 403}}))])
    local = _hub(tmp_path, answers)
    with pytest.raises(HACommandError) as caught:
        await local.write_event("calendar/event/update", {
            "entity_id": "calendar.homeframe_family", "uid": "dentist", "event": {
                "summary": "Dentist", "dtstart": "2026-12-04T10:00:00-05:00",
                "dtend": "2026-12-04T11:00:00-05:00"}})
    assert caught.value.code == "read_only"
    assert local.config().calendar("family").queue == []


async def test_a_repeating_create_on_caldav_is_refused_in_words(tmp_path: Path) -> None:
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )
    store.update(lambda c: c.calendars.append(CalendarSource(
        id="dav", name="Dav", kind="caldav", writable=True)))
    local = LocalSources(store)
    with pytest.raises(HACommandError) as caught:
        await local.write_event("calendar/event/create", {
            "entity_id": "calendar.homeframe_dav", "event": {
                "summary": "x", "dtstart": "2026-12-01", "dtend": "2026-12-02",
                "rrule": "FREQ=DAILY"}})
    assert caught.value.code == "not_supported"
