"""Fully Kiosk Browser REST client — one tablet's admin surface.

Fully's admin API is a single GET endpoint: `http://<device>:2323/?cmd=<command>
&password=<pw>`, with `type=json` selecting JSON over an HTML page. That means
**the password rides in every URL**, which shapes this whole file:

- The password is taken at construction and appears nowhere else — not in
  `repr`, not in raised errors, not in log lines.
- httpx exceptions are never interpolated into anything. Their text can embed
  the request URL (and therefore the password), so failures are reported as the
  exception *class* plus the host, and the original is deliberately dropped
  from the chain (`from None`) so a stack-trace renderer cannot resurrect it.

Command names follow Fully's documented REST API, cross-checked against
python-fullykiosk — the library Home Assistant's integration runs against real
tablets — because the two sources disagree in places and the library is the one
with field evidence (brightness is the `screenBrightness` *setting*, not a
command; the screensaver commands are `startScreensaver`/`stopScreensaver`).
They are pinned by fixture tests against a fake device
(tests/doubles/mock_fully.py); the fake encodes the same names, so a rename
here fails a test rather than silently talking past a tablet.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from homeframe.core.logging import get_logger

log = get_logger(__name__)

DEFAULT_PORT = 2323
DEFAULT_TIMEOUT = 5.0

# Fully's brightness is Android's: 0–255. The rest of this system speaks
# percent; the bridge converts at the boundary.
MAX_BRIGHTNESS = 255

# Fully's own Android package, which is what 1.61's `foreground` field holds
# when Fully is the app on screen. A prefix rather than an equality, because
# the paid build ships as `de.ozerov.fully.plus`.
FULLY_PACKAGE = "de.ozerov.fully"


class FullyError(Exception):
    """The device could not be reached, or refused the command.

    The message never contains the admin password or a full request URL.
    """


#: A host name, an IPv4 address or an IPv6 one (with its %zone): nothing else.
_HOST = re.compile(r"[A-Za-z0-9.\-:%_]{1,253}")
NOT_AN_ADDRESS = "Not a tablet address: give a host name or IP, and a port if not 2323"


def normalize_host(host: str) -> str:
    """`192.0.2.40` → `http://192.0.2.40:2323`; explicit ports win.

    Where a tablet's admin API is, and nothing else: http or https, a host and a
    port. A path, a query, a user name or another scheme is refused
    (`FullyError`), so the address an admin types can only ever name a device to
    talk to, never a URL on it (every request is the base plus `/?cmd=`).
    """
    raw = host.strip().rstrip("/")
    if "://" not in raw:
        raw = f"http://{raw}"
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        raise FullyError(NOT_AN_ADDRESS) from None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or "@" in parts.netloc
        or not _HOST.fullmatch(parts.hostname)
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise FullyError(NOT_AN_ADDRESS)
    name = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme}://{name}:{DEFAULT_PORT if port is None else port}"


class FullyClient:
    def __init__(self, host: str, password: str, *, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._base = normalize_host(host)
        self._password = password
        self._timeout = timeout

    def __repr__(self) -> str:  # never the password
        return f"FullyClient({self._base})"

    # --- plumbing -----------------------------------------------------------

    async def _cmd(self, cmd: str, **params: Any) -> dict[str, Any]:
        query = {"cmd": cmd, "type": "json", "password": self._password, **params}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False) as client:
                response = await client.get(self._base + "/", params=query)
        except httpx.HTTPError as exc:
            # The class name, not str(exc): httpx error text can include the
            # request URL, and the URL carries the password.
            raise FullyError(
                f"Could not reach Fully at {self._base}: {type(exc).__name__}"
            ) from None

        if response.status_code != 200:
            raise FullyError(f"Fully at {self._base} returned HTTP {response.status_code}")

        try:
            payload = response.json()
        except ValueError:
            # A non-JSON 200 is Fully's HTML login page: the remote admin is
            # off or the password is wrong. Say which device, not what it sent.
            raise FullyError(
                f"Fully at {self._base} did not answer with JSON — remote admin "
                "may be disabled, or the password is wrong"
            ) from None

        if isinstance(payload, dict) and str(payload.get("status", "")).lower() == "error":
            text = str(payload.get("statustext") or "unknown error")[:200]
            raise FullyError(f"Fully at {self._base} refused the command: {text}")
        return payload if isinstance(payload, dict) else {"response": payload}

    # --- the pinned command set --------------------------------------------

    async def screenshot(self) -> bytes:
        """What the tablet's glass shows (Fully's `getScreenshot`, PNG).

        Needs "Enable Screenshot" in Fully's remote admin settings; without it
        Fully answers with its JSON refusal, said as such.
        """
        query = {"cmd": "getScreenshot", "password": self._password}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False) as client:
                response = await client.get(self._base + "/", params=query)
        except httpx.HTTPError as exc:
            raise FullyError(
                f"Could not reach Fully at {self._base}: {type(exc).__name__}"
            ) from None
        kind = response.headers.get("content-type", "")
        if response.status_code != 200 or not kind.startswith("image/"):
            raise FullyError(
                f"Fully at {self._base} did not return a screenshot — enable "
                "screenshots in its remote admin settings"
            )
        return response.content

    async def device_info(self) -> dict[str, Any]:
        return await self._cmd("getDeviceInfo")

    async def load_start_url(self) -> None:
        await self._cmd("loadStartUrl")

    async def load_url(self, url: str) -> None:
        await self._cmd("loadUrl", url=url)

    async def set_string_setting(self, key: str, value: str) -> None:
        await self._cmd("setStringSetting", key=key, value=value)

    async def set_boolean_setting(self, key: str, value: bool) -> None:
        """Fully refuses boolean keys through setStringSetting ("Wrong/
        protected value dismissed") — learned live enabling motion detection
        on the first real tablet. Booleans have their own command."""
        await self._cmd("setBooleanSetting", key=key, value="true" if value else "false")

    async def set_start_url(self, url: str) -> None:
        """Write the *setting*, so the URL survives an app restart.

        `loadUrl` alone is the `~/.xinitrc` mistake in Android form: the page
        changes now and reverts on reboot. See ENDPOINT-CONTRACT.md.
        """
        await self.set_string_setting("startURL", url)

    async def screen_on(self) -> None:
        await self._cmd("screenOn")

    async def screen_off(self) -> None:
        await self._cmd("screenOff")

    async def set_screen_brightness(self, value: int) -> None:
        """Fully/Android units, 0–255. Percent conversion is the bridge's job.

        Brightness is a *setting* in Fully's API (`setStringSetting` with the
        `screenBrightness` key), not a standalone command — the shape
        python-fullykiosk uses against real devices.
        """
        await self.set_string_setting(
            "screenBrightness", str(max(0, min(MAX_BRIGHTNESS, int(value))))
        )

    async def screensaver_start(self) -> None:
        await self._cmd("startScreensaver")

    async def screensaver_stop(self) -> None:
        await self._cmd("stopScreensaver")

    async def restart_app(self) -> None:
        await self._cmd("restartApp")

    async def to_foreground(self) -> None:
        await self._cmd("toForeground")

    # --- admin "test connection" -------------------------------------------

    async def test(self) -> dict[str, Any]:
        """Never raises, always a message — same contract as Frigate's."""
        try:
            info = await self.device_info()
        except FullyError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 — a test button must not 500
            return {"ok": False, "error": f"Unexpected failure: {type(exc).__name__}"}
        return {
            "ok": True,
            "device_name": info.get("deviceName"),
            "app_version": app_version(info),
            "battery_level": battery_level(info),
            "screen_on": screen_is_on(info),
            "start_url": info.get("startUrl"),
        }


