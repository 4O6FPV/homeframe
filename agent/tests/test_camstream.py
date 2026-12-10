"""The house camera's streamer (camstream.py): how the camera is opened, and
one round of sending.

Pinned:

- the publish URL never reaches a command line, a repr or the state file;
- a camera that gives H.264 itself is read as it is, with no encoder;
  otherwise raw frames before Motion-JPEG, and the encoders in order, each
  only where the machine can have it;
- the server is signed in to before the camera is opened;
- an encoder that gives no picture is dropped and the next is tried at once;
- what is said in the state file: `starting`, `live`, `failed` and why.

No camera, no ffmpeg and no network here: the capture is a pipe a test
writes H.264 into, and the publisher is a fake.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

from hadash_agent import camstream
from hadash_agent.camstream import Plan, Settings, State, Streamer
from hadash_agent.rtsp import RtspError, RtspUrl
from tests.test_rtsp import IDR, PPS, SLICE, SPS, stream

SECRET = "s3cret-word"
URL = f"rtsp://cam:{SECRET}@192.0.2.10:8554/kitchen_screen"

LOGITECH = """ioctl: VIDIOC_ENUM_FMT
\tType: Video Capture

\t[0]: 'YUYV' (YUYV 4:2:2)
\t\tSize: Discrete 640x480
\t\t\tInterval: Discrete 0.033s (30.000 fps)
\t\tSize: Discrete 1280x720
\t\t\tInterval: Discrete 0.100s (10.000 fps)
\t\t\tInterval: Discrete 0.200s (5.000 fps)
\t[1]: 'MJPG' (Motion-JPEG, compressed)
\t\tSize: Discrete 1280x720
\t\t\tInterval: Discrete 0.033s (30.000 fps)
\t\t\tInterval: Discrete 0.067s (15.000 fps)
\t\tSize: Discrete 1920x1080
\t\t\tInterval: Discrete 0.033s (30.000 fps)
"""
H264_CAMERA = LOGITECH + """\t[2]: 'H264' (H.264, compressed)
\t\tSize: Discrete 1280x720
\t\t\tInterval: Discrete 0.033s (30.000 fps)
\t\tSize: Discrete 1920x1080
\t\t\tInterval: Discrete 0.033s (30.000 fps)
"""
ENCODERS = """Encoders:
 V..... = Video
 ------
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
 V....D h264_v4l2m2m         V4L2 mem2mem H.264 encoder wrapper (codec h264)
 V....D h264_vaapi           H.264/AVC (VAAPI) (codec h264)
 V....D mjpeg                MJPEG (Motion JPEG)
