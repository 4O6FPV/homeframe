"""The guided setup's progress record, its Rooms step, and the HA test's
plain-language failure kinds.

The rules under test: progress resumes from the server (not the browser),
"start over" clears progress and nothing else, and every way an HA test can
fail says which way it failed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth.csrf import CSRF_HEADER_NAME
from homeframe.core.settings import Settings
from homeframe.ha.client import check_connection
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, build_default_state, threaded_mock_ha

USERNAME = "alex"
PASSWORD = "a-sufficiently-long-password"


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def client(data_dir: Path) -> TestClient:
    with TestClient(create_app(Settings(data_dir=data_dir))) as test_client:
        yield test_client


def admin(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/setup/admin",
        json={"username": USERNAME, "display_name": "Alex", "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    return {CSRF_HEADER_NAME: response.json()["csrf_token"]}


def connect_ha(client: TestClient, ha: MockHA, headers: dict[str, str]) -> None:
    saved = client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}, headers=headers
    )
    assert saved.status_code == 200, saved.text


# --- progress ---------------------------------------------------------------


def test_progress_starts_empty(client: TestClient) -> None:
    admin(client)
    body = client.get("/api/setup/progress").json()
    assert body["current_step"] == "welcome"
    assert body["steps"] == {}
    assert body["started_at"] is None and body["finished_at"] is None
    assert body["step_ids"][0] == "welcome" and body["step_ids"][-1] == "done"


def test_progress_needs_an_admin(client: TestClient) -> None:
    # Before anybody exists, and signed out after: never readable anonymously.
    assert client.get("/api/setup/progress").status_code == 401
    admin(client)
    client.cookies.clear()
    assert client.get("/api/setup/progress").status_code == 401
    assert client.put("/api/setup/progress", json={"current_step": "ha"}).status_code in (401, 403)


def test_progress_marks_steps_and_stamps_them(client: TestClient) -> None:
    headers = admin(client)
    body = client.put(
        "/api/setup/progress",
        json={"current_step": "rooms", "steps": {"welcome": "done", "ha": "done"}},
        headers=headers,
    ).json()
    assert body["current_step"] == "rooms"
    assert body["steps"]["ha"]["state"] == "done"
    assert body["steps"]["ha"]["at"]
    assert body["started_at"] and body["updated_at"]

    # A merge: marking another step leaves the earlier marks alone.
    body = client.put(
        "/api/setup/progress", json={"steps": {"rooms": "skipped"}}, headers=headers
    ).json()
    assert set(body["steps"]) == {"welcome", "ha", "rooms"}
    assert body["steps"]["rooms"]["state"] == "skipped"
    assert body["current_step"] == "rooms"

    # Null clears one mark; a revisited step can be redone.
    body = client.put(
        "/api/setup/progress", json={"steps": {"rooms": None}}, headers=headers
    ).json()
    assert "rooms" not in body["steps"]


def test_remarking_the_same_state_keeps_its_first_time(client: TestClient) -> None:
    headers = admin(client)
    first = client.put(
        "/api/setup/progress", json={"steps": {"ha": "done"}}, headers=headers
    ).json()["steps"]["ha"]["at"]
    again = client.put(
        "/api/setup/progress", json={"steps": {"ha": "done"}}, headers=headers
    ).json()["steps"]["ha"]["at"]
    assert again == first


def test_progress_resumes_from_the_server(data_dir: Path) -> None:
    """Another browser, or the same one after a crash: the server remembers."""
    with TestClient(create_app(Settings(data_dir=data_dir))) as one:
        headers = admin(one)
        one.put(
            "/api/setup/progress",
            json={"current_step": "immich", "steps": {"frigate": "skipped"}},
            headers=headers,
        )
    with TestClient(create_app(Settings(data_dir=data_dir))) as two:
        login = two.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert login.status_code == 200, login.text
        body = two.get("/api/setup/progress").json()
        assert body["current_step"] == "immich"
        assert body["steps"]["frigate"]["state"] == "skipped"


def test_unknown_steps_are_refused(client: TestClient) -> None:
    headers = admin(client)
    bad_current = client.put(
        "/api/setup/progress", json={"current_step": "nonsense"}, headers=headers
    )
    assert bad_current.status_code == 422
    bad_mark = client.put(
        "/api/setup/progress", json={"steps": {"nonsense": "done"}}, headers=headers
    )
    assert bad_mark.status_code == 422
    bad_state = client.put(
        "/api/setup/progress", json={"steps": {"ha": "maybe"}}, headers=headers
    )
    assert bad_state.status_code == 422
    assert client.get("/api/setup/progress").json()["steps"] == {}


def test_finishing_stamps_once_and_reopening_clears(client: TestClient) -> None:
    headers = admin(client)
    done = client.put("/api/setup/progress", json={"finished": True}, headers=headers).json()
    assert done["finished_at"]
    again = client.put("/api/setup/progress", json={"finished": True}, headers=headers).json()
    assert again["finished_at"] == done["finished_at"]
    reopened = client.put("/api/setup/progress", json={"finished": False}, headers=headers).json()
    assert reopened["finished_at"] is None


def test_start_over_keeps_every_connection(client: TestClient, ha: MockHA) -> None:
    headers = admin(client)
    connect_ha(client, ha, headers)
    client.put(
        "/api/setup/progress",
        json={"current_step": "pictures", "steps": {"ha": "done", "mqtt": "skipped"},
              "finished": True},
        headers=headers,
    )

    reset = client.delete("/api/setup/progress", headers=headers)
    assert reset.status_code == 200
    body = reset.json()
    assert body["current_step"] == "welcome"
    assert body["steps"] == {}
    assert body["finished_at"] is None

    # The saved connection is exactly where it was.
    assert client.get("/api/setup/ha").json()["configured"] is True
    assert client.get("/api/ha/status").json()["connected"] is True
    assert client.get("/api/setup/status").json()["ha_configured"] is True


# --- the Rooms step ---------------------------------------------------------


def test_rooms_step_lists_areas_and_leaves_unticked_out(client: TestClient, ha: MockHA) -> None:
    headers = admin(client)
    connect_ha(client, ha, headers)
    areas = client.get("/api/setup/rooms").json()["areas"]
    assert {area["id"] for area in areas} == {"kitchen", "bedroom", "garage"}
    # Rooms follow areas, so all three are already rooms on connect.
    assert all(area["is_room"] for area in areas)

    body = client.put(
        "/api/setup/rooms", json={"areas": ["kitchen", "bedroom"]}, headers=headers
    ).json()
    assert body["removed"] == ["garage"]
    assert {room["id"] for room in client.get("/api/rooms").json()["rooms"]} == {
        "kitchen", "bedroom",
    }
    garage = next(area for area in body["areas"] if area["id"] == "garage")
    assert garage == {"id": "garage", "name": garage["name"], "is_room": False, "skipped": True}

    # The next sync (an HA reconnect) must not bring it back.
    from homeframe.core.rooms import sync_rooms_from_areas

    ctx = client.app.state.ctx
    sync_rooms_from_areas(ctx.panels, ctx.registry, skip=ctx.setup_progress.skipped_areas())
    assert "garage" not in {room.id for room in ctx.panels.list_rooms()}

    # Ticking it again brings it back.
    again = client.put(
        "/api/setup/rooms", json={"areas": ["kitchen", "bedroom", "garage"]}, headers=headers
    ).json()
    assert again["added"] == ["garage"]
    assert all(area["is_room"] and not area["skipped"] for area in again["areas"])


def test_start_over_keeps_the_rooms_choice(client: TestClient, ha: MockHA) -> None:
    headers = admin(client)
    connect_ha(client, ha, headers)
    client.put("/api/setup/rooms", json={"areas": ["kitchen"]}, headers=headers)
    client.delete("/api/setup/progress", headers=headers)
    skipped = {area["id"] for area in client.get("/api/setup/rooms").json()["areas"]
               if area["skipped"]}
    assert skipped == {"bedroom", "garage"}


# --- the HA test: what was found, and which way it failed -------------------


def test_ha_test_summary_counts_areas_and_people(client: TestClient, ha: MockHA) -> None:
    headers = admin(client)
    body = client.post(
        "/api/setup/ha/test",
        json={"base_url": ha.http_url, "token": VALID_TOKEN, "summary": True},
        headers=headers,
    ).json()
    people = sum(1 for entity_id in build_default_state().states if entity_id.startswith("person."))
    assert body == {"ok": True, "ha_version": "2025.7.0", "areas": 3, "people": people}
    assert VALID_TOKEN not in str(body)


async def test_failure_reason_bad_token(ha: MockHA) -> None:
    result = await check_connection(ha.http_url, "nope")
    assert result["ok"] is False and result["reason"] == "auth"


async def test_failure_reason_unreachable() -> None:
    result = await check_connection("http://127.0.0.1:1", VALID_TOKEN, timeout=1)
    assert result["ok"] is False and result["reason"] in ("unreachable", "timeout")


@pytest.mark.parametrize("bad_url", ["", "file:///etc/passwd", "not a url at all"])
async def test_failure_reason_invalid_url(bad_url: str) -> None:
    result = await check_connection(bad_url, VALID_TOKEN, timeout=1)
    assert result["ok"] is False and result["reason"] == "invalid_url"


async def test_failure_reason_ssl(ha: MockHA) -> None:
    """https:// at a plain-HTTP server is the everyday SSL mistake."""
    result = await check_connection(
        ha.http_url.replace("http://", "https://"), VALID_TOKEN, timeout=2
    )
    assert result["ok"] is False and result["reason"] == "ssl", result


