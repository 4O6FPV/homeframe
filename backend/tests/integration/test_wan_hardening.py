"""WAN exposure behind NGINX Proxy Manager — the app-side hardening.

The deployment this defends: the backend publishes bare HTTP on the LAN for
the wall panels, and NPM terminates TLS for phones at a public hostname. That
split is why nothing here is a single global switch — every decision (Secure
cookies, HSTS, whose forwarded headers to believe) depends on which door the
request came through, and both doors are open at once.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from homeframe.api.panels import PANEL_TOKEN_COOKIE, PANEL_TOKEN_HEADER
from homeframe.app import create_app
from homeframe.auth.csrf import CSRF_HEADER_NAME
from homeframe.auth.router import secure_cookies
from homeframe.core.settings import Settings
from tests.doubles.boards import lights, window_pages
from tests.doubles.html_scripts import scripts

USERNAME = "admin"
PASSWORD = "correct-horse-battery-staple"
VIEWER = "sam"
VIEWER_PASSWORD = "a-viewers-long-password"


def make_app(tmp_path: Path, **overrides) -> FastAPI:
    # A minimal runtime shell on disk, so `/dashboards/*` serves regardless of
    # whether anybody has run `npm run build` — these tests are about headers
    # and cookies, not the bundle.
    tmp_path.mkdir(parents=True, exist_ok=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir(exist_ok=True)
    (runtime / "index.html").write_text(
        "<!doctype html><html><head></head><body>"
        '<main id="hd-root"></main>'
        '<script type="module" src="/assets/runtime-test.js"></script>'
        "</body></html>"
    )
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    application = create_app(Settings(data_dir=data, runtime_dir=runtime, **overrides))
    application.state.ctx.users.create(USERNAME, "Admin", PASSWORD)
    application.state.ctx.users.create(
        VIEWER, "Sam", VIEWER_PASSWORD, role="viewer"
    )
    return application


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    return make_app(tmp_path)


def login(client: TestClient, username: str = USERNAME, password: str = PASSWORD) -> str:
    response = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def publish_board(client: TestClient, csrf: str, dashboard_id: str = "kitchen") -> None:
    headers = {CSRF_HEADER_NAME: csrf}
    response = client.put(
        f"/api/dashboards/{dashboard_id}",
        headers=headers,
        json={
            "id": dashboard_id,
            "name": "Kitchen",
            "profile_id": "pi-15in-1080p",
            "pages": window_pages(lights("light.kitchen_main")),
        },
    )
    assert response.status_code in (200, 201), response.text
    assert client.post(
        f"/api/dashboards/{dashboard_id}/publish", headers=headers
    ).status_code == 200


def panel_token(client: TestClient, csrf: str, panel_id: str = "kitchen") -> str:
    headers = {CSRF_HEADER_NAME: csrf}
    assert client.post(
        "/api/panels", headers=headers, json={"id": panel_id, "name": "Kitchen Panel"}
    ).status_code in (200, 201)
    return client.post(f"/api/panels/{panel_id}/token", headers=headers).json()["token"]


def set_cookie_headers(response, name: str) -> str:
    return next(
        h for h in response.headers.get_list("set-cookie") if h.startswith(f"{name}=")
    )


# --- trusted proxy (HOMEFRAME_TRUSTED_PROXY_IPS) -------------------------------


def test_trusted_proxy_ips_parses_and_defaults_empty(tmp_path: Path) -> None:
    assert Settings(data_dir=tmp_path).trusted_proxy_ips_list == []
    parsed = Settings(
        data_dir=tmp_path, trusted_proxy_ips=" 192.0.2.10 ,10.0.0.1, "
    ).trusted_proxy_ips_list
    assert parsed == ["192.0.2.10", "10.0.0.1"]


def test_uvicorn_never_applies_forwarded_headers_itself(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The app applies them (core/forwarded.py), after noting the socket's own
    peer for proxy sign-in; uvicorn doing it too would apply them twice, and
    its default trusts 127.0.0.1 whatever the settings say."""
    import homeframe.__main__ as entry

    captured: dict = {}
    monkeypatch.setattr(entry, "uvicorn", SimpleNamespace(
        Config=lambda *a, **kw: captured.update(kw),
        Server=lambda _config: SimpleNamespace(run=lambda sockets: None),
    ))
    # The ports are opened first (homeframe/listen.py); not for real here.
    monkeypatch.setattr(entry.listen, "open_listeners", lambda *_a, **_k: {"web": object()})
    for settings in (
        Settings(data_dir=tmp_path, trusted_proxy_ips="192.0.2.10"),
        Settings(data_dir=tmp_path),
    ):
        captured.clear()
        monkeypatch.setattr(entry, "get_settings", lambda s=settings: s)
        entry.main()
        assert captured["proxy_headers"] is False
        assert "forwarded_allow_ips" not in captured