"""


def settings(tmp_path: Path, **more) -> Settings:
    device = tmp_path / "video0"
    device.write_bytes(b"")
    return Settings(url=RtspUrl.parse(URL), device=str(device), **more)


# --- settings ----------------------------------------------------------------------------


def test_settings_are_checked_and_never_show_the_password() -> None:
    made = camstream.settings_from({"url": URL, "device": "/dev/video2", "resolution": "640x480",
                                    "fps": 10, "bitrate_kbps": 800})
    assert made is not None
    assert (made.device, made.size, made.fps, made.kbps) == ("/dev/video2", (640, 480), 10, 800)
    assert SECRET not in repr(made) and "192.0.2.10:8554/kitchen_screen" in repr(made)
    # Anything out of range is the conservative default: 1280x720, 5 a second, 1200 kbit/s.
    loose = camstream.settings_from({"url": URL, "device": "/dev/video0", "resolution": "9x9",
                                     "fps": 500, "bitrate_kbps": True})
    assert loose is not None and (loose.size, loose.fps, loose.kbps) == ((1280, 720), 5, 1200)


@pytest.mark.parametrize("raw", [
    None, [], {"url": URL}, {"url": "http://192.0.2.10/x", "device": "/dev/video0"},
    {"url": URL, "device": "/dev/video0; rm -rf /"}, {"url": URL, "device": "/etc/passwd"},
    {"url": URL, "device": 0},
])
def test_settings_that_cannot_be_run_are_none(raw) -> None:
    assert camstream.settings_from(raw) is None


# --- what the camera offers ----------------------------------------------------------------


def test_the_formats_a_camera_lists() -> None:
    offered = camstream.formats(LOGITECH)
    assert offered["YUYV"] == {(640, 480): [30.0], (1280, 720): [10.0, 5.0]}
    assert offered["MJPG"][(1920, 1080)] == [30.0]
    # A format that takes any size in a range is offered at the size asked for.
    ranged = camstream.formats(
        "\t[0]: 'YU12' (Planar YUV 4:2:0)\n\t\tSize: Stepwise 64x64 - 2592x1944 with step 2/2\n",
        wanted=(1280, 720))
    assert ranged == {"YU12": {(1280, 720): []}}
    assert camstream.formats("no such device") == {}


def test_the_size_nearest_what_was_asked_never_bigger_when_a_smaller_exists() -> None:
    offered = [(640, 480), (1920, 1080), (800, 600)]
    assert camstream.nearest_size(offered, (1280, 720)) == (800, 600)
    assert camstream.nearest_size([(1920, 1080)], (1280, 720)) == (1920, 1080)
    assert camstream.nearest_size(offered, (640, 480)) == (640, 480)
    assert camstream.nearest_size([], (640, 480)) is None


def test_the_plan_is_the_cheapest_the_camera_gives() -> None:
    plain = camstream.formats(LOGITECH)
    # Raw frames at the size and rate asked for: nothing to decode.
    assert camstream.plan(plain, (1280, 720), 5, ffmpeg=True) == Plan(
        "encode", "YUYV", (1280, 720), 5)
    # Faster than raw frames come: Motion-JPEG, at the lowest rate that is enough.
    assert camstream.plan(plain, (1280, 720), 15, ffmpeg=True) == Plan(
        "encode", "MJPG", (1280, 720), 15)
    # No encoder on the screen, and no H.264 from the camera: no way.
    assert camstream.plan(plain, (1280, 720), 5, ffmpeg=False) is None
    # The camera's own H.264 wins, with or without ffmpeg: no encoder runs.
    own = camstream.formats(H264_CAMERA)
    for ffmpeg in (True, False):
        assert camstream.plan(own, (1280, 720), 5, ffmpeg=ffmpeg) == Plan(
            "copy", "H264", (1280, 720), 30)
    # ...unless it only comes bigger than asked and an encoder can give the size.
    assert camstream.plan(own, (640, 480), 5, ffmpeg=True) == Plan(
        "encode", "YUYV", (640, 480), 30)
    assert camstream.plan(own, (640, 480), 5, ffmpeg=False) == Plan(
        "copy", "H264", (1280, 720), 30)
    assert camstream.plan({}, (1280, 720), 5, ffmpeg=True) is None


def test_encoders_are_tried_in_order_and_only_where_the_machine_can_have_them(tmp_path) -> None:
    listed = camstream.encoders_listed(ENCODERS)
    assert listed == ["h264_vaapi", "h264_v4l2m2m", "libx264"]
    dri, v4l = tmp_path / "dri", tmp_path / "v4l"
    # Nothing but a processor: software only.
    assert camstream.encoders_here(listed, dri=dri, v4l=v4l) == ["libx264"]
    # A PC's graphics chip.
    dri.mkdir()
    (dri / "card0").write_bytes(b"")
    (dri / "renderD128").write_bytes(b"")
    assert camstream.encoders_here(listed, dri=dri, v4l=v4l) == ["h264_vaapi", "libx264"]
    assert camstream.render_node(dri) == str(dri / "renderD128")
    # A board with a codec device (a Raspberry Pi 4) and no render node.
    (dri / "renderD128").unlink()
    (v4l / "video11").mkdir(parents=True)
    (v4l / "video11" / "name").write_text("bcm2835-codec-encode\n")
    assert camstream.encoders_here(listed, dri=dri, v4l=v4l) == ["h264_v4l2m2m", "libx264"]
    assert camstream.encoders_listed("") == []


def test_no_command_line_carries_the_address(tmp_path) -> None:
    made = settings(tmp_path, fps=5, kbps=1200)
    lines = [
        camstream.command(Plan("copy", "H264", (1280, 720), 30), made, None),
        camstream.command(Plan("encode", "MJPG", (1280, 720), 15), made, "libx264"),
        camstream.command(Plan("encode", "YUYV", (1280, 720), 5), made, "h264_vaapi",
                          render="/dev/dri/renderD129"),
        camstream.command(Plan("encode", "YUYV", (640, 480), 30), made, "h264_v4l2m2m"),
    ]
    for argv in lines:
        said = " ".join(argv)
        assert "192.0.2.10" not in said and SECRET not in said and "rtsp" not in said
        assert made.device in argv
    copy, software, vaapi, board = lines
    # The camera's own H.264: the camera tool, no ffmpeg.
    assert copy[0] == "v4l2-ctl" and "--stream-to=-" in copy
    assert "--set-fmt-video=width=1280,height=720,pixelformat=H264" in copy
    # Software: the fastest preset, two threads, the rate asked for, a key frame every 2 s.
    assert software[0] == "ffmpeg" and software[-1] == "pipe:1"
    for pair in (["-input_format", "mjpeg"], ["-framerate", "15"], ["-r", "5"],
                 ["-preset", "ultrafast"], ["-threads", "2"], ["-b:v", "1200k"], ["-g", "10"]):
        at = software.index(pair[0])
        assert software[at:at + 2] == pair, pair
    assert vaapi[vaapi.index("-vaapi_device") + 1] == "/dev/dri/renderD129"
    assert "h264_vaapi" in vaapi and "format=nv12,hwupload" in vaapi
    assert "h264_v4l2m2m" in board and board[board.index("-input_format") + 1] == "yuyv422"


# --- the state file --------------------------------------------------------------------------


def test_the_state_file_says_codes_only(tmp_path) -> None:
    path = tmp_path / "camera-state.json"
    state = State(path)
    state.say("starting")
    assert json.loads(path.read_text())["state"] == "starting"
    state.say("live", None, encoder="libx264", size="1280x720")
    said = json.loads(path.read_text())
    assert (said["state"], said["why"], said["encoder"], said["size"]) == (
        "live", None, "libx264", "1280x720")
    assert said["version"] and said["pid"] == os.getpid()
    state.say("failed", "refused")
    assert json.loads(path.read_text())["why"] == "refused"
    assert not list(tmp_path.glob(".camera-state*"))


# --- one round --------------------------------------------------------------------------------


class Child:
    """The capture program: a pipe the test's bytes come out of."""

    def __init__(self, data: bytes, said: bytes = b"", hold: threading.Event | None = None) -> None:
        out_r, out_w = os.pipe()
        err_r, err_w = os.pipe()
        self.stdout = os.fdopen(out_r, "rb", 0)
        self.stderr = os.fdopen(err_r, "rb", 0)
        self.ended = threading.Event()
        self.terminated = False

        def write() -> None:
            try:
                os.write(err_w, said)
                os.write(out_w, data)
                if hold is not None:
                    # Stays open, as a camera that keeps running.
                    hold.wait(5)
            finally:
                os.close(out_w)
                os.close(err_w)
                self.ended.set()

        threading.Thread(target=write, daemon=True).start()

    def poll(self):
        return 0 if self.ended.is_set() else None

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.terminated = True

    def wait(self, timeout=None):
        self.ended.wait(timeout)
        return 0


