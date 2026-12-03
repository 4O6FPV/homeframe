"""Opening the server's ports before anything starts.

`python -m homeframe` binds every listening socket here first (the web port,
the add-on's ingress port, the TVs' port) and only then starts the app on
them. A port another program holds is found before the app has started
anything, so a busy port never leaves a half-started process behind.

What happens on a busy port depends on who chose it:

- As the Home Assistant app (add-on), Home Assistant gave the port, and on the
  host's network another app may already hold it: Music Assistant's web UI is
  8095, our default. Refusing to start would only crash-loop. So the web and
  TV ports move to a free one instead, and stay put across restarts: the port
  chosen last time (remembered in the data dir, `PORTS_FILE`), else the first
  free one of a short fixed list (`WEB_NEARBY`, `TV_NEARBY`), else any free
  port. Each move is logged (`web_port_in_use`, `tv_port_in_use`) and shown on
  the admin's home page (`notices`, `GET /api/server/ports`). The ingress port
  is the Supervisor's to choose: when it is busy the server runs without it.
- Anywhere else (Docker, source) the owner chose the port: a busy one stops
  the server with one line naming the port and the setting that changes it.

When the wanted port is free nothing is different from before: that is the
port, and nothing is written or shown.
"""

from __future__ import annotations

import contextlib
import errno
import json
import socket
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from homeframe.core.logging import get_logger

log = get_logger(__name__)

PORTS_FILE = "listen-ports.json"
# Tried, in order, after the remembered port. Clear of the common Home
# Assistant apps' ports (Music Assistant 8095, Jellyfin 8096, UniFi 8080/8443).
WEB_NEARBY = tuple(range(8541, 8549))
TV_NEARBY = tuple(range(8521, 8529))
WHERE = "the Homeframe app's Configuration → Network in Home Assistant"

Bind = Callable[[str, int], socket.socket]


class PortInUse(Exception):  # noqa: N818 - reads as what happened
    def __init__(self, port: int, setting: str) -> None:
        super().__init__(f"port {port} is already in use")
        self.port = port
        self.setting = setting

    @property
    def hint(self) -> str:
        return (f"Port {self.port} is already in use by another program. Stop that "
                f"program or set {self.setting} to a free port.")


@dataclass(frozen=True)
class Moved:
    """A listener that could not have the port it was given."""

    listener: str  # "web", "tv" or "ingress"
    wanted: int
    port: int  # 0: not listening at all (ingress)


# This process's moves, for the admin (api/admin.py) and the TVs' address
# (tv/connection.py). Filled once, before the app starts.
moved: dict[str, Moved] = {}


