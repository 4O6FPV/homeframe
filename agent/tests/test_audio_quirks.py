"""Sound devices with a known fault (systemd/hadash-helper `audio-quirks`).

A USB microphone that is listed and sends no data after a start is put right
by its maker's own control command, which only root can send. The helper
holds a small table of such devices; these tests pin what it must never do:
send anything to a device that works, to one that does not speak the
protocol, on a screen with no such device, or over and over.

Nothing here touches a real device: the kernel's files are a made-up tree,
`arecord` and the USB transfer are scripts. What they cannot prove is that a
real XVF3800 comes back recording: that needs the device.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from tests.test_root_helper import REQUEST_ID, SCRIPT, House

AGENT_DIR = Path(__file__).resolve().parents[1]
STREAM = """\
Seeed Studio reSpeaker at usb-0000:00:14.0-3, full speed : USB Audio

Playback:
  Status: Stop
  Interface 2
    Altset 1
    Format: S16_LE
    Channels: 2
    Rates: 16000

Capture:
  Status: Stop
  Interface 3
    Altset 1
    Format: S16_LE
    Channels: 6
    Endpoint: 0x82 (2 IN) (ASYNC)
    Rates: 16000
"""


class Screen(House):
    """A screen with a made-up USB tree. `mic` says how its microphone is:
    `silent` (opens, gives nothing, until the command is sent), `ok`, `busy`
    or `broken` (it will not open for another reason)."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.sys = root / "sys-usb"
        self.asound = root / "asound"
        self.sys.mkdir()
        self.asound.mkdir()
        self.mic = root / "mic"
        self.sent = root / "usb.log"
        self.boot = root / "boot_id"
        self.boot.write_text("boot-one\n")
        bin_dir = root / "bin"
        # arecord: one second of sound when the microphone works.
        self.arecord = self._script(
            bin_dir / "arecord",
            f'echo "$*" >> {root}/arecord.log\n'
            f'case "$(cat {self.mic})" in\n'
            '  ok) head -c 3200 /dev/zero ;;\n'
            '  busy) echo "arecord: main:831: audio open error: Device or resource busy" >&2; exit 1 ;;\n'
            '  broken) echo "arecord: set_params:1352: Channels count non available" >&2; exit 1 ;;\n'
            # exec: killed as one process, as arecord is.
            '  *) exec sleep 30 ;;\n'
            'esac')
        # The USB transfer: the probe answers as an XVF3800 does unless told
        # otherwise; the fix makes the device come back as a new one that works.
        self.usb = self._script(
            bin_dir / "usb-control",
            f'echo "$*" >> {self.sent}\n'
            'case "$2" in\n'
            f'  0xc0) test -e {root}/not-xvf && exit 1; printf 00020007 ;;\n'
            f'  0x40) test -e {root}/deaf && exit 0\n'
            f'        echo 9 > {self.sys}/"$1"/devnum; echo ok > {self.mic} ;;\n'
            'esac')

    def plug(self, port: str = "1-3", vendor: str = "2886", product: str = "001e", card: int = 1,
             *, capture: bool = True, mic: str = "silent") -> None:
        device = self.sys / port
        (device / f"{port}:1.0" / "sound" / f"card{card}").mkdir(parents=True)
        for name, value in (("idVendor", vendor), ("idProduct", product), ("busnum", "1"),
                            ("devnum", "4")):
            (device / name).write_text(value + "\n")
        pcm = self.asound / f"card{card}"
        (pcm / "pcm0p").mkdir(parents=True)
        if capture:
            (pcm / "pcm0c" / "sub0").mkdir(parents=True)
        (pcm / "stream0").write_text(STREAM)
        self.mic.write_text(mic + "\n")

    def go(self, command: str = "audio-quirks", **extra: str):
        return self.helper(command, **{
            "HADASH_HELPER_SYS_USB": str(self.sys), "HADASH_HELPER_ASOUND": str(self.asound),
            "HADASH_HELPER_ARECORD": str(self.arecord), "HADASH_HELPER_USB_CONTROL": str(self.usb),
            "HADASH_HELPER_BOOT_ID": str(self.boot), "HADASH_HELPER_QUIRK_SETTLE_S": "2",
            "HADASH_HELPER_QUIRK_LISTEN_S": "1", **extra,
        })

    def said(self) -> dict:
        return json.loads((self.state / "audio-quirks.json").read_text())

    def outcome(self) -> str:
        return self.said()["devices"][0]["outcome"]

    def transfers(self) -> list[str]:
        return self.sent.read_text().splitlines() if self.sent.exists() else []


