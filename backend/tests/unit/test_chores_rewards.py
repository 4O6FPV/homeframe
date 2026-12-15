"""What #136 adds to chores (chores/service.py): a goal with its progress,
streaks, chores that rotate on a schedule, and allowance wallets. A made-up
family: Alex (a grown-up in Home Assistant), Sam (a kid in Home Assistant)
and Robin (a kid profile). The clock is injected; nothing waits.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from homeframe.chores import store as chore_store
from homeframe.chores.model import (
    Chore,
    ChoreSetup,
    Reward,
    Routine,
    Schedule,
    StreakBonus,
    Wallet,
)
from homeframe.chores.service import Actor, ChoreError, ChoreService
from homeframe.core.locale import currency
from homeframe.models.appearance import Appearance
from homeframe.models.person import Person
from homeframe.storage.json_store import JsonStore
from homeframe.storage.people import PeopleStore

WALL = Actor(by="panel:kitchen")


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


class FakeStates:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.subscribed_entities: list[str] = []

    def get(self, entity_id: str):
        value = self.values.get(entity_id)
        return None if value is None else {"state": value, "attributes": {}}

    def get_many(self, ids):
        return {}


class FakeMqtt:
    def __init__(self) -> None:
        self.live: dict[str, list[tuple[str, str]]] = {}

    def publish_retained(self, key, build) -> None:
        self.live[key] = build("hadash")

    def retire_retained(self, key, build) -> None:
        self.live.pop(key, None)


def entity(name: str):
    return SimpleNamespace(domain="person", disabled=False, name=name)


@pytest.fixture
def house(tmp_path: Path):
    store = JsonStore(tmp_path / "store")
    people = PeopleStore(store, tmp_path / "people")
    people.save(Person(id="person_sam", entity_id="person.sam", kid=True))
    people.save(Person(id="local_robin", entity_id="", display_name="Robin", kid=True))
    ctx = SimpleNamespace(
        store=store,
        people=people,
        registry=SimpleNamespace(snapshot=SimpleNamespace(entities={
            "person.alex": entity("Alex"),
            "person.sam": entity("Sam"),
        })),
        states=FakeStates(),
        ha=SimpleNamespace(is_connected=False),
        mqtt=FakeMqtt(),
    )
    # Wednesday 4 November 2026, 16:00.
    clock = Clock(datetime(2026, 11, 4, 16, 0).astimezone())
    service = ChoreService(ctx, clock=clock)
    fired: list[tuple[str, dict]] = []
    service._fire = lambda event, data: fired.append((event, data))  # noqa: SLF001
    return SimpleNamespace(ctx=ctx, service=service, clock=clock, fired=fired)


def chore(id_: str, assignee: str = "local_robin", **kw) -> Chore:
    return Chore(
        id=id_, name=kw.pop("name", id_.replace("-", " ").title()), assignee=assignee, **kw
    )


def person(view: dict, person_id: str) -> dict:
    return next(p for p in view["people"] if p["id"] == person_id)


def next_day(house, days: int = 1) -> None:
    house.clock.at += timedelta(days=days)


FILM = Reward(id="film", name="Pick the film", cost=5)
PARK = Reward(id="park", name="Park trip", cost=50, people=["person_sam"])


# --- goals -----------------------------------------------------------------------


def test_a_chart_nobody_set_goals_up_for_says_nothing_of_them(house) -> None:
    house.service.save_setup(ChoreSetup(chores=[chore("dishes", points=2)], rewards=[FILM]))
    view = house.service.today()
    assert "goal" not in person(view, "local_robin")
    assert "pick_goals" not in view


def test_a_goal_shows_how_far_along_and_waits_once_reached(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes", points=2), chore("bins", points=3)],
                                  rewards=[FILM, PARK]))
    view = service.set_goal("local_robin", "film")
    assert view["pick_goals"] is True
    assert person(view, "local_robin")["goal"] == {
        "reward": "film", "name": "Pick the film", "cost": 5, "have": 0, "to_go": 5,
        "reached": False,
    }
    robin = person(service.set_done("dishes", True, WALL), "local_robin")
    assert (robin["goal"]["have"], robin["goal"]["to_go"], robin["goal"]["reached"]) == (
        2, 3, False)
    robin = person(service.set_done("bins", True, WALL), "local_robin")
    assert (robin["goal"]["to_go"], robin["goal"]["reached"]) == (0, True)
    # Reached is not spent: the points are all still there for the grown-up's approval.
    assert robin["points"] == 5
    # Home Assistant hears of it, on the chores sensor's attributes.
    attributes = next(json.loads(payload) for topic, payload in house.ctx.mqtt.live["chores:robin"]
                      if topic.endswith("/due/attributes"))
    assert (attributes["goal"], attributes["goal_cost"], attributes["goal_to_go"]) == (
        "Pick the film", 5, 0)


def test_home_assistant_hears_once_when_a_goal_is_reached(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes", points=2), chore("bins", points=3)],
                                  rewards=[FILM, PARK]))
    service.set_goal("local_robin", "film")
    service.set_done("dishes", True, WALL)
    assert not [e for e in house.fired if e[0] == "homeframe_goal_reached"]
    service.set_done("bins", True, WALL)
    service.refresh()
    goals = [data for event, data in house.fired if event == "homeframe_goal_reached"]
    assert goals == [{"person": "local_robin", "person_name": "Robin", "reward_id": "film",
                      "reward": "Pick the film", "cost": 5, "points": 5}]
    # Undone and done again: reached again, said again.
    service.set_done("bins", False, WALL)
    service.set_done("bins", True, WALL)
    assert len([e for e in house.fired if e[0] == "homeframe_goal_reached"]) == 2


def test_a_goal_reached_before_a_restart_is_not_said_again(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes", points=6)], rewards=[FILM]))
    service.set_goal("local_robin", "film")
    service.set_done("dishes", True, WALL)
    again = ChoreService(house.ctx, clock=house.clock)
    fired: list[tuple[str, dict]] = []
    again._fire = lambda event, data: fired.append((event, data))  # noqa: SLF001
    again.refresh()
    again.refresh()
    assert fired == []


def test_redeeming_the_goal_clears_it_and_another_reward_leaves_it(house) -> None:
    service = house.service
    other = Reward(id="treat", name="A treat", cost=1)
    service.save_setup(ChoreSetup(chores=[chore("dishes", points=6)], rewards=[FILM, other]))
    service.set_goal("local_robin", "film")
    service.set_done("dishes", True, WALL)
    view = service.redeem("treat", "local_robin", "alex", "user:alex")
    assert person(view, "local_robin")["goal"]["to_go"] == 0
    view = service.redeem("film", "local_robin", "alex", "user:alex")
    assert "goal" not in person(view, "local_robin")
    assert service.store.setup().goals == {}


def test_one_goal_at_a_time_and_it_can_change_or_go(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes", "person_sam")], rewards=[FILM, PARK]))
    service.set_goal("person_sam", "film")
    view = service.set_goal("person_sam", "park")
    assert person(view, "person_sam")["goal"]["reward"] == "park"
    assert service.store.setup().goals == {"person_sam": "park"}
    view = service.set_goal("person_sam", None)
    assert "goal" not in person(view, "person_sam")


def test_a_goal_has_to_be_a_reward_that_person_can_have(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes")], rewards=[FILM, PARK]))
    with pytest.raises(ChoreError) as refused:
        service.set_goal("local_robin", "park")
    assert refused.value.code == "not_theirs"
    with pytest.raises(ChoreError) as refused:
        service.set_goal("local_robin", "pony")
    assert refused.value.code == "no_reward"
    with pytest.raises(ChoreError) as refused:
        service.set_goal("person_nobody", "film")
    assert refused.value.code == "no_person"


def test_a_paused_reward_hides_the_goal_and_a_deleted_one_ends_it(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes")], rewards=[FILM]))
    service.set_goal("local_robin", "film")
    setup = service.store.setup()
    setup.rewards = [FILM.model_copy(update={"active": False})]
    service.save_setup(setup)
    assert "goal" not in person(service.today(), "local_robin")
    assert service.store.setup().goals == {"local_robin": "film"}
    setup = service.store.setup()
    setup.rewards = []
    service.save_setup(setup)
    assert service.store.setup().goals == {}


def test_a_setup_written_before_goals_reads_as_it_was(house) -> None:
    """The record an older version wrote has none of the new keys."""
    col = house.service.store._col  # noqa: SLF001
    col.put(chore_store.SETUP_ID, {
        "chores": [{"id": "dishes", "name": "Dishes", "assignee": "local_robin", "points": 2,
                    "rotation": ["local_robin", "person_sam"]}],
        "routines": [], "rewards": [{"id": "film", "name": "Pick the film", "cost": 5}],
        "unlocks": [], "pets": [], "offer_away": False,
    })
    setup = house.service.store.setup()
    assert (setup.offer_away, setup.goals, setup.pick_goals) == (False, {}, False)
    assert [c.id for c in setup.chores] == ["dishes"] and setup.rewards[0].cost == 5
    view = house.service.today()
    assert set(person(view, "local_robin")) == {
        "id", "name", "kid", "photo_url", "crop", "local", "colour", "sensor", "points",
        "chores", "routines", "due", "missed_yesterday", "away", "grabs", "unlocks",
    }
    assert set(view) == {"date", "people", "rewards", "pets"}


# --- streaks ---------------------------------------------------------------------


def daily(service: ChoreService, **more) -> None:
    # Streaks show only in a house that turned them on; most tests here did.
    more.setdefault("streaks", True)
    service.save_setup(ChoreSetup(chores=[chore("dishes")], **more))


def do_days(house, count: int, chore_id: str = "dishes") -> None:
    """Tick the chore today and on each day after, ending on the last of them."""
    for index in range(count):
        if index:
            next_day(house)
        house.service.set_done(chore_id, True, WALL)


def streak_of(house, person_id: str = "local_robin") -> dict:
    return house.service.streaks()[person_id]


def test_days_in_a_row_count_and_show_from_the_second(house) -> None:
    service = house.service
    daily(service)
    # One day is not a streak yet.
    assert "streak" not in person(service.set_done("dishes", True, WALL), "local_robin")
    next_day(house)
    assert "streak" not in person(service.today(), "local_robin")
    robin = person(service.set_done("dishes", True, WALL), "local_robin")
    assert robin["streak"] == {"days": 2, "best": 2}
    # Taking today's tick back takes today back, and nothing else.
    assert "streak" not in person(service.set_done("dishes", False, WALL), "local_robin")
    service.set_done("dishes", True, WALL)
    next_day(house)
    # A new day, nothing ticked yet: the streak stands at what is behind them.
    assert person(service.today(), "local_robin")["streak"] == {"days": 2, "best": 2}
    attributes = next(json.loads(payload) for topic, payload in house.ctx.mqtt.live["chores:robin"]
                      if topic.endswith("/due/attributes"))
    assert attributes["streak"] == 2


def test_a_day_with_nothing_due_neither_breaks_nor_extends(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(
        streaks=True, chores=[chore("dishes", schedule=Schedule(kind="weekdays"))]))
    do_days(house, 3)  # Wednesday, Thursday, Friday
    next_day(house, 3)  # the weekend had nothing on it; this is Monday
    assert house.clock.at.weekday() == 0
    assert person(service.today(), "local_robin")["streak"]["days"] == 3
    assert person(service.set_done("dishes", True, WALL), "local_robin")["streak"]["days"] == 4


def test_a_missed_day_is_a_quiet_reset(house) -> None:
    service = house.service
    daily(service)
    do_days(house, 3)
    next_day(house, 2)  # one whole day went by with the dishes not done
    view = service.today()
    assert "streak" not in person(view, "local_robin")
    # Nothing is taken away and nothing is said: the ledger holds the three ticks only.
    assert [(e["kind"], e["points"]) for e in service.ledger()] == [("chore", 1)] * 3
    assert service.balances()["local_robin"] == 3
    assert (streak_of(house)["days"], streak_of(house)["best"]) == (0, 3)
    # And it starts again from the next day done.
    do_days(house, 2)
    assert person(service.today(), "local_robin")["streak"] == {"days": 2, "best": 3}


def test_an_unfinished_routine_is_something_left_undone(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(
        chores=[chore("dishes")],
        routines=[Routine(id="bedtime", name="Bedtime", person="local_robin", steps=["Teeth"])],
    ))
    service.set_done("dishes", True, WALL)
    service.set_step("bedtime", 0, True, WALL)
    next_day(house)
    service.set_done("dishes", True, WALL)
    assert streak_of(house)["days"] == 1  # today is not whole until the routine is done
    next_day(house)
    assert streak_of(house)["days"] == 0


def test_a_day_off_from_a_parent_keeps_the_streak(house) -> None:
    service = house.service
    daily(service)
    do_days(house, 2)
    next_day(house)
    assert service.grant_skip("local_robin", "today") == {"days": 2, "best": 2, "day_off": True}
    assert person(service.today(), "local_robin")["streak"]["day_off"] is True
    next_day(house)  # the day off went by with nothing done
    assert person(service.today(), "local_robin")["streak"] == {"days": 2, "best": 2}
    # A day off that is done anyway still counts.
    service.grant_skip("local_robin", "today")
    assert person(service.set_done("dishes", True, WALL), "local_robin")["streak"]["days"] == 3
    # Today's can be taken back; the past cannot be rewritten.
    assert "day_off" not in service.grant_skip("local_robin", "today", on=False)
    with pytest.raises(ChoreError) as refused:
        service.grant_skip("person_nobody", "today")
    assert refused.value.code == "no_person"


def test_a_day_off_for_yesterday_puts_back_a_streak_that_broke(house) -> None:
    service = house.service
    daily(service, streak_bonuses=[StreakBonus(days=2, points=5)])
    do_days(house, 3)
    next_day(house, 2)  # yesterday was missed: they were ill and nobody said
    assert streak_of(house) == {"days": 0, "best": 3, "restorable": 3,
                                "next": {"days": 2, "points": 5}}
    assert service.grant_skip("local_robin", "yesterday")["days"] == 3
    assert person(service.today(), "local_robin")["streak"] == {"days": 3, "best": 3}
    with pytest.raises(ChoreError) as refused:
        service.grant_skip("local_robin", "yesterday", on=False)
    assert refused.value.code == "too_late"
    # The two-day bonus was paid once, the first time round, and not again.
    do_days(house, 2)
    next_day(house)
    assert [e["points"] for e in service.ledger() if e["kind"] == "streak"] == [5]


def test_a_milestone_pays_bonus_points_once_the_day_is_over(house) -> None:
    service = house.service
    daily(service, streak_bonuses=[StreakBonus(days=5, points=10), StreakBonus(days=2, points=5)])
    assert [b.days for b in service.store.setup().streak_bonuses] == [2, 5]
    do_days(house, 2)
    robin = person(service.today(), "local_robin")
    # Not yet: a tick can still be taken back today.
    assert (robin["points"], robin["streak"]["next"]) == (2, {"days": 5, "points": 10})
    next_day(house)
    assert person(service.today(), "local_robin")["points"] == 7
    bonus = next(e for e in service.ledger() if e["kind"] == "streak")
    assert (bonus["points"], bonus["label"], bonus["by"]) == (5, "2 days in a row", "server")
    # A streak that breaks and gets there again earns it again.
    next_day(house, 2)
    do_days(house, 2)
    next_day(house)
    service.today()
    assert [e["points"] for e in service.ledger() if e["kind"] == "streak"] == [5, 5]


def test_no_streaks_and_no_milestones_until_a_parent_turns_them_on(house) -> None:
    service = house.service
    assert ChoreSetup().streak_bonuses == [] and ChoreSetup().streaks is False
    service.save_setup(ChoreSetup(chores=[chore("dishes")]))
    do_days(house, 3)
    next_day(house)
    assert "streak" not in person(service.today(), "local_robin")
    assert service.balances()["local_robin"] == 3
    assert not any("streak" in json.loads(payload)
                   for topic, payload in house.ctx.mqtt.live["chores:robin"]
                   if topic.endswith("/due/attributes"))
    # Still counted, so turning them on shows what was done.
    assert streak_of(house)["days"] == 3
    service.save_setup(ChoreSetup(chores=[chore("dishes")], streaks=True))
    assert person(service.today(), "local_robin")["streak"]["days"] == 3
    with pytest.raises(ValueError, match="one bonus"):
        ChoreSetup(streak_bonuses=[StreakBonus(days=3, points=1), StreakBonus(days=3, points=2)])


def test_the_days_an_older_record_holds_are_counted_once_without_a_bonus(house) -> None:
    """A record from before streaks: the family's streak starts from what they did."""
    service = house.service
    daily(service, streak_bonuses=[StreakBonus(days=2, points=5)])
    tick = {"at": "2026-11-02T17:00:00+00:00", "by": "panel:kitchen", "entry": None,
            "person": "local_robin"}
    day = {"done": {"dishes": tick}, "steps": {}, "routines_done": {}, "missed": []}
    service.store._col.put(chore_store.DAYS_ID, {  # noqa: SLF001
        "rolled": "2026-11-04", "days": {"2026-11-02": day, "2026-11-03": day}, "closed": {},
    })
    assert person(service.today(), "local_robin")["streak"] == {"days": 2, "best": 2}
    assert service.ledger() == []
    stored = service.store._col.get(chore_store.DAYS_ID)  # noqa: SLF001
    assert stored["streaks"]["local_robin"]["count"] == 2
    # What the record already held is as it was.
    assert stored["days"]["2026-11-03"]["done"]["dishes"] == tick


