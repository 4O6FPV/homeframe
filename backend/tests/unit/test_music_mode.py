"""Music mode's session (music/mode.py), against a fake Music Assistant and house.

Nothing here can reach a real speaker: the fake records the commands, and the
assertions are on those. What is protected, in the order a household notices it:

  - leaving music mode puts every room back, never louder than its normal level,
    and turns off only the TVs that were off before
  - the speaker rooms are one native group under a stable leader, and a leader
    that leaves hands the music on instead of stopping it
  - a TV-audio room plays the leader's track, not a queue of its own
  - the global volume keeps the rooms' balance, even through zero
  - screens are told about changes, not about the clock ticking
"""

from __future__ import annotations

import asyncio
import copy

import pytest

from homeframe.music.client import MusicError
from homeframe.music.mode import ModeError, MusicMode, cover, scaled_volumes
from homeframe.music.mode_link import Link, default_rooms
from homeframe.music.mode_settings import ModeSettings, RoomSetting, SettingsStore
from homeframe.storage.json_store import JsonStore


def player(pid: str, volume: int = 30, *, groupable: bool = True, available: bool = True) -> dict:
    return {
        "player_id": pid, "name": pid, "type": "player", "available": available,
        "volume_level": volume, "volume_muted": False, "playback_state": "idle",
        "can_group_with": ["sonos"] if groupable else [], "synced_to": None,
    }


def item(item_id: str, uri: str, title: str = "Song") -> dict:
    return {
        "queue_item_id": item_id, "name": title, "duration": 200,
        "media_item": {"uri": uri, "name": title, "artists": [{"name": "Band"}],
                       "album": {"name": "Album"}},
        "image": {"path": "https://img.example/a.jpg", "provider": "x"},
    }


class FakeMusic:
    def __init__(self) -> None:
        self.players = {
            "p-kitchen": player("p-kitchen", 20),
            "p-office": player("p-office", 40),
            "p-garage": player("p-garage", 50, groupable=False),
        }
        self.queue = {"queue_id": "p-kitchen", "state": "playing", "current_index": 0,
                      "elapsed_time": 10.0, "elapsed_time_last_updated": 1000.0,
                      "shuffle_enabled": False, "repeat_mode": "off", "items": 3,
                      "current_item": item("q1", "spotify://track/1")}
        self.items = [item("q1", "spotify://track/1"), item("q2", "spotify://track/2"),
                      item("q3", "spotify://track/3")]
        self.sent: list[tuple[str, dict]] = []
        self.fail: set[str] = set()
        self.listeners = []
        self.connects = []
        self.connected = True
        # Music Assistant 2.11 logs "can not be grouped" and returns None when it
        # holds speakers through different Sonos providers.
        self.refuse_group = False

    def listen(self, cb) -> None:
        self.listeners.append(cb)

    def on_connect(self, cb) -> None:
        self.connects.append(cb)

    def commands(self, name: str) -> list[dict]:
        return [args for cmd, args in self.sent if cmd == name]

    async def command(self, cmd: str, args: dict | None = None):
        args = args or {}
        self.sent.append((cmd, args))
        if cmd in self.fail:
            raise MusicError("nope", code="rejected")
        if cmd == "players/all":
            return [copy.deepcopy(p) for p in self.players.values()]
        if cmd == "player_queues/get":
            return copy.deepcopy(self.queue)
        if cmd == "player_queues/items":
            return copy.deepcopy(self.items)
        if cmd == "players/cmd/volume_set":
            self.players[args["player_id"]]["volume_level"] = args["volume_level"]
        if cmd == "players/cmd/volume_mute":
            self.players[args["player_id"]]["volume_muted"] = args["muted"]
        if cmd == "players/cmd/group_many" and not self.refuse_group:
            lead = self.players[args["target_player"]]
            members = lead.get("group_members") or [args["target_player"]]
            children = [c for c in args["child_player_ids"] if c not in members]
            lead["group_members"] = members + children
        if cmd == "players/cmd/ungroup":
            for lead in self.players.values():
                members = lead.get("group_members") or []
                if args["player_id"] in members:
                    lead["group_members"] = [m for m in members if m != args["player_id"]]
        return None


class FakeLink:
    def __init__(self) -> None:
        self.screens: dict[str, bool | None] = {"tv-office": True, "tv-garage": False}
        self.powered_on: list[str] = []
        self.powered_off: list[str] = []
        self.tv_messages: list[tuple[str, dict]] = []
        self.broadcasts: list[dict] = []
        self.panel_pushes: list[dict] = []
        self.joined: list[tuple[str, list[str]]] = []
        self.unjoined: list[str] = []

    def tv_screen(self, tv_id):
        return self.screens.get(tv_id)

    async def tv_power_on(self, tv_id):
        self.powered_on.append(tv_id)
        return None

    async def tv_power_off(self, tv_id):
        self.powered_off.append(tv_id)
        return None

    async def tv_send(self, tv_id, message):
        self.tv_messages.append((tv_id, message))
        return True

    async def tv_broadcast(self, message):
        self.broadcasts.append(message)

    def panels_send_all(self, message):
        self.panel_pushes.append(message)

    def panel_send(self, key, message):
        self.panel_pushes.append(message)

    async def discover(self, music, settings):
        return {"rooms": []}

    async def speaker_join(self, leader, members):
        self.joined.append((leader, list(members)))
        return None

    async def speaker_unjoin(self, player_id):
        self.unjoined.append(player_id)
        return None


ROOMS = [
    RoomSetting(id="kitchen", name="Kitchen", player_id="p-kitchen", normal_volume=25),
    RoomSetting(id="office", name="Office", player_id="p-office", tv="tv-office",
                normal_volume=35, start_volume=30),
    RoomSetting(id="garage", name="Garage", player_id="p-garage", audio="tv", tv="tv-garage",
                normal_volume=None, everywhere=False),
]


@pytest.fixture
def house(tmp_path):
    music, link = FakeMusic(), FakeLink()
    store = SettingsStore(JsonStore(tmp_path).collection("music_mode"))
    store.save(ModeSettings(rooms=ROOMS, leader_order=["office"]))
    mode = MusicMode(music, store, link, settle=0)
    return mode, music, link, store


async def drain():
    for _ in range(5):
        await asyncio.sleep(0)


# --- start ---------------------------------------------------------------------


async def test_a_silent_group_refusal_is_grouped_natively_and_undone_at_the_end(house) -> None:
    """Music Assistant 2.11 holds some Sonos speakers through its S1 provider and
    others through its Sonos one; asked to group across them it logs "can not be
    grouped" and returns nothing. The group is checked, and the speaker it left
    out joins through Home Assistant's Sonos integration (2026-11-26)."""
    mode, music, link, _ = house
    music.refuse_group = True
    await mode.start(["kitchen", "office"])
    assert link.joined == [("p-office", ["p-kitchen"])]
    await mode.end()
    assert link.unjoined == ["p-kitchen"]


async def test_a_group_music_assistant_made_needs_no_native_join(house) -> None:
    mode, music, link, _ = house
    await mode.start(["kitchen", "office"])
    assert link.joined == []
    await mode.end()
    assert link.unjoined == []


async def test_start_groups_the_speakers_under_the_preferred_leader(house) -> None:
    mode, music, link, _ = house
    state = await mode.start(["kitchen", "office"], "spotify://album/x", "replace")

    assert music.commands("players/cmd/group_many") == [
        {"target_player": "p-office", "child_player_ids": ["p-kitchen"]}
    ]
    assert music.commands("player_queues/play_media") == [
        {"queue_id": "p-office", "media": "spotify://album/x", "option": "replace"}
    ]
    assert state["active"] is True
    assert [r["id"] for r in state["rooms"] if r["in"]] == ["kitchen", "office"]
    # The office's start volume; the kitchen keeps what it had.
    assert music.players["p-office"]["volume_level"] == 30
    assert music.players["p-kitchen"]["volume_level"] == 20


async def test_everywhere_is_the_rooms_marked_for_it(house) -> None:
    mode, _, _, _ = house
    state = await mode.start("all")
    assert {r["id"] for r in state["rooms"] if r["in"]} == {"kitchen", "office"}


