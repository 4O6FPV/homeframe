"""`hadash-doctor` (doctor.py, #189): one report for a blank screen, made to be
pasted into a public issue, so nothing in it may name a person, a network or a
key. The Pi is a scratch root and the commands are answered here."""

from __future__ import annotations

import json
from pathlib import Path

from hadash_agent import doctor

TOKEN = "dT0k3n-very-secret-value-0123456789"
SECRET = "disc0very-secret-abcdef"
# Made up, and put together here so no scanner takes it for a real key.
PANEL_KEY = "made-up-" + "panel-key"
PANEL_URL = "http://wall-server.example:8080/panel?" + "token" + "=" + PANEL_KEY
SSID = "The Burrow 5G"
HOST = "attic-pi"

KIOSK_JOURNAL = (
    "[   21.100000] labwc[812]: [backend/session/session.c:340] Failed to open device: "
    "'/dev/input/event0': Resource temporarily unavailable\n"
    "[   21.200000] labwc[812]: [types/output/swapchain.c:109] Swapchain for output 'DSI-1' "
    "failed test\n"
    "[   21.300000] labwc[812]: [backend/drm/drm.c:1392] connector DSI-1: Failed to disable "
    "CRTC 92\n"
    f"[   22.000000] chromium[840]: opening {PANEL_URL}\n"
)
AGENT_JOURNAL = (
    f"[   30.000000] python[900]: INFO hadash_agent.setup wifi_joined ssid='{SSID}' "
    f"host='{HOST}'\n"
    "[   31.000000] python[900]: INFO hadash_agent.server reaching "
    "url='http://192.168.7.20:8080' mac=dc:a6:32:01:02:03\n"
    "[   32.000000] python[900]: INFO hadash_agent.kiosk devtools http://127.0.0.1:9222/json/list\n"
)
WLR_RANDR = 'DSI-1 "(null) (null) (DSI-1)"\n  Enabled: yes\n  Transform: normal\n'
SEATD_JOURNAL = "[    9.000000] seatd[410]: 00:00:00.000 [INFO] [seatd/seatd.c:194] seatd started\n"


