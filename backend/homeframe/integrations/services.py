"""The services Homeframe connects to by address and key, each answering
`integration_status()` from the state it already keeps, and `check()`: one
live request, only when someone presses Test (docs/INTEGRATIONS.md).

Nothing here polls. Frigate, Seerr, Immich and Music Assistant are already
asked every five minutes (core/reprobe.py), which writes the status board;
their Test runs that same probe now. Home Assistant and MQTT keep a socket
whose state is the answer. Plex says how its last library read went; Mealie
keeps nothing, so until a Test it is "set up, not checked yet".

Calendars, weather and shared albums are in sources.py.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import httpx

from homeframe.core.logging import get_logger
from homeframe.integrations.model import (
    IntegrationStatus,
    Memory,
    Problem,
    host_of,
    off,
    problem_of,
)

log = get_logger(__name__)

#: A Test's own requests (the version reads); the probes keep their timeouts.
CHECK_TIMEOUT = 10.0


class Integration:
    """One service. Subclasses fill in what differs."""

    id = ""
    name = ""
    #: What its login is called in "... rejected the API key": api_key, token, login.
    credential = "api_key"
    #: Where it is fixed in the admin (a hash; Settings -> Connections' section).
    fix = "#/settings"
    help = ""
    #: The status board key the re-probe writes, if any (core/reprobe.py).
    board = ""
    #: Whether Test asks the service itself (False: it re-reads what is kept).
    live = True

    def set_up(self, ctx: Any) -> bool:
        raise NotImplementedError

    def address(self, ctx: Any) -> str:
        return ""

    def secrets(self, ctx: Any) -> tuple[str, ...]:
        return ()

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        """The status from what the server already holds (set up only)."""
        return IntegrationStatus("unknown")

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        """The live check; None to fall back to `kept` afterwards."""
        return None

    # --- the common interface ----------------------------------------------

    def integration_status(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        if not self.set_up(ctx):
            return off()
        found = self.kept(ctx, memory)
        if found.version:
            memory.heard(self.id, found.version)
        elif memory.versions.get(self.id):
            # The last version it was heard to run (kept across restarts).
            found = found.with_(version=memory.versions[self.id])
        checked = memory.checks.get(self.id)
        if checked is not None:
            found = found.with_(checked_at=checked.checked_at)
        if found.since is None:
            found = found.with_(since=memory.since(self.id, found.state))
        else:
            memory.since(self.id, found.state)
        return found.with_(host=found.host or host_of(self.address(ctx)))

    async def check(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        if not self.set_up(ctx):
            return off()
        try:
            probed = await self.probe(ctx)
        except Exception as exc:  # noqa: BLE001 - a Test always answers
            log.warning("integration_check_failed", integration=self.id, error=type(exc).__name__)
            probed = IntegrationStatus("problem", problem_of(str(exc), secrets=self.secrets(ctx)))
        if probed is not None:
            memory.checked(self.id, probed)
        else:
            memory.checked(self.id, IntegrationStatus("unknown"))
        return self.integration_status(ctx, memory)


def from_board(ctx: Any, key: str, secrets: tuple[str, ...] = ()) -> IntegrationStatus | None:
    """The re-probe's answer on the status board, as a status."""
    board = getattr(ctx, "status", None)
    found = board.get(key) if board is not None else None
    if found is None or found.state == "off":
        return None
    pushed = board.pushed(key) if hasattr(board, "pushed") else None
    since = pushed.since if pushed is not None and pushed.state == found.state else None
    if found.state == "ok":
        return IntegrationStatus("ok", since=since)
    return IntegrationStatus("problem", problem_of(found.message, secrets=secrets), since=since)


def _last_check(memory: Memory, key: str) -> IntegrationStatus | None:
    found = memory.checks.get(key)
    return found if found is not None and found.state != "unknown" else None


# --- Home Assistant and MQTT: a socket's own state ---------------------------