class FakePublisher:
    def __init__(self, log: list, fail: str | None = None) -> None:
        self.log, self.fail = log, fail
        self.sent: list[tuple[bytes, int, bool]] = []

    def open(self) -> None:
        self.log.append("open")
        if self.fail:
            raise RtspError(self.fail)

    def announce(self, sps: bytes, pps: bytes) -> None:
        self.log.append(("announce", sps, pps))

    def send(self, nal: bytes, stamp: int, last: bool) -> None:
        self.sent.append((nal, stamp, last))

    def close(self) -> None:
        self.log.append("close")


class House:
    """A streamer with every tool faked: what the camera lists, which
    programs exist, and what each capture command gives."""

    def __init__(self, tmp_path: Path, *, listing: str = LOGITECH, ffmpeg: bool = True,
                 encoders: list[str] | None = None, fail: str | None = None) -> None:
        self.log: list = []
        self.spawned: list[list[str]] = []
        self.children: list[Child] = []
        self.gives: dict[str, bytes] = {}
        self.says: dict[str, bytes] = {}
        self.listing = listing
        self.publisher = FakePublisher(self.log, fail)
        self.state_path = tmp_path / "camera-state.json"
        self.streamer = Streamer(
            settings(tmp_path), State(self.state_path),
            run=self._run, popen=self._popen, publisher=lambda _url: self.publisher,
            sleep=lambda _s: True,      # one failed round, then the loop ends
            which=lambda tool: ffmpeg if tool == "ffmpeg" else True,
            encoders=lambda listed: [e for e in listed
                                     if e in (encoders or ["h264_vaapi", "libx264"])],
        )

    def _run(self, argv, **_kw):
        if argv[0] == "v4l2-ctl":
            return subprocess.CompletedProcess(argv, 0, self.listing.encode(), b"")
        return subprocess.CompletedProcess(argv, 0, ENCODERS.encode(), b"")

    def _popen(self, argv, **_kw):
        self.log.append("camera")
        self.spawned.append(list(argv))
        how = "copy" if argv[0] == "v4l2-ctl" else argv[argv.index("-c:v") + 1]
        child = Child(self.gives.get(how, b""), self.says.get(how, b""))
        self.children.append(child)
        return child

    def state(self) -> dict:
        return json.loads(self.state_path.read_text())


