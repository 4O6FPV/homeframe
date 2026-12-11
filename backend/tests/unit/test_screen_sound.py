"""A wall screen's sound played in rooms (music/screen_sound.py), against a
fake Music Assistant, a fake house and a made-up screen agent.

Nothing here can reach a speaker or a screen: the fake Music Assistant records
the commands, and the "agent" is a few lines that answer the server's
directive with the report a real one would send. What is protected:

  - off for the household: nothing is offered, a start is refused, and a
    screen's agent is told nothing at all
  - only a screen whose agent says it can is offered
  - the rooms play in step: one play on the leader, every other room joined
    to it, never a second pull of the stream; a TV-audio room is left out
  - the screen's own room: its speaker plays and the screen is silenced,
    unless the screen keeps its own speakers
  - never into a room that is asleep, busy or excluded
  - the token goes to the one screen's agent and to Music Assistant, and
    never to the screens' state or the command log
  - the capture stops when the session ends, when something else is played,
    and when the feature is turned off
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from homeframe.music.mode import ModeError, MusicMode
from homeframe.music.mode_settings import FollowSettings, ModeSettings, RoomSetting, SettingsStore
from homeframe.music.screen_sound import ScreenSoundService, home_address
from homeframe.storage.json_store import JsonStore
from tests.unit.test_music_mode import FakeLink, FakeMusic, player

ROOMS = [
    RoomSetting(id="kitchen", name="Kitchen", player_id="p-kitchen", normal_volume=25),
    RoomSetting(id="office", name="Office", player_id="p-office", normal_volume=35),
    RoomSetting(id="living", name="Living room", player_id="p-living", normal_volume=30),
    RoomSetting(id="bedroom", name="Bedroom", player_id="p-bedroom", normal_volume=20),
    RoomSetting(id="garage", name="Garage", player_id="p-garage", audio="tv", tv="tv-garage",
                normal_volume=None),
]


def screen(panel_id: str, name: str, room: str | None, **more) -> SimpleNamespace:
    return SimpleNamespace(id=panel_id, name=name, room_id=room, kind="agent",
                           platform="linux", sound_keep_speakers=False, **more)


class Panels:
    def __init__(self, *panels) -> None:
        self.by_id = {panel.id: panel for panel in panels}

    def get(self, panel_id):
        return self.by_id.get(panel_id)

    def list(self):
        return list(self.by_id.values())


class Home:
    """The service, its music mode, and screens whose agents answer."""

    def __init__(self, tmp_path) -> None:
        self.music, self.link = FakeMusic(), FakeLink()
        self.music.players["p-living"] = player("p-living", 60)
        self.music.players["p-bedroom"] = player("p-bedroom", 15)
        self.store = SettingsStore(JsonStore(tmp_path).collection("music_mode"))
        self.store.save(ModeSettings(rooms=ROOMS, idle_minutes=0, leader_order=["office"]))
        self.mode = MusicMode(self.music, self.store, self.link, settle=0)
        self.kitchen = screen("kitchen-screen", "Kitchen screen", "kitchen")
        self.hall = screen("hall-screen", "Hall screen", None)
        self.tablet = SimpleNamespace(id="tablet", name="Tablet", room_id="office", kind="agent",
                                      platform="android", sound_keep_speakers=False)
        self.sent: list[tuple[str, dict]] = []
        self.ctx = SimpleNamespace(
            av={}, panels=Panels(self.kitchen, self.hall, self.tablet), where=None,
            directives=SimpleNamespace(send=lambda pid, msg: self.sent.append((pid, msg))),
        )
        self.on = True
        self.sleeping: set[str] = set()
        self.answers = True  # whether a screen's agent answers a start
        self.sound = ScreenSoundService(
            self.ctx, mode=lambda: self.mode, enabled=lambda: self.on,
            asleep=lambda room: room in self.sleeping, sleep=self._agent, ready_wait=1.0)
        self.mode.screen_sound_view = self.sound.view
        self.mode.on_live_end = self.sound.live_ended
        # Both screens' agents have said they can.
        for panel, address in ((self.kitchen, "192.168.50.21"), (self.hall, "192.168.50.22")):
            self.sound.heard(panel, {"capable": True, "state": "off", "address": address,
                                     "port": 8797})

    async def _agent(self, _seconds: float) -> None:
        """A screen's agent between two looks: it read its config and says so."""
        if not self.answers:
            return
        for panel in (self.kitchen, self.hall):
            block = self.sound.agent_block(panel)
            said = self.ctx.av[panel.id]["screen_sound"]
            self.sound.heard(panel, {**said, "state": "ready" if block["on"] else "off",
                                     "rev": block["rev"] or None})

    def told(self, panel_id: str) -> int:
        return sum(1 for pid, msg in self.sent if pid == panel_id
                   and msg == {"type": "agent_config"})

    def plays(self) -> list[dict]:
        return self.music.commands("player_queues/play_media")


