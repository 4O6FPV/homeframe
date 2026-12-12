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
import json
import logging
import os
import secrets
import signal
import subprocess
import sys
from pathlib import Path

from tests.doubles import mock_ha
from websockets.asyncio.client import connect

from demo import clock, house, kiosk, seed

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


#: The port the demo's TV checks in on (the TV listener, tv/server.py), loopback
#: use only: the image publishes 8080 alone.
TV_PORT = 8520


async def hold_tv(tokens_file: Path, stop: asyncio.Event) -> None:
    """The living room TV's app, checking in the way the real one does: its
    socket held open on the TV listener, a heartbeat every half minute."""
    path = seed.extras_file(tokens_file)
    extras = json.loads(path.read_text()) if path.is_file() else {}
    token = extras.get("tv_token")
    if not token:
        return
    port = os.environ.get("HOMEFRAME_TV_PORT", str(TV_PORT))
    hello = dict(seed.TV_HELLO)
    while not stop.is_set():
        try:
            async with connect(f"ws://127.0.0.1:{port}/api/tv/ws?token={token}", max_size=None) as socket:
                await socket.send(json.dumps(hello))
                while not stop.is_set():
                    try:
                        await asyncio.wait_for(socket.recv(), timeout=30)
                    except TimeoutError:
                        await socket.send(json.dumps({**hello, "type": "heartbeat"}))
        except Exception as error:  # noqa: BLE001 - reconnect, as the app would
            log.debug("demo: TV socket dropped: %s", error)
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass


#: A control port for the outage checks (tools/uiqa/crawl/outage.py, #134):
#: set, the demo listens on 127.0.0.1 at it for `POST /server/stop`,
#: `/server/start`, `/ha/stop`, `/ha/start` and `GET /tokens` (the demo
#: screens' tokens). Never set in the published image; loopback only.
CONTROL_PORT_ENV = "HOMEFRAME_DEMO_CONTROL_PORT"


class Outages:
    """The server process and the mock Home Assistant, stoppable on purpose.

    The outage checks stop the real server (not a proxy in front of it) and the
    house's Home Assistant, as a power cut or a crash would, and start them
    again on the same data directory."""

    def __init__(self, command: list[str], house: mock_ha.MockHA, tokens: dict[str, str]):
        self.command = command
        self.house = house
        self.tokens = tokens
        self.server = self._spawn()
        self.stopped = False

    def _spawn(self) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, *self.command])  # noqa: S603

    def running(self) -> bool:
        """The server is up, or was stopped on purpose (the demo keeps going)."""
        return self.stopped or self.server.poll() is None

    async def act(self, verb: str) -> str:
        if verb == "server/stop" and not self.stopped:
            self.stopped = True
            self.server.kill()
            await asyncio.to_thread(self.server.wait)
        elif verb == "server/start" and self.stopped:
            self.server = self._spawn()
            self.stopped = False
        elif verb == "ha/stop":
            await self.house.drop_all_connections()
            await self.house.stop()
        elif verb == "ha/start" and self.house._server is None:  # noqa: SLF001
            self.house._server = await mock_ha.serve(self.house._handle, "127.0.0.1", HA_PORT)  # noqa: SLF001
        else:
            return "unchanged"
        log.info("demo: control %s", verb)
        return "done"

    async def serve_control(self, port: int) -> asyncio.Server:
        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                line = (await reader.readline()).decode("latin-1").split()
                while (await reader.readline()) not in (b"\r\n", b"\n", b""):
                    pass
                method, path = (line + ["", ""])[:2]
                if method == "GET" and path == "/tokens":
                    status, text = 200, json.dumps(self.tokens)
                elif method == "POST" and path.strip("/") in (
                        "server/stop", "server/start", "ha/stop", "ha/start"):
                    status, text = 200, await self.act(path.strip("/"))
                else:
                    status, text = 404, "no"
                data = text.encode()
                writer.write(f"HTTP/1.1 {status} X\r\nContent-Length: {len(data)}\r\n"
                             "Connection: close\r\n\r\n".encode() + data)
                await writer.drain()
            finally:
                writer.close()

        return await asyncio.start_server(handle, "127.0.0.1", port)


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
    # The TV listener, for the demo's own TV (hold_tv); and the tablet that keeps
    # its kiosk app (demo/kiosk.py), which must answer before the seeder adopts it.
    os.environ.setdefault("HOMEFRAME_TV_PORT", str(TV_PORT))
    await kiosk.serve()
    frozen = clock.freeze()
    house_ha = await start_house()
    log.info("demo: the demo house's Home Assistant is up (mock, 127.0.0.1:%d)", HA_PORT)
    command = ["-m", "demo.clock", "homeframe"] if frozen else ["-m", "homeframe"]
    tokens: dict[str, str] = {}
    outages = Outages(command, house_ha, tokens)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        tokens.update(await asyncio.to_thread(seed.seed, base, tokens_file))
        # The dishwasher finishes its cycle: "Empty the dishwasher" appears on
        # the chart for whoever's turn it is (#145, chores/service.py).
        await house_ha.set_state(house.DISHWASHER, "clean")
        control_port = os.environ.get(CONTROL_PORT_ENV)
        if control_port:
            await outages.serve_control(int(control_port))
            log.info("demo: outage control on 127.0.0.1:%s", control_port)
        boards = await asyncio.to_thread(seed.pi_boards, base)
        screens = [asyncio.create_task(hold_screen(port, tokens[pid], board, stop))
                   for pid, board in boards.items() if pid in tokens]
        screens.append(asyncio.create_task(hold_tv(tokens_file, stop)))
        log.info(
            "demo: ready. Open http://localhost:%d (Start here; the admin is %s / %s)",
            port, seed.DEMO_USER, seed.DEMO_PASSWORD,
        )
        while not stop.is_set() and outages.running():
            try:
                await asyncio.wait_for(stop.wait(), timeout=15)
            except TimeoutError:
                if outages.stopped:
                    continue
                try:
                    await asyncio.to_thread(seed.beat, base, tokens)
                    await asyncio.to_thread(seed.beat_extras, base, tokens_file)
                except Exception as error:  # noqa: BLE001 - a missed beat must not end the demo
                    log.warning("demo: check-in failed: %s", error)
        for task in screens:
            task.cancel()
    finally:
        server = outages.server
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()
    return server.returncode or 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
