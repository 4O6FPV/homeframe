"""The media command center's backend — #111.

Four things worth protecting hardest:

1. The Overseerr API key never comes back out of any endpoint.
2. The poster proxy can only be steered at the configured Overseerr origin —
   an arbitrary URL, another host, or a traversal is refused before any fetch.
3. A request cannot be duplicated by a hammered button: the second identical
   POST is a 409 and Overseerr sees exactly one request.
4. Browsing Plex goes through Home Assistant, so no second Plex credential
   exists anywhere in the system.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha
from tests.doubles.mock_overseerr import (
    DEFAULT_API_KEY,
    MockOverseerr,
    mock_overseerr,
)


@pytest.fixture
def overseerr() -> MockOverseerr:
    with mock_overseerr() as server:
        yield server


@pytest.fixture
def configured(admin_client: AdminClient, overseerr: MockOverseerr) -> AdminClient:
    response = admin_client.post(
        "/api/media/config",
        json={"base_url": overseerr.base_url, "api_key": DEFAULT_API_KEY},
    )
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True
    return admin_client


# --- configuration ----------------------------------------------------------


def test_the_api_key_never_comes_back_out(configured: AdminClient) -> None:
    body = configured.get("/api/media/config").json()
    assert body == {
        "configured": True,
        "base_url": body["base_url"],  # the URL is fine to show
        "verified": True,
        "has_api_key": True,
    }
    assert DEFAULT_API_KEY not in str(body)


def test_saving_proves_the_connection_and_reports_the_version(
    admin_client: AdminClient, overseerr: MockOverseerr
) -> None:
    body = admin_client.post(
        "/api/media/config",
        json={"base_url": overseerr.base_url, "api_key": DEFAULT_API_KEY},
    ).json()
    assert body["ok"] is True
    assert body["version"] == "1.33.2"
    assert body["connection"]["verified"] is True


def test_a_rejected_key_is_saved_but_not_verified(
    admin_client: AdminClient, overseerr: MockOverseerr
) -> None:
    # Kept, not discarded: the URL is probably right. Same contract as music.
    body = admin_client.post(
        "/api/media/config",
        json={"base_url": overseerr.base_url, "api_key": "wrong-key"},
    ).json()
    assert body["ok"] is False
    assert body["code"] == "invalid_key"
    assert body["connection"]["configured"] is True
    assert body["connection"]["verified"] is False


def test_saving_only_the_url_keeps_the_key(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    # The admin form shows "key stored", so a URL-only save sends no key —
    # and must not log the house out of Overseerr.
    body = configured.post(
        "/api/media/config", json={"base_url": overseerr.base_url}
    ).json()
    assert body["ok"] is True
    assert body["connection"]["has_api_key"] is True


def test_clearing_removes_the_key_not_just_the_url(configured: AdminClient) -> None:
    configured.delete("/api/media/config")
    body = configured.get("/api/media/config").json()
    assert body["configured"] is False
    assert body["has_api_key"] is False


def test_configuration_is_admin_only(configured: AdminClient) -> None:
    with without_session(configured) as anonymous:
        assert anonymous.get("/api/media/config").status_code == 401
        # 401 without a session; the CSRF layer may answer 403 first on a
        # mutating verb. Either way: refused.
        assert anonymous.delete("/api/media/config").status_code in (401, 403)


def test_a_bad_url_is_refused_before_being_stored(admin_client: AdminClient) -> None:
    response = admin_client.post(
        "/api/media/config", json={"base_url": "not a url", "api_key": "k"}
    )
    assert response.status_code == 422


# --- status -----------------------------------------------------------------


def test_status_never_errors_even_with_nothing_configured(
    admin_client: AdminClient,
) -> None:
    body = admin_client.get("/api/media/status").json()
    assert body["available"] is False


def test_status_reports_available_once_configured(configured: AdminClient) -> None:
    body = configured.get("/api/media/status").json()
    assert body == {"available": True, "version": "1.33.2"}


# --- search -----------------------------------------------------------------


def test_search_returns_what_the_card_renders(configured: AdminClient) -> None:
    body = configured.get("/api/media/search", params={"q": "dune"}).json()
    assert body["results"] == [
        {
            "media_type": "movie",
            "tmdb_id": 693134,
            "title": "Dune: Part Two",
            "year": "2024",
            "overview": "The one about Dune: Part Two.",
            "poster": "/dune2poster.jpg",
            "status": "available",
        }
    ]


@pytest.mark.parametrize(
    ("query", "expected_status"),
    [
        ("dune", "available"),       # on Plex (5)
        ("fall", "requested"),       # pending approval (2)
        ("civil", "not_requested"),  # Overseerr has never seen it
        ("from", "partial"),         # some seasons (4)
    ],
)
def test_the_status_enum_becomes_words_a_card_can_show(
    configured: AdminClient, query: str, expected_status: str
) -> None:
    body = configured.get("/api/media/search", params={"q": query}).json()
    assert body["results"][0]["status"] == expected_status


def test_a_title_with_spaces_and_an_apostrophe_is_searched(configured: AdminClient) -> None:
    # Overseerr refuses a query with "+" for a space or a bare apostrophe
    # (2026-11-01: every multi-word seasonal suggestion came back "not found").
    response = configured.get("/api/media/search", params={"q": "dune the director's cut"})
    assert response.status_code == 200, response.text
    assert response.json()["results"]


def test_people_results_are_dropped(configured: AdminClient) -> None:
    # You cannot request an actor; a person card with a request button is a
    # button that can only fail.
    body = configured.get("/api/media/search", params={"q": "ryan"}).json()
    assert [r["media_type"] for r in body["results"]] == ["movie"]


def test_an_empty_query_is_refused_before_overseerr(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    seen_before = len(overseerr.requests)
    assert configured.get("/api/media/search", params={"q": ""}).status_code == 422
    assert len(overseerr.requests) == seen_before


def test_search_without_configuration_is_a_503_with_a_code(
    admin_client: AdminClient,
) -> None:
    response = admin_client.get("/api/media/search", params={"q": "dune"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "not_configured"


def test_a_dead_overseerr_is_distinguishable_from_a_bad_key(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    # One sends somebody to check a container, the other to the settings page.
    overseerr.fail_all = True
    response = configured.get("/api/media/search", params={"q": "dune"})
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "upstream"

    overseerr.fail_all = False
    overseerr.reject_key = True
    response = configured.get("/api/media/search", params={"q": "dune"})
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "invalid_key"


# --- requesting -------------------------------------------------------------


def test_requesting_posts_the_overseerr_shape(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    response = configured.post(
        "/api/media/request", json={"media_type": "movie", "media_id": 929590}
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert overseerr.media_requests == [{"mediaType": "movie", "mediaId": 929590}]


def test_seasons_are_passed_through_for_a_series(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    configured.post(
        "/api/media/request",
        json={"media_type": "tv", "media_id": 124364, "seasons": [1, 2]},
    )
    assert overseerr.media_requests[-1] == {
        "mediaType": "tv",
        "mediaId": 124364,
        "seasons": [1, 2],
    }


@pytest.mark.adversarial
def test_a_hammered_request_button_produces_exactly_one_request(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    first = configured.post(
        "/api/media/request", json={"media_type": "movie", "media_id": 929590}
    )
    second = configured.post(
        "/api/media/request", json={"media_type": "movie", "media_id": 929590}
    )
    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "duplicate"
    # The dedup happened *here*: Overseerr saw one POST, not one POST and a 409.
    assert len(overseerr.media_requests) == 1
    assert [r for r in overseerr.requests if r[0] == "POST"] == [
        ("POST", "/api/v1/request")
    ]


@pytest.mark.adversarial
def test_a_request_someone_else_already_made_reads_as_duplicate(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    # Overseerr already holds a request for this media (made from its own UI).
    overseerr.existing_requests.add(("movie", 929590))
    response = configured.post(
        "/api/media/request", json={"media_type": "movie", "media_id": 929590}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "duplicate"


def test_an_unknown_media_type_is_refused(configured: AdminClient) -> None:
    response = configured.post(
        "/api/media/request", json={"media_type": "person", "media_id": 1}
    )
    assert response.status_code == 422


# --- the recently-added rail ------------------------------------------------


def test_recently_added_is_enriched_with_titles_and_posters(
    configured: AdminClient,
) -> None:
    # Overseerr's /media rows carry no title — the backend does the details
    # lookups so twenty tablets do not each crawl twenty detail pages.
    body = configured.get("/api/media/recent").json()
    assert [item["title"] for item in body["items"]] == ["Dune: Part Two", "From"]
    assert body["items"][0]["poster"] == "/dune2poster.jpg"
    assert body["items"][0]["status"] == "available"
    assert body["items"][1]["status"] == "partial"


def test_the_rail_is_cached_not_recrawled(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    configured.get("/api/media/recent")
    crawled = len(overseerr.requests)
    configured.get("/api/media/recent")
    assert len(overseerr.requests) == crawled


def test_a_missing_details_page_drops_the_item_not_the_rail(
    admin_client: AdminClient, overseerr: MockOverseerr
) -> None:
    overseerr.state.movie_details.clear()
    admin_client.post(
        "/api/media/config",
        json={"base_url": overseerr.base_url, "api_key": DEFAULT_API_KEY},
    )
    body = admin_client.get("/api/media/recent").json()
    assert [item["title"] for item in body["items"]] == ["From"]


def test_the_rail_survives_a_failing_refresh(
    configured: AdminClient, overseerr: MockOverseerr, app, monkeypatch
) -> None:
    """A rail that cached nothing on failure was an empty rail every time
    Overseerr hiccupped at the TTL — the titles that landed last week are
    still the titles that landed last week."""
    from tests.doubles.recording_log import RecordingLog

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.overseerr.client.log", recorder)
    first = configured.get("/api/media/recent").json()["items"]
    assert [item["title"] for item in first] == ["Dune: Part Two", "From"]

    overseerr.fail_all = True
    client = app.state.ctx.overseerr
    client._recent_at -= 301  # the cache aged out
    again = configured.get("/api/media/recent")
    assert again.status_code == 200
    assert again.json()["items"] == first
    assert recorder.count("overseerr_recent_stale") == 1

    # Inside the negative window nothing is dialled.
    dialled = len(overseerr.requests)
    assert configured.get("/api/media/recent").json()["items"] == first
    assert len(overseerr.requests) == dialled

    # Past it, one more attempt — still stale, still one line for the episode.
    client._recent_failed_at -= 61
    assert configured.get("/api/media/recent").json()["items"] == first
    assert len(overseerr.requests) > dialled
    assert recorder.count("overseerr_recent_stale") == 1


def test_details_are_fetched_a_few_at_a_time(
    admin_client: AdminClient, overseerr: MockOverseerr
) -> None:
    """Twenty serial detail lookups behind one lock made a slow Overseerr a
    slow rail for every tablet at once. At 0.2s a lookup the serial crawl is
    four seconds; four at a time it is one."""
    import time

    from tests.doubles.mock_overseerr import _media_record, _movie

    overseerr.state.recently_added = [
        _media_record(100_000 + i, "movie", 5) for i in range(20)
    ]
    for i in range(20):
        overseerr.state.movie_details[100_000 + i] = _movie(
            100_000 + i, f"Title {i}", "2024", f"/poster{i}.jpg", 5
        )
    overseerr.detail_delay = 0.2
    response = admin_client.post(
        "/api/media/config",
        json={"base_url": overseerr.base_url, "api_key": DEFAULT_API_KEY},
    )
    assert response.status_code == 200, response.text

    started = time.perf_counter()
    body = admin_client.get("/api/media/recent?limit=20").json()
    elapsed = time.perf_counter() - started

    assert [item["title"] for item in body["items"]] == [f"Title {i}" for i in range(20)]
    # Serial is 4.0s, four at a time is 1.0s: 3.0 tells them apart with room
    # for a loaded CI box (2.0 failed at 2.03s under load).
    assert elapsed < 3.0, f"{elapsed:.1f}s: the lookups ran one after another"


# --- the poster proxy -------------------------------------------------------


def test_a_poster_is_relayed_with_an_image_content_type(
    configured: AdminClient,
) -> None:
    response = configured.get("/api/media/poster", params={"path": "/dune2poster.jpg"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content[:3] == b"\xff\xd8\xff"  # JPEG magic number
    assert "max-age" in response.headers.get("cache-control", "")


def test_an_older_overseerr_s_poster_path_still_works(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    """Overseerr 1.33 moved the proxy under /tmdb; an older install keeps the old path."""
    overseerr.state.legacy_imageproxy = True
    response = configured.get("/api/media/poster", params={"path": "/dune2poster.jpg"})
    assert response.status_code == 200
    assert response.content[:3] == b"\xff\xd8\xff"


def test_with_overseerr_s_image_cache_off_posters_come_from_tmdb(
    configured: AdminClient, overseerr: MockOverseerr, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Image caching off: Overseerr's proxy 404s every poster; TMDB itself, keyless."""
    from homeframe.overseerr import client as overseerr_client

    monkeypatch.setattr(overseerr_client, "TMDB_IMAGE_BASE", overseerr.base_url)
    overseerr.state.image_caching = False
    response = configured.get("/api/media/poster", params={"path": "/dune2poster.jpg"})
    assert response.status_code == 200
    assert response.content[:3] == b"\xff\xd8\xff"
    assert len(overseerr.tmdb_requests) == 1
    assert not any(k.lower() == "x-api-key" for k in overseerr.tmdb_requests[0])


