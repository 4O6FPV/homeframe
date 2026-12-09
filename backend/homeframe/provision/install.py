"""Install the agent onto a panel, from the admin.

The other half of `probe.py`. The probe answers what a machine is; this acts on
those answers, so nobody has to.

**Why it drives `install.sh` rather than replacing it.** That script already
knows the two systemd topologies and why they differ — an agent ordered after
`graphical.target` but wanted by `multi-user.target` is a dependency cycle, and
systemd breaks a cycle by silently deleting a job, which left the kitchen panel
`enabled` and `inactive (dead)` with no journal entries for a month. That
knowledge is expensive and already written down. Reimplementing it here in
Python would mean two places to get it wrong and one of them untested on real
hardware.

So this does the parts a shell script on the Pi cannot: it *knows what the
machine is* (from the probe), it *mints a token* (only the server can), and it
*reports progress* to somebody watching a browser.

**Why the agent ships with the server.** The two have to agree — the agent
reads a policy the server writes — and a panel running an older agent than its
server is the drift this exists to remove. Whatever server you are looking at
installs the agent it was built with, rather than whatever a release URL
happens to hold.

**Idempotent, because it will be re-run.** `install.sh` is careful about that
already; the work here adds nothing that is not. Re-running against a
configured panel re-pushes the same source, rewrites the same config and
restarts the same unit.
"""

from __future__ import annotations

import asyncio
import shlex
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from homeframe.core.logging import get_logger
from homeframe.provision.commands import devtools_command, install_command
from homeframe.provision.hardware import is_pc
from homeframe.provision.hostkeys import HOST_KEY_CHANGED_MESSAGE, is_host_key_mismatch
from homeframe.provision.payload import AGENT_DIR, build_tarball
from homeframe.provision.probe import CONNECT_TIMEOUT, Probe, ProbeError, _add_notes, probe_host
from homeframe.provision.remote import (
    POLL_SECONDS,
    REMOTE_DIR,
    REMOTE_LOG,
    REMOTE_RC,
    REMOTE_TARBALL,
    InstallError,
    _install_detached,
    _run,
    _upload,
)
from homeframe.provision.stages import MARKERS

log = get_logger(__name__)

#: install.sh markers printed after it has written the device token.
_AFTER_TOKEN = frozenset({"units", "cursor", "display", "kiosk"})


@dataclass
class InstallResult:
    host: str
    panel_id: str
    kiosk_mode: str
    tier: str
    #: A mini PC (x86-64), whose screen record stays on the `auto` tier.
    pc: bool = False
    agent_active: bool = False
    rebooted: bool = False
    steps: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_public(self) -> dict:
        return {
            "host": self.host,
            "panel_id": self.panel_id,
            "kiosk_mode": self.kiosk_mode,
            "tier": self.tier,
            "agent_active": self.agent_active,
            "rebooted": self.rebooted,
            "steps": self.steps,
            "warnings": self.warnings,
        }


