"""Presence-resolved serving, end to end (#75).

Four claims, each against the real app:

- `/panel` resolves a wall's assignment through the board's presence rules —
  and with no rules serves byte-for-byte what it served before the feature.
- A signed-in viewer's phone gets *their* board, resolved with their identity.
- An anonymous phone on the trusted LAN gets the guest board; anonymous
  remote gets the refusal everything anonymous always got.
- A live person change reaches a connected panel as the same `reassign`
  directive a manual reassignment sends (mock HA state change → directive).
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.core.settings import Settings
from homeframe.rules.presence import RERESOLVE_DEBOUNCE_SECONDS, viewer_key
from tests.conftest import ADMIN_PASSWORD, ADMIN_USER, AdminClient, without_session
from tests.doubles.boards import window_board
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

ALEX = "person.alex"
SAM = "person.sam"

VIEWER_PASSWORD = "a-viewer-password-that-is-long"


def board(dashboard_id: str, rules: list[dict] | None = None) -> dict:
    return window_board(dashboard_id, presence_rules=rules or [])


def publish(admin: AdminClient, *boards: dict) -> None:
    for one in boards:
        response = admin.put(f"/api/dashboards/{one['id']}", json=one)
        assert response.status_code == 200, response.text
        response = admin.post(f"/api/dashboards/{one['id']}/publish")
        assert response.status_code == 200, response.text


HOUSEHOLD = (ALEX, SAM)


def set_person(app, entity_id: str, state: str) -> None:
    """Presence as the resolver reads it, without a live HA connection.

    The state store's dict is the same one a real subscription fills, and the
    stand-in registry answers "who is the household?" the way a synced one
    would. The WS re-resolution test below drives both through a real mock-HA
    connection instead, so this shortcut is itself covered.
    """
    ctx = app.state.ctx
    ctx.states._states[entity_id] = {  # noqa: SLF001
        "entity_id": entity_id,
        "state": state,
    }
    ctx.presence._registry = SimpleNamespace(  # noqa: SLF001
        snapshot=SimpleNamespace(
            entities={
                person: SimpleNamespace(domain="person", disabled=False)
                for person in HOUSEHOLD
            }
        )
    )


@pytest.fixture
def family(admin_client: AdminClient):
    """Two boards: `family` with an away rule, plus a rule-free `kitchen`."""
    publish(
        admin_client,
        board("family-away"),
        board("family", [{"when": {"household": "nobody_home"}, "dashboard_id": "family-away"}]),
        board("kitchen"),
    )
    created = admin_client.post(
        "/api/panels", json={"id": "wall", "name": "Wall", "dashboard_id": "family"}
    )
    assert created.status_code == 201, created.text
    return admin_client, created.json()["token"]


# --- /panel for a wall panel -------------------------------------------------


def test_panel_serves_the_variant_when_the_house_is_empty(family, app) -> None:
    client, token = family
    set_person(app, ALEX, "not_home")
    set_person(app, SAM, "not_home")

    response = client.raw.get(
        "/panel", headers={"X-Panel-Token": token}, follow_redirects=False
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/dashboards/family-away"


def test_panel_serves_the_entry_board_when_someone_is_home(family, app) -> None:
    client, token = family
    set_person(app, ALEX, "home")
    set_person(app, SAM, "not_home")

    response = client.raw.get(
        "/panel", headers={"X-Panel-Token": token}, follow_redirects=False
    )

    assert response.headers["location"] == "/dashboards/family"


def test_unknown_presence_serves_the_entry_board(family) -> None:
    """Cold boot, HA not connected, no person state at all: the entry board,
    exactly as if the rules were not there — never a guess that nobody is in."""
    client, token = family

    response = client.raw.get(
        "/panel", headers={"X-Panel-Token": token}, follow_redirects=False
    )

    assert response.headers["location"] == "/dashboards/family"


def test_a_board_without_rules_serves_exactly_as_before(family, app) -> None:
    """The backward-compatibility clause, asserted on the wire: status,
    target and cache policy identical to the pre-#75 redirect."""
    client, _token = family
    set_person(app, ALEX, "not_home")
    client.patch("/api/panels/wall", json={"dashboard_id": "kitchen"})

    response = client.raw.get(
        "/panel",
        headers={"X-Panel-Token": _token},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/dashboards/kitchen"
    assert "no-store" in response.headers.get("cache-control", "")


def test_manual_reassignment_pushes_the_resolved_board(family, app) -> None:
    """The admin assigns the *entry* board; a connected wall must land on the
    variant the household currently selects, not wait for the next flap."""
    client, _token = family
    set_person(app, ALEX, "not_home")
    set_person(app, SAM, "not_home")

    received: list[dict] = []
    unsubscribe = app.state.ctx.directives.subscribe("wall", received.append)
    try:
        client.patch("/api/panels/wall", json={"dashboard_id": "family"})
    finally:
        unsubscribe()

    assert {"type": "reassign", "dashboard_id": "family-away"} in received


def test_heartbeat_and_agent_replies_agree_with_panel(family, app) -> None:
    """Every place a device can learn its board must give one answer, or the
    most frequent poller wins races with the wrong one."""
    client, token = family
    set_person(app, ALEX, "not_home")
    set_person(app, SAM, "not_home")
    headers = {"X-Panel-Token": token}

    heartbeat = client.raw.post("/api/panels/wall/heartbeat", json={}, headers=headers)
    config = client.raw.get("/api/agent/config", headers=headers)
    report = client.raw.post("/api/agent/report", json={}, headers=headers)

    assert heartbeat.json()["dashboard_id"] == "family-away"
    assert config.json()["panel"]["dashboard_id"] == "family-away"
    assert config.json()["dashboard_path"] == "/dashboards/family-away"
    assert report.json()["dashboard_id"] == "family-away"


# --- who is asking: viewer accounts ------------------------------------------


@pytest.fixture
def viewer(admin_client: AdminClient):
    publish(
        admin_client,
        board("alex-home"),
        board(
            "alex-mobile",
            [{"when": {"viewer_home": True}, "dashboard_id": "alex-home"}],
        ),
    )
    response = admin_client.post(
        "/api/users",
        json={
            "id": "alex",
            "name": "Alex",
            "password": VIEWER_PASSWORD,
            "person_entity_id": ALEX,
            "dashboard_id": "alex-mobile",
        },
    )
    assert response.status_code == 201, response.text
    return admin_client


def sign_in(raw: TestClient, username: str, password: str) -> None:
    response = raw.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text


def test_a_signed_in_viewer_gets_their_board_resolved_as_them(viewer, app) -> None:
    set_person(app, ALEX, "home")

    with without_session(viewer) as raw:
        sign_in(raw, "alex", VIEWER_PASSWORD)
        response = raw.get("/panel", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/dashboards/alex-home"


def test_the_same_viewer_away_gets_the_entry_board(viewer, app) -> None:
    set_person(app, ALEX, "not_home")

    with without_session(viewer) as raw:
        sign_in(raw, "alex", VIEWER_PASSWORD)
        response = raw.get("/panel", follow_redirects=False)

    assert response.headers["location"] == "/dashboards/alex-mobile"


def test_a_viewer_session_can_open_the_runtime_shell(viewer) -> None:
    """FR-SEC-2's session identity now includes viewers; the shell must load
    for the phone that was just redirected to it."""
    with without_session(viewer) as raw:
        sign_in(raw, "alex", VIEWER_PASSWORD)
        response = raw.get("/dashboards/alex-mobile", follow_redirects=False)

    # 200 with the runtime built, 503 without — never a 401: the identity was
    # accepted either way.
    assert response.status_code in (200, 503)


def test_a_viewer_with_no_entry_board_is_refused_as_before(viewer) -> None:
    response = viewer.post(
        "/api/users",
        json={"id": "guest-kid", "name": "Kid", "password": VIEWER_PASSWORD},
    )
    assert response.status_code == 201, response.text

    with without_session(viewer) as raw:
        sign_in(raw, "guest-kid", VIEWER_PASSWORD)
        assert raw.get("/panel", follow_redirects=False).status_code == 401


@pytest.mark.adversarial
def test_a_viewer_session_is_not_an_admin_session(viewer) -> None:
    with without_session(viewer) as raw:
        login = raw.post(
            "/api/auth/login",
            json={"username": "alex", "password": VIEWER_PASSWORD},
        )
        csrf = login.json()["csrf_token"]
        assert raw.get("/api/dashboards").status_code == 403
        assert (
            raw.post(
                "/api/users",
                json={"id": "x", "name": "X", "password": VIEWER_PASSWORD},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )


@pytest.mark.adversarial
def test_viewer_management_is_admin_only_and_bounded(admin_client: AdminClient) -> None:
    publish(admin_client, board("some-board"))

    # A viewer pointed at an unpublished board would greet a phone with a
    # closed socket — refused at the boundary, like panel reassignment.
    refused = admin_client.post(
        "/api/users",
        json={
            "id": "sam",
            "name": "Sam",
            "password": VIEWER_PASSWORD,
            "dashboard_id": "never-published",
        },
    )
    assert refused.status_code == 422

    created = admin_client.post(
        "/api/users",
        json={"id": "sam", "name": "Sam", "password": VIEWER_PASSWORD},
    )
    assert created.status_code == 201
    assert created.json()["user"]["role"] == "viewer"
    # Issued by the admin, so its owner is asked to change it first.
    assert created.json()["user"]["must_change_password"] is True

    duplicate = admin_client.post(
        "/api/users",
        json={"id": "sam", "name": "Again", "password": VIEWER_PASSWORD},
    )
    assert duplicate.status_code == 409

    patched = admin_client.patch(
        "/api/users/sam",
        json={"person_entity_id": SAM, "dashboard_id": "some-board"},
    )
    assert patched.status_code == 200
    assert patched.json()["user"]["person_entity_id"] == SAM

    # The admin account cannot be deleted from a browser.
    assert admin_client.delete(f"/api/users/{ADMIN_USER}").status_code == 403
    assert admin_client.delete("/api/users/sam").status_code == 200


# --- the anonymous IP fallback ----------------------------------------------


LAN_SETTINGS = {"trusted_local_cidrs": "192.0.2.0/24"}


def make_admin(client: TestClient) -> AdminClient:
    response = client.post(
        "/api/setup/admin",
        json={"username": ADMIN_USER, "display_name": "Admin", "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 201, response.text
    return AdminClient(client, response.json()["csrf_token"])


def guest_configured(admin: AdminClient) -> None:
    publish(
        admin,
        board("guest-board"),
        board("guest-secret"),
    )
    response = admin.put("/api/access", json={"guest_dashboard_id": "guest-board"})
    assert response.status_code == 200, response.text


def test_an_anonymous_local_phone_gets_the_guest_board(tmp_path) -> None:
    app = create_app(Settings(data_dir=tmp_path, **LAN_SETTINGS))
    with TestClient(app, client=("192.0.2.77", 40000)) as client:
        guest_configured(make_admin(client))
        client.cookies.clear()

        response = client.get("/panel", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/dashboards/guest-board"

        # And the shell behind the redirect opens for it too.
        shell = client.get("/dashboards/guest-board", follow_redirects=False)
        assert shell.status_code in (200, 503)
        assert shell.status_code != 401


@pytest.mark.adversarial
def test_an_anonymous_remote_phone_is_refused(tmp_path) -> None:
    app = create_app(Settings(data_dir=tmp_path, **LAN_SETTINGS))
    with TestClient(app, client=("203.0.113.9", 40000)) as client:
        guest_configured(make_admin(client))
        client.cookies.clear()

        assert client.get("/panel", follow_redirects=False).status_code == 401
        assert client.get("/dashboards/guest-board").status_code == 401


@pytest.mark.adversarial
def test_the_guest_door_opens_only_the_guest_reach_set(tmp_path) -> None:
    """A guest board is a bounded concession, not LAN-wide anonymous access."""
    app = create_app(Settings(data_dir=tmp_path, **LAN_SETTINGS))
    with TestClient(app, client=("192.0.2.77", 40000)) as client:
        guest_configured(make_admin(client))
        client.cookies.clear()

        assert client.get("/dashboards/guest-secret").status_code == 401


@pytest.mark.adversarial
def test_no_trusted_cidr_means_no_anonymous_service_at_all(tmp_path) -> None:
    """Unconfigured (the default): today's behaviour, exactly."""
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, client=("192.0.2.77", 40000)) as client:
        guest_configured(make_admin(client))
        client.cookies.clear()

        assert client.get("/panel", follow_redirects=False).status_code == 401


def test_guest_board_must_be_published_to_be_configured(tmp_path) -> None:
    app = create_app(Settings(data_dir=tmp_path, **LAN_SETTINGS))
    with TestClient(app, client=("192.0.2.77", 40000)) as client:
        admin = make_admin(client)
        response = admin.put("/api/access", json={"guest_dashboard_id": "nope"})
        assert response.status_code == 422


# --- live re-resolution (mock HA state change → directive) -------------------


def flip_person(ha: MockHA, entity_id: str, state: str) -> None:
    """Drive a presence change on the mock's own loop from the test thread."""
    loop = ha._server.get_loop() if ha._server else None  # noqa: SLF001
    assert loop is not None, "mock HA is not running"
    asyncio.run_coroutine_threadsafe(ha.set_state(entity_id, state), loop).result(
        timeout=5
    )


def wait_for_reassign(ws, timeout: float = 5.0) -> dict:
    """Scan interleaved frames until the reassign directive arrives."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        message = ws.receive_json()
        if message.get("type") == "reassign":
            return message
    raise AssertionError("no reassign directive arrived")


def wait_for_reroute(ws, timeout: float = 5.0) -> dict:
    """Scan interleaved frames until the presence_reroute directive arrives.

    A `reassign` on the way is a hard failure, not a frame to scan past: the
    resolver once pushed viewers too, and this scan skipping its directive is
    what kept the double-navigation bug green. A viewer socket must never see
    one — `presence_reroute` is the whole viewer contract.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        message = ws.receive_json()
        assert message.get("type") != "reassign", (
            f"viewer socket received a reassign: {message}"
        )
        if message.get("type") == "presence_reroute":
            return message
    raise AssertionError("no presence_reroute directive arrived")


def test_a_person_change_moves_a_connected_panel(admin_client: AdminClient, app) -> None:
    """FR-R-1's shape for #75: presence flips, and the connected wall gets the
    same directive a manual reassignment sends, within the second."""
    with threaded_mock_ha() as runner:
        ha = runner.mock
        response = admin_client.post(
            "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
        )
        assert response.status_code == 200, response.text

        # The mock house starts with sam home and alex away.
        publish(
            admin_client,
            board("family-away"),
            board(
                "family",
                [{"when": {"household": "nobody_home"}, "dashboard_id": "family-away"}],
            ),
        )
        created = admin_client.post(
            "/api/panels", json={"id": "wall", "name": "Wall", "dashboard_id": "family"}
        )
        token = created.json()["token"]

        with admin_client.raw.websocket_connect(
            "/ws/panel?dashboard_id=family", headers={"X-Panel-Token": token}
        ) as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            ws.receive_json()  # states

            flip_person(ha, SAM, "not_home")

            directive = wait_for_reassign(ws)
            assert directive == {"type": "reassign", "dashboard_id": "family-away"}


def test_a_person_change_reroutes_a_connected_viewers_phone(
    admin_client: AdminClient, app
) -> None:
    """The live presence switch, end to end: a signed-in phone holding its
    socket open is told to re-resolve when its person entity crosses the
    geofence — /panel only ever answered at open time."""
    with threaded_mock_ha() as runner:
        ha = runner.mock
        response = admin_client.post(
            "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
        )
        assert response.status_code == 200, response.text

        publish(
            admin_client,
            board("alex-home"),
            board(
                "alex-mobile",
                [{"when": {"viewer_home": True}, "dashboard_id": "alex-home"}],
            ),
        )
        created = admin_client.post(
            "/api/users",
            json={
                "id": "alex",
                "name": "Alex",
                "password": VIEWER_PASSWORD,
                "person_entity_id": ALEX,
                "dashboard_id": "alex-mobile",
            },
        )
        assert created.status_code == 201, created.text

        with without_session(admin_client) as raw:
            sign_in(raw, "alex", VIEWER_PASSWORD)
            # The mock house starts with alex away, so the entry board is
            # the right answer at connect time.
            with raw.websocket_connect(
                "/ws/panel?dashboard_id=alex-mobile"
            ) as ws:
                hello = ws.receive_json()
                assert hello["type"] == "hello"
                ws.receive_json()  # states
                # The socket's own declaration is what the watcher trusts.
                assert app.state.ctx.directives.showing(viewer_key("alex")) == {
                    "alex-mobile"
                }
                # Tap the bus at the point of socket delivery: the resolver
                # and the watcher ride the same state stream, and the resolver
                # once answered this same flip with an uncooled `reassign`.
                # The socket scan alone cannot see one that lands *after* the
                # reroute; the tap sees every directive whatever the order.
                tapped: list[dict] = []
                untap = app.state.ctx.directives.subscribe(
                    viewer_key("alex"), tapped.append, kind="test-tap"
                )
                try:
                    flip_person(ha, ALEX, "home")

                    directive = wait_for_reroute(ws)
                    assert directive == {
                        "type": "presence_reroute",
                        "dashboard_id": "alex-home",
                    }
                    # Past both debounces: anything the flip was ever going to
                    # send has been sent. Exactly one directive — the reroute.
                    time.sleep(RERESOLVE_DEBOUNCE_SECONDS + 0.3)
                    assert tapped == [directive]
                finally:
                    untap()


def test_presence_flapping_does_not_reload_an_unmoved_panel(
    admin_client: AdminClient, app
) -> None:
    """Away→different-away must not navigate a wall that is already right."""
    with threaded_mock_ha() as runner:
        ha = runner.mock
        response = admin_client.post(
            "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
        )
        assert response.status_code == 200, response.text

        publish(
            admin_client,
            board("family-away"),
            board(
                "family",
                [{"when": {"household": "nobody_home"}, "dashboard_id": "family-away"}],
            ),
        )
        created = admin_client.post(
            "/api/panels", json={"id": "wall", "name": "Wall", "dashboard_id": "family"}
        )
        token = created.json()["token"]

        received: list[dict] = []
        unsubscribe = app.state.ctx.directives.subscribe("wall", received.append)
        try:
            with admin_client.raw.websocket_connect(
                "/ws/panel?dashboard_id=family", headers={"X-Panel-Token": token}
            ) as ws:
                ws.receive_json()  # hello
                ws.receive_json()  # states

                # alex is already away; moving him between away zones keeps
                # somebody (sam) home — resolution cannot move.
                flip_person(ha, ALEX, "work")
                time.sleep(0.8)  # past the debounce
        finally:
            unsubscribe()

        assert [d for d in received if d.get("type") == "reassign"] == []


# --- a person's own away board (User.away_dashboard_id) -------------------------


@pytest.fixture
def away_viewer(admin_client: AdminClient):
    publish(admin_client, board("alex-phone"), board("alex-away"))
    response = admin_client.post(
        "/api/users",
        json={
            "id": "alex",
            "name": "Alex",
            "password": VIEWER_PASSWORD,
            "person_entity_id": ALEX,
            "dashboard_id": "alex-phone",
            "away_dashboard_id": "alex-away",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["user"]["away_dashboard_id"] == "alex-away"
    return admin_client


@pytest.mark.parametrize(
    ("state", "expected"),
    [("home", "alex-phone"), ("not_home", "alex-away"), ("unavailable", "alex-phone")],
)
def test_panel_serves_the_person_away_board_while_they_are_away(
    away_viewer, app, state, expected
) -> None:
    set_person(app, ALEX, state)

    with without_session(away_viewer) as raw:
        sign_in(raw, "alex", VIEWER_PASSWORD)
        response = raw.get("/panel", follow_redirects=False)

    assert response.headers["location"] == f"/dashboards/{expected}"


def test_the_admin_sees_each_person_home_and_away_board(away_viewer, app) -> None:
    set_person(app, ALEX, "not_home")

    people = away_viewer.get("/api/boards/who-sees-what").json()["people"]
    alex = next(person for person in people if person["id"] == "alex")

    assert alex["board_id"] == "alex-away"
    assert alex["source"] == "person_away"
    assert (alex["home_board_id"], alex["away_board_id"]) == ("alex-phone", "alex-away")


def test_an_away_board_must_be_published_and_can_be_cleared(away_viewer) -> None:
    away_viewer.put("/api/dashboards/draft-only", json=board("draft-only"))

    refused = away_viewer.patch("/api/users/alex", json={"away_dashboard_id": "draft-only"})
    assert refused.status_code == 422

    cleared = away_viewer.patch("/api/users/alex", json={"away_dashboard_id": None})
    assert cleared.status_code == 200
    assert cleared.json()["user"]["away_dashboard_id"] is None
    assert cleared.json()["user"]["dashboard_id"] == "alex-phone"
