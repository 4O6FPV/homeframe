"""Frigate proxy — FR-W-2 (camera), NFR-3, FR-SEC-3, FR-SEC-6."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from homeframe.frigate.config import parse_cameras
from tests.conftest import AdminClient
from tests.doubles.mock_frigate import DEFAULT_PASSWORD, DEFAULT_USERNAME, MockFrigate, mock_frigate


@pytest.fixture
def frigate() -> MockFrigate:
    with mock_frigate() as server:
        yield server


@pytest.fixture
def configured(admin_client: AdminClient, frigate: MockFrigate) -> AdminClient:
    response = admin_client.post(
        "/api/frigate/config", json={"base_url": frigate.base_url}
    )
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True
    return admin_client


# --- config parsing (verified against the real 0.16 shape) ----------------


def test_parses_frigate_016_live_streams_mapping() -> None:
    """0.16 declares `live.streams` as {label: stream}; pre-0.14 used a single
    `live.stream_name`. Getting this wrong silently breaks substream choice."""
    cameras = parse_cameras(
        {
            "cameras": {
                "frontdoor": {
                    "enabled": True,
                    "live": {
                        "streams": {"Main": "frontdoor_main", "Sub": "frontdoor_sub"},
                        "height": 540,
                    },
                    "audio": {"enabled": True},
                }
            }
        }
    )
    camera = cameras[0]
    assert camera.name == "frontdoor"
    assert camera.default_stream == "frontdoor_main"
    assert camera.substream == "frontdoor_sub"
    assert camera.has_audio is True
    assert camera.live_height == 540


def test_parses_legacy_stream_name() -> None:
    cameras = parse_cameras(
        {"cameras": {"old": {"live": {"stream_name": "old_sub"}}}}
    )
    assert cameras[0].default_stream == "old_sub"


def test_camera_with_no_live_block_falls_back_to_its_name() -> None:
    """Frigate restreams under the camera name by default."""
    cameras = parse_cameras({"cameras": {"bare": {"enabled": True}}})
    assert cameras[0].default_stream == "bare"
    assert cameras[0].substream == "bare"


def test_single_stream_camera_uses_it_for_tiles_too() -> None:
    """A tile at full res costs CPU; a tile showing nothing is worse."""
    cameras = parse_cameras(
        {"cameras": {"one": {"live": {"streams": {"Main": "one_main"}}}}}
    )
    assert cameras[0].substream == "one_main"


@pytest.mark.adversarial
def test_malformed_camera_config_is_skipped_not_fatal() -> None:
    cameras = parse_cameras(
        {"cameras": {"good": {"live": {"streams": {"Sub": "good_sub"}}}, "bad": "not-a-dict"}}
    )
    assert [camera.name for camera in cameras] == ["good"]


@pytest.mark.adversarial
def test_empty_and_missing_config_shapes() -> None:
    assert parse_cameras({}) == []
    assert parse_cameras({"cameras": None}) == []
    assert parse_cameras({"cameras": {}}) == []


# --- wiring ----------------------------------------------------------------


async def test_sync_logs_only_when_the_camera_set_changes(
    settings, frigate, capsys
) -> None:
    # `settings` is unused directly; it configures logging at info, which is
    # the level the assertion below is about.
    """The 330s cache refresh re-reads an unchanged config most of its life;
    at info that was the identical `{"count": 6}` line every 330s — 1,893 times
    in a week — saying nothing. The set *moving* is the news, and when it moves
    the line names the cameras, because "still 6" and "one renamed" count the
    same."""
    from homeframe.frigate.client import FrigateClient
    from homeframe.frigate.config import FrigateConnection

    class UnverifiedConfig:
        """Just the two reads the client makes; no store, no secrets."""

        def get(self):
            return FrigateConnection(base_url=frigate.base_url, verified=True)

        def credentials(self):
            return None

    client = FrigateClient(UnverifiedConfig())

    await client.cameras(force=True)  # the set appearing at all is news
    first = capsys.readouterr()
    assert "frigate_cameras_synced" in first.out + first.err

    await client.cameras(force=True)  # unchanged: below the floor
    quiet = capsys.readouterr()
    assert "frigate_cameras_synced" not in quiet.out + quiet.err

    del frigate.state.cameras["frontdoor"]
    await client.cameras(force=True)  # changed: news again, with names
    changed = capsys.readouterr()
    output = changed.out + changed.err
    assert "frigate_cameras_synced" in output
    assert "driveway" in output, "the line should name the cameras, not just count them"


async def test_a_stale_camera_list_is_served_while_frigate_is_down(
    frigate, monkeypatch
) -> None:
    """The lock used to be held across the upstream fetch on every miss:
    with Frigate slow or down, every snapshot poll from every panel queued
    behind a 10s timeout in turn, and the camera tiles showed nothing for as
    long as it lasted — for a list that had not changed in a month. Stale is
    served at once and refreshed behind the caller, one attempt per negative
    window, one line per episode."""
    from homeframe.frigate.client import FrigateClient
    from homeframe.frigate.config import FrigateConnection
    from tests.doubles.recording_log import RecordingLog

    class UnverifiedConfig:
        def get(self):
            return FrigateConnection(base_url=frigate.base_url, verified=True)

        def credentials(self):
            return None

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.frigate.client.log", recorder)
    client = FrigateClient(UnverifiedConfig())
    cameras = await client.cameras(force=True)
    names = [camera.name for camera in cameras]
    assert names

    def config_requests() -> int:
        return sum(1 for _method, url in frigate.requests if url.startswith("/api/config"))

    baseline = config_requests()
    # The cache ages out while Frigate stops answering.
    frigate.fail_config = True
    client._cached_at -= 301

    served = await client.cameras()
    assert [camera.name for camera in served] == names, "stale beats nothing"
    assert client._refresh_task is not None
    await client._refresh_task
    assert config_requests() == baseline + 1

    # Hammered while down: the stale list every time, and no further dialing
    # inside the negative window.
    for _ in range(5):
        assert [camera.name for camera in await client.cameras()] == names
    await asyncio.sleep(0.05)
    assert config_requests() == baseline + 1
    assert recorder.count("frigate_cameras_stale") == 1

    # Past the window: one more attempt, still one line for the episode.
    client._failed_at -= 31
    await client.cameras()
    await client._refresh_task
    assert config_requests() == baseline + 2
    assert recorder.count("frigate_cameras_stale") == 1

    # Frigate answers again: the next window's refresh makes the list fresh.
    frigate.fail_config = False
    client._failed_at -= 31
    await client.cameras()
    await client._refresh_task
    assert client._fresh()
    assert config_requests() == baseline + 3


async def test_a_cold_cache_does_not_redial_a_dead_frigate_every_call(
    frigate, monkeypatch
) -> None:
    """With nothing cached the caller has to wait for the answer — but six
    panels opening the same board must not each pay the timeout in turn."""
    from homeframe.frigate.client import FrigateClient, FrigateError
    from homeframe.frigate.config import FrigateConnection

    class UnverifiedConfig:
        def get(self):
            return FrigateConnection(base_url=frigate.base_url, verified=True)

        def credentials(self):
            return None

    client = FrigateClient(UnverifiedConfig())
    frigate.fail_config = True
    with pytest.raises(FrigateError):
        await client.cameras()
    dialled = len(frigate.requests)
    for _ in range(5):
        with pytest.raises(FrigateError):
            await client.cameras()
    assert len(frigate.requests) == dialled, "the failure is remembered"

    client._failed_at -= 31
    frigate.fail_config = False
    assert await client.cameras()


def test_configure_and_list_cameras(configured: AdminClient) -> None:
    body = configured.get("/api/frigate/cameras").json()
    assert body["configured"] is True
    names = [camera["name"] for camera in body["cameras"]]
    # Mirrors the real deployment, in Frigate's order: its config's, all at ui.order 0.
    assert names == [
        "front_porch", "living_room", "living_room_2", "dogs_kennel",
        "frontdoor", "driveway",
    ]


def test_substream_is_offered_for_tiles(configured: AdminClient) -> None:
    """NFR-3: tiled views use the substream."""
    cameras = configured.get("/api/frigate/cameras").json()["cameras"]
    frontdoor = next(c for c in cameras if c["name"] == "frontdoor")
    assert frontdoor["substream"] == "frontdoor_sub"
    assert frontdoor["default_stream"] == "frontdoor_main"

    # The real config suffixes the duplicate living room after the role.
    living2 = next(c for c in cameras if c["name"] == "living_room_2")
    assert living2["substream"] == "living_room_sub_2"


def test_events_are_returned(configured: AdminClient) -> None:
    events = configured.get("/api/frigate/events", params={"camera": "frontdoor"}).json()
    assert len(events["events"]) == 2
    assert {event["label"] for event in events["events"]} == {"person", "package"}
    assert events["events"][0]["camera"] == "frontdoor"


def test_snapshot_is_proxied(configured: AdminClient) -> None:
    response = configured.get("/api/frigate/snapshot/frontdoor")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/")
    assert response.content.startswith(b"\xff\xd8")  # JPEG magic


def test_snapshot_defeats_the_upstream_cache(
    configured: AdminClient, frigate: MockFrigate
) -> None:
    """Two fetches of the same camera must not be the same upstream URL.

    The panel already cache-busts its own request, but that stops at our API:
    everything downstream asked Frigate for one fixed URL, and the reverse
    proxy in front of the real instance answered it from cache with
    `max-age=24153`. On the wall that is a "live" tile showing a room as it
    was an hour ago — measured, byte-identical for 45s across all six cameras
    at once, while the same URL with a unique query changed every time.
    """
    frigate.latest_requests.clear()
    assert configured.get("/api/frigate/snapshot/frontdoor").status_code == 200
    assert configured.get("/api/frigate/snapshot/frontdoor").status_code == 200

    assert len(frigate.latest_requests) == 2
    first, second = frigate.latest_requests
    assert first != second, "the same URL twice is a cacheable request"
    assert "?" in first, "no query string means nothing to vary the cache key on"


def test_event_snapshot_is_proxied(configured: AdminClient) -> None:
    event_id = configured.get("/api/frigate/events").json()["events"][0]["id"]
    response = configured.get(f"/api/frigate/events/{event_id}/snapshot")
    assert response.status_code == 200
    assert response.content.startswith(b"\xff\xd8")


def test_webrtc_offer_is_relayed(configured: AdminClient, frigate: MockFrigate) -> None:
    """NFR-3: WebRTC first. Only signaling passes through us."""
    response = configured.post(
        "/api/frigate/webrtc",
        json={"stream": "frontdoor_sub", "sdp": "v=0\r\no=- panel\r\n", "type": "offer"},
    )
    assert response.status_code == 200
    assert response.json()["type"] == "answer"
    assert frigate.webrtc_offers[-1]["src"] == "frontdoor_sub"


def test_an_offer_that_talks_back_is_the_intercoms_to_allow(configured: AdminClient) -> None:
    """Issue 135: sending sound to the camera is under the intercom's rules; a
    signed-in person may, and an offer that only listens never asks."""
    talk = (
        "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=recvonly\r\n"
        "m=audio 9 UDP/TLS/RTP/SAVPF 111\r\na=sendrecv\r\n"
    )
    response = configured.post("/api/frigate/webrtc", json={"stream": "frontdoor_sub", "sdp": talk})
    assert response.status_code == 200


def test_which_offers_send_sound_to_the_camera() -> None:
    from homeframe.api.frigate import offers_audio_upstream as sends

    head = "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=recvonly\r\n"
    audio = "m=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"
    assert not sends("v=0\r\no=- panel\r\n")
    assert not sends(head + audio + "a=recvonly\r\n")
    assert not sends(head + audio + "a=inactive\r\n")
    assert sends(head + audio + "a=sendrecv\r\n")
    assert sends(head + audio + "a=sendonly\r\n")
    assert sends(head + audio)  # no direction written: both ways
    # The video's own direction is not the audio's.
    assert not sends("m=audio 9 X\r\na=recvonly\r\nm=video 9 X\r\na=sendrecv\r\n")


def test_warming_a_stream_is_asked_once_and_only_for_known_streams(
    configured: AdminClient, monkeypatch
) -> None:
    from homeframe.frigate.client import FrigateClient

    held: list[str] = []
    monkeypatch.setattr(
        FrigateClient, "warm", lambda self, stream, seconds=0: held.append(stream) or True
    )
    ok = configured.post("/api/frigate/warm", json={"stream": "frontdoor_sub"})
    assert ok.status_code == 200 and ok.json() == {"warming": True}
    assert held == ["frontdoor_sub"]
    assert configured.post("/api/frigate/warm", json={"stream": "nope"}).status_code == 404
    assert held == ["frontdoor_sub"]


def test_not_configured_returns_empty_not_error(admin_client: AdminClient) -> None:
    body = admin_client.get("/api/frigate/cameras").json()
    assert body == {"configured": False, "cameras": []}


def test_credentials_are_stored_and_used(
    admin_client: AdminClient, tmp_path
) -> None:
    with mock_frigate(require_auth=True) as server:
        response = admin_client.post(
            "/api/frigate/config",
            json={
                "base_url": server.base_url,
                "username": DEFAULT_USERNAME,
                "password": DEFAULT_PASSWORD,
            },
        )
        assert response.json()["ok"] is True
        assert admin_client.get("/api/frigate/cameras").json()["configured"] is True


def test_wrong_credentials_reported_clearly(admin_client: AdminClient) -> None:
    with mock_frigate(require_auth=True) as server:
        response = admin_client.post(
            "/api/frigate/config",
            json={"base_url": server.base_url, "username": "nope", "password": "wrong"},
        )
        body = response.json()
        assert body["ok"] is False
        assert "credentials" in body["error"].lower()


# --- FR-SEC-3: credentials never reach a client ---------------------------


@pytest.mark.adversarial
def test_frigate_credentials_never_in_a_client_payload(admin_client: AdminClient) -> None:
    with mock_frigate(require_auth=True) as server:
        admin_client.post(
            "/api/frigate/config",
            json={
                "base_url": server.base_url,
                "username": DEFAULT_USERNAME,
                "password": DEFAULT_PASSWORD,
            },
        )
        for response in (
            admin_client.get("/api/frigate/config"),
            admin_client.get("/api/frigate/cameras"),
            admin_client.get("/api/frigate/events"),
        ):
            assert DEFAULT_PASSWORD not in response.text


@pytest.mark.adversarial
def test_camera_list_does_not_leak_rtsp_urls(configured: AdminClient) -> None:
    """The real deployment's go2rtc stream URLs embed camera credentials.
    Relaying Frigate's raw config to a panel would hand them over."""
    body = configured.get("/api/frigate/cameras").text
    assert "rtsp://" not in body
    assert "go2rtc" not in body


