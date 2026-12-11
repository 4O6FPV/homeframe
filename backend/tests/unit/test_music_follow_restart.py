"""Follow me across a server restart (music/follow_keep.py), and how soon it
acts on a move (music/follow.py `nudge`, `next_look`, `Sighting.since`).

The restart is a second MusicMode over the same store and the same fake Music
Assistant; the clock is whatever each call is told. What is protected:

  - following is picked up again with its rooms, and only watches: a restart
    never plays, pauses or groups anything by itself
  - it is forgotten instead when the music is not playing, the server was
    away too long, the session is another one, the switch is off or the
    person can no longer be placed
  - turning it off, or the session ending, leaves nothing behind
  - the dwell counts from when the person got to the room, the wait ends when
    it is due and not a tick later, and two rooms still do not trade the music
"""

from __future__ import annotations

import asyncio
import time

import pytest

from homeframe.music import follow_keep
from homeframe.music.follow import SHORTEST_LOOK, TICK_SECONDS
from homeframe.music.mode import MusicMode
from tests.unit.test_music_follow import T0, following, make_home, rooms_in

# Anything that would start, restart or stop the music.
SOUND = ("player_queues/play", "player_queues/play_index", "player_queues/resume",
         "player_queues/play_media", "player_queues/pause", "player_queues/stop")


@pytest.fixture
def home(tmp_path):
    return make_home(tmp_path)


def whole_now() -> float:
    """The time, to the second: sums of whole seconds compare exactly."""
    return float(int(time.time()))


async def restart(home_) -> MusicMode:
    """The server comes back: a new service over what the old one kept."""
    _, music, link, house, store = home_
    again = MusicMode(music, store, link, settle=0, reconcile_settle=0)
    again.follow.house = house

    async def nap(seconds: float) -> None:
        return None

    again.follow.sleep = nap
    again.follow._run = lambda: None
    music.sent.clear()
    again.resume()
    await asyncio.wait_for(asyncio.gather(*list(again._tasks)), 5)
    return again


def made_sound(music) -> list[str]:
    return [cmd for cmd, _ in music.sent if cmd in SOUND]


# --- picked up again ----------------------------------------------------------------


async def test_following_is_picked_up_after_a_restart_and_only_watches(home) -> None:
    mode, music, _, house, store = home
    await following(mode)
    assert store.load_follow()["person"] == {"id": "ana", "name": "Ana"}
    again = await restart(home)
    view = again.state()["follow"]
    assert view["on"] is True and view["status"] == "following"
    assert view["person"] == {"id": "ana", "name": "Ana"} and view["by"] == "Hall screen"
    assert view["room"] == "kitchen"
    assert made_sound(music) == []
    # ... and it goes on following from there
    now = whole_now()
    house.put("living")
    await again.follow.tick(now)
    await again.follow.tick(now + 10)
    assert rooms_in(again) == ["kitchen", "living"]
    await again.follow.tick(now + 15)
    assert rooms_in(again) == ["living"]
    await again.end()


async def test_rooms_chosen_by_hand_stay_pinned_across_a_restart(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode, rooms=("kitchen", "office"))
    assert follow.pinned == {"office"}
    again = await restart(home)
    assert again.follow.pinned == {"office"} and again.follow.home == "kitchen"
    now = whole_now()
    house.put("living")
    await again.follow.tick(now)
    await again.follow.tick(now + 10)
    await again.follow.tick(now + 20)
    assert rooms_in(again) == ["office", "living"]
    await again.end()


async def test_a_room_it_is_not_sure_was_its_own_is_never_dropped(home) -> None:
    mode, _, _, house, store = home
    await following(mode, rooms=("kitchen", "office"))
    kept = store.load_follow()
    kept["mine"], kept["pinned"] = [], []
    store.save_follow(kept)
    again = await restart(home)
    assert again.follow.on and again.follow.pinned == {"kitchen", "office"}
    await again.end()


# --- forgotten instead ---------------------------------------------------------------


async def not_picked_up(home_) -> MusicMode:
    _, music, _, _, store = home_
    again = await restart(home_)
    assert again.state()["active"] is True  # the session itself is still picked up
    assert again.state()["follow"] is None or again.state()["follow"]["on"] is False
    assert store.load_follow() == {}
    assert made_sound(music) == []
    return again


async def test_a_restart_never_starts_music_that_was_not_playing(home) -> None:
    mode, music, _, _, _ = home
    await following(mode)
    music.queue["state"] = "paused"
    again = await not_picked_up(home)
    await again.follow.tick(whole_now() + 60)
    assert made_sound(music) == []


