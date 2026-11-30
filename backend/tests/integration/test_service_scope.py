"""A device token is worth exactly the board it was handed — security-1.

Before this, a panel token (or the anonymous guest identity) could call any
Home Assistant service on any entity: the socket validated the *shape* of a
call and nothing about its *reach*. A kitchen token lifted off the wall was
therefore a key to every lock in the house. The scope is derived from the
published board at connect time (`control_scope`), plus the chrome's
speakers for the dock, and judged in `PanelConnection._permits`.

Live preflight, recorded 2026-09-15 against `/data/store/dashboards` in the
running container: the four wall boards carry exactly two `call-service`
actions, both on the bedroom's night face — `scene.turn_on` targeting
`scene.bedroom_nightlight` and `light.turn_off` targeting
`light.bedroom_lights` — and both entities are the buttons' own `entity_id`,
so both are in scope (`test_the_live_bedrooms_night_buttons_stay_in_scope`
encodes that shape). No live board carries `require_pin`. Every board with an
entity-group card lists its scenes under `scenes`, which is why that key had
to join `_ENTITY_KEYS` first.

Media verbs: the dock (`nowplaying.js`) and the media detail screen
(`detail/media.js`) send `media_player.join`/`unjoin` with `group_members`
*through HA*; the music page groups through Music Assistant's own socket
(`/api/music/play` → `players/cmd/group_many`) and never touches this path.
The chrome rule therefore has to let `join` carry another chrome speaker in
`group_members` — and must still refuse one that is not a speaker at all.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.core.settings import Settings
from tests.conftest import ADMIN_PASSWORD, ADMIN_USER, AdminClient, without_session
from tests.doubles.boards import window_pages
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha
from tests.doubles.recording_log import RecordingLog


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def board(dashboard_id: str = "kitchen", *, night_buttons: list | None = None) -> dict:
    """Two window pages, so the scope is provably the whole board and not the
    page the socket opened on; the room's scenes; a script tile."""
    record = {
        "id": dashboard_id,
        "name": "Kitchen",
        "profile_id": "pi-15in-1080p",
        "pages": window_pages(
            [
                {"kind": "light", "entity": "light.kitchen_main"},
                {"kind": "entity", "entity": "script.goodnight"},
            ],
            {"scenes": [{"entity": "scene.movie_night", "label": "Movie night"}]},
        ) + window_pages(
            [{"kind": "entity", "entity": "switch.kitchen_kettle"}], page_id="second"
        ),
    }
    if night_buttons is not None:
        record["ambient"] = {"night_buttons": night_buttons}
    return record


def window_config(record: dict) -> dict:
    """The window's own config on the board's first page."""
    return record["pages"][0]["widgets"][0]["config"]


@pytest.fixture
def ready(admin_client: AdminClient, ha: MockHA) -> tuple[AdminClient, str]:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    assert admin_client.put("/api/dashboards/kitchen", json=board()).status_code in (200, 201)
    assert admin_client.post("/api/dashboards/kitchen/publish").status_code == 200
    created = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"}
    )
    assert created.status_code == 201, created.text
    wait_for_registry(admin_client)
    return admin_client, created.json()["token"]


def wait_for_registry(client: AdminClient) -> None:
    """The chrome is scoped from the registry snapshot at connect time; a
    socket opened before the first sync would see no speakers at all."""
    for _ in range(100):
        if client.get("/api/ha/status").json().get("registry_synced"):
            return
        import time

        time.sleep(0.05)
    raise AssertionError("registry never synced")


def call_service(ws, **kwargs) -> dict:
    ws.send_json({"type": "call_service", "id": 1, **kwargs})
    for _ in range(10):
        message = ws.receive_json()
        if message.get("type") == "result":
            return message
    raise AssertionError("no result frame")


def open_socket(ws):
    ws.receive_json()  # hello
    ws.receive_json()  # states
    return ws


PANEL_WS = "/ws/panel?dashboard_id=kitchen&token={token}"


# --- the panel token -------------------------------------------------------


@pytest.mark.adversarial
def test_an_off_board_lock_is_refused_and_never_reaches_ha(ready, ha: MockHA) -> None:
    """The kitchen token lifted off the wall must not open the front door."""
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(
            ws, domain="lock", service="unlock", target={"entity_id": "lock.front_door"}
        )
    assert result["success"] is False
    assert result["code"] == "not_allowed"
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_the_refusal_is_logged_with_what_was_aimed_at(ready, monkeypatch) -> None:
    admin, token = ready
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.api.panel_ws.log", recorder)
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        call_service(ws, domain="lock", service="unlock", target={"entity_id": "lock.front_door"})
    assert recorder.events("service_call_not_allowed") == [
        {"caller": "panel:kitchen", "domain": "lock", "service": "unlock",
         "entities": ["lock.front_door"]}
    ]