#: Two pictures and the start of a third: parameter sets, a key frame, a second
#: picture, the delimiter that ends it, and a unit that is still arriving (a
#: unit is whole only once the next one starts, so the last is never sent).
VIDEO = stream(b"\x09\xf0", SPS, PPS, IDR, b"\x09\xf0", SLICE, b"\x09\xf0", SLICE)


def test_the_server_is_signed_in_to_before_the_camera_is_opened(tmp_path) -> None:
    house = House(tmp_path, fail="refused")
    house.streamer.loop()
    assert house.log == ["open"]            # never the camera
    assert house.spawned == []
    # `stopped` is the loop's last word; before it, why.
    assert house.state()["state"] == "stopped"


def test_a_refusal_is_said_in_the_state_file(tmp_path, monkeypatch) -> None:
    house = House(tmp_path, fail="refused")
    said: list[tuple] = []
    real = house.streamer._state.say
    monkeypatch.setattr(house.streamer._state, "say",
                        lambda state, why=None, **more: (said.append((state, why)),
                                                         real(state, why, **more)))
    house.streamer.loop()
    assert said == [("starting", None), ("failed", "refused"), ("stopped", None)]
    assert SECRET not in house.state_path.read_text()


def test_a_round_sends_the_pictures_and_says_live(tmp_path) -> None:
    house = House(tmp_path, encoders=["libx264"])
    house.gives["libx264"] = VIDEO
    with pytest.raises(camstream.RoundFailed) as ended:
        house.streamer.round()
    # The capture ended (the pipe closed) after pictures flowed.
    assert ended.value.reason == "stalled"
    assert house.log[:2] == ["open", "camera"] and house.log[-1] == "close"
    assert ("announce", SPS, PPS) in house.log
    sent = house.publisher.sent
    # Nothing before the key frame but its parameter sets; delimiters are not sent.
    assert [nal for nal, _stamp, _last in sent] == [SPS, PPS, IDR, SLICE]
    # The last unit of each picture carries the marker.
    assert [last for _nal, _stamp, last in sent] == [False, False, True, True]
    # One time stamp per picture.
    assert sent[0][1] == sent[2][1] and sent[3][1] >= sent[2][1]
    assert house.children[0].terminated or house.children[0].ended.is_set()


def test_live_is_said_with_how_the_picture_is_made(tmp_path, monkeypatch) -> None:
    house = House(tmp_path, encoders=["libx264"])
    house.gives["libx264"] = VIDEO
    said: list[tuple] = []
    monkeypatch.setattr(house.streamer._state, "say",
                        lambda state, why=None, **more: said.append((state, why, more)))
    with pytest.raises(camstream.RoundFailed):
        house.streamer.round()
    assert ("live", None, {"encoder": "libx264", "size": "1280x720"}) in said


def test_a_camera_with_its_own_h264_runs_no_encoder(tmp_path) -> None:
    house = House(tmp_path, listing=H264_CAMERA, ffmpeg=False)
    house.gives["copy"] = VIDEO
    with pytest.raises(camstream.RoundFailed):
        house.streamer.round()
    assert [argv[0] for argv in house.spawned] == ["v4l2-ctl"]
    assert [nal for nal, _s, _l in house.publisher.sent] == [SPS, PPS, IDR, SLICE]


