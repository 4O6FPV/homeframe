"""OAuth sign-in for MCP clients (api/oauth.py, automation/oauth.py; MCP
authorization, revision 2026-07-28).

What it must hold to: off with AI assistants; a client finds the flow from the
MCP server's 401; only a signed-in admin's own click approves; a code works
once, briefly, and only with its PKCE proof; a refresh token is replaced on
use and a second use ends the grant; tokens are good for the MCP server's
address and the scopes the admin ticked, nothing more; a browser is only ever
sent to an address the client registered; and the admin sees and can
disconnect what is connected.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from homeframe.automation import oauth
from homeframe.automation import scopes as scope_catalog
from homeframe.standalone import ics
from homeframe.storage import oauth_grants
from homeframe.tv import pubsub
from tests.conftest import AdminClient, without_session

BASE = "http://testserver"
RESOURCE = f"{BASE}/api/mcp"
REDIRECT = "http://127.0.0.1:53211/callback"
VERIFIER = "v" * 64
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
)
DOC_URL = "https://client.example.test/oauth/client.json"
PUBLIC = "93.184.215.14"
INIT = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "test", "version": "1"}},
}


@pytest.fixture(autouse=True)
def tv_quiet(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))

    async def broadcast(message, rooms=None):
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)


@pytest.fixture
def on(admin_client) -> AdminClient:
    out = admin_client.put("/api/features/ai_assistants", json={"enabled": True})
    assert out.status_code == 200, out.text
    return admin_client


def register(admin: AdminClient, uris=(REDIRECT,), name="Desk assistant") -> str:
    with without_session(admin) as anyone:
        out = anyone.post("/api/oauth/register", json={
            "client_name": name, "redirect_uris": list(uris), "application_type": "native",
            "token_endpoint_auth_method": "none",
        })
    assert out.status_code == 201, out.text
    assert out.json()["token_endpoint_auth_method"] == "none"
    return out.json()["client_id"]


def authorize_url(client_id: str, **change) -> tuple[str, dict]:
    params = {
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
        "code_challenge": CHALLENGE, "code_challenge_method": "S256", "state": "st-1",
        "resource": RESOURCE, "scope": "read screens lists",
    }
    params.update(change)
    return "/api/oauth/authorize", {k: v for k, v in params.items() if v is not None}


def consent(admin: AdminClient, client_id: str, **change):
    url, params = authorize_url(client_id, **change)
    return admin.raw.get(url, params=params, follow_redirects=False)


def ticket_of(page) -> str:
    assert page.status_code == 200, page.text
    return re.search(r'name="request" value="([^"]+)"', page.text).group(1)


def decide(admin: AdminClient, ticket: str, decision="approve", scopes=("read", "screens", "lists"),
           name="Desk assistant", **headers):
    return admin.raw.post(
        "/api/oauth/authorize",
        data={"request": ticket, "decision": decision, "scope": list(scopes), "name": name},
        headers={"Origin": BASE, **headers}, follow_redirects=False,
    )


def code_of(response) -> str:
    assert response.status_code == 303, response.text
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["state"] == ["st-1"] and query["iss"] == [BASE]
    return query["code"][0]


def exchange(admin: AdminClient, client_id: str, code: str, **change):
    form = {
        "grant_type": "authorization_code", "code": code, "client_id": client_id,
        "redirect_uri": REDIRECT, "code_verifier": VERIFIER, "resource": RESOURCE,
    }
    form.update(change)
    with without_session(admin) as anyone:
        return anyone.post(
            "/api/oauth/token", data={k: v for k, v in form.items() if v is not None}
        )


def refresh(admin: AdminClient, client_id: str, token: str, **more):
    with without_session(admin) as anyone:
        return anyone.post("/api/oauth/token", data={
            "grant_type": "refresh_token", "refresh_token": token, "client_id": client_id, **more,
        })


def connect(admin: AdminClient, scopes=("read", "screens", "lists")) -> tuple[str, dict]:
    client_id = register(admin)
    code = code_of(decide(admin, ticket_of(consent(admin, client_id)), scopes=scopes))
    out = exchange(admin, client_id, code)
    assert out.status_code == 200, out.text
    return client_id, out.json()


def rpc(admin: AdminClient, token: str | None, message=INIT, **headers):
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    with without_session(admin) as anyone:
        return anyone.post(
            "/api/mcp", content=json.dumps(message),
            headers={"Content-Type": "application/json", **auth, **headers},
        )


# --- off, and found -------------------------------------------------------------------------


def test_everything_is_404_while_assistants_are_off(admin_client) -> None:
    for path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-authorization-server",
                 "/.well-known/oauth-protected-resource/api/mcp"):
        assert admin_client.get(path).status_code == 404
    raw = admin_client.raw
    assert raw.post("/api/oauth/register", json={"redirect_uris": [REDIRECT]}).status_code == 404
    assert raw.post("/api/oauth/token", data={"grant_type": "refresh_token"}).status_code == 404
    assert admin_client.get("/api/oauth/authorize?client_id=hfc_x").status_code == 404
    # ...and the MCP server's 401 does not point at a flow that is not there.
    assert rpc(admin_client, None).headers["www-authenticate"] == "Bearer"


def test_a_client_finds_the_flow_from_the_401(on) -> None:
    refused = rpc(on, None)
    assert refused.status_code == 401
    challenge = refused.headers["www-authenticate"]
    assert challenge == (
        f'Bearer resource_metadata="{BASE}/.well-known/oauth-protected-resource", '
        'scope="read screens lists"'
    )
    assert 'error="invalid_token"' in rpc(on, "hfo_nope").headers["www-authenticate"]
    for path in ("/.well-known/oauth-protected-resource",
                 "/.well-known/oauth-protected-resource/api/mcp"):
        resource = on.get(path).json()
        assert resource["resource"] == RESOURCE and resource["authorization_servers"] == [BASE]
    server = on.get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == BASE
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["grant_types_supported"] == ["authorization_code", "refresh_token"]
    assert server["response_types_supported"] == ["code"]
    assert server["client_id_metadata_document_supported"] is True
    assert server["authorization_response_iss_parameter_supported"] is True
    assert server["token_endpoint_auth_methods_supported"] == ["none"]
    assert server["authorization_endpoint"] == f"{BASE}/api/oauth/authorize"


@pytest.mark.parametrize("host", [
    "testserver@evil.example.com", "test server", "testserver/path", "testserver:port",
    "testserver:8080:9090", "-testserver", "", "test\"server",
])
def test_a_host_that_is_not_a_host_builds_no_issuer(host) -> None:
    class Request:
        scope: dict = {}
        headers = {"host": host}

        class url:  # noqa: N801 - stands in for request.url
            scheme = "http"

    class Ctx:
        class settings:  # noqa: N801
            allowed_hosts_list: list = []

    assert oauth.base_url(Request(), Ctx()) is None


def _issuer(host: str, scheme: str = "http", allowed: tuple[str, ...] = ()) -> str | None:
    class Request:
        scope: dict = {}
        headers = {"host": host}

        class url:  # noqa: N801 - stands in for request.url
            pass

    class Ctx:
        class settings:  # noqa: N801
            allowed_hosts_list = list(allowed)

    Request.url.scheme = scheme
    return oauth.base_url(Request(), Ctx())


@pytest.mark.parametrize("host", [
    "localhost", "localhost:8080", "127.0.0.1:8080", "192.168.0.20", "192.168.0.20:8080",
    "10.0.0.5", "172.16.4.4", "169.254.10.10", "100.64.0.7", "homeframe.local", "homeframe",
    "homeframe.lan:8080",
])
def test_plain_http_is_the_issuer_on_the_house_network_and_this_machine(host) -> None:
    assert _issuer(host) == f"http://{host}"


@pytest.mark.parametrize("host", ["8.8.8.8", "8.8.8.8:8080", "1.1.1.1", "0.0.0.0"])
def test_a_public_address_gets_no_issuer_over_plain_http(host) -> None:
    assert _issuer(host) is None
    # The same address reached over https is one.
    if not host.startswith("0."):
        assert _issuer(host, scheme="https") == f"https://{host}"


def test_a_public_name_is_never_a_plain_http_issuer() -> None:
    assert _issuer("home.example.com") is None, "nobody configured it"
    made = _issuer("home.example.com", scheme="http", allowed=("home.example.com",))
    assert made == "https://home.example.com"


def test_a_public_looking_host_nobody_configured_gets_nothing(on) -> None:
    """Names this server answers to is unset: a made-up public Host is never
    put into the metadata or a challenge."""
    forged = {"Host": "evil.example.com"}
    assert on.get("/.well-known/oauth-authorization-server", headers=forged).status_code == 404
    assert rpc(on, None, **forged).headers["www-authenticate"] == "Bearer"


def test_a_configured_public_name_is_the_issuer_always_https(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from homeframe.app import create_app
    from homeframe.core.settings import Settings
    from tests.conftest import ADMIN_PASSWORD, ADMIN_USER

    app = create_app(Settings(data_dir=tmp_path, allowed_hosts="testserver,home.example.com"))
    with TestClient(app) as client:
        client.post("/api/setup/admin", json={
            "username": ADMIN_USER, "display_name": "Admin", "password": ADMIN_PASSWORD})
        from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME

        client.put("/api/features/ai_assistants", json={"enabled": True},
                   headers={CSRF_HEADER_NAME: client.cookies[CSRF_COOKIE_NAME]})
        out = client.get(
            "/.well-known/oauth-protected-resource", headers={"Host": "home.example.com"}
        )
        assert out.json() == {
            **out.json(),
            "resource": "https://home.example.com/api/mcp",
            "authorization_servers": ["https://home.example.com"],
        }


# --- the whole way through ------------------------------------------------------------------


def test_register_approve_exchange_and_use(on) -> None:
    client_id = register(on)
    page = consent(on, client_id)
    assert page.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-store"
    assert "<script" not in page.text
    assert "Desk assistant" in page.text and "127.0.0.1" in page.text
    assert "localhost" in page.text  # the loopback warning
    assert "registered itself" in page.text
    assert "Admin (admin)" in page.text
    # What was asked for is there, ticked; what was not asked for is not offered.
    assert re.search(r'value="read" checked', page.text)
    assert not re.search(r'value="delete"', page.text)
    code = code_of(decide(on, ticket_of(page), name="Laptop assistant"))
    out = exchange(on, client_id, code)
    assert out.status_code == 200, out.text
    assert out.headers["cache-control"] == "no-store"
    tokens = out.json()
    assert tokens["token_type"] == "Bearer" and tokens["scope"] == "read screens lists"
    assert tokens["expires_in"] == oauth_grants.ACCESS_SECONDS
    assert tokens["access_token"].startswith("hfo_") and tokens["refresh_token"].startswith("hfr_")
    assert rpc(on, tokens["access_token"]).status_code == 200
    listed = rpc(on, tokens["access_token"],
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}).json()
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert "add_note" in names and "delete_board" not in names
    # A pasted key still works beside it.
    key = on.post("/api/automation/keys", json={"name": "Script"}).json()["token"]
    assert rpc(on, key).status_code == 200
    # The admin's list: the assistant, never a token.
    state = on.get("/api/automation/keys").json()
    (assistant,) = state["assistants"]
    assert assistant["name"] == "Laptop assistant" and assistant["client_name"] == "Desk assistant"
    assert assistant["scopes"] == ["read", "screens", "lists"]
    assert assistant["approved_by"] == "Admin"
    assert "hfo_" not in json.dumps(state) and "sha256$" not in json.dumps(state)
    # On disk: digests only.
    stored = json.dumps(on.raw.app.state.ctx.store.collection("oauth_grants").list_all())
    assert tokens["access_token"] not in stored and tokens["refresh_token"] not in stored
    sentences = [i["sentence"] for i in on.get("/api/activity").json()["items"]]
    assert any("connected the assistant “Laptop assistant”" in s for s in sentences)


def test_what_the_assistant_does_is_written_down_under_its_name(on) -> None:
    _client, tokens = connect(on)
    note = rpc(on, tokens["access_token"], {
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "add_note", "arguments": {"text": "From the assistant"}}})
    assert note.status_code == 200 and note.json()["result"]["isError"] is False
    sentences = [i["sentence"] for i in on.get("/api/activity").json()["items"]]
    assert any("An AI assistant with the key “Desk assistant”" in s for s in sentences)


def test_an_oauth_token_is_for_the_mcp_server_only(on) -> None:
    _client, tokens = connect(on)
    with without_session(on) as anyone:
        out = anyone.get("/api/automation/v1/info",
                         headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert out.status_code == 401
    # ...and the refresh token is no bearer token anywhere.
    assert rpc(on, tokens["refresh_token"]).status_code == 401


def test_only_ticked_scopes_are_granted_and_a_form_cannot_invent_one(on) -> None:
    client_id = register(on)
    ticket = ticket_of(consent(on, client_id, scope="read delete offline_access"))
    code = code_of(decide(on, ticket, scopes=("read", "service_buttons", "nonsense")))
    tokens = exchange(on, client_id, code).json()
    assert tokens["scope"] == "read"


def test_an_approver_can_untick_but_never_add_to_what_was_asked(on) -> None:
    """The consent page lists what the client asked for and nothing else, and
    a form that ticks more (a changed page, a crafted post) gets only that."""
    client_id = register(on, name="First")
    page = consent(on, client_id, scope="read lists tv")
    offered = re.findall(r'name="scope" value="([^"]+)"', page.text)
    assert sorted(offered) == ["lists", "read", "tv"]
    # Fewer than asked: allowed.
    code = code_of(decide(on, ticket_of(page), scopes=("read",)))
    assert exchange(on, client_id, code).json()["scope"] == "read"
    # More than asked: only what was asked is granted.
    client_id = register(on, name="Second")
    ticket = ticket_of(consent(on, client_id, scope="read lists"))
    code = code_of(decide(on, ticket, scopes=("read", "lists", "tv", "delete")))
    assert exchange(on, client_id, code).json()["scope"] == "read lists"
    # Nothing that was asked for ticked: nothing is granted at all.
    client_id = register(on, name="Third")
    ticket = ticket_of(consent(on, client_id, scope="read"))
    back = decide(on, ticket, scopes=("tv", "delete"))
    assert parse_qs(urlsplit(back.headers["location"]).query)["error"] == ["access_denied"]
    # Asking for nothing is asking for what a new key gets, and no more.
    page = consent(on, client_id, scope=None)
    offered = re.findall(r'name="scope" value="([^"]+)"', page.text)
    assert set(offered) == set(scope_catalog.DEFAULT_SCOPES)
    code = code_of(decide(on, ticket_of(page), scopes=[s.id for s in scope_catalog.SCOPES]))
    granted = exchange(on, client_id, code).json()["scope"].split()
    assert set(granted) == set(scope_catalog.DEFAULT_SCOPES)


def test_cancel_and_nothing_ticked_send_access_denied(on) -> None:
    client_id = register(on)
    for kwargs in ({"decision": "deny"}, {"scopes": ()}):
        back = decide(on, ticket_of(consent(on, client_id)), **kwargs)
        query = parse_qs(urlsplit(back.headers["location"]).query)
        assert back.headers["location"].startswith(REDIRECT)
        assert query["error"] == ["access_denied"] and "code" not in query
        assert query["iss"] == [BASE]
    assert on.get("/api/automation/keys").json()["assistants"] == []


# --- who may approve ------------------------------------------------------------------------


def test_signed_out_goes_to_sign_in_and_comes_back_to_the_same_request(on) -> None:
    client_id = register(on)
    url, params = authorize_url(client_id)
    with without_session(on) as anyone:
        away = anyone.get(url, params=params, follow_redirects=False)
        parked = away.cookies["hf_oauth_request"]
        set_cookie = away.headers["set-cookie"]
    assert away.status_code == 303
    next_path = parse_qs(urlsplit(away.headers["location"]).query)["next"][0]
    assert away.headers["location"].startswith("/login?next=")
    # Nothing of the request is in the address: a cookie names it.
    assert next_path == "/api/oauth/authorize?resume=1" and parked not in away.headers["location"]
    assert "HttpOnly" in set_cookie and "Path=/api/oauth/authorize" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    # Signed in, but not the browser that asked: nothing.
    assert on.raw.get(next_path, follow_redirects=False).status_code == 400
    on.raw.cookies.set("hf_oauth_request", parked)
    try:
        page = on.raw.get(next_path, follow_redirects=False)
        assert "Desk assistant" in page.text
        assert exchange(on, client_id, code_of(decide(on, ticket_of(page)))).status_code == 200
        # The parked request works once.
        assert on.raw.get(next_path, follow_redirects=False).status_code == 400
    finally:
        on.raw.cookies.delete("hf_oauth_request")


def test_a_ticket_and_a_parked_request_are_not_each_others(on) -> None:
    client_id = register(on)
    url, params = authorize_url(client_id)
    with without_session(on) as anyone:
        parked = anyone.get(url, params=params, follow_redirects=False).cookies["hf_oauth_request"]
    ticket = ticket_of(consent(on, client_id))
    # A parked id posted as a consent ticket approves nothing.
    assert decide(on, parked).status_code == 400
    # A consent ticket offered as the parked cookie, or in the address, resumes nothing.
    on.raw.cookies.set("hf_oauth_request", ticket)
    try:
        resumed = on.raw.get("/api/oauth/authorize?resume=1", follow_redirects=False)
        assert resumed.status_code == 400
    finally:
        on.raw.cookies.delete("hf_oauth_request")
    assert on.raw.get(f"/api/oauth/authorize?request={ticket}",
                      follow_redirects=False).status_code == 400
    assert decide(on, ticket).status_code == 303


def test_anonymous_requests_cannot_push_out_an_admins_consent_page(on, app) -> None:
    client_id = register(on)
    ticket = ticket_of(consent(on, client_id))
    grants = app.state.ctx.oauth.grants
    # More parked requests than the shelf holds, from many addresses.
    for i in range(oauth_grants.MAX_PENDING + 10):
        grants.parked.put(f"parked-{i}", {"client_id": "x"}, owner=f"192.0.2.{i % 250}",
                          per_owner=oauth_grants.MAX_PARKED_PER_ADDRESS)
    assert decide(on, ticket).status_code == 303
    # ...and one address only ever pushes out its own parked requests.
    grants.parked.put("theirs", {"client_id": "x"}, owner="198.51.100.1", per_owner=2)
    for i in range(5):
        grants.parked.put(f"mine-{i}", {"client_id": "x"}, owner="198.51.100.2", per_owner=2)
    assert grants.parked.get("theirs") is not None
    assert grants.parked.get("mine-0") is None and grants.parked.get("mine-4") is not None


def test_an_admin_is_not_refused_for_what_anonymous_visitors_did(on) -> None:
    client_id = register(on)
    url, params = authorize_url(client_id)
    with without_session(on) as anyone:
        statuses = [anyone.get(url, params=params, follow_redirects=False).status_code
                    for _ in range(32)]
    assert statuses[0] == 303 and statuses[-1] == 429
    assert consent(on, client_id).status_code == 200


def test_a_viewer_cannot_approve(on, app) -> None:
    app.state.ctx.users.create("sam", "Sam", "another-long-password", role="viewer")
    client_id = register(on)
    ticket = ticket_of(consent(on, client_id))
    saved = dict(on.raw.cookies)
    on.raw.cookies.clear()
    try:
        assert on.raw.post("/api/auth/login", json={
            "username": "sam", "password": "another-long-password"}).status_code == 200
        url, params = authorize_url(client_id)
        page = on.raw.get(url, params=params, follow_redirects=False)
        assert page.status_code == 403 and "Only an admin" in page.text
        # ...not even with a ticket an admin's page was given.
        assert decide(on, ticket).status_code == 403
    finally:
        on.raw.cookies.clear()
        for name, value in saved.items():
            on.raw.cookies.set(name, value)


def test_consent_cannot_be_posted_from_elsewhere_or_twice(on) -> None:
    client_id = register(on)
    # No session: nothing.
    ticket = ticket_of(consent(on, client_id))
    with without_session(on) as anyone:
        out = anyone.post("/api/oauth/authorize", data={"request": ticket, "decision": "approve",
                                                        "scope": ["read"]}, follow_redirects=False)
    assert out.status_code == 403
    # Another site's form, with the admin's cookies: refused by its Origin.
    assert decide(on, ticket, Origin="https://evil.example.com").status_code == 403
    # An origin that hides itself is not this server's either.
    assert decide(on, ticket, Origin="null").status_code == 403
    assert decide(on, ticket, **{"Sec-Fetch-Site": "cross-site"}).status_code == 403
    # A guessed ticket: nothing.
    assert decide(on, "A" * 43).status_code == 400
    # The real one works once.
    assert decide(on, ticket).status_code == 303
    assert decide(on, ticket).status_code == 400


def test_the_consent_form_posts_as_a_browser_sends_it(on) -> None:
    """The page's own policy must not make the browser hide the form's origin:
    under `no-referrer` a browser posts with `Origin: null`."""
    client_id = register(on)
    page = consent(on, client_id)
    assert page.headers["referrer-policy"] == "same-origin"
    sent = on.raw.post(
        "/api/oauth/authorize",
        data={"request": ticket_of(page), "decision": "approve", "scope": ["read"],
              "name": "Desk assistant"},
        headers={
            "Origin": BASE, "Referer": f"{BASE}/api/oauth/authorize?client_id=x",
            "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Dest": "document", "Sec-Fetch-User": "?1",
        },
        follow_redirects=False,
    )
    assert sent.status_code == 303 and "code=" in sent.headers["location"]
    # A client that sends no Origin at all (not a browser) still needs the ticket.
    bare = on.raw.post("/api/oauth/authorize", data={
        "request": ticket_of(consent(on, client_id)), "decision": "approve", "scope": ["read"],
    }, follow_redirects=False)
    assert bare.status_code == 303


# --- redirect addresses ---------------------------------------------------------------------


@pytest.mark.parametrize("uri", [
    "http://example.com/callback",          # plain http off this device
    "https://example.com/cb#fragment",
    "javascript:alert(1)",
    "myapp://callback",
    "https://user:pw@example.com/cb",
    "http://localhost.example.com/cb",
    "http://127.0.0.1.example.com/cb",
    "https://exa mple.com/cb",
    "https://\u0430pple.example.com/cb",   # a Cyrillic letter in the host
    "https://example.com/cb/\u00e9",
    "",
])
def test_registration_refuses_addresses_a_browser_should_not_be_sent_to(on, uri) -> None:
    out = on.raw.post("/api/oauth/register", json={"redirect_uris": [uri]})
    assert out.status_code == 400 and out.json()["error"] == "invalid_redirect_uri"


def test_registration_is_bounded_and_limited(on) -> None:
    many = [f"https://example.com/cb{i}" for i in range(oauth.MAX_REDIRECT_URIS + 1)]
    assert on.raw.post("/api/oauth/register", json={"redirect_uris": many}).status_code == 400
    assert on.raw.post("/api/oauth/register", content=b"x" * 20000,
                       headers={"Content-Type": "application/json"}).status_code == 413
    long_name = on.raw.post("/api/oauth/register", json={
        "client_name": "N" * 500 + "\n<b>", "redirect_uris": [REDIRECT]}).json()
    assert len(long_name["client_name"]) <= 64
    statuses = [on.raw.post("/api/oauth/register", json={"redirect_uris": [REDIRECT]}).status_code
                for _ in range(22)]
    assert statuses[0] == 201 and statuses[-1] == 429


def test_json_nested_too_deep_is_refused_not_a_crash(on) -> None:
    deep = b"[" * 100_000
    assert len(deep) > 16 * 1024  # over the size limit: refused before it is read
    out = on.raw.post("/api/oauth/register", content=deep,
                      headers={"Content-Type": "application/json"})
    assert out.status_code == 413
    nested = b'{"redirect_uris":' + b"[" * 6000 + b"]" * 6000 + b"}"
    out = on.raw.post("/api/oauth/register", content=nested,
                      headers={"Content-Type": "application/json"})
    assert out.status_code == 400


def test_a_body_is_refused_by_its_declared_length() -> None:
    from homeframe.api import oauth as oauth_api

    class Lying:
        headers = {"content-length": str(oauth_api.MAX_BODY + 1)}

        def stream(self):
            raise AssertionError("the body was read")

    import asyncio

    assert asyncio.run(oauth_api._body(Lying())) is None

    class Dripping:
        headers: dict = {}

        async def stream(self):
            for _ in range(oauth_api.MAX_BODY + 2):
                yield b"x" * 1024

    assert asyncio.run(oauth_api._body(Dripping())) is None


def test_an_unregistered_redirect_is_never_followed(on) -> None:
    client_id = register(on, uris=("https://app.example.com/cb", REDIRECT))
    for uri in ("https://evil.example.com/cb", "https://app.example.com/cb/extra",
                "https://app.example.com/cb?x=1", "https://app.example.com:8443/cb",
                "http://localhost:53211/callback", "http://127.0.0.1:53211/other"):
        page = consent(on, client_id, redirect_uri=uri)
        assert page.status_code == 400 and "location" not in page.headers, uri
    # A loopback address may use any port; an https one is exact.
    assert consent(on, client_id, redirect_uri="http://127.0.0.1:9/callback").status_code == 200
    assert consent(on, client_id, redirect_uri="https://app.example.com/cb").status_code == 200
    # A client id nobody signed.
    assert consent(on, client_id[:-3] + "abc").status_code == 400
    assert consent(on, "hfc_made-up").status_code == 400


def test_a_client_name_cannot_put_markup_on_the_consent_page(on) -> None:
    client_id = register(on, name='<img src=x onerror=1>"__REQUEST__')
    page = consent(on, client_id)
    assert "<img" not in page.text and "&lt;img" in page.text
    # A slot's name in a value stays text: the ticket appears once, in its field.
    assert page.text.count(ticket_of(page)) == 1


# --- PKCE, codes ----------------------------------------------------------------------------


@pytest.mark.parametrize("change", [
    {"code_challenge": None},
    {"code_challenge_method": None},        # would default to plain: refused
    {"code_challenge_method": "plain"},
    {"code_challenge": "short"},
])
def test_pkce_s256_is_required(on, change) -> None:
    page = consent(on, register(on), **change)
    # Said on Homeframe's own page: before consent nobody is sent anywhere.
    assert page.status_code == 400 and "location" not in page.headers
    assert "PKCE" in page.text


def test_other_response_types_and_resources_are_refused(on) -> None:
    client_id = register(on)
    for change in ({"response_type": "token"},
                   {"resource": "https://other.example.com/api/mcp"}):
        page = consent(on, client_id, **change)
        assert page.status_code == 400 and "location" not in page.headers
    # No resource at all (an older client) means this server; its case and a slash are forgiven.
    assert consent(on, client_id, resource=None).status_code == 200
    assert consent(on, client_id, resource="HTTP://TestServer/api/mcp/").status_code == 200


@pytest.mark.parametrize("change", [
    {"code_verifier": "w" * 64},
    {"code_verifier": None},
    {"code_verifier": CHALLENGE},           # the challenge is not its own proof
    {"redirect_uri": "http://127.0.0.1:1/callback"},
    {"client_id": "hfc_other"},
    {"resource": "https://other.example.com/api/mcp"},
])
def test_a_code_needs_its_proof_its_client_and_its_address(on, change) -> None:
    client_id = register(on)
    code = code_of(decide(on, ticket_of(consent(on, client_id))))
    change = dict(change)
    bad = exchange(on, change.pop("client_id", client_id), code, **change)
    assert bad.status_code == 400
    assert bad.json()["error"] in ("invalid_grant", "invalid_target")
    # A wrong guess did not burn the real client's code.
    assert exchange(on, client_id, code).status_code == 200


def test_a_code_works_once_and_a_replay_ends_the_grant(on) -> None:
    client_id = register(on)
    code = code_of(decide(on, ticket_of(consent(on, client_id))))
    tokens = exchange(on, client_id, code).json()
    assert rpc(on, tokens["access_token"]).status_code == 200
    again = exchange(on, client_id, code)
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant"
    assert rpc(on, tokens["access_token"]).status_code == 401
    assert on.get("/api/automation/keys").json()["assistants"] == []


def test_a_code_lives_a_minute(on, monkeypatch) -> None:
    client_id = register(on)
    code = code_of(decide(on, ticket_of(consent(on, client_id))))
    real = oauth_grants._now
    monkeypatch.setattr(oauth_grants, "_now", lambda: real() + oauth_grants.CODE_SECONDS + 1)
    assert exchange(on, client_id, code).json()["error"] == "invalid_grant"


def test_no_other_grant_types(on) -> None:
    with without_session(on) as anyone:
        for grant_type in ("password", "client_credentials", "implicit", ""):
            out = anyone.post("/api/oauth/token", data={
                "grant_type": grant_type, "username": "admin", "password": "x"})
            assert out.status_code == 400 and out.json()["error"] == "unsupported_grant_type"
        out = anyone.post("/api/oauth/token", json={"grant_type": "authorization_code"})
        assert out.json()["error"] == "invalid_request"


def test_refused_token_requests_are_limited(on) -> None:
    with without_session(on) as anyone:
        statuses = [anyone.post("/api/oauth/token", data={
            "grant_type": "refresh_token", "refresh_token": "hfr_nope", "client_id": "x",
        }).status_code for _ in range(22)]
    assert statuses[0] == 400 and statuses[-1] == 429


def test_a_valid_refresh_or_code_is_answered_while_refusals_are_limited(on) -> None:
    client_id, tokens = connect(on)
    code = code_of(decide(on, ticket_of(consent(on, client_id))))
    with without_session(on) as anyone:
        for _ in range(25):
            anyone.post("/api/oauth/token", data={
                "grant_type": "refresh_token", "refresh_token": "hfr_nope", "client_id": "x"})
    assert refresh(on, client_id, tokens["refresh_token"]).status_code == 200
    assert exchange(on, client_id, code).status_code == 200


# --- refresh --------------------------------------------------------------------------------


def test_refresh_rotates_and_the_old_tokens_stop(on) -> None:
    client_id, first = connect(on)
    out = refresh(on, client_id, first["refresh_token"], resource=RESOURCE)
    assert out.status_code == 200, out.text
    second = out.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert second["access_token"] != first["access_token"]
    assert rpc(on, second["access_token"]).status_code == 200
    assert rpc(on, first["access_token"]).status_code == 401


def test_a_refresh_token_used_twice_ends_the_grant_and_says_so(on) -> None:
    client_id, first = connect(on)
    second = refresh(on, client_id, first["refresh_token"]).json()
    stolen = refresh(on, client_id, first["refresh_token"])
    assert stolen.status_code == 400 and stolen.json()["error"] == "invalid_grant"
    assert rpc(on, second["access_token"]).status_code == 401
    assert refresh(on, client_id, second["refresh_token"]).status_code == 400
    assert on.get("/api/automation/keys").json()["assistants"] == []
    sentences = [i["sentence"] for i in on.get("/api/activity").json()["items"]]
    assert any("was disconnected: one of its sign-in tokens was used twice" in s for s in sentences)


def test_two_refreshes_at_once_never_both_succeed(on, app) -> None:
    from concurrent.futures import ThreadPoolExecutor

    client_id, tokens = connect(on)
    grants = app.state.ctx.oauth.grants

    def go(_):
        return grants.refresh(tokens["refresh_token"], client_id, RESOURCE)[0]

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = sorted(pool.map(go, range(8)))
    # One trade; every other presentation is a reuse, which ends the grant.
    assert outcomes.count("ok") == 1 and set(outcomes) <= {"ok", "reused", "invalid"}
    assert "reused" in outcomes
    assert on.get("/api/automation/keys").json()["assistants"] == []


@pytest.mark.parametrize("empty", ["", " ", "  \t "])
def test_an_empty_scope_at_refresh_is_refused(on, empty) -> None:
    """`scope=` with nothing in it is neither "everything granted" nor a token
    for nothing: invalid_scope, and the refresh token is not spent."""
    client_id, tokens = connect(on, scopes=("read", "lists"))
    out = refresh(on, client_id, tokens["refresh_token"], scope=empty)
    assert out.status_code == 400 and out.json()["error"] == "invalid_scope"
    assert "access_token" not in out.json()
    # The old access token still works, and the refresh token was not used up.
    assert rpc(on, tokens["access_token"]).status_code == 200
    again = refresh(on, client_id, tokens["refresh_token"])
    assert again.status_code == 200 and again.json()["scope"] == "read lists"


def test_the_store_refuses_an_empty_scope_list_too(on, app) -> None:
    client_id, tokens = connect(on, scopes=("read", "lists"))
    outcome, grant, made = app.state.ctx.oauth.grants.refresh(
        tokens["refresh_token"], client_id, RESOURCE, []
    )
    assert outcome == "scope" and grant is not None and made is None


def test_refresh_is_bound_to_its_client_and_cannot_widen_scopes(on) -> None:
    client_id, first = connect(on, scopes=("read", "lists"))
    other = register(on, name="Another")
    assert refresh(on, other, first["refresh_token"]).json()["error"] == "invalid_grant"
    wider = refresh(on, client_id, first["refresh_token"], scope="read lists delete")
    assert wider.status_code == 400 and wider.json()["error"] == "invalid_scope"
    # Neither refusal spent the token; fewer scopes is allowed.
    narrower = refresh(on, client_id, first["refresh_token"], scope="read")
    assert narrower.status_code == 200 and narrower.json()["scope"] == "read"
    listed = rpc(on, narrower.json()["access_token"],
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}).json()
    assert "add_note" not in {tool["name"] for tool in listed["result"]["tools"]}


def test_an_access_token_lasts_an_hour_and_an_unused_grant_lapses(on, monkeypatch) -> None:
    client_id, tokens = connect(on)
    real = oauth_grants._now
    monkeypatch.setattr(oauth_grants, "_now", lambda: real() + oauth_grants.ACCESS_SECONDS + 1)
    expired = rpc(on, tokens["access_token"])
    assert expired.status_code == 401 and "invalid_token" in expired.headers["www-authenticate"]
    assert refresh(on, client_id, tokens["refresh_token"]).status_code == 200
    monkeypatch.setattr(oauth_grants, "_now", lambda: real() + 2 * oauth_grants.REFRESH_SECONDS)
    assert on.get("/api/automation/keys").json()["assistants"] == []


# --- the address a token is for --------------------------------------------------------------


def test_a_token_issued_at_one_address_is_refused_at_another(on) -> None:
    _client, tokens = connect(on)
    assert rpc(on, tokens["access_token"]).status_code == 200
    assert rpc(on, tokens["access_token"], Host="192.168.77.5:8080").status_code == 401


# --- the admin ------------------------------------------------------------------------------


def test_the_admin_disconnects_an_assistant(on) -> None:
    client_id, tokens = connect(on)
    (assistant,) = on.get("/api/automation/keys").json()["assistants"]
    with without_session(on) as anyone:
        gone = anyone.delete(f"/api/automation/assistants/{assistant['id']}")
        assert gone.status_code in (401, 403)
    assert on.delete(f"/api/automation/assistants/{assistant['id']}").json() == {"ok": True}
    assert on.delete(f"/api/automation/assistants/{assistant['id']}").status_code == 404
    assert rpc(on, tokens["access_token"]).status_code == 401
    assert refresh(on, client_id, tokens["refresh_token"]).status_code == 400
    sentences = [i["sentence"] for i in on.get("/api/activity").json()["items"]]
    assert any("disconnected the assistant “Desk assistant”" in s for s in sentences)


def test_a_grant_stops_when_its_approver_is_no_longer_an_admin(on, app) -> None:
    client_id, tokens = connect(on)
    users = app.state.ctx.users
    admin = users.get("admin")
    users.save(replace(admin, role="viewer"))
    try:
        assert rpc(on, tokens["access_token"]).status_code == 401
    finally:
        users.save(admin)
    # An admin again: what was approved before does not come back.
    assert rpc(on, tokens["access_token"]).status_code == 401
    assert refresh(on, client_id, tokens["refresh_token"]).status_code == 400
    assert on.get("/api/automation/keys").json()["assistants"] == []
    sentences = [i["sentence"] for i in on.get("/api/activity").json()["items"]]
    assert any("the admin who approved it is no longer one" in s for s in sentences)


def test_sign_out_everywhere_disconnects_the_assistants_that_person_approved(on, app) -> None:
    """Signing out everywhere takes back every say-so the person gave: their
    browsers, and the assistants they approved. Somebody else's stay."""
    users = app.state.ctx.users
    users.create("second", "Second", "another-long-password")
    grants = app.state.ctx.oauth.grants
    client_id, mine = connect(on)
    (first,) = grants.list()
    _, theirs = connect(on)
    other = next(g for g in grants.list() if g.id != first.id)
    grants._col.put(other.id, {**other.to_record(), "user_id": "second"})
    assert rpc(on, mine["access_token"]).status_code == 200

    assert on.post("/api/auth/logout-everywhere").status_code == 200

    assert rpc(on, mine["access_token"]).status_code == 401
    assert refresh(on, client_id, mine["refresh_token"]).status_code == 400
    assert [g.user_id for g in grants.list()] == ["second"]
    assert rpc(on, theirs["access_token"]).status_code == 200
    said = [e for e in app.state.ctx.audit.tail(50)
            if e.get("action") == "assistant.signed_out_everywhere"]
    assert len(said) == 1 and said[0]["detail"]["name"] == "Desk assistant"


