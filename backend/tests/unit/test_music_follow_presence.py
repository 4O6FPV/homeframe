"""Follow me with a presence sensor: the shorter wait, and still no ping-pong.

"Where is everyone" (where/model.py) and following (music/follow.py) run
together here on simulated sensor timelines: the real decision and the real
follow loop, told what each sensor said and when, one second at a time. The
speakers are the fakes of test_music_follow.py.

The house: a kitchen and a living room, each with an mmWave radar (a presence
sensor), and an office with only a motion sensor. Ana wears a watch.

What is protected:

  - into a room whose radar saw her walk in, the music moves in seconds
    (about 8), not the half a minute a room without one takes
  - a room with only motion is not a presence sensor: the old wait
  - standing in a doorway, the watch flipping between two radar rooms, moves
    nothing
  - after a real move, the watch drifting back to the room just left (its
    radar still on, or flickering) does not take the music back
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.music.follow import SENSED_DWELL, Sighting
from homeframe.music.mode_link import FollowLink
from homeframe.where.model import House, PersonSpec, RoomSpec, Tuning, WhereModel
from tests.unit.test_music_follow import T0, FakeHouse, following, make_home, rooms_in

WATCH = "sensor.ana_watch_area"
HOME = "binary_sensor.ana_home"
KITCHEN_RADAR = "binary_sensor.kitchen_radar"
LIVING_RADAR = "binary_sensor.living_radar"
OFFICE_MOTION = "binary_sensor.office_motion"

AREAS = {"kitchen": "Kitchen", "living": "Living room", "office": "Office"}
# Seconds from T0 -> the sensor states said then.
Events = dict[int, list[tuple[str, str]]]


def where_house(**tuning: float) -> House:
    return House(
        rooms=(
            RoomSpec("kitchen", "Kitchen", occupancy=(KITCHEN_RADAR,), presence=(KITCHEN_RADAR,)),
            RoomSpec("living", "Living room", occupancy=(LIVING_RADAR,), presence=(LIVING_RADAR,)),
            RoomSpec("office", "Office", occupancy=(OFFICE_MOTION,)),
        ),
        people=(PersonSpec("ana", "Ana", watch=WATCH, presence=HOME),),
        tuning=Tuning(**tuning),
    )


class ModelHouse(FakeHouse):
    """The follow house, its sighting read off a real "Where is everyone"
    through the real FollowLink."""

    def __init__(self, model: WhereModel) -> None:
        super().__init__()
        self.model = model
        where = SimpleNamespace(placement_of=model.placement, there_since=model.there_since)
        self._link = FollowLink(SimpleNamespace(where=where))

    def sighting(self, person_id):
        return self._link.sighting(person_id)


class Timeline:
    """Sensor events at seconds from T0; both decisions looked at every second."""

    def __init__(self, mode, model: WhereModel) -> None:
        self.mode, self.model, self.t = mode, model, 0
        self.joined: dict[str, float] = {}

    def say(self, entity: str, state: str) -> None:
        attributes = {}
        if entity == WATCH:
            area = next(k for k, v in AREAS.items() if v == state)
            attributes = {"area_id": area}
        self.model.observe(entity, state, T0 + self.t, attributes)

    async def run_to(self, until: int, events: Events | None = None) -> None:
        events = events or {}
        while self.t <= until:
            for entity, state in events.get(self.t, []):
                self.say(entity, state)
            now = T0 + self.t
            self.model.evaluate(now)
            await self.mode.follow.tick(now)
            for room in rooms_in(self.mode):
                self.joined.setdefault(room, self.t)
            self.t += 1


async def start(tmp_path, **tuning: float):
    """Ana home in the kitchen (its radar on, the others long quiet), the
    music playing there and following her."""
    model = WhereModel(where_house(**tuning))
    for entity, state in ((HOME, "on"), (KITCHEN_RADAR, "on"), (LIVING_RADAR, "off"),
                          (OFFICE_MOTION, "off")):
        model.observe(entity, state, T0 - 600)
    model.observe(WATCH, "Kitchen", T0 - 600, {"area_id": "kitchen"})
    model.evaluate(T0 - 600)
    assert model.placement("ana").room == "kitchen"
    mode, music, link, _, store = make_home(tmp_path)
    house = ModelHouse(model)
    mode.follow.house = house
    await following(mode, ("kitchen",))
    return mode, model, Timeline(mode, model)


# --- the shorter wait ----------------------------------------------------------------


async def test_a_radar_room_takes_the_music_in_seconds(tmp_path) -> None:
    mode, model, line = await start(tmp_path)
    # She walks into the living room: its radar sees her, the watch follows a
    # second later, the kitchen's radar lets go.
    events: Events = {0: [(LIVING_RADAR, "on")], 1: [(WATCH, "Living room")],
                      3: [(KITCHEN_RADAR, "off")]}
    await line.run_to(9, events)
    assert line.joined["living"] == 9  # the watch's move + the 8 s presence dwell
    assert "presence sensor saw someone arrive" in model.placement("ana").reason
    await line.run_to(40, events)
    assert model.placement("ana").sensed
    assert rooms_in(mode) == ["living"]
    assert [m["to"] for m in mode.state()["follow"]["moves"]] == ["Living room"]


async def test_a_room_with_only_motion_waits_as_before(tmp_path) -> None:
    mode, _, line = await start(tmp_path)
    await line.run_to(60, {0: [(OFFICE_MOTION, "on")], 1: [(WATCH, "Office")],
                           3: [(KITCHEN_RADAR, "off")]})
    assert line.joined["office"] == 31  # the watch's move + the 30 s dwell


async def test_the_presence_dwell_is_the_houses_to_set(tmp_path) -> None:
    mode, _, line = await start(tmp_path, presence_dwell_seconds=15)
    await line.run_to(40, {0: [(LIVING_RADAR, "on")], 1: [(WATCH, "Living room")]})
    assert line.joined["living"] == 16


async def test_a_radar_already_on_is_not_an_arrival(tmp_path) -> None:
    """Somebody else has been in the living room all along: its radar did not
    see anyone arrive, so the watch alone waits the full dwell."""
    mode, model, line = await start(tmp_path)
    model.observe(LIVING_RADAR, "on", T0 - 300)
    await line.run_to(45, {1: [(WATCH, "Living room")], 3: [(KITCHEN_RADAR, "off")]})
    assert line.joined["living"] == 31


# --- no ping-pong --------------------------------------------------------------------


async def test_a_doorway_moves_nothing(tmp_path) -> None:
    """In the doorway: both radars see her and the watch flips every 5 s."""
    mode, _, line = await start(tmp_path)
    events: Events = {0: [(LIVING_RADAR, "on")]}
    for t in range(1, 90, 10):
        events[t] = [(WATCH, "Living room")]
        events[t + 5] = [(WATCH, "Kitchen")]
    await line.run_to(95, events)
    assert "living" not in line.joined
    assert rooms_in(mode) == ["kitchen"]
    assert mode.state()["follow"]["moves"] == []


@pytest.mark.parametrize("kitchen", ["held", "flicker"])
async def test_the_watch_drifting_back_does_not_take_the_music_back(tmp_path, kitchen) -> None:
    """A real move to the living room, then the watch says the kitchen again
    for 20 s: the kitchen radar still on (someone there, or its hold), or off
    and on again (somebody passing). Neither is an arrival: no way back."""
    mode, _, line = await start(tmp_path)
    events: Events = {
        0: [(LIVING_RADAR, "on")], 1: [(WATCH, "Living room")],
        15: [(WATCH, "Kitchen")], 35: [(WATCH, "Living room")],
    }
    if kitchen == "flicker":
        events[3] = [(KITCHEN_RADAR, "off")]
        events[16] = [(KITCHEN_RADAR, "on")]
        events[30] = [(KITCHEN_RADAR, "off")]
    await line.run_to(120, events)
    assert line.joined["living"] == 9
    assert rooms_in(mode) == ["living"]
    assert [m["to"] for m in mode.state()["follow"]["moves"]] == ["Living room"]


async def test_back_to_the_room_left_is_never_the_short_wait(tmp_path) -> None:
    """She really goes back after a minute, and the kitchen's radar (quiet for
    long enough) sees her arrive: the house moves her in 8 s, but following
    still waits its longer wait for the room just left."""
    mode, model, line = await start(tmp_path)
    events: Events = {
        0: [(LIVING_RADAR, "on")], 1: [(WATCH, "Living room")], 3: [(KITCHEN_RADAR, "off")],
        80: [(KITCHEN_RADAR, "on")], 81: [(WATCH, "Kitchen")], 83: [(LIVING_RADAR, "off")],
    }
    await line.run_to(140, events)
    moves = mode.state()["follow"]["moves"]
    assert [m["to"] for m in moves] == ["Living room", "Kitchen"]
    # The house placed her at 81 + 8; the music went back once following's
    # flap wait (30 s from when it saw her there) was over.
    assert moves[1]["at"] == round(T0 + 89 + 30)


# --- following on its own, told the sensor saw them ------------------------------------


@pytest.fixture
def home(tmp_path):
    return make_home(tmp_path)


async def test_a_sensed_room_waits_the_short_dwell(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.where["ana"] = Sighting("living", confident=True, since=T0, sensed=True)
    await follow.tick(T0 + SENSED_DWELL - 1)
    assert rooms_in(mode) == ["kitchen"]
    assert follow.next_look(T0 + SENSED_DWELL - 1) == pytest.approx(1.0)
    await follow.tick(T0 + SENSED_DWELL)
    assert rooms_in(mode) == ["kitchen", "living"]


async def test_a_sensed_way_back_still_waits_the_flap(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.put("living")
    await follow.tick(T0)
    await follow.tick(T0 + 10)
    await follow.tick(T0 + 14)
    assert rooms_in(mode) == ["living"]
    house.where["ana"] = Sighting("kitchen", confident=True, since=T0 + 15, sensed=True)
    await follow.tick(T0 + 20)
    await follow.tick(T0 + 49)
    assert rooms_in(mode) == ["living"]
    await follow.tick(T0 + 50)
    assert "kitchen" in rooms_in(mode)