@pytest.fixture
def home(tmp_path) -> Home:
    return Home(tmp_path)


def rooms_in(mode) -> list[str]:
    return [r["id"] for r in mode.state()["rooms"] if r["in"]]


# --- off until the household turns it on ---------------------------------------------


async def test_off_for_the_household_nothing_is_offered_started_or_sent(home) -> None:
    home.on = False
    assert home.mode.state()["screen_sound"] is None
    assert home.sound.offered(home.kitchen) is False
    assert (await home.sound.choices("kitchen-screen")) == {"available": False}
    with pytest.raises(ModeError) as refused:
        await home.sound.start("kitchen-screen", ["office"])
    assert refused.value.code == "feature_off" and refused.value.status == 403
    assert home.sent == [] and home.plays() == []
    # A screen's agent is told nothing about it: its config and replies are
    # as they were before the feature existed.
    assert home.sound.served(home.kitchen) == {}
    assert home.sound.reply(home.kitchen) == {}


async def test_on_with_nothing_started_an_agent_is_told_off(home) -> None:
    assert home.sound.served(home.kitchen) == {"screen_sound": {"on": False, "rev": ""}}
    assert home.sound.reply(home.kitchen) == {"screen_sound_rev": ""}


# --- only a screen that can ----------------------------------------------------------


async def test_a_screen_without_the_capability_is_not_offered(home) -> None:
    home.sound.heard(home.hall, {"capable": False, "state": "off"})
    assert [s["screen"] for s in home.sound.sources()] == ["kitchen-screen"]
    assert home.sound.offered(home.hall) is False
    assert (await home.sound.choices("hall-screen")) == {"available": False}
    with pytest.raises(ModeError) as refused:
        await home.sound.start("hall-screen", ["office"])
    assert refused.value.code == "not_capable"
    assert home.sent == []
    # A tablet is never offered, whatever was said for it.
    home.sound.heard(home.tablet, {"capable": True, "state": "off", "address": "192.168.50.30"})
    assert home.sound.capable(home.tablet) is False
    # Nor a screen whose address is not on the home network.
    home.sound.heard(home.kitchen, {"capable": True, "state": "off", "address": "8.8.8.8"})
    assert home.sound.sources() == []


async def test_a_report_this_server_does_not_know_is_not_kept(home) -> None:
    before = dict(home.ctx.av["kitchen-screen"]["screen_sound"])
    home.sound.heard(home.kitchen, {"capable": "yes?", "state": "dancing"})
    home.sound.heard(home.kitchen, "nonsense")
    assert home.ctx.av["kitchen-screen"]["screen_sound"] == before


def test_only_a_home_network_address_is_ever_asked() -> None:
    assert home_address("192.168.50.21") == "192.168.50.21"
    assert home_address("10.1.2.3") == "10.1.2.3"
    for bad in ("8.8.8.8", "127.0.0.1", "screen.example", "", None, "fe80::1"):
        assert home_address(bad) is None