def test_an_encoder_that_gives_no_picture_is_dropped_for_the_next(tmp_path) -> None:
    house = House(tmp_path)                 # h264_vaapi, then libx264
    house.gives["libx264"] = VIDEO          # the graphics chip's gives nothing
    house.streamer.loop()
    tried = [argv[argv.index("-c:v") + 1] for argv in house.spawned]
    assert tried == ["h264_vaapi", "libx264"]
    assert [nal for nal, _s, _l in house.publisher.sent] == [SPS, PPS, IDR, SLICE]
    # Not tried again by this process.
    assert house.streamer._dropped == {"h264_vaapi"}


def test_why_a_round_cannot_start(tmp_path) -> None:
    def reason(house: House) -> str:
        with pytest.raises(camstream.RoundFailed) as failed:
            house.streamer.round()
        return failed.value.reason

    # A camera that needs an encoder, and no ffmpeg on the screen.
    assert reason(House(tmp_path, ffmpeg=False)) == "no_ffmpeg"
    # A camera that lists nothing usable.
    assert reason(House(tmp_path, listing="")) == "no_format"
    # Something else has the camera.
    busy = House(tmp_path, encoders=["libx264"])
    busy.says["libx264"] = b"/dev/video0: Device or resource busy\n"
    assert reason(busy) == "camera_busy"
    assert busy.streamer._dropped == set()   # not the encoder's fault
    # The camera is gone.
    gone = House(tmp_path)
    os.unlink(gone.streamer.settings.device)
    assert reason(gone) == "no_camera"
    assert gone.log == []                    # nothing was even signed in to
    # Every encoder gave nothing.
    none = House(tmp_path, encoders=["libx264"])
    assert reason(none) == "encoder"


def test_stopping_ends_the_capture(tmp_path) -> None:
    house = House(tmp_path, encoders=["libx264"])
    hold = threading.Event()
    child = Child(VIDEO, hold=hold)
    house.streamer._popen = lambda argv, **_kw: child

    def stop_soon() -> None:
        # Once pictures flow.
        for _ in range(500):
            if house.publisher.sent:
                break
            threading.Event().wait(0.01)
        house.streamer.stop()
        hold.set()

    threading.Thread(target=stop_soon, daemon=True).start()
    house.streamer.loop()
    assert child.terminated
    assert house.state()["state"] == "stopped"


def test_an_upside_down_camera_is_turned_by_the_encoder(tmp_path) -> None:
    raw = {"url": f"rtsp://viewer:{SECRET}@192.0.2.10:8554/hall", "device": "/dev/video0"}
    assert camstream.settings_from(raw).upside_down is False
    assert camstream.settings_from({**raw, "upside_down": "yes"}).upside_down is False
    turned = camstream.settings_from({**raw, "upside_down": True})
    assert turned.upside_down is True
    for encoder in ("libx264", "h264_v4l2m2m"):
        argv = camstream.command(Plan("encode", "MJPG", (1280, 720), 15), turned, encoder)
        assert argv[argv.index("-vf") + 1] == "hflip,vflip"
        plain = camstream.command(
            Plan("encode", "MJPG", (1280, 720), 15), camstream.settings_from(raw), encoder)
        assert "-vf" not in plain
    vaapi = camstream.command(Plan("encode", "YUYV", (1280, 720), 5), turned, "h264_vaapi")
    assert vaapi[vaapi.index("-vf") + 1] == "hflip,vflip,format=nv12,hwupload"
    # The camera's own H.264 is sent as it comes and cannot be turned: an
    # encoder is taken when the screen has one, the camera's own otherwise.
    own = camstream.formats(H264_CAMERA)
    assert camstream.plan(own, (1280, 720), 5, ffmpeg=True, turn=True).kind == "encode"
    assert camstream.plan(own, (1280, 720), 5, ffmpeg=False, turn=True).kind == "copy"


PICTURE_CTRLS = (
    "                 brightness 0x00980900 (int)    : min=-64 max=64 step=1 default=0 value=0\n"
    "                  sharpness 0x0098091b (int)    : min=0 max=6 step=1 default=3 value=3\n"
    "       power_line_frequency 0x00980918 (menu)   : min=0 max=2 default=1 value=1\n"
)


