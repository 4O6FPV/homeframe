"""What screens are on the network: TVs, tablets, Pis and displays that announce themselves.

Screens → Add a screen → **Found on your network**. One multicast DNS question
for every kind of device Homeframe can set up, and the answers grouped by
address, so a Google TV that announces Cast, its remote service and Wireless
debugging is one row:

  _androidtvremote2._tcp   an Android TV / Google TV (its remote service)
  _googlecast._tcp         a Cast device; only those with a picture (TXT `ca`
                           has the video bit) — a speaker is not a screen
  _adb-tls-connect._tcp    an Android device with Wireless debugging on: the
                           port the tablet and Google TV guides connect to
  _adb-tls-pairing._tcp    the same, with its pairing box open right now
  _ssh._tcp                a computer that takes SSH — a freshly flashed Pi
  _esphomelib._tcp         an ESPHome node; only those that say they are a
                           display (e-ink)
  _homeframe-screen._tcp   a Homeframe screen waiting to be paired (a screen
                           may announce this while it shows its code)

Each row says what it most likely is, which guide sets it up, and whether it is
already one of this server's screens or TVs (matched by address).

The same constraint as every mDNS lookup here (ha/discovery.py, find.py): a
container on a Docker bridge network never hears the LAN's multicast. The
default compose file and the Home Assistant add-on use the host's network, so
this works there; elsewhere the answer says why the list is empty
(`network_mode`), and adding by code or address still works.

Written against the wire format, like the rest: a "legacy unicast" question
from an ordinary port, which responders answer straight back to the asker.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from homeframe.core.env import getenv
from homeframe.core.logging import get_logger
from homeframe.ha.discovery import (
    MDNS_ADDRESS,
    MDNS_PORT,
    TYPE_A,
    TYPE_PTR,
    TYPE_SRV,
    TYPE_TXT,
    _parse_txt,
    _read_name,
)

log = get_logger(__name__)

TV_REMOTE = "_androidtvremote2._tcp.local"
CAST = "_googlecast._tcp.local"
ADB_CONNECT = "_adb-tls-connect._tcp.local"
ADB_PAIRING = "_adb-tls-pairing._tcp.local"
SSH = "_ssh._tcp.local"
ESPHOME = "_esphomelib._tcp.local"
HOMEFRAME_SCREEN = "_homeframe-screen._tcp.local"
SERVICES = (TV_REMOTE, CAST, ADB_CONNECT, ADB_PAIRING, SSH, ESPHOME, HOMEFRAME_SCREEN)
#: Only ever found by knocking (provision/sweep.py), never announced: ADB on
#: its classic port 5555 (a tablet or TV with network debugging left on),
#: Fully Kiosk's remote admin and Kiosk Satellite's.
ADB_CLASSIC = "_adb._tcp.local"
FULLY = "fully-kiosk"
#: Kiosk Satellite's remote admin (port 2324), confirmed by its unauthenticated
#: `GET /api/health` (#84): a tablet to adopt as it is (kiosk/kiosk_satellite.py).
KIOSK_SATELLITE = "kiosk-satellite"

#: A computer that takes SSH is listed only when its name looks like a screen:
#: the Pi guide suggests `<room>-screen`, and Imager's default is `raspberrypi`.
SCREEN_HOST_WORDS = ("raspberry", "pi", "screen", "panel", "kiosk", "wall", "frame", "display")
#: Cast's TXT `ca` capability bits: 1 is video out. A Nest speaker has none.
CAST_VIDEO = 0x01
DISPLAY_WORDS = ("display", "eink", "e-ink", "epaper", "e-paper", "homeframe")
SCAN_SECONDS = 2.5


@dataclass
class Record:
    service: str
    instance: str
    host: str | None = None
    port: int | None = None
    properties: dict[str, str] = field(default_factory=dict)
    addresses: list[str] = field(default_factory=list)


@dataclass
class Device:
    address: str
    name: str = ""
    kind: str = "unknown"  # tv | tablet | computer | eink | screen
    #: The admin's guide that sets it up: tv | tablet | pi | code | kiosk | None.
    flow: str | None = None
    model: str = ""
    services: list[str] = field(default_factory=list)
    #: Where Wireless debugging answers ("ip:port"), when it is on.
    adb: str = ""
    pairing_open: bool = False
    known: dict[str, str] | None = None
    #: How it was found: "mdns" (it announced itself), "probe" (it answered a
    #: knock on a port, provision/sweep.py), or both.
    found_by: list[str] = field(default_factory=lambda: ["mdns"])
    #: What it called itself that outlives its address: "cast:<id>" or "mac:<mac>".
    ident: str = ""

    def key(self) -> str:
        """What a hidden row is remembered by (storage/found_hidden.py)."""
        # A Cast id or an ESPHome MAC survives a new DHCP lease and a rename; a device
        # that only answered a knock has nothing steadier than what it is and where.
        return self.ident or f"{self.kind}@{self.address}"

    def to_public(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "name": self.name or self.address,
            "kind": self.kind,
            "flow": self.flow,
            "model": self.model,
            "services": sorted(self.services),
            "adb": self.adb,
            "pairing_open": self.pairing_open,
            "known": self.known,
            "found_by": list(self.found_by),
            "ident": self.ident,
            "key": self.key(),
        }


# --- wire format -----------------------------------------------------------------


def encode_questions(names: tuple[str, ...] = SERVICES) -> bytes:
    """One packet asking for every service's instances (PTR)."""
    header = struct.pack(">HHHHHH", 0, 0, len(names), 0, 0, 0)
    body = b""
    for name in names:
        body += b"".join(
            struct.pack("B", len(label)) + label.encode("ascii") for label in name.split(".")
        )
        body += b"\x00" + struct.pack(">HH", TYPE_PTR, 1)
    return header + body


