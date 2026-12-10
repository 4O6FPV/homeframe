"""The agent's server client — the replacement for its MQTT connection."""

from __future__ import annotations

import json
import urllib.error

import pytest

from hadash_agent.server import ServerClient


class FakeResponse:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode()

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def client(handler):
    seen = []

    def opener(request, **kwargs):
        seen.append(request)
        return handler(request)

    c = ServerClient("https://homeframe.lan/", "tok-123", opener=opener)
    return c, seen


def test_config_is_fetched_with_the_device_token() -> None:
    """Keyed off the token, never a panel id: an agent cannot ask for another
    panel's configuration even by accident."""
    c, seen = client(lambda _r: FakeResponse({"panel": {"id": "kitchen"}}))
    assert c.fetch_config()["panel"]["id"] == "kitchen"
    assert seen[0].headers["X-panel-token"] == "tok-123"
    assert seen[0].full_url == "https://homeframe.lan/api/agent/config"


def test_a_trailing_slash_does_not_produce_a_double_slash() -> None:
    c, seen = client(lambda _r: FakeResponse({}))
    c.fetch_config()
    assert "//api" not in seen[0].full_url.replace("https://", "")


def test_report_posts_the_agents_state() -> None:
    c, seen = client(lambda _r: FakeResponse({"ok": True, "dashboard_id": "kitchen"}))
    reply = c.report(screen_state="off", touched=True)
    assert reply["dashboard_id"] == "kitchen"
    body = json.loads(seen[0].data)
    assert body == {"screen_state": "off", "touched": True}


@pytest.mark.adversarial
def test_a_revoked_token_is_reported_distinctly(caplog) -> None:
    """The usual cause is a token revoked in the admin, and a generic
    "connection failed" sends someone to look at the network instead."""

    def handler(request):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)

    c, _seen = client(handler)
    with caplog.at_level("ERROR"):
        assert c.fetch_config() is None
    assert "server_rejected_token" in caplog.text


@pytest.mark.adversarial
def test_a_rejection_from_an_adopted_address_counts_as_unreachable(caplog) -> None:
    """security-3's other half: a host adopted over mDNS that does not know
    this panel's token is not our server. That is not "token revoked" — it
    is a wrong host — and it must send the agent home, not to the admin."""

    def handler(request):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)

    c, _seen = client(handler)
    c.repoint("http://192.0.2.50:8080")
    with caplog.at_level("WARNING"):
        assert c.fetch_config() is None
    assert c.rejected_by_adopted is True
    assert c.unreachable_streak == 1
    assert c.home_url == "https://homeframe.lan"
    assert "server_rejected_by_adopted" in caplog.text
    assert "server_rejected_token" not in caplog.text


@pytest.mark.adversarial
def test_a_rejection_from_the_home_address_does_not(caplog) -> None:
    # At the toml's own address a 401 keeps its old meaning.

    def handler(request):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)

    c, _seen = client(handler)
    with caplog.at_level("ERROR"):
        assert c.fetch_config() is None
    assert c.rejected_by_adopted is False
    assert c.unreachable_streak == 0
    assert "server_rejected_token" in caplog.text


def test_rejections_from_home_are_counted_until_one_succeeds() -> None:
    answers = iter([401, 403, 401, None, 401])

    def handler(request):
        code = next(answers)
        if code:
            raise urllib.error.HTTPError(request.full_url, code, "No", {}, None)
        return FakeResponse({})

    c, _seen = client(handler)
    for _ in range(3):
        c.fetch_config()
    assert c.rejected_streak == 3
    c.fetch_config()
    assert c.rejected_streak == 0, "one answer means the token works"
    c.fetch_config()
    assert c.rejected_streak == 1


@pytest.mark.adversarial
def test_an_unreachable_server_returns_none_rather_than_raising() -> None:
    """The agent's whole design is that this is survivable."""

    def handler(_request):
        raise OSError("no route to host")

    c, _seen = client(handler)
    assert c.fetch_config() is None
    assert c.report(screen_state="on") is None


@pytest.mark.adversarial
def test_a_garbage_response_does_not_crash_the_agent() -> None:
    class Garbage:
        def read(self):
            return b"<html>504 gateway timeout</html>"

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    c, _seen = client(lambda _r: Garbage())
    assert c.fetch_config() is None


