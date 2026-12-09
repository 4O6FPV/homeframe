"""The screen's microphone, speaker and camera (hadash_agent/av.py, #232).

Everything the module asks of the system is a fake here: the sound server's
answers are canned JSON, the cameras a made-up sysfs tree, the tools scripts
of a few lines. What these tests cannot prove is that a real microphone is
heard or a real camera answers: that needs the device.
"""

from __future__ import annotations

import array
import json
import math
import subprocess
import wave
from pathlib import Path

from hadash_agent import av

USB_MIC = {"name": "alsa_input.usb-Acme_Mic-00.mono-fallback", "description": "Acme Mic Mono",
           "properties": {"device.bus": "usb"}}
MONITOR = {"name": "alsa_output.usb-Acme_Speaker-00.analog-stereo.monitor",
           "description": "Monitor of Acme Speaker", "properties": {"device.class": "monitor"}}
USB_SPEAKER = {"name": "alsa_output.usb-Acme_Speaker-00.analog-stereo",
               "description": "Acme Speaker", "properties": {"device.bus": "usb"}}
HDMI = {"name": "alsa_output.pci-0000_00_1f.3.hdmi-stereo", "description": "Built-in HDMI",
        "properties": {"device.bus": "pci"}}
ONBOARD = {"name": "alsa_output.pci-0000_00_1f.3.analog-stereo", "description": "Built-in Audio",
           "properties": {"device.bus": "pci"}}


