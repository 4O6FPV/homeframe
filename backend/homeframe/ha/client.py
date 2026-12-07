"""The single upstream Home Assistant WebSocket connection — FR-HA-2.

This is the one place in the system that talks to HA. Every panel, every
browser, and every rule evaluation fans out from this one socket ("thin device,
heavy server": one upstream HA WS connection shared across all panels). Nothing
else may open a connection to HA.

Shape:

- A supervisor task owns the connect → authenticate → read loop, and restarts
  it with exponential backoff whenever the socket dies (FR-HA-2 "auto-reconnect
  + backoff", "reconnects within 30s").
- Commands are request/response over a shared socket, so each gets a message id
  and a future; the read loop resolves them. Ids restart at 1 on each new
  connection because HA requires them monotonically increasing *per connection*.
- Subscriptions are declarative and survive reconnects: we remember what was
  subscribed and re-issue it after every successful auth. A caller subscribes
  once and keeps receiving events across an HA restart without knowing one
  happened.

An invalid token is treated as terminal rather than retried: hammering HA with
a token that will never work is pointless, and FR-HA-1 wants a clear error
surfaced to the operator instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from websockets.asyncio.client import ClientConnection
from websockets.exceptions import (
    ConnectionClosed,
    InvalidHandshake,
    InvalidURI,
    WebSocketException,
)

from homeframe.core.logging import get_logger

# The token goes in the first message: a handshake redirected to another host
# would hand it over, so redirects are followed on the same host only.
from homeframe.core.redirects import same_host_connect as connect
from homeframe.ha.errors import (
    HAAuthError,
    HACommandError,
    HAConnectionError,
    HANotConnected,
    command_error_from_result,
)
from homeframe.ha.local import NOT_LOCAL
from homeframe.ha.urls import websocket_url

log = get_logger(__name__)

# HA frames are small; a state-storm burst is many frames, not one huge one.
# Cap the frame size so a hostile/compromised HA cannot balloon our memory.
MAX_FRAME_BYTES = 32 * 1024 * 1024


class ConnectionState(StrEnum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    # Terminal: the token is wrong, so backoff would never help.
    AUTH_FAILED = "auth_failed"


EventCallback = Callable[[dict[str, Any]], None]


@dataclass
class _Subscription:
    """A caller's standing interest, re-issued after each reconnect."""

    key: int
    command: dict[str, Any]
    callback: EventCallback
    # The id it currently holds on the live connection; None while disconnected.
    active_id: int | None = None


@dataclass
class HAConnectionInfo:
    connected: bool
    state: ConnectionState
    ha_version: str | None = None
    last_error: str | None = None
    reconnect_attempts: int = 0
    # When `connected` last changed (time.time()); None before the first try.
    # The Integrations page's "connected since" / "down since".
    since: float | None = None


