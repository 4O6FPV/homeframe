"""Board changes an assistant proposes and a person publishes (#71;
automation/board_drafts.py, api/board_proposals.py, docs/AUTOMATION-API.md,
"Board changes are proposals").

What it must hold to: off unless a key was given the `boards` scope; a
proposal never touches the published board or the person's draft; it is
checked as the admin's own edits are and kept small; the admin sees who asked,
why and what would change; a person's own publish carries it onto the screens
as a version that rolls back; and no key can publish or discard.
"""

from __future__ import annotations

import json

import pytest

from homeframe.automation import board_drafts
from homeframe.core.ratelimit import RateLimiter
from homeframe.tv import pubsub
from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

BOARD = "kitchen-window"
SPEAKER = "speaker:media_player.kitchen_ma"


def _state(eid: str, state: str, **attributes) -> dict:
    return {
        "entity_id": eid,
        "state": state,
        "attributes": attributes,
        "last_changed": "2026-10-28T00:00:00+00:00",
        "last_updated": "2026-10-28T00:00:00+00:00",
        "context": {"id": "01", "parent_id": None, "user_id": None},
    }


@pytest.fixture(autouse=True)
def quiet(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))

    async def broadcast(message, rooms=None):
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)
    # Each test starts with the key's allowance whole.
    monkeypatch.setattr(board_drafts, "_limiter", RateLimiter(max_events=30, window_seconds=600))


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        server = runner.mock
        server.state.entity_registry.extend(
            [
                {"entity_id": "light.kitchen_group", "original_name": "Kitchen lights",
                 "area_id": "kitchen"},
                {"entity_id": "media_player.kitchen_ma", "original_name": "Kitchen",
                 "area_id": "kitchen"},
            ]
        )
        server.state.states.update(
            {
                "light.kitchen_group": _state(
                    "light.kitchen_group", "on", entity_id=["light.kitchen_main"],
                    friendly_name="Kitchen lights",
                ),
                "media_player.kitchen_ma": _state(
                    "media_player.kitchen_ma", "idle", mass_player_type="player",
                    friendly_name="Kitchen",
                ),
            }
        )
        yield server


@pytest.fixture
def house(admin_client: AdminClient, ha: MockHA) -> AdminClient:
    """Home Assistant connected, AI assistants on, and the kitchen's window
    board published with its lights alone."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switched = admin_client.put("/api/features/ai_assistants", json={"enabled": True})
    assert switched.status_code == 200, switched.text
    made = admin_client.put(
        "/api/window/rooms/kitchen",
        json={"tiles": [{"key": "lights"}], "scenes": [], "assign": True},
    )
    assert made.status_code == 200, made.text
    assert made.json()["board_id"] == BOARD
    return admin_client


def make_key(admin: AdminClient, scopes: list[str] | None = None) -> str:
    body = {"name": "Assistant", **({"scopes": scopes} if scopes is not None else {})}
    made = admin.post("/api/automation/keys", json=body)
    assert made.status_code == 201, made.text
    return made.json()["token"]


def rpc(admin: AdminClient, token: str, method: str, params: dict | None = None) -> dict:
    out = admin.raw.post(
        "/api/mcp",
        content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream", "User-Agent": "test-client/1"},
    )
    assert out.status_code == 200, out.text
    return out.json()


def tool(admin: AdminClient, token: str, name: str, **arguments) -> dict:
    """A tool's structured result; a failure is `{"error": its words}`."""
    result = rpc(admin, token, "tools/call", {"name": name, "arguments": arguments})["result"]
    if result["isError"]:
        return {"error": result["content"][0]["text"]}
    return result["structuredContent"]


def _tiles(record: dict) -> list[dict]:
    return record["pages"][0]["widgets"][0]["config"]["tiles"]


def _proposal(admin: AdminClient) -> dict | None:
    out = admin.get(f"/api/dashboards/{BOARD}/proposal")
    assert out.status_code == 200, out.text
    return out.json()["proposal"]