class HomeAssistant(Integration):
    id, name, credential, help = "home_assistant", "Home Assistant", "token", "home-assistant"
    fix = "#/settings/connection-ha"
    board = "home_assistant"

    def set_up(self, ctx: Any) -> bool:
        return bool(ctx.ha_config.is_configured)

    def address(self, ctx: Any) -> str:
        connection = ctx.ha_config.get()
        return connection.base_url if connection is not None else ""

    def secrets(self, ctx: Any) -> tuple[str, ...]:
        return (ctx.ha_config.get_token() or "",)

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        info = ctx.ha.info()
        version = info.ha_version or ""
        if info.connected:
            board = ctx.status.get(self.board) if getattr(ctx, "status", None) else None
            if board is not None and board.state == "degraded":
                return IntegrationStatus("problem", Problem("not_admin"), info.since, version)
            return IntegrationStatus("ok", since=info.since, version=version)
        if str(info.state) == "auth_failed":
            return IntegrationStatus("problem", Problem("refused"), info.since, version)
        if info.last_error:
            problem = problem_of(info.last_error, secrets=self.secrets(ctx))
            return IntegrationStatus("problem", problem, info.since, version)
        return IntegrationStatus("unknown", since=info.since, version=version)

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        # A command on the socket that is already open: the answer is the proof.
        if not ctx.ha.is_connected:
            return None
        await asyncio.wait_for(ctx.ha.send_command("get_config"), CHECK_TIMEOUT)
        return IntegrationStatus("ok", version=ctx.ha.info().ha_version or "")


#: What a broker's CONNACK return code means (MQTT 3.1.1, section 3.2.2.3).
_CONNACK_PROBLEMS = {1: "error", 2: "error", 3: "error", 4: "refused", 5: "refused"}


def _mqtt_text(value: str) -> bytes:
    raw = value.encode("utf-8")[:65535]
    return len(raw).to_bytes(2, "big") + raw


def _mqtt_connect_packet(client_id: str, username: str | None, password: str | None) -> bytes:
    flags = 0x02  # a clean session: the broker keeps nothing of this visit
    payload = _mqtt_text(client_id)
    if username:
        flags |= 0x80
        payload += _mqtt_text(username)
        if password:
            flags |= 0x40
            payload += _mqtt_text(password)
    body = _mqtt_text("MQTT") + bytes([0x04, flags, 0x00, 0x0A]) + payload
    length, size = bytearray(), len(body)
    while True:
        size, digit = divmod(size, 128)
        length.append(digit | (0x80 if size else 0))
        if not size:
            break
    return bytes([0x10]) + bytes(length) + body


async def mqtt_handshake(
    host: str,
    port: int,
    *,
    username: str | None = None,
    password: str | None = None,
    tls: bool = False,
    timeout: float = 10.0,
) -> int | None:
    """Sign in to the broker once, on a connection of its own, and leave.

    Returns the broker's CONNACK return code (0: welcome), or None when what
    answered was not an MQTT broker. Subscribes to nothing, publishes nothing,
    and uses its own client ID, so the bridge's connection is not disturbed
    (a broker drops the older of two connections with one ID).
    """
    import secrets as _secrets
    import ssl

    context = ssl.create_default_context() if tls else None
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, port, ssl=context), timeout
    )
    try:
        writer.write(_mqtt_connect_packet(
            f"homeframe-test-{_secrets.token_hex(3)}", username, password
        ))
        await writer.drain()
        answer = await asyncio.wait_for(reader.readexactly(4), timeout)
        if answer[0] != 0x20 or answer[1] != 0x02:
            return None
        if answer[3] == 0:
            writer.write(b"\xe0\x00")  # DISCONNECT
            await writer.drain()
        return answer[3]
    except asyncio.IncompleteReadError:
        return None
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(writer.wait_closed(), 2.0)