def test_a_plain_sign_out_leaves_the_assistants_connected(on) -> None:
    _, tokens = connect(on)
    assert on.post("/api/auth/logout").status_code == 200
    assert rpc(on, tokens["access_token"]).status_code == 200


def test_a_deleted_approvers_grants_go_with_the_account(on, app) -> None:
    users = app.state.ctx.users
    users.create("second", "Second", "another-long-password")
    client_id, tokens = connect(on)
    grants = app.state.ctx.oauth.grants
    (grant,) = grants.list()
    grants._col.put(grant.id, {**grant.to_record(), "user_id": "second"})
    assert rpc(on, tokens["access_token"]).status_code == 200
    users.delete("second")
    assert grants.list() == []
    assert rpc(on, tokens["access_token"]).status_code == 401


def test_switching_assistants_off_stops_a_connected_one(on) -> None:
    client_id, tokens = connect(on)
    on.put("/api/features/ai_assistants", json={"enabled": False})
    off = rpc(on, tokens["access_token"])
    assert off.status_code == 401 and off.headers["www-authenticate"] == "Bearer"
    assert refresh(on, client_id, tokens["refresh_token"]).status_code == 404
    # On again: the same assistant, still connected.
    on.put("/api/features/ai_assistants", json={"enabled": True})
    assert rpc(on, tokens["access_token"]).status_code == 200


