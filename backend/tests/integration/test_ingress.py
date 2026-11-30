"""Home Assistant ingress (auth/ingress.py): the admin opened inside Home Assistant.

The threat: anybody who can reach the add-on's ports (it is on the host's
network) sending the headers Home Assistant's Supervisor would send. Only the
Supervisor's own socket, 172.30.32.2, and only when running as the add-on, may
be believed; from anywhere else the headers never reach a handler.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth import ingress
from homeframe.core.settings import Settings

SUPERVISOR = ingress.SUPERVISOR_PEER
LAN = "192.0.2.50"
PREFIX = "/api/hassio_ingress/AbCdEf0123456789"
HA_USER = "0123456789abcdef0123456789abcdef"
HEADERS = {
    "X-Ingress-Path": PREFIX,
    "X-Remote-User-Id": HA_USER,
    "X-Remote-User-Name": "pat",
    "X-Remote-User-Display-Name": "Pat",
}


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "test-supervisor-token")
    data = tmp_path / "data"
    data.mkdir()
    app = create_app(Settings(data_dir=data))
    app.state.ctx.users.create("owner", "Owner", "an-owners-long-password")

    @app.get("/test-echo")
    def echo(request: Request) -> dict:
        return {
            "headers": {k.lower(): v for k, v in request.headers.items()},
            "prefix": ingress.ingress_path(request.scope),
        }

    return app


def client(app: FastAPI, host: str) -> TestClient:
    return TestClient(app, client=(host, 40000))


def test_the_supervisor_signs_a_home_assistant_admin_in(app: FastAPI) -> None:
    with client(app, SUPERVISOR) as c:
        me = c.get("/api/auth/me", headers=HEADERS)
        assert me.status_code == 200, me.text
        assert me.json()["user"]["id"] == "ha-pat"
        user = app.state.ctx.users.get("ha-pat")
        assert user is not None and user.role == "admin" and user.name == "Pat"
        # The same Home Assistant user next time: the same account, no new one.
        assert c.get("/api/auth/me", headers=HEADERS).json()["user"]["id"] == "ha-pat"
    assert [i for i in app.state.ctx.users.list_ids() if i.startswith("ha-")] == ["ha-pat"]


def test_the_shell_names_the_prefix_and_roots_its_assets_there(app: FastAPI) -> None:
    with client(app, SUPERVISOR) as c:
        page = c.get("/admin", headers={**HEADERS, "Accept": "text/html"})
    if page.status_code == 503:
        pytest.skip("the admin is not built in this checkout")
    assert f'<meta name="hf-base" content="{PREFIX}">' in page.text
    assert f'"{PREFIX}/admin-assets/' in page.text or "admin-assets" not in page.text


def test_the_headers_from_the_lan_are_ignored_and_stripped(app: FastAPI) -> None:
    with client(app, LAN) as c:
        assert c.get("/api/auth/me", headers=HEADERS).status_code == 401
        echoed = c.get("/test-echo", headers=HEADERS).json()
    assert echoed["prefix"] == ""
    assert not {"x-ingress-path", "x-remote-user-id", "x-remote-user-name"} & set(echoed["headers"])
    assert app.state.ctx.users.get("ha-pat") is None


def test_outside_the_add_on_even_the_supervisor_address_is_not_believed(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SUPERVISOR_TOKEN")
    with client(app, SUPERVISOR) as c:
        assert c.get("/api/auth/me", headers=HEADERS).status_code == 401
        assert c.get("/test-echo", headers=HEADERS).json()["prefix"] == ""


def test_a_prefix_that_is_not_an_ingress_path_is_refused(app: FastAPI) -> None:
    with client(app, SUPERVISOR) as c:
        bad = {**HEADERS, "X-Ingress-Path": '/x"><script>'}
        assert c.get("/api/auth/me", headers=bad).status_code == 401
        assert c.get("/test-echo", headers=bad).json()["prefix"] == ""


def test_screens_are_told_the_server_s_own_address_not_home_assistant_s(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    import homeframe.announce as announce

    monkeypatch.setattr(announce, "lan_addresses", lambda: ["192.0.2.7"])
    with client(app, SUPERVISOR) as c:
        inside = c.get("/api/server/address", headers=HEADERS).json()
    assert inside == {"origin": f"http://192.0.2.7:{app.state.ctx.settings.port}", "ingress": True}


def test_root_assets_keeps_a_screen_s_shell_as_it_was() -> None:
    from homeframe.api.runtime import root_assets

    shell = '<html><head><script src="./assets/runtime-1.js"></script></head></html>'
    direct = '<html><head><script src="/assets/runtime-1.js"></script></head></html>'
    assert root_assets(shell) == direct
    inside = root_assets(shell, PREFIX)
    assert f'src="{PREFIX}/assets/runtime-1.js"' in inside
    assert f'<meta name="hf-base" content="{PREFIX}">' in inside


def test_pages_may_be_framed_by_home_assistant_only_through_ingress(app: FastAPI) -> None:
    from homeframe.core.security_headers import _csp

    with client(app, SUPERVISOR) as c:
        inside = c.get("/pair", headers=HEADERS)
    assert "frame-ancestors 'self'" in inside.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in _csp("n", "/login")
