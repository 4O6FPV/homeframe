"""Real backlight control — FR-P-2.

The requirement is unusually specific about what does *not* count: "Measured:
panel backlight off (not a black div)". That rules out the whole approach
`wallpanel` takes, and it is why this runs on the Pi rather than in the browser.

Three mechanisms, tried in order of how real they are:

1. **sysfs backlight** (`/sys/class/backlight/*/bl_power`) — the actual panel
   power rail. True black, and the panel draws materially less. This is what the
   official 7" DSI display and most DSI/DPI panels expose.
2. **sysfs brightness = 0** — for panels whose driver has no `bl_power`. Not
   quite as good (the backlight may still be biased on) but still a hardware
   change, not a pixel one.
3. **DPMS / display power off** via a compositor command — HDMI panels have no
   backlight node at all, so this is the only lever. It blanks the output, and
   on most monitors that does cut the backlight.

An HDMI or DisplayPort monitor that takes its brightness over the cable
(DDC/CI, ddc.py, #59) is dimmed that way: its power is still mechanism 3 (and,
where the screen's setting asks for it, the monitor's own power mode over the
cable as well, #246), and the report calls the pair `ddc`.

Detection happens once at startup and is *reported*, because "which mechanism is
this panel actually using" is the first question when someone says the screen
did not go dark.
"""

from __future__ import annotations

import errno
import glob
import json
import os
import shutil
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

SYSFS_BACKLIGHT = Path("/sys/class/backlight")

# bl_power follows the FB_BLANK convention: 0 is unblanked, 4 is powered down.
BL_POWER_ON = 0
BL_POWER_OFF = 4

#: How long a caller waits for a sysfs write before it carries on without it.
#: A healthy write returns in microseconds. One display's controller answered
#: every brightness write with ETIMEDOUT after 35-40 s (#189): on the agent's
#: main thread that was over a minute with no report, no directive served and
#: no watchdog pet, for every change of screen state.
WRITE_DEADLINE_S = 2.0

#: Writes that failed in a row before this backlight is called unreliable.
#: From then on it is not dimmed or switched off through sysfs any more: it is
#: asked to be lit, at full brightness, and left there. A wall that cannot dim
#: is a nuisance; a wall that is black is broken.
UNRELIABLE_AFTER = 3

#: The wait before each retry of a state that was not reached; the last one
#: repeats.
RETRY_DELAYS_S = (2.0, 5.0, 15.0, 30.0, 60.0)

#: A level that is walked to (the brightness directive's `ramp_ms`, a level
#: that follows the room, #247): the shortest wait between two steps, the most
#: steps one walk makes, and the longest a walk lasts.
RAMP_STEP_S = 0.1
RAMP_MAX_STEPS = 30
RAMP_MAX_S = 30.0


def _write_text(path: Path, text: str) -> None:
    path.write_text(text)


def raw_brightness(max_brightness: int, percent: int) -> int:
    """`percent` of `max_brightness`, and never 0 for a percent above 0.

    Drivers count to 255, or to 31: 1% of 31 rounds to 0, which is the
    backlight off under a screen that is meant to be dimmed, not dark.
    """
    percent = max(0, min(100, int(percent)))
    if percent == 0:
        return 0
    return max(1, round(max_brightness * percent / 100))


def ramp_levels(start: int, target: int, max_brightness: int, steps: int) -> list[int]:
    """The percents to write on the way from `start` to `target`, the last of
    them `target`, in at most `steps` writes.

    No step that would write the value the one before it wrote: on a driver
    that counts to 31, two percents apart are often the same raw level, and a
    write is not free on every display (#189).
    """
    start, target = max(1, min(100, int(start))), max(1, min(100, int(target)))
    steps = max(1, min(int(steps), abs(target - start)))
    levels: list[int] = []
    written = raw_brightness(max_brightness, start)
    for index in range(1, steps + 1):
        level = round(start + (target - start) * index / steps)
        raw = raw_brightness(max_brightness, level)
        if raw == written and index != steps:
            continue
        levels.append(level)
        written = raw
    return levels


DRM_CONNECTORS = "/sys/class/drm/*/dpms"


def display_state(pattern: str = DRM_CONNECTORS) -> str | None:
    """What the kernel says the display is doing: "On", "Off", or None.

    This is the difference between claiming FR-P-2 and demonstrating it. A DPMS
    command exiting 0 proves the binary ran, nothing more — `vcgencmd
    display_power 0` on a Pi 5 exits 0 having done nothing at all. The DRM
    connector's dpms attribute is the kernel's own view of the output, so it
    can contradict a command that thinks it succeeded.

    Still not a power measurement: the monitor decides whether standby means
    backlight off. But "the kernel powered the output down" is a far stronger
    claim than "the command returned".
    """
    states = set()
    for path in sorted(glob.glob(pattern)):
        try:
            value = Path(path).read_text().strip()
        except OSError:
            continue
        # Disconnected outputs read "Off" forever and would mask a failure.
        status_path = Path(path).parent / "status"
        try:
            if status_path.read_text().strip() != "connected":
                continue
        except OSError:
            continue
        states.add(value)
    if not states:
        return None
    # Any connected output still on means the panel is not dark.
    return "On" if "On" in states else states.pop()