async def test_without_a_uri_start_resumes(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen"])
    assert music.commands("player_queues/play") == [{"queue_id": "p-kitchen"}]
    assert music.commands("player_queues/play_media") == []


async def test_a_tv_is_woken_only_when_it_was_off_and_always_opened(house) -> None:
    mode, _, link, _ = house
    await mode.start(["office", "garage"])
    await drain()
    # The office TV was on: no power command, only the screen.
    assert link.powered_on == ["tv-garage"]
    opened = [tv for tv, m in link.tv_messages if m["type"] == "music_mode_open"]
    assert sorted(opened) == ["tv-garage", "tv-office"]


async def test_the_start_answers_before_the_tvs_are_awake_and_the_end_waits_for_them(house) -> None:
    """Waking the sets made an 18 s start; the TV app gave up at 8 s and said
    the server wasn't answering while the music played (2026-11-27)."""
    mode, music, link, _ = house
    awake = asyncio.Event()
    woken = link.tv_power_on

    async def slow_wake(tv_id):
        await awake.wait()
        return await woken(tv_id)

    link.tv_power_on = slow_wake
    state = await asyncio.wait_for(mode.start(["kitchen", "garage"], uri="spotify://track/9"), 1)
    assert state["active"] is True
    assert music.commands("player_queues/play_media")
    assert link.powered_on == []
    ending = asyncio.ensure_future(mode.end())
    await drain()
    assert not ending.done()           # the set being woken is not left on after the end
    awake.set()
    await asyncio.wait_for(ending, 1)
    await drain()
    assert link.powered_on == ["tv-garage"] and link.powered_off == ["tv-garage"]


async def test_an_unavailable_room_is_reported_not_fatal(house) -> None:
    mode, music, _, _ = house
    music.players["p-kitchen"]["available"] = False
    state = await mode.start(["kitchen", "office"])
    kitchen = next(r for r in state["rooms"] if r["id"] == "kitchen")
    assert kitchen == {**kitchen, "in": False, "available": False}
    assert music.commands("players/cmd/group_many") == []


async def test_nothing_available_is_an_error(house) -> None:
    mode, music, _, _ = house
    for p in music.players.values():
        p["available"] = False
    with pytest.raises(ModeError) as err:
        await mode.start(["kitchen"])
    assert err.value.code == "unavailable"


async def test_an_unknown_room_is_refused(house) -> None:
    mode, _, _, _ = house
    with pytest.raises(ModeError) as err:
        await mode.start(["attic"])
    assert err.value.code == "unknown_room"


async def test_controls_before_start_are_refused(house) -> None:
    mode, _, _, _ = house
    with pytest.raises(ModeError) as err:
        await mode.transport("play")
    assert err.value.status == 409


# --- the end -------------------------------------------------------------------


async def test_end_puts_every_room_back_never_above_normal(house) -> None:
    mode, music, link, store = house
    music.players["p-kitchen"]["volume_level"] = 60  # loud before music mode
    await mode.start(["kitchen", "office", "garage"])
    await mode.volume(90, room="office")

    state = await mode.end()
    await drain()

    assert state["active"] is False
    assert music.commands("player_queues/stop")[0] == {"queue_id": "p-office"}
    assert {"queue_id": "p-garage"} in music.commands("player_queues/stop")
    # One speaker at a time (ungroup_many fails whole when one refuses).
    assert music.commands("players/cmd/ungroup_many") == []
    assert {"player_id": "p-kitchen"} in music.commands("players/cmd/ungroup")
    # Clamped to normal (kitchen 60 -> 25), back to before (office 40 -> 35 cap),
    # no cap for the garage (50).
    assert music.players["p-kitchen"]["volume_level"] == 25
    assert music.players["p-office"]["volume_level"] == 35
    assert music.players["p-garage"]["volume_level"] == 50
    closes = {tv: m["restore"] for tv, m in link.tv_messages if m["type"] == "music_mode_close"}
    # The garage was off and music mode woke it: the server puts it to sleep,
    # and the TV is told "home" so it does not press its own (toggle) power too.
    assert closes == {"tv-office": "home", "tv-garage": "home"}
    # Only the TV that was off, and that music mode turned on, goes off again.
    assert link.powered_off == ["tv-garage"]
    assert store.load_session()["active"] is False


async def test_a_tv_nothing_could_read_that_music_mode_woke_is_put_back_off(house) -> None:
    """None (the bedroom's CEC reading before the TV has spoken) is "not known", not
    "on": music mode wakes the TV, and leaving puts it back to sleep."""
    mode, _, link, _ = house
    link.screens["tv-garage"] = None
    await mode.start(["garage"])
    await drain()
    assert "tv-garage" in link.powered_on

    await mode.end()

    await drain()

    assert link.powered_off == ["tv-garage"]


async def test_a_soundbar_its_woken_set_took_to_tv_is_given_the_music_back(house) -> None:
    """The living room alone: waking its set switched the Arc to the TV input
    (Sonos TV autoplay) 10 s into the music, and the session sat idle; as a
    member it dropped out of the group for ~8 s each time (2026-11-27)."""
    mode, music, link, _ = house
    mode._soundbar_watch, mode._soundbar_poll = 1.0, 0.01
    sources = {"p-office": "Line-in"}
    link.speaker_source = lambda player: sources.get(player)
    link.speaker_has_tv_input = lambda player: player == "p-office"
    link.screens["tv-office"] = False             # off: music mode wakes it
    await mode.start(["office"], uri="spotify://track/1")
    await asyncio.sleep(0.05)
    sources["p-office"] = "TV"                     # the set came on and took its soundbar
    await asyncio.sleep(0.1)
    replays = music.commands("player_queues/play_index")
    assert replays and replays[-1]["queue_id"] == "p-office"
    assert replays[-1]["index"] == "q1" and replays[-1]["seek_position"] == 10
    assert any(c["action"] == "soundbar_back" for c in mode.commands())
    await mode.end()


async def test_a_soundbar_member_taken_by_its_set_is_joined_again_at_once(house) -> None:
    mode, music, link, _ = house
    mode._soundbar_watch, mode._soundbar_poll = 1.0, 0.01
    sources = {}
    link.speaker_source = lambda player: sources.get(player)
    link.speaker_has_tv_input = lambda player: player == "p-office"
    link.screens["tv-office"] = False
    await mode.start(["kitchen"])
    await mode.change_rooms(add=["office"])
    groups = len(music.commands("players/cmd/group_many"))
    sources["p-office"] = "TV"
    await asyncio.sleep(0.1)
    assert len(music.commands("players/cmd/group_many")) > groups
    assert music.commands("players/cmd/group_many")[-1]["child_player_ids"] == ["p-office"]


async def test_a_speaker_without_a_tv_input_is_not_watched(house) -> None:
    mode, music, link, _ = house
    mode._soundbar_watch, mode._soundbar_poll = 1.0, 0.01
    link.speaker_source = lambda player: "TV"
    link.speaker_has_tv_input = lambda player: False
    link.screens["tv-office"] = False
    await mode.start(["office"], uri="spotify://track/1")
    await asyncio.sleep(0.1)
    assert not music.commands("player_queues/play_index")


async def test_the_end_answers_before_the_tvs_are_off_and_a_start_waits_for_them(house) -> None:
    """The bedroom's "TV off" script waits up to 20 s for its set: a 17 s end
    (2026-11-27). The sets go off after the answer, together."""
    mode, music, link, _ = house
    link.screens["tv-garage"] = False
    await mode.start(["kitchen", "garage"])
    await drain()
    asleep = asyncio.Event()
    sleeps = link.tv_power_off

    async def slow_off(tv_id):
        await asleep.wait()
        return await sleeps(tv_id)

    link.tv_power_off = slow_off
    state = await asyncio.wait_for(mode.end(), 1)
    assert state["active"] is False and link.powered_off == []
    starting = asyncio.ensure_future(mode.start(["kitchen", "garage"]))
    await drain()
    assert not starting.done()          # it reads the set once it is off
    asleep.set()
    await asyncio.wait_for(starting, 1)
    await drain()
    assert link.powered_off == ["tv-garage"] and link.powered_on.count("tv-garage") == 2


async def test_a_tv_slept_by_the_last_end_is_off_whatever_its_lagging_reading(house) -> None:
    """End, then a new start 9 s later: the bedroom's reading still said "on",
    so the new session took its set as on and left it on (2026-11-27)."""
    mode, _, link, _ = house
    link.screens["tv-garage"] = False
    await mode.start(["garage"])
    await drain()
    await mode.end()
    await drain()
    assert link.powered_off == ["tv-garage"]
    link.screens["tv-garage"] = True            # the reading has not caught up
    await mode.start(["garage"])
    await drain()
    await mode.end()
    await drain()
    assert link.powered_off == ["tv-garage", "tv-garage"]


async def test_end_goes_on_when_a_speaker_does_not_answer(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen", "office"])
    music.fail.add("player_queues/stop")
    music.fail.add("players/cmd/ungroup")
    state = await mode.end()
    assert state["active"] is False
    assert music.commands("players/cmd/volume_set")


async def test_idle_ends_the_session(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen"])
    mode._queue["state"] = "paused"
    mode._touched = 0
    await mode.tick(now=1000.0)
    assert mode.state()["active"] is True
    await mode.tick(now=1000.0 + 31 * 60)
    assert mode.state()["active"] is False


async def test_idle_zero_never_ends(house) -> None:
    mode, _, _, store = house
    store.save(ModeSettings(rooms=ROOMS, idle_minutes=0))
    await mode.start(["kitchen"])
    mode._queue["state"] = "paused"
    mode._touched = 0
    await mode.tick(now=1.0)
    await mode.tick(now=1e9)
    assert mode.state()["active"] is True


async def test_a_session_survives_a_restart(house) -> None:
    mode, music, link, store = house
    await mode.start(["kitchen", "office"])
    again = MusicMode(music, store, link, settle=0)
    again.resume()
    await drain()
    assert again.state()["active"] is True
    await again.end()
    assert music.players["p-kitchen"]["volume_level"] == 20


# --- rooms mid-play ------------------------------------------------------------


async def test_adding_and_removing_a_member(house) -> None:
    mode, music, link, _ = house
    await mode.start(["office"])
    await mode.change_rooms(add=["kitchen"])
    assert music.commands("players/cmd/group_many")[-1] == {
        "target_player": "p-office", "child_player_ids": ["p-kitchen"]}

    music.players["p-kitchen"]["volume_level"] = 80
    await mode.change_rooms(remove=["kitchen"])
    # The speaker's own unjoin first; Music Assistant's ungroup while it still
    # holds it; and no stop (it would be redirected to the leader).
    assert link.unjoined == ["p-kitchen"]
    assert music.commands("players/cmd/ungroup")[-1] == {"player_id": "p-kitchen"}
    assert music.commands("players/cmd/stop") == []
    assert music.players["p-kitchen"]["volume_level"] == 20


async def test_the_leader_leaving_hands_the_music_on(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen", "office"])
    await mode.change_rooms(remove=["office"])
    assert music.commands("players/cmd/set_members") == [
        {"target_player": "p-office", "player_ids_to_remove": ["p-office"]}
    ]
    assert mode._leader == "p-kitchen"
    assert music.commands("player_queues/transfer") == []


async def test_a_refused_handover_transfers_the_queue(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen", "office"])
    music.fail.add("players/cmd/set_members")
    await mode.change_rooms(remove=["office"])
    assert music.commands("player_queues/transfer") == [
        {"source_queue_id": "p-office", "target_queue_id": "p-kitchen", "auto_play": True}
    ]
    assert mode._leader == "p-kitchen"


async def test_removing_the_last_room_ends(house) -> None:
    mode, _, _, _ = house
    await mode.start(["kitchen"])
    state = await mode.change_rooms(remove=["kitchen"])
    assert state["active"] is False


async def test_a_speaker_joining_a_tv_only_session_takes_the_queue(house) -> None:
    mode, music, _, _ = house
    await mode.start(["garage"])
    assert mode._leader == "p-garage"
    await mode.change_rooms(add=["kitchen"])
    assert music.commands("player_queues/transfer") == [
        {"source_queue_id": "p-garage", "target_queue_id": "p-kitchen", "auto_play": True}
    ]
    assert mode._leader == "p-kitchen"
    assert "p-garage" in mode._followers


# --- the TV-audio room follows -------------------------------------------------


async def test_a_tv_room_plays_the_leaders_track_and_its_pause(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen", "garage"])
    await mode.mirror()
    plays = [a for a in music.commands("player_queues/play_media") if a["queue_id"] == "p-garage"]
    assert plays == [{"queue_id": "p-garage", "media": "spotify://track/1", "option": "replace"}]
    assert any(a["queue_id"] == "p-garage" for a in music.commands("player_queues/seek"))

    # The same track again is not restarted.
    await mode.mirror()
    assert len([a for a in music.commands("player_queues/play_media")
                if a["queue_id"] == "p-garage"]) == 1

    mode._queue["state"] = "paused"
    mode._players["p-garage"]["playback_state"] = "playing"
    await mode.mirror()
    assert {"queue_id": "p-garage"} in music.commands("player_queues/pause")


async def test_a_drifting_tv_room_is_seeked_back(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen", "garage"])
    await mode.mirror()
    seeks = len(music.commands("player_queues/seek"))
    follower = mode._followers["p-garage"]
    follower["corrected"] = 0
    import time

    now = time.time()
    mode._queue.update(elapsed_time=100.0, elapsed_time_last_updated=now)
    mode._players["p-garage"].update(playback_state="playing", elapsed_time=90.0,
                                    elapsed_time_last_updated=now)
    await mode.mirror()
    assert len(music.commands("player_queues/seek")) == seeks + 1
    assert music.commands("player_queues/seek")[-1]["position"] in (100, 101)


# --- volume ----------------------------------------------------------------------


def test_global_volume_keeps_the_balance_through_zero() -> None:
    levels, balance = scaled_volumes({"a": 20, "b": 40}, 20, {})
    assert levels == {"a": 10, "b": 20}
    levels, balance = scaled_volumes(levels, 0, balance)
    assert levels == {"a": 0, "b": 0}
    levels, balance = scaled_volumes(levels, 40, balance)
    assert levels == {"a": 20, "b": 40}


async def test_global_volume_sets_every_room(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen", "office"])  # office starts at 30, kitchen 20
    state = await mode.volume(60)
    assert music.players["p-office"]["volume_level"] == 60
    assert music.players["p-kitchen"]["volume_level"] == 40
    assert state["volume"] == 60


async def test_mute_one_room(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen", "office"])
    await mode.mute(True, room="kitchen")
    assert music.commands("players/cmd/volume_mute") == [{"player_id": "p-kitchen", "muted": True}]
    with pytest.raises(ModeError):
        await mode.mute(True, room="garage")


# --- transport, mode, queue -------------------------------------------------------


async def test_transport_goes_to_the_leaders_queue(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen", "office"])
    await mode.transport("next")
    await mode.transport("seek", 42.7)
    assert music.commands("player_queues/next") == [{"queue_id": "p-office"}]
    assert music.commands("player_queues/seek")[-1] == {"queue_id": "p-office", "position": 42}
    await mode.mode(shuffle=True, repeat="all")
    assert music.commands("player_queues/shuffle") == [
        {"queue_id": "p-office", "shuffle_enabled": True}]
    assert music.commands("player_queues/repeat") == [
        {"queue_id": "p-office", "repeat_mode": "all"}]


async def test_queue_move_is_a_shift_from_where_it_is(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen"])
    await mode.queue("move", "q3", 1)
    assert music.commands("player_queues/move_item") == [
        {"queue_id": "p-kitchen", "queue_item_id": "q3", "pos_shift": -1}]
    await mode.queue("remove", "q2")
    assert music.commands("player_queues/delete_item") == [
        {"queue_id": "p-kitchen", "item_id_or_index": "q2"}]
    await mode.queue("play_index", "q2")
    assert music.commands("player_queues/play_index") == [{"queue_id": "p-kitchen", "index": "q2"}]


async def test_play_into_the_session(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen"])
    await mode.play("spotify://track/9", "next")
    assert music.commands("player_queues/play_media")[-1] == {
        "queue_id": "p-kitchen", "media": "spotify://track/9", "option": "next"}


# --- state and pushes ---------------------------------------------------------------


async def test_state_shape(house) -> None:
    mode, _, _, _ = house
    state = await mode.start(["kitchen"])
    playing = state["now_playing"]
    assert playing["title"] == "Song" and playing["artist"] == "Band"
    assert playing["position"] == 10.0 and playing["position_at"] == 1000.0
    assert playing["image"].startswith("/api/media/cover?w=1024&url=https%3A")
    assert [i["id"] for i in state["queue"]["items"]] == ["q1", "q2", "q3"]
    assert state["queue"]["index"] == 0
    assert set(state) == {"active", "rooms", "volume", "all_muted", "now_playing", "queue",
                          "shuffle", "repeat", "started_at", "updated_at", "now", "consistency",
                          "follow", "screen_sound"}
    # A screen's sound as the source (#265): nothing until the household turns it on.
    assert state["screen_sound"] is None


async def test_events_update_the_picture_and_the_clock_alone_does_not_push(house) -> None:
    mode, music, link, _ = house
    await mode.start(["kitchen"])
    pushed = len(link.panel_pushes)
    (listener,) = music.listeners
    import time

    now = time.time()
    mode._queue.update(state="playing", elapsed_time=50.0, elapsed_time_last_updated=now)
    await mode.push()
    pushed = len(link.panel_pushes)
    # Position moving on schedule: nothing to tell.
    mode._queue.update(elapsed_time=50.0 + (time.time() - now) + 0.1,
                       elapsed_time_last_updated=time.time())
    await mode.push()
    assert len(link.panel_pushes) == pushed
    # A new track: told, to panels and TVs alike.
    listener({"event": "queue_updated", "object_id": "p-kitchen",
              "data": {**mode._queue, "current_item": item("q2", "spotify://track/2", "Two")}})
    await mode.push()
    assert link.panel_pushes[-1]["state"]["now_playing"]["title"] == "Two"
    assert link.broadcasts[-1]["type"] == "music_mode"


async def test_pushes_are_coalesced(house) -> None:
    mode, music, link, _ = house
    await mode.start(["kitchen"])
    before = len(link.panel_pushes)
    (listener,) = music.listeners
    for n in range(40):
        listener({"event": "player_updated", "object_id": "p-kitchen",
                  "data": {**music.players["p-kitchen"], "volume_level": n}})
    await asyncio.sleep(0.6)
    sent = len(link.panel_pushes) - before
    assert 1 <= sent <= 4
    assert link.panel_pushes[-1]["state"]["rooms"][0]["volume"] == 39


async def test_a_reconnect_reads_the_picture_again(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen"])
    reads = len(music.commands("players/all"))
    (on_connect,) = music.connects
    on_connect()
    await drain()
    assert len(music.commands("players/all")) == reads + 1


def test_cover_only_public_urls() -> None:
    assert cover({"path": "/local/x.jpg"}, 256) is None
    assert cover("https://i.example/x.jpg", 256).startswith("/api/media/cover?w=256&url=")


# --- settings and discovery ----------------------------------------------------------


def test_settings_validation() -> None:
    with pytest.raises(ValueError):
        ModeSettings(rooms=[ROOMS[0], ROOMS[0]])
    with pytest.raises(ValueError):
        RoomSetting(id="a", name="A", player_id="p", start_volume=101)
    with pytest.raises(ValueError):
        RoomSetting(id="Bad Id", name="A", player_id="p")
    assert ModeSettings().idle_minutes == 30


def test_default_rooms_from_the_house() -> None:
    areas = [{"id": "kitchen", "name": "Kitchen"}, {"id": "garage", "name": "Garage"},
             {"id": "hall", "name": "Hall"}]
    entities = [
        {"entity_id": "media_player.k", "unique_id": "p-kitchen", "area_id": "kitchen",
         "name": "K"},
        {"entity_id": "media_player.g", "unique_id": "p-garage", "area_id": None, "name": "G"},
        {"entity_id": "media_player.all", "unique_id": "grp", "area_id": "hall", "name": "All"},
    ]
    players = [player("p-kitchen"), player("p-garage", groupable=False),
               {**player("grp"), "type": "group"}]
    tvs = [{"id": "tv-garage", "room": "garage", "music_entity": "media_player.g"}]
    rooms = default_rooms(areas, entities, players, tvs, ModeSettings())
    assert [(r["id"], r["player_id"], r["audio"], r["tv"]) for r in rooms] == [
        ("kitchen", "p-kitchen", "speaker", None),
        ("garage", "p-garage", "tv", "tv-garage"),
    ]
    assert rooms[0]["normal_volume"] == 40


async def test_tv_power_reaches_only_remotes() -> None:
    calls = []

    class Services:
        async def call(self, domain, service, **kwargs):
            calls.append((domain, service, kwargs))

            class Ok:
                ok = True
                error = None
            return Ok()

    class Ctx:
        services = Services()

    link = Link(Ctx())
    assert await link._remote("turn_on", "lock.front_door", {}) is not None
    assert await link._remote("unlock", "remote.hub", {}) is not None
    assert calls == []
    assert await link._remote("turn_on", "remote.hub", {"activity": "Watch"}) is None
    assert calls[0][:2] == ("remote", "turn_on")


def test_a_tv_with_no_screen_reading_is_judged_by_whether_its_box_is_awake(monkeypatch) -> None:
    """A Google TV box has no webOS set and no CEC reading, so screen_watch knows
    nothing; its own last "awake" report decides, so a TV that was asleep is put
    back to sleep when its room leaves music mode."""
    from homeframe.tv import screen_watch
    from homeframe.tv import store as tv_store

    monkeypatch.setattr(screen_watch, "current", {"tv-set": True})
    rows = {"tv-box": '{"awake": false}', "tv-awake": '{"awake": true}', "tv-quiet": "{}"}
    monkeypatch.setattr(tv_store, "q", lambda sql, tv_id: [{"state": rows[tv_id]}])
    link = Link(object())
    assert link.tv_screen("tv-set") is True
    assert link.tv_screen("tv-box") is False
    assert link.tv_screen("tv-awake") is True
    assert link.tv_screen("tv-quiet") is None


# --- one position, one group: what the session says is what the house does ---------------
#
# 2026-11-26: the session said four rooms were in; the Sonos group was three.
# The living room's soundbar had been joined natively (Music Assistant holds it
# through another Sonos provider and refuses to group it); adding two more rooms
# made Music Assistant re-form the group without it. And the kitchen's bar
# jumped: every push carried the speakers' position re-read.


class SonosHouse:
    """Music Assistant and Home Assistant's Sonos integration over the same
    speakers. Music Assistant groups only the speakers it holds through one
    provider (`refuse` are the others) and, re-forming a group, keeps only what
    it grouped itself; Home Assistant's `group_members` is what the speakers do."""

    def __init__(self, music: FakeMusic, link: FakeLink, refuse: set[str]) -> None:
        self.music, self.link, self.refuse = music, link, refuse
        self.groups: dict[str, list[str]] = {}      # leader -> members, the speakers' truth
        self.refuse_join = False
        original = music.command

        async def command(cmd, args=None):
            args = args or {}
            if cmd == "players/cmd/group_many":
                music.sent.append((cmd, args))
                lead = args["target_player"]
                ma = [m for m in (music.players[lead].get("group_members") or [lead])
                      if m not in self.refuse]
                ma += [c for c in args["child_player_ids"] if c not in self.refuse and c not in ma]
                music.players[lead]["group_members"] = ma
                self.groups[lead] = list(ma)     # re-formed: a native member is gone
                return None
            if cmd == "players/cmd/ungroup":
                music.sent.append((cmd, args))
                for lead, members in self.groups.items():
                    if args["player_id"] in members and args["player_id"] != lead \
                            and args["player_id"] not in self.refuse:
                        members.remove(args["player_id"])
                return None
            return await original(cmd, args)

        music.command = command

        async def speaker_join(leader, members):
            link.joined.append((leader, list(members)))
            if self.refuse_join:
                return "Home Assistant said no"
            group = self.groups.setdefault(leader, [leader])
            group += [m for m in members if m not in group]
            return None

        async def speaker_unjoin(player_id):
            link.unjoined.append(player_id)
            for members in self.groups.values():
                if player_id in members and members[0] != player_id:
                    members.remove(player_id)
            return None

        link.speaker_join = speaker_join
        link.speaker_unjoin = speaker_unjoin
        link.speaker_members = lambda player: self.groups.get(player)


ROOMS4 = [*ROOMS, RoomSetting(id="living", name="Living", player_id="p-living", normal_volume=30)]


@pytest.fixture
def sonos(tmp_path):
    music, link = FakeMusic(), FakeLink()
    music.players["p-living"] = player("p-living", 25)
    house = SonosHouse(music, link, refuse={"p-living"})
    store = SettingsStore(JsonStore(tmp_path).collection("music_mode"))
    store.save(ModeSettings(rooms=ROOMS4, leader_order=["office"]))
    mode = MusicMode(music, store, link, settle=0, reconcile_settle=0)
    return mode, music, link, store, house


def by_room(state):
    return {r["id"]: r for r in state["rooms"]}


async def test_a_regroup_that_drops_a_native_member_is_repaired(sonos) -> None:
    mode, music, link, _, house = sonos
    await mode.start(["office", "living"])
    assert house.groups["p-office"] == ["p-office", "p-living"]
    assert link.joined == [("p-office", ["p-living"])]
    # Adding the kitchen: Music Assistant re-forms the group without the soundbar.
    state = await mode.change_rooms(add=["kitchen"])
    assert set(house.groups["p-office"]) == {"p-office", "p-kitchen", "p-living"}
    assert link.joined[-1] == ("p-office", ["p-living"])
    assert state["consistency"]["ok"] is True
    assert by_room(state)["living"]["playing"] is True


async def test_drift_is_reported_and_a_dropped_room_is_not_playing(sonos) -> None:
    mode, music, link, _, house = sonos
    await mode.start(["office", "kitchen", "living"])
    house.groups["p-office"] = ["p-office", "p-kitchen"]     # dropped behind our back
    music.players["p-living"]["playback_state"] = "playing"  # its own stream, say
    state = mode.state()
    assert state["consistency"]["ok"] is False
    assert state["consistency"]["drift"] == [
        {"kind": "missing", "room": "living", "player": "p-living"}]
    assert by_room(state)["living"]["playing"] is False
    assert by_room(state)["kitchen"]["playing"] is True
    result = await mode.reconcile("test")
    assert result["ok"] is True
    assert "p-living" in house.groups["p-office"]


async def test_native_joins_survive_a_restart_and_are_repaired_on_resume(sonos) -> None:
    mode, music, link, store, house = sonos
    await mode.start(["office", "living"])
    assert store.load_session()["native"] == {"p-living": "p-office"}
    house.groups["p-office"] = ["p-office"]                   # lost while the server was down
    again = MusicMode(music, store, link, settle=0, reconcile_settle=0)
    again.resume()
    for _ in range(20):
        await asyncio.sleep(0)
    assert "p-living" in house.groups["p-office"]
    await again.end()
    assert "p-living" in link.unjoined


async def test_an_extra_member_is_taken_out(sonos) -> None:
    mode, music, link, _, house = sonos
    await mode.start(["office"])
    house.groups["p-office"] = ["p-office", "p-kitchen"]      # someone grouped it in the Sonos app
    assert mode.state()["consistency"]["drift"][0]["kind"] == "extra"
    result = await mode.reconcile("test")
    assert result["ok"] is True
    assert "p-kitchen" in link.unjoined
    assert {"player_id": "p-kitchen"} in music.commands("players/cmd/ungroup")


async def test_a_refused_join_is_backed_off_and_stays_reported(sonos) -> None:
    mode, music, link, _, house = sonos
    house.refuse_join = True
    await mode.start(["office", "living"])
    tries = len(link.joined)
    await mode.reconcile("test", now=1000.0)
    assert len(link.joined) == tries + 1
    await mode.reconcile("test", now=1001.0)                  # backing off: not yet
    assert len(link.joined) == tries + 1
    state = mode.state()
    assert state["consistency"]["ok"] is False
    assert state["consistency"]["drift"][0]["failed"] >= 1
    assert by_room(state)["living"]["playing"] is False
    await mode.reconcile("test", now=1011.0)                  # the first backoff is over
    assert len(link.joined) == tries + 2
    house.refuse_join = False
    await mode.reconcile("test", now=1100.0)
    assert mode.state()["consistency"]["ok"] is True


async def test_the_ticker_reconciles_while_a_session_is_on(sonos) -> None:
    mode, music, link, _, house = sonos
    await mode.start(["office", "living"])
    house.groups["p-office"] = ["p-office"]
    await mode.tick(now=2e9)
    assert "p-living" in house.groups["p-office"]


async def test_a_reread_position_is_not_a_new_position(house) -> None:
    """Every push carries the same anchor while the speakers' re-reads land
    within 1.5 s of it; a seek is a new anchor. And `now` is the server's clock."""
    import time

    mode, _, _, _ = house
    await mode.start(["kitchen"])
    now = time.time()
    mode._queue.update(state="playing", elapsed_time=50.0, elapsed_time_last_updated=now)
    first = mode.state()["now_playing"]
    mode._queue.update(elapsed_time=50.9 + (time.time() - now),
                       elapsed_time_last_updated=time.time())
    again = mode.state()
    assert (again["now_playing"]["position"], again["now_playing"]["position_at"]) == \
        (first["position"], first["position_at"])
    assert abs(again["now"] - time.time()) < 1
    mode._queue.update(elapsed_time=90.0, elapsed_time_last_updated=time.time())
    assert mode.state()["now_playing"]["position"] == 90.0


async def test_the_link_reads_the_sonos_group_from_home_assistant() -> None:
    """group_members are entity ids; the player ids are their unique ids."""
    from types import SimpleNamespace

    entities = {
        "media_player.kitchen_sonos": SimpleNamespace(entity_id="media_player.kitchen_sonos",
                                                      unique_id="RINCON_K", platform="sonos"),
        "media_player.arc": SimpleNamespace(entity_id="media_player.arc", unique_id="RINCON_A",
                                            platform="sonos"),
    }

    class Registry:
        def search(self, **_):
            return list(entities.values())

        def get_entity(self, entity_id):
            return entities.get(entity_id)

    class States:
        def __init__(self):
            self.held, self.listeners = [], []
            self.data = {"media_player.kitchen_sonos": {"attributes": {
                "group_members": ["media_player.kitchen_sonos", "media_player.arc"]}}}

        def get(self, entity_id):
            return self.data.get(entity_id)

        async def acquire(self, ids):
            self.held += list(ids)

        async def release(self, ids):
            for i in ids:
                self.held.remove(i)

        def listen(self, cb):
            self.listeners.append(cb)
            return lambda: self.listeners.remove(cb)

    states = States()
    link = Link(SimpleNamespace(registry=Registry(), states=states))
    assert link.speaker_members("RINCON_K") == ["RINCON_K", "RINCON_A"]
    assert link.speaker_members("RINCON_A") is None          # no state held for it
    called = []
    await link.watch_speakers(["RINCON_K", "RINCON_A", "p-none"], lambda: called.append(1))
    assert sorted(states.held) == ["media_player.arc", "media_player.kitchen_sonos"]
    states.listeners[0]({"light.x": None})
    states.listeners[0]({"media_player.arc": {}})
    assert called == [1]
    await link.unwatch_speakers()
    assert states.held == [] and states.listeners == []


# --- live findings, 2026-11-26 ------------------------------------------------------


async def test_one_rooms_mute_mutes_that_room_and_all_muted_says_when_every_room_is(house) -> None:
    """Every speaker ended up muted at once: a room's mute is that room's."""
    mode, music, _, _ = house
    await mode.start(["kitchen", "office"])
    state = await mode.mute(True, room="office")
    rooms = {r["id"]: r for r in state["rooms"]}
    assert rooms["office"]["muted"] is True and rooms["kitchen"]["muted"] is False
    assert state["all_muted"] is False
    state = await mode.mute(True)  # the explicit "Mute all"
    assert state["all_muted"] is True
    state = await mode.mute(False)
    assert state["all_muted"] is False
    assert all(not r["muted"] for r in state["rooms"] if r["in"])


async def test_all_muted_is_false_with_no_session(house) -> None:
    mode, _, _, _ = house
    assert mode.state()["all_muted"] is False


async def test_a_room_joining_mid_session_is_never_louder_than_normal(house) -> None:
    """The bedroom joined at 48% where it normally plays at 20%."""
    mode, music, _, _ = house
    await mode.start(["office"])
    music.players["p-kitchen"]["volume_level"] = 48  # normal is 25, start "keep"
    state = await mode.change_rooms(add=["kitchen"])
    assert music.players["p-kitchen"]["volume_level"] == 25
    assert {r["id"]: r for r in state["rooms"]}["kitchen"]["volume"] == 25


async def test_a_room_joining_a_muted_house_joins_muted(house) -> None:
    """Somebody pressed "Mute all"; a room added afterwards (here the living
    room, then the garage on re-add) played out loud on its own (2026-11-27)."""
    mode, music, _, _ = house
    await mode.start(["office"])
    await mode.mute(True)
    state = await mode.change_rooms(add=["kitchen"])
    assert {"player_id": "p-kitchen", "muted": True} in music.commands("players/cmd/volume_mute")
    rooms = {r["id"]: r for r in state["rooms"]}
    assert rooms["kitchen"]["muted"] is True and state["all_muted"] is True


async def test_a_room_joining_a_partly_muted_house_keeps_its_sound(house) -> None:
    mode, music, _, _ = house
    await mode.start(["office", "garage"])
    await mode.mute(True, room="office")
    state = await mode.change_rooms(add=["kitchen"])
    mutes = music.commands("players/cmd/volume_mute")
    assert not [a for a in mutes if a["player_id"] == "p-kitchen"]
    assert {r["id"]: r for r in state["rooms"]}["kitchen"]["muted"] is False


async def test_a_room_left_muted_from_before_is_heard_when_it_joins(house) -> None:
    """The bedroom joined muted, left so by an earlier test, and played silently
    while every screen showed it playing (2026-11-28): a speaker that joins is
    unmuted, and stays so when it leaves."""
    mode, music, _, _ = house
    music.players["p-office"]["volume_muted"] = True
    music.players["p-kitchen"]["volume_muted"] = True
    state = await mode.start(["office"])
    assert {r["id"]: r for r in state["rooms"]}["office"]["muted"] is False
    state = await mode.change_rooms(add=["kitchen"])
    assert {"player_id": "p-kitchen", "muted": False} in music.commands("players/cmd/volume_mute")
    assert {r["id"]: r for r in state["rooms"]}["kitchen"]["muted"] is False
    # muted from music mode itself: a choice made in this session, kept
    await mode.mute(True, room="kitchen")
    assert music.players["p-kitchen"]["volume_muted"] is True
    await mode.end()
    # the leftover mute is not put back when the room leaves (it silenced the bedroom again)
    assert music.players["p-office"]["volume_muted"] is False


async def test_two_screens_adding_the_same_room_at_once_add_it_once(house) -> None:
    """Two adds of the bedroom 1 s apart left it in the session twice (its TV
    woken twice; one removal left it "in"), 2026-11-27."""
    mode, music, link, _ = house
    await mode.start(["kitchen"])
    answer = music.command

    async def slow(cmd, args=None):    # Music Assistant answers over the network
        await asyncio.sleep(0.01)
        return await answer(cmd, args)

    music.command = slow
    await asyncio.gather(mode.change_rooms(add=["office"]), mode.change_rooms(add=["office"]))
    assert mode._rooms_in.count("office") == 1
    opened = [tv for tv, m in link.tv_messages if m["type"] == "music_mode_open"]
    assert opened.count("tv-office") == 1
    await asyncio.gather(mode.change_rooms(remove=["office"]), mode.change_rooms(remove=["office"]))
    assert "office" not in mode._rooms_in and mode.state()["active"] is True


def test_a_saved_session_with_a_room_twice_resumes_it_once(house, tmp_path) -> None:
    mode, music, link, store = house
    store.save_session({"active": True, "rooms_in": ["kitchen", "office", "office"],
                        "leader": "p-kitchen", "snap": {}, "native": {}, "followers": []})
    again = MusicMode(music, store, link, settle=0)
    again.resume()
    assert again._rooms_in == ["kitchen", "office"]


async def test_a_quiet_room_joining_keeps_its_level(house) -> None:
    mode, music, _, _ = house
    await mode.start(["office"])
    music.players["p-kitchen"]["volume_level"] = 12
    await mode.change_rooms(add=["kitchen"])
    assert music.players["p-kitchen"]["volume_level"] == 12


async def test_a_room_joining_with_a_start_volume_takes_it(house) -> None:
    mode, music, _, _ = house
    await mode.start(["kitchen"])
    music.players["p-office"]["volume_level"] = 90
    await mode.change_rooms(add=["office"])
    assert music.players["p-office"]["volume_level"] == 30


def test_the_command_log_keeps_the_last_ones_newest_first(house) -> None:
    mode, _, _, _ = house
    for n in range(205):
        mode.record("volume", {"level": n, "room": None}, {"kind": "panel", "id": "p1"})
    entries = mode.commands()
    assert len(entries) == 200
    assert entries[0]["args"] == {"level": 204}
    assert entries[0]["who"] == {"kind": "panel", "id": "p1"}
    long = mode.record("play", {"uri": "x" * 500})
    assert len(long["args"]["uri"]) == 120


def _playing(mode, **queue) -> None:
    import time

    mode._queue.update(state="playing", elapsed_time_last_updated=time.time(), **queue)


async def test_a_track_played_past_its_end_restarts_the_stream(house) -> None:
    mode, music, _, _ = house
    mode._stall_confirm = 0
    await mode.start(["kitchen"])
    music.queue.update(elapsed_time=230.0)  # the track is 200 s long
    _playing(mode, elapsed_time=230.0)
    mode.watch_stream()
    await drain()
    # Already past its end: on to the next track (a pause/play would skip on a
    # Sonos S1 anyway, and resume past the end).
    assert music.commands("player_queues/next") == [{"queue_id": "p-kitchen"}]
    assert music.commands("player_queues/pause") == []
    assert mode.commands()[0]["action"] == "stream_restart"
    assert mode.commands()[0]["args"]["reason"] == "past_end"
    # Rate-limited: the same stall again does nothing for a while.
    mode.watch_stream()
    await drain()
    assert len(music.commands("player_queues/next")) == 1


async def test_a_stall_that_clears_before_it_is_confirmed_is_left_alone(house) -> None:
    mode, music, _, _ = house
    mode._stall_confirm = 0
    await mode.start(["kitchen"])
    _playing(mode, elapsed_time=230.0)
    mode.watch_stream()
    # By the time it is read again, Music Assistant has moved on.
    music.queue.update(elapsed_time=3.0)
    await drain()
    assert music.commands("player_queues/pause") == []


async def test_a_player_that_never_opened_the_current_track_waits_out_the_grace(house) -> None:
    import time

    mode, music, _, _ = house
    mode._stall_confirm = 0
    await mode.start(["kitchen"])
    music.queue.update(current_index=4, index_in_buffer=3, elapsed_time=20.0)
    _playing(mode, current_index=4, index_in_buffer=3, elapsed_time=20.0)
    now = time.time()
    mode.watch_stream(now)
    await drain()
    assert music.commands("player_queues/pause") == []
    mode.watch_stream(now + 11)
    await drain()
    # A new stream for the same item at its position, not a pause and play.
    assert music.commands("player_queues/play_index") == [
        {"queue_id": "p-kitchen", "index": "q1", "seek_position": 20}]
    assert music.commands("player_queues/pause") == []


async def test_a_speaker_reporting_the_same_position_again_is_frozen(house) -> None:
    """Music Assistant re-publishes a Sonos position only when it is off the
    extrapolated one: the same position reported again, seconds later, is a
    speaker that stopped while everything still says playing."""
    import time

    mode, music, _, _ = house
    mode._stall_confirm = 0
    await mode.start(["kitchen"])
    (listener,) = music.listeners
    now = time.time()
    _playing(mode, elapsed_time=60.0)

    def report(at: float, elapsed: float = 40.0) -> None:
        data = {**music.players["p-kitchen"], "playback_state": "playing",
                "elapsed_time": elapsed, "elapsed_time_last_updated": at,
                "current_media": {"queue_item_id": "q1"}}
        listener({"event": "player_updated", "object_id": "p-kitchen", "data": data})

    report(now - 10)
    assert mode._stream_stall() is None
    report(now - 5)
    assert mode._stream_stall() == "frozen"
    # A speaker that moves on is not.
    report(now, elapsed=45.5)
    assert mode._stream_stall() is None


async def test_a_paused_session_is_never_restarted(house) -> None:
    mode, music, _, _ = house
    mode._stall_confirm = 0
    await mode.start(["kitchen"])
    mode._queue.update(state="paused", elapsed_time=230.0)
    mode.watch_stream()
    await drain()
    assert music.commands("player_queues/pause") == []


# --- the live run of 2026-11-26 (night): what broke, against the fakes -------------


async def test_play_after_a_pause_restarts_the_item_where_it_paused(house) -> None:
    """Music Assistant's Sonos S1 player drops its stream at a pause and, on
    `player_queues/play`, opens the next item's (reproduced with Music
    Assistant's own commands: paused at 20 s of item 0, played, item 1 at 0 s).
    A play after a pause starts the paused item again at its position."""
    mode, music, _, _ = house
    await mode.start(["kitchen"])
    await mode.transport("pause")
    music.queue.update(state="paused", elapsed_time=42.4)
    mode._queue.update(state="paused", elapsed_time=42.4)
    sent = len(music.commands("player_queues/play"))
    await mode.transport("toggle")
    assert music.commands("player_queues/play_index")[-1] == {
        "queue_id": "p-kitchen", "index": "q1", "seek_position": 42}
    assert len(music.commands("player_queues/play")) == sent


async def test_a_skip_after_a_resume_goes_back_to_the_paused_item(house) -> None:
    mode, music, _, _ = house
    mode._resume_check = 0
    await mode.start(["kitchen"])
    await mode.transport("pause")
    music.queue.update(state="paused", elapsed_time=20.0)
    mode._queue.update(state="paused", elapsed_time=20.0)
    original = music.command
    skipped = []

    async def command(cmd, args=None):
        result = await original(cmd, args)
        if cmd == "player_queues/play_index" and not skipped:
            # What the S1 player did: counted the paused stream as finished.
            skipped.append(True)
            music.queue.update(state="playing", current_index=1, elapsed_time=0.0,
                               current_item=item("q2", "spotify://track/2"))
        return result

    music.command = command
    await mode.transport("play")
    await drain()
    assert music.commands("player_queues/play_index") == [
        {"queue_id": "p-kitchen", "index": "q1", "seek_position": 20},
        {"queue_id": "p-kitchen", "index": "q1", "seek_position": 20},
    ]
    assert mode.commands()[0]["action"] == "resume_back"


async def test_a_skip_somebody_asked_for_is_not_undone(house) -> None:
    mode, music, _, _ = house
    mode._resume_check = 0.01
    await mode.start(["kitchen"])
    await mode.transport("pause")
    music.queue.update(state="paused", elapsed_time=20.0)
    mode._queue.update(state="paused", elapsed_time=20.0)
    await mode.transport("play")
    await mode.transport("next")
    music.queue.update(state="playing", current_index=1, current_item=item("q2", "x://2"))
    await asyncio.sleep(0.05)
    assert len(music.commands("player_queues/play_index")) == 1


async def test_a_leader_paused_by_a_grouping_change_is_played_again(house) -> None:
    """2026-11-26: adding the garage (a Cast room) and removing the living room
    left the Sonos group at PAUSED_PLAYBACK while the session meant to play
    (~45 s of silence). Within a minute of a grouping change, a pause nobody
    asked for lasting 5 s is played on from where it stopped."""
    import time

    mode, music, _, _ = house
    mode._stall_confirm = 0
    await mode.start(["kitchen"])
    await mode.change_rooms(add=["garage"])
    music.queue.update(state="paused", elapsed_time=33.0)
    mode._queue.update(state="paused", elapsed_time=33.0)
    now = time.time()
    mode.watch_stream(now)
    await drain()
    assert music.commands("player_queues/play_index") == []
    mode.watch_stream(now + 6)
    await drain()
    assert music.commands("player_queues/play_index") == [
        {"queue_id": "p-kitchen", "index": "q1", "seek_position": 33}]
    assert mode.commands()[0]["args"]["reason"] == "leader_paused"


async def test_a_pause_somebody_asked_for_is_left_alone(house) -> None:
    import time

    mode, music, _, _ = house
    mode._stall_confirm = 0
    await mode.start(["kitchen"])
    await mode.change_rooms(add=["garage"])
    await mode.transport("pause")
    mode._queue.update(state="paused")
    mode.watch_stream(time.time() + 6)
    mode.watch_stream(time.time() + 12)
    await drain()
    assert music.commands("player_queues/play_index") == []


async def test_a_pause_long_after_any_grouping_change_is_left_alone(house) -> None:
    """Outside the window a pause is somebody's (the Sonos app, Home Assistant)."""
    import time

    mode, music, _, _ = house
    mode._stall_confirm = 0
    await mode.start(["kitchen"])
    mode._disturbed_until = 0.0
    mode._queue.update(state="paused")
    mode.watch_stream(time.time())
    mode.watch_stream(time.time() + 20)
    await drain()
    assert music.commands("player_queues/play_index") == []


async def test_a_tv_room_that_went_idle_on_the_track_is_started_again(house) -> None:
    """The garage stayed idle for the rest of the session: `mirror` only
    restarted a paused follower."""
    mode, music, _, _ = house
    await mode.start(["kitchen", "garage"])
    await mode.mirror()
    garage_plays = lambda: [a for a in music.commands("player_queues/play_media")  # noqa: E731
                            if a["queue_id"] == "p-garage"]
    assert len(garage_plays()) == 1
    mode._players["p-garage"]["playback_state"] = "idle"
    await mode.mirror()                      # just started: given CORRECT_EVERY first
    assert len(garage_plays()) == 1
    mode._followers["p-garage"]["corrected"] = 0
    await mode.mirror()
    assert len(garage_plays()) == 2


async def test_a_room_with_no_cap_gets_its_own_level_back(house) -> None:
    """`normal_volume: null` is no cap (a soundbar at its TV's level): leaving,
    the room gets back exactly the level it had before music mode (60), not
    `default_normal_volume`; joining mid-session it keeps its level."""
    mode, music, _, store = house
    rooms = [*ROOMS[:2], RoomSetting(id="living", name="Living", player_id="p-living",
                                     normal_volume=None)]
    store.save(ModeSettings(rooms=rooms, leader_order=["office"], default_normal_volume=40))
    music.players["p-living"] = player("p-living", 60)
    await mode.start(["office", "living"])
    await mode.volume(25, room="living")
    await mode.change_rooms(remove=["living"])
    assert music.players["p-living"]["volume_level"] == 60
    await mode.change_rooms(add=["living"])
    assert music.players["p-living"]["volume_level"] == 60


async def test_removing_a_natively_joined_member_never_stops_the_group(sonos) -> None:
    """The living room's soundbar: Music Assistant holds it through another
    provider, its ungroup failed (`_unjoin`), and its stop on the soundbar was
    "redirected to Kitchen": the whole house stopped. It leaves through Home
    Assistant, and nothing is sent that Music Assistant would redirect."""
    mode, music, link, _, house = sonos
    await mode.start(["office", "kitchen", "living"])
    music.players["p-living"]["synced_to"] = "p-office"    # what Music Assistant believed
    music.players["p-living"]["playback_state"] = "playing"

    async def unjoin(player_id):
        link.unjoined.append(player_id)
        house.groups["p-office"].remove(player_id)
        music.players[player_id].update(synced_to=None, playback_state="idle")
        return None

    link.speaker_unjoin = unjoin
    await mode.change_rooms(remove=["living"])
    assert link.unjoined == ["p-living"]
    assert music.commands("players/cmd/stop") == []
    assert music.commands("player_queues/stop") == []
    assert music.commands("player_queues/pause") == []
    assert house.groups["p-office"] == ["p-office", "p-kitchen"]


async def test_re_adding_a_room_does_not_pause_the_group(sonos) -> None:
    mode, music, link, _, house = sonos
    await mode.start(["office", "kitchen", "living"])
    await mode.change_rooms(remove=["living"])
    before = list(music.sent)
    await mode.change_rooms(add=["living"])
    new = [cmd for cmd, args in music.sent[len(before):]]
    assert not {"player_queues/pause", "player_queues/stop", "players/cmd/stop",
                "players/cmd/pause"} & set(new)
    assert "p-living" in house.groups["p-office"]


async def test_a_leader_handing_over_keeps_the_queue_and_every_room(sonos) -> None:
    """2026-11-26: the kitchen (leader) left; Music Assistant moved the queue to
    the office and re-formed the group without the soundbar (and split the
    bedroom), then a second transfer from the kitchen's by then empty queue
    wiped the office's: "Nothing playing yet" while the speakers played."""
    mode, music, link, _, house = sonos
    await mode.start(["office", "kitchen", "living"])
    assert mode._leader == "p-office"
    queues = {"p-office": copy.deepcopy(music.queue),
              "p-kitchen": {"queue_id": "p-kitchen", "state": "idle", "items": 0,
                            "current_item": None}}
    original = music.command

    async def command(cmd, args=None):
        args = args or {}
        if cmd == "players/cmd/set_members" and args.get("player_ids_to_remove") == ["p-office"]:
            music.sent.append((cmd, args))
            # Music Assistant: the queue to the member it elects, the members it
            # holds regrouped there, the soundbar left behind with the old leader.
            queues["p-kitchen"] = {**queues["p-office"], "queue_id": "p-kitchen"}
            queues["p-office"] = {"queue_id": "p-office", "state": "idle", "items": 0,
                                  "current_item": None}
            music.players["p-office"]["group_members"] = []
            house.groups.pop("p-office", None)
            house.groups["p-office"] = ["p-office", "p-living"]
            house.groups["p-kitchen"] = ["p-kitchen"]
            return None
        if cmd == "player_queues/get":
            music.sent.append((cmd, args))
            return copy.deepcopy(queues.get(args["queue_id"]))
        if cmd == "player_queues/transfer":
            music.sent.append((cmd, args))
            queues[args["target_queue_id"]] = queues[args["source_queue_id"]]
            return None
        return await original(cmd, args)

    music.command = command
    state = await mode.change_rooms(remove=["office"])
    assert mode._leader == "p-kitchen"
    assert music.commands("player_queues/transfer") == []
    assert state["now_playing"] is not None
    assert state["queue"]["total"] == 3
    # The soundbar follows the new leader at once, not a reconcile later.
    assert ("p-kitchen", ["p-living"]) in link.joined
    assert "p-living" in house.groups["p-kitchen"]


async def test_end_takes_every_speaker_out_and_never_stops_a_synced_one(sonos) -> None:
    """End: the office pair's second half kept saying PLAYING; ungroup_many
    failed whole on the soundbar. Each speaker leaves on its own, natively
    joined ones through Home Assistant, and a speaker Music Assistant sees as
    synced to a session speaker is ungrouped too."""
    mode, music, link, _, house = sonos
    music.players["p-half"] = {**player("p-half"), "synced_to": "p-office",
                               "playback_state": "playing"}
    await mode.start(["office", "kitchen", "living"])
    music.fail.add("players/cmd/ungroup_many")
    await mode.end()
    assert "p-living" in link.unjoined
    assert {"player_id": "p-half"} in music.commands("players/cmd/ungroup")
    assert {"player_id": "p-half"} not in music.commands("players/cmd/stop")
    assert {"queue_id": "p-office"} in music.commands("player_queues/stop")


# --- the live verification of 2026-11-27 ---------------------------------------------


async def test_a_tv_room_in_step_by_its_queue_is_not_seeked(house) -> None:
    """A Cast follower in Music Assistant's flow mode reports its player position
    as ~0; its queue has the real one. Read as drift, the garage was seeked (a
    new stream) every 15 s."""
    import time

    mode, music, _, _ = house
    await mode.start(["kitchen", "garage"])
    await mode.mirror()
    seeks = len(music.commands("player_queues/seek"))
    now = time.time()
    mode._queue.update(state="playing", elapsed_time=100.0, elapsed_time_last_updated=now)
    mode._players["p-garage"].update(playback_state="playing", elapsed_time=0.0001,
                                    elapsed_time_last_updated=now)
    mode._followers["p-garage"]["corrected"] = 0
    original = music.command

    async def command(cmd, args=None):
        if cmd == "player_queues/get" and (args or {}).get("queue_id") == "p-garage":
            music.sent.append((cmd, args))
            return {"queue_id": "p-garage", "state": "playing", "elapsed_time": 99.0,
                    "elapsed_time_last_updated": time.time()}
        return await original(cmd, args)

    music.command = command
    await mode.mirror()
    assert len(music.commands("player_queues/seek")) == seeks


async def test_a_member_music_assistant_grouped_is_not_joined_natively_at_once(sonos) -> None:
    """Home Assistant's reading lags Music Assistant's grouping by a moment; a
    native join for those speakers raced it (a 10 s timeout, a 24 s start)."""
    mode, music, link, _, house = sonos
    lagging = {"on": True}
    link.speaker_members = lambda player: (["p-office"] if lagging["on"] and player == "p-office"
                                           else house.groups.get(player))
    await mode.start(["office", "kitchen", "living"])
    assert link.joined[0] == ("p-office", ["p-living"])


async def test_a_handover_joins_what_the_speakers_lack_without_another_regroup(sonos) -> None:
    mode, music, link, _, house = sonos
    await mode.start(["office", "kitchen", "living"])
    regroups = len(music.commands("players/cmd/group_many"))
    await mode.change_rooms(remove=["office"])
    assert mode._leader == "p-kitchen"
    assert len(music.commands("players/cmd/group_many")) == regroups
    assert "p-living" in house.groups["p-kitchen"]


async def test_a_tv_music_mode_woke_goes_off_by_its_own_tv_off_button(monkeypatch) -> None:
    """One press, the TV's own "TV off" (the house's hook): the watch target's
    remote is the power-on path, and for the living room its turn_off slept the
    Shield and left the set on (2026-11-27)."""
    from homeframe.tv import store as tv_store
    from homeframe.tv import tv_api

    ran = []

    class Actions:
        async def run(self, tv, action, data):
            ran.append((tv["id"], action, data))

    class Services:
        async def call(self, *args, **kwargs):
            raise AssertionError("no remote call when the TV's own button worked")

    class Ctx:
        services = Services()

    monkeypatch.setattr(tv_api, "tv_actions", Actions(), raising=False)
    monkeypatch.setattr(tv_store, "q", lambda sql, *args: [{"id": args[0], "room": "den"}])
    link = Link(Ctx())
    assert await link.tv_power_off("den-tv") is None
    assert ran == [("den-tv", "button", {"action": "tv_off"})]


async def test_start_waits_for_music_assistants_group_and_joins_only_what_it_cannot(house) -> None:
    """Music Assistant answers group_many before the S1 group forms; joining
    every member natively at once raced it (a 10 s timeout, a 24 s start).
    The wait is for the speakers it can group; the soundbar it cannot is
    joined natively."""
    mode, music, link, store = house
    rooms = [*ROOMS, RoomSetting(id="living", name="Living", player_id="p-living",
                                 normal_volume=None)]
    store.save(ModeSettings(rooms=rooms, leader_order=["office"]))
    music.players["p-living"] = player("p-living", 30)
    music.players["p-office"]["can_group_with"] = ["p-kitchen"]
    original = music.command
    pending: dict[str, int] = {}

    async def command(cmd, args=None):
        args = args or {}
        if cmd == "players/cmd/group_many":
            music.sent.append((cmd, args))
            pending["reads"] = 2           # forms after two more reads
            return None
        if cmd == "players/all" and pending.get("reads") is not None:
            pending["reads"] -= 1
            if pending["reads"] <= 0:
                music.players["p-office"]["group_members"] = ["p-office", "p-kitchen"]
                pending.pop("reads")
        return await original(cmd, args)

    music.command = command
    await mode.start(["office", "kitchen", "living"])
    assert link.joined[0] == ("p-office", ["p-living"])
