"""Who's looking from the screen's own camera (looking.py): off until the
server turns it on, a small frame compared in memory, one still when something
moved, and backing off. No camera here: the tool is a fake, the frames made up.
"""

from __future__ import annotations

import subprocess
import threading

from hadash_agent import looking
from tests.test_server_client import FakeResponse, client
from tests.test_service import KITCHEN_CONFIG, build

CAMERA = {"id": "usb-Acme_Webcam-video-index0", "name": "Acme Webcam", "bus": "usb",
          "node": "video0"}
JPEG = b"\xff\xd8\xff\xc4\x00\x04\x00\x00\xff\xda" + b"\x00" * 64 + b"\xff\xd9"


def raw(level: int = 120, *, patch: int | None = None) -> bytes:
    """A 160x120 YUYV frame of one brightness, a third of it another (`patch`)."""
    luma = bytearray([level]) * (160 * 120)
    if patch is not None:
        luma[: len(luma) // 3] = bytes([patch]) * (len(luma) // 3)
    frame = bytearray(160 * 120 * 2)
    frame[0::2] = luma
    frame[1::2] = bytes([128]) * (160 * 120)
    return bytes(frame)


class Camera:
    """`v4l2-ctl` as the watch calls it: the next small frame, the next still."""

    def __init__(self) -> None:
        self.frames: list[bytes] = [raw(120)]
        self.still = JPEG
        self.said = b""
        self.calls: list[list[str]] = []
        self.missing = False

    def __call__(self, argv, **_kwargs):
        self.calls.append(list(argv))
        if self.missing:
            raise FileNotFoundError(argv[0])
        assert "--stream-to=-" in argv and "--stream-count=1" in argv
        small = any("pixelformat=YUYV" in a for a in argv)
        out = (self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]) if small \
            else self.still
        return subprocess.CompletedProcess(argv, 0, b"" if self.said else out, self.said)

    @property
    def stills(self) -> int:
        return sum(1 for call in self.calls if any("pixelformat=MJPG" in a for a in call))


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def watch(camera: Camera, *, reply=None, cameras=lambda: CAMERA, lock=None):
    posted: list[bytes] = []
    replies = reply if isinstance(reply, list) else [reply if reply is not None
                                                     else {"ok": True, "seen": False, "wait": 5}]

    def post(image: bytes):
        posted.append(image)
        return replies.pop(0) if len(replies) > 1 else replies[0]

    clock = Clock()
    made = looking.LookingWatch(camera=cameras, post=post, run=camera, clock=clock,
                                camera_lock=lock, threaded=False)
    return made, posted, clock


def on(made: looking.LookingWatch) -> None:
    made.apply_settings({"own_camera": True, "interval": 3})


# --- comparing frames --------------------------------------------------------------


def test_a_person_stepping_in_is_movement_and_the_cameras_exposure_is_not() -> None:
    empty = looking.sample(raw(120))
    assert not looking.moved(None, empty)
    assert not looking.moved(empty, looking.sample(raw(120)))
    # The whole picture a little brighter: the exposure settling, nobody there.
    assert not looking.moved(empty, looking.sample(raw(150)))
    assert looking.moved(empty, looking.sample(raw(120, patch=40)))
    # A frame of another size is a new start, not movement.
    assert not looking.moved(empty, looking.sample(raw(120)[:1000]))


def test_a_dark_room_is_dark_and_a_jpeg_only_camera_goes_by_size() -> None:
    assert looking.dark(looking.sample(raw(10)))
    assert not looking.dark(looking.sample(raw(120)))
    small, large = looking.sample(JPEG), looking.sample(JPEG + b"\x00" * 40)
    assert small == ("jpeg", len(JPEG)) and not looking.dark(small)
    assert looking.moved(small, large) and not looking.moved(small, small)
    assert not looking.moved(looking.sample(raw(120)), small)


# --- off means the camera is never opened ------------------------------------------


def test_off_by_default_and_the_camera_is_not_opened() -> None:
    camera = Camera()
    made, posted, _clock = watch(camera)
    assert not made.on and made.state == "off"
    made.step()
    made.apply_settings(None)  # an older server says nothing
    made.apply_settings({"own_camera": False})
    made.step()
    assert camera.calls == [] and posted == [] and made.report_fields() == {}


