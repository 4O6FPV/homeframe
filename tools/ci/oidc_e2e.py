"""Signing out, both directions, against real identity providers (#239, from #159).

Run by scripts/oidc-providers.sh inside the Homeframe image, on a Docker
network of its own with the providers' own images beside it. Nothing here is a
double: the provider is the real server, and Homeframe is this branch's server
(`create_app`, served by uvicorn in this process) on its own name.

Each provider, scripted end to end, with plain HTTP clients standing in for
two browsers (each its own cookie jar):

1. **Sign in** through the provider (its own login form, or its flow API).
2. **Homeframe-initiated sign-out** (RP-initiated logout): Homeframe's sign-out
   sends the browser to the provider's `end_session_endpoint` with the hint;
   the provider sends it back to `/login`, and its own session is over (the
   next sign-in asks for the password again).
3. **Back-channel logout**: two sessions; the provider's admin ends one; the
   provider posts a logout token; that session, and the AI assistant approved
   in it, end; the other session and its assistant stay.
4. **Front-channel logout**: two sessions; one signs out at the provider
   directly; the provider's sign-out page names Homeframe's front-channel
   address in an iframe, which is loaded as the browser would; that session
   and its assistant end, the other stays, and the page may be framed by the
   provider's origin alone.

What a provider cannot do is said, not failed: a step it has no feature for
is reported `n/a` with the reason. Prints one line per check, then
`OIDC-E2E <provider> PASS|FAIL`; exits nonzero on any failure.

    python3 -I tools/ci/oidc_e2e.py keycloak authentik
    (OIDC_E2E_KEYCLOAK_PASSWORD and OIDC_E2E_AUTHENTIK_TOKEN: the providers'
    admin secrets, made up per run by the script)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx

HF_HOST = "homeframe.oidc.internal"
HF = f"http://{HF_HOST}:8080"
CALLBACK = HF + "/api/auth/oidc/callback"
BACKCHANNEL = HF + "/api/auth/oidc/backchannel-logout"
FRONTCHANNEL = HF + "/api/auth/oidc/frontchannel-logout"
POST_LOGOUT = HF + "/login"
CLIENT_ID = "homeframe"
PERSON = "alex"
ASSISTANT_REDIRECT = "http://127.0.0.1:53211/callback"
INIT = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "oidc-e2e", "version": "1"}},
}


class Failed(Exception):
    pass


@dataclass
class Report:
    provider: str
    lines: list[tuple[str, str, str]] = field(default_factory=list)

    def ok(self, name: str, note: str = "") -> None:
        self.lines.append(("ok", name, note))
        print(f"  ok   {name}{'  (' + note + ')' if note else ''}", flush=True)

    def na(self, name: str, why: str) -> None:
        self.lines.append(("n/a", name, why))
        print(f"  n/a  {name}  ({why})", flush=True)

    def fail(self, name: str, why: str) -> None:
        self.lines.append(("FAIL", name, why))
        print(f"  FAIL {name}  ({why})", flush=True)

    @property
    def passed(self) -> bool:
        return all(status != "FAIL" for status, _n, _w in self.lines)


def check(condition: bool, why: str) -> None:
    if not condition:
        raise Failed(why)


def browser() -> httpx.Client:
    return httpx.Client(follow_redirects=False, timeout=30.0)


def wait_until(probe: Callable[[], bool], seconds: float = 15.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if probe():
            return True
        time.sleep(0.5)
    return probe()


def ready(url: str, seconds: float, headers: dict[str, str] | None = None) -> None:
    """Wait for a provider that is still starting (a minute or two)."""
    started = time.monotonic()

    def up() -> bool:
        try:
            return httpx.get(url, headers=headers, timeout=5).status_code == 200
        except httpx.HTTPError:
            return False

    check(wait_until(up, seconds), f"{urlsplit(url).netloc} did not start in {seconds:.0f} s")
    print(f"   {urlsplit(url).netloc} ready after {time.monotonic() - started:.0f} s", flush=True)


# --- Homeframe, this branch's server -------------------------------------------------


class Homeframe:
    def __init__(self) -> None:
        import uvicorn

        from homeframe.app import create_app
        from homeframe.core.settings import Settings

        self.data = Path(tempfile.mkdtemp(prefix="hf-oidc-e2e-"))
        self.app = create_app(Settings(data_dir=self.data, login_max_attempts=500))
        self.ctx = self.app.state.ctx
        self.owner_password = secrets.token_urlsafe(16)
        self.ctx.users.create("owner", "Owner", self.owner_password)
        self.server = uvicorn.Server(uvicorn.Config(
            self.app, host="0.0.0.0", port=8080, log_level="warning",  # noqa: S104 - its own network
        ))
        threading.Thread(target=self.server.run, daemon=True).start()
        check(wait_until(lambda: self._up(), 60), "Homeframe did not start")
        owner = browser()
        login = owner.post(HF + "/api/auth/login",
                           json={"username": "owner", "password": self.owner_password})
        check(login.status_code == 200, f"owner sign-in answered {login.status_code}")
        self.owner_csrf = login.json()["csrf_token"]
        out = owner.put(HF + "/api/features/ai_assistants", json={"enabled": True},
                        headers={"X-CSRF-Token": self.owner_csrf})
        check(out.status_code == 200, f"switching assistants on answered {out.status_code}")

    def _up(self) -> bool:
        try:
            return httpx.get(HF + "/healthz", timeout=2).status_code == 200
        except httpx.HTTPError:
            return False

    def configure(self, issuer: str, secret: str, *, scopes: str = "openid profile email") -> None:
        from homeframe.auth.oidc import OidcSettings

        # The person each provider signs in is made afresh: another provider's
        # account of the same name is another person.
        for user_id in self.ctx.users.list_ids():
            if user_id != "owner":
                self.ctx.users.delete(user_id)
        self.ctx.oidc.save(OidcSettings(
            enabled=True, label="e2e", issuer=issuer, client_id=CLIENT_ID, scopes=scopes,
            admin_groups=["house-admins"], rp_logout=True,
            backchannel_logout=True, frontchannel_logout=True,
        ))
        self.ctx.oidc.set_client_secret(secret)
        self.ctx.oidc_client.forget()

    def audit(self, action: str) -> list[dict[str, Any]]:
        """Oldest first (the audit log's tail is newest first)."""
        return [e for e in reversed(self.ctx.audit.tail(1000)) if e.get("action") == action]


def me(client: httpx.Client) -> str | None:
    response = client.get(HF + "/api/auth/me")
    return response.json()["user"]["id"] if response.status_code == 200 else None


def csrf_of(client: httpx.Client) -> str:
    return client.cookies.get("hadash_csrf", domain=HF_HOST) or next(
        (c.value for c in client.cookies.jar if "csrf" in c.name), ""
    )


def sign_in(client: httpx.Client, provider_login: Callable[[httpx.Client, str], str]) -> None:
    start = client.get(HF + "/api/auth/oidc/login")
    check(start.status_code == 302, f"/login answered {start.status_code}")
    back = provider_login(client, start.headers["location"])
    check(back.startswith(CALLBACK + "?"), f"the provider sent the browser to {back[:120]!r}")
    done = client.get(back)
    check(done.status_code == 303, f"the callback answered {done.status_code}")
    check("sso_error" not in done.headers.get("location", ""),
          f"the callback refused: {done.headers.get('location')}")
    check(me(client) == PERSON, "the sign-in left nobody signed in")


def follow(client: httpx.Client, url: str, *, stop: str = HF, hops: int = 15,
           method: str = "GET", data: Any = None) -> httpx.Response | str:
    """Follow redirects until one points at `stop` (returned as its address) or
    a page answers (returned)."""
    response = client.request(method, url, data=data)
    for _ in range(hops):
        if response.status_code not in (301, 302, 303, 307, 308):
            return response
        nxt = urljoin(str(response.url), response.headers["location"])
        if nxt.startswith(stop):
            return nxt
        response = client.get(nxt)
    raise Failed(f"too many redirects from {url[:80]}")


def connect_assistant(client: httpx.Client, name: str) -> str:
    """An MCP client approved in this browser's session: its access token."""
    anyone = browser()
    reg = anyone.post(HF + "/api/oauth/register", json={
        "client_name": name, "redirect_uris": [ASSISTANT_REDIRECT],
        "application_type": "native", "token_endpoint_auth_method": "none",
    })
    check(reg.status_code == 201, f"assistant registration answered {reg.status_code}")
    client_id = reg.json()["client_id"]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    resource = HF + "/api/mcp"
    page = client.get(HF + "/api/oauth/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": ASSISTANT_REDIRECT,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": "s",
        "resource": resource, "scope": "read",
    })
    found = re.search(r'name="request" value="([^"]+)"', page.text)
    check(page.status_code == 200 and found is not None,
          f"the consent page answered {page.status_code}")
    decided = client.post(HF + "/api/oauth/authorize", data={
        "request": found.group(1), "decision": "approve", "scope": ["read"], "name": name,
    }, headers={"Origin": HF})
    check(decided.status_code == 303, f"approving answered {decided.status_code}")
    code = parse_qs(urlsplit(decided.headers["location"]).query)["code"][0]
    tokens = anyone.post(HF + "/api/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "client_id": client_id,
        "redirect_uri": ASSISTANT_REDIRECT, "code_verifier": verifier, "resource": resource,
    })
    check(tokens.status_code == 200, f"the token exchange answered {tokens.status_code}")
    token = tokens.json()["access_token"]
    check(assistant_works(token), "a new assistant could not reach the MCP server")
    return token