# --- in step: one stream, one group ----------------------------------------------------


async def test_three_rooms_are_one_play_on_the_leader_and_two_joins(home) -> None:
    state = await home.sound.start("hall-screen", ["kitchen", "office", "living"])

    plays = home.plays()
    assert len(plays) == 1                                  # one pull of the stream
    assert plays[0]["queue_id"] == "p-office" and plays[0]["option"] == "replace"
    block = home.sound.agent_block(home.hall)
    assert plays[0]["media"] == f"http://192.168.50.22:8797/sound/{block['token']}/screen.mp3"
    joins = home.music.commands("players/cmd/group_many")
    assert joins == [{"target_player": "p-office", "child_player_ids": ["p-kitchen", "p-living"]}]
    assert rooms_in(home.mode) == ["kitchen", "office", "living"]
    assert state["left_out"] == []
    assert state["screen_sound"]["on"] == {
        "screen": "hall-screen", "name": "Hall screen", "silenced": False, "left_out": []}


async def test_a_room_added_later_joins_the_group_and_is_not_played_to(home) -> None:
    await home.sound.start("hall-screen", ["office"])
    await home.mode.change_rooms(add=["living"])
    assert len(home.plays()) == 1
    assert home.music.commands("players/cmd/group_many")[-1] == {
        "target_player": "p-office", "child_player_ids": ["p-living"]}


async def test_a_tv_sound_room_is_left_out_and_cannot_be_added(home) -> None:
    state = await home.sound.start("hall-screen", ["office", "garage"])
    assert rooms_in(home.mode) == ["office"]
    assert state["left_out"] == [{"room": "garage", "name": "Garage", "why": "tv_sound"}]
    with pytest.raises(ModeError) as refused:
        await home.mode.change_rooms(add=["garage"])
    assert refused.value.code == "not_in_step"
    assert len(home.plays()) == 1
    with pytest.raises(ModeError) as none:
        await home.sound.start("hall-screen", ["garage"])
    assert none.value.code == "no_rooms"


async def test_a_tv_sound_room_already_in_the_session_leaves_it(home) -> None:
    await home.mode.start(["office", "garage"], "spotify://album/x")
    state = await home.sound.start("hall-screen")          # the rooms it already plays in
    assert rooms_in(home.mode) == ["office"]
    assert {"room": "garage", "name": "Garage", "why": "tv_sound"} in state["left_out"]
    assert [p["queue_id"] for p in home.plays()][-1] == "p-office"


# --- the screen's own room ---------------------------------------------------------------


async def test_the_screens_own_room_plays_through_its_speaker_and_the_screen_is_silenced(
    home,
) -> None:
    state = await home.sound.start("kitchen-screen", ["kitchen", "living"])
    assert rooms_in(home.mode) == ["kitchen", "living"]
    assert home.sound.agent_block(home.kitchen)["mute"] is True
    assert state["screen_sound"]["on"]["silenced"] is True


async def test_a_screen_set_to_keep_its_speakers_stays_out_of_its_rooms_speaker(home) -> None:
    home.kitchen.sound_keep_speakers = True
    state = await home.sound.start("kitchen-screen", ["kitchen", "living"])
    assert rooms_in(home.mode) == ["living"]
    assert home.sound.agent_block(home.kitchen)["mute"] is False
    assert state["left_out"] == [{"room": "kitchen", "name": "Kitchen", "why": "own_speakers"}]


async def test_other_rooms_only_the_screen_keeps_its_own_sound(home) -> None:
    await home.sound.start("kitchen-screen", ["living"])
    assert home.sound.agent_block(home.kitchen)["mute"] is False
    # A screen with no room of its own is never silenced.
    await home.sound.start("hall-screen", ["kitchen"])
    assert home.sound.agent_block(home.hall)["mute"] is False


