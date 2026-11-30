"""Typing into the kiosk browser — FR-P-1.

The panel's on-screen keyboard cannot reach a text field inside a cross-origin
iframe; that is a browser boundary, not a bug. These tests cover the way round
it: the agent asking Chromium, over DevTools, to deliver the keystroke itself.

What is being pinned is the *shape* of what goes on the wire, because that is
what a page's handlers read. A missing `keyCode` on Enter, or a `keydown`
without its `keyup`, both produce a keyboard that looks like it works and
silently does not.
"""

from __future__ import annotations

import json
import sys
import types

import pytest

from hadash_agent.keys import KeyInjector

PAGE_SOCKET = "ws://127.0.0.1:9222/devtools/page/ABC"


class FakeSocket:
    def __init__(self, *, fail_on_send: bool = False) -> None:
        self.sent: list[dict] = []
        self.closed = False
        self._fail_on_send = fail_on_send

    def send(self, raw: str) -> None:
        if self._fail_on_send:
            raise OSError("socket closed")
        self.sent.append(json.loads(raw))

    def recv(self) -> str:
        return json.dumps({"id": len(self.sent), "result": {}})

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def websocket_module(monkeypatch):
    """A stand-in for `websocket-client`, which is an optional dependency."""
    created: list[FakeSocket] = []
    module = types.ModuleType("websocket")

    def create_connection(url, **kwargs):
        socket = FakeSocket()
        socket.url = url
        socket.kwargs = kwargs
        created.append(socket)
        return socket

    module.create_connection = create_connection
    module.created = created
    monkeypatch.setitem(sys.modules, "websocket", module)
    return module