@pytest.fixture
def screen(tmp_path: Path) -> Screen:
    return Screen(tmp_path)


def test_a_screen_with_no_such_device_does_nothing_and_writes_nothing(screen: Screen) -> None:
    # Another maker's USB microphone, silent or not, is not ours to push.
    screen.plug(vendor="046d", product="0825")
    done = screen.go()
    assert done.returncode == 0, done.stderr
    assert not screen.state.exists() or not (screen.state / "audio-quirks.json").exists()
    assert screen.transfers() == [] and not (screen.root / "arecord.log").exists()


def test_a_silent_microphone_is_restarted_once_and_then_records(screen: Screen) -> None:
    screen.plug()
    done = screen.go()
    assert done.returncode == 0, done.stderr
    # Asked which chip it is (VERSION), then told to restart (REBOOT):
    # the transfers Seeed's own tool makes, to the device on that port.
    assert screen.transfers() == ["1-3 0xc0 0 128 48 - 4", "1-3 0x40 0 7 48 01 1"]
    said = screen.said()
    assert said["devices"] == [{"quirk": "xvf3800-no-capture", "usb": "2886:001e", "port": "1-3",
                                "outcome": "fixed"}]
    assert said["boot"] == "boot-one" and len(said["sends"]["1-3"]) == 1
    # The read is direct, in the device's own format.
    assert "-D hw:1,0 -f S16_LE -c 6 -r 16000" in (screen.root / "arecord.log").read_text()
    # Root's file, for the agent to read.
    assert ((screen.state / "audio-quirks.json").stat().st_mode & 0o777) == 0o644


def test_a_microphone_that_works_is_never_restarted(screen: Screen) -> None:
    screen.plug(mic="ok")
    screen.go()
    assert screen.outcome() == "ok" and screen.transfers() == []
    # At every start, and every time the agent asks.
    (screen.run / "audio-quirks-request").write_text(json.dumps({"request": REQUEST_ID}))
    screen.go()
    assert screen.outcome() == "ok" and screen.transfers() == []
    assert screen.said()["request"] == REQUEST_ID
    assert not (screen.run / "audio-quirks-request").exists()


def test_a_device_without_a_microphone_is_left_alone(screen: Screen) -> None:
    screen.plug(capture=False)
    screen.go()
    assert screen.transfers() == [] and not (screen.state / "audio-quirks.json").exists()


def test_a_device_that_does_not_answer_as_the_chip_gets_no_command(screen: Screen) -> None:
    """The row names a maker; the probe says whether this is the chip."""
    screen.plug(product="0018")
    (screen.root / "not-xvf").write_text("")
    screen.go()
    assert screen.outcome() == "not_this_device"
    assert screen.transfers() == ["1-3 0xc0 0 128 48 - 4"]


def test_a_microphone_that_will_not_open_for_another_reason_is_not_taken_for_silent(
        screen: Screen) -> None:
    screen.plug(mic="broken")
    screen.go()
    assert screen.outcome() == "cannot_check" and screen.transfers() == []


def test_it_never_loops(screen: Screen) -> None:
    """The command did nothing: it is not sent again and again."""
    screen.plug()
    (screen.root / "deaf").write_text("")
    screen.go()
    assert screen.outcome() == "did_not_return"
    assert len([line for line in screen.transfers() if " 0x40 " in line]) == 1
    for _ in range(3):
        (screen.run / "audio-quirks-request").write_text(json.dumps({"request": REQUEST_ID}))
        screen.go()
        assert screen.outcome() == "tried_already"
    assert len([line for line in screen.transfers() if " 0x40 " in line]) == 1
    # Old sends in this start of the computer count, however long ago.
    kept = screen.said()
    kept["sends"]["1-3"] = [1.0, 2.0, 3.0]
    (screen.state / "audio-quirks.json").write_text(json.dumps(kept))
    screen.go()
    assert screen.outcome() == "tried_already"
    # After the next start of the computer the count starts again.
    screen.boot.write_text("boot-two\n")
    (screen.root / "deaf").unlink()
    screen.go()
    assert screen.outcome() == "fixed"


