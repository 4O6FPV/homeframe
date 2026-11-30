"""Typing into the kiosk browser — FR-P-1.

A wall panel has no keyboard, and the panel's own on-screen one cannot reach
text fields inside a cross-origin iframe: synthetic key events do not cross a
frame boundary, and no amount of DOM work changes that. It is a browser
security boundary, not a gap in the implementation.

What *can* reach them is DevTools. `Input.insertText` and `Input.dispatchKeyEvent`
enter the browser above the frame tree, so the keystroke arrives at whatever the
page has focused, in whichever frame — indistinguishable from a keyboard plugged
into the Pi.

Two mechanisms, because they are not interchangeable:

- **Printable text** goes through `Input.insertText`, which inserts a string
  atomically and handles anything a `key` field cannot describe.
- **Enter, Backspace and the arrows** must be dispatched as key *events*, with
  the `keyCode` and `windowsVirtualKeyCode` a page's handlers read. A search box
  that never sees `keydown` for Enter is a search box that does not search.
"""

from __future__ import annotations

import contextlib
import json
import urllib.error
import urllib.request
from typing import Any

from hadash_agent.logging import get_logger

log = get_logger(__name__)

# Only what the panel's keyboard offers. An allowlist because this ends in
# synthetic input to a live browser session; the backend checks the same set,
# and both checking is deliberate — the agent listens on a socket the backend
# is merely the usual source of.
#
# `key` and `code` are the DOM values; the numbers are the legacy `keyCode` and
# Windows virtual key code, which are what most sites still branch on.
KEY_CODES: dict[str, tuple[str, int]] = {
    "Enter": ("Enter", 13),
    "Backspace": ("Backspace", 8),
    "Tab": ("Tab", 9),
    "Escape": ("Escape", 27),
    "ArrowLeft": ("ArrowLeft", 37),
    "ArrowUp": ("ArrowUp", 38),
    "ArrowRight": ("ArrowRight", 39),
    "ArrowDown": ("ArrowDown", 40),
}


class KeyInjector:
    """Sends keystrokes to the kiosk page over the DevTools protocol."""

    def __init__(self, *, cdp_port: int = 9222, timeout: float = 3.0) -> None:
        self._port = cdp_port
        self._timeout = timeout
        self._next_id = 0

    # --- target discovery -------------------------------------------------

    def _page_socket_url(self) -> str | None:
        """The debugger URL of the visible page.

        Re-read every time rather than cached: the watchdog restarts Chromium,
        and a cached target id survives that restart as a dead handle that fails
        silently — which would look exactly like a keyboard that stopped working
        for no reason.
        """
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{self._port}/json/list", timeout=self._timeout
            ) as response:
                targets = json.loads(response.read())
        except (urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError) as exc:
            log.debug("cdp_unreachable", error=str(exc)[:120])
            return None

        if not isinstance(targets, list):
            return None
        for target in targets:
            if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                return target["webSocketDebuggerUrl"]
        return None

    # --- sending ----------------------------------------------------------

    def send(self, *, text: str | None = None, key: str | None = None) -> bool:
        """Type `text`, or press `key`. Returns whether it reached the browser."""
        if text is None and key is None:
            return False
        if key is not None and key not in KEY_CODES:
            log.warning("key_rejected", key=str(key)[:16])
            return False

        try:
            import websocket  # type: ignore[import-untyped]
        except ImportError:
            log.warning(
                "websocket_client_missing",
                hint="the on-screen keyboard needs websocket-client to reach DevTools",
            )
            return False

        url = self._page_socket_url()
        if not url:
            return False

        commands = self._commands(text=text, key=key)
        try:
            # A short-lived connection per keystroke.
            #
            # A held-open socket would be the obvious optimisation and is the
            # wrong one here: Chromium is restarted by the watchdog, the panel
            # types in bursts separated by minutes, and a stale socket fails
            # silently. Reconnecting costs about a millisecond on loopback,
            # which is nothing against the time between two taps on a screen.
            sock = websocket.create_connection(
                url, timeout=self._timeout, origin=f"http://127.0.0.1:{self._port}"
            )
        except Exception as exc:  # noqa: BLE001 - any transport failure is the same answer
            log.debug("cdp_connect_failed", error=str(exc)[:120])
            return False

        try:
            for command in commands:
                sock.send(json.dumps(command))
            # Drain the replies so the send is confirmed before the socket
            # closes; dropping the connection with commands in flight can lose
            # the last one.
            for _ in commands:
                sock.recv()
            return True
        except Exception as exc:  # noqa: BLE001
            log.debug("cdp_send_failed", error=str(exc)[:120])
            return False
        finally:
            with contextlib.suppress(Exception):
                sock.close()

    def _commands(self, *, text: str | None, key: str | None) -> list[dict[str, Any]]:
        if key is not None:
            dom_key, code = KEY_CODES[key]
            # Down *and* up: a page that listens for `keyup` — and plenty do,
            # for search-as-you-type — would otherwise see a key that is still
            # held down forever.
            return [
                self._command(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "rawKeyDown" if key != "Enter" else "keyDown",
                        "key": dom_key,
                        "code": dom_key,
                        "windowsVirtualKeyCode": code,
                        "nativeVirtualKeyCode": code,
                        # Enter carries a text payload; the others do not, and
                        # sending one would insert a stray character.
                        **({"text": "\r"} if key == "Enter" else {}),
                    },
                ),
                self._command(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "key": dom_key,
                        "code": dom_key,
                        "windowsVirtualKeyCode": code,
                        "nativeVirtualKeyCode": code,
                    },
                ),
            ]
        return [self._command("Input.insertText", {"text": text})]

    def _command(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        return {"id": self._next_id, "method": method, "params": params}