class HAClient:
    def __init__(
        self,
        *,
        initial_backoff: float = 1.0,
        max_backoff: float = 30.0,
        request_timeout: float = 10.0,
    ) -> None:
        self._url: str | None = None
        self._token: str | None = None

        self._initial_backoff = initial_backoff
        self._max_backoff = max_backoff
        self._request_timeout = request_timeout

        self._state = ConnectionState.DISCONNECTED
        self._since: float | None = None
        self._ha_version: str | None = None
        self._last_error: str | None = None
        self._reconnect_attempts = 0

        self._connection: ClientConnection | None = None
        self._supervisor: asyncio.Task | None = None
        self._message_id = 0
        self._pending: dict[int, asyncio.Future] = {}

        self._subscriptions: dict[int, _Subscription] = {}
        self._subscription_key = 0

        self._connected_event = asyncio.Event()
        # Distinct from "connected": set only once the post-connect hooks
        # (registry sync) have finished, so callers that need a usable registry
        # don't race the socket coming up.
        self._ready_event = asyncio.Event()
        self._on_connect: list[Callable[[], Any]] = []
        # The other edge, which nothing had. A panel is told `ha_connected` in
        # its hello and never again, so a Home Assistant that dies under a
        # healthy backend leaves every wall frozen and silent — the tiles keep
        # their last values and nothing on the glass says they are old. Somebody
        # has to notice the drop and say so, and the only component that knows
        # is the one holding the socket.
        self._on_disconnect: list[Callable[[], Any]] = []
        self._lock = asyncio.Lock()
        # The local sources (standalone/hub.py `LocalSources`), set at startup;
        # None in a bare client (tests, the setup probe).
        self.local: Any = None

    # --- configuration -----------------------------------------------------

    def configure(self, base_url: str, token: str) -> None:
        """Point the client at an HA instance. Safe to call while running."""
        self._url = websocket_url(base_url)
        self._token = token
        # A previous auth failure must not stick after the operator fixes the
        # token in the wizard.
        if self._state is ConnectionState.AUTH_FAILED:
            self._set_state(ConnectionState.DISCONNECTED)
        self._reconnect_attempts = 0

    @property
    def is_configured(self) -> bool:
        return bool(self._url and self._token)

    @property
    def is_connected(self) -> bool:
        return self._state is ConnectionState.CONNECTED

    @property
    def state(self) -> ConnectionState:
        return self._state

    def _set_state(self, state: ConnectionState) -> None:
        # Only an edge of `connected` moves `since`: the retries between two
        # failures (CONNECTING, DISCONNECTED, CONNECTING...) are one outage.
        was = self._state is ConnectionState.CONNECTED
        self._state = state
        now_connected = state is ConnectionState.CONNECTED
        first_failure = self._since is None and state is not ConnectionState.CONNECTING
        if now_connected != was or first_failure:
            self._since = time.time()

    def info(self) -> HAConnectionInfo:
        return HAConnectionInfo(
            connected=self.is_connected,
            state=self._state,
            ha_version=self._ha_version,
            last_error=self._last_error,
            reconnect_attempts=self._reconnect_attempts,
            since=self._since,
        )

    def on_connect(self, callback: Callable[[], Any]) -> None:
        """Run after every successful (re)connect — registry resync hooks here."""
        self._on_connect.append(callback)

    def on_disconnect(self, callback: Callable[[], Any]) -> None:
        """Run once each time a live connection is lost.

        Fired on the *transition*, not on every failed retry: a Home Assistant
        that has been down for an hour must not re-announce itself every
        backoff, or the panels would repaint a banner they are already showing.
        """
        self._on_disconnect.append(callback)

    # --- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        if self._supervisor is not None and not self._supervisor.done():
            return
        if not self.is_configured:
            log.info("ha_client_not_configured")
            return
        self._supervisor = asyncio.create_task(self._run(), name="ha-client-supervisor")

    async def stop(self) -> None:
        supervisor, self._supervisor = self._supervisor, None
        if supervisor is not None:
            supervisor.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await supervisor
        await self._teardown_connection(HANotConnected("Client stopped"))
        self._set_state(ConnectionState.DISCONNECTED)
        self._connected_event.clear()

    async def restart(self) -> None:
        """Reconnect now — used after the wizard changes the URL or token."""
        await self.stop()
        await self.start()

    async def wait_connected(self, timeout: float = 10.0) -> bool:
        try:
            await asyncio.wait_for(self._connected_event.wait(), timeout=timeout)
            return True
        except TimeoutError:
            return False

    async def wait_ready(self, timeout: float = 10.0) -> bool:
        """Wait until connected *and* the on-connect hooks have completed.

        `wait_connected` returns as soon as the socket authenticates; the
        registry is populated a moment later. Anything that needs to query the
        registry immediately after connecting should wait on this instead.
        """
        try:
            await asyncio.wait_for(self._ready_event.wait(), timeout=timeout)
            return True
        except TimeoutError:
            return False

    @property
    def is_ready(self) -> bool:
        return self._ready_event.is_set()

    # --- subscription accounting -------------------------------------------

    def subscription_active(self, key: int) -> bool:
        """Whether this key currently holds a live id on the connection."""
        subscription = self._subscriptions.get(key)
        return subscription is not None and subscription.active_id is not None

    @property
    def subscription_count(self) -> int:
        return len(self._subscriptions)

    @property
    def live_subscription_count(self) -> int:
        return sum(1 for s in self._subscriptions.values() if s.active_id is not None)

    # --- the supervisor loop ----------------------------------------------

    async def _run(self) -> None:
        backoff = self._initial_backoff
        while True:
            try:
                await self._connect_once()
                # A clean return means the socket closed; reconnect promptly
                # rather than serving the full backoff for a normal restart.
                backoff = self._initial_backoff
            except HAAuthError as exc:
                # Terminal. Stop the loop; the wizard must supply a new token.
                self._set_state(ConnectionState.AUTH_FAILED)
                self._last_error = str(exc)
                self._connected_event.clear()
                log.error("ha_auth_failed", error=str(exc))
                return
            except asyncio.CancelledError:
                raise
            except (HAConnectionError, WebSocketException, OSError) as exc:
                self._last_error = str(exc)
                log.warning("ha_connection_lost", error=str(exc), retry_in=round(backoff, 2))
            except Exception as exc:  # noqa: BLE001 - supervisor must never die
                self._last_error = str(exc)
                log.exception("ha_supervisor_unexpected_error")

            # The edge, captured before the state is overwritten: only a socket
            # that was actually live has anything to announce. A retry that
            # never connected is the same outage continuing, and re-announcing
            # it every backoff would have the panels repainting a banner they
            # are already wearing.
            was_live = self._state is ConnectionState.CONNECTED
            self._set_state(ConnectionState.DISCONNECTED)
            self._connected_event.clear()
            self._reconnect_attempts += 1
            if was_live:
                await self._fire_on_disconnect()

            # Full jitter: spreads retries so a whole-house power blip doesn't
            # produce a synchronized thundering herd against HA.
            await asyncio.sleep(random.uniform(0, backoff))  # noqa: S311 - not crypto
            backoff = min(backoff * 2, self._max_backoff)

    async def _connect_once(self) -> None:
        if not self._url or not self._token:
            raise HAConnectionError("Home Assistant connection is not configured")

        self._set_state(ConnectionState.CONNECTING)
        log.info("ha_connecting", url=self._url, attempt=self._reconnect_attempts)

        try:
            connection = await connect(
                self._url,
                max_size=MAX_FRAME_BYTES,
                open_timeout=self._request_timeout,
                ping_interval=20,
                ping_timeout=20,
            )
        except InvalidURI as exc:
            raise HAConnectionError(f"Invalid Home Assistant URL: {exc}") from exc
        except (OSError, WebSocketException, TimeoutError) as exc:
            raise HAConnectionError(f"Could not reach Home Assistant: {exc}") from exc

        self._connection = connection
        self._message_id = 0
        try:
            await self._authenticate(connection)
            self._set_state(ConnectionState.CONNECTED)
            self._reconnect_attempts = 0
            self._last_error = None
            self._connected_event.set()
            log.info("ha_connected", ha_version=self._ha_version)

            # The reader must be running *before* we re-subscribe or fire the
            # on-connect hooks: both issue commands and await their results,
            # and nothing resolves those futures until the read loop is
            # draining the socket.
            reader = asyncio.create_task(self._read_loop(connection), name="ha-read-loop")
            try:
                await self._resubscribe_all()
                await self._fire_on_connect()
                # The settled number, after the hooks have re-subscribed and
                # dropped what they re-issued. This is the assertion surface
                # for the reconnect leak: the same N at boot and after every
                # reconnect, with `live` equal to it.
                log.info(
                    "ha_ready",
                    subscriptions=self.subscription_count,
                    live=self.live_subscription_count,
                )
                self._ready_event.set()
                await reader
            finally:
                reader.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await reader
        finally:
            await self._teardown_connection(HANotConnected("Connection to HA lost"))

    async def _authenticate(self, connection: ClientConnection) -> None:
        raw = await asyncio.wait_for(connection.recv(), timeout=self._request_timeout)
        greeting = _decode(raw)
        if greeting.get("type") != "auth_required":
            raise HAConnectionError(
                f"Unexpected greeting from Home Assistant: {greeting.get('type')!r}"
            )

        await connection.send(json.dumps({"type": "auth", "access_token": self._token}))
        raw = await asyncio.wait_for(connection.recv(), timeout=self._request_timeout)
        response = _decode(raw)

        if response.get("type") == "auth_invalid":
            raise HAAuthError(
                response.get("message") or "Home Assistant rejected the access token"
            )
        if response.get("type") != "auth_ok":
            raise HAConnectionError(
                f"Unexpected auth response: {response.get('type')!r}"
            )
        self._ha_version = response.get("ha_version")

    async def _read_loop(self, connection: ClientConnection) -> None:
        async for raw in connection:
            try:
                message = _decode(raw)
            except HAConnectionError as exc:
                # A malformed frame must not kill the connection — HA sending
                # us one bad message is not a reason to drop every panel.
                log.warning("ha_malformed_frame", error=str(exc))
                continue
            self._dispatch(message)

    def _dispatch(self, message: dict[str, Any]) -> None:
        msg_type = message.get("type")
        msg_id = message.get("id")

        if msg_type == "result":
            future = self._pending.pop(msg_id, None)
            if future is None or future.done():
                return
            if message.get("success"):
                future.set_result(message.get("result"))
            else:
                future.set_exception(command_error_from_result(message, None))
            return

        if msg_type == "event":
            subscription = self._subscription_by_active_id(msg_id)
            if subscription is None:
                return
            try:
                subscription.callback(message.get("event") or {})
            except Exception:  # noqa: BLE001 - one bad handler must not stop the loop
                log.exception("ha_event_callback_failed", subscription=subscription.key)
            return

        if msg_type == "pong":
            future = self._pending.pop(msg_id, None)
            if future is not None and not future.done():
                future.set_result({"type": "pong"})

    def _subscription_by_active_id(self, msg_id: Any) -> _Subscription | None:
        for subscription in self._subscriptions.values():
            if subscription.active_id == msg_id:
                return subscription
        return None

    async def _teardown_connection(self, reason: Exception) -> None:
        self._ready_event.clear()
        connection, self._connection = self._connection, None
        for subscription in self._subscriptions.values():
            subscription.active_id = None
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(reason)
        self._pending.clear()
        if connection is not None:
            with contextlib.suppress(Exception):
                await connection.close()

    async def _fire_on_connect(self) -> None:
        for callback in list(self._on_connect):
            try:
                result = callback()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:  # noqa: BLE001
                log.exception("ha_on_connect_callback_failed")

    async def _fire_on_disconnect(self) -> None:
        for callback in list(self._on_disconnect):
            try:
                result = callback()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:  # noqa: BLE001
                log.exception("ha_on_disconnect_callback_failed")

    # --- commands ----------------------------------------------------------

    def _next_id(self) -> int:
        self._message_id += 1
        return self._message_id

    async def send_command(
        self, command_type: str, *, reply_timeout: float | None = None, **payload: Any
    ) -> Any:
        """Issue a command and await its result.

        Raises HANotConnected if the socket is down — callers decide whether
        that is fatal or just "show stale data" (NFR-5 offline-first).
        `reply_timeout` is for the rare command that waits on a person (a voice
        satellite listening: voice/listen.py); every other caller keeps the
        client's own request timeout.
        """
        # Homeframe's own calendars, weather and lists (standalone/hub.py)
        # answer first: with no Home Assistant at all, or beside it.
        if self.local is not None:
            answer = await self.local.handle(self, command_type, payload)
            if answer is not NOT_LOCAL:
                return answer
        return await self._send_remote(command_type, reply_timeout=reply_timeout, **payload)

    async def _send_remote(
        self, command_type: str, *, reply_timeout: float | None = None, **payload: Any
    ) -> Any:
        """`send_command` without the local sources: straight to Home Assistant."""
        wait = self._request_timeout if reply_timeout is None else reply_timeout
        connection = self._connection
        if connection is None or not self.is_connected:
            raise HANotConnected(f"Cannot send {command_type!r}: not connected to HA")

        async with self._lock:
            msg_id = self._next_id()
            future: asyncio.Future = asyncio.get_running_loop().create_future()
            self._pending[msg_id] = future
            message = {"id": msg_id, "type": command_type, **payload}
            try:
                await connection.send(json.dumps(message))
            except (ConnectionClosed, WebSocketException) as exc:
                self._pending.pop(msg_id, None)
                raise HANotConnected(f"Connection closed sending {command_type!r}") from exc

        try:
            return await asyncio.wait_for(future, timeout=wait)
        except TimeoutError as exc:
            self._pending.pop(msg_id, None)
            raise HAConnectionError(
                f"Home Assistant did not answer {command_type!r} within {wait}s"
            ) from exc
        finally:
            self._pending.pop(msg_id, None)

    # --- subscriptions -----------------------------------------------------

    async def subscribe(
        self,
        callback: EventCallback,
        command_type: str = "subscribe_events",
        **payload: Any,
    ) -> int:
        """Register a standing subscription; returns a key for `unsubscribe`.

        The subscription is re-issued automatically after every reconnect, so
        callers never have to handle an HA restart.
        """
        self._subscription_key += 1
        key = self._subscription_key
        subscription = _Subscription(
            key=key,
            command={"type": command_type, **payload},
            callback=callback,
        )
        self._subscriptions[key] = subscription

        if self.is_connected:
            try:
                await self._activate(subscription)
            except HACommandError:
                # HA refused the command, so it holds nothing — and neither
                # must we, or every reconnect re-issues the same refused
                # command and the entry sits dead in the table forever.
                self._subscriptions.pop(key, None)
                raise
            except (HANotConnected, HAConnectionError) as exc:
                # Not fatal: the supervisor will re-issue it on reconnect. A
                # timeout is deliberately deferred too, not dropped — HA may
                # well be holding the subscription, and the caller has no
                # retry path of its own.
                log.warning("ha_subscribe_deferred", key=key, error=str(exc))
        return key

    async def unsubscribe(self, key: int) -> None:
        subscription = self._subscriptions.pop(key, None)
        if subscription is None or subscription.active_id is None:
            return
        if self.is_connected:
            # Best-effort: if the socket died first, HA has already dropped the
            # subscription along with the connection.
            with contextlib.suppress(HANotConnected, HAConnectionError):
                await self.send_command(
                    "unsubscribe_events", subscription=subscription.active_id
                )

    async def _activate(self, subscription: _Subscription) -> None:
        command = dict(subscription.command)
        command_type = command.pop("type")
        connection = self._connection
        if connection is None:
            raise HANotConnected("Cannot subscribe: not connected")

        async with self._lock:
            msg_id = self._next_id()
            future: asyncio.Future = asyncio.get_running_loop().create_future()
            self._pending[msg_id] = future
            # Set the active id *before* awaiting the result: HA can push the
            # subscription's first event before the result frame, and an event
            # arriving with no owner would be silently dropped.
            subscription.active_id = msg_id
            await connection.send(json.dumps({"id": msg_id, "type": command_type, **command}))

        try:
            await asyncio.wait_for(future, timeout=self._request_timeout)
        except TimeoutError as exc:
            # The same translation `send_command` makes, so `subscribe()` can
            # defer a timeout the way it defers a dropped socket. A bare
            # TimeoutError escaped every deferral and reached the caller.
            subscription.active_id = None
            raise HAConnectionError(
                f"Home Assistant did not answer {command_type!r} within "
                f"{self._request_timeout}s"
            ) from exc
        except Exception:
            subscription.active_id = None
            raise
        finally:
            self._pending.pop(msg_id, None)

    async def _resubscribe_all(self) -> None:
        for subscription in list(self._subscriptions.values()):
            if subscription.active_id is not None:
                # Activated by a concurrent `subscribe()` between the state
                # flipping to CONNECTED and this loop reaching it; issuing it
                # a second time would be exactly the leak this file is
                # accounting for.
                continue
            try:
                await self._activate(subscription)
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "ha_resubscribe_failed", key=subscription.key, error=str(exc)
                )


