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
    async def snapshot(self, camera, *, height=None):
        return b"jpeg-of-" + camera.encode(), "image/jpeg"

    async def events(self, *, limit=20):
        return [{"camera": "porch", "label": "person", "start_time": 1.0}][:limit]


def test_a_tv_with_its_token_gets_snapshots_and_events(admin_client, monkeypatch):
    token = _new_tv(admin_client, "lounge")
    monkeypatch.setattr(defaults, "_frigate", Frigate())
    monkeypatch.setattr(defaults, "_frigate_config",
                        SimpleNamespace(get=lambda: SimpleNamespace(base_url="http://nvr")))
    tv = TestClient(server.create_tv_app())
    assert tv.get("/api/tv/frigate/porch/latest.webp").status_code == 401
    r = tv.get("/api/tv/frigate/porch/latest.webp?h=360", headers={"x-device-token": token})
    assert r.status_code == 200 and r.content == b"jpeg-of-porch"
    events = tv.get("/api/tv/frigate/events?limit=60", headers={"x-device-token": token})
    assert events.json()[0]["camera"] == "porch"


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
