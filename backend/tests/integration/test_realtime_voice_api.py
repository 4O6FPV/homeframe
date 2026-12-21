"""Realtime voice through the API (#241, api/voice_realtime.py, voice/realtime/).

Off by default; a key is stored and never shown back; an adult's yes to locks
is kept with who; a screen not on the list gets no session; and on a session,
a model's call to unlock the door is refused (and not run) while a light is
switched through the screen's own service gateway. No provider is reached:
the provider is a fake.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from starlette.websockets import WebSocketDisconnect

from homeframe.api import voice_realtime
from homeframe.permissions.policy import Fact
from homeframe.voice.realtime.providers import Event
from tests.conftest import AdminClient, without_session

ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.3.0", "plugged": True}
HOUSE = {
    "light.kitchen": Fact("light", "kitchen", None, "Kitchen light"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "cover.garage_door": Fact("cover", "garage", "garage", "Garage door"),
}
FAKE_KEY = "sk-test-not-a-real-key-0123456789"  # noqa: S105 - a test value


class FakeProvider:
    """Says what a script says, and writes down what it was given."""

    script: list[Event] = []
    given: list[tuple[str, str, dict]] = []
    audio: list[bytes] = []

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self._queue: asyncio.Queue[Event | None] = asyncio.Queue()
        self.calls = 0

    async def open(self, *, instructions: str, tools, voice: str) -> None:
        assert "find_devices" in {t["name"] for t in tools}
        for event in self.script:
            if event.kind != "tool_call":
                await self._queue.put(event)
        self._pending = [e for e in self.script if e.kind == "tool_call"]
        if self._pending:
            await self._queue.put(self._pending.pop(0))
        else:
            await self._queue.put(None)

    async def events(self):
        while True:
            event = await self._queue.get()
            if event is None:
                return
            yield event

    async def tool_result(self, call_id: str, name: str, result: dict) -> None:
        FakeProvider.given.append((call_id, name, result))
        if self._pending:
            await self._queue.put(self._pending.pop(0))
        else:
            await self._queue.put(Event("turn_done"))
            await self._queue.put(None)

    async def send_audio(self, pcm: bytes) -> None:
        FakeProvider.audio.append(pcm)

    async def end_audio(self) -> None: ...

    async def interrupt(self) -> None: ...

    async def close(self) -> None: ...


@pytest.fixture
def screen(app, admin_client: AdminClient, monkeypatch) -> dict[str, str]:
    assert admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen"}
                             ).status_code == 201
    token = admin_client.post("/api/panels/kitchen/token").json()["token"]
    with without_session(admin_client) as anon:
        assert anon.post("/api/agent/report", json=ANDROID,
                         headers={"X-Panel-Token": token}).status_code == 200
    ctx = app.state.ctx
    monkeypatch.setattr(ctx.permissions, "facts", HOUSE.get)
    called: list[tuple[str, str, dict]] = []

    async def call(domain, service, *, service_data=None, target=None, caller="?", **_kw):
        called.append((domain, service, {"target": target, "caller": caller}))

    monkeypatch.setattr(ctx.services, "call", call)
    monkeypatch.setattr(voice_realtime.realtime_providers, "make_provider",
                        lambda *a, **k: FakeProvider())
    FakeProvider.given = []
    FakeProvider.audio = []
    return {"token": token, "called": called}  # type: ignore[dict-item]


def save(admin: AdminClient, **change) -> dict:
    body = {"enabled": True, "provider": "openai", "screens": ["kitchen"],
            "allow_sensitive": False, "keys": {}, **change}
    response = admin.put("/api/voice/realtime", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_off_by_default_with_the_table_of_providers(admin_client: AdminClient) -> None:
    got = admin_client.get("/api/voice/realtime").json()
    assert got["enabled"] is False
    assert got["sensitive"] is None
    assert got["has_key"] == {"openai": False, "gemini": False}
    modes = {p["id"]: p["mode"] for p in got["providers"]}
    assert modes["openai"] == "realtime" and modes["gemini"] == "realtime"
    assert modes["claude"] == "fast"


def test_a_key_is_stored_and_never_shown(admin_client: AdminClient, screen) -> None:
    saved = save(admin_client, keys={"openai": FAKE_KEY})
    assert saved["has_key"]["openai"] is True
    text = admin_client.get("/api/voice/realtime").text
    assert FAKE_KEY not in text
    # None keeps it; "" forgets it.
    assert save(admin_client, keys={"openai": None})["has_key"]["openai"] is True
    assert save(admin_client, keys={"openai": ""})["has_key"]["openai"] is False


def test_an_adults_yes_is_kept_with_who(admin_client: AdminClient, screen) -> None:
    saved = save(admin_client, allow_sensitive=True)
    assert saved["sensitive"]["by"]
    assert save(admin_client, allow_sensitive=False)["sensitive"] is None


def test_unknown_screens_are_dropped(admin_client: AdminClient, screen) -> None:
    assert save(admin_client, screens=["kitchen", "nope"])["screens"] == ["kitchen"]


def _talk(admin: AdminClient, token: str) -> list[Any]:
    got: list[Any] = []
    with admin.raw.websocket_connect("/api/voice/realtime/session",
                                     headers={"X-Panel-Token": token}) as ws:
        ws.send_bytes(b"\x00\x00" * 160)
        while True:
            try:
                message = ws.receive()
            except WebSocketDisconnect:
                break
            if message.get("type") == "websocket.close":
                break
            if message.get("text"):
                got.append(json.loads(message["text"]))
            elif message.get("bytes"):
                got.append(message["bytes"])
    return got


def test_no_session_for_a_screen_not_listed(admin_client: AdminClient, screen) -> None:
    save(admin_client, screens=[], keys={"openai": FAKE_KEY})
    with pytest.raises(WebSocketDisconnect) as closed:
        with admin_client.raw.websocket_connect("/api/voice/realtime/session",
                                                headers={"X-Panel-Token": screen["token"]}):
            pass
    assert closed.value.code == 4403


def test_no_session_while_off(admin_client: AdminClient, screen) -> None:
    save(admin_client, enabled=False, keys={"openai": FAKE_KEY})
    with pytest.raises(WebSocketDisconnect) as closed:
        with admin_client.raw.websocket_connect("/api/voice/realtime/session",
                                                headers={"X-Panel-Token": screen["token"]}):
            pass
    assert closed.value.code == 4403


@pytest.mark.parametrize("allow_sensitive", [False, True])
def test_a_session_refuses_the_door_and_switches_the_light(
    admin_client: AdminClient, screen, allow_sensitive: bool,
) -> None:
    save(admin_client, keys={"openai": FAKE_KEY}, allow_sensitive=allow_sensitive)
    FakeProvider.script = [
        Event("audio", audio=b"\x01\x00" * 240),
        Event("tool_call", call_id="c1", name="control_device",
              args={"entity_id": "lock.front_door", "action": "unlock"}),
        Event("tool_call", call_id="c2", name="control_device",
              args={"entity_id": "cover.garage_door", "action": "open"}),
        Event("tool_call", call_id="c3", name="control_device",
              args={"entity_id": "light.kitchen", "action": "turn_on"}),
    ]
    got = _talk(admin_client, screen["token"])
    results = {call_id: result for call_id, _name, result in FakeProvider.given}
    # Allowed by an adult or not: nobody the house recognizes is speaking.
    assert results["c1"]["ok"] is False
    assert results["c2"]["ok"] is False
    assert results["c3"]["ok"] is True
    assert [(d, s) for d, s, _ in screen["called"]] == [("light", "turn_on")]
    assert screen["called"][0][2]["caller"] == "panel:kitchen"
    assert any(isinstance(m, bytes) for m in got)
    assert {"type": "done"} in got


def test_a_tool_homeframe_never_heard_of_is_refused(admin_client: AdminClient, screen) -> None:
    save(admin_client, keys={"openai": FAKE_KEY})
    FakeProvider.script = [Event("tool_call", call_id="x", name="call_service",
                                 args={"domain": "lock", "service": "unlock"})]
    _talk(admin_client, screen["token"])
    assert FakeProvider.given[0][2]["ok"] is False
    assert screen["called"] == []


def test_the_screens_frames_reach_the_provider(app) -> None:
    from types import SimpleNamespace

    from homeframe.voice.realtime.session import RealtimeSession
    from homeframe.voice.realtime.settings import RealtimeSettings

    FakeProvider.audio = []
    talk = RealtimeSession(app.state.ctx, SimpleNamespace(id="kitchen", name="Kitchen"),
                           FakeProvider(), RealtimeSettings(enabled=True))  # type: ignore[arg-type]

    async def frames() -> list[bool]:
        return [await talk.take(b"\x00\x01" * 80), await talk.take('{"type": "end"}'),
                await talk.take("not json"), await talk.take('{"type": "bye"}'),
                await talk.take(None)]

    assert asyncio.run(frames()) == [True, True, True, False, False]
    assert FakeProvider.audio == [b"\x00\x01" * 80]