def _peer_echo(app: FastAPI) -> None:
    @app.get("/test-peer")
    def peer(request: Request) -> dict:
        return {"client": request.client.host, "scheme": request.url.scheme}


def test_forwarded_headers_are_believed_only_from_the_named_proxy(tmp_path: Path) -> None:
    """Named, the proxy's X-Forwarded-For/-Proto give the phone's address and
    scheme — which is what gives the login limiter real client IPs behind NPM
    instead of one shared address that lets a stranger's ten bad passwords
    lock a username for the house. From anybody else they are noise."""
    app = make_app(tmp_path / "a", trusted_proxy_ips="192.0.2.10")
    _peer_echo(app)
    forwarded = {"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"}
    via_proxy = TestClient(app, client=("192.0.2.10", 1)).get("/test-peer", headers=forwarded)
    assert via_proxy.json() == {"client": "203.0.113.9", "scheme": "https"}
    direct = TestClient(app, client=("192.0.2.50", 1)).get("/test-peer", headers=forwarded)
    assert direct.json() == {"client": "192.0.2.50", "scheme": "http"}

    unnamed = make_app(tmp_path / "b")
    _peer_echo(unnamed)
    response = TestClient(unnamed, client=("192.0.2.10", 1)).get("/test-peer", headers=forwarded)
    assert response.json() == {"client": "192.0.2.10", "scheme": "http"}


# --- per-scheme Secure cookies ---------------------------------------------