def _decode(raw: str | bytes) -> dict[str, Any]:
    try:
        message = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HAConnectionError(f"Malformed frame from Home Assistant: {exc}") from exc
    if not isinstance(message, dict):
        raise HAConnectionError("Home Assistant sent a non-object frame")
    return message


def _failure(reason: str, error: str) -> dict[str, Any]:
    """A failed test: the message, and which kind of failure it was.

    `reason` is for the admin, which says each kind in plain words rather
    than showing the exception text to somebody who did not write it:
    `invalid_url` · `not_ha` · `unreachable` · `timeout` · `ssl` · `auth` ·
    `unknown`.
    """
    return {"ok": False, "reason": reason, "error": error}


def _is_ssl(exc: BaseException) -> bool:
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, ssl.SSLError):
            return True
        seen = seen.__cause__ or seen.__context__
    return False


async def _summarize(connection: ClientConnection, timeout: float) -> dict[str, int]:
    """How many areas and people the house has — the wizard's evidence that
    the token reaches the right house, not merely *a* house."""
    await connection.send(json.dumps({"id": 2, "type": "config/area_registry/list"}))
    await connection.send(json.dumps({"id": 3, "type": "get_states"}))
    results: dict[int, Any] = {}
    while len(results) < 2:
        frame = _decode(await asyncio.wait_for(connection.recv(), timeout=timeout))
        if frame.get("type") == "result" and frame.get("id") in (2, 3):
            results[frame["id"]] = frame.get("result") if frame.get("success") else None
    areas = results.get(2) or []
    states = results.get(3) or []
    people = [
        state for state in states
        if isinstance(state, dict) and str(state.get("entity_id", "")).startswith("person.")
    ]
    return {"areas": len(areas), "people": len(people)}


