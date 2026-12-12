"""A TV reads a signed-in Frigate through the server (tv/frigate_proxy.py)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from homeframe.tv import defaults, server
from tests.integration.test_tv import _new_tv


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


class Frigate:
    NAMES = ("porch", "garden")

    def cached_cameras(self):
        return [SimpleNamespace(name=n, enabled=True) for n in self.NAMES]

    async def camera(self, name):
        return SimpleNamespace(default_stream=f"{name}_main") if name in self.NAMES else None

    async def snapshot(self, camera, *, height=None):
        return b"jpeg-of-" + camera.encode(), "image/jpeg"

    async def events(self, *, limit=20):
        return [{"camera": "porch", "label": "person", "start_time": 1.0},
                {"camera": "garden", "label": "cat", "start_time": 2.0}][:limit]


def _signed_in(admin_client, monkeypatch, cameras=("porch", "garden")):
    token = _new_tv(admin_client, "lounge")
    r = admin_client.put("/api/tv-hub/tvs/lounge/config",
                         json={"cameras_mode": "chosen", "cameras": list(cameras)})
    assert r.status_code == 200, r.text
    monkeypatch.setattr(defaults, "_frigate", Frigate())
    monkeypatch.setattr(defaults, "_frigate_config",
                        SimpleNamespace(get=lambda: SimpleNamespace(base_url="http://nvr")))
    return TestClient(server.create_tv_app()), {"x-device-token": token}


def test_a_tv_with_its_token_gets_snapshots_and_events(admin_client, monkeypatch):
    tv, key = _signed_in(admin_client, monkeypatch)
    assert tv.get("/api/tv/frigate/porch/latest.webp").status_code == 401
    r = tv.get("/api/tv/frigate/porch/latest.webp?h=360", headers=key)
    assert r.status_code == 200 and r.content == b"jpeg-of-porch"
    events = tv.get("/api/tv/frigate/events?limit=60", headers=key)
    assert [e["camera"] for e in events.json()] == ["porch", "garden"]


def test_events_are_only_of_the_cameras_the_tv_shows(admin_client, monkeypatch):
    tv, key = _signed_in(admin_client, monkeypatch, cameras=["porch"])
    events = tv.get("/api/tv/frigate/events", headers=key).json()
    assert [e["camera"] for e in events] == ["porch"]


def test_a_still_is_only_of_a_camera_frigate_has(admin_client, monkeypatch):
    tv, key = _signed_in(admin_client, monkeypatch, cameras=["porch"])
    # One outside its grid is fine (a doorbell's pop-up, "show the garden camera")...
    assert tv.get("/api/tv/frigate/garden/latest.webp", headers=key).status_code == 200
    # ...a name Frigate does not have is not passed on.
    assert tv.get("/api/tv/frigate/nowhere/latest.webp", headers=key).status_code == 404


def test_without_frigate_it_says_cameras_need_frigate(admin_client, monkeypatch):
    token = _new_tv(admin_client, "lounge")
    monkeypatch.setattr(defaults, "_frigate_config", SimpleNamespace(get=lambda: None))
    tv = TestClient(server.create_tv_app())
    r = tv.get("/api/tv/frigate/events", headers={"x-device-token": token})
    assert r.status_code == 404 and "Cameras need Frigate" in r.text


def test_the_rtsp_port_is_kept_and_reported(admin_client, app):
    config = app.state.ctx.frigate_config
    config.save("http://nvr.example:5000", rtsp_port=18554)
    config.save("http://nvr.example:5000", verified=True)  # a re-probe keeps it
    assert config.rtsp_port() == 18554
    assert config.to_public()["rtsp_port"] == 18554
    restream = app.state.ctx.frigate._restream_url("porch")  # noqa: SLF001
    assert restream == "rtsp://nvr.example:18554/porch"


# --- live video as HLS (an Apple TV) ---------------------------------------


class Hls:
    def __init__(self):
        self.asked: list[str] = []

    @staticmethod
    def available() -> bool:
        return True

    async def playlist(self, stream):
        from homeframe.frigate.hls import HlsBusy, HlsUnavailable

        self.asked.append(stream)
        if stream == "busy_main":
            raise HlsBusy("too many live streams at once")
        if stream == "dark_main":
            raise HlsUnavailable("stream 'dark_main' gave no picture")
        return '#EXTM3U\n#EXT-X-MAP:URI="live/init.mp4"\n#EXTINF:1.0,\nlive/seg00001.m4s\n'

    async def segment(self, stream, name):
        from homeframe.frigate.hls import HlsUnavailable

        if name == "seg00009.m4s":
            raise HlsUnavailable("no such segment")
        kind = "video/mp4" if name == "init.mp4" else "video/iso.segment"
        return f"{stream}:{name}".encode(), kind


class LiveFrigate(Frigate):
    def __init__(self):
        self.hls = Hls()

    def cached_cameras(self):
        return [SimpleNamespace(name=n, enabled=True) for n in ("porch", "garden", "busy", "dark")]

    async def camera(self, name):
        if name == "garden":  # Frigate has it, with no stream to restream
            return SimpleNamespace(default_stream=None)
        return SimpleNamespace(default_stream=f"{name}_main")


def _live(admin_client, monkeypatch, cameras):
    token = _new_tv(admin_client, "lounge")
    r = admin_client.put("/api/tv-hub/tvs/lounge/config",
                         json={"cameras_mode": "chosen", "cameras": cameras})
    assert r.status_code == 200, r.text
    frigate = LiveFrigate()
    monkeypatch.setattr(defaults, "_frigate", frigate)
    monkeypatch.setattr(defaults, "_frigate_config",
                        SimpleNamespace(get=lambda: SimpleNamespace(base_url="http://nvr")))
    return TestClient(server.create_tv_app()), {"x-device-token": token}, frigate


def test_a_tv_plays_a_camera_it_shows_as_hls(admin_client, monkeypatch):
    tv, key, frigate = _live(admin_client, monkeypatch, ["porch", "garden"])
    r = tv.get("/api/tv/frigate/porch/live.m3u8", headers=key)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    assert "live/seg00001.m4s" in r.text and r.headers["cache-control"] == "no-store"
    assert frigate.hls.asked == ["porch_main"]
    init = tv.get("/api/tv/frigate/porch/live/init.mp4", headers=key)
    assert init.status_code == 200 and init.content == b"porch_main:init.mp4"
    assert init.headers["content-type"] == "video/mp4"
    segment = tv.get("/api/tv/frigate/porch/live/seg00001.m4s", headers=key)
    assert segment.content == b"porch_main:seg00001.m4s"
    assert tv.get("/api/tv/frigate/porch/live/seg00009.m4s", headers=key).status_code == 404
    # Nothing but the stream's own files.
    for name in ("live.m3u8", "seg1.ts", "init.mp4.bak"):
        assert tv.get(f"/api/tv/frigate/porch/live/{name}", headers=key).status_code == 404
    # The config says where: the Apple TV app plays it from there.
    cfg = tv.get("/api/tv/config", headers=key).json()["config"]
    assert cfg["camera_live_base"] == "/api/tv/frigate"


def test_live_video_is_only_for_the_tv_and_the_cameras_it_shows(admin_client, monkeypatch):
    tv, key, frigate = _live(admin_client, monkeypatch, ["porch", "garden"])
    assert tv.get("/api/tv/frigate/porch/live.m3u8").status_code == 401
    assert tv.get("/api/tv/frigate/porch/live/init.mp4").status_code == 401
    wrong = {"x-device-token": "not-a-token"}
    assert tv.get("/api/tv/frigate/porch/live.m3u8", headers=wrong).status_code == 401
    # A camera Frigate has that this TV was not given: not its stream, not its segments.
    assert tv.get("/api/tv/frigate/busy/live.m3u8", headers=key).status_code == 404
    assert tv.get("/api/tv/frigate/busy/live/init.mp4", headers=key).status_code == 404
    assert tv.get("/api/tv/frigate/nowhere/live.m3u8", headers=key).status_code == 404
    # One it shows that has no stream: said, so the TV keeps its stills.
    assert tv.get("/api/tv/frigate/garden/live.m3u8", headers=key).status_code == 404
    assert frigate.hls.asked == []


def test_a_stream_that_cannot_start_is_refused_not_hung(admin_client, monkeypatch):
    tv, key, _ = _live(admin_client, monkeypatch, ["busy", "dark"])
    assert tv.get("/api/tv/frigate/busy/live.m3u8", headers=key).status_code == 429
    r = tv.get("/api/tv/frigate/dark/live.m3u8", headers=key)
    assert r.status_code == 502 and "no picture" in r.text


def test_no_live_base_without_frigate_or_ffmpeg(admin_client, monkeypatch):
    token = _new_tv(admin_client, "lounge")
    tv = TestClient(server.create_tv_app())
    monkeypatch.setattr(defaults, "_frigate_config", SimpleNamespace(get=lambda: None))
    cfg = tv.get("/api/tv/config", headers={"x-device-token": token}).json()["config"]
    assert cfg["camera_live_base"] == ""
    frigate = LiveFrigate()
    frigate.hls.available = lambda: False
    monkeypatch.setattr(defaults, "_frigate", frigate)
    monkeypatch.setattr(defaults, "_frigate_config",
                        SimpleNamespace(get=lambda: SimpleNamespace(base_url="http://nvr")))
    assert defaults.live_base() == ""


class Profiles:
    """The house's profiles as the check reads them: the `guest` TV is refused the cameras."""

    def __init__(self, refused: str):
        self.refused = refused
        self.asked: list[tuple[str, list[str]]] = []

    def check_route(self, caller, categories, path):
        self.asked.append((caller, categories))
        return "cameras" if caller == self.refused and "cameras" in categories else None


