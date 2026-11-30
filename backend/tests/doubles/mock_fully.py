"""A fake Fully Kiosk Browser tablet — its REST admin API on a real socket.

Fully's whole admin surface is one GET endpoint: `/?cmd=<command>&password=<pw>
&type=json`. The fake implements the commands the driver pins (getDeviceInfo,
loadStartUrl, loadUrl, setStringSetting — including the `screenBrightness`
setting, which is how Fully takes brightness — screenOn/Off,
startScreensaver/stopScreensaver, restartApp, toForeground) over real HTTP,
holds real device state that the commands mutate, and records every command it
was asked — so a test asserts what the *device* was told, not what the client
meant to say. The names are cross-checked against python-fullykiosk, the
library Home Assistant runs against real tablets.

Auth is modelled the way Fully actually fails it: a wrong password is a 200
with `{"status": "Error", "statustext": "Please login"}`, not a 401. A client
that only checks status codes would call that success, which is exactly the
kind of divergence a double exists to keep honest (see mock_frigate's history).
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from aiohttp import web

DEFAULT_PASSWORD = "fully-admin-pw"  # noqa: S105 - test fixture


@dataclass
class MockFullyState:
    """What the tablet believes about itself."""

    device_name: str = "Lenovo Tab M10"
    app_version: str = "1.57.2"
    battery_level: int = 76
    # A wall tablet is normally on its charger forever, which is why a low
    # battery only means anything alongside this.
    plugged: bool = True
    screen_on: bool = True
    brightness: int = 255  # Android units, 0-255
    start_url: str = ""
    current_page: str = ""
    screensaver_on: bool = False
    # Fully's own screensaver and Android's daydream, reported separately by
    # `getDeviceInfo` — the Living Room tablet had both true at once, which is
    # how the native saver was found sitting over our page.
    in_daydream: bool = False
    app_in_foreground: bool = True
    settings: dict[str, str] = field(default_factory=dict)
    restarts: int = 0


class MockFully:
    """A fake tablet on its own thread, same lifecycle shape as MockFrigate."""

    def __init__(self, *, password: str = DEFAULT_PASSWORD) -> None:
        self.password = password
        self.state = MockFullyState()

        # Observability: every (cmd, params) pair, in order. `params` excludes
        # the password so a test printing a failure cannot leak the fixture's
        # own shape into a habit.
        self.requests: list[tuple[str, dict[str, str]]] = []

        # Fault injection.
        self.respond_500 = False
        self.respond_html = False  # remote admin off: Fully serves HTML
        self.response_delay = 0.0
        # Setting keys the device refuses the way a real 1.61-beta refuses
        # `screensaverEnabled`: HTTP 200, JSON error, "Wrong/protected value
        # dismissed". A refusal is not an unreachable device, and a client that
        # aborts a whole pass on it is the bug this key exists to model.
        self.protected_settings: set[str] = set()
        # Report `getDeviceInfo` with 1.61-beta's field names: `version` for
        # `appVersionName`, `foreground` (a package-name string) for
        # `appInForeground`, and `currentPageUrl` with no `currentPage` beside
        # it. Verified against the galaxy tablet, whose health sat null forever
        # while the reader only knew the old spellings.
        self.report_161_fields = False

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._runner: web.AppRunner | None = None
        self._ready = threading.Event()
        self._port = 0

    # --- lifecycle ---------------------------------------------------------

    def start(self) -> MockFully:
        self._thread = threading.Thread(target=self._run, daemon=True, name="mock-fully")
        self._thread.start()
        if not self._ready.wait(timeout=10):
            raise RuntimeError("Mock Fully failed to start")
        return self

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._start_server())
        self._ready.set()
        self._loop.run_forever()

    async def _start_server(self) -> None:
        app = web.Application()
        app.add_routes([web.get("/", self._handle)])
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self._port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001

    def stop(self) -> None:
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._runner.cleanup(), self._loop).result(timeout=10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)
        self._loop.close()
        self._loop = None

    @property
    def host(self) -> str:
        """host:port, the way the admin form asks for it."""
        return f"127.0.0.1:{self._port}"

    @property
    def commands(self) -> list[str]:
        return [cmd for cmd, _ in self.requests]

    def reset_requests(self) -> None:
        self.requests.clear()

    # --- the one endpoint --------------------------------------------------

    async def _handle(self, request: web.Request) -> web.Response:
        if self.response_delay:
            await asyncio.sleep(self.response_delay)
        if self.respond_500:
            return web.Response(status=500, text="Internal error")

        cmd = request.query.get("cmd", "")
        params = {k: v for k, v in request.query.items() if k not in ("cmd", "password", "type")}
        self.requests.append((cmd, params))

        if self.respond_html:
            # Remote admin disabled / plain browser: an HTML page, status 200.
            return web.Response(text="<html><body>Fully Kiosk</body></html>",
                                content_type="text/html")

        if request.query.get("password") != self.password:
            # Fully's real behaviour: HTTP 200, JSON error, no 401.
            return web.json_response({"status": "Error", "statustext": "Please login"})

        state = self.state
        if cmd == "getDeviceInfo":
            return web.json_response(self.device_info())
        if cmd == "loadStartUrl":
            state.current_page = state.start_url
            return self._ok("Loading the start URL")
        if cmd == "loadUrl":
            state.current_page = params.get("url", "")
            return self._ok("Loading the URL")
        if cmd == "setBooleanSetting":
            # Real Fully refuses boolean keys through setStringSetting
            # ("Wrong/protected value dismissed") — verified live enabling
            # motion detection. Booleans have their own command.
            key = params.get("key", "")
            if key in self.protected_settings:
                return web.json_response(
                    {"status": "Error", "statustext": "Wrong/protected value dismissed"}
                )
            state.settings[key] = params.get("value", "") == "true"
            return self._ok(f"Saved and applied {key}")
        if cmd == "setStringSetting":
            key, value = params.get("key", ""), params.get("value", "")
            if key in self.protected_settings:
                return web.json_response(
                    {"status": "Error", "statustext": "Wrong/protected value dismissed"}
                )
            state.settings[key] = value
            if key == "startURL":
                state.start_url = value
            if key == "screenBrightness":
                # Brightness is a setting in Fully's API, not a command.
                try:
                    state.brightness = int(value)
                except ValueError:
                    return web.json_response(
                        {"status": "Error", "statustext": "Bad brightness value"}
                    )
            return self._ok(f"Setting {key}")
        if cmd == "screenOn":
            state.screen_on = True
            return self._ok("Screen on")
        if cmd == "screenOff":
            state.screen_on = False
            return self._ok("Screen off")
        if cmd == "startScreensaver":
            state.screensaver_on = True
            return self._ok("Screensaver started")
        if cmd == "stopScreensaver":
            state.screensaver_on = False
            state.in_daydream = False
            return self._ok("Screensaver stopped")
        if cmd == "restartApp":
            state.restarts += 1
            state.app_in_foreground = True
            return self._ok("Restarting")
        if cmd == "toForeground":
            state.app_in_foreground = True
            return self._ok("Moving to foreground")

        return web.json_response({"status": "Error", "statustext": f"Unknown command {cmd}"})

    def device_info(self) -> dict[str, Any]:
        """The `getDeviceInfo` payload — the subset of keys the driver reads."""
        state = self.state
        info = {
            "deviceName": state.device_name,
            "appVersionName": state.app_version,
            "batteryLevel": state.battery_level,
            "plugged": state.plugged,
            "screenOn": state.screen_on,
            "isScreenOn": state.screen_on,
            "screenBrightness": state.brightness,
            "startUrl": state.start_url,
            "currentPage": state.current_page,
            # Where the browser actually is, which is not the same claim as the
            # start URL setting — the Living Room tablet had a correct setting
            # and a browser parked on an old Home Assistant slideshow.
            "currentPageUrl": state.current_page,
            "appInForeground": state.app_in_foreground,
            "isInScreensaver": state.screensaver_on,
            "isInDaydream": state.in_daydream,
            "kioskMode": True,
            "ip4": "127.0.0.1",
        }
        if self.report_161_fields:
            # The renames, exactly as 1.61-beta made them: the old keys are
            # gone, not merely duplicated, because a reader that still passes
            # with both present is not being tested against the drift at all.
            for old in ("appVersionName", "appInForeground", "currentPage"):
                del info[old]
            info["version"] = state.app_version
            info["foreground"] = (
                "de.ozerov.fully" if state.app_in_foreground else "com.sec.android.app.launcher"
            )
        return info

    @staticmethod
    def _ok(text: str) -> web.Response:
        return web.json_response({"status": "OK", "statustext": text})


@contextmanager
def mock_fully(**kwargs: Any) -> Iterator[MockFully]:
    server = MockFully(**kwargs).start()
    try:
        yield server
    finally:
        server.stop()