def injector(monkeypatch, *, targets=None):
    """A `KeyInjector` whose DevTools target list is scripted."""
    if targets is None:
        targets = [
            {"type": "background_page", "webSocketDebuggerUrl": "ws://nope"},
            {"type": "page", "webSocketDebuggerUrl": PAGE_SOCKET},
        ]

    instance = KeyInjector()
    monkeypatch.setattr(
        instance,
        "_page_socket_url",
        lambda: next(
            (t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page"), None
        ),
    )
    return instance


# --- printable text --------------------------------------------------------


def test_text_is_inserted_atomically(monkeypatch, websocket_module) -> None:
    keys = injector(monkeypatch)

    assert keys.send(text="chicken") is True

    [socket] = websocket_module.created
    assert [command["method"] for command in socket.sent] == ["Input.insertText"]
    assert socket.sent[0]["params"] == {"text": "chicken"}


def test_it_talks_to_the_page_target_not_an_extension(monkeypatch, websocket_module) -> None:
    keys = injector(monkeypatch)
    keys.send(text="a")
    assert websocket_module.created[0].url == PAGE_SOCKET


def test_the_socket_is_closed_after_every_keystroke(monkeypatch, websocket_module) -> None:
    # Held open, it would go stale the moment the watchdog restarts Chromium,
    # and a stale socket fails silently — which reads as a keyboard that
    # stopped working for no reason.
    keys = injector(monkeypatch)
    keys.send(text="a")
    keys.send(text="b")

    assert len(websocket_module.created) == 2
    assert all(socket.closed for socket in websocket_module.created)


# --- named keys ------------------------------------------------------------


def test_enter_is_a_key_event_with_the_codes_pages_actually_read(
    monkeypatch, websocket_module
) -> None:
    keys = injector(monkeypatch)

    assert keys.send(key="Enter") is True

    [socket] = websocket_module.created
    assert [command["method"] for command in socket.sent] == [
        "Input.dispatchKeyEvent",
        "Input.dispatchKeyEvent",
    ]
    down, up = (command["params"] for command in socket.sent)
    assert down["type"] == "keyDown"
    assert down["key"] == "Enter"
    # Most sites still branch on the legacy numeric code rather than on `key`.
    assert down["windowsVirtualKeyCode"] == 13
    # Enter carries a text payload; without it a form does not submit.
    assert down["text"] == "\r"
    assert up["type"] == "keyUp"


def test_every_key_is_released(monkeypatch, websocket_module) -> None:
    # A page listening for `keyup` — search-as-you-type, mostly — would
    # otherwise see a key held down forever.
    for key in ("Backspace", "Tab", "Escape", "ArrowLeft", "ArrowDown"):
        module_sockets = len(websocket_module.created)
        keys = injector(monkeypatch)
        assert keys.send(key=key) is True
        socket = websocket_module.created[module_sockets]
        types_sent = [command["params"]["type"] for command in socket.sent]
        assert types_sent[-1] == "keyUp", key


def test_a_key_other_than_enter_carries_no_text(monkeypatch, websocket_module) -> None:
    # `text` on Backspace would insert a stray character *and* delete one.
    keys = injector(monkeypatch)
    keys.send(key="Backspace")
    assert "text" not in websocket_module.created[0].sent[0]["params"]


# --- refusals --------------------------------------------------------------


def test_an_unknown_key_is_refused_at_the_agent_too(monkeypatch, websocket_module) -> None:
    # The backend allowlists the same set. Both check, because the agent's
    # directive socket is not something only the backend can reach.
    keys = injector(monkeypatch)
    assert keys.send(key="F1") is False
    assert keys.send(key="Meta") is False
    assert websocket_module.created == []


def test_an_empty_request_does_nothing(monkeypatch, websocket_module) -> None:
    keys = injector(monkeypatch)
    assert keys.send() is False
    assert websocket_module.created == []


def test_no_page_means_no_send(monkeypatch, websocket_module) -> None:
    keys = injector(monkeypatch, targets=[])
    assert keys.send(text="a") is False
    assert websocket_module.created == []


def test_a_dead_socket_is_reported_rather_than_raised(monkeypatch) -> None:
    module = types.ModuleType("websocket")

    def create_connection(_url, **_kwargs):
        raise OSError("connection refused")

    module.create_connection = create_connection
    monkeypatch.setitem(sys.modules, "websocket", module)

    keys = injector(monkeypatch)
    # Chromium restarting mid-sentence must not take the agent's directive
    # thread down with it.
    assert keys.send(text="a") is False


def test_a_send_failure_still_closes_the_socket(monkeypatch) -> None:
    socket = FakeSocket(fail_on_send=True)
    module = types.ModuleType("websocket")
    module.create_connection = lambda _url, **_kwargs: socket
    monkeypatch.setitem(sys.modules, "websocket", module)

    keys = injector(monkeypatch)
    assert keys.send(text="a") is False
    assert socket.closed is True


def test_without_websocket_client_it_declines_rather_than_crashing(monkeypatch) -> None:
    # The dependency is optional; the rest of the agent works without it, and
    # the keyboard should degrade to "does nothing" rather than to a traceback
    # on the directive thread.
    monkeypatch.setitem(sys.modules, "websocket", None)
    keys = injector(monkeypatch)
    assert keys.send(text="a") is False


# --- target discovery ------------------------------------------------------


def test_the_target_is_re_read_every_time(monkeypatch, websocket_module) -> None:
    """A cached target id survives a browser restart as a dead handle."""
    urls = [PAGE_SOCKET, "ws://127.0.0.1:9222/devtools/page/DEF"]
    keys = KeyInjector()
    monkeypatch.setattr(keys, "_page_socket_url", lambda: urls.pop(0))

    keys.send(text="a")
    keys.send(text="b")

    assert [socket.url for socket in websocket_module.created] == [
        PAGE_SOCKET,
        "ws://127.0.0.1:9222/devtools/page/DEF",
    ]


def test_target_discovery_survives_an_unreachable_browser(monkeypatch) -> None:
    keys = KeyInjector()

    def boom(*_args, **_kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert keys._page_socket_url() is None


def test_target_discovery_survives_junk(monkeypatch) -> None:
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self):
            return b"not json"

    monkeypatch.setattr("urllib.request.urlopen", lambda *_a, **_k: Response())
    assert KeyInjector()._page_socket_url() is None
