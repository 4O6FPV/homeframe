"""`sudo hadash-doctor`: what a bug report about a blank screen needs (#189).

One command instead of seven: the system, what starts at boot (and whether
seatd is running), who has the display, what the kernel says is plugged in,
the boot config, the compositor, its outputs and the last lines of the
kiosk's, seatd's and the agent's journals. At the
end, what stands out, in plain words.

Read-only: it reads small files and runs a few listing commands, and changes
nothing. Made to be pasted into a public issue, so everything printed goes
through `redact` first: the screen's address and token, the server's address,
the device token and discovery secret, Wi-Fi names, this machine's name,
people's account names, and network addresses are all left out.

Every reader takes a `root` and a `run`, so the tests hand it a made-up Pi.
"""

from __future__ import annotations

import json
import os
import platform
import pwd
import re
import socket
import subprocess
import sys
from collections.abc import Callable, Iterable
from pathlib import Path

from hadash_agent import __version__, hwinfo, onscreen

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


def _compositor(root: Path) -> list[str]:
    lines = [
        "kiosk compositor: "
        + ("labwc" if (root / LABWC_DROPIN).is_file() else "cage")
        + ("" if (root / "etc/systemd/system/hadash-kiosk.service").is_file()
           else " (the kiosk unit is not installed)")
    ]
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


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def findings(
    root: Path,
    *,
    target: str,
    states: dict[str, tuple[str, str]],
    kiosk_journal: list[str],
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
    return found


def report(
    root: Path = Path("/"),
    run: Run = _run,
    *,
    hostname: str | None = None,
    is_root: bool | None = None,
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
    section("Boot", boot)
    section("Login sessions", _sessions(root))
    section("Displays the kernel sees (connected or not, switched on or not)", _displays(root))
    path, config = _config_lines(root)
    section(f"/{path} (lines that are not comments)", config or ["not found, or empty"])
    section("Kiosk", _compositor(root))
    section("Compositor outputs (wlr-randr)", _wlr_randr(root, run))
    section("seatd journal (last 15 lines)", _journal(run, "seatd.service", 15))
    kiosk_journal = _journal(run, "hadash-kiosk.service")
    section(f"Kiosk journal (last {JOURNAL_LINES} lines)", kiosk_journal)
    section(f"Agent journal (last {JOURNAL_LINES} lines)", _journal(run, "hadash-agent.service"))
    stands_out = findings(root, target=target, states=states, kiosk_journal=kiosk_journal)
    section("What stands out", [f"- {line}" for line in stands_out] or ["nothing obvious"])
    return redact("\n".join(out), blank) + "\n"


def main() -> int:
    sys.stdout.write(report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
