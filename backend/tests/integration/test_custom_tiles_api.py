"""Custom tiles over HTTP and the panel socket (#42, docs/CUSTOM-TILES.md):
installing from a file, the frame's response, a board's validation, and the
server holding a tile's calls to what an admin gave it.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from homeframe.tiles import package
from tests.conftest import AdminClient
from tests.doubles.boards import lights, window_board
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

MANIFEST: dict[str, Any] = {
    "schema": "homeframe-tile/v1",
    "id": "kettle-switch",
    "name": "Kettle switch",
    "version": "1.0.0",
    "api": 2,
    "entities": [
        {"slot": "plug", "label": "A plug or a light", "domains": ["switch", "light"],
         "actions": ["switch.toggle", "light.toggle", "light.turn_on"]},
        {"slot": "reading", "label": "A sensor", "domains": ["sensor"], "optional": True},
    ],
}


def tile(**changes: Any) -> package.TilePackage:
    return package.build(
        package.canonical_manifest({**MANIFEST, **changes}),
        b"homeframe.ready(function () { homeframe.root.textContent = 'kettle'; });",
    )


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def switch_on(admin: AdminClient) -> None:
    done = admin.put("/api/features/custom_tiles", json={"enabled": True})
    assert done.status_code == 200, done.text


def install(admin: AdminClient, built: package.TilePackage | None = None) -> package.TilePackage:
    built = built or tile()
    done = admin.post("/api/custom-tiles", content=built.to_zip())
    assert done.status_code == 201, done.text
    return built


def placement(built: package.TilePackage, **changes: Any) -> dict[str, Any]:
    return {
        "id": "tile1", "tile": "kettle-switch", "hash": built.hash, "label": "Kettle",
        "entities": {"plug": "switch.kitchen_kettle", "reading": "sensor.bedroom_temperature"},
        "actions": {"plug": ["switch.toggle"]},
        **changes,
    }


def publish(admin: AdminClient, placements: list[dict[str, Any]]):
    admin.put(
        "/api/dashboards/kitchen",
        json=window_board("kitchen", name="Kitchen", tiles=lights("light.kitchen_main"),
                          custom_tiles=placements),
    )
    return admin.post("/api/dashboards/kitchen/publish")


def result_of(ws, limit: int = 20) -> dict:
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("type") == "result":
            return message
    raise AssertionError("no result frame received")


def hello_of(ws, limit: int = 10) -> dict:
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("type") == "hello":
            return message
    raise AssertionError("no hello frame received")


# --- off by default -------------------------------------------------------------------------


def test_custom_tiles_are_off_until_someone_switches_them_on(admin_client: AdminClient) -> None:
    listing = admin_client.get("/api/custom-tiles").json()
    assert listing["enabled"] is False
    built = tile()
    assert admin_client.post("/api/custom-tiles", content=built.to_zip()).status_code == 409
    assert admin_client.post("/api/custom-tiles/inspect", content=built.to_zip()).status_code == 409
    frame_url = f"/api/custom-tiles/frame/kettle-switch/{built.hash}"
    assert admin_client.get(frame_url).status_code == 404
    switch_on(admin_client)
    assert admin_client.get("/api/custom-tiles").json()["enabled"] is True


# --- installing ---------------------------------------------------------------------------------


def test_inspect_shows_what_a_file_asks_for_and_installs_nothing(
    admin_client: AdminClient,
) -> None:
    switch_on(admin_client)
    built = tile()
    seen = admin_client.post("/api/custom-tiles/inspect", content=built.to_zip())
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["tile"]["hash"] == built.hash
    assert body["installed"] is False
    assert [slot["slot"] for slot in body["tile"]["entities"]] == ["plug", "reading"]
    assert body["tile"]["entities"][0]["actions"] == ["switch.toggle", "light.toggle",
                                                      "light.turn_on"]
    assert admin_client.get("/api/custom-tiles").json()["tiles"] == []


def test_install_list_export_and_remove(admin_client: AdminClient) -> None:
    switch_on(admin_client)
    built = install(admin_client)
    listing = admin_client.get("/api/custom-tiles").json()
    assert [t["id"] for t in listing["tiles"]] == ["kettle-switch"]
    assert listing["tiles"][0]["versions"][0]["hash"] == built.hash
    assert listing["tiles"][0]["versions"][0]["used_by"] == []
    # The same file again: nothing new.
    again = admin_client.post("/api/custom-tiles", content=built.to_zip())
    assert again.json()["new"] is False

    exported = admin_client.get(f"/api/custom-tiles/export/kettle-switch/{built.hash}")
    assert exported.status_code == 200
    assert exported.headers["x-homeframe-tile-hash"] == built.hash
    # What comes out is what went in: the same content, the same hash.
    assert package.read(exported.content).hash == built.hash

    assert admin_client.delete("/api/custom-tiles/kettle-switch").status_code == 200
    assert admin_client.get("/api/custom-tiles").json()["tiles"] == []
    assert admin_client.delete("/api/custom-tiles/kettle-switch").status_code == 404


@pytest.mark.parametrize(
    "body",
    [b"not a zip", b"", b"x" * (package.MAX_ZIP_BYTES + 1)],
)
def test_a_bad_file_is_refused_with_a_sentence(admin_client: AdminClient, body: bytes) -> None:
    switch_on(admin_client)
    refused = admin_client.post("/api/custom-tiles", content=body)
    assert refused.status_code in (413, 422)
    assert isinstance(refused.json()["detail"], str)


def test_a_tile_for_a_newer_api_is_refused_at_install(admin_client: AdminClient) -> None:
    switch_on(admin_client)
    manifest = json.dumps({**MANIFEST, "api": 3}).encode()
    import io
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("manifest.json", manifest)
        archive.writestr("tile.js", b"x()")
    refused = admin_client.post("/api/custom-tiles", content=out.getvalue())
    assert refused.status_code == 422
    assert "tile API 3" in refused.json()["detail"]
    # And one written for the API that gave a tile a page: no screen runs it.
    old = io.BytesIO()
    with zipfile.ZipFile(old, "w") as archive:
        archive.writestr("manifest.json", json.dumps({**MANIFEST, "api": 1}).encode())
        archive.writestr("tile.js", b"x()")
    refused = admin_client.post("/api/custom-tiles", content=old.getvalue())
    assert refused.status_code == 422
    assert "newer version" in refused.json()["detail"]


def test_only_an_admin_installs_and_a_signed_out_caller_gets_nothing(
    admin_client: AdminClient, app
) -> None:
    from fastapi.testclient import TestClient

    switch_on(admin_client)
    built = install(admin_client)
    # No `with`: the app is already running under the admin's client.
    anonymous = TestClient(app)
    for path in (
        "/api/custom-tiles",
        f"/api/custom-tiles/frame/kettle-switch/{built.hash}",
        f"/api/custom-tiles/export/kettle-switch/{built.hash}",
    ):
        assert anonymous.get(path).status_code == 401, path


# --- the frame's response -----------------------------------------------------------------------


def test_the_frame_is_served_with_the_sandbox_policy(admin_client: AdminClient) -> None:
    switch_on(admin_client)
    built = install(admin_client)
    page = admin_client.get(f"/api/custom-tiles/frame/kettle-switch/{built.hash}")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    policy = page.headers["content-security-policy"]
    # The tile's own policy, not the app's page policy (core/security_headers.py).
    assert "sandbox allow-scripts" in policy
    assert "default-src 'none'" in policy
    assert "frame-src 'none'" in policy
    assert "'self'" not in policy
    assert "allow-same-origin" not in policy
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["referrer-policy"] == "no-referrer"
    # Asked for again at every load: a fix to the relay, the renderer or the policy
    # reaches a screen then, and a switched-off feature leaves nothing cached.
    assert page.headers["cache-control"] == "private, no-cache"
    assert "camera=()" in page.headers["permissions-policy"]
    # The tile's script rides as inert text for the frame's worker, never as a script of the page.
    assert 'id="hf-code"' in page.text or "id=&quot;hf-code&quot;" in page.text
    wrong = "0" * 64
    assert admin_client.get(f"/api/custom-tiles/frame/kettle-switch/{wrong}").status_code == 404
    assert admin_client.get("/api/custom-tiles/frame/kettle-switch/nothex").status_code == 422


# --- on a board -------------------------------------------------------------------------------


def test_a_board_publishes_with_a_tile_that_matches_its_manifest(
    admin_client: AdminClient, ha: MockHA
) -> None:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    built = install(admin_client)
    assert publish(admin_client, [placement(built)]).status_code == 200
    listing = admin_client.get("/api/custom-tiles").json()
    assert listing["tiles"][0]["versions"][0]["used_by"] == [{"board": "kitchen",
                                                              "name": "Kitchen"}]
    # In use: not removed from under the board.
    refused = admin_client.delete("/api/custom-tiles/kettle-switch")
    assert refused.status_code == 409
    assert "Kitchen" in refused.json()["detail"]


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"hash": "0" * 64}, "not installed"),
        ({"entities": {"plug": "sensor.bedroom_temperature"}}, "does not fit"),
        ({"actions": {"plug": ["switch.turn_off"]}}, "never asked"),
        ({"entities": {"plug": "light.kitchen_main"}, "actions": {"plug": ["switch.toggle"]}},
         "not a service of"),
        ({"entities": {"reading": "sensor.bedroom_temperature"}, "actions": {}},
         "choose an entity"),
    ],
)
def test_a_board_does_not_publish_with_a_tile_given_more_than_it_may_have(
    admin_client: AdminClient, ha: MockHA, changes: dict, says: str
) -> None:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    built = install(admin_client)
    refused = publish(admin_client, [placement(built, **changes)])
    assert refused.status_code == 422, refused.text
    assert says in refused.text


def test_the_screen_is_handed_the_grant_and_calls_are_held_to_it(
    admin_client: AdminClient, ha: MockHA
) -> None:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    built = install(admin_client)
    assert publish(admin_client, [placement(built)]).status_code == 200

    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        hello = hello_of(ws)
        served = hello["dashboard"]["custom_tiles"]
        assert [t["id"] for t in served] == ["tile1"]
        assert served[0]["slots"]["plug"] == {
            "entity": "switch.kitchen_kettle", "attributes": [], "actions": {"switch.toggle": {}},
        }
        assert served[0]["slots"]["reading"]["actions"] == {}

        def send(request_id: int, **frame: Any) -> dict:
            ws.send_json({"type": "call_service", "id": request_id, "custom_tile": "tile1",
                          "service_data": {}, **frame})
            return result_of(ws)

        # What the admin approved goes through, to Home Assistant.
        ok = send(1, domain="switch", service="toggle",
                  target={"entity_id": "switch.kitchen_kettle"})
        assert ok["success"] is True, ok

        refused = [
            # Another entity of the board, another entity of the house, a lock.
            {"domain": "light", "service": "toggle", "target": {"entity_id": "light.kitchen_main"}},
            {"domain": "switch", "service": "toggle",
             "target": {"entity_id": "switch.kitchen_kettle", "area_id": "kitchen"}},
            {"domain": "lock", "service": "unlock", "target": {"entity_id": "lock.front_door"}},
            # Its own entity, a service nobody approved.
            {"domain": "switch", "service": "turn_off",
             "target": {"entity_id": "switch.kitchen_kettle"}},
            {"domain": "homeassistant", "service": "toggle",
             "target": {"entity_id": "switch.kitchen_kettle"}},
            # The entity it only reads.
            {"domain": "sensor", "service": "toggle",
             "target": {"entity_id": "sensor.bedroom_temperature"}},
            # A second entity smuggled in the data.
            {"domain": "switch", "service": "toggle",
             "target": {"entity_id": "switch.kitchen_kettle"},
             "service_data": {"entity_id": "lock.front_door"}},
            # A PIN is the household's to type, never a tile's.
            {"domain": "switch", "service": "toggle",
             "target": {"entity_id": "switch.kitchen_kettle"}, "pin": "1234"},
        ]
        for n, frame in enumerate(refused, start=2):
            answer = send(n, **frame)
            assert answer["success"] is False, frame
            assert answer["code"] == "not_allowed", (frame, answer)

        # A tile the board does not have.
        ws.send_json({"type": "call_service", "id": 50, "custom_tile": "nope", "domain": "switch",
                      "service": "toggle", "target": {"entity_id": "switch.kitchen_kettle"}})
        assert result_of(ws)["code"] == "not_allowed"

    toggles = [c for c in ha.service_calls if c.domain == "switch" and c.service == "toggle"]
    assert len(toggles) == 1
    assert not [c for c in ha.service_calls if c.domain == "lock"]


def test_a_loop_of_calls_is_cut_off_by_the_server(admin_client: AdminClient, ha: MockHA) -> None:
    from homeframe.tiles import grants

    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    built = install(admin_client)
    assert publish(admin_client, [placement(built)]).status_code == 200
    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        hello_of(ws)
        codes = []
        for n in range(grants.CALLS + 3):
            ws.send_json({"type": "call_service", "id": n + 1, "custom_tile": "tile1",
                          "domain": "switch", "service": "toggle", "service_data": {},
                          "target": {"entity_id": "switch.kitchen_kettle"}})
            codes.append(result_of(ws).get("code"))
    assert codes[-1] == "rate_limited"
    assert codes.count("rate_limited") == 3


def test_switched_off_the_tiles_vanish_and_their_calls_are_refused(
    admin_client: AdminClient, ha: MockHA
) -> None:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    built = install(admin_client)
    assert publish(admin_client, [placement(built)]).status_code == 200
    off = admin_client.put("/api/features/custom_tiles", json={"enabled": False})
    assert off.status_code == 200
    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        hello = hello_of(ws)
        assert hello["dashboard"].get("custom_tiles") == []
        ws.send_json({"type": "call_service", "id": 1, "custom_tile": "tile1", "domain": "switch",
                      "service": "toggle", "service_data": {},
                      "target": {"entity_id": "switch.kitchen_kettle"}})
        assert result_of(ws)["code"] == "not_allowed"


def test_a_screen_reports_a_stopped_tile_and_the_admin_sees_it(
    admin_client: AdminClient, ha: MockHA
) -> None:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    built = install(admin_client)
    assert publish(admin_client, [placement(built)]).status_code == 200
    body = {"tile": "kettle-switch", "hash": built.hash, "board": "kitchen",
            "reason": "unresponsive"}
    assert admin_client.post("/api/custom-tiles/report", json=body).status_code == 200
    assert admin_client.post("/api/custom-tiles/report", json=body).status_code == 200
    rows = admin_client.get("/api/custom-tiles").json()["problems"]
    assert [(row["tile"], row["reason"], row["count"]) for row in rows] == [
        ("kettle-switch", "unresponsive", 2)
    ]
    # Only for a tile that is installed, and only a reason the screens have.
    assert admin_client.post(
        "/api/custom-tiles/report", json={**body, "hash": "0" * 64}
    ).status_code == 404
    assert admin_client.post(
        "/api/custom-tiles/report", json={**body, "reason": "<script>"}
    ).status_code == 422
    # Only for a board that has the tile: a screen cannot fill the admin's list
    # (it keeps the newest fifty) with boards it made up.
    assert admin_client.post(
        "/api/custom-tiles/report", json={**body, "board": "made-up"}
    ).status_code == 404
    assert len(admin_client.get("/api/custom-tiles").json()["problems"]) == 1
    assert admin_client.delete("/api/custom-tiles/kettle-switch/problems").status_code == 200
    assert admin_client.get("/api/custom-tiles").json()["problems"] == []


# --- found by the security review -------------------------------------------------------------


@pytest.mark.adversarial
def test_a_file_built_to_break_the_reader_is_refused_not_a_server_error(
    admin_client: AdminClient,
) -> None:
    switch_on(admin_client)
    good = bytearray(tile().to_zip())
    encrypted = bytearray(good)
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = encrypted.find(signature)
        while at != -1:
            encrypted[at + offset] |= 0x01
            at = encrypted.find(signature, at + 4)
    damaged = bytearray(good)
    damaged[40:72] = b"\xff" * 32
    for body in (bytes(encrypted), bytes(damaged)):
        for route in ("/api/custom-tiles/inspect", "/api/custom-tiles"):
            refused = admin_client.post(route, content=body)
            assert refused.status_code == 422, refused.text
    assert admin_client.get("/api/custom-tiles").json()["tiles"] == []


def _wall(admin: AdminClient) -> str:
    """A paired wall screen on the kitchen board: its device token."""
    made = admin.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"})
    assert made.status_code == 201, made.text
    return made.json()["token"]


def _send(ws, request_id: int, **frame: Any) -> dict:
    ws.send_json({"type": "call_service", "id": request_id, "service_data": {}, **frame})
    return result_of(ws)


@pytest.mark.adversarial
def test_a_screens_token_is_worth_no_more_than_the_tiles_grant(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """The kettle is on this board only because a tile may toggle it. The
    screen itself (a stolen device token, a page that is not the tile) gets the
    tile's grant for it and nothing wider: not another service, not a generic
    one, and not by leaving the tile's mark off."""
    from tests.conftest import without_session

    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    built = install(admin_client)
    assert publish(admin_client, [placement(built)]).status_code == 200
    token = _wall(admin_client)
    kettle = {"entity_id": "switch.kitchen_kettle"}
    with without_session(admin_client) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        # Not the tile's call: the kettle is not this screen's to switch.
        for n, (domain, service) in enumerate(
                [("switch", "toggle"), ("switch", "turn_on"), ("homeassistant", "toggle")], 1):
            answer = _send(ws, n, domain=domain, service=service, target=kettle)
            assert (answer["success"], answer.get("code")) == (False, "not_allowed"), answer
        # The tile's call, held to its grant: the approved one passes.
        assert _send(ws, 10, custom_tile="tile1", domain="switch", service="turn_on",
                     target=kettle)["code"] == "not_allowed"
        assert _send(ws, 11, custom_tile="tile1", domain="switch", service="toggle",
                     target=kettle)["success"] is True
        # The board's own light is the screen's as it always was.
        assert _send(ws, 12, domain="light", service="toggle",
                     target={"entity_id": "light.kitchen_main"})["success"] is True
    assert [(c.domain, c.service) for c in ha.service_calls
            if c.domain in ("switch", "light", "homeassistant")] == [
        ("switch", "toggle"), ("light", "toggle")]

    # Switched off, the kettle is nobody's on that screen: marked or not.
    ha.service_calls.clear()
    off = admin_client.put("/api/features/custom_tiles", json={"enabled": False})
    assert off.status_code == 200
    with without_session(admin_client) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        plain = _send(ws, 1, domain="switch", service="toggle", target=kettle)
        assert plain["code"] == "not_allowed"
        assert _send(ws, 2, custom_tile="tile1", domain="switch", service="toggle",
                     target=kettle)["code"] == "not_allowed"
    assert ha.service_calls == []
    # No frame either.
    assert admin_client.get(
        f"/api/custom-tiles/frame/kettle-switch/{built.hash}").status_code == 404


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_a_tile_never_does_what_the_screens_profile_forbids(
    admin_client: AdminClient, ha: MockHA, profile: str
) -> None:
    """A tile as a confused deputy: an admin approved the toggle, the screen is
    a Kid's or a Guest's that may not switch that kind of thing. The profile
    answers, as for any press on that screen."""
    from tests.conftest import without_session

    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    built = install(admin_client)
    assert publish(admin_client, [placement(built)]).status_code == 200
    token = _wall(admin_client)
    current = admin_client.get("/api/permissions").json()["config"]
    assigned = admin_client.put("/api/permissions", json={
        **current, "screens": {"panel:kitchen": {"profile": profile}},
        "options": {profile: {"kinds": ["lights"]}}})
    assert assigned.status_code == 200, assigned.text
    with without_session(admin_client) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        answer = _send(ws, 1, custom_tile="tile1", domain="switch", service="toggle",
                       target={"entity_id": "switch.kitchen_kettle"})
    assert (answer["success"], answer.get("code")) == (False, "not_permitted"), answer
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_a_group_with_the_garage_door_in_it_is_refused_at_the_call(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """"All switches" has no device class and no telling name: only its members
    say it opens the garage. Checked against the live state on every call."""
    blinds = tile(entities=[{"slot": "blinds", "label": "Blinds", "domains": ["switch"],
                             "actions": ["switch.turn_on"]}])
    group = {"friendly_name": "Everything that opens", "entity_id": ["switch.garage_door"]}
    ha.state.states["switch.everything"] = {
        "entity_id": "switch.everything", "state": "off", "attributes": group,
        "last_changed": "2025-07-25T12:00:00+00:00", "last_updated": "2025-07-25T12:00:00+00:00",
        "context": {"id": "01", "parent_id": None, "user_id": None},
    }
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    switch_on(admin_client)
    install(admin_client, blinds)
    placed = {"id": "tile1", "tile": "kettle-switch", "hash": blinds.hash, "label": "Blinds",
              "entities": {"blinds": "switch.everything"},
              "actions": {"blinds": ["switch.turn_on"]}}
    admin_client.put(
        "/api/dashboards/kitchen",
        json=window_board("kitchen", name="Kitchen", tiles=lights("light.kitchen_main"),
                          custom_tiles=[placed]),
    )
    # The board does not publish while the group has the door in it...
    refused = admin_client.post("/api/dashboards/kitchen/publish")
    if refused.status_code == 422:
        assert "switch.garage_door" in refused.text
    # ...and published all the same (forced, or before the door joined the
    # group), the call is what must hold.
    assert admin_client.post(
        "/api/dashboards/kitchen/publish", params={"force": True}).status_code == 200
    with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        hello_of(ws)
        answer = _send(ws, 1, custom_tile="tile1", domain="switch", service="turn_on",
                       target={"entity_id": "switch.everything"})
    assert (answer["success"], answer.get("code")) == (False, "not_allowed"), answer
    assert "switch.garage_door" in answer["error"]
    assert not [c for c in ha.service_calls if c.domain == "switch"]


@pytest.mark.adversarial
def test_the_api_does_not_answer_a_browsers_prefetch(admin_client: AdminClient) -> None:
    """A tile's `<link rel="prerender" href="/api/...">` makes Chromium send that
    request with the screen's cookies, past the frame's policy and its sandbox
    (frontend/e2e/custom-tiles-sandbox.spec.mjs shows it arrive). The request
    says what it is, and the API refuses it before any route runs."""
    switch_on(admin_client)
    assert admin_client.get("/api/custom-tiles").status_code == 200
    for header in ({"Sec-Purpose": "prefetch"}, {"Sec-Purpose": "prefetch;prerender"},
                   {"Purpose": "prefetch"}):
        refused = admin_client.get("/api/custom-tiles", headers=header)
        assert refused.status_code == 403, header
        assert "set-cookie" not in refused.headers
    # A route with a side effect is not run for one either.
    built = tile()
    assert admin_client.post("/api/custom-tiles", content=built.to_zip(),
                             headers={"Sec-Purpose": "prefetch"}).status_code == 403
    assert admin_client.get("/api/custom-tiles").json()["tiles"] == []