@pytest.mark.adversarial
def test_credentials_encrypted_at_rest(admin_client: AdminClient, tmp_path) -> None:
    with mock_frigate(require_auth=True) as server:
        admin_client.post(
            "/api/frigate/config",
            json={
                "base_url": server.base_url,
                "username": DEFAULT_USERNAME,
                "password": DEFAULT_PASSWORD,
            },
        )
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert DEFAULT_PASSWORD.encode() not in path.read_bytes(), f"leak in {path}"


# --- FR-SEC-6: only Frigate's own cameras and streams ---------------------


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "camera", ["../../etc/passwd", "not_a_camera", "%2e%2e", "frontdoor%00", "birdseye"]
)
def test_unknown_camera_rejected(configured: AdminClient, camera: str) -> None:
    response = configured.get(f"/api/frigate/snapshot/{camera}")
    assert response.status_code in (404, 422), f"{camera} was accepted"


@pytest.mark.adversarial
def test_dot_segments_normalise_rather_than_traverse(configured: AdminClient) -> None:
    """`frontdoor/../driveway` is collapsed to `driveway` by URL normalization
    before routing, so it resolves to a real camera rather than escaping the
    path. Asserting a 404 here would be asserting the wrong thing — what
    matters is that it cannot reach anything outside the camera allowlist."""
    response = configured.get("/api/frigate/snapshot/frontdoor/../driveway")
    assert response.status_code == 200
    assert response.content.startswith(b"\xff\xd8")


