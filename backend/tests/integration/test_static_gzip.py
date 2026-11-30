"""The shell's scripts and the bundle leave compressed (core/compress.py); the API does not."""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_static_scripts_are_gzipped_for_a_browser_that_asks(app) -> None:
    with TestClient(app) as client:
        page = client.get("/pages/wall-boot.js", headers={"Accept-Encoding": "gzip"})
        assert page.status_code == 200
        assert page.headers.get("content-encoding") == "gzip"
        assert "hd-wall-last" in page.text  # decoded by the client as a browser would
        plain = client.get("/pages/wall-boot.js", headers={"Accept-Encoding": "identity"})
        assert plain.headers.get("content-encoding") is None


def test_the_api_is_left_alone(app) -> None:
    with TestClient(app) as client:
        r = client.get("/healthz", headers={"Accept-Encoding": "gzip"})
        assert r.headers.get("content-encoding") is None
