"""paho's callbacks arrive on paho's network thread; the bridge lives on the loop.

`MqttBridge.on_message` reaches the screen scheduler, the directive bus and
`asyncio.Queue.put_nowait` on every agent socket — none of which is
thread-safe. `PahoTransport` therefore trampolines every callback onto the
loop it was built with. The bridge and its `FakeTransport` tests stay
synchronous; only the paho wrapper knows a thread exists.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from homeframe.mqtt.transport import PahoTransport
from tests.doubles.recording_log import RecordingLog


class StubPahoClient:
    """Just enough of `paho.mqtt.client.Client` to construct the transport."""

    def __init__(self, *args, **kwargs) -> None:
        self.on_connect = None
        self.on_message = None
        self.on_disconnect = None

    def username_pw_set(self, *args, **kwargs) -> None:
        pass

    def tls_set(self, *args, **kwargs) -> None:
        pass

    def reconnect_delay_set(self, *args, **kwargs) -> None:
        pass

    def connect_async(self, *args, **kwargs) -> None:
        pass

    def loop_start(self) -> None:
        pass

    def loop_stop(self) -> None:
        pass

    def disconnect(self) -> None:
        pass

    def publish(self, *args, **kwargs) -> None:
        pass

    def subscribe(self, *args, **kwargs) -> None:
        pass


class Message:
    def __init__(self, topic: str, payload: bytes) -> None:
        self.topic = topic
        self.payload = payload


@pytest.fixture
def paho(monkeypatch):
    import paho.mqtt.client as mqtt

    monkeypatch.setattr(mqtt, "Client", StubPahoClient)


def from_another_thread(fn, *args) -> threading.Thread:
    thread = threading.Thread(target=fn, args=args, name="paho-network")
    thread.start()
    return thread


async def test_a_message_from_pahos_thread_lands_on_the_loop(paho) -> None:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    handler_threads: list[str] = []

    def on_message(topic: str, payload: str) -> None:
        handler_threads.append(threading.current_thread().name)
        # The bridge does exactly this on every agent socket. It is only safe
        # because the transport has already hopped to the loop.
        queue.put_nowait((topic, payload))

    transport = PahoTransport(host="broker.local", on_message=on_message, loop=loop)
    thread = from_another_thread(
        transport._handle_message, None, None, Message("hadash/kitchen/screen/set", b"ON")
    )
    try:
        topic, payload = await asyncio.wait_for(queue.get(), timeout=0.2)
    finally:
        thread.join(timeout=5)

    assert (topic, payload) == ("hadash/kitchen/screen/set", "ON")
    assert handler_threads == [threading.current_thread().name]


async def test_connect_and_disconnect_hop_to_the_loop_too(paho) -> None:
    loop = asyncio.get_running_loop()
    seen: list[tuple[str, str]] = []

    def on_connect() -> None:
        seen.append(("connect", threading.current_thread().name))

    def on_disconnect() -> None:
        seen.append(("disconnect", threading.current_thread().name))

    transport = PahoTransport(
        host="broker.local", on_connect=on_connect, on_disconnect=on_disconnect, loop=loop
    )
    connect = from_another_thread(transport._handle_connect, None, None, None, 0)
    connect.join(timeout=5)
    disconnect = from_another_thread(transport._handle_disconnect, None, None, 0)
    disconnect.join(timeout=5)
    await asyncio.sleep(0.05)

    here = threading.current_thread().name
    assert seen == [("connect", here), ("disconnect", here)]


async def test_a_raising_handler_is_logged_not_propagated(paho, monkeypatch) -> None:
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.mqtt.transport.log", recorder)
    loop = asyncio.get_running_loop()

    def on_message(topic: str, payload: str) -> None:
        raise RuntimeError("boom")

    transport = PahoTransport(host="broker.local", on_message=on_message, loop=loop)
    thread = from_another_thread(
        transport._handle_message, None, None, Message("hadash/kitchen/screen/set", b"ON")
    )
    thread.join(timeout=5)
    await asyncio.sleep(0.05)

    failed = recorder.events("mqtt_message_handler_failed")
    assert len(failed) == 1
    assert failed[0]["topic"] == "hadash/kitchen/screen/set"
    assert "boom" in failed[0]["error"]


def test_with_no_loop_the_callback_runs_inline(paho) -> None:
    seen: list[tuple[str, str, str]] = []

    def on_message(topic: str, payload: str) -> None:
        seen.append((topic, payload, threading.current_thread().name))

    transport = PahoTransport(host="broker.local", on_message=on_message)
    transport._handle_message(None, None, Message("t", b"ON"))
    assert seen == [("t", "ON", threading.current_thread().name)]


def test_a_closed_loop_falls_back_to_inline(paho) -> None:
    loop = asyncio.new_event_loop()
    loop.close()
    seen: list[str] = []

    def on_connect() -> None:
        seen.append(threading.current_thread().name)

    transport = PahoTransport(host="broker.local", on_connect=on_connect, loop=loop)
    transport._handle_connect(None, None, None, 0)
    assert seen == [threading.current_thread().name]
