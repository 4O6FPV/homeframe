"""Knocking on screens' ports: finding them on a network the announcements never reach.

"Found on your network" first listens for devices announcing themselves
(scan.py). Announcements are multicast and stay on the network they were made
on, and plenty of homes keep the server on one network (a server VLAN, a wired
subnet) and the TVs and tablets on another — routed, reachable by address,
silent to mDNS. So the server also knocks: a plain TCP connect, nothing sent,
to the few ports that say "this is a screen":

  8008, 8009   Google Cast (then `GET :8008/setup/eureka_info` for its name and
               model, and whether it has a picture — a speaker is not a screen)
  6466, 6467   Android TV Remote: an Android TV / Google TV
  5555         ADB on its classic port: a tablet or TV with network debugging
  22           SSH, kept only when the reverse DNS name looks like a screen
               (the same words as for an announced one) — a freshly flashed Pi
  6053         ESPHome's native API, kept only for a display (its web page's
               title or its DNS name says so)
  2323         Fully Kiosk's remote admin: a tablet running it
  2324         Kiosk Satellite's remote admin, kept only when its unauthenticated
               `GET /api/health` answers with a JSON object (its name)

Wireless debugging (Android 11+) listens on a random high port, which is not
scanned: a Google TV shows up by its Cast and remote ports instead, and the
tablet guide finds the debugging port itself.

Where it knocks (`plan`): the server's own networks, the network around every
address a screen or TV of this server was last seen at, and up to four more
the admin names (Setup → Network). Only private (RFC 1918) networks, none
larger than a /22, each address once; never anything public.

Politely: one connect per port, bounded concurrency, a short timeout, and a
time budget for the whole sweep (about 8 s for a /24), after which whatever
has not answered has not answered.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import ipaddress
import json
import math
import re
import socket
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

from homeframe.core.logging import get_logger
from homeframe.provision.scan import (
    ADB_CLASSIC,
    CAST,
    DISPLAY_WORDS,
    ESPHOME,
    FULLY,
    KIOSK_SATELLITE,
    SCREEN_HOST_WORDS,
    SSH,
    TV_REMOTE,
    Device,
    classify,
    order,
)

log = get_logger(__name__)

PRIVATE = tuple(
    ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)
#: The largest network the admin may add, and the most they may add.
LARGEST_PREFIX = 22
MAX_EXTRA = 4
#: The most addresses one sweep knocks on, whatever the networks add up to.
MAX_HOSTS = 2048

#: The ports, by what an open one says. Tests point them at local listeners.
PORTS = {
    "cast": 8008,
    "cast_tls": 8009,
    "remote": 6466,
    "remote_tls": 6467,
    "adb": 5555,
    "ssh": 22,
    "esphome": 6053,
    "fully": 2323,
    "kiosk_satellite": 2324,
}
#: Asked only of a device whose ESPHome port answered: its web page's title.
HTTP_PORT = 80
CONNECT_SECONDS = 1.5
HTTP_SECONDS = 2.5
RESOLVE_SECONDS = 1.0
CONCURRENCY = 512
BUDGET_PER_24 = 8.0
MAX_BUDGET = 24.0
_MAX_BODY = 64 * 1024
_PING = re.compile(rb"event: ping\r?\ndata: (\{[^\r\n]*\})\r?\n")

Network = ipaddress.IPv4Network


class NetworkError(ValueError):
    """A network the admin typed that will not be scanned, said why."""


# --- where --------------------------------------------------------------------


def is_private(net: Network) -> bool:
    return net.version == 4 and any(net.subnet_of(private) for private in PRIVATE)


def _items(text: str) -> list[str]:
    return [item for item in re.split(r"[,\s]+", text or "") if item]


def parse_extra(text: str) -> list[Network]:
    """The admin's extra networks, or NetworkError saying what is wrong with one."""
    items = _items(text)
    if len(items) > MAX_EXTRA:
        raise NetworkError(f"At most {MAX_EXTRA} networks to scan")
    out: list[Network] = []
    for item in items:
        try:
            net = ipaddress.ip_network(item, strict=False)
        except ValueError as exc:
            raise NetworkError(f"{item!r} is not a network (for example 10.0.20.0/24)") from exc
        if net.version != 4 or not is_private(net):
            raise NetworkError(
                f"{item} is not a private network: only 10.x, 172.16–31.x and 192.168.x are scanned"
            )
        if net.prefixlen < LARGEST_PREFIX:
            raise NetworkError(f"{item} is too large to scan: a /{LARGEST_PREFIX} or smaller")
        out.append(net)
    return out


def extra_networks(text: str) -> list[Network]:
    """The same, leniently: a saved value that no longer passes is skipped, not an error."""
    out: list[Network] = []
    for item in _items(text)[:MAX_EXTRA]:
        with contextlib.suppress(NetworkError):
            out += parse_extra(item)
    return out


