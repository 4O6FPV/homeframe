"""/api/features on a working house reads as working (2026-11-29).

Two false alarms, end to end through the real app:

- Pi wall screens on agent 0.3.x and tablets, all "Working" in /api/status,
  read "not working" in /api/features, and Home said "Raspberry Pi wall
  screens has stopped". The one status source decides now.
- A house reached through Nginx Proxy Manager with HTTPS and Authelia read
  reverse proxy, HTTPS and single sign-on "not working" whenever the admin was
  opened at home, and single sign-on always (its header never reaches a
  handler). The forwarded requests are the evidence now; without any, the
  answer is "not checked", never "not working".
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from homeframe.auth.proxy_signin import ProxyMapping
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board
from tests.integration.test_proxy_signin import (
    LAN,
    OWNER,
    OWNER_PASSWORD,
    PHONE,
    PROXY,
    client_from,
    make_app,
)

REMOTE = ("reverse_proxy", "tls_domain", "forward_auth")


def _deps(body: dict) -> dict[str, dict]:
    return {d["id"]: d for d in body["dependencies"]}


def _report(admin: AdminClient, token: str, **body) -> None:
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text


def test_pis_on_an_older_agent_and_tablets_that_work_read_working(
    admin_client: AdminClient,
) -> None:
    tokens = {}
    admin_client.put("/api/dashboards/home", json=window_board("home", profile_id="desk-7in-1080p"))
    admin_client.post("/api/dashboards/home/publish")
    for panel_id in ("kitchen", "desk", "bedside"):
        made = admin_client.post(
            "/api/panels",
            json={"id": panel_id, "name": panel_id.title(), "dashboard_id": "home"},
        )
        assert made.status_code == 201, made.text
        tokens[panel_id] = made.json()["token"]
    # 0.3.x agents: a version and nothing else (no model, no OS).
    _report(admin_client, tokens["kitchen"], agent_version="0.3.9")
    _report(admin_client, tokens["desk"], agent_version="0.3.2")
    _report(admin_client, tokens["bedside"], platform="android", screen_state="on",
            agent_version="0.10.2", plugged=True)

    screens = {s["id"]: s for s in admin_client.get("/api/status").json()["screens"]}
    # Each device answers (no browser socket in a test, so its own row says the
    # screen is not showing; the hardware behind it is plainly there).
    assert "offline" not in {screens[i]["status"]["state"] for i in tokens}
    assert screens["kitchen"]["kind"] == "wall" and screens["bedside"]["kind"] == "tablet"

    body = admin_client.get("/api/features").json()
    deps = _deps(body)
    assert deps["raspberry_pi"]["state"] == "working"
    assert deps["android_tablet"]["state"] == "working"
    assert body["attention"] == []
    wall = next(f for f in body["features"] if f["id"] == "wall_screens")
    assert wall["state"] != "problem"


def _proxied_admin(tmp_path: Path):
    app = make_app(
        tmp_path,
        trusted_proxy_ips=PROXY,
        mappings=[ProxyMapping(remote_user="phone-owner", user_id=OWNER, allow_admin=True)],
    )
    return app


FORWARDED = {"Remote-User": "phone-owner", "X-Forwarded-For": PHONE, "X-Forwarded-Proto": "https"}


def test_through_the_proxy_with_https_and_sign_in_remote_access_reads_working(
    tmp_path: Path,
) -> None:
    app = _proxied_admin(tmp_path)
    # Without a lifespan, as test_proxy_signin's clients: two would share no loop.
    phone = client_from(app, PROXY)
    body = phone.get("/api/features", headers=FORWARDED)
    assert body.status_code == 200, body.text
    deps = _deps(body.json())
    assert {d: deps[d]["state"] for d in REMOTE} == dict.fromkeys(REMOTE, "working")
    assert body.json()["attention"] == []


def test_opened_at_home_after_the_phone_came_through_it_still_reads_working(
    tmp_path: Path,
) -> None:
    app = _proxied_admin(tmp_path)
    phone = client_from(app, PROXY)
    assert phone.get("/api/auth/me", headers=FORWARDED).status_code == 200
    lan = client_from(app, LAN)
    login = lan.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PASSWORD})
    assert login.status_code == 200, login.text
    deps = _deps(lan.get("/api/features").json())
    assert {d: deps[d]["state"] for d in REMOTE} == dict.fromkeys(REMOTE, "working")


def test_never_seen_through_the_proxy_is_not_checked_not_broken(tmp_path: Path) -> None:
    app = _proxied_admin(tmp_path)
    lan = client_from(app, LAN)
    login = lan.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PASSWORD})
    assert login.status_code == 200, login.text
    # A LAN client claiming https and a user proves nothing.
    body = lan.get("/api/features", headers=FORWARDED).json()
    deps = _deps(body)
    for dep_id in REMOTE:
        assert deps[dep_id]["state"] != "not_working", dep_id
        assert deps[dep_id]["checked"] is False, dep_id
    assert body["attention"] == []


def test_a_lan_client_naming_itself_https_is_not_evidence(tmp_path: Path) -> None:
    app = _proxied_admin(tmp_path)
    TestClient(app, client=(LAN, 40000)).get("/api/health", headers=FORWARDED)
    evidence = app.state.ctx.proxy_evidence
    assert evidence.proxied is None and evidence.https is None and evidence.signed_in is None


def test_the_forwarded_headers_alone_are_evidence_without_proxy_sign_in(tmp_path: Path) -> None:
    """A proxy named in trusted_proxy_ips, sign-in off (no Authelia): the
    request through it still shows the proxy and its https."""
    app = make_app(tmp_path, trusted_proxy_ips=PROXY, enabled=False)
    client_from(app, PROXY).get("/api/health", headers=FORWARDED)
    evidence = app.state.ctx.proxy_evidence
    assert evidence.proxied is not None and evidence.https is not None
    assert evidence.signed_in is None
