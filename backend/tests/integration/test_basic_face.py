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


def tap(raw, token: str, key: str, on: bool, **extra):
    raw.get("/basic", headers={"X-Panel-Token": token})  # the page: it hands out the CSRF cookie
    return raw.post(
        "/api/basic/tile", json={"key": key, "on": on, **extra},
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


def test_the_wake_clock_and_trash_day_are_said_on_the_page(house, monkeypatch) -> None:
    """#136: a child's ok-to-wake clock (or the screen's own) and trash day,
    in words; nothing of either when neither has its say."""
    from datetime import date

    from homeframe.rules import okwake

    admin, token = house
    with without_session(admin) as raw:
        plain = face(raw, token)
    assert plain["okwake"] is None and plain["trash"] is None
    admin.put("/api/standalone/trash", json={"weekday": date.today().weekday()})
    monkeypatch.setattr(okwake, "stage", lambda policy, now, asleep=False: "ok")
    monkeypatch.setattr(okwake, "windows", lambda policy, now: [])
    with without_session(admin) as raw:
        said = face(raw, token)
        page = raw.get("/basic", headers={"X-Panel-Token": token}).text
    assert said["okwake"] == {"stage": "ok", "text": "OK to get up"}
    assert said["trash"] == "Trash day today"
    assert 'id="okwake"' in page and 'id="trash"' in page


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
    """With no PIN set in the house there is nothing to ask for: the page shows
    the light, and may not switch it."""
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


# --- scenes (#264) -----------------------------------------------------------------


def scene_house(admin: AdminClient, ha: MockHA, actions: dict | None = None) -> str:
    """The kitchen board with a scene tile and a room scene; the screen's token."""
    admin.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    tiles = [{"kind": "light", "label": "Lights", "entity": "light.kitchen_main"},
             {"kind": "scene", "label": "Movie", "entity": "scene.movie_night"}]
    config = {"scenes": [{"entity": "scene.movie_night", "label": "Again"},
                         {"entity": "scene.not_in_the_house", "label": "Gone"}]}
    record = {"id": "kitchen", "name": "Kitchen", "profile_id": "pi-15in-1080p",
              "pages": window_pages(tiles, config, actions=actions)}
    assert admin.put("/api/dashboards/kitchen", json=record).status_code in (200, 201)
    admin.post("/api/dashboards/kitchen/publish", params={"force": True})
    token = admin.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"}
    ).json()["token"]
    wait_for_registry(admin)
    return token


def run(raw, token: str, key: str, **extra):
    raw.get("/basic", headers={"X-Panel-Token": token})
    return raw.post(
        "/api/basic/scene", json={"key": key, **extra},
        headers={"X-Panel-Token": token, CSRF_HEADER_NAME: raw.cookies.get(CSRF_COOKIE_NAME)},
    )


def test_the_boards_scenes_are_buttons_and_a_tap_runs_one(
    admin_client: AdminClient, ha: MockHA
) -> None:
    token = scene_house(admin_client, ha)
    with without_session(admin_client) as raw:
        model = face(raw, token)
        # Once, as the tile labels it; a scene Home Assistant does not have is left out.
        assert model["scenes"] == [{"key": "scene:scene.movie_night", "label": "Movie"}]
        assert [t["label"] for t in model["tiles"]] == ["Lights"], "a scene is not a tile"
        answer = run(raw, token, "scene:scene.movie_night")
    assert answer.status_code == 200 and answer.json() == {"ok": True}
    assert answer.headers["cache-control"] == "no-store"
    assert switched(ha) == [("scene", "turn_on", {"entity_id": ["scene.movie_night"]})]
    listed = admin_client.get("/api/panels/kitchen").json()["basic_face"]
    assert listed["shown"] == 1 and listed["skipped"] == 0


@pytest.mark.adversarial
def test_a_scene_tap_reaches_only_a_scene_of_the_screens_own_board(
    admin_client: AdminClient, ha: MockHA
) -> None:
    token = scene_house(admin_client, ha)
    with without_session(admin_client) as raw:
        refused = [
            run(raw, token, "scene:scene.kitchen_bright"),   # a scene, not this board's
            run(raw, token, "scene:light.kitchen_main"),     # on the board, not a scene
            run(raw, token, "scene.movie_night"),            # not a key the page was given
            run(raw, token, "scene:"),
        ]
        raw.get("/basic", headers={"X-Panel-Token": token})
        bare = raw.post("/api/basic/scene", json={"key": "scene:scene.movie_night"},
                        headers={"X-Panel-Token": token})
        stranger = raw.post("/api/basic/scene", json={"key": "scene:scene.movie_night"})
    assert [r.json().get("code") for r in refused] == ["not_allowed"] * 4
    assert bare.status_code == 403 and stranger.status_code in (401, 403)
    assert switched(ha) == []