def _service_of(instance: str) -> str | None:
    lower = instance.lower()
    for service in SERVICES:
        if lower.endswith("." + service.lower()) or lower == service.lower():
            return service
    return None


def parse_packet(data: bytes, sender: str = "") -> tuple[dict[str, Record], dict[str, list[str]]]:
    """Instances (by full instance name) and host addresses in one answer. Never raises."""
    records: dict[str, Record] = {}
    hosts: dict[str, list[str]] = {}
    if len(data) < 12:
        return records, hosts
    try:
        _id, _flags, questions, answers, authority, additional = struct.unpack(">HHHHHH", data[:12])
        offset = 12
        for _ in range(questions):
            _name, offset = _read_name(data, offset)
            offset += 4
        for _ in range(answers + authority + additional):
            if offset >= len(data):
                break
            name, offset = _read_name(data, offset)
            if offset + 10 > len(data):
                break
            rtype, _cls, _ttl, length = struct.unpack(">HHIH", data[offset : offset + 10])
            offset += 10
            payload = data[offset : offset + length]
            end = offset + length
            if rtype == TYPE_PTR:
                target, _ = _read_name(data, offset)
                service = _service_of(target)
                if service:
                    records.setdefault(target, Record(service=service, instance=target))
            elif rtype == TYPE_SRV and len(payload) >= 6:
                service = _service_of(name)
                if service:
                    _prio, _weight, port = struct.unpack(">HHH", payload[:6])
                    host, _ = _read_name(data, offset + 6)
                    record = records.setdefault(name, Record(service=service, instance=name))
                    record.host, record.port = host, port
            elif rtype == TYPE_TXT:
                service = _service_of(name)
                if service:
                    records.setdefault(
                        name, Record(service=service, instance=name)
                    ).properties.update(_parse_txt(payload))
            elif rtype == TYPE_A and len(payload) == 4:
                hosts.setdefault(name.lower(), []).append(socket.inet_ntoa(payload))
            offset = end
    except (struct.error, IndexError, UnicodeError):
        pass
    # A responder that leaves its A record out still answered from its own address.
    if sender:
        for record in records.values():
            record.addresses = record.addresses or [sender]
    return records, hosts


# --- what each answer is ---------------------------------------------------------------


def _instance_name(record: Record) -> str:
    """`Living Room TV._googlecast._tcp.local` → `Living Room TV`."""
    suffix = "." + record.service
    name = (
        record.instance[: -len(suffix)]
        if record.instance.lower().endswith(suffix.lower())
        else record.instance
    )
    return name.replace("\\032", " ").replace("\\.", ".").strip()


def _int(text: str | None) -> int | None:
    try:
        return int(text or "")
    except ValueError:
        return None