@pytest.mark.adversarial
def test_unknown_stream_rejected_for_webrtc(configured: AdminClient) -> None:
    """A tampered dashboard must not be able to name an arbitrary stream."""
    response = configured.post(
        "/api/frigate/webrtc",
        json={"stream": "rtsp://evil.example/stream", "sdp": "v=0", "type": "offer"},
    )
    # 404, not 502: both refuse it, but 502 says "the upstream is broken" and
    # sends whoever is debugging to look at Frigate, when the real answer is
    # that the dashboard names a stream that does not exist.
    assert response.status_code == 404
    assert "Unknown stream" in response.json()["detail"]


@pytest.mark.adversarial
def test_birdseye_is_not_a_camera(configured: AdminClient) -> None:
    """go2rtc publishes streams with no matching camera entry; the two lists
    must not be conflated."""
    assert configured.get("/api/frigate/snapshot/birdseye").status_code == 404


@pytest.mark.adversarial
def test_malformed_event_id_rejected(configured: AdminClient) -> None:
    for bad in ["../../secret", "a" * 200]:
        response = configured.get(f"/api/frigate/events/{bad}/snapshot")
        assert response.status_code in (404, 422)


# --- resilience ------------------------------------------------------------


@pytest.mark.adversarial
def test_dead_camera_reports_not_crashes(configured: AdminClient, frigate: MockFrigate) -> None:
    frigate.dead_cameras.add("frontdoor")
    response = configured.get("/api/frigate/snapshot/frontdoor")
    assert response.status_code == 502
    # Other cameras keep working.
    assert configured.get("/api/frigate/snapshot/driveway").status_code == 200


