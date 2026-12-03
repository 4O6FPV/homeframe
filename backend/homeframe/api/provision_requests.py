"""What the provisioning endpoints accept, and how a credential becomes a key.

Four ways to sign in to a Pi, and only one is ever stored — this server's own
key, in the encrypted secret store:

  - `password`: what Raspberry Pi Imager set. Used for one request.
  - `private_key`: a key pasted into the guide. Parsed in memory, used for
    one request, never written anywhere.
  - `key_path`: a key file already on this server (the older admin form).
  - `use_server_key`: this server's own key, which the guide's sign-in step
    put on the Pi (provision/serverkey.py). Every step after sign-in uses it.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import HTTPException, status
from pydantic import BaseModel, Field

from homeframe.core.context import AppContext
from homeframe.provision.serverkey import server_key


class ForgetHostKey(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=22, ge=1, le=65535)


class ProbeRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    user: str = Field(min_length=1, max_length=64)
    port: int = Field(default=22, ge=1, le=65535)
    # One of these. A key is preferred; a password is accepted because the
    # first contact with a fresh Pi rarely has a key on it yet.
    password: str | None = Field(default=None, max_length=1024)
    key_path: str | None = Field(default=None, max_length=1024)
    private_key: str | None = Field(default=None, max_length=16384)
    use_server_key: bool = False


class InstallRequest(ProbeRequest):
    """A probe, plus which panel this machine is going to be."""

    panel_id: str = Field(min_length=1, max_length=64)
    # The guide's questions. Absent, install.sh leaves what the Pi has.
    rotate: Literal[0, 90, 180, 270] | None = None
    # Mirrored left to right as well (with `rotate`): a screen seen in a
    # mirror, or through glass from behind (models/rotation.py).
    flip: bool = False
    timezone: str | None = Field(
        default=None, max_length=64, pattern=r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*$"
    )
    # Restart the Pi once it is installed, to prove it comes back by itself.
    # The guide asks for this on a new Pi and never on a panel already on a wall.
    reboot: bool = False
    # A Pi that starts a desktop at boot: make it a Homeframe screen only (its
    # desktop turned off at boot and kept), rather than run beside it.
    replace_desktop: bool = False


class FindRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9.\-:]+$")


class SignInRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    user: str = Field(min_length=1, max_length=64)
    port: int = Field(default=22, ge=1, le=65535)
    password: str | None = Field(default=None, max_length=1024)
    private_key: str | None = Field(default=None, max_length=16384)


def require_credential(body: Any) -> None:
    if not (
        getattr(body, "password", None)
        or getattr(body, "key_path", None)
        or getattr(body, "private_key", None)
        or getattr(body, "use_server_key", False)
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Give a password or a key to connect with.",
        )


def pasted_key(text: str) -> Any:
    """A pasted private key, parsed in memory. Its words never come back."""
    import asyncssh

    try:
        return asyncssh.import_private_key(text.strip() + "\n")
    except (asyncssh.KeyImportError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {
                "error": "That is not a private key this can use. Paste the whole "
                "key, from its BEGIN line to its END line, and use one without a "
                "passphrase.",
                "code": "bad_key",
            },
        ) from exc


def credentials(body: Any, ctx: AppContext) -> dict:
    """The keyword arguments probe_host and install_agent take for `body`."""
    require_credential(body)
    if getattr(body, "use_server_key", False):
        return {"client_key": server_key(ctx.secrets)}
    out: dict = {"password": body.password or None, "key_path": getattr(body, "key_path", None)}
    if body.private_key:
        out["client_key"] = pasted_key(body.private_key)
    return out