def test_a_parent_sets_a_streak_by_hand(house) -> None:
    service = house.service
    daily(service, streak_bonuses=[StreakBonus(days=5, points=10), StreakBonus(days=7, points=3)])
    assert service.set_streak("local_robin", 6) == {
        "days": 6, "best": 6, "next": {"days": 7, "points": 3}}
    service.set_done("dishes", True, WALL)
    next_day(house)
    service.today()
    # Seven now: its bonus lands; the five-day one, already behind them, does not.
    assert [e["points"] for e in service.ledger() if e["kind"] == "streak"] == [3]


# --- rotations -------------------------------------------------------------------

ROUND = ["local_robin", "person_sam"]


def turn_of(house, chore_id: str = "bins") -> str:
    """Whose chart the chore is on today."""
    view = house.service.today()
    return next(p["id"] for p in view["people"] if any(c["id"] == chore_id for c in p["chores"]))


def row_of(house, chore_id: str = "bins") -> dict:
    view = house.service.today()
    return next(c for p in view["people"] for c in p["chores"] if c["id"] == chore_id)


def test_a_rotation_written_before_schedules_still_moves_on_when_done(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=ROUND)]))
    assert (service.store.setup().chores[0].rotate, service.store.setup().chores[0].skip_away) == (
        "done", False)
    assert turn_of(house) == "local_robin"
    next_day(house)  # not done: a missed turn is still that person's
    assert turn_of(house) == "local_robin"
    service.set_done("bins", True, WALL)
    next_day(house)
    assert turn_of(house) == "person_sam"
    # Taking a tick back gives the turn back, for a tick made before this too.
    service.set_done("bins", True, WALL)
    days = service.store.days()
    del days["days"][house.clock.at.date().isoformat()]["done"]["bins"]["turn_was"]
    service.store.save_days(days)
    service.set_done("bins", False, WALL)
    assert turn_of(house) == "person_sam"


