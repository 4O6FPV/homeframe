"""Signing in to a new Pi once, so nobody has to again.

The guide's sign-in step. It takes the username and password chosen in
Raspberry Pi Imager (or a pasted private key), and with them does the two
things that used to be a person in a terminal:

  - puts this server's own key on the Pi (provision/serverkey.py), then signs
    in again *with that key* to prove it works before saying so;
  - makes sure the user can run the installer's admin commands without a
    password prompt. Raspberry Pi OS already arranges that for the user Imager
    creates; where it has not, and a password was given, the password grants
    it once (over stdin, never on a command line) and is then dropped.

After this the password is not needed for anything, and it is not kept: it
lives for the length of this one call. The host key is pinned on this first
contact (provision/hostkeys.py), so every later sign-in is checked against it.
"""

from __future__ import annotations

import asyncio
import re
import shlex
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.provision.hostkeys import HOST_KEY_CHANGED_MESSAGE, is_host_key_mismatch
from homeframe.provision.probe import CONNECT_TIMEOUT, ProbeError, _explain
from homeframe.provision.serverkey import authorize_command

log = get_logger(__name__)

COMMAND_TIMEOUT = 30
#: A Linux user name, and nothing a sudoers line or a shell could read as more.
_USER = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


@dataclass
class SignIn:
    host: str
    user: str
    #: This server's key is on the Pi and a key sign-in was proven.
    key_installed: bool = False
    #: The user can run the installer's commands without a prompt.
    can_sudo: bool = False
    #: That had to be arranged here (Raspberry Pi OS usually has it already).
    sudo_granted: bool = False
    #: The Pi had never been seen before, so its identity was just recorded.
    first_contact: bool = False

    def to_public(self) -> dict:
        return {
            "host": self.host,
            "user": self.user,
            "key_installed": self.key_installed,
            "can_sudo": self.can_sudo,
            "sudo_granted": self.sudo_granted,
            "first_contact": self.first_contact,
        }


def grant_sudo_command(user: str) -> str:
    """A sudoers drop-in for `user`, checked by visudo before it can count.

    A broken sudoers file locks everybody out of sudo, which on a Pi with no
    keyboard is a re-flash, so the file is written aside, checked, and only
    then moved into place. 0440 is what sudo requires to read it at all.
    """
    if not _USER.match(user):
        raise ProbeError(f"{user!r} is not a user name this can set up.", code="bad_user")
    line = shlex.quote(f"{user} ALL=(ALL) NOPASSWD: ALL")
    target = f"/etc/sudoers.d/010-hadash-{user}"
    return (
        f"sudo -S -p '' sh -c \"printf '%s\\n' {line} > {target}.new && "
        f"chmod 0440 {target}.new && visudo -cf {target}.new >/dev/null && "
        f"mv {target}.new {target} || {{ rm -f {target}.new; exit 1; }}\""
    )


async def _run(connection, command: str, *, stdin: str | None = None) -> tuple[int, str]:
    result = await asyncio.wait_for(
        connection.run(command, check=False, input=stdin), COMMAND_TIMEOUT
    )
    return getattr(result, "exit_status", 0) or 0, (result.stdout or "").strip()


async def _connect(opener, host: str, options: dict) -> Any:
    try:
        return await asyncio.wait_for(opener(host, **options), CONNECT_TIMEOUT)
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


async def sign_in(
    host: str,
    user: str,
    *,
    public_line: str,
    server_key: Any,
    password: str | None = None,
    client_key: Any = None,
    port: int = 22,
    pins=None,
    connect=None,
) -> SignIn:
    """Sign in with what the person typed, leave this server's key, prove it."""
    import asyncssh

    opener = connect or asyncssh.connect
    base: dict = {"username": user, "port": port, "known_hosts": None}
    first_contact = pins is not None and not pins.get(host, port)
    if pins is not None:
        base.update(pins.connect_options(host, port))
    typed = dict(base)
    if password:
        typed["password"] = password
    if client_key is not None:
        typed["client_keys"] = [client_key]

    result = SignIn(host=host, user=user, first_contact=first_contact)
    connection = await _connect(opener, host, typed)
    if pins is not None:
        pins.remember(connection, host, port)
    async with connection:
        status, said = await _run(connection, authorize_command(public_line))
        if status != 0 or "authorized" not in said:
            raise ProbeError(
                f"Signed in to {host}, but could not save this server's key there.",
                code="key_not_saved",
            )
        status, _ = await _run(connection, "sudo -n true")
        result.can_sudo = status == 0
        if not result.can_sudo and password:
            status, _ = await _run(connection, grant_sudo_command(user), stdin=password + "\n")
            result.sudo_granted = result.can_sudo = status == 0

    # Proven, not assumed: a second sign-in with nothing but the key. A home
    # directory sshd will not read from (StrictModes) fails here, while the
    # password that would hide it is still in hand to say so.
    proven = dict(base)
    if pins is not None:
        proven.update(pins.connect_options(host, port))
    proven["client_keys"] = [server_key]
    try:
        check = await _connect(opener, host, proven)
    except ProbeError as exc:
        raise ProbeError(
            f"Saved this server's key on {host}, but signing in with it did not work "
            f"({exc}).",
            code="key_refused",
        ) from exc
    async with check:
        result.key_installed = True

    log.info(
        "provision_signed_in",
        host=host,
        key_installed=result.key_installed,
        can_sudo=result.can_sudo,
        sudo_granted=result.sudo_granted,
    )
    return result
