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
            what = {"sinks": self.sinks, "sources": self.sources, "sink-inputs": []}[argv[4]]
            return done(json.dumps(what).encode())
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
    assert ["pactl", "set-default-source", USB_MIC["name"]] in tools.calls
    assert not tools.ran("pactl", "set-source-volume")
    assert m.snapshot["picked"]["speaker_auto"] is False
    # The same settings again change nothing.
    asked = len(tools.calls)
    m.apply_settings({"speaker": HDMI["name"], "speaker_volume": 70, "microphone": None})
    assert len(tools.calls) == asked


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
    assert av.mic_test(device, popen=lambda *_a, **_k: Recorder(b""), seconds=0.2) == {
        "ok": False, "result": "failed", "device": "Mic"}

    def missing(*_a, **_k):
        raise FileNotFoundError("parec")

    assert av.mic_test(device, popen=missing)["result"] == "no_tools"


def test_the_test_tone_is_made_here_and_played_on_the_chosen_speaker(tmp_path: Path) -> None:
    tools = Tools()
    device = {"id": USB_SPEAKER["name"], "name": "Acme Speaker", "bus": "usb"}
    result = av.speaker_test(device, 50, tmp_path / "av" / "tone.wav", run=tools, env={})
    assert result == {"ok": True, "result": "played", "device": "Acme Speaker", "volume": 50}
    call = tools.ran("paplay")[0]
    assert f"--device={USB_SPEAKER['name']}" in call and "--volume=32768" in call
    with wave.open(str(tmp_path / "av" / "tone.wav")) as made:
        assert made.getnchannels() == 1 and 0.5 < made.getnframes() / made.getframerate() < 1.5
    assert av.speaker_test(None, 50, tmp_path / "t.wav") == {"ok": False, "result": "no_speaker"}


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
