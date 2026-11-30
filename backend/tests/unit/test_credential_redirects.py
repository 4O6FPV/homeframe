"""A credential header never follows a redirect to another host.

httpx strips `Authorization` off-origin but carries any other header (Plex's
X-Plex-Token, Overseerr's X-Api-Key) wherever a `Location` points. The clients
that send one follow redirects only on the same host (core/redirects.py). The
servers here are httpx.MockTransport stand-ins; "evil.example" records any
request that reaches it, and the tests prove none does.
"""

from __future__ import annotations

from http import HTTPStatus
from types import SimpleNamespace

import httpx
import pytest
from websockets.asyncio.server import serve
from websockets.exceptions import SecurityError

from homeframe.core.redirects import (
    CrossHostRedirect,
    redirect_allowed,
    same_host_connect,
    same_host_redirects,
)
from homeframe.frigate.client import FrigateClient, FrigateError
from homeframe.overseerr.client import OverseerrClient, OverseerrError
from homeframe.seasons.plex import PlexError, PlexLibrary

U = httpx.URL


# --- the rule -----------------------------------------------------------------------------

@pytest.mark.parametrize(("source", "target"), [
    ("http://plex.lan:32400/a", "http://plex.lan:32400/a/"),       # trailing slash
    ("http://plex.lan:32400/a", "https://plex.lan:32400/a"),       # upgrade, same port
    ("http://plex.lan/a", "https://plex.lan/a"),                   # upgrade, 80 -> 443
    ("http://plex.lan:80/a", "https://plex.lan:443/a"),            # same, ports spelled out
    ("https://plex.lan/a", "https://PLEX.lan:443/b"),              # host case, default port
])
def test_same_host_redirects_are_allowed(source, target):
    assert redirect_allowed(U(source), U(target))


@pytest.mark.parametrize(("source", "target"), [
    ("http://plex.lan:32400/a", "http://evil.example:32400/a"),    # another host
    ("http://plex.lan:32400/a", "https://evil.example/a"),         # another host, upgraded
    ("http://plex.lan:32400/a", "http://plex.lan:8080/a"),         # another port
    ("http://plex.lan:8080/a", "https://plex.lan/a"),              # upgrade to another port
    ("https://plex.lan/a", "http://plex.lan/a"),                   # downgrade: token in clear
    ("http://plex.lan/a", "ftp://plex.lan/a"),                     # another scheme
    ("http://plex.lan/a", "http://plex.lan.evil.example/a"),       # suffix trick
])
def test_cross_host_redirects_are_refused(source, target):
    assert not redirect_allowed(U(source), U(target))


# --- the stand-in servers -----------------------------------------------------------------

def servers(first_hop: str):
    """`origin` answers its first request with a redirect to `first_hop` (relative or
    absolute) and every later one with JSON; every request is recorded with the
    credential headers it carried."""
    seen: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        creds = {k: v for k, v in request.headers.items()
                 if k.lower() in ("x-plex-token", "x-api-key", "authorization")}
        seen.append((str(request.url), creds))
        if len(seen) == 1:
            return httpx.Response(302, headers={"Location": first_hop})
        if request.url.host == "evil.example":
            return httpx.Response(200, json={"MediaContainer": {"stolen": True}})
        return httpx.Response(200, json={"MediaContainer": {"friendlyName": "Den", "version": "1"},
                                         "version": "1.33.2", "cameras": {}})

    return handler, seen


def hosts(seen) -> list[str]:
    return [httpx.URL(url).host for url, _ in seen]


# --- the helper on a bare client -----------------------------------------------------------

async def test_hook_raises_a_request_error_before_the_next_hop():
    handler, seen = servers("http://evil.example/steal")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True,
                                 event_hooks=same_host_redirects(),
                                 headers={"X-Api-Key": "k"}) as client:
        with pytest.raises(CrossHostRedirect) as caught:
            await client.get("http://media.lan/api")
    assert isinstance(caught.value, httpx.HTTPError)
    assert "evil.example" in str(caught.value)
    assert hosts(seen) == ["media.lan"]


async def test_hook_refuses_a_scheme_relative_location():
    handler, seen = servers("//evil.example/steal")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True,
                                 event_hooks=same_host_redirects()) as client:
        with pytest.raises(CrossHostRedirect):
            await client.get("http://media.lan/api")
    assert hosts(seen) == ["media.lan"]


@pytest.mark.parametrize("location", [
    "http:/steal",          # a scheme and no host: httpx sends it to port 80, not 32400
    "http://xn--x/steal",   # an IDNA host httpx cannot read
])
async def test_hook_refuses_a_location_that_lands_elsewhere(location):
    handler, seen = servers(location)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True,
                                 event_hooks=same_host_redirects()) as client:
        with pytest.raises(CrossHostRedirect):
            await client.get("http://plex.lan:32400/api")
    assert hosts(seen) == ["plex.lan"]


async def test_a_client_not_following_still_refuses_a_cross_host_redirect():
    handler, seen = servers("http://evil.example/steal")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler),
                                 event_hooks=same_host_redirects()) as client:
        with pytest.raises(CrossHostRedirect):
            await client.get("http://media.lan/api")
    assert hosts(seen) == ["media.lan"]


async def test_a_client_not_following_gets_a_same_host_redirect_back():
    handler, seen = servers("/ignored")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler),
                                 event_hooks=same_host_redirects()) as client:
        response = await client.get("http://media.lan/api")
    assert response.status_code == 302
    assert hosts(seen) == ["media.lan"]


