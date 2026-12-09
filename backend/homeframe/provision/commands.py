"""The command lines the installer runs on a Pi, built from what the probe found.

Split from `install.py` so the exact text sent to a Pi can be read (and
tested) on its own: every argument here is an answer somebody used to type.
"""

from __future__ import annotations

import shlex

from homeframe.models.tiers import browser_flags_for
from homeframe.provision.remote import REMOTE_DIR


def install_command(
    *,
    panel_id: str,
    server_url: str,
    kiosk_url: str | None,
    desktop_user: str,
    tier: str | None = None,
    pc: bool = False,
    memory_mb: int = 0,
    rotate: int | str | None = None,
    timezone: str | None = None,
    replace_desktop: str = "",
) -> str:
    """The exact `install.sh` invocation for what the probe found.

    Every argument here is an answer somebody used to type, and
    `--desktop-user` is the one that matters: it decides whether we install our
    own compositor beside an existing desktop, and getting it wrong is what
    made the kitchen panel unrecoverable twice.
    """
    argv = [
        "bash",
        f"{REMOTE_DIR}/agent/install.sh",
        "--panel",
        panel_id,
        "--url",
        server_url,
    ]
    if kiosk_url:
        argv += ["--kiosk-url", kiosk_url]
    if desktop_user:
        argv += ["--desktop-user", desktop_user]
    elif replace_desktop:
        # A Pi that starts a desktop at boot, made a screen only: the desktop
        # is turned off at boot (kept) and our own kiosk installed.
        argv += ["--replace-desktop", replace_desktop]
    # The tier's answers travel with the install, resolved *here* — the ladder
    # lives in `models/tiers.py` and nowhere else, so the installer cannot drift
    # from what the server will later serve to the same panel (#78, and the
    # whole point of ENDPOINT-CONTRACT.md's "one table" rule).
    if tier:
        argv += ["--kiosk-flags", " ".join(browser_flags_for(tier, pc=pc))]
    if memory_mb:
        argv += ["--memory-mb", str(memory_mb)]
    # The guide's two questions. Each is passed only when asked, so a re-run
    # that did not ask leaves what the Pi already has.
    if rotate is not None:
        argv += ["--rotate", str(rotate)]
    if timezone:
        argv += ["--timezone", timezone]
    return " ".join(shlex.quote(part) for part in argv)


def devtools_command(launcher: str = "/usr/local/bin/launch_chromium.sh") -> str:
    """Add `--remote-debugging-port` to a kiosk launcher that lacks it.

    Only for `desktop` mode, where the launcher belongs to somebody else. In
    `own` mode we write it ourselves and the flag is already there.

    Without it, navigate, reload and the on-screen keyboard fail one call at a
    time, each looking like its own small bug — which is how the bedroom panel
    ran from the day it was installed. Guarded on the flag being absent so a
    re-run does not add it twice.
    """
    return (
        f"if [ -f {launcher} ] && ! grep -q -- --remote-debugging-port {launcher}; then "
        f"  cp {launcher} {launcher}.bak && "
        f"  sed -i 's|--kiosk|--kiosk \\\\\\n    --remote-debugging-port=9222|' {launcher} && "
        f"  echo added; "
        "else echo skipped; fi"
    )
