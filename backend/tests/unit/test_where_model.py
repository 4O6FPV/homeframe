"""Where is everyone — the decision (where/model.py), on made-up houses.

The house: a lounge and a kitchen on floor 2 (radar in each), a bedroom on
floor 3 (radar), a den on floor 1 with no sensors, stairs between floors. One
person, Alex, with a watch and a phone. Times are seconds from zero.
"""

from __future__ import annotations

import pytest

from homeframe.where.model import (
    AWAY,
    HIGH,
    LOW,
    MEDIUM,
    House,
    PersonSpec,
    RoomSpec,
    Tuning,
    WhereModel,
)

WATCH = "sensor.alex_watch_area"
PHONE = "sensor.alex_phone_area"
HOME = "binary_sensor.alex_home"
SLEEP = "sensor.alex_sleep"
LOUNGE_RADAR = "binary_sensor.lounge_radar"
KITCHEN_RADAR = "binary_sensor.kitchen_radar"
BEDROOM_RADAR = "binary_sensor.bedroom_radar"
STAIRS = "binary_sensor.stairs_person"

ROOMS = (
    RoomSpec("lounge", "Lounge", floor="2", occupancy=(LOUNGE_RADAR,), cameras=("lounge_cam",)),
    RoomSpec("kitchen", "Kitchen", floor="2", occupancy=(KITCHEN_RADAR,)),
    RoomSpec("bedroom", "Bedroom", floor="3", occupancy=(BEDROOM_RADAR,)),
    RoomSpec("den", "Den", floor="1"),
    RoomSpec("porch", "Porch", cameras=("porch_cam",)),
)
ALEX = PersonSpec("person_alex", "Alex", watch=WATCH, phone=PHONE, presence=HOME, sleep=SLEEP,
                  bedroom="bedroom", faces=("alex",))


def house(**tuning: float) -> House:
    return House(rooms=ROOMS, people=(ALEX,), transition=(STAIRS,), tuning=Tuning(**tuning))


def settled_in_lounge(model: WhereModel) -> None:
    """Home, awake, in the lounge with its radar on, the others empty."""
    for entity, state in ((HOME, "on"), (SLEEP, "awake"), (LOUNGE_RADAR, "on"),
                          (KITCHEN_RADAR, "off"), (BEDROOM_RADAR, "off"), (STAIRS, "off"),
                          (WATCH, "Lounge")):
        model.observe(entity, state, 0)
    model.evaluate(0)
    assert model.placement(ALEX.id).room == "lounge"


@pytest.fixture
def model() -> WhereModel:
    m = WhereModel(house())
    settled_in_lounge(m)
    return m


def room(model: WhereModel, at: float) -> str | None:
    model.evaluate(at)
    return model.placement(ALEX.id).room


# --- the outright answers -----------------------------------------------------


def test_not_home_is_away(model: WhereModel) -> None:
    model.observe(HOME, "off", 100)
    assert room(model, 100) == AWAY
    assert model.placement(ALEX.id).confidence == HIGH


def test_a_person_entity_in_another_zone_is_away() -> None:
    m = WhereModel(House(rooms=ROOMS, people=(
        PersonSpec("person_alex", "Alex", watch=WATCH, presence="person.alex"),)))
    m.observe("person.alex", "Work", 0)
    m.observe(WATCH, "Lounge", 0)
    m.evaluate(0)
    assert m.placement("person_alex").room == AWAY


def test_presence_dropping_out_does_not_bring_someone_home(model: WhereModel) -> None:
    model.observe(HOME, "off", 100)
    room(model, 100)
    model.observe(HOME, "unavailable", 200)
    assert room(model, 200) == AWAY
    model.observe(HOME, "on", 300)
    assert room(model, 300) == "lounge"


def test_asleep_is_the_bedroom_whatever_the_watch_says(model: WhereModel) -> None:
    model.observe(SLEEP, "asleep", 100)
    assert room(model, 100) == "bedroom"
    assert "Asleep" in model.placement(ALEX.id).reason


