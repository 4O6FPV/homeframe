"""The systemd wiring, asserted at the rung level.

Same lesson as the StateDirectory test in test_policy.py: line-anchored, never
a substring, because a substring check passes happily against a comment about
the directive it was supposed to prove. And the same lesson as the fleet's
hand-edits: a unit that exists only on the Pis is a unit the next install.sh
run silently deletes — the kitchen's nightly *reboot* lived that way for a
week, and this file is what keeps the repo the canonical copy.
"""

from __future__ import annotations

from pathlib import Path

from hadash_agent.kiosk import KioskController

AGENT_DIR = Path(__file__).resolve().parents[1]
SYSTEMD = AGENT_DIR / "systemd"


def directives(name: str) -> set[str]:
    return {
        line.strip()
        for line in (SYSTEMD / name).read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    }


# --- the agent unit: a wedged agent must not stay "active (running)" ---------


def test_the_agent_unit_arms_the_service_watchdog() -> None:
    """The kitchen agent sat wedged-but-running for three days while systemd
    showed active (running): Restart= only covers a process that exits. The
    notify watchdog covers one that does not."""
    unit = directives("hadash-agent.service")
    assert "Type=notify" in unit
    assert "WatchdogSec=120" in unit
    assert "Restart=always" in unit, "the crash half must survive the notify half"


def test_the_agent_unit_bounds_its_stop_job() -> None:
    # A stop job with no bound hangs the whole shutdown transaction — the
    # kitchen's Aug 12 nightly reboot stalled mid-shutdown for 3.4 days.
    assert "TimeoutStopSec=15" in directives("hadash-agent.service")


def test_the_runtime_directory_actually_survives_agent_stops() -> None:
    """The misspelt RuntimeDirectoryPreserveMode= shipped for months; systemd
    ignores unknown keys with one boot-time journal line, so /run/hadash was
    swept on every stop and the restart-request watcher lost its file."""
    unit = directives("hadash-agent.service")
    assert "RuntimeDirectoryPreserve=yes" in unit
    assert not any(d.startswith("RuntimeDirectoryPreserveMode") for d in unit)


# --- the recovery ladder: the fleet's hand-edits, now canonical ---------------


def test_the_restart_request_service_reboots_rather_than_restarting_the_kiosk() -> None:
    """2026-08-09: the first 04:30 kiosk *restart* walked into the documented
    EGL crash-loop (bedroom dark 12 hours). The cure for every GPU wedge on
    this fleet is a full reboot — and install.sh used to revert the hand-edit
    that said so, re-arming the crash-loop on every re-run."""
    unit = directives("hadash-kiosk-restart.service")
    assert "ExecStart=/usr/bin/systemctl reboot" in unit
    assert not any("restart hadash-kiosk" in d for d in unit)


def test_the_reboot_refuses_to_fire_in_the_first_ten_minutes() -> None:
    """Two failures, one guard: NTP's first sync on an RTC-less Pi can jump
    the clock across 04:30 and fire the timer seconds after power-on (the
    kitchen rebooted 45s into its own recovery), and the agent's escalation
    channel must not reboot-loop the wall. The floor here and the agent's
    REBOOT_MIN_UPTIME_SECONDS are the same number on purpose."""
    unit = directives("hadash-kiosk-restart.service")
    conditions = [d for d in unit if d.startswith("ExecCondition=")]
    assert len(conditions) == 1
    condition = conditions[0]
    assert "/proc/uptime" in condition, "an uptime floor, not a wall-clock check"
    assert str(int(KioskController.REBOOT_MIN_UPTIME_SECONDS)) in condition


def test_there_is_no_nightly_reboot_any_more() -> None:
    # Retired 2026-10-27: it hid real faults (the desk's Wi-Fi wedge) and
    # caused others (the bedroom's post-reboot mid-boot resets). Recovery is
    # on evidence through the path unit; install.sh removes old timers.
    assert not (SYSTEMD / "hadash-kiosk-restart.timer").exists()
    script = (AGENT_DIR / "install.sh").read_text()
    assert "systemctl disable --now hadash-kiosk-restart.timer" in script
    assert "systemctl enable hadash-kiosk-restart.timer" not in script


def test_the_path_unit_still_watches_the_request_file() -> None:
    path_unit = directives("hadash-kiosk-restart.path")
    assert f"PathModified={KioskController.RESTART_REQUEST}" in path_unit
    assert "Unit=hadash-kiosk-restart.service" in path_unit


# --- the hardware watchdog drop-in --------------------------------------------


