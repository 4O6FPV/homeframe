"""Adoption mode: a Pi with no device token yet asks its server for a pairing
code, shows it full screen, and waits to be adopted in the admin (§16.3).

The code is the security: the admin types what this screen shows, so a
neighbor's server cannot take this Pi and this Pi cannot be claimed from
anywhere it is not seen. The token arrives in the body of this Pi's own
`/api/pair/wait` (only the holder of the start's secret can make that call) and
is kept in the agent's state directory, mode 0600, never in a URL or a log.

While it waits it also says it is here over mDNS (`_homeframe-screen._tcp`),
so the admin's "Found on your network" sees it even before it reaches a server.

The screen is never left blank meanwhile (#252). The code is drawn by a page
of the agent's own, on this machine (setup.py serves it on loopback), which is
up before the server has answered and says in words when it does not ("Can't
reach Homeframe at ... Check this screen's network."). A new Pi on slow Wi-Fi
used to be sent to the server's `/agent/code`, which never loaded: four minutes
of white glass, with "code shown" in the journal. And "shown" is now what the
page itself says (`Screen.rendered`: the document is complete and the code is
drawn in it), not that the browser took an address.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import platform
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent import hwinfo, onscreen
from hadash_agent.logging import get_logger

log = get_logger(__name__)

PAIRED_FILE = "paired.json"
SCREEN_SERVICE = "_homeframe-screen._tcp"
RETRY_SECONDS = 15
SHOW_TRIES = 5
SHOW_RETRY_SECONDS = 3
#: How long a page that was just opened gets to draw the code. The agent's own
#: page asks for its state every two seconds; a Pi 3 loads it in about one.
RENDER_WAIT_S = 6.0
RENDER_POLL_S = 0.5
#: A code that is up is asked about again each round, for this long: one
#: question that went unanswered on a busy Pi is not a code that left.
RECHECK_WAIT_S = 2.0
#: What the server said last: it answered, it cannot be reached, or it
#: answered with an error (`Adoption(server_state=)`).
OK, UNREACHABLE, REFUSED = "ok", "unreachable", "refused"
#: However long a server says a code lives, this screen gives it (and a setup
#: key with it) up after this: a server that keeps saying "waiting" cannot buy
#: itself time to guess the setup key.
CODE_LIFE_MAX_S = 10 * 60


def load_paired(state_dir: Path) -> dict[str, str] | None:
    try:
        data = json.loads((state_dir / PAIRED_FILE).read_text())
    except (OSError, ValueError):
        return None
    if (
        isinstance(data, dict)
        and isinstance(data.get("device_token"), str)
        and data["device_token"]
    ):
        return {k: str(v) for k, v in data.items() if isinstance(v, str)}
    return None


def clear_paired(state_dir: Path) -> bool:
    """Forget the adoption (its key was revoked): next start shows a code."""
    try:
        (state_dir / PAIRED_FILE).unlink()
    except FileNotFoundError:
        return False
    return True


def save_paired(state_dir: Path, delivery: dict[str, Any]) -> dict[str, str]:
    kept = {
        key: str(delivery[key])
        for key in ("device_token", "discovery_secret", "panel_id", "server_url", "pinned_key")
        if delivery.get(key)
    }
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = state_dir / f".{PAIRED_FILE}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(kept, handle)
    os.replace(tmp, state_dir / PAIRED_FILE)
    return kept


def _read(path: str) -> str:
    try:
        return Path(path).read_text(errors="replace").replace("\x00", "").strip()
    except OSError:
        return ""


def hardware() -> dict[str, Any]:
    """What this machine is, for the support table and the tier (no names, no ids)."""
    os_release = dict(
        line.split("=", 1)
        for line in _read("/etc/os-release").splitlines()
        if "=" in line
    )
    memory = 0
    for line in _read("/proc/meminfo").splitlines():
        if line.startswith("MemTotal:"):
            with contextlib.suppress(ValueError, IndexError):
                memory = int(line.split()[1]) // 1024
    return {
        "model": hwinfo.model(),
        "cpu": hwinfo.cpu(),
        "gpu": hwinfo.gpu(),
        "memory_mb": memory or None,
        "os_codename": os_release.get("VERSION_CODENAME", "").strip('"')[:32] or None,
        "os_name": os_release.get("PRETTY_NAME", "").strip('"')[:96] or None,
        "arch": platform.machine()[:32] or None,
    }


def label() -> str:
    model = (hardware().get("model") or "Homeframe screen").split(" Rev ")[0]
    return f"{model} · {socket.gethostname()}"[:64]


def code_url(server_url: str, code: str) -> str:
    """The page that draws the code, from the server the code came from.

    The kiosk opens only http(s) pages (kiosk.navigate), and that is right: so
    the page is the server's `/agent/code`, and the code rides after the `#`,
    which the browser never sends, so it is in no request line or server log.
    Only the code's own characters are kept: it is drawn, never run.
    """
    return f"{server_url.rstrip('/')}/agent/code#{_safe(code)}"


def _safe(code: str) -> str:
    return "".join(ch for ch in code if ch.isalnum() or ch == "-")[:16]


#: Asked of the page that is up: is its document complete, and what code is
#: drawn where a person can see it (`codeText` on the agent's page, `code` on
#: the server's). A page Chromium could not load has neither.
_RENDERED = (
    "(() => { const el = document.getElementById('codeText') || document.getElementById('code');"
    " return JSON.stringify({ready: document.readyState,"
    " code: el && el.getClientRects().length ? (el.textContent || '').trim() : ''}); })()"
)


class Screen:
    """The kiosk as the adoption uses it: put a page up, and ask the page
    itself whether the code is drawn on it."""

    def __init__(
        self,
        kiosk: Any,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._kiosk = kiosk
        self._sleep = sleep
        self._clock = clock

    @property
    def kiosk(self) -> Any:
        """The kiosk itself, for what watches it besides the adoption."""
        return self._kiosk

    def show(self, url: str) -> bool:
        """Open `url`, unless it is the page already up: the agent's page
        redraws itself, and opening it again would only blink."""
        if self._kiosk.committed_url() == url:
            return True
        return bool(self._kiosk.navigate(url))

    def rendered(self, code: str, wait: float = RENDER_WAIT_S) -> bool | None:
        """Whether `code` is drawn on the page: asked until it is, for at
        most `wait` seconds. None when the page cannot be asked at all (no
        DevTools client on this machine): the old word, "the browser took
        it", is then all there is."""
        if self._kiosk._resolve_evaluator() is None:
            return None
        want = _safe(code)
        end = self._clock() + wait
        while True:
            answer = self._kiosk.ask_page(_RENDERED)
            if (
                want
                and isinstance(answer, dict)
                and answer.get("ready") == "complete"
                and _safe(str(answer.get("code") or "")) == want
            ):
                return True
            if self._clock() >= end:
                return False
            self._sleep(RENDER_POLL_S)


