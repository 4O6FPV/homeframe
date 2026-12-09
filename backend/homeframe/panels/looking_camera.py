"""Who's looking, from a wall screen's own camera.

A tablet's camera reaches Frigate as a stream, and Frigate names the faces in
it (rules/looking.py). A Pi or PC screen has no encoder to spare for a stream
and shares its camera with the admin's test and the browser, so it does less:

1. **On the screen** (agent `looking.py`), only while Who's looking is on for
   it with **This screen's camera**: a small frame every few seconds, compared
   with the one before, in memory. Nothing leaves the screen while nothing
   moves, or in the dark.
2. **One still** when something moved: a 640x480 JPEG, posted here
   (`POST /api/agent/looking/still`), at most one every few seconds and backing
   off while nobody is recognized.
3. **Here** the still is handed to Frigate's own recognizer
   (`FrigateClient.read_face`), the one that names faces on a tablet's
   stream, with the same face library: no second enrollment. The name and
   score go to `WhoIsLooking.look_own`, which applies the screen's score,
   the household rule, the greeting and its cooldown, the viewer and the night
   rule unchanged.

What is kept: no picture. The still is held in memory for the one request to
Frigate and dropped; it is not written to disk, not logged, not shown to an
admin, and Frigate does not store an uploaded picture either. A recognized
person leaves the same line in the screen's history as on a tablet (who, the
score), and nobody else leaves any.

**Why nobody was greeted** (`last_look`): how the last still went is kept in
memory, for the admin's Who's looking and nothing else: when, and one of
`no_face`, `unknown_face`, `low_score` (with the score and the score the
screen asks for), `not_household` (with the name Frigate gave, so the admin
can put it on a person), `greeted`, `seen`, `unavailable`. Never a household
member's name (the history has that), never a picture, gone at a restart.

The reply tells the agent how long to wait before its next still (`wait`,
seconds): longer once somebody is recognized (they stay the viewer for ten
minutes), and long when Frigate cannot be asked at all.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ValidationError

from homeframe.core.logging import get_logger
from homeframe.frigate.client import FrigateError
from homeframe.models.panel import Panel, looking_of

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

#: A 640x480 Motion-JPEG frame is 30-120 kB; nothing larger is a look's still.
MAX_STILL_BYTES = 1024 * 1024
#: How often the agent takes its small frame, seconds.
INTERVAL_S = 3
#: The least time between two stills from one screen, whatever its agent does.
MIN_GAP_S = 2.0
#: `wait` in the reply, seconds: after somebody was recognized, after nobody
#: was, and when the still could not be looked at (Frigate away, the setting off).
WAIT_SEEN_S = 120
WAIT_NOBODY_S = 5
WAIT_UNAVAILABLE_S = 300

Outcome = Literal["seen", "nobody", "off", "soon", "unavailable"]


class LookingReport(BaseModel):
    """`looking` in the agent's report: what its camera watch is doing."""

    state: Literal["off", "watching", "dark", "no_camera", "busy", "no_tools", "failed",
                   # The house camera's stream has the camera (agent camera.py).
                   "house_camera"] = "off"


def is_wall(panel: Panel) -> bool:
    """A Pi or PC screen with Homeframe's own agent (panels/av.py; imported
    late, since av reaches the registry that reaches this module)."""
    from homeframe.panels import av

    return av.is_wall(panel)


def has_camera(ctx: AppContext, panel: Panel) -> bool:
    """Whether this wall's agent says it has a camera (panels/av.py's list)."""
    if not is_wall(panel):
        return False
    devices = ctx.av.get(panel.id, {}).get("devices") or {}
    return bool(devices.get("cameras"))


