"""A TV's answer to each screen command is logged, waited for, and the screen brought up over
ADB when it never came or Android kept it behind another app (tv/acks.py).

2026-12-02: the 06:00 brief was forwarded to the bedroom TV, the app held it back behind a
YouTube video left on overnight, and the server's log said nothing about it."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from homeframe.tv import acks as acks_mod
from homeframe.tv.acks import Acks, am_start_args, broadcast_payload
from homeframe.tv.pubsub import Hub
from tests.doubles.recording_log import RecordingLog

MORNING = {
    "type": "command",
    "id": "01M8VGW649PKBEYJ3P9QEWA0YD",
    "action": "show_morning",
    "data": {"minutes": 200},
}


def _acks(monkeypatch) -> tuple[Acks, RecordingLog, list[tuple[str, str, dict[str, Any]]]]:
    log = RecordingLog()
    monkeypatch.setattr(acks_mod, "log", log)
    calls: list[tuple[str, str, dict[str, Any]]] = []
    a = Acks()
    a.timeout = 0.01

    async def send(tv: str, message: dict[str, Any]) -> bool:
        calls.append(("send", tv, message))
        return True

    async def front(tv: str, message: dict[str, Any]) -> str:
        calls.append(("am_start", tv, message))
        return "Starting: Intent { act=android.intent.action.MAIN }"

    async def over(tv: str, message: dict[str, Any]) -> str:
        calls.append(("broadcast", tv, message))
        return "Broadcast completed: result=0"

    a.send, a.bring_to_front, a.hand_over = send, front, over
    a.hello("bedroom", {"type": "hello", "acks": True})
    return a, log, calls


def test_a_shown_answer_is_logged_and_nothing_more_happens(monkeypatch) -> None:
    a, log, calls = _acks(monkeypatch)

    async def go() -> None:
        a.sent("bedroom", MORNING, True)
        assert ("bedroom", MORNING["id"]) in a.pending
        a.result("bedroom", {"id": MORNING["id"], "action": "show_morning", "result": "shown"})
        await asyncio.sleep(0.05)

    asyncio.run(go())
    assert calls == []
    assert log.events("tv_command_ack")[0]["result"] == "shown"
    assert log.events("tv_command_ack")[0]["late"] is False
    assert not a.pending


def test_held_because_somebody_watches_is_logged_and_respected(monkeypatch) -> None:
    a, log, calls = _acks(monkeypatch)

    async def go() -> None:
        a.sent("bedroom", MORNING, True)
        a.result(
            "bedroom",
            {
                "id": MORNING["id"],
                "action": "show_morning",
                "result": "held",
                "detail": "com.example.video is playing; remote used 3 min ago",
            },
        )
        await asyncio.sleep(0.05)

    asyncio.run(go())
    assert calls == []
    assert log.events("tv_command_held")[0]["detail"].startswith("com.example.video")


def test_no_answer_asks_again_then_hands_it_over_through_adb(monkeypatch) -> None:
    a, log, calls = _acks(monkeypatch)

    async def go() -> None:
        a.sent("bedroom", MORNING, True)
        await asyncio.sleep(0.1)

    asyncio.run(go())
    assert [c[0] for c in calls] == ["send", "broadcast"]
    assert calls[0][2] is MORNING
    assert log.levels("tv_command_unanswered") == ["warning"]
    assert log.events("tv_command_fallback")[0]["method"] == "adb_broadcast"
    assert log.events("tv_command_fallback")[0]["ok"] is True
    assert not a.pending


def test_an_answer_to_the_second_ask_stops_the_fallback(monkeypatch) -> None:
    a, _log, calls = _acks(monkeypatch)
    a.timeout = 0.05

    async def go() -> None:
        a.sent("bedroom", MORNING, True)
        await asyncio.sleep(0.07)  # asked again
        a.result("bedroom", {"id": MORNING["id"], "action": "show_morning", "result": "shown"})
        await asyncio.sleep(0.1)

    asyncio.run(go())
    assert [c[0] for c in calls] == ["send"]


def test_not_shown_brings_the_screen_up_with_am_start(monkeypatch) -> None:
    a, log, calls = _acks(monkeypatch)

    async def go() -> None:
        a.sent("bedroom", MORNING, True)
        task = a.result(
            "bedroom",
            {"id": MORNING["id"], "action": "show_morning", "result": "not_shown"},
        )
        assert task is not None
        await task

    asyncio.run(go())
    assert calls == [("am_start", "bedroom", MORNING)]
    assert log.levels("tv_command_failed") == ["warning"]
    assert log.events("tv_command_fallback")[0]["method"] == "adb_am_start"


def test_a_fallback_adb_cannot_reach_is_an_error_in_the_log(monkeypatch) -> None:
    a, log, _calls = _acks(monkeypatch)

    async def unreachable(tv: str, message: dict[str, Any]) -> str:
        raise OSError("device offline")

    a.bring_to_front = unreachable

    async def go() -> None:
        a.sent("bedroom", MORNING, True)
        await a.result("bedroom", {"id": MORNING["id"], "action": "show_morning",
                                   "result": "not_shown"})

    asyncio.run(go())
    failed = log.events("tv_command_failed")
    assert failed[-1]["result"] == "fallback_failed"
    assert log.levels("tv_command_failed")[-1] == "error"


def test_an_offline_tv_gets_it_over_adb_at_once(monkeypatch) -> None:
    a, log, calls = _acks(monkeypatch)

    async def go() -> None:
        a.sent("bedroom", MORNING, False)
        await asyncio.sleep(0.005)

    asyncio.run(go())
    assert [c[0] for c in calls] == ["broadcast"]
    assert log.count("tv_command_undelivered") == 1


def test_only_screen_commands_to_tvs_that_answer_are_waited_for(monkeypatch) -> None:
    a, _log, _calls = _acks(monkeypatch)

    async def go() -> None:
        a.sent("office", MORNING, True)  # no "acks" in its hello: an older app
        a.sent("bedroom", {**MORNING, "id": "x1", "action": "open_app"}, True)
        a.sent("bedroom", {**MORNING, "id": ""}, True)
        a.hello("bedroom", {"type": "hello"})  # downgraded
        a.sent("bedroom", {**MORNING, "id": "x2"}, True)

    asyncio.run(go())
    assert not a.pending


def test_a_late_answer_is_still_logged(monkeypatch) -> None:
    a, log, _calls = _acks(monkeypatch)

    async def go() -> None:
        a.result("bedroom", {"id": "old", "action": "open_app", "result": "done"})

    asyncio.run(go())
    assert log.events("tv_command_ack")[0]["late"] is True


def test_the_adb_commands_carry_the_screen_and_the_command() -> None:
    assert am_start_args(MORNING) == ["--es", "screen", "morning", "--el", "minutes", "200"]
    assert am_start_args({"action": "go_home", "data": {}}) == []
    assert am_start_args({"action": "show_camera", "data": {"camera": "front_porch"}}) == [
        "--es", "screen", "cameras", "--es", "camera", "front_porch"]
    # nothing that could bend the shell line gets in
    assert am_start_args({"action": "show_camera", "data": {"camera": "x; reboot"}}) == [
        "--es", "screen", "cameras"]
    body = json.loads(base64.b64decode(broadcast_payload(MORNING)))
    assert body == {"id": MORNING["id"], "action": "show_morning", "data": {"minutes": 200}}


class _Socket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_json(self, message: dict[str, Any]) -> None:
        self.sent.append(message)

    async def close(self, code: int = 1000) -> None:
        pass


def test_a_broadcast_tells_the_watcher_which_tvs_it_reached(monkeypatch) -> None:
    from homeframe.tv import store as db

    monkeypatch.setattr(db, "q", lambda *_a: [{"id": "bedroom", "room": "bedroom"},
                                              {"id": "office", "room": "office"}])
    seen: list[tuple[str, str, bool]] = []

    async def go() -> None:
        hub = Hub()
        await hub.attach("bedroom", _Socket())
        hub.after_command = lambda tv, m, ok: seen.append((tv, m["action"], ok))
        await hub.broadcast(MORNING)
        await hub.broadcast({"type": "config"})  # not a command: not watched

    asyncio.run(go())
    assert seen == [("bedroom", "show_morning", True), ("office", "show_morning", False)]