@pytest.mark.adversarial
def test_shell_command_is_refused_for_the_panel_and_the_admin_alike(ready, ha: MockHA) -> None:
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(ws, domain="shell_command", service="wipe_disk")
    assert result["code"] == "not_allowed"

    with admin.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        open_socket(ws)
        result = call_service(ws, domain="shell_command", service="wipe_disk")
    assert result["code"] == "not_allowed"
    assert ha.service_calls == []


@pytest.mark.parametrize(
    ("domain", "service", "entity_id"),
    [
        ("light", "toggle", "light.kitchen_main"),
        ("homeassistant", "toggle", "light.kitchen_main"),
        # Reached only through the group card's `scenes` list — the key that
        # had to join `_ENTITY_KEYS` before scoping could ship.
        ("scene", "turn_on", "scene.movie_night"),
        # On the second page: the scope is the board, not the page.
        ("switch", "toggle", "switch.kitchen_kettle"),
    ],
)
def test_the_boards_own_controls_go_through(
    ready, ha: MockHA, domain: str, service: str, entity_id: str
) -> None:
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(ws, domain=domain, service=service, target={"entity_id": entity_id})
    assert result["success"] is True, result
    assert [call.service for call in ha.service_calls] == [service]


def test_a_board_script_may_be_run_by_name(ready, ha: MockHA) -> None:
    """`script.goodnight` as a *service* names no target; the script is the
    entity, and it is on the board."""
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        assert call_service(ws, domain="script", service="goodnight")["success"] is True
        refused = call_service(ws, domain="script", service="open_the_safe")
    assert refused["code"] == "not_allowed"
    assert [call.service for call in ha.service_calls] == ["goodnight"]


def test_the_live_bedrooms_night_buttons_stay_in_scope(admin_client, ha: MockHA) -> None:
    """The preflight in the module docstring, as a shape: the only two
    `call-service` actions on the wall today are night buttons whose target
    is the button's own entity. Both must keep working."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    record = board(night_buttons=[
        {"label": "Nightlight", "entity_id": "scene.movie_night",
         "action": {"action": "call-service", "service": "scene.turn_on",
                    "target": {"entity_id": "scene.movie_night"}}},
        {"label": "All off", "entity_id": "light.kitchen_main",
         "action": {"action": "call-service", "service": "light.turn_off",
                    "target": {"entity_id": "light.kitchen_main"}}},
    ])
    # A board with nothing but its night face: the buttons carry the scope.
    record["pages"] = window_pages()
    assert admin_client.put("/api/dashboards/kitchen", json=record).status_code in (200, 201)
    assert admin_client.post("/api/dashboards/kitchen/publish").status_code == 200
    token = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"}
    ).json()["token"]
    wait_for_registry(admin_client)

    with without_session(admin_client) as anon, anon.websocket_connect(
        PANEL_WS.format(token=token)
    ) as ws:
        open_socket(ws)
        scene = call_service(
            ws, domain="scene", service="turn_on", target={"entity_id": "scene.movie_night"}
        )
        light = call_service(
            ws, domain="light", service="turn_off", target={"entity_id": "light.kitchen_main"}
        )
    assert (scene["success"], light["success"]) == (True, True)


# --- the chrome: speakers the dock reaches without a tile -----------------


def test_a_chrome_speaker_takes_the_playback_verbs(ready, ha: MockHA) -> None:
    """`media_player.living_room` is on no tile; the dock still pauses it."""
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(
            ws, domain="media_player", service="media_pause",
            target={"entity_id": "media_player.living_room"},
        )
    assert result["success"] is True, result
    assert ha.service_calls[-1].service == "media_pause"


@pytest.mark.adversarial
def test_a_chrome_speaker_takes_nothing_but_the_playback_verbs(ready, ha: MockHA) -> None:
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(
            ws, domain="homeassistant", service="turn_off",
            target={"entity_id": "media_player.living_room"},
        )
    assert result["code"] == "not_allowed"
    assert ha.service_calls == []


def test_a_boards_own_speaker_is_chrome_even_off_the_registry(admin_client, ha: MockHA) -> None:
    """A `media_players` entry the registry does not list is still the dock's
    speaker: it is subscribed by name (test_panel_ws) and takes the playback
    verbs — and nothing else, exactly like a registry speaker. Without this a
    scoped player HA reports state for but never enrolled would dock and then
    refuse every tap on the bar."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    record = {**board(), "media_players": ["media_player.kitchen_sonos"]}
    assert all(e["entity_id"] != "media_player.kitchen_sonos" for e in ha.state.entity_registry)
    assert admin_client.put("/api/dashboards/kitchen", json=record).status_code in (200, 201)
    assert admin_client.post("/api/dashboards/kitchen/publish").status_code == 200
    token = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"}
    ).json()["token"]
    wait_for_registry(admin_client)

    with without_session(admin_client) as anon, anon.websocket_connect(
        PANEL_WS.format(token=token)
    ) as ws:
        open_socket(ws)
        pause = call_service(
            ws, domain="media_player", service="media_pause",
            target={"entity_id": "media_player.kitchen_sonos"},
        )
        power = call_service(
            ws, domain="homeassistant", service="turn_off",
            target={"entity_id": "media_player.kitchen_sonos"},
        )
    assert pause["success"] is True, pause
    assert power["code"] == "not_allowed"
    assert [call.service for call in ha.service_calls] == ["media_pause"]


