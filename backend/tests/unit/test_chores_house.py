"""Chores the house knows about (#145, chores/house.py and chores/service.py):
a sensor makes a chore for whoever's turn it is, finishing the day's chores
switches something on, an away person's chore is up for grabs, and pets are
fed once. A made-up family: Alex (a grown-up), Sam (a kid, in Home Assistant)
and Robin (a kid profile). The clock is injected; Home Assistant is a list of
the calls it was sent.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from homeframe.chores import house
from homeframe.chores.model import (
    Chore,
    ChoreSetup,
    Pet,
    Routine,
    Schedule,
    Trigger,
    Unlock,
    Window,
)
from homeframe.chores.publish import EVENT_FED, EVENT_OPENED, EVENT_UNLOCK
from homeframe.chores.service import Actor, ChoreError, ChoreService
from homeframe.models.person import Person
from homeframe.storage.json_store import JsonStore
from homeframe.storage.people import PeopleStore

WALL = Actor(by="panel:kitchen")
DISHWASHER = "sensor.dishwasher_status"
SCREEN_TIME = "input_boolean.screen_time"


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


class FakeServices:
    """The service funnel: what was called, and whether Home Assistant took it."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, str]] = []
        self.ok = True

    async def call(self, domain, service, *, target=None, caller="unknown", **_more):
        self.calls.append((domain, service, target["entity_id"], caller))
        return SimpleNamespace(ok=self.ok, error=None if self.ok else "offline")


class FakeAudit:
    def __init__(self) -> None:
        self.records: list[dict] = []

    def record(self, **fields) -> None:
        self.records.append(fields)


def entity(entity_id: str, name: str, **more):
    return SimpleNamespace(domain=entity_id.split(".")[0], disabled=False, name=name, **more)


@pytest.fixture
def home(tmp_path: Path):
    store = JsonStore(tmp_path / "store")
    people = PeopleStore(store, tmp_path / "people")
    people.save(Person(id="person_sam", entity_id="person.sam", kid=True))
    people.save(Person(id="local_robin", entity_id="", display_name="Robin", kid=True))
    entities = {
        "person.alex": entity("person.alex", "Alex"),
        "person.sam": entity("person.sam", "Sam"),
        DISHWASHER: entity(DISHWASHER, "Dishwasher"),
        SCREEN_TIME: entity(SCREEN_TIME, "Screen time"),
        "switch.tv_plug": entity("switch.tv_plug", "TV plug"),
        "switch.side_relay": entity("switch.side_relay", "Garage door opener"),
    }
    ctx = SimpleNamespace(
        store=store,
        people=people,
        registry=SimpleNamespace(snapshot=SimpleNamespace(entities=entities)),
        states=FakeStates(),
        ha=SimpleNamespace(is_connected=False),
        mqtt=None,
        services=FakeServices(),
        audit=FakeAudit(),
    )
    # Wednesday 4 November 2026, 16:00.
    clock = Clock(datetime(2026, 11, 4, 16, 0).astimezone())
    service = ChoreService(ctx, clock=clock)
    fired: list[tuple[str, dict]] = []
    service._fire = lambda event, data: fired.append((event, data))  # noqa: SLF001
    return SimpleNamespace(ctx=ctx, service=service, clock=clock, fired=fired,
                           entities=entities)


def chore(id_: str, assignee: str = "person_sam", **kw) -> Chore:
    return Chore(
        id=id_, name=kw.pop("name", id_.replace("-", " ").title()), assignee=assignee, **kw
    )


def dishwasher(**kw) -> Chore:
    return chore(
        "dishwasher", name="Empty the dishwasher", points=2,
        rotation=["person_sam", "local_robin"],
        trigger=Trigger(entity_id=DISHWASHER, to=["Clean"]), **kw,
    )


def house_members(home) -> list:
    from homeframe.chores.household import household

    return household(home.ctx)


def person(view: dict, person_id: str) -> dict:
    return next(p for p in view["people"] if p["id"] == person_id)


def names(view: dict, person_id: str) -> list[str]:
    return [c["id"] for c in person(view, person_id)["chores"]]


async def settled() -> None:
    """Let the sends the service started run."""
    for _ in range(6):
        await asyncio.sleep(0)


# --- a sensor makes the chore ------------------------------------------------------


