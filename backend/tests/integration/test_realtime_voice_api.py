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
#: A wall screen's agent (no platform: a Pi).
WALL = {"screen_state": "on", "agent_version": "0.7.30"}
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
        assert anon.post("/api/agent/report", json=WALL,
                         headers={"X-Panel-Token": token}).status_code == 200
    ctx = app.state.ctx
    told: list[tuple[str, dict]] = []
    monkeypatch.setattr(ctx.directives, "send", lambda panel_id, d: told.append((panel_id, d)) or 1)
    monkeypatch.setattr(ctx.permissions, "facts", HOUSE.get)
    called: list[tuple[str, str, dict]] = []

    async def call(domain, service, *, service_data=None, target=None, caller="?", **_kw):
        called.append((domain, service, {"target": target, "caller": caller}))

    monkeypatch.setattr(ctx.services, "call", call)
    monkeypatch.setattr(voice_realtime.realtime_providers, "make_provider",
                        lambda *a, **k: FakeProvider())
    FakeProvider.given = []
    FakeProvider.audio = []
    return {"token": token, "called": called, "told": told}  # type: ignore[dict-item]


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


# --- a wall screen's side (the wake word handed over, and back) ---------------------------


def _refused(admin: AdminClient, token: str) -> int:
    with pytest.raises(WebSocketDisconnect) as closed:
        with admin.raw.websocket_connect("/api/voice/realtime/session",
                                         headers={"X-Panel-Token": token}):
            pass
    return closed.value.code


def _handbacks(screen) -> list[str]:
    return [panel for panel, d in screen["told"] if d == {"type": "voice_handback"}]


def _agent_voice(admin: AdminClient, token: str) -> dict:
    with without_session(admin) as anon:
        return anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()["voice"]


def test_the_wall_is_told_realtime_only_when_it_can_have_it(
        admin_client: AdminClient, screen) -> None:
    """Off, not listed, or no key: its wake word stays Home Assistant's."""
    assert _agent_voice(admin_client, screen["token"])["realtime"] is False
    save(admin_client)                               # on and listed, no key
    assert _agent_voice(admin_client, screen["token"])["realtime"] is False
    assert admin_client.get("/api/voice/realtime").json()["fallback"] == {"why": "no_key"}
    screen["told"].clear()
    save(admin_client, keys={"openai": FAKE_KEY})
    assert _agent_voice(admin_client, screen["token"])["realtime"] is True
    assert admin_client.get("/api/voice/realtime").json()["fallback"] is None
    # Told at once, with its whole voice settings.
    pushed = [d for panel, d in screen["told"] if d.get("type") == "voice"]
    assert pushed and pushed[-1]["settings"]["realtime"] is True
    screen["told"].clear()
    save(admin_client, screens=[])
    assert _agent_voice(admin_client, screen["token"])["realtime"] is False
    assert [d["settings"]["realtime"] for panel, d in screen["told"]
            if d.get("type") == "voice"] == [False]


def test_only_wall_screens_are_offered(admin_client: AdminClient, screen) -> None:
    assert admin_client.post("/api/panels", json={"id": "tab", "name": "Tab"}).status_code == 201
    token = admin_client.post("/api/panels/tab/token").json()["token"]
    with without_session(admin_client) as anon:
        anon.post("/api/agent/report", json=ANDROID, headers={"X-Panel-Token": token})
    choices = admin_client.get("/api/voice/realtime").json()["screen_choices"]
    assert [c["id"] for c in choices] == ["kitchen"]
    assert choices[0]["voice_on"] is False and choices[0]["hands_over"] is None
    assert save(admin_client, screens=["kitchen", "tab"])["screens"] == ["kitchen"]


def test_a_refused_session_hands_the_wake_word_back(admin_client: AdminClient, screen) -> None:
    save(admin_client, enabled=False, keys={"openai": FAKE_KEY})
    assert _refused(admin_client, screen["token"]) == 4403
    save(admin_client, keys={"openai": ""})
    assert _refused(admin_client, screen["token"]) == 4409
    assert _handbacks(screen) == ["kitchen", "kitchen"]


def test_a_provider_that_fails_sends_screens_to_home_assistant_for_a_while(
        admin_client: AdminClient, screen, monkeypatch) -> None:
    from homeframe.voice.realtime.providers import ProviderError

    save(admin_client, keys={"openai": FAKE_KEY})
    opened: list[int] = []

    class Refusing(FakeProvider):
        async def open(self, **_kw) -> None:
            opened.append(1)
            raise ProviderError("Incorrect API key provided")

    monkeypatch.setattr(voice_realtime.realtime_providers, "make_provider",
                        lambda *a, **k: Refusing())
    assert _refused(admin_client, screen["token"]) == 4502
    fallback = admin_client.get("/api/voice/realtime").json()["fallback"]
    assert fallback["why"] == "failing" and "Incorrect API key" in fallback["detail"]
    assert FAKE_KEY not in json.dumps(fallback)
    # The next wake word goes straight to Home Assistant: the provider is not asked.
    assert _refused(admin_client, screen["token"]) == 4503
    assert opened == [1] and _handbacks(screen) == ["kitchen", "kitchen"]
    # A save tries it again.
    save(admin_client)
    assert admin_client.get("/api/voice/realtime").json()["fallback"] is None


