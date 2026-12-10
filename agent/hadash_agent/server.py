"""The agent's client for the Homeframe server.

Replaces the MQTT client entirely. The agent now holds one credential — its
per-panel device token, the same one the browser uses (FR-SEC-2) — and the
server owns the broker connection on behalf of every panel.

Two channels, for the same reason the server has two:

- **HTTP** for config and the periodic report. Request/response, retried on a
  timer, survives the server being down.
- **A WebSocket** for directives, so `switch.turn_off` in Home Assistant
  reaches the backlight in milliseconds rather than at the next poll.

Neither is required for the panel to behave correctly — see `policy.py`. This
is how it is *controlled*, not how it decides.
"""

from __future__ import annotations

import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

from hadash_agent.logging import get_logger

log = get_logger(__name__)

#: What this machine is, on the config request (`fetch_config`, #251).
HARDWARE_HEADER = "X-Agent-Hardware"
#: Far above what the facts take (about 300 bytes) and far below any proxy's
#: header limit: past it the header is left out, never cut.
HARDWARE_HEADER_MAX = 2048


class ServerClient:
    """HTTP to the one server, plus the fact discovery needs: the streak."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = 10.0,
        verify_tls: bool = True,
        opener: Callable | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        # The address of last resort — the toml's — which `repoint` never
        # moves. An adopted address that turns out to reject this panel's
        # token is a host that is not our server, and home is where to go.
        self.home_url = self.base_url
        # Set by a 401/403 from an *adopted* address; the service reads it on
        # the next tick and reverts to `home_url`.
        self.rejected_by_adopted = False
        # Consecutive request failures, for discovery's threshold. Reset by any
        # success: one answered heartbeat means the server has not moved.
        self.unreachable_streak = 0
        # Consecutive 401/403s from the home address: this panel's key refused.
        # A pair-mode screen gives up its pairing after a few (service.py).
        self.rejected_streak = 0
        self._token = token
        self._timeout = timeout
        self._opener = opener or urllib.request.urlopen
        self._ctx = None if verify_tls else ssl._create_unverified_context()

    def repoint(self, base_url: str) -> None:
        """Move every future request — and the next websocket connect — to a
        newly discovered address. The directive socket reconnects on its own
        backoff and derives its URL from `base_url` each attempt, so there is
        nothing else to update."""
        self.base_url = base_url.rstrip("/")
        self.unreachable_streak = 0

    # --- HTTP -------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> dict | None:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                "X-Panel-Token": self._token,
                **(headers or {}),
            },
        )
        try:
            kwargs = {"timeout": self._timeout}
            if self._ctx is not None:
                kwargs["context"] = self._ctx
            with self._opener(request, **kwargs) as response:
                self.unreachable_streak = 0
                self.rejected_streak = 0
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                if self.base_url != self.home_url:
                    # Not a revoked token: a host we *adopted* over mDNS does
                    # not know this panel. Whatever it is, it is not our
                    # server, and it counts as unreachable so the streak
                    # can send the agent looking again.
                    self.rejected_by_adopted = True
                    self.unreachable_streak += 1
                    log.warning(
                        "server_rejected_by_adopted",
                        status=exc.code,
                        url=self.base_url,
                        home=self.home_url,
                    )
                    return None
                self.rejected_streak += 1
                # Worth its own message: the usual cause is a token revoked in
                # the admin, and "connection failed" would send someone looking
                # at the network instead.
                log.error(
                    "server_rejected_token",
                    status=exc.code,
                    hint="the panel's device token was revoked or replaced; "
                    "re-provision this panel from the admin",
                )
            else:
                log.warning("server_request_failed", path=path, status=exc.code)
            return None
        except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
            self.unreachable_streak += 1
            log.warning(
                "server_unreachable", path=path, error=str(exc),
                streak=self.unreachable_streak,
            )
            return None

    def fetch_config(self, hardware: dict | None = None) -> dict | None:
        """The screen's config. `hardware` is what the report's `hardware`
        says, sent along so the first browser flags served are already the
        ones for this machine (#251): a screen just paired otherwise got the
        flags of its board's profile, restarted, named its hardware in its
        first report, got different flags and restarted again. A header, so
        the request is the same GET an older server answers (it ignores it)."""
        headers = None
        if hardware:
            facts = {key: value for key, value in hardware.items() if value not in (None, "")}
            # ASCII-only JSON (json's default): a header cannot carry more.
            packed = json.dumps(facts, separators=(",", ":"))
            if facts and len(packed) <= HARDWARE_HEADER_MAX:
                headers = {HARDWARE_HEADER: packed}
        return self._request("GET", "/api/agent/config", headers=headers)

    def report(self, **fields) -> dict | None:
        return self._request("POST", "/api/agent/report", fields)

    def upload_screenshot(self, image: bytes) -> bool:
        """The glass, for the admin's remote view (POST /api/agent/screenshot)."""
        request = urllib.request.Request(
            f"{self.base_url}/api/agent/screenshot",
            data=image,
            method="POST",
            headers={"Content-Type": "image/jpeg", "X-Panel-Token": self._token},
        )
        try:
            kwargs = {"timeout": self._timeout}
            if self._ctx is not None:
                kwargs["context"] = self._ctx
            with self._opener(request, **kwargs):
                return True
        except (urllib.error.URLError, OSError) as exc:
            log.warning("screenshot_upload_failed", error=str(exc))
            return False

    def av_result(self, result: dict) -> bool:
        """A microphone, speaker or camera test's result (av.py), for the
        admin who asked (POST /api/agent/av/result)."""
        return self._request("POST", "/api/agent/av/result", result) is not None

    def av_still(self, request_id: str, image: bytes) -> bool:
        """The camera test's one still (POST /api/agent/av/still)."""
        request = urllib.request.Request(
            f"{self.base_url}/api/agent/av/still?id={urllib.parse.quote(request_id)}",
            data=image,
            method="POST",
            headers={"Content-Type": "image/jpeg", "X-Panel-Token": self._token},
        )
        try:
            kwargs = {"timeout": self._timeout}
            if self._ctx is not None:
                kwargs["context"] = self._ctx
            with self._opener(request, **kwargs):
                return True
        except (urllib.error.URLError, OSError) as exc:
            log.warning("av_still_upload_failed", error=str(exc))
            return False

    def looking_still(self, image: bytes) -> dict | None:
        """One still for who's looking (looking.py; POST /api/agent/looking/still):
        the server's answer (`seen`, `wait`), or None when it did not answer."""
        request = urllib.request.Request(
            f"{self.base_url}/api/agent/looking/still",
            data=image,
            method="POST",
            headers={"Content-Type": "image/jpeg", "X-Panel-Token": self._token},
        )
        try:
            kwargs = {"timeout": self._timeout}
            if self._ctx is not None:
                kwargs["context"] = self._ctx
            with self._opener(request, **kwargs) as response:
                reply = json.loads(response.read() or b"{}")
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("looking_still_upload_failed", error=str(exc))
            return None
        return reply if isinstance(reply, dict) else None

    def device_report(self, body: dict) -> bool:
        """The device report the admin asked for (support.py), redacted and
        bounded on the screen (POST /api/agent/support/report)."""
        return self._request("POST", "/api/agent/support/report", body) is not None

    # --- directives -------------------------------------------------------

    def listen(
        self,
        on_directive: Callable[[dict], None],
        *,
        stop: threading.Event,
        backoff: float = 2.0,
        max_backoff: float = 60.0,
        heartbeat_seconds: float = 20.0,
        max_missed_heartbeats: int = 3,
    ) -> None:
        """Block on the directive socket, reconnecting until told to stop.

        Runs in its own thread. Uses `websocket-client` if present and falls
        back to polling `report` if not — the panel must not lose screen control
        entirely just because an optional dependency is missing, it should only
        get slower.

        Liveness is application-level on purpose. The transport's own pings
        prove nothing: uvicorn answers them from its protocol layer even after
        the server has reaped this connection's subscription, so the desk agent
        spent 14 hours parked in recv() on a socket that would never carry a
        directive again — the pings kept feeding the read, so the socket
        timeout never fired. So the agent sends its own ``{"type": "ping"}``
        every `heartbeat_seconds`, answers the server's in kind, and treats a
        connection that has produced no *application* frame for
        `heartbeat_seconds * max_missed_heartbeats` as dead, no matter how
        healthy the transport claims to be.
        """
        try:
            import websocket  # type: ignore[import-untyped]
        except ImportError:
            log.warning(
                "websocket_client_missing",
                hint="directives will arrive at the next report instead of "
                "immediately; the agent carries websocket-client (hadash_agent/_vendor), "
                "so this install is incomplete: reinstall the agent",
            )
            return

        url = self.base_url.replace("https://", "wss://").replace("http://", "ws://")
        url += "/api/agent/ws"
        delay = backoff
        was_open = False

        while not stop.is_set():
            sock = None
            try:
                sock = websocket.create_connection(
                    url,
                    header=[f"X-Panel-Token: {self._token}"],
                    timeout=heartbeat_seconds,
                    sslopt={"cert_reqs": ssl.CERT_NONE} if self._ctx else None,
                )
                log.info("directive_socket_open")
                delay = backoff
                was_open = True
                last_app = last_ping = time.monotonic()
                while not stop.is_set():
                    # control_frame=True so the transport's ping/pong surfaces
                    # here instead of silently feeding recv forever — the loop
                    # regains control at least once per heartbeat either way.
                    try:
                        opcode, data = sock.recv_data(control_frame=True)
                    except websocket.WebSocketTimeoutException:
                        opcode, data = None, None
                    now = time.monotonic()
                    if opcode == websocket.ABNF.OPCODE_CLOSE:
                        break
                    if opcode in (
                        websocket.ABNF.OPCODE_TEXT,
                        websocket.ABNF.OPCODE_BINARY,
                    ):
                        last_app = now
                        try:
                            directive = json.loads(data)
                        except (json.JSONDecodeError, TypeError):
                            directive = None
                        if isinstance(directive, dict):
                            kind = directive.get("type")
                            if kind == "ping":
                                # The server checking on us; answer in kind.
                                sock.send(json.dumps({"type": "pong"}))
                            elif kind not in ("hello", "pong"):
                                on_directive(directive)
                    if now - last_ping >= heartbeat_seconds:
                        # Also what turns a half-open socket into an error we
                        # can see: a write to a peer that already reaped us
                        # draws the RST that recv() alone never would.
                        sock.send(json.dumps({"type": "ping"}))
                        last_ping = now
                    if now - last_app >= heartbeat_seconds * max_missed_heartbeats:
                        log.warning(
                            "directive_socket_stale",
                            silent_seconds=int(now - last_app),
                            hint="transport still answered but no application "
                            "frame arrived; reconnecting",
                        )
                        break
            except Exception as exc:  # noqa: BLE001
                # The first failure after a working socket at WARNING: a panel
                # that loses its directive channel for 14 hours must not be
                # invisible at the fleet's served log level. The retries while
                # the server stays down are the debug noise.
                if was_open:
                    log.warning("directive_socket_lost", error=str(exc)[:120])
                else:
                    log.debug("directive_socket_error", error=str(exc)[:120])
                was_open = False
            finally:
                # Always, including the exception path. close() used to sit
                # after the inner loop, so any recv error skipped it and the
                # desk Pi held its half-open socket ESTAB for the rest of the
                # process's life.
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
            if stop.wait(delay):
                return
            # Backoff, because a server that is down stays down for minutes and
            # a panel retrying every two seconds is just noise in its journal.
            delay = min(max_backoff, delay * 2)
