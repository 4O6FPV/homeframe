"""Find the server again when its address has changed — FR-HA-8's sibling, #94.

The agent's `server_url` is bootstrap: without it the machine cannot ask the
server anything, so it lives in the device's own config (ENDPOINT-CONTRACT.md).
But bootstrap is a *hint*, not a promise — a DHCP lease expires, a box is
rebuilt on a new address — and until now a moved server meant three Pis logging
`server_unreachable` forever while someone SSH'd around editing toml files,
which is precisely the ritual the contract exists to abolish.

So the server announces itself as `_homeframe._tcp` over mDNS — and as
`_hadash._tcp`, the name the project had, for agents installed before the
rename — from a small host-networked service (a bridge-networked container
cannot multicast to the LAN), and the agent browses for it, the new name
first and then the old one (a server that predates the rename announces only
that) — but only once the address
it was given has *stopped answering*. Discovery never overrides a working
configuration: a second Homeframe server appearing on the network must not be
able to steal panels whose server is healthy.

Shells out to `avahi-browse` rather than speaking mDNS itself: every panel
already runs avahi-daemon (Pi OS ships it), the binary is present on all three,
and a second multicast listener contending with avahi for port 5353 is a
failure mode this codebase does not need. Absence is handled: no avahi, no
discovery, and the agent keeps retrying its configured URL exactly as before.

**A candidate must prove it is ours before it is adopted.** The first version
of this module reasoned the other way round — "the agent still authenticates
with its device token, so the worst a rogue can do is receive requests it
cannot answer" — and that is exactly backwards: the requests it receives
*carry the token*, and the homing tick then hands the browser a URL with the
token in it. So adoption now demands a proof only the real server can give:
the agent sends a fresh nonce to `GET /api/agent/identity` and expects
HMAC-SHA256(shared secret, nonce + newline + the candidate's own address).
The secret is per install (`adminctl discovery-secret`, written into the toml
by install.sh); an agent that has none does not browse at all — fail closed,
and say so once per boot.

**Across networks.** mDNS stays on the network it is spoken on, so a screen on
one subnet never hears a server on another. Two things reach across, and both
only ever add *candidates* (each still has to answer /healthz and then prove
itself, by the secret here or by the setup key in setup.py):

- a relayed announcement: an adopted screen (relay.py) or Home Assistant
  announces `_homeframe._tcp` on its own network with `relay=1` and the
  server's real address in `url=`. `parse_records` takes that URL rather than
  the announcer's own address and port, and only when it is an http(s) URL
  with a plain host (`normalise`);
- the names a house usually gives the server (`named_servers`): `homeframe`
  under each DNS search domain, `homeframe` and `homeframe.local`, asked of the
  ordinary resolver, kept only when they resolve to a private address. No
  network is scanned.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import subprocess  # nosec B404 - fixed argv, no shell, see _browse
import threading
import time
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from hadash_agent.logging import get_logger

log = get_logger(__name__)

SERVICE_TYPE = "_homeframe._tcp"
#: The name the project had. Servers from before the rename announce only this.
LEGACY_SERVICE_TYPE = "_hadash._tcp"
SERVICE_TYPES = (SERVICE_TYPE, LEGACY_SERVICE_TYPE)

#: Consecutive failures before the agent starts looking. One blip is a switch
#: rebooting; a streak is a server that has genuinely moved or died, and
#: browsing on every failure would multicast-spam the LAN during an outage.
UNREACHABLE_BEFORE_DISCOVERY = 5

# Said once per process: an agent with no secret is a deliberate (if
# unfinished) configuration, not a fault to repeat every failed report.
_warned_no_secret = False


#: The port a server listens on unless told otherwise (docker-compose.yml):
#: what a name found by DNS is tried on.
CONVENTIONAL_PORT = 8080
#: What a house usually calls the server.
CONVENTIONAL_NAME = "homeframe"
#: At most this many announcements are read from one browse.
MAX_RECORDS = 32


def normalise(address: str) -> str | None:
    """What a person typed, or an announcement carried, as a server URL:
    `homeframe.local`, `192.0.2.5:8080` or a full http(s) URL. None when it is
    not one."""
    text = (address or "").strip()
    if not text:
        return None
    if "://" not in text:
        text = "http://" + text
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if parts.username or parts.password or parts.query or parts.fragment:
        return None
    if not all(ch.isascii() and (ch.isalnum() or ch in ".-") for ch in parts.hostname):
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname + (f":{port}" if port else "")
    path = parts.path.rstrip("/")
    if not all(ch.isascii() and (ch.isalnum() or ch in "._~/-") for ch in path):
        return None
    url = f"{parts.scheme}://{host}{path}"
    return url if len(url) <= 200 else None  # the server takes no longer


def usable_address(address: str) -> bool:
    """A server's advertised address worth trying: not loopback, link-local,
    unspecified or multicast (an advert for those is a mistake or a trick)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast)


