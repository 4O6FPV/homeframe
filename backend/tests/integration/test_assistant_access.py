"""What a connected assistant may do, changed in place, stepped up for a while
and taken back; and the proposals beyond a board's tiles (#239;
automation/access.py, api/assistant_access.py).

What it must hold to: an assistant never gains anything without an adult's
yes in an admin session; it can ask, and asking changes nothing; an adult
approves what was asked or less, never more, for a while or for good; taking
a scope back, or changing a connected assistant's scopes, works at once on
the token it already holds; a proposed rule only ever shows things; and
every decision is in Activity.
"""

from __future__ import annotations

import json
import time

import pytest

from homeframe.automation import access
from homeframe.core.ratelimit import RateLimiter
from homeframe.tv import pubsub
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import lights, window_board
from tests.integration.test_mcp_oauth import connect, refresh


@pytest.fixture(autouse=True)
def quiet(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))

    async def broadcast(message, rooms=None):
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)
    monkeypatch.setattr(access, "_limiter", RateLimiter(max_events=50, window_seconds=600))


@pytest.fixture
def on(admin_client) -> AdminClient:
    out = admin_client.put("/api/features/ai_assistants", json={"enabled": True})
    assert out.status_code == 200, out.text
    return admin_client


def make_key(admin: AdminClient, scopes: list[str]) -> tuple[str, str]:
    made = admin.post("/api/automation/keys", json={"name": "Helper", "scopes": scopes})
    assert made.status_code == 201, made.text
    return made.json()["id"], made.json()["token"]


def rpc(admin: AdminClient, token: str, method: str, params: dict | None = None) -> dict:
    with without_session(admin) as anyone:
        out = anyone.post(
            "/api/mcp",
            content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                "params": params or {}}),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                     "Accept": "application/json, text/event-stream"},
        )
    assert out.status_code == 200, out.text
    return out.json()


def tool(admin: AdminClient, token: str, tool_name: str, /, **arguments) -> dict:
    answer = rpc(admin, token, "tools/call", {"name": tool_name, "arguments": arguments})
    if "error" in answer:
        return {"error": answer["error"]["message"]}
    result = answer["result"]
    if result["isError"]:
        return {"error": result["content"][0]["text"]}
    return result["structuredContent"]


def tools(admin: AdminClient, token: str) -> set[str]:
    return {t["name"] for t in rpc(admin, token, "tools/list")["result"]["tools"]}


def waiting(admin: AdminClient) -> list[dict]:
    out = admin.get("/api/automation/requests")
    assert out.status_code == 200, out.text
    return out.json()["requests"]


def key_of(admin: AdminClient, key_id: str) -> dict:
    return next(k for k in admin.get("/api/automation/keys").json()["keys"] if k["id"] == key_id)


def sentences(admin: AdminClient) -> list[str]:
    return [i["sentence"] for i in admin.get("/api/activity").json()["items"]]


# --- asking changes nothing; only an adult's yes does --------------------------------


def test_asking_for_more_changes_nothing_until_an_adult_says_yes(on) -> None:
    key_id, token = make_key(on, ["read"])
    assert {"request_access", "get_my_access"} <= tools(on, token)
    assert "add_list_item" not in tools(on, token)

    asked = tool(on, token, "request_access", scopes=["lists", "delete"], hours=2,
                 reason="Add the groceries from the recipe")
    assert "adult" in asked["request"]["status"]
    # Still nothing: the key, its tools and what it may call are as they were.
    assert key_of(on, key_id)["scopes"] == ["read"]
    assert "add_list_item" not in tools(on, token)
    mine = tool(on, token, "get_my_access")
    assert mine["scopes"] == ["read"] and mine["for_a_while"] == []
    assert mine["waiting"][0]["scopes"] == ["lists", "delete"]

    (request,) = waiting(on)
    assert request["kind"] == "access" and request["name"] == "Helper"
    assert request["scopes"] == ["lists", "delete"] and request["hours"] == 2
    assert request["reason"] == "Add the groceries from the recipe"


