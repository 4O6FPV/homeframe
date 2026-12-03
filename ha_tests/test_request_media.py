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
    # Named in the call: that person, whoever called.
    await hass.services.async_call(DOMAIN, "request_media", {
        "title": "Dune Part Two", "person": "person.alex"},
        blocking=True, context=Context(user_id="user-sam"))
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