# --- client id metadata documents -----------------------------------------------------------


def document(**change) -> dict:
    doc = {
        "client_id": DOC_URL, "client_name": "Published assistant",
        "redirect_uris": [REDIRECT, "https://client.example.test/cb"],
        "grant_types": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_method": "none",
    }
    doc.update(change)
    return doc


@pytest.fixture
def website(on, app, monkeypatch):
    """A client's website, answered here; names resolve from a table."""
    site = {"document": document(), "status": 200, "headers": {}, "requests": [], "raw": None,
            "addresses": {"client.example.test": [PUBLIC], "inside.example.test": ["192.168.77.9"],
                          "split.example.test": [PUBLIC, "10.0.0.5"]}}

    async def resolve(host: str, port: int) -> list[str]:
        if host not in site["addresses"]:
            raise OSError("no such name")
        return list(site["addresses"][host])

    def handler(request: httpx.Request) -> httpx.Response:
        site["requests"].append(request)
        if site["raw"] is not None:
            return httpx.Response(site["status"], content=site["raw"], headers=site["headers"])
        return httpx.Response(site["status"], json=site["document"], headers=site["headers"])

    monkeypatch.setattr(ics, "_resolve", resolve)
    app.state.ctx.oauth.clients.transport = httpx.MockTransport(handler)
    return site