async def test_music_that_stopped_while_the_server_was_away_is_not_followed(home) -> None:
    mode, music, _, _, _ = home
    await following(mode)
    music.queue["state"] = "idle"
    await not_picked_up(home)


async def test_a_speaker_that_cannot_be_asked_is_not_followed(home) -> None:
    mode, music, _, _, _ = home
    await following(mode)
    music.fail.add("players/all")
    await not_picked_up(home)


async def test_a_long_absence_is_not_picked_up(home) -> None:
    mode, _, _, _, store = home
    await following(mode)
    kept = store.load_follow()
    kept["saved_at"] -= follow_keep.RESTORE_WINDOW + 1
    store.save_follow(kept)
    await not_picked_up(home)


async def test_a_clock_set_back_is_not_trusted(home) -> None:
    mode, _, _, _, store = home
    await following(mode)
    kept = store.load_follow()
    kept["saved_at"] += follow_keep.CLOCK_SLACK + 60
    store.save_follow(kept)
    await not_picked_up(home)


async def test_what_was_kept_for_another_session_is_not_picked_up(home) -> None:
    mode, _, _, _, store = home
    await following(mode)
    kept = store.load_follow()
    kept["session"] = (kept["session"] or 0) - 3600
    store.save_follow(kept)
    await not_picked_up(home)


async def test_the_household_switch_off_is_not_picked_up(home) -> None:
    mode, _, _, house, _ = home
    await following(mode)
    house.on = False
    await not_picked_up(home)


async def test_a_person_who_can_no_longer_be_placed_is_not_picked_up(home) -> None:
    mode, _, _, house, _ = home
    await following(mode)
    house.signals["ana"] = False
    await not_picked_up(home)


async def test_a_record_that_cannot_be_read_is_dropped(home) -> None:
    mode, _, _, _, store = home
    await following(mode)
    store.save_follow({"person": "ana"})
    await not_picked_up(home)


# --- nothing left behind ---------------------------------------------------------------


async def test_turning_it_off_keeps_nothing_for_a_restart(home) -> None:
    mode, _, _, _, store = home
    await following(mode)
    await mode.follow_set(False)
    assert store.load_follow() == {}
    again = await restart(home)
    assert again.follow.on is False
    await again.end()


async def test_the_session_ending_keeps_nothing_for_a_restart(home) -> None:
    mode, _, _, _, store = home
    await following(mode)
    await mode.end()
    assert store.load_follow() == {}


async def test_a_session_nobody_followed_keeps_nothing(home) -> None:
    mode, _, _, _, store = home
    await mode.start(["kitchen"])
    assert store.load_follow() == {}
    again = await restart(home)
    assert again.follow.on is False
    await again.end()


async def test_the_kept_record_is_stamped_now_and_then_not_on_every_look(home) -> None:
    mode, _, _, _, store = home
    follow = await following(mode)
    first = store.load_follow()["saved_at"]
    await follow.tick(first + 2)
    await follow.tick(first + follow_keep.STAMP_EVERY - 1)
    assert store.load_follow()["saved_at"] == first
    later = first + follow_keep.STAMP_EVERY + 1
    await follow.tick(later)
    assert store.load_follow()["saved_at"] == later


async def test_a_move_is_kept_as_it_happens(home) -> None:
    mode, _, _, house, store = home
    follow = await following(mode)
    now = whole_now()
    house.put("living")
    await follow.tick(now)
    await follow.tick(now + 10)
    kept = store.load_follow()
    assert kept["home"] == "living" and kept["mine"] == ["kitchen", "living"]
    await follow.tick(now + 15)
    assert store.load_follow()["mine"] == ["living"]


async def test_a_server_stopping_stamps_what_is_kept(home) -> None:
    mode, _, _, _, store = home
    follow = await following(mode)
    first = store.load_follow()["saved_at"]
    follow.shutting_down(first + 7)
    assert store.load_follow()["saved_at"] == first + 7


# --- how soon a move is acted on -----------------------------------------------------