def test_the_watchdog_dropin_sorts_after_the_vendor_fragment() -> None:
    """system.conf.d fragments across /etc, /run and /usr/lib apply in
    lexicographic filename order, and Raspberry Pi OS ships
    40-rpi-enable-watchdog.conf — a lower-sorting name would lose to it and
    the drop-in would silently do nothing on exactly the boards that have
    one."""
    ours = "90-hadash-watchdog.conf"
    assert (SYSTEMD / ours).exists()
    assert ours > "40-rpi-enable-watchdog.conf"


def test_the_dropin_arms_the_runtime_watchdog_within_the_hardware_maximum() -> None:
    # bcm2835-wdt tops out at ~15.9s; a wedged PID 1 reboots in seconds
    # instead of waiting days for a power cut (the kitchen's Aug 12 hang).
    conf = directives("90-hadash-watchdog.conf")
    assert "[Manager]" in conf
    assert "RuntimeWatchdogSec=15" in conf
    # Not across reboots: clamped to ~15.9s it reset boards mid-boot.
    assert "RebootWatchdogSec=off" in conf


def test_the_dropin_bounds_every_stop_job() -> None:
    # The Aug 12 wedge was one stop job with no bound; the units the agent
    # ships bound their own (TimeoutStopSec above), this bounds the rest.
    assert "DefaultTimeoutStopSec=30s" in directives("90-hadash-watchdog.conf")


def test_reboot_target_is_bounded() -> None:
    """agent-5: neither watchdog covers a shutdown hung on a stop job, and
    stock reboot.target waits thirty minutes before forcing it. Three."""
    conf = directives("hadash-reboot-timeout.conf")
    assert "[Unit]" in conf
    assert "JobTimeoutSec=3min" in conf
    assert "JobTimeoutAction=reboot-force" in conf


# --- the journal: persistent, capped, rate-limited ----------------------------


def test_the_journal_is_persistent_and_capped() -> None:
    """ops-9/agent-9: volatile journals lost the bedroom's freeze; unbounded
    ones let the kitchen's voice satellite (6k lines/hour) eat the card."""
    conf = directives("90-hadash-journald.conf")
    assert "[Journal]" in conf
    assert "Storage=persistent" in conf
    assert "SystemMaxUse=256M" in conf
    assert "SystemMaxFileSize=32M" in conf
    assert "MaxRetentionSec=14day" in conf
    assert "Compress=yes" in conf
    # Same ordering rule as the watchdog drop-in: a vendor 40-* must lose.
    ours = "90-hadash-journald.conf"
    assert (SYSTEMD / ours).exists()
    assert ours > "40-rpi-anything.conf"


def test_the_kiosk_unit_rate_limits_its_journal() -> None:
    unit = directives("hadash-kiosk.service")
    assert "LogRateLimitIntervalSec=30s" in unit
    assert "LogRateLimitBurst=500" in unit


def test_the_voice_satellite_dropin_only_rate_limits() -> None:
    # A drop-in on somebody else's unit must change nothing but its logging.
    conf = directives("hadash-wyoming-ratelimit.conf")
    assert conf == {
        "[Service]",
        "LogRateLimitIntervalSec=30s",
        "LogRateLimitBurst=200",
    }


# --- the house camera: its own unit, bounded, never without the agent ----------


def test_the_house_camera_unit_is_bounded_and_carries_no_address() -> None:
    """The stream holds the camera and may run an encoder: it must never starve
    the board, never outlive the agent that hears "somebody came home", and
    never have the publish URL (a secret) on its command line."""
    unit = directives("hadash-camera.service")
    assert "User=__AGENT_USER__" in unit
    # Limits, like the other units the agent starts.
    assert "MemoryMax=256M" in unit and "CPUQuota=100%" in unit and "Nice=10" in unit
    assert "Restart=always" in unit and "RestartSec=3" in unit
    assert "NoNewPrivileges=true" in unit and "ProtectSystem=strict" in unit
    assert "ReadWritePaths=/run/hadash" in unit and "UMask=0077" in unit
    # Off again (the flag gone): the start is skipped, not failed.
    assert "ExecCondition=/usr/bin/test -e /run/hadash/camera-on" in unit
    # Stops when the agent stops.
    assert "BindsTo=hadash-agent.service" in unit
    assert any(d.startswith("After=") and "hadash-agent.service" in d for d in unit)
    start = next(d for d in unit if d.startswith("ExecStart="))
    assert start == ("ExecStart=__AGENT_PYTHON__ -m hadash_agent.camstream "
                     "/run/hadash/camera.json /run/hadash/camera-state.json")
    assert "rtsp" not in start and not any(d.startswith("Environment=") and "rtsp" in d.lower()
                                           for d in unit)
    assert not any(d.startswith("EnvironmentFile=") for d in unit)
    path = directives("hadash-camera.path")
    assert "PathExists=/run/hadash/camera-on" in path and "Unit=hadash-camera.service" in path


