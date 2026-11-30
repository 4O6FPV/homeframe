"""Covers shrunk by the server (media/covers.py)."""

import asyncio
import hashlib

import pytest

from homeframe.media import covers


def test_widths_round_up_to_a_stored_size():
    assert covers.nearest_width(55) == 128
    assert covers.nearest_width(160) == 256
    assert covers.nearest_width(5000) == 512


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/a.jpg", "http://192.0.2.20:8123/local/x.png", "http://localhost/x.jpg",
    "file:///etc/passwd", "ftp://example.com/a.jpg", "not a url",
])
def test_the_house_network_and_odd_schemes_are_refused(tmp_path, url):
    with pytest.raises(covers.CoverError):
        asyncio.run(covers.cover(url, 256, tmp_path))


def test_a_stored_cover_is_served_without_fetching(tmp_path, monkeypatch):
    url = "https://i.scdn.co/image/abc"
    key = hashlib.sha256(url.encode()).hexdigest()
    (tmp_path / key[:2]).mkdir()
    (tmp_path / key[:2] / f"{key}-256.jpg").write_bytes(b"jpeg")

    async def no_fetch(_url):
        raise AssertionError("fetched although cached")

    monkeypatch.setattr(covers, "_fetch", no_fetch)
    assert asyncio.run(covers.cover(url, 200, tmp_path)) == b"jpeg"


def test_a_large_cover_comes_back_small(tmp_path, monkeypatch):
    import io

    import httpx
    from PIL import Image

    big = io.BytesIO()
    Image.new("RGB", (640, 640), (200, 30, 30)).save(big, "PNG")

    async def fetch(url):
        return httpx.Response(200, headers={"content-type": "image/png"}, content=big.getvalue())

    monkeypatch.setattr(covers, "_fetch", fetch)
    out = asyncio.run(covers.cover("https://i.scdn.co/image/big", 128, tmp_path))
    assert Image.open(io.BytesIO(out)).size == (128, 128)