def assistant_works(token: str) -> bool:
    out = httpx.post(HF + "/api/mcp", content=json.dumps(INIT), timeout=15, headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {token}",
    })
    return out.status_code == 200


def frame_ancestors(response: httpx.Response) -> str:
    policy = response.headers.get("content-security-policy", "")
    found = re.search(r"frame-ancestors ([^;]+)", policy)
    return found.group(1).strip() if found else ""


def form_of(page: str, marker: str) -> tuple[str, dict[str, str]] | None:
    """The first <form> whose tag holds `marker`: its action and its inputs."""
    for match in re.finditer(r"<form\b([^>]*)>(.*?)</form>", page, re.S | re.I):
        tag, body = match.group(1), match.group(2)
        if marker not in tag and marker not in body:
            continue
        action = re.search(r'action="([^"]*)"', tag)
        fields: dict[str, str] = {}
        for inp in re.finditer(r"<(?:input|button)\b([^>]*)>", body, re.I):
            name = re.search(r'name="([^"]*)"', inp.group(1))
            value = re.search(r'value="([^"]*)"', inp.group(1))
            if name:
                fields[html.unescape(name.group(1))] = html.unescape(value.group(1) if value else "")
        return html.unescape(action.group(1)) if action else "", fields
    return None


# --- the scenarios every provider runs ------------------------------------------------


