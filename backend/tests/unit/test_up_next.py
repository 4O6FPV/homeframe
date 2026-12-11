"""What is up next on a Music Assistant speaker outside music mode (#202,
music/upnext.py). Against a fake Music Assistant: nothing here plays anything."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeframe.music.client import MusicError
from homeframe.music.upnext import KEEP_S, WATCH_S, UpNext, up_next_of


def _item(n: int, name: str, artist: str = "") -> dict:
    media = {"name": name, "uri": f"library://track/{n}",
             "artists": [{"name": artist}] if artist else []}
    return {"queue_item_id": f"q{n}", "name": name, "media_item": media}


class FakeMusic:
    def __init__(self) -> None:
        self.configured = True
        self.commands: list[tuple[str, dict]] = []
        self.listeners: list = []
        self.raises: MusicError | None = None
        self.gate: asyncio.Event | None = None
        self.queue = {"queue_id": "ma_kitchen", "state": "playing", "current_index": 1,
                      "current_item": _item(1, "So What", "Miles Davis"), "items": 5}
        self.items = [_item(n, name, "Miles Davis") for n, name in enumerate(
            ["Intro", "So What", "Freddie Freeloader", "Blue in Green", "All Blues"])]

    def listen(self, callback) -> None:
        self.listeners.append(callback)

    async def command(self, command, args=None):
        self.commands.append((command, dict(args or {})))
        if self.gate is not None:
            await self.gate.wait()
        if self.raises:
            raise self.raises
        if command == "player_queues/get":
            return self.queue
        if command == "player_queues/items":
            return self.items[args["offset"]: args["offset"] + args["limit"]]
        return None


class FakeDirectives:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_all(self, message: dict) -> None:
        self.sent.append(message)


def _ctx(music, *, platform="music_assistant", attributes=None):
    entities = {
        "media_player.kitchen": SimpleNamespace(platform=platform, unique_id="ma_kitchen"),
        "media_player.tv": SimpleNamespace(platform="webostv", unique_id="tv1"),
    }
    states = {"media_player.kitchen": {"state": "playing", "attributes": attributes or {}}}
    return SimpleNamespace(
        music=music,
        registry=SimpleNamespace(get_entity=entities.get),
        states=SimpleNamespace(get=states.get),
        directives=FakeDirectives(),
    )


async def test_the_next_songs_after_the_one_playing() -> None:
    music = FakeMusic()
    said = await UpNext(_ctx(music)).read("media_player.kitchen", 2)
    assert said == {
        "available": True,
        "queue_id": "ma_kitchen",
        "current": {"title": "So What"},
        "items": [
            {"id": "q2", "title": "Freddie Freeloader", "artist": "Miles Davis"},
            {"id": "q3", "title": "Blue in Green", "artist": "Miles Davis"},
        ],
    }
    assert [c[0] for c in music.commands] == ["player_queues/get", "player_queues/items"]
    assert music.commands[1][1]["offset"] == 2


async def test_a_group_member_reads_its_leaders_queue() -> None:
    music = FakeMusic()
    ctx = _ctx(music, attributes={"active_queue": "ma_living_room"})
    await UpNext(ctx).read("media_player.kitchen")
    assert music.commands[0][1] == {"queue_id": "ma_living_room"}


async def test_a_speaker_that_is_not_music_assistants_asks_nothing() -> None:
    music = FakeMusic()
    reader = UpNext(_ctx(music))
    for entity in ("media_player.tv", "media_player.nobody"):
        assert await reader.read(entity) == {"available": False, "current": None, "items": []}
    music.configured = False
    assert (await reader.read("media_player.kitchen"))["available"] is False
    assert music.commands == []


async def test_a_queue_that_is_not_playing_has_nothing_next() -> None:
    music = FakeMusic()
    music.queue = {**music.queue, "state": "idle"}
    said = await UpNext(_ctx(music)).read("media_player.kitchen")
    assert said == {"available": True, "queue_id": "ma_kitchen", "current": None, "items": []}
    assert [c[0] for c in music.commands] == ["player_queues/get"]


async def test_one_answer_serves_every_screen_for_a_while() -> None:
    music = FakeMusic()
    now = [100.0]
    reader = UpNext(_ctx(music), clock=lambda: now[0])
    first = await reader.read("media_player.kitchen", 3)
    assert await reader.read("media_player.kitchen", 1) == {**first, "items": first["items"][:1]}
    assert len(music.commands) == 2
    now[0] += KEEP_S + 1
    await reader.read("media_player.kitchen")
    assert len(music.commands) == 4


async def test_screens_asking_together_share_one_read() -> None:
    music = FakeMusic()
    music.gate = asyncio.Event()
    reader = UpNext(_ctx(music))
    asks = [asyncio.ensure_future(reader.read("media_player.kitchen")) for _ in range(5)]
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    music.gate.set()
    answers = await asyncio.gather(*asks)
    assert all(answer == answers[0] for answer in answers)
    assert [c[0] for c in music.commands] == ["player_queues/get", "player_queues/items"]


async def test_a_changed_queue_is_read_fresh() -> None:
    music = FakeMusic()
    reader = UpNext(_ctx(music))
    await reader.read("media_player.kitchen")
    assert len(music.listeners) == 1
    # Another queue's news changes nothing here.
    music.listeners[0]({"event": "queue_updated", "object_id": "ma_bedroom"})
    music.listeners[0]({"event": "queue_time_updated", "object_id": "ma_kitchen", "data": 12})
    await reader.read("media_player.kitchen")
    assert len(music.commands) == 2
    music.queue = {**music.queue, "current_index": 2, "current_item": music.items[2]}
    music.listeners[0]({"event": "queue_updated", "object_id": "ma_kitchen"})
    said = await reader.read("media_player.kitchen")
    assert said["current"] == {"title": "Freddie Freeloader"}
    assert [item["title"] for item in said["items"]] == ["Blue in Green", "All Blues"]
    # Heard once, however often it is asked.
    assert len(music.listeners) == 1


async def test_a_server_that_is_away_is_no_queue_and_is_not_asked_again_at_once() -> None:
    music = FakeMusic()
    music.raises = MusicError("Music Assistant is not connected", code="not_connected")
    reader = UpNext(_ctx(music))
    for _ in range(3):
        assert await reader.read("media_player.kitchen") == {
            "available": False, "queue_id": "ma_kitchen", "current": None, "items": []}
    assert len(music.commands) == 1


def test_one_reader_per_server() -> None:
    ctx = _ctx(FakeMusic())
    assert up_next_of(ctx) is up_next_of(ctx)


# --- queue edits without a track change (#241) ----------------------------------


async def test_a_queue_event_tells_the_screens_that_listed_it(monkeypatch) -> None:
    monkeypatch.setattr("homeframe.music.upnext.PUSH_GAP_S", 0.01)
    music = FakeMusic()
    ctx = _ctx(music)
    reader = UpNext(ctx)
    await reader.read("media_player.kitchen")
    for event in ("queue_items_updated", "queue_updated", "queue_items_updated"):
        music.listeners[0]({"event": event, "object_id": "ma_kitchen"})
    await asyncio.sleep(0.1)
    # One push for a burst of events, and the next read is fresh.
    assert ctx.directives.sent == [{"type": "up_next", "queue_id": "ma_kitchen"}]
    music.commands.clear()
    await reader.read("media_player.kitchen")
    assert [c[0] for c in music.commands] == ["player_queues/get", "player_queues/items"]


async def test_a_queue_nobody_asked_about_reads_and_pushes_nothing(monkeypatch) -> None:
    monkeypatch.setattr("homeframe.music.upnext.PUSH_GAP_S", 0.01)
    music = FakeMusic()
    ctx = _ctx(music)
    reader = UpNext(ctx)
    await reader.read("media_player.kitchen")
    music.commands.clear()
    reader.changed("ma_bedroom")
    music.listeners[0]({"event": "queue_items_updated", "object_id": "ma_bedroom"})
    await asyncio.sleep(0.1)
    assert ctx.directives.sent == []
    assert music.commands == []


async def test_a_queue_not_asked_about_lately_is_not_pushed(monkeypatch) -> None:
    monkeypatch.setattr("homeframe.music.upnext.PUSH_GAP_S", 0.01)
    now = [0.0]
    ctx = _ctx(FakeMusic())
    reader = UpNext(ctx, clock=lambda: now[0])
    await reader.read("media_player.kitchen")
    now[0] += WATCH_S + 1
    reader.changed("ma_kitchen")
    await asyncio.sleep(0.1)
    assert ctx.directives.sent == []


async def test_an_edit_made_through_homeframe_is_pushed_at_once(monkeypatch) -> None:
    monkeypatch.setattr("homeframe.music.upnext.PUSH_GAP_S", 0.01)
    from homeframe.api.music import _queues_changed

    music = FakeMusic()
    ctx = _ctx(music)
    await up_next_of(ctx).read("media_player.kitchen")
    _queues_changed(ctx, ["ma_kitchen"])
    await asyncio.sleep(0.1)
    assert ctx.directives.sent == [{"type": "up_next", "queue_id": "ma_kitchen"}]