def test_a_provider_that_breaks_off_before_answering_hands_back(
        admin_client: AdminClient, screen) -> None:
    save(admin_client, keys={"openai": FAKE_KEY})
    FakeProvider.script = [Event("error", text="server_error")]
    got = _talk(admin_client, screen["token"])
    assert {"type": "error", "text": "server_error"} in got
    assert _handbacks(screen) == ["kitchen"]
    assert admin_client.get("/api/voice/realtime").json()["fallback"]["why"] == "failing"


def test_a_page_without_a_microphone_hands_back(
        admin_client: AdminClient, screen, monkeypatch) -> None:
    save(admin_client, keys={"openai": FAKE_KEY})

    class Waiting(FakeProvider):
        async def open(self, **_kw) -> None:
            """Ready, and silent until the screen says something."""

    monkeypatch.setattr(voice_realtime.realtime_providers, "make_provider",
                        lambda *a, **k: Waiting())
    with admin_client.raw.websocket_connect("/api/voice/realtime/session",
                                            headers={"X-Panel-Token": screen["token"]}) as ws:
        ws.send_text(json.dumps({"type": "handback"}))
        with pytest.raises(WebSocketDisconnect):
            while True:
                ws.receive_text()
    assert _handbacks(screen) == ["kitchen"]


# --- one way to talk: the follow-up setting and talking over Home Assistant ----------------


def test_one_follow_up_setting_for_realtime_and_home_assistants_pipeline(
        admin_client: AdminClient, screen) -> None:
    assert admin_client.get("/api/voice/realtime").json()["follow_up"] == "asked"
    assert _agent_voice(admin_client, screen["token"])["follow_up"] == "asked"
    screen["told"].clear()
    save(admin_client, enabled=False, follow_up="always")
    # Every wall hears it, realtime on or not: Home Assistant's pipeline uses it too.
    assert _agent_voice(admin_client, screen["token"])["follow_up"] == "always"
    assert [d["settings"]["follow_up"] for _p, d in screen["told"] if d.get("type") == "voice"]
    assert admin_client.put("/api/voice/realtime", json={
        "enabled": False, "follow_up": "sometimes"}).status_code == 422
    # The realtime session says it to the page first.
    save(admin_client, keys={"openai": FAKE_KEY}, follow_up="always")
    FakeProvider.script = []
    got = _talk(admin_client, screen["token"])
    assert got[0] == {"type": "hello", "follow_up": "always"}


def _barge(admin: AdminClient, token: str | None, csrf: bool = True) -> int:
    with without_session(admin) as anon:
        headers = {"X-Panel-Token": token} if token else {}
        if csrf:
            anon.cookies.set("hadash_csrf", "csrf-test")
            headers["X-CSRF-Token"] = "csrf-test"
        return anon.post("/api/voice/screen/barge-in", json={}, headers=headers).status_code


def test_talking_over_home_assistants_answer_tells_the_walls_agent(
        admin_client: AdminClient, screen) -> None:
    assert _barge(admin_client, screen["token"]) == 200
    assert ("kitchen", {"type": "voice_turn", "action": "barge_in"}) in screen["told"]
    screen["told"].clear()
    assert _barge(admin_client, None) == 401
    assert _barge(admin_client, screen["token"], csrf=False) == 403
    assert screen["told"] == []


def test_a_tablet_cannot_ask_a_wall_agent_to_stop(admin_client: AdminClient, screen) -> None:
    assert admin_client.post("/api/panels", json={"id": "tab", "name": "Tab"}).status_code == 201
    token = admin_client.post("/api/panels/tab/token").json()["token"]
    with without_session(admin_client) as anon:
        anon.post("/api/agent/report", json=ANDROID, headers={"X-Panel-Token": token})
    assert _barge(admin_client, token) == 409


def test_a_wall_gets_a_connection_opened_ahead_and_the_session_uses_it(
        admin_client: AdminClient, screen, app) -> None:
    from homeframe.voice.realtime.warm import pool_of

    save(admin_client, keys={"openai": FAKE_KEY})
    pool = pool_of(app.state.ctx)
    assert pool.wanted() == {}            # its agent has not said it hands over, nor a page
    with without_session(admin_client) as anon:
        anon.post("/api/agent/report", headers={"X-Panel-Token": screen["token"]},
                  json={**WALL, "voice": {"service": "running", "realtime": True}})
    ctx = app.state.ctx
    real = ctx.directives.has_browser
    ctx.directives.has_browser = lambda panel_id: panel_id == "kitchen"
    try:
        assert list(pool.wanted()) == ["kitchen"]
        save(admin_client, enabled=False)
        assert pool.wanted() == {}
    finally:
        ctx.directives.has_browser = real
