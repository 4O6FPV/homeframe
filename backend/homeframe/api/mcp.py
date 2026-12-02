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
home network), the API key (`Authorization: Bearer`, the automation keys), and
the feature switch: AI assistants are off until somebody turns them on in
Features, and while off this answers 403 and says so.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response

from homeframe.api.automation import MAX_BODY, require_key
from homeframe.api.automation_keys import MCP_PATH, mcp_enabled
from homeframe.auth.deps import get_context, ws_origin_allowed
from homeframe.automation import mcp
from homeframe.automation.core import Caller
from homeframe.core.context import AppContext
from homeframe.models.api_token import ApiToken

router = APIRouter(tags=["mcp"])

VERSION_HEADER = "mcp-protocol-version"


def _origin(request: Request) -> None:
    # The socket gate's own rule (auth/deps.py): no Origin (every non-browser
    # client) passes; a browser's must be this server's.
    if not ws_origin_allowed(request):  # type: ignore[arg-type] - reads headers, url, app
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "This origin may not use Homeframe's MCP server."
        )


@router.post(MCP_PATH)
async def post(
    request: Request,
    _origin_ok: None = Depends(_origin),
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_key),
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
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The message is too big.")
    try:
        message: Any = json.loads(raw)
    except ValueError:
        return JSONResponse(mcp.error(None, mcp.PARSE_ERROR, "Not JSON"), status_code=400)
    caller = Caller(token, "mcp", request)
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
