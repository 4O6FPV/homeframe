"""`python -m demo.run`: the whole demo in one process tree.

1. the demo house's Home Assistant (the mock, demo/house.py) on 127.0.0.1:8123;
2. the Homeframe server (`python -m homeframe`), as a child process;
3. the seeder (demo/seed.py), once the server answers;
4. a check-in from every demo screen every 15 seconds, and for each demo Pi a
   stand-in for its kiosk browser (a board socket held open), until stopped.

The data directory is whatever HOMEFRAME_DATA_DIR says; the demo image points
it at a fresh directory, so every start is a new demo house.

HOMEFRAME_DEMO_NOW sets the clock all of it runs on (demo/clock.py): the capture
sets it, so its answers are the same whenever it runs.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import signal
import subprocess
import sys
from pathlib import Path

from tests.doubles import mock_ha
from websockets.asyncio.client import connect

from demo import clock, house, seed

log = logging.getLogger("homeframe.demo")
HA_PORT = 8123


def screens_file(environ: dict[str, str] | None = None) -> Path:
    """Where the demo screens' tokens are kept: a file in the data directory.

    The file name once sat inside the `# noqa` comment of this line, so the
    path was the data directory itself and every start of the demo image died
    on `IsADirectoryError` while seeding (found by the WebKit phone checks,
    2026-12-01)."""
    environ = os.environ if environ is None else environ
    return Path(environ.get("HOMEFRAME_DATA_DIR", "/tmp")) / "demo-screens.json"  # noqa: S108


async def start_house() -> mock_ha.MockHA:
    mock = mock_ha.MockHA(token=house.DEMO_HA_TOKEN, state=house.build_demo_state())
    mock.on_service_call = house.react(mock)
    mock._server = await mock_ha.serve(mock._handle, "127.0.0.1", HA_PORT)  # noqa: SLF001
    mock._port = HA_PORT  # noqa: SLF001
    return mock


async def hold_screen(port: int, token: str, board: str, stop: asyncio.Event) -> None:
    """Keep a Pi's board socket open, as its kiosk browser would, so the admin
    sees the screen showing its board (core/screen_status.py)."""
    url = f"ws://127.0.0.1:{port}/ws/panel?dashboard_id={board}"
    headers = {"X-Panel-Token": token, **seed.demo_headers()}
    while not stop.is_set():
        try:
            async with connect(url, additional_headers=headers, max_size=None) as socket:
                async for _message in socket:
                    if stop.is_set():
                        break
        except Exception as error:  # noqa: BLE001 - reconnect, as a browser would
            log.debug("demo: board socket dropped: %s", error)
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass


async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    port = int(os.environ.get("HOMEFRAME_PORT", "8080"))
    base = f"http://127.0.0.1:{port}"
    tokens_file = screens_file()

    # The seeder's pass through the read-only guard (core/demo.py): made here,
    # given to the server and the seeder only, never printed.
    os.environ.setdefault("HOMEFRAME_DEMO_SEED_KEY", secrets.token_urlsafe(32))
    # The demo's clock, when one is set: here (the house's dates, the seeder's)
    # and in the server, which starts on the same time (demo/clock.py).
    frozen = clock.freeze()
    await start_house()
    log.info("demo: the demo house's Home Assistant is up (mock, 127.0.0.1:%d)", HA_PORT)
    command = ["-m", "demo.clock", "homeframe"] if frozen else ["-m", "homeframe"]
    server = subprocess.Popen([sys.executable, *command])  # noqa: S603

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        tokens = await asyncio.to_thread(seed.seed, base, tokens_file)
        boards = await asyncio.to_thread(seed.pi_boards, base)
        screens = [asyncio.create_task(hold_screen(port, tokens[pid], board, stop))
                   for pid, board in boards.items() if pid in tokens]
        log.info(
            "demo: ready. Open http://localhost:%d/admin and sign in as %s / %s",
            port, seed.DEMO_USER, seed.DEMO_PASSWORD,
        )
        while not stop.is_set() and server.poll() is None:
            try:
                await asyncio.wait_for(stop.wait(), timeout=15)
            except TimeoutError:
                try:
                    await asyncio.to_thread(seed.beat, base, tokens)
                except Exception as error:  # noqa: BLE001 - a missed beat must not end the demo
                    log.warning("demo: check-in failed: %s", error)
        for task in screens:
            task.cancel()
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()
    return server.returncode or 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