def test_root_installs_the_house_camera_unit_with_the_agents_python_and_real_groups() -> None:
    script = (AGENT_DIR / "lib" / "sound.sh").read_text()
    assert "HADASH_CAMERA_PACKAGES=(ffmpeg)" in script
    body = script[script.index("hadash_ensure_camera() {"):]
    # A bundle from before it has nothing to install; that is not a failure.
    assert '[[ -f "$source/hadash-camera.service" && -f "$source/hadash-camera.path" ]] || return 0' in body
    # Nothing but a Python path reaches the unit.
    assert '[[ "$python" =~ ^/[A-Za-z0-9._/-]+/bin/python$ ]] || return 1' in body
    assert "__AGENT_PYTHON__" in body and "SupplementaryGroups=" in body
    assert "systemctl enable --now hadash-camera.path" in body
    # Sound never waits on it.
    sound = script[script.index("hadash_ensure_sound() {"):script.index("hadash_ensure_camera() {")]
    assert 'hadash_ensure_camera "$source" "$user" "$live" \\\n    || echo' in sound
    # The helper keeps the templates current, and the updates library lays them out.
    helper = (SYSTEMD / "hadash-helper").read_text()
    for name in ("hadash-camera.service", "hadash-camera.path"):
        assert f'("systemd/{name}", "lib", "{name}", 0o644),' in helper
    assert "hadash-camera.service hadash-camera.path; do" in (
        AGENT_DIR / "lib" / "updates.sh").read_text()


# --- the screen sound stream: its own unit, bounded, never without the agent ---


def test_the_screen_sound_unit_is_bounded_and_carries_no_token() -> None:
    """The stream runs an encoder: it must never starve the board, never
    outlive the agent that hears "stopped", never have its token on a command
    line, and always give the screen's speaker its sound back."""
    unit = directives("hadash-screensound.service")
    assert "User=__AGENT_USER__" in unit and "SupplementaryGroups=audio" in unit
    assert "MemoryMax=96M" in unit and "CPUQuota=25%" in unit and "Nice=10" in unit
    assert "NoNewPrivileges=true" in unit and "ProtectSystem=strict" in unit
    assert "ReadWritePaths=/run/hadash" in unit and "UMask=0077" in unit
    assert "ExecCondition=/usr/bin/test -e /run/hadash/screensound-on" in unit
    assert "BindsTo=hadash-agent.service" in unit
    start = next(d for d in unit if d.startswith("ExecStart="))
    assert start == ("ExecStart=__AGENT_PYTHON__ -m hadash_agent.soundstream "
                     "/run/hadash/screensound.json /run/hadash/screensound-state.json")
    assert "ExecStopPost=-__AGENT_PYTHON__ -m hadash_agent.soundstream --restore" in unit
    assert not any(d.startswith("EnvironmentFile=") for d in unit)
    assert not any("token" in d.lower() for d in unit)
    path = directives("hadash-screensound.path")
    assert "PathExists=/run/hadash/screensound-on" in path
    assert "Unit=hadash-screensound.service" in path


def test_root_installs_the_screen_sound_unit_with_the_sound() -> None:
    script = (AGENT_DIR / "lib" / "sound.sh").read_text()
    body = script[script.index("hadash_ensure_screensound() {"):
                  script.index("hadash_ensure_camera() {")]
    # A bundle from before it has nothing to install; that is not a failure.
    assert ('[[ -f "$source/hadash-screensound.service" && -f "$source/hadash-screensound.path" ]]'
            " || return 0") in body
    assert '[[ "$python" =~ ^/[A-Za-z0-9._/-]+/bin/python$ ]] || return 1' in body
    assert "systemctl enable --now hadash-screensound.path" in body
    # Sound never waits on it.
    sound = script[script.index("hadash_ensure_sound() {"):
                   script.index("hadash_ensure_screensound() {")]
    assert 'hadash_ensure_screensound "$source" "$user" "$live" \\\n    || echo' in sound
    helper = (SYSTEMD / "hadash-helper").read_text()
    for name in ("hadash-screensound.service", "hadash-screensound.path"):
        assert f'("systemd/{name}", "lib", "{name}", 0o644),' in helper
    assert "hadash-screensound.service hadash-screensound.path \\\n" in (
        AGENT_DIR / "lib" / "updates.sh").read_text()


# --- the kiosk command line, pinned ------------------------------------------


def exec_start(name: str) -> list[str]:
    """The unit's ExecStart as argv, continuation lines joined."""
    text = (SYSTEMD / name).read_text().replace("\\\n", " ")
    line = next(
        raw.strip() for raw in text.splitlines() if raw.strip().startswith("ExecStart=")
    )
    return line[len("ExecStart="):].split()