def test_a_face_places_them_and_lets_go_after_the_window(model: WhereModel) -> None:
    model.observe(WATCH, "Kitchen", 100)
    model.observe(KITCHEN_RADAR, "on", 100)
    assert model.face("Alex", "lounge_cam", 100) == ALEX.id
    assert room(model, 150) == "lounge"
    assert model.placement(ALEX.id).confidence == HIGH
    # The face is 120 s old at 221: the watch takes over again, and its dwell
    # starts from the face letting go, not from when it first said Kitchen.
    assert room(model, 230) == "lounge"
    assert room(model, 260) == "kitchen"


def test_a_face_nobody_lives_as_or_a_camera_in_no_room_places_nobody(model: WhereModel) -> None:
    assert model.face("visitor", "lounge_cam", 10) is None
    assert model.face("alex", "garage_cam", 10) == ALEX.id
    assert model.last_face(ALEX.id) is None


# --- the watch proposes, the room's sensors agree ---------------------------------


def test_a_move_on_one_floor_takes_the_dwell_and_someone_there(model: WhereModel) -> None:
    model.observe(WATCH, "Kitchen", 100)
    model.observe(KITCHEN_RADAR, "on", 105)
    assert room(model, 120) == "lounge"
    assert model.placement(ALEX.id).candidate == "kitchen"
    assert room(model, 131) == "kitchen"
    assert model.placement(ALEX.id).confidence == HIGH


def test_a_room_whose_sensors_see_no_one_is_not_moved_to(model: WhereModel) -> None:
    model.observe(WATCH, "Kitchen", 100)
    assert room(model, 200) == "lounge"
    assert "sees no one" in model.placement(ALEX.id).reason or (
        "see no one" in model.placement(ALEX.id).reason)
    assert model.placement(ALEX.id).confidence == LOW


def test_a_flapping_watch_never_moves_them(model: WhereModel) -> None:
    """The bug this replaces: the watch's area flipping every 20 s between the
    lounge and an empty bedroom upstairs, for an hour."""
    for step in range(180):
        at = 10 + step * 20
        model.observe(WATCH, "Bedroom" if step % 2 == 0 else "Lounge", at)
        assert room(model, at) == "lounge"
        assert room(model, at + 10) == "lounge"


def test_a_room_without_sensors_takes_the_longer_dwell(model: WhereModel) -> None:
    # The den is a floor down too: with someone on the stairs the floor is
    # settled, and the room's own dwell (120 s without sensors) is left.
    model.observe(STAIRS, "on", 95)
    model.observe(STAIRS, "off", 98)
    model.observe(WATCH, "Den", 100)
    assert room(model, 200) == "lounge"
    assert room(model, 221) == "den"
    assert model.placement(ALEX.id).confidence == MEDIUM


def test_the_first_reading_is_taken_at_once() -> None:
    m = WhereModel(house())
    m.observe(HOME, "on", 0)
    m.observe(WATCH, "Kitchen", 0)
    assert room(m, 0) == "kitchen"


# --- floors ---------------------------------------------------------------------


def test_another_floor_without_evidence_waits_the_floor_dwell(model: WhereModel) -> None:
    model.observe(BEDROOM_RADAR, "on", 0)  # someone else is up there already
    model.observe(WATCH, "Bedroom", 100)
    assert room(model, 140) == "lounge"
    assert "stairs" in model.placement(ALEX.id).reason
    assert room(model, 399) == "lounge"
    assert room(model, 401) == "bedroom"
    assert "held long enough" in model.placement(ALEX.id).reason


def test_someone_on_the_stairs_settles_a_floor_change(model: WhereModel) -> None:
    model.observe(STAIRS, "on", 90)
    model.observe(STAIRS, "off", 95)
    model.observe(WATCH, "Bedroom", 100)
    model.observe(BEDROOM_RADAR, "on", 102)
    assert room(model, 131) == "bedroom"
    assert "stairs" in model.placement(ALEX.id).reason


