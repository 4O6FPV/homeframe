"""The MCP server (api/mcp.py, automation/mcp.py; docs/AUTOMATION-API.md, "MCP").

What it must hold to: off until somebody switches AI assistants on; signed in
with an automation key and nothing else; a key's tools are exactly the actions
its scopes allow, described for an assistant; a tool that cannot do it says why
in the result; a browser page elsewhere cannot reach it; and a real MCP client
(the `mcp` package's Streamable HTTP client) can use it end to end.
"""

from __future__ import annotations

import json

import pytest

from homeframe.tv import pubsub
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board

INIT = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "test", "version": "1"}},
}


@pytest.fixture(autouse=True)
def tv_quiet(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))

    async def broadcast(message, rooms=None):
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)


def make_key(admin: AdminClient, **body) -> str:
    made = admin.post("/api/automation/keys", json={"name": "Assistant", **body})
    assert made.status_code == 201, made.text
    return made.json()["token"]


def switch(admin: AdminClient, on: bool) -> None:
    out = admin.put("/api/features/ai_assistants", json={"enabled": on})
    assert out.status_code == 200, out.text


def rpc(admin: AdminClient, token: str, message, **headers):
    return admin.raw.post(
        "/api/mcp", content=json.dumps(message),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream", **headers},
    )


def call(admin: AdminClient, token: str, method: str, params: dict | None = None, id_: int = 2):
    out = rpc(admin, token, {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}})
    assert out.status_code == 200, out.text
    return out.json()


# --- the switch and the door ----------------------------------------------------------


def test_off_by_default_and_on_only_when_switched(admin_client) -> None:
    token = make_key(admin_client)
    features = {f["id"]: f for f in admin_client.get("/api/features").json()["features"]}
    assert features["ai_assistants"]["enabled"] is False
    off = rpc(admin_client, token, INIT)
    assert off.status_code == 403 and "Features" in off.json()["detail"]
    switch(admin_client, True)
    assert rpc(admin_client, token, INIT).status_code == 200
    switch(admin_client, False)
    assert rpc(admin_client, token, INIT).status_code == 403


def test_the_upgrade_migration_never_switches_it_on(tmp_path) -> None:
    from homeframe.features import registry
    from homeframe.features.gates import FeatureGates
    from homeframe.storage.json_store import JsonStore

    class Existing:
        class ha_config:  # noqa: N801 - the context's attribute
            is_configured = True

        class panels:  # noqa: N801
            @staticmethod
            def list():
                return ["a screen"]

    store = JsonStore(tmp_path / "store")
    gates = FeatureGates(store.collection("config"))
    feature = registry.load().feature("ai_assistants")
    assert feature.opt_in and not gates.enabled(feature)  # before the migration too
    assert gates.migrate(Existing, registry.load()) == "existing"
    assert not gates.enabled(feature)
    assert gates.enabled(registry.load().feature("weather"))


def test_it_needs_an_automation_key(admin_client) -> None:
    switch(admin_client, True)
    ha = admin_client.post("/api/integration/tokens", json={"name": "HA"}).json()["token"]
    with without_session(admin_client):
        assert rpc(admin_client, "hfm_wrong", INIT).status_code == 401
        refused = rpc(admin_client, ha, INIT)
        assert refused.status_code == 401
        # The challenge says where a client can sign in instead (api/oauth.py).
        challenge = refused.headers["www-authenticate"]
        assert challenge.startswith('Bearer error="invalid_token", resource_metadata="http://')


def test_a_browser_page_elsewhere_is_refused(admin_client) -> None:
    switch(admin_client, True)
    token = make_key(admin_client)
    assert rpc(admin_client, token, INIT, Origin="http://evil.example").status_code == 403
    assert rpc(admin_client, token, INIT, Origin="http://testserver").status_code == 200