def test_a_sensors_chore_is_due_two_hours_on_or_in_the_morning() -> None:
    trigger = Trigger(entity_id=DISHWASHER, to=["clean"])
    at = datetime(2026, 11, 4, 16, 0).astimezone()
    assert house.due_at(trigger, at) == at + timedelta(hours=2)
    # Finished at 20:30: nobody empties it at 22:30. Tomorrow at 8.
    evening = at.replace(hour=20, minute=30)
    assert house.due_at(trigger, evening) == (evening + timedelta(days=1)).replace(
        hour=8, minute=0
    )
    # Finished at 05:00 on the delay timer: 8, the same morning.
    early = at.replace(hour=5)
    assert house.due_at(trigger, early) == early.replace(hour=8)


@pytest.mark.parametrize("bad", [[], ["unavailable"], ["x" * 41], [" "]])
def test_a_trigger_needs_real_states(bad) -> None:
    with pytest.raises(ValueError):
        Trigger(entity_id=DISHWASHER, to=bad)


def test_the_dishwasher_finishing_makes_one_chore_for_whoever_is_next(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(chores=[dishwasher()]))
    # Not on anybody's list until the house says so.
    assert names(service.today(), "person_sam") == []

    # The first sight of the sensor makes nothing; the change to clean does.
    assert service.note_states({DISHWASHER: "running"}) == []
    assert service.note_states({DISHWASHER: "clean"}) == ["dishwasher"]
    row = person(service.today(), "person_sam")["chores"][0]
    assert (row["id"], row["state"], row["sensor"], row["window"]["end"]) == (
        "dishwasher", "open", True, "18:00")
    assert names(service.today(), "local_robin") == []
    assert home.fired[-1][0] == EVENT_OPENED
    assert home.fired[-1][1]["person"] == "person_sam"

    # Never two while one is open: the same state again, or a blip in between.
    assert service.note_states({DISHWASHER: "clean"}) == []
    assert service.note_states({DISHWASHER: "unavailable"}) == []
    assert service.note_states({DISHWASHER: "clean"}) == []
    assert service.note_states({DISHWASHER: "running"}) == []
    assert service.note_states({DISHWASHER: "clean"}) == []
    assert names(service.today(), "person_sam") == ["dishwasher"]

    # Sam empties it; the next load is Robin's.
    view = service.set_done("dishwasher", True, WALL)
    assert person(view, "person_sam")["points"] == 2
    assert person(view, "person_sam")["chores"][0]["state"] == "done"
    service.note_states({DISHWASHER: "running"})
    assert service.note_states({DISHWASHER: "clean"}) == ["dishwasher"]
    view = service.today()
    assert names(view, "local_robin") == ["dishwasher"]
    assert names(view, "person_sam") == []
    assert person(view, "person_sam")["points"] == 2


def test_a_state_already_there_makes_nothing_and_a_restart_catches_up(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(chores=[dishwasher()]))
    # It said clean when the chore was written: that is not it finishing.
    assert service.note_states({DISHWASHER: "CLEAN"}) == []
    assert service.note_states({DISHWASHER: "running"}) == []
    # The server is off while it finishes, and sees it when it is back.
    restarted = ChoreService(home.ctx, clock=home.clock)
    restarted._fire = lambda *_: None  # noqa: SLF001
    assert restarted.note_states({DISHWASHER: "clean"}) == ["dishwasher"]


def test_a_sensors_chore_goes_late_and_waits_overnight_without_being_missed(home) -> None:
    service, clock = home.service, home.clock
    service.save_setup(ChoreSetup(chores=[dishwasher()]))
    service.note_states({DISHWASHER: "running"})
    service.note_states({DISHWASHER: "clean"})
    clock.at += timedelta(hours=3)
    assert person(service.today(), "person_sam")["chores"][0]["state"] == "late"
    clock.at += timedelta(hours=14)  # 09:00 the next day
    sam = person(service.today(), "person_sam")
    assert [(c["id"], c["state"]) for c in sam["chores"]] == [("dishwasher", "late")]
    assert sam["missed_yesterday"] == 0