@dataclass(frozen=True)
class DpmsPair:
    """The two argvs for turning a display off and on, plus any env they need.

    Stored as a *pair* rather than one argv with a "{state}" placeholder,
    because the state tokens differ per tool: vcgencmd wants 1/0, wlopm wants
    --on/--off, xset wants on/off. A single template forces a per-tool mapping,
    and a wrong mapping produces `vcgencmd display_power on`.
    """

    on: list[str]
    off: list[str]
    # xset needs DISPLAY and XAUTHORITY; wlopm needs WAYLAND_DISPLAY. The agent
    # may not share the kiosk's session, so these travel with the command.
    env: dict[str, str] = field(default_factory=dict)
    name: str = ""

    def argv(self, turning_on: bool) -> list[str]:
        return list(self.on if turning_on else self.off)

    @classmethod
    def from_template(cls, template: list[str], env: dict[str, str] | None = None) -> DpmsPair:
        """Build a pair from the config's `{state}` form, where on/off are the
        literal words — which is what a human writing TOML expects."""
        return cls(
            on=[part.replace("{state}", "on") for part in template],
            off=[part.replace("{state}", "off") for part in template],
            env=env or {},
            name="configured",
        )


def default_candidates(environ: dict[str, str] | None = None) -> list[DpmsPair]:
    """DPMS commands to try, best first for the detected display stack.

    Ordering is by *stack*, not by which binary happens to be installed. A Pi
    running X11 has wlopm on disk and no Wayland to point it at; a Pi 5 has
    vcgencmd on disk and no `display_power` command behind it. Presence proves
    nothing, which is why this list is a set of things to *try* rather than a
    choice already made.
    """
    environ = dict(environ if environ is not None else os.environ)
    display = environ.get("DISPLAY", ":0")
    xauthority = environ.get("XAUTHORITY", "")
    wayland = environ.get("WAYLAND_DISPLAY", "wayland-0")
    runtime_dir = environ.get("XDG_RUNTIME_DIR", "")

    x_env = {"DISPLAY": display}
    if xauthority:
        x_env["XAUTHORITY"] = xauthority
    wl_env = {"WAYLAND_DISPLAY": wayland}
    if runtime_dir:
        wl_env["XDG_RUNTIME_DIR"] = runtime_dir

    return [
        # `force` is used rather than relying on the DPMS timers, and it works
        # even when a kiosk launcher has run `xset -dpms` to stop the screen
        # blanking on its own — which they all do.
        DpmsPair(
            on=["xset", "dpms", "force", "on"],
            off=["xset", "dpms", "force", "off"],
            env=x_env,
            name="xset",
        ),
        DpmsPair(
            on=["wlopm", "--on", "*"],
            off=["wlopm", "--off", "*"],
            env=wl_env,
            name="wlopm",
        ),
        # Last, not first: present on every Pi, functional on fewer. On a Pi 5
        # it exits 0 with "Command not registered" and changes nothing.
        DpmsPair(
            on=["vcgencmd", "display_power", "1"],
            off=["vcgencmd", "display_power", "0"],
            name="vcgencmd",
        ),
    ]


#: Wayland compositors this fleet could plausibly run. Matched against
#: /proc/*/comm, which is the compositor's own name for itself.
_WAYLAND_COMPOSITORS = frozenset(
    {"cage", "sway", "weston", "wayfire", "labwc", "hyprland", "mutter"}
)


