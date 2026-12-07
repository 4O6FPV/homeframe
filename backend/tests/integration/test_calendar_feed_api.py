"""The calendar feed's endpoints (api/calendar_feed.py): off until turned on,
a secret link per feed, and each feed holding only what its reader may see."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from icalendar import Calendar

from tests.conftest import AdminClient, without_session

LA = ZoneInfo("America/Los_Angeles")
EVENTS = {
    "calendar.family": [
        {"summary": "Soccer practice", "start": "2026-11-03T16:00:00-08:00",
         "end": "2026-11-03T17:30:00-08:00"},
        {"summary": "Night shift", "start": "2026-11-04T22:00:00-08:00",
         "end": "2026-11-05T06:00:00-08:00"},
    ],
    "calendar.alex": [{"summary": "Dentist", "start": "2026-11-05T09:00:00-08:00",
                       "end": "2026-11-05T10:00:00-08:00"}],
    "calendar.mia": [{"summary": "Surprise party planning", "start": "2026-11-06",
                      "end": "2026-11-07"}],
    "calendar.tot": [{"summary": "Swim class", "start": "2026-11-07T10:00:00-08:00",
                      "end": "2026-11-07T10:45:00-08:00"}],
}


class Feed:
    """The feed over a fake house: one shared calendar and one each."""

    def __init__(self, admin_client: AdminClient) -> None:
        from homeframe.api import calendar_feed as api
        from homeframe.core.calendar_feed import feed_of
        from homeframe.models.person import Person

        self.client = admin_client
        self.ctx = admin_client.raw.app.state.ctx
        self.reads: list[list[str]] = []
        self.fails: Exception | None = None
        for name in ("alex", "mia"):
            self.ctx.people.save(Person(
                id=f"person_{name}", entity_id=f"person.{name}", display_name=name.title(),
                calendars=[f"calendar.{name}"],
            ))
        self.ctx.people.save(Person(
            id="person_tot", entity_id="person.tot", display_name="Tot", kid=True,
            calendars=["calendar.tot"],
        ))
        service = feed_of(self.ctx)

        async def fetch(calendars, start, end):
            if self.fails:
                raise self.fails
            self.reads.append(list(calendars))
            return [{**e, "calendar": c} for c in calendars for e in EVENTS.get(c, [])]

        service._fetch = fetch
        service._calendars = lambda: ["calendar.family"]
        service._now = lambda: datetime(2026, 11, 2, 9, 0, tzinfo=LA)
        self.service = service
        api._reads.reset("testclient")

    def on(self) -> None:
        assert self.client.put("/api/calendar-feed", json={"enabled": True}).status_code == 200

    def link(self, person: str | None = None) -> str:
        made = self.client.post("/api/calendar-feed/link", json={"person": person})
        assert made.status_code == 200, made.text
        return made.json()["path"]

    def titles(self, path: str) -> list[str]:
        with without_session(self.client) as anonymous:
            answer = anonymous.get(path)
        assert answer.status_code == 200, answer.text
        events = Calendar.from_ical(answer.content).walk("VEVENT")
        return sorted(str(event["summary"]) for event in events)


@pytest.fixture
def feed(admin_client: AdminClient) -> Feed:
    return Feed(admin_client)


def test_the_feed_is_off_until_an_admin_turns_it_on(feed: Feed) -> None:
    assert feed.client.get("/api/calendar-feed").json() == {
        "enabled": False, "house": False, "people": []}
    path = feed.link()
    with without_session(feed.client) as anonymous:
        assert anonymous.get(path).status_code == 404
    feed.on()
    assert feed.titles(path) == ["Night shift", "Soccer practice"]
    feed.client.put("/api/calendar-feed", json={"enabled": False})
    with without_session(feed.client) as anonymous:
        assert anonymous.get(path).status_code == 404
    assert feed.reads == [["calendar.family"]]


def test_the_link_opens_a_calendar_without_signing_in(feed: Feed) -> None:
    feed.on()
    path = feed.link()
    with without_session(feed.client) as anonymous:
        answer = anonymous.get(path)
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/calendar")
    assert answer.headers["cache-control"].startswith("private")
    calendar = Calendar.from_ical(answer.content)
    assert str(calendar["x-wr-calname"]) == "Homeframe"
    assert len(calendar.walk("VEVENT")) == 2


def test_a_reset_link_stops_the_old_one_at_once(feed: Feed) -> None:
    feed.on()
    old = feed.link()
    assert feed.titles(old)
    new = feed.link()
    assert new != old
    with without_session(feed.client) as anonymous:
        gone = anonymous.get(old)
        never = anonymous.get("/api/calendar-feed/not-a-link.ics")
    # An old link and one that never was are the same answer.
    assert (gone.status_code, gone.json()) == (never.status_code, never.json()) == (
        404, {"detail": "Not Found"})
    assert feed.titles(new) == ["Night shift", "Soccer practice"]


def test_a_removed_link_is_gone(feed: Feed) -> None:
    feed.on()
    path = feed.link("person_alex")
    assert feed.client.get("/api/calendar-feed").json()["people"] == ["person_alex"]
    removed = feed.client.delete("/api/calendar-feed/link", params={"person": "person_alex"})
    assert removed.json()["people"] == []
    with without_session(feed.client) as anonymous:
        assert anonymous.get(path).status_code == 404


def test_the_link_is_long_and_only_its_digest_is_kept(feed: Feed) -> None:
    token = feed.link().removeprefix("/api/calendar-feed/").removesuffix(".ics")
    assert len(token) >= 43  # 32 random bytes, urlsafe
    stored = feed.service.store.get()
    assert stored.house.startswith("sha256$") and token not in stored.house
    assert token not in str(feed.client.get("/api/calendar-feed").json())


def test_a_persons_feed_is_the_house_and_their_own_calendars(feed: Feed) -> None:
    feed.on()
    house, alex = feed.link(), feed.link("person_alex")
    assert feed.titles(house) == ["Night shift", "Soccer practice"]
    assert feed.titles(alex) == ["Dentist", "Night shift", "Soccer practice"]
    assert feed.reads == [["calendar.family"], ["calendar.family", "calendar.alex"]]


def test_a_kids_feed_has_nobody_elses_calendar(feed: Feed) -> None:
    feed.on()
    assert feed.titles(feed.link("person_tot")) == [
        "Night shift", "Soccer practice", "Swim class"]
    assert all("calendar.alex" not in read and "calendar.mia" not in read for read in feed.reads)


def test_someone_who_shares_their_day_everywhere_is_on_the_house_feed(feed: Feed) -> None:
    from homeframe.core.calendar_feed import house_calendars

    feed.service._calendars = lambda: house_calendars(feed.ctx)
    mia = feed.ctx.people.get("person_mia")
    mia.brief.everywhere = True
    feed.ctx.people.save(mia)
    feed.on()
    assert feed.titles(feed.link()) == ["Surprise party planning"]
    assert feed.reads == [["calendar.mia"]]


def test_hidden_words_stay_off_the_feed(feed: Feed) -> None:
    current = feed.client.get("/api/appearance").json()
    saved = feed.client.put("/api/appearance", json={**current, "calendar_hide": ["shift"]})
    assert saved.status_code == 200, saved.text
    feed.on()
    assert feed.titles(feed.link()) == ["Soccer practice"]


def test_a_forgotten_persons_link_stops(feed: Feed) -> None:
    feed.on()
    path = feed.link("person_alex")
    feed.ctx.people.delete("person_alex")
    with without_session(feed.client) as anonymous:
        assert anonymous.get(path).status_code == 404
    assert feed.client.post(
        "/api/calendar-feed/link", json={"person": "person_alex"}).status_code == 404


def test_a_failed_read_is_not_an_empty_calendar(feed: Feed) -> None:
    from homeframe.ha.errors import HANotConnected

    feed.on()
    path = feed.link()
    feed.fails = HANotConnected("down")
    with without_session(feed.client) as anonymous:
        answer = anonymous.get(path)
    assert answer.status_code == 503
    assert answer.headers["retry-after"] == "300"


def test_dinner_from_the_meal_plan_is_on_the_feed(feed: Feed) -> None:
    class Plan:
        def __init__(self) -> None:
            self.asked: list[tuple[str, str]] = []

        async def about(self):
            return {"version": "2.0.0"}

        async def mealplans(self, start, end):
            self.asked.append((start, end))
            return {"items": [{"date": "2026-11-03", "entryType": "dinner", "title": "Tacos"}]}

    plan = feed.ctx.mealie = Plan()
    saved = feed.client.put("/api/mealie/config", json={
        "base_url": "https://recipes.example", "token": "mealie-secret-token",
    })
    assert saved.status_code == 200, saved.text
    feed.on()
    assert feed.titles(feed.link()) == ["Dinner: Tacos", "Night shift", "Soccer practice"]
    assert plan.asked == [("2026-11-01", "2026-11-15")]


def test_too_many_reads_from_one_address_are_slowed(feed: Feed) -> None:
    from homeframe.api.calendar_feed import READS_PER_MINUTE

    with without_session(feed.client) as anonymous:
        answers = [anonymous.get("/api/calendar-feed/guess.ics").status_code
                   for _ in range(READS_PER_MINUTE + 1)]
    assert answers[:-1] == [404] * READS_PER_MINUTE
    assert answers[-1] == 429


def test_the_settings_are_for_admins(feed: Feed) -> None:
    with without_session(feed.client) as anonymous:
        assert anonymous.get("/api/calendar-feed").status_code in (401, 403)
        assert anonymous.put(
            "/api/calendar-feed", json={"enabled": True}).status_code in (401, 403)
        assert anonymous.post("/api/calendar-feed/link", json={}).status_code in (401, 403)
