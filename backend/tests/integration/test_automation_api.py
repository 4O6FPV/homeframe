"""The automation API, its keys and its webhooks (api/automation.py,
api/automation_keys.py; docs/AUTOMATION-API.md).

What it must hold to: a key is made by an admin, shown once, stored as a
digest, good for the automation API and nothing else, and does what its scopes
allow and no more; every change is in the audit trail; a webhook is its key's
actions behind a URL, signed when the key says so; nothing reaches a lock, a
garage door or an alarm; and Home Assistant's integration runs the same actions.
"""

from __future__ import annotations

import json
import time

import pytest

from homeframe.automation import webhooks
from homeframe.tv import pubsub
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture
def tv_sent(monkeypatch):
    sent: list[tuple[dict, list[str] | None]] = []

    async def broadcast(message, rooms=None):
        sent.append((message, rooms))
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)
    return sent


def make_key(admin: AdminClient, name: str = "Node-RED", **body) -> dict:
    made = admin.post("/api/automation/keys", json={"name": name, **body})
    assert made.status_code == 201, made.text
    return made.json()


def bearer(key: dict | str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key if isinstance(key, str) else key['token']}"}


def wall(admin: AdminClient, app, panel_id: str, room: str) -> list[dict]:
    if not admin.get("/api/dashboards").json()["dashboards"]:
        admin.put("/api/dashboards/kitchen-window", json=window_board("kitchen-window"))
        admin.post("/api/dashboards/kitchen-window/publish", params={"force": True})
    created = admin.post("/api/panels", json={
        "id": panel_id, "name": panel_id.title(), "room_id": room, "dashboard_id": "kitchen-window",
    })
    assert created.status_code == 201, created.text
    seen: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, seen.append, kind="browser")
    return seen


def act(admin: AdminClient, key: dict, name: str, body: dict | None = None):
    path = f"/api/automation/v1/actions/{name}"
    return admin.raw.post(path, headers=bearer(key), json=body or {})


def trail(app, prefix: str = "automation.") -> list[dict]:
    return [e for e in app.state.ctx.audit.tail(200) if str(e["action"]).startswith(prefix)]


# --- keys -------------------------------------------------------------------------------


def test_a_key_is_shown_once_stored_as_a_digest_and_holds_the_default_scopes(
    admin_client, settings, app
) -> None:
    key = make_key(admin_client)
    assert key["token"].startswith("hfm_") and key["scopes"] == ["read", "screens", "lists"]
    listed = admin_client.get("/api/automation/keys").json()
    assert [k["name"] for k in listed["keys"]] == ["Node-RED"]
    assert "token" not in listed["keys"][0] and "token_hash" not in listed["keys"][0]
    assert {s["id"] for s in listed["scopes"]} == {
        "read", "screens", "lists", "tv", "media", "boards", "rules", "delete"}
    assert listed["mcp"] == {"enabled": False, "path": "/api/mcp", "feature": "ai_assistants"}
    on_disk = (settings.store_dir / "api_tokens" / f"{key['id']}.json").read_text()
    assert key["token"] not in on_disk
    # Home Assistant's list does not show it, and cannot revoke it.
    assert admin_client.get("/api/integration/tokens").json()["tokens"] == []
    assert admin_client.delete(f"/api/integration/tokens/{key['id']}").status_code == 404
    made = [e for e in app.state.ctx.audit.tail(20) if e["action"] == "automation_key.create"]
    assert made and key["token"] not in json.dumps(made)


def test_only_an_admin_manages_keys_and_a_key_cannot_manage_itself(admin_client) -> None:
    key = make_key(admin_client)
    with without_session(admin_client) as anon:
        assert anon.get("/api/automation/keys").status_code in (401, 403)
        assert anon.get("/api/automation/keys", headers=bearer(key)).status_code in (401, 403)
        assert anon.post("/api/automation/keys", headers=bearer(key),
                         json={"name": "x"}).status_code in (401, 403)


def test_unknown_scopes_are_refused_and_scopes_can_be_changed(admin_client, app) -> None:
    bad = admin_client.post("/api/automation/keys", json={"name": "x", "scopes": ["locks"]})
    assert bad.status_code == 422
    sneaky = admin_client.post("/api/automation/keys",
                               json={"name": "x", "scopes": ["service_buttons"]})
    assert sneaky.status_code == 422
    key = make_key(admin_client, scopes=["read"])
    changed = admin_client.patch(f"/api/automation/keys/{key['id']}",
                                 json={"scopes": ["read", "tv"], "name": "Script"})
    assert changed.json()["scopes"] == ["read", "tv"] and changed.json()["name"] == "Script"
    assert any(e["action"] == "automation_key.change" for e in app.state.ctx.audit.tail(10))