# --- reading a getDeviceInfo payload ---------------------------------------
#
# Pure functions over the dict, public because the bridge records the same
# facts as panel health and reading them twice — once here, once there — is how
# the two came to disagree about what "screen on" meant. Every one of them
# returns `None` for "the device did not say", which is a third answer and not
# a quiet `False`.


def screen_is_on(info: dict[str, Any]) -> bool | None:
    """Fully has said both `screenOn` and `isScreenOn` across versions."""
    for key in ("screenOn", "isScreenOn"):
        if key in info:
            return bool(info[key])
    return None


def app_version(info: dict[str, Any]) -> str | None:
    """Fully's version string, under either of its names.

    1.57 says `appVersionName`; 1.61-beta renamed it to `version`. Reading only
    the old spelling left `app_version` null forever on the galaxy tablet, which
    read in the admin as a device that had never identified itself.
    """
    for key in ("appVersionName", "version"):
        value = info.get(key)
        if value:
            return str(value)
    return None


def app_in_foreground(info: dict[str, Any]) -> bool | None:
    """Whether Fully itself holds the screen — `None` for a device that did not say.

    1.57 answers `appInForeground`, a boolean. 1.61-beta dropped it for
    `foreground`, a package-name string: Fully's own package when it is in
    front, whatever app took the screen otherwise. Reading only the boolean
    left the answer unknown forever on 1.61, and an unknown can never trip the
    to-foreground nudge — so a tablet parked in another app stayed there.
    """
    if "appInForeground" in info:
        return bool(info["appInForeground"])
    foreground = info.get("foreground")
    if isinstance(foreground, str) and foreground.strip():
        return foreground.strip().startswith(FULLY_PACKAGE)
    return None


