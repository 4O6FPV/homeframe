"""Which tier a screen's page renders at: one answer for `hello`, the preview
and the admin.

- A tier the admin pinned is the answer.
- `auto` on a mini PC is what its agent measured (provision/hardware.py): the
  same table the agent's tuning uses, so the page and the browser's flags
  agree, and a PC that earns the top tier gets it without anybody choosing.
- `auto` on a device somebody already owned (a wall panel, a photo frame:
  `Panel.device_model`, panels/devices.py) is that device's tier: nothing on
  it measures, and its processor is known from its maker's page.
- `auto` anywhere else is the profile's tier, as it always was. (A Raspberry
  Pi's page keeps following its profile: its install recorded the board's
  tier on the screen itself.)
"""

from __future__ import annotations

from typing import Any

from homeframe.panels import devices
from homeframe.provision.hardware import is_pc, max_tier_shortfall
from homeframe.provision.updates import hardware_tier, software_of


def _hardware(ctx: Any, panel: Any) -> dict:
    if panel is None:
        return {}
    try:
        found = software_of(ctx).get(panel.id).get("hardware")
    except Exception:  # noqa: BLE001 - nothing known about it
        return {}
    return found if isinstance(found, dict) else {}


def panel_tier(ctx: Any, panel: Any, profile: Any) -> str:
    own = getattr(panel, "performance_tier", "auto") if panel else "auto"
    if own != "auto":
        return own
    hardware = _hardware(ctx, panel)
    if is_pc(hardware.get("arch")):
        measured = hardware_tier(hardware)
        if measured:
            return measured
    device = devices.get(getattr(panel, "device_model", None)) if panel else None
    if device is not None:
        return device.tier
    return profile.resolved_tier if profile is not None else "standard"


def tier_for_panel(ctx: Any, panel: Any) -> str:
    """`panel_tier` for a caller that has no profile in hand: the profile of
    the board the screen shows (as the agent's tuning finds it, api/agent.py)."""
    profile = None
    try:
        dashboard_id = ctx.presence.choose_for_panel(panel).entry_id
        dashboard = ctx.dashboards.get_published(dashboard_id) if dashboard_id else None
        if dashboard is not None:
            profile = ctx.profiles.get(dashboard.profile_id)
    except Exception:  # noqa: BLE001 - no board, no profile: the middle rung
        profile = None
    return panel_tier(ctx, panel, profile)


def top_tier_shortfall(ctx: Any, panel: Any) -> str | None:
    """Why this screen's hardware is not the top tier (a reason code for the
    admin), or None when it is. A screen with no agent report: "not-measured"."""
    hardware = _hardware(ctx, panel)
    if not hardware:
        return "not-measured"
    if hardware.get("model") and "Raspberry Pi" in str(hardware["model"]):
        return "not-a-pc"
    return max_tier_shortfall(
        arch=hardware.get("arch"),
        gpu=hardware.get("gpu"),
        cpu=hardware.get("cpu"),
        memory_mb=hardware.get("memory_mb"),
        cpu_cores=hardware.get("cpu_cores"),
        gpu_compositing=hardware.get("gpu_compositing"),
        video_decode=hardware.get("video_decode"),
        video_decode_profiles=hardware.get("video_decode_profiles"),
    )