async def test_the_picker_says_what_each_room_would_do(home) -> None:
    home.sleeping.add("bedroom")
    home.music.players["p-living"]["playback_state"] = "playing"
    choices = await home.sound.choices("kitchen-screen")
    assert choices["available"] is True and choices["name"] == "Kitchen screen"
    assert {room["id"]: room["why"] for room in choices["rooms"]} == {
        "kitchen": None, "office": None, "living": "busy", "bedroom": "asleep",
        "garage": "tv_sound"}
    assert [room["id"] for room in choices["rooms"] if room["own"]] == ["kitchen"]
    assert choices["own_room"] == {"id": "kitchen", "name": "Kitchen", "keeps_speakers": False}


# --- the rooms it stays out of -----------------------------------------------------------


async def test_not_into_a_room_that_is_asleep_or_busy(home) -> None:
    home.sleeping.add("bedroom")
    home.music.players["p-living"]["playback_state"] = "playing"
    state = await home.sound.start("hall-screen", ["office", "bedroom", "living"])
    assert rooms_in(home.mode) == ["office"]
    assert {entry["room"]: entry["why"] for entry in state["left_out"]} == {
        "bedroom": "asleep", "living": "busy"}
    with pytest.raises(ModeError) as refused:
        await home.sound.start("hall-screen", ["bedroom"])
    assert refused.value.code == "no_rooms"


async def test_a_never_follow_room_can_be_picked_by_hand(home) -> None:
    """That list keeps music from moving into a room by itself. Somebody who
    picks the room chose it."""
    home.store.save(ModeSettings(rooms=ROOMS, idle_minutes=0, leader_order=["office"],
                                 follow=FollowSettings(excluded_rooms=["office"])))
    choices = await home.sound.choices("hall-screen")
    assert {room["id"]: room["why"] for room in choices["rooms"]}["office"] is None
    state = await home.sound.start("hall-screen", ["office"])
    assert rooms_in(home.mode) == ["office"] and state["left_out"] == []


async def test_it_starts_with_no_music_session_and_nothing_playing(home) -> None:
    """From music mode's start view: no session yet, the rooms picked there.
    The session it makes has the screen's sound as its source."""
    assert home.mode.active is False
    offered = home.mode.state()["screen_sound"]
    assert offered["on"] is None
    assert {"screen": "hall-screen", "name": "Hall screen"} in offered["sources"]
    state = await home.sound.start("hall-screen", ["office", "bedroom"])
    assert state["active"] is True and rooms_in(home.mode) == ["office", "bedroom"]
    assert state["screen_sound"]["on"]["screen"] == "hall-screen"
    assert len(home.plays()) == 1


async def test_an_unknown_room_or_screen_is_refused(home) -> None:
    with pytest.raises(ModeError) as room:
        await home.sound.start("hall-screen", ["attic"])
    assert room.value.code == "unknown_room"
    with pytest.raises(ModeError) as nobody:
        await home.sound.start("no-such-screen", ["office"])
    assert nobody.value.code == "unknown_screen"
    assert home.plays() == []


# --- the token ------------------------------------------------------------------------------


async def test_the_token_reaches_the_screen_and_the_speakers_and_nobody_else(home) -> None:
    await home.sound.start("hall-screen", ["office"])
    token = home.sound.agent_block(home.hall)["token"]
    assert len(token) >= 24
    # The other screen's agent is told nothing of it.
    assert home.sound.agent_block(home.kitchen) == {"on": False, "rev": ""}
    assert home.sound.reply(home.hall) == {
        "screen_sound_rev": home.sound.agent_block(home.hall)["rev"]}
    # What Music Assistant now says is playing is the stream, by its address.
    stream = home.plays()[0]["media"]
    home.music.queue["current_item"] = {
        "queue_item_id": "live1", "name": stream, "duration": None,
        "media_item": {"uri": stream, "name": stream}}
    home.music.items = [home.music.queue["current_item"]]
    await home.mode.refresh_queue()
    state = home.mode.state()
    assert token not in json.dumps(state)
    assert state["now_playing"]["title"] == "Hall screen"
    assert state["now_playing"]["uri"] == "screen-sound:hall-screen"
    assert state["now_playing"]["live"] is True
    assert token not in json.dumps(home.link.panel_pushes)


