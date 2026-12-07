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


# --- a listed feature (#170) ----------------------------------------------------


def _feature(feed: Feed) -> dict:
    listed = feed.client.get("/api/features").json()["features"]
    return next(f for f in listed if f["id"] == "calendar_feed")


def test_the_feed_is_a_listed_feature_with_one_switch(feed: Feed) -> None:
    assert _feature(feed)["enabled"] is False
    path = feed.link()
    feed.on()
    assert _feature(feed)["enabled"] is True
    assert feed.titles(path) == ["Night shift", "Soccer practice"]
    # Off under Features is off: the link stops and People says so.
    assert feed.client.put(
        "/api/features/calendar_feed", json={"enabled": False}).status_code == 200
    with without_session(feed.client) as anonymous:
        assert anonymous.get(path).status_code == 404
    assert feed.client.get("/api/calendar-feed").json()["enabled"] is False
    # And on there is on.
    feed.client.put("/api/features/calendar_feed", json={"enabled": True})
    assert feed.client.get("/api/calendar-feed").json()["enabled"] is True
    assert feed.titles(path) == ["Night shift", "Soccer practice"]


def test_a_feed_turned_on_before_it_was_listed_stays_on(feed: Feed) -> None:
    from homeframe.core.calendar_feed import FEATURE, FeedSettings
    from homeframe.features.gates import RECORD_ID

    path = feed.link()
    settings = feed.service.store.get()
    feed.service.store.save(FeedSettings(enabled=True, house=settings.house))
    # The switches as an older version left them: nothing for this feature.
    feed.client.get("/api/features")
    col = feed.service._gates._col
    record = dict(col.get(RECORD_ID))
    record["enabled"].pop(FEATURE, None)
    col.put(RECORD_ID, record)
    assert feed.client.get("/api/calendar-feed").json()["enabled"] is True
    assert feed.titles(path) == ["Night shift", "Soccer practice"]


# --- shifts and chores (#171) ---------------------------------------------------

NIGHTS = {"start": "2026-11-01", "steps": [{"label": "Nights", "days": 4},
                                           {"label": "Off", "days": 4}]}


def _rotation(feed: Feed, person_id: str) -> None:
    from homeframe.models.shift_rotation import ShiftRotation

    person = feed.ctx.people.get(person_id)
    person.rotation = ShiftRotation.model_validate(NIGHTS)
    feed.ctx.people.save(person)


def _shifts(titles: list[str]) -> list[str]:
    return sorted({t for t in titles if "Nights" in t or t.endswith("Off")})


def test_a_shift_rotation_is_on_the_feeds_that_see_it_on_the_family_calendar(feed: Feed) -> None:
    # Mia's calendar is one the household sees, so her band is on the family
    # calendar; Alex's is their own, so their rotation is theirs alone.
    feed.service._calendars = lambda: ["calendar.family", "calendar.mia"]
    _rotation(feed, "person_mia")
    _rotation(feed, "person_alex")
    feed.on()
    assert _shifts(feed.titles(feed.link())) == ["Mia: Nights", "Mia: Off"]
    assert _shifts(feed.titles(feed.link("person_alex"))) == [
        "Mia: Nights", "Mia: Off", "Nights", "Off"]
    assert _shifts(feed.titles(feed.link("person_mia"))) == ["Nights", "Off"]
    # A child's link: what the family calendar shows, never Alex's own.
    assert _shifts(feed.titles(feed.link("person_tot"))) == ["Mia: Nights", "Mia: Off"]


def test_a_shift_does_not_double_when_the_phone_reads_again(feed: Feed) -> None:
    _rotation(feed, "person_alex")
    feed.on()
    path = feed.link("person_alex")

    def uids() -> set[str]:
        with without_session(feed.client) as anonymous:
            body = anonymous.get(path).content
        return {str(e["uid"]) for e in Calendar.from_ical(body).walk("VEVENT")
                if str(e["summary"]) in ("Nights", "Off")}

    first = uids()
    # Three days on, past the cache: the steps still in the window keep their ids.
    feed.service._cache.clear()
    feed.service._now = lambda: datetime(2026, 11, 5, 9, 0, tzinfo=LA)
    later = uids()
    assert len(first & later) >= len(first) - 1 and first & later


