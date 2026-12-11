"""The scoped voice's check, pure (permissions/voice.py, #68, docs/PERMISSIONS.md "Voice").

Each category allowed and refused for Kid and Guest; locks, the garage and the
alarm refused always, whatever the options say; scenes only when listed; things
to switch only in the screen's own room; music by level and hours.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from homeframe.permissions.model import (
    DEFAULT_VOICE,
    VOICE_CATEGORIES,
    Hours,
    Options,
    PermissionsConfig,
    VoiceOptions,
)
from homeframe.permissions.policy import Fact
from homeframe.permissions.voice import (
    INTENT_CATEGORIES,
    SPEECH,
    VoicePolicy,
    check_voice,
)

HOUSE = {
    "light.playroom": Fact("light", "playroom", None, "Playroom light"),
    "light.kitchen": Fact("light", "kitchen", None, "Kitchen light"),
    "fan.playroom": Fact("fan", "playroom", None, "Playroom fan"),
    "cover.playroom_blind": Fact("cover", "playroom", "blind", "Playroom blind"),
    "cover.kitchen_blind": Fact("cover", "kitchen", "blind", "Kitchen blind"),
    "climate.playroom": Fact("climate", "playroom", None, "Playroom heat"),
    "climate.hall": Fact("climate", "hall", None, "Hall"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "alarm_control_panel.home": Fact("alarm_control_panel", None, None, "Alarm"),
    "cover.garage_door": Fact("cover", "garage", "garage", "Garage door"),
    "cover.playroom_door": Fact("cover", "playroom", "door", "Playroom door"),
    "switch.garage_opener": Fact("switch", "garage", None, "Garage opener"),
    "scene.bedtime": Fact("scene", "playroom", None, "Bedtime"),
    "script.movie_night": Fact("script", None, None, "Movie night"),
    "media_player.playroom": Fact("media_player", "playroom", "speaker", "Playroom speaker"),
    "weather.home": Fact("weather", None, None, "Home"),
    "todo.shopping": Fact("todo", None, None, "Shopping"),
}
SENSITIVE = ["lock.front_door", "alarm_control_panel.home", "cover.garage_door",
             "switch.garage_opener", "cover.playroom_door"]
NOON = datetime(2026, 12, 3, 12, 0)


def facts(entity_id: str) -> Fact | None:
    return HOUSE.get(entity_id)


def policy(profile: str = "kid", allow=None, **kw) -> VoicePolicy:
    allowed = DEFAULT_VOICE[profile] if allow is None else allow
    return VoicePolicy(profile=profile, allow=frozenset(allowed), room=kw.pop("room", "playroom"),
                       **kw)


def ask(p: VoicePolicy, intent: str, *targets: str, now=NOON):
    return check_voice(p, intent, list(targets), facts=facts, now=now)


@pytest.mark.parametrize("profile", ["kid", "guest"])
@pytest.mark.parametrize(("intent", "targets"), [
    ("HassTurnOn", ["light.playroom"]),
    ("HassTurnOff", ["light.playroom"]),
    ("HassLightSet", ["light.playroom"]),
    ("HassStartTimer", []),
    ("HassCancelTimer", []),
    ("HassTimerStatus", []),
    ("HassGetWeather", ["weather.home"]),
    ("HassGetCurrentTime", []),
    ("HassGetCurrentDate", []),
    ("HomeframeQueueSong", []),
    ("HassNevermind", []),
])
def test_the_defaults_allow(profile, intent, targets) -> None:
    verdict = ask(policy(profile), intent, *targets)
    assert verdict.allow, verdict


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", ["kid", "guest"])
@pytest.mark.parametrize("target", SENSITIVE)
@pytest.mark.parametrize("intent", ["HassTurnOn", "HassTurnOff", "HassToggle", "HassSetPosition",
                                    "HassGetState", "HassStartTimer", "HassGetWeather"])
def test_locks_the_garage_and_the_alarm_are_refused_always(profile, target, intent) -> None:
    """Whatever the options, whatever the intent: every category allowed, the
    door in the screen's own room, the scene list full."""
    everything = policy(profile, allow=VOICE_CATEGORIES, scenes=frozenset(HOUSE))
    verdict = ask(everything, intent, target)
    assert not verdict.allow
    assert verdict.why == "sensitive"
    assert verdict.speech == SPEECH[profile]


