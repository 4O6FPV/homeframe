"""The MCP server's protocol: JSON-RPC 2.0 messages in, answers out
(docs/AUTOMATION-API.md, "MCP"; https://modelcontextprotocol.io).

Transport-free on purpose: api/mcp.py is the Streamable HTTP front door and
hands each message here. The server is stateless (no session id, no stream
the server pushes on), which the Streamable HTTP transport allows: every
request is answered in its own HTTP response, as JSON.

Tools are the automation actions a key's scopes allow (automation/core.py),
so an assistant can never do more than the same key could over HTTP, and every
change it makes is in the audit trail under the key, via `mcp`. Resources are
the house's screens, rooms, boards and lists, read-only.
"""

from __future__ import annotations

import json
from typing import Any

from homeframe import __version__
from homeframe.automation import core
from homeframe.automation.core import ActionError, Caller
from homeframe.automation.scopes import KEY_SCOPES, READ, SERVICE_BUTTONS

#: Newest first: an unknown version from a client gets the newest.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
RESOURCE_NOT_FOUND = -32002

INSTRUCTIONS = (
    "Homeframe runs this household's wall screens, tablets and TVs: messages, cameras, "
    "boards, alerts, announcements, lists, notes, timers and countdowns. Read the screens, "
    "rooms, boards or lists first to learn their ids and names. Keep messages short and kind; "
    "people read them on a wall. Do only what the household asked for. A change to a board's "
    "tiles is a proposal: a person reviews and publishes it in Homeframe's admin, so say that "
    "it is waiting for them; so is a proposed rule or board copy. When a tool needs a "
    "permission this assistant lacks, the call is refused with insufficient_scope and the "
    "scope: sign in again asking for it (an adult approves only what is new), or ask for it "
    "with request_access and say an adult has to approve it. Locks, garage doors "
    "and alarms cannot be controlled through Homeframe. Every change is written to the "
    "household's audit log under this key."
)

#: Fields an assistant is never shown, per action, when its key cannot use them.
_HIDDEN = {"alert": (("actions", SERVICE_BUTTONS),)}

#: The fixed resources: (uri, name, the read action, description).
_RESOURCES = (
    ("homeframe://screens", "Screens", "get_screens",
     "Every wall screen, tablet and TV, with its id, room and whether it is online."),
    ("homeframe://rooms", "Rooms", "get_rooms", "The house's rooms and the screens in each."),
    ("homeframe://boards", "Boards", "get_boards", "Every board, its pages and who shows it."),
    ("homeframe://lists", "Lists", "get_lists", "Every shopping and to-do list."),
)
_TEMPLATES = (
    ("homeframe://boards/{board}", "Board", "One board's pages and tiles.", "get_board", "board"),
    ("homeframe://lists/{list}", "List", "One list's items.", "get_list", "list"),
)


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def negotiate(requested: Any) -> str:
    return requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]


def _schema(act: core.Action, caller: Caller) -> dict[str, Any]:
    schema = act.model.model_json_schema()
    for field, needs in _HIDDEN.get(act.name, ()):
        if needs not in caller.scopes:
            schema.get("properties", {}).pop(field, None)
            if field in schema.get("required", []):
                schema["required"].remove(field)
            if not any("$ref" in json.dumps(p) for p in schema.get("properties", {}).values()):
                schema.pop("$defs", None)
    schema.setdefault("type", "object")
    schema.setdefault("properties", {})
    schema.pop("title", None)
    return schema


def tools(caller: Caller) -> list[core.Action]:
    import homeframe.automation.catalog  # noqa: F401 - registers every action

    return [act for act in core.allowed(caller) if act.mcp]


def _tool(act: core.Action, caller: Caller) -> dict[str, Any]:
    return {
        "name": act.name,
        "title": act.title,
        "description": act.description,
        "inputSchema": _schema(act, caller),
        "annotations": {
            "title": act.title,
            "readOnlyHint": not act.write,
            "destructiveHint": act.destructive,
            "idempotentHint": act.idempotent or not act.write,
            # Homeframe's own house, never the open web.
            "openWorldHint": False,
        },
    }


def insufficient_text(scope: str) -> str:
    return (
        f"This assistant lacks the {scope!r} scope (insufficient_scope). Sign in again "
        f"asking for it: an adult approves only what is new. Or ask for it with "
        "request_access (an adult approves it in Homeframe)."
    )


def missing_scope(message: Any, caller: Caller) -> str | None:
    """The scope a `tools/call` needs and `caller` lacks, or None.

    The tool is real (registered for MCP) and the key could hold the scope, but
    this one does not: the transport answers it as the authorization spec asks
    (api/mcp.py: 403, `error="insufficient_scope"`), so a client can sign in
    again for the scope. A tool that does not exist, or needs nothing, is None.
    """
    import homeframe.automation.catalog  # noqa: F401 - registers every action

    if not isinstance(message, dict) or message.get("method") != "tools/call":
        return None
    params = message.get("params")
    name = params.get("name") if isinstance(params, dict) else None
    act = core.ACTIONS.get(name) if isinstance(name, str) else None
    if act is None or not act.mcp or core.may(caller, act) or act.scope not in KEY_SCOPES:
        return None
    return act.scope