def test_undoing_a_sensors_chore_opens_the_same_one_again(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(chores=[dishwasher()]))
    service.note_states({DISHWASHER: "running"})
    service.note_states({DISHWASHER: "clean"})
    due = person(service.today(), "person_sam")["chores"][0]["due_at"]
    service.set_done("dishwasher", True, WALL)
    view = service.set_done("dishwasher", False, WALL)
    sam = person(view, "person_sam")
    assert (sam["points"], sam["chores"][0]["state"], sam["chores"][0]["due_at"]) == (
        0, "open", due)
    assert names(view, "local_robin") == []


def test_a_changed_trigger_starts_afresh(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(chores=[dishwasher()]))
    service.note_states({DISHWASHER: "running"})
    service.note_states({DISHWASHER: "clean"})
    # The sensor is taken off the chore: nothing of it stays open.
    service.save_setup(ChoreSetup(chores=[chore("dishwasher", schedule={"kind": "weekly",
                                                                         "days": [5]})]))
    assert names(service.today(), "person_sam") == []


# --- whose turn ---------------------------------------------------------------------


def test_a_rotation_moves_on_when_the_chore_is_done_and_not_when_it_is_missed(home) -> None:
    service, clock = home.service, home.clock
    service.save_setup(ChoreSetup(chores=[
        chore("trash", name="Take out the trash", rotation=["person_sam", "local_robin"]),
    ]))
    assert names(service.today(), "person_sam") == ["trash"]
    view = service.set_done("trash", True, WALL)
    # Done stays under whoever did it for the rest of the day.
    assert names(view, "person_sam") == ["trash"]
    assert names(view, "local_robin") == []

    clock.at += timedelta(days=1)
    view = service.today()
    assert names(view, "local_robin") == ["trash"]
    assert names(view, "person_sam") == []

    # Robin lets it go: still Robin's turn, and Robin's miss.
    clock.at += timedelta(days=1)
    view = service.today()
    assert names(view, "local_robin") == ["trash"]
    assert person(view, "local_robin")["missed_yesterday"] == 1
    assert person(view, "person_sam")["missed_yesterday"] == 0

    # Taking a tick back hands the turn back too.
    service.set_done("trash", True, WALL)
    view = service.set_done("trash", False, WALL)
    assert names(view, "local_robin") == ["trash"]


def test_a_rotation_lists_each_person_once() -> None:
    assert chore("a", rotation=["person_sam", "local_robin", "person_sam"]).rotation == [
        "person_sam", "local_robin"]
    with pytest.raises(ValueError):
        chore("a", rotation=["Not A Person"])


# --- finishing unlocks ---------------------------------------------------------------


def unlock_setup(off_at: str | None = "20:00", entity_id: str = SCREEN_TIME) -> ChoreSetup:
    return ChoreSetup(
        chores=[chore("homework")],
        routines=[Routine(id="bedtime", name="Bedtime", person="person_sam",
                          steps=["Teeth", "Story"])],
        unlocks=[Unlock(id="screen-time", person="person_sam", entity_id=entity_id,
                        off_at=off_at)],
    )


def unlock_state(service: ChoreService) -> str:
    return person(service.today(), "person_sam")["unlocks"][0]["state"]


async def finish_everything(service: ChoreService) -> None:
    service.set_done("homework", True, WALL)
    service.set_step("bedtime", 0, True, WALL)
    service.set_step("bedtime", 1, True, WALL)
    await settled()


async def test_everything_done_turns_it_on_and_the_time_turns_it_off(home) -> None:
    service, calls = home.service, home.ctx.services.calls
    service.save_setup(unlock_setup())
    row = person(service.today(), "person_sam")["unlocks"][0]
    assert row == {"id": "screen-time", "name": "Screen time", "state": "locked",
                   "off_at": "20:00"}

    # The chore alone is not the day: the routine is still open.
    service.set_done("homework", True, WALL)
    service.set_step("bedtime", 0, True, WALL)
    await settled()
    assert calls == []

    service.set_step("bedtime", 1, True, WALL)
    await settled()
    assert calls == [("input_boolean", "turn_on", SCREEN_TIME, "chores:screen-time")]
    assert unlock_state(service) == "unlocked"
    assert home.ctx.audit.records[-1]["action"] == "chores.unlock.on"
    assert home.ctx.audit.records[-1]["detail"]["person"] == "person_sam"
    assert (EVENT_UNLOCK, {"unlock_id": "screen-time", "entity_id": SCREEN_TIME,
                           "person": "person_sam", "on": True}) in home.fired

    # The minute tick does not send it twice.
    service._send_unlocks()  # noqa: SLF001
    await settled()
    assert len(calls) == 1

    home.clock.at = home.clock.at.replace(hour=20, minute=1)
    service._send_unlocks()  # noqa: SLF001
    await settled()
    assert calls[-1] == ("input_boolean", "turn_off", SCREEN_TIME, "chores:screen-time")
    assert unlock_state(service) == "ended"
    service._send_unlocks()  # noqa: SLF001
    await settled()
    assert len(calls) == 2


