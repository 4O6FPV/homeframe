"""Realtime voice's gate, tools and provider parsing, pure (#241, voice/realtime/).

Pinned above all: the realtime assistant never reaches a lock, the garage or
the alarm unless an adult allowed it AND the house recognizes a grown-up
speaking; a Kid or Guest screen never, whatever was allowed.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime

import pytest

from homeframe.permissions.model import DEFAULT_VOICE
from homeframe.permissions.policy import Fact
from homeframe.permissions.voice import VoicePolicy
from homeframe.voice.realtime.catalog import PROVIDERS, REALTIME_IDS, mode_of
from homeframe.voice.realtime.gate import SENSITIVE_SPEECH, Speaker, decide
from homeframe.voice.realtime.providers import (
    GeminiLive,
    OpenAIRealtime,
    ProviderError,
    make_provider,
    resample,
)
from homeframe.voice.realtime.settings import RealtimeSettings
from homeframe.voice.realtime.tools import TOOLS, find, intent_of, service_for

HOUSE = {
    "light.kitchen": Fact("light", "kitchen", None, "Kitchen light"),
    "light.playroom": Fact("light", "playroom", None, "Playroom light"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "cover.garage_door": Fact("cover", "garage", "garage", "Garage door"),
    "switch.garage_opener": Fact("switch", "garage", None, "Garage opener"),
    "alarm_control_panel.home": Fact("alarm_control_panel", None, None, "Alarm"),
    "cover.patio_door": Fact("cover", "hall", "door", "Patio door"),
    "script.unlock_all": Fact("script", None, None, "Unlock all"),
    "scene.movie": Fact("scene", "living", None, "Movie"),
}
SENSITIVE = ["lock.front_door", "cover.garage_door", "switch.garage_opener",
             "alarm_control_panel.home", "cover.patio_door"]
NOON = datetime(2026, 12, 21, 12, 0)


def kid() -> VoicePolicy:
    return VoicePolicy(profile="kid", allow=frozenset(DEFAULT_VOICE["kid"]), room="playroom")


def ask(speaker: Speaker, intent: str, *targets: str, allowed: bool = False):
    return decide(speaker, intent, list(targets), facts=HOUSE.get, now=NOON,
                  sensitive_allowed=allowed)


HOUSE_VOICE = Speaker(policy=None, adult=False)
ADULT = Speaker(policy=None, adult=True)


# --- the hard rule -----------------------------------------------------------------------


@pytest.mark.parametrize("target", SENSITIVE)
@pytest.mark.parametrize("intent", ["HassTurnOn", "HassTurnOff", "HassToggle"])
def test_sensitive_is_refused_by_default_even_for_a_recognized_adult(target, intent) -> None:
    for speaker in (HOUSE_VOICE, ADULT):
        verdict = ask(speaker, intent, target)
        assert not verdict.allow
        assert verdict.why == "sensitive"
        assert verdict.speech == SENSITIVE_SPEECH


@pytest.mark.parametrize("target", SENSITIVE)
def test_allowed_by_an_adult_still_needs_a_grown_up_heard_now(target) -> None:
    verdict = ask(HOUSE_VOICE, "HassTurnOn", target, allowed=True)
    assert not verdict.allow
    assert verdict.why == "sensitive_unrecognized"


@pytest.mark.parametrize("target", SENSITIVE)
def test_allowed_by_an_adult_and_a_grown_up_speaking(target) -> None:
    assert ask(ADULT, "HassTurnOn", target, allowed=True).allow


@pytest.mark.parametrize("target", SENSITIVE)
def test_a_kid_screen_never_reaches_them_whatever_was_allowed(target) -> None:
    # Even when the gate is told a grown-up is heard: a Kid policy that is
    # still in force (resolve() kept it) is the scoped check, which refuses.
    verdict = ask(Speaker(policy=kid(), adult=True), "HassTurnOn", target, allowed=True)
    assert not verdict.allow
    assert verdict.why == "sensitive"
    assert verdict.profile == "kid"


def test_mixed_targets_are_refused_when_one_is_sensitive() -> None:
    verdict = ask(HOUSE_VOICE, "HassTurnOff", "light.kitchen", "lock.front_door")
    assert not verdict.allow and verdict.target == "lock.front_door"


# --- the rest ------------------------------------------------------------------------------


def test_the_house_voice_switches_lights_anywhere() -> None:
    assert ask(HOUSE_VOICE, "HassTurnOn", "light.kitchen").allow
    assert ask(HOUSE_VOICE, "HassLightSet", "light.playroom").allow


@pytest.mark.parametrize("target", ["script.unlock_all", "scene.movie"])
def test_no_scenes_or_scripts_on_the_house_voice(target) -> None:
    verdict = ask(ADULT, "HassTurnOn", target, allowed=True)
    assert not verdict.allow and verdict.why == "kind"


def test_an_unknown_intent_or_no_target_is_refused() -> None:
    assert not ask(ADULT, "", "light.kitchen").allow
    assert not ask(ADULT, "HassTurnOn").allow
    assert not ask(ADULT, "HassBroadcast", "light.kitchen").allow


def test_a_kid_screen_keeps_its_own_room() -> None:
    speaker = Speaker(policy=kid())
    assert ask(speaker, "HassTurnOn", "light.playroom").allow
    refused = ask(speaker, "HassTurnOn", "light.kitchen")
    assert not refused.allow and refused.why == "room"


# --- tools ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("args", "intent"), [
    ({"entity_id": "light.kitchen", "action": "turn_on"}, "HassTurnOn"),
    ({"entity_id": "light.kitchen", "action": "turn_on", "brightness_pct": 30}, "HassLightSet"),
    ({"entity_id": "lock.front_door", "action": "unlock"}, "HassTurnOn"),
    ({"entity_id": "lock.front_door", "action": "lock"}, "HassTurnOff"),
    ({"entity_id": "alarm_control_panel.home", "action": "disarm"}, "HassTurnOn"),
    ({"entity_id": "cover.garage_door", "action": "open"}, "HassTurnOn"),
    ({"entity_id": "light.kitchen", "action": "explode"}, ""),
])
def test_actions_map_to_the_scoped_intents(args, intent) -> None:
    assert intent_of("control_device", args)[0] == intent


def test_every_unlock_style_action_is_gated_as_sensitive() -> None:
    for entity, action in [("lock.front_door", "unlock"), ("cover.garage_door", "open"),
                           ("alarm_control_panel.home", "disarm")]:
        intent, targets = intent_of("control_device", {"entity_id": entity, "action": action})
        assert not ask(HOUSE_VOICE, intent, *targets).allow


def test_services() -> None:
    assert service_for("lock.front_door", "unlock") == ("lock", "unlock")
    assert service_for("cover.garage_door", "open") == ("cover", "open_cover")
    assert service_for("light.kitchen", "unlock") is None
    assert service_for("script.unlock_all", "turn_on") is None


def test_find_lists_only_what_the_speaker_may_switch() -> None:
    entities = {e: {"name": f.name, "area_id": f.area_id} for e, f in HOUSE.items()}

    def allowed(entity_id: str) -> bool:
        return ask(HOUSE_VOICE, "HassTurnOn", entity_id).allow

    found = [d["entity_id"] for d in find(entities, "", allowed)]
    assert "light.kitchen" in found
    assert not set(found) & set(SENSITIVE)
    assert "script.unlock_all" not in found
    assert [d["entity_id"] for d in find(entities, "kitchen", allowed)] == ["light.kitchen"]


def test_tool_declarations_are_json_schema() -> None:
    names = {t["name"] for t in TOOLS}
    assert names == {"find_devices", "control_device", "get_state"}
    for tool in TOOLS:
        assert tool["parameters"]["type"] == "object"
        json.dumps(tool)


# --- catalog and settings ------------------------------------------------------------------


def test_which_ai_does_what() -> None:
    assert set(REALTIME_IDS) == {"openai", "gemini"}
    assert mode_of("claude") == "fast"
    assert mode_of("local") == "fast"
    assert mode_of("nope") is None
    assert all(p.models for p in PROVIDERS if p.mode == "realtime")


def test_settings_are_off_and_never_allow_sensitive_by_default() -> None:
    settings = RealtimeSettings()
    assert settings.enabled is False
    assert settings.sensitive is None
    assert settings.screens == []
    assert settings.chosen_model() == "gpt-realtime-2.1-mini"
    assert RealtimeSettings(provider="gemini").chosen_voice() == "Puck"


# --- providers ------------------------------------------------------------------------------


def test_resample_keeps_the_length_ratio() -> None:
    pcm = (b"\x00\x10" * 1600)
    assert len(resample(pcm, 16000, 24000)) == 2 * 2400
    assert resample(pcm, 16000, 16000) == pcm


def test_no_key_no_provider() -> None:
    with pytest.raises(ProviderError):
        make_provider("openai", "", "gpt-realtime-2.1-mini")
    with pytest.raises(ProviderError):
        make_provider("claude", "k", "m")


def test_the_key_is_never_in_the_address() -> None:
    assert "{model}" in OpenAIRealtime.URL and "key" not in OpenAIRealtime.URL
    assert "key" not in GeminiLive.URL


def test_openai_events() -> None:
    provider = OpenAIRealtime("k", "m")
    audio = base64.b64encode(b"\x01\x00" * 10).decode()
    delta = {"type": "response.output_audio.delta", "delta": audio}
    assert provider._handle(delta)[0].kind == "audio"
    started = {"type": "input_audio_buffer.speech_started"}
    assert provider._handle(started)[0].kind == "speech_started"
    call = provider._handle({"type": "response.function_call_arguments.done", "call_id": "c1",
                             "name": "get_state",
                             "arguments": '{"entity_id": "light.kitchen"}'})[0]
    wanted = ("tool_call", "c1", {"entity_id": "light.kitchen"})
    assert (call.kind, call.call_id, call.args) == wanted
    done = provider._handle({"type": "response.done", "response": {"usage": {"total_tokens": 3}}})
    assert [e.kind for e in done] == ["usage", "turn_done"]
    error = provider._handle({"type": "error", "error": {"message": "x" * 500}})[0]
    assert error.kind == "error" and len(error.text) <= 200


def test_gemini_events() -> None:
    provider = GeminiLive("k", "m")
    audio = base64.b64encode(b"\x01\x00" * 10).decode()
    out = provider._handle({"serverContent": {
        "modelTurn": {"parts": [{"inlineData": {"data": audio, "mimeType": "audio/pcm"}}]},
        "outputTranscription": {"text": "Hello"}}})
    assert [e.kind for e in out] == ["audio"]
    out = provider._handle({"serverContent": {"turnComplete": True}})
    assert [(e.kind, e.text) for e in out] == [("transcript_out", "Hello"), ("turn_done", "")]
    assert provider._handle({"serverContent": {"interrupted": True}})[0].kind == "speech_started"
    call = provider._handle({"toolCall": {"functionCalls": [
        {"id": "g1", "name": "control_device", "args": {"entity_id": "light.kitchen",
                                                        "action": "turn_on"}}]}})[0]
    assert (call.kind, call.call_id, call.name) == ("tool_call", "g1", "control_device")
