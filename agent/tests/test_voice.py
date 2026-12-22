"""The wall's voice satellite, the agent's half (hadash_agent/voice.py, #232).

The satellite itself (linux-voice-assistant) is not run here: its unit is a
flag file and an env file, its state a fake socket's messages. There is no
fake ESPHome peer in this repository for a Linux satellite, so that it is
found by Home Assistant and answers is unverified until a real screen runs it.
"""

from __future__ import annotations

import json
import signal
import subprocess
from pathlib import Path

import pytest

from hadash_agent import voice

ON = {"enabled": True, "wake_word": "okay_nabu", "second_wake_word": "hey_jarvis",
      "device_name": "homeframe-kitchen", "muted": False}


class World:
    def __init__(self, tmp_path: Path, *, installed: bool = True, machine: str = "x86_64"):
        self.state, self.run, self.root = tmp_path / "state", tmp_path / "run", tmp_path / "opt"
        self.run.mkdir()
        if installed:
            (self.root / "venv" / "bin").mkdir(parents=True)
            (self.root / "venv" / "bin" / "python").write_text("")
            (self.root / "lva" / "linux_voice_assistant").mkdir(parents=True)
        self.killed: list[tuple[int, int]] = []
        self.scripts: list[str] = []
        self.ducked: list[bool] = []
        self.asked = 0
        self.result: dict | None = None
        self.pid = 4242
        self.changes = 0

        def run(argv, **_kwargs):
            return subprocess.CompletedProcess(argv, 0, str(self.pid).encode(), b"")

        def never(_url):
            raise OSError("not listening")

        def ask():
            self.asked += 1
            return True

        self.service = voice.VoiceService(
            self.state, self.run, root=self.root, emit=self.scripts.append,
            duck=self.ducked.append, request_install=ask, install_result=lambda: self.result,
            run=run, kill=lambda pid, sig: self.killed.append((pid, sig)), connect=never,
            machine=lambda: machine, on_change=self._changed,
        )

    def _changed(self):
        self.changes += 1

    @property
    def env(self) -> str:
        return (self.state / "voice" / "voice.env").read_text()