def test_switched_off_it_lets_go_at_once_and_says_so() -> None:
    camera = Camera()
    camera.frames = [raw(120)]
    made, _posted, _clock = watch(camera)
    on(made)
    made.step()
    assert made.report_fields() == {"looking": {"state": "watching"}}
    made.apply_settings({"own_camera": False})
    opened = len(camera.calls)
    made.step()
    assert len(camera.calls) == opened
    assert made.report_fields() == {"looking": {"state": "off"}}
    assert made.report_fields() == {}
    made.not_heard()
    assert made.report_fields() == {"looking": {"state": "off"}}


# --- the watch ---------------------------------------------------------------------


def test_nothing_moving_sends_nothing() -> None:
    camera = Camera()
    camera.frames = [raw(120)]
    made, posted, clock = watch(camera)
    on(made)
    for _ in range(5):
        assert made.step() == 3
        clock.t += 3
    assert posted == [] and camera.stills == 0
    # One small frame a round, asked small and raw, never written to a file.
    assert all("--set-fmt-video=width=160,height=120,pixelformat=YUYV" in call
               for call in camera.calls)


def test_movement_sends_one_still_and_backs_off_while_nobody_is_known() -> None:
    camera = Camera()
    camera.frames = [raw(120), raw(120, patch=40), raw(120), raw(120, patch=40),
                     raw(120), raw(120, patch=40)]
    made, posted, clock = watch(camera)
    on(made)
    made.step()
    clock.t += 3
    assert made.step() == 5
    assert len(posted) == 1 and posted[0].startswith(b"\xff\xd8")
    assert any("--set-fmt-video=width=640,height=480,pixelformat=MJPG" in call
               for call in camera.calls)
    clock.t += 5
    assert made.step() == 10
    clock.t += 10
    assert made.step() == 20
    assert len(posted) == 3
    # A quiet minute, and the doubling starts over.
    clock.t += 200
    camera.frames = [raw(120), raw(120, patch=40)]
    made.step()
    clock.t += 3
    assert made.step() == 5


def test_somebody_who_walked_up_and_stands_still_is_looked_at_twice_more() -> None:
    camera = Camera()
    # Walks up (movement), then stands reading the screen: nothing moves.
    camera.frames = [raw(120), raw(120, patch=40)]
    made, posted, clock = watch(camera)
    on(made)
    made.step()
    clock.t += 3
    assert made.step() == 5 and len(posted) == 1      # the still for the movement
    clock.t += 5
    assert made.step() == 5 and len(posted) == 2      # nothing moved: looked at again
    clock.t += 5
    assert made.step() == 5 and len(posted) == 3      # and once more
    for _ in range(3):
        clock.t += 5
        assert made.step() == 3                       # then it is movement's turn again
    assert len(posted) == 3 and camera.stills == 3
    # The two looks did not lengthen the wait for the next movement: one
    # doubling, for the first still.
    camera.frames = [raw(120)]
    clock.t += 3
    assert made.step() == 10 and len(posted) == 4


def test_a_second_look_that_knows_them_ends_the_looking_and_an_old_movement_gets_none() -> None:
    camera = Camera()
    camera.frames = [raw(120), raw(120, patch=40)]
    made, posted, clock = watch(camera, reply=[{"ok": True, "seen": False, "wait": 5},
                                               {"ok": True, "seen": True, "wait": 120}])
    on(made)
    made.step()
    clock.t += 3
    assert made.step() == 5
    clock.t += 5
    assert made.step() == 120 and len(posted) == 2    # recognized at the second look
    clock.t += 120
    assert made.step() == 3 and len(posted) == 2      # no third: they were greeted
    # A movement long ago (the camera was busy since) earns no look without movement.
    camera2 = Camera()
    camera2.frames = [raw(120), raw(120, patch=40)]
    made2, posted2, clock2 = watch(camera2)
    on(made2)
    made2.step()
    clock2.t += 3
    made2.step()
    clock2.t += looking.FOLLOW_WITHIN + 1
    assert made2.step() == 3 and len(posted2) == 1
    # Switched off and on again: nothing is carried over.
    made2.apply_settings({"own_camera": False})
    assert made2._follow_ups == 0


def test_a_recognized_person_is_left_alone_as_long_as_the_server_says() -> None:
    camera = Camera()
    camera.frames = [raw(120), raw(120, patch=40)]
    made, posted, clock = watch(camera, reply={"ok": True, "seen": True, "wait": 120})
    on(made)
    made.step()
    clock.t += 3
    assert made.step() == 120 and len(posted) == 1
    # A wait the server could not mean is capped; no answer is a minute.
    made2, _posted, clock2 = watch(camera, reply=[{"seen": False, "wait": 10 ** 9}])
    camera.frames = [raw(120), raw(120, patch=40)]
    on(made2)
    made2.step()
    clock2.t += 3
    assert made2.step() == looking.MAX_SERVED_WAIT


