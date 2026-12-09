"""Who may do what, enforced on the server (docs/PERMISSIONS.md).

The hard rule, as a matrix: for the Kid and the Guest profile, on every road
a call can take to Home Assistant (a wall's socket, a phone's socket, the
service funnel every other route uses, a TV, an admin's Preview as), no call
reaches a lock, the alarm, a garage door, a gate or a door, however it is
spelled. The board is made to carry every one of those things, so the board's
own scope (security-1) is not what refuses them: the profile is.

Then the rest of the profiles' rules, each once: rooms, kinds, hours, delete,
settings, an ended guest, the intersection of a screen and a person, and that
a house that never chose anything behaves exactly as before.
"""

from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timedelta

import pytest

from homeframe.ha.service import NotPermitted, ServiceCallError
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_pages
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

#: Everything on the board, so the board's scope lets each call through to the
#: profile's check.
SENSITIVE_ENTITIES = [
    "lock.front_door", "alarm_control_panel.home", "cover.garage_door",
    "switch.garage_opener", "button.front_gate", "switch.side_door_relay",
    "script.open_garage", "scene.movie_night",
]

#: (domain, service, target, service_data): every spelling of "open the house".
SENSITIVE_CALLS = [
    ("lock", "unlock", {"entity_id": "lock.front_door"}, {}),
    ("lock", "open", {"entity_id": "lock.front_door"}, {}),
    ("lock", "lock", {"entity_id": "lock.front_door"}, {}),
    ("alarm_control_panel", "alarm_disarm", {"entity_id": "alarm_control_panel.home"}, {}),
    ("alarm_control_panel", "alarm_arm_away", {"entity_id": "alarm_control_panel.home"}, {}),
    ("cover", "open_cover", {"entity_id": "cover.garage_door"}, {}),
    ("cover", "toggle", {"entity_id": "cover.garage_door"}, {}),
    ("homeassistant", "toggle", {"entity_id": "lock.front_door"}, {}),
    ("homeassistant", "turn_on", {"entity_id": "cover.garage_door"}, {}),
    ("switch", "turn_on", {"entity_id": "switch.garage_opener"}, {}),
    ("switch", "toggle", {"entity_id": "switch.side_door_relay"}, {}),
    ("button", "press", {"entity_id": "button.front_gate"}, {}),
    # The entity in the data, the legacy shape.
    ("lock", "unlock", {}, {"entity_id": "lock.front_door"}),
    ("script", "turn_on", {"entity_id": "script.open_garage"}, {}),
    ("scene", "turn_on", {"entity_id": "scene.movie_night"}, {}),
]
#: Calls whose reach Homeframe cannot see: refused for any restricted profile.
UNCHECKABLE_CALLS = [
    ("lock", "unlock", {"area_id": "hallway"}, {}),
    ("cover", "open_cover", {"entity_id": "all"}, {}),
    ("light", "turn_on", {"device_id": "dev_kitchen_lights"}, {}),
    ("alarm_control_panel", "alarm_disarm", {}, {}),
]
PROFILES = ["kid", "guest"]


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        # So a test can change the house as Home Assistant would (`runner.call`).
        runner.mock.runner = runner  # type: ignore[attr-defined]
        yield runner.mock


def ctx_of(client: AdminClient):
    return client.raw.app.state.ctx


def board() -> dict:
    tiles = [{"kind": "light", "entity": "light.kitchen_main"},
             {"kind": "entity", "entity": "fan.bedroom"},
             {"kind": "entity", "entity": "media_player.living_room"},
             {"kind": "entity", "entity": "climate.hallway"},
             *({"kind": "entity", "entity": e} for e in SENSITIVE_ENTITIES)]
    return {"id": "kitchen", "name": "Kitchen", "profile_id": "pi-15in-1080p",
            "pages": window_pages(tiles, {"locks": {"entities": ["lock.front_door"]}})}


def wait_for_registry(client: AdminClient) -> None:
    for _ in range(200):
        if client.get("/api/ha/status").json().get("registry_synced"):
            return
        time.sleep(0.05)
    raise AssertionError("registry never synced")


