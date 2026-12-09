"""Announce the server on this screen's network, on the server's behalf.

mDNS stays on the network it is spoken on. A house with two networks behind
one router (wired and Wi-Fi on separate subnets, a VLAN for the wall screens)
has a server that announces itself where no new screen can hear it. But a
screen that is already adopted sits on such a network and knows where the
server is, so it says so there: `_homeframe._tcp`, like the server's own
announcement, with

    relay=1            this is not the server; do not use my address or port
    url=http://…       where the server is, as this screen reaches it
    name=Homeframe     what to call it

A new screen that hears it (discovery.parse_records) takes the URL as a
candidate, exactly as it takes the server's own announcement: it still has to
answer /healthz, and the setup key (setup.py) or the discovery secret
(discovery.py) still decides whether it is trusted. A relayed announcement
adds no trust and skips no check; anybody on the network could always
announce anything.

Rules kept here:

- only a server this screen is adopted by and has just talked to is relayed
  (`ScreenAgent` asks for it after a token-authenticated reply, and stops
  asking when the server stops answering or the pairing is revoked);
- never a relay of a relay: what is announced is this screen's own server
  address, never something it heard announced;
- never this machine's own address (a server on the same box is announced by
  the server itself);
- cheap: one `avahi-publish` child holds the registration for as long as
  nothing changes (avahi answers the queries). It is started again only when
  the address changes, or when it has died, and then at most once a minute.

No `avahi-publish` on this screen (avahi-utils is not installed): no relay,
said once.
"""

from __future__ import annotations

import contextlib
import shutil
import socket
import subprocess  # nosec B404 - fixed argv, no shell
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from hadash_agent.discovery import (
    SERVICE_TYPE,
    announced_url,
    resolve_ipv4,
    usable_address,
)
from hadash_agent.logging import get_logger

log = get_logger(__name__)

#: A child that died is not started again sooner than this.
RESTART_AFTER_S = 60
#: Reports the server may miss before the announcement is taken down: one
#: blip (a server restarting for an update) is not worth a goodbye and a
#: new announcement.
LOST_AFTER = 3


def relay_url(url: str | None, resolve: Callable[[str], str | None] = resolve_ipv4) -> str | None:
    """The address to announce for a server this screen reaches at `url`, or
    None when there is nothing useful to say.

    A `.local` name is itself mDNS, which is exactly what does not reach the
    listener, so over http it is announced by its address. Any other name is
    DNS's and is announced as it is (https needs the name anyway).
    """
    if not url:
        return None
    clean = announced_url(url.rstrip("/"))
    if clean is None:
        return None
    parts = urlsplit(clean)
    host = parts.hostname or ""
    if host.endswith(".local") and parts.scheme == "http":
        address = resolve(host)
        if not address or not usable_address(address):
            return None
        port = f":{parts.port}" if parts.port else ""
        return f"http://{address}{port}{parts.path}"
    address = resolve(host)
    if address and not usable_address(address):
        return None  # a name for this machine itself
    return clean


def command(url: str, host: str) -> list[str]:
    """`avahi-publish` for a relayed announcement of the server at `url`."""
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    label = "".join(ch for ch in host if ch.isalnum() or ch in "-_")[:40] or "screen"
    return [
        "avahi-publish", "--service", f"Homeframe via {label}", SERVICE_TYPE, str(port),
        "relay=1", f"url={url}", "name=Homeframe", "path=/healthz",
    ]


class Relay:
    """The one announcement this screen makes, kept in step with `want`."""

    def __init__(
        self,
        *,
        spawn: Callable[..., Any] = subprocess.Popen,
        which: Callable[[str], str | None] = shutil.which,
        hostname: Callable[[], str] = socket.gethostname,
        resolve: Callable[[str], str | None] = resolve_ipv4,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._spawn = spawn
        self._which = which
        self._hostname = hostname
        self._resolve = resolve
        self._monotonic = monotonic
        self._child: Any = None
        self._url: str | None = None  # what the child announces
        self._asked: str | None = None  # the server URL last asked for, as given
        self._answer: str | None = None  # relay_url of it (resolved once per URL)
        self._started = float("-inf")
        self._said_missing = False

    @property
    def announcing(self) -> str | None:
        """The URL announced now, or None."""
        return self._url if self._child is not None and self._child.poll() is None else None

    def want(self, server_url: str | None) -> None:
        """Announce the server at `server_url`; None: announce nothing. Called
        every tick: nothing happens unless the answer changed or the child died."""
        if server_url != self._asked:
            self._asked = server_url
            self._answer = relay_url(server_url, self._resolve)
        url = self._answer
        if url is None:
            self.stop()
            return
        if self._child is not None and self._child.poll() is None and url == self._url:
            return
        if self._child is not None and url != self._url:
            self.stop()
        elif self._monotonic() - self._started < RESTART_AFTER_S:
            return  # it died a moment ago: not again yet
        self._start(url)

    def _start(self, url: str) -> None:
        if not self._which("avahi-publish"):
            if not self._said_missing:
                self._said_missing = True
                log.info("relay_unavailable", hint="avahi-utils is not installed on this screen")
            return
        self._reap()
        self._started = self._monotonic()
        try:
            self._child = self._spawn(  # nosec B603 - fixed argv, validated URL
                command(url, self._hostname().split(".")[0]),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            self._child = None
            log.warning("relay_failed", error=str(exc))
            return
        self._url = url
        log.info("relay_started", url=url)

    def _reap(self) -> None:
        child, self._child = self._child, None
        if child is None:
            return
        with contextlib.suppress(Exception):
            if child.poll() is None:
                child.terminate()  # avahi-publish says goodbye for the record on SIGTERM
            child.wait(timeout=3)
            return
        with contextlib.suppress(Exception):
            child.kill()
            child.wait(timeout=2)

    def stop(self) -> None:
        if self._child is not None:
            log.info("relay_stopped", url=self._url)
        self._reap()
        self._url = None
        self._started = float("-inf")
