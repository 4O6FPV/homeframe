"""Which way up the picture is: the screen's rotation and flip, from the admin.

A screen hung on its side, or upside down, used to be turned once, at install
time (`install.sh --rotate`), and changing it meant SSH. The photo frame CM4
came up upside down after the guide installed it with 270 where its mounting
needed 90, and the fix was a hand edit of the kanshi config plus a
`wlr-randr --transform 90` as the kiosk's user. This module is that fix, done
by the agent whenever the server says so.

The setting is one of wlroots' eight output transforms, by the names kanshi
and wlr-randr use: "normal", "90", "180", "270" turn the picture clockwise,
and "flipped", "flipped-90", "flipped-180", "flipped-270" mirror it left to
right first and then turn it the same way.

Four things carry it, each for a different moment:

- **wlr-randr**, now: the running compositor turns the output at once.
- **kanshi**, at the kiosk's start and whenever an output comes back (a monitor
  power-cycled by "Restart screen" is a new output to the compositor). Its
  config lives in the agent's own state directory (`display/kanshi`), which the
  kiosk unit's `32-rotate-screen.conf` reads; after a change kanshi is told to
  read it again (SIGHUP).
- **labwc's touch calibration**, so a tap lands where the finger is. A
  touchscreen reports in the panel's own frame; once the picture turns, the
  same corner of the glass is a different corner of the page. labwc reads its
  config from `display/labwc` (written here from the installed template plus a
  libinput calibration matrix) and is told to read it again (SIGHUP).
- **the agent's own check**, every half minute and after every wake: the
  output's transform is read back and put right when it is not what was asked.
  A Pi installed before this existed has its kanshi config in /etc, which the
  sandboxed agent cannot write; that kanshi turns an output back to the
  install-time value when it reappears, and this check turns it again.

What it cannot do, said in the report rather than hidden: a Pi that runs its
own desktop (`--desktop-user`) keeps its desktop's setting; a kiosk without
wlr-randr cannot be turned; touch follows only under labwc reading the
agent's config (cage has no calibration setting, and a Pi installed before
this reads labwc's config from /etc until it is reinstalled).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from hadash_agent.logging import get_logger
from hadash_agent.touch import is_touchscreen, parse_input_devices

log = get_logger(__name__)

#: wlroots' output transforms, by the names kanshi and wlr-randr use.
TRANSFORMS = (
    "normal", "90", "180", "270",
    "flipped", "flipped-90", "flipped-180", "flipped-270",
)

#: The installed labwc config this module adds touch calibration to.
LABWC_TEMPLATE = Path("/etc/hadash-kiosk/labwc/rc.xml")
#: Compositors the Homeframe kiosk runs under.
_KIOSK_COMPOSITORS = ("labwc", "cage")
#: How often the output is read back when nothing happened.
CHECK_EVERY_SECONDS = 30.0


def transform_for(degrees: int, flip: bool = False) -> str:
    """The transform name for a clockwise turn and a mirror."""
    if degrees not in (0, 90, 180, 270):
        raise ValueError(f"a screen turns 0, 90, 180 or 270 degrees, not {degrees!r}")
    if flip:
        return "flipped" if degrees == 0 else f"flipped-{degrees}"
    return "normal" if degrees == 0 else str(degrees)


def parse_transform(name: str) -> tuple[int, bool]:
    """`(degrees, flipped)` for a transform name; ValueError for anything else."""
    if name not in TRANSFORMS:
        raise ValueError(f"not a screen transform: {name!r}")
    flipped = name.startswith("flipped")
    rest = name.removeprefix("flipped").lstrip("-")
    degrees = 0 if rest in ("", "normal") else int(rest)
    return degrees, flipped


def kanshi_config(transform: str) -> str:
    """kanshi's config: every output, turned the same way."""
    if transform not in TRANSFORMS:
        raise ValueError(f"not a screen transform: {transform!r}")
    return (
        "# Written by the Homeframe screen agent from the screen's Rotation\n"
        "# setting in the admin. Edits here are replaced at the next change.\n"
        "profile {\n"
        f"  output * transform {transform}\n"
        "}\n"
    )


def kanshi_transform(text: str) -> str | None:
    """The transform a kanshi config asks for (its first one), or None."""
    match = re.search(r"\btransform\s+(\S+)", text)
    if match and match.group(1) in TRANSFORMS:
        return match.group(1)
    return None


# --- touch -------------------------------------------------------------------