def test_an_assistant_cannot_approve_its_own_request(on) -> None:
    key_id, token = make_key(on, ["read"])
    tool(on, token, "request_access", scopes=["lists"], reason="Groceries")
    (request,) = waiting(on)
    _client_id, tokens = connect(on, scopes=("read",))
    with without_session(on) as anyone:
        for bearer in (token, tokens["access_token"]):
            headers = {"Authorization": f"Bearer {bearer}"}
            for method, path, body in (
                ("POST", f"/api/automation/requests/{request['id']}/approve", {}),
                ("GET", "/api/automation/requests", None),
                ("PATCH", f"/api/automation/keys/{key_id}", {"scopes": ["read", "lists"]}),
                ("DELETE", f"/api/automation/access/{key_id}/read", None),
            ):
                out = anyone.request(method, path, json=body, headers=headers)
                assert out.status_code in (401, 403), (method, path, out.status_code)
    assert key_of(on, key_id)["scopes"] == ["read"]
    assert len(waiting(on)) == 1
    # No tool approves, and none is named as if it did.
    assert not [name for name in tools(on, token) if "approve" in name or "grant" in name]


def test_an_adult_approves_what_was_asked_or_less_never_more(on) -> None:
    key_id, token = make_key(on, ["read"])
    tool(on, token, "request_access", scopes=["lists", "tv"], reason="Groceries and music")
    (request,) = waiting(on)
    more = on.post(f"/api/automation/requests/{request['id']}/approve",
                   json={"scopes": ["lists", "delete"]})
    assert more.status_code == 422
    nothing = on.post(f"/api/automation/requests/{request['id']}/approve", json={"scopes": []})
    assert nothing.status_code == 422
    assert key_of(on, key_id)["scopes"] == ["read"]
    fewer = on.post(f"/api/automation/requests/{request['id']}/approve",
                    json={"scopes": ["lists"]})
    assert fewer.status_code == 200, fewer.text
    assert key_of(on, key_id)["scopes"] == ["read", "lists"]
    assert "add_list_item" in tools(on, token) and "tv_command" not in tools(on, token)
    assert waiting(on) == []
    assert any("gave “Helper” the access it asked for" in s for s in sentences(on))


def test_a_scope_home_assistant_alone_holds_can_never_be_asked_for(on) -> None:
    _key_id, token = make_key(on, ["read"])
    refused = tool(on, token, "request_access", scopes=["service_buttons"], reason="Buttons")
    assert "Not a scope" in refused["error"]
    assert waiting(on) == []


def test_access_for_a_while_ends_by_itself(on, monkeypatch) -> None:
    key_id, token = make_key(on, ["read"])
    tool(on, token, "request_access", scopes=["lists"], hours=1, reason="Groceries")
    (request,) = waiting(on)
    out = on.post(f"/api/automation/requests/{request['id']}/approve", json={"hours": 1})
    assert out.status_code == 200, out.text
    held = key_of(on, key_id)
    assert held["scopes"] == ["read"] and [t["scope"] for t in held["temporary"]] == ["lists"]
    assert "add_list_item" in tools(on, token)
    assert any("for 1 hours" in s for s in sentences(on))

    later = time.time() + 3601
    monkeypatch.setattr(time, "time", lambda: later)
    assert "add_list_item" not in tools(on, token)
    assert key_of(on, key_id)["temporary"] == []
    # Over the HTTP API, the refusal says how to ask.
    with without_session(on) as anyone:
        refused = anyone.post("/api/automation/v1/actions/add_list_item",
                              json={"list": "todo.shopping", "item": "Milk"},
                              headers={"Authorization": f"Bearer {token}"})
    assert refused.status_code == 403 and "request_access" in refused.text


def test_taking_one_scope_back_works_at_once(on) -> None:
    key_id, token = make_key(on, ["read", "lists"])
    assert "add_list_item" in tools(on, token)
    with without_session(on) as anyone:
        assert anyone.delete(f"/api/automation/access/{key_id}/lists").status_code in (401, 403)
    assert on.delete(f"/api/automation/access/{key_id}/lists").status_code == 200
    assert "add_list_item" not in tools(on, token)
    assert on.delete(f"/api/automation/access/{key_id}/lists").status_code == 404
    assert any("took a permission back from “Helper”" in s for s in sentences(on))


