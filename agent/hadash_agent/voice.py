"""The wall screen as a Home Assistant voice satellite (#232).

The satellite itself is the Open Home Foundation's linux-voice-assistant
(Apache-2.0): it speaks the ESPHome protocol, so Home Assistant finds it and
treats it exactly as it treats the tablet app's satellite, and it hears its
wake word on the device. It is installed beside the agent (`/opt/hadash-voice`,
by root: lib/sound.sh) and runs as its own unit (`hadash-voice.service`), never
inside this process: it needs more memory than the agent is allowed.

This module is the agent's half:

- **On and off.** The unit starts while `/run/hadash/voice-on` exists (a path
  unit watches it, and the unit's own `ExecCondition` checks it), with the
  arguments in `<state>/voice/voice.env`. The agent runs as the same user, so
  it stops or restarts the satellite with a signal: no root, no sudo.
- **Its microphone and speaker** are the sound server's defaults, which av.py
  keeps on the devices the admin chose.
- **What it is doing.** The satellite's peripheral API (a websocket on
  127.0.0.1 only) says idle, listening, thinking, replying or error; that goes
  to the page as the `homeframe-voice` event the tablet app sends, so the
  wall wears the same edge light and pill, and the browser's own sound is
  lowered while the satellite listens and speaks.
- **Mute** is a command on the same socket.

Nothing is started, and the microphone is not opened, until the admin turns
the satellite on for this screen.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent.logging import get_logger

log = get_logger(__name__)

VOICE_ROOT = Path("/opt/hadash-voice")
UNIT = "hadash-voice.service"
PERIPHERAL_PORT = 6055
#: The wake words kept on the disk (lib/sound.sh): the tablet app's four,
#: microWakeWord models under Apache-2.0 (licensing/inventory.toml).
WAKE_WORDS = ("okay_nabu", "hey_jarvis", "hey_mycroft", "alexa")
#: The 64-bit machines the satellite's wheels exist for.
MACHINES = ("x86_64", "aarch64")
_WORD = re.compile(r"^[a-z0-9_]{1,64}$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")

#: The satellite's states, as the page's voice indicator knows them
#: (frontend/src/runtime/voice-indicator.js).
STATES = {
    "idle": "idle",
    "wake_word": "listening",
    "listening": "listening",
    "speech_detected": "listening",
    "thinking": "thinking",
    "tts": "replying",
    "announce": "replying",
    "pipeline_error": "error",
}


def page_state(satellite: str) -> str | None:
    """The page's word for a satellite state; None for one it does not know."""
    return STATES.get(satellite)


def page_script(state: str) -> str:
    """The script that tells the page: the tablet app's `homeframe-voice`
    event, and `__hfVoice` for a page that loads mid-run."""
    detail = json.dumps({"state": state, "source": "wall"})
    return (
        f"(()=>{{const d={detail};window.__hfVoice=d;"
        "window.dispatchEvent(new CustomEvent('homeframe-voice',{detail:d}));return 'ok'})()"
    )


def arguments(settings: dict, state_dir: Path, root: Path = VOICE_ROOT) -> list[str] | None:
    """The satellite's command line for these settings; None when they are
    not ones to run (a wake word that is not shipped, a name that is not an
    ESPHome name): nothing a server sends reaches the unit unchecked."""
    name = settings.get("device_name")
    first = settings.get("wake_word")
    second = settings.get("second_wake_word") or ""
    if not isinstance(name, str) or not _NAME.match(name):
        return None
    if first not in WAKE_WORDS or (second and second not in WAKE_WORDS):
        return None
    return [
        # The name Home Assistant shows. linux-voice-assistant 2.1.1 has no
        # argument for the other name it logs ("Device name: lva-<mac>"): that
        # one is made from the network card's address in its __main__.py and
        # is only the ESPHome node name; `--name` is the one people see.
        "--name", name,
        "--wake-model", first,
        "--wake-model-2", second if second != first else "",
        "--wake-word-root-dir", str(root / "lva" / "wakewords"),
        "--preferences-file", str(state_dir / "preferences.json"),
        # State and mute for this agent only: never on the network.
        "--peripheral-host", "127.0.0.1",
        "--peripheral-port", str(PERIPHERAL_PORT),
        "--enable-sendspin-bridge", "0",
    ]


