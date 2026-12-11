"""A camera's picture controls and sizes, read with `v4l2-ctl` (#242).

Two readers and one mapper, shared by the agent (which says what a camera
offers, av.py) and the stream (which applies the admin's choice, camstream.py):

- `parse_ctrls`: `--list-ctrls` as {name: {min, max, step, default, value}}.
- `mjpeg_sizes`: the sizes a camera gives as Motion-JPEG, from
  `--list-formats-ext`.
- `sharpness_value`: the admin's small range (0 to 10) mapped onto the
  camera's own `sharpness` range.

Nothing here opens a camera for streaming, and a tool that is missing or
answers badly gives "nothing known", never an error.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from typing import Any

#: The admin's sharpness steps: 0 is the camera's lowest, 10 its highest.
SHARPNESS_STEPS = 10
#: The biggest picture a stream is offered (a 5 MP camera's 2592x1944).
MAX_SIZE = (2592, 1944)
TOOL_TIMEOUT = 6.0

_CTRL = re.compile(r"^\s*([a-z0-9_]+)\s+0x[0-9a-f]+\s+\((\w+)\)\s*:\s*(.*)$")
_FIELD = re.compile(r"(min|max|step|default|value)=(-?\d+)")


def parse_ctrls(text: str) -> dict[str, dict[str, int]]:
    """`v4l2-ctl --list-ctrls` as {name: {min, max, step, default, value}} for
    the integer and menu controls (a control without a range is left out)."""
    out: dict[str, dict[str, int]] = {}
    for line in text.splitlines():
        found = _CTRL.match(line)
        if not found or found.group(2) not in ("int", "menu", "intmenu"):
            continue
        fields = {key: int(value) for key, value in _FIELD.findall(found.group(3))}
        if "min" in fields and "max" in fields:
            fields.setdefault("step", 1)
            out[found.group(1)] = fields
    return out


def sharpness_value(setting: object, ctrl: dict[str, int]) -> int | None:
    """The camera's own value for the admin's `setting` (0 to 10), or None
    when the setting is not one. Rounded to the control's step."""
    if isinstance(setting, bool) or not isinstance(setting, int) \
            or not 0 <= setting <= SHARPNESS_STEPS:
        return None
    low, high, step = ctrl["min"], ctrl["max"], max(1, ctrl.get("step", 1))
    raw = low + (high - low) * setting / SHARPNESS_STEPS
    value = low + round((raw - low) / step) * step
    return max(low, min(high, int(value)))


def mjpeg_sizes(text: str) -> list[str]:
    """The sizes (`2592x1944`) the camera gives as Motion-JPEG, biggest first,
    none above `MAX_SIZE`."""
    from hadash_agent.camstream import formats

    sizes = [s for s in formats(text).get("MJPG", {})
             if s[0] <= MAX_SIZE[0] and s[1] <= MAX_SIZE[1]]
    return [f"{w}x{h}" for w, h in sorted(sizes, key=lambda s: (-s[0] * s[1], s))]


def _said(run: Callable[..., Any], argv: list[str]) -> str:
    try:
        done = run(argv, timeout=TOOL_TIMEOUT)
        out = done.stdout
        return out.decode(errors="replace") if isinstance(out, bytes) else ""
    except Exception:  # noqa: BLE001 - a camera that will not say is a camera with nothing to offer
        return ""


def _run(argv: list[str], *, timeout: float) -> Any:
    return subprocess.run(argv, capture_output=True, timeout=timeout, check=False,  # fixed tools
                          stdin=subprocess.DEVNULL)


def probe(device: str, run: Callable[..., Any] = _run) -> dict[str, Any]:
    """What the camera offers: `sizes` (Motion-JPEG) and, when it has the
    control, `sharpness` ({min, max, default, value}). Empty when it says
    nothing."""
    out: dict[str, Any] = {}
    sizes = mjpeg_sizes(_said(run, ["v4l2-ctl", "-d", device, "--list-formats-ext"]))
    if sizes:
        out["sizes"] = sizes[:24]
    ctrl = parse_ctrls(_said(run, ["v4l2-ctl", "-d", device, "--list-ctrls"])).get("sharpness")
    if ctrl and ctrl["max"] > ctrl["min"]:
        out["sharpness"] = {k: ctrl[k] for k in ("min", "max", "default", "value") if k in ctrl}
    return out


def set_controls(device: str, *, sharpness: object = None, power_line_hz: object = None,
                 run: Callable[..., Any] = _run) -> dict[str, str]:
    """Set the camera's `sharpness` (the admin's 0 to 10, on the camera's own
    range) and its mains frequency (`power_line_frequency`: 1 is 50 Hz, 2 is
    60 Hz), outside the stream: a camera can be told while something else has
    it open, or nothing has. What came of each that was asked for:
    `set`, `no_control` or `rejected`. Nothing asked: nothing run."""
    out: dict[str, str] = {}
    hz = power_line_hz if power_line_hz in (50, 60) else None
    if sharpness is None and hz is None:
        return out
    ctrls = parse_ctrls(_said(run, ["v4l2-ctl", "-d", device, "--list-ctrls"]))

    def put(name: str, value: int) -> str:
        try:
            done = run(["v4l2-ctl", "-d", device, "--set-ctrl", f"{name}={value}"],
                       timeout=TOOL_TIMEOUT)
        except Exception:  # noqa: BLE001 - a camera that will not take it keeps its picture
            return "rejected"
        return "set" if done.returncode == 0 else "rejected"

    if hz is not None:
        out["power_line"] = (put("power_line_frequency", 1 if hz == 50 else 2)
                             if "power_line_frequency" in ctrls else "no_control")
    if sharpness is not None:
        ctrl = ctrls.get("sharpness")
        value = sharpness_value(sharpness, ctrl) if ctrl else None
        out["sharpness"] = put("sharpness", value) if value is not None else "no_control"
    return out
