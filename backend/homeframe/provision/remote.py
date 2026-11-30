"""The SSH plumbing the installer drives: run, upload, and the detached run.

Split from `install.py`, which decides *what* to do to a Pi; this is *how* a
command reaches one and how its output comes back. Everything here talks to an
asyncssh connection (or the tests' fake of one) and nothing else.
"""

from __future__ import annotations

import asyncio
import shlex
from collections.abc import Callable

# Long. Installing apt packages onto a Pi Zero from a slow card is genuinely
# slow, and a timeout partway through an install leaves a panel in a state
# nobody asked for.
INSTALL_TIMEOUT = 1800
UPLOAD_TIMEOUT = 300
#: How often the detached installer is checked on. Slow enough not to sit on a
#: Pi 3's CPU, fast enough that a step feels live.
POLL_SECONDS = 5

REMOTE_TARBALL = "/tmp/hadash-agent-install.tar.gz"  # noqa: S108 — the target's own /tmp
REMOTE_DIR = "/tmp/hadash-agent-install"  # noqa: S108


class InstallError(Exception):
    """The install could not be completed. Carries something an admin can act on."""

    def __init__(self, message: str, *, code: str = "install_failed") -> None:
        self.code = code
        super().__init__(message)


#: Where the detached installer leaves its log and its exit status.
REMOTE_LOG = "/tmp/hadash-install.log"  # noqa: S108
REMOTE_RC = "/tmp/hadash-install.rc"  # noqa: S108


async def _install_detached(
    connection,
    command: str,
    *,
    on_progress=None,
    on_marker: Callable[[str], None] | None = None,
    poll: float = POLL_SECONDS,
) -> None:
    """Start the installer so it outlives this connection, then watch it.

    The install used to run as a plain remote command, which ties its lifetime
    to the SSH channel: when the client went away the process took a SIGHUP
    with it. That is exactly what happened on the first real install — the
    client hit a timeout at ten minutes and the Pi was left with a venv, no
    config and no unit. A half-installed panel is the state `install.sh`'s sudo
    check exists to prevent, arrived at from a direction the check cannot see.

    A browser tab closing, a proxy giving up on a long request, or this server
    restarting must not do that either. So `setsid` detaches it from the
    session, its output goes to a file, and the connection carries only the
    starting and the watching. A dropped connection now costs the *progress
    display* and nothing else — and because `install.sh` is idempotent, the
    remedy for a genuinely lost install is to run it again.
    """
    inner = f"{command} > {REMOTE_LOG} 2>&1; echo $? > {REMOTE_RC}"
    started = (
        f"rm -f {REMOTE_RC}; "
        f"setsid nohup sh -c {shlex.quote(inner)} >/dev/null 2>&1 < /dev/null &"
    )
    await _run(connection, started, "start install", check=False)

    seen = 0
    waited = 0.0
    while waited < INSTALL_TIMEOUT:
        await asyncio.sleep(poll)
        waited += max(poll, 0.001)

        # New log lines become progress, so a slow apt is visibly a slow apt
        # rather than a screen that has stopped.
        log_text = await _run(connection, f"cat {REMOTE_LOG} 2>/dev/null", "log", check=False)
        lines = [line for line in log_text.splitlines() if line.startswith("==>")]
        for line in lines[seen:]:
            said = line.removeprefix("==> ").strip()
            on_progress and on_progress(said)
            # The marker's first word is the step (provision/stages.py).
            on_marker and on_marker(said.split(" ", 1)[0])
        seen = max(seen, len(lines))

        status = (await _run(connection, f"cat {REMOTE_RC} 2>/dev/null", "rc", check=False)).strip()
        if not status:
            continue
        if status == "0":
            return
        tail = "\n".join(log_text.strip().splitlines()[-12:])
        raise InstallError(
            f"The installer exited {status} on the panel:\n{tail}", code="install_failed"
        )

    raise InstallError(
        f"The installer was still running after {INSTALL_TIMEOUT}s. It is detached, "
        f"so it may still finish — check {REMOTE_LOG} on the panel.",
        code="timeout",
    )


async def _upload(connection, payload: bytes) -> None:
    try:
        async with connection.start_sftp_client() as sftp:
            async with sftp.open(REMOTE_TARBALL, "wb") as remote:
                await asyncio.wait_for(remote.write(payload), UPLOAD_TIMEOUT)
    except Exception as exc:  # noqa: BLE001
        raise InstallError(f"Could not send the agent: {exc}", code="upload_failed") from exc


async def _run(
    connection, command: str, label: str, *, check: bool = True, timeout: float = 120
) -> str:
    try:
        result = await asyncio.wait_for(
            connection.run(command, check=False), timeout
        )
    except TimeoutError as exc:
        raise InstallError(f"`{label}` took longer than {timeout}s", code="timeout") from exc
    except Exception as exc:  # noqa: BLE001
        raise InstallError(f"`{label}` could not run: {exc}", code="install_failed") from exc

    output = (result.stdout or "") + (result.stderr or "")
    if check and getattr(result, "exit_status", 0) != 0:
        # The tail, not the whole log. An apt failure is hundreds of lines and
        # the useful one is at the end, but a single line loses the error when
        # the last line is a summary.
        tail = "\n".join(output.strip().splitlines()[-12:])
        raise InstallError(f"`{label}` failed on the panel:\n{tail}", code="install_failed")
    return output

