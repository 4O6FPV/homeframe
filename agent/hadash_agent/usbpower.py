"""Recover a touchscreen that is present, bound, and silent.

The desk panel stopped responding on 2 Aug 2026. Every layer said it was fine:
`lsusb` listed the panel, `hid-multitouch` was bound to it, libinput reported
capability `touch`, Chromium reported ten touch points, and the screensaver's
wake handler covered five event types. dmesg had no disconnect between boot and
the repair — the device never went away. It simply emitted nothing: 40 seconds
of a person tapping the glass produced 0 bytes on both event nodes.

That is a different failure from the one `touch.py` already handles. A
disconnect is loud and the kernel tells you. A wedged HID controller is silent
and every health check passes, which is why it reads as a software bug and gets
chased all the way up into the browser before anyone suspects the panel.

Two resets exist and only one of them works:

  - `/sys/bus/usb/devices/<id>/authorized` 0 then 1 is a *logical* reset. It
    re-runs enumeration and rebinds the driver — dmesg shows a fresh
    `hid-multitouch ... input,hidraw0` line, so it looks like a repair. The
    device stayed silent. VBUS never drops, so the controller never reboots.
  - `<usb-controller>/buspower` 0 then 1 actually drops VBUS. The device number
    changes (004 -> 007 on the desk), which is the proof that it is a real
    replug rather than a rebind. After this the same tapping produced 6504
    bytes, and the panel drove its lights again.

So the logical reset is offered first and the power cut second, because the
power cut takes every device on the bus down with it. On a Pi 3 that includes
the onboard Ethernet adapter — `buspower` is a whole-controller switch, not a
per-port one. `ethernet_is_at_risk` exists so a caller can refuse to do this
over a wired link and strand the board.
"""

from __future__ import annotations

import glob
import time
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

# Long enough that the panel's controller actually loses its rail. Two seconds
# was not enough on the desk; six was. Held as a constant because the shorter
# value fails the way this whole module exists to describe — silently, with
# everything still looking healthy afterwards.
VBUS_OFF_SECONDS = 6.0

# Enumeration is not instant after power returns, and reading the input nodes
# too early reports them missing, which looks like the cut made things worse.
SETTLE_SECONDS = 8.0


def find_usb_device(vendor: str, product: str, root: str = "/sys/bus/usb/devices") -> Path | None:
    """The sysfs directory for a USB device, by id — e.g. ("504b", "0705")."""
    for candidate in sorted(glob.glob(f"{root}/*/")):
        path = Path(candidate)
        try:
            if (path / "idVendor").read_text().strip().lower() != vendor.lower():
                continue
            if (path / "idProduct").read_text().strip().lower() != product.lower():
                continue
        except OSError:
            # Devices disappear mid-scan; that is not an error worth raising.
            continue
        return path
    return None


def find_buspower(root: str = "/sys/devices/platform") -> Path | None:
    """The whole-controller VBUS switch, if this board exposes one.

    Only the older single-controller Pis do. Absence is normal and is not a
    failure — it means this recovery is unavailable here, and the caller should
    say so rather than pretend the reset happened.
    """
    matches = sorted(glob.glob(f"{root}/**/buspower", recursive=True))
    return Path(matches[0]) if matches else None


def ethernet_is_at_risk(root: str = "/sys/class/net") -> bool:
    """Whether cutting bus power would take the network with it.

    True when a USB-attached interface is carrying a link. On a Pi 3 the onboard
    Ethernet *is* a USB device, so a wired panel loses its network — and with it
    any chance of being told to turn the power back on.
    """
    for candidate in sorted(glob.glob(f"{root}/*")):
        iface = Path(candidate)
        if iface.name == "lo":
            continue
        try:
            if "/usb" not in str(iface.resolve()):
                continue
            if iface.joinpath("operstate").read_text().strip() == "up":
                return True
        except OSError:
            continue
    return False


def _write(path: Path, value: str) -> bool:
    try:
        path.write_text(value)
        return True
    except OSError as error:
        log.warning("usb_write_failed", path=str(path), value=value, error=str(error))
        return False


def logical_reset(device: Path, sleep=time.sleep) -> bool:
    """Deauthorize and reauthorize. Rebinds the driver; does not drop VBUS.

    Tried first because it disturbs nothing else on the bus. It did not fix the
    desk, and is kept because it is free and because a driver-level wedge — a
    different fault with the same symptom — is exactly what it does fix.
    """
    authorized = device / "authorized"
    if not _write(authorized, "0"):
        return False
    sleep(2.0)
    ok = _write(authorized, "1")
    sleep(2.0)
    log.info("usb_logical_reset", device=device.name, ok=ok)
    return ok


def cycle_bus_power(buspower: Path, sleep=time.sleep) -> bool:
    """Drop VBUS for the whole controller, then restore it. A real replug.

    Restoring power is attempted even if the cut reported failure. A board left
    with its USB rail down has no touchscreen and, if it was wired, no network —
    the one outcome worse than the fault being repaired.
    """
    cut = _write(buspower, "0")
    sleep(VBUS_OFF_SECONDS)
    restored = _write(buspower, "1")
    sleep(SETTLE_SECONDS)
    log.info("usb_bus_power_cycled", cut=cut, restored=restored)
    if not restored:
        log.error("usb_bus_power_not_restored", path=str(buspower))
    return cut and restored


def recover_touch(
    vendor: str,
    product: str,
    *,
    allow_power_cut: bool = True,
    sleep=time.sleep,
) -> str:
    """Escalate from the cheap reset to the one that works. Returns what it did.

    The return value names the rung reached, not whether touch came back —
    proving *that* needs somebody to tap the glass, and a function that claimed
    success without one would be the same kind of lie as the health checks that
    let this fault hide for a day.
    """
    device = find_usb_device(vendor, product)
    if device is None:
        log.warning("usb_device_absent", vendor=vendor, product=product)
        return "device-absent"

    if logical_reset(device, sleep=sleep):
        # Deliberately continues to the power cut on the desk's fault, because
        # the logical reset reports success there and changes nothing.
        log.info("usb_logical_reset_done", device=device.name)

    if not allow_power_cut:
        return "logical-only"

    buspower = find_buspower()
    if buspower is None:
        return "no-buspower"
    if ethernet_is_at_risk():
        log.warning("usb_power_cut_refused_ethernet_up")
        return "refused-ethernet-up"

    return "power-cycled" if cycle_bus_power(buspower, sleep=sleep) else "power-cycle-failed"
