"""Sharing boards as `.homeframe` files (api/packages.py, ADMIN-UX-PLAN §8.5).

Export leaves the house out by construction; import is checked, previewed,
bound to the importer's own room and installed beside what is there. Made-up
names throughout: the "Juniper Den" and the people in it exist nowhere.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha


def _state(eid: str, state: str, **attributes: Any) -> dict[str, Any]:
    return {
        "entity_id": eid,
        "state": state,
        "attributes": attributes,
        "last_changed": "2026-11-29T00:00:00+00:00",
        "last_updated": "2026-11-29T00:00:00+00:00",
        "context": {"id": "01", "parent_id": None, "user_id": None},
    }


PRIVATE = {
    "rooms": ["juniper_den", "Juniper Den", "juniper", "Juniper", "Quince Nook", "quince_nook"],
    "people": ["Emma Vantwest", "emma_vantwest", "Emma"],
    "places": ["14 Larkspur Lane", "Larkspur"],
    "names": ["Story lamp", "Den Sonos", "Front gate", "Wren"],
}


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        server = runner.mock
        server.state.area_registry.extend(
            [
                {"area_id": "juniper_den", "name": "Juniper Den", "aliases": []},
                {"area_id": "quince_nook", "name": "Quince Nook", "aliases": []},
            ]
        )
        reg = [
            ("light.juniper_story_lamp", "Story lamp", "juniper_den"),
            ("media_player.juniper_den_sonos", "Den Sonos", "juniper_den"),
            ("timer.juniper_den_timer", "Timer", "juniper_den"),
            ("scene.juniper_den_relax", "Juniper Den Relax", "juniper_den"),
            ("scene.juniper_den_emma_story", "Juniper Den Emma relax story", "juniper_den"),
            ("light.quince_nook_lamp", "Nook lamp", "quince_nook"),
            ("timer.quince_nook_timer", "Timer", "quince_nook"),
            ("scene.quince_nook_relax", "Quince Nook Relax", "quince_nook"),
        ]
        server.state.entity_registry.extend(
            {"entity_id": eid, "original_name": name, "area_id": area} for eid, name, area in reg
        )
        server.state.states.update(
            {
                "light.juniper_story_lamp": _state(
                    "light.juniper_story_lamp", "on", friendly_name="Story lamp"
                ),
                "media_player.juniper_den_sonos": _state(
                    "media_player.juniper_den_sonos",
                    "idle",
                    mass_player_type="player",
                    friendly_name="Den Sonos",
                ),
                "timer.juniper_den_timer": _state(
                    "timer.juniper_den_timer", "idle", friendly_name="Timer"
                ),
                "scene.juniper_den_relax": _state(
                    "scene.juniper_den_relax", "scening", friendly_name="Juniper Den Relax"
                ),
                "scene.juniper_den_emma_story": _state(
                    "scene.juniper_den_emma_story",
                    "scening",
                    friendly_name="Juniper Den Emma relax story",
                ),
                "light.quince_nook_lamp": _state(
                    "light.quince_nook_lamp", "off", friendly_name="Nook lamp"
                ),
                "timer.quince_nook_timer": _state(
                    "timer.quince_nook_timer", "idle", friendly_name="Timer"
                ),
                "scene.quince_nook_relax": _state(
                    "scene.quince_nook_relax", "scening", friendly_name="Quince Nook Relax"
                ),
                "lock.front_gate": _state("lock.front_gate", "locked", friendly_name="Front gate"),
                "person.emma_vantwest": _state(
                    "person.emma_vantwest", "home", friendly_name="Emma Vantwest"
                ),
                "weather.wren": _state("weather.wren", "sunny", friendly_name="Wren"),
                "zone.home": _state(
                    "zone.home",
                    "0",
                    friendly_name="14 Larkspur Lane",
                    latitude=51.5,
                    longitude=-0.1,
                ),
            }
        )
        yield server


@pytest.fixture
def house(admin_client: AdminClient, ha: MockHA) -> AdminClient:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    look = admin_client.get("/api/appearance").json()
    admin_client.put("/api/appearance", json={**look, "sleep_entity": "input_select.sleep_state"})
    published = admin_client.put(
        "/api/window/rooms/juniper_den",
        json={"tiles": [], "scenes": [], "assign": False, "template": "kitchen"},
    )
    assert published.status_code == 200, published.text
    return admin_client


def _export(client: AdminClient, **body: Any) -> dict[str, Any]:
    response = client.post("/api/packages/export", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _inspect(client: AdminClient, data: bytes, name: str = "shared.homeframe") -> Any:
    return client.post(
        "/api/packages/inspect",
        params={"name": name},
        content=data,
        headers={"Content-Type": "application/octet-stream"},
    )


def _file(doc: dict[str, Any]) -> bytes:
    return json.dumps(doc, indent=2).encode()


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (_strings(k) + _strings(v))]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


# --- export --------------------------------------------------------------------


def test_an_exported_board_carries_nothing_of_the_house(house: AdminClient) -> None:
    out = _export(house, board="juniperden-window")
    doc = out["document"]
    text = json.dumps(doc)
    for group in PRIVATE.values():
        for private in group:
            assert private.lower() not in text.lower(), private
    assert not re.search(
        r"\b[a-z_]+\.[a-z0-9_]+\b",
        " ".join(_strings(doc)).replace("1.0.0", "").replace("0.1.0", ""),
    ), "no entity id"
    assert "://" not in text and "token" not in text.lower()
    # What it does carry: kinds, roles and the board's own settings.
    assert [t["widget"] for t in doc["layout"]["tiles"]] == ["timer", "lights", "speaker"]
    assert set(doc["roles"]) == {"timer", "lights", "speaker"}
    assert doc["layout"]["scenes"] == ["relax"], "a scene the household named stays home"
    assert doc["layout"]["settings"]["rest"] == "photo"
    assert out["file_name"].endswith(".homeframe")


def test_the_privacy_preview_says_what_is_in_it_and_what_never_is(house: AdminClient) -> None:
    privacy = _export(house, board="juniperden-window")["privacy"]
    assert any("3 tiles" in line for line in privacy["included"])
    assert any("entity" in line.lower() for line in privacy["never"])
    assert any("1 scene" in line for line in privacy["left_out"])
    for line in privacy["included"] + privacy["left_out"]:
        for private in PRIVATE["rooms"] + PRIVATE["names"]:
            assert private not in line


def test_a_built_in_template_exports_as_itself(house: AdminClient) -> None:
    doc = _export(house, template="bedroom")["document"]
    assert doc["name"] == "Bedroom" and doc["kind"] == "homeframe-board"
    assert doc["layout"]["night_states"] == ["drowsy", "asleep"]


def test_the_sharer_can_name_it_and_a_name_with_markup_is_refused(house: AdminClient) -> None:
    doc = _export(house, template="bedroom", name="Quiet nights", author="A neighbour")["document"]
    assert (
        doc["name"] == "Quiet nights"
        and doc["author"] == "A neighbour"
        and doc["id"] == "quiet-nights"
    )
    refused = house.post("/api/packages/export", json={"template": "bedroom", "name": "<b>x</b>"})
    assert refused.status_code == 422


def test_the_schema_is_published(house: AdminClient) -> None:
    body = house.get("/api/packages/schema/homeframe-board-v1.json").json()
    assert body["additionalProperties"] is False


# --- import ----------------------------------------------------------------------


def test_round_trip_export_then_import_then_export_is_the_same_board(house: AdminClient) -> None:
    first = _export(house, board="juniperden-window", name="Den mornings")["document"]
    staged = _inspect(house, _file(first))
    assert staged.status_code == 200, staged.text
    token = staged.json()["token"]
    assert staged.json()["summary"]["conflict"] is None
    installed = house.post(f"/api/packages/staged/{token}/install", json={})
    assert installed.status_code == 200, installed.text
    assert installed.json()["template"]["id"] == "den-mornings"
    again = _export(house, template="den-mornings")["document"]
    assert again == first
    listed = {t["id"]: t for t in house.get("/api/packages/templates").json()["templates"]}
    assert listed["den-mornings"]["builtin"] is False
    assert listed["den-mornings"]["origin"]["release"] == "1.0.0"
    assert listed["den-mornings"]["origin"]["sha256"] == staged.json()["summary"]["sha256"]
    # A room's window offers it beside the built-in ones.
    window = [t["id"] for t in house.get("/api/window/templates").json()["templates"]]
    assert window[-1] == "den-mornings"


def test_the_binding_wizard_suggests_the_rooms_own_entities(house: AdminClient) -> None:
    doc = _export(house, board="juniperden-window", name="Den mornings")["document"]
    token = _inspect(house, _file(doc)).json()["token"]
    wizard = house.post(
        f"/api/packages/staged/{token}/bindings", json={"room": "quince_nook"}
    ).json()
    roles = {r["role"]: r for r in wizard["roles"]}
    assert roles["timer"]["suggested"] == "timer:timer.quince_nook_timer"
    assert roles["lights"]["suggested"] == "lights"
    assert roles["speaker"]["suggested"] is None and roles["speaker"]["optional"] is True
    assert wizard["room"]["name"] == "Quince Nook"


def test_what_this_will_change_then_install_beside_the_rooms_board(house: AdminClient) -> None:
    doc = _export(house, board="juniperden-window", name="Den mornings")["document"]
    token = _inspect(house, _file(doc)).json()["token"]
    bindings = {"timer": "timer:timer.quince_nook_timer", "lights": "lights", "speaker": None}
    dry = house.post(
        f"/api/packages/staged/{token}/install",
        json={"room": "quince_nook", "bindings": bindings, "dry_run": True},
    ).json()
    assert dry["changes"][0] == "Adds the template “Den mornings”."
    assert any("Quince Nook" in line and "2 tiles" in line for line in dry["changes"])
    assert any("No screen changes" in line for line in dry["changes"])
    assert house.get("/api/packages/templates").json()["templates"][-1]["id"] != "den-mornings"
    out = house.post(
        f"/api/packages/staged/{token}/install", json={"room": "quince_nook", "bindings": bindings}
    )
    assert out.status_code == 200, out.text
    board_id = out.json()["board_id"]
    assert board_id == "den-mornings-quincenook"
    board = house.get(f"/api/dashboards/{board_id}").json()
    config = board["pages"][0]["widgets"][0]["config"]
    assert [t.get("entity") for t in config["tiles"]] == [
        "timer.quince_nook_timer",
        "light.quince_nook_lamp",
    ]
    assert config["rest"] == "photo"
    assert {s["entity"] for s in config["scenes"]} == {"scene.quince_nook_relax"}
    # The room's own board is untouched: installs go beside, never over.
    assert house.get("/api/dashboards/quincenook-window").status_code == 404
    sentences = [i["sentence"] for i in house.get("/api/activity").json()["items"]]
    assert "Admin added the template “Den mornings” from a file." in sentences


def test_a_preview_is_an_admins_only_and_touches_no_board(house: AdminClient) -> None:
    doc = _export(house, template="kitchen", name="Den mornings")["document"]
    token = _inspect(house, _file(doc)).json()["token"]
    preview = house.post(
        f"/api/packages/staged/{token}/preview", json={"room": "quince_nook", "bindings": {}}
    )
    assert preview.status_code == 200, preview.text
    board_id = preview.json()["board_id"]
    assert board_id.startswith("preview-")
    ids = [d["id"] for d in house.get("/api/dashboards").json()["dashboards"]]
    assert board_id not in ids
    shell = house.get(f"/dashboards/{board_id}?draft=1&phase=day")
    assert shell.status_code in (200, 503), shell.text  # 503: no runtime bundle in this test run
    with without_session(house) as anonymous:
        assert anonymous.get(f"/dashboards/{board_id}?draft=1").status_code in (401, 404)


def test_the_same_board_twice_asks_keep_both_or_replace(house: AdminClient) -> None:
    doc = _export(house, template="kitchen", name="Den mornings")["document"]
    first = _inspect(house, _file(doc)).json()["token"]
    house.post(f"/api/packages/staged/{first}/install", json={})
    staged = _inspect(house, _file(doc)).json()
    assert staged["summary"]["conflict"] == {
        "id": "den-mornings",
        "name": "Den mornings",
        "builtin": False,
    }
    token = staged["token"]
    refused = house.post(f"/api/packages/staged/{token}/install", json={})
    assert refused.status_code == 409
    both = house.post(
        f"/api/packages/staged/{token}/install", json={"on_conflict": "keep_both"}
    ).json()
    assert both["template"] == {"id": "den-mornings-2", "name": "Den mornings (2)"}
    token = _inspect(house, _file({**doc, "release": "1.1.0"})).json()["token"]
    replaced = house.post(
        f"/api/packages/staged/{token}/install", json={"on_conflict": "replace"}
    ).json()
    assert replaced["template"]["id"] == "den-mornings"
    listed = {t["id"]: t for t in house.get("/api/packages/templates").json()["templates"]}
    assert listed["den-mornings"]["origin"]["release"] == "1.1.0"
    # The one it replaced waits in Activity.
    items = house.get("/api/activity").json()["items"]
    assert any(
        i["sentence"] == "Admin deleted the template “Den mornings”." and i["undo"] for i in items
    )


def test_a_built_in_template_is_never_replaced(house: AdminClient) -> None:
    doc = _export(house, template="kitchen")["document"]
    staged = _inspect(house, _file(doc)).json()
    assert staged["summary"]["conflict"] == {"id": "kitchen", "name": "Kitchen", "builtin": True}
    token = staged["token"]
    assert (
        house.post(
            f"/api/packages/staged/{token}/install", json={"on_conflict": "replace"}
        ).status_code
        == 409
    )
    kept = house.post(
        f"/api/packages/staged/{token}/install", json={"on_conflict": "keep_both"}
    ).json()
    assert kept["template"]["id"] == "kitchen-2"


def test_uninstall_goes_to_activity_and_can_be_put_back(house: AdminClient) -> None:
    doc = _export(house, board="juniperden-window", name="Den mornings")["document"]
    token = _inspect(house, _file(doc)).json()["token"]
    house.post(
        f"/api/packages/staged/{token}/install",
        json={
            "room": "quince_nook",
            "bindings": {"timer": None, "lights": "lights", "speaker": None},
        },
    )
    out = house.delete("/api/packages/templates/den-mornings")
    assert out.status_code == 200, out.text
    assert "den-mornings" not in [
        t["id"] for t in house.get("/api/packages/templates").json()["templates"]
    ]
    # The board it made, on no screen, goes too; it can come back the same way.
    assert house.get("/api/dashboards/den-mornings-quincenook").status_code == 404
    items = house.get("/api/activity").json()["items"]
    undo = next(i for i in items if i["sentence"] == "Admin deleted the template “Den mornings”.")
    assert house.post(f"/api/activity/restore/{undo['undo']['restore']}").status_code == 200
    assert "den-mornings" in [
        t["id"] for t in house.get("/api/packages/templates").json()["templates"]
    ]
    assert house.delete("/api/packages/templates/kitchen").status_code == 409, "built-ins stay"


# --- refusals over HTTP ------------------------------------------------------------


def test_a_bad_file_is_refused_in_words(house: AdminClient) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("../../evil.json", "{}")
    refused = _inspect(house, out.getvalue())
    assert refused.status_code == 422
    assert "isn't allowed" in refused.json()["detail"]


def test_an_oversized_upload_is_refused_without_reading_it_all(house: AdminClient) -> None:
    refused = _inspect(house, b"{" + b" " * (6 * 1024 * 1024))
    assert refused.status_code == 413


def test_a_staged_file_is_the_uploaders_alone(house: AdminClient) -> None:
    assert house.post("/api/packages/staged/not-a-token/install", json={}).status_code == 404
    with without_session(house) as anonymous:
        assert anonymous.post("/api/packages/inspect", content=b"{}").status_code in (401, 403)


# --- from the security review --------------------------------------------------------


def test_an_upload_without_the_csrf_header_is_refused(house: AdminClient) -> None:
    refused = house.raw.post(
        "/api/packages/inspect", content=b"{}", headers={"Content-Type": "application/octet-stream"}
    )
    assert refused.status_code == 403


def test_a_screen_never_sees_a_preview(house: AdminClient) -> None:
    doc = _export(house, template="kitchen", name="Den mornings")["document"]
    token = _inspect(house, _file(doc)).json()["token"]
    board_id = house.post(
        f"/api/packages/staged/{token}/preview", json={"room": "quince_nook", "bindings": {}}
    ).json()["board_id"]
    made = house.post("/api/panels", json={"id": "nook-wall", "name": "Nook wall"}).json()
    with without_session(house) as screen:
        seen = screen.get(
            f"/dashboards/{board_id}?draft=1", headers={"X-Panel-Token": made["token"]}
        )
        assert seen.status_code in (404, 503)
        assert "preview" not in seen.text.lower() or seen.status_code == 404


def test_installing_twice_from_one_file_installs_once(house: AdminClient) -> None:
    doc = _export(house, template="kitchen", name="Den mornings")["document"]
    token = _inspect(house, _file(doc)).json()["token"]
    assert house.post(f"/api/packages/staged/{token}/install", json={}).status_code == 200
    again = house.post(f"/api/packages/staged/{token}/install", json={})
    assert again.status_code == 404
    ids = [t["id"] for t in house.get("/api/packages/templates").json()["templates"]]
    assert ids.count("den-mornings") == 1 and "den-mornings-2" not in ids


def test_exports_ask_only_for_the_format_floor(house: AdminClient) -> None:
    assert _export(house, template="kitchen")["document"]["min_homeframe"] == "0.1.0"


# --- the arrangement travels with the board (#149) -----------------------------------


def _arranged(client: AdminClient, board_id: str) -> None:
    """The den's board, arranged: pinned, a tile shown twice, a time of day, a
    rule that watches the house, and a phone's own layer."""
    board = client.get(f"/api/dashboards/{board_id}").json()
    keys = [
        "timer:" + t["entity"] if t["kind"] == "timer" else "light" if t["kind"] == "light" else ""
        for t in board["pages"][0]["widgets"][0]["config"]["tiles"]
    ]
    assert "light" in keys and any(k.startswith("timer:") for k in keys)
    timer = next(k for k in keys if k.startswith("timer:"))
    board["arrange"] = {
        "order": ["light", timer],
        "tiles": {
            "light": {"size": "l", "pinned": True},
            timer: {
                "when": {"after": "17:00", "entity": "light.juniper_story_lamp", "state": "on"}
            },
            "light~2": {"size": "s", "when": {"after": "22:00", "before": "06:00"}},
        },
        "copies": {"light~2": "light"},
        "shapes": {"phone": {"order": [], "tiles": {"light": {"size": "s"}}}},
    }
    saved = client.put(f"/api/dashboards/{board_id}", json=board)
    assert saved.status_code == 200, saved.text


