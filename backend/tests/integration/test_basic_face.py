"""The basic face (#77): what a paired screen in a very old browser is served
(api/basic.py, panels/basic_face.py), and that it reaches nothing the full
screen would not."""

from __future__ import annotations

import json
import re
import time

import pytest

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_pages
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

TILES = [
    {"kind": "light", "label": "Lights", "entity": "light.kitchen_main"},
    {"kind": "garage", "label": "Garage", "entity": "cover.garage_door"},
    {"kind": "climate", "label": "Heating", "entity": "climate.hallway"},
    {"kind": "speaker", "label": "Music", "entity": "media_player.living_room"},
    {"kind": "camera", "label": "Porch", "camera": "porch"},
    {"kind": "entity", "label": "Lock", "entity": "lock.front_door"},
]


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def board(actions: dict | None = None) -> dict:
    config = {"weather": {"entity": "weather.home"}}
    return {"id": "kitchen", "name": "Kitchen", "profile_id": "pi-15in-1080p",
            "pages": window_pages(TILES, config, actions=actions)}


def wait_for_registry(client: AdminClient) -> None:
    for _ in range(200):
        if client.get("/api/ha/status").json().get("registry_synced"):
            return
        time.sleep(0.05)
    raise AssertionError("registry never synced")


def make_house(admin: AdminClient, ha: MockHA, actions: dict | None = None) -> str:
    """The kitchen board on the kitchen screen; its device token."""
    admin.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    assert admin.put("/api/dashboards/kitchen", json=board(actions)).status_code in (200, 201)
    published = admin.post("/api/dashboards/kitchen/publish", params={"force": True})
    assert published.status_code == 200, published.text
    made = admin.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"})
    assert made.status_code == 201, made.text
    wait_for_registry(admin)
    return made.json()["token"]


@pytest.fixture
def house(admin_client: AdminClient, ha: MockHA) -> tuple[AdminClient, str]:
    return admin_client, make_house(admin_client, ha)