def _with_sharpness(tmp_path, ctrls: str, *, set_rc: int = 0, want: int = 5):
    house = House(tmp_path)
    house.streamer.settings = settings(tmp_path, sharpness=want)
    ran: list[list[str]] = []

    def run(argv, **kw):
        ran.append(list(argv))
        if "--list-ctrls" in argv:
            return subprocess.CompletedProcess(argv, 0, ctrls.encode(), b"")
        return subprocess.CompletedProcess(argv, set_rc, b"", b"")

    house.streamer._run = run
    return house, ran


def test_sharpness_is_mapped_onto_the_cameras_own_range(tmp_path) -> None:
    house, ran = _with_sharpness(tmp_path, PICTURE_CTRLS, want=5)
    house.streamer._sharpness()
    assert any(a[-2:] == ["--set-ctrl", "sharpness=3"] for a in ran)
    assert house.streamer._applied == "sharpness=3"
    house, ran = _with_sharpness(tmp_path, PICTURE_CTRLS, want=10)
    house.streamer._sharpness()
    assert any(a[-1] == "sharpness=6" for a in ran)


def test_a_camera_without_sharpness_or_that_refuses_it_keeps_streaming(tmp_path) -> None:
    house, ran = _with_sharpness(tmp_path, "brightness 0x00980900 (int) : min=0 max=255\n")
    house.streamer._sharpness()
    assert not any("--set-ctrl" in a for a in ran)
    assert house.streamer._applied == "sharpness=no_control"
    house, _ = _with_sharpness(tmp_path, PICTURE_CTRLS, set_rc=1)
    house.streamer._sharpness()  # no exception
    assert house.streamer._applied == "sharpness=rejected" and house.streamer._sharpness_said
    # Not asked for: nothing is read or written.
    quiet = House(tmp_path)
    quiet.streamer._sharpness()
    assert quiet.streamer._applied == ""


def test_big_pictures_are_held_to_a_rate_a_small_board_can_encode() -> None:
    raw = {"url": URL, "device": "/dev/video2", "fps": 15, "bitrate_kbps": 6000}
    full_hd = camstream.settings_from({**raw, "resolution": "1920x1080"})
    assert (full_hd.fps, full_hd.kbps) == (15, 6000)
    five_mp = camstream.settings_from({**raw, "resolution": "2592x1944", "sharpness": 7})
    assert five_mp.size == (2592, 1944) and (five_mp.fps, five_mp.kbps) == (3, 3000)
    assert five_mp.sharpness == 7
    assert camstream.settings_from({**raw, "sharpness": 11}).sharpness is None
    assert camstream.settings_from({**raw, "resolution": "3000x2000"}).size == (1280, 720)


def _with_power_line(tmp_path, ctrls: str, *, set_rc: int = 0):
    house = House(tmp_path)
    house.streamer.settings = settings(tmp_path, power_line_hz=60)
    ran: list[list[str]] = []
    real = house._run

    def run(argv, **kw):
        ran.append(list(argv))
        if "--list-ctrls" in argv:
            return subprocess.CompletedProcess(argv, 0, ctrls.encode(), b"")
        if "--set-ctrl" in argv:
            return subprocess.CompletedProcess(argv, set_rc, b"", b"")
        return real(argv, **kw)

    house.streamer._run = run
    return house, ran


def test_the_cameras_mains_frequency_is_set_when_it_has_the_control(tmp_path) -> None:
    house, ran = _with_power_line(
        tmp_path, "power_line_frequency 0x00980918 (menu) : min=0 max=2 default=2 value=1")
    house.streamer._power_line()
    assert any(a[-2:] == ["--set-ctrl", "power_line_frequency=2"] for a in ran)


def test_a_missing_control_or_a_failed_write_never_fails_the_stream(tmp_path) -> None:
    house, ran = _with_power_line(tmp_path, "brightness 0x00980900 (int) : min=0 max=255")
    house.streamer._power_line()
    assert not any("--set-ctrl" in a for a in ran)
    house, _ = _with_power_line(tmp_path, "power_line_frequency (menu)", set_rc=1)
    house.streamer._power_line()  # no exception
    assert house.streamer._power_line_said is True