def put(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def pi(root: Path, *, desktop: bool = True) -> None:
    put(root, "etc/os-release",
        'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nVERSION_CODENAME=trixie\n')
    put(root, "proc/device-tree/model", "Raspberry Pi 4 Model B Rev 1.5\x00")
    put(root, "proc/meminfo", "MemTotal:        3884096 kB\n")
    put(root, "etc/hostname", HOST + "\n")
    put(root, "etc/passwd",
        "root:x:0:0:root:/root:/bin/bash\n"
        "hadash:x:999:990::/var/lib/hadash-kiosk:/usr/sbin/nologin\n"
        "morgan:x:1000:1000:,,,:/home/morgan:/bin/bash\n")
    put(root, "etc/hadash-agent.toml",
        f'[server]\nurl = "http://wall-server.example:8080"\ndevice_token = "{TOKEN}"\n'
        f'discovery_secret = "{SECRET}"\npair = true\n')
    put(root, "var/lib/hadash-agent/paired.json",
        json.dumps({"device_token": TOKEN + "-paired", "server_url": "http://192.168.7.20:8080"}))
    put(root, "etc/hadash-kiosk.env", f"HADASH_PANEL_URL={PANEL_URL}\nHADASH_KIOSK_FLAGS=--foo\n")
    put(root, f"etc/NetworkManager/system-connections/{SSID}.nmconnection",
        f"[connection]\nid={SSID}\n[wifi]\nssid={SSID}\n[wifi-security]\npsk=hunter2hunter2\n")
    put(root, "boot/firmware/config.txt",
        "# For more options see the documentation\ndtparam=audio=on\n\n"
        "#dtoverlay=vc4-fkms-v3d\ndtoverlay=vc4-kms-v3d\ndisplay_auto_detect=1\n")
    put(root, "sys/class/tty/tty0/active", "tty7\n")
    # A ribbon (DSI) panel, and nothing on either HDMI port.
    for name, status, enabled in (("DSI-1", "connected", "enabled"),
                                  ("HDMI-A-1", "disconnected", "disabled"),
                                  ("HDMI-A-2", "disconnected", "disabled")):
        put(root, f"sys/class/drm/card1-{name}/status", status + "\n")
        put(root, f"sys/class/drm/card1-{name}/enabled", enabled + "\n")
    put(root, "etc/systemd/system/hadash-kiosk.service", "[Service]\nUser=hadash\n")
    put(root, "etc/systemd/system/hadash-kiosk.service.d/20-hadash-kiosk-labwc.conf",
        "[Service]\n")
    put(root, "run/user/999/wayland-0", "")
    put(root, "proc/812/comm", "labwc\n")
    put(root, "proc/812/status", "Name:\tlabwc\nUid:\t999\t999\t999\t999\n")
    if desktop:
        put(root, "run/systemd/sessions/2",
            "UID=1000\nUSER=morgan\nSTATE=active\nSEAT=seat0\nTYPE=wayland\nCLASS=user\n"
            "VTNR=7\nSERVICE=lightdm-autologin\n")


class Runner:
    """Answers the listing commands the doctor runs, and keeps what it ran."""

    def __init__(self, *, desktop: bool = True, kiosk_journal: str = KIOSK_JOURNAL,
                 randr: str = WLR_RANDR, seatd: str = "active") -> None:
        self.desktop = desktop
        self.seatd = seatd
        self.kiosk_journal = kiosk_journal
        self.randr = randr
        self.calls: list[list[str]] = []

    def __call__(self, argv, env=None) -> str:
        self.calls.append(list(argv))
        if argv[:2] == ["systemctl", "get-default"]:
            return "graphical.target" if self.desktop else "multi-user.target"
        if argv[:2] == ["systemctl", "is-enabled"]:
            unit = argv[2]
            if unit == "lightdm.service":
                return "enabled" if self.desktop else "disabled"
            if unit.startswith(("seatd", "getty", "hadash")):
                return "enabled"
            return f"Failed to get unit file state for {unit}: No such file or directory"
        if argv[:2] == ["systemctl", "is-active"]:
            unit = argv[2]
            if unit == "lightdm.service":
                return "active" if self.desktop else "inactive"
            if unit == "seatd.service":
                return self.seatd
            return "active" if unit.startswith(("getty", "hadash")) else "inactive"
        if argv[0] == "journalctl":
            if "seatd.service" in argv:
                return SEATD_JOURNAL if self.seatd == "active" else ""
            return self.kiosk_journal if "hadash-kiosk.service" in argv else AGENT_JOURNAL
        if argv[0] == "ddcutil":
            if "--version" in argv:
                return "ddcutil 2.1.4\n"
            if "detect" in argv:
                return "Display 1\n   I2C bus:  /dev/i2c-4\n   Monitor:          ACM:Kitchen 24:\n"
            if "capabilities" in argv:
                return "   Feature: D6 (Power mode)\n      Values: 01 04 05\n"
            if "D6" in argv:
                return "VCP D6 SNC x01\n"
            return "VCP 10 C 60 100\n"
        if argv[0] == "wlr-randr":
            assert env and env["WAYLAND_DISPLAY"] == "wayland-0"
            assert env["XDG_RUNTIME_DIR"].endswith("run/user/999")
            return self.randr
        return ""


def report(root: Path, run=None, *, is_root: bool = True) -> str:
    return doctor.report(root, run or Runner(), hostname=HOST, is_root=is_root)


def test_the_report_has_what_a_bug_report_needs(tmp_path: Path) -> None:
    pi(tmp_path)
    text = report(tmp_path)
    for wanted in (
        "os: Debian GNU/Linux 13 (trixie)",
        "model: Raspberry Pi 4 Model B Rev 1.5",
        "default target: graphical.target",
        "lightdm.service: enabled, active",
        "seatd.service: enabled, active",
        "getty@tty1.service: enabled, active",
        "active console: tty7",
        "type=wayland class=user state=active vt=7 service=lightdm-autologin",
        "DSI-1: connected, enabled",
        "HDMI-A-1: disconnected, disabled",
        "HDMI-A-2: disconnected, disabled",
        "display_auto_detect=1",
        "seatd started",
        "kiosk compositor: labwc",
        "running: labwc (pid 812, uid 999)",
        "  Enabled: yes",
        "Swapchain for output 'DSI-1' failed test",
        "devtools http://127.0.0.1:9222/json/list",
    ):
        assert wanted in text, wanted
    # Comments and blank lines of config.txt are left out.
    assert "For more options" not in text and "vc4-fkms-v3d" not in text
    # Units that are not installed are not listed.
    assert "sddm" not in text and "greetd" not in text


def test_nothing_in_it_names_a_person_a_network_or_a_key(tmp_path: Path) -> None:
    pi(tmp_path)
    text = report(tmp_path)
    for private in (TOKEN, SECRET, PANEL_KEY, "wall-server.example", SSID, "Burrow",
                    HOST, "morgan", "192.168.7.20", "dc:a6:32:01:02:03", "hunter2"):
        assert private not in text, private
    assert "kiosk page: the screen's page (address left out)" in text
    assert "user=[user]" in text


def test_redaction_on_its_own() -> None:
    known = {"sam": "[user]", "tok-123456": "[secret]"}
    assert doctor.redact("session of sam on seat0; samba stays", known) == (
        "session of [user] on seat0; samba stays"
    )
    assert doctor.redact('device_token = "abc" tok-123456', known) == (
        "device_token = [redacted] [secret]"
    )
    assert doctor.redact("GET https://home.example/p/abc?token=1 ok") == "GET [address] ok"
    local = "ws://127.0.0.1:9222/devtools stays"
    assert doctor.redact(local) == local
    assert doctor.redact("lease 10.0.0.7 from aa:bb:cc:dd:ee:ff") == "lease [ip] from [mac]"
    assert doctor.redact("psk=hunter2 password: 'x y'") == "psk=[redacted] password: [redacted]"


def test_it_says_what_stands_out(tmp_path: Path) -> None:
    """The Pi in #189: the desktop running, seatd not, the compositor refused
    the display and the touchscreen."""
    pi(tmp_path)
    run = Runner(seatd="inactive", randr="failed to connect to display")
    text = report(tmp_path, run)
    assert "seatd.service: enabled, inactive" in text
    assert "failed to connect to display" in text
    stands_out = text.split("== What stands out ==", 1)[1]
    assert "A desktop starts on this Pi (lightdm)" in stands_out
    assert "seatd is inactive (enabled)" in stands_out
    assert "sudo systemctl enable --now seatd" in stands_out
    assert "could not open the touch and input devices" in stands_out
    assert "could not draw on DSI-1" in stands_out


def test_a_ribbon_display_is_not_called_a_fault(tmp_path: Path) -> None:
    """DSI-1 connected is a Pi with a ribbon panel. Nothing tells its owner to
    edit config.txt."""
    pi(tmp_path)
    stands_out = report(tmp_path).split("== What stands out ==", 1)[1]
    for wrong in ("ribbon", "config.txt", "dtoverlay", "not attached"):
        assert wrong not in stands_out, wrong


def test_seatd_alone_stands_out_without_a_desktop(tmp_path: Path) -> None:
    pi(tmp_path, desktop=False)
    run = Runner(desktop=False, seatd="inactive", kiosk_journal="")
    stands_out = report(tmp_path, run).split("== What stands out ==", 1)[1]
    assert "A desktop starts" not in stands_out
    assert stands_out.count("\n- ") == 1 and "seatd is inactive" in stands_out


def test_a_healthy_pi_has_nothing_obvious(tmp_path: Path) -> None:
    pi(tmp_path, desktop=False)
    run = Runner(desktop=False, kiosk_journal="[   20.000000] labwc[812]: started\n")
    assert report(tmp_path, run).split("== What stands out ==", 1)[1].strip() == "nothing obvious"


def test_it_reads_and_lists_and_changes_nothing(tmp_path: Path) -> None:
    pi(tmp_path)
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    run = Runner()
    report(tmp_path, run, is_root=False)
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before
    for argv in run.calls:
        assert argv[0] in ("systemctl", "journalctl", "wlr-randr", "ddcutil")
        if argv[0] == "systemctl":
            # `show` lists a unit's properties (how the kiosk last ended).
            assert argv[1] in ("get-default", "is-enabled", "is-active", "show")


def test_without_sudo_it_says_what_will_be_missing(tmp_path: Path) -> None:
    pi(tmp_path)
    text = report(tmp_path, lambda argv, env=None: "", is_root=False)
    assert "Not run with sudo" in text
    assert "default target: unknown" in text


def test_the_blanker_gives_back_labels_and_takes_the_longer_value_whole() -> None:
    blank = doctor.blanker({"tok-123456": "[secret]", "tok-1234567890": "[key]", "den": "[hostname]"})
    assert blank("tok-1234567890 then tok-123456") == "[key] then [secret]"
    assert blank("den and garden and den-2") == "[hostname] and garden and den-2"
    assert doctor.redact("at den", blank) == "at [hostname]"
    assert doctor.blanker({})("nothing known") == "nothing known"
    assert doctor.blanker({"": "[secret]"})("an empty value blanks nothing") == (
        "an empty value blanks nothing"
    )


def test_the_backlight_its_readings_and_the_agents_errors(tmp_path: Path) -> None:
    """#189: a display whose brightness writes time out. The report shows the
    device, what it reads, the agent's lines about it, and says what it means."""
    pi(tmp_path, desktop=False)
    for name, value in (("max_brightness", "255"), ("brightness", "255"),
                        ("actual_brightness", "0"), ("bl_power", "0")):
        put(tmp_path, f"sys/class/backlight/10-0045/{name}", value + "\n")

    class WithErrors(Runner):
        def __call__(self, argv, env=None) -> str:
            out = super().__call__(argv, env)
            if argv[0] == "journalctl" and "hadash-agent.service" in argv:
                return out + (
                    "[   95.000000] python[900]: ERROR hadash_agent.backlight "
                    "backlight_write_failed error='[Errno 110] Connection timed out' "
                    "path='/sys/class/backlight/10-0045/brightness' took=38.2\n"
                )
            return out

    text = report(tmp_path, WithErrors(desktop=False))
    assert "== Backlight (the display's own brightness and power) ==" in text
    assert "10-0045: max_brightness=255 brightness=255 actual_brightness=0 bl_power=0" in text
    assert "backlight_write_failed error='[Errno 110] Connection timed out'" in text
    assert "reads off or at 0" in text
    assert "The agent could not set the display's brightness (the writes timed out" in text


def test_a_screen_with_no_backlight_device_says_so(tmp_path: Path) -> None:
    pi(tmp_path, desktop=False)
    text = report(tmp_path, Runner(desktop=False))
    assert "no backlight device" in text
    assert "the agent has logged no backlight error in this boot" in text
    assert "could not set the display's brightness" not in text


def test_a_backlight_file_that_does_not_answer_does_not_hang_the_report(
    tmp_path: Path, monkeypatch
) -> None:
    import threading

    put(tmp_path, "sys/class/backlight/10-0045/max_brightness", "255\n")
    put(tmp_path, "sys/class/backlight/10-0045/actual_brightness", "0\n")
    release = threading.Event()
    real = Path.read_text

    def read_text(self, *args, **kwargs):
        if self.name == "actual_brightness":
            release.wait(10)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    try:
        readings = doctor.backlight_readings(tmp_path, seconds=0.05)
    finally:
        release.set()
    assert readings == [("10-0045", {
        "max_brightness": "255", "brightness": "", "actual_brightness": None, "bl_power": "",
    })]
    found = doctor.findings(
        tmp_path, target="multi-user.target", states={}, kiosk_journal=[], backlight=readings
    )
    assert any("did not answer when read" in line for line in found)


def test_a_text_console_in_front_of_a_running_kiosk_stands_out(tmp_path: Path) -> None:
    """#189: the board is drawn (a screenshot over DevTools shows it) and the
    glass shows a text login. The console's mode says which has the screen."""
    pi(tmp_path, desktop=False)
    put(tmp_path, "sys/class/tty/tty0/active", "tty1\n")
    text = doctor.report(tmp_path, Runner(desktop=False), hostname=HOST, is_root=True,
                         vt_mode=lambda: "text")
    assert "console mode: text" in text
    assert "The console in front (tty1) is in text mode while Homeframe's kiosk is running" in text
    fine = doctor.report(tmp_path, Runner(desktop=False), hostname=HOST, is_root=True,
                         vt_mode=lambda: "graphics")
    assert "console mode: graphics" in fine and "is in text mode" not in fine
    # A scratch root (and a Pi where it cannot be asked) says nothing.
    assert "console mode: unknown" in report(tmp_path, Runner(desktop=False))


def test_a_kiosk_that_keeps_crashing_stands_out_with_its_signal(tmp_path: Path) -> None:
    """#189: labwc killed by SIGSEGV within a second of every start."""
    pi(tmp_path, desktop=False)

    class Crashing(Runner):
        def __call__(self, argv, env=None) -> str:
            if argv[:2] == ["systemctl", "show"]:
                self.calls.append(list(argv))
                if "NRestarts" in argv:
                    return "39"
                return "Result=signal\nExecMainStatus=11"
            return super().__call__(argv, env)

    text = report(tmp_path, Crashing(desktop=False))
    assert "kiosk started again by systemd this boot: 39 time(s); it last ended: killed by SIGSEGV" in text
    assert "Homeframe's kiosk keeps crashing as it starts (killed by SIGSEGV; started again 39 times" in text
    # A Pi where systemd says nothing about it stays quiet.
    assert "keeps crashing" not in report(tmp_path, Runner(desktop=False))


def test_a_kiosk_put_under_cage_by_the_agent_is_said_with_the_way_back(tmp_path: Path) -> None:
    pi(tmp_path, desktop=False)
    put(tmp_path, "var/lib/hadash-agent/display/compositor-fallback",
        json.dumps({"compositor": "cage", "why": "labwc was killed by SIGSEGV at every start"}))
    text = report(tmp_path, Runner(desktop=False))
    assert "fallback: the kiosk is started under cage (labwc was killed by SIGSEGV" in text
    assert "sudo rm /var/lib/hadash-agent/display/compositor-fallback" in text


def test_a_touchscreen_kept_from_the_kiosk_is_said_with_why(tmp_path: Path) -> None:
    """#189: the kiosk's guard keeps a touchscreen that sends touches nobody
    made from the window system; the report says which and why."""
    pi(tmp_path, desktop=False)
    assert "touch guard" not in report(tmp_path, Runner(desktop=False)), "no guard installed"
    put(tmp_path, "etc/systemd/system/hadash-kiosk.service.d/25-hadash-kiosk-guard.conf", "[Service]\n")
    assert "touch guard: no touchscreen is kept from the kiosk" in report(tmp_path, Runner(desktop=False))
    put(tmp_path, "run/hadash-kiosk-guard/state.json", json.dumps(
        {"reasons": ["stream"], "blocked": [{"name": "a touch panel", "why": "stream"}]}))
    text = report(tmp_path, Runner(desktop=False))
    assert "touch guard: the touchscreen 'a touch panel' is kept from the kiosk " \
        "(it sent touches with nobody there)" in text


def test_the_report_counts_what_each_touchscreen_sends_by_itself(tmp_path: Path) -> None:
    """#189: `libinput debug-events` shows nothing for a touchscreen the guard
    hides. The report reads the event device itself (bytes and touch-downs,
    hands off) and says whether the guard's rule is in place and for whom."""
    import struct

    pi(tmp_path, desktop=False)
    text = report(tmp_path, Runner(desktop=False))
    assert "no touchscreen found" in text
    assert "hide rule: not present" in text
    put(tmp_path, "proc/bus/input/devices",
        'N: Name="a touch panel"\nH: Handlers=mouse0 event5\nB: PROP=2\nB: EV=b\n'
        "B: KEY=400 0 0 0 0 0\nB: ABS=260800000000003\n\n"
        'N: Name="A USB Keyboard"\nH: Handlers=sysrq kbd event3\nB: PROP=0\nB: EV=120013\n')
    down = [(3, 0x39, 7), (3, 0x35, 400), (3, 0x36, 240), (1, 0x14A, 1), (0, 0, 0)]
    lift = [(3, 0x39, -1), (1, 0x14A, 0), (0, 0, 0)]
    events = b"".join(struct.pack("llHHi", 0, 0, *event) for event in (down + lift) * 3)
    node = tmp_path / "dev/input/event5"
    node.parent.mkdir(parents=True)
    node.write_bytes(events)
    put(tmp_path, "run/udev/rules.d/90-hadash-touch-guard.rules",
        'ENV{ID_INPUT_TOUCHSCREEN}=="1", ATTRS{name}=="a touch panel", ENV{LIBINPUT_IGNORE_DEVICE}="1"\n')
    text = doctor.report(tmp_path, Runner(desktop=False), hostname=HOST, is_root=True,
                         raw_seconds=0.2)
    assert "== Touchscreens, read directly for 0.2 s (keep your hands off the screen) ==" in text
    assert f"raw touch: 'a touch panel' (event5) sent {len(events)} bytes in 0.2 s" in text
    assert "(3 touch-downs)" in text
    touch = text.split("== Touchscreens", 1)[1].split("\n== ", 1)[0]
    assert "Keyboard" not in touch, "only touchscreens are read"
    assert "hide rule: present" in text and "hides 'a touch panel' from the kiosk" in text
    # A device that is listed and cannot be opened is said, not skipped.
    node.unlink()
    gone = doctor.report(tmp_path, Runner(desktop=False), hostname=HOST, is_root=True,
                         raw_seconds=0.2)
    assert "raw touch: 'a touch panel' (event5) could not be read" in gone


def test_the_ddc_section_for_a_monitor_on_hdmi(tmp_path: Path) -> None:
    """#246: what DDC needs, what ddcutil sees, what the agent last said."""
    pi(tmp_path, desktop=False)
    put(tmp_path, "dev/i2c-4", "")
    put(tmp_path, "sys/module/i2c_dev/version", "1\n")
    put(tmp_path, "etc/group", "i2c:x:105:morgan\n")

    class WithDdc(Runner):
        def __call__(self, argv, env=None) -> str:
            out = super().__call__(argv, env)
            if argv[0] == "journalctl" and "hadash-agent.service" in argv:
                return out + (
                    "[   40.000000] python[900]: INFO hadash_agent.ddc ddc_monitor bus=4 "
                    "reads=60 maximum=100 ceiling=60\n"
                )
            return out

    text = report(tmp_path, WithDdc(desktop=False))
    assert "== DDC (a monitor's brightness over its cable) ==" in text
    assert "ddcutil installed: yes (ddcutil 2.1.4)" in text
    assert "i2c-dev module loaded: yes" in text
    assert "the agent's account is in it: no" in text
    assert "brightness reading: VCP 10 C 60 100" in text
    assert "ddc_monitor bus=4 reads=60" in text
    # Each monitor by itself, and what its power over the cable would be.
    assert "monitor on bus 4 (ACM Kitchen 24):" in text
    assert "  power mode (D6): VCP D6 SNC x01" in text
    assert "  power modes it lists: 01 04 05; standby over the cable would write 04" in text
    assert "not in the i2c group" in text


def test_the_camera_section_lists_controls_and_sizes(tmp_path: Path) -> None:
    """#242: what a camera offers for its picture, and what the stream said."""
    pi(tmp_path, desktop=False)
    put(tmp_path, "sys/class/video4linux/video0/index", "0\n")
    put(tmp_path, "sys/class/video4linux/video0/name", "5MP USB Camera\n")

    class WithCamera(Runner):
        def __call__(self, argv, env=None) -> str:
            if argv[0] == "v4l2-ctl":
                if "--list-ctrls" in argv:
                    return ("sharpness 0x0098091b (int) : min=0 max=6 step=1 default=3 value=3\n")
                return ("\t[0]: 'MJPG' (Motion-JPEG)\n\t\tSize: Discrete 2592x1944\n"
                        "\t\t\tInterval: Discrete 0.067s (15.000 fps)\n")
            if argv[0] == "journalctl" and "hadash-camera.service" in argv:
                return "[ 50.0] python[9]: INFO hadash_agent.camstream house_camera_sharpness result=set\n"
            return super().__call__(argv, env)

    text = report(tmp_path, WithCamera(desktop=False))
    assert "== Cameras (picture controls) ==" in text
    assert "Motion-JPEG sizes: 2592x1944" in text
    assert "sharpness: min=0 max=6 default=3 value=3" in text
    assert "power_line_frequency: not offered" in text
    assert "house_camera_sharpness result=set" in text


def test_the_ddc_section_for_a_display_with_a_backlight(tmp_path: Path) -> None:
    pi(tmp_path, desktop=False)
    put(tmp_path, "sys/class/backlight/10-0045/brightness", "255\n")
    text = report(tmp_path, Runner(desktop=False))
    assert "not used: this display has a backlight of its own" in text