@pytest.mark.adversarial
def test_a_scene_the_board_guards_with_a_pin_is_not_offered(
    admin_client: AdminClient, ha: MockHA
) -> None:
    guard = {"tap": {"action": "call-service", "service": "scene.turn_on",
                     "entity_id": "scene.movie_night", "require_pin": True}}
    token = scene_house(admin_client, ha, actions=guard)
    with without_session(admin_client) as raw:
        model = face(raw, token)
        answer = run(raw, token, "scene:scene.movie_night")
    assert model["scenes"] == []
    assert answer.json()["code"] == "not_allowed"
    assert switched(ha) == []


# --- sensors (#264) ----------------------------------------------------------------


def test_sensor_tiles_are_readings_and_never_buttons(admin_client: AdminClient, ha: MockHA) -> None:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    tiles = [{"kind": "entity", "label": "Bedroom", "entity": "sensor.bedroom_temperature"},
             {"kind": "entity", "label": "Motion", "entity": "binary_sensor.bedroom_motion"},
             {"kind": "entity", "label": "Nothing", "entity": "sensor.not_in_the_house"}]
    record = {"id": "kitchen", "name": "Kitchen", "profile_id": "pi-15in-1080p",
              "pages": window_pages(tiles)}
    assert admin_client.put("/api/dashboards/kitchen", json=record).status_code in (200, 201)
    admin_client.post("/api/dashboards/kitchen/publish", params={"force": True})
    token = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"}
    ).json()["token"]
    wait_for_registry(admin_client)
    with without_session(admin_client) as raw:
        model = face(raw, token)
        answer = tap(raw, token, model["tiles"][0]["key"], True)
    # A motion sensor and a sensor Home Assistant does not have are left out, and counted.
    assert [(t["label"], t["state"], t["can"], t["on"]) for t in model["tiles"]] == [
        ("Bedroom", "68.4°", False, None)]
    assert answer.json()["code"] == "not_allowed"
    assert switched(ha) == []
    note = admin_client.get("/api/panels/kitchen").json()["basic_face"]
    assert note["shown"] == 1 and note["skipped_kinds"] == {"entity": 2}


# --- the PIN pad (#264) --------------------------------------------------------------

HOUSE_PIN = "2468"
GUARD_LIGHT = {"tap": {"action": "toggle", "entity_id": "light.kitchen_main",
                       "require_pin": True}}
GUARD_SCENE = {"tap": {"action": "call-service", "service": "scene.turn_on",
                       "entity_id": "scene.movie_night", "require_pin": True}}