def test_http_login_mints_cookies_a_lan_panel_can_return(app: FastAPI) -> None:
    """The wall panels load bare HTTP; a Secure cookie would simply never
    come back from them and every panel would be logged out forever."""
    client = TestClient(app)
    response = client.post(
        "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    for header in response.headers.get_list("set-cookie"):
        assert "secure" not in header.lower(), header


def test_https_login_mints_secure_cookies(app: FastAPI) -> None:
    """A session minted through the TLS hostname must never ride plain HTTP."""
    client = TestClient(app, base_url="https://testserver")
    response = client.post(
        "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    assert "secure" in set_cookie_headers(response, "hadash_session").lower()
    assert "secure" in set_cookie_headers(response, "hadash_csrf").lower()


def test_the_global_switch_is_still_a_floor(tmp_path: Path) -> None:
    """HOMEFRAME_COOKIE_SECURE=true keeps meaning Secure everywhere; the scheme
    only ever adds Secure, never removes it."""
    on = Settings(data_dir=tmp_path, cookie_secure=True)
    off = Settings(data_dir=tmp_path)
    http_request = SimpleNamespace(url=SimpleNamespace(scheme="http"))
    https_request = SimpleNamespace(url=SimpleNamespace(scheme="https"))
    assert secure_cookies(http_request, on) is True
    assert secure_cookies(https_request, off) is True
    assert secure_cookies(http_request, off) is False


@pytest.mark.parametrize(
    ("base_url", "expect_secure"),
    [("http://testserver", False), ("https://testserver", True)],
)
def test_the_panel_token_cookie_follows_the_scheme(
    app: FastAPI, base_url: str, expect_secure: bool
) -> None:
    admin = TestClient(app)
    csrf = login(admin)
    publish_board(admin, csrf)
    token = panel_token(admin, csrf)

    device = TestClient(app, base_url=base_url)
    response = device.get(f"/dashboards/kitchen?token={token}", follow_redirects=False)
    # The cookies ride the 303 that takes the token out of the address bar
    # (security-7); the scheme rule is the same on a redirect as on a page.
    assert response.status_code == 303
    for name in (PANEL_TOKEN_COOKIE, "hadash_csrf"):
        header = set_cookie_headers(response, name)
        assert ("secure" in header.lower()) is expect_secure, header


# --- security-7: the token leaves the address bar --------------------------


def test_a_url_token_becomes_a_cookie_and_a_bare_address(app: FastAPI) -> None:
    """A kiosk URL carrying a credential ends up in history, screenshots, the
    agent's journal and any error page. The first load sets the cookie and
    sends the browser straight back to the bare path, which then serves."""
    admin = TestClient(app)
    csrf = login(admin)
    publish_board(admin, csrf)
    token = panel_token(admin, csrf)

    device = TestClient(app)
    response = device.get(f"/dashboards/kitchen?token={token}", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/dashboards/kitchen"
    assert response.headers["cache-control"] == "no-store"
    assert device.cookies.get(PANEL_TOKEN_COOKIE) == token

    landed = device.get("/dashboards/kitchen")
    assert landed.status_code == 200
    assert '"panel_id": "kitchen"' in landed.text
    # And the browser, following the redirect itself, ends on the bare page.
    followed = TestClient(app).get(f"/dashboards/kitchen?token={token}")
    assert followed.status_code == 200
    assert str(followed.url).endswith("/dashboards/kitchen")


@pytest.mark.adversarial
def test_a_stale_url_token_beside_a_working_cookie_does_not_replace_it(app: FastAPI) -> None:
    """Rotation leaves the old token in a kiosk URL somewhere. Landing with it
    beside a good cookie must not mint the dead one as the cookie."""
    admin = TestClient(app)
    csrf = login(admin)
    publish_board(admin, csrf)
    token = panel_token(admin, csrf)

    device = TestClient(app)
    device.cookies.set(PANEL_TOKEN_COOKIE, token)
    response = device.get("/dashboards/kitchen?token=the-old-one", follow_redirects=False)
    assert response.status_code == 303
    assert device.cookies.get(PANEL_TOKEN_COOKIE) == token
    assert device.get("/dashboards/kitchen").status_code == 200


@pytest.mark.adversarial
def test_a_bad_url_token_with_no_cookie_is_still_refused(app: FastAPI) -> None:
    assert TestClient(app).get("/dashboards/kitchen?token=nope").status_code == 401


# --- security headers -------------------------------------------------------


def test_every_response_gets_nosniff_and_json_gets_no_csp(app: FastAPI) -> None:
    client = TestClient(app)
    response = client.get("/healthz")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" not in response.headers

    response = client.get("/api/auth/me")  # a JSON 401
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" not in response.headers


def test_the_login_page_runs_no_inline_script(app: FastAPI) -> None:
    """'unsafe-inline' would admit the form's script and every injected one
    alongside it; the script is a file from this origin instead, which
    script-src 'self' admits on its own."""
    client = TestClient(app)
    response = client.get("/login")
    assert response.status_code == 200
    csp = response.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "'unsafe-inline'" not in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["referrer-policy"] == "same-origin"

    assert scripts(response.text) == [{"src": "/pages/login.js", "defer": None, "#text": ""}]
    assert "<style" not in response.text
    assert "/api/auth/login" in client.get("/pages/login.js").text


def test_the_nonce_is_per_request(app: FastAPI) -> None:
    client = TestClient(app)
    first = re.search(
        r"'nonce-([^']+)'", client.get("/login").headers["content-security-policy"]
    )
    second = re.search(
        r"'nonce-([^']+)'", client.get("/login").headers["content-security-policy"]
    )
    assert first and second and first.group(1) != second.group(1)


def test_the_admin_shell_carries_the_csp(app: FastAPI) -> None:
    from homeframe.api.admin import admin_available

    if not admin_available(app.state.ctx.settings):
        pytest.skip("admin bundle not built (run `npm run build:admin` in frontend/)")
    client = TestClient(app)
    login(client)
    response = client.get("/admin")
    assert response.status_code == 200
    csp = response.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def test_the_runtime_shell_may_be_framed_by_ourselves_only(app: FastAPI) -> None:
    """'self', not 'none': the builder's view-as-panel is a same-origin iframe
    of the real runtime. 'none' would break it; 'self' still shuts out every
    cross-origin embed, which is the attack frame-ancestors is here for."""
    client = TestClient(app)
    csrf = login(client)
    publish_board(client, csrf)
    response = client.get("/dashboards/kitchen")
    assert response.status_code == 200
    csp = response.headers["content-security-policy"]
    assert "frame-ancestors 'self'" in csp
    assert "script-src 'self'" in csp


def test_hsts_rides_https_and_never_http(app: FastAPI) -> None:
    """One HSTS header over the LAN's bare-HTTP door and every browser that
    saw it refuses http://192.0.2.71:8080 for a year — so it is keyed to the
    scheme, which only the named proxy or real TLS can make say https."""
    plain = TestClient(app).get("/healthz")
    assert "strict-transport-security" not in plain.headers
    tls = TestClient(app, base_url="https://testserver").get("/healthz")
    assert "max-age" in tls.headers["strict-transport-security"]


def test_redirects_are_not_left_bare_of_nosniff(app: FastAPI) -> None:
    response = TestClient(app).get("/", follow_redirects=False)
    assert response.headers["x-content-type-options"] == "nosniff"


# --- WebSocket Origin checks -----------------------------------------------

EVIL_ORIGIN = {"Origin": "http://evil.example"}


def ws_fixture_state(app: FastAPI) -> TestClient:
    client = TestClient(app)
    csrf = login(client)
    publish_board(client, csrf)
    return client


REBOUND = {"Host": "evil.example", "Origin": "http://evil.example"}
SOCKETS = ["/ws/panel?dashboard_id=kitchen", "/ws/preview?entity_ids=light.kitchen_main",
           "/api/agent/ws", "/api/frigate/mse?stream=kitchen"]


def handshake_allowed(app: FastAPI, host: str, origin: str) -> bool:
    """`ws_origin_allowed` on its own, with the middleware out of the way."""
    from starlette.datastructures import Headers
    from starlette.websockets import WebSocket

    from homeframe.auth.deps import ws_origin_allowed

    scope = {
        "type": "websocket", "path": "/ws/panel", "query_string": b"", "app": app,
        "headers": Headers({"host": host, "origin": origin}).raw, "scheme": "ws",
        "server": ("testserver", 80), "client": ("1.2.3.4", 1),
    }
    return ws_origin_allowed(WebSocket(scope, receive=None, send=None))  # type: ignore[arg-type]


@pytest.mark.adversarial
@pytest.mark.parametrize("path", SOCKETS)
def test_a_rebound_page_cannot_open_any_socket(tmp_path: Path, path: str) -> None:
    """The *real* DNS-rebinding shape: the browser resolved evil.example to our
    address, so the Host header says evil.example and so does Origin — they
    agree with each other perfectly, and the cookies came along. Only a list
    the server owns can refuse that (security-6): with HOMEFRAME_ALLOWED_HOSTS
    set, the handshake is refused before any credential is looked at."""
    app = make_app(tmp_path, allowed_hosts="testserver")
    client = ws_fixture_state(app)
    csrf = client.cookies.get("hadash_csrf", "")
    token = panel_token(client, csrf)
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect(
            path, headers={PANEL_TOKEN_HEADER: token, **REBOUND}
        ) as ws:
            ws.receive_json()
    # The Host allow-list answers first, with a denial response; a socket
    # that somehow got past it would still meet the Origin gate's 1008.
    assert getattr(refused.value, "status_code", None) == 400 or refused.value.code == 1008


@pytest.mark.adversarial
def test_the_origin_gate_holds_to_the_configured_hosts_not_the_request(
    tmp_path: Path,
) -> None:
    """A handshake whose Host and Origin both name the attacker is refused,
    which the old Origin-equals-Host compare could not do; our own names,
    with or without a port and under a `*.` domain, still pass."""
    app = make_app(tmp_path, allowed_hosts="testserver,*.example.com")
    assert handshake_allowed(app, "evil.example", "http://evil.example") is False
    assert handshake_allowed(app, "testserver", "http://evil.example") is False
    assert handshake_allowed(app, "testserver", "http://testserver") is True
    assert handshake_allowed(app, "testserver", "https://screens.example.com") is True
    assert handshake_allowed(app, "testserver", "http://testserver:8080") is True


def test_unset_allowed_hosts_keeps_the_host_compare(tmp_path: Path) -> None:
    """The shipped default. Origin-equals-Host is what the wall runs today,
    and it is named at boot as the gap it is (`allowed_hosts_unset`)."""
    app = make_app(tmp_path)
    assert handshake_allowed(app, "192.0.2.71:8080", "http://192.0.2.71:8080") is True
    assert handshake_allowed(app, "192.0.2.71:8080", "http://evil.example") is False


def test_a_foreign_host_header_is_a_400_once_hosts_are_named(tmp_path: Path) -> None:
    app = make_app(tmp_path, allowed_hosts="testserver")
    client = TestClient(app)
    assert client.get("/healthz").status_code == 200
    refused = client.get("/healthz", headers={"Host": "evil.example"})
    assert refused.status_code == 400
    # Inside the headers middleware, so even the refusal wears nosniff.
    assert refused.headers["x-content-type-options"] == "nosniff"


def test_unset_hosts_are_named_at_boot_and_a_set_list_is_quiet(
    tmp_path: Path, monkeypatch
) -> None:
    from tests.doubles.recording_log import RecordingLog

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.app.log", recorder)
    make_app(tmp_path / "unset")
    assert recorder.count("allowed_hosts_unset") == 1

    recorder.lines.clear()
    make_app(tmp_path / "set", allowed_hosts="testserver")
    assert recorder.count("allowed_hosts_unset") == 0


def test_allowed_hosts_parses_and_drops_a_pattern_the_middleware_would_refuse() -> None:
    """`TrustedHostMiddleware` asserts on any wildcard but a leading `*.`; a
    typo there must not take the server down with every wall on it."""
    settings = Settings(allowed_hosts=" 192.0.2.71, Homeframe.Local ,*.example.com,bad*,*x")
    assert settings.allowed_hosts_list == ["192.0.2.71", "homeframe.local", "*.example.com"]
    assert Settings().allowed_hosts_list == []


@pytest.mark.adversarial
def test_a_foreign_origin_on_our_own_host_cannot_open_the_panel_socket(app: FastAPI) -> None:
    """The simpler shape, unchanged: Host is ours and Origin is not."""
    client = ws_fixture_state(app)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            "/ws/panel?dashboard_id=kitchen", headers=EVIL_ORIGIN
        ) as ws:
            ws.receive_json()


@pytest.mark.adversarial
def test_the_preview_socket_rejects_a_foreign_origin(app: FastAPI) -> None:
    client = ws_fixture_state(app)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            "/ws/preview?entity_ids=light.kitchen_main", headers=EVIL_ORIGIN
        ) as ws:
            ws.receive_json()


@pytest.mark.adversarial
def test_the_agent_socket_rejects_a_foreign_origin_even_with_a_token(
    app: FastAPI,
) -> None:
    client = ws_fixture_state(app)
    csrf = client.cookies.get("hadash_csrf", "")
    token = panel_token(client, csrf)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            "/api/agent/ws", headers={PANEL_TOKEN_HEADER: token, **EVIL_ORIGIN}
        ) as ws:
            ws.receive_json()