# --- Plex (X-Plex-Token) ----------------------------------------------------------------------

def plex(handler) -> PlexLibrary:
    return PlexLibrary(lambda: "http://plex.lan:32400", lambda: "secret-token",
                       transport=httpx.MockTransport(handler))


async def test_plex_does_not_follow_a_redirect_to_another_host():
    handler, seen = servers("https://evil.example/steal")
    with pytest.raises(PlexError) as caught:
        await plex(handler).identity()
    assert caught.value.code == "unreachable"
    assert hosts(seen) == ["plex.lan"]


@pytest.mark.parametrize("location", ["/identity/", "https://plex.lan:32400/"])
async def test_plex_follows_a_same_host_redirect_with_its_token(location):
    handler, seen = servers(location)
    assert await plex(handler).identity() == {"name": "Den", "version": "1"}
    assert hosts(seen) == ["plex.lan", "plex.lan"]
    assert seen[1][1]["x-plex-token"] == "secret-token"
    if location.startswith("https"):
        followed = httpx.URL(seen[1][0])
        assert (followed.scheme, followed.host, followed.port) == ("https", "plex.lan", 32400)


# --- Overseerr (X-Api-Key) and Frigate (basic auth) ------------------------------------

@pytest.fixture
def mock_transport(monkeypatch):
    """Every httpx.AsyncClient made while the test runs answers from `handler`."""
    def install(handler):
        real = httpx.AsyncClient
        monkeypatch.setattr(httpx, "AsyncClient",
                            lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return install


def overseerr() -> OverseerrClient:
    config = SimpleNamespace(get=lambda: SimpleNamespace(base_url="http://overseerr.lan:5055"),
                             get_api_key=lambda: "api-key")
    return OverseerrClient(config)  # type: ignore[arg-type]


def frigate() -> FrigateClient:
    config = SimpleNamespace(get=lambda: SimpleNamespace(base_url="http://frigate.lan:5000"),
                             credentials=lambda: ("admin", "pw"))
    return FrigateClient(config)  # type: ignore[arg-type]


async def test_overseerr_does_not_follow_a_redirect_to_another_host(mock_transport):
    handler, seen = servers("http://evil.example:5055/api/v1/status")
    mock_transport(handler)
    with pytest.raises(OverseerrError) as caught:
        await overseerr()._request("GET", "/api/v1/status")
    assert caught.value.code == "unreachable"
    assert hosts(seen) == ["overseerr.lan"]


async def test_overseerr_follows_a_same_host_redirect_with_its_key(mock_transport):
    handler, seen = servers("/api/v1/status/")
    mock_transport(handler)
    response = await overseerr()._request("GET", "/api/v1/status")
    assert response.status_code == 200
    assert hosts(seen) == ["overseerr.lan", "overseerr.lan"]
    assert seen[1][1]["x-api-key"] == "api-key"


async def test_frigate_does_not_follow_a_redirect_to_another_host(mock_transport):
    handler, seen = servers("https://evil.example/api/config")
    mock_transport(handler)
    with pytest.raises(FrigateError):
        await frigate()._request("GET", "/api/config")
    assert hosts(seen) == ["frigate.lan"]


async def test_frigate_follows_a_same_host_redirect_with_its_auth(mock_transport):
    handler, seen = servers("/api/config/")
    mock_transport(handler)
    response = await frigate()._request("GET", "/api/config")
    assert response.status_code == 200
    assert hosts(seen) == ["frigate.lan", "frigate.lan"]
    assert seen[1][1]["authorization"].startswith("Basic ")


# --- WebSockets (Home Assistant, Music Assistant: the token is the first message) -----------

async def ws_pair(redirect_to):
    """Two real servers on this machine. `first` answers the handshake on `/` with a
    redirect to `redirect_to(first_port, other_port)` and accepts `/real`; `other`
    records every handshake that reaches it."""
    reached: list[str] = []

    async def first_request(connection, request):
        if request.path == "/":
            response = connection.respond(HTTPStatus.FOUND, "")
            response.headers["Location"] = redirect_to(first_port, other_port)
            return response
        return None

    async def other_request(connection, request):
        reached.append(request.path)

    async def echo(ws):
        await ws.send(await ws.recv())

    first = await serve(echo, "127.0.0.1", 0, process_request=first_request)
    other = await serve(echo, "127.0.0.1", 0, process_request=other_request)
    first_port = first.sockets[0].getsockname()[1]
    other_port = other.sockets[0].getsockname()[1]
    return first, other, f"ws://127.0.0.1:{first_port}/", reached


async def test_websocket_refuses_a_redirect_to_another_server():
    first, other, url, reached = await ws_pair(lambda _, o: f"ws://127.0.0.1:{o}/steal")
    try:
        with pytest.raises(SecurityError):
            await same_host_connect(url, open_timeout=5)
        assert reached == []
    finally:
        first.close()
        other.close()


async def test_websocket_follows_a_redirect_on_its_own_server():
    first, other, url, reached = await ws_pair(lambda f, _: f"ws://127.0.0.1:{f}/real")
    try:
        async with same_host_connect(url, open_timeout=5) as ws:
            await ws.send("token")
            assert await ws.recv() == "token"
        assert reached == []
    finally:
        first.close()
        other.close()