def test_a_guarded_tile_is_switched_with_the_houses_pin(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """The server checks the PIN against the stored hash (the funnel's check,
    as the socket uses it); the page is only told to ask."""
    token = make_house(admin_client, ha, actions=GUARD_LIGHT)
    assert admin_client.put("/api/auth/pin", json={"pin": HOUSE_PIN}).status_code in (200, 204)
    with without_session(admin_client) as raw:
        model = face(raw, token)
        lights = next(t for t in model["tiles"] if t["label"] == "Lights")
        assert lights["can"] is True and lights["pin"] is True
        assert "pin" not in next(t for t in model["tiles"] if t["label"] == "Garage")
        assert model["words"]["pin_title"] == "Enter the PIN"
        asked = tap(raw, token, lights["key"], False)
        wrong = tap(raw, token, lights["key"], False, pin="1111")
        assert switched(ha) == []
        right = tap(raw, token, lights["key"], False, pin=HOUSE_PIN)
        too_long = tap(raw, token, lights["key"], False, pin="1" * 13)
    assert asked.json() == {"ok": False, "error": "Enter the PIN", "code": "pin_required"}
    assert wrong.json() == {"ok": False, "error": "Wrong PIN. Try again.", "code": "pin_required"}
    assert right.json() == {"ok": True}
    assert too_long.status_code == 422
    assert switched(ha) == [("light", "turn_off", {"entity_id": ["light.kitchen_main"]})]
    for said in (model["tiles"], model["words"], asked.json(), wrong.json(), right.json()):
        assert HOUSE_PIN not in json.dumps(said) and "1111" not in json.dumps(said)


def test_a_guarded_scene_is_run_with_the_houses_pin(admin_client: AdminClient, ha: MockHA) -> None:
    token = scene_house(admin_client, ha, actions=GUARD_SCENE)
    admin_client.put("/api/auth/pin", json={"pin": HOUSE_PIN})
    with without_session(admin_client) as raw:
        model = face(raw, token)
        assert model["scenes"] == [
            {"key": "scene:scene.movie_night", "label": "Movie", "pin": True}]
        asked = run(raw, token, "scene:scene.movie_night")
        wrong = run(raw, token, "scene:scene.movie_night", pin="0000")
        assert switched(ha) == []
        right = run(raw, token, "scene:scene.movie_night", pin=HOUSE_PIN)
        # The light on the same board is not guarded: no PIN is asked for it.
        key = next(t["key"] for t in model["tiles"] if t["label"] == "Lights")
        plain = tap(raw, token, key, False)
    assert [r.json().get("code") for r in (asked, wrong)] == ["pin_required"] * 2
    assert right.json() == {"ok": True} and plain.json() == {"ok": True}
    assert [call[:2] for call in switched(ha)] == [("scene", "turn_on"), ("light", "turn_off")]


@pytest.mark.adversarial
def test_wrong_pins_lock_the_screens_pad_and_the_right_one_then_waits_too(
    admin_client: AdminClient, ha: MockHA
) -> None:
    from homeframe.panels.basic_face import PIN_TRIES, faces_of

    token = make_house(admin_client, ha, actions=GUARD_LIGHT)
    admin_client.put("/api/auth/pin", json={"pin": HOUSE_PIN})
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hall", "dashboard_id": "kitchen"})
    allowed = PIN_TRIES[0][0]
    with without_session(admin_client) as raw:
        key = next(t["key"] for t in face(raw, token)["tiles"] if t["label"] == "Lights")
        codes = [tap(raw, token, key, False, pin=f"{n:04d}").json()["code"]
                 for n in range(allowed)]
        locked = tap(raw, token, key, False, pin=HOUSE_PIN)
        unasked = tap(raw, token, key, False)
    assert codes == ["pin_required"] * (allowed - 1) + ["pin_locked"]
    assert locked.json()["code"] == "pin_locked" and "Too many" in locked.json()["error"]
    assert unasked.json()["code"] == "pin_locked", "the pad does not come up while locked"
    assert switched(ha) == []
    # Counted for that screen alone, and a right PIN clears the count.
    faces = faces_of(admin_client.raw.app.state.ctx)
    assert all(tries.allows("hall") for tries in faces._pin_tries)
    for tries in faces._pin_tries:
        tries.reset("kitchen")
    with without_session(admin_client) as raw:
        assert tap(raw, token, key, False, pin="9999").json()["code"] == "pin_required"
        assert tap(raw, token, key, False, pin=HOUSE_PIN).json() == {"ok": True}
    assert all(not tries._buckets.get("kitchen") for tries in faces._pin_tries)


@pytest.mark.adversarial
def test_the_pad_knows_each_adult_and_one_lockout_covers_them_all(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """Two adults, two PINs (#239): either opens the tile and is written
    down as theirs; wrong PINs lock the pad for every adult's PIN at once."""
    from homeframe.panels.basic_face import PIN_TRIES

    token = make_house(admin_client, ha, actions=GUARD_LIGHT)
    ctx = admin_client.raw.app.state.ctx
    admin_client.put("/api/auth/pin", json={"pin": HOUSE_PIN})
    jo = ctx.users.create("jo", "Jo", "a-sufficiently-long-password", "viewer",
                          person_entity_id="person.sam")
    ctx.users.set_pin(jo, "1357")
    with without_session(admin_client) as raw:
        key = next(t["key"] for t in face(raw, token)["tiles"] if t["label"] == "Lights")
        assert tap(raw, token, key, False, pin="1357").json() == {"ok": True}
        for n in range(PIN_TRIES[0][0]):
            tap(raw, token, key, True, pin=f"{n:04d}")
        locked = [tap(raw, token, key, True, pin=pin).json()["code"]
                  for pin in (HOUSE_PIN, "1357")]
    assert locked == ["pin_locked", "pin_locked"]
    assert switched(ha) == [("light", "turn_off", {"entity_id": ["light.kitchen_main"]})]
    trail = [e for e in ctx.audit.tail(200) if e["action"] == "control.guarded"]
    assert any(e["detail"]["account"] == "jo" and e["outcome"] == "ok" for e in trail)


# --- the Home Screen icon (#148, panels/home_link.py) ------------------------------


def _home_pass(page_text: str) -> str:
    found = re.search(r'data-home="([A-Za-z0-9._-]+)"', page_text)
    assert found is not None, "the page carries no Home Screen pass"
    return found.group(1)


def _first_open(icon, home: str):
    """The icon opened for the first time: no cookies, the address it was made for."""
    icon.cookies.clear()
    return icon.get(f"/basic?home={home}", follow_redirects=False)


def _icon_key(opened) -> str:
    line = next(
        line for line in opened.headers.get_list("set-cookie")
        if line.startswith("hadash_basic_home=")
    )
    return line.split(";", 1)[0].split("=", 1)[1]


def test_a_home_screen_icon_pairs_itself_once_with_a_key_of_its_own(house, ha) -> None:
    admin, token = house
    with without_session(admin) as safari:
        page = safari.get("/basic", headers={"X-Panel-Token": token})
        home = _home_pass(page.text)
        # Safari's page sets no icon cookie: it has the screen's key.
        assert "hadash_basic_home=" not in page.headers.get("set-cookie", "")
    # The pass is not the screen's key, and the key is nowhere in the page.
    assert token not in page.text and token not in home

    with without_session(admin) as icon:
        opened = _first_open(icon, home)
        # Spent: the icon gets a key of its own, and the pass leaves the address.
        assert opened.status_code == 303, opened.text
        assert opened.headers["location"] == "/basic"
        assert opened.headers["referrer-policy"] == "no-referrer"
        key = _icon_key(opened)
        assert key and key != home and key != token
        assert "hadash_panel=" not in opened.headers.get("set-cookie", "")
        cookie = next(
            line for line in opened.headers.get_list("set-cookie")
            if line.startswith("hadash_basic_home=")
        )
        assert "httponly" in cookie.lower() and "samesite=lax" in cookie.lower()
        # The page itself, by the key: no pass in it (the icon needs none).
        page = icon.get("/basic", follow_redirects=False)
        assert page.status_code == 200
        assert 'data-home=""' in page.text
        # Its own requests ride the key.
        model = icon.get("/api/basic/face")
        assert model.status_code == 200
        assert "home" not in model.json()
        lights = next(t["key"] for t in model.json()["tiles"] if t["label"] == "Lights")
        tapped = icon.post(
            "/api/basic/tile", json={"key": lights, "on": True},
            headers={CSRF_HEADER_NAME: icon.cookies.get(CSRF_COOKIE_NAME)},
        )
        assert tapped.status_code == 200, tapped.text
        # Opened again from its icon (the spent pass still in the address): the key opens it.
        assert icon.get(f"/basic?home={home}", follow_redirects=False).status_code == 200

        # The key opens the basic view and nothing else of the screen's.
        assert icon.get("/panel", follow_redirects=False).status_code in (303, 401, 403)
        assert icon.get("/api/notes/here").status_code in (401, 403)

    # The same pass from Safari's history or a screenshot: spent, the pairing page.
    with without_session(admin) as copy:
        again = _first_open(copy, home)
        assert again.status_code == 303 and again.headers["location"] == "/pair"
        assert "hadash_basic_home=" not in again.headers.get("set-cookie", "")
        assert copy.get("/api/basic/face").status_code == 401

    # The admin sees the icon beside the screen's token, never its key.
    listed = admin.get("/api/panels/kitchen").json()
    shown = listed.get("panel", listed)
    assert shown["home_icon"]["created_at"] and shown["home_icon"]["last_seen"]
    assert key not in json.dumps(listed)


def test_safaris_page_shows_the_next_pass_once_one_is_spent(house) -> None:
    admin, token = house
    with without_session(admin) as safari:
        first = _home_pass(safari.get("/basic", headers={"X-Panel-Token": token}).text)
        # Safari opening its own address (the pass in it) spends nothing: it has the key.
        assert safari.get(
            f"/basic?home={first}", headers={"X-Panel-Token": token}).status_code == 200
        assert face(safari, token)["home"] == first
    with without_session(admin) as icon:
        first_key = _icon_key(_first_open(icon, first))
    with without_session(admin) as safari:
        # The poll's answer carries the next one, and the address follows it (basic.js).
        second = face(safari, token)["home"]
        assert second and second != first
        assert _home_pass(safari.get("/basic", headers={"X-Panel-Token": token}).text) == second
    # A second icon made from it pairs, and the first icon's key ends: one icon a screen.
    with without_session(admin) as icon:
        opened = _first_open(icon, second)
        assert opened.status_code == 303 and opened.headers["location"] == "/basic"
        assert icon.get("/api/basic/face").status_code == 200
    with without_session(admin) as icon:
        icon.cookies.set("hadash_basic_home", first_key)
        assert icon.get("/api/basic/face").status_code == 401


def test_only_one_browser_spends_a_pass(house) -> None:
    admin, token = house
    with without_session(admin) as safari:
        home = _home_pass(safari.get("/basic", headers={"X-Panel-Token": token}).text)
    with without_session(admin) as first:
        opened = _first_open(first, home)
        key = _icon_key(opened)
    with without_session(admin) as second:
        assert _first_open(second, home).headers["location"] == "/pair"
    # The first icon's key still opens it.
    with without_session(admin) as icon:
        icon.cookies.set("hadash_basic_home", key)
        assert icon.get("/api/basic/face").status_code == 200


def test_the_pass_in_an_address_opens_the_page_alone_and_the_address_is_told_to_nobody(
    house, ha, capfd
) -> None:
    admin, token = house
    with without_session(admin) as safari:
        home = _home_pass(safari.get("/basic", headers={"X-Panel-Token": token}).text)
    with without_session(admin) as icon:
        icon.cookies.clear()
        # In the address of the page's own routes it is no pass at all: only the
        # page's address ever carries it, so only the page reads it from one.
        assert icon.get(f"/api/basic/face?home={home}").status_code == 401
        tapped = icon.post(f"/api/basic/tile?home={home}", json={"key": "x", "on": True})
        assert tapped.status_code in (401, 403)
        scene = icon.post(f"/api/basic/scene?home={home}", json={"key": "x"})
        assert scene.status_code in (401, 403)
        # A changed pass as the cookie opens none of them either. (An unspent one
        # there is an icon made before #271: tested below.)
        icon.cookies.set("hadash_basic_home", home[:-2] + "xx")
        assert icon.get("/api/basic/face").status_code == 401
        icon.cookies.clear()
        # And none of that spent it.
        opened = _first_open(icon, home)
        assert opened.status_code == 303 and opened.headers["location"] == "/basic"
        assert "no-store" in opened.headers["cache-control"]
        page = icon.get("/basic", follow_redirects=False)
        assert page.headers["referrer-policy"] == "no-referrer"
        assert '<meta name="referrer" content="no-referrer">' in page.text
        assert "no-store" in page.headers["cache-control"]
        # A pass that opens nothing is sent on without it, and the same goes for its referrer.
        icon.cookies.clear()
        refused = icon.get("/basic?home=not-a-pass", follow_redirects=False)
        assert refused.status_code == 303 and "home=" not in refused.headers["location"]
        assert refused.headers["referrer-policy"] == "no-referrer"
    # Never written to the server's log (uvicorn's access log is off; nothing logs an address).
    out, err = capfd.readouterr()
    assert home not in out and home not in err


def test_an_icon_made_before_the_key_opens_once_more_and_pairs(house) -> None:
    """A pass made before #271 (no count; it rode the old cookie too) pairs the icon once."""
    from homeframe.panels import home_link

    admin, _token = house
    ctx = admin.raw.app.state.ctx
    panel = ctx.panels.get("kitchen")
    old = home_link._serializer(ctx).dumps([panel.id, home_link._fingerprint(panel)])  # noqa: SLF001
    with without_session(admin) as icon:
        icon.cookies.clear()
        icon.cookies.set("hadash_basic_home", old)
        opened = icon.get(f"/basic?home={old}", follow_redirects=False)
        assert opened.status_code == 303 and opened.headers["location"] == "/basic"
        assert _icon_key(opened) != old
    with without_session(admin) as copy:
        assert _first_open(copy, old).headers["location"] == "/pair"


def test_an_old_icons_page_open_across_the_update_pairs_at_its_next_poll(house) -> None:
    from homeframe.panels import home_link

    admin, _token = house
    ctx = admin.raw.app.state.ctx
    panel = ctx.panels.get("kitchen")
    old = home_link._serializer(ctx).dumps([panel.id, home_link._fingerprint(panel)])  # noqa: SLF001
    with without_session(admin) as icon:
        icon.cookies.clear()
        icon.cookies.set("hadash_basic_home", old)
        polled = icon.get("/api/basic/face")
        assert polled.status_code == 200
        key = _icon_key(polled)
        assert key != old
        icon.cookies.clear()
        icon.cookies.set("hadash_basic_home", key)
        assert icon.get("/api/basic/face").status_code == 200
        # Once only.
        icon.cookies.set("hadash_basic_home", old)
        assert icon.get("/api/basic/face").status_code == 401


def test_a_home_screen_icon_ends_with_the_screens_key(house) -> None:
    admin, token = house
    with without_session(admin) as safari:
        home = _home_pass(safari.get("/basic", headers={"X-Panel-Token": token}).text)
    with without_session(admin) as icon:
        # A pass somebody changed, or made up: the pairing page, and no model.
        for bad in (home[:-2] + "xx", "not-a-pass", "x" * 500):
            refused = _first_open(icon, bad)
            assert refused.status_code == 303 and refused.headers["location"] == "/pair"
            assert icon.get("/api/basic/face").status_code == 401
        key = _icon_key(_first_open(icon, home))
    # A new key for the screen (paired again, replaced): the icon's key stops too.
    rotated = admin.post("/api/panels/kitchen/token")
    assert rotated.status_code in (200, 201), rotated.text
    assert admin.get("/api/panels/kitchen").json().get("home_icon") is None
    with without_session(admin) as icon:
        icon.cookies.set("hadash_basic_home", key)
        assert icon.get("/api/basic/face").status_code == 401
        gone = icon.get(f"/basic?home={home}", follow_redirects=False)
        assert gone.status_code == 303 and gone.headers["location"] == "/pair"
    new_token = rotated.json()["token"]
    # Revoked: the same.
    with without_session(admin) as safari:
        fresh = _home_pass(safari.get("/basic", headers={"X-Panel-Token": new_token}).text)
    with without_session(admin) as icon:
        key = _icon_key(_first_open(icon, fresh))
    assert admin.delete("/api/panels/kitchen/token").status_code == 200
    with without_session(admin) as icon:
        icon.cookies.set("hadash_basic_home", key)
        assert icon.get("/api/basic/face").status_code == 401


def test_the_admin_signs_the_icon_out_and_the_screen_keeps_its_key(house) -> None:
    admin, token = house
    with without_session(admin) as safari:
        home = _home_pass(safari.get("/basic", headers={"X-Panel-Token": token}).text)
    with without_session(admin) as icon:
        key = _icon_key(_first_open(icon, home))
    with without_session(admin) as safari:
        unspent = face(safari, token)["home"]
    forgot = admin.delete("/api/panels/kitchen/home-icon")
    assert forgot.status_code == 200, forgot.text
    assert forgot.json()["home_icon"] is None and forgot.json()["has_token"] is True
    with without_session(admin) as icon:
        icon.cookies.set("hadash_basic_home", key)
        assert icon.get("/api/basic/face").status_code == 401
        # The pass Safari showed and nobody spent ends with it.
        assert _first_open(icon, unspent).headers["location"] == "/pair"
    with without_session(admin) as safari:
        # Safari's page goes on, with a fresh pass for a new icon.
        assert face(safari, token)["home"] not in ("", unspent)
    # Said in the house's activity, and refused to anyone but an admin.
    with without_session(admin) as stranger:
        assert stranger.delete("/api/panels/kitchen/home-icon").status_code in (401, 403)


def test_a_deleted_screens_icon_opens_nothing(house) -> None:
    admin, token = house
    with without_session(admin) as safari:
        home = _home_pass(safari.get("/basic", headers={"X-Panel-Token": token}).text)
    with without_session(admin) as icon:
        key = _icon_key(_first_open(icon, home))
    with without_session(admin) as safari:
        unspent = face(safari, token)["home"]
    assert admin.delete("/api/panels/kitchen").status_code in (200, 204)
    with without_session(admin) as icon:
        icon.cookies.set("hadash_basic_home", key)
        assert icon.get("/api/basic/face").status_code == 401
        assert _first_open(icon, unspent).status_code == 303
        assert _first_open(icon, unspent).headers["location"] == "/pair"