@pytest.fixture
def house(admin_client: AdminClient, ha: MockHA) -> tuple[AdminClient, str]:
    """The kitchen board on the kitchen wall (in the kitchen), and Sam's phone."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    assert admin_client.put("/api/dashboards/kitchen", json=board()).status_code in (200, 201)
    # Forced: the board names openers the mock house does not have, on purpose.
    published = admin_client.post("/api/dashboards/kitchen/publish", params={"force": True})
    assert published.status_code == 200, published.text
    made = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"})
    assert made.status_code == 201, made.text
    wait_for_registry(admin_client)
    ctx = ctx_of(admin_client)
    panel = ctx.panels.get("kitchen")
    ctx.panels.save(panel.model_copy(update={"room_id": "kitchen"}))
    sam = admin_client.post("/api/users", json={
        "id": "sam", "name": "Sam", "password": "a-long-enough-password",
        "person_entity_id": "person.sam", "dashboard_id": "kitchen"})
    assert sam.status_code == 201, sam.text
    return admin_client, made.json()["token"]


def assign(client: AdminClient, **body) -> dict:
    current = client.get("/api/permissions").json()["config"]
    response = client.put("/api/permissions", json={**current, **body})
    assert response.status_code == 200, response.text
    return response.json()


def call(ws, domain: str, service: str, target: dict, data: dict, msg_id: int = 1) -> dict:
    ws.send_json({"type": "call_service", "id": msg_id, "domain": domain, "service": service,
                  "target": target, "service_data": data})
    for _ in range(20):
        message = ws.receive_json()
        if message.get("type") == "result" and message.get("id") == msg_id:
            return message
    raise AssertionError("no result frame")


def hello_of(ws) -> dict:
    hello = ws.receive_json()
    assert hello["type"] == "hello"
    ws.receive_json()  # states
    return hello


def assert_refused(results: list[tuple[tuple, dict]], ha: MockHA) -> None:
    """Every call refused, the sensitive ones by the profile itself (an
    uncheckable target may meet the board's own scope first: `not_allowed`)."""
    sensitive = {(d, s, str(t), str(x)) for d, s, t, x in SENSITIVE_CALLS}
    allowed = [(what, r) for what, r in results if r.get("success") or r.get("code") not in (
        ("not_permitted",) if (what[0], what[1], str(what[2]), str(what[3])) in sensitive
        else ("not_permitted", "not_allowed"))]
    assert allowed == [], f"reached past the profile: {allowed}"
    assert ha.service_calls == [], "a refused call reached Home Assistant"


# --- the hard rule, on every road -------------------------------------------


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", PROFILES)
def test_a_screens_socket_never_reaches_a_lock_alarm_or_garage(house, ha, profile) -> None:
    admin, token = house
    # Simple's switch on, and every kind the admin can give: none of it loosens Kid or Guest.
    assign(admin, screens={"panel:kitchen": {"profile": profile}}, simple_locks=True,
           options={profile: {"kinds": ["lights", "switches", "covers", "media", "climate"],
                              "rooms": ["kitchen", "garage", "hallway"]}})
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        results = [((d, s, t, x), call(ws, d, s, t, x, i))
                   for i, (d, s, t, x) in enumerate(SENSITIVE_CALLS + UNCHECKABLE_CALLS, 1)]
    assert_refused(results, ha)


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", PROFILES)
def test_a_persons_phone_never_reaches_a_lock_alarm_or_garage(house, ha, profile) -> None:
    admin, _ = house
    assign(admin, people={"person_sam": {"profile": profile}}, simple_locks=True)
    with without_session(admin) as phone:
        assert phone.post("/api/auth/login", json={
            "username": "sam", "password": "a-long-enough-password"}).status_code == 200
        with phone.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
            hello_of(ws)
            results = [((d, s, t, x), call(ws, d, s, t, x, i))
                       for i, (d, s, t, x) in enumerate(SENSITIVE_CALLS + UNCHECKABLE_CALLS, 1)]
    assert_refused(results, ha)


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("caller", ["panel:kitchen", "tv:den", "user:sam", "guest"])
def test_the_funnel_refuses_every_road_that_names_a_caller(house, ha, profile, caller) -> None:
    """The service funnel every other route goes through (a house alert's
    action, a TV's alert button, a to-do item, a calendar event): whoever the
    caller is, a Kid or Guest caller is refused before Home Assistant."""
    admin, _ = house
    assign(admin, screens={"panel:kitchen": {"profile": profile}, "tv:den": {"profile": profile},
                           "visitors": {"profile": profile}},
           people={"person_sam": {"profile": profile}})
    services = ctx_of(admin).services
    refused = []
    for domain, service, target, data in SENSITIVE_CALLS + UNCHECKABLE_CALLS:
        with pytest.raises(NotPermitted) as caught:
            asyncio.run(services.call(domain, service, target=target, service_data=data,
                                      caller=caller))
        refused.append(caught.value.code)
    assert set(refused) == {"not_permitted"}
    assert ha.service_calls == []


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", PROFILES)
def test_a_tvs_calls_that_wait_for_an_answer_are_checked_too(house, ha, profile) -> None:
    """The TV's proxy sends `return_response` calls straight to Home
    Assistant, past the funnel: the profile is asked there as well."""
    from homeframe.tv import ha_proxy

    admin, _ = house
    assign(admin, screens={"tv:den": {"profile": profile}})
    ha_proxy.bind(ctx_of(admin))
    session = ha_proxy.TvHaSession("den", lambda _m: asyncio.sleep(0))
    session._ids = {"lock.front_door", "cover.garage_door"}

    async def go():
        return [await session.call({"domain": d, "service": s, "target": t, "service_data": x,
                                    "return_response": True})
                for d, s, t, x in [("lock", "unlock", {"entity_id": "lock.front_door"}, {}),
                                   ("cover", "open_cover", {"entity_id": "cover.garage_door"}, {})]]

    for answer in asyncio.run(go()):
        assert answer["ok"] is False
    assert ha.service_calls == []


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", PROFILES)
def test_preview_as_refuses_what_the_profile_would(house, ha, profile) -> None:
    admin, _ = house
    with admin.raw.websocket_connect(f"/ws/panel?dashboard_id=kitchen&as={profile}") as ws:
        hello = hello_of(ws)
        assert hello["access"]["profile"] == profile
        result = call(ws, "lock", "unlock", {"entity_id": "lock.front_door"}, {})
    assert result["code"] == "not_permitted"
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_only_an_admin_may_preview_as(house, ha) -> None:
    """`?as=` on a screen's own token is ignored: a wall cannot make itself an admin."""
    admin, token = house
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}&as=kid") as ws:
        hello = hello_of(ws)
    assert "access" not in hello