# --- the directive socket: application-level liveness -------------------------
#
# The transport lies. uvicorn answers protocol pings from its own layer even
# after the server has reaped this connection's subscription, so the desk agent
# spent 14 hours parked in recv() on a socket that would never carry another
# directive — the pings kept feeding the read, the timeout never fired, and the
# close() after the loop was skipped by the exception path, leaving the socket
# ESTAB for the life of the process. Liveness therefore counts application
# frames only, and close lives in a finally.


class FakeABNF:
    OPCODE_TEXT = 0x1
    OPCODE_BINARY = 0x2
    OPCODE_CLOSE = 0x8
    OPCODE_PING = 0x9
    OPCODE_PONG = 0xA


class FakeSocketTimeout(Exception):
    pass


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now


class FakeSock:
    """A scripted directive socket. Items are (kind, payload, advance): 'text'
    carries a directive dict, 'ping'/'close' are control frames, 'timeout'
    raises the library's timeout, 'raise' raises payload. `advance` moves the
    fake clock before the frame is delivered, standing in for the wait."""

    def __init__(self, script, clock=None):
        self.script = list(script)
        self.clock = clock
        self.sent: list[str] = []
        self.closed = False

    def recv_data(self, control_frame=False):
        assert control_frame, (
            "without control_frame=True the transport's pings feed recv "
            "invisibly and the loop never regains control — the exact bug"
        )
        if not self.script:
            raise OSError("script exhausted")
        kind, payload, *rest = self.script.pop(0)
        if self.clock is not None and rest:
            self.clock.now += rest[0]
        if kind == "text":
            return FakeABNF.OPCODE_TEXT, json.dumps(payload).encode()
        if kind == "ping":
            return FakeABNF.OPCODE_PING, b""
        if kind == "close":
            return FakeABNF.OPCODE_CLOSE, b""
        if kind == "timeout":
            raise FakeSocketTimeout()
        raise payload

    def send(self, raw):
        self.sent.append(raw)

    def close(self):
        self.closed = True


def listen_with(monkeypatch, socks, *, clock=None, **kwargs):
    """Drive listen() through the scripted sockets; it stops when they run out."""
    import sys
    import threading
    import types

    stop = threading.Event()
    supply = list(socks)

    def create_connection(_url, **_kw):
        if not supply:
            stop.set()
            raise OSError("no more sockets")
        return supply.pop(0)

    module = types.SimpleNamespace(
        create_connection=create_connection,
        ABNF=FakeABNF,
        WebSocketTimeoutException=FakeSocketTimeout,
    )
    monkeypatch.setitem(sys.modules, "websocket", module)
    if clock is not None:
        monkeypatch.setattr("hadash_agent.server.time", clock)

    c, _seen = client(lambda _r: FakeResponse({}))
    received: list[dict] = []
    c.listen(received.append, stop=stop, backoff=0.001, **kwargs)
    return received


def test_directives_reach_the_callback_and_hello_does_not(monkeypatch) -> None:
    sock = FakeSock(
        [
            ("text", {"type": "hello"}),
            ("text", {"type": "screen_power", "on": True}),
        ]
    )
    received = listen_with(monkeypatch, [sock])
    assert received == [{"type": "screen_power", "on": True}]
    assert sock.closed is True


def test_a_server_ping_is_answered_and_not_dispatched(monkeypatch) -> None:
    sock = FakeSock([("text", {"type": "ping"})])
    received = listen_with(monkeypatch, [sock])
    assert received == []
    assert {"type": "pong"} in [json.loads(raw) for raw in sock.sent]


def test_the_agent_heartbeats_the_application_layer(monkeypatch) -> None:
    clock = FakeTime()
    sock = FakeSock([("timeout", None, 25), ("timeout", None, 5)], clock=clock)
    listen_with(monkeypatch, [sock], clock=clock, heartbeat_seconds=20)
    assert {"type": "ping"} in [json.loads(raw) for raw in sock.sent], (
        "the write is also what turns a half-open socket into a visible RST"
    )


@pytest.mark.adversarial
def test_protocol_pings_alone_do_not_count_as_liveness(monkeypatch, caplog) -> None:
    """The desk zombie: a transport that answers pings forever in front of an
    application that will never speak again. Three silent heartbeats and the
    agent declares the socket dead and reconnects, rather than blocking on it
    for 14 hours."""
    clock = FakeTime()
    sock = FakeSock([("ping", None, 20)] * 4, clock=clock)
    with caplog.at_level("WARNING"):
        listen_with(
            monkeypatch, [sock], clock=clock,
            heartbeat_seconds=20, max_missed_heartbeats=3,
        )
    assert "directive_socket_stale" in caplog.text
    assert sock.closed is True
    assert len(sock.script) == 1, "it gave up before the transport did"


