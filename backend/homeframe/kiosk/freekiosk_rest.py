"""FreeKiosk through its REST API, for households without an MQTT broker (#72).

FreeKiosk (github.com/RushB-fr/freekiosk) serves a small HTTP API on the tablet
when Settings -> Advanced -> Enable REST API is on (docs/rest-api.md in its
repository: port 8080 by default, an optional API key sent as `X-Api-Key`,
every answer `{"success": bool, "data": ...}`). These are the endpoints used,
each as that document lists it:

- `GET /api/status`: battery, screen (`on`, `brightness`), `webview.currentUrl`,
  `device.version`, in one call. This is the poll.
- `POST /api/mode {"mode": "webview", "url": ...}`: shows a page and keeps it
  across an app restart (the same call the MQTT path's `set/mode` makes).
- `POST /api/url {"url": ...}`: opens a page for now.
- `POST /api/screen/on`, `POST /api/screen/off`, `POST /api/brightness
  {"value": 0..100}`, `POST /api/reload`.

Errors it documents: 401 (wrong or missing key), 403 (control commands
disabled), 404 (unknown endpoint). The API key and the page address (which
carries the screen's token) are never put in a log line or an error.

There is no discovery (#148). FreeKiosk announces nothing on the network:
its repository (read at 3c39e7b, version 2.1.1, 2026-12-11) has no mDNS,
NSD, zeroconf or SSDP code and its docs name none; what it calls discovery is
Home Assistant's MQTT discovery, which the MQTT path here already reads
(kiosk/mqtt.py). Its REST port is 8080, which half the house answers on, and
`GET /api/health` needs the key when one is set, so the network sweep has
nothing documented to tell a FreeKiosk by. The address and key are typed, and
the test says which of the two is wrong.

An adopted screen of this kind has the reference `rest:<host>:<port>`; its
address and key are kept in the encrypted store (`kiosk.<id>.remote`).

The address may be an IPv4 or IPv6 address (bare or in brackets; kept in its
short form, so one tablet typed two ways is one reference) or a host name:
lower-cased, a trailing dot dropped, letters outside ASCII turned into their
`xn--` form, underscores allowed (home routers hand out such names). An IPv6
zone (`fe80::1%wlan0`) is refused: the HTTP client cannot use one.
"""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from homeframe.kiosk.adapter import (
    KioskAdapter,
    KioskError,
    KioskStatus,
    clamp_percent,
)
from homeframe.kiosk.apps import APPS

DEFAULT_PORT = 8080
TIMEOUT_SECONDS = 5.0
REF_PREFIX = "rest:"
_LABEL = r"[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?"
_HOST = re.compile(rf"^{_LABEL}(\.{_LABEL})*$")
MAX_HOST = 253

#: Tests put a fake tablet here (httpx.MockTransport). Never set in production.
transport: httpx.AsyncBaseTransport | None = None

BAD_ADDRESS = (
    "That is not an address Homeframe can use. Give the tablet's address, "
    "like 192.168.0.40 or http://192.168.0.40:8080."
)


def _clean_host(host: str) -> str | None:
    """The host as it goes in a URL and a reference, or None when unusable."""
    if ":" in host:
        if "%" in host:
            return None
        try:
            return f"[{ipaddress.IPv6Address(host).compressed}]"
        except ValueError:
            return None
    if host.endswith("."):
        host = host[:-1]
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if not host or len(host) > MAX_HOST or not _HOST.match(host):
        return None
    return host


def is_rest_ref(ref: str | None) -> bool:
    return bool(ref) and ref.startswith(REF_PREFIX)  # type: ignore[union-attr]


def parse_address(text: str | None) -> tuple[str, str] | None:
    """(base URL, reference) for what the admin typed, or None when unusable."""
    text = (text or "").strip()
    if not text or len(text) > 256:
        return None
    try:
        # An IPv6 address typed bare, with no brackets and so no port.
        ipaddress.IPv6Address(text)
        text = f"[{text}]"
    except ValueError:
        pass
    try:
        parts = urlsplit(text if "://" in text else f"http://{text}")
        host, port = parts.hostname, parts.port or DEFAULT_PORT
    except ValueError:
        return None
    host = _clean_host(host) if host else None
    if parts.scheme not in ("http", "https") or host is None:
        return None
    base = f"{parts.scheme}://{host}:{port}"
    return base, f"{REF_PREFIX}{host}:{port}"