def test_posters_are_cached_after_the_first_fetch(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    configured.get("/api/media/poster", params={"path": "/dune2poster.jpg"})
    fetched = len(overseerr.requests)
    configured.get("/api/media/poster", params={"path": "/dune2poster.jpg"})
    assert len(overseerr.requests) == fetched


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "path",
    [
        "https://evil.example/steal.jpg",     # absolute URL
        "//evil.example/steal.jpg",           # protocol-relative
        "/../../etc/passwd",                  # traversal
        "/dune2poster.jpg?width=99999",       # query smuggling
        "/dune2poster.svg",                   # not a raster poster
        "/api/v1/settings/main",              # Overseerr's own API (key leak)
        "dune2poster.jpg",                    # no leading slash
    ],
)
def test_the_poster_proxy_refuses_anything_but_a_tmdb_poster_path(
    configured: AdminClient, overseerr: MockOverseerr, path: str
) -> None:
    fetched = len(overseerr.requests)
    response = configured.get("/api/media/poster", params={"path": path})
    assert response.status_code == 422, path
    # Refused before any fetch: the upstream never saw a request.
    assert len(overseerr.requests) == fetched


@pytest.mark.adversarial
def test_an_oversized_poster_is_refused_not_relayed(
    configured: AdminClient, overseerr: MockOverseerr
) -> None:
    overseerr.oversized_poster = True
    response = configured.get(
        "/api/media/poster", params={"path": "/fallguyposter.jpg"}
    )
    assert response.status_code == 502