def test_a_revoked_key_stops_at_once_and_last_used_is_kept(admin_client, app) -> None:
    key = make_key(admin_client)
    assert admin_client.raw.get("/api/automation/v1/info", headers=bearer(key)).status_code == 200
    listed = admin_client.get("/api/automation/keys").json()["keys"]
    assert listed[0]["last_used_at"]
    assert admin_client.delete(f"/api/automation/keys/{key['id']}").status_code == 200
    with without_session(admin_client) as anon:
        assert anon.get("/api/automation/v1/info", headers=bearer(key)).status_code == 401
    assert any(e["action"] == "automation_key.revoke" for e in app.state.ctx.audit.tail(10))


# --- sign-in -------------------------------------------------------------------------------


def test_keys_and_integration_tokens_open_only_their_own_api(admin_client) -> None:
    key = make_key(admin_client)
    ha = admin_client.post("/api/integration/tokens", json={"name": "Home Assistant"}).json()
    with without_session(admin_client) as anon:
        assert anon.get("/api/automation/v1/info").status_code == 401
        assert anon.get("/api/automation/v1/info", headers=bearer("hfm_nope")).status_code == 401
        assert anon.get("/api/automation/v1/info", headers=bearer(ha["token"])).status_code == 401
        assert anon.get("/api/integration/v1/info", headers=bearer(key)).status_code == 401
        assert anon.get("/api/panels", headers=bearer(key)).status_code in (401, 403)
        info = anon.get("/api/automation/v1/info", headers=bearer(key)).json()
    assert info["key"]["scopes"] == ["lists", "read", "screens"]
    assert "show_message" in info["actions"] and "tv_command" not in info["actions"]
    assert "delete_board" not in info["actions"]


# --- scopes and the trail ------------------------------------------------------------------


def test_a_key_without_a_scope_is_refused_and_the_refusal_written_down(
    admin_client, app, tv_sent
) -> None:
    key = make_key(admin_client, scopes=["read"])
    refused = act(admin_client, key, "show_message", {"message": "Hello"})
    assert refused.status_code == 403 and "screens" in refused.json()["detail"]
    entry = trail(app)[0]
    assert entry["action"] == "automation.show_message" and entry["outcome"] == "refused 403"
    assert entry["detail"]["key"] == "Node-RED" and tv_sent == []


def test_a_message_reaches_the_walls_and_tvs_and_is_audited(admin_client, app, tv_sent) -> None:
    kitchen = wall(admin_client, app, "kitchen", "kitchen")
    key = make_key(admin_client)
    out = act(admin_client, key, "show_message", {"message": "Dinner in 5", "rooms": ["kitchen"]})
    assert out.status_code == 200, out.text
    assert out.json()["walls"] == ["kitchen"]
    toast = [d for d in kitchen if d.get("type") == "toast"][-1]
    assert toast["message"] == "Dinner in 5"
    assert tv_sent[-1][0]["action"] == "show_message" and tv_sent[-1][1] == ["kitchen"]
    entry = trail(app)[0]
    assert (entry["outcome"], entry["detail"]["via"]) == ("ok", "http")
    assert entry["detail"]["input"]["message"] == "Dinner in 5"
    sentences = [i["sentence"] for i in admin_client.get("/api/activity").json()["items"]]
    assert "The API key “Node-RED” showed a message on the screens." in sentences


def test_a_key_cannot_attach_service_buttons_to_an_alert(admin_client, tv_sent) -> None:
    key = make_key(admin_client)
    out = act(admin_client, key, "alert", {
        "key": "x", "title": "Hi",
        "actions": [{"label": "Open", "service": "script.anything"}],
    })
    assert out.status_code == 403 and tv_sent == []


def test_home_assistants_lock_and_garage_buttons_are_dropped_and_the_alert_still_shows(
    admin_client, app, tv_sent
) -> None:
    ha = admin_client.post("/api/integration/tokens", json={"name": "Home Assistant"}).json()
    out = admin_client.raw.post("/api/integration/v1/alert", headers=bearer(ha["token"]), json={
        "key": "door", "title": "Front door unlocked",
        "actions": [
            {"label": "Unlock", "service": "lock.unlock", "data": {"entity_id": "lock.front"}},
            {"label": "Open garage", "service": "script.garage_open"},
            {"label": "Got it", "service": "script.ack"},
        ],
    })
    assert out.status_code == 200, out.text
    assert out.json()["dropped_buttons"] == ["Unlock", "Open garage"]
    assert out.json()["active"] is True
    buttons = tv_sent[-1][0]["data"]["actions"]
    assert [b["label"] for b in buttons] == ["Got it"]
    # The integration's calls are in the trail too, under its token, via integration.
    entry = trail(app)[0]
    assert entry["action"] == "automation.alert" and entry["detail"]["via"] == "integration"