@dataclass
class Provider:
    name: str
    issuer: str
    login: Callable[[httpx.Client, str], str]
    #: Asks for the password again: the provider's own session is over.
    asks_again: Callable[[httpx.Client], bool]
    #: The provider ends the session of the browser that signed in first (its
    #: admin, or the person signing out there), given that browser.
    end_first_session: Callable[[httpx.Client], None] | None = None
    #: Front-channel on (and back-channel off) for the client, at the provider.
    use_frontchannel: Callable[[], None] | None = None
    #: The browser signs out at the provider directly: the addresses its
    #: sign-out page frames.
    sign_out_there: Callable[[httpx.Client], list[str]] | None = None
    #: A page of the provider's that a script would carry on from (Authentik's
    #: flows): carried on, to where it sends the browser.
    carry_on: Callable[[httpx.Client, httpx.Response], str] | None = None
    scopes: str = "openid profile email"
    secret: str = ""
    #: The person's password at the provider, for the real browser (Keycloak).
    password: str = ""
    why_no_backchannel: str = ""
    why_no_frontchannel: str = ""


def run(provider: Provider, hf: Homeframe) -> Report:
    report = Report(provider.name)
    print(f"== {provider.name}: {provider.issuer}", flush=True)
    hf.configure(provider.issuer, provider.secret, scopes=provider.scopes)

    def step(name: str, body: Callable[[], str | None]) -> None:
        try:
            note = body()
            report.ok(name, note or "")
        except Failed as exc:
            report.fail(name, str(exc))
        except Exception as exc:  # noqa: BLE001 - a broken step is a failed check
            report.fail(name, f"{type(exc).__name__}: {exc}")

    def discovery() -> str:
        test = browser()
        test.post(HF + "/api/auth/login",
                  json={"username": "owner", "password": hf.owner_password})
        answer = test.post(HF + "/api/setup/oidc/test", json={},
                           headers={"X-CSRF-Token": csrf_of(test)}).json()
        check(answer.get("ok") is True, f"Test answered {answer}")
        return "logout: " + json.dumps(answer.get("logout"), sort_keys=True)

    step("discovery and keys (the settings page's Test)", discovery)

    def rp_logout() -> str:
        one = browser()
        sign_in(one, provider.login)
        out = one.post(HF + "/api/auth/logout", headers={"X-CSRF-Token": csrf_of(one)})
        check(out.status_code == 200, f"sign-out answered {out.status_code}")
        onward = out.json().get("redirect")
        check(bool(onward), "sign-out sent the browser nowhere")
        check(me(one) is None, "Homeframe's own session did not end")
        landed = follow(one, onward)
        if not isinstance(landed, str) and provider.carry_on is not None:
            landed = provider.carry_on(one, landed)
        check(landed == POST_LOGOUT,
              f"the provider did not send the browser back to /login: {str(landed)[:160]}")
        check(provider.asks_again(one), "the provider's own session did not end")
        return f"via {urlsplit(onward).path}"

    step("Homeframe-initiated sign-out ends the provider's session (RP-initiated)", rp_logout)

    def backchannel() -> str:
        before = len(hf.audit("oidc.backchannel_logout"))
        first, second = browser(), browser()
        sign_in(first, provider.login)
        time.sleep(1.5)  # so the provider's sessions start apart
        sign_in(second, provider.login)
        mine, theirs = connect_assistant(first, "e2e first"), connect_assistant(second, "e2e second")
        assert provider.end_first_session is not None
        provider.end_first_session(first)
        check(wait_until(lambda: me(first) is None, 45), "the ended session is still signed in")
        check(me(second) == PERSON, "the other session ended too")
        check(not assistant_works(mine), "the assistant approved in the ended session still works")
        check(assistant_works(theirs), "the other session's assistant was disconnected")
        entries = hf.audit("oidc.backchannel_logout")[before:]
        check(bool(entries) and all(e["detail"]["scope"] == "session" for e in entries),
              f"audit: {entries}")
        check(sum(e["detail"]["assistants"] for e in entries) == 1, f"audit: {entries}")
        return f"{len(entries)} logout token(s), each for one session"

    if provider.end_first_session is None:
        report.na("provider-initiated back-channel logout", provider.why_no_backchannel)
    else:
        step("provider-initiated back-channel logout ends that session and its assistant",
             backchannel)

    def frontchannel() -> str:
        assert provider.use_frontchannel is not None and provider.sign_out_there is not None
        provider.use_frontchannel()
        before = len(hf.audit("oidc.frontchannel_logout"))
        first, second = browser(), browser()
        sign_in(first, provider.login)
        time.sleep(1.5)
        sign_in(second, provider.login)
        mine, theirs = connect_assistant(first, "e2e front 1"), connect_assistant(second, "e2e front 2")
        frames = provider.sign_out_there(first)
        ours = [src for src in frames if src.startswith(FRONTCHANNEL)]
        check(len(ours) == 1, f"the sign-out page framed {frames or 'nothing'}")
        query = parse_qs(urlsplit(ours[0]).query)
        check(set(query) >= {"iss", "sid"}, f"the frame names {sorted(query)}")
        check(query["iss"] == [provider.issuer], f"iss {query['iss']} is not the issuer")
        # Loaded as a browser loads it: this browser's cookies go along (the
        # provider's name and Homeframe's share a site here).
        loaded = first.get(ours[0], headers={"Sec-Fetch-Dest": "iframe"})
        check(loaded.status_code == 200, f"the frame answered {loaded.status_code}")
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(provider.issuer))
        check(frame_ancestors(loaded) == origin,
              f"frame-ancestors is {frame_ancestors(loaded)!r}, not the provider's {origin}")
        check("x-frame-options" not in loaded.headers, "X-Frame-Options would refuse the frame")
        check("no-store" in loaded.headers.get("cache-control", ""), "the frame may be cached")
        check(me(first) is None, "the session named is still signed in")
        check(me(second) == PERSON, "the other session ended too")
        check(not assistant_works(mine), "the assistant approved in the ended session still works")
        check(assistant_works(theirs), "the other session's assistant was disconnected")
        login = browser().get(HF + "/login")
        check(frame_ancestors(login) == "'none'", "the sign-in page became framable")
        replay = browser().get(ours[0])
        check(replay.status_code == 200 and me(second) == PERSON, "a replay changed something")
        entries = hf.audit("oidc.frontchannel_logout")[before:]
        check(len(entries) == 1, f"audit: {entries}")
        return f"sid {len(query['sid'][0])} characters, frame-ancestors {origin}"

    if provider.use_frontchannel is None:
        report.na("provider-initiated front-channel logout", provider.why_no_frontchannel)
    else:
        step("provider-initiated front-channel logout ends that session and its assistant",
             frontchannel)

    def real_browser() -> str:
        """Chromium, in its own container (tools/ci/oidc_browser.py), signs in
        and signs out on the provider's own page, which frames Homeframe's
        front-channel address; and a page on another origin tries to frame it."""
        handoff = Path(os.environ["OIDC_E2E_HANDOFF"])
        (handoff / "ready.json").write_text(json.dumps({
            "hf": HF, "issuer": provider.issuer, "client_id": CLIENT_ID,
            "person": PERSON, "password": provider.password,
            "frontchannel": FRONTCHANNEL, "post_logout": POST_LOGOUT,
        }))
        done = handoff / "done.json"
        check(wait_until(done.exists, 300), "the browser check did not answer in 300 s")
        time.sleep(0.5)
        result = json.loads(done.read_text())
        check(not result["failures"], "; ".join(result["failures"]))
        return "; ".join(result["notes"])

    if provider.password and os.environ.get("OIDC_E2E_HANDOFF") and provider.use_frontchannel:
        step("in Chromium: the provider's sign-out page frames Homeframe and ends that "
             "session; another origin may not frame it", real_browser)

    print(f"OIDC-E2E {provider.name} {'PASS' if report.passed else 'FAIL'}", flush=True)
    return report