def battery_level(info: dict[str, Any]) -> int | None:
    """Percent, or `None` from a device that did not say."""
    try:
        return max(0, min(100, int(info["batteryLevel"])))
    except (KeyError, TypeError, ValueError):
        return None


def is_plugged_in(info: dict[str, Any]) -> bool | None:
    """Whether the tablet is on its charger.

    Read because a wall tablet is normally powered forever: a battery at 9% is
    not a low battery, it is a charger somebody unplugged, and that distinction
    is the difference between a warning that means something and one that fires
    every night. Both spellings, for the same reason as `screen_is_on`.
    """
    for key in ("plugged", "isPlugged"):
        if key in info:
            return bool(info[key])
    return None


def page_matches(info: dict[str, Any], expected_url: str | None) -> bool | None:
    """Whether what is on the glass is our panel — `None` when unknowable.

    Three things have to be true at once for this to be honest, and the first
    real tablet taught all three:

    - **An empty `currentPage` is not a wrong page.** A real 1.57 tablet
      returned `""` while its `startUrl` was correct and the panel was on the
      screen. Calling that "wrong page" is precisely the bug this rung exists to
      avoid — a working wall reported as broken.
    - **Fully in the background is a wrong page, whatever it holds.** If its own
      app is not in front, the page behind it is not what anybody is looking at.
    - **The token is not part of the identity.** Both URLs carry one, and a
      rotated token would otherwise read as the tablet showing a different page
      the instant it was rotated. Scheme, host and path are compared; query and
      fragment are not.
    - **A panel face on our own server is our page, whatever its path.** The
      Living Room tablet taught this one by wearing "Wrong page" permanently
      while showing exactly the right board: its start URL is `/panel?token=…`,
      which the server itself resolves to `/dashboards/livingroom` — and the
      context engine moves panels between boards on purpose. Comparing paths
      called every resolved panel wrong forever. So a same-origin page counts
      when it is a face a panel can legitimately wear (`/panel`,
      `/dashboards/*`); `/login`, a 404, or another server is still wrong —
      a tablet whose token was revoked lands on `/login`, and that IS broken.
    """
    if app_in_foreground(info) is False:
        return False
    if not expected_url:
        return None
    # `currentPageUrl` first: 1.61-beta stopped sending `currentPage`, and a
    # reader that only knew the old name called every healthy 1.61 page
    # unknowable forever.
    current = info.get("currentPageUrl") or info.get("currentPage")
    if not isinstance(current, str) or not current.strip():
        return None
    if _page_identity(current) == _page_identity(expected_url):
        return True
    return _same_page_origin(current, expected_url) and _is_panel_face(current)


def _page_identity(url: str) -> str:
    """Scheme, host and path — never the query, which carries the token."""
    return url.strip().split("#", 1)[0].split("?", 1)[0].rstrip("/")


def _same_page_origin(current: str, expected: str) -> bool:
    left, right = urlsplit(current.strip()), urlsplit(expected.strip())
    return (left.scheme, left.netloc) == (right.scheme, right.netloc)


def _is_panel_face(url: str) -> bool:
    """The paths a panel can legitimately be on within our own server."""
    path = urlsplit(url.strip()).path.rstrip("/")
    return path == "/panel" or path.startswith("/dashboards/")


def percent_to_fully(percent: int) -> int:
    """1–100% → 0–255, never rounding a nonzero percent down to fully-dark."""
    percent = max(1, min(100, int(percent)))
    return max(1, round(percent * MAX_BRIGHTNESS / 100))


def fully_to_percent(value: Any) -> int | None:
    """0–255 → 1–100%, `None` for a device that did not say."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return max(1, min(100, round(number * 100 / MAX_BRIGHTNESS)))
