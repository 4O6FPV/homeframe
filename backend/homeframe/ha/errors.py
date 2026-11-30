"""Home Assistant integration errors.

These are separated by *what the operator should do about them*, because
FR-HA-1 requires an invalid token to produce "a clear error, no crash":

- `HAAuthError`     → your token is wrong. Fix it in the wizard. Never retried.
- `HAConnectionError` → HA is unreachable. Retried forever with backoff.
- `HACommandError`  → HA rejected one command. The connection is fine.
"""

from __future__ import annotations

from typing import Any


class HAError(Exception):
    """Base for all Home Assistant integration failures."""


class HAConnectionError(HAError):
    """Could not reach HA, or the connection dropped."""


class HAAuthError(HAError):
    """HA rejected the token. Retrying will not help."""


class HANotConnected(HAError):
    """A command was issued while the upstream connection was down."""


class HACommandError(HAError):
    """HA returned `success: false` for a command."""

    def __init__(self, code: str, message: str, *, command: str | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.command = command


class HAInvalidURL(HAError):
    """The configured Home Assistant URL is not usable."""


def command_error_from_result(result: dict[str, Any], command: str | None) -> HACommandError:
    error = result.get("error") or {}
    return HACommandError(
        code=str(error.get("code", "unknown_error")),
        message=str(error.get("message", "Home Assistant returned an error")),
        command=command,
    )
