"""Chores, routines and rewards (chores/): the schedule, the day, the
rollover, the ledger and what Home Assistant is told. A made-up family: Alex
(a grown-up in Home Assistant), Sam (a kid in Home Assistant) and Robin (a
kid profile with no HA person). The clock is injected; nothing waits.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from homeframe.chores import store as chore_store
from homeframe.chores.household import Member, adult_by_pin, household, is_adult
from homeframe.chores.model import Chore, ChoreSetup, Reward, Routine, Schedule, Window, slug
from homeframe.chores.publish import EVENT_CHORE, EVENT_REWARD, EVENT_ROUTINE, person_messages
from homeframe.chores.service import Actor, ChoreError, ChoreService
from homeframe.models.person import Person
from homeframe.storage.json_store import JsonStore
from homeframe.storage.people import PeopleStore

WALL = Actor(by="panel:kitchen")


class FakeMqtt:
    def __init__(self) -> None:
        self.live: dict[str, list[tuple[str, str]]] = {}
        self.retired: list[tuple[str, list[tuple[str, str]]]] = []
        self.sends = 0

    def publish_retained(self, key, build) -> None:
        self.sends += 1
        self.live[key] = build("hadash")

    def retire_retained(self, key, build) -> None:
        self.live.pop(key, None)
        self.retired.append((key, build("hadash")))


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


def entity(entity_id: str, name: str):
    return SimpleNamespace(domain="person", disabled=False, name=name)


@pytest.fixture
def house(tmp_path: Path):
    store = JsonStore(tmp_path / "store")
    people = PeopleStore(store, tmp_path / "people")
    people.save(Person(id="person_sam", entity_id="person.sam", kid=True))
    people.save(
        Person(id="local_robin", entity_id="", display_name="Robin", kid=True, colour="#e4572e")
    )
    ctx = SimpleNamespace(
        store=store,
        people=people,
        registry=SimpleNamespace(snapshot=SimpleNamespace(entities={
            "person.alex": entity("person.alex", "Alex"),
            "person.sam": entity("person.sam", "Sam"),
        })),
        states=SimpleNamespace(subscribed_entities=[], get_many=lambda ids: {}),
        ha=SimpleNamespace(is_connected=False),
        mqtt=FakeMqtt(),
    )
    # Wednesday 4 November 2026, 16:00.
    clock = Clock(datetime(2026, 11, 4, 16, 0).astimezone())
    service = ChoreService(ctx, clock=clock)
    fired: list[tuple[str, dict]] = []
    service._fire = lambda event, data: fired.append((event, data))  # noqa: SLF001
    return SimpleNamespace(ctx=ctx, service=service, clock=clock, fired=fired)


def chore(id_: str, assignee: str = "person_sam", **kw) -> Chore:
    return Chore(
        id=id_, name=kw.pop("name", id_.replace("-", " ").title()), assignee=assignee, **kw
    )


def setup(service: ChoreService, **lists) -> None:
    service.save_setup(ChoreSetup(**lists))


def person(view: dict, person_id: str) -> dict:
    return next(p for p in view["people"] if p["id"] == person_id)


# --- the schedule -----------------------------------------------------------------


def test_schedules_fall_on_the_days_they_name() -> None:
    wednesday, saturday = datetime(2026, 11, 4).date(), datetime(2026, 11, 7).date()
    assert Schedule(kind="daily").scheduled_on(saturday)
    assert Schedule(kind="weekdays").scheduled_on(wednesday)
    assert not Schedule(kind="weekdays").scheduled_on(saturday)
    assert Schedule(kind="weekly", days=[5, 2]).days == [2, 5]
    assert Schedule(kind="weekly", days=[2]).scheduled_on(wednesday)
    assert not Schedule(kind="weekly", days=[2]).scheduled_on(saturday)
    assert Schedule(kind="once", date="2026-11-07").scheduled_on(saturday)
    assert not Schedule(kind="once", date="2026-11-07").scheduled_on(wednesday)


def test_every_other_week_counts_from_the_week_it_starts() -> None:
    # Bin day: Tuesdays, every other week, starting the week of Thu 5 Nov 2026.
    bins = Schedule(kind="weekly", days=[1], every=2, starts="2026-11-05")
    tuesdays = [datetime(2026, 11, d).date() for d in (3, 10, 17, 24)]
    tuesdays.append(datetime(2026, 12, 1).date())
    assert [bins.scheduled_on(day) for day in tuesdays] == [True, False, True, False, True]
    # Nothing falls before the week it starts.
    assert not bins.scheduled_on(datetime(2026, 10, 20).date())
    # Every week is the plain weekly schedule; `starts` changes nothing.
    weekly = Schedule(kind="weekly", days=[1], starts="2026-11-05")
    assert all(weekly.scheduled_on(day) for day in tuesdays)


def test_every_third_week_on_two_days() -> None:
    sheets = Schedule(kind="weekly", days=[0, 3], every=3, starts="2026-11-02")
    on = [d for d in range(2, 31) if sheets.scheduled_on(datetime(2026, 11, d).date())]
    assert on == [2, 5, 23, 26]


@pytest.mark.parametrize("bad", [
    {"kind": "weekly"},
    {"kind": "weekly", "days": [7]},
    {"kind": "weekly", "days": [1], "every": 2},
    {"kind": "weekly", "days": [1], "every": 9, "starts": "2026-11-05"},
    {"kind": "daily", "every": 2, "starts": "2026-11-05"},
    {"kind": "once"},
    {"kind": "once", "date": "2026-13-01"},
])
def test_a_schedule_that_cannot_happen_is_refused(bad) -> None:
    with pytest.raises(ValueError):
        Schedule(**bad)


def test_a_window_is_two_times_in_order() -> None:
    assert Window(start="15:00", end="18:00").end == "18:00"
    for bad in ({"start": "18:00", "end": "15:00"}, {"end": "25:00"}, {"start": "7pm"}):
        with pytest.raises(ValueError):
            Window(**bad)


def test_slugs_make_ids_from_names() -> None:
    assert slug("Feed the cat!") == "feed-the-cat"
    assert slug("!!!") == "item"


# --- the household ----------------------------------------------------------------


def test_the_household_is_ha_people_plus_kid_profiles(house) -> None:
    members = {m.id: m for m in household(house.ctx)}
    assert set(members) == {"person_alex", "person_sam", "local_robin"}
    assert members["local_robin"].kid and members["local_robin"].slug == "robin"
    assert members["person_sam"].kid and members["person_sam"].slug == "sam"
    assert not members["person_alex"].kid
    # Their color from People rings their face on the chart.
    assert members["local_robin"].public()["colour"] == "#e4572e"
    assert members["person_alex"].public()["colour"] is None


def test_only_grown_ups_approve(house) -> None:
    admin = SimpleNamespace(id="admin", role="admin", person_entity_id=None)
    alex = SimpleNamespace(id="alex", role="viewer", person_entity_id="person.alex")
    sam = SimpleNamespace(id="sam", role="viewer", person_entity_id="person.sam")
    nobody = SimpleNamespace(id="spare", role="viewer", person_entity_id=None)
    assert is_adult(house.ctx, admin) and is_adult(house.ctx, alex)
    assert not is_adult(house.ctx, sam)
    # A phone nobody linked could be anyone's: not an approval.
    assert not is_adult(house.ctx, nobody)
    assert not is_adult(house.ctx, None)


def test_a_pin_finds_its_grown_up_and_never_a_kid(house) -> None:
    users = {
        "alex": SimpleNamespace(
            id="alex", role="viewer", person_entity_id="person.alex", pin="1357"
        ),
        "sam": SimpleNamespace(id="sam", role="viewer", person_entity_id="person.sam", pin="2468"),
    }
    house.ctx.users_with_pin = lambda: list(users)
    house.ctx.users = SimpleNamespace(get=users.get, verify_pin=lambda user, pin: user.pin == pin)
    assert adult_by_pin(house.ctx, "1357").id == "alex"
    # A child's own PIN approves nothing.
    assert adult_by_pin(house.ctx, "2468") is None
    assert adult_by_pin(house.ctx, "0000") is None
    assert adult_by_pin(house.ctx, "") is None
    # Whatever a frame carried that is no PIN is nobody's, before any hashing.
    for odd in (1357, None, ["1357"], "135", "1" * 13, "13 57"):
        assert adult_by_pin(house.ctx, odd) is None


# --- the day ------------------------------------------------------------------------


def test_today_lists_what_is_due_with_its_state(house) -> None:
    setup(house.service, chores=[
        chore("dishes", window=Window(end="15:00")),           # late at 16:00
        chore("homework", window=Window(start="15:00", end="18:00")),
        chore("bath", window=Window(start="19:00")),            # later
        chore("saturday-bins", schedule=Schedule(kind="weekly", days=[5])),
        chore("tidy-room", assignee="local_robin", schedule=Schedule(kind="weekdays")),
        chore("paused", active=False),
    ])
    view = house.service.today()
    assert view["date"] == "2026-11-04"
    sam = person(view, "person_sam")
    assert {c["id"]: c["state"] for c in sam["chores"]} == {
        "dishes": "late", "homework": "open", "bath": "later"}
    assert sam["due"] == 3 and sam["kid"]
    assert sam["sensor"] == "sensor.homeframe_sam_points"
    assert [c["id"] for c in person(view, "local_robin")["chores"]] == ["tidy-room"]
    # A grown-up with nothing to do and no points is not on a kid's chart.
    assert "person_alex" not in {p["id"] for p in view["people"]}


def test_done_earns_points_once_and_undo_gives_them_back(house) -> None:
    setup(house.service, chores=[chore("dishes", points=3)])
    view = house.service.set_done("dishes", True, WALL)
    assert person(view, "person_sam")["points"] == 3
    assert person(view, "person_sam")["chores"][0]["state"] == "done"
    assert person(view, "person_sam")["due"] == 0
    # A second tap from a slow wall is not a second reward.
    assert person(house.service.set_done("dishes", True, WALL), "person_sam")["points"] == 3
    assert [e for e, _ in house.fired] == [EVENT_CHORE]
    assert house.fired[0][1] | {} == {
        "chore_id": "dishes", "chore": "Dishes", "person": "person_sam", "person_name": "Sam",
        "points": 3, "balance": 3, "due": 0, "by": "panel:kitchen"}

    view = house.service.set_done("dishes", False, WALL)
    assert person(view, "person_sam")["points"] == 0
    kinds = [(e["kind"], e["points"]) for e in house.service.ledger()]
    # Newest first, and the undo names the entry it reverses.
    assert kinds == [("undo", -3), ("chore", 3)]
    entries = house.service.ledger()
    assert entries[0]["ref"] == entries[1]["id"]


def test_a_chore_not_on_today_s_list_cannot_be_done(house) -> None:
    setup(
        house.service, chores=[chore("saturday-bins", schedule=Schedule(kind="weekly", days=[5]))]
    )
    with pytest.raises(ChoreError) as refused:
        house.service.set_done("saturday-bins", True, WALL)
    assert refused.value.code == "not_today"


# --- midnight ---------------------------------------------------------------------------


def test_midnight_marks_the_missed_and_starts_a_fresh_day(house) -> None:
    setup(house.service, chores=[chore("dishes"), chore("homework"), chore("bins", points=2)])
    house.service.set_done("dishes", True, WALL)
    house.clock.at += timedelta(hours=9)  # Thursday 01:00
    view = house.service.today()
    assert view["date"] == "2026-11-05"
    sam = person(view, "person_sam")
    assert {c["state"] for c in sam["chores"]} == {"open"}
    assert sam["missed_yesterday"] == 2
    days = house.service.store.days()
    assert sorted(days["days"]["2026-11-04"]["missed"]) == ["bins", "homework"]
    assert days["rolled"] == "2026-11-05"
    # Missing a chore costs no points: the chart is not a punishment.
    assert sam["points"] == 1


def test_a_server_that_was_off_marks_every_day_it_missed(house) -> None:
    setup(house.service, chores=[chore("homework", schedule=Schedule(kind="weekdays"))])
    house.service.today()
    house.clock.at += timedelta(days=5)  # Monday
    house.service.today()
    days = house.service.store.days()["days"]
    missed = sorted(day for day, record in days.items() if record["missed"])
    # Wednesday to Friday; the weekend had no homework.
    assert missed == ["2026-11-04", "2026-11-05", "2026-11-06"]


def test_a_one_off_stays_late_until_done_then_goes(house) -> None:
    setup(
        house.service,
        chores=[chore("clear-garage", schedule=Schedule(kind="once", date="2026-11-04"), points=5)],
    )
    house.clock.at += timedelta(days=1)
    sam = person(house.service.today(), "person_sam")
    assert [(c["id"], c["state"], c["once"]) for c in sam["chores"]] == [
        ("clear-garage", "late", True)
    ]
    house.service.set_done("clear-garage", True, WALL)
    house.clock.at += timedelta(days=1)
    assert person(house.service.today(), "person_sam")["chores"] == []
    assert house.service.store.days()["days"].get("2026-11-04", {}).get("missed", []) == []


def test_the_tick_tells_home_assistant_after_midnight(house) -> None:
    setup(house.service, chores=[chore("dishes")])
    house.service.set_done("dishes", True, WALL)
    sent = house.ctx.mqtt.live["chores:sam"]
    assert dict(sent)["hadash/chores/sam/due/state"] == "0"
    house.clock.at += timedelta(hours=9)
    house.service.refresh()
    assert dict(house.ctx.mqtt.live["chores:sam"])["hadash/chores/sam/due/state"] == "1"


# --- routines ---------------------------------------------------------------------------


def test_a_routine_pays_once_when_its_last_step_is_ticked(house) -> None:
    setup(house.service, routines=[Routine(id="bedtime", name="Bedtime", person="local_robin",
                                           steps=["Pyjamas", "Teeth", "Story"], points=2)])
    service = house.service
    service.set_step("bedtime", 0, True, WALL)
    view = service.set_step("bedtime", 2, True, WALL)
    robin = person(view, "local_robin")
    assert [s["done"] for s in robin["routines"][0]["steps"]] == [True, False, True]
    assert robin["points"] == 0 and not robin["routines"][0]["done"]
    view = service.set_step("bedtime", 1, True, WALL)
    assert person(view, "local_robin")["points"] == 2
    assert person(view, "local_robin")["routines"][0]["done"]
    assert [e for e, _ in house.fired] == [EVENT_ROUTINE]
    # Unticking a step after the reward takes it back; ticking again pays again, once.
    assert person(service.set_step("bedtime", 1, False, WALL), "local_robin")["points"] == 0
    assert person(service.set_step("bedtime", 1, True, WALL), "local_robin")["points"] == 2
    with pytest.raises(ChoreError):
        service.set_step("bedtime", 3, True, WALL)
    # Tomorrow the checklist starts empty.
    house.clock.at += timedelta(days=1)
    steps = person(service.today(), "local_robin")["routines"][0]["steps"]
    assert not any(step["done"] for step in steps)


def test_homework_a_grown_up_checks_waits_for_them_then_pays(house) -> None:
    """#136: subjects are steps; the last tick leaves it waiting; a grown-up's check pays."""
    setup(house.service, routines=[Routine(
        id="homework", name="Homework", person="local_robin", kind="homework", check=True,
        steps=["Math", "Reading"], schedule=Schedule(kind="weekly", days=[0, 1, 2, 3]),
        window=Window(start="15:00", end="19:00"), points=3)])
    service = house.service
    today = person(service.today(), "local_robin")["routines"][0]
    assert (today["kind"], today["check"], today["waiting"], today["done"]) == (
        "homework", True, False, False)
    with pytest.raises(ChoreError) as early:
        service.check_routine("homework", "alex", "panel:kitchen")
    assert early.value.code == "not_finished"
    service.set_step("homework", 0, True, WALL)
    view = service.set_step("homework", 1, True, WALL)
    robin = person(view, "local_robin")
    assert robin["routines"][0]["waiting"] and not robin["routines"][0]["done"]
    assert robin["points"] == 0 and house.fired == [], "nothing counts before the check"
    view = service.check_routine("homework", "alex", "panel:kitchen")
    robin = person(view, "local_robin")
    assert robin["routines"][0]["done"] and not robin["routines"][0]["waiting"]
    assert robin["points"] == 3 and [e for e, _ in house.fired] == [EVENT_ROUTINE]
    paid = service.ledger("local_robin")[0]
    assert (paid["kind"], paid["approved_by"], paid["by"]) == ("routine", "alex", "panel:kitchen")
    with pytest.raises(ChoreError) as twice:
        service.check_routine("homework", "alex", "panel:kitchen")
    assert twice.value.code == "already_done"
    # A subject unticked after the check takes the points back, and it waits again.
    service.set_step("homework", 1, False, WALL)
    robin = person(service.set_step("homework", 1, True, WALL), "local_robin")
    assert robin["points"] == 0 and robin["routines"][0]["waiting"]
    # A grown-up ticking the last subject themselves is the check.
    service.set_step("homework", 1, False, WALL)
    robin = person(service.set_step("homework", 1, True, Actor(by="user:alex", adult="alex")),
                   "local_robin")
    assert robin["points"] == 3 and robin["routines"][0]["done"]


