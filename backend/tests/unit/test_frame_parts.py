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
    monkeypatch.setattr(library, "_immich_version", ("", 0.0, None))
    library._info_cache.clear()
    return seen


async def test_favorites_are_searched_page_by_page(immich) -> None:
    assert await library.immich_search({"isFavorite": True}) == ["a1", "a2"]
    # This server does not say its version: it is asked the older way.
    assert immich[0][0] == "/api/server/version"
    path, body = immich[1]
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


# --- Immich's structured search filter (3.2.0 and newer, #115) ------------------

#: The flat search fields Immich 3.2.0 deprecated: it answers 400 when one is
#: sent beside `filter`, `cursor` or `orderBy` (its MetadataSearchDto).
FLAT = {"albumIds", "personIds", "type", "isFavorite", "takenAfter", "takenBefore", "page",
        "withDeleted", "visibility"}
FILTER_KEYS = {"albumIds", "personIds", "type", "isFavorite", "takenAt", "trashedAt"}


@pytest.fixture
def immich_at(monkeypatch):
    """An Immich of a given version. From 3.2.0 it checks a search as the real
    one does and pages by cursor; before, it pages by number and (as the real
    one did) ignores a field it does not know rather than refusing it."""

    def start(version: tuple[int, int, int] | None) -> list[tuple[str, dict]]:
        seen: list[tuple[str, dict]] = []
        new = version is not None and version >= (3, 2, 0)

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content or b"{}")
            seen.append((request.url.path, body))
            if request.url.path == "/api/server/version":
                if version is None:
                    return httpx.Response(404)
                major, minor, patch = version
                return httpx.Response(200, json={"major": major, "minor": minor, "patch": patch})
            if request.url.path != "/api/search/metadata":
                return httpx.Response(404)
            if not new:
                page = body.get("page", 1)
                return httpx.Response(200, json={"assets": {
                    "items": [{"id": f"a{page}"}], "nextPage": "2" if page == 1 else None}})
            structured = {"filter", "cursor", "orderBy"} & set(body)
            if structured and FLAT & set(body):
                return httpx.Response(400, json={"message": "Deprecated field"})
            if set(body.get("filter") or {}) - FILTER_KEYS:
                return httpx.Response(400, json={"message": "Unrecognized key"})
            first = "cursor" not in body
            return httpx.Response(200, json={"assets": {
                "items": [{"id": "a1" if first else "a2"}],
                "nextCursor": "next" if first else None, "nextPage": None}})

        transport = httpx.MockTransport(handler)
        real = httpx.AsyncClient

        def client(*args, **kwargs):
            kwargs["transport"] = transport
            return real(*args, **kwargs)

        monkeypatch.setattr(library.httpx, "AsyncClient", client)
        monkeypatch.setattr(library, "immich_config", _Immich())
        monkeypatch.setattr(library, "status_board", None)
        # Nothing remembered from another test's server (put back afterwards).
        monkeypatch.setattr(library, "_immich_version", ("", 0.0, None))
        return seen

    return start


def _searches(seen: list[tuple[str, dict]]) -> list[dict]:
    return [body for path, body in seen if path == "/api/search/metadata"]


@pytest.mark.parametrize("version", [(3, 2, 0), (3, 4, 2), (4, 0, 0)])
async def test_a_newer_immich_is_searched_with_its_filter_and_a_cursor(immich_at, version) -> None:
    seen = immich_at(version)
    assert await library.immich_search({"isFavorite": True}) == ["a1", "a2"]
    first, second = _searches(seen)
    assert first == {
        "filter": {
            "trashedAt": {"eq": None},
            "isFavorite": {"eq": True},
            "type": {"eq": "IMAGE"},
        },
        "size": 1000, "withExif": True, "withPeople": True,
    }
    assert second == {**first, "cursor": "next"}


@pytest.mark.parametrize("version", [None, (1, 142, 0), (2, 5, 0), (3, 1, 9)])
async def test_an_older_immich_is_searched_as_before(immich_at, version) -> None:
    """One that does not say its version too. Never `filter`: an older Immich
    ignores it and would answer with every photo it has."""
    seen = immich_at(version)
    assert await library.immich_search({"isFavorite": True}) == ["a1", "a2"]
    first, second = _searches(seen)
    assert first == {"isFavorite": True, "type": "IMAGE", "page": 1,
                     "size": 1000, "withExif": True, "withPeople": True}
    assert second == {**first, "page": 2}


async def test_a_persons_clips_on_a_newer_immich(immich_at) -> None:
    seen = immich_at((3, 4, 2))
    await library.immich_clips({"personIds": ["p1"]})
    assert _searches(seen)[0]["filter"] == {
        "trashedAt": {"eq": None}, "personIds": {"any": ["p1"]}, "type": {"eq": "VIDEO"}}


async def test_the_version_is_asked_once_not_before_every_search(immich_at) -> None:
    seen = immich_at((3, 4, 2))
    await library.immich_search({"isFavorite": True})
    await library.immich_search({"albumIds": ["alb"]})
    assert [path for path, _ in seen].count("/api/server/version") == 1


async def test_one_that_did_not_say_its_version_is_asked_again_later(immich_at) -> None:
    seen = immich_at(None)
    await library.immich_search({"isFavorite": True})
    await library.immich_search({"isFavorite": True})
    assert [path for path, _ in seen].count("/api/server/version") == 1
    address, read, version = library._immich_version
    library._immich_version = (address, read - library.VERSION_RETRY_SECONDS, version)
    await library.immich_search({"isFavorite": True})
    assert [path for path, _ in seen].count("/api/server/version") == 2


def test_each_search_homeframe_makes_has_its_filter() -> None:
    assert library.search_filter({"albumIds": ["alb"], "type": "IMAGE"}) == {
        "trashedAt": {"eq": None}, "albumIds": {"any": ["alb"]}, "type": {"eq": "IMAGE"}}
    # Photos from around a date (the memories): one range on when they were taken.
    assert library.search_filter({
        "takenAfter": "2024-07-01T00:00:00.000Z", "takenBefore": "2024-07-08T23:59:59.999Z",
        "type": "IMAGE",
    }) == {
        "trashedAt": {"eq": None}, "type": {"eq": "IMAGE"},
        "takenAt": {"gte": "2024-07-01T00:00:00.000Z", "lte": "2024-07-08T23:59:59.999Z"},
    }
    # A search with no filter written for it is an error here, not a wider search there.
    with pytest.raises(NotImplementedError):
        library.search_filter({"city": "Portland"})

