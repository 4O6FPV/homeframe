"""Setup wizard + HA API — the M0 exit gate end to end.

Covers: "Setup wizard connects to mock HA; token stored encrypted; **no token in
any client payload**" and "registry synced and queryable".
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth.csrf import CSRF_HEADER_NAME
from homeframe.core.settings import Settings
from tests.doubles.mock_ha import (
    DEFAULT_ENTITY_COUNT,
    VALID_TOKEN,
    MockHA,
    threaded_mock_ha,
)

USERNAME = "alex"
PASSWORD = "a-sufficiently-long-password"


@pytest.fixture
def ha() -> MockHA:
    # Threaded: TestClient blocks this thread for each request, so the mock
    # needs its own loop to answer the app's outbound HA connection.
    with threaded_mock_ha() as runner:
        yield runner.mock


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def client(data_dir: Path) -> TestClient:
    app = create_app(Settings(data_dir=data_dir))
    with TestClient(app) as test_client:
        yield test_client


def complete_admin_setup(client: TestClient) -> str:
    response = client.post(
        "/api/setup/admin",
        json={"username": USERNAME, "display_name": "Alex", "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    return response.json()["csrf_token"]


# --- wizard flow -----------------------------------------------------------


def test_status_reports_first_run(client: TestClient) -> None:
    body = client.get("/api/setup/status").json()
    assert body == {"setup_complete": False, "ha_configured": False}


def test_create_admin_completes_first_phase(client: TestClient) -> None:
    complete_admin_setup(client)
    assert client.get("/api/setup/status").json()["setup_complete"] is True
    assert client.get("/api/auth/me").json()["user"]["id"] == USERNAME


def test_healthz_before_and_after_setup(client: TestClient) -> None:
    before = client.get("/healthz").json()
    assert before["status"] == "ok"
    assert before["setup_complete"] is False

    complete_admin_setup(client)
    after = client.get("/healthz").json()
    assert after["setup_complete"] is True
    assert after["ha"]["configured"] is False
    # Panel liveness for the external monitor: ids and ages only, no panel yet.
    assert after["panels"] == {}


def test_full_wizard_connects_to_ha(client: TestClient, ha: MockHA) -> None:
    """The M0 gate: wizard connects to mock HA and the registry syncs."""
    csrf = complete_admin_setup(client)
    headers = {CSRF_HEADER_NAME: csrf}

    tested = client.post(
        "/api/setup/ha/test",
        json={"base_url": ha.http_url, "token": VALID_TOKEN},
        headers=headers,
    )
    assert tested.json() == {"ok": True, "ha_version": "2025.7.0"}

    saved = client.post(
        "/api/setup/ha",
        json={"base_url": ha.http_url, "token": VALID_TOKEN},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["ok"] is True
    assert saved.json()["connection"]["configured"] is True

    status = client.get("/api/ha/status").json()
    assert status["connected"] is True
    assert status["registry_synced"] is True
    assert status["entity_count"] == DEFAULT_ENTITY_COUNT


def test_registry_is_queryable_after_setup(client: TestClient, ha: MockHA) -> None:
    """M0 gate: 'registry (entity/device/area) synced and queryable'."""
    csrf = complete_admin_setup(client)
    client.post(
        "/api/setup/ha",
        json={"base_url": ha.http_url, "token": VALID_TOKEN},
        headers={CSRF_HEADER_NAME: csrf},
    )

    entities = client.get("/api/ha/entities", params={"q": "kettle"}).json()
    assert entities["total"] == 1
    assert entities["entities"][0]["entity_id"] == "switch.kitchen_kettle"
    assert entities["entities"][0]["area_name"] == "Kitchen"

    areas = client.get("/api/ha/areas").json()["areas"]
    assert {a["area_id"] for a in areas} == {"kitchen", "bedroom", "garage"}

    devices = client.get("/api/ha/devices").json()["devices"]
    assert len(devices) == 2

    assert "light" in client.get("/api/ha/domains").json()["domains"]


def test_entity_search_filters(client: TestClient, ha: MockHA) -> None:
    csrf = complete_admin_setup(client)
    client.post(
        "/api/setup/ha",
        json={"base_url": ha.http_url, "token": VALID_TOKEN},
        headers={CSRF_HEADER_NAME: csrf},
    )
    lights = client.get("/api/ha/entities", params={"domain": "light"}).json()
    assert lights["total"] == 2

    bedroom = client.get("/api/ha/entities", params={"area_id": "bedroom"}).json()
    assert bedroom["total"] == 2


def test_invalid_token_is_refused_and_not_stored(client: TestClient, ha: MockHA) -> None:
    """FR-HA-1: invalid token → clear error, no crash. And nothing persisted."""
    csrf = complete_admin_setup(client)
    response = client.post(
        "/api/setup/ha",
        json={"base_url": ha.http_url, "token": "totally-wrong"},
        headers={CSRF_HEADER_NAME: csrf},
    )
    assert response.status_code == 400
    assert "Invalid access token" in response.json()["detail"]
    assert client.get("/api/setup/ha").json()["configured"] is False


def test_a_token_of_a_user_who_is_not_an_administrator_is_refused_and_says_why(
    client: TestClient, ha: MockHA,
) -> None:
    # Such a token signs in, then every registry list is refused: rooms, the
    # entity picker and discovery came up empty with no word why.
    ha.state.user_is_admin = False
    csrf = complete_admin_setup(client)
    response = client.post(
        "/api/setup/ha",
        json={"base_url": ha.http_url, "token": VALID_TOKEN},
        headers={CSRF_HEADER_NAME: csrf},
    )
    assert response.status_code == 400
    assert "not an administrator" in response.json()["detail"]
    assert client.get("/api/setup/ha").json()["configured"] is False
    tested = client.post("/api/setup/ha/test", json={"base_url": ha.http_url,
                                                     "token": VALID_TOKEN},
                         headers={CSRF_HEADER_NAME: csrf}).json()
    assert tested["ok"] is False and tested["reason"] == "not_admin"


def test_a_user_demoted_after_the_token_was_made_is_a_status(
    client: TestClient, ha: MockHA,
) -> None:
    import time

    app = client.app
    csrf = complete_admin_setup(client)
    assert client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN},
                       headers={CSRF_HEADER_NAME: csrf}).status_code == 200
    board = app.state.ctx.status
    deadline = time.monotonic() + 5
    while (board.get("home_assistant") is None) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert board.get("home_assistant").state == "ok"
    ha.state.user_is_admin = False
    client.portal.call(app.state.ctx.ha.restart)
    deadline = time.monotonic() + 5
    while board.get("home_assistant").state == "ok" and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "not an administrator" in board.get("home_assistant").message


def test_unreachable_ha_is_refused(client: TestClient) -> None:
    csrf = complete_admin_setup(client)
    response = client.post(
        "/api/setup/ha",
        json={"base_url": "http://127.0.0.1:1", "token": VALID_TOKEN},
        headers={CSRF_HEADER_NAME: csrf},
    )
    assert response.status_code == 400
    assert client.get("/api/setup/ha").json()["configured"] is False


def test_ha_config_survives_restart(data_dir: Path, ha: MockHA) -> None:
    """Config is persisted, so a container restart reconnects unattended."""
    app = create_app(Settings(data_dir=data_dir))
    with TestClient(app) as client:
        csrf = complete_admin_setup(client)
        client.post(
            "/api/setup/ha",
            json={"base_url": ha.http_url, "token": VALID_TOKEN},
            headers={CSRF_HEADER_NAME: csrf},
        )

    # Fresh process over the same data dir. Startup is deliberately
    # non-blocking (NFR-5: the app serves even if HA is down), so the
    # connection lands shortly after boot rather than during it.
    restarted = create_app(Settings(data_dir=data_dir))
    with TestClient(restarted) as client:
        for _ in range(100):
            if client.get("/healthz").json()["ha"]["connected"]:
                break
        else:
            pytest.fail("backend did not reconnect to HA after restart")


# --- FR-SEC-3: the token never reaches a client ---------------------------


@pytest.mark.adversarial
def test_token_never_appears_in_any_client_payload(client: TestClient, ha: MockHA) -> None:
    """The M0 gate's headline security assertion.

    Sweep every response the wizard flow produces and assert the long-lived
    token appears in none of them — bodies *and* headers.
    """
    csrf = complete_admin_setup(client)
    headers = {CSRF_HEADER_NAME: csrf}

    responses = [
        client.post(
            "/api/setup/ha/test",
            json={"base_url": ha.http_url, "token": VALID_TOKEN},
            headers=headers,
        ),
        client.post(
            "/api/setup/ha",
            json={"base_url": ha.http_url, "token": VALID_TOKEN},
            headers=headers,
        ),
        client.get("/api/setup/ha"),
        client.get("/api/setup/status"),
        client.get("/api/ha/status"),
        client.get("/api/ha/entities"),
        client.get("/api/ha/areas"),
        client.get("/api/ha/devices"),
        client.get("/healthz"),
        client.get("/api/auth/me"),
    ]

    for response in responses:
        assert VALID_TOKEN not in response.text, f"token leaked in {response.url}"
        assert VALID_TOKEN not in json.dumps(dict(response.headers))


@pytest.mark.adversarial
def test_token_is_encrypted_at_rest_and_absent_from_json(
    client: TestClient, ha: MockHA, data_dir: Path
) -> None:
    """Scan every file on the data volume for the plaintext token (FR-SEC-3)."""
    csrf = complete_admin_setup(client)
    client.post(
        "/api/setup/ha",
        json={"base_url": ha.http_url, "token": VALID_TOKEN},
        headers={CSRF_HEADER_NAME: csrf},
    )

    scanned = 0
    for path in data_dir.rglob("*"):
        if not path.is_file():
            continue
        scanned += 1
        assert VALID_TOKEN.encode() not in path.read_bytes(), f"token found in {path}"
    assert scanned > 0

    # And the config record specifically holds the URL but no credential.
    record = json.loads((data_dir / "store" / "config" / "ha.json").read_text())
    assert record["base_url"] == ha.http_url
    assert "token" not in json.dumps(record).lower()


@pytest.mark.adversarial
def test_password_never_stored_in_plaintext(client: TestClient, data_dir: Path) -> None:
    complete_admin_setup(client)
    for path in data_dir.rglob("*"):
        if path.is_file():
            assert PASSWORD.encode() not in path.read_bytes(), f"password in {path}"


# --- auth on the wizard (auth bypass) --------------------------


@pytest.mark.adversarial
def test_admin_creation_closes_permanently(client: TestClient) -> None:
    """The one unauthenticated mutation must not be reopenable."""
    complete_admin_setup(client)
    second = client.post(
        "/api/setup/admin",
        json={"username": "attacker", "display_name": "x", "password": PASSWORD},
    )
    assert second.status_code == 409

    # Even after signing out.
    client.cookies.clear()
    third = client.post(
        "/api/setup/admin",
        json={"username": "attacker", "display_name": "x", "password": PASSWORD},
    )
    assert third.status_code == 409


@pytest.mark.adversarial
def test_ha_endpoints_require_admin(client: TestClient, ha: MockHA) -> None:
    complete_admin_setup(client)
    client.cookies.clear()

    for method, path in [
        ("get", "/api/setup/ha"),
        ("get", "/api/ha/status"),
        ("get", "/api/ha/entities"),
        ("get", "/api/ha/areas"),
        ("get", "/api/ha/devices"),
        ("get", "/api/ha/domains"),
    ]:
        assert getattr(client, method)(path).status_code == 401, path

    for path in ["/api/setup/ha", "/api/setup/ha/test"]:
        response = client.post(
            path, json={"base_url": ha.http_url, "token": VALID_TOKEN}
        )
        assert response.status_code in (401, 403), path


@pytest.mark.adversarial
def test_ha_mutations_require_csrf(client: TestClient, ha: MockHA) -> None:
    complete_admin_setup(client)  # session is live, CSRF header omitted
    response = client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
    )
    assert response.status_code == 403


@pytest.mark.adversarial
def test_weak_password_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/setup/admin",
        json={"username": USERNAME, "display_name": "G", "password": "short"},
    )
    assert response.status_code == 422
    assert client.get("/api/setup/status").json()["setup_complete"] is False


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "bad_username", ["../etc", "with space", "semi;colon", "", "a" * 65, "-leading"]
)
def test_invalid_usernames_rejected(client: TestClient, bad_username: str) -> None:
    response = client.post(
        "/api/setup/admin",
        json={"username": bad_username, "display_name": "x", "password": PASSWORD},
    )
    assert response.status_code == 422


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "bad_url", ["file:///etc/passwd", "javascript:alert(1)", "", "   ", "ftp://ha"]
)
def test_malformed_ha_urls_rejected(client: TestClient, bad_url: str) -> None:
    csrf = complete_admin_setup(client)
    response = client.post(
        "/api/setup/ha",
        json={"base_url": bad_url, "token": VALID_TOKEN},
        headers={CSRF_HEADER_NAME: csrf},
    )
    assert response.status_code in (400, 422)
    assert client.get("/api/setup/ha").json()["configured"] is False


@pytest.mark.adversarial
def test_search_limit_is_capped(client: TestClient, ha: MockHA) -> None:
    csrf = complete_admin_setup(client)
    client.post(
        "/api/setup/ha",
        json={"base_url": ha.http_url, "token": VALID_TOKEN},
        headers={CSRF_HEADER_NAME: csrf},
    )
    assert client.get("/api/ha/entities", params={"limit": 100000}).status_code == 422


# --- mDNS discovery (FR-HA-8) -----------------------------------------------


def test_discovery_offers_what_it_found(client: TestClient, monkeypatch) -> None:
    """The wizard pre-fills the URL, and the operator can still overtype it."""
    from homeframe.api import setup as setup_api
    from homeframe.ha.discovery import DiscoveredInstance

    complete_admin_setup(client)
    monkeypatch.setattr(
        setup_api,
        "discover",
        lambda: [
            DiscoveredInstance(
                name="Home._home-assistant._tcp.local",
                host="homeassistant.local",
                port=8123,
                addresses=["192.0.2.110"],
                properties={"version": "2026.7.4"},
            )
        ],
    )

    body = client.get("/api/setup/ha/discover").json()
    assert body["instances"] == [
        {
            "name": "Home._home-assistant._tcp.local",
            "host": "homeassistant.local",
            "port": 8123,
            "addresses": ["192.0.2.110"],
            "base_url": "http://192.0.2.110:8123",
            "version": "2026.7.4",
        }
    ]


def test_finding_nothing_is_a_normal_answer(client: TestClient, monkeypatch) -> None:
    # A container on a bridge network hears no multicast at all, and that is
    # the everyday case rather than an error — the wizard shows its address
    # field either way (FR-HA-8's "manual fallback").
    from homeframe.api import setup as setup_api

    complete_admin_setup(client)
    monkeypatch.setattr(setup_api, "discover", list)

    response = client.get("/api/setup/ha/discover")
    assert response.status_code == 200
    assert response.json() == {"instances": []}


@pytest.mark.adversarial
def test_discovery_is_admin_only(client: TestClient) -> None:
    """It reports hostnames and versions of machines on the operator's network."""
    assert client.get("/api/setup/ha/discover").status_code in (401, 403)
