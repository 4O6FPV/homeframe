"""Follow me (music/follow.py), against a made-up presence feed and fake speakers.

Nothing here can reach a speaker or a presence sensor: the house says where
its invented person is, the fake Music Assistant records the commands, and the
clock is whatever each `tick` is told. What is protected:

  - off until the household switch is on and a screen asks, per session
  - a move waits for the dwell and a confident reading, and two neighboring
    rooms do not trade the music
  - the new room joins quietly and never above its cap; the old one leaves
    after the overlap; a room added by hand is never dropped
  - never into an asleep room, a busy speaker, a room with no speaker, an
    excluded room, a room the profile may not use, a bedroom at night
  - away: the last room plays through the grace, then a pause, and only a
    tap resumes
"""

from __future__ import annotations

import pytest

from homeframe.music.follow import Sighting, at_night, volume_steps
from homeframe.music.mode import ModeError, MusicMode
from homeframe.music.mode_settings import FollowSettings, ModeSettings, RoomSetting, SettingsStore
from homeframe.storage.json_store import JsonStore
from tests.unit.test_music_mode import FakeLink, FakeMusic, player

ROOMS = [
    RoomSetting(id="kitchen", name="Kitchen", player_id="p-kitchen", normal_volume=25),
    RoomSetting(id="office", name="Office", player_id="p-office", tv="tv-office",
                normal_volume=35),
    RoomSetting(id="living", name="Living room", player_id="p-living", normal_volume=30),
    RoomSetting(id="bedroom", name="Bedroom", player_id="p-bedroom", normal_volume=20),
    RoomSetting(id="garage", name="Garage", player_id="p-garage", audio="tv", tv="tv-garage",
                normal_volume=None),
]
T0 = 1_000_000.0


class FakeHouse:
    """The presence feed: one person with a room signal, one without."""

    def __init__(self) -> None:
        self.on = True
        self.signals = {"ana": True, "ben": False}
        self.where: dict[str, Sighting] = {"ana": Sighting("kitchen", confident=True)}
        self.sleeping: set[str] = set()
        self.bedrooms = {"bedroom"}
        self.blocked: set[tuple[str, str]] = set()
        self.clock = 12 * 60

    def enabled(self):
        return self.on

    def people(self):
        return [{"id": pid, "name": pid.capitalize(), "signal": signal}
                for pid, signal in self.signals.items()]

    def sighting(self, person_id):
        return self.where.get(person_id, Sighting())

    def room_name(self, room_id):
        return room_id.capitalize()

    def asleep(self, room_id):
        return room_id in self.sleeping

    def bedroom(self, room_id):
        return room_id in self.bedrooms

    def may_play(self, person_id, room_id):
        return (person_id, room_id) not in self.blocked

    def minute(self, now):
        return self.clock

    def put(self, room, *, confident=True, away=False, since=None):
        self.where["ana"] = Sighting(room, away=away, confident=confident, since=since)


@pytest.fixture
def home(tmp_path):
    return make_home(tmp_path)


def make_home(tmp_path):
    music, link, house = FakeMusic(), FakeLink(), FakeHouse()
    music.players["p-living"] = player("p-living", 60)
    music.players["p-bedroom"] = player("p-bedroom", 15)
    store = SettingsStore(JsonStore(tmp_path).collection("music_mode"))
    store.save(ModeSettings(rooms=ROOMS, idle_minutes=0))
    mode = MusicMode(music, store, link, settle=0)
    mode.follow.house = house
    naps: list[float] = []

    async def nap(seconds: float) -> None:
        naps.append(seconds)

    mode.follow.sleep = nap
    mode.follow._run = lambda: None  # the tests tick it themselves
    return mode, music, link, house, store


async def following(mode, rooms=("kitchen",)):
    await mode.start(list(rooms))
    await mode.follow_set(True, "ana", "Hall screen")
    return mode.follow


def rooms_in(mode) -> list[str]:
    return [r["id"] for r in mode.state()["rooms"] if r["in"]]


def levels(music, pid: str) -> list[int]:
    return [a["volume_level"] for a in music.commands("players/cmd/volume_set")
            if a["player_id"] == pid]