def wayland_compositor(proc: Path = Path("/proc")) -> str | None:
    """The running Wayland compositor's name, or None on an X (or headless) box.

    Read from /proc rather than the agent's own environment: the service units
    ship X-topology variables (DISPLAY=:0) even on cage panels, so the
    environment describes the install script's guess, not the display stack
    that is actually up. A filesystem scan costs microseconds against a tick
    that already shells out, and needs no privileges the agent lacks.
    """
    try:
        entries = list(proc.iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text().strip()
        except OSError:
            continue
        if comm in _WAYLAND_COMPOSITORS:
            return comm
    return None


#: Where the backlights whose controller did not answer a write are kept (in
#: the agent's state directory), so they are left alone from the next start on.
UNANSWERED_FILE = "backlight-unanswered.json"


def unanswered(memory: Path | None) -> set[str]:
    """The backlight devices (their sysfs names) a write to which once timed
    out on this screen.

    One display's controller (#189, a 5" DSI panel the Pi takes for the
    official 7" one) answers a write with ETIMEDOUT, and after it its touch
    chip, on the same I2C bus, reports touches nobody made until the power is
    cut. Every further write is another such jab, so a backlight that has
    timed out once is not written to again: not on this start (it is only
    asked to be lit, see `UNRELIABLE_AFTER`) and not on any later one, where
    it is not opened at all and the screen is left lit."""
    if memory is None:
        return set()
    try:
        names = json.loads(memory.read_text())
    except (OSError, ValueError):
        return set()
    return {name for name in names if isinstance(name, str)} if isinstance(names, list) else set()


def remember_unanswered(memory: Path | None, name: str) -> None:
    if memory is None or name in unanswered(memory):
        return
    try:
        temp = memory.with_name(f".{memory.name}.{os.getpid()}")
        temp.write_text(json.dumps(sorted({*unanswered(memory), name})))
        os.replace(temp, memory)
    except OSError as exc:
        log.warning("backlight_unanswered_not_kept", error=str(exc))


def forget_unanswered(memory: Path | None) -> None:
    """The admin said "control it": what was remembered goes, so this start
    and every later one opens the backlight again."""
    if memory is None:
        return
    try:
        memory.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.warning("backlight_unanswered_not_forgotten", error=str(exc))


#: The admin's word on this screen's backlight (the server's
#: `backlight_control`, served as `screen.backlight`):
#:
#: - `auto`: controlled, until a write to it times out (`unanswered`);
#: - `leave`: never opened, exactly as if a write had timed out: the screen
#:   stays lit and rests on a black page;
#: - `control`: controlled whatever was remembered, and the memory is cleared.
AUTO, LEAVE, CONTROL = "auto", "leave", "control"
MODES = (AUTO, LEAVE, CONTROL)
#: Where the last served word is kept (the agent's state directory): it is
#: read at the agent's start, before the server has been reached, so a screen
#: set to "leave" is not written to once in the seconds before the first reply.
MODE_FILE = "backlight-mode.json"


def kept_mode(state_dir: Path | None) -> str:
    if state_dir is None:
        return AUTO
    try:
        mode = json.loads((state_dir / MODE_FILE).read_text()).get("mode")
    except (OSError, ValueError, AttributeError):
        return AUTO
    return mode if mode in MODES else AUTO


def keep_mode(state_dir: Path | None, mode: str) -> None:
    if state_dir is None or mode not in MODES:
        return
    path = state_dir / MODE_FILE
    try:
        if mode == AUTO:
            # No file for the default, as on a screen that was never told.
            path.unlink(missing_ok=True)
            return
        temp = path.with_name(f".{path.name}.{os.getpid()}")
        temp.write_text(json.dumps({"mode": mode}) + "\n")
        os.replace(temp, path)
    except OSError as exc:
        log.warning("backlight_mode_not_kept", error=str(exc))


class Mechanism(str, Enum):
    BL_POWER = "bl_power"
    BRIGHTNESS = "brightness"
    DPMS = "dpms"
    NONE = "none"
    #: Reported, never chosen at construction: an HDMI or DisplayPort monitor
    #: whose brightness is set over its cable (ddc.py), its power by DPMS.
    DDC = "ddc"


@dataclass
class BacklightDevice:
    path: Path
    max_brightness: int
    has_bl_power: bool


def discover(root: Path = SYSFS_BACKLIGHT) -> BacklightDevice | None:
    """Find the panel's backlight device, if it has one.

    Takes the first entry in a sorted listing rather than a random one: with two
    devices present the choice must at least be *stable* across reboots, or the
    panel that dims will change from boot to boot.
    """
    if not root.is_dir():
        return None
    for entry in sorted(root.iterdir()):
        max_file = entry / "max_brightness"
        if not max_file.is_file():
            continue
        try:
            max_brightness = int(max_file.read_text().strip())
        except (OSError, ValueError):
            continue
        if max_brightness <= 0:
            continue
        return BacklightDevice(
            path=entry,
            max_brightness=max_brightness,
            has_bl_power=(entry / "bl_power").is_file(),
        )
    return None


class BacklightController:
    """Screen power and brightness, with the mechanism chosen at construction."""

    def __init__(
        self,
        device: BacklightDevice | None = None,
        *,
        dpms_command: list[str] | DpmsPair | None = None,
        runner=subprocess.run,
        state_reader=display_state,
        compositor_probe: Callable[[], str | None] | None = None,
        sysfs_write: Callable[[Path, str], None] = _write_text,
        write_deadline: float = WRITE_DEADLINE_S,
        retry_delays: tuple[float, ...] = RETRY_DELAYS_S,
        ramp_step: float = RAMP_STEP_S,
        monotonic: Callable[[], float] = time.monotonic,
        memory: Path | None = None,
        leave_lit: bool = False,
        ddc=None,
    ) -> None:
        self._device = device
        # The monitor's own brightness over its cable (ddc.DdcMonitor), for a
        # display with no backlight device. Never beside one, and never on a
        # display that is left alone.
        self._ddc = ddc if device is None and not leave_lit else None
        # Where a write that timed out is remembered (`unanswered`).
        self._memory = memory
        # The sysfs writer (see `_request`): one thread, the latest wanted
        # state, a short wait for the caller.
        self._sysfs_write = sysfs_write
        self._write_deadline = write_deadline
        self._retry_delays = retry_delays or RETRY_DELAYS_S
        self._monotonic = monotonic
        self._cond = threading.Condition()
        self._writer: threading.Thread | None = None
        self._closed = False
        self._asked = 0  # requests made
        self._done = 0  # the newest request the writer has finished with
        self._done_ok = False
        self._busy_since: float | None = None
        self._retry_at: float | None = None
        self._failures = 0
        self._unreliable = False
        self._held_lit = False
        # Whether this display's backlight did not answer a write: once
        # before this start (`leave_lit`), or on this one (`_write`).
        self._unanswered = leave_lit
        # Whether the last pass of the writer left the device somewhere
        # unknown (see `state_unknown`).
        self._unknown = False
        self._slow_logged = False
        #: The last few write errors, newest last, for the log and the tests.
        self.write_errors: deque[str] = deque(maxlen=5)
        # Resolved here rather than in the signature so a test that patches
        # the module's `wayland_compositor` is patching the one that runs.
        self._compositor_probe = compositor_probe or wayland_compositor
        self._compositor_logged = False
        self._xset_distrust_logged = False
        if isinstance(dpms_command, list) and dpms_command:
            # An explicit config entry is used alone: the operator said what
            # works, and quietly trying something else makes the setting a
            # suggestion rather than a setting.
            self._candidates = [DpmsPair.from_template(dpms_command)]
        elif isinstance(dpms_command, DpmsPair):
            self._candidates = [dpms_command]
        elif device is None:
            # No backlight node at all — HDMI. DPMS is not a fallback here, it
            # is the only mechanism. Filtered by what is actually installed so
            # that "this panel cannot go dark" stays a knowable state at
            # startup rather than a surprise the first night.
            self._candidates = [
                pair for pair in default_candidates() if shutil.which(pair.on[0])
            ]
        else:
            self._candidates = []
        if leave_lit:
            # A display whose backlight once did not answer (`unanswered`):
            # nothing switches it off, not the output's power either, which
            # on such a panel goes through the same controller.
            self._candidates = []
        self._dpms: DpmsPair | None = None
        self._state_reader = state_reader
        self._runner = runner
        # Cached rather than read back: the sysfs value does not survive a
        # power-off round trip on every driver (some report 0 while off), and
        # restoring the user's chosen level on wake matters more than reporting
        # the hardware's momentary truth.
        self._brightness_percent = 100
        self._on = True
        # A level being walked to (`set_brightness` with `ramp_ms`): the step
        # the writer drives in place of `_brightness_percent`, which is where
        # the walk ends. `_ramp_gen` moves on with every newer wish (a level,
        # a power change, a write that failed), and a walk whose number is
        # stale ends without another write.
        self._ramp_step = max(0.001, ramp_step)
        self._ramp_level: int | None = None
        self._ramp_gen = 0
        # A walk ended while its step was still in the driver: when that
        # write comes back good, the writer goes on to the wanted level.
        self._settle = False
        self._ramper: threading.Thread | None = None
        # Whether software can actually change this display's power. None until
        # the first real attempt, True after a verified success, False once
        # every candidate has failed against the kernel's own DRM state. The
        # bedroom ran for weeks logging the same ERROR on every wake: cage
        # implements no wlr-output-power-management, there is no X, vcgencmd is
        # unregistered on the KMS driver, and the monitor speaks no CEC — so
        # the failure was permanent, structural, and worth saying exactly once
        # (and reporting to the server, which is the fix's other half).
        self._power_ok: bool | None = None

        if device is None:
            self.mechanism = Mechanism.DPMS if self._candidates else Mechanism.NONE
        elif device.has_bl_power:
            self.mechanism = Mechanism.BL_POWER
        else:
            self.mechanism = Mechanism.BRIGHTNESS

        if self.mechanism is Mechanism.NONE:
            # Loud, because a panel that silently cannot go dark will be blamed
            # on the automation for weeks.
            log.warning(
                "no_backlight_mechanism",
                hint="no /sys/class/backlight device and no DPMS candidate; "
                "switch.<panel>_screen will report state but change nothing",
            )
        else:
            log.info(
                "backlight_mechanism",
                mechanism=self.mechanism.value,
                candidates=[pair.name for pair in self._candidates] or None,
                caveat=(
                    "DPMS cuts the video signal; whether the monitor's backlight "
                    "follows is up to the monitor (FR-P-2)"
                    if self.mechanism is Mechanism.DPMS
                    else None
                ),
            )

    # --- state ------------------------------------------------------------

    @property
    def is_on(self) -> bool:
        return self._on

    def observed_off(self) -> bool:
        """Whether the *kernel* says the output is down.

        The agent's own `is_on` is a memory of what it last did. This is the
        display's actual state, and the gap between the two is the failure that
        has stranded the kitchen panel three times: X powers the output down on
        its own schedule, nothing tells the agent, and a tap cannot recover it
        because the touchscreen does not reliably reset X's idle timer.

        Nobody can see that gap from inside the agent's own bookkeeping, which
        is why every fix so far has been an assertion made on a transition that
        never came. This is the observation those fixes were missing.

        Returns False when there is nothing readable — a Wayland panel or a
        connector without a `dpms` attribute. Unknown is not "off", and
        treating it as off would have the agent fighting a display that is
        working perfectly.
        """
        return self._state_reader() == "Off" if self._state_reader else False

    @property
    def brightness_percent(self) -> int:
        return self._brightness_percent

    @property
    def reported_mechanism(self) -> str:
        """`mechanism`, or `ddc` while the monitor's brightness is being set
        over its cable: the server draws a dim on the page for a display
        that cannot be dimmed, and must stop when this one can."""
        if self._ddc is not None and self._ddc.usable:
            return Mechanism.DDC.value
        return self.mechanism.value

    @property
    def ddc_status(self) -> str | None:
        """What the monitor said about DDC/CI (ddc.py `STATUSES`). None: not
        asked (a display with a backlight of its own, or one left alone), or
        not known yet."""
        return self._ddc.status if self._ddc is not None else None

    @property
    def ddc_monitors(self) -> list[dict] | None:
        """Each monitor that answers DDC/CI (ddc.py `monitors`): which one,
        its status, its power over the cable. None: none, or not asked."""
        return getattr(self._ddc, "monitors", None) if self._ddc is not None else None

    def set_ddc_power(self, enabled: bool) -> None:
        """The screen's "Monitor standby" setting (ddc.py
        `set_power_enabled`): whether the monitors' power is also switched
        over the cable. Nothing to do for a display with no such monitor."""
        setter = getattr(self._ddc, "set_power_enabled", None)
        if setter is not None:
            setter(bool(enabled))

    @property
    def power_ok(self) -> bool | None:
        """Whether software can actually change this display's power.

        None until the first real attempt (nothing has been proven either
        way), True after a verified success, False once every candidate has
        failed against the kernel's own DRM state. Reported to the server the
        same way touch_ok and cdp_ok are: a panel whose "off" is secretly
        just black pixels is a fact the operator needs, not a log line to
        scroll past.
        """
        return self._power_ok

    @property
    def state_unknown(self) -> bool:
        """Whether the backlight may not be where it was asked to be: the
        last write to it failed, and none has gone through since.

        Not answerable from sysfs. One display (#189) was black while it read
        `brightness=255 actual_brightness=255 bl_power=0`: a write had timed
        out half way, the kernel kept the value it was asked for and the
        hardware never got it. So after a failed write nothing read back is
        believed; the wanted state is written again until a write goes
        through, and until then this says the screen cannot be vouched for.
        """
        return self._unknown

    @property
    def unreliable(self) -> bool:
        """Whether writes to this backlight keep failing (`UNRELIABLE_AFTER`
        in a row). Then it is left lit: no dimming and no switching off
        through it until the agent starts again."""
        return self._unreliable

    @property
    def unanswered(self) -> bool:
        """Whether a write to this display's backlight timed out, now or
        before this start (`unanswered`, the module's): the report says so,
        for the admin to tell the person why the screen is left lit and that
        its touch wants the power cut once."""
        return self._unanswered

    # --- control ----------------------------------------------------------

    def disown_x_blanking(self) -> None:
        """Stop X deciding for itself when the display sleeps.

        Two things managing one screen is how a panel ends up unrecoverable. X's
        DPMS was set to blank at 600 seconds and the screen scheduler goes to
        ambient at 600 seconds, so on a real kitchen panel they fired together:
        the output was genuinely powered down while the agent believed it was
        showing the ambient screen, and a tap did not bring it back — X's idle
        timer is not reliably reset by the touchscreen this panel has.

        A panel you can only recover by pulling its power is the one failure
        this product cannot have, so the agent asserts this itself rather than
        trusting a line in somebody's startup script.

        **It runs on every tick, not only on a wake.** Asserting it on the way
        up was not enough, and the kitchen panel went black a second time
        proving it: the agent believed the screen was already on, so it never
        made the transition that would have re-asserted anything, while X had
        quietly re-armed its own blanking underneath. There was no state change
        to hang the fix on — which is the point. A guarantee that only holds
        when something else happens to change is not a guarantee.

        It is cheap enough to do unconditionally *on an X panel*: three `xset`
        calls that return in single-digit milliseconds, against a tick that
        already shells out to check on the browser.

        **On a Wayland panel it is skipped entirely, and the reason is not
        cost.** The old assumption — "a Wayland panel has no `xset` and does
        not need one" — was half right and the wrong half was expensive: xset
        *is* installed on the cage panels, and cage offers Xwayland on demand
        (`-terminate 10`), so each tick's xset spawned a complete throwaway X
        server that died ten seconds later, just in time for the next tick.
        The kitchen cycled one every ~11 seconds for its entire 3-day uptime —
        constant process churn and ~10k xkbcomp journal lines a day burying
        real kiosk errors — to configure the screensaver of a server that no
        longer existed by the time it mattered. Under a compositor there is no
        persistent X screensaver to disown; the guarantee this method protects
        is X-only. Probed per tick, not at startup, because the compositor
        starts after the agent on some boots.
        """
        compositor = self._compositor_probe() if self._compositor_probe else None
        if compositor:
            if not self._compositor_logged:
                log.info("x_blanking_left_alone", compositor=compositor)
                self._compositor_logged = True
            return
        self._compositor_logged = False
        for argv in (["xset", "s", "off"], ["xset", "s", "noblank"], ["xset", "-dpms"]):
            try:
                self._runner(
                    argv,
                    capture_output=True,
                    timeout=5,
                    check=False,
                    env={**os.environ, **self._x_env()},
                )
            except (OSError, subprocess.SubprocessError) as exc:
                # A Wayland panel has no `xset` and does not need one. Failing
                # to find it is not a reason to refuse to run.
                log.debug("x_blanking_not_disabled", error=str(exc))
                return

    def _x_env(self) -> dict[str, str]:
        env = {"DISPLAY": os.environ.get("DISPLAY", ":0")}
        xauthority = os.environ.get("XAUTHORITY", "")
        if xauthority:
            env["XAUTHORITY"] = xauthority
        return env

    def set_power(self, on: bool) -> bool:
        """Turn the panel on or off. Returns whether the hardware was touched."""
        sysfs = self.mechanism in (Mechanism.BL_POWER, Mechanism.BRIGHTNESS)
        with self._cond:
            # A backlight that cannot be relied on is not switched off: the
            # screen stays lit, and `is_on` says so.
            self._on = on or (sysfs and self._unreliable)
            self._end_ramp()
        if on:
            # Asserted on the way *up*: if anything re-enabled X's own blanking
            # while the screen was off, this is the moment before it could bite.
            self.disown_x_blanking()

        if sysfs:
            return self._request()
        # The monitors' own power over the cable (ddc.py, VCP 0xD6), where
        # the screen's setting asks for it; otherwise this only tells ddc.py
        # whether the screen is lit. An addition to DPMS, in this order: on
        # the way up D6 on is asked for first and DPMS follows without
        # waiting for it; on the way down DPMS goes first, then D6 standby.
        ddc_power = getattr(self._ddc, "power", None)
        if on and ddc_power is not None:
            ddc_power(True)
        done = self._run_dpms(on) if self.mechanism is Mechanism.DPMS else False
        if not on and ddc_power is not None:
            ddc_power(False)
        if on and self._ddc is not None:
            # The level it should wear while lit. Nothing is written when it
            # is there already, and never while the screen is off: a monitor
            # that is asleep does not answer.
            self._ddc.request(self._brightness_percent)
        return done

    def set_brightness(self, percent: int, ramp_ms: int = 0) -> bool:
        """Set brightness 1-100.

        Zero is deliberately not reachable through this path: HA's `number`
        entity going to 0 would leave a screen that is on but invisible, and the
        only way back would be the brightness slider the user cannot see. Off is
        `switch.<panel>_screen`, which has a wake path.

        `ramp_ms` (a level that follows the room, #247): the backlight is
        walked there in small steps over that long rather than jumped (see
        `_plan_ramp` for when it jumps all the same). A newer level, or a
        power change, ends a walk on its way; so does a write that fails or
        is not answered in time, and what follows is what follows any failed
        write (`_request`), toward the level the walk was going to. A monitor
        dimmed over its cable takes a few coarse steps instead (ddc.py).
        """
        percent = max(1, min(100, int(percent)))
        with self._cond:
            shown = self._ramp_level if self._ramp_level is not None else self._brightness_percent
            self._brightness_percent = percent
            self._end_ramp()
            on = self._on
            plan = self._plan_ramp(shown, percent, ramp_ms) if on else None
            walker = None
            if plan:
                walker = self._ramper = threading.Thread(
                    target=self._walk,
                    args=(self._ramp_gen, *plan),
                    name="backlight-ramp",
                    daemon=True,
                )
        if not on:
            # Remembered for the next wake rather than turning the screen on as
            # a side effect of a brightness change.
            return True
        if self._device is None:
            if self._ddc is None:
                return False
            return self._ddc.request(percent, ramp_ms=ramp_ms)
        if walker is not None:
            walker.start()
            return True
        return self._request()

    def _end_ramp(self) -> None:
        """A walk on its way ends here (called under the lock): its next step
        finds its number stale, and the writer drives the wanted level."""
        self._ramp_gen += 1
        self._ramp_level = None
        self._settle = False
        self._cond.notify_all()

    def _plan_ramp(self, shown: int, percent: int, ramp_ms: int) -> tuple[list[int], float] | None:
        """The steps of a walk from `shown` to `percent` and the wait before
        each, or None when the level is jumped to (called under the lock).

        Only a backlight device in good standing is walked: one whose last
        write failed, that is waiting to be written again, that is busy in
        its driver or that is left lit gets the one write it would have got
        without a ramp. A walk is more writes, and on the display that taught
        this module its manners (#189) every write did harm.
        """
        try:
            seconds = min(float(ramp_ms), RAMP_MAX_S * 1000) / 1000
        except (TypeError, ValueError):
            return None
        if seconds <= 0 or self._device is None or self._closed or shown == percent:
            return None
        if (
            self._unreliable
            or self._unanswered
            or self._unknown
            or self._failures
            or self._retry_at is not None
            or self._busy_since is not None
        ):
            return None
        steps = min(RAMP_MAX_STEPS, int(seconds / self._ramp_step))
        levels = ramp_levels(shown, percent, self._device.max_brightness, steps)
        if len(levels) < 2:
            return None
        return levels, seconds / len(levels)

    def _walk(self, gen: int, levels: list[int], wait: float) -> None:
        """The ramp thread: one step of the walk every `wait` seconds, each
        made by the writer as any other write is. Ends at the first step that
        did not go through; never writes a step twice."""
        for index, level in enumerate(levels):
            last = index == len(levels) - 1
            with self._cond:
                if self._cond.wait_for(lambda: self._closed or gen != self._ramp_gen, wait):
                    return
                # The last step is the wanted level itself, written the
                # ordinary way (the power beside it, where the driver has one).
                self._ramp_level = None if last else level
            if self._request():
                continue
            with self._cond:
                if gen != self._ramp_gen:
                    # The write failed: the writer ended the walk, and writes
                    # the wanted level when its own wait is over.
                    return
                # Not answered in time: the driver is sitting on the write.
                # No step follows it. If it comes back good the writer goes
                # on to the wanted level, once; if it comes back failed, that
                # is a failed write like any other (`_note`).
                self._end_ramp()
                stuck = self._busy_since is not None
                self._settle = stuck and not last
            log.warning("backlight_ramp_stopped", at=level, to=levels[-1])
            if not stuck and not last:
                # It came back, good, in the moment between: the wanted level.
                self._request()
            return

    def close(self) -> None:
        """Stop the sysfs writer (a retry it was waiting to make is dropped)."""
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        if self._ddc is not None:
            self._ddc.close()

    # --- mechanisms -------------------------------------------------------

    def _request(self) -> bool:
        """Ask for the wanted state (`_on`, `_brightness_percent`) on the
        backlight device, and wait a moment for it.

        The write itself is made by one writer thread, never by the caller: a
        write to sysfs is a call into the display's driver, and it can block
        for as long as the driver likes (#189: 35-40 s, then ETIMEDOUT, on
        every write). The callers are the agent's main loop, the directive
        listener and the touch watcher, and none of them may wait that long.
        So a caller waits `write_deadline` at most, and not at all behind a
        write that has already taken longer; the writer carries on, always
        toward the newest wanted state, and writes it again
        (`RETRY_DELAYS_S`, the last delay repeating for as long as it takes)
        when a write failed: a write that failed leaves the hardware in a
        state nobody knows, whatever sysfs reads afterwards.

        True when every write went through within the wait.
        """
        with self._cond:
            if self._closed:
                return False
            self._asked += 1
            mine = self._asked
            if self._writer is None:
                self._writer = threading.Thread(
                    target=self._write_until_idle, name="backlight", daemon=True
                )
                self._writer.start()
            self._cond.notify_all()
            now = self._monotonic()
            deadline = now + self._write_deadline
            if self._busy_since is not None and now - self._busy_since >= self._write_deadline:
                # A write is stuck in the driver: nothing is gained by waiting
                # behind it. The writer takes this request when it comes back.
                return False
            while self._done < mine:
                remaining = deadline - self._monotonic()
                if remaining <= 0 or self._closed:
                    if not self._slow_logged:
                        self._slow_logged = True
                        log.warning(
                            "backlight_write_slow",
                            waited=self._write_deadline,
                            hint="the display's driver has not answered; the agent "
                            "carries on and the write is finished in the background",
                        )
                    return False
                self._cond.wait(remaining)
            return self._done_ok

    def _write_until_idle(self) -> None:
        """The writer thread: drive the newest wanted state, retry what was
        not reached, and end when there is nothing left to do."""
        while True:
            with self._cond:
                while not self._closed and self._asked == self._done:
                    if self._retry_at is None:
                        self._writer = None
                        return
                    wait = self._retry_at - self._monotonic()
                    if wait <= 0:
                        break
                    self._cond.wait(wait)
                if self._closed:
                    self._writer = None
                    return
                taken = self._asked
                self._retry_at = None
                unreliable = self._unreliable
                if unreliable:
                    # Not dimmed and not switched off any more: lit, and full.
                    on, percent = True, 100
                else:
                    on, percent = self._on, self._brightness_percent
                # One step of a walk (`set_brightness`): the level alone.
                stepping = on and not unreliable and self._ramp_level is not None
                if stepping:
                    percent = self._ramp_level
                if unreliable and self._held_lit:
                    # Already read back lit. Left alone: every further write
                    # is one more chance to end up dark.
                    self._done, self._done_ok = taken, False
                    self._cond.notify_all()
                    continue
                self._busy_since = self._monotonic()
            try:
                ok = self._step(percent) if stepping else self._drive(on, percent)
            except Exception as exc:  # noqa: BLE001 - the writer must outlive it
                log.error("backlight_writer_failed", error=str(exc))
                ok = False
            with self._cond:
                self._busy_since = None
                if not ok and (stepping or self._ramp_level is not None):
                    # A write failed under a walk: the walk ends, and what is
                    # written again after the wait is the wanted level.
                    log.warning("backlight_ramp_stopped", at=percent, to=self._brightness_percent)
                    self._end_ramp()
                settle, self._settle = self._settle, False
                if settle and ok and self._asked == taken:
                    self._asked += 1
                self._note(ok, on=on, unreliable=unreliable)
                self._done, self._done_ok = max(self._done, taken), ok and not unreliable
                self._cond.notify_all()

    def _note(self, ok: bool, *, on: bool, unreliable: bool) -> None:
        """Keep count after one pass of the writer (called under the lock)."""
        self._unknown = not ok
        if ok:
            self._failures = 0
            self._slow_logged = False
            if unreliable:
                self._held_lit = True
                log.warning("backlight_left_lit", path=str(self._device.path))
            else:
                self._power_ok = True
            return
        # Before the count says "unreliable": the server should not be told
        # this display is under control while it may be dark.
        self._power_ok = False
        self._failures += 1
        delay = self._retry_delays[min(self._failures, len(self._retry_delays)) - 1]
        self._retry_at = self._monotonic() + delay
        if self._failures >= UNRELIABLE_AFTER and not self._unreliable:
            self._unreliable = True
            self._power_ok = False
            # The screen is lit from here on, and everything that reads
            # `is_on` (the report, the watchdog's glass rung) is told so.
            self._on = True
            log.error(
                "backlight_unreliable",
                path=str(self._device.path),
                failures=self._failures,
                errors=list(self.write_errors),
                hint="writes to this display's backlight keep failing, so it is "
                "no longer dimmed or switched off: it is asked to be lit at full "
                "brightness and left there. Check the display's cable and power; "
                "`sudo hadash-doctor` shows the readings.",
            )

    def _drive(self, on: bool, percent: int) -> bool:
        """Write one wanted state to the device. True when every write went
        through, and nothing read back says otherwise.

        The reading back can only ever say "no": a driver keeps the value it
        was asked for even when the hardware never took it, so "reads on" is
        proof of nothing (`state_unknown`), while "reads off" after an "on"
        is worth one more write."""
        if on and self._already(percent):
            return True
        if self.mechanism is Mechanism.BL_POWER:
            if not on:
                return self._write("bl_power", BL_POWER_OFF) and self._reads_off()
            power = self._write("bl_power", BL_POWER_ON)
            # bl_power alone does not restore the level on every driver. And
            # the level is written whatever the power write said: when "on" is
            # wanted, each of the two is worth having on its own.
            level = self._write_brightness(percent)
            return power and level and self._reads_lit()
        if not on:
            return self._write_brightness(0) and self._reads_off()
        return self._write_brightness(percent) and self._reads_lit()

    def _step(self, percent: int) -> bool:
        """One step of a walk on a lit backlight: the level, and nothing
        else. The power is not written again at every step."""
        return self._write_brightness(percent) and self._reads_lit()

    def _already(self, percent: int) -> bool:
        """Whether the backlight reads on and at the wanted level already, so
        nothing needs writing: the usual case at the agent's start (the
        kernel lights the display at boot), and a write is not free on every
        display (#189). Never after a write that failed: then nothing read
        back is believed (`state_unknown`) and the state is written again."""
        if self._device is None or self._unknown or self._failures:
            return False
        if self.mechanism is Mechanism.BL_POWER and self._read_int("bl_power") != BL_POWER_ON:
            return False
        wanted = raw_brightness(self._device.max_brightness, percent)
        return self._read_int("brightness") == wanted and self._level() == wanted

    def _read_int(self, name: str) -> int | None:
        if self._device is None:
            return None
        try:
            return int((self._device.path / name).read_text().strip())
        except (OSError, ValueError):
            return None

    def _level(self) -> int | None:
        """The driver's own reading where it has one, else the last value
        written."""
        level = self._read_int("actual_brightness")
        return self._read_int("brightness") if level is None else level

    def _reads_lit(self) -> bool:
        """Whether what was just written reads back as off, which fails the
        pass. Reading back as on is not evidence (see `_drive`), and a
        reading that cannot be made is not a failure."""
        power = self._read_int("bl_power") if self.mechanism is Mechanism.BL_POWER else None
        level = self._level()
        lit = power in (None, BL_POWER_ON) and level != 0
        if not lit:
            self.write_errors.append(f"read back dark: bl_power={power} brightness={level}")
            log.error(
                "backlight_not_lit",
                path=str(self._device.path),
                bl_power=power,
                brightness=level,
                hint="the writes were accepted and the backlight still reads off",
            )
        return lit

    def _reads_off(self) -> bool:
        if self.mechanism is Mechanism.BL_POWER:
            power = self._read_int("bl_power")
            return power is None or power != BL_POWER_ON
        level = self._read_int("brightness")
        return level is None or level == 0

    def _write_brightness(self, percent: int) -> bool:
        if self._device is None:
            return False
        return self._write("brightness", raw_brightness(self._device.max_brightness, percent))

    def _write(self, name: str, value: int) -> bool:
        if self._device is None:
            return False
        target = self._device.path / name
        started = self._monotonic()
        try:
            self._sysfs_write(target, f"{value}\n")
            return True
        except OSError as exc:
            # A permissions problem is fixed by the udev rule the installer
            # ships; a timeout is the display's controller not answering. So
            # say which file, and how long the driver took to say no.
            self.write_errors.append(f"{name}: {exc}")
            if exc.errno == errno.ETIMEDOUT:
                self._unanswered = True
                remember_unanswered(self._memory, self._device.path.name)
            log.error(
                "backlight_write_failed",
                path=str(target),
                error=str(exc),
                took=round(self._monotonic() - started, 1),
            )
            return False

    def _run_dpms(self, on: bool) -> bool:
        """Run the DPMS command and *verify the display actually changed*.

        Presence of a binary proves nothing. `vcgencmd` is on every Pi, and on a
        Pi 5 `vcgencmd display_power 0` returns "Command not registered" having
        changed nothing — a detector that picked it by presence would leave a
        panel that never goes dark and no error anywhere. So the first real
        power change cascades through the candidates until the kernel's own DRM
        state agrees, then remembers which one won.

        Lazy rather than probed at startup, because probing would blank a
        kitchen panel every time the agent restarts, and the answer is only
        needed the first time someone actually asks for the screen off.
        """
        wanted = "On" if on else "Off"

        candidates = self._trusted_candidates()
        if self._dpms is not None and self._dpms not in candidates:
            # The remembered winner has become untrustworthy (a compositor is
            # up and the winner was xset) — forget it rather than let it strand
            # the panel again.
            self._dpms = None

        if self._dpms is not None:
            if self._try(self._dpms, on, wanted):
                self._power_ok = True
                return True
            # The known-good command stopped working: X restarted, or the
            # session was replaced. Re-cascade rather than stay stuck on it.
            log.warning("dpms_command_stopped_working", command=self._dpms.name)
            self._dpms = None

        for pair in candidates:
            if self._try(pair, on, wanted):
                if self._dpms is not pair:
                    log.info(
                        "dpms_command_selected",
                        command=pair.name,
                        verified_against="drm dpms attribute",
                    )
                self._dpms = pair
                self._power_ok = True
                return True

        if self._power_ok is False:
            # Already proven and already said. A structural failure repeated at
            # ERROR on every wake teaches the reader to ignore the log — which
            # is how the real message gets missed when something else breaks.
            log.debug(
                "dpms_all_candidates_failed",
                tried=[pair.name for pair in candidates],
                wanted=wanted,
            )
        else:
            log.error(
                "dpms_all_candidates_failed",
                tried=[pair.name for pair in candidates],
                wanted=wanted,
                hint=(
                    "no working power rung on this topology — cage has no "
                    "wlr-output-power-management, vcgencmd is dead on the KMS "
                    "driver, and DRM's dpms sysfs is read-only. The panel's "
                    "'off' is black pixels with the backlight lit until the "
                    "compositor can be asked (see the compositor-swap task)."
                ),
            )
            self._power_ok = False
        return False

    def _trusted_candidates(self) -> list[DpmsPair]:
        """The candidates minus xset when a Wayland compositor is running.

        The same doctrine `disown_x_blanking` already applies, arrived at the
        expensive way. Cage offers Xwayland on demand (`-terminate 10`), so
        every xset runs against a throwaway X server — and DPMS through one is
        one-way: `xset dpms force off` powers the real output down and the
        server that did it is gone ten seconds later, while the wake hours
        later talks to a *new* X server whose "on" proves nothing. That is the
        exact shape that stranded the kitchen black on 2026-08-19 (off at
        midday, `dpms_command_stopped_working command='xset'` at the 16:22
        wake, every rung dead, power cut to recover). An operator-configured
        command is never filtered — the setting is a setting — and on a true
        X panel (no compositor) xset keeps its place at the head of the list.
        """
        compositor = self._compositor_probe() if self._compositor_probe else None
        if not compositor:
            return list(self._candidates)
        kept = [pair for pair in self._candidates if pair.name != "xset"]
        if len(kept) != len(self._candidates) and not self._xset_distrust_logged:
            log.info(
                "xset_untrusted_under_compositor",
                compositor=compositor,
                hint="DPMS through a throwaway Xwayland is one-way; the panel "
                "stays lit (and wakeable) unless a compositor-native rung "
                "works — see the compositor-swap task",
            )
            self._xset_distrust_logged = True
        return kept

    def _try(self, pair: DpmsPair, on: bool, wanted: str) -> bool:
        command = pair.argv(on)
        env = {**os.environ, **pair.env} if pair.env else None
        try:
            result = self._runner(
                command, capture_output=True, timeout=5, check=False, env=env
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.debug("dpms_command_failed", command=command, error=str(exc))
            return False
        if getattr(result, "returncode", 0) != 0:
            log.debug(
                "dpms_command_nonzero", command=command, returncode=result.returncode
            )
            return False

        observed = self._state_reader() if self._state_reader else None
        if observed is None:
            # Nothing to check against. Trust the exit code, but the claim is
            # weaker than it looks and the log should not pretend otherwise.
            log.debug(
                "dpms_unverified",
                command=command,
                reason="no readable DRM dpms attribute",
            )
            return True
        return observed == wanted