async def test_a_screen_that_does_not_answer_starts_nothing(home) -> None:
    home.answers = False
    with pytest.raises(ModeError) as refused:
        await home.sound.start("hall-screen", ["office"])
    assert refused.value.code == "screen_not_ready" and refused.value.status == 504
    assert home.plays() == [] and home.mode.active is False
    assert home.sound.agent_block(home.hall) == {"on": False, "rev": ""}
    assert home.told("hall-screen") == 2                    # asked, then told to stop


# --- stopping ------------------------------------------------------------------------------


async def test_ending_music_mode_stops_the_capture(home) -> None:
    await home.sound.start("hall-screen", ["office", "living"])
    assert home.sound.agent_block(home.hall)["on"] is True
    told = home.told("hall-screen")
    await home.mode.end()
    assert home.sound.agent_block(home.hall) == {"on": False, "rev": ""}
    assert home.told("hall-screen") == told + 1
    assert home.mode.state()["screen_sound"]["on"] is None
    assert home.mode.live is None


async def test_stopping_the_source_ends_the_session_and_the_capture(home) -> None:
    await home.sound.start("hall-screen", ["office", "living"])
    state = await home.sound.stop()
    assert state["active"] is False
    assert home.sound.agent_block(home.hall)["on"] is False
    assert {"queue_id": "p-office"} in home.music.commands("player_queues/stop")
    # Stopping again is nothing.
    assert (await home.sound.stop())["active"] is False


async def test_playing_something_else_stops_the_capture_and_keeps_the_music(home) -> None:
    await home.sound.start("hall-screen", ["office"])
    await home.mode.play("spotify://album/x", "replace")
    assert home.sound.agent_block(home.hall)["on"] is False
    assert home.mode.active is True and home.mode.live is None


async def test_another_screen_takes_over_and_the_first_is_told_to_stop(home) -> None:
    await home.sound.start("hall-screen", ["office"])
    told = home.told("hall-screen")
    await home.sound.start("kitchen-screen", ["office"])
    assert home.sound.agent_block(home.hall) == {"on": False, "rev": ""}
    assert home.told("hall-screen") == told + 1
    assert home.sound.agent_block(home.kitchen)["on"] is True
    assert home.mode.state()["screen_sound"]["on"]["screen"] == "kitchen-screen"
    assert home.mode.active is True


async def test_turning_the_feature_off_stops_the_capture(home) -> None:
    await home.sound.start("hall-screen", ["office"])
    home.on = False
    home.sound.feature_changed()
    assert home.mode.live is None
    # The screen is still serving: it is told to stop, not left alone.
    assert home.sound.served(home.hall) == {"screen_sound": {"on": False, "rev": ""}}
    assert home.sound.reply(home.hall) == {"screen_sound_rev": ""}
    assert home.mode.state()["screen_sound"] is None


async def test_the_switch_in_the_admin_is_heard_at_once(home) -> None:
    """Features → off (api/features.py) stops the stream then, and screens
    with music mode open are told: not at the screen's next report."""
    from homeframe.music.mode_link import screen_sound_switched

    await home.sound.start("hall-screen", ["office"])
    told = home.told("hall-screen")
    home.ctx._screen_sound = home.sound  # noqa: SLF001 - as mode_link keeps it
    home.ctx._music_mode = home.mode  # noqa: SLF001
    home.on = False
    screen_sound_switched(home.ctx)
    assert home.mode.live is None
    assert home.told("hall-screen") == told + 1
    assert home.sound.agent_block(home.hall) == {"on": False, "rev": ""}
