"""`homeframe.request_media` and its voice intent: what reaches Homeframe, and the
sentence Assist speaks back."""

from __future__ import annotations

from typing import Any

import pytest
import voluptuous as vol

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent

from custom_components.homeframe.const import DOMAIN, INTENT_REQUEST_MEDIA

from .conftest import API, posted
from .harness import AiohttpClientMocker, MockConfigEntry

REQUESTED: dict[str, Any] = {
    "ok": True, "outcome": "requested", "speech": "Requested Dune: Part Two (2024).",
    "match": {"media_type": "movie", "tmdb_id": 693134, "title": "Dune: Part Two",
              "year": 2024}, "candidates": [],
}
AMBIGUOUS: dict[str, Any] = {
    "ok": False, "outcome": "ambiguous",
    "speech": "I found 2 matches for Dune; which year? 2021 or 1984?", "match": None,
    "candidates": [{"title": "Dune", "year": 2021}, {"title": "Dune", "year": 1984}],
}


async def test_the_service_sends_the_title_and_returns_the_answer(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/request_media", json=REQUESTED)
    response = await hass.services.async_call(DOMAIN, "request_media", {
        "title": "Dune Part Two", "type": "movie", "year": 2024,
    }, blocking=True, return_response=True)
    assert response["speech"] == "Requested Dune: Part Two (2024)."
    assert posted(aioclient_mock, "request_media") == [
        {"title": "Dune Part Two", "type": "movie", "year": 2024}]


async def test_seasons_take_words_or_numbers(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/request_media", json=REQUESTED)
    for seasons, sent in (("latest", "latest"), ("2, 3", [2, 3]), ([3, 1], [1, 3])):
        await hass.services.async_call(DOMAIN, "request_media", {
            "title": "Severance", "seasons": seasons}, blocking=True)
        assert posted(aioclient_mock, "request_media")[-1]["seasons"] == sent
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, "request_media", {
            "title": "Severance", "seasons": "0"}, blocking=True)


async def test_the_caller_is_sent_as_the_person_when_known(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/request_media", json=REQUESTED)
    hass.states.async_set("person.sam", "home", {"user_id": "user-sam"})
    await hass.services.async_call(DOMAIN, "request_media", {"title": "Dune Part Two"},
                                   blocking=True, context=Context(user_id="user-sam"))
    assert posted(aioclient_mock, "request_media")[-1]["person"] == "person.sam"
    # Named in a call with no user (an automation): that person.
    await hass.services.async_call(DOMAIN, "request_media", {
        "title": "Dune Part Two", "person": "person.alex"},
        blocking=True, context=Context())
    assert posted(aioclient_mock, "request_media")[-1]["person"] == "person.alex"


async def test_the_intent_speaks_homeframes_answer(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/request_media", json=AMBIGUOUS)
    response = await intent.async_handle(
        hass, "test", INTENT_REQUEST_MEDIA, {"title": {"value": "Dune"}},
        context=Context(),
    )
    assert response.speech["plain"]["speech"] == AMBIGUOUS["speech"]
    assert posted(aioclient_mock, "request_media") == [{"title": "Dune"}]


async def test_the_satellite_rides_along_from_the_service_and_the_intent(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """#103: Homeframe refuses for a Kid room's satellite, so it must be told which."""
    aioclient_mock.post(f"{API}/request_media", json=REQUESTED)
    await hass.services.async_call(DOMAIN, "request_media", {
        "title": "Dune", "satellite": "assist_satellite.playroom"}, blocking=True)
    assert posted(aioclient_mock, "request_media")[-1] == {
        "title": "Dune", "satellite": "assist_satellite.playroom"}
    await intent.async_handle(
        hass, "test", INTENT_REQUEST_MEDIA, {"title": {"value": "Dune"}},
        context=Context(), device_id="dev-playroom",
    )
    assert posted(aioclient_mock, "request_media")[-1] == {
        "title": "Dune", "satellite": "dev-playroom"}


async def test_the_intent_says_when_homeframe_is_away(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/request_media", status=500, json={"detail": "boom"})
    response = await intent.async_handle(
        hass, "test", INTENT_REQUEST_MEDIA, {"title": {"value": "Dune"}, "type": {"value": "movie"}},
    )
    assert "couldn't reach Homeframe" in response.speech["plain"]["speech"]
    assert posted(aioclient_mock, "request_media") == [{"title": "Dune", "type": "movie"}]


async def test_the_sentences_ship_with_the_integration() -> None:
    from pathlib import Path

    import yaml

    path = (Path(__file__).parent.parent / "custom_components" / "homeframe" / "sentences"
            / "en" / "homeframe_media.yaml")
    data = yaml.safe_load(path.read_text())
    assert data["language"] == "en"
    blocks = data["intents"][INTENT_REQUEST_MEDIA]["data"]
    said = [s for block in blocks for s in block["sentences"]]
    assert "request {title}" in said and "download {title}" in said
    assert data["lists"]["title"] == {"wildcard": True}


async def _user(hass: HomeAssistant, admin: bool) -> str:
    if not any(not u.system_generated for u in await hass.auth.async_get_users()):
        await hass.auth.async_create_user("Owner", group_ids=["system-admin"])
    user = await hass.auth.async_create_user(
        "Someone", group_ids=["system-admin" if admin else "system-users"])
    return user.id


async def test_a_non_admin_requests_only_as_their_own_person(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """A Kid's account can't name a parent to get past the Kid rule."""
    aioclient_mock.post(f"{API}/request_media", json=REQUESTED)
    kid = await _user(hass, admin=False)
    hass.states.async_set("person.kid", "home", {"user_id": kid})
    await hass.services.async_call(DOMAIN, "request_media", {
        "title": "Dune", "person": "person.parent",
    }, blocking=True, context=Context(user_id=kid))
    assert posted(aioclient_mock, "request_media")[-1]["person"] == "person.kid"


async def test_an_admin_may_request_for_someone_else(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/request_media", json=REQUESTED)
    admin = await _user(hass, admin=True)
    await hass.services.async_call(DOMAIN, "request_media", {
        "title": "Dune", "person": "person.parent",
    }, blocking=True, context=Context(user_id=admin))
    assert posted(aioclient_mock, "request_media")[-1]["person"] == "person.parent"