def test_get_is_405_and_notifications_are_accepted_without_a_body(admin_client) -> None:
    switch(admin_client, True)
    token = make_key(admin_client)
    assert admin_client.raw.get("/api/mcp").status_code == 405
    note = rpc(admin_client, token, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert note.status_code == 202 and note.content == b""
    bad = rpc(admin_client, token, INIT, **{"MCP-Protocol-Version": "1999-01-01"})
    assert bad.status_code == 400


# --- the protocol ------------------------------------------------------------------------


def test_initialize_negotiates_and_names_the_server(admin_client) -> None:
    switch(admin_client, True)
    token = make_key(admin_client)
    result = rpc(admin_client, token, INIT).json()["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"]["name"] == "homeframe"
    assert "Locks, garage doors and alarms cannot" in result["instructions"]
    newer = {**INIT, "params": {**INIT["params"], "protocolVersion": "2099-01-01"}}
    assert rpc(admin_client, token, newer).json()["result"]["protocolVersion"] == "2025-11-25"
    assert call(admin_client, token, "ping")["result"] == {}
    assert call(admin_client, token, "nope/nothing")["error"]["code"] == -32601


def test_a_keys_tools_are_its_scopes_and_hide_what_it_cannot_use(admin_client) -> None:
    switch(admin_client, True)
    reader = make_key(admin_client, scopes=["read"])
    tools = {t["name"]: t for t in call(admin_client, reader, "tools/list")["result"]["tools"]}
    # Every key's: what it holds, and asking an adult for more (automation/access.py).
    asking = {"get_my_access", "request_access", "withdraw_request"}
    assert asking <= set(tools)
    tools = {name: t for name, t in tools.items() if name not in asking}
    assert set(tools) == {"get_screens", "get_rooms", "get_boards", "get_board",
                          "get_board_layout", "get_lists", "get_list", "get_notes",
                          "get_timers", "get_countdowns"}
    assert all(t["annotations"]["readOnlyHint"] for t in tools.values())

    full = make_key(admin_client, scopes=["read", "screens", "lists", "tv", "delete"])
    tools = {t["name"]: t for t in call(admin_client, full, "tools/list")["result"]["tools"]}
    assert "display" not in tools  # its four kinds are tools of their own
    assert {"show_message", "show_board", "add_list_item", "delete_board"} <= set(tools)
    assert "actions" not in tools["alert"]["inputSchema"]["properties"]
    assert tools["delete_board"]["annotations"]["destructiveHint"] is True
    assert tools["show_message"]["inputSchema"]["required"] == ["message"]
    for tool in tools.values():
        assert tool["inputSchema"]["type"] == "object" and len(tool["description"]) > 30


def test_a_tool_outside_the_keys_scopes_is_unknown_and_a_failure_is_a_result(
    admin_client, app
) -> None:
    switch(admin_client, True)
    reader = make_key(admin_client, scopes=["read"])
    # A real tool the key could hold: 403 with the scope to ask for (MCP
    # authorization's insufficient scope); one that does not exist: unknown.
    refused = rpc(admin_client, reader, {
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "show_message", "arguments": {"message": "hi"}}})
    assert refused.status_code == 403, refused.text
    assert 'error="insufficient_scope"' in refused.headers["www-authenticate"]
    assert 'scope="read screens"' in refused.headers["www-authenticate"]
    assert refused.json()["error"]["data"]["scope"] == "screens"
    unknown = call(admin_client, reader, "tools/call", {"name": "no_such_tool", "arguments": {}})
    assert unknown["error"]["code"] == -32602
    writer = make_key(admin_client)
    failed = call(admin_client, writer, "tools/call",
                  {"name": "show_board", "arguments": {"board": "nope", "screens": ["x"]}})
    assert failed["result"]["isError"] is True
    assert "no board" in failed["result"]["content"][0]["text"]
    done = call(admin_client, writer, "tools/call",
                {"name": "add_note", "arguments": {"text": "Back at six"}})
    assert done["result"]["isError"] is False and done["result"]["structuredContent"]["ok"]
    entry = next(e for e in app.state.ctx.audit.tail(20) if e["action"] == "automation.add_note")
    assert entry["detail"]["via"] == "mcp"
    sentences = [i["sentence"] for i in admin_client.get("/api/activity").json()["items"]]
    assert "An AI assistant with the key “Assistant” left a note." in sentences


def test_resources_are_the_houses_screens_boards_and_lists(admin_client) -> None:
    switch(admin_client, True)
    admin_client.put("/api/dashboards/hall", json=window_board("hall"))
    token = make_key(admin_client, scopes=["read"])
    resources = call(admin_client, token, "resources/list")["result"]["resources"]
    uris = {r["uri"] for r in resources}
    assert {"homeframe://screens", "homeframe://boards", "homeframe://boards/hall"} <= uris
    read = call(admin_client, token, "resources/read", {"uri": "homeframe://boards/hall"})
    body = json.loads(read["result"]["contents"][0]["text"])
    assert body["id"] == "hall"
    missing = call(admin_client, token, "resources/read", {"uri": "homeframe://garage"})
    assert missing["error"]["code"] == -32002
    templates = call(admin_client, token, "resources/templates/list")["result"]
    assert {t["uriTemplate"] for t in templates["resourceTemplates"]} == {
        "homeframe://boards/{board}", "homeframe://lists/{list}"}


# --- a real client ------------------------------------------------------------------------


def test_a_real_mcp_client_connects_lists_tools_and_calls_one(admin_client, app) -> None:
    """The `mcp` package's own Streamable HTTP client, against this app."""
    pytest.importorskip("mcp")
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    switch(admin_client, True)
    token = make_key(admin_client)
    admin_client.put("/api/dashboards/hall", json=window_board("hall"))

    async def session() -> dict:
        http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
            headers={"Authorization": f"Bearer {token}"},
        )
        async with http, streamable_http_client(
            "http://testserver/api/mcp", http_client=http
        ) as (read, write, _session_id), ClientSession(read, write) as client:
            init = await client.initialize()
            tools = await client.list_tools()
            note = await client.call_tool("add_note", {"text": "From the client"})
            bad = await client.call_tool("start_timer", {"label": "no length"})
            resources = await client.list_resources()
            board = await client.read_resource("homeframe://boards/hall")
            return {
                "server": init.serverInfo.name,
                "version": init.protocolVersion,
                "tools": [t.name for t in tools.tools],
                "note": (note.isError, note.structuredContent),
                "bad": (bad.isError, bad.content[0].text),
                "resources": [str(r.uri) for r in resources.resources],
                "board": json.loads(board.contents[0].text)["id"],
            }

    # On the app's own event loop (the test client's), where its services live.
    got = admin_client.raw.portal.call(session)
    assert got["server"] == "homeframe" and got["version"] == "2025-11-25"
    assert "show_message" in got["tools"] and "delete_board" not in got["tools"]
    assert got["note"][0] is False and got["note"][1]["ok"] is True
    assert got["bad"][0] is True and "minutes or seconds" in got["bad"][1]
    assert "homeframe://boards/hall" in got["resources"]
    assert got["board"] == "hall"
