"""Battery care without a smart plug: the tablet's own charge limit, over ADB.

Most tablets sold for years have a setting that stops charging short of full
(Samsung's "Protect battery" and the like). Nobody turns it on for a wall
tablet, and it is the cheapest way to keep a battery that lives on a charger
from swelling: no plug to buy, nothing switching. With a panel's
`battery_care` at `builtin` (the default), the server switches it on over the
ADB connection it already holds (panels/android.py): at install and every
update, at provisioning, and again about hourly from the tablet's report, in
case an update of the tablet's own reset it or somebody turned it off.

What it found goes on the tablet's record (`AndroidHealth.charge_limit`):
`on`, `off` (asked and it did not take), `unsupported` (a brand not in
`BRANDS`, for which the admin suggests a smart plug) or `error` (adb failed).
A change of finding, or a limit that had to be switched on again, is a panel
event.

`BRANDS` is keyed by `ro.product.manufacturer`, lowercased. Only brands whose
setting has been seen to work belong in it. Candidates not added for want of
a tablet to prove them on: Lenovo's "Conservation mode" (a vendor app's
setting on most models, not a `settings` key), and Pixel's 80% charging
limit (Android 15+, its key differs between releases).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from homeframe.core.logging import get_logger
from homeframe.models.panel import Panel
from homeframe.storage.json_store import RecordNotFound
from homeframe.tv import adb

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

# Re-checked this often from the tablet's report, and no more often whether
# the check worked or not (an unreachable tablet is not asked every report).
RECHECK_SECONDS = 60 * 60
# Where a limit is said to stop when the brand is unknown: what a smart plug's
# band tops out at, and near enough to every brand's own.
DEFAULT_LIMIT = 80
# A plugged-in tablet not charging within this of its limit is holding there;
# further below it, the charger has stopped (panels/battery.py).
HOLD_MARGIN = 10

MANUFACTURER = "getprop ro.product.manufacturer"


@dataclass(frozen=True)
class Brand:
    """One maker's charge limit: how to read it, how to switch it on."""

    # The tablet's own name for the setting, for the log and the docs.
    setting: str
    # About where it stops charging, in percent.
    limit: int
    read: str
    on: str
    is_on: Callable[[str], bool]


BRANDS: dict[str, Brand] = {
    # "Protect battery" (Settings → Battery). `protect_battery 1` is the
    # 85% stop: a Tab A9+ held at 84% with `dumpsys battery` status 4, not
    # charging, on AC (2026-10-31). One UI's newer 80% "Maximum" mode is a
    # different setting, not claimed here until measured.
    "samsung": Brand(
        setting="Protect battery",
        limit=85,
        read="settings get global protect_battery",
        on="settings put global protect_battery 1",
        is_on=lambda said: said.strip() == "1",
    ),
}


def brand_of(manufacturer: str | None) -> Brand | None:
    return BRANDS.get((manufacturer or "").strip().lower())


def limit_for(panel: Panel) -> int | None:
    """Where this tablet's own limit stops charging, when it is on."""
    android = panel.android
    if android is None or android.charge_limit != "on":
        return None
    brand = brand_of(android.manufacturer)
    return brand.limit if brand is not None else DEFAULT_LIMIT


# --- when to look again ----------------------------------------------------

# Panel ids to check at their next report whatever the hour (battery care
# just switched to `builtin`), and when each was last tried (monotonic).
_asked: set[str] = set()
_tried: dict[str, float] = {}


def ask(panel_id: str) -> None:
    """Check this tablet at its next report rather than within the hour."""
    _asked.add(panel_id)
    _tried.pop(panel_id, None)


def forget(panel_id: str) -> None:
    _asked.discard(panel_id)
    _tried.pop(panel_id, None)


def due(panel: Panel, now: float) -> bool:
    """Whether a report from this tablet should have its limit checked."""
    if panel.battery_care != "builtin" or panel.platform != "android" or not panel.adb_address:
        return False
    if panel.id in _asked:
        return True
    tried = _tried.get(panel.id)
    if tried is not None and now - tried < RECHECK_SECONDS:
        return False
    checked = panel.android.charge_limit_checked_at if panel.android is not None else None
    return _age(checked) >= RECHECK_SECONDS


def tried(panel_id: str, now: float) -> None:
    _asked.discard(panel_id)
    _tried[panel_id] = now


def _age(iso: str | None) -> float:
    if not iso:
        return float("inf")
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return float("inf")
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return (datetime.now(UTC) - then).total_seconds()


# --- switching it on ---------------------------------------------------------


async def ensure(ctx: AppContext, panel: Panel, target: str) -> str | None:
    """Switch the tablet's own limit on, if it is not; what was found.

    `None` when battery care is not `builtin` (nothing is touched, and a
    limit somebody set by hand stays as it is). Never raises: an install or
    a provision must not fail over battery care. The caller holds the
    tablet's ADB lock and `target` (panels/android.py).
    """
    if panel.battery_care != "builtin":
        return None
    manufacturer: str | None = None
    switched = False
    try:
        manufacturer = (await adb.shell(target, MANUFACTURER)).strip().lower()[:64] or None
        brand = brand_of(manufacturer)
        if brand is None:
            state = "unsupported"
        elif brand.is_on(await adb.shell(target, brand.read)):
            state = "on"
        else:
            await adb.shell(target, brand.on)
            switched = True
            state = "on" if brand.is_on(await adb.shell(target, brand.read)) else "off"
    except (adb.AdbError, OSError) as exc:
        log.warning("charge_limit_failed", panel=panel.id, error=str(exc))
        state = "error"
    _record(ctx, panel, state, manufacturer, switched)
    return state


def _record(
    ctx: AppContext, panel: Panel, state: str, manufacturer: str | None, switched: bool
) -> None:
    was = panel.android.charge_limit if panel.android is not None else None
    try:
        ctx.panels.record_charge_limit(panel.id, state=state, manufacturer=manufacturer)
    except RecordNotFound:
        return
    if switched or was != state:
        # Once per change, and every time it had to be switched on again:
        # a limit that keeps turning itself off is worth seeing in the history.
        ctx.events.record(panel.id, "charge_limit", state=state, was=was,
                          manufacturer=manufacturer, switched_on=switched)
        log.info("charge_limit", panel=panel.id, state=state, was=was,
                 manufacturer=manufacturer, switched_on=switched)
