"""POST /api/setup/mqtt answers with the connect's real result, not the moment before it."""

from __future__ import annotations

import asyncio

import pytest

from homeframe.api import setup as setup_api
from homeframe.mqtt import bridge as bridge_mod

BROKER = {"host": "broker.example", "port": 1883}


class FakeTransport:
    """Connects (or fails) a moment after connect(), as paho's thread does."""

    def __init__(self, on_connect, behaviour: str) -> None:
        self._on_connect = on_connect
        self._behaviour = behaviour
        self.last_error: str | None = None

    def connect(self) -> None:
        loop = asyncio.get_running_loop()
        if self._behaviour == "accepts":
            loop.call_later(0.3, self._on_connect)
        elif self._behaviour == "refuses":
            loop.call_later(0.3, setattr, self, "last_error", "Not authorized")

    def subscribe(self, topic: str) -> None:
        pass

    def publish(self, topic, payload, *, retain=False) -> None:
        pass

    def disconnect(self) -> None:
        pass


@pytest.fixture
def broker(monkeypatch):
    behaviour = {"now": "accepts"}

    def factory(connection, password, *, loop=None):
        return lambda on_connect, on_message, on_disconnect: FakeTransport(
            on_connect, behaviour["now"])

    monkeypatch.setattr(bridge_mod, "make_transport_factory", factory)
    return behaviour


def test_a_broker_that_accepts_a_moment_later_reads_connected(admin_client, broker):
    body = admin_client.post("/api/setup/mqtt", json=BROKER).json()
    assert body["connected"] is True and body["state"] == "connected"


def test_a_refused_login_says_so(admin_client, broker):
    broker["now"] = "refuses"
    body = admin_client.post("/api/setup/mqtt", json=BROKER).json()
    assert body["state"] == "failed" and "Not authorized" in body["error"]
    assert admin_client.get("/api/setup/mqtt").json()["state"] == "failed"


def test_a_slow_broker_is_connecting_not_failed(admin_client, broker, monkeypatch):
    broker["now"] = "silent"
    monkeypatch.setattr(setup_api, "MQTT_CONNECT_WAIT_SECONDS", 0.2)
    body = admin_client.post("/api/setup/mqtt", json=BROKER).json()
    assert body["connected"] is False and body["state"] == "connecting"


def test_the_frigate_prefix_changes_without_retyping_the_broker(admin_client, app, broker):
    admin_client.post("/api/setup/mqtt", json={**BROKER, "password": "pw"})
    body = admin_client.patch("/api/setup/mqtt", json={"frigate_prefix": "nvr"}).json()
    assert body["connection"]["frigate_prefix"] == "nvr"
    assert body["connection"]["host"] == "broker.example"
    assert app.state.ctx.mqtt_config.get_password() == "pw"
    assert app.state.ctx.camera_rules._prefix == "nvr"  # noqa: SLF001 - re-attached
    assert admin_client.get("/api/setup/mqtt").json()["connection"]["frigate_prefix"] == "nvr"
    assert admin_client.patch("/api/setup/mqtt", json={"frigate_prefix": "a/#"}).status_code == 422


def test_the_prefix_needs_a_broker_first(admin_client):
    assert admin_client.patch("/api/setup/mqtt", json={"frigate_prefix": "nvr"}).status_code == 409
