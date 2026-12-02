"""Ask a Pi what it is, before deciding what to install on it.

Every panel this project has deployed was configured by a person answering
questions the machine could have answered itself: which device profile, which
performance tier, whether to install our kiosk or run alongside an existing
one. Those answers are guesses, and one of them — cage versus an existing
desktop session — is the one that made the kitchen panel unrecoverable twice,
because a desktop session brings X's own DPMS with it.

So the installer stops asking. This connects, reads a dozen facts, and returns
them. It writes nothing: a probe that could change the machine is a probe
nobody dares run against a working panel.

**Why the facts it reads.** Model and RAM decide the tier — a Pi Zero 2 W
cannot afford the motion ladder or a live camera stream, and a Pi 5 can. The
display resolution decides the profile, so nobody picks "pi-15in-1080p" for a
7-inch screen. Whether a graphical session exists decides kiosk mode, which is
the dangerous one. And the presence of our own agent decides whether this is an
install or an upgrade.
"""

from __future__ import annotations

import asyncio
import shlex
from dataclasses import dataclass, field

from homeframe.core.logging import get_logger

# The commands, kept apart from what is made of their answers.
from homeframe.provision.facts import FACTS as _FACTS
from homeframe.provision.hardware import is_pc, model_from_dmi, no_graphics_driver, tier_for

log = get_logger(__name__)

# Long enough for a Pi Zero booting from a slow card, short enough that an
# unreachable host does not hold an admin request open.
CONNECT_TIMEOUT = 15
COMMAND_TIMEOUT = 20

# What each machine can afford: provision/hardware.py, one table for the
# probe and for what an agent reports.
#
# The tier is not about pride. `low` turns off the blur, the staggered
# arrivals and the transform-based transitions, because a Pi Zero compositing
# twenty of them drops frames — and a dropped frame on a wall reads as a broken
# screen rather than a cheap one.


def _explain(exc: Exception, host: str) -> str:
    """Turn an SSH failure into something an operator can act on.

    asyncssh's messages are accurate and unhelpful — "Permission denied" says
    nothing about which of the three likely causes it was, and the person
    reading it is usually setting a machine up for the first time.
    """
    text = str(exc).lower()
    # Distinguished by the *filename*, not by the class: asyncssh raises its own
    # `PermissionDenied` for a refused login, and matching on the type caught
    # that too — trading one misleading message for another. An `open()` failure
    # names the file it could not open, and a refused login has no file.
    if getattr(exc, "filename", None) or "permission denied: " in text:
        return (
            f"Could not read the key file for {host}: {exc}. That is a "
            "permission on this server, not on the machine being probed."
        )
    if "no such file" in text and "key" not in text:
        return f"Could not read the key file for {host}: {exc}"
    if "permission denied" in text or "authentication" in text:
        return (
            f"{host} refused those credentials. Check the username, and that "
            "the key or password is right for it."
        )
    if "name or service not known" in text or "nodename" in text:
        return f"Could not resolve {host}. Try its address instead of its name."
    if "connection refused" in text:
        return f"{host} is reachable but not accepting SSH. Is sshd running?"
    if "no route to host" in text or "unreachable" in text:
        return f"No route to {host}. Is it on and on this network?"
    return f"Could not connect to {host}: {exc}"


class ProbeError(Exception):
    """Could not reach or read the machine. Carries something an admin can act on."""

    def __init__(self, message: str, *, code: str = "probe_failed") -> None:
        self.code = code
        super().__init__(message)