def test_a_chore_can_go_round_by_the_day_done_or_not(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=ROUND, rotate="daily")]))
    assert turn_of(house) == "local_robin"
    service.set_done("bins", True, WALL)
    assert turn_of(house) == "local_robin"  # done today is still today's
    next_day(house)
    assert turn_of(house) == "person_sam"
    next_day(house)  # Sam's day went by undone: it is not owed, the turn moves on
    assert turn_of(house) == "local_robin"
    stamp = (house.clock.at - timedelta(days=1)).date().isoformat()
    yesterday = service.store.days()["days"][stamp]
    assert yesterday["missed_by"] == {"bins": "person_sam"}


def test_a_daily_rotation_only_moves_on_days_the_chore_is_on(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[
        chore("bins", rotation=ROUND, rotate="daily", schedule=Schedule(kind="weekdays"))]))
    next_day(house, 2)  # Friday: Wednesday and Thursday each moved it on
    assert turn_of(house) == "local_robin"
    next_day(house, 3)  # Monday: Friday moved it on, the weekend did not
    assert turn_of(house) == "person_sam"


def test_a_chore_can_go_round_by_the_week(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=ROUND, rotate="weekly")]))
    service.set_done("bins", True, WALL)
    next_day(house, 4)  # Sunday
    assert house.clock.at.weekday() == 6 and turn_of(house) == "local_robin"
    next_day(house)  # Monday
    assert turn_of(house) == "person_sam"
    next_day(house, 7)
    assert turn_of(house) == "local_robin"
    # The calendar feed says whose week each day is.
    ahead = [(e["day"], e["person"]) for e in service.upcoming(9)]
    assert ahead[0] == ("2026-11-16", "local_robin") and ahead[6] == ("2026-11-22", "local_robin")
    assert ahead[7] == ("2026-11-23", "person_sam")


