"""The automation API — `/api/automation/v1/...` — and its webhooks
(docs/AUTOMATION-API.md).

For anything that is not Home Assistant: Node-RED, a script, another hub.
Signed in with an API key (`Authorization: Bearer`), made in the admin with the
scopes it holds (api/automation_keys.py). Every route runs an action of the
automation layer (automation/core.py), so the checks, the safety rules and the
audit trail are the ones Home Assistant's integration and the MCP server get.

    GET  /info                     the key: its name and scopes, and the actions it may run
    GET  /actions                  those actions, with their input's JSON schema
    POST /actions/{action}         run one; the body is its input
    GET  /screens /rooms /boards /boards/{board} /lists /lists/{list}
         /notes /timers /countdowns
    POST /hooks/{webhook}          a webhook: {"action": ..., "data": {...}}
    POST /hooks/{webhook}/{action} a webhook for one action; the body is its input
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from homeframe import __version__
from homeframe.api.integration import bearer_token, refused
from homeframe.auth.deps import get_context
from homeframe.automation import core, webhooks
from homeframe.automation.core import ActionError, Caller
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.api_token import AUTOMATION_SCOPE, ApiToken

log = get_logger(__name__)

API_VERSION = 1
#: A body bigger than this is not an action's input.
MAX_BODY = 64 * 1024

v1 = APIRouter(prefix=f"/api/automation/v{API_VERSION}", tags=["automation"])


def require_key(request: Request, ctx: AppContext = Depends(get_context)) -> ApiToken:
    """A live automation key as `Authorization: Bearer`, or 401."""
    return bearer_token(request, ctx, AUTOMATION_SCOPE)


async def run(ctx: AppContext, name: str, params: Any, caller: Caller) -> dict[str, Any]:
    try:
        return await core.run(ctx, name, params, caller)
    except ActionError as exc:
        raise HTTPException(exc.status, exc.message) from exc


async def json_body(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The body is too big.")
    if not raw.strip():
        return {}
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Send a JSON object.") from exc
    if not isinstance(body, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Send a JSON object.")
    return body


def _catalog(caller: Caller) -> list[dict[str, Any]]:
    import homeframe.automation.catalog  # noqa: F401 - registers every action

    return [
        {
            "name": act.name,
            "title": act.title,
            "description": act.description,
            "scope": act.scope,
            "changes": act.write,
            "input": act.model.model_json_schema(),
        }
        for act in core.allowed(caller)
    ]


# --- the key and its actions ----------------------------------------------------


@v1.get("/info")
def info(request: Request, token: ApiToken = Depends(require_key)) -> dict[str, Any]:
    caller = Caller(token, "http", request)
    return {
        "name": "Homeframe",
        "version": __version__,
        "api": API_VERSION,
        "key": {"id": token.id, "name": token.name, "scopes": sorted(caller.scopes)},
        "actions": [act["name"] for act in _catalog(caller)],
    }


@v1.get("/actions")
def actions(request: Request, token: ApiToken = Depends(require_key)) -> dict[str, Any]:
    return {"actions": _catalog(Caller(token, "http", request))}


@v1.post("/actions/{name}")
async def run_action(
    name: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_key),
) -> dict[str, Any]:
    return await run(ctx, name, await json_body(request), Caller(token, "http", request))


# --- reads, as GETs ------------------------------------------------------------------


def _reader(action: str, field: str | None = None):  # noqa: ANN202 - a route function
    async def read(
        request: Request,
        ctx: AppContext = Depends(get_context),
        token: ApiToken = Depends(require_key),
    ) -> dict[str, Any]:
        params = {field: request.path_params[field]} if field else {}
        return await run(ctx, action, params, Caller(token, "http", request))

    read.__name__ = f"read_{action}"
    return read


for _path, _action, _field in (
    ("/screens", "get_screens", None),
    ("/rooms", "get_rooms", None),
    ("/boards", "get_boards", None),
    ("/boards/{board}", "get_board", "board"),
    ("/boards/{board}/layout", "get_board_layout", "board"),
    ("/lists", "get_lists", None),
    ("/lists/{list}", "get_list", "list"),
    ("/notes", "get_notes", None),
    ("/timers", "get_timers", None),
    ("/countdowns", "get_countdowns", None),
):
    v1.add_api_route(_path, _reader(_action, _field), methods=["GET"])


# --- webhooks --------------------------------------------------------------------------


async def _hook(
    request: Request, ctx: AppContext, webhook: str, action: str | None
) -> dict[str, Any]:
    token = ctx.api_tokens.by_webhook(webhook)
    if token is None:
        refused(request, ctx, "webhook")
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such webhook.")
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The body is too big.")
    if token.webhook_signed:
        secret = ctx.secrets.get(webhooks.secret_key(token.id))
        problem = (
            "This webhook's secret is missing; make a new webhook in the admin."
            if not secret
            else webhooks.verifier.check(
                secret,
                request.headers.get(webhooks.TIMESTAMP_HEADER),
                request.headers.get(webhooks.SIGNATURE_HEADER),
                raw,
            )
        )
        if problem:
            refused(request, ctx, "webhook signature")
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, problem)
    body = await json_body(request)
    if action is None:
        action = body.get("action")
        if not isinstance(action, str) or not action:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                'Name the action: {"action": "show_message", "data": {...}}, '
                "or put it in the URL (/hooks/<id>/show_message).",
            )
        params = body.get("data") or {}
        if not isinstance(params, dict):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "data must be an object.")
    else:
        params = body
    return await run(ctx, action, params, Caller(token, "webhook", request))


@v1.post("/hooks/{webhook}")
async def hook(
    webhook: str, request: Request, ctx: AppContext = Depends(get_context)
) -> dict[str, Any]:
    return await _hook(request, ctx, webhook, None)


@v1.post("/hooks/{webhook}/{action}")
async def hook_action(
    webhook: str, action: str, request: Request, ctx: AppContext = Depends(get_context)
) -> dict[str, Any]:
    return await _hook(request, ctx, webhook, action)