def test_a_metadata_document_client_connects(on, website) -> None:
    page = consent(on, DOC_URL)
    assert page.status_code == 200, page.text
    assert "Published assistant" in page.text and "client.example.test" in page.text
    (asked,) = website["requests"]
    # Sent to the checked address, under the client's own name, with no cookie.
    assert asked.url.host == PUBLIC and asked.headers["host"] == "client.example.test"
    assert "cookie" not in asked.headers and "authorization" not in asked.headers
    code = code_of(decide(on, ticket_of(page)))
    tokens = exchange(on, DOC_URL, code)
    assert tokens.status_code == 200, tokens.text
    assert rpc(on, tokens.json()["access_token"]).status_code == 200
    (assistant,) = on.get("/api/automation/keys").json()["assistants"]
    assert assistant["client_kind"] == "metadata" and assistant["client_id"] == DOC_URL
    # The document is kept for a while: the second visit fetches nothing.
    assert consent(on, DOC_URL).status_code == 200
    assert len(website["requests"]) == 1


def test_nothing_is_fetched_for_somebody_who_is_not_signed_in(on, website) -> None:
    url, params = authorize_url(DOC_URL)
    with without_session(on) as anyone:
        assert anyone.get(url, params=params, follow_redirects=False).status_code == 303
    assert website["requests"] == []