def _add_speaker(admin: AdminClient, key: str, **more) -> dict:
    return tool(admin, key, "propose_tile_add", board=BOARD, tile=SPEAKER,
                reason="Music within reach while cooking", **more)


# --- off by default --------------------------------------------------------------------


def test_proposing_needs_a_scope_no_new_key_has(house: AdminClient) -> None:
    scopes = {s["id"]: s for s in house.get("/api/automation/keys").json()["scopes"]}
    assert scopes["boards"]["default"] is False
    plain = make_key(house)
    tools = {t["name"] for t in rpc(house, plain, "tools/list")["result"]["tools"]}
    assert "get_board_layout" in tools
    assert not {t for t in tools if t.startswith("propose_")} and "get_tile_catalog" not in tools
    refused = house.raw.post(
        "/api/mcp",
        content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "propose_tile_add",
            "arguments": {"board": BOARD, "tile": SPEAKER, "reason": "Because"}}}),
        headers={"Authorization": f"Bearer {plain}", "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"},
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["data"] == {"error": "insufficient_scope", "scope": "boards"}
    assert _proposal(house) is None

    trusted = make_key(house, ["read", "boards"])
    listed = {t["name"]: t for t in rpc(house, trusted, "tools/list")["result"]["tools"]}
    assert {"get_tile_catalog", "propose_tile_add", "propose_tile_remove", "propose_tile_move",
            "propose_tile_rebind", "withdraw_board_proposal"} <= set(listed)
    # No scope lets a key publish.
    assert not [name for name in listed if "publish" in name]
    assert "person" in listed["propose_tile_add"]["description"]
    assert listed["get_tile_catalog"]["annotations"]["readOnlyHint"] is True


# --- the catalog and the board as an assistant reads it ---------------------------------


def test_the_catalog_offers_the_rooms_tiles_and_never_a_door(house: AdminClient) -> None:
    key = make_key(house, ["read", "boards"])
    catalog = tool(house, key, "get_tile_catalog", board=BOARD)
    assert catalog["room"]["id"] == "kitchen" and catalog["limits"] == {"tiles": 6}
    offered = {entry["tile"]: entry for entry in catalog["available"]}
    assert offered["lights"]["on_board"] is True and offered["lights"]["kind"] == "light"
    assert offered[SPEAKER]["on_board"] is False
    assert offered[SPEAKER]["entity"] == "media_player.kitchen_ma"
    assert {kind["role"] for kind in catalog["kinds"]} >= {"lights", "camera", "timer"}
    # The garage's own room: its door is not a tile an assistant may propose.
    garage = tool(house, key, "get_tile_catalog", board=BOARD, room="Garage")
    assert garage["room"]["id"] == "garage"
    told = json.dumps(garage["available"])
    assert "garage_door" not in told and "lock." not in told
    refused = tool(house, key, "propose_tile_add", board=BOARD, room="garage",
                   tile="garage:cover.garage_door", reason="Open the garage from the kitchen")
    assert "not a tile this room offers" in refused["error"]
    assert _proposal(house) is None


def test_the_layout_names_each_tile_and_says_what_is_waiting(house: AdminClient) -> None:
    key = make_key(house, ["read", "boards"])
    layout = tool(house, key, "get_board_layout", board="Kitchen (window)")
    assert layout["board"] == BOARD and layout["rooms"] == ["kitchen"]
    tiles = [(t["position"], t["tile"], t["kind"]) for t in layout["tiles"]]
    assert tiles == [(1, "light", "light")]
    assert layout["tiles"][0]["size"] == "auto" and layout["proposal"] is None
    _add_speaker(house, key)
    waiting = tool(house, key, "get_board_layout", board=BOARD)
    assert [t["tile"] for t in waiting["tiles"]] == ["light"], "the board itself is as it was"
    assert len(waiting["proposal"]["tiles"]) == 2 and "person" in waiting["proposal"]["status"]


