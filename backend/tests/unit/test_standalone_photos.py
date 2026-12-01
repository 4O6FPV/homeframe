"""Photos without Immich: albums from a link, the crop point, the photo of the day. No network."""

from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from PIL import Image

from homeframe.pictures import focus, remote

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"


def _jpeg(width: int, height: int, spot: tuple[int, int] | None = None) -> bytes:
    """A plain picture, with a busy square at `spot` (what the focus should find)."""
    image = Image.new("RGB", (width, height), (120, 160, 200))
    if spot:
        for x in range(spot[0] - 20, spot[0] + 20):
            for y in range(spot[1] - 20, spot[1] + 20):
                if 0 <= x < width and 0 <= y < height:
                    image.putpixel((x, y), (255, 255, 255) if (x // 4 + y // 4) % 2 else (0, 0, 0))
    out = io.BytesIO()
    image.save(out, "JPEG")
    return out.getvalue()


@pytest.fixture(autouse=True)
def _cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(remote, "cache_dir", lambda: str(tmp_path))
    remote._index.clear()
    remote._albums.clear()
    return tmp_path


def test_picture_links_are_read_one_per_line() -> None:
    text = "https://a.example/1.jpg\n  not a link\nhttps://a.example/1.jpg\nhttp://b.example/2.png\nftp://x"
    assert remote.parse_links(text) == ["https://a.example/1.jpg", "http://b.example/2.png"]


async def test_a_links_album_downloads_each_picture_once_and_keeps_it(_cache: Path) -> None:
    album = {"id": "a1", "kind": "links", "source": "https://pics.example/one.jpg"}
    keys = await remote.album_keys(album)
    assert keys == [remote.key_for("https://pics.example/one.jpg")]
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, content=_jpeg(4000, 3000))

    transport = httpx.MockTransport(answer)
    path = await remote.image_path(keys[0], transport=transport)
    assert path and Path(path).exists()
    with Image.open(path) as kept:
        assert max(kept.size) == remote.MAX_SIDE
        assert kept.format == "WEBP"
    assert await remote.image_path(keys[0], transport=transport) == path
    assert asked == ["https://pics.example/one.jpg"]


async def test_what_is_not_a_picture_is_not_kept(_cache: Path) -> None:
    keys = await remote.album_keys({"id": "a2", "kind": "links", "source": "https://pics.example/page"})
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=b"<html>hi</html>"))
    assert await remote.image_path(keys[0], transport=transport) is None
    assert await remote.image_path("../../etc/passwd") is None


async def test_an_icloud_album_keeps_its_photos_when_apple_stops_answering() -> None:
    stream = json.loads((FIXTURES / "icloud_webstream.json").read_text())
    calls = {"n": 0}

    async def reader(link: str) -> dict:
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("Apple changed something")
        return {"name": "Family frame", "photos": [
            {"guid": p["photoGuid"], "checksum": "c", "url": f"https://cvws.icloud-content.com/{i}"}
            for i, p in enumerate(stream["photos"][:2])]}

    album = {"id": "ic", "kind": "icloud", "source": "https://www.icloud.com/sharedalbum/#B0aG6XBubG3Rt2Z"}
    first = await remote.album_keys(album, reader=reader)
    assert len(first) == 2
    remote._albums["ic"] = (0.0, first, "")  # stale
    assert await remote.album_keys(album, reader=reader) == first
    assert remote.album_error("ic") == "Apple changed something"


def test_the_focus_finds_the_busy_part_and_stays_off_the_edges(tmp_path: Path) -> None:
    with Image.open(io.BytesIO(_jpeg(600, 900, spot=(450, 150)))) as image:
        x, y = focus.point_of(image)
    # Right of and above the middle, pulled a little towards it.
    assert x > 55 and y < 40
    with Image.open(io.BytesIO(_jpeg(600, 400))) as plain:
        assert focus.point_of(plain) == focus.PRIOR
    path = tmp_path / "p.jpg"
    path.write_bytes(_jpeg(800, 600, spot=(100, 500)))
    point = focus.work_out(str(tmp_path), "u/p", str(path))
    assert point and focus.known(str(tmp_path), "u/p") == point
    assert focus.LIMIT[0] <= point[0] <= focus.LIMIT[1]


def test_the_photo_of_the_day_leads_and_changes_daily() -> None:
    from homeframe.api.photos import photo_of_the_day

    entries = [{"id": f"u_{i}"} for i in range(5)]
    today = photo_of_the_day(entries, date(2026, 12, 1))
    tomorrow = photo_of_the_day(entries, date(2026, 12, 2))
    assert sorted(e["id"] for e in today) == sorted(e["id"] for e in entries)
    assert today[0] != tomorrow[0]
    assert photo_of_the_day(entries, date(2026, 12, 1)) == today
    assert photo_of_the_day([], date(2026, 12, 1)) == []


async def test_the_focus_is_learned_by_one_worker_and_a_broken_picture_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from homeframe.api import photos

    good = tmp_path / "good.jpg"
    good.write_bytes(_jpeg(400, 300, spot=(300, 100)))
    asked: list[str] = []

    async def image_path(kind: str, name: str, size: str) -> str | None:
        asked.append(name)
        return str(good) if name == "good" else None

    monkeypatch.setattr(photos.library, "cache_dir", lambda: str(tmp_path))
    monkeypatch.setattr(photos.library, "image_path", image_path)
    monkeypatch.setattr(photos, "_FOCUS_FAILED", {})
    monkeypatch.setattr(photos, "_FOCUS_TASKS", set())
    entries = lambda: [{"id": "u_good"}, {"id": "u_broken"}]  # noqa: E731
    photos.with_focus(entries())
    # A second poll while the first batch runs starts no second worker.
    photos.with_focus(entries())
    assert len(photos._FOCUS_TASKS) == 1
    await asyncio.gather(*photos._FOCUS_TASKS)
    assert sorted(asked) == ["broken", "good"]
    shown = photos.with_focus(entries())
    assert "focus" in shown[0] and "focus" not in shown[1]
    # The broken one is not asked again on the next poll: it waits hours.
    assert not photos._FOCUS_TASKS
    assert json.loads((tmp_path / "focus.json").read_text())["u/good"]