async def test_taking_a_tick_back_takes_the_reward_back(home) -> None:
    service, calls = home.service, home.ctx.services.calls
    service.save_setup(unlock_setup())
    await finish_everything(service)
    service.set_done("homework", False, WALL)
    await settled()
    assert [c[1] for c in calls] == ["turn_on", "turn_off"]
    assert unlock_state(service) == "locked"
    service.set_done("homework", True, WALL)
    await settled()
    assert [c[1] for c in calls] == ["turn_on", "turn_off", "turn_on"]
    assert unlock_state(service) == "unlocked"


async def test_a_chore_the_house_adds_later_takes_nothing_back(home) -> None:
    service, calls = home.service, home.ctx.services.calls
    setup = unlock_setup()
    setup.chores.append(chore("dishwasher", trigger=Trigger(entity_id=DISHWASHER, to=["clean"])))
    service.save_setup(setup)
    service.note_states({DISHWASHER: "running"})
    await finish_everything(service)
    assert service.note_states({DISHWASHER: "clean"}) == ["dishwasher"]
    service._send_unlocks()  # noqa: SLF001
    await settled()
    assert [c[1] for c in calls] == ["turn_on"]
    assert unlock_state(service) == "unlocked"


async def test_home_assistant_being_away_is_tried_again(home) -> None:
    service, services = home.service, home.ctx.services
    service.save_setup(unlock_setup(off_at=None))
    services.ok = False
    await finish_everything(service)
    assert len(services.calls) == 1
    services.ok = True
    service._send_unlocks()  # noqa: SLF001
    await settled()
    assert [c[1] for c in services.calls] == ["turn_on", "turn_on"]
    service._send_unlocks()  # noqa: SLF001
    await settled()
    assert len(services.calls) == 2
    # With no off time it is left on: the next day sends nothing.
    home.clock.at += timedelta(days=1)
    service._send_unlocks()  # noqa: SLF001
    await settled()
    assert len(services.calls) == 2


async def test_finishing_after_the_off_time_unlocks_nothing(home) -> None:
    service = home.service
    service.save_setup(unlock_setup(off_at="15:00"))
    await finish_everything(service)
    assert home.ctx.services.calls == []
    assert unlock_state(service) == "ended"


async def test_an_unlock_left_on_overnight_is_turned_off_the_next_day(home) -> None:
    service, calls = home.service, home.ctx.services.calls
    service.save_setup(unlock_setup(off_at="23:30"))
    await finish_everything(service)
    home.clock.at += timedelta(days=1)  # the server slept through 23:30
    service._send_unlocks()  # noqa: SLF001
    await settled()
    assert [c[1] for c in calls] == ["turn_on", "turn_off"]


@pytest.mark.parametrize("entity_id", [
    "lock.front_door", "cover.garage_door", "alarm_control_panel.home", "light.kitchen",
    "button.gate", "script.unlock_everything",
])
def test_only_a_switch_or_a_helper_can_be_a_reward(entity_id) -> None:
    with pytest.raises(ValueError):
        Unlock(id="x", person="person_sam", entity_id=entity_id)


def test_a_switch_that_opens_the_house_is_never_a_reward(home) -> None:
    refusal = house.unlock_refusal
    assert refusal(home.ctx, SCREEN_TIME) is None
    assert refusal(home.ctx, "switch.tv_plug") is None
    # By its id, and by the name somebody gave it.
    assert refusal(home.ctx, "switch.garage_door_relay") is not None
    assert refusal(home.ctx, "input_boolean.alarm_armed") is not None
    assert refusal(home.ctx, "switch.side_relay") is not None
    assert refusal(home.ctx, "lock.front_door") is not None