# --- a proposal touches nothing --------------------------------------------------------


def test_a_proposal_changes_neither_the_screens_nor_the_draft(house: AdminClient, app) -> None:
    key = make_key(house, ["read", "boards"])
    draft_before = house.get(f"/api/dashboards/{BOARD}").json()
    live_before = app.state.ctx.dashboards.get_published(BOARD).to_record()

    made = _add_speaker(house, key, position=1, size="l", label="Music")
    assert made["ok"] is True
    assert made["proposal"]["changes"]["added"] == ["Music"]
    assert [t["tile"] for t in made["proposal"]["tiles"]] == [
        "media:media_player.kitchen_ma", "light",
    ]

    assert house.get(f"/api/dashboards/{BOARD}").json() == draft_before
    assert app.state.ctx.dashboards.get_published(BOARD).to_record() == live_before

    waiting = _proposal(house)
    assert waiting is not None
    assert waiting["by"] == {"key": "Assistant", "via": "mcp", "client": "test-client/1"}
    assert waiting["reasons"] == ["Music within reach while cooking"]
    assert waiting["summary"]["added"] == ["Music"] and waiting["summary"]["count"] >= 1
    assert waiting["outdated"] is False and waiting["in_draft"] is False
    listed = {d["id"]: d for d in house.get("/api/dashboards").json()["dashboards"]}
    assert listed[BOARD]["proposal"] is True

    entry = next(e for e in app.state.ctx.audit.tail(30)
                 if e["action"] == "automation.propose_tile_add")
    assert entry["target"] == BOARD and entry["detail"]["via"] == "mcp"
    sentences = [i["sentence"] for i in house.get("/api/activity").json()["items"]]
    assert ("An AI assistant with the key “Assistant” proposed adding a tile to a board."
            in sentences)


def test_one_proposal_per_board_is_amended_and_can_be_withdrawn(house: AdminClient) -> None:
    key = make_key(house, ["read", "boards"])
    _add_speaker(house, key)
    moved = tool(house, key, "propose_tile_move", board=BOARD, tile="Kitchen lights",
                 size="s", hidden=True, reason="The lights are on a switch by the door")
    assert moved["proposal"]["changes"]["hidden"] == ["Kitchen lights"]
    waiting = _proposal(house)
    assert waiting["reasons"] == ["Music within reach while cooking",
                                  "The lights are on a switch by the door"]
    assert waiting["summary"]["added"] == ["Kitchen speaker"]
    assert waiting["summary"]["resized"] == [{"tile": "Kitchen lights", "size": "s"}]
    # Taking the tile off again and putting the lights back leaves nothing to review.
    tool(house, key, "propose_tile_remove", board=BOARD, tile="media:media_player.kitchen_ma",
         reason="On second thought")
    back = tool(house, key, "propose_tile_move", board=BOARD, tile="light", size="auto",
                hidden=False, reason="As it was")
    assert back["proposal"] is None and _proposal(house) is None
    _add_speaker(house, key)
    assert tool(house, key, "withdraw_board_proposal", board=BOARD)["withdrawn"] is True
    assert _proposal(house) is None


def test_a_proposal_is_kept_small_and_checked(house: AdminClient, monkeypatch) -> None:
    key = make_key(house, ["read", "boards"])
    wordy = tool(house, key, "propose_tile_add", board=BOARD, tile=SPEAKER, reason="x" * 201)
    assert "reason" in wordy["error"]
    twice = tool(house, key, "propose_tile_add", board=BOARD, tile="lights", reason="More light")
    assert "already on the board" in twice["error"]
    other_kind = tool(house, key, "propose_tile_rebind", board=BOARD, tile="light", to=SPEAKER,
                      reason="Music in place of the lights")
    assert "own kind" in other_kind["error"]
    assert "no tile" in tool(house, key, "propose_tile_remove", board=BOARD, tile="fridge",
                             reason="Not needed")["error"]
    assert _proposal(house) is None
    # A few calls per key, then it waits.
    monkeypatch.setattr(board_drafts, "_limiter", RateLimiter(max_events=1, window_seconds=600))
    assert _add_speaker(house, key)["ok"] is True
    assert "Too many board proposals" in tool(
        house, key, "propose_tile_move", board=BOARD, tile="light", size="l", reason="Bigger"
    )["error"]