# Affine maps on the unit square, as (a, b, c, d, e, f): x' = a·x + b·y + c,
# y' = d·x + e·y + f — libinput's calibration matrix, top two rows.
_IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
# Where a point of the picture lands on the glass when the picture is turned
# 90° clockwise: its top edge runs down the glass's right edge.
_TURN_90 = (0.0, -1.0, 1.0, 1.0, 0.0, 0.0)
# Mirrored left to right.
_MIRROR = (-1.0, 0.0, 1.0, 0.0, 1.0, 0.0)


def _compose(outer: tuple, inner: tuple) -> tuple:
    """outer ∘ inner: apply `inner`, then `outer`."""
    a1, b1, c1, d1, e1, f1 = outer
    a2, b2, c2, d2, e2, f2 = inner
    return (
        a1 * a2 + b1 * d2, a1 * b2 + b1 * e2, a1 * c2 + b1 * f2 + c1,
        d1 * a2 + e1 * d2, d1 * b2 + e1 * e2, d1 * c2 + e1 * f2 + f1,
    )


def _invert(m: tuple) -> tuple:
    a, b, c, d, e, f = m
    det = a * e - b * d
    ia, ib, id_, ie = e / det, -b / det, -d / det, a / det
    return (ia, ib, -(ia * c + ib * f), id_, ie, -(id_ * c + ie * f))