def test_homework_is_only_on_its_due_days_and_a_plain_routine_has_no_check(house) -> None:
    setup(house.service, routines=[
        Routine(id="homework", name="Homework", person="local_robin", kind="homework",
                steps=["Spelling"], schedule=Schedule(kind="weekly", days=[6])),
        Routine(id="bedtime", name="Bedtime", person="local_robin", steps=["Teeth"])])
    rows = person(house.service.today(), "local_robin")["routines"]  # a Wednesday
    assert [r["id"] for r in rows] == ["bedtime"]
    assert not {"kind", "check", "waiting"} & set(rows[0])
    house.clock.at += timedelta(days=4)  # Sunday
    rows = person(house.service.today(), "local_robin")["routines"]
    assert [(r["id"], r.get("kind")) for r in rows] == [("homework", "homework"),
                                                         ("bedtime", None)]
    assert "check" not in rows[0], "a check only when chosen"


# --- the ledger --------------------------------------------------------------------------


def test_redeeming_spends_points_with_who_approved(house) -> None:
    setup(house.service, chores=[chore("dishes", points=4)],
          rewards=[Reward(id="film", name="Pick the film", cost=3),
                   Reward(id="robins-treat", name="Treat", cost=1, people=["local_robin"])])
    with pytest.raises(ChoreError) as poor:
        house.service.redeem("film", "person_sam", "alex", "panel:kitchen")
    assert poor.value.code == "not_enough" and "3 more points" in poor.value.message
    house.service.set_done("dishes", True, WALL)
    view = house.service.redeem("film", "person_sam", "alex", "panel:kitchen")
    assert person(view, "person_sam")["points"] == 1
    spent = house.service.ledger("person_sam")[0]
    assert (spent["kind"], spent["points"], spent["approved_by"], spent["by"]) == (
        "reward",
        -3,
        "alex",
        "panel:kitchen",
    )
    assert house.fired[-1][0] == EVENT_REWARD and house.fired[-1][1]["points"] == 1
    with pytest.raises(ChoreError) as theirs:
        house.service.redeem("robins-treat", "person_sam", "alex", "panel:kitchen")
    assert theirs.value.code == "not_theirs"


