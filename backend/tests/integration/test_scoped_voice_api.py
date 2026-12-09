"""The scoped voice's check, through the integration's API (#68, voice/scoped.py).

The scoped agent in Home Assistant asks `/voice/check` before anything runs.
Pinned: which screen a satellite is, the Kid and the Guest answers, the audit
trail, an Adult screen left alone, a satellite Homeframe can't place held to the
strictest defaults, and a grown-up's voice on a Kid screen when the house has
voice ID and the Kid profile allows it.
"""

from __future__ import annotations

import time

import pytest

from homeframe.models.person import Person
from homeframe.permissions.policy import Fact
from tests.conftest import AdminClient, without_session

ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.3.0", "plugged": True}
HOUSE = {
    "light.playroom": Fact("light", "playroom", None, "Playroom light"),
    "light.kitchen": Fact("light", "kitchen", None, "Kitchen light"),
    "lock.front_door": Fact("lock", "hall", None, "Front door"),
    "cover.garage_door": Fact("cover", "garage", "garage", "Garage door"),
    "alarm_control_panel.home": Fact("alarm_control_panel", None, None, "Alarm"),
}


@pytest.fixture
def house(app, admin_client: AdminClient, monkeypatch) -> dict[str, str]:
    """The playroom tablet, and an integration token."""
    assert admin_client.post("/api/panels", json={"id": "playroom", "name": "Playroom"}
                             ).status_code == 201
    token = admin_client.post("/api/panels/playroom/token").json()["token"]
    with without_session(admin_client) as anon:
        assert anon.post("/api/agent/report", json=ANDROID,
                         headers={"X-Panel-Token": token}).status_code == 200
    ctx = app.state.ctx
    panel = ctx.panels.get("playroom")
    ctx.panels.save(panel.model_copy(update={"room_id": "playroom"}))
    monkeypatch.setattr(ctx.permissions, "facts", HOUSE.get)
    made = admin_client.post("/api/integration/tokens", json={"name": "Home Assistant"})
    return {"Authorization": f"Bearer {made.json()['token']}"}


def assign(admin: AdminClient, profile: str, **extra) -> None:
    current = admin.get("/api/permissions").json()["config"]
    screens = {"panel:playroom": {"profile": profile}} if profile != "adult" else {}
    response = admin.put("/api/permissions", json={**current, **extra, "screens": screens})
    assert response.status_code == 200, response.text


def check(admin: AdminClient, bearer: dict, intent: str, *targets: str, **where) -> dict:
    where = where or {"esphome": "homeframe-playroom"}
    with without_session(admin) as anon:
        response = anon.post("/api/integration/v1/voice/check", headers=bearer, json={
            "intent": intent, "targets": list(targets), "text": f"do {intent}", **where})
    assert response.status_code == 200, response.text
    return response.json()


def test_the_check_needs_the_integrations_token(admin_client, house) -> None:
    with without_session(admin_client) as anon:
        response = anon.post("/api/integration/v1/voice/check", json={"intent": "HassTurnOn"})
    assert response.status_code == 401


@pytest.mark.adversarial
@pytest.mark.parametrize(("profile", "speech"), [
    ("kid", "That needs a grown-up."),
    ("guest", "That's not available on this screen."),
])
@pytest.mark.parametrize("target", ["lock.front_door", "cover.garage_door",
                                    "alarm_control_panel.home"])
def test_locks_the_garage_and_the_alarm_are_refused_in_words(
        admin_client, house, profile, speech, target) -> None:
    assign(admin_client, profile)
    answer = check(admin_client, house, "HassTurnOff", target)
    assert answer["allow"] is False and answer["scoped"] is True
    assert answer["speech"] == speech and answer["why"] == "sensitive"


@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_the_rooms_lights_the_time_and_timers_are_allowed(admin_client, house, profile) -> None:
    assign(admin_client, profile)
    assert check(admin_client, house, "HassTurnOn", "light.playroom")["allow"] is True
    assert check(admin_client, house, "HassGetCurrentTime")["allow"] is True
    assert check(admin_client, house, "HassStartTimer")["allow"] is True
    assert check(admin_client, house, "HassTurnOn", "light.kitchen")["why"] == "room"
    assert check(admin_client, house, "HassBroadcast")["why"] == "never"
    assert check(admin_client, house, "HomeframeRequestMedia")["why"] == "never"


def test_the_satellite_is_found_by_its_panel_name_or_room(admin_client, app, house) -> None:
    assign(admin_client, "kid")
    assert check(admin_client, house, "HassTurnOff", "lock.front_door",
                 panel="playroom")["profile"] == "kid"
    assert check(admin_client, house, "HassTurnOff", "lock.front_door",
                 esphome="homeframe-playroom")["profile"] == "kid"


class _Scenes:
    """Home Assistant's definitions, for the approved list's check (#65)."""

    async def script(self, entity_id):
        return None

    async def automation(self, entity_id):
        return None

    async def scene(self, entity_id):
        return {"scene.bedtime": ["light.playroom"]}.get(entity_id)

    def fact(self, entity_id):
        return HOUSE.get(entity_id)

    def expand(self, kind, ident, domain):
        return None