def test_a_tvs_harmony_route_is_the_panels_own_control(admin_client, ha: MockHA) -> None:
    """The office TV is never powered directly: the media tile names the
    Harmony hub as `power_entity` and the ADB bridge as `app_entity`, and
    aims `remote.turn_on` at them (tier1.js). `remote` is no chrome domain,
    so those two keys have to be walked into the board's scope — without
    that the wall toasts "Not allowed on this panel" on its own Turn on,
    while a test on an admin session (unscoped) passes. This one connects
    as the panel."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    record = board()
    window_config(record)["tiles"].append(
        {
            "kind": "media",
            "entity": "media_player.office_tv_2",
            "power_entity": "remote.office_harmony_hub",
            "power_activity": "Watch PC 2",
            "app_entity": "remote.office_tv",
        }
    )
    assert admin_client.put("/api/dashboards/kitchen", json=record).status_code in (200, 201)
    assert admin_client.post("/api/dashboards/kitchen/publish?force=true").status_code == 200
    token = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"}
    ).json()["token"]
    wait_for_registry(admin_client)

    with without_session(admin_client) as anon, anon.websocket_connect(
        PANEL_WS.format(token=token)
    ) as ws:
        open_socket(ws)
        power = call_service(
            ws, domain="remote", service="turn_on",
            target={"entity_id": "remote.office_harmony_hub"},
            service_data={"activity": "Watch PC 2"},
        )
        app = call_service(
            ws, domain="remote", service="turn_on",
            target={"entity_id": "remote.office_tv"},
            service_data={"activity": "com.plexapp.android"},
        )
        stranger = call_service(
            ws, domain="remote", service="turn_on",
            target={"entity_id": "remote.living_room_hub_remote"},
        )
    assert power["success"] is True, power
    assert app["success"] is True, app
    assert stranger["code"] == "not_allowed"
    calls = [
        (c.service, c.target["entity_id"], c.service_data.get("activity")) for c in ha.service_calls
    ]
    assert calls == [
        ("turn_on", "remote.office_harmony_hub", "Watch PC 2"),
        ("turn_on", "remote.office_tv", "com.plexapp.android"),
    ]


@pytest.mark.adversarial
@pytest.mark.parametrize("service", ["play_media", "join"])
def test_group_members_outside_the_scope_are_refused(ready, ha: MockHA, service: str) -> None:
    """The rooms joining ride in `service_data`, not `target` — a scope that
    only read the target would wave through a stranger's speaker."""
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(
            ws, domain="media_player", service=service,
            target={"entity_id": "media_player.living_room"},
            service_data={"group_members": ["media_player.not_in_the_registry"]},
        )
    assert result["code"] == "not_allowed"
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_a_person_is_chrome_but_not_a_control(ready, ha: MockHA) -> None:
    """People are in the chrome so the resting screen can say who is home —
    that is a read, never a target."""
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(
            ws, domain="homeassistant", service="turn_on", target={"entity_id": "person.sam"}
        )
    assert result["code"] == "not_allowed"
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_a_call_naming_no_entity_is_refused(ready, ha: MockHA) -> None:
    """An area target names every entity in the room, most of them off-board."""
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(
            ws, domain="light", service="turn_off", target={"area_id": "kitchen"}
        )
    assert result["code"] == "not_allowed"
    assert ha.service_calls == []


