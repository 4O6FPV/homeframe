"""A Frame's parts that need no server: its settings, the tone of a photo's
corners (pictures/tone.py), the blurred fill, and Immich's favorites, people
and photo dates (pictures/library.py)."""

from __future__ import annotations

import json

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from homeframe.models.frame import FrameSettings
from homeframe.pictures import library, tone

# --- settings ---------------------------------------------------------------------


def test_the_defaults_are_a_quiet_frame() -> None:
    settings = FrameSettings()
    assert settings.transition == "crossfade" and settings.fit == "auto"
    assert settings.extras.time and not settings.extras.weather and not settings.extras.caption
    assert settings.night == "off" and settings.follow_house_night
    assert settings.presence_minutes == 0
    # #55: a new order every round, and portraits in pairs, unless asked otherwise.
    assert settings.order == "shuffle" and settings.pair_portraits


@pytest.mark.parametrize("bad", [
    {"dim_start": "20:00"},                       # half a window
    {"night_start": "22:00", "night_end": None},
    {"albums": ["Not An Id!"]},
    {"calendars": ["not an entity"]},
    {"transition": "spin"},
    {"interval_seconds": 2},
])
def test_nonsense_is_refused(bad) -> None:
    with pytest.raises(ValidationError):
        FrameSettings.model_validate(bad)


def test_albums_are_kept_once_in_order() -> None:
    assert FrameSettings(albums=["b", "a", "b"]).albums == ["b", "a"]


# --- tone ---------------------------------------------------------------------------


def _picture(path, top=(250, 250, 245), bottom=(10, 20, 30)):
    image = Image.new("RGB", (400, 300), top)
    image.paste(Image.new("RGB", (400, 150), bottom), (0, 150))
    image.save(path, "JPEG")
    return path


def test_a_light_sky_and_a_dark_ground_get_their_own_words(tmp_path) -> None:
    found = tone.work_out(str(tmp_path), "u/x", str(_picture(tmp_path / "p.jpg")))
    luminance_top, busy_top, deep, pale = found["tl"]
    luminance_bottom = found["bl"][0]
    assert luminance_top > 0.8 and luminance_bottom < 0.05
    assert busy_top < 0.05                         # an even sky is quiet
    assert deep.startswith("#") and pale.startswith("#")
    # Kept, and read back after a restart from the file.
    tone.flush(str(tmp_path))
    data = json.loads((tmp_path / "tone.json").read_text())
    assert data["u/x"]["tl"][0] == luminance_top
    assert tone.known(str(tmp_path), "u/x") == found


def test_an_unreadable_picture_has_no_tone(tmp_path) -> None:
    (tmp_path / "bad.jpg").write_bytes(b"not a picture")
    assert tone.work_out(str(tmp_path), "u/bad", str(tmp_path / "bad.jpg")) is None


def test_the_blurred_fill_is_tiny(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(library, "cache_dir", lambda: str(tmp_path / "cache"))
    out = library.blur_rendition(str(_picture(tmp_path / "p.jpg")), "u-p")
    with Image.open(out) as image:
        assert image.width <= library.BLUR_WIDTH


# --- Immich: favorites, people, a photo's date and place ----------------------------


class _Immich:
    def url(self) -> str:
        return "http://immich.test"

    def api_key(self) -> str:
        return "key"


@pytest.fixture
def immich(monkeypatch):
    seen: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        seen.append((request.url.path, body))
        if request.url.path == "/api/search/metadata":
            page = body.get("page", 1)
            items = [{"id": f"a{page}"}]
            return httpx.Response(200, json={"assets": {
                "items": items, "nextPage": "2" if page == 1 else None}})
        if request.url.path == "/api/people":
            return httpx.Response(200, json={"people": [
                {"id": "p1", "name": "Alex"}, {"id": "p2", "name": ""},
                {"id": "p3", "name": "Sam", "isHidden": True}]})
        if request.url.path.startswith("/api/assets/"):
            return httpx.Response(200, json={
                "localDateTime": "2024-07-04T18:30:00.000Z",
                "exifInfo": {"city": "Portland", "state": "Oregon", "country": "USA"}})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = transport
        return real(*args, **kwargs)

    monkeypatch.setattr(library.httpx, "AsyncClient", client)
    monkeypatch.setattr(library, "immich_config", _Immich())
    monkeypatch.setattr(library, "status_board", None)
    library._info_cache.clear()
    return seen


async def test_favorites_are_searched_page_by_page(immich) -> None:
    assert await library.immich_search({"isFavorite": True}) == ["a1", "a2"]
    path, body = immich[0]
    assert path == "/api/search/metadata" and body["isFavorite"] is True
    assert body["type"] == "IMAGE"


async def test_only_named_visible_people_are_offered(immich) -> None:
    assert await library.immich_people() == [{"id": "p1", "name": "Alex"}]


async def test_a_photos_date_and_place_come_from_immich_once(immich) -> None:
    info = await library.immich_photo_info("abc")
    assert info == {"taken": "2024-07-04", "place": "Portland, Oregon"}
    await library.immich_photo_info("abc")
    assert sum(1 for path, _ in immich if path.startswith("/api/assets/")) == 1


async def test_without_immich_there_is_nothing(monkeypatch) -> None:
    monkeypatch.setattr(library, "immich_config", None)
    library._info_cache.clear()
    assert await library.immich_search({"isFavorite": True}) == []
    assert await library.immich_people() == []
    assert await library.immich_photo_info("abc") is None