async def test_a_reward_renamed_into_a_door_is_refused_when_it_would_fire(home) -> None:
    service = home.service
    service.save_setup(unlock_setup(entity_id="switch.tv_plug"))
    home.entities["switch.tv_plug"].name = "Garage door"
    await finish_everything(service)
    assert home.ctx.services.calls == []
    assert unlock_state(service) == "ended"


# --- away means up for grabs ------------------------------------------------------------


def grabs_setup(**kw) -> ChoreSetup:
    return ChoreSetup(chores=[
        chore("feed-fish", points=3, window=Window(end="17:00")),
        chore("homework"),
        chore("tidy", "local_robin"),
    ], **kw)


def test_an_away_persons_pressing_chore_is_offered_and_the_claimer_gets_the_points(home) -> None:
    service = home.service
    service.save_setup(grabs_setup())
    # Sam at home: nothing is anybody else's.
    home.ctx.states.values["person.sam"] = "home"
    assert person(service.today(), "local_robin")["grabs"] == []

    home.ctx.states.values["person.sam"] = "not_home"
    view = service.today()
    sam, robin = person(view, "person_sam"), person(view, "local_robin")
    assert sam["away"] and not robin["away"]
    # Due within two hours: offered. Homework has all evening: not yet.
    assert [(g["id"], g["from"], g["from_name"], g["points"]) for g in robin["grabs"]] == [
        ("feed-fish", "person_sam", "Sam", 3)]
    assert [c.get("offered", False) for c in sam["chores"]] == [True, False]
    assert sam["grabs"] == []

    with pytest.raises(ChoreError) as refused:
        service.claim("homework", "local_robin", WALL)
    assert refused.value.code == "not_offered"
    with pytest.raises(ChoreError):
        service.claim("feed-fish", "person_sam", WALL)  # away themselves
    with pytest.raises(ChoreError):
        service.claim("feed-fish", "nobody", WALL)

    view = service.claim("feed-fish", "local_robin", WALL)
    sam, robin = person(view, "person_sam"), person(view, "local_robin")
    assert (robin["points"], sam["points"]) == (3, 0)
    claimed = next(c for c in robin["chores"] if c["id"] == "feed-fish")
    assert (claimed["state"], claimed["for"], claimed["for_name"]) == ("done", "person_sam", "Sam")
    assert names(view, "person_sam") == ["homework"]
    assert robin["grabs"] == []
    assert service.ledger()[0]["person"] == "local_robin"

    # Taking it back gives it back.
    view = service.set_done("feed-fish", False, WALL)
    assert person(view, "local_robin")["points"] == 0
    assert names(view, "person_sam") == ["feed-fish", "homework"]


def test_a_chore_with_no_deadline_is_offered_from_the_evening(home) -> None:
    service = home.service
    service.save_setup(grabs_setup())
    home.ctx.states.values["person.sam"] = "Work"  # a zone that is not home
    home.clock.at = home.clock.at.replace(hour=17, minute=30)
    assert [g["id"] for g in person(service.today(), "local_robin")["grabs"]] == [
        "feed-fish", "homework"]


def test_offering_can_be_switched_off_and_a_kid_profile_is_never_away(home) -> None:
    service = home.service
    home.ctx.states.values["person.sam"] = "not_home"
    service.save_setup(grabs_setup(offer_away=False))
    view = service.today()
    assert person(view, "local_robin")["grabs"] == []
    assert person(view, "local_robin")["away"] is False


# --- for anyone (#157) -----------------------------------------------------------------------


def test_a_chore_for_anyone_is_on_every_chart_and_whoever_does_it_gets_the_points(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(chores=[
        chore("take-out-trash", "anyone", points=2, rotation=["person_sam"]),
        chore("tidy", "local_robin"),
    ]))
    # Nobody's turn: a chore for anyone does not go round.
    assert service.store.setup().chores[0].rotation == []
    view = service.today()
    # The whole household is offered it, a grown-up with no chores included.
    assert [p["id"] for p in view["people"]] == ["person_alex", "local_robin", "person_sam"]
    for one in view["people"]:
        assert [(g["id"], g["open"], g["from"], g["points"]) for g in one["grabs"]] == [
            ("take-out-trash", True, None, 2)]
        assert "take-out-trash" not in [c["id"] for c in one["chores"]]
        assert one["due"] == (1 if one["id"] == "local_robin" else 0)

    # A tick has to say who did it.
    with pytest.raises(ChoreError) as refused:
        service.set_done("take-out-trash", True, WALL)
    assert refused.value.code == "needs_person"
    with pytest.raises(ChoreError):
        service.claim("take-out-trash", "nobody", WALL)

    view = service.claim("take-out-trash", "person_alex", WALL)
    alex = person(view, "person_alex")
    assert alex["points"] == 2
    done = next(c for c in alex["chores"] if c["id"] == "take-out-trash")
    assert done["state"] == "done" and "for" not in done
    assert all(p["grabs"] == [] for p in view["people"])
    with pytest.raises(ChoreError):
        service.claim("take-out-trash", "person_sam", WALL)  # already done

    # Taking the tick back puts it up for grabs again.
    view = service.set_done("take-out-trash", False, WALL)
    assert person(view, "person_alex")["points"] == 0
    assert [g["id"] for g in person(view, "person_sam")["grabs"]] == ["take-out-trash"]