@pytest.mark.parametrize(("profile", "speech"), [
    ("kid", "That needs a grown-up."),
    ("guest", "That's not available on this screen."),
])
def test_a_refusal_is_said_calmly_by_profile(profile, speech) -> None:
    assert ask(policy(profile), "HassTurnOn", "lock.front_door").speech == speech


@pytest.mark.parametrize(("intent", "targets", "why"), [
    # Things to switch outside the room.
    ("HassTurnOn", ["light.kitchen"], "room"),
    ("HassTurnOn", ["light.playroom", "light.kitchen"], "room"),
    # Kinds not on the defaults.
    ("HassTurnOn", ["fan.playroom"], "kind"),
    ("HassSetPosition", ["cover.playroom_blind"], "kind"),
    ("HassClimateSetTemperature", ["climate.playroom"], "kind"),
    ("HassTurnOn", ["media_player.playroom"], "kind"),
    ("HassShoppingListAddItem", [], "kind"),
    ("HassListAddItem", ["todo.shopping"], "kind"),
    # Scenes and scripts not listed.
    ("HassTurnOn", ["scene.bedtime"], "scene"),
    ("HassTurnOn", ["script.movie_night"], "scene"),
    # Never.
    ("HassBroadcast", [], "never"),
    ("HomeframeRequestMedia", [], "never"),
    # Nothing named, or an intent Homeframe doesn't know.
    ("HassTurnOff", [], "target"),
    ("HassMediaPause", ["media_player.playroom"], "intent"),
    ("SomethingNew", [], "intent"),
])
@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_the_defaults_refuse(profile, intent, targets, why) -> None:
    verdict = ask(policy(profile), intent, *targets)
    assert not verdict.allow
    assert verdict.why == why


def test_each_category_is_refused_without_its_checkbox() -> None:
    for category in VOICE_CATEGORIES:
        without = policy("kid", allow=[c for c in VOICE_CATEGORIES if c != category])
        for intent, wanted in INTENT_CATEGORIES.items():
            if wanted == category:
                assert not ask(without, intent).allow, (category, intent)
    lights_off = policy("kid", allow=["timers"])
    assert ask(lights_off, "HassTurnOn", "light.playroom").why == "kind"


def test_categories_given_switch_only_in_the_room() -> None:
    more = policy("guest", allow=["lights", "fans", "covers", "climate", "lists"])
    assert ask(more, "HassTurnOn", "fan.playroom").allow
    assert ask(more, "HassSetPosition", "cover.playroom_blind").allow
    assert ask(more, "HassClimateSetTemperature", "climate.playroom").allow
    assert ask(more, "HassListAddItem", "todo.shopping").allow
    assert ask(more, "HassSetPosition", "cover.kitchen_blind").why == "room"
    assert ask(more, "HassClimateSetTemperature", "climate.hall").why == "room"


def test_a_screen_in_no_room_switches_nothing() -> None:
    assert ask(policy("kid", room=None), "HassTurnOn", "light.playroom").why == "room"


def test_an_unknown_entity_is_refused() -> None:
    assert not ask(policy("kid"), "HassTurnOn", "light.nowhere").allow


def test_a_listed_scene_may_run() -> None:
    listed = policy("kid", scenes=frozenset({"scene.bedtime"}))
    assert ask(listed, "HassTurnOn", "scene.bedtime").allow
    assert ask(listed, "HassTurnOn", "script.movie_night").why == "scene"


def test_music_follows_the_screens_music_level_and_hours() -> None:
    assert ask(policy("guest", music="queue"), "HomeframeQueueSong").allow
    assert ask(policy("kid", music="none"), "HomeframeQueueSong").why == "music"
    hours = (Hours(start="16:00", end="19:00"),)
    assert ask(policy("kid", media_hours=hours), "HomeframeQueueSong").why == "hours"
    assert ask(policy("kid", media_hours=hours), "HomeframeQueueSong",
               now=datetime(2026, 12, 3, 17, 0)).allow


def test_off_or_ended_is_nothing_at_all() -> None:
    assert ask(policy("kid", enabled=False), "HassGetCurrentTime").why == "off"
    assert ask(policy("guest", ended=True), "HassGetCurrentTime").why == "ended"


# --- the stored shape ----------------------------------------------------------


