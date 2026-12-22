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
- **What was heard, and the answer.** The words Home Assistant understood
  and the words of its reply are on the same server's other address
  (version 1 of the peripheral API; version 2 has the state and no words),
  so a second connection is held there for those two messages alone. They go
  to the page with the state, for the pill, and nowhere else: not to the
  log, not to the report, not to the server.
- **Mute** is a command on the same socket.
- **Realtime voice** (#241, docs/REALTIME-VOICE.md): when the server says
  `realtime` for this screen, the agent keeps `/run/hadash/voice-realtime`,
  and the satellite (patched at install, lib/sound.sh
  `hadash_voice_realtime_handoff`) says it heard its wake word and starts no
  Home Assistant pipeline. The agent tells the page (`homeframe-realtime`),
  which opens the server's realtime session with its own microphone and
  plays the answer (frontend runtime/realtime-voice.js). When the server
  says `voice_handback` (no key, or the provider failed), the satellite is
  asked to start Home Assistant's pipeline for the request after all
  (`listening_start`, the same as a button press).
- **Talking over Home Assistant's answer, and follow-ups** (#241, the same
  as realtime voice): the page hears the person over the answer
  (runtime/ha-voice-turns.js, runtime/barge-in.js) and the server says
  `voice_turn`; the satellite is asked to stop the answer (`listening_stop`,
  which cuts the reply as its "stop" word does) and to listen again
  (`listening_start`). With the house's follow-up setting `always`, the
  satellite listens again after every answer, as it does by itself when Home
  Assistant's answer asks something back (`continue_conversation`).
- **Its own volume.** The satellite has a playback level of its own (the
  media player Home Assistant shows), on top of the speaker's: the socket
  says it (`volume_status`), and the admin's speaker test plays at it, so
  the test is as loud as a reply (av.py `speaker_test`).
- **Wake word sensitivity.** The satellite has no argument and no socket
  command for it: it reads it from its preferences file when it starts.
  The admin's choice is written there and the satellite started again
  (`_sensitivity`).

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


#: The longest run of words handed to the page: the pill shows two lines.
MAX_WORDS = 300


def page_script(state: str, text: str = "") -> str:
    """The script that tells the page: the tablet app's `homeframe-voice`
    event, and `__hfVoice` for a page that loads mid-run. `text` is what was
    heard (while it thinks) or the answer (while it replies), as the tablet
    app sends it. JSON with every character outside ASCII escaped is a
    JavaScript literal, whatever was said."""
    said: dict[str, Any] = {"state": state, "source": "wall"}
    if text:
        said["text"] = text
    detail = json.dumps(said)
    return (
        f"(()=>{{const d={detail};window.__hfVoice=d;"
        "window.dispatchEvent(new CustomEvent('homeframe-voice',{detail:d}));return 'ok'})()"
    )


def realtime_script() -> str:
    """The script that tells the page to open a realtime session: the wake
    word was heard and the satellite left it to the page."""
    return ("(()=>{window.dispatchEvent(new CustomEvent('homeframe-realtime',"
            "{detail:{action:'start',source:'wall'}}));return 'ok'})()")


#: After the satellite was asked to stop an answer, it is asked to listen
#: again this much later: its own end of the answer comes first.
BARGE_RESTART_S = 0.15


def _later(seconds: float, call: Callable[[], Any]) -> Any:
    timer = threading.Timer(seconds, call)
    timer.daemon = True
    timer.start()
    return timer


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
        # Fast conversation (#241): when Home Assistant's answer asks
        # something back (2025.4 or later, `continue_conversation`), the
        # microphone opens again without the wake word; this chime says so.
        # Saying "stop" while it talks stops the answer (the stop model is
        # always loaded), and it starts speaking as soon as Home Assistant
        # streams the first words (`tts_start_streaming`).
        "--enable-continue-conversation-sound", "1",
    ]


#: The admin's wake word sensitivity: how much further from certain a sound
#: may be and still wake the screen, as a factor on the wake word model's own
#: margin (1 - its `probability_cutoff`). "more" doubles the margin: okay_nabu
#: wakes from 0.70 where its model says 0.85, hey_jarvis from 0.94 for 0.97.
SENSITIVITY = {"less": 0.5, "more": 2.0, "most": 4.0}


def threshold(cutoff: float, level: str) -> float:
    """The probability a wake word must reach at this sensitivity."""
    return round(max(0.05, min(0.995, 1.0 - (1.0 - cutoff) * SENSITIVITY[level])), 3)


