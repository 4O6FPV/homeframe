"""A camera on a screen by voice in Arabic (#241): Assist's own recognizer with
the Arabic sentences the integration ships (sentences/ar), copied where a
household copies them, beside the English ones. What reaches Homeframe is the
same request as in English (test_voice_actions.py)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component

from .conftest import API
from .harness import AiohttpClientMocker, MockConfigEntry
from .test_voice_actions import SHOWN, _actions, _what

SENTENCES = Path(__file__).parent.parent / "custom_components" / "homeframe" / "sentences"


@pytest.fixture
async def kitchen(
    hass: HomeAssistant, tmp_path: Path, mock_api: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> str:
    """The integration, both languages' sentence files copied, a camera named in
    Arabic, one in an area named in Arabic, and a satellite in the kitchen."""
    for language in ("en", "ar"):
        copied = tmp_path / "custom_sentences" / language
        copied.mkdir(parents=True)
        for path in (SENTENCES / language).glob("*.yaml"):
            shutil.copy(path, copied / path.name)
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "conversation", {})
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    areas = ar.async_get(hass)
    kitchen_area = areas.async_get_area_by_name("Kitchen") or areas.async_create("Kitchen")
    garage = areas.async_create("المرآب")
    other = MockConfigEntry(domain="test")
    other.add_to_hass(hass)
    devices = dr.async_get(hass)
    satellite = devices.async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("test", "satellite")}, name="سماعة")
    devices.async_update_device(satellite.id, area_id=kitchen_area.id)
    entities = er.async_get(hass)
    front = entities.async_get_or_create(
        "camera", "test", "front", suggested_object_id="front_door",
        original_name="الباب الأمامي")
    hass.states.async_set(front.entity_id, "idle", {"friendly_name": "الباب الأمامي"})
    cam = entities.async_get_or_create(
        "camera", "test", "garage", suggested_object_id="garage_cam", original_name="Bay 1")
    entities.async_update_entity(cam.entity_id, area_id=garage.id)
    hass.states.async_set(cam.entity_id, "idle", {"friendly_name": "Bay 1"})
    return satellite.id


async def _say(hass: HomeAssistant, text: str, device_id: str) -> str:
    result = await conversation.async_converse(
        hass, text, None, Context(), language="ar", device_id=device_id)
    return str(result.response.speech.get("plain", {}).get("speech", ""))


@pytest.mark.parametrize(("said", "asked"), [
    # A camera by its name on a named screen or a room's (as the household named it).
    ("اعرض كاميرا الباب الأمامي على شاشة المطبخ",
     {"camera": "front_door", "screen": "المطبخ screen"}),
    ("أظهر لي كاميرا الباب الأمامي على تلفاز غرفة المعيشة",
     {"camera": "front_door", "screen": "غرفة المعيشة tv"}),
    ("اظهر كاميرا الباب الأمامي على تلفزيون غرفة المعيشة",
     {"camera": "front_door", "screen": "غرفة المعيشة tv"}),
    # "The TV" and "the screen": the room's, where it was said.
    ("أرني كاميرا المرآب على التلفاز", {"camera": "garage_cam", "screen": "tv"}),
    ("ضع الكاميرا الباب الأمامي على الشاشة", {"camera": "front_door", "screen": "screen"}),
    # A screen by its own name.
    ("شغل كاميرا المرآب على Hall Tablet", {"camera": "garage_cam", "screen": "Hall Tablet"}),
    # No screen said: the room it was said in.
    ("اعرض كاميرا الباب الأمامي", {"camera": "front_door"}),
])
async def test_a_camera_on_a_screen_in_arabic(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    said: str, asked: dict[str, str],
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    assert await _say(hass, said, kitchen) == SHOWN["speech"]
    [body] = _actions(aioclient_mock)
    assert _what(body) == {"action": "show_camera", **asked}
    assert body["device"] == kitchen and body["text"] == said


@pytest.mark.parametrize(("said", "asked"), [
    ("أزل ذلك", {}),
    ("أزله عن التلفاز", {"screen": "tv"}),
])
async def test_taking_it_down_in_arabic(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    said: str, asked: dict[str, str],
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json={"handled": True, "ok": True,
                                                     "speech": "Okay, the TV is clear."})
    await _say(hass, said, kitchen)
    [body] = _actions(aioclient_mock)
    assert _what(body) == {"action": "clear", **asked}


async def test_close_is_left_to_home_assistant(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    """"أغلق" is also "turn off": never ours, so "أغلق التلفاز" stays Home Assistant's."""
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    await _say(hass, "أغلق التلفاز", kitchen)
    assert _actions(aioclient_mock) == []