@pytest.mark.parametrize("client_id", [
    "http://client.example.test/oauth/client.json",      # not https
    "https://client.example.test",                       # no path
    "https://client.example.test/",
    "https://client.example.test/a/../client.json",
    "https://user@client.example.test/client.json",
    "https://client.example.test/client.json#x",
])
def test_a_client_id_that_is_no_document_address_is_refused_unfetched(
    on, website, client_id
) -> None:
    assert consent(on, client_id).status_code == 400
    assert website["requests"] == []


@pytest.mark.parametrize("client_id", [
    "https://inside.example.test/client.json",           # a private address
    "https://split.example.test/client.json",            # one public, one private: refused whole
    "https://192.168.77.9/client.json",
    "https://127.0.0.1/client.json",
    "https://[::1]/client.json",
    "https://169.254.169.254/latest/meta-data",
    "https://nowhere.example.test/client.json",
])
def test_private_and_unknown_addresses_are_never_fetched(on, website, client_id) -> None:
    website["addresses"].update({"192.168.77.9": ["192.168.77.9"], "127.0.0.1": ["127.0.0.1"],
                                 "::1": ["::1"], "169.254.169.254": ["169.254.169.254"]})
    assert consent(on, client_id).status_code == 400
    assert website["requests"] == []


@pytest.mark.parametrize("change,raw,status,headers", [
    ({"client_id": "https://client.example.test/other.json"}, None, 200, {}),
    ({"client_name": ""}, None, 200, {}),
    ({"redirect_uris": []}, None, 200, {}),
    ({"redirect_uris": ["myapp://cb", "http://example.com/cb"]}, None, 200, {}),
    ({"token_endpoint_auth_method": "client_secret_basic"}, None, 200, {}),
    ({"client_secret": "s"}, None, 200, {}),
    ({"grant_types": ["implicit"]}, None, 200, {}),
    ({}, b"not json", 200, {}),
    ({}, b"[1]", 200, {}),
    ({}, b" " * (oauth.MAX_DOCUMENT_BYTES + 1), 200, {}),
    ({}, None, 404, {}),
    ({}, None, 302, {"Location": "https://client.example.test/elsewhere.json"}),
])
def test_a_bad_document_is_refused(on, website, change, raw, status, headers) -> None:
    website.update(document=document(**change), raw=raw, status=status, headers=headers)
    page = consent(on, DOC_URL)
    assert page.status_code == 400 and "location" not in page.headers
    # A redirect was not followed, and a refusal is not asked for again at once.
    assert consent(on, DOC_URL).status_code == 400
    assert len(website["requests"]) == 1