@pytest.mark.adversarial
def test_frigate_down_degrades_gracefully(configured: AdminClient, frigate: MockFrigate) -> None:
    frigate.fail_config = True
    body = configured.get("/api/frigate/cameras").json()
    # Cameras are cached, so a config hiccup does not empty the list.
    assert body["configured"] is True
    assert len(body["cameras"]) == 6


@pytest.mark.adversarial
def test_webrtc_rejection_is_reported(configured: AdminClient, frigate: MockFrigate) -> None:
    frigate.reject_webrtc = True
    response = configured.post(
        "/api/frigate/webrtc",
        json={"stream": "frontdoor_sub", "sdp": "v=0", "type": "offer"},
    )
    assert response.status_code == 502


@pytest.mark.adversarial
def test_stream_negotiation_is_rate_limited(configured: AdminClient) -> None:
    """A flapping panel must not be able to pin go2rtc."""
    codes = [
        configured.post(
            "/api/frigate/webrtc",
            json={"stream": "frontdoor_sub", "sdp": "v=0", "type": "offer"},
        ).status_code
        for _ in range(70)
    ]
    assert 429 in codes


# --- auth ------------------------------------------------------------------


@pytest.mark.adversarial
def test_frigate_endpoints_require_authentication(app) -> None:
    with TestClient(app) as anon:
        for path in (
            "/api/frigate/cameras",
            "/api/frigate/events",
            "/api/frigate/snapshot/frontdoor",
            "/api/frigate/config",
        ):
            assert anon.get(path).status_code == 401, path