@dataclass
class Probe:
    """What a machine says about itself."""

    host: str
    user: str
    model: str = ""
    os_name: str = ""
    arch: str = ""
    memory_mb: int = 0
    resolution: str = ""
    # A graphical session already running, and as whom. The single most
    # important answer here: it decides kiosk mode, and getting it wrong is
    # what left a panel that only a power cut could recover.
    desktop_user: str = ""
    display_server: str = ""
    # Whom an installed agent already runs as ("" when none is installed).
    agent_user: str = ""
    # A browser already running with its DevTools port open. Only meaningful
    # alongside an existing kiosk — see the note this drives.
    kiosk_devtools: bool = False
    # The guide's answer for a Pi that starts a desktop at boot: make it a
    # Homeframe screen only (agent lib/desktop.sh), so it runs our own kiosk.
    replace_desktop: bool = False
    has_agent: bool = False
    agent_version: str = ""
    can_sudo: bool = False
    # For the guide's plain-words summary: a touchscreen's name (empty when
    # none was found), whether the graphics driver is there to draw with
    # (None: could not tell), and the clock the wall will show.
    touch: str = ""
    kms: bool | None = None
    timezone: str = ""
    # A PC's CPU and every card's DRM driver ("amdgpu", "i915"...): its tier.
    cpu: str = ""
    gpu: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def tier(self) -> str:
        found = tier_for(
            self.model, arch=self.arch, gpu=self.gpu, cpu=self.cpu,
            memory_mb=self.memory_mb or None,
        )
        if found:
            return found
        # Unknown hardware gets the middle rung, never the top: guessing `high`
        # on something we have never seen is how a slow panel stutters, and the
        # verifier steps it down anyway once it has measured real frames.
        return "standard"

    @property
    def kiosk_mode(self) -> str:
        """`desktop` where a session already exists, `own` where none does.

        This is the answer that matters. A Pi already running a desktop brings
        X's DPMS with it, and installing our own compositor beside it leaves
        two things fighting over one screen — which is exactly the state the
        kitchen panel was in when a tap could not wake it.

        A Pi whose agent already runs as `hadash` runs our own kiosk, and
        stays that way: a reinstall must not turn a working wall into a
        desktop install because somebody is also logged in.
        """
        if self.agent_user == "hadash" or self.replace_desktop:
            return "own"
        return "desktop" if self.desktop_user else "own"

    @property
    def desktop_to_replace(self) -> str:
        """The `--replace-desktop` user: only when asked, and only where a
        desktop session is what would otherwise have made this `desktop`."""
        if self.replace_desktop and self.agent_user != "hadash" and self.desktop_user:
            return self.desktop_user
        return ""

    @property
    def kiosk_user(self) -> str:
        """The `--desktop-user` to install with: only in desktop mode."""
        return self.desktop_user if self.kiosk_mode == "desktop" else ""

    def to_public(self) -> dict:
        return {
            "host": self.host,
            "user": self.user,
            "model": self.model,
            "os": self.os_name,
            "arch": self.arch,
            "memory_mb": self.memory_mb,
            "resolution": self.resolution,
            "desktop_user": self.desktop_user,
            "display_server": self.display_server,
            "kiosk_devtools": self.kiosk_devtools,
            "has_agent": self.has_agent,
            "agent_version": self.agent_version,
            "can_sudo": self.can_sudo,
            "touch": self.touch,
            "kms": self.kms,
            "timezone": self.timezone,
            "cpu": self.cpu,
            "gpu": self.gpu,
            "tier": self.tier,
            "kiosk_mode": self.kiosk_mode,
            "notes": self.notes,
        }




async def probe_host(
    host: str,
    user: str,
    *,
    password: str | None = None,
    key_path: str | None = None,
    client_key=None,
    port: int = 22,
    connect=None,
    pins=None,
) -> Probe:
    """Connect, read the facts, disconnect.

    `pins` (provision/hostkeys.py) checks the host's SSH key against the one
    recorded on first use; without it the old unchecked behavior remains
    for callers that have no store (tests, the CLI).
    """
    import asyncssh

    from homeframe.provision.hostkeys import HOST_KEY_CHANGED_MESSAGE, is_host_key_mismatch

    opener = connect or asyncssh.connect
    options: dict = {
        "username": user,
        "port": port,
        # A home LAN reinstalls Pis often enough that a changed host key is the
        # normal case rather than an attack, and refusing to connect would send
        # somebody to a shell to clear it — which is the thing this exists to
        # avoid. The connection is to a machine on the operator's own network,
        # named by them, over which they are about to be given root.
        "known_hosts": None,
    }
    if pins is not None:
        options.update(pins.connect_options(host, port))
    if password:
        options["password"] = password
    if key_path:
        options["client_keys"] = [key_path]
    if client_key is not None:
        # A key held in memory: this server's own (provision/serverkey.py) or
        # one pasted into the guide. Never a file on disk, never stored.
        options["client_keys"] = [client_key]

    try:
        connection = await asyncio.wait_for(opener(host, **options), CONNECT_TIMEOUT)
    except TimeoutError as exc:
        raise ProbeError(
            f"{host} did not answer within {CONNECT_TIMEOUT}s", code="timeout"
        ) from exc
    except Exception as exc:  # noqa: BLE001 — asyncssh raises a family of these
        if is_host_key_mismatch(exc):
            raise ProbeError(
                HOST_KEY_CHANGED_MESSAGE.format(host=host), code="host_key_changed"
            ) from exc
        raise ProbeError(_explain(exc, host), code="unreachable") from exc
    if pins is not None:
        pins.remember(connection, host, port)

    probe = Probe(host=host, user=user)
    try:
        async with connection:
            for name, command in _FACTS.items():
                value = await _run(connection, command)
                _apply(probe, name, value)
    except ProbeError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ProbeError(f"Lost the connection to {host}: {exc}", code="unreachable") from exc

    _add_notes(probe)
    log.info(
        "host_probed",
        host=host,
        model=probe.model or "unknown",
        tier=probe.tier,
        kiosk_mode=probe.kiosk_mode,
    )
    return probe