NOT_ADMIN_MESSAGE = (
    "This token belongs to a Home Assistant user who is not an administrator. Homeframe "
    "reads Home Assistant's areas, devices and entities, which only an administrator may "
    "do: make the token while signed in as an administrator (your profile → Security → "
    "Long-lived access tokens)."
)


async def _is_admin(connection: ClientConnection, timeout: float) -> bool | None:
    """Whether the token's user is an administrator; None when HA does not say."""
    await connection.send(json.dumps({"id": 1, "type": "auth/current_user"}))
    while True:
        frame = _decode(await asyncio.wait_for(connection.recv(), timeout=timeout))
        if frame.get("type") == "result" and frame.get("id") == 1:
            result = frame.get("result") if frame.get("success") else None
            if isinstance(result, dict) and isinstance(result.get("is_admin"), bool):
                return result["is_admin"]
            return None


async def check_connection(
    base_url: str,
    token: str,
    *,
    timeout: float = 10.0,
    summary: bool = False,
) -> dict[str, Any]:
    """One-shot connect + auth for the setup wizard's "Test connection".

    Deliberately independent of the long-lived client: the operator must be
    able to validate a candidate URL/token without disturbing the connection
    the panels are currently served by.

    Returns `{"ok": True, "ha_version": ...}` or `{"ok": False, "reason": ...,
    "error": ...}` — never raises, because every failure here is a message for
    the operator (FR-HA-1 "invalid token → clear error, no crash"). With
    `summary`, a success also counts the areas and people HA has; a failure
    to count is not a failure to connect, so it only leaves the counts out.
    """
    try:
        url = websocket_url(base_url)
    except Exception as exc:  # noqa: BLE001 - includes HAInvalidURL
        return _failure("invalid_url", str(exc))

    connection: ClientConnection | None = None
    try:
        connection = await asyncio.wait_for(
            connect(url, max_size=MAX_FRAME_BYTES, open_timeout=timeout), timeout=timeout
        )
        greeting = _decode(await asyncio.wait_for(connection.recv(), timeout=timeout))
        if greeting.get("type") != "auth_required":
            return _failure(
                "not_ha", "That URL did not look like a Home Assistant WebSocket API"
            )

        await connection.send(json.dumps({"type": "auth", "access_token": token}))
        response = _decode(await asyncio.wait_for(connection.recv(), timeout=timeout))

        if response.get("type") == "auth_ok":
            # A token of a user who is not an administrator signs in, then every
            # registry list is refused: rooms, the entity picker and discovery all
            # came up empty with no word why.
            try:
                admin = await _is_admin(connection, timeout)
            except Exception as exc:  # noqa: BLE001 - cannot tell: not refused
                log.info("ha_admin_check_failed", error=str(exc))
                admin = None
            if admin is False:
                return _failure("not_admin", NOT_ADMIN_MESSAGE)
            result: dict[str, Any] = {"ok": True, "ha_version": response.get("ha_version")}
            if summary:
                try:
                    result.update(await _summarize(connection, timeout))
                except Exception as exc:  # noqa: BLE001 - evidence, not the verdict
                    log.info("ha_test_summary_failed", error=str(exc))
            return result
        if response.get("type") == "auth_invalid":
            return _failure("auth", response.get("message") or "Invalid access token")
        return _failure("unknown", f"Unexpected response: {response.get('type')!r}")
    except TimeoutError:
        return _failure("timeout", f"Timed out connecting to {base_url}")
    except InvalidURI as exc:
        return _failure("invalid_url", str(exc))
    except InvalidHandshake as exc:
        # Something answered, but not with a WebSocket: a web page, a proxy's
        # error, a different service on that port.
        if _is_ssl(exc):
            return _failure("ssl", f"Could not reach Home Assistant: {exc}")
        return _failure("not_ha", f"Could not reach Home Assistant: {exc}")
    except (OSError, WebSocketException) as exc:
        # ssl.SSLError is an OSError: a certificate problem would otherwise
        # read as "unreachable", which sends somebody to check the cable.
        # So is a reset mid-handshake on an https address: a plain-HTTP server
        # hanging up on a TLS hello is the everyday "https:// on port 8123".
        tls_reset = url.startswith("wss://") and isinstance(exc, ConnectionResetError)
        reason = "ssl" if _is_ssl(exc) or tls_reset else "unreachable"
        return _failure(reason, f"Could not reach Home Assistant: {exc}")
    except Exception as exc:  # noqa: BLE001 - the wizard must always get a message
        return _failure("ssl" if _is_ssl(exc) else "unknown", str(exc))
    finally:
        if connection is not None:
            with contextlib.suppress(Exception):
                await connection.close()