@pytest.mark.adversarial
def test_frigate_configuration_requires_admin_and_csrf(
    admin_client: AdminClient, frigate: MockFrigate
) -> None:
    response = admin_client.raw.post(
        "/api/frigate/config", json={"base_url": frigate.base_url}
    )
    assert response.status_code == 403  # no CSRF header


# --- config surface ---------------------------------------------------------


def test_a_malformed_base_url_is_refused(admin_client) -> None:
    """The value goes straight into outbound requests; "not a url" must fail
    at configuration time, not on the first camera tile."""
    response = admin_client.post("/api/frigate/config", json={"base_url": "not a url"})
    assert response.status_code == 422


def test_clearing_the_config_disconnects_it(admin_client, frigate) -> None:
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    assert admin_client.get("/api/frigate/config").json()["configured"] is True
    assert admin_client.delete("/api/frigate/config").status_code == 200
    assert admin_client.get("/api/frigate/config").json()["configured"] is False


def test_credentials_never_come_back_out(admin_client, frigate) -> None:
    """FR-SEC-3: an export or an admin screen must not carry them."""
    admin_client.post(
        "/api/frigate/config",
        json={"base_url": frigate.base_url, "username": "frigate",
              "password": "frigate-password"},
    )
    body = admin_client.get("/api/frigate/config").text
    assert "frigate-password" not in body
    assert admin_client.get("/api/frigate/config").json()["credentials_set"] is True