@pytest.mark.adversarial
def test_the_options_cannot_give_kid_or_guest_scripts_or_scenes(house) -> None:
    admin, _ = house
    for profile in PROFILES:
        current = admin.get("/api/permissions").json()["config"]
        response = admin.put("/api/permissions", json={
            **current, "options": {profile: {"kinds": ["lights", "scenes"]}}})
        assert response.status_code == 422, response.text
        assert "never" in response.json()["detail"]


@pytest.mark.adversarial
def test_a_record_edited_by_hand_still_never_gives_a_kid_the_door(house, ha) -> None:
    """A stored record that asks for scenes for a kid does not validate; its
    assignments still hold and its options are dropped, never all-Adult."""
    admin, token = house
    ctx = ctx_of(admin)
    ctx.permissions._col.put("permissions", {
        "id": "permissions", "screens": {"panel:kitchen": {"profile": "kid"}},
        "people": {}, "options": {"kid": {"kinds": ["scenes", "lights"]}},
        "simple_locks": True, "revision": 3, "schema_version": 1})
    ctx.permissions._cached = None
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello = hello_of(ws)
        results = [((d, s, t, x), call(ws, d, s, t, x, i))
                   for i, (d, s, t, x) in enumerate(SENSITIVE_CALLS, 1)]
    assert hello["access"]["profile"] == "kid"
    assert_refused(results, ha)


# --- what the screen is served -----------------------------------------------


def test_a_kid_screen_is_served_its_doors_as_status_only(house) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "kid"}})
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello = hello_of(ws)
    config = hello["dashboard"]["pages"][0]["widgets"][0]["config"]
    assert config["locks"]["read_only"] is True
    assert config["locks"]["ask"] == "ask_adult"
    tiles = [tile["entity"] for tile in config["tiles"]]
    assert "light.kitchen_main" in tiles
    for entity in SENSITIVE_ENTITIES:
        assert entity not in tiles, f"{entity} offered on a kid's screen"
    assert hello["access"] == {"profile": "kid", "profiles": ["kid"], "settings": False,
                               "ended": False, "music": "full", "play_next": True}


def test_a_simple_screen_wears_clear_with_the_largest_text(house) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "simple"}})
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello = hello_of(ws)
    assert hello["text_size"] == {"screen": "larger", "person": "larger"}
    assert hello["appearance"]["theme"]["id"] == "clear"


# --- the other rules, each once ----------------------------------------------