def around(address: str) -> Network | None:
    """The /24 around a private IPv4 address; None for a name or anything else."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return None
    net = ipaddress.ip_network(f"{ip}/24", strict=False)
    return net if is_private(net) else None


def own_networks(interfaces: Iterable[str]) -> list[Network]:
    """The networks of "ip/prefix" interfaces, a large one narrowed to the /24 around us."""
    out: list[Network] = []
    for text in interfaces:
        try:
            iface = ipaddress.ip_interface(text)
        except ValueError:
            continue
        net = iface.network
        if net.version != 4 or not is_private(net):
            continue
        if net.prefixlen < LARGEST_PREFIX or net.prefixlen > 30:
            net = around(str(iface.ip))
        if net is not None:
            out.append(net)
    return out


def plan(own: Iterable[Network], known: Iterable[str], extra: Iterable[Network]) -> list[Network]:
    """Where to knock: our networks, the screens' networks, the admin's — each once."""
    candidates = [*own, *(around(address) for address in known), *extra]
    out: list[Network] = []
    for net in candidates:
        if net is None or not is_private(net) or any(net.subnet_of(have) for have in out):
            continue
        out = [have for have in out if not have.subnet_of(net)] + [net]
    return out


def hosts(
    networks: Iterable[Network], *, skip: Iterable[str] = (), limit: int = MAX_HOSTS
) -> list[str]:
    """Every address in them, in order, each once, never one of `skip`, at most `limit`."""
    seen = set(skip)
    out: list[str] = []
    for net in networks:
        for ip in net.hosts():
            text = str(ip)
            if text in seen:
                continue
            seen.add(text)
            out.append(text)
            if len(out) >= limit:
                return out
    return out


def budget_for(count: int) -> float:
    return min(MAX_BUDGET, BUDGET_PER_24 * max(1, math.ceil(count / 254)))


# --- knocking -------------------------------------------------------------------


def _complete(data: bytes) -> bool:
    """Whether a response with a Content-Length has all of its body."""
    head, sep, body = data.partition(b"\r\n\r\n")
    if not sep:
        return False
    match = re.search(rb"^content-length:\s*(\d+)", head, re.IGNORECASE | re.MULTILINE)
    return bool(match) and len(body) >= int(match.group(1))


def _reverse_name(address: str) -> str:
    try:
        return socket.gethostbyaddr(address)[0]
    except (OSError, UnicodeError):
        return ""


class Knocker:
    def __init__(
        self,
        *,
        ports: dict[str, int],
        http_port: int,
        timeout: float,
        concurrency: int,
        resolve: Callable[[str], str],
        executor: ThreadPoolExecutor,
        keep: frozenset[str],
    ) -> None:
        self.ports = ports
        self.http_port = http_port
        self.timeout = timeout
        self.gate = asyncio.Semaphore(concurrency)
        self.resolve_sync = resolve
        self.executor = executor
        self.keep = keep

    async def is_open(self, host: str, port: int) -> bool:
        async with self.gate:
            try:
                _reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(host, port), self.timeout
                )
            except (OSError, TimeoutError):
                return False
            writer.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(writer.wait_closed(), 0.5)
            return True

    async def get(
        self, host: str, port: int, path: str, *, enough: Callable[[bytes], bool] | None = None
    ) -> bytes | None:
        """A GET's body when it is a 200; None otherwise. Small and short.

        `enough` stops reading a stream (an event stream never ends) once what
        has arrived is all that is wanted.
        """
        async with self.gate:
            try:
                return await asyncio.wait_for(self._get(host, port, path, enough), HTTP_SECONDS)
            except (OSError, TimeoutError, ValueError):
                return None

    async def _get(
        self, host: str, port: int, path: str, enough: Callable[[bytes], bool] | None
    ) -> bytes | None:
        reader, writer = await asyncio.open_connection(host, port)
        try:
            writer.write(
                f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nAccept: */*\r\n"
                "Connection: close\r\n\r\n".encode("ascii")
            )
            await writer.drain()
            data = b""
            # Cast keeps the connection open after its answer: stop at its length.
            while len(data) < _MAX_BODY and not _complete(data):
                if enough is not None and enough(data.partition(b"\r\n\r\n")[2]):
                    break
                chunk = await reader.read(8192)
                if not chunk:
                    break
                data += chunk
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(writer.wait_closed(), 0.5)
        head, _, body = data.partition(b"\r\n\r\n")
        status_line = head.split(b"\r\n", 1)[0].split()
        if len(status_line) < 2 or status_line[1] != b"200":
            return None
        return body

    async def resolve(self, host: str) -> str:
        loop = asyncio.get_running_loop()
        try:
            name = await asyncio.wait_for(
                loop.run_in_executor(self.executor, self.resolve_sync, host), RESOLVE_SECONDS
            )
        except (TimeoutError, OSError):
            return ""
        return (name or "").lower().rstrip(".")

    async def cast_info(self, host: str) -> dict:
        body = await self.get(
            host, self.ports["cast"], "/setup/eureka_info?params=name,device_info"
        )
        try:
            info = json.loads(body or b"{}")
        except ValueError:
            return {}
        return info if isinstance(info, dict) else {}

    async def esphome_title(self, host: str) -> str:
        """The title of an ESPHome node's web page, when it serves one."""
        body = await self.get(host, self.http_port, "/")
        if not body:
            return ""
        lower = body.lower()
        if b"esphome" not in lower and b"esp-app" not in lower:
            return ""
        match = re.search(rb"<title>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
        if match:
            return html.unescape(match.group(1).decode("utf-8", "replace")).strip()
        # The newer page has no title of its own: it is the first event the
        # page's script is sent ("ping", with the node's title).
        events = await self.get(
            host, self.http_port, "/events", enough=lambda b: bool(_PING.search(b))
        )
        found = _PING.search(events or b"")
        if not found:
            return ""
        try:
            title = json.loads(found.group(1)).get("title")
        except (ValueError, AttributeError):
            return ""
        return str(title or "").strip()

    async def kiosk_satellite(self, host: str) -> dict | None:
        """Kiosk Satellite's `/api/health` (documented as the one endpoint
        that needs no login), or None when what answers is not it."""
        body = await self.get(host, self.ports["kiosk_satellite"], "/api/health")
        try:
            info = json.loads(body) if body else None
        except ValueError:
            return None
        return info if isinstance(info, dict) else None

    async def knock(self, host: str) -> Device | None:
        roles = list(self.ports)
        answers = await asyncio.gather(*(self.is_open(host, self.ports[role]) for role in roles))
        opened = {role for role, ok in zip(roles, answers, strict=True) if ok}
        if not opened:
            return None
        device = Device(address=host, found_by=["probe"])
        services: list[str] = []
        remote = bool(opened & {"remote", "remote_tls"})
        if opened & {"cast", "cast_tls"}:
            info = await self.cast_info(host) if "cast" in opened else {}
            details = info.get("device_info") if isinstance(info.get("device_info"), dict) else {}
            capabilities = (
                details.get("capabilities") if isinstance(details.get("capabilities"), dict) else {}
            )
            if capabilities.get("display_supported") is False and not remote:
                pass  # a speaker
            else:
                services.append(CAST)
                device.name = str(info.get("name") or "")
                device.model = str(details.get("model_name") or "")
        if remote:
            services.append(TV_REMOTE)
        if "adb" in opened:
            services.append(ADB_CLASSIC)
            device.adb = f"{host}:{self.ports['adb']}"
        if "fully" in opened:
            services.append(FULLY)
        if "kiosk_satellite" in opened:
            health = await self.kiosk_satellite(host)
            if health is not None:
                services.append(KIOSK_SATELLITE)
                name = health.get("name")
                if isinstance(name, str) and name.strip():
                    device.name = device.name or name.strip()[:64]
        known = host in self.keep
        hostname = ""
        if opened & {"ssh", "esphome"} or (services and not device.name):
            hostname = await self.resolve(host)
        short = hostname.split(".")[0]
        if "ssh" in opened and (known or any(word in hostname for word in SCREEN_HOST_WORDS)):
            services.append(SSH)
        if "esphome" in opened:
            title = await self.esphome_title(host)
            label = f"{title} {hostname}".lower()
            if known or any(word in label for word in DISPLAY_WORDS):
                services.append(ESPHOME)
                device.name = device.name or title
        if not services:
            return None
        device.services = services
        device.name = device.name or short
        classify(device)
        return device


async def _sweep(addresses: list[str], knocker: Knocker, budget: float) -> list[Device]:
    tasks = [asyncio.create_task(knocker.knock(address)) for address in addresses]
    done, pending = await asyncio.wait(tasks, timeout=budget)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    out = []
    for task in done:
        if task.cancelled() or task.exception() is not None:
            continue
        if task.result() is not None:
            out.append(task.result())
    return out


def sweep(
    addresses: list[str],
    *,
    ports: dict[str, int] | None = None,
    http_port: int = HTTP_PORT,
    timeout: float = CONNECT_SECONDS,
    concurrency: int = CONCURRENCY,
    budget: float | None = None,
    keep: Iterable[str] = (),
    resolve: Callable[[str], str] = _reverse_name,
) -> list[Device]:
    """Knock on every address; the screens that answered. Never raises; blocks: run in a thread."""
    if not addresses:
        return []
    executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="sweep-dns")
    knocker_args = {
        "ports": dict(ports or PORTS),
        "http_port": http_port,
        "timeout": timeout,
        "concurrency": concurrency,
        "resolve": resolve,
        "executor": executor,
        "keep": frozenset(keep),
    }

    async def run() -> list[Device]:
        return await _sweep(
            addresses, Knocker(**knocker_args), budget or budget_for(len(addresses))
        )

    try:
        devices = asyncio.run(run())
    except Exception as exc:  # noqa: BLE001 - an empty list is an answer
        log.warning("sweep_failed", error=type(exc).__name__)
        devices = []
    finally:
        # A reverse lookup stuck in the resolver is abandoned, not waited for.
        executor.shutdown(wait=False, cancel_futures=True)
    return sorted(devices, key=order)