def test_revoking_the_key_drops_what_it_asked_for(on) -> None:
    key_id, token = make_key(on, ["read"])
    tool(on, token, "request_access", scopes=["lists"], reason="Groceries")
    assert len(waiting(on)) == 1
    assert on.delete(f"/api/automation/keys/{key_id}").status_code == 200
    assert waiting(on) == []


def test_turning_a_request_down_is_written_down(on) -> None:
    key_id, token = make_key(on, ["read"])
    tool(on, token, "request_access", scopes=["lists"], reason="Groceries")
    (request,) = waiting(on)
    assert on.post(f"/api/automation/requests/{request['id']}/deny").status_code == 200
    assert waiting(on) == [] and key_of(on, key_id)["scopes"] == ["read"]
    assert on.post(f"/api/automation/requests/{request['id']}/approve", json={}).status_code \
        == 404
    assert any("turned down a request from “Helper”" in s for s in sentences(on))


# --- a connected assistant's scopes, changed without a new sign-in ---------------------


def test_a_connected_assistants_scopes_change_in_place(on) -> None:
    client_id, tokens = connect(on, scopes=("read", "screens", "lists"))
    (assistant,) = on.get("/api/automation/keys").json()["assistants"]
    bearer = tokens["access_token"]
    assert "add_list_item" in tools(on, bearer)

    with without_session(on) as anyone:
        sneaky = anyone.patch(f"/api/automation/assistants/{assistant['id']}",
                              json={"scopes": ["read", "delete"]},
                              headers={"Authorization": f"Bearer {bearer}"})
        assert sneaky.status_code in (401, 403)
    narrowed = on.patch(f"/api/automation/assistants/{assistant['id']}",
                        json={"scopes": ["read", "screens"], "name": "Kitchen helper"})
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["scopes"] == ["read", "screens"]
    # The token it already holds lost the scope now, not at its next refresh.
    assert "add_list_item" not in tools(on, bearer)
    # And no refresh brings it back.
    again = refresh(on, client_id, tokens["refresh_token"], scope="read lists")
    assert again.status_code == 400

    widened = on.patch(f"/api/automation/assistants/{assistant['id']}",
                       json={"scopes": ["read", "screens", "tv"]})
    assert widened.status_code == 200
    assert "tv_command" in tools(on, bearer)
    unknown = on.patch(f"/api/automation/assistants/{assistant['id']}",
                       json={"scopes": ["service_buttons"]})
    assert unknown.status_code == 422
    assert any("changed what the assistant “Kitchen helper” may do" in s
               for s in sentences(on))


def test_a_connected_assistant_steps_up_and_gives_it_back(on) -> None:
    _client_id, tokens = connect(on, scopes=("read",))
    bearer = tokens["access_token"]
    asked = tool(on, bearer, "request_access", scopes=["lists"], hours=3, reason="Groceries")
    assert asked["ok"] is True
    (request,) = waiting(on)
    assert request["owner_kind"] == "assistant"
    assert on.post(f"/api/automation/requests/{request['id']}/approve",
                   json={"hours": 3}).status_code == 200
    assert "add_list_item" in tools(on, bearer)
    (assistant,) = on.get("/api/automation/keys").json()["assistants"]
    assert [t["scope"] for t in assistant["temporary"]] == ["lists"]
    assert on.delete(f"/api/automation/access/{assistant['id']}/lists").status_code == 200
    assert "add_list_item" not in tools(on, bearer)


# --- proposals beyond a board's tiles --------------------------------------------------


RULE = {
    "name": "Dryer done",
    "trigger": {"type": "entity_state", "entity_id": "binary_sensor.dryer", "to": "off"},
    "action": {"type": "toast", "message": "The dryer is done"},
    "reason": "So nobody forgets the laundry",
}


