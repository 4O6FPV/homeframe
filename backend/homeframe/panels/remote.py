"""Reaching the glass: the admin's screenshot, tap and safe-mode release, and
the panel's own on-screen keyboard.

`request` arguments are passed through to the audit trail only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeframe.core.errors import Conflict, Invalid, Unreachable
from homeframe.fully.client import FullyError
from homeframe.models.panel import Panel, utcnow_iso
from homeframe.panels.registry import get

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

# Only the keys the on-screen keyboard actually offers. An allowlist rather
# than a pattern: this endpoint ends in synthetic input to a browser session,
# and "whatever the panel sent" is not a thing to hand to that.
ALLOWED_KEYS = frozenset(
    {"Enter", "Backspace", "Tab", "Escape", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"}
)


async def request_screenshot(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> bool:
    """See the glass. A Pi's agent captures it over DevTools and uploads it
    (directive `screenshot`); a Fully tablet is asked directly. Whether the
    picture is already there (a tablet) or on its way (a Pi)."""
    panel = get(ctx, panel_id)
    ctx.audit.record(actor=actor, action="panel.screenshot", target=panel_id, request=request)
    if panel.kind == "fully":
        client = ctx.fully.client_for(panel)
        if client is None:
            raise Conflict("This tablet has no Fully address configured")
        try:
            image = await client.screenshot()
        except FullyError as exc:
            raise Unreachable(str(exc)) from exc
        ctx.screenshots[panel_id] = (image, "image/png", utcnow_iso())
        return True
    if panel.kind == "kiosk":
        raise Conflict(ADOPTED_CANNOT)
    if not ctx.directives.has_agent(panel_id):
        raise Conflict(NOT_CONNECTED)
    ctx.directives.send(panel_id, {"type": "screenshot"})
    return False


#: A screen adopted with its own kiosk app (kiosk/): Homeframe drives it through
#: that app, which has no way to take a picture or a tap for us.
ADOPTED_CANNOT = (
    "This screen runs another screen app, which cannot do this for Homeframe. "
    "Switch it to the Homeframe app for screenshots and remote taps."
)

#: Said in the admin as is: what is wrong and what to check.
NOT_CONNECTED = (
    "The screen's agent is not connected right now. Check the screen is on and on the network."
)


def tap(ctx: AppContext, panel_id: str, x: float, y: float, *, actor: str, request: Any) -> None:
    """The admin's finger on a Pi panel, in CSS pixels of its page."""
    panel = get(ctx, panel_id)
    # The Fully bridge registers as the tablet's agent but has no finger: the
    # tap was accepted and silently dropped (2026-10-28). Say so instead.
    if panel.kind == "fully":
        raise Conflict("Remote taps need a Pi agent; this is a Fully tablet")
    if panel.kind == "kiosk":
        raise Conflict(ADOPTED_CANNOT)
    if not ctx.directives.has_agent(panel_id):
        raise Conflict(NOT_CONNECTED)
    ctx.directives.send(panel_id, {"type": "remote_tap", "x": x, "y": y})
    ctx.audit.record(actor=actor, action="panel.remote_tap", target=panel_id, request=request,
                     detail={"x": round(x), "y": round(y)})


def leave_safe_mode(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> dict:
    """Tell the panel's agent the fault behind its safe mode is fixed, so it
    goes back to the served browser flags (agent safemode.py). A person's
    decision on purpose: dropping back on its own is how the loop restarts."""
    get(ctx, panel_id)
    delivered = ctx.directives.send(panel_id, {"type": "leave_safe_mode"})
    ctx.audit.record(
        actor=actor, action="panel.safe_mode.leave", target=panel_id, request=request
    )
    return {"delivered": delivered, "agent_connected": ctx.directives.has_agent(panel_id)}


def type_keys(ctx: AppContext, panel: Panel, text: str | None, key: str | None) -> int:
    """Relay a keystroke from a panel to its own agent (FR-P-1); how many
    agents it reached.

    The panel cannot type into a cross-origin iframe — synthetic events do not
    cross a frame boundary — so the keys take the long way round: panel to us,
    us to that panel's agent, and the agent injects them into the kiosk browser
    through DevTools, where they arrive as real input.
    """
    if key is not None and key not in ALLOWED_KEYS:
        raise Invalid(f"Unsupported key: {key!r}")
    if text is None and key is None:
        raise Invalid("Send either text or key")
    return ctx.directives.send(panel.id, {"type": "kiosk_type", "text": text, "key": key})


def restart_screen(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> dict:
    """Power the panel's screen off and on again from its USB port.

    For a monitor whose own controller hangs — the desk's 7" screen goes gray
    with its backlight on while the Pi still draws the page — the fix used to
    be pulling a cable. The agent asks its host's root to cycle the port the
    screen is on (agent screen-cycle unit, uhubctl). The port is the panel's
    setting (`Panel.screen_usb_port`), so nobody edits a file on the Pi.
    """
    panel = get(ctx, panel_id)
    if panel.kind == "fully":
        raise Conflict("A Fully tablet's screen is the tablet; use its own restart")
    if panel.kind == "kiosk":
        raise Conflict(ADOPTED_CANNOT)
    if not panel.screen_usb_port:
        raise Conflict("Set the screen's USB port in this panel's settings first")
    if not ctx.directives.has_agent(panel_id):
        raise Conflict(NOT_CONNECTED)
    delivered = ctx.directives.send(
        panel_id, {"type": "screen_cycle", "port": panel.screen_usb_port}
    )
    ctx.audit.record(actor=actor, action="panel.screen_cycle", target=panel_id, request=request)
    return {"delivered": delivered}


# --- a person's on and off (#104) ---------------------------------------------


def screen_now(ctx: AppContext, panel_id: str) -> dict:
    """The screen as the scheduler has it: `target` (awake, a resting face,
    off or dim; None before anything was decided), `night`, `held_until`
    while a person's "on" holds it through the night, and `night_wake` when
    its night entity last ended a night early."""
    panel = get(ctx, panel_id)
    screens = ctx.screens
    held = screens.hold(panel_id)
    woke = screens.night_wake(panel_id)
    return {
        "target": screens.applied(panel_id),
        "night": bool(screens.is_night(panel)),
        "held_until": held.isoformat() if held is not None else None,
        # Its night entity ended the night early (#105): when, and what it said.
        "night_wake": {**woke, "at": woke["at"].isoformat()} if woke else None,
    }


def set_screen(ctx: AppContext, panel_id: str, on: bool, *, actor: str, request: Any) -> dict:
    """Turn the screen on or off through the scheduler, exactly as Home
    Assistant's screen switch does."""
    get(ctx, panel_id)
    ctx.screens.force(panel_id, "awake" if on else "off", source="admin")
    ctx.audit.record(
        actor=actor, action="panel.screen_on" if on else "panel.screen_off",
        target=panel_id, request=request,
    )
    return screen_now(ctx, panel_id)


def end_screen_hold(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> dict:
    """End a person's "on" hold now; the schedule takes the screen back."""
    get(ctx, panel_id)
    if ctx.screens.end_hold(panel_id, source="admin"):
        ctx.audit.record(
            actor=actor, action="panel.screen_hold_ended", target=panel_id, request=request
        )
    return screen_now(ctx, panel_id)
