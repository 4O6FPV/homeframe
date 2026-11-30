"""The entity-picture relay — album art and avatars actually reaching a panel.

HA emits `entity_picture` as a HASS-host-relative path
(`/api/media_player_proxy/media_player.office_sonos?token=…`) and the state
stream relays it verbatim. A panel resolving that against *our* origin got a
404 on every album cover and every person avatar, fleet-wide — the route only
ever existed on the HA host. `/api/ha/picture` fetches it server-side instead.

The path is read from the backend's own state cache, never from the request:
the client names an entity and HA named the path, so the relay cannot be
pointed anywhere but the configured HA host.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tests.conftest import AdminClient, without_session

JPEG_BYTES = b"\xff\xd8\xff\xe0 close enough to a jpeg for a relay"

# Exactly the shape the live instance emits, token query and all.
ART_PATH = "/api/media_player_proxy/media_player.office_sonos?token=abc123"


class PictureHost:
    """The HA host's plain-HTTP side, just enough to answer a picture fetch.

    Real HTTP on a real socket, same stance as the other doubles: the thing
    asserted is what arrived at the device — path, auth header — not what the
    proxy meant to send.
    """

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.status = 200
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                outer.requests.append(
                    (self.path, {k.lower(): v for k, v in self.headers.items()})
                )
                if outer.status != 200:
                    self.send_response(outer.status)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.end_headers()
                self.wfile.write(JPEG_BYTES)

            def log_message(self, *_args: object) -> None:
                pass  # keep the suite's output about the suite

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True, name="picture-host"
        )
        self._thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}"

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def ha_host() -> Iterator[PictureHost]:
    host = PictureHost()
    yield host
    host.stop()


@pytest.fixture
def configured(admin_client: AdminClient, app, ha_host: PictureHost) -> AdminClient:
    """HA config pointing at the picture host, and cached state carrying the
    picture paths — fed through the compressed-wire decoder, exactly as a
    `subscribe_entities` snapshot would have filled the cache."""
    ctx = app.state.ctx
    ctx.ha_config.save(ha_host.base_url, "test-ha-token", verified=True)
    ctx.states._on_entities_event(  # noqa: SLF001
        {
            "a": {
                "media_player.office_sonos": {
                    "s": "playing",
                    "a": {"entity_picture": ART_PATH},
                },
                "media_player.no_art": {"s": "idle", "a": {}},
                # The occasional integration emits an absolute URL; that is
                # not on the HA host and is not ours to fetch.
                "person.visitor": {
                    "s": "home",
                    "a": {"entity_picture": "https://elsewhere.example/avatar.png"},
                },
            }
        }
    )
    return admin_client


def test_the_picture_is_relayed_from_the_ha_host(
    configured: AdminClient, ha_host: PictureHost
) -> None:
    response = configured.get(
        "/api/ha/picture",
        params={"entity_id": "media_player.office_sonos", "v": "1722500000"},
    )
    assert response.status_code == 200
    assert response.content == JPEG_BYTES
    assert response.headers["content-type"] == "image/jpeg"
    # Cacheable but private, and the panel's `v` varies with the picture value
    # — so a changed track is a new URL rather than an hour of stale art.
    assert response.headers["cache-control"] == "private, max-age=3600"

    path, headers = ha_host.requests[-1]
    # The HA path travels whole, token query included — HA's media proxy
    # requires it — and the backend's own token rides as a bearer, which is
    # harmless where the URL token suffices and required where it does not.
    assert path == ART_PATH
    assert headers.get("authorization") == "Bearer test-ha-token"


def test_the_panels_cache_buster_may_be_a_whole_media_proxy_path(
    configured: AdminClient, ha_host: PictureHost
) -> None:
    # The panel sends HA's picture path as `v`; a media proxy path with its token
    # is ~140 characters, and a 128 cap answered 422: every cover blank (2026-10-28).
    v = "/api/media_player_proxy/media_player.bedroom?token=" + "d" * 64 + "&cache=" + "c" * 16
    response = configured.get(
        "/api/ha/picture", params={"entity_id": "media_player.office_sonos", "v": v}
    )
    assert response.status_code == 200


def test_an_unknown_entity_is_a_404_before_any_fetch(
    configured: AdminClient, ha_host: PictureHost
) -> None:
    response = configured.get(
        "/api/ha/picture", params={"entity_id": "media_player.gone"}
    )
    assert response.status_code == 404
    assert ha_host.requests == []


def test_an_entity_with_no_picture_is_a_404(
    configured: AdminClient, ha_host: PictureHost
) -> None:
    response = configured.get(
        "/api/ha/picture", params={"entity_id": "media_player.no_art"}
    )
    assert response.status_code == 404
    assert ha_host.requests == []


@pytest.mark.adversarial
def test_an_absolute_picture_url_is_refused_not_fetched(
    configured: AdminClient, ha_host: PictureHost
) -> None:
    """Only a HASS-host-relative path is relayed. An absolute URL in the
    attribute must not turn the backend into a fetcher of other hosts, however
    it got into HA's state."""
    response = configured.get("/api/ha/picture", params={"entity_id": "person.visitor"})
    assert response.status_code == 404
    assert ha_host.requests == []


@pytest.mark.adversarial
def test_a_malformed_entity_id_is_refused(configured: AdminClient) -> None:
    assert (
        configured.get("/api/ha/picture", params={"entity_id": "not-an-entity"}).status_code
        == 422
    )


def test_an_upstream_error_is_a_502(
    configured: AdminClient, ha_host: PictureHost
) -> None:
    ha_host.status = 500
    response = configured.get(
        "/api/ha/picture", params={"entity_id": "media_player.office_sonos"}
    )
    assert response.status_code == 502


def test_an_unreachable_ha_is_a_502_not_a_hang(
    configured: AdminClient, app
) -> None:
    app.state.ctx.ha_config.save("http://127.0.0.1:1", "test-ha-token", verified=True)
    response = configured.get(
        "/api/ha/picture", params={"entity_id": "media_player.office_sonos"}
    )
    assert response.status_code == 502


@pytest.mark.adversarial
def test_the_picture_requires_authentication(configured: AdminClient) -> None:
    # `require_viewer`, same as every other panel-facing read: a session or a
    # provisioned panel token, never anonymous.
    with without_session(configured) as anon:
        response = anon.get(
            "/api/ha/picture", params={"entity_id": "media_player.office_sonos"}
        )
        assert response.status_code == 401
