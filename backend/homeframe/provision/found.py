"""Found on your network: what announced itself and what answered a knock, as one list.

Two ways of looking, run side by side and merged by address:

  - listening (scan.py): one mDNS question; it hears devices on the server's
    own network only — or, for a server on a Docker bridge, the host's network
    through the announce service's shared socket;
  - knocking (sweep.py): a TCP connect to a few telling ports across the
    server's networks, the screens' networks and the admin's extra ones
    (Setup → Network). Plain unicast, so it works from a bridged container
    and across routed networks, where announcements never arrive.

A device found both ways is one row; `found_by` says how it was found. One
look at a time (a second asker waits for the first's answer), kept for a
minute, and "Scan again" (`fresh`) is limited to a few a minute.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.provision import scan as listening
from homeframe.provision import sweep as knocking
from homeframe.provision.scan import Device, classify, order

log = get_logger(__name__)

KEEP_SECONDS = 60.0
FRESH_PER_MINUTE = 4


@dataclass
class Found:
    devices: list[Device]
    #: The networks knocked on, as "192.0.2.0/24".
    subnets: list[str]
    network_mode: str
    at: float
    #: The server's own networks among them (it can hear those announce).
    own: list[str] = field(default_factory=list)


class TooSoon(Exception):
    """'Scan again' pressed more often than the limit allows."""


def merge(heard: list[Device], knocked: list[Device]) -> list[Device]:
    """One row per address: what it announced, plus whatever a knock added."""
    rows: dict[str, Device] = {device.address: device for device in heard}
    for device in knocked:
        have = rows.get(device.address)
        if have is None:
            rows[device.address] = device
            continue
        have.services += [service for service in device.services if service not in have.services]
        have.name = have.name or device.name
        have.model = have.model or device.model
        # Wireless debugging's announced port is the one the guides want.
        have.adb = have.adb or device.adb
        have.ident = have.ident or device.ident
        have.found_by = sorted({*have.found_by, *device.found_by})
        classify(have)
    return sorted(rows.values(), key=order)


def _host_networks() -> list[str]:
    from homeframe.announce import lan_networks

    return lan_networks()


class FoundOnNetwork:
    def __init__(
        self,
        *,
        keep_seconds: float = KEEP_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        listen: Callable[[], list[Device]] | None = None,
        knock: Callable[..., list[Device]] | None = None,
        host_networks: Callable[[], list[str]] | None = None,
        shared_socket: Callable[[], str | None] | None = None,
        network_mode: Callable[[], str] | None = None,
    ) -> None:
        self._keep = keep_seconds
        self._clock = clock
        # Looked up when called, so a test can stand in for any of them.
        self._listen = listen or (lambda: listening.scan())
        self._knock = knock or (lambda addresses, **kw: knocking.sweep(addresses, **kw))
        self._host_networks = host_networks or _host_networks
        self._shared = shared_socket or (lambda: listening.scan_socket())
        self._mode = network_mode or (lambda: listening.network_mode())
        self._lock = threading.Lock()
        self._last: Found | None = None
        self._fresh = RateLimiter(FRESH_PER_MINUTE, 60)

    def look(
        self, *, known: Iterable[str], extra: Iterable[knocking.Network] = (), fresh: bool = False
    ) -> Found:
        """The list: kept from a minute ago, or looked for now. Blocks; never raises
        except TooSoon."""
        if fresh and not self._fresh.check("fresh"):
            raise TooSoon
        asked = self._clock()
        with self._lock:
            last = self._last
            # Somebody else's look that finished while this one waited is fresh enough.
            if last is not None and (
                last.at > asked or (not fresh and asked - last.at < self._keep)
            ):
                return last
            self._last = self._run(list(known), list(extra))
            return self._last

    def _run(self, known: list[str], extra: list[knocking.Network]) -> Found:
        started = self._clock()
        shared = self._shared()
        heard: list[Device] = []
        host_nets: list[str] = []

        def listen() -> None:
            nonlocal heard, host_nets
            try:
                if shared:
                    heard, host_nets = listening.ask_scanner(shared)
                else:
                    heard = self._listen()
            except Exception as exc:  # noqa: BLE001 - the knock still answers
                log.warning("screen_scan_listen_failed", error=type(exc).__name__)

        listener = threading.Thread(target=listen, name="found-listen", daemon=True)
        listener.start()
        if shared:
            # The host's own networks come back with what it heard.
            listener.join()
            mode = "host"
        else:
            mode = self._mode()
            if mode != "bridge":
                try:
                    host_nets = self._host_networks()
                except Exception:  # noqa: BLE001 - the screens' networks still get knocked on
                    host_nets = []
        own = knocking.own_networks(host_nets)
        networks = knocking.plan(own, known, extra)
        mine = [net.split("/")[0] for net in host_nets]
        addresses = knocking.hosts(networks, skip=mine)
        knocked = self._knock(addresses, keep=known) if addresses else []
        listener.join()
        devices = merge(heard, knocked)
        log.info(
            "screen_scan",
            heard=len(heard),
            knocked=len(knocked),
            found=len(devices),
            networks=len(networks),
            addresses=len(addresses),
            seconds=round(self._clock() - started, 1),
        )
        log.debug("screen_scan_networks", networks=[str(net) for net in networks])
        return Found(
            devices=devices,
            subnets=[str(net) for net in networks],
            network_mode=mode,
            at=self._clock(),
            own=[str(net) for net in own],
        )


def _listed(subnets: list[str]) -> str:
    if len(subnets) <= 1:
        return "".join(subnets)
    return ", ".join(subnets[:-1]) + " and " + subnets[-1]


def note(found: Found) -> str:
    """The sentence above the list: what could be heard, and where it looked directly."""
    scanned = _listed(found.subnets)
    if found.network_mode == "bridge":
        if scanned:
            return (
                "This server runs in a container on Docker's own network, so it cannot hear "
                f"devices announce themselves; it looked for them directly on {scanned}. "
                "Screens on another network: add it under Settings → Network & sign-in."
            )
        return (
            "This server runs in a container on Docker's own network, so it cannot hear "
            "devices announce themselves. Add the screens' network under Settings → "
            "Network & sign-in to look there directly, run it with the host's network "
            "(network_mode: host, as the standard docker-compose.yml and the Home Assistant "
            "add-on do) — or add a screen by its code or its address."
        )
    others = [net for net in found.subnets if net not in found.own]
    if others:
        return (
            f"Announcements don't cross networks, so this server also looked directly on {scanned}."
        )
    if scanned:
        return f"Looked directly on {scanned} as well as listening for announcements."
    if found.network_mode == "unknown":
        return (
            "This server could not tell whether it can hear the network. If nothing shows, "
            "add a screen by its code or its address."
        )
    return ""