def test_a_kid_may_switch_the_boards_lights(house, ha) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "kid"}})
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        light = call(ws, "light", "toggle", {"entity_id": "light.kitchen_main"}, {})
        climate = call(ws, "climate", "set_temperature", {"entity_id": "climate.hallway"},
                       {"temperature": 80}, 2)
    assert light["success"] is True, light
    assert climate["code"] == "not_permitted" and climate["reason"] == "ask_adult"
    assert [c.service for c in ha.service_calls] == ["toggle"]


def test_a_guest_has_the_room_the_screen_is_in(house, ha) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        here = call(ws, "light", "toggle", {"entity_id": "light.kitchen_main"}, {})
        elsewhere = call(ws, "fan", "toggle", {"entity_id": "fan.bedroom"}, {}, 2)
    assert here["success"] is True, here
    assert elsewhere["code"] == "not_permitted" and elsewhere["reason"] == "not_here"


def test_a_guest_whose_last_day_has_passed_can_do_nothing(house, ha) -> None:
    admin, token = house
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    assign(admin, screens={"panel:kitchen": {"profile": "guest", "expires": yesterday}})
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello = hello_of(ws)
        result = call(ws, "light", "toggle", {"entity_id": "light.kitchen_main"}, {})
    assert hello["access"]["ended"] is True
    assert result["reason"] == "ended"
    assert ha.service_calls == []


def test_tv_time_holds_outside_its_hours(house, ha, monkeypatch) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "kid"}},
           options={"kid": {"media_hours": [{"start": "16:00", "end": "19:30"}]}})
    from homeframe.permissions import service as permissions_service

    tz = datetime.now().astimezone().tzinfo
    monkeypatch.setattr(permissions_service, "_now",
                        lambda: datetime(2026, 12, 2, 21, 0, tzinfo=tz))
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        late = call(ws, "media_player", "media_play_pause",
                    {"entity_id": "media_player.living_room"}, {})
        monkeypatch.setattr(permissions_service, "_now",
                            lambda: datetime(2026, 12, 2, 17, 0, tzinfo=tz))
        afternoon = call(ws, "media_player", "media_play_pause",
                         {"entity_id": "media_player.living_room"}, {}, 2)
    assert late["reason"] == "media_time"
    assert afternoon["success"] is True, afternoon


def test_a_persons_profile_goes_with_their_account_not_the_screen(house, ha) -> None:
    """Sam's account carries Sam's Kid profile; the kitchen wall (Adult) has none."""
    admin, _ = house
    assign(admin, people={"person_sam": {"profile": "kid"}})
    permissions = ctx_of(admin).permissions
    policies = permissions.policies_for("user:sam")
    assert [p.profile for p in policies] == ["kid"]
    assert permissions.policies_for("panel:kitchen") == []


def test_refusals_are_written_down_once_per_burst(house, ha) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "kid"}})
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello_of(ws)
        for i in range(1, 6):
            call(ws, "lock", "unlock", {"entity_id": "lock.front_door"}, {}, i)
    trail = [e for e in ctx_of(admin).audit.tail(200) if e["action"] == "permissions.refused"]
    assert len(trail) == 1
    assert trail[0]["actor"] == "panel:kitchen"
    assert trail[0]["detail"]["profile"] == "kid"
    page = admin.get("/api/permissions").json()
    assert page["refusals"][0]["sentence"] == (
        "The screen “Kitchen” (Kid) was not allowed to use “Front Door Lock”.")
    sentences = [item["sentence"] for item in admin.get("/api/activity").json()["items"]]
    assert page["refusals"][0]["sentence"] in sentences


# --- the screens' other routes -----------------------------------------------


def _panel_headers(token: str) -> dict:
    return {"X-Panel-Token": token}


@pytest.mark.adversarial
def test_a_kid_screen_cannot_delete_an_event_by_hand(house, ha) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "kid"}})
    with without_session(admin) as anon:
        response = anon.post("/api/ha/calendar/event/delete", headers=_panel_headers(token),
                             json={"entity_id": "calendar.family", "uid": "abc"})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "not_permitted"
    assert response.json()["detail"]["reason"] == "ask_adult"


@pytest.mark.adversarial
def test_a_guest_screen_cannot_use_music_or_cameras(house) -> None:
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        music = anon.post("/api/music/mode/transport", headers=_panel_headers(token),
                          json={"action": "play"})
        cameras = anon.get("/api/frigate/cameras", headers=_panel_headers(token))
        volume = anon.put("/api/panels/kitchen/android/volume", headers=_panel_headers(token),
                          json={"percent": 100})
    for response in (music, cameras, volume):
        assert response.status_code == 403, response.text
        assert response.json()["detail"]["code"] == "not_permitted"


