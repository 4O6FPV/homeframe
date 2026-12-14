"""Looking for FreeKiosk on the house's network (#271), when the admin asks.

FreeKiosk announces nothing (kiosk/freekiosk_rest.py), but its REST API
answers on a known port (8080 unless changed in its settings). The admin's
"Look for FreeKiosk on this network" (Add a kiosk app, FreeKiosk through its
REST API) asks that port on every address of the server's own networks, and
keeps only what answers as FreeKiosk's server does (read at its commit
8065c68, android/app/src/main/java/com/freekiosk/api/KioskHttpServer.kt):

- with no API key set, `GET /api/info` answers 200
  `{"success": true, "data": {"hostname", "manufacturer", "model", "version", ...}}`:
  listed with the name it reports;
- with a key set, every endpoint answers 401 `{"success": false, ...}` with
  `WWW-Authenticate: Basic realm="FreeKiosk"`: listed as a FreeKiosk that
  needs its key, with no name (it tells nothing more without one).

Nothing else is sent: no key (the key is typed afterwards, it is a secret),
no command, one GET per address. The address found fills in the form; the
test before adding is the same as for a typed one.

Where (`plan`): only the server's own networks, from the same source as
Found on your network (provision/found.py): the host's interfaces through
the announce service's shared socket, or this process's own interfaces when
it runs on the host's network. Each must be a private IPv4 network
(10/8, 172.16/12, 192.168/16); a larger one than a /22 is narrowed to the
/24 around the server (provision/sweep.py `own_networks`), at most
`MAX_HOSTS` addresses, never the server's own. Not the networks around known
screens nor the admin's extra networks (those are for Found on your network):
never anything the server is not on. On Docker's own network with no shared
socket there is nothing to look at, and the answer says so.

Politely: `CONNECT_SECONDS` to connect, `HTTP_SECONDS` for the answer,
`CONCURRENCY` at once, `BUDGET_SECONDS` for the whole look, and
`LOOKS_PER_MINUTE` looks a minute.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import asdict, dataclass

from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.provision import scan, sweep

log = get_logger(__name__)

PORT = 8080
CONNECT_SECONDS = 0.8
HTTP_SECONDS = 1.5
CONCURRENCY = 32
BUDGET_SECONDS = 25.0
#: Four /24s: a house's networks, not a campus.
MAX_HOSTS = 1024
LOOKS_PER_MINUTE = 3
_MAX_ANSWER = 16 * 1024
_REALM = re.compile(r'realm\s*=\s*"?FreeKiosk"?', re.IGNORECASE)

_looks = RateLimiter(LOOKS_PER_MINUTE, 60)


class TooSoon(Exception):
    """More looks than `LOOKS_PER_MINUTE`."""


@dataclass
class Answer:
    """A FreeKiosk that answered: where, and what it said of itself."""

    address: str
    port: int
    #: The tablet's own name (hostname, or maker and model); "" when it needs its key.
    name: str = ""
    version: str = ""
    needs_key: bool = False


# --- where ----------------------------------------------------------------------


def plan(host_networks: Iterable[str]) -> tuple[list[sweep.Network], list[str]]:
    """The networks to look on and their addresses, from the host's "ip/prefix" list.

    Only private IPv4 networks the server is on, each at most a /22 (else the
    /24 around the server), each address once, never the server's own, at
    most `MAX_HOSTS`.
    """
    interfaces = list(host_networks)
    own = sweep.own_networks(interfaces)
    networks: list[sweep.Network] = []
    for net in own:
        if not sweep.is_private(net) or any(net.subnet_of(have) for have in networks):
            continue
        networks = [have for have in networks if not have.subnet_of(net)] + [net]
    mine = [text.split("/")[0] for text in interfaces]
    return networks, sweep.hosts(networks, skip=mine, limit=MAX_HOSTS)


def host_networks() -> tuple[list[str], str]:
    """The host's networks ("ip/prefix") and how they were known: `host`, `shared` or `bridge`."""
    shared = scan.scan_socket()
    if shared:
        _heard, nets = scan.ask_scanner(shared)
        return nets, "shared"
    mode = scan.network_mode()
    if mode == "bridge":
        return [], "bridge"
    from homeframe.announce import lan_networks

    return lan_networks(), mode


# --- what answers ----------------------------------------------------------------


def _text(value: object, limit: int = 64) -> str:
    return str(value).strip()[:limit] if isinstance(value, str | int | float) else ""