def agent_settings(panel: Panel, ctx: AppContext | None = None) -> dict[str, Any]:
    """`looking` in a wall agent's config and report reply. While the house
    camera's stream has the screen's camera at every hour, the watch is not
    served: Frigate recognizes faces from the stream, as with a tablet, and
    `face_camera` names that camera (panels/tablet_camera.py)."""
    own = looking_of(panel).uses_own_camera
    if own and ctx is not None:
        from homeframe.panels import tablet_camera

        own = not tablet_camera.holds_camera(ctx, panel)
    return {"own_camera": own, "interval": INTERVAL_S}


def public(ctx: AppContext, panel: Panel) -> dict[str, Any]:
    """What the admin's Who's looking needs beyond the policy: whether the
    screen has a camera of its own, and what its watch last said."""
    if not is_wall(panel):
        return {}
    from homeframe.panels import tablet_camera

    return {
        "has_camera": has_camera(ctx, panel),
        # The house camera's stream has the camera: the watch stands down,
        # whatever the agent last said.
        "looking_state": "house_camera" if tablet_camera.holds_camera(ctx, panel)
        else ctx.av.get(panel.id, {}).get("looking"),
        # How the last still went (`_note`), or None: why nobody was greeted.
        "last_look": ctx.av.get(panel.id, {}).get("last_look"),
    }


def heard(ctx: AppContext, panel: Panel, looking: Any) -> None:
    """A report's `looking`. A shape this server does not know is not kept."""
    try:
        state = LookingReport.model_validate(looking).state
    except ValidationError:
        return
    ctx.av.setdefault(panel.id, {})["looking"] = state


async def still(ctx: AppContext, panel: Panel, image: bytes) -> dict[str, Any]:
    """One still from the screen's own camera: who Frigate says it is, acted
    on (rules/looking.py), and how long the agent waits. The picture is not kept."""
    outcome, wait = await _look(ctx, panel, image)
    return {"ok": outcome in ("seen", "nobody"), "seen": outcome == "seen", "wait": wait}


async def _look(ctx: AppContext, panel: Panel, image: bytes) -> tuple[Outcome, int]:
    if not is_wall(panel) or not agent_settings(panel, ctx)["own_camera"]:
        # Switched off since the agent last heard (or the house camera's
        # stream has the camera now): it stops at its next report.
        return "off", WAIT_UNAVAILABLE_S
    from homeframe.panels import tablet_camera

    kept = ctx.av.setdefault(panel.id, {})
    now = time.monotonic()
    if now - kept.get("looked_at", -MIN_GAP_S) < MIN_GAP_S:
        return "soon", WAIT_NOBODY_S
    kept["looked_at"] = now
    try:
        # A camera mounted upside down: a face is not found on its head.
        read = await ctx.frigate.read_face(tablet_camera.upright(panel, image))
    except FrigateError as exc:
        log.info("looking_own_unavailable", panel=panel.id, error=str(exc))
        _note(kept, "unavailable")
        return "unavailable", WAIT_UNAVAILABLE_S
    name, score = read.get("name"), read.get("score")
    if name is None or score is None:
        _note(kept, "unknown_face" if read.get("face") else "no_face")
        return "nobody", WAIT_NOBODY_S
    outcome = await ctx.looking.look_own(panel, name, score)
    if outcome in ("greeted", "seen"):
        _note(kept, outcome, score=score)
        return "seen", WAIT_SEEN_S
    if outcome == "low_score":
        _note(kept, outcome, score=score, needed=looking_of(panel).min_score)
    elif outcome == "not_household":
        _note(kept, outcome, score=score, name=name)
    return "nobody", WAIT_NOBODY_S


def _note(
    kept: dict[str, Any], outcome: str, *, score: float | None = None,
    needed: float | None = None, name: str | None = None,
) -> None:
    """Remember how the last still went, for the admin (`public`). In memory
    only; the name only for a face that is nobody's here."""
    kept["last_look"] = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "outcome": outcome,
        "score": None if score is None else round(score, 2),
        "needed": None if needed is None else round(needed, 2),
        "name": None if name is None else name[:64],
    }