def test_nothing_runs_until_it_is_turned_on(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.service.apply_settings({**ON, "enabled": False})
    world.service.ensure()
    assert not (world.run / "voice-on").exists() and not (world.state / "voice").exists()
    assert world.service.service == "off" and world.killed == []


def test_turned_on_it_writes_the_arguments_and_raises_the_flag(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.service.apply_settings(ON)
    world.service.stop()
    assert (world.run / "voice-on").exists()
    words = world.env.split()
    assert world.env.startswith("HADASH_VOICE_ARGS=--name homeframe-kitchen ")
    assert words[words.index("--wake-model") + 1] == "okay_nabu"
    assert words[words.index("--wake-model-2") + 1] == "hey_jarvis"
    # Its state and mute socket is never on the network.
    assert words[words.index("--peripheral-host") + 1] == "127.0.0.1"
    # A follow-up question reopens the microphone with a chime (#241).
    assert words[words.index("--enable-continue-conversation-sound") + 1] == "1"
    assert world.service.service == "starting"
    # A first start signals nothing: the path unit starts the satellite.
    assert world.killed == []


def test_a_changed_wake_word_restarts_it_and_forgets_its_own_choice(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.service.apply_settings(ON)
    (world.state / "voice" / "preferences.json").write_text("{}")
    world.service.apply_settings({**ON, "wake_word": "alexa", "second_wake_word": None})
    world.service.stop()
    assert world.killed == [(4242, signal.SIGTERM)]
    assert "--wake-model alexa" in world.env and "--wake-model-2" not in world.env
    assert not (world.state / "voice" / "preferences.json").exists()
    # A new name alone keeps what Home Assistant set on the satellite.
    (world.state / "voice" / "preferences.json").write_text("{}")
    world.service.apply_settings({**ON, "wake_word": "alexa", "second_wake_word": None,
                                  "device_name": "kitchen"})
    world.service.stop()
    assert (world.state / "voice" / "preferences.json").exists() and len(world.killed) == 2


def test_turned_off_the_flag_goes_and_the_satellite_is_stopped(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.service.apply_settings(ON)
    world.service.apply_settings({**ON, "enabled": False})
    assert not (world.run / "voice-on").exists()
    assert world.killed == [(4242, signal.SIGTERM)] and world.service.service == "off"


@pytest.mark.parametrize("bad", [
    {"wake_word": "ok google; rm -rf /"},
    {"wake_word": "hey_rhasspy"},           # not one of the shipped models
    {"second_wake_word": "$(reboot)"},
    {"device_name": "Kitchen Screen"},
    {"device_name": "x --debug"},
    {"device_name": None},
])
def test_settings_that_are_not_ours_never_reach_the_unit(tmp_path: Path, bad: dict) -> None:
    world = World(tmp_path)
    world.service.apply_settings({**ON, **bad})
    assert not (world.run / "voice-on").exists() and not (world.state / "voice").exists()
    assert (world.service.service, world.service.why) == ("error", "bad_settings")


def test_not_installed_asks_root_once_and_says_how_it_went(tmp_path: Path) -> None:
    world = World(tmp_path, installed=False)
    world.service.apply_settings(ON)
    world.service.ensure()
    world.service.ensure()
    assert world.asked == 1 and world.service.service == "installing"
    assert not (world.run / "voice-on").exists()
    world.result = {"ok": False, "reason": "download_failed"}
    world.service.ensure()
    assert (world.service.service, world.service.why) == ("error", "download_failed")


def test_a_32_bit_screen_is_told_and_nothing_is_installed(tmp_path: Path) -> None:
    world = World(tmp_path, installed=False, machine="armv7l")
    world.service.apply_settings(ON)
    assert world.asked == 0
    assert (world.service.service, world.service.why) == ("error", "unsupported")
    assert world.service.report_fields()["voice"]["supported"] is False


@pytest.mark.parametrize(("satellite", "page"), [
    ("idle", "idle"), ("wake_word", "listening"), ("listening", "listening"),
    ("speech_detected", "listening"), ("thinking", "thinking"), ("tts", "replying"),
    ("announce", "replying"), ("pipeline_error", "error"), ("dancing", None),
])
def test_the_satellites_states_are_the_pages(satellite: str, page: str | None) -> None:
    assert voice.page_state(satellite) == page


def test_what_the_satellite_says_reaches_the_page_and_ducks_the_browser(tmp_path: Path) -> None:
    world = World(tmp_path)
    say = lambda state: world.service.heard(json.dumps({"event": "state", "data": {"state": state}}))
    say("wake_word")
    say("listening")       # the same to the page: said once
    say("thinking")
    say("tts")
    say("idle")
    sent = [json.loads(script.split("const d=", 1)[1].split(";window", 1)[0])["state"]
            for script in world.scripts]
    assert sent == ["listening", "thinking", "replying", "idle"]
    assert "homeframe-voice" in world.scripts[0] and "__hfVoice" in world.scripts[0]
    assert world.ducked == [True, False]
    # Noise on the socket changes nothing.
    world.service.heard("not json")
    world.service.heard(json.dumps(["state"]))
    world.service.heard(json.dumps({"event": "state", "data": {"state": "dancing"}}))
    assert len(world.scripts) == 4
    world.service.heard(json.dumps({"event": "lva_status", "data": {"status": "connected"}}))
    assert world.service.connected is True


class Socket:
    def __init__(self, messages: list[str]):
        self.messages, self.sent, self.closed = list(messages), [], False

    on_empty = staticmethod(lambda: None)

    def recv(self):
        if self.messages:
            return self.messages.pop(0)
        self.on_empty()
        return ""

    def send(self, text):
        self.sent.append(json.loads(text))

    def close(self):
        self.closed = True


def test_the_socket_is_followed_and_mute_is_sent_on_connect(tmp_path: Path) -> None:
    world = World(tmp_path)
    socket = Socket([json.dumps({"event": "state", "data": {"state": "thinking"}})])
    opened: list[str] = []

    def connect(url):
        opened.append(url)
        return socket

    socket.on_empty = world.service._stop.set     # one connection, then the follower ends

    world.service._connect = connect
    world.service._settings = {**ON, "muted": True}
    world.service._follow()
    assert opened == ["ws://127.0.0.1:6055/v2"]
    assert socket.sent == [{"command": "muted_on"}] and socket.closed
    assert world.service.satellite == "thinking"


def details(world: World) -> list[dict]:
    return [json.loads(script.split("const d=", 1)[1].split(";window", 1)[0])
            for script in world.scripts]


def test_what_was_heard_and_the_answer_go_to_the_page_with_their_state(tmp_path: Path) -> None:
    world = World(tmp_path)
    state = lambda name: world.service.heard(json.dumps({"event": "state", "data": {"state": name}}))
    words = lambda event, text: world.service.heard_words(
        json.dumps({"event": event, "data": {"text": text}}))
    state("listening")
    words("stt_text", "  what time\n is it ")      # before the state it belongs to: kept
    state("thinking")
    words("tts_text", "It is 7:30.")               # the answer waits for the reply to start
    state("tts")
    assert details(world) == [
        {"state": "listening", "source": "wall"},
        {"state": "thinking", "source": "wall", "text": "what time is it"},
        {"state": "replying", "source": "wall", "text": "It is 7:30."},
    ]
    # A follow-up question: the next run does not wear this one's words.
    state("listening")
    state("thinking")
    assert details(world)[-1] == {"state": "thinking", "source": "wall"}
    # Words that come after their state: the state is said again with them.
    words("stt_text", "and tomorrow")
    assert details(world)[-1] == {"state": "thinking", "source": "wall", "text": "and tomorrow"}
    state("tts")
    words("tts_text", "x" * 1000)
    assert details(world)[-1]["text"] == "x" * voice.MAX_WORDS
    state("idle")
    # An announcement after it says no words of the run before.
    state("announce")
    assert details(world)[-1] == {"state": "replying", "source": "wall"}
    assert world.ducked == [True, False, True]


def test_words_that_are_not_words_change_nothing_and_any_script_is_a_literal(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.service.heard(json.dumps({"event": "state", "data": {"state": "thinking"}}))
    for noise in ("not json", json.dumps(["stt_text"]), json.dumps({"event": "stt_text"}),
                  json.dumps({"event": "stt_text", "data": {"text": 7}}),
                  json.dumps({"event": "stt_text", "data": {"text": "   "}}),
                  json.dumps({"event": "snapshot", "data": {"last_stt_text": "old words"}}),
                  json.dumps({"event": "idle"})):
        world.service.heard_words(noise)
    assert len(world.scripts) == 1 and world.service.satellite == "thinking"
    said = 'أطفئ الأنوار "now"</script>\u2028'
    world.service.heard_words(json.dumps({"event": "stt_text", "data": {"text": said}}))
    script = world.scripts[-1]
    assert script.isascii() and details(world)[-1]["text"] == 'أطفئ الأنوار "now"</script>'


def test_the_words_are_read_from_the_satellites_first_address(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.service.heard(json.dumps({"event": "state", "data": {"state": "thinking"}}))
    socket = Socket([json.dumps({"event": "snapshot", "data": {"muted": False}}),
                     json.dumps({"event": "stt_text", "data": {"text": "lights on"}})])
    opened: list[str] = []

    def connect(url):
        opened.append(url)
        return socket

    socket.on_empty = world.service._stop.set
    world.service._connect = connect
    world.service._follow_words()
    assert opened == ["ws://127.0.0.1:6055/v1"]
    assert socket.sent == [] and socket.closed            # it only listens there
    assert details(world)[-1] == {"state": "thinking", "source": "wall", "text": "lights on"}
    assert world.service.service != "running"             # the state's connection says that


def test_the_report_is_sent_on_a_change_only(tmp_path: Path) -> None:
    world = World(tmp_path, installed=False)
    # Never on and not installed: a wall with no satellite says nothing.
    assert world.service.report_fields() == {}
    world.service.apply_settings(ON)
    first = world.service.report_fields()["voice"]
    assert first["service"] == "installing" and first["installed"] is False
    assert world.service.report_fields() == {}
    world.service.not_heard()
    assert "voice" in world.service.report_fields()


def test_the_satellites_own_level_is_heard_and_reported_while_it_runs(tmp_path: Path) -> None:
    world = World(tmp_path)                             # no follower thread: nothing turned on
    world.service.heard(json.dumps({"event": "volume_status", "data": {"volume": 60}}))
    assert world.service.volume == 60
    assert world.service.reply_level() is None          # not running yet: nothing to say
    world.service._set("running")
    assert world.service.reply_level() == 60
    assert world.service.report_fields()["voice"]["volume"] == 60
    world.service.heard(json.dumps({"event": "volume_status", "data": {"volume": "loud"}}))
    assert world.service.reply_level() is None
    world.service.heard(json.dumps({"event": "volume_status", "data": {"volume": 250}}))
    assert world.service.reply_level() == 100


def manifests(world: World) -> None:
    folder = world.root / "lva" / "wakewords" / "internal" / "microwakeword"
    folder.mkdir(parents=True)
    for word, cutoff in (("okay_nabu", 0.85), ("hey_jarvis", 0.97)):
        (folder / f"{word}.json").write_text(json.dumps(
            {"type": "micro", "micro": {"probability_cutoff": cutoff}}))


def test_the_sensitivity_is_a_factor_on_each_models_own_margin() -> None:
    assert voice.threshold(0.85, "more") == 0.7 and voice.threshold(0.85, "most") == 0.4
    assert voice.threshold(0.97, "more") == 0.94 and voice.threshold(0.97, "less") == 0.985
    assert voice.threshold(0.5, "most") == 0.05         # never to nothing


def test_the_admins_sensitivity_is_written_to_the_satellites_preferences(tmp_path: Path) -> None:
    world = World(tmp_path)
    manifests(world)
    assert voice.model_cutoff(world.root, "okay_nabu") == 0.85
    assert voice.model_cutoff(world.root, "alexa") is None
    world.service.apply_settings({**ON, "sensitivity": "more"})
    preferences = world.state / "voice" / "preferences.json"
    # The satellite has not started yet (it stores its wake words at its
    # first start, and replaces a stored sensitivity then): nothing written.
    assert not preferences.exists() and world.killed == []
    preferences.write_text(json.dumps({"volume": 0.6, "active_wake_words": []}))
    world.service.ensure()
    assert world.killed == []
    preferences.write_text(json.dumps({
        "volume": 0.6, "active_wake_words": [{"id": "okay_nabu"}, {"id": "hey_jarvis"}],
        "wake_word_1_sensitivity": 0.85, "wake_word_2_sensitivity": 0.97}))
    world.service.ensure()
    stored = json.loads(preferences.read_text())
    assert (stored["wake_word_1_sensitivity"], stored["wake_word_2_sensitivity"]) == (0.7, 0.94)
    assert stored["volume"] == 0.6                       # the rest is the satellite's own
    assert world.killed == [(4242, signal.SIGTERM)]      # it starts again and reads it
    # Once: a value set in Home Assistant afterwards holds, also past an agent restart.
    stored["wake_word_1_sensitivity"] = 0.8
    preferences.write_text(json.dumps(stored))
    world.service.ensure()
    world.service._sensitivity_set = None
    world.service.ensure()
    assert json.loads(preferences.read_text())["wake_word_1_sensitivity"] == 0.8
    assert len(world.killed) == 1
    # Standard again: the stored values go, and the satellite uses each model's own.
    world.service.apply_settings({**ON, "sensitivity": None})
    stored = json.loads(preferences.read_text())
    assert stored["wake_word_1_sensitivity"] is None and stored["wake_word_2_sensitivity"] is None
    assert len(world.killed) == 2 and not (world.state / "voice" / "sensitivity").exists()
    world.service.stop()


def test_a_sensitivity_this_agent_does_not_know_is_standard(tmp_path: Path) -> None:
    world = World(tmp_path)
    manifests(world)
    world.service.apply_settings({**ON, "sensitivity": "extreme"})
    (world.state / "voice" / "preferences.json").write_text(json.dumps(
        {"active_wake_words": [{"id": "okay_nabu"}], "wake_word_1_sensitivity": 0.85}))
    world.service.ensure()
    assert world.killed == []
    world.service.stop()


def test_asking_root_needs_the_helper(tmp_path: Path) -> None:
    assert voice.request_sound(tmp_path, voice=True, helper=tmp_path / "none") is False
    helper = tmp_path / "hadash-helper"
    helper.write_text("")
    assert voice.request_sound(tmp_path, voice=True, helper=helper) is True
    assert json.loads((tmp_path / "sound-request").read_text())["voice"] is True


def test_it_listens_during_its_wake_sound_only_on_a_microphone_that_cancels_the_speaker(
    tmp_path: Path,
) -> None:
    """Otherwise the wake sound would be in every recording."""
    world = World(tmp_path)
    world.service.apply_settings(ON)
    world.service.stop()
    assert voice.LISTEN_DURING_WAKE_SOUND not in world.env.split()
    (tmp_path / "b").mkdir()
    cancelling = World(tmp_path / "b")
    cancelling.service._cancels_echo = lambda: True
    cancelling.service.apply_settings(ON)
    cancelling.service.stop()
    words = cancelling.env.split()
    assert words[-1] == voice.LISTEN_DURING_WAKE_SOUND
    assert words[words.index("--peripheral-host") + 1] == "127.0.0.1"

    def broken() -> bool:
        raise RuntimeError("no devices yet")

    (tmp_path / "c").mkdir()
    failing = World(tmp_path / "c")
    failing.service._cancels_echo = broken
    failing.service.apply_settings(ON)
    failing.service.stop()
    assert voice.LISTEN_DURING_WAKE_SOUND not in failing.env.split()


def _hands_over(world: World) -> None:
    source = world.root / "lva" / "linux_voice_assistant" / "satellite.py"
    source.write_text(f"        if exists('/run/hadash/voice-realtime'):  # {voice.HANDOFF_MARK}\n")


def test_realtime_voice_keeps_its_flag_only_on_a_satellite_that_hands_over(
        tmp_path: Path) -> None:
    """#241: the flag tells the patched satellite to leave its wake word to
    the page. An unpatched one would start Home Assistant's pipeline as well,
    so it never gets the flag; off, or the satellite off, takes it away."""
    world = World(tmp_path)
    world.service.apply_settings({**ON, "realtime": True})
    assert not (world.run / "voice-realtime").exists()
    assert world.service.report_fields()["voice"]["realtime"] is False
    _hands_over(world)
    world.service.ensure()
    assert (world.run / "voice-realtime").exists() and world.service.realtime()
    assert world.service.report_fields()["voice"]["realtime"] is True
    world.service.apply_settings({**ON, "realtime": False})
    assert not (world.run / "voice-realtime").exists()
    world.service.apply_settings({**ON, "realtime": True})
    assert (world.run / "voice-realtime").exists()
    world.service.apply_settings({**ON, "realtime": True, "enabled": False})
    assert not (world.run / "voice-realtime").exists()
    world.service.stop()


def test_a_handed_over_wake_word_opens_the_pages_session_and_nothing_else(
        tmp_path: Path) -> None:
    world = World(tmp_path)
    _hands_over(world)
    world.service.apply_settings({**ON, "realtime": True})
    world.service.stop()
    world.scripts.clear()
    say = lambda state: world.service.heard(json.dumps({"event": "state", "data": {"state": state}}))
    say("wake_word")
    say("idle")             # the satellite's own, straight after: the page has the light
    assert world.scripts == [voice.realtime_script()]
    assert "homeframe-realtime" in world.scripts[0] and "homeframe-voice" not in world.scripts[0]
    assert world.ducked == []   # the answer plays in the page: nothing is turned down
    world.scripts.clear()
    # Handed back (the provider failed): Home Assistant's run shows as always.
    say("listening")
    say("thinking")
    say("idle")
    assert [d["state"] for d in details(world)] == ["listening", "thinking", "idle"]


def test_handing_back_asks_the_satellite_to_start_home_assistants_pipeline(
        tmp_path: Path) -> None:
    world = World(tmp_path)
    world.service.hand_back()       # no socket: nothing to ask, nothing raised
    socket = Socket([])
    world.service._socket = socket
    world.service.hand_back()
    assert socket.sent == [{"command": "listening_start"}]


def _on_socket(world: World) -> Socket:
    socket = Socket([])
    world.service._socket = socket
    world.service._timer = lambda _seconds, call: call()
    return socket


def test_talking_over_home_assistants_answer_stops_it_and_starts_a_new_turn(
        tmp_path: Path) -> None:
    """#241: the page heard someone over the answer (server `voice_turn`):
    the satellite cuts the answer and listens again; its own end of the
    answer then opens no follow-up of its own."""
    world = World(tmp_path)
    world.service.apply_settings({**ON, "follow_up": "always"})
    socket = _on_socket(world)
    say = lambda state: world.service.heard(json.dumps({"event": "state", "data": {"state": state}}))
    say("thinking")
    assert world.service.barge_in() is False       # nothing is being said yet
    say("tts")
    assert world.service.barge_in() is True
    assert socket.sent == [{"command": "listening_stop"}, {"command": "listening_start"}]
    say("idle")                                     # the answer it cut: no second start
    assert socket.sent[-1] == {"command": "listening_start"} and len(socket.sent) == 2


def test_an_announcement_or_a_realtime_conversation_is_not_cut(tmp_path: Path) -> None:
    world = World(tmp_path)
    socket = _on_socket(world)
    world.service.heard(json.dumps({"event": "state", "data": {"state": "announce"}}))
    assert world.service.barge_in() is False
    _hands_over(world)
    world.service.apply_settings({**ON, "realtime": True})
    socket.sent.clear()             # its mute, said on a change
    world.service.heard(json.dumps({"event": "state", "data": {"state": "tts"}}))
    assert world.service.barge_in() is False
    assert socket.sent == []
    world.service.stop()


@pytest.mark.parametrize(("follow_up", "after", "starts"), [
    ("asked", "idle", 0),          # Home Assistant asked nothing back: done
    ("always", "idle", 1),         # the house's setting: listen again
    ("always", "listening", 0),    # the satellite's own follow-up (continue_conversation)
])
def test_the_follow_up_setting_after_home_assistants_answer(
        tmp_path: Path, follow_up: str, after: str, starts: int) -> None:
    world = World(tmp_path)
    world.service.apply_settings({**ON, "follow_up": follow_up})
    socket = _on_socket(world)
    say = lambda state: world.service.heard(json.dumps({"event": "state", "data": {"state": state}}))
    say("tts")
    say(after)
    assert socket.sent == [{"command": "listening_start"}] * starts
    # After an announcement, never.
    say("announce")
    say("idle")
    assert socket.sent == [{"command": "listening_start"}] * starts