async def settle_in(mode, house, room: str, at: float) -> float:
    """The person walks into `room` at `at` and stays past the dwell."""
    house.put(room)
    await mode.follow.tick(at)
    await mode.follow.tick(at + 10)
    return at + 10


# --- off until asked ---------------------------------------------------------------


async def test_off_for_the_household_there_is_no_follow_at_all(home) -> None:
    mode, music, _, house, _ = home
    house.on = False
    await mode.start(["kitchen"])
    assert mode.state()["follow"] is None
    with pytest.raises(ModeError) as refused:
        await mode.follow_set(True, "ana")
    assert refused.value.code == "follow_off"


async def test_a_session_does_not_follow_until_somebody_turns_it_on(home) -> None:
    mode, music, _, house, _ = home
    await mode.start(["kitchen"])
    view = mode.state()["follow"]
    assert view["on"] is False and view["available"] is True
    house.put("living")
    await mode.follow.tick(T0)
    await mode.follow.tick(T0 + 60)
    assert rooms_in(mode) == ["kitchen"]


async def test_only_a_person_with_a_room_signal_can_be_followed(home) -> None:
    mode, _, _, house, _ = home
    await mode.start(["kitchen"])
    with pytest.raises(ModeError) as refused:
        await mode.follow_set(True, "ben")
    assert refused.value.code == "no_signal"
    assert "which room Ben is in" in str(refused.value)
    house.signals["ana"] = False
    assert mode.state()["follow"]["available"] is False
    with pytest.raises(ModeError) as nobody:
        await mode.follow_set(True, None)
    assert nobody.value.code == "no_signal"


async def test_following_needs_a_session(home) -> None:
    mode, *_ = home
    with pytest.raises(ModeError) as refused:
        await mode.follow_set(True, "ana")
    assert refused.value.code == "not_active"


# --- a move ------------------------------------------------------------------------


async def test_a_move_waits_for_the_dwell_then_overlaps_then_drops(home) -> None:
    mode, music, _, house, _ = home
    follow = await following(mode)
    house.put("living")
    await follow.tick(T0)
    await follow.tick(T0 + 9)
    assert rooms_in(mode) == ["kitchen"]
    await follow.tick(T0 + 10)
    assert rooms_in(mode) == ["kitchen", "living"]  # both, for the overlap
    await follow.tick(T0 + 13)
    assert rooms_in(mode) == ["kitchen", "living"]
    await follow.tick(T0 + 14)
    assert rooms_in(mode) == ["living"]
    view = mode.state()["follow"]
    assert view["status"] == "following" and view["room"] == "living"
    assert view["person"] == {"id": "ana", "name": "Ana"}
    assert view["moves"] == [{"at": round(T0 + 10), "who": "Ana", "from": "Kitchen",
                              "to": "Living room"}]


async def test_the_new_room_fades_in_and_never_passes_its_cap(home) -> None:
    mode, music, _, house, _ = home
    await following(mode)
    await settle_in(mode, house, "living", T0)  # the speaker was left at 60
    heard = levels(music, "p-living")
    assert heard[0] < 10  # joined quietly
    assert heard == sorted(heard) and heard[-1] == 30 and max(heard) <= 30
    # it joined the group only after it was turned down
    sent = [c for c, a in music.sent
            if (c == "players/cmd/volume_set" and a["player_id"] == "p-living")
            or (c == "players/cmd/group_many" and "p-living" in a["child_player_ids"])]
    assert sent[0] == "players/cmd/volume_set"


async def test_a_rooms_own_cap_and_its_remembered_volume(home) -> None:
    mode, music, _, house, store = home
    store.save(ModeSettings(rooms=ROOMS, idle_minutes=0,
                            follow=FollowSettings(caps={"living": 12})))
    follow = await following(mode)
    at = await settle_in(mode, house, "living", T0)
    assert max(levels(music, "p-living")) == 12
    # the kitchen leaves at the level it played at, and that is remembered
    await follow.tick(at + 5)
    assert store.load_volumes()["kitchen"] == 20
    await mode.volume(8, "living")
    at = await settle_in(mode, house, "kitchen", at + 200)
    await follow.tick(at + 5)
    assert store.load_volumes()["living"] == 8
    assert levels(music, "p-kitchen")[-1] == 20


