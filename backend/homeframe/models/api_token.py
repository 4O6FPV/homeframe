"""Machine API tokens — how Home Assistant's Homeframe integration signs in.

A household connects Home Assistant to Homeframe by creating a named token in
the admin ("Home Assistant") and pasting it into the integration's setup in
Home Assistant. It is sent as `Authorization: Bearer <token>` and is good for
the integration API (`/api/integration/v1/...`) and nothing else: no admin
route, no panel route and no TV route accepts it.

Same token discipline as a panel's device token (models/panel.py,
auth/tokens.py): 32 bytes of urlsafe randomness, stored only as a SHA-256
digest, the plaintext shown exactly once when it is made. A token cannot be
shown again; a lost one is revoked and a new one made.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

API_TOKEN_COLLECTION = "api_tokens"  # noqa: S105 - a directory name
API_TOKEN_SCHEMA_VERSION = 1

# What kind of token it is. `integration`: Home Assistant's Homeframe
# integration, good for /api/integration/v1 only. `automation`: an API key for
# the automation API, its webhooks and the MCP server (automation/), good for
# what its `scopes` allow and nothing else.
INTEGRATION_SCOPE = "integration"
AUTOMATION_SCOPE = "automation"

# Recognizable in a pasted config or a leaked log: `hfm_` then the random part.
TOKEN_PREFIX = "hfm_"  # noqa: S105 - a format marker, not a credential

ID_PATTERN = r"^[a-f0-9]{12}$"


class ApiToken(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=64)
    scope: str = INTEGRATION_SCOPE
    # Only the digest is persisted (auth/tokens.hash_token).
    token_hash: str
    created_at: str
    created_by: str | None = None
    # When it was last presented successfully, to the minute: enough to say
    # "this one is still in use" before revoking it, without a disk write on
    # every service call.
    last_used_at: str | None = None
    # An automation key's permissions (automation/scopes.py). An integration
    # token holds a fixed set and keeps this empty.
    scopes: list[str] = Field(default_factory=list, max_length=16)
    # The digest of the key's webhook id, when it has a webhook (only the
    # digest: the URL is a credential, shown once). The HMAC secret, when one
    # is set, is in the encrypted secret store, never here.
    webhook_hash: str | None = None
    webhook_signed: bool = False
    # Scopes an admin gave for a while (automation/access.py): scope -> when it
    # ends, unix seconds. One past its end is nothing, and is dropped on the
    # next save.
    temporary: dict[str, float] = Field(default_factory=dict, max_length=16)
    schema_version: int = API_TOKEN_SCHEMA_VERSION

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def live_temporary(self, now: float | None = None) -> dict[str, float]:
        """The temporary scopes not yet at their end."""
        at = time.time() if now is None else now
        return {scope: until for scope, until in self.temporary.items() if until > at}

    def effective_scopes(self, now: float | None = None) -> frozenset[str]:
        """What it may do this moment: its scopes and the temporary ones still running."""
        return frozenset(self.scopes) | frozenset(self.live_temporary(now))

    def public(self) -> dict[str, Any]:
        """What the admin is shown. Never the token or its digest."""
        out = {
            "id": self.id,
            "name": self.name,
            "scope": self.scope,
            "created_at": self.created_at,
            "created_by": self.created_by,
            "last_used_at": self.last_used_at,
            "scopes": list(self.scopes),
            "webhook": self.webhook_hash is not None,
            "webhook_signed": self.webhook_signed,
        }
        if self.scope == AUTOMATION_SCOPE:
            # Only a key is given scopes for a while; Home Assistant's token never.
            out["temporary"] = temporary_view(self.live_temporary())
        return out


def temporary_view(temporary: dict[str, float]) -> list[dict[str, str]]:
    """Temporary scopes as the admin lists them: each scope and when it ends."""
    return [
        {"scope": scope, "until": datetime.fromtimestamp(until, UTC).isoformat()}
        for scope, until in sorted(temporary.items(), key=lambda item: item[1])
    ]