def test_the_chart_says_who_is_next(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=ROUND), chore("dishes")]))
    assert row_of(house)["turn"] == {"next_name": "Sam"}
    assert "turn" not in row_of(house, "dishes")
    assert service.turns() == {"bins": {"person": "local_robin", "next": "person_sam",
                                        "next_name": "Sam"}}
    service.set_done("bins", True, WALL)
    assert row_of(house)["turn"] == {}


def test_a_parent_swaps_one_turn_and_the_order_carries_on(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=ROUND, rotate="daily")]))
    turn = service.set_turn("bins", "person_sam")
    assert turn == {"person": "person_sam", "next": "local_robin", "next_name": "Robin",
                    "swapped": True}
    assert turn_of(house) == "person_sam" and row_of(house)["turn"]["swapped"] is True
    next_day(house)  # a trade: Robin takes what would have been Sam's
    assert turn_of(house) == "local_robin" and row_of(house)["turn"]["swapped"] is True
    next_day(house)  # and then the usual order
    assert turn_of(house) == "local_robin" and "swapped" not in row_of(house)["turn"]
    next_day(house)
    assert turn_of(house) == "person_sam"


def test_an_override_without_a_trade_and_putting_the_order_back(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=ROUND)]))
    service.set_turn("bins", "person_sam", trade=False)
    assert turn_of(house) == "person_sam"
    service.set_done("bins", True, WALL)
    # Undoing the tick gives the swapped turn back as it was.
    service.set_done("bins", False, WALL)
    assert turn_of(house) == "person_sam" and row_of(house)["turn"]["swapped"] is True
    service.set_done("bins", True, WALL)
    next_day(house)
    assert turn_of(house) == "person_sam"  # Sam's own turn: nothing was traded
    assert service.set_turn("bins", "local_robin")["swapped"] is True
    assert "swapped" not in service.set_turn("bins", None)
    assert turn_of(house) == "person_sam"
    with pytest.raises(ChoreError) as refused:
        service.set_turn("bins", "person_alex")
    assert refused.value.code == "not_in_rotation"
    with pytest.raises(ChoreError) as refused:
        service.set_turn("nope", "person_sam")
    assert refused.value.code == "no_chore"
    service.save_setup(ChoreSetup(chores=[chore("bins")]))
    with pytest.raises(ChoreError) as refused:
        service.set_turn("bins", "local_robin")
    assert refused.value.code == "no_rotation"


