"""paho wrapper for the server's single broker connection.

Thin on purpose: the bridge is tested against a fake implementing these four
methods, so the parts worth testing do not need a broker. What lives here is
only the paho-specific setup, which is exactly the part a fake would model
wrongly anyway.

One thing is not thin, and it is the reason this file exists at all: paho
runs its callbacks on its own network thread, and everything the bridge
touches from `on_message` — the screen scheduler, the directive bus, the
`asyncio.Queue` on every agent socket — lives on the event loop and is not
thread-safe. A `put_nowait` from paho's thread appends to the queue without
waking the loop, so an HA screen command sat until the loop's next unrelated
wake, up to a whole scheduler tick. Every callback is therefore marshalled
onto the loop with `call_soon_threadsafe`; the bridge and its fake stay
synchronous and never learn a thread was involved.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from homeframe.core.logging import get_logger

log = get_logger(__name__)


class PahoTransport:
    def __init__(
        self,
        *,
        host: str,
        port: int = 1883,
        username: str | None = None,
        password: str | None = None,
        tls: bool = False,
        client_id: str = "hadash-server",
        on_connect: Callable[[], None] | None = None,
        on_message: Callable[[str, str], None] | None = None,
        on_disconnect: Callable[[], None] | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        import paho.mqtt.client as mqtt

        self._host = host
        self._port = port
        self._on_connect = on_connect
        self._on_message = on_message
        self._on_disconnect = on_disconnect
        # The loop the callbacks belong on. `None` runs them inline on paho's
        # thread — only right for a caller with no loop at all.
        self._loop = loop
        # Why the last attempt failed, in paho's words ("Not authorized"), for
        # the admin's Save (api/setup.py); None once connected.
        self.last_error: str | None = None

        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=True
        )
        if username:
            self._client.username_pw_set(username, password or None)
        if tls:
            self._client.tls_set()
        self._client.on_connect = self._handle_connect
        self._client.on_message = self._handle_message
        self._client.on_disconnect = self._handle_disconnect
        # paho's own backoff. The broker being down at boot is the common case
        # — server and broker often start together — and must not be fatal.
        self._client.reconnect_delay_set(min_delay=1, max_delay=60)

    def _dispatch(self, fn: Callable[..., None], *args: object) -> None:
        """Run `fn` on the loop when there is one to run it on."""
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(fn, *args)
        else:
            fn(*args)

    def _handle_connect(self, _client, _userdata, _flags, reason_code, _props=None):
        if getattr(reason_code, "is_failure", False):
            log.error("mqtt_connect_failed", reason=str(reason_code))
            self.last_error = str(reason_code)
            return
        self.last_error = None
        log.info("mqtt_connected", host=self._host, port=self._port)
        if self._on_connect:
            self._dispatch(self._on_connect)

    def _handle_disconnect(self, _client, _userdata, *args):
        log.warning("mqtt_disconnected", host=self._host)
        if self._on_disconnect:
            self._dispatch(self._on_disconnect)

    def _handle_message(self, _client, _userdata, message):
        if not self._on_message:
            return
        # Decoded here on paho's thread — it is the only cheap, thread-safe
        # part — and delivered on the loop.
        try:
            payload = message.payload.decode("utf-8", errors="replace")
        except AttributeError:
            payload = str(message.payload)
        self._dispatch(self._deliver, message.topic, payload)

    def _deliver(self, topic: str, payload: str) -> None:
        try:
            self._on_message(topic, payload)
        except Exception as exc:  # noqa: BLE001
            # Inline, a raise here killed paho's network thread and every
            # panel silently stopped responding to Home Assistant; on the
            # loop it would be an unhandled callback exception. Neither.
            log.error("mqtt_message_handler_failed", topic=topic, error=str(exc))

    # --- the four methods the bridge uses ---------------------------------

    def connect(self) -> None:
        self._client.connect_async(self._host, self._port, keepalive=60)
        self._client.loop_start()

    def publish(self, topic: str, payload: str, *, retain: bool = False) -> None:
        # paho's publish and subscribe are thread-safe; these stay direct.
        self._client.publish(topic, payload, qos=1, retain=retain)

    def subscribe(self, topic: str) -> None:
        self._client.subscribe(topic, qos=1)

    def disconnect(self) -> None:
        try:
            self._client.loop_stop()
        finally:
            self._client.disconnect()
