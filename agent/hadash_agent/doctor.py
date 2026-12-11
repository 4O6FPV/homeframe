"""`sudo hadash-doctor`: what a bug report about a blank screen needs (#189).

One command instead of seven: the system, what starts at boot (and whether
seatd is running), who has the display, what the kernel says is plugged in,
the boot config, the compositor, its outputs, the display's backlight (its
readings, and the agent's recent write errors) and the last lines of the
kiosk's, seatd's and the agent's journals. At the end, what stands out, in
plain words.

Read-only: it reads small files and runs a few listing commands, and changes
nothing. Made to be pasted into a public issue, so everything printed goes
through `redact` first: the screen's address and token, the server's address,
the device token and discovery secret, Wi-Fi names, this machine's name,
people's account names, and network addresses are all left out.

Every reader takes a `root` and a `run`, so the tests hand it a made-up Pi.
"""

from __future__ import annotations

import fcntl
import json
import os
import platform
import pwd
import re
import socket
import struct
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

from hadash_agent import __version__, hwinfo, onscreen
from hadash_agent import ddc as ddc_bus
from hadash_agent.picture import mjpeg_sizes, parse_ctrls
from hadash_agent.restarts import unit_last_exit, unit_nrestarts

Run = Callable[..., str]

DISPLAY_MANAGERS = ("lightdm", "greetd", "gdm", "gdm3", "sddm")
UNITS = (
    *(f"{name}.service" for name in DISPLAY_MANAGERS),
    "seatd.service",
    "getty@tty1.service",
    "hadash-kiosk.service",
    "hadash-agent.service",
)
JOURNAL_LINES = 40
#: The backlight's files, as the kernel names them.
BACKLIGHT_READINGS = ("max_brightness", "brightness", "actual_brightness", "bl_power")
#: How long one backlight file may take to answer. A reading is a call into
#: the display's driver, and a display that is not answering holds it for
#: most of a minute.
BACKLIGHT_READ_SECONDS = 3.0
#: How far back in the agent's journal its backlight lines are looked for.
BACKLIGHT_JOURNAL_LINES = 400
BACKLIGHT_ERRORS_SHOWN = 8
LABWC_DROPIN = "etc/systemd/system/hadash-kiosk.service.d/20-hadash-kiosk-labwc.conf"
#: Account names too ordinary to say anything about anybody, and short enough
#: to be part of other words.
_PLAIN_NAMES = {"pi", "user", "admin", "kiosk", "root", "homeframe", "hadash"}