async def install_agent(
    host: str,
    user: str,
    *,
    panel_id: str,
    server_url: str,
    kiosk_url: str | None = None,
    device_token: str | None = None,
    discovery_secret: str | None = None,
    password: str | None = None,
    key_path: str | None = None,
    client_key=None,
    port: int = 22,
    source: Path | None = None,
    connect=None,
    on_progress: Callable[[str], None] | None = None,
    on_stage: Callable[[str], None] | None = None,
    poll_seconds: float = POLL_SECONDS,
    pins=None,
    rotate: int | str | None = None,
    timezone: str | None = None,
    reboot: bool = False,
    replace_desktop: bool = False,
    update_key: bytes | None = None,
    on_token_written: Callable[[], object] | None = None,
) -> InstallResult:
    """Probe, push, install, verify.

    Credentials are used for this one call and dropped, exactly as in the
    probe: a password reaching this server is one somebody typed to reach a
    machine on their own network, and keeping it would make this server worth
    breaking into for reasons that have nothing to do with dashboards.
    """
    import asyncssh

    def step(message: str) -> None:
        log.info("install_step", host=host, panel=panel_id, step=message)
        on_progress and on_progress(message)

    def stage(name: str) -> None:
        # Which of the guide's steps the work has reached (provision/stages.py).
        on_stage and on_stage(name)

    seen: set[str] = set()

    def marker(word: str) -> None:
        seen.add(word)
        reached = MARKERS.get(word)
        if reached:
            stage(reached)

    switched = False

    def token_written() -> None:
        # The server moves to the new token once the Pi holds it: install.sh
        # writes it in its `config` part, so any marker after that one, or the
        # installer finishing, means it is there.
        nonlocal switched
        if on_token_written is not None and not switched:
            switched = True
            on_token_written()

    stage("prepare")
    step("Asking the panel what it is")
    try:
        probe: Probe = await probe_host(
            host, user, password=password, key_path=key_path, client_key=client_key,
            port=port, connect=connect,
            pins=pins,
        )
    except ProbeError as exc:
        # One exception type out of this module. The probe's messages are the
        # good ones — they name which of the three likely causes it was — so
        # they are carried through rather than replaced.
        raise InstallError(str(exc), code=exc.code) from exc
    if replace_desktop and probe.desktop_user and probe.agent_user != "hadash":
        probe.replace_desktop = True
        # The desktop goes at the next start, so there must be one.
        reboot = True
        # The check's notes were written for running beside the desktop.
        probe.notes.clear()
        _add_notes(probe)

    result = InstallResult(
        host=host,
        panel_id=panel_id,
        kiosk_mode=probe.kiosk_mode,
        tier=probe.tier,
        pc=is_pc(probe.arch),
        warnings=list(probe.notes),
    )

    if not probe.can_sudo:
        # Refused rather than attempted. The install writes systemd units and a
        # udev rule; discovering it cannot halfway through leaves a panel in a
        # state nobody chose, which is worse than not starting.
        raise InstallError(
            f"{host} has no passwordless sudo. The install writes systemd units "
            "and cannot stop to ask for a password.",
            code="no_sudo",
        )

    # The server's update key rides the bundle; install.sh pins it as root
    # (agent/lib/updates.sh), over this signed-in session.
    payload = build_tarball(
        source or AGENT_DIR, extra={"update-key.pem": update_key} if update_key else None
    )
    step(f"Sending the agent ({len(payload) // 1024} KiB)")

    opener = connect or asyncssh.connect
    options: dict = {"username": user, "port": port, "known_hosts": None}
    if pins is not None:
        # The probe above pinned it on first use; this must be the same host.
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
    except Exception as exc:  # noqa: BLE001 — asyncssh raises a family of these
        if is_host_key_mismatch(exc):
            raise InstallError(
                HOST_KEY_CHANGED_MESSAGE.format(host=host), code="host_key_changed"
            ) from exc
        raise InstallError(f"Could not connect to {host}: {exc}", code="unreachable") from exc

    async with connection:
        await _upload(connection, payload)
        result.steps.append("uploaded")

        step("Unpacking")
        # `sudo` on the removal, because the previous run's `pip install` ran
        # as root inside this tree and left `build/` and `*.egg-info/` owned by
        # it. An unprivileged `rm -rf` cannot clear those, so the *second*
        # install failed at unpack — the first one had nothing to delete. Only
        # a real re-run finds this, which is the argument for doing one.
        await _run(
            connection,
            f"sudo -n rm -rf {REMOTE_DIR} && mkdir -p {REMOTE_DIR} && "
            f"tar -xzf {REMOTE_TARBALL} -C {REMOTE_DIR}",
            "unpack",
        )
        result.steps.append("unpacked")

        step("Installing — this can take a few minutes on a slow card")
        # The token goes in the environment, not the command line.
        #
        # `/proc/<pid>/cmdline` is world-readable, so a token passed as an
        # argument is one any local user on the panel can read for as long as
        # the install runs. `sudo -n env` carries it across the privilege
        # boundary without it ever appearing in `ps`.
        #
        # Without this the whole point of provisioning was missing: the server
        # minted a token, used it only to build the kiosk URL, and left
        # `device_token = "CHANGE-ME"` in the agent's config — so every install
        # still ended with somebody opening an SSH session to paste it in.
        #
        # The discovery secret rides the same way and for the same reason: it
        # is what lets the agent tell this server from a rogue answering mDNS
        # during an outage, and an agent without it never adopts anything.
        secrets_env = [
            f"HADASH_DEVICE_TOKEN={shlex.quote(device_token)}" if device_token else "",
            f"HADASH_DISCOVERY_SECRET={shlex.quote(discovery_secret)}"
            if discovery_secret
            else "",
        ]
        carried = " ".join(part for part in secrets_env if part)
        env = f"env {carried} " if carried else ""
        try:
            await _install_detached(
                connection,
                "sudo -n "
                + env
                + install_command(
                    panel_id=panel_id,
                    server_url=server_url,
                    kiosk_url=kiosk_url,
                    desktop_user=probe.kiosk_user,
                    tier=probe.tier,
                    pc=is_pc(probe.arch),
                    memory_mb=probe.memory_mb,
                    rotate=rotate,
                    timezone=timezone,
                    replace_desktop=probe.desktop_to_replace,
                ),
                on_progress=step,
                on_marker=marker,
                poll=poll_seconds,
            )
        except InstallError:
            if seen & _AFTER_TOKEN:
                token_written()
            # The copy of the agent never stays in /tmp on a Pi whose install
            # failed; the log does, for whoever looks into why.
            await _run(
                connection,
                f"sudo -n rm -rf {REMOTE_DIR} {REMOTE_TARBALL} {REMOTE_RC}",
                "cleanup",
                check=False,
            )
            raise
        token_written()
        result.steps.append("installed")

        if probe.kiosk_mode == "desktop" and not probe.kiosk_devtools:
            step("Opening the browser's DevTools port")
            added = await _run(
                connection, f"sudo -n sh -c {shlex.quote(devtools_command())}",
                "devtools", check=False,
            )
            if "added" in added:
                result.steps.append("devtools-port-added")
                result.warnings.append(
                    "Added --remote-debugging-port to the existing kiosk launcher. "
                    "Restart the kiosk for navigate, reload and the on-screen "
                    "keyboard to start working."
                )

        # Started, not just enabled.
        #
        # `install.sh` deliberately stops short, because historically the
        # config still needed a token pasting in by hand and starting an agent
        # that cannot authenticate only fills a journal. Now that the token is
        # written there is nothing left for a person to do, and a panel that
        # needs one more command is not provisioned.
        stage("connect")
        if device_token:
            step("Starting the agent")
            await _run(
                connection, "sudo -n systemctl restart hadash-agent", "start", check=False
            )

        # The kiosk, too, when the Pi is not about to restart: a new Pi's is
        # enabled but not yet running, and a panel already on a wall is still
        # showing the address with the token this install just replaced. A few
        # seconds of blank screen, which the guide says before it starts.
        if device_token and not reboot and probe.kiosk_mode == "own":
            step("Restarting the screen")
            await _run(
                connection, "sudo -n systemctl restart hadash-kiosk", "kiosk", check=False
            )

        step("Checking it came up")
        # `is-active` and not the installer's own exit code: a script that
        # finished is not a service that is running, and the whole point of
        # doing this from the admin is that nobody is standing at the panel to
        # notice the difference.
        active = await _run(
            connection, "systemctl is-active hadash-agent", "verify", check=False
        )
        result.agent_active = active.strip() == "active"

        # Left behind otherwise, holding a copy of the agent source in a
        # world-readable /tmp on every panel we ever touch. The log goes too
        # once the install worked (a failed one keeps it, for whoever looks).
        await _run(
            connection,
            f"sudo -n rm -rf {REMOTE_DIR} {REMOTE_TARBALL} {REMOTE_RC} {REMOTE_LOG}",
            "cleanup",
            check=False,
        )

        # Once, on a new Pi, and only when everything came up: the boot path
        # is the one thing a running install cannot show. A unit can start on
        # demand and never at boot (an ordering cycle is resolved by deleting
        # the job), so the guide's last step waits for the Pi to come back by
        # itself. Detached, so the reboot does not wait on this connection.
        if reboot and result.agent_active:
            stage("restart")
            step("Restarting the Pi")
            await _run(
                connection,
                "sudo -n setsid nohup sh -c 'sleep 3; systemctl reboot' "
                ">/dev/null 2>&1 < /dev/null &",
                "reboot",
                check=False,
            )
            result.rebooted = True

    if not result.agent_active:
        result.warnings.append(
            "The installer finished but hadash-agent is not active. Check "
            "`journalctl -u hadash-agent` on the panel."
        )

    log.info(
        "host_installed",
        host=host,
        panel=panel_id,
        kiosk_mode=result.kiosk_mode,
        active=result.agent_active,
    )
    return result


__all__ = [
    "AGENT_DIR",
    "InstallError",
    "InstallResult",
    "build_tarball",
    "devtools_command",
    "install_agent",
    "install_command",
]
