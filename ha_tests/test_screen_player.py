"""A wall screen that plays video on itself is a media player: only where
Homeframe says the screen can watch, `play_media` only where it allows YouTube."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.homeframe.const import DOMAIN

from .conftest import API, INFO, SCREENS, SERVER_ID, posted
from .harness import AiohttpClientMocker, MockConfigEntry

LINK = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def _screens(watch: dict[str, Any] | None) -> dict[str, Any]:
    found = copy.deepcopy(SCREENS)
    found["screens"][0]["watch"] = watch  # the kitchen wall screen
    return found


async def _setup(
    hass: HomeAssistant, mock: AiohttpClientMocker, entry: MockConfigEntry,
    watch: dict[str, Any] | None, *, answer: dict[str, Any] | None = None, status: int = 200,
) -> str | None:
    mock.get(f"{API}/info", json=INFO)
    mock.get(f"{API}/screens", json=_screens(watch))
    mock.post(f"{API}/screen_watch", json=answer or {"ok": True}, status=status)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return er.async_get(hass).async_get_entity_id(
        "media_player", DOMAIN, f"{SERVER_ID}:kitchen:player"
    )


async def test_no_player_where_a_screen_cannot_watch(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    assert await _setup(hass, aioclient_mock, config_entry, None) is None
    assert hass.states.async_entity_ids("media_player") == []


async def test_it_says_what_the_screen_is_playing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    entity_id = await _setup(hass, aioclient_mock, config_entry, {
        "youtube": True, "volume": 40,
        "playing": {"kind": "plex", "state": "playing", "title": "A Film",
                    "position_s": 600.0, "duration_s": 5400.0, "volume": 35, "muted": False},
    })
    state = hass.states.get(entity_id)
    assert state.state == "playing"
    assert state.attributes["media_title"] == "A Film"
    assert state.attributes["app_name"] == "Plex"
    assert state.attributes["media_duration"] == 5400.0
    assert state.attributes["media_position"] == 600.0
    assert state.attributes["volume_level"] == 0.35
    assert state.attributes["device_class"] == "tv"


async def test_idle_when_nothing_plays(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    entity_id = await _setup(
        hass, aioclient_mock, config_entry, {"youtube": True, "volume": 40, "playing": None}
    )
    state = hass.states.get(entity_id)
    assert state.state == "idle"
    assert state.attributes["volume_level"] == 0.4


async def test_play_media_sends_the_youtube_link_and_the_controls_work(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    entity_id = await _setup(
        hass, aioclient_mock, config_entry, {"youtube": True, "volume": 40, "playing": None}
    )
    await hass.services.async_call(
        "media_player", "play_media",
        {"entity_id": entity_id, "media_content_type": "video", "media_content_id": LINK},
        blocking=True,
    )
    await hass.services.async_call(
        "media_player", "media_pause", {"entity_id": entity_id}, blocking=True
    )
    await hass.services.async_call(
        "media_player", "volume_set", {"entity_id": entity_id, "volume_level": 0.2}, blocking=True
    )
    await hass.services.async_call(
        "media_player", "media_stop", {"entity_id": entity_id}, blocking=True
    )
    assert posted(aioclient_mock, "screen_watch") == [
        {"screen": "kitchen", "action": "play", "url": LINK},
        {"screen": "kitchen", "action": "pause"},
        {"screen": "kitchen", "action": "volume", "value": 20},
        {"screen": "kitchen", "action": "stop"},
    ]


async def test_play_media_is_not_offered_where_youtube_is_off(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    entity_id = await _setup(
        hass, aioclient_mock, config_entry, {"youtube": False, "volume": 40, "playing": None}
    )
    from homeassistant.components.media_player import MediaPlayerEntityFeature

    features = hass.states.get(entity_id).attributes["supported_features"]
    assert not features & MediaPlayerEntityFeature.PLAY_MEDIA
    assert features & MediaPlayerEntityFeature.PAUSE


async def test_a_refusal_is_said_in_homeframes_words(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    entity_id = await _setup(
        hass, aioclient_mock, config_entry, {"youtube": True, "volume": 40, "playing": None},
        answer={"detail": {"error": "That is not a YouTube video link", "code": "not_youtube"}},
        status=422,
    )
    with pytest.raises(HomeAssistantError) as refused:
        await hass.services.async_call(
            "media_player", "play_media",
            {"entity_id": entity_id, "media_content_type": "video",
             "media_content_id": "https://example.com/x"},
            blocking=True,
        )
    assert "not a YouTube video link" in str(refused.value)