def test_an_arranged_board_is_shared_by_role_and_leaves_what_a_rule_watches_home(
    house: AdminClient,
) -> None:
    _arranged(house, "juniperden-window")
    out = _export(house, board="juniperden-window", name="Den arranged")
    shared = out["document"]["layout"]["arrange"]
    assert shared["tiles"]["lights"]["size"] == "l" and shared["tiles"]["lights"]["pinned"]
    assert shared["copies"] == {"lights_c1": "lights"}
    assert shared["tiles"]["lights_c1"]["after"] == "22:00"
    assert shared["tiles"]["timer"]["after"] == "17:00"
    assert shared["shapes"]["phone"]["tiles"]["lights"]["size"] == "s"
    assert any("only show when" in line for line in out["privacy"]["left_out"])
    assert any(line.startswith("Arrangement:") for line in out["privacy"]["included"])
    text = json.dumps(out["document"])
    for group in PRIVATE.values():
        for private in group:
            assert private.lower() not in text.lower(), private
    # And it is a file the importer's side reads back as the same thing.
    staged = _inspect(house, _file(out["document"]))
    assert staged.status_code == 200, staged.text


def test_an_arrangement_lands_on_the_tiles_the_importer_bound(house: AdminClient) -> None:
    _arranged(house, "juniperden-window")
    doc = _export(house, board="juniperden-window", name="Den arranged")["document"]
    token = _inspect(house, _file(doc)).json()["token"]
    bindings = {"timer": "timer:timer.quince_nook_timer", "lights": "lights", "speaker": None}
    out = house.post(
        f"/api/packages/staged/{token}/install", json={"room": "quince_nook", "bindings": bindings}
    )
    assert out.status_code == 200, out.text
    arrange = house.get(f"/api/dashboards/{out.json()['board_id']}").json()["arrange"]
    assert arrange["order"] == ["light", "timer:timer.quince_nook_timer"]
    assert arrange["tiles"]["light"]["size"] == "l" and arrange["tiles"]["light"]["pinned"]
    assert arrange["copies"] == {"light~2": "light"}
    assert arrange["tiles"]["light~2"]["when"]["before"] == "06:00"
    timer = arrange["tiles"]["timer:timer.quince_nook_timer"]
    assert timer["when"]["after"] == "17:00" and timer["when"]["entity"] is None
    assert arrange["shapes"]["phone"]["tiles"]["light"]["size"] == "s"
    # The shared arrangement is also what the installed template shares on.
    again = _export(house, template="den-arranged")["document"]
    assert again["layout"]["arrange"] == doc["layout"]["arrange"]