#: The satellite waits for its wake sound to end before it sends what it
#: hears, so the sound is not in the recording; whoever speaks straight on
#: loses the first word or two (first real screen: 2 in 3 of 40 read
#: sentences). With this it listens from the wake word on. Passed only where
#: the microphone cancels the screen's own speaker, so the wake sound is not
#: recorded either way.
LISTEN_DURING_WAKE_SOUND = "--listen-during-wake-sound"


def env_text(args: list[str]) -> str:
    """`voice.env`: one line systemd splits on spaces. Every value passed a
    pattern with no space, quote or `$` in it; an empty one is left out with
    its flag."""
    words = []
    pairs = iter(args)
    for flag in pairs:
        if flag == LISTEN_DURING_WAKE_SOUND:      # a switch: no value follows
            words.append(flag)
            continue
        value = next(pairs)
        if value == "":
            continue
        words += [flag, value]
    return "HADASH_VOICE_ARGS=" + " ".join(words) + "\n"


def _main_pid(run: Callable[..., Any]) -> int | None:
    try:
        done = run(["systemctl", "show", "-p", "MainPID", "--value", UNIT],
                   capture_output=True, timeout=5, check=False, stdin=subprocess.DEVNULL)
        pid = int((done.stdout or b"0").decode().strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return pid if pid > 1 else None


class VoiceService:
    """The satellite, as this screen's settings say it should be."""

    def __init__(
        self,
        state_dir: Path,
        run_dir: Path,
        *,
        root: Path | None = None,
        emit: Callable[[str], Any] | None = None,
        duck: Callable[[bool], Any] | None = None,
        request_install: Callable[[], Any] | None = None,
        install_result: Callable[[], dict | None] | None = None,
        run: Callable[..., Any] = subprocess.run,
        kill: Callable[[int, int], None] = os.kill,
        connect: Callable[[str], Any] | None = None,
        machine: Callable[[], str] = platform.machine,
        on_change: Callable[[], None] | None = None,
        cancels_echo: Callable[[], bool] | None = None,
    ) -> None:
        # Whether the microphone in use has the screen's speaker canceled
        # out of it (av.py `VOICE_SOURCES`).
        self._cancels_echo = cancels_echo
        self._dir = state_dir / "voice"
        self._flag = run_dir / "voice-on"
        self._root = root or VOICE_ROOT
        self._emit = emit
        self._duck = duck
        self._request_install = request_install
        self._install_result = install_result
        self._run = run
        self._kill = kill
        self._connect = connect
        self._machine = machine
        self._on_change = on_change
        self._settings: dict[str, Any] = {}
        self._env: str | None = None
        self._asked_install = False
        self._stop = threading.Event()
        self._listener: threading.Thread | None = None
        self._socket: Any = None
        self._lock = threading.Lock()
        # What is reported: `service` is the unit as the agent has it, and
        # `satellite` what the satellite last said it is doing.
        self.service = "off"
        self.satellite = "idle"
        self.connected: bool | None = None
        self.why: str | None = None
        self._sent: dict | None = None
        self._ducked = False

    # --- what should be -----------------------------------------------------------

    @property
    def installed(self) -> bool:
        return (self._root / "venv" / "bin" / "python").exists() and (
            self._root / "lva" / "linux_voice_assistant").is_dir()

    def supported(self) -> bool:
        return self._machine() in MACHINES

    def apply_settings(self, served: Any) -> None:
        """`voice` as the server serves it. Absent: unchanged."""
        if not isinstance(served, dict):
            return
        settings = {key: served.get(key) for key in
                    ("enabled", "wake_word", "second_wake_word", "device_name", "muted")}
        if settings == self._settings:
            return
        was = self._settings
        self._settings = settings
        if was.get("muted") != settings.get("muted"):
            self._send_mute()
        self.ensure()

    def ensure(self) -> None:
        """Bring the unit to the settings: called on a change and every tick,
        and cheap when nothing is to be done."""
        if not self._settings.get("enabled"):
            self._off()
            return
        if not self.supported():
            self._off("unsupported")
            return
        if not self.installed:
            self._wait_for_install()
            return
        args = arguments(self._settings, self._dir, self._root)
        if args is None:
            self._off("bad_settings")
            return
        if self._listens_during_wake_sound():
            args = [*args, LISTEN_DURING_WAKE_SOUND]
        text = env_text(args)
        restart = False
        if text != self._env:
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                current = None
                with contextlib.suppress(OSError):
                    current = (self._dir / "voice.env").read_text()
                if current != text:
                    if current is not None and _words(current) != _words(text):
                        # Another wake word: the satellite keeps its own
                        # choice once it has one, so it starts over.
                        with contextlib.suppress(OSError):
                            (self._dir / "preferences.json").unlink()
                    (self._dir / "voice.env").write_text(text)
                    restart = current is not None
                self._env = text
            except OSError as exc:
                log.error("voice_env_write_failed", error=str(exc))
                self._set("error", "write_failed")
                return
        try:
            if not self._flag.exists():
                self._flag.write_text("1")
        except OSError as exc:
            log.error("voice_flag_failed", error=str(exc))
            self._set("error", "write_failed")
            return
        if restart:
            self._signal()
        if self.service not in ("running", "starting"):
            self._set("starting")
        self._listen()

    def _wait_for_install(self) -> None:
        result = self._install_result() if self._install_result else None
        if self._asked_install and isinstance(result, dict) and result.get("ok") is False:
            self._set("error", str(result.get("reason") or "install_failed")[:64])
            return
        if not self._asked_install and self._request_install is not None:
            self._asked_install = bool(self._request_install())
            if self._asked_install:
                log.info("voice_install_requested")
        self._set("installing" if self._asked_install else "not_installed")

    def _off(self, why: str | None = None) -> None:
        if self._flag.exists():
            with contextlib.suppress(OSError):
                self._flag.unlink()
            self._signal()
            log.info("voice_stopped", why=why)
        self._asked_install = False
        self._close()
        self._say("idle")
        self._set("off" if why is None else "error", why)

    def _listens_during_wake_sound(self) -> bool:
        try:
            return bool(self._cancels_echo and self._cancels_echo())
        except Exception:  # noqa: BLE001 - a question about devices never stops the satellite
            return False

    def restart(self) -> None:
        """The default microphone is another source now (av.py made a
        microphone array's voice source): the satellite chooses its
        microphone when it starts, so a running one starts again."""
        if self._flag.exists():
            log.info("voice_restart_for_microphone")
            self._signal()

    def _signal(self) -> None:
        """End the running satellite: systemd starts it again when the flag
        still says so, with the arguments as they are now."""
        pid = _main_pid(self._run)
        if pid is None:
            return
        try:
            self._kill(pid, signal.SIGTERM)
        except OSError as exc:
            log.warning("voice_signal_failed", error=str(exc))

    def _set(self, service: str, why: str | None = None) -> None:
        if (service, why) == (self.service, self.why):
            return
        self.service, self.why = service, why
        log.info("voice_service", state=service, why=why)
        if self._on_change:
            self._on_change()

    # --- what it is doing ---------------------------------------------------------

    def _listen(self) -> None:
        if self._listener is not None and self._listener.is_alive():
            return
        self._stop.clear()
        self._listener = threading.Thread(target=self._follow, name="voice-state", daemon=True)
        self._listener.start()

    def _open(self) -> Any:
        url = f"ws://127.0.0.1:{PERIPHERAL_PORT}/v2"
        if self._connect is not None:
            return self._connect(url)
        import websocket  # type: ignore[import-untyped]

        return websocket.create_connection(url, timeout=30)

    def _follow(self) -> None:
        """Hold the satellite's peripheral socket and pass on what it says."""
        while not self._stop.is_set():
            sock = None
            try:
                sock = self._open()
                with self._lock:
                    self._socket = sock
                self._set("running")
                self._send_mute()
                while not self._stop.is_set():
                    try:
                        raw = sock.recv()
                    except Exception as exc:
                        if type(exc).__name__ == "WebSocketTimeoutException":
                            continue
                        raise
                    if not raw:
                        break
                    self.heard(raw)
            except Exception as exc:  # noqa: BLE001 - not up yet, or gone: try again
                log.debug("voice_socket", error=str(exc)[:120])
            finally:
                with self._lock:
                    self._socket = None
                if sock is not None:
                    with contextlib.suppress(Exception):
                        sock.close()
            if self._stop.is_set():
                return
            if self.service == "running":
                self._set("starting")
                self._say("idle")
            self._stop.wait(3.0)

    def heard(self, raw: Any) -> None:
        """One message from the satellite's peripheral API."""
        try:
            message = json.loads(raw)
        except (TypeError, ValueError):
            return
        if not isinstance(message, dict):
            return
        data = message.get("data") if isinstance(message.get("data"), dict) else {}
        event = message.get("event")
        if event == "state":
            state = page_state(str(data.get("state")))
            if state is not None:
                self._say(state)
        elif event == "lva_status":
            status = str(data.get("status") or data.get("state") or "")
            connected = status == "connected" if status else None
            if connected != self.connected:
                self.connected = connected
                if self._on_change:
                    self._on_change()

    def _say(self, state: str) -> None:
        if state == self.satellite and state != "error":
            return
        self.satellite = state
        active = state not in ("idle", "error")
        if self._duck is not None and active != self._ducked:
            self._ducked = active
            try:
                self._duck(active)
            except Exception:
                log.exception("voice_duck_failed")
        if self._emit is not None:
            try:
                self._emit(page_script(state))
            except Exception:  # noqa: BLE001 - the page is not there: nothing to show it on
                log.debug("voice_emit_failed")

    def _send_mute(self) -> None:
        with self._lock:
            sock = self._socket
        if sock is None:
            return
        command = "muted_on" if self._settings.get("muted") else "muted_off"
        try:
            sock.send(json.dumps({"command": command}))
        except Exception as exc:  # noqa: BLE001
            log.warning("voice_mute_failed", error=str(exc)[:120])

    # --- the report and the end ---------------------------------------------------

    def report_fields(self) -> dict:
        """`voice` for the report, when it changed: a steady screen sends
        nothing, and a screen whose satellite was never on says nothing."""
        now = {"service": self.service, "why": self.why, "connected": self.connected,
               "installed": self.installed, "supported": self.supported()}
        if now == self._sent or (self._sent is None and self.service == "off"
                                 and not now["installed"]):
            return {}
        self._sent = now
        return {"voice": now}

    def not_heard(self) -> None:
        self._sent = None

    def _close(self) -> None:
        self._stop.set()
        with self._lock:
            sock = self._socket
        if sock is not None:
            with contextlib.suppress(Exception):
                sock.close()

    def stop(self) -> None:
        """The agent is stopping: the satellite keeps running (it is its own
        unit), only this process's view of it ends."""
        self._close()


def _words(env: str) -> tuple[str, str]:
    """The wake words in a `voice.env` line."""
    parts = env.split()
    found = []
    for flag in ("--wake-model", "--wake-model-2"):
        found.append(parts[parts.index(flag) + 1] if flag in parts[:-1] else "")
    return found[0], found[1]


def install_result(root_state: Path = Path("/var/lib/hadash-update")) -> dict | None:
    """What root's sound setup last said (hadash-helper `sound`)."""
    try:
        data = json.loads((root_state / "sound-result.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def request_sound(run_dir: Path, *, voice: bool, helper: Path = Path(
        "/usr/lib/hadash-agent/hadash-helper")) -> bool:
    """Ask root to set up sound (and the satellite) on this screen: a small
    file the `hadash-sound.path` unit watches. False when there is no helper
    to ask (a screen installed without one)."""
    if not helper.exists():
        return False
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        temp = run_dir / f".sound-request.{os.getpid()}"
        temp.write_text(json.dumps({"voice": bool(voice), "at": int(time.time())}))
        os.replace(temp, run_dir / "sound-request")
    except OSError as exc:
        log.warning("sound_request_failed", error=str(exc))
        return False
    return True
