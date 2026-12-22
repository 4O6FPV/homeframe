"""Unknown voices on an Adult tablet, people's rooms by voice, and grants that
never reach the voice (#126, voice/scoped.py `resolve`).

An Adult tablet can hold a voice the house's voice ID does not recognize to a
cautious profile. Pinned: it is off unless chosen and inert without a voice
ID; it fails closed (the tablet's voice is held off until the integration
routes it through the scoped pipeline); a known grown-up gets the house's own
assistant; a known Kid or Guest person gets their own profile, in this room
and their own rooms; anyone else gets the cautious profile. On a Kid or Guest
tablet a person's rooms never widen the screen. A grant to a lock never works
by voice.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta

import pytest

from homeframe.models.person import Person
from homeframe.permissions.grants import Grant
from tests.integration import test_scoped_voice_api as scoped_api
from tests.integration.test_scoped_voice_api import States, check

# The scoped voice tests' house: the playroom tablet and an integration token.
house = scoped_api.house

SPEAKER = "input_text.voice_last_speaker"


def put(admin, **body) -> None:
    current = admin.get("/api/permissions").json()["config"]
    response = admin.put("/api/permissions", json={**current, **body})
    assert response.status_code == 200, response.text


@pytest.fixture
def people(app, monkeypatch):
    ctx = app.state.ctx
    ctx.people.save(Person(id="person_alex", entity_id="person.alex", display_name="Alex"))
    ctx.people.save(Person(id="person_mia", entity_id="person.mia", display_name="Mia"))
    ctx.people.save(Person(id="person_tot", entity_id="person.tot", display_name="Tot", kid=True))
    states = States(ctx.states, "@1")
    monkeypatch.setattr(ctx, "states", states)
    return states


def heard(states: States, who: str) -> None:
    states.value = f"{who}@{time.time():.0f}"


def test_unknown_voices_are_off_unless_chosen_and_need_a_voice_id(
        app, admin_client, house, people) -> None:
    heard(people, "stranger")
    answer = check(admin_client, house, "HassTurnOff", "lock.front_door")
    assert answer == {"allow": True, "scoped": False, "profile": None}
    # Chosen, but the house has no voice ID: nothing changes.
    put(admin_client, screens={"panel:playroom": {"profile": "adult", "unknown_voice": "guest"}})
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["scoped"] is False
    assert app.state.ctx.permissions.voice_state("playroom")["mode"] == "full"


@pytest.mark.adversarial
def test_an_unknown_voice_gets_the_cautious_profile_and_fails_closed(
        app, admin_client, house, people) -> None:
    put(admin_client, screens={"panel:playroom": {"profile": "adult", "unknown_voice": "kid"}},
        voice_speaker_entity=SPEAKER)
    # Held off until the integration routes the tablet through the scoped agent.
    state = app.state.ctx.permissions.voice_state("playroom")
    assert (state["mode"], state["why"], state["unknown"]) == ("off", "routing", True)
    for who in ("stranger", "tot"):  # nobody known; a household kid without a profile
        heard(people, who)
        answer = check(admin_client, house, "HassTurnOff", "lock.front_door")
        assert answer["allow"] is False and answer["profile"] == "kid", who
        assert answer["speech"] == "That needs a grown-up."
        assert check(admin_client, house, "HassTurnOn", "light.playroom")["allow"] is True
        assert check(admin_client, house, "HassTurnOn", "light.kitchen")["why"] == "room"
    people.value = "@1"
    assert check(admin_client, house, "HassTurnOff", "cover.garage_door")["allow"] is False


def test_a_known_grown_up_gets_the_houses_own_voice(app, admin_client, house, people) -> None:
    put(admin_client, screens={"panel:playroom": {"profile": "adult", "unknown_voice": "guest"}},
        voice_speaker_entity=SPEAKER)
    heard(people, "alex")
    answer = check(admin_client, house, "HassTurnOff", "lock.front_door")
    assert answer["allow"] is True and answer["scoped"] is False
    # An old word on who spoke is nobody.
    people.value = f"alex@{time.time() - 600:.0f}"
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["allow"] is False


@pytest.mark.adversarial
def test_a_known_kid_has_her_own_rooms_by_voice_but_never_a_door(
        app, admin_client, house, people) -> None:
    put(admin_client, screens={"panel:playroom": {"profile": "adult", "unknown_voice": "guest"}},
        people={"person_mia": {"profile": "kid", "rooms": ["kitchen"]}},
        voice_speaker_entity=SPEAKER)
    heard(people, "mia")
    answer = check(admin_client, house, "HassTurnOn", "light.kitchen")
    assert answer["allow"] is True and answer["profile"] == "kid"
    assert check(admin_client, house, "HassTurnOn", "light.playroom")["allow"] is True
    refused = check(admin_client, house, "HassTurnOff", "lock.front_door")
    assert refused["allow"] is False and refused["why"] == "sensitive"


@pytest.mark.adversarial
def test_a_persons_rooms_never_widen_a_kid_tablet(app, admin_client, house, people) -> None:
    put(admin_client, screens={"panel:playroom": {"profile": "kid"}},
        people={"person_mia": {"profile": "kid", "rooms": ["kitchen"]}},
        voice_speaker_entity=SPEAKER)
    heard(people, "mia")
    assert check(admin_client, house, "HassTurnOn", "light.kitchen")["why"] == "room"
    assert check(admin_client, house, "HassTurnOn", "light.playroom")["allow"] is True


@pytest.mark.adversarial
def test_a_grant_to_a_lock_never_works_by_voice(app, admin_client, house, people) -> None:
    put(admin_client, screens={"panel:playroom": {"profile": "guest"}},
        people={"person_mia": {"profile": "guest"}}, voice_speaker_entity=SPEAKER)
    permissions = app.state.ctx.permissions
    until = datetime.now().astimezone() + timedelta(hours=2)
    for to in ("panel:playroom", "person:person_mia"):
        g = Grant(to=to, capability="things", entities=["lock.front_door"], until=until)
        permissions.grant(g, actor="test", confirm=permissions.confirm_token(g))
    assert permissions.live_grants("panel:playroom")[0].sensitive is True
    heard(people, "mia")
    answer = check(admin_client, house, "HassTurnOff", "lock.front_door")
    assert answer["allow"] is False and answer["why"] == "sensitive"


@pytest.mark.adversarial
def test_a_voice_heard_in_another_room_is_nobody(app, admin_client, house, people) -> None:
    """#240: the voice ID says where it heard the voice. Alex just spoke in the
    office; the playroom tablet asking now is somebody else, so the cautious
    profile, not Alex's."""
    put(admin_client, screens={"panel:playroom": {"profile": "adult", "unknown_voice": "guest"}},
        voice_speaker_entity=SPEAKER)
    people.value = f"alex@{time.time():.0f}@0.91@office"
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["allow"] is False
    # Heard here: Alex.
    people.value = f"alex@{time.time():.0f}@0.91@playroom"
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["allow"] is True
    # A voice ID that doesn't say where: as before.
    people.value = f"alex@{time.time():.0f}@0.91@"
    assert check(admin_client, house, "HassTurnOff", "lock.front_door")["allow"] is True