def test_rtsp_login_is_write_only(admin_client, frigate, tmp_path) -> None:
    """go2rtc's RTSP login: the answer says whether one is stored and its
    username; the password never comes back, in the save or the read."""
    secret = "rtsp:pa ss@word"  # noqa: S105 - a test value
    response = admin_client.post(
        "/api/frigate/config",
        json={"base_url": frigate.base_url, "rtsp_username": "viewer", "rtsp_password": secret},
    )
    assert response.status_code == 200, response.text
    assert secret not in response.text
    assert response.json()["connection"]["rtsp_auth"] is True
    read = admin_client.get("/api/frigate/config")
    assert secret not in read.text
    assert read.json()["rtsp_username"] == "viewer"
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert secret.encode() not in path.read_bytes(), f"leak in {path}"

    # Saving the address again without the fields keeps the login.
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    assert admin_client.get("/api/frigate/config").json()["rtsp_auth"] is True

    # Both empty clears it.
    admin_client.post(
        "/api/frigate/config",
        json={"base_url": frigate.base_url, "rtsp_username": "", "rtsp_password": ""},
    )
    cleared = admin_client.get("/api/frigate/config").json()
    assert cleared["rtsp_auth"] is False and cleared["rtsp_username"] is None


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "fields",
    [
        {"rtsp_password": "half-login-secret"},
        {"rtsp_username": "viewer", "rtsp_password": "half-login-secret" * 40},
        {"username": "frigate", "rtsp_password": "half-login-secret"},
    ],
)
def test_a_refused_rtsp_login_is_not_echoed(admin_client, frigate, fields) -> None:
    """A 422 names what is wrong without repeating the password."""
    response = admin_client.post(
        "/api/frigate/config", json={"base_url": frigate.base_url, **fields}
    )
    assert response.status_code == 422
    assert "half-login-secret" not in response.text


# --- upstream failure -------------------------------------------------------


def test_a_camera_list_survives_frigate_being_down(admin_client, frigate) -> None:
    """A dead Frigate must not 500 the admin — the operator needs the page to
    load in order to fix the address.

    Frigate is failed *before* the first successful fetch, because the config
    is cached: a list that keeps working from cache after Frigate dies is the
    desired behavior, not the case under test.
    """
    frigate.fail_config = True
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    body = admin_client.get("/api/frigate/cameras").json()
    assert body["cameras"] == []
    assert body["error"]


def test_events_report_a_dead_frigate_as_unavailable(admin_client, frigate) -> None:
    frigate.fail_config = True
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    response = admin_client.get("/api/frigate/events?camera=frontdoor")
    assert response.status_code == 503


def test_an_unknown_event_snapshot_is_a_404(admin_client, frigate) -> None:
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    assert admin_client.get("/api/frigate/events/no-such-event/snapshot").status_code == 404


def test_events_round_trip(admin_client, frigate) -> None:
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    events = admin_client.get("/api/frigate/events?limit=5").json()["events"]
    assert isinstance(events, list)


# --- FR-SEC-3 / NFR-3: the allowlist ---------------------------------------


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "camera",
    ["../../etc/passwd", "frontdoor/../admin", "nonexistent", "", "a" * 300],
)
def test_only_cameras_frigate_published_are_reachable(
    admin_client, frigate, camera
) -> None:
    """The camera name is attacker-controllable through a dashboard config, and
    it is interpolated into an upstream URL. `known_streams()` is the allowlist
    and nothing may go round it."""
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    response = admin_client.get(f"/api/frigate/mjpeg/{camera}")
    assert response.status_code in (404, 422), f"{camera!r} was proxied"