@pytest.mark.adversarial
def test_a_guest_screen_cannot_open_a_cameras_stream_socket(house) -> None:
    """The cameras' rule is read from HTTP requests (permissions/http.py); the
    MSE stream is a socket, and went around it: a Guest screen refused the
    camera list could still open the picture (#135)."""
    from starlette.websockets import WebSocketDisconnect

    admin, token = house

    def refused() -> str:
        with without_session(admin) as anon, pytest.raises(WebSocketDisconnect) as closed:
            with anon.websocket_connect(f"/api/frigate/mse?stream=front_door&token={token}"):
                pass
        return closed.value.reason

    # No profile: as far as Frigate, which this house does not have.
    assert refused() in ("Unknown stream", "Frigate unavailable")
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    assert refused() == "Not permitted"
    trail = [e for e in ctx_of(admin).audit.tail(200) if e["action"] == "permissions.refused"]
    assert trail[0]["actor"] == "panel:kitchen" and trail[0]["detail"]["what"] == "cameras"


@pytest.mark.adversarial
def test_a_kid_screen_cannot_request_from_the_media_tile(house, ha) -> None:
    """#103: the Kid profile allows TV and music (`media`), but asking Seerr for
    a title is an adult's, as on the TVs: refused, and written down."""
    admin, token = house
    ctx = ctx_of(admin)
    asked: list = []

    async def request_media(*args, **kwargs):
        asked.append(args)
        return {"id": 1}

    ctx.overseerr.request_media = request_media
    assign(admin, screens={"panel:kitchen": {"profile": "kid"}})
    with without_session(admin) as anon:
        response = anon.post("/api/media/request", headers=_panel_headers(token),
                             json={"media_type": "movie", "media_id": 929590})
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == {"error": "Ask an adult", "code": "not_permitted",
                                         "reason": "ask_adult"}
    assert asked == []
    trail = [e for e in ctx.audit.tail(200) if e["action"] == "permissions.refused"]
    assert trail[0]["actor"] == "panel:kitchen"
    assert trail[0]["detail"]["what"] == "media_request"
    assert trail[0]["detail"]["why"] == "request"
    # A guest screen is told it is not for this screen; an Adult screen requests.
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}},
           options={"guest": {"kinds": ["lights", "media"]}})
    with without_session(admin) as anon:
        response = anon.post("/api/media/request", headers=_panel_headers(token),
                             json={"media_type": "movie", "media_id": 929590})
    assert response.status_code == 403
    assert response.json()["detail"]["reason"] == "not_here"
    assert asked == []


@pytest.mark.adversarial
def test_a_kid_screens_todo_call_is_a_panel_call_not_an_accounts(house, ha) -> None:
    """A wall adding to a list used to be named `user:<panel id>`; under a
    profile that would have read as an unknown account, with no profile."""
    admin, token = house
    assign(admin, screens={"panel:kitchen": {"profile": "guest"}})
    with without_session(admin) as anon:
        response = anon.post("/api/ha/todo/add", headers=_panel_headers(token),
                             json={"entity_id": "todo.shopping", "item": "Milk"})
    assert response.status_code == 403, response.text
    assert ha.service_calls == []


# --- nothing changes until somebody chooses ----------------------------------


