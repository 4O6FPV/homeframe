"""Look inside a screen (#235): the device report, and remote access (SSH).

A screen from a Homeframe image has no login, which is right for an appliance
and leaves its owner no way to see what it detected. Two ways in, both started
from the screen's Device page in the admin:

- **The device report.** A plain-text description of the machine, gathered
  here without root: the model, kernel and system, the CPU, memory and disks;
  every USB device (`/sys/bus/usb`, as `lsusb` prints them, with the driver
  each part of it got, or "no driver loaded"); sound cards and the sound
  server's list; cameras; touchscreens and keyboards; displays and their
  modes; network interfaces by name and state; the loaded drivers for sound,
  video and input; and the last kernel messages and the agent's and kiosk's
  last journal lines. Those last three are root's to read, so the root helper
  returns exactly them (`hadash-helper support-logs`: 200 kernel lines, 80
  lines per unit, nothing the request can choose).

  Everything goes through the doctor's `redact` before it leaves: the device
  token, discovery secret and pairing secrets, the server's address, Wi-Fi
  names and passphrases, this machine's name, account names, network and MAC
  addresses. The report never reads a Wi-Fi name or a passphrase to begin
  with. It is bounded (256 KB), runs on its own thread, one at a time, and
  every command has a time limit.

- **Remote access.** The server sends a grant it signed with its update key;
  this module only carries it to the root helper (`/run/hadash/ssh-request`),
  which checks the signature against the key root pinned. Nothing this
  process (or the kiosk browser, the same user) can write turns SSH on. What
  it reports back is the helper's own state file: off, installing, on until a
  time, or failed and why.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent import __version__, doctor, hwinfo
from hadash_agent.logging import get_logger

log = get_logger(__name__)

RUN_DIR = Path("/run/hadash")
ROOT_DIR = Path("/var/lib/hadash-update")
HELPER = Path("/usr/lib/hadash-agent/hadash-helper")
UNITS_DIR = Path("/etc/systemd/system")

#: The whole report, as text. Each part has its own share of it.
MAX_REPORT_BYTES = 256 * 1024
SECTION_BYTES = 12_000
MESSAGES_BYTES = 140_000
TOOL_TIMEOUT = 5.0
#: How long the root helper gets to hand over the system messages.
LOGS_WAIT_S = 10.0
KERNEL_LINES = 200
UNIT_LINES = 80
#: How long a remote access request may go unanswered by the root helper.
PENDING_S = 20.0
#: Tests run everything on the caller's thread.
THREADED = True

SECTIONS = ("device", "usb", "sound", "cameras", "input", "displays", "network", "messages")
STATES = ("off", "installing", "on", "failed")
NEEDS_RESTART = (
    "Not available: the system helper that reads this did not answer. On a screen that was "
    "just updated, ask for the report again in a minute; restarting the screen once also "
    "brings the helper."
)

Run = Callable[..., "str | None"]


def _run(argv: list[str], env: dict[str, str] | None = None) -> str | None:
    """A listing command's output; None when it is missing, stuck or failed."""
    try:
        done = subprocess.run(  # list argv, fixed tools
            argv, env=env, capture_output=True, text=True, timeout=TOOL_TIMEOUT, check=False,
            stdin=subprocess.DEVNULL, errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _read(path: Path, limit: int = 65536) -> str:
    try:
        with path.open("rb") as handle:
            return handle.read(limit).decode("utf-8", "replace").replace("\x00", " ").strip()
    except OSError:
        return ""


def _link(path: Path) -> str:
    try:
        return os.path.basename(os.readlink(path))
    except OSError:
        return ""


def _children(path: Path) -> list[Path]:
    try:
        return sorted(path.iterdir(), key=lambda entry: entry.name)
    except OSError:
        return []


def _indent(text: str) -> list[str]:
    return [f"  {line}" for line in text.splitlines()]


# --- this device -----------------------------------------------------------------

#: Loaded drivers worth a line: sound, video, cameras, input, USB, radios.
_DRIVERS = re.compile(
    r"^(snd|soundwire|sof|uvc|video|v4l2|gspca|hid|usbhid|i2c_hid|usbtouchscreen|goodix|"
    r"edt_ft5x06|ili|elan|evdev|joydev|i915|xe$|amdgpu|radeon|nouveau|vc4|v3d|drm|panel|"
    r"backlight|bluetooth|btusb|cdc_acm|usbserial|ftdi_sio|cp210x|ch341|xhci|ehci|"
    r"usb_storage|uas|iwl|rtw|rtl|mt76|mt79|ath|brcm|cfg80211|mac80211|r8169|e1000|igc|igb)"
)


def _megabytes(kilobytes: str) -> str:
    try:
        return f"{int(kilobytes.split()[0]) // 1024} MB"
    except (ValueError, IndexError):
        return "unknown"


def _size(byte_count: int) -> str:
    return f"{byte_count / 1e9:.1f} GB" if byte_count >= 1e9 else f"{byte_count // 1_000_000} MB"


def disks(root: Path) -> list[str]:
    lines = []
    for block in _children(root / "sys/block"):
        if re.match(r"^(loop|ram|zram|dm-|md|sr)", block.name):
            continue
        try:
            size = int(_read(block / "size") or 0) * 512
        except ValueError:
            size = 0
        if not size:
            continue
        model = " ".join(_read(block / "device" / "model").split())
        removable = _read(block / "removable") == "1"
        lines.append(f"  {block.name}: {_size(size)}" + (f", {model}" if model else "")
                     + (", removable" if removable else ""))
    return lines or ["  none found"]


def device(root: Path, *, machine: str | None = None,
           disk_usage: Callable[[str], Any] = shutil.disk_usage) -> list[str]:
    dmi = root / "sys/class/dmi/id"
    lines = [f"Model: {hwinfo.model(root) or 'not stated by the machine'}"]
    for label, name in (("Maker", "sys_vendor"), ("Board", "board_name"),
                        ("Board maker", "board_vendor"), ("Firmware (BIOS)", "bios_version"),
                        ("Firmware date", "bios_date")):
        value = hwinfo._real(_read(dmi / name))
        if value:
            lines.append(f"{label}: {value[:96]}")
    release = dict(
        line.split("=", 1) for line in _read(root / "etc/os-release").splitlines() if "=" in line
    )
    lines.append(f"System: {release.get('PRETTY_NAME', 'unknown').strip(chr(34))}")
    lines.append(f"Kernel: {_read(root / 'proc/sys/kernel/osrelease') or 'unknown'} "
                 f"({machine or platform.machine()})")
    cpuinfo = _read(root / "proc/cpuinfo", 1 << 20)
    cores = sum(1 for line in cpuinfo.splitlines() if line.startswith("processor"))
    lines.append(f"Processor: {hwinfo.cpu(root) or 'unknown'}" + (f" ({cores} cores)" if cores else ""))
    memory = {
        key.strip(): value.strip()
        for key, _, value in (line.partition(":") for line in _read(root / "proc/meminfo").splitlines())
    }
    lines.append(f"Memory: {_megabytes(memory.get('MemTotal', ''))} in all, "
                 f"{_megabytes(memory.get('MemAvailable', ''))} free to use")
    lines.append(f"Graphics driver: {hwinfo.gpu(root) or 'none loaded'}")
    try:
        usage = disk_usage(str(root))
        lines.append(f"System disk: {_size(usage.free)} free of {_size(usage.total)}")
    except OSError:
        pass
    try:
        hours = float(_read(root / "proc/uptime").split()[0]) / 3600
        lines.append(f"Running for: {hours:.1f} hours")
    except (ValueError, IndexError):
        pass
    lines.append(f"Homeframe screen software: {__version__}")
    lines += ["", "Disks:", *disks(root)]
    modules = sorted(
        name for name in (line.split(" ", 1)[0] for line in _read(root / "proc/modules", 1 << 20).splitlines())
        if _DRIVERS.match(name)
    )
    lines += ["", "Drivers loaded for sound, video, cameras, input, USB and radios:"]
    if modules:
        row = "  "
        for name in modules:
            if len(row) + len(name) > 96:
                lines.append(row.rstrip())
                row = "  "
            row += name + " "
        lines.append(row.rstrip())
    else:
        lines.append("  none listed (or the list could not be read)")
    return lines


# --- USB ---------------------------------------------------------------------------

_USB_CLASSES = {
    "01": "audio", "02": "communications", "03": "keyboard, mouse or touch (HID)",
    "06": "still image", "07": "printer", "08": "storage", "09": "hub", "0a": "data",
    "0b": "smart card", "0e": "video", "e0": "wireless", "ef": "miscellaneous",
    "fe": "application specific", "ff": "vendor specific",
}


def usb(root: Path) -> list[str]:
    """Every USB device as `lsusb` lists it, and under each the driver every
    part of it got. "no driver loaded" is the line to look for: the device
    was seen, and nothing on this system knows how to use that part of it."""
    entries = _children(root / "sys/bus/usb/devices")
    lines: list[str] = []
    for entry in entries:
        if ":" in entry.name or not (entry / "idVendor").exists():
            continue
        ids = f"{_read(entry / 'idVendor')}:{_read(entry / 'idProduct')}"
        name = " ".join(part for part in (_read(entry / "manufacturer"), _read(entry / "product")) if part)
        try:
            where = f"Bus {int(_read(entry / 'busnum')):03d} Device {int(_read(entry / 'devnum')):03d}"
        except ValueError:
            where = entry.name
        lines.append(f"{where}: ID {ids} {name or '(no name given)'}"[:200])
        uses: list[str] = []
        for part in entries:
            if not part.name.startswith(entry.name + ":"):
                continue
            kind = _USB_CLASSES.get(_read(part / "bInterfaceClass").lower(), "other")
            use = f"{kind}: {_link(part / 'driver') or 'no driver loaded'}"
            if use not in uses:
                uses.append(use)
        speed = _read(entry / "speed")
        detail = ([f"{speed} Mb/s"] if speed else []) + uses
        if entry.name.startswith("usb"):
            detail.insert(0, "the computer's own USB port")
        if detail:
            lines.append("    " + "; ".join(detail)[:300])
    return lines or ["No USB devices found (this system has no /sys/bus/usb)."]


# --- sound -------------------------------------------------------------------------


def sound(root: Path, run: Run, env: dict[str, str] | None) -> list[str]:
    cards = _read(root / "proc/asound/cards")
    lines = ["Sound cards the kernel has a driver for:"]
    lines += _indent(cards) if cards and "no soundcards" not in cards else ["  none"]
    pcm = _read(root / "proc/asound/pcm")
    lines += ["", "Playback and capture devices:", *(_indent(pcm) if pcm else ["  none"])]
    lines += ["", "Sound server (PipeWire):"]
    info = run(["pactl", "info"], env=env)
    if info is None:
        lines.append("  not running, or not set up on this screen "
                     "(Set up sound, under Microphone, speaker and camera)")
        return lines
    for line in info.splitlines():
        if line.startswith(("Server Name", "Default Sink", "Default Source")):
            lines.append(f"  {line}")
    for title, what in (("Speakers and other outputs:", "sinks"), ("Microphones and other inputs:", "sources")):
        listed = run(["pactl", "list", "short", what], env=env) or ""
        rows = [row for row in listed.splitlines() if ".monitor" not in row]
        lines += ["", title, *([f"  {row}" for row in rows] or ["  none"])]
    return lines


# --- cameras -----------------------------------------------------------------------


def cameras(root: Path) -> list[str]:
    lines = []
    for node in _children(root / "sys/class/video4linux"):
        if not node.name.startswith("video"):
            continue
        name = _read(node / "name") or "(no name)"
        index = _read(node / "index")
        driver = _link(node / "device" / "driver")
        note = "" if index in ("", "0") else " (a second stream of the same camera)"
        lines.append(f"/dev/{node.name}: {name}{note}" + (f" [driver {driver}]" if driver else ""))
    return lines or [(
        "No camera found (no /dev/video* device). A USB camera that shows under "
        "USB devices with \"video: no driver loaded\" was seen but has no driver."
    )]


# --- touch and keyboards -----------------------------------------------------------

_INPUT_BUS = {"0003": "USB", "0005": "Bluetooth", "0018": "I2C (built in)", "0019": "built in",
              "0011": "PS/2", "0001": "PCI", "001e": "built in"}


def _input_kind(handlers: str, prop: int) -> str:
    words = handlers.split()
    if prop & 0x2:
        return "touchscreen"
    if prop & 0x1 and any(word.startswith("mouse") for word in words):
        return "touchpad"
    if "kbd" in words and ("sysrq" in words or "leds" in words):
        return "keyboard"
    if any(word.startswith("mouse") for word in words):
        return "mouse"
    if "kbd" in words:
        return "buttons"
    return "other"


def inputs(root: Path) -> list[str]:
    found: list[tuple[str, str]] = []
    for block in _read(root / "proc/bus/input/devices", 1 << 20).split("\n\n"):
        name = bus = handlers = ""
        prop = 0
        for line in block.splitlines():
            if line.startswith("N: Name="):
                name = line[8:].strip().strip('"')
            elif line.startswith("I: "):
                match = re.search(r"Bus=([0-9a-fA-F]{4})", line)
                bus = _INPUT_BUS.get(match.group(1).lower(), "other") if match else ""
            elif line.startswith("H: Handlers="):
                handlers = line[12:].strip()
            elif line.startswith("B: PROP="):
                with contextlib.suppress(ValueError):
                    prop = int(line[8:].split()[-1], 16)
        if not name:
            continue
        kind = _input_kind(handlers, prop)
        events = " ".join(word for word in handlers.split() if word.startswith("event"))
        found.append((kind, f"{name[:120]}  [{kind}; {bus or 'unknown bus'}; {events or 'no event device'}]"))
    if not found:
        return ["No input devices listed."]
    counts = {kind: sum(1 for k, _ in found if k == kind) for kind in ("touchscreen", "keyboard", "mouse")}
    order = {"touchscreen": 0, "touchpad": 1, "keyboard": 2, "mouse": 3, "buttons": 4, "other": 5}
    summary = (f"Touchscreens: {counts['touchscreen']}. Keyboards: {counts['keyboard']}. "
               f"Mice: {counts['mouse']}.")
    lines = [summary, ""]
    lines += [line for _, line in sorted(found, key=lambda item: order[item[0]])]
    return lines


# --- displays ----------------------------------------------------------------------


def displays(root: Path) -> list[str]:
    drm = root / "sys/class/drm"
    lines = []
    for entry in _children(drm):
        if re.fullmatch(r"card\d+", entry.name):
            lines.append(f"{entry.name}: graphics driver {_link(entry / 'device' / 'driver') or 'none'}")
    for entry in _children(drm):
        match = re.fullmatch(r"card\d+-(.+)", entry.name)
        if not match:
            continue
        status = _read(entry / "status") or "unknown"
        lines.append(f"{match.group(1)}: {status}, {_read(entry / 'enabled') or 'unknown'}")
        modes = _read(entry / "modes").splitlines()
        if modes:
            shown = ", ".join(dict.fromkeys(modes[:8]))
            more = len(modes) - 8
            lines.append(f"    modes: {shown}" + (f" and {more} more" if more > 0 else ""))
    return lines or ["No display connectors (no graphics driver loaded)."]


# --- network -----------------------------------------------------------------------

#: `enx…`/`wlx…` interface names carry the adapter's hardware address.
_MAC_NAME = re.compile(r"^((?:en|wl|ww)x)[0-9a-fA-F]{12}$")


def network(root: Path) -> list[str]:
    """Interfaces by name, kind and state. No addresses, no network names, no
    passphrases: none of them is read."""
    lines = []
    for iface in _children(root / "sys/class/net"):
        if iface.name == "lo":
            continue
        wireless = (iface / "wireless").exists() or (iface / "phy80211").exists()
        kind = "Wi-Fi" if wireless else "wired" if (iface / "device").exists() else "virtual"
        state = _read(iface / "operstate") or "unknown"
        detail = [kind, state]
        speed = _read(iface / "speed")
        if kind == "wired" and speed.isdigit() and int(speed) > 0:
            detail.append(f"{speed} Mb/s")
        driver = _link(iface / "device" / "driver")
        if driver:
            detail.append(f"driver {driver}")
        lines.append(f"{_MAC_NAME.sub(lambda m: m.group(1) + '[mac]', iface.name)}: {', '.join(detail)}")
    for row in _read(root / "proc/net/route").splitlines()[1:]:
        fields = row.split()
        if len(fields) > 2 and fields[1] == "00000000":
            lines.append(f"Default route: through {_MAC_NAME.sub(lambda m: m.group(1) + '[mac]', fields[0])}")
            break
    else:
        lines.append("Default route: none (this screen has no way out to the network)")
    for switch in _children(root / "sys/class/rfkill"):
        kind = _read(switch / "type")
        blocked = [word for word, name in (("software", "soft"), ("a hardware switch", "hard"))
                   if _read(switch / name) == "1"]
        if kind and blocked:
            lines.append(f"Radio off: {kind} is blocked by {' and '.join(blocked)}")
    return lines or ["No network interfaces."]


# --- recent system messages --------------------------------------------------------


def _tail(text: str | None, count: int) -> list[str]:
    return [line[:400] for line in (text or "").splitlines()[-count:]]


def messages(logs: dict | None, run: Run) -> list[str]:
    """The kernel's last messages and the agent's and kiosk's last journal
    lines: from the root helper, or read here where this user may."""
    logs = logs or {}
    parts = (
        ("kernel", f"Kernel messages (last {KERNEL_LINES}):", KERNEL_LINES, ["dmesg"]),
        ("agent", f"Homeframe agent (last {UNIT_LINES} lines):", UNIT_LINES,
         ["journalctl", "-u", "hadash-agent.service", "-n", str(UNIT_LINES), "--no-pager", "-o", "short-iso"]),
        ("kiosk", f"Kiosk browser (last {UNIT_LINES} lines):", UNIT_LINES,
         ["journalctl", "-u", "hadash-kiosk.service", "-n", str(UNIT_LINES), "--no-pager", "-o", "short-iso"]),
    )
    lines: list[str] = []
    for key, title, count, argv in parts:
        text = logs.get(key) if isinstance(logs.get(key), str) else None
        if text is None:
            text = run(argv)
            if text is not None and "-- No entries --" in text:
                text = None
        if lines:
            lines.append("")
        lines.append(title)
        found = _tail(text, count)
        lines += found if found else [NEEDS_RESTART if text is None else "(nothing logged)"]
    return lines


# --- the report --------------------------------------------------------------------


def _bounded(text: str, limit: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    return raw[:limit].decode("utf-8", "ignore").rsplit("\n", 1)[0] + "\n[cut here: too long]"


def gather(
    root: Path = Path("/"),
    *,
    run: Run = _run,
    env: dict[str, str] | None = None,
    logs: dict | None = None,
    hostname: str | None = None,
    machine: str | None = None,
) -> list[dict[str, str]]:
    """Every part of the report, redacted and bounded: `[{id, text}]` in the
    order the admin shows them."""
    blank = doctor.blanker(doctor.secrets(root, socket.gethostname() if hostname is None else hostname))
    makers: tuple[tuple[str, Callable[[], list[str]]], ...] = (
        ("device", lambda: device(root, machine=machine)),
        ("usb", lambda: usb(root)),
        ("sound", lambda: sound(root, run, env)),
        ("cameras", lambda: cameras(root)),
        ("input", lambda: inputs(root)),
        ("displays", lambda: displays(root)),
        ("network", lambda: network(root)),
        ("messages", lambda: messages(logs, run)),
    )
    sections = []
    for name, make in makers:
        try:
            lines = make()
        except Exception:
            log.exception("device_report_section_failed", section=name)
            lines = ["This part could not be read."]
        text = doctor.redact("\n".join(lines), blank)
        sections.append({"id": name,
                         "text": _bounded(text, MESSAGES_BYTES if name == "messages" else SECTION_BYTES)})
    return sections


# --- the agent's half --------------------------------------------------------------


def _write(path: Path, text: str) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{path.name}.{os.getpid()}")
        temp.write_text(text)
        os.replace(temp, path)
        return True
    except OSError as exc:
        log.warning("support_write_failed", path=str(path), error=str(exc))
        return False


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def own_address() -> str | None:
    """This screen's address on its network. A datagram socket is pointed at
    a documentation address to ask the kernel which of its own addresses it
    would use; nothing is sent."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
    except OSError:
        return None


class Support:
    """The device report and remote access, for one screen's agent."""

    def __init__(
        self,
        run_dir: Path | None = None,
        *,
        post_report: Callable[[dict], Any] | None = None,
        on_change: Callable[[], Any] | None = None,
        root: Path = Path("/"),
        root_dir: Path | None = None,
        helper: Path | None = None,
        units_dir: Path | None = None,
        run: Run | None = None,
        env: Callable[[], dict[str, str]] | None = None,
        threaded: bool | None = None,
        address: Callable[[], str | None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        clock: Callable[[], float] = time.time,
    ) -> None:
        # Read when made, not when defined: the tests move them.
        self._run_dir = run_dir or RUN_DIR
        self._post_report = post_report
        self._on_change = on_change or (lambda: None)
        self._root = root
        self._root_dir = root_dir or ROOT_DIR
        self._helper = helper or HELPER
        self._units_dir = units_dir or UNITS_DIR
        self._run = run
        self._env = env
        self._threaded = THREADED if threaded is None else threaded
        self._sleep = sleep
        self._monotonic = monotonic
        self._clock = clock
        self._lock = threading.Lock()
        self._reporting = False
        self._nudged = False
        # A remote access request root has not answered yet: (when, on or off).
        self._pending: tuple[float, str] | None = None
        # What this process knows that root's file cannot say (no helper).
        self._local: tuple[float, dict] | None = None
        self._seen: tuple | None = None
        # The server's own id for its last request, echoed with the state so
        # it knows which request the state answers.
        self._ask: str | None = None
        self._address = address

    # --- the device report -------------------------------------------------------

    def report(self, directive: dict) -> bool:
        """Start the report the admin asked for; False when one is running
        (the admin is told) or the request has no id."""
        request = str(directive.get("id") or "")[:64]
        if not request:
            log.warning("device_report_rejected")
            return False
        with self._lock:
            if self._reporting:
                self._answer({"id": request, "ok": False, "result": "busy"})
                return False
            self._reporting = True
        if self._threaded:
            threading.Thread(target=self._report, args=(request,), name="device-report",
                             daemon=True).start()
        else:
            self._report(request)
        return True

    def _answer(self, body: dict) -> None:
        if self._post_report is None:
            return
        try:
            self._post_report(body)
        except Exception:  # a lost answer is the admin's timeout
            log.exception("device_report_answer_failed")

    def _report(self, request: str) -> None:
        try:
            # Asked first: root reads the messages while the rest is gathered.
            asked = self._ask_logs()
            run = self._run or _run
            env = self._env() if self._env is not None else None
            logs = self._wait_logs(asked) if asked else None
            sections = gather(self._root, run=run, env=env, logs=logs)
            size = sum(len(section["text"].encode("utf-8")) for section in sections)
            log.info("device_report", bytes=size, root_logs=logs is not None)
            self._answer({"id": request, "ok": True, "sections": sections,
                          "agent_version": __version__})
        except Exception:
            log.exception("device_report_failed")
            self._answer({"id": request, "ok": False, "result": "failed"})
        finally:
            with self._lock:
                self._reporting = False

    def _ask_logs(self) -> str | None:
        if not self._helper.exists():
            return None
        request = secrets.token_hex(16)
        if not _write(self._run_dir / "logs-request", json.dumps({"request": request})):
            return None
        self._want_unit("hadash-support-logs.path")
        return request

    def _wait_logs(self, request: str) -> dict | None:
        deadline = self._monotonic() + LOGS_WAIT_S
        while True:
            found = _read_json(self._root_dir / "support-logs.json")
            if found and found.get("request") == request:
                # Read: root removes its copy.
                _write(self._run_dir / "logs-request", json.dumps({"clear": True}))
                return found
            if self._monotonic() >= deadline:
                break
            self._sleep(0.25)
        # Nobody answered: the question is withdrawn, not left for later.
        with contextlib.suppress(OSError):
            (self._run_dir / "logs-request").unlink()
        return None

    def _want_unit(self, name: str) -> None:
        """A screen an older helper updated lacks the new units until its next
        restart. The helper adds the missing ones when it is nudged with an
        update request that carries no request id (it installs nothing)."""
        if self._nudged or (self._units_dir / name).exists():
            return
        if (self._run_dir / "update-request").exists():
            return
        self._nudged = _write(self._run_dir / "update-request", json.dumps({"units": True}))
        if self._nudged:
            log.info("support_units_wanted", unit=name)

    # --- remote access -----------------------------------------------------------

    def ssh(self, directive: dict) -> bool:
        """Carry the server's signed grant (or "off") to the root helper. The
        grant is not read here for anything: root checks who signed it."""
        action = directive.get("action")
        if action == "off":
            body: dict[str, Any] = {"off": True}
        elif action == "on":
            grant, signature = directive.get("grant"), directive.get("signature")
            if (not isinstance(grant, str) or not isinstance(signature, str) or len(grant) > 4096
                    or not re.fullmatch(r"[0-9a-f]{128}", signature)):
                log.warning("remote_access_rejected")
                return False
            body = {"grant": grant, "signature": signature}
        else:
            return False
        ask = directive.get("ask")
        self._ask = ask[:32] if isinstance(ask, str) and ask else None
        now = self._clock()
        if not self._helper.exists() or not _write(self._run_dir / "ssh-request", json.dumps(body)):
            self._local = (now, {"state": "failed", "reason": "no_helper"})
            self._on_change()
            return False
        self._pending = (now, action)
        self._local = None
        self._want_unit("hadash-ssh.path")
        # Never the grant itself: it names a key or a password hash.
        log.warning("remote_access_asked", action=action)
        self._on_change()
        return True

    def _state_file(self) -> tuple[dict, float | None]:
        path = self._root_dir / "ssh-state.json"
        try:
            changed = path.stat().st_mtime
        except OSError:
            return {}, None
        return _read_json(path) or {}, changed

    def remote_access(self) -> dict[str, Any]:
        """Off, installing, on (until when) or failed (why), as root's state
        file says it; a request root never answered fails after 20 seconds."""
        said, changed = self._state_file()
        out: dict[str, Any] = {"state": said.get("state") if said.get("state") in STATES else "off"}
        if out["state"] in ("on", "installing") and said.get("method") in ("key", "password"):
            out["method"] = said["method"]
        if out["state"] == "on" and isinstance(said.get("until"), (int, float)):
            out["until"] = int(said["until"])
        for key in ("reason", "refused"):
            if isinstance(said.get(key), str):
                out[key] = said[key][:32]
        if self._pending is not None:
            asked, action = self._pending
            if changed is not None and changed >= asked - 1:
                if out["state"] != "installing":
                    self._pending = None
            elif self._clock() - asked < PENDING_S:
                if action == "on":
                    out = {"state": "installing"}
            else:
                self._pending = None
                missing = not (self._units_dir / "hadash-ssh.path").exists()
                self._local = (self._clock(),
                               {"state": "failed", "reason": "needs_restart" if missing else "no_answer"})
        if self._local is not None and self._pending is None:
            at, local = self._local
            if changed is not None and changed > at:
                self._local = None
            elif not (local.get("reason") in ("needs_restart", "no_answer", "no_helper")
                      and out["state"] == "on"):
                out = dict(local)
        return out

    def poll(self) -> None:
        """Every tick: a changed state is reported at once, not at the next
        heartbeat (one `stat`, and a clock read while a request is waiting)."""
        try:
            changed = (self._root_dir / "ssh-state.json").stat().st_mtime
        except OSError:
            changed = None
        overdue = self._pending is not None and self._clock() - self._pending[0] >= PENDING_S
        seen = (changed, overdue)
        if seen != self._seen:
            first = self._seen is None
            self._seen = seen
            if not first:
                self._on_change()

    def report_fields(self) -> dict[str, Any]:
        said = self.remote_access()
        if self._ask:
            said["ask"] = self._ask
        if said["state"] == "on":
            # Where `ssh homeframe-support@…` goes: said only while it is on.
            address = (self._address or own_address)()
            if address:
                said["address"] = address
            said["host"] = socket.gethostname()[:64]
        return {"remote_access": said}