def test_a_proposed_rule_waits_then_an_approval_saves_it(on) -> None:
    _key_id, token = make_key(on, ["read"])
    assert "propose_rule" not in tools(on, token)
    _key_id, token = make_key(on, ["read", "rules"])
    made = tool(on, token, "propose_rule", **RULE)
    assert made["ok"] is True, made
    assert on.get("/api/rules").json()["rules"] == []
    (request,) = waiting(on)
    assert request["kind"] == "rule" and request["rule"]["name"] == "Dryer done"
    out = on.post(f"/api/automation/requests/{request['id']}/approve", json={})
    assert out.status_code == 200, out.text
    (rule,) = on.get("/api/rules").json()["rules"]
    assert rule["name"] == "Dryer done" and rule["action"]["message"] == "The dryer is done"
    assert rule["id"] == "dryer-done"
    assert any("approved a rule proposed by “Helper”" in s for s in sentences(on))


def test_a_proposed_rule_can_say_who_must_be_home(on, app) -> None:
    """The board presence rules' selectors (who is home, who is away) in a
    proposal: stored as the rule's conditions, shown to the adult by name,
    and saved with the rule on approval."""
    from homeframe.models.person import Person

    app.state.ctx.people.save(
        Person(id="person_alex", entity_id="person.alex", display_name="Alex"))
    _key_id, token = make_key(on, ["read", "rules"])
    made = tool(on, token, "propose_rule", **{
        **RULE, "presence": {"persons_home": ["person.alex"], "persons_away": ["person.sam"]},
    })
    assert made["ok"] is True, made
    (request,) = waiting(on)
    conditions = request["rule"]["conditions"]
    assert [(c["entity_id"], c.get("state"), c.get("state_not")) for c in conditions] == [
        ("person.alex", "home", None), ("person.sam", None, "home")]
    # By the name people go by; a person the house does not know is not shown as an id.
    assert request["names"]["people"] == {"person.alex": "Alex"}
    assert on.post(f"/api/automation/requests/{request['id']}/approve", json={}).status_code == 200
    (rule,) = on.get("/api/rules").json()["rules"]
    assert [c["entity_id"] for c in rule["conditions"]] == ["person.alex", "person.sam"]


@pytest.mark.parametrize("presence", [
    {"household": "nobody_home"},
    {"viewer": "person.alex"},
    {"viewer_home": True},
    {"network": "local"},
    {"persons_home": ["light.kitchen"]},
])
def test_a_proposed_rules_presence_is_refused_where_a_rule_cannot_say_it(on, presence) -> None:
    _key_id, token = make_key(on, ["read", "rules"])
    refused = tool(on, token, "propose_rule", **{**RULE, "presence": presence})
    assert "error" in refused, refused
    assert waiting(on) == []


@pytest.mark.parametrize("action", [
    {"type": "call_service", "service": "lock.unlock",
     "service_data": {"entity_id": "lock.front_door"}},
    {"type": "show_button", "widget": {"type": "button", "service": "cover.open_cover"}},
    {"type": "popup_widget", "widget": {"type": "camera"}},
    {"type": "toast", "message": "hi", "service": "lock.unlock"},
])
def test_a_proposed_rule_only_ever_shows_things(on, action) -> None:
    _key_id, token = make_key(on, ["read", "rules"])
    refused = tool(on, token, "propose_rule", **{**RULE, "action": action})
    assert "error" in refused, refused
    assert waiting(on) == []


def test_a_proposed_board_copy_is_made_unpublished_on_approval(on, app) -> None:
    board = "kitchen"
    made = on.put(f"/api/dashboards/{board}", json=window_board(
        board, name="Kitchen", tiles=lights("light.kitchen_main")))
    assert made.status_code == 200, made.text
    _key_id, token = make_key(on, ["read", "boards"])
    asked = tool(on, token, "propose_board_copy", board=board, name="Kitchen, evenings",
                 reason="A calmer board for the evening")
    assert asked["ok"] is True, asked
    before = {d["id"] for d in on.get("/api/dashboards").json()["dashboards"]}
    (request,) = waiting(on)
    assert request["kind"] == "board_copy" and request["copy_name"] == "Kitchen, evenings"
    out = on.post(f"/api/automation/requests/{request['id']}/approve", json={})
    assert out.status_code == 200, out.text
    after = {d["id"]: d for d in on.get("/api/dashboards").json()["dashboards"]}
    (new,) = set(after) - before
    assert after[new]["name"] == "Kitchen, evenings"
    assert app.state.ctx.dashboards.get_published(new) is None