def test_application_frames_keep_the_socket_alive(monkeypatch, caplog) -> None:
    # The other half: a server that answers our pings (or says anything at
    # all) is alive, however long the directive silence.
    clock = FakeTime()
    sock = FakeSock([("text", {"type": "pong"}, 40)] * 4, clock=clock)
    with caplog.at_level("WARNING"):
        listen_with(
            monkeypatch, [sock], clock=clock,
            heartbeat_seconds=20, max_missed_heartbeats=3,
        )
    assert "directive_socket_stale" not in caplog.text


@pytest.mark.adversarial
def test_the_socket_is_closed_on_the_exception_path(monkeypatch) -> None:
    """The leak found live on the desk: close() sat after the inner loop, the
    recv error skipped it, and the half-open socket stayed ESTAB for 25+
    minutes with the thread parked elsewhere."""
    sock = FakeSock([("raise", OSError("reset by peer"))])
    listen_with(monkeypatch, [sock])
    assert sock.closed is True


def test_the_first_loss_after_a_healthy_socket_is_a_warning(
    monkeypatch, caplog
) -> None:
    """The desk lost its directive channel for 14 hours and produced nothing
    above debug. The first failure after a working socket must be visible at
    the fleet's served WARNING level; the retries while the server stays down
    remain debug noise."""
    import logging as stdlib_logging

    sock = FakeSock([("raise", OSError("died"))])
    with caplog.at_level(stdlib_logging.DEBUG, logger="hadash_agent.server"):
        listen_with(monkeypatch, [sock])

    lost = [
        r for r in caplog.records
        if "directive_socket_lost" in r.getMessage()
    ]
    assert len(lost) == 1
    assert lost[0].levelno == stdlib_logging.WARNING
    retries = [
        r for r in caplog.records
        if "directive_socket_error" in r.getMessage()
    ]
    assert all(r.levelno == stdlib_logging.DEBUG for r in retries)
    assert retries, "the follow-up connect failure stays at debug"


def test_listen_without_websocket_client_degrades_rather_than_dying(monkeypatch, caplog) -> None:
    """Missing an optional dependency should make the panel slower to respond,
    not unable to be controlled at all."""
    import builtins
    import threading

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "websocket":
            raise ImportError("no module named websocket")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    c, _seen = client(lambda _r: FakeResponse({}))
    with caplog.at_level("WARNING"):
        c.listen(lambda _d: None, stop=threading.Event())
    assert "websocket_client_missing" in caplog.text


# --- what this machine is, with the config request (#251) --------------------


def test_the_config_request_says_what_the_machine_is() -> None:
    """So the first flags served are the ones for this machine, and a screen
    just paired restarts its browser once, not twice."""
    c, seen = client(lambda _r: FakeResponse({}))
    c.fetch_config(hardware={"model": "Raspberry Pi 5 Model B Rev 1.0", "gpu": None, "memory_mb": 8062})
    said = json.loads(seen[0].headers["X-agent-hardware"])
    assert said == {"model": "Raspberry Pi 5 Model B Rev 1.0", "memory_mb": 8062}
    # Still the GET an older server answers.
    assert seen[0].get_method() == "GET" and seen[0].data is None


def test_the_hardware_header_is_plain_ascii() -> None:
    """A header cannot carry more; a model name with an accent must not cost the config."""
    c, seen = client(lambda _r: FakeResponse({}))
    c.fetch_config(hardware={"model": "Mini PC Édition ™"})
    raw = seen[0].headers["X-agent-hardware"]
    assert raw.isascii() and "\n" not in raw
    assert json.loads(raw)["model"] == "Mini PC Édition ™"


def test_nothing_to_say_or_too_much_sends_no_header() -> None:
    c, seen = client(lambda _r: FakeResponse({}))
    c.fetch_config()
    c.fetch_config(hardware={"model": None})
    c.fetch_config(hardware={"model": "x" * 5000})
    assert all("X-agent-hardware" not in request.headers for request in seen)
    assert len(seen) == 3
