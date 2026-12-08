"""Holding a stream's camera connection up ahead of a viewer (issue 135)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeframe.frigate.client import MAX_WARM_STREAMS, FrigateClient


def client(monkeypatch, hold):
    frigate = FrigateClient(SimpleNamespace())
    monkeypatch.setattr(frigate, "_hold_warm", hold)
    return frigate


def test_a_stream_is_warmed_once_while_it_is_warm_and_again_after(monkeypatch) -> None:
    starts: list[str] = []
    release = asyncio.Event

    async def run() -> None:
        gate = release()

        async def hold(stream, seconds):
            starts.append(stream)
            await gate.wait()

        frigate = client(monkeypatch, hold)
        assert frigate.warm("door_sub")
        assert not frigate.warm("door_sub")
        gate.set()
        await asyncio.sleep(0.01)
        assert frigate.warm("door_sub")
        await asyncio.sleep(0.01)

    asyncio.run(run())
    assert starts == ["door_sub", "door_sub"]


def test_only_a_few_streams_are_held_at_once(monkeypatch) -> None:
    async def run() -> list[bool]:
        gate = asyncio.Event()

        async def hold(stream, seconds):
            await gate.wait()

        frigate = client(monkeypatch, hold)
        said = [frigate.warm(f"cam{i}_sub") for i in range(MAX_WARM_STREAMS + 2)]
        gate.set()
        await asyncio.sleep(0.01)
        return said

    said = asyncio.run(run())
    assert said == [True] * MAX_WARM_STREAMS + [False, False]


def test_without_a_running_loop_there_is_nothing_to_hold_it_on(monkeypatch) -> None:
    async def hold(stream, seconds):
        raise AssertionError("never started")

    assert client(monkeypatch, hold).warm("door_sub") is False