# --- the actions -------------------------------------------------------------------------------


def test_reads_list_screens_boards_and_lists(admin_client, app) -> None:
    wall(admin_client, app, "kitchen", "kitchen")
    key = make_key(admin_client, scopes=["read"])
    get = lambda path: admin_client.raw.get(f"/api/automation/v1{path}", headers=bearer(key))  # noqa: E731
    assert {s["id"] for s in get("/screens").json()["screens"]} == {"kitchen"}
    boards = get("/boards").json()["boards"]
    assert boards[0]["id"] == "kitchen-window" and boards[0]["screens"] == ["kitchen"]
    board = get("/boards/kitchen-window").json()
    assert board["pages"] and "tiles" in board["pages"][0]
    assert get("/boards/nope").status_code == 404
    lists = get("/lists").json()["lists"]
    assert {entry["source"] for entry in lists} == {"homeframe"}
    assert get("/notes").json() == {"notes": []} and get("/timers").json() == {"timers": []}
    # Reads are not changes: nothing in the trail.
    assert trail(app) == []


def test_list_items_are_added_ticked_and_removed_by_name(admin_client, app) -> None:
    key = make_key(admin_client)
    shopping = next(entry for entry in admin_client.raw.get(
        "/api/automation/v1/lists", headers=bearer(key)).json()["lists"])
    name = shopping["name"]
    added = act(admin_client, key, "add_list_item", {"list": name, "item": "Milk"})
    assert added.status_code == 200, added.text
    items = admin_client.raw.get(f"/api/automation/v1/lists/{shopping['id']}",
                                 headers=bearer(key)).json()["items"]
    assert [(i["summary"], i["status"]) for i in items] == [("Milk", "needs_action")]
    ticked = act(admin_client, key, "complete_list_item", {"list": shopping["id"], "item": "milk"})
    assert ticked.status_code == 200 and ticked.json()["status"] == "completed"
    assert act(admin_client, key, "remove_list_item",
               {"list": name, "item": "Milk"}).status_code == 200
    assert act(admin_client, key, "add_list_item",
               {"list": "Groceries at the moon", "item": "x"}).status_code == 404


def test_notes_timers_and_countdowns(admin_client, app, tv_sent) -> None:
    key = make_key(admin_client)
    note = act(admin_client, key, "add_note", {"text": "Pick up milk", "hours": 2}).json()
    notes = admin_client.raw.get("/api/automation/v1/notes", headers=bearer(key)).json()["notes"]
    assert [n["text"] for n in notes] == ["Pick up milk"]
    assert act(admin_client, key, "remove_note", {"id": note["id"]}).status_code == 200

    timer = act(admin_client, key, "start_timer", {"minutes": 10, "label": "Pasta"}).json()["timer"]
    assert timer["label"] == "Pasta" and timer["seconds"] == 600
    assert act(admin_client, key, "start_timer", {"label": "no length"}).status_code == 422
    assert act(admin_client, key, "cancel_timer", {"id": timer["id"]}).status_code == 200

    made = act(admin_client, key, "add_countdown", {"title": "Trip", "date": "2030-07-01"}).json()
    assert act(admin_client, key, "add_countdown",
               {"title": "x", "date": "2030-02-31"}).status_code == 422
    # Removing one needs `delete`, which a new key does not hold.
    gone = act(admin_client, key, "remove_countdown", {"id": made["countdown"]["id"]})
    assert gone.status_code == 403


def test_show_board_switches_named_screens_and_goes_back_after_its_seconds(
    admin_client, app
) -> None:
    kitchen = wall(admin_client, app, "kitchen", "kitchen")
    admin_client.put("/api/dashboards/party", json=window_board("party"))
    admin_client.post("/api/dashboards/party/publish", params={"force": True})
    key = make_key(admin_client)
    out = act(admin_client, key, "show_board", {"board": "party", "screens": ["kitchen"]})
    assert out.status_code == 200, out.text
    assert out.json()["screens"] == ["kitchen"]
    switch = [d for d in kitchen if d.get("type") == "switch_dashboard"][-1]
    assert switch["dashboard_id"] == "party"
    assert act(admin_client, key, "show_board", {"board": "party"}).status_code == 422
    assert act(admin_client, key, "show_board",
               {"board": "nope", "screens": ["kitchen"]}).status_code == 404

    act(admin_client, key, "show_board", {"board": "party", "rooms": ["kitchen"], "seconds": 1})
    deadline = time.time() + 5
    while time.time() < deadline and not [d for d in kitchen if d.get("type") == "reassign"]:
        time.sleep(0.05)
    back = [d for d in kitchen if d.get("type") == "reassign"]
    assert back and back[-1]["dashboard_id"] == "kitchen-window"


