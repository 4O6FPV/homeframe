"""iCloud shared albums by public link (standalone/icloud_album.py). No network."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from homeframe.standalone import icloud_album

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"
STREAM = json.loads((FIXTURES / "icloud_webstream.json").read_text())
URLS = json.loads((FIXTURES / "icloud_webasseturls.json").read_text())


def test_the_token_comes_from_the_link() -> None:
    assert (
        icloud_album.token_from_link("https://www.icloud.com/sharedalbum/#B0aG6XBubG3Rt2Z")
        == "B0aG6XBubG3Rt2Z"
    )
    assert icloud_album.token_from_link("B0aG6XBubG3Rt2Z") == "B0aG6XBubG3Rt2Z"
    for bad in ("", "https://www.icloud.com/sharedalbum/#../../etc", "https://example.com"):
        with pytest.raises(icloud_album.AlbumError):
            icloud_album.token_from_link(bad)


def test_the_partition_host_is_a_sharedstreams_host() -> None:
    host = icloud_album.host_for("B0aG6XBubG3Rt2Z")
    # A whole host name, read as one: `pNN-sharedstreams` directly under icloud.com.
    assert urlsplit(f"https://{host}/").hostname == host
    first, *parent = host.split(".")
    assert parent == ["icloud", "com"]
    assert re.fullmatch(r"p\d\d-sharedstreams", first)


def test_the_stream_skips_videos_and_picks_a_screen_sized_rendition() -> None:
    name, photos = icloud_album.parse_stream(STREAM)
    assert name == "Family frame"
    assert [p["checksum"] for p in photos] == ["0aaa2", "0bbb2"]
    assert photos[0]["caption"] == "Pumpkin patch"
    assert (photos[1]["width"], photos[1]["height"]) == (1536, 2048)


def test_download_urls_only_point_at_apple() -> None:
    urls = icloud_album.parse_asset_urls(URLS)
    assert urls == {
        "0aaa2": "https://cvws.icloud-content.com/S/AAAA/IMG_0001.JPG?o=abc",
        "0bbb2": "https://cvws.icloud-content.com/S/BBBB/IMG_0002.JPG?o=def",
    }


async def test_reading_an_album_follows_apples_partition_redirect() -> None:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.url.host}{request.url.path}")
        if request.url.host != "p42-sharedstreams.icloud.com":
            return httpx.Response(330, json={"X-Apple-MMe-Host": "p42-sharedstreams.icloud.com"})
        if request.url.path.endswith("/webstream"):
            return httpx.Response(200, json=STREAM)
        return httpx.Response(200, json=URLS)

    album = await icloud_album.read_album(
        "https://www.icloud.com/sharedalbum/#B0aG6XBubG3Rt2Z", transport=httpx.MockTransport(answer)
    )
    assert album["name"] == "Family frame"
    assert [p["url"] for p in album["photos"]] == [
        "https://cvws.icloud-content.com/S/AAAA/IMG_0001.JPG?o=abc",
        "https://cvws.icloud-content.com/S/BBBB/IMG_0002.JPG?o=def",
    ]
    assert asked[1:] == [
        "p42-sharedstreams.icloud.com/B0aG6XBubG3Rt2Z/sharedstreams/webstream",
        "p42-sharedstreams.icloud.com/B0aG6XBubG3Rt2Z/sharedstreams/webasseturls",
    ]


async def test_a_private_album_says_to_turn_on_public_website() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    with pytest.raises(icloud_album.AlbumError) as caught:
        await icloud_album.read_album("B0aG6XBubG3Rt2Z", transport=transport)
    assert caught.value.code == "not_public"


async def test_a_redirect_somewhere_else_is_refused() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(330, json={"X-Apple-MMe-Host": "evil.example.com"})
    )
    with pytest.raises(icloud_album.AlbumError):
        await icloud_album.read_album("B0aG6XBubG3Rt2Z", transport=transport)