def _chores(feed: Feed) -> None:
    from homeframe.chores.model import Chore, ChoreSetup, Schedule
    from homeframe.chores.service import chores_of

    service = chores_of(feed.ctx)
    service._clock = lambda: datetime(2026, 11, 2, 9, 0, tzinfo=LA)
    service.save_setup(ChoreSetup(chores=[
        Chore(id="cat", name="Feed the cat", assignee="person_tot",
              schedule=Schedule(kind="weekly", days=[1])),
        Chore(id="bins", name="Bins out", assignee="person_alex",
              schedule=Schedule(kind="once", date="2026-11-05")),
    ]))


def _chore_titles(titles: list[str]) -> list[str]:
    return [t for t in titles if t.startswith("Chore")]


def test_chores_are_on_the_feed_while_chores_are_on(feed: Feed) -> None:
    _chores(feed)
    feed.on()
    house = feed.link()
    # Chores is a feature of its own, and it is off: nothing of it is here.
    assert _chore_titles(feed.titles(house)) == []
    assert feed.client.put("/api/features/chores", json={"enabled": True}).status_code == 200
    feed.service._cache.clear()
    # Two weeks ahead: the cat on both Tuesdays, the bins once.
    assert _chore_titles(feed.titles(house)) == [
        "Chore for Alex: Bins out", "Chore for Tot: Feed the cat", "Chore for Tot: Feed the cat"]


def test_a_persons_feed_has_only_their_own_chores(feed: Feed) -> None:
    _chores(feed)
    feed.client.get("/api/features")
    feed.client.put("/api/features/chores", json={"enabled": True})
    feed.on()
    assert _chore_titles(feed.titles(feed.link("person_tot"))) == [
        "Chore: Feed the cat", "Chore: Feed the cat"]
    assert _chore_titles(feed.titles(feed.link("person_alex"))) == ["Chore: Bins out"]
    assert _chore_titles(feed.titles(feed.link("person_mia"))) == []


def test_one_persons_feed_is_never_served_to_another(feed: Feed) -> None:
    _chores(feed)
    _rotation(feed, "person_alex")
    feed.client.get("/api/features")
    feed.client.put("/api/features/chores", json={"enabled": True})
    feed.on()
    alex, tot, house = feed.link("person_alex"), feed.link("person_tot"), feed.link()
    # Each read twice, in turn: the second of each comes from the cache.
    for _ in range(2):
        assert "Dentist" in feed.titles(alex) and "Nights" in feed.titles(alex)
        assert "Dentist" not in feed.titles(tot) and "Nights" not in feed.titles(tot)
        assert "Chore: Feed the cat" in feed.titles(tot)
        assert "Dentist" not in feed.titles(house) and "Nights" not in feed.titles(house)
    assert len(feed.reads) == 3


# --- the house's language (#173) -------------------------------------------------


def _language(feed: Feed, locale: str) -> None:
    current = feed.client.get("/api/appearance").json()
    saved = feed.client.put("/api/appearance", json={**current, "locale": locale})
    assert saved.status_code == 200, saved.text


def _calendar(feed: Feed, path: str) -> Calendar:
    with without_session(feed.client) as anonymous:
        answer = anonymous.get(path)
    assert answer.status_code == 200, answer.text
    return Calendar.from_ical(answer.content)


def test_the_feed_follows_the_houses_language_at_once(feed: Feed) -> None:
    _chores(feed)
    feed.client.get("/api/features")
    feed.client.put("/api/features/chores", json={"enabled": True})
    feed.on()
    house, alex = feed.link(), feed.link("person_alex")
    english = _calendar(feed, house)
    assert str(english["x-wr-calname"]) == "Homeframe"
    assert "Chore for Alex: Bins out" in feed.titles(house)

    _language(feed, "ar")
    # No waiting out the five minutes: the kept English file is not served.
    arabic = _calendar(feed, house)
    assert str(arabic["x-wr-calname"]) == "تقويم المنزل"
    assert "مهمة Alex: Bins out" in feed.titles(house)
    assert not [t for t in feed.titles(house) if t.startswith("Chore")]
    # A person's calendar keeps their name; its words change too.
    assert str(_calendar(feed, alex)["x-wr-calname"]) == "Alex"
    assert "مهمة: Bins out" in feed.titles(alex)
    # The same events, by id: a phone does not double them.
    uid = {str(e["summary"]): str(e["uid"]) for e in english.walk("VEVENT")}
    assert uid["Chore for Alex: Bins out"] in {str(e["uid"]) for e in arabic.walk("VEVENT")}

    _language(feed, "en-US")
    assert "Chore for Alex: Bins out" in feed.titles(house)