def test_deleting_a_board_needs_the_delete_scope_and_can_be_put_back(admin_client, app) -> None:
    admin_client.put("/api/dashboards/spare", json=window_board("spare"))
    plain = make_key(admin_client, "Plain")
    assert act(admin_client, plain, "delete_board", {"board": "spare"}).status_code == 403
    trusted = make_key(admin_client, "Trusted", scopes=["read", "delete"])
    out = act(admin_client, trusted, "delete_board", {"board": "spare"})
    assert out.status_code == 200, out.text
    assert not app.state.ctx.dashboards.exists("spare")
    items = admin_client.get("/api/activity").json()["items"]
    undo = next(i for i in items if i.get("undo"))
    assert undo["sentence"] == "The API key “Trusted” deleted the board “Spare”."
    assert admin_client.post(f"/api/activity/restore/{undo['undo']['restore']}").status_code == 200
    assert app.state.ctx.dashboards.exists("spare")


def test_a_board_in_use_is_not_deleted(admin_client, app) -> None:
    wall(admin_client, app, "kitchen", "kitchen")
    key = make_key(admin_client, scopes=["delete"])
    out = act(admin_client, key, "delete_board", {"board": "kitchen-window"})
    assert out.status_code == 409 and "Kitchen" in out.json()["detail"]


def _online(monkeypatch) -> None:
    from homeframe.models.panel import Panel

    monkeypatch.setattr(Panel, "is_online", property(lambda self: True))


def test_next_photo_reaches_a_resting_wall_a_frame_and_says_what_it_did_not(
    admin_client, app, tv_sent, monkeypatch
) -> None:
    _online(monkeypatch)
    resting = wall(admin_client, app, "resting", "kitchen")
    plain = wall(admin_client, app, "plain", "kitchen")
    framed = wall(admin_client, app, "framed", "kitchen")
    ctx = app.state.ctx
    panel = ctx.panels.get("resting")
    ctx.panels.update("resting", {"screen": {**panel.screen.model_dump(mode="json"),
                                             "idle_mode": "photos"}})
    from homeframe.core import frames

    frames.make(ctx, "framed")
    framed.clear()
    key = make_key(admin_client)
    out = act(admin_client, key, "next_photo", {})
    assert out.status_code == 200, out.text
    got = {s["id"]: s["result"] for s in out.json()["screens"]}
    assert got == {"resting": "advanced", "plain": "not_photos", "framed": "advanced"}
    assert "is not set to show photos" in next(
        s["said"] for s in out.json()["screens"] if s["id"] == "plain")
    assert {"type": "frame", "action": "next"} in resting
    assert {"type": "frame", "action": "next"} in framed
    assert not [d for d in plain if d.get("type") == "frame"]
    assert [m["action"] for m, _ in tv_sent] == ["next_wallpaper"]

    # One room, one named screen: nothing else is touched.
    resting.clear()
    named = act(admin_client, key, "next_photo", {"screens": ["resting"]}).json()
    assert [s["id"] for s in named["screens"]] == ["resting"]
    assert len(tv_sent) == 1
    assert resting == [{"type": "frame", "action": "next"}]


def test_next_photo_says_when_a_screen_is_offline_and_needs_the_screens_scope(
    admin_client, app, tv_sent
) -> None:
    wall(admin_client, app, "resting", "kitchen")
    ctx = app.state.ctx
    panel = ctx.panels.get("resting")
    ctx.panels.update("resting", {"screen": {**panel.screen.model_dump(mode="json"),
                                             "idle_mode": "photos"}})
    key = make_key(admin_client)
    out = act(admin_client, key, "next_photo", {"screens": ["resting"]}).json()
    assert out["screens"][0]["result"] == "offline" and "offline" in out["screens"][0]["said"]
    assert out["moved_on"] == []
    lists_only = make_key(admin_client, "Lists", scopes=["read", "lists"])
    assert act(admin_client, lists_only, "next_photo", {}).status_code == 403


