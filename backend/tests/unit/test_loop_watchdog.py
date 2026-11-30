"""A stalled event loop ends the process so the container is restarted."""

import asyncio

from homeframe.core.watchdog import LoopWatchdog


def test_a_turning_loop_is_left_alone():
    t = {"now": 100.0}
    stalls: list[float] = []
    dog = LoopWatchdog(clock=lambda: t["now"], on_stall=stalls.append, stall_seconds=60)
    dog.last_tick = 100.0
    t["now"] = 150.0
    assert dog.check() is True
    assert stalls == []


def test_a_stalled_loop_is_reported_once_it_passes_the_limit():
    t = {"now": 100.0}
    stalls: list[float] = []
    dog = LoopWatchdog(clock=lambda: t["now"], on_stall=stalls.append, stall_seconds=60)
    dog.last_tick = 100.0
    t["now"] = 161.0
    assert dog.check() is False
    assert stalls == [61.0]


def test_the_ticker_keeps_the_stamp_fresh():
    async def run():
        stalls: list[float] = []
        dog = LoopWatchdog(tick_seconds=0.01, stall_seconds=5, on_stall=stalls.append)
        dog.start()
        first = dog.last_tick
        await asyncio.sleep(0.05)
        assert dog.last_tick > first
        await dog.stop()
        return stalls

    assert asyncio.run(run()) == []
