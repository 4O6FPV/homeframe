"""Chores the house knows about (#145), end to end against a mock Home
Assistant: its dishwasher finishing makes a chore, finishing the day's chores
turns a helper on through the service funnel, an away person's chore is
claimed by somebody at home, and a pet is fed once. A made-up family.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from datetime import datetime

import pytest

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.chores.service import chores_of
from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, ThreadedMockHA, threaded_mock_ha

CSRF = "test-csrf-value"
DISHWASHER = "sensor.dishwasher_status"
SCREEN_TIME = "input_boolean.screen_time"


def add_entity(ha: ThreadedMockHA, entity_id: str, name: str, state: str,
               attributes: dict | None = None) -> None:
    house = ha.mock.state
    house.entity_registry.append({
        "entity_id": entity_id, "unique_id": f"uid_{entity_id}",
        "platform": entity_id.split(".")[0], "name": None, "original_name": name,
        "device_id": None, "area_id": None, "device_class": None,
        "original_device_class": None, "unit_of_measurement": None, "icon": None,
        "original_icon": None, "disabled_by": None, "hidden_by": None, "entity_category": None,
    })
    house.states[entity_id] = {
        "entity_id": entity_id, "state": state,
        "attributes": {"friendly_name": name, **(attributes or {})},
        "last_changed": "2025-07-25T12:00:00+00:00", "last_updated": "2025-07-25T12:00:00+00:00",
        "context": {"id": "01", "parent_id": None, "user_id": None},
    }


def until(check: Callable[[], object], what: str, seconds: float = 10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = check()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture
def ha() -> Iterator[ThreadedMockHA]:
    """The mock house (Sam at home, Alex away), with a dishwasher and a
    screen-time helper."""
    with threaded_mock_ha() as runner:
        add_entity(runner, DISHWASHER, "Dishwasher", "running",
                   {"options": ["standby", "running", "clean"]})
        add_entity(runner, SCREEN_TIME, "Screen time", "off")
        yield runner


@pytest.fixture
def ctx(admin_client: AdminClient):
    return admin_client.raw.app.state.ctx


@pytest.fixture
def connected(admin_client: AdminClient, ha: ThreadedMockHA, ctx) -> AdminClient:
    admin_client.post("/api/setup/ha", json={"base_url": ha.mock.http_url, "token": VALID_TOKEN})
    until(lambda: {"person_sam", "person_alex"} <= {
        p["id"] for p in admin_client.get("/api/chores/setup").json()["people"]
    }, "the household from Home Assistant")
    # A fixed afternoon, so "due soon" does not depend on when the test runs.
    chores_of(ctx)._clock = lambda: datetime(2026, 11, 4, 16, 0).astimezone()  # noqa: SLF001
    return admin_client


@pytest.fixture
def wall(admin_client: AdminClient) -> dict:
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"})
    token = admin_client.post("/api/panels/kitchen/token").json()["token"]
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}


def person(view: dict, person_id: str) -> dict:
    return next(p for p in view["people"] if p["id"] == person_id)


def put(client: AdminClient, kind: str, item: dict):
    return client.put(f"/api/chores/setup/{kind}/{item['id']}", json=item)


def test_the_dishwasher_finishing_makes_a_chore_for_whoever_is_next(
    connected: AdminClient, ha: ThreadedMockHA, ctx
) -> None:
    found = connected.get("/api/chores/suggestions").json()
    dishwasher = next(s for s in found["triggers"] if s["entity_id"] == DISHWASHER)
    assert (dishwasher["kind"], dishwasher["states"], dishwasher["state"]) == (
        "dishwasher", ["clean"], "running")
    unlockable = {u["entity_id"] for u in found["unlockable"]}
    assert {SCREEN_TIME, "switch.kitchen_kettle"} <= unlockable
    assert not {e for e in unlockable if "garage" in e or "lock" in e}

    assert put(connected, "chores", {
        "id": "dishwasher", "name": "Empty the dishwasher", "assignee": "person_sam",
        "rotation": ["person_sam", "person_alex"], "points": 2,
        "trigger": {"entity_id": DISHWASHER, "to": ["clean"]},
    }).status_code == 200
    # Seen as it is now (running), so the next change is a change.
    until(lambda: chores_of(ctx).store.days()["armed"].get("dishwasher") is False,
          "the trigger to be armed")
    assert person(connected.get("/api/chores/today").json(), "person_sam")["chores"] == []

    ha.call(ha.mock.set_state(DISHWASHER, "clean"))
    sam = until(
        lambda: (p := person(connected.get("/api/chores/today").json(), "person_sam"))["chores"]
        and p,
        "the chore the dishwasher made",
    )
    assert [(c["id"], c["state"], c["sensor"]) for c in sam["chores"]] == [
        ("dishwasher", "open", True)]
    assert sam["chores"][0]["window"]["end"] == "18:00"

    # Clean again, with one open: still one.
    ha.call(ha.mock.set_state(DISHWASHER, "running"))
    ha.call(ha.mock.set_state(DISHWASHER, "clean"))
    time.sleep(0.5)
    view = connected.get("/api/chores/today").json()
    assert len(person(view, "person_sam")["chores"]) == 1
    assert all(p["id"] == "person_sam" or not p["chores"] for p in view["people"])


def test_a_days_chores_done_turns_the_helper_on_through_the_funnel(
    connected: AdminClient, ha: ThreadedMockHA, ctx, wall: dict
) -> None:
    # Never a lock or a garage door, whatever the admin types.
    for entity_id in ("lock.front_door", "cover.garage_door"):
        refused = put(connected, "unlocks", {"id": "bad", "person": "person_sam",
                                             "entity_id": entity_id})
        assert refused.status_code == 422, entity_id
    relay = put(connected, "unlocks", {"id": "bad", "person": "person_sam",
                                       "entity_id": "switch.garage_relay"})
    assert relay.status_code == 422 and relay.json()["detail"]["code"] == "not_a_reward"

    assert put(connected, "chores", {"id": "homework", "name": "Homework",
                                     "assignee": "person_sam"}).status_code == 200
    saved = put(connected, "unlocks", {"id": "screen-time", "person": "person_sam",
                                       "entity_id": SCREEN_TIME, "off_at": "20:00"})
    assert saved.status_code == 200, saved.text
    setup = connected.get("/api/chores/setup").json()
    assert [u["id"] for u in setup["unlocks"]] == ["screen-time"]

    with without_session(connected) as raw:
        raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
        view = raw.get("/api/chores/today", headers=wall).json()
        assert person(view, "person_sam")["unlocks"] == [
            {"id": "screen-time", "name": "Screen time", "state": "locked", "off_at": "20:00"}]
        done = raw.post("/api/chores/homework/done", json={"done": True}, headers=wall)
        assert done.status_code == 200
        assert person(done.json(), "person_sam")["unlocks"][0]["state"] == "unlocked"

    sent = until(lambda: [c for c in ha.mock.service_calls
                          if (c.domain, c.service) == ("input_boolean", "turn_on")],
                 "the helper being turned on")
    assert sent[0].target == {"entity_id": SCREEN_TIME}
    until(lambda: any(e["action"] == "chores.unlock.on" and e["target"] == SCREEN_TIME
                      for e in ctx.audit.tail(50)), "the audit line")


def test_an_away_persons_chore_is_claimed_by_somebody_at_home(
    connected: AdminClient, ctx, wall: dict
) -> None:
    for chore in (
        {"id": "plants", "name": "Water the plants", "assignee": "person_alex", "points": 4,
         "window": {"end": "17:00"}},
        {"id": "tidy", "name": "Tidy up", "assignee": "person_sam"},
    ):
        assert put(connected, "chores", chore).status_code == 200
    until(lambda: ctx.states.get("person.alex"), "Alex's state")

    with without_session(connected) as raw:
        raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
        view = raw.get("/api/chores/today", headers=wall).json()
        assert person(view, "person_alex")["away"] is True
        assert [(g["id"], g["from_name"]) for g in person(view, "person_sam")["grabs"]] == [
            ("plants", "Alex")]

        not_theirs = raw.post("/api/chores/tidy/claim", json={"person": "person_sam"},
                              headers=wall)
        assert not_theirs.status_code == 409
        assert not_theirs.json()["detail"]["code"] == "not_offered"

        claimed = raw.post("/api/chores/plants/claim", json={"person": "person_sam"},
                           headers=wall)
        assert claimed.status_code == 200, claimed.text
        sam = person(claimed.json(), "person_sam")
        assert sam["points"] == 4 and sam["grabs"] == []
        assert person(claimed.json(), "person_alex")["points"] == 0
        twice = raw.post("/api/chores/plants/claim", json={"person": "person_sam"}, headers=wall)
        assert twice.status_code == 409

    # Switched off: nothing is offered.
    assert connected.put("/api/chores/setup/options",
                         json={"offer_away": False}).json() == {"offer_away": False}
    assert connected.get("/api/chores/setup").json()["offer_away"] is False


def test_a_pet_is_fed_once_and_the_board_says_by_whom(
    admin_client: AdminClient, wall: dict
) -> None:
    kid = admin_client.post("/api/chores/profiles", json={"name": "Robin"}).json()["id"]
    assert put(admin_client, "chores", {"id": "feed-rex", "name": "Feed Rex", "assignee": kid,
                                        "pet": "rex", "feeds": True}).status_code == 422
    assert put(admin_client, "pets", {"id": "biscuit", "name": "Biscuit",
                                      "species": "dog"}).status_code == 200
    assert put(admin_client, "chores", {"id": "feed-biscuit", "name": "Feed Biscuit",
                                        "assignee": kid, "pet": "biscuit", "feeds": True,
                                        "points": 2}).status_code == 200

    with without_session(admin_client) as raw:
        raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
        fed = raw.post("/api/chores/pets/biscuit/fed", json={"person": kid}, headers=wall)
        assert fed.status_code == 200, fed.text
        view = fed.json()
        assert [(f["by"], f["by_name"]) for f in view["pets"][0]["fed"]] == [(kid, "Robin")]
        assert person(view, kid)["points"] == 2 and person(view, kid)["due"] == 0

        again = raw.post("/api/chores/pets/biscuit/fed", json={"person": kid}, headers=wall)
        assert again.status_code == 409 and again.json()["detail"]["code"] == "already_fed"
        missing = raw.post("/api/chores/pets/rex/fed", json={}, headers=wall)
        assert missing.status_code == 404

        undone = raw.post("/api/chores/pets/biscuit/fed", json={"undo": True}, headers=wall)
        assert undone.json()["pets"][0]["fed"] == []
        assert person(undone.json(), kid)["points"] == 0

    # A pet that is removed leaves its chore an ordinary one.
    assert admin_client.delete("/api/chores/setup/pets/biscuit").status_code == 200
    chore = admin_client.get("/api/chores/setup").json()["chores"][0]
    assert (chore["pet"], chore["feeds"]) == (None, False)


# --- pets are People records (#157) -----------------------------------------------------


def test_a_pet_is_added_under_people_and_is_never_one_of_them(
    admin_client: AdminClient, wall: dict
) -> None:
    def feature_on() -> bool:
        listed = admin_client.get("/api/features").json()["features"]
        return next(f for f in listed if f["id"] == "pets_fed")["enabled"]

    assert admin_client.get("/api/people/pets").json() == {"pets": []}
    assert not feature_on()

    added = admin_client.post("/api/people/pets", json={
        "name": "Mr Whiskers", "species": "cat", "meals": ["18:00", "07:00"]})
    assert added.status_code == 201, added.text
    assert added.json() == {"id": "mr-whiskers", "name": "Mr Whiskers", "species": "cat",
                            "meals": ["07:00", "18:00"], "photo_url": None}
    # Adding a pet is turning the feature on.
    assert feature_on()
    # A second pet of the same name gets its own id.
    twin = admin_client.post("/api/people/pets", json={"name": "Mr Whiskers"}).json()
    assert twin["id"] == "mr-whiskers-2"
    assert admin_client.delete(f"/api/people/{twin['id']}").status_code == 200

    # Not a person: not in People, not somebody a chore can be for.
    assert "mr-whiskers" not in {p["id"] for p in admin_client.get("/api/people").json()["people"]}
    setup = admin_client.get("/api/chores/setup").json()
    assert "mr-whiskers" not in {p["id"] for p in setup["people"]}
    assert [p["id"] for p in setup["pets"]] == ["mr-whiskers"]
    assert put(admin_client, "chores", {"id": "walk", "name": "Walk", "assignee": "mr-whiskers"}
               ).status_code == 422

    # The chores page's own form (no meal times) keeps the meal times.
    assert put(admin_client, "pets", {"id": "mr-whiskers", "name": "Whiskers",
                                      "species": "cat"}).status_code == 200
    changed = admin_client.patch("/api/people/pets/mr-whiskers", json={"species": "other"})
    assert changed.status_code == 200, changed.text
    assert changed.json() == {"id": "mr-whiskers", "name": "Whiskers", "species": "other",
                              "meals": ["07:00", "18:00"], "photo_url": None}
    assert admin_client.patch("/api/people/pets/mr-whiskers",
                              json={"meals": ["7 o'clock"]}).status_code == 422
    assert admin_client.patch("/api/people/pets/rex", json={"name": "Rex"}).status_code == 404

    # A wall reads the pet with its meal times, and feeds it.
    with without_session(admin_client) as raw:
        raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
        view = raw.get("/api/chores/today", headers=wall).json()
        assert view["pets"] == [{"id": "mr-whiskers", "name": "Whiskers", "species": "other",
                                 "fed": [], "meals": ["07:00", "18:00"]}]
        fed = raw.post("/api/chores/pets/mr-whiskers/fed", json={}, headers=wall)
        assert fed.status_code == 200, fed.text
        assert len(fed.json()["pets"][0]["fed"]) == 1
        # Adding and changing pets is the admin's.
        assert raw.post("/api/people/pets", json={"name": "Rex"},
                        headers=wall).status_code in (401, 403)

    # The backup carries the pet with the people.
    exported = admin_client.get("/api/backup")
    assert exported.status_code == 200, exported.text
    assert "mr-whiskers" in {p["id"] for p in exported.json()["people"]}

    # Removing it under People leaves no pet behind.
    assert admin_client.delete("/api/people/mr-whiskers").status_code == 200
    assert admin_client.get("/api/people/pets").json() == {"pets": []}