def calibration_matrix(transform: str) -> tuple[float, ...]:
    """libinput's calibration matrix for a touchscreen glued to a panel whose
    picture is turned by `transform`: from where the finger is on the glass
    to where it is on the page.

    The picture is mirrored first, then turned (wlroots' order for the
    `flipped-*` transforms), so the glass shows it at turn(mirror(point));
    a touch maps back through the inverse of that.
    """
    degrees, flipped = parse_transform(transform)
    shown = _MIRROR if flipped else _IDENTITY
    for _ in range(degrees // 90):
        shown = _compose(_TURN_90, shown)
    return tuple(0.0 if v == 0 else v for v in _invert(shown))


def calibration_text(transform: str) -> str:
    """The matrix as labwc's `<calibrationMatrix>` wants it: six numbers."""
    return " ".join(f"{v:g}" for v in calibration_matrix(transform))


_LABWC_MARK = "<!-- hadash: touch calibration -->"


def labwc_config(template: str, transform: str) -> str:
    """The installed labwc config, with touch turned to match the picture.

    The template is the root-owned one the installer put in
    /etc/hadash-kiosk/labwc; the copy the kiosk reads is the agent's own.
    An unturned picture gets the template exactly.
    """
    if transform not in TRANSFORMS:
        raise ValueError(f"not a screen transform: {transform!r}")
    if transform == "normal" or "</labwc_config>" not in template:
        return template
    block = (
        f"  {_LABWC_MARK}\n"
        "  <libinput>\n"
        '    <device category="touch">\n'
        f"      <calibrationMatrix>{calibration_text(transform)}</calibrationMatrix>\n"
        "    </device>\n"
        "  </libinput>\n"
    )
    head, _, tail = template.rpartition("</labwc_config>")
    return f"{head}{block}</labwc_config>{tail}"


# --- the outputs ---------------------------------------------------------------


def parse_outputs(text: str) -> dict[str, str]:
    """`{output: transform}` for the enabled outputs in `wlr-randr`'s listing.

    The plain listing rather than `--json`: wlr-randr 0.2 (Raspberry Pi OS
    bookworm) has no `--json`. An output line starts in column one; its
    properties are indented under it.
    """
    outputs: dict[str, str] = {}
    name: str | None = None
    enabled = True
    transform = "normal"

    def close() -> None:
        if name and enabled:
            outputs[name] = transform

    for line in text.splitlines():
        if not line.strip():
            continue
        if not line[0].isspace():
            close()
            name, enabled, transform = line.split()[0], True, "normal"
            continue
        key, _, value = line.strip().partition(":")
        value = value.strip()
        if key == "Enabled":
            enabled = value == "yes"
        elif key == "Transform" and value in TRANSFORMS:
            transform = value
    close()
    return outputs


def _write_atomic(path: Path, text: str) -> bool:
    """Write, or leave the old file: a power cut mid-write must not leave a
    half config for the kiosk's next start."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{path.name}.tmp")
        temp.write_text(text)
        os.chmod(temp, 0o644)
        temp.replace(path)
        return True
    except OSError as exc:
        log.warning("display_write_failed", path=str(path), error=str(exc))
        return False


class Rotation:
    """The agent's hand on which way up the picture is."""

    def __init__(
        self,
        state_dir: Path,
        *,
        environ: dict[str, str] | None = None,
        run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        which: Callable[[str], str | None] = shutil.which,
        proc: Path = Path("/proc"),
        input_devices: Path = Path("/proc/bus/input/devices"),
        labwc_template: Path = LABWC_TEMPLATE,
        kill: Callable[[int, int], None] = os.kill,
        monotonic: Callable[[], float] = time.monotonic,
        uid: int | None = None,
    ) -> None:
        self.dir = Path(state_dir) / "display"
        self._environ = dict(environ if environ is not None else os.environ)
        self._run = run
        self._which = which
        self._proc = proc
        self._input_devices = input_devices
        self._labwc_template = labwc_template
        self._kill = kill
        self._monotonic = monotonic
        self._uid = os.getuid() if uid is None else uid
        self._checked_at = float("-inf")
        self._drifting = False
        # A directive (the listener thread) and the tick (the main loop) both
        # come here; one at a time, so their wlr-randr calls cannot interleave.
        self._lock = threading.RLock()
        #: What the admin asked for; None is "not set": whatever the install
        #: (or a person) set stays, and nothing is checked.
        self.wanted: str | None = self._load()
        #: What the output said at the last read; None before one, or with
        #: nothing to read.
        self.current: str | None = None

    # --- files ---------------------------------------------------------------

    @property
    def kanshi_path(self) -> Path:
        return self.dir / "kanshi"

    @property
    def labwc_dir(self) -> Path:
        return self.dir / "labwc"

    @property
    def _state_path(self) -> Path:
        return self.dir / "rotation.json"

    def _load(self) -> str | None:
        try:
            value = json.loads(self._state_path.read_text()).get("transform")
        except (OSError, ValueError, AttributeError):
            return None
        return value if value in TRANSFORMS else None

    def _save(self) -> None:
        _write_atomic(self._state_path, json.dumps({"transform": self.wanted}))

    # --- the compositor --------------------------------------------------------

    def _processes(self, name: str) -> list[tuple[int, list[str]]]:
        """This user's processes called `name`, with their argv."""
        found = []
        try:
            entries = list(self._proc.iterdir())
        except OSError:
            return found
        for entry in entries:
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid != self._uid:
                    continue
                argv = (entry / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            argv = [part.decode("utf-8", "replace") for part in argv if part]
            if argv and os.path.basename(argv[0]) == name:
                found.append((int(entry.name), argv))
        return found

    def compositor(self) -> tuple[str, list[str]] | None:
        """The Homeframe kiosk's compositor, when this user runs it.

        Recognized by name and by its command line naming the kiosk (labwc's
        config under /etc/hadash-kiosk or ours, cage's browser profile under
        /var/lib/hadash-kiosk): a desktop's own labwc, on a Pi installed
        beside a desktop, is the desktop's to turn.
        """
        for name in _KIOSK_COMPOSITORS:
            for _pid, argv in self._processes(name):
                if any("hadash" in part for part in argv[1:]):
                    return name, argv
        return None

    def _wayland_env(self) -> dict[str, str] | None:
        runtime = self._environ.get("XDG_RUNTIME_DIR", "")
        if not runtime:
            return None
        display = self._environ.get("WAYLAND_DISPLAY", "")
        if not display:
            try:
                sockets = sorted(
                    p.name for p in Path(runtime).glob("wayland-*") if not p.name.endswith(".lock")
                )
            except OSError:
                sockets = []
            display = sockets[0] if sockets else "wayland-0"
        return {**self._environ, "XDG_RUNTIME_DIR": runtime, "WAYLAND_DISPLAY": display}

    def why_not(self) -> str | None:
        """Why this screen cannot be turned from here, in words; None when it can."""
        if self.compositor() is None:
            return "no-kiosk-compositor"
        if self._which("wlr-randr") is None:
            return "no-wlr-randr"
        if self._wayland_env() is None:
            return "no-wayland"
        return None

    @property
    def can_rotate(self) -> bool:
        return self.why_not() is None

    def outputs(self) -> dict[str, str] | None:
        """The enabled outputs and their transforms, or None when unreadable."""
        env = self._wayland_env()
        if env is None or self._which("wlr-randr") is None:
            return None
        try:
            done = self._run(
                ["wlr-randr"], env=env, capture_output=True, text=True, timeout=5, check=False
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.debug("wlr_randr_failed", error=str(exc))
            return None
        if done.returncode != 0:
            log.debug("wlr_randr_failed", code=done.returncode, error=(done.stderr or "")[:200])
            return None
        return parse_outputs(done.stdout or "")

    def _turn(self, output: str, transform: str) -> bool:
        env = self._wayland_env()
        if env is None:
            return False
        try:
            done = self._run(
                ["wlr-randr", "--output", output, "--transform", transform],
                env=env, capture_output=True, text=True, timeout=5, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("display_turn_failed", output=output, error=str(exc))
            return False
        if done.returncode != 0:
            log.warning("display_turn_failed", output=output, transform=transform,
                        error=(done.stderr or "")[:200])
            return False
        return True

    def _reload(self, name: str, flag: str, path: Path) -> int:
        """SIGHUP this user's `name` processes started with `flag path`
        (kanshi's -c, labwc's -C): they read their config again. Another
        config's process is left alone."""
        told = 0
        for pid, argv in self._processes(name):
            for i, part in enumerate(argv[:-1]):
                if part == flag and os.path.realpath(argv[i + 1]) == os.path.realpath(path):
                    try:
                        self._kill(pid, signal.SIGHUP)
                        told += 1
                    except OSError as exc:
                        log.debug("display_reload_failed", process=name, error=str(exc))
                    break
        return told

    def touch_follows(self) -> bool | None:
        """Whether a tap follows the picture: None with no touchscreen, True
        when labwc reads the calibration this module writes."""
        try:
            table = self._input_devices.read_text()
        except OSError:
            table = ""
        if not any(is_touchscreen(device) for device in parse_input_devices(table)):
            return None
        found = self.compositor()
        if found is None or found[0] != "labwc":
            return False
        argv = found[1]
        for i, part in enumerate(argv[:-1]):
            if part == "-C":
                return os.path.realpath(argv[i + 1]) == os.path.realpath(self.labwc_dir)
        return False

    def _sync_touch(self, transform: str) -> None:
        """Write labwc's config for `transform` when it differs, and tell labwc."""
        try:
            template = self._labwc_template.read_text()
        except OSError:
            return
        wanted = labwc_config(template, transform)
        path = self.labwc_dir / "rc.xml"
        try:
            if path.read_text() == wanted:
                return
        except OSError:
            pass
        if _write_atomic(path, wanted):
            self._reload("labwc", "-C", self.labwc_dir)

    # --- what the agent calls ---------------------------------------------------

    def set(self, transform: str | None) -> str:
        """The admin's setting arrived (config, report reply or directive).

        None means not set: nothing changes on the glass, and nothing is
        checked from now on. Returns what happened, for the log.
        """
        if transform is not None and transform not in TRANSFORMS:
            log.warning("display_transform_refused", transform=str(transform)[:32])
            return "refused"
        with self._lock:
            return self._set(transform)

    def _set(self, transform: str | None) -> str:
        if transform == self.wanted:
            return "unchanged"
        self.wanted = transform
        self._save()
        if transform is None:
            log.info("display_rotation_released")
            return "released"
        _write_atomic(self.kanshi_path, kanshi_config(transform))
        self._reload("kanshi", "-c", self.kanshi_path)
        outcome = self.check(force=True)
        log.info("display_rotation_set", transform=transform, outcome=outcome)
        return outcome

    def check(self, *, force: bool = False) -> str:
        """Read the outputs back and turn any that is not as asked.

        Throttled to every `CHECK_EVERY_SECONDS` unless `force` (a change, a
        wake). Also keeps labwc's touch calibration on the picture's actual
        transform, whoever set it.
        """
        with self._lock:
            now = self._monotonic()
            if not force and now - self._checked_at < CHECK_EVERY_SECONDS:
                return "throttled"
            self._checked_at = now
            return self._check(force=force)

    def _check(self, *, force: bool) -> str:
        if self.compositor() is None:
            return "no-kiosk-compositor"
        outputs = self.outputs()
        if not outputs:
            return "no-outputs"
        turned = 0
        if self.wanted is not None:
            for output, transform in outputs.items():
                if transform != self.wanted and self._turn(output, self.wanted):
                    outputs[output] = self.wanted
                    turned += 1
        self.current = next(iter(outputs.values()))
        self._sync_touch(self.current)
        if turned and not force:
            # Put back behind our back: a kanshi from before (its config in
            # /etc), or an output that came back. Once per episode.
            if not self._drifting:
                log.warning("display_rotation_restored", transform=self.wanted, outputs=turned)
            self._drifting = True
        elif not turned:
            self._drifting = False
        return "turned" if turned else "as-asked" if self.wanted else "not-set"

    def report(self) -> dict:
        """The report's display fields."""
        reason = self.why_not()
        return {
            "display_transform": self.current,
            "rotate_ok": reason is None,
            "rotate_why_not": reason,
            "touch_follows": self.touch_follows(),
        }