def test_a_chore_for_anyone_left_undone_is_missed_by_nobody(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(streaks=True, chores=[
        chore("water-plants", "anyone"), chore("tidy", "local_robin")]))
    service.set_done("tidy", True, WALL)
    home.clock.at += timedelta(days=1)
    view = service.today()
    assert all(p["missed_yesterday"] == 0 for p in view["people"])
    assert "anyone" not in service.streaks()
    assert service.streaks()["local_robin"]["days"] == 1
    # The calendar feed has it on its days, as nobody's.
    rows = [r for r in service.upcoming(2) if r["id"] == "water-plants"]
    assert [(r["person"], r["people"]) for r in rows] == [(None, []), (None, [])]


def test_an_install_with_no_chore_for_anyone_keeps_its_chart(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(chores=[chore("tidy", "local_robin")]))
    view = service.today()
    # Alex has no chores and is not a kid: not on the chart, as before.
    assert [p["id"] for p in view["people"]] == ["local_robin", "person_sam"]
    assert all(p["grabs"] == [] for p in view["people"])


# --- pets ----------------------------------------------------------------------------------


def pets_setup() -> ChoreSetup:
    return ChoreSetup(
        pets=[Pet(id="biscuit", name="Biscuit", species="dog")],
        chores=[chore("feed-biscuit", name="Feed Biscuit", pet="biscuit", feeds=True,
                      rotation=["person_sam", "local_robin"])],
    )


def test_the_fed_button_says_who_and_when_and_ticks_the_feeding_chore(home) -> None:
    service = home.service
    service.save_setup(pets_setup())
    view = service.today()
    assert view["pets"] == [{"id": "biscuit", "name": "Biscuit", "species": "dog", "fed": []}]
    assert person(view, "person_sam")["chores"][0]["pet"] == "Biscuit"

    # Robin feeds the dog on Sam's turn: the chore is done, and it is Robin's point.
    view = service.feed("biscuit", "local_robin", WALL)
    fed = view["pets"][0]["fed"]
    assert [(f["by"], f["by_name"]) for f in fed] == [("local_robin", "Robin")]
    assert fed[0]["at"].startswith("2026-11-04T16:00")
    assert person(view, "local_robin")["points"] == 1
    assert [c["state"] for c in person(view, "local_robin")["chores"]] == ["done"]

    # Not twice by accident.
    with pytest.raises(ChoreError) as refused:
        service.feed("biscuit", "person_sam", WALL)
    assert refused.value.code == "already_fed"
    assert "16:00" in refused.value.message
    view = service.feed("biscuit", "person_sam", WALL, again=True)
    assert [f["by"] for f in view["pets"][0]["fed"]] == ["local_robin", "person_sam"]
    assert home.fired[-1][0] == EVENT_FED

    # Undo, newest first: the extra feeding, then the chore's.
    view = service.feed("biscuit", None, WALL, undo=True)
    assert [f["by"] for f in view["pets"][0]["fed"]] == ["local_robin"]
    view = service.feed("biscuit", None, WALL, undo=True)
    assert view["pets"][0]["fed"] == []
    assert person(view, "local_robin")["points"] == 0
    assert names(view, "person_sam") == ["feed-biscuit"]