def _run(argv: list[str], env: dict[str, str] | None = None) -> str:
    """A listing command's output, or "" when it is not there or fails."""
    try:
        done = subprocess.run(
            argv, env=env, capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return ((done.stdout or "") + (done.stderr or "")).strip()


def _read(root: Path, rel: str) -> str:
    try:
        return (root / rel).read_text(errors="replace").replace("\x00", " ").strip()
    except OSError:
        return ""


# --- what must not be printed ---------------------------------------------------


def _people(root: Path) -> list[str]:
    names = []
    for line in _read(root, "etc/passwd").splitlines():
        parts = line.split(":")
        if len(parts) >= 3 and parts[2].isdigit() and 1000 <= int(parts[2]) < 65534:
            names.append(parts[0])
    return names


def secrets(root: Path, hostname: str = "") -> dict[str, str]:
    """`{text: what to print for it}` for everything on this machine that
    names a person, a house or a credential."""
    found: dict[str, str] = {}

    def add(value: str, label: str) -> None:
        value = value.strip().strip("\"'")
        if len(value) >= 3:
            found.setdefault(value, label)

    for line in _read(root, "etc/hadash-agent.toml").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() in ("device_token", "discovery_secret"):
            add(value, "[secret]")
        elif sep and key.strip() == "url":
            add(value, "[server]")
    try:
        paired = json.loads(_read(root, "var/lib/hadash-agent/paired.json") or "{}")
    except ValueError:
        paired = {}
    if isinstance(paired, dict):
        for key, value in paired.items():
            if isinstance(value, str):
                add(value, "[server]" if key == "server_url" else "[secret]")
    for line in _read(root, "etc/hadash-kiosk.env").splitlines():
        key, sep, value = line.partition("=")
        if sep and key == "HADASH_PANEL_URL" and value.startswith(("http://", "https://")):
            add(value, "[screen address]")
    try:
        connections = sorted((root / "etc/NetworkManager/system-connections").iterdir())
    except OSError:
        connections = []
    for path in connections:
        add(path.name.removesuffix(".nmconnection"), "[wifi]")
        for line in _read(root, str(path.relative_to(root))).splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() in ("ssid", "id"):
                add(value, "[wifi]")
            elif sep and key.strip() == "psk":
                add(value, "[secret]")
    for name in (hostname, _read(root, "etc/hostname")):
        if name and name.lower() not in ("raspberrypi", "localhost", "homeframe"):
            add(name, "[hostname]")
    for name in _people(root):
        if name.lower() not in _PLAIN_NAMES:
            add(name, "[user]")
    return found


_URL = re.compile(r"\b(https?|wss?)://[^\s\"'<>]+", re.IGNORECASE)
_LOCAL = re.compile(r"^(https?|wss?)://(127\.0\.0\.1|localhost|\[::1\])([:/]|$)", re.IGNORECASE)
_KEYED = re.compile(
    r"(?i)\b((?:[a-z_]*)(?:token|secret|password|passwd|psk|ssid|api_?key))(\s*[=:]\s*)"
    r"(\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
)
_MAC = re.compile(r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b")
_IPV4 = re.compile(r"\b(?!127\.)(?:\d{1,3}\.){3}\d{1,3}\b")


def blanker(known: dict[str, str] | None = None) -> Callable[[str], str]:
    """What turns each known value into its label, as one compiled matcher.

    The values themselves (keys, Wi-Fi names, people) stay in here: they
    become a pattern to look for and nothing else, and what comes back out is
    picked by the matching group's number from `labels`, which holds only the
    words in square brackets. So no path leads from a secret to the report,
    for a reader or for a code scanner.
    """
    patterns: list[str] = []
    labels: list[str] = []
    # Longest first: a value that contains another is taken whole.
    for value in sorted(known or {}, key=len, reverse=True):
        label = (known or {})[value]
        if not value:
            continue
        if label in ("[user]", "[hostname]"):
            # A name, as a word of its own: never inside another word.
            patterns.append(rf"((?<![\w-]){re.escape(value)}(?![\w-]))")
        else:
            patterns.append(f"({re.escape(value)})")
        labels.append(label)
    if not patterns:
        return lambda text: text
    matcher = re.compile("|".join(patterns))
    return lambda text: matcher.sub(lambda m: labels[(m.lastindex or 1) - 1], text)


def redact(text: str, blank: Callable[[str], str] | dict[str, str] | None = None) -> str:
    """The text with nothing in it that names a person, a house or a key.
    `blank` is a `blanker` (or the known values to make one from)."""
    if not callable(blank):
        blank = blanker(blank)
    text = blank(text)
    text = _URL.sub(lambda m: m.group(0) if _LOCAL.match(m.group(0)) else "[address]", text)
    text = _KEYED.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text)
    text = _MAC.sub("[mac]", text)
    return _IPV4.sub("[ip]", text)


# --- the sections ----------------------------------------------------------------


def _system(root: Path) -> list[str]:
    release = dict(
        line.split("=", 1) for line in _read(root, "etc/os-release").splitlines() if "=" in line
    )
    memory = ""
    for line in _read(root, "proc/meminfo").splitlines():
        if line.startswith("MemTotal:"):
            memory = line.split(":", 1)[1].strip()
    return [
        f"os: {release.get('PRETTY_NAME', '').strip(chr(34)) or 'unknown'}",
        f"arch: {platform.machine() or 'unknown'}",
        f"kernel: {platform.release() or 'unknown'}",
        f"model: {hwinfo.model(root) or 'unknown'}",
        f"gpu driver: {hwinfo.gpu(root) or 'none'}",
        f"memory: {memory or 'unknown'}",
        f"agent: {__version__}",
    ]


#: KDGETMODE (linux/kd.h): whether a console draws text or has been handed
#: to a program that draws for itself (a compositor).
_KDGETMODE = 0x4B3B
_KD_MODES = {0: "text", 1: "graphics"}


def console_mode(root: Path = Path("/")) -> str | None:
    """"text" or "graphics" for the console that is in front, None when it
    cannot be asked (not root, no consoles, or a scratch root in the tests).
    Read-only: one ioctl that changes nothing."""
    if root != Path("/"):
        return None
    try:
        fd = os.open("/dev/tty0", os.O_RDONLY | os.O_NOCTTY)
        try:
            raw = fcntl.ioctl(fd, _KDGETMODE, struct.pack("i", 0))
        finally:
            os.close(fd)
        return _KD_MODES.get(struct.unpack("i", raw)[0])
    except (OSError, struct.error):
        return None


def _boot(root: Path, run: Run) -> tuple[list[str], dict[str, tuple[str, str]]]:
    target = run(["systemctl", "get-default"]) or "unknown"
    lines = [f"default target: {target}"]
    states: dict[str, tuple[str, str]] = {}
    for unit in UNITS:
        enabled = (run(["systemctl", "is-enabled", unit]) or "not-found").splitlines()[0]
        active = (run(["systemctl", "is-active", unit]) or "unknown").splitlines()[0]
        if "not-found" in enabled or enabled.startswith("Failed") or not enabled:
            enabled = "not installed"
        states[unit] = (enabled, active)
        if enabled == "not installed" and active in ("inactive", "unknown"):
            continue
        lines.append(f"{unit}: {enabled}, {active}")
    lines.append(f"active console: {_read(root, 'sys/class/tty/tty0/active') or 'unknown'}")
    return lines, states


class _Shown:
    """A `run` answer in the shape restarts.py's readers take."""

    def __init__(self, stdout: str) -> None:
        self.stdout = stdout
        self.returncode = 0 if stdout else 1


def kiosk_crashes(run: Run) -> tuple[int | None, str | None]:
    """How many times systemd has started the kiosk again this boot, and how
    its main program (the compositor) last ended when not cleanly."""

    def runner(argv, **_kwargs):
        return _Shown(run(list(argv)))

    return (
        unit_nrestarts("hadash-kiosk.service", user_service=False, runner=runner),
        unit_last_exit("hadash-kiosk.service", user_service=False, runner=runner),
    )


def _sessions(root: Path) -> list[str]:
    lines = []
    for session in onscreen.sessions(root):
        lines.append(
            "session {ID}: user={USER} seat={SEAT} type={TYPE} class={CLASS} "
            "state={STATE} vt={VTNR} service={SERVICE}".format(
                **{
                    key: session.get(key) or "-"
                    for key in ("ID", "USER", "SEAT", "TYPE", "CLASS", "STATE", "VTNR", "SERVICE")
                }
            )
        )
    return lines or ["no login sessions"]


def _displays(root: Path) -> list[str]:
    lines = []
    for connector in onscreen.connectors(root):
        lines.append(
            f"{connector.name}: {connector.status or 'unknown'}, {connector.enabled or 'unknown'}"
        )
    return lines or ["no display connectors (no graphics driver loaded)"]


def _read_within(path: Path, seconds: float) -> str | None:
    """A small file's text; "" when it cannot be read, None when the read
    itself did not come back in `seconds`."""
    got: list[str] = []

    def read() -> None:
        try:
            got.append(path.read_text(errors="replace").strip())
        except OSError:
            got.append("")

    reader = threading.Thread(target=read, name="doctor-read", daemon=True)
    reader.start()
    reader.join(seconds)
    return got[0] if got else None


def backlight_readings(
    root: Path, seconds: float = BACKLIGHT_READ_SECONDS
) -> list[tuple[str, dict[str, str | None]]]:
    """Each backlight device and what its files say ("" for a file that is
    not there, None for one that did not answer)."""
    try:
        devices = sorted(p for p in (root / "sys/class/backlight").iterdir() if p.is_dir())
    except OSError:
        return []
    found = []
    for device in devices:
        readings: dict[str, str | None] = {}
        for name in BACKLIGHT_READINGS:
            readings[name] = (
                _read_within(device / name, seconds) if (device / name).exists() else ""
            )
        found.append((device.name, readings))
    return found


def backlight_errors(run: Run) -> list[str]:
    """The agent's own lines about the backlight in this boot's journal."""
    out = run(
        ["journalctl", "-u", "hadash-agent.service", "-b", "-n", str(BACKLIGHT_JOURNAL_LINES),
         "--no-pager", "--no-hostname", "-o", "short-monotonic"]
    )
    return [
        line for line in out.splitlines()
        if re.search(r"backlight_(write_failed|write_slow|not_lit|unreliable|left_lit)", line)
    ][-BACKLIGHT_ERRORS_SHOWN:]


def _backlight(
    devices: list[tuple[str, dict[str, str | None]]], errors: list[str]
) -> list[str]:
    if not devices:
        lines = ["no backlight device (an HDMI screen has none: its power is the output's)"]
    else:
        lines = []
        for name, readings in devices:
            said = " ".join(
                f"{key}={'no answer' if value is None else value}"
                for key, value in readings.items()
                if value != ""
            )
            lines.append(f"{name}: {said or 'nothing readable'}")
        lines.append("(bl_power 0 is on, 4 is off; brightness counts up to max_brightness)")
        lines.append("(these are what the kernel was last asked for, not proof of the light)")
    if errors:
        lines.append("the agent's recent lines about it:")
        lines.extend(f"  {line}" for line in errors)
    else:
        lines.append("the agent has logged no backlight error in this boot")
    return lines


def _config_lines(root: Path) -> tuple[str, list[str]]:
    for rel in ("boot/firmware/config.txt", "boot/config.txt"):
        text = _read(root, rel)
        if text:
            kept = [
                line.strip()
                for line in text.splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
            return rel, kept
    return "boot/firmware/config.txt", []


def _kiosk_uid(root: Path) -> int | None:
    for line in _read(root, "etc/passwd").splitlines():
        parts = line.split(":")
        if parts[0] == "hadash" and len(parts) >= 3 and parts[2].isdigit():
            return int(parts[2])
    if root == Path("/"):
        try:
            return pwd.getpwnam("hadash").pw_uid
        except KeyError:
            return None
    return None


def _processes(root: Path, names: Iterable[str]) -> list[str]:
    wanted = set(names)
    found = []
    try:
        entries = [p for p in (root / "proc").iterdir() if p.name.isdigit()]
    except OSError:
        return found
    for entry in sorted(entries, key=lambda p: int(p.name)):
        name = _read(root, f"proc/{entry.name}/comm")
        if name not in wanted:
            continue
        uid = ""
        for line in _read(root, f"proc/{entry.name}/status").splitlines():
            if line.startswith("Uid:"):
                uid = line.split()[1]
        found.append(f"{name} (pid {entry.name}, uid {uid or '?'})")
    return found


_GUARD_WHY = {
    "stream": "it sent touches with nobody there",
    "off_screen": "it sent touches at positions off the screen",
    "crash_loop": "the kiosk kept stopping as it started",
    "asked": "the screen is set to Ignore touch in the admin",
}


def _touch_guard(root: Path) -> list[str]:
    """What the kiosk's guard decided at its last start (hadash-helper
    kiosk-guard, #189): touchscreens kept from the window system, and why."""
    if not (root / "etc/systemd/system/hadash-kiosk.service.d/25-hadash-kiosk-guard.conf").is_file():
        return []
    try:
        state = json.loads(_read(root, "run/hadash-kiosk-guard/state.json") or "{}")
    except ValueError:
        state = {}
    blocked = state.get("blocked") if isinstance(state, dict) else None
    if not isinstance(blocked, list) or not blocked:
        return ["touch guard: no touchscreen is kept from the kiosk"]
    lines = []
    for device in blocked:
        if not isinstance(device, dict):
            continue
        why = _GUARD_WHY.get(str(device.get("why")), "unknown reason")
        lines.append(
            f"touch guard: the touchscreen {str(device.get('name'))[:80]!r} is kept from the "
            f"kiosk ({why}); listened to again by itself (after 10 s, 30 s, 2 min, then every "
            "5 min) and at each kiosk start, and given back when it is quiet. The screen is a "
            "display; a mouse and a keyboard still work"
        )
    return lines


#: How long each touchscreen is read for `touch_raw`.
RAW_LISTEN_S = 5.0
GUARD_RULE = "run/udev/rules.d/90-hadash-touch-guard.rules"
_INPUT_EVENT = struct.Struct("llHHi")


def guard_rule(root: Path) -> str:
    """Whether the kiosk guard's udev rule is in place, and whom it names."""
    text = _read(root, GUARD_RULE)
    if not text:
        return "hide rule: not present (no touchscreen is hidden from the kiosk)"
    names = re.findall(r'ATTRS\{name\}=="([^"]*)"', text)
    whom = ", ".join(repr(name) for name in names) if names else "every touchscreen"
    return f"hide rule: present, /{GUARD_RULE} hides {whom} from the kiosk (libinput)"


def touch_raw(root: Path, seconds: float = RAW_LISTEN_S) -> list[str]:
    """What each touchscreen sends by itself, read from its event device for
    `seconds`: bytes and touch-downs. `libinput debug-events` shows nothing
    for a device the guard hides, and this does (#189). Read-only, no grab;
    all devices at once; a device that cannot be opened says so."""
    import select
    import time

    from hadash_agent.touch import is_touchscreen, parse_input_devices

    found = []
    for device in parse_input_devices(_read(root, "proc/bus/input/devices")):
        node = next((h for h in device.get("handlers", []) if re.fullmatch(r"event\d{1,4}", h)), None)
        if node and is_touchscreen(device):
            found.append((str(device.get("name", "?"))[:80], node))
    if not found:
        return ["no touchscreen found"]
    counts: dict[int, list] = {}
    lines = []
    for name, node in found:
        try:
            fd = os.open(root / "dev/input" / node, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as exc:
            lines.append(f"raw touch: {name!r} ({node}) could not be read: {exc.strerror}")
            continue
        # name, node, bytes, multitouch downs, single-touch downs
        counts[fd] = [name, node, 0, 0, 0]
    try:
        watched = set(counts)
        end = time.monotonic() + seconds
        while watched:
            left = end - time.monotonic()
            if left <= 0:
                break
            ready, _, _ = select.select(list(watched), [], [], left)
            for fd in ready:
                try:
                    data = os.read(fd, _INPUT_EVENT.size * 256)
                except BlockingIOError:
                    continue
                except OSError:
                    data = b""
                if not data:
                    watched.discard(fd)
                    continue
                counts[fd][2] += len(data)
                for at in range(0, len(data) - _INPUT_EVENT.size + 1, _INPUT_EVENT.size):
                    _sec, _usec, ev_type, code, value = _INPUT_EVENT.unpack_from(data, at)
                    # A multitouch panel sends both for one finger: counted apart.
                    counts[fd][3] += ev_type == 3 and code == 0x39 and value != -1
                    counts[fd][4] += ev_type == 1 and code == 0x14A and value == 1
    finally:
        for fd in counts:
            os.close(fd)
    for name, node, size, multi, single in counts.values():
        downs = multi or single
        lines.append(
            f"raw touch: {name!r} ({node}) sent {size} bytes in {seconds:g} s "
            f"({downs} touch-downs). With hands off the screen, anything above 0 is "
            "touches nobody made"
        )
    return lines


def _compositor(root: Path) -> list[str]:
    lines = [
        "kiosk compositor: "
        + ("labwc" if (root / LABWC_DROPIN).is_file() else "cage")
        + ("" if (root / "etc/systemd/system/hadash-kiosk.service").is_file()
           else " (the kiosk unit is not installed)")
    ]
    fallback = _read(root, "var/lib/hadash-agent/display/compositor-fallback")
    if fallback:
        try:
            why = str(json.loads(fallback).get("why") or "")
        except (ValueError, AttributeError):
            why = ""
        lines.append(
            f"fallback: the kiosk is started under cage ({why or 'labwc kept crashing'}). "
            "To try labwc again: sudo rm /var/lib/hadash-agent/display/compositor-fallback "
            "&& sudo systemctl restart hadash-kiosk"
        )
    lines.extend(_touch_guard(root))
    running = _processes(root, ("labwc", "cage", "Xorg", "X", "wayfire", "chromium"))
    # One chromium is enough to say the browser is up.
    seen: set[str] = set()
    for line in running:
        name = line.split()[0]
        if name == "chromium" and name in seen:
            continue
        seen.add(name)
        lines.append(f"running: {line}")
    if not running:
        lines.append("running: no compositor and no browser")
    for line in _read(root, "etc/hadash-kiosk.env").splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            continue
        if key == "HADASH_PANEL_URL":
            kind = (
                "the screen's page (address left out)"
                if value.startswith(("http://", "https://"))
                else value or "(empty)"
            )
            lines.append(f"kiosk page: {kind}")
        elif key == "HADASH_KIOSK_FLAGS":
            lines.append(f"kiosk flags: {value or '(none)'}")
    return lines


def _wlr_randr(root: Path, run: Run) -> list[str]:
    uid = _kiosk_uid(root)
    if uid is None:
        return ["no kiosk user (hadash) on this machine"]
    runtime = root / f"run/user/{uid}"
    try:
        sockets = sorted(
            p.name for p in runtime.glob("wayland-*") if not p.name.endswith(".lock")
        )
    except OSError:
        sockets = []
    if not sockets:
        return [f"no Wayland socket in /run/user/{uid}: the kiosk's compositor is not running"]
    out = run(
        ["wlr-randr"],
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "XDG_RUNTIME_DIR": str(runtime),
            "WAYLAND_DISPLAY": sockets[0],
        },
    )
    return out.splitlines() or [
        "wlr-randr said nothing (not installed, or the compositor did not answer)"
    ]


def _journal(run: Run, unit: str, lines: int = JOURNAL_LINES) -> list[str]:
    out = run(
        ["journalctl", "-u", unit, "-b", "-n", str(lines), "--no-pager",
         "--no-hostname", "-o", "short-monotonic"]
    )
    return out.splitlines() or ["nothing (not run with sudo, or the unit has not started)"]


# --- what stands out --------------------------------------------------------------


def ddc_facts(root: Path, run: Run, backlight: list) -> dict:
    """What a monitor dimmed over its cable (DDC/CI, ddc.py, #246) needs, and
    what it says. Reads only."""
    version = run(["ddcutil", "--version"]).strip()
    installed = bool(re.match(r"ddcutil\s+\d", version))
    members: list[str] = []
    for line in _read(root, "etc/group").splitlines():
        parts = line.split(":")
        if parts[0] == "i2c" and len(parts) >= 4:
            members = [m for m in parts[3].split(",") if m]
    devices = sorted(p.name for p in (root / "dev").glob("i2c-*")) if (root / "dev").is_dir() else []
    facts = {
        "own_backlight": bool(backlight),
        "installed": installed,
        "version": version.splitlines()[0] if installed else "",
        "module": (root / "sys/module/i2c_dev").exists(),
        "devices": devices,
        "group": any(
            line.startswith("i2c:") for line in _read(root, "etc/group").splitlines()
        ),
        "agent_in_group": "hadash" in members,
        "monitors": "",
        "reading": "",
        "each": [],
        "agent_lines": [],
    }
    if installed and devices and not backlight:
        detected = run(["ddcutil", "detect", "--brief"])
        facts["monitors"] = "\n".join(
            line.strip()
            for line in detected.splitlines()
            if re.match(r"\s*(Display \d+|Invalid display|I2C bus:|Monitor:)", line)
        )
        facts["reading"] = run(["ddcutil", "--brief", "getvcp", "10"]).strip()
        # Each monitor that answers, by itself (#246): its brightness, its
        # power mode now, and the power modes it lists (what the agent may
        # write when the screen's "Monitor standby" setting is on).
        for one in ddc_bus.parse_displays(detected):
            bus = ["ddcutil", "--bus", str(one.bus)]
            listed = ddc_bus.parse_power_values(run([*bus, "capabilities"]))
            standby = ddc_bus.standby_value(listed)
            facts["each"].append({
                "bus": one.bus,
                "connector": one.connector,
                "name": one.name,
                "brightness": run([*bus, "--brief", "getvcp", "10"]).strip(),
                "power": run([*bus, "--brief", "getvcp", "D6"]).strip(),
                "lists": " ".join(f"{value:02X}" for value in sorted(listed)),
                "standby": f"{standby:02X}" if standby is not None else "",
            })
        journal = run(
            ["journalctl", "-u", "hadash-agent.service", "-b", "-n", str(BACKLIGHT_JOURNAL_LINES),
             "--no-pager", "--no-hostname", "-o", "short-monotonic"]
        )
        facts["agent_lines"] = [
            line for line in journal.splitlines()
            if re.search(r"ddc_(monitor|not_used|unanswered|answers_again|ramp_stopped|power|"
                         r"power_setting|standby|woken|not_woken)\b", line)
        ][-BACKLIGHT_ERRORS_SHOWN:]
    return facts


def _ddc(facts: dict) -> list[str]:
    if facts["own_backlight"]:
        return ["not used: this display has a backlight of its own"]
    def yes(ok: object) -> str:
        return "yes" if ok else "no"

    lines = [
        f"ddcutil installed: {yes(facts['installed'])}"
        + (f" ({facts['version']})" if facts["version"] else ""),
        f"i2c-dev module loaded: {yes(facts['module'])}",
        f"I2C devices: {', '.join(facts['devices']) or 'none'}",
        (f"i2c group exists: {yes(facts['group'])}; the agent's account is in it: "
         f"{yes(facts['agent_in_group'])}"),
    ]
    if facts["monitors"]:
        lines.append("monitors ddcutil sees:")
        lines.extend(f"  {line}" for line in facts["monitors"].splitlines())
        lines.append(f"brightness reading: {facts['reading'] or 'no answer'}")
        for one in facts["each"]:
            what = " ".join(part for part in (one["connector"], one["name"]) if part)
            lines.append(f"monitor on bus {one['bus']}" + (f" ({what})" if what else "") + ":")
            lines.append(f"  brightness: {one['brightness'] or 'no answer'}")
            lines.append(f"  power mode (D6): {one['power'] or 'no answer'}")
            lines.append(
                f"  power modes it lists: {one['lists'] or 'none'}; "
                + (f"standby over the cable would write {one['standby']}, and 01 to wake"
                   if one["standby"] else "its power is not switched over the cable")
            )
    elif facts["installed"] and facts["devices"]:
        lines.append("monitors ddcutil sees: none answered")
    if facts["agent_lines"]:
        lines.append("the agent's last DDC lines:")
        lines.extend(f"  {line}" for line in facts["agent_lines"])
    else:
        lines.append("the agent has logged no DDC line in this boot")
    return lines


def camera_lines(root: Path, run: Run) -> list[str]:
    """The cameras' picture controls (v4l2-ctl, #242): the controls each
    camera has, with their ranges and values now, the sizes it gives as
    Motion-JPEG, and what the agent's stream last applied. Reads only; the
    section is left out when there is no camera."""
    sys_dir = root / "sys/class/video4linux"
    try:
        nodes = sorted(p for p in sys_dir.iterdir() if p.name.startswith("video")
                       and (p / "index").read_text().strip() == "0")
    except OSError:
        return []
    lines: list[str] = []
    for node in nodes[:4]:
        device = f"/dev/{node.name}"
        name = _read(root, f"sys/class/video4linux/{node.name}/name").strip()
        ctrls = parse_ctrls(run(["v4l2-ctl", "-d", device, "--list-ctrls"]))
        sizes = mjpeg_sizes(run(["v4l2-ctl", "-d", device, "--list-formats-ext"]))
        if not ctrls and not sizes:
            continue
        lines.append(f"{device} ({name or 'camera'}):")
        lines.append(f"  Motion-JPEG sizes: {', '.join(sizes) or 'none'}")
        for key in ("sharpness", "power_line_frequency"):
            c = ctrls.get(key)
            lines.append(f"  {key}: " + (
                f"min={c['min']} max={c['max']} default={c.get('default', '?')} "
                f"value={c.get('value', '?')}" if c else "not offered"))
    if lines:
        journal = run(["journalctl", "-u", "hadash-camera.service", "-b", "-n", "40",
                       "--no-pager", "--no-hostname", "-o", "short-monotonic"])
        said = [line for line in journal.splitlines()
                if re.search(r"house_camera_(sharpness|power_line|open)", line)][-4:]
        lines.append("the camera stream's last picture lines:" if said
                     else "the camera stream has logged no picture line in this boot")
        lines.extend(f"  {line}" for line in said)
    return lines


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def findings(
    root: Path,
    *,
    target: str,
    states: dict[str, tuple[str, str]],
    kiosk_journal: list[str],
    console: tuple[str, str | None] | None = None,
    crashes: tuple[int | None, str | None] | None = None,
    backlight: list[tuple[str, dict[str, str | None]]] | None = None,
    backlight_errors: list[str] | None = None,
    ddc: dict | None = None,
) -> list[str]:
    found: list[str] = []
    managers = [
        unit.removesuffix(".service")
        for unit in states
        if unit.removesuffix(".service") in DISPLAY_MANAGERS
    ]
    active = [m for m in managers if states[f"{m}.service"][1] == "active"]
    at_boot = [m for m in managers if states[f"{m}.service"][0] in ("enabled", "indirect", "alias")]
    kiosk_on = states.get("hadash-kiosk.service", ("", ""))[0] == "enabled"
    if kiosk_on and (active or (at_boot and target == "graphical.target")):
        found.append(
            f"A desktop starts on this Pi ({', '.join(active or at_boot)}) and so does "
            "Homeframe's own kiosk. Only one can have the screen. To make this Pi a "
            "Homeframe screen only, run the install line again; to keep the desktop, "
            "install with --desktop-user."
        )
    # Only faults for Homeframe's own kiosk: a Pi set up beside its desktop
    # (--desktop-user) is meant to have that session, and has no seatd.
    reason = onscreen.why_not(root, uid=_kiosk_uid(root) or -1, kiosk=False)
    if kiosk_on and reason and not found:
        found.append(_sentence(onscreen.explain(reason)) + ".")
    seatd = states.get("seatd.service", ("", ""))
    if kiosk_on and seatd[1] not in ("active", "unknown"):
        found.append(
            f"seatd is {seatd[1]} ({seatd[0]}): Homeframe's kiosk cannot take the display "
            "or open the touchscreen without it. Start it now and at boot: "
            "sudo systemctl enable --now seatd"
        )
    text = "\n".join(kiosk_journal)
    if "Failed to open device" in text:
        found.append(
            "The kiosk could not open the touch and input devices: seatd is not running, "
            "or something else (usually a desktop session) holds them."
        )
    failed = sorted(set(re.findall(r"(?:output '|connector )([A-Za-z]+-[A-Z0-9-]*\d)", text)))
    if failed and re.search(r"failed test|Failed to disable CRTC|Failed to commit", text):
        found.append(
            f"The compositor could not draw on {', '.join(failed)}: another program "
            "(usually a desktop session) has the display."
        )
    restarts, how = crashes or (None, None)
    if kiosk_on and how and (restarts or 0) >= 3:
        # #189: labwc killed by SIGSEGV within a second of every start.
        found.append(
            f"Homeframe's kiosk keeps crashing as it starts ({how}; started again "
            f"{restarts} times this boot): nothing is drawn, and the screen shows the text "
            "console. The kiosk journal above has its last lines; the kernel's line "
            "about it: sudo dmesg | grep -i segfault"
        )
    tty, mode = console or ("", None)
    compositor = bool(_processes(root, ("labwc", "cage")))
    if kiosk_on and compositor and mode == "text":
        # #189: the browser draws (a screenshot over DevTools shows the
        # board) while the glass shows a text login.
        found.append(
            f"The console in front ({tty or 'unknown'}) is in text mode while Homeframe's "
            "kiosk is running: the screen shows the text console (a login prompt), not "
            "the board. The kiosk's compositor does not have the display (it is not "
            "running, or it keeps crashing): the seatd and kiosk journals above say why."
        )
    for name, readings in backlight or []:
        if any(value is None for value in readings.values()):
            found.append(
                f"The display's backlight ({name}) did not answer when read: its "
                "controller is not responding. Check the display's ribbon cable and power."
            )
        elif readings.get("bl_power") not in ("", "0") or "0" in (
            readings.get("actual_brightness"), readings.get("brightness")
        ):
            found.append(
                f"The display's backlight ({name}) reads off or at 0. If the screen "
                "should be on now, the backlight is why it is dark."
            )
    if backlight_errors:
        timed_out = any("timed out" in line.lower() for line in backlight_errors)
        found.append(
            "The agent could not set the display's brightness"
            + (
                " (the writes timed out: the display's controller is not answering; "
                "check its ribbon cable and power). After a write that failed the "
                "screen can be dark while the readings above say it is on."
                if timed_out
                else " (see the Backlight section)."
            )
        )
    if ddc and not ddc["own_backlight"]:
        if any("ddc_not_woken" in line for line in ddc["agent_lines"][-1:]):
            found.append(
                "A monitor did not answer over its cable (DDC/CI) after it was woken "
                "from standby. If it is dark, press its power button. The agent no "
                "longer sends it to standby over the cable (see the DDC section for "
                "which one)."
            )
        elif any("ddc_unanswered" in line for line in ddc["agent_lines"][-1:]):
            found.append(
                "The monitor stopped answering brightness commands over its cable "
                "(DDC/CI), so its brightness is left alone. It may be switched off at "
                "its own button (see the DDC section)."
            )
        elif ddc["installed"] and ddc["devices"] and not ddc["agent_in_group"]:
            found.append(
                "The agent's account is not in the i2c group, so it cannot set the "
                "monitor's brightness over its cable: sudo usermod -aG i2c hadash, "
                "then restart the agent."
            )
        elif not ddc["installed"]:
            found.append(
                "ddcutil is not installed, so this monitor's brightness is not set "
                "over its cable (sudo apt install ddcutil i2c-tools)."
            )
    return found


def report(
    root: Path = Path("/"),
    run: Run = _run,
    *,
    hostname: str | None = None,
    is_root: bool | None = None,
    vt_mode: Callable[[], str | None] | None = None,
    raw_seconds: float = RAW_LISTEN_S,
) -> str:
    blank = blanker(secrets(root, socket.gethostname() if hostname is None else hostname))
    out: list[str] = ["Homeframe screen report (nothing here names you, your network or a key)"]
    if not (os.geteuid() == 0 if is_root is None else is_root):
        out.append("Not run with sudo: the journals and some states will be missing.")

    def section(title: str, lines: list[str]) -> None:
        out.append("")
        out.append(f"== {title} ==")
        out.extend(lines)

    section("System", _system(root))
    boot, states = _boot(root, run)
    target = boot[0].split(": ", 1)[1]
    tty = _read(root, "sys/class/tty/tty0/active")
    mode = console_mode(root) if vt_mode is None else vt_mode()
    boot.append(f"console mode: {mode or 'unknown'} (graphics when a compositor has the screen)")
    crashes = kiosk_crashes(run)
    if crashes[0] is not None:
        boot.append(
            f"kiosk started again by systemd this boot: {crashes[0]} time(s)"
            + (f"; it last ended: {crashes[1]}" if crashes[1] else "")
        )
    section("Boot", boot)
    section("Login sessions", _sessions(root))
    section("Displays the kernel sees (connected or not, switched on or not)", _displays(root))
    path, config = _config_lines(root)
    section(f"/{path} (lines that are not comments)", config or ["not found, or empty"])
    section("Kiosk", _compositor(root))
    section(
        f"Touchscreens, read directly for {raw_seconds:g} s (keep your hands off the screen)",
        [*touch_raw(root, raw_seconds), guard_rule(root)],
    )
    section("Compositor outputs (wlr-randr)", _wlr_randr(root, run))
    backlight = backlight_readings(root)
    errors = backlight_errors(run)
    section("Backlight (the display's own brightness and power)", _backlight(backlight, errors))
    ddc = ddc_facts(root, run, backlight)
    section("DDC (a monitor's brightness over its cable)", _ddc(ddc))
    cameras = camera_lines(root, run)
    if cameras:
        section("Cameras (picture controls)", cameras)
    section("seatd journal (last 15 lines)", _journal(run, "seatd.service", 15))
    kiosk_journal = _journal(run, "hadash-kiosk.service")
    section(f"Kiosk journal (last {JOURNAL_LINES} lines)", kiosk_journal)
    section(f"Agent journal (last {JOURNAL_LINES} lines)", _journal(run, "hadash-agent.service"))
    stands_out = findings(
        root, target=target, states=states, kiosk_journal=kiosk_journal,
        console=(tty, mode), crashes=crashes, backlight=backlight, backlight_errors=errors, ddc=ddc,
    )
    section("What stands out", [f"- {line}" for line in stands_out] or ["nothing obvious"])
    return redact("\n".join(out), blank) + "\n"


def main() -> int:
    sys.stdout.write(report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