def test_a_compressed_document_is_not_unpacked(on, website) -> None:
    import gzip

    # A few hundred bytes that would unpack to megabytes.
    bomb = gzip.compress(b" " * (8 * 1024 * 1024))
    assert len(bomb) < oauth.MAX_DOCUMENT_BYTES
    website.update(raw=bomb, headers={"Content-Encoding": "gzip"})
    assert consent(on, DOC_URL).status_code == 400
    (asked,) = website["requests"]
    assert asked.headers["accept-encoding"] == "identity"


def test_a_document_nested_too_deep_is_refused_and_not_asked_for_again(on, website) -> None:
    website.update(raw=b"[" * 5000 + b"]" * 5000)
    assert consent(on, DOC_URL).status_code == 400
    assert consent(on, DOC_URL).status_code == 400
    assert len(website["requests"]) == 1


@pytest.mark.parametrize("client_id", [
    "https://\u0441lient.example.test/oauth/client.json",  # a Cyrillic letter in the host
    "https://client.example.test/oauth/cl\u00efent.json",
])
def test_a_client_id_in_another_script_is_refused_unfetched(on, website, client_id) -> None:
    assert consent(on, client_id).status_code == 400
    assert website["requests"] == []


def test_a_document_redirect_address_must_be_listed(on, website) -> None:
    assert consent(on, DOC_URL, redirect_uri="https://evil.example.com/cb").status_code == 400
    assert consent(on, DOC_URL, redirect_uri="https://client.example.test/cb").status_code == 200