def test_a_house_that_never_chose_is_as_it_was(house, ha) -> None:
    admin, token = house
    assert ctx_of(admin).permissions.get().restricts_anything is False
    with without_session(admin) as anon, anon.websocket_connect(
            f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
        hello = hello_of(ws)
        result = call(ws, "lock", "unlock", {"entity_id": "lock.front_door"}, {})
    assert "access" not in hello
    config = hello["dashboard"]["pages"][0]["widgets"][0]["config"]
    assert config["locks"] == {"entities": ["lock.front_door"]}
    assert result["success"] is True, result
    with without_session(admin) as anon:
        assert anon.get("/api/frigate/cameras", headers=_panel_headers(token)).status_code == 200


def test_saving_is_refused_over_a_newer_copy(house) -> None:
    admin, _ = house
    first = admin.get("/api/permissions").json()["config"]
    assign(admin, screens={"panel:kitchen": {"profile": "kid"}})
    stale = admin.put("/api/permissions", json={**first, "screens": {}})
    assert stale.status_code == 409


def test_the_page_lists_what_can_be_given_a_profile(house) -> None:
    admin, _ = house
    page = admin.get("/api/permissions").json()
    keys = [screen["key"] for screen in page["screens"]]
    assert "panel:kitchen" in keys and "visitors" in keys
    assert any(person["id"] == "person_sam" and person["accounts"] == ["Sam"]
               for person in page["people"])
    assert [p["id"] for p in page["profiles"]] == ["admin", "adult", "kid", "guest", "simple"]
    assert any(room["id"] == "kitchen" for room in page["rooms"])


def test_only_an_admin_reads_or_changes_permissions(house) -> None:
    admin, token = house
    with without_session(admin) as anon:
        assert anon.get("/api/permissions", headers=_panel_headers(token)).status_code == 401
        assert anon.put("/api/permissions", headers=_panel_headers(token),
                        json={}).status_code in (401, 403)


def test_service_call_error_is_the_base_of_a_refusal() -> None:
    """Every route that already catches ServiceCallError catches a refusal."""
    assert issubclass(NotPermitted, ServiceCallError)


# --- approved scenes and scripts (#65) ------------------------------------------


def _approve(client: AdminClient, *scenes: str):
    current = client.get("/api/permissions").json()["config"]
    return client.put("/api/permissions", json={
        **current, "screens": {"panel:kitchen": {"profile": "kid"}},
        "options": {"kid": {"scenes": list(scenes)}}})


@pytest.mark.adversarial
def test_a_script_that_unlocks_a_door_cannot_be_approved(house, ha) -> None:
    admin, _ = house
    ha.state.script_configs["script.bedtime"] = {"sequence": [
        {"action": "light.turn_off", "target": {"entity_id": "light.kitchen_main"}},
        {"action": "script.turn_on", "target": {"entity_id": "script.lock_up"}}]}
    ha.state.script_configs["script.lock_up"] = {"sequence": [
        {"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}}]}
    refused = _approve(admin, "script.bedtime")
    assert refused.status_code == 422, refused.text
    words = refused.json()["detail"]
    assert "Front Door Lock" in words and "script.lock_up" in words
    assert admin.get("/api/permissions").json()["config"]["options"] == {}


@pytest.mark.adversarial
def test_an_approved_scene_runs_from_a_kid_screen_until_home_assistant_changes_it(
        house, ha) -> None:
    admin, token = house
    ha.runner.call(ha.set_state("scene.movie_night", "scening",
                                {"entity_id": ["light.kitchen_main"]}))
    time.sleep(0.3)
    saved = _approve(admin, "scene.movie_night")
    assert saved.status_code == 200, saved.text
    assert saved.json()["scenes"]["scene.movie_night"]["ok"] is True
    assert saved.json()["config"]["options"]["kid"]["scenes"] == ["scene.movie_night"]

    def tap(msg_id: int) -> dict:
        with without_session(admin) as anon, anon.websocket_connect(
                f"/ws/panel?dashboard_id=kitchen&token={token}") as ws:
            hello = hello_of(ws)
            tiles = [t.get("entity") for page in hello["dashboard"]["pages"]
                     for w in page.get("widgets") or []
                     for t in (w.get("config") or {}).get("tiles") or []]
            return {"result": call(ws, "scene", "turn_on", {"entity_id": "scene.movie_night"},
                                   {}, msg_id), "tiles": tiles}

    first = tap(1)
    assert first["result"]["success"] is True, first
    assert "scene.movie_night" in first["tiles"]
    assert "script.open_garage" not in first["tiles"]
    assert [c.domain for c in ha.service_calls] == ["scene"]

    # Somebody adds the front door to the scene in Home Assistant: the next
    # check (a reload, a registry change, or here a save) refuses it.
    unsafe = ["light.kitchen_main", "lock.front_door"]
    ha.runner.call(ha.set_state("scene.movie_night", "scening", {"entity_id": unsafe}))
    again = _approve(admin, "scene.movie_night")
    assert again.status_code == 200, again.text
    status = again.json()["scenes"]["scene.movie_night"]
    assert (status["ok"], status["why"], status["touches"]) == (False, "sensitive",
                                                                "lock.front_door")
    second = tap(2)
    assert second["result"]["success"] is False
    assert second["result"]["code"] == "not_permitted"
    assert "scene.movie_night" not in second["tiles"]
    assert len(ha.service_calls) == 1