def read(
    address: str, port: int, status: int, headers: dict[str, str], body: bytes
) -> Answer | None:
    """What one answer says: a FreeKiosk (named, or keyed) or None for anything else."""
    try:
        data = json.loads(body.decode("utf-8", "replace")) if body else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("success"), bool):
        return None
    if status == 401:
        realm = headers.get("www-authenticate", "")
        if data["success"] is False and _REALM.search(realm):
            return Answer(address=address, port=port, needs_key=True)
        return None
    info = data.get("data")
    if status != 200 or data["success"] is not True or not isinstance(info, dict):
        return None
    # /api/info's own fields: an answer without them is not FreeKiosk's.
    if not any(isinstance(info.get(key), str) for key in ("hostname", "model", "deviceName")):
        return None
    if not isinstance(info.get("version"), str):
        return None
    maker = _text(info.get("manufacturer"), 32)
    model = _text(info.get("model"), 32)
    hostname = _text(info.get("hostname"))
    if hostname and hostname.lower() not in {"localhost", "freekiosk"}:
        name = hostname
    else:
        maker = maker.capitalize() if maker.islower() else maker
        name = " ".join(part for part in (maker, model) if part)
    return Answer(
        address=address, port=port, name=name or hostname, version=_text(info.get("version"), 16)
    )


async def _get(address: str, port: int) -> tuple[int, dict[str, str], bytes] | None:
    """One small GET /api/info: its status, lower-cased headers and body, or None."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(address, port), CONNECT_SECONDS
        )
    except (OSError, TimeoutError):
        return None
    try:

        async def exchange() -> bytes:
            writer.write(
                f"GET /api/info HTTP/1.1\r\nHost: {address}:{port}\r\nAccept: application/json\r\n"
                "Connection: close\r\n\r\n".encode("ascii")
            )
            await writer.drain()
            data = b""
            while len(data) < _MAX_ANSWER:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                data += chunk
            return data

        raw = await asyncio.wait_for(exchange(), HTTP_SECONDS)
    except (OSError, TimeoutError, ValueError):
        return None
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(writer.wait_closed(), 0.5)
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    parts = lines[0].split()
    if len(parts) < 2 or not parts[1].isdigit():
        return None
    headers: dict[str, str] = {}
    for line in lines[1:]:
        key, sep, value = line.partition(":")
        if sep:
            headers[key.strip().lower()] = value.strip()
    if "content-length" in headers and headers["content-length"].isdigit():
        body = body[: int(headers["content-length"])]
    return int(parts[1]), headers, body


Probe = Callable[[str, int], Awaitable[tuple[int, dict[str, str], bytes] | None]]


async def look_on(
    addresses: list[str],
    *,
    port: int = PORT,
    probe: Probe | None = None,
    concurrency: int = CONCURRENCY,
    budget: float = BUDGET_SECONDS,
) -> list[Answer]:
    """Ask each address, `concurrency` at once, for at most `budget` seconds."""
    gate = asyncio.Semaphore(concurrency)
    ask = probe or _get

    async def one(address: str) -> Answer | None:
        async with gate:
            got = await ask(address, port)
        return read(address, port, *got) if got else None

    tasks = [asyncio.create_task(one(address)) for address in addresses]
    if not tasks:
        return []
    done, pending = await asyncio.wait(tasks, timeout=budget)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    found = [
        task.result()
        for task in done
        if not task.cancelled() and task.exception() is None and task.result() is not None
    ]
    return sorted(found, key=lambda answer: ipaddress.ip_address(answer.address))


def look(
    *,
    port: int = PORT,
    networks: Callable[[], tuple[list[str], str]] | None = None,
    probe: Probe | None = None,
) -> dict:
    """The admin's look: what answered, and where it looked. Blocks: run it in a thread."""
    if not _looks.check("look"):
        raise TooSoon
    try:
        interfaces, mode = (networks or host_networks)()
    except Exception as exc:  # noqa: BLE001 - no networks is an answer
        log.warning("freekiosk_look_networks_failed", error=type(exc).__name__)
        interfaces, mode = [], "unknown"
    nets, addresses = plan(interfaces)
    found = asyncio.run(look_on(addresses, port=port, probe=probe)) if addresses else []
    log.info("freekiosk_look", networks=len(nets), addresses=len(addresses), found=len(found))
    return {
        "found": [asdict(answer) for answer in found],
        "subnets": [str(net) for net in nets],
        "port": port,
        "bridge": mode == "bridge" and not nets,
    }