def test_changing_who_it_goes_round_drops_a_turn_given_away(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=ROUND)]))
    service.set_turn("bins", "person_sam")
    assert service.store.days()["swaps"] == {"bins": {"0": "person_sam", "1": "local_robin"}}
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=[*ROUND, "person_alex"])]))
    assert service.store.days()["swaps"] == {}


def test_someone_away_is_passed_over_and_keeps_their_place(house) -> None:
    service = house.service
    order = ["person_sam", "local_robin", "person_alex"]
    service.save_setup(ChoreSetup(
        chores=[chore("bins", rotation=order, rotate="daily", skip_away=True)], offer_away=False))
    house.ctx.states.values["person.sam"] = "not_home"
    assert turn_of(house) == "local_robin"
    assert row_of(house)["turn"] == {"next_name": "Alex", "away_name": "Sam"}
    next_day(house)  # Robin stood in: Alex is next, not Robin again
    assert turn_of(house) == "person_alex"
    next_day(house)  # round to Sam's place, still away: Robin, the next in order
    assert turn_of(house) == "local_robin"
    house.ctx.states.values["person.sam"] = "home"
    assert turn_of(house) == "person_sam"  # back, and in the place they always had


def test_without_skipping_an_away_person_s_turn_stays_theirs(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=["person_sam", "local_robin"])]))
    house.ctx.states.values["person.sam"] = "not_home"
    assert turn_of(house) == "person_sam"
    # Everybody away: nobody to pass it to, so it stays where it was.
    service.save_setup(ChoreSetup(chores=[
        chore("bins", rotation=["person_sam", "person_alex"], skip_away=True)]))
    house.ctx.states.values["person.alex"] = "not_home"
    assert turn_of(house) == "person_sam"


# --- away days and swaps ----------------------------------------------------------

THREE = ["local_robin", "person_sam", "person_alex"]


def walk(house, days: int, chore_id: str = "bins") -> list[str]:
    """Whose turn it is on each of `days` days from today, day by day: the
    rotation as it really goes, to set beside what `upcoming` foretold."""
    out = []
    for n in range(days):
        if n:
            next_day(house)
        out.append(turn_of(house, chore_id))
    return out