class Advertiser:
    """`avahi-publish-service` while waiting; nothing when it is not installed."""

    def __init__(self, popen: Callable[..., Any] = subprocess.Popen) -> None:
        self._popen = popen
        self._proc: Any = None

    def start(self, name: str, model: str | None) -> None:
        if self._proc is not None:
            return
        try:
            self._proc = self._popen(
                [
                    "avahi-publish-service",
                    name[:63],
                    SCREEN_SERVICE,
                    "9",
                    f"name={name[:63]}",
                    f"model={(model or '')[:63]}",
                    "state=adopting",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            log.info("adopt_mdns_unavailable", error=str(exc))

    def stop(self) -> None:
        if self._proc is not None:
            with contextlib.suppress(Exception):
                self._proc.terminate()
            self._proc = None


Post = Callable[[str, dict[str, Any], float], dict[str, Any] | None]


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not a number a server may send")


class _Http:
    """POST JSON, answer a dict or None. `refused` says which kind of None
    the last one was: the server answered with an error, or nothing did."""

    def __init__(self) -> None:
        self.refused = False

    def __call__(self, url: str, body: dict[str, Any], timeout: float) -> dict[str, Any] | None:
        self.refused = False
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                answer = json.loads(response.read(), parse_constant=_no_constant)
            return answer if isinstance(answer, dict) else None
        except urllib.error.HTTPError as exc:
            self.refused = True
            log.warning(
                "adopt_refused", status=exc.code, path=urllib.parse.urlsplit(url).path
            )
            return None
        except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
            log.warning("adopt_server_unreachable", error=str(exc))
            return None


_post = _Http()


class Adoption:
    """Start → show the code → wait, round again when a code expires, until
    adopted. Returns what was delivered (token, discovery secret, panel id)."""

    def __init__(
        self,
        server_url: str,
        *,
        show: Callable[[str], bool],
        notify: Callable[[str], None],
        post: Post = _post,
        advertiser: Advertiser | None = None,
        sleep: Callable[[float], None] = time.sleep,
        name: str | None = None,
        code_page: Callable[[dict[str, Any]], str] | None = None,
        start_body: Callable[[], dict[str, Any]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        not_on_screen: Callable[[], str | None] | None = None,
        rendered: Callable[..., bool | None] | None = None,
        waiting_page: Callable[[], str] | None = None,
        server_state: Callable[[str, bool], None] | None = None,
    ) -> None:
        # Whether the code is really drawn on the page (Screen.rendered).
        self._rendered = rendered
        # The agent's own page, put up before the server has answered, so
        # the screen says what it is waiting for (setup.py).
        self._waiting_page = waiting_page
        self._waiting_up = False
        self._waiting_tried = False
        # Told after every call to the server: OK, UNREACHABLE or REFUSED,
        # and whether a code is still up (the page says it in words).
        self._server_state = server_state
        # Why a code the browser took still cannot be read off the glass
        # (onscreen.py: a desktop has the display, seatd is not running),
        # or None. The server is told "not shown", and why.
        self._not_on_screen = not_on_screen
        self._why_not: str | None = None
        self.server_url = server_url.rstrip("/")
        self._show = show
        self._notify = notify
        self._post = post
        self._advertiser = advertiser or Advertiser()
        self._sleep = sleep
        self._name = name
        # Where the code is shown: the server's own page (a screen installed by
        # the one line), or the agent's setup page (setup.py), which also shows
        # the server's name and key check.
        self._code_page = code_page
        # More for each start: a screen from an image offers a new setup key
        # every time (setup.py).
        self._start_body = start_body
        self._clock = clock
        self.started: dict[str, Any] = {}

    def run(self, stop: Callable[[], bool] = lambda: False) -> dict[str, Any] | None:
        name = self._name or label()
        self._advertiser.start(name, hardware().get("model"))
        try:
            while not stop():
                self._notify("WATCHDOG=1")
                self._show_waiting(first=not self._waiting_tried, again=True)
                body: dict[str, Any] = {"kind": "agent", "label": name}
                if self._start_body:
                    body.update(self._start_body())
                started = self._post(f"{self.server_url}/api/pair/start", body, 15)
                if (
                    not started
                    or not isinstance(started.get("pair_id"), str)
                    or not isinstance(started.get("secret"), str)
                ):
                    self._tell(self._failure() if started is None else REFUSED, False)
                    self._notify("STATUS=Waiting for the Homeframe server")
                    self._idle(RETRY_SECONDS)
                    continue
                self._tell(OK, False)
                log.info("adopt_code_started", expires_in=started.get("expires_in"))
                delivered = self._wait(started, stop)
                if delivered:
                    return delivered
        finally:
            self._advertiser.stop()
        return None

    def _show_waiting(self, *, first: bool = False, again: bool = False) -> None:
        """Put the agent's page up while there is no code yet. At the very
        first start the browser may not be listening: a few quick tries, as
        for the code; after that one try a round."""
        if self._waiting_page is None:
            return
        if self._waiting_up and (not again or self._rendered is None):
            # Up, as far as anyone can tell. (`again`: once a round it is
            # shown again, which is nothing when it is still there and puts
            # it back when the browser restarted; without a way to ask the
            # page that would blink, so it is left.)
            return
        self._waiting_tried = True
        url = self._waiting_page()
        for attempt in range(SHOW_TRIES if first else 1):
            if self._show(url):
                if not self._waiting_up:
                    log.info("adopt_waiting_shown")
                self._waiting_up = True
                return
            self._waiting_up = False
            if first and attempt + 1 < SHOW_TRIES:
                self._sleep(SHOW_RETRY_SECONDS)

    def _idle(self, seconds: float) -> None:
        """Wait before asking the server again, still trying to get the
        agent's page onto a browser that was not up."""
        left = seconds
        while left > 0:
            step = min(SHOW_RETRY_SECONDS, left)
            self._sleep(step)
            left -= step
            self._show_waiting()

    def _failure(self) -> str:
        return REFUSED if getattr(self._post, "refused", False) else UNREACHABLE

    def _tell(self, reach: str, code_up: bool) -> None:
        if self._server_state is None:
            return
        try:
            self._server_state(reach, code_up)
        except Exception as exc:  # noqa: BLE001 - words on a page; the pairing goes on
            log.debug("server_state_failed", error=str(exc))

    def _put_up(self, url: str, code: str) -> tuple[bool, bool]:
        """Open the code's page and ask it whether the code is drawn.
        (shown, try again at once): a browser that is not listening yet is
        asked again in seconds; a page that came up without the code is not."""
        if not self._show(url):
            return False, True
        if self._rendered is None or self._rendered(code) is not False:
            return True, False
        # The browser took the address and the code is not on the glass: the
        # page did not load (a server's page over a network that is not
        # there), or loaded as something else. Not "shown".
        log.warning("adopt_code_not_rendered")
        return False, False

    def _wait(
        self, started: dict[str, Any], stop: Callable[[], bool]
    ) -> dict[str, Any] | None:
        self.started = started
        code = str(started.get("code", ""))
        url = (
            self._code_page(started)
            if self._code_page
            else code_url(self.server_url, code)
        )
        shown = False
        misses = 0
        try:
            life = float(started.get("expires_in") or CODE_LIFE_MAX_S)
        except (TypeError, ValueError):
            life = CODE_LIFE_MAX_S
        if not math.isfinite(life) or life <= 0:
            life = CODE_LIFE_MAX_S
        life = min(life, CODE_LIFE_MAX_S)
        deadline = self._clock() + life
        while not stop():
            self._notify("WATCHDOG=1")
            if self._clock() >= deadline:
                log.info("adopt_code_expired")
                return None
            if not shown:
                # Until the browser takes it: right after the first boot's
                # restart it is not listening yet. A few quick tries, then the
                # server hears whether the code is up, and the admin says so
                # ("Starting its screen").
                for attempt in range(SHOW_TRIES):
                    shown, again = self._put_up(url, code)
                    if shown or not again or attempt + 1 == SHOW_TRIES:
                        break
                    self._sleep(SHOW_RETRY_SECONDS)
                if shown:
                    log.info("adopt_code_shown")
                    self._notify("STATUS=Showing a pairing code")
                else:
                    log.warning("adopt_code_not_shown")
                    self._notify("STATUS=Waiting for the browser to show the pairing code")
            elif self._rendered is not None and self._rendered(code, RECHECK_WAIT_S) is False:
                # It was up, and is not now (the browser restarted, say):
                # said to the server this round, put back the next.
                log.warning("adopt_code_gone")
                shown = False
            why_not = self._screen_reason() if shown else None
            body = {
                "pair_id": started["pair_id"],
                "secret": started["secret"],
                "shown": shown and not why_not,
            }
            if why_not:
                body["why_not"] = why_not
            answer = self._post(f"{self.server_url}/api/pair/wait", body, 35)
            if answer is None:
                self._tell(self._failure(), True)
                misses += 1
                if misses >= 4:
                    return None
                self._sleep(RETRY_SECONDS)
                continue
            self._tell(OK, True)
            misses = 0
            state = answer.get("status")
            if state == "paired" and (
                isinstance(answer.get("token"), str) and answer["token"]
                or isinstance(answer.get("sealed"), dict)
            ):
                log.info("adopt_paired", panel=answer.get("panel_id"))
                delivered = {
                    # A screen from an image gets it sealed (setup.unseal).
                    "device_token": answer.get("token") or "",
                    "discovery_secret": answer.get("discovery_secret"),
                    "panel_id": answer.get("panel_id"),
                    "server_url": self.server_url,
                }
                # A screen from an image: checked before anything is kept
                # (setup.adopt_from_image); never saved.
                for key in ("update_key", "pin_tag", "sealed"):
                    if answer.get(key):
                        delivered[key] = answer[key]
                return delivered
            if state != "waiting":
                return None
        return None

    def _screen_reason(self) -> str | None:
        if self._not_on_screen is None:
            return None
        try:
            why_not = self._not_on_screen()
        except Exception as exc:  # noqa: BLE001 - the pairing goes on without it
            log.debug("screen_check_failed", error=str(exc))
            return self._why_not
        if why_not != self._why_not:
            self._why_not = why_not
            self._notify(
                "STATUS=The pairing code is not on the screen: " + onscreen.explain(why_not)
                if why_not
                else "STATUS=Showing a pairing code"
            )
        return why_not

    def cancel(self) -> None:
        """Give the code up (the person said this is not their Homeframe)."""
        if self.started.get("pair_id"):
            self._post(
                f"{self.server_url}/api/pair/cancel",
                {"pair_id": self.started["pair_id"], "secret": self.started.get("secret", "")},
                10,
            )
            self.started = {}