# --- as a Home Assistant add-on --------------------------------------------


@pytest.fixture
def addon_client(data_dir: Path, monkeypatch) -> TestClient:
    # Started as an add-on: the server adopts the Supervisor's connection itself.
    monkeypatch.setenv("SUPERVISOR_TOKEN", "from-supervisor")
    with TestClient(create_app(Settings(data_dir=data_dir))) as test_client:
        yield test_client


def test_the_addon_connection_says_how_it_is_connected(addon_client: TestClient) -> None:
    admin(addon_client)
    body = addon_client.get("/api/setup/ha").json()
    assert body["via"] == "addon"
    assert body["configured"] is True and body["base_url"] == "http://supervisor"
    assert "from-supervisor" not in str(body), "the Supervisor's token never goes out"


def test_the_addon_connection_cannot_be_replaced_or_forgotten(
    addon_client: TestClient, ha: MockHA
) -> None:
    headers = admin(addon_client)
    saved = addon_client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}, headers=headers
    )
    assert saved.status_code == 409
    assert "add-on" in saved.json()["detail"]
    forgot = addon_client.delete("/api/setup/ha", headers=headers)
    assert forgot.status_code == 409
    assert addon_client.get("/api/setup/ha").json()["via"] == "addon"


def test_the_addon_counts_the_home_assistant_step_as_done(addon_client: TestClient) -> None:
    headers = admin(addon_client)
    body = addon_client.get("/api/setup/progress").json()
    assert body["steps"]["ha"]["state"] == "done"
    # Starting over clears the marks, not the add-on's connection.
    body = addon_client.delete("/api/setup/progress", headers=headers).json()
    assert body["steps"]["ha"]["state"] == "done"


def test_a_saved_token_connection_is_via_token(client: TestClient, ha: MockHA) -> None:
    headers = admin(client)
    assert client.get("/api/setup/ha").json()["via"] is None
    connect_ha(client, ha, headers)
    assert client.get("/api/setup/ha").json()["via"] == "token"
    assert "ha" not in client.get("/api/setup/progress").json()["steps"], "token mode: a choice"
    assert client.delete("/api/setup/ha", headers=headers).status_code == 200