class Mqtt(Integration):
    id, name, credential, help = "mqtt", "MQTT broker", "login", "mqtt"
    fix = "#/settings/connection-mqtt"

    def set_up(self, ctx: Any) -> bool:
        return bool(ctx.mqtt_config.is_configured)

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        connection = ctx.mqtt_config.get()
        host = f"{connection.host}:{connection.port}" if connection is not None else ""
        since = getattr(ctx.mqtt, "since", None)
        if getattr(ctx.mqtt, "connected", False):
            # A Test that failed after the connection was made says more than
            # a socket that has not noticed yet (a password changed at the
            # broker only bites at the next sign-in).
            checked = _last_check(memory, self.id)
            if (
                checked is not None and checked.state == "problem"
                and (checked.checked_at or 0) >= (since or 0)
            ):
                return checked.with_(since=None, host=host)
            return IntegrationStatus("ok", since=since, host=host)
        error = getattr(ctx.mqtt, "connect_error", None) or "not connected"
        return IntegrationStatus("problem", problem_of(error), since=since, host=host)

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        connection = ctx.mqtt_config.get()
        if connection is None:
            return None
        try:
            code = await self.handshake(
                connection.host, connection.port,
                username=connection.username,
                password=ctx.mqtt_config.get_password(),
                tls=connection.tls, timeout=CHECK_TIMEOUT,
            )
        except TimeoutError:
            return IntegrationStatus("problem", Problem("timeout"))
        except OSError:  # refused, no route, a name that does not resolve, TLS
            return IntegrationStatus("problem", Problem("no_answer"))
        if code is None:
            return IntegrationStatus("problem", Problem("not_found"))
        if code == 0:
            return IntegrationStatus("ok")
        return IntegrationStatus("problem", Problem(_CONNACK_PROBLEMS.get(code, "error")))

    #: The live sign-in; a test puts a fake here.
    handshake = staticmethod(mqtt_handshake)


# --- the services the re-probe already asks -----------------------------------


class Reprobed(Integration):
    """Frigate, Seerr, Immich, Music Assistant: the board says; Test re-probes."""

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        found = from_board(ctx, self.board, self.secrets(ctx))
        if found is not None:
            return found
        return self.unprobed(ctx)

    def unprobed(self, ctx: Any) -> IntegrationStatus:
        """Before the first re-probe round (30 s after a start)."""
        return IntegrationStatus("unknown")

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        from homeframe.core import reprobe

        result = await reprobe.PROBES[self.board](ctx) or {}
        version = await self.version(ctx, result) if result.get("ok") else ""
        if result.get("ok"):
            return IntegrationStatus("ok", version=version)
        return IntegrationStatus(
            "problem",
            problem_of(str(result.get("error") or ""), str(result.get("code") or ""),
                       self.secrets(ctx)),
        )

    async def version(self, ctx: Any, result: dict[str, Any]) -> str:
        return str(result.get("version") or "")


class Frigate(Reprobed):
    id, name, credential, help = "frigate", "Frigate", "login", "frigate"
    fix, board = "#/settings/connection-frigate", "frigate"

    def set_up(self, ctx: Any) -> bool:
        return ctx.frigate_config.get() is not None

    def address(self, ctx: Any) -> str:
        connection = ctx.frigate_config.get()
        return connection.base_url if connection is not None else ""

    def unprobed(self, ctx: Any) -> IntegrationStatus:
        return IntegrationStatus("ok" if ctx.frigate_config.get().verified else "unknown")

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        found = super().kept(ctx, memory)
        version = self._version(ctx)
        return found.with_(version=version) if version else found

    @staticmethod
    def _version(ctx: Any) -> str:
        # Frigate puts its version in /api/config, which the client keeps.
        raw = getattr(ctx.frigate, "config_raw", None)
        return str(raw.get("version") or "") if isinstance(raw, dict) else ""

    async def version(self, ctx: Any, result: dict[str, Any]) -> str:
        return self._version(ctx)


class Seerr(Reprobed):
    id, name, help = "overseerr", "Seerr", "overseerr"
    fix, board = "#/settings/connection-overseerr", "overseerr"

    def set_up(self, ctx: Any) -> bool:
        return bool(ctx.overseerr_config.is_configured)

    def address(self, ctx: Any) -> str:
        connection = ctx.overseerr_config.get()
        return connection.base_url if connection is not None else ""

    def unprobed(self, ctx: Any) -> IntegrationStatus:
        return IntegrationStatus("ok" if ctx.overseerr_config.get().verified else "unknown")

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        found = super().kept(ctx, memory)
        version = str(getattr(ctx.overseerr, "_last_version", "") or "")
        return found.with_(version=version) if version else found


