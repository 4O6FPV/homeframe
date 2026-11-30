"""Announce this server on the home network, so screens find it after a move.

Pi agents look for `_homeframe._tcp` (and, before this project was renamed,
`_hadash._tcp` — both are announced, so agents and TVs installed then keep
finding it) when the address they were given stops
answering (agent discovery.py) and adopt a candidate only once it proves it is
this server; nobody should have to give the server a fixed IP or know what one
is. A bridge-networked container cannot multicast to the LAN, so this runs as
its own small service on the host's network (`network_mode: host` in compose)
and announces whatever addresses the host has now — checked every minute, so a
new lease is announced without a restart.

    python -m homeframe.announce

HOMEFRAME_ANNOUNCE_PORT / HOMEFRAME_ANNOUNCE_TV_PORT are the ports as the LAN sees
them (the compose mappings), 8080 and 8520 unless said otherwise.
"""

from __future__ import annotations

import ipaddress
import signal
import socket
import threading

import ifaddr
from zeroconf import IPVersion, ServiceInfo, Zeroconf

from homeframe.core.env import getenv
from homeframe.core.logging import configure_logging, get_logger
from homeframe.core.settings import get_settings

log = get_logger(__name__)

SERVICE = "_homeframe._tcp.local."
# The name the project had: every Pi agent and TV installed before the rename
# browses for this one, so it is announced alongside for as long as they exist.
LEGACY_SERVICE = "_hadash._tcp.local."
SERVICES = (SERVICE, LEGACY_SERVICE)
CHECK_SECONDS = 60
# Interfaces that are containers and bridges, never how a screen reaches us.
# `hassio`: Home Assistant OS's own bridge for its add-ons (172.30.32.0/23).
VIRTUAL = ("docker", "br-", "veth", "virbr", "lo", "tailscale", "zt", "wg", "hassio")


def lan_addresses() -> list[str]:
    """The host's private IPv4 addresses on real interfaces, sorted."""
    return sorted({network.split("/")[0] for network in lan_networks()})


def lan_networks() -> list[str]:
    """The same, each with its prefix ("ip/prefix"): the networks the host is on."""
    found = set()
    for adapter in ifaddr.get_adapters():
        if adapter.nice_name.startswith(VIRTUAL):
            continue
        for ip in adapter.ips:
            if not isinstance(ip.ip, str):
                continue
            address = ipaddress.ip_address(ip.ip)
            if address.is_private and not address.is_loopback and not address.is_link_local:
                found.add(f"{ip.ip}/{getattr(ip, 'network_prefix', 32)}")
    return sorted(found)


def service_info(
    addresses: list[str], port: int, tv_port: int, service: str = SERVICE
) -> ServiceInfo:
    host = socket.gethostname().split(".")[0]
    return ServiceInfo(
        service,
        f"Homeframe on {host}.{service}",
        addresses=[socket.inet_aton(a) for a in addresses],
        port=port,
        properties={"path": "/healthz", "tv_port": str(tv_port)},
        server=f"{host}.local.",
    )


def run(stop: threading.Event) -> None:
    port = int(getenv("ANNOUNCE_PORT", "8080"))
    tv_port = int(getenv("ANNOUNCE_TV_PORT", "8520"))
    announced: list[str] = []
    zc: Zeroconf | None = None
    infos: list[ServiceInfo] = []
    try:
        while not stop.is_set():
            now = lan_addresses()
            if now and now != announced:
                # Started afresh on the new addresses only: listening on every
                # Docker bridge as well runs the host out of multicast groups.
                if zc is not None:
                    for info in infos:
                        zc.unregister_service(info)
                    zc.close()
                zc = Zeroconf(interfaces=now, ip_version=IPVersion.V4Only)
                infos = [service_info(now, port, tv_port, service) for service in SERVICES]
                for info in infos:
                    zc.register_service(info, allow_name_change=True)
                announced = now
                log.info(
                    "announced", services=list(SERVICES), addresses=now, port=port, tv_port=tv_port
                )
            elif not now:
                log.warning("announce_no_lan_address")
            stop.wait(CHECK_SECONDS)
    finally:
        if zc is not None:
            for info in infos:
                zc.unregister_service(info)
            zc.close()


def main() -> None:
    configure_logging(get_settings())
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    # And the admin's "Found on your network" for a server on a Docker bridge:
    # it asks over this socket (provision/scan.py).
    from homeframe.provision.scan import scan_socket, serve_scans

    shared = scan_socket()
    if shared:
        threading.Thread(target=serve_scans, args=(shared, stop), name="scan-socket",
                         daemon=True).start()
    run(stop)


if __name__ == "__main__":
    main()