@pytest.mark.adversarial
def test_mjpeg_for_a_real_camera_is_allowed(admin_client, frigate) -> None:
    """The allowlist has to let the real ones through, or it is just an
    outage."""
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    with admin_client.raw.stream("GET", "/api/frigate/mjpeg/frontdoor") as response:
        assert response.status_code == 200
    # Frigate's default is 3 fps: on the desk "live" read as a slideshow.
    assert frigate.mjpeg_queries[-1]["fps"] == "10"


@pytest.mark.adversarial
def test_the_stream_relays_require_authentication(admin_client, frigate) -> None:
    """The read endpoints are covered above; these are the ones that relay
    bytes, where an open proxy would let anyone on the LAN watch the cameras
    through us without a Frigate credential of their own."""
    from tests.conftest import without_session

    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    with without_session(admin_client) as anon:
        assert anon.get("/api/frigate/mjpeg/frontdoor").status_code == 401
        assert anon.post("/api/frigate/config", json={"base_url": "http://x"}).status_code in (
            401, 403,
        )


@pytest.mark.adversarial
def test_the_mse_socket_refuses_an_unknown_stream(admin_client, frigate) -> None:
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    with pytest.raises(Exception):  # noqa: B017, PT011
        with admin_client.raw.websocket_connect("/api/frigate/mse?stream=../../etc"):
            pass


@pytest.mark.adversarial
def test_the_mse_socket_refuses_an_anonymous_client(admin_client, frigate) -> None:
    from tests.conftest import without_session

    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    with without_session(admin_client) as anon, pytest.raises(Exception):  # noqa: B017, PT011
        with anon.websocket_connect("/api/frigate/mse?stream=frontdoor"):
            pass


# --- NFR-3: the transport ladder must actually reach its top rung -----------


def test_webrtc_finds_go2rtc_on_frigate_016(admin_client, frigate) -> None:
    """Frigate 0.16 routes go2rtc under /api/go2rtc/. The bare /api/webrtc is a
    405 there, which the client read as "WebRTC refused" and answered by
    falling to MSE. Every camera still showed a picture, so nothing looked
    wrong — the panel was simply using a more expensive transport than NFR-3
    asks for, on every tile, forever."""
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    response = admin_client.post(
        "/api/frigate/webrtc",
        json={"stream": "frontdoor_main", "type": "offer", "sdp": "v=0"},
    )
    assert response.status_code == 200, response.text


@pytest.mark.adversarial
def test_webrtc_still_refuses_an_unknown_stream(admin_client, frigate) -> None:
    """The path fallback must not become a way around the allowlist."""
    admin_client.post("/api/frigate/config", json={"base_url": frigate.base_url})
    response = admin_client.post(
        "/api/frigate/webrtc",
        json={"stream": "../../etc/passwd", "type": "offer", "sdp": "v=0"},
    )
    assert response.status_code in (404, 422)


def test_snapshot_asks_frigate_for_the_size_the_tile_shows(
    configured: AdminClient, frigate: MockFrigate
) -> None:
    """A ~600px tile must not be handed 1280x720 to decode.

    Six of those on the Cameras page, decoded on arrival and freed on the way
    out, is why leaving that page cost 318-414ms whatever you tapped next while
    leaving Media cost 52-81ms — and why Chromium's profiler put 97.8% of it
    outside JavaScript. Fewer pixels is the one lever that touches bytes,
    decode and the free at the same time.
    """
    frigate.latest_requests.clear()
    assert configured.get("/api/frigate/snapshot/frontdoor", params={"h": 360}).status_code == 200
    # `height`, not `h`: Frigate silently ignores the short name, and a resize
    # that is quietly declined looks exactly like one that worked.
    assert "height=360" in frigate.latest_requests[0]

    # Absent height still works: an older panel, or a curl, gets the full frame.
    frigate.latest_requests.clear()
    assert configured.get("/api/frigate/snapshot/frontdoor").status_code == 200
    assert "height=" not in frigate.latest_requests[0]


def test_snapshot_height_is_bounded(configured: AdminClient, frigate: MockFrigate) -> None:
    """This ends up in an upstream query; a hostile height must not reach it."""
    frigate.latest_requests.clear()
    # Rejected outright by the route's own bounds.
    assert configured.get(
        "/api/frigate/snapshot/frontdoor", params={"h": 999999}
    ).status_code == 422