def _installed_as_a_template(client: AdminClient) -> dict[str, Any]:
    """The den's arranged board, installed with no room: a template only."""
    _arranged(client, "juniperden-window")
    doc = _export(client, board="juniperden-window", name="Den arranged")["document"]
    token = _inspect(client, _file(doc)).json()["token"]
    out = client.post(f"/api/packages/staged/{token}/install", json={})
    assert out.status_code == 200, out.text
    assert out.json()["board_id"] is None
    return doc


def test_a_room_made_from_an_installed_template_starts_arranged(house: AdminClient) -> None:
    # #200: only the install that made a board kept the arrangement; the
    # template it left behind made every later room's window unarranged.
    _installed_as_a_template(house)
    made = house.put(
        "/api/window/rooms/quince_nook",
        json={"tiles": [], "scenes": [], "assign": False, "template": "den-arranged"},
    )
    assert made.status_code == 200, made.text
    arrange = house.get(f"/api/dashboards/{made.json()['board_id']}").json()["arrange"]
    assert arrange["order"] == ["light", "timer:timer.quince_nook_timer"]
    assert arrange["tiles"]["light"]["size"] == "l" and arrange["tiles"]["light"]["pinned"]
    assert arrange["copies"] == {"light~2": "light"}
    timer = arrange["tiles"]["timer:timer.quince_nook_timer"]
    assert timer["when"]["after"] == "17:00" and timer["when"]["entity"] is None
    assert arrange["shapes"]["phone"]["tiles"]["light"]["size"] == "s"