# --- Keycloak -------------------------------------------------------------------------


def keycloak(base: str, admin_password: str) -> Provider:
    realm = "homeframe-e2e"
    issuer = f"{base}/realms/{realm}"
    password = secrets.token_urlsafe(16)
    secret = secrets.token_urlsafe(24)
    admin = httpx.Client(base_url=base, timeout=30.0)

    def token() -> None:
        got = admin.post("/realms/master/protocol/openid-connect/token", data={
            "grant_type": "password", "client_id": "admin-cli",
            "username": "admin", "password": admin_password,
        })
        check(got.status_code == 200, f"Keycloak admin token answered {got.status_code}")
        admin.headers["Authorization"] = f"Bearer {got.json()['access_token']}"

    def ok(response: httpx.Response, what: str) -> httpx.Response:
        check(response.status_code < 300, f"{what} answered {response.status_code}: "
                                          f"{response.text[:200]}")
        return response

    token()
    ok(admin.post("/admin/realms", json={"realm": realm, "enabled": True}), "realm")
    ok(admin.post(f"/admin/realms/{realm}/groups", json={"name": "house-admins"}), "group")
    group = ok(admin.get(f"/admin/realms/{realm}/groups"), "groups").json()[0]["id"]
    ok(admin.post(f"/admin/realms/{realm}/users", json={
        "username": PERSON, "enabled": True, "email": "alex@example.test", "emailVerified": True,
        "firstName": "Alex", "lastName": "Example",
        "credentials": [{"type": "password", "value": password, "temporary": False}],
    }), "user")
    user = ok(admin.get(f"/admin/realms/{realm}/users", params={"username": PERSON}),
              "users").json()[0]["id"]
    ok(admin.put(f"/admin/realms/{realm}/users/{user}/groups/{group}"), "membership")
    ok(admin.post(f"/admin/realms/{realm}/clients", json={
        "clientId": CLIENT_ID, "secret": secret, "publicClient": False,
        "standardFlowEnabled": True, "directAccessGrantsEnabled": False,
        "redirectUris": [CALLBACK], "frontchannelLogout": False,
        "attributes": {
            "post.logout.redirect.uris": POST_LOGOUT,
            "backchannel.logout.url": BACKCHANNEL,
            "backchannel.logout.session.required": "true",
            "pkce.code.challenge.method": "S256",
        },
        "protocolMappers": [{
            "name": "groups", "protocol": "openid-connect",
            "protocolMapper": "oidc-group-membership-mapper",
            "config": {"claim.name": "groups", "full.path": "false", "id.token.claim": "true",
                       "access.token.claim": "true", "userinfo.token.claim": "true"},
        }],
    }), "client")
    client_uuid = ok(admin.get(f"/admin/realms/{realm}/clients", params={"clientId": CLIENT_ID}),
                     "clients").json()[0]["id"]

    def login(client: httpx.Client, url: str) -> str:
        landed = follow(client, url)
        if isinstance(landed, str):
            return landed
        form = form_of(landed.text, "kc-form-login")
        check(form is not None, f"no Keycloak login form (HTTP {landed.status_code})")
        action, _fields = form  # type: ignore[misc]
        back = follow(client, urljoin(str(landed.url), action), method="POST",
                      data={"username": PERSON, "password": password, "credentialId": ""})
        check(isinstance(back, str), "Keycloak did not accept the password")
        return back  # type: ignore[return-value]

    def asks_again(client: httpx.Client) -> bool:
        start = client.get(HF + "/api/auth/oidc/login")
        landed = follow(client, start.headers["location"])
        return not isinstance(landed, str) and "kc-form-login" in landed.text

    def end_first_session(_browser: httpx.Client) -> None:
        # Keycloak's admin signs the session out in its console.
        token()
        sessions = ok(admin.get(f"/admin/realms/{realm}/users/{user}/sessions"),
                      "sessions").json()
        check(len(sessions) >= 2, f"Keycloak lists {len(sessions)} session(s)")
        first = min(sessions, key=lambda s: s["start"])
        ok(admin.delete(f"/admin/realms/{realm}/sessions/{first['id']}"), "ending the session")

    def use_frontchannel() -> None:
        token()
        for session in admin.get(f"/admin/realms/{realm}/users/{user}/sessions").json():
            admin.delete(f"/admin/realms/{realm}/sessions/{session['id']}")
        rep = ok(admin.get(f"/admin/realms/{realm}/clients/{client_uuid}"), "client").json()
        rep["frontchannelLogout"] = True
        rep["attributes"].update({
            "frontchannel.logout.url": FRONTCHANNEL,
            "frontchannel.logout.session.required": "true",
            "backchannel.logout.url": "",
        })
        ok(admin.put(f"/admin/realms/{realm}/clients/{client_uuid}", json=rep), "front channel")

    def sign_out_there(client: httpx.Client) -> list[str]:
        end = f"{issuer}/protocol/openid-connect/logout?" + urlencode(
            {"client_id": CLIENT_ID, "post_logout_redirect_uri": POST_LOGOUT})
        page = follow(client, end, stop="http://nowhere.invalid")
        check(not isinstance(page, str), "Keycloak's sign-out redirected away")
        form = form_of(page.text, "logout")  # type: ignore[union-attr]
        if form is not None and "frontchannel" not in page.text:  # type: ignore[union-attr]
            action, fields = form
            fields.setdefault("confirmLogout", "Logout")
            page = follow(client, urljoin(str(page.url), action),  # type: ignore[union-attr]
                          method="POST", data=fields, stop="http://nowhere.invalid")
        check(not isinstance(page, str), "Keycloak's sign-out page redirected away")
        return [html.unescape(src) for src in
                re.findall(r'<iframe[^>]*\bsrc="([^"]+)"', page.text)]  # type: ignore[union-attr]

    return Provider(
        name="keycloak", issuer=issuer, login=login, asks_again=asks_again,
        end_first_session=end_first_session, use_frontchannel=use_frontchannel,
        sign_out_there=sign_out_there, secret=secret, password=password,
    )