def test_adjustments_are_entries_too(house) -> None:
    entry = house.service.adjust("local_robin", 10, "Birthday", "alex")
    assert (entry.kind, entry.approved_by, entry.label) == ("adjust", "alex", "Birthday")
    assert house.service.balances()["local_robin"] == 10


def test_a_long_ledger_folds_into_a_carried_balance(house, monkeypatch) -> None:
    monkeypatch.setattr(chore_store, "LEDGER_KEEP", 3)
    for points in (1, 2, 3, 4, 5):
        house.service.adjust("local_robin", points, "", "alex")
    entries, carried = house.service.store.ledger()
    assert len(entries) == 3 and carried == {"local_robin": 3}
    assert house.service.balances()["local_robin"] == 15


# --- Home Assistant -------------------------------------------------------------------------


def test_each_person_gets_a_points_and_a_chores_due_sensor(house) -> None:
    setup(house.service, chores=[chore("dishes", points=2), chore("homework")])
    house.service.set_done("dishes", True, WALL)
    messages = dict(house.ctx.mqtt.live["chores:sam"])
    points = json.loads(messages["homeassistant/sensor/hadash_chores_sam/points/config"])
    due = json.loads(messages["homeassistant/sensor/hadash_chores_sam/chores_due/config"])
    assert points["default_entity_id"] == "sensor.homeframe_sam_points"
    assert points["state_class"] == "total" and points["unit_of_measurement"] == "points"
    assert due["default_entity_id"] == "sensor.homeframe_sam_chores_due"
    assert messages["hadash/chores/sam/points/state"] == "2"
    assert messages["hadash/chores/sam/due/state"] == "1"
    assert json.loads(messages["hadash/chores/sam/due/attributes"])["chores"] == ["Homework"]
    # The kid profile with nothing to do still has a balance sensor at 0.
    assert dict(house.ctx.mqtt.live["chores:robin"])["hadash/chores/robin/points/state"] == "0"


def test_unchanged_sensors_are_not_resent_and_a_gone_person_is_retired(house) -> None:
    setup(house.service, chores=[chore("dishes")])
    sends = house.ctx.mqtt.sends
    house.service.refresh()
    assert house.ctx.mqtt.sends == sends
    house.ctx.people.delete("local_robin")
    house.service.refresh()
    assert "chores:robin" not in house.ctx.mqtt.live
    key, empties = house.ctx.mqtt.retired[-1]
    assert key == "chores:robin" and all(payload == "" for _topic, payload in empties)


def test_discovery_payloads_name_the_entity_ids_asked_for() -> None:
    messages = person_messages("hadash", slug="Alex Doe", name="Alex", points=5, due=0,
                               attributes={}, version="1")
    configs = [json.loads(p) for t, p in messages if t.endswith("/config")]
    assert [c["default_entity_id"] for c in configs] == [
        "sensor.homeframe_alex_doe_points", "sensor.homeframe_alex_doe_chores_due"]


def test_members_are_plain_records() -> None:
    member = Member(id="local_robin", name="Robin", entity_id="", kid=True)
    assert member.public()["local"] is True