def test_a_template_never_replaces_an_arrangement_the_household_made(house: AdminClient) -> None:
    _installed_as_a_template(house)
    board = house.get("/api/dashboards/juniperden-window").json()
    board["arrange"] = {"order": [], "tiles": {"light": {"size": "s"}}}
    assert house.put("/api/dashboards/juniperden-window", json=board).status_code == 200
    made = house.put(
        "/api/window/rooms/juniper_den",
        json={"tiles": [], "scenes": [], "assign": False, "template": "den-arranged"},
    )
    assert made.status_code == 200, made.text
    arrange = house.get("/api/dashboards/juniperden-window").json()["arrange"]
    assert arrange["tiles"]["light"]["size"] == "s"
    assert not arrange["tiles"]["light"].get("pinned") and not arrange.get("copies")


def test_a_file_with_an_arrangement_asks_for_the_homeframe_that_reads_one(
    house: AdminClient,
) -> None:
    # #200: an older Homeframe then says "needs Homeframe 0.3.1 or newer" and
    # not that the file can't be read.
    doc = _installed_as_a_template(house)
    assert doc["min_homeframe"] == "0.3.1"
    # A file 0.3.1 or 0.3.2 wrote carries one with the format's floor: it is
    # read as before, and shared again it asks for 0.3.1 too.
    older = {**doc, "min_homeframe": "0.1.0", "name": "Den before", "id": "den-before"}
    staged = _inspect(house, _file(older))
    assert staged.status_code == 200, staged.text
    out = house.post(f"/api/packages/staged/{staged.json()['token']}/install", json={})
    assert out.status_code == 200, out.text
    again = _export(house, template="den-before")["document"]
    assert again["min_homeframe"] == "0.3.1"
    assert again["layout"]["arrange"] == doc["layout"]["arrange"]
