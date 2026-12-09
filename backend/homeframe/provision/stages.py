"""An install's progress as steps a person can follow, from real markers.

`install.sh` prints a `==> word …` line as it starts each part of its work,
and the installer here says when it is copying, checking and restarting. Those
are the only sources: a step is ticked when the work after it has *started*,
never on a timer, so a slow apt is visibly a slow apt and a failure lands on
the step that was running when it happened.

The guide shows every step from the start (waiting, running, done or failed)
rather than a log growing line by line, because "what is left" is the question
somebody watching a progress list is asking.
"""

from __future__ import annotations

#: In the order they are first reached. The words are the guide's.
STAGES: tuple[tuple[str, str], ...] = (
    ("prepare", "Copying the screen software to the Pi"),
    ("packages", "Installing what it needs (the slow part: a few minutes)"),
    ("recovery", "Setting up the recovery watchdog"),
    ("wifi", "Keeping Wi-Fi awake"),
    ("agent", "Connecting it to this server"),
    ("boot", "Starting the screen automatically at boot"),
    ("cursor", "Hiding the mouse pointer"),
    ("display", "Setting up the display"),
    ("connect", "Checking it is running"),
    ("restart", "Restarting the Pi to prove it starts by itself"),
)

#: install.sh's markers (their first word) → the step they belong to. A
#: marker not listed here, or one for an earlier step (`journal` comes after
#: `wifi`), leaves the current step where it is: progress never goes back.
MARKERS: dict[str, str] = {
    "clock": "packages",
    "packages": "packages",
    "user": "packages",
    "recovery": "recovery",
    "journal": "recovery",
    "wifi": "wifi",
    "agent": "agent",
    "config": "agent",
    "updates": "agent",
    "sound": "agent",
    "units": "boot",
    "cursor": "cursor",
    "display": "display",
    "kiosk": "display",
}

_ORDER = [stage for stage, _label in STAGES]


def advance(current: str | None, reached: str | None) -> str | None:
    """The later of two steps; an unknown one changes nothing."""
    if reached not in _ORDER:
        return current
    if current not in _ORDER:
        return reached
    return reached if _ORDER.index(reached) > _ORDER.index(current) else current


def board(current: str | None, state: str, *, restart: bool) -> list[dict]:
    """Every step with where it stands, for a job in `state`.

    `restart` drops the last step for an install that will not reboot the Pi,
    which is every re-run against a panel already on a wall.
    """
    stages = [stage for stage in STAGES if restart or stage[0] != "restart"]
    at = next((i for i, (sid, _label) in enumerate(stages) if sid == current), -1)
    out = []
    for index, (sid, label) in enumerate(stages):
        if state == "done" or index < at:
            mark = "done"
        elif index == at:
            mark = "running" if state == "running" else "failed"
        else:
            mark = "waiting"
        out.append({"id": sid, "label": label, "state": mark})
    if state == "finished-with-warnings":
        # The installer finished and the agent did not come up: the check is
        # what failed, everything before it did happen, and a Pi whose agent
        # is not running is not restarted.
        for item in out:
            item["state"] = {"connect": "failed", "restart": "waiting"}.get(item["id"], "done")
    return out