@pytest.mark.adversarial
def test_the_service_must_belong_to_the_targets_domain(ready, ha: MockHA) -> None:
    """`lock.unlock` aimed at a light on the board is not a light control."""
    admin, token = ready
    with without_session(admin) as anon, anon.websocket_connect(PANEL_WS.format(token=token)) as ws:
        open_socket(ws)
        result = call_service(
            ws, domain="lock", service="unlock", target={"entity_id": "light.kitchen_main"}
        )
    assert result["code"] == "not_allowed"
    assert ha.service_calls == []


# --- the admin session keeps the wide path ---------------------------------


def test_a_signed_in_session_is_not_scoped_to_the_board(ready, ha: MockHA) -> None:
    """An admin checking a board in a browser must be able to drive the house
    from it; the scope is about device tokens and the guest door."""
    admin, _token = ready
    with admin.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        open_socket(ws)
        result = call_service(
            ws, domain="lock", service="unlock", target={"entity_id": "lock.front_door"}
        )
    assert result["success"] is True
    assert ha.service_calls[-1].service == "unlock"


# --- the guest identity ----------------------------------------------------


def test_the_guest_board_is_scoped_exactly_like_a_panel(tmp_path, ha: MockHA) -> None:
    app = create_app(Settings(data_dir=tmp_path, trusted_local_cidrs="127.0.0.1/32"))
    with TestClient(app, client=("127.0.0.1", 40000)) as client:
        response = client.post(
            "/api/setup/admin",
            json={"username": ADMIN_USER, "display_name": "Admin", "password": ADMIN_PASSWORD},
        )
        admin = AdminClient(client, response.json()["csrf_token"])
        admin.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
        assert admin.put("/api/dashboards/guest", json=board("guest")).status_code in (200, 201)
        assert admin.post("/api/dashboards/guest/publish").status_code == 200
        assert admin.put("/api/access", json={"guest_dashboard_id": "guest"}).status_code == 200
        wait_for_registry(admin)
        client.cookies.clear()

        with client.websocket_connect("/ws/panel?dashboard_id=guest") as ws:
            open_socket(ws)
            off_board = call_service(
                ws, domain="lock", service="unlock", target={"entity_id": "lock.front_door"}
            )
            denied = call_service(ws, domain="shell_command", service="x")
            on_board = call_service(
                ws, domain="light", service="toggle", target={"entity_id": "light.kitchen_main"}
            )
    assert off_board["code"] == "not_allowed"
    assert denied["code"] == "not_allowed"
    assert on_board["success"] is True
    assert [call.service for call in ha.service_calls] == ["toggle"]


def test_play_here_reaches_music_assistant_for_a_boards_own_speaker(
    admin_client, ha: MockHA
) -> None:
    """The window's Play here is `music_assistant.transfer_queue` aimed at the
    room's speaker. Refused as cross-domain, it could never work from a panel
    (found pressing it on the kitchen wall). Allowed for a speaker the board
    names; still refused aimed at anything else, or for any other MA verb."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    record = board()
    window_config(record)["speakers"] = {
        "entities": ["media_player.kitchen_ma", "media_player.office_ma"],
    }
    assert admin_client.put("/api/dashboards/kitchen", json=record).status_code in (200, 201)
    assert admin_client.post("/api/dashboards/kitchen/publish?force=true").status_code == 200
    token = admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen"}
    ).json()["token"]
    wait_for_registry(admin_client)
    with without_session(admin_client) as anon, anon.websocket_connect(
        PANEL_WS.format(token=token)
    ) as ws:
        open_socket(ws)
        here = call_service(
            ws, domain="music_assistant", service="transfer_queue",
            target={"entity_id": "media_player.kitchen_ma"},
            service_data={"source_player": "media_player.office_ma", "auto_play": True},
        )
        at_light = call_service(
            ws, domain="music_assistant", service="transfer_queue",
            target={"entity_id": "light.kitchen_main"},
        )
        other = call_service(
            ws, domain="music_assistant", service="get_library",
            target={"entity_id": "media_player.kitchen_ma"},
        )
    assert here["success"] is True, here
    assert at_light["code"] == "not_allowed"
    assert other["code"] == "not_allowed"
    calls = [(c.domain, c.service) for c in ha.service_calls]
    assert calls == [("music_assistant", "transfer_queue")]