def test_stairs_long_ago_are_no_evidence(model: WhereModel) -> None:
    model.observe(BEDROOM_RADAR, "on", 0)
    model.observe(STAIRS, "on", 10)
    model.observe(STAIRS, "off", 15)
    model.observe(WATCH, "Bedroom", 200)
    assert room(model, 240) == "lounge"


def test_a_room_coming_to_life_settles_a_floor_change(model: WhereModel) -> None:
    # The bedroom radar was quiet since 0; it turns on as the watch moves.
    model.observe(WATCH, "Bedroom", 100)
    model.observe(BEDROOM_RADAR, "on", 110)
    assert room(model, 131) == "bedroom"
    assert "arrived" in model.placement(ALEX.id).reason


def test_the_room_they_were_in_emptying_settles_a_floor_change(model: WhereModel) -> None:
    model.observe(BEDROOM_RADAR, "on", 0)  # occupied all along: no arrival
    model.observe(WATCH, "Bedroom", 100)
    model.observe(LOUNGE_RADAR, "off", 105)
    assert room(model, 160) == "lounge"
    assert room(model, 166) == "bedroom"
    assert "Lounge is empty" in model.placement(ALEX.id).reason


def test_a_long_held_watch_wins_over_quiet_sensors_in_an_empty_room(model: WhereModel) -> None:
    model.observe(LOUNGE_RADAR, "off", 50)
    model.observe(WATCH, "Kitchen", 100)  # sitting still where the radar is blind
    assert room(model, 690) == "lounge"
    assert room(model, 701) == "kitchen"
    assert model.placement(ALEX.id).confidence == LOW


# --- the devices ----------------------------------------------------------------


def test_the_phone_stands_in_for_a_watch_with_nothing_to_say(model: WhereModel) -> None:
    model.observe(WATCH, "unavailable", 100)
    model.observe(PHONE, "Kitchen", 100)
    model.observe(KITCHEN_RADAR, "on", 100)
    assert room(model, 131) == "kitchen"
    assert model.placement(ALEX.id).reason.startswith("Phone says Kitchen")


def test_no_reading_keeps_them_where_they_were(model: WhereModel) -> None:
    model.observe(WATCH, "unknown", 100)
    assert room(model, 500) == "lounge"
    assert model.placement(ALEX.id).confidence == LOW


@pytest.mark.parametrize(
    ("state", "attributes", "expected"),
    [
        ("Kitchen", None, "kitchen"),
        ("kitchen", None, "kitchen"),
        ("The Kitchen", {"area_id": "kitchen"}, "kitchen"),
        ("Garage", None, None),
        ("unknown", {"area_id": "kitchen"}, None),
        ("not_home", None, None),
    ],
)
def test_an_area_sensor_names_a_room_by_name_or_area_id(
    state: str, attributes: dict | None, expected: str | None,
) -> None:
    assert WhereModel(house()).room_for_area(state, attributes) == expected


def test_reconfiguring_keeps_what_was_heard(model: WhereModel) -> None:
    model.reconfigure(house(dwell_seconds=5))
    model.observe(WATCH, "Kitchen", 100)
    model.observe(KITCHEN_RADAR, "on", 100)
    assert room(model, 106) == "kitchen"


def test_evaluate_says_who_moved_and_since_when(model: WhereModel) -> None:
    model.observe(WATCH, "Kitchen", 100)
    model.observe(KITCHEN_RADAR, "on", 100)
    assert ALEX.id in model.evaluate(131)
    assert model.placement(ALEX.id).since == 131
    # Settled in, the reason says so once, and then nothing moves.
    model.evaluate(132)
    assert model.placement(ALEX.id).since == 131
    assert model.evaluate(133) == []
