"""A camera's picture controls and sizes, read from v4l2-ctl's words (#242)."""

from __future__ import annotations

import subprocess

from hadash_agent import picture

CTRLS = (
    "                     brightness 0x00980900 (int)    : min=-64 max=64 step=1 default=0 value=0\n"
    "                      sharpness 0x0098091b (int)    : min=0 max=6 step=1 default=3 value=3\n"
    "           power_line_frequency 0x00980918 (menu)   : min=0 max=2 default=1 value=1\n"
    "                  focus_auto 0x009a090c (bool)   : default=1 value=1\n"
)
FORMATS = """ioctl: VIDIOC_ENUM_FMT
\tType: Video Capture

\t[0]: 'MJPG' (Motion-JPEG, compressed)
\t\tSize: Discrete 2592x1944
\t\t\tInterval: Discrete 0.067s (15.000 fps)
\t\tSize: Discrete 1920x1080
\t\t\tInterval: Discrete 0.033s (30.000 fps)
\t\tSize: Discrete 640x480
\t\t\tInterval: Discrete 0.033s (30.000 fps)
\t[1]: 'YUYV' (YUYV 4:2:2)
\t\tSize: Discrete 320x240
\t\t\tInterval: Discrete 0.033s (30.000 fps)
"""


def test_controls_are_read_with_their_ranges_and_boolean_controls_left_out() -> None:
    ctrls = picture.parse_ctrls(CTRLS)
    assert ctrls["sharpness"] == {"min": 0, "max": 6, "step": 1, "default": 3, "value": 3}
    assert "power_line_frequency" in ctrls and "focus_auto" not in ctrls


def test_the_admins_steps_map_across_the_cameras_range() -> None:
    ctrl = {"min": 0, "max": 6, "step": 1}
    assert [picture.sharpness_value(n, ctrl) for n in (0, 5, 10)] == [0, 3, 6]
    assert picture.sharpness_value(11, ctrl) is None and picture.sharpness_value(True, ctrl) is None
    assert picture.sharpness_value("4", ctrl) is None
    # A control that moves in steps of 16 lands on a step.
    assert picture.sharpness_value(5, {"min": 0, "max": 255, "step": 16}) == 128


def test_mjpeg_sizes_are_listed_biggest_first() -> None:
    assert picture.mjpeg_sizes(FORMATS) == ["2592x1944", "1920x1080", "640x480"]
    assert picture.mjpeg_sizes("") == []


def test_a_probe_says_what_the_camera_offers_and_nothing_when_it_cannot() -> None:
    def run(argv, *, timeout):
        text = FORMATS if "--list-formats-ext" in argv else CTRLS
        return subprocess.CompletedProcess(argv, 0, text.encode(), b"")

    got = picture.probe("/dev/video0", run)
    assert got["sizes"][0] == "2592x1944"
    assert got["sharpness"] == {"min": 0, "max": 6, "default": 3, "value": 3}

    def broken(argv, *, timeout):
        raise FileNotFoundError("v4l2-ctl")

    assert picture.probe("/dev/video0", broken) == {}