def face(raw, token: str) -> dict:
    response = raw.get("/api/basic/face", headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def tap(raw, token: str, key: str, on: bool):
    raw.get("/basic", headers={"X-Panel-Token": token})  # the page: it hands out the CSRF cookie
    return raw.post(
        "/api/basic/tile", json={"key": key, "on": on},
        headers={"X-Panel-Token": token, CSRF_HEADER_NAME: raw.cookies.get(CSRF_COOKIE_NAME)},
    )


def switched(ha: MockHA) -> list[tuple[str, str, dict]]:
    """What Home Assistant was asked to do: the page's reads (the forecast) aside."""
    return [(c.domain, c.service, c.target) for c in ha.service_calls
            if (c.domain, c.service) != ("weather", "get_forecasts")]


def assign(client: AdminClient, **body) -> None:
    current = client.get("/api/permissions").json()["config"]
    response = client.put("/api/permissions", json={**current, **body})
    assert response.status_code == 200, response.text


# --- who is served ----------------------------------------------------------------


def test_only_a_paired_screen_is_served_the_basic_face(house) -> None:
    admin, token = house
    with without_session(admin) as raw:
        # No token: the page that says what an old browser can do; no model.
        page = raw.get("/basic", follow_redirects=False)
        assert page.status_code == 303
        assert page.headers["location"] == "/pages/unsupported.html"
        assert raw.get("/api/basic/face").status_code == 401
        assert raw.post("/api/basic/tile", json={"key": "x", "on": True}).status_code in (401, 403)
    # An admin's session is not a screen: the full screens are theirs.
    assert admin.get("/api/basic/face").status_code == 401
    assert "pair" in admin.get("/pages/unsupported.html").text


def test_the_page_arrives_with_its_model_and_its_words_already_said(house) -> None:
    admin, token = house
    with without_session(admin) as raw:
        # A key in the address moves to the cookie, as on the boards.
        first = raw.get(f"/basic?token={token}", follow_redirects=False)
        assert first.status_code == 303 and first.headers["location"] == "/basic"
        assert "hadash_panel" in first.headers.get("set-cookie", "")
        page = raw.get("/basic")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert "__" not in re.sub(r'<script type="application/json".*?</script>', "", page.text,
                              flags=re.S), "a placeholder was left in the page"
    assert '<html lang="en-US" dir="ltr"' in page.text
    assert "/pages/basic.js?v=" in page.text and "/pages/basic.css?v=" in page.text
    assert 'type="module"' not in page.text
    blob = re.search(r'<script type="application/json" id="basic-model">(.*?)</script>',
                     page.text, re.S)
    assert blob is not None
    model = json.loads(blob.group(1))
    assert model["v"] == 1 and model["words"]["reconnecting"] == "Reconnecting…"
    assert token not in page.text
    for name in ("basic.js", "basic.css"):
        assert admin.get(f"/pages/{name}").status_code == 200


def test_the_model_is_the_boards_plain_tiles_the_weather_and_the_clock(house) -> None:
    admin, token = house
    with without_session(admin) as raw:
        model = face(raw, token)
    assert model["problem"] is None
    assert model["poll_s"] == 20 and model["lang"] == "en-US" and model["dir"] == "ltr"
    assert abs(model["now_ms"] - time.time() * 1000) < 60_000
    assert isinstance(model["offset_min"], int) and model["date"]
    tiles = {tile["label"]: tile for tile in model["tiles"]}
    # The speaker, the camera and the lock have no plain representation.
    assert list(tiles) == ["Lights", "Garage", "Heating"]
    assert tiles["Lights"]["on"] is True and tiles["Lights"]["state"] == "On"
    assert tiles["Lights"]["can"] is True
    # A garage door and a thermostat are readings, never buttons.
    assert tiles["Garage"]["state"] == "Closed" and tiles["Garage"]["can"] is False
    assert tiles["Heating"]["state"] == "68°" and tiles["Heating"]["can"] is False
    assert model["weather"]["temperature"] == "64°"
    assert model["weather"]["condition"] == "Cloudy"
    assert model["night"] is False
    for key in ("ground", "ink", "accent"):
        assert re.fullmatch(r"#[0-9a-f]{6}", model["colors"][key]), model["colors"]
    assert token not in json.dumps(model)


def test_the_admin_sees_which_screen_shows_the_basic_view_and_what_was_left_out(house) -> None:
    admin, token = house
    admin.post("/api/panels", json={"id": "hall", "name": "Hall", "dashboard_id": "kitchen"})
    listed = {p["id"]: p for p in admin.get("/api/panels").json()["panels"]}
    assert "basic_face" not in listed["kitchen"], "nothing until its page asks"
    with without_session(admin) as raw:
        face(raw, token)
    listed = {p["id"]: p for p in admin.get("/api/panels").json()["panels"]}
    note = listed["kitchen"]["basic_face"]
    assert note["shown"] == 3 and note["skipped"] == 3 and note["attached"] is True
    assert note["skipped_kinds"] == {"camera": 1, "entity": 1, "speaker": 1}
    assert listed["kitchen"]["screen_connected"] is True
    assert "basic_face" not in listed["hall"], "every other screen's row is as it was"
    assert admin.get("/api/panels/kitchen").json()["basic_face"]["skipped"] == 3


def test_a_screen_with_no_board_is_told_so(admin_client: AdminClient, ha: MockHA) -> None:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    token = admin_client.post("/api/panels", json={"id": "spare", "name": "Spare"}).json()["token"]
    with without_session(admin_client) as raw:
        model = face(raw, token)
    assert model["tiles"] == [] and "board" in model["problem"]


def test_night_is_the_screens_own_night(house, monkeypatch) -> None:
    admin, token = house
    ctx = admin.raw.app.state.ctx
    with without_session(admin) as raw:
        day = face(raw, token)
        monkeypatch.setattr(ctx.screens, "is_night", lambda panel, now=None: True)
        night = face(raw, token)
    assert day["night"] is False and night["night"] is True
    assert re.fullmatch(r"#[0-9a-f]{6}", night["colors"]["ground"])


# --- a tap ---------------------------------------------------------------------------


def test_a_tap_switches_the_tile_through_the_service_funnel(house, ha) -> None:
    admin, token = house
    with without_session(admin) as raw:
        key = next(t["key"] for t in face(raw, token)["tiles"] if t["label"] == "Lights")
        answer = tap(raw, token, key, False)
    assert answer.status_code == 200 and answer.json() == {"ok": True}
    assert switched(ha) == [("light", "turn_off", {"entity_id": ["light.kitchen_main"]})]


@pytest.mark.adversarial
def test_a_tap_reaches_only_a_switchable_tile_of_the_screens_own_board(house, ha) -> None:
    admin, token = house
    with without_session(admin) as raw:
        tiles = {t["label"]: t["key"] for t in face(raw, token)["tiles"]}
        refused = [
            tap(raw, token, tiles["Garage"], True),          # a reading, not a button
            tap(raw, token, "light.kitchen_under_cabinet", True),  # an entity, not a tile
            tap(raw, token, "entity:lock.front_door", True),  # a tile the page never had
            tap(raw, token, "no-such-tile", True),
        ]
        # Without the CSRF header the cookie alone does nothing.
        raw.get("/basic", headers={"X-Panel-Token": token})
        bare = raw.post("/api/basic/tile", json={"key": tiles["Lights"], "on": False},
                        headers={"X-Panel-Token": token})
    assert [r.json().get("code") for r in refused] == ["not_allowed"] * 4
    assert bare.status_code == 403
    assert switched(ha) == []


@pytest.mark.adversarial
def test_a_tile_the_board_guards_with_a_pin_is_a_reading(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """The page has no PIN pad: it shows the light, and may not switch it."""
    guard = {"tap": {"action": "toggle", "entity_id": "light.kitchen_main", "require_pin": True}}
    token = make_house(admin_client, ha, actions=guard)
    with without_session(admin_client) as raw:
        lights = next(t for t in face(raw, token)["tiles"] if t["label"] == "Lights")
        answer = tap(raw, token, lights["key"], False)
    assert lights["can"] is False and lights["on"] is True
    assert answer.json()["code"] == "not_allowed"
    assert switched(ha) == []


@pytest.mark.adversarial
def test_a_kids_screen_keeps_its_profile_on_the_basic_face(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """The board carries an opener's switch; the kid profile leaves it off the
    full screen (api/panel_ws/hello.py), so the basic face never has it, and a
    tap that names it is refused before Home Assistant hears of it."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    tiles = [{"kind": "light", "label": "Lights", "entity": "light.kitchen_main"},
             {"kind": "entity", "label": "Opener", "entity": "switch.garage_opener"}]
    record = {"id": "kitchen", "name": "Kitchen", "profile_id": "pi-15in-1080p",
              "pages": window_pages(tiles)}
    assert admin_client.put("/api/dashboards/kitchen", json=record).status_code in (200, 201)
    admin_client.post("/api/dashboards/kitchen/publish", params={"force": True})
    token = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"}
    ).json()["token"]
    wait_for_registry(admin_client)
    ctx = admin_client.raw.app.state.ctx
    ctx.panels.save(ctx.panels.get("kitchen").model_copy(update={"room_id": "kitchen"}))
    with without_session(admin_client) as raw:
        before = {t["label"]: t["key"] for t in face(raw, token)["tiles"]}
    assert "Opener" in before, "with no profile the board's own switch is there"
    assign(admin_client, screens={"panel:kitchen": {"profile": "kid"}})
    with without_session(admin_client) as raw:
        model = face(raw, token)
        answer = tap(raw, token, before["Opener"], True)
        lights = tap(raw, token, before["Lights"], False)
    assert [t["label"] for t in model["tiles"]] == ["Lights"]
    assert answer.json()["ok"] is False
    assert lights.json() == {"ok": True}, "a kid may switch the board's lights"
    assert [call[:2] for call in switched(ha)] == [("light", "turn_off")]