def foretold(house, days: int, chore_id: str = "bins") -> list[str | None]:
    return [e["person"] for e in house.service.upcoming(days) if e["id"] == chore_id]


def test_a_daily_rotation_passes_over_a_marked_away_day_and_carries_on(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=THREE, rotate="daily")],
                                  offer_away=False))
    # Sam is at a grandparent's on Thursday and Friday (5 and 6 November).
    assert service.set_away("person_sam", ["2026-11-06", "2026-11-05"]) == [
        "2026-11-05", "2026-11-06"]
    assert service.away_days() == {"person_sam": ["2026-11-05", "2026-11-06"]}
    ahead = foretold(house, 6)
    # Wed Robin; Thu would be Sam's: Alex, the next, takes it; Fri Robin after
    # Alex; Sat Sam is back, in the place he always had; then Alex, Robin.
    assert ahead == ["local_robin", "person_alex", "local_robin", "person_sam",
                     "person_alex", "local_robin"]
    assert walk(house, 6) == ahead
    # Days that are over are no longer listed.
    assert service.away_days() == {}


def test_a_marked_away_day_is_said_on_the_chart_and_in_the_history(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=THREE, rotate="daily")],
                                  offer_away=False))
    next_day(house)  # Thursday: Sam's turn
    service.set_away("person_sam", ["2026-11-05"])
    view = service.today()
    assert person(view, "person_sam")["away"] is True
    row = row_of(house)
    assert row["turn"]["away_name"] == "Sam" and turn_of(house) == "person_alex"
    assert [p["id"] for p in row["swap_with"]] == ["local_robin", "person_sam"]
    service.set_done("bins", True, WALL)
    line = service.history(chore="bins")[0]
    assert (line["person"], line["for"], line["why"], line["for_name"]) == (
        "person_alex", "person_sam", "away", "Sam")
    # A done chore offers no swap.
    assert "swap_with" not in row_of(house)


def test_a_swap_trades_two_turns_and_the_history_says_so(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=THREE, rotate="daily")]))
    service.set_turn("bins", "person_alex")  # Robin's Wednesday for Alex's Friday
    assert foretold(house, 4) == ["person_alex", "person_sam", "local_robin", "local_robin"]
    service.set_done("bins", True, WALL)
    line = service.history(chore="bins")[0]
    assert (line["person"], line["for"], line["why"]) == ("person_alex", "local_robin", "swap")
    assert walk(house, 4) == ["person_alex", "person_sam", "local_robin", "local_robin"]
    next_day(house)  # the swap is used up: the usual order again
    assert turn_of(house) == "person_sam"


def test_a_swap_and_an_away_day_together_foretell_what_happens(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=THREE, rotate="daily")],
                                  offer_away=False))
    service.set_turn("bins", "person_sam")  # Robin and Sam trade
    service.set_away("person_alex", ["2026-11-06"])  # and Alex is out on Friday
    ahead = foretold(house, 7)
    # Wed Sam (the trade), Thu Robin (Sam's turn, traded back), Fri Robin
    # again (Alex away, Robin is next), then the usual order from Sam.
    assert ahead == ["person_sam", "local_robin", "local_robin", "person_sam",
                     "person_alex", "local_robin", "person_sam"]
    assert walk(house, 7) == ahead


def test_a_weekly_turn_is_its_holder_s_week_whoever_covers_a_day(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=THREE, rotate="weekly")],
                                  offer_away=False))
    # Robin's week; Robin is away Saturday and Sunday (7 and 8 November).
    service.set_away("local_robin", ["2026-11-07", "2026-11-08"])
    ahead = foretold(house, 6)
    assert ahead == ["local_robin", "local_robin", "local_robin", "person_sam",
                     "person_sam", "person_sam"]
    assert walk(house, 6) == ahead
    # Monday: Sam's own week, not lost for covering the weekend.
    assert turn_of(house) == "person_sam"


def test_away_days_need_a_person_and_a_day_from_today_on(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=THREE, rotate="daily")]))
    for who, stamps, code in (("person_nobody", [], "no_person"),
                              ("person_sam", ["2026-11-03"], "past_day"),
                              ("person_sam", ["tomorrow"], "bad_day"),
                              ("person_sam", ["2028-01-01"], "far_day")):
        with pytest.raises(ChoreError) as refused:
            service.set_away(who, stamps)
        assert refused.value.code == code
    service.set_away("person_sam", ["2026-11-04"])
    next_day(house)
    # A day already over is kept (it was counted); a new list replaces the rest.
    service.set_away("person_sam", ["2026-11-09"])
    assert service.store.days()["away"]["person_sam"] == ["2026-11-04", "2026-11-09"]
    service.set_away("person_sam", [])
    assert service.away_days() == {}


