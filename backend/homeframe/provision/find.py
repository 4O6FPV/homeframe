"""Finding a Pi that has just been switched on: by its name, or an address.

The guide's "waiting for it to appear" step. A Pi flashed with Raspberry Pi
Imager announces the hostname it was given as `<hostname>.local` over
multicast DNS, so the person types the name they chose (or the guide
suggested) and never has to find an IP address in a router's web page.

Asked in order: the system resolver first (it may already speak mDNS, or the
router may know the name), then a direct mDNS question for `.local` names —
written against the wire format like Home Assistant discovery is
(ha/discovery.py), for the same reason. A server in a container on a bridge
network will never hear multicast; that is why a typed address is always
accepted, and why "not found" says to try one.

Then port 22, because a Pi that answers to its name but not to SSH is the
single most common first-time mistake: SSH was not ticked in Imager.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
import struct
from dataclasses import dataclass

from homeframe.core.logging import get_logger
from homeframe.ha.discovery import MDNS_ADDRESS, MDNS_PORT, TYPE_A, _read_name, encode_question

log = get_logger(__name__)

RESOLVE_TIMEOUT = 3.0
SSH_TIMEOUT = 3.0


@dataclass
class Found:
    name: str
    address: str = ""
    ssh: bool = False
    #: The SSH server's greeting ("SSH-2.0-OpenSSH_9.2p1 Debian…"), as evidence.
    banner: str = ""

    def to_public(self) -> dict:
        return {
            "name": self.name,
            "found": bool(self.address),
            "address": self.address,
            "ssh": self.ssh,
            "banner": self.banner,
        }


def candidates(name: str) -> list[str]:
    """`kitchen-screen` is asked as `kitchen-screen.local` first, then bare."""
    name = name.strip().rstrip(".")
    if _is_ip(name):
        return [name]
    if "." not in name:
        return [f"{name}.local", name]
    return [name]


def parse_a(data: bytes, name: str) -> str:
    """The first A record for `name` in an mDNS answer, or ""."""
    if len(data) < 12:
        return ""
    _id, _flags, questions, answers, authority, extra = struct.unpack(">HHHHHH", data[:12])
    offset = 12
    for _ in range(questions):
        _qname, offset = _read_name(data, offset)
        offset += 4
    for _ in range(answers + authority + extra):
        rname, offset = _read_name(data, offset)
        if offset + 10 > len(data):
            return ""
        rtype, _cls, _ttl, length = struct.unpack(">HHIH", data[offset : offset + 10])
        offset += 10
        payload = data[offset : offset + length]
        offset += length
        if rtype == TYPE_A and length == 4 and rname.lower() == name.lower():
            return socket.inet_ntoa(payload)
    return ""


def mdns_lookup(name: str, timeout: float = RESOLVE_TIMEOUT) -> str:
    """Ask the LAN who `name` is. Never raises; "" when nobody says.

    From an ordinary port rather than 5353: a "legacy unicast" question, which
    responders answer straight back to the asker — no group membership, no
    conflict with an mDNS daemon already on this host.
    """
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return ""
    with contextlib.closing(sock):
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.settimeout(timeout)
            sock.sendto(encode_question(name, TYPE_A), (MDNS_ADDRESS, MDNS_PORT))
            while True:
                data, _sender = sock.recvfrom(9000)
                address = parse_a(data, name)
                if address:
                    return address
        except OSError:
            return ""


async def resolve(name: str) -> str:
    """An IPv4 address for `name`, or ""."""
    loop = asyncio.get_running_loop()
    with contextlib.suppress(OSError, TimeoutError, UnicodeError):
        infos = await asyncio.wait_for(
            loop.getaddrinfo(name, 22, family=socket.AF_INET, type=socket.SOCK_STREAM),
            RESOLVE_TIMEOUT,
        )
        if infos:
            return infos[0][4][0]
    if name.endswith(".local"):
        return await asyncio.to_thread(mdns_lookup, name)
    return ""


async def knock(address: str, port: int = 22) -> str:
    """The SSH greeting at `address`, or "" when nothing is listening."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(address, port), SSH_TIMEOUT
        )
    except (OSError, TimeoutError):
        return ""
    try:
        line = await asyncio.wait_for(reader.readline(), SSH_TIMEOUT)
    except (OSError, TimeoutError):
        line = b""
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
    # Something answered: a greeting proves it is SSH, but a silent port is
    # still open, which is worth more than "nothing there".
    return line.decode("ascii", "replace").strip()[:120] or "open"


async def find_host(name: str, port: int = 22) -> Found:
    """Where `name` is and whether it takes SSH. Never raises."""
    for candidate in candidates(name):
        address = candidate if _is_ip(candidate) else await resolve(candidate)
        if not address:
            continue
        banner = await knock(address, port)
        found = Found(name=candidate, address=address, ssh=bool(banner), banner=banner)
        log.info("provision_find", name=candidate, address=address, ssh=found.ssh)
        return found
    log.info("provision_find", name=name, address="")
    return Found(name=candidates(name)[0])


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True