#: The literal flags the fleet runs, frozen. Anything else the kiosk should
#: run is *served* through $HADASH_KIOSK_FLAGS (models/tiers.py), not typed
#: here, so a flag change is one table on the server and not a re-install.
KIOSK_FLAGS = frozenset({
    "--kiosk",
    "--noerrdialogs",
    "--disable-infobars",
    "--disable-session-crashed-bubble",
    "--disable-features=TranslateUI",
    "--check-for-update-interval=31536000",
    "--autoplay-policy=no-user-gesture-required",
    "--enable-features=VaapiVideoDecoder",
    "--ozone-platform=wayland",
    "--remote-debugging-port=9222",
    "--remote-allow-origins=http://127.0.0.1:9222",
    "--user-data-dir=/var/lib/hadash-kiosk",
})


def test_the_kiosk_unit_launches_cage_with_exactly_the_agreed_flags() -> None:
    """2026-09-15: `cage -d` is "don't draw client-side decorations" (cage
    -h on the kitchen), not cursor hiding — the memory note that said it
    was removed fleet-wide was wrong, the kitchen runs it with no arrow, and
    the template is correct. /usr/bin/chromium is the Pi OS wrapper: its
    distro GPU flags are the working baseline and are adopted, not fought.
    Pinned so a re-render cannot quietly change the command line."""
    argv = exec_start("hadash-kiosk.service")
    assert argv[:4] == ["/usr/bin/cage", "-d", "--", "/usr/bin/chromium"]
    literal = [arg for arg in argv[4:] if not arg.startswith("$")]
    assert set(literal) == KIOSK_FLAGS
    assert len(literal) == len(KIOSK_FLAGS), "no flag twice"
    # The served flags come before the URL, unquoted so they word-split.
    assert argv[-2:] == ["$HADASH_KIOSK_FLAGS", "${HADASH_PANEL_URL}"]
    assert "--kiosk" in literal
    assert "--remote-debugging-port=9222" in literal
    assert not any("vulkan" in arg or "use-angle" in arg for arg in literal), (
        "the GPU backend is never chosen here: Vulkan wedges the Pi 5s"
    )


# --- install.sh must ship all of it -------------------------------------------


def test_install_installs_and_enables_the_whole_ladder() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    assert "systemd/90-hadash-watchdog.conf" in script
    # daemon-reload does not reapply [Manager] watchdog settings; only a
    # reexec arms the hardware watchdog on a running system.
    assert "systemctl daemon-reexec" in script


def test_install_ships_the_drop_ins_and_keeps_what_it_replaces() -> None:
    """The fleet's nightly reboot lived a week as hand-edits a re-run
    silently reverted. Every unit and drop-in now goes through one helper
    that diffs and backs up what it replaces, and the new drop-ins ride it."""
    script = (AGENT_DIR / "install.sh").read_text()
    assert "render_unit()" in script
    assert "/var/backups/hadash" in script
    assert "diff -u" in script
    for shipped in (
        "systemd/hadash-reboot-timeout.conf",
        "systemd/90-hadash-journald.conf",
        "systemd/hadash-wyoming-ratelimit.conf",
    ):
        assert shipped in script, shipped
    assert "reboot.target.d" in script
    assert "poweroff.target.d" in script
    assert "journald.conf.d" in script
    assert "-g systemd-journal /var/log/journal" in script
    # Only where the unit exists: the drop-in must not create a service.
    assert "systemctl cat wyoming-satellite.service" in script


def test_install_writes_the_secret_and_strips_a_cache_dir_the_sandbox_cannot_write() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    assert "HADASH_DISCOVERY_SECRET" in script
    assert "discovery_secret" in script
    assert "cache_dir" in script
    # The dead `id = ` rewrite: the example toml has had no id line for a
    # long time, and a sed that matches nothing looks exactly like one that
    # worked.
    assert "^id = " not in script