def test_the_admins_choices_apply(app, admin_client, house, monkeypatch) -> None:
    monkeypatch.setattr(app.state.ctx.permissions.scenes, "_source", _Scenes)
    current = admin_client.get("/api/permissions").json()["config"]
    # A list saved under voice before #65 is the profile's list now (taps and voice).
    assign(admin_client, "kid", options={**current["options"], "kid": {"voice": {
        "allow": ["time"], "scenes": ["scene.bedtime"]}}})
    saved = admin_client.get("/api/permissions").json()
    assert saved["config"]["options"]["kid"]["scenes"] == ["scene.bedtime"]
    assert saved["scenes"]["scene.bedtime"]["ok"] is True
    assert check(admin_client, house, "HassGetCurrentTime")["allow"] is True
    assert check(admin_client, house, "HassTurnOn", "light.playroom")["why"] == "kind"
    assert check(admin_client, house, "HassTurnOn", "scene.bedtime")["allow"] is True
    assert check(admin_client, house, "HassTurnOn", "script.anything")["why"] == "scene"


def test_refusals_are_in_the_audit_trail(admin_client, house) -> None:
    assign(admin_client, "kid")
    check(admin_client, house, "HassTurnOff", "lock.front_door")
    refusals = admin_client.get("/api/permissions").json()["refusals"]
    assert refusals and refusals[0]["profile"] == "kid"
    assert "by voice" in refusals[0]["sentence"]
    assert "Playroom" in refusals[0]["sentence"]


def test_an_adult_screen_is_the_houses_own(admin_client, house) -> None:
    answer = check(admin_client, house, "HassTurnOff", "lock.front_door")
    assert answer == {"allow": True, "scoped": False, "profile": None}


@pytest.mark.adversarial
def test_a_satellite_homeframe_cannot_place_gets_the_strictest_defaults(
        admin_client, house) -> None:
    where = {"satellite": "assist_satellite.somewhere", "device": "dev-somewhere"}
    answer = check(admin_client, house, "HassTurnOn", "light.playroom", **where)
    assert answer["allow"] is False and answer["profile"] == "guest"
    assert check(admin_client, house, "HassGetCurrentTime", **where)["allow"] is True


class States:
    """The house's states, with the voice ID's entity saying `value`."""

    def __init__(self, real, value: str) -> None:
        self._real = real
        self.value = value

    def get(self, entity_id: str) -> dict | None:
        if entity_id != "input_text.voice_last_speaker":
            return self._real.get(entity_id)
        return {"state": self.value}

    def __getattr__(self, name: str):
        return getattr(self._real, name)


def test_a_grown_ups_voice_on_a_kid_screen_when_allowed(app, admin_client, house,
                                                        monkeypatch) -> None:
    ctx = app.state.ctx
    ctx.people.save(Person(id="person_alex", entity_id="person.alex", display_name="Alex"))
    ctx.people.save(Person(id="person_sam", entity_id="person.sam", display_name="Sam", kid=True))
    states = States(ctx.states, f"alex@{time.time():.0f}")
    monkeypatch.setattr(ctx, "states", states)
    assign(admin_client, "kid", voice_speaker_entity="input_text.voice_last_speaker")
    # Off by default: a Kid screen's voice is a kid's.
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["allow"] is False

    current = admin_client.get("/api/permissions").json()["config"]
    assign(admin_client, "kid", options={**current["options"],
                                         "kid": {"voice": {"adult_voice": True}}},
           voice_speaker_entity="input_text.voice_last_speaker")
    answer = check(admin_client, house, "HassTurnOff", "lock.front_door")
    assert answer["allow"] is True and answer["scoped"] is False
    # A kid's voice, an old word on who spoke, or nobody known: scoped as ever.
    states.value = f"sam@{time.time():.0f}"
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["allow"] is False
    states.value = f"alex@{time.time() - 600:.0f}"
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["allow"] is False
    states.value = "@1"
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["allow"] is False


# --- sentence automations Home Assistant runs before the scoped voice (#109) -----


class _Automations:
    """Home Assistant's automations, as permissions/sentences.py reads them."""

    def __init__(self) -> None:
        self.configs = {"automation.unlock_by_voice": {
            "alias": "Unlock by voice",
            "triggers": [{"trigger": "conversation", "command": ["unlock the front door"]}],
            "actions": [{"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}}],
        }}

    async def automations(self):
        return list(self.configs)

    async def automation(self, entity_id):
        return self.configs.get(entity_id)

    async def script(self, entity_id):
        return None

    async def scene(self, entity_id):
        return None

    def fact(self, entity_id):
        return HOUSE.get(entity_id)

    def expand(self, kind, ident, domain):
        return None


def test_the_admin_is_warned_of_a_sentence_automation_once_a_tablet_is_scoped(
        app, admin_client, house, monkeypatch) -> None:
    ha = _Automations()
    monkeypatch.setattr(app.state.ctx.permissions.sentences, "_source", lambda: ha)
    # No Kid or Guest tablet: nobody to warn.
    before = admin_client.get("/api/permissions").json()["voice"]["sentence_automations"]
    assert before == {"checked_at": None, "automations": []}
    # The playroom tablet becomes a Kid's: looked for as that is saved.
    assign(admin_client, "kid")
    found = admin_client.get("/api/permissions").json()["voice"]["sentence_automations"]
    assert found["checked_at"] is not None
    (row,) = found["automations"]
    assert row["entity_id"] == "automation.unlock_by_voice"
    assert row["sentences"] == ["unlock the front door"]
    assert (row["why"], row["touches"], row["touches_name"]) == (
        "sensitive", "lock.front_door", "Front door")

