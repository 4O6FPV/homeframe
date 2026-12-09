"""Look inside a screen (support.py, #235): the device report says what the
machine has in plain lines, with nothing in it that names the house or holds
a key; it runs once at a time and answers the admin either way; and remote
access is only ever carried to root, whose state file is what gets reported.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from hadash_agent import support
from hadash_agent.support import Support


def put(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def machine(root: Path) -> Path:
    """A mini PC with a USB camera that has a driver and a USB sound card
    that has none."""
    put(root, "sys/class/dmi/id/sys_vendor", "Example Computers\n")
    put(root, "sys/class/dmi/id/product_name", "Mini 5\n")
    put(root, "sys/class/dmi/id/bios_version", "1.07\n")
    put(root, "etc/os-release", 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n')
    put(root, "proc/sys/kernel/osrelease", "6.12.0-amd64\n")
    put(root, "proc/cpuinfo", "processor\t: 0\nmodel name\t: Example N100\n\nprocessor\t: 1\nmodel name\t: Example N100\n")
    put(root, "proc/meminfo", "MemTotal:        8000000 kB\nMemAvailable:    6000000 kB\n")
    put(root, "proc/uptime", "7200.00 100.00\n")
    put(root, "proc/modules", "snd_usb_audio 1 0 - Live 0x0\nuvcvideo 1 0 - Live 0x0\next4 1 0 - Live 0x0\n")
    put(root, "sys/block/nvme0n1/size", str(250_000_000_000 // 512))
    put(root, "sys/block/nvme0n1/device/model", "Example SSD 250\n")
    put(root, "sys/block/loop0/size", "100")
    usb = "sys/bus/usb/devices/"
    for name, value in (("idVendor", "1d6b"), ("idProduct", "0002"), ("busnum", "1"), ("devnum", "1"),
                        ("product", "xHCI Host Controller"), ("speed", "480")):
        put(root, f"{usb}usb1/{name}", value + "\n")
    for name, value in (("idVendor", "046d"), ("idProduct", "0825"), ("busnum", "1"), ("devnum", "3"),
                        ("manufacturer", "Example"), ("product", "Webcam C1"), ("speed", "480"),
                        ("serial", "SERIAL123456")):
        put(root, f"{usb}1-2/{name}", value + "\n")
    put(root, f"{usb}1-2:1.0/bInterfaceClass", "0e\n")
    (root / usb / "1-2:1.0" / "driver").symlink_to("../../../drivers/uvcvideo")
    put(root, f"{usb}1-2:1.2/bInterfaceClass", "01\n")
    put(root, "proc/asound/cards", " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n")
    put(root, "proc/asound/pcm", "00-03: HDMI 0 : HDMI 0 : playback 1\n")
    put(root, "sys/class/video4linux/video0/name", "Webcam C1\n")
    put(root, "sys/class/video4linux/video0/index", "0\n")
    put(root, "sys/class/video4linux/video1/name", "Webcam C1\n")
    put(root, "sys/class/video4linux/video1/index", "1\n")
    put(root, "proc/bus/input/devices", (
        'I: Bus=0003 Vendor=222a Product=0001 Version=0110\nN: Name="ILITEK ILITEK-TP"\n'
        "H: Handlers=mouse0 event3 \nB: PROP=2\nB: EV=1b\n\n"
        'I: Bus=0003 Vendor=046d Product=c31c Version=0110\nN: Name="Example Keyboard"\n'
        "H: Handlers=sysrq kbd leds event4 \nB: PROP=0\n\n"
        'I: Bus=0019 Vendor=0000 Product=0001 Version=0000\nN: Name="Power Button"\n'
        "H: Handlers=kbd event0 \nB: PROP=0\n"))
    put(root, "sys/class/drm/card0/dev", "226:0\n")
    put(root, "sys/class/drm/card0-HDMI-A-1/status", "connected\n")
    put(root, "sys/class/drm/card0-HDMI-A-1/enabled", "enabled\n")
    put(root, "sys/class/drm/card0-HDMI-A-1/modes", "1920x1080\n1280x720\n")
    put(root, "sys/class/drm/card0-DP-1/status", "disconnected\n")
    put(root, "sys/class/net/lo/operstate", "unknown\n")
    put(root, "sys/class/net/enp1s0/operstate", "up\n")
    put(root, "sys/class/net/enp1s0/speed", "1000\n")
    put(root, "sys/class/net/enp1s0/device/vendor", "0x10ec\n")
    put(root, "sys/class/net/wlx0011223344ff/operstate", "down\n")
    put(root, "sys/class/net/wlx0011223344ff/wireless/x", "")
    put(root, "proc/net/route", "Iface\tDestination\tGateway\nenp1s0\t00000000\t0101A8C0\n")
    put(root, "sys/class/rfkill/rfkill0/type", "wlan\n")
    put(root, "sys/class/rfkill/rfkill0/soft", "1\n")
    put(root, "sys/class/rfkill/rfkill0/hard", "0\n")
    # What must never be in a report.
    put(root, "etc/hadash-agent.toml",
        '[server]\nurl = "https://house.example.lan"\ndevice_token = "tok-SECRET-DEVICE"\n'
        'discovery_secret = "disc-SECRET"\n')
    put(root, "etc/NetworkManager/system-connections/OurHouseWifi.nmconnection",
        "[wifi]\nssid=OurHouseWifi\n[wifi-security]\npsk=correct horse battery\n")
    put(root, "etc/hostname", "kitchen-wall\n")
    return root


def sections(root: Path, **kwargs) -> dict[str, str]:
    kwargs.setdefault("run", lambda *_a, **_k: None)
    return {s["id"]: s["text"] for s in support.gather(root, hostname="kitchen-wall", machine="x86_64", **kwargs)}


def test_the_report_has_every_part_in_the_admins_order(tmp_path: Path) -> None:
    made = support.gather(machine(tmp_path), run=lambda *_a, **_k: None, hostname="h", machine="x86_64")
    assert [s["id"] for s in made] == list(support.SECTIONS)
    assert all(isinstance(s["text"], str) and s["text"] for s in made)


def test_this_device_names_the_machine_its_system_and_its_drivers(tmp_path: Path) -> None:
    text = sections(machine(tmp_path))["device"]
    assert "Model: Example Computers Mini 5" in text
    assert "System: Debian GNU/Linux 13 (trixie)" in text
    assert "Kernel: 6.12.0-amd64 (x86_64)" in text
    assert "Processor: Example N100 (2 cores)" in text
    assert "Memory: 7812 MB in all, 5859 MB free to use" in text
    assert "nvme0n1: 250.0 GB, Example SSD 250" in text and "loop0" not in text
    assert "snd_usb_audio uvcvideo" in text and "ext4" not in text


def test_usb_devices_read_like_lsusb_and_say_which_part_has_no_driver(tmp_path: Path) -> None:
    text = sections(machine(tmp_path))["usb"]
    assert "Bus 001 Device 003: ID 046d:0825 Example Webcam C1" in text
    assert "video: uvcvideo" in text
    # Seen, and nothing loaded for its sound half: the line an owner needs.
    assert "audio: no driver loaded" in text
    assert "the computer's own USB port" in text
    assert "SERIAL123456" not in text


def test_sound_lists_the_kernels_cards_and_says_when_the_server_is_missing(tmp_path: Path) -> None:
    text = sections(machine(tmp_path))["sound"]
    assert "HDA Intel PCH" in text and "HDMI 0 : playback 1" in text
    assert "not running, or not set up" in text

    def pactl(argv, env=None):
        if argv[:2] == ["pactl", "info"]:
            return "Server Name: PulseAudio (on PipeWire 1.2)\nDefault Sink: usb-speaker\nUser Name: sam"
        return "1\tusb-speaker\tPipeWire\n2\tusb-speaker.monitor\tPipeWire" if argv[-1] == "sinks" else ""

    text = sections(tmp_path, run=pactl)["sound"]
    assert "Default Sink: usb-speaker" in text and "User Name" not in text
    assert ".monitor" not in text


def test_cameras_touch_and_keyboards_are_told_apart(tmp_path: Path) -> None:
    made = sections(machine(tmp_path))
    assert "/dev/video0: Webcam C1" in made["cameras"]
    assert "/dev/video1: Webcam C1 (a second stream of the same camera)" in made["cameras"]
    assert made["input"].startswith("Touchscreens: 1. Keyboards: 1. Mice: 0.")
    assert "ILITEK ILITEK-TP  [touchscreen; USB; event3]" in made["input"]
    assert "Example Keyboard  [keyboard; USB; event4]" in made["input"]
    assert "Power Button  [buttons; built in; event0]" in made["input"]


def test_a_machine_with_nothing_plugged_in_says_so(tmp_path: Path) -> None:
    made = sections(tmp_path)
    assert made["usb"].startswith("No USB devices found")
    assert made["cameras"].startswith("No camera found")
    assert made["displays"].startswith("No display connectors")


def test_displays_and_network_say_state_and_no_address(tmp_path: Path) -> None:
    made = sections(machine(tmp_path))
    assert "HDMI-A-1: connected, enabled" in made["displays"]
    assert "modes: 1920x1080, 1280x720" in made["displays"]
    assert "DP-1: disconnected" in made["displays"]
    net = made["network"]
    assert "enp1s0: wired, up, 1000 Mb/s" in net
    # A USB adapter's name is its hardware address: left out.
    assert "wlx[mac]: Wi-Fi, down" in net and "0011223344ff" not in net
    assert "Default route: through enp1s0" in net
    assert "Radio off: wlan is blocked by software" in net
    assert "lo:" not in net and "OurHouseWifi" not in net


def test_nothing_secret_leaves_in_any_part(tmp_path: Path) -> None:
    logs = {
        "kernel": "wlan0: associated with aa:bb:cc:dd:ee:ff\nusb 1-2: new high-speed USB device",
        "agent": "report sent to https://house.example.lan/api token=tok-SECRET-DEVICE at 192.168.7.20\n"
                 "joined OurHouseWifi psk=correct horse battery on kitchen-wall",
        "kiosk": "disc-SECRET",
    }
    made = sections(machine(tmp_path), logs=logs)
    whole = "\n".join(made.values())
    for secret in ("tok-SECRET-DEVICE", "disc-SECRET", "house.example.lan", "OurHouseWifi",
                   "correct horse", "aa:bb:cc:dd:ee:ff", "192.168.7.20", "kitchen-wall"):
        assert secret not in whole, secret
    assert "new high-speed USB device" in made["messages"]
    assert "Kernel messages (last 200):" in made["messages"]


def test_messages_fall_back_to_what_this_user_may_read_and_say_what_is_missing(tmp_path: Path) -> None:
    def run(argv, env=None):
        return "line one\nline two" if argv == ["dmesg"] else "-- No entries --"

    text = sections(tmp_path, run=run)["messages"]
    assert "line one\nline two" in text
    assert text.count(support.NEEDS_RESTART) == 2


def test_each_part_and_the_whole_are_bounded(tmp_path: Path) -> None:
    logs = {"kernel": "\n".join("k" * 400 for _ in range(200)),
            "agent": "\n".join("a" * 400 for _ in range(80)),
            "kiosk": "\n".join("b" * 400 for _ in range(80))}
    put(tmp_path, "proc/asound/cards", "x" * 60_000)
    made = sections(tmp_path, logs=logs)
    assert len(made["sound"].encode()) <= support.SECTION_BYTES + 32
    assert len(made["messages"].encode()) <= support.MESSAGES_BYTES + 32
    assert sum(len(text.encode()) for text in made.values()) < support.MAX_REPORT_BYTES


# --- the agent's half ----------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def rig(tmp_path: Path, *, helper: bool = True, units: bool = True):
    clock, posted, changes = Clock(), [], []
    run_dir, root_dir, units_dir = tmp_path / "run", tmp_path / "state", tmp_path / "units"
    for made in (run_dir, root_dir, units_dir):
        made.mkdir()
    helper_path = tmp_path / "hadash-helper"
    if helper:
        helper_path.write_text("#!/bin/sh\n")
    if units:
        for name in ("hadash-ssh.path", "hadash-support-logs.path"):
            (units_dir / name).write_text("[Path]\n")
    one = Support(run_dir, post_report=posted.append, on_change=lambda: changes.append(1),
                  root=tmp_path / "machine", root_dir=root_dir, helper=helper_path, units_dir=units_dir,
                  run=lambda *_a, **_k: None, threaded=False, sleep=clock.sleep, monotonic=clock, clock=clock)
    return one, clock, posted, changes, run_dir, root_dir


def test_a_report_is_posted_with_its_id_and_roots_messages(tmp_path: Path, monkeypatch) -> None:
    one, _clock, posted, _changes, run_dir, root_dir = rig(tmp_path)
    monkeypatch.setattr(support.secrets, "token_hex", lambda _n: "ab" * 16)
    (root_dir / "support-logs.json").write_text(json.dumps({"request": "ab" * 16, "kernel": "usb 1-2: found"}))
    assert one.report({"type": "device_report", "id": "r1"}) is True
    assert posted[0]["id"] == "r1" and posted[0]["ok"] is True
    assert [s["id"] for s in posted[0]["sections"]] == list(support.SECTIONS)
    assert "usb 1-2: found" in posted[0]["sections"][-1]["text"]
    # Read: root is asked to remove its copy.
    assert json.loads((run_dir / "logs-request").read_text()) == {"clear": True}


def test_an_unanswered_question_to_root_is_withdrawn_and_the_report_still_arrives(tmp_path: Path) -> None:
    one, clock, posted, _changes, run_dir, _root_dir = rig(tmp_path)
    before = clock.now
    assert one.report({"id": "r2"}) is True
    assert clock.now - before <= support.LOGS_WAIT_S + 1
    assert not (run_dir / "logs-request").exists()
    assert posted[0]["ok"] is True and support.NEEDS_RESTART in posted[0]["sections"][-1]["text"]


def test_one_report_at_a_time_and_none_without_an_id(tmp_path: Path) -> None:
    one, _clock, posted, *_ = rig(tmp_path)
    assert one.report({}) is False and posted == []
    one._reporting = True
    assert one.report({"id": "r3"}) is False
    assert posted == [{"id": "r3", "ok": False, "result": "busy"}]


def test_a_report_that_breaks_still_answers(tmp_path: Path, monkeypatch) -> None:
    one, _clock, posted, *_ = rig(tmp_path, helper=False)

    def broken(*_a, **_k):
        raise RuntimeError("no")

    monkeypatch.setattr(support, "gather", broken)
    one.report({"id": "r4"})
    assert posted == [{"id": "r4", "ok": False, "result": "failed"}]
    assert one._reporting is False


def test_a_screen_without_the_new_units_nudges_root_once(tmp_path: Path) -> None:
    one, _clock, _posted, _changes, run_dir, _root_dir = rig(tmp_path, units=False)
    one.report({"id": "r5"})
    # No request id: the helper adds its missing units and installs nothing.
    assert json.loads((run_dir / "update-request").read_text()) == {"units": True}
    (run_dir / "update-request").unlink()
    one.report({"id": "r6"})
    assert not (run_dir / "update-request").exists()


GRANT = json.dumps({"v": 1, "action": "on", "key": "ssh-ed25519 " + "A" * 68, "seconds": 3600})
SIGNATURE = "ab" * 64


def test_a_grant_is_carried_to_root_unread_and_never_logged(tmp_path: Path, capsys) -> None:
    one, _clock, _posted, changes, run_dir, _root_dir = rig(tmp_path)
    assert one.ssh({"type": "support_ssh", "action": "on", "grant": GRANT, "signature": SIGNATURE}) is True
    assert json.loads((run_dir / "ssh-request").read_text()) == {"grant": GRANT, "signature": SIGNATURE}
    assert changes and one.remote_access() == {"state": "installing"}
    assert "ssh-ed25519" not in capsys.readouterr().err
    assert one.ssh({"action": "off"}) is True
    assert json.loads((run_dir / "ssh-request").read_text()) == {"off": True}


def test_a_request_that_is_not_a_grant_goes_nowhere(tmp_path: Path) -> None:
    one, _clock, _posted, _changes, run_dir, _root_dir = rig(tmp_path)
    for bad in ({"action": "on"}, {"action": "on", "grant": GRANT, "signature": "zz"},
                {"action": "on", "grant": "x" * 5000, "signature": SIGNATURE}, {"action": "maybe"}):
        assert one.ssh(bad) is False
    assert not (run_dir / "ssh-request").exists()


def test_the_state_reported_is_roots_own(tmp_path: Path) -> None:
    one, clock, _posted, changes, _run_dir, root_dir = rig(tmp_path)
    assert one.report_fields() == {"remote_access": {"state": "off"}}
    one.ssh({"action": "on", "grant": GRANT, "signature": SIGNATURE})
    (root_dir / "ssh-state.json").write_text(json.dumps(
        {"state": "on", "method": "key", "until": 1_800_003_600, "sshd": "ours", "nonce": "n"}))
    os.utime(root_dir / "ssh-state.json", (clock.now, clock.now))
    assert one.remote_access() == {"state": "on", "method": "key", "until": 1_800_003_600}
    one.poll()
    before = len(changes)
    (root_dir / "ssh-state.json").write_text(json.dumps({"state": "off", "reason": "expired"}))
    os.utime(root_dir / "ssh-state.json", (clock.now + 5, clock.now + 5))
    one.poll()
    assert len(changes) == before + 1
    assert one.remote_access() == {"state": "off", "reason": "expired"}


def test_a_request_root_never_answers_fails_and_says_why(tmp_path: Path) -> None:
    one, clock, _posted, _changes, _run_dir, _root_dir = rig(tmp_path, units=False)
    one.ssh({"action": "on", "grant": GRANT, "signature": SIGNATURE})
    clock.now += support.PENDING_S + 1
    assert one.remote_access() == {"state": "failed", "reason": "needs_restart"}
    (tmp_path / "second").mkdir()
    one, clock, *_ = rig(tmp_path / "second")
    one.ssh({"action": "on", "grant": GRANT, "signature": SIGNATURE})
    clock.now += support.PENDING_S + 1
    assert one.remote_access() == {"state": "failed", "reason": "no_answer"}


def test_a_screen_with_no_helper_says_so(tmp_path: Path) -> None:
    one, _clock, _posted, _changes, run_dir, _root_dir = rig(tmp_path, helper=False)
    assert one.ssh({"action": "on", "grant": GRANT, "signature": SIGNATURE}) is False
    assert not (run_dir / "ssh-request").exists()
    assert one.remote_access() == {"state": "failed", "reason": "no_helper"}