@pytest.mark.adversarial
def test_the_mse_socket_rejects_a_foreign_origin(app: FastAPI) -> None:
    client = ws_fixture_state(app)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            "/api/frigate/mse?stream=kitchen", headers=EVIL_ORIGIN
        ) as ws:
            ws.receive_json()


def test_our_own_origin_is_accepted(app: FastAPI) -> None:
    """Both real doors — http://192.0.2.71:8080 and the TLS hostname — are
    'Origin equals Host', which is what this asserts without naming either."""
    client = ws_fixture_state(app)
    with client.websocket_connect(
        "/ws/panel?dashboard_id=kitchen", headers={"Origin": "http://testserver"}
    ) as ws:
        assert ws.receive_json()["type"] == "hello"


def test_our_own_origin_is_accepted_against_the_configured_hosts(tmp_path: Path) -> None:
    app = make_app(tmp_path, allowed_hosts="testserver")
    client = ws_fixture_state(app)
    with client.websocket_connect(
        "/ws/panel?dashboard_id=kitchen", headers={"Origin": "http://testserver"}
    ) as ws:
        assert ws.receive_json()["type"] == "hello"


def test_no_origin_at_all_is_allowed(app: FastAPI) -> None:
    """The Pi agent and every other non-browser client sends no Origin; they
    are not the confused deputy the check is about."""
    client = ws_fixture_state(app)
    csrf = client.cookies.get("hadash_csrf", "")
    token = panel_token(client, csrf)
    with client.websocket_connect(
        "/api/agent/ws", headers={PANEL_TOKEN_HEADER: token}
    ) as ws:
        assert ws.receive_json()["type"] == "hello"