async def test_a_speaker_that_takes_no_volume_joins_without_a_fade(home) -> None:
    mode, music, _, house, _ = home
    music.players["p-living"]["supported_features"] = ["power"]
    await following(mode)
    await settle_in(mode, house, "living", T0)
    assert len(levels(music, "p-living")) == 1  # the join level only
    assert volume_steps({"supported_features": ["volume_set"]})
    assert volume_steps({})


async def test_a_guess_is_not_followed(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.put("living", confident=False)
    for seconds in (0, 10, 60, 600):
        await follow.tick(T0 + seconds)
    assert rooms_in(mode) == ["kitchen"]


async def test_two_rooms_a_reading_flips_between_do_not_trade_the_music(home) -> None:
    mode, music, _, house, _ = home
    follow = await following(mode)
    # flips faster than the dwell: nothing moves
    for step in range(8):
        house.put("living" if step % 2 == 0 else "kitchen")
        await follow.tick(T0 + step * 6)
    assert rooms_in(mode) == ["kitchen"]
    at = await settle_in(mode, house, "living", T0 + 100)
    # straight back to the room just left: the dwell is not enough ...
    house.put("kitchen")
    await follow.tick(at + 1)
    await follow.tick(at + 12)
    assert mode.state()["follow"]["room"] == "living"
    # ... the longer wait is
    await follow.tick(at + 32)
    assert mode.state()["follow"]["room"] == "kitchen"
    assert [m["to"] for m in mode.state()["follow"]["moves"]] == ["Living room", "Kitchen"]


async def test_back_before_the_old_room_left_keeps_it(home) -> None:
    mode, _, _, house, store = home
    store.save(ModeSettings(rooms=ROOMS, idle_minutes=0,
                            follow=FollowSettings(overlap_seconds=60, flap_seconds=0,
                                                  dwell_seconds=5)))
    follow = await following(mode)
    house.put("living")
    await follow.tick(T0)
    await follow.tick(T0 + 5)
    house.put("kitchen")
    await follow.tick(T0 + 6)
    await follow.tick(T0 + 11)
    await follow.tick(T0 + 64)
    assert rooms_in(mode) == ["kitchen", "living"]  # the kitchen's leaving was called off
    await follow.tick(T0 + 80)
    assert rooms_in(mode) == ["kitchen"]


# --- pinned rooms ------------------------------------------------------------------


async def test_rooms_chosen_by_hand_are_never_dropped(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode, ("kitchen", "office"))
    assert mode.state()["follow"]["pinned"] == ["office"]
    at = await settle_in(mode, house, "living", T0)
    await follow.tick(at + 5)
    assert rooms_in(mode) == ["office", "living"]  # the kitchen went, the office stays
    # somebody adds the bedroom by hand; the person passes through it and leaves
    await mode.change_rooms(add=["bedroom"])
    assert "bedroom" in mode.state()["follow"]["pinned"]
    at = await settle_in(mode, house, "bedroom", at + 300)
    await follow.tick(at + 5)
    assert rooms_in(mode) == ["office", "bedroom"]
    at = await settle_in(mode, house, "kitchen", at + 300)
    await follow.tick(at + 5)
    assert rooms_in(mode) == ["kitchen", "office", "bedroom"]


async def test_a_room_following_brought_and_somebody_then_kept_is_pinned(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    at = await settle_in(mode, house, "living", T0)
    await follow.tick(at + 5)
    await mode.start(["living"])  # "play here too", by hand
    at = await settle_in(mode, house, "kitchen", at + 300)
    await follow.tick(at + 60)
    assert rooms_in(mode) == ["kitchen", "living"]


# --- never into --------------------------------------------------------------------


async def stays_out(home, room: str, code: str) -> None:
    mode, music, link, house, _ = home
    follow = mode.follow
    at = await settle_in(mode, house, room, T0)
    await follow.tick(at + 60)
    assert rooms_in(mode) == ["kitchen"], "the last room keeps playing"
    note = mode.state()["follow"]["note"]
    assert note["code"] == code and note["kept"] == "Kitchen"
    assert mode.state()["follow"]["moves"] == []


async def test_not_into_a_room_where_somebody_is_asleep(home) -> None:
    mode, _, _, house, _ = home
    await following(mode)
    house.sleeping.add("living")
    await stays_out(home, "living", "asleep")


async def test_not_onto_a_speaker_that_is_playing_something_else(home) -> None:
    mode, music, _, house, _ = home
    await following(mode)
    music.players["p-living"]["playback_state"] = "playing"
    await mode._refresh_players()
    await stays_out(home, "living", "busy")
    assert not [a for a in music.commands("players/cmd/group_many")
                if "p-living" in a["child_player_ids"]]


async def test_a_room_with_no_speaker_keeps_the_last_room(home) -> None:
    mode, _, _, house, _ = home
    await following(mode)
    await stays_out(home, "hallway", "no_speaker")
    # and the next room with one is followed into from there
    at = await settle_in(mode, house, "living", T0 + 300)
    await mode.follow.tick(at + 5)
    assert rooms_in(mode) == ["living"]
    assert mode.state()["follow"]["note"] is None


async def test_a_speaker_that_is_unavailable_counts_as_none(home) -> None:
    mode, music, _, house, _ = home
    await following(mode)
    music.players["p-living"]["available"] = False
    await mode._refresh_players()
    await stays_out(home, "living", "no_speaker")


async def test_not_into_an_excluded_room(home) -> None:
    mode, _, _, house, store = home
    store.save(ModeSettings(rooms=ROOMS, idle_minutes=0,
                            follow=FollowSettings(excluded_rooms=["living"])))
    await following(mode)
    await stays_out(home, "living", "excluded")


async def test_not_into_a_room_the_persons_profile_may_not_use(home) -> None:
    mode, _, _, house, _ = home
    await following(mode)
    house.blocked.add(("ana", "living"))
    await stays_out(home, "living", "not_allowed")


async def test_not_into_a_bedroom_at_night_unless_it_is_allowed(home) -> None:
    mode, _, _, house, store = home
    await following(mode)
    house.clock = 23 * 60
    await stays_out(home, "bedroom", "night")
    store.save(ModeSettings(rooms=ROOMS, idle_minutes=0,
                            follow=FollowSettings(night_rooms=["bedroom"])))
    house.put("kitchen")
    await mode.follow.tick(T0 + 400)
    at = await settle_in(mode, house, "bedroom", T0 + 500)
    assert "bedroom" in rooms_in(mode)
    assert max(levels(home[1], "p-bedroom")) <= 20
    # by day a bedroom is a room like any other; a living room is never "night"
    assert not at_night(12 * 60, FollowSettings())
    assert at_night(6 * 60, FollowSettings()) and at_night(21 * 60, FollowSettings())
    assert not at_night(7 * 60, FollowSettings())
    assert at_night(60, FollowSettings(night_start="00:30", night_end="02:00"))
    assert at > 0


async def test_a_tv_room_is_not_followed_into_and_no_tv_is_woken(home) -> None:
    mode, _, link, house, _ = home
    await following(mode)
    await stays_out(home, "garage", "no_speaker")
    # a speaker room that has a TV: the speaker joins, the TV is left alone
    at = await settle_in(mode, house, "office", T0 + 300)
    await mode.follow.tick(at + 5)
    assert rooms_in(mode) == ["office"]
    # ... on the way in, and on the way out again
    at = await settle_in(mode, house, "living", at + 300)
    await mode.follow.tick(at + 5)
    assert rooms_in(mode) == ["living"]
    assert link.powered_on == [] and link.powered_off == [] and link.tv_messages == []


# --- away, or no reading -----------------------------------------------------------


async def test_away_keeps_the_room_for_the_grace_then_pauses_and_waits_for_a_tap(home) -> None:
    mode, music, _, house, _ = home
    follow = await following(mode)
    plays = len(music.commands("player_queues/play"))
    house.put(None, away=True)
    await follow.tick(T0)
    assert mode.state()["follow"]["status"] == "waiting"
    assert mode.state()["follow"]["note"] == {"code": "away"}
    await follow.tick(T0 + 119)
    assert music.commands("player_queues/pause") == []
    await follow.tick(T0 + 120)
    assert music.commands("player_queues/pause") == [{"queue_id": "p-kitchen"}]
    assert music.commands("player_queues/stop") == []
    view = mode.state()["follow"]
    assert view["status"] == "paused" and view["note"] == {"code": "paused_away"}
    assert view["back"] is False
    assert rooms_in(mode) == ["kitchen"] and mode.state()["active"] is True
    # home again: offered, not resumed
    music.queue["state"] = "paused"
    await mode._refresh_queue()
    house.put("kitchen")
    await follow.tick(T0 + 500)
    await follow.tick(T0 + 600)
    assert mode.state()["follow"]["back"] is True
    assert len(music.commands("player_queues/play")) == plays
    assert music.commands("player_queues/play_index") == []
    await mode.follow_resume()
    assert len(music.commands("player_queues/play_index")) == 1
    assert mode.state()["follow"]["status"] == "following"
    assert [e["action"] for e in mode.commands()][0] == "follow_pause"


async def test_a_lost_reading_is_paused_the_same_way_and_a_short_gap_is_nothing(home) -> None:
    mode, music, _, house, _ = home
    follow = await following(mode)
    house.put(None)
    await follow.tick(T0)
    assert mode.state()["follow"]["note"] == {"code": "lost"}
    house.put("kitchen")
    await follow.tick(T0 + 30)
    assert mode.state()["follow"]["status"] == "following"
    assert mode.state()["follow"]["note"] is None
    house.put(None)
    await follow.tick(T0 + 40)
    await follow.tick(T0 + 100)  # the grace starts over
    assert music.commands("player_queues/pause") == []
    await follow.tick(T0 + 161)
    assert mode.state()["follow"]["note"] == {"code": "paused_lost"}
    with pytest.raises(ModeError):
        await mode.follow_set(True, "ben")


async def test_play_by_hand_while_paused_is_not_paused_again(home) -> None:
    mode, music, _, house, _ = home
    follow = await following(mode)
    house.put(None, away=True)
    await follow.tick(T0)
    await follow.tick(T0 + 120)
    assert mode.state()["follow"]["paused"] is True
    await mode.transport("play")
    assert mode.state()["follow"]["paused"] is False
    await follow.tick(T0 + 130)
    await follow.tick(T0 + 900)
    assert len(music.commands("player_queues/pause")) == 1


async def test_away_with_other_rooms_listening_only_lets_the_followed_room_go(home) -> None:
    mode, music, _, house, _ = home
    follow = await following(mode, ("kitchen", "office"))
    house.put(None, away=True)
    await follow.tick(T0)
    await follow.tick(T0 + 120)
    assert music.commands("player_queues/pause") == []
    assert rooms_in(mode) == ["office"]
    assert mode.state()["follow"]["note"] == {"code": "left", "room": "Kitchen"}
    # back home: the music comes along again
    at = await settle_in(mode, house, "kitchen", T0 + 600)
    assert rooms_in(mode) == ["kitchen", "office"]
    assert at > 0


async def test_resume_with_nothing_paused_is_refused(home) -> None:
    mode, *_ = home
    await following(mode)
    with pytest.raises(ModeError) as refused:
        await mode.follow_resume()
    assert refused.value.code == "not_paused"


# --- ending ------------------------------------------------------------------------


async def test_one_tap_off_leaves_every_room_as_it_is(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.put("living")
    await follow.tick(T0)
    await follow.tick(T0 + 10)
    await mode.follow_set(False)
    await follow.tick(T0 + 60)
    assert rooms_in(mode) == ["kitchen", "living"]
    view = mode.state()["follow"]
    assert view["on"] is False and view["moves"] == [] and view["person"] is None


async def test_following_ends_with_the_session_and_keeps_no_moves(home) -> None:
    mode, _, _, house, store = home
    follow = await following(mode)
    at = await settle_in(mode, house, "living", T0)
    await follow.tick(at + 5)
    assert mode.state()["follow"]["moves"]
    await mode.end()
    view = mode.state()["follow"]
    assert view["on"] is False and view["moves"] == [] and view["pinned"] == []
    assert "moves" not in str(store.load_session())
    await mode.start(["kitchen"])
    assert mode.state()["follow"]["on"] is False


async def test_the_household_switch_going_off_stops_following(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.on = False
    house.put("living")
    await follow.tick(T0)
    await follow.tick(T0 + 10)
    assert follow.on is False and rooms_in(mode) == ["kitchen"]


async def test_started_away_from_the_one_room_playing_that_room_is_handed_on(home) -> None:
    mode, _, _, house, _ = home
    house.put("office")
    follow = await following(mode)  # the kitchen plays; the reading has them in the office
    assert mode.state()["follow"]["pinned"] == []
    await follow.tick(T0)
    await follow.tick(T0 + 10)
    await follow.tick(T0 + 15)
    assert rooms_in(mode) == ["office"]


def test_the_settings_defaults() -> None:
    settings = ModeSettings().follow
    assert (settings.dwell_seconds, settings.overlap_seconds, settings.grace_seconds) == \
        (10.0, 4.0, 120.0)
    assert settings.excluded_rooms == [] and settings.night_rooms == []
    assert settings.tv_rooms is False
    with pytest.raises(ValueError):
        FollowSettings(night_start="25:00")
    with pytest.raises(ValueError):
        FollowSettings(caps={"kitchen": 140})


# --- the real house's answers (mode_link.py FollowLink) ---------------------------


def test_the_house_link_reads_where_is_everyone_and_is_off_without_the_switch() -> None:
    from types import SimpleNamespace

    from homeframe.music.mode_link import FollowLink
    from homeframe.where.model import AWAY, HIGH, LOW, MEDIUM, Placement

    placements = {"ana": Placement("kitchen", HIGH), "ben": Placement("office", LOW),
                  "cy": Placement(AWAY, HIGH), "di": Placement(None, LOW),
                  "eve": Placement("den", MEDIUM)}
    where = SimpleNamespace(
        placement_of=lambda person: placements[person],
        room_signals=lambda: [("ana", "Ana", True), ("ben", "Ben", False)],
        room_name=lambda room: room.capitalize(),
        bedrooms=lambda: {"bedroom"},
    )
    sleep = SimpleNamespace(sleep_state=lambda room: "asleep" if room == "bedroom" else "awake",
                            room_config=lambda room: None)
    link = FollowLink(SimpleNamespace(where=where, _sleep=sleep, permissions=None, store=None))
    assert link.enabled() is False  # nothing to read the switch from: off
    assert link.people() == [{"id": "ana", "name": "Ana", "signal": True},
                             {"id": "ben", "name": "Ben", "signal": False}]
    assert link.sighting("ana") == Sighting("kitchen", confident=True)
    assert link.sighting("eve") == Sighting("den", confident=True)
    assert link.sighting("ben") == Sighting("office", confident=False)
    assert link.sighting("cy") == Sighting(away=True)
    assert link.sighting("di") == Sighting()
    assert link.asleep("bedroom") and not link.asleep("kitchen")
    assert link.bedroom("bedroom") and not link.bedroom("kitchen")
    assert link.may_play("ana", "kitchen")
    assert 0 <= link.minute(T0) < 24 * 60


async def test_a_refused_room_is_asked_again_while_the_person_stays(home) -> None:
    mode, _, _, house, _ = home
    await following(mode)
    house.sleeping.add("living")
    at = await settle_in(mode, house, "living", T0)
    assert mode.state()["follow"]["note"]["code"] == "asleep"
    house.sleeping.clear()
    await mode.follow.tick(at + 2)
    assert rooms_in(mode) == ["kitchen", "living"]
    assert mode.state()["follow"]["note"] is None