def done(stdout: bytes = b"", code: int = 0, stderr: bytes = b""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


class Tools:
    """A sound server with `sinks` and `sources`, and a record of every call."""

    def __init__(self, sinks=(HDMI, USB_SPEAKER), sources=(MONITOR, USB_MIC), missing=()):
        self.sinks, self.sources, self.missing = list(sinks), list(sources), set(missing)
        self.calls: list[list[str]] = []

    def __call__(self, argv, **_kwargs):
        self.calls.append(list(argv))
        if argv[0] in self.missing:
            raise FileNotFoundError(argv[0])
        if argv[:4] == ["pactl", "-f", "json", "list"]:
            # As on Debian 13: the JSON listing of modules has no numbers.
            what = {"sinks": self.sinks, "sources": self.sources, "sink-inputs": [],
                    "modules": [{k: v for k, v in m.items() if k != "index"}
                                for m in getattr(self, "modules", [])]}[argv[4]]
            return done(json.dumps(what).encode())
        if argv == ["pactl", "list", "short", "modules"]:
            return done("".join(f"{m['index']}\t{m['name']}\t{m['argument']}\t\n"
                                for m in getattr(self, "modules", [])).encode())
        if argv[:3] == ["pactl", "load-module", "module-remap-source"]:
            # The sound server makes the one-channel source the module names.
            if getattr(self, "refuses_modules", False):
                return done(code=1)
            words = dict(word.split("=", 1) for word in argv[3:])
            self.modules = [*getattr(self, "modules", []), {
                "index": 500 + len(self.calls), "name": "module-remap-source",
                "argument": " ".join(argv[3:])}]
            self.sources.append({"name": words["source_name"], "index": 600 + len(self.calls),
                                 "description": "Remapped source", "channel_map": "mono",
                                 "properties": {}})
            return done()
        if argv[:2] == ["pactl", "unload-module"]:
            gone = [m for m in self.modules if str(m["index"]) == argv[2]]
            self.modules = [m for m in self.modules if m not in gone]
            for module in gone:
                name = module["argument"].split("source_name=")[1].split()[0]
                self.sources = [s for s in self.sources if s["name"] != name]
            return done()
        if argv[0] == "v4l2-ctl":
            target = next(a for a in argv if a.startswith("--stream-to=")).split("=", 1)[1]
            Path(target).write_bytes(getattr(self, "frame", b""))
            return done(stderr=getattr(self, "said", b""))
        return done()

    def ran(self, *prefix: str) -> list[list[str]]:
        return [call for call in self.calls if call[: len(prefix)] == list(prefix)]


def manager(tmp_path: Path, tools: Tools, **kwargs) -> av.AvManager:
    kwargs.setdefault("cameras", list)
    kwargs.setdefault("sign", lambda: "one")
    return av.AvManager(tmp_path, run=tools, env=dict, cards=list, threaded=False, **kwargs)


# --- what is there ---------------------------------------------------------------


def test_the_sound_servers_devices_have_stable_ids_and_names_and_no_monitors() -> None:
    audio = av.list_audio(Tools(), {})
    assert audio["ok"] is True
    assert audio["inputs"] == [{"id": USB_MIC["name"], "name": "Acme Mic Mono", "bus": "usb"}]
    assert [d["bus"] for d in audio["outputs"]] == ["hdmi", "usb"]


def test_no_tools_and_no_sound_server_are_said_apart() -> None:
    assert av.list_audio(Tools(missing={"pactl"}), {})["why"] == "no_tools"

    def refused(argv, **_kwargs):
        return done(code=1)

    assert av.list_audio(refused, {}) == {"ok": False, "inputs": [], "outputs": [],
                                          "why": "no_service"}


def test_a_usb_device_is_picked_before_built_in_and_hdmi_last() -> None:
    devices = av.list_audio(Tools(sinks=(HDMI, ONBOARD, USB_SPEAKER)), {})["outputs"]
    assert av.pick(devices, None) == (devices[2], True)
    assert av.pick(devices[:2], None)[0]["id"] == ONBOARD["name"]
    # The admin's choice wins while it is plugged in, and automatic takes over when not.
    assert av.pick(devices, HDMI["name"]) == (devices[0], False)
    assert av.pick(devices, "alsa_output.gone") == (devices[2], True)
    assert av.pick([], None) == (None, True)


def test_cameras_are_one_per_device_with_the_by_id_name(tmp_path: Path) -> None:
    sys_dir, dev = tmp_path / "sys", tmp_path / "dev"
    for node, index, name in (("video0", "0", "Acme Webcam: Acme Webcam"),
                              ("video1", "1", "Acme Webcam: Acme Webcam"),
                              ("video10", "0", "bcm2835-codec-decode")):
        (sys_dir / node).mkdir(parents=True)
        (sys_dir / node / "index").write_text(index + "\n")
        (sys_dir / node / "name").write_text(name + "\n")
    (dev / "v4l" / "by-id").mkdir(parents=True)
    (dev / "video0").write_text("")
    (dev / "v4l" / "by-id" / "usb-Acme_Webcam-video-index0").symlink_to(dev / "video0")
    cameras = av.list_cameras(sys_dir, dev)
    assert cameras == [{"id": "usb-Acme_Webcam-video-index0", "name": "Acme Webcam: Acme Webcam",
                        "bus": "built_in", "node": "video0"}]


def test_alsa_cards_say_what_is_there_without_a_sound_server(tmp_path: Path) -> None:
    (tmp_path / "card1").mkdir()
    (tmp_path / "card1" / "pcm0c").mkdir()
    (tmp_path / "cards").write_text(
        " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
        "                      HDA Intel PCH at 0x6001120000 irq 145\n"
        " 1 [Mic            ]: USB-Audio - Acme Mic\n"
        "                      Acme Mic at usb-0000:00:14.0-2, full speed\n")
    assert av.alsa_cards(tmp_path) == [
        {"name": "HDA Intel PCH", "bus": "built_in", "capture": False},
        {"name": "Acme Mic", "bus": "usb", "capture": True},
    ]


# --- the manager -------------------------------------------------------------------


def test_the_list_is_reported_once_and_again_when_a_device_comes(tmp_path: Path) -> None:
    tools = Tools()
    sig = ["one"]
    changed: list[int] = []
    m = manager(tmp_path, tools, sign=lambda: sig[0], on_change=lambda: changed.append(1))
    m.poll()
    sent = m.report_fields()["av"]
    assert sent["picked"] == {
        "microphone": USB_MIC["name"], "microphone_auto": True,
        "speaker": USB_SPEAKER["name"], "speaker_auto": True,
        "camera": None, "camera_auto": True,
    }
    assert changed == [1]
    # Steady: nothing is asked of the sound server and nothing is sent.
    asked = len(tools.calls)
    m.poll()
    assert len(tools.calls) == asked and m.report_fields() == {}
    # The server lost it (a restart): said again when it asks.
    assert m.report_fields(wanted=True)["av"] == sent
    # The speaker is pulled: the list changes and HDMI is what is left.
    tools.sinks = [HDMI]
    sig[0] = "two"
    m.poll()
    assert m.report_fields()["av"]["picked"]["speaker"] == HDMI["name"]
    # A report that did not arrive is sent again.
    m.not_heard()
    assert "av" in m.report_fields()


def test_the_choice_becomes_the_sound_servers_default_at_the_set_volume(tmp_path: Path) -> None:
    tools = Tools()
    m = manager(tmp_path, tools)
    m.apply_settings({"speaker": HDMI["name"], "speaker_volume": 70, "microphone": None})
    assert ["pactl", "set-default-sink", HDMI["name"]] in tools.calls
    assert ["pactl", "set-sink-volume", HDMI["name"], "70%"] in tools.calls
    assert ["pactl", "set-sink-mute", HDMI["name"], "0"] in tools.calls
    assert ["pactl", "set-default-source", USB_MIC["name"]] in tools.calls
    assert not tools.ran("pactl", "set-source-volume")
    assert m.snapshot["picked"]["speaker_auto"] is False
    # The same settings again change nothing.
    asked = len(tools.calls)
    m.apply_settings({"speaker": HDMI["name"], "speaker_volume": 70, "microphone": None})
    assert len(tools.calls) == asked


def test_a_level_alone_is_set_at_once_without_reading_the_list_again(tmp_path: Path) -> None:
    tools = Tools()
    m = manager(tmp_path, tools)
    m.apply_settings({"speaker": None, "speaker_volume": 70, "microphone_volume": None})
    listed = len(tools.ran("pactl", "-f", "json", "list"))
    tools.calls.clear()
    # The screen's own slider (or the admin's choice): only the level moved.
    m.apply_settings({"speaker": None, "speaker_volume": 35, "microphone_volume": None})
    assert tools.calls == [["pactl", "set-sink-volume", USB_SPEAKER["name"], "35%"]]
    m.apply_settings({"speaker": None, "speaker_volume": 35, "microphone_volume": 0})
    assert tools.calls[1:] == [
        ["pactl", "set-sink-volume", USB_SPEAKER["name"], "35%"],
        ["pactl", "set-source-volume", USB_MIC["name"], "0%"],
    ]
    # The next full look finds nothing left to do.
    tools.calls.clear()
    m.refresh()
    assert len(tools.ran("pactl", "-f", "json", "list")) == listed
    assert not tools.ran("pactl", "set-sink-volume") and not tools.ran("pactl", "set-default-sink")
    # Another speaker is a new look, not a level.
    m.apply_settings({"speaker": HDMI["name"], "speaker_volume": 35, "microphone_volume": 0})
    assert ["pactl", "set-default-sink", HDMI["name"]] in tools.calls
    assert ["pactl", "set-sink-volume", HDMI["name"], "35%"] in tools.calls


def test_a_level_that_could_not_be_set_is_tried_again_at_the_next_look(tmp_path: Path) -> None:
    tools = Tools()
    m = manager(tmp_path, tools)
    m.apply_settings({"speaker_volume": 70})
    tools.missing = {"pactl"}
    m.apply_settings({"speaker_volume": 20})
    tools.missing = set()
    tools.calls.clear()
    m.refresh()
    assert ["pactl", "set-sink-volume", USB_SPEAKER["name"], "20%"] in tools.calls


def test_the_picked_devices_own_levels_are_said_with_the_list(tmp_path: Path) -> None:
    loud = {"front-left": {"value": 48497, "value_percent": "74%", "db": "-7.84 dB"},
            "front-right": {"value": 39322, "value_percent": "60%", "db": "-13.31 dB"}}
    tools = Tools(sinks=(HDMI, {**USB_SPEAKER, "volume": loud}),
                  sources=(MONITOR, {**USB_MIC, "volume": {"mono": {"value": 65536}}}))
    assert av.device_levels(json.dumps(tools.sinks).encode()) == {USB_SPEAKER["name"]: 74}
    assert av.device_levels(b"not json") == {}
    m = manager(tmp_path, tools)
    m.poll()
    sent = m.report_fields()["av"]
    assert sent["levels"] == {"speaker": 74, "microphone": 100}
    # The list itself is as it was: ids, names and where each is plugged.
    assert "volumes" not in sent["audio"]
    assert sent["audio"]["inputs"] == [{"id": USB_MIC["name"], "name": "Acme Mic Mono",
                                        "bus": "usb"}]
    # A sound server that does not say them: not known, never a guess.
    quiet = manager(tmp_path, Tools())
    quiet.poll()
    assert quiet.report_fields()["av"]["levels"] == {"speaker": None, "microphone": None}


def test_without_a_sound_server_the_kernels_cards_are_said(tmp_path: Path) -> None:
    card = {"name": "Acme Mic", "bus": "usb", "capture": True}
    m = av.AvManager(tmp_path, run=Tools(missing={"pactl"}), env=dict, cameras=list,
                     cards=lambda: [card], sign=lambda: "one", threaded=False)
    m.poll()
    audio = m.report_fields()["av"]["audio"]
    assert audio["ok"] is False and audio["why"] == "no_tools" and audio["hardware"] == [card]


# --- the tests ---------------------------------------------------------------------


def tone(amplitude: float, seconds: float = 3.0) -> bytes:
    count = int(av.RATE * seconds)
    return array.array("h", [int(amplitude * math.sin(i / 7)) for i in range(count)]).tobytes()


def test_levels_say_good_low_and_silent_and_never_carry_the_sound() -> None:
    good = av.levels(tone(8000))
    assert good["result"] == "good" and -13 < good["peak_db"] < -12
    assert len(good["series"]) == av.LEVEL_BUCKETS and all(0 <= v <= 100 for v in good["series"])
    assert set(good) == {"result", "peak_db", "rms_db", "series"}
    assert av.levels(tone(200))["result"] == "low"
    assert av.levels(b"\0" * 96000)["result"] == "silent"
    assert av.levels(b"")["result"] == "silent"


class Recorder:
    """`parec`: a process whose stdout is the microphone."""

    def __init__(self, pcm: bytes):
        import io

        self.stdout = io.BytesIO(pcm)
        self.killed = False

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


def test_the_microphone_test_reads_three_seconds_and_stops_the_recorder() -> None:
    started: list[list[str]] = []
    recorder = Recorder(tone(8000, 4.0))

    def popen(argv, **_kwargs):
        started.append(argv)
        return recorder

    device = {"id": USB_MIC["name"], "name": "Acme Mic Mono", "bus": "usb"}
    result = av.mic_test(device, popen=popen, seconds=3.0)
    assert result["ok"] is True and result["result"] == "good" and result["device"] == "Acme Mic Mono"
    assert f"--device={USB_MIC['name']}" in started[0] and recorder.killed
    # Only three seconds were read, of the four on offer.
    assert recorder.stdout.tell() == int(av.RATE * 2 * 3.0)


def test_the_microphone_test_says_when_there_is_none_or_it_gives_nothing() -> None:
    assert av.mic_test(None) == {"ok": False, "result": "no_microphone"}
    device = {"id": "x", "name": "Mic", "bus": "usb"}
    # There, and no data at all: not "quiet" (that is zeros), nothing.
    assert av.mic_test(device, popen=lambda *_a, **_k: Recorder(b""), seconds=0.2) == {
        "ok": False, "result": "no_data", "device": "Mic"}

    def missing(*_a, **_k):
        raise FileNotFoundError("parec")

    assert av.mic_test(device, popen=missing)["result"] == "no_tools"


def test_the_test_tone_is_made_here_and_played_on_the_chosen_speaker(tmp_path: Path) -> None:
    tools = Tools()
    device = {"id": USB_SPEAKER["name"], "name": "Acme Speaker", "bus": "usb"}
    result = av.speaker_test(device, 50, tmp_path / "av" / "tone.wav", run=tools, env={})
    assert result == {"ok": True, "result": "played", "device": "Acme Speaker", "volume": 50}
    # The volume is the speaker's own, the one the setting sets; the tone
    # plays into it at full level, as loud as the screen's real sounds.
    assert tools.ran("pactl", "set-sink-volume") == [
        ["pactl", "set-sink-volume", USB_SPEAKER["name"], "50%"]]
    call = tools.ran("paplay")[0]
    assert f"--device={USB_SPEAKER['name']}" in call and "--volume=65536" in call
    assert tools.calls.index(tools.ran("pactl", "set-sink-volume")[0]) < tools.calls.index(call)
    with wave.open(str(tmp_path / "av" / "tone.wav")) as made:
        assert made.getnchannels() == 1 and 0.5 < made.getnframes() / made.getframerate() < 1.5
    assert av.speaker_test(None, 50, tmp_path / "t.wav") == {"ok": False, "result": "no_speaker"}


def test_the_test_tone_is_as_loud_as_a_voice_reply_while_the_satellite_runs(tmp_path: Path) -> None:
    # A reply goes through the satellite's own player level and then the
    # speaker's: the tone is played at that level too, and says so.
    tools = Tools()
    device = {"id": USB_SPEAKER["name"], "name": "Acme Speaker", "bus": "usb"}
    result = av.speaker_test(device, 50, tmp_path / "tone.wav", run=tools, env={}, voice=60)
    assert result == {"ok": True, "result": "played", "device": "Acme Speaker", "volume": 50,
                      "voice_volume": 60}
    assert "--volume=39322" in tools.ran("paplay")[0]           # 60% of 65536
    assert tools.ran("pactl", "set-sink-volume")[0][-1] == "50%"  # the speaker's own, untouched
    # The manager asks the satellite each time; none running is full level.
    level: list[int | None] = [100]
    answers: list[dict] = []
    m = manager(tmp_path, tools, post_result=answers.append, voice_level=lambda: level[0])
    m.poll()
    m.test({"type": "av_test", "test": "speaker", "id": "s1"})
    assert answers[-1]["voice_volume"] == 100 and "--volume=65536" in tools.ran("paplay")[-1]
    level[0] = None
    m.test({"type": "av_test", "test": "speaker", "id": "s2"})
    assert "voice_volume" not in answers[-1] and "--volume=65536" in tools.ran("paplay")[-1]


def test_the_standard_huffman_tables_are_whole() -> None:
    for _table, (bits, values) in av.HUFFMAN_TABLES:
        assert len(bits) == 16 and sum(bits) == len(values) == len(set(values))
    assert [len(values) for _t, (_b, values) in av.HUFFMAN_TABLES] == [12, 162, 12, 162]


def test_a_camera_frame_without_huffman_tables_gets_them() -> None:
    bare = b"\xff\xd8" + b"\xff\xdb\x00\x04\x00\x00" + b"\xff\xda\x00\x02" + b"scan" + b"\xff\xd9"
    fixed = av.with_huffman_tables(bare)
    assert fixed.startswith(b"\xff\xd8\xff\xdb") and b"\xff\xc4" in fixed
    assert fixed.index(b"\xff\xc4") < fixed.index(b"\xff\xda") and fixed.endswith(b"scan\xff\xd9")
    # One that has them is left alone.
    assert av.with_huffman_tables(fixed) == fixed


def test_the_camera_test_returns_one_still_or_says_why_not(tmp_path: Path) -> None:
    camera = {"id": "cam", "name": "Acme Webcam", "bus": "usb", "node": "video0"}
    tools = Tools()
    tools.frame = b"\xff\xd8\xff\xc4\x00\x02\xff\xda\x00\x02x\xff\xd9"
    result, image = av.camera_still(camera, run=tools, work=tmp_path)
    assert result == {"ok": True, "result": "ok", "device": "Acme Webcam"} and image == tools.frame
    assert not list(tmp_path.iterdir()), "the still is not left on the disk"
    tools.frame = b""
    assert av.camera_still(camera, run=tools, work=tmp_path)[0]["result"] == "no_answer"
    tools.frame = b"YUYV raw frame"
    assert av.camera_still(camera, run=tools, work=tmp_path)[0]["result"] == "no_jpeg"
    tools.said = b"VIDIOC_STREAMON returned -1 (Device or resource busy)"
    assert av.camera_still(camera, run=tools, work=tmp_path)[0]["result"] == "busy"
    assert av.camera_still(None)[0] == {"ok": False, "result": "no_camera"}

    def hangs(argv, **_kwargs):
        raise subprocess.TimeoutExpired(argv, 8)

    assert av.camera_still(camera, run=hangs, work=tmp_path)[0]["result"] == "no_answer"


def test_a_test_is_answered_to_the_server_and_only_one_runs(tmp_path: Path) -> None:
    answers: list[dict] = []
    stills: list[tuple[str, bytes]] = []
    tools = Tools()
    tools.frame = b"\xff\xd8\xff\xc4\x00\x02\xff\xda\x00\x02x\xff\xd9"
    camera = {"id": "cam", "name": "Acme Webcam", "bus": "usb", "node": "video0"}
    m = manager(tmp_path, tools, cameras=lambda: [camera], post_result=answers.append,
                post_still=lambda rid, image: stills.append((rid, image)) or True)
    m.poll()
    assert m.test({"type": "av_test", "test": "speaker", "id": "a1", "volume": 30}) is True
    assert answers[-1] == {"id": "a1", "test": "speaker", "ok": True, "result": "played",
                           "device": "Acme Speaker", "volume": 30}
    assert m.test({"type": "av_test", "test": "camera", "id": "a2"}) is True
    assert stills == [("a2", tools.frame)] and answers[-1]["result"] == "ok"
    # A request that makes no sense starts nothing.
    assert m.test({"type": "av_test", "test": "smell", "id": "a3"}) is False
    assert m.test({"type": "av_test", "test": "camera"}) is False
    # One at a time: the second is told so.
    m._testing = True
    assert m.test({"type": "av_test", "test": "microphone", "id": "a4"}) is False
    assert answers[-1] == {"id": "a4", "test": "microphone", "ok": False, "result": "busy_test"}


def test_the_browsers_sound_is_lowered_and_restored(tmp_path: Path) -> None:
    class Playing(Tools):
        def __call__(self, argv, **kwargs):
            if argv[:5] == ["pactl", "-f", "json", "list", "sink-inputs"]:
                self.calls.append(list(argv))
                return done(json.dumps([
                    {"index": 7, "properties": {"application.name": "Chromium"}},
                    {"index": 9, "properties": {"application.name": "mpv"}},
                ]).encode())
            return super().__call__(argv, **kwargs)

    tools = Playing()
    m = manager(tmp_path, tools)
    m.duck(True)
    m.duck(False)
    assert tools.ran("pactl", "set-sink-input-volume") == [
        ["pactl", "set-sink-input-volume", "7", "25%"],
        ["pactl", "set-sink-input-volume", "7", "100%"],
    ]


# --- how loud ------------------------------------------------------------------------


def test_a_speaker_nobody_set_a_volume_for_is_at_homeframes_default(tmp_path: Path) -> None:
    """The sound server brings a new device up at 40%: quiet. With no volume
    chosen the picked speaker is set to the default, unmuted."""
    tools = Tools()
    m = manager(tmp_path, tools)
    m.poll()
    assert ["pactl", "set-sink-volume", USB_SPEAKER["name"], f"{av.DEFAULT_SPEAKER_VOLUME}%"] \
        in tools.calls
    assert ["pactl", "set-sink-mute", USB_SPEAKER["name"], "0"] in tools.calls
    assert av.DEFAULT_SPEAKER_VOLUME == 80
    # The admin's volume replaces it; taking it away is the default again.
    m.apply_settings({"speaker_volume": 35})
    assert tools.ran("pactl", "set-sink-volume")[-1][-1] == "35%"
    m.apply_settings({"speaker_volume": None})
    assert tools.ran("pactl", "set-sink-volume")[-1][-1] == "80%"
    # The test sound with no volume asked is at the same one.
    m.test({"type": "av_test", "test": "speaker", "id": "s1"})
    assert tools.ran("pactl", "set-sink-volume")[-1] == [
        "pactl", "set-sink-volume", USB_SPEAKER["name"], "80%"]


def test_a_speaker_that_comes_back_is_set_again(tmp_path: Path) -> None:
    """Unplugged and plugged in, or restarted by itself: the sound server may
    bring it back at its own volume."""
    tools = Tools()
    sig = ["one"]
    m = manager(tmp_path, tools, sign=lambda: sig[0])
    m.apply_settings({"speaker_volume": 60})
    assert len(tools.ran("pactl", "set-sink-volume")) == 1
    tools.sinks = [HDMI]
    sig[0] = "two"
    m.poll()
    tools.sinks = [HDMI, USB_SPEAKER]
    sig[0] = "three"
    m.poll()
    assert tools.ran("pactl", "set-sink-volume")[-1] == [
        "pactl", "set-sink-volume", USB_SPEAKER["name"], "60%"]
    assert len(tools.ran("pactl", "set-sink-volume")) == 3


# --- a microphone that sends nothing ---------------------------------------------------


def _mics(recorders: list) -> tuple:
    started: list[list[str]] = []

    def popen(argv, **_kwargs):
        started.append(argv)
        return recorders.pop(0)

    return popen, started


def test_a_usb_microphone_that_sends_nothing_is_put_right_by_root_and_tested_once_more(
        tmp_path: Path) -> None:
    answers: list[dict] = []
    asked: list[int] = []
    popen, started = _mics([Recorder(b""), Recorder(tone(8000, 1.0))])
    m = manager(tmp_path, Tools(), popen=popen, post_result=answers.append,
                repair=lambda: asked.append(1) or True)
    m.poll()
    assert m.test({"type": "av_test", "test": "microphone", "id": "m1"}) is True
    assert asked == [1] and len(started) == 2
    # The admin is told why it takes longer, then how it ended.
    assert answers[0] == {"id": "m1", "test": "microphone", "ok": False, "result": "fixing",
                          "device": "Acme Mic Mono"}
    assert answers[-1]["result"] == "good" and answers[-1]["ok"] is True and len(answers) == 2


def test_root_is_asked_once_and_a_microphone_still_silent_says_so(tmp_path: Path) -> None:
    answers: list[dict] = []
    asked: list[int] = []
    popen, started = _mics([Recorder(b""), Recorder(b"")])
    m = manager(tmp_path, Tools(), popen=popen, post_result=answers.append,
                repair=lambda: asked.append(1) or True)
    m.poll()
    m.test({"type": "av_test", "test": "microphone", "id": "m2"})
    assert asked == [1] and len(started) == 2
    assert answers[-1] == {"id": "m2", "test": "microphone", "ok": False, "result": "no_data",
                           "device": "Acme Mic Mono"}
    # Root put nothing right (no device it knows, or it works): no second test.
    answers.clear()
    popen, started = _mics([Recorder(b"")])
    m = manager(tmp_path, Tools(), popen=popen, post_result=answers.append, repair=lambda: False)
    m.poll()
    m.test({"type": "av_test", "test": "microphone", "id": "m3"})
    assert len(started) == 1 and answers[-1]["result"] == "no_data"


def test_root_is_not_asked_for_a_built_in_microphone_or_one_that_is_only_quiet(
        tmp_path: Path) -> None:
    asked: list[int] = []
    answers: list[dict] = []
    onboard = {"name": "alsa_input.pci-0000_00_1f.3.analog-stereo", "description": "Built-in Mic",
               "properties": {"device.bus": "pci"}}
    popen, _started = _mics([Recorder(b"")])
    m = manager(tmp_path, Tools(sources=(onboard,)), popen=popen, post_result=answers.append,
                repair=lambda: asked.append(1) or True)
    m.poll()
    m.test({"type": "av_test", "test": "microphone", "id": "m4"})
    assert asked == [] and answers[-1]["result"] == "no_data"
    # Digital silence is data: the microphone answers, it hears nothing.
    popen, _started = _mics([Recorder(bytes(av.RATE * 2))])
    m = manager(tmp_path, Tools(), popen=popen, post_result=answers.append,
                repair=lambda: asked.append(1) or True)
    m.poll()
    m.test({"type": "av_test", "test": "microphone", "id": "m5"})
    assert asked == [] and answers[-1]["result"] == "silent"


def test_asking_root_is_a_file_with_an_id_and_the_answer_is_roots(tmp_path: Path) -> None:
    run_dir, state, helper = tmp_path / "run", tmp_path / "state", tmp_path / "helper"
    state.mkdir()
    # No helper to ask: nothing is written.
    assert av.repair_microphone(run_dir, root_state=state, helper=helper, wait=0.0) is False
    assert not run_dir.exists()
    helper.write_text("")
    clock = iter(range(100))

    def root_answers(outcome: str):
        def sleep(_seconds: float) -> None:
            request = json.loads((run_dir / "audio-quirks-request").read_text())
            assert set(request) == {"request", "at"} and len(request["request"]) == 32
            (state / "audio-quirks.json").write_text(json.dumps(
                {"request": request["request"], "devices": [{"outcome": outcome}]}))
        return sleep

    for outcome, fixed in (("fixed", True), ("ok", False), ("tried_already", False)):
        # An answer to an earlier request is not this one's.
        (state / "audio-quirks.json").write_text(json.dumps(
            {"request": "0" * 32, "devices": [{"outcome": "fixed"}]}))
        assert av.repair_microphone(run_dir, root_state=state, helper=helper, wait=10.0,
                                    sleep=root_answers(outcome),
                                    clock=lambda: next(clock)) is fixed
    # Root never answers: the wait ends.
    (state / "audio-quirks.json").unlink()
    assert av.repair_microphone(run_dir, root_state=state, helper=helper, wait=3.0,
                                sleep=lambda _s: None, clock=lambda: next(clock)) is False


# --- sound setup, as root says it went -------------------------------------------------


def test_roots_sound_setup_rides_the_report_whether_or_not_voice_is_on(tmp_path: Path) -> None:
    state = tmp_path / "root-state"
    state.mkdir()
    changed: list[int] = []
    m = manager(tmp_path, Tools(), root_state=state, on_change=lambda: changed.append(1))
    m.poll()
    assert "sound_setup" not in m.report_fields()
    # Root starts: said at once (the tick sees the file), then how it ended.
    (state / "sound-result.json").write_text(json.dumps(
        {"state": "running", "reason": None, "voice": False, "at": "2026-12-09T05:00:00+00:00"}))
    before = len(changed)
    m.poll()
    assert len(changed) == before + 1
    assert m.report_fields() == {"sound_setup": {
        "state": "running", "reason": None, "voice": False, "at": "2026-12-09T05:00:00+00:00"}}
    assert m.report_fields() == {}
    (state / "sound-result.json").write_text(json.dumps(
        {"state": "failed", "ok": False, "reason": "no_bundle", "voice": False,
         "at": "2026-12-09T05:00:02+00:00"}))
    sent = m.report_fields()["sound_setup"]
    assert (sent["state"], sent["reason"]) == ("failed", "no_bundle")
    # Lost, or the server restarted: said again.
    m.not_heard()
    assert m.report_fields()["sound_setup"] == sent
    assert m.report_fields(wanted=True)["sound_setup"] == sent


def test_a_result_from_an_older_helper_reads_as_done_or_failed() -> None:
    assert av.sound_setup_state({"ok": False, "reason": "no_bundle", "voice": True,
                                 "at": "2026-12-08T04:00:00+00:00"}) == {
        "state": "failed", "reason": "no_bundle", "voice": True,
        "at": "2026-12-08T04:00:00+00:00"}
    assert av.sound_setup_state({"ok": True, "reason": None})["state"] == "done"
    for nothing in (None, [], {}, {"state": "exploded"}):
        assert av.sound_setup_state(nothing) is None


def test_a_screen_with_no_helper_to_ask_says_that(tmp_path: Path) -> None:
    m = manager(tmp_path, Tools(), root_state=tmp_path / "none")
    m.setup_asked(False)
    said = m.report_fields()["sound_setup"]
    assert (said["state"], said["reason"]) == ("failed", "no_helper")
    m.setup_asked(True)
    assert "sound_setup" not in m.report_fields()


# --- a microphone array's voice channel -------------------------------------------------

ARRAY = {"name": "alsa_input.usb-Acme_Array-00.analog-surround-21", "index": 71,
         "description": "Acme Array", "channel_map": "front-left,front-right,lfe",
         "properties": {"device.bus": "usb", "device.vendor.id": "0x2886",
                        "device.product.id": "0x001e"}}
CAMERA_MIC = {"name": "alsa_input.usb-Acme_Webcam-02.mono-fallback", "index": 60,
              "description": "Acme Webcam Mono", "channel_map": "mono",
              "properties": {"device.bus": "usb", "device.vendor.id": "0x046d",
                             "device.product.id": "0x0825"}}
VOICE = "hf_voice_mic"


def _listed(*sources: dict) -> tuple[list[dict], dict]:
    raw = json.dumps(list(sources)).encode()
    return av._devices(raw, sources=True), av.source_details(raw)


def test_the_rule_is_for_that_device_with_that_channel_among_several() -> None:
    _inputs, details = _listed(ARRAY, CAMERA_MIC)
    rule = av.voice_rule(details[ARRAY["name"]])
    assert rule["source"] == VOICE and rule["channel"] == "front-left"
    assert av.voice_rule(details[CAMERA_MIC["name"]]) is None and av.voice_rule(None) is None
    # The same maker's other product, the device with one channel, and ids
    # said without "0x" (PulseAudio's way).
    other = {**ARRAY, "properties": {**ARRAY["properties"], "device.product.id": "0x0018"}}
    mono = {**ARRAY, "channel_map": "mono"}
    plain = {**ARRAY, "properties": {**ARRAY["properties"], "device.vendor.id": "2886",
                                     "device.product.id": "001e"}}
    assert av.voice_rule(av.source_details(json.dumps([other]).encode())[ARRAY["name"]]) is None
    assert av.voice_rule(av.source_details(json.dumps([mono]).encode())[ARRAY["name"]]) is None
    assert av.voice_rule(av.source_details(json.dumps([plain]).encode())[ARRAY["name"]]) == rule
    for row in av.VOICE_SOURCES:
        assert set(row) - {"cancels_echo"} == {"id", "vendor", "products", "channel", "source"}


def test_the_plan_makes_remakes_and_removes_the_voice_source() -> None:
    made = {"name": VOICE, "index": 90, "description": "Remapped", "channel_map": "mono",
            "properties": {}}
    step = {"source": VOICE, "master": ARRAY["name"], "channel": "front-left", "index": 71}
    # The device and no voice source: made.
    assert av.voice_plan(*_listed(CAMERA_MIC, ARRAY), {}) == [{"do": "load", **step}]
    # Both, made for this device: nothing.
    assert av.voice_plan(*_listed(ARRAY, made), {VOICE: 71}) == []
    # Both, and the device is a new one (it restarted itself): made again.
    assert av.voice_plan(*_listed(ARRAY, made), {VOICE: 55}) == [{"do": "reload", **step}]
    # Both, and this agent did not make it (the agent restarted): kept.
    assert av.voice_plan(*_listed(ARRAY, made), {}) == []
    # The device is gone: its voice source goes too.
    assert av.voice_plan(*_listed(CAMERA_MIC, made), {VOICE: 71}) == [
        {"do": "unload", "source": VOICE}]
    # No such device, no such source: nothing, on nearly every screen.
    assert av.voice_plan(*_listed(CAMERA_MIC), {}) == []


def test_the_voice_source_reads_as_the_devices_microphone_and_the_raw_one_is_left_out() -> None:
    made = {"name": VOICE, "index": 90, "description": "Remapped", "properties": {}}
    inputs, details = _listed(CAMERA_MIC, ARRAY, made)
    shown, first = av.with_voice_sources(inputs, details)
    assert shown == [
        {"id": CAMERA_MIC["name"], "name": "Acme Webcam Mono", "bus": "usb"},
        {"id": VOICE, "name": "Acme Array", "bus": "usb"},
    ]
    assert first == {VOICE}
    # Automatic takes it before another USB microphone listed earlier.
    assert av.pick(shown, None, first) == (shown[1], True)
    assert av.pick(shown, CAMERA_MIC["name"], first) == (shown[0], False)
    # It could not be made: the device is listed as it is.
    inputs, details = _listed(CAMERA_MIC, ARRAY)
    assert av.with_voice_sources(inputs, details) == (inputs, set())


def test_the_agent_makes_the_voice_source_picks_it_and_restarts_the_satellite(
        tmp_path: Path) -> None:
    tools = Tools(sources=[MONITOR, CAMERA_MIC, ARRAY])
    restarted: list[int] = []
    sig = ["one"]
    m = manager(tmp_path, tools, sign=lambda: sig[0], on_microphone=lambda: restarted.append(1))
    m.poll()
    # The module, as it was proven by hand on the device.
    assert tools.ran("pactl", "load-module") == [[
        "pactl", "load-module", "module-remap-source", f"master={ARRAY['name']}",
        "master_channel_map=front-left", "channel_map=mono", "remix=false",
        f"source_name={VOICE}"]]
    assert ["pactl", "set-default-source", VOICE] in tools.calls
    assert restarted == [1]
    said = m.report_fields()["av"]
    assert said["audio"]["inputs"] == [
        {"id": CAMERA_MIC["name"], "name": "Acme Webcam Mono", "bus": "usb"},
        {"id": VOICE, "name": "Acme Array", "bus": "usb"}]
    assert said["picked"]["microphone"] == VOICE and said["picked"]["microphone_auto"] is True
    # Steady: not made twice, the satellite not restarted again.
    sig[0] = "two"
    m.poll()
    assert len(tools.ran("pactl", "load-module")) == 1 and restarted == [1]
    # The microphone test listens on it.
    answers: list[dict] = []
    started: list[list[str]] = []
    m._post_result = answers.append
    m._popen = lambda argv, **_k: started.append(argv) or Recorder(tone(8000, 1.0))
    m.test({"type": "av_test", "test": "microphone", "id": "v1"})
    assert f"--device={VOICE}" in started[0] and answers[-1]["device"] == "Acme Array"


def test_a_device_that_comes_back_gets_its_voice_source_again(tmp_path: Path) -> None:
    tools = Tools(sources=[ARRAY])
    restarted: list[int] = []
    sig = ["one"]
    m = manager(tmp_path, tools, sign=lambda: sig[0], on_microphone=lambda: restarted.append(1))
    m.poll()
    # Pulled (or restarting itself): the voice source goes with it.
    tools.sources = [s for s in tools.sources if s["name"] != ARRAY["name"]]
    sig[0] = "two"
    m.poll()
    assert len(tools.ran("pactl", "unload-module")) == 1
    assert m.snapshot["audio"]["inputs"] == []
    # Back, as a new device: made again, default again, the satellite again.
    tools.sources.append({**ARRAY, "index": 99})
    sig[0] = "three"
    m.poll()
    assert len(tools.ran("pactl", "load-module")) == 2 and restarted == [1, 1]
    assert m.snapshot["picked"]["microphone"] == VOICE
    # Back so fast that it was never seen gone: the same name, a new device.
    tools.sources = [{**s, "index": 120} if s["name"] == ARRAY["name"] else s for s in tools.sources]
    sig[0] = "four"
    m.poll()
    assert len(tools.ran("pactl", "load-module")) == 3 and len(tools.ran("pactl", "unload-module")) == 2


def test_a_sound_server_that_restarted_gets_the_voice_source_back(tmp_path: Path,
                                                                 monkeypatch) -> None:
    """No card came or went, so nothing says "look again": the agent asks
    once a minute, only on a screen that has such a device."""
    tools = Tools(sources=[ARRAY])
    m = manager(tmp_path, tools)
    m.poll()
    asked = len(tools.calls)
    m.poll()
    assert len(tools.calls) == asked
    tools.sources, tools.modules = [ARRAY], []
    monkeypatch.setattr(av, "VOICE_CHECK_S", -1.0)
    m.poll()
    assert len(tools.ran("pactl", "load-module")) == 2
    # A screen with no such device never asks.
    plain = Tools()
    m = manager(tmp_path, plain)
    m.poll()
    asked = len(plain.calls)
    m.poll()
    assert len(plain.calls) == asked


def test_a_microphone_chosen_before_means_the_device_and_a_refusal_lists_it_raw(
        tmp_path: Path) -> None:
    tools = Tools(sources=[CAMERA_MIC, ARRAY])
    m = manager(tmp_path, tools)
    m.apply_settings({"microphone": ARRAY["name"]})
    picked = m.snapshot["picked"]
    assert picked["microphone"] == VOICE and picked["microphone_auto"] is False
    # The sound server will not make it: the device is used as it is.
    tools = Tools(sources=[ARRAY])
    tools.refuses_modules = True
    m = manager(tmp_path, tools)
    m.poll()
    assert m.snapshot["audio"]["inputs"] == [
        {"id": ARRAY["name"], "name": "Acme Array", "bus": "usb"}]
    assert m.snapshot["picked"]["microphone"] == ARRAY["name"]


def test_only_a_voice_channel_source_cancels_the_speaker() -> None:
    assert av.source_cancels_echo("hf_voice_mic") is True
    assert av.source_cancels_echo("alsa_input.usb-Acme_Mic-00.mono-fallback") is False
    assert av.source_cancels_echo(None) is False


def test_roots_answer_is_read_only_once_every_device_has_its_outcome(tmp_path: Path) -> None:
    """Root writes the file before it sends the command, with no outcome yet:
    on the first real device that read as "nothing was put right"."""
    run_dir, state, helper = tmp_path / "run", tmp_path / "state", tmp_path / "helper"
    state.mkdir()
    helper.write_text("")
    clock = iter(range(100))
    writes = [[{"quirk": "q", "usb": "0000:0000", "port": "1-1"}],
              [{"quirk": "q", "usb": "0000:0000", "port": "1-1", "outcome": "fixed"}]]

    def sleep(_seconds: float) -> None:
        request = json.loads((run_dir / "audio-quirks-request").read_text())
        (state / "audio-quirks.json").write_text(json.dumps(
            {"request": request["request"], "devices": writes.pop(0)}))

    assert av.repair_microphone(run_dir, root_state=state, helper=helper, wait=10.0,
                                sleep=sleep, clock=lambda: next(clock)) is True
    assert writes == []


def test_a_voice_source_that_was_just_made_is_listened_to_and_a_silent_one_put_right(
        tmp_path: Path) -> None:
    """After a start of the computer nobody runs a microphone test: the agent
    listens once itself, or the satellite would wait on a dead microphone."""
    tools = Tools(sources=[ARRAY])
    asked: list[int] = []
    popen, started = _mics([Recorder(b""), Recorder(tone(8000, 1.0))])
    m = manager(tmp_path, tools, popen=popen, repair=lambda: asked.append(1) or True)
    m.poll()
    assert asked == [1] and len(started) == 2
    assert all(f"--device={VOICE}" in argv for argv in started)
    # One that gives data is left alone, and nobody is asked.
    tools = Tools(sources=[ARRAY])
    asked.clear()
    popen, started = _mics([Recorder(tone(8000, 1.0))])
    m = manager(tmp_path, tools, popen=popen, repair=lambda: asked.append(1) or True)
    m.poll()
    assert asked == [] and len(started) == 1


def test_a_voice_source_that_stays_silent_is_not_asked_about_forever(tmp_path: Path) -> None:
    tools = Tools(sources=[ARRAY])
    asked: list[int] = []
    m = manager(tmp_path, tools, popen=lambda argv, **_k: Recorder(b""),
                repair=lambda: asked.append(1) or False)
    m.poll()
    for _ in range(3):
        m._voice_unheard = True
        m._listen_once()
    assert len(asked) == av.VOICE_REPAIRS


def test_a_stale_voice_source_module_is_removed_before_a_new_one_is_made(tmp_path: Path) -> None:
    """The sound server dropped the source from its list while the device
    restarted and kept the module: two of one name stayed on the first device."""
    tools = Tools(sources=[ARRAY])
    tools.modules = [{"index": 7, "name": "module-remap-source",
                      "argument": f"master=gone source_name={VOICE}"}]
    m = manager(tmp_path, tools)
    m.poll()
    assert tools.ran("pactl", "unload-module") == [["pactl", "unload-module", "7"]]
    assert len(tools.ran("pactl", "load-module")) == 1


def test_two_modules_of_one_voice_source_left_by_an_older_agent_become_one(tmp_path: Path) -> None:
    """An agent before 0.7.8 could not unload on Debian 13 and left a second
    module making the same name. The source is listed, so the plan has
    nothing to do: the agent looks at the modules once, and makes it again
    as one."""
    tools = Tools(sources=[ARRAY, {"name": VOICE, "index": 41, "description": "Remapped source",
                                   "channel_map": "mono", "properties": {}}])
    tools.modules = [
        {"index": 7, "name": "module-remap-source",
         "argument": f"master=gone source_name={VOICE}"},
        {"index": 9, "name": "module-remap-source",
         "argument": f"master={ARRAY['name']} source_name={VOICE}"},
        {"index": 3, "name": "module-remap-source", "argument": "source_name=somebody_elses"},
    ]
    restarted: list[int] = []
    sig = ["one"]
    m = manager(tmp_path, tools, sign=lambda: sig[0], on_microphone=lambda: restarted.append(1))
    m.poll()
    assert tools.ran("pactl", "unload-module") == [["pactl", "unload-module", "7"],
                                                   ["pactl", "unload-module", "9"]]
    assert len(tools.ran("pactl", "load-module")) == 1 and restarted == [1]
    assert [module["index"] for module in tools.modules if VOICE in module["argument"]] != [7, 9]
    assert len([module for module in tools.modules if VOICE in module["argument"]]) == 1
    assert m.snapshot["picked"]["microphone"] == VOICE
    # Looked at once in a run of the agent, not at every look.
    asked = len(tools.ran("pactl", "list", "short", "modules"))
    sig[0] = "two"
    m.poll()
    assert len(tools.ran("pactl", "list", "short", "modules")) == asked
    assert len(tools.ran("pactl", "load-module")) == 1


def test_one_module_of_a_voice_source_that_lived_on_is_left_alone(tmp_path: Path) -> None:
    """The agent restarted and the source is as it should be: looked at, not
    remade, the satellite not restarted."""
    tools = Tools(sources=[ARRAY, {"name": VOICE, "index": 41, "description": "Remapped source",
                                   "channel_map": "mono", "properties": {}}])
    tools.modules = [{"index": 9, "name": "module-remap-source",
                      "argument": f"master={ARRAY['name']} source_name={VOICE}"}]
    restarted: list[int] = []
    m = manager(tmp_path, tools, on_microphone=lambda: restarted.append(1))
    m.poll()
    assert len(tools.ran("pactl", "list", "short", "modules")) == 1
    assert tools.ran("pactl", "unload-module") == [] and tools.ran("pactl", "load-module") == []
    assert restarted == []