def test_ticking_the_feeding_chore_is_a_feeding(home) -> None:
    service = home.service
    service.save_setup(pets_setup())
    view = service.set_done("feed-biscuit", True, WALL)
    assert [f["by_name"] for f in view["pets"][0]["fed"]] == ["Sam"]
    # A few hours on, the button feeds again without asking.
    home.clock.at += timedelta(hours=3)
    view = service.feed("biscuit", None, WALL)
    assert [(f["by"], f["by_name"]) for f in view["pets"][0]["fed"]][-1] == (None, None)


def test_pets_and_feedings_are_checked(home) -> None:
    service = home.service
    service.save_setup(pets_setup())
    with pytest.raises(ChoreError) as refused:
        service.feed("rex", None, WALL)
    assert refused.value.code == "no_pet"
    with pytest.raises(ChoreError):
        service.feed("biscuit", "nobody", WALL)
    with pytest.raises(ValueError):
        chore("feed", feeds=True)


# --- pets are People records (#157) --------------------------------------------------------


def test_pets_written_into_the_chores_setup_move_to_people_under_their_ids(home) -> None:
    service, people = home.service, home.ctx.people
    setup = pets_setup()
    setup.pets.append(Pet(id="mr-whiskers", name="Mr Whiskers", species="cat"))
    service.save_setup(setup)

    view = service.today()
    # The chart reads as it did: the same ids, names and kinds, nothing added.
    assert view["pets"] == [
        {"id": "biscuit", "name": "Biscuit", "species": "dog", "fed": []},
        {"id": "mr-whiskers", "name": "Mr Whiskers", "species": "cat", "fed": []},
    ]
    assert person(view, "person_sam")["chores"][0]["pet"] == "Biscuit"
    # They are People records now, and the setup holds none.
    assert service.store.setup().pets == []
    assert [(p.id, p.display_name, p.pet.species) for p in people.pets()] == [
        ("biscuit", "Biscuit", "dog"), ("mr-whiskers", "Mr Whiskers", "cat")]
    # A pet is nobody: not in the household, not on the chart, never a chore's person.
    assert "biscuit" not in {p.id for p in people.list()}
    assert "biscuit" not in {m.id for m in house_members(home)}
    assert "biscuit" not in {p["id"] for p in view["people"]}
    assert {p.id for p in people.everyone()} >= {"biscuit", "mr-whiskers", "person_sam"}

    # Feeding still finds the pet and its chore.
    view = service.feed("biscuit", "local_robin", WALL)
    assert [f["by_name"] for f in view["pets"][0]["fed"]] == ["Robin"]
    # Asking again moves nothing twice.
    assert len(people.pets()) == 2


def test_a_pets_meal_times_and_photo_are_on_its_row_only_when_set(home) -> None:
    service = home.service
    saved = service.save_pet(Pet(id="biscuit", name="Biscuit", species="dog",
                                 meals=["18:00", "07:00", "07:00"]))
    assert saved == {"id": "biscuit", "name": "Biscuit", "species": "dog",
                     "meals": ["07:00", "18:00"], "photo_url": None}
    assert service.today()["pets"] == [
        {"id": "biscuit", "name": "Biscuit", "species": "dog", "fed": [],
         "meals": ["07:00", "18:00"]}]

    # A form that shows no meal times keeps the ones the pet has.
    service.save_pet(Pet(id="biscuit", name="Biscuit the dog", species="dog"), meals=False)
    assert service.pets()[0]["meals"] == ["07:00", "18:00"]
    assert service.pets()[0]["name"] == "Biscuit the dog"
    service.save_pet(Pet(id="biscuit", name="Biscuit", species="dog", meals=[]))
    assert service.pets()[0]["meals"] == []

    with pytest.raises(ValueError):
        Pet(id="rex", name="Rex", meals=["7am"])
    # A person's id is never taken for a pet.
    with pytest.raises(ChoreError) as refused:
        service.save_pet(Pet(id="local_robin", name="Robin"))
    assert refused.value.code == "taken"


def test_removing_a_pet_leaves_its_chore_an_ordinary_one(home) -> None:
    service = home.service
    service.save_setup(pets_setup())
    service.today()
    assert service.remove_pet("biscuit") is True
    assert service.pets() == []
    assert home.ctx.people.get("biscuit") is None
    kept = service.store.setup().chores[0]
    assert (kept.pet, kept.feeds) == (None, False)
    assert service.remove_pet("biscuit") is False
    # A person is not removed by the pets' door.
    assert service.remove_pet("local_robin") is False
    assert home.ctx.people.get("local_robin") is not None


