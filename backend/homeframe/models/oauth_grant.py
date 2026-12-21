"""A connected assistant: what an admin approved when an MCP client signed in
with OAuth (automation/oauth.py, api/oauth.py; docs/AUTOMATION-API.md, "MCP").

One grant per approval. It holds who the client is (as it registered), who
approved it, the scopes that person left ticked, the one address the tokens
are good for (the MCP server's, RFC 8707) and the tokens themselves, as
digests only (auth/tokens.hash_token), exactly as an API key is kept. The
access token is short-lived; the refresh token is replaced every time it is
used, and the digests of the ones already used are kept so that a second use
(a stolen copy) ends the grant.
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field

from homeframe.models.api_token import AUTOMATION_SCOPE, ID_PATTERN, ApiToken, temporary_view

OAUTH_GRANT_COLLECTION = "oauth_grants"
OAUTH_GRANT_SCHEMA_VERSION = 1

# Recognizable in a leaked log, and never mistaken for an API key (`hfm_`).
ACCESS_PREFIX = "hfo_"
REFRESH_PREFIX = "hfr_"

#: How the client got its id: a metadata document it publishes, or the older
#: dynamic registration.
CLIENT_KINDS = ("metadata", "registered")


class OAuthGrant(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    #: The name the admin gave it on the consent page (the client's own, unless changed).
    name: str = Field(min_length=1, max_length=64)
    client_id: str = Field(max_length=4096)
    client_kind: str = "metadata"
    #: The name the client itself claims: shown beside `name` when they differ.
    client_name: str = Field(default="", max_length=128)
    redirect_uri: str = Field(max_length=2048)
    #: The account that approved it. The grant works only while that account
    #: is still an admin.
    user_id: str
    scopes: list[str] = Field(default_factory=list, max_length=16)
    #: When it was approved in a session made by the identity provider: who
    #: the approver is there ("<issuer> <sub>") and a digest of that provider
    #: session (auth/oidc_logout.session_digest). A provider logout of that
    #: session, or of that person, disconnects it (api/oidc.end_sessions).
    #: None for one approved in a password session, or before this was kept.
    oidc: str | None = Field(default=None, max_length=1024)
    oidc_session: str | None = Field(default=None, max_length=64)
    #: The MCP server address the tokens are for; they are refused anywhere else.
    resource: str = Field(max_length=2048)
    created_at: str
    last_used_at: str | None = None
    access_hash: str | None = None
    access_expires_at: float = 0.0
    #: The scopes of the current access token: the grant's, or fewer when the
    #: client asked a refresh for fewer.
    access_scopes: list[str] = Field(default_factory=list, max_length=16)
    refresh_hash: str | None = None
    refresh_expires_at: float = 0.0
    #: Digests of refresh tokens already used, newest last (bounded).
    spent_refresh_hashes: list[str] = Field(default_factory=list, max_length=32)
    #: Scopes an admin gave for a while (automation/access.py): scope -> when
    #: it ends, unix seconds. They apply to whatever token it holds, at once.
    temporary: dict[str, float] = Field(default_factory=dict, max_length=16)
    schema_version: int = OAUTH_GRANT_SCHEMA_VERSION

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def public(self, approved_by: str | None = None) -> dict[str, Any]:
        """What the admin is shown. Never a token or a digest."""
        return {
            "id": self.id,
            "name": self.name,
            "client_name": self.client_name,
            "client_kind": self.client_kind,
            "client_id": self.client_id if self.client_kind == "metadata" else None,
            "redirect_uri": self.redirect_uri,
            "scopes": list(self.scopes),
            "temporary": temporary_view(
                {s: u for s, u in self.temporary.items() if u > time.time()}
            ),
            "created_at": self.created_at,
            "last_used_at": self.last_used_at,
            "approved_by": approved_by,
        }

    def as_key(self) -> ApiToken:
        """The grant in the shape the action layer runs a caller as
        (automation/core.py): the same checks, limits and audit lines as a key,
        with the current access token's scopes. Never stored."""
        return ApiToken(
            id=self.id,
            name=self.name,
            scope=AUTOMATION_SCOPE,
            token_hash="",
            created_at=self.created_at,
            created_by=self.user_id,
            last_used_at=self.last_used_at,
            scopes=list(self.access_scopes),
            temporary=dict(self.temporary),
        )