def _numeric(host: str) -> bool:
    """Whether a resolver would read `host` as a number rather than a name
    (`2130706433` and `0x7f.1` are both 127.0.0.1 to inet_aton)."""
    last = host.rstrip(".").rsplit(".", 1)[-1].lower()
    return last.isdigit() or last.startswith("0x")


def announced_url(value: str) -> str | None:
    """The `url=` of a relayed announcement as a server URL, or None.

    Anybody on the network can announce anything, so this is the strict end:
    an http(s) URL with a plain host (`normalise`: no credentials, query or
    fragment), never this machine (`localhost`, a loopback, link-local or
    multicast address), and never a number dressed as a name. What passes is
    still only a candidate.
    """
    if "\\" in value or "://" not in value:
        return None
    url = normalise(value)
    if url is None or url != value.rstrip("/"):
        return None  # it was not already in the one shape this side writes
    host = (urlsplit(url).hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return None
    if _numeric(host):
        return url if usable_address(host) else None
    return url


_TXT_ENTRY = re.compile(r'"((?:[^"\\]|\\.)*)"')
_ESCAPE = re.compile(r"\\(\d{3}|.)")


def _unescape(text: str) -> str:
    """avahi's `\\DDD` (decimal) and `\\x` escapes, as printable text."""

    def put(match: re.Match[str]) -> str:
        found = match.group(1)
        if len(found) == 3:
            return chr(int(found)) if int(found) < 256 else ""
        return found

    raw = _ESCAPE.sub(put, text)
    with_bytes = raw.encode("latin-1", "ignore").decode("utf-8", "replace")
    return "".join(ch for ch in with_bytes if ch.isprintable() and ch != "\ufffd")


def parse_txt(field: str) -> dict[str, str]:
    """The TXT record as avahi-browse prints it (`"k=v" "k2=v2"`), raw: the
    first of each key wins (DNS-SD's rule), keys lower-cased."""
    found: dict[str, str] = {}
    for entry in _TXT_ENTRY.findall(field)[:16]:
        key, sep, value = entry.partition("=")
        key = key.strip().lower()
        if sep and key and key not in found:
            found[key] = value
    return found


def parse_records(output: str) -> list[dict[str, Any]]:
    """Candidates from `avahi-browse --parsable --resolve` output:
    {name, url}, and `relay: True` for one announced on the server's behalf.

    One record per line, semicolon-separated; only `=` lines are *resolved*
    (they carry an address and port — `+` lines are sightings without one):

        =;eth0;IPv4;Homeframe on host;_homeframe._tcp;local;host.local;192.0.2.71;8080;"..."

    IPv6 records are skipped: the panels reach the server over IPv4 today, and
    a bracketed-IPv6 URL is a second code path with zero users.

    A record with `relay=1` (relay.py, the Home Assistant integration) is not
    at its own address: the server is at its `url=`. One whose URL is missing
    or not acceptable (`announced_url`) is dropped, never read as the
    announcer's address. Each URL once, the first sighting's name kept, except
    that a direct sighting takes the place of a relayed one.
    """
    found: dict[str, dict[str, Any]] = {}
    for line in output.splitlines():
        parts = line.split(";")
        if len(parts) < 9 or parts[0] != "=" or parts[2] != "IPv4":
            continue
        txt = parse_txt(";".join(parts[9:]))
        relayed = "relay" in txt or "url" in txt
        if relayed:
            url = announced_url(txt.get("url", ""))
            if url is None or txt.get("relay") != "1":
                continue
            name = _unescape(txt.get("name", "")).strip() or "Homeframe"
        else:
            address, port = parts[7], parts[8]
            if not usable_address(address) or not port.isdigit() or not 0 < int(port) < 65536:
                continue
            url = f"http://{address}:{int(port)}"
            name = _unescape(parts[3]).strip() or parts[6]
        known = found.get(url)
        if known is not None and not (known.get("relay") and not relayed):
            continue
        if known is None and len(found) >= MAX_RECORDS:
            continue
        entry: dict[str, Any] = {"name": name[:63], "url": url}
        if relayed:
            entry["relay"] = True
        if known is not None:
            found[url].clear()
            found[url].update(entry)
        else:
            found[url] = entry
    return list(found.values())


def parse_avahi_browse(output: str) -> list[str]:
    """Candidate base URLs from `avahi-browse --parsable` output (`parse_records`)."""
    return [record["url"] for record in parse_records(output)]


# --- the same server, seen several ways --------------------------------------------


def resolve_ipv4(host: str, timeout: float = 3.0) -> str | None:
    """The first IPv4 address the system resolver has for `host`, or None.
    On a thread of its own: getaddrinfo has no timeout, and a resolver that
    does not answer must not hold the caller."""
    if not host:
        return None
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        pass
    if _numeric(host):
        return None
    answer: list[str] = []

    def ask() -> None:
        try:
            infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            return
        if infos:
            answer.append(str(infos[0][4][0]))

    worker = threading.Thread(target=ask, name="resolve", daemon=True)
    worker.start()
    worker.join(timeout)
    return answer[0] if answer else None


def _where(url: str, resolve: Callable[[str], str | None]) -> tuple[str, int, str]:
    """Where `url` leads: (address, port, path). Two URLs with the same answer
    are the same server, whatever they call it."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    port = port or (443 if parts.scheme == "https" else 80)
    return resolve(host) or host, port, parts.path.rstrip("/")


def merge_servers(
    found: Iterable[dict[str, Any]], resolve: Callable[[str], str | None] = resolve_ipv4
) -> list[dict[str, Any]]:
    """`found` with each server once: seen directly, through several relays
    and by a name, it is one choice on the screen, not four. A direct sighting
    is kept before a relayed one, and a relayed one before a name."""

    def rank(entry: dict[str, Any]) -> int:
        return 2 if entry.get("named") else 1 if entry.get("relay") else 0

    kept: dict[tuple[str, int, str], dict[str, Any]] = {}
    for entry in sorted(found, key=rank):  # stable: the order within each kind stays
        kept.setdefault(_where(entry["url"], resolve), entry)
    return list(kept.values())


# --- by name, when no announcement reaches this network ----------------------------

_LABELS = re.compile(r"^(?=.{1,200}$)[a-z0-9]([a-z0-9-]{0,62})(\.[a-z0-9]([a-z0-9-]{0,62}))*$")


def search_domains(resolv_conf: Path | str = "/etc/resolv.conf") -> list[str]:
    """The DNS search domains this network handed out (DHCP writes them)."""
    try:
        lines = Path(resolv_conf).read_text(errors="replace").splitlines()
    except OSError:
        return []
    domains: list[str] = []
    for line in lines:
        fields = line.split()
        if len(fields) < 2 or fields[0] not in ("search", "domain"):
            continue
        for domain in fields[1:]:
            domain = domain.strip(".").lower()
            if domain not in domains and domain != "local" and _LABELS.match(domain):
                domains.append(domain)
    return domains[:4]


def conventional_names(domains: Iterable[str]) -> list[str]:
    """The names to ask for, the most exact first."""
    names = [f"{CONVENTIONAL_NAME}.{domain}" for domain in domains]
    return [*names, CONVENTIONAL_NAME, f"{CONVENTIONAL_NAME}.local"]


def named_servers(
    *,
    domains: Callable[[], list[str]] = search_domains,
    resolve: Callable[[str], str | None] = resolve_ipv4,
    timeout: float = 4.0,
) -> list[dict[str, Any]]:
    """{name, url, named} for each conventional name that resolves to a
    private address, on the conventional port. Nothing is connected to here
    (the caller checks /healthz), and no address is guessed: only names are
    asked, all at once, for at most `timeout` seconds in all.

    Private addresses only: a resolver that answers every unknown name with
    some web server of its own must not become "the only Homeframe found".
    """
    names = conventional_names(domains())
    answers: dict[str, str | None] = {}

    def ask(name: str) -> None:
        answers[name] = resolve(name)

    workers = [threading.Thread(target=ask, args=(n,), name="names", daemon=True) for n in names]
    for worker in workers:
        worker.start()
    deadline = time.monotonic() + timeout
    for worker in workers:
        worker.join(max(0.0, deadline - time.monotonic()))
    found = []
    for name in names:
        address = answers.get(name)
        try:
            private = bool(address) and ipaddress.ip_address(address).is_private
        except ValueError:
            private = False
        if private and usable_address(address or ""):
            found.append({"name": name, "url": f"http://{name}:{CONVENTIONAL_PORT}", "named": True})
    return found


def _browse(timeout: float) -> str:
    """Resolved records for both names, the new one's first.

    Concatenated rather than merged: `parse_avahi_browse` keeps the first
    sighting of each URL, so a server announcing both names is one candidate,
    tried in the order the new name found it.
    """
    return "".join(_browse_one(service, timeout) for service in SERVICE_TYPES)


def _browse_one(service: str, timeout: float) -> str:
    try:
        result = subprocess.run(  # nosec B603 - fixed argv, no user input
            ["avahi-browse", "--parsable", "--resolve", "--terminate", service],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,  # a non-zero exit still may have printed records
        )
        return result.stdout or ""
    except FileNotFoundError:
        # No avahi on this machine. Not an error: discovery is an upgrade to
        # the retry loop, never a requirement of it.
        return ""
    except (subprocess.TimeoutExpired, OSError) as exc:
        log.debug("avahi_browse_failed", error=str(exc))
        return ""


def _healthy(url: str, timeout: float) -> bool:
    try:
        with urllib.request.urlopen(  # nosec B310 - scheme is ours, above
            f"{url}/healthz", timeout=timeout
        ) as response:
            body = json.loads(response.read().decode("utf-8"))
        return body.get("status") == "ok"
    except Exception:  # noqa: BLE001 - any failure means "not this one"
        return False


def expected_proof(secret: str, nonce: str, host: str) -> str:
    """What the real server answers: kept in lockstep with backend
    `homeframe.core.discovery.proof`."""
    return hmac.new(
        secret.encode(), f"{nonce}\n{host}".encode(), hashlib.sha256
    ).hexdigest()


def _prove(
    url: str,
    timeout: float,
    secret: str,
    *,
    fetch: Callable = urllib.request.urlopen,
) -> bool:
    """Whether the host at `url` holds the shared secret.

    The proof is bound to the address *we* reached — `urlsplit(url).netloc`,
    which is the Host header this request carries — so a candidate that
    relays the nonce to the real server gets back a proof over the real
    server's address, and it does not verify here. Any transport failure is
    "not this one"; a well-formed wrong answer is a rejection worth a line,
    because that is the rogue the whole exchange exists to catch.
    """
    nonce = secrets.token_hex(16)
    host = urlsplit(url).netloc
    try:
        with fetch(  # nosec B310 - scheme is ours, from parse_avahi_browse
            f"{url}/api/agent/identity?nonce={nonce}", timeout=timeout
        ) as response:
            body = json.loads(response.read().decode("utf-8"))
        given = body.get("proof") if isinstance(body, dict) else None
    except Exception as exc:  # noqa: BLE001 - any failure means "not this one"
        log.debug("discovery_candidate_unanswered", url=url, error=str(exc)[:120])
        return False
    if not isinstance(given, str) or not hmac.compare_digest(
        given, expected_proof(secret, nonce, host)
    ):
        log.warning(
            "discovery_candidate_rejected",
            url=url,
            hint="answered mDNS and /api/agent/identity but could not prove "
            "the shared secret over its own address",
        )
        return False
    return True


def discover_server(
    *,
    current_url: str,
    secret: str | None,
    timeout: float = 5.0,
    browse: Callable[[float], str] = _browse,
    healthy: Callable[[str, float], bool] = _healthy,
    prove: Callable[[str, float, str], bool] = _prove,
    named: Callable[[], list[dict[str, Any]]] | None = None,
) -> str | None:
    """A proven base URL for the server, or None to keep retrying the old one.

    Fails closed without a secret: no browsing, no adoption, one warning per
    process saying how to finish the configuration. With one, the current
    URL is tried *first* — if it answers, nothing moves, whatever mDNS says
    — and each candidate must prove the secret over its own address before
    it is returned. A relayed announcement's URL and the conventional names
    (`named`, by default `named_servers`) are candidates like any other: the
    proof decides.
    """
    global _warned_no_secret
    if not secret:
        if not _warned_no_secret:
            _warned_no_secret = True
            log.warning(
                "discovery_disabled_no_secret",
                hint="set server.discovery_secret in /etc/hadash-agent.toml "
                "(docker exec homeframe python -m homeframe.adminctl "
                "discovery-secret); until then a moved server is not found",
            )
        return None

    if healthy(current_url, timeout):
        return None

    candidates = parse_avahi_browse(browse(timeout))
    for entry in (named_servers if named is None else named)():
        if entry["url"] not in candidates:
            candidates.append(entry["url"])
    for candidate in candidates:
        if candidate == current_url:
            continue
        if prove(candidate, timeout, secret):
            log.warning("server_discovered", url=candidate, was=current_url)
            return candidate
    return None


def load_adopted(state_dir: Path) -> str | None:
    """The URL a previous run discovered, surviving an agent restart.

    Cached beside the policy cache rather than written into the toml: the
    config file is root-owned bootstrap, and the discovered address is runtime
    state that must be able to change again without a shell.
    """
    try:
        return (state_dir / "server_url").read_text().strip() or None
    except OSError:
        return None


def save_adopted(state_dir: Path, url: str) -> None:
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "server_url").write_text(url + "\n")
    except OSError as exc:
        log.warning("server_url_cache_failed", error=str(exc))


def clear_adopted(state_dir: Path) -> None:
    """Forget a discovered address, so the next boot starts from the toml."""
    try:
        (state_dir / "server_url").unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.warning("server_url_cache_clear_failed", error=str(exc))
