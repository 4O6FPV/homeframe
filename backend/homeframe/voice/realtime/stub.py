"""A pretend realtime provider for tests and demos (#241): no network, no key
used, and the same events a real one gives.

Chosen only when the server runs with `HOMEFRAME_REALTIME_STUB=1` (the
browser test in frontend/e2e/realtime-voice.spec.mjs), never by a setting.
`HOMEFRAME_REALTIME_STUB=fail` makes it refuse to open, for the fallback.
`HOMEFRAME_REALTIME_STUB_OPEN_MS` makes it take that long to open, as a real
provider's connection does (about two seconds, docs/REALTIME-VOICE.md), so the
browser test sees whether a screen's first answer waits for it.

What it does, as a realtime model would, by the loudness of what it hears
(no words are understood):

- speech starts when the sound is loud for two chunks in a row; while it is
  answering, that is a barge-in (`speech_started`) and the answer stops;
- speech ends after `SILENCE_S` of quiet; then it asks `find_devices` for
  "kitchen", switches the first light found on with `control_device`, and
  speaks: `ANSWER_S` of a soft tone at 24 kHz, sent at speaking pace, with
  its words.
"""

from __future__ import annotations

import array
import asyncio
import math
import os
from collections.abc import AsyncIterator
from typing import Any

from homeframe.voice.realtime.providers import (
    INPUT_RATE,
    OUTPUT_RATE,
    Event,
    ProviderError,
)

ENV = "HOMEFRAME_REALTIME_STUB"
OPEN_ENV = "HOMEFRAME_REALTIME_STUB_OPEN_MS"
#: Peak level that counts as speech (of 32767).
LOUD = 1500
SILENCE_S = 0.5
ANSWER_S = 3.0
CHUNK_S = 0.1
SAID = "The kitchen light is on."


def chosen() -> str:
    return os.environ.get(ENV, "")


def open_delay_s() -> float:
    try:
        return max(0.0, min(10.0, float(os.environ.get(OPEN_ENV) or 0) / 1000))
    except ValueError:
        return 0.0


def tone(seconds: float, rate: int = OUTPUT_RATE, hz: float = 330.0) -> bytes:
    n = int(seconds * rate)
    out = array.array("h", (int(6000 * math.sin(2 * math.pi * hz * i / rate))
                            for i in range(n)))
    return out.tobytes()


def _peak(pcm: bytes) -> int:
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    return max((abs(s) for s in samples), default=0)


class StubRealtime:
    id = "stub"

    def __init__(self, key: str, model: str, *, fail: bool = False) -> None:
        self.model = model
        self._fail = fail
        self._queue: asyncio.Queue[Event | None] = asyncio.Queue()
        self._loud = 0
        self._speaking = False
        self._quiet_s = 0.0
        self._answer: asyncio.Task | None = None
        self._results: dict[str, asyncio.Future] = {}
        self._calls = 0
        self.opened = False
        self.closed = False

    async def open(self, *, instructions: str, tools: tuple[dict[str, Any], ...],
                   voice: str) -> None:
        if self._fail:
            raise ProviderError("The pretend provider refused (as asked)")
        if open_delay_s():
            await asyncio.sleep(open_delay_s())
        self.opened = True

    async def events(self) -> AsyncIterator[Event]:
        while True:
            event = await self._queue.get()
            if event is None:
                return
            yield event

    async def send_audio(self, pcm: bytes) -> None:
        seconds = len(pcm) / 2 / INPUT_RATE
        if _peak(pcm) >= LOUD:
            self._loud += 1
            self._quiet_s = 0.0
            if not self._speaking and self._loud >= 2:
                self._speaking = True
                if self._answer is not None and not self._answer.done():
                    self._answer.cancel()
                    await self._queue.put(Event("speech_started"))
        else:
            self._loud = 0
            if self._speaking:
                self._quiet_s += seconds
                if self._quiet_s >= SILENCE_S:
                    self._speaking = False
                    self._answer = asyncio.create_task(self._reply())

    async def end_audio(self) -> None:
        if self._speaking:
            self._speaking = False
            self._answer = asyncio.create_task(self._reply())

    async def send_text(self, text: str) -> None:
        self._answer = asyncio.create_task(self._speak())

    async def _ask(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self._calls += 1
        call_id = f"stub-{self._calls}"
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._results[call_id] = future
        await self._queue.put(Event("tool_call", call_id=call_id, name=name, args=args))
        return await asyncio.wait_for(future, timeout=10)

    async def tool_result(self, call_id: str, name: str, result: dict[str, Any]) -> None:
        future = self._results.pop(call_id, None)
        if future is not None and not future.done():
            future.set_result(result)

    async def _reply(self) -> None:
        found = await self._ask("find_devices", {"query": "kitchen"})
        lights = [d["entity_id"] for d in found.get("devices") or []
                  if str(d.get("entity_id", "")).startswith("light.")]
        if lights:
            await self._ask("control_device", {"entity_id": lights[0], "action": "turn_on"})
        await self._speak()

    async def _speak(self) -> None:
        sound = tone(ANSWER_S)
        step = int(CHUNK_S * OUTPUT_RATE) * 2
        for at in range(0, len(sound), step):
            await self._queue.put(Event("audio", audio=sound[at:at + step]))
            await asyncio.sleep(CHUNK_S)
        await self._queue.put(Event("transcript_out", text=SAID))
        await self._queue.put(Event("turn_done"))

    async def interrupt(self) -> None:
        if self._answer is not None and not self._answer.done():
            self._answer.cancel()

    @property
    def alive(self) -> bool:
        return self.opened and not self.closed

    async def close(self) -> None:
        self.closed = True
        if self._answer is not None:
            self._answer.cancel()
        await self._queue.put(None)
