"""Which way up a screen's picture is: its Rotation, set in the admin.

One of wlroots' eight output transforms, by the names kanshi and wlr-randr
use: "normal", "90", "180" and "270" turn the picture clockwise; "flipped",
"flipped-90", "flipped-180" and "flipped-270" mirror it left to right first.
`None` is "not set": whatever the screen was installed with stays (the photo
frame CM4 was turned to 90 by hand, and a server with no setting must never
turn it back).

Who turns it depends on the screen (`turned_by`):

- **agent**: a Pi with the Homeframe agent turns the display itself — at once
  with wlr-randr, in kanshi's config for the next start, and touch with it
  (agent/hadash_agent/display.py). The setting rides the agent's config and
  every report reply, and a `rotation` directive when it changes.
- **android**: the tablet app holds Android's orientation (`TabletDisplay
  .orientation`), which has no mirror. That is its own setting; this one is
  refused for it.
- **browser**: everything else (a plain browser screen, Fully Kiosk, another
  kiosk app) is turned by the page itself, in CSS (runtime/rotation.js): a
  fallback, with its limits said in the admin.

TVs are not panels and have no Rotation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from homeframe.models.panel import Panel

Transform = Literal[
    "normal", "90", "180", "270", "flipped", "flipped-90", "flipped-180", "flipped-270"
]
TRANSFORMS: tuple[str, ...] = (
    "normal", "90", "180", "270", "flipped", "flipped-90", "flipped-180", "flipped-270",
)

TurnedBy = Literal["agent", "android", "browser"]


def transform_for(degrees: int, flip: bool = False) -> str:
    """The transform name for a clockwise turn and a mirror (the agent's
    display.py `transform_for`, the same table)."""
    if degrees not in (0, 90, 180, 270):
        raise ValueError(f"a screen turns 0, 90, 180 or 270 degrees, not {degrees!r}")
    if flip:
        return "flipped" if degrees == 0 else f"flipped-{degrees}"
    return "normal" if degrees == 0 else str(degrees)


def turned_by(panel: Panel) -> TurnedBy:
    """Who turns this screen's picture.

    A Pi that has ever had its agent report is the agent's, even while that
    agent is too old to turn it or cannot (a desktop's own session): the page
    turning itself on top of a display the agent (or the install) already
    turned would turn it twice.
    """
    if panel.platform in ("android", "ios"):
        # The app, on Android or iOS: it turns with the device.
        return "android"
    if panel.kind == "agent" and panel.health.agent_version:
        return "agent"
    return "browser"


def page_rotation(panel: Panel) -> str | None:
    """The turn the page draws itself in (hello's `rotation`), or None."""
    rotation = getattr(panel, "rotation", None)
    if not rotation or rotation == "normal" or turned_by(panel) != "browser":
        return None
    return rotation