def test_a_guest_tv_gets_no_stills_events_or_cameras(admin_client, monkeypatch):
    from homeframe.tv import tv_api
    from tests.integration.test_permissions_enforcement import assign

    tv, key = _signed_in(admin_client, monkeypatch)
    monkeypatch.setattr(tv_api, "permissions", admin_client.raw.app.state.ctx.permissions)
    normal = tv.get("/api/tv/config", headers=key).json()["config"]
    assert normal["cameras"] == ["porch", "garden"] and normal["camera_snapshot_base"]
    assert tv.get("/api/tv/frigate/porch/latest.webp", headers=key).status_code == 200

    assign(admin_client, screens={"tv:lounge": {"profile": "guest"}})
    assert tv.get("/api/tv/frigate/porch/latest.webp", headers=key).status_code == 403
    assert tv.get("/api/tv/frigate/events", headers=key).status_code == 403
    assert tv.get("/api/tv/frigate/porch/live.m3u8", headers=key).status_code == 403
    cfg = tv.get("/api/tv/config", headers=key).json()["config"]
    assert cfg["cameras"] == [] and cfg["camera_favorites"] == [] and cfg["camera_names"] == {}
    for base in ("camera_snapshot_base", "camera_stream_base", "camera_live_base"):
        assert cfg[base] == "", base

    # An Adult profile for the same TV: its cameras again.
    assign(admin_client, screens={"tv:lounge": {"profile": "adult"}})
    assert tv.get("/api/tv/frigate/porch/latest.webp", headers=key).status_code == 200
    assert tv.get("/api/tv/config", headers=key).json()["config"]["cameras"] == ["porch", "garden"]


