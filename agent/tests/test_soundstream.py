"""This screen's sound as a stream (soundstream.py), with no sound server.

Pinned:

- only a caller on the home network that names the token is answered;
- the capture runs only while somebody listens, one capture for every
  listener, and ends with the last one;
- the screen's own speaker is silenced by a detour for the browser's streams
  only, which is taken away when the capture ends and at every start;
- the token is never on the capture's command line or in the state file.

ffmpeg and pactl are fakes: nothing here makes or records a sound. The real
tools, with a real browser and no sound card, are tools/pilab/audio-capture.
"""

from __future__ import annotations

import json
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from hadash_agent import soundstream
from hadash_agent.soundstream import (
    SINK,
    Detour,
    Hub,
    Settings,
    allowed,
    browser_inputs,
    capture_argv,
    read_settings,
    remove_null_sink,
)

TOKEN = "t" * 32  # made up, and plainly so

SINK_INPUTS = """Sink Input #60
	Driver: PipeWire
	Sink: 51
	Properties:
		application.name = "Chromium"
		application.process.binary = "chromium"
Sink Input #71
	Driver: PipeWire
	Sink: 51
	Properties:
		application.name = "linux-voice-assistant"
		application.process.binary = "python3.13"
"""


class Pactl:
    """A sound server that knows one speaker, and null sinks as loaded."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.modules: dict[str, str] = {}
        self.inputs = {"60": "51", "71": "51"}
        self.next = 536870913

    def __call__(self, argv, **_kw):
        self.calls.append(list(argv))
        assert argv[0] == "pactl"
        rest = argv[1:]
        out = ""
        if rest == ["get-default-sink"]:
            out = "speaker\n"
        elif rest == ["list", "short", "sinks"]:
            out = "51\tspeaker\tPipeWire\ts16le 2ch 48000Hz\tRUNNING\n"
            if self.modules:
                out += f"77\t{SINK}\tPipeWire\tfloat32le 2ch 48000Hz\tIDLE\n"
        elif rest == ["list", "short", "modules"]:
            out = "".join(f"{number}\tmodule-null-sink\t{args}\t\n"
                          for number, args in self.modules.items())
            out += "9\tmodule-null-sink\tsink_name=somebody_elses\t\n"
        elif rest[:2] == ["load-module", "module-null-sink"]:
            self.modules[str(self.next)] = " ".join(rest[2:])
            out = f"{self.next}\n"
            self.next += 1
        elif rest[0] == "unload-module":
            self.modules.pop(rest[1], None)
        elif rest == ["list", "sink-inputs"]:
            out = SINK_INPUTS
            for number, sink in self.inputs.items():
                out = out.replace(f"Sink Input #{number}\n\tDriver: PipeWire\n\tSink: 51",
                                  f"Sink Input #{number}\n\tDriver: PipeWire\n\tSink: {sink}")
        elif rest[0] == "move-sink-input":
            self.inputs[rest[1]] = "77" if rest[2] == SINK else "51"
        return subprocess.CompletedProcess(argv, 0, out.encode(), b"")

    def moved(self) -> list[list[str]]:
        return [call[2:] for call in self.calls if call[1] == "move-sink-input"]


class Encoder:
    """An ffmpeg that gives a chunk whenever asked, until it is ended."""

    def __init__(self, argv, **_kw) -> None:
        self.argv = argv
        self.ended = threading.Event()
        self.stdout = self

    def read1(self, _size: int) -> bytes:
        if self.ended.wait(0.01):
            return b""
        return b"mp3-frame"

    def terminate(self) -> None:
        self.ended.set()

    def wait(self, timeout=None) -> int:
        return 0

    def kill(self) -> None:
        self.ended.set()


class Factory:
    def __init__(self) -> None:
        self.made: list[Encoder] = []

    def __call__(self, argv, **kw) -> Encoder:
        self.made.append(Encoder(argv, **kw))
        return self.made[-1]

    @property
    def running(self) -> int:
        return sum(1 for encoder in self.made if not encoder.ended.is_set())


def source_of(encoder: Encoder) -> str:
    return encoder.argv[encoder.argv.index("-i") + 1]


# --- who is answered ------------------------------------------------------------


def test_only_the_home_network_with_the_token_is_answered() -> None:
    path = f"/sound/{TOKEN}/screen.mp3"
    assert allowed(path, "192.168.50.20", TOKEN)
    assert allowed(path, "10.0.0.7", TOKEN) and allowed(path, "127.0.0.1", TOKEN)
    assert allowed(path, "::ffff:192.168.50.20", TOKEN)
    assert not allowed(path, "8.8.8.8", TOKEN)              # not this house
    assert not allowed(f"/sound/{'x' * len(TOKEN)}/screen.mp3", "192.168.50.20", TOKEN)
    assert not allowed("/sound//screen.mp3", "192.168.50.20", TOKEN)
    assert not allowed(f"/{TOKEN}", "192.168.50.20", TOKEN)
    assert not allowed(path, "not an address", TOKEN)


def test_settings_need_a_real_token_and_port(tmp_path: Path) -> None:
    file = tmp_path / "s.json"
    file.write_text(json.dumps({"token": TOKEN, "port": 8797, "mute": True}))
    settings = read_settings(file)
    assert settings == Settings(token=TOKEN, port=8797, mute=True)
    assert TOKEN not in repr(settings)
    for bad in ({"token": "short", "port": 8797}, {"token": TOKEN, "port": 80},
                {"token": TOKEN, "port": True}, ["not", "a", "dict"]):
        file.write_text(json.dumps(bad))
        assert read_settings(file) is None
    assert read_settings(tmp_path / "missing.json") is None


def test_the_capture_reads_the_sinks_monitor_and_carries_no_token() -> None:
    argv = capture_argv("speaker.monitor")
    assert argv[0] == "ffmpeg" and argv[argv.index("-i") + 1] == "speaker.monitor"
    assert argv[argv.index("-f") + 1] == "pulse" and argv[-1] == "pipe:1"
    assert "libmp3lame" in argv and "192k" in argv
    assert TOKEN not in " ".join(argv)


# --- the browser's streams, and only those -------------------------------------------


def test_only_the_browsers_streams_are_found() -> None:
    assert browser_inputs(SINK_INPUTS) == [("60", "51")]
    assert browser_inputs("") == []


def test_the_detour_moves_the_browser_only_and_puts_it_back() -> None:
    pactl = Pactl()
    detour = Detour(pactl)
    assert detour.start() == f"{SINK}.monitor"
    assert pactl.moved() == [["60", SINK]]        # the voice assistant's reply stays
    assert detour.sweep() == 0                    # already there: nothing to do
    pactl.inputs["60"] = "51"                     # the browser opened it again
    assert detour.sweep() == 1
    detour.stop()
    assert pactl.moved()[-1] == ["60", "speaker"]
    assert pactl.modules == {}
    assert detour.sweep() == 0


def test_a_detour_left_behind_is_removed_and_nobody_elses_is_touched() -> None:
    pactl = Pactl()
    pactl.modules["42"] = f"sink_name={SINK} sink_properties=device.description=x"
    assert remove_null_sink(pactl) == 1
    assert pactl.modules == {}
    assert ["pactl", "unload-module", "9"] not in pactl.calls


# --- one capture, only while somebody listens ----------------------------------------


def hub(*, mute: bool = False):
    pactl, factory, said = Pactl(), Factory(), []
    made = Hub(Settings(token=TOKEN, mute=mute), popen=factory, run=pactl,
               on_change=lambda state, why=None: said.append((state, why)))
    return made, pactl, factory, said


def test_no_listener_no_capture_and_one_capture_for_every_listener() -> None:
    made, _pactl, factory, said = hub()
    assert factory.made == [] and not made.capturing
    first = made.join()
    second = made.join()
    assert len(factory.made) == 1 and made.listeners == 2
    assert first.get(timeout=2) == b"mp3-frame" and second.get(timeout=2) == b"mp3-frame"
    made.leave(first)
    assert factory.running == 1                   # somebody still listens
    made.leave(second)
    assert factory.running == 0 and not made.capturing
    assert said == [("live", None), ("ready", None)]
    # The next listener starts a new one.
    third = made.join()
    assert len(factory.made) == 2 and third.get(timeout=2) == b"mp3-frame"
    made.close()
    assert factory.running == 0


def test_silenced_the_capture_reads_the_detour_and_ends_with_it() -> None:
    made, pactl, factory, _said = hub(mute=True)
    mine = made.join()
    assert source_of(factory.made[0]) == f"{SINK}.monitor"
    assert pactl.moved() == [["60", SINK]]
    made.leave(mine)
    assert pactl.modules == {} and pactl.moved()[-1] == ["60", "speaker"]


def test_not_silenced_the_sound_server_is_only_asked_its_speaker() -> None:
    made, pactl, factory, _said = hub()
    mine = made.join()
    assert source_of(factory.made[0]) == "speaker.monitor"
    assert pactl.moved() == [] and pactl.modules == {}
    made.leave(mine)


def test_no_sound_server_or_no_ffmpeg_is_said_and_nothing_runs() -> None:
    def dead(argv, **_kw):
        return subprocess.CompletedProcess(argv, 1, b"", b"Connection refused")

    said: list = []
    made = Hub(Settings(token=TOKEN), popen=Factory(), run=dead,
               on_change=lambda state, why=None: said.append((state, why)))
    assert made.join() is None and said == [("failed", "no_sound_server")]

    def missing(argv, **_kw):
        raise FileNotFoundError("ffmpeg")

    said.clear()
    made = Hub(Settings(token=TOKEN), popen=missing, run=Pactl(),
               on_change=lambda state, why=None: said.append((state, why)))
    assert made.join() is None and said == [("failed", "no_ffmpeg")]


def test_an_encoder_that_ends_by_itself_lets_its_listeners_go() -> None:
    made, _pactl, factory, _said = hub()
    mine = made.join()
    factory.made[0].ended.set()
    deadline = time.time() + 3
    while made.capturing and time.time() < deadline:
        time.sleep(0.01)
    assert not made.capturing and made.listeners == 0
    while mine.get(timeout=2) is not None:
        pass
    assert mine.empty()


# --- over HTTP, on the loopback ---------------------------------------------------------


def test_the_stream_over_http_refuses_a_wrong_token_and_stops_with_its_listener(
    tmp_path: Path,
) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    pactl, factory = Pactl(), Factory()
    state = tmp_path / "state.json"
    stop = threading.Event()
    served = threading.Thread(
        target=soundstream.serve, args=(Settings(token=TOKEN, port=port), state, stop),
        kwargs={"popen": factory, "run": pactl, "host": "127.0.0.1"}, daemon=True)
    served.start()
    try:
        deadline = time.time() + 5
        while not state.exists() and time.time() < deadline:
            time.sleep(0.01)
        assert json.loads(state.read_text())["state"] == "ready"
        assert TOKEN not in state.read_text()

        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{port}/sound/{'w' * 24}/screen.mp3", timeout=3)
            raise AssertionError("a wrong token was served")
        except urllib.error.HTTPError as refused:
            assert refused.code == 403
        assert factory.made == []                     # a refusal starts no capture

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/sound/{TOKEN}/screen.mp3",
                                    timeout=3) as listener:
            assert listener.headers["Content-Type"] == "audio/mpeg"
            assert listener.read(9) == b"mp3-frame"
            assert factory.running == 1
            assert json.loads(state.read_text())["state"] == "live"
        deadline = time.time() + 5
        while factory.running and time.time() < deadline:
            time.sleep(0.02)
        assert factory.running == 0                   # the listener left: the capture ended
    finally:
        stop.set()
        served.join(timeout=5)
    assert json.loads(state.read_text())["why"] == "stopped"


def test_restore_only_takes_the_detour_away(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(soundstream, "configure", lambda level: None)
    monkeypatch.setattr(soundstream, "remove_null_sink", lambda: calls.append("removed") or 1)
    assert soundstream.main(["--restore"]) == 0
    assert calls == ["removed"]
