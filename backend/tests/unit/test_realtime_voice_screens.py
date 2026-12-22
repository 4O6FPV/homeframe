"""Realtime voice on wall screens (#241): the pretend provider the browser test
talks to (voice/realtime/stub.py), and how long a failing provider is left
alone (voice/realtime/screens.py)."""

from __future__ import annotations

import asyncio
import math

import pytest

from homeframe.voice.realtime import providers, stub
from homeframe.voice.realtime.screens import FALLBACK_S, Health


def _sound(seconds: float, loud: bool) -> list[bytes]:
    """64 ms chunks at 16 kHz, as a screen sends them."""
    import array

    out = []
    for _ in range(int(seconds / 0.064)):
        samples = array.array("h", (int((8000 if loud else 0) * math.sin(i / 5))
                                    for i in range(1024)))
        out.append(samples.tobytes())
    return out


async def _talk(provider: stub.StubRealtime, chunks: list[bytes]) -> None:
    for chunk in chunks:
        await provider.send_audio(chunk)


def test_the_stub_answers_after_speech_with_tools_then_its_voice(monkeypatch) -> None:
    monkeypatch.setattr(stub, "ANSWER_S", 0.3)
    monkeypatch.setattr(stub, "CHUNK_S", 0.01)

    async def run() -> list[providers.Event]:
        provider = stub.StubRealtime("k", "m")
        await provider.open(instructions="", tools=(), voice="")
        await _talk(provider, _sound(0.2, False) + _sound(0.5, True) + _sound(0.6, False))
        seen: list[providers.Event] = []
        async for event in provider.events():
            seen.append(event)
            if event.kind == "tool_call":
                devices = [{"entity_id": "light.kitchen_main"}] if event.name == "find_devices" \
                    else []
                await provider.tool_result(event.call_id, event.name,
                                           {"ok": True, "devices": devices})
            if event.kind == "turn_done":
                break
        await provider.close()
        return seen

    seen = asyncio.run(run())
    calls = [(e.name, e.args) for e in seen if e.kind == "tool_call"]
    assert calls == [("find_devices", {"query": "kitchen"}),
                     ("control_device", {"entity_id": "light.kitchen_main", "action": "turn_on"})]
    audio = b"".join(e.audio for e in seen if e.kind == "audio")
    assert len(audio) == int(0.3 * providers.OUTPUT_RATE) * 2
    assert [e.kind for e in seen][-2:] == ["transcript_out", "turn_done"]


def test_the_stub_is_talked_over(monkeypatch) -> None:
    monkeypatch.setattr(stub, "ANSWER_S", 5.0)
    monkeypatch.setattr(stub, "CHUNK_S", 0.01)

    async def run() -> list[str]:
        provider = stub.StubRealtime("k", "m")
        await _talk(provider, _sound(0.4, True) + _sound(0.6, False))
        kinds: list[str] = []
        async for event in provider.events():
            kinds.append(event.kind)
            if event.kind == "tool_call":
                await provider.tool_result(event.call_id, event.name, {"ok": True})
            if kinds.count("audio") == 3:
                await _talk(provider, _sound(0.2, True))
            if event.kind == "speech_started":
                break
        await asyncio.sleep(0.05)
        await provider.close()
        return kinds

    kinds = asyncio.run(run())
    assert kinds[-1] == "speech_started" and kinds.count("audio") < 20
    assert "turn_done" not in kinds


def test_the_stub_is_chosen_only_by_the_servers_environment(monkeypatch) -> None:
    monkeypatch.delenv(stub.ENV, raising=False)
    assert isinstance(providers.make_provider("openai", "k", "m"), providers.OpenAIRealtime)
    monkeypatch.setenv(stub.ENV, "1")
    assert isinstance(providers.make_provider("gemini", "k", "m"), stub.StubRealtime)
    monkeypatch.setenv(stub.ENV, "fail")
    refusing = providers.make_provider("openai", "k", "m")
    with pytest.raises(providers.ProviderError):
        asyncio.run(refusing.open(instructions="", tools=(), voice=""))


def test_a_failing_provider_is_left_alone_for_a_while_then_asked_again() -> None:
    now = [100.0]
    health = Health(clock=lambda: now[0])
    assert health.failing("openai") is None
    health.failed("openai", "quota")
    assert health.failing("openai").why == "quota"
    assert health.failing("gemini") is None
    now[0] += FALLBACK_S - 1
    assert health.failing("openai") is not None
    now[0] += 2
    assert health.failing("openai") is None
    health.failed("gemini", "x")
    health.ok()
    assert health.failing("gemini") is None