def group(records: list[Record]) -> list[Device]:
    """One device per address, said as what it most likely is."""
    devices: dict[str, Device] = {}
    for record in records:
        if not record.addresses:
            continue
        address = record.addresses[0]
        device = devices.setdefault(address, Device(address=address))
        props = record.properties
        if record.service == CAST:
            capabilities = _int(props.get("ca"))
            if capabilities is not None and not capabilities & CAST_VIDEO:
                continue  # a speaker
            device.name = props.get("fn") or device.name or _instance_name(record)
            device.model = props.get("md") or device.model
            if props.get("id"):
                device.ident = device.ident or f"cast:{props['id'].lower()}"
        elif record.service == TV_REMOTE:
            device.name = device.name or _instance_name(record)
        elif record.service == ESPHOME:
            words = " ".join([_instance_name(record), *props.values()]).lower()
            if not any(word in words for word in DISPLAY_WORDS):
                continue  # a sensor, not a display
            device.name = props.get("friendly_name") or device.name or _instance_name(record)
            mac = "".join(ch for ch in props.get("mac", "").lower() if ch in "0123456789abcdef")
            if len(mac) == 12:
                device.ident = device.ident or f"mac:{mac}"
        elif record.service in (ADB_CONNECT, ADB_PAIRING):
            if record.service == ADB_CONNECT and record.port:
                device.adb = f"{address}:{record.port}"
            device.pairing_open = device.pairing_open or record.service == ADB_PAIRING
        elif record.service == SSH:
            host = (record.host or "").lower().removesuffix(".").removesuffix(".local")
            words = f"{host} {_instance_name(record).lower()}"
            if not any(word in words for word in SCREEN_HOST_WORDS):
                continue  # a server or a laptop, not a screen
            device.name = device.name or host or _instance_name(record)
        elif record.service == HOMEFRAME_SCREEN:
            device.name = props.get("name") or device.name or _instance_name(record)
        if record.service not in device.services:
            device.services.append(record.service)
    out = []
    for device in devices.values():
        if not device.services:
            continue
        _classify(device)
        out.append(device)
    return sorted(out, key=order)


def order(device: Device) -> tuple:
    """TVs first, then tablets, then by name."""
    return (device.kind != "tv", device.kind != "tablet", device.name.lower(), device.address)


def classify(device: Device) -> None:
    """Say what a device most likely is from the services it has."""
    _classify(device)


def _classify(device: Device) -> None:
    services = set(device.services)
    if HOMEFRAME_SCREEN in services:
        device.kind, device.flow = "screen", "code"
    elif TV_REMOTE in services or CAST in services:
        device.kind, device.flow = "tv", "tv"
    elif KIOSK_SATELLITE in services:
        # Adopted as it is, through Home Assistant and its remote admin.
        device.kind, device.flow = "tablet", "kiosk"
    elif services & {ADB_CONNECT, ADB_PAIRING, ADB_CLASSIC, FULLY}:
        device.kind, device.flow = "tablet", "tablet"
    elif ESPHOME in services:
        # E-ink displays have no guide here yet: listed, not set up.
        device.kind, device.flow = "eink", None
    elif SSH in services:
        # Most likely a Pi that has just been flashed; the Pi guide finds out.
        device.kind, device.flow = "computer", "pi"


# --- asking ------------------------------------------------------------------------


def scan(
    *, timeout: float = SCAN_SECONDS, sock: socket.socket | None = None, clock=time.monotonic
) -> list[Device]:
    """Ask the LAN; never raises, and an empty list is an answer."""
    owned = sock is None
    if sock is None:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.settimeout(0.3)
        except OSError as exc:
            log.debug("screen_scan_socket_failed", error=str(exc))
            return []
    records: dict[str, Record] = {}
    hosts: dict[str, list[str]] = {}
    try:
        sock.sendto(encode_questions(), (MDNS_ADDRESS, MDNS_PORT))
        deadline = clock() + timeout
        while clock() < deadline:
            try:
                data, sender = sock.recvfrom(9000)
            except (TimeoutError, OSError):
                continue
            found, addresses = parse_packet(data, sender[0] if sender else "")
            for key, values in addresses.items():
                hosts.setdefault(key, [])
                hosts[key] += [a for a in values if a not in hosts[key]]
            for name, record in found.items():
                have = records.get(name)
                if have is None:
                    records[name] = record
                    continue
                have.host = have.host or record.host
                have.port = have.port or record.port
                have.properties.update(record.properties)
                have.addresses = have.addresses or record.addresses
    except OSError as exc:
        log.debug("screen_scan_failed", error=str(exc))
    finally:
        if owned:
            with contextlib.suppress(OSError):
                sock.close()
    for record in records.values():
        named = hosts.get((record.host or "").lower())
        if named:
            record.addresses = named + [a for a in record.addresses if a not in named]
    devices = group(list(records.values()))
    log.debug("screen_scan_mdns", found=len(devices))
    return devices


def mark_known(devices: list[Device], known: dict[str, dict[str, str]]) -> list[Device]:
    """Mark each device this server already has, by address."""
    for device in devices:
        device.known = known.get(device.address)
    return devices