async def test_the_time_the_house_took_to_be_sure_counts_toward_the_dwell(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    # "Where is everyone" watched them in the living room for 30 s before it
    # said so: the dwell (10 s) has long been met, and the music moves at once.
    house.put("living", since=T0 - 30)
    await follow.tick(T0)
    assert rooms_in(mode) == ["kitchen", "living"]


async def test_a_short_while_there_still_waits_out_the_rest_of_the_dwell(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.put("living", since=T0 - 4)
    await follow.tick(T0)
    assert rooms_in(mode) == ["kitchen"]
    assert follow.next_look(T0) == TICK_SECONDS
    assert follow.next_look(T0 + 5) == 1.0  # due at T0 + 6, not at the tick after
    await follow.tick(T0 + 6)
    assert rooms_in(mode) == ["kitchen", "living"]


async def test_a_since_from_the_future_is_not_believed(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.put("living", since=T0 + 500)
    await follow.tick(T0)
    await follow.tick(T0 + 10)
    assert rooms_in(mode) == ["kitchen", "living"]


async def test_back_into_the_room_just_left_still_waits_however_long_they_were_there(
        home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.put("living", since=T0 - 30)
    await follow.tick(T0)
    await follow.tick(T0 + 4)
    assert rooms_in(mode) == ["living"]
    # The reading flips back, and claims it has said "kitchen" for a minute.
    house.put("kitchen", since=T0 - 60)
    await follow.tick(T0 + 5)
    await follow.tick(T0 + 5 + 29)
    assert rooms_in(mode) == ["living"]
    assert follow.next_look(T0 + 5 + 29) == 1.0
    await follow.tick(T0 + 5 + 30)
    assert rooms_in(mode) == ["kitchen", "living"]


async def test_the_next_look_is_when_a_wait_ends(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    assert follow.next_look(T0) == TICK_SECONDS  # nothing counted: the regular tick
    house.put("living")
    await follow.tick(T0 + 0.5)
    assert follow.next_look(T0 + 9) == 1.5       # the dwell, to the moment
    await follow.tick(T0 + 10.5)
    assert rooms_in(mode) == ["kitchen", "living"]
    assert follow.next_look(T0 + 13.5) == 1.0    # the old room's overlap
    await follow.tick(T0 + 14.5)
    assert rooms_in(mode) == ["living"]
    house.put(None, away=True)
    await follow.tick(T0 + 20)
    assert follow.next_look(T0 + 139.5) == 0.5   # the grace
    assert follow.next_look(T0 + 500) == SHORTEST_LOOK  # overdue: soon, never a spin


async def test_a_nudge_for_the_followed_person_wakes_the_wait(home) -> None:
    mode, _, _, _, _ = home
    follow = await following(mode)
    follow._loop_of = asyncio.get_running_loop()
    follow.nudge(["ben"])  # somebody else moved
    await asyncio.sleep(0)
    assert not follow._wake.is_set()
    follow.nudge(["ana", "ben"])
    await asyncio.wait_for(follow._wait(30), 1)  # returns at once, not in 30 s
    assert not follow._wake.is_set()             # and the next wait is a wait again


async def test_a_nudge_while_nobody_is_followed_is_nothing(home) -> None:
    mode, _, _, _, _ = home
    await mode.start(["kitchen"])
    mode.follow._loop_of = asyncio.get_running_loop()
    mode.follow.nudge(["ana"])
    mode.follow.nudge()
    await asyncio.sleep(0)
    assert not mode.follow._wake.is_set()


def test_the_house_link_says_since_when_they_have_been_there() -> None:
    from types import SimpleNamespace

    from homeframe.music.follow import Sighting
    from homeframe.music.mode_link import FollowLink
    from homeframe.where.model import HIGH, Placement

    # Placed at 130 on a watch that has said "kitchen" since 100.
    where = SimpleNamespace(placement_of=lambda _person: Placement("kitchen", HIGH, since=130.0),
                            there_since=lambda _person: 100.0)
    link = FollowLink(SimpleNamespace(where=where))
    assert link.sighting("ana") == Sighting("kitchen", confident=True, since=100.0)


async def test_the_switch_going_off_mid_session_keeps_nothing_for_a_restart(home) -> None:
    mode, _, _, house, store = home
    follow = await following(mode)
    house.on = False
    await follow.tick(T0)
    assert follow.on is False and store.load_follow() == {}


async def test_a_look_that_keeps_failing_is_retried_at_the_tick_not_in_a_spin(home) -> None:
    mode, _, _, house, _ = home
    follow = await following(mode)
    house.put("living", since=T0 - 30)  # a move that is due at once, every look
    waits: list[float] = []

    async def wait(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 4:
            follow.person = None  # ends the loop

    async def broken(_now: float) -> None:
        raise RuntimeError("no")

    follow._wait, follow.tick = wait, broken
    await follow._loop()
    assert waits[1:] == [TICK_SECONDS] * 3