def test_a_microphone_the_sound_server_holds_is_judged_by_the_kernels_count(screen: Screen) -> None:
    """The voice satellite has it open: a direct read says busy. The stream's
    own position says whether sound arrives."""
    screen.plug(mic="busy")
    status = screen.asound / "card1" / "pcm0c" / "sub0" / "status"
    status.write_text("closed\n")
    screen.go()
    assert screen.outcome() == "busy" and screen.transfers() == []
    # Running, and the position stands still: no data. That is the fault.
    status.write_text("state: RUNNING\nowner_pid   : 812\nhw_ptr      : 4096\nappl_ptr    : 4096\n")
    screen.go()
    assert screen.outcome() == "fixed"


def test_a_request_is_only_a_nudge(screen: Screen) -> None:
    """The agent's user (and the browser) can write the request: nothing in
    it chooses a device or a command, and one without an id is ignored."""
    screen.plug(mic="ok")
    (screen.run / "audio-quirks-request").write_text(json.dumps(
        {"request": "../../etc", "device": "1-1", "command": "07", "force": True}))
    done = screen.go()
    assert done.returncode == 0 and not (screen.state / "audio-quirks.json").exists()
    target = screen.root / "elsewhere"
    target.write_text(json.dumps({"request": REQUEST_ID}))
    (screen.run / "audio-quirks-request").symlink_to(target)
    screen.go()
    # A symlink is not followed: this is a run with no request.
    assert screen.said()["request"] is None and target.exists()


def test_without_the_tool_nothing_is_sent_and_it_is_fetched_only_when_asked(screen: Screen) -> None:
    screen.plug()
    missing = str(screen.root / "bin" / "no-arecord")
    screen.go(HADASH_HELPER_ARECORD=missing)
    assert screen.outcome() == "cannot_check" and screen.transfers() == []
    assert not (screen.root / "apt.log").exists()
    (screen.run / "audio-quirks-request").write_text(json.dumps({"request": REQUEST_ID}))
    screen.go(HADASH_HELPER_ARECORD=missing)
    assert "install -y --no-install-recommends alsa-utils" in (screen.root / "apt.log").read_text()
    assert screen.outcome() == "cannot_check" and screen.transfers() == []


def test_the_usb_transfer_is_the_kernels_own_structure() -> None:
    """USBDEVFS_CONTROL as the kernel defines it for a 64-bit system: the
    number, and the 24 bytes it names."""
    assert struct.calcsize("BBHHHIP") == struct.calcsize("BBHHHI4xP")
    if struct.calcsize("P") == 8:
        size = struct.calcsize("BBHHHIP")
        assert (0xC0000000 | (size << 16) | (ord("U") << 8)) == 0xC0185500


def test_the_table_is_data_and_names_the_fault() -> None:
    names: dict = {"__name__": "hadash_helper", "__file__": str(SCRIPT)}
    exec(compile(SCRIPT.read_text(), str(SCRIPT), "exec"), names)  # noqa: S102 - our own file
    quirks = names["_AUDIO_QUIRKS"]
    row = next(q for q in quirks if q["id"] == "xvf3800-no-capture")
    assert row["vendor"] == 0x2886 and row["fault"] == "capture_silent"
    # VERSION read and REBOOT write, as Seeed's xvf_host.py sends them.
    assert row["probe"] == {"type": 0xC0, "request": 0, "value": 0x80, "index": 48, "length": 4,
                            "status": 0}
    assert row["fix"] == {"type": 0x40, "request": 0, "value": 7, "index": 48, "data": b"\x01"}
    for quirk in quirks:
        assert set(quirk) == {"id", "vendor", "product", "fault", "probe", "fix"}
        assert quirk["probe"]["type"] & 0x80 and not quirk["fix"]["type"] & 0x80


def test_the_check_runs_before_the_sound_server_and_when_the_agent_asks() -> None:
    unit = (AGENT_DIR / "systemd" / "hadash-audio-quirks.service").read_text()
    assert "Before=hadash-audio.service" in unit and "Type=oneshot" in unit
    assert "ExecStart=/usr/lib/hadash-agent/hadash-helper audio-quirks" in unit
    assert "WantedBy=multi-user.target" in unit and "__" not in unit
    path = (AGENT_DIR / "systemd" / "hadash-audio-quirks.path").read_text()
    assert "PathExists=/run/hadash/audio-quirks-request" in path and "__" not in path
    install = (AGENT_DIR / "install.sh").read_text()
    assert "hadash-audio-quirks.path hadash-audio-quirks.service; do" in install
    assert "systemctl enable hadash-audio-quirks.service" in install