# --- suggestions ------------------------------------------------------------------------------


def test_likely_appliances_are_found_by_name_with_the_states_that_mean_finished(home) -> None:
    home.entities.update({
        "sensor.dishwasher_power": entity("sensor.dishwasher_power", "Dishwasher power",
                                          unit_of_measurement="W"),
        "binary_sensor.washer_running": entity("binary_sensor.washer_running", "Washer",
                                               device_class="running"),
        "sensor.tumble_dryer_state": entity("sensor.tumble_dryer_state", "Dryer"),
        "sensor.litter_robot_status": entity("sensor.litter_robot_status", "Litter box"),
        "calendar.trash": entity("calendar.trash", "Trash pickup"),
        "sensor.hallway_temperature": entity("sensor.hallway_temperature", "Hallway"),
    })
    states = {DISHWASHER: {"state": "running",
                           "attributes": {"options": ["running", "Clean", "dirty"]}}}
    found = {s["entity_id"]: s for s in house.suggest_triggers(home.ctx, states)}
    assert set(found) == {DISHWASHER, "binary_sensor.washer_running",
                          "sensor.tumble_dryer_state", "sensor.litter_robot_status",
                          "calendar.trash"}
    assert (found[DISHWASHER]["kind"], found[DISHWASHER]["states"],
            found[DISHWASHER]["state"]) == ("dishwasher", ["clean"], "running")
    # A "running" sensor going off is the washer finishing.
    assert (found["binary_sensor.washer_running"]["kind"],
            found["binary_sensor.washer_running"]["states"]) == ("washer", ["off"])
    assert found["sensor.tumble_dryer_state"]["kind"] == "dryer"
    assert found["sensor.tumble_dryer_state"]["states"] == ["done", "finished", "complete"]
    assert found["sensor.litter_robot_status"]["kind"] == "litter"
    assert (found["calendar.trash"]["kind"], found["calendar.trash"]["states"]) == (
        "trash", ["on"])
    # The one that lists its own states comes first.
    assert house.suggest_triggers(home.ctx, states)[0]["entity_id"] == DISHWASHER


# --- the days ahead (the calendar feed, #171) ----------------------------------------


def _ahead(service: ChoreService, days: int = 7) -> list[tuple[str, str, str | None]]:
    return [(row["day"], row["id"], row["person"]) for row in service.upcoming(days)]


def test_upcoming_puts_each_scheduled_chore_on_its_days(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(chores=[
        chore("bins", name="Bins out", schedule=Schedule(kind="weekly", days=[3])),
        chore("form", assignee="person_alex", schedule=Schedule(kind="once", date="2026-11-02")),
        chore("party", schedule=Schedule(kind="once", date="2026-11-08")),
        dishwasher(),
        chore("paused", active=False),
    ]))
    # Wednesday the 4th: Thursday's bins, the one-off still not done (on
    # today, as on the chart), the one-off to come. No sensor's chore, none paused.
    assert _ahead(service) == [
        ("2026-11-05", "bins", "person_sam"),
        ("2026-11-04", "form", "person_alex"),
        ("2026-11-08", "party", "person_sam"),
    ]
    assert service.upcoming(7)[0] == {
        "day": "2026-11-05", "id": "bins", "name": "Bins out", "person": "person_sam",
        "people": ["person_sam"],
    }
    service.set_done("form", True, WALL)
    home.clock.at += timedelta(days=1)
    assert [row for row in _ahead(service) if row[1] == "form"] == []


def test_upcoming_names_only_the_next_turn_of_a_rotation(home) -> None:
    service = home.service
    service.save_setup(ChoreSetup(chores=[
        chore("trash", rotation=["person_sam", "local_robin"],
              schedule=Schedule(kind="weekly", days=[2, 4])),
    ]))
    # Today's is Sam's turn; who has Friday's depends on whether Sam does it.
    assert _ahead(service) == [("2026-11-04", "trash", "person_sam"), ("2026-11-06", "trash", None)]
    assert service.upcoming(7)[1]["people"] == ["person_sam", "local_robin"]
    service.set_done("trash", True, WALL)
    assert _ahead(service) == [
        ("2026-11-04", "trash", "person_sam"), ("2026-11-06", "trash", "local_robin")]
