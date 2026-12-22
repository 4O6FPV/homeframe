"""The MCP server's front door: `/api/mcp`, MCP's Streamable HTTP transport
(docs/AUTOMATION-API.md, "MCP"; the protocol is automation/mcp.py).

- **POST** carries one JSON-RPC message (or, from an older client, a batch).
  A request is answered in the response, as `application/json`; a
  notification or a response is accepted with 202 and no body.
- **GET** would open a stream for messages the server starts. This server
  starts none, so it answers 405, which the transport allows.
- No session: no `Mcp-Session-Id` is issued, every request stands alone.

In front of the protocol, in this order: the Origin check (the transport's
DNS-rebinding rule: a browser page elsewhere must not reach a server on the
home network), the credential (`Authorization: Bearer`: an automation key
pasted into the client, or an access token the client got by signing in with
OAuth, api/oauth.py), and the feature switch: AI assistants are off until
somebody turns them on in Features, and while off this answers 403 and says so.

No credential, or a bad one, is 401 with a `WWW-Authenticate` that says where
to sign in (`resource_metadata`, RFC 9728) and what to ask for (`scope`), which
is how an MCP client finds the OAuth flow by itself. A tool the token's scopes
do not cover is 403 with `error="insufficient_scope"` and the scope to ask for
(the authorization spec's step-up), and signing in again for it asks an admin
only for what is new (api/oauth.py). An OAuth token is good
only at the address it was issued for, and only while the admin who approved
it is still one.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response

from homeframe.api import oauth as oauth_api
from homeframe.api.automation import MAX_BODY
from homeframe.api.automation_keys import MCP_PATH, mcp_enabled
from homeframe.api.integration import refused
from homeframe.auth.deps import get_context, ws_origin_allowed
from homeframe.automation import mcp
from homeframe.automation.core import Caller
from homeframe.automation.scopes import DEFAULT_SCOPES
from homeframe.core.context import AppContext
from homeframe.models.api_token import AUTOMATION_SCOPE, ApiToken
from homeframe.models.oauth_grant import ACCESS_PREFIX

router = APIRouter(tags=["mcp"])

VERSION_HEADER = "mcp-protocol-version"


def _origin(request: Request) -> None:
    # The socket gate's own rule (auth/deps.py): no Origin (every non-browser
    # client) passes; a browser's must be this server's.
    if not ws_origin_allowed(request):  # type: ignore[arg-type] - reads headers, url, app
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "This origin may not use Homeframe's MCP server."
        )


def _challenge(request: Request, ctx: AppContext, presented: bool) -> str:
    """The 401's `WWW-Authenticate`. Where OAuth is offered (assistants on, an
    address Homeframe puts its name to) it names the metadata and the scopes
    to ask for; elsewhere it is the bare scheme, as before."""
    base = oauth_api.base_or_none(request, ctx)
    if base is None:
        return "Bearer"
    parts = []
    if presented:
        parts.append('error="invalid_token"')
    parts.append(f'resource_metadata="{oauth_api.resource_metadata_url(base)}"')
    parts.append(f'scope="{" ".join(DEFAULT_SCOPES)}"')
    return "Bearer " + ", ".join(parts)


def _insufficient(
    request: Request, ctx: AppContext, token: ApiToken, needed: str, message: Any
) -> JSONResponse:
    """403 for a tool the token's scopes do not cover: MCP's authorization
    (insufficient scope): `WWW-Authenticate` names the scope to ask for, held
    ones included so the client asks for the whole set, and where the
    authorization server is. The body is the JSON-RPC error for the call."""
    asked = [s for s in catalog_scopes() if s in set(token.scopes) | {needed}]
    parts = ['error="insufficient_scope"', f'scope="{" ".join(asked)}"']
    base = oauth_api.base_or_none(request, ctx)
    if base is not None:
        parts.append(f'resource_metadata="{oauth_api.resource_metadata_url(base)}"')
    parts.append('error_description="This assistant needs more access for that tool."')
    message_id = message.get("id") if isinstance(message, dict) else None
    body = mcp.error(message_id, mcp.INVALID_REQUEST, mcp.insufficient_text(needed))
    body["error"]["data"] = {"error": "insufficient_scope", "scope": needed}
    return JSONResponse(
        body, status_code=status.HTTP_403_FORBIDDEN,
        headers={"WWW-Authenticate": "Bearer " + ", ".join(parts)},
    )


def catalog_scopes() -> list[str]:
    from homeframe.automation.scopes import SCOPES

    return [scope.id for scope in SCOPES]


def require_caller(request: Request, ctx: AppContext = Depends(get_context)) -> ApiToken:
    """Who is calling, as a key: a live automation key, or a connected
    assistant's access token (as the key-shaped caller its grant stands for).
    Else 401, written down and limited as every refused token is."""
    header = request.headers.get("authorization") or ""
    kind, _, presented = header.partition(" ")
    presented = presented.strip() if kind.lower() == "bearer" else ""
    if presented.startswith(ACCESS_PREFIX):
        base = oauth_api.base_or_none(request, ctx)
        grant = (
            ctx.oauth.grants.authenticate(presented, oauth_api.resource_of(base))
            if base is not None else None
        )
        if grant is not None:
            approver = ctx.users.get(grant.user_id)
            if approver is not None and approver.role == "admin":
                return grant.as_key()
            # Belt and braces: the account's change already ended it
            # (automation/oauth.py, `user_changed`).
            ctx.oauth.grants.revoke(grant.id)
    elif presented:
        token = ctx.api_tokens.authenticate(presented, scope=AUTOMATION_SCOPE)
        if token is not None:
            return token
    refused(request, ctx, "missing" if not header else "invalid")
    raise HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "A valid Homeframe API key or a signed-in assistant is needed (Authorization: Bearer).",
        headers={"WWW-Authenticate": _challenge(request, ctx, bool(header))},
    )


@router.post(MCP_PATH)
async def post(
    request: Request,
    _origin_ok: None = Depends(_origin),
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_caller),
) -> Response:
    if not mcp_enabled(request, ctx):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "AI assistants are switched off in Homeframe. An admin can turn them on "
            "under Features → AI assistants.",
        )
    version = request.headers.get(VERSION_HEADER)
    if version and version not in mcp.PROTOCOL_VERSIONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unsupported MCP protocol version {version}; this server speaks "
            f"{', '.join(mcp.PROTOCOL_VERSIONS)}.",
        )
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The message is too big.")
    try:
        message: Any = json.loads(raw)
    except ValueError:
        return JSONResponse(mcp.error(None, mcp.PARSE_ERROR, "Not JSON"), status_code=400)
    caller = Caller(token, "mcp", request)
    for one in message if isinstance(message, list) else [message]:
        needed = mcp.missing_scope(one, caller)
        if needed is not None:
            return _insufficient(request, ctx, token, needed, one)
    if isinstance(message, list):
        if not message or len(message) > 32:
            return JSONResponse(
                mcp.error(None, mcp.INVALID_REQUEST, "A batch holds 1 to 32 messages"),
                status_code=400,
            )
        answers = [a for a in [await mcp.handle(ctx, m, caller) for m in message] if a]
        return JSONResponse(answers) if answers else Response(status_code=202)
    answer = await mcp.handle(ctx, message, caller)
    if answer is None:
        return Response(status_code=202)
    return JSONResponse(answer)


@router.get(MCP_PATH)
@router.delete(MCP_PATH)
def no_stream() -> Response:
    """No server-started stream and no session to end (see the module doc)."""
    return Response(status_code=405, headers={"Allow": "POST"})