def test_deleting_a_list_goes_to_the_trash_and_a_person_can_put_it_back(
    admin_client, app
) -> None:
    ctx = app.state.ctx
    plain = make_key(admin_client, "Plain")
    trusted = make_key(admin_client, "Trusted", scopes=["read", "lists", "delete"])
    assert act(admin_client, plain, "add_list_item", {"list": "Shopping", "item": "Milk"}
               ).status_code == 200
    assert act(admin_client, plain, "delete_list", {"list": "Shopping"}).status_code == 403
    assert act(admin_client, trusted, "delete_list", {"list": "No such"}).status_code == 404
    out = act(admin_client, trusted, "delete_list", {"list": "Shopping"})
    assert out.status_code == 200, out.text
    assert out.json()["undo"] and ctx.local.config().list_("shopping") is None
    items = admin_client.get("/api/activity").json()["items"]
    undo = next(i for i in items if i.get("undo"))
    assert undo["sentence"] == "The API key “Trusted” deleted the list “Shopping”."
    back = admin_client.post(f"/api/activity/restore/{undo['undo']['restore']}")
    assert back.status_code == 200, back.text
    restored = ctx.local.config().list_("shopping")
    assert restored is not None and [i.summary for i in restored.items] == ["Milk"]
    assert admin_client.post(f"/api/activity/restore/{undo['undo']['restore']}").status_code == 404


def test_a_list_made_since_blocks_the_restore_and_the_admin_delete_is_kept_too(
    admin_client, app
) -> None:
    ctx = app.state.ctx
    assert admin_client.delete("/api/standalone/lists/shopping").status_code == 200
    assert ctx.local.config().list_("shopping") is None
    entry = next(i for i in admin_client.get("/api/activity").json()["items"] if i.get("undo"))
    assert admin_client.post("/api/standalone/lists", json={"name": "Shopping"}).status_code == 200
    again = admin_client.post(f"/api/activity/restore/{entry['undo']['restore']}")
    assert again.status_code == 409


# --- webhooks --------------------------------------------------------------------------------


def test_an_unsigned_webhook_runs_its_keys_actions(admin_client, app, tv_sent) -> None:
    key = make_key(admin_client, webhook=True)
    path = key["webhook_path"]
    assert "webhook_secret" not in key
    listed = admin_client.get("/api/automation/keys").json()["keys"][0]
    assert listed["webhook"] is True and path.rsplit("/", 1)[-1] not in json.dumps(listed)
    with without_session(admin_client) as anon:
        out = anon.post(path, json={"action": "show_message", "data": {"message": "Hi"}})
        assert out.status_code == 200, out.text
        assert anon.post(f"{path}/announce", json={"message": "Dinner"}).status_code == 200
        assert anon.post(path, json={"data": {}}).status_code == 422
        assert anon.post(f"{path}/tv_command", json={"command": "go_home"}).status_code == 403
        assert anon.post("/api/automation/v1/hooks/not-a-hook", json={}).status_code == 404
    vias = {e["detail"]["via"] for e in trail(app)}
    assert vias == {"webhook"}


def test_a_signed_webhook_refuses_unsigned_stale_and_replayed_calls(admin_client, tv_sent) -> None:
    key = make_key(admin_client, webhook=True, signed=True)
    path, secret = key["webhook_path"], key["webhook_secret"]
    body = json.dumps({"action": "show_message", "data": {"message": "Hi"}}).encode()

    def signed(at: str) -> dict[str, str]:
        return {"X-Homeframe-Timestamp": at, "Content-Type": "application/json",
                "X-Homeframe-Signature": webhooks.sign(secret, at, body)}

    with without_session(admin_client) as anon:
        assert anon.post(path, content=body).status_code == 401
        now = str(int(time.time()))
        assert anon.post(path, content=body, headers=signed(now)).status_code == 200
        assert anon.post(path, content=body, headers=signed(now)).status_code == 401
        stale = str(int(time.time()) - 3600)
        assert anon.post(path, content=body, headers=signed(stale)).status_code == 401

    # A new webhook: the old URL stops working.
    renewed = admin_client.post(f"/api/automation/keys/{key['id']}/webhook", json={"signed": False})
    assert renewed.status_code == 200 and renewed.json()["webhook_path"] != path
    with without_session(admin_client) as anon:
        assert anon.post(path, content=body).status_code == 404
        assert anon.post(renewed.json()["webhook_path"], content=body).status_code == 200
    admin_client.delete(f"/api/automation/keys/{key['id']}/webhook")
    with without_session(admin_client) as anon:
        assert anon.post(renewed.json()["webhook_path"], content=body).status_code == 404
