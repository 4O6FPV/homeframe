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

Detection happens once at startup and is *reported*, because "which mechanism is
this panel actually using" is the first question when someone says the screen
did not go dark.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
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


class Mechanism(str, Enum):
    BL_POWER = "bl_power"
    BRIGHTNESS = "brightness"
    DPMS = "dpms"
    NONE = "none"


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
    ) -> None:
        self._device = device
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
        self._dpms: DpmsPair | None = None
        self._state_reader = state_reader
        self._runner = runner
        # Cached rather than read back: the sysfs value does not survive a
        # power-off round trip on every driver (some report 0 while off), and
        # restoring the user's chosen level on wake matters more than reporting
        # the hardware's momentary truth.
        self._brightness_percent = 100
        self._on = True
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
        self._on = on
        if on:
            # Asserted on the way *up*: if anything re-enabled X's own blanking
            # while the screen was off, this is the moment before it could bite.
            self.disown_x_blanking()

        if self.mechanism is Mechanism.BL_POWER:
            ok = self._write("bl_power", BL_POWER_ON if on else BL_POWER_OFF)
            if on and ok:
                # bl_power alone does not restore the level on every driver.
                self._write_brightness(self._brightness_percent)
            return ok
        if self.mechanism is Mechanism.BRIGHTNESS:
            return self._write_brightness(self._brightness_percent if on else 0)
        if self.mechanism is Mechanism.DPMS:
            return self._run_dpms(on)
        return False

    def set_brightness(self, percent: int) -> bool:
        """Set brightness 1-100.

        Zero is deliberately not reachable through this path: HA's `number`
        entity going to 0 would leave a screen that is on but invisible, and the
        only way back would be the brightness slider the user cannot see. Off is
        `switch.<panel>_screen`, which has a wake path.
        """
        percent = max(1, min(100, int(percent)))
        self._brightness_percent = percent
        if not self._on:
            # Remembered for the next wake rather than turning the screen on as
            # a side effect of a brightness change.
            return True
        return self._write_brightness(percent)

    # --- mechanisms -------------------------------------------------------

    def _write_brightness(self, percent: int) -> bool:
        if self._device is None:
            return False
        raw = round(self._device.max_brightness * max(0, min(100, percent)) / 100)
        return self._write("brightness", raw)

    def _write(self, name: str, value: int) -> bool:
        if self._device is None:
            return False
        target = self._device.path / name
        try:
            target.write_text(f"{value}\n")
            return True
        except OSError as exc:
            # Almost always a permissions problem, and almost always fixed by
            # the udev rule the installer ships — so say which file.
            log.error("backlight_write_failed", path=str(target), error=str(exc))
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