# --- a person reviews and publishes ------------------------------------------------------


def _review(admin: AdminClient) -> dict:
    """What the editor's Review does: the proposal's tiles and arrangement into the draft."""
    waiting = _proposal(admin)
    draft = admin.get(f"/api/dashboards/{BOARD}").json()
    draft["pages"][0]["widgets"][0]["config"]["tiles"] = waiting["tiles"]
    draft["arrange"] = waiting["arrange"]
    return draft


def test_a_persons_publish_carries_it_and_history_rolls_it_back(house: AdminClient, app) -> None:
    ctx = app.state.ctx
    key = make_key(house, ["read", "boards"])
    first = ctx.dashboards.get_published(BOARD).version
    _add_speaker(house, key, position=1)

    saved = house.put(f"/api/dashboards/{BOARD}", json=_review(house))
    assert saved.status_code == 200, saved.text
    # Saved, not published: still waiting, and the editor is told it is in the draft.
    assert _proposal(house)["in_draft"] is True
    assert len(_tiles(ctx.dashboards.get_published(BOARD).to_record())) == 1

    published = house.post(f"/api/dashboards/{BOARD}/publish", params={"force": True})
    assert published.status_code == 200, published.text
    live = ctx.dashboards.get_published(BOARD)
    assert [t["kind"] for t in _tiles(live.to_record())] == ["light", "media"]
    assert live.arrange is not None and live.arrange.order[0] == "media:media_player.kitchen_ma"
    assert _proposal(house) is None, "the publish that carried it closed it"
    entry = next(e for e in ctx.audit.tail(30) if e["action"] == "dashboard.proposal.publish")
    assert entry["target"] == BOARD and entry["detail"]["key"] == "Assistant"
    sentences = [i["sentence"] for i in house.get("/api/activity").json()["items"]]
    assert any("published an assistant’s changes to the board" in s for s in sentences)

    versions = [v["version"] for v in
                house.get(f"/api/dashboards/{BOARD}/versions").json()["versions"]]
    assert first in versions and published.json()["version"] in versions
    rolled = house.post(f"/api/dashboards/{BOARD}/rollback/{first}")
    assert rolled.status_code == 200, rolled.text
    assert [t["kind"] for t in _tiles(ctx.dashboards.get_published(BOARD).to_record())] == ["light"]


def test_another_publish_leaves_it_waiting_and_a_changed_draft_makes_it_out_of_date(
    house: AdminClient,
) -> None:
    key = make_key(house, ["read", "boards"])
    _add_speaker(house, key)
    draft = house.get(f"/api/dashboards/{BOARD}").json()
    draft["name"] = "Kitchen wall"
    assert house.put(f"/api/dashboards/{BOARD}", json=draft).status_code == 200
    assert house.post(f"/api/dashboards/{BOARD}/publish", params={"force": True}).status_code == 200
    waiting = _proposal(house)
    assert waiting is not None and waiting["outdated"] is False

    # The person arranges the board themselves: the proposal is now behind the draft.
    draft = house.get(f"/api/dashboards/{BOARD}").json()
    draft["arrange"] = {"order": [], "tiles": {"light": {"size": "l"}}}
    assert house.put(f"/api/dashboards/{BOARD}", json=draft).status_code == 200
    assert _proposal(house)["outdated"] is True
    # The next proposal starts over from the draft as it is now.
    again = _add_speaker(house, key)
    sizes = {t["tile"]: t["size"] for t in again["proposal"]["tiles"]}
    assert sizes["light"] == "l"
    assert _proposal(house)["outdated"] is False


