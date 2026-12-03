"""Running as the Home Assistant add-on: listen where Home Assistant says.

The add-on runs on the host's network, so the `ports` in addon/config.yaml are
not mappings Docker makes: they are what the owner sets under the add-on's
Network tab, and the server has to listen on those itself. The Supervisor
tells an add-on its own settings (`GET /addons/self/info`, `network`: the
container port as named in config.yaml → the host port chosen, or null when
the owner turned it off). Read once at start, before the servers bind:

- the web port (screens and the admin) — the add-on's Web UI link and its
  watchdog follow the same setting, so all three agree;
- the TVs' port, or none (the TV listener stays closed);
- what the server announces on the network, and the port the image's
  healthcheck asks (written to `PORT_FILE`).

Another app may already hold the web or TV port (Music Assistant's web UI is
8095, the default here): homeframe/listen.py then opens a free one instead,
and `publish` is called again with it.

Outside the add-on (no SUPERVISOR_TOKEN) nothing here runs.
"""

from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

SELF_INFO = "http://supervisor/addons/self/info"
# Container ports as addon/config.yaml names them.
WEB = "8080/tcp"
TV = "8520/tcp"
PORT_FILE = Path("/tmp/homeframe.port")  # noqa: S108 - the healthcheck reads it


def _fetch(token: str) -> dict[str, Any]:
    request = urllib.request.Request(  # noqa: S310 - a fixed http://supervisor URL
        SELF_INFO, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - fixed URL
        return json.load(response)


def ports(info: dict[str, Any]) -> tuple[int | None, int | None, bool]:
    """(web port, TV port, whether the TV port is named at all) from
    `/addons/self/info`. A port the owner cleared is None."""
    network = (info.get("data") or {}).get("network") or {}

    def port(key: str) -> int | None:
        value = network.get(key)
        return int(value) if value else None

    return port(WEB), port(TV), TV in network


def ingress_port(info: dict[str, Any]) -> int:
    """The port Home Assistant's ingress reaches the admin on (`ingress_port`
    in `/addons/self/info`; config.yaml's `ingress_port: 0` lets the
    Supervisor choose a free one on the host), or 0."""
    data = info.get("data") or {}
    if not data.get("ingress"):
        return 0
    try:
        return int(data.get("ingress_port") or 0)
    except (TypeError, ValueError):
        return 0


def apply(settings: Any, *, fetch: Callable[[str], dict[str, Any]] = _fetch,
          port_file: Path = PORT_FILE) -> None:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return
    try:
        info = fetch(token)
        web, tv, tv_named = ports(info)
        if hasattr(settings, "ingress_port"):
            settings.ingress_port = ingress_port(info)
    except Exception as exc:  # noqa: BLE001 - the defaults still serve
        log.warning("addon_ports_unread", error=str(exc))
        web, tv, tv_named = None, None, False
    if web:
        settings.port = web
    if tv_named:
        settings.tv_port = tv or 0
    publish(settings, port_file=port_file)
    log.info("addon_ports", web=settings.port, tv=settings.tv_port or None,
             ingress=getattr(settings, "ingress_port", 0) or None)


def active() -> bool:
    """Running as the Home Assistant add-on."""
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


def publish(settings: Any, *, port_file: Path = PORT_FILE) -> None:
    """Tell the announcer and the healthcheck the ports: again after
    homeframe/listen.py has opened them, when one had to move."""
    os.environ["HOMEFRAME_ANNOUNCE_PORT"] = str(settings.port)
    os.environ["HOMEFRAME_ANNOUNCE_TV_PORT"] = str(settings.tv_port or 0)
    try:
        port_file.write_text(str(settings.port))
    except OSError as exc:
        log.warning("addon_port_file_unwritten", error=str(exc))


# --- offering the integration to Home Assistant ------------------------------
#
# As an add-on, Homeframe tells the Supervisor how Home Assistant reaches it,
# with an integration token (POST /discovery, service "homeframe" — listed under
# `discovery` in addon/config.yaml). Home Assistant then shows the Homeframe
# integration as discovered and sets it up with one press: nobody makes a
# token and pastes it. The token is an ordinary integration token, named so in
# the admin's list and revocable there; its plaintext is kept in the encrypted
# secret store so the same one is offered again after a restart, and a revoked
# one is replaced (and Home Assistant's entry updated) on the next start.

DISCOVERY = "http://supervisor/discovery"
NETWORK_INFO = "http://supervisor/network/info"
TOKEN_SECRET = "addon_integration_token"  # noqa: S105 - a key name, not a secret
TOKEN_NAME = "Home Assistant (add-on)"  # noqa: S105 - a label


def _supervisor(
    method: str, url: str, token: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(  # noqa: S310 - fixed http://supervisor URLs
        url, data=data, method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - fixed URL
        return json.load(response)


def host_address(info: dict[str, Any]) -> str:
    """The host's own address from `/network/info`, as Home Assistant's
    devices and links should use it; 127.0.0.1 when none is known (Home
    Assistant shares the host's network with this add-on)."""
    for iface in (info.get("data") or {}).get("interfaces") or []:
        if not iface.get("primary"):
            continue
        for address in ((iface.get("ipv4") or {}).get("address") or []):
            ip = str(address).split("/")[0]
            if ip:
                return ip
    return "127.0.0.1"


def integration_token(secrets: Any, tokens: Any) -> str:
    """The add-on's integration token: the kept one while it is still live,
    else a new one (made, kept, and listed in the admin as TOKEN_NAME)."""
    kept = secrets.get(TOKEN_SECRET)
    if kept and tokens.authenticate(kept) is not None:
        return kept
    _, plaintext = tokens.create(TOKEN_NAME, created_by="add-on")
    secrets.set(TOKEN_SECRET, plaintext)
    return plaintext


def offer_integration(secrets: Any, tokens: Any, port: int, *,
                      call: Callable[..., dict[str, Any]] = _supervisor) -> bool:
    """Tell the Supervisor how Home Assistant reaches this server. Outside the
    add-on, or when the Supervisor says no, nothing happens (the integration
    can still be added by hand with a token)."""
    supervisor = os.environ.get("SUPERVISOR_TOKEN")
    if not supervisor:
        return False
    try:
        host = host_address(call("GET", NETWORK_INFO, supervisor))
    except Exception as exc:  # noqa: BLE001 - discovery is a convenience
        log.info("addon_network_unread", error=str(exc))
        host = "127.0.0.1"
    token = integration_token(secrets, tokens)
    try:
        call("POST", DISCOVERY, supervisor,
             {"service": "homeframe", "config": {"host": host, "port": port, "token": token}})
    except Exception as exc:  # noqa: BLE001
        log.warning("addon_discovery_failed", error=str(exc))
        return False
    log.info("addon_discovery_offered", host=host, port=port)
    return True