def network_mode() -> str:
    """`host`, `bridge` or `unknown`: whether this process can hear the LAN at all.

    In a container whose every address is in Docker's default bridge range
    (172.16.0.0/12) it is almost certainly bridged; anywhere else, assume the
    host's network. A household LAN in 172.16/12 is rare enough to be worth
    the misreading, which only changes a sentence.
    """
    if not os.path.exists("/.dockerenv"):
        return "host"
    try:
        from homeframe.announce import lan_addresses

        addresses = lan_addresses()
    except Exception:  # noqa: BLE001 - only a sentence depends on it
        return "unknown"
    if not addresses:
        return "unknown"
    docker = ipaddress.ip_network("172.16.0.0/12")
    if all(ipaddress.ip_address(a) in docker for a in addresses):
        return "bridge"
    return "host"


# --- the scan from the host's network, for a bridged server -------------------
#
# A server on a Docker bridge network cannot hear the LAN (`network_mode`). The
# announce service (homeframe/announce.py) already runs on the host's network
# to announce the server; given HOMEFRAME_SCAN_SOCKET it also answers scans on
# a Unix socket in a volume the two containers share, and the server asks it
# there. A socket file rather than a port: nothing new listens on the network,
# and only containers that mount the volume can ask.

SCAN_SOCKET_NAME = "SCAN_SOCKET"
_SCAN_REQUEST = b"scan\n"
_MAX_ANSWER = 1 << 20


def scan_socket() -> str | None:
    """The shared socket the host-network scanner answers on, if this install has one."""
    return getenv(SCAN_SOCKET_NAME) or None


def serve_scans(path: str, stop: threading.Event, *, scanner=None, networks=None) -> None:
    """Answer `scan` on a Unix socket at `path` until `stop` is set (announce.py).

    The answer also says which networks the host is on ("ip/prefix"), so a
    bridged server knows where to knock directly (provision/sweep.py).
    """
    scanner = scanner or scan
    if networks is None:
        from homeframe.announce import lan_networks as networks
    # Bound and listening under a temporary name, then moved into place: a
    # client that finds `path` always finds a socket that accepts. Bound at
    # `path` directly, the file appeared before `listen()`, and a server asking
    # in that gap was refused (ECONNREFUSED) and scanned nothing. `os.replace`
    # is atomic in one directory and takes over a stale file from a last run.
    temp = f"{path}.{os.getpid()}.tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(temp)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(temp)
        os.chmod(temp, 0o660)
        server.listen(4)
        os.replace(temp, path)
        server.settimeout(1.0)
        log.info("scan_socket_listening", path=path)
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            with conn:
                conn.settimeout(5.0)
                try:
                    if conn.recv(16) != _SCAN_REQUEST:
                        continue
                    devices = [device.to_public() for device in scanner()]
                    try:
                        mine = list(networks())
                    except Exception:  # noqa: BLE001 - the devices still go back
                        mine = []
                    conn.sendall(json.dumps({"devices": devices, "networks": mine}).encode())
                except OSError as exc:
                    log.warning("scan_socket_failed", error=str(exc))
    finally:
        server.close()
        for leftover in (temp, path):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(leftover)


def scan_via(path: str, *, timeout: float = SCAN_SECONDS + 5) -> list[Device]:
    """Ask the host-network scanner at `path`; [] when it does not answer."""
    return ask_scanner(path, timeout=timeout)[0]


def ask_scanner(path: str, *, timeout: float = SCAN_SECONDS + 5) -> tuple[list[Device], list[str]]:
    """What the host-network scanner at `path` heard, and the host's networks."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(path)
            sock.sendall(_SCAN_REQUEST)
            chunks: list[bytes] = []
            size = 0
            while chunk := sock.recv(65536):
                chunks.append(chunk)
                size += len(chunk)
                if size > _MAX_ANSWER:
                    raise OSError("answer too large")
        answer = json.loads(b"".join(chunks) or b"{}")
    except (OSError, ValueError) as exc:
        log.warning("scan_via_failed", error=str(exc))
        return [], []
    if not isinstance(answer, dict):
        return [], []
    devices = []
    for row in answer.get("devices", []):
        if not isinstance(row, dict) or not row.get("address"):
            continue
        devices.append(Device(
            address=str(row["address"]), name=str(row.get("name") or ""),
            kind=str(row.get("kind") or "unknown"), flow=row.get("flow"),
            model=str(row.get("model") or ""), services=list(row.get("services") or []),
            adb=str(row.get("adb") or ""), pairing_open=bool(row.get("pairing_open")),
            found_by=[str(how) for how in row.get("found_by") or ["mdns"]],
            ident=str(row.get("ident") or ""),
        ))
    networks = [str(n) for n in answer.get("networks") or [] if isinstance(n, str)]
    return devices, networks