async def _run(connection, command: str) -> str:
    try:
        result = await asyncio.wait_for(
            connection.run(f"sh -c {shlex.quote(command)}", check=False), COMMAND_TIMEOUT
        )
    except Exception:  # noqa: BLE001 — one unanswerable fact is not a failed probe
        return ""
    return (result.stdout or "").strip()


def _apply(probe: Probe, name: str, value: str) -> None:
    if name == "memory_kb":
        probe.memory_mb = int(value) // 1024 if value.isdigit() else 0
    elif name == "can_sudo":
        probe.can_sudo = value == "yes"
    elif name == "kiosk_devtools":
        probe.kiosk_devtools = value == "yes"
    elif name == "kms":
        # Unanswered is unknown, not "missing": a probe that could not ask
        # must not tell somebody to re-flash a card that is fine.
        probe.kms = {"yes": True, "no": False}.get(value)
    elif name == "agent_installed":
        probe.has_agent = value == "yes"
    elif name == "agent_version":
        # Never touches `has_agent`. Conflating "we could read a version" with
        # "the agent is here" is what reported `has_agent: false` on a Pi that
        # was running it at the time.
        probe.agent_version = "" if value == "unknown" else value
    elif name == "dmi":
        # Read only when the device tree named nothing: a Pi is its model.
        if not probe.model:
            fields = dict(
                line.split("=", 1) for line in value.splitlines() if "=" in line
            )
            probe.model = model_from_dmi(fields)
    elif name == "desktop_user":
        probe.desktop_user = "" if value in ("unknown", "root") else value
    else:
        setattr(probe, name, value)


def _add_notes(probe: Probe) -> None:
    """The things worth saying out loud before somebody presses install."""
    if not probe.can_sudo:
        probe.notes.append(
            "No passwordless sudo. The install writes systemd units and a udev "
            "rule, and an interactive password prompt stops it halfway."
        )
    if probe.kiosk_mode == "desktop":
        probe.notes.append(
            "A desktop session is already running, so the agent will run as "
            f"{probe.desktop_user!r} rather than installing its own compositor. "
            "That session's own screen blanking is disabled as part of the install. "
            "If this Pi is only a screen, choose \"Make it a Homeframe screen only\" "
            "instead: its desktop is turned off at boot (kept, and can be turned back "
            "on) and Homeframe runs its own kiosk, as on a new Pi."
        )
    if probe.kiosk_mode == "desktop" and not probe.kiosk_devtools:
        probe.notes.append(
            "The browser already on this machine has no --remote-debugging-port. "
            "Navigate, reload and the on-screen keyboard all need it, and "
            "without it each fails silently rather than reporting anything. "
            "The install adds the flag to the kiosk launcher."
        )
    if probe.tier == "low":
        probe.notes.append(
            "This hardware gets the reduced motion tier: no blur, no staggered "
            "arrivals, opacity only."
        )
    if no_graphics_driver(probe.arch, probe.gpu):
        probe.notes.append(
            "This PC's graphics driver is not running (usually missing firmware), "
            "so it would draw in software. The install adds the graphics firmware "
            "where Debian has it; restart once it is done."
        )
    if probe.kms is False and is_pc(probe.arch):
        probe.notes.append(
            "No graphics driver is loaded (/dev/dri is empty), so the kiosk would "
            "have nothing to draw with. Use the Homeframe image, or Debian 13 with "
            "its non-free firmware."
        )
    elif probe.kms is False:
        probe.notes.append(
            "No graphics driver is loaded (/dev/dri is empty), so the kiosk would "
            "have nothing to draw with. Flash the card again with Raspberry Pi OS "
            "Lite (64-bit), which has it on by default."
        )
    if not probe.model:
        probe.notes.append(
            "Could not read the model, so the tier is a guess. Set it on the "
            "device profile if the panel feels slow."
        )