# --- viewer logout revokes --------------------------------------------------


def test_a_viewers_sign_out_kills_the_cookie_not_just_the_browser(
    app: FastAPI,
) -> None:
    """The session is a stateless signed cookie: clearing it client-side
    leaves every copy valid until it expires. A phone's 'sign out' has to
    mean the cookie itself dies, because a viewer has no logout-everywhere
    button to reach for and no admin will do it for them."""
    client = TestClient(app)
    login(client, VIEWER, VIEWER_PASSWORD)
    stolen = client.cookies.get("hadash_session")
    csrf = client.cookies.get("hadash_csrf", "")

    assert client.post(
        "/api/auth/logout", headers={CSRF_HEADER_NAME: csrf}
    ).status_code == 200

    # An attacker replaying the pre-logout cookie gets nothing.
    client.cookies.set("hadash_session", stolen)
    assert client.get("/api/auth/me").status_code == 401


def test_an_admins_logout_still_releases_only_this_browser(app: FastAPI) -> None:
    """Deliberately asymmetric: the admin's plain logout keeps its old meaning
    (this browser), and /logout-everywhere stays the deliberate act. A wall
    panel signed in elsewhere must not be logged out by the laptop."""
    client = TestClient(app)
    login(client)
    kept = client.cookies.get("hadash_session")
    csrf = client.cookies.get("hadash_csrf", "")

    assert client.post(
        "/api/auth/logout", headers={CSRF_HEADER_NAME: csrf}
    ).status_code == 200

    client.cookies.set("hadash_session", kept)
    assert client.get("/api/auth/me").status_code == 200