def bind(host: str, port: int) -> socket.socket:
    """A TCP socket bound to host:port (0: any free port), not yet listening;
    uvicorn listens on it. OSError when the port cannot be had."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            with contextlib.suppress(OSError):
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        sock.bind((host, port))
    except OSError:
        sock.close()
        raise
    sock.set_inheritable(True)
    return sock


def _busy(exc: OSError) -> bool:
    return exc.errno == errno.EADDRINUSE


def bind_or_explain(host: str, port: int, setting: str, *, bind: Bind = bind) -> socket.socket:
    """The port the owner set, or PortInUse naming the setting to change."""
    try:
        return bind(host, port)
    except OSError as exc:
        if _busy(exc):
            raise PortInUse(port, setting) from None
        raise


def _recall(memory: Path, listener: str, wanted: int) -> int | None:
    """The port this listener moved to last time, while it still wants the same one."""
    try:
        kept = json.loads(memory.read_text()).get(listener) or {}
    except (OSError, ValueError, AttributeError):
        return None
    if kept.get("wanted") == wanted and isinstance(kept.get("port"), int):
        return kept["port"]
    return None


def _remember(memory: Path, listener: str, wanted: int, port: int) -> None:
    try:
        kept = json.loads(memory.read_text())
        if not isinstance(kept, dict):
            kept = {}
    except (OSError, ValueError):
        kept = {}
    kept[listener] = {"wanted": wanted, "port": port}
    try:
        memory.parent.mkdir(parents=True, exist_ok=True)
        memory.write_text(json.dumps(kept))
    except OSError as exc:
        log.warning("listen_ports_unwritten", error=str(exc))


def bind_or_move(host: str, wanted: int, listener: str, nearby: tuple[int, ...],
                 memory: Path, *, bind: Bind = bind) -> tuple[socket.socket, int]:
    """The wanted port, else the one remembered, else the first free of
    `nearby`, else any free port. Returns the socket and its port; a move is
    remembered in `memory` so the next start picks the same one."""
    remembered = _recall(memory, listener, wanted)
    tried: list[int] = []
    for port in (wanted, remembered, *nearby, 0):
        if port is None or port in tried:
            continue
        tried.append(port)
        try:
            sock = bind(host, port)
        except OSError as exc:
            if _busy(exc) and port != 0:
                continue
            raise
        chosen = int(sock.getsockname()[1])
        if chosen != wanted:
            _remember(memory, listener, wanted, chosen)
        return sock, chosen
    raise AssertionError("unreachable: port 0 binds or raises")  # pragma: no cover


def open_listeners(settings: Any, *, as_addon: bool, bind: Bind = bind) -> dict[str, socket.socket]:
    """Bind every port this server listens on: {"web": ..., "ingress": ...,
    "tv": ...} (the last two when set). As the add-on, a busy web or TV port
    moves and `settings` is updated to the port opened; elsewhere a busy port
    raises PortInUse (nothing is left open)."""
    moved.clear()
    opened: dict[str, socket.socket] = {}
    host = settings.host
    memory = Path(settings.data_dir) / PORTS_FILE
    try:
        if as_addon:
            opened["web"], port = bind_or_move(host, settings.port, "web", WEB_NEARBY, memory,
                                               bind=bind)
            if port != settings.port:
                moved["web"] = Moved("web", settings.port, port)
                log.warning("web_port_in_use", wanted=settings.port, port=port,
                            hint=f"Port {settings.port} is used by another app (Music Assistant "
                                 f"uses 8095), so screens use {port}. To choose the port, set "
                                 f"it under {WHERE}.")
                settings.port = port
        else:
            opened["web"] = bind_or_explain(host, settings.port, "HOMEFRAME_PORT", bind=bind)
        if as_addon and getattr(settings, "ingress_port", 0):
            try:
                opened["ingress"] = bind(host, settings.ingress_port)
            except OSError as exc:
                if not _busy(exc):
                    raise
                # The Supervisor chose it and proxies to it: no other port helps.
                moved["ingress"] = Moved("ingress", settings.ingress_port, 0)
                log.warning("ingress_port_in_use", wanted=settings.ingress_port,
                            hint="The admin inside Home Assistant is unavailable until the "
                                 f"app restarts; open it at port {settings.port} meanwhile.")
                settings.ingress_port = 0
        if settings.tv_port:
            if as_addon:
                opened["tv"], port = bind_or_move(host, settings.tv_port, "tv", TV_NEARBY, memory,
                                                  bind=bind)
                if port != settings.tv_port:
                    moved["tv"] = Moved("tv", settings.tv_port, port)
                    log.warning("tv_port_in_use", wanted=settings.tv_port, port=port,
                                hint=f"TVs use {port}; TVs set up before find it on the "
                                     f"network. To choose the port, set it under {WHERE}.")
                    settings.tv_port = port
            else:
                opened["tv"] = bind_or_explain(host, settings.tv_port, "HOMEFRAME_TV_PORT",
                                               bind=bind)
    except BaseException:
        for sock in opened.values():
            sock.close()
        raise
    return opened


def notices() -> list[dict[str, Any]]:
    """The moves, worded for the admin's home page."""
    out = []
    for item in moved.values():
        if item.listener == "web":
            title = f"Port {item.wanted} was in use, so screens use {item.port}"
            detail = (f"Another app has port {item.wanted}. Screens and links use {item.port} "
                      f"from now on. To choose the port, change it under {WHERE}.")
        elif item.listener == "tv":
            title = f"TV port {item.wanted} was in use, so TVs use {item.port}"
            detail = (f"Another app has port {item.wanted}. TVs set up before look for the new "
                      "port on the network and reconnect within a few minutes; set up again "
                      f"any that don't. To choose the port, change it under {WHERE}.")
        else:
            title = "The admin inside Home Assistant is unavailable"
            detail = (f"Port {item.wanted}, which Home Assistant picked for it, was in use. "
                      "Restart the app to get another one.")
        out.append({**asdict(item), "title": title, "detail": detail})
    return out


def follow_tv_move(url: str) -> str:
    """A saved TV address on the TV port that moved, on the port opened instead
    (so the TVs the server tells its address keep reaching it)."""
    item = moved.get("tv")
    if not (url and item):
        return url
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return url
    if port != item.wanted or not parts.hostname:
        return url
    host = parts.netloc.rsplit(":", 1)[0]
    return urlunsplit(parts._replace(netloc=f"{host}:{item.port}"))