def model_cutoff(root: Path, word: str) -> float | None:
    """A shipped wake word model's own cutoff, from its manifest; None when
    the manifest is not there or says none."""
    for manifest in sorted((root / "lva" / "wakewords").rglob(f"{word}.json")):
        try:
            cutoff = json.loads(manifest.read_text())["micro"]["probability_cutoff"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if isinstance(cutoff, (int, float)) and not isinstance(cutoff, bool) and 0 < cutoff <= 1:
            return float(cutoff)
    return None


#: The satellite waits for its wake sound to end before it sends what it
#: hears, so the sound is not in the recording; whoever speaks straight on
#: loses the first word or two (first real screen: 2 in 3 of 40 read
#: sentences). With this it listens from the wake word on. Passed only where
#: the microphone cancels the screen's own speaker, so the wake sound is not
#: recorded either way.
LISTEN_DURING_WAKE_SOUND = "--listen-during-wake-sound"

#: What lib/sound.sh writes into the satellite's source with the hand-over.
HANDOFF_MARK = "Homeframe: realtime voice (#241)"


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
        # Kept while the server says realtime voice for this screen: the
        # patched satellite reads it at each wake word.
        self._realtime_flag = run_dir / "voice-realtime"
        # The satellite's `idle` straight after a handed-over wake word is
        # not the page's business: the page's session has the light then.
        self._skip_idle = False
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
        # The sensitivity last written to the satellite's preferences (and
        # for which wake words); None until the note of it is read.
        self._sensitivity_set: str | None = None
        self._asked_install = False
        self._stop = threading.Event()
        self._listener: threading.Thread | None = None
        self._words_listener: threading.Thread | None = None
        self._socket: Any = None
        self._words_socket: Any = None
        self._lock = threading.Lock()
        # What was heard and the answer in the run under way, for the page
        # only; and one teller of the page at a time (two sockets, two threads).
        self._heard_words = ""
        self._reply_words = ""
        self._saying = threading.RLock()
        # What is reported: `service` is the unit as the agent has it, and
        # `satellite` what the satellite last said it is doing.
        self.service = "off"
        self.satellite = "idle"
        self.connected: bool | None = None
        # The satellite's own playback level, percent, as it last said it.
        self.volume: int | None = None
        self.why: str | None = None
        self._sent: dict | None = None
        self._ducked = False
        # The satellite's own word for what it does now (`tts` is Home
        # Assistant's answer, `announce` an announcement), and whether the
        # next `idle` is one this agent asked for (a barge-in): no follow-up then.
        self._raw = "idle"
        self._asked_stop = False
        self._timer: Callable[[float, Callable[[], None]], Any] = _later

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
                    ("enabled", "wake_word", "second_wake_word", "device_name", "muted",
                     "sensitivity", "realtime", "follow_up")}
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
        self._keep_realtime(bool(self._settings.get("realtime")))
        if self._sensitivity() or restart:
            self._signal()
        if self.service not in ("running", "starting"):
            self._set("starting")
        self._listen()

    def _sensitivity(self) -> bool:
        """Write the admin's wake word sensitivity where the satellite reads
        it: `wake_word_1_sensitivity` and `wake_word_2_sensitivity` in its
        preferences file, the probability each word must reach. True when
        the file changed, so the satellite starts again and reads it.

        Once per choice (a note beside the file says what was written, for
        which words): a value set in Home Assistant afterwards is the
        satellite's own and holds until the admin chooses again. Not before
        the satellite has stored its wake words: its first start replaces a
        stored sensitivity with the model's own. "Standard" takes the stored
        values away, and the satellite goes back to each model's cutoff."""
        level = self._settings.get("sensitivity")
        level = level if level in SENSITIVITY else None
        first = self._settings.get("wake_word")
        second = self._settings.get("second_wake_word") or ""
        want = f"{level}:{first}:{second}" if level else ""
        note = self._dir / "sensitivity"
        if self._sensitivity_set is None:
            try:
                self._sensitivity_set = note.read_text().strip()
            except OSError:
                self._sensitivity_set = ""
        if want == self._sensitivity_set:
            return False
        path = self._dir / "preferences.json"
        try:
            stored = json.loads(path.read_text())
        except (OSError, ValueError):
            stored = None
        if not isinstance(stored, dict) or (level and not stored.get("active_wake_words")):
            if not level:
                # Nothing of the satellite's to take a value back from.
                self._note_sensitivity(note, want)
            return False
        values = []
        for word in (first, second):
            cutoff = model_cutoff(self._root, word) if level and word else None
            values.append(threshold(cutoff, level) if level and cutoff is not None else None)
        if level and values[0] is None:
            # No manifest to work from: the satellite keeps its own, and
            # this is not tried again every tick.
            log.warning("voice_sensitivity_no_model", word=first)
            self._note_sensitivity(note, want)
            return False
        stored["wake_word_1_sensitivity"], stored["wake_word_2_sensitivity"] = values
        try:
            temp = path.with_name(f".preferences.{os.getpid()}")
            temp.write_text(json.dumps(stored, ensure_ascii=False, indent=4))
            os.replace(temp, path)
        except OSError as exc:
            log.error("voice_sensitivity_write_failed", error=str(exc))
            return False
        self._note_sensitivity(note, want)
        log.info("voice_sensitivity", choice=level or "standard", first=values[0],
                 second=values[1])
        return True

    def _note_sensitivity(self, note: Path, want: str) -> None:
        self._sensitivity_set = want
        try:
            if want:
                note.write_text(want + "\n")
            else:
                note.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("voice_sensitivity_note_failed", error=str(exc))

    def reply_level(self) -> int | None:
        """The satellite's own playback level, percent, while it runs and
        has said one: what a reply is turned down by before the speaker's
        level. None otherwise."""
        return self.volume if self.service == "running" else None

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

    def realtime(self) -> bool:
        """Whether a wake word here goes to the page's realtime session."""
        return self._realtime_flag.exists()

    def hands_over(self) -> bool:
        """Whether the installed satellite has the realtime hand-over
        (lib/sound.sh `hadash_voice_realtime_handoff`, done at every sound
        setup and update). Without it the flag is never kept: the satellite
        would start Home Assistant's pipeline and the page a session, and
        both would answer."""
        try:
            source = (self._root / "lva" / "linux_voice_assistant" / "satellite.py").read_text()
        except OSError:
            return False
        return HANDOFF_MARK in source

    def _keep_realtime(self, on: bool) -> None:
        on = on and self.hands_over()
        try:
            if on and not self._realtime_flag.exists():
                self._realtime_flag.write_text("1")
                log.info("voice_realtime", on=True)
            elif not on and self._realtime_flag.exists():
                self._realtime_flag.unlink()
                log.info("voice_realtime", on=False)
        except OSError as exc:
            log.warning("voice_realtime_flag_failed", error=str(exc)[:120])

    def hand_back(self) -> None:
        """The server could not take the request by realtime voice: the
        satellite starts Home Assistant's pipeline for it after all."""
        with self._lock:
            sock = self._socket
        if sock is None:
            return
        try:
            sock.send(json.dumps({"command": "listening_start"}))
            log.info("voice_handback")
        except Exception as exc:  # noqa: BLE001
            log.warning("voice_handback_failed", error=str(exc)[:120])

    def _command(self, command: str) -> bool:
        with self._lock:
            sock = self._socket
        if sock is None:
            return False
        try:
            sock.send(json.dumps({"command": command}))
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("voice_command_failed", command=command, error=str(exc)[:120])
            return False

    def barge_in(self) -> bool:
        """The page heard the person talk over Home Assistant's answer: the
        answer stops now and a new turn starts. Only over an answer (not an
        announcement, not a realtime conversation, which the page runs)."""
        if self._raw != "tts" or self.realtime():
            log.info("voice_barge_in_ignored", state=self._raw)
            return False
        self._asked_stop = True
        if not self._command("listening_stop"):
            self._asked_stop = False
            return False
        log.info("voice_barge_in")
        # After the satellite has finished the answer it cut (its own
        # follow-up, when Home Assistant asked something back, wins: a
        # second start is ignored while it listens).
        self._timer(BARGE_RESTART_S, lambda: self._command("listening_start"))
        return True

    def _follow_up(self) -> None:
        """An answer ended and Home Assistant asked nothing back: with the
        house's `always`, listen again without the wake word."""
        if self._settings.get("follow_up") != "always" or self.realtime():
            return
        if self._command("listening_start"):
            log.info("voice_follow_up")

    def _off(self, why: str | None = None) -> None:
        self._keep_realtime(False)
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
        if self._words_listener is None or not self._words_listener.is_alive():
            self._words_listener = threading.Thread(
                target=self._follow_words, name="voice-words", daemon=True)
            self._words_listener.start()

    def _open(self, version: str = "v2") -> Any:
        url = f"ws://127.0.0.1:{PERIPHERAL_PORT}/{version}"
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
                # Not known while nothing says it.
                self.volume = None
            if self._stop.is_set():
                return
            if self.service == "running":
                self._set("starting")
                self._say("idle")
            self._stop.wait(3.0)

    def _follow_words(self) -> None:
        """Hold the satellite's version 1 address for the words of a run:
        what Home Assistant understood and what it answers. Everything else
        said there is the other connection's business. A satellite without
        this address still works: the pill then shows the state alone."""
        while not self._stop.is_set():
            sock = None
            try:
                sock = self._open("v1")
                with self._lock:
                    self._words_socket = sock
                while not self._stop.is_set():
                    try:
                        raw = sock.recv()
                    except Exception as exc:
                        if type(exc).__name__ == "WebSocketTimeoutException":
                            continue
                        raise
                    if not raw:
                        break
                    self.heard_words(raw)
            except Exception as exc:  # noqa: BLE001 - not up yet, or gone: try again
                log.debug("voice_words_socket", error=str(exc)[:120])
            finally:
                with self._lock:
                    self._words_socket = None
                if sock is not None:
                    with contextlib.suppress(Exception):
                        sock.close()
            if self._stop.is_set():
                return
            self._stop.wait(3.0)

    def heard_words(self, raw: Any) -> None:
        """One message from the satellite's version 1 address: `stt_text`
        (what was heard) and `tts_text` (the answer) are kept for the page;
        the rest is ignored. The words can come before or after the state
        they belong to, so a state already on the page is said again with
        them. Never logged."""
        try:
            message = json.loads(raw)
        except (TypeError, ValueError):
            return
        if not isinstance(message, dict) or message.get("event") not in ("stt_text", "tts_text"):
            return
        data = message.get("data")
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str) or not text.strip():
            return
        text = " ".join(text.split())[:MAX_WORDS]
        with self._saying:
            if message["event"] == "stt_text":
                self._heard_words = text
                if self.satellite == "thinking":
                    self._say("thinking", again=True)
            else:
                self._reply_words = text
                if self.satellite == "replying":
                    self._say("replying", again=True)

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
            raw_state = str(data.get("state"))
            if raw_state == "wake_word" and self.realtime():
                # Handed to the page (the satellite started no pipeline).
                self._skip_idle = True
                if self._emit is not None:
                    try:
                        self._emit(realtime_script())
                    except Exception:  # noqa: BLE001 - no page: nothing to answer on
                        log.debug("voice_emit_failed")
                return
            was, self._raw = self._raw, raw_state
            if raw_state == "idle" and was == "tts":
                if self._asked_stop:
                    self._asked_stop = False
                else:
                    self._follow_up()
            elif raw_state != "tts":
                self._asked_stop = False
            state = page_state(raw_state)
            if state == "idle" and self._skip_idle:
                self._skip_idle = False
                return
            self._skip_idle = False
            if state is not None:
                self._say(state)
        elif event == "lva_status":
            status = str(data.get("status") or data.get("state") or "")
            connected = status == "connected" if status else None
            if connected != self.connected:
                self.connected = connected
                if self._on_change:
                    self._on_change()
        elif event == "volume_status":
            # Its own playback level, 0 to 100 (0 while its player is muted).
            volume = data.get("volume")
            level = max(0, min(100, volume)) if isinstance(volume, int) and not isinstance(
                volume, bool) else None
            if level != self.volume:
                self.volume = level
                if self._on_change:
                    self._on_change()

    def _say(self, state: str, *, again: bool = False) -> None:
        with self._saying:
            if state == self.satellite and state != "error" and not again:
                return
            if state in ("idle", "listening"):
                # A run is over, or a new one (a follow-up question too)
                # starts: its words are not the last run's.
                self._heard_words = self._reply_words = ""
            self.satellite = state
            active = state not in ("idle", "error")
            if self._duck is not None and active != self._ducked:
                self._ducked = active
                try:
                    self._duck(active)
                except Exception:
                    log.exception("voice_duck_failed")
            if self._emit is not None:
                text = {"thinking": self._heard_words, "replying": self._reply_words}.get(state, "")
                try:
                    self._emit(page_script(state, text))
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
               "installed": self.installed, "supported": self.supported(),
               "volume": self.reply_level(), "realtime": self.realtime()}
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
            socks = [self._socket, self._words_socket]
        for sock in socks:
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