async def _call(ctx: Any, params: dict[str, Any], caller: Caller) -> dict[str, Any]:
    name = params.get("name")
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise RpcError(INVALID_PARAMS, "arguments must be an object")
    if name not in {act.name for act in tools(caller)}:
        needed = missing_scope({"method": "tools/call", "params": params}, caller)
        if needed is not None:
            # Over HTTP the front door has already said 403 insufficient_scope;
            # this is the same answer for a caller that reaches here without it.
            return {
                "content": [{"type": "text", "text": insufficient_text(needed)}],
                "structuredContent": {"error": "insufficient_scope", "scope": needed},
                "isError": True,
            }
        raise RpcError(INVALID_PARAMS, f"Unknown tool: {name}")
    try:
        result = await core.run(ctx, str(name), arguments, caller)
    except ActionError as exc:
        # A tool that ran and could not do it: the assistant reads why, and
        # can correct itself (MCP's isError, not a protocol error).
        return {"content": [{"type": "text", "text": exc.message}], "isError": True}
    return {
        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
        "structuredContent": result,
        "isError": False,
    }


async def _resources(ctx: Any, caller: Caller) -> dict[str, Any]:
    if READ not in caller.scopes:
        return {"resources": []}
    out = [
        {"uri": uri, "name": name, "title": name, "description": text,
         "mimeType": "application/json"}
        for uri, name, _action, text in _RESOURCES
    ]
    for board in ctx.dashboards.list_drafts():
        out.append({"uri": f"homeframe://boards/{board.id}", "name": board.name,
                    "title": f"Board: {board.name}", "mimeType": "application/json"})
    from homeframe.automation.lists import lists_of

    for found in lists_of(ctx):
        out.append({"uri": f"homeframe://lists/{found['id']}", "name": str(found["name"]),
                    "title": f"List: {found['name']}", "mimeType": "application/json"})
    return {"resources": out}


async def _read(ctx: Any, params: dict[str, Any], caller: Caller) -> dict[str, Any]:
    uri = str(params.get("uri") or "")
    if READ not in caller.scopes:
        raise RpcError(RESOURCE_NOT_FOUND, "This key may not read the house.")
    action, arguments = None, {}
    for fixed, _name, name, _text in _RESOURCES:
        if uri == fixed:
            action = name
    for template, _name, _text, name, field in _TEMPLATES:
        prefix = template.split("{", 1)[0]
        if action is None and uri.startswith(prefix) and len(uri) > len(prefix):
            action, arguments = name, {field: uri[len(prefix):]}
    if action is None:
        raise RpcError(RESOURCE_NOT_FOUND, f"No resource {uri}")
    try:
        result = await core.run(ctx, action, arguments, caller)
    except ActionError as exc:
        raise RpcError(RESOURCE_NOT_FOUND, exc.message) from exc
    return {"contents": [{"uri": uri, "mimeType": "application/json",
                          "text": json.dumps(result, ensure_ascii=False)}]}


async def _dispatch(ctx: Any, method: str, params: dict[str, Any], caller: Caller) -> Any:
    if method == "initialize":
        return {
            "protocolVersion": negotiate(params.get("protocolVersion")),
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"listChanged": False, "subscribe": False},
            },
            "serverInfo": {"name": "homeframe", "title": "Homeframe", "version": __version__},
            "instructions": INSTRUCTIONS,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [_tool(act, caller) for act in tools(caller)]}
    if method == "tools/call":
        return await _call(ctx, params, caller)
    if method == "resources/list":
        return await _resources(ctx, caller)
    if method == "resources/templates/list":
        if READ not in caller.scopes:
            return {"resourceTemplates": []}
        return {"resourceTemplates": [
            {"uriTemplate": template, "name": name, "title": name, "description": text,
             "mimeType": "application/json"}
            for template, name, text, _action, _field in _TEMPLATES
        ]}
    if method == "resources/read":
        return await _read(ctx, params, caller)
    if method in ("prompts/list",):
        return {"prompts": []}
    raise RpcError(METHOD_NOT_FOUND, f"Method not found: {method}")


def error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}


async def handle(ctx: Any, message: Any, caller: Caller) -> dict[str, Any] | None:
    """One JSON-RPC message → its answer, or None for a notification or a
    response (nothing to answer)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return error(None, INVALID_REQUEST, "Not a JSON-RPC 2.0 message")
    method = message.get("method")
    if "id" not in message or method is None:
        # A notification (the client is initialized, or gives up on a request) or a client's
        # response: nothing here asked it anything, so nothing to answer.
        return None
    message_id = message["id"]
    params = message.get("params") or {}
    if not isinstance(method, str) or not isinstance(params, dict):
        return error(message_id, INVALID_REQUEST, "method must be a string, params an object")
    try:
        result = await _dispatch(ctx, method, params, caller)
    except RpcError as exc:
        return error(message_id, exc.code, exc.message)
    return {"jsonrpc": "2.0", "id": message_id, "result": result}