def test_a_profile_without_the_cameras_gets_no_live_video(admin_client, monkeypatch):
    tv, key, frigate = _live(admin_client, monkeypatch, ["porch"])
    from homeframe.tv import tv_api

    monkeypatch.setattr(tv_api, "permissions", Profiles(refused="tv:lounge"))
    assert tv.get("/api/tv/frigate/porch/live.m3u8", headers=key).status_code == 403
    assert tv.get("/api/tv/frigate/porch/live/init.mp4", headers=key).status_code == 403
    assert tv_api.permissions.asked[0] == ("tv:lounge", ["cameras"])
    assert frigate.hls.asked == []
    # The same profile check lets an Adult TV through.
    monkeypatch.setattr(tv_api, "permissions", Profiles(refused="tv:someone-else"))
    assert tv.get("/api/tv/frigate/porch/live.m3u8", headers=key).status_code == 200


def test_the_upstream_is_built_from_frigates_stream_never_the_request(admin_client, monkeypatch):
    tv, key, frigate = _live(admin_client, monkeypatch, ["porch"])
    # Whatever the request says, only a camera this TV shows reaches the restreams,
    # and then only as Frigate's own stream name for it.
    for path in ("porch%2F..%2Fadmin/live.m3u8", "..%2Fporch/live.m3u8", "porch%3Fx=1/live.m3u8",
                 "rtsp:%2F%2Felsewhere/live.m3u8", "porch/live/..%2F..%2Fetc%2Fpasswd",
                 "porch/live/seg00001.m4s%3Fx"):
        assert tv.get(f"/api/tv/frigate/{path}", headers=key).status_code in (404, 405), path
    assert frigate.hls.asked == []
