"""Exit if the event loop stops turning, so the container is restarted.

Docker's restart policy acts on a container that *exits*; a container whose
health check fails is marked unhealthy and left exactly as it is. A wedged
event loop — a blocking call somewhere, a deadlock in a library — therefore
left every panel with a socket that accepted and never answered, for as long
as nobody looked.

A task on the loop stamps the time every few seconds; a plain thread checks
the stamp. If the loop has not turned for `stall_seconds`, the thread logs and
ends the process, and `restart: unless-stopped` brings it back. A thread, not a
task, because a stalled loop cannot run the task that would notice.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Callable

from homeframe.core.logging import get_logger

log = get_logger(__name__)

TICK_SECONDS = 5.0
STALL_SECONDS = 60.0


class LoopWatchdog:
    def __init__(
        self,
        *,
        stall_seconds: float = STALL_SECONDS,
        tick_seconds: float = TICK_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        on_stall: Callable[[float], None] | None = None,
    ) -> None:
        self.stall_seconds = stall_seconds
        self.tick_seconds = tick_seconds
        self._clock = clock
        self._on_stall = on_stall or _exit_process
        self.last_tick = clock()
        self._stop = threading.Event()
        self._task: asyncio.Task | None = None
        self._thread: threading.Thread | None = None

    async def _ticker(self) -> None:
        while True:
            self.last_tick = self._clock()
            await asyncio.sleep(self.tick_seconds)

    def check(self) -> bool:
        """One look. True if the loop is turning."""
        stalled = self._clock() - self.last_tick
        if stalled > self.stall_seconds:
            self._on_stall(stalled)
            return False
        return True

    def _watch(self) -> None:
        while not self._stop.wait(self.tick_seconds):
            if not self.check():
                return

    def start(self) -> None:
        self.last_tick = self._clock()
        self._task = asyncio.get_running_loop().create_task(self._ticker())
        self._thread = threading.Thread(target=self._watch, name="loop-watchdog", daemon=True)
        self._thread.start()

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass


def _exit_process(stalled: float) -> None:
    log.critical(
        "event_loop_stalled",
        seconds=round(stalled, 1),
        hint="exiting so the container restart policy brings the server back",
    )
    # os._exit, not sys.exit: this is a side thread, and the loop that would
    # run a graceful shutdown is the thing that is stuck.
    os._exit(70)
