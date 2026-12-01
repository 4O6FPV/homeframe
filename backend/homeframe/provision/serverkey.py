"""This server's own SSH key, which it puts on each Pi it sets up.

The guide asks for a Pi's password exactly once. It is used to place this key
in the Pi's `~/.ssh/authorized_keys`, and from then on every probe, install
and re-install signs in with the key instead — so the password is never
needed again and never kept: not on disk, not in the job, not in a log.

One key for the whole server, generated on first use and held in the
encrypted secret store (storage/secrets.py) beside the HA token, for the same
reason that token lives there: a private key in a plain file is the one thing
on this box worth stealing. ed25519, because it is short, fast on a Pi Zero and
what OpenSSH on Raspberry Pi OS prefers.
"""

from __future__ import annotations

import shlex
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

#: The secret store's name for it (a key name, not a credential).
SERVER_KEY = "provision.ssh_key"
#: What the key says it is on the Pi, so a person reading authorized_keys
#: knows whose line it is and that removing it is how to revoke this server.
COMMENT = "hadash-server"


def server_key(store: SecretStore) -> Any:
    """The private key, minted and stored the first time it is asked for."""
    import asyncssh

    text = store.get(SERVER_KEY)
    if text:
        return asyncssh.import_private_key(text)
    key = asyncssh.generate_private_key("ssh-ed25519", comment=COMMENT)
    store.set(SERVER_KEY, key.export_private_key("openssh").decode())
    log.info("provision_key_created")
    return key


def public_line(store: SecretStore) -> str:
    """The `authorized_keys` line: type, key and comment, one line."""
    key = server_key(store)
    return key.export_public_key("openssh").decode().strip()


def authorize_command(line: str) -> str:
    """Add `line` to the signed-in user's authorized_keys, once.

    Idempotent, because the guide will be re-run against a Pi it already set
    up: matched on the key itself (the middle field), so a line whose comment
    was edited by hand is still recognized and not added twice. The modes are
    the ones sshd insists on (StrictModes); a home directory OpenSSH would
    refuse to read from is a key that silently never works.
    """
    body = line.split()[1] if len(line.split()) > 1 else line
    quoted = shlex.quote(line)
    return (
        "umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && "
        f"{{ grep -qF {shlex.quote(body)} ~/.ssh/authorized_keys "
        f"|| printf '%s\\n' {quoted} >> ~/.ssh/authorized_keys; }} && "
        "chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys && echo authorized"
    )