# --- Authentik ------------------------------------------------------------------------


class _Patient(httpx.BaseTransport):
    """Authentik answers 503 ("authentik starting") for a while after its API
    first answers, while its worker applies the built-in flows: asked again."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        self.inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        deadline = time.monotonic() + 240
        while True:
            response = self.inner.handle_request(request)
            if response.status_code != 503 or time.monotonic() > deadline:
                return response
            response.read()
            response.close()
            time.sleep(2)


def authentik(base: str, api_token: str) -> Provider:
    slug = "homeframe"
    issuer = f"{base}/application/o/{slug}/"
    password = secrets.token_urlsafe(16)
    secret = secrets.token_urlsafe(24)
    api = httpx.Client(base_url=base + "/api/v3", timeout=30.0,
                       headers={"Authorization": f"Bearer {api_token}"},
                       transport=_Patient(httpx.HTTPTransport()))

    def ok(response: httpx.Response, what: str) -> Any:
        check(response.status_code < 300, f"{what} answered {response.status_code}: "
                                          f"{response.text[:300]}")
        return response.json() if response.content else None

    def flow_pk(flow_slug: str) -> str:
        # The built-in flows are applied by the worker, a while after the API answers.
        found: list[Any] = []

        def there() -> bool:
            found[:] = ok(api.get("/flows/instances/", params={"slug": flow_slug}),
                          "flows")["results"]
            return bool(found)

        check(wait_until(there, 300), f"no flow {flow_slug}")
        return found[0]["pk"]

    authorization_flow = flow_pk("default-provider-authorization-implicit-consent")
    # The flow that signs the person out of Authentik itself, not only out of
    # the app (default-provider-invalidation-flow leaves the sign-in there).
    invalidation_flow = flow_pk("default-invalidation-flow")
    flow_pk("default-authentication-flow")
    group = ok(api.post("/core/groups/", json={"name": "house-admins"}), "group")["pk"]
    user = ok(api.post("/core/users/", json={
        "username": PERSON, "name": "Alex Example", "email": "alex@example.test",
        "is_active": True, "groups": [group], "path": "users",
    }), "user")["pk"]
    ok(api.post(f"/core/users/{user}/set_password/", json={"password": password}), "password")
    keys = ok(api.get("/crypto/certificatekeypairs/", params={"has_key": "true"}),
              "keys")["results"]
    check(bool(keys), "Authentik has no signing key")
    mappings = ok(api.get("/propertymappings/provider/scope/", params={"page_size": 500}),
                  "scopes")["results"]
    wanted = [m["pk"] for m in mappings
              if str(m.get("managed") or "").startswith("goauthentik.io/providers/oauth2/scope-")
              and m.get("scope_name") in ("openid", "profile", "email")]
    check(len(wanted) == 3, "Authentik's built-in scopes: "
          + json.dumps(sorted(str(m.get("managed")) for m in mappings)))
    body: dict[str, Any] = {
        "name": "Homeframe e2e",
        "authorization_flow": authorization_flow,
        "invalidation_flow": invalidation_flow,
        "client_type": "confidential", "client_id": CLIENT_ID, "client_secret": secret,
        "redirect_uris": [{"matching_mode": "strict", "url": CALLBACK},
                          {"matching_mode": "strict", "url": POST_LOGOUT,
                           "redirect_uri_type": "logout"}],
        "signing_key": keys[0]["pk"], "property_mappings": wanted,
        "sub_mode": "hashed_user_id", "include_claims_in_id_token": True,
        # Newer releases allow only the grant types listed (none by default).
        "grant_types": ["authorization_code", "refresh_token"],
    }
    provider = ok(api.post("/providers/oauth2/", json=body), "provider")
    ok(api.post("/core/applications/", json={
        "name": "Homeframe e2e", "slug": slug, "provider": provider["pk"],
    }), "application")
    # Whether this release can sign people out of an app at all: newer ones
    # have a logout address and method on the provider.
    logout_fields = "logout_uri" in provider and "logout_method" in provider

    def set_logout(method: str, uri: str) -> None:
        ok(api.patch(f"/providers/oauth2/{provider['pk']}/",
                     json={"logout_uri": uri, "logout_method": method}), "logout method")

    if logout_fields:
        set_logout("backchannel", BACKCHANNEL)

    seen: list[dict[str, Any]] = []

    def run_flow(client: httpx.Client, flow_url: str) -> str:
        """Authentik's flow pages are a script; its flow API is what they call.
        Every challenge is kept in `seen` (the sign-out frames are in them)."""
        parts = urlsplit(flow_url)
        flow = parts.path.rstrip("/").rsplit("/", 1)[-1]
        query = parse_qs(parts.query).get("query", [parts.query])[0] if parts.query else ""
        executor = f"{base}/api/v3/flows/executor/{flow}/?" + urlencode({"query": query})

        def csrf() -> dict[str, str]:
            token = next((c.value for c in client.cookies.jar if c.name == "authentik_csrf"), "")
            return {"X-authentik-CSRF": token} if token else {}

        got = client.get(executor, headers=csrf())
        if got.status_code in (301, 302, 303, 307):
            nxt = urljoin(executor, got.headers["location"])
            if "/api/v3/flows/executor/" not in nxt:
                return nxt
            got = client.get(nxt, headers=csrf())
        check(got.status_code == 200, f"Authentik's flow {flow} answered {got.status_code}")
        challenge = got.json()
        steps = []
        for _ in range(10):
            seen.append(challenge)
            component = str(challenge.get("component"))
            steps.append(component)
            if component == "xak-flow-redirect":
                print(f"   authentik {flow}: {' > '.join(steps)}", flush=True)
                return urljoin(base, challenge["to"])
            if component == "ak-stage-identification":
                answer: dict[str, Any] = {"component": component, "uid_field": PERSON}
                if challenge.get("password_fields"):
                    answer["password"] = password
            elif component == "ak-stage-password":
                answer = {"component": component, "password": password}
            elif component == "ak-stage-session-end":
                print(f"   authentik {flow}: {' > '.join(steps)}", flush=True)
                return ""
            elif component == "ak-stage-access-denied":
                raise Failed(f"Authentik refused: {json.dumps(challenge)[:300]}")
            elif component.startswith(("ak-stage-", "ak-provider-")):
                # Consent, the sign-out stages and the frames page: answered as
                # their page would, with nothing to fill in.
                answer = {"component": component}
            else:
                raise Failed(f"Authentik asked {component}: {json.dumps(challenge)[:300]}")
            posted = client.post(executor, json=answer, headers=csrf())
            for _hop in range(5):
                if posted.status_code not in (301, 302, 303, 307):
                    break
                # Post, then redirect to the next challenge, as its page does;
                # a redirect out of the flow API is where the flow sends the browser.
                nxt = urljoin(str(posted.url), posted.headers["location"])
                if "/api/v3/flows/executor/" not in nxt:
                    print(f"   authentik {flow}: {' > '.join(steps)} > (redirect)", flush=True)
                    return nxt
                posted = client.get(nxt, headers=csrf())
            check(posted.status_code == 200,
                  f"Authentik's {component} answered {posted.status_code}: "
                  f"{posted.headers.get('location', '')} {posted.text[:200]}")
            challenge = posted.json()
        raise Failed(f"Authentik's flow did not finish: {' > '.join(steps)}")

    def carry_on(client: httpx.Client, page: httpx.Response) -> str:
        """A sign-out flow, run once: where it sends the browser."""
        check("/if/flow/" in str(page.url), f"Authentik showed {page.url}")
        return run_flow(client, str(page.url))

    def login(client: httpx.Client, url: str) -> str:
        for _ in range(4):
            landed = follow(client, url)
            if isinstance(landed, str):
                return landed
            check("/if/flow/" in str(landed.url), f"Authentik showed {landed.url}")
            url = run_flow(client, str(landed.url))
        raise Failed("Authentik never sent the browser back")

    def asks_again(client: httpx.Client) -> bool:
        start = client.get(HF + "/api/auth/oidc/login")
        landed = follow(client, start.headers["location"])
        return not isinstance(landed, str) and "default-authentication-flow" in str(landed.url)

    def end_first_session(first: httpx.Client) -> None:
        # The person signs out at Authentik itself. (Ending the session from
        # Authentik's admin interface sent no logout token in 2026.11.)
        end = follow(first, f"{issuer}end-session/", stop="http://nowhere.invalid")
        check(not isinstance(end, str), "Authentik's sign-out redirected away")
        carry_on(first, end)  # type: ignore[arg-type]

    def use_frontchannel() -> None:
        set_logout("frontchannel", FRONTCHANNEL)

    def frames_in(value: Any) -> list[str]:
        if isinstance(value, str):
            return [value] if value.startswith(FRONTCHANNEL) else []
        if isinstance(value, dict):
            return [url for item in value.values() for url in frames_in(item)]
        if isinstance(value, list):
            return [url for item in value for url in frames_in(item)]
        return []

    def sign_out_there(client: httpx.Client) -> list[str]:
        del seen[:]
        end = follow(client, f"{issuer}end-session/", stop="http://nowhere.invalid")
        check(not isinstance(end, str), "Authentik's sign-out redirected away")
        try:
            carry_on(client, end)  # type: ignore[arg-type]
        except Failed as exc:
            print(f"   authentik sign-out: {exc}", flush=True)
        frames = frames_in(seen)
        if not frames:
            print("   authentik sign-out challenges: "
                  + json.dumps([c.get("component") for c in seen]), flush=True)
        return frames

    no_logout = "this Authentik release has no logout address on its providers"
    return Provider(
        name="authentik", issuer=issuer, login=login, asks_again=asks_again,
        end_first_session=end_first_session if logout_fields else None,
        use_frontchannel=use_frontchannel if logout_fields else None,
        sign_out_there=sign_out_there if logout_fields else None, carry_on=carry_on,
        secret=secret, why_no_backchannel=no_logout, why_no_frontchannel=no_logout,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("providers", nargs="+", choices=["keycloak", "authentik"])
    parser.add_argument("--keycloak", default="http://keycloak.oidc.internal:8080")
    parser.add_argument("--authentik", default="http://authentik.oidc.internal:9000")
    args = parser.parse_args(argv)
    # Made up per run by scripts/oidc-providers.sh, and never printed.
    kc_password = os.environ.get("OIDC_E2E_KEYCLOAK_PASSWORD", "")
    ak_token = os.environ.get("OIDC_E2E_AUTHENTIK_TOKEN", "")

    hf = Homeframe()
    passed = True
    for name in args.providers:
        try:
            if name == "keycloak":
                ready(f"{args.keycloak}/realms/master/.well-known/openid-configuration", 240)
                provider = keycloak(args.keycloak, kc_password)
            else:
                ready(f"{args.authentik}/api/v3/core/users/me/", 420,
                      headers={"Authorization": f"Bearer {ak_token}"})
                provider = authentik(args.authentik, ak_token)
        except Failed as exc:
            print(f"== {name}\n  FAIL setting the provider up  ({exc})\nOIDC-E2E {name} FAIL",
                  flush=True)
            passed = False
            continue
        passed = run(provider, hf).passed and passed
    hf.server.should_exit = True
    print("OIDC-E2E " + ("PASS" if passed else "FAIL"), flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