class Immich(Reprobed):
    id, name, help = "immich", "Immich", "immich"
    fix, board = "#/settings/connection-immich", "immich"

    def set_up(self, ctx: Any) -> bool:
        return bool(ctx.immich_config.to_public()["configured"])

    def address(self, ctx: Any) -> str:
        return ctx.immich_config.url()

    def secrets(self, ctx: Any) -> tuple[str, ...]:
        return (ctx.immich_config.api_key() or "",)

    def unprobed(self, ctx: Any) -> IntegrationStatus:
        return IntegrationStatus("ok" if ctx.immich_config.to_public()["verified"] else "unknown")

    async def version(self, ctx: Any, result: dict[str, Any]) -> str:
        url, key = ctx.immich_config.url(), ctx.immich_config.api_key()
        try:
            async with httpx.AsyncClient(timeout=CHECK_TIMEOUT) as client:
                response = await client.get(f"{url}/api/server/version", headers={"x-api-key": key})
            body = response.json() if response.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return ""
        parts = [body.get(k) for k in ("major", "minor", "patch")] if isinstance(body, dict) else []
        if not parts or not all(isinstance(p, int) for p in parts):
            return ""
        return ".".join(str(p) for p in parts)


class MusicAssistant(Reprobed):
    id, name, credential, help = "music_assistant", "Music Assistant", "token", "music-assistant"
    fix, board = "#/settings/connection-music", "music_assistant"

    def set_up(self, ctx: Any) -> bool:
        return bool(ctx.music_config.is_configured)

    def address(self, ctx: Any) -> str:
        connection = ctx.music_config.get()
        return connection.base_url if connection is not None else ""

    def secrets(self, ctx: Any) -> tuple[str, ...]:
        return (ctx.music_config.get_token() or "",)

    def unprobed(self, ctx: Any) -> IntegrationStatus:
        return IntegrationStatus("ok" if ctx.music_config.get().verified else "unknown")

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        found = super().kept(ctx, memory)
        version = str(ctx.music.server_info.get("server_version") or "")
        return found.with_(version=version) if version else found

    async def version(self, ctx: Any, result: dict[str, Any]) -> str:
        return str(ctx.music.server_info.get("server_version") or "")


# --- the rest: Plex (its library read), Mealie (nothing kept) -----------------


class Plex(Integration):
    id, name, credential, help = "plex", "Plex", "token", "plex"
    fix = "#/settings/plex"

    def set_up(self, ctx: Any) -> bool:
        return bool(ctx.seasons.store.plex_public()["configured"])

    def address(self, ctx: Any) -> str:
        return ctx.seasons.store.plex_url()

    def secrets(self, ctx: Any) -> tuple[str, ...]:
        return (ctx.seasons.store.plex_token() or "",)

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        checked = _last_check(memory, self.id)
        rows = ctx.seasons
        scanned = float(getattr(rows, "scanned_at", 0) or 0)
        if checked is not None and (checked.checked_at or 0) >= scanned:
            return checked
        if getattr(rows, "error", ""):
            return IntegrationStatus("problem", problem_of(rows.error, secrets=self.secrets(ctx)))
        return IntegrationStatus("ok" if scanned else "unknown")

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        from homeframe.seasons.plex import PlexError

        try:
            server = await ctx.seasons.library.identity()
        except PlexError as exc:
            return IntegrationStatus("problem", problem_of(str(exc), exc.code, self.secrets(ctx)))
        return IntegrationStatus("ok", version=str(server.get("version") or ""))


class Mealie(Integration):
    id, name, credential, help = "mealie", "Mealie", "token", "mealie"
    fix = "#/settings/connection-mealie"

    def set_up(self, ctx: Any) -> bool:
        return bool(ctx.mealie_config.is_configured)

    def address(self, ctx: Any) -> str:
        return str(ctx.mealie_config.to_public().get("base_url") or "")

    def secrets(self, ctx: Any) -> tuple[str, ...]:
        return (ctx.mealie_config.get_token() or "",)

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        return _last_check(memory, self.id) or IntegrationStatus("unknown")

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        from homeframe.mealie.client import MealieError

        try:
            about = await ctx.mealie.about()
        except MealieError as exc:
            return IntegrationStatus("problem", problem_of(str(exc), secrets=self.secrets(ctx)))
        version = str(about.get("version") or "") if isinstance(about, dict) else ""
        return IntegrationStatus("ok", version=version)