# --- the rules by themselves ----------------------------------------------------------------


def test_redirect_matching() -> None:
    known = ("http://localhost/cb", "http://[::1]/cb", "https://app.example.com/cb")
    assert oauth.redirect_matches(known, "http://localhost:40123/cb")
    assert oauth.redirect_matches(known, "http://[::1]:40123/cb")
    assert oauth.redirect_matches(known, "https://app.example.com/cb")
    assert not oauth.redirect_matches(known, "http://127.0.0.1:40123/cb")
    assert not oauth.redirect_matches(known, "https://localhost:40123/cb")
    assert not oauth.redirect_matches(known, "https://app.example.com:444/cb")
    assert not oauth.redirect_matches(known, "https://APP.example.com/cb")
    assert not oauth.redirect_matches(known, "http://localhost:40123/cb#x")
    assert not oauth.redirect_matches(known, "http://localhost:40123\\@evil.example.com/cb")
    assert not oauth.redirect_matches(known, None)


def test_with_params_keeps_the_clients_own_query() -> None:
    assert oauth.with_params("https://a.example.com/cb?x=1", {"code": "c d", "state": "s"}) == (
        "https://a.example.com/cb?x=1&code=c+d&state=s"
    )


def test_pkce() -> None:
    assert oauth.pkce_matches(CHALLENGE, VERIFIER)
    assert not oauth.pkce_matches(CHALLENGE, VERIFIER[:-1] + "w")
    assert not oauth.pkce_matches(CHALLENGE, "short")
    assert not oauth.pkce_matches(CHALLENGE, None)
    assert not oauth.valid_challenge("plain-text-challenge")