# --- browsing Plex through Home Assistant -----------------------------------


PLEX_ROOT = {
    "title": "Plex (Home)",
    "media_class": "app",
    "media_content_id": "plex://server",
    "media_content_type": "library",
    "can_play": False,
    "can_expand": True,
    "thumbnail": "/api/media_player_proxy/media_player.plex/browse.jpg",
    "children": [
        {
            "title": "Movies",
            "media_class": "directory",
            "media_content_id": 'plex://{"library": "Movies"}',
            "media_content_type": "library",
            "can_play": False,
            "can_expand": True,
        },
    ],
}

PLEX_MOVIES = {
    "title": "Movies",
    "media_class": "directory",
    "media_content_id": 'plex://{"library": "Movies"}',
    "media_content_type": "library",
    "can_play": False,
    "can_expand": True,
    "children": [
        {
            "title": "Dune: Part Two",
            "media_class": "movie",
            "media_content_id": 'plex://{"library_id": "1", "key": 12345}',
            "media_content_type": "movie",
            "can_play": True,
            "can_expand": False,
            "thumbnail": "/api/media_player_proxy/media_player.plex/poster.jpg",
        },
    ],
}


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        server = runner.mock
        server.state.browse_tree[("media_player.plex_office_tv", None)] = PLEX_ROOT
        server.state.browse_tree[
            ("media_player.plex_office_tv", 'plex://{"library": "Movies"}')
        ] = PLEX_MOVIES
        yield server


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA) -> AdminClient:
    response = admin_client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
    )
    assert response.status_code == 200
    return admin_client


