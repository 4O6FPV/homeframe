"""Power the screen off and on from its USB port, for a monitor that hangs.

Some small monitors take their power from the Pi's USB and keep a hung
controller lit but blank — the desk's 7" screen went grey while the Pi kept
drawing the page, and only pulling the cable brought it back. The agent cannot
switch USB power itself (it runs with NoNewPrivileges, so no sudo), so it does
what the kiosk restart does: writes the port into a request file it owns, and
root's hadash-screen-cycle.path runs `uhubctl` on it
(systemd/hadash-screen-cycle.sh, which checks the port's shape again).
"""

from __future__ import annotations

import re
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

REQUEST = Path("/run/hadash/screen-cycle")
# A sysfs USB device path: bus-port, then .port for each hub below it.
PORT_SHAPE = re.compile(r"^[0-9]+-[0-9]+(\.[0-9]+)+$")


def request_cycle(port: str, request: Path = REQUEST) -> bool:
    """Ask root to cycle `port`; whether the request was written."""
    if not PORT_SHAPE.match(port or ""):
        log.warning("screen_cycle_unconfigured", hint="set [screen] usb_port in the agent config")
        return False
    if not request.parent.is_dir():
        log.warning("screen_cycle_no_watcher", path=str(request))
        return False
    try:
        request.write_text(port + "\n")
    except OSError as exc:
        log.error("screen_cycle_request_failed", error=str(exc))
        return False
    log.warning("screen_cycle_requested", port=port)
    return True