def test_a_marked_away_day_does_not_break_a_streak(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes")], streaks=True))
    service.set_done("dishes", True, WALL)
    next_day(house)
    service.set_done("dishes", True, WALL)
    service.set_away("local_robin", ["2026-11-06"])
    next_day(house)  # Friday: away, nothing done
    assert service.streaks()["local_robin"]["day_off"] is True
    next_day(house)
    assert service.streaks()["local_robin"]["days"] == 2


def test_history_says_who_did_it_when_and_forgets_a_tick_taken_back(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("bins", rotation=ROUND, points=0)]))
    service.set_done("bins", True, WALL)
    next_day(house)
    service.set_done("bins", True, WALL)
    lines = service.history(chore="bins")
    # Newest first, and a chore with no points has a history all the same.
    assert [line["person"] for line in lines] == ["person_sam", "local_robin"]
    assert lines[1]["person_name"] == "Robin"
    assert [line["chore"] for line in service.history(person="local_robin")] == ["bins"]
    service.set_done("bins", False, WALL)
    assert [line["person"] for line in service.history(chore="bins")] == ["local_robin"]


def test_history_starts_from_the_days_already_held(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes")]))
    service.set_done("dishes", True, WALL)
    # A house from before the history: only the days record has the tick.
    service.store._col.delete("chores_history")  # noqa: SLF001
    assert service.store.history() is None
    assert [line["chore"] for line in service.history()] == ["dishes"]
    assert service.store.history() is not None


# --- allowance wallets -----------------------------------------------------------


def owed(house, person_id: str = "local_robin") -> int:
    return house.service.wallet_ledger()["owed"].get(person_id, 0)


def lines(house) -> list[tuple[str, int]]:
    """The wallets' ledger, oldest first: (kind, amount)."""
    return [(e["kind"], e["amount"]) for e in reversed(house.service.wallet_ledger()["entries"])]


def test_no_wallets_until_a_parent_makes_one(house) -> None:
    service = house.service
    daily(service)
    assert ChoreSetup().wallets == [] and ChoreSetup().wallets_on_walls is False
    assert "wallets" not in service.today()
    assert service.wallets() == {"currency": "USD", "wallets": {}}
    next_day(house, 9)
    service.today()
    assert service.wallet_ledger()["entries"] == []


def test_the_currency_is_the_house_s_language_unless_the_house_says(house) -> None:
    assert currency(None) == "USD"
    assert currency(Appearance(locale="en-GB")) == "GBP"
    assert currency(Appearance(locale="en-US")) == "USD"
    assert currency(Appearance(locale="auto")) == "USD"
    assert currency(Appearance(locale="ar")) == "USD"
    assert currency(Appearance(locale="en-GB"), "EUR") == "EUR"
    house.ctx.appearance = SimpleNamespace(get=lambda: Appearance(locale="en-GB"))
    assert house.service.wallets()["currency"] == "GBP"
    house.service.save_setup(ChoreSetup(currency="CAD"))
    assert house.service.wallets()["currency"] == "CAD"
    with pytest.raises(ValueError):
        ChoreSetup(currency="dollars")


def test_a_weekly_allowance_lands_by_itself_once(house) -> None:
    service = house.service
    daily(service)
    # Saturdays; the clock starts on a Wednesday.
    service.save_wallet(Wallet(person="local_robin", allowance=500, day=5), "local_robin")
    assert service.today()["wallets"] is True
    next_day(house, 2)  # Friday
    service.today()
    assert owed(house) == 0
    next_day(house)  # Saturday
    service.today()
    service.today()
    entry = service.wallet_ledger()["entries"][0]
    assert (entry["kind"], entry["amount"], entry["note"], entry["by"], entry["day"]) == (
        "allowance", 500, "Weekly allowance", "server", "2026-11-07")
    assert owed(house) == 500
    # A restart on pay day pays nothing twice.
    again = ChoreService(house.ctx, clock=house.clock)
    again.today()
    assert owed(house) == 500
    next_day(house, 7)
    service.today()
    assert lines(house) == [("allowance", 500), ("allowance", 500)]
    assert service.wallets() == {"currency": "USD", "wallets": {
        "local_robin": {"balance": 1000, "point_value": 0}}}


def test_a_wallet_made_on_pay_day_waits_for_the_next_one(house) -> None:
    service = house.service
    daily(service)
    service.save_wallet(Wallet(person="local_robin", allowance=500, day=2), "local_robin")
    service.today()
    assert owed(house) == 0  # Wednesday, the day it was made
    next_day(house, 7)
    service.today()
    assert owed(house) == 500


def test_a_monthly_allowance_lands_on_its_day_of_the_month(house) -> None:
    service = house.service
    daily(service)
    service.save_wallet(
        Wallet(person="local_robin", allowance=2000, every="monthly", day=10), "local_robin")
    next_day(house, 5)  # the 9th
    service.today()
    assert owed(house) == 0
    next_day(house)
    service.today()
    entry = service.wallet_ledger()["entries"][0]
    assert (entry["amount"], entry["note"], entry["day"]) == (2000, "Monthly allowance",
                                                             "2026-11-10")
    with pytest.raises(ValueError, match="1 to 28"):
        Wallet(person="local_robin", every="monthly", day=0)
    with pytest.raises(ValueError, match="Sunday"):
        Wallet(person="local_robin", every="weekly", day=7)


def test_an_allowance_can_wait_on_a_share_of_the_chores(house) -> None:
    service = house.service
    daily(service)
    service.save_wallet(
        Wallet(person="local_robin", allowance=500, day=5, needs_share=60), "local_robin")
    service.set_done("dishes", True, WALL)  # Wednesday: done. Thursday and Friday: not.
    next_day(house, 3)
    service.today()
    entry = service.wallet_ledger()["entries"][0]
    # Written down for the parents as nothing added; one of three is under 60%.
    assert (entry["kind"], entry["amount"]) == ("allowance", 0)
    assert entry["note"] == "Allowance not added: 1 of 3 done, 60% needed"
    assert owed(house) == 0
    # The count starts again: five of the next seven is enough.
    for index in range(7):
        if index < 5:
            service.set_done("dishes", True, WALL)
        next_day(house)
    service.today()
    assert lines(house) == [("allowance", 0), ("allowance", 500)]


def test_a_week_with_nothing_due_still_gets_its_allowance(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes", "person_sam")]))
    service.save_wallet(
        Wallet(person="local_robin", allowance=300, day=5, needs_share=100), "local_robin")
    next_day(house, 3)
    service.today()
    assert owed(house) == 300


def test_points_trade_for_money_at_the_parent_s_rate(house) -> None:
    service = house.service
    service.save_setup(ChoreSetup(chores=[chore("dishes", points=12)]))
    service.set_done("dishes", True, WALL)
    with pytest.raises(ChoreError) as refused:
        service.wallet_convert("local_robin", 5, "alex")
    assert refused.value.code == "no_wallet"
    service.save_wallet(Wallet(person="local_robin"), "local_robin")
    with pytest.raises(ChoreError) as refused:
        service.wallet_convert("local_robin", 5, "alex")
    assert refused.value.code == "no_rate"
    service.save_wallet(Wallet(person="local_robin", point_value=25), "local_robin")
    with pytest.raises(ChoreError) as refused:
        service.wallet_convert("local_robin", 13, "alex")
    assert refused.value.code == "not_enough"
    entry = service.wallet_convert("local_robin", 10, "alex")
    assert (entry.kind, entry.amount, entry.points, entry.by) == ("earned", 250, 10, "user:alex")
    assert service.balances()["local_robin"] == 2
    spent = service.ledger()[0]
    assert (spent["kind"], spent["points"], spent["approved_by"]) == ("convert", -10, "alex")
    assert owed(house) == 250


def test_paid_out_zeroes_what_is_owed_with_a_record(house) -> None:
    service = house.service
    daily(service)
    service.save_wallet(Wallet(person="local_robin"), "local_robin")
    with pytest.raises(ChoreError) as refused:
        service.wallet_payout("local_robin", "", "alex")
    assert refused.value.code == "nothing_owed"
    service.wallet_adjust("local_robin", 1250, "Birthday money", "alex")
    service.wallet_adjust("local_robin", -200, "Lost library book", "alex")
    paid = service.wallet_payout("local_robin", "Cash, Saturday", "alex")
    assert (paid.kind, paid.amount, paid.note, paid.by) == (
        "payout", -1050, "Cash, Saturday", "user:alex")
    assert owed(house) == 0
    assert [(e["kind"], e["amount"], e["note"]) for e in service.wallet_ledger()["entries"]] == [
        ("payout", -1050, "Cash, Saturday"),
        ("adjust", -200, "Lost library book"),
        ("adjust", 1250, "Birthday money"),
    ]
    with pytest.raises(ChoreError) as refused:
        service.wallet_adjust("person_nobody", 100, "x", "alex")
    assert refused.value.code == "no_person"
    # One person's ledger, and what is owed after the wallet is taken away.
    service.wallet_adjust("local_robin", 300, "Found it", "alex")
    service.save_wallet(None, "local_robin")
    assert service.wallets()["wallets"] == {}
    assert service.wallet_ledger("person_sam")["entries"] == []
    assert service.wallet_payout("local_robin", "", "alex").amount == -300


def test_each_person_sees_only_what_the_caller_lets_them(house) -> None:
    service = house.service
    daily(service)
    service.save_wallet(Wallet(person="local_robin"), "local_robin")
    service.save_wallet(Wallet(person="person_sam", active=False), "person_sam")
    service.wallet_adjust("local_robin", 400, "Start", "alex")
    service.wallet_adjust("person_sam", 900, "Start", "alex")
    assert service.wallets()["wallets"] == {"local_robin": {"balance": 400, "point_value": 0}}
    assert service.wallets(only="person_sam")["wallets"] == {}
    assert service.wallets(only="local_robin")["wallets"] == {
        "local_robin": {"balance": 400, "point_value": 0}}
    # The chart itself, and what Home Assistant is told, carry no money.
    view = service.today()
    assert "wallet" not in person(view, "local_robin") and "balance" not in str(view)
    assert not any("400" in payload for _topic, payload in house.ctx.mqtt.live["chores:robin"])
    with pytest.raises(ValueError, match="one wallet"):
        ChoreSetup(wallets=[Wallet(person="local_robin"), Wallet(person="local_robin")])


def test_a_long_wallet_ledger_folds_into_a_carried_balance(house, monkeypatch) -> None:
    monkeypatch.setattr(chore_store, "WALLET_KEEP", 3)
    service = house.service
    daily(service)
    for n in range(5):
        service.wallet_adjust("local_robin", 100, f"Gift {n}", "alex")
    record = service.store._col.get(chore_store.WALLETS_ID)  # noqa: SLF001
    assert len(record["entries"]) == 3 and record["carried"] == {"local_robin": 200}
    assert owed(house) == 500
