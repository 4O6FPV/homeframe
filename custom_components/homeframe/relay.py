"""Announce the Homeframe server on Home Assistant's network, on its behalf.

Homeframe announces itself as `_homeframe._tcp` (mDNS), and mDNS stays on the
network it is spoken on. When Home Assistant sits on another network than the
server (a VLAN for the wall screens, wired and Wi-Fi on separate subnets), a
new screen there cannot hear the server, but Home Assistant knows where it
is. So it says so, through Home Assistant's own shared Zeroconf instance:

    _homeframe._tcp   relay=1   url=<the server's address>   name=Homeframe

A new screen takes the `url` as a place to ask, exactly as it takes the
server's own announcement. It trusts nothing because of it: the screen is set
up only with its code and its setup key, which only the real server is told.
The service also carries the server's address and port as its own, so a
screen or app from before relaying existed finds the server there too.

Off when Homeframe says so (Settings, System, Raspberry Pi screens: "Help new
screens find Homeframe"; read with every poll), when Home Assistant's
`zeroconf` integration is not loaded, and for an address only Home Assistant
can use (this machine, or the Supervisor's own network). Removed on unload.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from typing import Any
from urllib.parse import urlsplit

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

SERVICE_TYPE = "_homeframe._tcp.local."
#: The Supervisor's network for add-ons: no screen can reach an address on it.
_SUPERVISOR = ipaddress.ip_network("172.30.32.0/23")
_URL = re.compile(
    r"^https?://(?=[A-Za-z0-9.\-]{1,150}(?:[:/]|$))[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?"
    r"(?::\d{1,5})?(?:/[A-Za-z0-9._~/\-]*)?$"
)


def relayed_url(value: object) -> str | None:
    """A relayed announcement's `url` as a server address, or None: http(s),
    a plain host, an optional port and path, nothing else (no credentials,
    query or fragment), and never this machine."""
    if not isinstance(value, str) or len(value) > 200 or not _URL.match(value):
        return None
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        return None
    if port == 0 or host == "localhost" or host.endswith(".localhost"):
        return None
    last = host.rsplit(".", 1)[-1]
    if last.isdigit() or last.startswith("0x"):
        # A number: an IPv4 address written in full, and one worth trying.
        if not usable(host):
            return None
    return value.rstrip("/")


def usable(address: str) -> bool:
    """An address a screen on the home network could reach."""
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return not (
        ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast
        or ip in _SUPERVISOR
    )


async def _resolve(hass: HomeAssistant, host: str) -> str | None:
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        pass
    try:
        found = await hass.loop.getaddrinfo(host, None, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except OSError:
        return None
    return str(found[0][4][0]) if found else None


async def announcement(hass: HomeAssistant, url: str) -> tuple[str, str, int] | None:
    """(the URL to announce, the server's address, its port) for the server
    Home Assistant reaches at `url`; None when a screen could not use it.

    A name without a dot (a container's) or a `.local` one (itself mDNS, which
    is what does not reach the listener) is announced by its address over
    http; any other name as it is.
    """
    clean = relayed_url(url.rstrip("/"))
    if clean is None:
        return None
    parts = urlsplit(clean)
    host = parts.hostname or ""
    address = await _resolve(hass, host)
    if address is None or not usable(address):
        return None
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if parts.scheme == "http" and ("." not in host or host.endswith(".local")):
        clean = f"http://{address}{f':{parts.port}' if parts.port else ''}{parts.path}"
    return clean, address, port


class Relay:
    """The one announcement a config entry makes, kept in step with `set`."""

    def __init__(self, hass: HomeAssistant, url: str, server_id: str) -> None:
        self._hass = hass
        self._url = url
        self._server_id = server_id
        self._info: Any = None
        self._zeroconf: Any = None
        self._wanted: bool | None = None

    @property
    def announcing(self) -> bool:
        return self._info is not None

    async def async_set(self, wanted: bool) -> None:
        """Announce (True) or stop (False). The same answer again does nothing."""
        if wanted == self._wanted:
            return
        self._wanted = wanted
        if wanted:
            await self._async_start()
        else:
            await self.async_stop()

    async def _async_start(self) -> None:
        if self._info is not None or "zeroconf" not in self._hass.config.components:
            return
        found = await announcement(self._hass, self._url)
        if found is None:
            _LOGGER.debug("Not announcing Homeframe: %s is not an address a screen could use", self._url)
            return
        url, address, port = found
        from homeassistant.components import zeroconf
        from zeroconf.asyncio import AsyncServiceInfo

        short = self._server_id[:8]
        info = AsyncServiceInfo(
            SERVICE_TYPE,
            f"Homeframe via Home Assistant {short}.{SERVICE_TYPE}",
            addresses=[socket.inet_aton(address)],
            port=port,
            properties={"relay": "1", "url": url, "name": "Homeframe", "path": "/healthz"},
            server=f"homeframe-{short}.local.",
        )
        try:
            self._zeroconf = await zeroconf.async_get_async_instance(self._hass)
            await self._zeroconf.async_register_service(info, allow_name_change=True)
        except Exception:  # noqa: BLE001 - a courtesy must never fail the entry
            _LOGGER.debug("Could not announce Homeframe at %s", url, exc_info=True)
            self._zeroconf = None
            return
        self._info = info
        _LOGGER.debug("Announcing Homeframe at %s for screens on this network", url)

    async def async_stop(self) -> None:
        info, aiozc = self._info, self._zeroconf
        self._info = self._zeroconf = None
        if info is None or aiozc is None:
            return
        try:
            await aiozc.async_unregister_service(info)
        except Exception:  # noqa: BLE001 - Home Assistant may be stopping its own instance
            _LOGGER.debug("Could not withdraw the Homeframe announcement", exc_info=True)