# --- more access on top of a grant (incremental consent, #239) ---------------------------


def test_asking_for_more_shows_only_what_is_new_and_adds_to_the_same_grant(on) -> None:
    client_id, first = connect(on, scopes=("read",))
    page = consent(on, client_id, scope="read boards")
    assert page.status_code == 200, page.text
    # Only the new scope is offered, ticked; what it holds is said, not asked again.
    assert re.findall(r'name="scope" value="([^"]+)"', page.text) == ["boards"]
    assert "Already allowed" in page.text and "What is new" in page.text
    code = code_of(decide(on, ticket_of(page), scopes=("boards",)))
    more = exchange(on, client_id, code)
    assert more.status_code == 200, more.text
    assert more.json()["scope"] == "read boards"
    # The same assistant, not a second one; its old tokens are replaced.
    assert len(on.get("/api/automation/keys").json()["assistants"]) == 1
    assert rpc(on, first["access_token"], {"jsonrpc": "2.0", "id": 2, "method": "ping"}
               ).status_code == 401
    assert rpc(on, more.json()["access_token"], {"jsonrpc": "2.0", "id": 2, "method": "ping"}
               ).status_code == 200
    assert refresh(on, client_id, more.json()["refresh_token"]).json()["scope"] == "read boards"


def test_more_access_cannot_add_what_was_not_asked_and_denying_changes_nothing(on) -> None:
    client_id, _ = connect(on, scopes=("read",))
    ticket = ticket_of(consent(on, client_id, scope="read boards"))
    code = code_of(decide(on, ticket, scopes=("boards", "delete", "tv")))
    assert exchange(on, client_id, code).json()["scope"] == "read boards"
    ticket = ticket_of(consent(on, client_id, scope="read boards rules"))
    back = decide(on, ticket, decision="deny", scopes=("rules",))
    assert parse_qs(urlsplit(back.headers["location"]).query)["error"] == ["access_denied"]
    (assistant,) = on.get("/api/automation/keys").json()["assistants"]
    assert assistant["scopes"] == ["read", "boards"]


def test_more_access_for_a_grant_that_is_gone_gives_nothing(on) -> None:
    client_id, first = connect(on, scopes=("read",))
    ticket = ticket_of(consent(on, client_id, scope="read boards"))
    (assistant,) = on.get("/api/automation/keys").json()["assistants"]
    assert on.delete(f"/api/automation/assistants/{assistant['id']}").status_code == 200
    back = decide(on, ticket, scopes=("boards",))
    assert back.status_code == 400 and "ran out" in back.text
    assert on.get("/api/automation/keys").json()["assistants"] == []


def test_a_tool_the_scopes_do_not_cover_is_403_insufficient_scope(on) -> None:
    _client_id, tokens = connect(on, scopes=("read",))
    call = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": "add_list_item", "arguments": {}}}
    out = rpc(on, tokens["access_token"], call)
    assert out.status_code == 403, out.text
    challenge = out.headers["www-authenticate"]
    assert 'error="insufficient_scope"' in challenge
    assert 'scope="read lists"' in challenge
    assert "resource_metadata=" in challenge
    body = out.json()
    assert body["id"] == 7 and body["error"]["data"] == {
        "error": "insufficient_scope", "scope": "lists"}
    assert "request_access" in body["error"]["message"]
    # A tool that does not exist, and one that needs nothing, are not this.
    nothing = {**call, "params": {"name": "no_such_tool", "arguments": {}}}
    assert rpc(on, tokens["access_token"], nothing).status_code == 200
    mine = {**call, "params": {"name": "get_my_access", "arguments": {}}}
    assert rpc(on, tokens["access_token"], mine).status_code == 200
