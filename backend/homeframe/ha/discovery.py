"""Finding Home Assistant on the LAN — FR-HA-8.

"SHOULD auto-discover the HA instance via mDNS with manual fallback."

Home Assistant advertises `_home-assistant._tcp.local` over multicast DNS, with
a TXT record that carries the URL it believes it is reachable at. That is worth
more than the address alone: an instance behind a reverse proxy answers on one
address and expects to be *called* at another, and only it knows which.

Written against the wire format rather than pulled from `zeroconf`, for the same
reason the agent unpacks `struct input_event` by hand: this is one query and one
kind of answer, the format has been stable since 1999, and it saves a dependency
in the container that would exist for a single request during setup.

Discovery is always advisory. Every path here answers with a list — possibly
empty — and never raises: a network that blocks multicast, a Docker bridge with
no route to the LAN, or an HA that simply is not advertising must all degrade to
"type the URL yourself", which is the fallback the requirement asks for and the
only thing that works everywhere.
"""

from __future__ import annotations

import contextlib
import socket
import struct
import time
from dataclasses import dataclass, field

from homeframe.core.logging import get_logger

log = get_logger(__name__)

MDNS_ADDRESS = "224.0.0.251"
MDNS_PORT = 5353
SERVICE = "_home-assistant._tcp.local"

# Record types we care about. PTR names the instance, SRV gives host and port,
# A gives the address, TXT carries HA's own idea of its URL.
TYPE_A = 1
TYPE_PTR = 12
TYPE_TXT = 16
TYPE_SRV = 33


@dataclass
class DiscoveredInstance:
    """One Home Assistant found on the network."""

    name: str
    host: str | None = None
    port: int | None = None
    addresses: list[str] = field(default_factory=list)
    properties: dict[str, str] = field(default_factory=dict)

    @property
    def base_url(self) -> str | None:
        """The URL to hand the setup wizard.

        HA's own `base_url`/`internal_url` wins when it publishes one: an
        instance behind a proxy answers on the address we found it at and
        expects to be called somewhere else entirely, and guessing from the
        address would produce a URL that connects and then fails every request.
        """
        for key in ("internal_url", "base_url", "external_url"):
            value = self.properties.get(key)
            if value and value.startswith(("http://", "https://")):
                return value.rstrip("/")

        address = self.addresses[0] if self.addresses else self.host
        if not address:
            return None
        scheme = "https" if self.port == 443 else "http"
        port = self.port or 8123
        if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
            return f"{scheme}://{address}"
        return f"{scheme}://{address}:{port}"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "host": self.host,
            "port": self.port,
            "addresses": self.addresses,
            "base_url": self.base_url,
            "version": self.properties.get("version"),
        }


# --- wire format -----------------------------------------------------------


def encode_question(name: str, qtype: int = TYPE_PTR) -> bytes:
    """A single-question DNS query with a zero transaction id.

    Zero because mDNS responses are matched by *question*, not by id — the
    protocol multicasts answers to everyone, so an id would be noise.
    """
    header = struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0)
    body = b"".join(
        struct.pack("B", len(label)) + label.encode("ascii")
        for label in name.rstrip(".").split(".")
    )
    return header + body + b"\x00" + struct.pack(">HH", qtype, 1)