def test_install_parses() -> None:
    import subprocess

    result = subprocess.run(
        ["bash", "-n", str(AGENT_DIR / "install.sh")],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


# --- the labwc kiosk (Pi 5s) ---------------------------------------------------


def _browser_argv() -> list[str]:
    import shlex

    text = (AGENT_DIR / "kiosk" / "hadash-browser").read_text()
    command = text.split("exec ", 1)[1]
    return shlex.split(command.replace("\\\n", " "), comments=False)


def test_the_labwc_browser_runs_exactly_the_cage_units_flags() -> None:
    """Two places launch chromium now; a flag added to one and not the other
    is a panel that behaves differently depending on its compositor."""
    argv = _browser_argv()
    assert argv[0] == "/usr/bin/chromium"
    literal = [arg for arg in argv[1:] if not arg.startswith("$")]
    assert set(literal) == KIOSK_FLAGS
    assert len(literal) == len(KIOSK_FLAGS), "no flag twice"
    assert argv[-2:] == ["$HADASH_KIOSK_FLAGS", "${HADASH_PANEL_URL:-about:blank}"]


def test_the_labwc_drop_in_replaces_exec_start_and_exits_with_the_browser() -> None:
    text = (AGENT_DIR / "systemd" / "20-hadash-kiosk-labwc.conf").read_text()
    lines = [line for line in text.splitlines() if line.startswith("ExecStart=")]
    # An empty ExecStart= first: a drop-in otherwise *adds* a second command.
    assert lines[0] == "ExecStart="
    command = lines[1]
    assert command.startswith("ExecStart=/bin/sh -c ")
    # The agent's copy (with touch calibration, display.py) when it has one,
    # else the shipped config; never labwc with no rc.xml (its defaults bind
    # a terminal). `$$` is a literal `$` to systemd.
    assert 'c=/var/lib/hadash-agent/display/labwc; [ -s "$$c/rc.xml" ] || c=/etc/hadash-kiosk/labwc' in command
    assert 'exec /usr/bin/labwc -C "$$c" -S /usr/lib/hadash-kiosk/hadash-browser' in command
    assert "$c" not in command.replace("$$c", ""), "a bare $ is expanded by systemd itself"
    # cage first when the agent left its fallback file (compositor.py, #189:
    # labwc killed by a signal at every start), and only where cage is there.
    cage = command.index("exec /usr/bin/cage -d -- /usr/lib/hadash-kiosk/hadash-browser")
    assert cage < command.index("exec /usr/bin/labwc")
    assert (
        'f=/var/lib/hadash-agent/display/compositor-fallback; '
        'if [ -s "$$f" ] && [ -x /usr/bin/cage ]; then exec /usr/bin/cage'
    ) in command
    assert "$f" not in command.replace("$$f", "")


def test_the_fallback_file_the_drop_in_reads_is_the_one_the_agent_writes() -> None:
    from hadash_agent.compositor import LABWC_DROPIN, MARKER

    text = (AGENT_DIR / "systemd" / "20-hadash-kiosk-labwc.conf").read_text()
    assert f"/var/lib/hadash-agent/display/{MARKER}" in text
    assert LABWC_DROPIN.name == "20-hadash-kiosk-labwc.conf"


def test_the_labwc_config_has_no_empty_titlebar_layout() -> None:
    """labwc 0.8.2 and later refuse an empty <layout> ("Empty string is not
    allowed for layout.titlebar.theme"); older ones do not know the element."""
    import xml.etree.ElementTree as ET

    root = ET.parse(AGENT_DIR / "kiosk" / "labwc" / "rc.xml").getroot()
    for element in root.iter():
        if element.tag == "layout":
            assert (element.text or "").strip(), "an empty <layout> is not valid"
    assert root.find("./theme/titlebar/showTitle").text == "no"


def test_the_labwc_config_suppresses_the_default_keybinds() -> None:
    import xml.etree.ElementTree as ET

    root = ET.parse(AGENT_DIR / "kiosk" / "labwc" / "rc.xml").getroot()
    assert root.findall("./keyboard/keybind"), (
        "with no <keybind> labwc loads its defaults: Alt-Tab and launchers on a wall"
    )


def test_the_kiosk_paints_its_ground_before_the_browser_and_cannot_be_held_up_by_it() -> None:
    """#217: black between the splash and the first page. swaybg is started
    beside the browser and never waited for, only where it is installed, and
    not where `hadash-quiet-boot off` was chosen."""
    text = (AGENT_DIR / "kiosk" / "hadash-browser").read_text()
    before, _, _browser = text.partition("exec /usr/bin/chromium")
    code = [line.strip() for line in before.splitlines() if line.strip() and not line.startswith("#")]
    assert code == [
        'if [ "$(cat /etc/hadash-agent/quiet-boot 2>/dev/null)" != off ] && command -v swaybg >/dev/null 2>&1; then',
        # A shell of its own, in the background of another that ends at once:
        # never the browser's child. Painted twice (the comment in the file).
        "( (swaybg -c '#0b0e13' & sleep 0.5; timeout 2 swaybg -c '#0b0e13') >/dev/null 2>&1 & )",
        "fi",
    ]


def test_the_splash_the_ground_and_the_starting_page_are_one_color() -> None:
    """The hand-over is not a change of shade: the splash's ground, what the
    kiosk paints before the browser has drawn, and the browser's first page."""
    import re

    script = (AGENT_DIR / "splash" / "homeframe.script").read_text()
    grounds = re.findall(r"Window\.SetBackground(?:Top|Bottom)Color\(([^)]*)\);", script)
    assert len(grounds) == 2 and grounds[0] == grounds[1]
    splash = "#" + "".join(f"{round(float(part) * 255):02x}" for part in grounds[0].split(","))
    assert splash == "#0b0e13"
    assert f"swaybg -c '{splash}'" in (AGENT_DIR / "kiosk" / "hadash-browser").read_text()
    page = (AGENT_DIR / "kiosk" / "starting.html").read_text()
    assert f'<html lang="en" style="background:{splash}">' in page
    assert f"background: {splash};" in page
    # A mini PC's splash is on the same paper (image/brand/boot).
    brand = AGENT_DIR.parent / "image" / "brand" / "boot" / "plymouth" / "homeframe" / "homeframe.script"
    if brand.is_file():
        assert f"SetBackgroundTopColor({grounds[0]})" in brand.read_text()


def test_install_brings_swaybg_only_for_a_kiosk_under_labwc_and_goes_on_without_it() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    line = next(line for line in script.splitlines() if "--no-install-recommends swaybg" in line)
    assert "install -y" in line and "--no-upgrade" not in line
    at = script.index(line)
    assert "|| echo" in script[at:at + 400], "a missing swaybg must never stop an install"
    guard = script[script.rindex("if [[", 0, at):at]
    assert "command -v labwc" in guard and '!= "cage"' in guard and "! command -v swaybg" in guard


def test_install_ships_the_labwc_kiosk_where_labwc_exists() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    assert "kiosk/hadash-browser" in script
    assert "kiosk/labwc/rc.xml" in script
    assert "systemd/20-hadash-kiosk-labwc.conf" in script
    assert "command -v labwc" in script


def test_the_kiosk_has_no_pointer() -> None:
    """The page hides its cursor; the compositor's arrow needs an invisible theme."""
    root = Path(__file__).resolve().parent.parent
    dropin = (root / "systemd" / "30-hide-cursor.conf").read_text()
    assert "XCURSOR_THEME=hadash-none" in dropin
    blank = (root / "kiosk" / "cursor" / "blank.xcur").read_bytes()
    assert blank[:4] == b"Xcur" and blank[-4:] == b"\x00\x00\x00\x00", "one transparent pixel"
    installer = (root / "install.sh").read_text()
    assert "30-hide-cursor.conf" in installer and "hadash-none/cursors" in installer
    # cage ignores XCURSOR_THEME and loads "default" (Adwaita on Debian): the kiosk
    # user's own default theme must inherit the blank one (the desk, 2026-10-28).
    assert ".icons/default/index.theme" in installer and "Inherits=hadash-none" in installer
    park = (root / "systemd" / "31-park-cursor.conf").read_text()
    assert "wlrctl pointer move" in park and "31-park-cursor.conf" in installer
    # On every Pi, and acting only under cage: a Pi with labwc installed can
    # still run cage (#189) and showed the arrow in the middle of the screen.
    assert "pgrep -x cage >/dev/null || exit 0" in park
    assert "if ! command -v labwc >/dev/null; then" not in installer


# --- what the admin's guide used to leave to a person ------------------------


def test_a_sideways_screen_is_turned_by_kanshi_and_kept_turned() -> None:
    """kanshi runs beside the browser from the agent's own copy of its config
    (display.py writes it when the admin's Rotation changes; --rotate seeds
    it), so an output that returns after a monitor power-cycle is turned
    again. No file, no kanshi."""
    dropin = directives("32-rotate-screen.conf")
    [line] = [line for line in dropin if line.startswith("ExecStartPost=-")]
    assert "c=/var/lib/hadash-agent/display/kanshi" in line
    assert '[ -s "$$c" ] || exit 0; kanshi -c "$$c"' in line
    assert "$c" not in line.replace("$$c", ""), "a bare $ is expanded by systemd itself"
    script = (AGENT_DIR / "install.sh").read_text()
    assert "--rotate) ROTATE=" in script
    assert "output * transform" in script
    assert "^(0|normal|90|180|270|flipped|flipped-90|flipped-180|flipped-270)$" in script
    # Written as the kiosk's user into its own directory, never as root.
    assert 'runuser -u "$AGENT_USER" -- sh -c \'cat > "$1.tmp" && mv -f "$1.tmp" "$1"\' sh "$DISPLAY_DIR/kanshi"' in script
    # A Pi installed before: its turn moves from /etc to the agent's copy.
    assert 'rm -f "$LEGACY_KANSHI"' in script
    for tool in ("kanshi", "wlr-randr"):
        assert tool in script


def test_wifi_power_saving_is_off() -> None:
    assert "wifi.powersave = 2" in directives("90-hadash-wifi-powersave.conf")
    script = (AGENT_DIR / "install.sh").read_text()
    assert "/etc/NetworkManager/conf.d/90-hadash-wifi-powersave.conf" in script
    assert "set power_save off" in script


def test_a_new_pi_gets_labwc_and_a_wall_keeps_its_compositor() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    # Read before anything is written, so a re-run can never count as new.
    assert script.index("FRESH=1") < script.index('echo "==> packages"')
    assert '"$FRESH" -eq 1' in script and "install -y --no-install-recommends labwc wlopm" in script


def test_the_progress_markers_never_carry_the_kiosk_url() -> None:
    """The guide logs and shows every `==>` line; the URL holds the token."""
    script = (AGENT_DIR / "install.sh").read_text()
    for line in script.splitlines():
        if 'echo "==> ' in line:
            assert "$PANEL_URL" not in line and "TOKEN" not in line


def test_install_brings_a_pi_5_to_a_mesa_that_flushes_its_frames() -> None:
    """Mesa 23.2.1 left the last two frames of every change off the Pi 5's glass
    (docs/UI-QUALITY.md, "Frames that never reached the glass"): install.sh
    upgrades only the Mesa packages, only on a Pi 5, to 24.2 or newer."""
    install = (AGENT_DIR / "install.sh").read_text()
    script = (AGENT_DIR / "lib" / "mesa.sh").read_text()
    # One copy of the rule, shared with the OS updates.
    assert '. "$SOURCE_DIR/lib/mesa.sh"' in install and "hadash_ensure_mesa" in install
    assert 'grep -q "Raspberry Pi 5" /proc/device-tree/model' in script
    assert "local min=24.2" in script
    assert "--only-upgrade" in script and "libgl1-mesa-dri" in script
    # apt hung on IPv6 to the Raspberry Pi archive on the kitchen.
    assert "Acquire::ForceIPv4=true install -y --no-install-recommends --only-upgrade" in script
    assert "APT=(apt-get -o Acquire::ForceIPv4=true)" in install and "\"${APT[@]}\" update" in install
    # Never a blanket upgrade of a wall by the installer (OS updates are the
    # admin's opt-in schedule, hadash-helper os-update).
    for text in (install, script):
        assert "apt-get upgrade" not in text and "dist-upgrade" not in text
    helper = (AGENT_DIR / "systemd" / "hadash-helper").read_text()
    assert "Acquire::ForceIPv4=true" in helper and "dist-upgrade" not in helper


def test_a_rerun_restarts_a_running_agent_onto_the_new_code() -> None:
    """The one line on an already-installed Pi left the old agent running."""
    install = (AGENT_DIR / "install.sh").read_text()
    restart = install.index("systemctl restart hadash-agent.service")
    guard = install.rindex("systemctl is-active --quiet hadash-agent.service", 0, restart)
    # After the code and the units are in place, and before the --pair exit.
    assert install.index('"$PREFIX/venv/bin/pip" install --quiet "$SOURCE_DIR"') < guard
    assert install.index("render_unit \"$RENDERED\" /etc/systemd/system/hadash-agent.service") < guard
    assert restart < install.index('if [[ "$PAIR" -eq 1 ]]; then\n  systemctl daemon-reload')


def test_a_rerun_never_upgrades_what_the_pi_already_has() -> None:
    """The desk holds Chromium 151; `install chromium` asked apt to upgrade it
    and failed the reinstall (2026-11-30)."""
    install = (AGENT_DIR / "install.sh").read_text()
    # Every install goes through APT, which carries the IPv4 option.
    assert "APT=(apt-get -o Acquire::ForceIPv4=true)" in install
    lines = [ln for ln in install.splitlines()
             if ("apt-get" in ln or '"${APT[@]}"' in ln) and " install" in ln]
    assert lines and all('"${APT[@]}"' in ln or "Acquire::ForceIPv4=true" in ln for ln in lines)
    base = install[install.index('echo "==> packages"'):install.index('echo "==> user"')]
    for call in ("python3 python3-venv python3-pip chromium cage seatd",):
        before = base[: base.index(call)]
        assert before.rstrip().splitlines()[-1].count("--no-upgrade") == 1
    assert base.count("--no-upgrade") >= 2


# --- seatd: the kiosk's seat (#189) -------------------------------------------


def test_the_kiosk_unit_asks_for_seatd_itself() -> None:
    """A Pi was found with the kiosk running and seatd inactive: nothing but
    seatd's own enablement started it. The kiosk now pulls it in and waits for
    it; Wants, so a seatd that fails cannot take the kiosk's restarts with it."""
    unit = directives("hadash-kiosk.service")
    assert "Wants=seatd.service" in unit
    assert "After=seatd.service" in unit
    assert not any(d.startswith(("Requires=", "BindsTo=")) for d in unit)
    # The cycle the unit's own comment warns about stays closed.
    assert not any(d.startswith("After=") and "hadash-agent" in d for d in unit)


def test_install_enables_starts_and_checks_seatd() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    lines = [line.strip() for line in script.splitlines()]
    assert "systemctl unmask seatd.service >/dev/null 2>&1 || true" in lines
    assert "enable_now seatd" in lines
    assert "seatd_check() {" in lines and "seatd_check" in lines
    # Not on a Pi installed beside its desktop (no seatd there), not in an
    # image build (nothing is running), and before the kiosk is enabled.
    assert 'if [[ "$KIOSK_MODE" != "desktop" && "$IMAGE" -eq 0 ]]; then\n  seatd_check\nfi' in script
    assert script.index("\n  seatd_check\n") < script.index("systemctl enable hadash-kiosk.service")
    assert "WARNING: seatd is not running" in script


# --- the kiosk's guard (#189) -------------------------------------------------


def test_the_guard_runs_as_root_before_every_kiosk_start_and_never_stops_it() -> None:
    """A touchscreen sending touches nobody made killed labwc at every start.
    The guard is a drop-in of the kiosk's unit, so it runs under cage and
    labwc alike: as root ("+", the kiosk itself is its own user) and with a
    failure ignored ("-"): a guard that breaks must never be why a screen
    does not start."""
    dropin = directives("25-hadash-kiosk-guard.conf")
    assert dropin == {
        "[Service]",
        "ExecStartPre=-+/usr/lib/hadash-agent/hadash-helper kiosk-guard",
    }
    helper = (SYSTEMD / "hadash-helper").read_text()
    assert '"kiosk-guard": kiosk_guard' in helper
    # It sorts after the labwc drop-in (which only replaces ExecStart) and
    # holds nothing a render step fills in: it is copied as it is, over the air too.
    assert "__" not in (SYSTEMD / "25-hadash-kiosk-guard.conf").read_text()
    # Bounded: a second of listening, an alarm that ends it.
    assert 'GUARD_LISTEN_S = float(_env("GUARD_LISTEN_S", "1.0"))' in helper
    assert "signal.alarm(GUARD_HARD_STOP_S)" in helper


def test_install_puts_the_guard_on_every_kiosk_and_not_on_a_desktop_pi() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    lines = script.splitlines()
    at = next(i for i, line in enumerate(lines) if "systemd/25-hadash-kiosk-guard.conf" in line)
    assert 'if [[ "$KIOSK_MODE" != "desktop" ]]; then' in lines[at - 2 : at]
    assert lines[at].strip().endswith("/etc/systemd/system/hadash-kiosk.service.d/")


def test_the_guards_rule_is_gone_after_a_restart_of_the_computer() -> None:
    """In /run, after the rules that say what a device is: a touchscreen kept
    away today is listened to afresh after a reboot, and nothing is left in
    /etc for somebody to find a year later."""
    helper = (SYSTEMD / "hadash-helper").read_text()
    assert 'UDEV_RULES = _env("UDEV_RULES", "/run/udev/rules.d")' in helper
    assert 'GUARD_RULES = "90-hadash-touch-guard.rules"' in helper
    assert 'GUARD_RUN = _env("GUARD_RUN", "/run/hadash-kiosk-guard")' in helper
    from hadash_agent import touchguard

    assert str(touchguard.STATE) == "/run/hadash-kiosk-guard/state.json"
    assert f'"{touchguard.ASK}"' in helper, "the file the agent leaves is the one the guard reads"
    assert f"GUARD_RECHECKS = {touchguard.RECHECKS}\n" in helper


def test_a_screen_adopted_by_a_code_boots_to_a_dark_page_not_a_blank_one() -> None:
    """#252: `about:blank` was the boot page of every screen adopted by a
    code: white glass until the agent got to the browser, at every boot."""
    install = (AGENT_DIR / "install.sh").read_text()
    assert 'PANEL_URL="file:///usr/lib/hadash-kiosk/starting.html"' in install
    assert 'PANEL_URL="about:blank"' not in install
    put = install.index('install -m 0644 "$SOURCE_DIR/kiosk/starting.html" /usr/lib/hadash-kiosk/starting.html')
    assert install.index("install -d -m 0755 /usr/lib/hadash-kiosk\n") < put
    # In place before the kiosk's environment names it.
    assert put < install.index('hadash_write_kiosk_env "$KIOSK_ENV" "$AGENT_USER" "$AGENT_USER" "$PANEL_URL"')
    page = (AGENT_DIR / "kiosk" / "starting.html").read_text()
    assert '<html lang="en" style="background:#0b0e13">' in page and "Starting…" in page
    # Drawn with nothing from anywhere else, and nothing that runs.
    assert "<script" not in page and "http://" not in page and "https://" not in page
    assert "url(" not in page and "@import" not in page