def test_browsing_the_root_lists_the_libraries(connected: AdminClient) -> None:
    body = connected.get(
        "/api/media/browse", params={"entity_id": "media_player.plex_office_tv"}
    ).json()
    assert body["title"] == "Plex (Home)"
    assert [child["title"] for child in body["children"]] == ["Movies"]
    assert body["children"][0]["can_expand"] is True


def test_drilling_in_reaches_a_playable_item(connected: AdminClient) -> None:
    body = connected.get(
        "/api/media/browse",
        params={
            "entity_id": "media_player.plex_office_tv",
            "media_content_id": 'plex://{"library": "Movies"}',
            "media_content_type": "library",
        },
    ).json()
    movie = body["children"][0]
    # Exactly what media_player.play_media takes — the cast path's input.
    assert movie["can_play"] is True
    assert movie["media_content_id"] == 'plex://{"library_id": "1", "key": 12345}'
    assert movie["media_content_type"] == "movie"


def test_ha_thumbnails_are_not_relayed_to_panels(connected: AdminClient) -> None:
    # They are URLs on the HA host, which a panel cannot and must not fetch.
    body = connected.get(
        "/api/media/browse", params={"entity_id": "media_player.plex_office_tv"}
    ).json()
    assert "thumbnail" not in body
    assert all("thumbnail" not in child for child in body["children"])


def test_browsing_a_non_media_player_is_refused(connected: AdminClient) -> None:
    response = connected.get(
        "/api/media/browse", params={"entity_id": "light.kitchen"}
    )
    assert response.status_code == 422


def test_a_player_that_cannot_browse_is_a_502_not_a_crash(
    connected: AdminClient,
) -> None:
    response = connected.get(
        "/api/media/browse", params={"entity_id": "media_player.dumb_speaker"}
    )
    assert response.status_code == 502


def test_browsing_without_ha_is_a_503(admin_client: AdminClient) -> None:
    response = admin_client.get(
        "/api/media/browse", params={"entity_id": "media_player.plex_office_tv"}
    )
    assert response.status_code == 503