def remote_record(base: str, key: str) -> str:
    return json.dumps({"url": base, "key": key})


def read_remote(raw: str | None) -> dict[str, str] | None:
    try:
        data = json.loads(raw or "")
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("url"), str):
        return None
    key = data.get("key")
    return {"url": data["url"], "key": key if isinstance(key, str) else ""}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False, transport=transport)


class FreeKioskRestAdapter(KioskAdapter):
    def __init__(self, remote: dict[str, str]) -> None:
        super().__init__(APPS["freekiosk"])
        self._base = remote["url"].rstrip("/")
        self._key = remote.get("key") or ""

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """The `data` of a successful answer. Raises KioskError in the admin's words."""
        headers = {"X-Api-Key": self._key} if self._key else {}
        try:
            async with _client() as client:
                response = await client.request(
                    method, f"{self._base}{path}", json=body, headers=headers
                )
        except httpx.TimeoutException:
            raise KioskError(
                f"FreeKiosk did not answer in time at {self._base}. Check that the tablet "
                "is awake and on the same network."
            ) from None
        except httpx.HTTPError:
            raise KioskError(
                f"FreeKiosk's REST API did not answer at {self._base}. Check the address, "
                "and that Enable REST API is on in FreeKiosk (Settings -> Advanced)."
            ) from None
        code = response.status_code
        if code == 401 and not self._key:
            # It has a key and none was typed: not the same as a wrong one.
            raise KioskError(
                "This FreeKiosk asks for an API key. Find it in FreeKiosk (Settings -> "
                "Advanced -> REST API) and type it here."
            )
        if code == 401:
            raise KioskError(
                "FreeKiosk refused the API key. Check it in FreeKiosk (Settings -> Advanced -> "
                "REST API) and give it again."
            )
        if code == 403:
            raise KioskError(
                "FreeKiosk's REST API refuses control commands. Allow them in its REST API "
                "settings."
            )
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict) or "success" not in payload:
            raise KioskError(
                f"That is not FreeKiosk's REST API at {self._base} (it answered {code})."
            )
        if code >= 400 or payload.get("success") is not True:
            raise KioskError(f"FreeKiosk could not do that (it answered {code}).")
        return payload.get("data")

    async def status(self) -> KioskStatus:
        try:
            data = await self._call("GET", "/api/status")
        except KioskError as exc:
            return KioskStatus(online=False, reason=str(exc))
        data = data if isinstance(data, dict) else {}

        def section(name: str) -> dict[str, Any]:
            value = data.get(name)
            return value if isinstance(value, dict) else {}

        battery, screen, webview, device = (
            section(n) for n in ("battery", "screen", "webview", "device")
        )

        def flag(value: Any) -> bool | None:
            return value if isinstance(value, bool) else None

        def text(value: Any, limit: int) -> str | None:
            return value.strip()[:limit] if isinstance(value, str) and value.strip() else None

        return KioskStatus(
            online=True,
            app_version=text(device.get("version"), 64),
            battery_level=clamp_percent(battery.get("level")),
            charging=flag(battery.get("charging")),
            screen_on=flag(screen.get("on")),
            brightness=clamp_percent(screen.get("brightness")),
            current_url=text(webview.get("currentUrl"), 2048),
            device_name=text(device.get("deviceName"), 64),
        )

    async def set_url(self, url: str, *, durable: bool = True) -> None:
        if durable:
            await self._call("POST", "/api/mode", {"mode": "webview", "url": url})
        else:
            await self._call("POST", "/api/url", {"url": url})

    async def screen(self, on: bool) -> None:
        await self._call("POST", "/api/screen/on" if on else "/api/screen/off")

    async def brightness(self, percent: int) -> None:
        await self._call("POST", "/api/brightness", {"value": max(0, min(100, int(percent)))})

    async def reload(self) -> None:
        await self._call("POST", "/api/reload")
