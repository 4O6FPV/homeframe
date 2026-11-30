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
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import subprocess  # nosec B404 - fixed argv, no shell, see _browse
import urllib.request
from collections.abc import Callable
from pathlib import Path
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


def parse_avahi_browse(output: str) -> list[str]:
    """Candidate base URLs from `avahi-browse --parsable` output.

    The parsable format is one record per line, semicolon-separated; only
    `=` lines are *resolved* (they carry an address and port — `+` lines are
    sightings without one):

        =;eth0;IPv4;Homeframe on host;_homeframe._tcp;local;host.local;192.0.2.71;8080;"..."

    IPv6 records are skipped: the panels reach the server over IPv4 today, and
    a bracketed-IPv6 URL is a second code path with zero users.
    """
    candidates: list[str] = []
    for line in output.splitlines():
        parts = line.split(";")
        if len(parts) < 9 or parts[0] != "=" or parts[2] != "IPv4":
            continue
        address, port = parts[7], parts[8]
        if not address or not port.isdigit():
            continue
        url = f"http://{address}:{port}"
        if url not in candidates:
            candidates.append(url)
    return candidates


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
) -> str | None:
    """A proven base URL for the server, or None to keep retrying the old one.

    Fails closed without a secret: no browsing, no adoption, one warning per
    process saying how to finish the configuration. With one, the current
    URL is tried *first* — if it answers, nothing moves, whatever mDNS says
    — and each candidate must prove the secret over its own address before
    it is returned.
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

    for candidate in parse_avahi_browse(browse(timeout)):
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