def test_discarding_is_a_persons_and_is_written_down(house: AdminClient, app) -> None:
    key = make_key(house, ["read", "boards"])
    _add_speaker(house, key)
    # A key is not a person: it cannot see, discard or publish in the admin.
    with without_session(house) as raw:
        bearer = {"Authorization": f"Bearer {key}"}
        refused = (401, 403)
        url = f"/api/dashboards/{BOARD}"
        assert raw.get(f"{url}/proposal", headers=bearer).status_code in refused
        assert raw.delete(f"{url}/proposal", headers=bearer).status_code in refused
        assert raw.post(f"{url}/publish", headers=bearer).status_code in refused
    assert _proposal(house) is not None

    assert house.delete(f"/api/dashboards/{BOARD}/proposal").status_code == 200
    assert _proposal(house) is None
    assert house.delete(f"/api/dashboards/{BOARD}/proposal").status_code == 404
    entry = next(e for e in app.state.ctx.audit.tail(30)
                 if e["action"] == "dashboard.proposal.discard")
    assert entry["target"] == BOARD
    listed = {d["id"]: d for d in house.get("/api/dashboards").json()["dashboards"]}
    assert listed[BOARD]["proposal"] is False
    assert len(_tiles(house.get(f"/api/dashboards/{BOARD}").json())) == 1


def test_a_deleted_board_takes_its_proposal_with_it(house: AdminClient, app) -> None:
    key = make_key(house, ["read", "boards"])
    _add_speaker(house, key)
    app.state.ctx.dashboards.delete(BOARD)
    assert app.state.ctx.dashboards.get_proposal(BOARD) is None


# --- a phone's or a TV's own layout, and a tile shown twice (#239) ---------------------


def test_a_phone_layout_is_proposed_without_touching_the_boards_own(house: AdminClient) -> None:
    key = make_key(house, ["read", "boards"])
    _add_speaker(house, key)
    moved = tool(house, key, "propose_tile_move", board=BOARD, tile="Kitchen lights",
                 hidden=True, shape="phone", reason="On the phone the lights are a tap away")
    assert moved["ok"] is True, moved
    waiting = _proposal(house)
    shapes = waiting["arrange"]["shapes"]
    assert shapes["phone"]["tiles"]["light"]["hidden"] is True
    # The board's own layout (every wall and every other shape) is not hidden.
    assert not (waiting["arrange"]["tiles"].get("light") or {}).get("hidden")
    assert waiting["summary"]["phone"] == ["Kitchen lights"]
    assert "tv" not in waiting["summary"] and waiting["summary"]["hidden"] == []
    layout = tool(house, key, "get_board_layout", board=BOARD)
    assert layout["shapes"] == {}, "the board itself has no phone layout until published"
    # A tile comes off every shape at once, never from one shape alone.
    refused = tool(house, key, "propose_tile_remove", board=BOARD, tile="light", shape="tv",
                   reason="Not on the TV")
    assert "every screen shape" in refused["error"]


def test_a_tile_shown_twice_is_a_proposal_too(house: AdminClient) -> None:
    key = make_key(house, ["read", "boards"])
    copied = tool(house, key, "propose_tile_copy", board=BOARD, tile="light", size="l",
                  shape="tv", reason="Big lights on the TV")
    assert copied["ok"] is True, copied
    waiting = _proposal(house)
    assert waiting["arrange"]["shapes"]["tv"]["copies"] == {"light~2": "light"}
    assert waiting["summary"]["tv"] == ["Kitchen lights"]
    on_board = tool(house, key, "propose_tile_copy", board=BOARD, tile="light",
                    reason="Twice on the walls")
    assert on_board["proposal"]["changes"]["copied"] == ["Kitchen lights"]
    gone = tool(house, key, "propose_tile_remove", board=BOARD, tile="light~2", shape="tv",
                reason="Once is enough on the TV")
    assert gone["ok"] is True
    assert "light~2" not in _proposal(house)["arrange"]["shapes"]["tv"]["copies"]