def test_voice_options_take_known_categories_and_scene_ids() -> None:
    options = VoiceOptions(allow=["time", "lights", "lights"], scenes=["Scene.Bedtime"])
    assert options.allow == ["lights", "time"]
    assert options.scenes == ["scene.bedtime"]
    assert options.categories("kid") == ("lights", "time")
    assert VoiceOptions().categories("guest") == DEFAULT_VOICE["guest"]
    with pytest.raises(ValidationError):
        VoiceOptions(allow=["locks"])
    with pytest.raises(ValidationError):
        VoiceOptions(scenes=["lock.front_door"])


def test_voice_options_are_for_kid_and_guest_and_a_grown_ups_voice_for_kid() -> None:
    PermissionsConfig(options={"kid": Options(voice=VoiceOptions(adult_voice=True))})
    PermissionsConfig(options={"guest": Options(voice=VoiceOptions(enabled=False))})
    with pytest.raises(ValidationError, match="Kid and Guest"):
        PermissionsConfig(options={"simple": Options(voice=VoiceOptions())})
    with pytest.raises(ValidationError, match="Kid option"):
        PermissionsConfig(options={"guest": Options(voice=VoiceOptions(adult_voice=True))})
    with pytest.raises(ValidationError):
        PermissionsConfig(voice_speaker_entity="not an entity")
    config = PermissionsConfig(voice_speaker_entity="input_text.voice_last_speaker")
    assert config.voice("kid").enabled is True


# --- Homeframe's household actions (#131) -----------------------------------------


def _action(pol, intent, **kwargs):
    from homeframe.permissions.voice import check_action

    return check_action(pol, intent, facts=HOUSE.get, now=None, **kwargs)


@pytest.mark.parametrize("profile", ["kid", "guest"])
@pytest.mark.parametrize("intent", ["HomeframeShowCamera", "HomeframeShowOnScreen",
                                    "HomeframeWhatsOn", "HomeframeClearScreen"])
def test_a_household_action_reaches_only_the_screens_own_room(profile, intent) -> None:
    pol = policy(profile, allow=(*DEFAULT_VOICE[profile], "cameras"))
    # The scoped agent's first check: the profile's voice is on; where is asked later.
    assert ask(pol, intent).allow
    assert _action(pol, intent, rooms=[pol.room]).allow
    for rooms in ([], ["kitchen"], [pol.room, "kitchen"], [None], [pol.room, None]):
        verdict = _action(pol, intent, rooms=rooms)
        assert not verdict.allow and verdict.why == "room", rooms


@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_a_camera_by_voice_is_off_as_the_profile_comes(profile) -> None:
    """A Kid's (or a Guest's) voice puts no camera on a screen by default,
    its own room's included; the calendar and the photos it still may."""
    assert "cameras" not in DEFAULT_VOICE[profile]
    pol = policy(profile)
    first = ask(pol, "HomeframeShowCamera")
    assert not first.allow and first.why == "kind" and first.category == "cameras"
    verdict = _action(pol, "HomeframeShowCamera", rooms=[pol.room])
    assert not verdict.allow and verdict.why == "kind" and verdict.category == "cameras"
    assert verdict.speech
    assert _action(pol, "HomeframeShowOnScreen", rooms=[pol.room]).allow
    assert _action(pol, "HomeframeWhatsOn", rooms=[pol.room]).allow
    # Ticked by an admin: its own room's screens, and no other.
    ticked = policy(profile, allow=(*DEFAULT_VOICE[profile], "cameras"))
    assert _action(ticked, "HomeframeShowCamera", rooms=[ticked.room]).allow
    assert _action(ticked, "HomeframeShowCamera", rooms=["kitchen"]).why == "room"


def test_a_camera_needs_a_profile_that_may_see_cameras() -> None:
    pol = policy("guest", allow=(*DEFAULT_VOICE["guest"], "cameras"))
    verdict = _action(pol, "HomeframeShowCamera", rooms=[pol.room], cameras=False)
    assert not verdict.allow and verdict.why == "cameras"
    assert _action(pol, "HomeframeShowOnScreen", rooms=[pol.room], cameras=False).allow


def test_a_list_item_is_the_lists_category_and_off_is_off() -> None:
    assert _action(policy("kid"), "HomeframeAddToList").why == "kind"
    assert _action(policy("kid", allow=["lists"]), "HomeframeAddToList").allow
    off = policy("kid", enabled=False)
    assert _action(off, "HomeframeShowOnScreen", rooms=[off.room]).why == "off"
    assert _action(policy("kid"), "SomethingNew", rooms=["playroom"]).why == "intent"