def _read_name(data: bytes, offset: int) -> tuple[str, int]:
    """Decode a DNS name, following compression pointers.

    `jumped` records where to resume: a name that ends in a pointer has
    consumed only the two pointer bytes at its own position, whatever the
    pointer target's length. Getting this wrong walks the parser into the
    middle of a record and produces confident nonsense.
    """
    labels: list[str] = []
    jumped_to: int | None = None
    seen = 0

    while offset < len(data):
        length = data[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(data):
                break
            pointer = ((length & 0x3F) << 8) | data[offset + 1]
            if jumped_to is None:
                jumped_to = offset + 2
            # A pointer loop is a malformed (or hostile) packet; bound the walk
            # rather than spinning on it.
            seen += 1
            if seen > 32 or pointer >= len(data):
                break
            offset = pointer
            continue
        offset += 1
        labels.append(data[offset : offset + length].decode("utf-8", "replace"))
        offset += length

    return ".".join(labels), (jumped_to if jumped_to is not None else offset)


def _parse_txt(payload: bytes) -> dict[str, str]:
    """TXT is a sequence of length-prefixed `key=value` strings."""
    properties: dict[str, str] = {}
    offset = 0
    while offset < len(payload):
        length = payload[offset]
        offset += 1
        chunk = payload[offset : offset + length].decode("utf-8", "replace")
        offset += length
        key, _, value = chunk.partition("=")
        if key:
            properties[key] = value
    return properties


def parse_response(data: bytes) -> dict[str, DiscoveredInstance]:
    """Pull every advertised instance out of one mDNS packet.

    Keyed by instance name, because the records for one instance routinely
    arrive spread across several packets and the caller merges them.
    """
    if len(data) < 12:
        return {}

    _id, _flags, questions, answers, authority, additional = struct.unpack(
        ">HHHHHH", data[:12]
    )
    offset = 12

    for _ in range(questions):
        _name, offset = _read_name(data, offset)
        offset += 4  # qtype + qclass

    instances: dict[str, DiscoveredInstance] = {}
    hosts: dict[str, list[str]] = {}
    # Everything after the question section is a resource record, and an mDNS
    # responder is free to put the SRV in "additional" rather than "answers".
    for _ in range(answers + authority + additional):
        if offset >= len(data):
            break
        name, offset = _read_name(data, offset)
        if offset + 10 > len(data):
            break
        rtype, _rclass, _ttl, length = struct.unpack(">HHIH", data[offset : offset + 10])
        offset += 10
        payload = data[offset : offset + length]
        record_end = offset + length

        if rtype == TYPE_PTR and name.startswith(SERVICE.split(".")[0]):
            target, _ = _read_name(data, offset)
            instances.setdefault(target, DiscoveredInstance(name=target))
        elif rtype == TYPE_SRV and len(payload) >= 6:
            _priority, _weight, port = struct.unpack(">HHH", payload[:6])
            host, _ = _read_name(data, offset + 6)
            entry = instances.setdefault(name, DiscoveredInstance(name=name))
            entry.host = host
            entry.port = port
        elif rtype == TYPE_TXT:
            entry = instances.setdefault(name, DiscoveredInstance(name=name))
            entry.properties.update(_parse_txt(payload))
        elif rtype == TYPE_A and len(payload) == 4:
            hosts.setdefault(name, []).append(socket.inet_ntoa(payload))

        offset = record_end

    for entry in instances.values():
        if entry.host and entry.host in hosts:
            entry.addresses = hosts[entry.host]
    return instances


# --- the query ------------------------------------------------------------


def discover(
    *,
    timeout: float = 2.0,
    service: str = SERVICE,
    sock: socket.socket | None = None,
    clock=time.monotonic,
) -> list[DiscoveredInstance]:
    """Ask the LAN for Home Assistant instances.

    Never raises. A container on a bridge network, a switch that drops
    multicast, or a firewall that blocks 5353 all produce an empty list, which
    the wizard presents as "type the address" — the manual fallback the
    requirement pairs with discovery, and the only path guaranteed to work.
    """
    owned = sock is None
    if sock is None:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            # A TTL of 1 keeps the query on the local segment, which is the
            # only place a `.local` name means anything.
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.settimeout(0.4)
        except OSError as exc:
            log.debug("mdns_socket_failed", error=str(exc))
            return []

    found: dict[str, DiscoveredInstance] = {}
    try:
        sock.sendto(encode_question(service), (MDNS_ADDRESS, MDNS_PORT))
        deadline = clock() + timeout
        while clock() < deadline:
            try:
                data, _address = sock.recvfrom(9000)
            except (TimeoutError, OSError):
                continue
            for name, instance in parse_response(data).items():
                existing = found.get(name)
                if existing is None:
                    found[name] = instance
                    continue
                # Records for one instance arrive across several packets, so
                # each answer fills in what the last one left blank rather than
                # replacing it.
                existing.host = existing.host or instance.host
                existing.port = existing.port or instance.port
                existing.addresses = existing.addresses or instance.addresses
                existing.properties.update(instance.properties)
    except OSError as exc:
        log.debug("mdns_query_failed", error=str(exc))
    finally:
        if owned:
            with contextlib.suppress(OSError):
                sock.close()

    results = [instance for instance in found.values() if instance.base_url]
    log.info("mdns_discovery", found=len(results))
    return results