def test_the_server_not_answering_is_a_minute() -> None:
    camera = Camera()
    camera.frames = [raw(120), raw(120, patch=40)]
    made = looking.LookingWatch(camera=lambda: CAMERA, post=lambda _image: None, run=camera,
                                clock=Clock(), threaded=False)
    on(made)
    made.step()
    assert made.step() == looking.WAIT_NOT_HEARD


def test_in_the_dark_nothing_is_sent() -> None:
    camera = Camera()
    camera.frames = [raw(4), raw(4, patch=20)]
    made, posted, _clock = watch(camera)
    on(made)
    made.step()
    assert made.step() == 9
    assert posted == [] and made.state == "dark"


# --- sharing the camera ------------------------------------------------------------


def test_a_camera_in_use_is_left_alone_for_a_while() -> None:
    camera = Camera()
    camera.said = b"VIDIOC_STREAMON returned -1 (Device or resource busy)"
    made, posted, _clock = watch(camera)
    on(made)
    assert made.step() == looking.WAIT_BUSY
    assert made.state == "busy" and posted == [] and len(camera.calls) == 1


def test_the_admins_camera_test_comes_first() -> None:
    lock = threading.Lock()
    camera = Camera()
    camera.frames = [raw(120)]
    made, _posted, _clock = watch(camera, lock=lock)
    on(made)
    with lock:
        made.step()
    assert camera.calls == []
    made.step()
    assert len(camera.calls) == 1 and not lock.locked()


def test_no_camera_no_tool_and_a_failing_camera_are_said_and_wait_longer() -> None:
    camera = Camera()
    made, _posted, _clock = watch(camera, cameras=lambda: None)
    on(made)
    assert made.step() == looking.WAIT_NO_CAMERA and made.state == "no_camera"
    camera.missing = True
    made, _posted, _clock = watch(camera)
    on(made)
    assert made.step() == looking.WAIT_NO_TOOLS and made.state == "no_tools"

    def broken(argv, **_kwargs):
        return subprocess.CompletedProcess(argv, 1, b"", b"Cannot open device")

    made = looking.LookingWatch(camera=lambda: CAMERA, post=None, run=broken, clock=Clock(),
                                threaded=False)
    on(made)
    assert [made.step() for _ in range(3)] == [10, 20, 40]
    assert made.state == "failed"


def test_a_camera_without_motion_jpeg_sends_nothing() -> None:
    camera = Camera()
    camera.frames = [raw(120), raw(120, patch=40)]
    camera.still = raw(120)
    made, posted, _clock = watch(camera)
    on(made)
    made.step()
    assert made.step() == looking.WAIT_FAILED_MAX
    assert posted == [] and made.state == "failed"


# --- the agent ---------------------------------------------------------------------


def test_the_servers_setting_and_directive_reach_the_watch(tmp_path, sysfs) -> None:
    agent, server, _clock = build(tmp_path, sysfs,
                                  server_config={**KITCHEN_CONFIG,
                                                 "looking": {"own_camera": True, "interval": 4}})
    assert not agent.looking.on
    agent.sync()
    assert agent.looking.on
    # This machine has no camera (conftest): the watch says so, once.
    agent.looking.step()
    server.reply = {"ok": True}
    agent.report()
    assert server.reports[-1]["looking"] == {"state": "no_camera"}
    # A reply without the block (an older server) changes nothing.
    agent.report()
    assert "looking" not in server.reports[-1] and agent.looking.on
    agent.on_directive({"type": "looking", "settings": {"own_camera": False}})
    assert not agent.looking.on and agent.looking.state == "off"
    agent.on_directive({"type": "looking", "settings": {"own_camera": True}})
    agent.stop()
    assert not agent.looking.on


def test_the_still_is_posted_as_a_jpeg_and_the_answer_read() -> None:
    c, seen = client(lambda _r: FakeResponse({"ok": True, "seen": True, "wait": 120}))
    assert c.looking_still(JPEG) == {"ok": True, "seen": True, "wait": 120}
    assert seen[0].full_url == "https://homeframe.lan/api/agent/looking/still"
    assert seen[0].data == JPEG and seen[0].headers["Content-type"] == "image/jpeg"

    def down(_request):
        raise OSError("no route to host")

    c, _seen = client(down)
    assert c.looking_still(JPEG) is None
